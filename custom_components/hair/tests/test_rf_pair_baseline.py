"""A paired remote and a played-back press.

Two rules keep a recording of a paired remote from firing anything:

- Pair again keeps the counters of the channels the pairing already had.
  Only Forget clears them.
- A channel's first press after pairing is filed and becomes its
  baseline, but fires nothing. The next press, ahead of it, fires.

Every value here is made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair.rf_family import rolling_identity
from custom_components.hair.rf_pairing import (
    BASELINE,
    HELD,
    NEW,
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
ADDRESS = "3C7E19"
CH42 = f"{ADDRESS}-42"
CH40 = f"{ADDRESS}-40"


def _read(counter: int, channel: int = 0x42):
    return rolling_identity(_frame(_bytes(counter=counter, channel=channel)))


@pytest.mark.asyncio
class TestPairAgain:
    async def test_pair_again_keeps_the_channels_it_had(self):
        pairs = await _pairs()
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        pairs.check(_read(5, channel=0x40), 10.0, NOW)
        pairs.check(_read(11, channel=0x40), 20.0, NOW)
        # Pair again from channel 42: channel 40 keeps its counter.
        pairs.pair(MC64, CH42, "Blind", counter=1012, now_iso=NOW)
        assert pairs.get(MC64, ADDRESS).counters == {CH42: 1012, CH40: 11}
        # So channel 40's old code is refused, not taken as a baseline.
        assert pairs.check(_read(5, channel=0x40), 30.0, NOW) == REPLAY

    async def test_pair_again_from_another_channel_keeps_the_first(self):
        pairs = await _pairs()
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        pairs.pair(MC64, CH40, "Blind", counter=50, now_iso=NOW)
        assert pairs.get(MC64, ADDRESS).counters == {CH42: 1000, CH40: 50}

    async def test_forget_clears_them(self):
        pairs = await _pairs()
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        pairs.check(_read(5, channel=0x40), 10.0, NOW)
        assert pairs.forget(MC64, ADDRESS) is True
        pairs.pair(MC64, CH42, "Blind", counter=1006, now_iso=NOW)
        assert pairs.get(MC64, ADDRESS).counters == {CH42: 1006}

    async def test_pair_again_starts_the_refused_count_afresh(self):
        pairs = await _pairs()
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        pairs.check(_read(990), 10.0, NOW)
        assert pairs.get(MC64, ADDRESS).refused == 1
        pairs.pair(MC64, CH42, "Blind", counter=1006, now_iso=NOW)
        assert pairs.get(MC64, ADDRESS).refused == 0

    async def test_a_family_with_one_counter_pairs_as_before(self):
        pairs = await _pairs()
        pairs.pair("secplus_v1", "368B624E", "Gate", counter=300, now_iso=NOW)
        pairs.pair("secplus_v1", "368B624E", "Gate", counter=309, now_iso=NOW)
        assert pairs.get("secplus_v1", "368B624E").counters == {"368B624E": 309}


@pytest.mark.asyncio
class TestTheBaseline:
    async def test_a_new_channels_first_press_is_its_baseline(self):
        pairs = await _pairs()
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(5, channel=0x40), 10.0, NOW) == BASELINE
        assert pairs.get(MC64, ADDRESS).counters == {CH42: 1000, CH40: 5}
        # More of that press is held, as any press is.
        assert pairs.check(_read(5, channel=0x40), 10.3, NOW) == HELD
        # The next press, ahead of it, fires.
        assert pairs.check(_read(11, channel=0x40), 20.0, NOW) == NEW
        # And the baseline played back is refused.
        assert pairs.check(_read(5, channel=0x40), 30.0, NOW) == REPLAY

    async def test_the_peek_says_baseline_and_takes_nothing_on(self):
        pairs = await _pairs()
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(5, channel=0x40), 10.0, NOW, record=False) == BASELINE
        assert pairs.get(MC64, ADDRESS).counters == {CH42: 1000}

    async def test_the_baseline_is_saved(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        pairs.check(_read(5, channel=0x40), 10.0, NOW)
        disk.write_delayed()
        again = await _pairs(disk)
        assert again.check(_read(11, channel=0x40), 20.0, NOW) == NEW


@pytest.mark.asyncio
class TestThroughTheMonitor:
    async def _paired(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        monitor.rolling_pairs = RollingPairs(fake_hass, store=_Disk())
        await monitor.rolling_pairs.async_load()
        monitor.rolling_pairs.pair(MC64, CH42, "Blind", counter=1000, now_iso=NOW)
        return monitor, store, _triggers(monitor)

    async def test_a_new_channel_fires_at_its_second_press(self, fake_hass):
        monitor, store, manager = await self._paired(fake_hass)
        await _hear(fake_hass, monitor, [_capture(_bytes(counter=20, channel=0x40))])
        # Filed, so its row and the receiver show it, but nothing fired.
        manager.on_signal_captured.assert_not_called()
        assert any(
            s.decoded_fingerprint.startswith(f"RF:mc64:{CH40}:")
            for d in store.get_all_devices() for s in d.signals
        )
        await _hear(fake_hass, monitor, [_capture(_bytes(counter=26, channel=0x40))])
        assert manager.on_signal_captured.call_count == 1

    async def test_a_known_channel_fires_at_once(self, fake_hass):
        monitor, _store, manager = await self._paired(fake_hass)
        await _hear(fake_hass, monitor, [_capture(_bytes(counter=1006))])
        assert manager.on_signal_captured.call_count == 1

    async def test_a_played_back_press_after_pair_again_fires_nothing(self, fake_hass):
        monitor, _store, manager = await self._paired(fake_hass)
        await _hear(fake_hass, monitor, [
            _capture(_bytes(counter=20, channel=0x40)),
            _capture(_bytes(counter=26, channel=0x40)),
        ])
        assert manager.on_signal_captured.call_count == 1
        monitor.rolling_pairs.pair(MC64, CH42, "Blind", counter=1012, now_iso=NOW)
        await _hear(fake_hass, monitor, [_capture(_bytes(counter=26, channel=0x40))])
        assert manager.on_signal_captured.call_count == 1
        assert monitor.rolling_pairs.get(MC64, ADDRESS).refused == 1

    async def test_the_receiver_is_told_nothing_was_recognized(self, fake_hass):
        from custom_components.hair.tests.test_rf_rolling_pairing import TestTheAnswer

        monitor, _store, manager = await self._paired(fake_hass)
        manager.recognizes = MagicMock(return_value=True)
        answers = await TestTheAnswer()._answers(fake_hass, monitor, [
            _capture(_bytes(counter=20, channel=0x40)),
            _capture(_bytes(counter=26, channel=0x40)),
        ])
        assert answers == [False, True]

    async def test_candy_says_not_fired(self, fake_hass):
        monitor, _store, _manager = await self._paired(fake_hass)
        with patch.object(monitor, "_process_parsed_signal") as process:
            process.return_value = None
            monitor._hass.async_create_task = MagicMock()
            from custom_components.hair import rf_frames

            monitor._emit_rf(
                rf_frames.analyze(_capture(_bytes(counter=20, channel=0x40))),
                None, "radio_frequency.rx", frames=4,
            )
        parsed = process.call_args.args[0]
        assert parsed.rf_paired == "new_channel"
        assert parsed.rf_baseline is True
