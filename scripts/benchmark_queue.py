"""Benchmark the work-queue queries against a database loaded by generate_synthetic.py (NF1).

Calls the real service functions (same SQL as the API, minus HTTP/JSON overhead) and reports p50/max
latency per scenario, a full keyset walk (first vs last pages, to show depth doesn't matter), the
member drill-down, and EXPLAIN ANALYZE of the main statements.

    MSYS_NO_PATHCONV=1 docker compose run --rm tests \
        python scripts/benchmark_queue.py --database-url postgresql+psycopg://mra:mra@db:5432/mra_perf
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from collections.abc import Callable

from sqlalchemy import create_engine, distinct, func, select, text
from sqlalchemy.orm import Session, sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # /app -> `import app`
from fastapi.testclient import TestClient  # noqa: E402

from app.db import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Opportunity, Payer, Provider, User  # noqa: E402
from app.security import create_access_token  # noqa: E402
from app.schemas.queue import QueueFilters  # noqa: E402
from app.services import queue as svc  # noqa: E402

ADMIN_EMAIL = "perf-admin@synthetic.local"
CODER_EMAIL = "perf-coder@synthetic.local"


def timed(fn: Callable[[], object], repeat: int) -> list[float]:
    fn()  # warm-up: first call pays for plan caching / cold buffers
    samples = []
    for _ in range(repeat):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    return samples


def fmt(samples: list[float]) -> str:
    return f"p50 {statistics.median(samples):7.1f} ms   max {max(samples):7.1f} ms"


def exact_count_query(conditions):
    """The alternative we did NOT ship: exact COUNT(DISTINCT member_id), measured for comparison."""
    return select(func.count(distinct(Opportunity.member_id))).where(*conditions)


def explain(db: Session, stmt, title: str) -> None:
    compiled = stmt.compile(dialect=db.get_bind().dialect, compile_kwargs={"render_postcompile": True})
    plan = db.connection().exec_driver_sql(
        "EXPLAIN (ANALYZE, BUFFERS) " + str(compiled), compiled.params
    ).scalars().all()
    print(f"\n--- EXPLAIN ANALYZE: {title}")
    print("\n".join(plan))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--repeat", type=int, default=20)
    args = parser.parse_args()

    db = sessionmaker(bind=create_engine(args.database_url))()
    admin = db.scalar(select(User).where(User.email == ADMIN_EMAIL))
    coder = db.scalar(select(User).where(User.email == CODER_EMAIL))
    if admin is None or coder is None:
        sys.exit("Perf users not found: run scripts/generate_synthetic.py first.")
    patel = db.scalar(select(Provider.id).where(Provider.name == "Dr. Patel"))
    devoted = db.scalar(select(Payer.id).where(Payer.name == "Devoted"))
    near_end = db.scalar(
        select(Opportunity.member_id).order_by(Opportunity.member_id.desc()).offset(500).limit(1)
    )

    print(f"opportunities: {db.scalar(text('SELECT count(*) FROM opportunities')):,}   "
          f"members: {db.scalar(text('SELECT count(*) FROM members')):,}   "
          f"server: {db.scalar(text('SHOW server_version'))}")

    scenarios: list[tuple[str, User, QueueFilters, str | None]] = [
        ("no filters, page 1", admin, QueueFilters(), None),
        ("no filters, cursor near the end", admin, QueueFilters(), svc.encode_cursor(near_end)),
        ("provider filter", admin, QueueFilters(provider_id=patel), None),
        ("payer + initiative", admin, QueueFilters(payer_id=devoted, initiative="Audit"), None),
        ("status=all", admin, QueueFilters(status="all"), None),
        ("status=pending_chart", admin, QueueFilters(status="pending_chart"), None),
        ("drop-offs only", admin, QueueFilters(drop_off_only=True), None),
        ("search 'garcia'", admin, QueueFilters(search="garcia"), None),
        ("coder-scoped (2 providers)", coder, QueueFilters(), None),
    ]

    print(f"\n== members ({args.repeat} runs, limit 50). full = list_members() incl. member details + capped total; "
          f"page = aggregate query; capped = shipped total (cap {svc.TOTAL_MEMBERS_CAP}); exact = COUNT(DISTINCT)")
    for name, user, filters, cursor in scenarios:
        conditions = svc.queue_conditions(db, user, filters)
        after = svc.decode_cursor(cursor) if cursor else None
        full = timed(lambda: svc.list_members(db, user, filters, cursor, 50), args.repeat)
        page = timed(lambda: db.execute(svc.member_page_query(conditions, after, 50)).all(), args.repeat)
        capped = timed(lambda: db.scalar(svc.member_count_query(conditions)), args.repeat)
        exact = timed(lambda: db.scalar(exact_count_query(conditions)), args.repeat)
        total = db.scalar(exact_count_query(conditions))
        print(f"{name:32s} members {total:6,} | full {fmt(full)} | page {fmt(page)} | capped {fmt(capped)} "
              f"| exact {fmt(exact)}")

    # Walk every page with the keyset cursor: late pages must cost the same as early ones.
    conditions = svc.queue_conditions(db, admin, QueueFilters())
    per_page, after = [], None
    while True:
        started = time.perf_counter()
        rows = db.execute(svc.member_page_query(conditions, after, 50)).all()
        per_page.append((time.perf_counter() - started) * 1000)
        if len(rows) <= 50:
            break
        after = rows[49].member_id
    print(f"\n== keyset walk over all {len(per_page)} pages (limit 50, page query only)")
    print(f"first 100 pages: {fmt(per_page[:100])}")
    print(f"last 100 pages:  {fmt(per_page[-100:])}")

    busiest = db.execute(text(
        "SELECT member_id FROM opportunities GROUP BY member_id ORDER BY count(*) DESC, member_id LIMIT 1"
    )).scalar()
    detail = timed(lambda: svc.get_member_detail(db, admin, busiest), args.repeat)
    print(f"\n== member detail ({busiest}, eager-loaded): {fmt(detail)}")

    # End to end through FastAPI (auth, validation, access log write + commit, JSON), in-process.
    perf_sessions = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)

    def perf_db():
        session = perf_sessions()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = perf_db
    with TestClient(app) as client:
        for label, user, path in [
            ("GET /api/queue/members (admin, page 1)", admin, "/api/queue/members"),
            ("GET /api/queue/members (coder, page 1)", coder, "/api/queue/members"),
            ("GET /api/queue/members/{id} (admin)", admin, f"/api/queue/members/{busiest}"),
            ("GET /api/queue/filter-options (admin)", admin, "/api/queue/filter-options"),
        ]:
            headers = {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}
            samples = timed(lambda: client.get(path, headers=headers).raise_for_status(), args.repeat)
            print(f"{label:42s} {fmt(samples)}")
    app.dependency_overrides.clear()

    explain(db, svc.member_page_query(svc.queue_conditions(db, admin, QueueFilters()), None, 50),
            "members page, no filters (admin)")
    explain(db, svc.member_page_query(svc.queue_conditions(db, coder, QueueFilters()), None, 50),
            "members page, coder-scoped")
    explain(db, svc.member_page_query(
        svc.queue_conditions(db, admin, QueueFilters(payer_id=devoted, initiative="Audit")), None, 50),
        "members page, payer + initiative")
    explain(db, svc.member_count_query(svc.queue_conditions(db, coder, QueueFilters())),
            "capped total_members, coder-scoped")
    explain(db, exact_count_query(svc.queue_conditions(db, admin, QueueFilters())),
            "exact COUNT(DISTINCT), no filters (not shipped)")
    db.close()


if __name__ == "__main__":
    main()
