"""Trustee ceremony and counting end to end."""
import base64
import json
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.core import ballot_crypto, tally as t
from app.services.ballot_audit_service import compute_fingerprint
from app.services.ballot_service import _pad
from scripts import key_ceremony

P1, P2 = str(uuid.uuid4()), str(uuid.uuid4())
A, B, C = (str(uuid.uuid4()) for _ in range(3))


def _ballot(election_id, pub, p1, p2):
    payload = json.dumps({P1: p1, P2: p2}, sort_keys=True,
                         separators=(",", ":")).encode()
    return ballot_crypto.seal(pub, _pad(payload, 2),
                              ballot_crypto.context("ballot", election_id))


def _election(picks):
    eid = uuid.uuid4()
    priv = X25519PrivateKey.generate()
    pub = priv.public_key().public_bytes_raw()
    return eid, priv, pub, [_ballot(eid, pub, a, b) for a, b in picks]


PICKS = [(A, C), (A, None), (B, C), (A, None), (B, None)]


def test_totals_are_counted_and_skips_are_reported():
    eid, priv, _, blobs = _election(PICKS)
    out = t.tally(eid, priv, blobs)
    assert out["ballots"] == 5
    assert out["positions"][P1] == {"candidates": {A: 3, B: 2}, "skipped": 0}
    assert out["positions"][P2] == {"candidates": {C: 2}, "skipped": 3}


def test_output_has_totals_only():
    eid, priv, _, blobs = _election(PICKS)
    text = json.dumps(t.tally(eid, priv, blobs))
    assert set(json.loads(text)) == {"election_id", "ballots", "positions"}


def test_fingerprint_matches_the_server_algorithm():
    eid, _, _, blobs = _election(PICKS)
    leaves = [__import__("hashlib").sha256(b).hexdigest() for b in blobs]
    assert t.observer_fingerprint(eid, blobs) == compute_fingerprint(eid, leaves)


def test_wrong_key_stops_the_count():
    eid, _, _, blobs = _election(PICKS)
    with pytest.raises(t.TallyError, match="5 of 5"):
        t.tally(eid, X25519PrivateKey.generate(), blobs)


def test_one_bad_ballot_stops_the_count_without_saying_which():
    eid, priv, pub, blobs = _election(PICKS)
    blobs.append(_ballot(uuid.uuid4(), pub, A, C))  # sealed for another election
    with pytest.raises(t.TallyError, match="1 of 6"):
        t.tally(eid, priv, blobs)


def test_unpad_rejects_dirty_padding():
    good = _pad(b'{"a":"b"}', 1)
    assert t.unpad(good) == b'{"a":"b"}'
    with pytest.raises(t.TallyError):
        t.unpad(good[:-1] + b"\x01")


def test_full_ceremony_then_count(tmp_path, capsys):
    out = tmp_path / "c"
    assert key_ceremony.main(["generate", "--out", str(out)]) == 0
    public = json.loads((out / "public.json").read_text())
    pub = base64.b64decode(public["public_key"])
    eid = uuid.uuid4()
    blobs = [_ballot(eid, pub, a, b) for a, b in PICKS]
    ballots = tmp_path / "ballots.txt"
    ballots.write_text("".join(base64.b64encode(b).decode() + "\n" for b in blobs))
    capsys.readouterr()
    args = ["tally", "--ballots", str(ballots), "--election-id", str(eid),
            "--observer-fingerprint", t.observer_fingerprint(eid, blobs),
            "--public-key", public["public_key"], "--shares"]

    # Any two trustees can count.
    assert key_ceremony.main(args + [str(out / "trustee-1.txt"),
                                     str(out / "trustee-3.txt")]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["positions"][P1]["candidates"] == {A: 3, B: 2}

    # One trustee cannot.
    assert key_ceremony.main(args + [str(out / "trustee-2.txt")]) == 3

    # A ballot set that differs from the published fingerprint is refused.
    wrong = args.copy()
    wrong[wrong.index("--observer-fingerprint") + 1] = "0" * 64
    assert key_ceremony.main(wrong + [str(out / "trustee-1.txt"),
                                      str(out / "trustee-2.txt")]) == 3


def test_generate_writes_private_files_and_refuses_a_used_folder(tmp_path):
    out = tmp_path / "c"
    assert key_ceremony.main(["generate", "--out", str(out)]) == 0
    assert (out / "trustee-1.txt").stat().st_mode & 0o077 == 0
    assert "PRIVATE" not in (out / "public.json").read_text().upper()
    assert key_ceremony.main(["generate", "--out", str(out)]) == 2
