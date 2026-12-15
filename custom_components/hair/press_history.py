"""A button's recent presses, for the Mirror's history popover.

Each trigger has a Button entity (event.py) whose events are Home
Assistant's button types: Pressed (``single_press``), Held
(``long_press_start``) and Released (``long_press_end``), with the press's
``duration_s`` and receiver in the event's data. Home Assistant's recorder
already keeps that entity's history, so HAIR stores nothing for this: the
popover reads the last presses back from the recorder, as far back as it
keeps them (ten days unless the user changed it).

``fold_presses`` turns the entity's states into presses: a Held and its
Released are one held press, with the Released's duration; a Pressed is
a press; a Held with no Released yet, from inside Home Assistant's own
hold timeout, is a press held right now. Each press's time is when it
started, its end less its duration, and its receiver is the one the
event names (``receiver_entity_id``).

The entity restores its last event after every restart or reload, and
the recorder writes that as a new row. The state is the event's own
time, unique per event, so a state read once is never read again, and
the rows are taken in the events' order, not the rows'.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    BUTTON_EVENT_HELD,
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    DOMAIN,
    HOLD_TIMEOUT_S,
)

# The most presses the popover lists, and how far back it asks the
# recorder (the recorder's own keep window is usually shorter).
PRESS_HISTORY_MAX = 50
PRESS_HISTORY_DAYS = 30
# The most rows it reads: two events per held press, and room for the
# rows restarts write again (a restored last event each time).
PRESS_HISTORY_ROWS = PRESS_HISTORY_MAX * 3


def button_entity_id(hass: HomeAssistant, trigger_id: str) -> str | None:
    """The trigger's Button entity, from the registry, or None."""
    from homeassistant.helpers import entity_registry as er

    from .entity_factory import trigger_button_unique_id

    try:
        found = er.async_get(hass).async_get_entity_id(
            "event", DOMAIN, trigger_button_unique_id(trigger_id)
        )
    except Exception:
        return None
    return found if isinstance(found, str) else None


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _duration(attrs: dict[str, Any]) -> float | None:
    value = attrs.get("duration_s")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0.0, float(value))


def _press(at: datetime, *, held: bool, duration: float | None, receiver: Any,
           now: bool = False) -> dict[str, Any]:
    start = at - timedelta(seconds=duration) if duration else at
    return {
        "at": start.isoformat(),
        "held": held,
        "duration_s": round(duration, 1) if duration is not None else None,
        "receiver": receiver if isinstance(receiver, str) else None,
        "held_now": now,
    }


def _events(
    states: Iterable[tuple[Any, dict[str, Any]]],
) -> list[tuple[datetime, dict[str, Any]]]:
    """The button events in ``states``, each once, newest first."""
    seen: set[datetime] = set()
    events: list[tuple[datetime, dict[str, Any]]] = []
    for when, attrs in states:
        at = _parse_time(when)
        if at is None or at in seen:
            continue  # not an event, or one a restart wrote again
        seen.add(at)
        events.append((at, attrs or {}))
    events.sort(key=lambda event: event[0], reverse=True)
    return events


def fold_presses(
    states: Iterable[tuple[Any, dict[str, Any]]],
    limit: int = PRESS_HISTORY_MAX,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Presses from the Button entity's states, newest first.

    ``states`` are (when, attributes) pairs from the recorder; ``when`` is
    the event's time (the entity's state). Anything that is not one of the
    three button events (unknown, unavailable) is skipped, and so is a row
    a restart wrote again.
    """
    now = now or datetime.now(UTC)
    presses: list[dict[str, Any]] = []
    released_after = False  # a Released newer than the Held now read
    for at, attrs in _events(states):
        if len(presses) >= limit:
            break
        kind = attrs.get("event_type")
        receiver = attrs.get("receiver_entity_id")
        if kind == BUTTON_EVENT_RELEASED:
            presses.append(_press(at, held=True, duration=_duration(attrs),
                                  receiver=receiver))
            released_after = True
        elif kind == BUTTON_EVENT_HELD:
            if released_after:
                released_after = False  # its Released is already listed
                continue
            # The newest event, from inside Home Assistant's hold timeout:
            # still held. Older, it was left by a restart mid-hold.
            live = not presses and (now - at).total_seconds() <= HOLD_TIMEOUT_S
            presses.append(_press(at, held=True, duration=None,
                                  receiver=receiver, now=live))
        elif kind == BUTTON_EVENT_PRESSED:
            released_after = False
            presses.append(_press(at, held=False, duration=_duration(attrs),
                                  receiver=receiver))
    return presses


async def recent_presses(hass: HomeAssistant, trigger_id: str) -> dict[str, Any]:
    """The trigger's recent presses, from the recorder.

    ``available`` is False when there is no recorder or no Button entity,
    so the popover can say so instead of showing an empty list.
    """
    entity_id = button_entity_id(hass, trigger_id)
    if entity_id is None or "recorder" not in getattr(hass.config, "components", set()):
        return {"available": False, "entity_id": entity_id, "presses": []}
    try:
        from homeassistant.components.recorder import get_instance, history
    except ImportError:
        return {"available": False, "entity_id": entity_id, "presses": []}
    start = datetime.now(UTC) - timedelta(days=PRESS_HISTORY_DAYS)
    found = await get_instance(hass).async_add_executor_job(
        lambda: history.state_changes_during_period(
            hass,
            start,
            None,
            entity_id,
            False,  # no_attributes: the attributes are the point
            True,  # descending: newest first
            PRESS_HISTORY_ROWS,
            False,  # include_start_time_state
        )
    )
    states = found.get(entity_id, []) if isinstance(found, dict) else []
    pairs = [(s.state, dict(s.attributes or {})) for s in states]
    return {"available": True, "entity_id": entity_id, "presses": fold_presses(pairs)}
