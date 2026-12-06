import base64
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core import ballot_crypto, security, signing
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


def _prepare_key(client, url, headers, *, with_signing_keys=True):
    """Upload a key (with trustee signing keys), pass the challenge."""
    private = X25519PrivateKey.generate()
    raw = private.public_key().public_bytes_raw()
    ceremony = uuid.uuid4().hex[:8]
    pairs = {t: signing.new_keypair() for t in (1, 2, 3)}
    lines = {t: signing.encode_private(ceremony, t, pairs[t][0]) for t in pairs}
    body = {"public_key": base64.b64encode(raw).decode()}
    if with_signing_keys:
        body["ceremony"] = ceremony
        body["trustee_signing_keys"] = {
            str(t): base64.b64encode(pairs[t][1]).decode() for t in pairs}
    r = client.put(url + "/key", json=body, headers=headers)
    assert r.status_code == 200, r.text
    election_id = url.rsplit("/", 1)[1]
    sealed = client.post(url + "/key/challenge", headers=headers).json()["challenge"]
    answer = ballot_crypto.open_sealed(private, base64.b64decode(sealed),
        ballot_crypto.context("challenge", election_id)).decode()
    r = client.post(url + "/key/verify", json={"answer": answer}, headers=headers)
    assert r.json()["tested"] is True
    return {"lines": lines, "ceremony": ceremony, "election_id": election_id,
            "fp": hashlib.sha256(raw).hexdigest(),
            "keys": body.get("trustee_signing_keys")}


def _sign_key(client, url, headers, k, trustee):
    line = signing.sign(k["lines"][trustee], k["election_id"], k["fp"], "key")
    return client.post(url + "/signatures",
                       json={"kind": "key", "signature": line}, headers=headers)


def _add_tested_key(client, url, headers):
    """A tested key that two trustees have signed: ready to open."""
    k = _prepare_key(client, url, headers)
    for t in (1, 2):
        assert _sign_key(client, url, headers, k, t).status_code == 200
    return k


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


def test_voting_needs_two_trustee_signatures_on_the_key(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    k = _prepare_key(client, url, headers)
    r = _open(client, url, headers)
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "election_not_ready"
    assert "sign" in r.json()["detail"]["message"]
    r = _sign_key(client, url, headers, k, 1)
    assert r.status_code == 200 and r.json()["trustees_signed"] == 1
    assert _open(client, url, headers).status_code == 409   # one is not enough
    # The same trustee again changes nothing.
    r = _sign_key(client, url, headers, k, 1)
    assert r.json()["recorded"] is False and r.json()["trustees_signed"] == 1
    assert _open(client, url, headers).status_code == 409
    assert _sign_key(client, url, headers, k, 3).json()["trustees_signed"] == 2
    assert _open(client, url, headers).status_code == 200


def test_signatures_do_not_carry_over_to_a_new_key(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    _add_tested_key(client, url, headers)
    _prepare_key(client, url, headers)   # a different key replaces it
    r = _open(client, url, headers)
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "election_not_ready"


def test_a_close_style_signature_is_not_accepted_for_the_key(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    k = _prepare_key(client, url, headers)
    wrong = signing.sign(k["lines"][1], k["election_id"], k["fp"])  # close message
    r = client.post(url + "/signatures",
                    json={"kind": "key", "signature": wrong}, headers=headers)
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "signature_rejected"


def test_a_signature_from_another_ceremony_is_rejected(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    k = _prepare_key(client, url, headers)
    other = signing.encode_private("00000000", 1, signing.new_keypair()[0])
    line = signing.sign(other, k["election_id"], k["fp"], "key")
    r = client.post(url + "/signatures",
                    json={"kind": "key", "signature": line}, headers=headers)
    assert r.status_code == 422


def test_signing_needs_trustee_keys_on_file(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    _prepare_key(client, url, headers, with_signing_keys=False)
    r = client.post(url + "/signatures", headers=headers, json={
        "kind": "key", "signature": "LU-SIG-1:ab12cd34:1:AAAAAAAAAAAA"})
    assert r.status_code == 422
    assert "signing keys" in r.json()["detail"]["message"]


def test_trustee_keys_are_validated_on_upload(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    pub = base64.b64encode(
        X25519PrivateKey.generate().public_key().public_bytes_raw()).decode()
    one = base64.b64encode(signing.new_keypair()[1]).decode()
    two = base64.b64encode(signing.new_keypair()[1]).decode()
    for body in (
        {"public_key": pub, "ceremony": "ab12cd34"},                      # half
        {"public_key": pub, "ceremony": "NOT-HEX!", "trustee_signing_keys":
         {"1": one, "2": two, "3": one}},
        {"public_key": pub, "ceremony": "ab12cd34", "trustee_signing_keys":
         {"1": one, "2": two}},                                           # two keys
        {"public_key": pub, "ceremony": "ab12cd34", "trustee_signing_keys":
         {"1": one, "2": two, "3": one}},                                 # repeated
    ):
        assert client.put(url + "/key", json=body, headers=headers).status_code == 400


def test_public_key_page_shows_what_trustees_need(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    k = _add_tested_key(client, url, headers)
    r = client.get(url + "/key")          # no login
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fingerprint"] == k["fp"]
    assert body["ceremony"] == k["ceremony"]
    assert body["trustee_signing_keys"] == k["keys"]
    assert sorted(a["trustee"] for a in body["key_attestations"]) == [1, 2]
    # Anyone can check the published signatures themselves.
    assert signing.verify([a["signature"] for a in body["key_attestations"]],
                          body["trustee_signing_keys"], body["ceremony"],
                          k["election_id"], body["fingerprint"], "key") == ["1", "2"]


def test_public_key_page_is_hidden_until_scheduled(client, db_session, make_founding_admin):
    url, headers = _setup(db_session, make_founding_admin)
    _add_tested_key(client, url, headers)
    eid = url.rsplit("/", 1)[1]
    db_session.execute(text("UPDATE elections SET status = 'nominations' WHERE id = :e"), {"e": eid})
    db_session.commit()
    assert client.get(url + "/key").status_code == 404
    assert client.get(f"/elections/{uuid.uuid4()}/key").status_code == 404
