from helpers import line, reason, reconcile, sale


def test_same_minute_copy_is_a_duplicate_and_the_first_is_kept(conn, tmp_path):
    ledger = [
        sale("L1", "2026-11-03T10:00:05+11:00", 1500, ref="ch_1"),
        sale("L2", "2026-11-03T10:00:41+11:00", 1500, ref="ch_1"),  # POS retry
    ]
    _, res = reconcile(conn, tmp_path, ledger, [line("S1", "ch_1", "2026-11-04", 1500)])
    assert res["L2"]["reason_code"] == "DUPLICATE_LEDGER"
    assert res["L2"]["related_ids"] == ["L1"]
    assert reason(res, "L1") != "DUPLICATE_LEDGER"


def test_retry_across_a_minute_boundary_is_still_a_duplicate(conn, tmp_path):
    ledger = [
        sale("L1", "2026-11-03T10:00:58+11:00", 1500),
        sale("L2", "2026-11-03T10:01:04+11:00", 1500),
    ]
    _, res = reconcile(conn, tmp_path, ledger, [])
    assert reason(res, "L2") == "DUPLICATE_LEDGER"
    assert reason(res, "L1") != "DUPLICATE_LEDGER"


def test_later_purchase_other_card_or_other_reference_is_not_a_duplicate(conn, tmp_path):
    ledger = [
        sale("L1", "2026-11-03T10:00:50+11:00", 1500),
        sale("L2", "2026-11-03T10:02:10+11:00", 1500),  # 80 seconds later
        sale("L3", "2026-11-03T10:00:55+11:00", 1500, card="9999"),  # other card
        sale("L4", "2026-11-03T11:00:00+11:00", 900, ref="ch_a"),
        sale("L5", "2026-11-03T11:00:20+11:00", 900, ref="ch_b"),  # two real payments
    ]
    _, res = reconcile(conn, tmp_path, ledger, [])
    assert all(reason(res, i) != "DUPLICATE_LEDGER" for i in ("L1", "L2", "L3", "L4", "L5"))


def test_repeated_settlement_reference_is_a_duplicate(conn, tmp_path):
    settlement = [
        line("S1", "ch_1", "2026-11-04", 1500),
        line("S2", "ch_1", "2026-11-04", 1500),
    ]
    _, res = reconcile(conn, tmp_path, [], settlement)
    assert res["S2"]["reason_code"] == "DUPLICATE_SETTLEMENT"
    assert res["S2"]["related_ids"] == ["S1"]
    assert reason(res, "S1") != "DUPLICATE_SETTLEMENT"
