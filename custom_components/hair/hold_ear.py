"""Hold timing: a second infrared receiver that only says "still held".

A receiver that keeps an air conditioner press whole has to wait out
long silences (``idle: 80ms``), so a remote whose repeats come closer
together than that (Samsung, Sony, JVC) reaches HAIR as one capture,
after the button is let go. A second receiver on the same pin with a
short ``idle`` hands over every repeat as it comes. The two are one
ear: the main receiver says WHAT the code is, as it always has, and its
partner, the hold ear, says only how long the button stays down.

ON BY ITSELF WHERE HAIR IS SURE (``hold_recognized``). A receiver times
holds without a click when all of these hold:

- its own integration-given identity says "hold": the word in its
  registry ``original_name`` or in its ``unique_id`` (ESPHome's "IR Hold
  Receiver", ``..._ir_hold_receiver``). Never the name the user gave it,
  which can say anything;
- it is an always-on infrared receiver HAIR would time (not a capture
  device, not HAIR's own observer);
- its Home Assistant device has exactly one other such receiver, the
  main one, whose own identity does not say "hold";
- that main receiver has no hold receiver of its own; and
- the user has never set it: its record has no choice and no "off".

Nothing is written for it: it is on because it is recognized, so a main
receiver that goes away (removed, moved to another device, turned into
a capture device) leaves it an ordinary receiver again, its captures
counting as before.

OTHERWISE IT IS THE USER'S CHOICE, on the hold receiver's pill in the
Sniffer: on for the receiver it times holds for (an always-on infrared
receiver on the same device), or off. Both are stored on its record in
``CaptureReceiverStore`` by registry entry id, so a rename keeps them,
and "off" stops it ever coming on by itself. A main receiver has at
most one hold receiver, and a hold receiver is never itself a main one.

WHERE HAIR IS NOT SURE it suggests, with a cue on the pill, and only
suggests:

- the name the user gave it says "hold" and its device has exactly one
  other receiver it could time holds for; or
- two receivers on one device keep handing over the same frame between
  ``HOLD_LEAD_MIN_S`` and ``HOLD_COINCIDE_S`` apart, the same one always
  first. The short ``idle`` hands its copy over first (by about 70 ms on
  the bench), so the one that comes first is the hold receiver. Two
  ordinary receivers on one node report a few ms apart in a fixed order,
  which is why a lead under ``HOLD_LEAD_MIN_S`` is no evidence; or
- its identity says "hold" but its device has two or more receivers it
  could time holds for (``hold_likely``, with no main suggested: the
  pill asks which).

A receiver the user turned off is not suggested again.

A GREY HINT (``hold_hint``) where there is no hold receiver to suggest:
an always-on infrared receiver of an ESPHome device with no other
infrared receiver at all. Some boards can add one, some can't (no room
in the chip's receive memory), and HAIR can't see which, so the pill
says "some boards can" and links to the page that says how.

WHAT A HOLD EAR'S CAPTURES DO. They leave the capture path at the very
top (``SignalMonitor._on_received_signal``), before the ditto anchors,
the echo claim, the Sniffer, the catalog, triggers, the matrix,
learning, wigs and the Mirror. Only the Candy Drawer sees them,
labelled, and the Button entities' press tracker, which gets their
timing: each frame is decoded read only and matched by identity under
the main receiver's scope, and joins the press of that button
(hold_tracker.py), so Held is told while the button is down and the
length is counted from the frames. Pieces of an air conditioner press
cut at the hold ear's small buffer therefore never become rows, fires
or codes, and match no button.

An unpaired hold ear is an ordinary receiver, as every receiver was
before this module.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .receiver_window import (
    CaptureDeviceError,
    CaptureReceiverStore,
    _store,
    says_capture,
)

# The suggestion's timing rule: the same frame on two receivers of one
# device within this long of each other, this many times, always the
# same one first.
HOLD_COINCIDE_S = 0.15
# ...and at least this far ahead. A hold receiver's short idle hands its
# copy over about 70 ms before the main receiver's (bench); two ordinary
# receivers on one node report the same frame a few ms apart, in a fixed
# order, and must not be suggested.
HOLD_LEAD_MIN_S = 0.03
HOLD_SUGGEST_AFTER = 3
# How many leading timings must agree, and how closely, for two
# captures to be one frame heard twice.
_LEAD_TIMINGS = 4
_LEAD_TOLERANCE = 0.25
_LEAD_SLACK_US = 200

# The word in a receiver's name that says it is for holds.
HOLD_NAME_WORD = "hold"

# The integration whose boards may take a hold receiver (``hold_hint``).
HOLD_HINT_PLATFORM = "esphome"

# Error codes the pairing door sends.
HOLD_NOT_PAIRABLE_CODE = "hold_not_pairable"


def _registry(hass: HomeAssistant) -> Any:
    return er.async_get(hass)


def _is_ir_receiver(hass: HomeAssistant, entity_id: str) -> bool:
    if not entity_id.startswith("infrared."):
        return False
    from .receiver_filter import is_rf_receiver

    try:
        return not is_rf_receiver(hass, entity_id)
    except Exception:
        return True  # as the subscription treats it: an infrared receiver


def _infrared_receivers(hass: HomeAssistant) -> list[str]:
    try:
        from homeassistant.components.infrared import (  # type: ignore[attr-defined]
            async_get_receivers,
        )
    except (ImportError, AttributeError):
        return []
    try:
        return [r for r in async_get_receivers(hass) if _is_ir_receiver(hass, r)]
    except Exception:
        return []


def _eligible(hass: HomeAssistant, store: CaptureReceiverStore | None, entity_id: str) -> bool:
    """An always-on infrared receiver a person points a remote at: not a
    capture device (its window is not HAIR's to time), not HAIR's own
    observer."""
    from .const import TWEEZER_OBSERVER_ATTR

    state = hass.states.get(entity_id)
    if state is not None and state.attributes.get(TWEEZER_OBSERVER_ATTR) is True:
        return False
    if says_capture(state):
        return False
    entry = _registry(hass).async_get(entity_id)
    return not (store is not None and entry is not None and store.remembered(entry.id))


def _device_of(hass: HomeAssistant, entity_id: str) -> tuple[str | None, str | None]:
    """The receiver's registry entry id and its Home Assistant device id."""
    entry = _registry(hass).async_get(entity_id)
    if entry is None:
        return None, None
    return entry.id, entry.device_id


def _entity_of(hass: HomeAssistant, entry_id: str | None) -> str | None:
    if not entry_id:
        return None
    entry = _registry(hass).async_get(entry_id)
    return entry.entity_id if entry is not None else None


def _identity_says_hold(entry: Any) -> bool:
    """The integration-given name or unique id says "hold"; never the
    name the user gave it."""
    if entry is None:
        return False
    return _says_hold(str(getattr(entry, "original_name", None) or "")) or _says_hold(
        str(getattr(entry, "unique_id", None) or "")
    )


def _touched(store: CaptureReceiverStore | None, entry_id: str | None) -> bool:
    """The user has set hold timing on this receiver, on or off."""
    return bool(store is not None and (store.hold_for(entry_id) or store.hold_declined(entry_id)))


def hold_recognized(
    hass: HomeAssistant, receiver: str | None, store: CaptureReceiverStore | None = None
) -> str | None:
    """The main receiver ``receiver`` times holds for by itself, or None.

    Only where HAIR is sure (module docstring). Cheap for every other
    receiver: a registry lookup, and out unless its identity says "hold".
    """
    if not receiver:
        return None
    registry = _registry(hass)
    entry = registry.async_get(receiver)
    if entry is None or entry.device_id is None or not _identity_says_hold(entry):
        return None
    store = store if store is not None else _store(hass)
    if _touched(store, entry.id):
        return None
    if not _is_ir_receiver(hass, receiver) or not _eligible(hass, store, receiver):
        return None
    others = []
    for other in _infrared_receivers(hass):
        if other == receiver:
            continue
        other_entry = registry.async_get(other)
        if other_entry is None or other_entry.device_id != entry.device_id:
            continue
        if _eligible(hass, store, other):
            others.append(other_entry)
    if len(others) != 1:
        return None
    main = others[0]
    if _identity_says_hold(main):
        return None
    if store is not None and (store.hold_for(main.id) or store.entry_holding_for(main.id)):
        return None
    return main.entity_id


def hold_main(
    hass: HomeAssistant, receiver: str | None, store: CaptureReceiverStore | None = None
) -> str | None:
    """The main receiver this one times holds for, or None.

    The user's choice while it still stands (both receivers in the
    registry and on one device), or, if the user never set it, the one
    HAIR recognizes. Called for every capture, so it reads only the
    registry and the store, and the device's receivers only for a
    receiver whose identity says "hold".
    """
    if not receiver:
        return None
    store = store if store is not None else _store(hass)
    if store is None:
        return None
    entry_id, device_id = _device_of(hass, receiver)
    main_entry_id = store.hold_for(entry_id)
    if not main_entry_id:
        return hold_recognized(hass, receiver, store)
    if device_id is None:
        return None
    main = _registry(hass).async_get(main_entry_id)
    if main is None or main.device_id != device_id or main.entity_id == receiver:
        return None
    # A stored pair is only trusted as the doors would have made it (a
    # hand-edited file, a restore, a bug): a hold receiver never times
    # for another hold receiver, so a cycle leaves both hearing, and a
    # main receiver has one hold receiver, the first on record.
    if store.hold_for(main.id):
        return None
    first = store.entry_holding_for(main.id)
    if first is not None and first != entry_id:
        return None
    return main.entity_id


def _holder_of(
    hass: HomeAssistant, main: str, store: CaptureReceiverStore | None
) -> str | None:
    """The receiver timing ``main``'s holds, chosen or recognized."""
    main_entry, device_id = _device_of(hass, main)
    chosen = _entity_of(hass, store.entry_holding_for(main_entry)) if store else None
    if chosen is not None and hold_main(hass, chosen, store) == main:
        return chosen
    if device_id is None:
        return None
    registry = _registry(hass)
    for other in _infrared_receivers(hass):
        entry = registry.async_get(other)
        if other == main or entry is None or entry.device_id != device_id:
            continue
        if hold_recognized(hass, other, store) == main:
            return other
    return None


def hold_choices(
    hass: HomeAssistant, receiver: str, store: CaptureReceiverStore | None = None
) -> list[str]:
    """The receivers this one could time holds for.

    The always-on infrared receivers on its own device, other than
    itself, that are not hold ears themselves. Empty for a receiver that
    is itself the main receiver of a pair, or not eligible at all.
    """
    store = store if store is not None else _store(hass)
    if not _is_ir_receiver(hass, receiver) or not _eligible(hass, store, receiver):
        return []
    entry_id, device_id = _device_of(hass, receiver)
    if device_id is None:
        return []
    if store is not None and store.entry_holding_for(entry_id):
        return []
    if _holder_of(hass, receiver, store) is not None:
        return []
    registry = _registry(hass)
    out: list[str] = []
    for other in _infrared_receivers(hass):
        if other == receiver:
            continue
        entry = registry.async_get(other)
        if entry is None or entry.device_id != device_id:
            continue
        if not _eligible(hass, store, other):
            continue
        if hold_main(hass, other, store) is not None:
            continue
        out.append(other)
    return sorted(out)


def set_hold_for(
    hass: HomeAssistant,
    receiver: str,
    main: str | None,
    store: CaptureReceiverStore | None = None,
    *,
    declined: str | None = None,
) -> None:
    """Pair ``receiver`` as ``main``'s hold ear, or unpair it (``main`` None).

    ``declined`` is a suggested main receiver the user turned down. Raises
    ``CaptureDeviceError`` for a pair HAIR would not keep.
    """
    store = store if store is not None else _store(hass)
    entry_id, _device = _device_of(hass, receiver)
    if store is None or entry_id is None:
        raise CaptureDeviceError(
            HOLD_NOT_PAIRABLE_CODE, f"{receiver} is not a receiver HAIR knows"
        )
    if main is None:
        # Off is remembered, so a receiver HAIR recognizes does not come
        # back on by itself: the main receiver named, or the one it had.
        declined = declined or hold_main(hass, receiver, store)
        declined_entry, _ = _device_of(hass, declined) if declined else (None, None)
        store.set_hold_for(entry_id, None, declined=declined_entry)
        return
    paired = hold_main(hass, receiver, store)
    if main not in hold_choices(hass, receiver, store) and main != paired:
        raise CaptureDeviceError(
            HOLD_NOT_PAIRABLE_CODE,
            f"{receiver} cannot time holds for {main}",
        )
    main_entry, _ = _device_of(hass, main)
    holder = store.entry_holding_for(main_entry)
    if holder and holder != entry_id:
        # A main receiver has one hold ear: the new one replaces it.
        store.set_hold_for(holder, None)
    store.set_hold_for(entry_id, main_entry)


def hold_ears(hass: HomeAssistant, store: CaptureReceiverStore | None = None) -> dict[str, str]:
    """Every standing pair, hold ear to main receiver."""
    store = store if store is not None else _store(hass)
    if store is None:
        return {}
    out: dict[str, str] = {}
    receivers = {_entity_of(hass, entry_id) for entry_id in store.entry_ids()}
    receivers.update(_infrared_receivers(hass))
    for receiver in sorted(r for r in receivers if r):
        main = hold_main(hass, receiver, store)
        if main:
            out[receiver] = main
    return out


def _receiver_name(hass: HomeAssistant, entity_id: str) -> str:
    entry = _registry(hass).async_get(entity_id)
    names = []
    if entry is not None:
        names.extend([getattr(entry, "name", None), getattr(entry, "original_name", None)])
    state = hass.states.get(entity_id)
    if state is not None:
        names.append(state.attributes.get("friendly_name"))
    return " ".join(str(n) for n in names if n)


def _says_hold(name: str) -> bool:
    words = "".join(c if c.isalnum() else " " for c in name.casefold()).split()
    return HOLD_NAME_WORD in words


@dataclass
class _Heard:
    at: float
    lead: tuple[int, ...]


def _lead(timings: Any) -> tuple[int, ...]:
    try:
        return tuple(abs(int(v)) for v in list(timings or [])[:_LEAD_TIMINGS])
    except (TypeError, ValueError):
        return ()


def _same_lead(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    if len(a) < _LEAD_TIMINGS or len(b) < _LEAD_TIMINGS:
        return False
    return all(
        abs(x - y) <= max(_LEAD_SLACK_US, _LEAD_TOLERANCE * max(x, y))
        for x, y in zip(a, b, strict=False)
    )


class HoldEarSuggester:
    """Notices receivers that look like a hold ear and its main receiver.

    In memory only: the name rule needs no history, and the timing rule
    rebuilds in a few presses after a restart.
    """

    def __init__(self, hass: HomeAssistant, now: Callable[[], float] = time.monotonic) -> None:
        self._hass = hass
        self._now = now
        self._last: dict[str, _Heard] = {}
        # (first, second) -> how often ``first`` handed the frame over first.
        self._first: dict[tuple[str, str], int] = {}

    def observe(self, receiver: str | None, timings: Any) -> None:
        """A capture an unpaired infrared receiver handed over."""
        if not receiver or not receiver.startswith("infrared."):
            return
        lead = _lead(timings)
        now = self._now()
        _entry, device_id = _device_of(self._hass, receiver)
        if device_id is not None and lead:
            registry = _registry(self._hass)
            for other, heard in self._last.items():
                ahead_s = now - heard.at
                if other == receiver or not HOLD_LEAD_MIN_S <= ahead_s <= HOLD_COINCIDE_S:
                    continue
                entry = registry.async_get(other)
                if entry is None or entry.device_id != device_id:
                    continue
                if _same_lead(heard.lead, lead):
                    key = (other, receiver)
                    self._first[key] = self._first.get(key, 0) + 1
        self._last[receiver] = _Heard(now, lead)

    def _has_hold_ear(self, main: str, store: CaptureReceiverStore | None) -> bool:
        return _holder_of(self._hass, main, store) is not None

    def suggested(
        self, receiver: str, store: CaptureReceiverStore | None = None
    ) -> str | None:
        """The main receiver HAIR suggests ``receiver`` times holds for."""
        store = store if store is not None else _store(self._hass)
        choices = hold_choices(self._hass, receiver, store)
        if not choices or hold_main(self._hass, receiver, store):
            return None
        entry_id, _device = _device_of(self._hass, receiver)
        if store is not None and store.hold_declined(entry_id):
            return None  # the user turned it off: never suggested again
        if len(choices) == 1 and _says_hold(_receiver_name(self._hass, receiver)):
            main = choices[0]
            if self._has_hold_ear(main, store):
                return None
            return main
        for main in choices:
            if self._has_hold_ear(main, store):
                continue
            ahead = self._first.get((receiver, main), 0)
            behind = self._first.get((main, receiver), 0)
            if ahead >= HOLD_SUGGEST_AFTER and behind == 0:
                return main
        return None


def hold_hint(
    hass: HomeAssistant, receiver: str, store: CaptureReceiverStore | None = None
) -> bool:
    """The pill's grey hint: an always-on ESPHome infrared receiver whose
    device has no other infrared receiver (module docstring).

    Counted as the board has them, a capture device included: a device
    with two receivers of any kind shows it on neither.
    """
    registry = _registry(hass)
    entry = registry.async_get(receiver)
    if entry is None or entry.device_id is None:
        return False
    if getattr(entry, "platform", None) != HOLD_HINT_PLATFORM:
        return False
    store = store if store is not None else _store(hass)
    if not _is_ir_receiver(hass, receiver) or not _eligible(hass, store, receiver):
        return False
    for other in _infrared_receivers(hass):
        if other == receiver:
            continue
        other_entry = registry.async_get(other)
        if other_entry is not None and other_entry.device_id == entry.device_id:
            return False
    return True


def hold_suggester(hass: HomeAssistant) -> HoldEarSuggester | None:
    """The signal monitor's suggester, if the integration is loaded."""
    from .const import DOMAIN

    for value in hass.data.get(DOMAIN, {}).values():
        monitor = value.get("signal_monitor") if isinstance(value, dict) else None
        suggester = getattr(monitor, "hold_suggester", None)
        if isinstance(suggester, HoldEarSuggester):
            return suggester
    return None


def hold_row_fields(
    hass: HomeAssistant, receiver: str, store: CaptureReceiverStore | None = None
) -> dict[str, Any]:
    """What an always-on infrared receiver's Sniffer pill says about holds.

    ``hold_for``: the main receiver it times holds for, chosen or
    recognized, or None.
    ``hold_choices``: what it could time holds for.
    ``hold_suggested``: the main receiver HAIR suggests, or None.
    ``hold_likely``: HAIR thinks it is a hold receiver that is off (the
    pill's cue), with or without a main receiver to suggest.
    ``hold_candidate``: its pill shows the stopwatch. Only a receiver
    that is, or could be, a hold receiver: on, suggested, likely, or set
    by the user before. A main receiver HAIR chose never shows one. One
    that shows it keeps it through every click: with its partner on, it
    shows off and ``hold_ear`` names the partner.
    ``hold_ear``: the receiver timing this one's holds, when it is a
    main receiver.
    ``hold_hint``: the grey hint, on a lone ESPHome receiver (``hold_hint``).
    """
    store = store if store is not None else _store(hass)
    paired = hold_main(hass, receiver, store)
    choices = hold_choices(hass, receiver, store) if paired is None else []
    suggester = hold_suggester(hass)
    suggested = (
        suggester.suggested(receiver, store) if suggester is not None and choices else None
    )
    entry_id, _device = _device_of(hass, receiver)
    turned_off = bool(store is not None and store.hold_declined(entry_id))
    named = bool(choices) and _says_hold(_receiver_name(hass, receiver))
    if suggested is None and named and not turned_off:
        # The name rule needs no history, so it holds before the monitor is up.
        suggested = choices[0] if len(choices) == 1 else None
    likely = bool(choices) and not turned_off and (suggested is not None or named)
    holder = _holder_of(hass, receiver, store) if paired is None else None
    # A stopwatch once shown stays shown: on, likely, or set by the user
    # before, whether its partner is on or not (then it shows off, and
    # names the receiver timing its holds). It goes only when there is
    # nothing left to time for, which no click on a pill causes.
    candidate = paired is not None or (
        (bool(choices) or holder is not None) and (likely or _touched(store, entry_id))
    )
    return {
        "hold_for": paired,
        "hold_choices": [
            {"entity_id": c, "name": _receiver_name(hass, c) or c} for c in choices
        ],
        "hold_suggested": suggested,
        "hold_likely": likely,
        "hold_candidate": candidate,
        "hold_ear": holder,
        "hold_hint": hold_hint(hass, receiver, store),
    }
