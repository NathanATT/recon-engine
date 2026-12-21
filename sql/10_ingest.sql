-- Step 10: ingest validation (FR1, FR2).
--
-- The CSVs are already in stg_ledger / stg_settlement as text (COPY). Each
-- staged row is checked against the rules below, in order. A row that passes
-- every rule is cast into ledger_txn / settlement_line; a row that fails goes
-- to quarantine with the first rule it broke and its raw values. Nothing is
-- dropped: staged = loaded + quarantined.

CREATE TEMP TABLE ledger_checked ON COMMIT DROP AS
SELECT s.*,
       CASE
         WHEN nullif(trim(s.ledger_id), '') IS NULL                      THEN 'ledger_id missing'
         WHEN row_number() OVER (PARTITION BY s.ledger_id ORDER BY s.src_line) > 1
                                                                         THEN 'ledger_id repeated'
         WHEN nullif(trim(s.store_id), '') IS NULL                       THEN 'store_id missing'
         WHEN s.txn_ts IS NULL OR NOT pg_input_is_valid(s.txn_ts, 'timestamptz')
                                                                         THEN 'txn_ts is not a valid timestamp'
         WHEN s.amount_cents IS NULL OR NOT pg_input_is_valid(s.amount_cents, 'integer')
                                                                         THEN 'amount_cents is not an integer'
         WHEN s.card_last4 IS NULL OR s.card_last4 !~ '^[0-9]{4}$'       THEN 'card_last4 missing or not 4 digits'
         WHEN s.txn_type IS NULL OR s.txn_type NOT IN ('sale', 'refund') THEN 'unknown txn_type'
         WHEN s.txn_type = 'sale'   AND s.amount_cents::integer <= 0     THEN 'sale with a non-positive amount'
         WHEN s.txn_type = 'refund' AND s.amount_cents::integer >= 0     THEN 'refund with a non-negative amount'
       END AS reject_reason
  FROM stg_ledger s;

CREATE TEMP TABLE settlement_checked ON COMMIT DROP AS
SELECT s.*,
       CASE
         WHEN nullif(trim(s.settlement_id), '') IS NULL                  THEN 'settlement_id missing'
         WHEN row_number() OVER (PARTITION BY s.settlement_id ORDER BY s.src_line) > 1
                                                                         THEN 'settlement_id repeated'
         WHEN nullif(trim(s.payment_ref), '') IS NULL                    THEN 'payment_ref missing'
         WHEN s.settled_date IS NULL OR NOT pg_input_is_valid(s.settled_date, 'date')
                                                                         THEN 'settled_date is not a valid date'
         WHEN s.gross_cents IS NULL OR NOT pg_input_is_valid(s.gross_cents, 'integer')
                                                                         THEN 'gross_cents is not an integer'
         WHEN s.fee_cents IS NULL OR NOT pg_input_is_valid(s.fee_cents, 'integer')
                                                                         THEN 'fee_cents is not an integer'
         WHEN s.net_cents IS NULL OR NOT pg_input_is_valid(s.net_cents, 'integer')
                                                                         THEN 'net_cents is not an integer'
         WHEN s.card_last4 IS NULL OR s.card_last4 !~ '^[0-9]{4}$'       THEN 'card_last4 missing or not 4 digits'
         WHEN s.line_type IS NULL
              OR s.line_type NOT IN ('sale', 'refund', 'chargeback', 'adjustment')
                                                                         THEN 'unknown line_type'
         WHEN s.net_cents::integer <> s.gross_cents::integer - s.fee_cents::integer
                                                                         THEN 'net_cents is not gross - fee'
       END AS reject_reason
  FROM stg_settlement s;

INSERT INTO quarantine (run_id, source, src_line, record_id, reason, raw)
SELECT current_setting('recon.run_id'), 'ledger', c.src_line, nullif(trim(c.ledger_id), ''),
       c.reject_reason,
       jsonb_build_object('ledger_id', c.ledger_id, 'store_id', c.store_id, 'txn_ts', c.txn_ts,
                          'amount_cents', c.amount_cents, 'card_last4', c.card_last4,
                          'payment_ref', c.payment_ref, 'txn_type', c.txn_type)
  FROM ledger_checked c
 WHERE c.reject_reason IS NOT NULL
 ORDER BY c.src_line;

INSERT INTO quarantine (run_id, source, src_line, record_id, reason, raw)
SELECT current_setting('recon.run_id'), 'settlement', c.src_line, nullif(trim(c.settlement_id), ''),
       c.reject_reason,
       jsonb_build_object('settlement_id', c.settlement_id, 'payment_ref', c.payment_ref,
                          'settled_date', c.settled_date, 'gross_cents', c.gross_cents,
                          'fee_cents', c.fee_cents, 'net_cents', c.net_cents,
                          'card_last4', c.card_last4, 'line_type', c.line_type,
                          'original_ref', c.original_ref)
  FROM settlement_checked c
 WHERE c.reject_reason IS NOT NULL
 ORDER BY c.src_line;

INSERT INTO ledger_txn (ledger_id, store_id, txn_ts, amount_cents, card_last4, payment_ref,
                        txn_type, src_line)
SELECT trim(c.ledger_id), trim(c.store_id), c.txn_ts::timestamptz, c.amount_cents::integer,
       c.card_last4, nullif(trim(c.payment_ref), ''), c.txn_type, c.src_line
  FROM ledger_checked c
 WHERE c.reject_reason IS NULL;

INSERT INTO settlement_line (settlement_id, payment_ref, settled_date, gross_cents, fee_cents,
                             net_cents, card_last4, line_type, original_ref, src_line)
SELECT trim(c.settlement_id), trim(c.payment_ref), c.settled_date::date, c.gross_cents::integer,
       c.fee_cents::integer, c.net_cents::integer, c.card_last4, c.line_type,
       nullif(trim(c.original_ref), ''), c.src_line
  FROM settlement_checked c
 WHERE c.reject_reason IS NULL;

-- Every quarantined row is also an exception in the results, so it shows up
-- on the scorecard. The record id is kept unless another valid row owns it.
INSERT INTO recon_result (run_id, ledger_id, settlement_id, tier, match_pass, reason_code,
                          rule_id, quarantine_id)
SELECT q.run_id,
       CASE WHEN q.source = 'ledger'
             AND NOT EXISTS (SELECT 1 FROM ledger_txn l WHERE l.ledger_id = q.record_id)
            THEN q.record_id END,
       CASE WHEN q.source = 'settlement'
             AND NOT EXISTS (SELECT 1 FROM settlement_line s WHERE s.settlement_id = q.record_id)
            THEN q.record_id END,
       'review', 'none', 'QUARANTINED', 'ingest.validation', q.quarantine_id
  FROM quarantine q
 WHERE q.run_id = current_setting('recon.run_id')
 ORDER BY q.quarantine_id;
