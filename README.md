# MRA Coding Opportunity Platform

A full-stack prototype for Medicare Advantage risk-adjustment coding. It consolidates coding
opportunities from payer files (MAO-004 recapture, HCC gaps, chart audits), routes them to clinical
coders by provider, and tracks each disposition with a full audit trail.

**Stack:** FastAPI · SQLAlchemy 2 · PostgreSQL 16 · Alembic · React 18 + TypeScript (Vite) · Docker Compose

![Coder working a member: dual coverage, HCC conflict, evidence from two payers, disposition history](docs/screenshots/member-detail-audit-trail.png)

---

## 1. How to run

**Prerequisite:** Docker Desktop (or Docker Engine + Compose v2). Nothing else; Python and Node run inside containers.

```bash
git clone https://github.com/samysingh983/mra-coding-platform.git
cd mra-coding-platform
docker compose up --build
```

Open **http://localhost:8080**. The first build takes a few minutes; later starts take seconds.
On start the backend applies database migrations and seeds demo users (idempotent).

| Account | Password | Role | Sees |
|---|---|---|---|
| `admin@mra.local` | `Admin123!` | Admin | everything (read-only on dispositions); uploads, users, access log |
| `coder.palm@mra.local` | `Coder123!` | Coder | Dr. Garcia, Dr. Thompson (Palm Medical Group) |
| `coder.south@mra.local` | `Coder123!` | Coder | Dr. Patel (Sunshine), Dr. Nguyen (Coastal) |

Demo credentials are for local use only.

### 5-minute demo script
1. Sign in as **admin** → **Uploads** → upload `sample_data/sample_mra_data.csv`.
   Result: 128 rows → 116 opportunities (12 merged), 0 rejected, warnings for 2 HCC conflicts and 6 drop-offs.
   Upload it again: 128 duplicates, nothing created, "already uploaded" warning.
2. Sign in as **coder.south** → Work Queue shows 19 members (coder.palm sees the other 13).
   Open **MEM015 George Clark**: one person, two policy numbers (Aetna + CarePlus), I2510 flagged *HCC 222 vs 226*.
3. Select an opportunity, press **1** (Confirmed), type a justification, **Ctrl+Enter**. The panel jumps to the next open item;
   the history timeline shows *Open → Confirmed*, who and when.
4. Tick **Drop-offs only**: the 6 conditions documented in PY2024 but missing from PY2025.
5. As **admin**: **Users & Access** to remap a coder's providers (takes effect on their next request);
   **Access Log** shows every PHI view and change.

### Other commands

| What | Command |
|---|---|
| Stop | `docker compose down` |
| Reset all data (fresh DB) | `docker compose down -v` |
| Run the test suite (real Postgres) | `docker compose run --rm tests` |
| One test file | `docker compose run --rm tests pytest tests/test_queue.py -q` |
| API docs (Swagger) | http://localhost:8080/api/docs |
| `make` shortcuts (macOS/Linux) | `make run`, `make test`, `make reset` |

> **Behind a corporate TLS-inspecting proxy** (Zscaler etc.) where `pip`/`npm` fail with
> `CERTIFICATE_VERIFY_FAILED` during the build: put your root CA as a `.crt` file in [`certs/`](certs/README.md).
> On a normal network, do nothing.

**Load test at 200k rows** (separate `mra_perf` database; the demo DB is untouched). Results are in [docs/performance.md](docs/performance.md):
```bash
docker compose up -d db
docker compose exec db createdb -U mra mra_perf
docker compose run --rm -e DATABASE_URL=postgresql+psycopg://mra:mra@db:5432/mra_perf tests \
  sh -c 'alembic upgrade head && python scripts/generate_synthetic.py --database-url "$DATABASE_URL" --opportunities 200000 --reset'
docker compose run --rm tests python scripts/benchmark_queue.py --database-url postgresql+psycopg://mra:mra@db:5432/mra_perf
```
(On Windows Git Bash, prefix `docker compose run` commands with `MSYS_NO_PATHCONV=1`.)

---

## 2. What is built (requirement → where)

| Req | What it does | Code |
|---|---|---|
| **C1 Ingestion** | CSV upload (admin), header validation (whole file rejected if a column is missing), row-level validation with reasons (good rows still load), exact-duplicate detection (`row_hash`), re-upload detection (`file_sha256`), identity resolution, multi-source merge, HCC conflict + drop-off flags, upload history with who/when/counts/warnings/rejected rows | `services/ingestion.py`, `services/rollover.py`, `routers/uploads.py`, `features/uploads/` |
| **C2 Work queue** | Member-centric list with open counts; filters: provider, payer, initiative, status, payment year, search, drop-offs, conflicts, include Non-HCC; **keyset pagination**; split-pane drill-down with ICD-10, HCC, evidence per source, initiative, status; filters live in the URL | `services/queue.py`, `routers/queue.py`, `features/queue/` |
| **C3 Disposition** | Confirmed / Denied / Pending Chart / Referred to Provider + required justification note; who/when captured; full history per opportunity; optimistic locking (two coders can't overwrite each other) | `services/dispositions.py`, `features/dispositions/` |
| **C4 Auth & roles** | Email/password login (bcrypt + JWT), Admin vs Coder, admin UI for users, roles, activation and coder↔provider mapping; **provider scoping enforced in SQL** on every PHI query | `deps.py`, `routers/auth.py`, `services/users.py`, `features/admin/` |
| **NF1 Performance** | Keyset pagination + indexes; measured at 200k opportunities: page 2–4 ms in SQL, ~25 ms end-to-end, same speed on the last page as the first | [docs/performance.md](docs/performance.md) |
| **NF2 Audit trail** | Append-only `disposition_events` (previous → new, note, user, timestamp) written in the same transaction as the status change | `models.py`, `services/dispositions.py` |
| **NF3 Security / HIPAA** | PHI access log (views, changes, uploads, logins, admin actions) with UI; what the prototype does vs what production needs | [docs/security.md](docs/security.md) |

### Product decisions (for a coder working 8 hours a day)
- **One screen:** member list on the left, member's opportunities, evidence and disposition panel on the right. No page loads between items.
- **Keyboard first:** `j`/`k` move between opportunities, `1`–`4` pick a status, `Ctrl+Enter` saves and **auto-advances** to the next open item, `n` goes to the next member, `/` focuses search.
- **Note starters** per status ("Documented in DOS __ progress note; MEAT criteria met: …") cut typing while keeping a specific justification mandatory.
- **Clear status:** badges for *Dropped*, *HCC 222 vs 226*, *New evidence*, *Dual coverage*, prior-year/recaptured items greyed.
- **"Open work"** = Open + Pending Chart + Referred (still unresolved); Confirmed and Denied are closed.

---

## 3. Architecture decisions and tradeoffs

Diagrams: [docs/architecture.md](docs/architecture.md) · Data model and ERD: [docs/data-model.md](docs/data-model.md)

```
React SPA ──HTTP──► nginx :8080 ──/api──► FastAPI (routers → services → SQLAlchemy) ──► PostgreSQL
```

| Decision | Why | Tradeoff accepted |
|---|---|---|
| **FastAPI + SQLAlchemy 2** | Typed request/response models, automatic OpenAPI docs, explicit SQL control for the queue queries | No batteries-included admin like Django; I built the admin screens the requirements actually need |
| **PostgreSQL, not SQLite** | GIN-indexed arrays, `ON CONFLICT`, `FILTER` aggregates, advisory locks, realistic plans for the 200k test. Tests run on Postgres too, so they test real behaviour | Needs Docker; still one command |
| **Opportunity = member + ICD-10 + payment year**, each CSV row kept as an evidence source | The coder works a *condition* once, seeing every file that mentions it; nothing from the source files is lost (lineage to batch and row) | Merging needs care (conflicts, attribution); handled explicitly and flagged rather than silently resolved |
| **Year rollover as a recomputed state** (`current / recaptured / dropped`) | Drop-offs are the revenue risk the business cares about, so they're surfaced as work, not just reported | Recomputed set-based after each upload (one UPDATE); fine at this scale, would become incremental per member at 10M+ |
| **Keyset pagination**, not OFFSET | Constant cost at any page depth (measured flat from page 1 to page 1,126) | No "jump to page 57"; total shows "1,000+" beyond 1,000 members instead of an exact, expensive count |
| **Denormalised `initiatives` / `payer_ids` arrays** on opportunities | Filters use GIN indexes on the same table as the pagination, no join per row | Ingestion (the only writer) must keep them in sync |
| **Optimistic locking** with a compare-and-set UPDATE | Two coders on one item: the second gets a clear 409 with the latest state instead of a silent overwrite | Coder occasionally has to re-submit |
| **Provider scope in SQL** (`provider_scope_filter`) + 404 for out-of-scope | Access control can't be bypassed by calling the API directly; 404 doesn't reveal that a member exists | Every new PHI query must remember to use it (it's the single helper in `deps.py`) |
| **Synchronous ingestion** in the request | Simple, transactional (all-or-nothing per file), fast for files this size | A 200k-row file would block a request; production would use a background job (see below) |
| **JWT in sessionStorage** | Simple, no CSRF handling needed for the prototype | XSS-readable; production would use httpOnly secure cookies or short-lived tokens with refresh |
| **Monolith with layered modules** (routers → services → models) | One deployable, clear seams per requirement; each module could become a service later | — |

### What I chose not to build
- **Submission to CMS** (the step after Confirmed): out of scope; the status model and audit trail are ready for a "Submitted" state.
- **Bulk dispositions, assignment of individual members to coders, SLAs/due dates:** useful, but provider-level routing meets the requirement.
- **Async ingestion and a file-format registry per payer:** the CSV format is fixed in the brief.
- **SSO/MFA, password reset by email:** explicitly out of scope; listed under production changes.
- **Frontend unit tests:** the backend tests cover the business rules; the UI was verified end-to-end with a headless browser walkthrough.

---

## 4. What I would change for production

**Scale**
- Ingestion as a background job (queue + worker, e.g. SQS/Celery), streaming the file, `COPY` into a staging table and set-based merge; progress shown in upload history.
- Partition `opportunities` / `opportunity_sources` by payment year; incremental rollover per affected member.
- Per-member open counts maintained in a summary table if 10M+ rows make the grouped query too slow; read replica for the queue.
- `pg_trgm` index for name search; cache filter options.

**Security / HIPAA** (details in [docs/security.md](docs/security.md))
- TLS everywhere (load balancer and database connections); encryption at rest with KMS-managed keys (e.g. RDS + encrypted backups).
- Only BAA-covered services (AWS/GCP/Azure under a signed BAA); no PHI in application logs or error trackers.
- SSO (SAML/OIDC) + MFA, httpOnly cookies, session timeout, rate limiting and lockout on login.
- Access log shipped to append-only (WORM) storage with 6-year retention; alerting on unusual access.
- Secrets in a secrets manager; least-privilege DB roles; dependency and container scanning in CI.

**Observability and operations**
- Structured JSON logs with request IDs, metrics (latency per endpoint, ingestion throughput), tracing (OpenTelemetry), uptime alerts.
- Separate slim production image (no test dependencies), migrations as a deploy step, blue/green deploys, backups with tested restore.

---

## 5. Testing philosophy

36 backend tests in [`tests/`](tests/), run against a real PostgreSQL database (fresh tables per test). They test **business
rules through the API**, not implementation details. Each test's docstring states the rule it protects. Examples:

- The sample file loads to the exact expected numbers (32 members, 34 coverages, 116 opportunities, 2 conflicts, 6 drop-offs, 8 recaptures).
- Re-uploading is idempotent; missing columns reject the file; bad rows are rejected with reasons while good rows load.
- Walking every page returns every member exactly once, in order.
- A coder can't see another provider's member, even by URL (404), and can't call admin endpoints (403).
- A disposition records the previous value, user and time; a stale save gets 409 and writes nothing.
- Deactivating a user invalidates their existing token immediately.

CI (GitHub Actions) runs the test suite and the frontend type-check/build on every push.

---

## 6. AI tool usage

I used **Claude Code** (Anthropic, Claude Opus 5.5) throughout, as a pair programmer that I directed and reviewed:

- **Requirements → plan:** I had it map every line of the brief (C1–C4, NF1–3, constraints, grading) to a plan, and I made
  the product decisions (who uploads, admin read-only, what counts as "open", how drop-offs and new evidence behave), each traced back to the brief.
- **Foundation first:** the data model, auth/scoping core, shared types and test fixtures were written and committed before
  any feature, so the parallel work had a fixed contract.
- **Parallel agents:** four sub-agents built C1–C4 at the same time, each owning separate files, its own test database
  and a written brief (shared rules + API contract + expected numbers for the sample file).
- **Validation, not trust:** full test suite on Postgres, an end-to-end API script (upload → scoping → disposition → 409 → audit),
  a headless-browser walkthrough of every screen as each role, a 200k-row benchmark, and a manual review of the core services.
  Integration issues found this way were fixed (e.g. clearing cached PHI on logout, real client IPs in the access log).

<!-- TODO(Sumeet): add anything you did yourself, e.g. which parts you rewrote, what you questioned or rejected. -->

---

## 7. Time allocation

<!-- TODO(Sumeet): replace with your real numbers before submitting. -->

| Activity | Time |
|---|---|
| Reading the brief, domain research (MA risk adjustment, HCC, MAO-004) | TODO |
| Data analysis of the sample file and data model design | TODO |
| Foundation: Docker, auth, schema, CI | TODO |
| C1–C4 implementation and integration | TODO |
| Testing, performance benchmarking, UI walkthrough | TODO |
| Documentation (README, architecture, data model, security) | TODO |
| Demo preparation | TODO |

---

## Repository layout

```
backend/            FastAPI app (routers, services, schemas, models), Alembic migrations, Dockerfile
frontend/           React + TypeScript SPA, nginx config, Dockerfile
tests/              pytest suite (real Postgres)
sample_data/        sample_mra_data.csv
scripts/            synthetic data generator (200k) and queue benchmark
docs/               architecture, data model (ERD), performance, security, screenshots
db/init/            creates the test database on first start
certs/              optional corporate CA certificates (git-ignored)
docker-compose.yml  db + backend + frontend (+ tests profile)
```
