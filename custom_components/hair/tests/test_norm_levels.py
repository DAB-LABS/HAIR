"""Where the normalized fingerprint finds its frame and its two levels.

Every code here is built from round numbers by the test.
"""

from __future__ import annotations

import random

from custom_components.hair.identity import first_frame, norm_fingerprint

MARK, SHORT, LONG, GAP = 500, 500, 1500, 30000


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
