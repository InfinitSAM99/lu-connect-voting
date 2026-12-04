"""Voting cannot stop before ends_at."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import security
from tests.test_voting import _setup

TARGETS = ["closed", "archived"]


def _patch(client, uni, admin, ids, status):
    token = security.sign_access_token(
        member_id=str(admin), university_id=str(uni),
        role="admin", is_founding_admin=True)
    return client.patch(f"/elections/{ids['e']}/status",
                        json={"status": status},
                        headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("target", TARGETS)
def test_api_blocks_early_stop(client, db_session, make_founding_admin, target):
    uni, admin = make_founding_admin()
    ids, _ = _setup(db_session, uni)
    r = _patch(client, uni, admin, ids, target)
    assert 400 <= r.status_code < 500, r.text
    assert "before ends_at" in r.text


@pytest.mark.parametrize("target", TARGETS)
def test_database_blocks_early_stop(db_session, make_university, target):
    ids, _ = _setup(db_session, make_university())
    with pytest.raises(DBAPIError, match="cannot stop before ends_at"):
        db_session.execute(text("UPDATE elections SET status = :s WHERE id = :e"),
                           {"s": target, "e": ids["e"]})
    db_session.rollback()


@pytest.mark.parametrize("target", TARGETS)
def test_allowed_after_end(client, db_session, make_founding_admin, target):
    uni, admin = make_founding_admin()
    ids, _ = _setup(db_session, uni, starts="-2 hours", ends="-1 hour")
    r = _patch(client, uni, admin, ids, target)
    assert r.status_code == 200, r.text
