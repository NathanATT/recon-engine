from helpers import line, reconcile, sale

TUE = "2026-11-03T10:00:00+11:00"


def test_reference_match_with_different_gross_is_flagged(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", TUE, 1500, ref="ch_1")],
        [line("S1", "ch_1", "2026-11-04", 1450)],
    )
    r = res["L1"]
    assert (r["settlement_id"], r["tier"], r["match_pass"], r["reason_code"]) == (
        "S1",
        "flagged",
        "2",
        "AMOUNT_MISMATCH",
    )
    assert r["amount_diff_cents"] == -50
