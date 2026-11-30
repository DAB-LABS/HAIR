"""Code layout: a stateful remote described as a bit-field lookup table.

An air-conditioner remote sends its whole state on every press, so the
codes it can send are one message with a handful of fields swapped. A
code layout describes that message once and builds the one code a state
needs, when it is needed, instead of storing every code. A remote with
half-degree steps, six fan speeds, six vane positions and four presets
has tens of thousands of states; its layout is a few kilobytes and never
grows with the number of states.

Shape::

    {
      "carrier_hz": 38000,
      "bit_order": "lsb_first",
      "timing": {"header_mark": 9000, "header_space": 4500, "bit_mark": 620,
                 "zero_space": 540, "one_space": 1600, "frame_gap": 20000},
      "axes": {"mode": ["cool", "heat"], "fan": ["auto", "low", "high"],
               "temp": {"min": 16, "max": 30, "step": 1}},
      "frames": [{"bits": 64, "template": "C4D3648000000000"}],
      "fields": [
        {"name": "power", "at": "5.0", "bits": 1, "axis": "power",
         "map": {"off": 0, "on": 1}},
        {"name": "mode", "at": "5.1", "bits": 3, "axis": "mode",
         "map": {"cool": 3, "heat": 1}},
        {"name": "temp", "at": "6.0", "bits": 5, "axis": "temp",
         "linear": {"scale": 1, "offset": -16}},
        {"name": "sum", "at": "7.0", "bits": 8,
         "fn": "sum", "over": [{"bytes": [0, 6]}]}
      ],
      "off": {"mode": "cool", "fan": "auto", "temp": 24}
    }

Positions. ``"at"`` is ``"byte.bit"`` (bit 0 is the byte's least
significant bit) or a plain integer ``byte * 8 + bit``. A field fills
``bits`` bits upward from there and may cross into the next byte; its
value's least significant bit lands at ``at``. ``bit_order`` only says
which end of each byte goes on the wire first, never how positions are
numbered, so a layout reads the same whichever way its remote sends.
``shift`` writes ``value >> shift``, which splits one value across two
fields wherever a remote puts the pieces; ``value_bits`` (default
``bits + shift``) is the width of the whole value, which is what the
encoding must fit, so each piece of a split names the full width.

A field is one of:

- a constant: ``{"const": n}``;
- a setting: ``{"axis": a, ...}`` encoded by ``map`` (a lookup table,
  with ``else`` for labels it leaves out) or ``linear`` (``value * scale
  + offset``, rounded ``nearest`` or ``floor``, for temperatures), then
  any ``encode`` steps in order: ``bcd``, ``reverse`` (bit order within
  the field), ``invert`` (complement within the field), ``swap_nibbles``.
  ``by_mode`` replaces the encoding in particular modes: an object of the
  same keys, or ``{"const": n}`` for a mode that ignores the setting. An
  axis that no field reads in a mode is absent from that mode's states;
- a derived field: ``{"fn": ...}``, computed from other bits after every
  setting is written, in the order the fields are listed. See ``FUNCTIONS``.

The functions, each found in real remote families:

- ``sum`` / ``xor`` over ``over`` in ``unit`` byte (default), nibble or
  bit, plus ``add``; ``negate`` for a check that falls as the payload
  rises (Fujitsu's ``0xD0 - sum``); ``each`` transforms each unit before
  it is summed (``reverse``, ``invert``, ``swap_nibbles``) and ``then``
  transforms the result. 8-bit sums: Panasonic, Daikin, Mitsubishi, AUX,
  TCL (``add: 15``), Haier, Electra, Argo. Nibble sums: Gree (``add: 10``,
  reading both frames), Daikin64, Kelvinator. Sums of bit-reversed bytes:
  Hitachi, Vestel. Exclusive or: Toshiba, Whirlpool, Sharp.
- ``count_ones`` / ``count_zeros``: how many bits are set or clear, plus
  ``add``, with ``then`` (Samsung's checksum counts the clear bits of a
  frame and inverts the count).
- ``parity``: 1 when the number of set bits is odd (``"odd": true``,
  the default) or even.
- ``crc``: a CRC of ``width`` 8 or 16 bits with ``poly``, ``init``,
  ``refin``, ``refout`` and ``xorout``, over whole bytes.
- ``invert`` / ``reverse`` / ``swap_nibbles`` / ``copy`` of the bits at
  ``of`` (``{"frame", "at", "bits"}``): the complement byte of Mitsubishi
  Heavy, Midea/Coolix and ZHLT01, a reversed nibble, a repeated field.

``over`` is a list of segments, each ``{"frame", "bytes": [first, last]}``
(inclusive), ``{"frame", "nibbles": [[byte, "low" | "high"], ...]}`` or
``{"frame", "bits": [first_at, last_at]}``. ``frame`` defaults to the
field's own frame.

A frame is ``{"bits", "template", "header", "gap", "lead", "end",
"copy_of"}``: ``bits`` on the wire (the last byte may be partial),
``template`` the constant background as hex, ``header`` this frame's
``[mark, space]`` or ``null`` for none, ``gap`` the space after its
footer mark, ``lead`` / ``end`` extra ``[mark, space]`` pairs before the
header and after the gap, and ``copy_of`` an earlier frame it repeats
bit for bit (Midea/Coolix, Mitsubishi).

Bounded on purpose. Nothing here loops over anything a file can make
large: a code is built by writing each field once and computing each
derived field once over a fixed span. The layout is checked whole when
it is parsed, so a build cannot fail for a state the axes declare.

Pure: this module imports nothing from HAIR.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import product
from typing import Any

PRONTO_CLOCK_US = 0.241246

MAX_FRAMES = 8
MAX_FRAME_BITS = 1024
MAX_FIELDS = 256
MAX_AXIS_VALUES = 64
MAX_TEMP_STEPS = 256
MAX_EXTRA_PAIRS = 8
MAX_WITNESSES = 64
MAX_US = 200_000

AXES = ("mode", "fan", "swing", "temp", "preset")
LIST_AXES = ("mode", "fan", "swing", "preset")
POWER = ("on", "off")
#: A function's two values: an on/off feature the remote sends with every
#: state (nanoe-X, ionizer, beep, ...), not a setting of the lattice.
FUNCTION_VALUES = ("off", "on")
MAX_FUNCTIONS = 16
_FUNCTION_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")

SETTING_ENCODES = ("bcd", "reverse", "invert", "swap_nibbles")
REDUCERS = ("sum", "xor")
COUNTERS = ("count_ones", "count_zeros")
COPIERS = ("invert", "reverse", "swap_nibbles", "copy")
FUNCTIONS = (*REDUCERS, *COUNTERS, "parity", "crc", *COPIERS)
UNITS = {"byte": 8, "nibble": 4, "bit": 1}

TIMING_REQUIRED = ("bit_mark", "zero_space", "one_space", "frame_gap")
TIMING_OPTIONAL = ("header_mark", "header_space", "footer_mark", "lead_out",
                   "zero_mark", "one_mark")

_AT = re.compile(r"^(\d+)\.([0-7])$")


# ---------------------------------------------------------------------------
# The parsed layout
# ---------------------------------------------------------------------------


@dataclass
class Encoding:
    """How a setting becomes bits: exactly one of const, table, linear."""

    const: int | None = None
    table: dict[str, int] | None = None
    default: int | None = None
    linear: tuple[float, float, str] | None = None
    steps: tuple[str, ...] = ()


@dataclass
class Segment:
    """Units a derived field reads: absolute bit positions in one frame,
    grouped into units of ``width`` bits (least significant bit first)."""

    frame: int
    units: list[tuple[int, int]]      # (start bit, width)


@dataclass
class Field:
    name: str
    frame: int
    at: int
    bits: int
    shift: int = 0
    value_bits: int = 0
    axis: str | None = None
    encoding: Encoding | None = None
    by_mode: dict[str, Encoding] = field(default_factory=dict)
    fn: str | None = None
    over: list[Segment] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def derived(self) -> bool:
        return self.fn is not None


@dataclass
class Frame:
    bits: int
    template: list[int]
    header: tuple[int, int] | None
    gap: int
    lead: list[tuple[int, int]]
    end: list[tuple[int, int]]
    copy_of: int | None = None


@dataclass
class Layout:
    carrier_hz: int
    bit_order: str
    timing: dict[str, int]
    axes: dict[str, list]             # label lists; temp is a float list
    frames: list[Frame]
    fields: list[Field]
    off: dict[str, Any] | None
    off_pronto: str | None
    witnesses: list[tuple[dict, str]]
    # On/off functions (``FUNCTION_VALUES``), each also in ``axes`` with
    # those two values so a field encodes it like any setting. They ride
    # on every state rather than multiplying the lattice: a function is a
    # switch beside the thermostat, not a cell of it.
    functions: list[str] = field(default_factory=list)

    # -- the states -----------------------------------------------------

    def reads(self, axis: str, mode: str) -> bool:
        """Whether any field encodes ``axis`` in ``mode``."""
        for f in self.fields:
            if f.axis != axis:
                continue
            enc = f.by_mode.get(mode, f.encoding)
            if enc is not None and enc.const is None:
                return True
        return False

    def mode_axes(self, mode: str) -> list[str]:
        return [a for a in ("fan", "swing", "temp", "preset")
                if self.axes.get(a) and self.reads(a, mode)]

    def states(self) -> Iterator[dict]:
        """Every power-on state, lazily, mode by mode. Never materialized:
        a large remote's state count is the point of this module."""
        for mode in self.axes["mode"]:
            present = self.mode_axes(mode)
            for combo in product(*(self.axes[a] for a in present)):
                yield {"mode": mode, "power": "on",
                       **dict(zip(present, combo, strict=True))}

    def state_count(self) -> int:
        """Every power-on state the layout builds, functions included."""
        return sum(
            math.prod(len(self.axes[a]) for a in self.mode_axes(m))
            for m in self.axes["mode"]
        ) * len(FUNCTION_VALUES) ** len(self.functions)

    def complete(self, state: dict) -> dict:
        """``state`` with every axis this mode reads filled with its first
        value, and power defaulting to on."""
        mode = state.get("mode", self.axes["mode"][0])
        out = {"mode": mode, "power": state.get("power", "on")}
        for a in self.mode_axes(mode):
            out[a] = state.get(a, self.axes[a][0])
        for fn in self.functions:
            out[fn] = state.get(fn, FUNCTION_VALUES[0])
        return out

    def off_state(self) -> dict | None:
        if self.off is None:
            return None
        return {**self.complete(self.off), "power": "off"}


# ---------------------------------------------------------------------------
# Bit primitives (pure, also the public function library)
# ---------------------------------------------------------------------------


def mask(width: int) -> int:
    return (1 << width) - 1


def reverse_bits(value: int, width: int) -> int:
    out = 0
    for _ in range(width):
        out = (out << 1) | (value & 1)
        value >>= 1
    return out


def invert_bits(value: int, width: int) -> int:
    return ~value & mask(width)


def swap_nibbles(value: int, width: int = 8) -> int:
    if width != 8:
        return value
    return ((value & 0x0F) << 4) | (value >> 4)


def to_bcd(value: int) -> int:
    out, shift = 0, 0
    while True:
        out |= (value % 10) << shift
        value //= 10
        shift += 4
        if not value:
            return out


def popcount(value: int) -> int:
    return bin(value).count("1")


def crc(data: list[int], width: int, poly: int, init: int = 0,
        refin: bool = False, refout: bool = False, xorout: int = 0) -> int:
    """A textbook CRC over bytes (the Rocksoft model parameters)."""
    top = 1 << (width - 1)
    reg = init & mask(width)
    for byte in data:
        if refin:
            byte = reverse_bits(byte, 8)
        reg ^= byte << (width - 8)
        for _ in range(8):
            reg = ((reg << 1) ^ poly) if reg & top else (reg << 1)
            reg &= mask(width)
    if refout:
        reg = reverse_bits(reg, width)
    return (reg ^ xorout) & mask(width)


_STEP = {
    "reverse": reverse_bits,
    "invert": invert_bits,
    "swap_nibbles": swap_nibbles,
}


def _apply_steps(value: int, steps: tuple[str, ...], width: int) -> int:
    for step in steps:
        value = to_bcd(value) if step == "bcd" \
            else _STEP[step](value & mask(width), width)
    return value & mask(width)


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------


class _Bits:
    """The frames as mutable bit arrays, positions numbered by byte and
    bit (0 = least significant) regardless of the wire order."""

    def __init__(self, frames: list[Frame]) -> None:
        self.frames = [
            [(f.template[i // 8] >> (i % 8)) & 1 if i // 8 < len(f.template)
             else 0 for i in range(_padded(f.bits))]
            for f in frames
        ]

    def read(self, frame: int, at: int, width: int) -> int:
        bits = self.frames[frame]
        return sum(bits[at + k] << k for k in range(width))

    def write(self, frame: int, at: int, width: int, value: int) -> None:
        bits = self.frames[frame]
        for k in range(width):
            bits[at + k] = (value >> k) & 1

    def byte_values(self, frame: int) -> list[int]:
        bits = self.frames[frame]
        return [sum(bits[i + k] << k for k in range(8))
                for i in range(0, len(bits), 8)]


def _padded(bits: int) -> int:
    return bits + (-bits % 8)


def _encode_setting(enc: Encoding, value: Any, width: int) -> int:
    if enc.const is not None:
        raw = enc.const
    elif enc.table is not None:
        key = _label(value)
        raw = enc.table.get(key, enc.default)
        if raw is None:                       # refused at parse
            raise KeyError(key)
    else:
        scale, offset, rounding = enc.linear  # type: ignore[misc]
        number = float(value) * scale + offset
        raw = math.floor(number + 1e-9) if rounding == "floor" \
            else math.floor(number + 0.5)
    return _apply_steps(raw, enc.steps, width) if enc.steps else raw


def _derive(f: Field, bits: _Bits) -> int:
    p = f.params
    width = f.bits
    if f.fn in COPIERS:
        src_frame, src_at, src_bits = p["of"]
        value = bits.read(src_frame, src_at, src_bits)
        if f.fn == "copy":
            return value & mask(width)
        return _STEP[f.fn](value & mask(src_bits), src_bits) & mask(width)
    units = [bits.read(seg.frame, start, w)
             for seg in f.over for start, w in seg.units]
    if f.fn in REDUCERS:
        each = tuple(p.get("each", ()))
        acc = 0
        for (unit, uw) in zip(units, (w for s in f.over for _, w in s.units), strict=True):
            if each:
                unit = _apply_steps(unit, each, uw)
            acc = acc + unit if f.fn == "sum" else acc ^ unit
        if p.get("negate"):
            acc = -acc
        acc = acc + p.get("add", 0) if f.fn == "sum" else acc ^ p.get("add", 0)
        return _apply_steps(acc & mask(width), tuple(p.get("then", ())), width)
    if f.fn in COUNTERS or f.fn == "parity":
        widths = [w for s in f.over for _, w in s.units]
        ones = sum(popcount(u) for u in units)
        if f.fn == "parity":
            odd = ones % 2 == 1
            return int(odd if p.get("odd", True) else not odd)
        count = ones if f.fn == "count_ones" else sum(widths) - ones
        return _apply_steps((count + p.get("add", 0)) & mask(width),
                            tuple(p.get("then", ())), width)
    # crc
    return crc(units, p["width"], p["poly"], p.get("init", 0),
               p.get("refin", False), p.get("refout", False),
               p.get("xorout", 0)) & mask(width)


def build_frames(layout: Layout, state: dict) -> list[list[int]]:
    """The bits of every frame for ``state``, in wire order.

    ``state`` must be complete (``Layout.complete``) and name values the
    axes declare; the caller checks that, as ``build`` does.
    """
    bits = _Bits(layout.frames)
    mode = state["mode"]
    for f in layout.fields:
        if f.derived:
            continue
        if f.axis is None:
            value = f.encoding.const            # type: ignore[union-attr]
        else:
            enc = f.by_mode.get(mode, f.encoding)
            value = _encode_setting(enc, state.get(f.axis), f.value_bits)
        bits.write(f.frame, f.at, f.bits, (value >> f.shift) & mask(f.bits))
    for f in layout.fields:
        if f.derived:
            value = _derive(f, bits)
            bits.write(f.frame, f.at, f.bits, (value >> f.shift) & mask(f.bits))
    for i, frame in enumerate(layout.frames):
        if frame.copy_of is not None:
            bits.frames[i] = list(bits.frames[frame.copy_of])
    wire = []
    for i, frame in enumerate(layout.frames):
        arr = bits.frames[i]
        out = []
        for n in range(frame.bits):
            byte, k = divmod(n, 8)
            if layout.bit_order == "msb_first":
                last = min(8, frame.bits - byte * 8)
                k = 7 - k if last == 8 else last - 1 - k
            out.append(arr[byte * 8 + k])
        wire.append(out)
    return wire


def frame_bytes(layout: Layout, state: dict) -> list[list[int]]:
    """The bytes of every frame for ``state``, numbered as positions are
    (bit 0 the least significant), a partial last byte zero-padded."""
    wire = build_frames(layout, state)
    out = []
    for frame, bits in zip(layout.frames, wire, strict=True):
        values = [0] * (_padded(frame.bits) // 8)
        for n, bit in enumerate(bits):
            byte, k = divmod(n, 8)
            if layout.bit_order == "msb_first":
                last = min(8, frame.bits - byte * 8)
                k = 7 - k if last == 8 else last - 1 - k
            values[byte] |= bit << k
        out.append(values)
    return out


def build_timings(layout: Layout, state: dict) -> list[int]:
    """Alternating mark/space microseconds for ``state``."""
    t = layout.timing
    zero = (t.get("zero_mark", t["bit_mark"]), t["zero_space"])
    one = (t.get("one_mark", t["bit_mark"]), t["one_space"])
    out: list[int] = []
    wire = build_frames(layout, state)
    for i, (frame, bits) in enumerate(zip(layout.frames, wire, strict=True)):
        for pair in frame.lead:
            out += pair
        if frame.header is not None:
            out += frame.header
        for bit in bits:
            out += one if bit else zero
        last = i == len(layout.frames) - 1
        gap = t.get("lead_out", frame.gap) if last and not frame.end \
            else frame.gap
        out += [t.get("footer_mark", t["bit_mark"]), gap]
        for pair in frame.end:
            out += pair
    return out


def timings_to_pronto(timings: list[int], carrier_hz: int) -> str:
    freq_word = round(1_000_000 / (carrier_hz * PRONTO_CLOCK_US))
    period = freq_word * PRONTO_CLOCK_US
    words = [0, freq_word, len(timings) // 2, 0]
    words += [min(0xFFFF, max(1, round(v / period))) for v in timings]
    return " ".join(f"{w:04X}" for w in words)


class StateError(ValueError):
    """A state the layout does not declare."""


def check_state(layout: Layout, state: dict) -> dict:
    """``state`` completed, or ``StateError`` naming what is wrong."""
    mode = state.get("mode")
    if mode not in layout.axes["mode"]:
        raise StateError(f"mode {mode!r} is not one of {layout.axes['mode']}")
    if state.get("power", "on") not in POWER:
        raise StateError(f"power {state.get('power')!r} is not on or off")
    full = layout.complete(state)
    for axis in layout.mode_axes(mode):
        value = full[axis]
        if axis == "temp":
            number = _num(value)
            if number is None or not any(
                abs(number - t) < 1e-9 for t in layout.axes["temp"]
            ):
                raise StateError(f"temp {value!r} is not on the temperature axis")
            full[axis] = next(t for t in layout.axes["temp"]
                              if abs(number - t) < 1e-9)
        elif value not in layout.axes[axis]:
            raise StateError(f"{axis} {value!r} is not one of {layout.axes[axis]}")
    for fn in layout.functions:
        if full[fn] not in FUNCTION_VALUES:
            raise StateError(f"{fn} {full[fn]!r} is not off or on")
    return full


def build(layout: Layout, state: dict) -> str:
    """The Pronto code for ``state`` (checked), or for power-off when
    ``state`` has ``power: off`` and the layout sends a fixed off code."""
    if state.get("power") == "off" and layout.off_pronto is not None:
        return layout.off_pronto
    full = check_state(layout, state)
    return timings_to_pronto(build_timings(layout, full), layout.carrier_hz)


def build_off(layout: Layout) -> str:
    if layout.off_pronto is not None:
        return layout.off_pronto
    return build(layout, layout.off_state())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Witnesses: captured presses the layout must rebuild
# ---------------------------------------------------------------------------


def pronto_pairs(pronto: str) -> list[tuple[float, float]] | None:
    try:
        words = [int(w, 16) for w in pronto.split()]
    except ValueError:
        return None
    if len(words) < 6 or words[0] != 0 or words[1] == 0:
        return None
    period = words[1] * PRONTO_CLOCK_US
    body = words[4:4 + 2 * (words[2] + words[3])]
    return [(body[i] * period, body[i + 1] * period)
            for i in range(0, len(body) - 1, 2)]


def compare(layout: Layout, state: dict, pronto: str) -> str | None:
    """None when ``pronto`` is the code the layout builds for ``state``,
    else where they first differ.

    Pulse by pulse: each captured duration must be nearer the built one
    than any other duration the code uses, and within a factor of two of
    it. A receiver stretches pulses; it does not turn a zero into a one.
    The capture's last space is not compared.
    """
    captured = pronto_pairs(pronto)
    if captured is None:
        return "the capture is not a learned Pronto code"
    timings = build_timings(layout, state)
    built = list(zip(timings[::2], timings[1::2], strict=True))
    labels = _pair_labels(layout)
    if len(captured) != len(built):
        return f"{len(built)} mark/space pairs, the capture has {len(captured)}"
    marks = sorted({m for m, _ in built})
    spaces = sorted({s for _, s in built})

    def fits(got: float, want: int, alphabet: list[int]) -> bool:
        if want == 0:
            return True
        if not want / 2 <= got <= want * 2:
            return False
        return min(alphabet, key=lambda a: abs(got - a) / max(a, 1)) == want

    for n, ((bm, bs), (cm, cs)) in enumerate(zip(built, captured, strict=True)):
        if not fits(cm, bm, marks):
            return f"{labels[n]} differs from the capture (mark)"
        if n < len(built) - 1 and not fits(cs, bs, spaces):
            return f"{labels[n]} differs from the capture"
    return None


def _pair_labels(layout: Layout) -> list[str]:
    out = []
    for i, frame in enumerate(layout.frames):
        out += [f"frame {i} lead"] * len(frame.lead)
        if frame.header is not None:
            out.append(f"frame {i} header")
        for n in range(frame.bits):
            byte, k = divmod(n, 8)
            if layout.bit_order == "msb_first":
                last = min(8, frame.bits - byte * 8)
                k = 7 - k if last == 8 else last - 1 - k
            out.append(f"frame {i} bit {byte}.{k}")
        out.append(f"frame {i} gap")
        out += [f"frame {i} end"] * len(frame.end)
    return out


def check_witnesses(layout: Layout) -> list[str]:
    """One line per witness the layout does not rebuild."""
    errors = []
    for n, (state, pronto) in enumerate(layout.witnesses):
        try:
            full = check_state(layout, state)
        except StateError as err:
            errors.append(f"witnesses[{n}].state: {err}")
            continue
        why = compare(layout, full, pronto)
        if why:
            errors.append(f"witnesses[{n}]: {why}")
    return errors


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _label(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            return None
    return None


def _us(value: Any) -> int | None:
    v = _int(value)
    return v if v is not None and 0 <= v <= MAX_US else None


def _pair(raw: Any) -> tuple[int, int] | None:
    if isinstance(raw, list) and len(raw) == 2:
        a, b = _us(raw[0]), _us(raw[1])
        if a is not None and b is not None:
            return (a, b)
    return None


def _pairs(raw: Any, path: str, errors: list[str]) -> list[tuple[int, int]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_EXTRA_PAIRS:
        errors.append(f"{path}: a list of up to {MAX_EXTRA_PAIRS} [mark, space]")
        return []
    out = []
    for n, item in enumerate(raw):
        pair = _pair(item)
        if pair is None:
            errors.append(f"{path}[{n}]: [mark, space] in microseconds")
        else:
            out.append(pair)
    return out


def _at(raw: Any) -> int | None:
    if isinstance(raw, str):
        m = _AT.match(raw.strip())
        if m:
            return int(m.group(1)) * 8 + int(m.group(2))
        return None
    v = _int(raw)
    return v if v is not None and v >= 0 else None


def _hex_bytes(raw: Any) -> list[int] | None:
    if isinstance(raw, str):
        text = re.sub(r"[\s:_-]", "", raw)
        if text.lower().startswith("0x"):
            text = text[2:]
        if len(text) % 2 or not re.fullmatch(r"[0-9A-Fa-f]*", text):
            return None
        return [int(text[i:i + 2], 16) for i in range(0, len(text), 2)]
    if isinstance(raw, list):
        out = [_int(v) for v in raw]
        if all(v is not None and 0 <= v <= 255 for v in out):
            return out  # type: ignore[return-value]
    return None


def _parse_functions(raw: Any, path: str, errors: list[str]) -> list[str]:
    """The layout's on/off functions: distinct lowercase names, none a
    setting's own name."""
    if (not isinstance(raw, list) or len(raw) > MAX_FUNCTIONS
            or len(set(map(str, raw))) != len(raw)):
        errors.append(f"{path}: up to {MAX_FUNCTIONS} distinct names")
        return []
    out = []
    for n, name in enumerate(raw):
        if not isinstance(name, str) or not _FUNCTION_NAME.fullmatch(name):
            errors.append(f"{path}[{n}]: lowercase letters, digits and _, "
                          "starting with a letter")
        elif name in (*AXES, "power"):
            errors.append(f"{path}[{n}]: {name!r} is a setting, not a function")
        else:
            out.append(name)
    return out


def _parse_axes(raw: Any, path: str, errors: list[str]) -> dict[str, list]:
    if not isinstance(raw, dict):
        errors.append(f"{path}: required, an object of settings")
        return {}
    out: dict[str, list] = {}
    for key in raw:
        if key not in AXES:
            errors.append(f"{path}.{key}: not a setting ({', '.join(AXES)})")
    for axis in LIST_AXES:
        if axis not in raw:
            continue
        values = raw[axis]
        if (not isinstance(values, list) or not values
                or len(values) > MAX_AXIS_VALUES
                or not all(isinstance(v, str) and v for v in values)
                or len(set(values)) != len(values)):
            errors.append(f"{path}.{axis}: 1..{MAX_AXIS_VALUES} distinct names")
            continue
        out[axis] = list(values)
    if "mode" not in out and "mode" not in raw:
        errors.append(f"{path}.mode: required")
    temp = raw.get("temp")
    if temp is None:
        errors.append(f"{path}.temp: required")
    elif isinstance(temp, dict):
        lo, hi = _num(temp.get("min")), _num(temp.get("max"))
        step = _num(temp.get("step", 1))
        if lo is None or hi is None or step is None or step <= 0 or lo > hi:
            errors.append(f"{path}.temp: {{min, max, step}} with min <= max")
        elif (hi - lo) / step > MAX_TEMP_STEPS:
            errors.append(f"{path}.temp: at most {MAX_TEMP_STEPS} steps")
        else:
            n = round((hi - lo) / step)
            if abs(lo + n * step - hi) > 1e-6:
                errors.append(f"{path}.temp: max is not min plus whole steps")
            else:
                out["temp"] = [round(lo + i * step, 4) for i in range(n + 1)]
    elif isinstance(temp, list):
        nums = [_num(v) for v in temp]
        if (not nums or None in nums or len(nums) > MAX_TEMP_STEPS + 1
                or sorted(set(nums)) != nums):           # type: ignore[type-var]
            errors.append(f"{path}.temp: ascending distinct temperatures")
        else:
            out["temp"] = nums
    else:
        errors.append(f"{path}.temp: {{min, max, step}} or a list")
    return out


def _parse_encoding(raw: dict, path: str, axis: str, axes: dict,
                    width: int, errors: list[str]) -> Encoding | None:
    kinds = [k for k in ("const", "map", "linear") if k in raw]
    if len(kinds) != 1:
        errors.append(f"{path}: exactly one of const, map, linear")
        return None
    steps = raw.get("encode", [])
    if isinstance(steps, str):
        steps = [steps]
    if not isinstance(steps, list) or any(s not in SETTING_ENCODES
                                          for s in steps):
        errors.append(f"{path}.encode: steps from {', '.join(SETTING_ENCODES)}")
        return None
    enc = Encoding(steps=tuple(steps))
    if "const" in raw:
        v = _int(raw["const"])
        if v is None or v < 0:
            errors.append(f"{path}.const: a non-negative integer")
            return None
        enc.const = v
        return enc
    labels = (POWER if axis == "power"
              else [_label(t) for t in axes.get("temp", [])] if axis == "temp"
              else axes.get(axis, []))
    if "map" in raw:
        table = raw["map"]
        if not isinstance(table, dict) or not table:
            errors.append(f"{path}.map: an object of setting -> value")
            return None
        parsed: dict[str, int] = {}
        for key, val in table.items():
            v = _int(val)
            norm = _label(_num(key)) if axis == "temp" and _num(key) is not None \
                else key
            if v is None or v < 0:
                errors.append(f"{path}.map.{key}: a non-negative integer")
            elif norm not in labels:
                errors.append(f"{path}.map.{key}: not a declared {axis} value")
            else:
                parsed[norm] = v
        enc.table = parsed
        if "else" in raw:
            d = _int(raw["else"])
            if d is None or d < 0:
                errors.append(f"{path}.else: a non-negative integer")
            enc.default = d
        missing = [label for label in labels if label not in parsed]
        if missing and enc.default is None:
            errors.append(f"{path}.map: no value for {', '.join(missing)} "
                          "(give them, or an `else`)")
        return enc
    lin = raw["linear"]
    if axis != "temp":
        errors.append(f"{path}.linear: only the temperature is a number")
        return None
    if not isinstance(lin, dict):
        errors.append(f"{path}.linear: {{scale, offset, round}}")
        return None
    scale, offset = _num(lin.get("scale", 1)), _num(lin.get("offset", 0))
    rounding = lin.get("round", "nearest")
    if scale is None or offset is None or rounding not in ("nearest", "floor"):
        errors.append(f"{path}.linear: numeric scale and offset, "
                      "round nearest or floor")
        return None
    enc.linear = (scale, offset, rounding)
    return enc


def _check_fits(enc: Encoding, axis: str | None, axes: dict, width: int,
                path: str, errors: list[str]) -> None:
    """Every value the encoding can produce must fit the field, before
    any encode step masks it, so a step never hides an overflow."""
    if enc.const is not None:
        raw = [enc.const]
    elif enc.table is not None:
        raw = list(enc.table.values()) + (
            [enc.default] if enc.default is not None else [])
    else:
        plain = Encoding(linear=enc.linear)
        raw = [_encode_setting(plain, t, width) for t in axes.get("temp", [])]
    if "bcd" in enc.steps:
        raw = [to_bcd(v) if v >= 0 else -1 for v in raw]
    bad = sorted({v for v in raw if not 0 <= v <= mask(width)})
    if bad:
        errors.append(f"{path}: {bad[:5]} do not fit {width} bits")


def _parse_segments(raw: Any, path: str, frame: int, frames: list[Frame],
                    unit: int, errors: list[str]) -> list[Segment]:
    if not isinstance(raw, list) or not raw:
        errors.append(f"{path}: a list of segments")
        return []
    out = []
    for n, seg in enumerate(raw):
        p = f"{path}[{n}]"
        if not isinstance(seg, dict):
            errors.append(f"{p}: an object")
            continue
        fr = _int(seg.get("frame", frame))
        if fr is None or not 0 <= fr < len(frames):
            errors.append(f"{p}.frame: one of the frames")
            continue
        size = _padded(frames[fr].bits)
        kinds = [k for k in ("bytes", "nibbles", "bits") if k in seg]
        if len(kinds) != 1:
            errors.append(f"{p}: exactly one of bytes, nibbles, bits")
            continue
        kind = kinds[0]
        units: list[tuple[int, int]] = []
        if kind == "nibbles":
            if unit != 4:
                errors.append(f"{p}.nibbles: only with unit nibble")
                continue
            items = seg["nibbles"]
            if not isinstance(items, list):
                errors.append(f"{p}.nibbles: [[byte, low|high], ...]")
                continue
            for item in items:
                if (not isinstance(item, list) or len(item) != 2
                        or _int(item[0]) is None
                        or item[1] not in ("low", "high")):
                    errors.append(f"{p}.nibbles: [[byte, low|high], ...]")
                    break
                units.append((_int(item[0]) * 8 + (4 if item[1] == "high"
                                                   else 0), 4))
        else:
            span = seg[kind]
            if not isinstance(span, list) or len(span) != 2:
                errors.append(f"{p}.{kind}: [first, last]")
                continue
            if kind == "bytes":
                a, b = _int(span[0]), _int(span[1])
                if a is None or b is None or a > b:
                    errors.append(f"{p}.bytes: [first, last] byte indexes")
                    continue
                lo, hi = a * 8, b * 8 + 8
            else:
                a, b = _at(span[0]), _at(span[1])
                if a is None or b is None or a > b:
                    errors.append(f"{p}.bits: [first, last] positions")
                    continue
                lo, hi = a, b + 1
            if (hi - lo) % unit:
                errors.append(f"{p}: does not divide into whole "
                              f"{unit}-bit units")
                continue
            units = [(s, unit) for s in range(lo, hi, unit)]
        if any(s < 0 or s + w > size for s, w in units):
            errors.append(f"{p}: outside frame {fr}")
            continue
        out.append(Segment(frame=fr, units=units))
    return out


def _parse_derived(raw: dict, f: Field, frames: list[Frame], path: str,
                   errors: list[str]) -> None:
    fn = raw["fn"]
    if fn not in FUNCTIONS:
        errors.append(f"{path}.fn: one of {', '.join(FUNCTIONS)}")
        return
    f.fn = fn
    p: dict[str, Any] = {}
    if fn in COPIERS:
        src = raw.get("of")
        if not isinstance(src, dict):
            errors.append(f"{path}.of: {{frame, at, bits}} to read")
            return
        fr = _int(src.get("frame", f.frame))
        at = _at(src.get("at"))
        width = _int(src.get("bits", f.bits))
        if (fr is None or not 0 <= fr < len(frames) or at is None
                or width is None or not 1 <= width <= 32
                or at + width > _padded(frames[fr].bits)):
            errors.append(f"{path}.of: a span inside one of the frames")
            return
        if fn == "swap_nibbles" and width != 8:
            errors.append(f"{path}.of.bits: swap_nibbles reads one byte")
            return
        p["of"] = (fr, at, width)
        f.over = [Segment(frame=fr, units=[(at, width)])]
        f.params = p
        return
    unit_name = raw.get("unit", "bit" if fn in (*COUNTERS, "parity")
                        else "byte")
    if fn == "crc":
        unit_name = "byte"
    if unit_name not in UNITS:
        errors.append(f"{path}.unit: byte, nibble or bit")
        return
    unit = UNITS[unit_name]
    f.over = _parse_segments(raw.get("over"), f"{path}.over", f.frame,
                             frames, unit, errors)
    for key in ("add",):
        if key in raw:
            v = _int(raw[key])
            if v is None:
                errors.append(f"{path}.{key}: an integer")
            else:
                p[key] = v
    if fn in REDUCERS:
        if raw.get("negate"):
            if fn != "sum":
                errors.append(f"{path}.negate: only for sum")
            p["negate"] = True
        for key in ("each", "then"):
            steps = raw.get(key, [])
            if isinstance(steps, str):
                steps = [steps]
            allowed = ("reverse", "invert", "swap_nibbles")
            if not isinstance(steps, list) or any(s not in allowed
                                                  for s in steps):
                errors.append(f"{path}.{key}: steps from {', '.join(allowed)}")
            elif steps:
                p[key] = tuple(steps)
    elif fn in COUNTERS:
        steps = raw.get("then", [])
        if isinstance(steps, str):
            steps = [steps]
        if not isinstance(steps, list) or any(
            s not in ("reverse", "invert") for s in steps
        ):
            errors.append(f"{path}.then: steps from reverse, invert")
        elif steps:
            p["then"] = tuple(steps)
    elif fn == "parity":
        p["odd"] = bool(raw.get("odd", True))
        if f.bits != 1:
            errors.append(f"{path}.bits: parity is one bit")
    elif fn == "crc":
        width = _int(raw.get("width"))
        poly = _int(raw.get("poly"))
        if width not in (8, 16) or poly is None or not 0 < poly <= mask(width):
            errors.append(f"{path}: crc needs width 8 or 16 and a poly")
            return
        p.update(width=width, poly=poly)
        for key in ("init", "xorout"):
            v = _int(raw.get(key, 0))
            if v is None or not 0 <= v <= mask(width):
                errors.append(f"{path}.{key}: 0..{mask(width)}")
            else:
                p[key] = v
        p["refin"] = bool(raw.get("refin", False))
        p["refout"] = bool(raw.get("refout", False))
        if f.bits > width:
            errors.append(f"{path}.bits: wider than the crc")
    f.params = p


def _parse_field(raw: Any, path: str, axes: dict, frames: list[Frame],
                 errors: list[str]) -> Field | None:
    if not isinstance(raw, dict):
        errors.append(f"{path}: an object")
        return None
    name = raw.get("name", path)
    fr = _int(raw.get("frame", 0))
    if fr is None or not 0 <= fr < len(frames):
        errors.append(f"{path}.frame: one of the frames")
        return None
    if frames[fr].copy_of is not None:
        errors.append(f"{path}.frame: frame {fr} is a copy of frame "
                      f"{frames[fr].copy_of}; write the field there")
        return None
    at = _at(raw.get("at"))
    width = _int(raw.get("bits"))
    if at is None:
        errors.append(f"{path}.at: \"byte.bit\" or a bit number")
        return None
    if width is None or not 1 <= width <= 32:
        errors.append(f"{path}.bits: 1..32")
        return None
    if at + width > frames[fr].bits:
        errors.append(f"{path}: bits {at}..{at + width - 1} run past frame "
                      f"{fr}'s {frames[fr].bits} bits")
        return None
    shift = _int(raw.get("shift", 0))
    if shift is None or not 0 <= shift <= 31:
        errors.append(f"{path}.shift: 0..31")
        return None
    value_bits = _int(raw.get("value_bits", width + shift))
    if value_bits is None or not width + shift <= value_bits <= 32:
        errors.append(f"{path}.value_bits: bits + shift .. 32")
        return None
    f = Field(name=str(name), frame=fr, at=at, bits=width, shift=shift,
              value_bits=value_bits)
    sources = [k for k in ("const", "axis", "fn") if k in raw]
    if len(sources) != 1:
        errors.append(f"{path}: exactly one of const, axis, fn")
        return None
    if "fn" in raw:
        _parse_derived(raw, f, frames, path, errors)
        return f
    if "const" in raw:
        enc = _parse_encoding({"const": raw["const"]}, path, "", axes,
                              width, errors)
        if enc is None:
            return None
        f.encoding = enc
        _check_fits(enc, None, axes, width, path, errors)
        return f
    axis = raw["axis"]
    if axis != "power" and axis not in axes:
        errors.append(f"{path}.axis: {axis!r} is not a declared setting")
        return None
    f.axis = axis
    body = {k: v for k, v in raw.items()
            if k in ("map", "linear", "encode", "else")}
    enc = _parse_encoding(body, path, axis, axes, value_bits, errors)
    if enc is None:
        return None
    f.encoding = enc
    _check_fits(enc, axis, axes, value_bits, path, errors)
    by_mode = raw.get("by_mode", {})
    if not isinstance(by_mode, dict):
        errors.append(f"{path}.by_mode: an object of mode -> encoding")
        return f
    for mode, sub in by_mode.items():
        mp = f"{path}.by_mode.{mode}"
        if mode not in axes.get("mode", []):
            errors.append(f"{mp}: not a declared mode")
            continue
        if not isinstance(sub, dict):
            errors.append(f"{mp}: an object like the field's own encoding")
            continue
        menc = _parse_encoding(sub, mp, axis, axes, value_bits, errors)
        if menc is not None:
            _check_fits(menc, axis, axes, value_bits, mp, errors)
            f.by_mode[mode] = menc
    return f


def _parse_frames(raw: Any, path: str, t: dict,
                  errors: list[str]) -> list[Frame]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_FRAMES:
        errors.append(f"{path}: 1..{MAX_FRAMES} frames")
        return []
    header = None
    if "header_mark" in t or "header_space" in t:
        if "header_mark" not in t or "header_space" not in t:
            errors.append(f"{path}: timing gives both header_mark and "
                          "header_space, or neither")
        else:
            header = (t["header_mark"], t["header_space"])
    out = []
    for n, item in enumerate(raw):
        p = f"{path}[{n}]"
        if not isinstance(item, dict):
            errors.append(f"{p}: an object")
            continue
        bits = _int(item.get("bits"))
        if bits is None or not 1 <= bits <= MAX_FRAME_BITS:
            errors.append(f"{p}.bits: 1..{MAX_FRAME_BITS}")
            continue
        copy_of = item.get("copy_of")
        if copy_of is not None:
            c = _int(copy_of)
            if c is None or not 0 <= c < n:
                errors.append(f"{p}.copy_of: an earlier frame")
                continue
            if c >= len(out) or out[c].bits != bits:
                errors.append(f"{p}.copy_of: frame {c} has a different length")
                continue
            if out[c].copy_of is not None:
                errors.append(f"{p}.copy_of: frame {c} is itself a copy")
                continue
            copy_of = c
        template = _hex_bytes(item.get("template", ""))
        need = _padded(bits) // 8
        if template is None:
            errors.append(f"{p}.template: hex bytes")
            continue
        if copy_of is None and len(template) != need:
            errors.append(f"{p}.template: {need} bytes for {bits} bits, "
                          f"got {len(template)}")
            continue
        if copy_of is not None and template:
            errors.append(f"{p}.template: a copy has none of its own")
            continue
        if template and bits % 8 and template[-1] >> (bits % 8):
            errors.append(f"{p}.template: sets bits past bit {bits}")
            continue
        if "header" in item:
            h = item["header"]
            fh = None if h is None else _pair(h)
            if h is not None and fh is None:
                errors.append(f"{p}.header: [mark, space] or null")
                continue
        else:
            fh = header
        gap = _us(item.get("gap", t.get("frame_gap", 0)))
        if gap is None:
            errors.append(f"{p}.gap: microseconds, 0..{MAX_US}")
            continue
        out.append(Frame(
            bits=bits, template=template or [0] * need, header=fh, gap=gap,
            lead=_pairs(item.get("lead"), f"{p}.lead", errors),
            end=_pairs(item.get("end"), f"{p}.end", errors),
            copy_of=copy_of,
        ))
    return out


def _span_bits(f: Field) -> set[tuple[int, int]]:
    return {(f.frame, f.at + k) for k in range(f.bits)}


def _check_overlaps_and_order(fields: list[Field], frames: list[Frame],
                              path: str, errors: list[str]) -> None:
    owner: dict[tuple[int, int], int] = {}
    for n, f in enumerate(fields):
        for bit in _span_bits(f):
            if bit in owner:
                o = fields[owner[bit]]
                errors.append(f"{path}[{n}] ({f.name}): frame {bit[0]} bit "
                              f"{bit[1] // 8}.{bit[1] % 8} is already "
                              f"{o.name}'s")
                break
            owner[bit] = n
    for n, f in enumerate(fields):
        if not f.derived:
            continue
        for seg in f.over:
            if frames[seg.frame].copy_of is not None:
                errors.append(f"{path}[{n}] ({f.name}): reads frame "
                              f"{seg.frame}, a copy, which is filled last; "
                              f"read frame {frames[seg.frame].copy_of}")
                break
            reads = {(seg.frame, s + k) for s, w in seg.units
                     for k in range(w)}
            mine = reads & _span_bits(f)
            if mine:
                errors.append(f"{path}[{n}] ({f.name}): reads its own bits")
                break
            later = {owner[b] for b in reads if b in owner
                     and owner[b] > n and fields[owner[b]].derived}
            if later:
                errors.append(
                    f"{path}[{n}] ({f.name}): reads "
                    f"{fields[min(later)].name}, which is computed after it; "
                    "list it first"
                )
                break


def parse_layout(raw: Any, errors: list[str],
                 path: str = "code_layout") -> Layout | None:
    """The layout ``raw`` describes, or None with ``errors`` saying why.
    Checked whole: a parsed layout builds every state its axes declare."""
    start = len(errors)
    if not isinstance(raw, dict):
        errors.append(f"{path}: an object")
        return None
    carrier = _int(raw.get("carrier_hz", 38000))
    if carrier is None or not 10_000 <= carrier <= 500_000:
        errors.append(f"{path}.carrier_hz: 10000..500000")
    order = raw.get("bit_order", "lsb_first")
    if order not in ("lsb_first", "msb_first"):
        errors.append(f"{path}.bit_order: lsb_first or msb_first")
    timing_raw = raw.get("timing")
    t: dict[str, int] = {}
    if not isinstance(timing_raw, dict):
        errors.append(f"{path}.timing: required")
    else:
        for key in (*TIMING_REQUIRED, *TIMING_OPTIONAL):
            if key not in timing_raw:
                if key in TIMING_REQUIRED:
                    errors.append(f"{path}.timing.{key}: required")
                continue
            v = _us(timing_raw[key])
            if v is None:
                errors.append(f"{path}.timing.{key}: microseconds, "
                              f"0..{MAX_US}")
            else:
                t[key] = v
        for key in timing_raw:
            if key not in (*TIMING_REQUIRED, *TIMING_OPTIONAL):
                errors.append(f"{path}.timing.{key}: unknown")
    axes = _parse_axes(raw.get("axes"), f"{path}.axes", errors)
    functions = _parse_functions(raw.get("functions", []),
                                 f"{path}.functions", errors)
    for fn in functions:
        axes[fn] = list(FUNCTION_VALUES)
    frames = _parse_frames(raw.get("frames"), f"{path}.frames", t, errors)
    raw_fields = raw.get("fields")
    fields: list[Field] = []
    if not isinstance(raw_fields, list) or len(raw_fields) > MAX_FIELDS:
        errors.append(f"{path}.fields: a list of up to {MAX_FIELDS}")
    elif frames and axes.get("mode"):
        for n, item in enumerate(raw_fields):
            f = _parse_field(item, f"{path}.fields[{n}]", axes, frames, errors)
            if f is not None:
                fields.append(f)
        if len(errors) == start:
            _check_overlaps_and_order(fields, frames, f"{path}.fields", errors)
    if len(errors) == start and not any(f.axis == "mode" for f in fields) \
            and len(axes["mode"]) > 1:
        errors.append(f"{path}.fields: no field encodes the mode")
    for axis in ("fan", "swing", "preset"):
        if (len(errors) == start and axes.get(axis)
                and not any(f.axis == axis for f in fields)):
            errors.append(f"{path}.axes.{axis}: no field encodes it")
    for fn in functions:
        if len(errors) == start and not any(f.axis == fn for f in fields):
            errors.append(f"{path}.functions.{fn}: no field encodes it")
    off = raw.get("off")
    off_pronto = raw.get("off_pronto")
    if off is not None and off_pronto is not None:
        errors.append(f"{path}: off or off_pronto, not both")
    if off is None and off_pronto is None:
        errors.append(f"{path}: off (the state power-off is built from) or "
                      "off_pronto is required")
    if off is not None and not isinstance(off, dict):
        errors.append(f"{path}.off: a state")
    if off_pronto is not None and pronto_pairs(str(off_pronto)) is None:
        errors.append(f"{path}.off_pronto: a learned Pronto code")
    witnesses: list[tuple[dict, str]] = []
    raw_w = raw.get("witnesses", [])
    if not isinstance(raw_w, list) or len(raw_w) > MAX_WITNESSES:
        errors.append(f"{path}.witnesses: up to {MAX_WITNESSES}")
    else:
        for n, w in enumerate(raw_w):
            if (not isinstance(w, dict) or not isinstance(w.get("state"), dict)
                    or not isinstance(w.get("pronto"), str)):
                errors.append(f"{path}.witnesses[{n}]: {{state, pronto}}")
            else:
                witnesses.append((w["state"], w["pronto"]))
    if len(errors) != start:
        return None
    layout = Layout(
        carrier_hz=carrier, bit_order=order, timing=t, axes=axes,  # type: ignore[arg-type]
        frames=frames, fields=fields, off=off,
        off_pronto=off_pronto, witnesses=witnesses, functions=functions,
    )
    if off is not None:
        if any(f.axis == "power" for f in fields) is False:
            errors.append(f"{path}.off: no field encodes power; give "
                          "off_pronto instead")
            return None
        try:
            check_state(layout, {**off, "power": "off"})
        except StateError as err:
            errors.append(f"{path}.off: {err}")
            return None
    errors.extend(f"{path}.{e}" for e in check_witnesses(layout))
    return layout if len(errors) == start else None
