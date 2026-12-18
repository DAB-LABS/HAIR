"""The radio registry: every family comes in through one folder.

A family is one YAML file in ``rf_maps/``. The file holds what HAIR
knows about the family apart from how its waveform is read: its label,
its sources, the reader that reads it, the gap its next word makes, how
a rolling press is filed, how its rows are named, the rule its counter
is judged by, and what a remote of HAIR's own would need.

These tests hold the folder to its rules, and prove that moving the
tables into it changed nothing a reader or a row depends on. Every
remote number is made up.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from custom_components.hair import rf_family, rf_registry
from custom_components.hair.rf_registry import MapError, parse_map

COMPONENT = Path(__file__).resolve().parents[1]
MAPS = COMPONENT / "rf_maps"
LOCALES = COMPONENT / "frontend" / "src" / "locales"

# What the per-family tables held before the folder: label word, clone
# names, and whether the label is shown.
LABELS = {
    "came": ("CAME", ("CAME TOP-432", "CAME TAM-432"), False),
    "dooya": ("Dooya", (), False),
    "ev1527": ("EV1527", ("RT1527", "FP1527", "HS1527"), True),
    "ht12e": ("HT12E", (), True),
    "ht6p20": ("HT6P20", ("HT6P20B2", "HT6P20D2", "HT6P20F2"), True),
    "keeloq": ("KeeLoq", ("HCS200", "HCS300", "HCS301"), True),
    "mc64": ("MC64", ("SmartWave RE606",), True),
    "nexa_old": ("Nexa", ("Proove",), False),
    "nexa_sl": ("Nexa", ("Proove", "KlikAanKlikUit", "COCO"), False),
    "nice_flo": ("Nice FLO", (), False),
    "pt2262": ("PT2262", ("SC2262", "HX2262", "SC5262", "PT2260", "PT2264"), True),
    "secplus_v1": ("Security+", ("Chamberlain", "LiftMaster", "Craftsman"), False),
    "somfy_rts": ("Somfy RTS", (), False),
    "wistar": ("Wistar", ("Alpha", "Fortia"), True),
    # Added with the fixed-code identity (test_rf_fan_remote).
    "uc7078t": ("UC7078T", ("RC-HD6R", "CHQ7078T"), True),
}
READERS = {
    "pt2262": "pt2262_ev1527", "ev1527": "pt2262_ev1527", "nexa_old": "pt2262_ev1527",
    "ht12e": "space_first_1_2", "came": "space_first_1_2",
    "nice_flo": "space_first_1_2", "ht6p20": "space_first_1_2",
    "keeloq": "mark_first_1_2", "somfy_rts": "manchester_somfy",
    "dooya": "header_mark_first_1_2", "nexa_sl": "distance_1_5",
    "secplus_v1": "secplus_v1",
    # No code reads these: the map is the reader (test_rf_generic).
    "mc64": "generic", "wistar": "generic",
    "uc7078t": "space_first_1_2",
}
GAP_UNITS = {
    "pt2262": 31, "ev1527": 31, "nexa_old": 32, "ht12e": 36, "came": 36,
    "nice_flo": 36, "ht6p20": 23, "uc7078t": 36,
}
ROLLING = {"keeloq", "mc64", "secplus_v1", "somfy_rts", "wistar"}
# (the fields that make the remote, the button's field) per layout.
LAYOUTS = {
    "keeloq": [(("serial",), "buttons")],
    "somfy_rts": [(("address",), "command")],
    "secplus_v1": [(("remote",), "button"), (("code",), None)],
    "mc64": [(("address", "channel"), "button")],
    "wistar": [(("address", "channel"), "button")],
    # A fixed code with an identity: not rolling.
    "uc7078t": [(("address",), "button")],
}
CARDS = {"mc64": "address", "wistar": "address"}
# bits, counts a press, presses ahead (None: the standing window), scope.
COUNTERS = {
    "secplus_v1": (32, 3, None, "remote"),
    "somfy_rts": (16, 1, None, "remote"),
    "mc64": (16, 6, None, "channel"),
    "wistar": (8, 1, 64, "remote"),
}


def _raw(family: str) -> dict:
    return yaml.safe_load((MAPS / f"{family}.yaml").read_text(encoding="utf-8"))


class TestTheFolder:
    def test_one_file_per_family_named_for_it(self):
        files = sorted(p.stem for p in MAPS.glob("*.yaml"))
        assert files == sorted(LABELS)
        assert sorted(rf_registry.families()) == sorted(LABELS)
        for family in LABELS:
            assert _raw(family)["family"] == family

    def test_every_file_parses_alone(self):
        for family in LABELS:
            assert parse_map(_raw(family)).key == family

    def test_the_folder_says_how_to_add_a_family(self):
        assert (MAPS / "README.md").exists()
        assert (MAPS / "SCHEMA.md").exists()

    def test_the_loader_never_runs_on_the_event_loop(self):
        init = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
        assert "await hass.async_add_executor_job(prime_rf_maps)" in init

    def test_a_bad_file_is_skipped_not_fatal(self, tmp_path, caplog):
        good = (MAPS / "ev1527.yaml").read_text(encoding="utf-8")
        (tmp_path / "ev1527.yaml").write_text(good, encoding="utf-8")
        (tmp_path / "broken.yaml").write_text("family: [", encoding="utf-8")
        (tmp_path / "wrong.yaml").write_text("family: wrong\n", encoding="utf-8")
        with caplog.at_level("WARNING"):
            loaded = rf_registry.load_maps(tmp_path)
        assert list(loaded) == ["ev1527"]
        assert "broken.yaml" in caplog.text and "wrong.yaml" in caplog.text


class TestTheRules:
    """What the validator refuses."""

    def _wistar(self, **changes):
        raw = _raw("wistar")
        raw.update(changes)
        return raw

    def test_a_map_without_its_sources_is_refused(self):
        for evidence in ("", "   ", None):
            with pytest.raises(MapError, match="evidence"):
                parse_map(self._wistar(evidence=evidence))

    def test_a_key_the_schema_does_not_know_is_refused(self):
        with pytest.raises(MapError):
            parse_map(self._wistar(surprise=1))

    def test_a_reader_that_does_not_exist_is_refused(self):
        with pytest.raises(MapError, match="reader"):
            parse_map(self._wistar(reader="tea_leaves"))

    def test_a_file_named_for_another_family_is_refused(self):
        with pytest.raises(MapError, match="named"):
            parse_map(self._wistar(), filename="mc64.yaml")

    def test_a_name_the_panel_has_no_word_for_is_refused(self):
        raw = self._wistar()
        raw["names"]["button"]["values"][0x10] = "sideways"
        with pytest.raises(MapError, match="sideways"):
            parse_map(raw)

    def test_names_need_a_layout_that_has_their_fields(self):
        raw = self._wistar()
        raw["identity"] = {"layouts": [{"remote": ["address"], "button": "button"}]}
        with pytest.raises(MapError, match="channel"):
            parse_map(raw)

    def test_a_counter_needs_a_rolling_family(self):
        raw = _raw("ev1527")
        raw["rolling"] = {"counter": {"bits": 8, "step": 1, "scope": "remote"}}
        with pytest.raises(MapError, match="identity"):
            parse_map(raw)

    def test_the_card_is_the_first_field_of_a_two_field_remote(self):
        raw = self._wistar()
        raw["identity"]["card"] = "channel"
        with pytest.raises(MapError, match="card"):
            parse_map(raw)

    def test_a_window_of_half_the_counters_range_is_refused(self):
        raw = self._wistar()
        raw["rolling"]["counter"]["ahead"] = 128
        with pytest.raises(MapError, match="window"):
            parse_map(raw)
        del raw["rolling"]["counter"]["ahead"]  # the standing 1,024 presses
        with pytest.raises(MapError, match="window"):
            parse_map(raw)

    def test_a_rolling_family_says_how_it_is_judged(self):
        raw = self._wistar()
        del raw["rolling"]
        with pytest.raises(MapError, match="judged"):
            parse_map(raw)
        raw["rolling"] = {"recent_words": 8, "counter": _raw("mc64")["rolling"]["counter"]}
        with pytest.raises(MapError):
            parse_map(raw)

    def test_a_send_key_is_refused(self):
        raw = self._wistar()
        raw["send"] = {"address_bits": 16}
        with pytest.raises(MapError, match="send"):
            parse_map(raw)

    def test_a_rolling_family_gives_no_gap(self):
        with pytest.raises(MapError, match="gap"):
            parse_map(self._wistar(gap_units=31))


class TestNothingMoved:
    """The tables the folder replaced, value for value."""

    def test_the_labels(self):
        assert {
            key: (spec.name, spec.aliases, spec.shown)
            for key, spec in rf_family.FAMILIES.items()
        } == LABELS
        for family, spec in rf_family.FAMILIES.items():
            assert spec.evidence == rf_registry.family(family).evidence

    def test_each_family_names_the_reader_it_has(self):
        assert {k: m.reader for k, m in rf_registry.families().items()} == READERS

    def test_every_reader_is_code_and_every_code_reader_is_named(self):
        assert set(rf_family.READERS) == set(rf_registry.CODE_READERS)
        assert set(READERS.values()) == {*rf_family.READERS, "generic"}
        generic = [k for k, m in rf_registry.families().items() if m.generic is not None]
        assert [decode.__name__ for decode in rf_family._SHAPES] == [
            *(f"_{name}" for name in rf_family.READERS), *(f"_{k}" for k in generic),
        ]

    def test_the_gap_each_fixed_family_makes(self):
        assert {
            k: m.gap_units for k, m in rf_registry.families().items()
            if m.gap_units is not None
        } == GAP_UNITS

    def test_the_rolling_families(self):
        assert rf_family.ROLLING_FAMILIES == ROLLING
        assert set(rf_registry.rolling_families()) == ROLLING

    def test_how_a_rolling_press_is_filed(self):
        found = {
            k: [(layout.remote, layout.button) for layout in m.identity.layouts]
            for k, m in rf_registry.families().items() if m.identity is not None
        }
        assert found == LAYOUTS
        assert {
            k: m.identity.card for k, m in rf_registry.families().items()
            if m.identity is not None and m.identity.card is not None
        } == CARDS

    def test_the_counter_rules(self):
        found = {
            k: (m.counter.bits, m.counter.step, m.counter.ahead, m.counter.scope)
            for k, m in rf_registry.families().items() if m.counter is not None
        }
        assert found == COUNTERS

    def test_keeloq_keeps_its_recent_words(self):
        assert rf_registry.family("keeloq").recent_words == 8
        assert rf_registry.family("keeloq").counter is None

    def test_every_rolling_family_with_a_counter_rule_can_be_synced(self):
        from custom_components.hair.rf_pairing import PAIRABLE

        assert PAIRABLE == rf_registry.counter_families() == frozenset(COUNTERS)
        assert ROLLING - {"keeloq"} == PAIRABLE
        assert "keeloq" not in PAIRABLE

    def test_the_wistar_frequency(self):
        assert rf_registry.family("wistar").frequency_hz == 433_920_000


class TestRowNames:
    """A row's name, from its identity and its family's map."""

    @pytest.mark.parametrize(("fingerprint", "words"), [
        ("RF:wistar:5A3C-00:81", "Channel 1 · Up"),
        ("RF:wistar:5A3C-01:41", "Channel 2 · Stop"),
        ("RF:wistar:5A3C-04:21", "Channel 5 · Down"),
        ("RF:wistar:5A3C-05:81", "All channels · Up"),
        ("RF:wistar:5A3C-05:5A", "All channels · Button 5A"),
        ("RF:wistar:5A3C-02:05", "Channel 3 · Button 5"),
        # A one-channel remote has no channel to name.
        ("RF:wistar:5A3C-FF:80", "Up"),
        ("RF:wistar:5A3C-FF:40", "Stop"),
        ("RF:wistar:5A3C-FF:20", "Down"),
        ("RF:wistar:5A3C-FF:A0", "Button A0"),
        ("RF:mc64:81C003-86:04", "Channel 6 · Button 4"),
        ("RF:mc64:81C003-05:13", "Channel 5 · Button 13"),
    ])
    def test_in_words(self, fingerprint, words):
        assert rf_registry.row_name(fingerprint).text == words
        assert rf_family.channel_button(fingerprint)[1] == words

    @pytest.mark.parametrize("fingerprint", [
        "RF:keeloq:1A2B3C4:2", "RF:somfy_rts:0C0FFE:2", "RF:secplus_v1:00A1B2C:1",
        "RF:ev1527:950E4:1", "RF:mc64:81C003:01", "RF:wistar:5A3C:81",
        "RF:wistar:5A3C-zz:81", "RF:wistar:5A3C-00:", "RF:nothing:1-2:3",
        "NEC:0x04:0x08", "", None,
    ])
    def test_a_row_without_a_name(self, fingerprint):
        assert rf_registry.row_name(fingerprint) is None
        assert rf_family.channel_button(fingerprint) is None

    def test_what_the_panel_is_sent(self):
        assert rf_registry.row_name("RF:wistar:5A3C-00:81").to_dict() == {
            "channel": {"key": "channel", "value": "1"},
            "button": {"key": "up"},
            "text": "Channel 1 · Up",
        }
        assert rf_registry.row_name("RF:wistar:5A3C-FF:5A").to_dict() == {
            "channel": None,
            "button": {"key": "button", "value": "5A"},
            "text": "Button 5A",
        }
        assert rf_registry.row_name("RF:wistar:5A3C-05:41").to_dict()["channel"] == {
            "key": "all_channels",
        }

    def test_the_short_form(self):
        assert rf_family.channel_button("RF:wistar:5A3C-00:81")[0] == "C1·Up"
        assert rf_family.channel_button("RF:wistar:5A3C-FF:41")[0] == "Stop"

    def test_every_name_has_its_word_in_every_language(self):
        english = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        for key in rf_registry.NAME_KEYS:
            assert english[f"rfname.{key}"] == rf_registry.NAME_WORDS[key]
        locales = sorted(p.name for p in LOCALES.glob("*.json"))
        assert len(locales) == 12
        for name in locales:
            words = json.loads((LOCALES / name).read_text(encoding="utf-8"))
            for key in rf_registry.NAME_KEYS:
                assert words.get(f"rfname.{key}"), (name, key)
            for key in ("channel", "button"):
                assert "{value}" in words[f"rfname.{key}"], (name, key)

    def test_a_map_uses_only_names_the_registry_holds(self):
        for key, family_map in rf_registry.families().items():
            if family_map.names is None:
                continue
            for part in (family_map.names.channel, family_map.names.button):
                for word in (part.values if part is not None else {}).values():
                    assert word is None or word in rf_registry.NAME_KEYS, (key, word)


class TestTheRowCarriesItsName:
    def test_on_a_page_of_rows(self):
        from custom_components.hair.websocket_api import _augment_rf_family

        rows = [
            {"medium": "rf", "decoded_fingerprint": "RF:wistar:5A3C-01:21"},
            {"medium": "rf", "decoded_fingerprint": "RF:ev1527:950E4:1"},
            {"medium": "ir", "decoded_fingerprint": "RF:wistar:5A3C-01:21"},
        ]
        _augment_rf_family(rows)
        assert rows[0]["rf_row_name"]["text"] == "Channel 2 · Down"
        assert rows[1]["rf_row_name"] is None
        assert "rf_row_name" not in rows[2]

    def test_on_an_entity(self):
        from types import SimpleNamespace

        from custom_components.hair.event import _row_attributes

        trigger = SimpleNamespace(decoded_fingerprint="RF:wistar:5A3C-05:41")
        assert _row_attributes(trigger) == {"channel_button": "All channels · Stop"}
