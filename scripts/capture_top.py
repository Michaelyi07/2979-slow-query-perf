"""Extract the top-20 queries by total_exec_time from pg_stat_statements.

Order原文: "use pg_stat_statements to aggregate the top 20 most time-consuming
queries". Output: output/slow_query_report.json (report skeleton; the EXPLAIN
ANALYZE analysis is merged by scripts/analyze.py).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse
import json
import os

from sqlalchemy import text

from app.db import make_engine

# business-table queries only: exclude bookkeeping statements (SET/BEGIN/...)
# and the stats extension's own introspection SQL
FILTER_SQL = """
SELECT queryid, query, calls, total_exec_time, mean_exec_time, rows,
       shared_blks_read, shared_blks_hit, temp_blks_written
FROM pg_stat_statements
WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
  AND query LIKE '%crm_%'
  AND query NOT LIKE 'EXPLAIN%'
  AND query NOT LIKE '%pg_stat_statements%'
  AND query NOT LIKE '%pg_catalog%'
  AND query NOT LIKE 'SET %'
  AND query NOT LIKE 'SHOW %'
  AND query NOT LIKE 'RESET %'
  AND query NOT LIKE 'COPY %'
  AND query NOT LIKE 'TRUNCATE %'
  AND query NOT LIKE 'ANALYZE %'
  AND query NOT LIKE 'ALTER %'
ORDER BY total_exec_time DESC
LIMIT 20
"""


def capture_top(engine) -> dict:
    with engine.connect() as conn:
        pg_version = conn.execute(text("SHOW server_version")).scalar()
        threshold = conn.execute(text("SHOW log_min_duration_statement")).scalar()
        rows = conn.execute(text(FILTER_SQL)).fetchall()
        entries = []
        for rank, r in enumerate(rows, start=1):
            entries.append({
                "rank": rank,
                "queryid": str(r.queryid),
                "query": r.query,
                "calls": r.calls,
                "total_exec_time_ms": round(float(r.total_exec_time), 3),
                "mean_exec_time_ms": round(float(r.mean_exec_time), 3),
                "rows": r.rows,
                "shared_blks_read": r.shared_blks_read,
                "shared_blks_hit": r.shared_blks_hit,
                "temp_blks_written": r.temp_blks_written,
            })
        return {
            "pg_version": pg_version,
            "slow_threshold": threshold,
            "top_n": len(entries),
            "entries": entries,
        }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--out", default="output/slow_query_report.json")
    args = ap.parse_args()
    engine = make_engine(args.url)
    report = capture_top(engine)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"captured top {report['top_n']} queries (threshold={report['slow_threshold']}) -> {args.out}")


if __name__ == "__main__":
    main()
