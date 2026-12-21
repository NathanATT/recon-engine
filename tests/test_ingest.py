from helpers import line, reconcile, sale

TS = "2026-11-03T10:00:00+11:00"


def test_bad_rows_are_quarantined_with_a_reason(conn, tmp_path):
    ledger = [
        sale("L1", TS, 1000, ref="ch_1"),
        sale("L2", "2026-11-31T10:00:00+11:00", 1000),
        sale("L3", TS, "12.50"),
        sale("L4", TS, 1000, card="12"),
        sale("L5", TS, 1000, txn_type="void"),
        sale("L6", TS, -500),
        sale("L1", TS, 2000),
    ]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1000),
        line("S2", "ch_2", "2026-11-04", 1000, fee=25) | {"net_cents": 1},
        line("S3", "", "2026-11-04", 1000),
        line("S4", "ch_4", "2026-11-04", "1,250", fee=25),
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    reasons = dict(
        conn.execute("SELECT src_line, reason FROM quarantine WHERE source = 'ledger'").fetchall()
    )
    assert reasons == {
        2: "txn_ts is not a valid timestamp",
        3: "amount_cents is not an integer",
        4: "card_last4 missing or not 4 digits",
        5: "unknown txn_type",
        6: "sale with a non-positive amount",
        7: "ledger_id repeated",
    }
    for rid in ("L2", "L3", "L4", "L5", "L6", "S2", "S3", "S4"):
        assert res[rid]["reason_code"] == "QUARANTINED"
        assert res[rid]["tier"] == "review"
    s_reasons = {
        r[0] for r in conn.execute("SELECT reason FROM quarantine WHERE source = 'settlement'")
    }
    assert s_reasons == {
        "net_cents is not gross - fee",
        "payment_ref missing",
        "gross_cents is not an integer",
    }


def test_nothing_is_dropped(conn, tmp_path):
    ledger = [sale("L1", TS, 1000), sale("L2", "not a time", 1000), sale("L3", TS, "x")]
    reconcile(conn, tmp_path, ledger, [])
    staged, loaded, quarantined = conn.execute(
        "SELECT (SELECT count(*) FROM stg_ledger), (SELECT count(*) FROM ledger_txn),"
        " (SELECT count(*) FROM quarantine WHERE source = 'ledger')"
    ).fetchone()
    assert staged == loaded + quarantined == 3
