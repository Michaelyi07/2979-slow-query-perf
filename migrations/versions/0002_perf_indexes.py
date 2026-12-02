"""performance indexes for the top slow queries

Revision ID: 0002_perf_indexes
Revises: 0001_initial_schema
Create Date: 2026-12-02

Three composite indexes (ticket: "New indexes must be submitted via Alembic
migrations"):
  ix_leads_org_status_created      crm_leads(org_id, status, created_at DESC, id DESC)
                                   - id tail column stabilizes the keyset/cursor order
  ix_interactions_contact_occurred crm_interactions(contact_id, occurred_at)
  ix_audit_target_created          crm_audit_log(target_type, target_id, created_at)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_perf_indexes"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_leads_org_status_created", "crm_leads",
        ["org_id", "status", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_interactions_contact_occurred", "crm_interactions",
        ["contact_id", "occurred_at"],
    )
    op.create_index(
        "ix_audit_target_created", "crm_audit_log",
        ["target_type", "target_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_audit_target_created", table_name="crm_audit_log")
    op.drop_index("ix_interactions_contact_occurred", table_name="crm_interactions")
    op.drop_index("ix_leads_org_status_created", table_name="crm_leads")
