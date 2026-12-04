"""
Cryptographic utilities for LU-CONNECT-VOTING.

Single audit point for every cryptographic operation in the platform.
Nothing else in the codebase should import `argon2`, `jwt`, or `secrets`
directly — everything goes through this module so the cryptographic
surface is small, auditable, and consistent.

Functions in this module fall into four categories:

1. Argon2id hashing (used for: OTP codes, refresh tokens, national IDs)
2. Random token / code generation (cryptographically secure, no `random`)
3. JWT signing / verification (RS256, asymmetric)
4. Small helpers (constant-time comparison — though Argon2's verify
   is already constant-time for the hash check itself)
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from argon2.low_level import Type

from app.core.config import settings


# ======================================================================
# Argon2id hasher
#
# Parameters chosen conservatively per the OWASP Password Storage
# Cheat Sheet for Argon2id (as of 2024):
#   - memory_cost = 19456 KiB (19 MiB)
#   - time_cost   = 2 iterations
#   - parallelism = 1 thread
#
# These are suitable for interactive use (login flows) on modest server
# hardware, including a small Render instance. They are NOT tuned for
# GPU-rich attackers; if the platform later stores high-value targets
# (e.g. trustee private keys), those should use dedicated KMS, not this
# module.
# ======================================================================

_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=19456,     # 19 MiB in KiB
    parallelism=1,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def hash_secret(plaintext: str) -> str:
    """
    One-way hash of any secret (OTP code, refresh token, national ID).

    Returns a single string containing the algorithm, parameters, salt,
    and hash — Argon2's standard PHC string format, e.g.:
        $argon2id$v=19$m=19456,t=2,p=1$<salt>$<hash>

    The full string must be stored as-is. Never store the plaintext.
    """
    if not isinstance(plaintext, str):
        raise TypeError("hash_secret requires a str")
    if plaintext == "":
        raise ValueError("hash_secret requires a non-empty string")
    return _hasher.hash(plaintext)


def verify_secret(plaintext: str, stored_hash: str) -> bool:
    """
    Constant-time verification of a plaintext secret against a stored hash.

    Returns True if they match, False otherwise. Never raises on a
    mismatch — raises only on malformed input (which indicates a
    programming error, not a wrong password).
    """
    if not isinstance(plaintext, str) or not isinstance(stored_hash, str):
        return False
    try:
        return _hasher.verify(stored_hash, plaintext)
    except (VerifyMismatchError, InvalidHashError):
        return False


def require_id_hash_secret() -> str:
    secret = settings.LU_ID_HASH_SECRET
    if len(secret) < 32:
        raise RuntimeError("LU_ID_HASH_SECRET is not set (32+ characters).")
    return secret


def hash_id_number(id_number: str, university_id: object) -> str:
    """
    Deterministic keyed hash, so duplicate ID numbers can be detected.
    Scoped per university. Spaces and letter case are ignored.
    """
    normalised = "".join(id_number.split()).upper()
    if not normalised:
        raise ValueError("ID number is empty.")
    digest = hmac.new(
        require_id_hash_secret().encode(),
        f"{university_id}:{normalised}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"hmac-sha256${digest}"


def needs_rehash(stored_hash: str) -> bool:
    """
    True if the hash was produced with outdated parameters and should be
    upgraded on next successful login. Used as a forward-compat hook when
    we raise Argon2 parameters in a future milestone.
    """
    try:
        return _hasher.check_needs_rehash(stored_hash)
    except InvalidHashError:
        return True


# ======================================================================
# Random token / code generation
#
# Everything here uses `secrets`, which is backed by the OS CSPRNG.
# Never use `random` for anything security-relevant.
# ======================================================================

# Alphabet excludes ambiguous characters (0, O, 1, I, l) to reduce
# transcription errors when users type codes from email.
_OTP_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def generate_otp_code() -> tuple[str, str]:
    """
    Generate a one-time code.

    Returns (plaintext, display_form):
      - plaintext     — the raw code (no dashes), what gets hashed.
      - display_form  — the prefixed, dash-separated version shown to
                        the user, e.g. "LU-A1B2-C3D4".

    The plaintext is hashed with hash_secret() before storage.
    The display form is what gets sent by email.

    Length: 8 characters from a 31-symbol alphabet = ~39.6 bits of
    entropy. With a 10-minute expiry and single-use semantics, this is
    comfortably above the threshold where online brute-force is a threat.
    """
    raw = "".join(secrets.choice(_OTP_ALPHABET) for _ in range(8))
    display = f"{settings.LU_OTP_PREFIX}{raw[:4]}-{raw[4:]}"
    return raw, display


def generate_refresh_token(session_id) -> tuple[str, str]:
    """
    Generate a refresh token bound to its session row.

    Format: lu_rt_<32 hex chars of session id>_<43-char secret>.
    The id lets refresh load ONE row and do ONE Argon2 check.
    The id is not secret; the part after it is.

    Returns (raw_secret, prefixed_token). The prefixed form is what
    the client holds and what gets hashed for storage.
    """
    raw = secrets.token_urlsafe(32)
    return raw, f"lu_rt_{session_id.hex}_{raw}"


def parse_refresh_token(token: str):
    """
    Split a prefixed refresh token into (session_id, secret).
    Returns None for anything malformed. Never raises.
    """
    import uuid as _uuid

    if not isinstance(token, str) or not token.startswith("lu_rt_"):
        return None
    body = token[len("lu_rt_"):]
    if len(body) < 34 or body[32] != "_":
        return None
    try:
        return _uuid.UUID(hex=body[:32]), body[33:]
    except ValueError:
        return None


def generate_university_api_key() -> tuple[str, str]:
    """
    Generate a complex integration API key for external university systems.
    
    Returns (plaintext, hash):
      - plaintext: "infinit_live_sk_" + 64 hex characters
      - hash: Argon2id hash of the plaintext
    
    The plaintext is shown to the admin ONCE. Only the hash is stored.
    """
    # 32 bytes of entropy = 64 hex characters. Impossible to brute-force.
    random_part = secrets.token_hex(32)
    plaintext = f"infinit_live_sk_{random_part}"
    return plaintext, hash_secret(plaintext)


def generate_activation_token() -> tuple[str, str]:
    """
    Generate a token for a student to activate their account via email link.
    
    Returns (plaintext, hash):
      - plaintext: "lu_activate_" + 32 URL-safe characters
      - hash: Argon2id hash of the plaintext
    
    This token is included in the activation email. The student clicks the
    link, and the frontend sends the token back to the backend to activate.
    """
    random_part = secrets.token_urlsafe(32)
    plaintext = f"lu_activate_{random_part}"
    return plaintext, hash_secret(plaintext)


def generate_secure_token(num_bytes: int = 32) -> str:
    """
    Generic secure random token (base64url). Used for any purpose that
    doesn't fit the two specialised generators above (future features:
    password reset, email verification, etc.).
    """
    return secrets.token_urlsafe(num_bytes)


# ======================================================================
# JWT — RS256 asymmetric signing
#
# The private key signs. The public key verifies. Tokens carry iss and
# aud claims; verification enforces both. Audience distinguishes admin
# tokens from (future) student and owner tokens.
# ======================================================================

_PEM_NEWLINE_RE = re.compile(r"\\n")


def _normalise_pem(pem: str) -> str:
    """
    Convert literal "\\n" sequences back to real newlines.

    Environment variables in Render, .env files, and most CI systems
    cannot hold real newlines, so PEM keys are stored with escaped
    backslash-n. This helper normalises either form to real newlines
    so PyJWT/cryptography can parse them.
    """
    return _PEM_NEWLINE_RE.sub("\n", pem)


def _load_private_key() -> str:
    raw = settings.LU_JWT_PRIVATE_KEY_PEM
    if not raw:
        raise RuntimeError(
            "LU_JWT_PRIVATE_KEY_PEM is not set. "
            "Cannot sign tokens until the RS256 private key is configured."
        )
    return _normalise_pem(raw)


def _load_public_key() -> str:
    raw = settings.LU_JWT_PUBLIC_KEY_PEM
    if not raw:
        raise RuntimeError(
            "LU_JWT_PUBLIC_KEY_PEM is not set. "
            "Cannot verify tokens until the RS256 public key is configured."
        )
    return _normalise_pem(raw)


def sign_access_token(
    *,
    member_id: str,
    university_id: str,
    role: str,
    is_founding_admin: bool,
    session_id: str | None = None,
) -> str:
    """
    Sign an RS256 access token for an authenticated admin.

    Claims:
      - iss: settings.LU_JWT_ISSUER           ("lu-infinit")
      - aud: settings.LU_JWT_AUDIENCE_ADMIN   ("lu-connect-voting-admin")
      - sub: member_id (UUID string)
      - iat: issued-at (UTC)
      - exp: now + LU_JWT_ACCESS_TTL_MINUTES
      - jti: unique token ID (for future revocation-list support)
      - Custom claims:
          university_id       — scopes every subsequent query
          role                — "admin" (students use a different aud)
          is_founding_admin   — gates privileged admin actions
    """
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "iss": settings.LU_JWT_ISSUER,
        "aud": settings.LU_JWT_AUDIENCE_ADMIN,
        "sub": member_id,
        "iat": now,
        "exp": now + timedelta(minutes=settings.LU_JWT_ACCESS_TTL_MINUTES),
        "jti": generate_secure_token(16),
        "university_id": university_id,
        "role": role,
        "is_founding_admin": is_founding_admin,
    }
    if session_id:
        payload["sid"] = session_id
    return jwt.encode(
        payload,
        _load_private_key(),
        algorithm=settings.LU_JWT_ALGORITHM,
    )


def verify_access_token(token: str) -> dict[str, Any]:
    """
    Verify and decode an RS256 access token for the admin audience.

    Raises jwt.PyJWTError subclasses on any failure:
      - ExpiredSignatureError   — token past exp
      - InvalidAudienceError    — wrong audience
      - InvalidIssuerError      — wrong issuer
      - InvalidSignatureError   — signed with a different key (or tampered)

    Callers should catch jwt.PyJWTError broadly and translate to 401.
    """
    return jwt.decode(
        token,
        _load_public_key(),
        algorithms=[settings.LU_JWT_ALGORITHM],
        audience=settings.LU_JWT_AUDIENCE_ADMIN,
        issuer=settings.LU_JWT_ISSUER,
        options={
            "require": ["exp", "iat", "sub", "iss", "aud"],
        },
    )
