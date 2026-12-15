"""Remote entity platform for HAIR."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.remote import RemoteEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .command_templates import REMOTE_KEY_ALIASES
from .const import DOMAIN, MAX_SEND_COUNT, DeviceType
from .entity_factory import DEVICE_TYPE_TO_PLATFORM
from .models import IRCommand, IRDevice
from .send_follow import command_toggles_power

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up HAIR remote entities for ``entry``.

    The remote platform is a fallback. We create a remote for any device
    whose preferred platform is "remote", and ALSO for every other device
    so users always have a generic command-sender alongside the typed
    entity. Typed entities (media_player/climate/fan) handle their own
    platform-specific behavior on top.
    """
    data = hass.data[DOMAIN][entry.entry_id]
    device_manager = data["device_manager"]
    factory = data["entity_factory"]

    entities: dict[str, HAIRRemoteEntity] = {}

    @callback
    def _on_add(device: IRDevice) -> None:
        if device.id in entities:
            return
        entity = HAIRRemoteEntity(device, device_manager)
        entities[device.id] = entity
        async_add_entities([entity])

    @callback
    def _on_remove(device_id: str) -> None:
        entity = entities.pop(device_id, None)
        if entity is not None:
            hass.async_create_task(entity.async_remove())

    @callback
    def _on_update(device: IRDevice) -> None:
        entity = entities.get(device.id)
        if entity is not None:
            entity.update_device(device)

    factory.register_platform_hooks(
        "remote", on_add=_on_add, on_remove=_on_remove, on_update=_on_update
    )
    factory.register_platform("remote", async_add_entities)

    # Add a remote for every existing device.
    for device in device_manager.get_all_devices():
        _on_add(device)


class HAIRRemoteEntity(RemoteEntity):
    """IR remote entity managed by HAIR."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, device: IRDevice, device_manager) -> None:
        self._device = device
        self._manager = device_manager
        self._attr_unique_id = f"hair_{device.id}_remote"
        self._attr_name = "Remote"
        # ALWAYS ON, and that is a decision (owner ruling 2026-08-23,
        # state-restore-audit.md section 2e / GH #115).
        #
        # The audit found this platform has no restore path at all and
        # asked the question the code could not answer: is a HAIR
        # remote's is_on a claim about the APPLIANCE, which should
        # survive a restart, or about the SENDER, which is always
        # available? Ruled: the sender. The toggle says this remote is
        # ready to use, not that the thing it points at is powered.
        #
        # So there is deliberately no RestoreEntity here and nothing to
        # restore. A remote comes back on after every restart because
        # it IS on -- HAIR can always send through it. Read as an
        # omission before the ruling; recorded now so a future
        # RestoreEntity sweep has to argue with the decision instead of
        # quietly reversing it.
        self._is_on = True

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self._device.id)},
            "name": self._device.name,
            "manufacturer": self._device.manufacturer or "HAIR",
            "model": self._device.model or _humanise_device_type(
                self._device.device_type
            ),
        }

    @property
    def is_on(self) -> bool:
        return self._is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._send_power(True)
        self._is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send_power(False)
        self._is_on = False
        self.async_write_ha_state()

    async def _send_power(self, want_on: bool) -> None:
        """Turn the device on or off, by its discrete code if it has one.

        A command named "Power On" / "Power Off" (as always), else the
        command mapped to Power On / Power Off. Only when neither exists,
        the power toggle: the command mapped to Power Toggle, else one
        named "Power". A mapped toggle is sent only when the device's own
        entity does not already show the wanted state, the rule every HAIR
        entity keeps (``send_follow.toggle_already_there``), so turning
        off a set that is off never turns it back on. A command named
        "Power" with no action mapped to it is sent as it always was: the
        entity does not follow it, so its state says nothing about it.
        With no entity to ask (an Other device, or one not loaded) the
        toggle is sent too.
        """
        device = self._device
        named = "Power On" if want_on else "Power Off"
        key = "turn_on" if want_on else "turn_off"
        command = device.get_command_by_name(named) or self._mapped_command(key)
        if command is not None and not command_toggles_power(device, command.id):
            await self._manager.async_send_command(device.id, command.id)
            return
        toggle = (
            command
            or self._mapped_command("power_toggle")
            or device.get_command_by_name("Power")
        )
        if toggle is None:
            _LOGGER.warning(
                "No power command on %s for %s", device.name, "on" if want_on else "off"
            )
            return
        if command_toggles_power(device, toggle.id) and self._believed_on() == want_on:
            return
        await self._manager.async_send_command(device.id, toggle.id)

    def _mapped_command(self, key: str) -> IRCommand | None:
        name = self._device.entity_config.command_mapping.get(key)
        return self._device.get_command_by_name(name) if name else None

    def _believed_on(self) -> bool | None:
        """Whether the device's own entity shows it on: None when there
        is no such entity, or it has no power state to show."""
        platform = DEVICE_TYPE_TO_PLATFORM.get(self._device.device_type)
        if self.hass is None or platform in (None, "remote", "cover"):
            return None
        entity_id = er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"hair_{self._device.id}_{platform}"
        )
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in ("unavailable", "unknown"):
            return None
        return state.state != "off"

    async def async_send_command(
        self, command: list[str], **kwargs: Any
    ) -> None:
        """Send each command in turn, ``num_repeats`` times over.

        A name is a command's own name, an action key mapped on the
        device ("fast_forward"), or the name a remote card uses for that
        key ("up" for Up, ``REMOTE_KEY_ALIASES``).
        """
        # The same ceiling as a command's own send count: a held service
        # call is never more than ten rounds of the list.
        asked = max(1, int(kwargs.get("num_repeats") or 1))
        repeats = min(asked, MAX_SEND_COUNT)
        if repeats < asked:
            _LOGGER.warning(
                "%s: num_repeats %s is more than %s; sending %s",
                self._device.name, asked, MAX_SEND_COUNT, repeats,
            )
        delay = float(kwargs.get("delay_secs") or 0)
        for repeat in range(repeats):
            if repeat and delay > 0:
                await asyncio.sleep(delay)
            for name in command:
                await self._send_named(name)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "device_id": self._device.id,
            "available_commands": [c.name for c in self._device.commands],
            "device_type": str(self._device.device_type),
        }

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

    def _command_for(self, name: str) -> IRCommand | None:
        """The command a name stands for: the command of that name, else
        the command mapped to that action key, else to the key a remote
        card's name stands for. Case does not matter."""
        command = self._device.get_command_by_name(name)
        if command is not None:
            return command
        mapping = {
            key.casefold(): value
            for key, value in self._device.entity_config.command_mapping.items()
            if value
        }
        folded = name.strip().casefold()
        mapped = mapping.get(folded)
        if mapped is None:
            alias = REMOTE_KEY_ALIASES.get(folded)
            mapped = mapping.get(alias) if alias else None
        return self._device.get_command_by_name(mapped) if mapped else None

    async def _send_named(self, *candidates: str) -> None:
        for name in candidates:
            command = self._command_for(name)
            if command is not None:
                await self._manager.async_send_command(
                    self._device.id, command.id
                )
                return
        _LOGGER.warning(
            "No matching IR command on %s for %s",
            self._device.name,
            ", ".join(candidates),
        )


def _humanise_device_type(device_type: DeviceType) -> str:
    return {
        DeviceType.MEDIA_PLAYER: "Media Player",
        DeviceType.AC: "Air Conditioner",
        DeviceType.FAN: "Fan",
        DeviceType.LIGHT: "Light",
        DeviceType.SWITCH: "Switch",
        DeviceType.SCREEN: "Screen / Shade",
        DeviceType.OTHER: "IR Device",
    }.get(device_type, "IR Device")
