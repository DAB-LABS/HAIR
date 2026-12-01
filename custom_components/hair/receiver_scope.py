"""Receiver scope that outlives its receiver.

A named Remote hears only through the receivers in its
``receiver_scope``, and a drawer trigger through its own
``receiver_entity_ids`` (an empty list hears through every receiver).
Both are entity ids, written once. When a receiver's entity id goes
away, the scope keeps the dead id and the Remote quietly stops firing.

Two things keep that from being silent:

- **A rename is followed.** When the entity registry renames a
  receiver, the old id is rewritten to the new one in every Remote's
  scope and every trigger's, and the store is saved once.
- **What can't be followed is named.** ``receivers_gone`` says which ids
  in a scope Home Assistant no longer has, so the panel can show them
  as gone and offer to remove them.

Nothing here ever adds a receiver to a scope. A board swapped for a new
one with a new id is the user's to pick; widening scope is their
choice.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

_LOGGER = logging.getLogger(__name__)


def _renamed(ids: list[str], old_id: str, new_id: str) -> list[str] | None:
    """``ids`` with ``old_id`` replaced by ``new_id`` in its place, or None
    when ``old_id`` isn't there. A scope that already holds ``new_id``
    keeps one copy, where it first stood."""
    if old_id not in ids:
        return None
    out: list[str] = []
    for entity_id in ids:
        entity_id = new_id if entity_id == old_id else entity_id
        if entity_id not in out:
            out.append(entity_id)
    return out


def follow_receiver_rename(store: Any, old_id: str, new_id: str) -> bool:
    """Rewrite ``old_id`` to ``new_id`` in every Remote's scope and every
    trigger's. True when anything changed; the caller saves."""
    if not old_id or not new_id or old_id == new_id:
        return False
    changed = False
    for remote in store.get_all_trigger_remotes():
        scope = _renamed(list(remote.receiver_scope), old_id, new_id)
        if scope is not None:
            remote.receiver_scope = scope
            store.update_trigger_remote(remote)
            changed = True
    for trigger in store.get_all_triggers():
        ids = _renamed(list(trigger.receiver_entity_ids), old_id, new_id)
        if ids is not None:
            trigger.receiver_entity_ids = ids
            store.update_trigger(trigger)
            changed = True
    return changed


def receivers_gone(hass: Any, entity_ids: Iterable[str]) -> list[str]:
    """The ids, in order, that Home Assistant's entity registry no longer
    has. A receiver that is only offline, or disabled, is still in the
    registry and is not gone. If the registry can't be read, nothing is
    called gone."""
    ids = list(entity_ids)
    if not ids:
        return []
    try:
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(hass)
        return [entity_id for entity_id in ids if registry.async_get(entity_id) is None]
    except Exception:
        _LOGGER.debug("Receiver scope: entity registry unreadable", exc_info=True)
        return []


def register_receiver_rename_follow(hass: Any, store: Any) -> Callable[[], None]:
    """Follow receiver renames for as long as the entry is loaded.

    Listens to the entity registry's update event, as ``send_plan`` does
    for its cache. Only an ``update`` that carries ``old_entity_id`` is a
    rename. Always returns an unsubscribe callable for
    ``async_on_unload``.
    """

    def _noop() -> None:
        """Nothing was subscribed, so there is nothing to undo."""

    try:
        from homeassistant.core import callback
        from homeassistant.helpers.entity_registry import (
            EVENT_ENTITY_REGISTRY_UPDATED,
        )
    except Exception:  # pragma: no cover - HA always provides this
        return _noop

    # A callback, so it runs in the event loop: it touches the store and
    # schedules the save.
    @callback
    def _on_registry_update(event: Any) -> None:
        data = getattr(event, "data", None) or {}
        if data.get("action") != "update":
            return
        old_id = data.get("old_entity_id")
        new_id = data.get("entity_id")
        if not old_id or not new_id:
            return
        try:
            changed = follow_receiver_rename(store, old_id, new_id)
        except Exception:
            _LOGGER.exception("Receiver scope: following %s failed", old_id)
            return
        if changed:
            _LOGGER.info(
                "Receiver scope: %s is now %s on the Remotes and triggers that used it",
                old_id,
                new_id,
            )
            hass.async_create_task(store.async_save())

    try:
        return hass.bus.async_listen(
            EVENT_ENTITY_REGISTRY_UPDATED, _on_registry_update
        ) or _noop
    except Exception:  # a bus that will not listen must not block setup
        return _noop
