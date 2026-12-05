"""The Mirror and the glyphs record the dittos that were sent (review of #358,
finding 5).

Since #358 a Ditto count reaches the air only for a protocol whose repeat
is a real ditto (NEC, Apple, JVC, Kaseikyo), and only on a rebuilt send:
a code sent as captured carries its repeats in its bytes. The Mirror is
the record of what HAIR sent, so it records the dittos that went out (0
otherwise), and the ditto glyph on every list surface shows only where
the count is sent. Made-up codes throughout.
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

import homeassistant.components.infrared as _infrared_mod
import pytest

from custom_components.hair.ir_command import build_decoded_command, raw_to_pronto
from custom_components.hair.models import IRCommand, IRDevice, UnknownSignal
from custom_components.hair.tests.test_capture_dittos import _monitor
from custom_components.hair.tests.test_decoded_tx_consistency import (
    _make_device_manager,
)

pytest.importorskip("infrared_protocols")

SRC = Path(__file__).parents[1] / "frontend" / "src"


def _pronto(protocol: str, address: int, command: int) -> str:
    built = build_decoded_command(protocol, address, command)
    return raw_to_pronto(list(built.get_raw_timings()), frequency=38000)


_ROWS = {
    # label: (address, command), made up
    "NEC": (0x10, 0x20),
    "SAMSUNG32": (0x1234, 0x56),
}


def _fields(protocol: str) -> dict:
    address, command = _ROWS[protocol]
    return {
        "protocol": "PRONTO",
        "code": _pronto(protocol, address, command),
        "frequency": 38000,
        "decoded_protocol": protocol,
        "decoded_address": address,
        "decoded_command": command,
        "decoded_fingerprint": f"{protocol}:{address:#x}:{command:#x}",
    }


async def _device_send_dittos(fake_hass, protocol: str, **knobs) -> int:
    """Send one device command; the dittos on what reached the emitter,
    which is what the Mirror reads off the command."""
    manager = _make_device_manager(fake_hass)
    device = IRDevice(name="TV", emitter_entity_ids=["infrared.e"])
    row = IRCommand(name="Button", repeat_count=2, **_fields(protocol))
    for key, value in knobs.items():
        setattr(row, key, value)
    device.add_command(row)
    manager._store.add_device(device)
    with patch.object(_infrared_mod, "async_send_command", AsyncMock()) as send:
        await manager.async_send_command(device.id, row.id)
    return send.call_args.args[2].repeat_count


class TestTheDeviceSend:
    @pytest.mark.asyncio
    async def test_nec_records_its_dittos(self, fake_hass):
        assert await _device_send_dittos(fake_hass, "NEC") == 2

    @pytest.mark.asyncio
    async def test_a_whole_frame_protocol_records_none(self, fake_hass):
        assert await _device_send_dittos(fake_hass, "SAMSUNG32") == 0

    @pytest.mark.asyncio
    async def test_a_code_sent_as_captured_records_none(self, fake_hass):
        """PRONTO sends the stored bytes; the count adds nothing."""
        assert await _device_send_dittos(fake_hass, "NEC", tx_force_raw=True) == 0


async def _test_send_dittos(fake_hass, protocol: str, **fields) -> int:
    """The Sniffer or Clipper Test of one signal; the dittos the Mirror
    was told about."""
    signal = UnknownSignal(id="s1", fingerprint="s1", repeat_count=2,
                           **{**_fields(protocol), **fields})
    monitor, _ = _monitor(fake_hass, signal)
    with (
        patch.object(_infrared_mod, "async_send_command", AsyncMock()),
        patch.object(monitor, "record_send", wraps=monitor.record_send) as record,
    ):
        result = await monitor.test_signal("s1", "infrared.e")
    assert result["success"]
    return record.call_args.kwargs["repeat_count"]


class TestTheCatalogTest:
    @pytest.mark.asyncio
    async def test_nec_records_its_dittos(self, fake_hass):
        assert await _test_send_dittos(fake_hass, "NEC") == 2

    @pytest.mark.asyncio
    async def test_a_whole_frame_protocol_records_none(self, fake_hass):
        assert await _test_send_dittos(fake_hass, "SAMSUNG32") == 0

    @pytest.mark.asyncio
    async def test_a_code_sent_as_captured_records_none(self, fake_hass):
        assert await _test_send_dittos(fake_hass, "NEC", tx_force_raw=True) == 0


class TestTheGlyph:
    KNOBS = (SRC / "ir-tx-knobs.ts").read_text(encoding="utf-8")

    def test_the_glyph_shows_only_where_the_count_is_sent(self):
        render = self.KNOBS[self.KNOBS.index("    render() {"):]
        assert "isDittoable(this.protocol, this.bypassed)" in render

    @pytest.mark.parametrize(
        "host",
        ["ir-clips.ts", "ir-pluck.ts", "ir-mirror.ts", "ir-command-row.ts",
         "ir-save-perfect-dialog.ts"],
    )
    def test_every_host_names_the_protocol(self, host):
        text = (SRC / host).read_text(encoding="utf-8")
        for block in re.findall(r"<ir-tx-knobs(.*?)></ir-tx-knobs>", text, re.S):
            assert ".protocol=" in block, host


# ---------------------------------------------------------------------------
# Signed wigs (finding 3): a signature vouches for the codes and their
# settings, not for how many frames HAIR sends on a whole-frame protocol
# ---------------------------------------------------------------------------


class TestASignedWigRow:
    @pytest.mark.asyncio
    async def test_a_samsung32_row_at_ditto_1_adopts_and_sends_one_frame(
        self, fake_hass
    ):
        """The row's digest still hashes its stored count, so a signature
        made when that count went out as a second frame still verifies;
        the row adopts with the count kept, and sends one frame."""
        from types import SimpleNamespace

        from custom_components.hair.websocket_api import _command_from_wig_signal
        from custom_components.hair.wig_format import row_digest
        from custom_components.hair.wig_identity import wig_signal_identity

        pronto = _pronto("SAMSUNG32", 0x1234, 0x56)
        # What a signature made before #358 covered, unchanged now.
        assert row_digest(pronto, 1) != row_digest(pronto, 0)
        ident = wig_signal_identity(pronto)
        assert ident is not None and ident.decoded_protocol == "SAMSUNG32"
        signal = SimpleNamespace(
            alias="Eject", send_count=1, ditto_count=1,
            bypass_protocol=False, send_spacing_ms=None,
        )
        command = _command_from_wig_signal(signal, ident, set(), {}, 1)
        assert command.repeat_count == 1, "the wig's value, kept"

        manager = _make_device_manager(fake_hass)
        device = IRDevice(name="Player", emitter_entity_ids=["infrared.e"])
        device.add_command(command)
        manager._store.add_device(device)
        with patch.object(_infrared_mod, "async_send_command", AsyncMock()) as send:
            await manager.async_send_command(device.id, command.id)
        timings = list(send.call_args.args[2].get_raw_timings())
        leaders = sum(
            1 for i, value in enumerate(timings)
            if i % 2 == 0 and abs(value - 4500) < 200
        )
        assert leaders == 1, "one frame on the air"

    def test_the_wig_format_says_so(self):
        doc = (Path(__file__).parents[3] / "docs" / "wig-format.md").read_text(
            encoding="utf-8"
        )
        assert "not for how many frames" in doc
