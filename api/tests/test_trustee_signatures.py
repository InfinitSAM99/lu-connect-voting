"""Close signatures: stored, published with the observer report, verifiable."""
import base64
import json
import uuid

import pytest
from sqlalchemy import text

from app.core import security, signing
from scripts import key_ceremony
from tests.test_observer import _status
from tests.test_voting import _setup, _student, _vote


def _trustee_keys(db, eid):
    """Put trustee signing keys on file for an election that is already
    voting (the key row is locked, so the test switches the lock off)."""
    ceremony = uuid.uuid4().hex[:8]
    pairs = {t: signing.new_keypair() for t in (1, 2, 3)}
    lines = {t: signing.encode_private(ceremony, t, pairs[t][0]) for t in pairs}
    keys = {str(t): base64.b64encode(pairs[t][1]).decode() for t in pairs}
    lock = "ALTER TABLE election_keys {} TRIGGER trg_election_keys_lock"
    db.execute(text(lock.format("DISABLE")))
    db.execute(text(
        "UPDATE election_keys SET ceremony = :c, "
        "trustee_signing_keys = CAST(:k AS jsonb) WHERE election_id = :e"),
        {"c": ceremony, "k": json.dumps(keys), "e": eid})
    db.execute(text(lock.format("ENABLE")))
    db.commit()
    return ceremony, lines, keys


def _admin_headers(uni, admin_id):
    token = security.sign_access_token(
        member_id=str(admin_id), university_id=str(uni),
        role="admin", is_founding_admin=True)
    return {"Authorization": f"Bearer {token}"}


def _post(client, ids, headers, kind, line):
    return client.post(f"/elections/{ids['e']}/signatures",
                       json={"kind": kind, "signature": line}, headers=headers)


def test_close_signatures_are_stored_and_published(
        client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    headers = _admin_headers(uni, admin_id)
    ids, _ = _setup(db_session, uni)
    ceremony, lines, keys = _trustee_keys(db_session, ids["e"])
    for _i in range(2):
        assert _vote(client, _student(db_session, uni), ids,
                     {"p1": "c1"}).status_code == 201

    # Not while voting is still open.
    early = signing.sign(lines[1], ids["e"], "0" * 64)
    r = _post(client, ids, headers, "close", early)
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "election_locked"

    _status(db_session, ids, "closed")
    url = f"/elections/{ids['e']}/observer"
    fp = client.get(url).json()["fingerprint"]

    sig1 = signing.sign(lines[1], ids["e"], fp)
    sig3 = signing.sign(lines[3], ids["e"], fp)
    r = _post(client, ids, headers, "close", sig1)
    assert r.status_code == 200, r.text
    assert r.json() == {"kind": "close", "trustee": 1, "recorded": True,
                        "trustees_signed": 1}
    assert _post(client, ids, headers, "close", sig3).json()["trustees_signed"] == 2
    again = _post(client, ids, headers, "close", sig1).json()
    assert again["recorded"] is False and again["trustees_signed"] == 2

    # A signature over some other fingerprint is refused.
    bad = signing.sign(lines[2], ids["e"], "1" * 64)
    r = _post(client, ids, headers, "close", bad)
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "signature_rejected"

    body = client.get(url).json()
    assert body["ceremony"] == ceremony
    assert body["trustee_signing_keys"] == keys
    assert sorted(s["trustee"] for s in body["close_signatures"]) == [1, 3]
    # Observers can verify exactly what was published.
    assert signing.verify(
        [s["signature"] for s in body["close_signatures"]],
        body["trustee_signing_keys"], body["ceremony"],
        ids["e"], body["fingerprint"]) == ["1", "3"]


def test_close_signatures_do_not_count_for_a_changed_ballot_set(
        client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    headers = _admin_headers(uni, admin_id)
    ids, _ = _setup(db_session, uni)
    _ceremony, lines, _keys = _trustee_keys(db_session, ids["e"])
    assert _vote(client, _student(db_session, uni), ids,
                 {"p1": "c1"}).status_code == 201
    _status(db_session, ids, "closed")
    url = f"/elections/{ids['e']}/observer"
    fp = client.get(url).json()["fingerprint"]
    assert _post(client, ids, headers, "close",
                 signing.sign(lines[1], ids["e"], fp)).status_code == 200
    # A ballot appears afterwards: the fingerprint changes, and the old
    # signature is no longer published as covering it.
    db_session.execute(text(
        "INSERT INTO ballots (id, election_id, ciphertext, receipt_hash) "
        "VALUES (gen_random_uuid(), :e, :c, :h)"),
        {"e": ids["e"], "c": b"x" * 100, "h": "b" * 64})
    db_session.commit()
    body = client.get(url).json()
    assert body["fingerprint"] != fp
    assert body["close_signatures"] == []


def test_only_the_founding_admin_may_submit(client, db_session, make_founding_admin):
    uni, _founder = make_founding_admin()
    ids, _ = _setup(db_session, uni)
    line = "LU-SIG-1:ab12cd34:1:AAAAAAAAAAAA"
    url = f"/elections/{ids['e']}/signatures"
    body = {"kind": "close", "signature": line}
    assert client.post(url, json=body).status_code == 401       # not signed in
    sub = uuid.uuid4()
    db_session.execute(text(
        "INSERT INTO university_members (id, university_id, email, full_name, "
        "role, status, is_founding_admin) VALUES "
        "(:i, :u, :e, 'Sub Admin', 'admin', 'active', false)"),
        {"i": sub, "u": uni, "e": f"sub-{sub.hex[:8]}@example.org"})
    db_session.commit()
    token = security.sign_access_token(
        member_id=str(sub), university_id=str(uni),
        role="admin", is_founding_admin=False)
    r = client.post(url, json=body, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_cli_signs_the_key_kind(tmp_path):
    out = tmp_path / "c"
    assert key_ceremony.main(["generate", "--out", str(out)]) == 0
    public = json.loads((out / "public.json").read_text())
    eid, fp = uuid.uuid4(), public["fingerprint"]
    dest = tmp_path / "k1.txt"
    assert key_ceremony.main([
        "sign", "--kind", "key", "--trustee-file", str(out / "trustee-1.txt"),
        "--election-id", str(eid), "--fingerprint", fp, "--out", str(dest)]) == 0
    line = dest.read_text().strip()
    keys = public["trustee_signing_keys"]
    assert signing.verify_line(line, keys, public["ceremony"], eid, fp, "key") == "1"
    with pytest.raises(signing.SignatureError):
        signing.verify_line(line, keys, public["ceremony"], eid, fp, "close")
