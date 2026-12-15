"""Every action in the Map action list does something in Home Assistant.

An action the device's own HA entity has no control for (Up, Menu,
Fast Forward, Timer and so on) lands on the device's ``remote`` entity:
``remote.send_command`` takes the action's key, or the name a remote
card uses for the same key, as well as a command's own name. So a card
set to a generic IR remote drives a HAIR TV without renaming anything.

The command's own button entity takes the action's icon.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hair.button import HAIRButtonEntity
from custom_components.hair.command_templates import (
    ACTION_ICONS,
    ACTION_OPTIONS,
    REMOTE_KEY_ALIASES,
)
from custom_components.hair.const import CommandCategory, CommandSource, DeviceType
from custom_components.hair.models import EntityConfig, IRCommand, IRDevice
from custom_components.hair.remote import HAIRRemoteEntity


def _device(names, mapping, device_type=DeviceType.MEDIA_PLAYER):
    commands = [
        IRCommand(
            id=f"c{i}", name=name, category=CommandCategory.CUSTOM,
            source=CommandSource.CAPTURED, protocol="NEC", code="0x1234",
        )
        for i, name in enumerate(names)
    ]
    return IRDevice(
        id="dev-1", name="Living TV", device_type=device_type,
        emitter_entity_ids=["infrared.blaster"], commands=commands,
        entity_config=EntityConfig(command_mapping=dict(mapping)),
    )


def _remote(device):
    manager = MagicMock()
    manager.async_send_command = AsyncMock()
    entity = HAIRRemoteEntity(device, manager)
    entity.async_write_ha_state = MagicMock()
    entity.hass = MagicMock()
    return entity, manager


def _sent(manager):
    return [call.args[1] for call in manager.async_send_command.await_args_list]


def _send(entity, commands, **kwargs):
    asyncio.run(entity.async_send_command(commands, **kwargs))


# --- What send_command accepts ----------------------------------------------


def test_a_command_name_still_sends():
    device = _device(["FF"], {})
    entity, manager = _remote(device)
    _send(entity, ["FF"])
    assert _sent(manager) == ["c0"]


def test_an_action_key_sends_the_mapped_command():
    device = _device(["FF", "Up"], {"fast_forward": "FF", "navigate_up": "Up"})
    entity, manager = _remote(device)
    _send(entity, ["fast_forward", "navigate_up"])
    assert _sent(manager) == ["c0", "c1"]


@pytest.mark.parametrize(("card", "key"), [
    ("up", "navigate_up"), ("down", "navigate_down"), ("left", "navigate_left"),
    ("right", "navigate_right"), ("center", "navigate_select"),
    ("select", "navigate_select"), ("back", "navigate_back"),
    ("volume_mute", "mute"), ("power", "power_toggle"), ("power_on", "turn_on"),
    ("power_off", "turn_off"), ("source", "select_source"), ("sleep_timer", "timer"),
])
def test_a_card_name_sends_the_mapped_command(card, key):
    device = _device(["Button"], {key: "Button"})
    entity, manager = _remote(device)
    _send(entity, [card])
    assert _sent(manager) == ["c0"]


def test_keys_are_read_whatever_the_case():
    device = _device(["Up"], {"navigate_up": "Up"})
    entity, manager = _remote(device)
    _send(entity, ["UP"])
    assert _sent(manager) == ["c0"]


def test_a_command_named_like_a_key_wins():
    """A command's own name is the first thing looked up, as before."""
    device = _device(["Arrow", "up"], {"navigate_up": "Arrow"})
    entity, manager = _remote(device)
    _send(entity, ["up"])
    assert _sent(manager) == ["c1"]


def test_an_unknown_name_sends_nothing():
    device = _device(["Up"], {"navigate_up": "Up"})
    entity, manager = _remote(device)
    _send(entity, ["guide"])
    assert _sent(manager) == []


def test_num_repeats_repeats_the_whole_list():
    device = _device(["Up", "OK"], {"navigate_up": "Up", "navigate_select": "OK"})
    entity, manager = _remote(device)
    with patch("custom_components.hair.remote.asyncio.sleep", new=AsyncMock()) as sleep:
        _send(entity, ["up", "center"], num_repeats=3, delay_secs=0.2)
    assert _sent(manager) == ["c0", "c1"] * 3
    assert [call.args[0] for call in sleep.await_args_list] == [0.2, 0.2]


def test_one_repeat_does_not_wait():
    device = _device(["Up"], {"navigate_up": "Up"})
    entity, manager = _remote(device)
    with patch("custom_components.hair.remote.asyncio.sleep", new=AsyncMock()) as sleep:
        _send(entity, ["up"], num_repeats=1, delay_secs=0.4)
    assert _sent(manager) == ["c0"]
    sleep.assert_not_awaited()


def test_every_alias_names_a_key_hair_offers():
    offered = {key for options in ACTION_OPTIONS.values() for key, _ in options}
    for card, key in REMOTE_KEY_ALIASES.items():
        assert key in offered, (card, key)
        assert card not in offered, card


# --- What the dropdown offers -----------------------------------------------


def _keys(device_type):
    return [key for key, _ in ACTION_OPTIONS[device_type]]


def test_a_media_player_offers_home_info_and_timer():
    keys = _keys(DeviceType.MEDIA_PLAYER)
    for key in ("home", "info", "timer", "fast_forward", "rewind", "navigate_up",
                "guide", "menu", "select_source"):
        assert key in keys, key


def test_an_ac_offers_power_toggle_and_timer():
    keys = _keys(DeviceType.AC)
    assert "power_toggle" in keys
    assert "timer" in keys


def test_a_fan_offers_timer():
    assert "timer" in _keys(DeviceType.FAN)


# --- The button's icon ------------------------------------------------------


def _button(device, index):
    command = device.commands[index]
    return HAIRButtonEntity(device, command.id, command.name, MagicMock())


def test_a_mapped_button_takes_its_action_icon():
    device = _device(["FF", "Up", "Picture"], {"fast_forward": "FF", "navigate_up": "Up"})
    assert _button(device, 0).icon == "mdi:fast-forward"
    assert _button(device, 1).icon == "mdi:chevron-up"


def test_an_unmapped_button_keeps_the_default_icon():
    device = _device(["FF", "Picture"], {"fast_forward": "FF"})
    assert _button(device, 1).icon is None


def test_every_icon_is_for_an_offered_key():
    offered = {key for options in ACTION_OPTIONS.values() for key, _ in options}
    assert set(ACTION_ICONS) <= offered
    assert all(icon.startswith("mdi:") for icon in ACTION_ICONS.values())


def test_mapping_an_action_refreshes_the_button_icon():
    """The device record is changed in place, as the mapping door does."""
    device = _device(["FF"], {})
    button = _button(device, 0)
    button.async_write_ha_state = MagicMock()
    button.hass = MagicMock()
    device.entity_config.command_mapping["fast_forward"] = "FF"
    button.update_command(device, "c0", "FF")
    button.async_write_ha_state.assert_called_once()
    assert button.icon == "mdi:fast-forward"
    button.update_command(device, "c0", "FF")
    button.async_write_ha_state.assert_called_once()


# --- The remote entity's on and off -----------------------------------------

_DISCRETE = {"turn_on": "PWR ON", "turn_off": "PWR OFF", "power_toggle": "PWR"}


def _power(device, believed, want_on):
    entity, manager = _remote(device)
    entity._believed_on = lambda: believed
    if want_on:
        asyncio.run(entity.async_turn_on())
    else:
        asyncio.run(entity.async_turn_off())
    return _sent(manager)


@pytest.mark.parametrize("believed", [True, False, None])
def test_discrete_codes_win_over_the_toggle(believed):
    """A discrete code always goes out, whatever HAIR believes."""
    device = _device(["PWR ON", "PWR OFF", "PWR"], _DISCRETE)
    assert _power(device, believed, True) == ["c0"]
    assert _power(device, believed, False) == ["c1"]


@pytest.mark.parametrize(("believed", "want_on", "sent"), [
    (False, True, ["c0"]),
    (True, True, []),
    (True, False, ["c0"]),
    (False, False, []),
    (None, True, ["c0"]),
    (None, False, ["c0"]),
])
def test_a_toggle_goes_out_only_to_change_the_state(believed, want_on, sent):
    device = _device(["PWR"], {"power_toggle": "PWR"})
    assert _power(device, believed, want_on) == sent


def test_a_discrete_name_still_wins_as_before():
    device = _device(["Power On", "Power Off", "PWR"], {"power_toggle": "PWR"})
    assert _power(device, True, True) == ["c0"]
    assert _power(device, False, False) == ["c1"]


def test_no_power_command_sends_nothing():
    device = _device(["Up"], {"navigate_up": "Up"})
    assert _power(device, None, True) == []
    assert _power(device, None, False) == []


def test_a_command_named_power_is_still_the_fallback_toggle():
    """Unmapped, the entity never follows it, so its state says nothing
    about it: it is sent both ways, as on main."""
    device = _device(["Power"], {})
    assert _power(device, False, True) == ["c0"]
    assert _power(device, False, False) == ["c0"]
    assert _power(device, True, True) == ["c0"]


@pytest.mark.parametrize(("believed", "want_on", "sent"), [
    (False, True, ["c0"]),
    (True, True, []),
    (True, False, ["c0"]),
    (False, False, []),
])
def test_one_command_mapped_to_both_on_and_off_is_a_toggle(believed, want_on, sent):
    device = _device(["PWR"], {"turn_on": "PWR", "turn_off": "PWR"})
    assert _power(device, believed, want_on) == sent


def test_num_repeats_has_the_send_count_ceiling():
    from custom_components.hair.const import MAX_SEND_COUNT

    device = _device(["Up"], {"navigate_up": "Up"})
    entity, manager = _remote(device)
    with patch("custom_components.hair.remote.asyncio.sleep", new=AsyncMock()):
        _send(entity, ["up"], num_repeats=500, delay_secs=0)
    assert len(_sent(manager)) == MAX_SEND_COUNT == 10


def test_the_belief_is_the_device_entity_state():
    from types import SimpleNamespace

    from homeassistant.helpers import entity_registry

    device = _device(["PWR"], {"power_toggle": "PWR"})
    entity, _ = _remote(device)
    # The stub registry is shared by every test: patch its lookup here only.
    registry = entity_registry.async_get(entity.hass)
    with patch.object(
        registry, "async_get_entity_id", return_value="media_player.living_tv",
    ) as lookup:
        for shown, believed in (("off", False), ("playing", True), ("on", True),
                                ("unavailable", None)):
            entity.hass.states.get = MagicMock(return_value=SimpleNamespace(state=shown))
            assert entity._believed_on() is believed, shown
    lookup.assert_called_with("media_player", "hair", "hair_dev-1_media_player")
    other = _device(["PWR"], {}, device_type=DeviceType.OTHER)
    assert _remote(other)[0]._believed_on() is None
