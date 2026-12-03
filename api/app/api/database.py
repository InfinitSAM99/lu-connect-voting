"""
Database session dependency for FastAPI routes.

Design: the DEPENDENCY does not commit. Routes call db.commit()
explicitly before returning, or let exceptions propagate to
db.rollback(). This is deliberate:

- FastAPI 0.165 tears down `yield` dependencies via aclose(),
  which raises GeneratorExit at the yield point. Code after the
  yield (like a commit) does not run. Relying on the dependency
  to commit is therefore unsafe on current FastAPI.
- Making the route own the transaction boundary is explicit,
  testable, and doesn't depend on framework internals.

Public functions in app/services/ never commit — they flush and
return. This dependency yields a session; the route decides when
to commit.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.core.database import SessionLocal


def get_db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        # Close (not commit). Any uncommitted work is discarded, which
        # is the correct behavior for error paths. Successful paths
        # already committed inside the route handler.
        session.close()
