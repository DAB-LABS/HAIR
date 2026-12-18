"""A row's hits count presses, not receptions.

One press heard by several receivers is one hit: a capture within
``HEARD_BY_PRESS_S`` of the press the row counted, from a receiver that
hasn't heard that press yet, joins "heard by" and adds nothing. Every
other capture is a new press. "Heard by" is unchanged, triggers are
unchanged, and one receiver alone counts as before. IR and RF alike.
"""
from __future__ import annotations

from collections import Counter
from unittest.mock import MagicMock

import pytest

from custom_components.hair.const import HEARD_BY_PRESS_S

from .test_mirror_heard import DEN, OFFICE, _only_row, _press, candle, clock, rig  # noqa: F401


@pytest.mark.asyncio
class TestInfrared:
    async def test_one_press_on_two_receivers_is_one_hit_heard_by_both(
        self, rig, clock, candle  # noqa: F811
    ):
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.2
        await _press(hass, monitor, candle, DEN)
        row = _only_row(store)
        assert row.hit_count == 1
        assert row.last_heard_by == [OFFICE, DEN]
        assert store.get_all_devices()[0].hit_count == 1

    async def test_two_quick_presses_on_two_receivers_are_two(self, rig, clock, candle):  # noqa: F811
        hass, store, monitor = rig
        for receiver, step in ((OFFICE, 0.0), (DEN, 0.05), (OFFICE, 0.4), (DEN, 0.05)):
            clock.t += step
            await _press(hass, monitor, candle, receiver)
        assert _only_row(store).hit_count == 2

    async def test_one_receiver_alone_counts_as_before(self, rig, clock, candle):  # noqa: F811
        hass, store, monitor = rig
        for _ in range(3):
            await _press(hass, monitor, candle, OFFICE)
            clock.t += 0.3
        assert _only_row(store).hit_count == 3

    async def test_after_the_window_it_is_a_new_press(self, rig, clock, candle):  # noqa: F811
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += HEARD_BY_PRESS_S + 0.1
        await _press(hass, monitor, candle, DEN)
        row = _only_row(store)
        assert row.hit_count == 2
        assert row.last_heard_by == [DEN]

    async def test_a_capture_naming_no_receiver_counts(self, rig, clock, candle):  # noqa: F811
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.2
        await _press(hass, monitor, candle, None)
        assert _only_row(store).hit_count == 2

    async def test_a_hidden_remote_row_counts_presses_too(self, rig, clock, candle):  # noqa: F811
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        store.get_all_devices()[0].dismissed = True
        clock.t += 5.0
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.2
        await _press(hass, monitor, candle, DEN)
        row = _only_row(store)
        assert row.hit_count == 2
        assert row.last_heard_by == [OFFICE, DEN]

    async def test_triggers_still_see_every_capture(self, rig, clock, candle):  # noqa: F811
        hass, _store, monitor = rig
        manager = MagicMock()
        manager.on_signal_captured = MagicMock(return_value=[])
        monitor._trigger_manager = manager
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.2
        await _press(hass, monitor, candle, DEN)
        assert manager.on_signal_captured.call_count == 2


@pytest.mark.asyncio
class TestRadio:
    async def test_the_it104_presses_on_two_receivers_count_once(self, fake_hass):
        from unittest.mock import patch

        from . import test_rf_always_on as ao

        second = "radio_frequency.cc1101_board"
        loop = ao.FakeLoop()
        mon, store = ao._monitor(fake_hass, loop)
        for rid in (ao.RID, second):
            mon.rf_always_on.attach(rid)
            mon.rf_always_on.window(rid).open("multiple", ao.RF_WINDOW_MAX_S)
        run = ao._Run(fake_hass, loop, mon)
        captures = ao._load("athom-433-it104-150us-6ms-presses.json.gz")["captures"]
        schedule = ao._schedule(captures, loop.now)
        both = sorted(
            [(t, x, ao.RID) for t, x in schedule] + [(t + 0.03, x, second) for t, x in schedule],
            key=lambda item: item[0],
        )
        now = {"side_effect": lambda: loop.now}
        with patch("custom_components.hair.signal_monitor.time.monotonic", **now), \
                patch("custom_components.hair.signal_monitor.time.time", **now):
            for at, timings, rid in both:
                loop.advance_to(at)
                await run.drain()
                mon._on_rf_signal(ao._signal(timings), rid)
                await run.drain()
            loop.advance_to(loop.now + 2.0)
            await run.drain()
        rows = [s for d in store.get_all_devices() for s in d.signals]
        # The same five rows and counts one receiver gives on its own.
        assert sorted(s.hit_count for s in rows) == [3, 3, 3, 4, 4]
        assert all(Counter(s.last_heard_by) == Counter([ao.RID, second]) for s in rows)
