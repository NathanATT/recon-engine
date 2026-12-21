-- Step 20: duplicate detection, before any matching (FR3).
--
-- Ledger: a POS retry or double import shows up as the same store, amount and
-- card again within seconds. Rows are ordered per (store, amount, card) with
-- a window function; a row that follows an identical one by less than 60
-- seconds is DUPLICATE_LEDGER and points at the row it repeats. The first copy
-- goes on to matching.
--
-- Tuning note: the first version bucketed rows by date_trunc('minute', txn_ts).
-- On the stress dataset that missed every retry that crossed a minute
-- boundary (10:00:58 then 10:01:04), 9 of 40. Comparing each row with the one
-- before it removes the boundary. Two rows that carry different processor
-- references are two real payments, so they are never called duplicates.

WITH ordered AS (
  SELECT l.ledger_id,
         l.txn_ts,
         l.payment_ref,
         lag(l.ledger_id)   OVER w AS prev_id,
         lag(l.txn_ts)      OVER w AS prev_ts,
         lag(l.payment_ref) OVER w AS prev_ref
    FROM ledger_txn l
  WINDOW w AS (PARTITION BY l.store_id, l.amount_cents, l.card_last4
               ORDER BY l.txn_ts, l.ledger_id)
)
INSERT INTO recon_result (run_id, ledger_id, tier, match_pass, reason_code, rule_id, related_ids)
SELECT current_setting('recon.run_id'), o.ledger_id, 'review', 'none', 'DUPLICATE_LEDGER',
       'dedupe.ledger_within_60s', ARRAY[o.prev_id]
  FROM ordered o
 WHERE o.prev_ts IS NOT NULL
   AND o.txn_ts - o.prev_ts < interval '60 seconds'
   AND NOT (o.payment_ref IS NOT NULL AND o.prev_ref IS NOT NULL
            AND o.payment_ref <> o.prev_ref)
 ORDER BY o.ledger_id;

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
