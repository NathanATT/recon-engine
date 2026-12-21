"""Test fixtures.

Tests run against a separate database (TEST_DATABASE_URL, default: the
DATABASE_URL server with database recon_test) so they never touch real runs.
Each test gets freshly emptied tables.
"""

from __future__ import annotations

import os

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from recon import db


def _test_url() -> str:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    return make_conninfo(db.database_url(), dbname="recon_test")


@pytest.fixture(scope="session")
def test_url() -> str:
    url = _test_url()
    name = conninfo_to_dict(url)["dbname"]
    with psycopg.connect(make_conninfo(url, dbname="postgres"), autocommit=True) as admin:
        exists = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            admin.execute(f'CREATE DATABASE "{name}"')
    return url


@pytest.fixture()
def conn(test_url):
    with db.connect(test_url) as c:
        db.apply_schema(c)
        with c.cursor() as cur:
            cur.execute(
                "TRUNCATE stg_ledger, stg_settlement, ledger_txn, settlement_line, quarantine,"
                " recon_result, recon_run RESTART IDENTITY CASCADE"
            )
        c.commit()
        yield c
