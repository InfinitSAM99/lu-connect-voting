# Ballot format v1 (what the phone app must do)

The phone seals the ballot. The server only checks that the election is open,
that the student has not voted, and that the sealed bytes have the right length.

1. `GET /students/me/elections/{id}` gives positions (ids, `is_required`) and approved candidates.
2. `GET /elections/{id}/key` gives the election `public_key` (base64 X25519), its `fingerprint`,
   the trustee signing keys and the key attestations. Show the fingerprint to the voter.
3. Build the ballot: an object with **every** position id as key and the chosen candidate id
   (string) or `null` for a skipped optional position. A required position must not be `null`.
4. Canonical JSON: keys sorted, no spaces (`separators=(",", ":")`), UTF-8.
5. Pad: `4-byte big-endian length | JSON | zero bytes` up to
   `1024 * ceil((4 + 64 + 90 * n_positions) / 1024)` bytes.
6. Seal (X25519 + HKDF-SHA256 + AES-256-GCM):
   - make a fresh ephemeral X25519 key and a fresh random 12-byte nonce (never reuse either);
   - shared = X25519(ephemeral private, election public key);
   - key = HKDF-SHA256(shared, salt none, info = `"lu-vote-v2" | ephemeral public | election public`, 32 bytes);
   - AAD = `"ballot:<election_id>"` (UTF-8, lowercase hyphenated id);
   - output = `ephemeral public (32) | nonce (12) | ciphertext+tag`.
   Total length = padded size + 60. For 2 positions that is 1084 bytes.
7. `POST /elections/{id}/vote/sealed` with `{"ballot": "<base64>"}`. The reply has the receipt
   (shown once). Keep it; `POST /elections/{id}/receipts/check` proves the ballot is in the box.

`api/tests/vectors/ballot_v1.json` is a fixed vector (fixed ephemeral key and nonce). The app's
tests must reproduce `sealed_b64` exactly and open it with `election_private_key_b64`.
Use audited libraries (`@noble/curves`, `@noble/hashes`, `@noble/ciphers`) and never hand-roll
the primitives. A ballot with the wrong content is counted as spoiled at the tally, so the app
must validate before sealing.
