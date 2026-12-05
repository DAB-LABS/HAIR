"""The Power group's wake row (GH #323), pinned in the source, so it
runs without the frontend toolchain.

The row shows only for a matrix whose file has an "on" code, and not
while "One Power button" is ticked. A matrix device's Power group opens
with its Power button rows; every device then has Confirm off (the
after-off command, test_after_off_panel.py) and the source rows.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "frontend" / "src"
DIALOG = SRC / "ir-device-settings-dialog.ts"
LOCALES = sorted((SRC / "locales").glob("*.json"))
KEYS = (
    "devsettings.power_toggles_row",
    "devsettings.power_toggles_text",
    "devsettings.wake_with_on_row",
    "devsettings.wake_with_on_text",
)


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def _method(text: str, name: str) -> str:
    start = text.index(name)
    end = text.index("\n    }\n", start)
    return " ".join(text[start:end].split())


def test_the_tick_shows_only_with_an_on_code_and_no_power_button():
    shows = _method(DIALOG.read_text(encoding="utf-8"), "private _showsWakeWithOn()")
    assert "this.device.matrix?.has_on === true && !this._powerToggles" in shows


def test_absent_reads_as_ticked_and_it_saves_only_with_an_on_code():
    flat = _flat(DIALOG)
    assert "this._wakeWithOn = this.device.entity_config?.wake_with_on !== false;" in flat
    assert (
        "if (this.device.matrix?.has_on) { patch.wake_with_on = this._wakeWithOn; }"
        in flat
    )


def test_the_rows_come_in_order():
    rows = _method(DIALOG.read_text(encoding="utf-8"), "private _renderPowerRows()")
    order = [
        "${this.device.matrix",
        't("devsettings.power_toggles_row")',
        't("devsettings.power_toggles_text")',
        "${this._showsWakeWithOn()",
        't("devsettings.wake_with_on_row")',
        't("devsettings.wake_with_on_text")',
        "<ir-power-source-section",
    ]
    positions = [rows.index(piece) for piece in order]
    assert positions == sorted(positions)
    assert "<h3" not in rows


def test_no_new_colour_values():
    rows = _method(DIALOG.read_text(encoding="utf-8"), "private _tickRow(")
    assert "#" not in rows and "rgb" not in rows


@pytest.mark.parametrize("path", LOCALES, ids=lambda p: p.stem)
def test_every_locale_has_the_strings(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in KEYS:
        assert data[key].strip(), key


def test_the_english_words():
    data = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
    assert data["devsettings.wake_with_on_row"] == "Wake with On"
    assert data["devsettings.wake_with_on_text"] == "before a mode or temperature"
