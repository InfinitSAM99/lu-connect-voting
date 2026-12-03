"""
Database session dependency for FastAPI routes.

One session per request. Yields the session inside an implicit
transaction. If the route handler raises, the transaction rolls
back automatically. If it returns normally, the session is closed
(but NOT committed — the service layer commits, or the route does,
depending on the pattern used).

Design: routes wrap their service call in `with session.begin():`.
That way:
- Everything in the block is atomic.
- If the service raises, the whole transaction rolls back.
- If the block succeeds, everything commits.

This is safer than relying on implicit commits from the session
middleware, because it's explicit and testable.
"""

from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.core.database import SessionLocal


def get_db() -> Iterator[Session]:
    """
    FastAPI dependency. Yields a SQLAlchemy Session bound to the
    current request. Closed on request completion. Does NOT commit.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
