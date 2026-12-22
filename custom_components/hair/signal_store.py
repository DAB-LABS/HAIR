"""Persistent storage for the HAIR unknown-signal catalog.

Separate from ``HAIRStore`` (which holds configured devices) so that
clearing unknown signals never touches user-configured devices, and
vice versa.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    HEARD_BY_PRESS_S,
    MEDIUM_IR,
    MEDIUM_RF,
    MIRROR_DEVICE_FP,
    PRESSED_AGAIN_MIN_S,
    ROLLING_SUSPECTED,
    SIGNAL_BUFFER_MAX_DEVICES,
    SIGNAL_EVICT_AGE_DAYS,
    SIGNAL_EVICT_MIN_HITS,
    SIGNAL_MAX_SIGNALS_PER_DEVICE,
    SIGNAL_MAX_TOTAL_SIGNALS,
    SIGNAL_SAVE_DEBOUNCE_S,
    SIGNAL_SAVE_MAX_DELAY_S,
    SIGNAL_STORAGE_KEY,
    SIGNAL_STORAGE_VERSION,
    SIGNAL_STORAGE_VERSION_MINOR,
    SUSPECTED_MAX_ROWS,
)
from .identity import (
    TIER_BYTE_HASH,
    TIER_DECODED,
    TIER_FINGERPRINT,
    SignalIdentity,
)
from .models import UnknownDevice, UnknownSignal, is_group
from .store_health import StoreHealth

_LOGGER = logging.getLogger(__name__)

# How many of a card's rows ``card_of_kind`` reads to tell its kind.
CARD_OF_KIND_ROWS = 8


def _kinds(rows: Any) -> set[str]:
    return {
        getattr(r, "medium", MEDIUM_IR) or MEDIUM_IR
        for r in rows or []
        if not is_group(r)
    }


def _device_media(hair_store: Any, device_id: str) -> set[str]:
    """The kinds of code a HAIR Device holds; empty if it is gone."""
    device = hair_store.get_device(device_id)
    return _kinds(device.commands) if device is not None else set()


# The kind a split card's name carries (GH #339 follow-up). A saved name,
# so the same in every language.
KIND_SUFFIX = {MEDIUM_IR: " (IR)", MEDIUM_RF: " (RF)"}


def label_kind_pair(ir_card: Any, rf_card: Any, base: str | None = None) -> bool:
    """Name an infrared and a radio card that share one name: "Living Room
    (IR)" and "Living Room (RF)". Only while both still carry the shared
    name (``base`` when given): a card the user renamed breaks the match,
    and then neither is touched. A name already ending in its kind is
    left alone, so running it again changes nothing. True if it renamed.
    """
    a, b = ir_card.label or "", rf_card.label or ""
    if not a or a != b or (base is not None and a != base):
        return False
    if a.endswith(KIND_SUFFIX[MEDIUM_IR]) or a.endswith(KIND_SUFFIX[MEDIUM_RF]):
        return False
    ir_card.label = a + KIND_SUFFIX[MEDIUM_IR]
    rf_card.label = a + KIND_SUFFIX[MEDIUM_RF]
    return True


def _remote_media(hair_store: Any, remote_id: str) -> set[str]:
    """The kinds of code a HAIR Remote's triggers hold; empty if it is gone."""
    if hair_store.get_trigger_remote(remote_id) is None:
        return set()
    return _kinds(hair_store.get_triggers_for_remote(remote_id))

# Only sniffed signals are eviction-eligible. Manual (clipped) and plucked
# remotes are user creations, never captured noise, so they are never
# evicted. Keying eviction on a single "evictable" source future-proofs the
# guards against any new user-created source value.
_EVICTABLE = "sniffed"


class _SignalCatalogStore(Store):
    """``Store`` subclass so the migration hook actually runs (H3).

    Mirrors ``storage._HAIRDeviceStore``. The unknown-signal catalog does
    its schema evolution with an in-application backfill on load (stable
    ids, byte_hash, and the v0.4.0 decoded fields), not a storage-version
    bump, but the migration scaffold must be wired so a future
    ``SIGNAL_STORAGE_VERSION`` bump does not fail every install's load the
    way the composed plain ``Store`` would have.
    """

    #: See ``storage._HAIRDeviceStore.dyson_split_rows``: a migration
    #: that is not written back runs again next boot, and this one is a
    #: bijection that must run exactly once.
    dyson_split_rows: int = 0

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        _LOGGER.info(
            "Migrating HAIR signal store from v%s.%s to v%s.%s",
            old_major_version,
            old_minor_version,
            SIGNAL_STORAGE_VERSION,
            SIGNAL_STORAGE_VERSION_MINOR,
        )
        if old_major_version == 1 and old_minor_version < 2:
            from .dyson_migration import migrate_signal_store

            self.dyson_split_rows = migrate_signal_store(old_data)
        return old_data


class SignalStore:
    """Manage persistent storage of the unknown-signal catalog."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = _SignalCatalogStore(
            hass,
            SIGNAL_STORAGE_VERSION,
            SIGNAL_STORAGE_KEY,
            minor_version=SIGNAL_STORAGE_VERSION_MINOR,
            atomic_writes=True,
        )
        self._devices: dict[str, UnknownDevice] = {}
        self._dismissed: set[str] = set()
        self._loaded = False
        self._dirty = False
        self._debounce_handle: asyncio.TimerHandle | None = None
        self._ceiling_handle: asyncio.TimerHandle | None = None
        self._first_dirty_time: float | None = None
        # Cap-hit warnings fire once per device per HA run (GH #72): a
        # flood trims on every capture, and a per-capture WARNING would
        # itself become the flood.
        self._cap_warned: set[str] = set()
        # A refused write used to be silent (0.10.1 item 1): one bad
        # decoded value stopped every Sniffer save for eighty minutes
        # on the bench and only HA core logged it.
        self._health = StoreHealth(
            hass, "signals", "Sniffer catalog", SIGNAL_STORAGE_KEY
        )
        # Sticky filing index (0.10.2): identity key -> the catalog rows
        # filed under it. Read once per capture, so it is three dict
        # lookups and never a scan of the catalog. See
        # ``find_filed_signal``.
        self._sig_index: dict[
            tuple[int, str], list[tuple[UnknownDevice, UnknownSignal]]
        ] = {}
        # Learned-code stores this install has plucked (0.10.3). Plain
        # records, no transform, no heal: see the section below.
        self._plucked_stores: list[dict[str, Any]] = []

    @property
    def loaded(self) -> bool:
        return self._loaded

    # -----------------------------------------------------------------
    # Load / Save
    # -----------------------------------------------------------------

    async def async_load(self) -> None:
        """Load data from storage. Safe to call multiple times.

        The payload transform (parse, backfills, duplicate heal, caps,
        order seed) runs in ONE executor job. It is pure CPU with no
        awaits, and run on the event loop it starved all of Home
        Assistant -- GH #72: a noise-flooded 104k-signal store froze HA
        for ~15 minutes on every boot, py-spy landing in the heal's
        pairwise scan. Off-loop, a pathological store can at worst delay
        HAIR's own setup while the rest of HA keeps serving.
        """
        raw = await self._store.async_load()
        if raw is None:
            self._devices = {}
            self._dismissed = set()
            self._sig_index = {}
            self._plucked_stores = []
            self._loaded = True
            return

        devices, dismissed, dirty = await self._hass.async_add_executor_job(
            _transform_loaded, raw
        )
        self._devices = devices
        self._dismissed = dismissed
        # Read on the loop rather than in the executor job above: it is
        # a handful of flat records with nothing to parse, heal or
        # index, and threading it through _transform_loaded would buy
        # nothing but a wider signature.
        self._plucked_stores = [
            dict(record)
            for record in (raw.get("plucked_stores") or [])
            if isinstance(record, dict)
        ]
        # The sticky index is in-memory only, so it is built here from
        # what was just loaded. A restart therefore files a re-press onto
        # the same row it landed on before the restart.
        self.rebuild_signal_index()
        self._loaded = True
        # A store migration that ran this load rewrote rows in place and
        # has to reach disk: the version gate that stops it repeating
        # only closes once the new minor version is written.
        # ``isinstance`` because a test may replace the store with a
        # mock, and reading any attribute off one of those returns a
        # truthy object. The flag is an int by contract, so anything
        # else means this is not the real store and nothing migrated.
        migrated = getattr(self._store, "dyson_split_rows", 0)
        dirty = dirty or (isinstance(migrated, int) and migrated > 0)
        if dirty:
            # PERSIST THE MIGRATION (GH #125), the way
            # ``HAIRStore.async_load`` already does for the device side.
            #
            # This used to set the dirty FLAG and stop there, which arms
            # nothing: ``schedule_save`` is what starts the debounce and
            # the ceiling, and nothing called it. So the catalog's
            # load-time migration has never reached disk under its own
            # power. It waited for the next unrelated write -- a
            # capture, an alias, a delete, a reorder -- and until one
            # came, every boot re-ran and re-reported the whole thing.
            #
            # That was invisible while the canonical block had almost
            # nothing to move on a captured-row store. It stops being
            # invisible here: on the bench store this release moves 495
            # of 552 catalog rows.
            #
            # Last, deliberately. ``_serialize`` reads
            # ``_plucked_stores``, which is populated above, so a save
            # from any earlier point would write a half-built payload
            # and drop the Plucker's records. A clean boot leaves
            # ``dirty`` False and writes nothing at all.
            await self.async_save()

    async def async_save(self) -> None:
        """Persist current state to disk immediately.

        A refused write is caught and SURFACED (0.10.1 item 1) rather
        than propagating: this is called from the capture path, often as
        a fire-and-forget task, so raising would either be swallowed by
        the task or take a capture down with it. One WARNING and one
        persistent notification on the first failure, cleared by the
        next good save. See store_health.
        """
        self._cancel_timers()
        self._dirty = False
        self._first_dirty_time = None
        await self._health.guarded_save(
            lambda: self._store.async_save(self._serialize())
        )

    def schedule_save(self) -> None:
        """Schedule a debounced save.

        Resets the debounce timer on each call. A hard ceiling ensures
        that a busy environment cannot defer writes indefinitely.
        """
        self._dirty = True
        now = time.monotonic()

        # Track when the first unsaved change happened.
        if self._first_dirty_time is None:
            self._first_dirty_time = now

        # Cancel existing debounce timer.
        if self._debounce_handle is not None:
            self._debounce_handle.cancel()

        loop = self._hass.loop

        # Hard ceiling: force save if first dirty change was > max_delay ago.
        elapsed = now - self._first_dirty_time
        if elapsed >= SIGNAL_SAVE_MAX_DELAY_S:
            self._hass.async_create_task(self.async_save())
            return

        # Set debounce timer.
        self._debounce_handle = loop.call_later(
            SIGNAL_SAVE_DEBOUNCE_S,
            lambda: self._hass.async_create_task(self.async_save()),
        )

        # Set ceiling timer if not already set.
        if self._ceiling_handle is None:
            remaining = SIGNAL_SAVE_MAX_DELAY_S - elapsed
            self._ceiling_handle = loop.call_later(
                remaining,
                lambda: self._hass.async_create_task(self.async_save()),
            )

    def _cancel_timers(self) -> None:
        if self._debounce_handle is not None:
            self._debounce_handle.cancel()
            self._debounce_handle = None
        if self._ceiling_handle is not None:
            self._ceiling_handle.cancel()
            self._ceiling_handle = None

    def _serialize(self) -> dict[str, Any]:
        return {
            "devices": [d.to_dict() for d in self._devices.values()],
            "dismissed": list(self._dismissed),
            "plucked_stores": [dict(r) for r in self._plucked_stores],
        }

    # -----------------------------------------------------------------
    # Device access
    # -----------------------------------------------------------------

    def get_device(self, device_id: str) -> UnknownDevice | None:
        return self._devices.get(device_id)

    def get_device_by_fingerprint(
        self, fingerprint: str
    ) -> UnknownDevice | None:
        for device in self._devices.values():
            if device.fingerprint == fingerprint:
                return device
        return None

    def card_keys(self) -> list[str]:
        """The key of every card, and of every dismissed one."""
        return [
            *(device.fingerprint for device in self._devices.values()),
            *sorted(self._dismissed),
        ]

    def card_of_kind(
        self, key: str, kind_of: Callable[[list[int], int | None], str | None]
    ) -> str | None:
        """The one sniffed radio card whose codes are of this kind, for a
        new unread code that has no card of its kind (``rf_format``).

        A remote filed before cards were keyed by kind sits on a card
        keyed by its pulse count; a button of it first heard now joins
        that card instead of starting a second one. ``kind_of`` gives the
        card key a stored frame would get now, given the frame and the
        frequency it was heard on. A card matches when every
        one of its first ``CARD_OF_KIND_ROWS`` rows that is of any kind
        is of this one, and at least one is. A row a reader reads, or of
        another kind, rules the card out. Cards keyed by kind, hidden
        cards included, are ``nearest_card``'s, not this one's. Two or
        more matches, or none: None.
        """
        from .models import is_rf
        from .rf_format import is_recognized_key, parse_key, read_format, same_kind

        kind = parse_key(key)
        if kind is None:
            return None
        found: str | None = None
        for device in self._devices.values():
            if (
                device.source != "sniffed"
                or device.fingerprint == MIRROR_DEVICE_FP
                or getattr(device, "medium", MEDIUM_IR) != MEDIUM_RF
                or parse_key(device.fingerprint) is not None
                or is_recognized_key(device.fingerprint)
            ):
                continue
            matched = False
            for signal in [s for s in device.signals if is_rf(s)][:CARD_OF_KIND_ROWS]:
                frame = list(signal.raw_timings or [])
                row = parse_key(kind_of(frame, getattr(signal, "rf_frequency_hz", None)))
                if row is None:
                    if read_format(frame) is None:
                        continue  # no kind at all: says nothing
                    matched = False  # a reader reads it: a read remote's card
                    break
                if not same_kind(kind, row):
                    matched = False
                    break
                matched = True
            if matched:
                if found is not None:
                    return None
                found = device.fingerprint
        return found

    def get_all_devices(self) -> list[UnknownDevice]:
        return list(self._devices.values())

    def split_plucked_card(
        self, card: UnknownDevice, hair_store: Any | None = None
    ) -> UnknownDevice | None:
        """Split a plucked card that holds both kinds into two (GH #339).

        The infrared rows stay on the card, under its id, so everything
        that names it keeps working. The radio rows move, ids and all, to
        a new radio card with the same name and the same store keys; the
        two cards' kinds tell them apart, and a re-pluck finds each by
        sub-device and kind. A link to a Device or a Remote made from the
        card follows the half that holds that Device's or Remote's codes:
        radio only moves it, both kinds puts it on both halves, anything
        else leaves it where it is. Returns the new radio card, or None
        when there was nothing to split.
        """
        if card.source != "plucked" or card.media() != [MEDIUM_IR, MEDIUM_RF]:
            return None
        radio = [s for s in card.signals if (s.medium or MEDIUM_IR) == MEDIUM_RF]
        half = UnknownDevice(
            label=card.label,
            source="plucked",
            store_integration=card.store_integration,
            store_id=card.store_id,
            store_subdevice=card.store_subdevice,
            vendor_entity_id=card.vendor_entity_id,
            appliance=card.appliance,
            first_seen=card.first_seen,
            last_seen=card.last_seen,
            hit_count=0,
            medium=MEDIUM_RF,
        )
        half.fingerprint = f"plucked:{half.id}"
        for row in radio:
            self.forget_signal(row)
        card.signals = [s for s in card.signals if s not in radio]
        half.signals = radio
        card.medium = MEDIUM_IR
        self.add_device(half)
        for row in radio:
            self.index_signal(half, row)
        for attr, lookup in (
            ("promoted_to", _device_media),
            ("promoted_to_remote", _remote_media),
        ):
            target = getattr(card, attr)
            if not target or hair_store is None:
                continue
            media = lookup(hair_store, target)
            if MEDIUM_RF in media:
                setattr(half, attr, target)
                if MEDIUM_IR not in media:
                    setattr(card, attr, None)
        return half

    def settle_card_media(self, hair_store: Any | None = None) -> int:
        """Bring plucked and clipped cards to one kind each (GH #339).

        Before the fix a store's infrared and radio codes landed on one
        plucked card that said nothing, so Make a Device offered infrared
        emitters for radio codes. On load, a plucked card holding both
        kinds is split into an infrared and a radio card, and a plucked or
        clipped card of radio codes alone is marked radio. Running it
        again changes nothing. Returns how many cards changed; the caller
        saves when it is more than none.
        """
        split = 0
        for card in list(self._devices.values()):
            if self.split_plucked_card(card, hair_store) is not None:
                split += 1
        settled = sum(1 for d in self._devices.values() if d.settle_medium())
        labelled = self.label_plucked_pairs()
        if split or settled or labelled:
            _LOGGER.info(
                "Sniffer: %d plucked card(s) holding infrared and radio codes "
                "split in two; %d card(s) of radio codes now say radio; "
                "%d split pair(s) named by kind",
                split,
                settled,
                labelled,
            )
        return split + settled + labelled

    def label_plucked_pairs(
        self, store_integration: str | None = None, store_id: str | None = None
    ) -> int:
        """Name each pair of plucked cards that one store name split into,
        "(IR)" and "(RF)", while both still carry that name (see
        ``label_kind_pair``). Limited to one store when given. Returns how
        many pairs it named.
        """
        groups: dict[tuple, dict[str, list[UnknownDevice]]] = {}
        for d in self._devices.values():
            if d.source != "plucked" or not d.store_id:
                continue
            if store_id is not None and (
                d.store_integration != store_integration or d.store_id != store_id
            ):
                continue
            key = (d.store_integration, d.store_id, d.store_subdevice or "")
            kind = MEDIUM_RF if d.medium == MEDIUM_RF else MEDIUM_IR
            groups.setdefault(key, {}).setdefault(kind, []).append(d)
        named = 0
        for kinds in groups.values():
            ir, rf = kinds.get(MEDIUM_IR, []), kinds.get(MEDIUM_RF, [])
            if len(ir) == 1 and len(rf) == 1 and label_kind_pair(ir[0], rf[0]):
                named += 1
        return named

    # -----------------------------------------------------------------
    # Sticky filing index (0.10.2)
    # -----------------------------------------------------------------
    #
    # A capture is filed under the group of the row it already has, not
    # under the key today's rules compute for it. The index answers
    # "where does this signal already live?" in constant time, because
    # it is consulted on the capture path, which runs on every press.
    #
    # A row is indexed under every identity layer it carries, so a
    # capture can find it at whichever layer the two of them share. The
    # Mirror is deliberately NOT indexed: it is HAIR's log of its own
    # transmissions, and a human press must never be filed there.

    def index_signal(
        self, device: UnknownDevice, signal: UnknownSignal
    ) -> None:
        """File a row in the index. Safe to call twice for one row."""
        if device.fingerprint == MIRROR_DEVICE_FP:
            return
        for key in _identity_keys(
            signal.decoded_fingerprint, signal.byte_hash, signal.fingerprint
        ):
            bucket = self._sig_index.setdefault(key, [])
            if not any(held is signal for _dev, held in bucket):
                bucket.append((device, signal))

    def forget_signal(self, signal: UnknownSignal) -> None:
        """Drop a row from the index, for a row leaving the catalog."""
        for key in _identity_keys(
            signal.decoded_fingerprint, signal.byte_hash, signal.fingerprint
        ):
            bucket = self._sig_index.get(key)
            if not bucket:
                continue
            kept = [e for e in bucket if e[1] is not signal]
            if kept:
                self._sig_index[key] = kept
            else:
                del self._sig_index[key]

    def rebuild_signal_index(self) -> None:
        """Rebuild the whole index. Load and Clear All only."""
        self._sig_index = {}
        for device in self._devices.values():
            for signal in device.signals or []:
                self.index_signal(device, signal)

    def find_filed_signal(
        self, identity: SignalIdentity, *, prune: bool = True
    ) -> tuple[UnknownDevice, UnknownSignal] | None:
        """Where this signal already lives, or None if nowhere.

        At most three dict lookups, each landing on a bucket that holds
        one row in the ordinary case, so the cost does not grow with the
        catalog. Candidates are confirmed with the shared
        ``match_tier`` rule rather than trusted on the key alone, so a
        byte-hash bucket cannot hand back a row whose decoded identity
        contradicts the capture.

        Entries whose device has left the catalog are pruned on the way
        past, which is why device removal needs no index bookkeeping.

        A hit is confirmed against the owning device's row list before
        it is handed back. Without that, a row removed by some path that
        forgot to tell the index would go on swallowing presses of its
        button, and "heard means shown" would quietly stop being true.
        That confirmation is bounded by the per-device signal cap, not
        by the size of the catalog.

        ``prune=False`` leaves the index exactly as it is (the Candy
        Drawer's lookup, which must write nothing).
        """
        best: tuple[UnknownDevice, UnknownSignal] | None = None
        best_tier = 99
        for key in _identity_keys(
            identity.decoded_fingerprint,
            identity.byte_hash,
            identity.fingerprint,
        ):
            bucket = self._sig_index.get(key)
            if not bucket:
                continue
            live = [
                e for e in bucket
                if e[0].id in self._devices
                and any(row is e[1] for row in e[0].signals)
            ]
            if prune and len(live) != len(bucket):
                if live:
                    self._sig_index[key] = live
                else:
                    del self._sig_index[key]
            for device, signal in live:
                tier = SignalIdentity(
                    signal.decoded_fingerprint,
                    signal.byte_hash,
                    signal.fingerprint,
                ).match_tier(identity)
                if tier is not None and tier < best_tier:
                    best = (device, signal)
                    best_tier = tier
            if best_tier == TIER_DECODED:
                break
        return best

    # -----------------------------------------------------------------
    # Device access
    # -----------------------------------------------------------------

    def add_device(self, device: UnknownDevice) -> None:
        """Register a newly-discovered unknown device.

        The device is placed at the top of its tab's list by giving it an
        ``order`` strictly below every existing device (min - 1), so a
        brand-new remote always surfaces on top until the user drags it
        into place. ``order`` is computed across all devices; because the
        Sniffer and Clipper each sort their own source-filtered slice, a
        single global minimum is enough to float a new remote to the top
        of whichever tab it belongs to. Reload reconstructs devices
        directly (not through this method), so stored order is preserved.
        """
        if self._devices:
            device.order = min(d.order for d in self._devices.values()) - 1
        else:
            device.order = 0
        self._devices[device.id] = device

    def reorder_devices(self, source: str, ordered_ids: list[str]) -> None:
        """Reorder the *visible* devices of one source to ``ordered_ids``.

        The drag UI shows a filtered slice of a source: the ``min_hits``
        noise filter hides low-hit remotes and dismissed remotes are hidden
        too, so ``ordered_ids`` legitimately omits same-source devices. Those
        hidden devices are left exactly where they sit in the overall order;
        only the submitted (visible) devices are rearranged, within the slots
        they already occupy. Devices of the other source are untouched.

        Rejects duplicates or an id that is not a current device of this
        source (a stale client). Renumbers the source 0..n.

        Raises :class:`ValueError` on a bad list and changes nothing.
        """
        if len(ordered_ids) != len(set(ordered_ids)):
            raise ValueError("Duplicate device ids in reorder list")
        same_source = sorted(
            (d for d in self._devices.values() if d.source == source),
            key=lambda d: d.order,
        )
        current = {d.id for d in same_source}
        unknown = set(ordered_ids) - current
        if unknown:
            raise ValueError(
                f"Reorder list has unknown devices: {sorted(unknown)}"
            )
        # Fill each visible slot (a device the drag UI showed) with the next
        # id from the requested order; leave hidden devices in their slots.
        requested = set(ordered_ids)
        req_iter = iter(ordered_ids)
        final_ids = [
            next(req_iter) if d.id in requested else d.id for d in same_source
        ]
        for index, device_id in enumerate(final_ids):
            self._devices[device_id].order = index

    def remove_device(self, device_id: str) -> bool:
        """Remove an unknown device from the catalog.

        Also discards the device's fingerprint from the persistent
        dismiss set so that ``_dismissed`` can never hold a fingerprint
        whose corresponding ``_devices`` entry has been removed. Without
        this guarantee, a sequence like dismiss -> assign-last-signal or
        dismiss -> delete-last-signal could leave an orphan fingerprint
        in ``_dismissed`` that silently drops every future signal from
        that physical remote at step 4 of the signal pipeline, with no
        UI affordance to recover. Fixed in v0.2.1 (GitHub issue #9).
        """
        device = self._devices.get(device_id)
        if device is None:
            return False
        self._dismissed.discard(device.fingerprint)
        del self._devices[device_id]
        return True

    @property
    def device_count(self) -> int:
        return len(self._devices)

    # -----------------------------------------------------------------
    # Dismiss list
    # -----------------------------------------------------------------

    def add_dismissed(self, fingerprint: str) -> None:
        """Add a fingerprint to the dismiss list (persisted, no cap)."""
        self._dismissed.add(fingerprint)

    def is_dismissed(self, fingerprint: str) -> bool:
        return fingerprint in self._dismissed

    def remove_dismissed(self, fingerprint: str) -> None:
        self._dismissed.discard(fingerprint)

    @property
    def dismissed_count(self) -> int:
        return len(self._dismissed)

    # -----------------------------------------------------------------
    # Eviction
    # -----------------------------------------------------------------

    # -----------------------------------------------------------------
    # Plucked learned-code stores (0.10.3)
    #
    # The record of WHERE a set of plucked remotes came from. It is not
    # the remotes and it is not hardware: a Broadlink store is a file,
    # and the row it earns on the Devices tab is informational plus a
    # delete. Deleting the record forgets the provenance and leaves
    # every plucked remote exactly where it is, which is the existing
    # blaster-delete semantics applied to a source that has no entity
    # behind it.
    #
    # Persisted as its own top-level key rather than folded into the
    # devices list, because it outlives any individual remote: delete
    # every remote from a store and HAIR should still be able to say the
    # store was plucked.
    # -----------------------------------------------------------------

    def get_plucked_stores(self) -> list[dict[str, Any]]:
        """Every recorded plucked store, newest record last."""
        return [dict(record) for record in self._plucked_stores]

    def record_plucked_store(self, record: dict[str, Any]) -> dict[str, Any]:
        """Record a store as plucked, or refresh the one already there.

        Keyed on (integration, store id), so re-plucking updates the
        record's timestamp instead of minting a second row. The first
        pluck's date is kept: it is the only thing here that cannot be
        recovered by plucking again.
        """
        integration = str(record.get("integration") or "")
        store_id = str(record.get("store_id") or "")
        for existing in self._plucked_stores:
            if (
                existing.get("integration") == integration
                and existing.get("store_id") == store_id
            ):
                existing.update(record)
                existing.setdefault("first_plucked", record.get("last_plucked"))
                self._dirty = True
                return dict(existing)
        new_record = dict(record)
        new_record.setdefault("id", uuid4().hex)
        new_record.setdefault("first_plucked", record.get("last_plucked"))
        self._plucked_stores.append(new_record)
        self._dirty = True
        return dict(new_record)

    def remove_plucked_store(self, record_id: str) -> bool:
        """Forget one plucked-store record. Remotes are untouched."""
        for index, record in enumerate(self._plucked_stores):
            if record.get("id") == record_id:
                del self._plucked_stores[index]
                self._dirty = True
                return True
        return False

    def evict(self) -> int:
        """Apply eviction rules. Returns count of devices removed.

        Rules (applied in order):
        1. Age + low activity: >30 days old AND <5 hits -> remove.
        2. If still over buffer max: evict lowest hit_count, oldest
           last_seen first until under the limit.
        """
        removed = 0
        now = datetime.now(UTC)
        cutoff = now - timedelta(days=SIGNAL_EVICT_AGE_DAYS)

        # Pass 1: age + low activity. Manual (clipped) and plucked remotes
        # are user creations, not captured noise -- never evict them.
        to_remove = []
        for device in self._devices.values():
            if device.dismissed or device.source != _EVICTABLE:
                continue
            try:
                last = datetime.fromisoformat(device.last_seen)
            except (ValueError, TypeError):
                continue
            if last < cutoff and device.hit_count < SIGNAL_EVICT_MIN_HITS:
                to_remove.append(device.id)

        for device_id in to_remove:
            del self._devices[device_id]
            removed += 1

        # Pass 2: if still over limit, evict lowest activity.
        # Also skip dismissed devices here so an orphan fingerprint can
        # never form via eviction. Without this guard, a dismissed
        # device with a low ``hit_count`` could be evicted while its
        # fingerprint remains in ``_dismissed``, silently dropping every
        # future signal from that physical remote (GitHub issue #9).
        # Matches the Pass 1 skip behavior.
        if len(self._devices) > SIGNAL_BUFFER_MAX_DEVICES:
            sorted_devices = sorted(
                (
                    d
                    for d in self._devices.values()
                    if not d.dismissed and d.source == _EVICTABLE
                ),
                key=lambda d: (d.hit_count, d.last_seen),
            )
            while (
                len(self._devices) > SIGNAL_BUFFER_MAX_DEVICES
                and sorted_devices
            ):
                victim = sorted_devices.pop(0)
                del self._devices[victim.id]
                removed += 1

        return removed

    def enforce_signal_caps(
        self,
        device: UnknownDevice | None = None,
        receiver_entity_id: str | None = None,
        spare: UnknownSignal | None = None,
    ) -> int:
        """Apply the GH #72 signal caps; return the eviction count.

        Two caps on sniffed signals, both capacity protection in the
        heard-means-shown sense (an evicted row resurrects the moment
        its button is genuinely pressed again): a per-device cap so one
        noisy source cannot dominate the store, and a global cap so the
        store stays bounded no matter how many sources misbehave.
        Clipped/plucked remotes are user creations and are never
        touched, same as ``evict()``.

        ``device`` is the remote that just captured (trimmed first,
        cheaply); ``spare`` protects the signal just inserted from
        being evicted out from under its caller (only reachable when
        every other row on the device is aliased); the receiver id
        makes the warning actionable. Warnings fire once per device
        per run via ``_cap_warned``.
        """
        removed = 0
        if device is not None and device.source == _EVICTABLE:
            removed = _trim_device_signals(
                device, SIGNAL_MAX_SIGNALS_PER_DEVICE, spare=spare,
                forget=self.forget_signal,
            )
            if removed and device.id not in self._cap_warned:
                self._cap_warned.add(device.id)
                _LOGGER.warning(
                    "Remote '%s' hit the %d-signal store cap%s; evicting "
                    "oldest signals as new ones arrive. This many distinct "
                    "signals from one source usually means a receiver is "
                    "capturing noise; consider dismissing the remote in "
                    "the Sniffer",
                    device.label or device.id,
                    SIGNAL_MAX_SIGNALS_PER_DEVICE,
                    (
                        f" (heard by {receiver_entity_id})"
                        if receiver_entity_id
                        else ""
                    ),
                )
        global_removed, noisiest = _enforce_global_cap(
            self._devices, spare=spare, forget=self.forget_signal
        )
        if global_removed and "__global__" not in self._cap_warned:
            self._cap_warned.add("__global__")
            _LOGGER.warning(
                "Unknown-signal store hit the global %d-signal cap; "
                "evicted %d oldest signal(s), most from '%s'%s. A noisy "
                "receiver may be flooding the Sniffer",
                SIGNAL_MAX_TOTAL_SIGNALS,
                global_removed,
                noisiest or "?",
                (
                    f" (last heard by {receiver_entity_id})"
                    if receiver_entity_id
                    else ""
                ),
            )
        return removed + global_removed

    def trim_suspected(
        self, device: UnknownDevice, spare: UnknownSignal | None = None
    ) -> int:
        """Keep the newest ``SUSPECTED_MAX_ROWS`` of a "suspected" card's
        rows heard as one press.

        A row heard as two presses is a code its remote repeats, and a row
        a recognized button named is one button however often it is
        pressed: neither is one of the codes the card is marked for, so
        neither is ever taken nor counts toward the cap. Nor is a row of
        a pulse-count card that a reader reads (``changing_row``). Of the rest the
        oldest go first, named rows last, and ``spare`` (the row just
        captured) is never taken. Evicted rows leave the index. The card's
        hit count is left as it is.
        """
        if device.rolling_state != ROLLING_SUSPECTED:
            return 0
        once = [
            s for s in device.signals
            if changing_row(device, s) and not _learned_row(s)
        ]
        excess = len(once) - SUSPECTED_MAX_ROWS
        if excess <= 0:
            return 0
        victims = sorted(
            (s for s in once if s is not spare), key=_signal_evict_order
        )[:excess]
        taken = {s.id for s in victims}
        if not taken:
            return 0
        device.signals = [s for s in device.signals if s.id not in taken]
        for sig in victims:
            self.forget_signal(sig)
        return len(taken)

    # -----------------------------------------------------------------
    # Learned buttons (rf_learn)
    # -----------------------------------------------------------------

    def learned_rules(self) -> list[dict[str, Any]]:
        """Every learned rule on a card that can hold one, for the
        monitor to match a new radio frame against."""
        return [
            rule
            for card in self._devices.values()
            if _learn_card(card)
            for rule in card.rf_learned
        ]

    def add_learned(self, card_id: str, rule: dict[str, Any]) -> str | None:
        """Put a learned rule on a card. None when it is added, else why
        not: ``not_found``, ``not_a_format_card``, ``already_learned``."""
        from .rf_learn import record_fingerprint

        card = self._devices.get(card_id)
        if card is None:
            return "not_found"
        if not _learn_card(card):
            return "not_a_format_card"
        fingerprint = record_fingerprint(rule)
        if fingerprint is None:
            return "not_a_format_card"
        if any(record_fingerprint(held) == fingerprint for held in card.rf_learned):
            return "already_learned"
        card.rf_learned.append(dict(rule))
        self.schedule_save()
        return None

    def remove_learned(self, card_id: str, fingerprint: str) -> bool:
        """Take a learned rule off a card, by the identity it gives."""
        from .rf_learn import record_fingerprint

        card = self._devices.get(card_id)
        if card is None:
            return False
        kept = [r for r in card.rf_learned if record_fingerprint(r) != fingerprint]
        if len(kept) == len(card.rf_learned):
            return False
        card.rf_learned = kept
        card.rf_took = [f for f in card.rf_took if f != fingerprint]
        self.schedule_save()
        return True

    def learn_button(
        self,
        card_id: str,
        first: list[Any],
        others: list[Any],
        second: list[Any],
        name: str = "",
        *,
        keep: bool = True,
        other_buttons: list[list[Any]] | None = None,
    ) -> dict[str, Any]:
        """Learn one button of a format card from the user's presses and
        keep the rule on the card (with ``keep`` False, make the rule and
        keep nothing: ``add_learned`` stores it later).

        ``first`` and ``second`` are the button's presses from two
        sittings, ``others`` presses of other buttons between them. Each
        press is a row id of the card, or a frame as a row stores it (a
        card whose every press is different keeps only its newest rows,
        so a session holds the frames it was given). Each is read with
        ``rf_format.read_bits`` and handed to ``rf_learn.learn``. With no
        ``others`` (a remote of one button) it goes to
        ``rf_learn.learn_alone``, whose rule names the remote.
        ``other_buttons``, where known, are the same presses as ``others``
        as one list per button (``rf_learn.learn``'s ``groups``).

        Returns ``{"success": True, "fingerprint": ..., "rule": ...}``, or
        ``{"success": False, "reason": ...}`` with one of rf_learn's
        reasons, ``not_found``, ``unknown_row``, ``not_a_format_card`` or
        ``already_learned``. Nothing is stored on a refusal.
        """
        from statistics import median

        from .rf_format import UNIT_TOLERANCE, parse_key, read_bits
        from .rf_learn import Refused, learn, learn_alone, record, record_fingerprint

        card = self._devices.get(card_id)
        if card is None:
            return {"success": False, "reason": "not_found"}
        kind = parse_key(card.fingerprint)
        if not _learn_card(card) or kind is None:
            return {"success": False, "reason": "not_a_format_card"}
        groups: list[list[tuple[tuple[str, int], str]]] = []
        units: list[int] = []
        for group in (first, others, second, *(other_buttons or ())):
            presses = []
            for item in group or []:
                if isinstance(item, str):
                    row = card.get_signal_by_id(item)
                    if row is None:
                        return {"success": False, "reason": "unknown_row"}
                    frame = row.raw_timings
                else:
                    frame = item
                read = read_bits(frame)
                if read is None:
                    return {"success": False, "reason": "mixed_formats"}
                fmt, bits = read
                presses.append(((fmt.coding, fmt.bits), bits))
                units.append(fmt.unit_us)
            groups.append(presses)
        if units:
            unit = median(units)
            if any(abs(u - unit) > UNIT_TOLERANCE * unit for u in units) or abs(
                unit - kind.unit_us
            ) > UNIT_TOLERANCE * max(unit, kind.unit_us):
                return {"success": False, "reason": "mixed_formats"}
        if any(p[0] != (kind.coding, kind.bits) for group in groups for p in group):
            return {"success": False, "reason": "mixed_formats"}
        result = (
            learn(*groups[:3], groups=groups[3:] or None)
            if groups[1] else learn_alone(groups[0], groups[2])
        )
        if isinstance(result, Refused):
            return {"success": False, "reason": result.reason}
        rule = record(
            kind.coding, round(median(units)), result, name=name,
            learned_at=datetime.now(UTC).isoformat(),
        )
        if not keep:
            if any(
                record_fingerprint(held) == record_fingerprint(rule)
                for held in card.rf_learned
            ):
                return {"success": False, "reason": "already_learned"}
            return {"success": True, "fingerprint": record_fingerprint(rule), "rule": rule}
        refused = self.add_learned(card.id, rule)
        if refused is not None:
            return {"success": False, "reason": refused}
        return {"success": True, "fingerprint": record_fingerprint(rule), "rule": rule}

    def recognize_card(
        self, card: UnknownDevice, rows: list[UnknownSignal]
    ) -> None:
        """Finish Recognize Remote on a remote's card: the recognized
        buttons' ``rows`` go on top, and the card is ``rf_recognized``."""
        for row in reversed(rows):
            card.signals.insert(0, row)
            self.index_signal(card, row)
            card.hit_count += row.hit_count
        card.rf_recognized = True
        self.schedule_save()

    def recognized_cards(self, kind_key: str | None) -> list[UnknownDevice]:
        """The cards of recognized remotes of this kind (``rf_kind``),
        hidden ones included."""
        from .rf_format import parse_key, same_kind

        kind = parse_key(kind_key)
        if kind is None:
            return []
        found = []
        for device in self._devices.values():
            other = parse_key(getattr(device, "rf_kind", None))
            if other is not None and same_kind(kind, other):
                found.append(device)
        return found

    def recognized_remote_cards(self) -> list[UnknownDevice]:
        """Every recognized remote's card, whatever its ``rf_kind`` says."""
        from .rf_format import is_recognized_key

        return [d for d in self._devices.values() if is_recognized_key(d.fingerprint)]

    def known_to_change(self, kind_key: str | None) -> bool:
        """Is a remote of this kind known to send a new code on every
        press? Yes while a recognized remote of the kind has a card."""
        return bool(self.recognized_cards(kind_key))

    def card_of_rule(self, decoded_fingerprint: str | None) -> UnknownDevice | None:
        """The card whose learned rule gives this identity, or None."""
        from .rf_learn import is_learned, record_fingerprint

        if not is_learned(decoded_fingerprint):
            return None
        for device in self._devices.values():
            if any(
                record_fingerprint(rule) == decoded_fingerprint
                for rule in device.rf_learned
            ):
                return device
        return None

    def new_recognized_card(self, kind_card: UnknownDevice) -> UnknownDevice:
        """A card for one remote recognized on a kind's card: a key of its
        own, the next "Remote N" name, and the kind it came from."""
        from .rf_format import recognized_key
        from .signal_monitor import next_remote_label

        now = datetime.now(UTC).isoformat()
        card = UnknownDevice(
            fingerprint=recognized_key(),
            protocol=kind_card.protocol,
            label=next_remote_label(self.get_all_devices()),
            first_seen=now,
            last_seen=now,
            hit_count=0,
            source="sniffed",
            medium=MEDIUM_RF,
            rf_header_shape=kind_card.rf_header_shape,
            rolling_state="none",
            rf_kind=kind_card.fingerprint,
        )
        self.add_device(card)
        self.schedule_save()
        return card

    def take_named_rows(
        self, card: UnknownDevice, rules: list[dict[str, Any]]
    ) -> int:
        """Take off a kind's card every row one of ``rules`` names: those
        are the recognized remote's earlier presses. Returns how many."""
        from .rf_format import UNIT_TOLERANCE, read_bits
        from .rf_learn import find

        taken = []
        for row in card.signals:
            read = read_bits(row.raw_timings or [])
            if read is None:
                continue
            fmt, bits = read
            if any(
                find(fmt.coding, fmt.unit_us, bits, [rule], UNIT_TOLERANCE)
                for rule in rules
            ):
                taken.append(row)
        for row in taken:
            card.remove_signal_by_id(row.id)
            self.forget_signal(row)
            card.hit_count = max(0, card.hit_count - row.hit_count)
        if taken:
            self.schedule_save()
        return len(taken)

    def retire_buttons(
        self, card: UnknownDevice, fingerprints: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Retire a card's recognized buttons before a later Recognize
        Remote's are kept: those whose identity is in ``fingerprints``
        (every one when None). Their rules leave matching, their rows
        leave the card, each row leaves a record (its name, its identity
        and its place) in ``rf_retired``, and their marks leave
        ``rf_took``. The others stay as they are. Returns the new
        records."""
        from .rf_learn import is_learned, record_fingerprint

        def going(fingerprint: Any) -> bool:
            return is_learned(fingerprint) and (
                fingerprints is None or fingerprint in fingerprints
            )

        records = [
            {"name": row.alias or "", "decoded_fingerprint": row.decoded_fingerprint,
             "order": index}
            for index, row in enumerate(card.signals)
            if going(row.decoded_fingerprint)
        ]
        for row in [s for s in card.signals if going(s.decoded_fingerprint)]:
            card.remove_signal_by_id(row.id)
            self.forget_signal(row)
        card.rf_learned = [
            rule for rule in card.rf_learned if not going(record_fingerprint(rule))
        ]
        card.rf_retired.extend(records)
        # A retired button's mark goes with its rule.
        card.rf_took = [f for f in card.rf_took if not going(f)]
        self.schedule_save()
        return records

    def move_retired(
        self, source: UnknownDevice, target: UnknownDevice,
        records: list[dict[str, Any]],
    ) -> None:
        """Move retired buttons' records from one card to another."""
        moving = [r for r in source.rf_retired if any(r is m for m in records)]
        source.rf_retired = [r for r in source.rf_retired if not any(r is m for m in moving)]
        target.rf_retired.extend(moving)
        self.schedule_save()

    def set_notice_dismissed(self, card_id: str) -> bool:
        """Close a card's "every press is different" line. False when
        there is no such card."""
        card = self._devices.get(card_id)
        if card is None:
            return False
        if not card.rolling_notice_dismissed:
            card.rolling_notice_dismissed = True
            self.schedule_save()
        return True

    def suspected_row(self, row: Any) -> bool:
        """Is this row (a catalog row, or a command or trigger made from
        one) on a radio card whose every press is different?

        The row's card is found by the identity lookup, so a command
        copied from such a row before the card was marked is caught too.
        A row of that card heard as two presses is a code its remote
        repeats: it, and a command made from it, is not held back. Nor is
        a row of a pulse-count card that a reader reads (``changing_row``).

        Reads only: the index is not pruned.
        """
        if getattr(row, "medium", None) != MEDIUM_RF:
            return False
        decoded = getattr(row, "decoded_fingerprint", None)
        byte_hash = getattr(row, "byte_hash", None)
        fingerprint = getattr(row, "fingerprint", None) or getattr(
            row, "signal_fingerprint", None
        )
        if not byte_hash and not fingerprint and not decoded:
            from .rf_frames import identity_of_frame

            found = identity_of_frame(list(getattr(row, "raw_timings", None) or []))
            if found is None:
                return False
            byte_hash, fingerprint = found.frame_hash, found.fingerprint
        filed = self.find_filed_signal(
            SignalIdentity(decoded, byte_hash, fingerprint), prune=False
        )
        if filed is not None:
            card, found = filed
            return _suspected_card(card) and changing_row(card, found)
        if decoded:
            return False
        # The row it came from may have been trimmed off the card since:
        # then the card is the one a new capture of this frame would go on.
        card_key = _unread_card_key(
            getattr(row, "raw_timings", None),
            self.card_keys(),
            getattr(row, "rf_frequency_hz", None),
        )
        if card_key is None:
            return False
        card = self.get_device_by_fingerprint(card_key)
        return card is not None and _suspected_card(card)

    # -----------------------------------------------------------------
    # Cleanup
    # -----------------------------------------------------------------

    def clear_all(self, source: str | None = None) -> None:
        """Wipe the unknown catalog AND the dismiss list.

        ``source=None`` clears everything (the historical behavior).
        Passing ``"sniffed"`` or ``"manual"`` clears only devices of that
        source and discards just their fingerprints from the dismiss set,
        leaving the other source untouched. This lets each tab (Sniffer /
        Clips) clear its own world without touching the other's.

        Behavior changed in v0.2.1: prior versions kept the dismiss
        list across Clear All. That design choice contributed to silent
        accumulation of orphan dismissed fingerprints (GitHub issue #9)
        because the dismiss list was reachable only through devices that
        had been Clear All'd away. Clear All now matches the user mental
        model of "clear everything," and serves as a manual recovery
        route for users who hit the orphan bug before upgrading.
        """
        if source is None:
            self._devices.clear()
            self._dismissed.clear()
            self._sig_index = {}
            return

        for device_id in [
            d.id for d in self._devices.values() if d.source == source
        ]:
            device = self._devices.pop(device_id)
            self._dismissed.discard(device.fingerprint)
        self.rebuild_signal_index()

    async def async_flush(self) -> bool:
        """Write a dirty store NOW, and cancel the pending timers.

        THE LAST-CHANCE WRITE (WigFactory bench 2026-09-23). Every
        capture only calls ``schedule_save``, which arms a
        ``SIGNAL_SAVE_DEBOUNCE_S`` debounce under a
        ``SIGNAL_SAVE_MAX_DELAY_S`` ceiling, so at any moment the
        catalog on disk can be up to thirty seconds behind the
        catalog in memory. Something has to close that window when
        the loop is about to go away, and this is that something.

        Returns whether anything was written, so a caller can say so.
        A clean store writes nothing: the debounce may well have
        fired a second ago, and a shutdown is no reason to rewrite a
        file that already matches.

        Both shutdown paths come through here and neither may assume
        it is the only one. It is idempotent by the dirty flag.
        """
        self._cancel_timers()
        if not self._dirty:
            return False
        await self.async_save()
        return True

    async def async_shutdown(self) -> None:
        """Flush pending writes and cancel timers."""
        await self.async_flush()


# ---------------------------------------------------------------------------
# Load-time transform (GH #72: executor-side, pure CPU)
# ---------------------------------------------------------------------------
# Everything below operates on plain Python objects: no hass access, no
# awaits, no I/O. ``async_load`` runs ``_transform_loaded`` in a single
# executor job so a large store can never block the event loop, however
# it got large. Module functions (not methods) keep that contract
# visible at the call site.


def _transform_loaded(
    raw: dict[str, Any],
) -> tuple[dict[str, UnknownDevice], set[str], bool]:
    """Parse the stored payload and run every load-time backfill/heal.

    Returns ``(devices, dismissed, dirty)``; ``dirty`` is True when any
    step changed data that should persist. The steps and their order
    are unchanged from the pre-GH #72 inline body of ``async_load``,
    except the duplicate heal is O(n) (``_heal_device_signals``) and
    the new signal caps run after it.
    """
    dirty = False
    devices: dict[str, UnknownDevice] = {}
    for entry in raw.get("devices") or []:
        try:
            device = UnknownDevice.from_dict(entry)
            devices[device.id] = device
        except Exception as err:
            _LOGGER.warning("Skipping malformed unknown device: %s", err)

    dismissed = set(raw.get("dismissed") or [])

    # Self-heal: prune any fingerprint in ``dismissed`` that has no
    # matching device entry. Users upgrading from v0.2.0 or earlier may
    # have accumulated orphan fingerprints on disk via the GH #9 bug.
    # We clean them up at load time so the user auto-recovers on next
    # HA restart after upgrading to v0.2.1 without any manual
    # intervention.
    live_fingerprints = {d.fingerprint for d in devices.values()}
    orphans = dismissed - live_fingerprints
    if orphans:
        dismissed -= orphans
        dirty = True
        _LOGGER.warning(
            "Pruned %d orphan dismissed fingerprint(s) on load. "
            "This was a v0.2.0 issue (GitHub issue #9) fixed in "
            "v0.2.1; signals from previously-silent remotes should "
            "now appear in the Sniffer normally.",
            len(orphans),
        )

    # v0.3.4 migration: every signal needs a stable id and a byte_hash.
    # ``UnknownSignal.from_dict`` already assigns a fresh id when the
    # stored record has none; compute the byte_hash from the Pronto
    # code where it is missing. Mark the store dirty so the generated
    # ids and computed hashes persist (otherwise ids would regenerate
    # on every load). Runs BEFORE the duplicate cleanup below, which as
    # of v0.3.4 keys on the composite (fingerprint, byte_hash).
    from .event_parser import EventParser

    # DIRTY MEANS "MEMORY DIFFERS FROM DISK", NEVER "WORK REMAINS"
    # (GH #125). A row whose code cannot be read can never gain a
    # byte_hash. It is FOUND on every load and CHANGED by none, so
    # counting it as pending legacy work kept the store permanently
    # dirty -- harmless while nothing acted on the flag, and a rewrite
    # of the entire catalog on every boot once the load-time save
    # landed. Measured on the bench: ONE Mirror row with a code of None
    # did that to a 1.4 MB store, with byte-identical content each time.
    #
    # Classified here at load and never branded onto the row. A future
    # version that CAN read such a code simply repairs it then, with no
    # stale marker to unlearn first.
    unrepairable: list[str] = []
    legacy_signals = False
    for _d in raw.get("devices") or []:
        for _s in _d.get("signals") or []:
            if not _s.get("id"):
                legacy_signals = True  # an id is always mintable
                continue
            if _s.get("byte_hash") is not None:
                continue
            if EventParser.pronto_byte_hash(_s.get("code")) is not None:
                legacy_signals = True  # a hash this load can fill in
            else:
                unrepairable.append(_s.get("id"))
    if unrepairable:
        _LOGGER.debug(
            "%d catalog row(s) carry a code no hash can be computed "
            "from. They are re-read on every load and changed by none, "
            "so they do not mark the store dirty: %s",
            len(unrepairable),
            ", ".join(unrepairable[:20]),
        )
    for device in devices.values():
        for sig in device.signals:
            if sig.byte_hash is None and sig.code:
                sig.byte_hash = EventParser.pronto_byte_hash(sig.code)
    if legacy_signals:
        dirty = True

    # A stored identity a tightened decoder no longer gives is cleared
    # first, so the backfill below refills it (``REJUDGED_LABELS`` in
    # protocol_decode). A signal that still decodes the same is untouched.
    from .ir_command import ProntoCommand
    from .protocol_decode import stored_identity_is_stale

    stale_cleared = 0
    for device in devices.values():
        for sig in device.signals:
            if not sig.decoded_fingerprint:
                continue
            timings = sig.raw_timings
            if not timings and sig.code:
                try:
                    timings = ProntoCommand(sig.code).get_raw_timings()
                except (ValueError, IndexError):
                    timings = None
            if not stored_identity_is_stale(sig.decoded_fingerprint, timings):
                continue
            sig.decoded_protocol = None
            sig.decoded_address = None
            sig.decoded_command = None
            sig.decoded_fingerprint = None
            sig.decoded_extras = None
            sig.decode_covers = None
            stale_cleared += 1
    if stale_cleared:
        dirty = True
        _LOGGER.info(
            "Read %d Sniffer signal(s) again after a decoder fix", stale_cleared
        )

    # v0.4.0 backfill: decode stored catalog signals into their
    # decoded_* fields. For each signal with no decoded_fingerprint,
    # decode the stored raw timings (or timings derived from the
    # Pronto code) and populate the identity. Non-decodable signals are
    # left untouched. Idempotent across restarts.
    from .ir_command import ProntoCommand
    from .models import is_rf
    from .protocol_decode import decode_coverage, try_decode_identity

    decoded_backfilled = 0
    for device in devices.values():
        for sig in device.signals:
            # A radio row never meets an infrared decoder (RF hear,
            # round 1): its frame would only ever false-match.
            if sig.decoded_fingerprint or is_rf(sig):
                continue
            timings = sig.raw_timings
            if not timings and sig.code:
                try:
                    timings = ProntoCommand(sig.code).get_raw_timings()
                except (ValueError, IndexError):
                    timings = None
            identity = try_decode_identity(timings)
            if identity is None:
                continue
            sig.decoded_protocol = identity.protocol
            sig.decoded_address = identity.address
            sig.decoded_command = identity.command
            sig.decoded_fingerprint = identity.fingerprint
            sig.decoded_extras = (
                dict(identity.extras) if identity.extras else None
            )
            decoded_backfilled += 1
    if decoded_backfilled:
        dirty = True
        _LOGGER.info(
            "Backfilled decoded protocol identity on %d catalog signal(s)",
            decoded_backfilled,
        )

    # THE VERDICT BACKFILL (GH #134). Same shape and the same reasoning
    # as the device-command one in storage.py: the loop above skips
    # rows that already decoded, and those are the rows carrying the
    # false decodes this verdict exists to catch. Only a real answer is
    # written, so an unjudgeable row is asked again next load and a
    # judged one is never asked twice.
    judged = 0
    for device in devices.values():
        for sig in device.signals:
            if sig.decode_covers is not None or is_rf(sig):
                continue
            timings = sig.raw_timings
            if not timings and sig.code:
                try:
                    timings = ProntoCommand(sig.code).get_raw_timings()
                except (ValueError, IndexError):
                    timings = None
            verdict = decode_coverage(timings)
            if verdict is None:
                continue
            sig.decode_covers = verdict
            judged += 1
    if judged:
        dirty = True
        _LOGGER.info(
            "Recorded the decode-coverage verdict on %d catalog signal(s)",
            judged,
        )

    # Canonical identity backfill (2026-08-17). Clipper and Plucker rows
    # were hashed from the code AS PASTED. A real press arrives rebuilt
    # from raw timings, which drops the trailing gap word, so a pasted
    # row and its own signal off the air carried different identities
    # and never met -- identity.py's canonical-form block has the
    # mechanism and the bench numbers. Captured rows are already on the
    # wire form, and canonicalization is idempotent, so this only moves
    # the pasted ones. THE STORED CODE TEXT IS NEVER REWRITTEN: only
    # fingerprint and byte_hash move, because the code is what a person
    # reads and copies (and what a wig's claim digest hashes once the
    # row is saved to the closet). Runs BEFORE the duplicate heal below,
    # which keys on exactly these values.
    from .identity import canonical_byte_hash, canonical_fingerprint

    canon_moved = 0
    for device in devices.values():
        for sig in device.signals:
            # HASHABLE IS THE BAR, NOT CANONICALIZABLE (GH #125). Same
            # widening as storage._backfill_canonical_identity: a code
            # can hash without canonicalizing (the over-declared-header
            # class), and those are exactly the rows whose hash the
            # unified strip moves.
            if not sig.code:
                continue
            # A .storage row can lie about its own type. Named here so
            # the one bad row is visible in the log rather than just
            # quietly identity-less, and skipped so the walks below are
            # only ever handed a string.
            if not isinstance(sig.code, str):
                _LOGGER.warning(
                    "Signal %s on remote %s stores a non-string code "
                    "(%s); leaving its identity alone",
                    sig.id,
                    device.label or device.id,
                    type(sig.code).__name__,
                )
                continue
            # ONE BAD ROW COSTS ITSELF, NOT THE CATALOG (GH #108's
            # lesson, applied here). This runs inside the single
            # executor job that loads every remote the user has, and
            # canonical_pronto on a non-string code raises
            # AttributeError out of pronto_hex.split() rather than the
            # ValueError family the helpers catch. Unguarded, one such
            # row in .storage took the whole Sniffer catalog with it.
            try:
                fresh_hash = canonical_byte_hash(sig.code)
                fresh_fp = canonical_fingerprint(sig.protocol, sig.code, None)
            except Exception:
                _LOGGER.warning(
                    "Skipped signal %s on remote %s in the canonical "
                    "identity backfill: its code could not be read",
                    sig.id,
                    device.label or device.id,
                )
                continue
            moved = False
            if fresh_hash is not None and fresh_hash != sig.byte_hash:
                sig.byte_hash = fresh_hash
                moved = True
            if fresh_fp and fresh_fp != sig.fingerprint:
                sig.fingerprint = fresh_fp
                moved = True
            if moved:
                canon_moved += 1
    if canon_moved:
        dirty = True
        _LOGGER.info(
            "Canonical identity backfill: %d catalog signal(s) repointed "
            "onto the wire form (stored codes unchanged)",
            canon_moved,
        )

    # Duplicate-signal cleanup (v0.3.2; composite key as of v0.3.4;
    # tiered identity as of v0.5.8; O(n) as of GH #72). See
    # ``_heal_device_signals`` for the semantics.
    for device in devices.values():
        if _heal_device_signals(device):
            dirty = True

    # The block each spacing was set against (review M1). Filled once,
    # for rows that have a spacing, a count above one and no record;
    # a row whose spacing already leaves only the minimum gap is left
    # unrecorded on purpose (``send_plan.fill_spacing_block``). A
    # second load finds nothing to write.
    from .send_plan import fill_spacing_block

    spacing_filled = 0
    for device in devices.values():
        for sig in device.signals:
            if fill_spacing_block(sig):
                spacing_filled += 1
    if spacing_filled:
        dirty = True
        _LOGGER.info(
            "Recorded the send-spacing block on %d catalog signal(s)",
            spacing_filled,
        )

    # Signal caps (GH #72): trim an already-oversized store back to
    # bounds on the first load after upgrade, so a user sitting on a
    # noise-flooded store recovers without touching .storage by hand.
    if _enforce_caps_on_load(devices):
        dirty = True

    # One-time order backfill (v0.3.2). Pre-0.3.2 records have no
    # ``order`` field, so every device deserializes with order 0. On
    # first load after upgrade, seed the manual order from the old
    # hit_count-descending sort so a user's list does not visibly
    # reshuffle. After this the order is purely manual. Detect the
    # un-migrated state as "more than one device and all order 0".
    if len(devices) > 1 and all(d.order == 0 for d in devices.values()):
        ranked = sorted(
            devices.values(),
            key=lambda d: (-d.hit_count, d.first_seen),
        )
        for index, device in enumerate(ranked):
            device.order = index
        dirty = True

    return devices, dismissed, dirty


def _heal_device_signals(device: UnknownDevice) -> bool:
    """Collapse one remote's duplicate signals in a single O(n) pass.

    The Clipper's manual paste path historically had no guard, so a
    remote could hold two truly identical signals (the same Pronto
    pasted twice); and boundary protocols (Sony) minted
    flip-duplicates -- same byte_hash, DIFFERENT S/L fingerprint --
    under the pre-unified runtime dedup. Signals collapse under the
    tiered identity rule (decoded > byte_hash > S/L fingerprint),
    merging each duplicate's hit count into the first (older)
    occurrence. The kept row keeps its alias, and a duplicate's alias
    is never dropped: every name the kept row lacks is joined onto it
    with " / ", each name once, past a length cap counted rather than
    shown (``_alias_names``, ``_render_alias``), so a name the owner gave
    stays visible and a rename undoes the join. Two signals that share an
    S/L fingerprint but differ at the byte level (Panasonic, TCL, Sony
    siblings) are distinct and are NOT collapsed.

    GH #72 rewrite: the old pass rescanned every kept row per signal
    (quadratic; 1.46e9 pair comparisons on the reporter's store) and
    built a SignalIdentity per pair. This pass keys dicts on the
    identity values instead and reproduces the old scan's outcome
    exactly. Per ``SignalIdentity.match_tier``, the highest tier BOTH
    sides carry decides, a decided-tier mismatch is final (no
    fallthrough), and a tier either side lacks is skipped; the old
    scan then kept the strongest-tier match, first (oldest) kept row
    winning within a tier. Hence:

    - Tier 1: every candidate shares the signal's decoded
      fingerprint, so the first kept row under that key in
      ``dec_first`` IS the old scan's answer.
    - Tier 2 applies only to pairs that do not BOTH carry decoded
      identity. When the incoming signal carries one, a kept row with
      any decoded fingerprint is unreachable at tier 2 (equal decoded
      matched at tier 1; different decoded is a final mismatch), so
      the eligible rows are exactly the byte_hash matches lacking
      decoded identity (``byte_nod``). When the signal lacks decoded
      identity, every byte_hash match is eligible (``byte_all``).
    - Tier 3 mirrors that logic against both stronger layers
      (``fp_all`` / ``fp_nod`` / ``fp_nob`` / ``fp_nodb``).

    Each dict stores only the FIRST kept row per key (setdefault):
    within a tier the first-inserted eligible row is the match, so
    later kept rows with the same key can never be the answer.
    """
    if len(device.signals) < 2:
        return False

    kept: list[UnknownSignal] = []
    dec_first: dict[str, UnknownSignal] = {}
    byte_all: dict[str, UnknownSignal] = {}
    byte_nod: dict[str, UnknownSignal] = {}  # rows lacking decoded
    fp_all: dict[str, UnknownSignal] = {}
    fp_nod: dict[str, UnknownSignal] = {}  # rows lacking decoded
    fp_nob: dict[str, UnknownSignal] = {}  # rows lacking byte_hash
    fp_nodb: dict[str, UnknownSignal] = {}  # rows lacking both
    # Per kept row that absorbed a duplicate: its names in order and the
    # count of names a cap already hid, rendered once at the end so a
    # name the cap hides is counted once however many rows carry it.
    joined: dict[int, tuple[UnknownSignal, list[str], list[int]]] = {}

    for sig in device.signals:
        dec = sig.decoded_fingerprint
        bh = sig.byte_hash
        fp = sig.fingerprint

        best: UnknownSignal | None = None
        best_tier = 0
        if dec and (row := dec_first.get(dec)) is not None:
            best, best_tier = row, 1
        elif bh and (
            row := (byte_nod if dec else byte_all).get(bh)
        ) is not None:
            best, best_tier = row, 2
        elif fp:
            # Eligible rows must lack every stronger layer the signal
            # carries (see docstring); pick the matching dict.
            if dec and bh:
                fp_map = fp_nodb
            elif dec:
                fp_map = fp_nod
            elif bh:
                fp_map = fp_nob
            else:
                fp_map = fp_all
            if (row := fp_map.get(fp)) is not None:
                best, best_tier = row, 3

        if best is not None:
            best.hit_count += sig.hit_count
            if id(best) not in joined:
                names, hidden = _alias_names(best.alias)
                joined[id(best)] = (best, names, [hidden])
            _row, names, hidden_box = joined[id(best)]
            more, hidden = _alias_names(sig.alias)
            names.extend(name for name in more if name not in names)
            hidden_box[0] += hidden
            if sig.last_seen and (
                not best.last_seen or sig.last_seen > best.last_seen
            ):
                best.last_seen = sig.last_seen
            _LOGGER.debug(
                "Healed duplicate signal %s into %s on remote %s "
                "(matched at identity tier %d)",
                sig.id,
                best.id,
                device.label or device.id,
                best_tier,
            )
            continue

        kept.append(sig)
        if dec:
            dec_first.setdefault(dec, sig)
        if bh:
            byte_all.setdefault(bh, sig)
            if not dec:
                byte_nod.setdefault(bh, sig)
        if fp:
            fp_all.setdefault(fp, sig)
            if not dec:
                fp_nod.setdefault(fp, sig)
            if not bh:
                fp_nob.setdefault(fp, sig)
                if not dec:
                    fp_nodb.setdefault(fp, sig)

    for row, names, hidden_box in joined.values():
        row.alias = _render_alias(names, hidden_box[0])
    if len(kept) != len(device.signals):
        device.signals = kept
        return True
    return False


#: Past this many characters a joined alias counts its remaining names
#: instead of showing them. A first name is always shown whole.
_ALIAS_LIMIT = 120
_ALIAS_MORE = re.compile(r"^\.\.\. (\d+) more$")


def _alias_names(alias: str) -> tuple[list[str], int]:
    """The names in one alias, each once and in order, and the count a
    previous join's cap already hid ("... 3 more").

    WHY JOIN AT ALL. A load-time re-key can make rows the owner named
    apart one identity: when a family joins the read-bytes list, every
    press of one setting (the whole press, its lone frames, a later
    press with another clock byte) is one signal, and the heal collapses
    them into the oldest. Keeping only that row's alias would delete
    names the owner chose. The model holds one alias per row, so the
    others are joined onto it."""
    names: list[str] = []
    hidden = 0
    for part in alias.split(" / "):
        part = part.strip()
        more = _ALIAS_MORE.match(part)
        if more:
            hidden += int(more.group(1))
        elif part and part not in names:
            names.append(part)
    return names, hidden


def _render_alias(names: list[str], hidden: int) -> str:
    """Names joined with " / " up to ``_ALIAS_LIMIT`` characters, then
    " / ... N more" for the rest."""
    shown: list[str] = []
    for name in names:
        if shown and len(" / ".join([*shown, name])) > _ALIAS_LIMIT:
            break
        shown.append(name)
    hidden += len(names) - len(shown)
    return " / ".join([*shown, f"... {hidden} more"] if hidden else shown)


# ---------------------------------------------------------------------------
# Signal caps (GH #72)
# ---------------------------------------------------------------------------


def _heard_twice(signal: UnknownSignal) -> bool:
    """Pressed again well after its first press: a code its remote
    sends again (``UnknownSignal.pressed_again``)."""
    return getattr(signal, "pressed_again", False) is True


def _stored_as_pressed_again(signal: UnknownSignal) -> bool:
    """Do a row's own count and times show a second press?

    A row of a pulse-count card kept from a version that never set
    ``pressed_again`` there has only these. Two hits alone are not
    enough: one press can arrive in two pieces. The last hit can be up
    to ``HEARD_BY_PRESS_S`` before ``last_seen`` (another receiver's copy
    moves the time and adds no hit), so that much is asked on top."""
    if signal.hit_count < 2:
        return False
    try:
        first = datetime.fromisoformat(signal.first_seen)
        last = datetime.fromisoformat(signal.last_seen)
        apart = (last - first).total_seconds()
    except (TypeError, ValueError):
        return False
    return apart >= PRESSED_AGAIN_MIN_S + HEARD_BY_PRESS_S


def changing_row(card: UnknownDevice, signal: UnknownSignal) -> bool:
    """Is this row one of the codes a marked card is marked for: held
    back from sending, and trimmed when newer ones come?

    Never a row heard as two presses. A pulse-count card can also hold
    a remote HAIR reads, filed there before its kind had a card of its
    own: those rows never counted toward the mark, so it says nothing
    about them."""
    from .rf_format import is_pulse_count_key, unread_by_any
    from .rf_learn import is_learned

    if _heard_twice(signal):
        return False
    if not is_pulse_count_key(card.fingerprint):
        return True
    if _stored_as_pressed_again(signal):
        return False
    decoded = signal.decoded_fingerprint
    if decoded:
        return is_learned(decoded)
    return unread_by_any(signal.raw_timings, signal.rf_frequency_hz)


def _suspected_card(card: UnknownDevice) -> bool:
    """Is this a sniffed radio card, filed by its format or by pulse
    count alone, whose every press is different?"""
    from .rf_format import PREFIX, is_pulse_count_key

    key = str(card.fingerprint or "")
    return (
        card.medium == MEDIUM_RF
        and card.source == "sniffed"
        and (key.startswith(PREFIX) or is_pulse_count_key(key))
        and card.rolling_state == ROLLING_SUSPECTED
    )


def _learn_card(card: UnknownDevice) -> bool:
    """Can this card hold learned buttons? A sniffed radio card filed by
    its format (no reader reads its codes), or a recognized remote's
    card."""
    from .rf_format import PREFIX, is_recognized_key

    return (
        card.medium == MEDIUM_RF
        and card.source == "sniffed"
        and (
            str(card.fingerprint or "").startswith(PREFIX)
            or is_recognized_key(card.fingerprint)
        )
    )


def _learned_row(row: Any) -> bool:
    """Was this row named by a learned button?"""
    from .rf_learn import is_learned

    return is_learned(getattr(row, "decoded_fingerprint", None))


def _unread_card_key(
    frame: Any, cards: list[str], frequency_hz: int | None = None
) -> str | None:
    """The card a stored radio frame no reader reads would be filed on if
    it were heard now (its format card, else its pulse-count card), or
    None when it would keep a key of its own (a rolling or
    fixed-identity remote, a frame a reader reads, the address-first
    kind). The same rule the monitor files a new code by, read with the
    row's own frequency."""
    if not frame:
        return None
    from .rf_family import fixed_identity, read_by_a_family, rolling_identity
    from .rf_format import PREFIX, format_key, is_pulse_count_key, nearest_card
    from .rf_frames import identity_of_frame

    timings = [int(v) for v in frame]
    try:
        found = identity_of_frame(timings)
        if (
            found is None
            or rolling_identity(timings, frequency_hz=frequency_hz)
            or fixed_identity(timings, frequency_hz=frequency_hz)
        ):
            return None
        if found.device_key.count(":") > 3 or read_by_a_family(
            timings, frequency_hz=frequency_hz
        ):
            return None
        key = format_key(timings)
    except Exception:  # a reader must never break a door
        _LOGGER.debug("Format card lookup failed", exc_info=True)
        return None
    if not key:
        # No format reads it either: it files by pulse count alone.
        pulse = found.device_key
        return pulse if is_pulse_count_key(pulse) and pulse in cards else None
    if not key.startswith(PREFIX):
        return None
    return nearest_card(key, cards)


def _identity_keys(
    decoded_fingerprint: str | None,
    byte_hash: str | None,
    fingerprint: str | None,
) -> list[tuple[int, str]]:
    """Every index key a signal is reachable by, strongest first.

    A row is filed under all the layers it carries rather than only its
    strongest, because the capture that comes looking may carry fewer:
    a row with a decoded identity still has to be findable by a capture
    that only decoded to a byte hash.
    """
    keys: list[tuple[int, str]] = []
    if decoded_fingerprint:
        keys.append((TIER_DECODED, decoded_fingerprint))
    if byte_hash:
        keys.append((TIER_BYTE_HASH, byte_hash))
    if fingerprint:
        keys.append((TIER_FINGERPRINT, fingerprint))
    return keys


def _signal_evict_order(sig: UnknownSignal) -> tuple[bool, str, str]:
    """Sort key for cap eviction: least-worth-keeping first.

    Aliased rows are user touch; they are evicted only after every
    unnamed row is gone. Within each class the oldest ``last_seen``
    goes first (ISO-8601 UTC strings sort chronologically, matching the
    string sort ``evict()`` already relies on), tie-broken on
    ``first_seen``.
    """
    return (bool(sig.alias), sig.last_seen or "", sig.first_seen or "")


def _trim_device_signals(
    device: UnknownDevice,
    cap: int,
    spare: UnknownSignal | None = None,
    forget: Any = None,
) -> int:
    """Trim one device's signal list to ``cap`` rows; return count evicted.

    ``spare`` is never evicted (the row a live capture just inserted;
    without it, a device whose every other row is aliased would evict
    the brand-new capture out from under the caller).
    """
    excess = len(device.signals) - cap
    if excess <= 0:
        return 0
    candidates = sorted(
        (s for s in device.signals if s is not spare),
        key=_signal_evict_order,
    )
    victims = candidates[:excess]
    victim_ids = {s.id for s in victims}
    if not victim_ids:
        return 0
    device.signals = [s for s in device.signals if s.id not in victim_ids]
    if forget is not None:
        for sig in victims:
            forget(sig)
    return len(victim_ids)


def _enforce_global_cap(
    devices: dict[str, UnknownDevice],
    spare: UnknownSignal | None = None,
    forget: Any = None,
) -> tuple[int, str | None]:
    """Enforce ``SIGNAL_MAX_TOTAL_SIGNALS`` across all sniffed devices.

    Water-filling: find the highest per-device level at which the total
    fits, then trim only the devices above it -- the noisiest devices
    pay, quiet remotes keep every row. Returns ``(evicted_count,
    noisiest_device_label)``.
    """
    sniffed = [d for d in devices.values() if d.source == _EVICTABLE]
    counts = [len(d.signals) for d in sniffed]
    if sum(counts) <= SIGNAL_MAX_TOTAL_SIGNALS:
        return 0, None
    lo, hi = 0, max(counts)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sum(min(n, mid) for n in counts) <= SIGNAL_MAX_TOTAL_SIGNALS:
            lo = mid
        else:
            hi = mid - 1
    evicted = 0
    noisiest: tuple[int, str | None] = (0, None)
    for d in sniffed:
        removed = _trim_device_signals(d, lo, spare=spare, forget=forget)
        if removed:
            evicted += removed
            if removed > noisiest[0]:
                noisiest = (removed, d.label or d.id)
    return evicted, noisiest[1]


def _enforce_caps_on_load(devices: dict[str, UnknownDevice]) -> bool:
    """One-shot cap pass at load; True when anything was evicted.

    Runs after the duplicate heal so merged rows do not count against
    the caps. A store that grew past the caps before this release (the
    GH #72 reporter carried 104k signals / 340MB) is trimmed back to
    bounds on its first post-upgrade boot; a single WARNING summarizes
    what happened and names the worst offender.
    """
    per_device = 0
    worst: tuple[int, str, int] | None = None
    for d in devices.values():
        if d.source != _EVICTABLE:
            continue
        before = len(d.signals)
        removed = _trim_device_signals(d, SIGNAL_MAX_SIGNALS_PER_DEVICE)
        if removed:
            per_device += removed
            if worst is None or removed > worst[0]:
                worst = (removed, d.label or d.id, before)
    global_removed, global_noisiest = _enforce_global_cap(devices)
    if not per_device and not global_removed:
        return False
    if worst is not None:
        noisiest_note = (
            f"; noisiest: '{worst[1]}' ({worst[2]} -> "
            f"{worst[2] - worst[0]} signals)"
        )
    elif global_noisiest is not None:
        noisiest_note = f"; noisiest: '{global_noisiest}'"
    else:
        noisiest_note = ""
    _LOGGER.warning(
        "Unknown-signal store exceeded its caps; evicted %d signal(s) at "
        "load (%d over the %d-per-device cap, %d over the %d global "
        "cap)%s. Oldest sniffed signals were removed; clipped and plucked "
        "remotes are untouched, and any evicted signal reappears when its "
        "button is pressed again",
        per_device + global_removed,
        per_device,
        SIGNAL_MAX_SIGNALS_PER_DEVICE,
        global_removed,
        SIGNAL_MAX_TOTAL_SIGNALS,
        noisiest_note,
    )
    return True
