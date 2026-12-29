"""Persistent storage for the HAIR integration."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import (
    STORAGE_KEY,
    STORAGE_VERSION,
    STORAGE_VERSION_MINOR,
)
from .identity import NormFpIndex
from .models import IRDevice, IRTrigger, TriggerRemote, is_group
from .store_health import StoreHealth

_LOGGER = logging.getLogger(__name__)

# Default display name for the HAIR Triggers drawer (Trigger Remotes
# signpost 1, Track B). Matches event.TRIGGER_DEVICE_NAME's literal
# value; kept as a separate constant rather than an import to avoid a
# circular import (event.py -> trigger_manager.py -> this module).
_DEFAULT_TRIGGER_DRAWER_NAME = "HAIR Triggers"


class _HAIRDeviceStore(Store):
    """``Store`` subclass so the migration hook is actually invoked.

    HA's ``Store.async_load`` calls ``_async_migrate_func`` on the Store
    instance. Before v0.4.0, ``HAIRStore`` composed a plain ``Store`` and
    defined ``_async_migrate_func`` on the wrapper, so the override was
    never called and the base raised ``NotImplementedError`` on any
    version mismatch -- the first ``STORAGE_VERSION_MINOR`` bump would
    fail every install's load. Subclassing is the standard HA pattern.
    v0.4.0 backfills the new decoded fields in-application (no version
    bump), but the scaffold must be real before any future schema
    migration ships.
    """

    #: Rows the Dyson counter-split migration touched on this load, so
    #: ``HAIRStore.async_load`` knows it must persist the result. A
    #: migration that is not written back would run again on the next
    #: boot, and this one is a bijection: running it twice lands on a
    #: third, wrong value.
    dyson_split_rows: int = 0

    #: True when the 1.1 to 1.2 hop ran on this load, whatever it found.
    #: The trigger repoint keys on THIS and not on the row count above:
    #: a trigger can be minted from the Sniffer catalog with no Dyson
    #: device command anywhere in the store, and a repoint gated on the
    #: count left exactly those triggers on their old identity, where a
    #: tier 1 mismatch silenced them for good (review round 2, finding 3).
    dyson_split_ran: bool = False

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Migrate storage schema between versions.

        v1.1 is the initial schema.

        v1.3 seeds the send count of radio commands stored before HAIR
        could send radio (they kept the default 1); see
        ``rf_send.seed_stored_send_counts``.

        v1.2 is the Dyson counter split. The rolling counter moved from
        the F byte's low two bits to its high two, so every stored DYSON
        row's function and counter are recomputed through the byte both
        readings share. This lives here rather than in the load-time
        backfill chain because the remap is NOT idempotent: the version
        gate is what makes it run exactly once. See
        ``dyson_migration`` for the arithmetic and the reasoning.
        """
        _LOGGER.info(
            "Migrating HAIR device store from v%s.%s to v%s.%s",
            old_major_version,
            old_minor_version,
            STORAGE_VERSION,
            STORAGE_VERSION_MINOR,
        )
        if old_major_version == 1 and old_minor_version < 2:
            from .dyson_migration import migrate_device_store

            self.dyson_split_ran = True
            self.dyson_split_rows = migrate_device_store(old_data)
        if old_major_version == 1 and old_minor_version < 3:
            from .rf_send import seed_stored_send_counts

            seed_stored_send_counts(old_data)
        return old_data


def _skip_command(device: Any, cmd: Any, where: str) -> None:
    """One WARNING for one command that cannot produce an identity.

    GH #108. Every whole-catalog walk in HAIR is per-command resilient:
    a row whose identity cannot be computed is skipped, named, and the
    walk finishes. The alternative is what the field reported, where one
    bad row from an import stopped the Sniffer, the wig list and every
    device page from answering at all.
    """
    _LOGGER.warning(
        "Skipping command '%s' (%s) on device '%s' (%s) while building %s: "
        "its identity could not be computed from its stored code. The rest "
        "of the catalog is unaffected; edit or delete that command to clear "
        "this",
        getattr(cmd, "name", "?"),
        getattr(cmd, "id", "?"),
        getattr(device, "name", "?"),
        getattr(device, "id", "?"),
        where,
    )


class HAIRStore:
    """Manage persistent storage of IR devices and commands.

    Uses HA's versioned Store. Migrations run when the on-disk
    major/minor version is older than STORAGE_VERSION/STORAGE_VERSION_MINOR.
    """

    #: ``MatrixListener.refuses_waveform`` once setup wires it in.
    _waveform_refusal: Callable[[str, str], bool] | None = None

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, Any]] = _HAIRDeviceStore(
            hass,
            STORAGE_VERSION,
            STORAGE_KEY,
            minor_version=STORAGE_VERSION_MINOR,
            atomic_writes=True,
        )
        self._data: dict[str, IRDevice] = {}
        self._triggers: dict[str, IRTrigger] = {}
        # Named trigger remotes (Add Popups signpost 2, Track 1B). The
        # HAIR Triggers drawer is NOT stored here -- it is the implicit
        # ``IRTrigger.trigger_remote_id is None`` default, so there is
        # no row to accidentally delete and the non-deletable-drawer
        # rule needs no special-case guard.
        self._trigger_remotes: dict[str, TriggerRemote] = {}
        # The HAIR Triggers drawer's own display name (Trigger Remotes
        # signpost 1, Track B: header rename-in-place). A plain scalar,
        # not part of any IRTrigger -- there is exactly one drawer for
        # signpost 1, so this is not modeled as a list-backed entity the
        # way devices/triggers are. Deliberately a local literal rather
        # than importing event.TRIGGER_DEVICE_NAME: event.py imports
        # trigger_manager.py, which imports this module, so importing
        # event.py from here would be circular.
        self._trigger_drawer_name: str = _DEFAULT_TRIGGER_DRAWER_NAME
        self._loaded = False
        # Reverse indexes for the known-command matcher (Phase B). Map a
        # signal's identity to the (device_id, command_id) that owns it, so
        # the signal monitor can decide "is this an already-assigned
        # command?" with O(1) lookups instead of an exact code-string scan
        # (the v0.3.4 byte-hash tiebreaker and native-path re-encoding made
        # that scan miss). Tiered by precision: decoded protocol identity,
        # then (S/L fingerprint, byte_hash), then S/L fingerprint alone.
        # Rebuilt wholesale on load and on any device mutation; device
        # counts are small and mutations are user actions, not a hot path.
        self._idx_decoded: dict[str, tuple[str, str]] = {}
        self._idx_fp_bytehash: dict[tuple[str, str | None], tuple[str, str]] = {}
        # Byte_hash-only tier (v0.5.8 unified identity): rescues captures
        # whose S/L fingerprint flipped across the classification boundary
        # (Sony) but whose byte_hash still matches the assigned command.
        # Consulted after the composite key, before the legacy tier.
        self._idx_bytehash: dict[str, tuple[str, str]] = {}
        # Bare-fingerprint tier: LEGACY commands only (byte_hash is None)
        # since v0.5.8. See _rebuild_command_index.
        self._idx_fp: dict[str, tuple[str, str]] = {}
        # Fingerprints with at least one hash-bearing command; diagnostic
        # only (the blocked-legacy-match DEBUG log in match_command).
        self._fps_with_hashed: set[str] = set()
        # The receiver-tolerant tier (2026-08-18), lowest of the four and
        # built ONLY for commands whose bytes never came through a
        # receiver. See identity.file_sourced_command for who qualifies
        # and identity.NormFpIndex for why a value two different codes
        # claim is answered as no match at all.
        self._idx_norm_fp: NormFpIndex = NormFpIndex()
        # A refused write is reported ONCE and cleared by the next good
        # save (0.10.1 item 1). The Sniffer catalog is where the
        # eighty-minute silence happened; this store gets the same
        # treatment because the failure mode is the writer's, not the
        # payload's.
        self._health = StoreHealth(
            hass, "devices", "device catalog", STORAGE_KEY
        )

    @property
    def loaded(self) -> bool:
        return self._loaded

    async def async_load(self) -> None:
        """Load data from storage. Safe to call multiple times."""
        raw = await self._store.async_load()
        if raw is None:
            self._data = {}
            self._triggers = {}
            self._trigger_remotes = {}
            self._trigger_drawer_name = _DEFAULT_TRIGGER_DRAWER_NAME
            self._loaded = True
            return

        devices_raw = raw.get("devices") or []
        self._data = {}
        for entry in devices_raw:
            try:
                device = IRDevice.from_dict(entry)
            except Exception as err:
                _LOGGER.warning(
                    "Skipping malformed device entry %s: %s",
                    entry.get("id"),
                    err,
                )
                continue
            self._data[device.id] = device

        triggers_raw = raw.get("triggers") or []
        self._triggers = {}
        for entry in triggers_raw:
            try:
                trigger = IRTrigger.from_dict(entry)
            except Exception as err:
                _LOGGER.warning(
                    "Skipping malformed trigger entry %s: %s",
                    entry.get("id"),
                    err,
                )
                continue
            self._triggers[trigger.id] = trigger

        # Named trigger remotes (signpost 2, Track 1B). Absent on every
        # store written before this field existed -- resolves to {},
        # matching every IRTrigger in it reading trigger_remote_id as
        # None (drawer-owned), which is exactly correct: there is
        # nothing to migrate, the drawer already held them.
        remotes_raw = raw.get("trigger_remotes") or []
        self._trigger_remotes = {}
        for entry in remotes_raw:
            try:
                remote = TriggerRemote.from_dict(entry)
            except Exception as err:
                _LOGGER.warning(
                    "Skipping malformed trigger remote entry %s: %s",
                    entry.get("id"),
                    err,
                )
                continue
            self._trigger_remotes[remote.id] = remote

        # Absent (pre-Track-B store) or blank both resolve to the
        # module default -- there is no prior source of truth to
        # backfill a rename from.
        self._trigger_drawer_name = (
            raw.get("trigger_drawer_name") or _DEFAULT_TRIGGER_DRAWER_NAME
        )

        # v0.4.0 backfill: decode stored commands into their decoded_*
        # fields. v0.5.8 backfills: compute byte_hash for pre-0.3.4 commands
        # that carry a Pronto code, so the legacy bare-fingerprint matcher
        # tier empties out; and decode stored trigger codes into
        # decoded_fingerprint (unified identity -- decoded only, NEVER
        # byte_hash: decode is checksum-validated so a snapped code decodes
        # to the same identity or to None, while a recomputed hash could
        # mismatch live captures and silence the trigger, a tier-2 miss
        # being fatal). All run BEFORE the index rebuild (the index shape
        # depends on byte_hash presence) and fold into one save.
        # A store migration that ran this load has already rewritten
        # rows in place; it MUST be written back, because the version
        # gate that stops it running twice only closes once the new
        # minor version reaches disk.
        # ``isinstance`` because a test may replace the store with a
        # mock, and reading any attribute off one of those returns a
        # truthy object. The flags are an int and a bool by contract, so
        # anything else means this is not the real store and nothing
        # migrated.
        migrated = getattr(self._store, "dyson_split_rows", 0)
        migrated = migrated if isinstance(migrated, int) else 0
        ran = getattr(self._store, "dyson_split_ran", False)
        ran = ran if isinstance(ran, bool) else False
        if ran:
            # Every trigger, whether or not a device row moved: the
            # repoint re-decodes each DYSON trigger's own code, so it is
            # idempotent and costs nothing when there is nothing to do.
            from .dyson_migration import retarget_dyson_triggers

            migrated += retarget_dyson_triggers(self._triggers.values())

        # First, so the backfills below refill what it clears.
        changed = self._clear_stale_identities()
        changed = self._backfill_decoded_fields() or changed
        changed = self._backfill_byte_hash() or changed
        changed = self._backfill_trigger_decoded() or changed
        changed = self._backfill_canonical_identity() or changed
        changed = self._backfill_trigger_order() or changed
        changed = self._backfill_pin_bindings() or changed
        changed = self._backfill_spacing_block() or changed
        self._rebuild_command_index()
        self._loaded = True
        if changed or migrated or ran:
            await self.async_save()

    async def async_save(self) -> None:
        """Persist current in-memory state.

        Same surfacing as the Sniffer catalog (0.10.1 item 1): a refused
        write is caught, reported ONCE, and cleared by the next good
        save. Deliberately does not raise -- several callers are
        fire-and-forget tasks off the capture and fire paths, so raising
        here would be swallowed anyway and lose the report with it.
        """
        await self._health.guarded_save(
            lambda: self._store.async_save(self._serialize())
        )

    def _serialize(self) -> dict[str, Any]:
        return {
            "devices": [d.to_dict() for d in self._data.values()],
            "triggers": [t.to_dict() for t in self._triggers.values()],
            "trigger_remotes": [
                r.to_dict() for r in self._trigger_remotes.values()
            ],
            "trigger_drawer_name": self._trigger_drawer_name,
        }

    # -----------------------------------------------------------------
    # Known-command reverse index (Phase B matcher)
    # -----------------------------------------------------------------

    def _rebuild_command_index(self) -> None:
        """Rebuild the known-command reverse indexes from current devices.

        ``_idx_fp`` (the bare-fingerprint tier) only indexes commands whose
        OWN ``byte_hash`` is None (v0.5.8): a command that carries a hash is
        matchable only via its decoded identity, the composite key, or the
        byte_hash-only tier, so distinct sub-threshold buttons (Sony et al)
        stop collapsing onto an assigned sibling. ``_idx_bytehash`` (unified
        identity) maps each command's hash alone, so a capture whose S/L
        fingerprint flipped across the classification boundary still
        resolves to its command. Two commands sharing a byte_hash (the RC-6
        2T/3T bin-share corner) is last-write-wins; the overwrite is
        DEBUG-logged so the ambiguity is visible in diagnostics rather than
        silent. ``_fps_with_hashed`` records which fingerprints have at
        least one hash-bearing command, purely for the diagnostic log in
        ``match_command``.
        """
        self._idx_decoded = {}
        self._idx_fp_bytehash = {}
        self._idx_bytehash = {}
        self._idx_fp = {}
        self._fps_with_hashed: set[str] = set()
        self._idx_norm_fp = NormFpIndex()
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                try:
                    self._index_one_command(device, cmd)
                except Exception:
                    _skip_command(device, cmd, "the known-command index")

    def _index_one_command(self, device: Any, cmd: Any) -> None:
        """Index one command. A raise in here costs this command only.

        Split out of ``_rebuild_command_index`` for GH #108, where one
        unreadable command aborted the whole rebuild and with it every
        websocket handler that rebuilds or reads the index. The catalog
        is worth more than any single row in it.
        """
        from .identity import (
            canonical_fingerprint,
            file_sourced_command,
            norm_fingerprint_of_code,
        )

        ref = (device.id, cmd.id)
        if file_sourced_command(cmd, device):
            self._idx_norm_fp.add(
                norm_fingerprint_of_code(cmd.code),
                cmd.byte_hash or cmd.code,
                ref,
            )
        if cmd.decoded_fingerprint:
            self._idx_decoded[cmd.decoded_fingerprint] = ref
        # Canonical (wire) form, always: a command minted from a wig
        # carries file text, and a real press arrives as wire text. See
        # identity.py's canonical-form block.
        fp = canonical_fingerprint(cmd.protocol, cmd.code, cmd.raw_timings)
        if fp:
            self._idx_fp_bytehash[(fp, cmd.byte_hash)] = ref
            if cmd.byte_hash is None:
                self._idx_fp[fp] = ref
            else:
                prev = self._idx_bytehash.get(cmd.byte_hash)
                if prev is not None and prev != ref:
                    _LOGGER.debug(
                        "byte_hash %s is shared by commands %s and "
                        "%s (RC-6-class bin collision); the "
                        "hash-only matcher tier keeps the latter",
                        cmd.byte_hash,
                        prev,
                        ref,
                    )
                self._idx_bytehash[cmd.byte_hash] = ref
                self._fps_with_hashed.add(fp)

    def _backfill_spacing_block(self) -> bool:
        """Record the block each stored spacing was set against (M1).

        Once, for commands with a spacing, a count above one and no
        record, and never for one whose spacing already leaves only the
        minimum gap (``send_plan.fill_spacing_block`` says why). Writes
        no spacing, so a second load finds nothing and saves nothing.
        """
        from .send_plan import fill_spacing_block

        filled = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if fill_spacing_block(cmd):
                    filled += 1
        if filled:
            _LOGGER.info(
                "Recorded the send-spacing block on %d device command(s)",
                filled,
            )
        return filled > 0

    def _backfill_pin_bindings(self) -> bool:
        """Recompute every pinned remote's derived button map at load.

        Signpost 4, Track 1. Runs AFTER the decoded/byte_hash/trigger
        backfills, because derivation matches on exactly the identity
        fields those fill -- deriving first would map on tier 3 alone
        and produce a weaker map than the same content deserves.

        Deliberately derives ALL pinned remotes rather than only those
        with an empty map. It costs remotes x pinned-devices x triggers
        on a path that already walks every device, it fills in remotes
        pinned during signpost 3's dark period (pins existed, bindings
        did not), and it means a restart repairs a map that drifted --
        a mutation wire that is missed shows up as "correct after a
        restart" rather than as a wrong retransmit that never heals.
        Returns True when anything changed, folding into async_load's
        single save like the other backfills.

        IT ALSO PRUNES (0.10.1 item 8). Until 0.10.1 nothing removed a
        deleted device's id from ``pinned_device_ids``, so existing
        stores carry pins pointing at devices that are gone. Derivation
        has always skipped an id it cannot resolve, which is exactly why
        the leak stayed invisible: the remote sends nothing and cannot
        raise, while every surface that reads "pinned" off a non-empty
        list keeps saying it is pinned. Dropping them here means a store
        heals on the next restart rather than needing the user to
        re-pin, and the delete cascade in ``device_manager`` keeps new
        ones from being made.
        """
        from .pin_bindings import rederive_remote

        changed = False
        for remote in self._trigger_remotes.values():
            if (
                remote.pinned_device_ids
                or remote.bindings
                or remote.follow_only_device_ids
                or remote.track_only_device_ids
                or remote.echoes_heard_device_ids
            ):
                changed = self._prune_dangling_pins(remote) or changed
            if not remote.pinned_device_ids:
                continue
            changed = rederive_remote(self, remote) or changed
        return changed

    def _prune_dangling_pins(self, remote: TriggerRemote) -> bool:
        """Drop one remote's pins and bindings that resolve to nothing.

        A bindings key with no surviving pin goes too: derivation only
        writes keys for pinned devices, so one that is there without a
        pin can only be residue, and leaving it would let a stale map
        outlive the pin that justified it.
        """
        dangling = [
            device_id
            for device_id in remote.pinned_device_ids
            if self.get_device(device_id) is None
        ]
        if dangling:
            remote.pinned_device_ids = [
                device_id
                for device_id in remote.pinned_device_ids
                if device_id not in dangling
            ]
            _LOGGER.info(
                "Dropped %d dangling pin(s) from Remote '%s' at load",
                len(dangling), remote.name,
            )
        stale = [
            device_id
            for device_id in remote.bindings
            if device_id not in remote.pinned_device_ids
        ]
        for device_id in stale:
            remote.bindings.pop(device_id, None)
        # A follow-only mark outlives no pin either (GH #183): it says
        # how a pin behaves, and without the pin it says nothing.
        follow = [
            device_id for device_id in remote.follow_only_device_ids
            if device_id in remote.pinned_device_ids
        ]
        unfollowed = len(follow) != len(remote.follow_only_device_ids)
        if unfollowed:
            remote.follow_only_device_ids = follow
        # Nor does a Track only mark (GH #294).
        track = [
            device_id for device_id in remote.track_only_device_ids
            if device_id in remote.pinned_device_ids
        ]
        untracked = len(track) != len(remote.track_only_device_ids)
        if untracked:
            remote.track_only_device_ids = track
        # Nor does an unchecked Ignore echoes box (GH #378).
        heard = [
            device_id for device_id in remote.echoes_heard_device_ids
            if device_id in remote.pinned_device_ids
        ]
        unheard = len(heard) != len(remote.echoes_heard_device_ids)
        if unheard:
            remote.echoes_heard_device_ids = heard
        return bool(dangling or stale or unfollowed or untracked or unheard)

    def _backfill_trigger_decoded(self) -> bool:
        """Decode stored trigger codes into ``decoded_fingerprint`` in place.

        Unified identity (v0.5.8): runs once at load, mirrors
        ``_backfill_decoded_fields``, folds into the single load-time save.
        Gives pre-upgrade triggers the jitter-immune tier-1 identity the
        moment a decoder exists for their protocol.

        Deliberately does NOT touch ``byte_hash``: decode is
        tolerance-based and checksum-validated (a snapped or re-encoded
        stored code decodes to the same identity or to None -- never to a
        wrong-but-plausible one), while a recomputed byte_hash is
        bin-quantized and snap-fragile, and a tier-2 mismatch is fatal
        with no tier-3 fallthrough -- it would permanently silence the
        trigger. Legacy triggers keep their broad semantics.
        """
        from .ir_command import ProntoCommand
        from .protocol_decode import decode_to_fields

        changed = 0
        for trigger in self._triggers.values():
            if trigger.decoded_fingerprint or not trigger.code:
                continue
            try:
                raw = ProntoCommand(trigger.code).get_raw_timings()
            except (ValueError, IndexError):
                raw = None
            _, _, _, fingerprint = decode_to_fields(raw)
            if fingerprint is None:
                continue
            trigger.decoded_fingerprint = fingerprint
            changed += 1
        if changed:
            _LOGGER.info(
                "Backfilled decoded protocol identity on %d trigger(s)",
                changed,
            )
        return changed > 0

    def backfill_catalog_trigger_origins(self, signal_store) -> bool:
        """Restamp Clipper and Plucker triggers written as "remote".

        Runs once, from async_setup_entry, because it is the one backfill
        that needs BOTH stores: the trigger says which Remote owns it, and
        only the signal store knows which catalog row that Remote was
        promoted from. Everything else in async_load can see all it needs.

        Rows minted before 2026-08-18 all say "remote" regardless of which
        of the three USE-as-a-Remote tabs made them, so a pasted or plucked
        code was indistinguishable from a sniffed one and was refused the
        receiver-tolerant tier. The promote linkage
        ("UnknownDevice.promoted_to_remote") is what makes the repair
        possible without guessing.

        Deliberately narrow: only "remote" is rewritten, and only when the
        owning Remote is linked to a catalog row whose source is "manual"
        or "plucked". A genuine sniffed promote keeps "remote", and any
        other origin is left alone.

        Returns True when anything changed, so the caller can fold it into
        one save.
        """
        from .signal_monitor import CATALOG_SOURCE_TRIGGER_ORIGIN

        wanted: dict[str, str] = {}
        for unknown in signal_store.get_all_devices():
            remote_id = getattr(unknown, "promoted_to_remote", None)
            if not remote_id:
                continue
            origin = CATALOG_SOURCE_TRIGGER_ORIGIN.get(unknown.source)
            if origin and origin != "remote":
                wanted[remote_id] = origin

        if not wanted:
            return False

        restamped = 0
        for trigger in self._triggers.values():
            origin = wanted.get(trigger.trigger_remote_id or "")
            if origin and trigger.origin == "remote":
                trigger.origin = origin
                restamped += 1

        if restamped:
            _LOGGER.info(
                "Restamped %d trigger(s) minted from a Clipper or Plucker "
                "row: they were written as 'remote' before the origin "
                "vocabulary could tell a pasted code from a sniffed one",
                restamped,
            )
        return bool(restamped)

    def radio_command_with_frame(self, byte_hash: str | None) -> Any:
        """A device command of this radio code that holds its frame, or
        None. Walks the commands rather than asking the matcher's index,
        because a command minted with nothing to send can share the code
        and win that lookup (radio trigger fix)."""
        from .const import RF_PROTOCOL

        if not byte_hash:
            return None
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if (
                    cmd.protocol == RF_PROTOCOL
                    and cmd.byte_hash == byte_hash
                    and cmd.raw_timings
                ):
                    return cmd
        return None

    def fill_waiting_radio(
        self, row: Any, fingerprint: str | None, byte_hash: str | None
    ) -> int:
        """Fill radio triggers and commands of this code that have no
        frame, from a press of it (radio trigger fix).

        ``row`` is the press as the capture path holds it, after the echo
        claim, so HAIR's own sends never fill anything. Every trigger of
        the code is filled, enabled or not and whatever its receiver
        scope: it is the same code, and filling one fires nothing. The
        commands of the code are mended from the same press, so a device
        made before the fix sends after one press. Returns how many rows
        it filled; the caller saves.
        """
        from .const import RF_PROTOCOL
        from .models import copy_rf_signal, fill_rf_command, rf_needs_press

        # The frame hash only. Two buttons of one remote can share a
        # fingerprint, so a row with no hash of its own is never filled
        # by guess: it waits (review 3).
        if not getattr(row, "raw_timings", None) or not byte_hash:
            return 0
        filled = 0
        for trigger in self._triggers.values():
            if rf_needs_press(trigger) and trigger.byte_hash == byte_hash:
                copy_rf_signal(row, trigger)
                filled += 1
        mended = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if (
                    cmd.protocol == RF_PROTOCOL
                    and not cmd.raw_timings
                    and cmd.byte_hash == byte_hash
                ):
                    fill_rf_command(row, cmd)
                    mended += 1
        if mended:
            self._rebuild_command_index()
        if filled or mended:
            _LOGGER.info(
                "Radio codes: a press filled %d trigger(s) and %d command(s) "
                "that had no frame", filled, mended,
            )
        return filled + mended

    def _radio_frames_by_hash(self) -> dict[str, Any]:
        """Every radio device command that holds its frame, by code; the
        first of each code wins. Built only when something waits."""
        from .const import RF_PROTOCOL

        whole: dict[str, Any] = {}
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if cmd.protocol == RF_PROTOCOL and cmd.raw_timings and cmd.byte_hash:
                    whole.setdefault(cmd.byte_hash, cmd)
        return whole

    def repair_radio_signals(self, signal_store: Any) -> bool:
        """Give radio triggers and commands with no frame the signal they
        are missing, wherever the same code is held whole.

        A radio trigger held only its identity until the radio trigger
        fix (2026-11-13), so a "Make a Device" from a radio Remote made
        commands with nothing to send. Both kinds are filled here, from:

        1. the Sniffer catalog row of the same code;
        2. a device command of the same code that has its frame;
        3. for a command only, a trigger of the same code that has one.

        What nothing holds is left as it is: it waits for its button to
        be heard once (``rf_needs_press``) and the next press fills it.

        Runs from setup, once both stores are loaded, on every load: it
        touches only rows with no frame, so it does nothing the second
        time, and a row filled later (a press, a paste) is never touched
        again. A store with nothing waiting costs one walk and builds
        nothing. Returns True when anything changed, so the caller
        saves once.
        """
        from .const import RF_PROTOCOL
        from .identity import SignalIdentity
        from .models import MEDIUM_RF, copy_rf_signal, fill_rf_command, rf_needs_press

        triggers = [t for t in self._triggers.values() if rf_needs_press(t)]
        commands = [
            (device, cmd)
            for device in self._data.values()
            for cmd in device.commands
            if cmd.protocol == RF_PROTOCOL and not cmd.raw_timings
        ]
        if not triggers and not commands:
            return False

        whole = self._radio_frames_by_hash()

        def from_catalog(fingerprint: str, byte_hash: str | None) -> Any:
            # Only with a frame hash: a fingerprint alone can be a sibling
            # button's (review 3). The lookup confirms a hit by the
            # strongest tier both sides carry, so a row of another hash is
            # never handed back.
            if not byte_hash:
                return None
            found = signal_store.find_filed_signal(
                SignalIdentity(None, byte_hash, fingerprint or ""), prune=False
            )
            if found is None:
                return None
            row = found[1]
            return row if row.protocol == RF_PROTOCOL and row.raw_timings else None

        from_rows = from_commands = from_triggers = waiting = 0
        for trigger in triggers:
            source = from_catalog(trigger.signal_fingerprint, trigger.byte_hash)
            if source is not None:
                from_rows += 1
            else:
                source = whole.get(trigger.byte_hash or "")
                if source is not None:
                    from_commands += 1
            if source is None:
                waiting += 1
                continue
            copy_rf_signal(source, trigger)

        filled_triggers = {
            t.byte_hash: t
            for t in self._triggers.values()
            if t.byte_hash and t.protocol == RF_PROTOCOL and t.raw_timings
        }
        for _device, cmd in commands:
            # A row "Make a Device" minted before the fix said infrared.
            # ``IRCommand`` now reads the medium off the protocol on load,
            # so this only matters for a row built some other way; on
            # its own it is no reason to save.
            cmd.medium = MEDIUM_RF
            source = from_catalog("", cmd.byte_hash)
            if source is not None:
                from_rows += 1
            else:
                source = whole.get(cmd.byte_hash or "")
                if source is not None:
                    from_commands += 1
                else:
                    source = filled_triggers.get(cmd.byte_hash or "")
                    if source is not None:
                        from_triggers += 1
            if source is None:
                waiting += 1
                continue
            fill_rf_command(source, cmd)

        filled = from_rows + from_commands + from_triggers
        if filled:
            self._rebuild_command_index()
        if filled:
            _LOGGER.info(
                "Radio codes: filled %d trigger(s) and command(s) that had "
                "no frame (%d from Sniffer rows, %d from device commands, "
                "%d from triggers); %d still wait for their button to be "
                "pressed once",
                filled, from_rows, from_commands, from_triggers, waiting,
            )
        elif waiting:
            _LOGGER.debug(
                "Radio codes: %d trigger(s) and command(s) wait for their "
                "button to be pressed once", waiting,
            )
        return bool(filled)

    def repair_assumed_gaps(self, signal_store: Any) -> tuple[bool, bool]:
        """Give radio rows with an assumed gap their encoder family's.

        A row whose gap no capture held was given an assumed 30 ms, which
        a PT2262 or EV1527 receiver does not take as its sync (GH #4).
        Where a family reads the frame, the row now holds the family's
        gap (``models.repair_assumed_gap``). Device commands and triggers
        here, and the Sniffer catalog's rows in ``signal_store``.

        Runs from setup, on every load: it touches only rows whose gap is
        still assumed and that a family reads, so the second time it
        finds nothing. A measured gap, and one a person set in the radio
        editor, are never touched. Returns (this store changed, the
        signal store changed), so each saves once.
        """
        from .const import RF_PROTOCOL
        from .models import repair_assumed_gap

        here = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd) or cmd.protocol != RF_PROTOCOL:
                    continue
                here += repair_assumed_gap(cmd)
        for trigger in self._triggers.values():
            if getattr(trigger, "protocol", None) == RF_PROTOCOL:
                here += repair_assumed_gap(trigger)
        catalog = 0
        for device in signal_store.get_all_devices():
            for row in device.signals:
                if getattr(row, "protocol", None) == RF_PROTOCOL:
                    catalog += repair_assumed_gap(row)
        if here or catalog:
            _LOGGER.info(
                "Radio codes: %d row(s) with an assumed gap now hold their "
                "chip family's gap (%d device commands and triggers, %d "
                "Sniffer rows)", here + catalog, here, catalog,
            )
        return bool(here), bool(catalog)

    def _backfill_trigger_order(self) -> bool:
        """Assign ``order`` to triggers that predate Trigger Remotes signpost 1.

        Mirrors ``_backfill_trigger_decoded``: runs once at load, mutates
        in place, returns True when anything changed so ``async_load``
        persists a single combined save. Each order-less trigger gets its
        current position in the stored (insertion-ordered) list, so a
        pre-upgrade catalog keeps listing in the order it always has
        instead of every legacy trigger tying at the same value. A
        running counter (rather than a bare ``enumerate``) also tolerates
        a mixed store -- some triggers already carrying an explicit order
        -- by never handing out a value that collides with one already
        seen.
        """
        changed = False
        next_order = 0
        for trigger in self._triggers.values():
            if trigger.order is not None:
                next_order = max(next_order, trigger.order + 1)
                continue
            trigger.order = next_order
            next_order += 1
            changed = True
        if changed:
            _LOGGER.info("Backfilled order on trigger(s) missing one")
        return changed

    def _backfill_byte_hash(self) -> bool:
        """Compute ``byte_hash`` for stored commands that predate v0.3.4.

        Mirrors ``_backfill_decoded_fields``: runs once at load, mutates in
        place, returns True when anything changed so ``async_load`` persists
        a single combined save. A command with no Pronto code (legacy
        protocol/code pairs, raw-only) hashes to None and stays on the
        legacy bare-fingerprint matcher tier, which is correct because its
        captured signals hash to None through the same code path.
        """
        from .identity import canonical_byte_hash

        changed = False
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if cmd.byte_hash is not None:
                    continue
                # Canonical (wire) form, like every other hash in HAIR
                # since 2026-08-17 -- identity.py's canonical-form block.
                try:
                    bh = canonical_byte_hash(cmd.code)
                except Exception:
                    _skip_command(device, cmd, "the byte-hash backfill")
                    continue
                if bh is not None:
                    cmd.byte_hash = bh
                    changed = True
        return changed

    def _backfill_canonical_identity(self) -> bool:
        """Move stored identity onto the canonical (wire) form.

        WHAT THIS REPAIRS. Until 2026-08-17 every mint door that started
        from a FILE Pronto -- a closet wig adopted as a Device, USEd as a
        Remote, a Clipper paste, a Plucker place -- hashed the file text.
        A real press arrives rebuilt from raw timings, which drops the
        trailing gap word (identity.py's canonical-form block has the
        mechanism and the measured numbers), so those records carried an
        identity nothing on the air could match: 121 of 943 flat closet
        signals and 23 of 272 wig-adopted device commands, all of them
        undecoded, silently never matched. Decoded records were unhurt --
        tier 1 is computed from timings, so it never moved.

        THE STORED PRONTO TEXT IS NEVER REWRITTEN. Only identity fields
        move. A wig's claim digests hash the code text as written
        (``wig_format.row_digest``), so rewriting it would invalidate
        every fitting ever signed; and the text is what a person reads,
        copies and pastes. Bench-verified: digests are stable across
        this backfill, and the digest of the wire text differs.

        Runs BEFORE ``_rebuild_command_index`` with the other backfills,
        because the index keys on exactly these values. Canonicalization
        is idempotent (verified over 1,411 closet codes), so this is a
        no-op from the second boot on and folds into the one load-time
        save when it does change something.
        """
        from .identity import canonical_byte_hash, canonical_fingerprint

        changed = commands = triggers = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                # HASHABLE IS THE BAR, NOT CANONICALIZABLE (GH #125).
                # This used to skip any row whose code did not
                # canonicalize, which sounds conservative and is not: a
                # code can hash perfectly well without canonicalizing.
                # An IRDB or Girr NEC entry whose burst-2 repeat
                # sequence was truncated declares more pairs than its
                # body carries, so ProntoCommand refuses it and
                # canonical_pronto answers None, while pronto_byte_hash
                # reads it happily. Those are exactly the rows whose
                # hash the unified strip moves, so skipping them left
                # the stored identity behind and the trigger silent.
                #
                # Dropping the precondition is safe because both helpers
                # already degrade: canonical_byte_hash returns None for
                # anything the word parser cannot read at all, and the
                # "is not None" test below leaves such a row alone.
                try:
                    if not cmd.code:
                        continue
                    fresh = canonical_byte_hash(cmd.code)
                except Exception:
                    _skip_command(
                        device, cmd, "the canonical-identity backfill"
                    )
                    continue
                if fresh is not None and fresh != cmd.byte_hash:
                    cmd.byte_hash = fresh
                    commands += 1
                    changed += 1
        for trigger in self._triggers.values():
            # Same widening as the command loop above, and the reason it
            # matters more here: a skipped command is a button that does
            # not light up, a skipped trigger is an automation that
            # stops running.
            if not trigger.code:
                continue
            moved = False
            # REPOINT an existing hash; never ADD one. A trigger that
            # has no byte_hash is a pre-0.5.8 legacy row matching
            # broadly on its fingerprint, and v0.5.8 ruled deliberately
            # that the load-time backfill must not narrow it (a snapped
            # code could then mismatch the live capture and the trigger
            # would go silent, a tier-2 miss being fatal). What was
            # wrong was hashing the FILE form, so that is what this
            # repairs -- it does not change which tier a row matches on.
            if trigger.byte_hash is not None:
                fresh_hash = canonical_byte_hash(trigger.code)
                if fresh_hash is not None and fresh_hash != trigger.byte_hash:
                    trigger.byte_hash = fresh_hash
                    moved = True
            fresh_fp = canonical_fingerprint(
                trigger.protocol, trigger.code, None
            )
            if fresh_fp and fresh_fp != trigger.signal_fingerprint:
                trigger.signal_fingerprint = fresh_fp
                moved = True
            if moved:
                triggers += 1
                changed += 1
        if changed:
            _LOGGER.info(
                "Canonical identity backfill: %d commands, %d triggers "
                "repointed onto the wire form (stored codes unchanged)",
                commands, triggers,
            )
        return bool(changed)

    def match_command(
        self,
        decoded_fingerprint: str | None,
        signal_fingerprint: str | None,
        byte_hash: str | None,
        norm_fp: str | None = None,
    ) -> tuple[str, str] | None:
        """Return the ``(device_id, command_id)`` a signal maps to, or None.

        Tiers, most precise first: decoded protocol identity, then the
        byte-level identity -- probed via the composite ``(S/L fingerprint,
        byte_hash)`` key first and the hash alone second (unified identity:
        the hash-only lookup is what recognizes an assigned command when a
        boundary protocol's fingerprint flips between captures, so the
        re-press is suppressed from the live feed instead of refiling as a
        new unknown) -- then the bare S/L fingerprint restricted to LEGACY
        commands (no byte_hash of their own, v0.5.8). An incoming signal
        whose byte_hash matched no command must not fall through to a
        hash-bearing command on the bare fingerprint: that false match is
        how assigning one Sony button used to swallow its siblings.
        """
        if decoded_fingerprint and decoded_fingerprint in self._idx_decoded:
            return self._idx_decoded[decoded_fingerprint]
        if signal_fingerprint or byte_hash:
            ref = self._idx_fp_bytehash.get((signal_fingerprint, byte_hash))
            if ref is not None:
                return ref
            if byte_hash is not None:
                ref = self._idx_bytehash.get(byte_hash)
                if ref is not None:
                    return ref
            ref = self._idx_fp.get(signal_fingerprint)
            if ref is not None:
                return ref
            if byte_hash is not None and signal_fingerprint in self._fps_with_hashed:
                _LOGGER.debug(
                    "Signal fp=%s hash=%s matched no command; a pre-v0.5.8 "
                    "matcher would have matched a hash-bearing command on "
                    "the bare fingerprint (blocked by byte_hash identity)",
                    signal_fingerprint,
                    byte_hash,
                )
        # The lowest tier, last and narrow (2026-08-18): a command whose
        # bytes came from a file, against a capture nothing could decode.
        # A wig-adopted device's undecoded command is otherwise invisible
        # to the real remote's press, because the file's byte hash is not
        # what a receiver hands back.
        if norm_fp and not decoded_fingerprint:
            ref = self._idx_norm_fp.get(norm_fp)
            if ref is not None:
                _LOGGER.debug(
                    "Signal fp=%s hash=%s matched command %s on the "
                    "normalized tier (a file-sourced code the air moved)",
                    signal_fingerprint, byte_hash, ref,
                )
            return ref
        return None

    def _clear_stale_identities(self) -> bool:
        """Clear a stored identity a tightened decoder no longer gives.

        The backfills below fill an identity only where a row has none,
        so a command or trigger decoded wrongly before a decoder fix
        would keep that identity, match on it and, for a command, send
        from it. For the labels in ``REJUDGED_LABELS`` each row is
        decoded again from its own timings; where the answer differs,
        the identity (and a command's coverage verdict) is cleared, and
        ``_backfill_decoded_fields`` and ``_backfill_trigger_decoded``
        fill in the new one, or leave the row on its stored code when
        nothing decodes it. Idempotent: a row that still decodes the
        same is untouched, and a cleared row no longer carries the label.
        """
        from .ir_command import ProntoCommand
        from .protocol_decode import stored_identity_is_stale

        def timings_of(raw: list[int] | None, code: str | None) -> list[int] | None:
            if raw:
                return raw
            if not code:
                return None
            try:
                return ProntoCommand(code).get_raw_timings()
            except (ValueError, IndexError):
                return None

        commands = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if not stored_identity_is_stale(
                    cmd.decoded_fingerprint, timings_of(cmd.raw_timings, cmd.code)
                ):
                    continue
                cmd.decoded_protocol = None
                cmd.decoded_address = None
                cmd.decoded_command = None
                cmd.decoded_fingerprint = None
                cmd.decoded_extras = None
                cmd.decode_covers = None
                commands += 1
        triggers = 0
        for trigger in self._triggers.values():
            if not stored_identity_is_stale(
                trigger.decoded_fingerprint, timings_of(None, trigger.code)
            ):
                continue
            trigger.decoded_fingerprint = None
            triggers += 1
        if commands or triggers:
            _LOGGER.info(
                "Read %d device command(s) and %d trigger(s) again after a "
                "decoder fix", commands, triggers,
            )
        return bool(commands or triggers)

    def _backfill_decoded_fields(self) -> bool:
        """Decode stored commands into their ``decoded_*`` fields in place.

        Runs once on load (v0.4.0). For each command with no
        ``decoded_fingerprint``, derive raw timings (from the stored field,
        or from the Pronto code) and try to decode. Returns True if any
        command was updated, so the caller can persist. Non-decodable
        commands are left untouched. Idempotent: a command that already
        carries a ``decoded_fingerprint`` is skipped.
        """
        from .ir_command import ProntoCommand
        from .models import is_rf
        from .protocol_decode import decode_coverage, try_decode_identity

        changed = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                # A radio row never meets an infrared decoder (RF hear,
                # round 1): its frame would only ever false-match.
                if cmd.decoded_fingerprint or is_rf(cmd):
                    continue
                raw = cmd.raw_timings
                if not raw and cmd.code:
                    try:
                        raw = ProntoCommand(cmd.code).get_raw_timings()
                    except (ValueError, IndexError):
                        raw = None
                identity = try_decode_identity(raw)
                if identity is None:
                    continue
                cmd.decoded_protocol = identity.protocol
                cmd.decoded_address = identity.address
                cmd.decoded_command = identity.command
                cmd.decoded_fingerprint = identity.fingerprint
                cmd.decoded_extras = (
                    dict(identity.extras) if identity.extras else None
                )
                changed += 1
        # THE VERDICT BACKFILL (GH #134), deliberately a second pass.
        #
        # The loop above skips any command that already carries a
        # decoded_fingerprint, and those are exactly the rows this one
        # is for: the false decodes already sitting in stores, minted
        # before anything asked whether they described their signal.
        # They are caught on the next load and never again.
        #
        # ONLY A REAL ANSWER IS WRITTEN. A row whose protocol is not
        # registered here, or whose decoder's accounting cannot be
        # verified, leaves decode_covers absent and is asked again next
        # load, which is how it gets judged the day that decoder lands.
        # A row that HAS been judged is skipped, so a second load
        # computes nothing.
        judged = 0
        for device in self._data.values():
            for cmd in device.commands:
                if is_group(cmd):
                    continue  # a grouped command has no code (grouped-signals.md)
                if cmd.decode_covers is not None or is_rf(cmd):
                    continue
                raw = cmd.raw_timings
                if not raw and cmd.code:
                    try:
                        raw = ProntoCommand(cmd.code).get_raw_timings()
                    except (ValueError, IndexError):
                        raw = None
                verdict = decode_coverage(raw)
                if verdict is None:
                    continue
                cmd.decode_covers = verdict
                judged += 1
        if judged:
            _LOGGER.info(
                "Recorded the decode-coverage verdict on %d device "
                "command(s)", judged,
            )
        if changed:
            _LOGGER.info(
                "Backfilled decoded protocol identity on %d device command(s)",
                changed,
            )
        return changed > 0 or judged > 0

    def get_device(self, device_id: str) -> IRDevice | None:
        return self._data.get(device_id)

    def get_all_devices(self) -> list[IRDevice]:
        return list(self._data.values())

    def add_device(self, device: IRDevice) -> None:
        self._data[device.id] = device
        self._rebuild_command_index()

    def update_device(self, device: IRDevice) -> None:
        self._data[device.id] = device
        self._rebuild_command_index()

    def remove_device(self, device_id: str) -> bool:
        if device_id in self._data:
            del self._data[device_id]
            self._rebuild_command_index()
            return True
        return False

    def reorder_devices(self, ordered_ids: list[str]) -> None:
        """Reorder the device list to match ``ordered_ids``.

        Persistence relies on dict insertion order, so the dict is
        rebuilt in the requested sequence (no schema change). The list
        must be exactly the current set of device ids -- no duplicates,
        unknown, or missing. The drag UI always sends the complete list,
        so any divergence is a stale client and is rejected loudly.
        Mirrors ``IRDevice.reorder_commands``.

        Raises :class:`ValueError` on mismatch and changes nothing.
        """
        if len(ordered_ids) != len(set(ordered_ids)):
            raise ValueError("Duplicate device ids in reorder list")
        current = set(self._data.keys())
        requested = set(ordered_ids)
        if requested != current:
            missing = current - requested
            unknown = requested - current
            details: list[str] = []
            if missing:
                details.append(f"missing {sorted(missing)}")
            if unknown:
                details.append(f"unknown {sorted(unknown)}")
            raise ValueError(
                "Reorder list does not match current devices: "
                + ", ".join(details)
            )
        self._data = {device_id: self._data[device_id] for device_id in ordered_ids}

    def get_devices_by_emitter(
        self, emitter_entity_id: str
    ) -> list[IRDevice]:
        return [
            d for d in self._data.values()
            if emitter_entity_id in d.emitter_entity_ids
        ]

    def get_devices_by_type(self, device_type: str) -> list[IRDevice]:
        return [
            d for d in self._data.values()
            if str(d.device_type) == str(device_type)
        ]

    # -----------------------------------------------------------------
    # Trigger CRUD
    # -----------------------------------------------------------------

    def get_trigger(self, trigger_id: str) -> IRTrigger | None:
        return self._triggers.get(trigger_id)

    def get_all_triggers(self) -> list[IRTrigger]:
        return list(self._triggers.values())

    def get_enabled_triggers(self) -> list[IRTrigger]:
        return [t for t in self._triggers.values() if t.enabled]

    def add_trigger(self, trigger: IRTrigger) -> None:
        if trigger.order is None:
            trigger.order = self._next_trigger_order()
        self._triggers[trigger.id] = trigger

    def update_trigger(self, trigger: IRTrigger) -> None:
        self._triggers[trigger.id] = trigger

    def remove_trigger(self, trigger_id: str) -> bool:
        trigger = self._triggers.pop(trigger_id, None)
        if trigger is None:
            return False
        # A typed Remote's mapping names its buttons by id (round 2a):
        # a deleted button takes its keys with it, so nothing points at
        # a trigger that is gone.
        remote = (
            self._trigger_remotes.get(trigger.trigger_remote_id)
            if trigger.trigger_remote_id is not None
            else None
        )
        if remote is not None:
            mapping = remote.entity_config.command_mapping
            for key in [k for k, v in mapping.items() if v == trigger_id]:
                del mapping[key]
        return True

    def _next_trigger_order(self) -> int:
        """Return the next ``order`` value for a newly created trigger.

        Appends to the end of the existing catalog, mirroring what
        ``order`` means for pre-existing triggers via the load-time
        backfill (list position).
        """
        existing = [
            t.order for t in self._triggers.values() if t.order is not None
        ]
        return (max(existing) + 1) if existing else 0

    def get_all_triggers_ordered(self) -> list[IRTrigger]:
        """Return triggers sorted by ``order`` (Trigger Remotes signpost 1).

        Every trigger has a non-None ``order`` by the time this can be
        called: the load-time backfill assigns one to every pre-existing
        trigger, and creation assigns one to every new one. The ``or 0``
        and id tiebreak are defense-in-depth for a trigger constructed
        directly (bypassing ``add_trigger``), not the expected path.
        """
        return sorted(
            self._triggers.values(),
            key=lambda t: (t.order if t.order is not None else 0, t.id),
        )

    def reorder_triggers(self, ordered_ids: list[str]) -> None:
        """Reorder triggers to match ``ordered_ids`` (Track B, item 7).

        Unlike ``reorder_devices`` (dict insertion order), ``IRTrigger``
        carries an explicit ``order`` int -- also read by the automation
        editor's device-trigger dropdown (Track A), so it must stay a
        real, comparable field rather than implicit position -- and
        reordering rewrites those values directly (0..N-1) instead of
        rebuilding a dict. Same validation contract as
        ``reorder_devices``/``IRDevice.reorder_commands``: the list must
        be exactly the current trigger id set, no dupes/missing/unknown.

        Raises :class:`ValueError` on mismatch and changes nothing.
        """
        if len(ordered_ids) != len(set(ordered_ids)):
            raise ValueError("Duplicate trigger ids in reorder list")
        current = set(self._triggers.keys())
        requested = set(ordered_ids)
        if requested != current:
            missing = current - requested
            unknown = requested - current
            details: list[str] = []
            if missing:
                details.append(f"missing {sorted(missing)}")
            if unknown:
                details.append(f"unknown {sorted(unknown)}")
            raise ValueError(
                "Reorder list does not match current triggers: "
                + ", ".join(details)
            )
        for index, trigger_id in enumerate(ordered_ids):
            self._triggers[trigger_id].order = index

    def get_trigger_drawer_name(self) -> str:
        """Return the HAIR Triggers drawer's current display name."""
        return self._trigger_drawer_name

    def set_trigger_drawer_name(self, name: str) -> None:
        """Rename the HAIR Triggers drawer (header rename-in-place)."""
        self._trigger_drawer_name = name

    # -----------------------------------------------------------------
    # Trigger remotes (Add Popups signpost 2, Track 1B)
    # -----------------------------------------------------------------

    def get_trigger_remote(self, remote_id: str) -> TriggerRemote | None:
        return self._trigger_remotes.get(remote_id)

    def get_all_trigger_remotes(self) -> list[TriggerRemote]:
        return list(self._trigger_remotes.values())

    def add_trigger_remote(self, remote: TriggerRemote) -> None:
        self._trigger_remotes[remote.id] = remote

    def update_trigger_remote(self, remote: TriggerRemote) -> None:
        self._trigger_remotes[remote.id] = remote

    def reorder_trigger_remotes(self, ordered_ids: list[str]) -> None:
        """Reorder the named Remotes to match ``ordered_ids``.

        The Remotes section of the Devices tab drags its cards into
        place. The order is the dict's insertion order, which is what
        ``_serialize`` writes and ``async_load`` reads back, so the dict
        is rebuilt in the requested sequence (no schema change), as
        ``reorder_devices`` does. A new Remote is added at the end, beside
        the "+" tile. The list must be exactly the current set of Remote
        ids: no duplicates, unknown or missing. The drag UI always sends
        the complete list, so any divergence is a stale client.

        Raises :class:`ValueError` on mismatch and changes nothing.
        """
        if len(ordered_ids) != len(set(ordered_ids)):
            raise ValueError("Duplicate remote ids in reorder list")
        current = set(self._trigger_remotes.keys())
        requested = set(ordered_ids)
        if requested != current:
            missing = current - requested
            unknown = requested - current
            details: list[str] = []
            if missing:
                details.append(f"missing {sorted(missing)}")
            if unknown:
                details.append(f"unknown {sorted(unknown)}")
            raise ValueError(
                "Reorder list does not match current remotes: "
                + ", ".join(details)
            )
        self._trigger_remotes = {
            remote_id: self._trigger_remotes[remote_id] for remote_id in ordered_ids
        }

    def remove_trigger_remote(self, remote_id: str) -> list[IRTrigger] | None:
        """Delete a named remote AND every trigger it owns.

        Delete-takes-its-triggers (Release A ruling). There is no
        drawer row to protect here -- the drawer is not stored as a
        TriggerRemote at all, so a caller can never pass its id in.
        Returns the removed triggers (not just their ids) so the
        caller can sync/remove their event entities and clean up any
        device-registry state, mirroring how ``remove_device`` callers
        need the removed device's own data, not just a bool.

        Returns ``None`` (not ``[]``) when ``remote_id`` does not
        exist, so callers can tell "not found" apart from "found but
        owned zero triggers" -- both are legitimate but distinct
        outcomes for a WS delete handler's error reporting.
        """
        if remote_id not in self._trigger_remotes:
            return None
        del self._trigger_remotes[remote_id]
        removed = [
            t for t in self._triggers.values() if t.trigger_remote_id == remote_id
        ]
        for trigger in removed:
            del self._triggers[trigger.id]
        return removed

    def get_triggers_for_remote(self, remote_id: str | None) -> list[IRTrigger]:
        """Return triggers owned by ``remote_id`` (None = the drawer).

        Ordered the same way ``get_all_triggers_ordered`` orders the
        drawer's own rows, so a named remote's device-trigger dropdown
        and (later) detail-view rows sort consistently with it.
        """
        return sorted(
            (
                t
                for t in self._triggers.values()
                if t.trigger_remote_id == remote_id
            ),
            key=lambda t: (t.order if t.order is not None else 0, t.id),
        )

    def get_trigger_by_fingerprint(
        self, fingerprint: str
    ) -> IRTrigger | None:
        """Find a trigger by signal fingerprint (first match).

        Retained for callers that only need existence. Prefer
        :meth:`get_triggers_by_fingerprint` where multiple scoped triggers per
        fingerprint are possible (v0.5.7).

        NOT byte_hash-aware: on a sub-threshold remote (Sony et al) every
        button shares one fingerprint, so this can return a sibling's
        trigger. No production caller today; for matching, use
        :meth:`get_triggers_for_signal`, which applies the full identity.
        """
        for t in self._triggers.values():
            if t.signal_fingerprint == fingerprint:
                return t
        return None

    def get_triggers_by_fingerprint(
        self, fingerprint: str
    ) -> list[IRTrigger]:
        """Return all triggers bound to a signal fingerprint.

        Multiple triggers per fingerprint are legal (v0.5.7 location-aware
        scoping): one signal can drive several triggers with different receiver
        scopes. Returns every match so callers can present or scope them all.

        NOT byte_hash-aware: on a sub-threshold remote (Sony et al) this
        returns every button's trigger, since they share one fingerprint. No
        production caller today; for matching, use
        :meth:`get_triggers_for_signal`, which applies the full identity.
        """
        return [
            t
            for t in self._triggers.values()
            if t.signal_fingerprint == fingerprint
        ]

    def set_waveform_refusal(
        self, refuses: Callable[[str, str], bool] | None
    ) -> None:
        """Wire in ``MatrixListener.refuses_waveform``.

        Set after construction because the listener takes this store in
        its own constructor.
        """
        self._waveform_refusal = refuses

    def _waveform_refused(self, trigger: IRTrigger, norm_fp: str) -> bool:
        """Does the trigger's climate Remote say this normalized value
        names none of its settings?"""
        if self._waveform_refusal is None or not trigger.trigger_remote_id:
            return False
        remote = self.get_trigger_remote(trigger.trigger_remote_id)
        if remote is None or not remote.climate_matrix:
            return False
        return self._waveform_refusal(remote.id, norm_fp)

    def get_triggers_for_signal(
        self,
        protocol: str | None,
        code: str | None,
        fingerprint: str,
        byte_hash: str | None = None,
        decoded_fingerprint: str | None = None,
        norm_fp: str | None = None,
        decode_covers: bool | None = None,
    ) -> list[IRTrigger]:
        """Find all enabled triggers matching a signal.

        Matching is the tiered identity rule (v0.5.8 unified identity,
        ``IRTrigger.matches_signal``): decoded > byte_hash > S/L
        fingerprint, highest shared tier decides. The protocol+code exact
        branch (legacy ESPHome-bridge captures) is kept as an additional
        way in, still gated by the byte-level rule so a sub-threshold
        sibling cannot ride in on a shared code representation.

        The old fingerprint-equality precondition is gone: a Sony capture
        whose S/L fingerprint flipped across the classification boundary
        still reaches its trigger via byte_hash. Legacy triggers (no hash,
        no decoded identity) keep matching on bare fingerprint, so
        pre-upgrade behavior is preserved for everything except the two
        failure classes this work fixes.

        THE LOWEST TIER (2026-08-18). A trigger whose bytes never came
        through a receiver does not match its own capture on any tier
        above: a wig-minted trigger holds the file's byte hash, and a
        real press hashes to something else on every press. Such a
        trigger gets one more chance, on the normalized fingerprint,
        and only when the capture decoded as nothing.

        Ambiguity is refused. If two file-sourced triggers carrying
        DIFFERENT codes both answer to the capture's normalized value,
        neither fires: one physical press must not run two automations
        written for two different buttons. A sub-threshold keypad is
        exactly that case, and the whole keypad drops together.

        A trigger on a climate Remote does not answer to the opening
        frame its settings share, nor to a value that settings with
        different codes share: neither says which setting was pressed.
        """
        from .identity import file_sourced_trigger, norm_fingerprint_of_code

        matches = []
        tolerant: list[IRTrigger] = []
        for t in self._triggers.values():
            if not t.enabled:
                continue
            exact_code = (
                t.protocol
                and t.code
                and protocol
                and code
                and t.protocol == protocol
                and t.code == code
            )
            if exact_code:
                # Same wire representation; still apply the byte-level rule
                # for consistency (a None-vs-None or equal-hash pair passes).
                if t.matches_byte_hash(byte_hash):
                    matches.append(t)
                continue
            if t.matches_signal(
                fingerprint, byte_hash, decoded_fingerprint, decode_covers
            ):
                matches.append(t)
                continue
            if (
                norm_fp
                and not decoded_fingerprint
                and t.code
                and norm_fingerprint_of_code(t.code) == norm_fp
                and file_sourced_trigger(t, self)
            ):
                tolerant.append(t)
        if tolerant:
            tolerant = [
                t for t in tolerant if not self._waveform_refused(t, norm_fp)
            ]
        if len({t.code for t in tolerant}) > 1:
            _LOGGER.debug(
                "Normalized fingerprint %s is claimed by %d file-sourced "
                "triggers carrying different codes; none of them match "
                "(one press must not fire two buttons' automations)",
                norm_fp, len(tolerant),
            )
        elif tolerant:
            _LOGGER.debug(
                "Capture matched %d file-sourced trigger(s) on the "
                "normalized tier: %s",
                len(tolerant), ", ".join(t.name for t in tolerant),
            )
            matches.extend(tolerant)
        return matches
