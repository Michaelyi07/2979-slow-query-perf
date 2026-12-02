"""Shared fixtures: dedicated test database on PostgreSQL 16, schema built by
Alembic migrations (never create_all), seeded with the compact test dataset.

Baseline state for every module = initial schema WITHOUT the performance
indexes (0001_initial_schema). Modules that need the indexes apply them via
alembic and restore the baseline afterwards.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

TEST_DB = "clawhunt_2979_test"
TEST_URL = f"postgresql+psycopg2://postgres@127.0.0.1:5433/{TEST_DB}"

PERF_INDEXES = ["ix_leads_org_status_created", "ix_interactions_contact_occurred",
                "ix_audit_target_created"]


def alembic_cfg() -> Config:
    os.chdir(REPO_ROOT)
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_URL)
    return cfg


def existing_perf_indexes(engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT indexname FROM pg_indexes WHERE tablename IN "
            "('crm_leads','crm_interactions','crm_audit_log')"
        )).fetchall()
    names = {r[0] for r in rows}
    return [i for i in PERF_INDEXES if i in names]


def ensure_baseline(engine) -> None:
    """Drop the perf indexes if present (back to 0001 state), keep seed data."""
    if existing_perf_indexes(engine):
        command.downgrade(alembic_cfg(), "-1")


def ensure_head(engine) -> None:
    if not existing_perf_indexes(engine):
        command.upgrade(alembic_cfg(), "head")


@pytest.fixture(scope="session")
def engine():
    admin = create_engine("postgresql+psycopg2://postgres@127.0.0.1:5433/postgres",
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {TEST_DB}"))
    admin.dispose()

    eng = create_engine(TEST_URL, isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"))
        conn.execute(text("ALTER SYSTEM SET log_min_duration_statement = '200ms'"))
        conn.execute(text("SELECT pg_reload_conf()"))
    command.upgrade(alembic_cfg(), "head")

    from scripts.seed import seed
    params = seed(eng, "test")
    command.downgrade(alembic_cfg(), "-1")  # baseline = initial schema, no perf indexes
    yield eng
    eng.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture(scope="session")
def params(engine):
    from scripts.seed import seed
    return seed(engine, "test")


@pytest.fixture(scope="session")
def cfg():
    return alembic_cfg()


@pytest.fixture(scope="session")
def slow_threshold_check(engine):
    with engine.connect() as conn:
        val = conn.execute(text("SHOW log_min_duration_statement")).scalar()
    assert val == "200ms", f"slow log threshold not 200ms: {val!r}"
    return val
