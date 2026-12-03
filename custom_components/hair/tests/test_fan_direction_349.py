"""Fan direction: forward and reverse (GH #349).

Two kinds of remote. One sends an absolute code each way, or has one
reverse button. The other carries direction in every speed code: a
reverse speed sent to a fan running forward reverses it and sets the
speed. Both work:

- Direction is offered only when a direction action or a reverse speed
  is mapped; nothing changes for any other fan.
- A speed goes out in the direction the fan runs.
- ``set_direction``: while the fan runs and its speeds carry direction,
  the current speed in the new direction; else the absolute code; else
  the toggle, only when the direction differs; else, with reverse speeds,
  the direction is kept for the next speed.
- A sent or heard code moves direction by the same rules, on a Device
  and on a typed Fan Remote. Direction survives a restart.
- A speed cycle's count is never touched by a direction change.

Every code and button name here is made up.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.components.fan import FanEntityFeature

from custom_components.hair.command_templates import ACTION_OPTIONS
from custom_components.hair.const import DeviceType
from custom_components.hair.device_manager import auto_map_feature
from custom_components.hair.fan import HAIRRemoteFanEntity
from custom_components.hair.models import EntityConfig, IRCommand, IRDevice
from custom_components.hair.remote_state import REMOTE_TRACKED_KEYS

from .test_fan_speed_cycle import DEVICE_ID, _cid, _Fan
from .test_fan_speed_cycle import _device as _cycle_device
from .test_remote_state import _Live, _remote

NAMES = [
    "Power Off", "Fwd 1", "Fwd 2", "Fwd 3", "Rev 1", "Rev 2", "Rev 3",
    "Mode Fwd", "Mode Rev", "Flip", "Speed Up",
]
SPEEDS = {"turn_off": "Power Off", "speed_1": "Fwd 1", "speed_2": "Fwd 2",
          "speed_3": "Fwd 3"}
REVERSE = {"speed_1_reverse": "Rev 1", "speed_2_reverse": "Rev 2",
           "speed_3_reverse": "Rev 3"}
MODES = {"direction_forward": "Mode Fwd", "direction_reverse": "Mode Rev"}
TOGGLE = {"direction_toggle": "Flip"}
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


async def _fan(mapping, *, on=False, percentage=None, direction=None,
               last_state=None) -> _Fan:
    fan = await _Fan(_fan_device(mapping)).add(last_state)
    if last_state is None:
        fan.entity._is_on = on
        fan.entity._percentage = percentage
        if direction is not None:
            fan.entity._direction = direction
    return fan


def _has_direction(entity) -> bool:
    return bool(int(entity.supported_features) & FanEntityFeature.DIRECTION)


# ---------------------------------------------------------------------------
# The actions and when direction is offered
# ---------------------------------------------------------------------------


class TestTheActions:
    def test_thirteen_flat_fan_actions(self):
        keys = [k for k, _ in ACTION_OPTIONS[DeviceType.FAN]]
        for key in ("direction_forward", "direction_reverse", "direction_toggle"):
            assert key in keys
        for i in range(1, 11):
            assert f"speed_{i}_reverse" in keys
        assert ("speed_3_reverse", "Speed 3 (Reverse)") in ACTION_OPTIONS[DeviceType.FAN]

    def test_a_typed_fan_remote_tracks_them(self):
        tracked = REMOTE_TRACKED_KEYS[DeviceType.FAN]
        assert {"direction_forward", "direction_reverse", "direction_toggle"} <= tracked
        assert {f"speed_{i}_reverse" for i in range(1, 11)} <= tracked


class TestOffered:
    @pytest.mark.asyncio
    async def test_not_offered_without_a_direction_action(self):
        fan = await _fan(SPEEDS)
        assert not _has_direction(fan.entity)
        assert fan.entity.current_direction is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("extra", [REVERSE, MODES, TOGGLE,
                                       {"direction_reverse": "Mode Rev"}])
    async def test_offered_with_any_one_of_them(self, extra):
        fan = await _fan({**SPEEDS, **extra})
        assert _has_direction(fan.entity)
        assert fan.entity.current_direction == "forward"


# ---------------------------------------------------------------------------
# A speed goes out in the current direction
# ---------------------------------------------------------------------------


class TestSpeedsInTheCurrentDirection:
    @pytest.mark.asyncio
    async def test_reversing_sends_the_reverse_speed(self):
        fan = await _fan({**SPEEDS, **REVERSE}, direction="reverse")
        await fan.entity.async_set_percentage(66)
        assert fan.sent == [_cid("Rev 2")]
        assert (fan.entity.is_on, fan.entity.percentage) == (True, PCT[2])
        assert fan.entity.current_direction == "reverse"

    @pytest.mark.asyncio
    async def test_forward_sends_the_plain_speed(self):
        fan = await _fan({**SPEEDS, **REVERSE})
        await fan.entity.async_set_percentage(66)
        assert fan.sent == [_cid("Fwd 2")]

    @pytest.mark.asyncio
    async def test_a_missing_twin_sends_the_plain_speed_and_reads_forward(self):
        fan = await _fan({**SPEEDS, "speed_1_reverse": "Rev 1"}, direction="reverse")
        await fan.entity.async_set_percentage(100)
        assert fan.sent == [_cid("Fwd 3")]
        assert fan.entity.current_direction == "forward"

    @pytest.mark.asyncio
    async def test_toggle_fans_send_the_plain_speed_whatever_the_direction(self):
        fan = await _fan({**SPEEDS, **TOGGLE}, direction="reverse")
        await fan.entity.async_set_percentage(33)
        assert fan.sent == [_cid("Fwd 1")]
        assert fan.entity.current_direction == "reverse"

    @pytest.mark.asyncio
    async def test_turn_on_with_no_power_key_goes_out_reversed(self):
        fan = await _fan({**SPEEDS, **REVERSE}, direction="reverse")
        await fan.entity.async_turn_on()
        assert fan.sent == [_cid("Rev 1")]
        assert fan.entity.is_on is True


# ---------------------------------------------------------------------------
# set_direction: the fallbacks
# ---------------------------------------------------------------------------


class TestSetDirection:
    @pytest.mark.asyncio
    async def test_running_with_reverse_speeds_sends_the_speed_reversed(self):
        """Speeds and Mode codes both mapped, as on a Summer/Winter
        remote: while running, the speed code sets both for certain."""
        fan = await _fan({**SPEEDS, **REVERSE, **MODES}, on=True, percentage=PCT[2])
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == [_cid("Rev 2")]
        assert (fan.entity.current_direction, fan.entity.percentage) == ("reverse", PCT[2])
        await fan.entity.async_set_direction("forward")
        assert fan.sent[-1] == _cid("Fwd 2")
        assert fan.entity.current_direction == "forward"

    @pytest.mark.asyncio
    async def test_off_with_mode_codes_sends_the_mode_code(self):
        fan = await _fan({**SPEEDS, **REVERSE, **MODES})
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == [_cid("Mode Rev")]
        assert fan.entity.current_direction == "reverse"
        assert fan.entity.is_on is False

    @pytest.mark.asyncio
    async def test_absolute_codes_alone_keep_the_speed(self):
        fan = await _fan({**SPEEDS, **MODES}, on=True, percentage=PCT[3])
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == [_cid("Mode Rev")]
        assert (fan.entity.current_direction, fan.entity.percentage) == ("reverse", PCT[3])

    @pytest.mark.asyncio
    async def test_a_toggle_sends_only_when_the_direction_differs(self):
        fan = await _fan({**SPEEDS, **TOGGLE}, on=True)
        await fan.entity.async_set_direction("forward")
        assert fan.sent == []
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == [_cid("Flip")]
        assert fan.entity.current_direction == "reverse"
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == [_cid("Flip")]

    @pytest.mark.asyncio
    async def test_one_absolute_code_falls_back_to_the_toggle(self):
        fan = await _fan({**SPEEDS, "direction_reverse": "Mode Rev", **TOGGLE},
                         direction="reverse")
        await fan.entity.async_set_direction("forward")
        assert fan.sent == [_cid("Flip")]
        assert fan.entity.current_direction == "forward"

    @pytest.mark.asyncio
    async def test_reverse_speeds_only_and_off_store_the_direction(self):
        fan = await _fan({**SPEEDS, **REVERSE})
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == []
        assert fan.entity.current_direction == "reverse"
        assert fan.entity.is_on is False
        await fan.entity.async_set_percentage(33)
        assert fan.sent == [_cid("Rev 1")]

    @pytest.mark.asyncio
    async def test_a_code_that_did_not_go_out_moves_nothing(self):
        fan = await _fan({**SPEEDS, "direction_reverse": "Gone"})
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == []
        assert fan.entity.current_direction == "forward"

    @pytest.mark.asyncio
    async def test_the_setters_sends_are_its_own(self):
        """ORIGIN_ENTITY: the send-follow handler skips them, so a toggle
        never applies twice."""
        fan = await _fan({**SPEEDS, **TOGGLE}, on=True)
        await fan.entity.async_set_direction("reverse")
        fan.send("Flip", origin="entity")
        assert fan.entity.current_direction == "reverse"


class TestSpeedCycleFans:
    @pytest.mark.asyncio
    async def test_a_direction_code_leaves_the_cycle_count_alone(self):
        device = _cycle_device(steps=3)
        device.commands.append(
            IRCommand(id=_cid("Mode Rev"), name="Mode Rev", protocol="PRONTO", code="x")
        )
        device.entity_config.command_mapping["direction_reverse"] = "Mode Rev"
        fan = await _Fan(device).add()
        fan.at(1)
        before = (fan.entity._cycle_pos, fan.entity.percentage)
        await fan.entity.async_set_direction("reverse")
        assert fan.sent == [_cid("Mode Rev")]
        assert (fan.entity._cycle_pos, fan.entity.percentage) == before
        assert fan.entity.current_direction == "reverse"

    def test_reverse_speeds_win_over_the_cycle(self):
        device = _cycle_device(steps=3)
        device.entity_config.command_mapping["speed_1_reverse"] = "Speed 1"
        fan = _Fan(device)
        assert fan.entity._cycle_speeds() is None


# ---------------------------------------------------------------------------
# Following what is sent or heard
# ---------------------------------------------------------------------------


class TestFollowing:
    @pytest.mark.asyncio
    async def test_a_reverse_speed_sent_elsewhere_reverses_and_sets_the_speed(self):
        fan = await _fan({**SPEEDS, **REVERSE})
        fan.send("Rev 3")
        assert fan.entity.current_direction == "reverse"
        assert (fan.entity.is_on, fan.entity.percentage) == (True, PCT[3])

    @pytest.mark.asyncio
    async def test_a_plain_speed_reads_forward_where_reverse_speeds_exist(self):
        fan = await _fan({**SPEEDS, **REVERSE}, direction="reverse")
        fan.send("Fwd 1")
        assert fan.entity.current_direction == "forward"

    @pytest.mark.asyncio
    async def test_a_plain_speed_says_nothing_on_a_toggle_fan(self):
        fan = await _fan({**SPEEDS, **TOGGLE}, direction="reverse")
        fan.send("Fwd 1")
        assert fan.entity.current_direction == "reverse"

    @pytest.mark.asyncio
    async def test_mode_codes_and_the_toggle(self):
        fan = await _fan({**SPEEDS, **MODES, **TOGGLE})
        fan.send("Mode Rev")
        assert fan.entity.current_direction == "reverse"
        fan.send("Mode Fwd")
        assert fan.entity.current_direction == "forward"
        fan.send("Flip")
        assert fan.entity.current_direction == "reverse"

    @pytest.mark.asyncio
    async def test_a_code_mapped_both_ways_moves_nothing(self):
        fan = await _fan({**SPEEDS, "speed_2_reverse": "Fwd 2"})
        fan.send("Fwd 2")
        assert fan.entity.current_direction == "forward"
        assert fan.entity.percentage is None

    @pytest.mark.asyncio
    async def test_off_does_not_turn_a_reverse_speed_on(self):
        fan = await _fan({**SPEEDS, "turn_off": "Rev 1", **REVERSE}, on=True)
        fan.send("Rev 1")
        assert fan.entity.is_on is False


class TestRestore:
    @pytest.mark.asyncio
    async def test_direction_survives_a_restart(self):
        last = SimpleNamespace(
            state="on", attributes={"percentage": 66, "direction": "reverse"},
        )
        fan = await _fan({**SPEEDS, **REVERSE}, last_state=last)
        assert fan.entity.current_direction == "reverse"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("stored", [None, "sideways", 3])
    async def test_anything_else_is_forward(self, stored):
        last = SimpleNamespace(state="on", attributes={"direction": stored})
        fan = await _fan({**SPEEDS, **REVERSE}, last_state=last)
        assert fan.entity.current_direction == "forward"


class TestTypedRemote:
    @pytest.mark.asyncio
    async def test_a_heard_reverse_speed_reverses_the_remotes_fan(self):
        remote = _remote("fan", {"speed_1": "t-f1", "speed_1_reverse": "t-r1",
                                 "direction_toggle": "t-flip"})
        live = await _Live(HAIRRemoteFanEntity(remote)).add()
        e = live.entity
        assert _has_direction(e)
        live.press("t-r1")
        assert (e.current_direction, e.is_on) == ("reverse", True)
        live.press("t-flip")
        assert e.current_direction == "forward"

    @pytest.mark.asyncio
    async def test_set_direction_on_a_remote_changes_its_state_only(self):
        remote = _remote("fan", {"direction_forward": "t-f", "direction_reverse": "t-r"})
        live = await _Live(HAIRRemoteFanEntity(remote)).add()
        await live.entity.async_set_direction("reverse")
        assert live.entity.current_direction == "reverse"


# ---------------------------------------------------------------------------
# Auto-map
# ---------------------------------------------------------------------------


class TestAutoMap:
    @pytest.mark.parametrize(("name", "key"), [
        ("Winter Fan Speed 3", "speed_3_reverse"),
        ("Summer Fan Speed 3", "speed_3"),
        ("Reverse Speed 2", "speed_2_reverse"),
        ("Speed 4 Reverse", "speed_4_reverse"),
        ("speed 10 (reverse)", "speed_10_reverse"),
        ("Forward Speed 1", "speed_1"),
        ("Winter Mode", "direction_reverse"),
        ("Summer Mode", "direction_forward"),
        ("Reverse Mode", "direction_reverse"),
        ("Forward", "direction_forward"),
        ("Reverse", "direction_toggle"),
        ("Direction Toggle", "direction_toggle"),
    ])
    def test_fan_names(self, name, key):
        assert auto_map_feature(name, DeviceType.FAN) == key

    @pytest.mark.parametrize("name", [
        "Winter Fan Speed 11", "Winter Summer Speed 2", "Winter Fan Stop",
        "Speed", "Fan Speed",
    ])
    def test_names_that_say_too_little_or_too_much(self, name):
        assert auto_map_feature(name, DeviceType.FAN) is None

    def test_off_a_fan_the_pattern_and_the_bare_words_map_nothing(self):
        for device_type in (DeviceType.MEDIA_PLAYER, DeviceType.LIGHT):
            assert auto_map_feature("Reverse", device_type) is None
            assert auto_map_feature("Winter Fan Speed 3", device_type) is None

    def test_plain_speeds_are_unchanged(self):
        assert auto_map_feature("Speed 3", DeviceType.FAN) == "speed_3"
