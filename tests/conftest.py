"""Shared pytest fixtures.

Tests run against a real PostgreSQL database (TEST_DATABASE_URL, default `mra_test`), not SQLite,
because the app relies on Postgres features (ARRAY/GIN, ON CONFLICT, keyset pagination behaviour).
The database is created if missing, schema is rebuilt once per session, and every test starts
from empty tables.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db import Base, get_db
from app.main import app
from app.models import (
    Member,
    MemberCoverage,
    Opportunity,
    OpportunitySource,
    Payer,
    Provider,
    Role,
    UploadBatch,
    User,
    UserProvider,
)
from app.security import create_access_token, hash_password

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", get_settings().test_database_url)


def _ensure_database(url: str) -> None:
    u = make_url(url)
    admin_engine = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": u.database})
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{u.database}"'))
    admin_engine.dispose()


@pytest.fixture(scope="session")
def engine():
    _ensure_database(TEST_DATABASE_URL)
    eng = create_engine(TEST_DATABASE_URL, future=True)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine) -> Iterator[Session]:
    tables = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(engine, db) -> Iterator[TestClient]:
    """API client whose requests use the test database (fresh session per request, like prod)."""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        s = factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Factories: build data directly, so each work stream can test without the others' code.
# ---------------------------------------------------------------------------
class Factory:
    def __init__(self, db: Session):
        self.db = db
        self._row = 0

    def provider(self, name: str = "Dr. Garcia", group: str = "Palm Medical Group") -> Provider:
        p = self.db.query(Provider).filter_by(name=name, provider_group=group).one_or_none()
        if p is None:
            p = Provider(name=name, provider_group=group)
            self.db.add(p)
            self.db.commit()
        return p

    def payer(self, name: str = "Aetna") -> Payer:
        p = self.db.query(Payer).filter_by(name=name).one_or_none()
        if p is None:
            p = Payer(name=name)
            self.db.add(p)
            self.db.commit()
        return p

    def user(
        self,
        role: Role = Role.CODER,
        email: str | None = None,
        providers: list[Provider] | None = None,
        password: str = "Passw0rd!",
        active: bool = True,
    ) -> User:
        email = email or f"{role.value}{self.db.query(User).count() + 1}@test.local"
        u = User(
            email=email,
            full_name=email.split("@")[0],
            role=role.value,
            password_hash=hash_password(password),
            is_active=active,
        )
        self.db.add(u)
        self.db.flush()
        for p in providers or []:
            self.db.add(UserProvider(user_id=u.id, provider_id=p.id))
        self.db.commit()
        return u

    def member(self, member_id: str = "MEM001", name: str = "John Smith", dob: date = date(1945, 3, 15)) -> Member:
        m = self.db.get(Member, member_id)
        if m is None:
            m = Member(member_id=member_id, full_name=name, date_of_birth=dob)
            self.db.add(m)
            self.db.commit()
        return m

    def batch(self, uploader: User, filename: str = "test.csv") -> UploadBatch:
        b = UploadBatch(filename=filename, file_sha256="0" * 64, uploaded_by=uploader.id, status="completed")
        self.db.add(b)
        self.db.commit()
        return b

    def opportunity(
        self,
        member: Member,
        provider: Provider,
        payer: Payer,
        batch: UploadBatch,
        icd_10: str = "E119",
        hcc_code: str | None = "37",
        payment_year: int = 2025,
        initiative: str = "HCC Recapture",
        status: str = "open",
        policy_number: str = "W000000001",
        **extra,
    ) -> Opportunity:
        """Creates an opportunity with one evidence source (and the member's coverage)."""
        if not self.db.query(MemberCoverage).filter_by(payer_id=payer.id, policy_number=policy_number).count():
            self.db.add(MemberCoverage(member_id=member.member_id, payer_id=payer.id, policy_number=policy_number))
        opp = Opportunity(
            member_id=member.member_id,
            provider_id=provider.id,
            payment_year=payment_year,
            icd_10=icd_10,
            icd_10_description=f"desc {icd_10}",
            hcc_code=hcc_code,
            hcc_description=f"HCC {hcc_code}" if hcc_code else "Non-HCC",
            is_hcc=hcc_code is not None,
            initiatives=[initiative],
            payer_ids=[payer.id],
            status=status,
            **extra,
        )
        self.db.add(opp)
        self.db.flush()
        self._row += 1
        self.db.add(
            OpportunitySource(
                opportunity_id=opp.id,
                batch_id=batch.id,
                row_number=self._row,
                source_file=batch.filename,
                initiative=initiative,
                evidence="test evidence",
                payer_id=payer.id,
                policy_number=policy_number,
                provider_id=provider.id,
                reported_hcc_code=hcc_code,
                row_hash=f"{opp.id:064d}",
            )
        )
        self.db.commit()
        return opp


@pytest.fixture()
def factory(db) -> Factory:
    return Factory(db)


def auth_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


@pytest.fixture()
def admin_user(factory) -> User:
    return factory.user(Role.ADMIN, email="admin@test.local")


@pytest.fixture()
def sample_csv_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (
        os.path.join(here, "..", "sample_data", "sample_mra_data.csv"),  # repo layout
        "/app/sample_data/sample_mra_data.csv",  # container layout
    ):
        if os.path.exists(candidate):
            return os.path.abspath(candidate)
    raise FileNotFoundError("sample_mra_data.csv not found")
