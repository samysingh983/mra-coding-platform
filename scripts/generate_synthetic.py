"""Bulk-load realistic synthetic work-queue data for performance testing (NF1).

Everything is generated inside PostgreSQL with set-based INSERT ... SELECT generate_series, so 200k
opportunities load in seconds rather than minutes. Values are derived from hashtext() of the row
coordinates instead of random(), so every run produces the same data (reproducible benchmarks).

Shape of the data (per --opportunities N):
- ~N/3 members (1-5 opportunities each, avg 3), 4 providers, 3 payers, ~8% of members dual-covered.
- 95% of opportunities generated per member: ~88% payment year 2025 ("current"), ~12% 2024 ("dropped").
  The other 5% are 2024 copies of 2025 conditions ("recaptured", hidden from the queue).
- ~16% Non-HCC, I2510 rows carry an HCC 222 vs 226 conflict, mixed initiatives and statuses.
- One evidence source per opportunity (two for conflicts), plus a batch, an admin and a coder.

Use a dedicated database so demo data stays clean, e.g.:
    docker compose exec db createdb -U mra mra_perf
    MSYS_NO_PATHCONV=1 docker compose run --rm -e DATABASE_URL=postgresql+psycopg://mra:mra@db:5432/mra_perf \
        tests sh -c 'alembic upgrade head && python scripts/generate_synthetic.py \
        --database-url "$DATABASE_URL" --opportunities 200000 --reset'
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from sqlalchemy import create_engine, text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # /app -> `import app`
from app.security import hash_password  # noqa: E402

PROVIDERS = [
    ("Dr. Garcia", "Palm Medical Group"),
    ("Dr. Thompson", "Palm Medical Group"),
    ("Dr. Nguyen", "Coastal Primary Care"),
    ("Dr. Patel", "Sunshine Health Center"),
]
PAYERS = ["Aetna", "CarePlus", "Devoted"]
PERF_ADMIN = "perf-admin@synthetic.local"
PERF_CODER = "perf-coder@synthetic.local"  # mapped to the two Palm Medical Group providers
PERF_PASSWORD = "Perf123!"

# (icd_10, description, hcc_code or None, hcc_description) - taken from the sample file.
ICD_CATALOG = [
    ("E119", "Type 2 diabetes without complications", "37", "Diabetes without Complication"),
    ("E1122", "Type 2 diabetes with chronic kidney disease", "38", "Diabetes with Chronic Complications"),
    ("E1140", "Type 2 diabetes with diabetic neuropathy", "38", "Diabetes with Chronic Complications"),
    ("I509", "Heart failure unspecified", "226", "Heart Failure"),
    ("I2510", "Atherosclerotic heart disease of native coronary artery", "222", "Ischemic Heart Disease"),
    ("I4891", "Unspecified atrial fibrillation", "238", "Atrial Fibrillation"),
    ("J449", "Chronic obstructive pulmonary disease unspecified", "280", "COPD"),
    ("N1830", "Chronic kidney disease stage 3", "329", "Chronic Kidney Disease Stage 3"),
    ("N1840", "Chronic kidney disease stage 4", "328", "Chronic Kidney Disease Stage 4"),
    ("F321", "Major depressive disorder single episode moderate", "155", "Major Depression"),
    ("F331", "Major depressive disorder recurrent moderate", "155", "Major Depression"),
    ("G309", "Alzheimers disease unspecified", "126", "Dementia with Complication"),
    ("F0390", "Unspecified dementia without behavioral disturbance", "127", "Dementia without Complication"),
    ("G20", "Parkinsons disease", "78", "Parkinson Disease"),
    ("C61", "Malignant neoplasm of prostate", "12", "Prostate Cancer"),
    ("C349", "Malignant neoplasm of unspecified part of bronchus or lung", "9", "Lung Cancer"),
    ("D649", "Anemia unspecified", "48", "Anemia"),
    ("K7460", "Unspecified cirrhosis of liver", "29", "Cirrhosis of Liver"),
    ("M8100", "Age-related osteoporosis without current pathological fracture", "170", "Osteoporosis"),
    ("G6320", "Diabetic polyneuropathy", "75", "Peripheral Neuropathy"),
    ("F1020", "Alcohol use disorder moderate", "139", "Alcohol Use Disorder"),
    ("E785", "Hyperlipidemia unspecified", None, "Non-HCC"),
    ("I10", "Essential hypertension", None, "Non-HCC"),
    ("G4700", "Insomnia disorder", None, "Non-HCC"),
    ("E876", "Hypokalemia", None, "Non-HCC"),
]

FIRST_NAMES = ["James", "Mary", "Robert", "Patricia", "John", "Jennifer", "Michael", "Linda", "David",
               "Elizabeth", "William", "Barbara", "Richard", "Susan", "Joseph", "Jessica", "Thomas",
               "Sarah", "Carlos", "Maria"]
LAST_NAMES = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez",
              "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson", "Thomas", "Taylor",
              "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson", "White", "Nguyen"]


def _reference_data(conn) -> dict:
    """Upserts providers, payers, the perf users and one upload batch; returns their ids."""
    for name, group in PROVIDERS:
        conn.execute(
            text("INSERT INTO providers (name, provider_group) VALUES (:n, :g) "
                 "ON CONFLICT ON CONSTRAINT uq_provider_group_name DO NOTHING"),
            {"n": name, "g": group},
        )
    for name in PAYERS:
        conn.execute(text("INSERT INTO payers (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"), {"n": name})
    password_hash = hash_password(PERF_PASSWORD)
    for email, role in [(PERF_ADMIN, "admin"), (PERF_CODER, "coder")]:
        conn.execute(
            text("INSERT INTO users (email, full_name, password_hash, role) VALUES (:e, :n, :h, :r) "
                 "ON CONFLICT (email) DO NOTHING"),
            {"e": email, "n": email.split("@")[0], "h": password_hash, "r": role},
        )

    provider_ids = [
        conn.scalar(text("SELECT id FROM providers WHERE name = :n AND provider_group = :g"), {"n": n, "g": g})
        for n, g in PROVIDERS
    ]
    payer_ids = [conn.scalar(text("SELECT id FROM payers WHERE name = :n"), {"n": n}) for n in PAYERS]
    admin_id = conn.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": PERF_ADMIN})
    coder_id = conn.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": PERF_CODER})
    for provider_id in provider_ids[:2]:
        conn.execute(
            text("INSERT INTO user_providers (user_id, provider_id) VALUES (:u, :p) ON CONFLICT DO NOTHING"),
            {"u": coder_id, "p": provider_id},
        )
    batch_id = conn.scalar(
        text("INSERT INTO upload_batches (filename, file_sha256, uploaded_by, status, total_rows, new_opportunities, "
             "merged_rows, duplicate_rows, rejected_rows) "
             "VALUES ('synthetic', repeat('0', 64), :u, 'completed', 0, 0, 0, 0, 0) RETURNING id"),
        {"u": admin_id},
    )
    return {"providers": provider_ids, "payers": payer_ids, "coder": coder_id, "batch": batch_id}


def _timed(conn, label: str, sql: str, params: dict) -> None:
    started = time.perf_counter()
    conn.execute(text(sql), params)
    print(f"  {label}: {time.perf_counter() - started:.1f}s", flush=True)


def generate(database_url: str, opportunities: int, reset: bool) -> None:
    engine = create_engine(database_url)
    recaptured = opportunities * 5 // 100
    per_member = opportunities - recaptured
    members = -(-per_member // 3)  # ceil: avg 3 opportunities per member

    started = time.perf_counter()
    with engine.begin() as conn:
        if reset:
            conn.execute(text(
                "TRUNCATE disposition_events, opportunity_sources, opportunities, member_coverages, members, "
                "upload_row_errors, upload_batches RESTART IDENTITY CASCADE"
            ))
        elif conn.scalar(text("SELECT count(*) FROM members WHERE member_id LIKE 'SYN%'")):
            sys.exit("Synthetic data already present; re-run with --reset to replace it.")

        ids = _reference_data(conn)
        params = {
            "members": members,
            "per_member": per_member,
            "recaptured": recaptured,
            "providers": ids["providers"],
            "payers": ids["payers"],
            "coder": ids["coder"],
            "batch": ids["batch"],
            "first": FIRST_NAMES,
            "last": LAST_NAMES,
        }

        conn.execute(text(
            "CREATE TEMP TABLE syn_icd (idx int PRIMARY KEY, icd text, icd_desc text, hcc text, hcc_desc text) "
            "ON COMMIT DROP"
        ))
        conn.execute(
            text("INSERT INTO syn_icd VALUES (:idx, :icd, :icd_desc, :hcc, :hcc_desc)"),
            [{"idx": i, "icd": c[0], "icd_desc": c[1], "hcc": c[2], "hcc_desc": c[3]}
             for i, c in enumerate(ICD_CATALOG)],
        )

        _timed(conn, "members", """
            INSERT INTO members (member_id, full_name, date_of_birth)
            SELECT 'SYN' || lpad(i::text, 7, '0'),
                   (CAST(:first AS text[]))[1 + i % 20] || ' ' || (CAST(:last AS text[]))[1 + (i / 20) % 25],
                   DATE '1930-01-01' + (abs(hashtext(i || 'dob')) % 13000)
            FROM generate_series(1, :members) AS i
        """, params)

        # Primary coverage for everyone; every 12th member also has a second payer (dual coverage).
        _timed(conn, "coverages", """
            INSERT INTO member_coverages (member_id, payer_id, policy_number)
            SELECT 'SYN' || lpad(i::text, 7, '0'), (CAST(:payers AS int[]))[1 + i % 3], 'P' || lpad(i::text, 9, '0')
            FROM generate_series(1, :members) AS i
            UNION ALL
            SELECT 'SYN' || lpad(i::text, 7, '0'), (CAST(:payers AS int[]))[1 + (i + 1) % 3], 'D' || lpad(i::text, 9, '0')
            FROM generate_series(12, :members, 12) AS i
        """, params)

        # k-th condition of member i uses ICD (i*7 + k*3) mod 25, so ICDs are distinct within a member and
        # (member, icd, year) stays unique. h_* are deterministic 0-99 "dice" per row.
        _timed(conn, "opportunities", """
            INSERT INTO opportunities (
                member_id, provider_id, payment_year, icd_10, icd_10_description, hcc_code, hcc_description,
                is_hcc, hcc_conflict, initiatives, payer_ids, last_dos, status, rollover_state,
                has_new_evidence, last_dispositioned_at, last_dispositioned_by)
            SELECT g.member_id,
                   (CAST(:providers AS int[]))[1 + (g.i + CASE WHEN g.h_prov < 10 THEN 1 ELSE 0 END) % 4],
                   CASE WHEN g.h_year < 12 THEN 2024 ELSE 2025 END,
                   c.icd, c.icd_desc, c.hcc, c.hcc_desc,
                   c.hcc IS NOT NULL,
                   c.icd = 'I2510',
                   CASE WHEN c.hcc IS NULL THEN ARRAY['Screenings']
                        WHEN g.h_init < 10 THEN ARRAY['HCC Recapture', 'Audit']
                        WHEN g.h_init < 60 THEN ARRAY['HCC Recapture']
                        WHEN g.h_init < 85 THEN ARRAY['HCC Gap']
                        ELSE ARRAY['Audit'] END,
                   ARRAY[(CAST(:payers AS int[]))[1 + g.i % 3]],
                   DATE '2024-01-01' + (g.h_dos * 6),
                   g.status,
                   CASE WHEN g.h_year < 12 THEN 'dropped' ELSE 'current' END,
                   g.status <> 'open' AND g.h_prov % 10 = 3,
                   CASE WHEN g.status <> 'open' THEN now() END,
                   CASE WHEN g.status <> 'open' THEN CAST(:coder AS int) END
            FROM (
                SELECT i, k, 'SYN' || lpad(i::text, 7, '0') AS member_id,
                       abs(hashtext(i || '-' || k || 'p')) % 100 AS h_prov,
                       abs(hashtext(i || '-' || k || 'y')) % 100 AS h_year,
                       abs(hashtext(i || '-' || k || 'i')) % 100 AS h_init,
                       abs(hashtext(i || '-' || k || 'd')) % 100 AS h_dos,
                       CASE WHEN abs(hashtext(i || '-' || k || 's')) % 100 < 62 THEN 'open'
                            WHEN abs(hashtext(i || '-' || k || 's')) % 100 < 72 THEN 'pending_chart'
                            WHEN abs(hashtext(i || '-' || k || 's')) % 100 < 77 THEN 'referred_to_provider'
                            WHEN abs(hashtext(i || '-' || k || 's')) % 100 < 90 THEN 'confirmed'
                            ELSE 'denied' END AS status
                FROM generate_series(1, :members) AS i
                CROSS JOIN LATERAL generate_series(1, 1 + (i * 37) % 5) AS k
                ORDER BY i, k
                LIMIT :per_member
            ) AS g
            JOIN syn_icd c ON c.idx = (g.i * 7 + g.k * 3) % 25
        """, params)

        # Fresh statistics so the planner sees ~200k rows, not an empty table (otherwise it picks
        # nested loops over sequential scans for the next statements and the load takes many minutes).
        conn.execute(text("ANALYZE members, member_coverages, opportunities"))

        # Prior-year copies of some current conditions: recaptured, i.e. superseded by the 2025 row.
        _timed(conn, "recaptured opportunities", """
            INSERT INTO opportunities (
                member_id, provider_id, payment_year, icd_10, icd_10_description, hcc_code, hcc_description,
                is_hcc, hcc_conflict, initiatives, payer_ids, last_dos, status, rollover_state,
                last_dispositioned_at, last_dispositioned_by)
            SELECT member_id, provider_id, 2024, icd_10, icd_10_description, hcc_code, hcc_description,
                   is_hcc, hcc_conflict, initiatives, payer_ids, last_dos - 365, 'confirmed', 'recaptured',
                   now(), CAST(:coder AS int)
            FROM opportunities
            WHERE payment_year = 2025 AND id % 7 = 0
            ORDER BY id
            LIMIT :recaptured
        """, params)

        conn.execute(text("ANALYZE opportunities"))

        # One evidence row per opportunity, plus a second row reporting HCC 226 for the I2510 conflicts.
        _timed(conn, "evidence sources", """
            INSERT INTO opportunity_sources (
                opportunity_id, batch_id, row_number, source_file, initiative, evidence, last_dos,
                payer_id, policy_number, provider_id, reported_hcc_code, reported_hcc_description, row_hash)
            SELECT o.id, :batch, row_number() OVER (ORDER BY o.id, s.n),
                   'synthetic_' || lower(p.name) || '_py' || o.payment_year || '.csv',
                   o.initiatives[1],
                   CASE WHEN s.n = 1 THEN 'MAO-004 PY' || o.payment_year || ' - last documented ' || o.last_dos
                        ELSE 'Chart audit - documented as heart failure' END,
                   o.last_dos, o.payer_ids[1], cov.policy_number, o.provider_id,
                   CASE WHEN s.n = 1 THEN o.hcc_code ELSE '226' END,
                   CASE WHEN s.n = 1 THEN o.hcc_description ELSE 'Heart Failure' END,
                   encode(sha256(convert_to('syn-' || o.id || '-' || s.n, 'UTF8')), 'hex')
            FROM opportunities o
            JOIN payers p ON p.id = o.payer_ids[1]
            JOIN member_coverages cov ON cov.member_id = o.member_id AND cov.payer_id = o.payer_ids[1]
            CROSS JOIN LATERAL generate_series(1, CASE WHEN o.hcc_conflict THEN 2 ELSE 1 END) AS s(n)
        """, params)

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("VACUUM ANALYZE"))  # fresh stats + visibility map, as on a settled production DB
        counts = {
            t: conn.scalar(text(f"SELECT count(*) FROM {t}"))
            for t in ("members", "member_coverages", "opportunities", "opportunity_sources")
        }
    print(f"Loaded in {time.perf_counter() - started:.1f}s: {counts}")
    print(f"Logins: {PERF_ADMIN} / {PERF_CODER} (password {PERF_PASSWORD})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--opportunities", type=int, default=200_000)
    parser.add_argument("--reset", action="store_true", help="truncate members/opportunities first")
    args = parser.parse_args()
    generate(args.database_url, args.opportunities, args.reset)


if __name__ == "__main__":
    main()
