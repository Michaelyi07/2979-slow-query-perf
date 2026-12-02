# Optimization 4 — offset → cursor (keyset) pagination

Query `q_leads_deep_offset`. Ticket recommendation: "changing pagination to
cursor-based".

## Before (LIMIT/OFFSET deep page)

```sql
SELECT id, title, status, amount_cents, created_at
FROM crm_leads
WHERE org_id = '{org_a}' AND status = 'OPEN' AND deleted_at IS NULL
ORDER BY created_at DESC, id DESC
LIMIT 50 OFFSET {deep_offset};
```

Cost driver: the engine must produce and order EVERY matching row (plan shows
`Sort Method: external merge` at production volume), then throw away
`{deep_offset}` rows before returning 50. Latency grows linearly with page
depth.

## After (keyset/cursor page on ix_leads_org_status_created)

```sql
SELECT id, title, status, amount_cents, created_at
FROM crm_leads
WHERE org_id = '{org_a}' AND status = 'OPEN' AND deleted_at IS NULL
  AND (created_at, id) < ('{anchor_ts}', '{anchor_id}')
ORDER BY created_at DESC, id DESC
LIMIT 50;
```

The anchor is the row immediately preceding the offset page in keyset order,
so this page returns the IDENTICAL 50 rows as the offset page — verified by
`tests/test_before_after.py::test_cursor_page_returns_same_rows_as_offset_page`.
The composite index `(org_id, status, created_at DESC, id DESC)` serves both
the filter and the row-wise comparison; deep pages cost the same as page 1.

Semantics note (stated in the report): cursor pagination supports sequential
"next/previous page" navigation, not arbitrary random page jumps — the
client's frontend workbench pager switches to prev/next anchors.
