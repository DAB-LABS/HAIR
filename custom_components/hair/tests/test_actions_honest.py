"""Controls that tell Home Assistant only what HAIR can do.

- A media player no longer offers an input picker it cannot fill: the
  Source/Input action is the one button that steps to the next input,
  not a list of inputs (GH #377).
- A light with Brightness Up and Down is an on/off light: HAIR cannot
  set or read a level, so a slider would do nothing.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from homeassistant.components.light import ColorMode
from homeassistant.components.media_player import MediaPlayerEntityFeature

from custom_components.hair.const import CommandCategory, CommandSource, DeviceType
from custom_components.hair.light import HAIRLightEntity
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


# --- Media player: no empty input picker ------------------------------------


def test_the_input_button_does_not_offer_an_input_picker():
    device = _device(DeviceType.MEDIA_PLAYER, ["Input"], {"select_source": "Input"})
    features = int(HAIRMediaPlayerEntity(device, _manager()).supported_features)
    assert not features & MediaPlayerEntityFeature.SELECT_SOURCE


def test_the_other_media_features_are_unchanged():
    device = _device(
        DeviceType.MEDIA_PLAYER, ["On", "Off", "Up", "Down", "Mute", "Input"],
        {"turn_on": "On", "turn_off": "Off", "volume_up": "Up",
         "volume_down": "Down", "mute": "Mute", "select_source": "Input"},
    )
    features = int(HAIRMediaPlayerEntity(device, _manager()).supported_features)
    for flag in ("TURN_ON", "TURN_OFF", "VOLUME_STEP", "VOLUME_MUTE"):
        assert features & getattr(MediaPlayerEntityFeature, flag), flag


# --- Light: on and off only --------------------------------------------------


def test_a_light_with_brightness_buttons_is_on_off():
    device = _device(
        DeviceType.LIGHT, ["On", "Off", "Bright", "Dim"],
        {"turn_on": "On", "turn_off": "Off",
         "brightness_up": "Bright", "brightness_down": "Dim"},
    )
    light = HAIRLightEntity(device, _manager())
    assert light.color_mode == ColorMode.ONOFF
    assert light.supported_color_modes == {ColorMode.ONOFF}


def test_turning_the_light_on_still_sends_on():
    device = _device(
        DeviceType.LIGHT, ["On", "Off", "Bright"],
        {"turn_on": "On", "turn_off": "Off", "brightness_up": "Bright"},
    )
    manager = _manager()
    light = _live(HAIRLightEntity(device, manager))
    asyncio.run(light.async_turn_on())
    assert _sent_ids(manager) == ["c0"]
    assert light.is_on is True
