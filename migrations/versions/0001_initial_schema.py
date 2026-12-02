"""initial schema: CRM stub tables with the ticket's unified columns

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-02

Unified columns mandated by the ticket (verbatim): id (UUID), org_id, site_id,
created_at, created_by, updated_at, deleted_at (soft delete). Monetary amounts
stored as integer cents (amount_cents).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _common() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "crm_contacts",
        *_common(),
        sa.Column("company_name", sa.String(200), nullable=False),
        sa.Column("contact_name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(200), nullable=True),
        sa.Column("phone", sa.String(50), nullable=True),
        sa.Column("tier", sa.String(20), nullable=True),
    )
    op.create_table(
        "crm_leads",
        *_common(),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("stage", sa.String(30), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("owner_id", UUID(as_uuid=True), nullable=True),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=True),
        sa.Column("amount_cents", sa.BigInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("source", sa.String(50), nullable=True),
    )
    op.create_table(
        "crm_interactions",
        *_common(),
        sa.Column("contact_id", UUID(as_uuid=True), nullable=True),
        sa.Column("lead_id", UUID(as_uuid=True), nullable=True),
        sa.Column("channel", sa.String(30), nullable=True),
        sa.Column("subject", sa.String(300), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.create_table(
        "crm_audit_log",
        *_common(),
        sa.Column("actor_id", UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("target_type", sa.String(30), nullable=False),
        sa.Column("target_id", UUID(as_uuid=True), nullable=True),
        sa.Column("payload", JSONB, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("crm_audit_log")
    op.drop_table("crm_interactions")
    op.drop_table("crm_leads")
    op.drop_table("crm_contacts")
