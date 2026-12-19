"""Save as wig: serialize a HAIR device's command set into a wig.

Export scope narrowed to DEVICES ONLY (owner ruling 2026-08-03).
Sniffer, Clipper and Plucker remotes no longer export directly; they
go through Make Device first, so a wig is always born from something
somebody could actually press. That is what makes an attestation
possible at birth: a catalog remote has no emitter routing, so nobody
could have tested the codes they were about to vouch for.

The wig keeps its ``origin`` stamp, which now always reads ``device``
for a fresh export. The other three values (``captured``, ``clipped``,
``plucked``) still arrive on wigs written by earlier versions and by
other tools, and the editor popover still explains them.

Raw Pronto is the payload. Signals that carry a Pronto code ship it
verbatim; raw-timing-only signals convert through ``raw_to_pronto``;
a signal with neither is skipped and counted, never guessed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .const import MAX_DITTO_COUNT, RF_GAP_MEASURED
from .ir_command import carrier_or_default, raw_to_pronto
from .models import IRDevice, is_group, is_rf
from .rf_send import rolling_row
from .wig_format import (
    RF_FREQUENCY_MAX_HZ,
    RF_FREQUENCY_MIN_HZ,
    ClimateMatrix,
    Wig,
    WigRf,
    WigSignal,
)

# Device-type to wig kind. THE RULE: a device type maps to a kind only
# when one word on KIND_LIST is the unmistakable default for it.
# Everything else exports with NO kind and the dropdown asks the
# person, because a guess here writes a word into a file that travels
# to other people's closets.
#
# The three that stay each have a word of the same name that covers
# nearly every device of that type; the other words seeding those types
# (heater and fireplace on ac, airpurifier on fan, candles on light) are
# the unusual case, and the dropdown is right there to correct the
# default.
#
# media_player has always stayed out: tv, monitor, projector, soundbar,
# receiver and six more live there, with no default among them. screen
# left with it on 2026-09-16, when windowcovering joined the list -- a
# projection screen and a motorized blind are both SCREEN devices, and
# this table used to stamp "screen" on the blind. switch and other say
# nothing about what the hardware is.
_KIND_BY_DEVICE_TYPE = {
    "ac": "ac",
    "fan": "fan",
    "light": "light",
}

@dataclass
class WigBuild:
    """An export attempt: the wig (or None) plus skip accounting."""

    wig: Wig | None
    skipped: int
    # Which source row each built signal came from, in step with
    # ``wig.signals``. Command id for a device export, signal id for a
    # catalog one. The save dialog needs this because the two lists are
    # NOT parallel: a signal with no usable Pronto is skipped, so index
    # 4 of the wig can be command 6 of the device, and a plan row that
    # guessed would attach a claim to the wrong command.
    sources: list[str] = field(default_factory=list)
    # Receipts for values the export deliberately changed rather than
    # refused. Currently only the bypass x ditto drop: a raw blob has no
    # ditto grammar, so a nonzero ditto on a pinned command cannot ride
    # along, and silently zeroing it would be the kind of quiet edit this
    # format exists to prevent. Same shape as the adapters' skipped
    # list: human strings, surfaced beside the export.
    notes: list[str] = field(default_factory=list)


def wig_rf_of(row) -> WigRf | None:
    """A radio row's code as a wig's ``rf`` object, or None.

    The stored frame ends on its gap when the gap was measured
    (rf-send-doors.md section 1); the wig carries the frame without it
    and the gap apart. An assumed gap is not written: the next install
    assumes its own. None when the row has no usable frequency or frame.
    """
    hz = getattr(row, "rf_frequency_hz", None)
    if not hz or not (RF_FREQUENCY_MIN_HZ <= int(hz) <= RF_FREQUENCY_MAX_HZ):
        return None
    frame = [int(v) for v in (row.raw_timings or []) if v]
    trailing = None
    while frame and frame[-1] < 0:
        trailing = -frame.pop()
    while frame and frame[0] < 0:
        frame.pop(0)
    if len(frame) < 2:
        return None
    gap = None
    if getattr(row, "rf_frame_gap_source", None) == RF_GAP_MEASURED:
        gap = getattr(row, "rf_frame_gap_us", None) or trailing
    elif trailing:
        gap = trailing
    modulation = (getattr(row, "rf_modulation", None) or "ook").lower()
    return WigRf(
        frequency_hz=int(hz),
        frame=frame,
        modulation=modulation,
        frame_gap_us=int(gap) if gap else None,
    )


def _pronto_for(
    protocol: str | None,
    code: str | None,
    raw_timings: list[int] | None,
    frequency: int | None,
) -> str | None:
    if protocol == "PRONTO" and code:
        return code
    if raw_timings:
        try:
            return raw_to_pronto(
                list(raw_timings), frequency=carrier_or_default(frequency)
            )
        except Exception:
            return None
    return None


def _ditto_for_export(
    alias: str, repeat_count: int | None, bypass: bool
) -> tuple[int, str | None]:
    """The wig's ditto value for one command, plus a receipt if dropped.

    Bypass and dittos are mutually exclusive (owner ruling). A raw blob
    has no ditto grammar: only the encoder can render a shortened repeat
    frame, so platform-level repetition of raw bytes is whole-blob
    repetition, which is send_count's job. Writing a nonzero ditto onto
    a pinned signal would also contradict the pin's whole promise --
    these bytes are the payload, do not improve them.

    The drop is announced rather than silent. A wig that quietly lost a
    value the author set is the failure this format exists to prevent.
    """
    value = max(0, min(int(repeat_count or 0), MAX_DITTO_COUNT))
    if bypass and value:
        return 0, (
            f"{alias}: dittos ({value}) dropped, the code is pinned to "
            "raw and a raw blob carries its repeats in the bytes"
        )
    return (0 if bypass else value), None



def _suspected(signal_store: Any, command: Any) -> bool:
    check = getattr(signal_store, "suspected_row", None)
    if check is None:
        return False
    try:
        return check(command) is True
    except Exception:  # a lookup must never break an export
        return False


def build_wig_from_device(
    device: IRDevice,
    matrix: ClimateMatrix | None = None,
    *,
    signal_store: Any = None,
) -> WigBuild:
    """Serialize a HAIR device's command set into a wig.

    ``matrix`` is the device's climate lattice, when it has one. It
    rides into the wig as-is. Without it a matrix device exported only
    its depth-0 extras -- the handful of ordinary buttons beside the
    lattice -- and the thousands of cells that ARE the device were
    silently left behind.

    ``signal_store`` is the Sniffer's catalog, when there is one: a
    radio row from a card whose every press is different is left out
    the way a rolling code is.
    """
    signals: list[WigSignal] = []
    sources: list[str] = []
    notes: list[str] = []
    skipped = 0
    for i, command in enumerate(device.commands, start=1):
        # A PORTHOLE IS NOT A SIGNAL (owner bench 2026-09-22). A row
        # carrying ``matrix_cell`` is a VIEW of a lattice cell -- the
        # comb mints one over a flagged cell so it can be tested and
        # repaired -- and the cell it looks at is already in the
        # matrix that rides out below. Minting it as a flat signal too
        # wrote the same code twice into the wig, and the copy arrived
        # at the next person as a plain command that is no longer a
        # view of anything: adopting it gave them "Cool 22" beside a
        # lattice that already has cool / 22, which they can then edit
        # or delete without the lattice noticing. Not counted as
        # skipped either: skipped means a code that could not be
        # exported, and this one is exported, as a cell.
        if command.matrix_cell:
            continue
        # A GROUPED COMMAND STAYS HOME (grouped-signals.md). A wig is one
        # device's codes; a group points at other devices' commands, so
        # it is left out and said, the same way a rolling code is.
        if is_group(command):
            skipped += 1
            alias = (command.name or "").strip() or f"Command {i}"
            notes.append(
                f"{alias} is a grouped signal and was left out: it points "
                "at other devices' commands."
            )
            continue
        # A RADIO ROW TRAVELS AS ``rf`` (hair-wig/5, RF send round). Its
        # frame has no Pronto form (a radio carrier rounds to a zero
        # frequency word), so it is written as its own object. A row
        # with no frequency cannot be sent or digested by its band, so
        # it is the one radio row still left out, and named.
        if is_rf(command):
            alias = (command.name or "").strip() or f"Command {i}"
            if not command.raw_timings:
                # A button still waiting for one press has no code at all
                # (radio trigger fix): say that, not "no frequency".
                skipped += 1
                notes.append(f"{alias}: no code yet; press the button once")
                continue
            # A captured rolling code is never sent, so it never leaves as
            # a sendable row either.
            if rolling_row(command) is not None:
                skipped += 1
                notes.append(
                    f"{alias} is a rolling code and was left out: HAIR "
                    "never sends a rolling code it heard."
                )
                continue
            # A row from a remote whose every press is a different code
            # is never sent either.
            if _suspected(signal_store, command):
                skipped += 1
                notes.append(
                    f"{alias} was left out: its remote's code changes on "
                    "every press."
                )
                continue
            rf = wig_rf_of(command)
            if rf is None:
                skipped += 1
                notes.append(
                    f"{alias} is a radio code with no frequency set and "
                    "was left out. Set its frequency in the editor, then "
                    "save again."
                )
                continue
            signals.append(WigSignal(
                alias=alias, pronto="", send_count=command.send_count,
                send_spacing_ms=command.send_spacing_ms, rf=rf,
            ))
            sources.append(command.id)
            continue
        pronto = _pronto_for(
            command.protocol,
            command.code,
            command.raw_timings,
            getattr(command, "frequency", None),
        )
        if pronto is None:
            skipped += 1
            continue
        alias = (command.name or "").strip() or f"Command {i}"
        ditto, note = _ditto_for_export(
            alias, command.repeat_count, command.tx_force_raw,
        )
        if note:
            notes.append(note)
        signals.append(WigSignal(
            alias=alias, pronto=pronto, send_count=command.send_count,
            # A tuned spacing travels with the codes for the same
            # reason the raw pin does: the next person should get the
            # cadence this device was proved at, not rediscover it
            # (GH #151). It rides beside send_count and stays out of
            # every digest.
            send_spacing_ms=command.send_spacing_ms,
            # The raw pin travels with the codes (Highlights, GH #78).
            # Dropping it here is what made a repaired device export a
            # wig that arrived broken for the next person.
            bypass_protocol=command.tx_force_raw,
            ditto_count=ditto,
        ))
        sources.append(command.id)
    if not signals and matrix is None:
        return WigBuild(None, skipped, sources, notes)
    build = WigBuild(
        Wig(
            name=(device.name or "Exported Device").strip()
            or "Exported Device",
            signals=signals,
            climate=matrix,
            origin="device",
            # Where the seed came from (v0.9.5, plan 5.4). A device
            # built by converting a downloaded file says so in the wig
            # it later becomes, so shop tooling can spot siblings whose
            # bytes drifted. A device adopted from a closet wig carries
            # a ``source_wig_id`` instead, and that path is an UPDATE,
            # not a conversion.
            converted_from=device.source_file or None,
            # Kind auto-stamp (v0.8.0): the HAIR device already knows
            # what it is for the UNAMBIGUOUS types. media_player is
            # deliberately absent (tv? soundbar? receiver?) -- the
            # signing prompt asks the human in that case. Any explicit
            # kind from the export dialog overrides this in the WS
            # handler.
            kind=_KIND_BY_DEVICE_TYPE.get(
                getattr(device.device_type, "value", device.device_type)
            ),
        ),
        skipped,
        sources,
        notes,
    )
    # The KEEP outcomes ride out with the codes. Parked on the wig
    # rather than stamped, because the comb receipt they belong inside
    # is written later, by the re-comb on the way to the closet.
    from .tangles import carry_attestations

    carry_attestations(build.wig, device)
    return build


def carry_descriptive(built: Wig, source: Wig) -> list[str]:
    """Fill a minted successor's empty descriptive fields from the wig
    it succeeds. Returns the names of the fields carried.

    THE DEVICE HOLDS NONE OF THESE (owner bench 2026-09-22). A HAIR
    device knows its name, its type and its codes; brand, model, notes
    and the identity anchors live on the wig alone, so a mint built
    from the device started blank in all of them and the write-through
    handed the next person a wig that had lost its own brand and model.
    Only EMPTY fields are filled, so anything the device or the save
    dialog does have a newer value for wins: ``kind`` is stamped from
    the device type when the type is unambiguous, and that stamp stands.
    """
    carried: list[str] = []
    for name in ("brand", "model", "notes", "kind"):
        if not getattr(built, name, None) and getattr(source, name, None):
            setattr(built, name, getattr(source, name))
            carried.append(name)
    if not built.identifiers and source.identifiers:
        built.identifiers = {
            key: list(value) if isinstance(value, list) else value
            for key, value in source.identifiers.items()
        }
        carried.append("identifiers")
    return carried
