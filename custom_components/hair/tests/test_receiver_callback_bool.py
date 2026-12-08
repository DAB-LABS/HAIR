"""The infrared receiver callback answers whether HAIR recognised the frame.

From Home Assistant 2027.1 an infrared receiver's state moves only when a
subscriber's callback returns True. HAIR answers True for a capture that
means something the user set up, or while the user has HAIR listening on
that receiver, and False for everything else. Older versions ignore the
value. The answer comes from read-only look-ups: answering never fires,
claims, stamps or stores anything, and the capture goes down the pipeline
as before, decoded once. Codes are made up.
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import signal_monitor as sm
from custom_components.hair.signal_monitor import SignalMonitor

from .test_signal_monitor import (
    _make_hair_store,
    _make_hass,
    _make_signal_store,
)

RECEIVER = "infrared.office_rx"
OTHER = "infrared.kitchen_rx"


def _nec(address: int = 0x3A, command: int = 0x5C) -> list[int]:
    timings = [9000, -4500]
    for byte in (address, address ^ 0xFF, command, command ^ 0xFF):
        for bit in range(8):
            timings += [560, -1690 if (byte >> bit) & 1 else -560]
    return [*timings, 560]


DITTO = [9000, -2250, 560]


def _signal(timings):
    return SimpleNamespace(timings=list(timings), modulation=38000)


def _monitor():
    hass = _make_hass()
    hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
    monitor = SignalMonitor(hass, _make_signal_store(hass), _make_hair_store(), MagicMock())
    monitor._trigger_manager = MagicMock()
    monitor._trigger_manager.recognizes = MagicMock(return_value=False)
    monitor._hair_store.match_command = MagicMock(return_value=None)
    monitor._matrix_listener = MagicMock()
    monitor._matrix_listener.recognizes = MagicMock(return_value=False)
    return monitor


def _n(timings=None):
    parsed = sm.EventParser.parse_received_signal(_signal(timings or _nec()))
    return sm.normalize(parsed)


class TestWhatIsRecognised:
    def test_an_unknown_code_is_not(self):
        monitor = _monitor()
        assert monitor.recognizes(_n(), RECEIVER) is False

    def test_a_trigger_that_would_fire_on_this_receiver(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        assert monitor.recognizes(_n(), RECEIVER) is True
        args = monitor._trigger_manager.recognizes.call_args
        assert args.kwargs["receiver_entity_id"] == RECEIVER

    def test_a_hair_device_command(self):
        monitor = _monitor()
        monitor._hair_store.match_command.return_value = ("dev", "cmd")
        assert monitor.recognizes(_n(), RECEIVER) is True

    def test_a_matrix_cell(self):
        monitor = _monitor()
        monitor._matrix_listener.recognizes.return_value = True
        assert monitor.recognizes(_n(), RECEIVER) is True

    def test_a_partial_decode_is_not_a_device_command_by_its_decode(self):
        monitor = _monitor()
        n = _n()
        n.decode_covers = False
        monitor.recognizes(n, RECEIVER)
        decoded = monitor._hair_store.match_command.call_args.args[0]
        assert decoded is None

    def test_an_echo_of_hairs_own_send_counts_by_default(self):
        monitor = _monitor()
        n = _n()
        monitor._echo_expectations.append({
            "expires": time.monotonic() + 5, "armed_at": time.monotonic(),
            "medium": "ir", "decoded_fp": n.decoded_fingerprint, "sig_fp": "x",
            "norm_fp": None, "row_key": "r",
        })
        assert monitor.recognizes(n, RECEIVER) is True
        # Asking spends nothing.
        assert "claims_left" not in monitor._echo_expectations[0]

    def test_the_echo_rule_is_one_switch(self):
        monitor = _monitor()
        n = _n()
        monitor._echo_expectations.append({
            "expires": time.monotonic() + 5, "armed_at": time.monotonic(),
            "medium": "ir", "decoded_fp": n.decoded_fingerprint, "sig_fp": "x",
            "norm_fp": None, "row_key": "r",
        })
        with patch.object(sm, "RECEIVER_ECHO_RECOGNIZED", False):
            assert monitor.recognizes(n, RECEIVER) is False

    def test_an_unarmed_or_expired_ticket_is_not_an_echo(self):
        monitor = _monitor()
        n = _n()
        monitor._echo_expectations.append({
            "expires": time.monotonic() + 5, "armed_at": None, "medium": "ir",
            "decoded_fp": n.decoded_fingerprint, "sig_fp": "x", "norm_fp": None,
        })
        monitor._echo_expectations.append({
            "expires": time.monotonic() - 1, "armed_at": 1.0, "medium": "ir",
            "decoded_fp": n.decoded_fingerprint, "sig_fp": "x", "norm_fp": None,
        })
        assert monitor.recognizes(n, RECEIVER) is False

    def test_a_listen_on_this_receiver_or_on_every_receiver(self):
        monitor = _monitor()
        token = monitor.listen_opened(OTHER)
        assert monitor.recognizes(_n(), RECEIVER) is False
        assert monitor.recognizes(_n(), OTHER) is True
        monitor.listen_closed(token)
        assert monitor.recognizes(_n(), OTHER) is False
        token = monitor.listen_opened(None)
        assert monitor.recognizes(_n(), RECEIVER) is True
        monitor.listen_closed(token)
        assert monitor.recognizes(_n(), RECEIVER) is False

    def test_an_open_capture_window_on_the_receiver(self):
        monitor = _monitor()
        monitor._hass.states.get = lambda eid: (
            SimpleNamespace(state="on", attributes={"capturing": True})
            if eid == RECEIVER else None
        )
        assert monitor.recognizes(_n(), RECEIVER) is True
        assert monitor.recognizes(_n(), OTHER) is False

    def test_a_look_up_that_raises_is_not_recognised(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.side_effect = RuntimeError("boom")
        assert monitor.recognizes(_n(), RECEIVER) is False


class TestTheCallback:
    def test_it_returns_the_answer_and_still_processes_the_capture(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        with patch.object(monitor, "_process_parsed_signal") as process:
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is True
        process.assert_called_once()
        assert process.call_args.kwargs["n"] is not None

    def test_an_unknown_code_is_false_and_still_processed(self):
        monitor = _monitor()
        with patch.object(monitor, "_process_parsed_signal") as process:
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is False
        process.assert_called_once()

    def test_the_capture_is_decoded_once(self):
        monitor = _monitor()
        calls = []
        real = sm.normalize

        def counting(parsed):
            calls.append(parsed)
            return real(parsed)

        with (
            patch.object(sm, "normalize", counting),
            patch.object(monitor, "_process_parsed_signal") as process,
        ):
            monitor._on_received_signal(_signal(_nec()), RECEIVER)
        assert len(calls) == 1
        assert process.call_args.kwargs["n"] is not None

    @pytest.mark.asyncio
    async def test_the_pipeline_uses_the_answered_decode(self):
        monitor = _monitor()
        parsed = sm.EventParser.parse_received_signal(_signal(_nec()))
        n = sm.normalize(parsed)
        with (
            patch.object(sm, "normalize", side_effect=AssertionError("decoded twice")),
            patch.object(monitor, "_match_echo", side_effect=RuntimeError("stop here")),
            pytest.raises(RuntimeError, match="stop here"),
        ):
            await monitor._process_parsed_signal(parsed, RECEIVER, 0.0, n=n)

    def test_a_broken_answer_never_stops_a_capture(self):
        monitor = _monitor()
        with (
            patch.object(monitor, "recognizes", side_effect=RuntimeError("boom")),
            patch.object(monitor, "_process_parsed_signal") as process,
        ):
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is False
        process.assert_called_once()

    def test_a_signal_that_does_not_parse_is_false(self):
        monitor = _monitor()
        with patch.object(sm.EventParser, "parse_received_signal", return_value=None):
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is False

    def test_every_path_returns_a_bool(self):
        monitor = _monitor()
        with patch.object(monitor, "_process_parsed_signal"):
            for timings in (_nec(), DITTO, [100, -100]):
                assert isinstance(monitor._on_received_signal(_signal(timings), RECEIVER), bool)


class TestRepeatFrames:
    def test_a_ditto_follows_its_recognised_press(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        with patch.object(monitor, "_process_parsed_signal"):
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is True
            assert monitor._on_received_signal(_signal(DITTO), RECEIVER) is True
            assert monitor._on_received_signal(_signal(DITTO), RECEIVER) is True

    def test_a_ditto_of_an_unknown_press_is_false(self):
        monitor = _monitor()
        with patch.object(monitor, "_process_parsed_signal"):
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is False
            assert monitor._on_received_signal(_signal(DITTO), RECEIVER) is False

    def test_a_ditto_on_another_receiver_or_late_is_false(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        now = SimpleNamespace(t=100.0)
        with (
            patch.object(monitor, "_process_parsed_signal"),
            patch.object(sm, "monotonic", lambda: now.t),
        ):
            monitor._on_received_signal(_signal(_nec()), RECEIVER)
            assert monitor._on_received_signal(_signal(DITTO), OTHER) is False
            now.t += sm.DITTO_FOLLOWS_PRESS_S + 0.1
            assert monitor._on_received_signal(_signal(DITTO), RECEIVER) is False


class _Hass:
    def __init__(self) -> None:
        self.bus = SimpleNamespace(async_fire=lambda *a, **k: None)
        self.loop = asyncio.get_running_loop()

    def async_create_task(self, coro, *args, **kwargs):
        return asyncio.get_running_loop().create_task(coro)


class TestTheTriggerLookUp:
    @pytest.mark.asyncio
    async def test_it_applies_the_receiver_scope_and_fires_nothing(self):
        from custom_components.hair.models import IRTrigger, TriggerRemote
        from custom_components.hair.storage import HAIRStore
        from custom_components.hair.trigger_manager import TriggerManager

        hass = _Hass()
        store = HAIRStore(hass)
        store._loaded = True
        remote = TriggerRemote(id="rem", name="Made-up remote")
        store.add_trigger_remote(remote)
        store.add_trigger(IRTrigger(
            id="t1", name="Up", trigger_remote_id="rem",
            signal_fingerprint="fp-t1", decoded_fingerprint="NEC:0x07:0x10",
        ))
        tm = TriggerManager(hass, store, MagicMock())
        events = []
        hass.bus.async_fire = lambda *a, **k: events.append(a)

        def ask(decoded):
            return tm.recognizes(
                "fp-x", protocol=None, code=None, receiver_entity_id=RECEIVER,
                byte_hash=None, decoded_fingerprint=decoded, norm_fp=None,
                decode_covers=True,
            )

        assert ask("NEC:0x07:0x10") is True
        assert ask("NEC:0x07:0x99") is False
        remote.receiver_scope = [OTHER]
        assert ask("NEC:0x07:0x10") is False
        store.get_trigger("t1").enabled = False
        remote.receiver_scope = []
        assert ask("NEC:0x07:0x10") is False
        assert events == []


class TestTheListenDoor:
    def test_the_listen_registers_and_closes_its_window(self):
        from pathlib import Path

        src = (Path(__file__).parent.parent / "websocket_api.py").read_text(encoding="utf-8")
        body = src[src.index("async def _arm_listen("):]
        body = body[: body.index("\n@websocket_api")]
        assert '"listen_opened"' in body and "opened(receiver)" in body
        assert '"listen_closed"' in body and 'closed(state.pop("listen", None))' in body

    @pytest.mark.asyncio
    async def test_a_listen_counts_from_open_to_close(self):
        from .test_receiver_window import (
            ATHOM_RX,
            _command_listen,
            _conn,
            _entries,
            _infrared,
            _Registry,
            _registry,
            _wired,
        )

        hass, _store, monitor = await _wired({})
        opened: list = []
        closed: list = []
        monitor.listen_opened = lambda receiver: opened.append(receiver) or len(opened)
        monitor.listen_closed = closed.append
        conn = _conn()
        with _registry(_Registry(_entries())), _infrared(hass):
            await _command_listen(hass, conn, receiver=ATHOM_RX)
            assert opened == [ATHOM_RX] and closed == []
            conn.subscriptions[9]()
        assert closed == [1]
