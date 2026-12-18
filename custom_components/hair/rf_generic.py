"""The generic radio reader: a frame read, and built, from its map.

A family whose map says ``reader: generic`` has no code of its own. Its
map describes the frame (``rf_maps/SCHEMA.md``): the coding and the
half-symbol, the lead-in in front of the bits, how many bits and how
they may be aligned, the check, and which bytes are which field. This
module reads a frame by that description and builds one from fields,
which is what a map's ``vectors`` are tested with.

One coding today: Manchester, a high half then a low half for a 1.

Reading, step by step:

1. **The lead-in.** The bits start after the last run longer than the
   map's ``lead_in`` (the last edge, which may be the receiver's idle,
   is not counted).
2. **The half-symbol** is measured on the frame: the median of the
   widths up to 1.45 times the shortest. It must sit in the map's band.
3. **A long last run** (over 2.5 halves) is the receiver's own idle run
   on from the last bit, and is dropped; it may hold the last bit's last
   half, which step 5 puts back.
4. **Levels.** Each width is one half or two (0.6 to 1.45, 1.55 to
   2.5), high then low in turn from the first width kept, whichever way
   up the receiver has them.
5. **Alignment.** Each of the map's alignments is tried in turn:
   ``drop_half`` (a start half in front of the bits), ``as_is``, and
   ``lost_zero`` (a first 0 whose low half was lost in the silence
   before the frame). A stream one half short gets it back as the other
   level. Every bit must have an edge in its middle.
6. **Unmixing.** Where the map says some bytes are sent xored with
   another byte of the same frame, that byte is taken out of them.
7. **The check.** Only a read whose check holds counts: a sum, or a
   CRC-8 (start 0, no reflection), over the bytes as unmixed.

A counter may be sent xored with fields of the frame; the map names
them, and the read takes them out.

Nothing here knows a family, and nothing here sends: ``build`` makes
the timings of a frame from fields a caller gives.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median

from .identity import canonical_edges
from .rf_registry import (
    ALIGN_DROP_HALF,
    ALIGN_LOST_ZERO,
    CHECK_CRC8,
    CHECK_SUM,
    GenericSpec,
)

# A width over the frame's half-symbol: one half, or two.
_ONE_HALF = (0.6, 1.45)
_TWO_HALVES = (1.55, 2.5)


@dataclass(frozen=True)
class GenericRead:
    """One frame read by its map: the unit, the fields as hex in the
    map's order, and the counter (None for a family without one)."""

    unit_us: int
    fields: tuple[tuple[str, str], ...]
    counter: int | None


def _halves(width: float, half: float) -> int | None:
    ratio = width / half
    if _ONE_HALF[0] <= ratio <= _ONE_HALF[1]:
        return 1
    if _TWO_HALVES[0] <= ratio <= _TWO_HALVES[1]:
        return 2
    return None


def _bits_of(levels: list[int], total: int) -> list[int] | None:
    # One half short: the last half ran into the silence after the frame.
    # It is the other half of the last bit, so the other level.
    if len(levels) == 2 * total - 1:
        levels = [*levels, 1 - levels[-1]]
    if len(levels) != 2 * total:
        return None
    bits: list[int] = []
    for first, second in zip(levels[0::2], levels[1::2], strict=True):
        if first == second:
            return None
        bits.append(first)
    return bits


def _check_value(spec: GenericSpec, plain: list[int]) -> int:
    """The check over a frame's bytes as unmixed."""
    if spec.check_kind == CHECK_SUM:
        return (sum(plain[i] for i in spec.check_over) + spec.check_add) & 0xFF
    if spec.check_kind == CHECK_CRC8:
        crc = 0
        for index in spec.check_over:
            crc ^= plain[index]
            for _ in range(8):
                crc = ((crc << 1) ^ spec.check_poly) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
        return crc
    raise ValueError(f"unknown check: {spec.check_kind}")


def _counter_fold(spec: GenericSpec, plain: list[int]) -> int:
    """What the counter is sent xored with: the map's fields."""
    where = dict(spec.fields)
    fold = 0
    for name in spec.counter_xor:
        fold ^= _number(plain, where[name])
    return fold


def _number(data: list[int], where: tuple[int, ...]) -> int:
    value = 0
    for index in where:
        value = value << 8 | data[index]
    return value


def read(frame: list[int] | tuple[int, ...] | None, spec: GenericSpec) -> GenericRead | None:
    """The frame as its map reads it, or None."""
    edges = canonical_edges(list(frame or []))
    if spec.lead_over_us is not None:
        longs = [i for i, width in enumerate(edges[:-1]) if width > spec.lead_over_us]
        if longs:
            start = longs[-1] + 1
            # After a pause (a space) comes a mark.
            if spec.lead_on_mark and start % 2:
                return None
            edges = edges[start:]
    if len(edges) < spec.bits:
        return None
    shortest = min(edges)
    half = median(width for width in edges if width <= _ONE_HALF[1] * shortest)
    if not spec.half_us[0] <= half <= spec.half_us[1]:
        return None
    if edges[-1] > _TWO_HALVES[1] * half:
        edges = edges[:-1]
    levels: list[int] = []
    level = 1
    for width in edges:
        count = _halves(width, half)
        if count is None:
            return None
        levels += [level] * count
        level ^= 1
    total = len(spec.start_bits) + spec.bits
    start_bits = [int(bit) for bit in spec.start_bits]
    for align in spec.align:
        if align == ALIGN_DROP_HALF:
            stream = levels[1:]
        elif align == ALIGN_LOST_ZERO:
            stream = [0, *levels]
        else:
            stream = levels
        bits = _bits_of(stream, total)
        if bits is None or bits[:len(start_bits)] != start_bits:
            continue
        bits = bits[len(start_bits):]
        data = [
            int("".join(map(str, bits[8 * i: 8 * i + 8])), 2)
            for i in range(spec.bits // 8)
        ]
        plain = list(data)
        if spec.unmix_with is not None:
            for index in spec.unmix_bytes:
                plain[index] = data[index] ^ data[spec.unmix_with]
        check = data[spec.check_equals]
        if _check_value(spec, plain) != check:
            continue
        if any(data[index] != check for index in spec.check_also):
            continue
        return GenericRead(
            unit_us=spec.unit_us if spec.unit_us is not None else round(half),
            fields=tuple(
                (name, "".join(f"{plain[i]:02X}" for i in where))
                for name, where in spec.fields
            ),
            counter=(
                _number(plain, spec.counter_bytes) ^ _counter_fold(spec, plain)
                if spec.counter_bytes is not None else None
            ),
        )
    return None


def build(
    spec: GenericSpec, fields: dict[str, str], counter: int | None = None,
    *, half_us: float | None = None,
) -> list[int]:
    """One frame's timings from its fields: signed, mark first, no gap.

    ``fields`` are hex, as ``read`` gives them, one per field of the map.
    The frame is as a receiver with a short idle files it: a start half
    in front when the map's first alignment drops one, and a last low
    half left to the silence. ``ValueError`` for a field that is
    missing, unknown or too wide, or a counter the map has no place for.
    """
    data = [0] * (spec.bits // 8)
    names = [name for name, _ in spec.fields]
    if sorted(fields) != sorted(names):
        raise ValueError(f"the fields are {names}")
    for name, where in spec.fields:
        value = int(str(fields[name]), 16)
        if value < 0 or value >= 1 << (8 * len(where)):
            raise ValueError(f"{name} does not fit {len(where)} bytes")
        for offset, index in enumerate(reversed(where)):
            data[index] = (value >> (8 * offset)) & 0xFF
    if spec.counter_bytes is None:
        if counter is not None:
            raise ValueError("the map has no counter")
    else:
        size = 8 * len(spec.counter_bytes)
        if counter is None or not 0 <= int(counter) < 1 << size:
            raise ValueError(f"the counter is {size} bits")
        sent = int(counter) ^ _counter_fold(spec, data)
        for offset, index in enumerate(reversed(spec.counter_bytes)):
            data[index] = (sent >> (8 * offset)) & 0xFF
    # The check is over the bytes as unmixed; then they are mixed.
    check = _check_value(spec, data)
    data[spec.check_equals] = check
    if spec.unmix_with is not None:
        for index in spec.unmix_bytes:
            data[index] ^= data[spec.unmix_with]
    for index in spec.check_also:
        data[index] = check
    bits = [int(bit) for bit in spec.start_bits]
    bits += [(byte >> (7 - i)) & 1 for byte in data for i in range(8)]
    levels = [1] if spec.align[0] == ALIGN_DROP_HALF else []
    for bit in bits:
        levels += [1, 0] if bit else [0, 1]
    runs: list[int] = []
    for level in levels:
        if runs and (runs[-1] > 0) == bool(level):
            runs[-1] += 1 if level else -1
        else:
            runs.append(1 if level else -1)
    if runs[0] < 0:
        runs.pop(0)  # a frame starts on a mark
    if runs[-1] < 0:
        runs.pop()  # a last low half runs into the silence
    half = half_us if half_us is not None else (
        spec.unit_us if spec.unit_us is not None else sum(spec.half_us) / 2
    )
    return [round(count * half) for count in runs]
