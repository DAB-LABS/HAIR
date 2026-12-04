"""Paired rolling remotes: the remotes a user learned, and their counters.

A rolling remote's press is filed by its fixed part (``rf_family``), and
today's replay check (``rf_replay``) keeps the last counter in memory
only, so the first replay after a restart gets through. Pairing a remote
keeps its last accepted counter in its own store:

- A press fires when its counter is 1 to ``PAIR_WINDOW_PRESSES`` presses
  ahead of the stored one. That moves the counter on.
- The same counter again within ``HELD_S`` is one press held down,
  dropped quietly.
- Behind or equal is a replay: refused, counted, and shown on the
  remote's card.
- Further ahead than the window is out of step: nothing fires, and the
  very next counter after that press brings the remote back in step, as
  a garage receiver does. One recording far ahead never fires.

Only the families with a readable counter keep one (``FAMILY_STEP``).
A KeeLoq remote pairs by its serial: its counter is inside the
encryption, so nothing rolling is stored and today's check stays.

A remote that isn't paired is left to ``rf_replay`` exactly as before.
Nothing here sends anything, and no counter is ever logged.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from .const import PAIR_SAVE_DELAY_S, PAIR_STORAGE_KEY, PAIR_WINDOW_PRESSES
from .rf_replay import HELD, HELD_S, NEW, REPLAY

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1

# What a counter advances by on one press, per family with a readable one.
FAMILY_STEP = {"secplus_v1": 3, "somfy_rts": 1}
# The counter's size, per family.
FAMILY_MODULO = {"secplus_v1": 1 << 32, "somfy_rts": 1 << 16}
# Families that can be paired: those with a counter, and KeeLoq by serial.
PAIRABLE = frozenset(FAMILY_STEP) | {"keeloq"}

# A press too far ahead of a paired remote's counter.
OUT_OF_STEP = "out_of_step"


@dataclass
class Pairing:
    """One learned remote."""

    family: str
    remote: str
    name: str
    learned_at: str
    counter: int | None = None
    refused: int = 0
    last_refused: str | None = None
    # A press seen too far ahead, waiting for the next one. Memory only.
    pending: int | None = None
    held_at: float | None = None

    @property
    def out_of_step(self) -> bool:
        return self.pending is not None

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
            "counter": self.counter,
            "refused": self.refused,
            "last_refused": self.last_refused,
        }


def _key(family: str, remote: str) -> tuple[str, str]:
    return (family, remote)


class RollingPairs:
    """The paired remotes of one HAIR instance, and their store."""

    def __init__(self, hass: Any, store: Any | None = None) -> None:
        if store is None:
            from homeassistant.helpers.storage import Store

            store = Store(hass, STORAGE_VERSION, PAIR_STORAGE_KEY)
        self._store = store
        self._pairs: dict[tuple[str, str], Pairing] = {}
        self._dirty = False

    async def async_load(self) -> None:
        raw = await self._store.async_load() or {}
        records = raw.get("pairs") if isinstance(raw, dict) else None
        pairs: dict[tuple[str, str], Pairing] = {}
        for record in records if isinstance(records, list) else []:
            pairing = _from_record(record)
            if pairing is not None:
                pairs[_key(pairing.family, pairing.remote)] = pairing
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
        """Learn a remote, or learn it again. KeeLoq keeps no counter."""
        if family not in PAIRABLE:
            raise ValueError(f"{family} cannot be paired")
        kept = counter if family in FAMILY_STEP and counter is not None else None
        pairing = Pairing(
            family=family, remote=remote, name=name, learned_at=now_iso,
            counter=None if kept is None else int(kept) % FAMILY_MODULO[family],
        )
        self._pairs[_key(family, remote)] = pairing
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

    def check(self, identity: Any, now: float, now_iso: str) -> str | None:
        """``NEW``, ``HELD``, ``REPLAY`` or ``OUT_OF_STEP`` for a paired
        remote's press, or None when this check doesn't apply (not
        paired, no counter to read, or a seed word): the caller then uses
        today's in-memory check."""
        family = getattr(identity, "family", None)
        rolling = getattr(identity, "rolling", None)
        if family not in FAMILY_STEP or rolling is None or getattr(identity, "seed", False):
            return None
        pairing = self.get(family, identity.remote)
        if pairing is None or pairing.counter is None:
            return None
        step = FAMILY_STEP[family]
        modulo = FAMILY_MODULO[family]
        counter = int(rolling) % modulo
        if (
            counter == pairing.counter
            and pairing.held_at is not None
            and now - pairing.held_at < HELD_S
        ):
            pairing.held_at = now
            return HELD
        ahead = (counter - pairing.counter) % modulo
        if 1 <= ahead <= PAIR_WINDOW_PRESSES * step:
            return self._accept(pairing, counter, now)
        if 1 <= ahead < modulo // 2:
            # Further ahead than the window: only the very next press
            # after this one brings the remote back in step.
            if (
                pairing.pending is not None
                and 1 <= (counter - pairing.pending) % modulo <= step
            ):
                return self._accept(pairing, counter, now)
            pairing.pending = counter
            return OUT_OF_STEP
        pairing.refused += 1
        pairing.last_refused = now_iso
        self._save()
        return REPLAY

    def _accept(self, pairing: Pairing, counter: int, now: float) -> str:
        pairing.counter = counter
        pairing.pending = None
        pairing.held_at = now
        self._save()
        return NEW


def _from_record(record: Any) -> Pairing | None:
    if not isinstance(record, dict):
        return None
    family = record.get("family")
    remote = record.get("remote")
    if family not in PAIRABLE or not isinstance(remote, str) or not remote:
        return None
    counter = record.get("counter")
    if family not in FAMILY_STEP or not isinstance(counter, int):
        counter = None
    refused = record.get("refused")
    last = record.get("last_refused")
    name = record.get("name")
    learned = record.get("learned_at")
    return Pairing(
        family=family,
        remote=remote,
        name=name if isinstance(name, str) and name else remote,
        learned_at=learned if isinstance(learned, str) else "",
        counter=counter,
        refused=refused if isinstance(refused, int) and refused > 0 else 0,
        last_refused=last if isinstance(last, str) else None,
    )
