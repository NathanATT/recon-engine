from helpers import line, reconcile, sale

SALE_TS = "2026-11-03T10:00:00+11:00"
REFUND_TS = "2026-11-06T12:00:00+11:00"


def test_linked_refund_matches_and_points_at_the_original_sale(conn, tmp_path):
    ledger = [
        sale("L1", SALE_TS, 4000, ref="ch_1"),
        sale("L2", REFUND_TS, -4000, ref="re_1", txn_type="refund"),
    ]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 4000),
        line("S2", "re_1", "2026-11-09", -4000, fee=0, line_type="refund", original_ref="ch_1"),
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert (res["L2"]["settlement_id"], res["L2"]["tier"]) == ("S2", "auto_cleared")
    assert res["L2"]["original_ledger_id"] == "L1"


def test_refund_link_resolves_through_settlement_when_pos_had_no_reference(conn, tmp_path):
    ledger = [
        sale("L1", SALE_TS, 4000, card="4242"),  # no reference captured
        sale("L2", REFUND_TS, -4000, card="4242", txn_type="refund"),
    ]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 4000, card="4242"),
        line(
            "S2",
            "re_1",
            "2026-11-09",
            -4000,
            card="4242",
            fee=0,
            line_type="refund",
            original_ref="ch_1",
        ),
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert res["L2"]["reason_code"] == "MATCHED_BY_TOLERANCE"
    assert res["L2"]["original_ledger_id"] == "L1"


def test_refund_without_a_known_original_is_an_orphan(conn, tmp_path):
    settlement = [
        line("S1", "re_1", "2026-11-09", -2500, fee=0, line_type="refund"),
        line("S2", "re_2", "2026-11-09", -2600, fee=0, line_type="refund", original_ref="ch_x"),
    ]
    _, res = reconcile(conn, tmp_path, [], settlement)
    assert res["S1"]["reason_code"] == res["S2"]["reason_code"] == "ORPHAN_REFUND"
    assert res["S1"]["rule_id"] == "refund.no_original_ref"
    assert res["S2"]["rule_id"] == "refund.unknown_original_ref"


def test_chargeback_goes_to_review_linked_to_its_sale(conn, tmp_path):
    ledger = [sale("L1", SALE_TS, 4000, ref="ch_1")]
    settlement = [
        line("S1", "ch_1", "2026-11-04", 4000),
        line(
            "S2", "cb_1", "2026-11-20", -4000, fee=2500, line_type="chargeback", original_ref="ch_1"
        ),
    ]
    _, res = reconcile(conn, tmp_path, ledger, settlement)
    assert (res["S2"]["tier"], res["S2"]["reason_code"]) == ("review", "CHARGEBACK")
    assert res["S2"]["original_ledger_id"] == "L1"
    assert res["L1"]["tier"] == "auto_cleared"  # the sale itself did settle
