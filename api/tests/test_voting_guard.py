import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import ballot_crypto, security
from app.models import Candidate, Election, ElectionPosition


def _setup(db_session, make_founding_admin, candidate_status="approved"):
    uni, admin = make_founding_admin()
    now = datetime.now(timezone.utc)
    e = Election(id=uuid.uuid4(), university_id=uni, name="E", status="draft",
                 starts_at=now, ends_at=now + timedelta(days=1))
    db_session.add(e)
    db_session.flush()
    p = ElectionPosition(id=uuid.uuid4(), election_id=e.id, title="President", display_order=1)
    db_session.add(p)
    db_session.flush()
    db_session.add(Candidate(position_id=p.id, candidate_number=1, full_name="C",
                             status=candidate_status))
    db_session.commit()
    # Seed while editable, then freeze (content locks from 'scheduled').
    db_session.execute(text("UPDATE elections SET status = 'scheduled' "
                            "WHERE id = :e"), {"e": e.id})
    db_session.commit()
    token = security.sign_access_token(member_id=str(admin), university_id=str(uni),
                                       role="admin", is_founding_admin=True)
    return f"/elections/{e.id}", {"Authorization": f"Bearer {token}"}


def _add_tested_key(client, url, headers):
    private = X25519PrivateKey.generate()
    public = base64.b64encode(private.public_key().public_bytes_raw()).decode()
    assert client.put(url + "/key", json={"public_key": public}, headers=headers).status_code == 200
    sealed = client.post(url + "/key/challenge", headers=headers).json()["challenge"]
    answer = ballot_crypto.open_sealed(private, base64.b64decode(sealed),
        ballot_crypto.context("challenge", url.rsplit("/", 1)[1])).decode()
    r = client.post(url + "/key/verify", json={"answer": answer}, headers=headers)
    assert r.json()["tested"] is True


def _open(client, url, headers):
    return client.patch(url + "/status", json={"status": "voting"}, headers=headers)


def test_opens_with_tested_key_then_dates_lock(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    _add_tested_key(client, url, headers)
    assert _open(client, url, headers).status_code == 200
    with pytest.raises(DBAPIError):
        db_session.execute(text("UPDATE elections SET ends_at = ends_at + interval '1 day'"))
    db_session.rollback()


def test_blocked_without_key(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    r = _open(client, url, headers)
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "election_not_ready"


def test_blocked_without_approved_candidate(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin, "pending")
    _add_tested_key(client, url, headers)
    r = _open(client, url, headers)
    assert r.status_code == 409
    assert "President" in r.json()["detail"]["message"]
