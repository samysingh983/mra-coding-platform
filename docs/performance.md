# Work-queue performance (NF1)

Goal: work-queue pages load quickly for typical filter combinations, and pagination does not degrade
at production scale (200k+ opportunity rows).

## Approach

### One aggregate statement per page
`GET /api/queue/members` is a single SQL statement over `opportunities`
(`backend/app/services/queue.py::member_page_query`):

```sql
SELECT member_id,
       count(*) FILTER (WHERE status IN ('open','pending_chart','referred_to_provider')) AS open_count,
       count(*)                                  AS total_count,
       bool_or(rollover_state = 'dropped')       AS has_drop_off,
       bool_or(hcc_conflict)                     AS has_conflict,
       bool_or(has_new_evidence)                 AS has_new_evidence,
       array_agg(DISTINCT provider_id)           AS provider_ids
FROM opportunities
WHERE <provider scope> AND rollover_state <> 'recaptured' AND <filters>
  AND member_id > :cursor              -- keyset; omitted on page 1
GROUP BY member_id
ORDER BY member_id
LIMIT :limit + 1                       -- the extra row tells us whether a next page exists
```

Filters are opportunity-level (a member appears if at least one of their opportunities matches), and
the per-member counts only count matching opportunities. Member names/DOBs, payer names and provider
names are then fetched for the 50 members on the page only (three small `IN (...)` queries), never joined
into the aggregate.

### Keyset (seek) pagination, not OFFSET
`OFFSET 50000` makes Postgres produce and throw away 50,000 groups before returning 50, so page N costs
O(N). With a keyset, page N starts with `member_id > :last_seen` and reads only what it returns, so every
page costs the same. Because results are `ORDER BY member_id` and `ix_opp_member` is ordered by
`member_id`, Postgres walks the index and **stops after 51 groups** (see the plans below). The cursor is
the last member_id, base64-encoded so clients treat it as opaque (we can change the key later).

Trade-off: no "jump to page 37". For a coder working a queue top-down that's not a real need; the UI keeps
a stack of cursors for *Previous*. Keyset is also stable under concurrent changes: a member disappearing
from the list (no open work left after a disposition) does not shift later pages.

### `total_members`: capped count (the decision)
The page itself costs ~2–4 ms, but an exact `COUNT(DISTINCT member_id)` must visit every matching row:
60–200 ms here, growing linearly with the table — it was 10–50× the cost of the page. Options considered:

| Option | Cost | Downside |
|---|---|---|
| Exact count on every request | 60–200 ms at 200k, linear | dominates response time; recomputed on every *Next* |
| Exact count only on page 1 / separate cached endpoint | same cost, paid less often | still slow on every filter change |
| Planner estimate (`EXPLAIN` rows) | ~0 ms | can be off by 2–10× with GROUP BY + several filters; misleading |
| Materialised per-member counts | ~0 ms | needs maintenance on every upload/disposition; overkill at 200k |
| **Count up to a cap (1,000), show "1,000+"** | 2–10 ms, bounded | above 1,000 the number is not exact |

**Chosen: capped count.** `member_count_query` runs the same `GROUP BY member_id ORDER BY member_id`
shape with `LIMIT 1001` inside `count(*)`, so it uses the same early-stopping index scan. The API returns
`total_members` (exact up to 1,000) and `total_is_capped`; the UI shows "1,000+ members". A coder needs to
know "a lot" vs "12 left", not 56,292 vs 56,291 — exact totals belong in reporting.

### Indexes used
All already defined in `models.py` / migration `0001`; no new migration was needed.

- `ix_opp_member (member_id)` — drives every page and the capped count: ordered scan + early stop.
  Scope and filters are applied as index-scan filters; with typical selectivity (≥ ~5% of rows
  match) Postgres only reads a few hundred rows per page.
- `ix_opp_payer_ids_gin`, `ix_opp_initiatives_gin` — `@>` containment for payer/initiative filters; the
  planner uses them (bitmap scan + sort) when a filter is very selective.
- `ix_opp_provider_member (provider_id, member_id)`, `ix_opp_status_member (status, member_id)` — ordered
  access for a single provider / single status when those are selective.
- Member drill-down: `uq_opportunity_member_icd_year` (leading `member_id`) for the opportunities,
  `ix_opportunity_sources_opportunity_id` for the `selectinload` of evidence; member coverages by
  `ix_member_coverages_member_id`. A fixed 9 queries (measured) however many opportunities the member has (no N+1).

## Measurements

Environment (be honest): developer laptop, Windows 11 + Docker Desktop (WSL2), 8 vCPU / 8 GB to Docker,
`postgres:16-alpine` with **default settings** (shared_buffers 128 MB), data fully cached after warm-up.
Python client in a second container on the same host. Timings are wall-clock from the client, including
the network hop and result decoding; each scenario 20 runs after 1 warm-up.

Data: `scripts/generate_synthetic.py --opportunities 200000` → 200,000 opportunities, 63,334 members,
68,611 coverages (≈8% dual-covered), 207,999 evidence rows, 4 providers, 3 payers; 56,292 members have open
HCC work (1,126 pages of 50). Load time ≈ 100 s on this machine (the inserts are set-based; most of
the time is index/foreign-key maintenance on Docker Desktop's disk).

### Members list (service call, limit 50)

`full` = `list_members()` as the endpoint runs it (page + member details + capped total);
`page` = the aggregate statement; `capped` = shipped total; `exact` = COUNT(DISTINCT), not shipped.

| Scenario | matching members | full p50 / max | page p50 | capped count p50 | exact count p50 |
|---|---:|---:|---:|---:|---:|
| no filters, page 1 | 56,292 | 10.6 / 13.5 ms | 1.9 ms | 2.9 ms | 174.7 ms |
| no filters, cursor near the end | 56,292 | 13.5 / 17.1 ms | 3.1 ms | 3.6 ms | 197.6 ms |
| provider filter | 16,348 | 28.1 / 41.0 ms | 3.3 ms | 9.0 ms | 65.2 ms |
| payer + initiative | 8,344 | 72.9 / 92.1 ms | 39.3 ms* | 37.7 ms* | 32.1 ms |
| status = all | 60,800 | 9.7 / 11.8 ms | 1.9 ms | 2.1 ms | 62.7 ms |
| status = pending_chart | 14,338 | 14.6 / 16.8 ms | 2.2 ms | 5.9 ms | 24.8 ms |
| drop-offs only | 13,147 | 14.5 / 17.4 ms | 2.4 ms | 6.7 ms | 42.1 ms |
| search "garcia" (name ILIKE) | 2,252 | 47.5 / 76.2 ms | 5.4 ms | 32.4 ms | 122.7 ms |
| coder-scoped (2 of 4 providers) | 30,597 | 19.6 / 33.6 ms | 3.7 ms | 4.2 ms | 103.8 ms |

**Pagination depth does not matter:** walking all 1,126 pages with the cursor, the first 100 pages took
p50 2.7 ms (max 5.5) and the last 100 pages p50 2.2 ms (max 3.5).

**Member drill-down** (member with the most opportunities, all relationships eager-loaded):
p50 12.5 ms, max 17.4 ms.

**End to end through FastAPI** (TestClient in-process: JWT auth, validation, access-log insert + commit,
JSON serialisation):

| Request | p50 | max |
|---|---:|---:|
| `GET /api/queue/members` (admin, page 1) | 24.9 ms | 27.8 ms |
| `GET /api/queue/members` (coder, page 1) | 25.5 ms | 33.9 ms |
| `GET /api/queue/members/{id}` | 28.4 ms | 43.6 ms |
| `GET /api/queue/filter-options` | 124.1 ms | 197.7 ms |

`filter-options` scans the opportunities in scope for distinct initiatives / payment years; it is fetched
once and cached by the UI for 5 minutes, so it is not on the hot path.

\* **Generic-plan finding.** psycopg 3 server-side-prepares a statement after it has run 5 times; after a
few more executions Postgres may switch to a *generic* plan that ignores the actual parameter values. For
the array-containment filters (payer + initiative) the generic plan (bitmap scan + full sort) is ~15×
slower than the custom one (index scan + early stop): measured 3–4 ms per page before the switch and
44–49 ms after; with prepared statements disabled it stayed at 3–4 ms for all 15 runs. The EXPLAIN
below (custom plan) shows 1.3 ms. Recommended fix (shared `app/db.py`, not changed by this work stream):
`create_engine(..., connect_args={"options": "-c plan_cache_mode=force_custom_plan"})` — queue query
plans depend heavily on filter selectivity, and planning costs ~0.2 ms.

### EXPLAIN ANALYZE (custom plans)

Members page, no filters (admin) — index scan stops after 51 groups (239 rows read):
```
Limit  (actual time=0.124..0.316 rows=51)
  ->  GroupAggregate  Group Key: member_id
        ->  Incremental Sort  Sort Key: member_id, provider_id  Presorted Key: member_id
              ->  Index Scan using ix_opp_member on opportunities  (actual rows=134)
                    Filter: (is_hcc IS TRUE) AND (rollover_state <> 'recaptured') AND (status = ANY ('{open,pending_chart,referred_to_provider}'))
                    Rows Removed by Filter: 105
Execution Time: 0.375 ms
```

Members page, coder-scoped (`provider_id = ANY ('{9,10}')`): same plan, 347 rows read, 0.389 ms.
Members page, payer + initiative (`payer_ids @> '{9}' AND initiatives @> '{Audit}'`): same plan, 2,186 rows
read, 1.294 ms.

Capped `total_members`, coder-scoped — stops after 1,001 groups:
```
Aggregate  (actual time=3.772..3.774 rows=1)
  ->  Limit  (rows=1001)
        ->  Group  Group Key: member_id
              ->  Index Scan using ix_opp_member on opportunities  (actual rows=2014)
                    Rows Removed by Filter: 4950
Execution Time: 3.856 ms
```

Exact `COUNT(DISTINCT member_id)`, no filters (not shipped) — must read all 200k rows:
```
Aggregate  (actual time=88.406..88.408 rows=1)
  ->  Index Scan using ix_opp_member on opportunities  (actual rows=122917)
        Rows Removed by Filter: 77083
Execution Time: 88.506 ms
```

## Reproduce

```bash
docker compose up -d db
docker compose exec db createdb -U mra mra_perf
MSYS_NO_PATHCONV=1 docker compose run --rm -e DATABASE_URL=postgresql+psycopg://mra:mra@db:5432/mra_perf \
  tests sh -c 'alembic upgrade head && python scripts/generate_synthetic.py --database-url "$DATABASE_URL" --opportunities 200000 --reset'
MSYS_NO_PATHCONV=1 docker compose run --rm tests \
  python scripts/benchmark_queue.py --database-url postgresql+psycopg://mra:mra@db:5432/mra_perf
```
(`MSYS_NO_PATHCONV=1` is only needed in Git Bash on Windows.) Synthetic logins:
`perf-admin@synthetic.local` / `perf-coder@synthetic.local`, password `Perf123!`.

## Known weak spots at this scale
- **Very selective filters** (a rare combination matching < ~1% of rows) can't stop early on
  `ix_opp_member`; the planner switches to bitmap/GIN scans + a sort of the matches. That is still fast
  because the match set is small, but it is the plan to watch.
- **Name search** is `ILIKE '%term%'` on `members.full_name` — a sequential scan of members (≈30 ms at 63k).
  Next step: a `pg_trgm` GIN index on `members.full_name` (requires the `pg_trgm` extension).

## What we'd do at 10M rows
1. **Per-member summary table** (`member_queue_summary`: member_id, provider_id, payer, year, open_count,
   flags), maintained by the ingestion and disposition transactions (or a trigger). The list then reads
   one narrow row per member/provider instead of aggregating opportunities; exact totals become cheap.
2. **Partition `opportunities` by `payment_year`** (list partitioning). The queue mostly works the
   current year; prior years become small, mostly-cold partitions, and archiving a year is a detach.
3. **Covering / partial indexes for the default view**, e.g.
   `CREATE INDEX ... ON opportunities (member_id) INCLUDE (status, provider_id, hcc_conflict, has_new_evidence) WHERE is_hcc AND rollover_state <> 'recaptured'`
   so the default page is an index-only scan.
4. **`plan_cache_mode=force_custom_plan`** for the API's connections (see the finding above).
5. **Read replica** for queue reads (writes are dispositions and uploads only); access-log writes stay on
   the primary.
6. Tune Postgres beyond the defaults (`shared_buffers`, `work_mem`, `effective_cache_size`), and add
   `pg_stat_statements` + a latency SLO alert on the queue endpoints.
