from helpers import line, reconcile, results, sale

TS = "2026-11-03T10:00:00+11:00"


def test_running_twice_gives_identical_results(conn, tmp_path):
    ledger = [sale("L1", TS, 1500, ref="ch_1"), sale("L2", TS, 2500, card="4242")]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1500),
        line("S2", "ch_2", "2026-11-05", 2500, card="4242"),
        line("S3", "ch_3", "2026-11-05", 900),
    ]
    first, res1 = reconcile(conn, tmp_path, ledger, settlement)
    second, res2 = reconcile(conn, tmp_path, ledger, settlement)
    assert first.run_id == second.run_id
    assert res1 == res2 == results(conn, first.run_id)
    n_runs = conn.execute("SELECT count(*) FROM recon_run").fetchone()[0]
    assert n_runs == 1
