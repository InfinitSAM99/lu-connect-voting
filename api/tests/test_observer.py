"""Receipt check and observer report."""
import hashlib
import uuid

from sqlalchemy import text

from tests.test_voting import _setup, _student, _vote


def _status(db_session, ids, status):
    # Test shortcut: skip the early-stop trigger within one transaction.
    toggle = "ALTER TABLE elections {} TRIGGER trg_elections_no_early_stop"
    db_session.execute(text(toggle.format("DISABLE")))
    db_session.execute(text("UPDATE elections SET status=:s WHERE id=:e"),
                       {"s": status, "e": ids["e"]})
    db_session.execute(text(toggle.format("ENABLE")))
    db_session.commit()


def _expected(election_id, db_session):
    blobs = db_session.execute(text("SELECT ciphertext FROM ballots")).scalars().all()
    leaves = sorted(hashlib.sha256(bytes(b)).hexdigest() for b in blobs)
    data = "lu-observer-v1\n%s\n%d\n%s" % (election_id, len(leaves), "\n".join(leaves))
    return hashlib.sha256(data.encode()).hexdigest(), leaves


def test_observer_blocked_during_voting(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    r = client.get(f"/elections/{ids['e']}/observer")
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "observer_data_not_available"


def test_observer_blocked_when_archived_early(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)  # ends in the future
    _status(db_session, ids, "archived")
    assert client.get(f"/elections/{ids['e']}/observer").status_code == 409


def test_observer_report_after_close(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    for _i in range(2):
        assert _vote(client, _student(db_session, uni), ids, {"p1": "c1"}).status_code == 201
    _status(db_session, ids, "closed")
    r = client.get(f"/elections/{ids['e']}/observer")
    assert r.status_code == 200, r.text
    body = r.json()
    fp, leaves = _expected(ids["e"], db_session)
    assert body["fingerprint"] == fp
    assert body["ballot_hashes"] == leaves
    assert body["ballot_count"] == body["participation_count"] == 2
    assert body["counts_match"] is True
    assert client.get(f"/elections/{ids['e']}/observer").json()["fingerprint"] == fp
    assert "choices" not in r.text and "member" not in r.text


def test_fingerprint_changes_when_a_ballot_is_added(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    _status(db_session, ids, "closed")
    one = client.get(f"/elections/{ids['e']}/observer").json()["fingerprint"]
    db_session.execute(text(
        "INSERT INTO ballots (id, election_id, ciphertext, receipt_hash) "
        "VALUES (gen_random_uuid(), :e, :c, :h)"),
        {"e": ids["e"], "c": b"x" * 100, "h": "a" * 64})
    db_session.commit()
    two = client.get(f"/elections/{ids['e']}/observer").json()
    assert two["fingerprint"] != one
    assert two["counts_match"] is False


def test_receipt_check(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = _vote(client, _student(db_session, uni), ids, {"p1": "c1"})
    receipt = r.json()["receipt"]
    url = f"/elections/{ids['e']}/receipts/check"
    assert client.post(url, json={"receipt": receipt}).json() == {"found": True}
    assert client.post(url, json={"receipt": "LU-" + "z" * 22}).json() == {"found": False}


def test_receipt_not_valid_in_other_election(client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    ids2, _ = _setup(db_session, uni)
    receipt = _vote(client, _student(db_session, uni), ids, {"p1": "c1"}).json()["receipt"]
    r = client.post(f"/elections/{ids2['e']}/receipts/check", json={"receipt": receipt})
    assert r.json() == {"found": False}


def test_unknown_election_is_404(client):
    u = uuid.uuid4()
    assert client.get(f"/elections/{u}/observer").status_code == 404
    assert client.post(f"/elections/{u}/receipts/check",
                       json={"receipt": "LU-12345678"}).status_code == 404
