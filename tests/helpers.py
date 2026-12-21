"""Small hand-built fixtures for the SQL steps."""

from __future__ import annotations

import csv
from pathlib import Path

from recon import pipeline
from recon.generate import LEDGER_COLUMNS, SETTLEMENT_COLUMNS


def sale(ledger_id, ts, amount, card="1234", ref=None, store="S1", txn_type="sale"):
    return {
        "ledger_id": ledger_id,
        "store_id": store,
        "txn_ts": ts,
        "amount_cents": amount,
        "card_last4": card,
        "payment_ref": ref or "",
        "txn_type": txn_type,
    }


def line(
    settlement_id, ref, settled, gross, card="1234", fee=None, line_type="sale", original_ref=None
):
    fee = round(abs(gross) * 0.015) + 10 if fee is None else fee
    return {
        "settlement_id": settlement_id,
        "payment_ref": ref,
        "settled_date": settled,
        "gross_cents": gross,
        "fee_cents": fee,
        "net_cents": gross - fee if isinstance(gross, int) and isinstance(fee, int) else "",
        "card_last4": card,
        "line_type": line_type,
        "original_ref": original_ref or "",
    }


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> Path:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def reconcile(conn, tmp_path: Path, ledger: list[dict], settlement: list[dict]):
    """Run the full pipeline on the rows and return results keyed by record."""
    lp = write_csv(tmp_path / "ledger.csv", LEDGER_COLUMNS, ledger)
    sp = write_csv(tmp_path / "settlement.csv", SETTLEMENT_COLUMNS, settlement)
    summary = pipeline.run(conn, lp, sp)
    return summary, results(conn, summary.run_id)


def results(conn, run_id: str) -> dict[str, dict]:
    """{record id: result row}; a paired result appears under both ids."""
    cur = conn.execute(
        "SELECT ledger_id, settlement_id, tier, match_pass, reason_code, rule_id,"
        " amount_diff_cents, days_diff, related_ids, original_ledger_id"
        " FROM recon_result WHERE run_id = %s",
        (run_id,),
    )
    cols = [d.name for d in cur.description]
    out: dict[str, dict] = {}
    for row in cur.fetchall():
        r = dict(zip(cols, row, strict=True))
        for key in (r["ledger_id"], r["settlement_id"]):
            if key:
                out[key] = r
    return out


def reason(res: dict[str, dict], record_id: str) -> str | None:
    """Reason code for a record, or None if it has no result yet."""
    return res.get(record_id, {}).get("reason_code")
