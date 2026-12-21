-- Step 33: pass 4, ambiguous candidates.
--
-- Whatever still has a candidate after pass 3 is part of a group where some
-- record has two or more possible partners (for example the same card buying
-- the same amount twice in a day, or a reference shared by two open rows).
-- Nothing in the group is paired. Every record in it goes to review as
-- AMBIGUOUS_CANDIDATES, with its candidates listed nearest first so the
-- analyst can pick.

CREATE TEMP TABLE pass4_edges ON COMMIT DROP AS
SELECT e.*,
       row_number() OVER (PARTITION BY e.ledger_id
                          ORDER BY e.days_diff, e.settlement_id) AS rank_for_ledger,
       row_number() OVER (PARTITION BY e.settlement_id
                          ORDER BY e.days_diff, e.ledger_id)     AS rank_for_settlement
  FROM (SELECT ledger_id, settlement_id, days_diff, 0 AS amount_diff_cents, 'tolerance' AS kind
          FROM tolerance_candidates
        UNION ALL
        SELECT ledger_id, settlement_id, days_diff, amount_diff_cents, 'reference'
          FROM ref_candidates) e;

INSERT INTO recon_result (run_id, ledger_id, tier, match_pass, reason_code, rule_id,
                          amount_diff_cents, days_diff, related_ids)
SELECT current_setting('recon.run_id'),
       e.ledger_id,
       'review',
       '4',
       'AMBIGUOUS_CANDIDATES',
       CASE WHEN bool_or(e.kind = 'reference') THEN 'pass4.ambiguous_ref'
            ELSE 'pass4.ambiguous_tolerance' END,
       min(e.amount_diff_cents) FILTER (WHERE e.rank_for_ledger = 1),
       min(e.days_diff)         FILTER (WHERE e.rank_for_ledger = 1),
       array_agg(e.settlement_id ORDER BY e.rank_for_ledger)
  FROM pass4_edges e
 GROUP BY e.ledger_id
 ORDER BY e.ledger_id;

INSERT INTO recon_result (run_id, settlement_id, tier, match_pass, reason_code, rule_id,
                          amount_diff_cents, days_diff, related_ids)
SELECT current_setting('recon.run_id'),
       e.settlement_id,
       'review',
       '4',
       'AMBIGUOUS_CANDIDATES',
       CASE WHEN bool_or(e.kind = 'reference') THEN 'pass4.ambiguous_ref'
            ELSE 'pass4.ambiguous_tolerance' END,
       min(e.amount_diff_cents) FILTER (WHERE e.rank_for_settlement = 1),
       min(e.days_diff)         FILTER (WHERE e.rank_for_settlement = 1),
       array_agg(e.ledger_id ORDER BY e.rank_for_settlement)
  FROM pass4_edges e
 GROUP BY e.settlement_id
 ORDER BY e.settlement_id;
