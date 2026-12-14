"""Swing on an air conditioner without a state matrix.

A flat AC gets Home Assistant's swing control, on and off, once a
command is mapped to Swing Toggle, Swing On or Swing Off:

- Swing On and Swing Off are codes each way, sent as asked.
- Swing Toggle is sent only when the louvres are believed to be the
  other way, as power is. The belief starts at off.
- One command mapped to both Swing On and Swing Off is a toggle.
- A swing sent from anywhere else in HAIR moves the entity too.
- A matrix AC keeps its own swing, from the file.
"""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.components.climate import ClimateEntityFeature, HVACMode
from homeassistant.core import State

from custom_components.hair.climate import HAIRClimateEntity
from custom_components.hair.command_templates import ACTION_OPTIONS
from custom_components.hair.const import DeviceType
from custom_components.hair.device_manager import auto_map_feature
from custom_components.hair.models import EntityConfig
from custom_components.hair.send_signal import DeviceSent

from .test_entities import _cmd, _device, _manager, _patch_write_state


def _entity(mapping: dict[str, str]):
    names = {"Cool", *mapping.values()}
    commands = [_cmd(f"c-{name.lower().replace(' ', '-')}", name) for name in sorted(names)]
    config = EntityConfig(
        platform="climate",
        command_mapping={"mode_cool": "Cool", **mapping},
        hvac_modes=["cool"],
    )
    device = _device(device_type=DeviceType.AC, commands=commands, entity_config=config)
    mgr = _manager()
    entity = HAIRClimateEntity(device, mgr)
    _patch_write_state(entity)
    entity._hvac_mode = HVACMode.COOL
    return entity, mgr


def _sent_ids(mgr) -> list[str]:
    return [c.args[1] for c in mgr.async_send_command.await_args_list]


def _has_swing(entity) -> bool:
    return bool(int(entity.supported_features) & ClimateEntityFeature.SWING_MODE)


class TestOffered:
    def test_the_ac_list_has_swing_on_and_off_beside_the_toggle(self):
        keys = [key for key, _ in ACTION_OPTIONS[DeviceType.AC]]
        at = keys.index("swing_toggle")
        assert keys[at:at + 3] == ["swing_toggle", "swing_on", "swing_off"]

    @pytest.mark.parametrize("name,key", [
        ("Swing On", "swing_on"), ("swing off", "swing_off"),
        ("Swing Toggle", "swing_toggle"),
    ])
    def test_the_names_map_by_themselves(self, name, key):
        assert auto_map_feature(name, DeviceType.AC) == key

    def test_a_bare_swing_still_maps_nothing(self):
        assert auto_map_feature("Swing", DeviceType.AC) is None


class TestControl:
    def test_no_swing_command_no_swing_control(self):
        entity, _ = _entity({})
        assert not _has_swing(entity)
        assert entity.swing_modes is None
        assert entity.swing_mode is None

    @pytest.mark.parametrize("key", ["swing_toggle", "swing_on", "swing_off"])
    def test_any_swing_command_gives_on_and_off(self, key):
        entity, _ = _entity({key: "Swing"})
        assert _has_swing(entity)
        assert entity.swing_modes == ["on", "off"]
        assert entity.swing_mode == "off"


class TestToggle:
    @pytest.mark.asyncio
    async def test_sent_only_to_change_it(self):
        entity, mgr = _entity({"swing_toggle": "Swing"})
        await entity.async_set_swing_mode("off")
        assert _sent_ids(mgr) == []
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == ["c-swing"]
        assert entity.swing_mode == "on"
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == ["c-swing"]
        await entity.async_set_swing_mode("off")
        assert _sent_ids(mgr) == ["c-swing", "c-swing"]
        assert entity.swing_mode == "off"

    @pytest.mark.asyncio
    async def test_an_unknown_mode_sends_nothing(self):
        entity, mgr = _entity({"swing_toggle": "Swing"})
        await entity.async_set_swing_mode("vertical")
        assert _sent_ids(mgr) == []
        assert entity.swing_mode == "off"

    @pytest.mark.asyncio
    async def test_a_swing_clears_the_preset(self):
        entity, _ = _entity({"swing_toggle": "Swing"})
        entity._preset_mode = "Sleep"
        await entity.async_set_swing_mode("on")
        assert entity._preset_mode is None

    @pytest.mark.asyncio
    async def test_one_command_mapped_both_ways_is_a_toggle(self):
        entity, mgr = _entity({"swing_on": "Swing", "swing_off": "Swing"})
        await entity.async_set_swing_mode("off")
        assert _sent_ids(mgr) == []
        await entity.async_set_swing_mode("on")
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == ["c-swing"]
        assert entity.swing_mode == "on"

    @pytest.mark.asyncio
    async def test_the_toggle_mapped_to_one_way_too_is_still_a_toggle(self):
        entity, mgr = _entity({"swing_toggle": "Swing", "swing_on": "Swing"})
        await entity.async_set_swing_mode("on")
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == ["c-swing"]
        await entity.async_set_swing_mode("off")
        assert _sent_ids(mgr) == ["c-swing", "c-swing"]
        assert entity.swing_mode == "off"


class TestAbsolute:
    @pytest.mark.asyncio
    async def test_each_way_is_sent_as_asked(self):
        entity, mgr = _entity({"swing_on": "Swing On", "swing_off": "Swing Off"})
        await entity.async_set_swing_mode("off")
        await entity.async_set_swing_mode("on")
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == ["c-swing-off", "c-swing-on", "c-swing-on"]
        assert entity.swing_mode == "on"

    @pytest.mark.asyncio
    async def test_a_code_one_way_and_the_toggle_for_the_other(self):
        entity, mgr = _entity({"swing_toggle": "Swing", "swing_on": "Swing On"})
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == ["c-swing-on"]
        await entity.async_set_swing_mode("off")
        assert _sent_ids(mgr) == ["c-swing-on", "c-swing"]
        assert entity.swing_mode == "off"

    @pytest.mark.asyncio
    async def test_nothing_to_send_leaves_the_state(self):
        entity, mgr = _entity({"swing_off": "Swing Off"})
        await entity.async_set_swing_mode("on")
        assert _sent_ids(mgr) == []
        assert entity.swing_mode == "off"


class TestFollows:
    def _sent(self, entity, name):
        command = entity._device.get_command_by_name(name)
        entity._handle_device_sent(DeviceSent(
            device_id=entity._device.id, command_id=command.id, command_name=name,
        ))

    def test_a_toggle_sent_elsewhere_flips_it(self):
        entity, _ = _entity({"swing_toggle": "Swing"})
        self._sent(entity, "Swing")
        assert entity.swing_mode == "on"
        self._sent(entity, "Swing")
        assert entity.swing_mode == "off"

    def test_a_code_sent_elsewhere_sets_it(self):
        entity, _ = _entity({"swing_on": "Swing On", "swing_off": "Swing Off"})
        self._sent(entity, "Swing On")
        self._sent(entity, "Swing On")
        assert entity.swing_mode == "on"
        self._sent(entity, "Swing Off")
        assert entity.swing_mode == "off"

    def test_one_command_both_ways_flips(self):
        entity, _ = _entity({"swing_on": "Swing", "swing_off": "Swing"})
        self._sent(entity, "Swing")
        assert entity.swing_mode == "on"
        self._sent(entity, "Swing")
        assert entity.swing_mode == "off"

    def test_the_toggle_mapped_to_one_way_too_flips(self):
        entity, _ = _entity({"swing_toggle": "Swing", "swing_off": "Swing"})
        self._sent(entity, "Swing")
        assert entity.swing_mode == "on"
        self._sent(entity, "Swing")
        assert entity.swing_mode == "off"


class TestRestore:
    async def _restored(self, swing):
        entity, mgr = _entity({"swing_toggle": "Swing"})
        entity.hass.config.units.temperature_unit = "°C"
        entity.async_get_last_state = AsyncMock(
            return_value=State("climate.x", "cool", {"swing_mode": swing}),
        )
        entity.async_get_last_extra_data = AsyncMock(return_value=None)
        entity._hvac_mode = HVACMode.OFF
        await entity._async_restore_state()
        return entity, mgr

    @pytest.mark.asyncio
    async def test_on_comes_back(self):
        entity, mgr = await self._restored("on")
        assert entity.swing_mode == "on"
        assert _sent_ids(mgr) == []

    @pytest.mark.asyncio
    async def test_a_value_it_does_not_have_is_dropped(self):
        entity, _ = await self._restored("vertical")
        assert entity.swing_mode == "off"


class TestMatrixUnchanged:
    def test_a_matrix_ac_ignores_the_flat_keys(self):
        entity, _ = _entity({"swing_toggle": "Swing"})
        entity._device.climate_matrix = True
        entity._matrix = None
        entity._swing_mode = "vertical"
        assert entity.swing_modes is None
        assert entity.swing_mode == "vertical"
        assert not _has_swing(entity)

    @pytest.mark.asyncio
    async def test_a_matrix_swing_goes_through_the_matrix(self):
        entity, mgr = _entity({"swing_toggle": "Swing"})
        entity._device.climate_matrix = True
        entity._hvac_mode = HVACMode.OFF
        entity._async_resolve_and_send = AsyncMock()
        await entity.async_set_swing_mode("vertical")
        assert entity.swing_mode == "vertical"
        assert _sent_ids(mgr) == []


def test_matrix_mode_reads_the_device():
    # Guard for the two tests above: they switch the device to a matrix.
    entity, _ = _entity({})
    assert entity._matrix_mode is False
    entity._device.climate_matrix = True
    assert entity._matrix_mode is True
