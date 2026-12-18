"""Named inputs on a media player (GH #377).

A command mapped to "Named Input" in the Map action list becomes one of
the media player's inputs in Home Assistant, named as the command is
named: an amplifier's "TV", "CD" and "AUX" commands give an input list
of TV, CD and AUX. Choosing one sends its command. The input shown is
the last one HAIR sent, from anywhere: IR does not confirm the switch.

The inputs are kept in the device's existing ``starred`` list, which a
rename and a delete already carry. Source/Input stays the one button
that steps to the next input; sending it leaves the input unknown.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.exceptions import ServiceValidationError

from custom_components.hair.command_templates import ACTION_OPTIONS
from custom_components.hair.const import DOMAIN, CommandCategory, CommandSource, DeviceType
from custom_components.hair.media_player import HAIRMediaPlayerEntity
from custom_components.hair.models import EntityConfig, IRCommand, IRDevice
from custom_components.hair.send_signal import DeviceSent
from custom_components.hair.websocket_api import ws_update_mapping


def _device(names, mapping=None, starred=None, device_type=DeviceType.MEDIA_PLAYER):
    commands = [
        IRCommand(
            id=f"c{i}", name=name, category=CommandCategory.CUSTOM,
            source=CommandSource.CAPTURED, protocol="NEC", code="0x1234",
        )
        for i, name in enumerate(names)
    ]
    return IRDevice(
        id="dev-1", name="Amp", device_type=device_type,
        emitter_entity_ids=["infrared.blaster"], commands=commands,
        entity_config=EntityConfig(
            command_mapping=dict(mapping or {}), starred=list(starred or []),
        ),
    )


def _player(device):
    manager = MagicMock()
    manager.async_send_command = AsyncMock()
    entity = HAIRMediaPlayerEntity(device, manager)
    entity.async_write_ha_state = MagicMock()
    entity.hass = MagicMock()
    return entity, manager


def _sent(device, index, starred=True):
    command = device.commands[index]
    return DeviceSent(
        device_id=device.id, command_id=command.id, command_name=command.name,
        starred=starred, origin="button",
    )


# --- The entity -------------------------------------------------------------


def test_inputs_are_listed_in_the_command_order():
    device = _device(["Power", "TV", "CD", "AUX"], starred=["AUX", "TV", "CD"])
    player, _ = _player(device)
    assert player.source_list == ["TV", "CD", "AUX"]
    assert int(player.supported_features) & MediaPlayerEntityFeature.SELECT_SOURCE


def test_no_inputs_no_picker():
    player, _ = _player(_device(["Input"], {"select_source": "Input"}))
    assert player.source_list is None
    assert not int(player.supported_features) & MediaPlayerEntityFeature.SELECT_SOURCE


def test_choosing_an_input_sends_it_and_shows_it():
    device = _device(["TV", "CD"], starred=["TV", "CD"])
    player, manager = _player(device)
    asyncio.run(player.async_select_source("CD"))
    assert manager.async_send_command.await_args.args[:2] == ("dev-1", "c1")
    assert player.source == "CD"


def test_an_unknown_input_is_refused():
    player, manager = _player(_device(["TV"], starred=["TV"]))
    with pytest.raises(ServiceValidationError):
        asyncio.run(player.async_select_source("Radio"))
    manager.async_send_command.assert_not_awaited()


def test_a_command_that_is_not_an_input_is_refused_by_name():
    """CD is a command of the device, but not one of its inputs."""
    player, manager = _player(_device(["TV", "CD"], starred=["TV"]))
    with pytest.raises(ServiceValidationError):
        asyncio.run(player.async_select_source("CD"))
    manager.async_send_command.assert_not_awaited()


def test_an_input_sent_from_anywhere_is_shown():
    device = _device(["TV", "CD"], starred=["TV", "CD"])
    player, _ = _player(device)
    player._handle_device_sent(_sent(device, 0))
    assert player.source == "TV"


def test_the_cycling_input_button_leaves_the_input_unknown():
    device = _device(["TV", "Input"], {"select_source": "Input"}, starred=["TV"])
    player, _ = _player(device)
    player._source = "TV"
    player._state = "on"
    player._handle_device_sent(_sent(device, 1, starred=False))
    assert player.source is None


def test_a_renamed_input_drops_the_old_shown_name():
    device = _device(["TV"], starred=["TV"])
    player, _ = _player(device)
    player._source = "Old name"
    assert player.source is None


def test_the_shown_input_comes_back_after_a_restart():
    device = _device(["TV", "CD"], starred=["TV", "CD"])
    player, _ = _player(device)
    player.async_get_last_state = AsyncMock(return_value=SimpleNamespace(
        state="on", attributes={"source": "CD"},
    ))
    asyncio.run(player._async_restore_state())
    assert player.source == "CD"


# --- The Map action list ----------------------------------------------------


def test_named_input_is_offered_on_a_media_player_only():
    assert "input" in [k for k, _ in ACTION_OPTIONS[DeviceType.MEDIA_PLAYER]]
    for device_type, options in ACTION_OPTIONS.items():
        if device_type != DeviceType.MEDIA_PLAYER:
            assert "input" not in [k for k, _ in options]


def _ws(device):
    manager = MagicMock()
    manager.get_device = lambda device_id: device if device_id == device.id else None
    manager.async_update_device = AsyncMock()
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry-1": {"device_manager": manager}}}
    return hass, manager


def _map(device, command_name, action_key):
    hass, _manager = _ws(device)
    connection = MagicMock()
    asyncio.run(ws_update_mapping(hass, connection, {
        "id": 1, "type": "hair/device/update-mapping", "device_id": device.id,
        "command_name": command_name, "action_key": action_key,
    }))
    connection.send_error.assert_not_called()
    return connection.send_result.call_args.args[1]


def test_mapping_named_input_stars_the_command():
    device = _device(["TV", "CD"], {"select_source": "TV"})
    result = _map(device, "tv", "input")
    assert device.entity_config.starred == ["TV"]
    assert "input" not in device.entity_config.command_mapping
    assert "select_source" not in device.entity_config.command_mapping
    assert result["starred"] == ["TV"]


def test_many_commands_can_each_be_an_input():
    device = _device(["TV", "CD"])
    _map(device, "TV", "input")
    _map(device, "CD", "input")
    assert device.entity_config.starred == ["TV", "CD"]


def test_another_action_or_clear_unstars_it():
    device = _device(["TV", "CD"], starred=["TV", "CD"])
    _map(device, "TV", "play")
    _map(device, "CD", None)
    assert device.entity_config.starred == []
    assert device.entity_config.command_mapping == {"play": "TV"}


def test_an_ac_star_is_not_touched_by_mapping():
    device = _device(["Sleep"], starred=["Sleep"], device_type=DeviceType.AC)
    _map(device, "Sleep", "turn_on")
    assert device.entity_config.starred == ["Sleep"]


# --- The device page --------------------------------------------------------


def test_the_device_page_shows_a_named_input_as_its_action():
    from pathlib import Path

    src = (
        Path(__file__).parent.parent / "frontend" / "src" / "ir-device-detail.ts"
    ).read_text(encoding="utf-8")
    assert 'const NAMED_INPUT_KEY = "input";' in src
    current = src[src.index("private _getCurrentActionKey("):]
    assert current.index("_isNamedInput(commandName)") < current.index("command_mapping")
    label = src[src.index("private _getActionLabel("):]
    assert label.index("_isNamedInput(commandName)") < label.index("command_mapping")
    select = src[src.index("private async _selectAction("):]
    select = select[: select.index("this._flash(")]
    assert "starred: result.starred" in select


# --- A type change -----------------------------------------------------------


def _change_type(device, new_type):
    from custom_components.hair.websocket_api import ws_update_device

    hass, _manager = _ws(device)
    connection = MagicMock()
    asyncio.run(ws_update_device(hass, connection, {
        "id": 2, "type": "hair/device/update", "device_id": device.id,
        "device_type": new_type,
    }))
    return connection


@pytest.mark.parametrize(("old", "new"), [
    (DeviceType.MEDIA_PLAYER, DeviceType.AC),
    (DeviceType.AC, DeviceType.MEDIA_PLAYER),
    (DeviceType.MEDIA_PLAYER, DeviceType.FAN),
])
def test_the_starred_list_does_not_cross_a_type_change(old, new):
    device = _device(["TV", "CD"], starred=["TV", "CD"], device_type=old)
    _change_type(device, str(new))
    assert device.device_type == new
    assert device.entity_config.starred == []


def test_an_unchanged_type_keeps_the_list():
    device = _device(["TV"], starred=["TV"])
    _change_type(device, "media_player")
    assert device.entity_config.starred == ["TV"]
