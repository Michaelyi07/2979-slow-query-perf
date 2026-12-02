"""Enable PostgreSQL slow-query logging (200 ms threshold) for the load test.

Order原文: "enable PostgreSQL slow query logging (queries exceeding 200
milliseconds)". log_min_duration_statement is reloadable - no restart needed.

pg_stat_statements requires shared_preload_libraries (restart required); this
script checks it and prints the exact configuration steps if missing.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse
import sys

from sqlalchemy import text

from app.db import make_engine

SLOW_MS = 200


def setup(engine) -> dict:
    out: dict = {}
    with engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        out["version"] = conn.execute(text("SHOW server_version")).scalar()
        out["shared_preload_libraries"] = conn.execute(
            text("SHOW shared_preload_libraries")
        ).scalar()
        if "pg_stat_statements" not in (out["shared_preload_libraries"] or ""):
            print(
                "ERROR: pg_stat_statements is not in shared_preload_libraries.\n"
                "Add to postgresql.conf then RESTART the server:\n"
                "  shared_preload_libraries = 'pg_stat_statements'\n"
                "Then run: CREATE EXTENSION IF NOT EXISTS pg_stat_statements;",
                file=sys.stderr,
            )
            raise SystemExit(2)
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"))
        conn.execute(
            text("ALTER SYSTEM SET log_min_duration_statement = :ms"),
            {"ms": f"{SLOW_MS}ms"},
        )
        conn.execute(text("SELECT pg_reload_conf()"))
        out["log_directory"] = conn.execute(text("SHOW log_directory")).scalar()
        out["data_directory"] = conn.execute(text("SHOW data_directory")).scalar()
    # SIGHUP-based reload is applied at the next command boundary of each
    # backend - verify on a fresh connection
    import time
    for _ in range(20):
        time.sleep(0.5)
        with engine.connect() as conn:
            val = conn.execute(text("SHOW log_min_duration_statement")).scalar()
        if val == f"{SLOW_MS}ms":
            out["log_min_duration_statement"] = val
            break
    else:
        out["log_min_duration_statement"] = val
        print(f"WARNING: log_min_duration_statement still {val!r} after reload; "
              "check postgresql.auto.conf", file=sys.stderr)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="SQLAlchemy URL (default $DATABASE_URL)")
    args = ap.parse_args()
    engine = make_engine(args.url)
    info = setup(engine)
    print("capture setup OK")
    for k, v in info.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
