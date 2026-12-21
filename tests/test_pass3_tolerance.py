from helpers import line, reason, reconcile, sale

TUE = "2026-11-03T10:00:00+11:00"
TUE_LATER = "2026-11-03T15:00:00+11:00"


def test_unique_candidate_without_reference_is_flagged(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", TUE, 1500, card="4242")],
        [line("S1", "ch_9", "2026-11-04", 1500, card="4242")],
    )
    r = res["L1"]
    assert (r["settlement_id"], r["tier"], r["match_pass"], r["reason_code"]) == (
        "S1",
        "flagged",
        "3",
        "MATCHED_BY_TOLERANCE",
    )


def test_unique_candidate_settled_late_is_flagged_late(conn, tmp_path):
    _, res = reconcile(
        conn,
        tmp_path,
        [sale("L1", TUE, 1500, card="4242")],
        [line("S1", "ch_9", "2026-11-12", 1500, card="4242")],
    )
    assert (res["L1"]["reason_code"], res["L1"]["days_diff"]) == ("LATE_SETTLEMENT", 7)


def test_different_card_amount_or_window_never_matches(conn, tmp_path):
    ledger = [sale("L1", TUE, 1500, card="4242")]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1500, card="4243"),  # other card
        line("S2", "ch_2", "2026-11-04", 1501, card="4242"),  # other amount
        line("S3", "ch_3", "2026-11-20", 1500, card="4242"),  # 13 business days later
        line("S4", "ch_4", "2026-11-02", 1500, card="4242"),  # before the sale
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert reason(res, "L1") not in ("MATCHED_BY_TOLERANCE", "LATE_SETTLEMENT")


def test_line_whose_reference_belongs_to_another_sale_is_not_offered(conn, tmp_path):
    ledger = [
        sale("L1", TUE, 1500, card="4242", ref="ch_1"),
        sale("L2", TUE_LATER, 1500, card="4242"),
    ]
    # S1 is L1's payment (it shares L1's reference); L2 must not take it.
    _, res = reconcile(
        conn, tmp_path, ledger, [line("S1", "ch_1", "2026-11-12", 1500, card="4242")]
    )
    assert res["S1"]["ledger_id"] == "L1"
    assert reason(res, "L2") != "MATCHED_BY_TOLERANCE"


def test_nearest_of_two_candidates_is_not_accepted(conn, tmp_path):
    ledger = [sale("L1", TUE, 1500, card="4242")]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1500, card="4242"),  # 1 day
        line("S2", "ch_2", "2026-11-06", 1500, card="4242"),  # 3 days
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert res.get("L1", {}).get("match_pass") != "3"
