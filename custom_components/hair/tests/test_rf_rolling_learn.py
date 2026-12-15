"""Learning a rolling remote: two presses of the same button, garage style.

A Learn session waits 30 seconds for a rolling remote's press. The first
press picks the remote; the second must come from the same remote with
its counter ahead, so one recorded press can't be learned. Then the
remote is paired with that second counter. A KeeLoq remote is never
learned: its counter can't be read.
Another remote heard meanwhile, or a fixed-code remote, is noted for the
panel and changes nothing. Every learn press still goes through the
usual pipeline: learning never stops a press from firing.

Every remote ID and counter here is made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.hair import rf_family
from custom_components.hair.const import PAIR_LEARN_S
from custom_components.hair.rf_family import RollingIdentity, rolling_identity
from custom_components.hair.rf_pairing import (
    LEARN_ONE_PRESS,
    LEARN_PAIRED,
    LEARN_TIMED_OUT,
    LEARN_WAITING,
    RollingPairs,
)
from custom_components.hair.tests.test_rf_family_somfy import _frame as _somfy_frame
from custom_components.hair.tests.test_rf_family_somfy import _plain
from custom_components.hair.tests.test_rf_hear import _monitor
from custom_components.hair.tests.test_rf_rolling_pairing import (
    NOW,
    _Disk,
    _hear,
    _somfy,
    _triggers,
)

SEC = "secplus_v1"
SOMFY = "somfy_rts"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


def _press(family, remote, rolling, button="1"):
    return RollingIdentity(family=family, remote=remote, button=button, rolling=rolling)


async def _pairs() -> RollingPairs:
    pairs = RollingPairs(MagicMock(), store=_Disk())
    await pairs.async_load()
    return pairs


def _offer(pairs, identity, now):
    pairs.learn_offer(identity, now, NOW, name_for=lambda family, remote: None)


@pytest.mark.asyncio
class TestTheSession:
    async def test_the_session_waits_thirty_seconds(self):
        assert PAIR_LEARN_S == 30.0
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        assert pairs.learn_status(session.id, 129.0).state == LEARN_WAITING
        assert pairs.learn_status(session.id, 131.0).state == LEARN_TIMED_OUT

    async def test_two_forward_presses_pair_the_remote(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, name="Garage")
        _offer(pairs, _press(SEC, "A1", 300), 101.0)
        assert pairs.learn_status(session.id, 101.5).state == LEARN_ONE_PRESS
        _offer(pairs, _press(SEC, "A1", 303), 104.0)
        status = pairs.learn_status(session.id, 104.5)
        assert status.state == LEARN_PAIRED
        pairing = pairs.get(SEC, "A1")
        assert (pairing.name, pairing.counter, pairing.learned_at) == ("Garage", 303, NOW)
        assert status.pairing is pairing

    async def test_one_press_never_pairs(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press(SEC, "A1", 300), 101.0)
        assert pairs.learn_status(session.id, 131.0).state == LEARN_TIMED_OUT
        assert pairs.get(SEC, "A1") is None

    async def test_a_backward_second_press_does_not_pair(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press(SEC, "A1", 300), 101.0)
        _offer(pairs, _press(SEC, "A1", 297), 104.0)
        assert pairs.learn_status(session.id, 105.0).state == LEARN_ONE_PRESS
        assert pairs.get(SEC, "A1") is None

    async def test_the_same_code_again_is_a_held_button_not_a_second_press(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press(SOMFY, "B2", 10), 101.0)
        _offer(pairs, _press(SOMFY, "B2", 10), 101.3)
        assert pairs.learn_status(session.id, 102.0).state == LEARN_ONE_PRESS

    async def test_a_far_second_press_does_not_pair(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press(SOMFY, "B2", 10), 101.0)
        _offer(pairs, _press(SOMFY, "B2", 10 + 1025), 104.0)
        assert pairs.learn_status(session.id, 105.0).state == LEARN_ONE_PRESS

    async def test_another_remote_is_noted_and_ignored(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press(SEC, "A1", 300), 101.0)
        _offer(pairs, _press(SEC, "OTHER", 303), 102.0)
        status = pairs.learn_status(session.id, 103.0)
        assert (status.state, status.other_remote_heard) == (LEARN_ONE_PRESS, True)
        _offer(pairs, _press(SEC, "A1", 306), 104.0)
        assert pairs.learn_status(session.id, 105.0).state == LEARN_PAIRED
        assert pairs.get(SEC, "OTHER") is None

    async def test_a_fixed_code_press_is_noted(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, None, 101.0)
        status = pairs.learn_status(session.id, 102.0)
        assert (status.state, status.fixed_code_heard) == (LEARN_WAITING, True)

    async def test_learning_a_named_remote_again_waits_for_that_remote(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, family=SEC, remote="A1")
        _offer(pairs, _press(SEC, "OTHER", 300), 101.0)
        assert pairs.learn_status(session.id, 101.5).state == LEARN_WAITING
        _offer(pairs, _press(SEC, "A1", 300), 102.0)
        _offer(pairs, _press(SEC, "A1", 303), 103.0)
        assert pairs.learn_status(session.id, 104.0).state == LEARN_PAIRED

    async def test_a_keeloq_remote_is_never_learned(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press("keeloq", "0ABCDEF", 0x1111_1111), 101.0)
        _offer(pairs, _press("keeloq", "0ABCDEF", 0x2222_2222), 103.0)
        assert pairs.learn_status(session.id, 104.0).state == LEARN_WAITING
        assert pairs.get("keeloq", "0ABCDEF") is None

    async def test_a_keeloq_seed_word_is_not_a_press(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        seed = RollingIdentity(
            family="keeloq", remote="0ABCDEF",
            button=rf_family.KEELOQ_SEED_BUTTONS, rolling=0x1111_1111,
        )
        _offer(pairs, seed, 101.0)
        assert pairs.learn_status(session.id, 102.0).state == LEARN_WAITING

    async def test_the_default_name_comes_from_the_caller(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        for counter, at in ((300, 101.0), (303, 102.0)):
            pairs.learn_offer(
                _press(SEC, "A1", counter), at, NOW,
                name_for=lambda family, remote: f"{family} card {remote}",
            )
        assert pairs.learn_status(session.id, 103.0).pairing.name == "secplus_v1 card A1"

    async def test_a_new_session_replaces_the_old_one(self):
        pairs = await _pairs()
        first = pairs.learn_start(100.0)
        second = pairs.learn_start(101.0)
        assert pairs.learn_status(first.id, 102.0) is None
        assert pairs.learn_status(second.id, 102.0).state == LEARN_WAITING

    async def test_cancel(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        assert pairs.learn_cancel(session.id)
        _offer(pairs, _press(SEC, "A1", 300), 101.0)
        _offer(pairs, _press(SEC, "A1", 303), 102.0)
        assert pairs.get(SEC, "A1") is None
        assert pairs.learn_status(session.id, 103.0) is None


# ---------------------------------------------------------------------------
# Through the monitor
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestHearing:
    async def test_two_presses_heard_pair_the_remote_and_both_still_fire(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = await _pairs()
        manager = _triggers(monitor)
        session = monitor.rolling_pairs.learn_start(990.0, name="Blind")
        await _hear(fake_hass, monitor, [_somfy(10), _somfy(11)], gap=3.0)
        remote = rolling_identity(_somfy_frame(_plain(rolling=1))).remote
        assert monitor.rolling_pairs.learn_status(session.id, 1_010.0).state == LEARN_PAIRED
        assert monitor.rolling_pairs.get(SOMFY, remote).name == "Blind"
        assert manager.on_signal_captured.call_count == 2

    async def test_after_learning_the_next_press_fires_and_an_old_one_does_not(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = await _pairs()
        manager = _triggers(monitor)
        monitor.rolling_pairs.learn_start(990.0)
        await _hear(fake_hass, monitor, [_somfy(10), _somfy(11), _somfy(12), _somfy(10)])
        assert manager.on_signal_captured.call_count == 3

    async def test_a_replayed_press_is_never_a_learn_press(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = await _pairs()
        _triggers(monitor)
        await _hear(fake_hass, monitor, [_somfy(10), _somfy(11)], gap=3.0)
        session = monitor.rolling_pairs.learn_start(1_005.0)
        await _hear(fake_hass, monitor, [_somfy(10), _somfy(11)], gap=3.0)
        assert monitor.rolling_pairs.learn_status(session.id, 1_006.0).state == LEARN_WAITING


# ---------------------------------------------------------------------------
# The websocket commands
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTheCommands:
    async def _wired(self, fake_hass):
        from custom_components.hair.tests.test_websocket_api import _wire_hass

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        _wire_hass(fake_hass, signal_monitor=monitor)
        return monitor

    async def _call(self, fake_hass, fn, **msg):
        from custom_components.hair.tests.test_websocket_api import _make_connection

        conn = _make_connection()
        await fn(fake_hass, conn, {"id": 4, **msg})
        return conn

    async def test_start_and_status(self, fake_hass, monkeypatch):
        from custom_components.hair import websocket_api
        from custom_components.hair.websocket_api import (
            ws_rolling_learn_start,
            ws_rolling_learn_status,
        )

        monitor = await self._wired(fake_hass)
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 500.0)
        conn = await self._call(
            fake_hass, ws_rolling_learn_start, type="hair/rolling/learn/start", name="Garage",
        )
        started = conn.send_result.call_args.args[1]
        assert started["timeout_s"] == PAIR_LEARN_S
        for counter, at in ((300, 501.0), (303, 502.0)):
            monitor.rolling_pairs.learn_offer(
                _press(SEC, "A1", counter), at, NOW, name_for=lambda f, r: None,
            )
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 503.0)
        conn = await self._call(
            fake_hass, ws_rolling_learn_status, type="hair/rolling/learn/status",
            session_id=started["session_id"],
        )
        status = conn.send_result.call_args.args[1]
        assert status["state"] == LEARN_PAIRED
        assert status["pairing"]["name"] == "Garage"
        assert "counter" not in status["pairing"]

    async def test_from_a_card_one_press_pairs(self, fake_hass, monkeypatch):
        """Started for one remote (its card), a press HAIR heard from it
        lately is the first of the two."""
        from custom_components.hair import websocket_api
        from custom_components.hair.websocket_api import (
            ws_rolling_learn_start,
            ws_rolling_learn_status,
        )

        monitor = await self._wired(fake_hass)
        monitor.rolling_seeds = MagicMock(return_value={"A1": (300, 490.0)})
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 500.0)
        conn = await self._call(
            fake_hass, ws_rolling_learn_start, type="hair/rolling/learn/start",
            family=SEC, remote="A1",
        )
        started = conn.send_result.call_args.args[1]
        monitor.rolling_seeds.assert_called_once_with(SEC, "A1")
        monitor.rolling_pairs.learn_offer(
            _press(SEC, "A1", 303), 501.0, NOW, name_for=lambda f, r: "Garage",
        )
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 502.0)
        conn = await self._call(
            fake_hass, ws_rolling_learn_status, type="hair/rolling/learn/status",
            session_id=started["session_id"],
        )
        assert conn.send_result.call_args.args[1]["state"] == LEARN_PAIRED

    async def test_status_of_an_unknown_session(self, fake_hass):
        from custom_components.hair.websocket_api import ws_rolling_learn_status

        await self._wired(fake_hass)
        conn = await self._call(
            fake_hass, ws_rolling_learn_status, type="hair/rolling/learn/status",
            session_id="nope",
        )
        assert conn.send_error.call_args.args[1] == "not_found"

    async def test_cancel(self, fake_hass):
        from custom_components.hair.websocket_api import (
            ws_rolling_learn_cancel,
            ws_rolling_learn_start,
        )

        await self._wired(fake_hass)
        conn = await self._call(fake_hass, ws_rolling_learn_start, type="hair/rolling/learn/start")
        session_id = conn.send_result.call_args.args[1]["session_id"]
        conn = await self._call(
            fake_hass, ws_rolling_learn_cancel, type="hair/rolling/learn/cancel",
            session_id=session_id,
        )
        conn.send_result.assert_called_once_with(4, {"cancelled": True})
