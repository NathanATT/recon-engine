-- Working views used by the pipeline steps. A record is "open" until some
-- step has written a result for it in the current run (recon.run_id). Each
-- pass therefore only sees what earlier passes left behind.

CREATE OR REPLACE VIEW open_ledger AS
SELECT l.*, sale_date(l.txn_ts) AS sale_date
  FROM ledger_txn l
 WHERE NOT EXISTS (
         SELECT 1 FROM recon_result r
          WHERE r.run_id = current_setting('recon.run_id', true)
            AND r.ledger_id = l.ledger_id);

CREATE OR REPLACE VIEW open_settlement AS
SELECT s.*
  FROM settlement_line s
 WHERE NOT EXISTS (
         SELECT 1 FROM recon_result r
          WHERE r.run_id = current_setting('recon.run_id', true)
            AND r.settlement_id = s.settlement_id);

-- Pairs of open records that share a processor reference (passes 1, 2, 4).
-- n_for_ledger / n_for_settlement count how many partners each side has; a
-- reference is only trusted when it pairs exactly one record on each side.
CREATE OR REPLACE VIEW ref_candidates AS
SELECT l.ledger_id,
       s.settlement_id,
       s.gross_cents - l.amount_cents                        AS amount_diff_cents,
       business_days_between(l.sale_date, s.settled_date)    AS days_diff,
       count(*) OVER (PARTITION BY l.ledger_id)              AS n_for_ledger,
       count(*) OVER (PARTITION BY s.settlement_id)          AS n_for_settlement
  FROM open_ledger l
  JOIN open_settlement s
    ON s.payment_ref = l.payment_ref
   AND s.line_type = l.txn_type;

-- Candidate pairs for tolerance matching (passes 3 and 4): the sale captured
-- no reference, so pair on card last 4 + exact gross + type, settled 0-10
-- business days after the sale. A settlement line whose reference belongs to
-- some ledger row is that row's payment and is never offered to anyone else.
CREATE OR REPLACE VIEW tolerance_candidates AS
SELECT l.ledger_id,
       s.settlement_id,
       business_days_between(l.sale_date, s.settled_date) AS days_diff
  FROM open_ledger l
  JOIN open_settlement s
    ON s.card_last4  = l.card_last4
   AND s.gross_cents = l.amount_cents
   AND s.line_type   = l.txn_type
   -- 10 business days never span more than 14 calendar days; this range lets
   -- the planner use the date index before the exact business-day check.
   AND s.settled_date BETWEEN l.sale_date AND l.sale_date + 14
 WHERE l.payment_ref IS NULL
   AND NOT EXISTS (SELECT 1 FROM ledger_txn x WHERE x.payment_ref = s.payment_ref)
   AND business_days_between(l.sale_date, s.settled_date) BETWEEN 0 AND 10;
