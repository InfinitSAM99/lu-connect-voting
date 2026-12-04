import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.core import ballot_crypto as bc

AAD = bc.context("ballot", "election-a")


def _sealed():
    key = X25519PrivateKey.generate()
    pub = key.public_key().public_bytes_raw()
    return key, bc.seal(pub, b"vote", AAD)


def test_round_trip():
    key, blob = _sealed()
    assert bc.open_sealed(key, blob, AAD) == b"vote"


@pytest.mark.parametrize("index", [0, 32, 44, -1])
def test_changed_byte_fails(index):
    key, blob = _sealed()
    bad = bytearray(blob)
    bad[index] ^= 1
    with pytest.raises(InvalidTag):
        bc.open_sealed(key, bytes(bad), AAD)


def test_wrong_key_fails():
    _, blob = _sealed()
    with pytest.raises(InvalidTag):
        bc.open_sealed(X25519PrivateKey.generate(), blob, AAD)


@pytest.mark.parametrize("kind,election", [
    ("ballot", "election-b"), ("challenge", "election-a")])
def test_wrong_context_fails(kind, election):
    key, blob = _sealed()
    with pytest.raises(InvalidTag):
        bc.open_sealed(key, blob, bc.context(kind, election))


def test_cut_off_ballot_fails():
    key, blob = _sealed()
    with pytest.raises(InvalidTag):
        bc.open_sealed(key, blob[:-1], AAD)
