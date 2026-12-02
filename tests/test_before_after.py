"""AC#2+#3: at least 5 optimized queries with before/after comparisons,
Alembic-managed indexes, reversible migrations, cursor == offset rows,
post-optimization plans use the indexes.
"""
from __future__ import annotations

import statistics
import time

import pytest
from sqlalchemy import text

from app.queries import CASES_BY_KEY, OPTIMIZED_KEYS, render
from tests.conftest import ensure_baseline, ensure_head, PERF_INDEXES
from scripts.benchmark import fetch_anchor, median_ms


@pytest.fixture(scope="module", autouse=True)
def _baseline(engine):
    ensure_baseline(engine)
    yield
    ensure_baseline(engine)


def _index_names(engine) -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT indexname FROM pg_indexes WHERE tablename IN "
            "('crm_leads','crm_interactions','crm_audit_log')")).fetchall()
    return {r[0] for r in rows}


def test_migrations_reversible(engine, cfg):
    ensure_head(engine)
    names = _index_names(engine)
    for ix in PERF_INDEXES:
        assert ix in names, f"{ix} missing after upgrade head"

    from alembic import command
    command.downgrade(cfg, "-1")
    names = _index_names(engine)
    for ix in PERF_INDEXES:
        assert ix not in names, f"{ix} still present after downgrade -1"

    command.upgrade(cfg, "head")
    names = _index_names(engine)
    for ix in PERF_INDEXES:
        assert ix in names


def test_cursor_page_returns_same_rows_as_offset_page(engine, params):
    ensure_head(engine)
    with engine.connect() as _c:
        p = {**params, **fetch_anchor(_c, params)}
    case = CASES_BY_KEY["q_leads_deep_offset"]
    offset_sql = render(case, p)
    cursor_sql = case.optimized_sql_template.format(**p)
    with engine.connect() as conn:
        rows_offset = [tuple(map(str, r)) for r in conn.execute(text(offset_sql)).fetchall()]
        rows_cursor = [tuple(map(str, r)) for r in conn.execute(text(cursor_sql)).fetchall()]
    assert rows_offset == rows_cursor
    assert len(rows_offset) == 50


def test_after_plans_use_index_scan(engine, params):
    ensure_head(engine)
    checks = {
        "q_leads_by_org_status": "ix_leads_org_status_created",
        "q_contact_last_touch": "ix_interactions_contact_occurred",
        "q_audit_by_target": "ix_audit_target_created",
    }
    with engine.connect() as conn:
        for key, ix in checks.items():
            sql = render(CASES_BY_KEY[key], params)
            plan = "\n".join(r[0] for r in conn.execute(
                text("EXPLAIN (ANALYZE, BUFFERS) " + sql)).fetchall())
            assert f"using {ix}" in plan or ix in plan, (
                f"{key} plan does not use {ix}:\n{plan}")


def test_deep_offset_plan_does_not_seq_scan_after(engine, params):
    ensure_head(engine)
    with engine.connect() as _c:
        p = {**params, **fetch_anchor(_c, params)}
    case = CASES_BY_KEY["q_leads_deep_offset"]
    cursor_sql = case.optimized_sql_template.format(**p)
    with engine.connect() as conn:
        plan = "\n".join(r[0] for r in conn.execute(
            text("EXPLAIN (ANALYZE, BUFFERS) " + cursor_sql)).fetchall())
    assert "Index Scan" in plan
    assert "Seq Scan" not in plan, f"cursor page plan still seq-scans:\n{plan}"


def test_five_optimized_queries_improve_30pct(engine, params, cfg):
    """Before (no perf indexes, baseline SQL) vs after (indexes + optimized SQL).
    Median of 5 runs per form, same session. Every one of the 5 must improve
    by >= 30%."""
    ensure_baseline(engine)
    before = {}
    for key in OPTIMIZED_KEYS:
        case = CASES_BY_KEY[key]
        before[key] = median_ms(engine, render(case, params))

    ensure_head(engine)
    with engine.connect() as _c:
        p = {**params, **fetch_anchor(_c, params)}
    after = {}
    for key in OPTIMIZED_KEYS:
        case = CASES_BY_KEY[key]
        tpl = case.optimized_sql_template
        sql = render(case, params) if tpl is None else tpl.format(**p)
        after[key] = median_ms(engine, sql)

    improved = 0
    for key in OPTIMIZED_KEYS:
        b, a = before[key], after[key]
        assert a < b, f"{key}: after ({a:.2f}ms) not faster than before ({b:.2f}ms)"
        if (b - a) / b >= 0.30:
            improved += 1
    assert improved == 5, (
        "only {i}/5 queries improved >=30%: ".format(i=improved) +
        "; ".join(f"{k}: {before[k]:.1f}->{after[k]:.1f}ms" for k in OPTIMIZED_KEYS)
    )


def test_baseline_plan_is_seq_scan_before_indexes(engine, params):
    ensure_baseline(engine)
    sql = render(CASES_BY_KEY["q_leads_by_org_status"], params)
    with engine.connect() as conn:
        plan = "\n".join(r[0] for r in conn.execute(
            text("EXPLAIN (ANALYZE, BUFFERS) " + sql)).fetchall())
    assert "Seq Scan" in plan, f"expected seq scan on baseline plan:\n{plan}"
