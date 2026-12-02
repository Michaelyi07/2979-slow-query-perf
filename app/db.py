"""Database engine / configuration.

All configuration is read from environment variables (order convention:
"configuration and secrets are read exclusively from environment variables").
"""
from __future__ import annotations

import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase

DEFAULT_DATABASE_URL = "postgresql+psycopg2://postgres@127.0.0.1:5433/clawhunt_2979"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url(), pool_pre_ping=True)


class Base(DeclarativeBase):
    pass


# Common columns mandated by the ticket's unified technical conventions.
# Order原文 (verbatim): "id (UUID), org_id, site_id, created_at, created_by,
# updated_at, deleted_at (soft delete)".
COMMON_COLUMNS = (
    "id uuid PRIMARY KEY DEFAULT gen_random_uuid()",
    "org_id uuid NOT NULL",
    "site_id uuid NOT NULL",
    "created_at timestamptz NOT NULL DEFAULT now()",
    "created_by uuid",
    "updated_at timestamptz NOT NULL DEFAULT now()",
    "deleted_at timestamptz",
)


def ensure_extensions(conn) -> None:
    """pg_stat_statements requires shared_preload_libraries (documented in
    README). This helper creates the extension once the library is preloaded."""
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"))
