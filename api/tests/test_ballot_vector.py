"""The published ballot vector: the phone app must reproduce it byte for byte."""
import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.core import ballot_crypto, ballot_format, tally

V = json.loads((Path(__file__).parent / "vectors" / "ballot_v1.json").read_text())
b = base64.b64decode


def _plaintext():
    return ballot_format.pad(ballot_format.canonical(V["ballot"]), V["n_positions"])


def test_the_format_helpers_match_the_vector():
    assert ballot_format.canonical(V["ballot"]).decode() == V["canonical_json_utf8"]
    pt = _plaintext()
    assert len(pt) == V["padded_plaintext_length"] == ballot_format.padded_size(2)
    assert hashlib.sha256(pt).hexdigest() == V["padded_plaintext_sha256"]
    assert V["sealed_length"] == ballot_format.sealed_size(2)


def test_sealing_with_the_fixed_randomness_gives_exactly_the_vector():
    sealed = ballot_crypto.seal(
        b(V["election_public_key_b64"]), _plaintext(), V["aad_utf8"].encode(),
        _eph_private=X25519PrivateKey.from_private_bytes(b(V["ephemeral_private_key_b64"])),
        _nonce=b(V["nonce_b64"]))
    assert base64.b64encode(sealed).decode() == V["sealed_b64"]


def test_the_vector_opens_to_the_ballot():
    key = X25519PrivateKey.from_private_bytes(b(V["election_private_key_b64"]))
    opened = ballot_crypto.open_sealed(key, b(V["sealed_b64"]), V["aad_utf8"].encode())
    assert json.loads(tally.unpad(opened)) == V["ballot"]


def test_sizes_grow_in_whole_kilobytes():
    assert ballot_format.sealed_size(1) == 1024 + 60
    assert ballot_format.sealed_size(11) == 2048 + 60   # 4 + 64 + 990 > 1024
