# Slow Query Analysis & Index Optimization — Member Space Platform (S4-PERF-009)

A measured slow-query optimization pass for the CRM data-platform stub
(S2-CRM dependency stubbed): PostgreSQL slow logging at the 200 ms threshold,
`pg_stat_statements` top-20 aggregation, per-query `EXPLAIN (ANALYZE, BUFFERS)`
analysis with bottleneck classification and recommendations, and five landed
optimizations (3 composite indexes as Alembic migrations, 1 query rewrite,
1 offset→cursor pagination switch) with before/after latency comparisons.

Everything runs against a real **PostgreSQL 16** instance — no SQLite fallback.

All data fictional; no real personal or enterprise information; no client name.

## Deliverables

| Deliverable | Location |
|---|---|
| Slow-query analysis report | `docs/slow_query_report.md` + `output/slow_query_report.json` |
| Index migration scripts (Alembic) | `migrations/versions/0002_perf_indexes.py` |
| Before/after optimization comparison | `output/before_after.json` + report tables |
| Capture / analysis / benchmark tooling | `scripts/` |
| Test suite (runs on real PG16) | `tests/` |

## Repository layout

```
app/            SQLAlchemy 2 models (unified columns: id UUID, org_id, site_id,
                created_at, created_by, updated_at, deleted_at) + query registry
migrations/     Alembic: 0001 initial schema, 0002 performance indexes
scripts/        setup_capture / seed / run_load / capture_top / analyze / benchmark
optimizations/  before→after SQL for the two rewrites (cursor pagination, join rewrite)
docs/           slow_query_report.md (the analysis report)
output/         captured reports + benchmark results (JSON)
tests/          pytest suite; schema built ONLY via Alembic (no create_all)
```

## Prerequisites

- Python 3.11+ (`pip install -r requirements.txt`)
- PostgreSQL 16 with `pg_stat_statements` **preloaded** (restart required once):

```ini
# postgresql.conf  (then RESTART the server)
shared_preload_libraries = 'pg_stat_statements'
```

- Create an empty database, e.g. `CREATE DATABASE clawhunt_2979;`
- Configuration is environment-only: `DATABASE_URL`
  (default `postgresql+psycopg2://postgres@127.0.0.1:5433/clawhunt_2979`).

## Run the full analysis pass

```bash
export DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/clawhunt_2979

python -m alembic downgrade -1            # baseline schema, no perf indexes
python scripts/seed.py --scale full       # ~1.1M fictional rows, deterministic
python scripts/setup_capture.py           # slow log 200ms + pg_stat_statements check
python scripts/run_load.py --rounds 3     # 20-query workload x3, resets stats first
python scripts/capture_top.py             # top-20 by total_exec_time -> output/slow_query_report.json
python scripts/analyze.py                 # EXPLAIN ANALYZE + classify + recommend (merges into report)

python scripts/benchmark.py --phase before --out output     # baseline latencies (no indexes)
python -m alembic upgrade head             # apply 0002_perf_indexes
python scripts/benchmark.py --phase after  --out output     # optimized latencies
python scripts/benchmark.py --merge --out output            # output/before_after.json
```

`--scale test` seeds a compact dataset (same shapes) for a quick pass or CI.

## Run the tests

```bash
python -m pytest -q
```

The suite creates a dedicated database (`clawhunt_2979_test`), builds the
schema exclusively through Alembic migrations, seeds the compact dataset, and
covers: top-20 capture & ranking, the 200 ms threshold, all four bottleneck
classes, migration reversibility (up/down), cursor-page == offset-page row
equivalence, index usage in post-optimization plans, and the >=30% improvement
assertion on all five optimized queries.

## Integration points (S2-CRM stub)

| Dependency | Order ref | Stub shape | Swap point |
|---|---|---|---|
| S2-CRM core objects | S2-CRM (ticket dependency) | 4 CRM tables (`crm_contacts`, `crm_leads`, `crm_interactions`, `crm_audit_log`) with the unified columns; seed data is fictional | Integration = point `DATABASE_URL` at the real S2-CRM schema's tables and re-run the capture pass; this ticket's migrations only add indexes to its own tables, no other coupling |

## 口径说明 (implementation choices where the ticket is not explicit)

- The leads composite index is `(org_id, status, created_at DESC, id DESC)`;
  the `id` tail column is a tiebreaker so cursor (keyset) pagination has a
  total order — the ticket's suggested `(org_id, status, created_at)` plus the
  order-stability column.
- `q_audit_region_sort` (JSONB expression sort) is analyzed with a concrete
  recommendation but deliberately NOT implemented (outside the 5-optimization
  set; scope boundary per the proposal).
- The cursor page is verified to return the exact same 50 rows as the offset
  page (anchor = row preceding the offset page in keyset order) — see
  `tests/test_before_after.py::test_cursor_page_returns_same_rows_as_offset_page`.

## Running

See the two command blocks above (`Run the full analysis pass`, `Run the tests`).
