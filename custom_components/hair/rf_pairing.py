"""Paired rolling remotes: the remotes a user learned, and their counters.

A rolling remote's press is filed by its fixed part (``rf_family``), and
today's replay check (``rf_replay``) keeps the last counter in memory
only, so the first replay after a restart gets through. Pairing a remote
keeps its last accepted counter in its own store.

A pairing is the remote, as a person holds it: its family and its
address (``rf_family.rolling_address``). An MC64 handset keeps one
counter per channel, so a pairing keeps one per channel, keyed by the
channel's ``remote``. Every other family has one counter.

A channel HAIR hasn't heard since pairing takes its first press as its
baseline (``BASELINE``): the press is filed, but fires nothing, so a
recording of a channel HAIR never saw can't fire a trigger. Its next
press, ahead of that, fires. Pairing again keeps the counters of the
channels the pairing already had; only Forget clears them.

For each channel:

- A press fires when its counter is 1 to ``PAIR_WINDOW_PRESSES`` presses
  ahead of the stored one. That moves the counter on.
- The same counter again within ``HELD_S`` is one press held down,
  dropped quietly.
- Behind or equal is a replay: refused, counted, and shown on the
  remote's card.
- Further ahead than the window is out of step: nothing fires, and the
  very next counter after that press brings the remote back in step, as
  a garage receiver does. One recording far ahead never fires.

Only the families whose map gives a counter rule can be paired
(``rolling.counter``: its size, what a press moves it by, how far ahead
still fires, and whether the remote or each channel keeps one). A
Wistar remote keeps one 8-bit counter for all its channels. A KeeLoq
remote can't be paired: its counter is inside the encryption, so
``rf_replay`` alone judges it.

A remote that isn't paired is left to ``rf_replay`` exactly as before.
Nothing here sends anything, and no counter is ever logged.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import rf_registry, rf_wistar
from .const import (
    PAIR_LEARN_S,
    PAIR_SAVE_DELAY_S,
    PAIR_SEED_S,
    PAIR_STORAGE_KEY,
)
from .rf_replay import HELD, HELD_S, NEW, REPLAY

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1

# Families that can be paired: the rolling families whose map gives a
# counter rule (``rf_registry.counter_rule``).
PAIRABLE = rf_registry.counter_families()

# Families whose press is taken on ONE readable copy when it comes from a
# paired remote in step with its stored counter (any other press needs
# two agreeing copies, ``RF_MIN_FRAMES``), each with the test one copy
# must pass. A family qualifies when a single copy is one whole frame
# carrying a check, the remote's address and the counter, and its
# fields can be told apart from damage. Wistar: the frame's own check is
# a CRC-8 (the repeated last byte guards only the key), so a damaged
# copy passes it about once in 256; one copy is trusted only when its
# button, channel and mask also agree as a remote sends them
# (``rf_wistar.sensible``).
#
# Not here:
# - MC64: an 8-bit sum check and a window of 6144 counts, so a damaged
#   copy that passes the sum could move the counter far ahead, and the
#   real presses would then be refused until the remote caught up;
# - Somfy RTS: a 4-bit check;
# - Security+ 1.0: its press arrives as two halves.
_ONE_COPY_TESTS: dict[str, Callable[[Any], bool]] = {
    "wistar": rf_wistar.trusted_alone,
}
ONE_COPY_FAMILIES = frozenset(_ONE_COPY_TESTS) & PAIRABLE


def trusted_alone(family: str | None, frame: Any) -> bool:
    """Can one copy of this frame be a press of its family? Only for a
    family in ``ONE_COPY_FAMILIES`` whose own test the frame passes.
    The pairing and the counter are the caller's to check."""
    if family not in ONE_COPY_FAMILIES:
        return False
    try:
        return bool(_ONE_COPY_TESTS[family](list(frame)))
    except Exception:
        return False

# A press too far ahead of a paired remote's counter.
OUT_OF_STEP = "out_of_step"
# A channel's first press since pairing: filed as its baseline, not fired.
BASELINE = "baseline"

# Where a Learn session stands.
LEARN_WAITING = "waiting"  # no rolling press yet
LEARN_ONE_PRESS = "one_press"  # one press heard; the same button again
LEARN_PAIRED = "paired"
LEARN_TIMED_OUT = "timed_out"


@dataclass
class LearnSession:
    """One Learn: two presses of the same remote, forward, in time.

    ``family`` and ``remote`` set means "learn this remote", from its
    card or again, and every other remote is ignored; ``remote`` is the
    address. ``seeds`` are presses HAIR already heard from that remote
    (its channel's ``remote`` to the counter and when), so one more
    press, ahead of a fresh one, pairs it. ``receiver`` set means
    presses heard by any other receiver are ignored too.
    """

    id: str
    started: float
    name: str | None = None
    family: str | None = None
    remote: str | None = None
    receiver: str | None = None
    seeds: dict[str, tuple[int, float]] = field(default_factory=dict, repr=False)
    state: str = LEARN_WAITING
    pairing: Pairing | None = None
    fixed_code_heard: bool = False
    other_remote_heard: bool = False
    first: Any = field(default=None, repr=False)
    first_at: float | None = None
    # Presses it wants: 1 when a fresh press HAIR already heard can be the
    # first of the two, else 2. The sync line draws one dot per press.
    wants: int = 2

    def to_dict(self, now: float) -> dict[str, Any]:
        heard = (
            self.wants if self.state == LEARN_PAIRED
            else 1 if self.state == LEARN_ONE_PRESS else 0
        )
        return {
            "wants": self.wants,
            "heard": heard,
            "session_id": self.id,
            "state": self.state,
            "pairing": self.pairing.to_dict() if self.pairing is not None else None,
            "fixed_code_heard": self.fixed_code_heard,
            "other_remote_heard": self.other_remote_heard,
            "remaining_s": max(0.0, round(self.started + PAIR_LEARN_S - now, 1)),
            "receiver": self.receiver,
        }


@dataclass
class Pairing:
    """One paired remote. ``remote`` is its address; ``counters`` holds
    the last accepted counter of each of its channels, by the channel's
    ``remote`` (one entry for a family with no channels)."""

    family: str
    remote: str
    name: str
    learned_at: str
    counters: dict[str, int] = field(default_factory=dict)
    refused: int = 0
    last_refused: str | None = None
    # A press seen too far ahead, waiting for the next one, per channel.
    # Memory only.
    pendings: dict[str, int] = field(default_factory=dict)
    held: dict[str, float] = field(default_factory=dict)

    @property
    def out_of_step(self) -> bool:
        return bool(self.pendings)

    # One channel's values, for a remote with one channel (every family
    # but MC64, and an MC64 remote heard on one channel so far).
    @property
    def counter(self) -> int | None:
        return _only(self.counters)

    @property
    def pending(self) -> int | None:
        return _only(self.pendings)

    @property
    def held_at(self) -> float | None:
        return _only(self.held)

    def to_dict(self) -> dict[str, Any]:
        """What the panel reads: never a counter."""
        return {
            "family": self.family,
            "remote": self.remote,
            "name": self.name,
            "learned_at": self.learned_at,
            "refused": self.refused,
            "last_refused": self.last_refused,
            "out_of_step": self.out_of_step,
        }

    def stored(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "remote": self.remote,
            "name": self.name,
            "learned_at": self.learned_at,
            "counters": dict(self.counters),
            "refused": self.refused,
            "last_refused": self.last_refused,
        }


def _only(values: dict[str, Any]) -> Any:
    return next(iter(values.values())) if len(values) == 1 else None


def _key(family: str, remote: str) -> tuple[str, str]:
    """A pairing's key, from its address or from any channel's remote."""
    from .rf_family import rolling_address

    return (family, rolling_address(family, remote))


def _counter_key(family: str, remote: str) -> str:
    """What one counter of a pairing is kept under: the channel's remote
    where each channel counts on its own, the address where the whole
    remote shares one counter."""
    return rf_registry.counter_key(family, remote)


class RollingPairs:
    """The paired remotes of one HAIR instance, and their store."""

    def __init__(self, hass: Any, store: Any | None = None) -> None:
        if store is None:
            from homeassistant.helpers.storage import Store

            store = Store(hass, STORAGE_VERSION, PAIR_STORAGE_KEY)
        self._store = store
        self._pairs: dict[tuple[str, str], Pairing] = {}
        self._dirty = False
        self._learn: LearnSession | None = None

    async def async_load(self) -> None:
        raw = await self._store.async_load() or {}
        records = raw.get("pairs") if isinstance(raw, dict) else None
        pairs: dict[tuple[str, str], Pairing] = {}
        for record in records if isinstance(records, list) else []:
            pairing = _from_record(record)
            if pairing is None:
                continue
            key = _key(pairing.family, pairing.remote)
            kept = pairs.get(key)
            if kept is None:
                pairs[key] = pairing
                continue
            # Two channels of one remote, kept apart by an earlier build:
            # one pairing, with both counters and both refusals.
            kept.counters.update(pairing.counters)
            kept.refused += pairing.refused
            kept.last_refused = max(
                (t for t in (kept.last_refused, pairing.last_refused) if t),
                default=None,
            )
        self._pairs = pairs

    def _data(self) -> dict[str, Any]:
        self._dirty = False
        return {"pairs": [p.stored() for p in self._pairs.values()]}

    def _save(self) -> None:
        self._dirty = True
        self._store.async_delay_save(self._data, PAIR_SAVE_DELAY_S)

    async def async_flush(self) -> None:
        """Write a pending save now (the monitor's stop)."""
        if self._dirty:
            await self._store.async_save(self._data())

    def get(self, family: str, remote: str) -> Pairing | None:
        return self._pairs.get(_key(family, remote))

    def all(self) -> list[Pairing]:
        return list(self._pairs.values())

    def pair(
        self,
        family: str,
        remote: str,
        name: str,
        *,
        counter: int | None,
        now_iso: str,
    ) -> Pairing:
        """Pair a remote, or pair it again, from a press of one of its
        channels (``remote``). Pairing again
        keeps the counters of the channels it already had, so a channel's
        old code is still refused; only Forget clears them."""
        if family not in PAIRABLE:
            raise ValueError(f"{family} cannot be paired")
        key = _key(family, remote)
        before = self._pairs.get(key)
        rule = rf_registry.counter_rule(family)
        counters: dict[str, int] = dict(before.counters) if before is not None else {}
        if counter is not None:
            counters[_counter_key(family, remote)] = int(counter) % rule.modulo
        pairing = Pairing(
            family=family, remote=key[1], name=name, learned_at=now_iso,
            counters=counters,
        )
        self._pairs[key] = pairing
        self._save()
        return pairing

    def forget(self, family: str, remote: str) -> bool:
        if self._pairs.pop(_key(family, remote), None) is None:
            return False
        self._save()
        return True

    def clear_refused(self, family: str, remote: str) -> bool:
        pairing = self.get(family, remote)
        if pairing is None:
            return False
        pairing.refused = 0
        pairing.last_refused = None
        self._save()
        return True

    def check(
        self, identity: Any, now: float, now_iso: str, *, record: bool = True
    ) -> str | None:
        """``NEW``, ``BASELINE``, ``HELD``, ``REPLAY`` or ``OUT_OF_STEP``
        for a paired remote's press, or None when this check doesn't apply (not
        paired, no counter to read, or a seed word): the caller then uses
        today's in-memory check.

        With ``record`` False it only answers: the counter, the held
        stamp, the waiting press and the refused count stay as they were,
        and nothing is saved. The receiver's callback asks that way
        before the press goes on (GH #368); the press's own check, run
        after, is the one that moves the counter."""
        family = getattr(identity, "family", None)
        rolling = getattr(identity, "rolling", None)
        rule = rf_registry.counter_rule(family)
        if rule is None or rolling is None or getattr(identity, "seed", False):
            return None
        pairing = self.get(family, identity.remote)
        if pairing is None:
            return None
        channel = _counter_key(family, identity.remote)
        step = rule.step
        modulo = rule.modulo
        counter = int(rolling) % modulo
        current = pairing.counters.get(channel)
        if current is None:
            # A channel of the paired remote not heard since pairing: its
            # first press is its baseline. Filed, never fired: nothing
            # says it isn't a recording.
            if record:
                self._accept(pairing, channel, counter, now)
            return BASELINE
        held_at = pairing.held.get(channel)
        if counter == current and held_at is not None and now - held_at < HELD_S:
            if record:
                pairing.held[channel] = now
            return HELD
        ahead = (counter - current) % modulo
        if 1 <= ahead <= rule.window:
            return self._accept(pairing, channel, counter, now) if record else NEW
        if 1 <= ahead < modulo // 2:
            # Further ahead than the window: only the very next press
            # after this one brings the channel back in step.
            pending = pairing.pendings.get(channel)
            if pending is not None and 1 <= (counter - pending) % modulo <= step:
                return self._accept(pairing, channel, counter, now) if record else NEW
            if record:
                pairing.pendings[channel] = counter
            return OUT_OF_STEP
        if not record:
            return REPLAY
        pairing.refused += 1
        pairing.last_refused = now_iso
        self._save()
        return REPLAY

    # -- Learn -------------------------------------------------------------

    def learn_start(
        self,
        now: float,
        *,
        name: str | None = None,
        family: str | None = None,
        remote: str | None = None,
        receiver: str | None = None,
        seeds: dict[str, tuple[int, float]] | None = None,
    ) -> LearnSession:
        """Start a Learn; it replaces any session still running.
        ``remote`` may be the address or any channel's remote."""
        if family is not None and remote is not None:
            remote = _key(family, remote)[1]
        self._learn = LearnSession(
            id=uuid.uuid4().hex, started=now, name=name or None,
            family=family, remote=remote, receiver=receiver or None,
            seeds=dict(seeds or {}),
        )
        if any(now - at <= PAIR_SEED_S for _counter, at in self._learn.seeds.values()):
            self._learn.wants = 1
        _LOGGER.info(
            "Learn started on %s: press the same button twice within %d s",
            self._learn.receiver or "any receiver", int(PAIR_LEARN_S),
        )
        return self._learn

    def learn_status(self, session_id: str, now: float) -> LearnSession | None:
        session = self._learn
        if session is None or session.id != session_id:
            return None
        if (
            session.state in (LEARN_WAITING, LEARN_ONE_PRESS)
            and now - session.started > PAIR_LEARN_S
        ):
            session.state = LEARN_TIMED_OUT
            _LOGGER.info(
                "Learn on %s ran out after %d s with no pairing (%s)",
                session.receiver or "any receiver", int(PAIR_LEARN_S),
                "one press heard" if session.first is not None else "no press heard",
            )
        return session

    def learn_cancel(self, session_id: str) -> bool:
        if self._learn is None or self._learn.id != session_id:
            return False
        self._learn = None
        return True

    def learning(self, now: float) -> bool:
        session = self._learn
        return (
            session is not None
            and session.state in (LEARN_WAITING, LEARN_ONE_PRESS)
            and now - session.started <= PAIR_LEARN_S
        )

    def learn_offer(
        self,
        identity: Any,
        now: float,
        now_iso: str,
        *,
        name_for: Callable[[str, str], str | None],
        receiver: str | None = None,
    ) -> None:
        """A press heard while learning: ``identity`` is the press's
        ``RollingIdentity``, or None for a press with no rolling code.
        ``receiver`` is the receiver that heard it."""
        if not self.learning(now):
            return
        session = self._learn
        assert session is not None
        if session.receiver is not None and receiver != session.receiver:
            return
        if identity is None:
            session.fixed_code_heard = True
            return
        family = getattr(identity, "family", None)
        rolling = getattr(identity, "rolling", None)
        if family not in PAIRABLE or rolling is None or getattr(identity, "seed", False):
            return
        if session.family is not None and (
            family != session.family
            or _key(family, identity.remote)[1] != session.remote
        ):
            session.other_remote_heard = True
            return
        first = session.first
        seed = _seed(session.seeds, family, identity.remote) if first is None else None
        if (
            seed is not None
            and now - seed[1] <= PAIR_SEED_S
            and _forward(family, seed[0], rolling)
        ):
            # The press that made the card, or another one HAIR heard
            # lately, is the first of the two: this one pairs it.
            self._paired(session, identity, now, now_iso, name_for)
            return
        if first is None:
            session.first, session.first_at = identity, now
            session.state = LEARN_ONE_PRESS
            session.wants = 2
            _LOGGER.info(
                "Learn heard one press from a %s remote: waiting for the same button again",
                _family_name(family),
            )
            return
        if (family, _counter_key(family, identity.remote)) != (
            first.family, _counter_key(first.family, first.remote)
        ):
            session.other_remote_heard = True
            return
        if not _forward(family, first.rolling, rolling):
            if rolling != first.rolling:
                # Behind, or too far ahead: start again from this press.
                session.first, session.first_at = identity, now
            return
        self._paired(session, identity, now, now_iso, name_for)

    def _paired(
        self,
        session: LearnSession,
        identity: Any,
        now: float,
        now_iso: str,
        name_for: Callable[[str, str], str | None],
    ) -> None:
        family = identity.family
        name = session.name or name_for(family, identity.remote) or identity.remote
        session.pairing = self.pair(
            family, identity.remote, name, counter=identity.rolling, now_iso=now_iso,
        )
        session.pairing.held[_counter_key(family, identity.remote)] = now
        session.state = LEARN_PAIRED
        _LOGGER.info("Learn paired %s remote %s", _family_name(family), name)

    def _accept(self, pairing: Pairing, channel: str, counter: int, now: float) -> str:
        pairing.counters[channel] = counter
        pairing.pendings.pop(channel, None)
        pairing.held[channel] = now
        self._save()
        return NEW


def _family_name(family: str) -> str:
    from .rf_family import FAMILIES

    spec = FAMILIES.get(family)
    return spec.name if spec is not None else family


def _seed(
    seeds: dict[str, tuple[int, float]], family: str, remote: str
) -> tuple[int, float] | None:
    """The press HAIR already heard that this one may follow: the same
    channel's, or the newest of any channel where the whole remote
    shares one counter."""
    if _counter_key(family, remote) == remote:
        return seeds.get(remote)
    return max(seeds.values(), key=lambda seen: seen[1], default=None)


def _forward(family: str, first: int, second: int) -> bool:
    """Is ``second`` a later press than ``first``, within the window?"""
    rule = rf_registry.counter_rule(family)
    ahead = (int(second) - int(first)) % rule.modulo
    return 1 <= ahead <= rule.window


def _from_record(record: Any) -> Pairing | None:
    if not isinstance(record, dict):
        return None
    family = record.get("family")
    remote = record.get("remote")
    # A family that can't be paired (KeeLoq) is dropped.
    if family not in PAIRABLE or not isinstance(remote, str) or not remote:
        return None
    counters: dict[str, int] = {}
    stored = record.get("counters")
    if isinstance(stored, dict):
        counters = {
            channel: value for channel, value in stored.items()
            if isinstance(channel, str) and isinstance(value, int)
        }
    elif isinstance(record.get("counter"), int):
        # A pairing kept per channel by an earlier build: its record's
        # remote is the channel, and its counter that channel's.
        counters = {remote: record["counter"]}
    refused = record.get("refused")
    last = record.get("last_refused")
    name = record.get("name")
    learned = record.get("learned_at")
    address = _key(family, remote)[1]
    return Pairing(
        family=family,
        remote=address,
        name=name if isinstance(name, str) and name else address,
        learned_at=learned if isinstance(learned, str) else "",
        counters=counters,
        refused=refused if isinstance(refused, int) and refused > 0 else 0,
        last_refused=last if isinstance(last, str) else None,
    )
