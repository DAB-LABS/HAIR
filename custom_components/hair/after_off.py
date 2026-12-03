"""The after-off command: a second send after Off.

Some units ask "are you sure?" before they turn off, so Off needs a
second press: projectors, and some TVs with one power button, most
often. A Device can say so in its Power settings (``EntityConfig``
``after_off``, ``after_off_command``, ``after_off_gap_ms``), and every
Home Assistant turn-off of its entity then sends a second command after
the first.

THE ONE DOOR. Each entity's off path calls ``async_after_off`` once its
own Off has gone out, after it has written off. So the rules hold in
one place:

- Nothing is sent when the setting is off, when the entity sent nothing
  (already off and the off is a toggle), or when the first send failed
  (it raised before reaching here).
- Not a typed Remote's entity: it sends nothing, and has no device.
- Not the pinned paths: a press relayed from a pinned Remote goes out
  once, as heard, through ``trigger_manager`` and never through an
  entity's setter, so it never reaches this door. The person at the
  handset presses twice at the prompt, and each press is relayed.
- Not a cycle fan going off by its cycle button: that is not the
  device's Off, and a second press would step the cycle on.

THE GAP is from the end of the first send to the start of the second:
the first send's planned air (``DeviceManager.air_left_s``, which a
grouped command's steps wait on too) and then the user's gap. On the
same infrared emitter the transmit gate lets a second send straight
through, and a bundled burst is still on the air after its ack.

THE SECOND SEND MOVES NOTHING. It carries ``ORIGIN_AFTER_OFF``: no
entity follows it (``send_follow.follows``), so a toggle device stays
off, and the power monitor keeps the first send's settle window and
the "off" it expects. The Mirror records it like any send.

WHAT IS SENT. The picked command, by name. With none picked (None, the
default), what the device sends for Off: the command mapped to
``turn_off``, else ``power_toggle``, the same lookup the entity's own
off makes; or, on a matrix air conditioner, whatever the climate entity
passes as ``resend``. A picked name that no longer resolves (deleted
since, or an old record) falls back to that Off; the settings dialog
says so.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from .send_signal import ORIGIN_AFTER_OFF

_LOGGER = logging.getLogger(__name__)

# The keys an entity's off sends, in the order it tries them.
OFF_KEYS = ("turn_off", "power_toggle")


def picked_command(device: Any) -> Any | None:
    """The picked after-off command on ``device``, or None.

    None when nothing is picked or the picked name no longer resolves:
    either way the device's own Off goes out.
    """
    name = device.entity_config.after_off_command
    if not name:
        return None
    return device.get_command_by_name(name)


def picked_command_gone(device: Any) -> bool:
    """A name is picked and the device no longer has it."""
    return bool(device.entity_config.after_off_command) and (
        picked_command(device) is None
    )


def off_command(device: Any) -> Any | None:
    """The command a flat device's entity sends for Off, or None."""
    mapping = device.entity_config.command_mapping
    for key in OFF_KEYS:
        name = mapping.get(key)
        if not name:
            continue
        command = device.get_command_by_name(name)
        if command is not None:
            return command
    return None


async def async_after_off(
    manager: Any,
    device: Any,
    *,
    resend: Callable[[str], Awaitable[bool]] | None = None,
) -> bool:
    """Send the after-off command, when the device asks for one.

    Call it after the entity's own Off went out, and only then. Returns
    whether a second send went out. ``resend`` is a matrix air
    conditioner's way to send its Off again with a given origin; a flat
    device's Off is found here.
    """
    if manager is None or device is None:
        # A typed Remote's entity: it sends nothing.
        return False
    config = device.entity_config
    if not config.after_off:
        return False
    await asyncio.sleep(
        manager.air_left_s(device.id) + config.after_off_gap_ms / 1000
    )
    try:
        command = picked_command(device)
        if command is None and resend is not None:
            return await resend(ORIGIN_AFTER_OFF)
        if command is None:
            command = off_command(device)
        if command is None:
            _LOGGER.warning(
                "No command on %s to send after Off", device.name,
            )
            return False
        await manager.async_send_command(
            device.id, command.id, origin=ORIGIN_AFTER_OFF
        )
    except Exception:
        # The unit is off as far as HAIR knows, and the first send went
        # out; a failed second press is logged, not raised at the card.
        _LOGGER.warning(
            "The command after Off on %s did not go out", device.name,
            exc_info=True,
        )
        return False
    return True
