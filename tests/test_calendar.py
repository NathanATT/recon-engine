import datetime as dt

import pytest


@pytest.mark.parametrize(
    ("d_from", "d_to", "expected"),
    [
        ("2026-11-03", "2026-11-03", 0),  # same day
        ("2026-11-03", "2026-11-04", 1),  # Tue -> Wed
        ("2026-11-06", "2026-11-09", 1),  # Fri -> Mon skips the weekend
        ("2026-11-07", "2026-11-09", 1),  # Sat -> Mon
        ("2026-11-06", "2026-11-13", 5),  # one working week
        ("2026-11-09", "2026-11-06", -1),  # settled before the sale
    ],
)
def test_business_days_between(conn, d_from, d_to, expected):
    got = conn.execute(
        "SELECT business_days_between(%s::date, %s::date)", (d_from, d_to)
    ).fetchone()[0]
    assert got == expected


def test_sale_date_uses_melbourne_calendar(conn):
    # 23:30 UTC on 2 Nov is 10:30 on 3 Nov in Melbourne (AEDT, UTC+11).
    got = conn.execute("SELECT sale_date('2026-11-02T23:30:00Z'::timestamptz)").fetchone()[0]
    assert got == dt.date(2026, 11, 3)
