"""Export the scorecard views to JSON (and a .js wrapper for file:// viewing)."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import psycopg


def _rows(conn: psycopg.Connection, sql: str) -> list[dict]:
    cur = conn.execute(sql)
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def _default(o):
    if isinstance(o, Decimal):
        return float(o) if o % 1 else int(o)
    if isinstance(o, dt.date | dt.datetime):
        return o.isoformat()
    raise TypeError(type(o))


# Every ORDER BY ends in a unique key and uses the C collation, so the export is
# byte-identical on any PostgreSQL server (CI checks this).


def build(conn: psycopg.Connection, eval_json: Path | None = None) -> dict:
    run = _rows(conn, "SELECT run_id, ledger_rows, settlement_rows, as_of_date FROM latest_run")
    if not run:
        raise RuntimeError("No finished run found. Run `recon run` first.")
    data = {
        "run": run[0],
        "tiers": _rows(
            conn, 'SELECT * FROM v_tier_summary ORDER BY records DESC, tier COLLATE "C"'
        ),
        "reasons": _rows(
            conn,
            'SELECT * FROM v_exceptions_by_reason ORDER BY records DESC, reason_code COLLATE "C"',
        ),
        "stores": _rows(
            conn,
            "SELECT * FROM v_unreconciled_by_store"
            ' ORDER BY review_value_cents DESC, store_id COLLATE "C"',
        ),
        "age": _rows(
            conn, "SELECT bucket, records, value_cents FROM v_exception_age ORDER BY sort_key"
        ),
        "exceptions": _rows(
            conn,
            "SELECT side, record_id, tier, match_pass, reason_code, rule_id, store_id, event_date,"
            " amount_cents, partner_id, amount_diff_cents, days_diff, related_ids,"
            " original_ledger_id FROM v_result_records WHERE tier <> 'auto_cleared'"
            ' ORDER BY tier COLLATE "C" DESC, reason_code COLLATE "C", side COLLATE "C",'
            ' record_id COLLATE "C", result_id',
        ),
    }
    if eval_json and eval_json.exists():
        ev = json.loads(eval_json.read_text())
        if ev.get("run_id") == data["run"]["run_id"]:
            data["eval"] = {
                k: ev[k]
                for k in (
                    "match_rate",
                    "auto_clear_rate",
                    "wrongly_cleared",
                    "wrong_pairs_cleared",
                    "codes",
                    "goals",
                )
            }
    return data


def write(data: dict, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, default=_default, separators=(",", ":"))
    out.write_text(text + "\n")
    # Same data as a script, so index.html also works when opened from disk.
    out.with_suffix(".js").write_text(f"window.RECON_DATA = {text};\n")
