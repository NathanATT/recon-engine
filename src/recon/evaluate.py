"""Score a reconciliation run against the generator's ground truth.

For every planted reason code: precision and recall over individual records
(a paired result counts for both its ledger row and its settlement line).
On top of that, the hard checks: no planted record and no wrong pair may be
auto-cleared, clean pairs must come back as the right pair, and every
non-cleared record must carry a reason code and the rule that produced it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
import psycopg

PLANTED_CODES = [
    "DUPLICATE_LEDGER",
    "DUPLICATE_SETTLEMENT",
    "AMOUNT_MISMATCH",
    "LATE_SETTLEMENT",
    "MISSING_SETTLEMENT",
    "MISSING_LEDGER",
    "ORPHAN_REFUND",
    "CHARGEBACK",
    "AMBIGUOUS_CANDIDATES",
    "QUARANTINED",
]
TARGET_PRECISION = 0.90
TARGET_RECALL = 0.95
TARGET_CLEAN_PAIRS = 0.99


@dataclass
class CodeScore:
    code: str
    planted: int
    predicted: int
    true_positive: int

    @property
    def precision(self) -> float | None:
        return self.true_positive / self.predicted if self.predicted else None

    @property
    def recall(self) -> float | None:
        return self.true_positive / self.planted if self.planted else None

    @property
    def passes(self) -> bool:
        return (self.precision or 0) >= TARGET_PRECISION and (self.recall or 0) >= TARGET_RECALL


@dataclass
class EvalResult:
    run_id: str
    records: int
    by_tier: dict[str, int]
    paired_records: int
    codes: list[CodeScore]
    wrongly_cleared: int
    wrong_pairs_cleared: int
    wrong_pairs_flagged: int
    clean_ref_pairs: int
    clean_ref_auto_cleared: int
    clean_no_ref_pairs: int
    clean_no_ref_matched: int
    non_cleared: int
    non_cleared_explained: int

    @property
    def match_rate(self) -> float:
        return self.paired_records / self.records

    @property
    def auto_clear_rate(self) -> float:
        return self.by_tier.get("auto_cleared", 0) / self.records

    @property
    def clean_pairs_correct(self) -> float:
        total = self.clean_ref_pairs + self.clean_no_ref_pairs
        return (self.clean_ref_auto_cleared + self.clean_no_ref_matched) / total

    @property
    def explained_rate(self) -> float:
        return self.non_cleared_explained / self.non_cleared if self.non_cleared else 1.0

    def goals(self) -> list[tuple[str, str, str, bool]]:
        """(goal, target, actual, met) for the README and --strict."""
        worst_p = min((c.precision or 0) for c in self.codes)
        worst_r = min((c.recall or 0) for c in self.codes)
        return [
            (
                "Clean pairs matched to the right partner",
                "≥ 99%",
                pct(self.clean_pairs_correct),
                self.clean_pairs_correct >= TARGET_CLEAN_PAIRS,
            ),
            (
                "Planted issues found (worst reason code)",
                "recall ≥ 95%, precision ≥ 90%",
                f"recall {pct(worst_r)}, precision {pct(worst_p)}",
                all(c.passes for c in self.codes),
            ),
            (
                "Planted records or wrong pairs auto-cleared",
                "0",
                str(self.wrongly_cleared + self.wrong_pairs_cleared),
                self.wrongly_cleared + self.wrong_pairs_cleared == 0,
            ),
            (
                "Exceptions with a reason code and rule",
                "100%",
                pct(self.explained_rate),
                self.explained_rate == 1.0,
            ),
        ]

    @property
    def all_goals_met(self) -> bool:
        return all(met for *_, met in self.goals())

    @property
    def safety_goals_met(self) -> bool:
        """Nothing wrongly auto-cleared and every exception explained."""
        return all(met for *_, met in self.goals()[2:])

    def to_dict(self) -> dict:
        d = asdict(self)
        d["codes"] = [
            asdict(c) | {"precision": c.precision, "recall": c.recall} for c in self.codes
        ]
        d["match_rate"] = self.match_rate
        d["auto_clear_rate"] = self.auto_clear_rate
        d["clean_pairs_correct"] = self.clean_pairs_correct
        d["goals"] = [
            {"goal": g, "target": t, "actual": a, "met": m} for g, t, a, m in self.goals()
        ]
        return d


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def latest_run_id(conn: psycopg.Connection) -> str:
    row = conn.execute(
        "SELECT run_id FROM recon_run WHERE finished_at IS NOT NULL"
        " ORDER BY finished_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise RuntimeError("No finished run found. Run `recon run` first.")
    return row[0]


def load_results(conn: psycopg.Connection, run_id: str) -> pd.DataFrame:
    cur = conn.execute(
        "SELECT ledger_id, settlement_id, tier, match_pass, reason_code, rule_id"
        " FROM recon_result WHERE run_id = %s ORDER BY result_id",
        (run_id,),
    )
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])


def score(
    run_id: str, records: int, results: pd.DataFrame, truth: pd.DataFrame, pairs: pd.DataFrame
) -> EvalResult:
    # One row per record: (side, record_id) -> its result.
    long = pd.concat(
        [
            results.dropna(subset=["ledger_id"]).assign(
                side="ledger", record_id=lambda d: d.ledger_id
            ),
            results.dropna(subset=["settlement_id"]).assign(
                side="settlement", record_id=lambda d: d.settlement_id
            ),
        ]
    )
    predicted = {
        (s, r): code
        for s, r, code in long[["side", "record_id", "reason_code"]].itertuples(index=False)
    }
    tier_of = {(s, r): t for s, r, t in long[["side", "record_id", "tier"]].itertuples(index=False)}
    planted = {
        (s, r): code
        for s, r, code in truth[["side", "record_id", "expected_reason"]].itertuples(index=False)
    }

    codes = []
    for code in PLANTED_CODES:
        p = {k for k, v in planted.items() if v == code}
        q = {k for k, v in predicted.items() if v == code}
        codes.append(CodeScore(code, len(p), len(q), len(p & q)))

    wrongly_cleared = sum(1 for k in planted if tier_of.get(k) == "auto_cleared")

    true_pairs = set(pairs[["ledger_id", "settlement_id"]].itertuples(index=False, name=None))
    paired = results.dropna(subset=["ledger_id", "settlement_id"])
    wrong = paired[
        [
            (lid, sid) not in true_pairs
            for lid, sid in paired[["ledger_id", "settlement_id"]].itertuples(index=False)
        ]
    ]

    pair_result = {
        (lid, sid): (tier, code)
        for lid, sid, tier, code in paired[
            ["ledger_id", "settlement_id", "tier", "reason_code"]
        ].itertuples(index=False)
    }
    clean_ref = pairs[pairs.kind == "clean_ref"]
    clean_no_ref = pairs[pairs.kind == "clean_no_ref"]
    ref_ok = sum(
        1
        for k in clean_ref[["ledger_id", "settlement_id"]].itertuples(index=False, name=None)
        if pair_result.get(k, (None,))[0] == "auto_cleared"
    )
    no_ref_ok = sum(
        1
        for k in clean_no_ref[["ledger_id", "settlement_id"]].itertuples(index=False, name=None)
        if pair_result.get(k) == ("flagged", "MATCHED_BY_TOLERANCE")
    )

    non_cleared = results[results.tier != "auto_cleared"]
    explained = non_cleared[non_cleared.reason_code.notna() & non_cleared.rule_id.notna()]

    by_tier = long.groupby("tier").size().to_dict()
    # Quarantined rows whose id could not be kept still count as records.
    unkeyed = results[results.ledger_id.isna() & results.settlement_id.isna()]
    for tier, n in unkeyed.groupby("tier").size().items():
        by_tier[tier] = by_tier.get(tier, 0) + n

    return EvalResult(
        run_id=run_id,
        records=records,
        by_tier={k: int(by_tier.get(k, 0)) for k in ("auto_cleared", "flagged", "review")},
        paired_records=2 * len(paired),
        codes=codes,
        wrongly_cleared=wrongly_cleared,
        wrong_pairs_cleared=int((wrong.tier == "auto_cleared").sum()),
        wrong_pairs_flagged=int((wrong.tier == "flagged").sum()),
        clean_ref_pairs=len(clean_ref),
        clean_ref_auto_cleared=ref_ok,
        clean_no_ref_pairs=len(clean_no_ref),
        clean_no_ref_matched=no_ref_ok,
        non_cleared=len(non_cleared),
        non_cleared_explained=len(explained),
    )


def evaluate(
    conn: psycopg.Connection, truth_path: Path, pairs_path: Path, run_id: str | None = None
) -> EvalResult:
    run_id = run_id or latest_run_id(conn)
    ledger_rows, settlement_rows, ledger_sha = conn.execute(
        "SELECT ledger_rows, settlement_rows, ledger_sha256 FROM recon_run WHERE run_id = %s",
        (run_id,),
    ).fetchone()
    # Guard against scoring a run against another dataset's ground truth.
    ledger_csv = truth_path.parent / "ledger.csv"
    if ledger_csv.exists() and hashlib.sha256(ledger_csv.read_bytes()).hexdigest() != ledger_sha:
        raise RuntimeError(
            f"Run {run_id} was not made from {ledger_csv}. Run `recon run` on that dataset first."
        )
    truth = pd.read_csv(truth_path, dtype=str)
    pairs = pd.read_csv(pairs_path, dtype=str)
    return score(run_id, ledger_rows + settlement_rows, load_results(conn, run_id), truth, pairs)


# -- reporting --------------------------------------------------------------


def summary_table(r: EvalResult) -> str:
    rows = [
        ("Records reconciled (ledger + settlement)", f"{r.records:,}"),
        ("Auto-cleared", f"{r.by_tier['auto_cleared']:,} ({pct(r.auto_clear_rate)})"),
        ("Flagged (matched, needs a glance)", f"{r.by_tier['flagged']:,}"),
        ("Review (exception)", f"{r.by_tier['review']:,}"),
        ("Match rate (records paired with a partner)", pct(r.match_rate)),
        ("Clean pairs matched to the right partner", pct(r.clean_pairs_correct)),
        ("Planted records wrongly auto-cleared", str(r.wrongly_cleared)),
        (
            "Wrong pairs auto-cleared / flagged",
            f"{r.wrong_pairs_cleared} / {r.wrong_pairs_flagged}",
        ),
    ]
    lines = ["| Metric | Result |", "| --- | ---: |"]
    lines += [f"| {a} | {b} |" for a, b in rows]
    return "\n".join(lines)


def codes_table(r: EvalResult) -> str:
    lines = [
        "| Reason code | Planted records | Predicted | Correct | Precision | Recall |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for c in r.codes:
        lines.append(
            f"| `{c.code}` | {c.planted} | {c.predicted} | {c.true_positive} |"
            f" {pct(c.precision)} | {pct(c.recall)} |"
        )
    return "\n".join(lines)


def goals_table(r: EvalResult) -> str:
    lines = ["| Goal | Target | Result | Met |", "| --- | --- | --- | :---: |"]
    for goal, target, actual, met in r.goals():
        lines.append(f"| {goal} | {target} | {actual} | {'yes' if met else 'no'} |")
    return "\n".join(lines)


def render_markdown(r: EvalResult, dataset: str = "data") -> str:
    return f"""# Eval results: `{dataset}`

Generated by `recon eval` for run `{r.run_id}` on the seed 20261221 dataset in `{dataset}/`.
Do not edit by hand; CI regenerates this file and fails if it changes.

## Summary

{summary_table(r)}

## Goals

{goals_table(r)}

## Planted issues by reason code

Precision and recall are counted per record: a planted ambiguous pair is four
records (two sales, two settlement lines), an amount mismatch is two.

{codes_table(r)}

## Clean pairs

| Kind | Pairs | Matched as expected | Rate |
| --- | ---: | ---: | ---: |
| With a captured reference (expected: auto-cleared) | {r.clean_ref_pairs:,} | \
{r.clean_ref_auto_cleared:,} | {pct(r.clean_ref_auto_cleared / r.clean_ref_pairs)} |
| No reference (expected: flagged `MATCHED_BY_TOLERANCE`) | {r.clean_no_ref_pairs:,} | \
{r.clean_no_ref_matched:,} | {pct(r.clean_no_ref_matched / r.clean_no_ref_pairs)} |

Pass 3 matches are flagged, never auto-cleared, by design: a pairing made on
card last 4 and amount alone is shown to a person even when it is unique.

## Explainability

{r.non_cleared_explained:,} of {r.non_cleared:,} non-cleared results carry a reason code and the
rule id that produced it ({pct(r.explained_rate)}).
"""


def update_readme(readme: Path, r: EvalResult) -> bool:
    """Replace the block between the eval markers in the README, if present."""
    text = readme.read_text()
    block = f"<!-- eval:start -->\n{summary_table(r)}\n\n{codes_table(r)}\n<!-- eval:end -->"
    new, n = re.subn(r"<!-- eval:start -->.*?<!-- eval:end -->", block, text, flags=re.S)
    if n:
        readme.write_text(new)
    return bool(n)


def write_outputs(r: EvalResult, out_md: Path, out_json: Path, dataset: str = "data") -> None:
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(render_markdown(r, dataset))
    out_json.write_text(json.dumps(r.to_dict(), indent=2) + "\n")
