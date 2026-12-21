"""Run the reconciliation: load CSVs, then execute the SQL steps in order.

All of the matching logic lives in sql/. This module only stages the files,
sets the run id and runs each step inside one transaction.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from recon import db

LEDGER_COLUMNS = "ledger_id, store_id, txn_ts, amount_cents, card_last4, payment_ref, txn_type"
SETTLEMENT_COLUMNS = (
    "settlement_id, payment_ref, settled_date, gross_cents, fee_cents, net_cents,"
    " card_last4, line_type, original_ref"
)


@dataclass
class RunSummary:
    run_id: str
    ledger_rows: int
    settlement_rows: int
    by_tier: dict[str, int]
    by_reason: dict[str, int]
    step_ms: dict[str, float] = field(default_factory=dict)

    @property
    def total_ms(self) -> float:
        return sum(self.step_ms.values())


def step_files() -> list[Path]:
    """Pipeline steps are the SQL files numbered 10 to 89, run in file-name order."""
    return sorted(p for p in db.SQL_DIR.glob("*.sql") if 10 <= int(p.name[:2]) < 90)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_run_id(ledger_sha: str, settlement_sha: str) -> str:
    """Same inputs and same rules give the same run id (NFR2)."""
    h = hashlib.sha256()
    h.update(ledger_sha.encode())
    h.update(settlement_sha.encode())
    for p in step_files():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def _copy(cur: psycopg.Cursor, table: str, columns: str, path: Path) -> None:
    with (
        path.open("rb") as f,
        cur.copy(f"COPY {table} ({columns}) FROM STDIN WITH (FORMAT csv, HEADER true)") as copy,
    ):
        while chunk := f.read(1 << 16):
            copy.write(chunk)


def run(conn: psycopg.Connection, ledger: Path, settlement: Path) -> RunSummary:
    db.apply_schema(conn)
    ledger_sha, settlement_sha = sha256_file(ledger), sha256_file(settlement)
    run_id = make_run_id(ledger_sha, settlement_sha)
    timings: dict[str, float] = {}

    with conn.transaction(), conn.cursor() as cur:
        t0 = time.perf_counter()
        cur.execute(
            "TRUNCATE stg_ledger, stg_settlement, ledger_txn, settlement_line RESTART IDENTITY"
        )
        cur.execute("DELETE FROM quarantine WHERE run_id = %s", (run_id,))
        cur.execute("DELETE FROM recon_run WHERE run_id = %s", (run_id,))  # cascades to results
        cur.execute(
            "INSERT INTO recon_run (run_id, ledger_sha256, settlement_sha256) VALUES (%s, %s, %s)",
            (run_id, ledger_sha, settlement_sha),
        )
        cur.execute("SELECT set_config('recon.run_id', %s, false)", (run_id,))
        _copy(cur, "stg_ledger", LEDGER_COLUMNS, ledger)
        _copy(cur, "stg_settlement", SETTLEMENT_COLUMNS, settlement)
        timings["00_load_csv"] = (time.perf_counter() - t0) * 1000

        for path in step_files():
            t = time.perf_counter()
            cur.execute(path.read_text())
            timings[path.stem] = (time.perf_counter() - t) * 1000

        cur.execute(
            """
            UPDATE recon_run SET
              ledger_rows = (SELECT count(*) FROM stg_ledger),
              settlement_rows = (SELECT count(*) FROM stg_settlement),
              as_of_date = (SELECT max(d) FROM (
                  SELECT max(sale_date(txn_ts)) AS d FROM ledger_txn
                  UNION ALL SELECT max(settled_date) FROM settlement_line) x),
              finished_at = now()
            WHERE run_id = %s
            RETURNING ledger_rows, settlement_rows
            """,
            (run_id,),
        )
        ledger_rows, settlement_rows = cur.fetchone()
        by_tier = dict(
            cur.execute(
                "SELECT tier, count(*) FROM recon_result WHERE run_id = %s GROUP BY tier",
                (run_id,),
            ).fetchall()
        )
        by_reason = dict(
            cur.execute(
                "SELECT coalesce(reason_code, '(auto-cleared)'), count(*) FROM recon_result"
                " WHERE run_id = %s GROUP BY 1 ORDER BY 2 DESC",
                (run_id,),
            ).fetchall()
        )

    return RunSummary(run_id, ledger_rows, settlement_rows, by_tier, by_reason, timings)
