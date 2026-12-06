"""
Tests for candidate management endpoints (admin-only).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.models.election import Candidate
from app.models.membership import UniversityMember
from sqlalchemy import select


def _headers(db_session, member_id):
    m = db_session.get(UniversityMember, member_id)
    token = security.sign_access_token(
        member_id=str(m.id),
        university_id=str(m.university_id),
        role=m.role,
        is_founding_admin=m.is_founding_admin,
    )
    return {"Authorization": f"Bearer {token}"}


def _future_dates():
    now = datetime.now(timezone.utc)
    return {
        "starts_at": (now + timedelta(days=7)).isoformat(),
        "ends_at": (now + timedelta(days=7, hours=10)).isoformat(),
    }


def _make_election_and_position(client, db_session, admin_id, name="Test Election", status="draft"):
    """Helper: create election, add one position (while still draft), then optionally transition status.

    Positions can only be added while the election is in draft/nominations, so we add
    the position BEFORE advancing status. Returns (election_id, position_id).
    """
    headers = _headers(db_session, admin_id)
    r = client.post(
        "/elections", json={"name": name, **_future_dates()}, headers=headers
    )
    assert r.status_code == 201, r.text
    election_id = r.json()["id"]

    # Add the position while still in 'draft'
    r = client.post(
        f"/elections/{election_id}/positions",
        json={"title": "President", "display_order": 1, "candidate_slots": 5},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    position_id = r.json()["id"]

    if status != "draft":
        chain = ["nominations", "scheduled", "voting"]
        for s in chain[: chain.index(status) + 1]:
            if s == "voting":
                _make_voting_ready(db_session, election_id)
            r = client.patch(
                f"/elections/{election_id}/status",
                json={"status": s},
                headers=headers,
            )
            assert r.status_code == 200, r.text

    return election_id, position_id


def _candidate_body(number=1, name="Alice"):
    return {"candidate_number": number, "full_name": name}


class TestCandidateAuth:
    def test_add_candidate_requires_auth(self, client):
        r = client.post(
            f"/candidates/elections/{uuid.uuid4()}/positions/{uuid.uuid4()}",
            json=_candidate_body(),
        )
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "unauthorized"

    def test_student_cannot_add_candidate(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        student = UniversityMember(
            id=uuid.uuid4(),
            university_id=uni_id,
            email="s@example.org",
            full_name="S",
            role="student",
            status="active",
            is_founding_admin=False,
            admission_number="S001",
        )
        db_session.add(student)
        db_session.commit()

        election_id, position_id = _make_election_and_position(client, db_session, admin_id)

        # get_current_member rejects role != 'admin' with 401 (matches elections.py behaviour)
        r = client.post(
            f"/candidates/elections/{election_id}/positions/{position_id}",
            json=_candidate_body(),
            headers=_headers(db_session, student.id),
        )
        assert r.status_code == 401


class TestCandidateCRUD:
    def test_add_candidate_to_draft_election(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        headers = _headers(db_session, admin_id)

        r = client.post(
            f"/candidates/elections/{election_id}/positions/{position_id}",
            json={
                "candidate_number": 1,
                "full_name": "Alice Mwangi",
                "manifesto": "Change.",
                "photo_url": "https://example.org/a.jpg",
            },
            headers=headers,
        )
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["candidate_number"] == 1
        assert data["full_name"] == "Alice Mwangi"
        assert data["status"] == "pending"
        assert data["position_id"] == position_id

    def test_duplicate_candidate_number_rejected(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        headers = _headers(db_session, admin_id)
        url = f"/candidates/elections/{election_id}/positions/{position_id}"

        r = client.post(url, json=_candidate_body(1, "Alice"), headers=headers)
        assert r.status_code == 201

        r = client.post(url, json=_candidate_body(1, "Bob"), headers=headers)
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "candidate_error"

    def test_cannot_add_candidate_after_voting(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(
            client, db_session, admin_id, status="voting"
        )
        headers = _headers(db_session, admin_id)

        r = client.post(
            f"/candidates/elections/{election_id}/positions/{position_id}",
            json=_candidate_body(),
            headers=headers,
        )
        assert r.status_code == 409
        assert r.json()["detail"]["error"] == "candidates_locked"

    def test_list_candidates_ordered_by_number(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        headers = _headers(db_session, admin_id)
        url = f"/candidates/elections/{election_id}/positions/{position_id}"

        for n, name in [(3, "Charlie"), (1, "Alice"), (2, "Bob")]:
            r = client.post(url, json=_candidate_body(n, name), headers=headers)
            assert r.status_code == 201, r.text

        r = client.get(url, headers=headers)
        assert r.status_code == 200, r.text
        assert [c["candidate_number"] for c in r.json()] == [1, 2, 3]


class TestCandidateStatusTransitions:
    def _add(self, client, db_session, admin_id, election_id, position_id, number=1):
        r = client.post(
            f"/candidates/elections/{election_id}/positions/{position_id}",
            json=_candidate_body(number, f"Candidate {number}"),
            headers=_headers(db_session, admin_id),
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def test_pending_to_approved(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        cid = self._add(client, db_session, admin_id, election_id, position_id)

        r = client.patch(
            f"/candidates/elections/{election_id}/positions/{position_id}/{cid}/status",
            json={"status": "approved"},
            headers=_headers(db_session, admin_id),
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "approved"

    def test_pending_to_rejected(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        cid = self._add(client, db_session, admin_id, election_id, position_id)

        r = client.patch(
            f"/candidates/elections/{election_id}/positions/{position_id}/{cid}/status",
            json={"status": "rejected"},
            headers=_headers(db_session, admin_id),
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "rejected"

    def test_approved_to_withdrawn(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        cid = self._add(client, db_session, admin_id, election_id, position_id)

        url = f"/candidates/elections/{election_id}/positions/{position_id}/{cid}/status"
        headers = _headers(db_session, admin_id)
        r = client.patch(url, json={"status": "approved"}, headers=headers)
        assert r.status_code == 200, r.text
        r = client.patch(url, json={"status": "withdrawn"}, headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "withdrawn"

    def test_rejected_to_approved_is_invalid(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        cid = self._add(client, db_session, admin_id, election_id, position_id)
        headers = _headers(db_session, admin_id)
        url = f"/candidates/elections/{election_id}/positions/{position_id}/{cid}/status"

        r = client.patch(url, json={"status": "rejected"}, headers=headers)
        assert r.status_code == 200

        r = client.patch(url, json={"status": "approved"}, headers=headers)
        assert r.status_code == 409
        assert r.json()["detail"]["error"] == "invalid_transition"

    def test_cannot_modify_status_after_voting(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(
            client, db_session, admin_id, status="nominations"
        )
        cid = self._add(client, db_session, admin_id, election_id, position_id)
        headers = _headers(db_session, admin_id)

        # Advance election to voting (locks candidates)
        for s in ("scheduled", "voting"):
            if s == "voting":
                _make_voting_ready(db_session, election_id)
            r = client.patch(
                f"/elections/{election_id}/status", json={"status": s}, headers=headers
            )
            assert r.status_code == 200, r.text

        r = client.patch(
            f"/candidates/elections/{election_id}/positions/{position_id}/{cid}/status",
            json={"status": "approved"},
            headers=headers,
        )
        assert r.status_code == 409
        assert r.json()["detail"]["error"] == "candidates_locked"


class TestCandidateDelete:
    def _add(self, client, db_session, admin_id, election_id, position_id):
        r = client.post(
            f"/candidates/elections/{election_id}/positions/{position_id}",
            json=_candidate_body(),
            headers=_headers(db_session, admin_id),
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def test_delete_pending_candidate(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        cid = self._add(client, db_session, admin_id, election_id, position_id)

        r = client.delete(
            f"/candidates/elections/{election_id}/positions/{position_id}/{cid}",
            headers=_headers(db_session, admin_id),
        )
        assert r.status_code == 204, r.text

        # Confirm gone
        db_session.expire_all()
        assert db_session.get(Candidate, uuid.UUID(cid)) is None

    def test_cannot_delete_approved_candidate(self, client, db_session, make_founding_admin):
        _, admin_id = make_founding_admin()
        election_id, position_id = _make_election_and_position(client, db_session, admin_id)
        cid = self._add(client, db_session, admin_id, election_id, position_id)
        headers = _headers(db_session, admin_id)

        r = client.patch(
            f"/candidates/elections/{election_id}/positions/{position_id}/{cid}/status",
            json={"status": "approved"},
            headers=headers,
        )
        assert r.status_code == 200

        r = client.delete(
            f"/candidates/elections/{election_id}/positions/{position_id}/{cid}",
            headers=headers,
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "candidate_error"


class TestCandidateTenantIsolation:
    def test_cannot_add_candidate_to_other_university_position(
        self, client, db_session, make_founding_admin
    ):
        uni_a, admin_a = make_founding_admin(email="a@example.org")
        uni_b, admin_b = make_founding_admin(email="b@example.org")
        election_b, position_b = _make_election_and_position(
            client, db_session, admin_b, name="B Election"
        )

        r = client.post(
            f"/candidates/elections/{election_b}/positions/{position_b}",
            json=_candidate_body(),
            headers=_headers(db_session, admin_a),
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "candidate_error"

    def test_candidate_not_found_in_other_university(
        self, client, db_session, make_founding_admin
    ):
        uni_a, admin_a = make_founding_admin(email="a@example.org")
        uni_b, admin_b = make_founding_admin(email="b@example.org")
        election_b, position_b = _make_election_and_position(
            client, db_session, admin_b, name="B Election"
        )
        r = client.post(
            f"/candidates/elections/{election_b}/positions/{position_b}",
            json=_candidate_body(),
            headers=_headers(db_session, admin_b),
        )
        assert r.status_code == 201
        cid = r.json()["id"]

        # A tries to delete B's candidate — scoping catches this
        r = client.delete(
            f"/candidates/elections/{election_b}/positions/{position_b}/{cid}",
            headers=_headers(db_session, admin_a),
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "candidate_error"


def _make_voting_ready(db_session, election_id):
    """Give an election a tested key and an approved candidate per position."""
    import uuid
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models import Candidate, ElectionKey, ElectionPosition

    eid = uuid.UUID(str(election_id))
    db_session.add(ElectionKey(election_id=eid, public_key="k", fingerprint="f",
                               tested_at=datetime.now(timezone.utc)))
    from sqlalchemy import text as _text
    _prior = db_session.execute(
        _text("SELECT status FROM elections WHERE id = :e"), {"e": eid}
    ).scalar_one()
    db_session.execute(
        _text("UPDATE elections SET status = 'nominations' WHERE id = :e"),
        {"e": eid},
    )
    db_session.commit()  # content is frozen once scheduled; unlock to seed
    positions = db_session.execute(
        select(ElectionPosition).where(ElectionPosition.election_id == eid)
    ).scalars().all()
    if not positions:
        positions = [ElectionPosition(id=uuid.uuid4(), election_id=eid,
                                      title="Ready", display_order=1)]
        db_session.add_all(positions)
        db_session.flush()
    for p in positions:
        db_session.add(Candidate(position_id=p.id, candidate_number=999,
                                 full_name="Ready", status="approved"))
    db_session.commit()
    db_session.execute(
        _text("UPDATE elections SET status = :s WHERE id = :e"),
        {"s": _prior, "e": eid},
    )
    db_session.commit()
    # Voting needs two trustee signatures over the key fingerprint ("f").
    for t in (1, 2):
        db_session.execute(_text(
            "INSERT INTO trustee_signatures "
            "(election_id, kind, trustee, subject, signature) "
            "VALUES (:e, 'key', :t, 'f', 'test-signature')"), {"e": eid, "t": t})
    db_session.commit()
