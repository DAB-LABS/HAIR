"""Remotes on a receiver that hands over one frame per capture.

Such a receiver (an always-on board whose idle is shorter than a
remote's gap between frames) splits a press into one capture per frame,
and the frames of one fingerprint are collected into a burst. The rule:

- A burst votes at its second agreeing copy, as soon as it has one, so
  nobody waits for the press to fall silent. Later frames of the press
  only tell the Button entities it is still held.
- A burst still holding one frame closes after 0.2 s of silence, unless
  its frame is worth waiting for: one a family reader knows (a whole
  frame, or one Security+ 1.0 half), or one that looks like a deliberate
  code (enough edges, widths in a few clean clusters). That frame waits
  up to 1 s for its twin, and a twin found after the first 0.2 s must
  match it edge for edge, not only by fingerprint.
- A lone frame whose fingerprint comes back within 1 s anyway is a near
  miss: counted on the receiver and printed in the Candy Drawer, so a
  remote too slow for the rule is seen by name.

Every code here is made up; the noise is HAIR's own recorded noise hour.
"""
from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_frames, rf_secplus
from custom_components.hair.const import (
    RF_BURST_SILENCE_S,
    RF_LONE_WAIT_S,
    RF_NEAR_MISS_S,
)
from custom_components.hair.rf_burst import BurstAssembler
from custom_components.hair.tests.test_rf_always_on import (
    RID,
    FakeLoop,
    _load,
    _monitor,
)
from custom_components.hair.tests.test_rf_secplus import _encode, _frame


def _parts(timings):
    (piece_parts,) = rf_frames.bodied_pieces(rf_frames.split_frames(timings))
    return piece_parts


def _code(bits: str, unit: int = 400):
    """A made-up two-width code no family reads: a mark and a space per
    bit, then a long space."""
    out = []
    for bit in bits:
        out += [unit * (3 if bit == "1" else 1), -unit * (1 if bit == "1" else 3)]
    out[-1] = -12_000
    return out


CODE = _code("1011001110001011010011100101")  # 28 bits, 56 edges


def test_the_constants():
    assert (RF_BURST_SILENCE_S, RF_LONE_WAIT_S, RF_NEAR_MISS_S) == (0.2, 1.0, 1.0)


# ---------------------------------------------------------------------------
# The assembler
# ---------------------------------------------------------------------------


class _Seen:
    def __init__(self):
        self.presses, self.lone, self.more, self.near = [], [], [], []


def _assembler(loop, *, patience=None):
    seen = _Seen()
    assembler = BurstAssembler(
        on_burst=lambda analysis, signal, frames, fp: seen.presses.append((loop.now, frames)),
        on_lone=lambda fp: seen.lone.append(loop.now),
        on_more=lambda fp, opened, last: seen.more.append((opened, last)),
        on_near_miss=lambda fp, gap: seen.near.append(round(gap, 3)),
        patience=patience,
        call_at=loop.call_at,
        now=loop.time,
    )
    return assembler, seen


class TestTheAssembler:
    def test_a_press_votes_at_its_second_copy(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop)
        parts = _parts(CODE)
        fp = rf_frames.frame_fingerprint(parts[1])
        loop.advance_to(1_000.0)
        assembler.add(fp, parts)
        assert seen.presses == []
        loop.advance_to(1_000.05)
        assembler.add(fp, parts)
        assert seen.presses == [(1_000.05, 2)]
        # The rest of the press only says it is still on the air.
        loop.advance_to(1_000.10)
        assembler.add(fp, parts)
        assert seen.more == [(1_000.0, 1_000.10)]
        loop.advance_to(1_002.0)
        assert len(seen.presses) == 1 and seen.lone == []

    def test_an_impatient_lone_frame_closes_at_the_silence(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop)
        parts = _parts(CODE)
        fp = rf_frames.frame_fingerprint(parts[1])
        loop.advance_to(1_000.0)
        assembler.add(fp, parts)
        loop.advance_to(1_000.21)
        assembler.add(fp, parts)
        loop.advance_to(1_002.0)
        assert seen.presses == []
        assert len(seen.lone) == 2
        assert seen.near == [0.21]

    def test_a_patient_lone_frame_waits_for_its_twin(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop, patience=lambda frame: RF_LONE_WAIT_S)
        parts = _parts(CODE)
        fp = rf_frames.frame_fingerprint(parts[1])
        loop.advance_to(1_000.0)
        assembler.add(fp, parts)
        loop.advance_to(1_000.21)
        assembler.add(fp, parts)
        assert seen.presses == [(1_000.21, 2)]
        assert seen.lone == [] and seen.near == []

    def test_a_late_twin_must_match_edge_for_edge(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop, patience=lambda frame: RF_LONE_WAIT_S)
        parts = _parts(CODE)
        # The same fingerprint (two-level labels) but every mark 30 % wider.
        wide = _parts([int(v * 1.3) if v > 0 else v for v in CODE])
        fp = rf_frames.frame_fingerprint(parts[1])
        assert rf_frames.frame_fingerprint(wide[1]) == fp
        loop.advance_to(1_000.0)
        assembler.add(fp, parts)
        loop.advance_to(1_000.5)
        assembler.add(fp, wide)
        loop.advance_to(1_003.0)
        assert seen.presses == []
        assert len(seen.lone) == 2

    def test_a_twin_within_the_silence_needs_only_the_fingerprint(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop, patience=lambda frame: RF_LONE_WAIT_S)
        parts = _parts(CODE)
        wide = _parts([int(v * 1.3) if v > 0 else v for v in CODE])
        fp = rf_frames.frame_fingerprint(parts[1])
        loop.advance_to(1_000.0)
        assembler.add(fp, parts)
        loop.advance_to(1_000.1)
        assembler.add(fp, wide)
        assert len(seen.presses) == 1

    def test_a_patient_frame_still_closes_after_its_wait(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop, patience=lambda frame: RF_LONE_WAIT_S)
        parts = _parts(CODE)
        assembler.add("fp", parts)
        loop.advance_to(loop.now + RF_LONE_WAIT_S - 0.01)
        assert seen.lone == []
        loop.advance_to(loop.now + 0.02)
        assert len(seen.lone) == 1

    def test_no_near_miss_after_a_second(self):
        loop = FakeLoop()
        assembler, seen = _assembler(loop)
        parts = _parts(CODE)
        loop.advance_to(1_000.0)
        assembler.add("fp", parts)
        loop.advance_to(1_001.5)
        assembler.add("fp", parts)
        loop.advance_to(1_003.0)
        assert seen.near == []

    def test_a_held_key_is_one_press_and_keeps_saying_so(self):
        from custom_components.hair.const import RF_BURST_HOLD_S

        loop = FakeLoop()
        assembler, seen = _assembler(loop)
        parts = _parts(CODE)
        t = 1_000.0
        while t <= 1_000.0 + 2 * RF_BURST_HOLD_S:
            loop.advance_to(t)
            assembler.add("fp", parts)
            t += 0.05
        loop.advance_to(t + 1.0)
        assert len(seen.presses) == 1  # the burst after the cut goes on it
        assert len(seen.more) > 50  # every later frame


# ---------------------------------------------------------------------------
# Which lone frames are worth waiting for
# ---------------------------------------------------------------------------


class TestWorthWaitingFor:
    def test_a_deliberate_code(self):
        assert rf_frames.looks_deliberate(_parts(CODE)[1]) is True

    def test_too_short(self):
        assert rf_frames.looks_deliberate(_parts(_code("10110"))[1]) is False

    def test_widths_all_over_the_place(self):
        import random

        rng = random.Random(7)
        messy = []
        for _ in range(30):
            messy += [rng.randint(60, 2_000), -rng.randint(60, 2_000)]
        messy[-1] = -12_000
        assert rf_frames.looks_deliberate(_parts(messy)[1]) is False

    def test_twins(self):
        parts = _parts(CODE)[1]
        near = _parts([v + (40 if v > 0 else -40) for v in CODE])[1]
        wide = _parts([int(v * 1.3) if v > 0 else v for v in CODE])[1]
        assert rf_frames.twins(parts, near) is True
        assert rf_frames.twins(parts, wide) is False

    def test_no_noise_frame_is_worth_waiting_for(self):
        """The two recorded noise hours: not one bodied frame a reader
        knows or that looks deliberate, so the longer wait costs no noise."""
        loop = FakeLoop()
        monitor, _store = _monitor(MagicMock(), loop)
        total = 0
        for name in (
            "athom-433-150us-6ms-noise-1h.json.gz",
            "athom-433-150us-6ms-fs20-noise-1h.json.gz",
        ):
            for _second, timings in _load(name)["captures"]:
                for piece_parts in rf_frames.bodied_pieces(rf_frames.split_frames(timings)):
                    total += 1
                    assert monitor._rf_patience(piece_parts) == RF_BURST_SILENCE_S
        assert total > 30_000


# ---------------------------------------------------------------------------
# Through the monitor
# ---------------------------------------------------------------------------


class _Run:
    """Feed made-up captures at their own times to an always-on monitor."""

    def __init__(self, fake_hass):
        self.loop = FakeLoop()
        self.monitor, self.store = _monitor(fake_hass, self.loop)
        self.monitor.rf_always_on.attach(RID)
        self.monitor.rf_always_on.window(RID).open("multiple", 600)
        self.tasks = []
        fake_hass.async_create_task = MagicMock(side_effect=self.tasks.append)

    async def drain(self):
        while self.tasks:
            await self.tasks.pop(0)

    async def feed(self, items):
        loop = self.loop
        with patch("custom_components.hair.signal_monitor.time.monotonic",
                   side_effect=lambda: loop.now), \
                patch("custom_components.hair.signal_monitor.time.time",
                      side_effect=lambda: loop.now):
            for at, timings in items:
                loop.advance_to(at)
                await self.drain()
                self.monitor._on_rf_signal(
                    types.SimpleNamespace(timings=timings, frequency=None, modulation="ook"),
                    RID,
                )
                await self.drain()
            loop.advance_to(loop.now + 2.0)
            await self.drain()

    def rows(self):
        return [s for d in self.store.get_all_devices() for s in d.signals]

    def counters(self):
        return self.monitor.rf_always_on.counters(RID)


@pytest.mark.asyncio
class TestThroughTheMonitor:
    async def test_security_plus_halves_105_ms_apart(self, fake_hass):
        """The fob class: half 1, half 2, half 1... one capture each, a
        capture every 105 ms, so the same half returns every 210 ms."""
        one, two = _encode(876029922, 2731817116)
        first, second = [*_frame(one, 0), -10_000], [*_frame(two, 2), -10_000]
        assert rf_secplus.read_half(first[:-1]) is not None
        run = _Run(fake_hass)
        start = run.loop.now + 5
        items = [(start + 0.105 * k, first if k % 2 == 0 else second) for k in range(7)]
        await run.feed(items)
        (row,) = run.rows()
        assert rf_secplus.read_word(row.raw_timings) is not None
        assert run.counters()["lone_frames"] == 0

    async def test_an_unread_code_slower_than_the_silence(self, fake_hass):
        """No reader knows it, but it looks deliberate: it waits for its
        twin 0.3 s later."""
        run = _Run(fake_hass)
        start = run.loop.now + 5
        await run.feed([(start + 0.3 * k, CODE) for k in range(3)])
        assert len(run.rows()) == 1
        assert run.counters()["near_miss"] == 0

    async def test_a_near_miss_is_counted_by_name(self, fake_hass):
        """A short code that doesn't look deliberate keeps the 0.2 s rule;
        its twin 0.25 s later is a near miss, counted and printed."""
        short = _code("101100111")  # 18 edges
        run = _Run(fake_hass)
        events = []
        run.monitor._candy = True
        run.monitor._candy_static_hit = MagicMock(
            side_effect=lambda rid, raw, reason, **kw: events.append((reason, kw))
        )
        start = run.loop.now + 5
        await run.feed([(start, short), (start + 0.25, short)])
        assert run.rows() == []
        assert run.counters()["near_miss"] == 1
        reasons = [reason for reason, _kw in events]
        assert "near_miss" in reasons
        (kw,) = [kw for reason, kw in events if reason == "near_miss"]
        assert kw["after_s"] == pytest.approx(0.25, abs=0.01)

    async def test_a_quick_double_press_is_two(self, fake_hass):
        run = _Run(fake_hass)
        triggers = MagicMock()
        triggers.on_signal_captured = MagicMock(return_value=[])
        triggers.recognizes = MagicMock(return_value=False)
        run.monitor._trigger_manager = triggers
        start = run.loop.now + 5
        press = [(start + 0.05 * k, CODE) for k in range(4)]
        again = [(start + 0.45 + 0.05 * k, CODE) for k in range(4)]
        await run.feed(press + again)
        (row,) = run.rows()
        assert row.hit_count == 2

    async def test_a_press_fires_at_its_second_frame(self, fake_hass):
        run = _Run(fake_hass)
        emitted = []
        real = run.monitor._emit_rf

        def spy(*args, **kwargs):
            emitted.append(run.loop.now)
            return real(*args, **kwargs)

        run.monitor._emit_rf = spy
        start = run.loop.now + 5
        await run.feed([(start + 0.05 * k, CODE) for k in range(6)])
        assert emitted == [pytest.approx(start + 0.05)]
