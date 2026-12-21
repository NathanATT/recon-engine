-- Step 40: link every refund and chargeback result to the sale it reverses.
--
-- original_ref is the processor reference of the original sale. Find that sale
-- in the ledger directly, or, when the POS never captured the reference, via
-- the settlement line it was matched to.

UPDATE recon_result r
   SET original_ledger_id = coalesce(
         (SELECT l.ledger_id
            FROM ledger_txn l
           WHERE l.payment_ref = s.original_ref AND l.txn_type = 'sale'
           ORDER BY l.txn_ts, l.ledger_id
           LIMIT 1),
         (SELECT m.ledger_id
            FROM settlement_line o
            JOIN recon_result m
              ON m.settlement_id = o.settlement_id
             AND m.run_id = r.run_id
             AND m.ledger_id IS NOT NULL
           WHERE o.payment_ref = s.original_ref AND o.line_type = 'sale'
           LIMIT 1))
  FROM settlement_line s
 WHERE r.run_id = current_setting('recon.run_id')
   AND r.settlement_id = s.settlement_id
   AND s.line_type IN ('refund', 'chargeback')
   AND s.original_ref IS NOT NULL;
