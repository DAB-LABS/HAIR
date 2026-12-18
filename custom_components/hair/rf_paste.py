"""Reading a pasted radio code, and writing one back (RF send round, T3).

The editor's radio code box, the Clipper and (later) wigs exchange a
radio code as text. Three shapes are read (plan 5.3):

- a Flipper SubGhz RAW file, ``.sub``: any number of ``RAW_Data:``
  lines, signed microseconds, and its ``Frequency:`` line in Hz;
- a bare list of signed integers, the platform's own convention (mark
  positive), as an ESPHome ``dump: raw`` line prints it; and
- Broadlink RF base64, the packets an RM pro learns and SmartIR-style
  files hold: an RM4 Pro capture, which records its carrier and is
  known by its header, not its first byte (``0xB1`` at 433.92, ``0x78``
  at 315, and so on), and the ``0xB_`` and ``0xD_`` sends, whose band is
  assumed from the type.

Whatever was pasted, the timings are put in HAIR's form before anything
reads them: leading spaces and zeros dropped, and a capture that began
in the middle of a pulse (every inter-frame gap on a mark) moved back by
one, so even positions are marks. Then ``rf_frames`` does what it does
for a capture: ``analyze`` votes over a burst, and a lone frame is read
by ``identity_of_frame``. Nothing here decides identity.

What comes back is the row a paste becomes, in the shape every radio row
has (``rf-send-doors.md`` section 1): one frame with its gap last, the
frequency and where it came from, the gap and where it came from.

Written out, a radio code is a ``.sub`` file holding that one frame
(the repeats and the gap are send settings, not part of the code).
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
from dataclasses import dataclass
from typing import Any

from .const import MEDIUM_RF, RF_GAP_MEASURED, RF_MIN_BODY_EDGES, RF_PROTOCOL

_LOGGER = logging.getLogger(__name__)

FORMAT_SUB = "sub"
FORMAT_TIMINGS = "timings"
FORMAT_BROADLINK = "broadlink"

PASTE_EMPTY = "rf_paste_empty"
PASTE_UNREADABLE = "rf_paste_unreadable"
PASTE_NO_FRAME = "rf_paste_no_frame"
PASTE_FRAMES_DISAGREE = "rf_paste_frames_disagree"
# Infrared text pasted into a radio box: the code the edit doors already
# answer for a code of the other kind.
PASTE_INFRARED = "wrong_medium_code"

SOURCE_SIGNAL = "signal"
SOURCE_ASSUMED = "assumed"
SOURCE_USER = "user"

# A Broadlink tick, as the infrared packet reader has it
# (wig_adapters._BROADLINK_TICK_US). Identity never reads an absolute
# width, so the small difference from the library's own figure does not
# reach a fingerprint.
_BROADLINK_TICK_US = 1_000_000 / 32_768
_RM4_CAPTURE = 0xB1
# An RM4 Pro capture's header: byte 1 is 0xC0 and bytes 4 to 7 hold the
# carrier in kHz. Its first byte follows the carrier (0x78 at 315,
# 0xB0 at 433.42, 0xB1 at 433.92, ...), so the header is recognised by
# its structure, never by that byte alone. The same rule as
# broadlink-async 1.4.1's ``is_rm4_rf_packet``, kept here because Home
# Assistant ships an older library until its 1.4.1 bump releases.
_RM4_HEADER_LEN = 8
_RM4_BYTE1 = 0xC0
_RM4_CARRIER_KHZ = (300_000, 950_000)
_BROADLINK_IR = 0x26
# Core's own Broadlink transmitter writes a 315 MHz send as 0xB4
# (homeassistant/components/broadlink/radio_frequency.py,
# _RF_315_TYPE_BYTE), so a packet HA sent at 315 MHz reads back as one.
_RF_315_SEND = 0xB4
_BAND_433_HZ = 433_920_000
_BAND_315_HZ = 315_000_000

# A carrier a paste states is believed only inside the range the doors
# accept (1 MHz to 10 GHz); outside it the paste has no carrier and the
# editor asks.
_FREQUENCY_MIN_HZ = 1_000_000
_FREQUENCY_MAX_HZ = 10_000_000_000

# No mark or space of a remote's code lasts a second; a paste holding
# one is not a remote's code (a row that could never be sent).
_TIMING_MAX_US = 1_000_000

# A space this long or longer is an inter-frame gap when realigning a
# capture that started mid-pulse (about 3 ms, the library's rule:
# longer than any data pulse, shorter than any gap).
_REALIGN_GAP_US = 3_000

_SUB_HEADER = "Filetype: Flipper SubGhz RAW File"
_SUB_PRESET = "FuriHalSubGhzPresetOok650Async"
_SUB_LINE_VALUES = 512

_INT_LIST = re.compile(r"^[\s\[\](),;+\-\d]*$")
# Hex digits and spaces: a Pronto code. Its digits are also base64, and
# read as a Broadlink packet a Pronto starts with a radio type byte, so
# it is refused before the Broadlink reader sees it.
_HEX_TEXT = re.compile(r"^[0-9A-Fa-f\s]+$")


@dataclass(frozen=True)
class PasteRead:
    """What a paste says before identity is worked out."""

    format: str
    timings: list[int]
    frequency_hz: int | None
    frequency_source: str | None


class PasteError(ValueError):
    """A paste that is not a radio code; ``code`` says why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def read_paste(text: str) -> PasteRead:
    """The format, timings and frequency a pasted text holds.

    Raises PasteError with ``rf_paste_empty``, ``rf_paste_unreadable`` or,
    for a Pronto code, ``wrong_medium_code``.
    """
    text = (text or "").strip()
    if not text:
        raise PasteError(PASTE_EMPTY, "Nothing was pasted")
    if "RAW_Data:" in text or text.startswith("Filetype:"):
        return _checked(_read_sub(text))
    if _INT_LIST.match(text) and re.search(r"\d", text):
        values = [int(v) for v in re.findall(r"[+-]?\d+", text)]
        return _checked(PasteRead(FORMAT_TIMINGS, normalise(values), None, None))
    if _HEX_TEXT.match(text):
        raise PasteError(PASTE_INFRARED, "A Pronto code is infrared, not a radio code")
    return _checked(_read_broadlink(text))


def _checked(read: PasteRead) -> PasteRead:
    """A paste whose timings a remote could have sent.

    A mark or space of a second or more is refused as unreadable: no
    remote's code holds one, and the row could never be sent.
    """
    if any(abs(v) >= _TIMING_MAX_US for v in read.timings):
        raise PasteError(
            PASTE_UNREADABLE, "A mark or space lasts a second or more; not a remote's code"
        )
    return read


def _believable(frequency_hz: int | None) -> int | None:
    """A stated carrier inside the range the doors accept, else None."""
    if frequency_hz is None:
        return None
    return frequency_hz if _FREQUENCY_MIN_HZ <= frequency_hz <= _FREQUENCY_MAX_HZ else None


def _read_sub(text: str) -> PasteRead:
    frequency: int | None = None
    protocol: str | None = None
    values: list[int] = []
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "Frequency":
            try:
                frequency = _believable(int(value) or None)
            except ValueError:
                raise PasteError(
                    PASTE_UNREADABLE, f"Frequency is not a number: {value!r}"
                ) from None
        elif key == "Protocol":
            protocol = value
        elif key == "RAW_Data":
            try:
                values.extend(int(v) for v in value.split())
            except ValueError:
                raise PasteError(
                    PASTE_UNREADABLE, "RAW_Data holds something that is not a number"
                ) from None
    if protocol is not None and protocol != "RAW":
        # A decoded .sub (Princeton, CAME and the rest) names a protocol
        # and a key, not timings; HAIR reads timings.
        raise PasteError(
            PASTE_UNREADABLE, f"A {protocol} .sub holds a key, not timings; record it as RAW"
        )
    if not values:
        raise PasteError(PASTE_UNREADABLE, "The .sub has no RAW_Data")
    return PasteRead(
        FORMAT_SUB,
        normalise(values),
        frequency,
        SOURCE_SIGNAL if frequency else None,
    )


def _read_broadlink(text: str) -> PasteRead:
    cleaned = "".join(text.split())
    if len(cleaned) % 4:
        cleaned += "=" * (-len(cleaned) % 4)
    try:
        packet = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        raise PasteError(
            PASTE_UNREADABLE, "Not a .sub, a list of timings or Broadlink base64"
        ) from None
    read = broadlink_rf_packet(packet)
    if read is None:
        kind = packet[0] if packet else None
        raise PasteError(
            PASTE_UNREADABLE,
            "An infrared Broadlink code, not a radio one"
            if kind == 0x26
            else "Not a Broadlink radio packet",
        )
    return read


def is_rm4_header(packet: bytes) -> bool:
    """Whether a Broadlink packet has an RM4 Pro capture's header.

    An ``0xB1`` packet always has it. Any other packet has it when byte 1
    is ``0xC0``, its length field covers at least the carrier field, and
    bytes 4 to 7 hold a carrier between 300 and 950 MHz. IR codes
    (``0x26``) never have it, and neither do the ``0xB2``, ``0xB4`` and
    ``0xD7`` packets with a 4-byte header, whose byte 1 is a repeat
    count.
    """
    if len(packet) < _RM4_HEADER_LEN:
        return False
    if packet[0] == _RM4_CAPTURE:
        return True
    if packet[0] == _BROADLINK_IR or packet[1] != _RM4_BYTE1:
        return False
    if int.from_bytes(packet[2:4], "little") < 4:
        return False
    khz = int.from_bytes(packet[4:8], "little")
    return _RM4_CARRIER_KHZ[0] <= khz <= _RM4_CARRIER_KHZ[1]


def broadlink_rf_packet(packet: bytes) -> PasteRead | None:
    """A Broadlink radio packet's timings and carrier, or None.

    An RM4 Pro capture (``is_rm4_header``) records the carrier it was
    learned on in kHz at offsets 4 to 7, and its timings start at offset
    8, whatever its first byte. Every other radio type starts at offset 4
    and carries no carrier: its band is assumed from the type: ``0xB4``
    is 315 MHz (core's own Broadlink transmitter writes a 315 MHz send
    so), any other ``0xB_`` 433.92 MHz, ``0xD_`` 315 MHz. A recorded
    carrier outside 1 MHz to 10 GHz is not believed, and the type
    decides.
    Durations are ticks, read by ``wig_adapters``' one tick reader.
    """
    if len(packet) < 4:
        return None
    rm4 = is_rm4_header(packet)
    kind = packet[0] & 0xF0
    if not rm4 and kind not in (0xB0, 0xD0):
        return None
    offset = 4
    frequency: int | None = None
    source: str | None = None
    if rm4:
        khz = int.from_bytes(packet[4:8], "little")
        offset = 8
        if _believable(khz * 1000):
            frequency, source = khz * 1000, SOURCE_SIGNAL
    if frequency is None:
        frequency = (
            _BAND_433_HZ if kind == 0xB0 and packet[0] != _RF_315_SEND else _BAND_315_HZ
        )
        source = SOURCE_ASSUMED
    from .wig_adapters import broadlink_payload_ticks

    end = min(4 + int.from_bytes(packet[2:4], "little"), len(packet))
    ticks = broadlink_payload_ticks(packet[offset:end])
    if not ticks:
        return None
    timings = [
        round(t * _BROADLINK_TICK_US) * (1 if i % 2 == 0 else -1)
        for i, t in enumerate(ticks)
    ]
    return PasteRead(FORMAT_BROADLINK, normalise(timings), frequency, source)


def normalise(values: list[int]) -> list[int]:
    """Timings in HAIR's form: signed, starting on a mark.

    Signed input keeps its signs; a list with no negative value is read
    as alternating, mark first. Leading spaces and zeros are dropped. A
    capture that started in the middle of a pulse puts every
    inter-frame gap on a mark; when at least two gaps do and none sits
    on a space, the first value is dropped and the signs follow.
    """
    if any(v < 0 for v in values):
        signed = [int(v) for v in values if v != 0]
    else:
        signed = [int(v) * (1 if i % 2 == 0 else -1) for i, v in enumerate(values) if v]
    while signed and signed[0] < 0:
        signed.pop(0)
    # Make the signs strictly alternate: two marks or two spaces in a row
    # (a .sub can split one pulse across RAW_Data lines) are one edge.
    merged: list[int] = []
    for value in signed:
        if merged and (merged[-1] > 0) == (value > 0):
            merged[-1] += value
        else:
            merged.append(value)
    long_marks = [i for i, v in enumerate(merged) if v >= _REALIGN_GAP_US]
    long_spaces = [i for i, v in enumerate(merged) if v <= -_REALIGN_GAP_US]
    if len(long_marks) >= 2 and not long_spaces:
        merged = [-v for v in merged[1:]]
        while merged and merged[0] < 0:
            merged.pop(0)
    return merged


# ---------------------------------------------------------------------------
# Identity and the validate door's answer
# ---------------------------------------------------------------------------


def validate(text: str, frequency_hz: int | None = None) -> dict[str, Any]:
    """The ``hair/rf/validate`` answer for a paste (rf-send-doors.md 5).

    ``frequency_hz`` given by the caller wins over the paste's own, and
    is recorded as the user's.
    """
    from . import rf_frames

    try:
        read = read_paste(text)
    except PasteError as err:
        return {"ok": False, "code": err.code, "error": str(err)}

    pieces = rf_frames.split_frames(read.timings)
    whole = rf_frames.whole_frames(pieces)
    found = len(whole)
    capture = rf_frames.analyze(read.timings)
    if capture is None:
        # A short paste with a scrap of noise ahead of it (send review
        # F3): the noise sticks to the first frame, and the paste's last
        # frame has lost its gap (a capture's final value is the
        # receiver's idle, so the split drops it). With two or three
        # frames the noisy first piece then ties the real ones on length
        # and wins the whole-frame pick, and the row would carry the
        # noise's identity. A paste that ends on a long space ended on a
        # gap: read it again with that gap kept, so the last frame counts.
        if read.timings and read.timings[-1] <= -_REALIGN_GAP_US:
            capture = rf_frames.analyze([*read.timings, 1])
            if capture is not None:
                found = len(rf_frames.whole_frames(rf_frames.split_frames([*read.timings, 1])))
        # Still no vote with more than one bodied piece: the pieces do
        # not agree, and the longest one is not to be trusted as the
        # remote's code.
        if capture is None and len(rf_frames.bodied_pieces(pieces)) > 1:
            return {
                "ok": False, "code": PASTE_FRAMES_DISAGREE,
                "error": "The frames in this paste do not agree; paste more of the press",
                "frames_found": len(rf_frames.bodied_pieces(pieces)),
            }
    if capture is None:
        if len(whole) > 1:
            return {
                "ok": False, "code": PASTE_FRAMES_DISAGREE,
                "error": f"{len(whole)} frames found, and too few of them agree",
                "frames_found": len(whole),
            }
        capture = rf_frames.identity_of_frame(read.timings)
    if capture is None or capture.body_edges < RF_MIN_BODY_EDGES:
        return {"ok": False, "code": PASTE_NO_FRAME, "error": "No frame with a body was found"}

    if frequency_hz:
        frequency, source = int(frequency_hz), SOURCE_USER
    else:
        frequency, source = read.frequency_hz, read.frequency_source
    gap_us, gap_source = capture.gap_us, capture.gap_source
    if capture.votes == 1 and read.timings and read.timings[-1] <= -_REALIGN_GAP_US:
        # A lone frame that ends on a long space carries its gap: a .sub
        # HAIR wrote, or a stored frame pasted back. identity_of_frame
        # cannot see it (the identity strip drops a trailing space), so
        # it is read here rather than assumed.
        gap_us, gap_source = -read.timings[-1], RF_GAP_MEASURED
    frame = _single_frame(capture)
    # The identity is read back off the frame that will be STORED, by the
    # function every later recomputation uses (identity.canonical_fingerprint
    # calls identity_of_frame on a radio row), so the row never disagrees
    # with itself.
    stored = rf_frames.identity_of_frame(frame)
    if stored is None:
        return {"ok": False, "code": PASTE_NO_FRAME, "error": "No frame with a body was found"}
    return {
        "ok": True,
        "format": read.format,
        "frames_found": max(found, 1),
        "frames_agreeing": capture.votes,
        "frame": frame,
        "frequency_hz": frequency,
        "frequency_source": source,
        "gap_us": gap_us,
        "gap_source": gap_source,
        "repeats_observed": capture.votes,
        "fingerprint": stored.fingerprint,
        "frame_hash": stored.frame_hash,
        "header_shape": stored.header_shape,
        # The diamonds, by the fingerprint's own reading of the frame
        # that will be stored, so the editor draws what the row will.
        "sl_pattern": stored.sl_pattern,
        # The pill, live: the family of the
        # frame that will be stored, by the reader the saved row's pill
        # uses, so "Recognized as" while typing and after Save agree.
        "rf_family": _family_of_stored(frame, frequency),
        # Whether it is a rolling code HAIR will never send, so the editor
        # can say so before Save; the check fails open to None.
        "rf_rolling": rolling_family(frame, frequency),
        "sub_text": to_sub(frame, frequency, gap_us),
    }


def rolling_family(frame: list[int], frequency_hz: int | None = None) -> str | None:
    """The rolling family a stored frame reads as (``rf_family``), or None."""
    from .rf_family import rolling_family as _rolling

    return _rolling(frame, frequency_hz=frequency_hz)


def _family_of_stored(
    frame: list[int], frequency_hz: int | None = None
) -> dict[str, Any] | None:
    """The pill a stored frame gets, or None. A label never costs the
    paste its answer: a decoder failure is logged and gives no pill, as
    it does on a saved row."""
    from .rf_family import family_payload

    try:
        return family_payload(frame, frequency_hz=frequency_hz)
    except Exception:
        _LOGGER.debug("Radio family label failed", exc_info=True)
        return None


def result_of_frame(
    frame: list[int],
    frequency_hz: int | None,
    gap_us: int | None = None,
    frequency_source: str = SOURCE_SIGNAL,
) -> dict[str, Any]:
    """A code that arrives already as one frame (a wig's ``rf``, T5), in
    the shape ``validate`` answers, so ``apply_code`` writes it as it
    writes a paste.

    ``frame`` has no gap; a known ``gap_us`` is appended as the stored
    frame's trailing space and is measured, otherwise the gap is
    assumed. The identity is read off the stored frame, as ``validate``
    reads it.
    """
    from . import rf_frames

    values = [int(v) for v in frame if v]
    while values and values[-1] < 0:
        values.pop()
    stored = list(values)
    if gap_us:
        stored.append(-int(gap_us))
    identity = rf_frames.identity_of_frame(stored)
    if identity is None or identity.body_edges < RF_MIN_BODY_EDGES:
        return {"ok": False, "code": PASTE_NO_FRAME, "error": "No frame with a body was found"}
    return {
        "ok": True,
        "format": FORMAT_TIMINGS,
        "frames_found": 1,
        "frames_agreeing": 1,
        "frame": stored,
        "frequency_hz": int(frequency_hz) if frequency_hz else None,
        "frequency_source": frequency_source if frequency_hz else None,
        "gap_us": int(gap_us) if gap_us else identity.gap_us,
        "gap_source": RF_GAP_MEASURED if gap_us else identity.gap_source,
        "repeats_observed": 1,
        "fingerprint": identity.fingerprint,
        "frame_hash": identity.frame_hash,
        "header_shape": identity.header_shape,
    }


def apply_code(row: Any, result: dict[str, Any]) -> None:
    """Write a validated paste onto a radio row, as a capture would.

    Every identity field is replaced; the knobs a user set (send count,
    alias, spacing) are left alone. A paste without a frequency keeps
    the row's own. Rows that keep a fingerprint (a Sniffer row) get the
    new one; a device command has none stored, it is recomputed from
    the frame.
    """
    row.medium = MEDIUM_RF
    row.protocol = RF_PROTOCOL
    row.code = None
    row.raw_timings = list(result["frame"])
    row.byte_hash = result["frame_hash"]
    row.rf_frame_hash = result["frame_hash"]
    row.rf_repeats_observed = result["repeats_observed"]
    row.rf_frame_gap_us = result["gap_us"]
    row.rf_frame_gap_source = result["gap_source"]
    row.rf_header_shape = result.get("header_shape")
    row.rf_short_mark_us = None
    row.rf_modulation = getattr(row, "rf_modulation", None) or "OOK"
    if result.get("frequency_hz"):
        row.rf_frequency_hz = int(result["frequency_hz"])
        row.rf_frequency_source = result.get("frequency_source") or SOURCE_USER
    for name in ("decoded_protocol", "decoded_address", "decoded_command",
                 "decoded_fingerprint", "decoded_extras", "decode_covers"):
        if hasattr(row, name):
            setattr(row, name, None)
    # A rolling code is filed by its fixed part, as a heard press is
    # (``signal_monitor._normalize_rf``), so a pasted press of a button
    # is that button.
    from .rf_family import rolling_identity

    rolling = rolling_identity(
        row.raw_timings, frequency_hz=getattr(row, "rf_frequency_hz", None)
    )
    if rolling is not None and hasattr(row, "decoded_fingerprint"):
        row.decoded_fingerprint = rolling.fingerprint
        if hasattr(row, "decode_covers"):
            row.decode_covers = True
    if hasattr(row, "fingerprint"):
        row.fingerprint = result["fingerprint"]


def set_frequency(row: Any, frequency_hz: int) -> None:
    """The user's frequency for a radio row: the editor's field, the one
    step of the frequency ladder a user takes (go, decision 5)."""
    row.rf_frequency_hz = int(frequency_hz)
    row.rf_frequency_source = SOURCE_USER


def _single_frame(capture: Any) -> list[int]:
    """The capture's frame in the stored shape: one frame, its gap last
    when the gap was measured (rf-send-doors.md section 1)."""
    frame = [int(v) for v in capture.frame]
    if capture.gap_source == RF_GAP_MEASURED and frame and frame[-1] > 0:
        frame.append(-int(capture.gap_us))
    return frame


def to_sub(frame: list[int], frequency_hz: int | None, gap_us: int | None = None) -> str:
    """One frame as a Flipper SubGhz RAW file.

    The frame is written once, ending on its gap so a Flipper replaying
    it in a loop leaves the gap between repeats. ``Frequency`` is 0 when
    the code has none yet; a Flipper asks for one then, as HAIR does.
    """
    values = [int(v) for v in frame if v]
    if values and values[-1] > 0 and gap_us:
        values.append(-int(gap_us))
    lines = [
        _SUB_HEADER,
        "Version: 1",
        f"Frequency: {int(frequency_hz or 0)}",
        f"Preset: {_SUB_PRESET}",
        "Protocol: RAW",
    ]
    for start in range(0, len(values), _SUB_LINE_VALUES):
        chunk = values[start:start + _SUB_LINE_VALUES]
        lines.append("RAW_Data: " + " ".join(str(v) for v in chunk))
    return "\n".join(lines) + "\n"
