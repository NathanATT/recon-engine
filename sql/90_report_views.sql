-- Reporting views for the scorecard (FR7). They read the latest finished run;
-- the working tables (ledger_txn, settlement_line, quarantine) hold that run's
-- inputs.

CREATE OR REPLACE VIEW latest_run AS
SELECT *
  FROM recon_run
 WHERE finished_at IS NOT NULL
 ORDER BY finished_at DESC
 LIMIT 1;

-- One row per input record (a paired result gives two rows), with the
-- business context needed to explain it: store, date and amount.
CREATE OR REPLACE VIEW v_result_records AS
SELECT r.result_id, r.run_id, 'ledger' AS side, r.ledger_id AS record_id,
       r.tier, r.match_pass, r.reason_code, r.rule_id,
       l.store_id, sale_date(l.txn_ts) AS event_date, l.amount_cents,
       r.settlement_id AS partner_id, r.amount_diff_cents, r.days_diff,
       r.related_ids, r.original_ledger_id
  FROM recon_result r
  JOIN latest_run lr ON lr.run_id = r.run_id
  JOIN ledger_txn l  ON l.ledger_id = r.ledger_id
 WHERE r.quarantine_id IS NULL
UNION ALL
SELECT r.result_id, r.run_id, 'settlement', r.settlement_id,
       r.tier, r.match_pass, r.reason_code, r.rule_id,
       pl.store_id, s.settled_date, s.gross_cents,
       r.ledger_id, r.amount_diff_cents, r.days_diff,
       r.related_ids, r.original_ledger_id
  FROM recon_result r
  JOIN latest_run lr      ON lr.run_id = r.run_id
  JOIN settlement_line s  ON s.settlement_id = r.settlement_id
  LEFT JOIN ledger_txn pl ON pl.ledger_id = coalesce(r.ledger_id, r.original_ledger_id)
 WHERE r.quarantine_id IS NULL
UNION ALL
SELECT r.result_id, r.run_id, q.source, q.record_id,
       r.tier, r.match_pass, r.reason_code, r.rule_id || ': ' || q.reason,
       nullif(q.raw ->> 'store_id', ''),
       CASE WHEN q.source = 'ledger' AND pg_input_is_valid(q.raw ->> 'txn_ts', 'timestamptz')
              THEN sale_date((q.raw ->> 'txn_ts')::timestamptz)
            WHEN q.source = 'settlement' AND pg_input_is_valid(q.raw ->> 'settled_date', 'date')
              THEN (q.raw ->> 'settled_date')::date END,
       CASE WHEN pg_input_is_valid(coalesce(q.raw ->> 'amount_cents', q.raw ->> 'gross_cents'),
                                   'integer')
            THEN coalesce(q.raw ->> 'amount_cents', q.raw ->> 'gross_cents')::integer END,
       NULL, NULL, NULL, NULL, NULL
  FROM recon_result r
  JOIN latest_run lr ON lr.run_id = r.run_id
  JOIN quarantine q  ON q.quarantine_id = r.quarantine_id;

-- Match rate by tier: records and absolute value per tier.
CREATE OR REPLACE VIEW v_tier_summary AS
SELECT tier,
       count(*)                                              AS records,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2)    AS pct_of_records,
       sum(abs(amount_cents)) FILTER (WHERE side = 'ledger')     AS ledger_value_cents,
       sum(abs(amount_cents)) FILTER (WHERE side = 'settlement') AS settlement_value_cents
  FROM v_result_records
 GROUP BY tier;

-- Exceptions (everything not auto-cleared): count and value by reason code.
CREATE OR REPLACE VIEW v_exceptions_by_reason AS
SELECT reason_code,
       min(tier)                                             AS tier,
       count(*)                                              AS records,
       coalesce(sum(abs(amount_cents)), 0)                   AS value_cents
  FROM v_result_records
 WHERE tier <> 'auto_cleared'
 GROUP BY reason_code;

-- Unreconciled value by store: records still in review. Settlement lines that
-- link to no sale have no store and are shown as processor only.
CREATE OR REPLACE VIEW v_unreconciled_by_store AS
SELECT coalesce(store_id, 'processor only')                  AS store_id,
       count(*)                                              AS review_records,
       coalesce(sum(abs(amount_cents)), 0)                   AS review_value_cents,
       count(*) FILTER (WHERE side = 'ledger')               AS review_ledger_records
  FROM v_result_records
 WHERE tier = 'review'
 GROUP BY 1;

-- Age of open exceptions (review tier) on the run's as-of date.
CREATE OR REPLACE VIEW v_exception_age AS
SELECT bucket, min(sort_key) AS sort_key, count(*) AS records,
       coalesce(sum(abs(amount_cents)), 0) AS value_cents
  FROM (SELECT v.amount_cents,
               CASE WHEN v.event_date IS NULL               THEN 'unknown date'
                    WHEN lr.as_of_date - v.event_date <= 7  THEN '0-7 days'
                    WHEN lr.as_of_date - v.event_date <= 14 THEN '8-14 days'
                    WHEN lr.as_of_date - v.event_date <= 30 THEN '15-30 days'
                    ELSE '31+ days' END AS bucket,
               CASE WHEN v.event_date IS NULL               THEN 5
                    WHEN lr.as_of_date - v.event_date <= 7  THEN 1
                    WHEN lr.as_of_date - v.event_date <= 14 THEN 2
                    WHEN lr.as_of_date - v.event_date <= 30 THEN 3
                    ELSE 4 END AS sort_key
          FROM v_result_records v
          CROSS JOIN latest_run lr
         WHERE v.tier = 'review') x
 GROUP BY bucket;
