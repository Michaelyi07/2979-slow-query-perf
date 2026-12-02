"""Query registry for the load scenario and the slow-query capture.

Six seeded slow-query shapes (covering the four bottleneck classes the
proposal committed to: seq scan / sort spill / deep offset / N+1) plus
fourteen routine business queries = the 20-query workload.

The five implemented optimizations:
  1. q_leads_by_org_status  -> composite index (org_id, status, created_at DESC, id DESC)
  2. q_contact_last_touch   -> composite index (contact_id, occurred_at)
  3. q_audit_by_target      -> composite index (target_type, target_id, created_at)
  4. q_leads_deep_offset    -> same leads index + offset->cursor pagination rewrite
  5. q_pipeline_touches     -> correlated-subquery -> JOIN + GROUP BY rewrite
     (join-condition rewrite: the per-row subquery is pushed down into a
      single joined aggregation)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field


ORG_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
ORG_B = uuid.UUID("22222222-2222-2222-2222-222222222222")
ORG_C = uuid.UUID("33333333-3333-3333-3333-333333333333")
SITE_MAIN = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


@dataclass
class QueryCase:
    key: str
    sql_template: str
    family: str = "business"
    expected_class: str | None = None          # seeded bottleneck class (slow shapes only)
    optimized_sql_template: str | None = None  # set for the 5 optimized queries
    optimization: str | None = None            # human-readable optimization label
    needs: list[str] = field(default_factory=list)  # dynamic params this case requires


# ---------------------------------------------------------------- slow shapes
SLOW_CASES: list[QueryCase] = [
    QueryCase(
        key="q_leads_by_org_status",
        family="business",
        expected_class="seq_scan",
        optimization="composite index ix_leads_org_status_created (org_id, status, created_at DESC, id DESC)",
        needs=["org_a"],
        sql_template="""SELECT id, title, status, amount_cents, created_at
FROM crm_leads
WHERE org_id = '{org_a}' AND status = 'OPEN' AND deleted_at IS NULL
ORDER BY created_at DESC, id DESC
LIMIT 50""",
        # identical result set after the index; only the access path changes
        optimized_sql_template="""SELECT id, title, status, amount_cents, created_at
FROM crm_leads
WHERE org_id = '{org_a}' AND status = 'OPEN' AND deleted_at IS NULL
ORDER BY created_at DESC, id DESC
LIMIT 50""",
    ),
    QueryCase(
        key="q_contact_last_touch",
        family="business",
        expected_class="n_plus_one",
        optimization="composite index ix_interactions_contact_occurred (contact_id, occurred_at); N+1 subquery becomes an index-only lookup",
        needs=["org_a"],
        sql_template="""SELECT c.id, c.company_name,
       (SELECT MAX(i.occurred_at) FROM crm_interactions i WHERE i.contact_id = c.id) AS last_touch_at
FROM crm_contacts c
WHERE c.org_id = '{org_a}' AND c.deleted_at IS NULL
ORDER BY c.created_at DESC, c.id DESC
LIMIT 100""",
        optimized_sql_template="""SELECT c.id, c.company_name,
       (SELECT MAX(i.occurred_at) FROM crm_interactions i WHERE i.contact_id = c.id) AS last_touch_at
FROM crm_contacts c
WHERE c.org_id = '{org_a}' AND c.deleted_at IS NULL
ORDER BY c.created_at DESC, c.id DESC
LIMIT 100""",
    ),
    QueryCase(
        key="q_audit_by_target",
        family="business",
        expected_class="seq_scan",
        optimization="composite index ix_audit_target_created (target_type, target_id, created_at)",
        needs=["org_a", "lead_id"],
        sql_template="""SELECT id, action, payload, created_at
FROM crm_audit_log
WHERE org_id = '{org_a}' AND target_type = 'lead' AND target_id = '{lead_id}' AND deleted_at IS NULL
ORDER BY created_at DESC
LIMIT 20""",
        optimized_sql_template="""SELECT id, action, payload, created_at
FROM crm_audit_log
WHERE org_id = '{org_a}' AND target_type = 'lead' AND target_id = '{lead_id}' AND deleted_at IS NULL
ORDER BY created_at DESC
LIMIT 20""",
    ),
    QueryCase(
        key="q_leads_deep_offset",
        family="business",
        expected_class="deep_offset",
        optimization="offset->cursor pagination on ix_leads_org_status_created (keyset: (created_at, id) < anchor)",
        needs=["org_a", "deep_offset"],
        sql_template="""SELECT id, title, status, amount_cents, created_at
FROM crm_leads
WHERE org_id = '{org_a}' AND status = 'OPEN' AND deleted_at IS NULL
ORDER BY created_at DESC, id DESC
LIMIT 50 OFFSET {deep_offset}""",
        # cursor version: same rows as the offset page (anchor = first row of
        # the offset page), keyset condition replaces the offset scan
        optimized_sql_template="""SELECT id, title, status, amount_cents, created_at
FROM crm_leads
WHERE org_id = '{org_a}' AND status = 'OPEN' AND deleted_at IS NULL
  AND (created_at, id) < ('{anchor_ts}', '{anchor_id}')
ORDER BY created_at DESC, id DESC
LIMIT 50""",
    ),
    QueryCase(
        key="q_pipeline_touches",
        family="business",
        expected_class="n_plus_one",  # correlated-subquery (SubPlan) shape; fix = rewrite
        optimization="query rewrite: correlated COUNT subquery -> JOIN + GROUP BY (join-condition rewrite / predicate pushdown into the join)",
        needs=["org_a"],
        sql_template="""SELECT c.id, c.company_name,
       (SELECT COUNT(*) FROM crm_interactions i WHERE i.contact_id = c.id) AS total_touches
FROM crm_contacts c
WHERE c.org_id = '{org_a}' AND c.deleted_at IS NULL
ORDER BY c.created_at DESC, c.id DESC
LIMIT 200""",
        optimized_sql_template="""SELECT c.id, c.company_name, COUNT(i.id) AS total_touches
FROM crm_contacts c
JOIN crm_interactions i ON i.contact_id = c.id
WHERE c.org_id = '{org_a}' AND c.deleted_at IS NULL
GROUP BY c.id, c.company_name
ORDER BY c.created_at DESC, c.id DESC
LIMIT 200""",
    ),
    QueryCase(
        key="q_audit_region_sort",
        family="business",
        expected_class="sort_spill",
        # analysis-only: recommendation (expression index / materialized region
        # column) is reported but NOT implemented - outside the 5-optimization set
        # NOTE: no LIMIT - a top-N heapsort never spills to disk; the full
        # ordered export (audit report export shape) is what spills
        needs=["org_a"],
        sql_template="""SELECT id, action, payload->>'region' AS region, created_at
FROM crm_audit_log
WHERE org_id = '{org_a}' AND deleted_at IS NULL
ORDER BY payload->>'region', created_at""",
    ),
]

# ------------------------------------------------------------ routine queries
ROUTINE_CASES: list[QueryCase] = [
    QueryCase(
        key="q_contacts_by_org_page",
        needs=["org_b"],
        sql_template="""SELECT id, company_name, contact_name, tier, created_at
FROM crm_contacts WHERE org_id = '{org_b}' AND deleted_at IS NULL
ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 40""",
    ),
    QueryCase(
        key="q_contact_by_email",
        needs=["email"],
        sql_template="""SELECT id, company_name, contact_name, tier
FROM crm_contacts WHERE email = '{email}' AND deleted_at IS NULL LIMIT 5""",
    ),
    QueryCase(
        key="q_leads_by_owner",
        needs=["owner_id"],
        sql_template="""SELECT id, title, stage, amount_cents, created_at
FROM crm_leads WHERE owner_id = '{owner_id}' AND status = 'OPEN' AND deleted_at IS NULL
ORDER BY created_at DESC LIMIT 20""",
    ),
    QueryCase(
        key="q_interactions_recent",
        needs=["org_c"],
        sql_template="""SELECT id, contact_id, channel, subject, occurred_at
FROM crm_interactions WHERE org_id = '{org_c}' AND occurred_at >= '2026-11-01'
ORDER BY occurred_at DESC LIMIT 50""",
    ),
    QueryCase(
        key="q_leads_count_by_stage",
        needs=["org_b"],
        sql_template="""SELECT stage, COUNT(*) AS cnt FROM crm_leads
WHERE org_id = '{org_b}' AND deleted_at IS NULL GROUP BY stage""",
    ),
    QueryCase(
        key="q_contacts_tier_summary",
        needs=["org_c"],
        sql_template="""SELECT tier, COUNT(*) AS cnt FROM crm_contacts
WHERE org_id = '{org_c}' AND deleted_at IS NULL GROUP BY tier""",
    ),
    QueryCase(
        key="q_audit_recent",
        needs=["org_c"],
        sql_template="""SELECT id, actor_id, action, target_type, created_at
FROM crm_audit_log WHERE org_id = '{org_c}' AND deleted_at IS NULL
ORDER BY created_at DESC LIMIT 30""",
    ),
    QueryCase(
        key="q_leads_pipeline_sum",
        needs=["org_c"],
        sql_template="""SELECT SUM(amount_cents) AS pipeline FROM crm_leads
WHERE org_id = '{org_c}' AND status IN ('OPEN', 'WON') AND deleted_at IS NULL""",
    ),
    QueryCase(
        key="q_interactions_channel_counts",
        needs=["org_b"],
        sql_template="""SELECT channel, COUNT(*) AS cnt FROM crm_interactions
WHERE org_id = '{org_b}' AND occurred_at >= '2026-06-01' GROUP BY channel""",
    ),
    QueryCase(
        key="q_contact_name_search",
        needs=["org_c"],
        sql_template="""SELECT id, company_name, contact_name FROM crm_contacts
WHERE org_id = '{org_c}' AND company_name LIKE 'Company 1%' AND deleted_at IS NULL
LIMIT 20""",
    ),
    QueryCase(
        key="q_leads_by_source",
        needs=["org_b"],
        sql_template="""SELECT id, title, source, amount_cents FROM crm_leads
WHERE org_id = '{org_b}' AND source = 'referral' AND deleted_at IS NULL
ORDER BY created_at DESC LIMIT 20""",
    ),
    QueryCase(
        key="q_audit_by_action",
        needs=["org_b"],
        sql_template="""SELECT id, actor_id, target_type, target_id, created_at
FROM crm_audit_log WHERE org_id = '{org_b}' AND action = 'lead.status_changed'
ORDER BY created_at DESC LIMIT 50""",
    ),
    QueryCase(
        key="q_leads_won_by_owner",
        needs=["owner_id"],
        sql_template="""SELECT owner_id, COUNT(*) AS won, SUM(amount_cents) AS won_amount
FROM crm_leads WHERE org_id = '{org_c}' AND status = 'WON' AND deleted_at IS NULL
GROUP BY owner_id""",
    ),
    QueryCase(
        key="q_contacts_recently_updated",
        needs=["org_b"],
        sql_template="""SELECT id, company_name, updated_at FROM crm_contacts
WHERE org_id = '{org_b}' AND updated_at >= '2026-11-20' AND deleted_at IS NULL
LIMIT 30""",
    ),
]

ALL_CASES: list[QueryCase] = SLOW_CASES + ROUTINE_CASES
CASES_BY_KEY: dict[str, QueryCase] = {c.key: c for c in ALL_CASES}

# The 5 optimized queries (acceptance criterion #2)
OPTIMIZED_KEYS = [
    "q_leads_by_org_status",
    "q_contact_last_touch",
    "q_audit_by_target",
    "q_leads_deep_offset",
    "q_pipeline_touches",
]

BOTTLENECK_CLASSES = ("seq_scan", "sort_spill", "deep_offset", "n_plus_one")


def render(case: QueryCase, params: dict) -> str:
    sql = case.sql_template
    missing = [k for k in case.needs if k not in params]
    if missing:
        raise KeyError(f"missing params for {case.key}: {missing}")
    return sql.format(**params)
