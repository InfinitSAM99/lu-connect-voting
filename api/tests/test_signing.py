"""Trustee signatures over the observer fingerprint."""
import uuid

import pytest

from app.core import signing

EID = uuid.uuid4()
FP = "ab" * 32


def _trustees():
    keys = {t: signing.new_keypair() for t in (1, 2, 3)}
    lines = {t: signing.encode_private("set1", t, keys[t][0]) for t in keys}
    import base64
    pubs = {str(t): base64.b64encode(keys[t][1]).decode() for t in keys}
    return lines, pubs


def test_two_trustees_verify():
    lines, pubs = _trustees()
    sigs = [signing.sign(lines[1], EID, FP), signing.sign(lines[3], EID, FP)]
    assert signing.verify(sigs, pubs, "set1", EID, FP) == ["1", "3"]


def test_one_trustee_is_not_enough():
    lines, pubs = _trustees()
    sigs = [signing.sign(lines[2], EID, FP)] * 2
    with pytest.raises(signing.SignatureError, match="got 1"):
        signing.verify(sigs, pubs, "set1", EID, FP)


def test_signature_is_bound_to_election_and_fingerprint():
    lines, pubs = _trustees()
    sigs = [signing.sign(lines[1], EID, FP), signing.sign(lines[2], EID, FP)]
    with pytest.raises(signing.SignatureError, match="does not match"):
        signing.verify(sigs, pubs, "set1", uuid.uuid4(), FP)
    with pytest.raises(signing.SignatureError, match="does not match"):
        signing.verify(sigs, pubs, "set1", EID, "cd" * 32)


def test_one_bad_signature_stops_everything():
    lines, pubs = _trustees()
    good = signing.sign(lines[1], EID, FP)
    other = signing.sign(lines[2], EID, "cd" * 32)
    with pytest.raises(signing.SignatureError):
        signing.verify([good, other], pubs, "set1", EID, FP)


def test_wrong_ceremony_and_unknown_trustee_are_refused():
    lines, pubs = _trustees()
    sig = signing.sign(lines[1], EID, FP)
    with pytest.raises(signing.SignatureError, match="different ceremony"):
        signing.verify([sig], pubs, "other", EID, FP)
    with pytest.raises(signing.SignatureError, match="unknown trustee"):
        signing.verify([sig], {"2": pubs["2"]}, "set1", EID, FP)


def test_a_damaged_key_line_is_caught():
    lines, _ = _trustees()
    bad = lines[1][:-1] + ("0" if lines[1][-1] != "0" else "1")
    with pytest.raises(signing.SignatureError, match="damaged"):
        signing.sign(bad, EID, FP)


@pytest.mark.parametrize("text", ["", "garbage", "LU-SIG-1:a:b"])
def test_garbage_is_refused(text):
    _, pubs = _trustees()
    with pytest.raises(signing.SignatureError):
        signing.verify([text], pubs, "set1", EID, FP)


def test_key_and_close_signatures_cannot_stand_in_for_each_other():
    lines, pubs = _trustees()
    as_close = signing.sign(lines[1], EID, FP)           # default kind
    as_key = signing.sign(lines[1], EID, FP, "key")
    assert signing.verify_line(as_close, pubs, "set1", EID, FP) == "1"
    assert signing.verify_line(as_key, pubs, "set1", EID, FP, "key") == "1"
    with pytest.raises(signing.SignatureError, match="does not match"):
        signing.verify_line(as_close, pubs, "set1", EID, FP, "key")
    with pytest.raises(signing.SignatureError, match="does not match"):
        signing.verify_line(as_key, pubs, "set1", EID, FP, "close")


def test_close_message_is_unchanged():
    # Signatures made before kinds existed must keep verifying.
    assert signing.message(EID, FP) == signing.message(EID, FP, "close")
    assert signing.message(EID, FP).startswith(b"lu-trustee-sign-v1\n")
