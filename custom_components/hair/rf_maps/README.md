# Radio maps

One YAML file per radio family. This folder is the only way a family
gets into HAIR: the label on a row, the gap a fixed code's next word
makes, how a rolling press is filed and named, and how its counter is
judged all come from the family's file. `rf_registry.py` loads and checks the folder; `SCHEMA.md`
describes every key.

## Adding a family

1. Write `<family>.yaml` here. The file name is the family's key.
2. Name the sources in `evidence`. A map without them is refused.
3. Name the `reader` that reads the family's waveform. There are two
   ways, and neither needs code for most families:
   - `reader: generic`, and describe the frame in the map (the coding,
     the lead-in, the bits, the check, the fields) with a few made-up
     `vectors`. The file is then the whole family. `mc64.yaml` and
     `wistar.yaml` are the examples. Manchester frames with a sum or a
     CRC-8 check are read today.
   - the name of a code reader in `rf_family.py`, for a family that
     shares a waveform with one already here (another 1:3 pulse-width
     chip, another HT12E clone). A remote built on such a chip says
     which of the chip's frames are its own with `on_bits`, and names
     the chip's families in `specific_to`; `uc7078t.yaml` is the
     example. Where other remotes send frames of the same shape on
     other bands, `within_hz` lets the map take a frame only when it
     was heard near the remote's own frequency.

   A waveform neither handles needs the generic reader taught first.
4. Say how a press is filed (`identity`) and how its rows are named
   (`names`) where the frame says which remote and which button; for a
   rolling family, also how its counter is judged (`rolling`).
5. Run the tests. `tests/test_rf_registry.py` checks every file in the
   folder and `tests/test_rf_generic.py` every generic map's vectors;
   no test file is written per family.

A file that does not load, or that the checker refuses, is logged and
skipped. It never stops the other families from loading.

## Rules that do not bend

- **Sources.** Facts only, from datasheets, published descriptions and
  measurements. No code, table or comment from a GPL project goes into
  a map or a reader; such a project may be named as a source of facts.
- **Made-up codes.** No remote number or capture from a real remote is
  written into a map, a test or a fixture.
- **Rolling codes.** HAIR never sends a rolling code it heard. No map
  holds a manufacturer key.
- **Names are keys.** A row's name is made of the keys in
  `rf_registry.NAME_WORDS`; the panel holds each in every language as
  `rfname.<key>`. A new word is added there and in every locale file.
