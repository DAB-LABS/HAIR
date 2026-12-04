"""A transmitter that declares its chip's whole span, gaps and all.

ESPHome tells Home Assistant one frequency range per radio entity, so a
CC1101 config declares 300 to 928 MHz although the chip cannot tune 348
to 387 or 464 to 779 MHz. A send asked for in a gap goes nowhere, and
HAIR would still call it sent. HAIR reads an ESPHome transmitter that
declares exactly that span as the chip's three bands, so a send in a gap
is refused before anything goes out, by the rule the picker and the send
already share. Every frequency here is made up for the test.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.hair import rf_send
from custom_components.hair.const import (
    CC1101_BANDS_HZ,
    CC1101_SPAN_HZ,
    RF_FREQUENCY_UNSUPPORTED,
)
from custom_components.hair.rf_send import SendRefusedError
from custom_components.hair.tests import test_rf_send as _send
from custom_components.hair.tests.test_rf_send import (
    ATHOM_TX,
    CC1101_TX,
    RM4_TX,
    _device,
    _radio_command,
)

# The send tests' own fixtures: core's radio send recorded, never sent.
captures = _send.captures
keyfob = _send.keyfob
manager = _send.manager
radio = _send.radio

MHZ = 1_000_000


@pytest.fixture
def esphome_cc1101(monkeypatch):
    """The CC1101 transmitter is ESPHome's; the others are not."""
    platforms = {CC1101_TX: "esphome", ATHOM_TX: "esphome", RM4_TX: "broadlink"}
    monkeypatch.setattr(
        "custom_components.hair.send_plan.emitter_platform",
        lambda hass, entity_id: platforms.get(entity_id),
    )
    return platforms


def _declare(fake_hass, entity_id, ranges):
    component = fake_hass.data["radio_frequency_component"]
    entity = MagicMock()
    entity.supported_frequency_ranges = ranges
    original = component.get_entity

    def get_entity(asked):
        return entity if asked == entity_id else original(asked)

    component.get_entity = get_entity


class TestTheChipsBands:
    def test_the_span_and_bands_are_the_datasheets(self):
        assert CC1101_SPAN_HZ == (300 * MHZ, 928 * MHZ)
        assert CC1101_BANDS_HZ == (
            (300 * MHZ, 348 * MHZ),
            (387 * MHZ, 464 * MHZ),
            (779 * MHZ, 928 * MHZ),
        )

    def test_an_esphome_transmitter_declaring_the_span_reads_as_three_bands(
        self, fake_hass, radio, esphome_cc1101
    ):
        assert rf_send.transmitter_ranges(fake_hass, CC1101_TX) == list(CC1101_BANDS_HZ)

    def test_the_same_span_on_another_platform_is_read_as_declared(
        self, fake_hass, radio, esphome_cc1101
    ):
        esphome_cc1101[CC1101_TX] = "some_other_radio"
        assert rf_send.transmitter_ranges(fake_hass, CC1101_TX) == [CC1101_SPAN_HZ]

    def test_a_platform_hair_cannot_tell_is_read_as_declared(
        self, fake_hass, radio, esphome_cc1101
    ):
        esphome_cc1101.pop(CC1101_TX)
        assert rf_send.transmitter_ranges(fake_hass, CC1101_TX) == [CC1101_SPAN_HZ]

    @pytest.mark.parametrize("ranges", [
        [(300 * MHZ, 900 * MHZ)],
        [(310 * MHZ, 928 * MHZ)],
        [(433_920_000, 433_920_000)],
        [(300 * MHZ, 348 * MHZ), (387 * MHZ, 464 * MHZ)],
        [(300 * MHZ, 928 * MHZ), (433 * MHZ, 434 * MHZ)],
    ])
    def test_anything_else_an_esphome_transmitter_declares_is_trusted(
        self, fake_hass, radio, esphome_cc1101, ranges
    ):
        _declare(fake_hass, CC1101_TX, ranges)
        assert rf_send.transmitter_ranges(fake_hass, CC1101_TX) == ranges


class TestTheFitInAGap:
    @pytest.mark.parametrize("hz", [
        360 * MHZ, 348_000_001, 386_999_999, 464_000_001, 600 * MHZ, 778_999_999,
    ])
    def test_a_frequency_in_a_gap_does_not_fit(self, fake_hass, radio, esphome_cc1101, hz):
        fit = rf_send.transmitter_fit(fake_hass, CC1101_TX, hz)
        assert not fit.ok
        assert fit.code == RF_FREQUENCY_UNSUPPORTED

    @pytest.mark.parametrize("hz", [
        300 * MHZ, 315 * MHZ, 348 * MHZ, 387 * MHZ, 433_920_000, 464 * MHZ,
        779 * MHZ, 868_350_000, 928 * MHZ,
    ])
    def test_a_frequency_in_a_band_fits_as_asked(self, fake_hass, radio, esphome_cc1101, hz):
        fit = rf_send.transmitter_fit(fake_hass, CC1101_TX, hz)
        assert fit.ok
        assert fit.send_hz == hz
        assert not fit.substituted


class TestTheSend:
    def test_a_gap_send_on_the_chip_alone_is_refused_before_the_air(
        self, fake_hass, radio, esphome_cc1101, keyfob
    ):
        command = _radio_command(keyfob.frame, rf_frequency_hz=360 * MHZ)
        with pytest.raises(SendRefusedError) as caught:
            rf_send.plan_radio_send(fake_hass, command, [CC1101_TX], "Plug")
        assert caught.value.code == RF_FREQUENCY_UNSUPPORTED
        assert "360" in str(caught.value)
        assert radio.sent == []

    @pytest.mark.asyncio
    async def test_a_refused_gap_send_is_never_in_the_mirror(
        self, manager, radio, esphome_cc1101, keyfob
    ):
        monitor = MagicMock()
        manager._signal_monitor = MagicMock(return_value=monitor)
        manager._store.get_device = MagicMock(return_value=_device(
            [CC1101_TX], _radio_command(keyfob.frame, rf_frequency_hz=360 * MHZ)
        ))
        with pytest.raises(SendRefusedError):
            await manager.async_send_command("dev1", "c1")
        monitor.record_send_rf.assert_not_called()
        assert radio.sent == []

    @pytest.mark.asyncio
    async def test_a_band_send_is_unaffected(self, manager, radio, esphome_cc1101, keyfob):
        manager._store.get_device = MagicMock(
            return_value=_device([CC1101_TX], _radio_command(keyfob.frame))
        )
        await manager.async_send_command("dev1", "c1")
        assert [(e, c.frequency) for e, c in radio.sent] == [(CC1101_TX, 433_920_000)]


class TestTheSkippedTransmitter:
    """One transmitter sends, another cannot take the band: the Test says so."""

    @pytest.mark.asyncio
    async def test_the_send_reports_a_transmitter_that_cannot_take_the_band(
        self, manager, radio, esphome_cc1101, keyfob
    ):
        manager._store.get_device = MagicMock(return_value=_device(
            [ATHOM_TX, CC1101_TX], _radio_command(keyfob.frame, rf_frequency_hz=315 * MHZ)
        ))
        skipped: list[dict] = []
        await manager.async_send_command("dev1", "c1", rf_skipped=skipped)
        assert [e for e, _ in radio.sent] == [CC1101_TX]
        assert skipped == [
            {"entity_id": ATHOM_TX, "name": "athom_rf_transmitter", "band": "315"},
        ]

    @pytest.mark.asyncio
    async def test_a_transmitter_that_is_down_is_not_a_band_skip(
        self, manager, radio, esphome_cc1101, keyfob
    ):
        radio.states[ATHOM_TX].state = "unavailable"
        manager._store.get_device = MagicMock(return_value=_device(
            [ATHOM_TX, CC1101_TX], _radio_command(keyfob.frame)
        ))
        skipped: list[dict] = []
        await manager.async_send_command("dev1", "c1", rf_skipped=skipped)
        assert skipped == []

    @pytest.mark.asyncio
    async def test_nothing_is_reported_when_every_transmitter_took_it(
        self, manager, radio, esphome_cc1101, keyfob
    ):
        manager._store.get_device = MagicMock(return_value=_device(
            [ATHOM_TX, CC1101_TX], _radio_command(keyfob.frame)
        ))
        skipped: list[dict] = []
        await manager.async_send_command("dev1", "c1", rf_skipped=skipped)
        assert skipped == []
        assert sorted(e for e, _ in radio.sent) == sorted([ATHOM_TX, CC1101_TX])

    @pytest.mark.asyncio
    async def test_a_gap_on_one_transmitter_sends_on_the_other(
        self, manager, radio, esphome_cc1101, keyfob
    ):
        _declare(manager._hass, RM4_TX, [(350 * MHZ, 370 * MHZ)])
        manager._store.get_device = MagicMock(return_value=_device(
            [CC1101_TX, RM4_TX], _radio_command(keyfob.frame, rf_frequency_hz=360 * MHZ)
        ))
        skipped: list[dict] = []
        await manager.async_send_command("dev1", "c1", rf_skipped=skipped)
        assert [e for e, _ in radio.sent] == [RM4_TX]
        assert [s["entity_id"] for s in skipped] == [CC1101_TX]


class TestTheTestAnswer:
    @pytest.mark.asyncio
    async def test_the_test_answer_names_the_transmitter_that_could_not_send(
        self, fake_hass
    ):
        from unittest.mock import AsyncMock

        from custom_components.hair.tests.test_websocket_api import (
            _make_connection,
            _wire_hass,
        )
        from custom_components.hair.websocket_api import ws_send_command

        skip = {"entity_id": ATHOM_TX, "name": "Office puck", "band": "315"}

        async def send(device_id, command_id, heard_future=None, rf_skipped=None):
            rf_skipped.append(skip)

        manager = MagicMock()
        manager.async_send_command = AsyncMock(side_effect=send)
        _wire_hass(fake_hass, manager=manager)
        conn = _make_connection()
        await ws_send_command(
            fake_hass, conn,
            {"id": 7, "type": "hair/command/send", "device_id": "d1", "command_id": "c1"},
        )
        conn.send_result.assert_called_once_with(
            7, {"sent": True, "heard": False, "receiver": None, "skipped": [skip]}
        )


class TestThePanelLine:
    """The Test line's string and where the panel reads it (source pins)."""

    SRC = __import__("pathlib").Path(__file__).parent.parent / "frontend" / "src"

    def test_every_locale_has_the_line_with_its_three_values(self):
        import json

        locales = sorted((self.SRC / "locales").glob("*.json"))
        assert len(locales) == 12
        for path in locales:
            line = json.loads(path.read_text(encoding="utf-8"))["devdetail.sent_cmd_skipped"]
            for value in ("{name}", "{transmitters}", "{band}"):
                assert value in line, path.name

    def test_the_device_test_reads_the_skipped_transmitters(self):
        detail = (self.SRC / "ir-device-detail.ts").read_text(encoding="utf-8")
        assert "sentSkippedKey(command.name, result.skipped)" in detail
        errors = (self.SRC / "rf-errors.ts").read_text(encoding="utf-8")
        assert '"devdetail.sent_cmd_skipped"' in errors


class TestTheEntityState:
    @pytest.mark.asyncio
    async def test_a_refused_send_leaves_the_entity_as_it_was(self):
        from custom_components.hair.models import EntityConfig
        from custom_components.hair.tests.test_entities import TestHAIRLightEntity, _cmd

        entity, manager = TestHAIRLightEntity()._make(
            command_mapping={"turn_off": "Off"}, commands=[_cmd("c1", "Off")],
        )
        assert isinstance(entity._entity_config, EntityConfig)
        entity._is_on = True
        manager.async_send_command.side_effect = SendRefusedError(
            RF_FREQUENCY_UNSUPPORTED, "Plug has no radio transmitter that can send 360 MHz"
        )
        with pytest.raises(SendRefusedError):
            await entity.async_turn_off()
        assert entity._is_on is True
