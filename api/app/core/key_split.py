"""
2-of-3 key splitting, pair method. NEEDS INDEPENDENT SECURITY REVIEW.

For each pair of trustees a fresh random pad is drawn. One trustee of the
pair gets the pad, the other gets secret XOR pad. Either piece alone is
uniformly random and reveals nothing; the two together give the secret.
Every trustee is in two pairs, so holds two pieces, and any two trustees
share exactly one pair.

Standalone on purpose (standard library only): it runs on the ceremony
machine without the rest of the app.
"""
import base64
import hashlib
import hmac
import secrets

PAIRS = ((1, 2), (1, 3), (2, 3))
PREFIX = "LU-SHARE-1"


class ShareError(ValueError):
    pass


def _check(set_id: str, pair: str, half: str, data: bytes) -> str:
    return hashlib.sha256(f"{set_id}:{pair}:{half}:".encode() + data).hexdigest()[:8]


def _encode(set_id: str, pair: str, half: str, data: bytes) -> str:
    body = base64.urlsafe_b64encode(data).decode()
    return f"{PREFIX}:{set_id}:{pair}:{half}:{body}:{_check(set_id, pair, half, data)}"


def split(secret: bytes) -> tuple[str, dict[int, list[str]]]:
    """Returns (set id, {trustee number: [two share strings]})."""
    if not secret:
        raise ShareError("secret is empty")
    set_id = secrets.token_hex(4)
    out: dict[int, list[str]] = {1: [], 2: [], 3: []}
    for x, y in PAIRS:
        pad = secrets.token_bytes(len(secret))
        other = bytes(s ^ p for s, p in zip(secret, pad))
        pair = f"{x}{y}"
        out[x].append(_encode(set_id, pair, "a", pad))
        out[y].append(_encode(set_id, pair, "b", other))
    return set_id, out


def parse(share: str) -> tuple[str, str, str, bytes]:
    """Returns (set id, pair, half, data). Raises ShareError if damaged."""
    parts = share.strip().split(":")
    if len(parts) != 6 or parts[0] != PREFIX:
        raise ShareError("not a share")
    _, set_id, pair, half, body, check = parts
    if pair not in {f"{x}{y}" for x, y in PAIRS} or half not in ("a", "b"):
        raise ShareError("share has an unknown pair or half")
    try:
        data = base64.urlsafe_b64decode(body.encode())
    except ValueError:
        raise ShareError("share is damaged")
    if not hmac.compare_digest(check, _check(set_id, pair, half, data)):
        raise ShareError("share is damaged (checksum does not match)")
    return set_id, pair, half, data


def combine(shares: list[str]) -> bytes:
    """Recover the secret from the shares of two (or more) trustees."""
    parsed = [parse(s) for s in shares]
    if len({p[0] for p in parsed}) > 1:
        raise ShareError("shares are from different ceremonies")
    halves: dict[str, dict[str, bytes]] = {}
    for _, pair, half, data in parsed:
        halves.setdefault(pair, {})[half] = data
    results = set()
    for pair in halves.values():
        if "a" in pair and "b" in pair:
            if len(pair["a"]) != len(pair["b"]):
                raise ShareError("share lengths differ")
            results.add(bytes(a ^ b for a, b in zip(pair["a"], pair["b"])))
    if not results:
        raise ShareError("these shares do not make a complete pair")
    if len(results) > 1:
        raise ShareError("shares disagree: at least one is wrong")
    return results.pop()
