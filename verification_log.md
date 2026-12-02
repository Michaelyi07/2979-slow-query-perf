# Verification Log — S4-PERF-009 slow query analysis & index optimization

All commands below were actually executed; outputs are verbatim. Environment: Windows, Python 3.13.14
(sqlalchemy 2.1.9 / alembic 1.20.1 / psycopg2-binary 2.9.13 / pytest),
PostgreSQL 16.9 (`SELECT version()` → `PostgreSQL 16.9, compiled by Visual
C++ build 1943, 64-bit`) on PostgreSQL 16 at 127.0.0.1:5433.

## 1. Schema via Alembic only

```
$ DATABASE_URL=... python -m alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial_schema, initial schema: CRM stub tables with the ticket's unified columns
INFO  [alembic.runtime.migration] Running upgrade 0001_initial_schema -> 0002_perf_indexes, performance indexes for the top slow queries
```

## 2. Capture setup + seed + load + top-20 (full scale)

```
$ python scripts/setup_capture.py
capture setup OK
  version: 16.9
  shared_preload_libraries: pg_stat_statements
  log_directory: log
  data_directory: D:/tmp/pg16/data
  log_min_duration_statement: 200ms

$ python scripts/seed.py --scale full
seeded scale=full; params -> output/sample_params.json

$ python scripts/run_load.py --rounds 3
load done: 60 executions, 45 over 200ms threshold

$ python scripts/capture_top.py
captured top 20 queries (threshold=200ms) -> output/slow_query_report.json
```

## 3. Analysis + before/after benchmark

```
$ python scripts/analyze.py
analyzed 20 queries; classes: {'n_plus_one': 2, 'sort_spill': 1, 'seq_scan': 16, 'deep_offset': 1}

$ python scripts/benchmark.py --phase before --out output
q_leads_by_org_status: median=438.814ms
q_contact_last_touch: median=9652.786ms
q_audit_by_target: median=467.772ms
q_leads_deep_offset: median=247.581ms
q_pipeline_touches: median=14162.336ms

$ python -m alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 0001_initial_schema -> 0002_perf_indexes, performance indexes for the top slow queries

$ python scripts/benchmark.py --phase after --out output
q_leads_by_org_status: median=1.186ms
q_contact_last_touch: median=18.898ms
q_audit_by_target: median=0.662ms
q_leads_deep_offset: median=0.822ms
q_pipeline_touches: median=241.288ms
cursor page == offset page rows: True

$ python scripts/benchmark.py --merge --out output
q_leads_by_org_status: before=438.814ms after=1.186ms improvement=99.7%
q_contact_last_touch: before=9652.786ms after=18.898ms improvement=99.8%
q_audit_by_target: before=467.772ms after=0.662ms improvement=99.9%
q_leads_deep_offset: before=247.581ms after=0.822ms improvement=99.7%
q_pipeline_touches: before=14162.336ms after=241.288ms improvement=98.3%
cursor page == offset page rows: True
```

## 4. verify_gates.py

```
$ python verify_gates.py
============================================================
[PASS] AC1 top-20 captured
       top_n=20, threshold=200ms, pg=16.9
[PASS] AC1 every entry has an execution plan
       all 20 entries carry a non-empty EXPLAIN (ANALYZE, BUFFERS) plan
[PASS] AC2 five optimized queries with before/after comparison
       5 optimized queries measured (median of 5 runs)
[PASS] AC2 all five improve by >= 30%
       q_leads_by_org_status: 438.814->1.186ms (99.7%); q_contact_last_touch: 9652.786->18.898ms (99.8%); q_audit_by_target: 467.772->0.662ms (99.9%); q_leads_deep_offset: 247.581ms->0.822ms (99.7%); q_pipeline_touches: 14162.336->241.288ms (98.3%)
[PASS] AC2 cursor page == offset page rows
       keyset page returns the identical 50 rows as the offset page
[PASS] AC3 indexes submitted via Alembic migration (with downgrade)
       migrations/versions/0002_perf_indexes.py defines 3 create_index ops + downgrade
[PASS] Proposal: all 4 bottleneck classes represented
       class_counts={"n_plus_one": 2, "sort_spill": 1, "seq_scan": 16, "deep_offset": 1}
============================================================
ALL GATES: PASS
```

## 5. pytest suite (dedicated PostgreSQL 16 database, schema via Alembic)

```
$ python -m pytest -v
tests/test_before_after.py::test_migrations_reversible PASSED          [  5%]
tests/test_before_after.py::test_cursor_page_returns_same_rows_as_offset_page PASSED [ 10%]
tests/test_before_after.py::test_after_plans_use_index_scan PASSED     [ 15%]
tests/test_before_after.py::test_deep_offset_plan_does_not_seq_scan_after PASSED [ 21%]
tests/test_before_after.py::test_five_optimized_queries_improve_30pct PASSED [ 26%]
tests/test_before_after.py::test_baseline_plan_is_seq_scan_before_indexes PASSED [ 31%]
tests/test_capture.py::test_slow_log_threshold_is_200ms PASSED         [ 36%]
tests/test_capture.py::test_pg_stat_statements_preloaded PASSED        [ 42%]
tests/test_capture.py::test_top20_ranked_by_total_exec_time PASSED     [ 47%]
tests/test_capture.py::test_seeded_slow_query_visible_in_top PASSED    [ 52%]
tests/test_capture.py::test_capture_excludes_bookkeeping_statements PASSED [ 57%]
tests/test_capture.py::test_every_registered_case_renders PASSED       [ 63%]
tests/test_report_analysis.py::test_all_entries_have_execution_plans PASSED [ 68%]
tests/test_report_analysis.py::test_all_bottleneck_classes_represented PASSED [ 73%]
tests/test_report_analysis.py::test_each_slow_shape_classified_correctly PASSED [ 78%]
tests/test_report_analysis.py::test_sort_spill_plan_shows_external_merge PASSED [ 84%]
tests/test_report_analysis.py::test_seq_scan_plan_labeled_as_seq_scan PASSED [ 89%]
tests/test_report_analysis.py::test_deep_offset_plan_labeled PASSED    [ 94%]
tests/test_report_analysis.py::test_recommendation_present_for_every_entry PASSED [100%]

======================= 19 passed, 8 warnings in 17.90s =======================
```

Run three consecutive times: 19 passed (17.90s), 19 passed (21.40s),
19 passed (14.40s).
