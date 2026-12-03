"""The after-off command: a second send after Off.

A unit that asks "are you sure?" before it turns off needs Off pressed
twice. With the Device's setting on, every Home Assistant turn-off sends
a second command after the first, the device's own Off unless another is
picked, after the first send's air and the user's gap. The contracts:

- It fires on every power type's turn-off, and only after a first send
  that went out: not when the setting is off, not when a toggle device
  is already off, not when the first send found nothing to send.
- The second send carries ``ORIGIN_AFTER_OFF``. No entity follows it, so
  a toggle device stays off, and the power monitor keeps the first
  send's settle window.
- A picked command is sent by name; one that is gone falls back to Off,
  a rename carries it, a delete clears it.
- Not on a cycle fan's cycle-button route to off, a typed Remote's
  entity, or the pinned paths (which never reach an entity's setter).
- On a matrix air conditioner the second send is its Off code again.

Every code here is made up.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.climate import HVACMode

from custom_components.hair.after_off import (
    async_after_off,
    off_command,
    picked_command,
    picked_command_gone,
)
from custom_components.hair.const import AFTER_OFF_GAP_MS_DEFAULT, DeviceType
from custom_components.hair.models import EntityConfig
from custom_components.hair.send_follow import follows
from custom_components.hair.send_signal import (
    ORIGIN_AFTER_OFF,
    ORIGIN_ENTITY,
    ORIGIN_MANAGER,
    DeviceSent,
)
from custom_components.hair.switch import HAIRSwitchEntity

from .test_entities import _cmd, _device, _manager, _patch_write_state
from .test_toggle_power_guard import DISCRETE, PLATFORMS, TOGGLE_ONLY

SLEEP = "custom_components.hair.after_off.asyncio.sleep"


@pytest.fixture
def no_wait():
    with patch(SLEEP, AsyncMock()) as sleep:
        yield sleep


@pytest.fixture(params=sorted(PLATFORMS))
def platform(request):
    return PLATFORMS[request.param]


def _make(platform, mapping, *, on, after_off=True, command=None, gap=None):
    entity, mgr = platform.make(mapping, on=on)
    config = entity._device.entity_config
    config.after_off = after_off
    config.after_off_command = command
    if gap is not None:
        config.after_off_gap_ms = gap
    mgr.air_left_s = MagicMock(return_value=0.25)
    return entity, mgr


def _sends(mgr) -> list[tuple[str, str]]:
    return [
        (c.args[1], c.kwargs.get("origin"))
        for c in mgr.async_send_command.await_args_list
    ]


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------


class TestTheSetting:
    def test_the_defaults_store_nothing(self):
        out = EntityConfig().to_dict()
        assert not {"after_off", "after_off_command", "after_off_gap_ms"} & set(out)

    def test_it_round_trips(self):
        config = EntityConfig(
            after_off=True, after_off_command="Confirm", after_off_gap_ms=1500,
        )
        again = EntityConfig.from_dict(config.to_dict())
        assert (again.after_off, again.after_off_command, again.after_off_gap_ms) == (
            True, "Confirm", 1500,
        )

    @pytest.mark.parametrize("gap", [0, 199, 5001, "1000", True, None, 1.5])
    def test_a_gap_this_build_cannot_use_reads_as_the_default(self, gap):
        config = EntityConfig.from_dict({"after_off_gap_ms": gap})
        assert config.after_off_gap_ms == AFTER_OFF_GAP_MS_DEFAULT

    @pytest.mark.parametrize("name", ["", 3, None])
    def test_an_unusable_name_reads_as_the_devices_off(self, name):
        assert EntityConfig.from_dict({"after_off_command": name}).after_off_command is None


class TestFollows:
    def test_only_other_doors_are_followed(self):
        def sent(origin):
            return DeviceSent(device_id="d", origin=origin)

        assert follows(sent(ORIGIN_MANAGER)) is True
        assert follows(sent(ORIGIN_ENTITY)) is False
        assert follows(sent(ORIGIN_AFTER_OFF)) is False


# ---------------------------------------------------------------------------
# Every power type's turn-off
# ---------------------------------------------------------------------------


async def _turn_off(platform, entity):
    await entity.async_turn_off()


class TestEveryTurnOff:
    @pytest.mark.asyncio
    async def test_a_toggle_goes_out_twice_and_the_entity_stays_off(
        self, platform, no_wait,
    ):
        entity, mgr = _make(platform, TOGGLE_ONLY, on=True)
        await _turn_off(platform, entity)
        assert _sends(mgr) == [
            ("c-power", ORIGIN_ENTITY),
            ("c-power", ORIGIN_AFTER_OFF),
        ]
        assert platform.read_on(entity) is False

    @pytest.mark.asyncio
    async def test_the_wait_is_the_first_sends_air_and_the_gap(self, platform, no_wait):
        entity, mgr = _make(platform, DISCRETE, on=True, gap=1500)
        await _turn_off(platform, entity)
        no_wait.assert_awaited_once_with(pytest.approx(0.25 + 1.5))
        mgr.air_left_s.assert_called_with(entity._device.id)

    @pytest.mark.asyncio
    async def test_already_off_with_a_toggle_sends_nothing_at_all(
        self, platform, no_wait,
    ):
        entity, mgr = _make(platform, TOGGLE_ONLY, on=False)
        await _turn_off(platform, entity)
        assert _sends(mgr) == []
        no_wait.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_setting_off_sends_once(self, platform, no_wait):
        entity, mgr = _make(platform, DISCRETE, on=True, after_off=False)
        await _turn_off(platform, entity)
        assert _sends(mgr) == [("c-off", ORIGIN_ENTITY)]

    @pytest.mark.asyncio
    async def test_a_picked_command_goes_out_second(self, platform, no_wait):
        entity, mgr = _make(platform, DISCRETE, on=True, command="On")
        await _turn_off(platform, entity)
        assert _sends(mgr) == [("c-off", ORIGIN_ENTITY), ("c-on", ORIGIN_AFTER_OFF)]

    @pytest.mark.asyncio
    async def test_a_picked_command_that_is_gone_sends_off_again(
        self, platform, no_wait,
    ):
        entity, mgr = _make(platform, DISCRETE, on=True, command="Gone")
        await _turn_off(platform, entity)
        assert _sends(mgr) == [("c-off", ORIGIN_ENTITY), ("c-off", ORIGIN_AFTER_OFF)]

    @pytest.mark.asyncio
    async def test_nothing_sent_first_means_nothing_second(self, platform, no_wait):
        entity, mgr = _make(platform, {"turn_off": "Missing"}, on=True)
        await _turn_off(platform, entity)
        assert _sends(mgr) == []


class TestClimateSetHvacModeOff:
    @pytest.mark.asyncio
    async def test_off_by_mode_fires_too(self, no_wait):
        entity, mgr = _make(PLATFORMS["climate"], TOGGLE_ONLY, on=True)
        await entity.async_set_hvac_mode(HVACMode.OFF)
        assert _sends(mgr) == [
            ("c-power", ORIGIN_ENTITY), ("c-power", ORIGIN_AFTER_OFF),
        ]
        assert entity.hvac_mode == HVACMode.OFF


class TestTheSecondSendMovesNothing:
    def test_a_follower_ignores_it(self):
        """A switch whose toggle comes back as an after-off send stays
        off; the same send from any other door flips it."""
        device = _device(
            device_type=DeviceType.SWITCH,
            commands=[_cmd("c-power", "Power")],
            entity_config=EntityConfig(platform="switch",
                                       command_mapping={"power_toggle": "Power"}),
        )
        entity = HAIRSwitchEntity(device, _manager())
        _patch_write_state(entity)
        entity._is_on = False
        entity._handle_device_sent(DeviceSent(
            device_id=device.id, command_id="c-power", command_name="Power",
            origin=ORIGIN_AFTER_OFF,
        ))
        assert entity.is_on is False
        entity._handle_device_sent(DeviceSent(
            device_id=device.id, command_id="c-power", command_name="Power",
            origin=ORIGIN_MANAGER,
        ))
        assert entity.is_on is True

    def test_the_power_monitor_keeps_the_first_window(self):
        from custom_components.hair.power_monitor import PowerMonitor

        monitor = PowerMonitor.__new__(PowerMonitor)
        monitor._unsub = {"d": MagicMock()}
        monitor._store = MagicMock()
        monitor._cancel_window = MagicMock()
        monitor._open_window = MagicMock()
        monitor._on_device_sent(DeviceSent(device_id="d", origin=ORIGIN_AFTER_OFF))
        monitor._cancel_window.assert_not_called()
        monitor._open_window.assert_not_called()


# ---------------------------------------------------------------------------
# The helper's edges
# ---------------------------------------------------------------------------


def _flat_device(**config):
    return _device(
        commands=[_cmd("c-power", "Power"), _cmd("c-off", "Off"), _cmd("c-x", "Confirm")],
        entity_config=EntityConfig(command_mapping={"turn_off": "Off"}, **config),
    )


class TestTheHelper:
    @pytest.mark.asyncio
    async def test_a_typed_remote_has_no_manager_and_sends_nothing(self, no_wait):
        assert await async_after_off(None, None) is False
        assert await async_after_off(None, _flat_device(after_off=True)) is False
        no_wait.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_typed_remotes_entity_never_reaches_it(self, no_wait):
        """Armed with a real Device that has the setting on, a Remote's
        Off still sends nothing: its ``_after_off`` is the mixin's."""
        from .test_remote_state import _live

        live = await _live("media_player", {"power_toggle": "t1"})
        entity = live.entity
        entity._is_on = True
        entity._state = "on"
        recorder = _manager()
        recorder.air_left_s = MagicMock(return_value=0.0)
        entity._manager = recorder
        entity._device = _flat_device(after_off=True)
        await entity.async_turn_off()
        recorder.async_send_command.assert_not_called()
        no_wait.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_failed_second_send_is_logged_not_raised(self, no_wait, caplog):
        mgr = _manager()
        mgr.air_left_s = MagicMock(return_value=0.0)
        mgr.async_send_command = AsyncMock(side_effect=RuntimeError("emitter gone"))
        assert await async_after_off(mgr, _flat_device(after_off=True)) is False
        assert "did not go out" in caplog.text

    def test_the_lookups(self):
        device = _flat_device(after_off=True, after_off_command="Confirm")
        assert picked_command(device).id == "c-x"
        assert off_command(device).id == "c-off"
        assert picked_command_gone(device) is False
        device.entity_config.after_off_command = "Nope"
        assert picked_command(device) is None
        assert picked_command_gone(device) is True
        device.entity_config.after_off_command = None
        assert picked_command_gone(device) is False

    def test_off_falls_back_to_the_toggle_as_the_entity_does(self):
        device = _flat_device()
        device.entity_config.command_mapping = {"power_toggle": "Power"}
        assert off_command(device).id == "c-power"


# ---------------------------------------------------------------------------
# Fan speed cycle
# ---------------------------------------------------------------------------


class TestCycleFans:
    @pytest.mark.asyncio
    async def test_the_cycle_button_route_to_off_does_not_fire(self, no_wait):
        from .test_fan_speed_cycle import _cid, _Fan
        from .test_fan_speed_cycle import _device as _cycle_device

        device = _cycle_device(
            mapping={"speed_cycle": "Speed Cycle"}, steps=3, off=True,
        )
        device.entity_config.after_off = True
        fan = await _Fan(device).add()
        fan.at(2)
        fan.manager.air_left_s = MagicMock(return_value=0.0)
        with patch("custom_components.hair.fan.asyncio.sleep", AsyncMock()):
            await fan.entity.async_turn_off()
        assert fan.sent and set(fan.sent) == {_cid("Speed Cycle")}
        no_wait.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_power_key_route_does(self, no_wait):
        from .test_fan_speed_cycle import _cid, _Fan
        from .test_fan_speed_cycle import _device as _cycle_device

        device = _cycle_device(
            mapping={"speed_cycle": "Speed Cycle", "turn_off": "Power Off"},
            steps=3,
        )
        device.entity_config.after_off = True
        fan = await _Fan(device).add()
        fan.at(1)
        fan.manager.air_left_s = MagicMock(return_value=0.0)
        with patch("custom_components.hair.fan.asyncio.sleep", AsyncMock()):
            await fan.entity.async_turn_off()
        assert fan.sent == [_cid("Power Off"), _cid("Power Off")]
        assert fan.entity.is_on is False


# ---------------------------------------------------------------------------
# Matrix air conditioner
# ---------------------------------------------------------------------------


class TestMatrix:
    @staticmethod
    async def _entity(**kw):
        from .test_wake_with_on import _entity

        entity, log = await _entity(**kw)
        entity._device.entity_config.after_off = True
        entity._manager.air_left_s = MagicMock(return_value=0.0)
        return entity, log

    @staticmethod
    def _origins(entity):
        return [
            (c.args[2], c.kwargs.get("power"), c.kwargs.get("origin"))
            for c in entity._manager.async_send_matrix_cell.await_args_list
        ]

    @pytest.mark.asyncio
    async def test_the_off_code_goes_out_again(self, no_wait):
        from .test_wake_with_on import OFF

        entity, _ = await self._entity(on=HVACMode.COOL)
        await entity.async_turn_off()
        assert self._origins(entity) == [
            (OFF, "off", ORIGIN_ENTITY), (OFF, "off", ORIGIN_AFTER_OFF),
        ]
        assert entity.hvac_mode == HVACMode.OFF

    @pytest.mark.asyncio
    async def test_a_one_power_button_unit_gets_its_power_code_twice(self, no_wait):
        from .test_wake_with_on import ON

        entity, _ = await self._entity(toggles=True, on=HVACMode.COOL)
        await entity.async_turn_off()
        assert self._origins(entity) == [
            (ON, "off", ORIGIN_ENTITY), (ON, "off", ORIGIN_AFTER_OFF),
        ]

    @pytest.mark.asyncio
    async def test_a_one_power_button_unit_already_off_sends_nothing(self, no_wait):
        entity, _ = await self._entity(toggles=True)
        await entity.async_turn_off()
        assert self._origins(entity) == []

    @pytest.mark.asyncio
    async def test_a_picked_plain_command_goes_out_second(self, no_wait):
        from .test_wake_with_on import OFF

        entity, _ = await self._entity(
            on=HVACMode.COOL, commands=[_cmd("c-x", "Confirm")],
        )
        entity._device.entity_config.after_off_command = "Confirm"
        await entity.async_turn_off()
        assert self._origins(entity) == [(OFF, "off", ORIGIN_ENTITY)]
        call = entity._manager.async_send_command.await_args
        assert call.args[1] == "c-x" and call.kwargs["origin"] == ORIGIN_AFTER_OFF


# ---------------------------------------------------------------------------
# Rename, delete and the settings door
# ---------------------------------------------------------------------------


class TestRenameAndDelete:
    @pytest.mark.asyncio
    async def test_a_rename_carries_the_pick_and_a_delete_clears_it(self, fake_hass):
        from .test_decoded_tx_consistency import _make_device_manager

        manager = _make_device_manager(fake_hass)
        device = _flat_device(after_off=True, after_off_command="Confirm")
        manager._store.add_device(device)
        await manager.async_update_command(device.id, "c-x", name="Are You Sure")
        assert device.entity_config.after_off_command == "Are You Sure"
        await manager.async_remove_command(device.id, "c-x")
        assert device.entity_config.after_off_command is None


class TestTheDoor:
    @staticmethod
    async def _update(device, **fields):
        from .test_fan_speed_cycle import _update

        return await _update(device, **fields)

    @pytest.mark.asyncio
    async def test_it_saves_and_stores_the_commands_own_spelling(self):
        device = _flat_device()
        _, connection = await self._update(
            device, after_off=True, after_off_command="confirm", after_off_gap_ms=1500,
        )
        connection.send_error.assert_not_called()
        config = device.entity_config
        assert (config.after_off, config.after_off_command, config.after_off_gap_ms) == (
            True, "Confirm", 1500,
        )

    @pytest.mark.asyncio
    async def test_null_is_the_devices_off(self):
        device = _flat_device(after_off_command="Confirm")
        await self._update(device, after_off_command=None)
        assert device.entity_config.after_off_command is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("fields", [
        {"after_off_gap_ms": 100}, {"after_off_gap_ms": 6000},
        {"after_off_command": "Not Here"},
    ])
    async def test_refusals_change_nothing(self, fields):
        device = _flat_device()
        manager, connection = await self._update(device, after_off=True, **fields)
        connection.send_error.assert_called_once()
        assert connection.send_error.call_args.args[1] == "invalid_format"
        manager.async_update_device.assert_not_called()
        assert device.entity_config.after_off is False
