"""A speed sets the fan on, and Light and Switch get Power Toggle.

GH #343: a Fan with speed codes sent the speed and stayed "off". Both
``async_set_percentage`` branches set the speed and never the power,
and ``async_turn_on`` with no power key mapped stored a speed and sent
nothing. A speed code that goes out now shows the fan on, and with no
power key, turning on sends a speed: the one asked for, else the last,
else the lowest. A fan with a power key turns on exactly as before.

GH #344: Light and Switch had no Power Toggle in their action lists, so
a one-button remote was mapped as On and Off and its toggle went out on
an "off" for a light already off. The entities already send the toggle
for on and off and hold it back when the state is already there; the
lists and a typed Remote's tracked keys now carry it, as Fan and Media
Player do.
"""
from __future__ import annotations

import pytest

from custom_components.hair.command_templates import ACTION_OPTIONS
from custom_components.hair.const import DeviceType
from custom_components.hair.device_manager import auto_map_feature
from custom_components.hair.light import HAIRLightEntity
from custom_components.hair.models import EntityConfig, IRCommand, IRDevice
from custom_components.hair.remote_state import (
    REMOTE_TRACKED_KEYS,
    remote_action_options,
)
from custom_components.hair.send_signal import ORIGIN_ENTITY
from custom_components.hair.switch import HAIRSwitchEntity

from .test_entities import _cmd, _device, _manager, _patch_write_state
from .test_fan_speed_cycle import DEVICE_ID, _cid, _Fan

NAMES = ["Power", "Power Off", "Speed 1", "Speed 2", "Speed 3",
         "Speed Up", "Speed Down"]
DISCRETE = {"turn_off": "Power Off", "speed_1": "Speed 1",
            "speed_2": "Speed 2", "speed_3": "Speed 3"}
STEPPED = {"turn_off": "Power Off", "speed_up": "Speed Up",
           "speed_down": "Speed Down"}
# Three discrete speeds: 1 is 33, 2 is 66, 3 is 100.
PCT = {1: 33, 2: 66, 3: 100}


def _fan_device(mapping: dict[str, str]) -> IRDevice:
    return IRDevice(
        id=DEVICE_ID,
        name="Ceiling Fan",
        device_type=DeviceType.FAN,
        emitter_entity_ids=["infrared.e"],
        commands=[
            IRCommand(id=_cid(n), name=n, protocol="PRONTO", code="x")
            for n in NAMES
        ],
        entity_config=EntityConfig(command_mapping=dict(mapping)),
    )


async def _fan(mapping, *, on=False, percentage=None) -> _Fan:
    fan = await _Fan(_fan_device(mapping)).add()
    fan.entity._is_on = on
    fan.entity._percentage = percentage
    return fan


# ---------------------------------------------------------------------------
# GH #343: a speed code runs the fan
# ---------------------------------------------------------------------------


class TestSetPercentageWithSpeedCodes:
    @pytest.mark.asyncio
    async def test_a_speed_turns_an_off_fan_on(self):
        fan = await _fan(DISCRETE)
        await fan.entity.async_set_percentage(57)
        assert fan.sent == [_cid("Speed 2")]
        assert fan.entity.is_on is True
        assert fan.entity.percentage == PCT[2]

    @pytest.mark.asyncio
    async def test_zero_still_turns_it_off(self):
        fan = await _fan(DISCRETE, on=True, percentage=PCT[2])
        await fan.entity.async_set_percentage(0)
        assert fan.sent == [_cid("Power Off")]
        assert fan.entity.is_on is False

    @pytest.mark.asyncio
    async def test_a_speed_that_did_not_go_out_leaves_the_fan_off(self):
        """A mapped name with no command behind it sends nothing."""
        fan = await _fan({**DISCRETE, "speed_2": "Gone"})
        await fan.entity.async_set_percentage(57)
        assert fan.sent == []
        assert fan.entity.is_on is False

    @pytest.mark.asyncio
    async def test_the_send_is_the_entitys_own(self):
        """The setter writes its own state, so the send-follow handler
        skips it and nothing applies twice."""
        fan = await _fan(DISCRETE)
        await fan.entity.async_set_percentage(100)
        kwargs = fan.manager.async_send_command.await_args.kwargs
        assert kwargs["origin"] == ORIGIN_ENTITY
        fan.send("Speed 3", origin=ORIGIN_ENTITY)
        assert (fan.entity.is_on, fan.entity.percentage) == (True, PCT[3])

    @pytest.mark.asyncio
    async def test_a_power_sensor_keeps_the_last_word(self):
        fan = await _fan(DISCRETE)
        await fan.entity.async_set_percentage(100)
        assert fan.entity.is_on is True
        fan.verdict("off")
        assert fan.entity.is_on is False


class TestSetPercentageWithSpeedUpAndDown:
    @pytest.mark.asyncio
    async def test_stepping_up_turns_an_off_fan_on(self):
        fan = await _fan(STEPPED, percentage=0)
        await fan.entity.async_set_percentage(50)
        assert fan.sent == [_cid("Speed Up")] * 2
        assert fan.entity.is_on is True
        assert fan.entity.percentage == 50

    @pytest.mark.asyncio
    async def test_stepping_down_turns_an_off_fan_on(self):
        fan = await _fan(STEPPED, percentage=75)
        await fan.entity.async_set_percentage(50)
        assert fan.sent == [_cid("Speed Down")]
        assert fan.entity.is_on is True

    @pytest.mark.asyncio
    async def test_stepping_down_to_zero_says_nothing_about_power(self):
        fan = await _fan(STEPPED, on=True, percentage=25)
        await fan.entity.async_set_percentage(0)
        assert fan.sent == [_cid("Speed Down")]
        assert fan.entity.is_on is True
        fan = await _fan(STEPPED, on=False, percentage=25)
        await fan.entity.async_set_percentage(0)
        assert fan.entity.is_on is False

    @pytest.mark.asyncio
    async def test_no_step_sent_leaves_power_alone(self):
        fan = await _fan(STEPPED, percentage=50)
        await fan.entity.async_set_percentage(50)
        assert fan.sent == []
        assert fan.entity.is_on is False


class TestTurnOnWithNoPowerKey:
    @pytest.mark.asyncio
    async def test_the_speed_asked_for_is_sent(self):
        fan = await _fan(DISCRETE)
        await fan.entity.async_turn_on(percentage=100)
        assert fan.sent == [_cid("Speed 3")]
        assert (fan.entity.is_on, fan.entity.percentage) == (True, PCT[3])

    @pytest.mark.asyncio
    async def test_else_the_last_speed(self):
        fan = await _fan(DISCRETE, percentage=PCT[2])
        await fan.entity.async_turn_on()
        assert fan.sent == [_cid("Speed 2")]
        assert (fan.entity.is_on, fan.entity.percentage) == (True, PCT[2])

    @pytest.mark.asyncio
    async def test_else_the_lowest(self):
        fan = await _fan(DISCRETE)
        await fan.entity.async_turn_on()
        assert fan.sent == [_cid("Speed 1")]
        assert (fan.entity.is_on, fan.entity.percentage) == (True, PCT[1])


class TestTurnOnWithAPowerKeyIsUnchanged:
    @pytest.mark.asyncio
    async def test_turn_on_sends_power_and_stores_the_speed(self):
        fan = await _fan({**DISCRETE, "turn_on": "Power"})
        await fan.entity.async_turn_on(percentage=100)
        assert fan.sent == [_cid("Power")]
        assert (fan.entity.is_on, fan.entity.percentage) == (True, 100)

    @pytest.mark.asyncio
    async def test_a_toggle_already_on_sends_nothing(self):
        fan = await _fan({**DISCRETE, "power_toggle": "Power"}, on=True)
        await fan.entity.async_turn_on()
        assert fan.sent == []
        assert fan.entity.is_on is True

    @pytest.mark.asyncio
    async def test_a_toggle_turns_an_off_fan_on_with_the_toggle(self):
        fan = await _fan({**DISCRETE, "power_toggle": "Power"})
        await fan.entity.async_turn_on()
        assert fan.sent == [_cid("Power")]
        assert fan.entity.is_on is True


# ---------------------------------------------------------------------------
# GH #344: Power Toggle on Light and Switch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("device_type", [DeviceType.LIGHT, DeviceType.SWITCH])
class TestPowerToggleOnLightAndSwitch:
    def test_it_is_in_the_action_list(self, device_type):
        assert ("power_toggle", "Power Toggle") in ACTION_OPTIONS[device_type]

    def test_a_typed_remote_offers_and_tracks_it(self, device_type):
        assert "power_toggle" in REMOTE_TRACKED_KEYS[device_type]
        keys = [o["key"] for o in remote_action_options(device_type)]
        assert keys == ["turn_on", "turn_off", "power_toggle"]

    @pytest.mark.parametrize("name", ["Power", "Power Toggle", "power toggle"])
    def test_a_toggle_name_maps_to_it(self, device_type, name):
        assert auto_map_feature(name, device_type) == "power_toggle"

    @pytest.mark.asyncio
    async def test_one_toggle_command_is_held_back_when_already_there(
        self, device_type,
    ):
        cls = HAIRLightEntity if device_type == DeviceType.LIGHT else HAIRSwitchEntity
        platform = "light" if device_type == DeviceType.LIGHT else "switch"
        device = _device(
            device_type=device_type,
            commands=[_cmd("c-power", "Power")],
            entity_config=EntityConfig(
                platform=platform, command_mapping={"power_toggle": "Power"},
            ),
        )
        mgr = _manager()
        entity = cls(device, mgr)
        _patch_write_state(entity)

        def sent():
            return [c.args[1] for c in mgr.async_send_command.await_args_list]

        await entity.async_turn_off()
        assert sent() == [] and entity.is_on is False
        await entity.async_turn_on()
        assert sent() == ["c-power"] and entity.is_on is True
        await entity.async_turn_on()
        assert sent() == ["c-power"]
        await entity.async_turn_off()
        assert sent() == ["c-power", "c-power"] and entity.is_on is False
