"""Seeded synthetic dataset: a POS ledger, a processor settlement file and the ground truth.

Everything is synthetic. The same seed always produces byte-identical files.

Clean behaviour
  * 3 stores, 30 days (November 2026), about 5,000 sales and 150 refunds.
  * Sales settle T+1 to T+3 business days later (never on a weekend), net of a
    1.4-1.9% fee plus 10 cents. Refunds settle with no fee.
  * About 30% of ledger rows have no processor reference, which forces
    tolerance matching on card last 4 + amount.

Planted issues (each lands on its own rows, never on top of another issue)
  see PLANTED below. Every planted record is written to ground_truth.csv with
  the reason code the engine should give it. true_pairs.csv lists every
  genuine ledger/settlement pair so the eval can check that nothing was paired
  with the wrong partner.

Profiles
  standard  the dataset above.
  stress    the same, plus two things real data has and the rules handle
            imperfectly: about 10% of sales come from regular customers who
            buy the same amount with the same card again and again, and a
            quarter of the duplicate POS rows land in the next minute. The
            regulars' repeat purchases are NOT in the ground truth, because
            nothing is wrong with them; when the engine sends them to review
            the eval counts it against precision and the clean-pair rate.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo

DEFAULT_SEED = 20261221
PROFILES = ("standard", "stress")
TZ = ZoneInfo("Australia/Melbourne")
START = dt.date(2026, 11, 1)
DAYS = 30
STORES = {"MEL-CBD": 0.45, "MEL-FITZROY": 0.33, "MEL-STKILDA": 0.22}
FEE_RATE = {"MEL-CBD": 0.014, "MEL-FITZROY": 0.0165, "MEL-STKILDA": 0.019}
FEE_FIXED_CENTS = 10
CHARGEBACK_FEE_CENTS = 2500
N_SALES = 5000
N_REFUNDS = 150
REF_CAPTURE_RATE = 0.70

PLANTED = {
    "duplicate_ledger": 40,
    "duplicate_settlement": 10,
    "amount_mismatch": 25,
    "late_settlement": 20,
    "missing_settlement": 30,
    "missing_ledger": 15,
    "orphan_refund": 15,
    "chargeback": 8,
    "ambiguous_pair": 15,
    "malformed": 10,
}

LEDGER_COLUMNS = [
    "ledger_id",
    "store_id",
    "txn_ts",
    "amount_cents",
    "card_last4",
    "payment_ref",
    "txn_type",
]
SETTLEMENT_COLUMNS = [
    "settlement_id",
    "payment_ref",
    "settled_date",
    "gross_cents",
    "fee_cents",
    "net_cents",
    "card_last4",
    "line_type",
    "original_ref",
]


@dataclass(eq=False)
class LedgerRow:
    store_id: str
    ts: dt.datetime
    amount: int
    card: str
    processor_ref: str  # what the processor knows the payment as
    ref_captured: bool  # did the POS store the reference?
    txn_type: str = "sale"
    is_copy: bool = False
    regular: bool = False  # stress profile: a repeat customer
    ledger_id: str = ""
    settlement: SettlementRow | None = None
    raw: dict | None = None  # malformed rows are written verbatim

    @property
    def local_date(self) -> dt.date:
        return self.ts.astimezone(TZ).date()


@dataclass(eq=False)
class SettlementRow:
    payment_ref: str
    settled: dt.date
    gross: int
    fee: int
    card: str
    line_type: str = "sale"
    original_ref: str | None = None
    is_copy: bool = False
    settlement_id: str = ""
    raw: dict | None = None


@dataclass
class Truth:
    issue_type: str
    records: list[tuple[str, object]] = field(default_factory=list)  # (side, row)
    reason: str = ""
    note: str = ""


def add_business_days(day: dt.date, n: int) -> dt.date:
    while n > 0:
        day += dt.timedelta(days=1)
        if day.isoweekday() < 6:
            n -= 1
    return day


class Generator:
    def __init__(self, seed: int = DEFAULT_SEED, profile: str = "standard") -> None:
        if profile not in PROFILES:
            raise ValueError(f"unknown profile {profile!r}; choose from {PROFILES}")
        self.profile = profile
        self.rng = Random(seed)
        self.used_refs: set[str] = set()
        self.ledger: list[LedgerRow] = []
        self.settlement: list[SettlementRow] = []
        self.truth: list[Truth] = []

    # -- primitives ---------------------------------------------------------

    def ref(self, prefix: str) -> str:
        while True:
            r = f"{prefix}_{self.rng.getrandbits(56):014x}"
            if r not in self.used_refs:
                self.used_refs.add(r)
                return r

    def card(self) -> str:
        return f"{self.rng.randrange(10_000):04d}"

    def amount(self) -> int:
        cents = round(self.rng.lognormvariate(8.15, 0.6))  # median about $35
        return max(300, min(cents, 60_000))

    def store(self) -> str:
        return self.rng.choices(list(STORES), weights=list(STORES.values()))[0]

    def timestamp(self, day: dt.date, latest_hour: int = 20) -> dt.datetime:
        local = dt.datetime(
            day.year,
            day.month,
            day.day,
            self.rng.randint(8, latest_hour),
            self.rng.randrange(60),
            self.rng.randrange(60),
            tzinfo=TZ,
        )
        return local

    def fee(self, store: str, gross: int) -> int:
        return round(gross * FEE_RATE[store]) + FEE_FIXED_CENTS

    def settle(self, row: LedgerRow, business_days: int | None = None) -> SettlementRow:
        if business_days is None:
            business_days = self.rng.choices([1, 2, 3], weights=[60, 30, 10])[0]
        fee = self.fee(row.store_id, row.amount) if row.txn_type == "sale" else 0
        s = SettlementRow(
            payment_ref=row.processor_ref,
            settled=add_business_days(row.local_date, business_days),
            gross=row.amount,
            fee=fee,
            card=row.card,
            line_type=row.txn_type,
        )
        row.settlement = s
        self.settlement.append(s)
        return s

    def pick(self, pool: list[LedgerRow], n: int, used: set[int], cond=lambda r: True):
        eligible = [r for r in pool if id(r) not in used and not r.regular and cond(r)]
        chosen = self.rng.sample(eligible, n)
        used.update(id(r) for r in chosen)
        return chosen

    # -- dataset ------------------------------------------------------------

    def build(self) -> None:
        rng = self.rng
        days = [START + dt.timedelta(days=i) for i in range(DAYS)]
        day_weights = [1.3 if d.isoweekday() >= 6 else 1.0 for d in days]

        sales: list[LedgerRow] = []
        for _ in range(N_SALES):
            day = rng.choices(days, weights=day_weights)[0]
            sales.append(
                LedgerRow(
                    store_id=self.store(),
                    ts=self.timestamp(day),
                    amount=self.amount(),
                    card=self.card(),
                    processor_ref=self.ref("ch"),
                    ref_captured=rng.random() < REF_CAPTURE_RATE,
                )
            )

        if self.profile == "stress":
            self._make_regulars(sales)

        used: set[int] = set()

        # Refunds: some days after an earlier sale, same store and card.
        refunds: list[LedgerRow] = []
        refunded = self.pick(
            sales, N_REFUNDS, used, lambda r: r.local_date <= START + dt.timedelta(20)
        )
        for sale in refunded:
            amount = (
                sale.amount if rng.random() < 0.6 else round(sale.amount * rng.uniform(0.2, 0.8))
            )
            refund_day = sale.local_date + dt.timedelta(days=rng.randint(1, 9))
            refunds.append(
                LedgerRow(
                    store_id=sale.store_id,
                    ts=self.timestamp(refund_day),
                    amount=-amount,
                    card=sale.card,
                    processor_ref=self.ref("re"),
                    ref_captured=rng.random() < REF_CAPTURE_RATE,
                    txn_type="refund",
                )
            )
            refunds[-1].raw = {"original": sale}  # temporary link, cleared below

        # Ambiguous pairs: the same card buys the same amount again the same day,
        # neither sale captured a reference, and both settle inside the window.
        ambiguous: list[tuple[LedgerRow, LedgerRow]] = []
        for a in self.pick(
            sales,
            PLANTED["ambiguous_pair"],
            used,
            lambda r: not r.ref_captured and r.ts.astimezone(TZ).hour <= 17,
        ):
            b = LedgerRow(
                store_id=self.store(),
                ts=a.ts + dt.timedelta(hours=rng.randint(1, 3), minutes=rng.randint(0, 59)),
                amount=a.amount,
                card=a.card,
                processor_ref=self.ref("ch"),
                ref_captured=False,
            )
            ambiguous.append((a, b))

        missing_settlement = self.pick(sales, PLANTED["missing_settlement"], used)
        mismatched = self.pick(sales, PLANTED["amount_mismatch"], used, lambda r: r.ref_captured)
        late = self.pick(sales, PLANTED["late_settlement"], used)
        dup_ledger = self.pick(
            sales,
            PLANTED["duplicate_ledger"],
            used,
            (lambda r: True) if self.profile == "stress" else (lambda r: r.ts.second <= 50),
        )
        dup_settlement = self.pick(sales, PLANTED["duplicate_settlement"], used)
        charged_back = self.pick(sales, PLANTED["chargeback"], used)

        # Settle everything that should settle.
        missing_ids = {id(r) for r in missing_settlement}
        late_ids = {id(r) for r in late}
        all_sales = sales + [b for _, b in ambiguous]
        for row in all_sales:
            if id(row) in missing_ids:
                continue
            if id(row) in late_ids:
                self.settle(row, business_days=rng.randint(5, 10))
            else:
                self.settle(row)
        for row in refunds:
            original = row.raw["original"]
            row.raw = None
            s = self.settle(row)
            s.original_ref = original.processor_ref

        # Amount mismatches: the processor settled a slightly different gross.
        for row in mismatched:
            s = row.settlement
            delta = rng.choice([-1, 1]) * rng.randint(1, 500)
            if s.gross + delta <= 0:
                delta = abs(delta)
            s.gross += delta
            s.fee = self.fee(row.store_id, s.gross)
            self.truth.append(
                Truth(
                    "amount_mismatch",
                    [("ledger", row), ("settlement", s)],
                    "AMOUNT_MISMATCH",
                    f"settled gross differs by {delta:+d} cents",
                )
            )

        for row in late:
            days_late = sum(
                1
                for i in range(1, (row.settlement.settled - row.local_date).days + 1)
                if (row.local_date + dt.timedelta(i)).isoweekday() < 6
            )
            self.truth.append(
                Truth(
                    "late_settlement",
                    [("ledger", row), ("settlement", row.settlement)],
                    "LATE_SETTLEMENT",
                    f"settled {days_late} business days after the sale",
                )
            )

        for row in missing_settlement:
            self.truth.append(
                Truth(
                    "missing_settlement",
                    [("ledger", row)],
                    "MISSING_SETTLEMENT",
                    "sale never settled (failed capture)",
                )
            )

        for a, b in ambiguous:
            self.truth.append(
                Truth(
                    "ambiguous_pair",
                    [
                        ("ledger", a),
                        ("ledger", b),
                        ("settlement", a.settlement),
                        ("settlement", b.settlement),
                    ],
                    "AMBIGUOUS_CANDIDATES",
                    "same card, same amount, same day, no reference",
                )
            )

        # Duplicate ledger rows: a POS retry a few seconds later, same minute.
        copies: list[LedgerRow] = []
        for row in dup_ledger:
            copy = LedgerRow(
                store_id=row.store_id,
                ts=row.ts + dt.timedelta(seconds=self._retry_delay(row)),
                amount=row.amount,
                card=row.card,
                processor_ref=row.processor_ref,
                ref_captured=row.ref_captured,
                is_copy=True,
            )
            copies.append(copy)
            self.truth.append(
                Truth(
                    "duplicate_ledger",
                    [("ledger", copy)],
                    "DUPLICATE_LEDGER",
                    "POS retry of an earlier sale in the same minute",
                )
            )

        # Duplicate settlement lines: the processor file repeats a line.
        for row in dup_settlement:
            s = row.settlement
            copy = SettlementRow(s.payment_ref, s.settled, s.gross, s.fee, s.card, is_copy=True)
            self.settlement.append(copy)
            self.truth.append(
                Truth(
                    "duplicate_settlement",
                    [("settlement", copy)],
                    "DUPLICATE_SETTLEMENT",
                    "settlement line repeated in the processor file",
                )
            )

        # Chargebacks: the card holder disputed a sale that settled normally.
        for row in charged_back:
            s = SettlementRow(
                payment_ref=self.ref("cb"),
                settled=add_business_days(row.local_date, rng.randint(10, 20)),
                gross=-row.amount,
                fee=CHARGEBACK_FEE_CENTS,
                card=row.card,
                line_type="chargeback",
                original_ref=row.processor_ref,
            )
            self.settlement.append(s)
            self.truth.append(
                Truth("chargeback", [("settlement", s)], "CHARGEBACK", "disputed sale reversed")
            )

        # Orphan refunds: refunded at the terminal, nothing in the POS, and the
        # processor gives no usable link back to a sale.
        for i in range(PLANTED["orphan_refund"]):
            day = rng.choice(days)
            s = SettlementRow(
                payment_ref=self.ref("re"),
                settled=add_business_days(day, 1),
                gross=-self.amount(),
                fee=0,
                card=self.card(),
                line_type="refund",
                original_ref=None if i % 5 else self.ref("ch"),  # some point at an unknown sale
            )
            self.settlement.append(s)
            self.truth.append(
                Truth(
                    "orphan_refund",
                    [("settlement", s)],
                    "ORPHAN_REFUND",
                    "refund with no link to a known sale",
                )
            )

        # Missing ledger: a sale keyed straight into the processor terminal.
        for _ in range(PLANTED["missing_ledger"]):
            store = self.store()
            gross = self.amount()
            s = SettlementRow(
                payment_ref=self.ref("ch"),
                settled=add_business_days(rng.choice(days), 1),
                gross=gross,
                fee=self.fee(store, gross),
                card=self.card(),
            )
            self.settlement.append(s)
            self.truth.append(
                Truth(
                    "missing_ledger",
                    [("settlement", s)],
                    "MISSING_LEDGER",
                    "manual processor entry with no POS sale",
                )
            )

        self.ledger = all_sales + refunds + copies

        # Assign ids in file order (time order; a copy sorts after its original).
        self.ledger.sort(key=lambda r: (r.ts, r.is_copy))
        for i, row in enumerate(self.ledger, start=1):
            row.ledger_id = f"L{i:06d}"
        self.settlement.sort(key=lambda s: (s.settled, s.payment_ref, s.is_copy))
        for i, s in enumerate(self.settlement, start=1):
            s.settlement_id = f"ST{i:07d}"

        self._add_malformed(days)

    def _make_regulars(self, sales: list[LedgerRow]) -> None:
        """Stress profile: turn about 10% of sales into regulars' repeat purchases."""
        rng = self.rng
        regulars = [
            (self.card(), self.store(), [rng.randint(350, 900), rng.randint(1100, 2400)])
            for _ in range(40)
        ]
        for row in rng.sample(sales, len(sales) // 10):
            card, store, usual = rng.choice(regulars)
            row.card, row.store_id, row.amount = card, store, rng.choice(usual)
            row.regular = True

    def _retry_delay(self, row: LedgerRow) -> int:
        """Seconds between a sale and its duplicate POS row."""
        if self.profile == "stress" and self.rng.random() < 0.25:
            return 60 - row.ts.second + self.rng.randint(0, 20)  # lands in the next minute
        if row.ts.second > 58:
            return 60 - row.ts.second  # stress profile only; next minute, unavoidable
        return self.rng.randint(1, 59 - row.ts.second)

    def _add_malformed(self, days: list[dt.date]) -> None:
        rng = self.rng

        def ledger_raw(i: int, **overrides) -> LedgerRow:
            day = rng.choice(days)
            raw = {
                "ledger_id": f"L9{i:05d}",
                "store_id": self.store(),
                "txn_ts": self.timestamp(day).isoformat(),
                "amount_cents": str(self.amount()),
                "card_last4": self.card(),
                "payment_ref": self.ref("ch"),
                "txn_type": "sale",
            }
            raw.update(overrides)
            return LedgerRow(
                "", dt.datetime.now(TZ), 0, "", "", False, ledger_id=raw["ledger_id"], raw=raw
            )

        def settlement_raw(i: int, **overrides) -> SettlementRow:
            gross = self.amount()
            fee = round(gross * 0.016) + FEE_FIXED_CENTS
            raw = {
                "settlement_id": f"ST9{i:06d}",
                "payment_ref": self.ref("ch"),
                "settled_date": add_business_days(rng.choice(days), 1).isoformat(),
                "gross_cents": str(gross),
                "fee_cents": str(fee),
                "net_cents": str(gross - fee),
                "card_last4": self.card(),
                "line_type": "sale",
                "original_ref": "",
            }
            raw.update(overrides)
            return SettlementRow("", START, 0, 0, "", settlement_id=raw["settlement_id"], raw=raw)

        bad_ledger = [
            ("txn_ts is not a valid timestamp", {"txn_ts": "2026-11-31T10:15:00+11:00"}),
            ("amount_cents is not an integer", {"amount_cents": "12.50"}),
            ("card_last4 missing", {"card_last4": ""}),
            ("unknown txn_type", {"txn_type": "void"}),
            ("store_id missing", {"store_id": ""}),
            ("sale with a negative amount", {"amount_cents": "-1500"}),
        ]
        bad_settlement = [
            ("net_cents is not gross - fee", {"net_cents": "1000"}),
            ("settled_date is not a valid date", {"settled_date": "2026-13-02"}),
            ("payment_ref missing", {"payment_ref": ""}),
            ("gross_cents is not an integer", {"gross_cents": "1,250"}),
        ]
        assert len(bad_ledger) + len(bad_settlement) == PLANTED["malformed"]

        for i, (note, overrides) in enumerate(bad_ledger, start=1):
            row = ledger_raw(i, **overrides)
            self.ledger.insert(rng.randrange(len(self.ledger)), row)
            self.truth.append(Truth("malformed", [("ledger", row)], "QUARANTINED", note))
        for i, (note, overrides) in enumerate(bad_settlement, start=1):
            row = settlement_raw(i, **overrides)
            self.settlement.insert(rng.randrange(len(self.settlement)), row)
            self.truth.append(Truth("malformed", [("settlement", row)], "QUARANTINED", note))

    # -- output -------------------------------------------------------------

    def ledger_records(self):
        for r in self.ledger:
            if r.raw is not None:
                yield [r.raw[c] for c in LEDGER_COLUMNS]
                continue
            yield [
                r.ledger_id,
                r.store_id,
                r.ts.isoformat(),
                r.amount,
                r.card,
                r.processor_ref if r.ref_captured else "",
                r.txn_type,
            ]

    def settlement_records(self):
        for s in self.settlement:
            if s.raw is not None:
                yield [s.raw[c] for c in SETTLEMENT_COLUMNS]
                continue
            yield [
                s.settlement_id,
                s.payment_ref,
                s.settled.isoformat(),
                s.gross,
                s.fee,
                s.gross - s.fee,
                s.card,
                s.line_type,
                s.original_ref or "",
            ]

    def truth_records(self):
        for i, t in enumerate(self.truth, start=1):
            for side, row in t.records:
                record_id = row.ledger_id if side == "ledger" else row.settlement_id
                yield [f"I{i:03d}", t.issue_type, side, record_id, t.reason, t.note]

    def pair_records(self):
        planted = {id(row) for t in self.truth for _, row in t.records}
        for r in self.ledger:
            if r.raw is not None or r.is_copy or r.settlement is None:
                continue
            if id(r) in planted or id(r.settlement) in planted:
                kind = "planted"
            else:
                kind = "clean_ref" if r.ref_captured else "clean_no_ref"
            yield [r.ledger_id, r.settlement.settlement_id, kind]


def _write(path: Path, header: list[str], rows) -> int:
    n = 0
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for row in rows:
            w.writerow(row)
            n += 1
    return n


def generate(out_dir: Path, seed: int = DEFAULT_SEED, profile: str = "standard") -> dict[str, int]:
    """Write ledger.csv, settlement.csv, ground_truth.csv and true_pairs.csv."""
    out_dir.mkdir(parents=True, exist_ok=True)
    g = Generator(seed, profile)
    g.build()
    return {
        "ledger": _write(out_dir / "ledger.csv", LEDGER_COLUMNS, g.ledger_records()),
        "settlement": _write(
            out_dir / "settlement.csv", SETTLEMENT_COLUMNS, g.settlement_records()
        ),
        "ground_truth": _write(
            out_dir / "ground_truth.csv",
            ["issue_id", "issue_type", "side", "record_id", "expected_reason", "note"],
            g.truth_records(),
        ),
        "true_pairs": _write(
            out_dir / "true_pairs.csv", ["ledger_id", "settlement_id", "kind"], g.pair_records()
        ),
    }
