# Radio map schema 0.3

One YAML file per family, `rf_maps/<family>.yaml`. Unknown keys are
refused. Codes may be written in hex (`0x80`).

0.2 added the keys of a map read by the generic reader. 0.3 lets a
fixed code have an identity, and lets a map claim some frames of a code
reader as its own (`on_bits`, `specific_to`). Each version only added:
a map written against an older one reads exactly as it did, and may
keep its number.

```yaml
schema_version: "0.3"
family: <key>              # lower case, digits, underscores; the file's name
name: <label word>         # what the row's chip says
aliases: [<clone names>]   # shown in the chip's tooltip; optional
shown: <bool>              # false: read and counted, but no label yet
evidence: <text>           # the sources; required and never empty
radio:                     # optional facts
  frequency_hz: <int>
  modulation: ook | fsk
reader: <reader name>      # one of rf_registry.CODE_READERS, or generic
```

## A fixed code

```yaml
gap_units: <int>           # the gap before the next word, in the unit
                           # the reader measures on the frame; optional
```

A row whose capture held no gap stores this one, so a send repeats the
word the way the chip does. A family whose sources give no gap leaves
the key out.

## An identity

A family with `identity` files a press by what it says: one Sniffer
card per remote and one row per button, whichever receiver heard it. A
family with `rolling` beside it is a rolling code, and a captured press
of it is never sent. A fixed code may have an identity too (it needs
`on_bits` or the generic reader to give it fields) and is sent, clipped
and saved like any fixed code. Nothing filed before a family gained an
identity moves: a row is found by its own frame first.

```yaml
identity:
  layouts:                 # tried in turn; the first whose fields the
    - remote: [<field>]    # reader gave is used. One or two fields make
      button: <field>      # the remote; the button is optional.
  card: <field>            # the field that keys the Sniffer card, where
                           # it is not the whole remote; optional
rolling:
  counter:                 # a counter HAIR can read; a remote can be
                           # synced only in a family that has one
    bits: <int>
    step: <int>            # the most one press moves it
    scope: remote | channel   # what keeps one counter
    ahead: <int>           # presses ahead that still fire; default 1,024
    unsynced_check: <bool> # judge a remote that is not synced, in
                           # memory; default true
  # or, for a family whose counter is encrypted (it can't be synced):
  recent_words: <int>      # how many recent words are remembered
```

`rolling` is only for a rolling code, and holds exactly one of
`counter` and `recent_words`. `gap_units` is only for a fixed code. The
counter's window (`ahead` times `step`) must be under half its range.
The field names are the reader's own (`rf_family.py`).

## Row names

```yaml
names:
  channel:                 # optional; needs a two-field remote, whose
    values: {<code>: <name key or null>}   # second field is the channel
    number: {offset: <int>, at_least: <int>}
  button:
    values: {<code>: <name key>}
```

Each part turns a field's code into words. A code in `values` gets that
word (`null`: nothing to say, and the part is left out of the name).
Any other code is a number when `number` is given (the code plus
`offset` for codes of `at_least` or more, the code itself below that),
else its hex: "Channel 2", "Button 5A". The name keys are
`rf_registry.NAME_WORDS`.

## A remote built on a chip another map names

```yaml
reader: <a code reader that gives a frame's bits>   # rf_registry.BIT_READERS
specific_to: [<family>, ...]   # their labels stand down for a frame
                               # this map takes
on_bits:
  count: <int>             # the bits a frame has
  unit_us: [<int>, <int>]  # the reader's unit a frame may have; optional
  invert: <bool>           # this map writes a 1 where the reader
                           # writes a 0; default false
  within_hz: <int>         # a frame is this family's only when it was
                           # heard this close to radio.frequency_hz;
                           # optional
  fixed: {<bit>: 0 | 1}    # bits that are always the same; optional
  fields:
    <field>:
      bits: [<bit>, ...]   # first bit sent first
      one_hot: <bool>      # exactly one of them is set; default false
```

A frame is this family's when it has `count` bits, its unit is in the
band, every `fixed` bit holds and every `one_hot` field has exactly one
bit set, and, when the map gives `within_hz`, it was heard within that
many hertz of the map's `radio.frequency_hz` (which the map must then
give; a frame heard on a frequency HAIR does not know is not the
family's). Its fields are then read as hex. The families in `specific_to`
must be read by the same reader: a map that names a remote wins over a
map that names its chip, and only for the frames it takes. Every other
frame of the chip is labelled as before. `uc7078t.yaml` is the example.

## A frame the generic reader reads

A map with `reader: generic` has no code of its own: it describes its
frame, and `rf_generic.py` reads it, and builds it for the map's own
tests. A map read by a code reader has none of these keys.

```yaml
symbols:
  coding: manchester       # a high half then a low half is a 1
  half_us: [<int>, <int>]  # the half-symbol a frame may have
  unit_us: <int>           # the unit a read reports; default: the
                           # half-symbol measured on the frame
lead_in:                   # optional
  after_last_run_over_us: <int>   # the bits start after the last run
                                  # longer than this
  on_a_mark: <bool>        # the bits must then start on a mark;
                           # default false
frame:
  bits: <int>              # whole bytes, the first bit sent first
  start_bits: "<0s and 1s>"   # bits in front that are always the same;
                              # optional
  align: [drop_half, as_is, lost_zero]   # tried in turn
unmix:                     # optional: bytes sent xored with another
  xor_with_byte: <byte>    # byte of the same frame
  bytes: [<byte>, ...]
check:
  kind: sum | crc8         # sum: the low byte of the sum of `over`,
                           # plus `add`. crc8: start 0, no reflection.
  over: [<byte>, ...]      # the bytes as unmixed
  add: <int>               # sum only; default 0
  poly: <int>              # crc8 only; default 0x07
  equals_byte: <byte>
  also_equal: [<byte>, ...]   # copies of the check byte; optional
fields:                    # in the order a row's details show them
  <field>:
    bytes: [<byte>, ...]   # first byte most significant
    shown: <bool>          # false: read and built, not on the label;
                           # default true
counter:                   # a rolling family's counter: never a field,
  bytes: [<byte>, ...]     # never shown
  xor_fields: [<field>, ...]   # fields it is sent xored with; optional
vectors:                   # made-up frames
  - {fields: {<field>: "<hex>", ...}, counter: <int>}
```

`align` says how a receiver may hand the frame over. `drop_half`: a
start half in front of the bits. `as_is`: the bits alone. `lost_zero`:
a first 0 whose low half was lost in the silence before the frame. A
frame one half short gets its last half back, and only a frame whose
check holds is read.

A rolling family's `identity` names shown fields from `fields`, and its
`counter` bytes are the size `rolling.counter` gives. The byte the
others are mixed with is never mixed itself, and a counter is folded
only with fields of its own size.

Two maps to read beside this: `mc64.yaml` (a start half, a sum) and
`wistar.yaml` (a start bit, bytes mixed with the frame's first byte, a
CRC with a copy, a folded counter, a field that is not shown).

`vectors` are the map's tests, and they are required reading for a new
family: `tests/test_rf_generic.py` builds each one, reads it back, and
holds that no other reader takes it. Use made-up values only.
