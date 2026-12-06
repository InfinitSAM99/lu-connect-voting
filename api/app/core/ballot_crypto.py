"""
Sealed box: X25519 + HKDF-SHA256 + AES-256-GCM. Needs security review.
Output: ephemeral public key (32) | nonce (12) | ciphertext.
"""
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def _aes(shared: bytes, eph: bytes, recipient: bytes) -> AESGCM:
    kdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b"lu-vote-v2" + eph + recipient)
    return AESGCM(kdf.derive(shared))


def context(kind: str, election_id) -> bytes:
    return f"{kind}:{election_id}".encode()


def seal(public_key: bytes, plaintext: bytes, aad: bytes, *,
         _eph_private: X25519PrivateKey | None = None,
         _nonce: bytes | None = None) -> bytes:
    """_eph_private and _nonce exist ONLY to make published test vectors
    repeatable. Never pass them in real use: a repeated nonce is fatal."""
    eph_key = _eph_private or X25519PrivateKey.generate()
    eph = eph_key.public_key().public_bytes_raw()
    shared = eph_key.exchange(X25519PublicKey.from_public_bytes(public_key))
    nonce = _nonce or os.urandom(12)
    return eph + nonce + _aes(shared, eph, public_key).encrypt(nonce, plaintext, aad)


def open_sealed(private_key: X25519PrivateKey, blob: bytes, aad: bytes) -> bytes:
    eph, nonce, data = blob[:32], blob[32:44], blob[44:]
    shared = private_key.exchange(X25519PublicKey.from_public_bytes(eph))
    recipient = private_key.public_key().public_bytes_raw()
    return _aes(shared, eph, recipient).decrypt(nonce, data, aad)
