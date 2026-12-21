"""Test fixtures. Each test gets a freshly emptied database (DATABASE_URL)."""

from __future__ import annotations

import pytest

from recon import db


@pytest.fixture()
def conn():
    with db.connect() as c:
        db.apply_schema(c)
        with c.cursor() as cur:
            cur.execute(
                "TRUNCATE stg_ledger, stg_settlement, ledger_txn, settlement_line, quarantine,"
                " recon_result, recon_run RESTART IDENTITY CASCADE"
            )
        c.commit()
        yield c
