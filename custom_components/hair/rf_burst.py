"""Bursts: a press that arrives one frame per capture, put back together.

A radio remote repeats its frame several times per press. A receiver
whose idle is shorter than the remote's inter-frame gap (an ESPHome
board on a fixed 433 MHz module, for one) ends a capture at every gap,
so a press arrives as one capture per frame. A single capture then
never holds the two agreeing frames ``rf_frames.analyze`` needs, and
the press has to be collected across captures before it can vote.

KEYED BY FINGERPRINT, NOT BY TIME ALONE. Such a receiver also reports
noise continuously, three to five captures a second with nobody
pressing anything, so the silence between captures rarely reaches even
a fifth of a second. A burst that took every capture would almost
never end. A burst is therefore the frames of ONE fingerprint: each
bodied frame joins the open burst of its own fingerprint, and noise of
any other fingerprint neither joins nor extends it. Noise with no body
never gets here.

VOTES AT THE SECOND COPY. A burst votes (``rf_frames.vote``) as soon as
``RF_MIN_FRAMES`` of its frames agree exactly (the same frame hash, so a
damaged first copy doesn't become the press), and hands the press on then
(``on_burst``), not when the press falls silent. A burst whose copies
never agree exactly votes when it ends, as before. Its later frames
only say the press is still on the air
(``on_more``, for the Button entities' hold timing). A burst that never
votes is a lone frame (``on_lone``).

A burst ends when no frame of its fingerprint has arrived for
``RF_BURST_SILENCE_S``, or ``RF_BURST_HOLD_S`` after it began. At most
``RF_PENDING_MAX`` bursts are open at once; opening one more ends the
oldest first.

A HELD KEY IS ONE PRESS. A key held for several seconds sends copies
without a pause, so its burst is cut at ``RF_BURST_HOLD_S`` and the next
copy opens another. A burst of the same fingerprint that opens within
``RF_BURST_SILENCE_S`` of a cut burst's last copy, and votes the same
code, is that press going on: it is handed on as more of it
(``on_going_on``, or ``on_more`` when no such callback is given), never
as a new press, and if it is cut too the one after it goes on the same
way, for as long as the key is down. A burst that ended by silence is a
press that ended, and the next burst is a new press. A burst that votes
a different code is a new press.

A LONE FRAME WORTH WAITING FOR. A remote whose same frame comes back
more than ``RF_BURST_SILENCE_S`` later (Security+ 1.0 sends its two
halves in turn, so each half returns about 210 ms later) would never get
its second copy. ``patience(frame)`` says how long a burst holding one
frame waits instead: ``RF_LONE_WAIT_S`` for a frame worth it, the
silence otherwise. A twin found after the silence must match the first
frame edge for edge (``rf_frames.twins``); one that doesn't ends the
first as lone and starts afresh. ``patience`` may also say the wait is
strict (a frame no reader knows): a strict wait ends as soon as any other
burst on the receiver votes after it began, since a frame like that,
lone during a press, is a damaged copy of the press. A burst that found its twin late keeps
that wait for the rest of the press (its copies come that far apart);
any other burst with two or more frames closes at the silence, so
nobody already voting waits longer.

NEAR MISSES. A lone frame whose fingerprint opens a new burst within
``RF_NEAR_MISS_S`` is reported (``on_near_miss``, with the gap), so a
remote too slow for the rule is seen by name.

ONE TIMER per assembler, re-armed to the earliest deadline, so a busy
receiver costs no timer per capture. The clock and the timer are passed
in, so the tests replay recorded captures at their real spacing.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .const import (
    RF_BURST_HOLD_S,
    RF_BURST_SILENCE_S,
    RF_MIN_FRAMES,
    RF_NEAR_MISS_S,
    RF_PENDING_MAX,
)
from .rf_frames import FrameParts, FramePiece, RfCapture, twins, vote


@dataclass
class _Burst:
    fingerprint: str
    opened_at: float
    last_at: float
    frames: list[tuple[FramePiece, FrameParts]] = field(default_factory=list)
    # The last signal that fed the burst: what the frequency ladder reads
    # when the burst is handed on.
    signal: Any = None
    # The tuning reading of the burst's FIRST frame (``rf_tune``): the
    # press is stamped with the band it began on, so a retune during the
    # hold does not move it.
    tuned: Any = None
    # How long it waits while it holds one frame (``patience``).
    wait: float = RF_BURST_SILENCE_S
    # It voted, and its press was handed on.
    voted: bool = False
    # Its frames came further apart than the silence (a twin found while
    # it waited): the press keeps that pace, so it keeps its wait.
    slow: bool = False
    # Its wait holds only while nothing else on the receiver votes (a
    # frame no reader knows: during a press it is a damaged copy).
    strict: bool = False
    # What the press it belongs to voted: its own vote, or the vote of
    # the press it goes on (a held key).
    analysis: Any = None


class BurstAssembler:
    """Collects one receiver's split-delivered frames into presses.

    ``on_burst(analysis, signal, frames, fingerprint)`` receives each
    burst that passed the vote, with the last signal object that fed it,
    how many frames the burst held and the fingerprint it was keyed by;
    ``on_lone(fingerprint)`` is called for each burst that ended without
    a vote (a lone frame).
    ``on_going_on(fingerprint, opened_at, last_at, analysis)`` receives a
    burst that voted as the press before it going on (a held key cut by
    the hold cap), with that press's vote; without it, such a burst goes
    to ``on_more`` like any later frame of a press.
    ``take_one(frame, signal)`` is asked about a burst's first frame and
    any later one while the burst has not voted: an analysis it returns
    is taken as the press on that one copy (a synced remote in step), and
    the burst goes on as a voted one. None leaves the two-copy vote.
    ``call_at(when, fn)`` schedules ``fn`` at the clock's ``when`` and
    returns a handle with ``cancel()``; ``now()`` reads that clock.
    """

    def __init__(
        self,
        *,
        on_burst: Callable[[RfCapture, Any, int, str], None],
        on_lone: Callable[[str], None],
        call_at: Callable[[float, Callable[[], None]], Any],
        now: Callable[[], float],
        on_more: Callable[[str, float, float], None] | None = None,
        on_going_on: Callable[[str, float, float, RfCapture], None] | None = None,
        on_near_miss: Callable[[str, float], None] | None = None,
        patience: Callable[
            [tuple[FramePiece, FrameParts]], float | tuple[float, bool]
        ] | None = None,
        take_one: Callable[
            [tuple[FramePiece, FrameParts], Any], RfCapture | None
        ] | None = None,
    ) -> None:
        self._on_burst = on_burst
        self._take_one = take_one
        self._on_lone = on_lone
        self._on_more = on_more
        self._on_going_on = on_going_on
        self._on_near_miss = on_near_miss
        self._patience = patience
        self._call_at = call_at
        self._now = now
        self._open: dict[str, _Burst] = {}
        # When each fingerprint's last lone frame was heard: a near miss
        # is the same fingerprint again within RF_NEAR_MISS_S.
        self._lone_at: dict[str, float] = {}
        # Per fingerprint, the last burst that the hold cap cut with the
        # key still down: when its last copy came and what its press
        # voted. Only the next burst of that fingerprint reads it.
        self._cut: dict[str, tuple[float, Any]] = {}
        # When this receiver last voted a press (``_patient``).
        self._last_vote_at = float("-inf")
        self._timer: Any = None
        self._timer_at: float | None = None
        # The burst ``on_burst`` is being called for: (first frame, last
        # frame, cut), cut meaning the hold cap ended it with the key
        # still down. Read by the Button entities' timing and nothing
        # else; set just before the call.
        self.last_ended: tuple[float, float, bool] | None = None

    @property
    def open_count(self) -> int:
        return len(self._open)

    def frames_of(self, fingerprint: str) -> int:
        """How many frames the open burst of this fingerprint holds (0 if
        none is open). Read only."""
        burst = self._open.get(fingerprint)
        return len(burst.frames) if burst is not None else 0

    def voted(self, fingerprint: str) -> bool:
        """Has the open burst of this fingerprint voted (False if none is
        open)? Read only."""
        burst = self._open.get(fingerprint)
        return burst is not None and burst.voted

    def add(
        self,
        fingerprint: str,
        frame: tuple[FramePiece, FrameParts],
        signal: Any = None,
        on_join: Callable[[], None] | None = None,
    ) -> None:
        """One bodied frame from one capture.

        ``on_join`` runs once the frame has joined its burst, after any
        earlier burst of its key has ended and before this frame can vote
        or report more: the drawer holds the frame there, so a burst that
        ends releases only its own frames and a vote releases this one.
        """
        now = self._now()
        burst = self._open.get(fingerprint)
        if burst is not None and now >= self._deadline(burst):
            # Its deadline passed before the timer ran: it is over, and
            # this frame begins the next press.
            self._end(burst)
            burst = None
        if (
            burst is not None
            and len(burst.frames) == 1
            and now - burst.last_at > RF_BURST_SILENCE_S
            and (not twins(burst.frames[0][1], frame[1]) or not self._patient(burst))
        ):
            # A late twin that is not one: the waiting frame was lone.
            self._end(burst)
            burst = None
        if burst is None:
            lone_at = self._lone_at.pop(fingerprint, None)
            if (
                lone_at is not None
                and now - lone_at <= RF_NEAR_MISS_S
                and self._on_near_miss is not None
            ):
                self._on_near_miss(fingerprint, now - lone_at)
            if len(self._open) >= RF_PENDING_MAX:
                self._end(min(self._open.values(), key=lambda b: b.opened_at))
            burst = _Burst(fingerprint, now, now)
            burst.tuned = getattr(signal, "hair_tuned", None)
            if self._patience is not None:
                try:
                    wait = self._patience(frame)
                    if isinstance(wait, tuple):
                        wait, burst.strict = wait
                    burst.wait = max(RF_BURST_SILENCE_S, float(wait))
                except Exception:
                    burst.wait = RF_BURST_SILENCE_S
            self._open[fingerprint] = burst
        if burst.frames and now - burst.last_at > RF_BURST_SILENCE_S:
            burst.slow = True
        burst.frames.append(frame)
        burst.last_at = now
        burst.signal = signal
        if on_join is not None:
            on_join()
        if burst.voted:
            if self._on_more is not None:
                self._on_more(fingerprint, burst.opened_at, now)
        elif len(burst.frames) >= RF_MIN_FRAMES and _agreed(burst.frames):
            analysis = vote(burst.frames)
            if analysis is not None:
                burst.voted = True
                self._press(burst, analysis)
        else:
            analysis = self._one_copy(frame, signal)
            if analysis is not None:
                burst.voted = True
                self._press(burst, analysis)
        self._arm()

    def _one_copy(
        self, frame: tuple[FramePiece, FrameParts], signal: Any
    ) -> RfCapture | None:
        """``take_one``'s answer for this copy, or None. Anything that
        raises leaves the two-copy vote."""
        if self._take_one is None:
            return None
        try:
            return self._take_one(frame, signal)
        except Exception:
            return None

    def _patient(self, burst: _Burst) -> bool:
        """Does its longer wait still hold? A strict one's ends once
        anything else on the receiver voted after it opened."""
        return not burst.strict or self._last_vote_at < burst.opened_at

    def _silence(self, burst: _Burst) -> float:
        waiting = len(burst.frames) < 2 or burst.slow
        return burst.wait if waiting and self._patient(burst) else RF_BURST_SILENCE_S

    def _deadline(self, burst: _Burst) -> float:
        return min(burst.last_at + self._silence(burst), burst.opened_at + RF_BURST_HOLD_S)

    def flush(self) -> None:
        """End every open burst now, voting each."""
        for burst in list(self._open.values()):
            self._end(burst)
        self._cancel()

    def discard(self) -> None:
        """Drop every open burst unvoted (the receiver is going away, or
        HAIR is stopping): half a press is not worth a row."""
        self._open.clear()
        self._cut.clear()
        self._cancel()

    def _end(self, burst: _Burst) -> None:
        if self._open.get(burst.fingerprint) is burst:
            del self._open[burst.fingerprint]
        if burst.voted:
            self._note_cut(burst)
            return
        if len(burst.frames) >= RF_MIN_FRAMES:
            # Its copies never agreed exactly: the vote at its end picks
            # among them, as every burst did before it could vote early.
            analysis = vote(burst.frames)
            if analysis is not None:
                burst.voted = True
                self._press(burst, analysis)
                self._note_cut(burst)
                return
        self._cut.pop(burst.fingerprint, None)
        self._lone_at.pop(burst.fingerprint, None)
        self._lone_at[burst.fingerprint] = burst.last_at
        if len(self._lone_at) > RF_PENDING_MAX:
            self._lone_at.pop(next(iter(self._lone_at)))
        self._on_lone(burst.fingerprint)

    def _note_cut(self, burst: _Burst) -> None:
        """A voted burst ended: remember it if the hold cap cut it with
        the key still down, so the next burst can go on its press; forget
        any such note if it ended by silence."""
        cap = burst.opened_at + RF_BURST_HOLD_S
        if self._now() >= cap and cap <= burst.last_at + self._silence(burst):
            self._cut[burst.fingerprint] = (burst.last_at, burst.analysis)
            if len(self._cut) > RF_PENDING_MAX:
                self._cut.pop(next(iter(self._cut)))
        else:
            self._cut.pop(burst.fingerprint, None)

    def _press(self, burst: _Burst, analysis: RfCapture) -> None:
        """Hand a voted press on, the moment it voted, or as more of the
        press before it when it is that press going on (a held key)."""
        from .rf_tune import restamp

        cut = self._cut.pop(burst.fingerprint, None)
        if (
            cut is not None
            and burst.opened_at - cut[0] <= RF_BURST_SILENCE_S
            and _same_code(cut[1], analysis)
        ):
            burst.analysis = cut[1]
            self._last_vote_at = self._now()
            if self._on_going_on is not None:
                self._on_going_on(
                    burst.fingerprint, burst.opened_at, burst.last_at, cut[1]
                )
            elif self._on_more is not None:
                self._on_more(burst.fingerprint, burst.opened_at, burst.last_at)
            return
        burst.analysis = analysis
        # The press so far, for the Button entities: its later frames
        # arrive through ``on_more``.
        self.last_ended = (burst.opened_at, burst.last_at, False)
        self._last_vote_at = self._now()
        self._on_burst(
            analysis, restamp(burst.signal, burst.tuned),
            len(burst.frames), burst.fingerprint,
        )

    def _cancel(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = None
        self._timer_at = None

    def _arm(self) -> None:
        if not self._open:
            self._cancel()
            return
        earliest = min(self._deadline(burst) for burst in self._open.values())
        if self._timer_at is not None and self._timer_at <= earliest:
            return  # the timer already set will run first and re-arm
        self._cancel()
        self._timer_at = earliest
        self._timer = self._call_at(earliest, self._on_timer)

    def _on_timer(self) -> None:
        self._timer = None
        self._timer_at = None
        now = self._now()
        for burst in [b for b in self._open.values() if now >= self._deadline(b)]:
            self._end(burst)
        self._arm()


def _same_code(press: Any, analysis: Any) -> bool:
    """Did this burst vote the code of the press it would go on? The
    same frame hash, or failing that (one receiver's spread moves a width
    across a level now and then) the two voted frames matching edge for
    edge."""
    from .rf_frames import split_body

    if getattr(press, "fingerprint", None) != getattr(analysis, "fingerprint", None):
        return False
    if getattr(press, "frame_hash", None) == getattr(analysis, "frame_hash", None):
        return True
    try:
        a = split_body(tuple(abs(int(v)) for v in press.frame))
        b = split_body(tuple(abs(int(v)) for v in analysis.frame))
        return bool(a.body) and twins(a, b)
    except Exception:
        return False


def _agreed(frames: list[tuple[FramePiece, FrameParts]]) -> bool:
    """Do ``RF_MIN_FRAMES`` of these frames agree exactly (frame hash)?"""
    from collections import Counter

    from .rf_frames import frame_hash

    counts = Counter(frame_hash(parts) for _piece, parts in frames)
    return counts.most_common(1)[0][1] >= RF_MIN_FRAMES
