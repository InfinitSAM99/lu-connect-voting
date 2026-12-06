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


def result_digest(result: dict) -> str:
    """What trustees sign for a result: sha256 of its canonical JSON."""
    data = json.dumps(result, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _positions(structure: dict) -> dict[str, tuple[bool, frozenset]]:
    try:
        return {
            str(pid): (bool(info["required"]), frozenset(map(str, info["candidates"])))
            for pid, info in structure["positions"].items()
        }
    except (KeyError, TypeError, AttributeError):
        raise TallyError("structure file is not valid")


def _check_ballot(ballot, positions) -> None:
    """Whole-ballot rule: every position present, each pick null (only if the
    position is optional) or an approved candidate of that position."""
    if not isinstance(ballot, dict) or set(ballot) != set(positions):
        raise TallyError("ballot does not match the election")
    for pid, pick in ballot.items():
        required, candidates = positions[pid]
        if pick is None:
            if required:
                raise TallyError("required position left empty")
        elif not isinstance(pick, str) or pick not in candidates:
            raise TallyError("not a candidate of this position")


def tally(election_id, private_key: X25519PrivateKey,
          ciphertexts: list[bytes], structure: dict) -> dict:
    """
    Totals per position. Phones seal their own ballots, so a ballot may be
    garbage or name someone who is not a candidate: such a ballot is SPOILED
    (counted as spoiled, never counted for anyone, never identified). A wrong
    key is still fatal: the key must match the election's public key.
    structure: {"public_key": b64, "positions": {pid: {"required": bool,
    "candidates": [candidate ids]}}} from export_ballots.py.
    """
    positions = _positions(structure)
    mine = base64.b64encode(private_key.public_key().public_bytes_raw()).decode()
    if mine != structure.get("public_key"):
        raise TallyError("key does not match the election key")
    order = list(ciphertexts)
    secrets.SystemRandom().shuffle(order)
    aad = ballot_crypto.context("ballot", election_id)
    counts = {pid: Counter({c: 0 for c in cands})
              for pid, (_, cands) in positions.items()}
    skipped: Counter = Counter()
    valid = spoiled = 0
    for blob in order:
        try:
            ballot = json.loads(unpad(ballot_crypto.open_sealed(private_key, blob, aad)))
            _check_ballot(ballot, positions)
        except Exception:
            spoiled += 1
            continue
        valid += 1
        for pid, pick in ballot.items():
            if pick is None:
                skipped[pid] += 1
            else:
                counts[pid][pick] += 1
    return {
        "election_id": str(election_id),
        "ballots": len(order),
        "valid": valid,
        "spoiled": spoiled,
        "positions": {
            pid: {"candidates": dict(sorted(c.items())), "skipped": skipped[pid]}
            for pid, c in sorted(counts.items())
        },
    }
