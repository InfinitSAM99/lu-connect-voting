"""
Ballot format v1: what a phone must produce so the tally can read it.

plaintext = 4-byte big-endian length | canonical JSON | zero padding
  canonical JSON: {"<position_id>": "<candidate_id>" or null, ...}, keys sorted,
  no spaces, EVERY position of the election present (null = skipped).
  padded to padded_size(n_positions) so all ballots look alike.
sealed    = ephemeral public key (32) | nonce (12) | AES-256-GCM ciphertext+tag
  (see ballot_crypto); AAD = b"ballot:<election_id>".
The server stores the sealed bytes and checks only their length.
"""
import json
import math

SEAL_OVERHEAD = 32 + 12 + 16  # ephemeral key + nonce + GCM tag


def padded_size(n_positions: int) -> int:
    return 1024 * math.ceil((4 + 64 + 90 * n_positions) / 1024)


def sealed_size(n_positions: int) -> int:
    return padded_size(n_positions) + SEAL_OVERHEAD


def canonical(ballot: dict) -> bytes:
    return json.dumps(ballot, sort_keys=True, separators=(",", ":")).encode()


def pad(payload: bytes, n_positions: int) -> bytes:
    target = padded_size(n_positions)
    if 4 + len(payload) > target:
        raise ValueError("ballot is too large for this election")
    return len(payload).to_bytes(4, "big") + payload + b"\0" * (
        target - 4 - len(payload))
