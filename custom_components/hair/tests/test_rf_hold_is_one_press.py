"""A radio button held down is one press.

A radio remote whose button is held sends copies of its code without a
pause, about one every 24 ms, for as long as the button is down. A
receiver that hands over one frame per capture puts them back together
in bursts (rf_burst), and a burst ends RF_BURST_HOLD_S after it began
even while copies keep coming. The burst that opens straight after,
within RF_BURST_SILENCE_S of the last copy, is the same press going on:
it feeds the Button entity's hold timing and nothing else. The Signal
entity fires once, the Sniffer row counts one hit and blooms once, and
the Button entity says Held, then Released when the copies stop, as it
did before.

A burst that ended by silence is a press that ended: the next one is a
new press, even a fifth of a second later. A different code is always
a new press.

Every code here is made up.
"""
from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_family
from custom_components.hair.const import (
    HOLD_RADIO_HOLD_MIN_S,
    HOLD_RADIO_RELEASE_MIN_S,
    RF_BURST_HOLD_S,
    RF_BURST_SILENCE_S,
)
from custom_components.hair.models import IRTrigger
from custom_components.hair.storage import HAIRStore
from custom_components.hair.tests import test_rf_always_on as ao
from custom_components.hair.tests.test_rf_family import _frame as _ev1527_frame
from custom_components.hair.tests.test_rf_family_mc64 import _bytes as _mc64_bytes
from custom_components.hair.tests.test_rf_family_mc64 import _frame as _mc64_frame
from custom_components.hair.trigger_manager import TriggerManager

RID = ao.RID
SECOND = "radio_frequency.cc1101_board"
# A made-up EV1527 remote: a 20-bit address and a 4-bit key per button.
ADDRESS = 0x5A3C1
BUTTONS = {"high": 0x8, "light": 0x4}
# A 150 us unit: 24 bits of 4 units, the sync mark and a 31 unit gap make
# a copy of about 19.2 ms, so a copy every 24 ms fits.
UNIT_US = 150.0
# The replay: 247 copies over 5.8 s, about 24 ms apart.
COPIES = 247
HOLD_S = 5.8
STEP = HOLD_S / (COPIES - 1)


@pytest.fixture(autouse=True)
def _fresh_caches():
    caches = (rf_family._family_of, rf_family._rolling_family,
              rf_family._rolling_identity)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def _fan(button: str = "high") -> list[int]:
    """One copy of a button's code, as a one-copy-per-capture receiver
    hands it over."""
    return _ev1527_frame((ADDRESS << 4) | BUTTONS[button], unit=UNIT_US)


def _copies(code, start, length, step=STEP, rid=RID):
    """A button held for ``length`` seconds: a copy every ``step``."""
    count = round(length / step) + 1
    return [(start + index * step, code, rid) for index in range(count)]


class _Seen:
    def __init__(self):
        self.fires: list[float] = []
        self.buttons: list[tuple[float, str, dict]] = []
        self.pushes: list[tuple[float, str]] = []
        self.calls: list[tuple] = []


async def _run(fake_hass, feed, *, trigger_code=None, monitor_hook=None):
    """Feed (time, timings, receiver) to a monitor with a real trigger
    manager and, when ``trigger_code`` is given, a trigger on that code's
    row. Times are offsets from the loop's start."""
    seen = _Seen()
    identity = None
    if trigger_code is not None:
        identity = await _identity_of(fake_hass, trigger_code)
    loop = ao.FakeLoop()
    mon, store = ao._monitor(fake_hass, loop)
    if monitor_hook is not None:
        monitor_hook(mon)
    receivers = sorted({rid for _at, _code, rid in feed})
    for rid in receivers:
        mon.rf_always_on.attach(rid)
        mon.rf_always_on.window(rid).open("multiple", ao.RF_WINDOW_MAX_S)
    run = ao._Run(fake_hass, loop, mon)
    mon._subscribers.append(
        lambda summary: seen.pushes.append((loop.now, summary.get("signal_fingerprint")))
    )
    base = loop.now + 1.0
    now = {"side_effect": lambda: loop.now}
    with patch("custom_components.hair.signal_monitor.time.monotonic", **now), \
            patch("custom_components.hair.signal_monitor.time.time", **now), \
            patch("custom_components.hair.trigger_manager.time.monotonic", **now):
        hair = HAIRStore(fake_hass)
        hair._loaded = True
        if identity is not None:
            hair.add_trigger(IRTrigger(name="Fan", **identity))
        manager = TriggerManager(fake_hass, hair)
        manager.register_entity_callback(
            lambda _tid, _data: seen.fires.append(round(loop.now - base, 3))
        )
        manager.register_button_callback(
            lambda _tid, kind, data: seen.buttons.append(
                (round(loop.now - base, 3), kind, dict(data))
            )
        )
        real = manager.on_signal_captured

        def captured(*args, **kwargs):
            seen.calls.append((round(loop.now - base, 3), args[0], args[4]))
            return real(*args, **kwargs)

        manager.on_signal_captured = captured
        mon._trigger_manager = manager
        for at, timings, rid in sorted(feed, key=lambda item: item[0]):
            loop.advance_to(base + at)
            await run.drain()
            mon._on_rf_signal(ao._signal(timings), rid)
            await run.drain()
        loop.advance_to(loop.now + 5.0)
        await run.drain()
    seen.hits = {
        signal.fingerprint: signal.hit_count
        for device in store.get_all_devices()
        for signal in device.signals
    }
    seen.monitor = mon
    seen.base = base
    seen.pushes = [(round(at - base, 3), fp) for at, fp in seen.pushes]
    return seen


async def _identity_of(fake_hass, code):
    """What the pipeline hands the trigger manager for a short press of
    ``code``: the identity a trigger on its row holds."""
    loop = ao.FakeLoop()
    mon, _store = ao._monitor(fake_hass, loop)
    mon.rf_always_on.attach(RID)
    mon.rf_always_on.window(RID).open("multiple", ao.RF_WINDOW_MAX_S)
    run = ao._Run(fake_hass, loop, mon)
    got = {}

    def captured(fingerprint, protocol, code_, _dev=None, _rid=None, byte_hash=None,
                 decoded=None, *_a, **_k):
        got.update(signal_fingerprint=fingerprint, protocol=protocol, code=code_,
                   byte_hash=byte_hash, decoded_fingerprint=decoded)
        return []

    manager = MagicMock()
    manager.on_signal_captured = captured
    mon._trigger_manager = manager
    await run.feed([(loop.now + 1.0 + i * STEP, code) for i in range(3)])
    assert got, "the short press reached no trigger look-up"
    return got


def _kinds(seen):
    return [kind for _at, kind, _data in seen.buttons]


async def _as_before(fake_hass, monkeypatch, feed, code):
    """The same feed with no burst ever taken as a press going on: how
    every held key was heard before."""
    from custom_components.hair import rf_burst

    with monkeypatch.context() as patched:
        patched.setattr(rf_burst, "_same_code", lambda _press, _analysis: False)
        return await _run(fake_hass, feed, trigger_code=code)


def _same_buttons(seen, before):
    """The Button entity's events: the same types, at the same times
    (within a frame), with the same lengths and flags."""
    assert _kinds(seen) == _kinds(before)
    for (at, _kind, data), (was_at, _k, was) in zip(seen.buttons, before.buttons, strict=True):
        assert at == pytest.approx(was_at, abs=STEP)
        assert {k: v for k, v in data.items() if k != "trigger_id"} == {
            k: v for k, v in was.items() if k != "trigger_id"
        }


# ---------------------------------------------------------------------------
# The replay
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestAHeldFanButton:
    async def test_the_replay_is_one_press(self, fake_hass):
        code = _fan()
        seen = await _run(fake_hass, _copies(code, 0.0, HOLD_S), trigger_code=code)
        assert len(seen.fires) == 1
        assert seen.fires[0] < 0.1
        assert list(seen.hits.values()) == [1]
        assert len(seen.pushes) == 1
        assert len(seen.calls) == 1

    async def test_the_button_entity_is_as_it_was(self, fake_hass, monkeypatch):
        """Held once at the radio hold floor, Released once a release
        floor after the last copy, with the hold's whole length: what the
        Button entity said before a held key became one press."""
        code = _fan()
        feed = _copies(code, 0.0, HOLD_S)
        seen = await _run(fake_hass, feed, trigger_code=code)
        before = await _as_before(fake_hass, monkeypatch, feed, code)
        assert len(before.fires) == 4  # the defect, as it was
        _same_buttons(seen, before)
        assert _kinds(seen) == ["long_press_start", "long_press_end"]
        (held_at, _k, held), (released_at, _k2, released) = seen.buttons
        # Pinned from the code before this change: 0.802 and 6.4, 5.8 s.
        assert held_at == pytest.approx(HOLD_RADIO_HOLD_MIN_S, abs=0.01)
        assert held_at == pytest.approx(0.802, abs=0.005)
        assert released_at == pytest.approx(HOLD_S + HOLD_RADIO_RELEASE_MIN_S, abs=0.01)
        assert released["duration_s"] == 5.8
        assert released["heard_live"] is True
        assert held["receiver_entity_id"] == released["receiver_entity_id"] == RID

    async def test_ten_seconds_is_still_one_press(self, fake_hass, monkeypatch):
        code = _fan()
        feed = _copies(code, 0.0, 10.0)
        seen = await _run(fake_hass, feed, trigger_code=code)
        _same_buttons(seen, await _as_before(fake_hass, monkeypatch, feed, code))
        assert len(seen.fires) == 1
        assert list(seen.hits.values()) == [1]
        assert len(seen.pushes) == 1
        assert _kinds(seen) == ["long_press_start", "long_press_end"]
        assert seen.buttons[-1][2]["duration_s"] == pytest.approx(10.0, abs=0.1)


# ---------------------------------------------------------------------------
# Presses that are two
# ---------------------------------------------------------------------------


def _tap(code, start, rid=RID):
    """A short press: four copies."""
    return _copies(code, start, 3 * STEP, rid=rid)


@pytest.mark.asyncio
class TestTwoPresses:
    async def test_two_taps_a_third_of_a_second_apart_are_two(self, fake_hass):
        code = _fan()
        first = _tap(code, 0.0)
        second = _tap(code, first[-1][0] + 0.3)
        seen = await _run(fake_hass, first + second, trigger_code=code)
        assert len(seen.calls) == 2
        assert len(seen.fires) == 2
        assert list(seen.hits.values()) == [2]
        assert len(seen.pushes) == 2
        # The Button entity's radio release floor joins two taps this
        # close into one Pressed, as it always has.
        assert _kinds(seen) == ["single_press"]

    async def test_two_taps_just_over_the_silence_apart_are_two_presses(self, fake_hass):
        """Two presses reach the trigger look-up. What it and the row
        make of two presses this close is theirs, and unchanged: the
        trigger's fire window and the row's hit window each take them as
        one."""
        code = _fan()
        first = _tap(code, 0.0)
        second = _tap(code, first[-1][0] + RF_BURST_SILENCE_S + 0.02)
        seen = await _run(fake_hass, first + second, trigger_code=code)
        assert [at for at, _fp, _rid in seen.calls] == pytest.approx(
            [first[1][0], second[1][0]], abs=0.01
        )
        assert len(seen.fires) == 1
        assert list(seen.hits.values()) == [1]

    async def test_two_holds_apart_by_more_than_the_silence_are_two(self, fake_hass):
        """The boundary: a hold, a pause just over the silence, a hold.
        The first hold's last burst ends by silence, so the second hold
        is a new press however close it comes."""
        code = _fan()
        first = _copies(code, 0.0, 2.0)
        second = _copies(code, first[-1][0] + RF_BURST_SILENCE_S + 0.01, 2.0)
        seen = await _run(fake_hass, first + second, trigger_code=code)
        assert len(seen.fires) == 2
        assert list(seen.hits.values()) == [2]

    async def test_a_tap_then_a_hold_is_two(self, fake_hass, monkeypatch):
        code = _fan()
        tap = _tap(code, 0.0)
        hold = _copies(code, tap[-1][0] + 0.3, 4.0)
        seen = await _run(fake_hass, tap + hold, trigger_code=code)
        assert len(seen.fires) == 2
        assert list(seen.hits.values()) == [2]
        # The Button entity's radio release floor (0.6 s) joins a tap this
        # close to the hold, as it did before.
        _same_buttons(seen, await _as_before(fake_hass, monkeypatch, tap + hold, code))

    async def test_a_tap_after_a_hold_is_new(self, fake_hass, monkeypatch):
        code = _fan()
        hold = _copies(code, 0.0, 4.0)
        tap = _tap(code, hold[-1][0] + 0.3)
        seen = await _run(fake_hass, hold + tap, trigger_code=code)
        assert len(seen.fires) == 2
        assert seen.fires[1] == pytest.approx(tap[1][0], abs=0.01)
        assert list(seen.hits.values()) == [2]
        assert len(seen.pushes) == 2
        _same_buttons(seen, await _as_before(fake_hass, monkeypatch, hold + tap, code))

    async def test_a_tap_well_after_a_hold_is_its_own_on_the_button(self, fake_hass):
        code = _fan()
        hold = _copies(code, 0.0, 4.0)
        tap = _tap(code, hold[-1][0] + 1.0)
        seen = await _run(fake_hass, hold + tap, trigger_code=code)
        assert len(seen.fires) == 2
        assert _kinds(seen) == ["long_press_start", "long_press_end", "single_press"]

    async def test_a_tap_after_a_hold_ending_at_its_cap_is_new(self, fake_hass):
        """A hold whose copies stop right where a burst reaches its cap:
        that burst was cut by the cap, and a press 0.3 s later is still a
        new one."""
        code = _fan()
        hold = _copies(code, 0.0, RF_BURST_HOLD_S - STEP / 2)
        tap = _tap(code, hold[-1][0] + 0.3)
        seen = await _run(fake_hass, hold + tap, trigger_code=code)
        assert len(seen.fires) == 2
        assert list(seen.hits.values()) == [2]

    async def test_another_button_straight_after_a_capped_burst_is_new(self, fake_hass):
        high, light = _fan("high"), _fan("light")
        hold = _copies(high, 0.0, RF_BURST_HOLD_S + 0.1)
        other = _copies(light, hold[-1][0] + STEP, 1.0)
        seen = await _run(fake_hass, hold + other, trigger_code=light)
        assert len(seen.fires) == 1
        assert seen.fires[0] == pytest.approx(other[1][0], abs=0.01)
        assert sorted(seen.hits.values()) == [1, 1]
        assert len(seen.pushes) == 2


# ---------------------------------------------------------------------------
# Two receivers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTwoReceivers:
    async def test_a_tap_both_hear(self, fake_hass):
        code = _fan()
        feed = _tap(code, 0.0) + [(at + 0.01, c, SECOND) for at, c, _r in _tap(code, 0.0)]
        seen = await _run(fake_hass, feed, trigger_code=code)
        assert len(seen.fires) == 1
        assert list(seen.hits.values()) == [1]
        assert len(seen.calls) == 2  # each receiver's press reaches the look-up

    async def test_a_hold_both_hear_is_one_press(self, fake_hass, monkeypatch):
        code = _fan()
        one = _copies(code, 0.0, HOLD_S)
        feed = one + [(at + 0.01, c, SECOND) for at, c, _r in one]
        seen = await _run(fake_hass, feed, trigger_code=code)
        assert len(seen.fires) == 1
        assert list(seen.hits.values()) == [1]
        assert len(seen.calls) == 2  # as for the tap: once per receiver
        assert _kinds(seen) == ["long_press_start", "long_press_end"]
        assert seen.buttons[-1][2]["duration_s"] == pytest.approx(HOLD_S, abs=0.1)
        _same_buttons(seen, await _as_before(fake_hass, monkeypatch, feed, code))

    async def test_the_other_receivers_bursts_do_not_break_the_chain(self, fake_hass):
        """The second receiver hears only bits of the hold, with long
        holes: its own presses come and go, the first receiver's hold
        stays one press."""
        code = _fan()
        one = _copies(code, 0.0, HOLD_S)
        bits = [(at + 0.01, c, SECOND) for at, c, _r in one
                if int(at / 0.7) % 2 == 0]
        seen = await _run(fake_hass, one + bits, trigger_code=code)
        first = [call for call in seen.calls if call[2] == RID]
        assert len(first) == 1


# ---------------------------------------------------------------------------
# A rolling remote held down
# ---------------------------------------------------------------------------


def _mc64(counter=0x0123):
    return _mc64_frame(_mc64_bytes(counter=counter))


@pytest.mark.asyncio
class TestARollingRemoteHeld:
    async def test_a_held_mc64_is_one_press_with_one_counter(self, fake_hass):
        code = _mc64()
        step = 0.113
        tap = await _run(fake_hass, _copies(code, 0.0, 3 * step, step=step),
                         trigger_code=code)
        held = await _run(fake_hass, _copies(code, 0.0, 4.0, step=step),
                          trigger_code=code)
        assert len(held.fires) == len(tap.fires) == 1
        assert held.hits == tap.hits
        assert len(held.calls) == len(tap.calls) == 1
        assert len(held.pushes) == len(tap.pushes)
        # The counter memory holds the one press, as after a tap.
        assert _counters(held.monitor) == _counters(tap.monitor)
        assert _kinds(held) == ["long_press_start", "long_press_end"]

    async def test_the_next_press_after_a_hold_is_new(self, fake_hass):
        step = 0.113
        hold = _copies(_mc64(0x0123), 0.0, 4.0, step=step)
        tap = _copies(_mc64(0x0124), hold[-1][0] + 0.5, 3 * step, step=step)
        seen = await _run(fake_hass, hold + tap, trigger_code=_mc64(0x0123))
        assert len(seen.calls) == 2


def _counters(monitor):
    """The counter memory: the last counter of each remote (not when)."""
    replay = monitor._rf_replay
    memories = {
        "keeloq": replay._keeloq,
        "somfy_rts": replay._somfy,
        "secplus_v1": replay._secplus,
        "mc64": replay._mc64,
    }
    return {
        family: {remote: entry[0] for remote, entry in memory.items()}
        for family, memory in memories.items()
    }


# ---------------------------------------------------------------------------
# A rolling remote held down, losing the air for a moment
# ---------------------------------------------------------------------------

MC64_STEP = 0.113


def _held_with_a_gap(code):
    """An MC64 button held for 2.5 s, a third of a second with no copy
    heard, then 1 s more of the same frame with the same counter: the
    key never came up. The first chain of bursts ends by silence in the
    gap, so the copies after it open a new press for the rolling check
    to judge, more than ``HELD_S`` after the hold's first vote."""
    first = _copies(code, 0.0, 2.5, step=MC64_STEP)
    after = _copies(code, first[-1][0] + 0.4, 1.0, step=MC64_STEP)
    return first + after


async def _rolling_run(fake_hass, caplog, *, paired):
    from custom_components.hair.rf_family import rolling_identity
    from custom_components.hair.tests.test_rf_rolling_pairing import NOW, _pairs

    code = _mc64(0x0123)
    identity = rolling_identity(code)
    pairs = await _pairs()
    if paired:
        pairs.pair(identity.family, identity.remote, "Blind",
                   counter=0x0123 - 6, now_iso=NOW)

    def hook(mon):
        mon.rolling_pairs = pairs
        mon._rolling_pairs_loaded = True

    caplog.set_level(logging.DEBUG, logger="custom_components.hair")
    seen = await _run(fake_hass, _held_with_a_gap(code), trigger_code=code,
                      monitor_hook=hook)
    seen.pairing = pairs.get(identity.family, identity.remote)
    seen.identity = identity
    return seen


def _refusals(caplog):
    return [
        record for record in caplog.records
        if "refused" in record.getMessage() or "already heard" in record.getMessage()
    ]


@pytest.mark.asyncio
class TestARollingRemoteHeldThroughAGap:
    async def test_a_paired_remote_is_still_held_after_the_gap(self, fake_hass, caplog):
        """The bursts that go on the press keep the paired remote's held
        stamp fresh, so the frame heard after the gap is the same press
        still down: no refusal, no warning, the counter where the press
        put it."""
        seen = await _rolling_run(fake_hass, caplog, paired=True)
        assert seen.pairing.refused == 0
        assert seen.pairing.last_refused is None
        assert seen.pairing.counters == {seen.identity.remote: 0x0123}
        assert not [r for r in _refusals(caplog) if r.levelno >= logging.WARNING]
        assert _refusals(caplog) == []
        # One fire, one hit, one look-up: the hold with its gap is one
        # press. The Button entity hears two holds, the gap being longer
        # than the silence.
        assert len(seen.fires) == 1
        # A paired remote in step is taken on its first copy.
        assert seen.fires[0] == pytest.approx(0.0, abs=0.005)
        assert list(seen.hits.values()) == [1]
        assert len(seen.calls) == 1
        assert len(seen.pushes) == 1
        assert _kinds(seen) == [
            "long_press_start", "long_press_end", "long_press_start", "long_press_end",
        ]
        # The held stamp was refreshed after the gap, by the press after it.
        held_at = seen.pairing.held[seen.identity.remote] - seen.base
        assert held_at > 2.9

    async def test_an_unpaired_remote_is_not_a_replay_after_the_gap(
        self, fake_hass, caplog
    ):
        """The same for a remote nobody paired, judged by the in-memory
        check: the frame after the gap is held, not a code already heard."""
        seen = await _rolling_run(fake_hass, caplog, paired=False)
        assert seen.pairing is None
        assert _refusals(caplog) == []
        assert len(seen.fires) == 1
        assert list(seen.hits.values()) == [1]
        assert len(seen.calls) == 1
        counter, heard_at = seen.monitor._rf_replay._mc64[seen.identity.remote]
        assert counter == 0x0123
        assert heard_at - seen.base > 2.9
        assert _kinds(seen) == [
            "long_press_start", "long_press_end", "long_press_start", "long_press_end",
        ]


# ---------------------------------------------------------------------------
# The silence that joins a cut burst to the next, to the microsecond
# ---------------------------------------------------------------------------


class _Calls:
    def __init__(self):
        self.presses, self.going_on, self.more = [], [], []


def _assembler_at(loop, going_on=True):
    from custom_components.hair.rf_burst import BurstAssembler

    calls = _Calls()
    assembler = BurstAssembler(
        on_burst=lambda analysis, signal, frames, fp: calls.presses.append(loop.now),
        on_lone=lambda fp: None,
        on_more=lambda fp, opened, last: calls.more.append(opened),
        on_going_on=(
            (lambda fp, opened, last, analysis: calls.going_on.append(opened))
            if going_on else None
        ),
        call_at=loop.call_at,
        now=loop.time,
    )
    return assembler, calls


def _after_a_cut_burst(gap, going_on=True):
    """A burst whose copies run until 0.1 s before its hold cap (so the
    cap cuts it with the key down), then copies again ``gap`` after its
    last one. Returns the assembler's calls and the next burst's
    opening time less the cut burst's last copy.

    The clock sits near zero, where the cut burst's last copy (at
    ``RF_BURST_SILENCE_S``) and the next copy (at twice that) are floats
    whose difference is exactly ``RF_BURST_SILENCE_S``. Near the fake
    loop's usual start (1,000 s) no two clock readings differ by exactly
    that float, so the boundary could not be tested there."""
    from custom_components.hair import rf_frames
    from custom_components.hair.tests.test_rf_always_on import FakeLoop
    from custom_components.hair.tests.test_rf_burst_patience import CODE, _parts

    loop = FakeLoop()
    loop.now = -10.0
    assembler, calls = _assembler_at(loop, going_on)
    parts = _parts(CODE)
    fp = rf_frames.frame_fingerprint(parts[1])
    last = RF_BURST_SILENCE_S
    opened = last - (RF_BURST_HOLD_S - 0.1)
    copies = 28
    for index in range(copies + 1):
        at = last if index == copies else opened + (last - opened) * index / copies
        loop.advance_to(at)
        assembler.add(fp, parts)
    assert len(calls.presses) == 1
    assert loop.now == last
    nxt = last + gap
    loop.advance_to(nxt)
    assert loop.now == nxt
    assembler.add(fp, parts)
    loop.advance_to(nxt + 0.05)
    assembler.add(fp, parts)
    loop.advance_to(nxt + 5.0)
    return calls, nxt - last


class TestTheSilenceAfterACut:
    def test_a_burst_exactly_the_silence_after_is_the_press_going_on(self):
        calls, gap = _after_a_cut_burst(RF_BURST_SILENCE_S)
        assert gap == RF_BURST_SILENCE_S  # the exact boundary, no rounding
        assert len(calls.presses) == 1
        assert calls.going_on == [2 * RF_BURST_SILENCE_S]

    def test_a_burst_a_millisecond_later_is_a_new_press(self):
        calls, gap = _after_a_cut_burst(RF_BURST_SILENCE_S + 0.001)
        assert gap > RF_BURST_SILENCE_S
        assert len(calls.presses) == 2
        assert calls.going_on == []

    def test_a_burst_well_inside_the_silence_goes_on(self):
        calls, _gap = _after_a_cut_burst(RF_BURST_SILENCE_S - 0.1)
        assert len(calls.presses) == 1
        assert len(calls.going_on) == 1

    def test_without_going_on_it_is_more(self):
        """With no ``on_going_on`` the press going on reaches ``on_more``."""
        calls, _gap = _after_a_cut_burst(RF_BURST_SILENCE_S, going_on=False)
        assert len(calls.presses) == 1
        assert calls.going_on == []
        # The next burst's vote, then its later copy, as more of the press.
        assert 2 * RF_BURST_SILENCE_S in calls.more


# ---------------------------------------------------------------------------
# Same code or not
# ---------------------------------------------------------------------------


def _voted(timings):
    from custom_components.hair import rf_frames

    (parts,) = rf_frames.bodied_pieces(rf_frames.split_frames(timings))
    return rf_frames.vote([parts, parts])


def _nudged(index, width):
    """The made-up fan code with one width changed."""
    code = _fan()
    code[index] = width
    return code


class TestSameCode:
    def test_different_buttons_are_not(self):
        from custom_components.hair.rf_burst import _same_code

        high, light = _voted(_fan("high")), _voted(_fan("light"))
        assert high.fingerprint != light.fingerprint
        assert not _same_code(high, light)

    def test_another_fingerprint_is_not_even_with_the_same_frame(self):
        """Stand-ins carrying only what the check reads: the fingerprint
        decides first, whatever the hash and the frame say."""
        from types import SimpleNamespace

        from custom_components.hair.rf_burst import _same_code

        press = _voted(_fan())
        other = SimpleNamespace(
            fingerprint="another", frame_hash=press.frame_hash, frame=list(press.frame)
        )
        assert not _same_code(press, other)
        assert not _same_code(other, press)

    def test_the_same_frame_is(self):
        from custom_components.hair.rf_burst import _same_code

        assert _same_code(_voted(_fan()), _voted(_fan()))

    def test_a_twin_across_a_level_is(self):
        """One short mark read 55 us wide (150 to 205): a level of its own
        for the frame hash, within the twin floor edge for edge."""
        from custom_components.hair.rf_burst import _same_code

        code = _fan()
        assert code[4] == 150
        press, other = _voted(code), _voted(_nudged(4, 205))
        assert press.fingerprint == other.fingerprint
        assert press.frame_hash != other.frame_hash
        assert _same_code(press, other)
        assert _same_code(other, press)

    def test_a_frame_that_is_not_a_twin_is_not(self):
        """One long mark read 600 us wide: still long, so the same
        two-level labels, but too far from 450 us to be the same frame."""
        from custom_components.hair.rf_burst import _same_code

        assert _fan()[2] == 450
        press, other = _voted(_fan()), _voted(_nudged(2, 600))
        assert press.fingerprint == other.fingerprint
        assert press.frame_hash != other.frame_hash
        assert not _same_code(press, other)

    def test_no_frame_is_not_and_does_not_raise(self):
        from types import SimpleNamespace

        from custom_components.hair.rf_burst import _same_code

        press = _voted(_fan())
        broken = SimpleNamespace(
            fingerprint=press.fingerprint, frame_hash="other", frame=None
        )
        assert not _same_code(press, broken)
        assert not _same_code(broken, press)
        empty = SimpleNamespace(
            fingerprint=press.fingerprint, frame_hash="other", frame=[]
        )
        assert not _same_code(empty, press)


# ---------------------------------------------------------------------------
# A known limit: two receivers, one losing the air
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestKnownLimitTwoReceiversOneLosesTheAir:
    async def test_a_hole_on_one_receiver_is_a_second_press(self, fake_hass):
        """A known limit, not a design: each receiver's chain of bursts is
        judged by itself. The second receiver loses a 5 s hold for 0.4 s
        while the first hears it throughout; the second receiver's chain
        ends by silence, and its next burst is a new press there. Today
        that is two fires and two hits; the Button entity still hears one
        hold."""
        code = _fan()
        one = _copies(code, 0.0, 5.0)
        two = [(at + 0.01, c, SECOND) for at, c, _r in one if not 2.5 <= at < 2.9]
        seen = await _run(fake_hass, one + two, trigger_code=code)
        assert len(seen.fires) == 2
        assert list(seen.hits.values()) == [2]
        assert [rid for _at, _fp, rid in seen.calls] == [RID, SECOND, SECOND]
        assert seen.calls[2][0] == pytest.approx(2.934, abs=0.01)
        assert _kinds(seen) == ["long_press_start", "long_press_end"]
