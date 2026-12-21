import pandas as pd

from recon.evaluate import score

RESULT_COLS = ["ledger_id", "settlement_id", "tier", "match_pass", "reason_code", "rule_id"]


def frame(rows, cols):
    return pd.DataFrame(rows, columns=cols)


def test_scores_codes_per_record_and_counts_wrong_clears():
    results = frame(
        [
            ("L1", "S1", "auto_cleared", "1", None, "pass1.exact_ref"),
            ("L2", "S2", "auto_cleared", "1", None, "pass1.exact_ref"),  # L2 was planted
            ("L3", None, "review", "none", "MISSING_SETTLEMENT", "leftover.no_settlement"),
            ("L4", None, "review", "none", "MISSING_SETTLEMENT", "leftover.no_settlement"),
            ("L5", "S5", "flagged", "3", "MATCHED_BY_TOLERANCE", "pass3.tolerance_unique"),
        ],
        RESULT_COLS,
    )
    truth = frame(
        [
            ("I1", "missing_settlement", "ledger", "L3", "MISSING_SETTLEMENT", ""),
            ("I2", "amount_mismatch", "ledger", "L2", "AMOUNT_MISMATCH", ""),
        ],
        ["issue_id", "issue_type", "side", "record_id", "expected_reason", "note"],
    )
    pairs = frame(
        [("L1", "S1", "clean_ref"), ("L2", "S2", "planted"), ("L5", "S6", "clean_no_ref")],
        ["ledger_id", "settlement_id", "kind"],
    )
    r = score("run", 9, results, truth, pairs)
    by = {c.code: c for c in r.codes}
    assert (by["MISSING_SETTLEMENT"].precision, by["MISSING_SETTLEMENT"].recall) == (0.5, 1.0)
    assert by["AMOUNT_MISMATCH"].recall == 0.0
    assert r.wrongly_cleared == 1
    assert (r.wrong_pairs_cleared, r.wrong_pairs_flagged) == (0, 1)  # L5 paired with the wrong line
    assert (r.clean_ref_auto_cleared, r.clean_no_ref_matched) == (1, 0)
    assert not r.all_goals_met
