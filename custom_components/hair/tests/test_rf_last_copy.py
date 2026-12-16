"""The last copy in a capture counts.

A receiver that hands a whole press over as one capture gives the
frame several times, each closed by the gap before the next, except the
last: the silence after it is the capture's end, not a gap. That copy is
one edge shorter than the others and just as whole. A press of exactly
two copies has one of each, and both must vote, or the press is lost.

Every code here is made up.
"""
from __future__ import annotations

import random
from unittest.mock import patch

import pytest

from custom_components.hair import rf_family, rf_frames, rf_wistar
from custom_components.hair.rf_wistar import BUTTON_UP, FIVE_CHANNEL

from . import test_rf_always_on as ao

IDLE_US = 10_000
ADDRESS = 0x2D91


def _pulse_width_frame(bits: str, *, short=350, long=1050) -> list[int]:
    out: list[int] = []
    for bit in bits:
        out += [long, -short] if bit == "1" else [short, -long]
    return out


def _capture(frame: list[int], copies: int, *, gap=9000, cut_last=0) -> list[int]:
    """``frame`` ``copies`` times, a gap after each but the last, then idle."""
    out: list[int] = []
    for index in range(copies):
        last = index == copies - 1
        piece = list(frame[: len(frame) - cut_last] if last and cut_last else frame)
        closing = IDLE_US if last else gap
        if piece[-1] < 0:
            piece[-1] -= closing
        else:
            piece.append(-closing)
        out += piece
    return out


def _wistar_press(counter: int, copies: int, rng: random.Random | None = None) -> list[int]:
    """A press as a board with a 10 ms idle hands it over: the lead-in,
    the copies, and its own idle in place of the last gap."""
    data = rf_wistar.pack(
        rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 1, BUTTON_UP, counter)
    )
    timings = rf_wistar.press_timings(data, copies=copies)
    timings[-1] += rf_wistar.FRAME_GAP_US - IDLE_US
    if rng is None:
        return timings
    out = []
    for value in timings:
        if abs(value) > 2000:
            out.append(value)
            continue
        width = abs(value) * (1 + rng.uniform(-0.04, 0.04))
        out.append(round(width + 12) if value > 0 else -round(width - 12))
    return out


BITS = "101100111000101101001110"


class TestTheVote:
    @pytest.mark.parametrize("copies", [2, 3, 5])
    def test_a_capture_of_whole_copies_votes(self, copies):
        analysis = rf_frames.analyze(_capture(_pulse_width_frame(BITS), copies))
        assert analysis is not None

    def test_two_copies_and_three_vote_the_same_code(self):
        two = rf_frames.analyze(_capture(_pulse_width_frame(BITS), 2))
        three = rf_frames.analyze(_capture(_pulse_width_frame(BITS), 3))
        assert two.fingerprint == three.fingerprint
        assert two.frame_hash == three.frame_hash

    def test_every_whole_copy_is_counted(self):
        pieces = rf_frames.split_frames(_capture(_pulse_width_frame(BITS), 4))
        assert len(rf_frames.whole_frames(pieces)) == 4

    def test_one_copy_still_does_not_vote(self):
        assert rf_frames.analyze(_capture(_pulse_width_frame(BITS), 1)) is None

    @pytest.mark.parametrize("cut", [2, 6, 20])
    def test_a_last_copy_that_was_cut_short_does_not_count(self, cut):
        frame = _pulse_width_frame(BITS)
        assert rf_frames.analyze(_capture(frame, 2, cut_last=cut)) is None
        pieces = rf_frames.split_frames(_capture(frame, 4, cut_last=cut))
        assert len(rf_frames.whole_frames(pieces)) == 3

    def test_two_different_codes_do_not_vote(self):
        one = _pulse_width_frame(BITS)
        other = _pulse_width_frame(BITS[:-1] + "1")
        capture = _capture(one, 1, gap=9000)
        capture[-1] = -9000
        assert rf_frames.analyze(capture + _capture(other, 1)) is None

    @pytest.mark.parametrize("copies", [2, 3])
    @pytest.mark.parametrize("counter", [7, 8])
    def test_a_wistar_press_votes_whichever_way_its_last_bit_ends(self, copies, counter):
        analysis = rf_frames.analyze(_wistar_press(counter, copies))
        assert analysis is not None
        assert rf_family.family_of(analysis.frame).family == "wistar"


@pytest.mark.asyncio
class TestNoPressIsLost:
    async def _replay(self, fake_hass, *, reader: bool):
        for cached in (rf_family._family_of, rf_family._rolling_family,
                       rf_family._rolling_identity):
            cached.cache_clear()
        loop = ao.FakeLoop()
        mon, store = ao._monitor(fake_hass, loop)
        mon.rf_always_on.attach(ao.RID)
        mon.rf_always_on.window(ao.RID).open("multiple", ao.RF_WINDOW_MAX_S)
        run = ao._Run(fake_hass, loop, mon)
        rng = random.Random(5)
        families = dict(rf_family.FAMILIES)
        if not reader:
            families.pop("wistar")
        now = {"side_effect": lambda: loop.now}
        with patch("custom_components.hair.signal_monitor.time.monotonic", **now), \
                patch("custom_components.hair.signal_monitor.time.time", **now), \
                patch.object(rf_family, "FAMILIES", families):
            for index in range(24):
                loop.advance_to(loop.now + 6.0)
                await run.drain()
                # A tap is two or three copies, as it falls.
                press = _wistar_press(110 + index, 2 + index % 2, rng)
                mon._on_rf_signal(ao._signal(press), ao.RID)
                await run.drain()
            loop.advance_to(loop.now + 3.0)
            await run.drain()
        for cached in (rf_family._family_of, rf_family._rolling_family,
                       rf_family._rolling_identity):
            cached.cache_clear()
        self.store = store
        rows = [s for d in store.get_all_devices() for s in d.signals]
        return rows, mon.rf_always_on.counters(ao.RID)

    async def test_a_read_remote_counts_every_press_on_its_row(self, fake_hass):
        rows, counters = await self._replay(fake_hass, reader=True)
        assert [row.hit_count for row in rows] == [24]
        assert counters["lone_frames"] == 0

    async def test_an_unread_remote_files_every_press(self, fake_hass):
        rows, counters = await self._replay(fake_hass, reader=False)
        # Every press is a new code, so the card is marked and keeps only
        # its newest rows; the card itself counts every press.
        (card,) = self.store.get_all_devices()
        assert card.hit_count == 24
        assert sum(row.hit_count for row in rows) == len(rows) == 8
        assert counters["minted"] == 24
        assert counters["lone_frames"] == 0
