from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


# plan_cache_mode=force_custom_plan: psycopg auto-prepares statements after 5 executions, after which
# Postgres may switch to a generic plan. Queue queries vary a lot in selectivity by filter value, and a
# generic plan measured 10x slower for payer+initiative filters at 200k rows (see docs/performance.md).
engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    future=True,
    connect_args={"options": "-c plan_cache_mode=force_custom_plan"},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
