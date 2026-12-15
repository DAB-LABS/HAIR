"""Device and Remote Settings as one plain list.

- Nothing folds: every setting a device has is on screen, one row each,
  its label on the left and its control on the right, under small grey
  group headings in one order: Power, Room sensors, Speed cycle, Cover,
  Pinned remotes, then More (Make a Remote), then the footer.
- A group a device does not get stays in the DOM, hidden.
- A validation problem shows under the row it is about.
- One control size and greys only: no accent, no hex colour in the
  shared styles, one chevron. Save keeps its green.
- Below 400 px wide a row's label goes above its control.
- The Remote's dialog has the same list: Power, Cover, then More.

Source pins; the dialogs are Lit elements with no node driver.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

COMPONENT = Path(__file__).parent.parent
SRC = COMPONENT / "frontend" / "src"
LOCALES = SRC / "locales"

DIALOG = "ir-device-settings-dialog.ts"
REMOTE = "ir-trigger-remote-settings-dialog.ts"
STYLES = "settings-section-styles.ts"
POWER = "ir-power-source-section.ts"


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def _method(text: str, name: str) -> str:
    body = text[text.index(name):]
    return body[: body.index("\n    }\n")]


def _flat(text: str) -> str:
    return " ".join(text.split())


class TestOneList:
    def test_the_groups_come_in_one_order(self):
        body = _method(_read(DIALOG), "private _renderBody()")
        order = [
            body.index('<div class="list">'),
            body.index('class="group-power"'),
            body.index('class="group-climate"'),
            body.index('class="group-speed-cycle"'),
            body.index('class="group-cover"'),
            body.index('class="group-relay"'),
            body.index('class="group-more"'),
            body.index('class="dialog-actions"'),
        ]
        assert order == sorted(order)

    def test_each_group_has_its_heading(self):
        body = _method(_read(DIALOG), "private _renderBody()")
        for key in (
            "power_title",
            "room_sensors_label",
            "speed_cycle_section_label",
            "cover_title",
            "relay_section_label",
            "more_label",
        ):
            assert f'<div class="grp">${{t("devsettings.{key}")}}</div>' in body, key

    def test_a_group_the_device_does_not_get_stays_hidden(self):
        text = _read(DIALOG)
        body = _method(text, "private _renderBody()")
        for key in ("power", "climate", "speed_cycle", "cover", "relay"):
            assert f'?hidden=${{!this._shows("{key}")}}' in _flat(body), key
        shows = _method(text, "private _shows(")
        assert 'if (key === "relay") return this._showsRelay();' in shows
        assert "return settingsSections(this.device).includes(key);" in shows

    def test_nothing_folds(self):
        for name in (DIALOG, REMOTE):
            text = _read(name)
            for gone in (
                "_renderCard(",
                "_toggleCard",
                "CARD_ORDER",
                "card-head",
                "aria-expanded",
                "_powerOpen",
                "_coverOpen",
                "_problemCard",
            ):
                assert gone not in text, (name, gone)

    def test_the_remote_has_the_same_list(self):
        text = _read(REMOTE)
        order = [
            text.index('<div class="list">'),
            text.index('class="group-power"'),
            text.index('class="group-cover"'),
            text.index('class="group-more"'),
            text.index('class="dialog-actions"'),
        ]
        assert order == sorted(order)
        assert "?hidden=${!this._hasPower}" in text
        assert "?hidden=${!this._hasCover}" in text
        assert "settingsSectionStyles," in text


class TestTheRows:
    def test_the_power_rows_in_order(self):
        power = _method(_read(DIALOG), "private _renderPowerRows()")
        order = [
            power.index('t("devsettings.power_toggles_row")'),
            power.index('t("devsettings.wake_with_on_row")'),
            power.index("this._renderAfterOff()"),
            power.index("<ir-power-source-section"),
        ]
        assert order == sorted(order)
        assert "this.device.matrix" in power
        assert "this._showsWakeWithOn()" in power

    def test_a_tick_row_is_labelled_by_its_label_and_its_words(self):
        tick = _flat(_method(_read(DIALOG), "private _tickRow("))
        assert '<label class="lab" for=${id}>${label}</label>' in tick
        assert '<label class="tick">' in tick
        assert 'type="checkbox"' in tick

    def test_make_a_remote_is_a_row(self):
        body = _flat(_method(_read(DIALOG), "private _renderBody()"))
        more = body[body.index('class="group-more"'):body.index('class="dialog-actions"')]
        order = [
            more.index('t("devsettings.make_remote_source")'),
            more.index("@click=${this._requestMakeRemote}"),
            more.index('t("devsettings.make_remote_title")'),
            more.index('t("devsettings.make_remote_text")'),
        ]
        assert order == sorted(order)
        remote = _flat(_read(REMOTE))
        more = remote[remote.index('class="group-more"'):remote.index('class="dialog-actions"')]
        order = [
            more.index('t("devsettings.make_device_source")'),
            more.index("@click=${this._requestMakeDevice}"),
            more.index('t("devsettings.make_device_title")'),
            more.index('t("devsettings.make_device_text")'),
        ]
        assert order == sorted(order)

    def test_the_room_sensors_use_the_shared_picker(self):
        climate = _method(_read(DIALOG), "private _renderClimateRows()")
        assert "<ir-sensor-picker" in climate
        assert "<select" not in climate
        assert "this._sensorsOfClass(deviceClass, stored ?? null)" in climate
        assert "renderReadout(this.hass?.states?.[value])" in climate
        assert 't("devsettings.temperature_row")' in climate
        assert 't("devsettings.humidity_row")' in climate


class TestProblemsShowWhereTheyAre:
    def test_the_speed_problem_is_under_its_row(self):
        text = _read(DIALOG)
        # The Speeds row is shared by the speed cycle and the Speed Up
        # and Down section, and carries the problem under it.
        speed = _method(text, "private _renderSpeedsRow(id: string)")
        assert "const problem = this._speedError;" in speed
        assert '<p class="help err" role="alert">${problem}</p>' in speed
        cycle = _method(text, "private _renderSpeedCycleRows()")
        assert 'this._renderSpeedsRow("speed-steps")' in cycle
        validation = _method(text, "private get _validationError()")
        assert validation.index("this._speedError") < validation.index(
            "this._power?.validationError"
        )

    def test_the_threshold_problem_is_under_the_thresholds(self):
        render = _method(_read(POWER), "render() {")
        assert "const problem = this.validationError;" in render
        assert render.index('t("devsettings.on_above_row")') < render.index(
            '<p class="help err" role="alert">${problem}</p>'
        )

    def test_save_waits_for_a_clean_form(self):
        for name in (DIALOG, REMOTE):
            text = _flat(_read(name))
            assert "!!this._validationError" in text or "!!problem" in text, name


class TestGreysAndOneControl:
    def test_no_accent_is_left(self):
        assert "SECTION_ACCENT" not in _read("hair-colors.ts")
        for path in SRC.glob("*.ts"):
            text = path.read_text(encoding="utf-8")
            assert "--section-accent" not in text, path.name
            assert "sectionAccentHost" not in text, path.name

    def test_the_shared_styles_have_no_colour_values(self):
        styles = _read(STYLES)
        assert not re.findall(r"#[0-9a-fA-F]{3,6}\b", styles)
        assert "rgb" not in styles

    def test_one_chevron(self):
        styles = _read(STYLES)
        assert styles.count("data:image/svg+xml") == 1
        assert "background-color: var(--secondary-text-color);" in styles

    def test_one_control_size(self):
        styles = _read(STYLES)
        assert "--settings-ctl-height: 26px;" in styles
        assert "--settings-ctl-font: 12.5px;" in styles
        picker = _read("ir-sensor-picker.ts")
        assert "height: var(--settings-ctl-height);" in picker
        assert "font-size: var(--settings-ctl-font);" in picker

    def test_save_keeps_its_green_and_the_rest_is_grey(self):
        for name in (DIALOG, REMOTE):
            text = _read(name)
            colours = set(re.findall(r"#[0-9a-fA-F]{3,6}\b", text.split("static styles", 1)[1]))
            assert colours == {"#3f8a4b", "#fff"}, name
            for gone in ("#e65100", "#43a047"):
                assert gone not in text, (name, gone)

    def test_a_narrow_dialog_stacks_the_label(self):
        styles = _flat(_read(STYLES))
        assert "container-type: inline-size;" in styles
        assert (
            "@container (max-width: 400px) { .rowc { grid-template-columns: minmax(0, 1fr);"
            in styles
        )

    def test_the_rule_is_written_down(self):
        head = _flat(_read(STYLES).split("*/", 1)[0])
        assert "THE RULE. Nothing folds." in head
        assert "ONE CONTROL." in head
        assert "COLOUR. Greys only" in head


WORDS = {
    "devsettings.room_sensors_label": "Room sensors",
    "devsettings.power_toggles_row": "One Power button",
    "devsettings.power_toggles_text": "turns it on and off",
    "devsettings.wake_with_on_row": "Wake with On",
    "devsettings.wake_with_on_text": "before a mode or temperature",
    "devsettings.power_group_state": "Power state",
    "devsettings.power_source_none_help": "Without one, HAIR sets power state by last command.",
    "devsettings.power_source_none_help_remote": (
        "Without one, HAIR sets power state by the last press it hears."
    ),
    "devsettings.off_below_row": "Off below",
    "devsettings.on_above_row": "On above",
    "devsettings.power_settle_label": "Power settle",
    "devsettings.power_settle_text": "seconds, then the source wins",
    "devsettings.readout_state": "now {value}",
    "devsettings.temperature_row": "Temperature",
    "devsettings.humidity_row": "Humidity",
    "devsettings.speeds_row": "Speeds",
    "devsettings.speed_off_row": "Off is a speed",
    "devsettings.speed_cycle_drift_short": (
        "HAIR counts presses; turn the fan off and on if it drifts."
    ),
    "devsettings.cover_class_help_short": (
        "Changes only its icon and words, such as open and closed."
    ),
    "devsettings.more_label": "More",
    "devsettings.make_remote_source": "Commands",
    "devsettings.make_remote_text": "from this device's commands",
    "devsettings.make_device_source": "Triggers",
    "devsettings.make_device_text": "from this remote's triggers",
}


class TestTheWords:
    def test_english(self):
        en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        for key, value in WORDS.items():
            assert en[key] == value, key

    @pytest.mark.parametrize("path", sorted(LOCALES.glob("*.json")), ids=lambda p: p.stem)
    def test_every_locale(self, path):
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in WORDS:
            assert data.get(key, "").strip(), key
            assert "—" not in data[key], key
        assert data["devsettings.readout_state"].count("{value}") == 1
        assert "devsettings.power_source_label" not in data

    def test_every_key_is_used(self):
        text = "".join(
            _read(name)
            for name in (DIALOG, REMOTE, POWER, "ir-cover-class-field.ts", "ir-sensor-picker.ts")
        )
        for key in WORDS:
            assert f'"{key}"' in text, key
