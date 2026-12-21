-- Step 32: pass 3, tolerance match on a unique candidate (FR5).
--
-- No shared reference, so a sale and a settlement line are paired on card
-- last 4 + gross amount + timing (tolerance_candidates). Being the nearest
-- candidate is not enough: a pair is accepted only when it is the ONLY
-- candidate for that sale AND that line has no other sale it could belong to.
-- Every other case is left open for pass 4. This is what keeps a wrong match
-- from ever clearing silently.
--
--   settled 0-3 business days after the sale -> flagged MATCHED_BY_TOLERANCE
--   settled 4-10 business days after         -> flagged LATE_SETTLEMENT

WITH ranked AS (
  SELECT c.ledger_id,
         c.settlement_id,
         c.days_diff,
         row_number() OVER (PARTITION BY c.ledger_id
                            ORDER BY c.days_diff, c.settlement_id) AS rank_for_ledger,
         count(*)     OVER (PARTITION BY c.ledger_id)              AS n_for_ledger,
         count(*)     OVER (PARTITION BY c.settlement_id)          AS n_for_settlement
    FROM tolerance_candidates c
),
unique_pairs AS (
  SELECT *
    FROM ranked
   WHERE rank_for_ledger  = 1   -- the nearest candidate for this sale...
     AND n_for_ledger     = 1   -- ...is also its only candidate...
     AND n_for_settlement = 1   -- ...and no other sale wants that line.
)
INSERT INTO recon_result (run_id, ledger_id, settlement_id, tier, match_pass, reason_code,
                          rule_id, amount_diff_cents, days_diff)
SELECT current_setting('recon.run_id'),
       p.ledger_id,
       p.settlement_id,
       'flagged',
       '3',
       CASE WHEN p.days_diff <= 3 THEN 'MATCHED_BY_TOLERANCE' ELSE 'LATE_SETTLEMENT' END,
       CASE WHEN p.days_diff <= 3 THEN 'pass3.tolerance_unique'
            ELSE 'pass3.tolerance_unique_late' END,
       0,
       p.days_diff
  FROM unique_pairs p
 ORDER BY p.ledger_id;
