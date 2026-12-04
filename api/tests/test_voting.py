"""Tests for POST /elections/{id}/vote."""
import base64
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import text

from tests.session_helper import add_test_session
from app.core import ballot_crypto, security
from app.models.membership import UniversityMember


def _student(db_session, uni_id, status="active"):
    m = UniversityMember(
        id=uuid.uuid4(), university_id=uni_id,
        email=f"s-{uuid.uuid4().hex[:8]}@example.org",
        full_name="Test Student", role="student", status=status,
        is_founding_admin=False,
        admission_number=f"A{uuid.uuid4().hex[:6]}", course="Math",
    )
    db_session.add(m)
    db_session.commit()
    add_test_session(db_session, m)
    return m


def _headers(member):
    token = security.sign_access_token(
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
        session_id=str(member.id),
    )
    return {"Authorization": f"Bearer {token}"}


def _setup(db_session, uni_id, *, status="voting", starts="-1 hour",
           ends="+1 hour", tested=True):
    """Election with P1 (required) and P2 (optional), plus a test key."""
    priv = X25519PrivateKey.generate()
    pub = priv.public_key().public_bytes_raw()
    ids = {k: uuid.uuid4() for k in
           ("e", "p1", "p2", "c1", "c1b", "c2", "c_pending")}
    x = db_session.execute
    x(text(
        "INSERT INTO elections (id, university_id, name, status, "
        "starts_at, ends_at) VALUES (:e, :u, 'Test', 'draft', "
        f"now() + interval '{starts}', now() + interval '{ends}')"
    ), {"e": ids["e"], "u": uni_id})
    for pk, title, order, req in (("p1", "President", 1, True),
                                  ("p2", "Treasurer", 2, False)):
        x(text(
            "INSERT INTO election_positions (id, election_id, title, "
            "display_order, is_required) VALUES (:i, :e, :t, :o, :r)"
        ), {"i": ids[pk], "e": ids["e"], "t": title, "o": order, "r": req})
    for ck, pk, num, st in (("c1", "p1", 1, "approved"),
                            ("c1b", "p1", 2, "approved"),
                            ("c2", "p2", 1, "approved"),
                            ("c_pending", "p1", 3, "pending")):
        x(text(
            "INSERT INTO candidates (id, position_id, candidate_number, "
            "full_name, status) VALUES (:i, :p, :n, 'Cand', :s)"
        ), {"i": ids[ck], "p": ids[pk], "n": num, "s": st})
    x(text(
        "INSERT INTO election_keys (election_id, public_key, fingerprint, "
        "tested_at) VALUES (:e, :k, :f, "
        + ("now()" if tested else "NULL") + ")"
    ), {"e": ids["e"], "k": base64.b64encode(pub).decode(), "f": "f" * 64})
    x(text("UPDATE elections SET status = :s WHERE id = :e"),
      {"s": status, "e": ids["e"]})
    db_session.commit()
    return ids, priv


def _vote(client, member, ids, choices):
    return client.post(
        f"/elections/{ids['e']}/vote",
        json={"choices": {str(ids[k]): str(ids[v]) for k, v in choices.items()}},
        headers=_headers(member),
    )


def _count(db_session, table):
    return db_session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def test_happy_path_and_decryption(client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni)
    s = _student(db_session, uni)
    r = _vote(client, s, ids, {"p1": "c1"})
    assert r.status_code == 201, r.text
    assert r.json()["receipt"].startswith("LU-")
    assert _count(db_session, "ballots") == 1
    assert _count(db_session, "voter_participation") == 1
    blob = db_session.execute(text("SELECT ciphertext FROM ballots")).scalar_one()
    plain = ballot_crypto.open_sealed(
        priv, bytes(blob), ballot_crypto.context("ballot", ids["e"]))
    n = int.from_bytes(plain[:4], "big")
    assert len(plain) % 1024 == 0
    assert json.loads(plain[4:4 + n]) == {
        str(ids["p1"]): str(ids["c1"]),
        str(ids["p2"]): None,
    }


def test_receipt_hash_matches(client, db_session, make_university):
    import hashlib
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    stored = db_session.execute(text("SELECT receipt_hash FROM ballots")).scalar_one()
    assert stored == hashlib.sha256(r.json()["receipt"].encode()).hexdigest()


def test_double_vote_is_409(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    s = _student(db_session, uni)
    assert _vote(client, s, ids, {"p1": "c1"}).status_code == 201
    r = _vote(client, s, ids, {"p1": "c1b"})
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "already_voted"
    assert _count(db_session, "ballots") == 1


def test_concurrent_double_vote_leaves_one_ballot(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    s = _student(db_session, uni)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda _: _vote(client, s, ids, {"p1": "c1"}).status_code, range(2)
        ))
    assert sorted(results) == [201, 409]
    assert _count(db_session, "ballots") == 1
    assert _count(db_session, "voter_participation") == 1


def test_not_in_voting_status(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni, status="scheduled")
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "voting_not_open"


def test_after_end_time(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni, starts="-2 hours", ends="-1 hour")
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    assert r.status_code == 409
    assert _count(db_session, "ballots") == 0


def test_before_start_time(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni, starts="+1 hour", ends="+2 hours")
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    assert r.status_code == 409


def test_untested_key_blocks_voting(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni, tested=False)
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "voting_not_ready"


def test_required_position_missing(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, uni), ids, {"p2": "c2"})
    assert r.status_code == 422
    assert _count(db_session, "voter_participation") == 0


def test_unapproved_candidate_rejected(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c_pending"})
    assert r.status_code == 422


def test_candidate_from_other_position_rejected(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c2"})
    assert r.status_code == 422


def test_failed_ballot_does_not_burn_the_vote(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    s = _student(db_session, uni)
    assert _vote(client, s, ids, {"p2": "c2"}).status_code == 422
    assert _vote(client, s, ids, {"p1": "c1"}).status_code == 201


def test_other_university_student_gets_404(client, db_session, make_university):
    uni = make_university()
    other = make_university("other")
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, other), ids, {"p1": "c1"})
    assert r.status_code == 404


def test_pending_student_cannot_vote(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, uni, status="pending"), ids, {"p1": "c1"})
    assert r.status_code == 401


def test_admin_cannot_vote(client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    ids, _ = _setup(db_session, uni)
    admin = db_session.get(UniversityMember, admin_id)
    assert _vote(client, admin, ids, {"p1": "c1"}).status_code == 401


def test_no_auth_is_401(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = client.post(f"/elections/{ids['e']}/vote", json={"choices": {}})
    assert r.status_code == 401
