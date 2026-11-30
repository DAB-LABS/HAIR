# The wig format (hair-wig/3, /4 for extra lattices, /5 for radio codes)

A wig is a portable IR and RF code set: one JSON file describing one remote. HAIR reads wigs from `/config/hair/wigs/`, and any tool can emit them. This page is the format contract; if you build something that writes wigs, this is everything you need.

The current version is `hair-wig/3`, and it is what nearly every file declares: HAIR emits it for every wig, plain button sets and climate matrices alike, and new files -- including anything submitted to the WigShop -- must declare it or better. `hair-wig/4` adds exactly one thing, the climate block's `extras` key, and a file says `4` only when it carries one; a wig without extras is still a v3 file that every install already reads. `hair-wig/5` likewise adds one thing, radio signals, and a file says `5` only when it holds one (see Radio signals below). All three supersede `hair-wig/1` and `hair-wig/2`; the short history of those majors, and how existing old files are handled, lives in the collapsed section near the bottom.

## A complete example

```json
{
    "format": "hair-wig/3",
    "name": "Foxtel IQ",
    "brand": "Foxtel",
    "model": "IQ3",
    "notes": "Captured from an IQ3 remote, verified on hardware",
    "kind": "settopbox",
    "origin": "captured",
    "identifiers": {
        "fcc_id": "SUW74000BT"
    },
    "signals": [
        {
            "alias": "Power",
            "pronto": "0000 006d 0022 0002 ...",
            "ditto_count": 0,
            "bypass_protocol": false,
            "send_count": 1
        }
    ]
}
```

## Rules

**Required fields:** `format`, `name`, and a non-empty `signals` list. Each signal requires `alias` and `pronto`. Everything else is optional. One exception: a wig with a `climate` block may have an empty or absent `signals` list -- matrix-only wigs are legal, because the matrix is the payload and flat signals are the optional extras riding alongside it.

**`format`** must be `"hair-wig/3"` for any file written today, or `"hair-wig/4"` for a climate block carrying `extras` (see Extra lattices below), or `"hair-wig/6"` for a climate block written as a code layout (see Code layout below). The version follows the content, exactly as v2 did for the climate block itself, so a wig that does not use the key pays nothing for its existence. The major version gates parsing: a reader that sees a higher major version than it knows refuses the file and asks the user to update, rather than guessing. Readers below 3 refuse a v3 file with a version message, and that refusal is the point: without it an older reader would compute the previous canonical form, see a mismatch, and report what looks like tampering on a perfectly good file, which is the worst possible thing to tell someone about a file they trust. A reader that knows up to 3 refuses a v4 file for the same reason: it would otherwise hash a matrix without the codes in `extras` and call a good file tampered. The rule runs both ways, so a file stamped `/3` that carries `extras` is refused too (see Extra lattices below). (For what v3 changed and how the superseded majors are handled, see the collapsed section near the bottom.)

**`pronto`** carries the raw Pronto hex code, and it is the entire payload. Deliberately, there are no decoded-protocol fields in the file: the importing HAIR install decodes every signal fresh through its own decoders, so a wig can never carry a stale or wrong identity, and it benefits from decoders that shipped after the wig was written. Codes must be valid learned-format Pronto (`0000` header, correct burst-pair length math); HAIR validates each one and rejects the file with a per-signal reason if any code is malformed. Stored codes end in a zero trailing gap by design, which keeps signal identity byte-stable; a copy ready to transmit or to paste into another tool comes from the HAIR panel, which serves every code it shows with a real terminator.

**`send_count`** (optional, default 1) is how many times the whole signal transmits per press, for devices that need a repeat. Values are clamped to HAIR's supported range on import.

**`send_spacing_ms`** (optional per-signal integer, added in HAIR 0.15.0) is the start-to-start gap between those repeats, in milliseconds, from the start of one frame to the start of the next. Range 20 to 1000; a value outside it, or one that is not an integer, is **refused rather than clamped**, because a silently corrected cadence is a cadence nobody chose. Omit the key when you have nothing to say: a signal without it imports as an ordinary row and transmits the way HAIR has always transmitted repeats, until somebody opens it and saves.

It is **delivery, not identity**, and it is **outside every canonical form and every digest** -- `row_digest`, the canonical signals form, and the content hash all ignore it. That is deliberate and it is not the usual "metadata is outside the hash" argument. What this value does to the waveform depends on the importing house's hardware: on an ESPHome or Broadlink blaster the repeats are built into one timing list and the spacing is exact, while a Zigbee bridge cannot pace a bundle at all and sends the frames one at a time as it always did. A canonicalization contract cannot carry a member whose meaning changes with the reader's blaster. The consequence is recorded rather than hidden: two wigs that differ only in `send_spacing_ms` are the same codes and dedupe as one file, so a tuned value can be dropped on duplicate-drop.

A **cell-level** `send_spacing_ms` inside a `climate` matrix is preserved and ignored. Matrix cells have no spacing of their own; a key there rides through the unknown-keys rule unchanged and changes nothing about how the cell transmits.

From `hair-wig/3` it is a **ride-along**: carried, clamped, used to seed an adopted device, and deliberately **outside the content hash**. A claim has never attested it -- how many times a proof pressed was never part of what was proved -- and pinning a number nobody proved was the wrong kind of protection. The consequence is intended: five people proving the same codes at 3, 4, 3, 5 and 4 sends are proving the *same wig*, so their fittings accumulate on one file instead of forking it five ways. The honest cost is that someone can edit a send count on a signed wig and the signature still verifies. That edit is loud, locally fixable, and clamped on import; the protection budget goes to the flips that can make a device silently fail while still looking certified.

**`ditto_count`** (integer, added in `hair-wig/3`, always written explicitly) is how many repeat frames the encoder appends to each transmitted frame. Range 0..20, clamped on read; absent in a hand-made file reads as 0. It is **in the content hash**, because dittos change the waveform and the fitting transmits them.

A ditto is specifically the **NEC** repeat frame, and HAIR's editors only offer the field on a signal that decodes as NEC. The rule was measured rather than assumed, by counting the timings each protocol emits as the repeat count rises from 0 to 1 to 3: NEC goes 67, 71, 79, appending a four-entry frame each time. Samsung32 goes 67, 135, 271 and RC-5 goes 21, 43, 87 -- both duplicating the entire frame, which is what `send_count` already does, except from inside the hash where a delivery detail does not belong. Sharp and Sony do not move at all; they ignore the count, so a file carrying one would hash a number that never reaches the wire. A non-NEC signal should therefore always read 0. Files that carry otherwise still parse and still display their value, because a number hidden is a number nobody can find and correct.

It is named `ditto_count` rather than `repeat_count` on purpose. Inside HAIR dittos are called `repeat_count` while humans say "repeats" for send counts, and the portable format is the one place that ambiguity can be killed. The export boundary maps a device command's `repeat_count` onto this field, exactly as it maps `tx_force_raw` onto `bypass_protocol`.

Dittos are device grammar rather than environment. A strict receiver rejects a lone frame and needs the key-held pattern -- frame plus at least one repeat -- before it commits to a press, and standing closer does not change what a decoder chip demands. Send counts are the opposite: they answer "does the signal arrive", which is why one is hashed and the other is not.

`ditto_count` and `bypass_protocol` are **mutually exclusive**. A raw blob has no ditto grammar -- only the encoder can render a shortened repeat frame -- so HAIR's exporter writes `ditto_count: 0` on any pinned signal and reports the drop rather than doing it quietly. A hand-made file carrying both parses, and the code checker raises an advisory.

**`origin`** (optional, free-form string) records where the codes came from: `"captured"` for signals exported off real hardware, `"clipped"` for remotes assembled in HAIR's Clipper from pasted or library codes, `"device"` for a HAIR device's command set, `"converted"` or `"converted:smartir"` for adapter output that never touched hardware, `"plucked"` or `"plucked:tuya_local"` for codes extracted live from a vendor blaster. HAIR uses this to explain a wig's provenance in the UI. If you write an adapter, stamp your own: `"converted:yourtool"`.

**`kind`** (optional, added in HAIR 0.8.0) says what the device is: a short lowercase word with no separators. Brand and model say who made the device and which one; kind says what it is, which is what people search for when wigs are shared.

Since 2026-09-16 it is **a value from one list**, offered as a dropdown everywhere HAIR edits it, so that wigs from different closets say the same word for the same thing. The list, with the device type each word seeds when a wig is adopted onto a device:

| key | label | device type |
|---|---|---|
| `tv` | TV | `media_player` |
| `monitor` | Monitor | `media_player` |
| `projector` | Projector | `media_player` |
| `screen` | Projector screen | `screen` |
| `windowcovering` | Window covering | `screen` |
| `settopbox` | Set-top box | `media_player` |
| `player` | Disc or tape player | `media_player` |
| `soundbar` | Soundbar | `media_player` |
| `receiver` | Receiver | `media_player` |
| `amplifier` | Amplifier | `media_player` |
| `preamp` | Preamp | `media_player` |
| `dac` | DAC | `media_player` |
| `speaker` | Speaker | `media_player` |
| `minisystem` | Mini system | `media_player` |
| `avswitch` | AV switch | `other` |
| `camera` | Camera | `other` |
| `ac` | Air conditioner | `ac` |
| `heater` | Heater | `ac` |
| `fireplace` | Fireplace | `ac` |
| `fan` | Fan | `fan` |
| `ceilingfan` | Ceiling fan | `fan` |
| `airpurifier` | Air purifier | `fan` |
| `humidifier` | Humidifier | `other` |
| `dehumidifier` | Dehumidifier | `other` |
| `light` | Light | `light` |
| `candles` | Candles | `light` |
| `outlet` | Outlet | `switch` |
| `doorbell` | Doorbell | `other` |
| `gate` | Gate or garage door | `other` |
| `sensor` | Sensor | `other` |
| `robotvacuum` | Robot vacuum | `other` |
| `other` | Other | `other` |

**Files are never rewritten.** A wig carrying a word that is not on the list keeps it, byte for byte, however it got there: an older HAIR, another tool, a hand edit. HAIR reads such a word through a small alias map (`airconditioner` means `ac`, `blinds` means `windowcovering`) and, when even that cannot place it, shows the wig as Other with the file's own value beside it until somebody picks. Only new WRITES are gated: the save handlers take a list key or an alias and refuse anything else, which reaches an old client or a hand-built payload rather than a person, since the dropdown cannot produce one.

The stored value is squashed to lowercase letters and digits (so `Sound Bar` and `sound-bar` both mean `soundbar`). The WigShop accepts any kind; the dropdown is what makes uploads arrive saying the same thing.

**`identifiers`** (optional, added in HAIR 0.8.0) is a map of product identity anchors, for hardware whose brand and model do not mean much. The devices only community code sets will ever cover are exactly the ones with no real brand: the marketplace candle set, the no-name fan. When present it must be an object; each value is a non-empty string or a non-empty array of non-empty strings, since rebadged device families often carry several UPCs or listings for the same hardware (`"upc": ["812345678901", "812345678902"]`). Keys are free-form; these four are the documented conventions:

- `fcc_id`: the FCC ID printed on the device or remote. The strongest anchor when present, since the public grantee record leads to the actual maker, internal photos, and manuals. Many IR-only remotes are exempt from FCC certification, so this is often absent, which is why it is one convention among several rather than a required field.
- `upc`: the barcode on the retail box (UPC or EAN digits). Nearly every product has one.
- `asin`: the Amazon listing identifier, when "sold on Amazon as X" is the only name the product has.
- `oem`: the established manufacturer, once someone has actually established it. Kept separate from `brand` on purpose: `brand` records what the box said, `oem` records what was verified, and the two should never overwrite each other. A confidently wrong manufacturer is worse than an honest unknown.

Identifiers are search anchors for humans, not machine identity. The codes themselves remain the strongest fingerprint a wig has: two rebadged units from the same maker share their protocol and device address no matter whose logo is on the shell, and HAIR derives that identity fresh from every wig. Fill in whatever you know; leave out what you do not.

**`supersedes`** (optional top-level list, added in HAIR 0.9.7) is the wig's ancestry: wig ids newest first, naming the wig this one grew out of and that wig's own ancestors before it. Supersession is declared by the successor and never marked on the ancestor -- copies of the old file sit in closets nobody can reach, so the lineage has to ride on the file that travels. Save as new stamps it automatically, prepending the source wig's id onto the source's own ancestry; a from-scratch wig carries none. A reader uses it at the drop bar: an arriving wig whose ancestry names a wig already in the closet is offered as a replacement for that ancestor rather than filed as a twin. A bare string is accepted as a one-element list, and the list is capped at 16 ids at both ends, the oldest dropped first when it overflows. Like all metadata it is **outside every canonical form and every digest**, so lineage can never move a wig's identity or disturb a claim; it joins the known-key list beside `converted_from`, and an older reader round-trips it untouched under the unknown-keys rule.

**`bypass_protocol`** (optional per-signal boolean, added in HAIR 0.9.2) says *send these bytes verbatim; do not decode and re-encode them*. Normally an importing HAIR decodes each signal fresh and transmits clean rebuilt timings, which strips receiver distortion and is almost always right. It is wrong when a capture has its repeats baked in: some devices want a burst of frames, and rebuilding one clean frame from the decoded value throws the rest away, so the device does nothing. The field exists so that intent travels with the codes instead of being rediscovered by whoever imports the wig next.

It asserts nothing about protocol identity, only that these bytes are the payload. That is why it does not violate the no-decoded-fields rule: it cannot go stale against a better future decoder. `send_count` stays orthogonal (a bypassed signal can still repeat the whole blob N times), and carrier handling is unchanged. It bypasses the codec, not all processing.

Two rules ride with it:

- **It is IN the canonical hash, always explicitly.** It changes what transmits, so leaving it out would let someone alter a fitted wig's send behaviour while its signature still verified. HAIR 0.9.2 emitted it only when true, to avoid rolling every existing hash at once; `hair-wig/3` retired that shortcut in the same break that took the hash roll anyway, so the canonicalization spec now has zero conditional rules.
- **An older HAIR preserves it.** A reader that predates the field parses it as an unknown per-signal key, round-trips it on export, and excludes it from the hash. That install transmits the code the old way, and its fitting reads as not matching rather than silently attesting a code it sent differently.

**Unknown keys are tolerated and preserved.** A reader ignores top-level and per-signal keys it does not recognize, and an editor that re-saves a wig keeps them. This is how the format grows without breaking old installs.

**Validation is all-or-nothing.** A file either validates completely or is rejected with concrete, field-level reasons (`signals[3].pronto: ...`). There is no such thing as a half-imported wig.

**Size cap:** 16 MB. Raised from 1 MB in 0.8.8 for matrix wigs: a converted climate corpus file runs around 286 KB at the median and 7.9 MB at the worst case.

**File naming:** `<slug>.wig.json`, lowercase, hyphen-separated (for example `foxtel-iq.wig.json`). HAIR only scans files ending in `.wig.json`.

## The climate block

Added in HAIR 0.8.8 for stateful devices, air conditioners above all. An AC remote does not send buttons: every press transmits the complete state the unit should be in, so the code set is a matrix -- one complete Pronto code per mode / fan / swing / temperature combination -- rather than a list of signals. The optional top-level `climate` object carries that matrix.

```json
"climate": {
    "min_temp": 16,
    "max_temp": 30,
    "precision": 1,
    "modes": ["cool", "heat", "fan_only"],
    "fan_modes": ["auto", "low", "high"],
    "swing_modes": ["off", "swing"],
    "off": "0000 006d 0022 0002 ...",
    "on": "0000 006d 0022 0002 ...",
    "cells": [
        {
            "mode": "cool",
            "fan": "auto",
            "swing": "off",
            "temp": 22,
            "pronto": "0000 006d 0022 0002 ..."
        }
    ]
}
```

The field rules:

- **`min_temp`** and **`max_temp`** are required numbers with `min_temp` below `max_temp`. **`precision`** (optional, default 1) is the temperature step, a positive number; a few real matrices step by 0.5.
- **`unit`** (optional) is `"C"` or `"F"`, defaulting to `"C"`. SmartIR files carry no unit of their own, and most are written in Celsius, so HAIR's SmartIR converter follows a declared `temperatureUnit` of `"C"` or `"F"` when the file has one, and otherwise writes `"F"` only when `minTemperature` is 50 or above, a range no Celsius air conditioner has. It names the scale every temperature in the block is written in. Machine values stay file-native forever; displays convert dynamically to the install's unit, and names minted from a cell freeze in the minter's unit. HAIR's serializer emits the key only when it is `"F"`, so Celsius files stay byte-identical to files written before the key existed.
- **`modes`**, **`fan_modes`**, **`swing_modes`** (optional lists of non-empty strings) declare the vocabularies in display order. Vocabulary strings are VERBATIM everywhere: they are lookup keys and entity attribute values at once, so a reader or writer must never case-normalize or respell them.
- **`off`** is required and **`on`** is optional; both are complete-state Pronto codes, validated like any signal. Many real matrices carry only `off` because any cell send implies on.
- **`cells`** is a required non-empty list. Each cell requires `mode` (non-empty string) and `pronto` (valid Pronto); `fan`, `swing`, and `temp` are each optional, and `send_count` (optional, default 1) works exactly as it does on signals. Dimensions vary per branch: one mode subtree can carry fan / swing / temp while another is a bare one-code mode, so a cell simply omits the dimensions its branch does not have. A cell's canonical key is its coordinates joined by `/` with absent dimensions omitted -- `cool/auto/23`, or a bare `fan_only`.
- **Sparse matrices are honest.** A combination the device cannot do is simply not a cell. Readers must not invent, interpolate, or snap to invented states; HAIR sends nothing on a sparse miss.
- Unknown keys inside `climate` and inside each cell are tolerated and preserved, the same growth rule as everywhere else in the format.

### Extra lattices

Some sources vary a dimension the climate block has no axis for. The clearest case is a preset: a file may carry one complete mode / fan / swing / temperature lattice per preset name, so the lattices are peers rather than cells of one another. `extras` (optional list, added in `hair-wig/4`) carries the peer lattices.

```json
"extras": [
    {
        "axis": "preset",
        "key": "eco",
        "cells": [
            {"mode": "cool", "fan": "auto", "temp": 22, "pronto": "0000 006d 0022 0002 ..."}
        ]
    }
]
```

- **`axis`** (required, non-empty string) names what this lattice varies that the main one does not. `preset` is the only axis written today.
- **`key`** (required, non-empty string) is the source's own word for the value, verbatim, under the rule every vocabulary string follows: never case-normalized, never respelled.
- **`cells`** is a list of cells in exactly the `climate.cells` shape, held to exactly the `climate.cells` rules with Pronto validation included. Anything that already walks cells reads an extras lattice unchanged.
- One lattice stays in `cells` and the rest ride here. The one that stays is the source's own default where it names one; an importer says in its receipt which it kept.
- **Extras are inside the cells hash** when a matrix carries any (see Canonical cells form). They are real transmit recipes and a claim has to bind them: left outside, an extras lattice could be swapped wholesale on a signed wig and the signature would still verify, and a signature that covers some of a file's codes but not others is worse than none for what people use it for.
- A matrix with no extras is untouched in every respect. The key is absent from the file, absent from the canonical form, and the wig stays `hair-wig/3` with the hash it already had.
- **Extras are on the dimension checklist.** A fitting samples every extras lattice with the same sampler it uses for the main lattice -- every mode, every fan of the richest mode, every swing of that mode's primary fan, the two ends of the temperature range -- so a Perfect Fit covers every lattice the wig carries, not only the main one. Each lattice is sampled from its own cells, so a narrow preset contributes only the rows it actually has. `on` and `off` are checked once, for the matrix: a preset has no power code of its own. A fitting that proves the main lattice alone is not complete on a wig that carries extras.
- **The version is a floor for this key.** A file carrying `extras` under a stamp below `hair-wig/4` is refused with a message naming the version it needs. The reason is the hash: a reader that predates the key keeps `extras` as an unknown-key passthrough and hashes the matrix without it, this one folds it in, and the same bytes would then produce two `cells_hash` values with a signature binding one of them. HAIR always stamps `/4` when it writes extras, so only a hand edit or a stale format line meets this refusal.

A wig may carry a matrix, flat `signals`, or both. The flat signals alongside a matrix are the depth-0 extras (sleep timers, LED toggles, one-shot codes) that are buttons, not states.

## Code layout (hair-wig/6)

A climate block may describe its remote as a **code layout** instead of listing every cell. An air-conditioner remote sends its whole state on every press, so every code it can send is one message with a few fields swapped. A code layout describes that message once, as a lookup table of bit fields, and HAIR builds the one code a state needs when it needs it. Nothing is expanded: a remote with half-degree steps, 64 fan speeds, 64 vane positions and three presets has over three million states, and its layout is still a few kilobytes. A list of cells for the same remote would not fit in a wig at all.

```json
{
  "format": "hair-wig/6",
  "name": "Panasonic AC",
  "kind": "ac",
  "climate": {
    "code_layout": {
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
        {"name": "power", "frame": 1, "at": "5.0", "bits": 1, "axis": "power",
         "map": {"off": 0, "on": 1}},
        {"name": "mode", "frame": 1, "at": "5.4", "bits": 4, "axis": "mode",
         "map": {"cool": 3, "dry": 2, "fan_only": 6}},
        {"name": "temp", "frame": 1, "at": "6.0", "bits": 8, "axis": "temp",
         "linear": {"scale": 2}, "by_mode": {"fan_only": {"const": 54}}},
        {"name": "swing", "frame": 1, "at": "8.0", "bits": 4, "axis": "swing",
         "map": {"auto": 15, "highest": 1, "high": 2, "middle": 3, "low": 4, "lowest": 5}},
        {"name": "fan", "frame": 1, "at": "8.4", "bits": 4, "axis": "fan",
         "map": {"auto": 10, "low": 3, "medium_low": 4, "medium": 5, "medium_high": 6, "high": 7}},
        {"name": "nanoe_x", "frame": 1, "at": "17.2", "bits": 1, "axis": "nanoe_x",
         "map": {"off": 0, "on": 1}},
        {"name": "checksum", "frame": 1, "at": "18.0", "bits": 8, "fn": "sum",
         "over": [{"bytes": [0, 17]}]}
      ],
      "off": {"mode": "cool", "fan": "auto", "swing": "high", "temp": 24, "nanoe_x": "on"},
      "witnesses": [{"state": {"mode": "cool", "fan": "auto", "swing": "high", "temp": 24,
                               "nanoe_x": "on", "power": "off"},
                     "pronto": "0000 006D 0098 0000 ..."}]
    }
  }
}
```

Every field and function, with examples, is in [code-layout.md](code-layout.md). This section is the format's rules.

That is the whole of a real remote, the Panasonic S2403PU3H-1 (`tests/code_layout_fixtures/panasonic216-captured.wig.json`): seven fields and a checksum for 4,248 states, with 21 presses of the physical remote rebuilt pulse for pulse.

**The wire.**
- `timing` gives the pulse lengths in microseconds:
  - Required: `bit_mark`, `zero_space`, `one_space` and `frame_gap`.
  - Optional: `header_mark` and `header_space` (both or neither; a frame without them has no header), `footer_mark` (default `bit_mark`), `lead_out` (the space after the last frame, default its gap), and `zero_mark` / `one_mark` for a remote whose two bits differ in the mark too.
- `bit_order` is `lsb_first` (the default) or `msb_first`, which end of each byte goes on the air first. `carrier_hz` defaults to 38000.
- Each **frame** is `{"bits", "template", "header", "gap", "lead", "end", "copy_of"}`:
  - `bits`: how many bits it sends. The last byte may be partial (Gree's 35-bit frame).
  - `template`: the constant background in hex, one byte per 8 bits.
  - `header`: this frame's own `[mark, space]`, or `null` for none.
  - `gap`: the space after its footer mark.
  - `lead` / `end`: up to eight extra `[mark, space]` pairs before the header and after the gap.
  - `copy_of`: an earlier frame this one repeats bit for bit (Midea/Coolix, Mitsubishi). A copy has no template or fields of its own.

**The settings.** `axes` declares them and their display order. `mode` and `temp` are required; `fan`, `swing` and `preset` are optional lists of names; `temp` is `{"min", "max", "step"}` or a list of temperatures. `power` (`on`/`off`) is implicit. The first `preset` is the main lattice and each other preset an extras lattice, and the climate entity offers them as presets. `functions` (optional, up to 16 names) lists on/off features sent with every state, such as nanoe-X: each is a setting with the values `off` and `on`, `off` unless a state says otherwise, encoded by a field whose `axis` is its name. A function is not a lattice axis: it doubles the states the layout builds but not its cells, and Home Assistant shows it as a switch on the device that resends the current state with it.

**Positions.** A field's `at` is `"byte.bit"` within its `frame` (default 0), where bit 0 is the byte's least significant bit, or a plain bit number (`byte × 8 + bit`). The field fills `bits` bits upward from there and may cross into the next byte; the value's least significant bit lands at `at`. Positions never depend on `bit_order`, so a layout is written the same way whichever end the remote sends first. `shift` writes `value >> shift`, which splits one value across two fields; each piece then gives `value_bits`, the width of the whole value.

**A field** is exactly one of:
- **a constant**: `{"const": n}`;
- **a setting**, `{"axis": ...}`, encoded by:
  - `map`, a lookup table from each setting to a number, with `else` for the ones it leaves out (`"map": {"quiet": 1}, "else": 0` is a flag);
  - or `linear`, for the temperature: `value × scale + offset`, rounded `nearest` (the default) or `floor`. This covers `T - 16`, `T × 2`, `(T - 16) × 2`, `31 - T` and `floor(T) - 8`.

  Then any `encode` steps, applied in order:
  - `bcd`: binary-coded decimal;
  - `reverse`: the field's bits in reverse order (ZHLT01 sends `reverse(31 - T)`);
  - `invert`: the complement within the field;
  - `swap_nibbles`.

  `by_mode` replaces the encoding in particular modes. `{"const": n}` there means the mode ignores the setting. A setting that no field encodes in a mode is absent from that mode's cells, the way a dry mode with a fixed fan has no fan.
- **a function**, `{"fn": ...}`, computed from other bits after every setting is written, in the order the fields are listed. The functions, each from a real family:

| `fn` | computes | for |
|---|---|---|
| `sum` | the sum of the units in `over`, plus `add`, kept to the field's width | 8-bit checksums (Panasonic, Daikin, Mitsubishi, AUX, TCL with `add: 15`); with `"unit": "nibble"`, nibble checksums (Gree with `add: 10`, reading both of its frames; Daikin64) |
| `sum` with `negate` | `add` minus the sum | Fujitsu's `0xD0 - sum` |
| `xor` | the exclusive or of the units | xor checksums |
| `count_ones`, `count_zeros` | how many bits are set or clear, plus `add` | Samsung-style checks, often with `"then": ["invert"]` |
| `parity` | 1 when the set bits are odd (`"odd": true`, the default) or even | parity bits |
| `crc` | a CRC of `width` 8 or 16 with `poly`, `init`, `refin`, `refout`, `xorout` | remotes with a CRC |
| `invert`, `reverse`, `swap_nibbles`, `copy` | that transform of the bits at `of` (`{"frame", "at", "bits"}`) | payload/complement pairs (Mitsubishi Heavy, Midea/Coolix, ZHLT01), repeated fields |

`sum` and `xor` take `each` (steps applied to every unit before it is added: `reverse`, `invert`, `swap_nibbles`, for remotes that sum bit-reversed bytes) and `then` (steps applied to the result). `over` is a list of segments: `{"frame", "bytes": [first, last]}`, `{"frame", "nibbles": [[byte, "low" | "high"], ...]}` or `{"frame", "bits": [first_at, last_at]}`. Ranges are inclusive and `frame` defaults to the field's own; `unit` is `byte` (the default for sums), `nibble` or `bit` (the default for counts).

**Power off.** `off` names the state the power-off code is built from (with `power` off); a setting it leaves out takes its first value. A remote with no power bit gives `off_pronto`, a complete Pronto code, instead.

**Checked whole when it is read.** A layout either builds every state its axes declare or the file is refused, with a field-path reason:
- Two fields may not share a bit.
- Every value an encoding can produce must fit its field.
- A `map` must name every value of its axis or give an `else`.
- A function may not read its own bits, or a function listed after it.
- A function may not read a copied frame; it reads the frame that frame copies.
- Every declared `fan`, `swing` and `preset` must be encoded by some field.
- The off code, and one code per mode, are checked as Pronto. Every code a layout builds has the same pulses in the same places, only each bit's space differing between the same two lengths, so one valid code means they all are.

**Witnesses** are captured presses of the real remote, each with its state. The file is refused unless the layout rebuilds each one **pulse for pulse**: the same number of mark/space pairs, and each captured pulse nearer the built one than any other length the code uses and within a factor of two of it. The refusal names the frame and the `byte.bit` that differ. A witness shows only its own state was right, so a layout with few witnesses is a claim about the states nobody pressed.

**Built, not stored.** Every reader sees ordinary cells, but they are built as they are asked for, and a small cache keeps recent ones:
- The paths that run on every send or every load read the layout itself: the climate entity's lookup, its modes' capabilities, the fitting checklist, the closet summary, the comb and the hash.
- The comb checks the checklist's sampled states, not every state. A layout cannot have a missing temperature or a stray value, so the lattice checks do not apply.
- A device made from a code layout stores the layout too, in `hair-matrix/2`, and builds each code as it sends it. A HAIR that predates the code layout refuses that device file, so rolling HAIR back leaves the unit unable to send until HAIR is updated.

**Written back while it still describes the block.** A code-layout wig is written as its layout, stamped `/6`. Once any lattice of it is replaced (a thinning, say), it is written as cells again, stamped as those cells need.

**Hashed as the layout.** The canonical cells form of a code-layout block is `{"code_layout": ..., "unit": ...}`: the layout without its `witnesses`, keys sorted, separators compact. Adding a captured press therefore does not fork a wig's fittings, while any change to how a code is built does. It shares no key with the cells form, so a layout wig and a written-out lattice never hash alike.

- `code_layout` cannot sit beside `cells`, `extras`, `off`, `on`, `min_temp`, `max_temp`, `precision`, `modes`, `fan_modes` or `swing_modes`: it gives all of them. `unit` may accompany it.
- **The version is a floor for this key**: a code layout in a file stamped below `hair-wig/6` is refused with a message naming the version it needs.
- Limits: 8 frames of up to 1,024 bits, 256 fields, 64 values per setting, 256 temperature steps, 64 witnesses. There is no limit on the number of states.
- Not yet: a code-layout device is not heard by the receive listener, so pressing the physical remote does not update its climate entity.

## Radio signals (hair-wig/5)

A flat signal may carry a radio code in place of `pronto`. Pronto has no form for a radio carrier, so the code has its own object:

```json
{
    "alias": "Fan low",
    "rf": {
        "frequency_hz": 433920000,
        "modulation": "ook",
        "frame": [350, -1050, 1050, -350, 350, -1050],
        "frame_gap_us": 10850
    },
    "send_count": 5,
    "ditto_count": 0,
    "bypass_protocol": false
}
```

- **`frequency_hz`** (required): the carrier in Hz, an integer from 1 MHz to 10 GHz.
- **`frame`** (required): one frame of the code in signed microseconds, marks positive and spaces negative, starting on a mark and alternating. The frame ends on its last mark: the gap before the next repeat is not part of it.
- **`modulation`** (optional, default `"ook"`): the only value this release sends. Any other value is refused with the value named.
- **`frame_gap_us`** (optional, positive integer or `null`): the space between repeats, when the author measured one. When it is absent, HAIR uses the chip family's sync gap if the frame reads as a known fixed-code family, and assumes one otherwise.

A signal carries `pronto` or `rf`, never both. A radio signal writes `ditto_count: 0` and `bypass_protocol: false` (a radio frame has no encoder), and any other value is refused. `send_count` and `send_spacing_ms` mean what they mean on any signal. Radio codes appear only in `signals`, never in a climate block.

**The version follows the content.** A file is `hair-wig/5` only when it holds at least one radio signal; every infrared wig writes exactly what it wrote before. A reader that knows only up to 4 refuses a v5 file with a version message instead of reporting `pronto` missing, and a file carrying `rf` under a stamp below 5 is refused too, the same floor `extras` has.

In the canonical signals form a radio signal carries `alias`, `ditto_count`, `bypass_protocol`, and `rf` as an object of exactly `band`, `frame`, and `modulation` (keys sorted, `band` as in the row digest below). The exact frequency and the gap are out, for the reasons given there.

The band rule is in Row digests below. It is part of the format: two radio signals with the same band, modulation and frame are the same row.

## Canonical signals form

A canonical form for the `signals` array, so every install computes identical hashes. As of 0.9.5 a flat wig's claims bind per-row digests instead (see Row digests below) and nothing in HAIR writes a wig-level signals hash any more, but the form stays specified: it is what tools built against the superseded majors computed, and dropping the definition would leave those files undecipherable.

The rule that decides what belongs here: **the hash covers what the fitting proves.** A fitting's signature certifies that this content drove the device when a named person pressed the buttons, so it covers exactly the waveform that left the blaster -- the bytes, the repeat frames appended to them, and whether the encoder was bypassed -- and nothing else. Delivery decisions such as how many times to press live outside it.

The form is a portability contract. Any tool that computes or verifies one must reproduce it byte-for-byte:

- A JSON array of objects, in the wig's signal order.
- Each object carries exactly **four** keys -- `alias`, `pronto`, `ditto_count`, `bypass_protocol` -- every field, every signal, every time. No conditional rules, no omissions. `send_count` does not appear. Unknown keys are excluded.
- Keys sorted alphabetically, compact separators (no whitespace).
- `pronto` whitespace-normalized (single spaces between 4-digit words) and lowercased.

The hash form is `sha256:<hex digest>` over the UTF-8 encoding of that string. Nothing requires a writer to compute it; it is documented so files and tools written today stay compatible with what comes next.

## Canonical cells form

Matrix fittings bind to the matrix, so the format defines a canonical form for the climate block, with the same posture as the signals form:

- A JSON object carrying exactly `unit`, `off`, `on`, and `cells`, plus `extras` when and only when the matrix carries at least one extra lattice.
- `cells` is an array of objects in the wig's cell order; each object carries exactly `mode`, `fan`, `swing`, `temp`, and `pronto`, with absent dimensions as explicit `null`. Unknown keys are excluded. `send_count` left this object in the same break that removed it from signals, for the same reason: the dimension checklist never transmitted it. Cells carry no `ditto_count` at all, because dittos are an NEC-family frame construct and an air-conditioner state blob is one long frame.
- Every Pronto (`off`, `on`, each cell) whitespace-normalized to single spaces and lowercased; an absent `on` is `null`.
- Keys sorted alphabetically, compact separators (no whitespace).
- `extras`, when present, is the array in wig order; each entry carries exactly `axis`, `key`, and `cells`, and its cells are canonicalized one for one by the rule above. Because the key is omitted entirely for a matrix with no extras, every wig written before `hair-wig/4` canonicalizes to the byte string it always did and keeps its existing hash.
- `unit` participates on purpose: the same numbers on a different scale are different states, so a 22 C lattice and a 22 F lattice can never share a fitting ledger.

The hash form is again `sha256:<hex digest>` over the UTF-8 encoding. Which hash a fitting binds to follows the wig's type: signal wigs use the canonical signals hash, matrix wigs use the canonical cells hash. The flat extras riding alongside a matrix are outside the cells hash -- renaming an extra never invalidates a matrix fitting, and changing any cell always does.

## Row digests

Added in HAIR 0.9.5, and the foundation everything below stands on. A **row digest** identifies one row by its transmit recipe:

```
sha256(normalized_pronto + "|d<ditto_count>" + "|b<0|1>")   truncated to 16 hex characters
```

Exact layout, so any external verifier reproduces it byte for byte: the normalized Pronto, then `|d` and the integer ditto count, then `|b1` when the encoder is bypassed or `|b0` when it is not. `normalized_pronto` is the same normalization the canonical forms use, single spaces between 4-digit words and lowercased.

**`alias` is out, and must never be added.** Names are metadata, renames are free, and a claim has to survive one.

**`send_count` is out, and must never be added.** How many times to press depends on the room rather than the device, so two people proving the same codes at three sends and at five are proving the same thing.

What is in is exactly what changes the waveform: the bytes, the repeat frames appended to them, and whether the encoder is bypassed. That is the set a claim needs to bind, because it is the set that decides what leaves the emitter.

A **radio row** (hair-wig/5) has its own layout:

```
sha256("rf|" + band + "|" + modulation + "|" + frame + "|d0|b0")   truncated to 16 hex characters
```

`band` is the carrier written in MHz with one decimal, after two steps. First, a carrier within 150 kHz (150000 Hz, inclusive) of one of the bands radio remotes use is moved to that band: 303.875, 310, 315, 318, 350, 390, 418, 433.42, 433.92, 868.35 or 915 MHz. No carrier is within 150 kHz of two of them; if the list ever grows, its entries must stay more than 300 kHz apart. Then the result is rounded half up to the nearest 100 kHz, in integer Hz `(hz + 50000) // 100000`, and written as tenths of a MHz. So `433920000` and `433840000` both give `433.9`, `433420000` gives `433.4`, `315000000` gives `315.0`, and `400050000` gives `400.1`. A reader must reproduce this exactly. HAIR's panel shows the band after the first step: `433840000` shows as 433.92 MHz. `frame` is the frame's values as decimal integers joined by commas, with no spaces. The band is in and the exact frequency is out: correcting a carrier from an assumed 433.92 MHz to a measured 433.84 MHz keeps every claim on the row, while moving it from 315 MHz to 433.92 MHz does not. The frame gap is out, as `send_spacing_ms` is: it is how the code is delivered, not what it is.

## Claims

Added in HAIR 0.9.5, replacing the whole-file fittings of 0.8.0. A **claims bundle** is one person's signed set of per-row claims, made in one sitting about one wig. Bundles live in the same optional top-level `fittings` array, and readers that do not know the key carry it through unchanged under the unknown-keys rule.

```json
"fittings": [
    {
        "wig_id": "0d0f2e6c-...",
        "handle": "dab",
        "github": "DAB-LABS",
        "date": "2026-08-03",
        "note": "Tested on the 2019 model",
        "rows": [
            {"alias_at_claim": "Power On", "digest": "9f2c1a4b7e05d318", "verdict": "worked"},
            {"alias_at_claim": "Sleep", "digest": "40b7de91c2a6f085", "verdict": "not_on_device"}
        ],
        "key": "<base64 ed25519 public key>",
        "sig": "<base64 ed25519 signature>"
    }
]
```

The load-bearing rules:

- **A claim binds a row's recipe, not the file.** Each entry in `rows` carries a `digest` and a `verdict`. Editing one row leaves every other row's claim intact, which is the whole reason the model changed: a whole-file hash says "these bytes, all of them" and carries no information about which rows anybody proved.
- `verdict` is `worked`, `not_on_device`, or `wont_work`. The last two are **exclusions rather than failures**: a row the fitter's hardware does not have, and a row they could not make work. A row with no claim at all was simply not tested.
- `alias_at_claim` is the row's name when it was claimed. **Display context only** -- it is not in the digest, so a later rename cannot invalidate the claim, and it is what lets HAIR say "the wig calls this On, you called it Power" instead of silently orphaning a row.
- A claim whose digest matches no row in the file is shown as **orphaned** rather than dropped. Somebody really did prove that recipe; it just is not the recipe on the file any more, and hiding that would let a ledger read as coverage it does not have.
- **THERE IS NO WIG-LEVEL CONTENT HASH ON A FLAT WIG.** Row digests are the whole binding, and adding a file hash back would re-import the problem they exist to solve. A bundle carrying `content_hash` is a pre-0.9.5 fitting by definition, and that shape is the discriminator: the format stamp describes what a reader needs, not what is in the block, and the two demonstrably drift.
- **A matrix bundle pins its lattice with `cells_hash`,** never `content_hash`. A dimension checklist samples a lattice, so the claim is about the set and not only the rows walked; if the lattice moved, the sample no longer describes it. This is also why the two names never overlap, so the legacy test stays a single check.
- `key` and `sig` are optional. When present, `sig` is an ed25519 signature over the bundle minus `sig` (with `key` included), serialized with sorted keys, compact separators, UTF-8. A bad signature discredits the **attribution**, never the data: the claims are still on the file and still legible, and what is in doubt is whether this person made them.
- Claims are social proof, not cryptographic identity. The handle is what the fitter typed, the GitHub handle is checkable by asking that person, and the signature proves the record is unaltered and that bundles sharing a key came from one install.

### Perfect fit and coverage are derived, never stored

Nothing in the file records "this wig is proven". A bundle is **complete** when its claims cover every row of the wig: for a flat wig, every row digest; for a matrix wig, every checklist row carrying `worked`. Completeness is computed from the claims and the file in front of you, so it cannot go stale and cannot be asserted by a file that has since changed.

There are two names, and only the second one is earned:

| Name | What it means |
|---|---|
| a wig | Anything else: no attestation at all, or a fitting that covers some of the rows. Somebody built it and shared it; nobody has finished proving it yet. |
| a Perfect Fit | **One person's** claims cover every row, in one fitting. |

Two fittings never add up. If somebody proved half the wig before you, your checklist still starts empty and you prove every row yourself, or it is not your Perfect Fit. The union across everybody is counted and reported ("7 of 12 rows proved between everyone") because it is true and worth knowing, and it never turns into a tick.

**A Perfect Fit carries its name in the download filename.** A wig downloads as `<stem>.wig.json`, and a Perfect Fit as `<stem>-perfect-fit.wig.json` -- hyphenated into the stem, never dotted, because a dot there fails the shop's filename rule. The name is presentation only: the file contents are identical either way, an importing install never reads the name, and renaming the file changes nothing.

**Green is keyed to one person's complete coverage.** Union coverage across fitters never inflates it: three people who each proved a different third have not, between them, produced anybody who can say the whole wig works on their hardware. That union is real and worth knowing, and it is tooltip material rather than a colour.

### Pre-0.9.5 fittings

Old whole-file fittings are **dropped on import**, with a notice saying how many went. They cannot be converted: a `content_hash` records that some bytes were proved, not which rows, so there is no honest way to turn one into per-row claims. Re-fitting takes a few minutes; a fabricated claim lasts forever.

## Retired conventions

HAIR 0.9.1 wrote three bookkeeping conventions into `extra` maps during fitting-session repairs: a `provenance` marker recording where a replaced code came from, a `replaced_from` record keeping the code a row used to hold, and a `carry` map seeding the next fitting session's verdicts. All three served the whole-file attestation model and were retired with it in 0.9.5 -- nothing writes them any more, and nothing reads them.

A file written by 0.9.1 may still carry them. They were always outside every canonical form, so they cannot move a wig's identity; a reader treats them like any other unknown `extra` data and passes them through unchanged.

## The comb receipt

Added in HAIR 0.9.1. **Combing** checks that a wig's codes agree with each other: frame-shape uniformity, partial row collapse, gaps in a captured temperature run, coordinate uniqueness, duplicate-label groups, and, from receipt version 2, whether a code's own repeat frames agree with each other. It runs at import on every wig and on demand from the closet, and it **never changes a code** -- it reports.

Those checks are all **protocol-blind**: they compare codes to their neighbours without reading a single byte of what a code says. A second tier, added alongside them, reads the payload against a **field map** and compares it to what the cell's own coordinates claim -- the check that catches a lattice whose 24-degree cell sends 25. It is strictly additive: it files its own two check classes, it declines loudly wherever it cannot read, and a wig no map covers combs exactly as it did before.

The result is stored on `wig.extra["comb"]`, an optional extra-key convention **outside every canonical hash**, so recording a result can never move a wig's identity or invalidate a fitting:

```json
"comb": {
    "version": 2,
    "date": "2026-07-31",
    "suspects": 48,
    "counts": {"duplicated-neighbour": 1, "malformed": 34, "stray-burst": 13},
    "findings": [
        {"check": "malformed", "keys": ["heat/low/19"], "message": "comb.frame_short",
         "params": {"frame": "0", "timings": "2"}}
    ],
    "coverage": {
        "codes": 1157,
        "checked": 1157,
        "checks": {
            "frame-shape": {"checked": 1157, "declined": {}},
            "duplicated-neighbour": {"checked": 1156, "declined": {}},
            "frame-disagreement": {"checked": 0, "declined": {"too-few-frames": 1157}},
            "field-mismatch": {"checked": 1156, "declined": {"no-coordinate": 1}},
            "frame-integrity": {"checked": 1157, "declined": {}}
        },
        "protocol": {"id": "ZHLT01", "codes": 1157, "readable": 1157, "declined": {}},
        "fields": {
            "power": {"checked": 1157, "declined": {}},
            "temperature": {"checked": 816,
                            "declined": {"mode-temp-frozen": 340, "no-coordinate": 1}},
            "mode": {"checked": 0, "declined": {"field-provisional": 1156,
                                                "no-coordinate": 1}}
        }
    }
}
```

- `suspects` counts findings a human should look at. **Advisories are not suspects**: a flat file legitimately puts one code under two names on a toggle remote, so `duplicate-labels` is reported and never counted.
- `message` is a localization key and `params` its substitutions. Findings never carry prebaked English, so a diagnosis renders in the reader's language.
- `findings` is capped at 200 entries with a `truncated` count of the remainder; `counts` and `suspects` always describe the full result.
- **An absent `comb` key means nobody has combed the wig**, which is deliberately not the same as clean. A wig that was combed and came back empty carries a receipt with `suspects: 0`.
- `coverage` (receipt version 2) records **what the comb looked at and what it declined to look at**, per check id: `checked` counts the codes a check judged, and `declined` tallies the ones it could not, by reason. `codes` is every code in the wig and the top-level `checked` is how many of them at least one check judged. Reasons are stable identifiers, localized for display: `pinned-to-raw`, `unparseable`, `single-frame`, `separator-unclear`, `too-few-frames`, `too-few-codes`, `no-lattice`, `row-too-short`, `no-temperature`.
- `single-frame` and `separator-unclear` are both "nothing was compared", and the difference between them is worth keeping. `single-frame` means no repeat boundary was found in the timings. `separator-unclear` means something in the code was shaped like one and could not be trusted as one -- a space long enough to be a boundary that is too common to be anything but data, or a split whose pieces turned out to be fragments rather than repeats. Some families make that ambiguity unavoidable: Mitsubishi Heavy writes a one-bit as roughly 3600 us and separates two presses by roughly 7600 us, so depending on how many one-bits a code carries, either the bits look like boundaries or the boundary looks like a bit. Neither is reported as checked.
- `protocol` and `fields` are the **field tier's** half of coverage, written whenever that tier ran. `protocol` names the map that identified the codes (`id: null` when none did), how many codes there were, and how many of them the map could actually read; `fields` reports, per field the map declares, how many codes the sweep compared and what it declined. Both are absent from a receipt written before the tier existed, which is the same honest absence a version 1 receipt has for `coverage` itself.
- **A family has to carry the wig.** Identification is a vote across all of a wig's codes, not a first match: the winning map must be claimed by at least a quarter of them, and by at least two. At a few hundred bits a lone coincidence is close to inevitable, and one accidental match naming the family for a whole remote is how a reader ends up with findings about a protocol nobody mapped. A candidate that appears and does not clear the bar is recorded in `protocol.rejected` as `{map id: codes}` rather than dropped, because a near miss is worth a reader's attention.
- **`id: null` is the loud case, not the quiet one.** A wig no map covers passes every protocol-blind check and has not one byte of its payload read, so its structural `checked` is a full count of a much narrower question. The closet draws that state differently from clean, and the report says it in words: *no field map covers this protocol: 0 of N codes had their contents checked*.
- Field-tier decline reasons are stable identifiers alongside the structural ones: `protocol-unmapped`, `unreadable-frame`, `field-provisional`, `no-coordinate`, `not-applicable`, `mode-temp-invariant`, `mode-temp-frozen`, `mode-fan-forced`, `unknown-label`, `out-of-domain`, `field-absent`, `rule-unevaluable`, `no-labels`.
- **`unreadable-frame` is never a skip and never a guess.** A map carries the timing alphabet its family uses, and a pulse that falls outside every window it declares means the frame was not understood -- so identification fails and the code lands in coverage. Nothing downstream is inferred from a frame that could not be split, because a wrong split reads as a wrong byte, and a wrong byte reads as a finding about a file that was fine.
- **`field-provisional` is the confidence gate.** A field map records how sure each field and each integrity rule is, derived across a whole family of files; only fields marked ratified join the sweep. A provisional field is real information and it is not evidence: ZHLT01's own family disagrees about two of its mode values, so sweeping mode on a wig that follows the minority reading would file a thousand findings that say nothing about that wig.
- **`mode-temp-frozen` is decided per wig, not per map.** Some families hold one setpoint in dry or fan-only and carry a real one in others, and the map says exactly that (`file_dependent`) rather than picking. Whether a given wig's column moves is then read off that wig's own cells. Skipping a column that moves would miss a shifted setpoint; checking one that does not would invent thirty findings about a mode that never had a temperature.
- **`frame-integrity` needs no labels.** Where a flat wig's codes identify under a map, the map's checksum and complement rules run on them too and report in coverage; only the field-versus-label comparison needs a lattice, and on a flat wig it declines with `no-labels`.
- **Coverage is why a clean receipt is readable at all.** A check that quietly says nothing about a code it could not read is indistinguishable from a check that read it and approved, and the second claim is much stronger than the first. A reader that shows `suspects: 0` without showing coverage is overstating the receipt.
- **A version 1 receipt has no `coverage` key and that absence is the honest answer**, not an empty one: a receipt written before coverage existed cannot say what it did not check. Version 1 receipts still parse and still display; combing again writes a version 2 receipt in place.
- A receipt describes the codes as they were when it was written. A REPLACE changes codes without touching the receipt, so a stale receipt is expected and combing again is what refreshes it.

## Repairs and attestations

Added in HAIR 0.14.0. When a person fixes a comb finding on a device made from a wig, HAIR writes the result back to the closet as a **repaired successor** of the source wig rather than editing the source. The first repair on an adopted device mints beside the contributor's original and leaves it standing; every repair after that supersedes the version before it (through the ordinary `supersedes` list), so the closet settles at two files: theirs, and the repaired one. The successor carries `"hair_repair_successor": true` in its top-level `extra`, and that stamp is the only thing the write-through will ever replace: a file without it is somebody's own and is never overwritten. It also inherits the source wig's `brand`, `model`, `notes` and `identifiers`, which live on the wig and not on the device; anything the device does hold a value for, such as `kind` from its type, stands.

Three records ride along, all in `extra` maps and all **outside every canonical hash**, so a repaired wig's identity is decided by its bytes and nothing else.

**The repair record** sits on the repaired matrix cell under `hair_repair`. Flat signals do not carry it: their canonical form is exactly five fields, so a flat repair's record lives on the device alone, and the fresh bytes plus the re-comb are the evidence that travels.

```json
"hair_repair": {
    "origin": "fix",
    "source": "donor",
    "applied": "2026-08-30T21:14:02+00:00",
    "tested": true,
    "sends_fired": 3,
    "tier": "air-tested",
    "prior": {"pronto": "0000 006D ...", "digest": "..."},
    "finding": {"key": "cool/low/24", "classes": ["field-mismatch"]},
    "map": {"id": "MITSUBISHI144", "version": "3f9a1c0e5b7d2a48"}
}
```

- `source` is where the bytes came from: `donor` (a cell already in the file that reads as the needed value), `synthesized` (built under a ratified field rule from a witnessed capture, and pre-read back before it was offered), `capture` (a press from the real remote), or `paste`.
- `prior` is the one-step undo: the bytes and digest the cell held before this repair. It is not a history, so reverting twice is not a thing.
- `tested` is **recorded, never verified**. HAIR cannot see an air conditioner respond; `sends_fired` is how many times the surface actually fired the code, and `tier` derives from it: `air-tested` when at least one send went out, `accepted` otherwise.
- `reading_disagreed`, when present, records that the field reader still disagreed with the label and a person chose Use It Anyway. `user_attested` is always there; what the bytes read as, what the cell claims, and which fields differ each appear only when the reader had something to say about them, so a press it could not read at all leaves the attestation alone. Repeated same-family disagreements are how a field map gets re-ratified, and they can only accumulate if they are written down.

**Attestations** are a person's answer to a finding that changes no bytes: looked at it, it works, keep it. They come from Use It Anyway and from Keep Both, and they live inside the comb receipt as `attested`, beside the findings they answer:

```json
"attested": [
    {"key": "cool/low/24|<digest>|3f9a1c0e5b7d2a48", "target": "cool/low/24", "kind": "cell",
     "digest": "...", "classes": ["field-mismatch"], "tested": true,
     "attested": "2026-08-30T21:20:11+00:00",
     "map": {"id": "MITSUBISHI144", "version": "3f9a1c0e5b7d2a48"}}
]
```

- `key` is what the attestation is **about**, expressed so it can expire itself: the target, the payload digest, and the field-map version (a content digest of the map document, so an edited map is a new version whether or not anybody remembered to bump a number). Change the bytes or change the map and the key stops matching, so the finding comes back on its own. A flat wig's row matches on digest and map version alone, so a rename does not lose the answer.
- **Attesting never silences the comb.** The receipt still carries the finding; the attestation sits next to it. The comb doubts bytes, a person vouches for hardware, and a row can honestly carry both. A reader that shows findings should show the answers beside them.
- A version 2 receipt without an `attested` key simply has no answers recorded.

### Thinning

Added after HAIR 0.16.0, not yet released. A person can tell HAIR which states their unit really has, from the STATE MATRIX card, and HAIR removes the rest: values on an axis, whole modes, whole extra lattices, and the separate `on` code. `off` can never be removed. The thinned device writes through to the closet exactly as a repair does, as a successor carrying `hair_repair_successor`, so the original wig stays where it was and re-adopting it is the undo. Nothing is added: every kept value is one the mode already carried, and a mode that had no temperature axis is never given one. One surviving temperature is still an axis, so its cells keep `temp: 25` rather than dropping to no temperature.

The record rides the climate block as `hair_thinning`, a list with one entry per save, newest last, **outside every canonical hash** like the other records here. It carries counts and kept values, never a Pronto:

```json
"hair_thinning": [
    {"at": "2026-09-21T23:40:44+00:00", "tier": "accepted",
     "removed_cells": 322, "kept_cells": 834, "on_removed": false,
     "lattices_removed": [],
     "modes_removed": [],
     "narrowed": [
        {"axis": null, "key": null, "mode": "heat_cool",
         "fans": ["auto", "low", "medium", "high"],
         "swings": ["off", "vertical", "horizontal", "both"],
         "temps": [25], "cells": 256}],
     "portholes_removed": []}
]
```

- `axis` and `key` are both null for the main lattice and name the extra otherwise.
- `cells` is the number of cells each entry removed, so the three lists add up to `removed_cells`. `narrowed` records the values that were **kept** on each axis, null for an axis the mode does not have.
- `portholes_removed` lists any command rows that were views of a removed cell, by command id and cell key. They go with their cells; commands that are not views of a cell are never touched.
- The cells a thin removes change `cells_hash`, so every fitting on the source reads as no longer current against the thinned lattice, and the successor carries none until somebody fits it.
- A comb porthole whose cell survives is not written into the successor as a flat signal: it is a view of a cell the lattice already carries, and the wig would otherwise hold that code twice. Only commands with no `matrix_cell` are signals.

## Superseded versions

<details>
<summary><code>hair-wig/1</code> and <code>hair-wig/2</code> -- superseded; click for the history and the compatibility rules</summary>

<br>

`hair-wig/1` (HAIR 0.7.0) was the original: a plain list of button signals, a wig-level canonical signals hash, and `bypass_protocol` emitted only when true. `hair-wig/2` (HAIR 0.8.8) added the optional `climate` block for state-matrix devices; exporters wrote v2 only when a matrix was present. `hair-wig/3` (HAIR 0.9.5) is the current major and marks the one canonical break: `ditto_count` entered the signal hash, `bypass_protocol` became always-explicit, `send_count` left the hash entirely, and per-row claims replaced whole-file fittings. Since then HAIR writes v3 for every wig whose climate block carries no `extras`, and `hair-wig/4` for the ones that do. v4 changed nothing else, and it is documented with the climate block above rather than here, because it is current rather than superseded.

Compatibility rules for old files:

- HAIR still reads `hair-wig/1` and `hair-wig/2` files, and re-saving one through HAIR (Save to Closet) upgrades it to v3. That is the migration path; nothing else is needed.
- New files must be v3. Tools should not emit the superseded majors, and the WigShop accepts v3 or better only.
- Pre-0.9.5 whole-file fittings on old files are dropped on import with a notice (see Pre-0.9.5 fittings above); the codes themselves import fine.
- Download filenames from pre-0.9.8 installs may end `.fitted.wig.json`; the name is presentation only and such files parse normally.

</details>

## For adapter authors

Convert inbound only: read your source format, emit a wig. Wigs are HAIR's single canonical format, and nothing round-trips out except the wig itself. Do not bundle or redistribute another project's code database; convert files the user already holds.
