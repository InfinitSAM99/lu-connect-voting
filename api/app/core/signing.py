"""
Trustee signatures over the observer fingerprint. NEEDS INDEPENDENT
SECURITY REVIEW.

At close, each trustee reads the published observer fingerprint, checks it
against what they recorded, and signs it with their own Ed25519 key. The
count refuses to run unless at least two different trustees signed. The
signing keys are made at the ceremony, kept in the trustee's own file, and
their public halves are written to public.json.

Standalone on purpose (cryptography only), like key_split.
"""
import base64
import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

KEY_PREFIX = "LU-SIGN-1"   # a trustee's private signing key line
SIG_PREFIX = "LU-SIG-1"    # a signature line
NEEDED = 2


class SignatureError(ValueError):
    pass


def message(election_id, fingerprint: str, kind: str = "close") -> bytes:
    """What is signed. Binds the election, the exact fingerprint and what
    kind of signature it is, so a signature over the election key can never
    pass as one over the observer fingerprint. "close" keeps the original
    message, so earlier signatures stay valid."""
    tag = "lu-trustee-sign-v1" if kind == "close" else f"lu-trustee-sign-{kind}-v1"
    return f"{tag}\n{election_id}\n{fingerprint}".encode()


def _check(*parts: str) -> str:
    return hashlib.sha256(":".join(parts).encode()).hexdigest()[:8]


def new_keypair() -> tuple[bytes, bytes]:
    """Returns (private seed, public key), both 32 raw bytes."""
    seed = secrets.token_bytes(32)
    pub = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw()
    return seed, pub


def encode_private(set_id: str, trustee: int, seed: bytes) -> str:
    body = base64.urlsafe_b64encode(seed).decode()
    return f"{KEY_PREFIX}:{set_id}:{trustee}:{body}:{_check(set_id, str(trustee), body)}"


def _parse(line: str, prefix: str, fields: int) -> list[str]:
    parts = line.strip().split(":")
    if len(parts) != fields or parts[0] != prefix:
        raise SignatureError("not a signing line")
    return parts


def sign(private_line: str, election_id, fingerprint: str,
         kind: str = "close") -> str:
    """Returns a signature line for this trustee."""
    _, set_id, trustee, body, check = _parse(private_line, KEY_PREFIX, 5)
    if not hmac.compare_digest(check, _check(set_id, trustee, body)):
        raise SignatureError("signing key is damaged (checksum does not match)")
    try:
        seed = base64.urlsafe_b64decode(body.encode())
        key = Ed25519PrivateKey.from_private_bytes(seed)
    except ValueError:
        raise SignatureError("signing key is damaged")
    sig = key.sign(message(election_id, fingerprint, kind))
    sig_b64 = base64.urlsafe_b64encode(sig).decode()
    return f"{SIG_PREFIX}:{set_id}:{trustee}:{sig_b64}"


def verify_line(line: str, public_keys: dict[str, str], set_id: str,
                election_id, fingerprint: str, kind: str = "close") -> str:
    """Check ONE signature line. Returns the trustee number as a string, or
    raises SignatureError."""
    _, sig_set, trustee, body = _parse(line, SIG_PREFIX, 4)
    if sig_set != set_id:
        raise SignatureError("a signature is from a different ceremony")
    if trustee not in public_keys:
        raise SignatureError(f"unknown trustee {trustee!r}")
    try:
        pub = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(public_keys[trustee]))
        pub.verify(base64.urlsafe_b64decode(body.encode()),
                   message(election_id, fingerprint, kind))
    except (InvalidSignature, ValueError):
        raise SignatureError(
            f"signature of trustee {trustee} does not match this "
            "election and fingerprint")
    return trustee


def verify(signature_lines: list[str], public_keys: dict[str, str],
           set_id: str, election_id, fingerprint: str,
           kind: str = "close") -> list[str]:
    """
    public_keys: {"1": base64 public key, ...} from public.json.
    Returns the sorted trustee numbers whose signatures are valid. Raises
    SignatureError if ANY signature is bad (a bad one means tampering or a
    mistake, so stop), or if fewer than NEEDED different trustees signed.
    """
    good: set[str] = set()
    for line in signature_lines:
        good.add(verify_line(line, public_keys, set_id, election_id,
                             fingerprint, kind))
    if len(good) < NEEDED:
        raise SignatureError(
            f"need signatures from {NEEDED} different trustees, got {len(good)}")
    return sorted(good)
