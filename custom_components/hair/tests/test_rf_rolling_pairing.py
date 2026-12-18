"""Pairing a rolling remote: the stored counter (tiers A and B, server).

A paired remote keeps its last accepted counter in its own store, so a
recording of an earlier press is refused across restarts, not only until
the next one. A press fires when its counter is 1 to 1,024 presses ahead
of the stored one. Further ahead is out of step: it fires nothing, and
the very next press after it brings the remote back in step, as a garage
receiver does. A KeeLoq remote can't be paired: its counter is inside
the encryption, so only today's check applies to it. A remote that is
not paired keeps today's behaviour exactly.

Every remote ID and counter here is made up.
"""
from __future__ import annotations

import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hair import rf_family, rf_registry
from custom_components.hair.const import PAIR_WINDOW_PRESSES
from custom_components.hair.rf_family import RollingIdentity, rolling_identity
from custom_components.hair.rf_pairing import (
    OUT_OF_STEP,
    PAIRABLE,
    RollingPairs,
)
from custom_components.hair.rf_replay import HELD, NEW, REPLAY
from custom_components.hair.tests.test_rf_family_somfy import _capture as _somfy_capture
from custom_components.hair.tests.test_rf_family_somfy import _frame as _somfy_frame
from custom_components.hair.tests.test_rf_family_somfy import _plain
from custom_components.hair.tests.test_rf_hear import (
    RECEIVER,
    _Modulation,
    _monitor,
    _state,
)

NOW = "2026-01-02T03:04:05+00:00"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


class _Disk:
    """A store that keeps what was saved, and the delayed save it was asked for."""

    def __init__(self, data=None):
        self.data = data
        self.delayed = None
        self.async_save = AsyncMock(side_effect=self._save)

    async def async_load(self):
        return self.data

    async def _save(self, data):
        self.data = data

    def async_delay_save(self, data_func, delay):
        self.delayed = (data_func, delay)

    def write_delayed(self):
        data_func, _delay = self.delayed
        self.data = data_func()
        self.delayed = None


def _press(family: str, remote: str, rolling: int | None, button: str = "1"):
    return RollingIdentity(family=family, remote=remote, button=button, rolling=rolling)


SEC = "secplus_v1"
SOMFY = "somfy_rts"


async def _pairs(disk=None) -> RollingPairs:
    pairs = RollingPairs(MagicMock(), store=disk or _Disk())
    await pairs.async_load()
    return pairs


@pytest.mark.asyncio
class TestTheCounter:
    async def test_the_window_is_1024_presses(self):
        assert PAIR_WINDOW_PRESSES == 1024
        # The step is each family's map's now (the registry), not a table
        # here; these three are judged by the standing window.
        steps = {
            key: found.counter.step
            for key, found in rf_registry.families().items()
            if found.counter is not None and found.counter.ahead is None
        }
        assert steps == {SEC: 3, SOMFY: 1, "mc64": 6}

    async def test_an_unpaired_remote_is_left_to_todays_check(self):
        pairs = await _pairs()
        assert pairs.check(_press(SEC, "A1", 300), 1.0, NOW) is None

    async def test_ahead_fires_and_moves_the_counter(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        assert pairs.check(_press(SEC, "A1", 303), 10.0, NOW) == NEW
        assert pairs.get(SEC, "A1").counter == 303
        assert pairs.check(_press(SEC, "A1", 309), 20.0, NOW) == NEW
        assert pairs.get(SEC, "A1").counter == 309

    async def test_behind_or_equal_is_refused_and_counted(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        assert pairs.check(_press(SEC, "A1", 297), 10.0, NOW) == REPLAY
        assert pairs.check(_press(SEC, "A1", 300), 20.0, NOW) == REPLAY
        pairing = pairs.get(SEC, "A1")
        assert (pairing.counter, pairing.refused, pairing.last_refused) == (300, 2, NOW)

    async def test_the_same_counter_straight_after_is_one_held_press(self):
        pairs = await _pairs()
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        assert pairs.check(_press(SOMFY, "B2", 11), 10.0, NOW) == NEW
        assert pairs.check(_press(SOMFY, "B2", 11), 10.5, NOW) == HELD
        assert pairs.check(_press(SOMFY, "B2", 11), 30.0, NOW) == REPLAY
        assert pairs.get(SOMFY, "B2").refused == 1

    async def test_the_window_edge(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=0, now_iso=NOW)
        assert pairs.check(_press(SEC, "A1", 3 * 1024), 1.0, NOW) == NEW
        pairs.pair(SEC, "A2", "Garage 2", counter=0, now_iso=NOW)
        assert pairs.check(_press(SEC, "A2", 3 * 1024 + 1), 1.0, NOW) == OUT_OF_STEP
        assert pairs.get(SEC, "A2").counter == 0

    async def test_far_ahead_waits_and_the_next_press_resyncs(self):
        pairs = await _pairs()
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        assert pairs.check(_press(SOMFY, "B2", 5_000), 1.0, NOW) == OUT_OF_STEP
        assert pairs.get(SOMFY, "B2").out_of_step
        assert pairs.check(_press(SOMFY, "B2", 5_001), 5.0, NOW) == NEW
        pairing = pairs.get(SOMFY, "B2")
        assert (pairing.counter, pairing.out_of_step) == (5_001, False)

    async def test_two_far_presses_that_are_not_consecutive_stay_out_of_step(self):
        pairs = await _pairs()
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        assert pairs.check(_press(SOMFY, "B2", 5_000), 1.0, NOW) == OUT_OF_STEP
        assert pairs.check(_press(SOMFY, "B2", 9_000), 5.0, NOW) == OUT_OF_STEP
        assert pairs.get(SOMFY, "B2").counter == 10

    async def test_a_security_plus_resync_is_the_next_counter_by_three(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        assert pairs.check(_press(SEC, "A1", 300_000), 1.0, NOW) == OUT_OF_STEP
        assert pairs.check(_press(SEC, "A1", 300_003), 5.0, NOW) == NEW

    async def test_a_press_in_step_clears_out_of_step(self):
        pairs = await _pairs()
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        pairs.check(_press(SOMFY, "B2", 5_000), 1.0, NOW)
        assert pairs.check(_press(SOMFY, "B2", 12), 5.0, NOW) == NEW
        assert not pairs.get(SOMFY, "B2").out_of_step

    @pytest.mark.parametrize(("family", "last", "press"), [
        (SOMFY, 0xFFFF, 0x0001),
        (SEC, 0xFFFF_FFFE, 0x0000_0001),
    ])
    async def test_the_counter_wraps(self, family, last, press):
        pairs = await _pairs()
        pairs.pair(family, "W", "Wrap", counter=last, now_iso=NOW)
        assert pairs.check(_press(family, "W", press), 1.0, NOW) == NEW

    async def test_keeloq_cannot_be_paired(self):
        assert rf_registry.counter_families() == PAIRABLE
        assert rf_registry.counter_rule("keeloq") is None
        assert "keeloq" not in PAIRABLE
        pairs = await _pairs()
        with pytest.raises(ValueError):
            pairs.pair("keeloq", "0ABCDEF", "Gate fob", counter=None, now_iso=NOW)
        assert pairs.get("keeloq", "0ABCDEF") is None
        assert pairs.check(_press("keeloq", "0ABCDEF", 0x1234_5678), 1.0, NOW) is None


WISTAR = "wistar"
# The families whose map gives a counter rule.
BOUNDED = [SOMFY, "mc64", SEC, WISTAR]


@pytest.mark.asyncio
class TestTheBoundaries:
    """Where a press stops firing and where "far ahead" turns into
    "behind": the window's edge, and half the counter's range. Each
    family's size, step and window are its map's counter rule."""

    START = 1000

    @staticmethod
    def _remote(family):
        return {"mc64": "3C7E19-42", WISTAR: "2D91-01"}.get(family, "B2")

    async def _judge(self, family, ahead):
        rule = rf_registry.counter_rule(family)
        pairs = await _pairs()
        remote = self._remote(family)
        pairs.pair(family, remote, "Edge", counter=self.START, now_iso=NOW)
        counter = (self.START + ahead) % rule.modulo
        verdict = pairs.check(_press(family, remote, counter), 10.0, NOW)
        return verdict, pairs.get(family, remote)

    @pytest.mark.parametrize("family", BOUNDED)
    async def test_the_window_edge(self, family):
        window = rf_registry.counter_rule(family).window
        assert (await self._judge(family, window))[0] == NEW
        assert (await self._judge(family, window + 1))[0] == OUT_OF_STEP

    @pytest.mark.parametrize("family", BOUNDED)
    async def test_half_the_range_is_behind(self, family):
        half = rf_registry.counter_rule(family).modulo // 2
        verdict, pairing = await self._judge(family, half - 1)
        assert verdict == OUT_OF_STEP
        assert pairing.refused == 0
        verdict, pairing = await self._judge(family, half)
        assert verdict == REPLAY
        assert pairing.refused == 1
        verdict, pairing = await self._judge(family, half + 1)
        assert verdict == REPLAY
        assert pairing.refused == 1

    @pytest.mark.parametrize("family", BOUNDED)
    async def test_equal_and_one_behind_are_old_codes(self, family):
        assert (await self._judge(family, 0))[0] == REPLAY
        assert (await self._judge(family, -1))[0] == REPLAY

    async def test_the_rules_are_the_ones_pinned(self):
        found = {
            family: (rule.modulo, rule.step, rule.window)
            for family in BOUNDED
            for rule in [rf_registry.counter_rule(family)]
        }
        assert found == {
            SEC: (1 << 32, 3, 3 * PAIR_WINDOW_PRESSES),
            SOMFY: (1 << 16, 1, PAIR_WINDOW_PRESSES),
            "mc64": (1 << 16, 6, 6 * PAIR_WINDOW_PRESSES),
            WISTAR: (1 << 8, 1, 64),
        }
        assert set(BOUNDED) == PAIRABLE


@pytest.mark.asyncio
class TestTheStore:
    async def test_the_counter_survives_a_restart(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        pairs.check(_press(SEC, "A1", 303), 1.0, NOW)
        disk.write_delayed()
        again = await _pairs(disk)
        assert again.get(SEC, "A1").counter == 303
        assert again.check(_press(SEC, "A1", 303), 100.0, NOW) == REPLAY

    async def test_a_stored_keeloq_pairing_is_dropped_on_load(self):
        disk = _Disk({"pairs": [
            {"family": "keeloq", "remote": "0ABCDEF", "name": "Gate fob",
             "learned_at": NOW, "counters": {}, "refused": 2},
            {"family": SEC, "remote": "A1", "name": "Garage",
             "learned_at": NOW, "counters": {"A1": 300}},
        ]})
        pairs = await _pairs(disk)
        assert pairs.get("keeloq", "0ABCDEF") is None
        assert [(p.family, p.remote) for p in pairs.all()] == [(SEC, "A1")]
        assert pairs.check(_press("keeloq", "0ABCDEF", 0x1234_5678), 1.0, NOW) is None

    async def test_a_save_is_delayed_about_a_second(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        assert disk.delayed is not None
        assert disk.delayed[1] == pytest.approx(1.0)

    async def test_stop_writes_a_pending_save(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        await pairs.async_flush()
        assert disk.data["pairs"][0]["counters"] == {"A1": 300}

    async def test_out_of_step_is_not_stored(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        pairs.check(_press(SOMFY, "B2", 5_000), 1.0, NOW)
        await pairs.async_flush()
        assert "pending" not in disk.data["pairs"][0]
        again = await _pairs(disk)
        assert not again.get(SOMFY, "B2").out_of_step

    async def test_a_broken_record_is_dropped_on_load(self):
        disk = _Disk({"pairs": [
            {"family": SEC, "remote": "A1", "name": "Garage", "counter": 300,
             "learned_at": NOW},
            {"family": SEC},
            "nonsense",
            {"family": "no_such_family", "remote": "X", "name": "X", "learned_at": NOW},
        ]})
        pairs = await _pairs(disk)
        assert [(p.family, p.remote) for p in pairs.all()] == [(SEC, "A1")]

    async def test_forget_and_clear(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        pairs.check(_press(SEC, "A1", 3), 1.0, NOW)
        assert pairs.clear_refused(SEC, "A1")
        assert (pairs.get(SEC, "A1").refused, pairs.get(SEC, "A1").last_refused) == (0, None)
        assert pairs.forget(SEC, "A1")
        assert pairs.get(SEC, "A1") is None
        assert not pairs.forget(SEC, "A1")

    async def test_what_the_panel_reads(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        pairs.check(_press(SEC, "A1", 3), 1.0, NOW)
        assert pairs.get(SEC, "A1").to_dict() == {
            "family": SEC, "remote": "A1", "name": "Garage", "learned_at": NOW,
            "refused": 1, "last_refused": NOW, "out_of_step": False,
        }


# ---------------------------------------------------------------------------
# Through the monitor: what a paired remote's presses do
# ---------------------------------------------------------------------------


async def _hear(
    fake_hass, monitor, captures, *, gap: float = 10.0, frequency_hz: int = 433_420_000
):
    tasks = []
    fake_hass.async_create_task = MagicMock(side_effect=tasks.append)
    fake_hass.states.get = MagicMock(return_value=_state(
        RECEIVER, capturing=True, capture_phase="listening",
        frequency_hz=frequency_hz,
    ))
    for index, capture in enumerate(captures):
        signal = types.SimpleNamespace(
            timings=list(capture), frequency=None, modulation=_Modulation.OOK,
        )
        with patch(
            "custom_components.hair.signal_monitor.time.time",
            return_value=1_000.0 + gap * index,
        ), patch(
            "custom_components.hair.signal_monitor.time.monotonic",
            return_value=1_000.0 + gap * index,
        ):
            monitor._on_rf_signal(signal, RECEIVER)
            while tasks:
                await tasks.pop(0)


def _triggers(monitor):
    manager = MagicMock()
    manager.on_signal_captured = MagicMock(return_value=[])
    monitor._trigger_manager = manager
    return manager


def _somfy(rolling: int) -> list[int]:
    return _somfy_capture(_plain(rolling=rolling))


def _somfy_remote() -> str:
    return rolling_identity(_somfy_frame(_plain(rolling=1))).remote


@pytest.mark.asyncio
class TestHearing:
    async def _paired_monitor(self, fake_hass, disk=None, counter=10):
        monitor, store = _monitor(fake_hass)
        monitor.rolling_pairs = RollingPairs(fake_hass, store=disk or _Disk())
        await monitor.rolling_pairs.async_load()
        if counter is not None:
            monitor.rolling_pairs.pair(
                SOMFY, _somfy_remote(), "Blind", counter=counter, now_iso=NOW
            )
        return monitor, store

    async def test_a_paired_remote_fires_ahead_and_refuses_an_old_code(self, fake_hass):
        monitor, _store = await self._paired_monitor(fake_hass)
        manager = _triggers(monitor)
        monitor._candy = MagicMock()
        with patch.object(monitor, "_candy_static_hit") as static:
            await _hear(fake_hass, monitor, [_somfy(11), _somfy(12), _somfy(11)])
        assert manager.on_signal_captured.call_count == 2
        assert [call.args[-1] for call in static.call_args_list] == ["paired_replay"]
        assert monitor.rolling_pairs.get(SOMFY, _somfy_remote()).refused == 1

    async def test_an_old_code_is_refused_after_a_restart(self, fake_hass):
        disk = _Disk()
        monitor, _store = await self._paired_monitor(fake_hass, disk)
        _triggers(monitor)
        await _hear(fake_hass, monitor, [_somfy(11), _somfy(12)])
        disk.write_delayed()
        restarted, _store = await self._paired_monitor(fake_hass, disk, counter=None)
        manager = _triggers(restarted)
        await _hear(fake_hass, restarted, [_somfy(11)])
        manager.on_signal_captured.assert_not_called()

    async def test_an_unpaired_remote_keeps_todays_behaviour(self, fake_hass):
        monitor, _store = await self._paired_monitor(fake_hass, counter=None)
        manager = _triggers(monitor)
        await _hear(fake_hass, monitor, [_somfy(11), _somfy(12), _somfy(11)])
        assert manager.on_signal_captured.call_count == 2
        restarted, _store = await self._paired_monitor(fake_hass, counter=None)
        manager = _triggers(restarted)
        await _hear(fake_hass, restarted, [_somfy(11)])
        assert manager.on_signal_captured.call_count == 1

    async def test_out_of_step_fires_nothing_until_the_next_press(self, fake_hass):
        monitor, _store = await self._paired_monitor(fake_hass)
        manager = _triggers(monitor)
        monitor._candy = MagicMock()
        with patch.object(monitor, "_candy_static_hit") as static:
            await _hear(fake_hass, monitor, [_somfy(5_000)])
            assert manager.on_signal_captured.call_count == 0
            await _hear(fake_hass, monitor, [_somfy(5_001)])
        assert manager.on_signal_captured.call_count == 1
        assert [call.args[-1] for call in static.call_args_list] == ["out_of_step"]

    async def test_a_refused_press_is_logged_by_name_without_codes(self, fake_hass, caplog):
        monitor, _store = await self._paired_monitor(fake_hass)
        _triggers(monitor)
        with caplog.at_level("WARNING", logger="custom_components.hair.signal_monitor"):
            await _hear(fake_hass, monitor, [_somfy(11), _somfy(11)], gap=30.0)
        lines = [r.getMessage() for r in caplog.records if "Blind" in r.getMessage()]
        assert len(lines) == 1
        assert "11" not in lines[0] and _somfy_remote() not in lines[0]


# ---------------------------------------------------------------------------
# The receiver's answer for a paired remote (GH #368): read only
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestThePeek:
    async def test_ahead_answers_new_and_moves_nothing(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        disk.delayed = None
        assert pairs.check(_press(SEC, "A1", 303), 10.0, NOW, record=False) == NEW
        pairing = pairs.get(SEC, "A1")
        assert (pairing.counter, pairing.held_at, pairing.pending) == (300, None, None)
        assert disk.delayed is None  # nothing asked to be saved
        # The press's own check still finds it new, and moves the counter.
        assert pairs.check(_press(SEC, "A1", 303), 10.0, NOW) == NEW
        assert pairing.counter == 303

    async def test_behind_answers_replay_and_counts_nothing(self):
        pairs = await _pairs()
        pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        assert pairs.check(_press(SEC, "A1", 297), 10.0, NOW, record=False) == REPLAY
        pairing = pairs.get(SEC, "A1")
        assert (pairing.counter, pairing.refused, pairing.last_refused) == (300, 0, None)

    async def test_held_is_not_restamped(self):
        pairs = await _pairs()
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        assert pairs.check(_press(SOMFY, "B2", 11), 10.0, NOW) == NEW
        assert pairs.check(_press(SOMFY, "B2", 11), 11.0, NOW, record=False) == HELD
        assert pairs.get(SOMFY, "B2").held_at == 10.0

    async def test_far_ahead_sets_no_waiting_press(self):
        pairs = await _pairs()
        pairs.pair(SOMFY, "B2", "Blind", counter=10, now_iso=NOW)
        assert pairs.check(_press(SOMFY, "B2", 5_000), 10.0, NOW, record=False) == OUT_OF_STEP
        assert pairs.get(SOMFY, "B2").pending is None
        # With a press waiting, the next one answers new without accepting it.
        assert pairs.check(_press(SOMFY, "B2", 5_000), 20.0, NOW) == OUT_OF_STEP
        assert pairs.check(_press(SOMFY, "B2", 5_001), 30.0, NOW, record=False) == NEW
        pairing = pairs.get(SOMFY, "B2")
        assert (pairing.counter, pairing.pending) == (10, 5_000)

    async def test_an_unpaired_remote_is_left_to_todays_check(self):
        pairs = await _pairs()
        assert pairs.check(_press(SEC, "A1", 300), 1.0, NOW, record=False) is None


@pytest.mark.asyncio
class TestTheAnswer:
    """What ``_on_rf_signal`` answers the receiver for a paired remote, with
    no trigger that knows it and no HAIR window open."""

    async def _monitor(self, fake_hass, counter=10):
        monitor, _store = await TestHearing()._paired_monitor(fake_hass, counter=counter)
        manager = _triggers(monitor)
        manager.recognizes = MagicMock(return_value=False)
        return monitor, manager

    async def _answers(self, fake_hass, monitor, captures, *, gap: float = 10.0):
        tasks = []
        fake_hass.async_create_task = MagicMock(side_effect=tasks.append)
        fake_hass.states.get = MagicMock(return_value=_state(
            RECEIVER, capturing=True, capture_phase="listening",
            frequency_hz=433_420_000,
        ))
        answers = []
        for index, capture in enumerate(captures):
            signal = types.SimpleNamespace(
                timings=list(capture), frequency=None, modulation=_Modulation.OOK,
            )
            at = 1_000.0 + gap * index
            with patch("custom_components.hair.signal_monitor.time.time", return_value=at), \
                    patch("custom_components.hair.signal_monitor.time.monotonic",
                          return_value=at):
                answers.append(monitor._on_rf_signal(signal, RECEIVER))
                while tasks:
                    await tasks.pop(0)
        return answers

    async def test_in_step_answers_true_and_a_replay_false(self, fake_hass):
        monitor, _manager = await self._monitor(fake_hass)
        answers = await self._answers(
            fake_hass, monitor, [_somfy(11), _somfy(12), _somfy(11)]
        )
        assert answers == [True, True, False]

    async def test_out_of_step_answers_false(self, fake_hass):
        monitor, _manager = await self._monitor(fake_hass)
        assert await self._answers(fake_hass, monitor, [_somfy(5_000)]) == [False]

    async def test_unpaired_answers_false_without_a_trigger(self, fake_hass):
        monitor, _manager = await self._monitor(fake_hass, counter=None)
        assert await self._answers(fake_hass, monitor, [_somfy(11)]) == [False]

    async def test_the_answer_moves_nothing(self, fake_hass):
        from custom_components.hair import rf_frames

        monitor, _manager = await self._monitor(fake_hass)
        pairing = monitor.rolling_pairs.get(SOMFY, _somfy_remote())
        for rolling in (11, 9, 5_000):
            analysis = rf_frames.analyze(_somfy(rolling))
            monitor._rf_answer(analysis, RECEIVER)
        assert (pairing.counter, pairing.refused, pairing.pending, pairing.held_at) == (
            10, 0, None, None,
        )


# ---------------------------------------------------------------------------
# The websocket commands the panel will use
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTheCommands:
    async def _call(self, fake_hass, fn, **msg):
        from custom_components.hair.tests.test_websocket_api import (
            _make_connection,
            _wire_hass,
        )

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        monitor.rolling_pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        monitor.rolling_pairs.check(_press(SEC, "A1", 3), 1.0, NOW)
        _wire_hass(fake_hass, signal_monitor=monitor)
        conn = _make_connection()
        await fn(fake_hass, conn, {"id": 3, **msg})
        return conn, monitor

    async def test_list(self, fake_hass):
        from custom_components.hair.websocket_api import ws_rolling_pairs

        conn, _unused = await self._call(fake_hass, ws_rolling_pairs, type="hair/rolling/pairs")
        conn.send_result.assert_called_once_with(3, {"pairs": [{
            "family": SEC, "remote": "A1", "name": "Garage", "learned_at": NOW,
            "refused": 1, "last_refused": NOW, "out_of_step": False,
        }]})

    async def test_clear(self, fake_hass):
        from custom_components.hair.websocket_api import ws_rolling_pair_clear

        conn, monitor = await self._call(
            fake_hass, ws_rolling_pair_clear,
            type="hair/rolling/pair/clear", family=SEC, remote="A1",
        )
        conn.send_result.assert_called_once_with(3, {"cleared": True})
        assert monitor.rolling_pairs.get(SEC, "A1").refused == 0

    async def test_forget(self, fake_hass):
        from custom_components.hair.websocket_api import ws_rolling_pair_forget

        conn, monitor = await self._call(
            fake_hass, ws_rolling_pair_forget,
            type="hair/rolling/pair/forget", family=SEC, remote="A1",
        )
        conn.send_result.assert_called_once_with(3, {"forgotten": True})
        assert monitor.rolling_pairs.get(SEC, "A1") is None

    async def test_forget_an_unknown_pairing(self, fake_hass):
        from custom_components.hair.websocket_api import ws_rolling_pair_forget

        conn, _unused = await self._call(
            fake_hass, ws_rolling_pair_forget,
            type="hair/rolling/pair/forget", family=SEC, remote="nope",
        )
        assert conn.send_error.call_args.args[1] == "not_found"
