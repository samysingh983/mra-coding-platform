"""Idempotent seed: demo users, the sample data's providers, and coder->provider mappings.

Runs on every container start. Opportunity data is NOT pre-loaded: upload
sample_data/sample_mra_data.csv through the UI (as admin) so ingestion is part of the demo.
Demo credentials are for local use only (see README).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Provider, Role, User, UserProvider
from app.security import hash_password

PROVIDERS = [
    ("Palm Medical Group", "Dr. Garcia"),
    ("Palm Medical Group", "Dr. Thompson"),
    ("Sunshine Health Center", "Dr. Patel"),
    ("Coastal Primary Care", "Dr. Nguyen"),
]

# email, full name, role, password, mapped providers
USERS = [
    ("admin@mra.local", "Avery Admin", Role.ADMIN, "Admin123!", []),
    ("coder.palm@mra.local", "Casey Coder (Palm)", Role.CODER, "Coder123!", PROVIDERS[0:2]),
    ("coder.south@mra.local", "Sam Coder (Sunshine/Coastal)", Role.CODER, "Coder123!", PROVIDERS[2:4]),
]


def seed(db: Session) -> None:
    providers: dict[tuple[str, str], Provider] = {}
    for group, name in PROVIDERS:
        p = db.scalar(select(Provider).where(Provider.provider_group == group, Provider.name == name))
        if p is None:
            p = Provider(provider_group=group, name=name)
            db.add(p)
            db.flush()
        providers[(group, name)] = p

    for email, full_name, role, password, mapped in USERS:
        if db.scalar(select(User).where(User.email == email)) is not None:
            continue  # never overwrite changes an admin made in the UI
        user = User(email=email, full_name=full_name, role=role.value, password_hash=hash_password(password))
        db.add(user)
        db.flush()
        for key in mapped:
            db.add(UserProvider(user_id=user.id, provider_id=providers[key].id))
    db.commit()


def main() -> None:
    with SessionLocal() as db:
        seed(db)
    print("Seed complete.")


if __name__ == "__main__":
    main()
