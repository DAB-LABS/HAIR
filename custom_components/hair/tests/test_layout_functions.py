"""A code layout's on/off functions on the device: the thermostat sends
them, a switch each turns them on and off (layout_functions.py).

Built on the real Panasonic S2403PU3H-1 layout, whose nanoe-X is the
function: frame 1 bit 17.2, sent with every state.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.climate import ClimateEntityFeature, HVACMode

from custom_components.hair import code_layout as cl
from custom_components.hair.climate import (
    HAIRClimateEntity,
    _ClimateExtraStoredData,
)
from custom_components.hair.const import DeviceType
from custom_components.hair.entity_factory import classify_unique_id
from custom_components.hair.layout_functions import (
    SIGNAL_FUNCTION_SET,
    function_unique_id,
    function_values,
)
from custom_components.hair.models import IRDevice
from custom_components.hair.switch import HAIRLayoutFunctionSwitch
from custom_components.hair.wig_climate import layout_functions, with_functions
from custom_components.hair.wig_format import parse_wig

PANASONIC = Path(__file__).parent / "code_layout_fixtures" / \
    "panasonic216-captured.wig.json"


def _matrix():
    result = parse_wig(PANASONIC.read_text())
    assert result.wig is not None, result.errors
    return result.wig.climate


def _device() -> IRDevice:
    return IRDevice(
        id="dev-1", name="Panasonic AC", device_type=DeviceType.AC,
        emitter_entity_ids=["infrared.e"], climate_matrix=True,
    )


def _nanoe(mgr, layout) -> int:
    """Whether the last send carried nanoe-X: its code against the
    layout's own builds of the same state with it off and on."""
    call = mgr.async_send_matrix_cell.call_args
    pronto, cell = call.args[2], call.kwargs["cell"]
    state = {"mode": cell["mode"], "fan": cell["fan"],
             "swing": cell["swing"], "temp": cell["temp"]}
    codes = [cl.build(layout, layout.complete({**state, "nanoe_x": v}))
             for v in ("off", "on")]
    assert pronto in codes
    return codes.index(pronto)


async def _entity(stored=None):
    matrix = _matrix()
    mgr = MagicMock()
    mgr.async_send_matrix_cell = AsyncMock()
    mgr.async_get_matrix = AsyncMock(return_value=matrix)
    device = _device()
    device.entity_config.wake_with_on = False
    entity = HAIRClimateEntity(device, mgr)
    entity.async_write_ha_state = MagicMock()
    entity.hass = MagicMock()
    entity.hass.data = {}
    if stored is not None:
        entity.async_get_last_state = AsyncMock(return_value=MagicMock(
            state="cool", attributes={"temperature": 24.0},
        ))
        entity.async_get_last_extra_data = AsyncMock(return_value=stored)
    await entity.async_added_to_hass()
    return entity, mgr, matrix


def test_the_layout_names_its_functions():
    matrix = _matrix()
    assert layout_functions(matrix) == ["nanoe_x"]
    # Every function off is the lattice's own code, untouched.
    cell = matrix.cells[0]
    assert with_functions(matrix, cell, None, {"nanoe_x": False}) is cell
    on = with_functions(matrix, cell, None, {"nanoe_x": True})
    assert on.pronto != cell.pronto
    assert (on.mode, on.fan, on.swing, on.temp) == \
        (cell.mode, cell.fan, cell.swing, cell.temp)


@pytest.mark.asyncio
async def test_a_function_is_not_a_preset():
    entity, _, _ = await _entity()
    assert entity.preset_modes is None
    assert not entity.supported_features & ClimateEntityFeature.PRESET_MODE
    assert function_values(entity.hass, "dev-1") == {"nanoe_x": False}


@pytest.mark.asyncio
async def test_turning_a_function_on_sends_the_state_with_it():
    entity, mgr, matrix = await _entity()
    await entity.async_set_hvac_mode(HVACMode.COOL)
    assert _nanoe(mgr, matrix.code_layout) == 0
    await entity._handle_function_set("dev-1", "nanoe_x", True)
    assert _nanoe(mgr, matrix.code_layout) == 1
    assert function_values(entity.hass, "dev-1") == {"nanoe_x": True}
    # Every later send carries it, until it is turned off.
    await entity.async_set_temperature(temperature=26)
    assert _nanoe(mgr, matrix.code_layout) == 1
    await entity._handle_function_set("dev-1", "nanoe_x", False)
    assert _nanoe(mgr, matrix.code_layout) == 0


@pytest.mark.asyncio
async def test_while_off_a_function_waits_for_the_next_send():
    entity, mgr, matrix = await _entity()
    await entity._handle_function_set("dev-1", "nanoe_x", True)
    mgr.async_send_matrix_cell.assert_not_called()
    await entity.async_set_hvac_mode(HVACMode.COOL)
    assert _nanoe(mgr, matrix.code_layout) == 1


@pytest.mark.asyncio
async def test_another_device_or_function_is_ignored():
    entity, mgr, _ = await _entity()
    await entity.async_set_hvac_mode(HVACMode.COOL)
    mgr.async_send_matrix_cell.reset_mock()
    await entity._handle_function_set("dev-2", "nanoe_x", True)
    await entity._handle_function_set("dev-1", "beep", True)
    mgr.async_send_matrix_cell.assert_not_called()
    assert function_values(entity.hass, "dev-1") == {"nanoe_x": False}


@pytest.mark.asyncio
async def test_functions_survive_a_restart():
    entity, _, _ = await _entity()
    await entity._handle_function_set("dev-1", "nanoe_x", True)
    stored = entity.extra_restore_state_data.as_dict()
    assert stored["functions"] == {"nanoe_x": True}
    restored = _ClimateExtraStoredData.from_dict(stored)
    again, _, _ = await _entity(stored=restored)
    assert function_values(again.hass, "dev-1") == {"nanoe_x": True}


@pytest.mark.asyncio
async def test_the_switch_asks_and_shows_what_the_thermostat_holds(monkeypatch):
    entity, _, _ = await _entity()
    switch = HAIRLayoutFunctionSwitch(_device(), "nanoe_x")
    switch.hass = entity.hass
    switch.async_write_ha_state = MagicMock()
    assert switch._attr_name == "nanoe x"
    assert switch.is_on is False
    sent = MagicMock()
    monkeypatch.setattr(
        "custom_components.hair.switch.async_dispatcher_send", sent
    )
    await switch.async_turn_on()
    sent.assert_called_once_with(entity.hass, SIGNAL_FUNCTION_SET,
                                 "dev-1", "nanoe_x", True)
    await entity._handle_function_set("dev-1", "nanoe_x", True)
    assert switch.is_on is True
    switch._handle_state("dev-1", "nanoe_x", True)
    switch.async_write_ha_state.assert_called_once()


def test_the_orphan_sweep_never_reads_a_function_switch():
    assert classify_unique_id(function_unique_id("dev-1", "nanoe_x")) is None
    # Even a function named like a platform.
    assert classify_unique_id(function_unique_id("dev-1", "light")) is None
