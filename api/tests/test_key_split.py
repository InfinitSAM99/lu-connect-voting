"""2-of-3 pair-method key splitting."""
import itertools
import secrets

import pytest

from app.core import key_split as ks


def _split():
    secret = secrets.token_bytes(32)
    set_id, shares = ks.split(secret)
    return secret, set_id, shares


def test_every_pair_of_trustees_recovers_the_secret():
    secret, _, shares = _split()
    for a, b in itertools.combinations((1, 2, 3), 2):
        assert ks.combine(shares[a] + shares[b]) == secret


def test_all_three_trustees_also_work():
    secret, _, shares = _split()
    assert ks.combine(shares[1] + shares[2] + shares[3]) == secret


@pytest.mark.parametrize("trustee", [1, 2, 3])
def test_one_trustee_alone_cannot_open_it(trustee):
    _, _, shares = _split()
    with pytest.raises(ks.ShareError, match="complete pair"):
        ks.combine(shares[trustee])


def test_each_trustee_holds_two_pieces_and_none_repeat():
    _, _, shares = _split()
    flat = [s for t in shares.values() for s in t]
    assert [len(shares[t]) for t in (1, 2, 3)] == [2, 2, 2]
    assert len(set(flat)) == 6


def test_a_single_piece_is_not_the_secret():
    secret, _, shares = _split()
    for t in shares.values():
        for s in t:
            assert ks.parse(s)[3] != secret


@pytest.mark.parametrize("index", [12, 20, 30])
def test_a_changed_character_is_caught(index):
    _, _, shares = _split()
    s = shares[1][0]
    bad = s[:index] + ("B" if s[index] != "B" else "C") + s[index + 1:]
    with pytest.raises(ks.ShareError):
        ks.parse(bad)


def test_shares_from_different_ceremonies_are_refused():
    _, _, one = _split()
    _, _, two = _split()
    with pytest.raises(ks.ShareError, match="different ceremonies"):
        ks.combine(one[1] + two[2])


def test_a_valid_but_wrong_share_is_caught_when_three_trustees_give_two_pairs():
    secret, set_id, shares = _split()
    # Forge a well-formed share with a good checksum but wrong data.
    pair, half = ks.parse(shares[1][0])[1:3]
    forged = ks._encode(set_id, pair, half, secrets.token_bytes(32))
    with pytest.raises(ks.ShareError, match="disagree"):
        ks.combine([forged] + shares[2] + shares[3])


@pytest.mark.parametrize("text", ["", "hello", "LU-SHARE-1:x:99:a:AAAA:00000000"])
def test_garbage_is_refused(text):
    with pytest.raises(ks.ShareError):
        ks.parse(text)
