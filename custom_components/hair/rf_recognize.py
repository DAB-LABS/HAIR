"""Recognize Remote: learn a marked card's buttons from the order they
are pressed.

A radio card whose every press is a different code ("suspected") can
have its buttons recognized. The user says how many buttons the remote
has (1 to ``RECOGNIZE_MAX_BUTTONS``), presses each button four times in
turn (round 1: button 1, then button 2, ...), then presses the same
buttons in the same order four times more (round 2), which follows round
1 by itself. Each button's rule is then made by the engine
(``SignalStore.learn_button``, ``rf_learn``): its round-1 presses are the
first sitting, its round-2 presses the second, and every other button's
presses are the others. With one button there are no others, and the
rule names the remote (``rf_learn.learn_alone``).

A button whose rule fails is asked for once more: four new presses take
the place of its round-2 presses, and it is tried again. A second
failure leaves it unrecognized.

What counts as one press is a new code minted on the card while the
session is open, counted once however many receivers heard it (the
monitor's own judgement, ``SignalMonitor._every_press_run``). A code
already on the card is no press. The session keeps a copy of each
press's row, since the card trims its rows. Nothing here is stored
until the session finishes: a cancel, 120 seconds with no press, or a
Home Assistant restart leaves the card as it was.

At a ``recognized`` finish the remote gets a card of its own (key
``rf_format.RECOGNIZED_PREFIX``, ``rf_kind`` the kind's card), named
"Remote N" like any new card and ``UnknownDevice.rf_recognized``: each
recognized button's rule is kept there with a row of its own (its
``RFL:`` identity, a hit for each of its presses). The kind's card is
only where its buttons were pressed: every row on it that a new rule
names was that remote's and goes, and a kind's card left with no rows
goes too. The result belongs to the remote's card (``card_id``).

A kind with a recognized remote is known to change: the monitor keeps
its new codes with Listen closed and marks the kind's card from its
first code, so another remote of the kind, or a button that stopped
being recognized, brings the line back on the kind's card. A later
``recognized`` session retires an old button, on any recognized
remote's card, only on evidence that it is the same physical button
(``_same_button``): the old rule names this session's presses of it, or
the new rule names the old row's stored press and the old rule fails the
new presses only where they moved. A retired button's rule and row go
(``SignalStore.retire_buttons``) and it leaves a record of its name and
identity; a new row given its name takes over its triggers
(``SignalMonitor._carry_over``). A card holding a retired button takes
the new buttons; else a recognized remote of the kind whose rules agree
on the remote's own positions (``rf_learn.same_remote``) takes them
beside its own, retiring nothing. A new rule that names another remote's
stored press without that evidence is made to hold the positions that
tell them apart (``_tightened``), so no press is named by two live
rules.
Otherwise it is another remote, with a card of its own and nothing
carried over. A ``not_recognized`` result changes nothing. A session
ends with no change when the card's mark clears, since its remote
repeats a code.

A press of another remote during a session would loosen a rule so that
it named that remote's button too. Before the engine is asked, the
presses are checked for one (``foreign_presses``), and a button whose
presses hold one is not recognized. A recognized button is still a code
heard on the air: nothing sends it (``rf_send.rolling_row``).
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .const import (
    MEDIUM_RF,
    RECOGNIZE_IDLE_S,
    RECOGNIZE_MAX_BUTTONS,
    RECOGNIZE_PRESSES,
    ROLLING_SUSPECTED,
)
from .models import UnknownDevice, UnknownSignal, copy_rf_fields

_LOGGER = logging.getLogger(__name__)

ROUND_FIRST = 1
ROUND_SECOND = 2
ROUND_RETRY = "retry"

STATUS_RECOGNIZED = "recognized"
STATUS_NOT_RECOGNIZED = "not_recognized"
# The session ended by itself: no press for ``RECOGNIZE_IDLE_S``.
STATUS_TIMED_OUT = "timed_out"

# Why a call was refused.
NOT_FOUND = "not_found"
NOT_MARKED = "not_marked"
# The number of buttons is not a whole number from 1 to
# ``RECOGNIZE_MAX_BUTTONS``.
BAD_COUNT = "bad_count"
BUSY = "busy"
NOT_ACTIVE = "not_active"
NOT_NOW = "not_now"

# Why a button was not recognized, beside rf_learn's reasons.
FOREIGN_PRESS = "foreign_press"

# A few presses that alone hold the rarer value on at least this many
# positions, positions every other press agrees on, are another remote's
# presses (``foreign_presses``). In a short session (under
# ``FOREIGN_LONG_SESSION`` presses) the changing part of the frame gives
# such a pattern by chance more often, so it needs more positions. A set
# at the very start or the very end of the session needs more still: a
# counter carrying in the session moves a few positions for every press
# after it.
FOREIGN_MIN_POSITIONS = 2
FOREIGN_SHORT_POSITIONS = 3
FOREIGN_EDGE_POSITIONS = 4
FOREIGN_LONG_SESSION = 16


def foreign_presses(presses: Sequence[str | None], slots: Sequence[int]) -> set[int]:
    """The indexes of presses that are another remote's, in time order.

    ``presses`` are bit strings (None for a press that could not be read),
    ``slots`` the button each was counted for. For each position, the
    presses holding the rarer value are its minority. A minority of at
    most a quarter of the presses that is the same set on
    ``FOREIGN_MIN_POSITIONS`` positions or more (``FOREIGN_SHORT_POSITIONS``
    in a short session) is a group of presses that differ from all the
    rest on bits the rest share: a remote's serial number, which a press
    of another remote does not share. Not a group of whole buttons (a
    button's own bits), and a group at the very start or end of the
    session only on ``FOREIGN_EDGE_POSITIONS`` positions or more (a
    counter carrying once in the session moves a few positions that way).
    """
    readable = [i for i, bits in enumerate(presses) if bits is not None]
    lengths = {len(presses[i]) for i in readable}
    if len(lengths) != 1:
        return set()
    width = lengths.pop()
    everyone = frozenset(readable)
    counts: dict[frozenset[int], int] = {}
    for pos in range(width):
        ones = frozenset(i for i in readable if presses[i][pos] == "1")
        zeros = everyone - ones
        if not ones or not zeros or len(ones) == len(zeros):
            continue
        minority = ones if len(ones) < len(zeros) else zeros
        counts[minority] = counts.get(minority, 0) + 1
    buttons: dict[int, set[int]] = {}
    for i in readable:
        buttons.setdefault(slots[i], set()).add(i)
    flagged: set[int] = set()
    least = (
        FOREIGN_MIN_POSITIONS if len(readable) >= FOREIGN_LONG_SESSION
        else FOREIGN_SHORT_POSITIONS
    )
    for minority, count in counts.items():
        if count < least or len(minority) > max(1, len(readable) // 4):
            continue
        if all(own <= minority or not own & minority for own in buttons.values()):
            continue
        k = len(minority)
        edge = minority in (frozenset(readable[:k]), frozenset(readable[-k:]))
        if edge and count < FOREIGN_EDGE_POSITIONS:
            continue
        flagged |= minority
    return flagged


@dataclass
class _Press:
    """One session press: the button it was counted for and a copy of
    its row as it was heard."""

    button: int
    row: UnknownSignal


@dataclass
class _Session:
    card_id: str
    last_press: float
    round: int | str = ROUND_FIRST
    # 0-based button being asked for.
    button: int = 0
    buttons: int | None = None
    first: list[list[_Press]] = field(default_factory=list)
    second: list[list[_Press]] = field(default_factory=list)
    retry: list[_Press] = field(default_factory=list)
    # Every press in the order heard.
    heard: list[_Press] = field(default_factory=list)
    # The engine's answer for each button (``SignalStore.learn_button``).
    outcomes: dict[int, dict[str, Any]] = field(default_factory=dict)
    retried: set[int] = field(default_factory=set)
    timer: Any = None

    @property
    def presses(self) -> int:
        if self.round == ROUND_FIRST:
            return len(self.first[self.button])
        if self.round == ROUND_SECOND:
            return len(self.second[self.button])
        return len(self.retry)


def marked_card(card: Any) -> bool:
    """Can a session run on this card? A sniffed radio card filed by its
    format (no reader reads its codes) whose every press is different."""
    from .rf_format import PREFIX

    return (
        getattr(card, "medium", None) == MEDIUM_RF
        and getattr(card, "source", None) == "sniffed"
        and str(getattr(card, "fingerprint", "") or "").startswith(PREFIX)
        and getattr(card, "rolling_state", None) == ROLLING_SUSPECTED
    )


class Recognizer:
    """The Recognize Remote sessions, one per card at most, in memory.

    ``store`` is the ``SignalStore``. ``on_change(card_id, state)`` runs on
    every change of a session. ``call_later(delay, fn)`` is the event
    loop's in production; the 120 second end is also checked on every
    call and press, so a timer that never runs only delays it.
    """

    def __init__(
        self,
        store: Any,
        on_change: Callable[[str, dict[str, Any]], None],
        call_later: Callable[[float, Callable[[], None]], Any] | None = None,
        bound: Callable[[str], bool] | None = None,
    ) -> None:
        self._store = store
        self._on_change = on_change
        self._call_later = call_later
        # Has anything (a trigger, a Remote's button) been made from this
        # identity?
        self._bound = bound
        self._sessions: dict[str, _Session] = {}
        # Each card's last result, until its next session starts.
        self._results: dict[str, dict[str, Any]] = {}
        # Each card's last number of buttons, so the panel shows it again.
        self._counts: dict[str, int] = {}

    # -----------------------------------------------------------------
    # The panel's calls
    # -----------------------------------------------------------------

    def start(
        self, card_id: str, now: float | None = None, buttons: Any = None,
    ) -> str | None:
        """Start a session on a card for ``buttons`` buttons. None when it
        started, else why not: ``not_found``, ``bad_count``, ``busy`` or
        ``not_marked``. The count is kept for the card (``count`` in the
        state) until a restart."""
        now = time.monotonic() if now is None else now
        card = self._store.get_device(card_id)
        if card is None:
            return NOT_FOUND
        if (
            not isinstance(buttons, int)
            or isinstance(buttons, bool)
            or not 1 <= buttons <= RECOGNIZE_MAX_BUTTONS
        ):
            return BAD_COUNT
        self._check_idle(card_id, now)
        if card_id in self._sessions:
            return BUSY
        if not marked_card(card):
            return NOT_MARKED
        self._results.pop(card_id, None)
        self._counts[card_id] = buttons
        session = _Session(
            card_id=card_id, last_press=now, buttons=buttons,
            first=[[] for _ in range(buttons)],
            second=[[] for _ in range(buttons)],
        )
        self._sessions[card_id] = session
        self._arm(session)
        self._changed(card_id)
        return None

    def cancel(self, card_id: str) -> bool:
        """End a session with no change to the card. With no session
        open, forget the card's last result instead (nothing else on the
        card changes). False when there was neither."""
        session = self._sessions.pop(card_id, None)
        if session is None:
            if self._results.pop(card_id, None) is None:
                return False
            self._changed(card_id)
            return True
        self._disarm(session)
        self._changed(card_id)
        return True

    def active(self, card_id: str) -> bool:
        return card_id in self._sessions

    def card_ids(self) -> set[str]:
        """Every card this keeps something for: a session, a result or
        a count."""
        return set(self._sessions) | set(self._results) | set(self._counts)

    def forget(self, card_id: str) -> None:
        """Drop everything kept for a card that is gone: its session (with
        its timer), its result and its count. Nothing is announced."""
        session = self._sessions.pop(card_id, None)
        if session is not None:
            self._disarm(session)
        self._results.pop(card_id, None)
        self._counts.pop(card_id, None)

    def state(self, card_id: str, now: float | None = None) -> dict[str, Any]:
        """Where a card's session stands, in the panel's shape."""
        now = time.monotonic() if now is None else now
        self._check_idle(card_id, now)
        return self._state(card_id)

    # -----------------------------------------------------------------
    # The monitor's hook
    # -----------------------------------------------------------------

    def on_press(
        self, card: UnknownDevice, signal: UnknownSignal, now: float | None = None,
    ) -> None:
        """A new code minted on ``card``, counted as one press of it."""
        session = self._sessions.get(card.id)
        if session is None:
            return
        now = time.monotonic() if now is None else now
        if self._check_idle(card.id, now):
            return
        row = UnknownSignal(
            fingerprint=signal.fingerprint,
            byte_hash=signal.byte_hash,
            protocol=signal.protocol,
            raw_timings=[int(v) for v in signal.raw_timings or []],
            frequency=signal.frequency,
            first_seen=signal.first_seen,
            last_seen=signal.last_seen,
        )
        copy_rf_fields(signal, row)
        press = _Press(session.button, row)
        session.heard.append(press)
        session.last_press = now
        if session.round == ROUND_FIRST:
            presses = session.first[session.button]
            presses.append(press)
            if len(presses) == RECOGNIZE_PRESSES:
                session.button += 1
                if session.button == session.buttons:
                    # Round 2 follows, in the same order.
                    session.round = ROUND_SECOND
                    session.button = 0
        elif session.round == ROUND_SECOND:
            presses = session.second[session.button]
            presses.append(press)
            if len(presses) == RECOGNIZE_PRESSES:
                session.button += 1
                if session.button == session.buttons:
                    for i in range(session.buttons):
                        self._decide(session, i)
                    self._next_retry(session)
        else:
            session.retry.append(press)
            if len(session.retry) == RECOGNIZE_PRESSES:
                i = session.button
                session.second[i] = session.retry
                session.retry = []
                session.retried.add(i)
                self._decide(session, i)
                self._next_retry(session)
        if card.id in self._sessions:
            self._arm(session)
        self._changed(card.id)

    # -----------------------------------------------------------------
    # Inside
    # -----------------------------------------------------------------

    def _state(self, card_id: str) -> dict[str, Any]:
        session = self._sessions.get(card_id)
        if session is None:
            return {
                "active": False,
                "round": None,
                "button": None,
                "buttons": None,
                "presses": 0,
                "count": self._counts.get(card_id),
                "result": self._results.get(card_id),
            }
        return {
            "active": True,
            "round": session.round,
            "button": session.button + 1,
            "buttons": session.buttons,
            "presses": session.presses,
            "count": session.buttons,
            "result": None,
        }

    def _changed(self, card_id: str) -> None:
        self._on_change(card_id, self._state(card_id))

    def _arm(self, session: _Session) -> None:
        self._disarm(session)
        if self._call_later is None:
            return
        card_id = session.card_id

        def _expire() -> None:
            self._check_idle(card_id, time.monotonic())

        try:
            session.timer = self._call_later(RECOGNIZE_IDLE_S, _expire)
        except Exception:  # a timer is a convenience; the lazy check stands
            session.timer = None

    @staticmethod
    def _disarm(session: _Session) -> None:
        timer, session.timer = session.timer, None
        cancel = getattr(timer, "cancel", None)
        if callable(cancel):
            cancel()

    def _check_idle(self, card_id: str, now: float) -> bool:
        """End a session whose last press is ``RECOGNIZE_IDLE_S`` old, with
        no change to the card and a ``timed_out`` result, so the card
        says so. True when it ended."""
        session = self._sessions.get(card_id)
        if session is None or now - session.last_press < RECOGNIZE_IDLE_S:
            return False
        self._sessions.pop(card_id, None)
        self._disarm(session)
        # Only buttons already judged and refused have a reason; a button
        # whose presses never all came has none.
        reasons = {
            i: o.get("reason") for i, o in session.outcomes.items()
            if not o.get("success")
        }
        self._results[card_id] = {
            "status": STATUS_TIMED_OUT, "recognized": [], "failed": [],
            "reasons": _reasons(reasons),
            "fingerprints": {}, "keep_names": False, "card_id": card_id,
        }
        _log_result(card_id, STATUS_TIMED_OUT, [], sorted(reasons), reasons)
        self._changed(card_id)
        return True

    def clear_result(self, card_id: str) -> None:
        """Forget a card's last result, telling the panel, unless a
        session is open on it."""
        if card_id in self._sessions or self._results.pop(card_id, None) is None:
            return
        self._changed(card_id)

    def _judge(self, session: _Session, i: int) -> dict[str, Any]:
        """The engine's answer for button ``i`` from the presses the
        session holds now, or ``foreign_press``."""
        from .rf_format import read_bits

        own = session.first[i] + session.second[i]
        used = {id(p) for group in session.first + session.second for p in group}
        heard = [p for p in session.heard if id(p) in used]
        bits = []
        for press in heard:
            read = read_bits(press.row.raw_timings)
            bits.append(read[1] if read is not None else None)
        flagged = {
            id(heard[k]) for k in foreign_presses(bits, [p.button for p in heard])
        }
        if any(id(p) in flagged for p in own):
            return {"success": False, "reason": FOREIGN_PRESS}
        groups = [
            [
                p.row.raw_timings
                for p in session.first[j] + session.second[j]
                if id(p) not in flagged
            ]
            for j in range(session.buttons or 0)
            if j != i
        ]
        others = [frame for group in groups for frame in group]
        if (session.buttons or 0) > 1 and not others:
            from .rf_learn import TOO_FEW_PRESSES

            return {"success": False, "reason": TOO_FEW_PRESSES}
        return self._store.learn_button(
            session.card_id,
            [p.row.raw_timings for p in session.first[i]],
            others,
            [p.row.raw_timings for p in session.second[i]],
            name=f"Button {i + 1}",
            keep=False,
            other_buttons=groups or None,
        )

    def _decide(self, session: _Session, i: int) -> None:
        """Judge button ``i`` and keep its outcome; a later judging of the
        same button replaces it."""
        outcome = self._judge(session, i)
        session.outcomes[i] = outcome
        _LOGGER.debug(
            "Recognize Remote on %s: round %s, button %d: %s",
            session.card_id, session.round, i + 1,
            "recognized" if outcome.get("success") else outcome.get("reason"),
        )

    def _next_retry(self, session: _Session) -> None:
        """Ask for the next failed button not yet asked again, or finish."""
        for i in sorted(session.outcomes):
            if not session.outcomes[i].get("success") and i not in session.retried:
                session.round = ROUND_RETRY
                session.button = i
                session.retry = []
                return
        self._finish(session)

    def _finish(self, session: _Session) -> None:
        """Keep the recognized buttons' rules and rows on the remote's own
        card, and take that remote's rows off the kind's card."""
        self._sessions.pop(session.card_id, None)
        self._disarm(session)
        card = self._store.get_device(session.card_id)
        won = {
            i: o for i, o in sorted(session.outcomes.items()) if o.get("success")
        }
        from .rf_learn import record_fingerprint

        presses = {i: session.first[i] + session.second[i] for i in won}
        rules, replaced = self._weigh(won, presses) if card is not None else ({}, {})
        # Why each button that is not recognized failed: its own outcome,
        # or, for one left out by ``_weigh``, another remote's button.
        reasons: dict[int, Any] = {
            i: o.get("reason") for i, o in session.outcomes.items()
            if not o.get("success")
        }
        if card is not None:
            for i in won:
                if i not in rules:
                    reasons[i] = OTHER_BUTTON
        if card is None or not rules:
            failed = list(range(session.buttons or 0))
            self._results[session.card_id] = {
                "status": STATUS_NOT_RECOGNIZED, "recognized": [],
                "failed": [i + 1 for i in failed],
                "reasons": _reasons({i: reasons.get(i) for i in failed}),
                "fingerprints": {}, "keep_names": False, "card_id": session.card_id,
            }
            _log_result(session.card_id, STATUS_NOT_RECOGNIZED, [], failed, reasons)
            return
        remote, keep_names = self._remote_card(card, list(rules.values()), replaced)
        recognized: list[int] = []
        fingerprints: dict[int, str] = {}
        for i, rule in rules.items():
            refused = self._store.add_learned(remote.id, rule)
            if refused is not None:
                reasons[i] = refused
                continue
            recognized.append(i)
            fingerprints[i] = record_fingerprint(rule)
        rows = [
            _recognized_row(session.first[i] + session.second[i], fingerprints[i])
            for i in recognized
        ]
        self._store.recognize_card(remote, rows)
        # The kind's card was only where the buttons were pressed: the
        # rows the new rules name were this remote's.
        self._store.take_named_rows(card, list(rules.values()))
        if not card.signals:
            self._store.remove_device(card.id)
        failed = [i for i in range(session.buttons or 0) if i not in recognized]
        self._results[remote.id] = {
            "status": STATUS_RECOGNIZED,
            "recognized": [i + 1 for i in recognized],
            "failed": [i + 1 for i in failed],
            "reasons": _reasons({i: reasons.get(i) for i in failed}),
            "fingerprints": {str(i + 1): fingerprints[i] for i in recognized},
            # Old buttons with names that triggers or a Remote's buttons
            # were made from: the same names keep them.
            "keep_names": keep_names,
            "card_id": remote.id,
        }
        _log_result(remote.id, STATUS_RECOGNIZED, recognized, failed, reasons)
        self._changed(remote.id)

    def _weigh(
        self, won: dict[int, dict[str, Any]], presses: dict[int, list[_Press]],
    ) -> tuple[dict[int, dict[str, Any]], dict[str, set[str]]]:
        """Each new button's rule, and the old buttons it replaces.

        An old button on any recognized remote's card is the same
        physical button as a new one, and is replaced, only on evidence
        from the presses themselves (``_same_button``). A new rule that
        names an old button's stored press without that evidence holds
        too few positions to tell the two remotes apart: it also holds the
        positions where all of this button's presses stood still and the
        old rule wants the other value (``_tightened``), so no press is
        named by two live rules. A button an old rule names whose stored
        press the new rule does not name (``OTHER_BUTTON``) is left out:
        nothing of the old button changes and the new one is not
        recognized. Returns the rules by button and, per card id, the
        identities of the old buttons to retire."""
        from .rf_learn import record_fingerprint

        olds = [
            (known, rule, _stored_press(known, rule))
            for known in self._store.recognized_remote_cards()
            for rule in known.rf_learned
        ]
        rules: dict[int, dict[str, Any]] = {}
        replaced: dict[str, set[str]] = {}
        for i, outcome in won.items():
            rule = dict(outcome["rule"])
            bits = [_bits_of(p.row.raw_timings) for p in presses[i]]
            going: list[tuple[str, str | None]] = []
            refused = False
            for known, old, stored in olds:
                verdict = _same_button(rule, bits, old, stored)
                if verdict == OTHER_BUTTON:
                    refused = True
                    break
                if verdict is True:
                    going.append((known.id, record_fingerprint(old)))
                elif verdict is False:
                    rule = _tightened(rule, bits, old)
            if refused:
                # Another remote's button whose rule names these presses:
                # it stays as it is, and this button is not recognized.
                continue
            for card_id, fingerprint in going:
                if fingerprint is not None:
                    replaced.setdefault(card_id, set()).add(fingerprint)
            rules[i] = rule
        return rules, replaced

    def _remote_card(
        self, card: UnknownDevice, rules: list[dict[str, Any]],
        replaced: dict[str, set[str]],
    ) -> tuple[UnknownDevice, bool]:
        """The card the recognized remote's buttons go on, with its
        replaced buttons retired, and whether a retired button was named
        and bound (``keep_names``).

        A card holding a button the session replaced is this remote's.
        Else a recognized remote of the kind whose rules agree on the
        remote's own positions (``rf_learn.same_remote``) takes the new
        buttons beside its own, retiring nothing. Else a new card. Old
        buttons the session replaced are retired on whatever card holds
        them, and their records move to the card that takes the new
        buttons, where a new row given an old name finds it. A recognized
        card left with no button and no row goes, with what is kept for
        it."""
        from .rf_learn import same_remote

        cards = self._store.recognized_remote_cards()
        remote = next((known for known in cards if replaced.get(known.id)), None)
        if remote is None:
            for known in self._store.recognized_cards(card.fingerprint):
                if known.rf_learned and same_remote(rules, known.rf_learned):
                    remote = known
                    break
        if remote is None:
            remote = self._store.new_recognized_card(card)
        keep_names = False
        for known in cards:
            going = replaced.get(known.id)
            if not going:
                continue
            records = self._store.retire_buttons(known, going)
            for record in records:
                if record["name"] and self._is_bound(record["decoded_fingerprint"]):
                    keep_names = True
            if known is not remote:
                self._store.move_retired(known, remote, records)
        for known in cards:
            if known is not remote and not known.rf_learned and not known.signals:
                self._store.remove_device(known.id)
                self.forget(known.id)
                self._changed(known.id)
        return remote, keep_names

    def _is_bound(self, fingerprint: str) -> bool:
        if self._bound is None:
            return False
        try:
            return self._bound(fingerprint) is True
        except Exception:  # a question must never cost the result
            return False


def _bits_of(timings: Any) -> str | None:
    from .rf_format import read_bits

    read = read_bits(list(timings or []))
    return read[1] if read is not None else None


def _rule_of(record: dict[str, Any]) -> Any:
    from .rf_learn import Rule

    try:
        return Rule(int(record["bits"]), int(record["mask"], 16), int(record["value"], 16))
    except (KeyError, TypeError, ValueError):
        return None


def _names(record: dict[str, Any], bits: str | None) -> bool:
    from .rf_learn import matches

    rule = _rule_of(record)
    return rule is not None and bits is not None and matches(rule, bits)


def _stored_press(card: UnknownDevice, record: dict[str, Any]) -> str | None:
    """The bits of the press an old button's row keeps, or None."""
    from .rf_learn import record_fingerprint

    fingerprint = record_fingerprint(record)
    row = next(
        (s for s in card.signals if s.decoded_fingerprint == fingerprint), None
    )
    return _bits_of(row.raw_timings) if row is not None else None


# ``_same_button``: an old rule names the new presses, and the new rule
# fails the old button's stored press.
OTHER_BUTTON = "other_button"


def _same_button(
    new: dict[str, Any], presses: list[str | None], old: dict[str, Any],
    stored: str | None,
) -> bool | str | None:
    """Is an old button the same physical button as a new one?

    True when the old rule names any of the new button's presses (two
    live rules must never name one press) and the new rule names the old
    button's stored press, or there is none to read; ``OTHER_BUTTON`` when
    the old rule names the new presses but the new rule fails the stored
    press (another remote's button, which the old rule cannot tell from
    this one). True too when the new rule names
    the old button's stored press and every position where the old rule
    fails the new presses moved among them (the old rule held a field
    that only looked still). False when the new rule names the stored
    press without that: another remote's button the new rule cannot
    tell apart. None when they have nothing to do with each other."""
    if new.get("coding") != old.get("coding") or new.get("bits") != old.get("bits"):
        return None
    if any(_names(old, bits) for bits in presses):
        if stored is not None and not _names(new, stored):
            return OTHER_BUTTON
        return True
    if not _names(new, stored):
        return None
    rule = _rule_of(old)
    read = [int(b, 2) for b in presses if b is not None]
    if rule is None or not read:
        return False
    full = (1 << rule.bits) - 1
    moved = 0
    for value in read[1:]:
        moved |= value ^ read[0]
    failing = 0
    for value in read:
        failing |= (value ^ rule.value) & rule.mask
    return failing & ~moved & full == 0


def _tightened(
    new: dict[str, Any], presses: list[str | None], old: dict[str, Any],
) -> dict[str, Any]:
    """The new rule also holding the positions where every one of its
    presses stood still at the value the old rule does not want."""
    rule, other = _rule_of(new), _rule_of(old)
    read = [int(b, 2) for b in presses if b is not None]
    if rule is None or other is None or not read:
        return new
    moved = 0
    for value in read[1:]:
        moved |= value ^ read[0]
    extra = other.mask & ~rule.mask & ~moved & (read[0] ^ other.value)
    if not extra:
        return new
    width = len(new["mask"])
    mask = rule.mask | extra
    value = rule.value | (read[0] & extra)
    return {**new, "mask": f"{mask:0{width}x}", "value": f"{value:0{width}x}"}


def _recognized_row(presses: list[_Press], fingerprint: str) -> UnknownSignal:
    """A recognized button's row, made from its first press: its rule's
    identity and a hit for each of its presses, with no name."""
    source = presses[0].row
    stamp = datetime.now(UTC).isoformat()
    row = UnknownSignal(
        fingerprint=source.fingerprint,
        byte_hash=source.byte_hash,
        decoded_fingerprint=fingerprint,
        protocol=source.protocol,
        raw_timings=list(source.raw_timings),
        frequency=source.frequency,
        hit_count=len(presses),
        first_seen=source.first_seen,
        last_seen=stamp,
        decode_covers=True,
    )
    copy_rf_fields(source, row)
    return row


def _reasons(by_button: dict[int, Any]) -> dict[str, str]:
    """A result's ``reasons``: button number (from 1, as a string) to
    the reason code, for the buttons that have one."""
    return {
        str(i + 1): reason for i, reason in sorted(by_button.items())
        if isinstance(reason, str) and reason
    }


def _log_result(
    card_id: str, status: str, recognized: list[int], failed: list[int],
    reasons: dict[int, Any],
) -> None:
    """One line for a finished round: the card, the status, the buttons
    recognized and each failed button with its reason. Numbers and
    reason codes only."""
    def one(i: int) -> str:
        reason = reasons.get(i)
        return f"{i + 1} ({reason})" if isinstance(reason, str) and reason else str(i + 1)

    _LOGGER.info(
        "Recognize Remote on %s: %s; recognized %s; failed %s",
        card_id, status,
        ", ".join(str(i + 1) for i in recognized) or "none",
        ", ".join(one(i) for i in failed) or "none",
    )
