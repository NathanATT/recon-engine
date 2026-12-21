-- Step 20: duplicate detection, before any matching (FR3).
--
-- Ledger: a POS retry or double import shows up as the same store, amount and
-- card within the same minute. The first copy (earliest timestamp) is kept and
-- goes on to matching; later copies are DUPLICATE_LEDGER and point at the copy
-- that was kept.

WITH ranked AS (
  SELECT l.ledger_id,
         first_value(l.ledger_id) OVER w AS kept_id,
         row_number()             OVER w AS copy_no
    FROM ledger_txn l
  WINDOW w AS (PARTITION BY l.store_id, l.amount_cents, l.card_last4,
                            date_trunc('minute', l.txn_ts)
               ORDER BY l.txn_ts, l.ledger_id)
)
INSERT INTO recon_result (run_id, ledger_id, tier, match_pass, reason_code, rule_id, related_ids)
SELECT current_setting('recon.run_id'), ledger_id, 'review', 'none', 'DUPLICATE_LEDGER',
       'dedupe.ledger_same_minute', ARRAY[kept_id]
  FROM ranked
 WHERE copy_no > 1
 ORDER BY ledger_id;

-- Settlement: the processor reference is unique per payment, so a second line
-- with the same reference is a repeat. Keep the earliest line.

WITH ranked AS (
  SELECT s.settlement_id,
         first_value(s.settlement_id) OVER w AS kept_id,
         row_number()                 OVER w AS copy_no
    FROM settlement_line s
  WINDOW w AS (PARTITION BY s.payment_ref ORDER BY s.settled_date, s.settlement_id)
)
INSERT INTO recon_result (run_id, settlement_id, tier, match_pass, reason_code, rule_id,
                          related_ids)
SELECT current_setting('recon.run_id'), settlement_id, 'review', 'none', 'DUPLICATE_SETTLEMENT',
       'dedupe.settlement_same_ref', ARRAY[kept_id]
  FROM ranked
 WHERE copy_no > 1
 ORDER BY settlement_id;
