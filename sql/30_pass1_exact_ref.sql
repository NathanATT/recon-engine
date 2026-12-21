-- Step 30: pass 1, exact reference.
--
-- Same processor reference, same gross amount, one partner on each side.
-- Settled within 0-3 business days of the sale: auto_cleared.
-- Settled later than that (or before the sale): flagged LATE_SETTLEMENT, so a
-- late payment is never cleared without someone seeing it.

INSERT INTO recon_result (run_id, ledger_id, settlement_id, tier, match_pass, reason_code,
                          rule_id, amount_diff_cents, days_diff)
SELECT current_setting('recon.run_id'),
       c.ledger_id,
       c.settlement_id,
       CASE WHEN c.days_diff BETWEEN 0 AND 3 THEN 'auto_cleared' ELSE 'flagged' END,
       '1',
       CASE WHEN c.days_diff BETWEEN 0 AND 3 THEN NULL ELSE 'LATE_SETTLEMENT' END,
       CASE WHEN c.days_diff BETWEEN 0 AND 3 THEN 'pass1.exact_ref' ELSE 'pass1.exact_ref_late' END,
       c.amount_diff_cents,
       c.days_diff
  FROM ref_candidates c
 WHERE c.amount_diff_cents = 0
   AND c.n_for_ledger = 1
   AND c.n_for_settlement = 1
 ORDER BY c.ledger_id;
