"""MC64 presses as triggers, never sent, and checked for replays.

A press is filed by its fixed part (the address, the channel and the
button), so every press of one button lands on one row of the remote's
one card. A press whose counter is not ahead of the last one heard on
that channel is a replay and fires nothing. A captured MC64 code is
never sent. Frames are built by ``test_rf_family_mc64``; every value is
made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.hair import rf_family
from custom_components.hair.const import RF_ROLLING_CODE
from custom_components.hair.rf_family import rolling_identity
from custom_components.hair.rf_replay import HELD, NEW, REPLAY, RollingReplay
from custom_components.hair.rf_send import SendRefusedError, plan_radio_send, rolling_row
from custom_components.hair.tests.test_rf_family_mc64 import _bytes, _capture, _frame
from custom_components.hair.tests.test_rf_hear import _monitor
from custom_components.hair.tests.test_rf_rolling_triggers import (
    _decoded_fingerprints,
    _hear,
    _with_triggers,
)
from custom_components.hair.tests.test_rf_send import _row


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


def _press(counter: int, **kwargs) -> list[int]:
    return _capture(_bytes(counter=counter, **kwargs))


def _read(counter: int, **kwargs):
    return rolling_identity(_frame(_bytes(counter=counter, **kwargs)))


class TestNeverSent:
    def test_the_air_refuses_it(self, fake_hass):
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, _row(_frame()), [], "Blind")
        assert err.value.code == RF_ROLLING_CODE

    def test_it_is_in_the_rolling_families(self):
        assert "mc64" in rf_family.ROLLING_FAMILIES


class TestReplay:
    def test_ahead_is_new_and_behind_is_a_replay(self):
        replay = RollingReplay()
        assert replay.check(_read(100), 1.0) == NEW
        assert replay.check(_read(106), 10.0) == NEW
        assert replay.check(_read(100), 20.0) == REPLAY
        assert replay.check(_read(106), 30.0) == REPLAY

    def test_the_same_count_soon_after_is_held(self):
        replay = RollingReplay()
        assert replay.check(_read(100), 1.0) == NEW
        assert replay.check(_read(100), 1.5) == HELD

    def test_a_channels_buttons_share_its_counter(self):
        replay = RollingReplay()
        assert replay.check(_read(100, button=0x01), 1.0) == NEW
        assert replay.check(_read(106, button=0x02), 10.0) == NEW
        assert replay.check(_read(103, button=0x01), 20.0) == REPLAY

    def test_each_channel_keeps_its_own_counter(self):
        replay = RollingReplay()
        assert replay.check(_read(700, channel=0x42), 1.0) == NEW
        assert replay.check(_read(20, channel=0x43), 10.0) == NEW
        assert replay.check(_read(26, channel=0x43), 20.0) == NEW

    def test_the_counter_wraps(self):
        replay = RollingReplay()
        assert replay.check(_read(0xFFFC), 1.0) == NEW
        assert replay.check(_read(0x0002), 10.0) == NEW

    def test_the_receivers_peek_moves_nothing(self):
        """The receiver callback asks with ``record=False`` before the
        press goes on: nothing is stored, nothing restamped."""
        replay = RollingReplay()
        assert replay.check(_read(100), 1.0, record=False) == NEW
        assert dict(replay._mc64) == {}
        assert replay.check(_read(100), 1.0) == NEW
        assert replay.check(_read(106), 5.0, record=False) == NEW
        assert replay.check(_read(100), 1.5, record=False) == HELD
        assert [entry for entry in replay._mc64.values()] == [(100, 1.0)]
        assert replay.check(_read(100), 30.0, record=False) == REPLAY


@pytest.mark.asyncio
class TestHearing:
    async def test_presses_of_one_button_are_one_row(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        manager = _with_triggers(monitor)
        await _hear(fake_hass, monitor, [_press(c) for c in (100, 106, 112)])
        devices = store.get_all_devices()
        assert len(devices) == 1
        assert devices[0].fingerprint == "DEV:RF:mc64:3C7E19"
        rows = devices[0].signals
        assert len(rows) == 1 and rows[0].hit_count == 3
        assert rows[0].decoded_fingerprint == "RF:mc64:3C7E19-42:01"
        assert _decoded_fingerprints(manager) == ["RF:mc64:3C7E19-42:01"] * 3

    async def test_channels_and_buttons_are_rows_on_one_card(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _with_triggers(monitor)
        await _hear(fake_hass, monitor, [
            _press(100), _press(106, button=0x04), _press(20, channel=0x43),
        ])
        devices = store.get_all_devices()
        assert len(devices) == 1
        assert sorted(s.decoded_fingerprint for s in devices[0].signals) == [
            "RF:mc64:3C7E19-42:01", "RF:mc64:3C7E19-42:04", "RF:mc64:3C7E19-43:01",
        ]

    async def test_a_replayed_press_fires_nothing(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        manager = _with_triggers(monitor)
        await _hear(fake_hass, monitor, [_press(100), _press(106), _press(100)])
        assert manager.on_signal_captured.call_count == 2
        assert store.get_all_devices()[0].signals[0].hit_count == 2

    async def test_the_row_cannot_be_sent(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _with_triggers(monitor)
        await _hear(fake_hass, monitor, [_press(100)])
        assert rolling_row(store.get_all_devices()[0].signals[0]) == "mc64"

    async def test_the_drawer_names_it(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        _with_triggers(monitor)
        monitor._candy = MagicMock()
        await _hear(fake_hass, monitor, [_press(100)])
        assert rf_family.family_slots(_frame())["protocol"] == "MC64"
