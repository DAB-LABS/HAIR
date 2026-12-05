"""A ditto count reaches the encoder only where a ditto exists (GH #356).

Every command stores a Ditto count, 1 by default, and the panel offers
the box only for the protocols whose repeat is a real ditto: NEC, Apple,
JVC and Kaseikyo (``DITTO_PROTOCOLS`` in ir-tx-knobs.ts). For every other
protocol the box is greyed and says the count never reaches the wire.

The send did not agree. It handed the count to every encoder, and on
Samsung32, Sony, Sharp, RC-5, RC-6, Marantz, RCA, NEC42 and TDC-38 a
repeat is a WHOLE second frame. So a decoded Samsung32 row went out as two
frames by default, and a device that reads a second frame as a second
press (an NECx player's Eject, Menu or Info) undid each press.

The rule now lives in ``build_decoded_command``, the one door every
rebuild passes: the device send, the catalog Test and the send plan's
air and spacing estimates. Every value here is made up.
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import homeassistant.components.infrared as _infrared_mod
import pytest

from custom_components.hair.const import CommandCategory
from custom_components.hair.device_manager import DeviceManager
from custom_components.hair.entity_factory import EntityFactory
from custom_components.hair.ir_command import (
    DITTO_BIT_FAMILIES,
    DITTO_PROTOCOLS,
    build_decoded_command,
    raw_to_pronto,
    takes_dittos,
)
from custom_components.hair.models import IRCommand, IRDevice
from custom_components.hair.send_plan import build_like_send_path
from custom_components.hair.storage import HAIRStore

pytest.importorskip("infrared_protocols")

SRC = Path(__file__).parents[1] / "frontend" / "src"

# Made up: an extended Samsung32 address and a command byte.
_ADDRESS = 0x1234
_COMMAND = 0x56
_SAMSUNG_LEADER_US = 4500


def _leaders(timings: list[int]) -> int:
    """How many Samsung32 frames a timing list carries."""
    # A Pronto round trip lands the 4500 us leader a few us off.
    return sum(
        1 for i, value in enumerate(timings)
        if i % 2 == 0 and abs(value - _SAMSUNG_LEADER_US) < 200
    )


# Made up, per protocol where 0x12/0x34 is out of its range.
_FIELDS = {"RCA": (0xF, 0x2A), "KASEIKYO48": (0x2002, 0x00040100)}


def _frame(protocol: str, repeat_count: int = 0) -> list[int]:
    address, command_byte = _FIELDS.get(protocol, (0x12, 0x34))
    command = build_decoded_command(
        protocol, address, command_byte, repeat_count=repeat_count
    )
    assert command is not None, f"{protocol} left the rebuild tier"
    return list(command.get_raw_timings())


# ---------------------------------------------------------------------------
# The rule, at the door
# ---------------------------------------------------------------------------


def test_a_samsung32_row_with_its_default_ditto_count_is_one_frame():
    """The report's shape: the default count of 1, one frame on the air."""
    command = build_decoded_command(
        "SAMSUNG32", _ADDRESS, _COMMAND, repeat_count=1
    )
    timings = command.get_raw_timings()
    assert _leaders(timings) == 1
    assert len(timings) == 67
    assert command.repeat_count == 0


@pytest.mark.parametrize(
    "protocol",
    [
        "SAMSUNG32", "SONY12", "SONY15", "SONY20", "SHARP", "RC5", "RC6",
        "MARANTZ", "RCA", "NEC42", "NEC42EXT", "TDC38",
    ],
)
@pytest.mark.parametrize("repeat_count", [1, 3])
def test_a_whole_frame_protocol_ignores_the_ditto_count(
    protocol, repeat_count
):
    """Each of these repeats by sending the whole frame again, which is
    Send count's job. The count stays stored; it never reaches the air."""
    assert _frame(protocol, repeat_count) == _frame(protocol)


def test_nec_still_gets_its_dittos():
    """A real ditto, four entries each: 67, then 71, then 79."""
    assert len(_frame("NEC")) == 67
    assert len(_frame("NEC", 1)) == 71
    assert len(_frame("NEC", 3)) == 79


def test_jvc_still_gets_its_headerless_repeats():
    """JVC's repeat is the frame without its leader: a true ditto."""
    assert len(_frame("JVC")) == 35
    assert len(_frame("JVC", 1)) == 69


def test_kaseikyo_keeps_its_short_repeat_frame():
    """Kaseikyo's repeat is a 4-entry repeat frame, NEC's shape, in HAIR's
    encoder and the library's alike (review of #358, finding 1). Its
    labels carry the bit count, so the rule reads the family."""
    assert len(_frame("KASEIKYO48")) == 99
    assert len(_frame("KASEIKYO48", 1)) == 103
    assert len(_frame("KASEIKYO48", 3)) == 111
    assert _frame("KASEIKYO48", 1)[-3:] == [3368, -3368, 421]


def test_the_library_kaseikyo_repeats_the_same_way():
    """The class that would win if the library's decoder were adopted."""
    from infrared_protocols.commands.kaseikyo import KaseikyoCommand

    command = KaseikyoCommand(address=0x2002, data=bytes([0x01, 0x04, 0x00]))
    plain = len(command.get_raw_timings())
    command.repeat_count = 1
    assert len(command.get_raw_timings()) == plain + 4


@pytest.mark.parametrize(
    ("label", "takes"),
    [
        ("NEC", True), ("APPLE", True), ("JVC", True),
        ("KASEIKYO48", True), ("KASEIKYO56", True),
        ("NEC42", False), ("NEC42EXT", False), ("SAMSUNG32", False),
        ("SONY12", False), ("RC5", False), (None, False), ("", False),
    ],
)
def test_which_labels_take_dittos(label, takes):
    assert takes_dittos(label) is takes


def _panel_set(name: str) -> set[str]:
    text = (SRC / "ir-tx-knobs.ts").read_text(encoding="utf-8")
    match = re.search(
        name + r": ReadonlySet<string> = new Set\(\[(.*?)\]\)", text, re.S
    )
    assert match, f"{name} moved; this test reads it by shape"
    return set(re.findall(r'"([A-Z0-9]+)"', match.group(1)))


def test_the_send_and_the_panel_name_the_same_protocols():
    """The panel offers the Ditto box from ir-tx-knobs.ts; the send
    honours the count from ir_command.py. One list, read twice, and the
    same bit-count families."""
    assert _panel_set("DITTO_PROTOCOLS") == set(DITTO_PROTOCOLS)
    assert _panel_set("DITTO_BIT_FAMILIES") == set(DITTO_BIT_FAMILIES)


# ---------------------------------------------------------------------------
# The device send, end to end
# ---------------------------------------------------------------------------


class _FakeStore:
    def __init__(self, *args, **kwargs):
        self._data = None

    async def async_load(self):
        return self._data

    async def async_save(self, data):
        self._data = data


def _manager(hass) -> DeviceManager:
    with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
        store = HAIRStore(hass)
        store._loaded = True
        factory = EntityFactory(hass)
        with patch(
            "custom_components.hair.device_manager.dr.async_get",
            return_value=MagicMock(
                async_get_or_create=MagicMock(
                    return_value=MagicMock(id="ha-dev-1")
                ),
                async_get_device=MagicMock(return_value=None),
                async_remove_device=MagicMock(),
            ),
        ):
            return DeviceManager(hass, store, factory, "entry-1")


def _one_frame_timings() -> list[int]:
    return list(
        build_decoded_command("SAMSUNG32", _ADDRESS, _COMMAND)
        .get_raw_timings()
    )


def _samsung_row(**fields) -> IRCommand:
    """A learned Samsung32 button: its Pronto, its decode, and the
    default Ditto count of 1."""
    pronto = raw_to_pronto(_one_frame_timings(), frequency=38000)
    command = IRCommand(
        name="Eject",
        category=CommandCategory.CUSTOM,
        protocol="PRONTO",
        code=pronto,
        frequency=38000,
        decoded_protocol="SAMSUNG32",
        decoded_address=_ADDRESS,
        decoded_command=_COMMAND,
        decoded_fingerprint=f"SAMSUNG32:{_ADDRESS:#x}:{_COMMAND:#x}",
    )
    for key, value in fields.items():
        setattr(command, key, value)
    return command


async def _sent_timings(hass, command: IRCommand) -> list[list[int]]:
    """Send ``command`` once; every timing list the emitter was handed."""
    manager = _manager(hass)
    device = IRDevice(name="Player", emitter_entity_ids=["infrared.e"])
    device.add_command(command)
    manager._store.add_device(device)
    with patch.object(
        _infrared_mod, "async_send_command", AsyncMock()
    ) as ir_send:
        await manager.async_send_command(device.id, command.id)
    return [list(call.args[2].get_raw_timings()) for call in ir_send.call_args_list]


@pytest.mark.asyncio
async def test_a_learned_samsung32_button_goes_out_once(fake_hass):
    command = _samsung_row()
    assert command.repeat_count == 1, "the default the report ran on"
    sent = await _sent_timings(fake_hass, command)
    assert len(sent) == 1
    assert _leaders(sent[0]) == 1


@pytest.mark.asyncio
async def test_send_count_is_what_repeats_a_samsung32_frame(fake_hass):
    """Send count 3 is three frames, not six."""
    sent = await _sent_timings(fake_hass, _samsung_row(send_count=3))
    assert sum(_leaders(timings) for timings in sent) == 3


@pytest.mark.asyncio
async def test_spaced_send_count_is_three_frames_in_one_list(fake_hass):
    """The spaced path builds the repeats into one list: still three."""
    sent = await _sent_timings(
        fake_hass, _samsung_row(send_count=3, send_spacing_ms=200)
    )
    assert sum(_leaders(timings) for timings in sent) == 3


@pytest.mark.asyncio
async def test_pronto_sends_the_code_as_written(fake_hass):
    """The workaround the report can use today, pinned: a row switched
    to PRONTO sends its stored bytes, a trailing repeat included, and
    the Ditto count adds nothing."""
    frame = _one_frame_timings()
    tail = [-40_000, 4500, -4500, 560, -560, 560]
    pronto = raw_to_pronto(frame + tail, frequency=38000)
    sent = await _sent_timings(
        fake_hass,
        _samsung_row(code=pronto, tx_force_raw=True, repeat_count=3),
    )
    assert len(sent) == 1
    # The frame, then the short repeat: two leaders, one full frame.
    assert _leaders(sent[0]) == 2
    assert len(sent[0]) < 2 * len(frame)


def test_the_send_plan_measures_one_frame():
    """The air the gate, the echo ticket and the spacing box plan for is
    the frame that goes out, not two."""
    planned = build_like_send_path(_samsung_row())
    assert _leaders(list(planned.get_raw_timings())) == 1
