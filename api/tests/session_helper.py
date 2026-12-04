import uuid
from datetime import datetime, timedelta, timezone

from app.core import security
from app.models.membership import AdminSession


def add_test_session(db_session, member):
    """Give a test student a live session whose id equals the member id."""
    now = datetime.now(timezone.utc)
    db_session.add(AdminSession(
        id=member.id, member_id=member.id,
        token_hash=security.hash_secret(f"test-{uuid.uuid4().hex}"),
        last_used_at=now, expires_at=now + timedelta(days=1)))
    db_session.commit()
