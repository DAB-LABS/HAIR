"""The Sniffer card of a radio code no reader reads: its kind.

A frame no family reader reads was filed by how many pulses it has
(``rf_frames.device_key``). That holds for a pulse-width code, whose
count is the same on every press, and fails for a self-clocking one: in
a Manchester code two short pulses become one long one wherever two
equal levels meet, so the count follows the data and one remote is
spread over a card per count. A receiver that also hears a lead-in in
front of the bits never agrees with one that does not.

Here the card is keyed by what kind of code the frame is, with nothing
of what it says:

    DEV:RF:fmt:<coding>:<unit>:<bits>

- **coding**: pulse-width (``pwm``: marks of two widths, every mark and
  its space one period long), pulse-distance (``ppm``: marks of one
  width, spaces of two) or Manchester (``mc``: every mark and space one
  or two half-symbols, and the levels pair off into bits).
- **unit**, in microseconds, taken where a receiver's widening of marks
  cancels: the period of a pulse-width code, the short pair of a
  pulse-distance one, the half-symbol of a Manchester one (the mean of
  a short mark and a short space).
- **bits**: the symbols of a pulse-width or pulse-distance body; the
  bits of a Manchester frame, a last half lost in the silence after it
  put back and a single half in front of the first whole bit not
  counted, so the count is the same on every press and every receiver.

A lead-in is skipped before a Manchester frame is read: everything up
to the last run at least four times as long as what follows it.

The card stands for the kind of code, not one remote: without a reader
nothing says which bits are the address, so two remotes of one unread
kind share it, their buttons still rows of their own. The unit in the
key is the first frame's; a later frame of the same coding and length
joins the card when its unit is within 15 percent (``nearest_card``),
so a remote whose unit sits between two round numbers is not split.

``read_bits`` gives the same kind with the bits the frame carries, and
nothing of what they mean: Recognize Remote (``rf_learn``) compares
them press against press.

Only a frame HAIR has not filed before is keyed here: a row is found by
its own identity first and stays on the card it has. A frame a reader
reads, the 24-symbol address-first kind, and a frame of none of these
codings keep the key they had.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median

from .identity import NORM_LEVEL_MIN_RATIO, _value_levels, canonical_edges
from .rf_frames import FramePiece, split_body

_LOGGER = logging.getLogger(__name__)

PREFIX = "DEV:RF:fmt"
# The key of a recognized remote's card: one card a remote, with a short
# id of its own, since two remotes of one kind share the kind's key.
RECOGNIZED_PREFIX = "DEV:RF:rfl"


def recognized_key() -> str:
    """A new key for a recognized remote's card."""
    import uuid

    return f"{RECOGNIZED_PREFIX}:{uuid.uuid4().hex[:12]}"


def is_recognized_key(key: object) -> bool:
    """Is this the key of a recognized remote's card?"""
    return isinstance(key, str) and key.startswith(f"{RECOGNIZED_PREFIX}:")


def is_pulse_count_key(key: object) -> bool:
    """Is this a card keyed by its codes' pulse count alone
    (``DEV:RF:<edges>:h<n>``)? A code no reader reads, and no format
    the plain reader knows, files under such a key. The address-first
    kind, whose key ends in its address, is not one."""
    if not isinstance(key, str) or not key.startswith("DEV:RF:"):
        return False
    parts = key.split(":")
    return (
        len(parts) == 4
        and parts[2].isdigit()
        and parts[3].startswith("h")
        and parts[3][1:].isdigit()
    )


def unread_by_any(frame: Iterable[int] | None, frequency_hz: int | None = None) -> bool:
    """Is this radio frame one no family reader and no format reads?
    A card keyed by pulse count can also hold codes a family reader
    reads (a fixed-code remote with no map of its own): those are never
    counted as a code that changes on every press. Never raises: a
    frame that cannot be checked is not counted."""
    from .rf_family import read_by_a_family

    timings = list(frame or [])
    if not timings:
        return False
    try:
        return (
            not read_by_a_family(timings, frequency_hz=frequency_hz)
            and format_key(timings) is None
        )
    except Exception:  # a check must never cost a capture its filing
        _LOGGER.debug("Unread frame check failed", exc_info=True)
        return False


CODING_PWM = "pwm"
CODING_PPM = "ppm"
CODING_MC = "mc"
_CODINGS = (CODING_PWM, CODING_PPM, CODING_MC)

# The fewest symbols or bits a frame may have to be given a kind.
MIN_BITS = 8
# A pulse-width pair may sit this far from the frame's median period.
_PERIOD_TOLERANCE = 0.25
# A pulse-distance code's long space over its short one, at least.
_PPM_SPACE_RATIO = 1.8
# A Manchester width over its polarity's half-symbol: one half, or two.
_ONE_HALF = (0.6, 1.45)
_TWO_HALVES = (1.55, 2.5)
# A run this many times what follows it ends a lead-in.
_LEAD_IN_FACTOR = 4.0
# A card's unit and a frame's may differ by this share and be one kind.
UNIT_TOLERANCE = 0.15


@dataclass(frozen=True)
class Format:
    """What kind of code a frame is."""

    coding: str
    unit_us: int
    bits: int

    @property
    def key(self) -> str:
        return f"{PREFIX}:{self.coding}:{round(self.unit_us / 10) * 10}:{self.bits}"


def read_format(frame: list[int] | tuple[int, ...] | None) -> Format | None:
    """The kind of code one frame is, or None when it is none of the
    three codings. ``frame`` is a row's frame: signed timings, mark
    first, the gap last when there is one. Never raises."""
    try:
        edges = [abs(int(v)) for v in canonical_edges(list(frame or []))]
        if len(edges) < 2 * MIN_BITS or min(edges) <= 0:
            return None
        return _pulse_pairs(edges) or _manchester(edges)
    except (ArithmeticError, IndexError, TypeError, ValueError):
        return None


def read_bits(
    frame: list[int] | tuple[int, ...] | None,
) -> tuple[Format, str] | None:
    """The kind of code one frame is, as ``read_format`` gives it, with
    the bits it carries as a string of 0 and 1, first sent first; or None
    when it is none of the three codings. Never raises.

    - pulse-width: a long mark is 1, a short one 0;
    - pulse-distance: a long space is 1, a short one 0;
    - Manchester: the first half of each bit, high 1 and low 0. A
      receiver that hears every level the other way up reads every bit
      the other way up too, so bits read on one receiver are compared
      with bits read on the same kind of receiver.

    Nothing here says what the bits mean: no field, no check, no counter.
    """
    try:
        edges = [abs(int(v)) for v in canonical_edges(list(frame or []))]
        if len(edges) < 2 * MIN_BITS or min(edges) <= 0:
            return None
        return _pulse_pairs_read(edges) or _manchester_read(edges)
    except (ArithmeticError, IndexError, TypeError, ValueError):
        return None


def format_key(frame: list[int] | tuple[int, ...] | None) -> str | None:
    """The card key of an unread frame's kind, or None."""
    read = read_format(frame)
    return read.key if read is not None else None


def _level_count(values: list[int]) -> int:
    return len(set(_value_levels(values, NORM_LEVEL_MIN_RATIO)))


def _pulse_pairs(edges: list[int]) -> Format | None:
    """Pulse-width or pulse-distance: the frame's body as pairs."""
    read = _pulse_pairs_read(edges)
    return read[0] if read is not None else None


def _pulse_pairs_read(edges: list[int]) -> tuple[Format, str] | None:
    """``_pulse_pairs`` with the bits: a long mark (pulse-width) or a
    long space (pulse-distance) is 1."""
    parts = split_body(FramePiece(tuple(edges), None))
    body = list(parts.body)
    pairs = len(body) // 2
    if pairs < MIN_BITS:
        return None
    firsts, seconds = body[0:2 * pairs:2], body[1:2 * pairs:2]
    marks, spaces = (firsts, seconds) if parts.body_starts_on_mark else (seconds, firsts)
    mark_levels, space_levels = _level_count(marks), _level_count(spaces)
    sums = [a + b for a, b in zip(firsts, seconds, strict=True)]
    period = median(sums)
    if mark_levels == 2 and space_levels == 2:
        if all(abs(s - period) <= _PERIOD_TOLERANCE * period for s in sums):
            middle = (min(marks) + max(marks)) / 2
            bits = "".join("1" if mark > middle else "0" for mark in marks)
            return Format(CODING_PWM, round(period), pairs), bits
        return None
    if mark_levels == 1 and space_levels == 2:
        short = min(spaces)
        shorts = [s for s in spaces if s < _PPM_SPACE_RATIO * short]
        if len(shorts) == len(spaces):
            return None
        bits = "".join("0" if space < _PPM_SPACE_RATIO * short else "1" for space in spaces)
        return Format(CODING_PPM, round(median(marks) + median(shorts)), pairs), bits
    return None


def _halves(width: int, half: float) -> int | None:
    ratio = width / half
    if _ONE_HALF[0] <= ratio <= _ONE_HALF[1]:
        return 1
    if _TWO_HALVES[0] <= ratio <= _TWO_HALVES[1]:
        return 2
    return None


def _manchester(edges: list[int]) -> Format | None:
    """Manchester: every width one or two half-symbols, and the levels
    pairing off into bits."""
    read = _manchester_read(edges)
    return read[0] if read is not None else None


def _manchester_read(edges: list[int]) -> tuple[Format, str] | None:
    """``_manchester`` with the bits: the first half of each pair, and a
    last single half (a bit whose second half ran into the silence) as
    the bit it begins."""
    # The lead-in: everything up to the last run at least four times as
    # long as every width after it. ``start`` keeps the level: an even
    # index is a mark.
    start = 0
    longest_after = 0
    for index in range(len(edges) - 1, 0, -1):
        longest_after = max(longest_after, edges[index])
        if (
            edges[index - 1] >= _LEAD_IN_FACTOR * longest_after
            and len(edges) - index >= 2 * MIN_BITS
        ):
            start = index
            break
    data = edges[start:]
    if len(data) < 2 * MIN_BITS:
        return None
    half_of = {}
    for parity in (0, 1):
        widths = data[parity::2]
        shortest = min(widths)
        half_of[parity] = median(w for w in widths if w <= _ONE_HALF[1] * shortest)
    # A long last run is the receiver's own idle run on from the last
    # bit; it may hold the last bit's last half, which the count below
    # puts back.
    last_parity = (len(data) - 1) % 2
    if data[-1] > _TWO_HALVES[1] * half_of[last_parity]:
        data = data[:-1]
    levels: list[int] = []
    doubles = 0
    for offset, width in enumerate(data):
        count = _halves(width, half_of[offset % 2])
        if count is None:
            return None
        doubles += count - 1
        levels += [1 - (start + offset) % 2] * count
    # A run of one width alone (a lead-in with nothing after it) says
    # nothing: a code has both widths.
    if doubles < 2:
        return None
    # The pairing whose every pair has an edge in its middle. A single
    # half in front of it is a start half, or the end of the lead-in,
    # and is not a bit; a single half after it is a bit whose last half
    # ran into the silence.
    for lead in (0, 1):
        body = levels[lead:]
        whole = len(body) // 2
        if whole >= MIN_BITS and all(
            body[2 * i] != body[2 * i + 1] for i in range(whole)
        ):
            unit = (half_of[0] + half_of[1]) / 2
            bits = "".join(str(body[2 * i]) for i in range(whole + len(body) % 2))
            return Format(CODING_MC, round(unit), whole + len(body) % 2), bits
    return None


def parse_key(key: str | None) -> Format | None:
    """A format card's key as its kind, or None for any other key."""
    parts = (key or "").split(":")
    if len(parts) != 6 or ":".join(parts[:3]) != PREFIX or parts[3] not in _CODINGS:
        return None
    if not (parts[4].isdecimal() and parts[5].isdecimal()):
        return None
    return Format(parts[3], int(parts[4]), int(parts[5]))


def nearest_card(key: str, cards: Iterable[str | None]) -> str:
    """The card a frame of this kind joins: one of the same coding and
    length whose unit is within ``UNIT_TOLERANCE`` of the frame's, the
    nearest of several; else the frame's own key. Any other key is
    returned as it is."""
    kind = parse_key(key)
    if kind is None:
        return key
    best: tuple[float, str] | None = None
    for card in cards:
        other = parse_key(card)
        apart = _apart(kind, other) if other is not None else None
        if apart is not None and (best is None or (apart, card) < best):
            best = (apart, str(card))
    return best[1] if best is not None else key


def _apart(kind: Format, other: Format) -> float | None:
    """How far apart two kinds' units are, as a share, or None when they
    are not one kind: another coding, another length, or units more
    than ``UNIT_TOLERANCE`` apart."""
    if (other.coding, other.bits) != (kind.coding, kind.bits):
        return None
    apart = abs(other.unit_us - kind.unit_us) / max(other.unit_us, kind.unit_us, 1)
    return apart if apart <= UNIT_TOLERANCE else None


def same_kind(kind: Format, other: Format) -> bool:
    """Two frames are one kind of code: the same coding and length, and
    units within ``UNIT_TOLERANCE``."""
    return _apart(kind, other) is not None
