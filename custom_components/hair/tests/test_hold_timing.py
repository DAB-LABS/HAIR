"""Hold timing from a hold receiver: the press tracker fed by both ears.

A hold receiver (hold_ear.py) hands over every repeat of a held button as
it comes. Its frames join the main receiver's press of the same button
(``Sample.ear``), so Held is told while the button is still down, even
for a remote the main receiver only hands over at the release.

- The length is COUNTED: frames heard by the hold receiver, times the
  code's repeat period, plus the last frame. Single arrival gaps are
  never used to time anything; they jitter, and they come in bunches.
- Released comes at the main receiver's capture, or after
  ``HOLD_EAR_QUIET_S`` of quiet when that capture never comes.
- A remote the main receiver hears repeat by repeat (NEC, RC5, RC6)
  ends a grace after its last capture, as without a hold receiver.

The arrival pattern of the 6.8 s hold is the owner's bench (Athom hold
receiver, 12-11), replayed as it came; the frames are made-up shapes.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.hair.const import (
    BUTTON_EVENT_HELD,
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    HOLD_EAR_MAIN_GRACE_S,
    HOLD_EAR_QUIET_S,
)
from custom_components.hair.hold_tracker import HoldTracker, Sample

from . import test_held_buttons as _held
from .test_held_buttons import _manager, _trigger
from .test_hold_tracker import _Clock

PRESSED, HELD, RELEASED = BUTTON_EVENT_PRESSED, BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED

FRAME = 0.054      # one made-up frame on the air
PERIOD = 0.1084    # its repeat period
EAR_IDLE = 0.010   # the hold receiver's idle
MAIN_IDLE = 0.080  # the main receiver's idle

# The bench hold's arrival gaps on the hold receiver, in ms: 64 captures
# over 6.83 s, mean 108.4 ms, single gaps from 53 to 166 ms.
BENCH_GAPS_MS = [
    108.9, 107.4, 120.5, 99.4, 111.9, 151.0, 58.6, 109.9, 109.8, 107.4,
    108.3, 108.4, 112.2, 104.8, 108.2, 108.8, 108.1, 110.4, 130.0, 88.2,
    108.8, 103.9, 165.5, 53.4, 108.2, 134.5, 88.6, 127.1, 84.7, 113.0,
    102.6, 109.1, 108.2, 108.5, 109.2, 115.6, 105.1, 113.6, 153.5, 68.7,
    125.8, 81.0, 123.2, 90.4, 110.4, 105.4, 110.1, 106.9, 110.1, 108.4,
    106.2, 108.6, 123.4, 96.1, 115.9, 97.6, 145.0, 72.6, 108.9, 108.5,
    118.0, 99.3, 106.1,
]
# The main receiver's capture came 72 ms after the hold receiver's last.
BENCH_MAIN_AFTER = 0.072


@pytest.fixture
def bench():
    clock = _Clock()
    events: list[tuple[float, str, str, dict]] = []
    tracker = HoldTracker(
        emit=lambda tid, kind, info: events.append((clock.t, tid, kind, info)),
        call_later=clock.call_later,
        now=clock.now,
    )

    class _Bench:
        def feed(self, sample: Sample, tid: str = "t1", **kw) -> None:
            clock.run_until(sample.at)
            tracker.observe(tid, sample, **kw)

        def run(self, t: float) -> None:
            clock.run_until(t)

        def kinds(self, tid: str = "t1") -> list[str]:
            return [k for _, t, k, _ in events if t == tid]

        def when(self, kind: str, tid: str = "t1") -> float:
            return next(at for at, t, k, _ in events if t == tid and k == kind)

        def info(self, kind: str, tid: str = "t1") -> dict:
            return next(i for _, t, k, i in events if t == tid and k == kind)

    b = _Bench()
    b.clock, b.events, b.tracker = clock, events, tracker
    return b


def _ear(at: float, length: float = FRAME) -> Sample:
    """One frame from the hold receiver, handed over ``EAR_IDLE`` after it ended."""
    end = at - EAR_IDLE
    return Sample(start=end - length, end=end, at=at, receiver="infrared.main", ear=True)


def _main(at: float, frames: int, *, period: float = PERIOD, length: float = FRAME) -> Sample:
    """The main receiver's capture of ``frames`` frames, handed over at ``at``.

    Two or more frames make a capture that repeats (``unit`` is the period).
    """
    end = at - MAIN_IDLE
    on_air = (frames - 1) * period + length
    return Sample(
        start=end - on_air, end=end, at=at,
        unit=period if frames >= 2 else None, receiver="infrared.main",
    )


def _bench_arrivals(first: float = 1.0) -> list[float]:
    out = [first]
    for gap in BENCH_GAPS_MS:
        out.append(out[-1] + gap / 1000)
    return out


def _true_length(frames: int) -> float:
    return (frames - 1) * PERIOD + FRAME


class TestTheBenchHold:
    """The 6.8 s hold as the bench delivered it."""

    def test_one_press_held_live_released_at_the_main_capture(self, bench):
        arrivals = _bench_arrivals()
        for at in arrivals:
            bench.feed(_ear(at))
        main_at = arrivals[-1] + BENCH_MAIN_AFTER
        bench.feed(_main(main_at, frames=4))
        bench.run(main_at + 5)
        assert bench.kinds() == [HELD, RELEASED]
        # Held about half a second in, while the button is down.
        assert bench.when(HELD) - arrivals[0] == pytest.approx(0.5, abs=0.15)
        assert bench.when(HELD) < arrivals[-1]
        # Released at the main capture, not a release gap later.
        assert bench.when(RELEASED) == pytest.approx(main_at + HOLD_EAR_MAIN_GRACE_S)
        info = bench.info(RELEASED)
        assert info["heard_live"] is True
        assert info["receiver"] == "infrared.main"

    def test_the_length_is_counted_not_timed(self, bench):
        arrivals = _bench_arrivals()
        for at in arrivals:
            bench.feed(_ear(at))
        bench.feed(_main(arrivals[-1] + BENCH_MAIN_AFTER, frames=4))
        bench.run(arrivals[-1] + 5)
        # 64 frames: 63 periods and one frame, within one frame.
        assert bench.info(RELEASED)["duration_s"] == pytest.approx(
            _true_length(64), abs=FRAME
        )


def _bunched(frames: int, every: float, first: float = 1.0) -> list[float]:
    """Each frame's arrival when a board hands them over in bunches: every
    frame on the air at ``PERIOD``, delivered at the next tick of ``every``."""
    out = []
    for i in range(frames):
        ready = first + i * PERIOD
        ticks = -(-(ready - first) // every)  # ceil
        out.append(max(ready, first + ticks * every) + 0.002 * (i % 5))
    return out


class TestBunchedDelivery:
    @pytest.mark.parametrize("every", [0.54, 1.0])
    def test_a_bunch_gap_is_not_a_release(self, bench, every):
        arrivals = _bunched(60, every)
        for at in arrivals:
            bench.feed(_ear(at))
        main_at = arrivals[-1] + BENCH_MAIN_AFTER
        bench.feed(_main(main_at, frames=4))
        bench.run(main_at + 5)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.when(RELEASED) == pytest.approx(main_at + HOLD_EAR_MAIN_GRACE_S)

    @pytest.mark.parametrize("every", [0.54, 1.0])
    def test_a_bunched_hold_has_its_true_length(self, bench, every):
        arrivals = _bunched(60, every)
        for at in arrivals:
            bench.feed(_ear(at))
        bench.feed(_main(arrivals[-1] + BENCH_MAIN_AFTER, frames=4))
        bench.run(arrivals[-1] + 5)
        # The period comes from the main capture's repeats; the bunches
        # change nothing.
        assert bench.info(RELEASED)["duration_s"] == pytest.approx(
            _true_length(60), abs=FRAME
        )


class TestTheMainCaptureNeverComes:
    def test_released_after_the_quiet(self, bench):
        arrivals = _bench_arrivals()
        for at in arrivals:
            bench.feed(_ear(at))
        bench.run(arrivals[-1] + 5)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.when(RELEASED) == pytest.approx(arrivals[-1] + HOLD_EAR_QUIET_S)

    def test_the_length_is_still_counted(self, bench):
        arrivals = _bench_arrivals()
        for at in arrivals:
            bench.feed(_ear(at))
        bench.run(arrivals[-1] + 5)
        # No main capture to read the period from: the hold receiver's own
        # frames, first to last arrival, give it.
        assert bench.info(RELEASED)["duration_s"] == pytest.approx(
            _true_length(64), abs=FRAME
        )

    def test_a_gap_under_the_quiet_keeps_the_press(self, bench):
        # Nearly a second with nothing, then more frames: one press.
        bench.feed(_ear(1.0))
        bench.feed(_ear(1.1084))
        bench.feed(_ear(1.1084 + HOLD_EAR_QUIET_S - 0.05))
        bench.run(10)
        assert bench.kinds().count(RELEASED) + bench.kinds().count(PRESSED) == 1


class TestTaps:
    def test_a_tap_of_one_frame(self, bench):
        bench.feed(_ear(1.0))
        main_at = 1.0 + 0.070
        bench.feed(_main(main_at, frames=1))
        bench.run(5)
        assert bench.kinds() == [PRESSED]
        assert bench.when(PRESSED) == pytest.approx(main_at + HOLD_EAR_MAIN_GRACE_S)
        assert bench.info(PRESSED)["duration_s"] == pytest.approx(FRAME, abs=0.05)

    def test_a_tap_of_two_frames(self, bench):
        bench.feed(_ear(1.0))
        bench.feed(_ear(1.0 + PERIOD))
        main_at = 1.0 + PERIOD + 0.070
        bench.feed(_main(main_at, frames=2))
        bench.run(5)
        assert bench.kinds() == [PRESSED]
        assert bench.when(PRESSED) == pytest.approx(main_at + HOLD_EAR_MAIN_GRACE_S)

    def test_a_tap_the_main_receiver_missed(self, bench):
        bench.feed(_ear(1.0))
        bench.run(5)
        assert bench.kinds() == [PRESSED]
        assert bench.when(PRESSED) == pytest.approx(1.0 + HOLD_EAR_QUIET_S)

    def test_two_taps_a_second_apart_are_two_presses(self, bench):
        for first in (1.0, 2.0):
            bench.feed(_ear(first))
            bench.feed(_main(first + 0.070, frames=1))
        bench.run(5)
        assert bench.kinds() == [PRESSED, PRESSED]


def _tap_deliveries(frames: int, start: float, every: float, phase: float):
    """A tap of ``frames`` frames as a bunching board hands it over: each
    message at the first tick (every ``every`` s, from ``phase``) after it
    is ready, in the order made. Times read back from arrival, as
    ``sample_from_timings`` does."""
    ends = [start + i * PERIOD + FRAME for i in range(frames)]
    ready = [(end + EAR_IDLE, "ear") for end in ends]
    ready.append((ends[-1] + MAIN_IDLE, "main"))
    out = []
    for when, kind in sorted(ready):
        ticks = -(-(when - phase) // every)
        at = max(when, phase + ticks * every)
        out.append(_ear(at) if kind == "ear" else _main(at, frames=frames))
    return out


class TestBunchedTaps:
    """A tap whose frames land in different bunches is still a tap: Held is
    decided on the counted length, never on arrival times."""

    @pytest.mark.parametrize("every", [0.25, 0.54, 1.0])
    @pytest.mark.parametrize("frames", [1, 2, 3])
    def test_a_tap_is_one_pressed_at_every_phase(self, bench, every, frames):
        for k in range(40):
            start = 10.0 * (k + 1)
            for sample in _tap_deliveries(frames, start, every, phase=k * every / 40):
                bench.feed(sample, tid=f"t{k}")
            bench.run(start + 5)
            assert bench.kinds(f"t{k}") == [PRESSED], (every, frames, k)
            assert bench.info(PRESSED, f"t{k}")["duration_s"] <= _true_length(frames) + FRAME


class TestFastDoubleTaps:
    """A hold receiver's frame continues a press only within about one
    repeat period of the main capture, so a second tap right after the
    first is a press of its own."""

    @pytest.mark.parametrize("gap", [0.25, 0.30, 0.35])
    @pytest.mark.parametrize("frames", [1, 2])
    def test_two_taps_are_two_presses(self, bench, gap, frames):
        for start in (1.0, 1.0 + gap + (frames - 1) * PERIOD):
            end = start + (frames - 1) * PERIOD + FRAME
            for i in range(frames):
                bench.feed(_ear(start + i * PERIOD + FRAME + EAR_IDLE))
            bench.feed(_main(end + MAIN_IDLE, frames=frames))
        bench.run(10)
        assert bench.kinds() == [PRESSED, PRESSED]


class TestAFrameTheHoldReceiverMissed:
    def test_the_main_capture_is_the_least_it_was(self, bench):
        # The hold receiver heard one frame of three; the main capture
        # holds all three.
        bench.feed(_ear(1.0))
        main_at = 1.0 + 2 * PERIOD + 0.070
        bench.feed(_main(main_at, frames=3))
        bench.run(5)
        assert bench.info(PRESSED)["duration_s"] == pytest.approx(
            _true_length(3), abs=0.05
        )


class TestAMainCaptureMidHold:
    def test_more_frames_after_it_keep_one_press(self, bench):
        # A main receiver that hands a full buffer over before the release:
        # the hold receiver's next frame says the button is still down.
        arrivals = [1.0 + i * PERIOD for i in range(30)]
        for i, at in enumerate(arrivals):
            bench.feed(_ear(at))
            if i == 5:
                bench.feed(_main(at + 0.070, frames=4))
        main_at = arrivals[-1] + 0.070
        bench.feed(_main(main_at, frames=4))
        bench.run(10)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.when(RELEASED) == pytest.approx(main_at + HOLD_EAR_MAIN_GRACE_S)
        assert bench.info(RELEASED)["duration_s"] == pytest.approx(
            _true_length(30), abs=FRAME
        )


class TestARemoteTheMainReceiverHearsLive:
    """NEC: the main receiver hands over each repeat on its own, so the
    press ends a grace after its last capture, as without a hold receiver."""

    def _nec_hold(self, bench, repeats: int) -> float:
        t = 1.0
        bench.feed(_ear(t, length=0.067))
        bench.feed(_main(t + 0.070, frames=1, length=0.067))
        for _ in range(repeats):
            t += PERIOD
            bench.feed(_ear(t, length=0.012))
            bench.feed(_main(t + 0.070, frames=1, length=0.012))
        return t + 0.070

    def test_held_and_released_as_without_a_hold_receiver(self, bench):
        last_at = self._nec_hold(bench, 20)
        bench.run(last_at + 5)
        assert bench.kinds() == [HELD, RELEASED]
        # The ordinary release gap, a quarter of a second or so, not the
        # hold receiver's quiet.
        assert bench.when(RELEASED) - last_at < HOLD_EAR_QUIET_S / 2

    def test_a_tap(self, bench):
        last_at = self._nec_hold(bench, 1)
        bench.run(last_at + 5)
        assert bench.kinds() == [PRESSED]
        assert bench.when(PRESSED) - last_at < HOLD_EAR_QUIET_S / 2


class TestWithoutAHoldReceiver:
    def test_a_main_capture_alone_is_unchanged(self, bench):
        # A whole Samsung hold in one capture, as before PR 2: Held on
        # arrival, Released one release gap later, the capture's length.
        main_at = 5.0
        bench.feed(_main(main_at, frames=30))
        bench.run(main_at + 5)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.when(HELD) == pytest.approx(main_at)
        assert bench.info(RELEASED)["heard_live"] is False


# --- the trigger manager: the hold receiver's doors ---------------------------

mock_hass = _held.mock_hass
store = _held.store

EAR_ID = "infrared.bench_ir_hold_receiver"
MAIN_ID = "infrared.bench_ir_proxy_receiver"


def _ear_frame(manager, clock, tm, at, *, fp="fp1", code="0000 0001", length=FRAME):
    clock.run_until(at)
    tm.t = at
    end = at - EAR_IDLE
    return manager.on_hold_ear_frame(
        EAR_ID, MAIN_ID, fp, protocol="pronto", code=code,
        sample=Sample(start=end - length, end=end, at=at),
    )


def _ear_ditto(manager, clock, tm, at):
    clock.run_until(at)
    tm.t = at
    end = at - EAR_IDLE
    manager.on_hold_ear_ditto(EAR_ID, MAIN_ID, Sample(start=end - 0.012, end=end, at=at))


def _main_cap(manager, clock, tm, at, frames):
    clock.run_until(at)
    tm.t = at
    return manager.on_signal_captured(
        "fp1", "pronto", "0000 0001", receiver_entity_id=MAIN_ID,
        hold_sample=_main(at, frames),
    )


class TestTheTriggerManager:
    def test_a_hold_is_held_live_and_released_at_the_main_capture(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        trigger = _trigger()
        store.add_trigger(trigger)
        t0 = tm.t
        for k in range(30):
            assert _ear_frame(manager, clock, tm, t0 + PERIOD * k) == [trigger.id]
        # Held while the button is down, before the main receiver says a word.
        assert [kind for _, kind in presses] == [HELD]
        assert fires == []
        main_at = t0 + PERIOD * 29 + 0.070
        _main_cap(manager, clock, tm, main_at, frames=4)
        clock.run_until(main_at + 5)
        assert [kind for _, kind in presses] == [HELD, RELEASED]
        released = manager.datas[-1]
        assert released["receiver_entity_id"] == MAIN_ID
        assert released["heard_live"] is True
        assert released["duration_s"] == pytest.approx(_true_length(30), abs=FRAME)
        # The main capture fires the Signal entity once, as it always has.
        assert fires == [trigger.id]

    def test_without_the_main_capture_it_is_released_after_the_quiet(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        for k in range(30):
            _ear_frame(manager, clock, tm, t0 + PERIOD * k)
        last = t0 + PERIOD * 29
        clock.run_until(last + HOLD_EAR_QUIET_S - 0.1)
        assert [kind for _, kind in presses] == [HELD]
        clock.run_until(last + 5)
        assert [kind for _, kind in presses] == [HELD, RELEASED]

    def test_its_frames_never_fire_count_or_open_the_fire_window(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, _presses, fires = _manager(mock_hass, store, monkeypatch)
        trigger = _trigger(min_hits=2)
        store.add_trigger(trigger)
        for _ in range(5):
            _ear_frame(manager, clock, tm, tm.t + 2.0)
        assert fires == []
        assert manager._recent_fires == {}
        assert trigger.id not in manager._hit_states

    def test_the_main_receivers_scope_decides(self, mock_hass, store, monkeypatch):
        manager, clock, tm, _presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger("Kitchen only", receiver_entity_ids=["infrared.kitchen"]))
        main_scoped = _trigger("Bench", receiver_entity_ids=[MAIN_ID])
        main_scoped.signal_fingerprint = "fp2"
        main_scoped.code = "0000 0002"
        store.add_trigger(main_scoped)
        assert _ear_frame(manager, clock, tm, tm.t + 0.1) == []
        assert _ear_frame(manager, clock, tm, tm.t + 0.1, fp="fp2", code="0000 0002") == [
            main_scoped.id
        ]

    def test_a_frame_no_trigger_knows_is_dropped(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        assert _ear_frame(manager, clock, tm, tm.t + 0.1, fp="nobody", code="0000 0009") == []
        clock.run_until(tm.t + 5)
        assert presses == []

    def test_its_dittos_continue_its_frames_press(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _ear_frame(manager, clock, tm, t0, length=0.067)
        for k in range(1, 20):
            _ear_ditto(manager, clock, tm, t0 + PERIOD * k)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [HELD, RELEASED]
        assert manager.datas[-1]["receiver_entity_id"] == MAIN_ID

    def test_a_ditto_after_another_frame_continues_nothing(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _ear_frame(manager, clock, tm, t0, length=0.067)
        _ear_frame(manager, clock, tm, t0 + 0.2, fp="nobody", code="0000 0009")
        for k in range(3, 20):
            _ear_ditto(manager, clock, tm, t0 + PERIOD * k)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [PRESSED]

    def test_an_echo_takes_its_dittos_too(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _ear_frame(manager, clock, tm, t0, length=0.067)
        manager.hold_ear_echo(EAR_ID)
        for k in range(2, 20):
            _ear_ditto(manager, clock, tm, t0 + PERIOD * k)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [PRESSED]

    def test_a_tracker_error_never_escapes(self, mock_hass, store, monkeypatch):
        manager, clock, tm, _presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        manager._holds = MagicMock()
        manager._holds.observe.side_effect = RuntimeError("boom")
        _ear_frame(manager, clock, tm, tm.t + 0.1)
        _ear_ditto(manager, clock, tm, tm.t + 0.2)
