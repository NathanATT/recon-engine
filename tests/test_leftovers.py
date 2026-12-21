from helpers import line, reconcile, sale

TUE = "2026-11-03T10:00:00+11:00"


def test_unpaired_records_become_missing_on_the_other_side(conn, tmp_path):
    ledger = [sale("L1", TUE, 1500, ref="ch_1"), sale("L2", TUE, 2500, card="1111")]
    settlement = [line("S1", "ch_7", "2026-11-04", 990, card="2222")]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert res["L1"]["reason_code"] == "MISSING_SETTLEMENT"
    assert res["L2"]["reason_code"] == "MISSING_SETTLEMENT"
    assert res["S1"]["reason_code"] == "MISSING_LEDGER"
    assert {res[r]["tier"] for r in ("L1", "L2", "S1")} == {"review"}


def test_every_record_gets_exactly_one_result(conn, tmp_path):
    ledger = [sale(f"L{i}", TUE, 1000 + i, ref=f"ch_{i}") for i in range(20)]
    settlement = [line(f"S{i}", f"ch_{i}", "2026-11-04", 1000 + i) for i in range(0, 20, 2)]
    summary, res = reconcile(conn, tmp_path, ledger, settlement)
    n_ledger, n_settlement = conn.execute(
        "SELECT count(ledger_id), count(settlement_id) FROM recon_result WHERE run_id = %s",
        (summary.run_id,),
    ).fetchone()
    assert (n_ledger, n_settlement) == (20, 10)
