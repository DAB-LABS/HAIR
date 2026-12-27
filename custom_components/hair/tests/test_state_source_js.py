"""The settings dialogs' Power state picker (GH #232).

The rules live in ``state-source.ts``: which entities the picker
offers and in which group, what a search leaves, how long the settle
time may be, what the settle field is set to when a source is picked,
and what a save sends. This transpiles it
with the repo's own TypeScript and runs it under node, in the house
pattern of ``test_speed_cycle_settings_js.py``. The dialog is a lit
component node cannot render, so its wiring is checked by reading the
source: the source rows in ``ir-power-source-section.ts`` and the picker
they share with the room sensors in ``ir-sensor-picker.ts``.

The node half is SKIPPED when the frontend toolchain is not installed;
the source half always runs.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parent.parent / "frontend"
SRC = FRONTEND / "src"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"

toolchain = pytest.mark.skipif(
    not TSC.exists() or shutil.which("node") is None,
    reason="frontend toolchain not installed (node_modules / node)",
)

DRIVER = """
import {
    DEFAULT_ON_OFF_SETTLE_S, DEFAULT_POWER_SETTLE_S,
    MAX_ON_OFF_SETTLE_S, MAX_POWER_SETTLE_S, TRACKER_SETTLE_PRESET_S,
    filterSourceGroups, isOnOffEntity, settleCapFor, settleDefaultFor,
    settleOnPick,
    stateSourceCandidates, stateSourcePatch,
} from "./state-source.js";

const st = (name, attrs = {}, state = "on") => ({
    state, attributes: { friendly_name: name, ...attrs },
});
const states = {
    "sensor.tv_plug_power": st("TV plug power", { device_class: "power" }, "42"),
    "sensor.amp_watts": st("Amp watts", { unit_of_measurement: "W" }, "3"),
    "sensor.heater_kw": st("Heater", { unit_of_measurement: "kW" }, "1.2"),
    "sensor.outdoor_temp": st("Outdoor temp", { unit_of_measurement: "°C" }, "9"),
    "binary_sensor.tv_on": st("TV on"),
    "switch.amp_plug": st("Amp plug"),
    "input_boolean.tv_on": st("A TV helper", {}, "off"),
    "device_tracker.living_room_tv": st("Living room TV", {}, "home"),
    "climate.den": st("Den TV room"),
    "cover.blind": st("TV blind"),
    "switch.hair_bench_fan": st("Bench fan"),
    "binary_sensor.no_name": { state: "off", attributes: {} },
};
const entities = {
    "switch.hair_bench_fan": { platform: "hair" },
    "switch.amp_plug": { platform: "shelly" },
};
const ids = (g) => ({
    power: g.power.map((c) => c.entityId),
    onOff: g.onOff.map((c) => c.entityId),
});
const groups = {
    plain: ids(stateSourceCandidates(states, entities, null)),
    saved_on_off_gone: ids(
        stateSourceCandidates(states, entities, "device_tracker.old_tv"),
    ),
    saved_sensor_gone: ids(
        stateSourceCandidates(states, entities, "sensor.old_plug"),
    ),
    saved_present: ids(
        stateSourceCandidates(states, entities, "switch.amp_plug"),
    ),
    saved_hair: ids(
        stateSourceCandidates(states, entities, "switch.hair_bench_fan"),
    ),
    empty: ids(stateSourceCandidates({}, {}, null)),
    more_kinds: ids(stateSourceCandidates({
        "media_player.projector": st("Projector", {}, "playing"),
        "remote.apple_tv": st("Apple TV"),
        "light.lamp": st("Lamp"),
        "fan.bedroom": st("Bedroom fan"),
        "humidifier.bedroom": st("Bedroom humidifier"),
        "media_player.hair_tv": st("HAIR TV"),
        "light.hair_lamp": st("HAIR lamp"),
        "fan.hair_fan": st("HAIR fan"),
    }, {
        "media_player.projector": { platform: "lg_projector" },
        "media_player.hair_tv": { platform: "hair" },
        "light.hair_lamp": { platform: "hair" },
        "fan.hair_fan": { platform: "hair" },
    }, null)),
};
const kinds = {};
for (const id of [
    "binary_sensor.x", "switch.x", "input_boolean.x", "device_tracker.x",
    "media_player.x", "remote.x", "light.x", "fan.x", "humidifier.x",
    "sensor.x", "climate.x", "switch", ".x", "",
]) {
    kinds[id] = isOnOffEntity(id);
}
kinds["null"] = isOnOffEntity(null);
const patches = {
    none: stateSourcePatch(null, "2", "10", null),
    sensor: stateSourcePatch("sensor.tv_plug_power", "2", "10", 20),
    tracker: stateSourcePatch("device_tracker.living_room_tv", "2", "10", 120),
    switch_no_settle: stateSourcePatch("switch.amp_plug", "", "", null),
};
const caps = {};
for (const id of [
    "sensor.tv_plug_power", "binary_sensor.tv_on", "switch.amp_plug",
    "input_boolean.tv_on", "device_tracker.living_room_tv", "", "null",
]) {
    caps[id] = settleCapFor(id === "null" ? null : id);
}
const picks = {};
for (const [id, field] of [
    ["device_tracker.living_room_tv", "20"],
    ["device_tracker.living_room_tv", ""],
    ["device_tracker.living_room_tv", "0"],
    ["device_tracker.living_room_tv", "600"],
    ["binary_sensor.tv_on", "300"],
    ["binary_sensor.tv_on", "600"],
    ["binary_sensor.tv_on", "900"],
    ["switch.amp_plug", "20"],
    ["sensor.tv_plug_power", "300"],
    ["sensor.tv_plug_power", "120"],
    ["sensor.tv_plug_power", "20"],
    ["sensor.tv_plug_power", ""],
    ["sensor.tv_plug_power", "0"],
]) {
    picks[`${id} ${field}`] = settleOnPick(id, field);
}
const picksFrom = {};
for (const [previous, id, field] of [
    ["sensor.tv_plug_power", "input_boolean.tv_on", "20"],
    ["sensor.tv_plug_power", "binary_sensor.tv_on", "45"],
    ["sensor.tv_plug_power", "switch.amp_plug", ""],
    ["input_boolean.tv_on", "sensor.tv_plug_power", "180"],
    ["input_boolean.tv_on", "binary_sensor.tv_on", "180"],
    ["input_boolean.tv_on", "sensor.tv_plug_power", "300"],
    ["input_boolean.tv_on", "sensor.tv_plug_power", "60"],
    ["binary_sensor.tv_on", "device_tracker.living_room_tv", "180"],
    ["device_tracker.living_room_tv", "binary_sensor.tv_on", "300"],
    ["", "binary_sensor.tv_on", "20"],
]) {
    picksFrom[`${previous} > ${id} ${field}`] = settleOnPick(id, field, previous);
}
const defaults = {};
for (const id of [
    "sensor.tv_plug_power", "binary_sensor.tv_on", "switch.amp_plug",
    "input_boolean.tv_on", "device_tracker.living_room_tv", "",
]) {
    defaults[id] = settleDefaultFor(id);
}
defaults["null"] = settleDefaultFor(null);
const all = stateSourceCandidates(states, entities, null);
const search = {};
for (const [query, current] of [
    ["", null], ["   ", null], ["tv", null], ["TV", null], [" Tv ", null],
    ["power", null], ["device_tracker.", null], ["living", null],
    ["helper", null], ["plug", null], ["no_name", null], ["zzz", null],
    ["zzz", "switch.amp_plug"], ["tv", "sensor.amp_watts"], ["zzz", ""],
]) {
    search[`${query}|${current}`] = ids(filterSourceGroups(all, query, current));
}
const same = JSON.stringify(filterSourceGroups(all, "", null)) === JSON.stringify(all);
const twins = ids(stateSourceCandidates({
    "binary_sensor.b": st("TV"), "binary_sensor.a": st("TV"),
}, {}, null));
const settle = {
    power: MAX_POWER_SETTLE_S, onOff: MAX_ON_OFF_SETTLE_S,
    preset: TRACKER_SETTLE_PRESET_S,
    defaultPower: DEFAULT_POWER_SETTLE_S, defaultOnOff: DEFAULT_ON_OFF_SETTLE_S,
};
console.log(JSON.stringify({
    groups, kinds, patches, caps, picks, picksFrom, defaults, settle,
    search, same, twins,
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("statesourcejs")
    subprocess.run(
        [
            str(TSC), "src/state-source.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


def _dialog() -> str:
    """The Power section every settings dialog shares."""
    return (SRC / "ir-power-source-section.ts").read_text(encoding="utf-8")


def _device_dialog() -> str:
    return (SRC / "ir-device-settings-dialog.ts").read_text(encoding="utf-8")


def _picker() -> str:
    return (SRC / "ir-sensor-picker.ts").read_text(encoding="utf-8")


def _panel() -> str:
    text = _picker()
    body = text[text.index("private _renderPanel"):]
    return body[: body.index("\n    }\n")]


def _power_section() -> str:
    text = _dialog()
    body = text[text.index("    render() {"):]
    return body[: body.index("\n    }\n")]


POWER = ["sensor.amp_watts", "sensor.heater_kw", "sensor.tv_plug_power"]
ON_OFF = [
    "input_boolean.tv_on",          # A TV helper
    "switch.amp_plug",              # Amp plug
    "binary_sensor.no_name",        # no friendly name: sorted by its id
    "device_tracker.living_room_tv",  # Living room TV
    "binary_sensor.tv_on",          # TV on
]


@toolchain
class TestThePicker:
    def test_two_groups_each_sorted_by_name(self, run):
        assert run["groups"]["plain"] == {"power": POWER, "onOff": ON_OFF}

    def test_hair_entities_and_other_domains_are_left_out(self, run):
        everything = (
            run["groups"]["plain"]["power"] + run["groups"]["plain"]["onOff"]
        )
        assert "switch.hair_bench_fan" not in everything
        assert "climate.den" not in everything
        assert "cover.blind" not in everything
        assert "sensor.outdoor_temp" not in everything

    def test_the_other_kinds_are_offered_and_hairs_own_are_not(self, run):
        assert run["groups"]["more_kinds"] == {"power": [], "onOff": [
            "remote.apple_tv", "fan.bedroom", "humidifier.bedroom",
            "light.lamp", "media_player.projector",
        ]}

    def test_a_saved_source_that_is_gone_stays_in_its_group(self, run):
        on_off_gone = run["groups"]["saved_on_off_gone"]
        assert on_off_gone["power"] == POWER
        assert "device_tracker.old_tv" in on_off_gone["onOff"]
        sensor_gone = run["groups"]["saved_sensor_gone"]
        assert sensor_gone["onOff"] == ON_OFF
        assert "sensor.old_plug" in sensor_gone["power"]

    def test_a_saved_source_present_is_listed_once(self, run):
        assert run["groups"]["saved_present"] == {
            "power": POWER, "onOff": ON_OFF,
        }

    def test_a_saved_hair_entity_stays_selectable(self, run):
        # The websocket refuses one now; one saved before still shows,
        # so reopening the dialog does not silently change the source.
        assert "switch.hair_bench_fan" in run["groups"]["saved_hair"]["onOff"]

    def test_no_states(self, run):
        assert run["groups"]["empty"] == {"power": [], "onOff": []}

    def test_which_entities_are_on_off(self, run):
        assert run["kinds"] == {
            "binary_sensor.x": True, "switch.x": True,
            "input_boolean.x": True, "device_tracker.x": True,
            "media_player.x": True, "remote.x": True, "light.x": True,
            "fan.x": True, "humidifier.x": True,
            "sensor.x": False, "climate.x": False, "switch": False, ".x": False, "": False,
            "null": False,
        }


@toolchain
class TestTheSave:
    def test_no_source_clears_everything(self, run):
        assert run["patches"]["none"] == {
            "power_sensor_entity_id": None,
            "power_off_below_w": None,
            "power_on_above_w": None,
            "power_settle_s": None,
        }

    def test_a_power_sensor_sends_its_thresholds(self, run):
        assert run["patches"]["sensor"] == {
            "power_sensor_entity_id": "sensor.tv_plug_power",
            "power_off_below_w": 2,
            "power_on_above_w": 10,
            "power_settle_s": 20,
        }

    def test_an_on_off_source_sends_no_thresholds(self, run):
        assert run["patches"]["tracker"] == {
            "power_sensor_entity_id": "device_tracker.living_room_tv",
            "power_off_below_w": None,
            "power_on_above_w": None,
            "power_settle_s": 120,
        }
        assert run["patches"]["switch_no_settle"]["power_off_below_w"] is None
        assert run["patches"]["switch_no_settle"]["power_on_above_w"] is None


@toolchain
class TestTheSearch:
    def test_an_empty_query_leaves_both_groups_whole(self, run):
        whole = {"power": POWER, "onOff": ON_OFF}
        assert run["search"]["|null"] == whole
        assert run["search"]["   |null"] == whole
        assert run["same"] is True

    def test_it_matches_the_name_ignoring_case(self, run):
        expected = {
            "power": ["sensor.tv_plug_power"],
            "onOff": [
                "input_boolean.tv_on",
                "device_tracker.living_room_tv",
                "binary_sensor.tv_on",
            ],
        }
        for query in ("tv", "TV", " Tv "):
            assert run["search"][f"{query}|null"] == expected, query
        assert run["search"]["helper|null"] == {
            "power": [], "onOff": ["input_boolean.tv_on"],
        }
        assert run["search"]["plug|null"] == {
            "power": ["sensor.tv_plug_power"], "onOff": ["switch.amp_plug"],
        }

    def test_it_matches_the_entity_id(self, run):
        assert run["search"]["power|null"]["power"] == ["sensor.tv_plug_power"]
        assert run["search"]["device_tracker.|null"] == {
            "power": [], "onOff": ["device_tracker.living_room_tv"],
        }
        # No friendly name: the entity id is the name and the match.
        assert run["search"]["no_name|null"] == {
            "power": [], "onOff": ["binary_sensor.no_name"],
        }

    def test_nothing_matches(self, run):
        assert run["search"]["zzz|null"] == {"power": [], "onOff": []}
        # None ("") is not an entity: nothing is kept for it.
        assert run["search"]["zzz|"] == {"power": [], "onOff": []}

    def test_the_current_source_stays_whatever_the_query(self, run):
        assert run["search"]["zzz|switch.amp_plug"] == {
            "power": [], "onOff": ["switch.amp_plug"],
        }
        # Kept in its place in the sorted group, not moved to the top.
        assert run["search"]["tv|sensor.amp_watts"] == {
            "power": ["sensor.amp_watts", "sensor.tv_plug_power"],
            "onOff": [
                "input_boolean.tv_on",
                "device_tracker.living_room_tv",
                "binary_sensor.tv_on",
            ],
        }

    def test_equal_names_sort_by_entity_id(self, run):
        assert run["twins"]["onOff"] == ["binary_sensor.a", "binary_sensor.b"]


@toolchain
class TestTheSettleTime:
    def test_the_caps_match_the_backend(self, run):
        from custom_components.hair.models import (
            MAX_ON_OFF_SETTLE_S,
            MAX_POWER_SETTLE_S,
        )

        assert run["settle"]["power"] == MAX_POWER_SETTLE_S == 120
        assert run["settle"]["onOff"] == MAX_ON_OFF_SETTLE_S == 600

    def test_the_cap_follows_the_source(self, run):
        assert run["caps"] == {
            "sensor.tv_plug_power": 120,
            "binary_sensor.tv_on": 600,
            "switch.amp_plug": 600,
            "input_boolean.tv_on": 600,
            "device_tracker.living_room_tv": 600,
            "": 120,
            "null": 120,
        }

    def test_a_device_tracker_presets_300(self, run):
        assert run["settle"]["preset"] == 300
        for field in ("20", "", "0", "600"):
            assert run["picks"][f"device_tracker.living_room_tv {field}"] == "300"

    def test_other_sources_keep_the_field_within_their_cap(self, run):
        picks = run["picks"]
        assert picks["binary_sensor.tv_on 300"] == "300"
        assert picks["binary_sensor.tv_on 600"] == "600"
        assert picks["binary_sensor.tv_on 900"] == "600"
        # 20 is the default of no source, so it becomes the on/off one.
        assert picks["switch.amp_plug 20"] == "180"
        assert picks["sensor.tv_plug_power 300"] == "120"
        assert picks["sensor.tv_plug_power 120"] == "120"
        assert picks["sensor.tv_plug_power 20"] == "20"
        assert picks["sensor.tv_plug_power "] == ""
        assert picks["sensor.tv_plug_power 0"] == "0"


    def test_the_defaults_match_the_backend(self, run):
        from custom_components.hair.models import (
            DEFAULT_ON_OFF_SETTLE_S,
            DEFAULT_POWER_SETTLE_S,
        )

        assert run["settle"]["defaultPower"] == DEFAULT_POWER_SETTLE_S == 20
        assert run["settle"]["defaultOnOff"] == DEFAULT_ON_OFF_SETTLE_S == 180

    def test_the_default_follows_the_source(self, run):
        assert run["defaults"] == {
            "sensor.tv_plug_power": 20,
            "binary_sensor.tv_on": 180,
            "switch.amp_plug": 180,
            "input_boolean.tv_on": 180,
            "device_tracker.living_room_tv": 180,
            "": 20,
            "null": 20,
        }

    def test_a_field_on_the_old_default_takes_the_new_one(self, run):
        picks = run["picksFrom"]
        assert picks["sensor.tv_plug_power > input_boolean.tv_on 20"] == "180"
        assert picks["input_boolean.tv_on > sensor.tv_plug_power 180"] == "20"
        assert picks["input_boolean.tv_on > binary_sensor.tv_on 180"] == "180"
        assert picks[" > binary_sensor.tv_on 20"] == "180"

    def test_a_value_somebody_typed_is_kept(self, run):
        picks = run["picksFrom"]
        assert picks["sensor.tv_plug_power > binary_sensor.tv_on 45"] == "45"
        assert picks["input_boolean.tv_on > sensor.tv_plug_power 60"] == "60"
        # Kept, but brought under the new source's cap.
        assert picks["input_boolean.tv_on > sensor.tv_plug_power 300"] == "120"
        # An empty field stays empty: it saves as the default.
        assert picks["sensor.tv_plug_power > switch.amp_plug "] == ""

    def test_a_tracker_still_presets_300(self, run):
        picks = run["picksFrom"]
        assert picks["binary_sensor.tv_on > device_tracker.living_room_tv 180"] == "300"
        assert picks["device_tracker.living_room_tv > binary_sensor.tv_on 300"] == "300"


class TestTheDialog:
    def test_the_picker_uses_the_shared_rules(self):
        text = _dialog()
        groups = text[text.index("private _sourceGroups"):]
        groups = groups[: groups.index("\n    }\n")]
        assert "stateSourceCandidates(" in groups
        assert "this.hass?.entities" in groups
        assert 't("devsettings.power_group_label"), items: groups.power' in groups
        assert "items: groups.onOff" in groups
        assert ".groups=${this._sourceGroups()}" in _power_section()
        assert "_candidateSensors" not in text

    def test_the_search_filters_the_list(self):
        assert "<select" not in _power_section()
        picker = _picker()
        shown = picker[picker.index("private _shown("):]
        shown = re.sub(r"\s+", "", shown[: shown.index("\n    }\n")])
        assert "constcurrent=keep?this.value||null:null;" in shown
        assert "filterCandidates(g.items,query,current)" in shown
        panel = _panel()
        assert "this._shown(this._picker.query, true)" in panel
        assert 'class="source-search"' in panel
        assert 't("devsettings.source_search")' in panel
        assert 't("devsettings.source_no_match")' in panel

    def test_none_then_power_sensors_then_on_off(self):
        panel = _panel()
        search = panel.index('class="source-search"')
        none = panel.index('t("devsettings.sensor_none")')
        groups = panel.index("this.groups.map(")
        assert search < none < groups
        section = _dialog()
        groups = section[section.index("private _sourceGroups"):]
        assert groups.index('t("devsettings.power_group_label")') < groups.index(
            't("devsettings.onoff_group_label")'
        ) < groups.index('t("devsettings.onoff_group_hint")')

    def test_a_heading_shows_only_over_rows(self):
        panel = _panel()
        assert "if (!items.length) return \"\";" in panel
        assert "if (!group.label) {" in panel

    def test_rows_take_the_capture_switch_shape(self):
        text = _picker()
        row = text[text.index("private _renderRow"):]
        row = row[: row.index("\n    }\n")]
        assert 'role="option"' in row
        assert "aria-selected=" in row
        assert "this._renderDot(entityId)" in row
        assert 'class="iname"' in row and 'class="iid"' in row
        dot = text[text.index("private _renderDot"):]
        dot = dot[: dot.index("\n    }\n")]
        # Dull in the list, bright on the closed field (chip and dot
        # audit, owner 2026-11-14 19:15 PT).
        assert "dotClass(isEntityOnline(this.hass?.states, entityId), bright)" in dot
        assert "healthDotStyles," in text

    def test_the_wattage_fields_hide_for_an_on_off_source(self):
        section = _power_section()
        rows = section.index('t("devsettings.off_below_row")')
        gate = section.rindex("${id", 0, rows)
        assert section[gate:rows].startswith("${id && !onOff")

    def test_the_reading_sits_beside_the_picker(self):
        section = _power_section()
        assert "readoutText(this.hass?.states?.[id], onOff)" in section
        assert section.index("<ir-sensor-picker") < section.index("readoutText(")
        text = _dialog()
        readout = text[text.index("export function readoutText"):]
        readout = readout[: readout.index("\n}\n")]
        assert 't("devsettings.readout_state", { value: state.state })' in readout
        assert 't("devsettings.readout_unavailable")' in readout

    def test_validation_skips_the_thresholds_for_an_on_off_source(self):
        text = _dialog()
        body = text[text.index("get validationError()"):]
        body = body[: body.index("\n    }\n")]
        assert "if (isOnOffEntity(this._sensorChoice)) return null;" in body

    def test_the_settle_field_follows_the_source(self):
        text = _dialog()
        assert "MAX_SETTLE_S" not in text
        assert "_onSensorChoiceChanged" not in text
        pick = text[text.index("private _pickSource"):]
        pick = pick[: pick.index("\n    }\n")]
        assert "this._sensorChoice = entityId;" in pick
        assert "const previous = this._sensorChoice;" in pick
        assert "settleOnPick(entityId, this._settle, previous)" in pick
        save = text[text.index("private _settleForSave"):]
        save = save[: save.index("\n    }\n")]
        assert "settleCapFor(this._sensorChoice)" in save
        assert "value === settleDefaultFor(this._sensorChoice)" in save
        assert "DEFAULT_SETTLE_S" not in text
        assert "String(settleDefaultFor(source.power_sensor_entity_id))" in text
        assert "max=${settleCapFor(id)}" in _power_section()

    def test_the_save_uses_the_shared_patch(self):
        text = _dialog()
        body = text[text.index("patch(): PowerSource"):]
        body = body[: body.index("\n    }\n")]
        assert "stateSourcePatch(" in body
        save = _device_dialog()
        save = save[save.index("private async _save"):]
        save = save[: save.index("\n    }\n")]
        assert "Object.assign(patch, this._power.patch());" in save
