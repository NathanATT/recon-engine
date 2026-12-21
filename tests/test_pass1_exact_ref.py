from helpers import line, reconcile, sale

TUE = "2026-11-03T10:00:00+11:00"
FRI = "2026-11-06T16:00:00+11:00"


def test_exact_reference_and_amount_auto_clears(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", TUE, 1500, ref="ch_1")],
        [line("S1", "ch_1", "2026-11-05", 1500)],
    )
    r = res["L1"]
    assert (r["settlement_id"], r["tier"], r["match_pass"], r["reason_code"]) == (
        "S1",
        "auto_cleared",
        "1",
        None,
    )
    assert r["days_diff"] == 2


def test_friday_sale_settled_on_wednesday_is_inside_the_window(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", FRI, 1500, ref="ch_1")],
        [line("S1", "ch_1", "2026-11-11", 1500)],
    )
    assert res["L1"]["tier"] == "auto_cleared"
    assert res["L1"]["days_diff"] == 3


def test_late_settlement_is_flagged_not_cleared(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", TUE, 1500, ref="ch_1")],
        [line("S1", "ch_1", "2026-11-12", 1500)],
    )
    r = res["L1"]
    assert (r["tier"], r["reason_code"], r["days_diff"]) == ("flagged", "LATE_SETTLEMENT", 7)


def test_reference_on_a_different_line_type_does_not_match(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", TUE, 1500, ref="ch_1")],
        [line("S1", "ch_1", "2026-11-04", -1500, line_type="refund")],
    )
    assert res["L1"]["reason_code"] == "MISSING_SETTLEMENT"
    assert res["S1"]["reason_code"] == "ORPHAN_REFUND"  # a refund with no original_ref
