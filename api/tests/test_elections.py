"""
Tests for election management endpoints.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.models.election import Election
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


class TestElectionCRUD:
    def test_create_election(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)

        r = client.post(
            "/elections",
            json={"name": "2024 Council", "description": "Annual elections", **_future_dates()},
            headers=headers,
        )
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["name"] == "2024 Council"
        assert data["status"] == "draft"
        assert data["university_id"] == str(uni_id)

    def test_create_election_with_past_dates_fails(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)
        past = datetime.now(timezone.utc) - timedelta(days=2)
        r = client.post(
            "/elections",
            json={
                "name": "Old",
                "starts_at": past.isoformat(),
                "ends_at": (past + timedelta(hours=1)).isoformat(),
            },
            headers=headers,
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "invalid_dates"

    def test_list_elections_is_tenant_scoped(self, client, db_session, make_founding_admin):
        uni_a, admin_a = make_founding_admin(email="a@example.org")
        uni_b, admin_b = make_founding_admin(email="b@example.org")

        # Each admin creates one election
        for admin_id, name in [(admin_a, "A Election"), (admin_b, "B Election")]:
            r = client.post(
                "/elections",
                json={"name": name},
                headers=_headers(db_session, admin_id),
            )
            assert r.status_code == 201

        # Admin A sees only A's election
        r = client.get("/elections", headers=_headers(db_session, admin_a))
        assert r.status_code == 200
        names = [e["name"] for e in r.json()]
        assert names == ["A Election"]

        # Admin B sees only B's election
        r = client.get("/elections", headers=_headers(db_session, admin_b))
        assert [e["name"] for e in r.json()] == ["B Election"]

    def test_admin_cannot_view_other_university_election(self, client, db_session, make_founding_admin):
        uni_a, admin_a = make_founding_admin(email="a@example.org")
        uni_b, admin_b = make_founding_admin(email="b@example.org")

        r = client.post(
            "/elections", json={"name": "B Election"}, headers=_headers(db_session, admin_b)
        )
        b_election_id = r.json()["id"]

        # A tries to fetch B's election
        r = client.get(
            f"/elections/{b_election_id}", headers=_headers(db_session, admin_a)
        )
        assert r.status_code == 404


class TestPositions:
    def test_add_position_to_draft_election(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)

        r = client.post("/elections", json={"name": "Test Election"}, headers=headers)
        if r.status_code != 201:
            print(f"\n[DEBUG] create election failed: {r.status_code} {r.text}")
        election_id = r.json()["id"]

        r = client.post(
            f"/elections/{election_id}/positions",
            json={"title": "President", "display_order": 1, "candidate_slots": 5},
            headers=headers,
        )
        assert r.status_code == 201, r.text
        pos = r.json()
        assert pos["title"] == "President"
        assert pos["display_order"] == 1

    def test_cannot_add_position_with_duplicate_title(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)
        r = client.post("/elections", json={"name": "Test Election"}, headers=headers)
        election_id = r.json()["id"]

        body = {"title": "President", "display_order": 1}
        r = client.post(f"/elections/{election_id}/positions", json=body, headers=headers)
        assert r.status_code == 201

        r = client.post(f"/elections/{election_id}/positions", json=body, headers=headers)
        assert r.status_code == 400

    def test_cannot_add_position_after_voting(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)
        r = client.post(
            "/elections", json={"name": "Test Election", **_future_dates()}, headers=headers
        )
        election_id = r.json()["id"]

        # Progress status: draft -> nominations -> scheduled -> voting
        for s in ("nominations", "scheduled", "voting"):
            if s == "voting":
                _make_voting_ready(db_session, election_id)
            r = client.patch(
                f"/elections/{election_id}/status",
                json={"status": s},
                headers=headers,
            )
            assert r.status_code == 200, r.text

        # Now positions cannot be added
        r = client.post(
            f"/elections/{election_id}/positions",
            json={"title": "Late", "display_order": 1},
            headers=headers,
        )
        assert r.status_code == 409
        assert r.json()["detail"]["error"] == "election_locked"


def _end_voting(db_session, election_id):
    # Test shortcut: move the dates into the past within one transaction.
    from sqlalchemy import text
    toggle = "ALTER TABLE elections {} TRIGGER trg_elections_lock"
    db_session.execute(text(toggle.format("DISABLE")))
    db_session.execute(text(
        "UPDATE elections SET starts_at = now() - interval '2 hours', "
        "ends_at = now() - interval '1 hour' WHERE id = :e"), {"e": election_id})
    db_session.execute(text(toggle.format("ENABLE")))
    db_session.commit()


class TestStatusTransitions:
    def test_valid_transition_chain(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)
        r = client.post(
            "/elections", json={"name": "Test Election", **_future_dates()}, headers=headers
        )
        election_id = r.json()["id"]

        chain = ["nominations", "scheduled", "voting", "closed", "certified", "archived"]
        for s in chain:
            if s == "closed":
                _end_voting(db_session, election_id)
            if s == "voting":
                _make_voting_ready(db_session, election_id)
            if s == "certified":
                _make_certifiable(db_session, election_id)
            r = client.patch(
                f"/elections/{election_id}/status", json={"status": s}, headers=headers
            )
            assert r.status_code == 200, f"{s}: {r.text}"
            assert r.json()["status"] == s

    def test_invalid_transition_rejected(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)
        r = client.post(
            "/elections", json={"name": "Test Election", **_future_dates()}, headers=headers
        )
        election_id = r.json()["id"]

        # draft -> voting is NOT allowed
        r = client.patch(
            f"/elections/{election_id}/status",
            json={"status": "voting"},
            headers=headers,
        )
        assert r.status_code == 409
        assert r.json()["detail"]["error"] == "invalid_transition"

    def test_cannot_schedule_without_dates(self, client, db_session, make_founding_admin):
        uni_id, admin_id = make_founding_admin()
        headers = _headers(db_session, admin_id)
        r = client.post("/elections", json={"name": "Test Election"}, headers=headers)
        election_id = r.json()["id"]

        # draft -> nominations OK
        r = client.patch(
            f"/elections/{election_id}/status", json={"status": "nominations"}, headers=headers
        )
        assert r.status_code == 200

        # nominations -> scheduled should fail (no dates set)
        r = client.patch(
            f"/elections/{election_id}/status", json={"status": "scheduled"}, headers=headers
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "invalid_dates"


class TestElectionAuth:
    def test_student_cannot_create_election(self, client, db_session, make_founding_admin):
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

        r = client.post(
            "/elections", json={"name": "Test Election"}, headers=_headers(db_session, student.id)
        )
        assert r.status_code == 401


def _make_voting_ready(db_session, election_id):
    """Give an election a tested key and an approved candidate per position."""
    import uuid
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models import Candidate, ElectionKey, ElectionPosition

    eid = uuid.UUID(str(election_id))
    from sqlalchemy import text as _text
    _prior = db_session.execute(
        _text("SELECT status FROM elections WHERE id = :e"), {"e": eid}
    ).scalar_one()
    db_session.execute(
        _text("UPDATE elections SET status = 'nominations' WHERE id = :e"),
        {"e": eid},
    )
    db_session.commit()  # content is frozen from 'scheduled'; unlock to seed
    db_session.add(ElectionKey(election_id=eid, public_key="k", fingerprint="f",
                               tested_at=datetime.now(timezone.utc)))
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


def _make_certifiable(db_session, election_id):
    """A submitted result that two trustees have signed."""
    from sqlalchemy import text as _text
    d = "d" * 64
    db_session.execute(_text(
        "INSERT INTO election_results (election_id, digest, result) "
        "VALUES (:e, :d, CAST('{}' AS jsonb))"), {"e": election_id, "d": d})
    for t in (1, 2):
        db_session.execute(_text(
            "INSERT INTO trustee_signatures "
            "(election_id, kind, trustee, subject, signature) "
            "VALUES (:e, 'result', :t, :d, 'test-signature')"),
            {"e": election_id, "t": t, "d": d})
    db_session.commit()
