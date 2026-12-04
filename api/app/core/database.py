from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

if not settings.DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not configured")

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- Tenant context for row-level security (M1c) ---
import os

from sqlalchemy import event, text


def set_tenant(session, university_id) -> None:
    """Remember the tenant for this session and apply it now if a
    transaction is already open. Later transactions get it from the
    after_begin hook below."""
    uid = str(university_id)
    session.info["university_id"] = uid
    if session.in_transaction():
        session.execute(
            text("SELECT set_config('app.university_id', :u, true)"), {"u": uid}
        )


@event.listens_for(Session, "after_begin")
def _apply_tenant(session, transaction, connection):
    # Transaction-local only (safe with Neon's transaction pooler).
    if session.info.get("as_app"):
        connection.execute(text("SET LOCAL ROLE lu_app"))
    uid = session.info.get("university_id")
    if uid:
        connection.execute(
            text("SELECT set_config('app.university_id', :u, true)"), {"u": uid}
        )
