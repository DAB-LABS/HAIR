"""What HAIR just sent, for the entities that follow it (0.10.1 item 7).

ONE SIGNAL FROM THE SEND CHOKE POINT. Every device send passes through
``device_manager._async_broadcast``, and until 0.10.1 nothing downstream
heard about it: only the climate entity's OWN services moved the
thermostat card, so a STATE MATRIX send, a saved STATE row, a preset, a
pinned Remote's retransmit and a HAIR button entity all reached the air
conditioner and left the card where it was. GH #105 is the report; the
owner's ruling in the same breath was that ANY send HAIR makes to a
climate Device should move the card.

EVERY PLATFORM FOLLOWS IT (heard state round 1, GH discussion #172).
Media player, fan, light, switch and cover subscribe too, and read a
send through the Device's own ``command_mapping`` (``send_follow``): a
TV turned off by a pinned Remote or a HAIR button entity shows off.
Every entity marks its own service calls ``ORIGIN_ENTITY`` and skips
them here, because its setter has already written the state.

SENT ONLY. This is dispatched from the SEND path and nowhere else. A
Remote hearing its handset does not move a Device unless it is PINNED,
and then it is the pinned SEND that does, through this same door.
Nothing here is wired to the hear path, deliberately.

ONE EXCEPTION, AND ITS FLAG (toggle power piece 2, GH #183). A pinned
device whose pin follows a TOGGLE is not sent the toggle the remote
heard: the device heard its own handset, and a second press would turn
it straight back. The pinned door then announces the press it did not
send, here, with ``heard=True``, so the entity flips once, as it would
have for the send. It leaves through the retransmit dispatcher like a
send, so the coalescer and the loop breaker still stand in front of it.

Exactly the ``SIGNAL_POWER_VERDICT`` pattern that already exists between
``power_monitor`` and ``climate``, and it layers UNDER it: a send moves
mode, fan, swing, temp and power as BELIEF, and the plug remains the last
word on on/off whenever it speaks.

WHY A MODULE OF ITS OWN. So the platforms import a constant and a
dataclass rather than the device manager, which imports the entity
factory, which the platforms import. One small leaf keeps that direction
one-way.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .const import DOMAIN

SIGNAL_DEVICE_SENT = f"{DOMAIN}_device_sent"

# Who asked for the send. An entity ignores its own: its setters have
# already written the state they intended, and applying it a second time
# through the handler would write the state twice and, worse, let a
# derived reading overwrite the exact one the setter had in hand.
ORIGIN_MANAGER = "manager"
ORIGIN_ENTITY = "entity"
# The after-off command's second send (``after_off``). The entity has
# already written off, and the second press must not move it again: a
# toggle device would read it as on. Nothing follows it.
ORIGIN_AFTER_OFF = "after_off"


@dataclass(frozen=True, slots=True)
class DeviceSent:
    """One landed send, described structurally.

    Coordinates travel as coordinates. Nothing downstream parses a
    display name back into mode/fan/temp: the display grammar is a
    human surface that converts units live and freezes at mint time,
    so reading state out of it would be a guess dressed as a fact.
    Callers always know what they sent, so they say it.

    ``matrix_cell`` and ``power`` are mutually exclusive by
    construction, the same way ``CellHit`` keeps them apart on the hear
    side. Both None means a send with no state meaning: a flat device's
    mapped command, or an extras button on a matrix device.
    """

    device_id: str
    command_id: str | None = None
    command_name: str = ""
    # {"mode", "fan", "swing", "temp"} -- a lattice cell's coordinates.
    # A pinned send of a merged group adds spanned, members, temp_free.
    matrix_cell: dict[str, Any] | None = field(default=None)
    # "off" | "on" -- the matrix's own power codes.
    power: str | None = None
    # The send was a starred command, so it IS an HA preset selection.
    starred: bool = False
    origin: str = ORIGIN_MANAGER
    # Nothing went out: a pinned device followed a power toggle its
    # remote heard (GH #183, the module docstring). Read it before
    # treating this as bytes on the air.
    heard: bool = False
    # A full climate frame sent to start an off unit, not a running adjustment.
    matrix_start: bool = False
