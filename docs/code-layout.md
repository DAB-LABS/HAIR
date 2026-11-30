# Code layout: fields and functions

A code layout describes an air-conditioner remote's message once, as a table of bit fields. HAIR builds the one IR code a state needs at the moment it sends it. It is the `climate.code_layout` block of a `hair-wig/6` wig; the format rules (hashing, versioning, device storage) are in [wig-format.md](wig-format.md#code-layout-hair-wig6). This page is the reference for writing one.

An AC remote sends its whole state on every press: mode, temperature, fan, swing, power, presets and on/off features, then usually a checksum. Every code it can send is the same message with a few fields changed. Written out code by code, a remote can run to megabytes. A layout stays a few kilobytes however many states it covers: a test layout with 3,145,728 states is under 20 KB.

You write three things:

- **The wire:** pulse timings and the frames, each with a constant background (its template).
- **The settings:** the modes, fans, swings, temperatures and presets the remote offers, and its on/off functions.
- **The fields:** where each setting goes in the message, how it is encoded, and the functions (checksums and the like) computed from other bits.

Captured presses of the real remote ride along as **witnesses**. HAIR refuses the file unless the layout rebuilds every one pulse for pulse.

## Contents

- [The shape of a layout](#the-shape-of-a-layout)
- [Positions: `at`, `bits`, `shift`](#positions-at-bits-shift)
- [Constant and setting fields](#constant-and-setting-fields)
- [Functions](#functions)
- [Segments: what a function reads](#segments-what-a-function-reads)
- [Worked example: Panasonic S2403PU3H-1](#worked-example-panasonic-s2403pu3h-1)
- [Writing a layout from captures](#writing-a-layout-from-captures)
- [What is refused, and the limits](#what-is-refused-and-the-limits)

## The shape of a layout

A layout is one JSON object:

| Key | Required | What it holds |
| --- | --- | --- |
| `timing` | yes | Pulse lengths in microseconds (below) |
| `axes` | yes | The settings and their display order |
| `functions` | no | On/off features sent with every state, up to 16 (below) |
| `frames` | yes | 1 to 8 frames, in transmit order |
| `fields` | yes | Up to 256 fields |
| `off` or `off_pronto` | one of them | The state power-off is built from, or a fixed Pronto off code |
| `carrier_hz` | no | Default `38000` |
| `bit_order` | no | `lsb_first` (default) or `msb_first`: which end of each byte is sent first |
| `witnesses` | no | Up to 64 captured presses, `{"state": {...}, "pronto": "..."}` |

### `timing`

| Key | Required | Meaning |
| --- | --- | --- |
| `bit_mark` | yes | The mark before every bit |
| `zero_space` | yes | The space that means 0 |
| `one_space` | yes | The space that means 1 |
| `frame_gap` | yes | The default space after each frame |
| `header_mark`, `header_space` | both or neither | Each frame's default header |
| `footer_mark` | no | The mark that closes a frame, default `bit_mark` |
| `lead_out` | no | The space after the last frame, default its gap |
| `zero_mark`, `one_mark` | no | For a remote whose 0 and 1 differ in the mark too, default `bit_mark` |

A frame goes on the air as: its `lead` pairs, its header, one mark/space pair per bit, the footer mark and its gap, then its `end` pairs.

### `axes`

```json
"axes": {
  "mode": ["cool", "heat", "dry", "fan_only"],
  "fan": ["auto", "low", "medium", "high"],
  "swing": ["off", "auto"],
  "temp": {"min": 16, "max": 30, "step": 0.5},
  "preset": ["none", "eco"]
}
```

- `mode` and `temp` are required; `fan`, `swing` and `preset` are optional lists of names, up to 64 each.
- `temp` is `{"min", "max", "step"}` or a list of temperatures (`[16, 18, 20]`), up to 257 values.
- `power` is always there, with the values `on` and `off`.
- The first `preset` is the main set of states. Each other preset is a separate set of states, offered on the thermostat as a Home Assistant preset. Presets are exclusive: the unit is in one at a time. An independent on/off feature belongs in `functions` instead.
- Names are used exactly as written: they are what Home Assistant shows and what fields map from.

### `functions`

```json
"functions": ["nanoe_x"]
```

A function is an on/off feature the remote sends in every state, such as nanoe-X, an ionizer or the beep. It is independent of the settings and of other functions, so it is not a preset: a preset list would need one entry per combination.

- Each name is lowercase letters, digits and `_`, starting with a letter, and is not a setting's name (`mode`, `fan`, `swing`, `temp`, `preset`, `power`).
- Its values are `off` and `on`; a state that leaves it out is `off`. A field encodes it like a setting, with `axis` set to the function's name.
- Home Assistant shows each one as a switch on the device, beside the thermostat. Turning it on or off sends the current state with the new value when the unit is on; while the unit is off, it waits for the next send.
- A function doubles the states the layout builds, not the cells it lists: the thermostat's states are the same, and each is sent with the functions as they are.
- Codes sent from HAIR's matrix card are built with every function off.

### Frames

```json
"frames": [
  {"bits": 35, "template": "0800605002"},
  {"bits": 32, "template": "00200000", "header": null, "gap": 0}
]
```

| Key | Meaning |
| --- | --- |
| `bits` | How many bits it sends, 1 to 1,024. The last byte may be partial: Gree's first frame is 35 bits. |
| `template` | The constant bits as hex, one byte per 8 bits (round up). Every bit no field writes comes from here. |
| `header` | This frame's own `[mark, space]`, or `null` for a frame with no header. Default: the timing's header. |
| `gap` | The space after this frame. Default `frame_gap`. |
| `lead`, `end` | Up to eight extra `[mark, space]` pairs before the header or after the gap. Daikin64 opens with two long pulses. |
| `copy_of` | An earlier frame this one repeats bit for bit (Midea/Coolix, Mitsubishi). A copy has no template and no fields of its own. |

### `off` and `off_pronto`

`off` names the state power-off is built from, with `power` set to `off`; a setting it leaves out takes its first value. A remote with no power bit gives `off_pronto` instead: a complete Pronto code, sent as written.

### `witnesses`

```json
"witnesses": [
  {"state": {"mode": "cool", "fan": "auto", "temp": 24, "power": "on"}, "pronto": "0000 006D 0098 0000 ..."}
]
```

Each witness is a real press and the state it was pressed in. The file is refused unless the layout builds the same code: the same number of mark/space pairs, and each captured pulse nearer the built one than any other length the code uses, and within a factor of two of it. The refusal names the frame and the bit that differ, such as `frame 1 bit 8.4`. A witness proves only its own state, so values nobody pressed are inferred, not checked.

## Positions: `at`, `bits`, `shift`

`"at": "5.4"` means **byte 5, bit 4** of the field's `frame` (default 0). Bytes count from 0 in transmit order. Bit 0 is the byte's least significant bit, worth 1; bit 7 is its most significant, worth 128.

```
byte 5           bit:  7  6  5  4   3   2  1   0
                       └── mode ──┘  │   └ ┘   └ power   "at": "5.0", "bits": 1
                       "at": "5.4"   │  unused
                       "bits": 4     └ constant 1 (template)
```

- **`bits`** is the width, 1 to 32. The field fills upward from `at`, and the value's lowest bit lands at `at`. Mode 3 at `"5.4"` adds 3 × 16 = 0x30 to byte 5.
- **A field may cross bytes.** `"at": "1.6", "bits": 4` takes bits 6 and 7 of byte 1, then bits 0 and 1 of byte 2.
- **A plain number works too:** `at` = byte × 8 + bit, so `"5.4"` is `44`.
- **`bit_order` never moves a position.** Bits are numbered by value, not by the order they leave the blaster, so a layout is written the same way for an LSB-first or an MSB-first remote.
- **`shift`** (0 to 31) writes `value >> shift`, to split one value across two places. Each piece then gives **`value_bits`**, the width of the whole value, which is what the encoding must fit. It defaults to `bits + shift`.

A 4-bit fan value, low 2 bits in byte 3 and high 2 bits in byte 1:

```json
{"name": "fan_lo", "at": "3.0", "bits": 2, "value_bits": 4, "axis": "fan", "map": {"low": 1, "high": 11}},
{"name": "fan_hi", "at": "1.4", "bits": 2, "shift": 2, "axis": "fan", "map": {"low": 1, "high": 11}}
```

## Constant and setting fields

Every field has `name` (used in error messages), optional `frame`, `at` and `bits`, and exactly one of `const`, `axis` or `fn`.

### Constant

```json
{"name": "model", "at": "15.0", "bits": 8, "const": 137}
```

Writes the same value in every code. The template already holds constants, so this is mostly for naming a byte you want to stand out.

### Setting: `map`

A lookup table from each value of the setting to a number:

```json
{"name": "mode", "at": "5.4", "bits": 4, "axis": "mode", "map": {"cool": 3, "dry": 2, "fan_only": 6}}
```

- `axis` is `mode`, `fan`, `swing`, `temp`, `preset`, `power` or one of the `functions`.
- The map must name every value of the setting, or give `else` for the rest. A flag is a map with an `else`:

```json
{"name": "quiet", "at": "9.6", "bits": 1, "axis": "fan", "map": {"quiet": 1}, "else": 0}
```

- Temperatures are keyed as text: `{"16": 32, "16.5": 33}`.
- Values are integers; write hex as `"0x3A"`.

### Setting: `linear`

For the temperature: `value × scale + offset`, then rounded.

```json
{"name": "temp", "at": "6.0", "bits": 8, "axis": "temp", "linear": {"scale": 2, "offset": 0}}
```

| Key | Default | Meaning |
| --- | --- | --- |
| `scale` | `1` | Multiplier, may be negative or fractional |
| `offset` | `0` | Added after scaling |
| `round` | `nearest` | `nearest` (halves round up) or `floor` |

What real remotes use:

| Remote's encoding | `linear` |
| --- | --- |
| T − 16 (Gree, AUX) | `{"offset": -16}` |
| T × 2 (Panasonic, Daikin) | `{"scale": 2}` |
| (T − 16) × 2, half degrees | `{"scale": 2, "offset": -32}` |
| 31 − T | `{"scale": -1, "offset": 31}` |
| 32 − T (Mitsubishi Heavy) | `{"scale": -1, "offset": 32}` |
| floor(T) − 8 | `{"offset": -8, "round": "floor"}` |

A temperature table with no pattern is a `map` instead.

### `encode` steps

Applied after `map` or `linear`, in the order listed, within the value's width:

| Step | Does | Example (4-bit field) |
| --- | --- | --- |
| `bcd` | Binary-coded decimal: each decimal digit in its own nibble | 25 → 0x25 (needs 8 bits) |
| `reverse` | The field's bits in reverse order | 0b0001 → 0b1000 |
| `invert` | The complement within the field | 0b0101 → 0b1010 |
| `swap_nibbles` | Swaps the two halves of an 8-bit value | 0x3A → 0xA3 |

ZHLT01 sends its temperature as the 4-bit reverse of 31 − T:

```json
{"name": "temp", "at": "1.0", "bits": 4, "axis": "temp", "linear": {"scale": -1, "offset": 31}, "encode": ["reverse"]}
```

### `by_mode`

Replaces the encoding in particular modes, with the same keys as the field's own:

```json
{"name": "temp", "at": "6.0", "bits": 8, "axis": "temp", "linear": {"scale": 2},
 "by_mode": {"fan_only": {"const": 54}}}
```

- `{"const": n}` means that mode ignores the setting and always sends `n`.
- A setting no field encodes in a mode is **absent from that mode**: Home Assistant offers no temperature in Panasonic's fan-only mode, and no fan in Gree's dry mode.
- A `map` or `linear` there means the mode encodes the setting differently, and the setting stays offered.

## Functions

A function field, `{"fn": ...}`, is computed from other bits of the message. Setting fields are written first, in list order. Functions run next, in list order, so a function may read another function listed before it. Copied frames are filled last. Every result is cut to the field's `bits`.

| `fn` | Computes | Typical use |
| --- | --- | --- |
| [`sum`](#sum) | Sum of the units in `over`, plus `add` | 8-bit and nibble checksums |
| [`xor`](#xor) | Exclusive or of the units | XOR checksums |
| [`count_ones`, `count_zeros`](#count_ones-and-count_zeros) | How many bits are set or clear, plus `add` | Samsung-style checks |
| [`parity`](#parity) | 1 when the set bits are odd (or even) | Parity bits |
| [`crc`](#crc) | A CRC over whole bytes | CRC-protected remotes |
| [`invert`](#invert-reverse-swap_nibbles-copy) | Complement of other bits | Payload/complement pairs |
| [`reverse`](#invert-reverse-swap_nibbles-copy) | Other bits in reverse order | Mirrored fields |
| [`swap_nibbles`](#invert-reverse-swap_nibbles-copy) | Another byte with its halves swapped | Swapped bytes |
| [`copy`](#invert-reverse-swap_nibbles-copy) | Other bits as they are | Repeated fields |

### `sum`

| Key | Default | Meaning |
| --- | --- | --- |
| `over` | required | The [segments](#segments-what-a-function-reads) to add up |
| `unit` | `byte` | `byte`, `nibble` or `bit`: what one term is |
| `add` | `0` | A constant added at the end |
| `negate` | `false` | Use `add − sum` instead of `sum + add` |
| `each` | none | Steps applied to every term before it is added: `reverse`, `invert`, `swap_nibbles` |
| `then` | none | Steps applied to the result: `reverse`, `invert`, `swap_nibbles` |

8-bit checksum of bytes 0 to 17 (Panasonic, Daikin, Mitsubishi, AUX, OEM112):

```json
{"name": "checksum", "frame": 1, "at": "18.0", "bits": 8, "fn": "sum", "over": [{"bytes": [0, 17]}]}
```

With a constant (TCL112's first frame adds 15):

```json
{"name": "checksum", "at": "13.0", "bits": 8, "fn": "sum", "over": [{"bytes": [0, 12]}], "add": 15}
```

A check byte that falls as the payload rises (Fujitsu's 0xD0 − sum of bytes 8 to 14):

```json
{"name": "checksum", "at": "15.0", "bits": 8, "fn": "sum", "over": [{"bytes": [8, 14]}], "negate": true, "add": 208}
```

A nibble checksum reading two frames (Gree: the low nibbles of frame 0 bytes 0 to 3 and the high nibbles of frame 1 bytes 0 to 2, plus 10, into the top of frame 1 byte 3):

```json
{"name": "checksum", "frame": 1, "at": "3.4", "bits": 4, "fn": "sum", "unit": "nibble", "add": 10,
 "over": [{"frame": 0, "nibbles": [[0, "low"], [1, "low"], [2, "low"], [3, "low"]]},
          {"frame": 1, "nibbles": [[0, "high"], [1, "high"], [2, "high"]]}]}
```

The sum of the 15 nibbles before it (Daikin64):

```json
{"name": "checksum", "at": "7.4", "bits": 4, "fn": "sum", "unit": "nibble", "over": [{"bits": ["0.0", "7.3"]}]}
```

A sum of bit-reversed bytes, itself reversed (remotes that compute their checksum in MSB-first order but send LSB-first):

```json
{"name": "checksum", "at": "12.0", "bits": 8, "fn": "sum", "over": [{"bytes": [0, 11]}], "each": ["reverse"], "then": ["reverse"]}
```

A complemented sum (`then: ["invert"]` gives 0xFF − sum, as an 8-bit value):

```json
{"name": "checksum", "at": "8.0", "bits": 8, "fn": "sum", "over": [{"bytes": [0, 7]}], "then": ["invert"]}
```

### `xor`

The same keys as `sum` except `negate`; `add` is XORed in at the end.

```json
{"name": "check", "at": "8.0", "bits": 8, "fn": "xor", "over": [{"bytes": [0, 7]}]}
```

### `count_ones` and `count_zeros`

| Key | Default | Meaning |
| --- | --- | --- |
| `over` | required | The segments to count in |
| `unit` | `bit` | How the segments are cut; the count is the same either way |
| `add` | `0` | A constant added to the count |
| `then` | none | Steps applied to the result: `reverse`, `invert` |

Samsung-style: count the clear bits of bytes 2 to 6 and send the count, inverted, in a nibble:

```json
{"name": "checksum", "at": "1.4", "bits": 4, "fn": "count_zeros", "over": [{"bytes": [2, 6]}], "then": ["invert"]}
```

### `parity`

A one-bit field. It is 1 when the number of set bits in `over` is odd, or with `"odd": false`, when it is even.

```json
{"name": "parity", "at": "4.7", "bits": 1, "fn": "parity", "over": [{"bits": ["0.0", "4.6"]}]}
```

### `crc`

| Key | Default | Meaning |
| --- | --- | --- |
| `over` | required | Whole bytes only |
| `width` | required | `8` or `16` |
| `poly` | required | The polynomial without its top bit, such as `"0x07"` or `"0x1021"` |
| `init` | `0` | Starting register value |
| `refin` | `false` | Reflect each input byte |
| `refout` | `false` | Reflect the result |
| `xorout` | `0` | XORed into the result |

These are the standard catalogue parameters, so a CRC named in a protocol write-up maps straight across. CRC-8 (poly 0x07) over bytes 0 to 4:

```json
{"name": "crc", "at": "5.0", "bits": 8, "fn": "crc", "width": 8, "poly": "0x07", "over": [{"bytes": [0, 4]}]}
```

CRC-16/IBM-3740 (CCITT-FALSE) into bytes 10 and 11:

```json
{"name": "crc", "at": "10.0", "bits": 16, "fn": "crc", "width": 16, "poly": "0x1021", "init": "0xFFFF", "over": [{"bytes": [0, 9]}]}
```

HAIR's CRCs match the published check values for CRC-8, CRC-8/NRSC-5, CRC-8/MAXIM, CRC-16/IBM-3740, CRC-16/ARC and CRC-16/X-25.

### `invert`, `reverse`, `swap_nibbles`, `copy`

These read one span, `of`, and write it transformed:

| Key | Default | Meaning |
| --- | --- | --- |
| `of.frame` | the field's frame | Which frame to read |
| `of.at` | required | Where the span starts |
| `of.bits` | the field's `bits` | How wide it is, 1 to 32; `swap_nibbles` reads exactly 8 |

Each payload byte followed by its complement (Mitsubishi Heavy, Midea/Coolix, ZHLT01), one field per pair:

```json
{"name": "~byte0", "at": "1.0", "bits": 8, "fn": "invert", "of": {"at": "0.0"}},
{"name": "~byte2", "at": "3.0", "bits": 8, "fn": "invert", "of": {"at": "2.0"}}
```

A field repeated elsewhere in the message, or in another frame:

```json
{"name": "mode_again", "frame": 1, "at": "2.0", "bits": 3, "fn": "copy", "of": {"frame": 0, "at": "0.0"}}
```

A whole frame that repeats another is a frame with `copy_of`, not a field.

## Segments: what a function reads

`over` is a list of segments. Each reads one frame (default: the function's own frame):

| Segment | Reads |
| --- | --- |
| `{"bytes": [first, last]}` | Bytes `first` to `last`, inclusive |
| `{"nibbles": [[byte, "low"], [byte, "high"], ...]}` | Exactly those nibbles, in that order; needs `"unit": "nibble"` |
| `{"bits": ["first", "last"]}` | Bit positions `first` to `last`, inclusive, written as `at` is |

A segment is cut into terms of the function's `unit`, low bits first: a `bytes` segment summed by `nibble` gives each byte's low nibble, then its high nibble. A segment must divide into whole units.

Add `"frame"` to read another frame: `{"frame": 0, "bytes": [0, 3]}`.

## Worked example: Panasonic S2403PU3H-1

The whole remote: two frames, seven fields and a checksum for 4,248 states (2,124 thermostat states, each with nanoe-X off or on). All 21 presses of the physical remote rebuild from it. The file is `custom_components/hair/tests/code_layout_fixtures/panasonic216-captured.wig.json`.

```json
{
  "carrier_hz": 38000,
  "bit_order": "lsb_first",
  "timing": {"header_mark": 3500, "header_space": 1750, "bit_mark": 435,
             "zero_space": 435, "one_space": 1300, "frame_gap": 10000},
  "axes": {
    "mode": ["cool", "dry", "fan_only"],
    "fan": ["auto", "low", "medium_low", "medium", "medium_high", "high"],
    "swing": ["auto", "highest", "high", "middle", "low", "lowest"],
    "temp": {"min": 16, "max": 30, "step": 0.5}
  },
  "functions": ["nanoe_x"],
  "frames": [
    {"bits": 64, "template": "0220E00400000006"},
    {"bits": 152, "template": "0220E004000800800000000EE0000089000000"}
  ],
  "fields": [
    {"name": "power", "frame": 1, "at": "5.0", "bits": 1, "axis": "power", "map": {"off": 0, "on": 1}},
    {"name": "mode", "frame": 1, "at": "5.4", "bits": 4, "axis": "mode", "map": {"cool": 3, "dry": 2, "fan_only": 6}},
    {"name": "temp", "frame": 1, "at": "6.0", "bits": 8, "axis": "temp", "linear": {"scale": 2},
     "by_mode": {"fan_only": {"const": 54}}},
    {"name": "swing", "frame": 1, "at": "8.0", "bits": 4, "axis": "swing",
     "map": {"auto": 15, "highest": 1, "high": 2, "middle": 3, "low": 4, "lowest": 5}},
    {"name": "fan", "frame": 1, "at": "8.4", "bits": 4, "axis": "fan",
     "map": {"auto": 10, "low": 3, "medium_low": 4, "medium": 5, "medium_high": 6, "high": 7}},
    {"name": "nanoe_x", "frame": 1, "at": "17.2", "bits": 1, "axis": "nanoe_x", "map": {"off": 0, "on": 1}},
    {"name": "checksum", "frame": 1, "at": "18.0", "bits": 8, "fn": "sum", "over": [{"bytes": [0, 17]}]}
  ],
  "off": {"mode": "cool", "fan": "auto", "swing": "high", "temp": 24, "nanoe_x": "on"}
}
```

Frame 0 never changes. Frame 1, byte by byte, for cool, auto fan, auto vane, 24 °C, nanoe X on, power on:

| Byte | Value | From |
| --- | --- | --- |
| 0–4 | `02 20 E0 04 00` | template |
| 5 | `39` | mode cool 3 in bits 4–7 (0x30) + constant bit 3 (0x08) + power on in bit 0 (0x01) |
| 6 | `30` | temperature 24 × 2 = 48 |
| 7 | `80` | template |
| 8 | `AF` | fan auto 0xA in bits 4–7 + vane auto 0xF in bits 0–3 |
| 9–16 | `00 00 0E E0 00 00 89 00` | template; byte 15 (0x89) is a model byte |
| 17 | `04` | nanoe X on in bit 2 |
| 18 | sum of bytes 0–17, kept to 8 bits | checksum |

Fan-only always sends byte 6 = 0x36 (54), whatever the dial says, so Home Assistant offers no temperature in that mode.

## Writing a layout from captures

1. **Capture presses that change one setting at a time** from a known state: every mode, then every fan speed, then every vane position, then the two ends of the temperature range and one half degree.
2. **Find the timing** from any capture: the header pair, the bit mark, the two spaces and the gap between frames.
3. **Decode each capture to bytes**, and set the bytes that never change as the template.
4. **Compare pairs of presses.** The bits that differ between cool and heat are the mode field; between 24 and 25 °C, the temperature. Read off each field's `at`, `bits` and values.
5. **Find the checksum.** Try a `sum` of every byte before the last one; if that fails, try `xor`, a nibble sum, an `add`, or `invert` on alternate bytes.
6. **Add every capture as a witness** and load the wig. A wrong field is refused, naming the frame and bit to look at.

The closet's summary lists how many witnesses a layout carries. Values nobody pressed are inferred from the pattern; press them and add them as witnesses to prove them.

## What is refused, and the limits

A layout is checked whole when it is read. It either builds every state its settings declare, or the file is refused with a reason naming the field:

- Two fields write the same bit.
- A field runs past the end of its frame.
- A value an encoding can produce does not fit its field (checked before any `encode` step, so a step never hides an overflow).
- A `map` leaves out a value of its setting and has no `else`, or names a value the setting does not have.
- A `linear` encoding on anything but the temperature.
- A function named like a setting, or two functions with one name.
- A function reads its own bits, reads a function listed after it, or reads a copied frame (read the frame it copies).
- A declared `fan`, `swing`, `preset` or function that no field encodes, or several modes and no field that encodes the mode.
- `off` names a state the settings do not have, or there is no power field and no `off_pronto`.
- A witness the layout does not rebuild.
- The off code, or a mode's code, is not valid Pronto.

| Limit | Value |
| --- | --- |
| Frames | 8 |
| Bits per frame | 1,024 |
| Fields | 256 |
| Bits per field | 32 |
| Values per setting | 64 |
| Functions | 16 |
| Temperature values | 257 |
| Witnesses | 64 |
| `lead` / `end` pairs per frame | 8 |
| Pulse length | 0 to 200,000 µs |
| States | no limit |

Not yet supported: HAIR does not update a code-layout device's climate entity when the physical remote is pressed.
