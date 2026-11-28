# Data model

The model is designed around the mess in real payer files: one person under several policy numbers,
the same condition reported by several files, payers disagreeing on HCC mappings, and conditions
moving (or not) from one payment year to the next.

## ERD

```mermaid
erDiagram
    users ||--o{ user_providers : "assigned"
    providers ||--o{ user_providers : "worked by"
    members ||--o{ member_coverages : "has"
    payers ||--o{ member_coverages : "issues policy"
    members ||--o{ opportunities : "has"
    providers ||--o{ opportunities : "attributed to"
    opportunities ||--o{ opportunity_sources : "evidence"
    upload_batches ||--o{ opportunity_sources : "loaded"
    upload_batches ||--o{ upload_row_errors : "rejected rows"
    users ||--o{ upload_batches : "uploaded by"
    opportunities ||--o{ disposition_events : "audit trail"
    users ||--o{ disposition_events : "set by"
    users ||--o{ access_log : "did"

    members {
        string member_id PK "canonical identity"
        string full_name
        date date_of_birth
        text identity_warning "set if a later file disagrees"
    }
    member_coverages {
        int id PK
        string member_id FK
        int payer_id FK
        string policy_number "UNIQUE (payer_id, policy_number)"
    }
    opportunities {
        bigint id PK
        string member_id FK
        int payment_year "UNIQUE (member_id, icd_10, payment_year)"
        string icd_10
        string hcc_code "NULL = Non-HCC"
        bool hcc_conflict
        text_array initiatives "denormalised, GIN"
        int_array payer_ids "denormalised, GIN"
        string status "current disposition"
        int version "optimistic lock"
        string rollover_state "current | recaptured | dropped"
        bool has_new_evidence
    }
    opportunity_sources {
        bigint id PK
        bigint opportunity_id FK
        int batch_id FK
        string initiative
        text evidence
        date last_dos
        string policy_number
        string reported_hcc_code
        string row_hash "UNIQUE: exact-duplicate guard"
    }
    disposition_events {
        bigint id PK
        bigint opportunity_id FK
        string previous_status
        string new_status
        text note
        int user_id FK
        timestamptz created_at
    }
    upload_batches {
        int id PK
        string filename
        string file_sha256
        int uploaded_by FK
        string status
        int new_opportunities
        int merged_rows
        int duplicate_rows
        int rejected_rows
    }
```

(`users`, `providers`, `user_providers`, `payers`, `upload_row_errors` and `access_log` are simple and
omitted from the attribute lists. See `backend/app/models.py`.)

## How each problem in the data is handled

| Problem | Example in sample | Model answer |
|---|---|---|
| **Identity resolution** | MEM015: CarePlus `CP861206611` + Aetna `W628146752` | `members.member_id` is the identity; policy numbers are rows in `member_coverages`. A policy number already linked to a *different* member_id is rejected, not merged. Name/DOB disagreements set `identity_warning` rather than overwriting. |
| **Multi-source duplicates** | MEM001 E119 in the MAO-004 file *and* the gap file | One `opportunity` per (member, ICD-10, payment year). Each CSV row becomes an `opportunity_source`, so the coder sees all evidence in one place and works it once. |
| **Exact duplicate rows / re-uploads** | Same file uploaded twice | `row_hash` (sha256 of the normalised row) is unique, so re-uploads are idempotent and counted as duplicates. `file_sha256` lets the UI warn "already uploaded on …". |
| **Conflicting HCC mappings** | I2510 → HCC 222 (most payers) vs 226 | Every source keeps its `reported_hcc_code`; the opportunity is flagged `hcc_conflict` and the UI shows both codes for the coder to resolve. |
| **Year rollover** | MEM002 I509 documented PY2024, absent in PY2025 | `payment_year` is part of the key. `rollover_state` is recomputed after each load: `current` (latest year), `recaptured` (prior year, also present later, hidden from the queue), `dropped` (prior year, missing later, surfaced as revenue at risk). |
| **Non-HCC rows** | E785 hyperlipidemia | Stored with `is_hcc = false`, excluded from queue counts by default, available via a filter. |
| **Disposition audit** | | `opportunities.status` is the current value only; every change appends a `disposition_events` row (previous, new, note, user, time). Events are never updated or deleted. `version` gives optimistic locking so two coders can't silently overwrite each other. |
| **Provider scoping** | Coder sees only Dr. Garcia and Dr. Thompson | `user_providers` mapping; every PHI query applies `provider_scope_filter` on `opportunities.provider_id`. Out-of-scope reads return 404 so existence isn't leaked. |
| **Lineage** | "Which file said this?" | `opportunity_sources.batch_id` and `source_file` point back to the upload and the original row. Rejected rows are kept in `upload_row_errors` with the raw row. |

## Why denormalise `initiatives` and `payer_ids` onto opportunities?
Queue filters ("Audit", "Aetna") would otherwise need an `EXISTS` join to `opportunity_sources` for
every opportunity in the scan. Keeping small arrays on the opportunity (maintained at ingestion, the
only writer) lets Postgres answer those filters from GIN indexes on the same table that drives the
keyset pagination. The sources table stays the source of truth.
