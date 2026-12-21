-- Step 25: refunds and chargebacks (FR6), before the matching passes.
--
-- A chargeback is money taken back by the card holder's bank. It always needs
-- a person, so it goes to review as CHARGEBACK (step 40 links it to the
-- original sale through original_ref).
--
-- A settlement refund can only be trusted when original_ref points at a sale
-- we know about, in the ledger or in the settlement file. Without that link it
-- is ORPHAN_REFUND and goes to review. Linked refunds stay open and are matched
-- against ledger refunds by passes 1-4 like any sale.

INSERT INTO recon_result (run_id, settlement_id, tier, match_pass, reason_code, rule_id)
SELECT current_setting('recon.run_id'), s.settlement_id, 'review', 'none', 'CHARGEBACK',
       'refund.chargeback'
  FROM open_settlement s
 WHERE s.line_type = 'chargeback'
 ORDER BY s.settlement_id;

INSERT INTO recon_result (run_id, settlement_id, tier, match_pass, reason_code, rule_id)
SELECT current_setting('recon.run_id'), s.settlement_id, 'review', 'none', 'ORPHAN_REFUND',
       CASE WHEN s.original_ref IS NULL THEN 'refund.no_original_ref'
            ELSE 'refund.unknown_original_ref' END
  FROM open_settlement s
 WHERE s.line_type = 'refund'
   AND NOT EXISTS (SELECT 1 FROM ledger_txn l
                    WHERE l.payment_ref = s.original_ref AND l.txn_type = 'sale')
   AND NOT EXISTS (SELECT 1 FROM settlement_line o
                    WHERE o.payment_ref = s.original_ref AND o.line_type = 'sale')
 ORDER BY s.settlement_id;
