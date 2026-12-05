"""The Power group's "Confirm off" row: the after-off command.

One sentence after its checkbox, "Send [command] [seconds]
seconds after Off", both dropdowns: "Off" (what the device sends for
off) first and pre-selected, then every other command, the device's own
off left out so Off never shows twice; and the wait from a fixed list
with 1 second pre-selected. The dropdowns are greyed while the box is unticked. The
sentence is one translated template with two placeholders, so each
locale puts them where its grammar wants them. Under it: a line when a
Remote is pinned to the Device (relayed presses go out
once, as heard; nothing is greyed for a pin), and a line when a picked
command is gone.

The rules live in ``after-off-settings.ts``, transpiled with the repo's
own TypeScript and run under node in the house pattern; the dialog is a
lit component node cannot render, so its wiring is checked by reading
the source. The node half is SKIPPED when the frontend toolchain is not
installed; the source half always runs.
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
DIALOG = SRC / "ir-device-settings-dialog.ts"
LOCALES = sorted((SRC / "locales").glob("*.json"))
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
README = FRONTEND.parent.parent.parent / "README.md"

KEYS = (
    "devsettings.power_group_confirm_off",
    "devsettings.after_off_sentence",
    "devsettings.after_off_help",
    "devsettings.after_off_pinned",
    "devsettings.after_off_default",
    "devsettings.after_off_gone",
)
RETIRED = (
    "devsettings.power_group_turns_off",
    "devsettings.after_off_label",
    "devsettings.after_off_command",
    "devsettings.after_off_gap",
)
PINNED_LINE = "Presses relayed from a pinned Remote are sent once, as heard."

toolchain = pytest.mark.skipif(
    not TSC.exists() or shutil.which("node") is None,
    reason="frontend toolchain not installed (node_modules / node)",
)

DRIVER = """
import {
    AFTER_OFF_GAP_CHOICES_MS, AFTER_OFF_GAP_DEFAULT_MS,
    afterOffGapChoices, ownOffCommand, pickableCommands, secondsLabel,
    sentenceParts, shownPick,
} from "./after-off-settings.js";

const names = ["Power", "Mute", "Off"];

console.log(JSON.stringify({
    list: AFTER_OFF_GAP_CHOICES_MS,
    fallback: AFTER_OFF_GAP_DEFAULT_MS,
    choices: {
        none: afterOffGapChoices(undefined),
        listed: afterOffGapChoices(1500),
        unlisted: afterOffGapChoices(1200),
        junk: afterOffGapChoices(-5),
    },
    labels: [500, 1000, 1500, 2000, 1200].map(secondsLabel),
    own: {
        discrete: ownOffCommand({ turn_off: "off", power_toggle: "Power" }, names, false),
        toggle: ownOffCommand({ power_toggle: "power" }, names, false),
        missing: ownOffCommand({ turn_off: "Gone", power_toggle: "Power" }, names, false),
        none: ownOffCommand({ mute: "Mute" }, names, false),
        matrix: ownOffCommand({ turn_off: "Off" }, names, true),
    },
    pickable: {
        toggle: pickableCommands(["Power", "Mute"], "Power"),
        none: pickableCommands(names, null),
    },
    shown: [
        shownPick(null, "Power"), shownPick("", "Power"), shownPick("POWER", "Power"),
        shownPick("Mute", "Power"), shownPick("Mute", null),
    ],
    parts: {
        en: sentenceParts("Send {command} {seconds} seconds after Off"),
        de: sentenceParts("{command} {seconds} Sekunden nach Aus senden"),
        ja: sentenceParts("オフの {seconds} 秒後に {command} を送る"),
    },
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    out = tmp_path_factory.mktemp("afteroffjs")
    subprocess.run(
        [
            str(TSC), "src/after-off-settings.ts",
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
def test_the_wait_is_a_fixed_list_with_one_second_first_choice(run):
    assert run["list"] == [500, 1000, 1500, 2000, 3000, 4000, 5000]
    assert run["fallback"] == 1000
    assert run["labels"] == ["0.5", "1", "1.5", "2", "1.2"]


@toolchain
def test_a_stored_wait_not_on_the_list_shows_as_itself(run):
    assert run["choices"]["none"] == run["list"]
    assert run["choices"]["listed"] == run["list"]
    assert run["choices"]["unlisted"] == [500, 1000, 1200, 1500, 2000, 3000, 4000, 5000]
    assert run["choices"]["junk"] == run["list"]


@toolchain
def test_the_list_fits_the_backends_range(run):
    from custom_components.hair.const import (
        AFTER_OFF_GAP_MS_DEFAULT,
        AFTER_OFF_GAP_MS_MAX,
        AFTER_OFF_GAP_MS_MIN,
    )

    assert run["fallback"] == AFTER_OFF_GAP_MS_DEFAULT
    assert all(AFTER_OFF_GAP_MS_MIN <= ms <= AFTER_OFF_GAP_MS_MAX for ms in run["list"])


@toolchain
def test_the_sentence_is_cut_where_each_language_puts_the_slots(run):
    assert run["parts"]["en"] == [
        {"text": "Send"}, {"slot": "command"}, {"slot": "seconds"},
        {"text": "seconds after Off"},
    ]
    assert run["parts"]["de"] == [
        {"slot": "command"}, {"slot": "seconds"}, {"text": "Sekunden nach Aus senden"},
    ]
    assert run["parts"]["ja"] == [
        {"text": "オフの"}, {"slot": "seconds"}, {"text": "秒後に"},
        {"slot": "command"}, {"text": "を送る"},
    ]


@toolchain
def test_off_is_the_devices_own_off_command(run):
    assert run["own"] == {
        "discrete": "Off", "toggle": "Power", "missing": "Power",
        "none": None, "matrix": None,
    }


@toolchain
def test_the_list_leaves_out_the_devices_own_off(run):
    """A toggle TV's list is Off, then Mute: Power is what Off sends."""
    assert run["pickable"]["toggle"] == ["Mute"]
    assert run["pickable"]["none"] == ["Power", "Mute", "Off"]


@toolchain
def test_a_pick_naming_the_own_off_shows_as_off(run):
    assert run["shown"] == ["", "", "", "Mute", "Mute"]


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def _method(text: str, name: str) -> str:
    start = text.index(name)
    end = text.index("\n    }\n", start)
    return " ".join(text[start:end].split())


def test_the_row_sits_between_the_power_button_rows_and_the_source():
    rows = _method(DIALOG.read_text(encoding="utf-8"), "private _renderPowerRows()")
    order = [
        't("devsettings.power_toggles_row")',
        't("devsettings.wake_with_on_row")',
        "this._renderAfterOff()",
        "<ir-power-source-section",
    ]
    positions = [rows.index(piece) for piece in order]
    assert positions == sorted(positions)


def test_the_sentence_follows_the_checkbox_and_the_lines_follow():
    group = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()")
    order = [
        '<label class="lab" for="after-off"',
        't("devsettings.power_group_confirm_off")',
        'id="after-off"',
        'class="after-off"',
        'sentenceParts(t("devsettings.after_off_sentence"))',
        't("devsettings.after_off_pinned")',
        't("devsettings.after_off_gone")',
    ]
    positions = [group.index(piece) for piece in order]
    assert positions == sorted(positions)
    # One line of help at most: the old "pressed twice" line is gone.
    assert "after_off_help" not in group
    assert "command: this._renderAfterOffCommand()" in group
    assert "seconds: this._renderAfterOffGap()" in group


def test_both_dropdowns_are_greyed_while_unticked():
    text = DIALOG.read_text(encoding="utf-8")
    for name in ("private _renderAfterOffCommand()", "private _renderAfterOffGap()"):
        assert "?disabled=${this._busy || !this._afterOff}" in _method(text, name)


def test_the_command_dropdown_offers_off_first_then_every_command():
    command = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOffCommand()")
    assert '<option value="" ?selected=${this._afterOffCommand === ""}>' in command
    assert 't("devsettings.after_off_default")' in command
    assert (
        "pickableCommands( this.device.commands.map((c) => c.name), this._ownOff(), )"
        in command
    )


def test_the_wait_dropdown_reads_the_list_and_the_stored_value():
    gap = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOffGap()")
    assert "const stored = this.device.entity_config?.after_off_gap_ms;" in gap
    assert "afterOffGapChoices(stored).map(" in gap
    assert "secondsLabel(ms)" in gap
    assert 'type="number"' not in _method(
        DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()"
    )


def test_the_pinned_line_shows_with_a_pinned_remote_and_nothing_is_greyed():
    group = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()")
    assert "const pinned = this._pinningRemotes().length > 0;" in group
    assert "${pinned ? html`" in group
    assert "?disabled=${pinned" not in _flat(DIALOG)


def test_a_gone_pick_loads_as_off_and_says_so():
    flat = _flat(DIALOG)
    assert (
        "this._afterOffCommand = this.device.after_off_command_gone ? \"\" : "
        "shownPick(afterOff?.after_off_command, this._ownOff());"
    ) in flat
    group = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()")
    assert (
        'this.device.after_off_command_gone === true && this._afterOffCommand === ""'
        in group
    )


def test_it_saves_with_the_power_card():
    flat = _flat(DIALOG)
    assert (
        'if (sections.includes("power")) { patch.after_off = this._afterOff; '
        "patch.after_off_command = this._afterOffCommand || null; "
        "patch.after_off_gap_ms = this._afterOffGapMs; }"
    ) in flat
    assert (
        "this._afterOffGapMs = afterOff?.after_off_gap_ms ?? AFTER_OFF_GAP_DEFAULT_MS;"
        in flat
    )


@pytest.mark.parametrize("path", LOCALES, ids=lambda p: p.stem)
def test_every_locale_has_the_strings_and_both_slots(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in KEYS:
        assert data[key].strip(), key
    slots = re.findall(r"\{(\w+)\}", data["devsettings.after_off_sentence"])
    assert sorted(slots) == ["command", "seconds"]


@pytest.mark.parametrize("path", LOCALES, ids=lambda p: p.stem)
def test_the_strings_the_sentence_replaced_are_gone(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in RETIRED:
        assert key not in data, key
    assert not any(key in DIALOG.read_text(encoding="utf-8") for key in RETIRED)


def test_the_english_wording():
    en = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
    assert en["devsettings.power_group_confirm_off"] == "Confirm off"
    assert en["devsettings.after_off_default"] == "Off"
    assert en["devsettings.after_off_help"] == "For devices that need Off pressed twice."
    assert en["devsettings.after_off_sentence"] == "Send {command} {seconds} seconds after Off"


def test_the_english_pinned_line_and_the_readme_agree():
    en = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
    assert en["devsettings.after_off_pinned"] == PINNED_LINE
    assert PINNED_LINE in README.read_text(encoding="utf-8")
