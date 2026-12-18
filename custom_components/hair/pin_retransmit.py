"""Retransmit dispatch for pinned Remotes (signpost 4, Tracks 2 and 3a).

A confirmed trigger fire on a pinned Remote retransmits the mapped
command out each pinned Device's own emitters. This module owns the
dispatch POLICY only; the send itself is the device's ordinary send
path, so send_count, the transmit gate's per-emitter stagger, the
emitter loop and the Mirror's echo expectation all apply as for any
other send -- the device's command, sent the device's way. The send
also moves the Device's state: every platform follows
``SIGNAL_DEVICE_SENT`` (climate since GH #105, the other five since
heard state round 1), so a pinned press of Power moves the TV entity
exactly as the TV's own button entity would.

Why a policy is needed at all. ``_fire_trigger`` is a synchronous
callback on the capture path, so a retransmit cannot be awaited there
and has to dispatch as a task. Every HAIR send then funnels through
``tx_gate.gated_send``, a single process-wide lock that inserts
``EMITTER_STAGGER_GAP_S`` of quiet whenever the emitter changes, so a
held button generates presses faster than the gate can drain them.

COALESCING (owner-ruled 2026-08-18): one pending retransmit per
binding target -- remote x device x command. While a send for that
target is in flight, a new confirmed fire marks the target PENDING
instead of enqueuing behind it, and pending is a slot, not a queue: a
hundred presses arriving during one in-flight send collapse into a
single follow-up. What lands is the latest press. Under fan-out load
fewer steps land than presses were made, which is the honest trade; in
exchange the backlog is never more than one press deep, so a ramp
stops climbing when the finger lifts.

THE LOOP BREAKER (Track 3a, non-optional, owner-ruled 2026-08-18
after a bench runaway). Pinning is a feedback-loop generator by
construction: the emitter transmits the very code a receiver just
heard. The echo defense in ``signal_monitor`` is the real protection
and it is supposed to make loops impossible. This is the floor under
it, for when it is wrong.

It exists because it has already been needed. A single-use echo ticket
that armed too early let a handset's own repeat frames spend it, so
the true echo fell through as a genuine press, retransmitted, echoed,
and bred: 77 fires and a retransmit every ~0.63 s for over 40 seconds,
stopped only by a human unpinning the devices. Manual unpin worked as
a brake, and it must never be the only one in a user's house.

The rule is deliberately blunt: more than ``PINNED_LOOP_MAX_SENDS``
sends for one target inside ``PINNED_LOOP_WINDOW_S`` cuts that
binding's retransmit for ``PINNED_LOOP_COOLDOWN_S`` and logs at
WARNING naming remote, device and trigger. It does not try to prove
the chain was echo-driven -- a runaway and a very long button hold
look alike from here, and the honest trade is that an implausibly long
hold gets cut short and recovers by itself, while a genuine loop stops
in seconds instead of running until someone notices. The thresholds
live in ``const.py`` precisely so the bench can move them.

A PIN WITH IGNORE ECHOES UNCHECKED (GH #378) has no echo defense on its
remote's receivers, by the user's word that they cannot hear the
device's emitter. That is what lets a volume button tapped or held
relay every press, two or three a second, and the breaker above would
cut a sweep in a few seconds. Rate cannot tell that thumb from a loop,
and neither can the time from one send to the next fire: it depends on
the blaster, and a held button fires as fast as a loop does.

What does tell them apart is that a loop lives on its own relays. Every
fire of a loop is an echo of a send before it; stop sending and, once
the last send is off the air, it stops. A hand keeps firing whatever
HAIR does. So an unchecked pin is PROBED:

- A CHAIN is fires each within ``PINNED_PROBE_S`` of the previous send
  leaving the air. Off the air is when the sender returned plus the air
  the device still had planned (``air_left``): an emitter that acks at
  once still has a bundled burst to play, and each of its frames can
  echo.
- Once a chain has sent ``PINNED_PROBE_AFTER`` relays, the next fire is
  held back and HAIR listens. Every fire until the last send has been
  off the air for ``PINNED_PROBE_MARGIN_S`` could still be its echo and
  is held back too.
- A fire after that, within ``PINNED_PROBE_S``, cannot be an echo: it is
  a hand. It and the press held back are both sent, and the chain is
  not probed again.
- A probe that hears none has ended a loop, or met a hand that let go
  just then, whose last press is the one held back.
  ``PINNED_SILENT_PROBES_WARN`` of those in a row, each within
  ``PINNED_SILENT_PROBES_DECAY_S`` of the last, log a WARNING that names
  the box.

So a hold or a sweep loses nothing, and its press at the probe goes out
a moment late. A loop sends ``PINNED_PROBE_AFTER`` relays and stops by
itself, whatever the blaster's timing and however many frames a send
plays, as long as its echoes land within the margin of the air.

Two floors stand under the probe, for whatever gets past it. A chain is
cut once it has run ``PINNED_CHAIN_MAX_S``, a hand's included, so every
loop stops within a minute at any rate; a chain the probe heard a hand
in is reported as a held button, not a loop. And the rate backstop is
``PINNED_LOOP_MAX_SENDS_ECHOES_HEARD`` sends in
``PINNED_LOOP_WINDOW_ECHOES_HEARD_S`` (instead of the window above),
set above what a held button sends in that minute (the trigger's 300 ms
dedup lets through about 3 a second), so a hold reaches the chain limit
first and the backstop only meets a loop that fires faster than a hand
can.
Each fire of such a pin logs its gap from the previous send leaving the
air at debug, which is what the bench reads.
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import Any

from .const import (
    PINNED_CHAIN_MAX_S,
    PINNED_LOOP_COOLDOWN_S,
    PINNED_LOOP_MAX_SENDS,
    PINNED_LOOP_MAX_SENDS_ECHOES_HEARD,
    PINNED_LOOP_WINDOW_ECHOES_HEARD_S,
    PINNED_LOOP_WINDOW_S,
    PINNED_PROBE_AFTER,
    PINNED_PROBE_MARGIN_S,
    PINNED_PROBE_S,
    PINNED_SILENT_PROBES_DECAY_S,
    PINNED_SILENT_PROBES_WARN,
)

_LOGGER = logging.getLogger(__name__)

# (remote_id, device_id, command_id)
#
# The third element is a command id, EXCEPT for a matrix Remote driving
# a matrix Device (signpost 4, Track 4), where it is this prefix plus
# the heard cell's key -- "cell:cool/auto/23". A lattice cell has no
# command row to point at, and keying the coalescer and the loop
# breaker on the cell means a held handset collapses per state exactly
# as a held button collapses per command.
CELL_TARGET_PREFIX = "cell:"
# A press a pinned device FOLLOWS rather than is sent (toggle power piece
# 2, GH #183): this prefix in front of the command id, or in front of
# the cell target above. The device heard its own handset's power
# toggle, so sending it again would toggle it back; its entity flips
# instead. Keyed apart from the send of the same command, so a pin's
# relay and follow never coalesce into each other, and still through
# this dispatcher, so the loop breaker counts it like a send.
FOLLOW_TARGET_PREFIX = "follow:"
Target = tuple[str, str, str]
# (remote_name, device_name, trigger_name), for the WARNING only.
Label = tuple[str, str, str]


class RetransmitDispatcher:
    """Coalescing dispatcher with a loop breaker.

    Deliberately does not hold the task objects ``async_create_task``
    returns. All bookkeeping happens inside the coroutine's own
    ``finally``, which keeps the dispatcher correct whether the caller
    hands back a real Task or something else.
    """

    def __init__(
        self,
        hass: Any,
        sender: Callable[[str, str, str], Awaitable[None]],
        echoes_heard: Callable[[Target], bool] | None = None,
        air_left: Callable[[Target], float] | None = None,
    ) -> None:
        self._hass = hass
        # Called with (device_id, command_id, remote_id).
        self._sender = sender
        # Is this target's pin one with Ignore echoes unchecked (GH #378)?
        # None: every pin ignores echoes, as before.
        self._echoes_heard = echoes_heard
        # Seconds the target's device still has on the air, read as its
        # send returns. None: a send is off the air when it returns.
        self._air_left = air_left
        self._inflight: set[Target] = set()
        self._pending: set[Target] = set()
        # Send start times per target, pruned to PINNED_LOOP_WINDOW_S.
        self._history: dict[Target, list[float]] = {}
        # Targets currently cut by the breaker, and when they recover.
        self._cooldown: dict[Target, float] = {}
        # Pins with echoes heard only (GH #378), per target: when its last
        # send left the air; how many relays the current chain has sent,
        # and when it began; whether the chain was proved a hand; when a
        # running probe starts to count a fire as a hand; a press held
        # back by a probe that heard a hand, owed once the hand's own
        # press is sent; and how many probes in a row heard nothing, and
        # when the last one did.
        self._off_air: dict[Target, float] = {}
        self._chain: dict[Target, int] = {}
        self._chain_start: dict[Target, float] = {}
        self._by_hand: set[Target] = set()
        self._probe_open: dict[Target, float] = {}
        self._owed: set[Target] = set()
        self._silent_probes: dict[Target, int] = {}
        self._silent_at: dict[Target, float] = {}
        self._stopped = False

    def dispatch(self, target: Target, label: Label | None = None) -> bool:
        """Send now, mark pending, or refuse.

        Returns True when a send was started, False when the fire was
        coalesced into an in-flight send, refused by the loop breaker,
        or the dispatcher is stopped.
        """
        if self._stopped:
            return False
        now = monotonic()

        recovers_at = self._cooldown.get(target)
        if recovers_at is not None:
            if now < recovers_at:
                return False
            # Cooldown served: forget the chain that tripped it, so the
            # target starts clean rather than re-tripping on one send.
            del self._cooldown[target]
            self._history.pop(target, None)

        hears_echoes = self._hears_echoes(target)
        if target in self._inflight:
            self._pending.add(target)
            if hears_echoes:
                _LOGGER.debug(
                    "Pin relay %s: fired while the previous send was "
                    "still sending", target,
                )
            return False

        if hears_echoes and self._probe_holds(target, now, label):
            return False

        if hears_echoes and self._chain_too_long(target, now, label):
            return False

        if self._trips_breaker(target, now, label, hears_echoes):
            return False

        if hears_echoes:
            self._chain[target] = self._chain.get(target, 0) + 1

        self._inflight.add(target)
        self._hass.async_create_task(self._run(target, label))
        if target in self._owed:
            # The press the probe held back goes out right after.
            self._owed.discard(target)
            self._pending.add(target)
        return True

    def _hears_echoes(self, target: Target) -> bool:
        if self._echoes_heard is None:
            return False
        try:
            return bool(self._echoes_heard(target))
        except Exception:
            # The breaker must never be the thing that raises: read a
            # pin it cannot look up as one with its echo defense on.
            _LOGGER.exception("Could not read the pin for %s", target)
            return False

    def _probe_holds(
        self, target: Target, now: float, label: Label | None
    ) -> bool:
        """The probe of a pin with echoes heard (GH #378): True when this
        fire is held back, as possibly an echo of the last relay."""
        off_air = self._off_air.get(target)
        gap = None if off_air is None else now - off_air
        if gap is None:
            _LOGGER.debug("Pin relay %s: the first relay", target)
        else:
            _LOGGER.debug(
                "Pin relay %s: fired %.3f s after the previous send left "
                "the air", target, gap,
            )
        opens = self._probe_open.get(target)
        if opens is not None:
            if now <= opens:
                _LOGGER.debug(
                    "Pin relay %s: held back, the last send may still be "
                    "echoing", target,
                )
                return True
            del self._probe_open[target]
            if now <= opens + PINNED_PROBE_S:
                # A fire with nothing sent and the last send off the
                # air: a hand. Send it and the press held back, and
                # leave the rest of this chain alone.
                self._by_hand.add(target)
                self._owed.add(target)
                self._silent_probes.pop(target, None)
                _LOGGER.debug("Pin relay %s: the probe heard a hand", target)
                return False
            self._probe_was_silent(target, now, label)
        if gap is None or gap > PINNED_PROBE_S:
            # A new chain.
            self._chain[target] = 0
            self._chain_start[target] = now
            self._by_hand.discard(target)
        if (
            off_air is None
            or target in self._by_hand
            or self._chain.get(target, 0) < PINNED_PROBE_AFTER
        ):
            return False
        self._probe_open[target] = max(now, off_air + PINNED_PROBE_MARGIN_S)
        _LOGGER.debug(
            "Pin relay %s: %d relays in a row; held back to listen",
            target, self._chain.get(target, 0),
        )
        return True

    def _chain_too_long(
        self, target: Target, now: float, label: Label | None
    ) -> bool:
        """The floor under the probe (GH #378): a chain that has run
        ``PINNED_CHAIN_MAX_S`` is cut, whoever is driving it."""
        start = self._chain_start.get(target)
        if start is None or now - start <= PINNED_CHAIN_MAX_S:
            return False
        by_hand = target in self._by_hand
        self._cut(target, now)
        remote_name, device_name, trigger_name = label or target
        if by_hand:
            # The probe heard a hand in this chain: say what that most
            # likely is, a button held down, not a loop.
            _LOGGER.warning(
                "Pinned retransmit paused: trigger '%s' on remote '%s' has "
                "fired without a break for over %.0f seconds driving device "
                "'%s', as a button held down does. Retransmit for this "
                "pairing is paused for %.0f seconds. If nobody was holding "
                "the button, check Ignore echoes on this pin in the "
                "device's settings.",
                trigger_name,
                remote_name,
                PINNED_CHAIN_MAX_S,
                device_name,
                PINNED_LOOP_COOLDOWN_S,
            )
            return True
        _LOGGER.warning(
            "Pinned retransmit stopped: trigger '%s' on remote '%s' has "
            "fired without a break for over %.0f seconds driving device "
            "'%s'. Retransmit for this pairing is paused for %.0f seconds. "
            "If nobody was holding the button, the remote's receiver is "
            "hearing the device's emitter: check Ignore echoes on this "
            "pin in the device's settings.",
            trigger_name,
            remote_name,
            PINNED_CHAIN_MAX_S,
            device_name,
            PINNED_LOOP_COOLDOWN_S,
        )
        return True

    def _probe_was_silent(
        self, target: Target, now: float, label: Label | None
    ) -> None:
        """A probe that heard nothing: a loop it ended, or a hand that
        let go just then. A few in a row are a loop's."""
        self._chain[target] = 0
        self._by_hand.discard(target)
        last = self._silent_at.get(target)
        silent = (
            1 if last is None or now - last > PINNED_SILENT_PROBES_DECAY_S
            else self._silent_probes.get(target, 0) + 1
        )
        self._silent_at[target] = now
        if silent < PINNED_SILENT_PROBES_WARN:
            self._silent_probes[target] = silent
            return
        self._silent_probes.pop(target, None)
        remote_name, device_name, trigger_name = label or target
        _LOGGER.warning(
            "Pinned retransmit loop stopped: trigger '%s' on remote '%s' "
            "stopped firing as soon as HAIR stopped sending it to device "
            "'%s', %d times in a row, so the remote's receiver may be "
            "hearing the device's emitter. HAIR stops such a run after %d "
            "sends. If so, check Ignore echoes on this pin in the "
            "device's settings.",
            trigger_name,
            remote_name,
            device_name,
            silent,
            PINNED_PROBE_AFTER,
        )

    def _trips_breaker(
        self,
        target: Target,
        now: float,
        label: Label | None,
        hears_echoes: bool = False,
    ) -> bool:
        """Record this send and cut the binding if the rate is a loop."""
        window = (
            PINNED_LOOP_WINDOW_ECHOES_HEARD_S
            if hears_echoes else PINNED_LOOP_WINDOW_S
        )
        cutoff = now - window
        history = [t for t in self._history.get(target, []) if t >= cutoff]
        history.append(now)
        self._history[target] = history
        max_sends = (
            PINNED_LOOP_MAX_SENDS_ECHOES_HEARD
            if hears_echoes else PINNED_LOOP_MAX_SENDS
        )
        if len(history) <= max_sends:
            return False

        self._cut(target, now)
        remote_name, device_name, trigger_name = label or target
        if hears_echoes:
            _LOGGER.warning(
                "Pinned retransmit loop detected: trigger '%s' on remote "
                "'%s' fired %d times in under %.0f seconds driving device "
                "'%s'. Retransmit for this pairing is paused for %.0f "
                "seconds. Ignore echoes is unchecked on this pin: if the "
                "remote's receiver can hear the device's emitter, check it "
                "again in the device's settings.",
                trigger_name,
                remote_name,
                len(history),
                window,
                device_name,
                PINNED_LOOP_COOLDOWN_S,
            )
            return True
        _LOGGER.warning(
            "Pinned retransmit loop detected: trigger '%s' on remote '%s' "
            "fired %d times in under %.0f seconds driving device '%s'. "
            "Retransmit for this pairing is paused for %.0f seconds. The "
            "remote is most likely hearing that device's own emitter -- "
            "move the receiver out of the emitter's line of sight, narrow "
            "the remote's receiver scope, or unpin the pair.",
            trigger_name,
            remote_name,
            len(history),
            PINNED_LOOP_WINDOW_S,
            device_name,
            PINNED_LOOP_COOLDOWN_S,
        )
        return True

    def _cut(self, target: Target, now: float) -> None:
        """Pause a target for the cooldown and forget its chain."""
        self._cooldown[target] = now + PINNED_LOOP_COOLDOWN_S
        self._pending.discard(target)
        self._history.pop(target, None)
        self._chain.pop(target, None)
        self._chain_start.pop(target, None)
        self._by_hand.discard(target)
        self._probe_open.pop(target, None)
        self._owed.discard(target)

    async def _run(self, target: Target, label: Label | None = None) -> None:
        remote_id, device_id, command_id = target
        try:
            await self._sender(device_id, command_id, remote_id)
        except Exception:
            # Never propagate: this runs detached from the capture
            # path, and one misconfigured device (no emitters, all
            # emitters unavailable) must not stop the remote's other
            # pinned devices from being driven.
            _LOGGER.exception(
                "Pinned retransmit failed for device %s command %s",
                device_id,
                command_id,
            )
        finally:
            self._inflight.discard(target)
            self._off_air[target] = monotonic() + self._air_left_s(target)
            if target in self._pending:
                self._pending.discard(target)
                self.dispatch(target, label)

    def _air_left_s(self, target: Target) -> float:
        """What the target's device still has on the air, or 0."""
        if self._air_left is None:
            return 0.0
        try:
            return max(0.0, float(self._air_left(target)))
        except Exception:
            return 0.0

    @property
    def busy(self) -> bool:
        """True while any target is in flight or waiting. Tests only."""
        return bool(self._inflight or self._pending)

    def is_cooling_down(self, target: Target) -> bool:
        """True while the breaker has this target cut. Tests only."""
        recovers_at = self._cooldown.get(target)
        return recovers_at is not None and monotonic() < recovers_at

    def shutdown(self) -> None:
        """Stop dispatching (config entry unload).

        Drops anything pending and refuses new work. Sends already in
        flight are left to finish -- IR that has reached the blaster
        cannot be recalled.
        """
        self._stopped = True
        self._pending.clear()
