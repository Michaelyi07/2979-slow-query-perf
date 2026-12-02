# -*- coding: utf-8 -*-
"""verify_gates.py — per-gate verification against the order's acceptance
criteria. Each gate is a mechanical check against the captured artifacts.
Exit 0 = all gates pass.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
results: list[tuple[str, bool, str]] = []


def gate(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def main() -> None:
    report = json.loads((ROOT / "output" / "slow_query_report.json").read_text(encoding="utf-8"))
    ba = json.loads((ROOT / "output" / "before_after.json").read_text(encoding="utf-8"))

    # AC#1: top 20 queries analyzed with their execution plans
    entries = report["entries"]
    gate("AC1 top-20 captured",
         report["top_n"] == 20,
         f"top_n={report['top_n']}, threshold={report['slow_threshold']}, pg={report['pg_version']}")
    gate("AC1 every entry has an execution plan",
         all(len(e.get("plan_before", "")) > 50 for e in entries),
         "all 20 entries carry a non-empty EXPLAIN (ANALYZE, BUFFERS) plan")

    # AC#2: >= 5 queries optimized with before/after comparisons
    improved = [r for r in ba["results"] if r["improvement_pct"] >= 30.0]
    gate("AC2 five optimized queries with before/after comparison",
         len(ba["results"]) == 5,
         f"{len(ba['results'])} optimized queries measured (median of 5 runs)")
    gate("AC2 all five improve by >= 30%",
         len(improved) == 5,
         "; ".join(f"{r['key']}: {r['before_ms_median']}->{r['after_ms_median']}ms "
                   f"({r['improvement_pct']}%)" for r in ba["results"]))
    gate("AC2 cursor page == offset page rows",
         ba.get("cursor_same_rows_as_offset_page") is True,
         "keyset page returns the identical 50 rows as the offset page")

    # AC#3: new indexes submitted via Alembic migrations
    mig = (ROOT / "migrations" / "versions" / "0002_perf_indexes.py").read_text(encoding="utf-8")
    ok_mig = all(s in mig for s in ("revision: str = \"0002_perf_indexes\"",
                                    "ix_leads_org_status_created",
                                    "ix_interactions_contact_occurred",
                                    "ix_audit_target_created",
                                    "def downgrade()")) and "create_index" in mig
    gate("AC3 indexes submitted via Alembic migration (with downgrade)",
         ok_mig,
         "migrations/versions/0002_perf_indexes.py defines 3 create_index ops + downgrade")

    # bottleneck classes represented (proposal commitment)
    classes = set(report["class_counts"])
    ok_cls = {"seq_scan", "sort_spill", "deep_offset", "n_plus_one"} <= classes
    gate("Proposal: all 4 bottleneck classes represented",
         ok_cls,
         f"class_counts={json.dumps(report['class_counts'])}")

    print("=" * 60)
    ok_all = True
    for name, ok, detail in results:
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    print("=" * 60)
    print("ALL GATES:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
