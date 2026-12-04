"""
Election public keys. The private key never reaches the server.
"""
import base64
import hashlib
import hmac
import secrets

from sqlalchemy import func

from app.core import ballot_crypto
from app.models.voting import ElectionKey
from app.services import election_service as es


def _editable(session, election_id, university_id):
    election = es._load_election(session, election_id=election_id, university_id=university_id)
    if election.status not in ("draft", "nominations", "scheduled"):
        raise es.ElectionLocked("The election key is locked.")


def _info(key):
    return {"fingerprint": key.fingerprint, "tested": key.tested_at is not None}


def upload_key(session, *, election_id, university_id, public_key):
    _editable(session, election_id, university_id)
    try:
        raw = base64.b64decode(public_key, validate=True)
    except ValueError:
        raise es.ElectionError("public_key must be base64.")
    if len(raw) != 32:
        raise es.ElectionError("public_key must be a 32-byte X25519 key.")
    key = session.get(ElectionKey, election_id)
    if key is None:
        key = ElectionKey(election_id=election_id)
        session.add(key)
    key.public_key = public_key
    key.fingerprint = hashlib.sha256(raw).hexdigest()
    key.tested_at = None
    key.test_hash = None
    session.flush()
    return _info(key)


def _existing(session, election_id, university_id):
    _editable(session, election_id, university_id)
    key = session.get(ElectionKey, election_id)
    if key is None:
        raise es.ElectionError("Upload a key first.")
    return key


def new_challenge(session, *, election_id, university_id):
    key = _existing(session, election_id, university_id)
    message = secrets.token_hex(16)
    key.test_hash = hashlib.sha256(message.encode()).hexdigest()
    sealed = ballot_crypto.seal(base64.b64decode(key.public_key), message.encode(),
                                ballot_crypto.context("challenge", election_id))
    session.flush()
    return {"challenge": base64.b64encode(sealed).decode()}


def verify_challenge(session, *, election_id, university_id, answer):
    key = _existing(session, election_id, university_id)
    given = hashlib.sha256(answer.strip().encode()).hexdigest()
    if key.test_hash is None or not hmac.compare_digest(given, key.test_hash):
        raise es.ElectionError("Wrong answer.")
    key.tested_at = func.now()
    key.test_hash = None
    session.flush()
    session.refresh(key)
    return _info(key)
