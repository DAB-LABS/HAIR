"""Auto-map fills free keys only, and runs again on a type change.

A name maps only to a key its type offers, so a device made with the
wrong type (the add and assign dialogs start at Media Player) stores
nothing for "Speed 3" or "Oscillate". Changing the type reads the
commands' names again, into the new type's free keys.

Auto-map never takes a key someone mapped, and never gives a command a
second key: the Map action menu keeps one action per command.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.hair.const import DOMAIN, DeviceType
from custom_components.hair.device_manager import DeviceManager, auto_map_feature
from custom_components.hair.models import IRCommand, IRDevice


def _manager() -> DeviceManager:
    return DeviceManager.__new__(DeviceManager)


def _device(device_type, names, mapping=None) -> IRDevice:
    device = IRDevice(name="Test", device_type=device_type)
    manager = _manager()
    for name in names:
        command = IRCommand(name=name)
        device.add_command(command)
        manager._auto_map_command(device, command)
    if mapping is not None:
        device.entity_config.command_mapping.update(mapping)
    return device


def _retype(device, new_type) -> dict[str, str]:
    device.device_type = new_type
    _manager().auto_map_for_type(device)
    return device.entity_config.command_mapping


class TestATypeChange:
    def test_tv_to_fan_maps_the_fan_names(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Power", "Speed 3", "Oscillate", "Volume Up"])
        assert device.entity_config.command_mapping == {
            "power_toggle": "Power", "volume_up": "Volume Up",
        }
        assert _retype(device, DeviceType.FAN) == {
            "power_toggle": "Power", "volume_up": "Volume Up",
            "speed_3": "Speed 3", "oscillate": "Oscillate",
        }

    def test_fan_to_tv_maps_the_tv_names(self):
        device = _device(DeviceType.FAN, ["Power", "Speed 3", "Volume Up", "Up"])
        assert device.entity_config.command_mapping == {
            "power_toggle": "Power", "speed_3": "Speed 3",
        }
        assert _retype(device, DeviceType.MEDIA_PLAYER) == {
            "power_toggle": "Power", "speed_3": "Speed 3",
            "volume_up": "Volume Up", "navigate_up": "Up",
        }

    def test_other_to_fan_keeps_what_other_mapped(self):
        device = _device(DeviceType.OTHER, ["Speed 3", "Volume Up"])
        before = dict(device.entity_config.command_mapping)
        assert before == {"speed_3": "Speed 3", "volume_up": "Volume Up"}
        assert _retype(device, DeviceType.FAN) == before

    def test_fan_to_other_maps_everything_free(self):
        device = _device(DeviceType.FAN, ["Speed 3", "Volume Up"])
        assert _retype(device, DeviceType.OTHER) == {
            "speed_3": "Speed 3", "volume_up": "Volume Up",
        }

    def test_tv_to_ac_registers_modes_and_presets(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Mode: Cool", "Fan: High", "Temp 24"])
        assert device.entity_config.command_mapping == {}
        mapping = _retype(device, DeviceType.AC)
        assert mapping == {
            "mode_cool": "Mode: Cool", "fan_high": "Fan: High", "temp_24": "Temp 24",
        }
        assert device.entity_config.hvac_modes == ["cool"]
        assert device.entity_config.fan_modes == ["high"]
        assert device.entity_config.temperature_presets == [24]

    def test_a_key_mapped_by_hand_stays(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Speed 3", "Fast"], {"speed_3": "Fast"})
        assert _retype(device, DeviceType.FAN)["speed_3"] == "Fast"
        assert "Speed 3" not in device.entity_config.command_mapping.values()

    def test_only_the_new_types_keys_count_as_held(self):
        # Up, Down and Stop hold a TV's keys, which a screen does not
        # read, so on a screen they are free to take the cover's own.
        device = _device(DeviceType.MEDIA_PLAYER, ["Up", "Down", "Stop"])
        assert device.entity_config.command_mapping == {
            "navigate_up": "Up", "navigate_down": "Down", "stop": "Stop",
        }
        assert _retype(device, DeviceType.SCREEN) == {
            "navigate_up": "Up", "navigate_down": "Down", "stop": "Stop",
            "open_cover": "Up", "close_cover": "Down", "stop_cover": "Stop",
        }

    def test_a_command_holding_a_key_of_the_new_type_keeps_it(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Power"])
        device.entity_config.command_mapping = {"turn_on": "Power"}
        assert _retype(device, DeviceType.FAN) == {"turn_on": "Power"}


class TestFreeKeysOnly:
    def test_adding_a_command_never_takes_a_mapped_key(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Louder"], {"volume_up": "Louder"})
        command = IRCommand(name="Vol+")
        device.add_command(command)
        _manager()._auto_map_command(device, command)
        assert device.entity_config.command_mapping == {"volume_up": "Louder"}

    def test_a_key_whose_command_is_gone_is_free(self):
        device = _device(DeviceType.MEDIA_PLAYER, [], {"volume_up": "Gone"})
        command = IRCommand(name="Volume Up")
        device.add_command(command)
        _manager()._auto_map_command(device, command)
        assert device.entity_config.command_mapping == {"volume_up": "Volume Up"}

    def test_a_command_gets_one_key(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Power"])
        device.entity_config.command_mapping = {"turn_on": "Power"}
        _manager()._auto_map_command(device, device.commands[0])
        assert device.entity_config.command_mapping == {"turn_on": "Power"}

    def test_the_first_of_two_names_for_one_key_keeps_it(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Power", "Power Toggle"])
        assert device.entity_config.command_mapping == {"power_toggle": "Power"}


class TestTheUpdateDoor:
    def _update(self, device, new_type):
        from custom_components.hair.websocket_api import ws_update_device

        manager = MagicMock()
        manager.get_device = lambda device_id: device if device_id == device.id else None
        manager.async_update_device = AsyncMock()
        manager.auto_map_for_type = MagicMock(side_effect=_manager().auto_map_for_type)
        hass = MagicMock()
        hass.data = {DOMAIN: {"entry-1": {"device_manager": manager}}}
        connection = MagicMock()
        asyncio.run(ws_update_device(hass, connection, {
            "id": 1, "type": "hair/device/update", "device_id": device.id,
            "device_type": str(new_type),
        }))
        connection.send_error.assert_not_called()
        return manager

    def test_a_type_change_maps_in_the_same_save(self):
        device = _device(DeviceType.MEDIA_PLAYER, ["Speed 3"])
        manager = self._update(device, DeviceType.FAN)
        manager.auto_map_for_type.assert_called_once_with(device)
        assert device.entity_config.command_mapping == {"speed_3": "Speed 3"}
        manager.async_update_device.assert_awaited()

    def test_the_same_type_maps_nothing(self):
        device = _device(DeviceType.FAN, ["Speed 3"])
        manager = self._update(device, DeviceType.FAN)
        manager.auto_map_for_type.assert_not_called()


class TestNamesLeftOut:
    @pytest.mark.parametrize(
        "name", ["Ch Prev", "CH PREV", "Ch_prev", "ch-prev", "Start", "START", "Bas", "BAS"],
    )
    def test_unmapped_on_every_type(self, name):
        for device_type in (DeviceType.MEDIA_PLAYER, DeviceType.OTHER, None):
            assert auto_map_feature(name, device_type) is None, (name, device_type)

    def test_bas_is_still_down_on_a_screen(self):
        assert auto_map_feature("Bas", DeviceType.SCREEN) == "close_cover"

    def test_ch_next_still_maps(self):
        assert auto_map_feature("Ch_next", DeviceType.MEDIA_PLAYER) == "channel_up"

    def test_the_localized_home_words_still_map(self):
        assert auto_map_feature("Startseite", DeviceType.MEDIA_PLAYER) == "home"
        assert auto_map_feature("Accueil", DeviceType.MEDIA_PLAYER) == "home"
