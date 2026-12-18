"""Pairing an MC64 remote (a SmartWave RE606 blind remote).

Each channel of an MC64 remote keeps its own 16-bit counter, so a pairing
is the remote's address, with one counter per channel. A normal press
moves the counter by 6 (fast taps by 1 or 2), so a press is up to 6
counts and the window of 1,024 presses is 6,144 counts. Every value
here is made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_registry
from custom_components.hair.const import PAIR_WINDOW_PRESSES
from custom_components.hair.rf_family import rolling_device_key, rolling_identity
from custom_components.hair.rf_pairing import (
    BASELINE,
    HELD,
    LEARN_PAIRED,
    NEW,
    OUT_OF_STEP,
    REPLAY,
    RollingPairs,
)
from custom_components.hair.tests.test_rf_family_mc64 import _bytes, _capture, _frame
from custom_components.hair.tests.test_rf_hear import _monitor
from custom_components.hair.tests.test_rf_rolling_pairing import (
    NOW,
    _Disk,
    _hear,
    _pairs,
    _triggers,
)

MC64 = "mc64"
REMOTE = "3C7E19-42"


def _read(counter: int, **kwargs):
    return rolling_identity(_frame(_bytes(counter=counter, **kwargs)))


@pytest.mark.asyncio
class TestTheCounter:
    async def test_six_counts_a_press_and_a_16_bit_wrap(self):
        # The rule is the family's map's now (the registry).
        rule = rf_registry.counter_rule(MC64)
        assert rule.step == 6
        assert rule.modulo == 1 << 16
        assert PAIR_WINDOW_PRESSES * rule.step == 6144 == rule.window

    async def test_ahead_fires_behind_is_refused(self):
        pairs = await _pairs()
        pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(1006), 10.0, NOW) == NEW
        assert pairs.check(_read(1006), 10.5, NOW) == HELD
        assert pairs.check(_read(1007), 20.0, NOW) == NEW
        assert pairs.check(_read(1000), 30.0, NOW) == REPLAY
        assert pairs.get(MC64, REMOTE).refused == 1

    async def test_the_window_is_6144_counts(self):
        pairs = await _pairs()
        pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(1000 + 6144), 10.0, NOW) == NEW
        pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(1000 + 6145), 20.0, NOW) == OUT_OF_STEP

    async def test_out_of_step_comes_back_with_the_next_press(self):
        pairs = await _pairs()
        pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(9000), 10.0, NOW) == OUT_OF_STEP
        assert pairs.check(_read(9006), 20.0, NOW) == NEW

    async def test_the_counter_wraps(self):
        pairs = await _pairs()
        pairs.pair(MC64, REMOTE, "Blind", counter=0xFFFC, now_iso=NOW)
        assert pairs.check(_read(0x0002), 10.0, NOW) == NEW

    async def test_each_channel_keeps_its_own_counter(self):
        """The remote is paired once; each channel counts on its own, and
        one never heard takes its first press as its baseline."""
        pairs = await _pairs()
        pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        other = _read(20, channel=0x43)
        assert other.remote == "3C7E19-43"
        assert pairs.check(other, 10.0, NOW) == BASELINE
        assert pairs.get(MC64, REMOTE).counters == {REMOTE: 1000, "3C7E19-43": 20}


@pytest.mark.asyncio
class TestLearn:
    async def test_two_presses_of_one_button_pair_its_channel(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        for counter, at in ((300, 101.0), (306, 103.0)):
            pairs.learn_offer(_read(counter), at, NOW, name_for=lambda f, r: "Blind")
        status = pairs.learn_status(session.id, 104.0)
        assert status.state == LEARN_PAIRED
        assert (status.pairing.family, status.pairing.remote) == (MC64, "3C7E19")
        assert status.pairing.counters == {REMOTE: 306}


class TestTheCard:
    def test_the_card_is_the_address(self):
        assert rolling_device_key(MC64, REMOTE) == "DEV:RF:mc64:3C7E19"
        assert rolling_device_key(MC64, REMOTE) == _read(1).device_key

    def test_other_families_key_the_card_by_the_remote(self):
        assert rolling_device_key("secplus_v1", "00A1B2C") == "DEV:RF:secplus_v1:00A1B2C"
        assert rolling_device_key("somfy_rts", "1A2B3C") == "DEV:RF:somfy_rts:1A2B3C"

    def test_the_monitor_finds_it(self, fake_hass):
        from types import SimpleNamespace

        monitor, _store = _monitor(fake_hass)
        card = SimpleNamespace(id="card-9", fingerprint="DEV:RF:mc64:3C7E19", label="RE606")
        monitor._signal_store.get_device_by_fingerprint = MagicMock(
            side_effect=lambda fp: card if fp == card.fingerprint else None
        )
        assert monitor.rolling_card_id(MC64, REMOTE) == "card-9"
        assert monitor._rolling_remote_name(MC64, REMOTE) == "RE606"


@pytest.mark.asyncio
class TestHearing:
    async def test_a_paired_channel_fires_ahead_and_refuses_an_old_code(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = RollingPairs(fake_hass, store=_Disk())
        await monitor.rolling_pairs.async_load()
        monitor.rolling_pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        manager = _triggers(monitor)
        monitor._candy = MagicMock()
        with patch.object(monitor, "_candy_static_hit") as static:
            await _hear(fake_hass, monitor, [
                _capture(_bytes(counter=1006)),
                _capture(_bytes(counter=1012)),
                _capture(_bytes(counter=1006)),
            ])
        assert manager.on_signal_captured.call_count == 2
        assert [call.args[-1] for call in static.call_args_list] == ["paired_replay"]
        assert monitor.rolling_pairs.get(MC64, REMOTE).refused == 1


@pytest.mark.asyncio
class TestTheReceiversAnswer:
    """What an MC64 press answers the radio receiver (GH #368): True when a
    trigger knows the button, while a window HAIR opened is open on that
    receiver, or when the channel is paired and the press in step; False
    for a press nothing in HAIR knows and for a press played back."""

    async def _monitor(self, fake_hass, *, paired: bool, knows: bool = False):
        from custom_components.hair.tests.test_rf_rolling_pairing import TestTheAnswer

        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = RollingPairs(fake_hass, store=_Disk())
        await monitor.rolling_pairs.async_load()
        if paired:
            monitor.rolling_pairs.pair(MC64, REMOTE, "Blind", counter=1000, now_iso=NOW)
        manager = _triggers(monitor)
        manager.recognizes = MagicMock(return_value=knows)
        return monitor, TestTheAnswer()._answers

    async def test_the_frame_is_long_enough_for_a_window(self):
        from custom_components.hair import rf_frames
        from custom_components.hair.const import RF_UNREAD_MIN_EDGES

        analysis = rf_frames.analyze(_capture(_bytes(counter=1006)))
        assert analysis.body_edges >= RF_UNREAD_MIN_EDGES

    async def test_unpaired_with_no_window_and_no_trigger(self, fake_hass):
        monitor, answers = await self._monitor(fake_hass, paired=False)
        assert await answers(fake_hass, monitor, [_capture(_bytes(counter=1006))]) == [False]

    async def test_unpaired_with_a_trigger(self, fake_hass):
        monitor, answers = await self._monitor(fake_hass, paired=False, knows=True)
        assert await answers(fake_hass, monitor, [_capture(_bytes(counter=1006))]) == [True]

    async def test_unpaired_in_a_window_hair_opened(self, fake_hass):
        from custom_components.hair.tests.test_rf_hear import RECEIVER

        monitor, answers = await self._monitor(fake_hass, paired=False)
        monitor.window_opened(RECEIVER)
        assert await answers(fake_hass, monitor, [_capture(_bytes(counter=1006))]) == [True]

    async def test_paired_in_step_then_played_back(self, fake_hass):
        monitor, answers = await self._monitor(fake_hass, paired=True)
        assert await answers(fake_hass, monitor, [
            _capture(_bytes(counter=1006)),
            _capture(_bytes(counter=1012)),
            _capture(_bytes(counter=1006)),
        ]) == [True, True, False]
