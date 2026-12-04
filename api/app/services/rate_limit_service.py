"""Postgres-backed fixed-window rate limiting. Uses database time."""
from __future__ import annotations

import hashlib
import os

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.database import get_db

_HIT_SQL = text("""
    INSERT INTO rate_limit_hits (scope, key_hash, window_start, hits)
    VALUES (
        :scope, :key,
        to_timestamp(floor(extract(epoch from now())
                           / CAST(:w AS double precision))
                     * CAST(:w AS double precision)),
        1
    )
    ON CONFLICT (scope, key_hash, window_start)
    DO UPDATE SET hits = rate_limit_hits.hits + 1
    RETURNING hits,
        CEIL(extract(epoch from (
            window_start + make_interval(secs => CAST(:w AS double precision))
            - now())))::int AS retry_after
""")


def enabled() -> bool:
    return os.getenv("LU_RATE_LIMIT_ENABLED", "true").lower() != "false"


def _client_key(request: Request) -> str:
    ip = request.client.host if request.client else "unknown"
    return hashlib.sha256(ip.encode()).hexdigest()


def rate_limit(scope: str, limit: int, window_seconds: int):
    """Dependency factory: 429 after `limit` hits per window per client."""

    def dependency(request: Request, db: Session = Depends(get_db)) -> None:
        if not enabled():
            return
        row = db.execute(
            _HIT_SQL,
            {"scope": scope, "key": _client_key(request), "w": window_seconds},
        ).one()
        # Opportunistic cleanup of old windows.
        if os.urandom(1)[0] < 5:
            db.execute(text(
                "DELETE FROM rate_limit_hits "
                "WHERE window_start < now() - interval '1 day'"
            ))
        # Commit now so the count survives a later route rollback.
        db.commit()
        if row.hits > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "rate_limited",
                    "message": "Too many requests. Try again later.",
                },
                headers={"Retry-After": str(max(row.retry_after, 1))},
            )

    return dependency
