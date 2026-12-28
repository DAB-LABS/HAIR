"""Data models for the HAIR integration."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from .const import (
    AFTER_OFF_GAP_MS_DEFAULT,
    AFTER_OFF_GAP_MS_MAX,
    AFTER_OFF_GAP_MS_MIN,
    DEFAULT_CARRIER_FREQUENCY,
    DEFAULT_REPEAT_COUNT,
    MEDIUM_IR,
    MEDIUM_RF,
    RF_FREQUENCY_SOURCE_RECEIVER,
    RF_FREQUENCY_SOURCE_SIGNAL,
    RF_FREQUENCY_SOURCE_TUNED,
    RF_FREQUENCY_SOURCE_WINDOW,
    RF_GAP_ASSUMED,
    RF_GAP_FAMILY,
    RF_GAP_MEASURED,
    RF_PROTOCOL,
    TRIGGER_ALIAS_HISTORY_MAX,
    CommandCategory,
    CommandSource,
    DeviceType,
)
from .rf_band import band_key


def _new_id() -> str:
    return str(uuid4())


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# ---------------------------------------------------------------------------
# The downgrade guard (0.10.1 item 2)
# ---------------------------------------------------------------------------
#
# WHAT HAPPENED. Bisecting on the live store, a build from before Track M
# rewrote the trigger-remote store on every trigger fire and dropped
# climate_matrix and last_heard from every remote, because its own
# to_dict did not know them. Three matrix remotes came back as flat
# remotes on the release build and had to be repaired from backup. HACS
# lets a user redownload an older release in two clicks, so this is a
# path real installs take, not a bench artifact.
#
# THE GUARD. Every model keeps the keys its parser did not consume in
# ``_extra`` and writes them back LAST, so a newer field survives an
# older build's save untouched. It cannot repair a store already
# damaged, and it cannot help a field the older build actively rewrites
# -- what it does is stop the older build from being the reason the
# field disappeared.
#
# KNOWN KEYS ARE DECLARED, not derived. A frozenset per model, beside
# the class, listing what the parser consumes. Derivation would have to
# read from_dict at runtime, and the failure it would hide is exactly
# the one that matters: a field added later and forgotten here would
# start round-tripping through _extra as well as through its own
# attribute, and the two copies would drift. A test asserts every key
# to_dict writes is declared, which catches the forgetful case at the
# moment it is introduced.


def _carry_extra(obj: Any, data: dict[str, Any], known: frozenset[str]) -> Any:
    """Keep the keys this parser did not consume."""
    obj._extra = {k: v for k, v in data.items() if k not in known}
    return obj


def _with_extra(out: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Write unknown keys back, LAST and never over a known one.

    ``setdefault`` is the whole rule: a known field always wins, so a
    stale value that somehow reached _extra under a real field's name
    can never shadow the attribute the rest of HAIR reads.
    """
    for key, value in extra.items():
        out.setdefault(key, value)
    return out


# Each model declares its own ``_extra`` inline rather than sharing one
# descriptor: dataclass processing MUTATES the Field object it is handed
# (it writes name and type onto it), so a single instance reused across
# seven classes would have them fighting over it. Every one carries
# ``compare=False``, because two records differing only in keys neither
# build understands are the same record and every "did anything change"
# check in HAIR would otherwise start reporting changes it cannot
# describe, and ``repr=False`` to keep log lines readable.



def _add_export_code(
    payload: dict[str, Any], protocol: str | None, code: str | None
) -> None:
    """Attach the copyable form of ``code`` to a payload (GH #144).

    DERIVED, NEVER STORED, in the same shape ``sl_pattern`` uses below
    and for the same reason: it is a pure function of the code, it is
    recomputed on every write, and it is listed in the known-key sets
    so a copy that reached a store file comes back dropped rather than
    carried in ``_extra`` where it could outlive the code it described.

    The stored ``code`` beside it is untouched. That one is identity --
    fingerprints, byte hashes, claims and wig text all bind to it --
    and this is the form to put in front of a person who is going to
    select it and paste it somewhere else.

    Absent when there is nothing to say: a non-Pronto row, or a code
    that will not parse. Callers fall back to ``code``, which is what
    every surface showed before this existed.
    """
    if not code or (protocol or "").upper() != "PRONTO":
        return
    from .ir_command import pronto_for_export

    try:
        payload["code_export"] = pronto_for_export(code)
    except (ValueError, IndexError, TypeError):
        return


def _optional_int(value: Any) -> int | None:
    """An int, or None for a key that is absent or explicitly null.

    None is meaningful for ``send_spacing_ms``: it is the difference
    between an old row and a row somebody tuned, so it must survive a
    round trip rather than collapsing to a default.
    """
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_bool(value: Any) -> bool | None:
    """Read a stored tri-state flag without collapsing its third state.

    ``bool(None)`` is False, and for the coverage verdict that is the
    one answer that must not be invented: absent means not yet judged
    and is trusted, where False means judged and found wanting. A
    stored non-bool is treated as absent rather than coerced.
    """
    return value if isinstance(value, bool) else None


# ---------------------------------------------------------------------------
# Radio rows (RF hear, round 1)
# ---------------------------------------------------------------------------
#
# A row's medium is infrared unless it says otherwise, and only a radio
# row says anything: ``medium`` and the ``rf_*`` fields are written to a
# record only when the medium is radio, so every infrared record stays
# byte for byte what it was before radio existed (the ``send_spacing_ms``
# rule). A radio row carries ``protocol RF_RAW``, no ``code``, and its
# canonical frame in ``raw_timings``; ``frequency`` (the infrared
# carrier) keeps its default and nothing reads it for a radio row.
RF_ROW_FIELDS: tuple[str, ...] = (
    # The carrier to transmit on, in Hz, and where it came from
    # (signal, window or receiver; see rf_receive.py).
    "rf_frequency_hz",
    "rf_frequency_source",
    "rf_modulation",
    # The radio twin of byte_hash (rf_frames.frame_hash). The row's
    # byte_hash holds the same value, so the identity tiers read radio
    # rows without a second code path; this field says which it is.
    "rf_frame_hash",
    # Whole frames that agreed in the capture that minted the row.
    "rf_repeats_observed",
    # The inter-frame gap, and whether it was measured inside a capture
    # or assumed. Never the trailing value of a capture.
    "rf_frame_gap_us",
    "rf_frame_gap_source",
    "rf_header_shape",
    # The median short mark, in microseconds. In no key: kept so a scale
    # token can be added once receivers are compared.
    "rf_short_mark_us",
)
_RF_INT_FIELDS = frozenset({
    "rf_frequency_hz", "rf_repeats_observed", "rf_frame_gap_us",
    "rf_short_mark_us",
})
# Every key a radio row's record can carry. ``band`` is DERIVED: written
# by to_dict from the carrier for the panel, declared here so from_dict
# drops it rather than carrying a stale band in _extra.
_RF_KNOWN = frozenset({"medium", *RF_ROW_FIELDS, "band"})


# A grouped command's protocol (grouped-signals.md). It has no code of
# its own, and an older build that meets one refuses to send it ("unknown
# protocol") rather than sending something it does not understand.
GROUP_PROTOCOL = "GROUP"


def is_group(row: Any) -> bool:
    """Whether a command is a grouped command: steps, no code."""
    return (
        getattr(row, "steps", None) is not None
        or getattr(row, "protocol", None) == GROUP_PROTOCOL
    )


@dataclass
class GroupStep:
    """One step of a grouped command: another device's command.

    A REFERENCE, NOT A COPY. The step names a device and a command by
    id, so a rename or a code edit reaches every group using it, and a
    deleted command leaves a missing step rather than a frozen code.
    ``device_name`` and ``command_name`` are only what the step was,
    for showing a missing one; refreshed whenever the step resolves and
    never used to send.
    """

    device_id: str
    command_id: str
    # Pause before the next step, counted from the end of this step's
    # signal. Unused on the last step.
    delay_ms: int = 500
    device_name: str = ""
    command_name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "command_id": self.command_id,
            "delay_ms": self.delay_ms,
            "device_name": self.device_name,
            "command_name": self.command_name,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GroupStep:
        try:
            delay = int(data.get("delay_ms", 500))
        except (TypeError, ValueError):
            delay = 500
        return cls(
            device_id=str(data.get("device_id") or ""),
            command_id=str(data.get("command_id") or ""),
            delay_ms=delay,
            device_name=str(data.get("device_name") or ""),
            command_name=str(data.get("command_name") or ""),
        )


def is_rf(row: Any) -> bool:
    """Whether a row (command, signal, capture, trigger) is radio."""
    return getattr(row, "medium", MEDIUM_IR) == MEDIUM_RF


def band_mhz(frequency_hz: int | None) -> str | None:
    """The band a carrier reads as, in MHz to one decimal ("433.9").

    ``rf_band.band_key``, the same rule a radio wig row's identity uses
    (fix round 1, item 8): one handset's spread across receivers reads
    as one band, and Somfy's 433.42 MHz stays apart from 433.92.
    """
    if not frequency_hz:
        return None
    return band_key(frequency_hz)


def _rf_out(row: Any) -> dict[str, Any]:
    """A radio row's own keys for its record; nothing for infrared."""
    if not is_rf(row):
        return {}
    out: dict[str, Any] = {"medium": MEDIUM_RF}
    for name in RF_ROW_FIELDS:
        out[name] = getattr(row, name)
    out["band"] = band_mhz(row.rf_frequency_hz)
    return out


def _rf_in(data: dict[str, Any]) -> dict[str, Any]:
    """Constructor keywords for a radio record; nothing for infrared."""
    if data.get("medium") != MEDIUM_RF:
        return {}
    kwargs: dict[str, Any] = {"medium": MEDIUM_RF}
    for name in RF_ROW_FIELDS:
        value = data.get(name)
        if name in _RF_INT_FIELDS:
            kwargs[name] = _optional_int(value)
        else:
            kwargs[name] = value if isinstance(value, str) else None
    return kwargs


def copy_rf_fields(source: Any, target: Any) -> None:
    """Carry a row's medium and radio fields onto another row.

    The one place a copy door (assign, Make a Device, capture to
    command) moves them, so a field added later cannot be half-copied.
    """
    target.medium = getattr(source, "medium", MEDIUM_IR)
    for name in RF_ROW_FIELDS:
        setattr(target, name, getattr(source, name, None))


def rf_needs_press(row: Any) -> bool:
    """A radio row with no frame: it cannot send until its button is
    heard once (radio trigger fix). Infrared rows never need one."""
    return is_rf(row) and not getattr(row, "raw_timings", None)


def copy_rf_signal(source: Any, target: Any) -> None:
    """Carry a radio row's whole signal onto another row: its medium and
    radio fields, the frame, and the send count.

    The one place a trigger door or "Make a Device" moves them, so a
    trigger holds what a command would.

    The count follows the assign door's rule (``_apply_signal_provenance``):
    A RADIO COUNT OF 1 IS UNSET on a Sniffer row or a capture, because 1
    is the row's stored default, so such a source gives the count its
    press carried. A device command's or a trigger's count was chosen (or
    already seeded) and is kept as it is.
    """
    from .rf_learn import is_learned
    from .rf_send import seed_send_count

    copy_rf_fields(source, target)
    # A press a learned button names carries its learned identity along,
    # so whatever is made from it is still known as a code that is never
    # sent, with no catalog to ask.
    learned = getattr(source, "decoded_fingerprint", None)
    if is_learned(learned) and hasattr(target, "decoded_fingerprint"):
        target.decoded_fingerprint = learned
    frame = getattr(source, "raw_timings", None)
    target.raw_timings = [int(v) for v in frame] if frame else None
    count = getattr(source, "send_count", None)
    chosen = isinstance(source, IRCommand | IRTrigger)
    if not isinstance(count, int) or count < 1 or (count == 1 and not chosen):
        count = seed_send_count(getattr(source, "rf_repeats_observed", None))
    target.send_count = count


def fill_rf_command(source: Any, command: Any) -> None:
    """Give a radio command with no frame the signal it is missing,
    keeping what its user already set on it: a count above 1 and a
    carrier. A command "Make a Device" minted before the fix has
    neither, so it takes everything (radio trigger fix, review 5)."""
    count = command.send_count if (command.send_count or 1) > 1 else None
    carrier = (command.rf_frequency_hz, command.rf_frequency_source)
    copy_rf_signal(source, command)
    if count is not None:
        command.send_count = count
    if carrier[0]:
        command.rf_frequency_hz, command.rf_frequency_source = carrier


def _trigger_rf_out(trigger: Any) -> dict[str, Any]:
    """A radio trigger's own keys for its record; nothing for infrared."""
    if not is_rf(trigger):
        return {}
    return {
        **_rf_out(trigger),
        "raw_timings": list(trigger.raw_timings) if trigger.raw_timings else None,
        "send_count": trigger.send_count,
    }


def _trigger_rf_in(data: dict[str, Any]) -> dict[str, Any]:
    """Constructor keywords for a radio trigger's record."""
    kwargs = _rf_in(data)
    if not kwargs:
        return {"medium": MEDIUM_IR}
    frame = data.get("raw_timings")
    kwargs["raw_timings"] = (
        [int(v) for v in frame]
        if isinstance(frame, list) and frame and all(isinstance(v, int) for v in frame)
        else None
    )
    kwargs["send_count"] = _optional_int(data.get("send_count"))
    return kwargs


# How much a radio row's carrier can be trusted, by where it came from:
# the code's own measurement, then the window it was heard in or the
# receiver's own tuning (both the receiver confirming where it listens),
# then the receiver's declared range.
_RF_FREQUENCY_RANK = {
    RF_FREQUENCY_SOURCE_SIGNAL: 3,
    RF_FREQUENCY_SOURCE_WINDOW: 2,
    RF_FREQUENCY_SOURCE_TUNED: 2,
    RF_FREQUENCY_SOURCE_RECEIVER: 1,
}
# How much a radio row's gap can be trusted: measured inside a capture,
# then the encoder family's own, then assumed.
_RF_GAP_RANK = {
    RF_GAP_MEASURED: 3,
    RF_GAP_FAMILY: 2,
    RF_GAP_ASSUMED: 1,
}


def repair_assumed_gap(row: Any) -> bool:
    """Give a radio row with an assumed gap its family's, when a family
    reads its frame (GH #4). True when it changed.

    Only a row whose gap was assumed: a measured gap, and a gap a person
    set in the radio editor (which is stored as measured), are never
    touched, and a row no family reads keeps the assumed one.
    """
    if getattr(row, "medium", MEDIUM_RF) != MEDIUM_RF:
        return False
    if getattr(row, "rf_frame_gap_source", None) != RF_GAP_ASSUMED:
        return False
    frame = getattr(row, "raw_timings", None)
    if not frame:
        return False
    from .rf_frames import unmeasured_gap

    gap_us, gap_source = unmeasured_gap(list(frame))
    if gap_source != RF_GAP_FAMILY:
        return False
    row.rf_frame_gap_us = gap_us
    row.rf_frame_gap_source = gap_source
    return True


def upgrade_rf_fields(row: Any, capture: Any) -> bool:
    """Let a known radio row learn what a better receiver measured.

    The same button heard by two receivers is one row, so the row keeps
    the best each has told it: a gap measured inside a capture replaces
    the family's or an assumed one (a receiver that splits every frame
    into its own capture never sees the gap), the family's replaces an
    assumed one, and a carrier from a better source replaces a worse
    one. Never the other way, so the order the two receivers are heard
    in does not matter. Nothing here is part of any identity. True when
    anything changed.
    """
    changed = False
    mine = _RF_GAP_RANK.get(getattr(row, "rf_frame_gap_source", None) or "", 0)
    theirs = _RF_GAP_RANK.get(getattr(capture, "rf_frame_gap_source", None) or "", 0)
    if theirs > mine and getattr(capture, "rf_frame_gap_us", None):
        row.rf_frame_gap_us = capture.rf_frame_gap_us
        row.rf_frame_gap_source = capture.rf_frame_gap_source
        changed = True
    mine = _RF_FREQUENCY_RANK.get(getattr(row, "rf_frequency_source", None) or "", 0)
    theirs = _RF_FREQUENCY_RANK.get(getattr(capture, "rf_frequency_source", None) or "", 0)
    if theirs > mine and getattr(capture, "rf_frequency_hz", None):
        row.rf_frequency_hz = capture.rf_frequency_hz
        row.rf_frequency_source = capture.rf_frequency_source
        changed = True
    return changed


# Keys IRCommand.from_dict consumes (0.10.1 item 2). A key not in here
# rides through _extra untouched, which is exactly what an older build
# should do with a field it has never heard of.
_KNOWN_COMMAND = frozenset({
    "id", "name", "category", "source", "protocol", "code", "raw_timings",
    "frequency", "repeat_count", "send_count", "send_spacing_ms",
    "send_spacing_block_us",
    "byte_hash",
    "decoded_protocol", "decoded_address", "decoded_command",
    "decoded_fingerprint", "decoded_extras", "decode_covers",
    "tx_force_raw",
    "plucked_command_name", "matrix_cell", "sent_state", "comb_suspect",
    "comb_finding", "created_at",
    # A grouped command's steps (grouped-signals.md).
    "steps",
    # DERIVED, listed so from_dict drops it (GH #144). to_dict computes
    # the copyable form of the code on every write; a stale one riding
    # back in through _extra would describe a code this row no longer
    # holds.
    "code_export",
    # Radio rows (RF hear, round 1); ``band`` among them is derived.
    *_RF_KNOWN,
})


# EVERY FIELD A COPY CARRIES (GH #134 review 2). The roster is
# ``_KNOWN_COMMAND`` minus the things a copy must NOT reuse -- the id,
# which has to be fresh, and created_at, which belongs to the original
# -- and the test beside it holds that equality, so a field added to
# the record cannot be silently dropped by the copy.
#
# It was hand-listed before and had already drifted: plucked_command_name,
# matrix_cell, comb_suspect and comb_finding were on the record and not
# on the copy. That is the failure mode this closes.
#
# code_export is the third and a different kind (GH #144): it is on the
# record because from_dict must DROP it, but there is no attribute
# behind it to copy. The roster walks attributes, so a derived key has
# to leave here or the walk asks a command for something it does not
# have.
_CLONE_SKIPS = frozenset({"id", "created_at", "code_export", "band"})


def clone_command(
    command: IRCommand, *, keep_matrix_cell: bool = True
) -> IRCommand:
    """Copy one command onto a fresh id.

    A COPY, NOT A MINT. Nothing is derived here and nothing is judged:
    these are the same bytes with the same identity, so the decoded
    fields and the coverage verdict come across verbatim. Re-deriving
    would be a second place that could reach a different answer about
    bytes that never changed.

    ``keep_matrix_cell`` is False when the caller's matrix copy failed.
    A porthole row points AT a lattice cell, so a copy whose lattice
    did not come with it would be a window onto nothing -- and deleting
    such a row deletes a cell that is not there.
    """
    fresh = IRCommand(name=command.name)
    for key in _KNOWN_COMMAND - _CLONE_SKIPS:
        value = getattr(command, key)
        if isinstance(value, dict):
            value = dict(value)
        elif isinstance(value, list):
            # A grouped command's steps are records of their own: a copy
            # that shared them would edit the original's steps.
            value = [
                GroupStep.from_dict(item.to_dict())
                if isinstance(item, GroupStep) else item
                for item in value
            ]
        setattr(fresh, key, value)
    # A newer build's fields ride the copy too (0.10.1 item 2); dropping
    # them here would make duplicating a device the same quiet data loss
    # the downgrade was.
    fresh._extra = dict(command._extra)
    if not keep_matrix_cell:
        fresh.matrix_cell = None
    return fresh


@dataclass
class IRCommand:
    """A single IR command (learned or imported)."""

    id: str = field(default_factory=_new_id)
    name: str = ""
    category: CommandCategory = CommandCategory.CUSTOM
    source: CommandSource = CommandSource.CAPTURED
    protocol: str | None = None
    code: str | None = None
    raw_timings: list[int] | None = None
    frequency: int = DEFAULT_CARRIER_FREQUENCY
    repeat_count: int = DEFAULT_REPEAT_COUNT
    # Whole-frame send count: transmit the built signal this many times
    # (1 = once). Orthogonal to repeat_count (NEC dittos) -- this loops the
    # entire frame protocol-agnostically. Set at assign, edited in the command
    # editor. Defaults to 1 so existing commands send once exactly as before.
    send_count: int = 1
    # Start-to-start spacing between whole-frame repeats, in
    # milliseconds, or None for an OLD ROW. The field alone decides
    # which send path this row takes: None means the frame-per-call
    # loop it has always taken, a value means the repeats are built
    # into one timing list and go out in one call per capable emitter,
    # so the cadence is what the number says instead of what the
    # scheduler produced (GH #151). Written at mint, at an editor
    # save, and by a wig that carries one; never by a migration.
    send_spacing_ms: int | None = None
    # The planned block, in microseconds, that ``send_spacing_ms`` was
    # set against: recorded whenever a spacing is minted or saved, and
    # filled once at load for an older row that has a spacing but no
    # record. When the block the send path builds later differs (a
    # tier moving between rebuild and replay, a decoder arriving, the
    # raw pin, a ditto count), the send keeps the silence this record
    # implies instead of the number alone. None on a row that sends
    # once or has no spacing, and on an older row whose spacing already
    # leaves only the minimum gap (see ``send_plan.effective_spacing_ms``).
    send_spacing_block_us: int | None = None
    # Quantized byte hash carried over from the source signal on assign
    # (the v0.3.4 duplicate-guard tiebreaker). Optional; None for commands
    # created before 0.3.4 or from sources without a Pronto code.
    byte_hash: str | None = None
    # Decoded protocol identity (v0.4.0 Phase A). Populated when the
    # infrared-protocols library can read the signal as a known protocol
    # (NEC today). Lets the matcher key on the decoded fingerprint and the
    # TX path re-encode canonical timings. All None when undecodable or
    # for commands created before v0.4.0 (backfilled lazily on load).
    decoded_protocol: str | None = None
    decoded_address: int | None = None
    decoded_command: int | None = None
    decoded_fingerprint: str | None = None
    # Protocol state the decoded re-encode needs beyond the identity
    # triple (v0.6.0): RC-5/Marantz toggle, Sharp extension. Plain dict,
    # no schema; None for protocols without extras and for commands
    # stored before v0.6.0.
    decoded_extras: dict[str, int] | None = None
    # DOES THE DECODE EXPLAIN THE WHOLE SIGNAL? (GH #134)
    #
    # The frame-coverage verdict, computed once where the decode was
    # minted and carried with the bytes ever since. False means a
    # decoder found a valid-looking frame inside a signal it does not
    # actually describe -- the reported case was an air conditioner
    # state blob reading as KASEIKYO48 -- and the transmit path must
    # replay the stored bytes rather than re-encode from that identity.
    #
    # THREE STATES, AND THE THIRD IS NOT FALSE. None means not yet
    # computed, or computed and not answerable (an unregistered
    # protocol, an upstream decoder whose vote count this repo cannot
    # see). None is TRUSTED and is never
    # persisted, so a row that could not be judged today gets judged
    # the day the decoder that can judge it arrives.
    decode_covers: bool | None = None
    # Per-command opt-out: when True, TX replays the captured Pronto rather
    # than re-encoding from the decoded value. Default False, so a command
    # with decoded fields transmits canonical timings unless the user
    # explicitly pins it to the captured ones.
    #
    # NOT the same fact as ``decode_covers`` above and not to be merged
    # with it: this one is user intent, it is exported inside
    # ``signal_row_digest``, and the verdict must never be read off it
    # or written into it.
    tx_force_raw: bool = False
    # Source attribution carried from a plucked signal on assign-to-device
    # (Plucker, v0.5.0). The user-typed vendor command name; None for
    # commands not sourced from a pluck.
    plucked_command_name: str | None = None
    # A PORTHOLE TO A LATTICE CELL (v0.9.5). Present only on the
    # coordinate-named rows a matrix device grows for cells the comb
    # doubted: {"mode", "fan", "swing", "temp"}. Every action through
    # such a row acts on the lattice rather than on this record -- TEST
    # sends the cell, edit rewrites it, delete removes it -- so the row
    # is a view, not a second copy that could drift from the matrix
    # store behind it.
    matrix_cell: dict[str, Any] | None = None
    # THE STATE THIS ROW PUTS THE UNIT IN (0.10.1 item 7). Coordinates
    # only: {"mode", "fan", "swing", "temp"} for a lattice cell, or
    # {"power": "off" | "on"} for one of the matrix's power codes.
    # Stamped when a STATE row is minted from the card, and backfilled
    # at setup for rows minted before this field existed. None on every
    # ordinary command, and on a STATE row whose bytes no longer match
    # any cell in the device's current lattice -- an unmatched row
    # simply does not move the climate card.
    #
    # DELIBERATELY NOT ``matrix_cell`` above, which carries the same
    # four keys and a completely different meaning: that field marks a
    # PORTHOLE, a row that IS the lattice cell, so editing one rewrites
    # the cell and DELETING ONE DELETES THE CELL (ws_delete_command).
    # A saved STATE row is an ordinary stored command that happens to
    # carry a cell's bytes; deleting it must delete a command and
    # nothing else. Two fields because they are two facts.
    sent_state: dict[str, Any] | None = None
    # The comb doubted this row in the wig it was adopted from (v0.9.5).
    # Carried onto the device so the comb's receipt stops being
    # closet-only knowledge: the person can see what was doubted, test
    # exactly those, and attest them at export like any other row. It is
    # a note about where the code came from, not a verdict on it, so
    # nothing in HAIR treats it as a reason to refuse a send.
    comb_suspect: bool = False
    # WHICH finding flagged it: the comb's check class, e.g.
    # "duplicated-neighbour". The marker's tooltip says what the comb
    # actually found rather than a generic "suspect" -- the comb knows,
    # so the row should say (bench 2026-08-03).
    comb_finding: str | None = None
    # A GROUPED COMMAND (grouped-signals.md): other commands, from any
    # device, sent in order with a delay between them. Set only on a
    # grouped command, which has protocol GROUP_PROTOCOL and no code;
    # None on every other row, and never written for one. ``is_group``
    # is the one test.
    steps: list[GroupStep] | None = None
    created_at: str = field(default_factory=_now_iso)
    # Radio rows (RF hear, round 1): see RF_ROW_FIELDS. Infrared rows
    # leave every one of these at its default and never write them.
    medium: str = MEDIUM_IR
    rf_frequency_hz: int | None = None
    rf_frequency_source: str | None = None
    rf_modulation: str | None = None
    rf_frame_hash: str | None = None
    rf_repeats_observed: int | None = None
    rf_frame_gap_us: int | None = None
    rf_frame_gap_source: str | None = None
    rf_header_shape: str | None = None
    rf_short_mark_us: int | None = None
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        # A radio code's protocol makes it a radio row, as on a trigger.
        # Without this a command minted from a radio trigger came out
        # infrared with nothing to send, and its send failed in
        # infrared words (radio Remote "Make a Device", 2026-11-13).
        if self.protocol == RF_PROTOCOL:
            self.medium = MEDIUM_RF

    def to_dict(self) -> dict[str, Any]:
        d = _with_extra({
            "id": self.id,
            "name": self.name,
            "category": str(self.category),
            "source": str(self.source),
            "protocol": self.protocol,
            "code": self.code,
            "raw_timings": list(self.raw_timings) if self.raw_timings else None,
            "frequency": self.frequency,
            "repeat_count": self.repeat_count,
            "send_count": self.send_count,
            # Written only when set, so an old row's record stays
            # byte-identical to what it was before this field existed.
            **(
                {"send_spacing_ms": self.send_spacing_ms}
                if self.send_spacing_ms is not None else {}
            ),
            **(
                {"send_spacing_block_us": self.send_spacing_block_us}
                if self.send_spacing_block_us is not None else {}
            ),
            "byte_hash": self.byte_hash,
            "decoded_protocol": self.decoded_protocol,
            "decoded_address": self.decoded_address,
            "decoded_command": self.decoded_command,
            "decoded_fingerprint": self.decoded_fingerprint,
            "decoded_extras": dict(self.decoded_extras)
            if self.decoded_extras
            else None,
            "decode_covers": self.decode_covers,
            "tx_force_raw": self.tx_force_raw,
            "plucked_command_name": self.plucked_command_name,
            "matrix_cell": dict(self.matrix_cell)
            if self.matrix_cell else None,
            "sent_state": dict(self.sent_state)
            if self.sent_state else None,
            "comb_suspect": self.comb_suspect,
            "comb_finding": self.comb_finding,
            # Written only on a grouped command, so every other row's
            # record stays byte-identical to what it was.
            **(
                {"steps": [step.to_dict() for step in self.steps]}
                if self.steps is not None else {}
            ),
            "created_at": self.created_at,
            **_rf_out(self),
        }, self._extra)
        _add_export_code(d, self.protocol, self.code)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IRCommand:
        return _carry_extra(cls(
            id=data.get("id") or _new_id(),
            name=data.get("name", ""),
            category=CommandCategory(data.get("category", CommandCategory.CUSTOM)),
            source=CommandSource(data.get("source", CommandSource.CAPTURED)),
            protocol=data.get("protocol"),
            code=data.get("code"),
            raw_timings=data.get("raw_timings"),
            frequency=int(data.get("frequency", DEFAULT_CARRIER_FREQUENCY)),
            repeat_count=int(data.get("repeat_count", DEFAULT_REPEAT_COUNT)),
            send_count=int(data.get("send_count", 1)),
            send_spacing_ms=_optional_int(data.get("send_spacing_ms")),
            send_spacing_block_us=_optional_int(
                data.get("send_spacing_block_us")
            ),
            byte_hash=data.get("byte_hash"),
            decoded_protocol=data.get("decoded_protocol"),
            decoded_address=data.get("decoded_address"),
            decoded_command=data.get("decoded_command"),
            decoded_fingerprint=data.get("decoded_fingerprint"),
            decoded_extras=data.get("decoded_extras") or None,
            decode_covers=_optional_bool(data.get("decode_covers")),
            tx_force_raw=bool(data.get("tx_force_raw", False)),
            plucked_command_name=data.get("plucked_command_name"),
            matrix_cell=data.get("matrix_cell") or None,
            sent_state=data.get("sent_state") or None,
            comb_suspect=bool(data.get("comb_suspect", False)),
            comb_finding=data.get("comb_finding") or None,
            steps=(
                [GroupStep.from_dict(item) for item in data["steps"]
                 if isinstance(item, dict)]
                if isinstance(data.get("steps"), list) else None
            ),
            created_at=data.get("created_at") or _now_iso(),
            **_rf_in(data),
        ), data, _KNOWN_COMMAND)


@dataclass
class CommandTemplate:
    """Template for a suggested command during device setup."""

    name: str
    category: CommandCategory
    essential: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "category": str(self.category),
            "essential": self.essential,
        }


# Keys EntityConfig.from_dict consumes (0.10.1 item 2).
_KNOWN_ENTITY_CONFIG = frozenset({
    "platform", "command_mapping", "starred", "temperature_presets",
    "hvac_modes", "fan_modes", "swing_modes",
    "fan_speed_steps", "speed_cycle_includes_off", "speed_cycle_turn_on",
    "cover_device_class",
    "wake_with_on",
    "after_off", "after_off_command", "after_off_gap_ms", "power_retry_on", "power_retry_off",
})

# A cover's Home Assistant device class (GH #313), set on the Cover card
# of a screen's settings. The ones an infrared or radio cover is: Home
# Assistant also has damper, door and window, rare as either. Unset is
# shade, what every cover was before the setting existed.
COVER_DEVICE_CLASSES: tuple[str, ...] = (
    "awning",
    "blind",
    "curtain",
    "shade",
    "shutter",
    "garage",
    "gate",
)
COVER_DEVICE_CLASS_DEFAULT = "shade"

# Fan speed cycle (GH Discussion #201): a fan whose one speed button
# steps 1, 2, 3, back to 1. ``fan_speed_steps`` is the number of speeds
# (the name agreed in GH #46, so the step counts there reuse it). Two to
# ten: a one-speed fan is just on and off, and ten is HAIR's speed cap.
FAN_SPEED_STEPS_MIN = 2
FAN_SPEED_STEPS_MAX = 10
# Where a cycle without off lands when the fan is turned on.
SPEED_CYCLE_TURN_ON_RESUME = "resume"
SPEED_CYCLE_TURN_ON_SPEED_1 = "speed_1"
SPEED_CYCLE_TURN_ON_CHOICES = (
    SPEED_CYCLE_TURN_ON_RESUME,
    SPEED_CYCLE_TURN_ON_SPEED_1,
)


def valid_after_off_gap_ms(value: Any) -> bool:
    """A stored after-off gap this build can use: whole milliseconds in
    ``AFTER_OFF_GAP_MS_MIN`` to ``AFTER_OFF_GAP_MS_MAX``."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and AFTER_OFF_GAP_MS_MIN <= value <= AFTER_OFF_GAP_MS_MAX
    )


def valid_fan_speed_steps(value: Any) -> bool:
    """A usable number of speeds: an int (not a bool) in range."""
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and FAN_SPEED_STEPS_MIN <= value <= FAN_SPEED_STEPS_MAX
    )


@dataclass
class EntityConfig:
    """Configuration for the HA entity created from an IR device."""

    platform: str = "remote"
    command_mapping: dict[str, str] = field(default_factory=dict)
    temperature_presets: list[int] | None = None
    hvac_modes: list[str] | None = None
    fan_modes: list[str] | None = None
    swing_modes: list[str] | None = None
    # Climate presets: the star (climate-presets-star.md). Command
    # NAMES a user starred on an AC device, in click order; the
    # climate entity turns them into Home Assistant preset_modes.
    #
    # NOT a command_mapping key, deliberately: ws_update_mapping
    # enforces one mapping key per command (it clears every key
    # pointing at the command before setting a new one), and a flat
    # "Cool" command is commonly mapped to mode_cool AND wants to be
    # starrable. A separate list is the only shape where both can be
    # true at once.
    #
    # Names, not ids, because that is how every other mapping on this
    # dataclass refers to commands, and the rename cascade in
    # device_manager.async_update_command already exists for names.
    # Absent in stored JSON reads as empty; empty means the entity
    # never advertises PRESET_MODE at all.
    starred: list[str] = field(default_factory=list)
    # Fan speed cycle (GH Discussion #201), set in the device editor:
    # the number of speeds the cycle steps through, whether off is one
    # of its positions, and, when it is not, where turning the fan on
    # lands. Written to the record only when set, so a device that
    # never uses them stores exactly what it stored before.
    fan_speed_steps: int | None = None
    speed_cycle_includes_off: bool = False
    speed_cycle_turn_on: str = SPEED_CYCLE_TURN_ON_RESUME
    # A screen's cover device class (``COVER_DEVICE_CLASSES``), written
    # only when set: None reads as shade.
    cover_device_class: str | None = None
    # A matrix AC whose file has its own "on" code (GH #323): from off,
    # a mode change sends that code first, then the state, the way the
    # file's own home (SmartIR) does. On unless the user unticks it, so
    # an existing device gets the fix; stored only when off.
    wake_with_on: bool = True
    # The after-off command: a unit that asks to confirm before it turns
    # off gets a second command after Off, ``after_off_gap_ms`` after the
    # first send's air (``after_off.async_after_off``). The command is a
    # NAME, as every other mapping here; None sends what the device sends
    # for Off, so a remap or a toggle follows without touching this.
    # Each is stored only when set.
    power_retry_on: bool = False
    power_retry_off: bool = False
    after_off: bool = False
    after_off_command: str | None = None
    after_off_gap_ms: int = AFTER_OFF_GAP_MS_DEFAULT
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "platform": self.platform,
            "command_mapping": dict(self.command_mapping),
            "starred": list(self.starred),
            "temperature_presets": list(self.temperature_presets)
            if self.temperature_presets
            else None,
            "hvac_modes": list(self.hvac_modes) if self.hvac_modes else None,
            "fan_modes": list(self.fan_modes) if self.fan_modes else None,
            "swing_modes": list(self.swing_modes) if self.swing_modes else None,
        }
        if self.fan_speed_steps is not None:
            out["fan_speed_steps"] = self.fan_speed_steps
        if self.speed_cycle_includes_off:
            out["speed_cycle_includes_off"] = True
        if self.speed_cycle_turn_on != SPEED_CYCLE_TURN_ON_RESUME:
            out["speed_cycle_turn_on"] = self.speed_cycle_turn_on
        if self.cover_device_class is not None:
            out["cover_device_class"] = self.cover_device_class
        if not self.wake_with_on:
            out["wake_with_on"] = False
        if self.power_retry_on:
            out["power_retry_on"] = True
        if self.power_retry_off:
            out["power_retry_off"] = True
        if self.after_off:
            out["after_off"] = True
        if self.after_off_command is not None:
            out["after_off_command"] = self.after_off_command
        if self.after_off_gap_ms != AFTER_OFF_GAP_MS_DEFAULT:
            out["after_off_gap_ms"] = self.after_off_gap_ms
        return _with_extra(out, self._extra)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EntityConfig:
        return _carry_extra(cls(
            platform=data.get("platform", "remote"),
            command_mapping=dict(data.get("command_mapping") or {}),
            starred=list(data.get("starred") or []),
            temperature_presets=data.get("temperature_presets"),
            hvac_modes=data.get("hvac_modes"),
            fan_modes=data.get("fan_modes"),
            swing_modes=data.get("swing_modes"),
            # Tolerant: a value this build cannot use reads as unset
            # rather than raising, the same as the restore paths.
            fan_speed_steps=data.get("fan_speed_steps")
            if valid_fan_speed_steps(data.get("fan_speed_steps"))
            else None,
            speed_cycle_includes_off=data.get("speed_cycle_includes_off")
            is True,
            speed_cycle_turn_on=data.get("speed_cycle_turn_on")
            if data.get("speed_cycle_turn_on") in SPEED_CYCLE_TURN_ON_CHOICES
            else SPEED_CYCLE_TURN_ON_RESUME,
            cover_device_class=data.get("cover_device_class")
            if data.get("cover_device_class") in COVER_DEVICE_CLASSES
            else None,
            wake_with_on=data.get("wake_with_on") is not False,
            power_retry_on=data.get("power_retry_on") is True,
            power_retry_off=data.get("power_retry_off") is True,
            after_off=data.get("after_off") is True,
            after_off_command=data.get("after_off_command")
            if isinstance(data.get("after_off_command"), str)
            and data.get("after_off_command")
            else None,
            after_off_gap_ms=data.get("after_off_gap_ms")
            if valid_after_off_gap_ms(data.get("after_off_gap_ms"))
            else AFTER_OFF_GAP_MS_DEFAULT,
        ), data, _KNOWN_ENTITY_CONFIG)


# The entities a Device can read its on/off state from directly, by
# their state rather than a wattage (power_monitor.py has the verdict).
ON_OFF_DOMAINS: tuple[str, ...] = (
    "binary_sensor",
    "switch",
    "input_boolean",
    "device_tracker",
    "media_player",
    "remote",
    "light",
    "fan",
    "humidifier",
)


def is_on_off_entity(entity_id: str | None) -> bool:
    """Is this entity an on/off source rather than a power sensor?"""
    if not entity_id or "." not in entity_id:
        return False
    return entity_id.split(".", 1)[0] in ON_OFF_DOMAINS


# The settle window's defaults and ceilings, in seconds (0.17.2). A
# default is a ceiling on the wait, not the wait: the monitor ends a
# window early as soon as the source agrees with the send. A power
# plug reports within seconds; a presence or network sensor can take
# minutes to notice a device switched off, so an on/off source may wait
# longer, and by default does: at the end of its window an on/off
# source that still disagrees wins (power_monitor.py), so the window
# must outlast the source's lag. 180 s is Home Assistant's default
# consider_home for a router tracker.
DEFAULT_POWER_SETTLE_S = 20.0
DEFAULT_ON_OFF_SETTLE_S = 180.0
MAX_POWER_SETTLE_S = 120.0
MAX_ON_OFF_SETTLE_S = 600.0


def default_power_settle_s(sensor_entity_id: str | None) -> float:
    """The settle time a Device or Remote with this state source gets
    while it has no value of its own."""
    if is_on_off_entity(sensor_entity_id):
        return DEFAULT_ON_OFF_SETTLE_S
    return DEFAULT_POWER_SETTLE_S


def max_power_settle_s(sensor_entity_id: str | None) -> float:
    """The longest settle time a Device with this state source accepts."""
    if is_on_off_entity(sensor_entity_id):
        return MAX_ON_OFF_SETTLE_S
    return MAX_POWER_SETTLE_S


def _settle_or_none(value: Any, sensor_entity_id: str | None) -> float | None:
    """A stored settle value, or None for absent or unreadable.

    A hand-edited or damaged record falls back to the default rather
    than to 0: reading garbage as 0 would quietly turn the window off.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= value <= max_power_settle_s(sensor_entity_id):
        return None
    return float(value)


def power_settle_seconds(device: IRDevice | TriggerRemote) -> float:
    """The settle window a Device gets after a send, or a typed Remote
    after a heard power press, in seconds.

    The one place a stored None becomes the default, which depends on
    the source (``default_power_settle_s``). 0 means none.
    """
    if device.power_settle_s is None:
        return default_power_settle_s(device.power_sensor_entity_id)
    return float(device.power_settle_s)


# Keys IRDevice.from_dict consumes (0.10.1 item 2).
_RETIRED_DEVICE_KEYS = ("capture_device_id", "capture_provider_type")

_KNOWN_DEVICE = frozenset({
    "id", "name", "device_type", "manufacturer", "model",
    "emitter_entity_ids", "power_sensor_entity_id", "power_off_below_w",
    "power_on_above_w", "power_settle_s", "temperature_sensor_entity_id",
    "humidity_sensor_entity_id", "commands", "entity_config", "database_id",
    "climate_matrix", "source_wig_id", "source_file", "source_remote_id",
    "origin", "created_at", "updated_at", "tangle_attestations",
    "press_counters", "power_toggles",
    # RETIRED, consumed so they are dropped: the Learn dialog's capture
    # hardware fields (windowed receivers round 3, owner ruling
    # 2026-10-18). Listed here rather than deleted so a stored device
    # that still carries them loads, and the next save leaves them out
    # instead of carrying them forever as unknown keys.
    *_RETIRED_DEVICE_KEYS,
})


def _press_counters(raw: Any) -> dict[str, int]:
    """Read ``press_counters``, keeping only well-formed entries."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in raw.items():
        if isinstance(key, str) and isinstance(value, int) and not isinstance(value, bool):
            out[key] = value & 0x3
    return out


@dataclass
class IRDevice:
    """An IR-controlled device managed by HAIR."""

    id: str = field(default_factory=_new_id)
    name: str = ""
    device_type: DeviceType = DeviceType.OTHER
    manufacturer: str | None = None
    model: str | None = None
    emitter_entity_ids: list[str] = field(default_factory=list)
    # Power monitoring (Device Settings, 0.9.8). Install wiring, like
    # emitter_entity_ids -- which smart plug feeds this device, not
    # wig content. power_sensor_entity_id is a ``sensor.`` entity with
    # device_class power, whose thresholds are watts, or an on/off
    # entity (ON_OFF_DOMAINS), which has none. All three None (the
    # default) means no power monitoring configured.
    power_sensor_entity_id: str | None = None
    power_off_below_w: float | None = None
    power_on_above_w: float | None = None
    # Seconds after a HAIR send during which the power sensor cannot
    # overrule the entity (the settle window, 0.17.2). None is the
    # default, read as ``default_power_settle_s`` for the source, and
    # is what every device stored before this field existed carries:
    # those are the devices
    # that flickered, so they get the window without a store rewrite.
    # 0 is the opt-out and means no window at all. Never read None as
    # 0; use ``power_settle_seconds`` below.
    power_settle_s: float | None = None
    # Climate room sensors (climate-sensors.md, riding 0.9.8). Same
    # install-wiring status as power_sensor_entity_id above -- which
    # thermometer/hygrometer feeds this device's thermostat card, not
    # wig content. Each is a ``sensor.`` entity (device_class
    # temperature / humidity respectively); display only, no
    # thresholds, no coupling between the two -- either can be set or
    # cleared independently of the other. Both None (the default)
    # means no room sensors configured. Only meaningful on matrix
    # devices (climate_matrix True), but not validated against that
    # here -- the WS layer and the dialog gate on device type/matrix,
    # this field just holds whatever was last saved.
    temperature_sensor_entity_id: str | None = None
    humidity_sensor_entity_id: str | None = None
    #: The KEEP outcome of the fix flow: findings a person looked at,
    #: tested on their own hardware, and vouched for as working anyway.
    #:
    #: Device-side rather than in the wig, because it is a statement
    #: about THIS installation's hardware and not about the file. Each
    #: record is keyed by the target's bytes and the map version that
    #: doubted them, so it expires STRUCTURALLY: change either and the
    #: key stops matching, the attestation stops applying, and the
    #: finding is open again. Nothing schedules that and nothing has to.
    tangle_attestations: list[dict[str, Any]] = field(default_factory=list)
    commands: list[IRCommand] = field(default_factory=list)
    entity_config: EntityConfig = field(default_factory=EntityConfig)
    database_id: str | None = None
    # Climate state matrix marker (Cold Cuts, v0.8.8). True = this
    # device's climate entity runs in matrix mode off a
    # ``hair/matrices/<device_id>.matrix.json`` file. A boolean, not a
    # path or an embedded blob: the reference is implicit (the file is
    # named by this device's id) and the matrix stays OUT of the
    # devices JSON, which storage.py rewrites wholesale on every
    # update (census worst case 7.9 MB; addendum 2.3).
    climate_matrix: bool = False
    # THE POWER BUTTON TOGGLES (toggle power piece 2, GH #183). A
    # matrix device whose file's power code is the handset's one Power
    # button: it turns the unit on when off and off when on, and the
    # frame carries a full state besides. HAIR then sends it only to
    # change the power it believes the unit has, and turns the unit on
    # with that code followed by the wanted cell. Install knowledge set
    # in Device Settings, like the power sensor, not wig content: no
    # file says it today. False (the default, and every device stored
    # before this field) is the absolute off code HAIR has always sent.
    power_toggles: bool = False
    # WHERE THIS DEVICE CAME FROM (v0.9.5 Fitting Room). Set at adopt
    # and never by hand.
    #
    # ``source_wig_id`` is the wig's UUID, and its PRESENCE is the
    # "this is an existing wig" tag -- there is no separate flag,
    # because a second field could disagree with the first. It is what
    # SAVE TO CLOSET reads to decide between offering UPDATE and
    # offering CREATE, and what the shop routes a resulting PR by.
    #
    # ``source_file`` is the seed filename for a device built from a
    # converted foreign file. That is a CREATE with provenance, not an
    # update: nothing in the closet owns the result yet.
    #
    # Both None for a device built from scratch by sniffing or
    # clipping. Local renames and send-count tweaks never touch either.
    source_wig_id: str | None = None
    source_file: str | None = None
    # WHERE THIS DEVICE CAME FROM, mirror-door half (signpost 3, Track
    # 3.5, owner-directed 2026-08-15). The device-side twin of
    # TriggerRemote.source_device_id: set only by
    # ws_trigger_remote_make_device to the source Remote's id, so the
    # Track 3.5 pin prompt can offer to pin the new device straight
    # back to it -- a mirror-door mint's source IS its counterpart by
    # construction. Mutually exclusive with source_wig_id in practice
    # (a device is adopted from a wig OR minted from a remote's
    # triggers, never both); nothing enforces that here, same as
    # source_wig_id/source_file's own unenforced exclusivity above.
    source_remote_id: str | None = None
    # Creation-door provenance (Add Popups signpost 2, 2026-08-10
    # provenance ruling): "manual" | "closet" | "device" | "remote",
    # taken from whichever tab of the add dialog created this device.
    # Distinct from source_wig_id/source_file above -- those answer
    # "which wig, if any, backs this device" for the closet's own
    # update-vs-create routing; this answers "which door was clicked"
    # and exists for every device regardless of wig linkage. None for
    # devices created before this field existed; not backfilled, per
    # the ruling ("no chip renders yet -- the field is the point").
    origin: str | None = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    # PER-PRESS STATE THAT BELONGS TO THE DEVICE, not to a command
    # (GH #33). ``"DYSON:<address>"`` -> the last rolling counter the fan
    # is known to have accepted from that address; ``dyson_counter`` has
    # the rule. Absent on every device until its first Dyson press after
    # 1.1.1. An older HAIR keeps the key through its own saves (0.10.1
    # item 2) and goes on using the command rows' counters.
    press_counters: dict[str, int] = field(default_factory=dict)
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def get_command(self, command_id: str) -> IRCommand | None:
        for command in self.commands:
            if command.id == command_id:
                return command
        return None

    def get_command_by_name(self, name: str) -> IRCommand | None:
        target = name.casefold()
        for command in self.commands:
            if command.name.casefold() == target:
                return command
        return None

    def add_command(
        self, command: IRCommand, *, placement: str = "append"
    ) -> None:
        """Add a command, or replace the one that already owns its name.

        ``placement`` is ``"append"`` for everything that builds a
        device from a source whose order means something -- device
        creation, adopt, imports, the bulk copies -- so a file's own
        command order is the order it keeps.

        The panel's own mint passes ``"top"`` (owner ruling
        2026-08-29): a command the person just made appears where they
        are looking, at the head of the list, rather than at the
        bottom of a long one. A name collision still replaces in
        place, whichever placement was asked for -- that is a rename,
        not a mint, and moving it would shuffle the list under
        someone who only edited a name.
        """
        existing = self.get_command_by_name(command.name)
        if existing is not None:
            self.replace_command(existing.id, command)
        elif placement == "top":
            self.commands.insert(0, command)
        else:
            self.commands.append(command)
        self.updated_at = _now_iso()

    def remove_command(self, command_id: str) -> bool:
        for index, command in enumerate(self.commands):
            if command.id == command_id:
                del self.commands[index]
                self.updated_at = _now_iso()
                return True
        return False

    def replace_command(self, command_id: str, new_command: IRCommand) -> bool:
        for index, command in enumerate(self.commands):
            if command.id == command_id:
                new_command.id = command.id
                self.commands[index] = new_command
                self.updated_at = _now_iso()
                return True
        return False

    def clone(self, new_name: str, *, keep_matrix_cell: bool = True
              ) -> IRDevice:
        """Return a deep copy of this device with a new id and name.

        Every ``IRCommand`` on the clone gets a fresh id but otherwise
        mirrors the source command (protocol, code, raw_timings, category,
        etc). The ``entity_config`` mapping is deep-copied so action
        bindings come along. Emitter assignments and the capture device
        are copied as-is -- the user almost always re-points the clone
        to a different emitter, but copying lets them verify the clone
        works first before reassigning.

        Triggers are NOT cloned. They live in the trigger store, reference
        specific command ids, and auto-duplicating them would create
        duplicate event entities firing on the same physical button.
        """
        cloned_commands = [
            clone_command(cmd, keep_matrix_cell=keep_matrix_cell)
            for cmd in self.commands
        ]
        cloned_entity_config = EntityConfig(
            platform=self.entity_config.platform,
            command_mapping=dict(self.entity_config.command_mapping),
            # The clone's commands keep their names, so the starred
            # names still point at real commands on the copy.
            starred=list(self.entity_config.starred),
            temperature_presets=(
                list(self.entity_config.temperature_presets)
                if self.entity_config.temperature_presets
                else None
            ),
            hvac_modes=(
                list(self.entity_config.hvac_modes)
                if self.entity_config.hvac_modes
                else None
            ),
            fan_modes=(
                list(self.entity_config.fan_modes)
                if self.entity_config.fan_modes
                else None
            ),
            swing_modes=(
                list(self.entity_config.swing_modes)
                if self.entity_config.swing_modes
                else None
            ),
            _extra=dict(self.entity_config._extra),
        )
        clone = IRDevice(
            name=new_name,
            device_type=self.device_type,
            manufacturer=self.manufacturer,
            model=self.model,
            emitter_entity_ids=list(self.emitter_entity_ids),
            # Install wiring copies as-is, same as emitter_entity_ids --
            # see the field comment above.
            power_sensor_entity_id=self.power_sensor_entity_id,
            power_off_below_w=self.power_off_below_w,
            power_on_above_w=self.power_on_above_w,
            power_settle_s=self.power_settle_s,
            temperature_sensor_entity_id=self.temperature_sensor_entity_id,
            humidity_sensor_entity_id=self.humidity_sensor_entity_id,
            commands=cloned_commands,
            entity_config=cloned_entity_config,
            database_id=self.database_id,
            # The flag rides; the matrix FILE is copied by the
            # duplicate path (device_manager/WS) via copy_matrix,
            # since a dataclass copy cannot touch disk.
            climate_matrix=self.climate_matrix,
            # What the power button does is a fact about the unit, so
            # it rides with the lattice.
            power_toggles=self.power_toggles,
            # The rolling counters ride with the emitters: until the
            # clone is re-pointed it sends to the same fan, which still
            # remembers the last counter it accepted.
            press_counters=dict(self.press_counters),
            # Whatever a newer build knew and this one does not
            # (0.10.1 item 2).
            _extra=dict(self._extra),
        )
        # A grouped command's steps that pointed at this device's own
        # commands point at the copies; steps on other devices stay.
        copies = {
            old.id: new.id
            for old, new in zip(self.commands, cloned_commands, strict=True)
        }
        for command in cloned_commands:
            for step in command.steps or ():
                if step.device_id == self.id and step.command_id in copies:
                    step.device_id = clone.id
                    step.command_id = copies[step.command_id]
                    step.device_name = new_name
        return clone

    def reorder_commands(self, command_ids: list[str]) -> None:
        """Reorder ``self.commands`` to match the given ID list.

        The provided list must contain exactly the set of IDs currently
        held by this device -- no duplicates, no unknown IDs, no missing
        IDs. This is intentional: callers (the drag-to-reorder UI) always
        send the complete list, so any divergence indicates a bug or a
        stale client that should be rejected loudly rather than silently
        accepted.

        Raises :class:`ValueError` on any of those mismatches and leaves
        ``self.commands`` untouched.
        """
        if len(command_ids) != len(set(command_ids)):
            raise ValueError("Duplicate command IDs in reorder list")
        current_ids = {c.id for c in self.commands}
        requested_ids = set(command_ids)
        if requested_ids != current_ids:
            missing = current_ids - requested_ids
            unknown = requested_ids - current_ids
            details: list[str] = []
            if missing:
                details.append(f"missing {sorted(missing)}")
            if unknown:
                details.append(f"unknown {sorted(unknown)}")
            raise ValueError(
                "Reorder list does not match current commands: "
                + ", ".join(details)
            )

        by_id = {c.id: c for c in self.commands}
        self.commands = [by_id[cid] for cid in command_ids]
        self.updated_at = _now_iso()

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "device_type": str(self.device_type),
            "manufacturer": self.manufacturer,
            "model": self.model,
            "emitter_entity_ids": list(self.emitter_entity_ids),
            "power_sensor_entity_id": self.power_sensor_entity_id,
            "power_off_below_w": self.power_off_below_w,
            "power_on_above_w": self.power_on_above_w,
            "temperature_sensor_entity_id": self.temperature_sensor_entity_id,
            "humidity_sensor_entity_id": self.humidity_sensor_entity_id,
            "tangle_attestations": [dict(a) for a in self.tangle_attestations],
            "commands": [c.to_dict() for c in self.commands],
            "entity_config": self.entity_config.to_dict(),
            "database_id": self.database_id,
            "climate_matrix": self.climate_matrix,
            "source_wig_id": self.source_wig_id,
            "source_file": self.source_file,
            "source_remote_id": self.source_remote_id,
            "origin": self.origin,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        # Written only once someone has set it. A device that never had
        # the field keeps a record without the key, so the default stays
        # a default (a later change to it reaches those devices too)
        # rather than being frozen into every record at the next save.
        if self.power_settle_s is not None:
            data["power_settle_s"] = self.power_settle_s
        # Written only when set, for the same reason: an older build
        # keeps it through its own saves (0.10.1 item 2).
        if self.power_toggles:
            data["power_toggles"] = True
        # Written only once a press has set one, for the same reason.
        if self.press_counters:
            data["press_counters"] = dict(self.press_counters)
        return _with_extra(data, self._extra)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IRDevice:
        # Migrate legacy device types to media_player.
        _LEGACY_MEDIA_TYPES = {"tv", "soundbar", "projector"}
        raw_type = data.get("device_type", DeviceType.OTHER)
        if raw_type in _LEGACY_MEDIA_TYPES:
            raw_type = "media_player"

        return _carry_extra(cls(
            id=data.get("id") or _new_id(),
            name=data.get("name", ""),
            device_type=DeviceType(raw_type),
            manufacturer=data.get("manufacturer"),
            model=data.get("model"),
            emitter_entity_ids=list(data.get("emitter_entity_ids") or []),
            # Absent on every device made before this field existed;
            # resolves to "no power monitoring configured".
            power_sensor_entity_id=data.get("power_sensor_entity_id") or None,
            power_off_below_w=data.get("power_off_below_w"),
            power_on_above_w=data.get("power_on_above_w"),
            # Absent on every device made before the settle window
            # (0.17.2): stays None, which reads as the default.
            power_settle_s=_settle_or_none(
                data.get("power_settle_s"),
                data.get("power_sensor_entity_id") or None,
            ),
            # Absent on every device made before this field existed
            # (and on every non-matrix device); resolves to "no room
            # sensor configured", same as the power sensor above.
            temperature_sensor_entity_id=(
                data.get("temperature_sensor_entity_id") or None
            ),
            humidity_sensor_entity_id=(
                data.get("humidity_sensor_entity_id") or None
            ),
            # Absent on every device made before the fix flow existed,
            # which reads correctly as "nobody has vouched for anything".
            tangle_attestations=[
                a for a in (data.get("tangle_attestations") or [])
                if isinstance(a, dict)
            ],
            commands=[
                IRCommand.from_dict(c) for c in (data.get("commands") or [])
            ],
            entity_config=EntityConfig.from_dict(data.get("entity_config") or {}),
            database_id=data.get("database_id"),
            # Absent (pre-0.8.8 record) resolves to False = preset mode.
            climate_matrix=bool(data.get("climate_matrix", False)),
            # Absent on every device made before toggle power piece 2:
            # the absolute off code, as before.
            power_toggles=data.get("power_toggles") is True,
            # Absent on every device made before v0.9.5, which reads
            # correctly as "built from scratch here".
            source_wig_id=data.get("source_wig_id") or None,
            source_file=data.get("source_file") or None,
            # Absent on every device made before Track 3.5 (signpost 3);
            # resolves correctly as "not minted from a remote".
            source_remote_id=data.get("source_remote_id") or None,
            # Absent on every device made before Add Popups signpost 2;
            # not backfilled, per the provenance ruling.
            origin=data.get("origin") or None,
            created_at=data.get("created_at") or _now_iso(),
            updated_at=data.get("updated_at") or _now_iso(),
            press_counters=_press_counters(data.get("press_counters")),
        ), data, _KNOWN_DEVICE)


# Keys IRTrigger.from_dict consumes (0.10.1 item 2).
_KNOWN_TRIGGER = frozenset({
    "id", "name", "signal_fingerprint", "protocol", "code", "min_hits",
    "enabled", "source_device_id", "source_command_id", "created_at",
    "updated_at", "receiver_entity_ids", "byte_hash",
    "decoded_fingerprint", "order", "alias_history", "fire_count",
    "last_fired_at", "trigger_remote_id", "origin",
    # Written only for a trigger on a radio code (RF hear, round 1), and
    # since the radio trigger fix the signal it sends: the frame, the
    # radio fields and the send count.
    *_RF_KNOWN, "raw_timings", "send_count",
})


@dataclass
class IRTrigger:
    """An IR trigger that fires an HA event entity on signal match."""

    id: str = field(default_factory=_new_id)
    name: str = ""
    signal_fingerprint: str = ""
    protocol: str | None = None
    code: str | None = None
    min_hits: int = 1
    enabled: bool = True
    source_device_id: str | None = None
    source_command_id: str | None = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    # Location-aware trigger scope (v0.5.7). Empty = fires on any receiver
    # (backward-compatible with pre-0.5.7 triggers). Non-empty = fires only
    # when the capturing receiver's entity_id is in this list. Legacy captures
    # (receiver_entity_id None) never match a scoped trigger.
    receiver_entity_ids: list[str] = field(default_factory=list)
    # Byte-level identity (v0.5.8). Sub-threshold protocols (Sony SIRC,
    # Panasonic/Kaseikyo, TCL) collapse distinct buttons onto one S/L
    # fingerprint; the v0.3.4 byte_hash tiebreaker separates them. None =
    # legacy trigger = byte_hash-agnostic (pre-0.5.8 behavior). Set at
    # creation from the source signal/command so the trigger fires only
    # on its own button. See matches_signal().
    byte_hash: str | None = None
    # Decoded protocol identity (v0.5.8, unified identity). The strongest
    # identity tier: jitter-immune, so it keeps a trigger firing even when
    # a boundary protocol's S/L fingerprint flips between captures. None =
    # not decoded (no decoder for the protocol, or a pre-upgrade record
    # before the load-time backfill runs). Backfilled at load from the
    # stored code -- decode is checksum-validated, so the backfill is safe
    # in a way a byte_hash backfill would not be (bin-quantized hashes are
    # snap-fragile and a tier-2 mismatch is fatal; see the plan doc).
    decoded_fingerprint: str | None = None
    # Trigger Remotes signpost 1. List position for the automation-editor
    # dropdown (device_trigger.async_get_triggers) and, later, drag reorder.
    # None = not yet assigned; the storage load-time backfill
    # (_backfill_trigger_order) assigns one from the trigger's position in
    # the stored list so a pre-upgrade catalog lists in its existing order
    # rather than every legacy trigger tying at the same value. Creation
    # assigns max(existing) + 1 so new triggers append to the end.
    order: int | None = None
    # Alias history (device_trigger rename tolerance). A device trigger's
    # stored subtype is the trigger's NAME, not its id (HA's automation
    # editor renders the subtype raw and stores what it shows), so a rename
    # would silently strand every automation built against the old name.
    # Each rename retires the name being replaced onto the front of this
    # list (most-recent-first, deduped, capped at
    # TRIGGER_ALIAS_HISTORY_MAX). Resolution is current-names-first, then
    # history -- see device_trigger.py. Empty for a trigger that has never
    # been renamed.
    alias_history: list[str] = field(default_factory=list)
    # Trigger Remotes signpost 1, Track B (the row's "aliveness" fact --
    # trigger-remote-detail-design-brief.md, "live hit count -- last
    # fired"). Cumulative across restarts, incremented once per
    # CONFIRMED fire (i.e. once the min_hits chain actually completes
    # and the event entity fires), not once per raw hit -- a min_hits=3
    # trigger presses three times for one fire_count increment. Unlike
    # ``last fired``, HA's event-entity state has no equivalent lifetime
    # counter to read this from, so this is real, new, persisted state
    # rather than a value derived from something HA already tracks.
    fire_count: int = 0
    # ISO timestamp of the last confirmed fire. The design brief's own
    # wording points at "the event entity's state" for this fact, since
    # an HA event entity's state IS its last-fired timestamp -- but
    # reading it back would mean the frontend resolving each trigger's
    # auto-assigned entity_id through the entity registry on every
    # render, a fragile round trip for a value TriggerManager already
    # computes at the moment it fires. Stamping it here alongside
    # fire_count produces the identical displayed value from a single
    # write, with no dependency on registry timing.
    last_fired_at: str | None = None
    # Owning remote (Add Popups signpost 2, Track 1B). None = the HAIR
    # Triggers drawer -- the same "no explicit group" default
    # trigger-remotes.md section 4.1 specified: "None means the default
    # HAIR Triggers device. No migration hook." Every pre-signpost-2
    # Origin vocabulary (Add Popups signpost 2, Track 3; extended
    # 2026-08-18): "closet" a wig file, "matrix" a lattice cell,
    # "device" a HAIR device command, "clip" a Clipper paste,
    # "plucked" a Plucker pull, "remote" a SNIFFED catalog row,
    # "manual" or None the drawer dialog. Which of these are
    # file-sourced is identity.FILE_SOURCED_TRIGGER_ORIGINS. The panel
    # only ever tests this field for equality against "matrix"
    # (ir-trigger-row.ts), so new values need no frontend change.
    # trigger reads as drawer-owned with zero backfill needed. Set once
    # at creation (Manual/Closet/Device tabs of the new Add Trigger
    # Remote dialog, or the drawer's own "+ Add Trigger" leaving it
    # None); never reassigned afterward -- moving between remotes was
    # ruled out 2026-08-10 ("they just create a brand new one... and put
    # it on the other device"). unique_id (event.py) is qualified by
    # this field so the same signal can legitimately carry triggers on
    # two different remotes.
    trigger_remote_id: str | None = None
    # Creation-door provenance (2026-08-10 origin-tracking ruling):
    # "manual" | "closet" | "device" | "remote". Drawer-created triggers
    # (the existing "+ Add Trigger" dialog, untouched by signpost 2) get
    # "manual" going forward. None for triggers created before this
    # field existed; not backfilled.
    origin: str | None = None
    # Radio or infrared (RF hear, round 1). A trigger is made from a row,
    # and a radio row's protocol is RF_PROTOCOL, so the medium follows
    # the protocol at every creation door without each door having to
    # remember it. Written only for a radio trigger.
    medium: str = MEDIUM_IR
    # A radio trigger's own signal (radio trigger fix, owner ruling
    # 2026-11-13): what its Remote sends when it is made into a device,
    # as an infrared trigger's ``code`` is. None of these is identity;
    # matching reads only the fields above. Written only for a radio
    # trigger. A radio trigger with no frame is waiting for its button
    # to be heard once (``rf_needs_press``).
    raw_timings: list[int] | None = None
    rf_frequency_hz: int | None = None
    rf_frequency_source: str | None = None
    rf_modulation: str | None = None
    rf_frame_hash: str | None = None
    rf_repeats_observed: int | None = None
    rf_frame_gap_us: int | None = None
    rf_frame_gap_source: str | None = None
    rf_header_shape: str | None = None
    rf_short_mark_us: int | None = None
    send_count: int | None = None
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.protocol == RF_PROTOCOL:
            self.medium = MEDIUM_RF

    def to_dict(self) -> dict[str, Any]:
        return _with_extra({
            "id": self.id,
            "name": self.name,
            "signal_fingerprint": self.signal_fingerprint,
            "protocol": self.protocol,
            "code": self.code,
            "min_hits": self.min_hits,
            "enabled": self.enabled,
            "source_device_id": self.source_device_id,
            "source_command_id": self.source_command_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "receiver_entity_ids": list(self.receiver_entity_ids),
            "byte_hash": self.byte_hash,
            "decoded_fingerprint": self.decoded_fingerprint,
            "order": self.order,
            "alias_history": list(self.alias_history),
            "fire_count": self.fire_count,
            "last_fired_at": self.last_fired_at,
            "trigger_remote_id": self.trigger_remote_id,
            "origin": self.origin,
            **_trigger_rf_out(self),
        }, self._extra)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IRTrigger:
        return _carry_extra(cls(
            id=data.get("id") or _new_id(),
            name=data.get("name", ""),
            signal_fingerprint=data.get("signal_fingerprint", ""),
            protocol=data.get("protocol"),
            code=data.get("code"),
            min_hits=int(data.get("min_hits", 1)),
            enabled=bool(data.get("enabled", True)),
            source_device_id=data.get("source_device_id"),
            source_command_id=data.get("source_command_id"),
            created_at=data.get("created_at") or _now_iso(),
            updated_at=data.get("updated_at") or _now_iso(),
            # Absent (pre-0.5.7 record) or null both resolve to [] = unscoped.
            receiver_entity_ids=list(data.get("receiver_entity_ids") or []),
            # Absent (pre-0.5.8 record) or null both resolve to None =
            # byte_hash-agnostic, matching the pre-0.5.8 behavior.
            byte_hash=data.get("byte_hash"),
            # Absent or null = not decoded; the load-time backfill fills
            # this from the stored code where a decoder exists.
            decoded_fingerprint=data.get("decoded_fingerprint"),
            # Absent (pre-signpost-1 record) or null = not yet assigned;
            # the storage load-time backfill fills this from list position.
            order=data.get("order"),
            # Absent or null both resolve to [] = never renamed.
            alias_history=list(data.get("alias_history") or []),
            # Absent (pre-Track-B record) = never fired since this field
            # existed. Not backfilled from anything -- there is no prior
            # source of truth for a lifetime fire count.
            fire_count=int(data.get("fire_count", 0)),
            last_fired_at=data.get("last_fired_at"),
            # Absent (pre-signpost-2 record) or null both resolve to
            # None = owned by the HAIR Triggers drawer. No migration
            # hook, matching trigger-remotes.md section 4.1.
            trigger_remote_id=data.get("trigger_remote_id") or None,
            # Absent on every trigger made before signpost 2; not
            # backfilled, per the provenance ruling.
            origin=data.get("origin") or None,
            **_trigger_rf_in(data),
        ), data, _KNOWN_TRIGGER)

    def rename(self, new_name: str) -> None:
        """Rename the trigger, retiring the old name into alias history.

        No-op when the name is unchanged or was never set (creation path
        should not seed history with an empty string). Most-recent-first,
        deduped against both the rest of the history and the new name
        itself (renaming back to a name already in history should not
        leave a duplicate entry), capped at TRIGGER_ALIAS_HISTORY_MAX,
        trimmed from the oldest (tail) end.

        Live-names-always-win resolution (device_trigger.py) means a
        stale history entry that a later trigger's current name shadows
        is harmless to keep here; this trigger's own record does not know
        about other triggers and should not try to.
        """
        old_name = self.name
        if not old_name or old_name == new_name:
            self.name = new_name
            return
        history = [n for n in self.alias_history if n != old_name and n != new_name]
        history.insert(0, old_name)
        self.alias_history = history[:TRIGGER_ALIAS_HISTORY_MAX]
        self.name = new_name

    def matches_byte_hash(self, byte_hash: str | None) -> bool:
        """Return True if this trigger's byte-level identity matches.

        Three-way None-tolerant rule: a legacy trigger (``self.byte_hash``
        None) matches anything; an incoming signal without a byte_hash
        (non-Pronto or malformed code) matches anything; otherwise the two
        hashes must be equal. Keeps pre-0.5.8 triggers firing broadly while
        new triggers distinguish sub-threshold buttons (Sony et al).

        Retained as the tier-2-only comparison; production matching goes
        through :meth:`matches_signal`, which layers the decoded tier on
        top and drops the fingerprint-equality precondition.
        """
        if self.byte_hash is None or byte_hash is None:
            return True
        return self.byte_hash == byte_hash

    def matches_signal(
        self,
        fingerprint: str,
        byte_hash: str | None = None,
        decoded_fingerprint: str | None = None,
        decode_covers: bool | None = None,
    ) -> bool:
        """Tiered identity match against an incoming signal (v0.5.8).

        Decoded > byte_hash > S/L fingerprint; the highest tier both
        sides carry decides (see ``identity.SignalIdentity``). Notably
        this DROPS the old fingerprint-equality precondition: a Sony
        capture whose S/L fingerprint flipped across the 48-unit
        threshold still matches its trigger via byte_hash, which is the
        bench-verified failure the unified-identity work exists to fix.
        Legacy triggers (no hash, no decoded identity) still match on
        fingerprint alone, exactly as before.

        ``decode_covers`` is the INCOMING capture's decode coverage
        (owner ruling 2026-09-29). False means its decoded fingerprint
        explains only part of what was heard, so it is not that
        capture's identity and the comparison falls to the byte hash.
        That is what stops one Daikin press firing every Daikin
        trigger: all of them carry the same frame-0
        ``KASEIKYO64:0xda11:0x20f000000002``, and until the decoded
        tier stands aside the byte hash separating the states is never
        reached. None is trusted, so an unverifiable census (the
        upstream strict NEC path) changes nothing.
        """
        from .identity import SignalIdentity

        return SignalIdentity(
            self.decoded_fingerprint, self.byte_hash, self.signal_fingerprint
        ).same_as(
            SignalIdentity(
                decoded_fingerprint, byte_hash, fingerprint, decode_covers
            )
        )

    def matches_receiver(self, receiver_entity_id: str | None) -> bool:
        """Return True if this trigger's scope matches the capturing receiver.

        Empty ``receiver_entity_ids`` = unscoped = matches any receiver,
        including None (legacy captures). A non-empty list matches only when
        ``receiver_entity_id`` is in the list; legacy captures (None) never
        match a scoped trigger.
        """
        if not self.receiver_entity_ids:
            return True
        if receiver_entity_id is None:
            return False
        return receiver_entity_id in self.receiver_entity_ids


# Keys TriggerRemote.from_dict consumes (0.10.1 item 2). This is the
# model the downgrade actually damaged: climate_matrix and last_heard
# were the two an older build did not know and therefore dropped.
_KNOWN_REMOTE = frozenset({
    "id", "name", "receiver_scope", "origin", "source_wig_id",
    "source_device_id", "pinned_device_ids", "bindings", "climate_matrix",
    "last_heard", "created_at", "updated_at",
    # Typed Remote (heard state, round 2a).
    "device_type", "entity_config",
    # Toggle power piece 2 (GH #183).
    "follow_only_device_ids",
    # Track only (GH #294).
    "track_only_device_ids",
    # Ignore echoes unchecked (GH #378).
    "echoes_heard_device_ids",
    # A typed Remote's state source.
    "power_sensor_entity_id", "power_off_below_w", "power_on_above_w",
    "power_settle_s",
})


@dataclass
class TriggerRemote:
    """A named group that triggers belong to (Add Popups signpost 2).

    Each remote becomes a real HA device carrying its triggers' event
    entities and device-trigger dropdown, per trigger-remotes.md
    section 4.1. Deliberately thin -- area lives in Home Assistant, not
    here. The HAIR Triggers drawer is NOT one of these: it is the
    ``trigger_remote_id is None`` default (event.py's fixed
    ``TRIGGER_DEVICE_ID``), non-deletable by construction since there
    is no row here to delete.
    """

    id: str = field(default_factory=_new_id)
    name: str = ""
    # Remote-level receiver scope (2026-08-10 scoping ruling). Empty =
    # any receiver. No per-trigger receiver UI ever appears on a named
    # remote's rows -- that stays exclusive to HAIR Triggers drawer
    # rows, which keep their own per-trigger receiver_entity_ids.
    receiver_scope: list[str] = field(default_factory=list)
    # Creation-door provenance (2026-08-10 origin-tracking ruling):
    # "manual" | "closet" | "device" | "remote", taken from the tab
    # that created this remote.
    origin: str | None = None
    # WHERE IT CAME FROM (signpost 3, Track 2 item 4) -- the remote-side
    # twin of IRDevice.source_wig_id. Written only by ws_wig_make_remote's
    # filename path (a codebook-made remote renders a transient wig that
    # was never in the closet and has nothing to inherit, so this stays
    # None for that door, exactly as the device side does). The linked-
    # count "pointer wins" rule (_wig_linked_remotes) reads this so a
    # matrix wig's remote -- which, like a matrix device, may carry no
    # flat signals to identity-match against -- still chips its wig.
    source_wig_id: str | None = None
    # WHERE THIS REMOTE CAME FROM, mirror-door half (signpost 3, Track
    # 3.5, owner-directed 2026-08-15). The remote-side twin of
    # IRDevice.source_remote_id (and, by shape, of source_wig_id just
    # above): set only by ws_device_make_remote to the source Device's
    # id, so the Track 3.5 pin prompt can offer to pin the new remote
    # straight back to it. Mutually exclusive with source_wig_id in
    # practice, same unenforced convention as the device side.
    source_device_id: str | None = None
    # THE PIN SCOPE SPLIT (signpost 3 coding-plan.md section 0b). The
    # many-to-many seed: which HAIR devices this remote's presses are
    # meant to drive. Storing a pin here does NOTHING yet -- no
    # retransmit, no derivation, no echo defense; that machinery, and
    # turning stored pins live, is signpost 4 / Release B. The device
    # side deliberately stores nothing of its own and stays a derived
    # view (queried by scanning every remote's pinned_device_ids for a
    # given device id) so the link only ever lives in one place. All
    # pin UI reading this stays behind ir-pin-flag.ts's
    # PINNING_UI_ENABLED = False until the owner flips it at the
    # signpost boundary.
    pinned_device_ids: list[str] = field(default_factory=list)
    # DERIVED BUTTON MAP (signpost 4, Track 1): per pinned device,
    # which command each of this remote's triggers drives --
    # {device_id: {trigger_id: command_id}}. Content-matched by
    # pin_bindings.derive_bindings and rewritten whenever either side
    # changes (pin, unpin, trigger or command mutation). NEVER computed
    # on the fire path, which only reads it. A pinned device sharing no
    # content maps to an empty dict, which is how a detail page tells
    # "pinned, nothing matched" apart from "not pinned at all".
    bindings: dict[str, dict[str, str]] = field(default_factory=dict)
    # PINS THAT FOLLOW A TOGGLE RATHER THAN RELAY IT (toggle power piece
    # 2, GH #183). A pinned device in this list is not sent the handset's
    # power TOGGLE when the remote hears it: the device heard its own
    # handset, so a second press would toggle it straight back. Its
    # entity follows the press instead, flipping its power. Every other
    # press is relayed as before. A pin absent from the list RELAYS,
    # which is what every pin did before this field, so existing pins
    # keep working for a device out of the handset's sight; a new pin on
    # a toggle-power device starts in it (``ws_pin_trigger_remote_
    # device``). A subset of ``pinned_device_ids``: unpin and delete
    # drop an id from both.
    follow_only_device_ids: list[str] = field(default_factory=list)
    # PINS THAT TRACK ONLY (GH #294). A pinned device in this list is
    # sent nothing: it hears this remote itself, so every press, power
    # and the rest, is followed (its entity moves as the send would have
    # moved it) and nothing goes to the air. A pin's mode is read as:
    # here, Track only; else in ``follow_only_device_ids``, every press
    # but Power; else every press. A device is never in both: the door
    # writes the two lists together, and load drops a device from the
    # follow list when it is here too, so Track only wins. Set only by
    # the user; a new pin never starts in it. A subset of
    # ``pinned_device_ids``: unpin and delete drop an id from all three.
    track_only_device_ids: list[str] = field(default_factory=list)
    # PINS WHOSE IGNORE ECHOES BOX IS UNCHECKED (GH #378). Checked, the
    # default and what every pin did before this field, a relay's echo
    # ticket may be claimed on any receiver, so the remote never hears
    # its own relay and repeats it; the price is that a second press of
    # the same button inside the ticket's two seconds or so is swallowed
    # too. A pinned device in this list is one whose emitter the user
    # says this remote's receivers cannot hear, so its relays are not
    # claimed on them (``pin_echo``) and a repeated press relays at once.
    # The loop breaker still watches it (``pin_retransmit``). Meaningless
    # for a Track only pin, which sends nothing: setting Track only drops
    # the id, and load drops it when it is there too. A subset of
    # ``pinned_device_ids``: unpin and delete drop an id from all four.
    echoes_heard_device_ids: list[str] = field(default_factory=list)
    # THE HEAR-SIDE LATTICE (signpost 4, Track M). The exact mirror of
    # IRDevice.climate_matrix, and a boolean for the same reason: the
    # matrix itself lives in its own file at
    # ``hair/matrices/<remote_id>.matrix.json`` (matrix_store names
    # files by whatever id it is handed and both tables mint uuid4, so
    # remotes and devices share one flat namespace without colliding),
    # and the reference stays implicit so a remote payload cannot
    # orphan-point at a wrong matrix. A matrix Remote HEARS its
    # lattice where a matrix Device SENDS from one -- same bytes,
    # opposite direction.
    climate_matrix: bool = False
    # THE MOST RECENT STATE HEARD (signpost 4, Track M, handoff
    # reviewer addendum "Persistence"). Stamped by the matrix listener
    # on every heard cell the way _fire_trigger stamps a trigger's
    # fire_count, and the single stored fact behind three surfaces: the
    # card's rest ring, its slim readout, and the LAST HEARD row. Absent
    # (None) reads as "Nothing heard yet" and is what a remote carries
    # until its handset is first heard. Shape: cell_key, cell_name,
    # power ("on"/"off"/None), at (iso), sl_pattern, receiver_entity_id,
    # receiver_area_name. A loose dict rather than a dataclass because
    # nothing computes on it -- it is stamped whole and rendered whole.
    last_heard: dict[str, Any] | None = None
    # A TYPED REMOTE (heard state, round 2a, owner model 2026-10-21).
    # One of the Device types that has a state entity (media_player,
    # fan, light, switch, screen), or None: no state entity, Last
    # pressed only, as before. An AC Remote never has one; its STATE
    # MATRIX is its state.
    device_type: str | None = None
    # The Device's own dataclass, so every per-type setting a Device
    # grows is there for a Remote too. ONE DIFFERENCE: command_mapping
    # maps an action key to a TRIGGER ID, not a command name. A
    # Remote's buttons often share a name ("Power" twice), and an id
    # makes a rename free. Kept when the type is cleared, so setting
    # it back restores the mapping.
    entity_config: EntityConfig = field(default_factory=EntityConfig)
    # A TYPED REMOTE'S STATE SOURCE: the Device's four fields under the
    # Device's names and with the Device's meaning (a power sensor with
    # its two thresholds, or an on/off entity, and the settle window).
    # Read only while the Remote's type can show power
    # (``remote_state.remote_power_eligible``); kept when the type is
    # cleared, as the mapping is. Never copied to or from a Device.
    power_sensor_entity_id: str | None = None
    power_off_below_w: float | None = None
    power_on_above_w: float | None = None
    power_settle_s: float | None = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def to_dict(self) -> dict[str, Any]:
        out = self._base_dict()
        # Omitted while empty, so a remote with no follow-only pin
        # stores exactly what it stored before.
        if self.follow_only_device_ids:
            out["follow_only_device_ids"] = list(self.follow_only_device_ids)
        # The same for Track only (GH #294).
        if self.track_only_device_ids:
            out["track_only_device_ids"] = list(self.track_only_device_ids)
        # And for Ignore echoes unchecked (GH #378): a remote whose pins
        # all ignore echoes stores exactly what it stored before.
        if self.echoes_heard_device_ids:
            out["echoes_heard_device_ids"] = list(self.echoes_heard_device_ids)
        # Omitted while unset, so an untyped Remote stores exactly what
        # it stored before round 2a.
        if self.device_type is not None:
            out["device_type"] = self.device_type
        if self.device_type is not None or self.entity_config.command_mapping:
            out["entity_config"] = self.entity_config.to_dict()
        # Omitted while no source is set, so a Remote without one stores
        # exactly what it stored before.
        if self.power_sensor_entity_id:
            out["power_sensor_entity_id"] = self.power_sensor_entity_id
            out["power_off_below_w"] = self.power_off_below_w
            out["power_on_above_w"] = self.power_on_above_w
            out["power_settle_s"] = self.power_settle_s
        return _with_extra(out, self._extra)

    def _base_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "receiver_scope": list(self.receiver_scope),
            "origin": self.origin,
            "source_wig_id": self.source_wig_id,
            "source_device_id": self.source_device_id,
            "pinned_device_ids": list(self.pinned_device_ids),
            "bindings": {
                d: dict(m) for d, m in self.bindings.items()
            },
            "climate_matrix": self.climate_matrix,
            "last_heard": (
                dict(self.last_heard) if self.last_heard else None
            ),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def pin_mode(self, device_id: str) -> str:
        """What this remote does with its presses for one pinned device:
        ``track`` (send nothing), ``except_power`` (send all but the
        power toggle) or ``send``. Track only wins over the follow list."""
        from .const import PIN_MODE_EXCEPT_POWER, PIN_MODE_SEND, PIN_MODE_TRACK

        if device_id in self.track_only_device_ids:
            return PIN_MODE_TRACK
        if device_id in self.follow_only_device_ids:
            return PIN_MODE_EXCEPT_POWER
        return PIN_MODE_SEND

    def set_pin_mode(self, device_id: str, mode: str) -> bool:
        """Write one pin's mode to both lists together, so a device is
        never in both. True when anything changed."""
        from .const import PIN_MODE_EXCEPT_POWER, PIN_MODE_TRACK

        before = self.pin_mode(device_id)
        self.track_only_device_ids = [
            d for d in self.track_only_device_ids if d != device_id
        ]
        self.follow_only_device_ids = [
            d for d in self.follow_only_device_ids if d != device_id
        ]
        if mode == PIN_MODE_TRACK:
            self.track_only_device_ids.append(device_id)
            # A pin that sends nothing has no echoes to ignore (GH #378).
            self.set_ignore_echoes(device_id, True)
        elif mode == PIN_MODE_EXCEPT_POWER:
            self.follow_only_device_ids.append(device_id)
        return before != mode

    def ignores_echoes(self, device_id: str) -> bool:
        """The pin's Ignore echoes box (GH #378): checked unless the user
        unchecked it."""
        return device_id not in self.echoes_heard_device_ids

    def set_ignore_echoes(self, device_id: str, ignore: bool) -> bool:
        """Check or uncheck one pin's Ignore echoes box. True when it
        changed."""
        before = self.ignores_echoes(device_id)
        self.echoes_heard_device_ids = [
            d for d in self.echoes_heard_device_ids if d != device_id
        ]
        if not ignore:
            self.echoes_heard_device_ids.append(device_id)
        return before != ignore

    def drop_pin_mode(self, device_id: str) -> None:
        """Forget how a pin behaves: it goes with the pin."""
        self.track_only_device_ids = [
            d for d in self.track_only_device_ids if d != device_id
        ]
        self.follow_only_device_ids = [
            d for d in self.follow_only_device_ids if d != device_id
        ]
        self.echoes_heard_device_ids = [
            d for d in self.echoes_heard_device_ids if d != device_id
        ]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TriggerRemote:
        track_only = [
            str(d) for d in (data.get("track_only_device_ids") or [])
            if isinstance(d, str)
        ]
        return _carry_extra(cls(
            id=data.get("id") or _new_id(),
            name=data.get("name", ""),
            receiver_scope=list(data.get("receiver_scope") or []),
            origin=data.get("origin"),
            source_wig_id=data.get("source_wig_id"),
            # Absent on every remote made before Track 3.5 (signpost 3);
            # resolves correctly as "not minted from a device".
            source_device_id=data.get("source_device_id"),
            pinned_device_ids=list(data.get("pinned_device_ids") or []),
            # Absent on every remote written before toggle power piece
            # 2: every pin relays, as it always did.
            follow_only_device_ids=[
                str(d) for d in (data.get("follow_only_device_ids") or [])
                if isinstance(d, str) and d not in track_only
            ],
            # Absent on every remote written before Track only (GH #294):
            # no pin tracks only. Track only wins over the follow list.
            track_only_device_ids=track_only,
            # Absent on every remote written before Ignore echoes (GH
            # #378): every pin ignores echoes, as every pin did. A Track
            # only pin has nothing to ignore, so it is dropped here.
            echoes_heard_device_ids=[
                str(d) for d in (data.get("echoes_heard_device_ids") or [])
                if isinstance(d, str) and d not in track_only
            ],
            # Absent on every remote written before signpost 4, and on
            # any remote pinned during signpost 3's dark period --
            # both resolve to {} and are filled by the load-time
            # backfill in HAIRStore.async_load. Coerced defensively:
            # a hand-edited store must not put non-strings on the
            # fire path.
            bindings={
                str(d): {
                    str(t): str(c) for t, c in m.items()
                }
                for d, m in (data.get("bindings") or {}).items()
                if isinstance(m, dict)
            },
            # Absent on every remote written before signpost 4's Track
            # M; False and None are exactly right for one -- no matrix
            # file was ever written under its id, and nothing has been
            # heard into a lattice it does not have.
            climate_matrix=bool(data.get("climate_matrix", False)),
            last_heard=(
                dict(lh)
                if isinstance(lh := data.get("last_heard"), dict)
                else None
            ),
            device_type=(
                str(data["device_type"]) if data.get("device_type") else None
            ),
            entity_config=(
                EntityConfig.from_dict(ec)
                if isinstance(ec := data.get("entity_config"), dict)
                else EntityConfig()
            ),
            # Absent on every Remote written before a Remote could have
            # a state source: none, read the way a Device's is.
            power_sensor_entity_id=data.get("power_sensor_entity_id") or None,
            power_off_below_w=data.get("power_off_below_w"),
            power_on_above_w=data.get("power_on_above_w"),
            power_settle_s=_settle_or_none(
                data.get("power_settle_s"),
                data.get("power_sensor_entity_id") or None,
            ),
            created_at=data.get("created_at") or _now_iso(),
            updated_at=data.get("updated_at") or _now_iso(),
        ), data, _KNOWN_REMOTE)

    def matches_receiver(self, receiver_entity_id: str | None) -> bool:
        """Return True if this remote's scope matches the capturing receiver.

        Same three-way shape as ``IRTrigger.matches_receiver``: empty
        scope = unscoped = matches any receiver, including a legacy
        capture with no receiver_entity_id at all.
        """
        if not self.receiver_scope:
            return True
        if receiver_entity_id is None:
            return False
        return receiver_entity_id in self.receiver_scope

    def clone(self, new_name: str) -> TriggerRemote:
        """Return a copy of this remote (not its triggers) under a new name.

        Add Popups signpost 2, Track 5: mirrors IRDevice.clone()'s
        shape -- fresh id/timestamps, everything else about the remote
        itself copied. receiver_scope is copied since it is genuinely
        part of the remote's own identity; origin is always "manual"
        since duplicating is itself a manual action regardless of how
        the source remote was created.

        This does NOT touch triggers. Unlike IRDevice.clone(), which
        explicitly excludes them (see that method's own docstring),
        the caller here (ws_duplicate_trigger_remote) copies them
        separately -- a trigger remote's triggers are its entire
        content, so leaving that decision to a shared dataclass method
        would either force it on every caller or require a parameter
        this method has no other reason to carry.

        ``climate_matrix`` rides along, exactly as IRDevice.clone()
        carries it: the FLAG is part of what this remote is, the FILE
        is the caller's job (ws_duplicate_trigger_remote copies it and
        clears the flag if the copy fails, the same shape
        ws_duplicate_device already uses). ``last_heard`` does NOT: a
        copy has heard nothing, and inheriting a timestamp would put a
        stale "2 min ago" on a remote that has never been in the room.
        """
        return TriggerRemote(
            name=new_name,
            receiver_scope=list(self.receiver_scope),
            origin="manual",
            climate_matrix=self.climate_matrix,
            # The type and its settings are part of what this remote IS.
            # The mapping names THIS remote's trigger ids, so the caller
            # translates it once the copy's triggers exist
            # (ws_duplicate_trigger_remote).
            device_type=self.device_type,
            entity_config=EntityConfig.from_dict(self.entity_config.to_dict()),
            # Its state source too, as a Device's duplicate keeps its.
            power_sensor_entity_id=self.power_sensor_entity_id,
            power_off_below_w=self.power_off_below_w,
            power_on_above_w=self.power_on_above_w,
            power_settle_s=self.power_settle_s,
            # Whatever a newer build knew and this one does not
            # (0.10.1 item 2). Same argument as climate_matrix: it is
            # part of what this remote IS.
            _extra=dict(self._extra),
        )


@dataclass
class CaptureResult:
    """Result from a capture provider."""

    protocol: str | None = None
    code: str | None = None
    raw_timings: list[int] = field(default_factory=list)
    frequency: int = DEFAULT_CARRIER_FREQUENCY
    confidence: float = 1.0
    # Radio rows (RF hear, round 1): see RF_ROW_FIELDS. Infrared rows
    # leave every one of these at its default and never write them.
    medium: str = MEDIUM_IR
    rf_frequency_hz: int | None = None
    rf_frequency_source: str | None = None
    rf_modulation: str | None = None
    rf_frame_hash: str | None = None
    rf_repeats_observed: int | None = None
    rf_frame_gap_us: int | None = None
    rf_frame_gap_source: str | None = None
    rf_header_shape: str | None = None
    rf_short_mark_us: int | None = None

    def matches(self, other: CaptureResult, tolerance: float = 0.1) -> bool:
        """Return True if two captures appear to be the same signal.

        Compares protocol/code first (cheap exact match). If either lacks an
        encoded code, falls back to raw-timing comparison within tolerance.
        """
        if self.protocol and other.protocol and self.code and other.code:
            return self.protocol == other.protocol and self.code == other.code

        if not self.raw_timings or not other.raw_timings:
            return False
        if abs(len(self.raw_timings) - len(other.raw_timings)) > 2:
            return False
        length = min(len(self.raw_timings), len(other.raw_timings))
        if length == 0:
            return False
        diffs = 0
        for a, b in zip(self.raw_timings[:length], other.raw_timings[:length], strict=False):
            if abs(a) == 0:
                continue
            if abs(a - b) / max(abs(a), 1) > tolerance:
                diffs += 1
        return diffs / length < tolerance

    def to_command(
        self, name: str, category: CommandCategory
    ) -> IRCommand:
        command = IRCommand(
            name=name,
            category=category,
            source=CommandSource.CAPTURED,
            protocol=self.protocol,
            code=self.code,
            raw_timings=list(self.raw_timings) if self.raw_timings else None,
            frequency=self.frequency,
        )
        copy_rf_fields(self, command)
        if is_rf(self):
            # A capture has no count of its own: a radio one sends what
            # the press carried (RF send, T1).
            from .rf_send import seed_send_count

            command.send_count = seed_send_count(self.rf_repeats_observed)
        return command

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "code": self.code,
            "raw_timings": list(self.raw_timings),
            "frequency": self.frequency,
            "confidence": self.confidence,
            **_rf_out(self),
        }


# ---------------------------------------------------------------------------
# Signal Monitor models
# ---------------------------------------------------------------------------


# Keys UnknownSignal.from_dict consumes (0.10.1 item 2). "sl_pattern"
# is declared without being parsed on purpose: to_dict DERIVES it from
# the code on every write, so capturing it in _extra would let a stale
# pattern outlive the code it described on a row that stops being
# Pronto.
_KNOWN_SIGNAL = frozenset({
    "id", "fingerprint", "byte_hash", "decoded_protocol",
    "decoded_address", "decoded_command", "decoded_fingerprint",
    "decoded_extras", "protocol", "code", "raw_timings", "frequency",
    "hit_count", "first_seen", "last_seen", "source", "alias",
    "plucked_command_name", "repeat_count", "send_count",
    "send_spacing_ms", "send_spacing_block_us", "tx_force_raw",
    "decode_covers",
    # DERIVED (GH #144), for the reason the block below gives about
    # every other derived key here.
    "code_export",
    "observed_repeat_count", "pressed_again", "echo_source",
    "heard_by", "sl_pattern",
    "last_heard_by",
    # DERIVED KEYS, listed here so from_dict drops them rather than
    # carrying them as unknown keys. They are computed in to_dict from
    # the code itself, and to_dict is what the signal store writes, so a
    # derived value does reach the file -- which is harmless while the
    # value is recomputed on the way back out and fatal if it is not. A
    # stale one survived exactly that way on the bench (2026-08-22): the
    # repeat check stopped firing on nine air conditioner rows, and the
    # store handed the old verdict back anyway because the fresh answer
    # was "nothing to say" and said it by omission.
    "repeats_disagree",
    # Radio rows (RF hear, round 1); ``band`` among them is derived.
    *_RF_KNOWN,
})


@dataclass
class UnknownSignal:
    """A single unidentified IR signal observed by the signal monitor."""

    # Stable per-signal identity. The S/L ``fingerprint`` is NOT unique on
    # a remote once the byte-hash tiebreaker (v0.3.4) stores two distinct
    # commands that share an S/L pattern (Panasonic, TCL, Sony, etc.), so
    # all per-signal operations (alias, delete, test, assign, reorder, the
    # frontend row key) key on this id, not the fingerprint. Triggers key
    # on (fingerprint, byte_hash) since v0.5.8; a None trigger byte_hash
    # (pre-0.5.8) matches any hash on the fingerprint.
    id: str = field(default_factory=_new_id)
    fingerprint: str = ""
    # Quantized byte hash, the duplicate-guard tiebreaker layered on top of
    # the S/L fingerprint. Two signals with the same fingerprint but
    # different byte_hash are distinct. None for pre-0.3.4 records until
    # populated lazily on load.
    byte_hash: str | None = None
    # Decoded protocol identity (v0.4.0 Phase A). Populated at capture
    # when the infrared-protocols library can read the signal (NEC today),
    # and backfilled on load for older records. None when undecodable.
    decoded_protocol: str | None = None
    decoded_address: int | None = None
    decoded_command: int | None = None
    decoded_fingerprint: str | None = None
    # Protocol state beyond the identity triple (v0.6.0): RC-5/Marantz
    # toggle, Sharp extension. Carried onto the IRCommand at assign time
    # via _apply_signal_provenance so decoded TX can re-encode it.
    decoded_extras: dict[str, int] | None = None
    protocol: str | None = None
    code: str | None = None
    raw_timings: list[int] = field(default_factory=list)
    frequency: int = DEFAULT_CARRIER_FREQUENCY
    hit_count: int = 0
    first_seen: str = field(default_factory=_now_iso)
    last_seen: str = field(default_factory=_now_iso)
    source: Literal["sniffed", "manual", "plucked", "echo"] = "sniffed"
    alias: str = ""
    # User-typed vendor command name for a plucked signal (Plucker, v0.5.0).
    # None for sniffed/manual signals. Preserved across a Pronto edit.
    plucked_command_name: str | None = None
    # User-tunable TX knobs (mirror IRCommand, default to the same values).
    # Surfaced in the signal editor as "Send times" and "Ditto count" so a
    # user can tune them on the catalog signal before assigning; carried onto
    # the new IRCommand at assign time via _apply_signal_provenance.
    repeat_count: int = DEFAULT_REPEAT_COUNT  # NEC ditto count
    send_count: int = 1  # whole-frame TX count
    # Start-to-start spacing between whole-frame repeats, in
    # milliseconds, or None for an OLD ROW. The field alone decides
    # which send path this row takes: None means the frame-per-call
    # loop it has always taken, a value means the repeats are built
    # into one timing list and go out in one call per capable emitter,
    # so the cadence is what the number says instead of what the
    # scheduler produced (GH #151). Written at mint, at an editor
    # save, and by a wig that carries one; never by a migration.
    send_spacing_ms: int | None = None
    # The planned block the spacing was set against, in microseconds;
    # see the same field on IRCommand.
    send_spacing_block_us: int | None = None
    # Send the captured Pronto verbatim instead of re-encoding from the
    # decoded identity (Highlights, GH #78). The third knob of exactly
    # the same kind as the two above, and it exists because a capture
    # whose repeats are baked in has no other way to declare itself: a
    # Symphony repeat-train re-encodes to one clean frame and the device
    # ignores it.
    #
    # A USER DECISION, and it survives re-capture on purpose. The capture
    # path only touches hit_count and last_seen on an existing signal, so
    # this rides through untouched like send_count and repeat_count
    # already do. Do not add a refresh-on-hit that resets it.
    tx_force_raw: bool = False
    # DOES THE DECODE EXPLAIN THE WHOLE SIGNAL? (GH #134)
    #
    # The frame-coverage verdict, computed once where the decode was
    # minted and carried with the bytes ever since. False means a
    # decoder found a valid-looking frame inside a signal it does not
    # actually describe -- the reported case was an air conditioner
    # state blob reading as KASEIKYO48 -- and the transmit path must
    # replay the stored bytes rather than re-encode from that identity.
    #
    # THREE STATES, AND THE THIRD IS NOT FALSE. None means not yet
    # computed, or computed and not answerable (an unregistered
    # protocol, an upstream decoder whose vote count this repo cannot
    # see). None is TRUSTED and is never
    # persisted, so a row that could not be judged today gets judged
    # the day the decoder that can judge it arrives.
    decode_covers: bool | None = None
    # Mirror provenance (v0.6.6). Only ever set on rows of the synthetic
    # Mirror device: a human-readable line describing the most recent send
    # ("Test AC / Temp 22 -- via Living Room Broadlink"), and the receiver
    # entity ids whose echoes matched that send's window (empty list =
    # sent, not heard; None = not a Mirror row).
    echo_source: str | None = None
    heard_by: list[str] | None = None
    # The receivers that heard this row's most recent press (the Mirror's
    # heard rows, 1.7). Catalog rows only: stamped where hit_count is,
    # one press heard by two receivers lists both. None until the row is
    # next heard, and never written while None.
    last_heard_by: list[str] | None = None
    # Capture-side observation: count of NEC dittos that followed the main
    # frame within the attribution window. Max-merge (high water mark) across
    # captures so a held-press observation persists across later brief taps.
    # Read-only at the model layer; surfaced as a UI hint. NOT carried onto an
    # IRCommand at assign time.
    observed_repeat_count: int = 0
    # A radio row heard as a second press well after its first
    # (``PRESSED_AGAIN_MIN_S``): its remote sends this code again.
    pressed_again: bool = False
    # Radio rows (RF hear, round 1): see RF_ROW_FIELDS. Infrared rows
    # leave every one of these at its default and never write them.
    medium: str = MEDIUM_IR
    rf_frequency_hz: int | None = None
    rf_frequency_source: str | None = None
    rf_modulation: str | None = None
    rf_frame_hash: str | None = None
    rf_repeats_observed: int | None = None
    rf_frame_gap_us: int | None = None
    rf_frame_gap_source: str | None = None
    rf_header_shape: str | None = None
    rf_short_mark_us: int | None = None
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "fingerprint": self.fingerprint,
            "byte_hash": self.byte_hash,
            "decoded_protocol": self.decoded_protocol,
            "decoded_address": self.decoded_address,
            "decoded_command": self.decoded_command,
            "decoded_fingerprint": self.decoded_fingerprint,
            "decoded_extras": dict(self.decoded_extras)
            if self.decoded_extras
            else None,
            "protocol": self.protocol,
            "code": self.code,
            "raw_timings": list(self.raw_timings),
            "frequency": self.frequency,
            "hit_count": self.hit_count,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "source": self.source,
            "alias": self.alias,
            "plucked_command_name": self.plucked_command_name,
            "repeat_count": self.repeat_count,
            "send_count": self.send_count,
            **(
                {"send_spacing_ms": self.send_spacing_ms}
                if self.send_spacing_ms is not None else {}
            ),
            **(
                {"send_spacing_block_us": self.send_spacing_block_us}
                if self.send_spacing_block_us is not None else {}
            ),
            "decode_covers": self.decode_covers,
            "tx_force_raw": self.tx_force_raw,
            "observed_repeat_count": self.observed_repeat_count,
            **({"pressed_again": True} if self.pressed_again else {}),
            "echo_source": self.echo_source,
            "heard_by": list(self.heard_by) if self.heard_by is not None else None,
            **(
                {"last_heard_by": list(self.last_heard_by)}
                if self.last_heard_by is not None else {}
            ),
            **_rf_out(self),
        }
        # The diamonds for a radio row: S and L over its frame's body.
        if is_rf(self) and self.protocol == RF_PROTOCOL and self.raw_timings:
            from .rf_frames import identity_of_frame

            identity = identity_of_frame(list(self.raw_timings))
            if identity is not None:
                d["sl_pattern"] = identity.sl_pattern
        # Compute S/L pattern for Pronto signals (not stored, derived).
        if self.protocol and self.protocol.upper() == "PRONTO" and self.code:
            from .event_parser import EventParser

            sl = EventParser._pronto_sl_pattern(self.code)
            d["sl_pattern"] = sl
            # Repeats of one press should be identical. Derived from the
            # code every time, present ONLY when they disagree, and
            # listed in _KNOWN_SIGNAL so a copy that reached the store
            # can never come back as an unknown key: this is the
            # capture-time half of the comb's frame check (fitting
            # integrity R1), and the assign dialog says so inline while
            # the person is still holding the remote. It is a notice, not
            # a gate -- nothing here refuses a capture or drops one.
            from .wig_comb import frame_disagreement

            vote = frame_disagreement(self.code)
            if vote is not None:
                d["repeats_disagree"] = vote.as_dict()
        out = _with_extra(d, self._extra)
        _add_export_code(out, self.protocol, self.code)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UnknownSignal:
        return _carry_extra(cls(
            id=data.get("id") or _new_id(),
            fingerprint=data.get("fingerprint", ""),
            byte_hash=data.get("byte_hash"),
            decoded_protocol=data.get("decoded_protocol"),
            decoded_address=data.get("decoded_address"),
            decoded_command=data.get("decoded_command"),
            decoded_fingerprint=data.get("decoded_fingerprint"),
            decoded_extras=data.get("decoded_extras") or None,
            protocol=data.get("protocol"),
            code=data.get("code"),
            raw_timings=data.get("raw_timings") or [],
            frequency=int(data.get("frequency", DEFAULT_CARRIER_FREQUENCY)),
            hit_count=int(data.get("hit_count", 0)),
            first_seen=data.get("first_seen") or _now_iso(),
            last_seen=data.get("last_seen") or _now_iso(),
            source=data.get("source", "sniffed"),
            alias=data.get("alias", ""),
            plucked_command_name=data.get("plucked_command_name"),
            repeat_count=int(data.get("repeat_count", DEFAULT_REPEAT_COUNT)),
            send_count=int(data.get("send_count", 1)),
            send_spacing_ms=_optional_int(data.get("send_spacing_ms")),
            send_spacing_block_us=_optional_int(
                data.get("send_spacing_block_us")
            ),
            decode_covers=_optional_bool(data.get("decode_covers")),
            tx_force_raw=bool(data.get("tx_force_raw", False)),
            observed_repeat_count=int(data.get("observed_repeat_count", 0)),
            pressed_again=data.get("pressed_again") is True,
            echo_source=data.get("echo_source"),
            heard_by=(
                list(data["heard_by"]) if data.get("heard_by") is not None else None
            ),
            last_heard_by=(
                [str(r) for r in data["last_heard_by"]]
                if isinstance(data.get("last_heard_by"), list) else None
            ),
            **_rf_in(data),
        ), data, _KNOWN_SIGNAL)


# Keys UnknownDevice.from_dict consumes (0.10.1 item 2).
_KNOWN_CATALOG_DEVICE = frozenset({
    "id", "fingerprint", "protocol", "device_address", "label", "signals",
    "hit_count", "first_seen", "last_seen", "dismissed", "source", "order",
    "vendor_entity_id", "appliance", "promoted_to", "promoted_to_remote",
    "source_wig", "store_integration", "store_id", "store_subdevice",
    # Radio cards (RF hear, round 1), written only for a radio card.
    "medium", "rf_header_shape", "rolling_state",
    # Learned buttons of a format card, written only when there is one.
    "rf_learned",
    # Recognize Remote's card flags, written only when true.
    "rf_recognized", "rolling_notice_dismissed",
    # Buttons retired by a later Recognize Remote, written only when any.
    "rf_retired",
    # Recognized buttons that took over a retired button, written only
    # when any.
    "rf_took",
    # The kind of card a recognized remote's card came from, written only
    # when set.
    "rf_kind",
})


@dataclass
class UnknownDevice:
    """A group of unknown IR signals from the same physical remote/device."""

    id: str = field(default_factory=_new_id)
    fingerprint: str = ""
    protocol: str | None = None
    device_address: str | None = None
    label: str | None = None
    signals: list[UnknownSignal] = field(default_factory=list)
    hit_count: int = 0
    first_seen: str = field(default_factory=_now_iso)
    last_seen: str = field(default_factory=_now_iso)
    dismissed: bool = False
    source: Literal["sniffed", "manual", "plucked", "echo"] = "sniffed"
    # Manual display order within a tab (Sniffer / Clipper). Lower sorts
    # higher. New remotes are inserted below the minimum so they land on
    # top until the user drags them. Replaces the old hit_count sort.
    order: int = 0
    # Plucker source attribution (v0.5.0). Set on plucked blasters at create
    # time and immutable; None for sniffed/manual remotes. vendor_entity_id
    # is the mirrored HA remote entity; appliance is the user-typed grouping
    # that maps to the vendor service's device parameter.
    vendor_entity_id: str | None = None
    appliance: str | None = None
    # Identity-based promote linkage (v0.7.0, the GH promote-rename
    # anomaly): the HAIR device id this remote was promoted into. The
    # Sniffer's linked-device chip resolves it live by id, so renaming
    # either side never breaks the link. None = never promoted.
    promoted_to: str | None = None
    # Identity-based promote linkage, the REMOTE half (signpost 3,
    # Track 2 item 2 -- "USE as a Remote" from a Sniffer/Clipper/Plucker
    # catalog remote). Mirrors promoted_to exactly, keyed to a
    # TriggerRemote id instead of an IRDevice id. A single catalog
    # remote can carry BOTH links at once (promoted_to AND
    # promoted_to_remote both set) -- the "both-kinds" case
    # (mockup-handoff.md open item 1, both-kinds count-dot split
    # dropped 2026-08-15): one combined linked-count dot reads both
    # fields, kind-badging the rows in its popover instead of tracking
    # separate counts. None = never used as a remote.
    promoted_to_remote: str | None = None
    # Wig provenance for a matrix clip (Cold Cuts second half, owner
    # ruling CC5 2026-07-29): {"filename": ..., "cells_hash": ...}
    # stamped when a matrix wig CLIPs with its cells. The adopt
    # signpost resolves it live at list time -- filename first, then
    # cells hash over the closet's matrix wigs, so a renamed wig still
    # points home. None for every other remote.
    source_wig: dict[str, Any] | None = None
    # Learned-code store provenance (0.10.3). Set when this remote is
    # one subdevice inside another integration's code store, and
    # immutable afterwards: the three together are how a RE-pluck finds
    # the row it already made instead of minting a second one, so they
    # are identity and not decoration. None on every other remote.
    store_integration: str | None = None
    store_id: str | None = None
    store_subdevice: str | None = None
    # A radio card (RF hear, round 1): the medium its rows carry, the
    # header shape its key was cut from, and the rolling-code verdict
    # ("none" this round; detection comes later). Written only for a
    # radio card, so an infrared card's record is unchanged.
    medium: str = MEDIUM_IR
    rf_header_shape: str | None = None
    rolling_state: str | None = None
    # The recognized buttons of a radio format card (Recognize Remote,
    # rf_learn.record): coding, bits, unit_us, mask, value,
    # name, presses, learned_at. Written only when there is one, so a
    # card with none is stored as it was.
    rf_learned: list[dict[str, Any]] = field(default_factory=list)
    # The card of one remote whose buttons Recognize Remote recognized:
    # its rules and their rows are here. Written only when true.
    rf_recognized: bool = False
    # Recognized buttons a later Recognize Remote on this card replaced:
    # each its old row's name, its old identity and its old place on the
    # card. A new recognized row given the same name takes over its
    # triggers (``SignalMonitor._carry_over``). Written only when any.
    rf_retired: list[dict[str, Any]] = field(default_factory=list)
    # The identities of this card's recognized buttons that took over a
    # retired button's triggers: each takes over one only, whatever row
    # it has now (``SignalMonitor._carry_over``). Written only when any.
    rf_took: list[str] = field(default_factory=list)
    # The user closed the card's "every press is different" line. Cleared
    # when the card's mark clears. Written only when true.
    rolling_notice_dismissed: bool = False
    # On a recognized remote's card: the key of the kind's card its
    # buttons were recognized on (``DEV:RF:fmt:...``). Written only when
    # set.
    rf_kind: str | None = None
    # Keys this parser did not consume, written back last so a newer
    # build's fields survive an older build's save (0.10.1 item 2).
    _extra: dict[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    def get_signal(
        self,
        fingerprint: str,
        byte_hash: str | None = None,
        decoded_fingerprint: str | None = None,
    ) -> UnknownSignal | None:
        """Find the signal an incoming capture belongs to (tiered, v0.5.8).

        The duplicate-guard matcher used by the capture pipeline and the
        Clipper paste guard. Matching is the tiered identity rule
        (decoded > byte_hash > S/L fingerprint, ``identity.SignalIdentity``):
        a boundary-protocol capture whose S/L fingerprint flipped (Sony)
        still lands on its existing row via byte_hash instead of minting a
        duplicate, while two genuinely different sub-threshold buttons
        (differing byte_hash) stay distinct.

        Scans in TIERED PASSES -- all signals at tier 1, then tier 2, then
        tier 3 -- not first-match-wins on one linear pass, so grouping does
        not depend on row insertion order (a decode-failed row sitting above
        its decoded sibling must not absorb a capture via tier 2 before the
        sibling's tier-1 match is considered).

        For per-signal operations use ``get_signal_by_id`` instead, since
        neither the fingerprint nor even the composite identity is unique
        across a remote's rows in legacy data.
        """
        from .identity import SignalIdentity

        incoming = SignalIdentity(decoded_fingerprint, byte_hash, fingerprint)
        best: UnknownSignal | None = None
        best_tier = 99
        for sig in self.signals:
            tier = SignalIdentity(
                sig.decoded_fingerprint, sig.byte_hash, sig.fingerprint
            ).match_tier(incoming)
            if tier is not None and tier < best_tier:
                best = sig
                best_tier = tier
                if tier == 1:
                    break
        return best

    def get_signal_by_id(self, signal_id: str) -> UnknownSignal | None:
        """Find a signal by its stable id (the per-operation identity)."""
        for sig in self.signals:
            if sig.id == signal_id:
                return sig
        return None

    def remove_signal_by_id(self, signal_id: str) -> bool:
        """Remove a signal by its stable id. Returns True if found."""
        for i, sig in enumerate(self.signals):
            if sig.id == signal_id:
                del self.signals[i]
                self.settle_medium()
                return True
        return False

    def media(self) -> list[str]:
        """The kinds of code this card's rows hold, infrared first."""
        present = {getattr(s, "medium", MEDIUM_IR) or MEDIUM_IR for s in self.signals}
        return [m for m in (MEDIUM_IR, MEDIUM_RF) if m in present]

    def settle_medium(self) -> bool:
        """Mark a plucked or clipped card radio when every code on it is
        radio, and infrared otherwise (GH #339). Returns True if it changed.

        The Sniffer marks the remotes it hears as it hears them, and a
        heard remote is one kind. A plucked card is one kind by
        construction (a store's infrared and radio codes land on two
        cards), and a clipped card is filled by hand, so its kind is read
        from its rows. A card the user filled with both kinds reads as
        infrared. An empty card keeps what it has.
        """
        if self.source not in ("plucked", "manual") or not self.signals:
            return False
        want = MEDIUM_RF if self.media() == [MEDIUM_RF] else MEDIUM_IR
        if self.medium == want:
            return False
        self.medium = want
        return True

    def reorder_signals(self, signal_ids: list[str]) -> None:
        """Reorder ``self.signals`` to match the given id list.

        The provided list must contain exactly the set of signal ids
        currently held by this remote -- no duplicates, no unknown, no
        missing. The drag-to-reorder UI always sends the complete list,
        so any divergence indicates a stale client and is rejected loudly
        rather than applied. Mirrors ``IRDevice.reorder_commands``.

        Keyed by id, not fingerprint: two signals on a remote can share a
        fingerprint (the byte-hash tiebreaker), so fingerprints are not a
        valid reorder key.

        Raises :class:`ValueError` on mismatch and leaves ``self.signals``
        untouched.
        """
        if len(signal_ids) != len(set(signal_ids)):
            raise ValueError("Duplicate signal ids in reorder list")
        current = {s.id for s in self.signals}
        requested = set(signal_ids)
        if requested != current:
            missing = current - requested
            unknown = requested - current
            details: list[str] = []
            if missing:
                details.append(f"missing {sorted(missing)}")
            if unknown:
                details.append(f"unknown {sorted(unknown)}")
            raise ValueError(
                "Reorder list does not match current signals: "
                + ", ".join(details)
            )

        by_id = {s.id: s for s in self.signals}
        self.signals = [by_id[sid] for sid in signal_ids]

    def to_dict(self) -> dict[str, Any]:
        return _with_extra({
            "id": self.id,
            "fingerprint": self.fingerprint,
            "protocol": self.protocol,
            "device_address": self.device_address,
            "label": self.label,
            "signals": [s.to_dict() for s in self.signals],
            "hit_count": self.hit_count,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "dismissed": self.dismissed,
            "source": self.source,
            "order": self.order,
            "vendor_entity_id": self.vendor_entity_id,
            "appliance": self.appliance,
            "promoted_to": self.promoted_to,
            "promoted_to_remote": self.promoted_to_remote,
            "source_wig": dict(self.source_wig) if self.source_wig else None,
            "store_integration": self.store_integration,
            "store_id": self.store_id,
            "store_subdevice": self.store_subdevice,
            **(
                {
                    "medium": MEDIUM_RF,
                    "rf_header_shape": self.rf_header_shape,
                    "rolling_state": self.rolling_state,
                }
                if self.medium == MEDIUM_RF else {}
            ),
            **(
                {"rf_learned": [dict(rule) for rule in self.rf_learned]}
                if self.rf_learned else {}
            ),
            **({"rf_recognized": True} if self.rf_recognized else {}),
            **(
                {"rf_retired": [dict(r) for r in self.rf_retired]}
                if self.rf_retired else {}
            ),
            **({"rf_took": list(self.rf_took)} if self.rf_took else {}),
            **(
                {"rolling_notice_dismissed": True}
                if self.rolling_notice_dismissed else {}
            ),
            **({"rf_kind": self.rf_kind} if self.rf_kind else {}),
        }, self._extra)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UnknownDevice:
        return _carry_extra(cls(
            id=data.get("id") or _new_id(),
            fingerprint=data.get("fingerprint", ""),
            protocol=data.get("protocol"),
            device_address=data.get("device_address"),
            label=data.get("label"),
            signals=[
                UnknownSignal.from_dict(s)
                for s in (data.get("signals") or [])
            ],
            hit_count=int(data.get("hit_count", 0)),
            first_seen=data.get("first_seen") or _now_iso(),
            last_seen=data.get("last_seen") or _now_iso(),
            dismissed=bool(data.get("dismissed", False)),
            source=data.get("source", "sniffed"),
            order=int(data.get("order", 0)),
            vendor_entity_id=data.get("vendor_entity_id"),
            appliance=data.get("appliance"),
            promoted_to=data.get("promoted_to"),
            promoted_to_remote=data.get("promoted_to_remote"),
            source_wig=data.get("source_wig") or None,
            store_integration=data.get("store_integration"),
            store_id=data.get("store_id"),
            store_subdevice=data.get("store_subdevice"),
            **(
                {
                    "medium": MEDIUM_RF,
                    "rf_header_shape": data.get("rf_header_shape"),
                    "rolling_state": data.get("rolling_state"),
                }
                if data.get("medium") == MEDIUM_RF else {}
            ),
            rf_learned=[
                dict(rule) for rule in (data.get("rf_learned") or [])
                if isinstance(rule, dict)
            ],
            rf_recognized=data.get("rf_recognized") is True,
            rf_retired=[
                dict(r) for r in (data.get("rf_retired") or [])
                if isinstance(r, dict) and isinstance(r.get("decoded_fingerprint"), str)
            ],
            rf_took=[
                f for f in (data.get("rf_took") or []) if isinstance(f, str)
            ],
            rolling_notice_dismissed=data.get("rolling_notice_dismissed") is True,
            rf_kind=(
                data.get("rf_kind") if isinstance(data.get("rf_kind"), str)
                and data.get("rf_kind") else None
            ),
        ), data, _KNOWN_CATALOG_DEVICE)
