"""Load scenario: reset pg_stat_statements, run the 20-query workload, keep
slow-query log enabled (setup_capture.py runs first).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse
import json
import os
import time

from sqlalchemy import text

from app.db import make_engine
from app.queries import ALL_CASES, render


def run_load(engine, params: dict, rounds: int = 3) -> list[dict]:
    with engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        conn.execute(text("SELECT pg_stat_statements_reset()"))
        summary = []
        for round_no in range(1, rounds + 1):
            for case in ALL_CASES:
                sql = render(case, params)
                t0 = time.perf_counter()
                result = conn.execute(text(sql))
                rows = result.fetchall()
                dur_ms = (time.perf_counter() - t0) * 1000
                summary.append({
                    "round": round_no,
                    "key": case.key,
                    "rows": len(rows),
                    "duration_ms": round(dur_ms, 2),
                })
        return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--params", default="output/sample_params.json")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--out", default="output/load_summary.json")
    args = ap.parse_args()
    with open(args.params, encoding="utf-8") as f:
        params = json.load(f)
    engine = make_engine(args.url)
    summary = run_load(engine, params, args.rounds)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"rounds": args.rounds, "queries": len(ALL_CASES), "runs": summary},
                  f, indent=2)
    slow = [s for s in summary if s["duration_ms"] > 200]
    print(f"load done: {len(summary)} executions, {len(slow)} over 200ms threshold")


if __name__ == "__main__":
    main()
