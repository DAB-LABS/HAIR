"""Wistar RE30x as a radio family: read, named, and filed as rolling.

The frame is ``rf_wistar``'s (see its spec table and tests). Here: the
family label and fields, the rolling identity (one card per remote, a
row per channel and button, the counter never a field), and every
other shape refusing its frames. Every remote number is made up.
"""
from __future__ import annotations

import random

import pytest

from custom_components.hair import rf_family, rf_frames, rf_wistar
from custom_components.hair.rf_family import (
    CERTAINTY_DECODED,
    family_of,
    rolling_family,
    rolling_identity,
)
from custom_components.hair.rf_wistar import (
    BUTTON_DOWN,
    BUTTON_STOP,
    BUTTON_UP,
    FIVE_CHANNEL,
    ONE_CHANNEL,
)
from custom_components.hair.tests.test_rf_family import _frame as _pt_frame
from custom_components.hair.tests.test_rf_family_keeloq import _bits as _kl_bits
from custom_components.hair.tests.test_rf_family_keeloq import _word as _kl_word
from custom_components.hair.tests.test_rf_family_mc64 import _frame as _mc64_frame
from custom_components.hair.tests.test_rf_family_somfy import _frame as _somfy_frame
from custom_components.hair.tests.test_rf_family_space_first import _sf_frame

ADDRESS = 0x2D91  # made up
GAP = 6300


def _frame(
    *, dialect=FIVE_CHANNEL, channel=2, button=BUTTON_UP, counter=0x31,
    address=ADDRESS, half=400.0, spread=0.0, mark_widening=0.0, seed=0,
    gap: int | None = GAP, data: bytes | None = None,
) -> list[int]:
    """One frame as a receiver files it: the bits, then the pause."""
    rng = random.Random(seed)
    if data is None:
        data = rf_wistar.pack(rf_wistar.own_press(
            dialect, address, channel if dialect == FIVE_CHANNEL else None,
            button, counter,
        ))
    out: list[int] = []
    for value in rf_wistar.frame_timings(data):
        width = abs(value) / rf_wistar.HALF_US * half * (1 + rng.uniform(-spread, spread))
        if value > 0:
            out.append(round(width + mark_widening))
        else:
            out.append(-round(max(width - mark_widening, 1)))
    if gap is not None:
        if out[-1] < 0:
            out[-1] -= gap
        else:
            out.append(-gap)
    return out


def _fields(result) -> dict[str, str]:
    return dict(result.fields)


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


class TestTheFamily:
    def test_it_is_shown_with_its_evidence(self):
        spec = rf_family.FAMILIES["wistar"]
        assert spec.shown is True
        assert spec.name == "Wistar"
        assert "Alpha" in spec.aliases
        assert "wistar-volet-mqtt" in spec.evidence

    def test_a_five_channel_frame(self):
        result = family_of(_frame())
        assert result.family == "wistar"
        assert result.certainty == CERTAINTY_DECODED
        assert result.unit_us == 400
        assert _fields(result) == {"address": "2D91", "channel": "01", "button": "81"}

    def test_a_one_channel_frame(self):
        result = family_of(_frame(dialect=ONE_CHANNEL, button=BUTTON_STOP))
        assert _fields(result) == {"address": "2D91", "channel": "FF", "button": "40"}

    @pytest.mark.parametrize("channel", range(1, 6))
    @pytest.mark.parametrize("button", [BUTTON_UP, BUTTON_STOP, BUTTON_DOWN])
    def test_every_channel_and_button(self, channel, button):
        fields = _fields(family_of(_frame(channel=channel, button=button)))
        assert fields["channel"] == f"{channel - 1:02X}"
        assert fields["button"] == f"{button | 1:02X}"

    @pytest.mark.parametrize("half", [370.0, 430.0])
    @pytest.mark.parametrize("seed", range(3))
    def test_a_real_receivers_spread(self, half, seed):
        frame = _frame(half=half, spread=0.08, mark_widening=20, seed=seed)
        assert family_of(frame).family == "wistar"


class TestTheRollingPart:
    def test_no_field_carries_the_counter(self):
        one = family_of(_frame(counter=3))
        two = family_of(_frame(counter=200))
        assert one.fields == two.fields

    def test_it_is_rolling(self):
        assert rolling_family(_frame()) == "wistar"
        assert "wistar" in rf_family.ROLLING_FAMILIES

    def test_its_identity(self):
        read = rolling_identity(_frame())
        assert read.family == "wistar"
        assert read.remote == "2D91-01"
        assert read.button == "81"
        assert read.rolling == 0x31
        assert read.fingerprint == "RF:wistar:2D91-01:81"
        # One card for the remote, its channels and buttons as rows.
        assert read.device_key == "DEV:RF:wistar:2D91"

    def test_every_press_of_a_button_is_one_identity(self):
        prints = {
            rolling_identity(_frame(counter=counter)).fingerprint
            for counter in (0, 1, 77, 255)
        }
        assert len(prints) == 1

    def test_another_button_channel_or_remote_is_another_identity(self):
        base = rolling_identity(_frame()).fingerprint
        assert rolling_identity(_frame(button=BUTTON_DOWN)).fingerprint != base
        assert rolling_identity(_frame(channel=3)).fingerprint != base
        assert rolling_identity(_frame(address=0x2D92)).fingerprint != base
        assert rolling_identity(_frame(address=0x2D92)).device_key != (
            rolling_identity(_frame()).device_key
        )


class TestHairFilesTheFrame:
    def test_a_whole_press_votes_a_frame_that_reads_as_wistar(self):
        capture: list[int] = []
        for _ in range(3):
            capture += _frame()
        analysis = rf_frames.analyze(capture)
        assert analysis is not None
        assert family_of(analysis.frame).family == "wistar"
        assert rolling_identity(analysis.frame).remote == "2D91-01"

    def test_a_press_with_its_lead_in_reads(self):
        data = rf_wistar.pack(rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 2, BUTTON_UP, 0x31))
        assert family_of(rf_wistar.press_timings(data)).family == "wistar"


class TestRefusals:
    def test_a_bad_check(self):
        data = bytearray(rf_wistar.pack(
            rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 2, BUTTON_UP, 0x31)
        ))
        data[3] ^= 0x10
        assert family_of(_frame(data=bytes(data))) is None
        assert rolling_family(_frame(data=bytes(data))) is None

    @pytest.mark.parametrize("half", [250.0, 650.0])
    def test_a_clock_out_of_range(self, half):
        assert rf_family._wistar(tuple(_frame(half=half))) is None

    def test_a_width_of_three_halves(self):
        frame = _frame()
        frame[10] = 1200 if frame[10] > 0 else -1200
        assert family_of(frame) is None


class TestEveryShapeRefusesTheOthers:
    @pytest.mark.parametrize("seed", range(3))
    @pytest.mark.parametrize("dialect", [ONE_CHANNEL, FIVE_CHANNEL])
    def test_wistar_is_read_by_its_shape_only(self, seed, dialect):
        frame = _frame(dialect=dialect, mark_widening=20, spread=0.08, seed=seed)
        assert len(rf_family._fitting_reads(tuple(frame))) == 1
        assert rf_family.fits_two_shapes(frame) is False

    @pytest.mark.parametrize("seed", range(3))
    def test_the_other_families_are_not_wistar(self, seed):
        for frame in (
            _pt_frame(0x950E49, seed=seed, short_spread=0.2),
            _sf_frame("101000111110", seed=seed, short_spread=0.2),
            _kl_word(_kl_bits(), seed=seed, short_spread=0.2),
            _somfy_frame(spread=0.1, seed=seed),
            _mc64_frame(seed=seed, spread=0.05),
        ):
            assert rf_family._wistar(tuple(frame)) is None

    def test_an_mc64_frame_at_wistars_clock_is_not_wistar(self):
        assert rf_family._wistar(tuple(_mc64_frame(half=400.0))) is None
