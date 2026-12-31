"""The hear side of a climate matrix (signpost 4, Track M).

A Remote minted from a matrix wig (or through either mirror door)
carries a COPY of the lattice, keyed by its own id in the same
``hair/matrices/`` folder the device side uses. The device's matrix is
the one it SENDS from; the remote's is the one it HEARS on. This module
owns the remote side of that file: reading it, holding it, matching
captured frames against its cells, and recording what was heard.

WHY THIS IS NOT A TRIGGER LOOKUP. A lattice is thousands of states, and
the lattice never auto-mints rows (the matrix rule) -- so cells cannot
live in ``IRTrigger`` or in ``get_triggers_for_signal`` without turning
a linear scan over a handful of triggers into a scan over thousands of
cells on every capture. Instead each matrix remote gets its own reverse
index, built once from its file and consulted right after the trigger
match, under the same not-echo gate. A cell that a user deliberately
promotes to a trigger is a plain trigger from that moment and matches
through the ordinary path; this listener stays the always-on reading of
the whole lattice.

IDENTITY TIERS, the one that is deliberately missing, and the one added
last. Cells are indexed by decoded fingerprint, by ``(S/L fingerprint,
byte_hash)``, and by ``byte_hash`` alone -- the order
``HAIRStore.match_command`` and ``pin_bindings`` already use. The
bare-fingerprint tier is NOT built here at all. AC frames are long state
blobs whose S/L patterns are near neighbours across a whole branch, so a
fingerprint-only match would report the wrong cell -- and reporting the
wrong state is worse than reporting none, because a wrong state is a
plausible lie the card would show with full confidence.

Beneath those sits the receiver-tolerant tier (2026-08-18), because the
byte hash does not survive a real air path for a lattice code: twenty
presses of one Mitsubishi cell through a microsecond-accurate
transmitter gave twenty byte hashes, none of them the file's. A cell is
always file-sourced, so every cell is indexed there; the gates are that
the CAPTURE must have decoded as nothing, and that a normalized value
two genuinely different cells claim is dropped rather than answered.
identity.py's normalized-fingerprint block carries the measurement.

THE INDEX BUILDS IN THE BACKGROUND, ONCE. Deriving identity per cell
runs the same decode the Sniffer runs: measured on the bench,
3.7 ms/cell on a Mitsubishi lattice and 0.8 ms/cell on a Gree one (the
cost tracks frame length, not cell count), so the census worst case of
2,689 cells is seconds of work. The build is dispatched as a task and
the frames that arrive meanwhile simply do not match (logged once per
remote); awaiting it on the capture path would delay a capture by
seconds to save one press.

That cost is paid ONCE, not once per boot: the built index is written
beside the matrix file as ``<id>.index.json`` and reloaded on the next
start, so restarts are instant. The stored index names the matrix it
came from by content hash and records the display unit its names were
built in, so a rewritten lattice or a flipped unit system rebuilds
instead of being believed. Every door that writes, copies or deletes a
matrix drops the index too.

AND IT IS PAID AT SETUP, NOT ON THE FIRST FRAME (0.10.1 item 3). The
lazy path above still exists, but nothing should ever need it at boot:
``async_warm_indexes`` runs once during setup, strictly before any
receiver is subscribed, so the first press after a restart matches.
Reading a stored index is 6 to 12 ms, which sounds like a race nobody
loses -- but a single-frame file-sourced code pressed in the first
moments after boot fell inside it, and a two-frame press only matched
because its SECOND frame arrived after the read. The lazy path stays as
the fallback for a remote minted at runtime, and the mint doors warm
their new lattice themselves so even that one rarely runs.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .const import (
    EVENT_STATE_HEARD,
    MATRIX_STATE_DEDUP_WINDOW_S,
    PRONTO_BYTE_HASH_BIN,
    PRONTO_GAP_THRESHOLD,
)
from .identity import (
    TIER_BYTE_HASH,
    TIER_DECODED,
    TIER_NORM_FP,
    NormFpIndex,
    tier_name,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .field_readers import Settings
    from .models import TriggerRemote
    from .storage import HAIRStore
    from .trigger_manager import TriggerManager
    from .wig_format import ClimateMatrix

_LOGGER = logging.getLogger(__name__)

#: A capture as ``CellIndex.match`` reads it: the received train in
#: signed microseconds (the capture path), or a Pronto (a stored code).
Capture = str | Sequence[int]

# One capture's identity, in ``CellIndex.match`` order: decoded
# fingerprint, S/L fingerprint, byte hash, normalized fingerprint, and
# the decode's coverage. Carried past the hearing so a pinned Device
# can be asked "which of YOUR cells is this frame?" when its lattice
# spells the same state with different words -- and so it can be asked
# with the same tolerance, and the same scepticism, the hearing had.
#: One capture's identity as ``CellIndex.match`` takes it: the four
#: tier values, then whether the decode explained the whole capture,
#: then the capture itself, as the receiver handed it over. The fifth
#: field joined the tuple on 2026-09-25; a decode that covers only part
#: of a capture is not that capture's identity. The sixth joined on
#: 2026-10-08, so the normalized tier can ask the heard cell's field map
#: what the capture says, on the device's index as on the remote's
#: (``CellIndex.match``).
_Identity = tuple[
    str | None, str | None, str | None, str | None, bool | None,
    Capture | None,
]

def _packed(identity: _Identity) -> _Identity:
    """The identity with a received train held as an int array.

    ``read_train`` reads any sequence of ints, so the packed train reads
    exactly as the list did. A value outside a C int (none is, for a
    receiver's microseconds) keeps the 64-bit form."""
    capture = identity[5] if len(identity) > 5 else None
    if capture is None or isinstance(capture, (str, array)):
        return identity
    try:
        packed = array("i", capture)
    except OverflowError:
        packed = array("q", capture)
    return (*identity[:5], packed)


#: "No cell has claimed this key yet", distinct from a cell that
#: claimed it with a discriminator of None.
_UNCLAIMED = object()


class _StateOrCode:
    """The refusal discriminator for a READ-BYTES cell.

    Two claimants of one key are the same thing when they are the same
    STATE -- two copies that differ only in a clock or timer byte (owner
    ruling 2026-09-30) -- or when they carry the same CODE: a file that
    stores one code under several labels, as dry and fan_only do when
    the unit ignores temperature (owner ruling 2026-09-30, measured on
    the #183 wig: 1,344 of 2,016 cells in 64 such groups) -- or when
    they carry the same BYTES in the same mode of the same lattice.

    THE BYTES HALF is for a lattice built from one capture per cell.
    SmartIR 1128 stores dry once per temperature, each cell its own
    capture: the captures read identically on every bit the map reads
    and differ by one mark-space pair outside them, so "same code?" says
    no to every pair, the key is refused, and the file refuses its own
    states. What the map decoded is the same, frame for frame and byte
    for byte (``identity.read_bytes_form``), so the unit cannot tell the
    two apart either. The two guards keep it to that case. Mode, because
    the owner's ruling that one code merges across modes is about
    identical WAVEFORMS, and stretching it to bytes would be a new
    ruling, not this fix: SmartIR 1100's byte-identical cells in two
    modes stay refused. Lattice, because a preset's cell can carry a
    main cell's bytes in another waveform, and merging them would hear
    every main press of that state as the preset. A cell with no byte
    form never merges by bytes.

    Any one half merges; only a pair that differs in all three is
    refused. Deliberately not an equivalence relation, so it is never
    hashed, and a key keeps every claimant (``build_cell_index``).
    """

    __slots__ = ("code", "form", "lattice", "mode", "state")
    __hash__ = None  # type: ignore[assignment]

    def __init__(
        self,
        state: tuple,
        code: object,
        form: str | None = None,
        mode: str | None = None,
        lattice: tuple | None = None,
    ) -> None:
        self.state = state
        self.code = code
        self.form = form
        self.mode = mode
        self.lattice = lattice

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _StateOrCode):
            return NotImplemented
        if self.state == other.state or self.code == other.code:
            return True
        return (
            self.form is not None
            and self.form == other.form
            and self.mode == other.mode
            and self.lattice == other.lattice
        )

    def __ne__(self, other: object) -> bool:
        equal = self.__eq__(other)
        return equal if equal is NotImplemented else not equal


@dataclass(frozen=True)
class CellHit:
    """One heard state, resolved to the lattice.

    Carries both the key (the fittings-ledger form, "cool/auto/23") and
    the display name, plus the coordinates themselves: the card rings
    the heard branch dimension by dimension, so it needs the parts, not
    only the string. ``power`` is set for the matrix's own off/on codes
    and None for every climate cell -- the two are mutually exclusive
    by construction, which is what makes the card's rest rings
    mutually exclusive without a rule of their own.
    """

    cell_key: str
    cell_name: str
    power: str | None = None
    mode: str | None = None
    fan: str | None = None
    swing: str | None = None
    temp: float | None = None
    sl_pattern: str | None = None
    # Which lattice this state belongs to, None for the main one
    # (extras-in-the-matrix-card.md item 5c). The coordinates alone
    # cannot say: every coordinate the lattices share carries a
    # different code, which is exactly why matching by identity finds
    # the right one and why the answer has to travel with the hit.
    axis: str | None = None
    lattice: str | None = None
    # WHAT THE PRESS DOES NOT PIN DOWN. Empty for a code the file
    # stores once. For a code it stores under several settings (every
    # temperature of dry, when the unit ignores temperature there), the
    # dimensions those cells disagree on, each with its sorted values:
    # ``(("temp", (18.0, ..., 30.0)),)``. The coordinates above stay the
    # representative's, the cell the index met last, because triggers,
    # the dedup window and the "+ Trigger" door all key on them; this is
    # what stops the hearing surfaces passing the representative's
    # temperature off as the one pressed.
    spanned: tuple[tuple[str, tuple], ...] = ()
    # The coordinates of every cell in that group, one tuple shared by
    # every hit of the group. On the hit because nothing else on it
    # names its group once the index has come back off disk, and the
    # card needs them to ring only the tiles that really are this code.
    members: tuple[tuple, ...] = ()


#: The four dimensions of a cell, in the order coordinates are written.
_DIMS = ("mode", "fan", "swing", "temp")


def _coords(cell: Any) -> tuple:
    """A cell's coordinates as a group records them: temperature as a
    float, so a coordinate read back from JSON compares equal."""
    temp = cell.temp
    return (cell.mode, cell.fan, cell.swing,
            None if temp is None else float(temp))


def _sorted_values(values: Any) -> tuple:
    """A dimension's values in one fixed order, None last.

    The order has to be the same in memory and after a round trip
    through the stored index, and a None can sit beside strings or
    numbers when one member lacks the dimension, which a bare sort
    would refuse to compare.
    """
    return tuple(sorted(
        set(values), key=lambda v: (v is None, "" if v is None else v),
    ))


def spanned_of(members: Any) -> tuple[tuple[str, tuple], ...]:
    """The dimensions a set of member coordinates disagrees on, with
    each dimension's values."""
    rows = list(members)
    out = []
    for position, dim in enumerate(_DIMS):
        values = _sorted_values(row[position] for row in rows)
        if len(values) > 1:
            out.append((dim, values))
    return tuple(out)


def spanned_dict(spanned: Any) -> dict[str, list]:
    """``spanned`` as every surface outside the hit renders it:
    ``{"temp": [18.0, ..., 30.0]}``. JSON-native, so it can sit in a
    stored index, an event, ``last_heard`` and a send's cell dict."""
    return {dim: list(values) for dim, values in spanned}


def _spanned_from_dict(rendered: Any) -> tuple[tuple[str, tuple], ...]:
    """The tuple form back from the dict rendering (a stored row)."""
    if not rendered:
        return ()
    return tuple(
        (dim, tuple(
            float(v) if dim == "temp" and v is not None else v
            for v in rendered[dim]
        ))
        for dim in _DIMS
        if dim in rendered
    )


@dataclass(frozen=True)
class CellGroup:
    """The cells of one lattice that the index hears as one code.

    What a file does when the unit ignores a setting: dry stored once
    per temperature with the same code each time. "One code" is the
    index's merge rule (``_StateOrCode``), so a lattice built from one
    capture per cell, whose captures of one state differ only outside
    the bits the map reads, is one group too. Built with the index and
    looked up from any member cell's TEXT, by
    ``CellIndex.groups[(lattice, digest)]``; see ``build_cell_index``.

    ``lattice`` is None for the main lattice and ``(axis, key)`` for an
    extra. ``members`` is every member's coordinates, in lattice order.
    ``digests`` is every member's text digest, which can be several:
    the group is HAIR's quantized idea of one code, so a lattice built
    from captures holds one code as several texts. ``full_branches`` is
    every ``(mode, fan, swing)`` branch all of whose cells are members,
    which is where the unit demonstrably ignores temperature.
    """

    lattice: tuple[str, str] | None
    members: tuple[tuple, ...]
    digests: frozenset[str]
    full_branches: frozenset[tuple]


@dataclass
class CellIndex:
    """Reverse index over one lattice's cells, by identity tier.

    The lattice twin of ``pin_bindings.DeviceCommandIndex``. No
    ``fp_legacy`` map exists here on purpose -- see the module
    docstring.
    """

    decoded: dict[str, CellHit] = field(default_factory=dict)
    fp_bytehash: dict[tuple[str, str | None], CellHit] = field(
        default_factory=dict
    )
    bytehash: dict[str, CellHit] = field(default_factory=dict)
    # The receiver-tolerant tier (2026-08-18). A lattice cell is always
    # file-sourced, so every cell earns it; the gate that matters is on
    # the capture side, in match().
    norm_fp: NormFpIndex = field(default_factory=NormFpIndex)
    # Every merged group, reachable from any member cell by
    # ``(lattice, digest of its normalized Pronto)``: None for the main
    # lattice and ``(axis, key)`` for an extra, since an extra can hold
    # a main cell's exact text. One shared ``CellGroup`` per group. The
    # send side reads this on the DEVICE's own index, never the
    # remote's: what was sent is the device's fact.
    groups: dict[tuple, CellGroup] = field(default_factory=dict)
    # THE KEYS ONLY THE BYTES HALF KEEPS. ``(tier, key)`` for every key,
    # on any of the four tiers, that the rule before the bytes half of
    # ``_StateOrCode`` would have refused and that now answers. Such a
    # key answered nothing before, so every press that reached it went on
    # down the tiers, and it still does: ``match`` asks it last, for a
    # press nothing else hears. See ``build_cell_index``.
    held_back: set[tuple[str, Any]] = field(default_factory=set)
    # For each held-back plain-tier key (``decoded``, ``fp_bytehash``,
    # ``bytehash``): ``{norm_fp: hit}``, the last claimant of each
    # normalized fingerprint among its claimants. When such a key does
    # answer, a press of one of its claimants' waveforms is named as that
    # claimant rather than as the key's representative.
    by_waveform: dict[tuple[str, Any], dict[str, CellHit]] = field(
        default_factory=dict
    )
    # WHAT THE NORMALIZED TIER'S CELLS READ AS (2026-10-08). For each
    # normalized key whose every claimant's code a field map reads: the
    # settings that map reads from each claimant, all of one family. A
    # key with a claimant no map reads has no entry, and answers as it
    # always did. See ``match``.
    norm_readings: dict[str, tuple[Settings, ...]] = field(
        default_factory=dict
    )

    # The normalized values of the opening frames this lattice's settings
    # share. They are in no map here; a trigger on the Remote asks
    # (``MatrixListener.refuses_waveform``), after a restart too.
    openings: set[str] = field(default_factory=set)
    # The normalized values refused above because settings with different
    # codes claim them, for the same question. A value refused for copies
    # of one code is not here: firing for any of them is right.
    shared: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(
            self.decoded or self.fp_bytehash or self.bytehash or self.norm_fp
        )

    def match(
        self,
        decoded_fingerprint: str | None,
        signal_fingerprint: str | None,
        byte_hash: str | None,
        norm_fp: str | None = None,
        decode_covers: bool | None = None,
        capture: Capture | None = None,
    ) -> tuple[CellHit, int] | None:
        """The cell this capture is and the tier that said so, or None.

        Same tier order as every other matcher in HAIR, minus the bare
        fingerprint: an AC blob's S/L pattern is a near neighbour of its
        whole branch, so a fingerprint-only match would report the wrong
        cell, and a wrong state is a plausible lie the card would show
        with full confidence.

        The normalized fingerprint is last, and only for a capture
        NOTHING could decode. A frame that decoded has already been
        answered by tier 1 -- if its decoded identity is not in this
        lattice, the honest answer is that this lattice does not hold
        it, not that something of a similar shape does.

        A NON-COVERING DECODE IS NOT AN IDENTITY (owner bench
        2026-09-25). ``decode_covers is False`` means the decoder
        explained a fraction of the capture and nothing about the rest:
        every DAIKIN216 code reads as the same
        ``KASEIKYO64:0xda11:0x20f000000002`` because the decoder only
        ever reads the constant frame 0. Tier 1 is skipped for such a
        capture, and -- because the decode told us nothing -- the
        normalized tier is allowed to answer, which the old "only if
        nothing decoded" wording would have blocked.

        A KEY ONLY THE BYTES HALF KEEPS ANSWERS LAST (``held_back``).
        Before the bytes half such a key was refused, so a press that
        reached it went on to the next tier, and whatever answered there
        is the cell the press was heard as, and the text a pinned device
        was sent. It still goes on: every key the old rule kept answers
        first, in the usual order, exactly as it did, and a held-back key
        answers only a press none of them hears. Asking it in its turn
        instead was measured wrong on a constructed lattice: the S/L
        pattern a capture lands on says nothing about its normalized
        waveform (DAIKIN216's one-space of 1300 us sits on the S/L
        threshold of 1273 us), so the composite key a press lands on can
        hold none of its own waveform's cells, or hold an earlier one
        than the normalized tier answers, and its answer would be
        another cell, sent as another text. When held-back keys do
        answer, the first that names the press's own waveform answers
        with that waveform's cell: a plain-tier key whose ``by_waveform``
        holds it, or the normalized key, which is that waveform. Only
        when none of them does is the press named as the representative
        of the first held-back key it reached; a composite key reached
        first can hold none of the press's waveform while a later key
        names it.

        THE NORMALIZED TIER DOES NOT CONTRADICT THE MAP (2026-10-08). That
        tier quantizes a waveform to a few levels, so a receiver's drift
        across one level boundary makes a press's fingerprint its
        neighbour's, and the neighbour answers: on the 2026-10-08 air
        bench, TCL112 ``heat_cool/level1/83`` was heard as ``level1/72``,
        and the capture's own bytes said 83. So when that tier would
        answer and ``capture`` (the capture itself) is given, the map
        that reads the cell's code reads the capture too, and a capture
        it reads as other settings than every claimant of the key is not
        answered there. A capture that map cannot read is answered as
        before: the tier exists to hear glitched presses and lone pieces
        the map declines, and on the harness model and both air benches
        refusing those would have cost thousands of correct hearings to
        cut three wrong ones. Without ``capture`` nothing is compared.
        """
        skipped_decode = decode_covers is False
        tiers: list[tuple[str, Any, CellHit | None, int]] = []
        if (
            decoded_fingerprint
            and not skipped_decode
            and decoded_fingerprint in self.decoded
        ):
            tiers.append(("decoded", decoded_fingerprint,
                          self.decoded[decoded_fingerprint], TIER_DECODED))
        if signal_fingerprint or byte_hash:
            key = (signal_fingerprint, byte_hash)
            tiers.append(("fp_bytehash", key, self.fp_bytehash.get(key),
                          TIER_BYTE_HASH))
        if byte_hash is not None:
            tiers.append(("bytehash", byte_hash, self.bytehash.get(byte_hash),
                          TIER_BYTE_HASH))
        if norm_fp and (not decoded_fingerprint or skipped_decode):
            tiers.append(("norm_fp", norm_fp, self.norm_fp.get(norm_fp),
                          TIER_NORM_FP))
        own: tuple[CellHit, int] | None = None
        first: tuple[CellHit, int] | None = None
        for tier, key, hit, number in tiers:
            if hit is None:
                continue
            # Here rather than on the answer: a held-back normalized key
            # answers through ``own`` or ``first`` below, and a vetoed
            # hit must not win either way.
            if tier == "norm_fp" and self._contradicted(key, capture):
                continue
            if (tier, key) not in self.held_back:
                return (hit, number)
            if own is None:
                named = self._waveform(tier, key, norm_fp)
                if named is not None:
                    own = (named, number)
            if first is None:
                first = (hit, number)
        return own or first

    def _contradicted(self, key: str, capture: Capture | None) -> bool:
        """Does the capture's family map read it as other settings than
        every cell under this normalized key?"""
        readings = self.norm_readings.get(key)
        if not readings or not capture:
            return False
        from .field_readers import read_settings, settings_differ

        got = read_settings(capture, readings[0][0])
        if got is None:
            return False
        return all(settings_differ(got[1], values) for _f, values in readings)

    def _waveform(
        self, tier: str, key: Any, norm_fp: str | None
    ) -> CellHit | None:
        """A held-back key's cell of the capture's own waveform, or None
        when the key does not name that waveform."""
        if not norm_fp:
            return None
        if tier == "norm_fp":
            return self.norm_fp.get(norm_fp)
        return self.by_waveform.get((tier, key), {}).get(norm_fp)


def build_cell_index(
    matrix: ClimateMatrix, display_unit: str | None = None
) -> CellIndex:
    """Index every cell (and both power codes) by identity.

    Pure and blocking: callers run it in the executor. A cell whose
    Pronto does not validate is skipped -- it could never be heard
    anyway.

    NO TIER ANSWERS FOR TWO DIFFERENT CODES (owner bench 2026-09-25).
    Last write used to win on every tier, on the reasoning that two
    cells sharing a waveform ARE the same press and the file's later
    row is the one a send would use. The first half of that is still
    true and still honoured. The second half assumed a shared key meant
    a shared waveform, and on a Daikin lattice it does not: identity
    below is computed from frame 0 alone, so all 520 states of an
    FTXS50KVM share one decoded fingerprint, one S/L fingerprint and
    one byte hash, and "the file's later row" was the Off code, added
    after the cells. Every press of that handset reported Off, and a
    remote pinned to a Daikin device sent Off for every button.

    So every tier now applies the rule ``NormFpIndex`` already applied
    to its own: a key claimed by two cells whose WHOLE codes differ is
    poisoned and answers nothing, while a key two cells claim with the
    SAME code still resolves. ``whole_code_discriminator`` is what
    "same code" means here, and it is quantized, so a capture-built
    lattice holding one waveform twice still counts it once.

    The result for a Daikin is that nothing matches at all, which is
    the honest answer until payload-frame identity lands: better to
    hear nothing than to name a state nobody pressed.

    A READ-BYTES FAMILY ALSO MERGES ON ITS BYTES (2026-10-01). A lattice
    built from one capture per cell holds one state as several codes
    that differ only outside the bits the map reads, and "same code?"
    refused every one of their keys, so the file refused its own states.
    Two such claimants are now one thing when the map decoded the same
    bytes from them, in the same mode of the same lattice; the guards
    and the reasons are on ``_StateOrCode``. Every claimant is checked,
    not only the last (``_claim``).

    A PRESS HEARD BEFORE IS HEARD AS THE SAME CELL. A key the bytes half
    keeps, and the rule before it would have refused, answered nothing
    before; every press that reached it went on down the tiers and was
    heard as whatever answered there, and a pinned device was sent that
    cell's text. So the build records those keys (``CellIndex.held_back``)
    and ``match`` asks them only after every other key, which keeps every
    earlier answer exactly; they answer only presses nothing else hears.
    For such a key on a plain tier the build also keeps its claimants by
    normalized fingerprint (``CellIndex.by_waveform``), so when it does
    answer, a press of one of its claimants' waveforms is named as that
    claimant. The representative itself is unchanged, so ``cell_key``,
    triggers minted on it, the dedup window and the coalescer keys do
    not move.

    The one exception is a key the old rule kept and the every-claimant
    rule refuses (``_claim``). A press that key answered is not simply
    refused: it goes on down the tiers, and a lower tier may name
    another cell. That takes a chain the old rule never compared end to
    end (one state filed twice with an unread byte changed, one of the
    two codes filed again under another label): on randomized synthetic
    DAIKIN216 lattices built to provoke it, 395 presses departed this
    way, 361 to nothing and 34 to another cell; on the field packs, the
    SmartIR corpus and the golden sources it measured 0.

    ONE IDENTITY FORM, and it is not the file's. ``wig_signal_identity``
    hashes the canonical (wire) Pronto -- see identity.py's
    canonical-form block for why a lattice code's trailing gap word does
    not survive the capture path, and what it cost before 2026-08-17.
    Do not add a second form here: if a cell ever fails to match a real
    frame, the answer is in that helper, not in another dict key.

    The normalized fingerprint is built from the cell's TIMINGS rather
    than its code text, and a value two genuinely different cells claim
    is dropped rather than won by whichever came last (identity.py's
    NormFpIndex). On the bench closet that costs a handful of lattices a
    handful of cells, and it is the price of never naming the wrong
    state.

    A KEY THAT MERGES A GROUP NAMES THE GROUP. A key several cells
    claim with the same code keeps the last of them, which is the right
    code and the wrong setting: a file stores dry once per temperature
    with one code when the unit ignores temperature there, so a dry
    press was heard as "dry / fan: auto / 30", whatever the handset
    showed, and a pinned unit's card moved to 30. Ten of the fifteen
    field packs do this somewhere. So after the cells are added, the
    cells of each lattice are grouped into the cells the index hears as
    one code, and every stored hit of a group of two or more learns
    what the group spans and is named for it ("dry / fan: auto /
    18-30"). Its coordinates and ``cell_key`` stay the representative's,
    so every key resolves exactly as it did and a trigger minted on the
    old name still fires. ``_merged_groups`` and ``_attach_groups`` have
    the rules.
    """
    from .event_parser import EventParser
    from .field_readers import read_settings
    from .identity import (
        canonical_pronto,
        norm_fingerprint,
        read_bytes_form,
        shared_opening_fingerprint,
        whole_code_discriminator,
    )
    from .wig_climate import (
        cell_display_name,
        spanned_display_name,
        state_display_name,
    )
    from .wig_format import cell_key
    from .wig_identity import wig_signal_identity

    index = CellIndex()
    # Every claimant of every tier key, as (hit, discriminator, normalized
    # fingerprint), and the keys whose claimants are not all one thing.
    # Kept for the build only and dropped with it: a list per key on the
    # cached index would hold megabytes for the life of the remote, and
    # the index read back from disk would differ from a fresh one. The
    # normalized tier is bookkept here too, writing ``NormFpIndex``'s
    # ``refs`` and ``ambiguous`` directly, so that class keeps the
    # last-claimant rule its other users (the known-command index and
    # the pin map, whose discriminators are plain strings) rely on.
    stores: dict[str, dict] = {
        "decoded": index.decoded,
        "fp_bytehash": index.fp_bytehash,
        "bytehash": index.bytehash,
        "norm_fp": index.norm_fp.refs,
    }
    claims: dict[str, dict[Any, list[tuple[CellHit, Any, str | None]]]] = {
        tier: {} for tier in stores
    }
    poisoned: dict[str, set] = {tier: set() for tier in stores}
    # The surviving keys the rule before the bytes half would have
    # refused: that rule compared a newcomer with the last claimant only,
    # and asked "same state or same code?". Ordered, so the stored index
    # is written the same way every time.
    refused_before: dict[str, dict[Any, None]] = {tier: {} for tier in stores}

    def _claim(
        tier: str, key: Any, code: Any, hit: CellHit, waveform: str | None
    ) -> None:
        """Put ``hit`` under ``key``, unless the key's claimants would not
        all be one thing.

        EVERY CLAIMANT, NOT THE LAST. ``_StateOrCode`` is not transitive:
        A may be the same thing as C and B as C while A and B are not.
        Checked against the last claimant only, whether such a key
        answered depended on the order of the file, and when it did it
        could name a state the press was not. So a newcomer must be the
        same thing as every claimant before it; a key whose claimants
        are not pairwise one thing is poisoned. For a plain discriminator
        equality is transitive and this is the old rule exactly.
        """
        if key in poisoned[tier]:
            return
        held = claims[tier].setdefault(key, [])
        if (held and key not in refused_before[tier]
                and not _same_before(held[-1][1], code)):
            refused_before[tier][key] = None
        if any(other != code for _hit, other, _waveform in held):
            _refuse(tier, key)
            return
        held.append((hit, code, waveform))
        stores[tier][key] = hit

    def _refuse(tier: str, key: Any) -> None:
        """Let ``key`` name nothing, whoever claimed it or will."""
        poisoned[tier].add(key)
        claims[tier].pop(key, None)
        stores[tier].pop(key, None)
        if tier == "norm_fp":
            index.norm_fp.ambiguous.add(key)

    # Every indexed code in the order it was added, for the merged
    # groups: see ``_merged_groups``.
    indexed: list[_Indexed] = []
    # The plain-tier claims (``decoded``, ``fp_bytehash``, ``bytehash``)
    # in the order the codes were added, each with the byte hash of a
    # code that forms no read key (None otherwise). They are made
    # after every code is added, in that same order, because whether
    # such a cell may claim one depends on the whole lattice: see
    # STRAY-BURST KEYS below.
    plain: list[tuple[str, Any, Any, CellHit, str | None, str | None]] = []
    # The timing keys the codes that form a read key would claim if
    # their family were not listed: the keys it left behind.
    left_behind: set[str] = set()
    # The timings of every code by its normalized value: see
    # ``CellIndex.shared``.
    trains: dict[str, list[list[int]]] = {}
    # The byte hashes of the codes the stray-burst floor took out.
    floored: set[str] = set()
    # What each indexed code's family map reads from it, by the hit it
    # was indexed as (None when no map reads it), and the family the last
    # code read as: a lattice is one family, so asking that map first
    # makes the sweep one map per cell. See ``CellIndex.norm_readings``.
    settings_of: dict[int, Settings | None] = {}
    last_family: list[str | None] = [None]

    def _add(
        pronto: str | None, hit_factory: Any, lattice: tuple | None,
        cell: Any = None,
    ) -> None:
        """Index one code under every tier it has a key for."""
        if not pronto:
            return
        identity = wig_signal_identity(pronto)
        if identity is None:
            return
        # The diamonds show what was HEARD, so the pattern comes off
        # the canonical form too.
        canonical = canonical_pronto(identity.pronto) or identity.pronto
        hit = hit_factory(EventParser._pronto_sl_pattern(canonical))
        code: Any = whole_code_discriminator(
            identity.raw_timings,
            identity.byte_hash or identity.fingerprint,
        )
        # A READ-BYTES family names its state by what the map reads, so
        # the refusal asks "same state, same code, or same bytes?" rather
        # than "same code?" alone: see ``_StateOrCode``. Asked of the
        # whole code only, two copies of one state that differ in a
        # clock byte would refuse each other and neither would ever be
        # heard. The read key and the byte form come from one decode.
        words = EventParser._parse_pronto_words(canonical)
        read = (
            None if words is None
            else read_bytes_form(EventParser._pronto_us(words))
        )
        if read is not None and read[0] == identity.byte_hash:
            code = _StateOrCode(
                ("state", hit.lattice, hit.cell_key, hit.power), code,
                form=read[1], mode=hit.mode, lattice=lattice,
            )
        waveform = norm_fingerprint(identity.raw_timings)
        if waveform:
            settings = read_settings(canonical, prefer=last_family[0])
            settings_of[id(hit)] = settings
            if settings is not None:
                last_family[0] = settings[0]
        unread = identity.byte_hash if read is None else None
        if read is not None and words is not None:
            behind = _timing_key(words)
            if behind is not None:
                left_behind.add(behind)
        # A STRAY BURST IS NOT AN IDENTITY: see STRAY-BURST KEYS below.
        stray = read is None and _stray_burst(
            words, EventParser._pronto_identity_timings(canonical)
        )
        if stray and identity.byte_hash is not None:
            floored.add(identity.byte_hash)
        # A DECODE THAT EXPLAINS PART OF THE CAPTURE IS NOT AN IDENTITY.
        # Indexing it would claim this cell IS that fingerprint, and on
        # a Daikin every cell would claim the same one.
        if (not stray and identity.decoded_fingerprint
                and identity.decode_covers is not False):
            plain.append(("decoded", identity.decoded_fingerprint, code,
                          hit, waveform, unread))
        if not stray and identity.fingerprint:
            plain.append(("fp_bytehash",
                          (identity.fingerprint, identity.byte_hash),
                          code, hit, waveform, unread))
        if not stray and identity.byte_hash is not None:
            plain.append(("bytehash", identity.byte_hash, code, hit,
                          waveform, unread))
        if waveform:
            _claim("norm_fp", waveform, code, hit, waveform)
            trains.setdefault(waveform, []).append(identity.raw_timings)
        # A SHARED OPENING NAMES NO SETTING. A press the map cannot read
        # gives the value of the family's opening frame, which every
        # setting shares. Refused outright rather than claimed: a remote
        # holding one setting would be its only claimant. A damaged code
        # no map reads is stored under that value too, and would answer
        # every such press.
        opening = shared_opening_fingerprint(identity.raw_timings)
        if opening and opening != waveform:
            _refuse("norm_fp", opening)
            index.openings.add(opening)
        indexed.append(_Indexed(
            hit=hit, cell=cell, lattice=lattice, inner=_inner_code(code),
            power=hit.power is not None,
        ))

    for cell in matrix.cells:
        _add(
            cell.pronto,
            lambda sl, cell=cell: CellHit(
                cell_key=cell_key(cell),
                cell_name=cell_display_name(
                    cell,
                    unit=matrix.unit,
                    display_unit=display_unit,
                    precision=matrix.precision,
                ),
                mode=cell.mode,
                fan=cell.fan,
                swing=cell.swing,
                temp=cell.temp,
                sl_pattern=sl,
            ),
            None,
            cell,
        )
    # EXTRAS ARE HEARD TOO (item 5c). The index is built from
    # matrix.cells alone before this, so a handset sending an Eco state
    # raised no state_heard and drew no LAST HEARD row, while the card
    # could browse that state and mint a trigger on it -- a trigger
    # that would then never fire. Matching is by identity, and an
    # extras code never collides with a main-lattice one, so these rows
    # add reach without taking any away.
    #
    # ``cell_key`` stays the bare coordinate form here, unqualified:
    # it is the fittings-ledger key and it changes in the fitting plan,
    # not in this one. The lattice travels on its own two fields.
    for extra in getattr(matrix, "extras", None) or ():
        for cell in extra.cells:
            _add(
                cell.pronto,
                lambda sl, cell=cell, extra=extra: CellHit(
                    cell_key=cell_key(cell),
                    cell_name=cell_display_name(
                        cell,
                        unit=matrix.unit,
                        display_unit=display_unit,
                        precision=matrix.precision,
                        lattice=extra.key,
                    ),
                    mode=cell.mode,
                    fan=cell.fan,
                    swing=cell.swing,
                    temp=cell.temp,
                    axis=extra.axis,
                    lattice=extra.key,
                    sl_pattern=sl,
                ),
                (extra.axis, extra.key),
                cell,
            )
    # The power codes belong to the main lattice: a cell of it that
    # carries Off's bytes is Off, never a group (``_merged_groups``).
    for power, pronto in (("off", matrix.off), ("on", matrix.on)):
        _add(
            pronto,
            lambda sl, power=power: CellHit(
                cell_key=power,
                cell_name=state_display_name(power),
                power=power,
                sl_pattern=sl,
            ),
            None,
        )
    # Which refused values stand for different codes. Compared without the
    # byte hash, which can differ between two copies of one code.
    index.shared.update(
        value for value in index.norm_fp.ambiguous - index.openings
        if len({whole_code_discriminator(t) for t in trains.get(value, ())}) > 1
    )
    # STRAY-BURST KEYS. Several MITSUBISHI144 files open many codes with
    # one stray mark and about 50 ms of silence, longer than the Pronto
    # gap threshold, so the byte-hash identity walk stops after that one
    # mark and every such code has the same one-word identity. Unlisted,
    # every such cell claims that key with a different whole code and it
    # answers nothing. Listed, every cell that reads moves to its read
    # key, and a damaged cell (one that does not read) is left as the
    # key's only claimant, so any capture that opens with that mark and
    # fails the read is heard as that cell and its code is sent: a cool
    # press heard as heat / 71 on SmartIR 1142. Two guards close it:
    #
    # - A code whose identity walk stopped at a gap after fewer values
    #   than any AC frame has, with more of the code after it, claims no
    #   plain-tier key (``_stray_burst``). This also closes the same key
    #   where it is live today, on any family: a lattice with one such
    #   cell heard every stray-mark capture as that cell, by luck when
    #   it was right. Nor does any other code that forms no read key
    #   claim a key the floor took out: a code that is the lead-in and
    #   nothing else carries that same one-word identity, and with the
    #   floored codes gone it would be left to answer alone.
    # - A code that forms no read key claims no plain-tier key that a
    #   code of the matrix which does form one (in any of its lattices,
    #   or a power code: one remote is one family) would claim on its
    #   timing identity if its family were not listed (``_timing_key``):
    #   a key its family left behind when it moved to read keys, which
    #   is how the damaged code came to answer alone. The same holds for
    #   a key a long lead-in leaves behind, such as a Daikin preamble
    #   every code of the file shares. This covers the power codes too:
    #   a damaged Off left alone on such a key would hear a glitched
    #   press as Off, send it, and turn the card off. A code whose
    #   timing key is its own keeps it: a press of its own text was
    #   heard as it, and still is.
    #
    # The normalized tier is claimed either way, so a press of such a
    # code's own waveform can still be heard as it there. The claims are
    # made here, in the order the codes were added, so every key that
    # survives keeps the claimants and the representative it had.
    #
    # Neither guard moved ``INDEX_FORMAT``: see the note beside it.
    for tier, key, code, hit, waveform, unread in plain:
        if unread is not None and (unread in left_behind or unread in floored):
            continue
        _claim(tier, key, code, hit, waveform)
    # The keys that answer last, and for those on a plain tier, which
    # claimant answers each waveform: see ``CellIndex.held_back`` and
    # ``CellIndex.by_waveform``. Last claimant per waveform, as the
    # normalized tier keeps.
    for tier, keys in claims.items():
        for key, held in keys.items():
            if key not in refused_before[tier]:
                continue
            index.held_back.add((tier, key))
            if tier == "norm_fp":
                continue
            waveforms: dict[str, CellHit] = {}
            for hit, _code, waveform in held:
                if waveform:
                    waveforms[waveform] = hit
            index.by_waveform[(tier, key)] = waveforms
    # What every claimant of each surviving normalized key reads as. All
    # or nothing: a claimant no map reads, or one another family's map
    # reads, could be what the capture is, so such a key compares nothing.
    #
    # ONLY A FIELD THE FILE VARIES IS COMPARED. The question is which of
    # the file's cells a press is, and a field every code of the family
    # carries with one value cannot tell two cells apart; it can only
    # refuse a press that sets it otherwise. GREE's fingerprint covers
    # its first frame and its map reads swing in the second, so a
    # handset with swing on, pressed against a file stored with swing
    # off, matches a cell on that tier and would be refused on a field
    # that names no cell. Such a field is kept as None, which compares
    # nothing (``settings_differ``).
    varies: dict[str, list[bool]] = {}
    seen: dict[str, tuple] = {}
    for settings in settings_of.values():
        if settings is None:
            continue
        family, values = settings
        if family not in seen:
            seen[family] = values
            varies[family] = [False] * len(values)
            continue
        for i, (a, b) in enumerate(zip(seen[family], values, strict=True)):
            if a != b:
                varies[family][i] = True
    for key, held in claims["norm_fp"].items():
        readings = [settings_of.get(id(hit)) for hit, _code, _wave in held]
        if not readings or any(r is None for r in readings):
            continue
        if len({family for family, _values in readings}) != 1:
            continue
        family = readings[0][0]
        index.norm_readings[key] = tuple(dict.fromkeys(
            (family, tuple(
                value if varies[family][i] else None
                for i, value in enumerate(values)
            ))
            for _family, values in readings
        ))
    claimed, hit_group = _merged_groups(indexed, claims)
    _attach_groups(
        index, matrix, claimed, hit_group,
        lambda cell, spanned, lattice: spanned_display_name(
            cell,
            spanned,
            unit=matrix.unit,
            display_unit=display_unit,
            precision=matrix.precision,
            lattice=lattice,
        ),
    )
    return index


@dataclass(frozen=True, slots=True)
class _Indexed:
    """One code the build indexed: its hit, the cell it came from (None
    for a power code), its lattice (None for the main one, power codes
    included), and the whole-code discriminator it claimed under."""

    hit: CellHit
    cell: Any
    lattice: tuple | None
    inner: Any
    power: bool


#: Fewer byte-hash identity values than this is no setting frame of any
#: AC protocol: the shortest frame a field map reads a setting from is
#: 32 bits, over sixty values. What comes in under it ahead of a gap is
#: a lead-in every code of the family shares (a stray mark, or
#: DAIKIN152's five-bit leader). See STRAY-BURST KEYS in
#: ``build_cell_index``.
_FRAME_FLOOR = 16


def _stray_burst(words: list[int] | None, timings: list[int] | None) -> bool:
    """Is this code's byte-hash identity a stray burst ahead of the code?

    True when the identity walk (``EventParser._pronto_identity_timings``)
    kept fewer than ``_FRAME_FLOOR`` values and the code has marks after
    them: the walk stopped at a gap, and what it hashed is the lead-in,
    not a frame. A code that is short as a whole is its own identity,
    which is how the tests' two-pair lattices are written."""
    if words is None or timings is None or len(timings) >= _FRAME_FLOOR:
        return False
    marks = sum(1 for word in words[4::2] if word)
    return marks > (len(timings) + 1) // 2


def _timing_key(words: list[int]) -> str | None:
    """The byte hash ``EventParser.pronto_byte_hash`` gives a code whose
    family is on neither identity list: the timing words up to the
    first end-of-signal gap, the tail stripped, binned and hashed. For a
    code that forms a read key it is the key its family would claim
    unlisted; see STRAY-BURST KEYS in ``build_cell_index``. Pinned
    against ``pronto_byte_hash`` with the family taken off the lists."""
    timings: list[int] = []
    for word in words[4:]:
        if word >= PRONTO_GAP_THRESHOLD:
            break
        timings.append(word)
    while timings and timings[-1] == 0:
        timings.pop()
    if timings and len(timings) % 2 == 0:
        timings.pop()
    if not timings:
        return None
    n = PRONTO_BYTE_HASH_BIN
    payload = ",".join(str(round(t / n) * n) for t in timings)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _same_before(held: Any, code: Any) -> bool:
    """Two claimants as the rule before the bytes half saw them: the
    same state or the same code. Anything else, including a read-bytes
    claimant against a plain one, was two different codes."""
    if isinstance(held, _StateOrCode) and isinstance(code, _StateOrCode):
        return held.state == code.state or held.code == code.code
    if isinstance(held, _StateOrCode) or isinstance(code, _StateOrCode):
        return False
    return held == code


def _inner_code(code: Any) -> Any:
    """The whole-code discriminator itself, out of a read-bytes wrapper.

    ``_StateOrCode`` is deliberately unhashable, because "same state OR
    same code OR same bytes" is not an equivalence; the code inside it
    is a plain string, and same-code is the relation a merged group
    starts from.
    """
    return code.code if isinstance(code, _StateOrCode) else code


def _merged_groups(
    indexed: list[_Indexed],
    claims: dict[str, dict[Any, list[tuple[CellHit, Any, str | None]]]],
) -> tuple[dict[tuple, list[tuple[Any, CellHit]]], dict[int, tuple]]:
    """The cells the index hears as one code, per lattice.

    ``({group key: [(cell, hit), ...]}, {id(hit): group key})``, members
    in lattice order.

    A GROUP IS A CONNECTED COMPONENT. Two cells are joined when they
    carry one whole code (the rule merged groups started from, and it
    holds whether or not any key survived: a lattice whose every key
    another cell poisoned still sends from its groups, so dropping them
    would bring back the dial moving on a dry press, on the device
    side), and when they are claimants of one key that survived. The
    second is what the bytes half of ``_StateOrCode`` adds: a lattice
    built from one capture per cell holds one state as several codes,
    and only the key they all claimed connects them. A poisoned key's
    claimants were dropped with it, so nothing a later claimant undid
    survives into a group.

    Three rules keep a component a group, each the merged-group rule as
    it was. Only cells of ONE lattice are joined: an extra holding a
    main cell's code is a coincidence between two lattices, not a
    setting the unit ignores. The power codes take part as members of
    the main lattice, and a component holding one is no group, nor is
    one whose code is Off's or On's in any lattice: a cell spelled with
    the Off bytes is malformed, and its stored hit is Off's, as it was.
    And a group is two or more cells.
    """
    parent = list(range(len(indexed)))
    position = {id(entry.hit): n for n, entry in enumerate(indexed)}

    def find(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    def join(nodes: list[int]) -> None:
        first: dict[tuple | None, int] = {}
        for n in nodes:
            lattice = indexed[n].lattice
            if lattice not in first:
                first[lattice] = n
                continue
            a, b = find(first[lattice]), find(n)
            if a != b:
                parent[max(a, b)] = min(a, b)

    by_code: dict[tuple, list[int]] = {}
    for n, entry in enumerate(indexed):
        if entry.inner is not None:
            by_code.setdefault((entry.lattice, entry.inner), []).append(n)
    for nodes in by_code.values():
        join(nodes)
    for keys in claims.values():
        for held in keys.values():
            join([position[id(hit)] for hit, _code, _waveform in held])

    power_codes = {
        entry.inner for entry in indexed
        if entry.power and entry.inner is not None
    }
    components: dict[int, list[int]] = {}
    for n in range(len(indexed)):
        components.setdefault(find(n), []).append(n)
    claimed: dict[tuple, list[tuple[Any, CellHit]]] = {}
    hit_group: dict[int, tuple] = {}
    for root, nodes in components.items():
        if any(
            indexed[n].power or indexed[n].inner in power_codes
            for n in nodes
        ):
            continue
        cells = [n for n in nodes if indexed[n].cell is not None]
        if len(cells) < 2:
            continue
        key = (indexed[cells[0]].lattice, root)
        claimed[key] = [(indexed[n].cell, indexed[n].hit) for n in cells]
        for n in cells:
            hit_group[id(indexed[n].hit)] = key
    return claimed, hit_group


def _attach_groups(
    index: CellIndex,
    matrix: Any,
    claimed: dict[tuple, list[tuple[Any, CellHit]]],
    hit_group: dict[int, tuple],
    name: Any,
) -> None:
    """Record every merged group, and tell each stored hit its own.

    ``claimed`` is ``_merged_groups``' answer, which has the rules for
    what a group is: one lattice, two or more cells, never a power code.

    Each stored hit of a group is replaced once, memoized by the object
    it replaces, so a key that stores a different representative than
    another key of the same group (a capture-built lattice, whose S/L
    fingerprints differ from capture to capture) keeps its own. Every
    replacement shares the group's one members tuple. Coordinates,
    ``cell_key`` and ``sl_pattern`` are the representative's and are
    not touched, so every key answers the same cell it did and the
    stored row count does not move. The by-waveform answers are stored
    hits too and go through the same memo, so a press answered by a
    claimant that is not its key's representative carries the group's
    facts exactly as the representative's would.
    """
    from .wig_climate import pronto_digest

    lattice_cells: dict[tuple | None, list] = {None: list(matrix.cells)}
    for extra in getattr(matrix, "extras", None) or ():
        lattice_cells.setdefault((extra.axis, extra.key), []).extend(
            extra.cells
        )
    groups: dict[tuple, CellGroup] = {}
    cell_of_hit: dict[int, Any] = {}
    for key, entries in claimed.items():
        lattice, _component = key
        if len(entries) < 2:
            continue
        members = tuple(dict.fromkeys(_coords(cell) for cell, _hit in entries))
        if len(members) < 2:
            # Two copies of one code at one coordinate: nothing spans.
            continue
        member_cells = {id(cell) for cell, _hit in entries}
        covered: dict[tuple, bool] = {}
        for cell in lattice_cells.get(lattice, ()):
            branch = (cell.mode, cell.fan, cell.swing)
            covered[branch] = (
                covered.get(branch, True) and id(cell) in member_cells
            )
        digests = frozenset(
            digest for digest in (
                pronto_digest(cell.pronto) for cell, _hit in entries
            ) if digest is not None
        )
        group = CellGroup(
            lattice=lattice,
            members=members,
            digests=digests,
            full_branches=frozenset(
                branch for branch, full in covered.items() if full
            ),
        )
        groups[key] = group
        for digest in digests:
            index.groups[(lattice, digest)] = group
        for cell, hit in entries:
            cell_of_hit[id(hit)] = cell
    if not groups:
        return

    replaced: dict[int, CellHit] = {}

    def _named(hit: CellHit) -> CellHit:
        group = groups.get(hit_group.get(id(hit)))  # type: ignore[arg-type]
        if group is None:
            return hit
        new = replaced.get(id(hit))
        if new is None:
            spanned = spanned_of(group.members)
            new = replaced[id(hit)] = replace(
                hit,
                spanned=spanned,
                members=group.members,
                cell_name=name(
                    cell_of_hit[id(hit)], dict(spanned), hit.lattice,
                ),
            )
        return new

    for store in (
        index.decoded, index.fp_bytehash, index.bytehash, index.norm_fp.refs,
    ):
        for key, hit in list(store.items()):
            store[key] = _named(hit)
    for claimants in index.by_waveform.values():
        for waveform, hit in list(claimants.items()):
            claimants[waveform] = _named(hit)


class MatrixListener:
    """Per-remote climate matrices: load, cache, and hear."""

    def __init__(
        self,
        hass: HomeAssistant,
        store: HAIRStore,
        trigger_manager: TriggerManager | None = None,
        device_manager: Any | None = None,
    ) -> None:
        self._hass = hass
        self._store = store
        # Used for three things it already owns: resolving a receiver
        # to an HA area (the v0.5.7 location trio), fanning a push out
        # to the panel's existing subscription, and -- Track 4 -- the
        # one retransmit dispatcher, so a heard state and a fired
        # trigger share a coalescer and a loop breaker. A state heard
        # is not a trigger fire and never becomes one; these are shared
        # pipes, not shared behavior.
        self._trigger_manager = trigger_manager
        # The send side of a pinned matrix Device (Track 4). Optional
        # for the same reason the trigger manager's is: without it a
        # matrix remote still hears, it just drives nothing.
        self._device_manager = device_manager
        # Parsed matrices by REMOTE id. Loaded on first ask and held
        # for the install's lifetime; misses are deliberately NOT
        # cached, so a file that appears later (a restored backup, or
        # a mint racing a list call) is picked up on the next ask
        # rather than being remembered as absent.
        self._matrix_cache: dict[str, ClimateMatrix] = {}
        self._index_cache: dict[str, CellIndex] = {}
        # Ids whose index is being built right now, so a burst of
        # frames dispatches one build rather than one per frame.
        self._building: set[str] = set()
        # Ids whose last build ended with no index: no readable matrix.
        self._unindexed: set[str] = set()
        # How many times each id has been invalidated. A build started
        # under one count and finishing under another was built from a
        # file that has since changed, so it neither caches nor writes,
        # and builds again: a second change landing mid-build used to be
        # swallowed by ``_building`` and leave the first change's index
        # in place for the rest of the run.
        self._generation: dict[str, int] = {}
        # Last heard time per (remote, cell), for the one-press-one-event
        # rule. Keyed on the cell as well as the remote so a deliberate
        # change of state inside the window is still two events; see
        # MATRIX_STATE_DEDUP_WINDOW_S.
        self._recent_hits: dict[tuple[str, str], float] = {}
        # --- Track 4: driving pinned matrix Devices -------------------
        # The heard frame behind each dispatched cell target, by cell
        # key. The dispatcher's target is three strings, so the send
        # side reads the coordinates back from here rather than trying
        # to parse them out of a display key. Bounded by the number of
        # distinct states this install has ever heard.
        self._heard_frames: dict[str, tuple[CellHit, _Identity]] = {}
        # (remote_id, device_id) pairs already reported as unmappable,
        # so a handset held on a state the device does not have logs
        # once instead of once per press. Cleared for a pair the moment
        # it does map, so a pairing that breaks later says so again.
        self._unmapped: set[tuple[str, str]] = set()

    # --- Access -------------------------------------------------------

    async def async_get_matrix(self, remote_id: str) -> ClimateMatrix | None:
        """The remote's climate matrix, cache-first.

        None = no file or an unreadable one; ``matrix_store`` has
        already logged the reason. Callers treat None as "this remote
        has no readable lattice" and render the flat shape rather than
        guessing, exactly as the climate entity does on the device
        side.
        """
        cached = self._matrix_cache.get(remote_id)
        if cached is not None:
            return cached
        from .matrix_store import load_matrix

        matrix = await self._hass.async_add_executor_job(
            load_matrix, self._hass.config.config_dir, remote_id
        )
        if matrix is not None:
            self._matrix_cache[remote_id] = matrix
        return matrix

    def invalidate(self, remote_id: str) -> None:
        """Drop one remote's cached matrix and index, in memory and on disk.

        Called by every door that writes, copies or deletes a matrix
        file. The caches are held for the install's lifetime on the
        argument that nothing changes a matrix behind our back, so
        every door that DOES change one has to say so here. The stored
        index would also fail its own content-hash check, but deleting
        it keeps the folder honest rather than leaving a file that
        describes a lattice nobody has any more.
        """
        self._matrix_cache.pop(remote_id, None)
        self._index_cache.pop(remote_id, None)
        self._unindexed.discard(remote_id)
        self._generation[remote_id] = self._generation.get(remote_id, 0) + 1
        for key in [k for k in self._recent_hits if k[0] == remote_id]:
            self._recent_hits.pop(key, None)
        from .matrix_store import delete_cell_index

        try:
            delete_cell_index(self._hass.config.config_dir, remote_id)
        except Exception:  # never let hygiene break a mint
            _LOGGER.debug(
                "Could not drop the stored cell index for %s",
                remote_id, exc_info=True,
            )

    def forget_matrix(self, matrix_id: str) -> None:
        """Drop everything held for a matrix that no longer exists.

        ``invalidate`` is for a lattice that CHANGED; this is for one
        that is GONE (0.10.1 item 8). On top of the caches invalidate
        clears, it drops the already-reported unmapped pairings that
        name this id, so a later id can never inherit a suppression it
        did not earn.
        """
        self.invalidate(matrix_id)
        for pair in [
            p for p in self._unmapped if matrix_id in p
        ]:
            self._unmapped.discard(pair)

    # --- Warming ------------------------------------------------------

    def _matrix_ids_to_warm(self) -> list[str]:
        """Every lattice this install can be asked about at boot.

        Both sides of the pairing, because both index through this one
        cache: a matrix Remote hears on its lattice, and a matrix Device
        that a Remote is pinned to is asked "which of YOUR cells is this
        frame?" through ``_cell_by_identity``. Warming only the remotes
        would leave the Track 4 fallback cold and lose the first press
        that needs it, which is the same defect one layer down.
        """
        ids: list[str] = []
        seen: set[str] = set()

        def _want(matrix_id: str) -> None:
            if matrix_id in seen or matrix_id in self._index_cache:
                return
            seen.add(matrix_id)
            ids.append(matrix_id)

        for remote in self._store.get_all_trigger_remotes():
            if not remote.climate_matrix:
                continue
            _want(remote.id)
            for device_id in remote.pinned_device_ids:
                device = self._store.get_device(device_id)
                if device is not None and device.climate_matrix:
                    _want(device_id)
        return ids

    async def async_warm_indexes(self) -> None:
        """Read or build every cell index before the first frame arrives.

        Called once at setup, before receivers are subscribed. Each
        build already runs its disk read and its per-cell decode in the
        executor, so the per-lattice work overlaps; a failure warms one
        lattice less rather than failing setup, since the lazy path is
        still there to try again on the first frame.
        """
        ids = self._matrix_ids_to_warm()
        if not ids:
            return
        results = await asyncio.gather(
            *(self._async_warm_one(matrix_id) for matrix_id in ids),
            return_exceptions=True,
        )
        read = sum(1 for r in results if r == "read")
        built = sum(1 for r in results if r == "built")
        for matrix_id, result in zip(ids, results, strict=True):
            if isinstance(result, BaseException):
                _LOGGER.debug(
                    "Could not warm the cell index for matrix %s at setup; "
                    "it will be built on the first frame instead",
                    matrix_id, exc_info=result,
                )
        _LOGGER.info(
            "Warmed %d cell indexes at setup (%d read from disk, %d built)",
            read + built, read, built,
        )

    async def _async_warm_one(self, matrix_id: str) -> str | None:
        """One warm, holding the same in-flight guard the lazy path sets."""
        if matrix_id in self._building:
            return None
        self._building.add(matrix_id)
        return await self._async_build_index(matrix_id)

    def warm_index(self, matrix_id: str) -> None:
        """Build one lattice's index now, off the caller's path.

        The mint doors call this the moment a matrix file lands, so a
        remote created at runtime is ready for its first press the same
        way a remote that existed at boot is. Safe to call twice: an
        in-flight build is not started again.

        A WARM INDEX IS LEFT ALONE. The pin door and the matrix-changed
        signal warm a device's lattice too, and a warm that rebuilt an
        index already in hand would only be rebuilding the copy this
        listener has, which a porthole edit can leave behind the file.
        Every door that CHANGES a lattice invalidates it first, so it
        arrives here cold and is built from disk.
        """
        if matrix_id in self._index_cache:
            return
        self._schedule_index_build(matrix_id)

    # --- Hearing ------------------------------------------------------

    def refuses_waveform(self, remote_id: str, norm_fp: str) -> bool:
        """Must a trigger on this climate Remote leave ``norm_fp`` alone?

        Yes for the opening frame its settings share. A trigger made
        from a damaged setting is stored under that value and would fire
        for rough presses of every other setting. Yes too for a value
        that settings with different codes share: the press could be any
        of them. Any other value is the trigger's own affair, including
        that of a button added to the Remote by hand.

        An index not built yet refuses, as it does for the card. A
        Remote whose matrix cannot be read has no index to ask, so its
        triggers match as they would without one.
        """
        index = self._index_cache.get(remote_id)
        if index is None:
            return remote_id not in self._unindexed
        return norm_fp in index.openings or norm_fp in index.shared

    def recognizes(
        self,
        signal_fingerprint: str | None,
        byte_hash: str | None,
        decoded_fingerprint: str | None,
        receiver_entity_id: str | None = None,
        norm_fp: str | None = None,
        decode_covers: bool | None = None,
        capture: Capture | None = None,
    ) -> bool:
        """Is this capture a cell of a matrix Remote that hears this receiver?

        ``on_signal_captured``'s match, read only: no dedup, no record, no
        send, and an index not built yet answers no rather than building
        one. For the receiver callback's answer (Home Assistant 2027.1).
        """
        for remote in self._store.get_all_trigger_remotes():
            if not remote.climate_matrix:
                continue
            if not remote.matches_receiver(receiver_entity_id):
                continue
            index = self._index_cache.get(remote.id)
            if index is None:
                continue
            if index.match(
                decoded_fingerprint, signal_fingerprint, byte_hash, norm_fp,
                decode_covers, capture,
            ) is not None:
                return True
        return False

    async def on_signal_captured(
        self,
        signal_fingerprint: str | None,
        byte_hash: str | None,
        decoded_fingerprint: str | None,
        receiver_entity_id: str | None = None,
        norm_fp: str | None = None,
        decode_covers: bool | None = None,
        capture: Capture | None = None,
    ) -> list[str]:
        """Match one capture against every matrix remote's lattice.

        Runs on the capture path, right after the trigger match and
        under the same not-echo gate, so HAIR never hears its own
        transmissions as handset presses. Returns the ids of the
        remotes that heard something (for caller awareness and tests).

        ``norm_fp`` is the capture's receiver-tolerant fingerprint,
        computed once per capture beside the byte hash and passed down
        the same way. Absent (the default) simply means the lowest tier
        is not consulted.

        ``decode_covers`` is that capture's decode coverage, threaded
        for the same reason: False means the decoded fingerprint
        explains only part of what was heard, so it is not this
        capture's identity and the decoded tier is skipped. None is
        trusted, matching ``protocol_decode``'s own rule that an
        unverifiable census is unknown rather than false.

        ``capture`` is the capture's train as received. The normalized
        tier reads it with the heard cell's field map and does not
        answer for a press that map reads as other settings
        (``CellIndex.match``). Absent means nothing is compared.
        """
        heard: list[str] = []
        for remote in self._store.get_all_trigger_remotes():
            if not remote.climate_matrix:
                continue
            # Remote-level receiver scope (the 2026-08-10 ruling): a
            # named remote's rows never carry their own, so the
            # remote's own list is the whole rule here.
            if not remote.matches_receiver(receiver_entity_id):
                continue
            index = self._index_cache.get(remote.id)
            if index is None:
                self._schedule_index_build(remote.id)
                continue
            matched = index.match(
                decoded_fingerprint, signal_fingerprint, byte_hash, norm_fp,
                decode_covers, capture,
            )
            if matched is None:
                continue
            hit, tier = matched
            # ONE PRESS IS ONE EVENT. Two receivers observing the same
            # frame arrive here twice, and so do the two frames a single
            # press of an AC state code is made of (103 to 148 ms apart
            # on the bench). This window SLIDES: every suppressed frame
            # refreshes the stamp below, so a held button collapses to
            # one event. The trigger fire dedup is the other way round,
            # anchored, so a held button re-fires there (const.py,
            # TRIGGER_FIRE_DEDUP_WINDOW_S). It is keyed on the CELL as well
            # as the remote: hearing a different state inside the window
            # is a different press.
            now = time.monotonic()
            key = (remote.id, hit.cell_key)
            if (
                now - self._recent_hits.get(key, 0.0)
                < MATRIX_STATE_DEDUP_WINDOW_S
            ):
                self._recent_hits[key] = now
                continue
            self._recent_hits[key] = now
            # WHICH TIER ANSWERED. The dress rehearsal had to rebuild
            # the index outside HAIR to learn this; now the log says.
            _LOGGER.debug(
                "Remote '%s' heard %s on the %s tier (receiver %s)",
                remote.name, hit.cell_key, tier_name(tier),
                receiver_entity_id or "unknown",
            )
            self._record(
                remote,
                hit,
                receiver_entity_id,
                (decoded_fingerprint, signal_fingerprint, byte_hash,
                 norm_fp, decode_covers, capture),
            )
            heard.append(remote.id)
        return heard

    def _schedule_index_build(self, remote_id: str) -> None:
        """Build one lattice's cell index off the capture path.

        Takes a matrix id, not specifically a remote's: a pinned matrix
        Device's lattice is indexed through here too (Track 4), and
        ``matrix_store`` keys both from one flat namespace.
        """
        if remote_id in self._building:
            return
        self._building.add(remote_id)
        _LOGGER.debug(
            "Building the cell index for matrix %s; frames heard before "
            "it is ready do not match", remote_id,
        )
        self._hass.async_create_task(self._async_build_index(remote_id))

    async def _async_build_index(self, remote_id: str) -> str | None:
        """Populate one lattice's index; "read", "built" or None.

        The return value exists for the setup warm's one INFO line. The
        lazy path drops it, as a task's result always is.

        BUILT FROM THE FILE, STAMPED WITH THE FILE IT WAS BUILT FROM.
        The matrix is read from disk here, not from this listener's
        cached parse, and the file is hashed BEFORE it is read. A porthole
        edit writes the file under a parse this listener may still hold,
        and an index built from that parse and stamped with the new
        file's hash would be believed by every boot after it. Hashed
        first, a file that changes mid-build leaves an index stamped
        with the older hash, which the next read refuses.

        And a build that an ``invalidate`` overtook is thrown away and
        started again rather than cached, for the reason given where the
        generation count is kept.
        """
        generation = self._generation.get(remote_id, 0)
        cached = False
        try:
            from .matrix_store import load_matrix, matrix_content_hash
            from .wig_climate import unit_letter

            config_dir = self._hass.config.config_dir
            display_unit = unit_letter(
                self._hass.config.units.temperature_unit
            )
            index = await self._hass.async_add_executor_job(
                _load_stored_index, config_dir, remote_id, display_unit,
            )
            if self._generation.get(remote_id, 0) != generation:
                return None
            if index is not None:
                self._index_cache[remote_id] = index
                cached = True
                _LOGGER.debug(
                    "Cell index for remote %s read from disk", remote_id
                )
                return "read"
            content_hash = await self._hass.async_add_executor_job(
                matrix_content_hash, config_dir, remote_id,
            )
            matrix = await self._hass.async_add_executor_job(
                load_matrix, config_dir, remote_id,
            )
            if matrix is None:
                return None
            index = await self._hass.async_add_executor_job(
                build_cell_index, matrix, display_unit,
            )
            if self._generation.get(remote_id, 0) != generation:
                return None
            await self._hass.async_add_executor_job(
                _store_index,
                config_dir, remote_id, index, content_hash, display_unit,
            )
            if self._generation.get(remote_id, 0) != generation:
                # The file on disk is stamped with the hash of what it
                # was built from, so the next read refuses it if that
                # is stale; only the in-memory copy has to be withheld.
                return None
            self._index_cache[remote_id] = index
            cached = True
            _LOGGER.debug(
                "Cell index built for matrix %s: %d decoded, %d hashed",
                remote_id, len(index.decoded), len(index.bytehash),
            )
            return "built"
        finally:
            self._building.discard(remote_id)
            if cached:
                self._unindexed.discard(remote_id)
            elif self._generation.get(remote_id, 0) == generation:
                self._unindexed.add(remote_id)
            # Decided from the count, not from which line returned: a read
            # of a file caught mid-write returns None, an exception
            # returns nothing at all, and either can land after the
            # writer's own signal, whose warm ``_building`` swallowed.
            if (
                not cached
                and self._generation.get(remote_id, 0) != generation
            ):
                _LOGGER.debug(
                    "Matrix %s changed while its cell index was being "
                    "built; building it again", remote_id,
                )
                self._schedule_index_build(remote_id)

    def _record(
        self,
        remote: TriggerRemote,
        hit: CellHit,
        receiver_entity_id: str | None,
        identity: _Identity = (None, None, None, None, None, None),
    ) -> None:
        """Stamp the heard state, fire the event, push, and dispatch.

        Synchronous for the same reason ``_fire_trigger`` is: this runs
        from the capture path, so the save is dispatched as a task
        rather than awaited. A heard state is human-press-paced, so a
        save per hearing is proportionate -- the same call the trigger
        fire path makes for ``fire_count``.
        """
        now_iso = datetime.now(UTC).isoformat()
        area_id: str | None = None
        area_name: str | None = None
        if self._trigger_manager is not None:
            area_id, area_name = self._trigger_manager.resolve_receiver_area(
                receiver_entity_id
            )

        spanned = dict(hit.spanned)
        remote.last_heard = {
            "cell_key": hit.cell_key,
            "cell_name": hit.cell_name,
            "power": hit.power,
            # The representative's coordinates even on a press whose
            # code the file stores under several settings: the
            # "+ Trigger" door forwards these to a door that resolves
            # coordinates, and the card seeds its branch from them.
            # ``spanned`` says which of them the press did not pin down.
            "mode": hit.mode,
            "fan": hit.fan,
            "swing": hit.swing,
            "temp": hit.temp,
            # Which lattice was heard (item 5c). Null on a main-lattice
            # state and on a power code, which is every row written
            # before this, so an old row reads exactly as it did.
            "axis": hit.axis,
            "lattice": hit.lattice,
            "spanned": spanned_dict(hit.spanned),
            "sl_pattern": hit.sl_pattern,
            "at": now_iso,
            "receiver_entity_id": receiver_entity_id,
            "receiver_area_name": area_name,
        }
        members = [list(member) for member in hit.members]
        if members:
            # For the card's tile ring, which has to test a WHOLE
            # coordinate: a group need not be every combination of its
            # values, so "fan is one of them and swing is one of them"
            # can ring a tile that is another code.
            remote.last_heard["members"] = members
        remote.updated_at = now_iso
        self._store.update_trigger_remote(remote)
        self._hass.async_create_task(self._store.async_save())

        # THE EVENT SAYS ONLY WHAT THE PRESS PINS DOWN (owner ruling
        # 2026-10-01: honesty over compatibility). A setting the code
        # does not decide is null here, with ``spanned`` listing what it
        # could be: the representative's value is just the last cell
        # the file happened to list, and an automation handed it would
        # act on a number nobody chose. Only the event, never the hit
        # or ``last_heard``, which the doors above still need whole.
        event_data = {
            "remote_id": remote.id,
            "remote_name": remote.name,
            "cell_key": hit.cell_key,
            "cell_name": hit.cell_name,
            "power": hit.power,
            "mode": None if "mode" in spanned else hit.mode,
            "fan": None if "fan" in spanned else hit.fan,
            "swing": None if "swing" in spanned else hit.swing,
            "temp": None if "temp" in spanned else hit.temp,
            "axis": hit.axis,
            "lattice": hit.lattice,
            "spanned": spanned_dict(hit.spanned),
            "timestamp": now_iso,
            # The v0.5.7 location trio, resolved the same way and at
            # the same moment a trigger fire resolves it.
            "receiver_entity_id": receiver_entity_id,
            "receiver_area_id": area_id,
            "receiver_area_name": area_name,
        }
        self._hass.bus.async_fire(EVENT_STATE_HEARD, event_data)

        # The panel's bloom rides the existing trigger subscription
        # with a discriminator rather than a second subscribe command:
        # one channel, two kinds of news. The members ride here and
        # not on the event, which the recorder keeps: a few kilobytes
        # on every stored event would be paid for by nobody who reads
        # them.
        if self._trigger_manager is not None:
            push = {"kind": "state_heard", **event_data}
            if members:
                push["members"] = [list(member) for member in hit.members]
            self._trigger_manager.notify_subscribers(push)

        self._dispatch_pinned_cell(remote, hit, identity)

    # --- Driving pinned matrix Devices (Track 4) ------------------------
    #
    # THE INTERSECTION. Pinning maps a Remote's BUTTONS to a Device's
    # COMMANDS (pin_bindings). A matrix pair has neither: the remote
    # hears a state, and the device holds a lattice. So the map here is
    # made of coordinates, not rows -- what was heard as "cool, fan
    # auto, 23" is looked up as "cool, fan auto, 23" on the device.
    #
    # Two lattices minted from the SAME wig agree on those coordinates
    # exactly, which is the case this was built for. Two different wigs
    # for the same unit need not: one file may write the fan speed as
    # "auto" and the other as "Auto". The fallback is the frame itself
    # -- if the device's lattice contains a cell that transmits the
    # very bytes just heard, that cell IS the heard state whatever its
    # file calls it. When neither the words nor the bytes match, this
    # sends nothing. A near-miss cell would be a plausible lie sent at
    # a real air conditioner, which is worse than silence.

    def _dispatch_pinned_cell(
        self, remote: TriggerRemote, hit: CellHit, identity: _Identity
    ) -> None:
        """Drive the same state on every pinned matrix Device.

        Synchronous like the rest of ``_record``, so the resolution
        (which reads lattices, possibly off disk) runs as a task. A
        remote with no pins pays one attribute check, the common case.
        """
        if self._trigger_manager is None or not remote.pinned_device_ids:
            return
        # The send resolves again, later, against the device's current
        # lattice, and needs the capture for the normalized tier's check
        # (``CellIndex.match``); without it a pinned unit could be sent
        # the neighbour. Packed: a receiver's train as a list is 11 to
        # 20 KB per heard state, as an int array about a tenth of that.
        # Kept in memory only, never stored.
        self._heard_frames[hit.cell_key] = (hit, _packed(identity))
        self._hass.async_create_task(
            self._async_dispatch_pinned_cell(remote, hit, identity)
        )

    async def _async_dispatch_pinned_cell(
        self, remote: TriggerRemote, hit: CellHit, identity: _Identity
    ) -> None:
        for device_id in remote.pinned_device_ids:
            device = self._store.get_device(device_id)
            # A pinned FLAT device is out of scope (Track 4.2): a state
            # has no command row to land on, and pin_bindings already
            # yields nothing for a matrix remote's buttons.
            if device is None or not device.climate_matrix:
                continue
            pair = (remote.id, device_id)
            # Only "is there such a state?" is asked here; the send
            # resolves again, so the group pass, which is the costly part
            # on a large group, runs once per press rather than twice.
            resolved = await self._async_resolve_device_cell(
                device_id, hit, identity, with_group=False,
            )
            if resolved is None:
                if pair not in self._unmapped:
                    self._unmapped.add(pair)
                    _LOGGER.debug(
                        "Remote '%s' heard %s, but device '%s' has no such "
                        "state and no cell carrying that code; nothing sent "
                        "for this pairing until one of them changes",
                        remote.name, hit.cell_key, device.name,
                    )
                continue
            self._unmapped.discard(pair)
            # The target's third element is the HEARD key, so a handset
            # held on one state coalesces into one pending send per
            # device exactly as a held button does per command.
            #
            # A POWER TOGGLE ON A FOLLOWING PIN (GH #183): the unit heard
            # its own handset, and a second power code would turn it
            # back, so the device's card follows the press and nothing
            # is sent. Settings presses are absolute and still go out.
            # A TRACK ONLY PIN (GH #294) follows every state, settings
            # and power alike: the unit hears this remote itself.
            follow = device_id in remote.track_only_device_ids or (
                hit.power is not None
                and device.power_toggles is True
                and device_id in remote.follow_only_device_ids
            )
            self._trigger_manager.dispatch_cell_retransmit(
                remote.id,
                device_id,
                hit.cell_key,
                (remote.name, device.name, hit.cell_name),
                # Passed only when set, so a relayed press is the same
                # call it has always been.
                **({"follow": True} if follow else {}),
            )

    def _heard_frame(self, cell_key: str) -> tuple[CellHit, _Identity] | None:
        """The frame a pinned send or follow resolves from: memory only,
        and read in this one place."""
        return self._heard_frames.get(cell_key)

    async def async_send_pinned_cell(
        self, device_id: str, cell_key: str
    ) -> None:
        """Send the heard state on one pinned device (the dispatcher's send).

        Called from ``TriggerManager._send_bound_command`` when a target
        carries the cell prefix, so a cell retransmit and a command
        retransmit leave through the same door. Resolves again rather
        than carrying a Pronto through the queue: a coalesced target can
        be sent a moment after it was dispatched, and the lattice on
        disk is the only thing entitled to say what bytes a state is.
        """
        frame = self._heard_frame(cell_key)
        if frame is None or self._device_manager is None:
            return
        hit, identity = frame
        resolved = await self._async_resolve_device_cell(
            device_id, hit, identity
        )
        if resolved is None:
            return
        name, pronto, send_count, state = resolved
        # pinned=True is what mints the echo ticket and labels the
        # Mirror row, exactly as it does for a command retransmit.
        #
        # The coordinates ride along (0.10.1 item 7): a pinned
        # retransmit is a SEND, so the pinned Device's climate card
        # follows it. This is the one door by which a heard state
        # reaches a card, and it reaches it as the send it caused, not
        # as the hearing -- an unpinned Remote hearing the same handset
        # moves nothing.
        power = state.get("power")
        await self._device_manager.async_send_matrix_cell(
            device_id, name, pronto, send_count, pinned=True,
            cell=None if power else dict(state),
            power=power,
        )

    async def async_follow_pinned_cell(
        self, device_id: str, cell_key: str
    ) -> None:
        """Follow a heard state on one pinned device: a power toggle
        (GH #183) or, on a Track only pin, any state (GH #294).

        The dispatcher's door for a following pin: resolved exactly as
        ``async_send_pinned_cell`` resolves, and announced to the
        device's entity rather than sent.
        """
        frame = self._heard_frame(cell_key)
        if frame is None or self._device_manager is None:
            return
        hit, identity = frame
        resolved = await self._async_resolve_device_cell(
            device_id, hit, identity
        )
        if resolved is None:
            return
        name, _pronto, _count, state = resolved
        from .send_signal import DeviceSent

        power = state.get("power")
        self._device_manager.async_follow_heard(DeviceSent(
            device_id=device_id,
            command_name=name,
            matrix_cell=None if power else dict(state),
            power=power,
        ))

    async def _async_resolve_device_cell(
        self,
        device_id: str,
        hit: CellHit,
        identity: _Identity,
        *,
        with_group: bool = True,
    ) -> tuple[str, str, int, dict[str, Any]] | None:
        """The heard state on that device: (name, Pronto, count, state).

        ``with_group=False`` resolves base alone, named as itself: for a
        caller that only needs to know whether the device has the state.

        Coordinates first, the frame's own identity second, nothing
        third. The bytes always come from the device's CURRENT lattice
        (the device manager's cache, which its writers invalidate), so
        even a stale index can only ever mis-map -- it cannot make this
        transmit a code the file no longer holds.
        """
        if self._device_manager is None:
            return None
        matrix = await self._device_manager.async_get_matrix(device_id)
        if matrix is None:
            return None
        from .wig_climate import (
            cell_display_name,
            spanned_display_name,
            state_display_name,
            unit_letter,
        )

        # Power is a pseudo-cell on both sides: the matrix's own off/on
        # codes, which every lattice has (on is optional) whatever its
        # climate vocabulary looks like.
        if hit.power is not None:
            pronto = matrix.off if hit.power == "off" else matrix.on
            device = self._store.get_device(device_id)
            if device is not None and device.power_toggles is True:
                # One power code that toggles (GH #183): whichever of
                # the remote's power codes was heard, the device's is
                # the one it has, ``on`` when the file has one.
                pronto = matrix.on or matrix.off
            if not pronto:
                return None
            return (
                state_display_name(hit.power), pronto, 1,
                {"power": hit.power},
            )

        cell = extra = None
        if hit.mode is not None:
            cell, extra = _cell_in_hit_lattice(matrix, hit)
        if cell is None:
            cell, extra = self._cell_by_identity(device_id, matrix, identity)
        if cell is None:
            return None
        base = cell
        display_unit = unit_letter(self._hass.config.units.temperature_unit)
        lattice_key = None if extra is None else extra.key
        # BASE'S BYTES, ALWAYS. Everything below may change what the send
        # is CALLED and which coordinates the card is told; nothing below
        # may change what goes to the air. The Pronto and the count
        # returned are base's own on every path, so a merged group can
        # only ever relabel a send, never redirect it.
        grouped = None
        if with_group:
            try:
                grouped = self._merged_group_send(
                    device_id, base,
                    matrix.cells if extra is None else extra.cells,
                    None if extra is None else (extra.axis, extra.key),
                )
            except Exception:
                # A fault in the group pass may cost the send its name,
                # never the send: base goes out as it always did.
                _LOGGER.debug(
                    "Merged-group pass failed for device %s; sending %s "
                    "under its own name", device_id, base.mode,
                    exc_info=True,
                )
                grouped = None
        named = base if grouped is None else grouped["chosen"]
        # The DEVICE's own coordinates, not the remote's: two wigs for
        # one unit may spell a dimension differently, and the card
        # belongs to the device.
        state: dict[str, Any] = {
            "mode": named.mode, "fan": named.fan,
            "swing": named.swing, "temp": named.temp,
        }
        if extra is not None:
            # Which lattice, as matrix-send carries it: the same
            # coordinates name a different code in the main lattice, so
            # the card must not follow this send to the main tile.
            state["axis"] = extra.axis
            state["lattice"] = extra.key
        if grouped is None or grouped["concrete"]:
            name = cell_display_name(
                named,
                unit=matrix.unit,
                display_unit=display_unit,
                precision=matrix.precision,
                lattice=lattice_key,
            )
        else:
            # A MISS IS NAMED AS ONE. The device card rings as "current"
            # the tile whose name this is, so naming the representative
            # here would ring 30 while the dial says 24.
            name = spanned_display_name(
                named,
                grouped["spanned"],
                unit=matrix.unit,
                display_unit=display_unit,
                precision=matrix.precision,
                lattice=lattice_key,
            )
        if grouped is not None:
            state["spanned"] = {
                dim: list(values) for dim, values in grouped["spanned"].items()
            }
            state["members"] = [list(member) for member in grouped["members"]]
            state["temp_free"] = grouped["temp_free"]
        return (name, base.pronto, base.send_count, state)

    def _merged_group_send(
        self,
        device_id: str,
        base: Any,
        cells: list,
        lattice: tuple[str, str] | None,
    ) -> dict[str, Any] | None:
        """What a send of ``base`` may say about the group it is in.

        None when there is no group to speak of: the device's index is
        not built yet, or base's code is the only cell that carries it.
        The send then goes out named as base, exactly as it always did.

        THE DEVICE'S GROUP, NEVER THE REMOTE'S. The hit carries the
        remote's ``spanned``, which says what the remote's file stores;
        what the card follows is what was sent to the device, out of
        the device's file, and the two files need not agree. So the
        group is looked up on the device's own index, by base's lattice
        and the digest of base's text.

        CHECKED AGAINST THE LIVE LATTICE. The index can be behind the
        file: a porthole edit rewrites a cell in place, a delete or a
        thinning removes cells. So base's list is walked once, comparing
        coordinates only, and a member coordinate is kept only when at
        least one cell is found at it and every cell found there still
        carries one of the group's texts. Only the cells found at member
        coordinates have their text normalized, which bounds the work
        by the group rather than by the lattice: this runs on the event
        loop, twice per press per pinned device.

        THE NAME AND THE CARD MAY FOLLOW THE DEVICE'S CURRENT STATE,
        through a sibling: a kept cell with base's exact text and send
        count, which therefore transmits exactly what base does. On
        each spanned dimension the wanted value is the device's current
        one when the group holds it, base's otherwise, and the wanted
        cell is looked up among the siblings only, never in the lattice
        by coordinates: a lattice may hold another code at the same
        coordinate.
        """
        from .wig_climate import pronto_digest

        index = self._index_cache.get(device_id)
        if index is None:
            # The press goes out as it always did, and the next one has
            # its group. Nothing else builds a device's index after a
            # runtime pin or a matrix change when its words and the
            # remote's agree, so without this the dial rule would stay
            # off until a restart.
            self._schedule_index_build(device_id)
            return None
        base_digest = pronto_digest(base.pronto)
        group = index.groups.get((lattice, base_digest))
        if group is None:
            return None
        wanted_coords = set(group.members)
        found: dict[tuple, list] = {}
        for cell in cells:
            coords = _coords(cell)
            if coords in wanted_coords:
                found.setdefault(coords, []).append(cell)
        digests: dict[int, str | None] = {}
        kept: list[tuple] = []
        for member in group.members:
            at = found.get(member)
            if not at:
                continue
            for cell in at:
                digests[id(cell)] = pronto_digest(cell.pronto)
            if all(digests[id(cell)] in group.digests for cell in at):
                kept.append(member)
        spanned = dict(spanned_of(kept))
        if not spanned:
            return None
        dropped = wanted_coords.difference(kept)
        siblings = [
            cell
            for member in kept
            for cell in found[member]
            if digests[id(cell)] == base_digest
            and cell.send_count == base.send_count
        ]
        if not any(cell is base for cell in siblings):
            siblings.append(base)

        provider = getattr(self._device_manager, "climate_state", None)
        current = provider(device_id) if provider is not None else None
        if not isinstance(current, dict):
            current = None
        wanted = list(_coords(base))
        found_all = current is not None
        for position, dim in enumerate(_DIMS):
            if dim not in spanned:
                continue
            value = None if current is None else current.get(dim)
            if value is not None and value in spanned[dim]:
                wanted[position] = (
                    float(value) if dim == "temp" else value
                )
            else:
                found_all = False
        chosen = next(
            (cell for cell in siblings if _coords(cell) == tuple(wanted)),
            base,
        )
        branch = (chosen.mode, chosen.fan, chosen.swing)
        return {
            "chosen": chosen,
            "concrete": found_all and _coords(chosen) == tuple(wanted),
            "spanned": spanned,
            "members": kept,
            # The unit ignores temperature on this branch only when the
            # file stores every cell of it as this one code, and none of
            # those cells has since changed under the index.
            "temp_free": branch in group.full_branches
            and not any(member[:3] == branch for member in dropped),
        }

    def _cell_by_identity(
        self, device_id: str, matrix: ClimateMatrix, identity: _Identity
    ) -> tuple[Any | None, Any | None]:
        """The device cell whose code IS this frame, and its lattice.

        ``(cell, extra)`` as ``_cell_in_hit_lattice`` returns it, and
        ``(None, None)`` when nothing matches.

        Uses the device's own ``CellIndex``, built and stored exactly
        like a remote's -- ``matrix_store`` is id-agnostic, so a device
        lattice indexes and persists through the same helpers. The
        build runs in the background for the same reason it does on the
        hear side, so the first press that needs this fallback resolves
        nothing and the next one does.
        """
        index = self._index_cache.get(device_id)
        if index is None:
            self._schedule_index_build(device_id)
            return None, None
        matched = index.match(*identity)
        if matched is None:
            return None, None
        hit, _tier = matched
        if hit.power is not None or hit.mode is None:
            return None, None
        return _cell_in_hit_lattice(matrix, hit)


def _cell_in_hit_lattice(
    matrix: ClimateMatrix, hit: CellHit
) -> tuple[Any | None, Any | None]:
    """The cell at a hit's coordinates, in the lattice the hit names.

    ``(cell, extra)``, with ``extra`` None for the main lattice, or
    ``(None, None)``. A hit naming an extras lattice this matrix does
    not carry is a miss and NEVER the main lattice: every coordinate the
    two share carries a different code, so a fallback would transmit
    the wrong frame. The same rule the card's doors keep
    (``websocket_api._lattice_for_request``), and the same
    ``exact_cell(cells=...)`` search they use.
    """
    from .wig_climate import exact_cell

    extra = None
    if hit.axis is not None or hit.lattice is not None:
        extra = next(
            (
                candidate
                for candidate in getattr(matrix, "extras", None) or ()
                if candidate.axis == hit.axis and candidate.key == hit.lattice
            ),
            None,
        )
        if extra is None:
            return None, None
    cell = exact_cell(
        matrix, hit.mode, hit.fan, hit.swing, hit.temp,
        cells=None if extra is None else extra.cells,
    )
    if cell is None:
        return None, None
    return cell, extra


# ---------------------------------------------------------------------------
# The index on disk (signpost 4, Track M)
# ---------------------------------------------------------------------------
#
# Blocking helpers: the listener runs both through the executor. Kept at
# module level, beside the builder they wrap, so the on-disk shape and
# the in-memory one cannot drift apart in a refactor.

# Bumped to /2 for the receiver-tolerant tier (2026-08-18), to /3 for
# the unified strip (GH #125), to /4 for the shared-key refusal and the
# coverage gate (owner bench 2026-09-25) -- a /3 index was built by
# rules that let one Daikin key answer for 520 states -- and to /5 for
# setting-frame identity (2026-09-29), which moves WHERE an allowlisted
# family's identity is computed from, to /6 for read-bytes identity
# (GH #183, 2026-09-30), which moves WHAT a listed family's byte hash is
# computed from, and to /7 when DAIKIN152 joined and the Daikin settings
# frame both families share took one key of its own (and the refusal
# learned to merge a code a file stores under several labels), and to
# /8 when a hit row gained its axis and lattice: a /7 row has no room
# for them, so every extras hit it holds would read back as a
# main-lattice state, and to /9 when a hit learned the merged group it
# answers for and the index gained the groups themselves: a /8 index
# names a dry press by its last cell and gives the send side no group
# to read, and to /10 when a read-bytes key learned to merge one state
# held as several captures, answering only presses nothing else hears
# (``held_back``, ``by_waveform``): a /9 index refuses those keys and
# has nothing to say which keys answer last, and to /11 when the
# normalized tier learned what its cells read as (``norm_readings``): a
# /10 index carries no readings, so read back it would never compare a
# capture with its cell, and nothing would say so, and to /12 when the
# opening a family's settings share stopped naming any of them: a /11
# index can answer it with one setting, and to /13 when those openings
# were stored (``openings``), for the Remote's triggers, and to /14 when a
# scrap ahead of the real frame stopped having a normalized value: a /13
# index still holds some, and to /15 when the normalized levels were split
# between real groups, and to /16 when the values that different codes
# share were stored (``shared``), for the Remote's triggers. A stored
# index of an older format is simply not read, so every lattice rebuilds
# once and gains the new map; the rebuild is the same seconds-of-work the
# first build was.
#
# WHY THE VERSION IS THE ONLY LEVER HERE. ``_load_stored_index`` checks
# three things: this string, the matrix file's content hash, and the
# display unit. A change to the identity ALGORITHM moves none of them --
# the migration never touches the matrix file, so its content hash is
# unchanged -- and the stored index would go on answering with
# pre-migration hashes while captures arrived carrying post-migration
# ones. Every climate lattice would silently stop recognizing its own
# cells, with nothing in any log to say so.
#
# The stray-burst guards in ``build_cell_index`` (2026-10-02) changed the
# build without a bump: they landed in the same change that put
# MITSUBISHI144 on both identity lists, and ``field_map_digest`` hashes
# the lists, so every index stored before them is refused by its digest
# and rebuilt. A change to those guards on its own would need this bump.
INDEX_FORMAT = "hair-cell-index/16"


def _hit_to_row(hit: CellHit, group: int | None = None) -> list:
    """One stored hit. Element 10 is ``spanned`` in its dict rendering
    and element 11 the ordinal of the hit's group in the payload's
    ``groups`` list, so the members are stored once per group rather
    than once per row."""
    return [
        hit.cell_key, hit.cell_name, hit.power, hit.mode, hit.fan,
        hit.swing, hit.temp, hit.sl_pattern, hit.axis, hit.lattice,
        spanned_dict(hit.spanned), group,
    ]


def _row_to_hit(row: list, groups: list[CellGroup] | None = None) -> CellHit:
    ordinal = row[11] if len(row) > 11 else None
    return CellHit(
        cell_key=row[0], cell_name=row[1], power=row[2], mode=row[3],
        fan=row[4], swing=row[5], temp=row[6], sl_pattern=row[7],
        axis=row[8], lattice=row[9],
        spanned=_spanned_from_dict(row[10] if len(row) > 10 else None),
        members=(
            () if ordinal is None or groups is None
            else groups[ordinal].members
        ),
    )


def _branch_order(branch: tuple) -> tuple:
    return tuple((v is None, "" if v is None else v) for v in branch)


def _group_to_row(group: CellGroup) -> dict:
    """One group, JSON-native only.

    ``write_cell_index`` swallows a ``TypeError``, so a set or a tuple
    key in here would not fail loudly: the index would simply never be
    written, and every boot would pay the build again.
    """
    return {
        "lattice": None if group.lattice is None else list(group.lattice),
        "members": [list(member) for member in group.members],
        "digests": sorted(group.digests),
        "full": [
            list(branch)
            for branch in sorted(group.full_branches, key=_branch_order)
        ],
    }


def _row_to_group(row: dict) -> CellGroup:
    """One group back from JSON, in exactly the shapes the build makes.

    JSON has no tuples and no sets. A member read back as a list is
    never ``in`` a tuple of tuples, and a branch read back as a list is
    never in a set of tuples, so without the rebuild below the dial
    rule would quietly stop applying from the second boot on.
    """
    lattice = row["lattice"]
    if lattice is not None:
        axis, key = lattice
        lattice = (axis, key)
    members = tuple(
        (mode, fan, swing, None if temp is None else float(temp))
        for mode, fan, swing, temp in row["members"]
    )
    return CellGroup(
        lattice=lattice,
        members=members,
        digests=frozenset(row["digests"]),
        full_branches=frozenset(
            (mode, fan, swing) for mode, fan, swing in row["full"]
        ),
    )


def _index_to_payload(
    index: CellIndex, content_hash: str | None, display_unit: str | None
) -> dict:
    """Serialize an index: one hit table, three maps of indices into it.

    A lattice's cells are heavily shared across tiers (the same hit is
    reachable by decoded fingerprint, by composite key and by hash), so
    storing the hits once and pointing at them keeps the file at roughly
    the size of the coordinates rather than three copies of them. The
    merged groups are stored once each, and a hit points at its own.
    """
    groups: list[dict] = []
    ordinal: dict[int, int] = {}
    for group in index.groups.values():
        if id(group.members) not in ordinal:
            ordinal[id(group.members)] = len(groups)
            groups.append(_group_to_row(group))

    hits: list[list] = []
    seen: dict[int, int] = {}

    def _ref(hit: CellHit) -> int:
        key = id(hit)
        if key not in seen:
            seen[key] = len(hits)
            hits.append(_hit_to_row(
                hit, ordinal.get(id(hit.members)) if hit.members else None,
            ))
        return seen[key]

    from .identity import field_map_digest

    return {
        "format": INDEX_FORMAT,
        # The field maps and the allowlist decide which frames an
        # allowlisted family's identity is sliced from, so a change to
        # either makes this index answer with boundaries the current
        # library would not choose. Nothing else in the freshness check
        # moves when a map is edited (review finding 2).
        "maps": field_map_digest(),
        # What this index was built FROM. A rewritten matrix gets a new
        # hash and this file is ignored (and normally already deleted).
        "matrix": content_hash,
        # Cell NAMES are display strings, so they freeze the unit they
        # were built in; flipping the install's unit rebuilds.
        "unit": display_unit,
        "groups": groups,
        "hits": hits,
        "decoded": {k: _ref(v) for k, v in index.decoded.items()},
        "fp_bytehash": [
            [fp, bh, _ref(hit)]
            for (fp, bh), hit in index.fp_bytehash.items()
        ],
        "bytehash": {k: _ref(v) for k, v in index.bytehash.items()},
        # Only the unambiguous entries: a value two different cells
        # claimed was already dropped at build time and must not come
        # back through the file.
        "norm_fp": {k: _ref(v) for k, v in index.norm_fp.refs.items()},
        "openings": sorted(index.openings),
        "shared": sorted(index.shared),
        # ``[tier, key, {norm_fp: ref}]`` per merged key. A composite key
        # is a tuple, which JSON cannot key a dict by (and
        # ``write_cell_index`` swallows the ``TypeError``, so the index
        # would simply never be written); it is written as a list and
        # read back as a tuple. Last, so the hit table above is laid out
        # exactly as it was.
        "by_waveform": [
            [
                tier,
                list(key) if isinstance(key, tuple) else key,
                {waveform: _ref(hit) for waveform, hit in claimants.items()},
            ]
            for (tier, key), claimants in index.by_waveform.items()
        ],
        # The keys that answer last, ``[tier, key]``, sorted so one index
        # is always written the same way. Without them every such key
        # would answer in its turn after a restart, which is the wrong
        # cell for a press heard before the merge.
        "held_back": sorted(
            (
                [tier, list(key) if isinstance(key, tuple) else key]
                for tier, key in index.held_back
            ),
            key=repr,
        ),
        # ``{norm key: [[family, [value, ...]], ...]}``: what each
        # normalized key's cells read as. Derived from the field maps,
        # which ``maps`` above already pins.
        "norm_readings": {
            key: [[family, list(values)] for family, values in readings]
            for key, readings in index.norm_readings.items()
        },
    }


def _payload_to_index(payload: dict) -> CellIndex | None:
    try:
        if payload.get("format") != INDEX_FORMAT:
            return None
        groups = [_row_to_group(row) for row in payload["groups"]]
        hits = [_row_to_hit(row, groups) for row in payload["hits"]]
        index = CellIndex()
        for group in groups:
            for digest in group.digests:
                index.groups[(group.lattice, digest)] = group
        for key, ref in payload["decoded"].items():
            index.decoded[key] = hits[ref]
        for fp, bh, ref in payload["fp_bytehash"]:
            index.fp_bytehash[(fp, bh)] = hits[ref]
        for key, ref in payload["bytehash"].items():
            index.bytehash[key] = hits[ref]
        for key, ref in payload["norm_fp"].items():
            # Already resolved when it was written; re-claiming through
            # add() would need the discriminators, which the file has no
            # reason to carry.
            index.norm_fp.refs[key] = hits[ref]
        index.openings.update(payload["openings"])
        index.shared.update(payload["shared"])
        for tier, key, claimants in payload["by_waveform"]:
            # A list key left a list would never equal the tuple a
            # capture is looked up by, and every merged key would quietly
            # answer its representative again from the second boot on.
            if tier not in ("decoded", "fp_bytehash", "bytehash"):
                raise ValueError(tier)
            if isinstance(key, list):
                key = tuple(key)
            index.by_waveform[(tier, key)] = {
                waveform: hits[ref] for waveform, ref in claimants.items()
            }
        for tier, key in payload["held_back"]:
            if tier not in ("decoded", "fp_bytehash", "bytehash", "norm_fp"):
                raise ValueError(tier)
            if isinstance(key, list):
                key = tuple(key)
            index.held_back.add((tier, key))
        for key, readings in payload["norm_readings"].items():
            # Tuples, as the build makes them: a list never equals one,
            # and ``dict.fromkeys`` above needs them hashable.
            index.norm_readings[key] = tuple(
                (str(family), tuple(values)) for family, values in readings
            )
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return index or None


def _load_stored_index(
    config_dir: str, remote_id: str, display_unit: str | None
) -> CellIndex | None:
    """The index from disk, or None when absent, stale or unreadable.

    Four freshness keys now: the format string, the matrix content
    hash, the display unit, and the field-map digest.
    """
    from .matrix_store import load_cell_index, matrix_content_hash

    payload = load_cell_index(config_dir, remote_id)
    if payload is None:
        return None
    if payload.get("unit") != display_unit:
        return None
    if payload.get("matrix") != matrix_content_hash(config_dir, remote_id):
        return None
    from .identity import field_map_digest

    if payload.get("maps") != field_map_digest():
        return None
    return _payload_to_index(payload)


def _store_index(
    config_dir: str,
    remote_id: str,
    index: CellIndex,
    content_hash: str | None,
    display_unit: str | None,
) -> bool:
    """Leave a built index on disk for the next boot."""
    from .matrix_store import write_cell_index

    return write_cell_index(
        config_dir, remote_id,
        _index_to_payload(index, content_hash, display_unit),
    )


def _build_and_store_index(
    config_dir: str,
    remote_id: str,
    matrix: Any,
    display_unit: str | None,
    content_hash: str | None = None,
) -> CellIndex:
    """Build the index and leave a copy on disk for the next boot.

    ``content_hash`` is the hash of the file ``matrix`` was read FROM,
    taken before it was read. Hashing the file after the build stamps
    an index built from an older parse with the newer file's hash, and
    every later boot then believes it. Omitted, the file is hashed now,
    which is right only for a caller that has just read it.
    """
    from .matrix_store import matrix_content_hash

    if content_hash is None:
        content_hash = matrix_content_hash(config_dir, remote_id)
    index = build_cell_index(matrix, display_unit)
    _store_index(config_dir, remote_id, index, content_hash, display_unit)
    return index
