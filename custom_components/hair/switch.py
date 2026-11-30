"""Switch entity platform for HAIR."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN, DeviceType
from .layout_functions import (
    SIGNAL_FUNCTION_SET,
    SIGNAL_FUNCTION_STATE,
    function_label,
    function_unique_id,
    function_values,
)
from .models import EntityConfig, IRDevice
from .power_monitor import SIGNAL_POWER_VERDICT, PowerVerdict
from .remote_state import RemoteStateMixin, register_remote_platform
from .send_follow import mapped_keys, power_after, toggle_already_there
from .send_signal import ORIGIN_ENTITY, SIGNAL_DEVICE_SENT, DeviceSent

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    device_manager = data["device_manager"]
    factory = data["entity_factory"]

    entities: dict[str, HAIRSwitchEntity] = {}
    functions: dict[str, list[HAIRLayoutFunctionSwitch]] = {}

    async def _add_functions(device: IRDevice) -> None:
        """A code layout's on/off functions, one switch each, beside the
        device's thermostat (layout_functions.py)."""
        from .wig_climate import layout_functions

        matrix = await device_manager.async_get_matrix(device.id)
        names = layout_functions(matrix)
        if not names or device.id in functions:
            return
        functions[device.id] = [
            HAIRLayoutFunctionSwitch(device, name) for name in names
        ]
        async_add_entities(functions[device.id])

    @callback
    def _on_add(device: IRDevice) -> None:
        if device.device_type == DeviceType.AC and device.climate_matrix:
            hass.async_create_task(_add_functions(device))
            return
        if device.device_type != DeviceType.SWITCH:
            return
        if device.id in entities:
            return
        entity = HAIRSwitchEntity(device, device_manager)
        entities[device.id] = entity
        async_add_entities([entity])

    @callback
    def _on_remove(device_id: str) -> None:
        for switch in functions.pop(device_id, []):
            hass.async_create_task(switch.async_remove())
        entity = entities.pop(device_id, None)
        if entity is not None:
            hass.async_create_task(entity.async_remove())

    @callback
    def _on_update(device: IRDevice) -> None:
        entity = entities.get(device.id)
        if entity is not None:
            entity.update_device(device)

    factory.register_platform_hooks(
        "switch", on_add=_on_add, on_remove=_on_remove, on_update=_on_update
    )
    factory.register_platform("switch", async_add_entities)
    # A typed Remote's own switch (heard state, round 2a).
    register_remote_platform(
        hass, entry.entry_id, "switch", async_add_entities, HAIRRemoteSwitchEntity
    )

    for device in device_manager.get_all_devices():
        _on_add(device)


class HAIRSwitchEntity(RestoreEntity, SwitchEntity):
    """IR-controlled switch."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True

    def __init__(self, device: IRDevice, device_manager) -> None:
        self._device = device
        self._manager = device_manager
        self._attr_unique_id = f"hair_{device.id}_switch"
        self._attr_name = None
        self._init_state()
        # Power monitoring (Device Settings, 0.9.8). None until
        # async_added_to_hass connects; None again after removal.
        self._power_verdict_unsub: CALLBACK_TYPE | None = None
        # What HAIR sends from anywhere else (heard state, round 1).
        self._device_sent_unsub: CALLBACK_TYPE | None = None

    def _init_state(self) -> None:
        """The assumed state before any restore or press."""
        self._is_on = False

    @property
    def _entity_config(self) -> EntityConfig:
        """Where this entity reads its mapping and settings (round 2a).

        A typed Remote's entity subclasses this class and answers with
        the Remote's own config (``remote_state.RemoteStateMixin``).
        """
        return self._device.entity_config

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self._device.id)},
            "name": self._device.name,
            "manufacturer": self._device.manufacturer or "HAIR",
            "model": self._device.model or "Switch",
        }

    @property
    def is_on(self) -> bool:
        return self._is_on

    async def async_added_to_hass(self) -> None:
        await self._async_restore_state()
        self._power_verdict_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_POWER_VERDICT, self._handle_power_verdict
        )
        # The entity follows what HAIR sends, as climate has since GH
        # #105, layered UNDER the power verdict above.
        self._device_sent_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_DEVICE_SENT, self._handle_device_sent
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._power_verdict_unsub is not None:
            self._power_verdict_unsub()
            self._power_verdict_unsub = None
        if self._device_sent_unsub is not None:
            self._device_sent_unsub()
            self._device_sent_unsub = None

    async def _async_restore_state(self) -> None:
        """Reboot survival (Device Settings, 0.9.8). Seeds assumed
        state from the entity's state before this restart -- the power
        monitor's STARTUP SEED (power_monitor.py, commit 2) corrects it
        immediately after if a sensor is configured, so restore only
        has to get close.
        """
        last_state = await self.async_get_last_state()
        if last_state is not None:
            self._is_on = last_state.state == STATE_ON

    @callback
    def _handle_power_verdict(self, device_id: str, verdict: PowerVerdict) -> None:
        """Apply a power_monitor.py verdict to assumed state.

        Bookkeeping only -- NEVER sends IR. "off" catches up with a
        physical-remote-off; "on" catches up with a physical-remote-on.
        A plain switch has nothing else to restore.
        """
        if device_id != self._device.id:
            return
        self._apply_power_verdict(verdict)

    @callback
    def _apply_power_verdict(self, verdict: PowerVerdict) -> None:
        """The verdict's effect, shared by a Device's entity and a
        typed Remote's (``remote_state.RemoteStateMixin``)."""
        self._is_on = verdict == "on"
        self.async_write_ha_state()

    @callback
    def _handle_device_sent(self, sent: DeviceSent) -> None:
        """Follow a landed send from anywhere in HAIR but this entity:
        on, off or flipped, as ``send_follow.power_after`` decides."""
        if sent.device_id != self._device.id or sent.origin == ORIGIN_ENTITY:
            return
        keys = mapped_keys(self._device, sent)
        if keys:
            self._apply_keys(keys)

    @callback
    def _apply_keys(self, keys: frozenset[str]) -> None:
        """Apply the keys one command carries, and write if anything moved.

        Shared by a Device's sends and a typed Remote's presses.
        """
        power = power_after(keys, self._is_on)
        if power is not None and power != self._is_on:
            self._is_on = power
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        # A toggle sent to a device already believed in the wanted state
        # would flip it the wrong way (GH #229 point 1); a discrete code
        # always sends.
        if not self._toggle_already_there(("turn_on", "power_toggle"), True):
            await self._send("turn_on", "power_toggle")
        self._is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self._toggle_already_there(("turn_off", "power_toggle"), False):
            await self._send("turn_off", "power_toggle")
        self._is_on = False
        self.async_write_ha_state()

    def _toggle_already_there(self, keys: tuple[str, ...], want_on: bool) -> bool:
        """Would the power press for ``keys`` toggle the wrong way?"""
        return toggle_already_there(
            self._device, self._entity_config.command_mapping, keys,
            self._is_on, want_on,
        )

    @callback
    def update_device(self, device: IRDevice) -> None:
        self._device = device
        if self.hass is None:
            # Race: entity instantiated and tracked in the platform's local
            # dict but not yet registered with HA via async_add_entities.
            # The state from __init__ is correct; HA writes it once the
            # registration coroutine completes.
            return
        self.async_write_ha_state()

    async def _send(self, *feature_keys: str) -> None:
        mapping = self._entity_config.command_mapping
        for key in feature_keys:
            command_name = mapping.get(key)
            if command_name is None:
                continue
            command = self._device.get_command_by_name(command_name)
            if command is not None:
                # ORIGIN_ENTITY: the setter writes its own state, so the
                # send-follow handler must skip this send, or a
                # power_toggle would apply twice and undo itself.
                await self._manager.async_send_command(
                    self._device.id, command.id, origin=ORIGIN_ENTITY
                )
                return
        _LOGGER.warning(
            "No mapped IR command on %s for features %s",
            self._device.name,
            feature_keys,
        )


class HAIRRemoteSwitchEntity(RemoteStateMixin, HAIRSwitchEntity):
    """A typed Remote's switch (heard state, round 2a).

    Every state rule, setter, feature and restore is HAIRSwitchEntity's; the
    mixin makes it read the Remote's own mapping, follow the Remote's
    own presses, and send nothing.
    """

    _remote_platform = "switch"


class HAIRLayoutFunctionSwitch(SwitchEntity):
    """One on/off function of a code layout (nanoe-X, ...).

    The climate entity owns the value and sends it in every code; this
    switch asks it to change and shows what it holds
    (layout_functions.py). Nothing is restored here: the climate entity
    restores its functions with the rest of its state.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True

    def __init__(self, device: IRDevice, name: str) -> None:
        self._device = device
        self._function = name
        self._attr_unique_id = function_unique_id(device.id, name)
        self._attr_name = function_label(name)
        self._unsub: CALLBACK_TYPE | None = None

    @property
    def device_info(self) -> dict[str, Any]:
        return {"identifiers": {(DOMAIN, self._device.id)}}

    @property
    def is_on(self) -> bool:
        return bool(
            function_values(self.hass, self._device.id).get(self._function)
        )

    async def async_added_to_hass(self) -> None:
        self._unsub = async_dispatcher_connect(
            self.hass, SIGNAL_FUNCTION_STATE, self._handle_state
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    @callback
    def _handle_state(self, device_id: str, name: str, on: bool) -> None:
        if device_id == self._device.id and name == self._function:
            self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        async_dispatcher_send(
            self.hass, SIGNAL_FUNCTION_SET, self._device.id, self._function, on
        )
