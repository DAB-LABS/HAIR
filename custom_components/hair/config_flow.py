"""Config flow for the HAIR integration.

HAIR is a hub integration: a single config entry hosts all IR devices.
The user-facing "add a device" experience lives in the admin panel; the
config flow is just a one-time initial setup that:

1. Detects available hardware (infrared emitters via the native
   infrared platform, radio transmitters via the radio_frequency
   platform, capture-capable devices via the native receiver API or the
   ESPHome event-bus bridge).
2. Aborts gracefully when nothing is found and points the user at the
   setup guide.
3. Creates the singleton config entry once hardware is present.
"""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries

from .const import DOMAIN, TWEEZER_OBSERVER_ATTR
from .emitters import RADIO_FREQUENCY_DOMAIN
from .receiver_discovery import list_receiver_hardware

_LOGGER = logging.getLogger(__name__)


async def _async_get_emitters(hass) -> list:
    """Best-effort lookup of the emitters the setup dialog lists.

    Infrared emitters first: the state objects in domain ``infrared``.
    The native HA infrared platform (2026.4+) registers emitters as
    entities. On HA 2026.6+, receiver entities also live in the
    ``infrared`` domain; those are filtered out by checking against the
    native receiver list when available.

    Then radio transmitters: the ``radio_frequency`` states whose
    ``device_class`` is ``transmitter``, as the panel's transmitter
    picker reads them (``emitters.transmitter_items``). An entity is
    listed once.
    """
    # Exclude HAIR's own observer emitter (the Tweezer): it is an internal
    # capture target for the Plucker, never a user-selectable TX emitter.
    all_infrared = [
        s
        for s in hass.states.async_all("infrared")
        if not s.attributes.get(TWEEZER_OBSERVER_ATTR)
    ]
    receiver_ids = await _async_get_native_receivers(hass)
    infrared = [s for s in all_infrared if s.entity_id not in receiver_ids]
    seen = {s.entity_id for s in infrared}
    radio = []
    for s in hass.states.async_all(RADIO_FREQUENCY_DOMAIN):
        if (s.attributes or {}).get("device_class") != "transmitter":
            continue
        if s.entity_id in seen:
            continue
        seen.add(s.entity_id)
        radio.append(s)
    return infrared + radio


async def _async_get_native_receivers(hass) -> set[str]:
    """Best-effort lookup of native IR receiver entity IDs.

    Returns an empty set on HA < 2026.6 or if no receivers are found.
    """
    try:
        from homeassistant.components.infrared import (  # type: ignore[attr-defined]
            async_get_receivers,
        )

        from .receiver_filter import is_rf_receiver

        receivers = async_get_receivers(hass)
        # GH #72: RF proxy receivers on the infrared platform are never
        # subscribed; do not count them as available capture hardware.
        return {
            e for e in (receivers or []) if not is_rf_receiver(hass, e)
        }
    except (ImportError, AttributeError):
        return set()


class HAIRConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the HAIR setup flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Initial step: detect hardware, then create the singleton entry."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        emitters = await _async_get_emitters(self.hass)
        receiver_hardware = await list_receiver_hardware(self.hass)
        native_receivers = await _async_get_native_receivers(self.hass)

        if user_input is None:
            emitter_names = [
                s.attributes.get("friendly_name", s.entity_id)
                for s in emitters
            ]
            capture_names = [p["name"] for p in receiver_hardware]
            # Add native receivers not already in capture_names.
            for entity_id in native_receivers:
                state = self.hass.states.get(entity_id)
                name = (
                    state.attributes.get("friendly_name", entity_id)
                    if state
                    else entity_id
                )
                if name not in capture_names:
                    capture_names.append(name)
            hw_lines: list[str] = []
            if emitter_names:
                hw_lines.append(f"**Emitters:** {', '.join(emitter_names)}")
            if capture_names:
                hw_lines.append(f"**Receivers:** {', '.join(capture_names)}")
            hw_summary = "\n\n".join(hw_lines) if hw_lines else "_No hardware detected yet._"

            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema({}),
                description_placeholders={
                    "emitter_count": str(len(emitters)),
                    "capture_count": str(len(receiver_hardware)),
                    "hardware_summary": hw_summary,
                },
            )

        return self.async_create_entry(
            title="HAIR",
            data={},
        )
