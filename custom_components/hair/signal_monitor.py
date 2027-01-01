"""Always-on IR signal monitor for HAIR.

Supports two receive paths:

1. **Native (HA 2026.6+):** subscribes to each ``InfraredReceiverEntity``
   via ``infrared.async_subscribe_receiver()``.  Hardware-agnostic --
   any integration implementing the receiver entity works automatically.
2. **Legacy (HA 2026.4-2026.5):** falls back to listening for
   ``esphome.remote_received`` events on the HA event bus.  Requires
   the ESPHome YAML bridge (``on_pronto`` + ``homeassistant.event``).

Groups observed signals by source device and surfaces unknown IR
activity for user assignment.
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import copy
import logging
import math
import re
import time
import types
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    CoreState,
    Event,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import (
    async_track_state_added_domain,
    async_track_state_change_event,
    async_track_state_removed_domain,
)

from . import candy_feed
from .const import (
    ASSIGN_SERVICE_TIMEOUT_S,
    DEFAULT_CARRIER_FREQUENCY,
    DITTO_INTER_FRAME_MAX_S,
    ECHO_GARBLE_SIMILARITY,
    EVENT_DISMISS_ACTIVITY,
    EVENT_RECEIVER_HEARD,
    EVENT_RECOGNIZE_UPDATED,
    EVENT_SIGNAL_DETECTED,
    EVENT_SIGNAL_REMOVED,
    EVENT_SIGNAL_UPDATED,
    EVERY_PRESS_DIFFERENT_PRESSES,
    EVERY_PRESS_DIFFERENT_WINDOW_S,
    HEARD_BY_PRESS_S,
    HOLD_RADIO_HOLD_MIN_S,
    HOLD_RADIO_RELEASE_MIN_S,
    LEGACY_ESPHOME_IR_EVENT,
    MAX_DITTO_COUNT,
    MAX_SEND_COUNT,
    MEDIUM_IR,
    MEDIUM_RF,
    MIRROR_DEVICE_FP,
    MIRROR_DEVICE_LABEL,
    MIRROR_ECHO_MARGIN_S,
    MIRROR_ECHO_TTL_S,
    MIRROR_OWN_BEACON_WINDOW_S,
    MIRROR_UNKNOWN_SEND_FP_PREFIX,
    PINNED_ECHO_GUARD_S,
    PINNED_TICKET_ARM_FALLBACK_S,
    PRESSED_AGAIN_MIN_S,
    RECEIVER_ECHO_RECOGNIZED,
    RECEIVER_HEARD_MIN_GAP_S,
    REPEAT_ATTRIBUTION_WINDOW,
    RF_BURST_HOLD_S,
    RF_BURST_SILENCE_S,
    RF_EVERY_PRESS_MESSAGE,
    RF_GAP_MEASURED,
    RF_MIN_BODY_EDGES,
    RF_MIN_FRAMES,
    RF_PROTOCOL,
    RF_RECEIVER_REPEATS_RECOGNIZED,
    RF_RECOGNIZED_ROW,
    RF_RECOGNIZED_ROW_MESSAGE,
    RF_ROLLING_CODE,
    RF_ROLLING_CODE_MESSAGE,
    RF_UNREAD_MIN_EDGES,
    ROLLING_NONE,
    ROLLING_SUSPECTED,
    SEND_REPEAT_GAP,
    SIGNAL_CLUSTER_THRESHOLD,
    SIGNAL_RATE_LIMIT_PER_SEC,
    SIGNAL_REPEAT_SUPPRESS_MS,
    SIGNAL_WS_PUSH_RATE_LIMIT,
    TWEEZER_OBSERVER_ATTR,
    CommandSource,
)
from .entity_names import entity_display_name
from .event_parser import EventParser
from .hold_ear import HoldEarSuggester, hold_main
from .hold_tracker import Sample, sample_from_timings
from .identity import (
    SignalIdentity,
    canonical_byte_hash,
    canonical_fingerprint,
    norm_fingerprint,
)
from .ir_command import carrier_or_default, raw_to_pronto
from .learned_code_stores import SHAPE_CODE_LIST, SHAPE_PACKET_MAP
from .models import (
    CaptureResult,
    UnknownDevice,
    UnknownSignal,
    copy_rf_fields,
    copy_rf_signal,
    is_rf,
    upgrade_rf_fields,
)
from .pin_echo import current_no_claim_on, may_claim
from .press_cues import PressCue, PressCueTracker
from .pronto_validator import normalized_pronto, validate_pronto
from .protocol_decode import (
    carrier_allows_rebuild,
    rebuild_reproduces,
    try_decode_identity,
)
from .rf_learn import is_learned
from .signal_store import KIND_SUFFIX, SignalStore, label_kind_pair
from .storage import HAIRStore

_LOGGER = logging.getLogger(__name__)

# How long after the last press that filled a radio row its save waits,
# so a burst of presses is one write (radio trigger fix).
RADIO_FILL_SAVE_DELAY_S = 2.0
# How many rolling remotes the per-remote memory keeps (who heard each
# one last, its latest press's receivers, its last new press); the
# oldest goes first.
ROLLING_REMOTES_KEPT = 256


def _rf_modulation(signal: Any) -> str:
    """A radio capture's modulation as a row stores it (OOK when unsaid)."""
    modulation = getattr(signal, "modulation", None)
    return str(getattr(modulation, "value", None) or modulation or "OOK").upper()


@contextlib.contextmanager
def _candy_guard(where: str) -> Any:
    """The Candy Drawer never costs a capture or a send: a failure in a
    drawer call is logged at debug and the pipeline carries on."""
    try:
        yield
    except Exception:
        _LOGGER.debug("Candy Drawer: %s failed", where, exc_info=True)

# What a catalog remote's source says about the triggers minted from it
# (2026-08-18). UnknownDevice.source is one of sniffed / manual /
# plucked / echo; the first three are the three USE-as-a-Remote tabs.
# Only "sniffed" is receiver-learned -- a Clipper paste and a Plucker
# pull are both files, and stamping them "remote" told the identity
# rules otherwise, which is why an Arris row pasted through the Clipper
# could not hear itself over air. "echo" never reaches this door (the
# Mirror is not promotable) and falls through to the default.
CATALOG_SOURCE_TRIGGER_ORIGIN = {
    "sniffed": "remote",
    "manual": "clip",
    "plucked": "plucked",
}


@dataclass(frozen=True)
class EchoVerdict:
    """Why ``_match_echo`` claimed a capture as the house hearing itself.

    ``kind`` is one of ``candy_feed``'s ECHO_* names: a send's ticket
    (``send``), the post-send guard (``guard``), the garbled-echo swallow
    (``garbled``), or another integration's beacon window (``foreign``).
    ``ticket`` is the send's expectation for the first three, and ``via``
    names the emitter for a foreign send. A verdict is always truthy, so
    the pipeline's ``if await self._match_echo(...)`` reads as it did.
    """

    kind: str
    ticket: dict[str, Any] | None = None
    via: str | None = None


@dataclass
class NormalizedSignal:
    """Pure normalization output of the capture pipeline (Plucker, v0.5.0).

    The fingerprint / byte-hash / protocol-decode half of
    ``_process_parsed_signal``, split out so the Plucker can normalize a
    plucked ``Command`` without running the Sniffer's dedup / persist /
    live-feed pipeline.
    """

    protocol: str | None
    code: str | None
    raw_timings: list[int]
    frequency: int
    sig_fp: str
    device_address: str | None
    dev_fp: str
    byte_hash: str | None
    decoded_protocol: str | None
    decoded_address: int | None
    decoded_command: int | None
    decoded_fingerprint: str | None
    decoded_extras: dict[str, int] | None
    # The receiver-tolerant fingerprint (2026-08-18). Computed once per
    # capture beside the byte hash and carried down the same way, so the
    # lowest identity tier costs one median per capture rather than one
    # per record it is compared against. None when the capture has no
    # structure to normalize; see identity.py.
    norm_fp: str | None = None
    # THE COVERAGE VERDICT RIDES HERE TOO (GH #134). Mirror rows are
    # built from this dataclass and wig identity is derived through it,
    # so a verdict that stopped at the decoder would leave both of those
    # doors minting rows with no idea whether their decode was real.
    decode_covers: bool | None = None
    # A radio capture (RF hear, round 1): the frame analysis, carried so
    # the mint copies it onto the row. None for infrared.
    rf: Any = None
    # A radio capture's carrier, as its producer or receiver gave it, so a
    # Mirror row for a send nobody in HAIR made still shows its band.
    rf_frequency_hz: int | None = None

    @property
    def medium(self) -> str:
        return MEDIUM_RF if self.rf is not None else "ir"


def _normalize_rf(
    parsed: Any, learned: Iterable[dict[str, Any]] | None = None,
) -> NormalizedSignal:
    """Normalize a radio capture: identity from its frames, no decoders.

    ``parsed`` is the CaptureResult ``_on_rf_signal`` built, whose
    ``raw_timings`` already hold the canonical frame and whose ``rf``
    attribute holds the vote. The radio fingerprint fills the S/L slot,
    the frame hash the byte-hash slot, and the card key the device
    slot, so everything downstream (sticky filing, triggers, repeat
    suppression, the identity tiers) reads a radio row through the
    same fields it reads an infrared one. The decoded tier and the
    receiver-tolerant tier stay empty: they run infrared decoders.

    A clean read of a rolling-code family (KeeLoq, Somfy RTS) is the one
    exception: its decoded fingerprint is the family and the fixed fields
    (remote and button), and its card is that remote. The decoded tier
    wins every match, so each press of one button is the same code
    although part of the frame changes on every press.

    A frame filed by its format may be a press of a recognized button
    (Recognize Remote, rf_learn): ``learned`` holds the catalog's
    learned rules, and a frame one rule names gets that rule's
    ``RFL:`` identity as its decoded fingerprint. Its card is still the
    format card, and no family is read from it. The rules are passed in
    so this stays pure.
    """
    from .rf_family import fixed_identity, read_by_a_family, rolling_identity
    from .rf_format import PREFIX, format_key

    analysis = parsed.rf
    # The frequency it was heard on, where known: a family may be read
    # only near its own (``rf_family.family_of``).
    heard_hz = getattr(parsed, "rf_frequency_hz", None)
    rolling = rolling_identity(parsed.raw_timings, frequency_hz=heard_hz)
    # A fixed code whose family's map gives it an identity (a card per
    # remote, a row per button). It is no rolling code: nothing that
    # judges or refuses a rolling press sees it.
    fixed = None if rolling else fixed_identity(parsed.raw_timings, frequency_hz=heard_hz)
    # The card a frame nobody has filed goes on. A rolling remote's is
    # its remote. A frame a reader reads, and the address-first kind
    # (whose key ends in its address), keep the key their shape gives.
    # Any other frame is keyed by what kind of code it is, where that
    # can be told, so a code whose pulse count follows its data is one
    # card and not one per count.
    if rolling:
        card = rolling.device_key
    elif fixed:
        card = fixed.device_key
    elif analysis.device_key.count(":") > 3 or read_by_a_family(
        parsed.raw_timings, frequency_hz=heard_hz
    ):
        card = analysis.device_key
    else:
        card = format_key(parsed.raw_timings) or analysis.device_key
    recognized = (
        _learned_identity(parsed.raw_timings, learned)
        if learned and not rolling and not fixed and card.startswith(PREFIX)
        else None
    )
    return NormalizedSignal(
        protocol=parsed.protocol,
        code=None,
        raw_timings=list(parsed.raw_timings),
        frequency=getattr(parsed, "frequency", DEFAULT_CARRIER_FREQUENCY),
        sig_fp=analysis.fingerprint,
        device_address=None,
        dev_fp=card,
        byte_hash=analysis.frame_hash,
        decoded_protocol=None,
        decoded_address=None,
        decoded_command=None,
        decoded_fingerprint=(
            (rolling or fixed).fingerprint if (rolling or fixed) else recognized
        ),
        decoded_extras=None,
        norm_fp=None,
        # A learned button's identity covers its press as a rolling
        # family's does: the fixed part, read from the whole frame.
        decode_covers=True if rolling or recognized else None,
        rf=analysis,
        rf_frequency_hz=heard_hz,
    )


def unread_kind(frame: list[int] | None, frequency_hz: int | None = None) -> str | None:
    """The card key a stored radio frame would get now when it is a code
    no reader reads (``DEV:RF:fmt:...``), else whatever key it gets, or
    None when it has no body. The same rule ``_normalize_rf`` files a
    new code by, with the row's own frequency."""
    from .rf_frames import identity_of_frame

    analysis = identity_of_frame(list(frame or []))
    if analysis is None:
        return None
    return _normalize_rf(types.SimpleNamespace(
        protocol=RF_PROTOCOL, raw_timings=list(frame or []), rf=analysis,
        rf_frequency_hz=frequency_hz,
    )).dev_fp


def _learned_identity(
    frame: Any, learned: Iterable[dict[str, Any]],
) -> str | None:
    """The ``RFL:`` identity of the one learned rule this unread frame
    matches, or None. Never raises: a rule that cannot be read is no
    match, and the frame files as it would without it."""
    from .rf_format import UNIT_TOLERANCE, read_bits
    from .rf_learn import find

    try:
        read = read_bits(frame)
        if read is None:
            return None
        fmt, bits = read
        return find(fmt.coding, fmt.unit_us, bits, learned, UNIT_TOLERANCE)
    except Exception:  # a learned rule must never cost a capture its filing
        _LOGGER.debug("Learned button check failed", exc_info=True)
        return None


def normalize(
    parsed: Any, learned: Iterable[dict[str, Any]] | None = None,
) -> NormalizedSignal:
    """Compute fingerprints, byte-hash, and protocol decode for a capture.

    Pure: no ``self`` / ``hass`` / store reference and no side effects.
    Extracted verbatim from ``_process_parsed_signal`` step 1; the
    route / store / push half stays in that method. Both the Sniffer
    pipeline and the Plucker call this, and Sniffer behavior is unchanged
    (same values computed in the same order).

    ``learned`` is the catalog's learned rules for a radio frame
    (``_normalize_rf``); an infrared capture never reads them.
    """
    if is_rf(parsed) and getattr(parsed, "rf", None) is not None:
        return _normalize_rf(parsed, learned)
    sig_fp = EventParser.signal_fingerprint(
        parsed.protocol, parsed.code, parsed.raw_timings
    )
    device_address = EventParser.extract_device_address(
        parsed.protocol, parsed.code
    )
    # Protocol decode runs BEFORE grouping (0.10.1 fast-follow item 4).
    # The Sniffer used to group on carrier plus a raw preamble, which for
    # a code with no NEC-style leader mark is the carrier word plus TWO
    # characters of S/L pattern. That is not enough to tell two remotes
    # apart: on the bench an Arris Vip 2952 Power capture and an Amazon
    # Candles capture both keyed on carrier 006D and preamble "SS", so
    # the Arris codes filed under the Candles remote. The decoder can
    # already tell them apart; it just ran too late to be used.
    #
    # Decoded captures now group on protocol plus address, which is what
    # "same physical remote" actually means. Undecoded captures keep the
    # old raw-preamble key, so nothing that used to group changes unless
    # it decodes. Two UNDECODED codes sharing a carrier and preamble can
    # still collide; widening the generic branch is the follow-on and is
    # deliberately not in this change.
    identity = try_decode_identity(parsed.raw_timings)
    if identity is not None:
        dev_fp = EventParser.device_fingerprint(
            identity.protocol, str(identity.address), parsed.raw_timings,
            code=parsed.code,
        )
    else:
        dev_fp = EventParser.device_fingerprint(
            parsed.protocol, device_address, parsed.raw_timings,
            code=parsed.code,
        )
    # Byte-hash tiebreaker (v0.3.4): distinguishes two distinct commands
    # that collapse to the same S/L fingerprint (Panasonic, TCL, etc.).
    # None for non-Pronto codes, whose fingerprint is already unique.
    byte_hash = EventParser.pronto_byte_hash(parsed.code)
    # Protocol decode (v0.4.0 Phase A): identify NEC-family signals so the
    # matcher can key on the decoded fingerprint and the TX path can
    # re-encode canonical timings. None for undecodable signals or when the
    # library is unavailable. Computed above, before the grouping key.
    # The lowest tier's value, for the records whose bytes never came
    # through a receiver (matrix cells, wig-minted triggers and
    # commands, Clipper, Plucker). Computing it here means every
    # consumer of a capture gets it for free and none of them can
    # compute it a second, different way.
    norm_fp = norm_fingerprint(parsed.raw_timings)
    return NormalizedSignal(
        protocol=parsed.protocol,
        code=parsed.code,
        raw_timings=list(parsed.raw_timings),
        frequency=getattr(parsed, "frequency", DEFAULT_CARRIER_FREQUENCY),
        sig_fp=sig_fp,
        device_address=device_address,
        dev_fp=dev_fp,
        byte_hash=byte_hash,
        decoded_protocol=identity.protocol if identity else None,
        decoded_address=identity.address if identity else None,
        decoded_command=identity.command if identity else None,
        decoded_fingerprint=identity.fingerprint if identity else None,
        decoded_extras=(
            dict(identity.extras) if identity and identity.extras else None
        ),
        decode_covers=identity.covers_capture if identity else None,
        norm_fp=norm_fp,
    )


def normalize_command(command: Any) -> NormalizedSignal:
    """Normalize an infrared ``Command`` captured by the HAIR Tweezer.

    Builds a ``CaptureResult`` from the Command's raw timings and modulation
    (mirroring ``EventParser.parse_received_signal``'s tail) and runs it
    through :func:`normalize`. Used by the Plucker only; never touches the
    Sniffer pipeline.
    """
    raw = list(command.get_raw_timings())
    frequency = (
        getattr(command, "modulation", None) or DEFAULT_CARRIER_FREQUENCY
    )
    parsed = CaptureResult(
        protocol="PRONTO",
        code=raw_to_pronto(raw, frequency=frequency),
        raw_timings=raw,
        frequency=frequency,
    )
    return normalize(parsed)


def _sl_fuzzy_substring_ratio(needle: str, haystack: str) -> float:
    """Edit-distance ratio of ``needle`` against the best-aligned
    substring of ``haystack``, normalized by ``len(needle)``.

    Standard fuzzy-substring DP: the match may start and end anywhere in
    ``haystack`` for free, so one metric covers every mangle shape the
    bench produced -- a truncated head (capture aligns mid-haystack), a
    merged tail (few substitutions), and short shards (small needle
    matching inside the full frame). 0.0 is a perfect substring; 1.0
    means every needle symbol had to be edited.
    """
    n, m = len(needle), len(haystack)
    if n == 0 or m == 0:
        return 1.0
    # prev[j] = min edits to match needle[:i] ending anywhere at haystack[:j].
    prev = [0] * (m + 1)  # free start: matching zero needle costs nothing
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        for j in range(1, m + 1):
            cost = 0 if needle[i - 1] == haystack[j - 1] else 1
            cur[j] = min(
                prev[j - 1] + cost,  # sub / match
                prev[j] + 1,         # delete from needle
                cur[j - 1] + 1,      # insert from haystack
            )
        prev = cur
    return min(prev) / n  # free end


def _rolling_refusal(signal: Any, store: Any = None) -> dict[str, Any] | None:
    """The assign doors' refusal for a rolling-code row, or None.

    The send path refuses it anyway (``rf_send.plan_radio_send``); this
    says so before a command exists that could never be sent. With the
    catalog ``store`` given, a row of a card whose every press is
    different is refused the same way.
    """
    from .rf_send import rolling_row

    if rolling_row(signal) is not None:
        return {"success": False, "code": RF_ROLLING_CODE,
                "error": RF_ROLLING_CODE_MESSAGE}
    if _suspected(store, signal):
        return {"success": False, "code": RF_ROLLING_CODE,
                "error": RF_EVERY_PRESS_MESSAGE}
    return None


def _suspected(store: Any, row: Any) -> bool:
    """Is the row on a card whose every press is different? Never raises."""
    check = getattr(store, "suspected_row", None)
    if check is None:
        return False
    try:
        return check(row) is True
    except Exception:  # a lookup must never break a door
        _LOGGER.debug("Every-press check failed", exc_info=True)
        return False


def every_press_card(device: Any, signal: Any) -> bool:
    """Can this card be marked "every press is different"?

    Only a sniffed radio card whose codes no reader reads, for a row
    with no decoded identity: a card filed by its format, or a card
    filed by pulse count alone for a row no reader and no format reads.
    A row a learned button named is one button pressed again and again:
    it neither counts in the card's run of new codes nor clears the
    mark.
    """
    from .rf_format import PREFIX, is_pulse_count_key, unread_by_any
    from .rf_learn import is_learned

    decoded = getattr(signal, "decoded_fingerprint", None)
    if is_learned(decoded):
        return False
    if (
        getattr(device, "medium", None) != MEDIUM_RF
        or getattr(device, "source", None) != "sniffed"
        or decoded
    ):
        return False
    key = str(getattr(device, "fingerprint", "") or "")
    if key.startswith(PREFIX):
        return True
    return is_pulse_count_key(key) and unread_by_any(
        getattr(signal, "raw_timings", None),
        getattr(signal, "rf_frequency_hz", None),
    )


def _apply_signal_provenance(
    command,
    signal,
    *,
    send_count: int | None = None,
    repeat_count: int | None = None,
    send_spacing_ms: int | None = None,
    set_send_spacing: bool = False,
) -> None:
    """Carry identity from an UnknownSignal onto a newly-assigned IRCommand.

    Centralizes the per-field copy so a future addition to either dataclass
    is made in one place and cannot be half-added (the absent decoded_*
    copy on both assign paths is exactly the bug that produced this fix).

    Precedence on send_count:
      - an explicit WS arg (not None) wins, clamped to >= 1
      - None (the default, meaning the WS payload did not pass the field)
        falls back to signal.send_count, clamped to >= 1
      - a signal.send_count of 0 / falsy also falls back to 1

    Precedence on repeat_count (mirrors send_count):
      - an explicit WS arg (not None) wins, clamped to [0, MAX_DITTO_COUNT]
      - None (the default) falls back to signal.repeat_count

    The Optional sentinel is required for both because ``0 or X`` and ``1 or X``
    short-circuit under Python truthiness, so a truthy fallback cannot tell
    "caller passed 0/1" from "caller did not pass." observed_repeat_count is a
    capture-side observation and intentionally does NOT transfer.
    """
    command.byte_hash = signal.byte_hash
    command.decoded_protocol = signal.decoded_protocol
    command.decoded_address = signal.decoded_address
    command.decoded_command = signal.decoded_command
    command.decoded_fingerprint = signal.decoded_fingerprint
    command.decoded_extras = (
        dict(signal.decoded_extras) if signal.decoded_extras else None
    )
    # A COPY DOOR COPIES THE VERDICT (GH #134). These are the same bytes
    # with the same decode, so re-deriving here would spend a decode to
    # reach the answer already sitting on the signal -- and would put a
    # second place in the tree that could reach a different one.
    command.decode_covers = signal.decode_covers
    # A radio row's medium and frame fields travel with it (RF hear,
    # round 1): the same bytes, so the same identity and the same gap.
    copy_rf_fields(signal, command)
    if repeat_count is not None:
        command.repeat_count = max(0, min(int(repeat_count), MAX_DITTO_COUNT))
    else:
        command.repeat_count = signal.repeat_count
    if is_rf(signal) and (send_count is None or send_count <= 1):
        # A RADIO COUNT OF 1 IS UNSET (RF send, T1; review F5). The panel's
        # assign and make-device doors pass 1 when nobody touched the knob,
        # and 1 is also the row's stored default, so neither is a choice:
        # the row's own count wins when somebody raised it, otherwise the
        # command sends what one press carried (fixed-code receivers want
        # several frames). The editor's own door is a choice and does not
        # come through here.
        from .rf_send import seed_send_count

        own = signal.send_count or 1
        command.send_count = own if own > 1 else seed_send_count(
            getattr(signal, "rf_repeats_observed", None)
        )
    elif send_count is not None:
        command.send_count = max(1, send_count)
    else:
        command.send_count = max(1, signal.send_count or 1)
    # The spacing rides across with the count it belongs to. A signal
    # with no value hands the command no value, and the command stays
    # an old row until somebody saves it (GH #151).
    #
    # ``set_send_spacing`` is what tells a payload that OMITTED the
    # field from one that sent null: only the second clears the value
    # the signal carried. send_count's Optional sentinel cannot do that
    # job here, because None is also a legitimate stored value.
    command.send_spacing_ms = (
        send_spacing_ms if set_send_spacing else signal.send_spacing_ms
    )
    # The raw pin is a user decision on the catalog signal, and this is
    # the only place it crosses onto a command (Highlights, GH #78).
    command.tx_force_raw = signal.tx_force_raw
    # The length the spacing was set against travels with it. A payload
    # that set a different spacing is measured on the command as it now
    # stands; a command that sends once records nothing.
    from .send_plan import clear_block_for_single_send, store_spacing_block

    command.send_spacing_block_us = signal.send_spacing_block_us
    if set_send_spacing:
        store_spacing_block(command, signal.send_spacing_ms)
    else:
        clear_block_for_single_send(command)
    command.plucked_command_name = signal.plucked_command_name
    # WHERE THE BYTES CAME FROM (2026-08-18). A Clipper paste and a
    # Plucker pull never crossed the air, and the receiver-tolerant tier
    # is only for records that did not. ``to_command`` stamps CAPTURED
    # for everything, which is true of a sniffed row and of nothing
    # else that reaches this helper.
    if signal.source in ("manual", "plucked"):
        command.source = CommandSource.IMPORTED


def _imported_decode_covers(code: str, entry: dict) -> bool | None:
    """The verdict for one row of a hand-authored codebook.

    Returns None when nothing can be said: the code does not convert to
    timings, or no registered decoder reads it. Returns False when a
    decoder DOES read it and names something other than what the file
    claims -- a copied triple that our own decoder contradicts is not an
    identity to transmit from. Otherwise the decoder's own verdict.
    """
    from .ir_command import ProntoCommand

    claimed = entry.get("decoded_fingerprint")
    try:
        timings = ProntoCommand(code).get_raw_timings()
    except Exception:
        return None
    identity = try_decode_identity(timings)
    if identity is None:
        return None
    if claimed and identity.fingerprint != claimed:
        return False
    return identity.covers_capture


def _plucked_remote_label(
    friendly_name: str, subdevice: str, shape: str
) -> str:
    """What a new plucked remote is called.

    A packet-map store keeps the shape it always had, "<store>:
    <subdevice>", because the subdevice is a real level in that file and
    a store can hold several of them.

    A flat code list holds ONE remote and has no subdevice level. The
    value it carries in ``store_subdevice`` is a device record inside the
    file, and on every install that record reads "OpenIRBlaster" (the
    integration never writes its own device name there), so pinning it
    to the label produced remotes called "Den Blaster: OpenIRBlaster" --
    the store's name plus the integration's, which tells a person
    nothing they were not already looking at. Those are named after the
    store alone.

    With no friendly name to use, both shapes fall back to the
    subdevice, which is the only thing left that names anything.
    """
    if not friendly_name:
        return subdevice
    if shape == SHAPE_CODE_LIST:
        return friendly_name
    return f"{friendly_name}: {subdevice}"


def _mint_plucked_signal(
    code: str,
    frequency: int,
    command_name: str,
    alias: str,
    now_iso: str,
) -> UnknownSignal:
    """Build one plucked signal from an already-validated Pronto code.

    Shared by the two doors a plucked code can arrive through: the
    single-signal replay path (``create_plucked_signal``) and the bulk
    store read (``import_learned_store``). One function rather than two
    copies, because a replay pluck and a store pluck of the same
    physical button have to land on the same row, and two copies of an
    identity block eventually disagree about how.

    Identity is on the CANONICAL (wire) form, matching the Clipper paste
    and the capture pipeline, so a file-sourced code and the same code
    heard off the air share a fingerprint. The stored ``code`` stays
    exactly as given.

    Decode-on-place runs HERE rather than in the caller so the caller's
    duplicate guard always sees the full tiered identity (decoded first,
    then byte hash, then S/L). A code the registry cannot name stays
    Pronto-only, which is ordinary: raw is still authoritative.
    """
    from .ir_command import ProntoCommand

    sig_fp = canonical_fingerprint("PRONTO", code, [])
    byte_hash = canonical_byte_hash(code)
    try:
        decode_raw = ProntoCommand(code).get_raw_timings()
    except Exception:
        decode_raw = None
    identity = try_decode_identity(decode_raw)
    return UnknownSignal(
        fingerprint=sig_fp,
        byte_hash=byte_hash,
        decoded_protocol=identity.protocol if identity else None,
        decoded_address=identity.address if identity else None,
        decoded_command=identity.command if identity else None,
        decoded_fingerprint=identity.fingerprint if identity else None,
        decoded_extras=(
            dict(identity.extras) if identity and identity.extras else None
        ),
        decode_covers=identity.covers_capture if identity else None,
        protocol="PRONTO",
        code=code,
        raw_timings=[],
        frequency=frequency,
        hit_count=1,
        first_seen=now_iso,
        last_seen=now_iso,
        source="plucked",
        alias=(alias or "").strip(),
        plucked_command_name=command_name,
        # No send_spacing_ms: a vendor's learned store records bytes and
        # nothing about how often to repeat them, so there is no source
        # value to carry. The row is old-style until somebody saves it,
        # which is what R4 says for a source that has none (GH #151).
    )


_REMOTE_LABEL = re.compile(r"Remote (\d+)")


def next_remote_label(devices: Iterable[Any]) -> str:
    """The name of a new Sniffer card: "Remote N", one more than the
    highest "Remote N" in use. Counting cards instead would hand out a
    number a card still shows once another card is removed. Names people
    typed don't count."""
    highest = 0
    for device in devices:
        match = _REMOTE_LABEL.fullmatch(getattr(device, "label", None) or "")
        if match:
            highest = max(highest, int(match.group(1)))
    return f"Remote {highest + 1}"


class SignalMonitor:
    """Core always-on IR signal listener.

    Lifecycle:
    - ``async_start()`` -- subscribe to HA event bus, load signal store.
    - ``async_stop()`` -- unsubscribe, flush pending writes.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        signal_store: SignalStore,
        hair_store: HAIRStore,
        trigger_manager: Any | None = None,
        matrix_listener: Any | None = None,
    ) -> None:
        self._hass = hass
        self._signal_store = signal_store
        self._hair_store = hair_store
        self._trigger_manager = trigger_manager
        # The hear side of a matrix Remote (signpost 4, Track M).
        # Optional for the same reason trigger_manager is: plenty of
        # tests drive the capture pipeline without one.
        self._matrix_listener = matrix_listener
        self._unsub: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        # Per-receiver subscription handles, keyed by entity_id (receiver
        # hot-plug, v0.5.8). Receivers are tracked DYNAMICALLY -- see
        # _reconcile_receivers -- so this dict grows and shrinks as
        # receiver entities appear and disappear; _unsubs keeps only the
        # non-per-receiver listeners (domain trackers, bridge tracking).
        self._receiver_subs: dict[str, CALLBACK_TYPE] = {}
        # The started-once re-scan handle lives OUTSIDE _unsubs (teardown
        # guard, 2026-07-28): a one-time listener consumes itself at fire
        # time, and calling its stale unsubscribe on shutdown makes HA
        # log "Unable to remove unknown job listener" on every normal
        # restart. _on_hass_started clears this the moment it fires, so
        # async_stop only unsubscribes a listener that never got to fire.
        self._started_unsub: CALLBACK_TYPE | None = None
        # Availability watcher over the current receiver inventory,
        # rewired at the end of every reconcile. This -- not the domain
        # add/remove trackers -- is what heals subscriptions across a
        # config entry reload: registry-registered entities are NEVER
        # state-removed on unload (HA writes an ``unavailable``
        # placeholder instead, verified live on 2026.7.2), so the reload
        # signal is the unavailable->available transition. Mirrors HA
        # core's own InfraredReceiverConsumerEntity, which drops its
        # subscription on unavailable and resubscribes on available.
        self._receiver_watch_unsub: CALLBACK_TYPE | None = None
        # RF receivers skipped by the GH #72 guard, so the "not
        # subscribing" note logs once per entity per run instead of on
        # every reconcile.
        self._rf_skip_logged: set[str] = set()
        # Radio capture devices (RF hear, round 1): rf_receive.py's
        # tracker, started beside the infrared path.
        self._rf_tracker: Any = None
        # Always-on radio receivers: their software
        # Listen windows and counters (rf_window.py), and one burst
        # assembler per radio receiver for split delivery (rf_burst.py).
        from .rf_window import RfAlwaysOn

        self.rf_always_on = RfAlwaysOn(hass)
        # Hold ears (hold_ear.py): notices a receiver that looks like
        # one, so its Sniffer pill can offer the pairing.
        self.hold_suggester = HoldEarSuggester(hass)
        self._rf_bursts: dict[str, Any] = {}
        # --- The Mirror (v0.6.6): send expectations + emitter beacons ---
        # Expectations for HAIR's OWN sends: full identity known.
        # Each: {"decoded_fp", "sig_fp", "row_key", "expires", "cancel"}.
        self._echo_expectations: list[dict[str, Any]] = []
        # Foreign sends discovered via emitter state beacons: emitter ->
        # {"expires", "cancel", "label", "echoed"}.
        self._foreign_pending: dict[str, dict[str, Any]] = {}
        # Own-beacon suppression marks: emitter -> monotonic timestamp of
        # HAIR's most recent recorded send on that emitter.
        self._own_send_marks: dict[str, float] = {}
        # The Devices tab's facts (RF hear round 1, frontend): when HAIR
        # last sent through each emitter and last took a code from each
        # receiver, as UTC ISO strings. In memory only: after a restart
        # the card leaves the column blank until a value exists, because
        # HAIR cannot tell "never" from "not since the restart".
        self._last_sent_at: dict[str, str] = {}
        self._last_heard_at: dict[str, str] = {}
        # When each receiver's last EVENT_RECEIVER_HEARD went out (monotonic).
        self._heard_pushed: dict[str, float] = {}
        self._beacon_unsub: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._native_mode: bool = False

        # Rate limiting: fingerprint -> list of event timestamps (monotonic).
        self._rate_buckets: dict[str, list[float]] = defaultdict(list)

        # Repeat suppression: signal identity -> last event time (monotonic).
        # Keyed by (strongest identity, receiver_key): per-receiver so
        # cross-receiver captures of the same press are not dropped as
        # storage-path repeats (v0.5.7); identity is the strongest tier the
        # capture carries -- (tier, value) from SignalIdentity.strongest_key
        # -- so two different sub-threshold buttons in quick succession are
        # both stored, while a boundary protocol's fingerprint flip does
        # not defeat suppression (v0.5.8 unified identity).
        self._last_seen_times: dict[tuple[tuple[int, str], str], float] = {}
        # Press cues (GH #237): where the frame itself proves a new press,
        # the repeat windows let it through. Per receiver and button; see
        # press_cues.py.
        self._press_cues = PressCueTracker()
        # When each catalog row last had its receivers stamped
        # (monotonic), so captures of one press by several receivers
        # gather into one ``last_heard_by`` (the Mirror's heard rows).
        self._heard_by_stamped: dict[str, float] = {}
        # Each row's latest counted press: when it began and the
        # receivers that heard it, so another receiver's copy of it adds
        # no hit (``_new_press``). Memory only.
        self._row_press: dict[str, tuple[float, set[str]]] = {}
        # Each radio format card's run of new codes (``_every_press_run``):
        # how many, when the run began, and the latest counted press with
        # the receivers that heard it. Memory only.
        self._card_runs: dict[str, list[Any]] = {}
        # Recognize Remote sessions (rf_recognize), in memory only.
        from .rf_recognize import Recognizer

        self.recognize = Recognizer(
            signal_store,
            self._recognize_changed,
            call_later=lambda delay, fn: self._hass.loop.call_later(delay, fn),
            bound=self._has_triggers,
        )
        # When each radio row on a format card was first heard in this
        # run (monotonic). A row not in it was first heard before the
        # last restart, or long ago.
        self._row_first: dict[str, float] = {}
        # Rolling-code presses already heard, in memory only (rf_replay).
        from .rf_replay import RollingReplay

        self._rf_replay = RollingReplay()
        # When each radio code was last recognized on each receiver, for
        # the receiver callback's answer to a press's later frames.
        self._rf_recognized_at: dict[tuple[str, str], float] = {}
        # The rolling remotes a user paired, with their stored counters
        # (rf_pairing). Loaded in async_start; a paired remote's presses
        # are judged there, every other remote's by _rf_replay.
        from .rf_pairing import RollingPairs

        self.rolling_pairs = RollingPairs(hass)
        self._rolling_pairs_loaded = False
        # The receiver that last heard each rolling remote, for the Learn
        # picker on a Remote's settings. Memory only.
        self._rolling_heard_by: dict[tuple[str, str], str] = {}
        # The receivers that heard each rolling remote's latest press. The
        # replay check is shared, so another receiver's copy of that press
        # reads as HELD; it still counts as heard there. Memory only.
        self._rolling_press_heard: dict[tuple[str, str], set[str]] = {}
        # Each rolling remote's last new press, per channel: its counter
        # and when, so pairing from its card can take that press as the
        # first of two (``rolling_seeds``). Memory only, never logged.
        self._rolling_last_new: dict[tuple[str, str], tuple[int, float]] = {}
        # When each receiver last voted a burst, on the monotonic clock
        # (``_rf_quiet``). Memory only.
        self._rf_last_vote: dict[str, float] = {}
        # Security+ 1.0's two half-words, put back together per receiver
        # when they arrive as separate bursts (``rf_secplus``).
        from .rf_secplus import HalfHolder

        self._secplus_halves = HalfHolder(on_dropped=self._secplus_half_dropped)

        # Per-device-fingerprint rate limit for the dismiss-activity bus
        # event push. Separate from ``_rate_buckets`` so the dismiss-activity
        # gate cannot consume budget from the in-feed signal path. Budget is
        # ``SIGNAL_WS_PUSH_RATE_LIMIT`` events / second / fingerprint, sliding
        # 1-second window. Keeps a held-down button on a dismissed remote
        # from flooding the WS channel with glow pulses.
        self._dismiss_push_buckets: dict[str, list[float]] = defaultdict(list)

        # Real-time subscribers (WebSocket push).
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []
        # The Candy Drawer's listeners (candy_feed.py): every frame heard
        # and every send made, raw, while a panel has the drawer open.
        # Empty means nothing is built for it at all.
        self._candy: list[candy_feed.CandyListener] = []
        # The listeners among them that asked for every static capture,
        # not only the summary.
        self._candy_static: list[candy_feed.CandyListener] = []
        # One number per TX block, so an echo can name the send it is.
        self._candy_seq = 0
        # Per radio receiver, the static captures not yet summarized:
        # [count, wall time of the first, the flush timer]. Filled only
        # while a drawer is open.
        self._candy_static_window: dict[str, list[Any]] = {}
        # Per radio receiver, the unknown frames waiting for their burst
        # to end, oldest first, as (fingerprint, event, capture): printed
        # if the burst votes, static if it ends lone. ``capture`` is shared
        # by the frames of one capture, [held, printed], so a capture is
        # counted static once, when its last held frame ends lone and none
        # of its frames printed. Filled only while a drawer is open; at
        # most CANDY_HOLD_MAX frames per receiver.
        self._candy_hold: dict[
            str, collections.deque[tuple[str, dict[str, Any], list[Any]]]
        ] = {}
        # Per receiver key, what the last printed RX block carried and
        # when (monotonic), so a ditto can carry the verdict of the frame
        # it repeats. Drawer-only: written in _candy_rx, never read by
        # the ditto attribution.
        self._candy_memo: dict[
            str, tuple[candy_feed.CandyVerdict, float, float | None]
        ] = {}

        # HA device_ids that have fired ``esphome.remote_received`` events
        # since HA started. Populated lazily as bridge events arrive.
        # Used by ``receiver_discovery.list_receiver_hardware`` to decide
        # whether to surface an ESPHome (legacy bridge) provider entry
        # for a given device. Resets on HA restart -- we have no way to
        # introspect the ESPHome YAML statically, so the only signal that
        # ``on_pronto:`` is configured is observing events.
        self._bridge_active_device_ids: set[str] = set()

        # Capture-side NEC ditto observation (v0.5.5). In-memory only; does
        # not persist across restarts.
        #
        # Per-receiver ditto anchors (v0.5.7). Keyed by receiver_entity_id, or
        # the "__legacy__" sentinel for legacy captures, so two receivers
        # observing the same physical press keep independent attribution
        # instead of corrupting a shared single anchor. Written synchronously
        # in _on_received_signal the moment a non-repeat signal arrives, then
        # filled with the persisted signal_id once _process_parsed_signal
        # completes, or removed if that path returns early.
        #   value (None, t, dev_fp)      -- main frame in flight (sentinel)
        #   value (signal_id, t, dev_fp) -- anchor live and writable
        # The dev_fp slot is unread today; kept for shape stability.
        self._ditto_anchor: dict[
            str, tuple[str | None, float, str | None]
        ] = {}
        # HAIR listening right now: one entry per open Listen, Learn or
        # Fix window (websocket_api._arm_listen), naming its receiver,
        # or None for every receiver.
        self._listens: dict[int, str | None] = {}
        self._listen_seq = 0
        # Capture devices whose window HAIR opened from the Sniffer's
        # pill (websocket_api.ws_receiver_listen), until HAIR closes it
        # or the window is seen closed.
        self._windows_opened: set[str] = set()
        # Running ditto count in the current burst, per receiver; reset on each
        # new main frame.
        self._ditto_running_count: dict[str, int] = {}
        # Timestamp of the most recent attributed ditto per receiver, for the
        # inter-frame gate. Key absent = no ditto yet in this burst.
        self._last_ditto_monotonic: dict[str, float] = {}

    @property
    def bridge_active_device_ids(self) -> set[str]:
        """Device IDs that have fired esphome.remote_received this session."""
        return self._bridge_active_device_ids

    # -----------------------------------------------------------------
    # Lifecycle
    # -----------------------------------------------------------------

    async def async_start(self) -> None:
        """Start listening for IR events.

        Native path (HA 2026.6+): receivers are tracked DYNAMICALLY. Two
        separate questions used to be conflated here, and the difference
        is the blalor hot-plug/cold-boot bug class:

        - *Does this HA ship the native receiver API?* A capability
          question, stable for the process lifetime, answered by whether
          the import succeeds. This -- and ONLY this -- selects legacy
          mode (HA 2026.4-2026.5, ``_start_legacy_event_bus``).
        - *Are any receivers present right now?* A transient inventory
          question whose answer can legitimately be "none yet" (cold-boot
          ordering, proxy added later). Inventory is handled by
          ``_reconcile_receivers`` and the domain trackers, never by
          falling back to the legacy bus -- the old empty-inventory
          fallback latched HAIR onto a channel our shipped YAML does not
          even emit, permanently, until a manual reload.

        Even when the native path is active, we also wire a tracking-only
        listener on ``esphome.remote_received`` so the Receivers UI can
        surface ``RX-BRIDGE`` for devices that still have ``on_pronto:``
        YAML configured alongside their native receiver (this now also
        covers the native-with-zero-receivers wait state). In legacy mode
        the main ``_on_ir_event`` handler already records device_ids as
        part of its processing, so we don't double-subscribe.
        """
        if not self._signal_store.loaded:
            await self._signal_store.async_load()
        if not self._rolling_pairs_loaded:
            await self.rolling_pairs.async_load()
            self._rolling_pairs_loaded = True

        # The Mirror (v0.6.6): every platform send flips its emitter's
        # state to the send timestamp (core's @final bookkeeping), so a
        # state_changed on an infrared emitter is a send beacon -- which
        # emitter, exactly when -- for ANY integration's transmissions.
        self._beacon_unsub = self._hass.bus.async_listen(
            "state_changed", self._on_emitter_beacon
        )

        try:
            # Capability probe only -- no inventory consulted, nothing
            # subscribed here. Raises ImportError on HA 2026.4-2026.5,
            # where the infrared component lacks the receiver API.
            from homeassistant.components.infrared import (  # noqa: F401
                async_subscribe_receiver,
            )
        except ImportError:
            self._start_legacy_event_bus()
        else:
            self._start_native_tracking()

        if self._native_mode:
            unsub = self._hass.bus.async_listen(
                LEGACY_ESPHOME_IR_EVENT, self._on_bridge_tracking_event
            )
            self._unsubs.append(unsub)

        # Radio receivers (RF hear, round 1). Independent of the infrared
        # path's mode: a core with radio receivers always has the native
        # infrared receiver API too, and a core without them gets a
        # tracker that finds nothing to subscribe.
        from .rf_receive import RfReceiverTracker

        self._rf_tracker = RfReceiverTracker(
            self._hass,
            self._on_rf_signal,
            on_attach=self.rf_always_on.attach,
            on_detach=self._rf_detach,
        )
        self._rf_tracker.async_start()

    @callback
    def _on_bridge_tracking_event(self, event: Event) -> None:
        """Record bridge-active device_ids alongside native mode.

        Native mode handles signal processing via the receiver subscription;
        this listener exists purely so the UI can show ``RX-BRIDGE`` for
        ESPHome devices that still emit legacy bus events from a residual
        ``on_pronto:`` YAML block. Cheap; runs in the event loop.

        Native mode with ZERO receivers plus bridge activity is a special
        case worth shouting about: the device is emitting legacy events
        that nothing is processing (the native path owns processing, and
        it has no receivers). That is an old-firmware/old-YAML device on
        a modern HA -- tell the user, once per device, instead of letting
        the Sniffer silently show nothing.
        """
        device_id = (event.data or {}).get("device_id")
        if isinstance(device_id, str) and device_id:
            if (
                device_id not in self._bridge_active_device_ids
                and not self._receiver_subs
            ):
                _LOGGER.warning(
                    "ESPHome device %s is emitting legacy on_pronto bus "
                    "events, but no native receiver entity is subscribed, "
                    "so its signals are NOT being processed. On HA 2026.6+ "
                    "update the device's ESPHome YAML/firmware to the "
                    "native receiver platform (see HAIR's esphome/ "
                    "examples)",
                    device_id,
                )
            self._bridge_active_device_ids.add(device_id)

    @callback
    def _start_native_tracking(self) -> None:
        """Enter native mode and track receiver entities dynamically.

        ``_native_mode`` means exactly "we are on the native path" -- it is
        set here unconditionally, receivers present or not. The infrared
        component exposes no dispatcher signal or hook for receivers
        appearing (verified against HA 2026.7 source), so inventory is
        tracked the way HA core's own ``InfraredConsumerEntity`` does it:
        through the state machine, via the domain add/remove trackers.

        Ordering matters: the trackers are wired BEFORE the first
        reconcile, so a receiver registering in between is caught by the
        tracker instead of falling into a snapshot-vs-listener gap. The
        ``EVENT_HOMEASSISTANT_STARTED`` re-scan is belt-and-braces for
        cold boots (and guarded, so a config entry added at runtime does
        not wait on an event that already fired).
        """
        self._native_mode = True
        self._unsubs.append(
            async_track_state_added_domain(
                self._hass, "infrared", self._on_infrared_entity_added
            )
        )
        self._unsubs.append(
            async_track_state_removed_domain(
                self._hass, "infrared", self._on_infrared_entity_removed
            )
        )
        if self._hass.state is not CoreState.running:
            self._started_unsub = self._hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED, self._on_hass_started
            )
        self._reconcile_receivers()
        if self._receiver_subs:
            _LOGGER.info(
                "Signal monitor started (native mode, %d receiver(s))",
                len(self._receiver_subs),
            )
        else:
            _LOGGER.info(
                "Signal monitor started (native mode); no receivers "
                "present yet, waiting for one to appear"
            )

    @callback
    def _on_hass_started(self, _event: Event) -> None:
        """Re-scan for receivers once Home Assistant finishes starting."""
        # The one-time listener just consumed itself; drop the handle so
        # async_stop does not call a dead unsubscribe (teardown guard,
        # 2026-07-28).
        self._started_unsub = None
        self._reconcile_receivers()

    @callback
    def _on_infrared_entity_added(self, event: Event) -> None:
        """An infrared-domain entity appeared in the state machine.

        Fires for emitters too (Tuya, Broadlink, HAIR's own Tweezer);
        harmless, because reconcile filters through
        ``async_get_receivers``. This tracker only sees BRAND-NEW
        entities (old_state None) -- a config entry reload does NOT fire
        it, because registered entities keep an ``unavailable`` state
        placeholder across unload; the reload heal lives in
        ``_on_receiver_availability_change``. The release-first branch
        below is defensive belt-and-braces for any path where an added
        event arrives for an id we still track.
        """
        entity_id = (event.data or {}).get("entity_id")
        if entity_id in self._receiver_subs:
            self._release_receiver(entity_id)
        self._reconcile_receivers()

    @callback
    def _on_infrared_entity_removed(self, event: Event) -> None:
        """An infrared-domain entity left the state machine.

        Only genuine removal from the state machine fires this -- an
        entity deleted outright, or removed from the entity registry.
        Config entry unload/reload does NOT: registered entities keep an
        ``unavailable`` placeholder (that transition is handled by
        ``_on_receiver_availability_change`` instead).
        """
        entity_id = (event.data or {}).get("entity_id")
        if entity_id in self._receiver_subs:
            self._release_receiver(entity_id)

    @callback
    def _reconcile_receivers(self) -> None:
        """Bring receiver subscriptions in line with the current inventory.

        Idempotent and cheap; safe to call from any path (initial start,
        domain trackers, the started-once re-scan). Subscribes every
        receiver not yet tracked and releases every tracked id no longer
        listed. One bad entity cannot abort the loop -- and can NEVER
        route us onto the legacy bus.

        RF receivers are excluded from the inventory entirely (GH #72):
        combined RF/IR hardware exposes RF proxy receivers on the
        infrared platform, and subscribing them floods the store with
        ambient radio chatter. Filtering ``current`` up front keeps
        them out of the subscription loop AND the availability watcher,
        and releases one that was somehow subscribed before this guard.
        """
        from homeassistant.components.infrared import (  # type: ignore[attr-defined]
            async_get_receivers,
            async_subscribe_receiver,
        )

        from .receiver_filter import partition_receivers

        try:
            inventory = list(async_get_receivers(self._hass))
        except Exception:
            # Never fail setup (or a tracker callback) on a bad scan; the
            # trackers and the started-once re-scan retry naturally. And
            # never, ever select legacy mode from here.
            _LOGGER.warning(
                "Receiver inventory scan failed; will retry on the next "
                "reconcile",
                exc_info=True,
            )
            return
        ir_ids, rf_ids = partition_receivers(self._hass, inventory)
        for entity_id in rf_ids:
            if entity_id not in self._rf_skip_logged:
                self._rf_skip_logged.add(entity_id)
                _LOGGER.info(
                    "Not subscribing to %s: it reads as an RF receiver, "
                    "and HAIR captures IR only (ambient RF chatter would "
                    "flood the Sniffer). Radio receivers are heard "
                    "through the radio_frequency platform instead",
                    entity_id,
                )
        current = set(ir_ids)
        states = self._hass.states
        for entity_id in [e for e in self._receiver_subs if e not in current]:
            self._release_receiver(entity_id)
        for entity_id in sorted(current - set(self._receiver_subs)):
            state = states.get(entity_id)
            if state is None or state.state == STATE_UNAVAILABLE:
                # Mirror core's consumer entity: never subscribe to an
                # unavailable receiver (its object may be mid-teardown).
                # The availability watcher below subscribes it the moment
                # it comes (back) up.
                continue
            try:
                # rid=... binds the loop var by value (avoids late-binding)
                # and threads the capturing receiver's entity_id into the
                # callback so location-aware triggers know where the signal
                # was received.
                unsub = async_subscribe_receiver(
                    self._hass,
                    entity_id,
                    lambda sig, rid=entity_id: self._on_received_signal(
                        sig, rid
                    ),
                )
            except Exception:
                # HomeAssistantError when the entity is missing or not a
                # receiver (it may still be registering). Skip it; the
                # added-domain tracker will bring it back when it settles.
                _LOGGER.warning(
                    "Could not subscribe to receiver %s; skipping",
                    entity_id,
                    exc_info=True,
                )
                continue
            self._receiver_subs[entity_id] = unsub
            _LOGGER.debug("Subscribed to receiver %s", entity_id)

        # (Re)wire the availability watcher over the full inventory,
        # available or not -- unavailable receivers are exactly the ones
        # we need to hear come up.
        if self._receiver_watch_unsub is not None:
            self._receiver_watch_unsub()
            self._receiver_watch_unsub = None
        if current:
            self._receiver_watch_unsub = async_track_state_change_event(
                self._hass, sorted(current), self._on_receiver_availability_change
            )

    @callback
    def _on_receiver_availability_change(self, event: Event) -> None:
        """A tracked receiver's state changed; manage its subscription.

        The reload/ghost heal (mirrors HA core's
        ``InfraredReceiverConsumerEntity``): a receiver going
        ``unavailable`` has its subscription released -- across a config
        entry reload the entity object is about to be replaced, and a
        handle bound to the dead object would otherwise look "covered"
        forever. When it transitions back to available, subscribe fresh,
        which resolves the CURRENT entity object. Ordinary value updates
        (a received signal bumps the receiver's state; from Home Assistant
        2027.1 only a recognized one) return on the cheap path.
        """
        data = event.data or {}
        entity_id = data.get("entity_id")
        new_state = data.get("new_state")
        if entity_id in self._windows_opened:
            self._forget_window_if_closed(entity_id, data.get("old_state"), new_state)
        if (
            entity_id
            and entity_id.startswith("radio_frequency.")
            and new_state is not None
            and new_state.attributes.get("capturing") is True
        ):
            old_state = data.get("old_state")
            if old_state is None or old_state.attributes.get("capturing") is not True:
                # A windowed receiver opened its window: its "can't read"
                # count starts again.
                self.rf_always_on.window_opened(entity_id)
        available = (
            new_state is not None and new_state.state != STATE_UNAVAILABLE
        )
        if not available:
            if entity_id in self._receiver_subs:
                self._release_receiver(entity_id)
            return
        if entity_id not in self._receiver_subs:
            self._reconcile_receivers()

    @callback
    def _release_receiver(self, entity_id: str) -> None:
        """Release one receiver subscription and purge its state.

        The v0.5.7 in-flight ditto attribution is keyed per receiver; a
        fresh entity object must never inherit a stale anchor. Repeat
        suppression is keyed ``((tier, value), receiver_key)`` (v0.5.8
        unified identity) and its entries expire in
        ``SIGNAL_REPEAT_SUPPRESS_MS`` anyway, but the sweep bounds growth
        across many reload cycles.
        """
        unsub = self._receiver_subs.pop(entity_id, None)
        if unsub is not None:
            with contextlib.suppress(Exception):
                unsub()
        self._ditto_anchor.pop(entity_id, None)
        self._ditto_running_count.pop(entity_id, None)
        self._last_ditto_monotonic.pop(entity_id, None)
        for key in [k for k in self._last_seen_times if k[1] == entity_id]:
            del self._last_seen_times[key]
        self._press_cues.forget_receiver(entity_id)
        _LOGGER.debug("Released receiver subscription for %s", entity_id)

    def _start_legacy_event_bus(self) -> None:
        """Subscribe to ``esphome.remote_received`` events (legacy path)."""
        self._unsub = self._hass.bus.async_listen(
            LEGACY_ESPHOME_IR_EVENT, self._on_ir_event
        )
        self._native_mode = False
        _LOGGER.info("Signal monitor started (legacy event bus mode)")

    @property
    def native_mode(self) -> bool:
        """Return True if using native receiver API."""
        return self._native_mode

    @property
    def has_receivers(self) -> bool:
        """Whether HAIR currently has any working receive path."""
        return bool(self.receiver_media)

    @property
    def receiver_media(self) -> list[str]:
        """The kinds of receiver HAIR is listening to: "ir", "rf" or both.

        Infrared counts when at least one native receiver is actually
        subscribed, or at least one ESPHome bridge has fired an event
        this session; radio when at least one radio receiver is
        subscribed. This is subscription presence, not mode: native mode
        with zero receivers genuinely cannot receive.
        """
        media: list[str] = []
        if self._receiver_subs or self._bridge_active_device_ids:
            media.append("ir")
        if self._rf_tracker is not None and self._rf_tracker.subscribed:
            media.append("rf")
        return media

    async def async_stop(self) -> None:
        """Stop listening, flush pending writes."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        for assembler in self._rf_bursts.values():
            assembler.discard()
        self._rf_bursts.clear()
        # The drawer: its listeners belong to connections of this
        # monitor, and its timers must not fire into them after a reload.
        self._candy.clear()
        self._candy_static.clear()
        self._candy_drop_all()
        if self._rf_tracker is not None:
            self._rf_tracker.async_stop()
            self._rf_tracker = None
        self.rf_always_on.async_stop()
        # A press-filled radio row still waiting for its debounced save
        # is written now rather than lost to the unload.
        fill_save = self.__dict__.get("_radio_fill_save")
        if fill_save is not None:
            fill_save.cancel()
            self._radio_fill_save = None
            await self._hair_store.async_save()
        # A paired remote's counter still waiting for its delayed save.
        await self.rolling_pairs.async_flush()
        for entity_id in list(self._receiver_subs):
            self._release_receiver(entity_id)
        if self._receiver_watch_unsub is not None:
            self._receiver_watch_unsub()
            self._receiver_watch_unsub = None
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        # Only an UNFIRED started-once listener still owns a live
        # subscription; a fired one already cleared this handle
        # (teardown guard, 2026-07-28).
        if self._started_unsub is not None:
            self._started_unsub()
            self._started_unsub = None
        if self._beacon_unsub is not None:
            self._beacon_unsub()
            self._beacon_unsub = None
        for exp in self._echo_expectations:
            cancel = exp.get("cancel")
            if cancel is not None:
                cancel.cancel()
        self._echo_expectations.clear()
        for pending in self._foreign_pending.values():
            cancel = pending.get("cancel")
            if cancel is not None:
                cancel.cancel()
        self._foreign_pending.clear()
        await self._signal_store.async_shutdown()
        _LOGGER.info("Signal monitor stopped")


    # -----------------------------------------------------------------
    # The Mirror (v0.6.6): send audit + echo attribution
    # -----------------------------------------------------------------

    def record_send_rf(
        self,
        row: Any,
        plan: Any,
        source_label: str,
        heard_future: asyncio.Future[str | None] | None = None,
        *,
        device_name: str | None = None,
        command_name: str | None = None,
        origin: str | None = None,
    ) -> None:
        """``record_send`` for a radio send (RF send, T1; plan 5.10).

        ``device_name``, ``command_name`` and ``origin`` are for the
        Candy Drawer's TX block only, as on ``record_send``.

        The Mirror row and the echo ticket are made from what goes on the
        air, read by the receive path's own code: the wire frame repeated,
        through ``rf_frames.analyze``, so a receiver hearing HAIR's burst
        votes to the same fingerprint the ticket holds, whether it gets
        the burst whole (an RM4 Pro window) or a frame per capture (an
        Athom, through the burst assembler). The ticket is radio-only and
        claims on that exact fingerprint. Its budget is in bursts, because
        the receive path hands the pipeline one capture per burst: one,
        unless the send outlasts ``RF_BURST_HOLD_S``.
        """
        from . import rf_frames

        try:
            # Three copies, not two: the receive path reads a capture's
            # last space as the receiver's idle, so the final frame never
            # counts as closed, and the vote needs two closed frames.
            analysis = rf_frames.analyze(list(plan.timings) * 3)
            if analysis is None:
                raise ValueError("the wire frame did not vote")
            parsed = CaptureResult(
                protocol=RF_PROTOCOL,
                code=None,
                raw_timings=list(analysis.frame),
                medium=MEDIUM_RF,
                rf_frame_hash=analysis.frame_hash,
                rf_repeats_observed=plan.count,
                rf_frame_gap_us=analysis.gap_us,
                rf_frame_gap_source=analysis.gap_source,
                rf_header_shape=analysis.header_shape,
                rf_short_mark_us=analysis.short_mark_us,
            )
            copy_rf_fields(row, parsed)
            parsed.medium = MEDIUM_RF
            # The Mirror says what went on the air, after substitution.
            parsed.rf_frequency_hz = plan.on_air_hz or getattr(
                row, "rf_frequency_hz", None
            )
            parsed.rf_frame_hash = analysis.frame_hash
            parsed.rf_repeats_observed = plan.count
            parsed.rf = analysis  # type: ignore[attr-defined]
            n = _normalize_rf(parsed)
        except Exception:  # never let audit bookkeeping break a send
            _LOGGER.exception("Mirror: failed to read an outgoing radio send")
            return
        emitter_ids = list(plan.attempted)
        emitters = ", ".join(
            self._friendly_name(e) for e in emitter_ids
        ) or "unknown transmitter"
        label = f"{source_label} -- via {emitters}"
        now = monotonic()
        candy_seq = None
        if self._candy:
            with _candy_guard("radio TX"):
                candy_seq = self._candy_tx_rf(
                    row, plan, n, source_label,
                    device_name=device_name, command_name=command_name,
                    origin=origin,
                )
        sent_at = datetime.now(UTC).isoformat()
        for entity_id in emitter_ids:
            self._own_send_marks[entity_id] = now
            self._last_sent_at[entity_id] = sent_at
        self._hass.async_create_task(
            self._mirror_upsert(
                n,
                decoded_fp=None,
                echo_source=label,
                reset_heard=True,
                send_count=plan.count,
                repeat_count=0,
                rf_fields=parsed,
            )
        )
        extra_window_s = max(0.0, float(plan.air_s)) + MIRROR_ECHO_MARGIN_S
        expires = now + MIRROR_ECHO_TTL_S + extra_window_s
        expectation: dict[str, Any] = {
            "medium": MEDIUM_RF,
            "decoded_fp": None,
            "sig_fp": n.sig_fp,
            "norm_fp": None,
            "row_key": n.sig_fp,
            "extra_window_s": extra_window_s,
            "expires": expires,
            # No garble swallow for radio (plan 5.10): ``sl`` is None, so
            # the garble branch never runs. ``garble_expires`` is still
            # set, equal to ``expires``, because the cleanup below (and
            # any reader of the ticket) takes it as one of its windows.
            "sl": None,
            "garble_expires": expires,
            "burst": None,
            "burst_sl": None,
            "burst_sig_fp": None,
            "frame_entries": len(n.raw_timings),
            "cancel": None,
            "heard_future": heard_future,
            "claim_budget": max(1, math.ceil(plan.air_s / RF_BURST_HOLD_S)),
            "claims_left": {},
            # A pin's relay with Ignore echoes unchecked (GH #378): the
            # receivers this ticket may not claim on. None: any.
            "no_claim_on": current_no_claim_on(),
            "garble_left": {},
            "emitters": emitter_ids,
            "armed_at": None,
            "guard_until": 0.0,
            "candy_seq": candy_seq,
        }
        self._echo_expectations.append(expectation)

        def _expire() -> None:
            if expectation in self._echo_expectations:
                self._echo_expectations.remove(expectation)

        # The same rule as the infrared ticket's cleanup in record_send:
        # the later of the fixed time and the ticket's own windows, read
        # from the ticket, so a burst widened by its air time keeps its
        # window to the end.
        expectation["cancel"] = self._hass.loop.call_later(
            max(
                MIRROR_ECHO_TTL_S,
                MIRROR_OWN_BEACON_WINDOW_S,
                expectation["expires"] - now,
                expectation["garble_expires"] - now,
            ),
            _expire,
        )

        def _arm_fallback() -> None:
            if expectation.get("armed_at") is None:
                self._arm_expectation(expectation, monotonic())

        self._hass.loop.call_later(PINNED_TICKET_ARM_FALLBACK_S, _arm_fallback)

    async def _test_radio(
        self, signal: Any, emitter_entity_id: str
    ) -> dict[str, Any]:
        """The Sniffer's Test for a radio row, through one transmitter."""
        from .emitters import EMITTER_WRONG_MEDIUM
        from .rf_send import (
            SendRefusedError,
            async_transmit,
            is_radio_entity,
            plan_radio_send,
        )

        # The door refuses the other medium first (T2); this is the
        # second line, with the same code.
        if not is_radio_entity(emitter_entity_id):
            return {"success": False, "code": EMITTER_WRONG_MEDIUM,
                    "error": f"{emitter_entity_id} is not a radio transmitter"}
        # A captured rolling code, or a row of a card whose every press
        # is different, is never sent.
        refused = _rolling_refusal(signal, self._signal_store)
        if refused is not None:
            return refused
        # A Sniffer row is minted with the default count of 1, which is not
        # a choice: Test sends what one press carried, as an assigned
        # command would (``seed_send_count``), so a good capture does not
        # test as a dud on a receiver that wants two agreeing frames.
        row = signal
        if (getattr(signal, "send_count", None) or 1) <= 1:
            from .rf_send import seed_send_count

            row = copy.copy(signal)
            row.send_count = seed_send_count(
                getattr(signal, "rf_repeats_observed", None)
            )
        try:
            plan = plan_radio_send(
                self._hass, row, [emitter_entity_id],
                signal.alias or "This radio code",
            )
        except SendRefusedError as err:
            return {"success": False, "code": err.code, "error": str(err)}
        if not plan.attempted:
            return {"success": False, "code": "send_failed",
                    "error": f"{emitter_entity_id} is unavailable"}
        label = (
            f"Manual test send: {signal.alias}" if signal.alias
            else "Manual test send"
        )
        self.record_send_rf(signal, plan, label)
        await async_transmit(self._hass, plan)
        if not plan.landed:
            reason = plan.failures.get(emitter_entity_id, "")
            if reason == "timed out":
                return {"success": False, "code": "send_timeout",
                        "error": "Transmitter timed out"}
            return {"success": False, "code": "send_failed",
                    "error": f"Transmitter did not respond: {reason}"}
        return {
            "success": True,
            "sent": True,
            "frequency_hz": plan.on_air_hz,
            "substituted": plan.substituted,
        }

    def record_send(
        self,
        command: Any,
        source_label: str,
        emitter_entity_ids: list[str],
        decoded_fingerprint: str | None = None,
        heard_future: asyncio.Future[str | None] | None = None,
        send_count: int | None = None,
        repeat_count: int | None = None,
        air_s: float = 0.0,
        burst: tuple[int, int] | None = None,
        device_name: str | None = None,
        command_name: str | None = None,
        origin: str | None = None,
    ) -> None:
        """Log an outgoing HAIR transmission on the Mirror, send-time.

        Called by the device TX path and the catalog Test path with the
        actual Command object being transmitted. Creates or bumps the
        Mirror row immediately (a send is a fact whether or not anyone
        hears it), resets its heard_by window, registers an echo
        expectation so arriving captures attribute here instead of
        entering the Sniffer pipeline, and arms the own-beacon
        suppression so this send's emitter state flip is not mistaken
        for a foreign integration's transmission.

        ``heard_future``, when provided, resolves with the receiver
        entity_id (or None when unknown) the moment a capture claims
        this send's echo -- the fitting flow's live "heard back" fact.
        It is never resolved on silence; the caller owns the timeout.

        ``air_s`` is how long the send will occupy the air, and
        ``burst`` is ``(count, silence_us)`` when the send goes out as
        one bundled list (send spacing, GH #151). Both size the echo
        ticket: a window that closes while the burst is still radiating
        turns HAIR's own last frame into a handset press, and a ticket
        that expects one frame cannot recognise a capture of ten.

        ``device_name``, ``command_name`` and ``origin`` describe the send
        for the Candy Drawer only; the Mirror reads ``source_label``.
        """
        try:
            n = normalize_command(command)
        except Exception:  # never let audit bookkeeping break a send
            _LOGGER.exception("Mirror: failed to normalize outgoing command")
            return
        decoded_fp = decoded_fingerprint or n.decoded_fingerprint
        emitters = ", ".join(
            self._friendly_name(e) for e in emitter_entity_ids
        ) or "unknown emitter"
        label = f"{source_label} -- via {emitters}"
        now = monotonic()
        candy_seq = None
        if self._candy:
            with _candy_guard("TX"):
                candy_seq = self._candy_tx(
                    n, source_label, emitter_entity_ids,
                    device_name=device_name, command_name=command_name,
                    sends=send_count or 1, origin=origin,
                )
        sent_at = datetime.now(UTC).isoformat()
        for entity_id in emitter_entity_ids:
            self._own_send_marks[entity_id] = now
            self._last_sent_at[entity_id] = sent_at

        row_key = decoded_fp or n.sig_fp
        # How much longer than a bare frame this send keeps the air, and
        # how many echoes of it one receiver may legitimately hear.
        # send_count is Optional in this signature (callers that do not
        # care omit it), so it is never read raw.
        extra_window_s = max(0.0, float(air_s or 0.0)) + MIRROR_ECHO_MARGIN_S
        claim_budget = max(1, int(send_count or 1))
        # A bundled burst reaches a receiver as ONE long capture, so the
        # ticket carries that shape beside the single frame's. Computed
        # once here rather than per arriving capture; a failure costs
        # only the extra shape, never the send.
        burst_n: NormalizedSignal | None = None
        if burst is not None and burst[0] > 1:
            try:
                from .ir_command import RepeatedCommand

                burst_n = normalize_command(
                    RepeatedCommand(command, burst[0], burst[1])
                )
            except Exception:  # audit bookkeeping, never the send
                _LOGGER.debug(
                    "Mirror: could not shape the burst for %s", source_label
                )
                burst_n = None
        self._hass.async_create_task(
            self._mirror_upsert(
                n,
                decoded_fp=decoded_fp,
                echo_source=label,
                reset_heard=True,
                # What actually went out on the air, rather than the
                # dataclass defaults the row used to keep.
                #
                # The caller passes these explicitly because whole-frame
                # repetition is NOT a property of the Command: neither
                # build_command nor build_decoded_command accepts
                # send_count, and both transmit paths keep it as a local
                # loop bound (`for i in range(send_count)`). Reading it
                # off the Command therefore always returned the default,
                # which is the bug the first version of this shipped.
                # repeat_count IS built into the Command, so it falls
                # back to the attribute when the caller says nothing.
                send_count=send_count,
                repeat_count=(
                    repeat_count
                    if repeat_count is not None
                    else getattr(command, "repeat_count", None)
                ),
            )
        )

        expectation: dict[str, Any] = {
            "decoded_fp": decoded_fp,
            "sig_fp": n.sig_fp,
            # THE TICKET'S LOWEST TIER (owner ruling 2026-08-18, after
            # the dress rehearsal). A ticket claims on decoded identity
            # first and the S/L fingerprint second, and BOTH of those
            # are computed from what we transmitted -- which, for a code
            # that came out of a file, is not what the receiver hands
            # back. Measured on the bench: setting a pinned matrix
            # Device's dial put three frames back through the Athom, the
            # fuzzy garble guard swallowed two, and the third was heard
            # as a handset press and fired the state trigger. Twice,
            # reproducibly, naming the cell the device had just sent.
            #
            # This supersedes the receiver-tolerant-identity plan's
            # section 4.5 ("Echo matching: NO change; the garble guard
            # already handles it"). The garble guard handles a MANGLED
            # echo; a clean echo of a file-sourced code misses every
            # identity the ticket held, and only this closes it.
            "norm_fp": n.norm_fp,
            "row_key": row_key,
            # WIDENED BY THE SEND'S OWN LENGTH (send spacing, GH #151).
            # The TTL was written when every send was a frame or two and
            # the whole thing was over in a fraction of a second. A
            # bundled burst can occupy the air for well over a second,
            # so a fixed window closes partway through one and the last
            # frames come back as a stranger's press. The margin on top
            # covers the emitter queue's own lateness.
            "extra_window_s": extra_window_s,
            "expires": now + MIRROR_ECHO_TTL_S + extra_window_s,
            # The transmitted frame's S/L pattern, for the garbled-echo
            # swallow: a damaged echo misses both identity claims, but
            # its shape still resembles what we just sent. Lives a bit
            # longer than the identity claim (the beacon window clock --
            # a queued Broadlink can blast later than the echo TTL, and
            # the bench proved it).
            "sl": EventParser._pronto_sl_pattern(n.code),
            "garble_expires": (
                now + MIRROR_OWN_BEACON_WINDOW_S + extra_window_s
            ),
            # The shape of the bundled list, when there is one: the
            # whole burst arrives at a receiver as ONE long capture, so
            # the ticket has to know that shape as well as the single
            # frame's. ``(count, silence_us)``; None on the old path.
            "burst": burst,
            "burst_sl": (
                EventParser._pronto_sl_pattern(burst_n.code)
                if burst_n is not None else None
            ),
            "burst_sig_fp": burst_n.sig_fp if burst_n is not None else None,
            # How many pulses one frame is, so a claim can tell a single
            # frame's echo from one capture of the whole burst.
            "frame_entries": len(n.raw_timings),
            "cancel": None,
            "heard_future": heard_future,
            # SINGLE-USE TICKET (signpost 4, Track 3, owner-ruled
            # 2026-08-18). The receivers that have already spent this
            # expectation. Before pinning, an expectation was a
            # BLANKET: it claimed every matching capture for its whole
            # TTL. That is invisible while only HAIR transmits, and
            # wrong the moment a human can press the same button again
            # inside the window -- the second press carries the
            # just-sent identity, so it was claimed and eaten.
            #
            # One ticket per SEND: a fan-out mints one per device send,
            # so a press driving two pinned devices mints two and a
            # receiver hearing both echoes spends one each. Spent by
            # one capture PER RECEIVER, so two receivers hearing the
            # same echo each spend their own and the Mirror's heard_by
            # stays complete.
            #
            # ``expires`` remains CLEANUP, not mechanism: a ticket
            # nobody spends -- emitter aimed away, receiver in another
            # room -- must still die on the clock, or it sits armed and
            # eats a real press an hour later.
            # A BUDGET, not a single use. One send of eight frames is
            # heard as up to eight captures at one receiver, and a
            # ticket good for one of them left the other seven to be
            # read as genuine presses. The budget is the send count, so
            # a receiver can spend exactly as many claims as HAIR
            # actually put in the air and no more. Per receiver, so two
            # receivers hearing the same burst each spend their own and
            # the Mirror's heard_by stays complete.
            "claim_budget": claim_budget,
            "claims_left": {},
            # IGNORE ECHOES UNCHECKED (GH #378). A pin's relay sent with
            # its box unchecked carries its remote's receivers (or every
            # receiver, for a remote with no scope), and this ticket is
            # never claimed on them, by budget, guard or garble: the
            # user says they cannot hear the emitter, so what they hear
            # of this identity is the handset pressed again. None, for
            # every other send: any receiver may claim, as before.
            "no_claim_on": current_no_claim_on(),
            # The garbled-echo swallow's own per-receiver allowance,
            # the same size as the clean budget and spent separately.
            "garble_left": {},
            # BEACON ANCHOR (Track 3a, owner-ruled 2026-08-18 after the
            # bench runaway). A ticket is NOT live when it is minted.
            # It becomes live only when IR has actually left an
            # emitter, so nothing that arrived BEFORE the send can
            # spend it.
            #
            # This is the fix for the regression single-use caused. A
            # Samsung handset press reaches the receiver as three
            # captures about 110 ms apart (ordinary repeat frames; the
            # trigger dedup folds them into one fire). The ticket was
            # minted at the fire and was spendable immediately, so
            # frames two and three spent it while the Broadlink had not
            # yet transmitted. The real echo then found no ticket, was
            # read as a genuine press, fired, retransmitted, echoed --
            # and bred, 77 fires deep.
            "emitters": list(emitter_entity_ids),
            "armed_at": None,
            "guard_until": 0.0,
            # The Candy Drawer's TX block for this send, when one was
            # printed, so its echo can say which send it is.
            "candy_seq": candy_seq,
        }
        self._echo_expectations.append(expectation)

        def _expire() -> None:
            if expectation in self._echo_expectations:
                self._echo_expectations.remove(expectation)

        # THE TICKET LIVES AS LONG AS ITS OWN WINDOWS (GH #237 note,
        # section 6). The cleanup used to fire at a fixed 3.0 s while
        # ``expires`` and ``garble_expires`` above are widened by the
        # send's own length, so a long bundled send lost its widened
        # window at 3.0 s and its last echoes read as a stranger's
        # press. Read from the ticket itself, so the two cannot drift
        # apart again; the guard, armed at most
        # PINNED_TICKET_ARM_FALLBACK_S after minting, ends before both.
        expectation["cancel"] = self._hass.loop.call_later(
            max(
                MIRROR_ECHO_TTL_S,
                MIRROR_OWN_BEACON_WINDOW_S,
                expectation["expires"] - now,
                expectation["garble_expires"] - now,
            ),
            _expire,
        )

        def _arm_fallback() -> None:
            # An emitter that never writes state would leave this
            # ticket dead and its echo unsuppressed, which is exactly
            # how a loop starts. Arm anyway -- still strictly after the
            # send began, so pre-send frames remain unable to spend it.
            if expectation.get("armed_at") is None:
                self._arm_expectation(expectation, monotonic())

        self._hass.loop.call_later(
            PINNED_TICKET_ARM_FALLBACK_S, _arm_fallback
        )

    def _arm_expectation(self, exp: dict[str, Any], now: float) -> None:
        """Make a ticket live: IR has left, echoes may now be claimed."""
        if exp.get("armed_at") is not None:
            return
        exp["armed_at"] = now
        # The guard is measured from ARMING, not from minting, so the
        # send's own length has to be added here rather than in
        # record_send: this is the only place that knows when the IR
        # actually left. A hand-built expectation without the key gets
        # the old fixed guard (send spacing, GH #151).
        exp["guard_until"] = (
            now + PINNED_ECHO_GUARD_S + float(exp.get("extra_window_s") or 0.0)
        )

    def _arm_expectations_for(self, entity_id: str, now: float) -> None:
        """Arm every ticket waiting on this emitter's beacon."""
        for exp in self._echo_expectations:
            if exp.get("armed_at") is None and entity_id in exp.get(
                "emitters", ()
            ):
                self._arm_expectation(exp, now)

    def _friendly_name(self, entity_id: str) -> str:
        # The device name said once: an ESPHome transmitter named
        # "${friendly_name} TX" otherwise reads "KinCony AGv3 1 KinCony
        # AGv3 1 TX" in every Mirror "via" (mobile pass, 2026-10-17).
        return entity_display_name(self._hass, entity_id)

    @callback
    def _on_emitter_beacon(self, event: Any) -> None:
        """A state change on an infrared emitter is a send beacon.

        Core's ``async_send_command_internal`` is @final and writes the
        emitter's state as the send timestamp on EVERY platform send, so
        this catches transmissions from any integration -- including
        ones that call the Python helper directly and therefore never
        produce service events. HAIR's own sends are filtered by the
        own-beacon window; the Tweezer never transmits and is filtered
        by its observer marker attribute.
        """
        data = event.data
        entity_id = data.get("entity_id") or ""
        # Infrared emitters and, since RF send T1, radio transmitters:
        # core writes a radio transmitter's state on every send exactly
        # as it writes an infrared emitter's (``async_send_command_internal``).
        if entity_id.startswith("infrared."):
            beacon_class, medium = "emitter", "ir"
        elif entity_id.startswith("radio_frequency."):
            beacon_class, medium = "transmitter", MEDIUM_RF
        else:
            return
        new_state = data.get("new_state")
        old_state = data.get("old_state")
        if new_state is None or old_state is None:
            return  # startup restore / removal, not a send
        attrs = getattr(new_state, "attributes", {}) or {}
        if attrs.get("device_class") != beacon_class:
            return
        if attrs.get(TWEEZER_OBSERVER_ATTR):
            return  # the Tweezer observes; it does not transmit
        if new_state.state in (None, "unknown", "unavailable"):
            return
        # A transition FROM unavailable/unknown is the entity coming back
        # (integration reload, device reconnect, startup restore) -- the
        # state write is the restored last-send timestamp, not a new send.
        # Without this guard every Broadlink reconnect blip would mint a
        # phantom "unknown send" row (found chasing a bench artifact:
        # the integration reasserting its real state over a Dev Tools
        # override fires the same shape of not-a-send transition).
        #
        # EXCEPT FROM "unknown" FOR HAIR'S OWN SEND (echo-first-send,
        # owner-ruled 2026-10-21). An emitter's state is "unknown" until
        # its first send, and comes back "unknown" after a restart it was
        # offline for, because core restores anything but "unavailable".
        # Its next send writes unknown -> timestamp, and when HAIR made
        # that send this beacon is the only thing that arms its echo
        # ticket: returning here left the ticket unarmed, and the echo a
        # receiver handed back ~180 ms later fired the Remote's trigger
        # and its pinned send (VM999, 2026-10-21). Core restores before
        # an entity's first write, so a restore never starts from
        # "unknown"; foreign beacons still keep the old rule.
        old_value = getattr(old_state, "state", None)
        if old_value in (None, "unavailable"):
            return
        if new_state.state == old_value:
            return
        now = monotonic()
        own_mark = self._own_send_marks.get(entity_id)
        own = (
            own_mark is not None
            and now - own_mark < MIRROR_OWN_BEACON_WINDOW_S
        )
        if old_value == "unknown" and not own:
            return
        if own:
            # HAIR's own send; already recorded with full identity. This
            # beacon is also the moment IR actually left, so it is what
            # arms this send's tickets (Track 3a). Before anchoring, the
            # early return here was the whole handling and a ticket was
            # live from the instant it was minted.
            self._arm_expectations_for(entity_id, now)
            return

        # Foreign send: emitter + moment known, identity only via echo.
        pending = self._foreign_pending.get(entity_id)
        if pending is not None and pending.get("cancel") is not None:
            pending["cancel"].cancel()
        context = getattr(event, "context", None)
        caused = "automation send" if getattr(
            context, "parent_id", None
        ) else "integration send"
        record: dict[str, Any] = {
            "expires": now + MIRROR_ECHO_TTL_S,
            "label": caused,
            "echoed": False,
            "cancel": None,
            # A foreign send's echo is claimed only by a capture of its
            # own medium: an infrared beacon never takes a radio press.
            "medium": medium,
        }
        self._foreign_pending[entity_id] = record

        def _expire() -> None:
            current = self._foreign_pending.get(entity_id)
            if current is not record:
                return
            self._foreign_pending.pop(entity_id, None)
            if not record["echoed"]:
                # Sent, never heard, identity unknown: still audited.
                self._hass.async_create_task(
                    self._mirror_upsert_unknown(
                        entity_id, record["label"], medium=record["medium"]
                    )
                )

        record["cancel"] = self._hass.loop.call_later(
            MIRROR_ECHO_TTL_S, _expire
        )

    async def _match_echo(
        self, n: NormalizedSignal, receiver_entity_id: str | None
    ) -> EchoVerdict | None:
        """Claim an arriving capture as an echo of a known send.

        HAIR's precise identity expectations claim first; foreign
        beacon windows second. A claimed capture is routed to the
        Mirror (heard_by enrichment) and never enters the trigger /
        catalog pipeline. Returns the verdict when claimed (always
        truthy), None otherwise.
        """
        now = monotonic()
        guard_hit: dict[str, Any] | None = None
        for exp in list(self._echo_expectations):
            if now > exp["expires"]:
                continue
            # PRE-SEND (Track 3a). A ticket that no beacon has armed
            # covers a send whose IR has not left yet, so this capture
            # cannot be its echo -- it is the handset still talking.
            # Skipping here is what stops a press's own repeat frames
            # from spending the echo's ticket.
            if exp.get("armed_at") is None:
                continue
            # Not on a receiver its pin said cannot hear the emitter
            # (GH #378). Before the identity test, so neither the budget
            # nor the guard below ever sees this ticket for it.
            if not may_claim(exp.get("no_claim_on"), receiver_entity_id):
                continue
            # A ticket claims only captures of its own medium. For radio
            # the identity below reduces to the exact fingerprint: radio
            # has no decoded or receiver-tolerant tier and its tickets
            # carry no burst shape, and the garble swallow further down
            # never runs on a radio capture (it has no Pronto pattern).
            # That is the plan's rule (5.10): "socket 1 on" and "socket 1
            # off" differ in four of 24 symbols, and a person's "off"
            # pressed just after HAIR's "on" must stay a press.
            if (exp.get("medium") or "ir") != n.medium:
                continue
            matched = (
                (
                    exp["decoded_fp"] is not None
                    and n.decoded_fingerprint == exp["decoded_fp"]
                )
                or n.sig_fp == exp["sig_fp"]
                # The tolerant fallback, last and only for a capture
                # nothing could decode: a frame that decoded and did not
                # match the ticket's decoded identity is a different
                # code, whatever shape it shares with ours.
                or (
                    n.decoded_fingerprint is None
                    and n.norm_fp is not None
                    and n.norm_fp == exp.get("norm_fp")
                )
            )
            # THE BURST SHAPE (send spacing, GH #151). A bundled send is
            # one long transmission, and a receiver that hears the whole
            # thing hands back one capture of the whole thing. Usually
            # that still carries the frame's identity, because a Pronto
            # identity stops at the end-of-signal gap and the first gap
            # in a burst IS the spacing -- but a spacing short enough to
            # fall under that threshold runs the frames together into
            # one longer identity, and only the burst's own fingerprint
            # recognises that.
            if not matched and n.sig_fp == exp.get("burst_sig_fp"):
                matched = True
            if not matched:
                continue
            # HOW MUCH OF THE BURST THIS CAPTURE IS, in frames. A
            # receiver merges what arrives inside its own idle window,
            # and at a short spacing that is rarely all or nothing: the
            # bench delivered a four-send burst as one frame, then two
            # merged, then one, then a truncated fragment. Reading the
            # merge as "the whole burst" spent all four claims on the
            # second capture and left the last two unprotected, which is
            # the defect QA found on VM999 (2026-09-12). So the capture
            # pays for what it actually carries, in units of the single
            # frame's pulse count, and a capture at or above the burst's
            # own length still pays for everything.
            frames_heard = 1
            if exp.get("burst") is not None:
                # Seam-aware, because a merge of k frames is k blocks
                # AND k-1 silences: k * (frame + 1) - 1 pulses. Dividing
                # by the bare frame length would round a three-frame
                # merge of a short code up to four.
                frame_entries = max(1, int(exp.get("frame_entries") or 1))
                frames_heard = max(
                    1,
                    round((len(n.raw_timings) + 1) / (frame_entries + 1)),
                )
            # Remember the first armed, identity-matching ticket still
            # inside its guard window, in case every ticket turns out
            # to be spent for this receiver.
            if guard_hit is None and now < exp.get("guard_until", 0.0):
                guard_hit = exp
            # A BUDGET, per receiver (Track 3, widened for GH #151). A
            # receiver may claim this ticket as many times as HAIR put
            # frames in the air, and no more; once its budget is spent
            # the loop falls through to any other live ticket, which is
            # what lets a fan-out's second device send claim this
            # receiver's second echo.
            #
            # setdefault, not direct access: record_send is the only
            # production creator and always sets the keys, but the
            # Mirror suite hand-builds expectations to exercise this
            # loop, and an echo guard is the wrong place to be brittle
            # about the shape of its own input. A hand-built ticket
            # gets a budget of 1, which is exactly what it used to have.
            claims = exp.setdefault("claims_left", {})
            budget = max(1, int(exp.get("claim_budget") or 1))
            left = claims.setdefault(receiver_entity_id, budget)
            if left <= 0:
                continue
            claims[receiver_entity_id] = left - min(left, frames_heard)
            self._resolve_heard(exp, receiver_entity_id)
            await self._mirror_mark_heard(exp["row_key"], receiver_entity_id)
            return EchoVerdict(candy_feed.ECHO_SEND, exp)

        if guard_hit is not None:
            # POST-SEND IDENTITY GUARD (Track 3a, the safety floor).
            # Every ticket for this identity is spent for this receiver,
            # but we transmitted it moments ago, so this is our own
            # voice coming back and must not reach the triggers. The
            # ticket does the precise per-receiver bookkeeping; this
            # catches whatever the bookkeeping got wrong. It does NOT
            # consume: it is a window, not a budget.
            _LOGGER.debug(
                "Post-send guard suppressed a capture of %s from %s",
                guard_hit["row_key"],
                receiver_entity_id or "<unknown receiver>",
            )
            await self._mirror_mark_heard(
                guard_hit["row_key"], receiver_entity_id
            )
            return EchoVerdict(candy_feed.ECHO_GUARD, guard_hit)
        for entity_id, pending in list(self._foreign_pending.items()):
            if now > pending["expires"]:
                continue
            if (pending.get("medium") or "ir") != n.medium:
                continue
            # One identity-minting claim per beacon. Without this, a
            # pending window kept eating every capture for its full TTL,
            # one Mirror row each -- and a send whose echo arrives as
            # several mangled fragments minted a junk row per fragment
            # (bench find, v0.6.6). The first arrival is the send's
            # identity; later fragments fall through to the Sniffer as
            # ordinary capture noise, exactly as they did pre-Mirror.
            pending["echoed"] = True
            if pending.get("cancel") is not None:
                pending["cancel"].cancel()
            self._foreign_pending.pop(entity_id, None)
            label = (
                f"{pending['label']} -- via {self._friendly_name(entity_id)}"
            )
            await self._mirror_upsert(
                n,
                decoded_fp=n.decoded_fingerprint,
                echo_source=label,
                reset_heard=True,
                heard=receiver_entity_id,
            )
            return EchoVerdict(
                candy_feed.ECHO_FOREIGN, via=self._friendly_name(entity_id)
            )

        # Last resort: the garbled-echo swallow (owner design, shampoo).
        # HAIR's own send coming back damaged -- merged tail, truncated
        # head, shard -- misses both identity claims above and used to
        # mint a junk Sniffer row per mangle (bench: dual-emitter and
        # RC-5 replay cases). If the capture is UNDECODABLE and its S/L
        # shape fuzzy-matches something we transmitted inside the window,
        # it is our own voice bouncing back: mark the send heard (a
        # mangled echo still proves the LED fired) and swallow it.
        # Captures that decode cleanly NEVER land here -- a clean decode
        # with a non-matching fingerprint is a real, different signal,
        # so pressing candles-off right after testing candles-on is safe.
        # Residual, accepted: an undecodable FOREIGN press that both
        # lands in the ~3s window and resembles our transmission is
        # swallowed too; it reappears on the next press.
        if n.decoded_fingerprint is None:
            cap_sl = EventParser._pronto_sl_pattern(n.code)
            if cap_sl:
                for exp in list(self._echo_expectations):
                    exp_sl = exp.get("sl")
                    if not exp_sl or now > exp["garble_expires"]:
                        continue
                    # Pre-send tickets cannot be swallowed against
                    # either (Track 3a): the same reasoning as the
                    # clean-claim loop above.
                    if exp.get("armed_at") is None:
                        continue
                    # Nor on a receiver its pin said cannot hear the
                    # emitter (GH #378).
                    if not may_claim(
                        exp.get("no_claim_on"), receiver_entity_id
                    ):
                        continue
                    # ITS OWN ALLOWANCE, not the clean budget (QA on
                    # VM999, 2026-09-12). A garbled echo and a clean one
                    # are both this send coming back, but they are not
                    # interchangeable: the frames a receiver merged are
                    # counted against the clean budget, and a truncated
                    # fragment of the same burst arrives AFTER that
                    # budget is gone. Sharing one counter meant the
                    # fragment fell through to the Sniffer and minted a
                    # junk row, which is exactly what the swallow
                    # exists to prevent. Same size, same per-receiver
                    # shape, bounded by the same garble window.
                    garble = exp.setdefault("garble_left", {})
                    budget = max(1, int(exp.get("claim_budget") or 1))
                    left = garble.setdefault(receiver_entity_id, budget)
                    if left <= 0:
                        continue
                    # Tried against the burst shape too, and the LONGER
                    # shape is the haystack: the ratio normalizes by the
                    # needle, so a frame-sized capture measured against a
                    # burst-sized transmission is the way round that
                    # scores a mangled frame of a burst correctly.
                    ratio = _sl_fuzzy_substring_ratio(cap_sl, exp_sl)
                    burst_sl = exp.get("burst_sl")
                    burst_ratio = (
                        _sl_fuzzy_substring_ratio(cap_sl, burst_sl)
                        if burst_sl and len(burst_sl) >= len(cap_sl)
                        else 1.0
                    )
                    ratio = min(ratio, burst_ratio)
                    if ratio <= ECHO_GARBLE_SIMILARITY:
                        _LOGGER.debug(
                            "Mirror: swallowed garbled echo (ratio %.2f)"
                            " for send %s",
                            ratio,
                            exp["row_key"],
                        )
                        garble[receiver_entity_id] = left - 1
                        self._resolve_heard(exp, receiver_entity_id)
                        await self._mirror_mark_heard(
                            exp["row_key"], receiver_entity_id
                        )
                        return EchoVerdict(candy_feed.ECHO_GARBLED, exp)
        return None

    @staticmethod
    def _resolve_heard(
        exp: dict[str, Any], receiver_entity_id: str | None
    ) -> None:
        """Resolve a send's ``heard_future``, if it carries a live one."""
        fut = exp.get("heard_future")
        if fut is not None and not fut.done():
            fut.set_result(receiver_entity_id)

    async def _mirror_device(self) -> UnknownDevice:
        device = self._signal_store.get_device_by_fingerprint(MIRROR_DEVICE_FP)
        if device is None:
            device = UnknownDevice(
                fingerprint=MIRROR_DEVICE_FP,
                protocol=None,
                device_address=None,
                label=MIRROR_DEVICE_LABEL,
                source="echo",
            )
            self._signal_store.add_device(device)
        return device

    async def _mirror_upsert(
        self,
        n: NormalizedSignal,
        decoded_fp: str | None,
        echo_source: str,
        reset_heard: bool,
        heard: str | None = None,
        send_count: int | None = None,
        repeat_count: int | None = None,
        rf_fields: Any = None,
    ) -> None:
        """Create or bump a Mirror row keyed by the send's identity.

        ``send_count`` / ``repeat_count`` are the TX knobs the outgoing
        Command actually used. They follow last-send semantics, matching
        every other field this method rewrites on a bump (echo_source,
        last_seen, heard_by): a Mirror row is a log of transmissions, so
        it reports the most recent one. Both default to None, which
        leaves the stored values untouched -- the echo-heard path calls
        this with no knobs and must not clear them.
        """
        now_iso = datetime.now(UTC).isoformat()
        async with self._lock:
            device = await self._mirror_device()
            signal = device.get_signal(
                n.sig_fp, n.byte_hash, decoded_fp
            )
            if signal is None:
                signal = UnknownSignal(
                    fingerprint=n.sig_fp,
                    byte_hash=n.byte_hash,
                    decoded_protocol=n.decoded_protocol,
                    decoded_address=n.decoded_address,
                    decoded_command=n.decoded_command,
                    decoded_fingerprint=decoded_fp,
                    decoded_extras=(
                        dict(n.decoded_extras) if n.decoded_extras else None
                    ),
                    decode_covers=n.decode_covers,
                    protocol=n.protocol,
                    code=n.code,
                    raw_timings=list(n.raw_timings),
                    frequency=n.frequency,
                    source="echo",
                    heard_by=[],
                )
                device.signals.insert(0, signal)
            # A radio send or echo carries its medium and, for HAIR's own
            # sends, the on-air carrier and frame fields (doors section 6).
            if n.rf is not None:
                signal.medium = MEDIUM_RF
            if rf_fields is not None:
                copy_rf_fields(rf_fields, signal)
            elif n.rf is not None and n.rf_frequency_hz and not getattr(
                signal, "rf_frequency_hz", None
            ):
                # A foreign radio send heard back: the carrier the
                # receiver heard it at, so the Mirror's band cell is set.
                signal.rf_frequency_hz = n.rf_frequency_hz
            signal.hit_count += 1
            signal.last_seen = now_iso
            signal.echo_source = echo_source
            if send_count is not None:
                signal.send_count = max(1, int(send_count))
            if repeat_count is not None:
                signal.repeat_count = max(
                    0, min(int(repeat_count), MAX_DITTO_COUNT)
                )
            if reset_heard:
                signal.heard_by = []
            if heard and heard not in (signal.heard_by or []):
                signal.heard_by = [*(signal.heard_by or []), heard]
            device.hit_count += 1
            device.last_seen = now_iso
            summary = self._mirror_summary(device, signal)
        self._signal_store.schedule_save()
        self._hass.bus.async_fire(EVENT_SIGNAL_DETECTED, summary)
        self._notify_subscribers(summary)

    async def _mirror_mark_heard(
        self, row_key: str, receiver_entity_id: str | None
    ) -> None:
        """Append a receiver to the expected send's heard_by list."""
        if receiver_entity_id is None:
            receiver_entity_id = "legacy receiver"
        async with self._lock:
            device = self._signal_store.get_device_by_fingerprint(
                MIRROR_DEVICE_FP
            )
            if device is None:
                return
            signal = None
            for candidate in device.signals:
                if (
                    candidate.decoded_fingerprint == row_key
                    or candidate.fingerprint == row_key
                ):
                    signal = candidate
                    break
            if signal is None:
                return
            if receiver_entity_id not in (signal.heard_by or []):
                signal.heard_by = [
                    *(signal.heard_by or []),
                    receiver_entity_id,
                ]
            summary = self._mirror_summary(device, signal)
        self._signal_store.schedule_save()
        self._hass.bus.async_fire(EVENT_SIGNAL_DETECTED, summary)
        self._notify_subscribers(summary)

    async def _mirror_upsert_unknown(
        self, emitter_entity_id: str, label: str, medium: str = "ir"
    ) -> None:
        """A foreign send no receiver heard: audited, identity unknown."""
        now_iso = datetime.now(UTC).isoformat()
        sig_fp = f"{MIRROR_UNKNOWN_SEND_FP_PREFIX}{emitter_entity_id}"
        friendly = self._friendly_name(emitter_entity_id)
        async with self._lock:
            device = await self._mirror_device()
            signal = device.get_signal(sig_fp)
            if signal is None:
                # No alias: the frontend recognizes these rows by their
                # fingerprint prefix and titles them itself ("Unknown IR
                # signal sent" + the place-a-receiver hint). The old
                # backend-stamped alias "Unknown send" defeated that
                # detection -- the title chain honors alias first, so the
                # row kept rendering the pre-hint way (bench catch,
                # shampoo: served bundle was current, row still looked
                # old). Rows persisted with the legacy alias are mapped
                # by the frontend.
                signal = UnknownSignal(
                    fingerprint=sig_fp,
                    source="echo",
                    heard_by=[],
                )
                if medium == MEDIUM_RF:
                    signal.medium = MEDIUM_RF
                device.signals.insert(0, signal)
            signal.hit_count += 1
            signal.last_seen = now_iso
            signal.echo_source = f"{label} -- via {friendly}"
            signal.heard_by = []
            device.hit_count += 1
            device.last_seen = now_iso
            summary = self._mirror_summary(device, signal)
        self._signal_store.schedule_save()
        self._hass.bus.async_fire(EVENT_SIGNAL_DETECTED, summary)
        self._notify_subscribers(summary)

    def _mirror_summary(
        self, device: UnknownDevice, signal: UnknownSignal
    ) -> dict[str, Any]:
        return {
            "device_id": device.id,
            "device_fingerprint": device.fingerprint,
            "signal_id": signal.id,
            "signal_fingerprint": signal.fingerprint,
            "protocol": signal.protocol,
            "code": signal.code,
            "hit_count": signal.hit_count,
            "device_hit_count": device.hit_count,
        }

    def _notify_subscribers(self, summary: dict[str, Any]) -> None:
        for subscriber in self._subscribers:
            try:
                subscriber(summary)
            except Exception:
                _LOGGER.exception("Error notifying signal subscriber")

    # -----------------------------------------------------------------
    # Event handler
    # -----------------------------------------------------------------

    async def _on_ir_event(self, event: Event) -> None:
        """Handle an incoming IR event from the HA bus (legacy path).

        Parses the ESPHome event dict and delegates to the shared
        processing pipeline. Also records the source device_id so the
        Receivers UI can surface ``RX-BRIDGE`` only for devices that
        actually still have ``on_pronto:`` configured -- the only way to
        detect bridge presence is to observe events from it.
        """
        # Drop events forged through the HA API. ESPHome-originated bus
        # events carry no user context; a non-None ``user_id`` means an
        # authenticated user (admin or not) fired this event via the
        # WS/REST API. Since processing runs trigger matching before any
        # filtering, an unguarded handler lets a non-admin user fire HAIR
        # event entities (and any automations bound to them). Reject such
        # events before they touch bridge tracking or the pipeline.
        if event.context.user_id is not None:
            return

        event_data = event.data or {}

        # Track this device as having an active bridge (regardless of
        # whether the signal passes downstream filters).
        device_id = event_data.get("device_id")
        if isinstance(device_id, str) and device_id:
            if (
                device_id not in self._bridge_active_device_ids
                and not self._receiver_subs
            ):
                _LOGGER.warning(
                    "ESPHome device %s is emitting legacy on_pronto bus "
                    "events, but no native receiver entity is subscribed, "
                    "so its signals are NOT being processed. On HA 2026.6+ "
                    "update the device's ESPHome YAML/firmware to the "
                    "native receiver platform (see HAIR's esphome/ "
                    "examples)",
                    device_id,
                )
            self._bridge_active_device_ids.add(device_id)

        # Filter out repeat frames (no command data).
        # TODO(v0.6.0): ditto observation (v0.5.5) is native-only. If a
        # legacy-bridge user requests it, the same anchor / counter / max-merge
        # pattern from _on_received_signal applies here -- attribute the NEC
        # repeat instead of dropping it. Held until the legacy bridge phase-out
        # decision lands.
        arrived_at = time.time()
        if EventParser.is_nec_repeat(event_data) or EventParser.is_pronto_repeat(
            event_data
        ):
            if self._candy:
                with _candy_guard("ditto"):
                    self._candy_emit(candy_feed.ditto_event(
                        ts=arrived_at,
                        entity_id=None,
                        name=LEGACY_ESPHOME_IR_EVENT,
                        verdict=self._candy_ditto_verdict("__legacy__"),
                        raw=event_data.get("raw") or event_data.get("raw_timings"),
                        carrier_hz=event_data.get("frequency"),
                        pronto=(
                            event_data.get("code")
                            if str(event_data.get("protocol") or "").upper() == "PRONTO"
                            else None
                        ),
                    ))
            return
        parsed = EventParser.parse(event_data)
        if parsed is None:
            return

        # Legacy captures cannot reliably map to an infrared.* receiver entity,
        # so scoped triggers will not match them; unscoped triggers still fire.
        await self._process_parsed_signal(
            parsed, receiver_entity_id=None, arrived_at=arrived_at
        )

    async def _observe_dyson_press(self, n: Any) -> None:
        """Set a device's Dyson counter to the one a receiver just heard.

        ``dyson_counter.observe_heard_press`` has the rule; this only
        feeds it a human press (the caller is past the echo claim) and
        saves when a device moved.
        """
        from .dyson_counter import (
            is_dyson,
            last_frame_counter,
            observe_heard_press,
        )

        if not is_dyson(n.decoded_protocol) or n.decoded_address is None:
            return
        if n.decode_covers is False:
            return
        counter = last_frame_counter(n.raw_timings)
        if counter is None:
            return
        try:
            devices = self._hair_store.get_all_devices()
        except Exception:  # a store that cannot list devices moves nothing
            return
        moved = observe_heard_press(devices, int(n.decoded_address), counter)
        if moved is None:
            return
        self._hair_store.update_device(moved)
        await self._hair_store.async_save()

    async def _process_parsed_signal(
        self,
        parsed: Any,
        receiver_entity_id: str | None = None,
        arrived_at: float | None = None,
        *,
        n: NormalizedSignal | None = None,
    ) -> None:
        """Shared signal processing pipeline for both native and legacy paths.

        ``n`` is the capture already normalized, when the receiver
        callback has done it to answer Home Assistant; it is not done twice.

        Steps:
        1. Compute fingerprints
        2. Echo claim (the Mirror, v0.6.6): a capture matching a known
           send's expectation or a foreign beacon window is the house
           hearing itself -- routed to the Mirror, never to triggers or
           the catalog.
        3. Check triggers
        4. Check dismiss list
        5. Rate limit check
        6. Repeat suppression check
        7-9. Find/create device + signal (under lock)
        10. Schedule save
        11. Fire HA event
        12. Notify subscribers
        """
        # Per-receiver key for ditto attribution + repeat suppression (v0.5.7).
        rid_key = receiver_entity_id or "__legacy__"

        # Step 1: Compute fingerprints + byte-hash + protocol decode. This
        # pure normalization lives in the module-level normalize() so the
        # Plucker can reuse it without the route/store/push half below.
        # Rebound to locals to keep the downstream pipeline verbatim.
        if n is None:
            n = normalize(
                parsed, self._learned_rules() if is_rf(parsed) else None,
            )
        sig_fp = n.sig_fp
        device_address = n.device_address
        dev_fp = n.dev_fp
        byte_hash = n.byte_hash
        decoded_protocol = n.decoded_protocol
        decoded_address = n.decoded_address
        decoded_command = n.decoded_command
        decoded_fingerprint = n.decoded_fingerprint
        decoded_extras = n.decoded_extras

        # Step 2: Echo claim (v0.6.6). BEFORE triggers, so the house's
        # own transmissions never fire them (the feedback-loop class) and
        # never pollute the human-press catalog. Claimed captures enrich
        # the Mirror's heard_by instead.
        # Radio too, since RF send T1: a capture of HAIR's own radio
        # send is claimed here, before triggers, the Sniffer and the
        # receiver-heard event, exactly as an infrared echo is. Tickets
        # and beacon windows are per medium, so neither kind of send can
        # swallow a press of the other kind.
        echo = await self._match_echo(n, receiver_entity_id)
        if self._candy:
            # The Candy Drawer prints every frame here, echo or not:
            # after the echo verdict exists, before the dismiss list,
            # the rate limit and repeat suppression can hide anything.
            # Both infrared receiver paths pass this point, and so does
            # every radio press that passed the vote.
            with _candy_guard("RX"):
                self._candy_rx(
                    n, parsed, receiver_entity_id, arrived_at, echo, rid_key
                )
        if echo:
            self._ditto_anchor.pop(rid_key, None)
            return

        # Step 2b: a Dyson handset press moves its device's rolling
        # counter (GH #33), so HAIR's next send to that fan uses the
        # value after the one the fan just accepted. Behind the echo
        # gate, so HAIR hearing its own send never moves it; ahead of
        # the triggers, so a send a trigger starts already sees it.
        await self._observe_dyson_press(n)

        # Step 2d: press cue (GH #237). Asked once per capture, after the
        # echo check so HAIR's own sends never count, and only for a
        # decode that covers the capture. A cue says "new press" or
        # nothing; nothing leaves the repeat windows below as they were.
        press_cue: PressCue | None = None
        if decoded_fingerprint and n.decode_covers is not False:
            press_cue = self._press_cues.observe(
                rid_key, decoded_protocol, decoded_fingerprint, decoded_extras
            )
        if press_cue is not None:
            _LOGGER.debug(
                "Press cue: %s on %s is a new press (rule %s, %.0f ms after "
                "the last frame)",
                decoded_fingerprint,
                receiver_entity_id or "<no receiver>",
                press_cue.rule,
                press_cue.gap_s * 1000,
            )

        # Step 2e: a radio press fills the triggers and commands of its
        # code that have no frame (radio trigger fix). Behind the echo
        # gate, so HAIR's own send never stands in for a press; ahead of
        # the triggers, and it fires nothing itself.
        if n.rf is not None:
            self._fill_waiting_radio(parsed, sig_fp, byte_hash)

        # Step 3: Check triggers. Threads the capturing receiver so scoped
        # triggers can match and the payload carries receiver + area
        # (v0.5.7).
        fired: list[str] = []
        if self._trigger_manager is not None and getattr(
            parsed, "rf_baseline", False
        ) is not True:
            # Not a paired remote's new channel at its first press: that
            # one is filed as the channel's baseline and fires nothing.
            fired = self._trigger_manager.on_signal_captured(
                sig_fp, parsed.protocol, parsed.code, dev_fp,
                receiver_entity_id, byte_hash, decoded_fingerprint,
                n.norm_fp,
                # A decode explaining only part of this capture is not
                # its identity (owner ruling 2026-09-29).
                n.decode_covers,
                press_cue=press_cue,
                hold_sample=self._hold_sample(parsed, n, arrived_at),
            )
        if fired:
            self._note_heard(receiver_entity_id)

        # Step 3b: the lattice (signpost 4, Track M). A matrix Remote
        # hears its own states here, beside the trigger match and
        # behind the same echo gate above -- the house's own
        # transmissions must never read as a handset press, whether
        # they would land on a trigger or on a cell. Not a trigger
        # lookup: see matrix_listener's module docstring.
        if self._matrix_listener is not None and n.rf is None:
            await self._matrix_listener.on_signal_captured(
                sig_fp, byte_hash, decoded_fingerprint, receiver_entity_id,
                n.norm_fp,
                # A decode explaining only part of this capture is not
                # its identity, and the lattice has to know that before
                # it trusts the decoded tier (owner bench 2026-09-25).
                n.decode_covers,
                # The train as received, on every receiver path: the
                # normalized tier asks the heard cell's own map what it
                # says (2026-10-08).
                n.raw_timings,
            )

        # The v0.4.0 known-command suppression is GONE (v0.6.6, "heard
        # means shown"): a human pressing an assigned button is Sniffer
        # activity like any other press -- the row flashes, counts, and
        # persists forever. Deleted rows resurrect on re-hearing; DISMISS
        # is the one and only hiding tool. The echo claim above now covers
        # the only thing the suppression was ever really for: keeping the
        # house's own transmissions out of the human-press feed.

        # Step 3.5: Sticky filing (0.10.2). A signal the catalog has
        # already seen stays on the row it already has, in the group that
        # row already sits in. The key computed in step 1 only decides
        # where a signal NOBODY has heard before gets filed, so no
        # existing row, group, name or promotion is ever moved by a
        # press. Three dict lookups against the store's index, so this
        # costs the same on a 20-row catalog and a 20,000-row one; see
        # SignalStore.find_filed_signal.
        filed = self._signal_store.find_filed_signal(
            SignalIdentity(decoded_fingerprint, byte_hash, sig_fp)
        )
        filed_device: UnknownDevice | None = None
        filed_signal: UnknownSignal | None = None
        if filed is not None:
            filed_device, filed_signal = filed
            # Everything downstream reads dev_fp: the dismiss gate, the
            # event payload, the ditto anchor. Point them at the group
            # this capture is actually going to.
            dev_fp = filed_device.fingerprint
        elif n.rf is not None and is_learned(decoded_fingerprint):
            # A recognized button whose row is gone: a new row on the card
            # that holds its rule, wherever its kind's card is.
            holder = self._signal_store.card_of_rule(decoded_fingerprint)
            if holder is not None:
                dev_fp = holder.fingerprint
        elif n.rf is not None and dev_fp:
            # A new code of a kind HAIR already has a card for joins that
            # card, though its unit reads a little off the card's (a
            # dismissed card too, so a dismissed kind stays dismissed).
            # With no card of its kind yet, it joins the one radio card
            # whose codes are of its kind: a remote filed by pulse count
            # before cards were keyed by kind keeps one card.
            from .rf_format import PREFIX, nearest_card

            if dev_fp.startswith(PREFIX):
                cards = self._signal_store.card_keys()
                dev_fp = nearest_card(dev_fp, cards)
                if dev_fp not in cards:
                    dev_fp = (
                        self._signal_store.card_of_kind(dev_fp, unread_kind) or dev_fp
                    )

        # Step 3.6: the software Listen window (always-on radio
        # receivers). The trigger check above has already run, so a
        # press on a known button fires whether or not anyone is
        # listening, and a row the catalog already has goes on to count
        # below. Only a code nobody has heard before needs the window:
        # with it closed, the code is dropped and counted, never stored.
        software = n.rf is not None and self.rf_always_on.attached(
            receiver_entity_id or ""
        )
        if software and (filed is not None or fired):
            self.rf_always_on.count(receiver_entity_id, "matched")
        # A radio body too short to be a remote's never becomes a row: a
        # repeating scrap of receiver noise can pass the frame vote.
        if (
            filed is None
            and n.rf is not None
            and n.rf.body_edges < RF_MIN_BODY_EDGES
        ):
            if software:
                self.rf_always_on.count(receiver_entity_id, "noise")
            return
        if (
            software
            and filed is None
            and not self.rf_always_on.window_open(receiver_entity_id or "")
            and not self._rolling_card_kept(decoded_fingerprint, dev_fp)
            and not self._suspected_card_kept(dev_fp)
        ):
            self.rf_always_on.count(receiver_entity_id, "new_window_closed")
            return

        # Step 4: Check dismiss list.
        if self._signal_store.is_dismissed(dev_fp):
            # Signal is from a dismissed remote and gets dropped from the
            # live feed. Before the early-return, push a lightweight bus
            # event so the Sniffer's "Show Dismissed" button can glow and
            # surface a dot indicator. Payload is fingerprint-only -- we
            # deliberately do NOT include the signal code, raw timings, or
            # any storage-bound metadata because the signal itself is not
            # being stored. Rate-limited per-fingerprint via the dedicated
            # ``_dismiss_push_buckets`` so a held-down button does not flood
            # the WS channel.
            # A dismissed remote is hidden, not disconnected: a row it
            # already has goes on counting where it is until the group is
            # deleted (0.10.2). Nothing new is minted here and nothing
            # reaches the live feed, so dismiss still means dismiss.
            if filed_signal is not None and filed_device is not None:
                self._note_heard(receiver_entity_id)
                stamp = datetime.now(UTC).isoformat()
                async with self._lock:
                    new_press = self._new_press(filed_signal, receiver_entity_id)
                    if new_press:
                        filed_signal.hit_count += 1
                    filed_signal.last_seen = stamp
                    self._stamp_heard_by(filed_signal, receiver_entity_id)
                    if new_press:
                        filed_device.hit_count += 1
                    filed_device.last_seen = stamp
                self._signal_store.schedule_save()
            if self._check_dismiss_push_rate(dev_fp):
                self._hass.bus.async_fire(
                    EVENT_DISMISS_ACTIVITY,
                    {"device_fingerprint": dev_fp},
                )
            self._ditto_anchor.pop(rid_key, None)  # invalidate this receiver's sentinel
            return

        # Step 5: Rate limit.
        if not self._check_rate_limit(sig_fp):
            self._ditto_anchor.pop(rid_key, None)  # invalidate this receiver's sentinel
            return

        # Step 6: Repeat suppression (per receiver, so cross-receiver captures
        # of the same press are not dropped as storage-path repeats).
        if not self._check_repeat(
            sig_fp, receiver_entity_id, byte_hash, decoded_fingerprint,
            press_cue=press_cue,
        ):
            self._ditto_anchor.pop(rid_key, None)  # invalidate this receiver's sentinel
            return

        # Steps 7-9: Find/create device and signal (locked).
        now_iso = datetime.now(UTC).isoformat()
        async with self._lock:
            # The row the sticky lookup found wins; the computed key is
            # only consulted for a signal that is genuinely new here.
            device = filed_device
            if device is None:
                device = self._signal_store.get_device_by_fingerprint(dev_fp)
            if device is None:
                device = UnknownDevice(
                    fingerprint=dev_fp,
                    protocol=parsed.protocol,
                    device_address=device_address,
                    label=next_remote_label(self._signal_store.get_all_devices()),
                    first_seen=now_iso,
                    last_seen=now_iso,
                    hit_count=0,
                )
                if n.rf is not None:
                    device.medium = MEDIUM_RF
                    device.rf_header_shape = n.rf.header_shape
                    device.rolling_state = "none"
                self._signal_store.add_device(device)

            signal = filed_signal
            minted = False
            if signal is None:
                # Second line of defence: a row on this very device that
                # the index has not caught up with still wins over
                # minting a duplicate beside it.
                signal = device.get_signal(
                    sig_fp, byte_hash, decoded_fingerprint
                )
            if signal is None:
                signal = UnknownSignal(
                    fingerprint=sig_fp,
                    byte_hash=byte_hash,
                    decoded_protocol=decoded_protocol,
                    decoded_address=decoded_address,
                    decoded_command=decoded_command,
                    decoded_fingerprint=decoded_fingerprint,
                    decoded_extras=(
                        dict(decoded_extras) if decoded_extras else None
                    ),
                    protocol=parsed.protocol,
                    code=parsed.code,
                    raw_timings=list(parsed.raw_timings) if parsed.raw_timings else [],
                    frequency=parsed.frequency,
                    first_seen=now_iso,
                    last_seen=now_iso,
                    hit_count=0,
                )
                copy_rf_fields(parsed, signal)
                # New signal goes on top of the remote's list so the
                # just-pressed button surfaces; existing signals keep
                # their position (only hit_count updates below).
                device.signals.insert(0, signal)
                minted = True
                if software:
                    self.rf_always_on.count(receiver_entity_id, "minted")
            elif n.rf is not None:
                upgrade_rf_fields(signal, parsed)
            self._signal_store.index_signal(device, signal)

            new_press = self._new_press(signal, receiver_entity_id)
            if new_press:
                signal.hit_count += 1
            signal.last_seen = now_iso
            self._stamp_heard_by(signal, receiver_entity_id)
            # A card whose every press is a new code: each new code is a
            # press of the card, once however many receivers heard it.
            card_press = new_press
            if n.rf is not None and every_press_card(device, signal):
                again = self._pressed_again(signal, minted, new_press)
                if minted and self._signal_store.known_to_change(device.fingerprint):
                    # A kind with a recognized remote sends a new code on
                    # every press: its card is marked from its first code.
                    device.rolling_state = ROLLING_SUSPECTED
                card_press = self._every_press_run(
                    device, minted, again, receiver_entity_id
                )
                if minted and card_press:
                    # Recognize Remote only watches: one press of the card.
                    try:
                        self.recognize.on_press(device, signal)
                    except Exception:  # a session must never cost a capture
                        _LOGGER.exception("Recognize Remote: a press failed")
                if not minted:
                    card_press = new_press
            if card_press:
                device.hit_count += 1
            device.last_seen = now_iso

            # Evict if over buffer.
            if self._signal_store.device_count > 500:
                self._signal_store.evict()
                self._forget_gone_cards()

            # Signal caps (GH #72): bound per-device and total signal
            # counts so a noisy receiver cannot grow the store without
            # limit. The just-stored signal is spared -- when every
            # other row on the device is aliased it would otherwise be
            # the first eviction candidate.
            self._signal_store.enforce_signal_caps(
                device, receiver_entity_id, spare=signal
            )
            # A card whose every press is different keeps only its newest
            # rows: they are never sent, and each press brings another.
            if device.rolling_state == ROLLING_SUSPECTED:
                self._signal_store.trim_suspected(device, spare=signal)

        # Capture observation (v0.5.5): confirm the ditto anchor by writing in
        # the persisted signal_id. The timestamp and dev_fp came from the sync
        # entry point and are still correct. If the sentinel was already
        # invalidated (an early return, or a racing main frame), do not
        # resurrect it -- the next press starts a fresh anchor.
        anchor = self._ditto_anchor.get(rid_key)
        if anchor is not None:
            _, t_anchor, dev_fp_anchor = anchor
            self._ditto_anchor[rid_key] = (signal.id, t_anchor, dev_fp_anchor)

        # Step 10: Schedule save.
        self._signal_store.schedule_save()
        self._note_heard(receiver_entity_id)

        # A code HAIR took from an always-on receiver moves its software
        # window: a sliding one's end goes out (never past the ceiling),
        # a single one closes.
        if software:
            window = self.rf_always_on.window(receiver_entity_id or "")
            if window is not None:
                window.note_code()

        # Step 11: Fire HA event.
        summary = {
            "device_id": device.id,
            "device_fingerprint": dev_fp,
            "signal_id": signal.id,
            "signal_fingerprint": sig_fp,
            "protocol": parsed.protocol,
            "code": parsed.code,
            "hit_count": signal.hit_count,
            "device_hit_count": device.hit_count,
            # Which receiver heard this press (None on the legacy
            # ESPHome bridge). Repeat suppression is per receiver, so a
            # press two receivers hear arrives twice, once each: a
            # listen aimed at one receiver filters on this, and the
            # panel's capture chips bloom on their own receiver's
            # arrivals (windowed receivers, round 3).
            "receiver_entity_id": receiver_entity_id,
        }
        if n.rf is not None:
            summary["medium"] = MEDIUM_RF
            # The row's carrier after this hit (N15): a hit from a better
            # source moves it (a user-set 315 back to a measured 433.92),
            # and the Sniffer updates its band cell from here.
            summary["rf_frequency_hz"] = signal.rf_frequency_hz
            summary["rf_frequency_source"] = signal.rf_frequency_source
            # The row's family label, on the public detected event (the
            # panel's patch keeps the label it already holds). A label
            # never costs a press its event: a decoder failure is logged
            # at debug and the event goes out with no label.
            from .rf_family import family_payload, rolling_family

            # Guarded inside, as at the send path (rolling-code guard).
            # Read with the row's own frequency (``rf_family.family_of``).
            heard_hz = signal.rf_frequency_hz
            summary["rf_rolling"] = rolling_family(signal.raw_timings, frequency_hz=heard_hz)
            # The card's verdict: "suspected" when every press of it is
            # different, so the panel can say so and keep Test off.
            summary["rolling_state"] = device.rolling_state
            try:
                summary["rf_family"] = family_payload(signal.raw_timings, frequency_hz=heard_hz)
            except Exception:
                _LOGGER.debug("Radio family label failed", exc_info=True)
                summary["rf_family"] = None
        self._hass.bus.async_fire(EVENT_SIGNAL_DETECTED, summary)

        # Step 12: Notify subscribers.
        for subscriber in self._subscribers:
            try:
                subscriber(summary)
            except Exception:
                _LOGGER.exception("Error notifying signal subscriber")

    def _fill_waiting_radio(
        self, parsed: Any, fingerprint: str | None, byte_hash: str | None
    ) -> None:
        """Fill what waits for this radio code, and save once a burst of
        presses is over rather than once per press (radio trigger fix)."""
        try:
            filled = self._hair_store.fill_waiting_radio(
                parsed, fingerprint, byte_hash
            )
        except Exception:  # a repair must never break the capture path
            _LOGGER.exception("Radio codes: could not fill rows from a press")
            return
        # An int by contract; anything else is a test double standing in
        # for the store, and nothing was filled.
        if not isinstance(filled, int) or filled <= 0:
            return
        handle = self.__dict__.get("_radio_fill_save")
        if handle is not None:
            handle.cancel()
        self._radio_fill_save = self._hass.loop.call_later(
            RADIO_FILL_SAVE_DELAY_S, self._save_radio_fill
        )

    def _save_radio_fill(self) -> None:
        self._radio_fill_save = None
        self._hass.async_create_task(self._hair_store.async_save())

    def _note_heard(self, receiver_entity_id: str | None) -> None:
        """Mark a receiver as heard now: HAIR took a code from it.

        Also tells the panel (``EVENT_RECEIVER_HEARD``), at most once per
        ``RECEIVER_HEARD_MIN_GAP_S`` per receiver: a press that matches a
        trigger and bumps a row is one bloom, not two.
        """
        if not receiver_entity_id:
            return
        self._last_heard_at[receiver_entity_id] = datetime.now(UTC).isoformat()
        now = monotonic()
        # Read defensively: a few test doubles build the monitor without
        # __init__, and the push is a nicety, never a reason to fail.
        pushed = self.__dict__.setdefault("_heard_pushed", {})
        last = pushed.get(receiver_entity_id)
        if last is not None and now - last < RECEIVER_HEARD_MIN_GAP_S:
            return
        pushed[receiver_entity_id] = now
        hass = getattr(self, "_hass", None)
        if hass is not None:
            hass.bus.async_fire(
                EVENT_RECEIVER_HEARD, {"receiver_entity_id": receiver_entity_id}
            )

    def hardware_facts(self) -> dict[str, dict[str, str]]:
        """When each receiver was last heard and each emitter last used.

        For the Devices tab's hardware rows (``hair/hardware/facts``).
        """
        return {"heard": dict(self._last_heard_at), "sent": dict(self._last_sent_at)}

    # -----------------------------------------------------------------
    # Hold ears (hold_ear.py)
    # -----------------------------------------------------------------

    def _hold_ear_capture(
        self, signal: Any, receiver_entity_id: str | None, arrived_at: float
    ) -> bool:
        """True when the capture came from a paired hold ear, which is
        then done with: the Candy Drawer prints it, and its timing goes to
        the Button entities (``_hold_ear_feed``). Nothing else reads it.

        Any other infrared capture is offered to the suggester, which
        only watches. Neither may ever stop a capture: an error here
        means "not a hold ear".
        """
        if not receiver_entity_id:
            return False
        try:
            main = hold_main(self._hass, receiver_entity_id)
        except Exception:
            _LOGGER.debug("Hold ear lookup failed", exc_info=True)
            main = None
        timings = getattr(signal, "timings", None)
        if main is None:
            with contextlib.suppress(Exception):
                self.hold_suggester.observe(receiver_entity_id, timings)
            return False
        if self._candy:
            with _candy_guard("hold"):
                modulation = getattr(signal, "modulation", None)
                self._candy_emit(candy_feed.hold_event(
                    ts=arrived_at,
                    entity_id=receiver_entity_id,
                    name=self._candy_name(receiver_entity_id),
                    raw=EventParser.timings_to_raw(timings),
                    carrier_hz=int(modulation) if modulation else None,
                ))
        self._hold_ear_feed(signal, receiver_entity_id, main, arrived_at)
        return True

    def _hold_ear_feed(
        self, signal: Any, ear: str, main: str, arrived_at: float
    ) -> None:
        """A hold ear's frame, to the Button entities' press tracker only.

        Decoded read only and matched by identity under its main
        receiver (trigger_manager.on_hold_ear_frame); a ditto continues
        its own last frame's press. A frame that is HAIR's own send asks
        the echo claim read only (``_echo_recognized``), so the main
        receiver's claim is never spent here, and continues nothing.
        Never raises: the capture is already done with.
        """
        manager = self._trigger_manager
        if manager is None:
            return
        try:
            at = self._hold_now(arrived_at)
            if EventParser.is_native_repeat(signal):
                manager.on_hold_ear_ditto(
                    ear, main,
                    sample_from_timings(EventParser.timings_to_raw(signal.timings), at),
                )
                return
            parsed = EventParser.parse_received_signal(signal)
            if parsed is None:
                return
            n = normalize(parsed)
            if self._echo_recognized(n, ear, main=main):
                manager.hold_ear_echo(ear)
                return
            raw = n.raw_timings or parsed.raw_timings
            if not raw:
                return
            manager.on_hold_ear_frame(
                ear, main, n.sig_fp,
                protocol=n.protocol,
                code=n.code,
                byte_hash=n.byte_hash,
                decoded_fingerprint=n.decoded_fingerprint,
                norm_fp=n.norm_fp,
                decode_covers=n.decode_covers,
                sample=sample_from_timings(list(raw), at),
            )
        except Exception:
            _LOGGER.debug("No hold timing for a hold ear's frame", exc_info=True)

    # -----------------------------------------------------------------
    # Native receiver callback (HA 2026.6+)
    # -----------------------------------------------------------------

    # -----------------------------------------------------------------
    # The receiver callback's answer (Home Assistant 2027.1)
    # -----------------------------------------------------------------

    def listen_opened(self, receiver_entity_id: str | None) -> int:
        """A Listen, Learn or Fix window opened on a receiver (None: on
        every receiver). Returns the token ``listen_closed`` takes."""
        self._listen_seq += 1
        self._listens[self._listen_seq] = receiver_entity_id
        return self._listen_seq

    def listen_closed(self, token: int | None) -> None:
        """That window closed."""
        if token is not None:
            self._listens.pop(token, None)

    def window_opened(self, receiver_entity_id: str) -> None:
        """HAIR opened a capture device's window at the user's request."""
        self._windows_opened.add(receiver_entity_id)

    def window_closed(self, receiver_entity_id: str) -> None:
        """HAIR closed it."""
        self._windows_opened.discard(receiver_entity_id)

    def _forget_window_if_closed(
        self, receiver_entity_id: str, old_state: Any, new_state: Any
    ) -> None:
        """The window HAIR opened closed by itself (drained, timed out,
        the receiver went away): the next opening is not HAIR's.

        Only an open-to-closed change counts, so the receiver's own
        updates while open, and an open that shows a moment after HAIR
        asked for it, keep the window.
        """
        from .receiver_window import is_capturing

        if is_capturing(old_state) and not is_capturing(new_state):
            self._windows_opened.discard(receiver_entity_id)

    def _listening_on(self, receiver_entity_id: str | None) -> bool:
        """Is HAIR listening on this receiver because the user asked?

        An open HAIR listen on it (or on every receiver), or a capture
        device's window HAIR opened that is still open. A window another
        tool opened does not count.
        """
        if any(r is None or r == receiver_entity_id for r in self._listens.values()):
            return True
        return self._hair_window_open(receiver_entity_id)

    def _hair_window_open(self, receiver_entity_id: str | None) -> bool:
        """A capture device's window HAIR opened on this receiver, still open."""
        if receiver_entity_id is None or receiver_entity_id not in self._windows_opened:
            return False
        from .receiver_window import is_capturing

        if is_capturing(self._hass.states.get(receiver_entity_id)):
            return True
        # Closed since HAIR opened it: the next opening is not ours. The
        # one write in the look-up, and a backstop: the state watcher
        # (_forget_window_if_closed) normally forgets it first.
        self._windows_opened.discard(receiver_entity_id)
        return False

    def _echo_recognized(
        self,
        n: NormalizedSignal,
        receiver_entity_id: str | None,
        *,
        main: str | None = None,
    ) -> bool:
        """Would ``_match_echo`` claim this capture as HAIR's own send?

        Its ticket test, read only: identity, an armed and unexpired
        ticket of the capture's medium, and either claims left for this
        receiver or the post-send guard still open. A ticket spent for
        this receiver after its guard is a press to the pipeline, and so
        it answers no here too. Nothing is spent: no claim budget, no
        heard-by, no Mirror row. Another integration's send window is not
        HAIR's code and does not count, and neither does the garbled-echo
        swallow: a mangled capture answers by the other look-ups.

        ``main``, for a hold ear's frame: the receiver the ear hears for.
        A pin's no-claim list (GH #378) names receivers, never their
        ears, so an ear answers as its receiver would.
        """
        now = monotonic()
        for exp in self._echo_expectations:
            if now > exp["expires"] or exp.get("armed_at") is None:
                continue
            if not may_claim(
                exp.get("no_claim_on"), main or receiver_entity_id
            ):
                continue
            if (exp.get("medium") or "ir") != n.medium:
                continue
            if (
                (exp["decoded_fp"] is not None and n.decoded_fingerprint == exp["decoded_fp"])
                or n.sig_fp == exp["sig_fp"]
                or (
                    n.decoded_fingerprint is None
                    and n.norm_fp is not None
                    and n.norm_fp == exp.get("norm_fp")
                )
                or n.sig_fp == exp.get("burst_sig_fp")
            ):
                budget = max(1, int(exp.get("claim_budget") or 1))
                left = (exp.get("claims_left") or {}).get(receiver_entity_id, budget)
                if left > 0 or now < exp.get("guard_until", 0.0):
                    return True
        return False

    def recognizes(
        self,
        n: NormalizedSignal,
        receiver_entity_id: str | None,
        *,
        windows: bool = True,
    ) -> bool:
        """Does this capture mean something the user set up in HAIR?

        The answer the infrared receiver callback gives Home Assistant,
        which from 2027.1 moves the receiver's state only for a True.
        True when the capture: arrives while HAIR is listening on that
        receiver because the user asked; is an echo of HAIR's own send
        (``RECEIVER_ECHO_RECOGNIZED``); would reach an enabled trigger in
        scope on that receiver; is one of a HAIR Device's commands; or is
        a cell of a matrix Remote that hears that receiver. False for
        anything else, a code that is only a Sniffer row included. A
        standalone repeat frame never gets here: it answers False, as
        core's own NEC integrations do.

        With ``windows`` False the open-window rule is skipped and only
        the identity look-ups answer: the radio callback keeps its own
        window rule (``_rf_answer``).

        Read only. Nothing here fires, claims, stamps or stores, so the
        pipeline that runs next is unchanged. A look-up that raises
        answers False.
        """
        try:
            if windows and self._listening_on(receiver_entity_id):
                return True
            if RECEIVER_ECHO_RECOGNIZED and self._echo_recognized(n, receiver_entity_id):
                return True
            if self._trigger_manager is not None and self._trigger_manager.recognizes(
                n.sig_fp,
                protocol=n.protocol,
                code=n.code,
                receiver_entity_id=receiver_entity_id,
                byte_hash=n.byte_hash,
                decoded_fingerprint=n.decoded_fingerprint,
                norm_fp=n.norm_fp,
                decode_covers=n.decode_covers,
            ):
                return True
            # A decode that explains only part of the capture is not its
            # identity, here as in every matcher.
            decoded = n.decoded_fingerprint if n.decode_covers is not False else None
            if self._hair_store.match_command(
                decoded, n.sig_fp, n.byte_hash, n.norm_fp
            ) is not None:
                return True
            return bool(
                self._matrix_listener is not None
                and n.rf is None
                and self._matrix_listener.recognizes(
                    n.sig_fp, n.byte_hash, n.decoded_fingerprint,
                    receiver_entity_id, n.norm_fp, n.decode_covers, n.raw_timings,
                )
            )
        except Exception:
            _LOGGER.debug("Could not tell whether HAIR knows a capture", exc_info=True)
            return False

    def _on_received_signal(
        self, signal: Any, receiver_entity_id: str | None = None
    ) -> bool:
        """Handle a signal from the native ``InfraredReceiverEntity`` API.

        Called synchronously by HA's ``@callback`` subscription system.
        ``receiver_entity_id`` is threaded in by the per-receiver subscription
        closure so ditto attribution and location-aware triggers know which
        receiver captured the signal.

        Returns whether HAIR recognized the frame (``recognizes``): from
        Home Assistant 2027.1 the receiver's state moves only when at
        least one subscriber says True; older versions ignore the value.
        A standalone repeat frame (a NEC ditto) answers False, as core's
        own NEC integrations do: it carries no code, and its press has
        already answered. Every capture still goes down the pipeline,
        recognized or not.
        """
        arrived_at = time.time()
        # A paired hold ear says only how long a button stays down. Its
        # captures leave here, before anything else reads them: no ditto
        # anchor, no echo claim, no Sniffer row, no fire, no code. Only
        # their timing goes on, to the Button entities.
        # It answers False: none of what HAIR answers for is in it.
        if self._hold_ear_capture(signal, receiver_entity_id, arrived_at):
            return False
        rid_key = receiver_entity_id or "__legacy__"
        # NEC ditto (short repeat frame): attribute it to the most recent main
        # frame on the SAME receiver instead of dropping it (v0.5.5/0.5.7).
        if EventParser.is_native_repeat(signal):
            if self._candy:
                with _candy_guard("ditto"):
                    modulation = getattr(signal, "modulation", None)
                    self._candy_emit(candy_feed.ditto_event(
                        ts=arrived_at,
                        entity_id=receiver_entity_id,
                        name=self._candy_name(receiver_entity_id),
                        raw=EventParser.timings_to_raw(signal.timings),
                        carrier_hz=int(modulation) if modulation else None,
                        verdict=self._candy_ditto_verdict(rid_key),
                    ))
            self._maybe_attribute_repeat_frame(rid_key)
            self._hold_ditto(signal, receiver_entity_id, rid_key)
            return False

        parsed = EventParser.parse_received_signal(signal)
        if parsed is None:
            return False
        # Decoded once, here: the answer reads it, and the pipeline takes
        # it as it is.
        n: NormalizedSignal | None = None
        recognized = False
        try:
            n = normalize(parsed)
            recognized = self.recognizes(n, receiver_entity_id)
        except Exception:
            _LOGGER.debug("Could not answer for a capture", exc_info=True)

        # Sentinel write BEFORE scheduling the async work, so a ditto arriving
        # between this callback and the async-task completion sees "main frame
        # in flight, hold off" rather than the stale previous anchor. Keyed per
        # receiver. signal_id stays None until _process_parsed_signal confirms
        # persistence (or removes the anchor on an early return). The dev_fp is
        # computed here too; duplicates the normalize() call -- acceptable for
        # the race fix.
        # Guarded since the callback answers Home Assistant: a fingerprint
        # that cannot be made must not cost the capture its pipeline or
        # its answer.
        try:
            n_dev_fp = EventParser.device_fingerprint(
                parsed.protocol,
                EventParser.extract_device_address(parsed.protocol, parsed.code),
                parsed.raw_timings,
                code=parsed.code,
            )
        except Exception:
            _LOGGER.debug("No device fingerprint for a capture", exc_info=True)
            n_dev_fp = None
        self._ditto_anchor[rid_key] = (None, time.monotonic(), n_dev_fp)
        self._ditto_running_count[rid_key] = 0
        self._last_ditto_monotonic.pop(rid_key, None)
        if self._candy:
            # A ditto landing while this frame is in flight must not
            # borrow the previous press's verdict: it prints as an orphan.
            self._candy_memo.pop(rid_key, None)

        self._hass.async_create_task(
            self._process_parsed_signal(parsed, receiver_entity_id, arrived_at, n=n)
        )
        return recognized

    # -----------------------------------------------------------------
    # Radio receiver callback (RF hear, round 1)
    # -----------------------------------------------------------------

    @callback
    def _rf_detach(self, receiver_entity_id: str) -> None:
        """HAIR stopped hearing an always-on receiver (opt-out, unavailable)."""
        assembler = self._rf_bursts.pop(receiver_entity_id, None)
        if assembler is not None:
            assembler.discard()
        self._secplus_halves.forget(receiver_entity_id)
        # Its held frames would never see their burst end.
        self._candy_hold.pop(receiver_entity_id, None)
        self.rf_always_on.detach(receiver_entity_id)

    def _rf_assembler(self, receiver_entity_id: str) -> Any:
        assembler = self._rf_bursts.get(receiver_entity_id)
        if assembler is None:
            from .rf_burst import BurstAssembler

            loop = self._hass.loop
            assembler = BurstAssembler(
                on_burst=lambda analysis, signal, frames, fp, rid=receiver_entity_id: (
                    self._rf_burst_voted(rid, analysis, signal, frames, fp)
                ),
                on_lone=lambda fp, rid=receiver_entity_id: (
                    self._rf_burst_lone(rid, fp)
                ),
                on_more=lambda fp, opened, last, rid=receiver_entity_id: (
                    self._rf_burst_more(rid, fp, opened, last)
                ),
                on_going_on=lambda fp, opened, last, analysis, rid=receiver_entity_id: (
                    self._rf_burst_going_on(rid, fp, opened, last, analysis)
                ),
                on_near_miss=lambda fp, gap, rid=receiver_entity_id: (
                    self._rf_near_miss(rid, fp, gap)
                ),
                patience=lambda frame, rid=receiver_entity_id: self._rf_patience(frame, rid),
                take_one=lambda frame, signal, rid=receiver_entity_id: (
                    self._rf_take_one(frame, signal, rid)
                ),
                call_at=loop.call_at,
                now=loop.time,
            )
            self._rf_bursts[receiver_entity_id] = assembler
        return assembler

    def _rf_patience(
        self, frame: Any, receiver_entity_id: str | None = None
    ) -> float | tuple[float, bool]:
        """How long a burst holding this one frame waits for its twin:
        ``RF_LONE_WAIT_S`` for a frame worth it, the burst silence
        otherwise. Worth it:

        - a frame a family reader knows (a whole frame, or one Security+
          1.0 half), always;
        - a frame no reader knows that looks like a deliberate code
          (``rf_frames.looks_deliberate``), only while the receiver has
          voted nothing for ``RF_LONE_WAIT_S``, and strictly: its wait
          ends if a press votes meanwhile. During and just after a press,
          a lone frame like that is a damaged copy of it, and waiting
          would pair two damaged copies into a second press.

        Read only; anything that raises keeps the silence."""
        from .const import RF_LONE_WAIT_S
        from .rf_family import family_of
        from .rf_frames import capture_of_piece, looks_deliberate
        from .rf_secplus import read_half

        try:
            piece, parts = frame
            edges = capture_of_piece(piece, parts).frame
            if family_of(edges) is not None or read_half(edges) is not None:
                return RF_LONE_WAIT_S
            if looks_deliberate(parts) and self._rf_quiet(receiver_entity_id):
                # Strict: it stops waiting if a press votes meanwhile.
                return (RF_LONE_WAIT_S, True)
        except Exception:
            _LOGGER.debug("No patience for this frame", exc_info=True)
        return RF_BURST_SILENCE_S

    def _rf_take_one(
        self, frame: Any, signal: Any, receiver_entity_id: str
    ) -> Any:
        """The press this one copy is, when one copy is enough: a frame of
        a family in ``ONE_COPY_FAMILIES`` that passes its family's test
        (``rf_pairing.trusted_alone``: the check, and fields that agree), from a
        remote the user paired, in step with its stored counter. None for
        anything else (a new channel's first press, a held or old count,
        a press out of step, an unpaired remote): those wait for two
        agreeing copies as any press does.

        It only reads: the press's own check, when the press goes on,
        moves the counter."""
        from .rf_family import rolling_identity
        from .rf_frames import vote
        from .rf_pairing import trusted_alone
        from .rf_replay import NEW

        analysis = vote([frame], min_frames=1)
        if analysis is None:
            return None
        heard_hz = self._rf_heard_hz(receiver_entity_id, signal)
        rolling = rolling_identity(analysis.frame, frequency_hz=heard_hz)
        if rolling is None or not trusted_alone(rolling.family, analysis.frame):
            return None
        if self.rolling_pairs.get(rolling.family, rolling.remote) is None:
            return None
        verdict = self.rolling_pairs.check(
            rolling, time.monotonic(), "", record=False
        )
        return analysis if verdict == NEW else None

    def _rf_quiet(self, receiver_entity_id: str | None) -> bool:
        """No press voted on this receiver for ``RF_LONE_WAIT_S``."""
        from .const import RF_LONE_WAIT_S

        last = self._rf_last_vote.get(receiver_entity_id or "")
        return last is None or time.monotonic() - last > RF_LONE_WAIT_S

    def _rf_burst_more(self, rid: str, fingerprint: str, opened_at: float, last_at: float) -> None:
        """Another frame of a press that already voted: it prints, and the
        Button entities hear the press is still on the air. Nothing else:
        the press was filed and fired at its vote."""
        if self._candy:
            with _candy_guard("held frames"):
                self._candy_release(
                    rid, fingerprint, voted=True, reason=candy_feed.STATIC_LONE
                )
        if self._trigger_manager is None:
            return
        try:
            from .hold_tracker import Sample

            self._trigger_manager.on_more(
                rid,
                Sample(
                    start=opened_at, end=last_at, at=self._hold_now(None),
                    release_floor=HOLD_RADIO_RELEASE_MIN_S,
                    hold_floor=HOLD_RADIO_HOLD_MIN_S,
                ),
            )
        except Exception:
            _LOGGER.debug("No hold timing for this frame", exc_info=True)

    def _rf_burst_going_on(
        self, rid: str, fingerprint: str, opened_at: float, last_at: float,
        analysis: Any,
    ) -> None:
        """A burst that is a held key's press going on (the hold cap cut
        the burst before it with the key still down): more of that press.
        It prints and continues the Button entities' hold as any later
        frame does; it fires nothing, files nothing and counts no hit.

        The receiver is still hearing a press, and a rolling remote's
        held-press memory is kept fresh as each burst of the hold kept it
        before, so a hold that loses a moment of air later on is still
        heard as held."""
        self._rf_last_vote[rid] = time.monotonic()
        try:
            self._rf_keep_held(analysis)
        except Exception:
            _LOGGER.debug("No held-press memory for this burst", exc_info=True)
        self._rf_burst_more(rid, fingerprint, opened_at, last_at)

    def _rf_keep_held(self, analysis: Any) -> None:
        """Refresh a rolling remote's held press, only where the check
        already says held: nothing here can accept or move a counter."""
        from .rf_family import rolling_identity
        from .rf_replay import HELD

        rolling = rolling_identity(analysis.frame)
        if rolling is None:
            return
        now = time.monotonic()
        now_iso = datetime.now(UTC).isoformat()
        verdict = self.rolling_pairs.check(rolling, now, now_iso, record=False)
        if verdict is not None:
            if verdict == HELD:
                self.rolling_pairs.check(rolling, now, now_iso)
            return
        if self._rf_replay.check(rolling, now, record=False) == HELD:
            self._rf_replay.check(rolling, now)

    def _rf_near_miss(self, rid: str, fingerprint: str, gap: float) -> None:
        """A lone frame's fingerprint came back too late to vote: counted
        on the receiver and printed, so a remote too slow for the burst
        rule is seen by name. Not while a press is going on: a damaged
        copy of it coming back is no slow remote."""
        if not self._rf_quiet(rid):
            return
        self.rf_always_on.count(rid, "near_miss")
        if self._candy:
            with _candy_guard("near miss"):
                self._candy_static_hit(
                    rid, None, candy_feed.STATIC_NEAR_MISS, after_s=round(gap, 3),
                    count=False,
                )

    def _secplus_half_dropped(self, receiver_entity_id: str, _analysis: Any) -> None:
        """A Security+ half whose other half never came: a lone frame."""
        self.rf_always_on.count(receiver_entity_id, "lone_frames")

    def _rf_listening(self, receiver_entity_id: str) -> bool:
        """A window the user opened is listening on this radio receiver:
        HAIR's own for an always-on one, the receiver's for a windowed one."""
        if self.rf_always_on.attached(receiver_entity_id):
            return self.rf_always_on.window_open(receiver_entity_id)
        from .receiver_window import is_capturing, says_capture

        state = self._hass.states.get(receiver_entity_id)
        return state is not None and says_capture(state) and is_capturing(state)

    def _rf_burst_voted(
        self, rid: str, analysis: Any, signal: Any, frames: int, fingerprint: str
    ) -> None:
        """A burst voted: its held frames print, then the press goes on.

        A vote too short to be a remote's, of a code HAIR does not hold, is
        static (the pipeline counts it as noise and files nothing): its
        held frames go to static instead, and are the only count it gets.
        """
        if self._candy:
            with _candy_guard("held frames"):
                short = analysis.body_edges < RF_MIN_BODY_EDGES and (
                    self._candy_known(
                        sig_fp=analysis.fingerprint, byte_hash=analysis.frame_hash,
                        decoded_fingerprint=None, norm_fp=None,
                        protocol=RF_PROTOCOL, code=None, decode_covers=None,
                    ).verdict != candy_feed.VERDICT_KNOWN
                )
                self._candy_release(
                    rid, fingerprint, voted=not short, reason=candy_feed.STATIC_SHORT
                )
        self._rf_last_vote[rid] = time.monotonic()
        self._emit_rf(
            analysis, signal, rid, frames=frames,
            hold_span=self._rf_burst_span(rid, analysis),
        )

    def _rf_burst_span(self, rid: str, analysis: Any) -> tuple | None:
        """The voted burst's span for the Button entities, or None."""
        try:
            assembler = self._rf_bursts.get(rid)
            ended = getattr(assembler, "last_ended", None)
            if ended is None:
                return None
            opened_at, last_at, cut = ended
            frame_us = sum(abs(int(v)) for v in analysis.frame)
            unit = (frame_us + int(analysis.gap_us or 0)) / 1_000_000
            return (opened_at, last_at, RF_BURST_HOLD_S if cut else 0.0, unit)
        except Exception:
            return None

    def _rf_burst_lone(self, rid: str, fingerprint: str) -> None:
        """A burst ended without a vote: a lone frame, and for the drawer,
        static."""
        self.rf_always_on.count(rid, "lone_frames")
        if self._candy:
            with _candy_guard("held frames"):
                self._candy_release(
                    rid, fingerprint, voted=False, reason=candy_feed.STATIC_LONE
                )

    def _rf_window_open(self, receiver_entity_id: str) -> bool:
        """A window HAIR opened on this radio receiver is open: its own
        software window on an always-on receiver, or a capture window
        HAIR opened on a windowed one. An infrared Listen never counts:
        it has no use for a radio capture."""
        if self.rf_always_on.attached(receiver_entity_id):
            return self.rf_always_on.window_open(receiver_entity_id)
        return self._hair_window_open(receiver_entity_id)

    def _rf_answer(
        self,
        analysis: Any,
        receiver_entity_id: str,
        *,
        frames: int | None = None,
        signal: Any = None,
        taken: bool = False,
    ) -> bool:
        """Is this press, or this one frame of it, meant for HAIR?

        The answer a radio receiver's callback returns (GH #368, Home
        Assistant core#196465): from 2027.1 the receiver writes its own
        state only when at least one subscriber says True. HAIR says True
        for:

        - a press whose identity HAIR knows (``recognizes`` without its
          window rule: the echo of HAIR's own send, a trigger in scope, a
          Device's command);
        - a press of a rolling remote the user paired, in step with its
          stored counter (``rf_pairing``), trigger or not;
        - a frame with at least ``RF_UNREAD_MIN_EDGES`` body edges while
          a window HAIR opened is open on that receiver
          (``_rf_window_open``), because the user asked HAIR to listen.
          That bar is the whole noise rule inside a window: noise that
          long answers True there, as an unread code does.

        False for a rolling code heard before (a recording), a paired
        remote's press behind its counter or out of step, a code only
        the Sniffer knows, a shorter frame or a new code with no HAIR
        window open, and noise outside a window.

        ``frames`` is how many frames of this code the receiver's burst
        holds so far, on a receiver that hands over one frame per capture.
        Below ``RF_MIN_FRAMES`` the burst cannot vote yet, and a burst that
        ends there is dropped as a lone frame, so the frame answers False
        and a later frame of the same press answers for it, unless the
        frame is one ``_rf_take_one`` takes: a synced remote's copy in
        step. ``taken`` says its burst was already taken on that one copy
        (its counter has moved, so the check now reads it held): it
        answers as a press.

        The later frames of one press answer as the first True one did
        while ``RF_RECEIVER_REPEATS_RECOGNIZED`` is True, and False when it
        is not: a frame of the same code on the same receiver within
        ``RF_BURST_SILENCE_S`` of the last recognized one is a repeat.

        It only reads: no trigger fires, no hit counts and the rolling
        memory doesn't move (the burst's own check records the press).
        Anything that raises answers False.
        """
        from .rf_family import rolling_identity
        from .rf_pairing import BASELINE, OUT_OF_STEP, trusted_alone
        from .rf_replay import NEW, REPLAY

        try:
            one_copy = frames is not None and frames < RF_MIN_FRAMES and not taken
            now = time.monotonic()
            heard_hz = self._rf_heard_hz(receiver_entity_id, signal)
            rolling = rolling_identity(analysis.frame, frequency_hz=heard_hz)
            paired = None
            if rolling is not None:
                # The press's own checks, asked so that they remember
                # nothing: a paired remote against its stored counter,
                # any other remote against what HAIR heard before.
                verdict = self.rolling_pairs.check(rolling, now, "", record=False)
                if verdict is None:
                    verdict = self._rf_replay.check(rolling, now, record=False)
                if verdict in (REPLAY, OUT_OF_STEP, BASELINE):
                    # A new channel's first press is filed, never fired.
                    return False
                paired = self.rolling_pairs.get(rolling.family, rolling.remote)
            if one_copy and not (
                paired is not None
                and verdict == NEW
                and trusted_alone(rolling.family, analysis.frame)
            ):
                # One copy is a press only for a synced remote in step
                # (``_rf_take_one``); anything else waits for its twin.
                return False
            if paired is not None:
                # A remote the user paired with HAIR, pressed in step.
                recognized = True
            elif (
                analysis.body_edges >= RF_UNREAD_MIN_EDGES
                and self._rf_window_open(receiver_entity_id)
            ):
                recognized = True
            else:
                n = _normalize_rf(types.SimpleNamespace(
                    protocol=RF_PROTOCOL, raw_timings=list(analysis.frame), rf=analysis,
                    rf_frequency_hz=heard_hz,
                ), self._learned_rules())
                # The infrared callback's read-only identity look-ups,
                # without its window rule: an echo of HAIR's own send, a
                # trigger in scope, a Device's command.
                recognized = self.recognizes(n, receiver_entity_id, windows=False)
            if not recognized:
                return False
            key = (receiver_entity_id, rolling.fingerprint if rolling else analysis.fingerprint)
            last = self._rf_recognized_at.get(key)
            self._rf_recognized_at[key] = now
            if len(self._rf_recognized_at) > 256:
                self._rf_recognized_at.pop(next(iter(self._rf_recognized_at)))
            repeat = last is not None and now - last <= RF_BURST_SILENCE_S
            return RF_RECEIVER_REPEATS_RECOGNIZED or not repeat
        except Exception:
            _LOGGER.debug(
                "Could not tell the radio receiver %s whether a press was "
                "HAIR's; answering no", receiver_entity_id, exc_info=True,
            )
            return False

    def _rf_heard_hz(self, receiver_entity_id: str, signal: Any) -> int | None:
        """The frequency a radio capture was heard on, as a press filed
        from it would get (``rf_receive.frequency_of``), or None when it
        can't be told. Read only; anything that raises gives None."""
        from .rf_receive import frequency_of

        try:
            return frequency_of(self._hass, receiver_entity_id, signal)[0]
        except Exception:
            _LOGGER.debug("No frequency for a radio capture", exc_info=True)
            return None

    def _rf_frame_answer(
        self,
        piece: Any,
        parts: Any,
        receiver_entity_id: str,
        frames: int,
        signal: Any = None,
        taken: bool = False,
    ) -> bool:
        """``_rf_answer`` for one frame held for a burst, read as a press
        of its own. Guarded: a frame that cannot be read answers False and
        still goes to its burst."""
        from .rf_frames import capture_of_piece

        try:
            return self._rf_answer(
                capture_of_piece(piece, parts), receiver_entity_id, frames=frames,
                signal=signal, taken=taken,
            )
        except Exception:
            _LOGGER.debug(
                "Could not read a radio frame on %s for its answer",
                receiver_entity_id, exc_info=True,
            )
            return False

    def _on_rf_signal(self, signal: Any, receiver_entity_id: str) -> bool:
        """Handle a capture from a radio frequency receiver, and say
        whether it was meant for HAIR (``_rf_answer``, GH #368).

        The capture is cut into pieces and the pieces with a body are
        kept (``rf_frames``). Then one of two things, by what the
        receiver delivered:

        - **A whole press in one capture** (an RM4 pro window): two or
          more of its frames agree, and the capture votes on its own, as
          in round 1.
        - **One frame per capture** (a receiver whose idle ends a capture
          at every gap, an always-on ESPHome board among them): its
          frames go to this receiver's burst assembler (``rf_burst``),
          which collects one fingerprint's frames until the press is
          over and votes them together.

        A capture with no body in it is noise and stops here. A winning
        vote becomes a CaptureResult carrying the canonical frame and
        goes down the shared pipeline, where none of the infrared-only
        steps run on it: no ditto check, no ditto attribution, no
        decoders. Nothing on this path logs above debug or writes per
        capture: an always-on receiver reports several captures a second
        with nobody pressing anything.

        The answer only reads, so the press itself is handled exactly as
        before: a whole press answers for its vote, read before the press
        goes on, and a frame held for a burst answers for itself (any of
        the capture's frames), read after it joined its burst. A raise
        while the press goes on is logged and costs no answer.
        """
        from .rf_frames import (
            bodied_pieces,
            frame_fingerprint,
            split_frames,
            vote,
        )
        from .rf_secplus import pair_in_capture

        started = time.perf_counter_ns()
        always_on = self.rf_always_on.attached(receiver_entity_id)
        if always_on:
            self.rf_always_on.count(receiver_entity_id, "captures")
        timings = list(getattr(signal, "timings", None) or [])
        bodied = bodied_pieces(split_frames(timings))
        if bodied:
            # The tuning number's reading on arrival (listening PR 1):
            # read once here, so a press is stamped with the band it was
            # heard on, whenever it is filed.
            from .rf_tune import stamp

            signal = stamp(self._hass, receiver_entity_id, signal)
        if not bodied:
            if self._candy:
                with _candy_guard("static"):
                    self._candy_static_hit(
                        receiver_entity_id, timings, candy_feed.STATIC_NO_BODY
                    )
            if always_on:
                self.rf_always_on.count(receiver_entity_id, "noise")
                self.rf_always_on.note_time(receiver_entity_id, started)
            else:
                _LOGGER.debug(
                    "Radio capture on %s had no frame with a body "
                    "(%d values); dropped", receiver_entity_id, len(timings),
                )
            return False
        # A capture holding a whole Security+ 1.0 press votes its two
        # halves apart and goes on as one word; anything else votes as one.
        analysis = pair_in_capture(bodied, vote, RF_MIN_FRAMES) or vote(bodied)
        if analysis is None and any(
            len(parts.body) >= RF_UNREAD_MIN_EDGES for _piece, parts in bodied
        ) and self._rf_listening(receiver_entity_id):
            # Long enough to be a remote's, and no vote: possibly a code
            # HAIR can't read. Counted only; a later vote of the same
            # window (a one-frame-per-capture receiver) cancels it.
            self.rf_always_on.note_unread(receiver_entity_id, readable=False)
        if analysis is not None:
            answer = self._rf_answer(analysis, receiver_entity_id, signal=signal)
            try:
                self._emit_rf(
                    analysis, signal, receiver_entity_id,
                    frames=len(bodied), raw=timings,
                )
            except Exception:
                # Logged as core would log it, without losing the answer.
                _LOGGER.exception(
                    "Error handling a radio press on %s", receiver_entity_id
                )
        else:
            assembler = self._rf_assembler(receiver_entity_id)
            if self._candy:
                # The drawer's token for this capture: [frames held,
                # printed, any held piece long enough to be a remote's,
                # counted as static].
                capture: list[Any] = [0, False, False, False]
                for piece, parts in bodied:
                    # Held from inside ``add``: after an earlier burst of
                    # the same key whose deadline passed has ended (it
                    # releases only its own frames), before this frame
                    # can vote or continue a voted press.
                    def _hold(piece=piece, parts=parts) -> None:
                        with _candy_guard("radio frame"):
                            self._candy_rf_frame(
                                receiver_entity_id, piece, parts, signal,
                                timings, capture,
                            )

                    assembler.add(
                        frame_fingerprint(parts), (piece, parts), signal,
                        on_join=_hold,
                    )
            else:
                for piece, parts in bodied:
                    assembler.add(frame_fingerprint(parts), (piece, parts), signal)
            # Read after the frames joined their bursts, so each knows how
            # many frames of its code the burst holds.
            answer = any(
                self._rf_frame_answer(
                    piece, parts, receiver_entity_id,
                    assembler.frames_of(frame_fingerprint(parts)), signal,
                    taken=assembler.voted(frame_fingerprint(parts)),
                )
                for piece, parts in bodied
            )
        if always_on:
            self.rf_always_on.note_time(receiver_entity_id, started)
        return answer

    def _emit_rf(
        self,
        analysis: Any,
        signal: Any,
        receiver_entity_id: str,
        *,
        frames: int | None = None,
        raw: list[int] | None = None,
        hold_span: tuple | None = None,
    ) -> None:
        """A press that passed the vote, into the shared pipeline.

        ``frames`` is how many bodied frames the capture or burst held,
        and ``raw`` the capture as received (None for a burst, which
        never existed as one capture). Only the Candy Drawer reads them.
        """
        from .rf_family import fits_two_shapes, rolling_identity
        from .rf_pairing import BASELINE, OUT_OF_STEP
        from .rf_receive import frequency_of
        from .rf_replay import HELD, NEW, REPLAY

        word, held_with, passthrough = self._secplus_halves.offer(
            receiver_entity_id, analysis, (signal, frames, raw), time.monotonic()
        )
        if passthrough is None:
            if word is None:
                # A Security+ half-word: it waits for the other half.
                return
            analysis = word
            signal, frames, raw = held_with
        heard_hz = self._rf_heard_hz(receiver_entity_id, signal)
        if analysis.body_edges >= RF_MIN_BODY_EDGES and self._rf_listening(
            receiver_entity_id
        ):
            # A code HAIR can read was heard in this window: no "can't
            # read" line for it.
            self.rf_always_on.note_unread(
                receiver_entity_id, readable=True,
                ambiguous=fits_two_shapes(analysis.frame, frequency_hz=heard_hz),
            )
        rolling = rolling_identity(analysis.frame, frequency_hz=heard_hz)
        verdict = None
        paired = None
        if rolling is not None:
            # A paired remote is judged against its stored counter; any
            # other remote by today's in-memory check.
            verdict = self.rolling_pairs.check(
                rolling, time.monotonic(), datetime.now(UTC).isoformat()
            )
            if verdict is not None:
                paired = self.rolling_pairs.get(rolling.family, rolling.remote)
            else:
                verdict = self._rf_replay.check(rolling, time.monotonic())
        if verdict == HELD:
            # More of a press just heard: the button is held down, or
            # another receiver heard the same press. The press is filed and
            # fired once; a receiver that hadn't heard it yet is stamped as
            # hearing it too.
            heard = self._rolling_press_heard.setdefault(
                (rolling.family, rolling.remote), set()
            )
            if receiver_entity_id and receiver_entity_id not in heard:
                heard.add(receiver_entity_id)
                self._hass.async_create_task(
                    self._rolling_also_heard(rolling.fingerprint, receiver_entity_id)
                )
            return
        if rolling is not None:
            key = (rolling.family, rolling.remote)
            if verdict in (NEW, BASELINE):
                self._rolling_press_heard[key] = {receiver_entity_id}
                if len(self._rolling_press_heard) > ROLLING_REMOTES_KEPT:
                    self._rolling_press_heard.pop(next(iter(self._rolling_press_heard)))
                if rolling.rolling is not None:
                    self._rolling_last_new[key] = (int(rolling.rolling), time.monotonic())
                    if len(self._rolling_last_new) > ROLLING_REMOTES_KEPT:
                        self._rolling_last_new.pop(next(iter(self._rolling_last_new)))
            # Last heard goes last, so a remote named by its address finds
            # its latest channel (``rolling_heard_by``).
            self._rolling_heard_by.pop(key, None)
            self._rolling_heard_by[key] = receiver_entity_id
            if len(self._rolling_heard_by) > ROLLING_REMOTES_KEPT:
                self._rolling_heard_by.pop(next(iter(self._rolling_heard_by)))
        if verdict == OUT_OF_STEP:
            # A paired remote far ahead of its counter: nothing fires
            # until its next press. No values are logged.
            _LOGGER.warning(
                "Radio press from paired remote %s ignored: it is out of "
                "step; its next press brings it back", paired.name,
            )
            if self._candy:
                with _candy_guard("static"):
                    self._candy_static_hit(
                        receiver_entity_id, None, candy_feed.STATIC_OUT_OF_STEP
                    )
            return
        if verdict == REPLAY and paired is not None:
            _LOGGER.warning(
                "Radio press from paired remote %s refused: an old code, "
                "played back", paired.name,
            )
        if verdict == REPLAY:
            # A rolling code this button already sent: a recording, not a
            # press. No values are logged.
            _LOGGER.debug(
                "Radio press on %s dropped: a %s code already heard",
                receiver_entity_id, rolling.family,
            )
            if self._candy:
                with _candy_guard("static"):
                    self._candy_static_hit(
                        receiver_entity_id, None,
                        candy_feed.STATIC_PAIRED_REPLAY
                        if paired is not None else candy_feed.STATIC_REPLAY,
                    )
            return
        if self.rolling_pairs.learning(time.monotonic()):
            # A Learn is waiting: a fresh press (never a held one or a
            # replay) is offered to it. The press goes on as usual.
            self.rolling_pairs.learn_offer(
                rolling, time.monotonic(), datetime.now(UTC).isoformat(),
                name_for=self._rolling_remote_name,
                receiver=receiver_entity_id,
            )
        frequency_hz, source = frequency_of(
            self._hass, receiver_entity_id, signal
        )
        parsed = CaptureResult(
            protocol=RF_PROTOCOL,
            code=None,
            raw_timings=list(analysis.frame),
            medium=MEDIUM_RF,
            rf_frequency_hz=frequency_hz,
            rf_frequency_source=source,
            rf_modulation=_rf_modulation(signal),
            rf_frame_hash=analysis.frame_hash,
            rf_repeats_observed=analysis.votes,
            rf_frame_gap_us=analysis.gap_us,
            rf_frame_gap_source=analysis.gap_source,
            rf_header_shape=analysis.header_shape,
            rf_short_mark_us=analysis.short_mark_us,
        )
        parsed.rf = analysis  # type: ignore[attr-defined]
        parsed.rf_frames_seen = frames  # type: ignore[attr-defined]
        parsed.rf_capture_raw = raw  # type: ignore[attr-defined]
        # The burst's span, for the Button entities only (hold_tracker).
        parsed.hold_span = hold_span  # type: ignore[attr-defined]
        # What the pairing made of the press, for the Candy Drawer only.
        parsed.rf_paired = (  # type: ignore[attr-defined]
            None if paired is None or verdict not in (NEW, BASELINE)
            else "new_channel" if verdict == BASELINE else "in_step"
        )
        # A paired remote's new channel, first press: filed, fires nothing.
        parsed.rf_baseline = verdict == BASELINE  # type: ignore[attr-defined]
        self._hass.async_create_task(
            self._process_parsed_signal(parsed, receiver_entity_id, time.time())
        )

    async def _rolling_also_heard(
        self, fingerprint: str, receiver_entity_id: str
    ) -> None:
        """Another receiver heard a rolling press HAIR already took: stamp
        its row as heard by this receiver too and let the receiver bloom.
        Nothing is counted or fired again. A row HAIR doesn't have (the
        press was dropped) is left alone."""
        found = self._signal_store.find_filed_signal(
            SignalIdentity(fingerprint, None, None)
        )
        if found is None:
            return
        _device, row = found
        async with self._lock:
            self._stamp_heard_by(row, receiver_entity_id)
        self._signal_store.schedule_save()
        self._note_heard(receiver_entity_id)
        if self.rf_always_on.attached(receiver_entity_id):
            self.rf_always_on.count(receiver_entity_id, "matched")

    def rolling_heard_by(self, family: str, remote: str) -> str | None:
        """The receiver that last heard this rolling remote, if any did
        since HA started."""
        heard = self._rolling_heard_by.get((family, remote))
        if heard is not None:
            return heard
        # A remote named by its address: whichever channel was heard last.
        from .rf_family import rolling_address

        for (fam, channel), receiver in reversed(self._rolling_heard_by.items()):
            if fam == family and rolling_address(fam, channel) == remote:
                return receiver
        return None

    def rolling_card_id(self, family: str, remote: str) -> str | None:
        """The Sniffer card a rolling remote's presses are filed on."""
        from .rf_family import rolling_device_key

        card = self._signal_store.get_device_by_fingerprint(
            rolling_device_key(family, remote)
        )
        return getattr(card, "id", None) if card is not None else None

    def rolling_seeds(self, family: str, address: str) -> dict[str, tuple[int, float]]:
        """The last new press HAIR heard on each channel of one remote, for
        a Learn started from its card (``RollingPairs.learn_start``)."""
        from .rf_family import rolling_address

        return {
            remote: seen
            for (fam, remote), seen in self._rolling_last_new.items()
            if fam == family and rolling_address(fam, remote) == address
        }

    def rolling_card_info(self, card: Any) -> dict[str, Any] | None:
        """What a Sniffer card says about its rolling remote, or None for
        a card that isn't one: the family, the address, and the pairing
        (never a counter). Only families that can be paired count."""
        from .rf_family import FAMILIES
        from .rf_pairing import PAIRABLE

        parts = str(getattr(card, "fingerprint", "") or "").split(":")
        if len(parts) != 4 or parts[:2] != ["DEV", "RF"] or parts[2] not in PAIRABLE:
            return None
        family, address = parts[2], parts[3]
        spec = FAMILIES.get(family)
        pairing = self.rolling_pairs.get(family, address)
        return {
            "family": family,
            "family_name": spec.name if spec is not None else family,
            "remote": address,
            "paired": pairing is not None,
            "pairing": pairing.to_dict() if pairing is not None else None,
        }

    def _rolling_card_kept(self, decoded_fingerprint: str | None, dev_fp: str | None) -> bool:
        """A rolling remote whose Sniffer card exists keeps its new buttons
        and channels with Listen closed: the card shows the
        user listened for it on purpose."""
        from .rf_family import ROLLING_FAMILIES

        parts = (decoded_fingerprint or "").split(":")
        if len(parts) != 4 or parts[0] != "RF" or parts[1] not in ROLLING_FAMILIES:
            return False
        return bool(dev_fp) and self._signal_store.get_device_by_fingerprint(dev_fp) is not None

    def _forget_gone_cards(self) -> None:
        """Drop what is kept in memory for cards no longer in the store:
        Recognize Remote's session, result and count, and the runs
        counted per card."""
        store = self._signal_store
        for card_id in self.recognize.card_ids() | set(self._card_runs):
            if store.get_device(card_id) is None:
                self.recognize.forget(card_id)
                self._card_runs.pop(card_id, None)

    def _has_triggers(self, decoded_fingerprint: str) -> bool:
        """Is a trigger (a Remote's button included) made from this
        identity? Never raises."""
        try:
            return any(
                getattr(t, "decoded_fingerprint", None) == decoded_fingerprint
                for t in self._hair_store.get_all_triggers()
            )
        except Exception:  # a question must never cost a result
            _LOGGER.debug("Trigger lookup failed", exc_info=True)
            return False

    async def _carry_over(self, device: UnknownDevice, signal: UnknownSignal) -> bool:
        """A recognized row named as a retired button was: that button's
        triggers, a Remote's buttons among them, follow to this row, the
        row takes its place on the card, and the record goes. Only the
        first row given a name takes it over, and a button takes over one
        retired button only, whatever row it has (``rf_took``, kept by
        identity on the card). Triggers the row already has stay as
        they are."""
        name = (signal.alias or "").strip().casefold()
        if not name or not is_learned(signal.decoded_fingerprint):
            return False
        # Once a button took a retired button's triggers, a new name on
        # any row of it is only a name: one press never fires two retired
        # buttons' triggers.
        if signal.decoded_fingerprint in device.rf_took:
            return False
        record = next(
            (r for r in device.rf_retired
             if (r.get("name") or "").strip().casefold() == name),
            None,
        )
        if record is None:
            return False
        device.rf_retired.remove(record)
        device.rf_took.append(signal.decoded_fingerprint)
        old = record.get("decoded_fingerprint")
        if self._trigger_manager is not None and old:
            await self._trigger_manager.rewire_identity(old, signal)
        place = record.get("order")
        if isinstance(place, int) and not isinstance(place, bool):
            device.signals.remove(signal)
            device.signals.insert(max(0, min(place, len(device.signals))), signal)
        return True

    def _recognize_changed(self, card_id: str, state: dict[str, Any]) -> None:
        """Tell the panel a Recognize Remote session changed. A kind's card
        a finish left with no rows is gone: what is kept for it goes."""
        if self._signal_store.get_device(card_id) is None:
            self._forget_gone_cards()
        self._hass.bus.async_fire(
            EVENT_RECOGNIZE_UPDATED, {"device_id": card_id, **state}
        )

    def _learned_rules(self) -> list[dict[str, Any]]:
        """The catalog's learned buttons (``SignalStore.learned_rules``),
        or none when the catalog cannot say. Never raises."""
        rules = getattr(self._signal_store, "learned_rules", None)
        if rules is None:
            return []
        try:
            found = rules()
        except Exception:  # a lookup must never cost a capture its filing
            _LOGGER.debug("Learned buttons lookup failed", exc_info=True)
            return []
        return found if isinstance(found, list) else []

    def _suspected_card_kept(self, dev_fp: str | None) -> bool:
        """A card whose every press is different keeps its new codes with
        Listen closed: each press of that remote is a code never heard. So
        does a kind with a recognized remote (``known_to_change``), its
        card there or not, and a recognized remote's own card."""
        if not dev_fp:
            return False
        from .rf_format import PREFIX, is_recognized_key

        card = self._signal_store.get_device_by_fingerprint(dev_fp)
        if card is not None and (
            card.rolling_state == ROLLING_SUSPECTED or is_recognized_key(dev_fp)
        ):
            return True
        return dev_fp.startswith(PREFIX) and self._signal_store.known_to_change(dev_fp)

    def _pressed_again(
        self, signal: UnknownSignal, minted: bool, new_press: bool
    ) -> bool:
        """Is this a second press of a row on a format card?

        A new press of a row at least ``PRESSED_AGAIN_MIN_S`` after the
        row was first heard. Sooner, the capture can be the first press
        arriving in two pieces, which says nothing about whether the
        remote sends the code again. The row remembers a yes.
        """
        now = time.monotonic()
        if minted:
            self._row_first[signal.id] = now
            if len(self._row_first) > 1024:
                self._row_first.pop(next(iter(self._row_first)))
            return False
        if not new_press:
            return False
        first = self._row_first.get(signal.id)
        if first is not None and now - first < PRESSED_AGAIN_MIN_S:
            return False
        signal.pressed_again = True
        return True

    def _every_press_run(
        self,
        device: UnknownDevice,
        minted: bool,
        new_press: bool,
        receiver_entity_id: str | None,
    ) -> bool:
        """Count a format card's run of new codes; is this a press of it?

        A newly minted row is one press of the card, unless it comes
        within ``HEARD_BY_PRESS_S`` of the card's last counted press from
        a receiver that has not heard that press: then it is that
        receiver's copy of the same press. A run of
        ``EVERY_PRESS_DIFFERENT_PRESSES`` inside the window marks the
        card "suspected". A row already on the card heard again as a new
        press ends the run and clears the mark.
        """
        runs = self._card_runs
        now = time.monotonic()
        if not minted:
            if new_press:
                runs.pop(device.id, None)
                if device.rolling_state == ROLLING_SUSPECTED:
                    device.rolling_state = ROLLING_NONE
                    # The closed notice is about the mark: it goes with it.
                    device.rolling_notice_dismissed = False
                    # A remote that repeats a code needs no recognizing: a
                    # session on the card ends with no change.
                    if self.recognize.active(device.id):
                        self.recognize.cancel(device.id)
            return new_press
        run = runs.get(device.id)
        if (
            run is not None
            and receiver_entity_id
            and now - run[2] < HEARD_BY_PRESS_S
            and receiver_entity_id not in run[3]
        ):
            run[3].add(receiver_entity_id)
            return False
        if run is None or now - run[1] >= EVERY_PRESS_DIFFERENT_WINDOW_S:
            run = [0, now, now, set()]
        run[0] += 1
        run[2] = now
        run[3] = {receiver_entity_id} if receiver_entity_id else set()
        runs.pop(device.id, None)
        runs[device.id] = run
        if len(runs) > 256:
            runs.pop(next(iter(runs)))
        if run[0] >= EVERY_PRESS_DIFFERENT_PRESSES:
            device.rolling_state = ROLLING_SUSPECTED
        return True

    def _rolling_remote_name(self, family: str, remote: str) -> str:
        """A learned remote's name when none was given: its Sniffer card's
        label, else the family's name and the remote's ID."""
        from .rf_family import FAMILIES, rolling_device_key

        card = self._signal_store.get_device_by_fingerprint(
            rolling_device_key(family, remote)
        )
        label = getattr(card, "label", None) if card is not None else None
        if isinstance(label, str) and label.strip():
            return label.strip()
        spec = FAMILIES.get(family)
        return f"{spec.name if spec is not None else family} {remote}"

    @staticmethod
    def _hold_now(arrived_at: float | None) -> float:
        """A capture's arrival on the monotonic clock the holds run on."""
        now = time.monotonic()
        if arrived_at is None:
            return now
        return now - max(0.0, time.time() - arrived_at)

    def _hold_sample(
        self, parsed: Any, n: Any, arrived_at: float | None
    ) -> Sample | None:
        """The capture's timing for the Button entities (hold_tracker).

        Read only, from what the pipeline already holds, and never
        raises: a capture whose timing cannot be read simply gives the
        Button entities nothing.
        """
        try:
            at = self._hold_now(arrived_at)
            span = getattr(parsed, "hold_span", None)
            if span is not None:
                # A radio burst: its own first and last frame, and how
                # soon the next is due when the hold cap cut it.
                start, end, next_within, unit = span
                return Sample(
                    start=start, end=end, at=at, next_within=next_within, unit=unit,
                    release_floor=HOLD_RADIO_RELEASE_MIN_S,
                    hold_floor=HOLD_RADIO_HOLD_MIN_S,
                )
            raw = getattr(parsed, "rf_capture_raw", None) or getattr(
                n, "raw_timings", None
            ) or parsed.raw_timings
            if not raw:
                return None
            return sample_from_timings(list(raw), at)
        except Exception:
            _LOGGER.debug("No hold timing for this capture", exc_info=True)
            return None

    def _hold_ditto(
        self, signal: Any, receiver_entity_id: str | None, rid_key: str
    ) -> None:
        """Hand a ditto to the Button entities, unless it is an echo's.

        The echo branch drops this receiver's ditto anchor, so a ditto
        with no anchor follows HAIR's own send and continues nothing.
        """
        if self._trigger_manager is None or rid_key not in self._ditto_anchor:
            return
        try:
            sample = sample_from_timings(
                EventParser.timings_to_raw(signal.timings), time.monotonic()
            )
            self._trigger_manager.on_ditto(receiver_entity_id, sample)
        except Exception:
            _LOGGER.debug("No hold timing for this ditto", exc_info=True)

    def _maybe_attribute_repeat_frame(self, rid_key: str) -> None:
        """Attribute an incoming short signal (NEC ditto) to the most recent
        main-frame arrival ON THE SAME RECEIVER, if it is within the
        attribution window AND the inter-frame gate is satisfied. Updates
        ``observed_repeat_count`` on the stored signal with max-merge (high
        water mark) semantics.

        Per-receiver (v0.5.7): ``rid_key`` selects this receiver's anchor so
        concurrent presses on different receivers do not corrupt each other.
        """
        anchor = self._ditto_anchor.get(rid_key)
        if anchor is None:
            return
        signal_id, last_main_monotonic, _ = anchor

        # Sentinel: the main frame has not been persisted yet. Drop -- we
        # cannot attribute to a signal_id we do not have.
        if signal_id is None:
            return

        now = time.monotonic()

        # Gate 1: outside the main-frame attribution window.
        if now - last_main_monotonic > REPEAT_ATTRIBUTION_WINDOW:
            return

        # Gate 2: inter-frame staleness. NEC dittos arrive ~110ms apart; a gap
        # > DITTO_INTER_FRAME_MAX_S means the burst is over and this short
        # signal starts a new orphan burst until the next main-frame anchor.
        last_ditto = self._last_ditto_monotonic.get(rid_key)
        if last_ditto is not None and now - last_ditto > DITTO_INTER_FRAME_MAX_S:
            return

        new_count = self._ditto_running_count.get(rid_key, 0) + 1
        self._ditto_running_count[rid_key] = new_count
        self._last_ditto_monotonic[rid_key] = now

        # Locate the stored UnknownSignal by id and max-merge the count.
        for device in self._signal_store.get_all_devices():
            sig = device.get_signal_by_id(signal_id)
            if sig is None:
                continue
            if new_count > sig.observed_repeat_count:
                sig.observed_repeat_count = new_count
                self._signal_store.schedule_save()
            return

    # -----------------------------------------------------------------
    # Known-command check
    # -----------------------------------------------------------------

    def _matches_known_command(
        self,
        signal_fingerprint: str,
        byte_hash: str | None,
        decoded_fingerprint: str | None,
        norm_fp: str | None = None,
    ) -> tuple[str, str] | None:
        """Return the ``(device_id, command_id)`` this signal is assigned to.

        Delegates to the store's tiered reverse index: decoded protocol
        identity first, then ``(S/L fingerprint, byte_hash)``, then the
        S/L fingerprint alone. Returns ``None`` when the signal is not an
        already-assigned command.

        Replaces the old exact ``protocol`` + ``code`` string compare,
        which missed two real cases: native-path captures re-encode Pronto
        from jittered timings so the code string rarely matched, and the
        v0.3.4 byte-hash tiebreaker stores distinct codes that the string
        compare could not tell apart (B5, 2026-06-09 third-party review).
        The identity is returned (not a bare bool) so the v0.4.1
        assigned-state work can label the row; in v0.4.0 it is used only
        to suppress the re-press from the live feed.
        """
        return self._hair_store.match_command(
            decoded_fingerprint, signal_fingerprint, byte_hash, norm_fp
        )

    # -----------------------------------------------------------------
    # Rate limiting
    # -----------------------------------------------------------------

    def _new_press(
        self, signal: UnknownSignal, receiver_entity_id: str | None
    ) -> bool:
        """Is this capture a new press of the row, to count as a hit?

        Hits count presses, not receptions: a
        capture within ``HEARD_BY_PRESS_S`` of the press the row last
        counted, from a receiver that hasn't heard that press yet, is
        another receiver's copy of it. It still joins "heard by"
        (``_stamp_heard_by``), but adds no hit. A capture from a receiver
        that already heard the press, or after the window, is a new
        press; so is one naming no receiver. One receiver alone counts
        exactly as before.
        """
        now = time.monotonic()
        if receiver_entity_id:
            press = self._row_press.get(signal.id)
            if (
                press is not None
                and now - press[0] < HEARD_BY_PRESS_S
                and receiver_entity_id not in press[1]
            ):
                press[1].add(receiver_entity_id)
                return False
        self._row_press[signal.id] = (
            now, {receiver_entity_id} if receiver_entity_id else set()
        )
        if len(self._row_press) > 1024:
            self._row_press.pop(next(iter(self._row_press)))
        return True

    def _stamp_heard_by(
        self, signal: UnknownSignal, receiver_entity_id: str | None
    ) -> None:
        """Record which receivers heard this row's latest press.

        Stamped beside ``hit_count``. A capture within
        ``HEARD_BY_PRESS_S`` of the row's previous stamp is the same
        press heard by another receiver (or the same one again, while
        the button is held), so its receiver joins the list; a later
        capture is a new press and starts the list over. A legacy
        capture names no receiver and leaves the list as it is.
        """
        if not receiver_entity_id:
            return
        now = time.monotonic()
        last = self._heard_by_stamped.get(signal.id)
        self._heard_by_stamped[signal.id] = now
        current = signal.last_heard_by or []
        if last is not None and now - last < HEARD_BY_PRESS_S and current:
            if receiver_entity_id not in current:
                signal.last_heard_by = [*current, receiver_entity_id]
            return
        signal.last_heard_by = [receiver_entity_id]

    def _check_rate_limit(self, fingerprint: str) -> bool:
        """Return True if the event is within rate limits.

        Uses a sliding window of 1 second. Returns False (drop) if
        the fingerprint has exceeded ``SIGNAL_RATE_LIMIT_PER_SEC``.
        """
        now = time.monotonic()
        bucket = self._rate_buckets[fingerprint]

        # Purge timestamps older than 1 second.
        cutoff = now - 1.0
        while bucket and bucket[0] < cutoff:
            bucket.pop(0)

        if len(bucket) >= SIGNAL_RATE_LIMIT_PER_SEC:
            return False

        bucket.append(now)
        return True

    def _check_dismiss_push_rate(self, device_fingerprint: str) -> bool:
        """Return True if the dismiss-activity push is within rate limits.

        Mirrors :meth:`_check_rate_limit` shape but uses a separate bucket
        and the ``SIGNAL_WS_PUSH_RATE_LIMIT`` budget. The dismiss-activity
        bus event drives the Sniffer's Show Dismissed glow + dot indicator
        and only needs to fire a few times a second to be visible -- a
        held-down button on a dismissed remote does not need to broadcast
        every individual frame.
        """
        now = time.monotonic()
        bucket = self._dismiss_push_buckets[device_fingerprint]

        # Purge timestamps older than 1 second.
        cutoff = now - 1.0
        while bucket and bucket[0] < cutoff:
            bucket.pop(0)

        if len(bucket) >= SIGNAL_WS_PUSH_RATE_LIMIT:
            return False

        bucket.append(now)
        return True

    # -----------------------------------------------------------------
    # Repeat suppression
    # -----------------------------------------------------------------

    def _check_repeat(
        self,
        fingerprint: str,
        receiver_entity_id: str | None = None,
        byte_hash: str | None = None,
        decoded_fingerprint: str | None = None,
        *,
        press_cue: PressCue | None = None,
    ) -> bool:
        """Return True if the event is NOT a repeat (passes suppression).

        Suppresses duplicate signals within ``SIGNAL_REPEAT_SUPPRESS_MS``,
        keyed per receiver (v0.5.7) so the same press captured by two
        receivers is not dropped -- each receiver's captures suppress only
        their own. The signal side of the key is the STRONGEST identity
        tier the capture carries (v0.5.8 unified identity): two DIFFERENT
        sub-threshold buttons in quick succession (Sony red then green
        share an S/L fingerprint but differ in byte_hash) are both stored,
        while one button whose S/L fingerprint flips across the
        classification boundary between frames still suppresses correctly
        via its stable byte_hash. Known wrinkle (accepted): if one frame of
        a press decodes and the next frame's decode fails, the two frames
        key at different tiers and suppression misses between them -- the
        tiered store dedup still merges the rows, so the cost is live-feed
        noise only.

        A ``press_cue`` (GH #237) is the frame itself proving a new press:
        it passes inside the window and re-anchors it, so a quick double
        press counts twice. Without one, nothing here changes.
        """
        from .identity import SignalIdentity

        ident = SignalIdentity(decoded_fingerprint, byte_hash, fingerprint)
        key = (ident.strongest_key(), receiver_entity_id or "__legacy__")
        now = time.monotonic()
        last = self._last_seen_times.get(key)
        suppress_s = SIGNAL_REPEAT_SUPPRESS_MS / 1000.0

        if last is not None and (now - last) < suppress_s and press_cue is None:
            return False

        self._last_seen_times[key] = now
        return True

    # -----------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------

    def get_unknown_devices(
        self,
        include_dismissed: bool = False,
        min_hits: int | None = None,
        source: str | None = None,
    ) -> list[UnknownDevice]:
        """Return unknown devices in manual display order.

        Ordered by the persisted ``order`` field (ascending; lower sorts
        higher), not by hit_count. Newly-discovered remotes are inserted
        on top via ``SignalStore.add_device`` and stay there until the
        user drags them.

        The min_hits noise filter only applies to the sniffed slice
        (source is "sniffed" or None, the mixed-list default). An
        explicit non-sniffed source (manual/plucked/echo) skips it --
        those remotes are authored by hand, not accumulated by RF/IR
        hits, so hit_count is zero on all of them by nature (punch
        list item 1, signpost 3 bench round, 2026-08-17).

        Args:
            include_dismissed: Include dismissed devices in results.
            min_hits: Minimum hit_count to include when the noise
                filter applies. Defaults to ``SIGNAL_CLUSTER_THRESHOLD``.
                Pass ``0`` to include all regardless of source.
            source: If given (``"sniffed"``, ``"manual"``,
                ``"plucked"``, or ``"echo"``), return only devices of
                that source. Lets the Sniffer/Clipper/Plucker/Mirror
                tabs each request their own slice. ``None`` returns
                all sources, noise-filtered same as before.
        """
        if min_hits is None:
            min_hits = SIGNAL_CLUSTER_THRESHOLD

        devices = self._signal_store.get_all_devices()
        if not include_dismissed:
            devices = [d for d in devices if not d.dismissed]
        # Noise filter only makes sense for hit-accumulated (sniffed)
        # remotes. An explicit non-sniffed source (manual/plucked/echo)
        # skips it -- those are authored by hand and have hit_count 0
        # by nature, so the filter would zero them out every time.
        if min_hits > 0 and source in (None, "sniffed"):
            devices = [d for d in devices if d.hit_count >= min_hits]
        if source is not None:
            devices = [d for d in devices if d.source == source]

        return sorted(devices, key=lambda d: d.order)

    def get_unknown_device(self, device_id: str) -> UnknownDevice | None:
        """Return a single unknown device by ID."""
        return self._signal_store.get_device(device_id)

    def dismiss_device(self, device_id: str) -> bool:
        """Mark a device as dismissed.

        Adds the device fingerprint to the persistent dismiss list
        and sets the dismissed flag on the device record.
        """
        device = self._signal_store.get_device(device_id)
        if device is None:
            return False
        device.dismissed = True
        self._signal_store.add_dismissed(device.fingerprint)
        self._signal_store.schedule_save()
        return True

    def undismiss_device(self, device_id: str) -> bool:
        """Remove dismissed status from a device."""
        device = self._signal_store.get_device(device_id)
        if device is None:
            return False
        device.dismissed = False
        self._signal_store.remove_dismissed(device.fingerprint)
        self._signal_store.schedule_save()
        return True

    async def assign_signal(
        self,
        device_id: str,
        signal_id: str,
        hair_device_id: str,
        command_name: str,
        command_category: str,
        send_count: int | None = None,
        repeat_count: int | None = None,
        send_spacing_ms: int | None = None,
        set_send_spacing: bool = False,
    ) -> dict[str, Any]:
        """Assign an unknown signal as a named command on a HAIR device.

        Uses lock-first pattern with structured return. Rolls back cleanly
        on any failure. The signal is identified by its stable id, not its
        fingerprint, which is not unique on a remote (see UnknownSignal.id).

        Returns dict with ``success``, ``command_id``, or ``error``/``code``.
        """
        from .models import CaptureResult, CommandCategory

        async with self._lock:
            # Validate source.
            unknown_device = self._signal_store.get_device(device_id)
            if unknown_device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Unknown device not found"}
            signal = unknown_device.get_signal_by_id(signal_id)
            if signal is None:
                return {"success": False, "code": "signal_not_found",
                        "error": "Signal not found on device"}
            refused = _rolling_refusal(signal, self._signal_store)
            if refused is not None:
                return refused

            # Validate target.
            hair_device = self._hair_store.get_device(hair_device_id)
            if hair_device is None:
                return {"success": False, "code": "target_not_found",
                        "error": "Target HAIR device not found"}

            # Build IRCommand from the signal. The signal is COPIED into
            # the device and intentionally LEFT in the unknown catalog so
            # it can be assigned again -- to other devices or as other
            # commands. Only an explicit Delete / Dismiss / Clear All
            # removes it. No duplicate guard: assigning the same signal
            # more than once is the user's prerogative.
            capture = CaptureResult(
                protocol=signal.protocol,
                code=signal.code,
                raw_timings=list(signal.raw_timings),
                frequency=signal.frequency,
            )
            try:
                category = CommandCategory(command_category)
            except ValueError:
                category = CommandCategory.CUSTOM
            ir_command = capture.to_command(command_name, category)
            _apply_signal_provenance(
                ir_command, signal,
                send_count=send_count,
                repeat_count=repeat_count,
                send_spacing_ms=send_spacing_ms,
                set_send_spacing=set_send_spacing,
            )

            hair_device.add_command(ir_command, placement="top")
            command_id = ir_command.id
            try:
                await self._hair_store.async_save()
            except Exception:
                hair_device.remove_command(command_id)
                _LOGGER.exception("Failed to save HAIR store during assign")
                return {"success": False, "code": "save_failed",
                        "error": "Failed to save command"}

        # Assignment set for this signal changed -- notify other browser tabs
        # so the green Assign badge / trigger dot refresh live (v0.5.7). Fired
        # outside the lock; the payload is fingerprint-only.
        self._hass.bus.async_fire(
            EVENT_SIGNAL_UPDATED, {"signal_fingerprint": signal.fingerprint}
        )
        return {"success": True, "command_id": command_id}

    async def assign_to_new_device(
        self,
        device_id: str,
        signal_id: str,
        device_name: str,
        device_type: str,
        emitter_entity_ids: list[str],
        command_name: str,
        command_category: str,
        send_count: int | None = None,
        repeat_count: int | None = None,
        send_spacing_ms: int | None = None,
        set_send_spacing: bool = False,
    ) -> dict[str, Any]:
        """Create a new HAIR device and assign the signal in one atomic op.

        HA device registry and entity creation happen only after both
        stores have persisted successfully, preventing phantom devices.

        Returns dict with ``success``, ``command_id``, ``device_id``,
        or ``error``/``code``.
        """
        from .models import (
            CaptureResult,
            CommandCategory,
            DeviceType,
            IRDevice,
        )

        async with self._lock:
            # Validate source signal.
            unknown_device = self._signal_store.get_device(device_id)
            if unknown_device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Unknown device not found"}
            signal = unknown_device.get_signal_by_id(signal_id)
            if signal is None:
                return {"success": False, "code": "signal_not_found",
                        "error": "Signal not found on device"}
            refused = _rolling_refusal(signal, self._signal_store)
            if refused is not None:
                return refused

            # Validate device type.
            try:
                dtype = DeviceType(device_type)
            except ValueError:
                return {"success": False, "code": "invalid_device_type",
                        "error": f"Invalid device type: {device_type}"}

            # Build IRCommand.
            capture = CaptureResult(
                protocol=signal.protocol,
                code=signal.code,
                raw_timings=list(signal.raw_timings),
                frequency=signal.frequency,
            )
            try:
                category = CommandCategory(command_category)
            except ValueError:
                category = CommandCategory.CUSTOM
            ir_command = capture.to_command(command_name, category)
            _apply_signal_provenance(
                ir_command, signal,
                send_count=send_count,
                repeat_count=repeat_count,
                send_spacing_ms=send_spacing_ms,
                set_send_spacing=set_send_spacing,
            )

            # Create device in memory (NOT persisted yet).
            new_device = IRDevice(
                name=device_name,
                device_type=dtype,
                emitter_entity_ids=list(emitter_entity_ids),
            )
            new_device.add_command(ir_command)
            command_id = ir_command.id
            new_device_id = new_device.id

            # Add to HAIRStore in memory. The source signal is COPIED into
            # the new device and intentionally LEFT in the unknown catalog
            # so it stays assignable. Only an explicit Delete / Dismiss /
            # Clear All removes it.
            self._hair_store.add_device(new_device)

            try:
                await self._hair_store.async_save()
            except Exception:
                # Rollback: drop the unsaved device.
                self._hair_store.remove_device(new_device_id)
                _LOGGER.exception(
                    "Failed to save HAIR store during assign-new-device"
                )
                return {"success": False, "code": "save_failed",
                        "error": "Failed to save new device"}

        # HAIR store persisted -- safe to register in HA now.
        # (Outside the lock since HA registry ops don't touch our stores.)
        # Notify other tabs that this signal's assignment set changed (v0.5.7).
        self._hass.bus.async_fire(
            EVENT_SIGNAL_UPDATED, {"signal_fingerprint": signal.fingerprint}
        )
        return {
            "success": True,
            "command_id": command_id,
            "device_id": new_device_id,
            "device": new_device,
        }

    async def delete_signal(
        self, device_id: str, signal_id: str
    ) -> dict[str, Any]:
        """Delete a single signal from an unknown device.

        Identified by stable id (fingerprints are not unique on a remote).
        Fires ``hair_signal_removed`` on success. Removes the parent
        unknown device if no signals remain.

        Returns dict with ``success`` or ``error``/``code``.
        """
        async with self._lock:
            unknown_device = self._signal_store.get_device(device_id)
            if unknown_device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Unknown device not found"}
            doomed = unknown_device.get_signal_by_id(signal_id)
            if not unknown_device.remove_signal_by_id(signal_id):
                return {"success": False, "code": "signal_not_found",
                        "error": "Signal not found on device"}
            # Deleted is deleted: the row leaves the sticky index too, so
            # the next press of that button files fresh under the current
            # rules. This is the user-controlled re-file.
            if doomed is not None:
                self._signal_store.forget_signal(doomed)

            device_emptied = not unknown_device.signals
            if device_emptied:
                self._signal_store.remove_device(device_id)
                self._forget_gone_cards()

            try:
                await self._signal_store.async_save()
            except Exception:
                # Best-effort restore.
                _LOGGER.exception("Failed to save after signal deletion")
                return {"success": False, "code": "save_failed",
                        "error": "Failed to save after deletion"}

        # Fire event outside lock.
        self._hass.bus.async_fire(EVENT_SIGNAL_REMOVED, {
            "device_id": device_id,
            "signal_id": signal_id,
            "device_removed": device_emptied,
        })
        return {"success": True, "device_removed": device_emptied}

    async def test_signal(
        self, signal_id: str, emitter_entity_id: str
    ) -> dict[str, Any]:
        """Send an unknown signal through an emitter for user verification.

        Signal identified by stable id (fingerprints are not unique).
        Returns structured result dict with ``success`` and error details.
        """
        # Validate emitter entity exists.
        state = self._hass.states.get(emitter_entity_id)
        if state is None:
            return {"success": False, "code": "entity_not_found",
                    "error": f"Entity {emitter_entity_id} not found"}

        # Find the signal across all devices.
        signal = None
        for device in self._signal_store.get_all_devices():
            signal = device.get_signal_by_id(signal_id)
            if signal is not None:
                break

        if signal is None:
            return {"success": False, "code": "signal_not_found",
                    "error": "Signal not found"}

        # A radio row goes through its own path (RF send, T1).
        if is_rf(signal):
            return await self._test_radio(signal, emitter_entity_id)

        # Lazy imports: infrared component only available at runtime on HA 2026.4+.
        from homeassistant.components.infrared import (
            async_send_command as ir_send,
        )

        from .ir_command import build_command, build_decoded_command

        # Prefer canonical encode-from-decoded when the signal carries a
        # decoded protocol identity, so the catalog-signal Test path (Sniffer
        # / Clipper / Plucker) transmits clean library-encoded timings rather
        # than replaying captured (receiver-distorted) ones. Mirrors
        # device_manager.async_send_command. Falls back to Pronto/raw replay
        # when undecodable.
        # ``not signal.tx_force_raw`` mirrors the device gate at
        # device_manager.async_send_command (Highlights, GH #78). Without
        # it the Sniffer and Clipper Test still re-encodes, and this is
        # where a user first meets the problem: kno-te pasted a working
        # Pronto into the Clipper, tested it, got nothing, and reasonably
        # concluded the code was wrong. It was the re-encode.
        # The catalog-signal half of the coverage gate (GH #134), the
        # same clause the device send path carries. This is the Test
        # button, and a Test that re-encodes from a false decode is the
        # bench moment where somebody concludes the code is wrong.
        ir_cmd = None
        if (
            signal.decoded_fingerprint
            and not signal.tx_force_raw
            and signal.decode_covers is not False
            and carrier_allows_rebuild(
                signal.decoded_protocol, signal.frequency
            )
        ):
            extras = signal.decoded_extras
            if extras and int(extras.get("counter", 0)) & 0x3 == 3:
                # Never send the Dyson counter 3 (GH #33): a row stored
                # with it starts the handset's cycle again at 0.
                extras["counter"] = 0
            ir_cmd = build_decoded_command(
                signal.decoded_protocol,
                signal.decoded_address,
                signal.decoded_command,
                repeat_count=signal.repeat_count or 0,
                decoded_extras=extras,
            )
        decoded_tx = ir_cmd is not None
        if ir_cmd is None:
            try:
                ir_cmd = build_command(
                    protocol=signal.protocol,
                    code=signal.code,
                    raw_timings=signal.raw_timings,
                    frequency=carrier_or_default(signal.frequency),
                    repeat_count=signal.repeat_count or 0,
                )
            except ValueError as exc:
                return {"success": False, "code": "no_signal_data",
                        "error": str(exc)}

        # A NON-MODULATED CODE IS REFUSED HERE TOO (item 6, review
        # round 2 finding 1). The device broadcast path has asked this
        # since item 6 landed; the Test button did not, so a ``0100``
        # row assigned to a device could be tested onto a blaster that
        # modulates whatever it is handed, and the panel would report
        # the send as a success. Both paths ask the same helper now,
        # before anything is audited or transmitted.
        from .send_plan import emitter_platform as _emitter_platform
        from .send_plan import refuse_unmodulated

        refusal = refuse_unmodulated(
            ir_cmd, _emitter_platform(self._hass, emitter_entity_id)
        )
        if refusal is not None:
            return {
                "success": False,
                "code": "no_carrier",
                "error": (
                    f"{emitter_entity_id} {refusal}, and HAIR will not send "
                    "one with a carrier it was not given"
                ),
            }

        # Honor the signal's whole-frame send_count, mirroring
        # device_manager.async_send_command: transmit the built Command N times
        # with SEND_REPEAT_GAP between so the receiver registers them as
        # distinct presses. send_count defaults to 1.
        send_count = max(1, signal.send_count or 1)
        # The two-path split, on one emitter (send spacing, GH #151).
        # A signal with no stored spacing gets no plan and runs the loop
        # below exactly as it always ran.
        from .ir_command import TERMINATOR_SPACE_US, block_duration_us
        from .send_plan import (
            effective_spacing_ms,
            emitter_platform,
            plan_send,
            silence_us,
        )

        block_us = block_duration_us(ir_cmd.get_raw_timings())
        # Read for the block being sent now (see effective_spacing_ms).
        spacing_ms = effective_spacing_ms(
            signal.send_spacing_ms,
            ir_cmd,
            send_count,
            signal.send_spacing_block_us,
        )
        plan = plan_send(
            ir_cmd,
            send_count,
            spacing_ms,
            emitter_platform(self._hass, emitter_entity_id),
        )
        if plan is None:
            air_s = (
                send_count * (block_us + TERMINATOR_SPACE_US) / 1_000_000
                + (send_count - 1) * SEND_REPEAT_GAP
            )
            burst: tuple[int, int] | None = None
        else:
            air_s = plan.air_s
            burst = (send_count, silence_us(block_us, spacing_ms))
        # The Mirror (v0.6.6): a catalog test is a send; audit it and arm
        # echo attribution BEFORE transmitting so the emitter's state
        # beacon and the loopback capture both attribute here.
        # Provenance label for the Mirror row. "Manual test send" per the
        # owner's bench ruling (was "Catalog test" during the build; the
        # frontend still parses the old prefix for rows persisted before
        # the rename).
        label = (
            f"Manual test send: {signal.alias}" if signal.alias
            else "Manual test send"
        )
        self.record_send(
            ir_cmd, label, [emitter_entity_id],
            decoded_fingerprint=signal.decoded_fingerprint,
            # The effective knobs for THIS test send. send_count is the
            # loop bound resolved just above; it never reaches ir_cmd.
            send_count=send_count,
            # The dittos that go out: the rebuilt command's (0 on a
            # protocol that repeats whole frames, #358), and none for a
            # code sent as captured, whose repeats are in its bytes.
            repeat_count=(
                (getattr(ir_cmd, "repeat_count", 0) or 0) if decoded_tx else 0
            ),
            # How long the air is busy, and the shape it is busy with.
            air_s=air_s,
            burst=burst,
        )
        # Route through the transmit gate: the frontend fires one test
        # call per selected emitter concurrently, and without the gate
        # both blasters key up at once -- the superimposed hybrid fails
        # the echo claim and mints a junk Sniffer row (see tx_gate).
        from .ir_command import TerminatedCommand
        from .tx_gate import gated_send

        try:
            if plan is None:
                # OLD SIGNAL: today's path, line for line. One
                # terminated frame per call, SEND_REPEAT_GAP between.
                # GH #98: same bounded trailing terminator as the
                # device broadcast path -- the wire copy only.
                wire_cmd = TerminatedCommand(ir_cmd)
                for i in range(send_count):
                    if i:
                        await asyncio.sleep(SEND_REPEAT_GAP)
                    await asyncio.wait_for(
                        gated_send(
                            self._hass, emitter_entity_id, wire_cmd, ir_send
                        ),
                        timeout=ASSIGN_SERVICE_TIMEOUT_S,
                    )
            else:
                # NEW SIGNAL: the whole burst in as few calls as the
                # emitter's cap allows. Only the last chunk is
                # terminated; the others end on their own seam silence,
                # which a terminator would clamp away.
                _LOGGER.debug(
                    "Test %s via %s: %s, %d call(s), %.3fs of air",
                    label, emitter_entity_id,
                    "exact" if plan.exact else "incapable",
                    plan.chunks, plan.air_s,
                )
                for index, call in enumerate(plan.calls):
                    if index and plan.sleep_s > 0:
                        await asyncio.sleep(plan.sleep_s)
                    wire_cmd = (
                        TerminatedCommand(call.command)
                        if call.terminate
                        else call.command
                    )
                    await asyncio.wait_for(
                        gated_send(
                            self._hass, emitter_entity_id, wire_cmd, ir_send,
                            air_s=call.air_s,
                        ),
                        timeout=ASSIGN_SERVICE_TIMEOUT_S,
                    )
        except (TimeoutError, asyncio.TimeoutError, asyncio.CancelledError):  # noqa: UP041
            return {"success": False, "code": "send_timeout",
                    "error": "Emitter timed out"}
        except Exception as exc:
            return {"success": False, "code": "send_failed",
                    "error": f"Emitter did not respond: {exc}"}

        # RC-5-family toggle state (v0.6.0): mirror
        # device_manager.async_send_command -- one Test is one logical
        # press, flipped once after a fully successful send. Fingerprint
        # excludes toggle, so the catalog row's identity is unchanged.
        # Per-press protocol state advances on catalog Test too, so a
        # bench test press behaves like a real press (RC-5 toggles flip;
        # the Dyson counter steps in the handset's order 0, 2, 1 and
        # never sends 3 -- GH #33). A catalog row belongs to no device,
        # so its counter stays its own; ``dyson_counter`` has why.
        if decoded_tx and signal.decoded_extras:
            advanced = False
            if "toggle" in signal.decoded_extras:
                signal.decoded_extras["toggle"] = (
                    int(signal.decoded_extras["toggle"]) ^ 1
                )
                advanced = True
            if "counter" in signal.decoded_extras:
                from .dyson_counter import next_counter

                signal.decoded_extras["counter"] = next_counter(
                    signal.decoded_extras["counter"]
                )
                advanced = True
            if advanced:
                await self._signal_store.async_save()

        return {"success": True}

    def clear_all(self, source: str | None = None) -> None:
        """Wipe the unknown signal catalog.

        ``source=None`` clears everything. Passing ``"sniffed"`` or
        ``"manual"`` clears only that source, so the Sniffer and Clips
        tabs each clear their own world.
        """
        self._signal_store.clear_all(source)
        self._forget_gone_cards()
        self._signal_store.schedule_save()

    # -----------------------------------------------------------------
    # Clips (manual remotes / signals)
    # -----------------------------------------------------------------

    async def create_manual_remote(self, name: str) -> UnknownDevice:
        """Create a new clipped (manual) remote.

        Manual remotes get a synthetic device fingerprint (``manual:<id>``)
        so live sniffed signals can never group into them -- the captured
        and pasted pipelines stay isolated.
        """
        label = (name or "").strip() or "Clipped Remote"
        now_iso = datetime.now(UTC).isoformat()
        async with self._lock:
            device = UnknownDevice(
                label=label,
                source="manual",
                first_seen=now_iso,
                last_seen=now_iso,
                hit_count=0,
            )
            device.fingerprint = f"manual:{device.id}"
            self._signal_store.add_device(device)
            await self._signal_store.async_save()
        return device

    async def create_manual_signal(
        self,
        device_id: str,
        pronto: str,
        alias: str = "",
        repeat_count: int | None = None,
        send_count: int | None = None,
        tx_force_raw: bool | None = None,
        send_spacing_ms: int | None = None,
        send_spacing_block_us: Any = None,
        set_send_spacing_block: bool = False,
    ) -> dict[str, Any]:
        """Add a manually-pasted Pronto signal to a clipped remote.

        Validates the Pronto server-side (defense in depth -- the frontend
        validates too). Returns a structured dict with ``success`` and the
        new signal record, or ``error``/``code``.
        """
        result = validate_pronto(pronto)
        if not result.valid:
            return {
                "success": False,
                "code": "invalid_pronto",
                "error": (
                    result.errors[0] if result.errors else "Invalid Pronto code"
                ),
            }

        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Clipped remote not found"}
            if device.source != "manual":
                return {"success": False, "code": "not_manual",
                        "error": "Can only add signals to a clipped remote"}

            now_iso = datetime.now(UTC).isoformat()
            code = result.normalized
            # Identity on the CANONICAL (wire) form -- a pasted file
            # Pronto and the same code off the air must land on one
            # identity (identity.py's canonical-form block). The stored
            # ``code`` stays exactly as pasted.
            sig_fp = canonical_fingerprint("PRONTO", code, [])
            byte_hash = canonical_byte_hash(code)
            from .ir_command import ProntoCommand

            # Decode-on-paste: mirror the Sniffer capture path so a pasted NEC
            # code transmits canonical re-encoded timings instead of the
            # quantized Pronto. Guarded; a non-NEC or unreadable code stays
            # Pronto-only. Timings are computed only to feed the decoder --
            # raw_timings stays [] (TX uses decoded_*, not raw). Runs BEFORE
            # the duplicate guard so the guard sees the full tiered identity.
            try:
                decode_raw = ProntoCommand(code).get_raw_timings()
            except Exception:
                decode_raw = None
            identity = try_decode_identity(decode_raw)
            decoded_protocol = identity.protocol if identity else None
            decoded_address = identity.address if identity else None
            decoded_command = identity.command if identity else None
            decoded_fingerprint = identity.fingerprint if identity else None
            decoded_extras = (
                dict(identity.extras) if identity and identity.extras else None
            )

            # Reject a paste of a signal already on this remote. The match
            # is the tiered identity rule (decoded > byte_hash > S/L
            # fingerprint): a genuinely different code that merely shares an
            # S/L fingerprint (e.g. Panasonic, TCL, Sony) differs at the
            # byte level and is allowed through as a distinct signal, while
            # a jittered copy of an existing button is refused even when its
            # coarse fingerprint flipped across the classification boundary.
            # The Sniffer dedupes the same way on capture.
            if device.get_signal(sig_fp, byte_hash, decoded_fingerprint) is not None:
                return {
                    "success": False,
                    "code": "duplicate_signal",
                    "error": "This signal is already on this remote",
                }
            frequency = (
                round(result.frequency_khz * 1000)
                if result.frequency_khz
                else DEFAULT_CARRIER_FREQUENCY
            )
            signal = UnknownSignal(
                fingerprint=sig_fp,
                byte_hash=byte_hash,
                decoded_protocol=decoded_protocol,
                decoded_address=decoded_address,
                decoded_command=decoded_command,
                decoded_fingerprint=decoded_fingerprint,
                decoded_extras=(
                    dict(decoded_extras) if decoded_extras else None
                ),
                protocol="PRONTO",
                code=code,
                raw_timings=[],
                frequency=frequency,
                hit_count=1,
                first_seen=now_iso,
                last_seen=now_iso,
                source="manual",
                alias=(alias or "").strip(),
            )
            # Create-time TX knobs from the editor (clamped). Absent -> the
            # dataclass defaults apply (repeat_count=DEFAULT_REPEAT_COUNT,
            # send_count=1).
            if repeat_count is not None:
                signal.repeat_count = max(0, min(int(repeat_count), MAX_DITTO_COUNT))
            if send_count is not None:
                signal.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))
            if tx_force_raw is not None:
                signal.tx_force_raw = bool(tx_force_raw)
            # A paste the rebuild would not reproduce is sent as written
            # (GH #325), whatever the editor's toggle said on create; the
            # user can still turn it off on the saved row.
            if not rebuild_reproduces(identity, frequency):
                signal.tx_force_raw = True
            # The door has already validated this against the bounds, the
            # air-time cap and the install's emitters, and hands over None
            # for anything that should stay an old row (GH #151).
            signal.send_spacing_ms = send_spacing_ms
            from .send_plan import store_spacing_block

            store_spacing_block(
                signal, None,
                block_us=send_spacing_block_us,
                block_given=set_send_spacing_block,
            )
            # New signal goes on top so the just-added clip surfaces.
            device.signals.insert(0, signal)
            # Indexed but never consulted for a paste: the Clipper files
            # where the user said. Indexing it means a later press of the
            # same code lands on this row instead of minting a second.
            self._signal_store.index_signal(device, signal)
            device.last_seen = now_iso
            device.settle_medium()  # GH #339
            await self._signal_store.async_save()
        return {"success": True, "signal": signal.to_dict()}

    async def create_plucked_blaster(
        self, vendor_entity_id: str, appliance: str, name: str
    ) -> UnknownDevice:
        """Create a plucked blaster (one vendor entity + one appliance).

        Mirrors ``create_manual_remote``: a synthetic device fingerprint
        (``plucked:<id>``) keeps live sniffed signals from ever grouping into
        it. ``vendor_entity_id`` and ``appliance`` are set here and are
        immutable for the life of the blaster.
        """
        label = (name or "").strip() or "Plucked Blaster"
        now_iso = datetime.now(UTC).isoformat()
        async with self._lock:
            device = UnknownDevice(
                label=label,
                source="plucked",
                vendor_entity_id=vendor_entity_id,
                appliance=appliance,
                first_seen=now_iso,
                last_seen=now_iso,
                hit_count=0,
            )
            device.fingerprint = f"plucked:{device.id}"
            self._signal_store.add_device(device)
            await self._signal_store.async_save()
        return device

    async def create_plucked_signal(
        self,
        device_id: str,
        pronto: str,
        command_name: str,
        alias: str = "",
    ) -> dict[str, Any]:
        """Place a plucked Pronto signal directly onto a named blaster.

        Mirrors ``create_manual_signal`` but is guarded to plucked blasters,
        records the user-typed ``command_name`` as ``plucked_command_name``,
        and tags the signal ``source="plucked"``. Validates the Pronto and
        rejects a duplicate already on the blaster. Placement is by
        ``device_id``; nothing is fingerprint-grouped and nothing reaches
        the Sniffer feed.

        The signal itself is built by ``_mint_plucked_signal``, which the
        bulk store-read path uses too, so both doors compute identity
        identically.
        """
        result = validate_pronto(pronto)
        if not result.valid:
            return {
                "success": False,
                "code": "invalid_pronto",
                "error": (
                    result.errors[0] if result.errors else "Invalid Pronto code"
                ),
            }

        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Plucked blaster not found"}
            if device.source != "plucked":
                return {"success": False, "code": "not_plucked",
                        "error": "Can only add plucked signals to a plucked blaster"}
            # A remote read from a learned-code store has no vendor
            # entity or appliance, so nothing was replayed by name to
            # land here: its codes come from the store, and new ones
            # come the same way.
            if device.store_integration is not None:
                return {
                    "success": False,
                    "code": "store_remote",
                    "error": (
                        "This remote was read from a learned-code store. "
                        "Add the code there, then pluck the store again."
                    ),
                }

            now_iso = datetime.now(UTC).isoformat()
            frequency = (
                round(result.frequency_khz * 1000)
                if result.frequency_khz
                else DEFAULT_CARRIER_FREQUENCY
            )
            signal = _mint_plucked_signal(
                result.normalized, frequency, command_name, alias, now_iso
            )
            # Tiered duplicate guard (matches the paste/edit/capture paths):
            # a re-encoding of an already-plucked command is refused even
            # when it bins or classifies differently, so the load-time heal
            # never has to merge (and thereby delete) a plucked row later.
            if device.get_signal(
                signal.fingerprint, signal.byte_hash, signal.decoded_fingerprint
            ) is not None:
                return {
                    "success": False,
                    "code": "duplicate_signal",
                    "error": "This signal is already on this blaster",
                }
            device.signals.insert(0, signal)
            self._signal_store.index_signal(device, signal)
            device.last_seen = now_iso
            device.settle_medium()  # GH #339
            await self._signal_store.async_save()
        return {"success": True, "signal": signal.to_dict()}

    async def import_learned_store(
        self,
        *,
        integration: str,
        store_id: str,
        friendly_name: str,
        kind: str,
        codes: list[Any],
        shape: str = SHAPE_PACKET_MAP,
    ) -> dict[str, Any]:
        """Place a learned-code store, or part of one, onto plucked remotes.

        One subdevice becomes one plucked remote, one command becomes one
        named signal, and the store itself gets a record so the Devices
        tab can show where these came from. It all happens under one lock
        and ends in one save: a store with hundreds of codes is one write,
        not hundreds.

        ``shape`` is the store's own shape, from the provider row, and
        it decides one thing: what a new remote is CALLED. A packet-map
        store has a real subdevice level, so its remotes are named
        "<store>: <subdevice>". A flat code list has no subdevice level
        at all -- the whole library is one remote, and the value in
        ``store_subdevice`` is a record inside the file that reads
        "OpenIRBlaster" on every install, so pinning it to the label
        produced remotes called "Den Blaster: OpenIRBlaster". Those are
        named after the store alone. The KEY is untouched by this: a
        remote is still found by (integration, store id, subdevice), so
        a store plucked under the old name is still the same remote on a
        re-pluck and no duplicate appears.

        RE-PLUCK IS THE SAME CALL, and that is the whole design. Remotes
        are found by (integration, store id, subdevice) rather than minted
        blind, and every code goes through the same tiered duplicate guard
        the single-signal path uses, so a second import adds nothing,
        renames nothing, loses no alias, and reports what it found instead
        (``already_present``). There is no separate refresh path to keep
        in step with this one.

        Receipts are counted, never swallowed: a radio code HAIR cannot
        read, a code with no usable timings, and a code that will not
        validate each land in their own counter so the landing summary
        can say what happened to them. Nothing unconvertible is ever
        invented into a code.

        A radio code the reader can read (``code.rf_code``) becomes a
        radio row on the same remote as its sub-device's infrared codes,
        written by ``rf_paste.apply_code`` exactly as a Clipper paste of
        the same code is, so the plucked row, the pasted row and the
        heard press share one identity. A rolling code is filed by its
        fixed part and is never sent (``rf_send`` refuses it, as it does
        everywhere). ``signals`` counts both media; ``rf_imported`` and
        ``rf_rolling`` say how many of them are radio, and rolling;
        ``washed`` and ``kept_raw`` are infrared only.

        ``codes`` may be one sub-device's (the Plucker's ghosts) or the
        whole store's; nothing here tells them apart. ``device_ids`` in
        the summary lists the remotes the codes landed on, new or
        already there, in the order first reached.
        """
        from . import rf_paste
        from .learned_code_stores import RECEIPT_RF

        summary: dict[str, Any] = {
            "remotes": 0,
            "signals": 0,
            "washed": 0,
            "kept_raw": 0,
            "toggle_pairs": 0,
            "rf_imported": 0,
            "rf_rolling": 0,
            "rf_receipted": 0,
            "no_timings": 0,
            "already_present": 0,
        }
        now_iso = datetime.now(UTC).isoformat()
        # (subdevice, kind) -> device id, first reached first. A store's
        # infrared and radio codes under one name land on two cards, one
        # of each kind (GH #339).
        touched: dict[tuple[str, str], str] = {}

        async with self._lock:
            # Existing remotes for THIS store, by subdevice and kind. Built
            # once rather than searched per code: a big Broadlink store is
            # hundreds of codes across a handful of subdevices. A card left
            # holding both kinds by an older pluck is split first, so a
            # re-pluck lands on the same two cards.
            by_key: dict[tuple[str, str], UnknownDevice] = {}
            for device in list(self._signal_store.get_all_devices()):
                if (
                    device.source == "plucked"
                    and device.store_integration == integration
                    and device.store_id == store_id
                ):
                    half = self._signal_store.split_plucked_card(
                        device, self._hair_store
                    )
                    device.settle_medium()
                    for card in (device, half):
                        if card is None:
                            continue
                        kind = MEDIUM_RF if card.medium == MEDIUM_RF else MEDIUM_IR
                        by_key.setdefault((card.store_subdevice or "", kind), card)

            def remote_for(code: Any, kind: str) -> UnknownDevice:
                """The plucked remote for a code's sub-device and kind,
                made once. Both of a sub-device's cards keep its name;
                their kinds tell them apart."""
                key = (code.subdevice or "", kind)
                device = by_key.get(key)
                if device is None:
                    device = UnknownDevice(
                        label=_plucked_remote_label(
                            friendly_name, code.subdevice, shape
                        ),
                        source="plucked",
                        store_integration=integration,
                        store_id=store_id,
                        store_subdevice=code.subdevice,
                        first_seen=now_iso,
                        last_seen=now_iso,
                        hit_count=0,
                        medium=kind,
                    )
                    # Synthetic fingerprint, same as every other plucked
                    # or clipped remote: live sniffed signals must never
                    # group into a remote that was never heard.
                    device.fingerprint = f"plucked:{device.id}"
                    self._signal_store.add_device(device)
                    by_key[key] = device
                touched.setdefault(key, device.id)
                return device

            for code in codes:
                rf_code = getattr(code, "rf_code", None)
                if rf_code is not None and code.receipt_kind is None:
                    rf = rf_paste.validate(rf_code)
                    if not rf["ok"]:
                        # The reader read it; this should not fire. A
                        # receipt, not a silent drop.
                        summary["rf_receipted"] += 1
                        continue
                    device = remote_for(code, MEDIUM_RF)
                    signal = UnknownSignal(
                        fingerprint=rf["fingerprint"],
                        byte_hash=rf["frame_hash"],
                        protocol=RF_PROTOCOL,
                        code=None,
                        raw_timings=[],
                        hit_count=1,
                        first_seen=now_iso,
                        last_seen=now_iso,
                        source="plucked",
                        alias=code.command_name.strip(),
                        plucked_command_name=code.command_name,
                    )
                    rf_paste.apply_code(signal, rf)
                    summary["signals"] += 1
                    summary["rf_imported"] += 1
                    if rf.get("rf_rolling"):
                        summary["rf_rolling"] += 1
                    if code.is_toggle_alt:
                        summary["toggle_pairs"] += 1
                    if device.get_signal(
                        signal.fingerprint,
                        signal.byte_hash,
                        signal.decoded_fingerprint,
                    ) is not None:
                        summary["already_present"] += 1
                        continue
                    device.signals.insert(0, signal)
                    self._signal_store.index_signal(device, signal)
                    device.last_seen = now_iso
                    continue
                if code.receipt_kind == RECEIPT_RF:
                    summary["rf_receipted"] += 1
                    continue
                if code.receipt_kind is not None or not code.pronto:
                    summary["no_timings"] += 1
                    continue
                result = validate_pronto(code.pronto)
                if not result.valid:
                    # Defense in depth. The reader built this Pronto, so
                    # this should not fire; if it ever does, it is a
                    # receipt and not a silent drop.
                    summary["no_timings"] += 1
                    _LOGGER.debug(
                        "Learned-code store %s: %s/%s did not validate (%s)",
                        store_id, code.subdevice, code.command_name,
                        result.errors[0] if result.errors else "invalid",
                    )
                    continue

                device = remote_for(code, MEDIUM_IR)

                frequency = (
                    round(result.frequency_khz * 1000)
                    if result.frequency_khz
                    else DEFAULT_CARRIER_FREQUENCY
                )
                # The alias is seeded from the command name, and that
                # is not decoration: the catalog row renders the ALIAS,
                # falling back to S/L diamonds, so without this a store
                # import is a wall of anonymous rows even though every
                # name arrived intact. The replay path gets the same
                # effect from its dialog, which seeds suggested_alias
                # from the name the user types; a store read has no
                # dialog, so it seeds here. The user can rename freely
                # afterwards and a re-pluck will not undo it.
                signal = _mint_plucked_signal(
                    result.normalized,
                    frequency,
                    code.command_name,
                    code.command_name,
                    now_iso,
                )
                summary["signals"] += 1
                # THE WASH: a code the decoder can name transmits from
                # canonical timings, so it goes out cleaner than it was
                # learned. One that stays raw is not a failure, it is
                # just a code nothing in the registry speaks.
                if signal.decoded_fingerprint:
                    summary["washed"] += 1
                else:
                    summary["kept_raw"] += 1
                if code.is_toggle_alt:
                    summary["toggle_pairs"] += 1

                if device.get_signal(
                    signal.fingerprint,
                    signal.byte_hash,
                    signal.decoded_fingerprint,
                ) is not None:
                    summary["already_present"] += 1
                    continue
                device.signals.insert(0, signal)
                self._signal_store.index_signal(device, signal)
                device.last_seen = now_iso

            # A store name that now has a card of each kind says which is
            # which: "Living Room (IR)" and "Living Room (RF)".
            self._signal_store.label_plucked_pairs(integration, store_id)

            summary["remotes"] = len(touched)
            summary["device_ids"] = list(touched.values())
            self._signal_store.record_plucked_store(
                {
                    "integration": integration,
                    "store_id": store_id,
                    "friendly_name": friendly_name,
                    "kind": kind,
                    "last_plucked": now_iso,
                }
            )
            await self._signal_store.async_save()

        _LOGGER.info(
            "Plucked %s (%s): %d remotes, %d signals, %d washed, %d kept raw, "
            "%d toggle pairs, %d radio (%d rolling), %d radio unread, "
            "%d with no usable timings, %d already in the catalog",
            friendly_name or store_id,
            integration,
            summary["remotes"],
            summary["signals"],
            summary["washed"],
            summary["kept_raw"],
            summary["toggle_pairs"],
            summary["rf_imported"],
            summary["rf_rolling"],
            summary["rf_receipted"],
            summary["no_timings"],
            summary["already_present"],
        )
        return summary

    async def edit_signal_pronto(
        self,
        device_id: str,
        signal_id: str,
        pronto: str,
        alias: str | None = None,
        repeat_count: int | None = None,
        send_count: int | None = None,
        send_spacing_ms: int | None = None,
        set_send_spacing: bool = False,
        send_spacing_block_us: Any = None,
        set_send_spacing_block: bool = False,
    ) -> dict[str, Any]:
        """Edit a stored signal's Pronto in place, re-evaluated as a capture.

        Validates, locates the signal by ``id``, and re-derives every
        identity field from the new code -- frequency, raw timings (from the
        Pronto), S/L fingerprint, byte_hash, and ``decoded_*`` -- so an edited
        signal is indistinguishable from a freshly captured one and stays
        snappable. Rejects a code that collides with a *different* signal on
        the same remote (self excluded by id). When the S/L fingerprint
        changes, bound triggers are auto-rewired to the new identity.

        Returns ``{success, signal, triggers}`` where ``triggers`` is the
        rewire result (``{"rewired": [...], "skipped": [...]}``) so the caller
        can name the affected trigger(s) in a note.
        """
        result = validate_pronto(pronto)
        if not result.valid:
            return {
                "success": False,
                "code": "invalid_pronto",
                "error": (
                    result.errors[0] if result.errors else "Invalid Pronto code"
                ),
            }

        from .ir_command import ProntoCommand

        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Remote not found"}
            signal = device.get_signal_by_id(signal_id)
            if signal is None:
                return {"success": False, "code": "signal_not_found",
                        "error": "Signal not found"}
            # A radio row has no Pronto to edit: writing one would turn a
            # radio frame into an infrared code. Its code is edited by
            # edit_signal_rf (RF send, T3).
            if is_rf(signal):
                return {"success": False, "code": "wrong_medium_code",
                        "error": "A radio code is edited as a radio code, not Pronto"}

            code = result.normalized
            new_fp = canonical_fingerprint("PRONTO", code, [])
            new_byte_hash = canonical_byte_hash(code)

            # Re-evaluate the new code as a fresh capture: derive timings
            # from the Pronto and decode, so the signal stays first-class
            # and (on the Sniffer) snappable. Runs BEFORE the duplicate
            # guard so the guard sees the full tiered identity.
            try:
                raw = ProntoCommand(code).get_raw_timings()
            except Exception:
                raw = None
            identity = try_decode_identity(raw)
            decoded_protocol = identity.protocol if identity else None
            decoded_address = identity.address if identity else None
            decoded_command = identity.command if identity else None
            decoded_fingerprint = identity.fingerprint if identity else None
            decoded_extras = (
                dict(identity.extras) if identity and identity.extras else None
            )

            # Refuse a code a *different* signal on this remote already holds
            # (tiered identity, so a jittered re-paste of an existing button
            # is caught even when its coarse fingerprint flipped). Editing to
            # the identity the signal already has is allowed (it resolves to
            # this same signal, so no collision).
            existing = device.get_signal(new_fp, new_byte_hash, decoded_fingerprint)
            if existing is not None and existing.id != signal.id:
                return {
                    "success": False,
                    "code": "duplicate_signal",
                    "error": "Another signal on this remote already has that code",
                }

            old_fp = signal.fingerprint
            # Captured BEFORE the mutation below: a sub-threshold edit (Sony
            # code A to code B) changes only the byte_hash -- and rewire
            # needs the old byte-level AND decoded values to repoint
            # precisely (v0.5.8 unified identity).
            old_byte_hash = signal.byte_hash
            old_decoded_fingerprint = signal.decoded_fingerprint
            # The editor sends the code with every save, so only a code
            # that changed is judged; an untouched one keeps its flag.
            code_changed = normalized_pronto(signal.code) != code
            frequency = (
                round(result.frequency_khz * 1000)
                if result.frequency_khz
                else DEFAULT_CARRIER_FREQUENCY
            )

            # Re-derive identity from the new code. repeat_count, send_count,
            # and observed_repeat_count are TX knobs / capture observations,
            # NOT signal identity, so this re-derivation intentionally does NOT
            # touch them -- an edit preserves the user's tunings. Explicit
            # repeat_count / send_count args (from the editor Save) are applied
            # just below.
            signal.code = code
            signal.fingerprint = new_fp
            signal.byte_hash = new_byte_hash
            signal.raw_timings = list(raw) if raw else []
            signal.frequency = frequency
            signal.decoded_protocol = decoded_protocol
            signal.decoded_address = decoded_address
            signal.decoded_command = decoded_command
            signal.decoded_fingerprint = decoded_fingerprint
            signal.decoded_extras = decoded_extras
            # RE-DERIVED, not carried: these are different bytes now, so
            # the old verdict describes a code this row no longer holds.
            # The knob-only path above never reaches here, which is the
            # point -- editing Send times must not restate the decode.
            signal.decode_covers = (
                identity.covers_capture if identity else None
            )
            # An edit the rebuild would not reproduce is sent as written
            # (GH #325). Set, never cleared: the toggle stays the user's.
            if code_changed and not rebuild_reproduces(identity, frequency):
                signal.tx_force_raw = True
            if alias is not None:
                signal.alias = alias.strip()
            if repeat_count is not None:
                signal.repeat_count = max(0, min(int(repeat_count), MAX_DITTO_COUNT))
            if send_count is not None:
                signal.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))
            # Only a payload that CARRIED the field touches the spacing:
            # an editor that never showed the box must not clear a value
            # somebody set elsewhere (GH #151).
            from .send_plan import (
                clear_block_for_single_send,
                store_spacing_block,
            )

            if set_send_spacing:
                previous_spacing = signal.send_spacing_ms
                signal.send_spacing_ms = send_spacing_ms
                store_spacing_block(
                    signal, previous_spacing,
                    block_us=send_spacing_block_us,
                    block_given=set_send_spacing_block,
                )
            else:
                clear_block_for_single_send(signal)
            # An edit is not a press: last seen, and the remote's band
            # that follows it, stay where the air left them.

            rewire: dict[str, list[str]] = {"rewired": [], "skipped": []}
            # Rewire on ANY identity component changing (v0.5.8): a
            # sub-threshold edit shifts only the byte_hash, never the S/L
            # fingerprint, and would otherwise orphan a scoped trigger.
            if self._trigger_manager is not None and (
                new_fp != old_fp
                or new_byte_hash != old_byte_hash
                or decoded_fingerprint != old_decoded_fingerprint
            ):
                rewire = await self._trigger_manager.rewire(
                    old_fp, new_fp, "PRONTO", code,
                    old_byte_hash=old_byte_hash,
                    new_byte_hash=new_byte_hash,
                    old_decoded_fingerprint=old_decoded_fingerprint,
                    new_decoded_fingerprint=decoded_fingerprint,
                )

            await self._signal_store.async_save()

        return {"success": True, "signal": signal.to_dict(), "triggers": rewire}

    async def create_manual_rf_signal(
        self,
        device_id: str,
        rf_code: str,
        *,
        rf_frequency_hz: int | None = None,
        alias: str = "",
        send_count: int | None = None,
    ) -> dict[str, Any]:
        """Add a pasted radio code to a clipped remote (RF send, T6).

        The radio twin of ``create_manual_signal``: the paste is read by
        ``rf_paste.validate``, as the editor's validate door reads it, and
        written by ``apply_code``, so a Clipper row and the same code
        edited in are the same row. A code already on the remote is
        refused. A paste with no frequency of its own and none given is
        kept; the row is not sent until one is set in the editor.
        """
        from . import rf_paste

        result = rf_paste.validate(rf_code, rf_frequency_hz)
        if not result["ok"]:
            return {"success": False, "code": result["code"],
                    "error": result.get("error", "Not a radio code")}

        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Clipped remote not found"}
            if device.source != "manual":
                return {"success": False, "code": "not_manual",
                        "error": "Can only add signals to a clipped remote"}
            if device.get_signal(
                result["fingerprint"], result["frame_hash"], None
            ) is not None:
                return {
                    "success": False,
                    "code": "duplicate_signal",
                    "error": "This signal is already on this remote",
                }
            now_iso = datetime.now(UTC).isoformat()
            signal = UnknownSignal(
                fingerprint=result["fingerprint"],
                byte_hash=result["frame_hash"],
                protocol=RF_PROTOCOL,
                code=None,
                raw_timings=[],
                hit_count=1,
                first_seen=now_iso,
                last_seen=now_iso,
                source="manual",
                alias=(alias or "").strip(),
            )
            rf_paste.apply_code(signal, result)
            if send_count is not None:
                signal.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))
            device.signals.append(signal)
            self._signal_store.index_signal(device, signal)
            device.last_seen = now_iso
            device.settle_medium()  # GH #339: a clip of radio codes is a radio card
            await self._signal_store.async_save()
        return {"success": True, "signal": signal.to_dict()}

    async def edit_signal_rf(
        self,
        device_id: str,
        signal_id: str,
        *,
        rf_code: str | None = None,
        rf_frequency_hz: int | None = None,
        alias: str | None = None,
        send_count: int | None = None,
    ) -> dict[str, Any]:
        """Edit a radio row's code or frequency in place (RF send, T3).

        The radio twin of ``edit_signal_pronto``. ``rf_code`` is a paste
        (``.sub``, timings or Broadlink base64), read by ``rf_paste`` the
        way the editor's validate door reads it; the row's frame, gap and
        identity are replaced as a capture would write them. A code a
        different row on this remote already holds is refused. When the
        identity moves, bound triggers are rewired. ``rf_frequency_hz``
        alone sets the frequency, the user's step of the ladder.
        """
        from . import rf_paste

        result = None
        if rf_code is not None:
            result = rf_paste.validate(rf_code, rf_frequency_hz)
            if not result["ok"]:
                return {"success": False, "code": result["code"],
                        "error": result.get("error", "Not a radio code")}

        carried = False
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Remote not found"}
            signal = device.get_signal_by_id(signal_id)
            if signal is None:
                return {"success": False, "code": "signal_not_found",
                        "error": "Signal not found"}
            if not is_rf(signal):
                return {"success": False, "code": "wrong_medium_code",
                        "error": "An infrared code is edited as Pronto"}
            # A recognized button's row: a pasted code would take its
            # rule's identity away.
            if result is not None and is_learned(signal.decoded_fingerprint):
                return {"success": False, "code": RF_RECOGNIZED_ROW,
                        "error": RF_RECOGNIZED_ROW_MESSAGE}

            rewire: dict[str, list[str]] = {"rewired": [], "skipped": []}
            if result is not None:
                existing = device.get_signal(
                    result["fingerprint"], result["frame_hash"], None
                )
                if existing is not None and existing.id != signal.id:
                    return {
                        "success": False,
                        "code": "duplicate_signal",
                        "error": "Another signal on this remote already has that code",
                    }
                old_fp = signal.fingerprint
                old_byte_hash = signal.byte_hash
                # Out of the sticky-filing index under the old identity,
                # back in under the new one, so the next press of the new
                # code files here (send review N9; create_manual_rf_signal
                # indexes the same way).
                self._signal_store.forget_signal(signal)
                rf_paste.apply_code(signal, result)
                self._signal_store.index_signal(device, signal)
                if send_count is not None:
                    # Before the rewire, so a trigger repointed to this code
                    # takes the count this same edit sets (review 6).
                    signal.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))
                if self._trigger_manager is not None and (
                    signal.fingerprint != old_fp or signal.byte_hash != old_byte_hash
                ):
                    rewire = await self._trigger_manager.rewire(
                        old_fp, signal.fingerprint, RF_PROTOCOL, None,
                        old_byte_hash=old_byte_hash,
                        new_byte_hash=signal.byte_hash,
                        source_row=signal,
                    )
            elif rf_frequency_hz is not None:
                rf_paste.set_frequency(signal, rf_frequency_hz)
            if alias is not None:
                signal.alias = alias.strip()
                carried = await self._carry_over(device, signal)
            if send_count is not None:
                signal.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))
            # An edit is not a press: last seen, and the remote's band
            # that follows it, stay where the air left them.
            await self._signal_store.async_save()

        if carried:
            # Triggers moved to this row: every open tab refetches them.
            self._hass.bus.async_fire(
                EVENT_SIGNAL_UPDATED, {"signal_fingerprint": signal.fingerprint}
            )
        return {"success": True, "signal": signal.to_dict(), "triggers": rewire}

    async def import_manual_remote(
        self,
        name: str,
        entries: list[dict[str, Any]],
        merge_existing: bool = False,
        source_wig: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a clipped remote pre-filled from materialized codebook entries.

        ``entries`` are the Clipper-ready dicts from ``code_library``: each
        ``{name, code, decoded_protocol, decoded_address, decoded_command,
        decoded_fingerprint}`` plus an optional ``send_count`` and
        ``bypass_protocol`` (wig imports
        carry it; library entries do not). Signals are validated,
        deduplicated within the batch, and appended in order under a single
        lock and save. Invalid or duplicate codes are skipped; returns the
        device plus imported/skipped counts so the UI can report partial
        imports. ``skipped`` conflates invalid codes with collapsed
        duplicates, so ``duplicates`` breaks out the duplicate-guard
        subset separately (2026-07-28): the matrix-clip receipt promises
        "up to N" and owes the user the reason for the shortfall
        (bench: warned up-to-181, created 178, 3 byte-identical cells
        collapsed under the one-code-per-remote rule).

        ``merge_existing`` (wig imports): when a clipped remote with the
        same label already exists, its rows absorb the batch instead of a
        twin remote appearing -- re-materializing a wig you already
        imported collapses onto existing rows via the tiered duplicate
        guard (wigs.md section 6). Library imports keep their historical
        new-remote-every-time behavior.

        ``source_wig`` (Cold Cuts second half, owner ruling CC5): the
        wig-provenance stamp a matrix clip leaves on the remote,
        ``{"filename": ..., "cells_hash": ...}``. Written on create AND
        on merge -- re-clipping the same wig collapses onto the one
        remote and REFRESHES the stamp, so the adopt signpost always
        resolves against the latest clip. None leaves any existing
        stamp untouched (a plain flat re-import must not erase matrix
        provenance).
        """
        label = (name or "").strip() or "Imported Remote"
        now_iso = datetime.now(UTC).isoformat()
        imported = 0
        skipped = 0
        duplicates = 0
        async with self._lock:
            # One card per kind (GH #339): a file of infrared and radio
            # codes clips onto two remotes of the same name, one of each
            # kind, as a pluck does. A merge finds each by name and kind.
            cards: dict[str, UnknownDevice] = {}
            created_ids: set[str] = set()

            def card_for(kind: str) -> UnknownDevice:
                device = cards.get(kind)
                if device is not None:
                    return device
                if merge_existing:
                    device = next(
                        (
                            d for d in self._signal_store.get_all_devices()
                            if d.source == "manual"
                            and (d.label or "").strip().casefold()
                            in (label.casefold(), (label + KIND_SUFFIX[kind]).casefold())
                            and (d.medium or MEDIUM_IR) == kind
                        ),
                        None,
                    )
                if device is None:
                    device = UnknownDevice(
                        label=label,
                        source="manual",
                        first_seen=now_iso,
                        last_seen=now_iso,
                        hit_count=0,
                        medium=kind,
                    )
                    device.fingerprint = f"manual:{device.id}"
                    created_ids.add(device.id)
                if source_wig is not None:
                    device.source_wig = dict(source_wig)
                cards[kind] = device
                return device

            for entry in entries:
                if entry.get("medium") == MEDIUM_RF:
                    device = card_for(MEDIUM_RF)
                    outcome = self._import_radio_entry(device, entry, now_iso)
                    if outcome == "duplicate":
                        skipped += 1
                        duplicates += 1
                    elif outcome == "invalid":
                        skipped += 1
                    else:
                        imported += 1
                    continue
                result = validate_pronto(entry.get("code") or "")
                if not result.valid:
                    skipped += 1
                    continue
                device = card_for(MEDIUM_IR)
                code = result.normalized
                # THE LAST DOOR ON THE RAW WALK (GH #125). Every sibling
                # mint door -- the Clipper paste, the Plucker place, the
                # capture path, every websocket create -- goes through
                # the canonical pair; this one still called the raw
                # EventParser one. After the unified strip the two agree
                # for every code, which is exactly why this is the
                # moment to route it: the repair is provably a no-op
                # today, and the door stops being the one place a second
                # identity form could come back in later.
                sig_fp = canonical_fingerprint("PRONTO", code, [])
                byte_hash = canonical_byte_hash(code)
                # Tiered in-batch duplicate guard: codebook entries carry a
                # decoded identity, so two encodings of the same command
                # dedupe here instead of surviving until the load-time heal.
                if device.get_signal(
                    sig_fp, byte_hash, entry.get("decoded_fingerprint")
                ) is not None:
                    # skipped keeps its historical invalid+duplicate
                    # meaning; the duplicate subset is also counted
                    # apart so the receipt can name it (2026-07-28).
                    skipped += 1
                    duplicates += 1
                    continue
                frequency = (
                    round(result.frequency_khz * 1000)
                    if result.frequency_khz
                    else DEFAULT_CARRIER_FREQUENCY
                )
                send_count = entry.get("send_count", 1)
                if not isinstance(send_count, int) or isinstance(
                    send_count, bool
                ):
                    send_count = 1
                # Third of the three wig -> Clipper touch points. Miss any
                # one and CLIP silently drops the raw pin, which is the
                # route a shared wig most often takes into a device.
                bypass = entry.get("bypass_protocol", False)
                # A HAND-AUTHORED CODEBOOK IS NOT A CAPTURE (GH #134).
                # The decoded_* fields below are copied verbatim from the
                # file and arrive with raw_timings empty, so nothing has
                # judged them. Re-derive from the code itself: where a
                # registered decoder reads it and disagrees with the
                # copied triple, the copy is wrong about what these bytes
                # are and the row is stamped uncovered. Where no decoder
                # is registered for the claimed protocol there is nothing
                # to disagree with, and the row stays unjudged.
                covers = _imported_decode_covers(code, entry)
                signal = UnknownSignal(
                    fingerprint=sig_fp,
                    byte_hash=byte_hash,
                    decoded_protocol=entry.get("decoded_protocol"),
                    decoded_address=entry.get("decoded_address"),
                    decoded_command=entry.get("decoded_command"),
                    decoded_fingerprint=entry.get("decoded_fingerprint"),
                    decoded_extras=entry.get("decoded_extras") or None,
                    decode_covers=covers,
                    protocol="PRONTO",
                    code=code,
                    raw_timings=[],
                    frequency=frequency,
                    hit_count=1,
                    first_seen=now_iso,
                    last_seen=now_iso,
                    source="manual",
                    alias=(entry.get("name") or "").strip(),
                    send_count=max(1, min(send_count, MAX_SEND_COUNT)),
                    tx_force_raw=bool(bypass),
                )
                device.signals.append(signal)
                self._signal_store.index_signal(device, signal)
                imported += 1
            if not cards:
                card_for(MEDIUM_IR)  # nothing valid: one empty remote, as before
            if len(cards) == 2:
                # Two remotes of one name say which is which.
                label_kind_pair(cards[MEDIUM_IR], cards[MEDIUM_RF], base=label)
            for device in cards.values():
                if device.id in created_ids:
                    self._signal_store.add_device(device)
                else:
                    device.last_seen = now_iso
                device.settle_medium()
            await self._signal_store.async_save()
        # The first remote the file reached answers for the import, as the
        # one remote did; the other kind's remote, if any, is listed too.
        first = next(iter(cards.values()))
        return {
            "device": first.to_dict(),
            "device_ids": [d.id for d in cards.values()],
            "imported": imported,
            "skipped": skipped,
            "duplicates": duplicates,
            "merged": first.id not in created_ids,
        }

    def _import_radio_entry(
        self, device: UnknownDevice, entry: dict[str, Any], now_iso: str
    ) -> str:
        """One radio entry of a wig import (hair-wig/5) onto a clipped
        remote: "imported", "duplicate" or "invalid". Called under the
        lock by ``import_manual_remote``.

        The row is written by ``rf_paste.apply_code`` from
        ``result_of_frame``, as the editor writes a paste, so a wig's
        radio row and the same code pasted are the same row. The
        frequency is the wig's, source ``signal``.
        """
        from .rf_paste import apply_code, result_of_frame

        rf = entry.get("rf") or {}
        frame = rf.get("frame")
        if not isinstance(frame, list) or not frame:
            return "invalid"
        result = result_of_frame(
            frame, rf.get("frequency_hz"), rf.get("frame_gap_us")
        )
        if not result["ok"]:
            return "invalid"
        if device.get_signal(
            result["fingerprint"], result["frame_hash"], None
        ) is not None:
            return "duplicate"
        send_count = entry.get("send_count", 1)
        if not isinstance(send_count, int) or isinstance(send_count, bool):
            send_count = 1
        signal = UnknownSignal(
            fingerprint=result["fingerprint"],
            byte_hash=result["frame_hash"],
            protocol=RF_PROTOCOL,
            code=None,
            raw_timings=[],
            hit_count=1,
            first_seen=now_iso,
            last_seen=now_iso,
            source="manual",
            alias=(entry.get("name") or "").strip(),
            send_count=max(1, min(send_count, MAX_SEND_COUNT)),
        )
        apply_code(signal, result)
        modulation = rf.get("modulation")
        if isinstance(modulation, str) and modulation:
            signal.rf_modulation = modulation.upper()
        device.signals.append(signal)
        self._signal_store.index_signal(device, signal)
        return "imported"

    async def set_signal_tx_force_raw(
        self, device_id: str, signal_id: str, tx_force_raw: bool
    ) -> bool:
        """Toggle a catalog signal's raw pin and persist.

        The signal-side twin of
        ``device_manager.async_set_command_tx_force_raw`` (Highlights,
        GH #78). It exists because the flag has to be settable where the
        user first meets the problem: kno-te pasted a working Pronto into
        the Clipper, tested it, and got nothing, because the Test path
        re-encoded it and there was nowhere on a clipped remote to say
        "send it as captured."

        Assign carries it onto the new command via
        ``_apply_signal_provenance``, so setting it here is what makes it
        travel.
        """
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return False
            signal = next(
                (s for s in device.signals if s.id == signal_id), None
            )
            if signal is None:
                return False
            signal.tx_force_raw = bool(tx_force_raw)
            await self._signal_store.async_save()
        return True

    async def set_signal_alias(
        self, device_id: str, signal_id: str, alias: str
    ) -> dict[str, Any]:
        """Set or clear the alias on a signal. Empty clears it.

        Identified by stable id, not fingerprint -- two signals on a remote
        can share a fingerprint, so aliasing by fingerprint would rewrite
        both (the original GH #13 symptom). Keying on id fixes that.
        """
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Remote not found"}
            signal = device.get_signal_by_id(signal_id)
            if signal is None:
                return {"success": False, "code": "signal_not_found",
                        "error": "Signal not found"}
            signal.alias = (alias or "").strip()
            carried = await self._carry_over(device, signal)
            await self._signal_store.async_save()
        if carried:
            # Triggers moved to this row: every open tab refetches them.
            self._hass.bus.async_fire(
                EVENT_SIGNAL_UPDATED, {"signal_fingerprint": signal.fingerprint}
            )
        return {"success": True, "alias": signal.alias}

    async def copy_signals_to_device(
        self, device_id: str, hair_device_id: str
    ) -> dict[str, Any]:
        """Copy EVERY signal on a catalog remote into a HAIR device as
        commands (Make HAIR Device, v0.7.0 owner ruling: the remote
        becomes a device as a whole -- promote no longer creates an
        empty shell the user hand-assigns into). Signals are COPIED and
        left in the catalog, same one-way semantics as assign. Command
        names follow the row title chain: alias, plucked name, decoded
        identity, positional fallback.
        """
        from .models import CaptureResult, CommandCategory

        async with self._lock:
            unknown = self._signal_store.get_device(device_id)
            if unknown is None or unknown.source == "echo":
                return {"success": False, "code": "device_not_found",
                        "error": "Catalog remote not found"}
            hair_device = self._hair_store.get_device(hair_device_id)
            if hair_device is None:
                return {"success": False, "code": "target_not_found",
                        "error": "Target HAIR device not found"}
            copied = 0
            rolling = 0
            for i, signal in enumerate(unknown.signals, start=1):
                # A rolling code is never a command: the device is made
                # without it,
                # and the count says how many were left out.
                if _rolling_refusal(signal, self._signal_store) is not None:
                    rolling += 1
                    continue
                name = (
                    (signal.alias or "").strip()
                    or (signal.plucked_command_name or "").strip()
                    or (signal.decoded_fingerprint or "").strip()
                    or f"Signal {i}"
                )
                capture = CaptureResult(
                    protocol=signal.protocol,
                    code=signal.code,
                    raw_timings=list(signal.raw_timings),
                    frequency=signal.frequency,
                )
                ir_command = capture.to_command(
                    name, CommandCategory.CUSTOM
                )
                _apply_signal_provenance(ir_command, signal)
                hair_device.add_command(ir_command)
                copied += 1
            if copied:
                await self._hair_store.async_save()
        return {"success": True, "copied": copied, "rolling_left_out": rolling}

    async def mark_promoted(self, device_id: str, hair_device_id: str) -> None:
        """Stamp a catalog remote with the HAIR device it was promoted
        into (identity link; survives renames on both sides)."""
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return
            device.promoted_to = hair_device_id
            await self._signal_store.async_save()

    async def copy_signals_to_trigger_remote(
        self, device_id: str, trigger_remote_id: str
    ) -> dict[str, Any]:
        """Copy EVERY signal on a catalog remote into a named Remote as
        triggers, in capture order (signpost 3, Track 2 item 2 -- the
        Sniffer promote / Clipper / Plucker door of "three doors, one
        machinery", the GH #69 headline). Mirrors
        copy_signals_to_device's shape exactly -- same locking, same
        catalog-remote validation, same alias/plucked-name/decoded-
        fingerprint naming fallback chain -- minted as IRTrigger rows
        instead of IRCommand rows. A catalog remote's signals are
        always a flat list, never a lattice, so the matrix rule needs
        no separate guard here; that only matters for the Closet wig
        door (ws_wig_make_remote), where a matrix wig's cells live in
        wig.climate, never in wig.signals.
        """
        from .models import IRTrigger

        async with self._lock:
            unknown = self._signal_store.get_device(device_id)
            if unknown is None or unknown.source == "echo":
                return {"success": False, "code": "device_not_found",
                        "error": "Catalog remote not found"}
            remote = self._hair_store.get_trigger_remote(trigger_remote_id)
            if remote is None:
                return {"success": False, "code": "target_not_found",
                        "error": "Target remote not found"}
            from .rf_family import channel_button

            triggers: list[IRTrigger] = []
            for i, signal in enumerate(unknown.signals, start=1):
                # The row's own name first; a row whose family names its
                # rows is named as its Sniffer row shows it, "Channel 6
                # \u00b7 Button 1", not by its raw identity.
                label = channel_button(signal.decoded_fingerprint)
                name = (
                    (signal.alias or "").strip()
                    or (signal.plucked_command_name or "").strip()
                    or (label[1] if label else "")
                    or (signal.decoded_fingerprint or "").strip()
                    or f"Signal {i}"
                )
                trigger = IRTrigger(
                    name=name,
                    signal_fingerprint=signal.fingerprint,
                    protocol=signal.protocol,
                    code=signal.code,
                    byte_hash=signal.byte_hash,
                    decoded_fingerprint=signal.decoded_fingerprint,
                    trigger_remote_id=trigger_remote_id,
                    origin=CATALOG_SOURCE_TRIGGER_ORIGIN.get(
                        unknown.source, "remote"
                    ),
                )
                if is_rf(trigger):
                    # The button's own signal, so the Remote can be made
                    # into a device (radio trigger fix).
                    copy_rf_signal(signal, trigger)
                self._hair_store.add_trigger(trigger)
                triggers.append(trigger)
            if triggers:
                await self._hair_store.async_save()
        return {"success": True, "triggers": triggers}

    async def mark_promoted_remote(
        self, device_id: str, trigger_remote_id: str
    ) -> None:
        """Stamp a catalog remote with the named Remote it was promoted
        into (identity link; survives renames on both sides). Mirrors
        mark_promoted's device-side counterpart -- see
        UnknownDevice.promoted_to_remote."""
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return
            device.promoted_to_remote = trigger_remote_id
            await self._signal_store.async_save()

    async def delete_sniffed_remote(self, device_id: str) -> dict[str, Any]:
        """Delete a sniffed remote and all its signals (owner ask, v0.7.0).

        Sniffer resurrection semantics apply, same as per-row delete: the
        remote returns on the next hearing of any of its signals, so
        removal cannot lose the airwaves' truth. Restricted to sniffed
        devices; clipped/plucked remotes have their own delete paths and
        the Mirror's synthetic device must never be removable here.
        """
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Remote not found"}
            if device.source != "sniffed":
                return {"success": False, "code": "not_sniffed",
                        "error": "Only sniffed remotes can be deleted here"}
            self._signal_store.remove_device(device_id)
            self._forget_gone_cards()
            await self._signal_store.async_save()
        return {"success": True}

    async def delete_manual_remote(self, device_id: str) -> dict[str, Any]:
        """Delete a clipped (manual) remote and any signals it holds.

        Used by the Clipper tab to remove a remote directly. A remote with
        signals is normally removed when its last signal is deleted; this
        covers the case of a remote created with no signals yet. Restricted
        to manual remotes so it cannot touch sniffed devices.
        """
        async with self._lock:
            device = self._signal_store.get_device(device_id)
            if device is None:
                return {"success": False, "code": "device_not_found",
                        "error": "Remote not found"}
            if device.source not in ("manual", "plucked"):
                return {"success": False, "code": "not_manual",
                        "error": "Only clipped remotes can be deleted this way"}
            self._signal_store.remove_device(device_id)
            self._forget_gone_cards()
            await self._signal_store.async_save()
        return {"success": True}

    # -----------------------------------------------------------------
    # Subscriber management (WebSocket push)
    # -----------------------------------------------------------------

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register a callback for real-time signal notifications."""
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Remove a previously registered callback."""
        with contextlib.suppress(ValueError):
            self._subscribers.remove(callback)

    # -----------------------------------------------------------------
    # The Candy Drawer (candy_feed.py): raw events, never stored
    # -----------------------------------------------------------------

    def candy_subscribe(
        self, listener: candy_feed.CandyListener, *, static: bool = False
    ) -> None:
        """Start handing every frame heard and every send to ``listener``.

        With ``static``, also every radio static capture; without it, a
        summary of them every 5 s per receiver.
        """
        if listener not in self._candy:
            self._candy.append(listener)
        if static and listener not in self._candy_static:
            self._candy_static.append(listener)

    def candy_unsubscribe(self, listener: candy_feed.CandyListener) -> None:
        """Stop handing events to ``listener``."""
        with contextlib.suppress(ValueError):
            self._candy.remove(listener)
        with contextlib.suppress(ValueError):
            self._candy_static.remove(listener)
        if not self._candy:
            # Nobody is watching: keep nothing for the drawer.
            self._candy_drop_all()

    def _candy_drop_all(self) -> None:
        """Keep nothing for the drawer: timers, windows, hold, memo."""
        for window in self._candy_static_window.values():
            window[2].cancel()
        self._candy_static_window.clear()
        self._candy_hold.clear()
        self._candy_memo.clear()

    def _candy_emit(self, event: dict[str, Any]) -> None:
        self._candy_send(self._candy, event)

    @staticmethod
    def _candy_send(
        listeners: list[candy_feed.CandyListener], event: dict[str, Any]
    ) -> None:
        for listener in list(listeners):
            try:
                listener(event)
            except Exception:
                _LOGGER.exception("Error handing an event to the Candy Drawer")

    # The verdict: does HAIR already hold this code, and where from.

    def _candy_known(
        self,
        *,
        sig_fp: str,
        byte_hash: str | None,
        decoded_fingerprint: str | None,
        norm_fp: str | None,
        protocol: str | None,
        code: str | None,
        decode_covers: bool | None,
    ) -> candy_feed.CandyVerdict:
        """Device, then trigger, then Sniffer row. Read-only, drawer only.

        The same lookups the pipeline makes, none of the calls that
        count, stamp or fire: ``match_command`` (the store's reverse
        index), ``get_triggers_for_signal`` (the matcher under the
        trigger manager, which applies no receiver scope: a code held
        for another room is still held), and ``find_filed_signal`` with
        pruning off. The Mirror's rows are never in the filing index.
        """
        try:
            ref = self._hair_store.match_command(
                decoded_fingerprint, sig_fp, byte_hash, norm_fp
            )
            if ref is not None:
                device = self._hair_store.get_device(ref[0])
                command = device.get_command(ref[1]) if device is not None else None
                if device is not None and command is not None:
                    return candy_feed.CandyVerdict(
                        candy_feed.VERDICT_KNOWN,
                        candy_feed.KNOWN_FROM_DEVICE,
                        f"{device.name} / {command.name}",
                    )
            triggers = self._hair_store.get_triggers_for_signal(
                protocol, code, sig_fp, byte_hash, decoded_fingerprint,
                norm_fp, decode_covers,
            )
            names = sorted(t.name for t in triggers or [])
            if names:
                # Several can match; the first by name, so the header does
                # not flicker between presses.
                return candy_feed.CandyVerdict(
                    candy_feed.VERDICT_KNOWN, candy_feed.KNOWN_FROM_TRIGGER, names[0]
                )
            filed = self._signal_store.find_filed_signal(
                SignalIdentity(decoded_fingerprint, byte_hash, sig_fp),
                prune=False,
            )
            if filed is not None:
                remote, row = filed
                index = next(
                    (i for i, held in enumerate(remote.signals, 1) if held is row), 0
                )
                return candy_feed.CandyVerdict(
                    candy_feed.VERDICT_KNOWN,
                    candy_feed.KNOWN_FROM_SNIFFER,
                    f"{remote.label or 'Remote'} / "
                    f"{row.alias.strip() or f'Signal {index}'}",
                )
        except Exception:  # the drawer must never break a capture
            _LOGGER.debug("Candy Drawer: verdict lookup failed", exc_info=True)
        return candy_feed.UNKNOWN

    def _candy_ditto_verdict(self, rid_key: str) -> candy_feed.CandyVerdict:
        """A ditto carries the verdict of the frame it repeats, if fresh.

        Fresh is within ``REPEAT_ATTRIBUTION_WINDOW`` of the main frame
        and within ``DITTO_INTER_FRAME_MAX_S`` of the last ditto that
        carried it, the windows the ditto attribution uses; each ditto
        that inherits refreshes the second, so a long hold stays Known.
        """
        memo = self._candy_memo.get(rid_key)
        if memo is None:
            return candy_feed.UNKNOWN
        verdict, main_at, last_at = memo
        now = time.monotonic()
        if (last_at is None and now - main_at > REPEAT_ATTRIBUTION_WINDOW) or (
            last_at is not None and now - last_at > DITTO_INTER_FRAME_MAX_S
        ):
            self._candy_memo.pop(rid_key, None)
            return candy_feed.UNKNOWN
        self._candy_memo[rid_key] = (verdict, main_at, now)
        return verdict

    def _candy_name(self, entity_id: str | None) -> str | None:
        return self._friendly_name(entity_id) if entity_id else None

    def _candy_rx(
        self,
        n: NormalizedSignal,
        parsed: Any,
        receiver_entity_id: str | None,
        arrived_at: float | None,
        echo: EchoVerdict | None,
        rid_key: str,
    ) -> None:
        """Print one received frame or radio press, with what the echo
        gate made of it and whether HAIR already holds the code."""
        ticket = echo.ticket if echo is not None else None
        ts = arrived_at if arrived_at is not None else time.time()
        verdict = (
            candy_feed.KNOWN_ECHO
            if echo
            else self._candy_known(
                sig_fp=n.sig_fp,
                byte_hash=n.byte_hash,
                decoded_fingerprint=n.decoded_fingerprint,
                norm_fp=n.norm_fp,
                protocol=getattr(parsed, "protocol", None),
                code=getattr(parsed, "code", None),
                decode_covers=n.decode_covers,
            )
        )
        echo_fields = {
            "echo": echo.kind if echo is not None else None,
            "echo_of": ticket.get("candy_seq") if ticket is not None else None,
            "echo_via": echo.via if echo is not None else None,
        }
        if n.rf is not None:
            if (
                verdict.verdict == candy_feed.VERDICT_UNKNOWN
                and n.rf.body_edges < RF_MIN_BODY_EDGES
            ):
                # Repeating scrap that passed the vote: the pipeline
                # counts it as noise and never files it, so it is static.
                # A burst's scrap was counted through its held frames
                # (``_rf_burst_voted``); a whole capture's is counted here.
                raw = getattr(parsed, "rf_capture_raw", None)
                if raw is not None:
                    self._candy_static_hit(
                        receiver_entity_id or "", raw, candy_feed.STATIC_SHORT
                    )
                return
            self._candy_emit(candy_feed.rf_press_event(
                ts=ts,
                entity_id=receiver_entity_id,
                name=self._candy_name(receiver_entity_id),
                n=n,
                frames=getattr(parsed, "rf_frames_seen", None),
                raw=getattr(parsed, "rf_capture_raw", None),
                frequency_hz=getattr(parsed, "rf_frequency_hz", None),
                frequency_source=getattr(parsed, "rf_frequency_source", None),
                modulation=getattr(parsed, "rf_modulation", None),
                verdict=verdict,
                paired=getattr(parsed, "rf_paired", None),
                **echo_fields,
            ))
            return
        self._candy_memo[rid_key] = (verdict, time.monotonic(), None)
        self._candy_emit(candy_feed.rx_event(
            ts=ts,
            entity_id=receiver_entity_id,
            name=(
                self._candy_name(receiver_entity_id)
                if receiver_entity_id
                else LEGACY_ESPHOME_IR_EVENT
            ),
            n=n,
            verdict=verdict,
            **echo_fields,
        ))

    # Radio: lone frames, static.

    def _candy_rf_frame(
        self,
        receiver_entity_id: str,
        piece: Any,
        parts: Any,
        signal: Any,
        timings: list[int],
        capture: list[Any],
    ) -> None:
        """Print a frame handed to the burst assembler, before its press."""
        from .rf_frames import frame_fingerprint, frame_hash, piece_frame, unmeasured_gap
        from .rf_receive import frequency_of

        frame = piece_frame(piece)
        fingerprint = frame_fingerprint(parts)
        hashed = frame_hash(parts)
        # What a row minted from this burst would hold: the measured gap,
        # else the family's, else the assumed one.
        if piece.gap is not None:
            gap_us, gap_source = int(piece.gap), RF_GAP_MEASURED
        else:
            gap_us, gap_source = unmeasured_gap(frame)
        frequency_hz, source = frequency_of(self._hass, receiver_entity_id, signal)
        verdict = self._candy_known(
            sig_fp=fingerprint, byte_hash=hashed, decoded_fingerprint=None,
            norm_fp=None, protocol=RF_PROTOCOL, code=None, decode_covers=None,
        )
        event = candy_feed.rf_frame_event(
            ts=time.time(),
            entity_id=receiver_entity_id,
            name=self._candy_name(receiver_entity_id),
            frame=frame,
            gap_us=gap_us,
            gap_source=gap_source,
            fingerprint=fingerprint,
            frame_hash=hashed,
            body_edges=len(parts.body),
            frequency_hz=frequency_hz,
            frequency_source=source,
            modulation=_rf_modulation(signal),
            raw=timings,
            verdict=verdict,
        )
        if verdict.verdict == candy_feed.VERDICT_KNOWN:
            # A frame of a held code: noise does not match held codes, so
            # it prints as it comes.
            capture[1] = True
            self._candy_emit(event)
            return
        # Any other frame waits for its burst: most bodied pieces on an
        # always-on receiver are noise that never votes.
        held = self._candy_hold.setdefault(receiver_entity_id, collections.deque())
        if len(held) >= candy_feed.CANDY_HOLD_MAX:
            _fp, old, old_capture = held.popleft()
            self._candy_frame_done(
                receiver_entity_id, old, old_capture, printed=False,
                reason=candy_feed.STATIC_LONE,
            )
        capture[0] += 1
        if len(parts.body) >= RF_MIN_BODY_EDGES:
            capture[2] = True
        # Keyed by the assembler's own key for the burst.
        held.append((fingerprint, event, capture))

    def _candy_release(
        self, rid: str, fingerprint: str, *, voted: bool, reason: str
    ) -> None:
        """A burst ended: its held frames print (it voted) or go to static
        (it ended lone). Each keeps its own arrival time."""
        held = self._candy_hold.get(rid)
        if not held:
            return
        mine = [item for item in held if item[0] == fingerprint]
        if not mine:
            return
        self._candy_hold[rid] = collections.deque(
            item for item in held if item[0] != fingerprint
        )
        for _fp, event, capture in mine:
            self._candy_frame_done(rid, event, capture, printed=voted, reason=reason)

    def _candy_frame_done(
        self,
        rid: str,
        event: dict[str, Any],
        capture: list[Any],
        *,
        printed: bool,
        reason: str,
    ) -> None:
        """One held frame's fate. A capture whose frames all ended lone,
        none printed, is one static capture, counted once.

        A capture none of whose held pieces was long enough to be a
        remote's frame is hiss, not a lone frame: it says ``short``, as a
        too-short vote does. The token remembers whether any piece was, so
        the answer does not depend on which piece is released last.
        """
        capture[0] -= 1
        if printed:
            capture[1] = True
            self._candy_emit(event)
        elif capture[0] <= 0 and not capture[1] and not capture[3]:
            # Once: a piece can end lone (pushed out of a full assembler)
            # before a later piece of the same capture is held.
            capture[3] = True
            if (
                reason == candy_feed.STATIC_LONE and not capture[2]
            ):
                reason = candy_feed.STATIC_SHORT
            self._candy_static_hit(rid, event.get("raw"), reason)

    def _candy_static_hit(
        self,
        receiver_entity_id: str,
        raw: list[int] | None,
        reason: str,
        *,
        after_s: float | None = None,
        count: bool = True,
    ) -> None:
        """Count one static capture toward the receiver's summary, and
        print it to the listeners that asked for every one. ``after_s``
        is a near miss's gap. A near miss is not counted (``count``
        False): its frame was counted when it ended lone."""
        if self._candy_static:
            self._candy_send(self._candy_static, candy_feed.rf_static_capture_event(
                ts=time.time(),
                entity_id=receiver_entity_id,
                name=self._candy_name(receiver_entity_id),
                raw=raw,
                reason=reason,
                after_s=after_s,
            ))
        if not count:
            return
        window = self._candy_static_window.get(receiver_entity_id)
        if window is None:
            handle = self._hass.loop.call_later(
                candy_feed.CANDY_STATIC_SUMMARY_S,
                lambda rid=receiver_entity_id: self._candy_static_flush(rid),
            )
            window = [0, time.time(), handle]
            self._candy_static_window[receiver_entity_id] = window
        window[0] += 1

    def _candy_static_flush(self, receiver_entity_id: str) -> None:
        """The receiver's static summary, at most one per 5 s."""
        window = self._candy_static_window.pop(receiver_entity_id, None)
        if window is None or not window[0] or not self._candy:
            return
        self._candy_emit(candy_feed.rf_static_summary_event(
            ts=time.time(),
            entity_id=receiver_entity_id,
            name=self._candy_name(receiver_entity_id),
            count=window[0],
            since=window[1],
        ))

    def _candy_tx(
        self,
        n: NormalizedSignal,
        label: str,
        emitter_entity_ids: list[str],
        *,
        device_name: str | None,
        command_name: str | None,
        sends: int,
        origin: str | None,
    ) -> int | None:
        """Print one send as built; return its sequence number, or None
        when nobody is watching (then nothing is built at all)."""
        if not self._candy:
            return None
        self._candy_seq += 1
        self._candy_emit(candy_feed.tx_event(
            ts=time.time(),
            seq=self._candy_seq,
            n=n,
            emitters=[
                {"entity_id": e, "name": self._friendly_name(e)}
                for e in emitter_entity_ids
            ],
            label=label,
            device=device_name,
            command_name=command_name,
            sends=sends,
            origin=origin,
        ))
        return self._candy_seq

    def _candy_tx_rf(
        self,
        row: Any,
        plan: Any,
        n: NormalizedSignal,
        label: str,
        *,
        device_name: str | None,
        command_name: str | None,
        origin: str | None,
    ) -> int | None:
        """Print one radio send as planned; return its sequence number, or
        None when nobody is watching (then nothing is built at all)."""
        if not self._candy:
            return None
        self._candy_seq += 1
        self._candy_emit(candy_feed.rf_tx_event(
            ts=time.time(),
            seq=self._candy_seq,
            n=n,
            frame=list(getattr(row, "raw_timings", None) or []),
            gap_us=getattr(row, "rf_frame_gap_us", None),
            wire=list(plan.timings),
            emitters=[
                {"entity_id": e, "name": self._friendly_name(e)}
                for e in plan.attempted
            ],
            skipped=[
                {"entity_id": e, "name": self._friendly_name(e), "reason": reason}
                for e, reason in plan.skipped.items()
            ],
            label=label,
            device=device_name,
            command_name=command_name,
            sends=plan.count,
            origin=origin,
            frequency_hz=getattr(row, "rf_frequency_hz", None),
            on_air_hz=plan.on_air_hz,
            substituted=plan.substituted,
        ))
        return self._candy_seq
