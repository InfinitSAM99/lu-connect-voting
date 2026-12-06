"""Append-only audit log of admin actions. Details hold ids, counts,
fingerprints and statuses only: never secrets, emails or student data."""
from sqlalchemy import select

from app.models.audit import AuditLog


def record(session, *, university_id, action: str, actor_id=None,
           election_id=None, detail: dict | None = None) -> None:
    """Adds a row in the caller's transaction (the caller commits), so an
    action and its audit row stand or fall together."""
    session.add(AuditLog(
        university_id=university_id, actor_id=actor_id, election_id=election_id,
        action=action, detail=detail or {}))


def list_entries(session, *, university_id, election_id=None,
                 before_id=None, limit=50):
    q = select(AuditLog).where(AuditLog.university_id == university_id)
    if election_id is not None:
        q = q.where(AuditLog.election_id == election_id)
    if before_id is not None:
        q = q.where(AuditLog.id < before_id)
    return session.execute(q.order_by(AuditLog.id.desc()).limit(limit)).scalars().all()
