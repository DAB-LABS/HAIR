"""The infrared receiver callback answers whether HAIR recognized the frame.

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


class TestWhatIsRecognized:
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

    def test_a_capture_window_hair_opened_and_not_one_another_tool_opened(self):
        monitor = _monitor()
        capturing = {RECEIVER: True, OTHER: True}
        monitor._hass.states.get = lambda eid: SimpleNamespace(
            state="on", attributes={"capturing": capturing.get(eid, False)}
        )
        # Open, but not by HAIR: nothing.
        assert monitor.recognizes(_n(), RECEIVER) is False
        monitor.window_opened(RECEIVER)
        assert monitor.recognizes(_n(), RECEIVER) is True
        assert monitor.recognizes(_n(), OTHER) is False
        # It closed by itself; the next opening is not HAIR's.
        capturing[RECEIVER] = False
        assert monitor.recognizes(_n(), RECEIVER) is False
        capturing[RECEIVER] = True
        assert monitor.recognizes(_n(), RECEIVER) is False
        monitor.window_opened(RECEIVER)
        monitor.window_closed(RECEIVER)
        assert monitor.recognizes(_n(), RECEIVER) is False

    def test_a_window_hair_opened_is_forgotten_when_it_closes_by_itself(self):
        monitor = _monitor()
        capturing = {RECEIVER: True}
        monitor._hass.states.get = lambda eid: SimpleNamespace(
            state="on", attributes={"capturing": capturing.get(eid, False)}
        )
        # Only the window is under test, not the subscriptions.
        monitor._reconcile_receivers = MagicMock()

        def change(old, new, entity_id=RECEIVER):
            def state(value):
                if value is None:
                    return None
                return SimpleNamespace(state="on", attributes={"capturing": value})

            monitor._on_receiver_availability_change(SimpleNamespace(data={
                "entity_id": entity_id, "old_state": state(old), "new_state": state(new),
            }))

        monitor.window_opened(RECEIVER)
        # Its own updates while open, and the open itself arriving late,
        # keep it.
        change(False, True)
        change(True, True)
        assert monitor.recognizes(_n(), RECEIVER) is True
        # It drained or timed out with no capture in between, and later
        # another tool opened it: not HAIR's window.
        change(True, False)
        change(False, True)
        assert monitor.recognizes(_n(), RECEIVER) is False
        # The same when the receiver goes away or turns unavailable.
        for gone in (None, False):
            monitor.window_opened(RECEIVER)
            change(True, gone)
            assert RECEIVER not in monitor._windows_opened
        # Another receiver closing leaves this one alone.
        monitor.window_opened(RECEIVER)
        change(True, False, entity_id=OTHER)
        assert monitor.recognizes(_n(), RECEIVER) is True

    def test_another_integrations_send_window_is_not_hairs_code(self):
        monitor = _monitor()
        monitor._foreign_pending["infrared.someone_elses_emitter"] = {
            "expires": time.monotonic() + 5, "medium": "ir", "label": "x",
        }
        assert monitor.recognizes(_n(), RECEIVER) is False

    def test_a_look_up_that_raises_is_not_recognized(self):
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

    def test_a_fingerprint_that_raises_keeps_the_answer_and_the_pipeline(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        real = sm.EventParser.device_fingerprint
        calls = []

        def second_call_raises(*args, **kwargs):
            # The decode makes it once; the ditto sentinel's call raises.
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError("x")
            return real(*args, **kwargs)

        with (
            patch.object(sm.EventParser, "device_fingerprint", side_effect=second_call_raises),
            patch.object(monitor, "_process_parsed_signal") as process,
        ):
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is True
        assert len(calls) == 2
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
    """A standalone repeat frame answers False, as core's NEC integrations
    do (``NECCommand.from_raw_timings`` refuses fewer than 67 timings)."""

    def test_a_ditto_after_a_recognized_press_is_false(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        with patch.object(monitor, "_process_parsed_signal"):
            assert monitor._on_received_signal(_signal(_nec()), RECEIVER) is True
            assert monitor._on_received_signal(_signal(DITTO), RECEIVER) is False

    def test_short_noise_never_answers_true(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        monitor._hair_store.match_command.return_value = ("dev", "cmd")
        with patch.object(monitor, "_process_parsed_signal"):
            monitor._on_received_signal(_signal(_nec()), RECEIVER)
            for noise in ([300, -300], [9000, -2250, 560], [560, -560, 560, -560, 560]):
                assert monitor._on_received_signal(_signal(noise), RECEIVER) is False

    def test_a_ditto_still_reaches_hairs_own_repeat_handling(self):
        monitor = _monitor()
        with (
            patch.object(monitor, "_maybe_attribute_repeat_frame") as attribute,
            patch.object(monitor, "_hold_ditto") as hold,
        ):
            monitor._on_received_signal(_signal(DITTO), RECEIVER)
        attribute.assert_called_once()
        hold.assert_called_once()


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


@pytest.fixture
def _memory_store():
    from custom_components.hair import receiver_window as rw

    from .test_receiver_window import _MemStore

    _MemStore.loaded = None
    _MemStore.saved = []
    with patch.object(rw, "Store", _MemStore):
        yield


async def _pill_wired(states, **kw):
    """The Sniffer pill's door, with a monitor that only takes notes."""
    from .test_receiver_window import _Hass, _loaded_store

    hass = _Hass(states, **kw)
    await _loaded_store(hass)
    monitor = SimpleNamespace()
    hass.data["hair"]["entry-1"].update({
        "device_manager": MagicMock(), "signal_monitor": monitor,
    })
    return hass, monitor


class TestTheListenDoor:
    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_memory_store")
    async def test_the_pill_tells_the_monitor_what_it_opened_and_closed(self):
        from custom_components.hair.websocket_api import ws_receiver_listen

        from .test_receiver_window import (
            OFFICE_RX,
            _conn,
            _entries,
            _Registry,
            _registry,
            v010,
        )

        hass, monitor = await _pill_wired({OFFICE_RX: v010()})
        told: list = []
        monitor.window_opened = lambda r: told.append(("opened", r))
        monitor.window_closed = lambda r: told.append(("closed", r))
        conn = _conn()
        with _registry(_Registry(_entries())):
            await ws_receiver_listen(hass, conn, {
                "id": 2, "receiver_entity_id": OFFICE_RX, "on": True,
            })
            assert told == [("opened", OFFICE_RX)]
            await ws_receiver_listen(hass, conn, {
                "id": 3, "receiver_entity_id": OFFICE_RX, "on": False,
            })
        assert told == [("opened", OFFICE_RX), ("closed", OFFICE_RX)]
        conn.send_error.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("_memory_store")
    async def test_a_window_that_would_not_open_is_not_told(self):
        from custom_components.hair.websocket_api import ws_receiver_listen

        from .test_receiver_window import (
            OFFICE_RX,
            _conn,
            _entries,
            _Registry,
            _registry,
            v010,
        )

        hass, monitor = await _pill_wired({OFFICE_RX: v010()}, fail_on={1})
        told: list = []
        monitor.window_opened = lambda r: told.append(("opened", r))
        monitor.window_closed = lambda r: told.append(("closed", r))
        conn = _conn()
        with _registry(_Registry(_entries())):
            await ws_receiver_listen(hass, conn, {
                "id": 5, "receiver_entity_id": OFFICE_RX, "on": True,
            })
        assert conn.send_error.called
        assert told == []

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


def _ticket(n, **over):
    now = time.monotonic()
    ticket = {
        "expires": now + 5, "armed_at": now, "medium": "ir",
        "decoded_fp": None, "sig_fp": "nothing", "norm_fp": None, "row_key": "r",
    }
    ticket.update(over)
    return ticket


class TestTheEchoTiers:
    """``_match_echo``'s identity tiers, read only."""

    def test_by_decoded_identity_signal_fingerprint_and_burst(self):
        n = _n()
        for ticket in (
            _ticket(n, decoded_fp=n.decoded_fingerprint),
            _ticket(n, sig_fp=n.sig_fp),
            _ticket(n, burst_sig_fp=n.sig_fp),
        ):
            monitor = _monitor()
            monitor._echo_expectations.append(ticket)
            assert monitor.recognizes(n, RECEIVER) is True, ticket

    def test_the_tolerant_tier_only_for_a_capture_nothing_decoded(self):
        n = _n()
        monitor = _monitor()
        monitor._echo_expectations.append(_ticket(n, norm_fp=n.norm_fp))
        assert n.decoded_fingerprint is not None
        assert monitor.recognizes(n, RECEIVER) is False
        n.decoded_fingerprint = None
        assert monitor.recognizes(n, RECEIVER) is True

    def test_another_medium_is_not_an_echo(self):
        n = _n()
        monitor = _monitor()
        monitor._echo_expectations.append(
            _ticket(n, decoded_fp=n.decoded_fingerprint, medium="rf")
        )
        assert monitor.recognizes(n, RECEIVER) is False

    def test_a_ticket_spent_for_this_receiver_after_its_guard_is_a_press(self):
        n = _n()
        monitor = _monitor()
        now = time.monotonic()
        monitor._echo_expectations.append(_ticket(
            n, decoded_fp=n.decoded_fingerprint, claim_budget=1,
            claims_left={RECEIVER: 0}, guard_until=now - 0.1,
        ))
        assert monitor.recognizes(n, RECEIVER) is False
        # Another receiver still has its claim.
        assert monitor.recognizes(n, OTHER) is True
        # Inside the guard it is still ours.
        monitor._echo_expectations[0]["guard_until"] = now + 1
        assert monitor.recognizes(n, RECEIVER) is True


class TestAHeldNecButton:
    def test_a_held_button_answers_once_for_its_press(self):
        monitor = _monitor()
        monitor._trigger_manager.recognizes.return_value = True
        now = SimpleNamespace(t=100.0)
        answers = []
        with (
            patch.object(monitor, "_process_parsed_signal"),
            patch.object(sm, "monotonic", lambda: now.t),
            patch.object(sm.time, "monotonic", lambda: now.t),
        ):
            answers.append(monitor._on_received_signal(_signal(_nec()), RECEIVER))
            for _ in range(6):  # about 0.65 s of dittos
                now.t += 0.108
                answers.append(monitor._on_received_signal(_signal(DITTO), RECEIVER))
        assert answers == [True] + [False] * 6


class TestTheAirConditionerRemote:
    """``MatrixListener.recognizes`` on a real index (made-up codes)."""

    def _ready(self, **remote_kw):
        from custom_components.hair.models import TriggerRemote

        from .test_matrix_listener import _listener_ready

        remote = TriggerRemote(id="r1", name="Made-up AC", climate_matrix=True, **remote_kw)
        hass, store, listener = _listener_ready(remote)
        return remote, hass, store, listener

    def _ask(self, listener, pronto, receiver="infrared.bedroom"):
        from .test_matrix_listener import _identity

        identity = _identity(pronto)
        return listener.recognizes(
            identity.fingerprint, identity.byte_hash, identity.decoded_fingerprint, receiver,
        )

    def test_a_cell_is_recognized_and_nothing_is_recorded(self):
        from .test_matrix_listener import PRONTO_COOL_22

        remote, hass, store, listener = self._ready()
        before = dict(listener._recent_hits)
        assert self._ask(listener, PRONTO_COOL_22) is True
        assert listener._recent_hits == before
        assert remote.last_heard is None
        store.update_trigger_remote.assert_not_called()
        hass.bus.async_fire.assert_not_called()

    def test_another_receiver_than_the_remotes_scope(self):
        from .test_matrix_listener import PRONTO_COOL_22

        _remote, _hass, _store, listener = self._ready(receiver_scope=["infrared.bedroom"])
        assert self._ask(listener, PRONTO_COOL_22, "infrared.bedroom") is True
        assert self._ask(listener, PRONTO_COOL_22, "infrared.kitchen") is False

    def test_an_index_not_built_answers_no_and_builds_nothing(self):
        from .test_matrix_listener import PRONTO_COOL_22

        remote, hass, _store, listener = self._ready()
        listener._index_cache.pop(remote.id)
        with patch.object(listener, "_schedule_index_build") as build:
            assert self._ask(listener, PRONTO_COOL_22) is False
        build.assert_not_called()
        hass.async_create_task.assert_not_called()

    def test_a_remote_that_is_not_a_matrix_is_skipped(self):
        from .test_matrix_listener import PRONTO_COOL_22

        remote, _hass, _store, listener = self._ready()
        remote.climate_matrix = False
        assert self._ask(listener, PRONTO_COOL_22) is False

    def test_an_unrelated_code(self):
        from .test_matrix_listener import PRONTO_DEV_22

        _remote, _hass, _store, listener = self._ready()
        assert self._ask(listener, PRONTO_DEV_22) is False


class TestADeviceCommandOnARealStore:
    def test_the_command_index_answers(self):
        from custom_components.hair.models import IRCommand, IRDevice
        from custom_components.hair.storage import HAIRStore

        monitor = _monitor()
        n = _n()
        store = HAIRStore(MagicMock())
        store._loaded = True
        monitor._hair_store = store
        assert monitor.recognizes(n, RECEIVER) is False
        store.add_device(IRDevice(id="d", name="Made-up TV", commands=[
            IRCommand(id="c", name="Volume Up", decoded_fingerprint=n.decoded_fingerprint),
        ]))
        assert monitor.recognizes(n, RECEIVER) is True
