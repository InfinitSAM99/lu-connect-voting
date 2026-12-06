"""Tally result: submit, trustees sign, certify, publish."""
import base64
import copy
import os

import pytest
from sqlalchemy import text

from app.core import ballot_format, signing, tally
from tests.test_observer import _status
from tests.test_sealed_vote import _ballot, _post as _vote_sealed, _seal
from tests.test_trustee_signatures import _admin_headers, _trustee_keys
from tests.test_voting import _setup, _student


def _closed(client, db_session, make_founding_admin):
    """Three ballots (two real, one garbage), closed, result counted."""
    uni, admin_id = make_founding_admin()
    headers = _admin_headers(uni, admin_id)
    ids, priv = _setup(db_session, uni)
    ceremony, lines, keys = _trustee_keys(db_session, ids["e"])
    second = {str(ids["p1"]): str(ids["c1b"]), str(ids["p2"]): str(ids["c2"])}
    for blob in (_seal(ids, priv, _ballot(ids)), _seal(ids, priv, second),
                 os.urandom(ballot_format.sealed_size(2))):
        r = _vote_sealed(client, _student(db_session, uni), ids, blob)
        assert r.status_code == 201, r.text
    _status(db_session, ids, "closed")
    fp = client.get(f"/elections/{ids['e']}/observer").json()["fingerprint"]
    blobs = [bytes(x) for x in db_session.execute(
        text("SELECT ciphertext FROM ballots WHERE election_id = :e"),
        {"e": ids["e"]}).scalars()]
    structure = {
        "public_key": base64.b64encode(priv.public_key().public_bytes_raw()).decode(),
        "positions": {
            str(ids["p1"]): {"required": True,
                             "candidates": [str(ids["c1"]), str(ids["c1b"])]},
            str(ids["p2"]): {"required": False, "candidates": [str(ids["c2"])]},
        },
    }
    result = tally.tally(ids["e"], priv, blobs, structure)
    result["observer_fingerprint"] = fp
    return {"ids": ids, "eid": str(ids["e"]), "headers": headers, "lines": lines,
            "ceremony": ceremony, "keys": keys, "result": result}


def _submit(client, c, result=None):
    return client.post(f"/elections/{c['eid']}/results", headers=c["headers"],
                       json={"result": c["result"] if result is None else result})


def _sign_result(client, c, trustee, digest, kind="result"):
    line = signing.sign(c["lines"][trustee], c["eid"], digest, kind)
    return client.post(f"/elections/{c['eid']}/signatures", headers=c["headers"],
                       json={"kind": "result", "signature": line, "subject": digest})


def _certify(client, c):
    return client.patch(f"/elections/{c['eid']}/status", headers=c["headers"],
                        json={"status": "certified"})


def test_the_whole_road_to_a_published_result(client, db_session, make_founding_admin):
    c = _closed(client, db_session, make_founding_admin)
    p1, p2 = str(c["ids"]["p1"]), str(c["ids"]["p2"])
    assert (c["result"]["ballots"], c["result"]["valid"], c["result"]["spoiled"]) == (3, 2, 1)

    # Nothing is public before certification.
    assert client.get(f"/elections/{c['eid']}/results").status_code == 404

    r = _submit(client, c)
    assert r.status_code == 200, r.text
    digest = r.json()["digest"]
    assert r.json()["recorded"] is True
    assert digest == tally.result_digest(c["result"])
    assert _submit(client, c).json()["recorded"] is False     # same result again

    # Not certifiable until two trustees have signed the digest.
    r = _certify(client, c)
    assert r.status_code == 409 and r.json()["detail"]["error"] == "election_not_ready"
    assert _sign_result(client, c, 1, digest).json()["trustees_signed"] == 1
    assert _certify(client, c).status_code == 409
    assert _sign_result(client, c, 3, digest).json()["trustees_signed"] == 2
    assert _certify(client, c).status_code == 200

    body = client.get(f"/elections/{c['eid']}/results").json()
    assert body["digest"] == digest
    assert body["result"] == c["result"]
    assert tally.result_digest(body["result"]) == body["digest"]
    assert [p["title"] for p in body["positions"]] == ["President", "Treasurer"]
    assert sorted(s["trustee"] for s in body["signatures"]) == [1, 3]
    assert signing.verify([s["signature"] for s in body["signatures"]],
                          body["trustee_signing_keys"], body["ceremony"],
                          c["eid"], body["digest"], "result") == ["1", "3"]
    assert body["result"]["positions"][p1]["candidates"][str(c["ids"]["c1"])] == 1
    assert body["result"]["positions"][p2]["skipped"] == 1


def _tampered(result, how):
    r = copy.deepcopy(result)
    p1 = next(iter(r["positions"]))
    cands = r["positions"][p1]["candidates"]
    first = next(iter(cands))
    if how == "fingerprint":
        r["observer_fingerprint"] = "0" * 64
    elif how == "more_ballots":
        r["ballots"] += 1
    elif how == "valid_plus_spoiled":
        r["valid"] += 1
    elif how == "extra_field":
        r["note"] = "hello"
    elif how == "other_election":
        r["election_id"] = "00000000-0000-4000-8000-000000000000"
    elif how == "candidate_missing":
        del cands[first]
    elif how == "totals_do_not_add":
        cands[first] += 1
    elif how == "negative":
        cands[first] = -1
    elif how == "not_a_number":
        cands[first] = "1"
    elif how == "unknown_position":
        r["positions"]["00000000-0000-4000-8000-000000000001"] = {"candidates": {}, "skipped": 0}
    return r


@pytest.mark.parametrize("how", [
    "fingerprint", "more_ballots", "valid_plus_spoiled", "extra_field",
    "other_election", "candidate_missing", "totals_do_not_add", "negative",
    "not_a_number", "unknown_position"])
def test_a_result_that_does_not_fit_is_rejected(
        how, client, db_session, make_founding_admin):
    c = _closed(client, db_session, make_founding_admin)
    r = _submit(client, c, _tampered(c["result"], how))
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "result_rejected"
    n = db_session.execute(text("SELECT count(*) FROM election_results")).scalar_one()
    assert n == 0


def test_results_are_accepted_only_while_closed(client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    ids, _priv = _setup(db_session, uni)          # still voting
    r = client.post(f"/elections/{ids['e']}/results",
                    headers=_admin_headers(uni, admin_id), json={"result": {}})
    assert r.status_code == 409 and r.json()["detail"]["error"] == "election_locked"


def test_signing_needs_a_submitted_digest(client, db_session, make_founding_admin):
    c = _closed(client, db_session, make_founding_admin)
    r = _sign_result(client, c, 1, "ab" * 32)       # never submitted
    assert r.status_code == 422 and r.json()["detail"]["error"] == "signature_rejected"
    line = signing.sign(c["lines"][1], c["eid"], "ab" * 32, "result")
    r = client.post(f"/elections/{c['eid']}/signatures", headers=c["headers"],
                    json={"kind": "result", "signature": line})   # no subject
    assert r.status_code == 422


def test_a_signature_of_another_kind_does_not_sign_a_result(
        client, db_session, make_founding_admin):
    c = _closed(client, db_session, make_founding_admin)
    digest = _submit(client, c).json()["digest"]
    r = _sign_result(client, c, 1, digest, kind="close")   # wrong message kind
    assert r.status_code == 422 and r.json()["detail"]["error"] == "signature_rejected"
    assert _certify(client, c).status_code == 409


def test_signatures_on_two_different_results_do_not_add_up(
        client, db_session, make_founding_admin):
    c = _closed(client, db_session, make_founding_admin)
    first = _submit(client, c).json()["digest"]
    other = copy.deepcopy(c["result"])
    p2 = list(other["positions"])[1]
    other["positions"][p2]["skipped"] = 1                  # same totals, new object
    other["positions"][p2]["candidates"] = dict(other["positions"][p2]["candidates"])
    # A second, different but consistent result: swap who got the p1 votes.
    p1 = list(other["positions"])[0]
    a, b = list(other["positions"][p1]["candidates"])
    other["positions"][p1]["candidates"][a], other["positions"][p1]["candidates"][b] = (
        other["positions"][p1]["candidates"][b], other["positions"][p1]["candidates"][a])
    second = _submit(client, c, other).json()["digest"]
    if second == first:
        pytest.skip("swap produced the same result")
    assert _sign_result(client, c, 1, first).status_code == 200
    assert _sign_result(client, c, 2, second).status_code == 200
    assert _certify(client, c).status_code == 409           # 1 + 1, not 2 on one digest


def test_archived_without_a_signed_result_publishes_nothing(
        client, db_session, make_founding_admin):
    c = _closed(client, db_session, make_founding_admin)
    _submit(client, c)
    r = client.patch(f"/elections/{c['eid']}/status", headers=c["headers"],
                     json={"status": "archived"})
    assert r.status_code == 200
    assert client.get(f"/elections/{c['eid']}/results").status_code == 404
