"""Where the normalized fingerprint finds its frame and its two levels.

Every code here is built from round numbers by the test.
"""

from __future__ import annotations

import random

from custom_components.hair.identity import first_frame, norm_fingerprint

MARK, SHORT, LONG, GAP = 500, 500, 1250, 30000


def _train(bits: str, lead: tuple[int, ...] = ()) -> list[int]:
    """Lead edges, then a mark and a short or long space per bit, then
    the closing mark."""
    out = list(lead)
    for bit in bits:
        out += [MARK, LONG if bit == "1" else SHORT]
    return [*out, MARK]


def _drift(train: list[int], seed: int) -> list[int]:
    rng = random.Random(seed)
    return [round(v * rng.uniform(0.93, 1.07)) for v in train]


# --- a short piece ahead of the real frame ------------------------------------

BITS = "1100101011110000101001100011010111001010"
SCRAP = _train("10010")


def test_a_scrap_ahead_of_a_longer_frame_has_no_value():
    code = [*SCRAP, GAP, *_train(BITS)]
    assert first_frame(code) == [*SCRAP, GAP]
    assert norm_fingerprint(code) is None


def test_a_short_frame_sent_again_keeps_its_value():
    for copies in (2, 3, 4):
        code = [e for _ in range(copies) for e in (*SCRAP, GAP)]
        assert norm_fingerprint(code) == norm_fingerprint(SCRAP) is not None
        for seed in range(20):
            assert norm_fingerprint(_drift(code, seed)) == (
                norm_fingerprint(SCRAP))


def test_a_short_frame_followed_by_another_is_a_scrap():
    code = [*SCRAP, GAP, *SCRAP, GAP, *_train("01101"), GAP]
    assert norm_fingerprint(code) is None


def test_the_floor_is_twelve_edges():
    longer = _train("100101")
    assert len(SCRAP) == 11 and len(longer) == 13
    assert norm_fingerprint([*longer, GAP, *_train(BITS)]) == (
        norm_fingerprint(longer)) is not None


# --- the two levels -----------------------------------------------------------


def _leader_code(leader_space: int, bits: str = BITS) -> list[int]:
    """One odd space after the leader, longer than any data space."""
    return _train(bits, lead=(4400, leader_space))


def test_one_odd_space_does_not_decide_the_levels():
    """The leader's space sits as far above the long data spaces as they
    sit above the short ones, so drift alone picks the wider gap: 2.5 times
    either way, a little more in the file and a little less in the press."""
    file, press = _leader_code(3200), _leader_code(3050)
    assert 3200 / LONG > LONG / SHORT > 3050 / LONG
    assert norm_fingerprint(file) == norm_fingerprint(press)


def test_a_drifted_press_still_matches():
    code = _leader_code(3125)
    for seed in range(50):
        assert norm_fingerprint(_drift(code, seed)) == norm_fingerprint(code)


def test_two_codes_still_differ():
    other = BITS[:-6] + "001101"
    assert norm_fingerprint(_leader_code(3125)) != (
        norm_fingerprint(_leader_code(3125, other)))


def test_one_odd_mark_does_not_decide_the_levels():
    """Data in the marks, and one long leader mark."""
    def code(leader: int) -> list[int]:
        out = [leader, 600]
        for bit in BITS:
            out += [1800 if bit == "1" else 600, 600]
        return out[:-1]

    assert norm_fingerprint(code(5600)) == norm_fingerprint(code(5200))


def test_a_code_with_few_long_spaces_keeps_the_old_split():
    """Three long spaces are no group of four, so the widest gap decides."""
    bits = "0100000100000010"
    assert bits.count("1") == 3
    assert norm_fingerprint(_train(bits)) != norm_fingerprint(
        _train("0010000100000010"))


def test_a_change_to_the_split_needs_a_new_index_format():
    """The format is the only thing that marks a stored index as old when
    these move. Change one, raise ``INDEX_FORMAT``, and add the pair here."""
    from custom_components.hair import identity as idm
    from custom_components.hair.matrix_listener import INDEX_FORMAT

    assert {
        "hair-cell-index/16": ((4, 1.20), (8, 1.40), 12, 1.6, 1.20, 3.0),
    }[INDEX_FORMAT] == (
        idm.NORM_SPACE_GROUP, idm.NORM_MARK_GROUP, idm.NORM_FRAME_MIN_EDGES,
        idm.NORM_REPEAT_MAX_RATIO, idm.NORM_LEVEL_MIN_RATIO,
        idm.NORM_FRAME_GAP_FACTOR,
    )
