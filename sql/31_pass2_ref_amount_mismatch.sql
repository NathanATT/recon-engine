-- Step 31: pass 2, reference matches but the gross amount does not.
--
-- The pairing is certain (one partner each side) but the money differs, so
-- it is flagged AMOUNT_MISMATCH with the difference for the analyst.

INSERT INTO recon_result (run_id, ledger_id, settlement_id, tier, match_pass, reason_code,
                          rule_id, amount_diff_cents, days_diff)
SELECT current_setting('recon.run_id'), c.ledger_id, c.settlement_id, 'flagged', '2',
       'AMOUNT_MISMATCH', 'pass2.ref_amount_mismatch', c.amount_diff_cents, c.days_diff
  FROM ref_candidates c
 WHERE c.amount_diff_cents <> 0
   AND c.n_for_ledger = 1
   AND c.n_for_settlement = 1
 ORDER BY c.ledger_id;
