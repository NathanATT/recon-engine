-- recon-engine schema. Safe to run repeatedly.
--
-- Working tables (staging, ledger_txn, settlement_line, quarantine) hold the
-- current run only and are emptied at the start of each run. recon_run and
-- recon_result keep every run, keyed by run_id, so results stay auditable.

-- ---------------------------------------------------------------------------
-- Calendar helpers
-- ---------------------------------------------------------------------------

-- The merchant trades in Melbourne, so a sale belongs to its local calendar day.
CREATE OR REPLACE FUNCTION sale_date(ts timestamptz) RETURNS date
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT (ts AT TIME ZONE 'Australia/Melbourne')::date
$$;

-- Weekdays strictly after d_from up to and including d_to (negative if d_to is
-- earlier). A Friday sale settled on Monday is 1 business day. Public holidays
-- are not modelled.
CREATE OR REPLACE FUNCTION business_days_between(d_from date, d_to date) RETURNS integer
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN d_to >= d_from THEN
      (SELECT count(*)::int
         FROM generate_series(d_from + 1, d_to, interval '1 day') AS g(d)
        WHERE extract(isodow FROM g.d) < 6)
    ELSE
      -(SELECT count(*)::int
          FROM generate_series(d_to + 1, d_from, interval '1 day') AS g(d)
         WHERE extract(isodow FROM g.d) < 6)
  END
$$;

-- ---------------------------------------------------------------------------
-- Staging: every column is text so COPY never rejects a row. Validation
-- happens in SQL afterwards, and nothing is dropped silently.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS stg_ledger (
  src_line     integer GENERATED ALWAYS AS IDENTITY,
  ledger_id    text,
  store_id     text,
  txn_ts       text,
  amount_cents text,
  card_last4   text,
  payment_ref  text,
  txn_type     text
);

CREATE TABLE IF NOT EXISTS stg_settlement (
  src_line      integer GENERATED ALWAYS AS IDENTITY,
  settlement_id text,
  payment_ref   text,
  settled_date  text,
  gross_cents   text,
  fee_cents     text,
  net_cents     text,
  card_last4    text,
  line_type     text,
  original_ref  text
);

-- ---------------------------------------------------------------------------
-- Validated inputs
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ledger_txn (
  ledger_id    text PRIMARY KEY,
  store_id     text NOT NULL,
  txn_ts       timestamptz NOT NULL,
  amount_cents integer NOT NULL,
  card_last4   char(4) NOT NULL,
  payment_ref  text,
  txn_type     text NOT NULL CHECK (txn_type IN ('sale', 'refund')),
  src_line     integer NOT NULL
);

CREATE TABLE IF NOT EXISTS settlement_line (
  settlement_id text PRIMARY KEY,
  payment_ref   text NOT NULL,
  settled_date  date NOT NULL,
  gross_cents   integer NOT NULL,
  fee_cents     integer NOT NULL,
  net_cents     integer NOT NULL,
  card_last4    char(4) NOT NULL,
  line_type     text NOT NULL
                CHECK (line_type IN ('sale', 'refund', 'chargeback', 'adjustment')),
  original_ref  text,
  src_line      integer NOT NULL,
  CHECK (net_cents = gross_cents - fee_cents)
);

CREATE INDEX IF NOT EXISTS ledger_payment_ref_idx ON ledger_txn (payment_ref);
CREATE INDEX IF NOT EXISTS ledger_card_amount_idx ON ledger_txn (card_last4, amount_cents);
CREATE INDEX IF NOT EXISTS ledger_sale_date_idx   ON ledger_txn (sale_date(txn_ts));
CREATE INDEX IF NOT EXISTS settlement_payment_ref_idx  ON settlement_line (payment_ref);
CREATE INDEX IF NOT EXISTS settlement_original_ref_idx ON settlement_line (original_ref);
CREATE INDEX IF NOT EXISTS settlement_card_amount_idx  ON settlement_line (card_last4, gross_cents);
CREATE INDEX IF NOT EXISTS settlement_date_idx         ON settlement_line (settled_date);

-- Rows that failed validation, kept verbatim with the reason.
CREATE TABLE IF NOT EXISTS quarantine (
  quarantine_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id        text NOT NULL,
  source        text NOT NULL CHECK (source IN ('ledger', 'settlement')),
  src_line      integer NOT NULL,
  record_id     text,
  reason        text NOT NULL,
  raw           jsonb NOT NULL
);

-- ---------------------------------------------------------------------------
-- Runs and results
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS recon_run (
  run_id           text PRIMARY KEY,
  ledger_sha256    text NOT NULL,
  settlement_sha256 text NOT NULL,
  ledger_rows      integer,
  settlement_rows  integer,
  as_of_date       date,
  finished_at      timestamptz
);

CREATE TABLE IF NOT EXISTS recon_result (
  result_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id             text NOT NULL REFERENCES recon_run (run_id) ON DELETE CASCADE,
  ledger_id          text,
  settlement_id      text,
  tier               text NOT NULL CHECK (tier IN ('auto_cleared', 'flagged', 'review')),
  match_pass         text NOT NULL CHECK (match_pass IN ('1', '2', '3', '4', 'none')),
  reason_code        text CHECK (reason_code IN (
                       'DUPLICATE_LEDGER', 'DUPLICATE_SETTLEMENT', 'AMOUNT_MISMATCH',
                       'MATCHED_BY_TOLERANCE', 'LATE_SETTLEMENT', 'AMBIGUOUS_CANDIDATES',
                       'MISSING_SETTLEMENT', 'MISSING_LEDGER', 'ORPHAN_REFUND',
                       'CHARGEBACK', 'QUARANTINED')),
  rule_id            text NOT NULL,
  amount_diff_cents  integer,
  days_diff          integer,
  related_ids        text[],   -- kept original of a duplicate, or the candidates of an ambiguous match
  original_ledger_id text,
  quarantine_id      bigint,
  -- G4: anything that is not auto-cleared must say why.
  CHECK ((tier = 'auto_cleared') = (reason_code IS NULL))
);

-- A record can land in exactly one result per run. This is what stops two
-- passes (or two candidates) from claiming the same row.
CREATE UNIQUE INDEX IF NOT EXISTS recon_result_ledger_once
  ON recon_result (run_id, ledger_id) WHERE ledger_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS recon_result_settlement_once
  ON recon_result (run_id, settlement_id) WHERE settlement_id IS NOT NULL;
