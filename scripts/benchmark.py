"""Before/after latency benchmark for the 5 optimized queries.

Phases (run sequentially, same machine/session):
  --phase before : baseline SQL, no performance indexes (schema at initial migration)
  --phase after  : optimized SQL, indexes applied (alembic upgrade head)

Each phase measures the 5 target queries REPS times and records the median.
The cursor page is additionally verified to return the identical row set as
the offset page (same anchor semantics). Output: output/before_after_{phase}.json
(merge with --merge).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse
import json
import os
import statistics
import time

from sqlalchemy import text

from app.db import make_engine
from app.queries import CASES_BY_KEY, OPTIMIZED_KEYS, render

REPS = 5


def fetch_anchor(conn, params: dict) -> dict:
    """Anchor = the row immediately preceding the offset page in keyset order,
    so the cursor page returns the identical 50 rows as the offset page."""
    count = conn.execute(text(
        "SELECT COUNT(*) FROM crm_leads WHERE org_id = :o AND status = 'OPEN' AND deleted_at IS NULL"
    ), {"o": params["org_a"]}).scalar()
    offset = int(params["deep_offset"])
    if count <= offset + 50:
        offset = max(1, int(count) - 100)
    row = conn.execute(text(
        "SELECT created_at, id FROM crm_leads WHERE org_id = :o AND status = 'OPEN' AND deleted_at IS NULL "
        "ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET :off"
    ), {"o": params["org_a"], "off": offset - 1}).fetchone()
    return {"anchor_ts": str(row[0]), "anchor_id": str(row[1]), "deep_offset": offset}


def median_ms(engine, sql: str, reps: int = REPS) -> float:
    times = []
    with engine.connect() as conn:
        for _ in range(reps):
            t0 = time.perf_counter()
            conn.execute(text(sql)).fetchall()
            times.append((time.perf_counter() - t0) * 1000)
    return statistics.median(times)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--params", default="output/sample_params.json")
    ap.add_argument("--phase", choices=["before", "after"], default=None)
    ap.add_argument("--merge", action="store_true",
                    help="merge before/after json files into before_after.json")
    ap.add_argument("--out", default="output")
    args = ap.parse_args()

    if not args.phase:
        args.phase = "before"
    if args.merge:
        before = json.load(open(os.path.join(args.out, "before_after_before.json"), encoding="utf-8"))
        after = json.load(open(os.path.join(args.out, "before_after_after.json"), encoding="utf-8"))
        amap = {r["key"]: r for r in after["results"]}
        merged = []
        for rb in before["results"]:
            ra = amap[rb["key"]]
            merged.append({
                "key": rb["key"],
                "optimization": rb["optimization"],
                "before_ms_median": rb["median_ms"],
                "after_ms_median": ra["median_ms"],
                "improvement_pct": round((rb["median_ms"] - ra["median_ms"]) / rb["median_ms"] * 100, 1),
            })
        payload = {"reps": REPS,
                   "cursor_same_rows_as_offset_page": after.get("cursor_same_rows_as_offset_page"),
                   "results": merged}
        out = os.path.join(args.out, "before_after.json")
        json.dump(payload, open(out, "w", encoding="utf-8"), indent=2)
        for r in merged:
            print(f"{r['key']}: before={r['before_ms_median']}ms after={r['after_ms_median']}ms "
                  f"improvement={r['improvement_pct']}%")
        print(f"cursor page == offset page rows: {payload['cursor_same_rows_as_offset_page']}")
        return

    with open(args.params, encoding="utf-8") as f:
        params = json.load(f)
    engine = make_engine(args.url)
    if args.phase == "after":
        with engine.connect() as conn:
            params = {**params, **fetch_anchor(conn, params)}

    results = []
    for key in OPTIMIZED_KEYS:
        case = CASES_BY_KEY[key]
        if args.phase == "before":
            sql = render(case, params)
        else:
            tpl = case.optimized_sql_template
            if tpl is None:  # pure-index optimization: SQL unchanged
                sql = render(case, params)
            else:
                sql = tpl.format(**params)
        results.append({
            "key": key,
            "optimization": case.optimization,
            "median_ms": round(median_ms(engine, sql), 3),
        })

    payload: dict = {"phase": args.phase, "reps": REPS, "results": results}
    if args.phase == "after":
        case = CASES_BY_KEY["q_leads_deep_offset"]
        offset_sql = render(case, params)
        cursor_sql = case.optimized_sql_template.format(**params)
        with engine.connect() as conn:
            rows_offset = [tuple(map(str, r)) for r in conn.execute(text(offset_sql)).fetchall()]
            rows_cursor = [tuple(map(str, r)) for r in conn.execute(text(cursor_sql)).fetchall()]
        payload["cursor_same_rows_as_offset_page"] = rows_offset == rows_cursor

    out = os.path.join(args.out, f"before_after_{args.phase}.json")
    os.makedirs(args.out, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    for r in results:
        print(f"{r['key']}: median={r['median_ms']}ms")
    if "cursor_same_rows_as_offset_page" in payload:
        print(f"cursor page == offset page rows: {payload['cursor_same_rows_as_offset_page']}")


if __name__ == "__main__":
    main()
