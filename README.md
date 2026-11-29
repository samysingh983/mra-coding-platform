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
| **Synchronous ingestion** in the request | Simple, transactional (all-or-nothing per file), fast for files this size | A 200k-row file would block a request; production would use a background job with COPY into a staging table |
| **JWT in sessionStorage** | Simple, no CSRF handling needed for the prototype | XSS-readable; production would use httpOnly secure cookies or short-lived tokens with refresh |
| **Monolith with layered modules** (routers → services → models) | One deployable, clear seams per requirement; each module could become a service later | — |

### What I chose not to build
- **Submission to CMS** (the step after Confirmed): out of scope; the status model and audit trail are ready for a "Submitted" state.
- **Bulk dispositions, assignment of individual members to coders, SLAs/due dates:** useful, but provider-level routing meets the requirement.
- **Async ingestion and a file-format registry per payer:** the CSV format is fixed in the brief.
- **SSO/MFA, password reset by email:** explicitly out of scope for the prototype; see `docs/security.md`.
- **Frontend unit tests:** the backend tests cover the business rules; the UI was verified end-to-end with a headless browser walkthrough.

---

## 4. Testing philosophy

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

## 5. AI tool usage

I used **Claude Code** as my main coding tool, and it helped me write the code. My part was making the
setup file structure,Build Bussiness logic, decisions, keeping the work inside the brief, and checking what came out.

**What I decided and directed**
- The setup: local-only Docker Compose, PostgreSQL rather than SQLite (I wanted the 200k-row test to behave like production),
  and FastAPI + React with purpose-built admin screens instead of a generic Django admin.
- The open questions in the brief, each settled from the brief itself: only admins upload (a CSV holds every provider's
  patients, which coders aren't allowed to see), admins don't set dispositions, Pending Chart and Referred still count as
  open work, drop-offs appear in the queue as work, and new evidence never changes a status on its own (NF2 says every
  change needs a user).
- The build order: shared data model, auth and provider scoping first, then C1–C4 built in parallel against that fixed base.
- Architecture and data-flow diagrams before reviewing the code, so I understood the design before walking through it.
- Running the app locally, reviewing it in the browser, and asking for changes where something was off (e.g. branding).

**How the output was checked**
- 36 backend tests on real Postgres. One loads the sample file and asserts exact numbers: 32 members, 34 policy numbers,
  116 opportunities, 2 HCC conflicts, 6 drop-offs.
- An end-to-end run against the live app: upload, per-coder scoping, disposition, a forced 409 conflict, history, access log.
- A headless browser pass over every screen as admin and as both coders, and a 200k-row queue benchmark.
- These checks caught real bugs, which were fixed: cached patient data surviving logout, the access log recording nginx's
  IP instead of the user's, and upload warnings not being saved to history.

---

## 6. Time allocation

| Day | Focus |
|---|---|
| **Day 1** | Read the brief and the sample data; chose stack, database and hosting; settled the open product questions from the brief; data model and foundation (Docker, auth, provider scoping, CI); C1–C4 built in parallel; integration and the full automated test run |
| **Day 2** | Reviewed the app in the browser as each role; end-to-end and fresh-clone checks; branding; trimmed the README |
| **Day 3** | Code review: read every model, service and router, and the tests, until I could explain each one without notes |
| **Day 4** | Manual edge-case testing: my own bad CSVs (missing columns, bad dates, duplicate policies), two-browser conflict, remapping and deactivating coders |
| **Day 5** | Ran the 200k-row benchmark myself and checked the numbers in `docs/performance.md`; final README and docs pass |
| **Day 6** | Demo rehearsal and code walkthrough practice; last fresh-clone check; pushed to GitHub and added the reviewer |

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
