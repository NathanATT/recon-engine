"""Database connection and SQL file helpers."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg

DEFAULT_URL = "postgresql://postgres:postgres@localhost:5432/recon"
SQL_DIR = Path(os.environ.get("RECON_SQL_DIR", Path(__file__).resolve().parents[2] / "sql"))


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_URL)


def connect(url: str | None = None) -> psycopg.Connection:
    return psycopg.connect(url or database_url())


def sql_file(name: str) -> str:
    return (SQL_DIR / name).read_text()


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(sql_file("00_schema.sql"))
    conn.commit()
