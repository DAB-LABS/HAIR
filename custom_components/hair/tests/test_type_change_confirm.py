"""Every device type change is confirmed before it saves.

A type change replaces the device's Home Assistant entity with one of
the new type; a change from Other adds one, and a change to Other
removes one, because Other has no entity of its own. Leaving an air
conditioner or a media player removes its climate presets or named
inputs (the starred list, ``device/update``). The device page asks
first; Cancel leaves the type and everything else as it was. The dialog
says which of the three happens to the entity, and names the presets or
inputs that will go only when there are some.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parent.parent / "frontend"
SRC = FRONTEND / "src"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
LOCALES = SRC / "locales"

toolchain = pytest.mark.skipif(
    not TSC.exists() or shutil.which("node") is None,
    reason="frontend toolchain not installed (node_modules / node)",
)

DRIVER = """
import { typeChangeEntity, typeChangeRemovals } from "./type-change.js";
const device = (type, names, starred) => ({
    device_type: type,
    commands: names.map((name, i) => ({ id: `c${i}`, name })),
    entity_config: { starred },
});
console.log(JSON.stringify({
    ac_presets: typeChangeRemovals(
        device("ac", ["Sleep", "Turbo", "Eco"], ["eco", "Sleep"]), "fan",
    ),
    media_inputs: typeChangeRemovals(device("media_player", ["TV", "CD"], ["CD", "TV"]), "ac"),
    no_stars: typeChangeRemovals(device("media_player", ["TV"], []), "fan"),
    fan_to_light: typeChangeRemovals(device("fan", ["Speed"], ["Speed"]), "light"),
    same_type: typeChangeRemovals(device("ac", ["Sleep"], ["Sleep"]), "ac"),
    stale_star: typeChangeRemovals(device("ac", ["Sleep"], ["Gone"]), "fan"),
    entity: {
        fan_to_light: typeChangeEntity("fan", "light"),
        ac_to_media_player: typeChangeEntity("ac", "media_player"),
        other_to_fan: typeChangeEntity("other", "fan"),
        media_player_to_other: typeChangeEntity("media_player", "other"),
        screen_to_other: typeChangeEntity("screen", "other"),
    },
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("typechangejs")
    subprocess.run(
        [
            str(TSC), "src/type-change.ts",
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


@toolchain
class TestWhatGoes:
    def test_an_ac_names_its_presets_in_command_order(self, run):
        assert run["ac_presets"] == {"kind": "presets", "names": ["Sleep", "Eco"]}

    def test_a_media_player_names_its_inputs(self, run):
        assert run["media_inputs"] == {"kind": "inputs", "names": ["TV", "CD"]}

    def test_nothing_named_when_nothing_goes(self, run):
        for case in ("no_stars", "fan_to_light", "same_type", "stale_star"):
            assert run[case] == {"kind": None, "names": []}, case

    def test_what_happens_to_the_entity(self, run):
        assert run["entity"] == {
            "fan_to_light": "replace",
            "ac_to_media_player": "replace",
            "other_to_fan": "add",
            "media_player_to_other": "remove",
            "screen_to_other": "remove",
        }


# --- The device page (source pins, run everywhere) -------------------------


def _detail() -> str:
    return (SRC / "ir-device-detail.ts").read_text(encoding="utf-8")


def _method(text: str, signature: str) -> str:
    body = text[text.index(signature):]
    return body[: body.index("\n    }\n") + 6]


def test_picking_a_type_only_asks():
    picked = _method(_detail(), "private _onTypeChanged(e: Event)")
    assert "this._pendingType = newType;" in picked
    assert "select.value = this.device.device_type;" in picked
    assert "updateDevice" not in picked


def test_the_type_saves_only_when_confirmed():
    text = _detail()
    confirmed = _method(text, "private async _confirmTypeChange()")
    assert "updateDevice(this.device.id" in confirmed
    assert "device_type: newType" in confirmed
    dialog = text[text.index("${this._pendingType"):]
    dialog = dialog[: dialog.index("</ir-confirm-dialog>")]
    assert "@confirmed=${this._confirmTypeChange}" in dialog
    assert "@closed=${() => (this._pendingType = null)}" in dialog
    assert 'title=${t("devdetail.type_change_title")}' in dialog


def test_the_message_names_what_goes():
    text = _detail()
    message = _method(text, "private _typeChangeMessage(newType: string)")
    assert "typeChangeEntity(this.device.device_type, newType)" in message
    assert "TYPE_CHANGE_ENTITY_MESSAGE[entity]" in message
    assert "typeChangeRemovals(this.device, newType)" in message
    assert "devdetail.type_change_${removals.kind}" in message
    table = text[text.index("const TYPE_CHANGE_ENTITY_MESSAGE"):]
    table = table[: table.index("};")]
    assert 'replace: "devdetail.type_change_msg",' in table
    assert 'add: "devdetail.type_change_msg_add",' in table
    assert 'remove: "devdetail.type_change_msg_remove",' in table


def test_every_locale_has_the_strings():
    keys = {
        "devdetail.type_change_title": set(),
        "devdetail.type_change_msg": {"{name}", "{type}"},
        "devdetail.type_change_msg_add": {"{name}", "{type}"},
        "devdetail.type_change_msg_remove": {"{name}", "{type}", "{old}"},
        "devdetail.type_change_presets": {"{names}"},
        "devdetail.type_change_inputs": {"{names}"},
        "devdetail.type_change_confirm": set(),
    }
    for path in sorted(LOCALES.glob("*.json")):
        strings = json.loads(path.read_text(encoding="utf-8"))
        for key, placeholders in keys.items():
            assert key in strings, (path.name, key)
            for placeholder in placeholders:
                assert placeholder in strings[key], (path.name, key, placeholder)
