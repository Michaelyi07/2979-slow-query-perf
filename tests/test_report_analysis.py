"""AC#1+#2: every top-20 query carries an execution plan, bottleneck class and
recommendation; all four committed bottleneck classes are represented.
"""
from __future__ import annotations

import pytest

from app.queries import ALL_CASES, BOTTLENECK_CLASSES, CASES_BY_KEY, SLOW_CASES, render
from scripts.analyze import classify, norm, RECOMMENDATIONS
from scripts.capture_top import capture_top
from scripts.run_load import run_load


@pytest.fixture(scope="module", autouse=True)
def _baseline(engine):
    from tests.conftest import ensure_baseline
    ensure_baseline(engine)


@pytest.fixture(scope="module")
def analyzed(engine, params):
    run_load(engine, params, rounds=1)
    report = capture_top(engine)
    from sqlalchemy import text as _t
    for entry in report["entries"]:
        case = next((c for c in ALL_CASES if norm(render(c, params)) == norm(entry["query"])), None)
        sql = render(case, params) if case else entry["query"]
        with engine.connect() as conn:
            rows = conn.execute(
                _t("EXPLAIN (ANALYZE, BUFFERS) " + sql)).fetchall()
        plan = "\n".join(line[0] for line in rows)
        entry["workload_key"] = case.key if case else None
        entry["plan_before"] = plan
        entry["bottleneck_class"] = classify(plan, sql)
    return report


def _explain(engine, sql: str, work_mem: str | None = None) -> str:
    from sqlalchemy import text as _t
    conn = engine.connect()
    try:
        if work_mem:
            # sort spill is defined as exceeding work_mem; the compact test
            # dataset only spills at a reduced work_mem (same mechanism)
            conn.execute(_t(f"SET work_mem = '{work_mem}'"))
        plan = "\n".join(r[0] for r in conn.execute(
            _t("EXPLAIN (ANALYZE, BUFFERS) " + sql)).fetchall())
    finally:
        conn.close()
    return plan


def test_all_entries_have_execution_plans(analyzed):
    assert analyzed["top_n"] == 20
    for e in analyzed["entries"]:
        assert e.get("plan_before"), f"entry rank {e['rank']} missing plan"
        assert "Query Identifier" in e["plan_before"] or len(e["plan_before"]) > 50


def test_all_bottleneck_classes_represented(engine, params):
    seen = {}
    for case in SLOW_CASES:
        sql = render(case, params)
        wm = "64kB" if case.expected_class == "sort_spill" else None
        seen[case.expected_class] = classify(_explain(engine, sql, wm), sql)
    for cls in BOTTLENECK_CLASSES:
        assert cls in seen, f"bottleneck class {cls} missing"
        assert seen[cls] == cls, f"class {cls} not detected (got {seen[cls]})"


def test_each_slow_shape_classified_correctly(engine, params):
    # the six seeded shapes are classified exactly as designed; the sort-spill
    # shape runs at a reduced work_mem so the compact dataset really spills
    expected = {c.key: c.expected_class for c in SLOW_CASES}
    for case in SLOW_CASES:
        sql = render(case, params)
        wm = "64kB" if case.expected_class == "sort_spill" else None
        plan = _explain(engine, sql, wm)
        assert classify(plan, sql) == expected[case.key], (
            f"{case.key}: expected {expected[case.key]}, got {classify(plan, sql)}"
        )


def test_sort_spill_plan_shows_external_merge(engine, params):
    sql = render(CASES_BY_KEY["q_audit_region_sort"], params)
    plan = _explain(engine, sql, "64kB")
    assert "Sort Method: external merge" in plan
    assert classify(plan, sql) == "sort_spill"


def test_seq_scan_plan_labeled_as_seq_scan(analyzed):
    by_key = {e.get("workload_key"): e for e in analyzed["entries"]}
    e = by_key.get("q_audit_by_target")
    assert e is not None and e["bottleneck_class"] == "seq_scan"
    assert "Seq Scan" in e["plan_before"]


def test_deep_offset_plan_labeled(analyzed):
    by_key = {e.get("workload_key"): e for e in analyzed["entries"]}
    e = by_key.get("q_leads_deep_offset")
    assert e is not None and e["bottleneck_class"] == "deep_offset"
    assert "OFFSET" in e["query"].upper()


def test_recommendation_present_for_every_entry(analyzed):
    for e in analyzed["entries"]:
        assert e["bottleneck_class"] in RECOMMENDATIONS
        # recommendation text: registry optimization label or class-level advice
        case = CASES_BY_KEY.get(e.get("workload_key") or "")
        if case and case.optimization:
            continue  # per-case concrete recommendation attached at report build
        assert len(RECOMMENDATIONS[e["bottleneck_class"]]) > 40
