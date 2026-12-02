"""Seed reproducible fictional CRM data (COPY-based, deterministic).

Fictional data only - no real persons/enterprises, no client names (ticket
data & confidentiality rules).

Scales: --scale full (production-like workload used for the report) and
--scale test (compact dataset used by the pytest suite, same shapes).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import argparse
import csv
import io
import json
import os
import random
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.db import make_engine
from app.queries import ORG_A, ORG_B, ORG_C, SITE_MAIN

ORG_SIZES = {
    ORG_A: 0.44,
    ORG_B: 0.30,
    ORG_C: 0.26,
}
ACTIONS = ["lead.created", "lead.status_changed", "contact.updated", "interaction.logged"]
REGIONS = ["cn-north", "cn-east", "cn-south", "cn-west", "cn-central"]
CHANNELS = ["call", "email", "wechat", "meeting", "visit"]
LEAD_SOURCES = ["referral", "inbound", "event", "campaign", "partner"]
T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
T_SPAN = int((datetime(2026, 11, 30, tzinfo=timezone.utc) - T0).total_seconds())

SCALES = {
    "full": {"contacts": 50_000, "leads": 250_000, "interactions": 200_000, "audit": 600_000},
    # test: compact but with enough org-A leads for a deep offset page to have
    # a measurable baseline (~14k matching rows before the offset)
    "test": {"contacts": 500, "leads": 20_000, "interactions": 2_000, "audit": 6_000},
}

OWNERS_PER_ORG = 20
BASE_TS_FMT = "%Y-%m-%d %H:%M:%S.%f+00"


def rand_ts(r: random.Random) -> str:
    return (T0 + timedelta(seconds=r.randrange(T_SPAN))).strftime(BASE_TS_FMT)


def seed(engine, scale: str) -> dict:
    counts = SCALES[scale]
    r = random.Random(2979)
    orgs = list(ORG_SIZES)

    owners = {o: [uuid.UUID(int=r.getrandbits(128)) for _ in range(OWNERS_PER_ORG)] for o in orgs}

    def weighted_org() -> object:
        x = r.random()
        acc = 0.0
        for o, w in ORG_SIZES.items():
            acc += w
            if x <= acc:
                return o
        return orgs[-1]

    def copy_rows(conn, table: str, cols: list[str], rows_iter) -> None:
        buf = io.StringIO()
        writer = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        n = 0
        for row in rows_iter:
            writer.writerow(row)
            n += 1
            if n % 5000 == 0:
                buf.seek(0)
                conn.connection.cursor().copy_expert(
                    f"COPY {table} ({','.join(cols)}) FROM STDIN WITH (FORMAT csv)", buf
                )
                buf = io.StringIO()
                writer = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        if n % 5000:
            buf.seek(0)
            conn.connection.cursor().copy_expert(
                f"COPY {table} ({','.join(cols)}) FROM STDIN WITH (FORMAT csv)", buf
            )

    common = "id, org_id, site_id, created_at, created_by, updated_at, deleted_at"

    contact_ids: list[uuid.UUID] = []
    first_email = None

    with engine.begin() as conn:
        conn.execute(text("TRUNCATE crm_audit_log, crm_interactions, crm_leads, crm_contacts"))

        # contacts ------------------------------------------------------------
        def contact_rows():
            nonlocal first_email
            for i in range(counts["contacts"]):
                org = weighted_org()
                cid = uuid.uuid4()
                contact_ids.append(cid)
                email = f"contact{i}@company{i}.example"
                if first_email is None:
                    first_email = email
                owner = r.choice(owners[org])
                ts = rand_ts(r)
                upd = ts
                yield (str(cid), str(org), str(SITE_MAIN), ts, str(owner), upd, None,
                       f"Company {i}", f"Person {i}", email,
                       f"+86-138{r.randrange(10**8):08d}", r.choice(["A", "B", "C"]))

        copy_rows(conn, "crm_contacts",
                  common.split(", ") + ["company_name", "contact_name", "email", "phone", "tier"],
                  contact_rows())

        # leads ---------------------------------------------------------------
        def lead_rows():
            for i in range(counts["leads"]):
                org = weighted_org()
                x = r.random()
                status = "OPEN" if x < 0.70 else ("WON" if x < 0.85 else "LOST")
                ts = rand_ts(r)
                yield (str(uuid.uuid4()), str(org), str(SITE_MAIN), ts, str(r.choice(owners[org])),
                       ts, None, f"Deal {i}", r.choice(["prospect", "qualified", "proposal", "negotiation"]),
                       status, str(r.choice(owners[org])), str(r.choice(contact_ids)),
                       r.randrange(1_000, 5_000_000_00), r.choice(LEAD_SOURCES))

        copy_rows(conn, "crm_leads",
                  common.split(", ") + ["title", "stage", "status", "owner_id", "contact_id",
                                        "amount_cents", "source"],
                  lead_rows())

        # interactions --------------------------------------------------------
        def interaction_rows():
            for i in range(counts["interactions"]):
                org = weighted_org()
                ts = rand_ts(r)
                occ = ts
                yield (str(uuid.uuid4()), str(org), str(SITE_MAIN), ts, str(r.choice(owners[org])),
                       ts, None, str(r.choice(contact_ids)), None, r.choice(CHANNELS),
                       f"Follow-up {i}", occ)

        copy_rows(conn, "crm_interactions",
                  common.split(", ") + ["contact_id", "lead_id", "channel", "subject", "occurred_at"],
                  interaction_rows())

        # audit ---------------------------------------------------------------
        def audit_rows():
            for i in range(counts["audit"]):
                org = weighted_org()
                ts = rand_ts(r)
                payload = json.dumps({"region": r.choice(REGIONS), "seq": i})
                yield (str(uuid.uuid4()), str(org), str(SITE_MAIN), ts, str(r.choice(owners[org])),
                       ts, None, str(r.choice(owners[org])), r.choice(ACTIONS),
                       r.choice(["lead", "contact", "task"]), str(uuid.uuid4()), payload)

        copy_rows(conn, "crm_audit_log",
                  common.split(", ") + ["actor_id", "action", "target_type", "target_id", "payload"],
                  audit_rows())

        conn.execute(text("ANALYZE crm_contacts, crm_leads, crm_interactions, crm_audit_log"))

        # sample params for the query registry --------------------------------
        lead_id = conn.execute(
            text("SELECT id FROM crm_leads WHERE org_id=:o LIMIT 1"), {"o": str(ORG_A)}
        ).scalar()
        owner_id = conn.execute(
            text("SELECT owner_id FROM crm_leads WHERE org_id=:o LIMIT 1"), {"o": str(ORG_C)}
        ).scalar()
        open_count = conn.execute(
            text("SELECT COUNT(*) FROM crm_leads WHERE org_id=:o AND status='OPEN' AND deleted_at IS NULL"),
            {"o": str(ORG_A)},
        ).scalar()

    # deep-offset page: keep >=100 rows after the offset page
    deep_offset = max(1000, int(open_count) - 100)
    params = {
        "org_a": str(ORG_A),
        "org_b": str(ORG_B),
        "org_c": str(ORG_C),
        "site_main": str(SITE_MAIN),
        "email": first_email,
        "lead_id": str(lead_id),
        "owner_id": str(owner_id),
        "deep_offset": deep_offset,
    }
    return params


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--scale", choices=sorted(SCALES), default="full")
    ap.add_argument("--params-out", default="output/sample_params.json")
    args = ap.parse_args()
    engine = make_engine(args.url)
    params = seed(engine, args.scale)
    os.makedirs(os.path.dirname(args.params_out) or ".", exist_ok=True)
    with open(args.params_out, "w", encoding="utf-8") as f:
        json.dump(params, f, indent=2)
    print(f"seeded scale={args.scale}; params -> {args.params_out}")


if __name__ == "__main__":
    main()
