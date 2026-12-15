"""The generic radio reader: a family that is a map file and nothing else.

A map with ``reader: generic`` describes its frame (the coding, the
lead-in, the bits, the check, the fields) and ``rf_generic`` reads and
builds it. MC64 is the first: its reader in ``rf_family`` is gone, and
every test it had passes untouched. Every value here is made up.
"""
from __future__ import annotations

import random
from pathlib import Path

import pytest
import yaml

from custom_components.hair import rf_family, rf_generic, rf_registry
from custom_components.hair.identity import canonical_edges
from custom_components.hair.rf_registry import MapError, parse_map
from custom_components.hair.tests.test_rf_family_mc64 import _bytes, _frame

COMPONENT = Path(__file__).resolve().parents[1]
MAPS = COMPONENT / "rf_maps"


def _raw(family: str) -> dict:
    return yaml.safe_load((MAPS / f"{family}.yaml").read_text(encoding="utf-8"))


def _generic():
    return {k: m for k, m in rf_registry.families().items() if m.generic is not None}


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield


class TestMc64IsAFile:
    def test_its_map_names_the_generic_reader(self):
        assert rf_registry.family("mc64").reader == "generic"
        assert "mc64" not in rf_registry.CODE_READERS
        assert "mc64" not in rf_family.READERS

    def test_no_code_reads_it(self):
        source = (COMPONENT / "rf_family.py").read_text(encoding="utf-8")
        assert "def _mc64(" not in source
        assert "_MC64_" not in source

    def test_it_is_still_one_of_the_shapes(self):
        assert rf_family._mc64 in rf_family._SHAPES
        assert rf_family._mc64.__name__ == "_mc64"

    def test_it_reads_what_the_code_read(self):
        read = rf_family._mc64(tuple(_frame(_bytes(counter=0x0123))))
        (fit,) = read.fits
        assert read.unit_us == 650
        assert fit.key == "mc64"
        assert fit.fields == (("address", "3C7E19"), ("channel", "42"), ("button", "01"))
        assert fit.rolling == 0x0123


class TestWistarIsAFile:
    """The second family: a start bit, bytes mixed with the frame's own
    first byte, a CRC, and a counter folded with two fields."""

    SPEC = property(lambda self: rf_registry.family("wistar").generic)

    def test_its_map_names_the_generic_reader(self):
        assert rf_registry.family("wistar").reader == "generic"
        assert "wistar" not in rf_registry.CODE_READERS
        source = (COMPONENT / "rf_family.py").read_text(encoding="utf-8")
        assert "def _wistar(" not in source
        assert "rf_wistar." not in source  # nothing in the family reader calls it
        assert rf_family._wistar in rf_family._SHAPES

    def test_it_reads_what_the_code_read(self):
        from custom_components.hair.tests.test_rf_family_wistar import _frame as frame

        read = rf_family._wistar(tuple(frame(counter=0x31)))
        (fit,) = read.fits
        assert read.unit_us == 400
        # The mask is read, and is no field of the label.
        assert fit.fields == (("address", "2D91"), ("channel", "01"), ("button", "81"))
        assert fit.rolling == 0x31

    def test_the_two_readers_agree_on_every_frame(self):
        """``rf_wistar`` still reads a frame; it and the map must never
        disagree."""
        from custom_components.hair import rf_wistar

        rng = random.Random(11)
        for _ in range(3000):
            dialect = rng.choice(rf_wistar.DIALECTS)
            press = rf_wistar.own_press(
                dialect, rng.randrange(1, 0xFFFF),
                None if dialect == rf_wistar.ONE_CHANNEL else rng.randrange(1, 6),
                rng.choice((0x80, 0x40, 0x20, 0xA0)), rng.randrange(256),
            )
            timings = rf_wistar.frame_timings(rf_wistar.pack(press))
            if rng.random() < 0.3:
                # Damage one width: both must refuse, or both read.
                index = rng.randrange(len(timings))
                timings[index] = timings[index] * rng.choice((3, 5)) // 2
            # As the family reader called it: on the frame's edges.
            code = rf_wistar.read_frame(canonical_edges(list(timings)))
            mine = rf_generic.read(timings, self.SPEC)
            if code is None:
                assert mine is None
                continue
            assert dict(mine.fields) == {
                "address": f"{code.address:04X}", "channel": f"{code.channel:02X}",
                "button": f"{code.button:02X}", "mask": f"{code.mask:02X}",
            }
            assert mine.counter == code.counter

    def test_a_built_frame_is_the_hand_written_builders(self):
        from custom_components.hair import rf_wistar

        rng = random.Random(5)
        for _ in range(200):
            press = rf_wistar.Press(
                address=rng.randrange(1 << 16), mask=rng.randrange(256),
                button=rng.randrange(256), channel=rng.randrange(256),
                counter=rng.randrange(256),
            )
            built = rf_generic.build(self.SPEC, {
                "address": f"{press.address:04X}", "mask": f"{press.mask:02X}",
                "button": f"{press.button:02X}", "channel": f"{press.channel:02X}",
            }, press.counter)
            theirs = rf_wistar.frame_timings(rf_wistar.pack(press))
            if theirs[-1] < 0:
                theirs = theirs[:-1]  # a last low half is left to the silence
            assert built == theirs


class TestTheEngine:
    SPEC = property(lambda self: rf_registry.family("mc64").generic)

    def test_a_built_frame_reads_back(self):
        rng = random.Random(7)
        for _ in range(300):
            fields = {
                "address": f"{rng.randrange(1 << 24):06X}",
                "channel": f"{rng.randrange(256):02X}",
                "button": f"{rng.randrange(256):02X}",
            }
            counter = rng.randrange(1 << 16)
            frame = rf_generic.build(self.SPEC, fields, counter)
            read = rf_generic.read(frame, self.SPEC)
            assert dict(read.fields) == fields
            assert read.counter == counter

    def test_a_built_frame_is_the_bench_helpers_frame(self):
        # The same bytes, by the helper the MC64 tests have always used.
        fields = {"address": "3C7E19", "channel": "42", "button": "01"}
        built = rf_generic.build(self.SPEC, fields, 0x0123, half_us=650)
        assert built == _frame(_bytes(counter=0x0123), gap=None)

    def test_a_failed_check_is_no_read(self):
        frame = _frame(_bytes(good_check=False))
        assert rf_generic.read(frame, self.SPEC) is None

    def test_a_frame_outside_the_half_symbol_band_is_no_read(self):
        assert rf_generic.read(_frame(half=400.0), self.SPEC) is None
        assert rf_generic.read(_frame(half=900.0), self.SPEC) is None

    def test_it_never_raises(self):
        rng = random.Random(3)
        for frame in ([], [0] * 130, [1, -1] * 70, [650, -650] * 64):
            assert rf_generic.read(frame, self.SPEC) is None
        for _ in range(500):
            frame = [rng.choice((0, 1, rng.randint(0, 9000))) * (1 if i % 2 == 0 else -1)
                     for i in range(rng.randrange(1, 300))]
            rf_generic.read(frame, self.SPEC)

    def test_a_field_that_does_not_fit_is_refused(self):
        with pytest.raises(ValueError):
            rf_generic.build(self.SPEC, {"address": "3C7E19", "channel": "42"}, 1)
        with pytest.raises(ValueError):
            rf_generic.build(
                self.SPEC, {"address": "3C7E19FF", "channel": "42", "button": "01"}, 1
            )


class TestVectors:
    """Every generic map carries made-up frames: its own tests."""

    def test_every_generic_map_has_one(self):
        assert _generic()
        for key, found in _generic().items():
            assert found.generic.vectors, key

    def test_each_builds_and_reads_back_as_its_family(self):
        for key, found in _generic().items():
            for vector in found.generic.vectors:
                frame = rf_generic.build(found.generic, vector.fields, vector.counter)
                read = rf_generic.read(frame, found.generic)
                assert dict(read.fields) == vector.fields, key
                assert read.counter == vector.counter, key
                label = rf_family.family_of(frame, include_hidden=True)
                assert label is not None and label.family == key, key

    def test_no_other_reader_takes_a_maps_vectors(self):
        for key, found in _generic().items():
            for vector in found.generic.vectors:
                frame = tuple(rf_generic.build(found.generic, vector.fields, vector.counter))
                reads = rf_family._fitting_reads(frame)
                assert [fit.key for read in reads for fit in read.fits] == [key]


class TestTheRules:
    def test_a_generic_map_describes_its_frame(self):
        for missing in ("symbols", "frame", "check", "fields"):
            raw = _raw("mc64")
            del raw[missing]
            with pytest.raises(MapError, match=missing):
                parse_map(raw)

    def test_a_code_readers_map_does_not(self):
        raw = _raw("keeloq")
        raw["symbols"] = _raw("mc64")["symbols"]
        with pytest.raises(MapError, match="generic"):
            parse_map(raw)

    def test_a_byte_outside_the_frame_is_refused(self):
        raw = _raw("mc64")
        raw["fields"]["address"]["bytes"] = [0, 5, 8]
        with pytest.raises(MapError, match="byte"):
            parse_map(raw)
        raw = _raw("mc64")
        raw["check"]["equals_byte"] = 9
        with pytest.raises(MapError, match="byte"):
            parse_map(raw)

    def test_the_identity_names_fields_the_frame_has(self):
        raw = _raw("mc64")
        del raw["fields"]["channel"]
        with pytest.raises(MapError, match="channel"):
            parse_map(raw)

    def test_a_rolling_generic_family_says_where_its_counter_is(self):
        raw = _raw("mc64")
        del raw["counter"]
        with pytest.raises(MapError, match="counter"):
            parse_map(raw)

    def test_a_vector_names_every_field(self):
        raw = _raw("mc64")
        del raw["vectors"][0]["fields"]["button"]
        with pytest.raises(MapError, match="vector"):
            parse_map(raw)

    def test_the_mixing_byte_is_not_mixed_with_itself(self):
        raw = _raw("wistar")
        raw["unmix"]["bytes"] = [0, 1, 2]
        with pytest.raises(MapError, match="unmix"):
            parse_map(raw)

    def test_a_counter_is_folded_only_with_fields_of_its_size(self):
        raw = _raw("wistar")
        raw["counter"]["xor_fields"] = ["address"]
        with pytest.raises(MapError, match="xor_fields"):
            parse_map(raw)
        raw["counter"]["xor_fields"] = ["nothing"]
        with pytest.raises(MapError, match="xor_fields"):
            parse_map(raw)

    def test_a_hidden_field_is_no_part_of_the_identity(self):
        raw = _raw("wistar")
        raw["fields"]["channel"]["shown"] = False
        with pytest.raises(MapError, match="channel"):
            parse_map(raw)
