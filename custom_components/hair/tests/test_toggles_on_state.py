"""Toggles that respect the state, and fan steps that match the presses.

- Mute and Oscillate send their toggle only when the entity is not
  already where it is asked to be, as power already does.
- A fan driven by Speed Up and Down offers as many speeds as it has
  (``fan_speed_steps``, four when unset), so each slider step is one
  press.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.hair.const import CommandCategory, CommandSource, DeviceType
from custom_components.hair.fan import HAIRFanEntity
from custom_components.hair.media_player import HAIRMediaPlayerEntity
from custom_components.hair.models import EntityConfig, IRCommand, IRDevice
from custom_components.hair.send_signal import DeviceSent


def _device(device_type, names, mapping, **config):
    commands = [
        IRCommand(
            id=f"c{i}", name=name, category=CommandCategory.CUSTOM,
            source=CommandSource.CAPTURED, protocol="NEC", code="0x1234",
        )
        for i, name in enumerate(names)
    ]
    return IRDevice(
        id="dev-1", name="Probe", device_type=device_type,
        emitter_entity_ids=["infrared.blaster"], commands=commands,
        entity_config=EntityConfig(command_mapping=dict(mapping), **config),
    )


def _manager():
    manager = MagicMock()
    manager.async_send_command = AsyncMock()
    return manager


def _live(entity):
    entity.async_write_ha_state = MagicMock()
    entity.hass = MagicMock()
    return entity


def _sent_ids(manager):
    return [call.args[1] for call in manager.async_send_command.await_args_list]


def _heard(device, command_id, name):
    return DeviceSent(
        device_id=device.id, command_id=command_id, command_name=name, origin="button",
    )


# --- Mute and Oscillate: toggles that respect the state ---------------------


@pytest.mark.parametrize(("muted", "asked", "sends"), [
    (False, True, True),
    (True, False, True),
    (True, True, False),
    (False, False, False),
])
def test_mute_sends_only_to_change(muted, asked, sends):
    device = _device(DeviceType.MEDIA_PLAYER, ["Mute"], {"mute": "Mute"})
    manager = _manager()
    player = _live(HAIRMediaPlayerEntity(device, manager))
    player._is_muted = muted
    asyncio.run(player.async_mute_volume(asked))
    assert _sent_ids(manager) == (["c0"] if sends else [])
    assert player.is_volume_muted is asked


@pytest.mark.parametrize(("oscillating", "asked", "sends"), [
    (False, True, True),
    (True, False, True),
    (True, True, False),
    (False, False, False),
])
def test_oscillate_sends_only_to_change(oscillating, asked, sends):
    device = _device(DeviceType.FAN, ["Osc"], {"oscillate": "Osc"})
    manager = _manager()
    fan = _live(HAIRFanEntity(device, manager))
    fan._oscillating = oscillating
    asyncio.run(fan.async_oscillate(asked))
    assert _sent_ids(manager) == (["c0"] if sends else [])
    assert fan.oscillating is asked


def test_a_pressed_mute_still_flips_the_state():
    """A handset or button press is a toggle that went out: it flips."""
    device = _device(DeviceType.MEDIA_PLAYER, ["Mute"], {"mute": "Mute"})
    player = _live(HAIRMediaPlayerEntity(device, _manager()))
    player._state = "on"
    player._handle_device_sent(_heard(device, "c0", "Mute"))
    assert player.is_volume_muted is True


# --- Fan driven by Speed Up and Down ----------------------------------------

_UP_DOWN = {"power_toggle": "Power", "speed_up": "Up", "speed_down": "Down"}


def _up_down_fan(manager=None, **config):
    device = _device(DeviceType.FAN, ["Power", "Up", "Down"], _UP_DOWN, **config)
    return device, _live(HAIRFanEntity(device, manager or _manager()))


def test_an_up_down_fan_has_four_speeds_when_unset():
    _, fan = _up_down_fan()
    assert fan.speed_count == 4


def test_an_up_down_fan_reads_its_speed_count():
    _, fan = _up_down_fan(fan_speed_steps=3)
    assert fan.speed_count == 3


def test_one_slider_step_is_one_press():
    manager = _manager()
    _, fan = _up_down_fan(manager)
    fan._is_on = True
    fan._percentage = 0
    asyncio.run(fan.async_set_percentage(50))
    assert _sent_ids(manager) == ["c1", "c1"]
    assert fan.percentage == 50
    manager.async_send_command.reset_mock()
    asyncio.run(fan.async_set_percentage(25))
    assert _sent_ids(manager) == ["c2"]
    assert fan.percentage == 25


def test_three_speeds_land_on_thirds():
    manager = _manager()
    _, fan = _up_down_fan(manager, fan_speed_steps=3)
    fan._is_on = True
    fan._percentage = 0
    asyncio.run(fan.async_set_percentage(67))
    assert _sent_ids(manager) == ["c1", "c1"]
    assert fan.percentage == 67


def test_a_heard_speed_up_moves_one_step():
    device, fan = _up_down_fan(fan_speed_steps=3)
    fan._is_on = True
    fan._percentage = 0
    fan._handle_device_sent(_heard(device, "c1", "Up"))
    assert fan.percentage == 33
    fan._handle_device_sent(_heard(device, "c1", "Up"))
    fan._handle_device_sent(_heard(device, "c1", "Up"))
    fan._handle_device_sent(_heard(device, "c1", "Up"))
    assert fan.percentage == 100


def test_an_old_percentage_between_steps_still_steps_cleanly():
    """A percentage saved by an earlier build (30, on a 10-step slider)
    moves to the nearest step and on from there."""
    device, fan = _up_down_fan()
    fan._is_on = True
    fan._percentage = 30
    fan._handle_device_sent(_heard(device, "c1", "Up"))
    assert fan.percentage == 50


def test_named_speeds_still_win_over_the_count():
    device = _device(
        DeviceType.FAN, ["S1", "S2", "S3", "Up"],
        {"speed_1": "S1", "speed_2": "S2", "speed_3": "S3", "speed_up": "Up"},
        fan_speed_steps=5,
    )
    assert HAIRFanEntity(device, _manager()).speed_count == 3


# --- The Speeds row for a Speed Up and Down fan (device settings) -----------

_FRONTEND = Path(__file__).parent.parent / "frontend"
_TSC = _FRONTEND / "node_modules" / ".bin" / "tsc"
_toolchain = pytest.mark.skipif(
    not _TSC.exists() or shutil.which("node") is None,
    reason="frontend toolchain not installed (node_modules / node)",
)

_DRIVER = """
import { hasSpeedSteps } from "./speed-cycle-settings.js";
const fan = (mapping) => ({
    device_type: "fan", entity_config: { platform: "fan", command_mapping: mapping },
});
console.log(JSON.stringify({
    up_down: hasSpeedSteps(fan({ speed_up: "Up", speed_down: "Down" })),
    up_only: hasSpeedSteps(fan({ speed_up: "Up" })),
    with_cycle: hasSpeedSteps(fan({ speed_up: "Up", speed_cycle: "Cycle" })),
    with_named: hasSpeedSteps(fan({ speed_up: "Up", speed_2: "Two" })),
    with_reverse: hasSpeedSteps(fan({ speed_down: "Down", speed_1_reverse: "R1" })),
    empty_named: hasSpeedSteps(fan({ speed_up: "Up", speed_2: "" })),
    none: hasSpeedSteps(fan({ power_toggle: "Power" })),
    not_a_fan: hasSpeedSteps({
        device_type: "light",
        entity_config: { platform: "light", command_mapping: { speed_up: "Up" } },
    }),
}));
"""


@pytest.fixture(scope="module")
def speed_rule(tmp_path_factory):
    out = tmp_path_factory.mktemp("speedstepsjs")
    subprocess.run(
        [
            str(_TSC), "src/speed-cycle-settings.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=_FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(_DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


@_toolchain
def test_the_speeds_row_shows_for_an_up_down_fan_only(speed_rule):
    assert speed_rule == {
        "up_down": True, "up_only": True, "with_cycle": False, "with_named": False,
        "with_reverse": False, "empty_named": True, "none": False, "not_a_fan": False,
    }


def test_the_dialog_saves_the_count_for_an_up_down_fan():
    text = (_FRONTEND / "src" / "ir-device-settings-dialog.ts").read_text(encoding="utf-8")
    sections = text[text.index("export function settingsSections"):]
    sections = sections[: sections.index("return sections;")]
    assert "hasSpeedSteps(device)" in sections
    assert 'sections.push("speed_steps")' in sections
    save = text[text.index("private async _save()"):]
    save = save[: save.index("try {")]
    block = save[save.index('sections.includes("speed_steps")'):]
    assert "patch.fan_speed_steps = speedStepsForSave(this._speedSteps)" in block
    assert 'this._renderSpeedsRow("speed-steps-updown")' in text


def test_a_small_percentage_still_runs_the_fan_at_its_lowest_speed():
    """10% on a four-speed fan rounds to no speed; it is one press."""
    manager = _manager()
    _, fan = _up_down_fan(manager)
    fan._is_on = True
    fan._percentage = 0
    asyncio.run(fan.async_set_percentage(10))
    assert _sent_ids(manager) == ["c1"]
    assert fan.percentage == 25
