"""Trigger manager for HAIR.

Tracks per-trigger hit counts and fires HA event entities when the
configured ``min_hits`` threshold is reached within the reset window.

v0.5.7 (location-aware triggers): each capture is threaded with the
receiver that observed it. Triggers gain an optional receiver scope
(``matches_receiver``); the fire payload carries the receiver entity plus
its resolved area. A single physical press captured by several receivers
within the fire dedup window counts once per trigger so multi-receiver
setups do not double-count toward ``min_hits`` or double-fire. (The key
was per (trigger, fingerprint) when this was written; v0.5.8 made it
trigger-global under tiered identity -- see the dedup comment in
``on_signal_captured`` -- and this line had gone stale.)
"""
from __future__ import annotations

import contextlib
import dataclasses
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
)
from homeassistant.helpers import (
    device_registry as dr,
)
from homeassistant.helpers import (
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    DITTO_INTER_FRAME_MAX_S,
    EVENT_TRIGGER_FIRED,
    MATRIX_STATE_DEDUP_WINDOW_S,
    MULTI_RECEIVER_DEDUP_WINDOW_S,
    TRIGGER_FIRE_DEDUP_WINDOW_S,
    TRIGGER_HIT_RESET_WINDOW_S,
)
from .hold_tracker import HoldTracker, Sample
from .models import IRTrigger, copy_rf_signal, is_rf
from .pin_retransmit import (
    CELL_TARGET_PREFIX,
    FOLLOW_TARGET_PREFIX,
    Label,
    RetransmitDispatcher,
    Target,
)
from .press_cues import PressCue
from .send_follow import command_toggles_power
from .storage import HAIRStore

_LOGGER = logging.getLogger(__name__)


@dataclass
class _RecentObservation:
    """Observations of a fingerprint within the dedup window, per receiver.

    Best-effort tracking used only for the informational log line when a
    scoped trigger fires while other receivers also observed the press.
    """

    first_receiver: str | None = None
    observed_at: float = 0.0
    other_observers: list[str] = field(default_factory=list)


class _HitState:
    """Per-trigger hit accumulator.

    The reset window is anchored at the FIRST press of the chain
    (v0.6.6, owner bench ruling): all min_hits presses must land within
    ``TRIGGER_HIT_RESET_WINDOW_S`` of the first one, which is what the
    trigger dialog's "within 5s" copy always promised. Before v0.6.6
    the window slid on every press, so a chain of slow presses with
    sub-5s gaps could accumulate to the threshold across an arbitrary
    total span (two presses, a long thoughtful pause, two more = fire).
    A press that arrives after the window closes starts a fresh chain
    and counts as its first hit.
    """

    __slots__ = ("count", "first_hit")

    def __init__(self) -> None:
        self.count: int = 0
        self.first_hit: float = 0.0

    def increment(self, now: float) -> int:
        """Increment hit count, resetting if the window has elapsed."""
        if now - self.first_hit > TRIGGER_HIT_RESET_WINDOW_S:
            self.count = 0
        if self.count == 0:
            self.first_hit = now
        self.count += 1
        return self.count

    def reset(self) -> None:
        self.count = 0
        self.first_hit = 0.0


class TriggerManager:
    """Manages trigger matching, hit counting, and event firing.

    Call ``on_signal_captured()`` from the signal monitor for every parsed
    IR reception. The manager checks all enabled triggers, applies receiver
    scope, tracks hits (deduplicated across receivers of the same press),
    and fires the corresponding event entity when thresholds are met.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        store: HAIRStore,
        device_manager: Any | None = None,
    ) -> None:
        self._hass = hass
        self._store = store
        # Signpost 4, Track 2: the sender behind pinned retransmits.
        # Optional so every existing construction site and test keeps
        # working unchanged -- without it a pinned remote simply does
        # not retransmit, which is exactly the pre-signpost-4 shape.
        # Typed loosely to avoid importing DeviceManager, which would
        # close an import cycle (device_manager already takes a
        # TriggerManager on its command-edit path).
        self._device_manager = device_manager
        self._retransmit: RetransmitDispatcher | None = (
            RetransmitDispatcher(
                hass, self._send_bound_command,
                echoes_heard=self._pin_hears_echoes,
                air_left=self._pin_air_left,
            )
            if device_manager is not None
            else None
        )
        self._hit_states: dict[str, _HitState] = {}
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []

        # Fire dedup (v0.5.7, rewindowed and anchored 2026-08-18). A
        # physical press captured by several receivers, or repeated frame
        # by frame by the handset itself, counts once: captures inside the
        # window are gated out before the hit increment, so min_hits still
        # counts distinct presses and a matching trigger fires at most once
        # per press. Keyed on trigger id alone (unified identity): see the
        # dedup comment in on_signal_captured. The stored value is the time
        # of the last capture ALLOWED THROUGH, never of a suppressed one --
        # the window is anchored, not sliding.
        self._recent_fires: dict[str, float] = {}
        # Best-effort per-fingerprint observation tracking for the diagnostic
        # log line only.
        self._pending_obs: dict[str, _RecentObservation] = {}
        # Prune counter: _maybe_prune_recent_fires runs every 100 calls.
        self._call_counter: int = 0

        # Callback for event entity platform to register its trigger handler.
        self._entity_fire_callback: Callable[[str, dict[str, Any]], None] | None = None

        # Held buttons (phase 1): the Button entities' Pressed, Held and
        # Released, decided by hold_tracker from timing alone. It only
        # reads: it is fed beside the fire window below, never instead
        # of it, and nothing it does reaches a fire.
        self._button_callback: Callable[[str, str, dict[str, Any]], None] | None = None
        # min hits on the Button entity's Pressed: the Nth tap fires it.
        self._button_hits: dict[str, _HitState] = {}
        self._holds = HoldTracker(
            emit=self._emit_button,
            call_later=self._hold_call_later,
            now=time.monotonic,
        )
        # The triggers the last capture on each receiver matched, and
        # when, so that receiver's NEC dittos can continue their press.
        self._last_hold_match: dict[str, tuple[list[str], float]] = {}

    def _is_multi_frame_file_row(self, trigger: Any) -> bool:
        """Does this trigger hold a file-sourced code of several frames?

        Both halves matter. Multi-frame is what makes one press take
        more than the ordinary window (TRIGGER_FIRE_DEDUP_WINDOW_S,
        300 ms); file-sourced is what keeps the wider window off
        receiver-learned rows, whose repeat frames are what the ordinary
        window is sized for.
        """
        from .identity import file_sourced_trigger, is_multi_frame_code

        if not trigger.code or not is_multi_frame_code(trigger.code):
            return False
        return file_sourced_trigger(trigger, self._store)

    def register_entity_callback(
        self, callback: Callable[[str, dict[str, Any]], None]
    ) -> None:
        """Register the event entity platform's fire callback.

        Args:
            callback: Called with (trigger_id, event_data) when a trigger fires.
        """
        self._entity_fire_callback = callback

    def register_button_callback(
        self, callback: Callable[[str, str, dict[str, Any]], None]
    ) -> None:
        """Register the Button entities' callback: (trigger_id, event_type,
        event_data)."""
        self._button_callback = callback

    def _hold_call_later(self, delay: float, fn: Callable[[], None]) -> Any:
        return self._hass.loop.call_later(delay, fn)

    def _emit_button(
        self, trigger_id: str, event_type: str, info: dict[str, Any] | None = None
    ) -> None:
        """One Pressed, Held or Released from the hold tracker, to the
        trigger's Button entity, with the fields docs/stability.md lists.

        min hits gates Pressed only: it fires on the Nth press inside
        the trigger's hit window, as the Signal entity's fire does.
        Held and Released are never gated, and do not count as hits.
        """
        callback = self._button_callback
        if callback is None:
            return
        try:
            trigger = self._store.get_trigger(trigger_id)
            if trigger is None or not trigger.enabled:
                return
            if event_type == BUTTON_EVENT_PRESSED and trigger.min_hits > 1:
                state = self._button_hits.setdefault(trigger_id, _HitState())
                if state.increment(time.monotonic()) < trigger.min_hits:
                    return
                state.reset()
            callback(
                trigger_id, event_type,
                self._button_data(trigger, event_type, info or {}),
            )
        except Exception:
            _LOGGER.debug(
                "Button event %s for trigger %s failed", event_type, trigger_id,
                exc_info=True,
            )

    def _button_data(
        self, trigger: IRTrigger, event_type: str, info: dict[str, Any]
    ) -> dict[str, Any]:
        """The Button entity's event data (docs/stability.md, promised)."""
        remote_id = trigger.trigger_remote_id
        remote = self._store.get_trigger_remote(remote_id) if remote_id else None
        if remote is None:
            remote_id = None
            remote_name = self._store.get_trigger_drawer_name()
        else:
            remote_name = remote.name
        receiver = info.get("receiver")
        area_id, area_name = self.resolve_receiver_area(receiver)
        data: dict[str, Any] = {
            "trigger_id": trigger.id,
            "button": trigger.name,
            "remote_id": remote_id,
            "remote_name": remote_name,
            "receiver_entity_id": receiver,
            "receiver_area_id": area_id,
            "receiver_area_name": area_name,
        }
        if event_type in (BUTTON_EVENT_PRESSED, BUTTON_EVENT_RELEASED):
            data["duration_s"] = info.get("duration_s")
        if event_type == BUTTON_EVENT_RELEASED:
            data["heard_live"] = bool(info.get("heard_live"))
        return data

    def _observe_hold(
        self, trigger_id: str, sample: Sample, *, new_press: bool = False
    ) -> None:
        """Hand one capture to the hold tracker; never raises."""
        try:
            self._holds.observe(trigger_id, sample, new_press=new_press)
        except Exception:
            _LOGGER.debug(
                "Hold tracking failed for trigger %s", trigger_id, exc_info=True
            )

    def on_ditto(self, receiver_entity_id: str | None, sample: Sample) -> None:
        """An NEC ditto on this receiver, not an echo's (the caller asks
        only while the receiver's last main frame was the handset's).

        It continues the press of the triggers that receiver's last
        capture matched, while the dittos keep coming. It reaches
        nothing but the hold tracker.
        """
        self._continue_hold(
            receiver_entity_id or "__legacy__",
            dataclasses.replace(sample, receiver=receiver_entity_id),
        )

    def _continue_hold(self, key: str, sample: Sample) -> None:
        last = self._last_hold_match.get(key)
        if last is None:
            return
        trigger_ids, at = last
        if sample.at - at > DITTO_INTER_FRAME_MAX_S:
            self._last_hold_match.pop(key, None)
            return
        self._last_hold_match[key] = (trigger_ids, sample.at)
        for trigger_id in trigger_ids:
            self._observe_hold(trigger_id, sample)

    # --- a hold receiver's frames (hold_ear.py) ------------------------
    #
    # A hold receiver hands over every repeat of a held button as it
    # comes, ahead of its main receiver. Its frames reach the hold
    # tracker and nothing else: no fire, no hit, no fire window, no
    # Signal event. They are matched by identity as any capture is, under
    # the MAIN receiver's scope (a hold receiver is in no scope of its
    # own), and the Button events name the main receiver. Its dittos are
    # keyed on the hold receiver itself, so they continue what its own
    # last frame matched and never the main receiver's.

    def on_hold_ear_frame(
        self,
        ear: str,
        main: str,
        fingerprint: str,
        *,
        protocol: str | None,
        code: str | None,
        sample: Sample,
        byte_hash: str | None = None,
        decoded_fingerprint: str | None = None,
        norm_fp: str | None = None,
        decode_covers: bool | None = None,
    ) -> list[str]:
        """A full frame from ``ear``, the hold receiver of ``main``.

        Returns the triggers whose press it continued (or opened).
        """
        try:
            triggers = self._store.get_triggers_for_signal(
                protocol, code, fingerprint, byte_hash, decoded_fingerprint,
                norm_fp, decode_covers,
            )
            ids = [t.id for t in triggers if self._receiver_scope_matches(t, main)]
        except Exception:
            _LOGGER.debug("No trigger look-up for a hold receiver's frame", exc_info=True)
            ids = []
        if not ids:
            # Another button: its dittos are not this press's.
            self._last_hold_match.pop(ear, None)
            return []
        self._last_hold_match[ear] = (ids, sample.at)
        sample = dataclasses.replace(sample, receiver=main, ear=True)
        for trigger_id in ids:
            self._observe_hold(trigger_id, sample)
        return ids

    def on_hold_ear_ditto(self, ear: str, main: str, sample: Sample) -> None:
        """An NEC ditto from ``ear``: it continues its last frame's press."""
        self._continue_hold(ear, dataclasses.replace(sample, receiver=main, ear=True))

    def hold_ear_echo(self, ear: str) -> None:
        """``ear`` heard HAIR's own send: its dittos continue nothing."""
        self._last_hold_match.pop(ear, None)

    def on_more(self, receiver_entity_id: str | None, sample: Sample) -> None:
        """More of a radio press that already voted on this receiver (a
        board that hands over one frame per capture votes at the second
        copy, rf_burst): it continues the press of the triggers that
        press matched, for the hold tracker only."""
        from .const import RF_LONE_WAIT_S

        key = receiver_entity_id or "__legacy__"
        last = self._last_hold_match.get(key)
        if last is None:
            return
        trigger_ids, at = last
        if sample.at - at > RF_LONE_WAIT_S:
            self._last_hold_match.pop(key, None)
            return
        self._last_hold_match[key] = (trigger_ids, sample.at)
        sample = dataclasses.replace(sample, receiver=receiver_entity_id)
        for trigger_id in trigger_ids:
            self._observe_hold(trigger_id, sample)

    def forget_hold(self, trigger_id: str) -> None:
        """A trigger went away: drop its open press without a word."""
        with contextlib.suppress(Exception):
            self._holds.forget(trigger_id)

    def recognizes(
        self,
        fingerprint: str,
        *,
        protocol: str | None,
        code: str | None,
        receiver_entity_id: str | None,
        byte_hash: str | None,
        decoded_fingerprint: str | None,
        norm_fp: str | None,
        decode_covers: bool | None,
    ) -> bool:
        """Would this capture reach an enabled trigger on this receiver?

        The look-up ``on_signal_captured`` starts with, and the receiver
        scope it applies, read only: nothing counts, fires, holds or
        dedups. For the receiver callback's answer (Home Assistant 2027.1).
        """
        triggers = self._store.get_triggers_for_signal(
            protocol, code, fingerprint, byte_hash, decoded_fingerprint,
            norm_fp, decode_covers,
        )
        return any(
            self._receiver_scope_matches(trigger, receiver_entity_id)
            for trigger in triggers
        )

    def on_signal_captured(
        self,
        fingerprint: str,
        protocol: str | None,
        code: str | None,
        source_device_fp: str | None = None,
        receiver_entity_id: str | None = None,
        byte_hash: str | None = None,
        decoded_fingerprint: str | None = None,
        norm_fp: str | None = None,
        decode_covers: bool | None = None,
        *,
        press_cue: PressCue | None = None,
        hold_sample: Sample | None = None,
    ) -> list[str]:
        """Process an incoming signal against all enabled triggers.

        Threads the capturing ``receiver_entity_id`` (or ``None`` for legacy
        ESPHome-bridge captures) plus the signal's ``byte_hash`` and
        ``decoded_fingerprint``; matching is the tiered identity rule
        (v0.5.8 unified identity, decoded > byte_hash > S/L fingerprint),
        so a boundary protocol's fingerprint flip no longer disconnects a
        trigger from its button. Applies each trigger's receiver scope,
        then the existing ``min_hits`` accumulation, with an anchored
        per-trigger dedup so one physical press counts once even for
        protocols that transmit several full frames per press (Sony sends
        4-5 at ~45ms spacing, a Samsung32 handset repeats every 102-119ms
        for as long as the button is down). Anchored at the fire rather
        than sliding, so a held button re-fires on schedule instead of
        going silent for the length of the hold.

        ``norm_fp`` is the capture's receiver-tolerant fingerprint, the
        lowest tier, which reaches only triggers whose bytes never came
        through a receiver (2026-08-18).

        ``press_cue`` (GH #237) is the capture's frame proving a new press
        (press_cues.py). It lets the capture through the fire window,
        unless this trigger let a capture through less than
        ``MULTI_RECEIVER_DEDUP_WINDOW_S`` ago: that is the same press
        reaching a second receiver. It does not open the wider window of
        a file-sourced multi-frame row. Without a cue nothing changes.

        ``hold_sample`` is the capture's timing for the Button entities
        (hold_tracker). Every capture that matches a trigger in scope
        is handed over before the fire window, so a capture the window
        suppresses still continues its press. Nothing else reads it.

        Returns the list of trigger IDs that fired (for caller awareness).
        """
        now = time.monotonic()

        self._call_counter += 1
        if self._call_counter % 100 == 0:
            self._maybe_prune_recent_fires()

        # Track observations of this fingerprint for the diagnostic log line.
        obs = self._pending_obs.get(fingerprint)
        if obs is None or (now - obs.observed_at) > MULTI_RECEIVER_DEDUP_WINDOW_S:
            obs = _RecentObservation(
                first_receiver=receiver_entity_id, observed_at=now
            )
            self._pending_obs[fingerprint] = obs
        elif (
            receiver_entity_id
            and receiver_entity_id != obs.first_receiver
            and receiver_entity_id not in obs.other_observers
        ):
            obs.other_observers.append(receiver_entity_id)

        triggers = self._store.get_triggers_for_signal(
            protocol, code, fingerprint, byte_hash, decoded_fingerprint,
            norm_fp, decode_covers,
        )
        if not triggers:
            if hold_sample is not None:
                # A capture of another button: this receiver's dittos
                # now belong to it, not to the last matched press.
                self._last_hold_match.pop(receiver_entity_id or "__legacy__", None)
            return []

        fired_ids: list[str] = []
        hold_ids: list[str] = []
        # Resolve the receiver's area lazily -- only if a trigger actually
        # fires -- so the registry chain isn't walked on every capture.
        area_resolved = False
        area_id: str | None = None
        area_name: str | None = None

        for trigger in triggers:
            if not self._receiver_scope_matches(trigger, receiver_entity_id):
                continue

            # Held buttons: before the fire window, so every capture of
            # the press counts toward it, and min hits never applies.
            if hold_sample is not None:
                hold_ids.append(trigger.id)
                self._observe_hold(
                    trigger.id,
                    dataclasses.replace(hold_sample, receiver=receiver_entity_id),
                    new_press=(
                        press_cue is not None
                        and not self._is_multi_frame_file_row(trigger)
                    ),
                )

            # Fire dedup: within the window, a repeat capture of the same
            # press for this trigger is skipped entirely -- no hit
            # increment, no fire -- so min_hits counts distinct presses.
            #
            # The window is ANCHORED at the last capture allowed through
            # (owner ruling 2026-08-18). It used to slide, each suppressed
            # capture refreshing the stamp, which collapsed Sony's 4-5
            # frames per press correctly but also swallowed a held button
            # entirely: while the frames kept arriving the window never
            # expired, so a two-second hold produced one fire and no
            # further sign of itself. Anchored, the window expires on
            # schedule and the next repeat re-fires -- at 300 ms
            # (TRIGGER_FIRE_DEDUP_WINDOW_S) against a ~108 ms full-frame
            # repeat, one fire every 324 to 400 ms, between 2.5 and 3 a
            # second. Sony's 45 ms frames still collapse to one fire per
            # press because five of them span 180 ms, inside the window.
            #
            # Keyed on the trigger id ALONE (unified identity): under
            # tiered matching two receivers can compute DIFFERENT
            # fingerprints for one physical press (the Sony boundary flip)
            # and both reach this point via byte_hash, so a
            # fingerprint-qualified key would double-fire. This aligns the
            # dedup key with ``_hit_states``, which was already
            # trigger-global, and closes the dual-path capture hole
            # (native PRONTO fp vs legacy protocol:code fp) for free. One
            # trigger cannot legitimately match two different buttons
            # inside the window: same-fingerprint siblings shared a key
            # already, and the RC-6 bin-share corner is a case where
            # collapsing is the correct outcome.
            key = trigger.id
            # ONE PRESS IS ONE FIRE. Two windows, one mechanism, chosen
            # per row (owner rulings 2026-08-18).
            #
            # A row that is BOTH file-sourced and multi-frame keeps the
            # wider MATRIX_STATE_DEDUP_WINDOW_S: the two frames of an AC
            # state code arrive 103 to 148 ms apart through a real
            # receiver, and such a code has no repeat behaviour to
            # preserve, so the wider window costs nothing. The matrix
            # listener uses that same number, so the state and the
            # trigger agree about what a press was.
            #
            # Every other row gets TRIGGER_FIRE_DEDUP_WINDOW_S, sized
            # against handsets that repeat the whole frame while the
            # button is down (Samsung32 measured at 102-119 ms on the
            # bench). It used to borrow MULTI_RECEIVER_DEDUP_WINDOW_S,
            # which is 100 ms and was sized against Sony's 45 ms repeats;
            # a full-frame repeater landed just outside it and fired a
            # single tap two to four times.
            #
            # The wider window always wins where it applies.
            window = TRIGGER_FIRE_DEDUP_WINDOW_S
            multi_frame_row = self._is_multi_frame_file_row(trigger)
            if multi_frame_row:
                window = max(window, MATRIX_STATE_DEDUP_WINDOW_S)
            last = self._recent_fires.get(key, 0.0)
            gap = now - last
            # A NEW PRESS THE FRAME PROVES (GH #237). A quick double press
            # lands inside the window and used to read as a repeat. When
            # the frame itself says a new press began (press_cues.py), it
            # goes through, so the second press fires too. Two limits keep
            # it to that: a cue within the multi-receiver window of the
            # last capture let through is the same press heard by a
            # second receiver, and the wider window of a file-sourced
            # multi-frame row is left alone (an AC code's two frames are
            # one press whatever they decode as).
            cue_opens = (
                press_cue is not None
                and not multi_frame_row
                and gap >= MULTI_RECEIVER_DEDUP_WINDOW_S
            )
            inside_window = gap < window
            if inside_window and cue_opens:
                _LOGGER.debug(
                    "Capture allowed for trigger %s (%s) from %s: %.0f ms "
                    "since the last fire, inside the %.0f ms window, a new "
                    "press by rule %s",
                    trigger.name,
                    trigger.id,
                    receiver_entity_id or "<no receiver>",
                    gap * 1000,
                    window * 1000,
                    press_cue.rule,
                )
            elif inside_window:
                # Anchored: a suppressed capture does NOT refresh the
                # stamp, so the window expires a fixed time after the
                # fire it belongs to.
                #
                # Logged because it used to be silent, and a silent gate
                # is unanswerable after the fact: reading the log you
                # could not tell a capture that was suppressed here from
                # one that never reached this point at all. A bench
                # question about two fires 3 ms apart (2026-08-18) could
                # not be settled from the logs for exactly that reason.
                _LOGGER.debug(
                    "Capture suppressed for trigger %s (%s) from %s: %.0f ms "
                    "since the last fire, inside the %.0f ms window",
                    trigger.name,
                    trigger.id,
                    receiver_entity_id or "<no receiver>",
                    gap * 1000,
                    window * 1000,
                )
                continue
            # Recorded here, immediately after the check and BEFORE the
            # fire path runs. There is no await between the two -- this
            # method is synchronous -- so check-and-record cannot be
            # interleaved by another capture on the event loop. Keep it
            # that way: moving the record below _fire_trigger, or making
            # this method async, would open a window in which two
            # captures of one press both pass the check.
            self._recent_fires[key] = now

            # The allow path, symmetric with the suppression line above
            # (owner ruling 2026-08-18). The suppression line on its own
            # could not settle a bench question about two fires 3 ms
            # apart, because a capture that PASSED the gate left no
            # trace: "allowed" and "never reached the gate" read the same
            # in the log. This says which.
            #
            # A missing stamp is reported as missing rather than printed
            # as a number. With no prior fire ``last`` is 0.0 and the gap
            # is time since the process started, which would read as a
            # plausible but meaningless interval.
            if inside_window:
                pass  # logged above, as a new press by its cue
            elif last:
                _LOGGER.debug(
                    "Capture allowed for trigger %s (%s) from %s: %.0f ms "
                    "since the last fire, outside the %.0f ms window",
                    trigger.name,
                    trigger.id,
                    receiver_entity_id or "<no receiver>",
                    gap * 1000,
                    window * 1000,
                )
            else:
                _LOGGER.debug(
                    "Capture allowed for trigger %s (%s) from %s: no prior "
                    "fire stamp, %.0f ms window",
                    trigger.name,
                    trigger.id,
                    receiver_entity_id or "<no receiver>",
                    window * 1000,
                )

            state = self._hit_states.get(trigger.id)
            if state is None:
                state = _HitState()
                self._hit_states[trigger.id] = state

            count = state.increment(now)

            if count >= trigger.min_hits:
                if not area_resolved:
                    area_id, area_name = self.resolve_receiver_area(
                        receiver_entity_id
                    )
                    area_resolved = True
                self._fire_trigger(
                    trigger,
                    count,
                    source_device_fp,
                    receiver_entity_id,
                    area_id,
                    area_name,
                )
                state.reset()
                fired_ids.append(trigger.id)

                # Diagnostic: a scoped trigger fired while other receivers also
                # observed the same press within the dedup window. Scope here
                # is the SAME effective scope _receiver_scope_matches just
                # checked -- the trigger's own receiver_entity_ids when
                # drawer-owned, or the owning remote's receiver_scope when
                # not (Add Popups signpost 2, Track 1B-B6).
                if self._effective_receiver_scope(trigger) and obs.other_observers:
                    _LOGGER.info(
                        "Trigger '%s' fired from %s; signal also observed by %s",
                        trigger.name,
                        receiver_entity_id or "<unknown>",
                        ", ".join(obs.other_observers),
                    )

        if hold_sample is not None:
            key = receiver_entity_id or "__legacy__"
            if hold_ids:
                self._last_hold_match[key] = (hold_ids, hold_sample.at)
            else:
                self._last_hold_match.pop(key, None)
        return fired_ids

    def _effective_receiver_scope(self, trigger: IRTrigger) -> list[str]:
        """Return the receiver-id list that governs ``trigger``'s scope.

        Receiver-level scoping (Add Popups signpost 2, Track 1B-B6): a
        drawer-owned trigger (``trigger_remote_id is None``) keeps its
        own per-trigger ``receiver_entity_ids`` -- unchanged since the
        2026-08-10 scoping ruling. A named-remote-owned trigger has no
        per-trigger receiver UI at all (trigger-remotes-release-a.md);
        its scope is entirely the owning ``TriggerRemote``'s
        ``receiver_scope``, set once at creation. A trigger whose
        owning remote has since vanished (should not happen --
        delete-takes-its-triggers cascades the remote's own triggers)
        falls back to empty -- unscoped, matches any receiver -- rather
        than silently stop firing on an orphaned row.
        """
        if trigger.trigger_remote_id is None:
            return trigger.receiver_entity_ids
        remote = self._store.get_trigger_remote(trigger.trigger_remote_id)
        return remote.receiver_scope if remote is not None else []

    def _receiver_scope_matches(
        self, trigger: IRTrigger, receiver_entity_id: str | None
    ) -> bool:
        """Return True if ``trigger`` matches the capturing receiver,
        resolving scope from the drawer or the owning remote as
        ``_effective_receiver_scope`` describes (Track 1B-B6). Delegates
        the actual three-way match (empty=any, no-receiver-fails-scoped)
        to whichever object owns the scope, so the matching rule itself
        stays defined in exactly one place per owner type.
        """
        if trigger.trigger_remote_id is None:
            return trigger.matches_receiver(receiver_entity_id)
        remote = self._store.get_trigger_remote(trigger.trigger_remote_id)
        if remote is None:
            return True
        return remote.matches_receiver(receiver_entity_id)

    def _maybe_prune_recent_fires(self) -> None:
        """Evict stale ``_recent_fires`` entries (older than 5x the window).

        Called every 100 captures from ``on_signal_captured``. Bounded and
        cheap; keeps the dedup map from growing with the number of distinct
        triggers seen over the process lifetime.

        Sized against the WIDEST window any row can be given, not the
        narrowest: pruning an entry whose window has not expired would
        silently un-suppress the next repeat frame.
        """
        now = time.monotonic()
        cutoff = 5 * max(
            TRIGGER_FIRE_DEDUP_WINDOW_S, MATRIX_STATE_DEDUP_WINDOW_S
        )
        self._recent_fires = {
            k: v for k, v in self._recent_fires.items() if now - v < cutoff
        }

    def resolve_receiver_area(
        self, receiver_entity_id: str | None
    ) -> tuple[str | None, str | None]:
        """Resolve a receiver entity to its ``(area_id, area_name)``.

        Walks the entity -> device -> area registry chain at fire time (not
        persisted on the trigger) so area renames and device moves are
        reflected without any migration. Returns ``(None, None)`` when the
        receiver is unknown, deviceless, or unassigned to an area. Registry
        accessors are synchronous.
        """
        if not receiver_entity_id:
            return None, None
        ent_reg = er.async_get(self._hass)
        dev_reg = dr.async_get(self._hass)
        area_reg = ar.async_get(self._hass)

        entity_entry = ent_reg.async_get(receiver_entity_id)
        if entity_entry is None or entity_entry.device_id is None:
            return None, None
        device_entry = dev_reg.async_get(entity_entry.device_id)
        if device_entry is None or device_entry.area_id is None:
            return None, None
        area_id = device_entry.area_id
        area = area_reg.async_get_area(area_id)
        return area_id, (area.name if area else None)

    def _fire_trigger(
        self,
        trigger: IRTrigger,
        hit_count: int,
        source_device_fp: str | None,
        receiver_entity_id: str | None = None,
        receiver_area_id: str | None = None,
        receiver_area_name: str | None = None,
    ) -> None:
        """Fire the HA event and notify subscribers."""
        now_iso = datetime.now(UTC).isoformat()

        # Trigger Remotes signpost 1, Track B: stamp the row's "aliveness"
        # fact (trigger-remote-detail-design-brief.md). Once per CONFIRMED
        # fire, not once per raw hit -- this runs after the min_hits chain
        # already completed, the same call site the event/bus fire itself
        # happens from. _fire_trigger is a sync callback (called from
        # on_signal_captured, itself called from the signal-monitor
        # capture path), so the save is dispatched as a background task
        # rather than awaited; a trigger fire is a human-press-paced
        # event, not the high-frequency signal-capture path SAVE_DEBOUNCE
        # exists for, so an immediate per-fire save (matching every WS
        # trigger mutation's own async_save-per-call convention) is
        # proportionate and simpler than adding a new debounce layer.
        trigger.fire_count += 1
        trigger.last_fired_at = now_iso
        self._store.update_trigger(trigger)
        self._hass.async_create_task(self._store.async_save())

        event_data = {
            "trigger_id": trigger.id,
            "trigger_name": trigger.name,
            "hit_count": hit_count,
            # THE TALLY ITSELF, not a signal to add one (issue 125).
            # The panel used to increment its own copy on every push,
            # which is only correct if every push arrives exactly once
            # and the copy started right. Neither is guaranteed by
            # anything, and both were false: the row counted two per
            # press. This is the stored number, taken after the
            # increment above, so a listener assigns what the store
            # says rather than doing arithmetic of its own. Two pushes
            # for one fire would then be visible as no change at all
            # rather than as a doubled count.
            "fire_count": trigger.fire_count,
            "protocol": trigger.protocol,
            "code": trigger.code,
            "source_remote": source_device_fp,
            "timestamp": now_iso,
            # Location-aware fields (v0.5.7). None for legacy captures or a
            # receiver whose device has no HA area assignment.
            "receiver_entity_id": receiver_entity_id,
            "receiver_area_id": receiver_area_id,
            "receiver_area_name": receiver_area_name,
        }

        # Fire the event entity. Guarded like the subscriber loop below:
        # an entity that cannot take the event (one whose add failed, or
        # a future bug in the platform) must not cost the bus event the
        # device triggers listen on, the panel glow or a pinned
        # retransmit, all of which run after this line.
        if self._entity_fire_callback is not None:
            try:
                self._entity_fire_callback(trigger.id, event_data)
            except Exception:
                _LOGGER.exception(
                    "Error firing the event entities for trigger %s", trigger.id
                )

        # A typed Remote's state entity follows its own presses (heard
        # state, round 2a). Same confirmed fire as the event entities,
        # and guarded the same way: a Remote entity that cannot take the
        # press must not cost the bus event or a pinned retransmit.
        if trigger.trigger_remote_id is not None:
            try:
                from .remote_state import SIGNAL_REMOTE_PRESSED, RemotePressed

                async_dispatcher_send(
                    self._hass,
                    SIGNAL_REMOTE_PRESSED,
                    RemotePressed(trigger.trigger_remote_id, trigger.id),
                )
            except Exception:
                _LOGGER.exception(
                    "Error moving the Remote state for trigger %s", trigger.id
                )

        # Fire a general HA bus event (for automations listening directly).
        self._hass.bus.async_fire(EVENT_TRIGGER_FIRED, event_data)

        # Names the capturing receiver, as the suppression and allow
        # lines already do (owner ruling 2026-08-18). Without it the
        # receiver behind either half of a double fire had to be
        # reconstructed from entity history.
        _LOGGER.debug(
            "Trigger %s (%s) from %s fired with %d hits",
            trigger.name,
            trigger.id,
            receiver_entity_id or "<no receiver>",
            hit_count,
        )

        # Notify WebSocket subscribers (for frontend card glow).
        for cb in self._subscribers:
            try:
                cb(event_data)
            except Exception:
                _LOGGER.exception("Error notifying trigger subscriber")

        # Signpost 4, Track 2: a pinned Remote drives its pinned
        # Devices. This rides the CONFIRMED fire -- after min_hits and
        # after the cross-receiver dedup -- so a 3-hit trigger
        # retransmits once, on the third press, and one physical press
        # heard by three receivers still retransmits once. It runs
        # AFTER the event above deliberately: pinning ADDS the
        # retransmit and never replaces the event, so automations built
        # on this trigger keep firing alongside it.
        self._dispatch_retransmits(trigger)

    def _dispatch_retransmits(self, trigger: IRTrigger) -> None:
        """Drive every pinned device this trigger maps to.

        Reads the STORED map (derivation is a mutation-time job, see
        pin_bindings) and hands each target to the coalescing
        dispatcher. A drawer-owned trigger has no remote and therefore
        no pins, so it returns immediately -- the common case on a box
        with no pinning configured pays one attribute check.

        A disabled trigger cannot reach here at all: storage's
        get_triggers_for_signal filters on enabled before matching, so
        "disabled trigger, no retransmit" needs no code of its own.
        """
        if self._retransmit is None or trigger.trigger_remote_id is None:
            return
        from .pin_bindings import bound_targets

        remote_id = trigger.trigger_remote_id
        remote = self._store.get_trigger_remote(remote_id)
        for device_id, command_id in bound_targets(
            self._store, remote_id, trigger.id
        ):
            device = self._store.get_device(device_id)
            # A Track only pin (GH #294): the device hears this remote
            # itself, so every press is followed and nothing is sent.
            # A pin that follows a toggle (GH #183): the device heard its
            # own handset's power toggle, so it is not sent it again.
            # Only the toggle; every other button relays as before.
            if remote is not None and (
                device_id in remote.track_only_device_ids
                or (
                    device is not None
                    and device_id in remote.follow_only_device_ids
                    and command_toggles_power(device, command_id)
                )
            ):
                command_id = FOLLOW_TARGET_PREFIX + command_id
            target: Target = (remote_id, device_id, command_id)
            # Names ride along purely so the loop breaker's WARNING can
            # tell a user which pairing it cut, in the words they gave
            # those objects, rather than three opaque ids.
            label = (
                remote.name if remote is not None else remote_id,
                device.name if device is not None else device_id,
                trigger.name,
            )
            self._retransmit.dispatch(target, label)

    def set_matrix_listener(self, listener: Any) -> None:
        """Wire the hear side in (signpost 4, Track M).

        Set after construction because the listener takes this manager
        in ITS constructor. Only the cell branch of the sender below
        needs it.
        """
        self._matrix_listener = listener

    def dispatch_cell_retransmit(
        self,
        remote_id: str,
        device_id: str,
        cell_key: str,
        label: Label | None = None,
        *,
        follow: bool = False,
    ) -> bool:
        """Queue a heard state onto a pinned device (signpost 4, Track 4).

        The matrix listener's door into THIS manager's dispatcher --
        not one of its own. A house with a matrix pair and a flat pair
        pinned to the same device has one coalescer and one loop
        breaker across both, which is the only way the breaker's rate
        can mean what it says.
        """
        if self._retransmit is None:
            return False
        # ``follow``: the device follows the heard toggle and is sent
        # nothing (GH #183, ``FOLLOW_TARGET_PREFIX``).
        target: Target = (
            remote_id, device_id,
            (FOLLOW_TARGET_PREFIX if follow else "")
            + CELL_TARGET_PREFIX + cell_key,
        )
        return self._retransmit.dispatch(target, label)

    def _pin_hears_echoes(self, target: Target) -> bool:
        """Is this target's pin one with Ignore echoes unchecked (GH #378)?
        A follow sends nothing, so it never is."""
        remote_id, device_id, command_id = target
        if command_id.startswith(FOLLOW_TARGET_PREFIX):
            return False
        remote = self._store.get_trigger_remote(remote_id)
        return remote is not None and not remote.ignores_echoes(device_id)

    def _pin_air_left(self, target: Target) -> float:
        """How long the target's device still has on the air, read as a
        relay's send returns (GH #378): an emitter can ack before a
        bundled burst has played."""
        air_left = getattr(self._device_manager, "air_left_s", None)
        left = air_left(target[1]) if callable(air_left) else 0.0
        return float(left) if isinstance(left, int | float) else 0.0

    async def _send_bound_command(
        self, device_id: str, command_id: str, remote_id: str | None = None
    ) -> None:
        """Send one bound target the device's own way.

        Goes through the device's normal send so send_count, the tx
        gate's stagger, the emitter loop and the Mirror's echo
        expectation all apply without this path reimplementing any of
        them. The send's ``SIGNAL_DEVICE_SENT`` moves the Device's
        entity whatever its type (``send_follow``), so the retransmit
        needs no state handling of its own.

        A target whose command id carries the cell prefix is a heard
        STATE driving a pinned matrix Device (signpost 4, Track 4)
        rather than a button driving a command. It goes to the matrix
        listener, which owns both lattices, and comes back through the
        same broadcast path -- one dispatcher, one coalescer, one loop
        breaker for both kinds of retransmit.

        A pin with Ignore echoes unchecked (GH #378) sends with its
        remote's receivers marked (``pin_echo``), so the echo ticket the
        send mints is not claimed on them and the next press of the same
        button reaches the remote at once.
        """
        remote = (
            self._store.get_trigger_remote(remote_id)
            if remote_id is not None else None
        )
        if remote is not None and not remote.ignores_echoes(device_id):
            from .pin_echo import no_claim_on_for, relaying_with_echoes_heard

            with relaying_with_echoes_heard(
                no_claim_on_for(remote.receiver_scope)
            ):
                await self._send_bound(device_id, command_id)
            return
        await self._send_bound(device_id, command_id)

    async def _send_bound(self, device_id: str, command_id: str) -> None:
        """``_send_bound_command``'s send, by the target's kind."""
        follow = command_id.startswith(FOLLOW_TARGET_PREFIX)
        if follow:
            # Followed, not sent (GH #183): the press is announced to
            # the device's entity and nothing goes to the air.
            command_id = command_id[len(FOLLOW_TARGET_PREFIX):]
        if command_id.startswith(CELL_TARGET_PREFIX):
            listener = getattr(self, "_matrix_listener", None)
            if listener is None:
                return
            cell_key = command_id[len(CELL_TARGET_PREFIX):]
            if follow:
                await listener.async_follow_pinned_cell(device_id, cell_key)
            else:
                await listener.async_send_pinned_cell(device_id, cell_key)
            return
        if follow:
            await self._device_manager.async_follow_command(
                device_id, command_id
            )
            return
        await self._device_manager.async_send_command(
            device_id, command_id, pinned=True
        )

    def shutdown(self) -> None:
        """Stop dispatching retransmits (config entry unload)."""
        if self._retransmit is not None:
            self._retransmit.shutdown()
        self._holds.shutdown()

    # -----------------------------------------------------------------
    # Rewire (edit/snap of a bound signal or command)
    # -----------------------------------------------------------------

    async def rewire(
        self,
        old_fingerprint: str,
        new_fingerprint: str,
        new_protocol: str | None,
        new_code: str | None,
        old_byte_hash: str | None = None,
        new_byte_hash: str | None = None,
        old_decoded_fingerprint: str | None = None,
        new_decoded_fingerprint: str | None = None,
        source_row: Any = None,
    ) -> dict[str, list[str]]:
        """Repoint triggers from an old signal identity to a new one.

        ``source_row`` is the edited radio row (a device command or a
        Sniffer row): a radio trigger holds its own signal, so a trigger
        repointed to the new code takes the new frame too, or it would
        match the new code and send the old one (radio trigger fix).

        Used when an edit changes a signal/command's identity. Identity is
        the (S/L fingerprint, byte_hash, decoded_fingerprint) triple
        (v0.5.8): a sub-threshold edit (Sony code A to Sony code B) changes
        ONLY the byte_hash, so this must run on ANY component changing, not
        just the fingerprint. Callers capture ``old_byte_hash`` and
        ``old_decoded_fingerprint`` BEFORE mutating the signal/command.

        Repoint rule: a trigger on the old fingerprint is rewired when its
        byte-level and decoded identities are each either unknown on one
        side or equal -- precise for scoped triggers, broad for legacy
        ones; a trigger scoped to a DIFFERENT sibling identity is left
        alone. Every rewired trigger is stamped with the full new identity
        (``new_byte_hash``, ``new_decoded_fingerprint``), which promotes
        legacy triggers to precise identity; the edit gives us certain
        knowledge of the new identity, so this is a strict improvement.
        (Note the tiered matcher itself would keep an unstamped trigger
        firing across a fingerprint-only change via byte_hash, but stamping
        keeps stored identity honest rather than relying on the rescue.)

        v0.5.7: multiple triggers per fingerprint are legal (they may carry
        different receiver scopes), so there is no collision rejection -- all
        matching triggers are rewired, then a single ``async_save`` persists.

        Returns ``{"rewired": [names], "skipped": []}``; ``skipped`` is kept in
        the shape for callers but is always empty now that collisions are legal.
        """
        rewired: list[str] = []
        skipped: list[str] = []
        if not new_fingerprint:
            return {"rewired": rewired, "skipped": skipped}
        if (
            old_fingerprint == new_fingerprint
            and old_byte_hash == new_byte_hash
            and old_decoded_fingerprint == new_decoded_fingerprint
        ):
            return {"rewired": rewired, "skipped": skipped}

        changed = False
        for trigger in self._store.get_all_triggers():
            if trigger.signal_fingerprint != old_fingerprint:
                continue
            if (
                trigger.byte_hash is not None
                and old_byte_hash is not None
                and trigger.byte_hash != old_byte_hash
            ):
                # Scoped to a DIFFERENT button on the same fingerprint
                # (sub-threshold sibling); this edit is not its signal.
                continue
            if (
                trigger.decoded_fingerprint is not None
                and old_decoded_fingerprint is not None
                and trigger.decoded_fingerprint != old_decoded_fingerprint
            ):
                # Same guard, decoded tier: bound to a different decoded
                # identity that merely shares the S/L fingerprint.
                continue
            trigger.signal_fingerprint = new_fingerprint
            trigger.protocol = new_protocol
            trigger.code = new_code
            trigger.byte_hash = new_byte_hash
            trigger.decoded_fingerprint = new_decoded_fingerprint
            if source_row is not None and is_rf(trigger):
                copy_rf_signal(source_row, trigger)
            self._store.update_trigger(trigger)
            rewired.append(trigger.name)
            changed = True

        if changed:
            await self._store.async_save()
        return {"rewired": rewired, "skipped": skipped}

    async def rewire_identity(self, old_decoded: str, row: Any) -> list[str]:
        """Repoint every trigger made from a decoded identity (a Remote's
        buttons among them) to the row that now has another one: a
        recognized button carried over to its new rule (Recognize Remote).
        Each takes the row's whole identity and radio signal. Returns the
        names of the triggers moved."""
        moved: list[str] = []
        for trigger in self._store.get_all_triggers():
            if trigger.decoded_fingerprint != old_decoded:
                continue
            trigger.signal_fingerprint = row.fingerprint
            trigger.protocol = row.protocol
            trigger.code = getattr(row, "code", None)
            trigger.byte_hash = row.byte_hash
            trigger.decoded_fingerprint = row.decoded_fingerprint
            if is_rf(trigger):
                copy_rf_signal(row, trigger)
            self._store.update_trigger(trigger)
            moved.append(trigger.name)
        if moved:
            await self._store.async_save()
        return moved

    # -----------------------------------------------------------------
    # Subscriber management (WebSocket push for card glow)
    # -----------------------------------------------------------------

    def notify_subscribers(self, payload: dict[str, Any]) -> None:
        """Push one payload to every panel subscriber.

        The fan-out ``_fire_trigger`` performs, exposed so the matrix
        listener can put a heard state down the same pipe (signpost 4,
        Track M). Subscribers discriminate on the payload's own
        ``kind``; a trigger fire carries none, which is what keeps
        every existing consumer reading exactly what it always did.
        """
        for cb in self._subscribers:
            try:
                cb(payload)
            except Exception:
                _LOGGER.exception("Error notifying subscriber")

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register a callback for real-time trigger fire notifications."""
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Remove a previously registered callback."""
        with contextlib.suppress(ValueError):
            self._subscribers.remove(callback)
