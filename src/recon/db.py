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


def schema_files() -> list[Path]:
    """Schema and views: SQL files numbered below 10 or from 90 up."""
    return sorted(p for p in SQL_DIR.glob("*.sql") if not 10 <= int(p.name[:2]) < 90)


def apply_schema(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        for path in schema_files():
            cur.execute(path.read_text())
    conn.commit()
