"""Held buttons: when a press was a tap, and when it was held.

Every trigger has a Button entity beside it (event.py) whose events
are Home Assistant's standard button types, shown as Pressed, Held and
Released:

- ``single_press`` (Pressed): a press that ended before it was held;
- ``long_press_start`` (Held): the press has been on the air long
  enough to be a hold, sent once while it still is;
- ``long_press_end`` (Released): a held press ended.

Between Held and Released nothing else is sent, because Home
Assistant ends its own hold (and its Interval repeats) on ANY new event
of the entity.

TIMING ALONE. Nothing here knows a protocol. Each capture that matched
a trigger arrives as a ``Sample``: when its signal began, when it was
last on the air, and when it arrived. Captures of one press are joined
by time, per trigger id across receivers (the key the trigger's fire
window already uses, for the same reasons: one press heard by two
receivers, and a code whose identity tier flips between frames).

- **Held** once the signal has been on the air for ``T = max(HOLD_MIN_S,
  HOLD_FIRST_FACTOR x U)``, where ``U`` is the press's first capture, or
  that capture's own repeat period when it holds a repeating code (a
  receiver that merged a hold into one capture; ``repeat_period_us``).
  Frame driven: Held is sent when a capture arrives that takes the
  press past ``T``, never by a timer, so a press that ends just short
  of ``T`` is never called held. An air conditioner message of about
  300 ms, sent two or three times by its handset, has a ``T`` past a
  second and stays Pressed.
- **Over** when nothing has arrived for the release gap ``R``:
  ``HOLD_RELEASE_FACTOR`` times the median gap between the press's
  frames (a gap after a capture that already held several repeats is
  the receiver's delivery cadence and is left out), and at least
  ``HOLD_UNIT_PAUSE_FACTOR`` times ``U`` (a long message sent again
  after a pause is one press), inside
  ``[HOLD_RELEASE_MIN_S, HOLD_RELEASE_MAX_S]``. Then Released if it
  was held, otherwise Pressed.
- **A receiver that waits for silence** (an ESPHome board at 80 ms
  ``idle``, against a remote that repeats faster) hands a whole hold
  over as one capture after the button is let go. That capture is long
  enough on its own, so it is Held on arrival and Released one release
  gap later: late, but right.
- **A capture cut by a hold cap** (a radio burst that reached
  ``RF_BURST_HOLD_S`` with the key still down) says how soon the next
  one is due, and the release gap waits that much longer.
- **Hard stop**: Released at ``HOLD_TIMEOUT_S`` after Held, as Home
  Assistant times out; the press then stays silent until a release gap.

A HOLD RECEIVER (hold_ear.py) hands over every repeat of a held button
as it comes, ahead of the main receiver. Its frames (``Sample.ear``)
join the main receiver's press of the same button, so Held is told
while the button is down even for a remote the main receiver hands over
only at the release. For such a press:

- **The length is counted**: the frames the hold receiver heard, times
  the code's repeat period, plus the last frame. The period is the main
  capture's own (``repeat_period_us``) when it holds repeats, otherwise
  the hold receiver's first-to-last arrival over its frames, at most
  ``HOLD_EAR_PERIOD_MAX_S``. Single arrival gaps time nothing: they
  jitter by tens of milliseconds, and a board can hand a long hold over
  in bunches. Held is decided on that counted length too, never on the
  frames' span read back from their arrivals, so frames of one tap that
  land in different bunches stay a tap.
- **Over** at the first of: the main receiver's capture, plus
  ``HOLD_EAR_MAIN_GRACE_S``; or ``HOLD_EAR_QUIET_S`` with nothing from
  the hold receiver, when that capture never comes. A frame from the
  hold receiver within ``HOLD_EAR_CONTINUE_S`` of that capture says the
  button is still down, and puts the end back to the quiet; a later one
  is the next press. So a remote the main receiver hands
  over repeat by repeat (NEC, RC5, RC6) ends a grace after its last
  capture, as it does without a hold receiver, and a main receiver that
  hands a full buffer over before the release does not end the hold.

THE SAFETY PROPERTY. This module only reads. It never consumes, delays,
reorders or changes a capture, and nothing it does reaches the
Sniffer, the matrix, learning, ``ir_command_received``,
``hair_trigger_fired`` or pinned retransmits. Its caller wraps it so an
error here never reaches the capture path. min hits is applied by
the caller, to Pressed only (trigger_manager._emit_button).

Pure Python with no Home Assistant import. The clock and the timer are
passed in, so the tests replay hand-written timings.
"""
from __future__ import annotations

import contextlib
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .const import (
    BUTTON_EVENT_HELD,
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    HOLD_EAR_CONTINUE_S,
    HOLD_EAR_MAIN_GRACE_S,
    HOLD_EAR_PERIOD_MAX_S,
    HOLD_EAR_QUIET_S,
    HOLD_FIRST_FACTOR,
    HOLD_MIN_S,
    HOLD_RELEASE_FACTOR,
    HOLD_RELEASE_MAX_S,
    HOLD_RELEASE_MIN_S,
    HOLD_TIMEOUT_S,
    HOLD_UNIT_PAUSE_FACTOR,
)

#: A space this long or longer can separate two frames; anything
#: shorter is inside one (the longest IR leader space is under 5 ms).
_BLOCK_GAP_MIN_US = 5000
#: And a frame gap is at least this share of the capture's longest
#: inner space, so the parts of one message split only where the
#: message itself pauses longest.
_BLOCK_GAP_SHARE = 0.6
#: Two frames are the same frame when every timing is within this
#: share (or _BLOCK_SLACK_US) of the other's.
_BLOCK_TOLERANCE = 0.25
_BLOCK_SLACK_US = 200


@dataclass(frozen=True)
class Sample:
    """One capture of a press, on the tracker's clock (seconds).

    ``start`` is when its signal began, ``end`` when it was last on the
    air, ``at`` when HAIR got it. ``unit`` is the length the hold
    threshold scales with: the capture's repeat period when it holds
    a repeating code, otherwise the capture itself (None: the capture
    itself). ``next_within`` is set only for a capture cut by a hold
    cap: the next one is due within that long. ``receiver`` is the
    receiver that heard it. ``ear`` marks a frame from a hold receiver
    (hold_ear.py); ``receiver`` then names its main receiver.
    ``release_floor`` is the least release gap
    the press keeps, set by a caller whose receiver misses frames (a
    radio burst); 0 leaves the gap to the timing alone. ``hold_floor``
    is the least time on the air before the press is held, set the same
    way; 0 leaves the threshold to the timing alone.
    """

    start: float
    end: float
    at: float
    next_within: float = 0.0
    unit: float | None = None
    receiver: str | None = None
    ear: bool = False
    release_floor: float = 0.0
    hold_floor: float = 0.0

    @property
    def unit_len(self) -> float:
        if self.unit is not None:
            return self.unit
        return max(0.0, self.end - self.start)


def _blocks(values: list[int]) -> list[tuple[float, list[int]]]:
    """The capture cut at its frame gaps: (start in us, timings) each."""
    spaces = [-v for v in values if v < 0]
    if not spaces:
        return [(0.0, values)]
    cut = max(_BLOCK_GAP_MIN_US, _BLOCK_GAP_SHARE * max(spaces))
    blocks: list[tuple[float, list[int]]] = []
    current: list[int] = []
    begun = 0.0
    clock = 0.0
    for v in values:
        if v < 0 and -v >= cut:
            if current:
                blocks.append((begun, current))
            current = []
            clock += -v
            begun = clock
            continue
        current.append(v)
        clock += abs(v)
    if current:
        blocks.append((begun, current))
    return blocks


def _same_block(a: list[int], b: list[int]) -> bool:
    if len(a) != len(b):
        return False
    return all(
        abs(x - y) <= max(_BLOCK_TOLERANCE * max(abs(x), abs(y)), _BLOCK_SLACK_US)
        for x, y in zip(a, b, strict=True)
    )


def repeat_period_us(values: Sequence[int]) -> float | None:
    """The period a capture repeats at, or None when it does not.

    The capture is cut into blocks at its frame gaps, and the period is
    the smallest run of blocks the capture ends with that also comes
    just before it: one frame for a remote that repeats its frame, one
    ditto for NEC, the whole message for an air conditioner that sent
    its message twice. Whole blocks have to agree timing for timing, so
    a single message never matches itself by chance.
    """
    every = _blocks([int(v) for v in values if v])
    # A capture the receiver's buffer cut ends partway through a frame:
    # if the whole capture does not repeat, its last block is read as
    # that cut tail and the rest is asked again.
    for blocks in (every, every[:-1] if len(every) >= 3 else []):
        for p in range(1, len(blocks) // 2 + 1):
            tail = blocks[-p:]
            before = blocks[-2 * p:-p]
            if all(
                _same_block(x[1], y[1]) for x, y in zip(tail, before, strict=True)
            ):
                return blocks[-p][0] - blocks[-2 * p][0]
    return None


def sample_from_timings(timings: Sequence[int], at: float) -> Sample:
    """The sample for one capture, from its signed timings.

    A trailing space is the silence the receiver waited before handing
    the capture over (ESPHome writes its ``idle`` there), so the signal
    ended that long before ``at``. With no trailing space the signal is
    taken to have ended on arrival.
    """
    values = [int(v) for v in timings if v]
    quiet = -values[-1] if values and values[-1] < 0 else 0
    if quiet:
        values = values[:-1]
    on_air = sum(abs(v) for v in values)
    end = at - quiet / 1_000_000
    period = repeat_period_us(values)
    return Sample(
        start=end - on_air / 1_000_000,
        end=end,
        at=at,
        unit=None if period is None else period / 1_000_000,
    )


def hold_threshold(first_len: float) -> float:
    """How long a press is on the air before it is held."""
    return max(HOLD_MIN_S, HOLD_FIRST_FACTOR * max(first_len, 0.0))


def release_gap(gaps: Sequence[float], unit: float = 0.0) -> float:
    """How long a press stays open with nothing arriving.

    ``HOLD_RELEASE_FACTOR`` times the median gap between frames, and at
    least ``HOLD_UNIT_PAUSE_FACTOR`` times the code's own length, so a
    long message the handset sends again after a pause is still one
    press; inside ``[HOLD_RELEASE_MIN_S, HOLD_RELEASE_MAX_S]``.
    """
    gap = HOLD_UNIT_PAUSE_FACTOR * max(unit, 0.0)
    if gaps:
        gap = max(gap, HOLD_RELEASE_FACTOR * statistics.median(gaps))
    return min(HOLD_RELEASE_MAX_S, max(HOLD_RELEASE_MIN_S, gap))


@dataclass
class _Press:
    start: float
    first_len: float
    last_end: float
    last_at: float
    next_within: float = 0.0
    # The receiver whose capture opened the press: named on all three
    # events, so Held and Released name the same one.
    receiver: str | None = None
    # Gaps between the ends of consecutive frames, not counting a gap
    # that follows a capture cut by a hold cap or a capture that already
    # holds several repeats: those are the receiver's delivery cadence,
    # not the remote's repeat.
    gaps: list[float] = field(default_factory=list)
    last_merged: bool = False
    # The largest release floor any of its captures asked for.
    release_floor: float = 0.0
    # The largest hold floor any of its captures asked for.
    hold_floor: float = 0.0
    held: bool = False
    # A capture arrived after Held: the hold was heard while it lasted.
    heard_live: bool = False
    stopped: bool = False  # Released by the hard stop
    # The end of the last frame from a receiver other than a hold
    # receiver: the frame gaps above are measured between those alone,
    # so the same frame heard by both ears is not a gap.
    gap_end: float | None = None
    # A hold receiver's frames (hold_ear.py): how many, the first and
    # last arrival, the last frame's own length.
    ear_frames: int = 0
    ear_first_at: float = 0.0
    ear_last_at: float = 0.0
    ear_last_len: float = 0.0
    # A capture from another receiver after the hold receiver's last
    # frame: its arrival. The latest repeat period any of them held, and
    # the longest of them.
    main_at: float | None = None
    main_unit: float | None = None
    main_len: float = 0.0
    release_handle: Any = None
    release_at: float | None = None
    timeout_handle: Any = None

    @property
    def threshold(self) -> float:
        return max(hold_threshold(self.first_len), self.hold_floor)

    @property
    def ear_timed(self) -> bool:
        """Timed by its hold receiver's frames (module docstring)."""
        return self.ear_frames > 0

    @property
    def deadline(self) -> float:
        if self.ear_timed:
            if self.main_at is not None:
                return self.main_at + HOLD_EAR_MAIN_GRACE_S
            return self.ear_last_at + HOLD_EAR_QUIET_S + self.next_within
        # From the last ARRIVAL: a receiver hands a frame over only after
        # its own idle, so measuring from the frame's end would spend the
        # release gap on that idle.
        gap = max(release_gap(self.gaps, self.first_len), self.release_floor)
        return self.last_at + gap + self.next_within

    @property
    def duration(self) -> float:
        """How long the button was down, as far as the frames say."""
        if not self.ear_timed:
            return max(0.0, self.last_end - self.start)
        counted = self.ear_last_len
        if self.ear_frames >= 2:
            period = self.main_unit
            if period is None:
                period = min(
                    (self.ear_last_at - self.ear_first_at) / (self.ear_frames - 1),
                    HOLD_EAR_PERIOD_MAX_S,
                )
            counted = (self.ear_frames - 1) * period + self.ear_last_len
        # A main capture can hold more than the hold receiver heard (a
        # frame it missed); never report less than that capture's own.
        return max(counted, self.main_len)

    @property
    def on_air(self) -> float:
        """How long the press has been on the air, for Held: counted for a
        press the hold receiver times, from the frames' span otherwise."""
        if self.ear_timed:
            return self.duration
        return self.last_end - self.start

    def continues(self, sample: Sample) -> bool:
        """A hold receiver frame inside the grace after the main capture
        continues this press only that soon after it (module docstring)."""
        return (
            not self.ear_timed
            or not sample.ear
            or self.main_at is None
            or sample.at - self.main_at <= HOLD_EAR_CONTINUE_S
        )

    def hear(self, sample: Sample) -> None:
        """Book what a capture says for a hold receiver's timing."""
        if sample.ear:
            if self.ear_frames == 0:
                self.ear_first_at = sample.at
            self.ear_frames += 1
            self.ear_last_at = max(self.ear_last_at, sample.at)
            self.ear_last_len = max(0.0, sample.end - sample.start)
            self.main_at = None
            return
        if self.ear_frames:
            self.main_at = sample.at
            if sample.unit is not None:
                self.main_unit = sample.unit
            self.main_len = max(self.main_len, sample.end - sample.start)


class HoldTracker:
    """One open press per trigger id, and the events it makes.

    ``emit(trigger_id, event_type, info)`` is called with one of the
    three types above; ``info`` holds ``receiver`` (the one whose capture
    opened the press), and on Pressed and Released ``duration_s`` and
    ``heard_live``. ``call_later(delay, fn)`` returns a handle with
    ``cancel()``; ``now()`` reads the clock the samples are on.
    """

    def __init__(
        self,
        *,
        emit: Callable[[str, str, dict[str, Any]], None],
        call_later: Callable[[float, Callable[[], None]], Any],
        now: Callable[[], float],
    ) -> None:
        self._emit = emit
        self._call_later = call_later
        self._now = now
        self._presses: dict[str, _Press] = {}

    @property
    def open_count(self) -> int:
        return len(self._presses)

    def is_held(self, trigger_id: str) -> bool:
        press = self._presses.get(trigger_id)
        return press is not None and press.held and not press.stopped

    def observe(
        self, trigger_id: str, sample: Sample, *, new_press: bool = False
    ) -> None:
        """One capture of ``trigger_id``'s button.

        ``new_press`` is a frame that proves a new press began (an S1
        press cue): the open press ends first, as its release would.
        """
        press = self._presses.get(trigger_id)
        if press is not None and (
            new_press or self._now() >= press.deadline or not press.continues(sample)
        ):
            self._close(trigger_id, press)
            press = None
        if press is None:
            press = _Press(
                start=sample.start,
                first_len=sample.unit_len,
                last_end=sample.end,
                last_at=sample.at,
                next_within=sample.next_within,
                receiver=sample.receiver,
                last_merged=sample.unit is not None,
                gap_end=None if sample.ear else sample.end,
                release_floor=sample.release_floor,
                hold_floor=sample.hold_floor,
            )
            self._presses[trigger_id] = press
        else:
            if press.held:
                press.heard_live = True
            press.last_end = max(press.last_end, sample.end)
            if not sample.ear:
                if (
                    press.gap_end is not None
                    and sample.end > press.gap_end
                    and not press.next_within
                    and not press.last_merged
                ):
                    press.gaps.append(sample.end - press.gap_end)
                if press.gap_end is None or sample.end > press.gap_end:
                    press.gap_end = sample.end
                press.last_merged = sample.unit is not None
            # A capture can arrive from a second receiver that heard the
            # press begin earlier than the first one did.
            press.start = min(press.start, sample.start)
            press.last_at = max(press.last_at, sample.at)
            press.next_within = sample.next_within
            press.release_floor = max(press.release_floor, sample.release_floor)
            press.hold_floor = max(press.hold_floor, sample.hold_floor)
        press.hear(sample)
        if (
            not press.held
            and not press.stopped
            and press.on_air >= press.threshold
        ):
            press.held = True
            self._emit(trigger_id, BUTTON_EVENT_HELD, self._info(press))
            press.timeout_handle = self._call_later(
                HOLD_TIMEOUT_S, lambda tid=trigger_id, p=press: self._timeout(tid, p)
            )
        self._arm(trigger_id, press)

    def forget(self, trigger_id: str) -> None:
        """Drop a trigger's open press without a word (it was deleted)."""
        press = self._presses.pop(trigger_id, None)
        if press is not None:
            self._cancel(press)

    def shutdown(self) -> None:
        """Drop every open press (HAIR is stopping)."""
        for press in self._presses.values():
            self._cancel(press)
        self._presses.clear()

    # --- internals ---------------------------------------------------

    def _arm(self, trigger_id: str, press: _Press) -> None:
        deadline = press.deadline
        if press.release_handle is not None and press.release_at == deadline:
            return
        if press.release_handle is not None:
            press.release_handle.cancel()
        press.release_at = deadline
        press.release_handle = self._call_later(
            max(0.0, deadline - self._now()),
            lambda tid=trigger_id, p=press: self._on_release(tid, p),
        )

    def _on_release(self, trigger_id: str, press: _Press) -> None:
        if self._presses.get(trigger_id) is not press:
            return
        press.release_handle = None
        if self._now() < press.deadline:
            # A capture moved the deadline after this timer was set.
            self._arm(trigger_id, press)
            return
        self._close(trigger_id, press)

    def _timeout(self, trigger_id: str, press: _Press) -> None:
        if self._presses.get(trigger_id) is not press or not press.held:
            return
        press.timeout_handle = None
        press.stopped = True
        self._emit(
            trigger_id, BUTTON_EVENT_RELEASED, self._info(press, released=True)
        )

    def _close(self, trigger_id: str, press: _Press) -> None:
        if self._presses.get(trigger_id) is press:
            del self._presses[trigger_id]
        self._cancel(press)
        if press.stopped:
            return  # Released already, by the hard stop
        if press.held:
            self._emit(
                trigger_id, BUTTON_EVENT_RELEASED, self._info(press, released=True)
            )
        else:
            self._emit(trigger_id, BUTTON_EVENT_PRESSED, self._info(press, released=True))

    @staticmethod
    def _info(press: _Press, *, released: bool = False) -> dict[str, Any]:
        """What the event says about the press itself."""
        info: dict[str, Any] = {"receiver": press.receiver}
        if released:
            info["duration_s"] = round(press.duration, 1)
            info["heard_live"] = press.heard_live
        return info

    @staticmethod
    def _cancel(press: _Press) -> None:
        for handle in (press.release_handle, press.timeout_handle):
            if handle is not None:
                with contextlib.suppress(Exception):  # a test double without cancel
                    handle.cancel()
        press.release_handle = None
        press.timeout_handle = None
