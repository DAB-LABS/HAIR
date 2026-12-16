"""Pinned remotes in Device Settings: one menu per pin (GH #294).

The rules live in ``pin-mode.ts``, which this transpiles with the repo's
own TypeScript and runs under node, in the house pattern of
``test_speed_cycle_settings_js.py``. The dialog is a lit component node
cannot render, so its wiring is checked by reading the source.

The node half is SKIPPED when the frontend toolchain is not installed;
the source half always runs.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parent.parent / "frontend"
SRC = FRONTEND / "src"
LOCALES = SRC / "locales"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"

toolchain = pytest.mark.skipif(
    not TSC.exists() or shutil.which("node") is None,
    reason="frontend toolchain not installed (node_modules / node)",
)

DRIVER = """
import {
    pinIgnoresEchoes,
    pinModeChoices,
    pinModeOf,
    pinModeShown,
    pinShowsIgnoreEchoes,
    pinWrite,
} from "./pin-mode.js";

const pin = (mode, ignoreEchoes) => ({ mode, ignoreEchoes });
const remote = {
    follow_only_device_ids: ["a", "b"],
    track_only_device_ids: ["b", "c"],
};
console.log(JSON.stringify({
    modes: ["a", "b", "c", "d"].map((id) => pinModeOf(remote, id)),
    bare: pinModeOf({}, "a"),
    toggle_choices: pinModeChoices(true),
    other_choices: pinModeChoices(false),
    shown: [
        pinModeShown("except_power", true),
        pinModeShown("except_power", false),
        pinModeShown("track", false),
        pinModeShown("send", false),
    ],
    ignores: ["a", "e"].map((id) => pinIgnoresEchoes({ echoes_heard_device_ids: ["e"] }, id)),
    ignores_bare: pinIgnoresEchoes({}, "a"),
    shows_box: ["send", "except_power", "track"].map(pinShowsIgnoreEchoes),
    writes: [
        pinWrite(pin("send", true), pin("send", true), true),
        pinWrite(pin("send", true), pin("send", false), true),
        pinWrite(pin("send", true), pin("except_power", true), false),
        pinWrite(pin("send", false), pin("track", false), false),
        pinWrite(pin("track", true), pin("track", false), false),
        pinWrite(pin("send", true), pin("except_power", true), true),
    ],
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("pinmodejs")
    subprocess.run(
        [
            str(TSC), "src/pin-mode.ts",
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


def _flat(name: str) -> str:
    return " ".join((SRC / name).read_text(encoding="utf-8").split())


def _locale(lang: str) -> dict:
    return json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))


@toolchain
class TestTheRules:
    def test_each_stored_pin_loads_as_its_mode(self, run):
        # Track only wins when a device is somehow in both lists.
        assert run["modes"] == ["except_power", "track", "track", "send"]
        assert run["bare"] == "send"

    def test_three_choices_on_a_toggle_device_two_on_any_other(self, run):
        assert run["toggle_choices"] == ["send", "except_power", "track"]
        assert run["other_choices"] == ["send", "track"]

    def test_leaving_out_power_reads_as_send_where_there_is_none(self, run):
        assert run["shown"] == ["except_power", "send", "track", "send"]

    def test_ignore_echoes_is_checked_unless_listed(self, run):
        # GH #378: absent from the list reads checked, as every pin was.
        assert run["ignores"] == [True, False]
        assert run["ignores_bare"] is True

    def test_only_a_pin_that_sends_shows_the_box(self, run):
        assert run["shows_box"] == [True, True, False]

    def test_what_either_end_writes_for_a_pin(self, run):
        # Only what was changed in the dialog, so a dialog opened before
        # the other end saved never writes back that end's old value.
        assert run["writes"] == [
            None,  # nothing changed
            {"ignoreEchoes": False},  # the box alone
            None,  # except Power on a device without it reads as send
            {"mode": "track"},  # Track only: the server reads the box checked
            None,  # a Track only pin has no box to change
            {"mode": "except_power"},  # the menu alone leaves the box as stored
        ]


class TestTheDialog:
    def test_the_section_shows_on_every_device_with_a_pin(self):
        dialog = _flat("ir-device-settings-dialog.ts")
        assert "return this._pinningRemotes().length > 0;" in dialog

    def test_one_menu_per_pin_and_the_line_follows_the_choice(self):
        row = _flat("ir-pin-row.ts")
        assert "const choices = pinModeChoices(p.toggles);" in row
        assert "const mode = pinModeShown(p.mode, p.toggles);" in row
        assert '${t(`devsettings.pin_mode_${choice}`)}' in row
        # What the choice does is the menu's tooltip.
        assert 'title=${t(`devsettings.pin_mode_${mode}_desc`)}' in row

    def test_the_ignore_echoes_box_follows_the_menu(self):
        """GH #378: one box after the menu, on a pin that sends, its hover
        line saying when to uncheck it."""
        row = _flat("ir-pin-row.ts")
        assert row.count('type="checkbox"') == 1
        assert row.index("</select>") < row.index('type="checkbox"')
        assert "${pinShowsIgnoreEchoes(mode) ? html`<label" in row
        assert 'title=${t("devsettings.pin_ignore_echoes_desc")}' in row
        assert '${t("devsettings.pin_ignore_echoes")}' in row
        assert ".checked=${p.ignoreEchoes}" in row

    def test_both_ends_render_the_same_row(self):
        device = _flat("ir-device-settings-dialog.ts")
        remote = _flat("ir-trigger-remote-settings-dialog.ts")
        for source in (device, remote):
            assert 'import { renderPinRow } from "./ir-pin-row.js";' in source
            assert "renderPinRow({" in source
            assert "<select" not in source.split("renderPinRow({")[1].split("})")[0]
        assert "ignoreEchoes: this._ignoreEchoes[remote.id] ?? true," in device
        assert "ignoreEchoes: this._ignoreEchoes[device.id] ?? true," in remote

    def test_saving_writes_each_changed_pin_after_the_device(self):
        dialog = _flat("ir-device-settings-dialog.ts")
        assert "await this._savePinModes();" in dialog
        assert (
            "await this.api.setPinMode( remote.id, this.device.id, write.mode, "
            "write.ignoreEchoes, );"
        ) in dialog
        assert "const write = pinWrite(" in dialog
        assert "setPinRelay" not in dialog
        api = _flat("api.ts")
        assert 'type: "hair/trigger-remote/pin-mode",' in api
        assert "...(mode === undefined ? {} : { mode })," in api
        assert "...(ignoreEchoes === undefined ? {} : { ignore_echoes: ignoreEchoes })," in api
        assert "pin-relay" not in api

    def test_every_pin_written_is_told_even_when_a_later_one_fails(self):
        """A save that fails on its second pin still sends
        remote-pins-changed for the first, from the finally, at both
        ends."""
        for name, writer in (
            ("ir-device-settings-dialog.ts", "_savePinModes"),
            ("ir-trigger-remote-settings-dialog.ts", "_writePins"),
        ):
            dialog = _flat(name)
            write = dialog.split(f"private async {writer}(): Promise<boolean> {{")[1]
            write = write.split("return changed;")[0]
            assert (
                "write.ignoreEchoes, ); this._pinsWritten = true;" in write
            ), name
            save = dialog.split("private async _save(): Promise<void> {")[1]
            save = save.split("private ")[0]
            tail = save.split("} finally {")[1]
            assert "if (this._pinsWritten) { this._pinsWritten = false;" in tail, name
            assert 'new CustomEvent("remote-pins-changed",' in tail, name
            # And nowhere else in the save, so it is sent once.
            assert save.count('"remote-pins-changed"') == 1, name


class TestTheRemoteSide:
    """The Remote settings dialog's PINNED DEVICES group: the same pin,
    edited from the other end."""

    def test_a_group_before_more_shown_when_a_pinned_device_was_read(self):
        dialog = _flat("ir-trigger-remote-settings-dialog.ts")
        assert (
            '<section class="group-pins" ?hidden=${!this._hasPins}> <div class="grp">'
            '${t("devsettings.pinned_devices_label")}</div> ${this._renderPinned()}'
        ) in dialog
        assert dialog.index('class="group-pins"') < dialog.index('class="group-more"')
        assert "return (this._pinned ?? []).length > 0;" in dialog

    def test_each_device_is_read_for_its_name_and_toggle_power(self):
        dialog = _flat("ir-trigger-remote-settings-dialog.ts")
        assert "const device = await api.getDevice(id);" in dialog
        assert "toggles: device.power_is_toggle === true," in dialog
        # One that can't be read is left out, not offered wrong choices.
        assert "} catch { return null; }" in dialog
        assert "this._pinned = read.filter((d): d is PinnedDevice => d !== null);" in dialog

    def test_starts_from_the_stored_pin(self):
        dialog = _flat("ir-trigger-remote-settings-dialog.ts")
        assert "ids.map((id) => [id, pinModeOf(this.remote, id)])" in dialog
        assert "ids.map((id) => [id, pinIgnoresEchoes(this.remote, id)])" in dialog

    def test_save_writes_each_changed_pin_and_says_so(self):
        dialog = _flat("ir-trigger-remote-settings-dialog.ts")
        assert "return this._hasPower || this._hasCover || this._hasPins;" in dialog
        assert (
            "await this.api.setPinMode( this.remote.id, device.id, write.mode, "
            "write.ignoreEchoes, );"
        ) in dialog
        assert "await this._writePins();" in dialog

    def test_the_panel_hears_it(self):
        panel = _flat("ha-panel-ir-devices.ts")
        assert "@remote-pins-changed=${this._onRemoteChanged}" in panel


class TestTheWords:
    KEYS = (
        "devsettings.pin_remote_label",
        "devsettings.pin_mode_send",
        "devsettings.pin_mode_except_power",
        "devsettings.pin_mode_track",
        "devsettings.pin_mode_send_desc",
        "devsettings.pin_mode_except_power_desc",
        "devsettings.pin_mode_track_desc",
        "devsettings.pin_ignore_echoes",
        "devsettings.pin_ignore_echoes_desc",
        "devsettings.pinned_devices_label",
    )

    def test_the_approved_english(self):
        en = _locale("en")
        assert en["devsettings.pin_mode_send"] == "Send every press"
        assert en["devsettings.pin_mode_except_power"] == "Send every press except Power"
        assert en["devsettings.pin_mode_track"] == "Track only, send nothing"
        assert en["devsettings.pin_mode_track_desc"] == (
            "The device hears this remote itself. "
            "HAIR updates the device's state and sends nothing."
        )
        assert en["devsettings.pin_ignore_echoes"] == "Ignore echoes"
        assert en["devsettings.pinned_devices_label"] == "Pinned devices"
        assert en["devsettings.pin_ignore_echoes_desc"] == (
            "HAIR ignores a button for about two seconds after sending it, "
            "so it can't hear its own send and repeat it. Uncheck this if "
            "the remote's receiver can't hear this device's emitter."
        )
        # The internal shorthand is gone from both Make cards.
        assert en["devsettings.make_remote_desc"] == "Make a Remote from this device's commands."
        assert en["devsettings.make_device_desc"] == "Make a Device from this remote's triggers."

    def test_every_locale_has_every_key_and_no_old_ones(self):
        for path in LOCALES.glob("*.json"):
            words = json.loads(path.read_text(encoding="utf-8"))
            for key in self.KEYS:
                assert words.get(key), (path.name, key)
                assert "—" not in words[key], (path.name, key)
            assert "devsettings.relay_intro" not in words, path.name
            assert "devsettings.relay_label" not in words, path.name
            assert "Matrix" not in words["devsettings.make_remote_desc"], path.name
