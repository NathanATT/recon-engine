# recon-engine

**SQL-first reconciliation of a store's sales ledger against its card processor's settlement file, on PostgreSQL 16.**

Every record ends up in one of three tiers (**auto-cleared**, **flagged**, **review**), every exception carries a reason code and the rule that produced it, and a planted-issue dataset proves how accurate it is. The design rule: **a wrong match that clears silently is worse than a manual review.**

![Reconciliation scorecard](docs/scorecard.png)

## The problem

Any business that takes card payments has to answer one question every day: *does the money that arrived match the sales we recorded?* The two sides rarely line up:

- **Timing and fees.** A Friday night sale settles on Monday, net of a processing fee, so neither the date nor the amount matches exactly.
- **Bad records on both sides.** POS retries create phantom sales, processor files repeat lines, refunds and chargebacks arrive with no clean link to the original sale, and some sales never settle at all.
- **Found too late.** Done by hand in spreadsheets, the problems surface weeks later in month-end reporting.

I've seen this failure pattern in production: at Singkep Putra Perkasa, duplicate source records corrupted downstream reporting until I added validation at ingest. This project is the same idea applied to payments: validate first, match conservatively, and explain everything.

## Results

Standard dataset (3 stores, 30 days, 5,211 ledger rows, 5,187 settlement lines, 188 planted issues), from `recon run && recon eval`. CI regenerates the data, reruns the eval and fails if these numbers change. Full report: [eval/results.md](eval/results.md).

<!-- eval:start -->
| Metric | Result |
| --- | ---: |
| Records reconciled (ledger + settlement) | 10,398 |
| Auto-cleared | 7,102 (68.3%) |
| Flagged (matched, needs a glance) | 3,108 |
| Review (exception) | 188 |
| Match rate (records paired with a partner) | 98.2% |
| Clean pairs matched to the right partner | 100.0% |
| Planted records wrongly auto-cleared | 0 |
| Wrong pairs auto-cleared / flagged | 0 / 0 |

| Reason code | Planted records | Predicted | Correct | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| `DUPLICATE_LEDGER` | 40 | 40 | 40 | 100.0% | 100.0% |
| `DUPLICATE_SETTLEMENT` | 10 | 10 | 10 | 100.0% | 100.0% |
| `AMOUNT_MISMATCH` | 50 | 50 | 50 | 100.0% | 100.0% |
| `LATE_SETTLEMENT` | 40 | 40 | 40 | 100.0% | 100.0% |
| `MISSING_SETTLEMENT` | 30 | 30 | 30 | 100.0% | 100.0% |
| `MISSING_LEDGER` | 15 | 15 | 15 | 100.0% | 100.0% |
| `ORPHAN_REFUND` | 15 | 15 | 15 | 100.0% | 100.0% |
| `CHARGEBACK` | 8 | 8 | 8 | 100.0% | 100.0% |
| `AMBIGUOUS_CANDIDATES` | 60 | 60 | 60 | 100.0% | 100.0% |
| `QUARANTINED` | 10 | 10 | 10 | 100.0% | 100.0% |
<!-- eval:end -->

> **Read this with a pinch of salt.** I wrote the generator and the rules side by side, so a perfect score on the standard dataset mostly shows the rules do what they say. The stress dataset below is the more honest signal.

**Stress dataset** (`recon generate --profile stress`): the same planted issues, plus regular customers who buy the same amount with the same card again and again (about 10% of sales), and a quarter of the duplicate POS rows landing in the next minute. Full report: [eval/results-stress.md](eval/results-stress.md).

| Metric | Standard | Stress |
| --- | ---: | ---: |
| Planted records or wrong pairs auto-cleared | **0** | **0** |
| Clean pairs matched to the right partner (target ≥ 99%) | 100.0% | 97.8% |
| `AMBIGUOUS_CANDIDATES` precision (target ≥ 90%) | 100.0% | 21.6% |
| `DUPLICATE_LEDGER` recall | 100.0% | 100.0% (77.5% before tuning) |
| Every other reason code, precision and recall | 100.0% | 100.0% |

On messier data the engine gets more cautious, not less safe. Regulars' repeat purchases with no captured reference can't be told apart by card and amount, so 218 extra records go to review as ambiguous instead of being guessed. Nothing wrong was auto-cleared. One tuning round fixed duplicate detection: the first version bucketed rows by `date_trunc('minute')` and missed every POS retry that crossed a minute boundary; it now compares each row with the previous identical one using `LAG`.

## How an analyst's day changes

```mermaid
flowchart LR
  subgraph asis["As is: spreadsheet"]
    A1[Export POS sales] --> A2[Download processor file]
    A2 --> A3[VLOOKUP on reference]
    A3 --> A4[Eyeball the rest by card and amount]
    A4 --> A5[Problems found at month end]
  end
  subgraph tobe["To be: recon-engine"]
    B1[recon run on both CSVs] --> B2[Auto-cleared: nothing to do]
    B1 --> B3[Flagged: glance and accept]
    B1 --> B4[Review: work the exceptions list by reason code]
    B4 --> B5[Scorecard: value at risk, by store and age]
  end
```

## How matching works

```
CSV → staging (text) → validation ─┬─> quarantine
                                   └─> duplicate detection → refunds / chargebacks
                                       → pass 1 → pass 2 → pass 3 → pass 4 → leftovers
                                       → recon_result → views → scorecard
```

Each step is one SQL file in [`sql/`](sql), run in order inside one transaction. Each pass only sees records that earlier steps left open, and a unique index per run guarantees no record lands in two results.

```mermaid
flowchart TD
  IN[Validated ledger rows and settlement lines] --> D{Duplicate?}
  D -- "same store, amount, card within 60 s / repeated reference" --> R1[review: DUPLICATE_LEDGER / DUPLICATE_SETTLEMENT]
  D -- no --> RF{Chargeback or refund with no known original sale?}
  RF -- yes --> R2[review: CHARGEBACK / ORPHAN_REFUND]
  RF -- no --> P1{"Pass 1: same reference, same gross"}
  P1 -- "settled in 0-3 business days" --> AC[auto_cleared]
  P1 -- "settled later" --> F1[flagged: LATE_SETTLEMENT]
  P1 -- no --> P2{"Pass 2: same reference, gross differs"}
  P2 -- yes --> F2[flagged: AMOUNT_MISMATCH]
  P2 -- no --> P3{"Pass 3: no reference; same card + gross, 0-10 business days, ONE candidate each side"}
  P3 -- "0-3 days" --> F3[flagged: MATCHED_BY_TOLERANCE]
  P3 -- "4-10 days" --> F4[flagged: LATE_SETTLEMENT]
  P3 -- no --> P4{"Pass 4: two or more candidates"}
  P4 -- yes --> R3[review: AMBIGUOUS_CANDIDATES]
  P4 -- no --> R4[review: MISSING_SETTLEMENT / MISSING_LEDGER]
```

Only pass 1 can auto-clear. A pairing made from card last 4 and amount alone is always shown to a person, even when it is unique.

| Reason code | Tier | Rule |
| --- | --- | --- |
| `QUARANTINED` | review | Failed validation at ingest (missing field, bad date, non-integer amount, net ≠ gross − fee). Kept with the raw row and line number. |
| `DUPLICATE_LEDGER` | review | Same store, amount and card as the previous row, within 60 seconds, no conflicting reference. |
| `DUPLICATE_SETTLEMENT` | review | Processor reference already seen in the file. |
| `CHARGEBACK` | review | Chargeback line; linked to the original sale through `original_ref`. |
| `ORPHAN_REFUND` | review | Refund whose `original_ref` is missing or points at no known sale. |
| `LATE_SETTLEMENT` | flagged | Matched, but settled more than 3 business days after the sale. |
| `AMOUNT_MISMATCH` | flagged | Reference matches, gross amount differs. |
| `MATCHED_BY_TOLERANCE` | flagged | No reference; the only candidate on both sides by card, amount and date. |
| `AMBIGUOUS_CANDIDATES` | review | Two or more possible partners; candidates listed nearest first. |
| `MISSING_SETTLEMENT` | review | Sale with no settlement (failed capture?). |
| `MISSING_LEDGER` | review | Settlement with no sale (manual terminal entry?). |

Every result row records the pass, the `rule_id`, the amount and business-day difference, any candidate or original record ids, and the `run_id`. The run id is a hash of both input files and the SQL steps, so the same inputs and rules always give the same id and identical results.

## The SQL worth reading: pass 3

The candidate view pairs open records on card last 4, exact gross and timing; pass 3 then refuses to pick between candidates. Being nearest is not enough: the pair must be the only option on **both** sides. ([sql/32_pass3_tolerance.sql](sql/32_pass3_tolerance.sql), [sql/05_working_views.sql](sql/05_working_views.sql))

```sql
WITH ranked AS (
  SELECT c.ledger_id,
         c.settlement_id,
         c.days_diff,
         row_number() OVER (PARTITION BY c.ledger_id
                            ORDER BY c.days_diff, c.settlement_id) AS rank_for_ledger,
         count(*)     OVER (PARTITION BY c.ledger_id)              AS n_for_ledger,
         count(*)     OVER (PARTITION BY c.settlement_id)          AS n_for_settlement
    FROM tolerance_candidates c
),
unique_pairs AS (
  SELECT *
    FROM ranked
   WHERE rank_for_ledger  = 1   -- the nearest candidate for this sale...
     AND n_for_ledger     = 1   -- ...is also its only candidate...
     AND n_for_settlement = 1   -- ...and no other sale wants that line.
)
INSERT INTO recon_result (run_id, ledger_id, settlement_id, tier, match_pass, reason_code,
                          rule_id, amount_diff_cents, days_diff)
SELECT current_setting('recon.run_id'), p.ledger_id, p.settlement_id, 'flagged', '3',
       CASE WHEN p.days_diff <= 3 THEN 'MATCHED_BY_TOLERANCE' ELSE 'LATE_SETTLEMENT' END,
       CASE WHEN p.days_diff <= 3 THEN 'pass3.tolerance_unique'
            ELSE 'pass3.tolerance_unique_late' END,
       0, p.days_diff
  FROM unique_pairs p;
```

### Performance

A full run on the standard dataset (about 10,400 records) takes **about 0.4 s** of SQL on a laptop-class machine, CSV load included (`recon run --timings` prints each step). Indexes cover `payment_ref`, `(card_last4, amount)` and the date columns. `recon explain` prints `EXPLAIN ANALYZE` for any step on real data; for pass 3 the planner hash-joins the 1,578 open no-reference sales to the settlement lines on card, amount and type, then checks the business-day window:

```
Insert on recon_result (actual time=66.700..66.708 rows=0 loops=1)
  ->  WindowAgg (actual time=53.233..53.988 rows=1517 loops=1)
        Filter: (((row_number() OVER (?)) <= 1) AND ((count(*) OVER (?)) = 1))
        ->  ... Nested Loop Anti Join (actual time=1.882..50.334 rows=1577 loops=1)
              ->  Hash Join (actual time=1.769..28.324 rows=1598 loops=1)
                    Hash Cond: ((l.card_last4 = s.card_last4) AND (l.amount_cents = s.gross_cents)
                                AND (l.txn_type = s.line_type))
                    Join Filter: (settled_date within sale date .. +14 days
                                  AND business_days_between(...) BETWEEN 0 AND 10)
                    ->  Seq Scan on ledger_txn l (rows=1578)  Filter: (payment_ref IS NULL)
                    ->  Hash -> Seq Scan on settlement_line s (rows=5183)
              ->  Index Only Scan using recon_result_ledger_once (loops=1598)
              ->  Index Only Scan using recon_result_settlement_once (loops=1580)
              ->  Index Only Scan using ledger_payment_ref_idx (loops=1577)
Planning Time: 1.023 ms
Execution Time: 71.825 ms
```

## Quick start

Needs Docker and Python 3.11+.

```bash
docker compose up -d                 # PostgreSQL 16 on localhost:5432
pip install -e ".[dev]"
recon run                            # reconcile data/ledger.csv against data/settlement.csv
recon eval                           # score against data/ground_truth.csv, write eval/results.md
recon export                         # write scorecard/data.json for the scorecard
open scorecard/index.html            # or xdg-open; works straight from disk
```

Other commands:

```bash
recon generate --seed 20261221 --out data              # regenerate the standard dataset
recon generate --profile stress --out data/stress      # the stress dataset
recon run --ledger my_ledger.csv --settlement my_settlement.csv --timings
recon explain --step 32_pass3_tolerance                # EXPLAIN ANALYZE one step
pytest -q                                              # unit tests, one fixture per pass
```

`DATABASE_URL` overrides the default `postgresql://postgres:postgres@localhost:5432/recon`. Tests use a separate `recon_test` database on the same server.

### Input format

`ledger.csv`: `ledger_id, store_id, txn_ts (ISO 8601 with offset), amount_cents (negative for refunds), card_last4, payment_ref (optional), txn_type (sale|refund)`

`settlement.csv`: `settlement_id, payment_ref, settled_date, gross_cents, fee_cents, net_cents, card_last4, line_type (sale|refund|chargeback|adjustment), original_ref (optional)`

## Project layout

```
sql/                     the engine: schema, working views, one file per step, report views
src/recon/               thin Python wrapper: CLI, pipeline runner, generator, eval, export
data/                    seeded datasets (standard and stress) with ground truth
eval/                    eval reports, regenerated and checked by CI
scorecard/               static one-page scorecard and its JSON export
tests/                   pytest, small hand-built fixtures per step
```

## Limitations and trade-offs

- **The ±3 business-day window is a policy, not a fact.** Pass 1 flags anything slower as late; pass 3 looks up to 10 business days. Processors with longer payout cycles would need these tuned.
- **Card last 4 + amount is a weak key.** With repeat customers (see the stress results) many no-reference sales become ambiguous and go to review. The engine accepts that cost rather than guessing.
- **Weekdays only.** Business days skip weekends but not public holidays, so a settlement after a long weekend can look one day later than it is.
- **One sale, one settlement line.** Batch payouts (one deposit for many sales) and split payments are not modelled.
- **Duplicates are a time rule.** Two genuine identical purchases within 60 seconds with no captured references would be called duplicates.
- **Refund links rely on `original_ref`.** A processor that omits it turns every refund into an orphan.
- **Single currency**, deterministic rules only, and no exception workflow (assign, comment, resolve).

## Privacy

All data in this repository is synthetic, produced by a seeded generator (`src/recon/generate.py`). No real bank, processor, merchant or customer data is used, and the engine has never been run on any.

## What I'd do next

- Batch payout matching: one deposit to many sales, from processor payout files.
- State-based Australian public-holiday calendars for the business-day function.
- An exceptions workflow with assignment, comments, resolution and an audit trail.
- Treat interchangeable ambiguous groups (same card, same amount, as many sales as lines) as reconciled in total, which could clear many of the stress dataset's extra reviews without guessing pairs.
- A dbt version of the passes with tests in `schema.yml`.
- Export cleared and adjusted totals to an accounting system (for example a Xero CSV).

## Licence

MIT © 2026 Nathan Andrew Tionardi
