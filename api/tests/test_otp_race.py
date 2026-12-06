"""A one-time admin code works once, even if it is used twice at the same time."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.core import security
from app.models.membership import AdminInvitationCode, UniversityMember


def test_code_used_twice_at_once_gives_one_session(
        client, db_session, make_founding_admin):
    _uni, member_id = make_founding_admin()
    email = db_session.get(UniversityMember, member_id).email
    raw, display = security.generate_otp_code()
    db_session.add(AdminInvitationCode(
        member_id=member_id, code_hash=security.hash_secret(raw),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)))
    db_session.commit()

    def go(_):
        return client.post("/auth/consume-code",
                           json={"email": email, "code": display}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(go, range(2)))
    assert results == [200, 401]
    n = db_session.execute(
        text("SELECT count(*) FROM admin_sessions WHERE member_id = :m"),
        {"m": member_id}).scalar_one()
    assert n == 1
