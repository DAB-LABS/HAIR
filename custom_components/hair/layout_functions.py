"""A code layout's on/off functions, between the thermostat and its switches.

A function (nanoe-X, an ionizer, the beep) is a bit the remote sends with
every state, so the climate entity owns it: the entity builds every code
it sends, and a function is part of that code. Each function is also a
switch on the device, and the switch only asks: turning it on tells the
climate entity, which stores the new value, sends the current state with
it when the unit is on, and says what it now holds.

The values live in ``hass.data`` under the device's id so a switch added
after the climate entity reads the current value without waiting for a
change. The climate entity writes them and is the only writer.
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant

#: (device_id, function, on) -- a switch asking the climate entity.
SIGNAL_FUNCTION_SET = "hair_layout_function_set"
#: (device_id, function, on) -- the climate entity saying what it holds.
SIGNAL_FUNCTION_STATE = "hair_layout_function_state"

_DATA_KEY = "hair_layout_functions"


def function_values(hass: HomeAssistant, device_id: str) -> dict[str, bool]:
    """The device's function values, the climate entity's own dict."""
    return hass.data.setdefault(_DATA_KEY, {}).setdefault(device_id, {})


def forget_functions(hass: HomeAssistant, device_id: str) -> None:
    hass.data.get(_DATA_KEY, {}).pop(device_id, None)


def function_unique_id(device_id: str, name: str) -> str:
    """The switch's unique id. It ends in ``_function``, no platform's
    name, so the orphan sweep (``classify_unique_id``) never reads it as
    a device's platform row and never removes it."""
    return f"hair_{device_id}_layout_{name}_function"


def function_label(name: str) -> str:
    """The switch's name: the layout's word, its underscores as spaces."""
    return name.replace("_", " ")
