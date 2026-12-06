"""POST /elections/{id}/vote/sealed: the phone seals, the server only stores."""
import base64
import os

from sqlalchemy import text

from app.core import ballot_crypto, ballot_format, tally
from app.core.config import settings
from tests.test_voting import _headers, _setup, _student


def _seal(ids, priv, ballot):
    pub = priv.public_key().public_bytes_raw()
    plaintext = ballot_format.pad(ballot_format.canonical(ballot), 2)
    return ballot_crypto.seal(pub, plaintext, ballot_crypto.context("ballot", ids["e"]))


def _post(client, member, ids, blob, raw=False):
    body = blob if raw else base64.b64encode(blob).decode()
    return client.post(f"/elections/{ids['e']}/vote/sealed",
                       json={"ballot": body}, headers=_headers(member))


def _ballot(ids):
    return {str(ids["p1"]): str(ids["c1"]), str(ids["p2"]): None}


def test_a_sealed_ballot_is_stored_and_counted(client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni)
    r = _post(client, _student(db_session, uni), ids, _seal(ids, priv, _ballot(ids)))
    assert r.status_code == 201, r.text
    assert r.json()["receipt"].startswith("LU-")
    blobs = [bytes(x) for x in db_session.execute(
        text("SELECT ciphertext FROM ballots WHERE election_id = :e"),
        {"e": ids["e"]}).scalars()]
    structure = {"public_key": base64.b64encode(
        priv.public_key().public_bytes_raw()).decode(), "positions": {
        str(ids["p1"]): {"required": True, "candidates": [str(ids["c1"]), str(ids["c1b"])]},
        str(ids["p2"]): {"required": False, "candidates": [str(ids["c2"])]}}}
    out = tally.tally(ids["e"], priv, blobs, structure)
    assert out["positions"][str(ids["p1"])]["candidates"][str(ids["c1"])] == 1


def test_second_sealed_vote_is_refused(client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni)
    m = _student(db_session, uni)
    blob = _seal(ids, priv, _ballot(ids))
    assert _post(client, m, ids, blob).status_code == 201
    r = _post(client, m, ids, blob)
    assert r.status_code == 409 and r.json()["detail"]["error"] == "already_voted"


def test_wrong_size_and_bad_base64_are_refused(client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni)
    m = _student(db_session, uni)
    good = _seal(ids, priv, _ballot(ids))
    for bad in (good[:-1], good + b"x", b"", os.urandom(10)):
        if not bad:
            continue
        r = _post(client, m, ids, bad)
        assert r.status_code == 422 and r.json()["detail"]["error"] == "invalid_ballot"
    assert _post(client, m, ids, "not base64!!", raw=True).status_code == 422
    # None of those used up the student's vote.
    assert _post(client, m, ids, good).status_code == 201


def test_sealed_vote_needs_an_open_election(client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni, status="scheduled")
    r = _post(client, _student(db_session, uni), ids, _seal(ids, priv, _ballot(ids)))
    assert r.status_code == 409 and r.json()["detail"]["error"] == "voting_not_open"


def test_sealed_vote_needs_login(client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni)
    r = client.post(f"/elections/{ids['e']}/vote/sealed",
                    json={"ballot": base64.b64encode(_seal(ids, priv, _ballot(ids))).decode()})
    assert r.status_code == 401


def test_garbage_of_the_right_size_is_stored_then_spoiled_at_the_count(
        client, db_session, make_university):
    uni = make_university()
    ids, priv = _setup(db_session, uni)
    size = ballot_format.sealed_size(2)
    assert _post(client, _student(db_session, uni), ids, os.urandom(size)).status_code == 201
    assert _post(client, _student(db_session, uni), ids,
                 _seal(ids, priv, _ballot(ids))).status_code == 201
    blobs = [bytes(x) for x in db_session.execute(
        text("SELECT ciphertext FROM ballots WHERE election_id = :e"),
        {"e": ids["e"]}).scalars()]
    structure = {"public_key": base64.b64encode(
        priv.public_key().public_bytes_raw()).decode(), "positions": {
        str(ids["p1"]): {"required": True, "candidates": [str(ids["c1"])]},
        str(ids["p2"]): {"required": False, "candidates": [str(ids["c2"])]}}}
    out = tally.tally(ids["e"], priv, blobs, structure)
    assert (out["ballots"], out["valid"], out["spoiled"]) == (2, 1, 1)


def test_server_sealing_can_be_switched_off(client, db_session, make_university, monkeypatch):
    uni = make_university()
    ids, _priv = _setup(db_session, uni)
    monkeypatch.setattr(settings, "LU_ALLOW_SERVER_SEALING", False)
    r = client.post(f"/elections/{ids['e']}/vote",
                    json={"choices": {str(ids["p1"]): str(ids["c1"])}},
                    headers=_headers(_student(db_session, uni)))
    assert r.status_code == 410
    assert r.json()["detail"]["error"] == "server_sealing_disabled"
