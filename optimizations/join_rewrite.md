# Optimization 5 — correlated COUNT subquery → JOIN + GROUP BY

Query `q_pipeline_touches`. Ticket recommendation class: "rewriting queries"
(join-condition rewrite / predicate pushdown into the join).

## Before (correlated subquery, N+1 shape)

```sql
SELECT c.id, c.company_name,
       (SELECT COUNT(*) FROM crm_interactions i WHERE i.contact_id = c.id) AS total_touches
FROM crm_contacts c
WHERE c.org_id = '{org_a}' AND c.deleted_at IS NULL
ORDER BY c.created_at DESC, c.id DESC
LIMIT 200;
```

Cost driver: the plan carries a `SubPlan` re-executed once per outer row —
200 independent aggregation runs over `crm_interactions` (plan excerpt in the
report).

## After (single-pass join aggregation)

```sql
SELECT c.id, c.company_name, COUNT(i.id) AS total_touches
FROM crm_contacts c
JOIN crm_interactions i ON i.contact_id = c.id
WHERE c.org_id = '{org_a}' AND c.deleted_at IS NULL
GROUP BY c.id, c.company_name
ORDER BY c.created_at DESC, c.id DESC
LIMIT 200;
```

One join + one aggregation pass over the filtered contact set replaces the
per-row subplan. The per-key filter (`i.contact_id = c.id`) is pushed into the
join condition, and `ix_interactions_contact_occurred` (optimization 2's
migration) serves the join probe.
