"""Per-query EXPLAIN (ANALYZE, BUFFERS) analysis and bottleneck classification
for the captured top-20, plus concrete recommendations.

Classifier is plan-based (mechanism-level, not name-based):
  deep_offset  - SQL paginates with OFFSET >= 1000
  n_plus_one   - plan contains a correlated SubPlan / InitPlan re-executed per row
  sort_spill   - Sort node spilled to disk ("Sort Method: external merge")
  seq_scan     - large Seq Scan driving the plan

Captured pg_stat_statements texts (constants normalized to $n) are matched
back to the workload's QueryCase registry by structural normalization.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse
import json
import os
import re

from sqlalchemy import text

from app.db import make_engine
from app.queries import ALL_CASES, render

OFFSET_RE = re.compile(r"OFFSET\s+(\d+)", re.IGNORECASE)


def classify(plan_text: str, sql: str) -> str:
    m = OFFSET_RE.search(sql)
    if m and int(m.group(1)) >= 1000:
        return "deep_offset"
    if "SubPlan" in plan_text or re.search(r"InitPlan\s*\d", plan_text):
        return "n_plus_one"
    if "Sort Method: external merge" in plan_text or "Sort Method: external  sort" in plan_text:
        return "sort_spill"
    if "Seq Scan" in plan_text:
        return "seq_scan"
    return "other"


RECOMMENDATIONS = {
    "seq_scan": "Add a composite index matching the filter columns and the ORDER BY prefix "
                "(equality columns first, sort column last); submit via Alembic migration.",
    "sort_spill": "The sort spills to disk (Sort Method: external merge in the plan). Index the "
                  "ORDER BY columns to avoid the sort (also removes the spill), or materialize the "
                  "sort expression, or raise work_mem for this workload.",
    "deep_offset": "Replace LIMIT/OFFSET pagination with cursor (keyset) pagination over a stable "
                   "sort key (created_at, id); the offset scan disappears.",
    "n_plus_one": "The correlated subquery re-executes per outer row. Either index the subquery's "
                  "join column (e.g. contact_id, occurred_at) or rewrite to a single JOIN + GROUP BY.",
    "other": "Review the dominant plan node; not a spill, deep offset, correlated subplan or seq scan.",
}


def norm(sql: str) -> str:
    """Structural normal form: constants and $n params collapse to '?'. Lets us
    match pg_stat_statements' normalized texts back to the registry SQL."""
    s = re.sub(r"'(?:[^']|'')*'", "?", sql)
    s = re.sub(r"\$\d+", "?", s)
    s = re.sub(r"\b\d+\b", "?", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def explain(conn, sql: str) -> str:
    rows = conn.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + sql)).fetchall()
    return "\n".join(line[0] for line in rows)


def match_cases(params: dict) -> dict[str, QueryCaseLike]:
    return {norm(render(c, params)): c for c in ALL_CASES}  # type: ignore[name-defined]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--params", default="output/sample_params.json")
    ap.add_argument("--report", default="output/slow_query_report.json")
    ap.add_argument("--out", default="output/slow_query_report.json")
    args = ap.parse_args()
    with open(args.params, encoding="utf-8") as f:
        params = json.load(f)
    with open(args.report, encoding="utf-8") as f:
        report = json.load(f)

    lookup = match_cases(params)
    with engine_connect(args.url) as conn:
        for entry in report["entries"]:
            case = lookup.get(norm(entry["query"]))
            entry["workload_key"] = case.key if case else None
            if case is None:
                # not in the registry workload (e.g. an ad-hoc business query);
                # still classify it so every entry carries an analysis
                plan = explain(conn, entry["query"])
                entry["plan_before"] = plan
                entry["bottleneck_class"] = classify(plan, entry["query"])
                entry["recommendation"] = RECOMMENDATIONS[entry["bottleneck_class"]]
                continue
            sql = render(case, params)
            plan = explain(conn, sql)
            entry["plan_before"] = plan
            entry["bottleneck_class"] = classify(plan, sql)
            entry["recommendation"] = case.optimization or RECOMMENDATIONS[entry["bottleneck_class"]]
        report["classes_present"] = sorted({e["bottleneck_class"] for e in report["entries"]})
        counts: dict[str, int] = {}
        for e in report["entries"]:
            counts[e["bottleneck_class"]] = counts.get(e["bottleneck_class"], 0) + 1
        report["class_counts"] = counts

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"analyzed {len(report['entries'])} queries; classes: {report['class_counts']}")


def engine_connect(url: str | None):
    return make_engine(url).connect()


if __name__ == "__main__":
    main()
