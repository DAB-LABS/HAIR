"""The Power card's "How the unit turns off" group: the after-off command.

The rules live in ``after-off-settings.ts``, transpiled with the repo's
own TypeScript and run under node in the house pattern; the dialog is a
lit component node cannot render, so its wiring is checked by reading
the source. The node half is SKIPPED when the frontend toolchain is not
installed; the source half always runs.

What the group is: a tick, a line saying what it is for, a line when a
Remote is pinned to the Device (relayed presses go out once, as heard;
the setting is never greyed), and, while ticked, the second command
(the device's own Off first and by default) and the wait in seconds. A
picked command that is gone reads as Off, with a line saying so.
"""
from __future__ import annotations

import json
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
    "devsettings.power_group_turns_off",
    "devsettings.after_off_label",
    "devsettings.after_off_help",
    "devsettings.after_off_pinned",
    "devsettings.after_off_command",
    "devsettings.after_off_default",
    "devsettings.after_off_gap",
    "devsettings.after_off_gone",
)
PINNED_LINE = "Presses relayed from a pinned Remote are sent once, as heard."

toolchain = pytest.mark.skipif(
    not TSC.exists() or shutil.which("node") is None,
    reason="frontend toolchain not installed (node_modules / node)",
)

DRIVER = """
import {
    AFTER_OFF_GAP_DEFAULT_MS, AFTER_OFF_GAP_MAX_MS, AFTER_OFF_GAP_MIN_MS,
    afterOffGapMsForSave, afterOffGapShown,
} from "./after-off-settings.js";

const saves = {};
for (const raw of ["", "x", "1", "1.5", " 2 ", "0.25", "0.1", "0", "-3", "5", "9", "1.04"]) {
    saves[raw] = afterOffGapMsForSave(raw);
}
console.log(JSON.stringify({
    saves,
    shown: [afterOffGapShown(undefined), afterOffGapShown(1500), afterOffGapShown(200)],
    range: [AFTER_OFF_GAP_MIN_MS, AFTER_OFF_GAP_DEFAULT_MS, AFTER_OFF_GAP_MAX_MS],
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
def test_the_gap_saves_as_whole_tenths_held_to_the_range(run):
    assert run["saves"] == {
        "": 1000, "x": 1000, "1": 1000, "1.5": 1500, " 2 ": 2000,
        "0.25": 300, "0.1": 200, "0": 200, "-3": 200, "5": 5000, "9": 5000,
        "1.04": 1000,
    }
    assert run["shown"] == ["1", "1.5", "0.2"]


@toolchain
def test_the_range_is_the_backends(run):
    from custom_components.hair.const import (
        AFTER_OFF_GAP_MS_DEFAULT,
        AFTER_OFF_GAP_MS_MAX,
        AFTER_OFF_GAP_MS_MIN,
    )

    assert run["range"] == [
        AFTER_OFF_GAP_MS_MIN, AFTER_OFF_GAP_MS_DEFAULT, AFTER_OFF_GAP_MS_MAX,
    ]


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def _method(text: str, name: str) -> str:
    start = text.index(name)
    end = text.index("\n    }\n", start)
    return " ".join(text[start:end].split())


def test_the_group_sits_between_turns_on_and_power_state():
    card = _method(DIALOG.read_text(encoding="utf-8"), "private _renderPowerCard()")
    order = [
        't("devsettings.power_group_turns_on")',
        "this._renderAfterOff()",
        't("devsettings.power_group_state")',
        "<ir-power-source-section",
    ]
    positions = [card.index(piece) for piece in order]
    assert positions == sorted(positions)


def test_the_group_reads_in_order():
    group = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()")
    order = [
        't("devsettings.power_group_turns_off")',
        't("devsettings.after_off_label")',
        't("devsettings.after_off_help")',
        't("devsettings.after_off_pinned")',
        't("devsettings.after_off_command")',
        't("devsettings.after_off_default")',
        't("devsettings.after_off_gone")',
        't("devsettings.after_off_gap")',
    ]
    positions = [group.index(piece) for piece in order]
    assert positions == sorted(positions)


def test_the_pinned_line_shows_with_a_pinned_remote_and_nothing_is_greyed():
    group = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()")
    assert "const pinned = this._pinningRemotes().length > 0;" in group
    assert "${pinned ? html`" in group
    # Disabled only while saving, never by a pin.
    assert group.count("?disabled=${this._busy}") == 3
    assert "pinned ?" in group and "?disabled=${pinned" not in group


def test_the_picker_offers_off_first_then_every_command():
    group = _method(DIALOG.read_text(encoding="utf-8"), "private _renderAfterOff()")
    assert '<option value="" ?selected=${this._afterOffCommand === ""}>' in group
    assert "this.device.commands.map(" in group
    assert "this._afterOff ? html`" in group


def test_a_gone_pick_loads_as_off_and_says_so():
    flat = _flat(DIALOG)
    assert (
        "this._afterOffCommand = this.device.after_off_command_gone ? \"\" : "
        "(afterOff?.after_off_command ?? \"\");"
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
        "patch.after_off_gap_ms = afterOffGapMsForSave(this._afterOffGap); }"
    ) in flat


@pytest.mark.parametrize("path", LOCALES, ids=lambda p: p.stem)
def test_every_locale_has_the_eight_strings(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in KEYS:
        assert data[key].strip(), key


def test_the_english_pinned_line_and_the_readme_agree():
    en = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
    assert en["devsettings.after_off_pinned"] == PINNED_LINE
    assert PINNED_LINE in README.read_text(encoding="utf-8")
