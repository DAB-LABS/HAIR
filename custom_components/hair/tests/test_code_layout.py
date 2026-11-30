"""The code layout: a stateful remote as a bit-field lookup table.

What is verified, and against what:
- The function library against published check values (CRC catalogue
  vectors) and against hand arithmetic.
- Two whole remotes, GREE (a 35-bit frame, a nibble checksum reading
  both frames, a mode that forces the fan) and MHI48 (payload/complement
  pairs, a falling temperature, no power bit), rebuilt pulse for pulse
  from a layout against every code in their synthetic packs.
- Every integrity rule of every field map with a pack, written as a
  layout function and recomputed over every pack code: 8-bit sums with
  an offset and a negated sum, nibble sums within and across frames,
  complement pairs and repeated frames.
  The packs are generated from HAIR's own field maps, so this shows the
  functions compute what those families compute, not that a layout
  matches a particular real remote.
"""

from __future__ import annotations

import ast
import copy
import json
import time
from pathlib import Path

import pytest
import yaml

from custom_components.hair import code_layout as cl
from custom_components.hair.pronto_validator import validate_pronto
from custom_components.hair.wig_adapters import _broadlink_b64_to_pronto

HERE = Path(__file__).parent
MAPS = HERE.parent / "field_maps"
PACKS = HERE / "fixtures" / "field-packs"


# -- reading a pack: its states, and each code split into frames ----------


def _pack_codes(family: str) -> tuple[list[str], list[tuple[dict, str]]]:
    """(axis names, [(state, pronto), ...]) from the family's pack."""
    raw = json.loads((PACKS / f"{family}.json").read_text(encoding="utf-8"))
    rows: list[tuple[list[str], str]] = []

    def walk(value, path):
        if isinstance(value, dict):
            for key, inner in value.items():
                walk(inner, [*path, key])
        elif isinstance(value, str) and value:
            pronto = _broadlink_b64_to_pronto(value)
            assert pronto, (family, path)
            rows.append((path, pronto))

    walk(raw["commands"], [])
    # States only: a pack may also carry a bare "off" code at the top.
    depth = max(len(path) for path, _ in rows)
    rows = [(path, pronto) for path, pronto in rows if len(path) == depth]
    names = {3: ["mode", "fan", "temp"], 4: ["mode", "fan", "swing", "temp"]}[depth]
    states = []
    for path, pronto in rows:
        state = dict(zip(names, path, strict=True))
        state["temp"] = float(state["temp"])
        states.append((state, pronto))
    return names, states


def _segment(pairs, timing):
    """Split one code's pairs into frames, under the map's own windows."""
    t = timing
    gap_split = max(t["frame_gap_us"]["min"], t["space_one_us"]["max"] + 1)

    def within(value, window):
        return window["min"] <= value <= window["max"]

    frames, raw = [], []
    current = None
    for n, (mark, space) in enumerate(pairs):
        last = n == len(pairs) - 1
        if within(mark, t["header_mark_us"]) and within(space, t["header_space_us"]) \
                and current is None:
            current = {"lead": raw, "header": (mark, space), "bits": []}
            raw = []
            continue
        if current is not None and within(mark, t["unit_mark_us"]):
            if last or space > gap_split:
                current["gap"] = space
                current["end"] = []
                frames.append(current)
                current = None
                continue
            one_floor = t["space_one_us"]["min"]
            current["bits"].append(1 if space >= one_floor else 0)
            continue
        if current is None and frames and not raw and _is_tail(pairs, n, t):
            frames[-1]["end"].append((mark, space))
            continue
        raw.append((mark, space))
    assert current is None and not raw, "a code ends inside a frame"
    return frames


def _is_tail(pairs, n, t):
    """No header follows: these pairs close the frame before them."""
    return not any(
        t["header_mark_us"]["min"] <= m <= t["header_mark_us"]["max"]
        and t["header_space_us"]["min"] <= s <= t["header_space_us"]["max"]
        for m, s in pairs[n:]
    )


def _bytes(bits, order):
    padded = bits + [0] * (-len(bits) % 8)
    out = []
    for i in range(0, len(padded), 8):
        chunk = padded[i:i + 8]
        if order == "msb_first":
            chunk = chunk[::-1]
        out.append(sum(b << k for k, b in enumerate(chunk)))
    return out


def parse(raw):
    errors: list[str] = []
    layout = cl.parse_layout(raw, errors)
    return layout, errors


def ok(raw):
    layout, errors = parse(raw)
    assert layout is not None, errors
    return layout


# -- the function library -----------------------------------------------


def test_bit_primitives():
    assert cl.reverse_bits(0b0001, 4) == 0b1000
    assert cl.reverse_bits(0x01, 8) == 0x80
    assert cl.reverse_bits(0b110, 3) == 0b011
    assert cl.invert_bits(0xE6, 8) == 0x19
    assert cl.invert_bits(0b0101, 4) == 0b1010
    assert cl.swap_nibbles(0x3A) == 0xA3
    assert cl.to_bcd(25) == 0x25
    assert cl.to_bcd(7) == 0x07
    assert cl.popcount(0xF0) == 4


@pytest.mark.parametrize(("params", "check"), [
    # The CRC catalogue's check values over b"123456789".
    ({"width": 8, "poly": 0x07}, 0xF4),                          # CRC-8
    ({"width": 8, "poly": 0x31, "init": 0xFF}, 0xF7),            # CRC-8/NRSC-5
    ({"width": 8, "poly": 0x31, "refin": True, "refout": True}, 0xA1),  # MAXIM
    ({"width": 16, "poly": 0x1021, "init": 0xFFFF}, 0x29B1),     # IBM-3740
    ({"width": 16, "poly": 0x8005, "refin": True, "refout": True}, 0xBB3D),  # ARC
    ({"width": 16, "poly": 0x1021, "refin": True, "refout": True,
      "init": 0xFFFF, "xorout": 0xFFFF}, 0x906E),                # X-25
])
def test_crc_catalogue(params, check):
    assert cl.crc(list(b"123456789"), **params) == check


def one_frame(fields, template="0000000000", bits=40, axes=None, **extra):
    return {
        "timing": {"header_mark": 9000, "header_space": 4500, "bit_mark": 600,
                   "zero_space": 550, "one_space": 1650, "frame_gap": 20000},
        "axes": axes or {"mode": ["cool", "heat"], "temp": [24]},
        "frames": [{"bits": bits, "template": template}],
        "fields": [{"name": "mode", "at": "0.0", "bits": 1, "axis": "mode",
                    "map": {"cool": 0, "heat": 1}},
                   {"name": "power", "at": "0.1", "bits": 1, "axis": "power",
                    "map": {"off": 0, "on": 1}},
                   *fields],
        "off": {"mode": "cool"},
        **extra,
    }


def built(raw, state=None):
    layout = ok(raw)
    return cl.frame_bytes(layout, cl.check_state(layout, state or {"mode": "cool"}))


@pytest.mark.parametrize(("fn", "expect"), [
    ({"fn": "sum", "over": [{"bytes": [0, 3]}]}, (0x02 + 0x10 + 0x20 + 0x30) & 0xFF),
    ({"fn": "sum", "over": [{"bytes": [0, 3]}], "add": 0x0F},
     (0x62 + 0x0F) & 0xFF),
    ({"fn": "sum", "over": [{"bytes": [0, 3]}], "negate": True, "add": 0xD0},
     (0xD0 - 0x62) & 0xFF),
    ({"fn": "xor", "over": [{"bytes": [0, 3]}]}, 0x02 ^ 0x10 ^ 0x20 ^ 0x30),
    ({"fn": "sum", "over": [{"bytes": [0, 3]}], "then": ["invert"]},
     ~0x62 & 0xFF),
    ({"fn": "sum", "over": [{"bytes": [0, 3]}], "each": ["reverse"],
      "then": ["reverse"]},
     cl.reverse_bits(sum(cl.reverse_bits(b, 8) for b in (2, 0x10, 0x20, 0x30))
                     & 0xFF, 8)),
    ({"fn": "sum", "unit": "nibble", "over": [{"bytes": [0, 3]}]},
     (2 + 1 + 2 + 3) & 0xFF),
    # Byte 0 is 0x02 (cool, power on): five set bits in all.
    ({"fn": "count_ones", "over": [{"bytes": [0, 3]}]}, 5),
    ({"fn": "count_zeros", "over": [{"bytes": [0, 3]}]}, 27),
    ({"fn": "crc", "width": 8, "poly": 7, "over": [{"bytes": [0, 3]}]},
     cl.crc([2, 0x10, 0x20, 0x30], 8, 7)),
])
def test_reducers(fn, expect):
    raw = one_frame([{"name": "check", "at": "4.0", "bits": 8, **fn}],
                    template="0010203000")
    assert built(raw)[0][4] == expect


@pytest.mark.parametrize(("fn", "expect"), [
    ("invert", 0xEF), ("reverse", 0x08), ("swap_nibbles", 0x01), ("copy", 0x10),
])
def test_copiers(fn, expect):
    raw = one_frame([{"name": "c", "at": "4.0", "bits": 8, "fn": fn,
                      "of": {"at": "1.0", "bits": 8}}], template="0010203000")
    assert built(raw)[0][4] == expect


def test_parity():
    raw = one_frame([{"name": "p", "at": "4.0", "bits": 1, "fn": "parity",
                      "over": [{"bytes": [0, 3]}]}], template="0010203000")
    # cool, power on: byte 0 = 0x02, so 1 + 1 + 1 + 2 = 5 ones, odd.
    assert built(raw)[0][4] == 1
    raw["fields"][-1]["odd"] = False
    assert built(raw)[0][4] == 0


def test_setting_encodes():
    axes = {"mode": ["cool", "heat"], "temp": {"min": 16, "max": 31, "step": 1}}
    lin = {"name": "t", "at": "1.0", "bits": 8, "axis": "temp",
           "linear": {"offset": 0}, "encode": ["bcd"]}
    assert built(one_frame([lin], axes=axes), {"mode": "cool", "temp": 25})[0][1] == 0x25
    rev = {"name": "t", "at": "1.0", "bits": 4, "axis": "temp",
           "linear": {"scale": -1, "offset": 31}, "encode": ["reverse"]}
    # reverse_bits4(31 - T), the ZHLT01 temperature.
    assert built(one_frame([rev], axes=axes), {"mode": "cool", "temp": 30})[0][1] == 0b1000
    half = {"name": "t", "at": "1.0", "bits": 8, "axis": "temp",
            "linear": {"scale": 2, "offset": -32}}
    axes_half = {"mode": ["cool", "heat"], "temp": {"min": 16, "max": 30, "step": 0.5}}
    assert built(one_frame([half], axes=axes_half), {"mode": "cool", "temp": 22.5})[0][1] == 13
    floor = {"name": "t", "at": "1.3", "bits": 5, "axis": "temp",
             "linear": {"offset": -8, "round": "floor"}}
    # floor(T) - 8 in the top five bits of byte 1.
    got = built(one_frame([floor], axes=axes_half), {"mode": "cool", "temp": 22.5})
    assert got[0][1] == 14 << 3


def test_a_field_may_cross_bytes_and_split_by_shift():
    axes = {"mode": ["cool", "heat"], "temp": [24], "fan": ["a", "b"]}
    cross = {"name": "fan", "at": "1.6", "bits": 4, "axis": "fan",
             "map": {"a": 0, "b": 0b1011}}
    got = built(one_frame([cross], axes=axes), {"mode": "cool", "fan": "b"})[0]
    assert (got[1], got[2]) == (0b11 << 6, 0b10)
    split = [{"name": "lo", "at": "3.0", "bits": 2, "value_bits": 4,
              "axis": "fan",
              "map": {"a": 0, "b": 0b1011}},
             {"name": "hi", "at": "1.4", "bits": 2, "shift": 2, "axis": "fan",
              "map": {"a": 0, "b": 0b1011}}]
    got = built(one_frame(split, axes=axes), {"mode": "cool", "fan": "b"})[0]
    assert (got[1], got[3]) == (0b10 << 4, 0b11)


def test_by_mode_fixes_a_setting_and_removes_its_axis():
    axes = {"mode": ["cool", "dry"], "fan": ["auto", "low"], "temp": [24]}
    raw = one_frame([{"name": "fan", "at": "1.0", "bits": 2, "axis": "fan",
                      "map": {"auto": 0, "low": 1},
                      "by_mode": {"dry": {"const": 3}}}], axes=axes)
    raw["fields"][0]["map"] = {"cool": 0, "dry": 1}
    layout = ok(raw)
    assert layout.mode_axes("cool") == ["fan"]
    assert layout.mode_axes("dry") == []
    assert [s for s in layout.states() if s["mode"] == "dry"] == [
        {"mode": "dry", "power": "on"}]
    assert cl.frame_bytes(layout, cl.check_state(layout, {"mode": "dry"}))[0][1] == 3


def test_the_number_of_states_does_not_matter():
    """A layout's size does not grow with its states: this one has more
    than two million and builds any of them at once."""
    axes = {"mode": ["cool", "heat", "dry", "auto"],
            "fan": [f"f{n}" for n in range(64)],
            "swing": [f"s{n}" for n in range(64)],
            "temp": {"min": 10, "max": 41.5, "step": 0.5},
            "preset": ["none", "eco"]}
    raw = one_frame([
        {"name": "fan", "at": "1.0", "bits": 6, "axis": "fan",
         "map": {f"f{n}": n for n in range(64)}},
        {"name": "swing", "at": "2.0", "bits": 6, "axis": "swing",
         "map": {f"s{n}": n for n in range(64)}},
        {"name": "temp", "at": "3.0", "bits": 7, "axis": "temp",
         "linear": {"scale": 2, "offset": -20}},
        {"name": "eco", "at": "0.7", "bits": 1, "axis": "preset",
         "map": {"none": 0, "eco": 1}},
        {"name": "sum", "at": "4.0", "bits": 8, "fn": "sum",
         "over": [{"bytes": [0, 3]}]},
    ], axes=axes)
    raw["fields"][0] = {"name": "mode", "at": "0.2", "bits": 2, "axis": "mode",
                        "map": {"cool": 0, "heat": 1, "dry": 2, "auto": 3}}
    layout = ok(raw)
    assert layout.state_count() == 4 * 64 * 64 * 64 * 2
    assert len(json.dumps(raw)) < 4000
    start = time.perf_counter()
    code = cl.build(layout, {"mode": "heat", "fan": "f63", "swing": "s17",
                             "temp": 41.5, "preset": "eco"})
    assert time.perf_counter() - start < 0.05
    assert validate_pronto(code).valid


# -- refusals -------------------------------------------------------------


@pytest.mark.parametrize(("change", "message"), [
    (lambda r: r["fields"].append({"name": "x", "at": "0.1", "bits": 2,
                                   "const": 0}), "already power's"),
    (lambda r: r["fields"].append({"name": "x", "at": "4.6", "bits": 4,
                                   "const": 0}), "run past frame 0"),
    (lambda r: r["fields"].append({"name": "x", "at": "1.0", "bits": 2,
                                   "const": 7}), "do not fit 2 bits"),
    (lambda r: r["fields"][0].update(map={"cool": 0}), "no value for heat"),
    (lambda r: r["fields"][0].update(map={"cool": 0, "heat": 1, "warm": 2}),
     "not a declared mode value"),
    (lambda r: r["fields"].append({"name": "s", "at": "1.0", "bits": 8,
                                   "fn": "sum", "over": [{"bytes": [0, 1]}]}),
     "reads its own bits"),
    (lambda r: r["fields"].extend([
        {"name": "a", "at": "2.0", "bits": 8, "fn": "sum",
         "over": [{"bytes": [3, 3]}]},
        {"name": "b", "at": "3.0", "bits": 8, "fn": "sum",
         "over": [{"bytes": [0, 0]}]}]), "reads b, which is computed after it"),
    (lambda r: r["fields"].append({"name": "x", "at": "1.0", "bits": 8,
                                   "fn": "magic"}), "fn: one of"),
    (lambda r: r.pop("off"), "off_pronto is required"),
    (lambda r: r["frames"][0].update(template="00"), "5 bytes for 40 bits"),
    (lambda r: r["axes"].update(fan=["low"]), "fan: no field encodes it"),
])
def test_refusals(change, message):
    raw = one_frame([])
    change(raw)
    layout, errors = parse(raw)
    assert layout is None
    assert any(message in e for e in errors), errors


# -- on/off functions ------------------------------------------------------


def _with_function(**extra):
    return one_frame([{"name": "ion", "at": "0.4", "bits": 1, "axis": "ionizer",
                       "map": {"off": 0, "on": 1}}],
                     functions=["ionizer"], **extra)


def test_a_function_rides_on_every_state():
    layout = ok(_with_function())
    assert layout.functions == ["ionizer"]
    assert layout.state_count() == 2 * 2
    # Off unless the state says on, and it never becomes a lattice axis.
    assert layout.complete({"mode": "heat"})["ionizer"] == "off"
    assert "ionizer" not in layout.mode_axes("heat")
    assert built(_with_function())[0][0] == 0b00010
    assert built(_with_function(), {"mode": "cool", "ionizer": "on"})[0][0] == 0b10010
    with pytest.raises(cl.StateError, match="ionizer 'maybe'"):
        cl.build(layout, {"mode": "cool", "ionizer": "maybe"})


@pytest.mark.parametrize(("change", "message"), [
    (lambda r: r.update(functions=["fan"]), "is a setting, not a function"),
    (lambda r: r.update(functions=["Bad Name"]), "lowercase letters"),
    (lambda r: r.update(functions=["ionizer", "ionizer"]), "distinct names"),
    (lambda r: r.update(functions=["ionizer", "beep"]),
     "functions.beep: no field encodes it"),
    (lambda r: r["fields"][2].update(map={"on": 1}), "no value for off"),
    (lambda r: r["fields"][2].update(map=None, linear={"scale": 1}),
     "only the temperature is a number"),
])
def test_function_refusals(change, message):
    raw = _with_function()
    change(raw)
    if raw["fields"][2].get("map") is None:
        raw["fields"][2].pop("map", None)
    layout, errors = parse(raw)
    assert layout is None
    assert any(message in e for e in errors), errors


def test_unknown_states_are_refused_at_build():
    layout = ok(one_frame([{"name": "t", "at": "1.0", "bits": 8,
                            "axis": "temp", "linear": {"offset": 0}}]))
    with pytest.raises(cl.StateError, match="mode 'fan'"):
        cl.build(layout, {"mode": "fan"})
    with pytest.raises(cl.StateError, match="temp 25"):
        cl.build(layout, {"mode": "cool", "temp": 25})


def test_the_builder_imports_nothing_from_hair():
    tree = ast.parse((HERE.parent / "code_layout.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and not (node.module or "").startswith(
                "custom_components"), node.module
        elif isinstance(node, ast.Import):
            assert all(not a.name.startswith("custom_components")
                       for a in node.names)


# -- whole remotes ---------------------------------------------------------


GREE = {
    "carrier_hz": 38000,
    "bit_order": "lsb_first",
    "timing": {"header_mark": 8974, "header_space": 4487, "bit_mark": 620,
               "zero_space": 520, "one_space": 1600, "frame_gap": 9000,
               "lead_out": 0},
    "axes": {"mode": ["cool", "heat", "dry", "fan_only"],
             "fan": ["auto", "low", "mid", "high"],
             "temp": {"min": 16, "max": 30, "step": 1}},
    "frames": [{"bits": 35, "template": "0800605002"},
               {"bits": 32, "template": "00200000"}],
    "fields": [
        {"name": "mode", "at": "0.0", "bits": 3, "axis": "mode",
         "map": {"cool": 1, "dry": 2, "fan_only": 3, "heat": 4}},
        {"name": "power", "at": "0.3", "bits": 1, "axis": "power",
         "map": {"off": 0, "on": 1}},
        {"name": "fan", "at": "0.4", "bits": 2, "axis": "fan",
         "map": {"auto": 0, "low": 1, "mid": 2, "high": 3},
         "by_mode": {"dry": {"const": 0}}},
        {"name": "temp", "at": "1.0", "bits": 4, "axis": "temp",
         "linear": {"offset": -16}},
        {"name": "checksum", "frame": 1, "at": "3.4", "bits": 4, "fn": "sum",
         "unit": "nibble", "add": 10,
         "over": [{"frame": 0, "nibbles": [[0, "low"], [1, "low"],
                                           [2, "low"], [3, "low"]]},
                  {"frame": 1, "nibbles": [[0, "high"], [1, "high"],
                                           [2, "high"]]}]},
    ],
    "off": {"mode": "cool", "fan": "auto", "temp": 24},
}

MHI48 = {
    "bit_order": "lsb_first",
    "timing": {"header_mark": 5829, "header_space": 7629, "bit_mark": 549,
               "zero_space": 1556, "one_space": 3601, "frame_gap": 0},
    "axes": {"mode": ["cool", "heat", "dry"],
             "fan": ["auto", "low", "med", "high"],
             "temp": {"min": 18, "max": 30, "step": 1}},
    "frames": [{"bits": 48, "template": "8F00E0002AD5"}],
    "fields": [
        {"name": "fan", "at": "0.5", "bits": 2, "axis": "fan",
         "map": {"low": 0, "med": 1, "high": 2, "auto": 3}},
        {"name": "mode", "at": "2.0", "bits": 3, "axis": "mode",
         "map": {"heat": 3, "dry": 5, "cool": 6}},
        {"name": "temp", "at": "2.4", "bits": 4, "axis": "temp",
         "linear": {"scale": -1, "offset": 32}},
        {"name": "~0", "at": "1.0", "bits": 8, "fn": "invert",
         "of": {"at": "0.0"}},
        {"name": "~2", "at": "3.0", "bits": 8, "fn": "invert",
         "of": {"at": "2.0"}},
    ],
}


def _with_off_pronto(raw, family):
    _, states = _pack_codes(family)
    return {**raw, "off_pronto": states[0][1]}


@pytest.mark.parametrize(("family", "layout_raw"), [
    ("GREE", GREE), ("MHI48", _with_off_pronto(MHI48, "MHI48")),
])
def test_a_whole_remote_rebuilds_its_pack(family, layout_raw):
    layout = ok(copy.deepcopy(layout_raw))
    _, states = _pack_codes(family)
    assert states
    for state, pronto in states:
        full = cl.check_state(layout, state)
        assert cl.compare(layout, full, pronto) is None, (state, cl.compare(
            layout, full, pronto))
        assert validate_pronto(cl.build(layout, full)).valid


def test_witnesses_are_checked_on_parse():
    _, states = _pack_codes("GREE")
    raw = copy.deepcopy(GREE)
    raw["witnesses"] = [{"state": s, "pronto": p} for s, p in states[:5]]
    ok(raw)
    raw["fields"][3]["linear"] = {"offset": -15}
    layout, errors = parse(raw)
    assert layout is None
    assert any("frame 0 bit 1." in e for e in errors), errors


# -- every family's integrity rules ---------------------------------------


def _rule_fields(rule):
    """A field map integrity rule written as layout functions."""
    p, kind = rule["params"], rule["type"]
    frame = p.get("frame", 0)
    if kind == "checksum_sum":
        lo, hi = p["range"]
        fn = {"fn": "sum", "over": [{"frame": frame, "bytes": [lo, hi]}],
              "add": p.get("offset", 0)}
        if p.get("scale", 1) == -1:
            fn["negate"] = True
        return [{"name": "sum", "frame": frame, "at": f"{p['target_byte']}.0",
                 "bits": 8, **fn}], None
    if kind == "nibble_sum":
        segs: dict[int, list] = {}
        for entry in p["nibbles"]:
            f, b, half = entry if len(entry) == 3 else (frame, *entry)
            segs.setdefault(f, []).append([b, half])
        at = f"{p['target_byte']}.{4 if p['bits'] == 'high_nibble' else 0}"
        return [{"name": "nibbles", "frame": frame, "at": at, "bits": 4,
                 "fn": "sum", "unit": "nibble", "add": p.get("offset", 0),
                 "over": [{"frame": f, "nibbles": n} for f, n in segs.items()]}
                ], None
    if kind == "complement_pairs":
        pairs = p.get("pairs") or [[p["start"] + 2 * i, p["start"] + 2 * i + 1]
                                   for i in range(p["count"])]
        return [{"name": f"~{a}", "frame": frame, "at": f"{b}.0", "bits": 8,
                 "fn": "invert", "of": {"frame": frame, "at": f"{a}.0"}}
                for a, b in pairs], None
    if kind == "frame_repeat":
        return [], (frame, p["equals"])
    raise AssertionError(kind)


def _families():
    return sorted(p.stem for p in PACKS.glob("*.json")
                  if "." not in p.stem)


def test_every_rule_kind_is_covered():
    kinds = set()
    for family in _families():
        fmap = yaml.safe_load((MAPS / f"{family}.yaml").read_text())
        kinds |= {r["type"] for r in fmap.get("integrity", [])}
    assert kinds == {"checksum_sum", "nibble_sum", "complement_pairs",
                     "frame_repeat"}


@pytest.mark.parametrize("family", _families())
def test_every_integrity_rule_recomputes(family):
    fmap = yaml.safe_load((MAPS / f"{family}.yaml").read_text())
    rules = fmap.get("integrity", [])
    if not rules:
        pytest.skip(f"{family} states no integrity rule")
    frame_spec = fmap["frame"]
    order = frame_spec["bit_order"]
    _, states = _pack_codes(family)
    checked = 0
    for state, pronto in states:
        decoded = _segment(cl.pronto_pairs(pronto), frame_spec["timing"])
        sizes = [len(f["bits"]) for f in decoded]
        if sizes != frame_spec.get("frame_layout", sizes):
            continue            # a short capture; the reader's business
        frames_bytes = [_bytes(f["bits"], order) for f in decoded]
        fields, copies = [], []
        for rule in rules:
            fs, cp = _rule_fields(rule)
            fields += fs
            if cp:
                copies.append(cp)
        # Blank every bit a function writes, so the layout has to
        # recompute it rather than read it back.
        blank = copy.deepcopy(frames_bytes)
        for f in fields:
            byte, bit = map(int, f["at"].split("."))
            blank[f["frame"]][byte] &= ~(cl.mask(f["bits"]) << bit) & 0xFF
        frames = []
        for n, (size, data) in enumerate(zip(sizes, blank, strict=True)):
            source = next((e for c, e in copies if c == n), None)
            if source is not None:
                frames.append({"bits": size, "copy_of": source})
                continue
            if order == "msb_first" and size % 8:
                pytest.skip("partial msb-first frame")
            frames.append({"bits": size,
                           "template": "".join(f"{b:02X}" for b in data)})
        raw = {
            "bit_order": order,
            "timing": {"bit_mark": 500, "zero_space": 500, "one_space": 1500,
                       "frame_gap": 10000},
            "axes": {"mode": ["any"], "temp": [24]},
            "frames": frames, "fields": fields,
            "off_pronto": pronto,
        }
        layout = ok(raw)
        rebuilt = cl.frame_bytes(layout, {"mode": "any", "power": "on"})
        assert rebuilt == frames_bytes, (family, state)
        checked += 1
    assert checked, family


# -- the code layout as a wig (hair-wig/6) --------------------------------


from custom_components.hair import matrix_store  # noqa: E402
from custom_components.hair.wig_climate import (  # noqa: E402
    dimension_checklist,
    matrix_capabilities,
    matrix_summary,
    resolve_cell,
)
from custom_components.hair.wig_comb import comb_wig  # noqa: E402
from custom_components.hair.wig_format import (  # noqa: E402
    LayoutCells,
    cells_content_hash,
    is_code_layout,
    parse_wig,
    serialize_wig,
)


def wig_text(layout_raw, fmt="hair-wig/6", **climate):
    return json.dumps({
        "format": fmt, "name": "Layout AC", "kind": "ac",
        "climate": {"code_layout": layout_raw, **climate},
    })


def gree_wig(**extra):
    result = parse_wig(wig_text({**copy.deepcopy(GREE), **extra}))
    assert result.wig is not None, result.errors
    return result.wig


def test_a_layout_wig_is_read_without_building_its_lattice():
    wig = gree_wig()
    m = wig.climate
    assert is_code_layout(m)
    assert isinstance(m.cells, LayoutCells)
    assert m.modes == ["cool", "heat", "dry", "fan_only"]
    assert (m.min_temp, m.max_temp, m.precision) == (16.0, 30.0, 1.0)
    # 3 modes x 4 fans x 15 temps, and dry: 15 temps (it forces the fan).
    assert len(m.cells) == 3 * 4 * 15 + 15
    assert m.cells._cache == {}
    _, states = _pack_codes("GREE")
    layout = m.code_layout
    for state, pronto in states[:10]:
        cell = resolve_cell(m, state["mode"], state["fan"], None, state["temp"])
        assert cell is not None
        full = cl.check_state(layout, state)
        assert cell.pronto == cl.build(layout, full)
        assert cl.compare(layout, full, pronto) is None


def test_a_layout_wig_is_written_back_as_its_layout():
    wig = gree_wig()
    out = json.loads(serialize_wig(wig))
    assert out["format"] == "hair-wig/6"
    assert out["climate"] == {"code_layout": GREE}
    again = parse_wig(serialize_wig(wig)).wig
    assert cells_content_hash(again.climate) == cells_content_hash(wig.climate)


def test_the_hash_is_the_layouts_and_witnesses_do_not_move_it():
    plain = gree_wig()
    _, states = _pack_codes("GREE")
    witnessed = gree_wig(witnesses=[{"state": s, "pronto": p}
                                    for s, p in states[:3]])
    assert cells_content_hash(plain.climate) == cells_content_hash(witnessed.climate)
    moved = copy.deepcopy(GREE)
    moved["fields"][3]["linear"] = {"offset": -15}
    other = parse_wig(wig_text(moved)).wig
    assert cells_content_hash(other.climate) != cells_content_hash(plain.climate)


@pytest.mark.parametrize(("text", "message"), [
    (wig_text(GREE, fmt="hair-wig/5"), "a code layout needs hair-wig/6"),
    (wig_text(GREE, cells=[]), "cannot sit beside cells"),
    (wig_text({**GREE, "off": {"mode": "warm"}}), "code_layout.off"),
])
def test_a_layout_wig_is_refused(text, message):
    result = parse_wig(text)
    assert result.wig is None
    assert any(message in e for e in result.errors), result.errors


def test_capabilities_checklist_and_summary_read_the_layout():
    m = gree_wig().climate
    caps = matrix_capabilities(m)
    assert caps["cool"].fans == ("auto", "low", "mid", "high")
    assert caps["dry"].fans == ()
    assert caps["cool"].has_temperature
    rows = dimension_checklist(m)
    keys = [r.key for r in rows]
    assert keys[-1] == "off" and len(keys) == len(set(keys))
    assert {r.mode for r in rows if r.mode} == set(m.modes)
    assert all(validate_pronto(r.pronto).valid for r in rows)
    summary = matrix_summary(m)
    assert summary["code_layout"]["states"] == len(m.cells)
    assert summary["cells"] == len(m.cells)


def test_the_comb_reads_a_sample():
    report = comb_wig(gree_wig())
    assert report.coverage.codes < 20


def test_a_device_stores_the_layout(tmp_path):
    m = gree_wig().climate
    matrix_store.write_matrix(tmp_path, "dev1", m)
    stored = json.loads(matrix_store.matrix_path(tmp_path, "dev1").read_text())
    assert stored["format"] == "hair-matrix/2"
    assert stored["climate"] == {"code_layout": GREE}
    loaded = matrix_store.load_matrix(tmp_path, "dev1")
    assert is_code_layout(loaded)
    assert cells_content_hash(loaded) == cells_content_hash(m)
    cell = resolve_cell(loaded, "heat", "high", None, 27)
    assert cell.pronto == cl.build(loaded.code_layout, {
        "mode": "heat", "fan": "high", "temp": 27})


def test_a_thinned_layout_is_a_lattice_again(tmp_path):
    m = gree_wig().climate
    m.cells = [c for c in m.cells if c.mode != "dry"]
    assert not is_code_layout(m)
    matrix_store.write_matrix(tmp_path, "dev2", m)
    stored = json.loads(matrix_store.matrix_path(tmp_path, "dev2").read_text())
    assert stored["format"] == "hair-matrix/1"
    assert len(stored["climate"]["cells"]) == 3 * 4 * 15


def test_a_huge_layout_wig_loads_sends_and_combs_quickly():
    raw = {
        "timing": {"header_mark": 9000, "header_space": 4500, "bit_mark": 600,
                   "zero_space": 550, "one_space": 1650, "frame_gap": 20000},
        "axes": {"mode": ["cool", "heat", "dry", "auto"],
                 "fan": [f"f{n}" for n in range(64)],
                 "swing": [f"s{n}" for n in range(64)],
                 "temp": {"min": 10, "max": 41.5, "step": 0.5},
                 "preset": ["none", "eco", "boost"]},
        "frames": [{"bits": 48, "template": "000000000000"}],
        "fields": [
            {"name": "mode", "at": "0.0", "bits": 2, "axis": "mode",
             "map": {"cool": 0, "heat": 1, "dry": 2, "auto": 3}},
            {"name": "power", "at": "0.2", "bits": 1, "axis": "power",
             "map": {"off": 0, "on": 1}},
            {"name": "preset", "at": "0.3", "bits": 2, "axis": "preset",
             "map": {"none": 0, "eco": 1, "boost": 2}},
            {"name": "fan", "at": "1.0", "bits": 6, "axis": "fan",
             "map": {f"f{n}": n for n in range(64)}},
            {"name": "swing", "at": "2.0", "bits": 6, "axis": "swing",
             "map": {f"s{n}": n for n in range(64)}},
            {"name": "temp", "at": "3.0", "bits": 7, "axis": "temp",
             "linear": {"scale": 2, "offset": -20}},
            {"name": "crc", "at": "5.0", "bits": 8, "fn": "crc", "width": 8,
             "poly": 7, "over": [{"bytes": [0, 4]}]},
        ],
        "off": {"mode": "cool"},
    }
    start = time.perf_counter()
    wig = parse_wig(wig_text(raw)).wig
    assert wig is not None
    m = wig.climate
    assert len(m.cells) == 4 * 64 * 64 * 64
    assert [e.key for e in m.extras] == ["eco", "boost"]
    assert matrix_summary(m)["code_layout"]["states"] == 3 * 4 * 64 ** 3
    cell = resolve_cell(m, "heat", "f40", "s3", 22.5)
    assert cell is not None and cell.temp == 22.5
    assert m.extras[0].cells[-1].mode == "auto"
    rows = dimension_checklist(m)
    assert len(rows) < 600
    comb_wig(wig)
    assert len(serialize_wig(wig)) < 20_000
    assert time.perf_counter() - start < 5


# -- a real remote ---------------------------------------------------------


PANASONIC = HERE / "code_layout_fixtures" / "panasonic216-captured.wig.json"


def test_a_real_remote_rebuilds_every_press():
    """The Panasonic S2403PU3H-1: 21 presses of the physical remote, each
    rebuilt pulse for pulse by a seven-field layout (the parser refuses
    the file otherwise), and 4,248 states from those seven fields."""
    text = PANASONIC.read_text()
    result = parse_wig(text)
    assert result.wig is not None, result.errors
    m = result.wig.climate
    assert len(m.code_layout.witnesses) == 21
    # nanoe-X is a function: it doubles the states, not the lattice.
    assert m.code_layout.functions == ["nanoe_x"]
    assert len(m.cells) == 2124 and not m.extras
    assert m.code_layout.state_count() == 4248
    # A press the layout does not rebuild refuses the file, naming the bit.
    raw = json.loads(text)
    fields = raw["climate"]["code_layout"]["fields"]
    next(f for f in fields if f["name"] == "fan")["map"]["auto"] = 11
    bad = parse_wig(json.dumps(raw))
    assert bad.wig is None
    assert any("frame 1 bit 8." in e for e in bad.errors), bad.errors
