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
