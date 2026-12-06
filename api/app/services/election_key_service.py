"""
Election public keys. The private key never reaches the server.
"""
import base64
import hashlib
import hmac
import re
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
    return {
        "fingerprint": key.fingerprint,
        "tested": key.tested_at is not None,
        "trustee_signing_keys_on_file": key.trustee_signing_keys is not None,
    }


_CEREMONY = re.compile(r"^[0-9a-f]{8}$")


def _check_signing_keys(ceremony, keys):
    """Both or neither. Exactly trustees 1, 2 and 3, each a different
    32-byte key, so one person cannot stand in for several trustees."""
    if ceremony is None and keys is None:
        return None, None
    if not ceremony or not keys:
        raise es.ElectionError("Send ceremony and trustee_signing_keys together.")
    if not _CEREMONY.match(ceremony):
        raise es.ElectionError("ceremony must be 8 lowercase hex characters.")
    if set(keys) != {"1", "2", "3"}:
        raise es.ElectionError("trustee_signing_keys must be exactly 1, 2 and 3.")
    clean = {}
    for trustee, value in keys.items():
        try:
            raw = base64.b64decode(value, validate=True)
        except (ValueError, TypeError):
            raise es.ElectionError("trustee signing keys must be base64.")
        if len(raw) != 32:
            raise es.ElectionError("trustee signing keys must be 32 bytes.")
        clean[trustee] = base64.b64encode(raw).decode()
    if len(set(clean.values())) != 3:
        raise es.ElectionError("the three trustee signing keys must differ.")
    return ceremony, clean


def upload_key(session, *, election_id, university_id, public_key,
               ceremony=None, trustee_signing_keys=None):
    _editable(session, election_id, university_id)
    ceremony, trustee_signing_keys = _check_signing_keys(
        ceremony, trustee_signing_keys)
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
    key.ceremony = ceremony
    key.trustee_signing_keys = trustee_signing_keys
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
