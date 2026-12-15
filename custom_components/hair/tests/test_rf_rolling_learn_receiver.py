"""Learn listens on one receiver, and says in the log what it did.

The Learn tab picks the receiver that hears the remote, so a Learn takes
presses from that receiver only: a press on another receiver never
starts or finishes it. And so a run can be read afterwards, a Learn
logs when it starts, the press it takes, the pairing it makes and the
time it runs out, by receiver and remote name, never a code or a
counter. Every remote ID and counter here is made up.
"""
from __future__ import annotations

import logging

import pytest

from custom_components.hair.rf_pairing import (
    LEARN_ONE_PRESS,
    LEARN_PAIRED,
    LEARN_TIMED_OUT,
    LEARN_WAITING,
)
from custom_components.hair.tests.test_rf_rolling_learn import _pairs, _press
from custom_components.hair.tests.test_rf_rolling_pairing import NOW

SEC = "secplus_v1"
RX = "radio_frequency.cc1101_rx"
OTHER = "radio_frequency.athom_rx"
LOGGER = "custom_components.hair.rf_pairing"


def _offer(pairs, identity, now, receiver):
    pairs.learn_offer(
        identity, now, NOW, name_for=lambda f, r: "Garage", receiver=receiver,
    )


@pytest.mark.asyncio
class TestTheReceiver:
    async def test_presses_on_the_picked_receiver_pair(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, receiver=RX)
        _offer(pairs, _press(SEC, "A1", 300), 101.0, RX)
        _offer(pairs, _press(SEC, "A1", 303), 102.0, RX)
        assert pairs.learn_status(session.id, 103.0).state == LEARN_PAIRED

    async def test_presses_on_another_receiver_are_not_taken(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, receiver=RX)
        _offer(pairs, _press(SEC, "A1", 300), 101.0, OTHER)
        assert pairs.learn_status(session.id, 101.5).state == LEARN_WAITING
        _offer(pairs, _press(SEC, "A1", 300), 102.0, RX)
        _offer(pairs, _press(SEC, "A1", 303), 103.0, OTHER)
        assert pairs.learn_status(session.id, 104.0).state == LEARN_ONE_PRESS

    async def test_a_learn_with_no_receiver_takes_any(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        _offer(pairs, _press(SEC, "A1", 300), 101.0, OTHER)
        _offer(pairs, _press(SEC, "A1", 303), 102.0, RX)
        assert pairs.learn_status(session.id, 103.0).state == LEARN_PAIRED

    async def test_the_status_names_the_receiver(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, receiver=RX)
        assert pairs.learn_status(session.id, 101.0).to_dict(101.0)["receiver"] == RX


@pytest.mark.asyncio
class TestTheLog:
    async def test_a_paired_learn_logs_start_press_and_pairing(self, caplog):
        pairs = await _pairs()
        with caplog.at_level(logging.INFO, logger=LOGGER):
            session = pairs.learn_start(100.0, receiver=RX)
            _offer(pairs, _press(SEC, "A1", 300), 101.0, RX)
            _offer(pairs, _press(SEC, "A1", 303), 102.0, RX)
            pairs.learn_status(session.id, 103.0)
        lines = [r.getMessage() for r in caplog.records if r.name == LOGGER]
        assert len(lines) == 3
        assert RX in lines[0]
        assert "Security+" in lines[1]
        assert "Garage" in lines[2]
        for line in lines:
            assert "300" not in line and "303" not in line

    async def test_a_learn_that_runs_out_says_so_once(self, caplog):
        pairs = await _pairs()
        with caplog.at_level(logging.INFO, logger=LOGGER):
            session = pairs.learn_start(100.0, receiver=RX)
            assert pairs.learn_status(session.id, 131.0).state == LEARN_TIMED_OUT
            pairs.learn_status(session.id, 132.0)
        timed = [r for r in caplog.records if r.name == LOGGER and "ran out" in r.getMessage()]
        assert len(timed) == 1

    async def test_a_press_on_another_receiver_is_not_logged(self, caplog):
        pairs = await _pairs()
        pairs.learn_start(100.0, receiver=RX)
        with caplog.at_level(logging.INFO, logger=LOGGER):
            _offer(pairs, _press(SEC, "A1", 300), 101.0, OTHER)
        assert [r for r in caplog.records if r.name == LOGGER] == []


@pytest.mark.asyncio
class TestTheCommand:
    async def test_start_takes_the_receiver(self, fake_hass, monkeypatch):
        from unittest.mock import MagicMock

        from custom_components.hair import websocket_api
        from custom_components.hair.tests.test_websocket_api import (
            _make_connection,
            _wire_hass,
        )
        from custom_components.hair.websocket_api import ws_rolling_learn_start

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        _wire_hass(fake_hass, signal_monitor=monitor)
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 500.0)
        conn = _make_connection()
        await ws_rolling_learn_start(fake_hass, conn, {
            "id": 9, "type": "hair/rolling/learn/start", "receiver": RX,
        })
        session_id = conn.send_result.call_args.args[1]["session_id"]
        assert monitor.rolling_pairs.learn_status(session_id, 501.0).receiver == RX


@pytest.mark.asyncio
class TestHearing:
    """Through the monitor: the receiver that heard the press is passed."""

    async def _run(self, fake_hass, receiver):
        from custom_components.hair.tests.test_rf_hear import _monitor
        from custom_components.hair.tests.test_rf_rolling_pairing import (
            _hear,
            _somfy,
            _triggers,
        )

        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = await _pairs()
        _triggers(monitor)
        session = monitor.rolling_pairs.learn_start(990.0, receiver=receiver)
        await _hear(fake_hass, monitor, [_somfy(10), _somfy(11)], gap=3.0)
        return monitor.rolling_pairs.learn_status(session.id, 1_010.0).state

    async def test_the_receiver_that_heard_it_pairs(self, fake_hass):
        from custom_components.hair.tests.test_rf_rolling_pairing import RECEIVER

        assert await self._run(fake_hass, RECEIVER) == LEARN_PAIRED

    async def test_another_receiver_hearing_it_does_not(self, fake_hass):
        assert await self._run(fake_hass, "radio_frequency.not_this_one") == LEARN_WAITING


@pytest.mark.asyncio
class TestWhichReceiverHeardIt:
    """A Remote's settings offer the receiver that last heard each of
    its rolling remotes first. Memory only: a restart forgets it."""

    async def test_the_monitor_remembers_the_receiver_per_remote(self, fake_hass):
        from custom_components.hair.tests.test_rf_hear import _monitor
        from custom_components.hair.tests.test_rf_rolling_pairing import (
            RECEIVER,
            _hear,
            _somfy,
            _somfy_remote,
            _triggers,
        )

        monitor, _store = _monitor(fake_hass)
        monitor.rolling_pairs = await _pairs()
        _triggers(monitor)
        assert monitor.rolling_heard_by("somfy_rts", _somfy_remote()) is None
        await _hear(fake_hass, monitor, [_somfy(10)])
        assert monitor.rolling_heard_by("somfy_rts", _somfy_remote()) == RECEIVER
        assert monitor.rolling_heard_by("somfy_rts", "0") is None

    async def test_remote_info_names_it(self, fake_hass):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from custom_components.hair.const import DOMAIN
        from custom_components.hair.tests.test_websocket_api import (
            _make_connection,
            _wire_hass,
        )
        from custom_components.hair.websocket_api import ws_rolling_remote_info

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        monitor.rolling_heard_by = MagicMock(return_value=RX)
        _wire_hass(fake_hass, signal_monitor=monitor)
        store = MagicMock()
        store.get_trigger_remote = MagicMock(return_value=MagicMock())
        store.get_triggers_for_remote = MagicMock(
            return_value=[SimpleNamespace(decoded_fingerprint="RF:secplus_v1:A1:1")]
        )
        fake_hass.data[DOMAIN]["entry-1"]["store"] = store
        conn = _make_connection()
        await ws_rolling_remote_info(
            fake_hass, conn,
            {"id": 6, "type": "hair/rolling/remote_info", "trigger_remote_id": "r1"},
        )
        remote = conn.send_result.call_args.args[1]["remotes"][0]
        assert remote["heard_by"] == RX
        monitor.rolling_heard_by.assert_called_once_with(SEC, "A1")
