-- Step 39: leftovers. Anything still open after every pass has no partner.
--
--   ledger row with no settlement      -> review MISSING_SETTLEMENT (failed capture?)
--   settlement line with no ledger row -> review MISSING_LEDGER (manual processor entry?)

INSERT INTO recon_result (run_id, ledger_id, tier, match_pass, reason_code, rule_id)
SELECT current_setting('recon.run_id'), l.ledger_id, 'review', 'none', 'MISSING_SETTLEMENT',
       'leftover.no_settlement'
  FROM open_ledger l
 ORDER BY l.ledger_id;

INSERT INTO recon_result (run_id, settlement_id, tier, match_pass, reason_code, rule_id)
SELECT current_setting('recon.run_id'), s.settlement_id, 'review', 'none', 'MISSING_LEDGER',
       'leftover.no_ledger'
  FROM open_settlement s
 ORDER BY s.settlement_id;
