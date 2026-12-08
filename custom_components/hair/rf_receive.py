"""Hearing through Home Assistant's radio frequency receivers.

Home Assistant 2026.11 gives the ``radio_frequency`` platform receivers
shaped like the infrared ones: a ``RadioFrequencyReceiverEntity`` per
receiver, ``async_subscribe_receiver`` to hear it, and a received signal
carrying signed microsecond timings, a frequency (or None) and a
modulation. This module finds those receivers, decides which HAIR
listens to, keeps the subscriptions alive across reloads and renames,
and hands each capture to the signal monitor.

WHICH RECEIVERS HAIR LISTENS TO. A receiver whose state carries
``capturing`` is a capture device (``docs/receivers.md``): it
hears only inside a window the user opened, so it cannot flood the
catalog, and HAIR subscribes to it as soon as it appears. A receiver
without ``capturing`` listens all the time. Radio receivers of that kind
report several thousand noise captures an hour, so HAIR lists one and
subscribes to it only once the user opts it in (``rf_window.py``), and
then mints new rows from it only while its software Listen window is
open. The infrared GH #72 filter is not consulted here; it stays on the
infrared inventory.

EVERY CALL IS GUARDED. The ``radio_frequency`` component loads only when
some integration forwards a platform to it, and every core helper raises
``component_not_loaded`` otherwise. HAIR loads on cores without the
platform at all (the floor is 2026.6; the platform arrived in 2026.11),
so nothing here imports it at module level.

THE FREQUENCY OF A CODE, in order: the received signal's own
``frequency`` (``signal``); else the receiver's ``frequency_hz``
attribute while its ``capture_phase`` reads ``listening``, the carrier
the open window listens on (``window``); else the receiver's tuning
number as it read when the capture arrived (``tuned``, ``rf_tune``),
where a tuning number that cannot be trusted right now means the band is
unknown; else the receiver's declared range when it is one fixed value
(``receiver``); else none, and the row's band reads unknown.
"""
from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_added_domain,
    async_track_state_change_event,
    async_track_state_removed_domain,
)

from .const import (
    RF_FREQUENCY_SOURCE_RECEIVER,
    RF_FREQUENCY_SOURCE_SIGNAL,
    RF_FREQUENCY_SOURCE_TUNED,
    RF_FREQUENCY_SOURCE_WINDOW,
)
from .receiver_window import (
    ATTR_CAPTURE_PHASE,
    ATTR_FREQUENCY_HZ,
    PHASE_LISTENING,
    PHASE_SWEEPING,
    says_capture,
)

_LOGGER = logging.getLogger(__name__)

RF_DOMAIN = "radio_frequency"
RECEIVER_DEVICE_CLASS = "receiver"


def rf_component(hass: HomeAssistant) -> Any | None:
    """The ``radio_frequency`` entity component, or None when not loaded."""
    try:
        from homeassistant.components.radio_frequency.const import (  # type: ignore[import-not-found]
            DATA_COMPONENT,
        )
    except ImportError:
        return None
    return hass.data.get(DATA_COMPONENT)


def is_rf_receiver_state(state: Any) -> bool:
    """Whether a state is a radio frequency receiver's."""
    return (
        state is not None
        and state.entity_id.startswith(f"{RF_DOMAIN}.")
        and state.attributes.get("device_class") == RECEIVER_DEVICE_CLASS
    )


def rf_receiver_ids(hass: HomeAssistant) -> list[str]:
    """Every radio frequency receiver in the state machine, sorted."""
    async_all = getattr(hass.states, "async_all", None)
    if async_all is None:
        return []
    return sorted(
        state.entity_id
        for state in async_all(RF_DOMAIN)
        if is_rf_receiver_state(state)
    )


def supported_ranges(hass: HomeAssistant, entity_id: str) -> list[tuple[int, int]] | None:
    """A receiver's declared ``(min_hz, max_hz)`` ranges, or None if unknown.

    Ranges are not state attributes; they live on the entity object, read
    the way core's own websocket command reads them.
    """
    component = rf_component(hass)
    if component is None:
        return None
    try:
        entity = component.get_entity(entity_id)
        if entity is None:
            return None
        return [
            (int(low), int(high)) for low, high in entity.supported_frequency_ranges
        ]
    except Exception:
        _LOGGER.debug("Could not read the ranges of %s", entity_id, exc_info=True)
        return None


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def fixed_frequency(ranges: list[tuple[int, int]] | None) -> int | None:
    """The one carrier a receiver is fixed to, or None.

    One range with ``min == max != 0``. A ``(0, 0)`` range means the
    receiver declares no frequency, never a fixed 0 Hz.
    """
    if not ranges or len(ranges) != 1:
        return None
    low, high = ranges[0]
    return low if low == high and low else None


def frequency_of(
    hass: HomeAssistant, entity_id: str, signal: Any
) -> tuple[int | None, str | None]:
    """The carrier of a code heard on a receiver, and where it came from."""
    frequency = getattr(signal, "frequency", None)
    if _positive_int(frequency):
        return frequency, RF_FREQUENCY_SOURCE_SIGNAL
    state = hass.states.get(entity_id)
    if state is not None and state.attributes.get(ATTR_CAPTURE_PHASE) == PHASE_LISTENING:
        window = state.attributes.get(ATTR_FREQUENCY_HZ)
        if _positive_int(window):
            return window, RF_FREQUENCY_SOURCE_WINDOW
    from .rf_tune import READING_HZ, READING_UNKNOWN, reading

    # The reading taken when the capture arrived (``rf_tune.stamp``); a
    # signal that was never stamped is read now.
    tuned = getattr(signal, "hair_tuned", None)
    if tuned is None:
        tuned = reading(hass, entity_id)
    if tuned.kind == READING_HZ and _positive_int(tuned.hz):
        return tuned.hz, RF_FREQUENCY_SOURCE_TUNED
    if tuned.kind == READING_UNKNOWN:
        return None, None
    fixed = fixed_frequency(supported_ranges(hass, entity_id))
    if fixed is not None:
        return fixed, RF_FREQUENCY_SOURCE_RECEIVER
    return None, None


FORM_SELECT = "select"
FORM_NUMBER = "number"
FORM_BOTH = "both"
FORM_FIXED = "fixed"
FORM_NONE = "none"


def receiver_frequency(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    """Everything the panel draws a receiver's frequency control from.

    One row per radio receiver (``hair/rf/receiver_tuning``). The server
    decides the ``form``, so no rule lives in two places: ``select``
    (presets), ``number`` (any value), ``both``, ``fixed`` (one declared
    value, nothing to set) or ``none``. Frequencies are in Hz. ``now``
    is where it listens: an open window's carrier (or its sweep) while
    one listens, else what ``rf_tune.listening_now`` says, else the one
    fixed value. ``accepts`` is what HAIR will set it to
    (``rf_tune.accepted_ranges``), ``[]`` for a fixed receiver or one
    with nothing to set. ``trusted`` is False for the settle after HAIR set it.
    """
    from .rf_tune import (
        NOW_HZ,
        NOW_NONE,
        NOW_SOURCE_RECEIVER,
        NOW_SWEEP,
        NOW_UNKNOWN,
        _unit_factor,
        accepted_ranges,
        declared,
        listening_now,
        trusted,
        tuning_source,
    )

    state = hass.states.get(entity_id)
    ranges = supported_ranges(hass, entity_id) or []
    decl = declared(hass, entity_id)
    number, number_source = tuning_source(hass, entity_id, decl)
    select_state = hass.states.get(decl.select) if decl.select else None
    current_option = getattr(select_state, "state", None)

    presets = []
    for option, hz in decl.options:
        preset: dict[str, Any] = {
            "option": option, "hz": hz, "current": option == current_option,
        }
        if number is not None and option == decl.number_option:
            preset["number"] = True
        presets.append(preset)

    number_row = None
    if number is not None:
        number_state = hass.states.get(number)
        factor = _unit_factor(number_state) or 1_000_000

        def to_hz(value: Any) -> int | None:
            try:
                return round(float(value) * factor)
            except (TypeError, ValueError):
                return None

        attrs = getattr(number_state, "attributes", {}) or {}
        number_row = {
            "entity_id": number,
            "min_hz": to_hz(attrs.get("min")),
            "max_hz": to_hz(attrs.get("max")),
            "step_hz": to_hz(attrs.get("step")),
            "source": number_source,
        }

    fixed = fixed_frequency(ranges)
    if decl.select is not None and number is not None:
        form = FORM_BOTH
    elif decl.select is not None:
        form = FORM_SELECT
    elif number is not None:
        form = FORM_NUMBER
    elif fixed is not None:
        form = FORM_FIXED
    else:
        form = FORM_NONE

    accepts = (
        [] if form in (FORM_FIXED, FORM_NONE)
        else [[low, high] for low, high in accepted_ranges(hass, entity_id, decl, number)]
    )

    windowed = state is not None and says_capture(state)
    listening = windowed and state.attributes.get("capturing") is True
    now: dict[str, Any] | None = None
    if listening:
        phase = state.attributes.get(ATTR_CAPTURE_PHASE)
        window = state.attributes.get(ATTR_FREQUENCY_HZ)
        if phase == PHASE_SWEEPING:
            now = {"kind": NOW_SWEEP, "hz": None, "source": NOW_SOURCE_RECEIVER}
        elif phase == PHASE_LISTENING and _positive_int(window):
            now = {"kind": NOW_HZ, "hz": window, "source": NOW_SOURCE_RECEIVER}
    if now is None:
        kind, hz, source = listening_now(hass, entity_id, decl, number)
        if kind == NOW_NONE and fixed is not None:
            kind, hz, source = NOW_HZ, fixed, FORM_FIXED
        elif kind == NOW_NONE and form != FORM_NONE:
            kind = NOW_UNKNOWN
        now = {"kind": kind, "hz": hz, "source": source}

    return {
        "receiver_entity_id": entity_id,
        "form": form,
        "ranges": [[low, high] for low, high in ranges],
        "presets": presets,
        "select": decl.select,
        "number": number_row,
        "now": now,
        "accepts": accepts,
        "trusted": trusted(entity_id),
        "windowed": windowed,
        "listening": listening,
    }


def listens_to(state: Any) -> bool:
    """Whether HAIR subscribes to this receiver: a capture device, available."""
    return (
        is_rf_receiver_state(state)
        and state.state != STATE_UNAVAILABLE
        and says_capture(state)
    )


def is_always_on(state: Any) -> bool:
    """An available radio receiver that listens all the time (no ``capturing``)."""
    return (
        is_rf_receiver_state(state)
        and state.state != STATE_UNAVAILABLE
        and not says_capture(state)
    )


class RfReceiverTracker:
    """Keeps HAIR subscribed to every radio receiver: capture devices and
    always-on receivers alike, from the moment one appears.

    Mirrors the infrared path in ``signal_monitor``: the domain
    add/remove trackers catch receivers appearing, a state watcher over
    every radio receiver catches one becoming available or becoming a
    capture device, and a receiver going unavailable releases its
    subscription, because across a reload its entity object is replaced
    and a handle on the old one would hear nothing. Coming back,
    reconcile subscribes the current object.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        on_signal: Callable[[Any, str], bool | None],
        *,
        on_attach: Callable[[str], None] | None = None,
        on_detach: Callable[[str], None] | None = None,
    ) -> None:
        self._hass = hass
        self._on_signal = on_signal
        # Always-on receivers: who to tell when HAIR starts or stops
        # hearing one.
        self._on_attach = on_attach
        self._on_detach = on_detach
        self._always_on: set[str] = set()
        self._subs: dict[str, CALLBACK_TYPE] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._watch_unsub: CALLBACK_TYPE | None = None
        self._watched: tuple[str, ...] = ()

    @property
    def subscribed(self) -> list[str]:
        """The receivers HAIR is listening to now."""
        return sorted(self._subs)

    @callback
    def async_start(self) -> None:
        """Track the radio domain and subscribe to what is there."""
        self._unsubs.append(
            async_track_state_added_domain(self._hass, RF_DOMAIN, self._on_added)
        )
        self._unsubs.append(
            async_track_state_removed_domain(self._hass, RF_DOMAIN, self._on_removed)
        )
        self.reconcile()

    @callback
    def async_stop(self) -> None:
        """Release every subscription and tracker."""
        for unsub in self._unsubs:
            with contextlib.suppress(Exception):
                unsub()
        self._unsubs.clear()
        if self._watch_unsub is not None:
            with contextlib.suppress(Exception):
                self._watch_unsub()
            self._watch_unsub = None
        for entity_id in list(self._subs):
            self._release(entity_id)

    @callback
    def _on_added(self, event: Event) -> None:
        entity_id = (event.data or {}).get("entity_id")
        if entity_id in self._subs:
            self._release(entity_id)
        self.reconcile()

    @callback
    def _on_removed(self, event: Event) -> None:
        entity_id = (event.data or {}).get("entity_id")
        if entity_id in self._subs:
            self._release(entity_id)
        self.reconcile()

    @callback
    def _on_state(self, event: Event) -> None:
        """A radio receiver's state changed: subscribe or release as needed.

        Every heard code bumps the receiver's state, so the common case
        (already subscribed, still a capture device) returns at once.
        """
        data = event.data or {}
        entity_id = data.get("entity_id")
        new_state = data.get("new_state")
        wanted = self._wanted(entity_id, new_state)
        if not wanted and entity_id in self._subs:
            self._release(entity_id)
        elif wanted and entity_id not in self._subs:
            self._subscribe(entity_id)

    @callback
    def reconcile(self) -> None:
        """Bring subscriptions in line with the receivers present now.

        Idempotent; one bad receiver never stops the loop.
        """
        receivers = rf_receiver_ids(self._hass)
        states = self._hass.states
        for entity_id in [e for e in self._subs if e not in receivers]:
            self._release(entity_id)
        for entity_id in receivers:
            wanted = self._wanted(entity_id, states.get(entity_id))
            if wanted and entity_id not in self._subs:
                self._subscribe(entity_id)
            elif not wanted and entity_id in self._subs:
                self._release(entity_id)
        watched = tuple(receivers)
        if watched != self._watched:
            if self._watch_unsub is not None:
                self._watch_unsub()
                self._watch_unsub = None
            if watched:
                self._watch_unsub = async_track_state_change_event(
                    self._hass, list(watched), self._on_state
                )
            self._watched = watched

    def _wanted(self, entity_id: str | None, state: Any) -> bool:
        """Every radio receiver that can hear: a capture device or an always-on one."""
        if entity_id is None:
            return False
        return listens_to(state) or is_always_on(state)

    @callback
    def _subscribe(self, entity_id: str) -> None:
        try:
            from homeassistant.components.radio_frequency import (  # type: ignore[attr-defined]
                async_subscribe_receiver,
            )
        except ImportError:
            return
        try:
            unsub = async_subscribe_receiver(
                self._hass,
                entity_id,
                lambda signal, rid=entity_id: self._on_signal(signal, rid),
            )
        except Exception:
            _LOGGER.debug(
                "Could not subscribe to radio receiver %s yet", entity_id,
                exc_info=True,
            )
            return
        self._subs[entity_id] = unsub
        if is_always_on(self._hass.states.get(entity_id)):
            self._always_on.add(entity_id)
            if self._on_attach is not None:
                self._on_attach(entity_id)
        _LOGGER.debug("Subscribed to radio receiver %s", entity_id)

    @callback
    def _release(self, entity_id: str) -> None:
        unsub = self._subs.pop(entity_id, None)
        if unsub is not None:
            with contextlib.suppress(Exception):
                unsub()
        if entity_id in self._always_on:
            self._always_on.discard(entity_id)
            if self._on_detach is not None:
                self._on_detach(entity_id)
        _LOGGER.debug("Released radio receiver %s", entity_id)
