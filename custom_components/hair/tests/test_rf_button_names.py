"""Button names on a Remote made from the Sniffer.

A row's own name (its alias) wins. Without one, an MC64 row is named
as its two-line Sniffer row shows it, "Channel 6 · Button 1" (the
panel's ``channelButton``), instead of its raw identity; the same words
are an attribute on its entities. Rows of
other families keep today's fallback. Entity ids already made are not
touched: they come from the trigger's id. Every value here is made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.hair.event import HAIRTriggerButtonEntity, HAIRTriggerEventEntity
from custom_components.hair.models import IRTrigger, TriggerRemote, UnknownDevice, UnknownSignal
from custom_components.hair.rf_family import channel_button
from custom_components.hair.signal_monitor import SignalMonitor
from custom_components.hair.tests.test_signal_monitor import (
    _make_hair_store,
    _make_hass,
    _make_signal_store,
)


class TestTheLabel:
    def test_the_same_rows_as_the_panel(self):
        # The cases of test_rf_rolling_learn_pick_js.TestChannelAndButton.
        assert [channel_button(fp) for fp in (
            "RF:mc64:81C003-82:01",
            "RF:mc64:81C003-85:13",
            "RF:mc64:81C003-80:02",
            "RF:mc64:81C003-05:04",
            "RF:somfy_rts:0C0FFE:2",
            "RF:mc64:81C003:01",
            "NEC:0x04:0x08",
            None,
        )] == [
            ("C2·B1", "Channel 2 · Button 1"),
            ("C5·B13", "Channel 5 · Button 13"),
            ("C0·B2", "Channel 0 · Button 2"),
            ("C5·B4", "Channel 5 · Button 4"),
            None, None, None, None,
        ]


async def _copy(rows):
    hass = _make_hass()
    store = _make_signal_store(hass)
    hair_store = _make_hair_store()
    monitor = SignalMonitor(hass, store, hair_store)
    card = UnknownDevice(label="Remote 48", source="sniffed")
    for alias, decoded in rows:
        card.signals.append(UnknownSignal(
            fingerprint=f"fp-{decoded}", protocol="raw", alias=alias,
            decoded_fingerprint=decoded,
        ))
    store.add_device(card)
    remote = TriggerRemote(name="Remote 48")
    hair_store.get_trigger_remote = MagicMock(return_value=remote)
    hair_store.add_trigger = MagicMock()
    result = await monitor.copy_signals_to_trigger_remote(card.id, remote.id)
    return [t.name for t in result["triggers"]]


@pytest.mark.asyncio
class TestMakeARemote:
    async def test_the_alias_wins(self):
        assert await _copy([("Up", "RF:mc64:81C003-86:01")]) == ["Up"]

    async def test_an_mc64_row_without_one_takes_its_rows_name(self):
        assert await _copy([("", "RF:mc64:81C003-86:01")]) == ["Channel 6 · Button 1"]

    async def test_other_rows_keep_todays_fallback(self):
        assert await _copy([("", "RF:ev1527:950E4:1"), ("", None)]) == [
            "RF:ev1527:950E4:1", "Signal 2",
        ]


class TestTheLongForm:
    def _trigger(self, name, decoded):
        return IRTrigger(name=name, signal_fingerprint="fp", protocol="raw", code=None,
                         decoded_fingerprint=decoded)

    def test_both_entities_carry_it(self):
        trigger = self._trigger("Channel 6 · Button 1", "RF:mc64:81C003-86:01")
        for cls in (HAIRTriggerEventEntity, HAIRTriggerButtonEntity):
            entity = cls(trigger)
            assert entity.extra_state_attributes == {"channel_button": "Channel 6 · Button 1"}

    def test_a_renamed_row_keeps_it(self):
        trigger = self._trigger("Blind up", "RF:mc64:81C003-86:01")
        entity = HAIRTriggerButtonEntity(trigger)
        assert entity.extra_state_attributes == {"channel_button": "Channel 6 · Button 1"}

    def test_other_rows_have_none(self):
        trigger = self._trigger("Power", "NEC:0x04:0x08")
        for cls in (HAIRTriggerEventEntity, HAIRTriggerButtonEntity):
            assert cls(trigger).extra_state_attributes is None

    def test_the_unique_id_is_the_triggers_as_before(self):
        trigger = self._trigger("Channel 6 · Button 1", "RF:mc64:81C003-86:01")
        assert HAIRTriggerEventEntity(trigger)._attr_unique_id == f"hair_trigger_{trigger.id}"
