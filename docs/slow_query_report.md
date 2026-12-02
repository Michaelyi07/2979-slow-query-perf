# Slow Query Analysis Report — S4-PERF-009 (Member Space Platform)

Performance Testing & Tuning · Stage IV. PostgreSQL slow-query capture at the
200 ms threshold, `pg_stat_statements` top-20 aggregation, per-query
`EXPLAIN (ANALYZE, BUFFERS)` analysis with bottleneck classification, and five
implemented optimizations with before/after latency comparisons.

All data is fictional and generated deterministically (`scripts/seed.py`,
random seed 2979). No client names. Amounts stored as integer cents. All
business tables carry the unified columns: `id (UUID), org_id, site_id,
created_at, created_by, updated_at, deleted_at`.

## 1. Environment

| Item | Version / value |
|---|---|
| OS | Windows (Git Bash shell) |
| PostgreSQL | 16.9, compiled by Visual C++ build 1943, 64-bit (`SELECT version()`) |
| Python | 3.13.14 |
| SQLAlchemy | 2.1.9 |
| Alembic | 1.20.1 |
| psycopg2-binary | 2.9.13 |
| Server config | `shared_preload_libraries = 'pg_stat_statements'`, `log_min_duration_statement = 200ms` (via ALTER SYSTEM + reload) |
| Database | single database, schema built exclusively by Alembic migrations (`0001_initial_schema` → `0002_perf_indexes`) |

## 2. Method (commands actually run)

```bash
export DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/clawhunt_2979
python -m alembic downgrade -1          # baseline schema, no perf indexes
python scripts/seed.py --scale full     # 50k contacts / 250k leads / 200k interactions / 600k audit rows
python scripts/setup_capture.py         # slow log 200ms + pg_stat_statements check
python scripts/run_load.py --rounds 3   # 20-query workload x 3 rounds; pg_stat_statements_reset() first
python scripts/capture_top.py           # top-20 by total_exec_time
python scripts/analyze.py               # EXPLAIN (ANALYZE, BUFFERS) + classification + recommendations
python scripts/benchmark.py --phase before --out output    # medians of 5 runs, no indexes
python -m alembic upgrade head          # 0002_perf_indexes
python scripts/benchmark.py --phase after  --out output    # medians of 5 runs, optimized
python scripts/benchmark.py --merge --out output
```

`setup_capture.py` output (verbatim):

```
capture setup OK
  version: 16.9
  shared_preload_libraries: pg_stat_statements
  log_directory: log
  data_directory: D:/tmp/pg16/data
  log_min_duration_statement: 200ms
```

`run_load.py` output (verbatim):

```
load done: 60 executions, 45 over 200ms threshold
```

Slow-log samples from the PostgreSQL server log
(`log_min_duration_statement = 200ms`; the server's locale renders the
`duration` label as 执行时间):

```
2026-12-02 21:16:32.762 CST [8728] 日志:  执行时间: 407.012 ms 语句: SELECT id, title, status, amount_cents, cre...
2026-12-02 21:16:41.143 CST [8728] 日志:  执行时间: 8379.202 ms 语句: SELECT c.id, c.company_name,
2026-12-02 21:16:41.702 CST [8728] 日志:  执行时间: 557.362 ms 语句: SELECT id, action, payload, created_at
```

## 3. Top-20 queries by total execution time (pg_stat_statements)

Captured after the 3-round load (`scripts/capture_top.py`); query texts as
stored by `pg_stat_statements` (constants normalized to $n). Classification
from `scripts/analyze.py` (plan-based classifier: OFFSET >= 1000 →
`deep_offset`; `SubPlan`/`InitPlan` → `n_plus_one`; `Sort Method: external
merge` → `sort_spill`; `Seq Scan` → `seq_scan`).

| # | total_ms | mean_ms | calls | class | query (normalized, first 90 chars) |
|---|---|---|---|---|---|
| 1 | 72172.3 | 24057.44 | 3 | n_plus_one | `SELECT c.id, c.company_name, (SELECT COUNT(*) FROM crm_interactions i WHERE i.contact_id =` |
| 2 | 29648.3 | 9882.78 | 3 | n_plus_one | `SELECT c.id, c.company_name, (SELECT MAX(i.occurred_at) FROM crm_interactions i WHERE i.co` |
| 3 | 8469.7 | 2823.23 | 3 | sort_spill | `SELECT id, action, payload->>$1 AS region, created_at FROM crm_audit_log WHERE org_id = $2` |
| 4 | 2784.7 | 928.23 | 3 | seq_scan | `SELECT id, actor_id, action, target_type, created_at FROM crm_audit_log WHERE org_id = $1 ` |
| 5 | 2689.7 | 896.58 | 3 | seq_scan | `SELECT id, title, stage, amount_cents, created_at FROM crm_leads WHERE owner_id = $1 AND s` |
| 6 | 2570.2 | 856.73 | 3 | seq_scan | `SELECT id, actor_id, target_type, target_id, created_at FROM crm_audit_log WHERE org_id = ` |
| 7 | 2520.0 | 839.99 | 3 | seq_scan | `SELECT id, title, source, amount_cents FROM crm_leads WHERE org_id = $1 AND source = $2 AN` |
| 8 | 2335.4 | 778.45 | 3 | seq_scan | `SELECT stage, COUNT(*) AS cnt FROM crm_leads WHERE org_id = $1 AND deleted_at IS NULL GROU` |
| 9 | 2172.2 | 724.07 | 3 | seq_scan | `SELECT id, contact_id, channel, subject, occurred_at FROM crm_interactions WHERE org_id = ` |
| 10 | 1243.4 | 414.48 | 3 | seq_scan | `SELECT channel, COUNT(*) AS cnt FROM crm_interactions WHERE org_id = $1 AND occurred_at >=` |
| 11 | 1230.7 | 410.25 | 3 | seq_scan | `SELECT id, action, payload, created_at FROM crm_audit_log WHERE org_id = $1 AND target_typ` |
| 12 | 1111.4 | 370.46 | 3 | seq_scan | `SELECT id, title, status, amount_cents, created_at FROM crm_leads WHERE org_id = $1 AND st` |
| 13 | 1087.7 | 362.55 | 3 | seq_scan | `SELECT owner_id, COUNT(*) AS won, SUM(amount_cents) AS won_amount FROM crm_leads WHERE org` |
| 14 | 1027.8 | 342.59 | 3 | seq_scan | `SELECT SUM(amount_cents) AS pipeline FROM crm_leads WHERE org_id = $1 AND status IN ($2, $` |
| 15 | 686.6 | 228.87 | 3 | deep_offset | `SELECT id, title, status, amount_cents, created_at FROM crm_leads WHERE org_id = $1 AND st` |
| 16 | 72.2 | 24.08 | 3 | seq_scan | `SELECT tier, COUNT(*) AS cnt FROM crm_contacts WHERE org_id = $1 AND deleted_at IS NULL GR` |
| 17 | 54.6 | 18.18 | 3 | seq_scan | `SELECT id, company_name, contact_name, tier, created_at FROM crm_contacts WHERE org_id = $` |
| 18 | 39.5 | 13.15 | 3 | seq_scan | `SELECT id, company_name, contact_name, tier FROM crm_contacts WHERE email = $1 AND deleted` |
| 19 | 9.4 | 3.13 | 3 | seq_scan | `SELECT id, company_name, updated_at FROM crm_contacts WHERE org_id = $1 AND updated_at >= ` |
| 20 | 0.8 | 0.26 | 3 | seq_scan | `SELECT id, company_name, contact_name FROM crm_contacts WHERE org_id = $1 AND company_name` |

Class counts: `n_plus_one: 2, sort_spill: 1, seq_scan: 16, deep_offset: 1` —
all four committed bottleneck classes are represented. Full JSON (including
every complete plan) is in `output/slow_query_report.json`.

## 4. Bottleneck analysis (EXPLAIN ANALYZE before optimization)

### 4.1 `q_pipeline_touches` — ranked #1, n_plus_one (plan excerpt)

```
Limit  (cost=3162.42..1611969.42 rows=200 width=45) (actual time=112.448..14133.632 rows=200 loops=1)
        SubPlan 1
                ->  Seq Scan on crm_interactions i  (cost=0.00..8044.00 rows=5 width=0)
                    (actual time=17.824..70.521 rows=4 loops=200)
```

The correlated `COUNT` subquery re-executes a full scan of
`crm_interactions` (200k rows) **once per output row** (`loops=200`): 200 ×
~70 ms ≈ 14 s per call.

**Recommendation (implemented)**: rewrite to a single JOIN + GROUP BY — the
per-key filter is pushed into the join condition (see §5.5).

### 4.2 `q_contact_last_touch` — ranked #2, n_plus_one (plan excerpt)

```
        SubPlan 1
                ->  Seq Scan on crm_interactions i  (cost=0.00..8044.00 rows=5 width=8)
                    (actual time=21.034..89.890 rows=4 loops=100)
```

Same shape (`loops=100`): the per-contact `MAX(occurred_at)` runs a 200k-row
scan per row. **Recommendation (implemented)**: composite index
`(contact_id, occurred_at)` turns the subplan into an index-only lookup.

### 4.3 `q_audit_region_sort` — ranked #3, sort_spill (plan excerpt)

```
  Sort Method: external merge  Disk: 16304kB
  ->  Seq Scan on crm_audit_log  (... rows=263515 loops=1)
Execution Time: 1290.174 ms
```

The JSONB expression sort spills 16 MB to disk (work_mem 4MB default).
**Recommendation (reported, NOT implemented — outside the 5-optimization
set)**: expression index on `(payload->>'region')` or a materialized region
column; the index path also removes the spill.

### 4.4 `q_leads_deep_offset` — ranked #15, deep_offset (plan excerpt)

```
Limit  (cost=19730.70..19730.83 rows=50 width=47) (actual time=272.575..272.590 rows=50 loops=1)
        Sort Method: external merge  Disk: 4720kB
        ->  Seq Scan on crm_leads  (... rows=76663 loops=1)
              Rows Removed by Filter: 173337
Execution Time: 274.388 ms
```

Deep pagination (`LIMIT 50 OFFSET {deep_offset}` on the seeded workload) must
produce and order every matching row (76,663 rows, external-merge spill), then
discard the offset. **Recommendation (implemented)**: cursor (keyset)
pagination on the leads composite index — §5.4.

### 4.5 `q_audit_by_target` / `q_leads_by_org_status` — seq_scan (plan excerpts)

```
q_audit_by_target:
        ->  Parallel Seq Scan on crm_audit_log  (... rows=0 loops=3)
              Rows Removed by Filter: 200000
Execution Time: 482.809 ms

q_leads_by_org_status:
        ->  Parallel Seq Scan on crm_leads  (... rows=25554 loops=3)
              Rows Removed by Filter: 57779
```

Both are parallel seq scans over tables that should be addressed by composite
indexes matching the equality filters + ORDER BY prefix. **Implemented** (§5.1,
§5.3).

## 5. The five implemented optimizations

Indexes are submitted via Alembic migration `0002_perf_indexes`
(`migrations/versions/0002_perf_indexes.py`, with a full `downgrade()`):

```
ix_leads_org_status_created       crm_leads (org_id, status, created_at DESC, id DESC)
ix_interactions_contact_occurred  crm_interactions (contact_id, occurred_at)
ix_audit_target_created           crm_audit_log (target_type, target_id, created_at)
```

(The `id DESC` tail on the leads index is the order-stability tiebreaker so
keyset pagination has a total order.)

Latency = median of 5 runs per form, same session, same seeded data
(`scripts/benchmark.py`):

| query | optimization | before (median, ms) | after (median, ms) | improvement |
|---|---|---|---|---|
| q_leads_by_org_status | composite index ix_leads_org_status_created | 438.814 | 1.186 | 99.7% |
| q_contact_last_touch | composite index ix_interactions_contact_occurred | 9652.786 | 18.898 | 99.8% |
| q_audit_by_target | composite index ix_audit_target_created | 467.772 | 0.662 | 99.9% |
| q_leads_deep_offset | offset→cursor pagination + ix_leads_org_status_created | 247.581 | 0.822 | 99.7% |
| q_pipeline_touches | correlated subquery → JOIN + GROUP BY rewrite | 14162.336 | 241.288 | 98.3% |

All five improve by far more than the committed 30%. The cursor page is
verified to return the exact same 50 rows as the offset page
(`cursor page == offset page rows: True` from
`scripts/benchmark.py --phase after`; anchored keyset semantics in
`optimizations/cursor_pagination.md`).

Post-optimization plans use the indexes (`output/after_plans.json`):

```
q_leads_by_org_status:
  ->  Index Scan using ix_leads_org_status_created on crm_leads
        Index Cond: ((org_id = ...) AND ((status)::text = 'OPEN'::text))

q_contact_last_touch:
        SubPlan 2
        ->  Index Only Scan Backward using ix_interactions_contact_occurred on crm_interactions i
              Index Cond: ((contact_id = c.id) AND (occurred_at IS NOT NULL))

q_audit_by_target:
  ->  Index Scan Backward using ix_audit_target_created on crm_audit_log
        Index Cond: (((target_type)::text = 'lead'::text) AND (target_id = ...) ...)

q_leads_deep_offset (cursor):
  ->  Index Scan using ix_leads_org_status_created on crm_leads
        Index Cond: ((org_id = ...) AND ((status)::text = 'OPEN'::text) ... ROW(...) < ROW(...))

q_pipeline_touches (join rewrite):
  ->  Hash Join  (... rows=87842 ...)     # single pass over crm_interactions
        Hash Cond: (i.contact_id = c.id)
```

The rewritten `q_pipeline_touches` plan deliberately chooses one hash-join
pass over `crm_interactions` (~241 ms, 88k join rows on the full org) instead
of 200 independent 70 ms scans — a 98.3 % reduction; with real S2-CRM data
volumes the join benefits additionally from `ix_interactions_contact_occurred`.

## 6. Remaining recommendations (not implemented, out of the 5-query scope)

- `q_audit_region_sort`: expression index
  `CREATE INDEX ON crm_audit_log (org_id, (payload->>'region'), created_at)`
  or a materialized `region` column; removes both the seq scan and the 16 MB
  spill.
- `q_leads_by_owner` (ranked #5, 897 ms mean): index `(owner_id, status, created_at)`.
- `q_audit_by_action` (ranked #6, 857 ms mean): index `(org_id, action, created_at)`.
- `q_leads_count_by_stage` / `q_interactions_channel_counts` (ranks #8/#10):
  covered by the org-prefix index or a small materialized summary if called
  frequently.
- Deep-offset consumers elsewhere in the codebase: adopt the keyset pattern
  from `optimizations/cursor_pagination.md`.

## 7. Verification record

- Capture/analysis artifacts: `output/slow_query_report.json` (top-20 with
  full plans, classes, recommendations), `output/before_after.json`
  (medians + improvement), `output/after_plans.json` (post-optimization plans).
- The pytest suite (19 tests) runs against a dedicated PostgreSQL 16 database
  and asserts: top-20 capture ranking, the 200 ms threshold, all four
  bottleneck classes detected by the plan classifier, migration reversibility
  (upgrade → downgrade → upgrade), cursor-page == offset-page row equality,
  index usage in post-optimization plans, and the >= 30 % improvement on all
  five optimized queries. Full transcript is in `verification_log.md` and the
  delivery note.
