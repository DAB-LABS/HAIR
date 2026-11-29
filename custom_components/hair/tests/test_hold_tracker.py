"""Held buttons, phase 1: hold_tracker decides Once, Held and Released.

Every timing here is written by hand against the rule in the module:
held once the signal has been on the air for max(500 ms, 4 x the first
capture or its repeat period); over after a release gap of 2.5 x the
median frame gap, between 250 ms and 1 s; Released at 30 s. No real
remote's code is used: the frames are shapes with leaders and bits.
"""
from __future__ import annotations

import pytest

from custom_components.hair.const import (
    BUTTON_EVENT_HELD,
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    HOLD_TIMEOUT_S,
)
from custom_components.hair.hold_tracker import (
    HoldTracker,
    Sample,
    hold_threshold,
    release_gap,
    repeat_period_us,
    sample_from_timings,
)

PRESSED, HELD, RELEASED = BUTTON_EVENT_PRESSED, BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED
IDLE = 0.080  # an ESPHome receiver on HAIR's configs


class _Handle:
    def __init__(self, clock: _Clock, when: float, fn) -> None:
        self.clock, self.when, self.fn, self.cancelled = clock, when, fn, False

    def cancel(self) -> None:
        self.cancelled = True


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0
        self.timers: list[_Handle] = []

    def now(self) -> float:
        return self.t

    def call_later(self, delay: float, fn) -> _Handle:
        handle = _Handle(self, self.t + delay, fn)
        self.timers.append(handle)
        return handle

    def run_until(self, t: float) -> None:
        while True:
            due = [h for h in self.timers if not h.cancelled and h.when <= t]
            if not due:
                break
            handle = min(due, key=lambda h: h.when)
            self.timers.remove(handle)
            self.t = handle.when
            handle.fn()
        self.t = t


@pytest.fixture
def bench():
    clock = _Clock()
    events: list[tuple[float, str, str]] = []
    infos: list[dict] = []
    tracker = HoldTracker(
        emit=lambda tid, kind, info: (
            events.append((clock.t, tid, kind)), infos.append(info)
        ),
        call_later=clock.call_later,
        now=clock.now,
    )

    class _Bench:
        def feed(self, sample: Sample, tid: str = "t1", **kw) -> None:
            clock.run_until(sample.at)
            tracker.observe(tid, sample, **kw)

        def kinds(self, tid: str = "t1") -> list[str]:
            return [k for _, t, k in events if t == tid]

        def at(self, kind: str, tid: str = "t1") -> float:
            return next(when for when, t, k in events if t == tid and k == kind)

    b = _Bench()
    b.clock, b.events, b.tracker, b.infos = clock, events, tracker, infos
    return b


def _frame(start: float, length: float, idle: float = IDLE) -> Sample:
    """One capture on a receiver that splits frames."""
    return Sample(start=start, end=start + length, at=start + length + idle)


# --- shapes, in signed microseconds -----------------------------------------

def _bits(n: int, one_every: int = 3) -> list[int]:
    out: list[int] = []
    for i in range(n):
        out += [560, -1690 if i % one_every == 0 else -560]
    return out


def _tv_frame() -> list[int]:
    """A 32-bit frame with a 4.5 ms leader: about 55 ms on the air."""
    return [4500, -4500, *_bits(32), 560]


def _train(frame: list[int], gap_us: int, count: int, idle_us: int = 80_000) -> list[int]:
    out: list[int] = []
    for i in range(count):
        out += frame
        out.append(-(gap_us if i < count - 1 else idle_us))
    return out


def _duration(values: list[int]) -> float:
    return sum(abs(v) for v in values) / 1e6


def _ac_message() -> list[int]:
    """Two parts with a 35 ms pause inside, about 300 ms in all."""
    part_a = [3400, -1700, *_bits(40, one_every=2), 430]
    part_b = [3400, -1700, *_bits(120, one_every=5), 430]
    return [*part_a, -35_000, *part_b]


# --- the rule's numbers -----------------------------------------------------

class TestTheNumbers:
    def test_threshold_is_half_a_second_for_short_codes(self):
        assert hold_threshold(0.068) == pytest.approx(0.5)
        assert hold_threshold(0.120) == pytest.approx(0.5)

    def test_threshold_scales_with_a_long_first_capture(self):
        assert hold_threshold(0.300) == pytest.approx(1.2)

    def test_release_gap_floor_factor_and_cap(self):
        assert release_gap([]) == pytest.approx(0.25)
        assert release_gap([0.045, 0.045]) == pytest.approx(0.25)
        assert release_gap([0.108, 0.108, 0.108]) == pytest.approx(0.27)
        assert release_gap([2.0]) == pytest.approx(1.0)

    def test_release_gap_covers_a_long_codes_own_pause(self):
        assert release_gap([], unit=0.330) == pytest.approx(0.495)
        assert release_gap([], unit=0.068) == pytest.approx(0.25)


# --- reading a capture ------------------------------------------------------

class TestReadingACapture:
    def test_trailing_space_is_the_receivers_idle(self):
        s = sample_from_timings([9000, -4500, 560, -80_000], at=10.0)
        assert s.end == pytest.approx(10.0 - 0.080)
        assert s.start == pytest.approx(s.end - 0.01406)

    def test_no_trailing_space_ends_on_arrival(self):
        s = sample_from_timings([9000, -4500, 560], at=10.0)
        assert s.end == pytest.approx(10.0)

    def test_a_single_frame_does_not_repeat(self):
        assert repeat_period_us(_tv_frame()) is None
        s = sample_from_timings([*_tv_frame(), -80_000], at=1.0)
        assert s.unit is None
        assert s.unit_len == pytest.approx(_duration(_tv_frame()))

    def test_a_repeating_frame_gives_its_period(self):
        train = _train(_tv_frame(), 47_000, 6)
        period = repeat_period_us(train[:-1])
        assert period == pytest.approx(sum(abs(v) for v in _tv_frame()) + 47_000)

    def test_one_ac_message_does_not_repeat_by_its_parts(self):
        assert repeat_period_us(_ac_message()) is None

    def test_an_ac_message_sent_three_times_repeats_at_the_message(self):
        train = _train(_ac_message(), 40_000, 3)
        period = repeat_period_us(train[:-1])
        assert period == pytest.approx(sum(abs(v) for v in _ac_message()) + 40_000)

    def test_nec_style_frame_then_dittos_repeats_at_the_ditto(self):
        ditto = [9000, -2250, 560]
        frame = [9000, -4500, *_bits(32), 560]
        values = [*frame, -40_000]
        for _ in range(6):
            values += [*ditto, -96_000]
        period = repeat_period_us(values[:-1])
        assert period == pytest.approx(9000 + 2250 + 560 + 96_000)


# --- taps -------------------------------------------------------------------

class TestTaps:
    def test_a_one_frame_tap_is_pressed_a_release_gap_later(self, bench):
        bench.feed(_frame(0.0, 0.068))
        bench.clock.run_until(5.0)
        assert bench.kinds() == [PRESSED]
        assert bench.at(PRESSED) == pytest.approx(0.068 + IDLE + 0.25)

    def test_a_tap_with_a_few_natural_repeats_is_pressed(self, bench):
        for k in range(3):  # 3 frames, 108 ms apart: 330 ms in all
            bench.feed(_frame(0.108 * k, 0.068))
        bench.clock.run_until(5.0)
        assert bench.kinds() == [PRESSED]


# --- live holds -------------------------------------------------------------

class TestLiveHolds:
    def _nec_hold(self, bench, seconds: float) -> float:
        # The frame and its first ditto arrive as one capture (40 ms
        # pause, under the 80 ms idle), then one capture per ditto.
        bench.feed(Sample(start=0.0, end=0.120, at=0.200))
        k, last_end = 2, 0.120
        while 0.108 * k + 0.012 <= seconds:
            start = 0.108 * k
            bench.feed(_frame(start, 0.012))
            last_end = start + 0.012
            k += 1
        return last_end

    def test_nec_hold_is_held_then_released(self, bench):
        last_end = self._nec_hold(bench, 2.0)
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]
        # Held on the first ditto that ends past 500 ms of air.
        assert 0.5 <= bench.at(HELD) - IDLE <= 0.5 + 0.108 + 0.012
        assert bench.at(RELEASED) == pytest.approx(last_end + IDLE + 0.27)

    def test_nothing_between_held_and_released(self, bench):
        self._nec_hold(bench, 3.0)
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]

    def test_whole_frame_repeater_on_a_splitting_receiver(self, bench):
        # 26 ms frames every 45 ms, on a 10 ms receiver.
        k = 0
        while 0.045 * k + 0.026 <= 2.0:
            bench.feed(_frame(0.045 * k, 0.026, idle=0.010))
            k += 1
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]

    def test_one_dropped_ditto_keeps_the_hold(self, bench):
        bench.feed(Sample(start=0.0, end=0.120, at=0.200))
        for k in [2, 3, 4, 5, 6, 8, 9, 10]:  # 7 is lost: a 216 ms gap
            bench.feed(_frame(0.108 * k, 0.012))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]

    def test_two_dropped_dittos_in_a_row_end_it(self, bench):
        bench.feed(Sample(start=0.0, end=0.120, at=0.200))
        for k in [2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14]:  # 7 and 8 lost
            bench.feed(_frame(0.108 * k, 0.012))
        bench.clock.run_until(10.0)
        # 324 ms is past the 270 ms release gap: the hold ended, and
        # what came after is a hold of its own.
        assert bench.kinds() == [HELD, RELEASED, HELD, RELEASED]
        assert bench.at(RELEASED) < 0.108 * 9 + 0.012 + IDLE


# --- air conditioners: natural repeats never hold ---------------------------

class TestAirConditioners:
    def test_three_messages_as_three_captures_stay_pressed(self, bench):
        for k in range(3):  # 330 ms messages, 100 ms pauses
            bench.feed(_frame(0.430 * k, 0.330))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [PRESSED]

    def test_three_messages_merged_into_one_capture_stay_pressed(self, bench):
        train = _train(_ac_message(), 40_000, 3)
        bench.feed(sample_from_timings(train, at=_duration(train)))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [PRESSED]

    def test_one_merged_message_is_pressed(self, bench):
        values = [*_ac_message(), -80_000]
        bench.feed(sample_from_timings(values, at=_duration(values)))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [PRESSED]

    def test_the_4x_boundary(self, bench):
        # First capture 200 ms: T is 800 ms.
        bench.feed(_frame(0.0, 0.200))
        bench.feed(_frame(0.290, 0.200))
        bench.feed(_frame(0.599, 0.200))  # air ends at 799 ms
        bench.clock.run_until(10.0)
        assert bench.kinds() == [PRESSED]

    def test_the_4x_boundary_reached(self, bench):
        bench.feed(_frame(0.0, 0.200))
        bench.feed(_frame(0.290, 0.200))
        bench.feed(_frame(0.600, 0.200))  # air ends at 800 ms
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]


# --- receivers that merge a hold --------------------------------------------

class TestMergedHolds:
    def test_a_merged_short_press_is_pressed(self, bench):
        train = _train(_tv_frame(), 47_000, 4)  # about 0.4 s
        bench.feed(sample_from_timings(train, at=_duration(train)))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [PRESSED]

    def test_a_merged_hold_is_held_on_arrival_then_released(self, bench):
        train = _train(_tv_frame(), 47_000, 8)  # about 0.8 s
        at = _duration(train)
        bench.feed(sample_from_timings(train, at=at))
        assert bench.kinds() == [HELD]
        assert bench.at(HELD) == pytest.approx(at)
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.at(RELEASED) == pytest.approx(at + 0.25)

    def test_a_capture_cut_at_the_buffer_is_still_a_hold(self, bench):
        train = _train(_tv_frame(), 47_000, 14)
        cut = [*train[:768], -80_000]  # 384 pairs, then the silence
        bench.feed(sample_from_timings(cut, at=_duration(cut)))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]


# --- radio bursts cut by the hold cap ---------------------------------------

class TestCutBursts:
    def test_a_held_fob_through_bursts(self, bench):
        bench.feed(Sample(start=0.0, end=1.49, at=1.5, next_within=1.5, unit=0.05))
        assert bench.kinds() == [HELD]
        bench.feed(Sample(start=1.5, end=2.99, at=3.0, next_within=1.5, unit=0.05))
        bench.feed(Sample(start=3.0, end=3.60, at=3.80, unit=0.05))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.at(RELEASED) == pytest.approx(3.80 + 0.25)

    def test_the_gap_after_a_cut_burst_is_not_a_repeat_gap(self, bench):
        bench.feed(Sample(start=0.0, end=1.49, at=1.5, next_within=1.5, unit=0.05))
        bench.feed(Sample(start=1.5, end=2.99, at=3.0, unit=0.05))
        bench.clock.run_until(10.0)
        # One release gap after it, not 2.5 x the 1.5 s delivery cadence.
        assert bench.at(RELEASED) == pytest.approx(3.0 + 0.25)


# --- jitter, two receivers, cues, the hard stop -----------------------------

class TestEdges:
    def test_wifi_jitter_never_releases_mid_run(self, bench):
        gaps_ms = [25, 113, 9, 82, 16, 63, 43, 76, 41, 57, 66, 39]
        end = 0.040
        bench.feed(Sample(start=0.0, end=end, at=end + 0.03))
        for g in gaps_ms:
            end += g / 1000
            bench.feed(Sample(start=end - 0.040, end=end, at=end + 0.03))
        assert RELEASED not in bench.kinds()
        assert PRESSED not in bench.kinds()

    def test_two_receivers_hearing_one_hold_give_one_of_each(self, bench):
        k = 0
        while 0.108 * k <= 2.0:
            bench.feed(_frame(0.108 * k, 0.012))
            bench.feed(_frame(0.108 * k, 0.012, idle=0.100))
            k += 1
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]

    def test_a_cue_ends_the_open_press(self, bench):
        bench.feed(_frame(0.0, 0.068))
        bench.feed(_frame(0.200, 0.068), new_press=True)
        bench.clock.run_until(10.0)
        assert bench.kinds() == [PRESSED, PRESSED]

    def test_the_hard_stop(self, bench):
        k = 0
        while 0.108 * k <= 35.0:
            bench.feed(_frame(0.108 * k, 0.012))
            k += 1
        bench.clock.run_until(40.0)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.at(RELEASED) - bench.at(HELD) == pytest.approx(HOLD_TIMEOUT_S)
        # And the next press, after a release gap, is a press again.
        bench.feed(_frame(41.0, 0.068))
        bench.clock.run_until(45.0)
        assert bench.kinds() == [HELD, RELEASED, PRESSED]

    def test_triggers_are_tracked_apart(self, bench):
        bench.feed(_frame(0.0, 0.068), tid="a")
        bench.feed(_frame(0.010, 0.068), tid="b")
        bench.clock.run_until(5.0)
        assert bench.kinds("a") == [PRESSED]
        assert bench.kinds("b") == [PRESSED]

    def test_forget_drops_a_press_without_a_word(self, bench):
        bench.feed(_frame(0.0, 0.068))
        bench.tracker.forget("t1")
        bench.clock.run_until(5.0)
        assert bench.kinds() == []

    def test_shutdown_drops_everything(self, bench):
        bench.feed(_frame(0.0, 0.068))
        bench.tracker.shutdown()
        bench.clock.run_until(5.0)
        assert bench.kinds() == []
        assert bench.tracker.open_count == 0


# --- what each event says, and the release-gap fix -------------------------

class TestEventInfo:
    def test_pressed_carries_the_receiver_and_duration(self, bench):
        bench.feed(Sample(start=0.0, end=0.068, at=0.148, receiver="infrared.a"))
        bench.clock.run_until(5.0)
        assert bench.infos == [
            {"receiver": "infrared.a", "duration_s": 0.1, "heard_live": False},
        ]

    def test_held_names_the_receiver_and_released_says_live(self, bench):
        bench.feed(Sample(start=0.0, end=0.120, at=0.200, receiver="infrared.a"))
        for k in range(2, 20):
            s = 0.108 * k
            bench.feed(Sample(start=s, end=s + 0.012, at=s + 0.092, receiver="infrared.b"))
        bench.clock.run_until(10.0)
        held, released = bench.infos
        assert held == {"receiver": "infrared.a"}
        assert released["receiver"] == "infrared.a"  # the first, kept
        assert released["heard_live"] is True
        assert released["duration_s"] == pytest.approx(0.108 * 19 + 0.012, abs=0.05)

    def test_a_hold_seen_only_at_the_release_is_not_live(self, bench):
        train = _train(_tv_frame(), 47_000, 8)
        bench.feed(sample_from_timings(train, at=_duration(train)))
        bench.clock.run_until(10.0)
        assert bench.infos[-1]["heard_live"] is False


class TestTheReleaseGapFix:
    def test_three_merged_captures_release_after_the_floor(self, bench):
        """A hold that reaches HAIR as three captures, each already holding
        repeats, 200 ms apart. The gaps between them are the receiver's
        delivery cadence, not the remote's repeat, so they are left out
        and the 0.25 s floor applies: Released at the last arrival plus
        0.25 s, not plus 2.5 x 0.2 s."""
        train = _train(_tv_frame(), 47_000, 4)  # repeats, about 0.43 s
        arrivals = [1.000, 1.200, 1.400]
        for at in arrivals:
            bench.feed(sample_from_timings(train, at=at))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]
        assert bench.at(RELEASED) == pytest.approx(arrivals[-1] + 0.25)

    def test_single_frame_captures_keep_their_measured_gap(self, bench):
        """Captures of one frame each: their gaps are the remote's own, so
        the release gap still follows them (2.5 x 0.2 s here)."""
        for k in range(6):
            bench.feed(_frame(0.200 * k, 0.060))
        bench.clock.run_until(10.0)
        assert bench.kinds() == [HELD, RELEASED]
        last_at = 0.200 * 5 + 0.060 + IDLE
        assert bench.at(RELEASED) == pytest.approx(last_at + 0.5)
