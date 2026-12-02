"""AC#1: top-20 capture by total_exec_time + 200ms slow-log threshold.

Tests run against the real PostgreSQL 16 instance (DATABASE_URL env override
supported; default PostgreSQL at 127.0.0.1:5433). pg_stat_statements must be
preloaded.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from scripts.analyze import norm
from app.queries import ALL_CASES, render
from scripts.capture_top import capture_top
from scripts.run_load import run_load


@pytest.fixture(scope="module", autouse=True)
def _baseline(engine):
    from tests.conftest import ensure_baseline
    ensure_baseline(engine)


def test_slow_log_threshold_is_200ms(engine):
    with engine.connect() as conn:
        val = conn.execute(text("SHOW log_min_duration_statement")).scalar()
    assert val == "200ms"


def test_pg_stat_statements_preloaded(engine):
    with engine.connect() as conn:
        libs = conn.execute(text("SHOW shared_preload_libraries")).scalar()
    assert "pg_stat_statements" in (libs or "")


def test_top20_ranked_by_total_exec_time(engine, params):
    run_load(engine, params, rounds=2)
    report = capture_top(engine)
    assert report["top_n"] == 20
    totals = [e["total_exec_time_ms"] for e in report["entries"]]
    assert totals == sorted(totals, reverse=True), "entries not ranked by total_exec_time DESC"
    assert all(e["calls"] >= 1 for e in report["entries"])
    assert all(e["mean_exec_time_ms"] > 0 for e in report["entries"])


def test_seeded_slow_query_visible_in_top(engine, params):
    run_load(engine, params, rounds=1)
    report = capture_top(engine)
    workload_keys = {norm(e["query"]) for e in report["entries"]}
    normed = {norm(render(c, params)): c.key for c in ALL_CASES}
    captured_keys = {normed.get(k) for k in workload_keys if normed.get(k)}
    # the deliberately slow correlated-subquery shape must surface in the top 20
    assert "q_pipeline_touches" in captured_keys
    ranks = {normed.get(norm(e["query"])): e["rank"] for e in report["entries"]}
    assert ranks.get("q_pipeline_touches") is not None and ranks["q_pipeline_touches"] <= 10


def test_capture_excludes_bookkeeping_statements(engine, params):
    run_load(engine, params, rounds=1)
    report = capture_top(engine)
    for e in report["entries"]:
        q = e["query"].lstrip().upper()
        assert not q.startswith(("SET ", "SHOW ", "COPY ", "TRUNCATE", "ANALYZE ", "EXPLAIN"))


def test_every_registered_case_renders(engine, params):
    # 20 registered workload queries, all renderable and distinct after norm
    normed = {norm(render(c, params)) for c in ALL_CASES}
    assert len(ALL_CASES) == 20
    assert len(normed) == 20
