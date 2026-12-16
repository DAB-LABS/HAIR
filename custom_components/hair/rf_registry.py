"""The radio registry: every radio family HAIR knows, from one folder.

A family is one YAML file in ``rf_maps/`` (``rf_maps/SCHEMA.md``). The
file holds what HAIR knows about the family apart from how its waveform
is read: the label word and its clone names, the sources, the reader
that reads it, the gap its next word makes, how a rolling press is
filed, how its rows are named, and the rule its counter is judged by.

Everything that names a family asks here: ``rf_family`` for the labels,
the gap and the rolling identity, ``rf_pairing`` and ``rf_replay`` for
the counter rule, and the panel for a row's name (sent with the row, so
the panel knows no family).

Reading the folder is blocking file I/O. ``prime_rf_maps`` fills the
cache from the executor at setup; a bad file is logged and skipped, and
never breaks the others.

This module imports only constants from HAIR, so any module may import
it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import voluptuous as vol
import yaml

from .const import PAIR_WINDOW_PRESSES

_LOGGER = logging.getLogger(__name__)

MAPS_DIRNAME = "rf_maps"
SCHEMA_VERSION = "0.3"
# Every version a map may be written against: each one only added keys.
_SCHEMA_VERSIONS = ("0.1", "0.2", "0.3")

# The readers written as code (``rf_family.READERS`` holds the functions).
# A map names the one that reads its family.
CODE_READERS = (
    "secplus_v1",
    "pt2262_ev1527",
    "space_first_1_2",
    "mark_first_1_2",
    "manchester_somfy",
    "header_mark_first_1_2",
    "distance_1_5",
)
# A family with no reader of its own: its map describes its frame, and
# ``rf_generic`` reads it.
READER_GENERIC = "generic"
CODING_MANCHESTER = "manchester"
ALIGN_DROP_HALF = "drop_half"
ALIGN_AS_IS = "as_is"
ALIGN_LOST_ZERO = "lost_zero"
# The code readers that hand over a frame's bits, which a map may claim
# some frames of as its own (``on_bits``).
BIT_READERS = ("space_first_1_2",)
CHECK_SUM = "sum"
CHECK_CRC8 = "crc8"

# The words a row's name is made of, in English. The panel holds each in
# every language as ``rfname.<key>``; a map may use no other.
NAME_WORDS = {
    "channel": "Channel {value}",
    "all_channels": "All channels",
    "button": "Button {value}",
    "up": "Up",
    "stop": "Stop",
    "down": "Down",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "reverse": "Reverse",
    "off": "Off",
    "light": "Light",
}
NAME_KEYS = tuple(NAME_WORDS)
# The words a map's ``values`` may give a code (the two with a value are
# made by ``number`` and ``unknown``).
_VALUE_WORDS = tuple(key for key, word in NAME_WORDS.items() if "{value}" not in word)
_NAME_SHORT = {"channel": "C{value}", "button": "B{value}"}
NAME_JOIN = " · "
_SHORT_JOIN = "·"

SCOPE_REMOTE = "remote"
SCOPE_CHANNEL = "channel"


class MapError(ValueError):
    """A map file the registry refuses, with the reason, and the family
    it is about where that is known (``key``)."""

    def __init__(self, message: str, *, key: str | None = None) -> None:
        super().__init__(message)
        self.key = key


# ---------------------------------------------------------------------------
# What a map holds
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Layout:
    """One way a rolling family's fixed fields make a remote and a button."""

    remote: tuple[str, ...]
    button: str | None = None


@dataclass(frozen=True)
class Identity:
    """How a rolling press is filed: the layouts, tried in turn, and the
    field that keys the card where it isn't the whole remote."""

    layouts: tuple[Layout, ...]
    card: str | None = None


@dataclass(frozen=True)
class NamePart:
    """How one field of a row's identity is put in words.

    ``values`` gives a code its word (None: nothing to say, as a
    one-channel remote's channel). A code not in it is a number when
    ``number`` is set (the code plus ``offset``, for codes of at least
    ``at_least``; the code itself below that), else its hex.
    """

    values: dict[int, str | None] = field(default_factory=dict)
    number: bool = False
    offset: int = 0
    at_least: int = 0


@dataclass(frozen=True)
class Names:
    channel: NamePart | None
    button: NamePart


@dataclass(frozen=True)
class CounterRule:
    """A readable counter, and how a synced remote's presses are judged.

    ``step`` is what one press may move it by. ``ahead`` is how many
    presses ahead still fires (None: the standing window). ``scope`` is
    what keeps one counter: the whole remote, or each of its channels.
    ``unsynced_check``: a remote that is not synced is judged in memory.
    """

    bits: int
    step: int
    scope: str
    ahead: int | None = None
    unsynced_check: bool = True

    @property
    def modulo(self) -> int:
        return 1 << self.bits

    @property
    def window(self) -> int:
        """How many counts ahead still fires."""
        presses = self.ahead if self.ahead is not None else PAIR_WINDOW_PRESSES
        return presses * self.step


@dataclass(frozen=True)
class BitsSpec:
    """Which frames of a code reader are a family's own, and their
    fields: for a remote built on a chip another map already names."""

    count: int
    # Each field and the bits that hold it, first bit sent first.
    fields: tuple[tuple[str, tuple[int, ...]], ...]
    # Fields of which exactly one bit is set (a button per bit).
    one_hot: frozenset[str] = frozenset()
    # Bits that are always the same.
    fixed: tuple[tuple[int, int], ...] = ()
    # The map writes a 1 where the reader writes a 0.
    invert: bool = False
    # The reader's unit a frame may have, in microseconds.
    unit_us: tuple[float, float] | None = None
    # A frame is the family's only when its capture was heard this close
    # to the map's own frequency, in hertz (None: at any frequency).
    within_hz: int | None = None

    def read(self, bits: str, unit_us: float) -> tuple[tuple[str, str], ...] | None:
        """The family's fields, as hex, from a frame's bits as its reader
        gives them, or None when the frame is not this family's."""
        if len(bits) != self.count:
            return None
        if self.unit_us is not None and not self.unit_us[0] <= unit_us <= self.unit_us[1]:
            return None
        mine = [int(bit) ^ int(self.invert) for bit in bits]
        if any(mine[index] != value for index, value in self.fixed):
            return None
        fields = []
        for name, where in self.fields:
            picked = [mine[index] for index in where]
            if name in self.one_hot and sum(picked) != 1:
                return None
            value = int("".join(map(str, picked)), 2)
            fields.append((name, f"{value:0{(len(where) + 3) // 4}X}"))
        return tuple(fields)


@dataclass(frozen=True)
class Vector:
    """A made-up frame of a generic map: its fields, as hex, and its
    counter. The map's own test."""

    fields: dict[str, str]
    counter: int | None = None


@dataclass(frozen=True)
class GenericSpec:
    """A frame as a generic map describes it (``rf_generic`` reads it)."""

    coding: str
    # The half-symbol a frame of this family may have, in microseconds.
    half_us: tuple[float, float]
    bits: int
    align: tuple[str, ...]
    check_kind: str
    check_over: tuple[int, ...]
    check_equals: int
    # Each field and the bytes that hold it, first byte most significant.
    fields: tuple[tuple[str, tuple[int, ...]], ...]
    check_add: int = 0
    check_poly: int = 0x07
    # Bytes that must equal the check byte too (a copy of it).
    check_also: tuple[int, ...] = ()
    # Bytes sent xored with another byte of the same frame.
    unmix_with: int | None = None
    unmix_bytes: tuple[int, ...] = ()
    # Fields read and built but not shown on a row's label.
    hidden: frozenset[str] = frozenset()
    # Fields the counter is sent xored with.
    counter_xor: tuple[str, ...] = ()
    start_bits: str = ""
    # The unit a read reports: a constant, or None for the measured half.
    unit_us: int | None = None
    # The bits start after the last run longer than this.
    lead_over_us: float | None = None
    lead_on_mark: bool = False
    counter_bytes: tuple[int, ...] | None = None
    vectors: tuple[Vector, ...] = ()


@dataclass(frozen=True)
class FamilyMap:
    """One radio family, as its map file describes it."""

    key: str
    name: str
    evidence: str
    reader: str
    aliases: tuple[str, ...] = ()
    shown: bool = False
    frequency_hz: int | None = None
    modulation: str | None = None
    gap_units: int | None = None
    identity: Identity | None = None
    names: Names | None = None
    counter: CounterRule | None = None
    recent_words: int | None = None
    generic: GenericSpec | None = None
    on_bits: BitsSpec | None = None
    # Families whose label stands down for a frame this map takes: a map
    # that names a remote wins over a map that names its chip.
    specific_to: tuple[str, ...] = ()

    def heard_near(self, frequency_hz: Any) -> bool:
        """Whether a capture heard at this frequency may be this family's
        by its bits (``on_bits``): at any frequency, unless the map asks
        for one near its own (``within_hz``). Then a capture whose
        frequency is not known is not this family's."""
        within = self.on_bits.within_hz if self.on_bits is not None else None
        if within is None:
            return True
        try:
            heard = int(frequency_hz)
        except (TypeError, ValueError):
            return False
        if heard <= 0 or self.frequency_hz is None:
            return False
        return abs(heard - self.frequency_hz) <= within

    @property
    def rolling(self) -> bool:
        """A family whose code changes on every press: its map says how
        its presses are judged. A fixed code may have an identity too
        (a card per remote, named rows) and is still sent."""
        return self.counter is not None or self.recent_words is not None


@dataclass(frozen=True)
class Word:
    """One part of a row's name: a name key, and its value if it has one."""

    key: str
    value: str | None = None

    def to_dict(self) -> dict[str, str]:
        return {"key": self.key} if self.value is None else {
            "key": self.key, "value": self.value,
        }

    @property
    def text(self) -> str:
        return NAME_WORDS[self.key].replace("{value}", self.value or "")

    @property
    def short(self) -> str:
        return _NAME_SHORT.get(self.key, NAME_WORDS[self.key]).replace(
            "{value}", self.value or ""
        )


@dataclass(frozen=True)
class RowName:
    """A row's name: its channel, if it has one to name, and its button."""

    channel: Word | None
    button: Word

    @property
    def text(self) -> str:
        return NAME_JOIN.join(w.text for w in (self.channel, self.button) if w)

    @property
    def short(self) -> str:
        return _SHORT_JOIN.join(w.short for w in (self.channel, self.button) if w)

    def to_dict(self) -> dict[str, Any]:
        """As the panel receives it. ``text`` is the English, for anything
        that has no words of its own."""
        return {
            "channel": self.channel.to_dict() if self.channel else None,
            "button": self.button.to_dict(),
            "text": self.text,
        }


# ---------------------------------------------------------------------------
# The schema
# ---------------------------------------------------------------------------

_KEY = vol.All(str, vol.Match(r"^[a-z][a-z0-9_]*$"))
_TEXT = vol.All(str, vol.Length(min=1))
_FIELD = vol.All(str, vol.Match(r"^[a-z][a-z0-9_ ]*$"))
_CODE = vol.All(int, vol.Range(min=0, max=0xFFFF))

_NAME_PART = vol.Schema({
    vol.Optional("values"): {_CODE: vol.Any(None, str)},
    vol.Optional("number"): vol.Schema({
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=-0xFFFF, max=0xFFFF)),
        vol.Optional("at_least", default=0): _CODE,
    }),
})

_BYTE = vol.All(int, vol.Range(min=0, max=31))
_BYTES = vol.All([_BYTE], vol.Length(min=1, max=8))
_HEX = vol.All(str, vol.Match(r"^[0-9A-Fa-f]+$"))
# The keys only a map read by the generic reader has.
_GENERIC_KEYS = (
    "symbols", "lead_in", "frame", "unmix", "check", "fields", "counter", "vectors",
)
_GENERIC_REQUIRED = ("symbols", "frame", "check", "fields")

_SCHEMA = vol.Schema({
    vol.Required("schema_version"): vol.In(_SCHEMA_VERSIONS),
    vol.Required("family"): _KEY,
    vol.Required("name"): _TEXT,
    vol.Optional("aliases", default=list): [_TEXT],
    vol.Optional("shown", default=False): bool,
    vol.Required("evidence"): str,
    vol.Optional("radio"): vol.Schema({
        vol.Optional("frequency_hz"): vol.All(int, vol.Range(min=1_000_000, max=3_000_000_000)),
        vol.Optional("modulation"): vol.In(("ook", "fsk")),
    }),
    vol.Required("reader"): str,
    vol.Optional("gap_units"): vol.All(int, vol.Range(min=1, max=1000)),
    vol.Optional("identity"): vol.Schema({
        vol.Required("layouts"): vol.All(
            [vol.Schema({
                vol.Required("remote"): vol.All([_FIELD], vol.Length(min=1, max=2)),
                vol.Optional("button"): vol.Any(None, _FIELD),
            })],
            vol.Length(min=1),
        ),
        vol.Optional("card"): _FIELD,
    }),
    vol.Optional("names"): vol.Schema({
        vol.Optional("channel"): _NAME_PART,
        vol.Required("button"): _NAME_PART,
    }),
    vol.Optional("rolling"): vol.Schema({
        vol.Exclusive("counter", "rule"): vol.Schema({
            vol.Required("bits"): vol.All(int, vol.Range(min=4, max=64)),
            vol.Required("step"): vol.All(int, vol.Range(min=1, max=1024)),
            vol.Required("scope"): vol.In((SCOPE_REMOTE, SCOPE_CHANNEL)),
            vol.Optional("ahead"): vol.All(int, vol.Range(min=1)),
            vol.Optional("unsynced_check", default=True): bool,
        }),
        vol.Exclusive("recent_words", "rule"): vol.All(int, vol.Range(min=1, max=64)),
    }),
    vol.Optional("symbols"): vol.Schema({
        vol.Required("coding"): vol.In((CODING_MANCHESTER,)),
        vol.Required("half_us"): vol.ExactSequence([
            vol.All(vol.Coerce(float), vol.Range(min=20, max=20000)),
            vol.All(vol.Coerce(float), vol.Range(min=20, max=20000)),
        ]),
        vol.Optional("unit_us"): vol.All(int, vol.Range(min=20, max=20000)),
    }),
    vol.Optional("lead_in"): vol.Schema({
        vol.Required("after_last_run_over_us"): vol.All(
            vol.Coerce(float), vol.Range(min=100, max=1_000_000)
        ),
        vol.Optional("on_a_mark", default=False): bool,
    }),
    vol.Optional("frame"): vol.Schema({
        vol.Required("bits"): vol.All(int, vol.Range(min=8, max=256)),
        vol.Optional("start_bits", default=""): vol.All(str, vol.Match(r"^[01]{0,8}$")),
        vol.Required("align"): vol.All(
            [vol.In((ALIGN_DROP_HALF, ALIGN_AS_IS, ALIGN_LOST_ZERO))],
            vol.Length(min=1, max=3),
        ),
    }),
    vol.Optional("unmix"): vol.Schema({
        vol.Required("xor_with_byte"): _BYTE,
        vol.Required("bytes"): vol.All([_BYTE], vol.Length(min=1)),
    }),
    vol.Optional("check"): vol.Schema({
        vol.Required("kind"): vol.In((CHECK_SUM, CHECK_CRC8)),
        vol.Required("over"): vol.All([_BYTE], vol.Length(min=1)),
        vol.Optional("add", default=0): vol.All(int, vol.Range(min=0, max=255)),
        vol.Optional("poly", default=0x07): vol.All(int, vol.Range(min=1, max=255)),
        vol.Required("equals_byte"): _BYTE,
        vol.Optional("also_equal", default=list): [_BYTE],
    }),
    vol.Optional("fields"): vol.All(
        {_FIELD: vol.Schema({
            vol.Required("bytes"): _BYTES,
            vol.Optional("shown", default=True): bool,
        })},
        vol.Length(min=1),
    ),
    vol.Optional("counter"): vol.Schema({
        vol.Required("bytes"): _BYTES,
        vol.Optional("xor_fields", default=list): [_FIELD],
    }),
    vol.Optional("vectors"): vol.All(
        [vol.Schema({
            vol.Required("fields"): {_FIELD: _HEX},
            vol.Optional("counter"): vol.All(int, vol.Range(min=0)),
        })],
        vol.Length(min=1),
    ),
    vol.Optional("on_bits"): vol.Schema({
        vol.Required("count"): vol.All(int, vol.Range(min=4, max=128)),
        vol.Optional("unit_us"): vol.ExactSequence([
            vol.All(vol.Coerce(float), vol.Range(min=20, max=20000)),
            vol.All(vol.Coerce(float), vol.Range(min=20, max=20000)),
        ]),
        vol.Optional("invert", default=False): bool,
        vol.Optional("within_hz"): vol.All(int, vol.Range(min=1_000, max=100_000_000)),
        vol.Optional("fixed", default=dict): {
            vol.All(int, vol.Range(min=0, max=127)): vol.In((0, 1)),
        },
        vol.Required("fields"): vol.All(
            {_FIELD: vol.Schema({
                vol.Required("bits"): vol.All(
                    [vol.All(int, vol.Range(min=0, max=127))], vol.Length(min=1, max=32)
                ),
                vol.Optional("one_hot", default=False): bool,
            })},
            vol.Length(min=1),
        ),
    }),
    vol.Optional("specific_to"): vol.All([_KEY], vol.Length(min=1)),
})


def _name_part(raw: dict[str, Any] | None) -> NamePart | None:
    if raw is None:
        return None
    number = raw.get("number")
    return NamePart(
        values=dict(raw.get("values") or {}),
        number=number is not None,
        offset=number["offset"] if number else 0,
        at_least=number["at_least"] if number else 0,
    )


def parse_map(raw: Any, *, filename: str | None = None) -> FamilyMap:
    """One map file's content as a ``FamilyMap``, or ``MapError``."""
    try:
        data = _SCHEMA(raw)
    except vol.Invalid as err:
        raise MapError(str(err)) from err
    key = data["family"]
    if filename is not None and Path(filename).stem != key:
        raise MapError(f"the file is named {filename} but its family is {key}")
    evidence = data["evidence"].strip()
    if not evidence:
        raise MapError("evidence: a map names its sources")
    if data["reader"] not in (*CODE_READERS, READER_GENERIC):
        raise MapError(f"reader: no reader is called {data['reader']}")

    identity = None
    if "identity" in data:
        layouts = tuple(
            Layout(tuple(layout["remote"]), layout.get("button"))
            for layout in data["identity"]["layouts"]
        )
        identity = Identity(layouts, data["identity"].get("card"))
        if identity.card is not None and not all(
            len(layout.remote) == 2 and layout.remote[0] == identity.card
            for layout in layouts
        ):
            raise MapError(
                f"identity: the card's field {identity.card} must be the first "
                "of a two-field remote in every layout"
            )

    rolling = data.get("rolling") or {}
    if (rolling or "names" in data) and identity is None:
        raise MapError(
            "rolling and names need an identity: how a press is filed comes first"
        )
    if rolling and "gap_units" in data:
        raise MapError("gap_units: a rolling family is never sent, so it gives no gap")
    if "counter" in data and "counter" not in rolling:
        raise MapError(
            "rolling: a family with a counter says how its presses are judged"
        )
    counter = None
    if "counter" in rolling:
        rule = rolling["counter"]
        counter = CounterRule(
            bits=rule["bits"], step=rule["step"], scope=rule["scope"],
            ahead=rule.get("ahead"), unsynced_check=rule["unsynced_check"],
        )
        if counter.window >= counter.modulo // 2:
            raise MapError("rolling: the counter's window is half its range or more")

    names = None
    if "names" in data:
        names = Names(
            _name_part(data["names"].get("channel")),
            _name_part(data["names"]["button"]),
        )
        for part in (names.channel, names.button):
            for word in (part.values if part is not None else {}).values():
                if word is not None and word not in _VALUE_WORDS:
                    raise MapError(f"names: the panel has no word called {word}")
        first = identity.layouts[0]
        if first.button is None:
            raise MapError("names: the first layout has no button to name")
        if names.channel is not None and len(first.remote) != 2:
            raise MapError("names: the first layout has no channel to name")

    generic = _generic_spec(data, identity, counter)
    on_bits = _bits_spec(data, identity)
    if identity is not None and not rolling and generic is None and on_bits is None:
        raise MapError(
            "identity: a fixed code's fields come from on_bits or the generic reader"
        )

    radio = data.get("radio") or {}
    return FamilyMap(
        key=key, name=data["name"], evidence=evidence, reader=data["reader"],
        aliases=tuple(data["aliases"]), shown=data["shown"],
        frequency_hz=radio.get("frequency_hz"), modulation=radio.get("modulation"),
        gap_units=data.get("gap_units"), identity=identity, names=names,
        counter=counter, recent_words=rolling.get("recent_words"),
        generic=generic, on_bits=on_bits,
        specific_to=tuple(data.get("specific_to") or ()),
    )


def _bits_spec(data: dict[str, Any], identity: Identity | None) -> BitsSpec | None:
    """The frames of its reader a map claims, checked against itself."""
    if "on_bits" not in data:
        if "specific_to" in data:
            raise MapError("specific_to: only a map with on_bits takes frames from another")
        return None
    if data["reader"] not in BIT_READERS:
        raise MapError(f"on_bits: the reader {data['reader']} does not give a frame's bits")
    raw = data["on_bits"]
    count = raw["count"]
    fields = tuple((name, tuple(spec["bits"])) for name, spec in raw["fields"].items())
    for index in (*raw["fixed"], *(i for _n, where in fields for i in where)):
        if index >= count:
            raise MapError(f"on_bits: bit {index} is outside a frame of {count} bits")
    names = {name for name, _where in fields}
    for layout in identity.layouts if identity is not None else ():
        for name in (*layout.remote, *([layout.button] if layout.button else [])):
            if name not in names:
                raise MapError(f"identity: the bits give no field {name}")
    unit = raw.get("unit_us")
    if unit is not None and not unit[0] < unit[1]:
        raise MapError("on_bits: unit_us is the shortest unit, then the longest")
    if "within_hz" in raw and not (data.get("radio") or {}).get("frequency_hz"):
        raise MapError("on_bits: within_hz needs the map's radio.frequency_hz")
    return BitsSpec(
        count=count, fields=fields,
        one_hot=frozenset(n for n, spec in raw["fields"].items() if spec["one_hot"]),
        fixed=tuple(sorted(raw["fixed"].items())), invert=raw["invert"],
        unit_us=(float(unit[0]), float(unit[1])) if unit is not None else None,
        within_hz=raw.get("within_hz"),
    )


def check_maps(maps: dict[str, FamilyMap]) -> None:
    """What only the whole folder can say: a map that takes frames from
    other families names families that exist and share its reader."""
    for key, found in maps.items():
        for other in found.specific_to:
            theirs = maps.get(other)
            if theirs is None or other == key or theirs.reader != found.reader:
                raise MapError(
                    f"specific_to: {key} names {other}, which is not another "
                    f"family read by {found.reader}",
                    key=key,
                )


def _generic_spec(
    data: dict[str, Any], identity: Identity | None, counter: CounterRule | None
) -> GenericSpec | None:
    """The frame a generic map describes, checked against itself."""
    described = [key for key in _GENERIC_KEYS if key in data]
    if data["reader"] != READER_GENERIC:
        if described:
            raise MapError(
                f"{described[0]}: only a map read by the generic reader describes its frame"
            )
        return None
    for key in _GENERIC_REQUIRED:
        if key not in data:
            raise MapError(f"{key}: a map read by the generic reader describes its frame")
    frame, check, symbols = data["frame"], data["check"], data["symbols"]
    bits = frame["bits"]
    if bits % 8:
        raise MapError("frame: the bits are whole bytes")
    low, high = symbols["half_us"]
    if not low < high:
        raise MapError("symbols: half_us is the shortest half-symbol, then the longest")
    size = bits // 8
    fields = tuple((name, tuple(spec["bytes"])) for name, spec in data["fields"].items())
    counter_bytes = tuple(data["counter"]["bytes"]) if "counter" in data else None
    unmix = data.get("unmix") or {}
    hidden = frozenset(
        name for name, spec in data["fields"].items() if not spec["shown"]
    )
    counter_xor = tuple(data["counter"]["xor_fields"]) if "counter" in data else ()
    used = [
        *check["over"], check["equals_byte"], *check["also_equal"],
        *(index for _name, where in fields for index in where),
        *(counter_bytes or ()),
        *unmix.get("bytes", ()), *([unmix["xor_with_byte"]] if unmix else []),
    ]
    for index in used:
        if index >= size:
            raise MapError(f"byte {index} is outside a frame of {size} bytes")
    if unmix and unmix["xor_with_byte"] in unmix["bytes"]:
        raise MapError("unmix: the byte the others are mixed with is not mixed itself")
    names = {name for name, _where in fields}
    for layout in identity.layouts if identity is not None else ():
        for name in (*layout.remote, *([layout.button] if layout.button else [])):
            if name not in names or name in hidden:
                raise MapError(f"identity: the frame has no shown field {name}")
    sizes = dict((name, len(where)) for name, where in fields)
    for name in counter_xor:
        if sizes.get(name) != len(counter_bytes or ()):
            raise MapError(
                f"xor_fields: {name} is not a field of the counter's size"
            )
    if counter is not None and counter_bytes is None:
        raise MapError("counter: a rolling generic family says where its counter is")
    if counter is not None and 8 * len(counter_bytes or ()) != counter.bits:
        raise MapError("counter: its bytes are not the size rolling.counter gives")
    vectors = []
    for raw in data.get("vectors") or ():
        given = {name: value.upper() for name, value in raw["fields"].items()}
        if set(given) != names:
            raise MapError("vector: a vector names every field, and no other")
        for name, where in fields:
            if int(given[name], 16) >= 1 << (8 * len(where)):
                raise MapError(f"vector: {name} does not fit {len(where)} bytes")
            given[name] = f"{int(given[name], 16):0{2 * len(where)}X}"
        if (raw.get("counter") is None) != (counter_bytes is None):
            raise MapError("vector: a vector has a counter when the frame has one")
        if counter_bytes is not None and raw["counter"] >= 1 << (8 * len(counter_bytes)):
            raise MapError("vector: the counter does not fit its bytes")
        vectors.append(Vector(given, raw.get("counter")))
    return GenericSpec(
        coding=symbols["coding"], half_us=(float(low), float(high)), bits=bits,
        align=tuple(frame["align"]), check_kind=check["kind"],
        check_over=tuple(check["over"]), check_equals=check["equals_byte"],
        fields=fields, check_add=check["add"], check_poly=check["poly"],
        check_also=tuple(check["also_equal"]),
        unmix_with=unmix.get("xor_with_byte"), unmix_bytes=tuple(unmix.get("bytes", ())),
        hidden=hidden, counter_xor=counter_xor, start_bits=frame["start_bits"],
        unit_us=symbols.get("unit_us"),
        lead_over_us=(data["lead_in"]["after_last_run_over_us"] if "lead_in" in data else None),
        lead_on_mark=data["lead_in"]["on_a_mark"] if "lead_in" in data else False,
        counter_bytes=counter_bytes, vectors=tuple(vectors),
    )


# ---------------------------------------------------------------------------
# The folder
# ---------------------------------------------------------------------------


def maps_dir() -> Path:
    return Path(__file__).parent / MAPS_DIRNAME


def load_maps(directory: Path | None = None) -> dict[str, FamilyMap]:
    """Every map in the folder, by family. A file that does not load or
    that the validator refuses is logged and skipped."""
    where = directory or maps_dir()
    found: dict[str, FamilyMap] = {}
    try:
        paths = sorted(where.glob("*.yaml"))
    except OSError:  # pragma: no cover - a missing folder is not a crash
        return found
    for path in paths:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            family_map = parse_map(raw, filename=path.name)
        except (OSError, yaml.YAMLError, MapError) as err:
            _LOGGER.warning("Radio map %s was skipped: %s", path.name, err)
            continue
        found[family_map.key] = family_map
    # A map the others do not bear out is skipped like any other bad file.
    while True:
        try:
            check_maps(found)
        except MapError as err:
            _LOGGER.warning("Radio map %s.yaml was skipped: %s", err.key, err)
            if err.key is None or found.pop(err.key, None) is None:
                break
            continue
        break
    return found


_REGISTRY: dict[str, FamilyMap] | None = None


def families() -> dict[str, FamilyMap]:
    """The registry, loaded once per process."""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = load_maps()
    return _REGISTRY


def reset_registry() -> None:
    """Drop the cache. Tests only."""
    global _REGISTRY
    _REGISTRY = None


def prime_rf_maps() -> None:
    """Fill the cache. Blocking file I/O, so never on the event loop:
    called once from ``async_setup_entry`` through the executor."""
    families()


def family(key: str | None) -> FamilyMap | None:
    return families().get(key) if key else None


def rolling_families() -> frozenset[str]:
    return frozenset(key for key, fmap in families().items() if fmap.rolling)


def counter_families() -> frozenset[str]:
    """The rolling families whose map gives a counter rule: the ones a
    remote can be synced in."""
    return frozenset(key for key, fmap in families().items() if fmap.counter is not None)


def counter_rule(key: str | None) -> CounterRule | None:
    found = family(key)
    return found.counter if found is not None else None


def remote_address(key: str | None, remote: str) -> str:
    """The remote as a person holds it: the card's field alone where a
    family's remote is that and a channel (``identity.card``), the remote
    itself for every other family."""
    found = family(key)
    if found is None or found.identity is None or found.identity.card is None:
        return remote
    return remote.split("-", 1)[0]


def counter_key(key: str | None, remote: str) -> str:
    """What one counter is kept under: the channel's remote where each
    channel counts on its own, the address where the whole remote shares
    one counter."""
    rule = counter_rule(key)
    if rule is not None and rule.scope == SCOPE_REMOTE:
        return remote_address(key, remote)
    return remote


# ---------------------------------------------------------------------------
# A row's name
# ---------------------------------------------------------------------------

_HEX = frozenset("0123456789abcdefABCDEF")


def _code(text: str) -> int | None:
    if not text or any(c not in _HEX for c in text):
        return None
    return int(text, 16)


def _word(part: NamePart, code: int, key: str) -> Word | None:
    if code in part.values:
        word = part.values[code]
        return Word(word) if word is not None else None
    if part.number:
        return Word(key, str(code + part.offset if code >= part.at_least else code))
    return Word(key, f"{code:X}")


def row_name(decoded_fingerprint: str | None) -> RowName | None:
    """A row's name from its identity, ``RF:<family>:<remote>:<button>``,
    by its family's map. None for a row whose family names nothing, and
    for an identity that isn't the family's first layout."""
    parts = (decoded_fingerprint or "").split(":")
    if len(parts) != 4 or parts[0] != "RF":
        return None
    found = family(parts[1])
    if found is None or found.names is None or found.identity is None:
        return None
    layout = found.identity.layouts[0]
    remote = parts[2].split("-")
    if len(remote) != len(layout.remote):
        return None
    button_code = _code(parts[3])
    if button_code is None:
        return None
    button = _word(found.names.button, button_code, "button")
    if button is None:
        return None
    channel = None
    if found.names.channel is not None:
        channel_code = _code(remote[-1])
        if channel_code is None:
            return None
        channel = _word(found.names.channel, channel_code, "channel")
    return RowName(channel, button)
