from helpers import line, reconcile, sale

MORNING = "2026-11-03T10:00:00+11:00"
AFTERNOON = "2026-11-03T15:00:00+11:00"


def test_same_card_same_amount_twice_in_a_day_goes_to_review(conn, tmp_path):
    ledger = [sale("L1", MORNING, 1500, card="4242"), sale("L2", AFTERNOON, 1500, card="4242")]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1500, card="4242"),
        line("S2", "ch_2", "2026-11-05", 1500, card="4242"),
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    for rid in ("L1", "L2", "S1", "S2"):
        assert (res[rid]["tier"], res[rid]["match_pass"], res[rid]["reason_code"]) == (
            "review",
            "4",
            "AMBIGUOUS_CANDIDATES",
        )
    assert res["L1"]["related_ids"] == ["S1", "S2"]  # nearest first
    assert res["L1"]["days_diff"] == 1


def test_one_sale_two_lines_marks_all_three(conn, tmp_path):
    ledger = [sale("L1", MORNING, 1500, card="4242")]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1500, card="4242"),
        line("S2", "ch_2", "2026-11-04", 1500, card="4242"),
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert {res[r]["reason_code"] for r in ("L1", "S1", "S2")} == {"AMBIGUOUS_CANDIDATES"}


def test_reference_shared_by_two_open_sales_is_ambiguous(conn, tmp_path):
    # Two sales a few minutes apart (so not caught as duplicates) carry the same reference.
    ledger = [
        sale("L1", MORNING, 1500, ref="ch_1"),
        sale("L2", "2026-11-03T10:07:00+11:00", 1500, ref="ch_1"),
    ]
    _, res = reconcile(conn, tmp_path, ledger, [line("S1", "ch_1", "2026-11-04", 1500)])
    assert {res[r]["rule_id"] for r in ("L1", "L2", "S1")} == {"pass4.ambiguous_ref"}
    assert all(res[r]["tier"] != "auto_cleared" for r in ("L1", "L2", "S1"))
