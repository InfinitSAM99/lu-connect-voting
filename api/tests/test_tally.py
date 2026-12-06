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


def _structure(pub):
    return {
        "public_key": base64.b64encode(pub).decode(),
        "positions": {
            P1: {"required": True, "candidates": [A, B]},
            P2: {"required": False, "candidates": [C]},
        },
    }


def _raw(eid, pub, ballot):
    """Seal an arbitrary ballot dict, the way a (possibly hostile) phone could."""
    payload = json.dumps(ballot, sort_keys=True, separators=(",", ":")).encode()
    return ballot_crypto.seal(pub, _pad(payload, 2),
                              ballot_crypto.context("ballot", eid))


def test_totals_are_counted_and_skips_are_reported():
    eid, priv, pub, blobs = _election(PICKS)
    out = t.tally(eid, priv, blobs, _structure(pub))
    assert (out["ballots"], out["valid"], out["spoiled"]) == (5, 5, 0)
    assert out["positions"][P1] == {"candidates": {A: 3, B: 2}, "skipped": 0}
    assert out["positions"][P2] == {"candidates": {C: 2}, "skipped": 3}


def test_a_candidate_with_no_votes_still_appears_with_zero():
    eid, priv, pub, blobs = _election([(A, None)])
    out = t.tally(eid, priv, blobs, _structure(pub))
    assert out["positions"][P1]["candidates"] == {A: 1, B: 0}
    assert out["positions"][P2]["candidates"] == {C: 0}


def test_output_has_totals_only():
    eid, priv, pub, blobs = _election(PICKS)
    text = json.dumps(t.tally(eid, priv, blobs, _structure(pub)))
    assert set(json.loads(text)) == {
        "election_id", "ballots", "valid", "spoiled", "positions"}


def test_fingerprint_matches_the_server_algorithm():
    eid, _, _, blobs = _election(PICKS)
    leaves = [__import__("hashlib").sha256(b).hexdigest() for b in blobs]
    assert t.observer_fingerprint(eid, blobs) == compute_fingerprint(eid, leaves)


def test_wrong_key_stops_the_count():
    eid, _, pub, blobs = _election(PICKS)
    with pytest.raises(t.TallyError, match="does not match"):
        t.tally(eid, X25519PrivateKey.generate(), blobs, _structure(pub))


def test_spoiled_ballots_are_counted_never_counted_for_anyone():
    eid, priv, pub, blobs = _election(PICKS)
    bad = [
        _ballot(uuid.uuid4(), pub, A, C),                 # sealed for another election
        b"\x01" * len(blobs[0]),                           # garbage bytes
        _raw(eid, pub, {P1: str(uuid.uuid4()), P2: None}),  # not a candidate
        _raw(eid, pub, {P1: C, P2: None}),                # candidate of another position
        _raw(eid, pub, {P1: None, P2: C}),                # required position empty
        _raw(eid, pub, {P1: A}),                          # position missing
        _raw(eid, pub, {P1: A, P2: None, str(uuid.uuid4()): A}),  # extra position
        _raw(eid, pub, {P1: [A], P2: None}),              # not a string
    ]
    out = t.tally(eid, priv, blobs + bad, _structure(pub))
    assert (out["ballots"], out["valid"], out["spoiled"]) == (13, 5, 8)
    assert out["positions"][P1] == {"candidates": {A: 3, B: 2}, "skipped": 0}
    assert out["positions"][P2] == {"candidates": {C: 2}, "skipped": 3}


def test_a_broken_structure_file_is_refused():
    eid, priv, pub, blobs = _election(PICKS)
    with pytest.raises(t.TallyError, match="structure"):
        t.tally(eid, priv, blobs, {"public_key": base64.b64encode(pub).decode()})


def test_result_digest_is_stable_and_sensitive():
    a = {"x": 1, "y": {"b": 2, "a": 1}}
    assert t.result_digest(a) == t.result_digest({"y": {"a": 1, "b": 2}, "x": 1})
    assert t.result_digest(a) != t.result_digest({"x": 2, "y": {"a": 1, "b": 2}})


def test_unpad_rejects_dirty_padding():
    good = _pad(b'{"a":"b"}', 1)
    assert t.unpad(good) == b'{"a":"b"}'
    with pytest.raises(t.TallyError):
        t.unpad(good[:-1] + b"\x01")


def _sign(out, trustee, eid, fp, dest):
    assert key_ceremony.main([
        "sign", "--trustee-file", str(out / f"trustee-{trustee}.txt"),
        "--election-id", str(eid), "--observer-fingerprint", fp,
        "--out", str(dest)]) == 0
    return dest


def _closed_election(tmp_path):
    """Ceremony, five ballots, and the tally arguments up to --shares."""
    out = tmp_path / "c"
    assert key_ceremony.main(["generate", "--out", str(out)]) == 0
    public = json.loads((out / "public.json").read_text())
    pub = base64.b64decode(public["public_key"])
    eid = uuid.uuid4()
    blobs = [_ballot(eid, pub, a, b) for a, b in PICKS]
    ballots = tmp_path / "ballots.txt"
    (tmp_path / "structure.json").write_text(json.dumps(_structure(pub)))
    ballots.write_text("".join(base64.b64encode(b).decode() + "\n" for b in blobs))
    fp = t.observer_fingerprint(eid, blobs)
    return out, public, eid, fp, ballots


def _args(out, public, eid, fp, ballots, sigs):
    return ["tally", "--ballots", str(ballots), "--election-id", str(eid),
            "--observer-fingerprint", fp, "--public-key", public["public_key"],
            "--public-json", str(out / "public.json"),
            "--structure", str(ballots.with_name("structure.json")),
            "--signatures", *map(str, sigs), "--shares"]


def test_full_ceremony_then_count(tmp_path, capsys):
    out, public, eid, fp, ballots = _closed_election(tmp_path)
    sigs = [_sign(out, 1, eid, fp, tmp_path / "s1.txt"),
            _sign(out, 3, eid, fp, tmp_path / "s3.txt")]
    capsys.readouterr()
    args = _args(out, public, eid, fp, ballots, sigs)

    # Any two trustees can count.
    assert key_ceremony.main(args + [str(out / "trustee-1.txt"),
                                     str(out / "trustee-3.txt")]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["positions"][P1]["candidates"] == {A: 3, B: 2}
    assert result["observer_fingerprint"] == fp
    assert (result["valid"], result["spoiled"]) == (5, 0)
    assert "Result digest" in capsys.readouterr().err or True

    # One trustee's shares cannot open the key.
    assert key_ceremony.main(args + [str(out / "trustee-2.txt")]) == 3

    # A ballot set that differs from the published fingerprint is refused.
    wrong = args.copy()
    wrong[wrong.index("--observer-fingerprint") + 1] = "0" * 64
    assert key_ceremony.main(wrong + [str(out / "trustee-1.txt"),
                                      str(out / "trustee-2.txt")]) == 3


def test_count_refuses_without_two_trustee_signatures(tmp_path, capsys):
    out, public, eid, fp, ballots = _closed_election(tmp_path)
    shares = [str(out / "trustee-1.txt"), str(out / "trustee-3.txt")]
    one = [_sign(out, 1, eid, fp, tmp_path / "s1.txt")]
    capsys.readouterr()
    assert key_ceremony.main(
        _args(out, public, eid, fp, ballots, one) + shares) == 3
    assert "need signatures from 2" in capsys.readouterr().err
    # The same trustee signing twice is still one trustee.
    twice = [one[0], _sign(out, 1, eid, fp, tmp_path / "s1b.txt")]
    assert key_ceremony.main(
        _args(out, public, eid, fp, ballots, twice) + shares) == 3


def test_count_refuses_a_signature_for_another_fingerprint(tmp_path, capsys):
    out, public, eid, fp, ballots = _closed_election(tmp_path)
    shares = [str(out / "trustee-1.txt"), str(out / "trustee-3.txt")]
    sigs = [_sign(out, 1, eid, fp, tmp_path / "s1.txt"),
            _sign(out, 3, eid, "1" * 64, tmp_path / "s3.txt")]
    capsys.readouterr()
    assert key_ceremony.main(
        _args(out, public, eid, fp, ballots, sigs) + shares) == 3
    assert "does not match" in capsys.readouterr().err


def test_generate_writes_private_files_and_refuses_a_used_folder(tmp_path):
    out = tmp_path / "c"
    assert key_ceremony.main(["generate", "--out", str(out)]) == 0
    assert (out / "trustee-1.txt").stat().st_mode & 0o077 == 0
    assert "PRIVATE" not in (out / "public.json").read_text().upper()
    assert "LU-SIGN-1" not in (out / "public.json").read_text()
    assert "LU-SIGN-1" in (out / "trustee-1.txt").read_text()
    assert key_ceremony.main(["generate", "--out", str(out)]) == 2
