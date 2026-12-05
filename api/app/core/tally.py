"""
Counting for a closed election. NEEDS INDEPENDENT SECURITY REVIEW.

Opens ballots in random order and returns totals only. Standalone apart
from ballot_crypto, so it can run on the ceremony machine.
"""
import base64
import hashlib
import json
import secrets
from collections import Counter

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.core import ballot_crypto


class TallyError(Exception):
    pass


def observer_fingerprint(election_id, ciphertexts: list[bytes]) -> str:
    """Same algorithm as ballot_audit_service.compute_fingerprint (lu-observer-v1)."""
    leaves = sorted(hashlib.sha256(c).hexdigest() for c in ciphertexts)
    data = "lu-observer-v1\n{}\n{}\n{}".format(
        election_id, len(leaves), "\n".join(leaves)
    )
    return hashlib.sha256(data.encode()).hexdigest()


def unpad(plaintext: bytes) -> bytes:
    """Reverse ballot_service._pad: 4-byte length, payload, zero padding."""
    if len(plaintext) < 4:
        raise TallyError("ballot is too short")
    n = int.from_bytes(plaintext[:4], "big")
    if 4 + n > len(plaintext) or any(plaintext[4 + n:]):
        raise TallyError("ballot padding is wrong")
    return plaintext[4:4 + n]


def read_ballots(lines) -> list[bytes]:
    out = []
    for line in lines:
        line = line.strip()
        if line:
            out.append(base64.b64decode(line, validate=True))
    return out


def tally(election_id, private_key: X25519PrivateKey,
          ciphertexts: list[bytes]) -> dict:
    """Totals per position. Raises TallyError if any ballot is bad."""
    order = list(ciphertexts)
    secrets.SystemRandom().shuffle(order)
    aad = ballot_crypto.context("ballot", election_id)
    counts: dict[str, Counter] = {}
    skipped: Counter = Counter()
    bad = 0
    for blob in order:
        try:
            ballot = json.loads(unpad(ballot_crypto.open_sealed(private_key, blob, aad)))
            if not isinstance(ballot, dict):
                raise TallyError("ballot is not a map")
            for pos, pick in ballot.items():
                if pick is None:
                    skipped[pos] += 1
                elif isinstance(pick, str):
                    counts.setdefault(pos, Counter())[pick] += 1
                else:
                    raise TallyError("ballot has a bad choice")
                counts.setdefault(pos, Counter())
        except Exception:
            bad += 1
    if bad:
        # Never say which ballot, only how many.
        raise TallyError(f"{bad} of {len(order)} ballots could not be opened")
    return {
        "election_id": str(election_id),
        "ballots": len(order),
        "positions": {
            pos: {"candidates": dict(sorted(c.items())), "skipped": skipped[pos]}
            for pos, c in sorted(counts.items())
        },
    }
