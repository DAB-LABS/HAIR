"""A radio remote whose every press is a different code.

A remote no reader reads, which sends a new code on every press, files
each press as a new one-hit row on its format card. Five new codes in a
row inside ten minutes, with no button heard a second time, flag the
card "every press is different": its rows are capped, a new code still
lands on it with Listen closed, and nothing on it is ever sent. A row
heard again as a new press clears the flag.

Every code here is made up.
"""
from __future__ import annotations

import inspect
import json
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_family, rf_format, rf_frames
from custom_components.hair.const import (
    DOMAIN,
    EVENT_SIGNAL_DETECTED,
    EVERY_PRESS_DIFFERENT_PRESSES,
    EVERY_PRESS_DIFFERENT_WINDOW_S,
    MEDIUM_IR,
    MEDIUM_RF,
    RF_PROTOCOL,
    RF_ROLLING_CODE,
    ROLLING_SUSPECTED,
    SUSPECTED_MAX_ROWS,
    CommandCategory,
)
from custom_components.hair.identity import SignalIdentity
from custom_components.hair.models import (
    IRCommand,
    IRDevice,
    IRTrigger,
    UnknownDevice,
    UnknownSignal,
    copy_rf_signal,
)
from custom_components.hair.rf_send import SendRefusedError, plan_radio_send
from custom_components.hair.signal_monitor import _apply_signal_provenance, every_press_card
from custom_components.hair.tests.test_radio_trigger_signal import (  # noqa: F401 (fixtures)
    _make_device,
    _remote,
    _wire,
    store,
)
from custom_components.hair.tests.test_rf_family import _frame as _pt_frame
from custom_components.hair.tests.test_rf_family_mc64 import _bytes as _mc_bytes
from custom_components.hair.tests.test_rf_family_mc64 import _capture as _mc_capture
from custom_components.hair.tests.test_rf_family_wistar import _frame as _ws_frame
from custom_components.hair.tests.test_rf_fan_remote import _frame as _fan_frame
from custom_components.hair.tests.test_rf_format_key import unread  # noqa: F401 (fixture)
from custom_components.hair.tests.test_rf_hear import RECEIVER, _Modulation, _monitor, _state

OTHER = "radio_frequency.den_cc1101_rf_receiver"
CARD = "DEV:RF:fmt:mc:650:64"
SRC = Path(__file__).parent.parent / "frontend" / "src"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


def _code(n: int) -> list[int]:
    """A made-up press no reader reads: a new counter every time."""
    return _mc_capture(_mc_bytes(counter=100 + 37 * n, button=1))


class _Clock:
    def __init__(self):
        self.t = 1_000.0


async def _press(fake_hass, monitor, capture, clock, receiver=RECEIVER, hz=433_420_000):
    """One capture from one receiver at the clock's time."""
    tasks: list = []
    fake_hass.async_create_task = MagicMock(side_effect=tasks.append)
    fake_hass.states.get = MagicMock(return_value=_state(
        RECEIVER, capturing=True, capture_phase="listening",
        frequency_hz=hz,
    ))
    signal = types.SimpleNamespace(
        timings=list(capture), frequency=None, modulation=_Modulation.OOK,
    )
    with patch(
        "custom_components.hair.signal_monitor.time.time", return_value=clock.t,
    ), patch(
        "custom_components.hair.signal_monitor.time.monotonic", return_value=clock.t,
    ):
        monitor._on_rf_signal(signal, receiver)
        while tasks:
            await tasks.pop(0)


async def _presses(
    fake_hass, monitor, captures, clock, *, gap=10.0, receiver=RECEIVER, hz=433_420_000
):
    for capture in captures:
        await _press(fake_hass, monitor, capture, clock, receiver, hz)
        clock.t += gap


def _rig(fake_hass):
    monitor, store_ = _monitor(fake_hass)
    manager = MagicMock()
    manager.on_signal_captured = MagicMock(return_value=[])
    monitor._trigger_manager = manager
    return monitor, store_, _Clock()


def _card(store_, key=CARD):
    return store_.get_device_by_fingerprint(key)


def _suspected(card) -> bool:
    return card is not None and card.rolling_state == ROLLING_SUSPECTED


async def _flagged(fake_hass, n=EVERY_PRESS_DIFFERENT_PRESSES):
    monitor, store_, clock = _rig(fake_hass)
    await _presses(fake_hass, monitor, [_code(i) for i in range(n)], clock)
    card = _card(store_)
    assert _suspected(card)
    return monitor, store_, clock, card


def test_the_numbers():
    assert EVERY_PRESS_DIFFERENT_PRESSES == 5
    assert EVERY_PRESS_DIFFERENT_WINDOW_S == 600
    assert SUSPECTED_MAX_ROWS == 8
    assert ROLLING_SUSPECTED == "suspected"


# ---------------------------------------------------------------------------
# The flag
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestTheFlag:
    async def test_five_new_codes_flag_the_card(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(5)], clock)
        card = _card(store_)
        assert _suspected(card)
        assert card.hit_count == 5
        assert len(card.signals) == 5

    async def test_four_do_not(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(4)], clock)
        card = _card(store_)
        assert not _suspected(card)
        assert card.rolling_state == "none"

    async def test_a_button_heard_again_breaks_the_run(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(4)], clock)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        await _presses(fake_hass, monitor, [_code(i) for i in range(10, 14)], clock)
        card = _card(store_)
        assert not _suspected(card)
        assert len(card.signals) == 8

    async def test_a_button_heard_again_clears_the_flag(self, fake_hass):
        monitor, _store, clock, card = await _flagged(fake_hass)
        await _presses(fake_hass, monitor, [_code(2)], clock)
        assert card.rolling_state == "none"
        # And a new run has to start from nothing.
        await _presses(fake_hass, monitor, [_code(i) for i in range(20, 24)], clock)
        assert not _suspected(card)
        await _presses(fake_hass, monitor, [_code(24)], clock)
        assert _suspected(card)

    async def test_one_press_on_two_receivers_counts_once(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        for i in range(4):
            # The two receivers read the same press as two codes.
            await _press(fake_hass, monitor, _code(2 * i), clock, RECEIVER)
            clock.t += 0.2
            await _press(fake_hass, monitor, _code(2 * i + 1), clock, OTHER)
            clock.t += 10.0
        card = _card(store_)
        assert len(card.signals) == 8
        assert card.hit_count == 4
        assert not _suspected(card)
        await _press(fake_hass, monitor, _code(50), clock, OTHER)
        assert _suspected(card)
        assert card.hit_count == 5

    async def test_the_same_receiver_twice_is_two_presses(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(5)], clock, gap=0.5)
        card = _card(store_)
        assert card.hit_count == 5
        assert _suspected(card)

    async def test_an_old_run_starts_again(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(4)], clock)
        clock.t += EVERY_PRESS_DIFFERENT_WINDOW_S
        await _presses(fake_hass, monitor, [_code(i) for i in range(10, 14)], clock)
        card = _card(store_)
        assert not _suspected(card)
        await _presses(fake_hass, monitor, [_code(14)], clock)
        assert _suspected(card)

    async def test_a_held_button_does_not_clear_it(self, fake_hass):
        monitor, _store, clock, card = await _flagged(fake_hass)
        last = _code(EVERY_PRESS_DIFFERENT_PRESSES - 1)
        clock.t -= 10.0  # back to the last press
        clock.t += 0.1
        for _ in range(2):
            await _press(fake_hass, monitor, last, clock)
            clock.t += 0.1
        assert _suspected(card)


# ---------------------------------------------------------------------------
# The cap and Listen
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestTheCard:
    async def test_a_flagged_card_keeps_its_newest_rows(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(12)], clock)
        card = _card(store_)
        assert _suspected(card)
        assert len(card.signals) == SUSPECTED_MAX_ROWS
        assert card.hit_count == 12
        first = _code(0)
        found = rf_frames.analyze(first)
        assert found is not None
        assert store_.find_filed_signal(
            SignalIdentity(None, found.frame_hash, found.fingerprint), prune=False,
        ) is None
        newest = rf_frames.analyze(_code(11))
        assert store_.find_filed_signal(
            SignalIdentity(None, newest.frame_hash, newest.fingerprint), prune=False,
        ) is not None

    async def test_listen_closed_keeps_a_new_code_on_a_flagged_card(self, fake_hass):
        monitor, _store, clock, card = await _flagged(fake_hass)
        monitor.rf_always_on.attach(RECEIVER)
        assert not monitor.rf_always_on.window_open(RECEIVER)
        await _presses(fake_hass, monitor, [_code(30)], clock)
        assert len(card.signals) == EVERY_PRESS_DIFFERENT_PRESSES + 1

    async def test_listen_closed_drops_a_new_code_on_any_other_card(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(2)], clock)
        monitor.rf_always_on.attach(RECEIVER)
        await _presses(fake_hass, monitor, [_code(30)], clock)
        assert len(_card(store_).signals) == 2


# ---------------------------------------------------------------------------
# Nothing on a flagged card is sent
# ---------------------------------------------------------------------------


def _hair_device():
    return IRDevice(id="hd1", name="Fan")


def _command_from(row) -> IRCommand:
    """As the assign door makes one: the capture's code, then the row's
    identity and radio fields."""
    command = IRCommand(
        name="A", category=CommandCategory.CUSTOM, protocol=row.protocol,
        raw_timings=list(row.raw_timings),
    )
    _apply_signal_provenance(command, row)
    return command


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestNothingIsSent:
    async def test_test(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        fake_hass.states.get = MagicMock(return_value=_state("radio_frequency.tx"))
        result = await monitor.test_signal(card.signals[0].id, "radio_frequency.tx")
        assert result["success"] is False
        assert result["code"] == RF_ROLLING_CODE

    async def test_assign(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        device = _hair_device()
        monitor._hair_store.get_device = MagicMock(return_value=device)
        result = await monitor.assign_signal(
            card.id, card.signals[0].id, "hd1", "Up", "custom",
        )
        assert result["code"] == RF_ROLLING_CODE
        assert device.commands == []

    async def test_assign_to_a_new_device(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        result = await monitor.assign_to_new_device(
            device_id=card.id, signal_id=card.signals[0].id, device_name="Fan",
            device_type="switch", emitter_entity_ids=["radio_frequency.tx"],
            command_name="Up", command_category="custom",
        )
        assert result["code"] == RF_ROLLING_CODE

    async def test_make_a_device_from_the_card(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        device = _hair_device()
        monitor._hair_store.get_device = MagicMock(return_value=device)
        result = await monitor.copy_signals_to_device(card.id, "hd1")
        assert result == {
            "success": True, "copied": 0,
            "rolling_left_out": EVERY_PRESS_DIFFERENT_PRESSES,
        }
        assert device.commands == []

    async def test_a_command_made_before_the_flag(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        command = _command_from(_card(store_).signals[0])
        assert command.medium == MEDIUM_RF
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        with pytest.raises(SendRefusedError) as before:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert before.value.code != RF_ROLLING_CODE
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 5)], clock)
        assert _suspected(_card(store_))
        assert store_.suspected_row(command)
        with pytest.raises(SendRefusedError) as after:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert after.value.code == RF_ROLLING_CODE

    async def test_a_command_whose_row_was_trimmed_off(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        command = _command_from(_card(store_).signals[0])
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 12)], clock)
        card = _card(store_)
        assert command.byte_hash not in {s.byte_hash for s in card.signals}
        assert store_.suspected_row(command)
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert err.value.code == RF_ROLLING_CODE

    def test_a_trimmed_row_is_looked_up_at_its_own_frequency(self):
        """A frame one family reads only near its own frequency: there it
        has a card of its own, elsewhere it is a code no reader reads."""
        from custom_components.hair.signal_store import _unread_card_key

        frame = _fan_frame("01101", 0x20)
        kind = rf_format.PREFIX + ":pwm:1200:12"
        with patch.object(
            rf_format, "format_key", MagicMock(return_value=kind)
        ), patch.object(rf_family, "read_by_a_family", MagicMock(return_value=False)):
            assert _unread_card_key(frame, [kind], 303_875_000) is None
            assert _unread_card_key(frame, [kind], 433_920_000) == kind

    async def test_the_refusal_says_why(self, fake_hass):
        from custom_components.hair.const import (
            RF_EVERY_PRESS_MESSAGE,
            RF_ROLLING_CODE_MESSAGE,
        )
        from custom_components.hair.signal_monitor import _rolling_refusal

        _monitor, store_, _clock, card = await _flagged(fake_hass)
        assert RF_EVERY_PRESS_MESSAGE == (
            "This remote's code changes on every press, so this code can't be sent."
        )
        assert RF_EVERY_PRESS_MESSAGE != RF_ROLLING_CODE_MESSAGE
        command = _command_from(card.signals[0])
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert str(err.value) == RF_EVERY_PRESS_MESSAGE or (
            RF_EVERY_PRESS_MESSAGE in str(err.value.args)
        )
        assert _rolling_refusal(card.signals[0], store_)["error"] == RF_EVERY_PRESS_MESSAGE

    async def test_the_refusal_lifts_when_the_flag_clears(self, fake_hass):
        from custom_components.hair.signal_monitor import _rolling_refusal

        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        # A command made from a row that is later trimmed off the card:
        # refused through the kind while the card is flagged.
        gone = _command_from(_card(store_).signals[0])
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 12)], clock)
        card = _card(store_)
        kept = card.signals[-1]
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        assert store_.suspected_row(gone)
        assert _rolling_refusal(kept, store_) is not None
        # One of its buttons is heard a second time: the flag clears, and
        # with it every refusal that stood on it.
        await _presses(fake_hass, monitor, [_code(8)], clock)
        assert card.rolling_state == "none"
        assert not store_.suspected_row(gone)
        assert not store_.suspected_row(kept)
        assert _rolling_refusal(kept, store_) is None
        for command in (gone, _command_from(kept)):
            with pytest.raises(SendRefusedError) as err:
                plan_radio_send(fake_hass, command, [], "Fan")
            assert err.value.code != RF_ROLLING_CODE

    async def test_no_store_lets_the_send_guard_pass(self, fake_hass):
        _monitor, _store, _clock, card = await _flagged(fake_hass)
        command = _command_from(card.signals[0])
        fake_hass.data.pop(DOMAIN, None)
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert err.value.code != RF_ROLLING_CODE

    async def test_the_wig_export_leaves_it_out(self, fake_hass):
        from custom_components.hair.wig_export import build_wig_from_device

        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        device = _hair_device()
        command = _command_from(_card(store_).signals[0])
        command.rf_frequency_hz = command.rf_frequency_hz or 433_920_000
        device.add_command(command)
        build = build_wig_from_device(device, signal_store=store_)
        assert build.wig is not None and len(build.wig.signals) == 1
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 5)], clock)
        build = build_wig_from_device(device, signal_store=store_)
        assert build.wig is None or build.wig.signals == []
        assert build.skipped == 1
        assert any(
            note.endswith("was left out: its remote's code changes on every press.")
            for note in build.notes
        )

    async def test_the_remote_make_device_door(self, fake_hass, store):  # noqa: F811
        _monitor, catalog, _clock, card = await _flagged(fake_hass)
        triggers = []
        for i, row in enumerate(card.signals):
            trig = IRTrigger(
                name=f"Press {i}", signal_fingerprint=row.fingerprint,
                protocol=RF_PROTOCOL, byte_hash=row.byte_hash,
            )
            copy_rf_signal(row, trig)
            triggers.append(trig)
        remote = _remote(store, *triggers)
        _wire(fake_hass, store, catalog)
        device, result = await _make_device(fake_hass, store, remote.id)
        assert device.commands == []
        assert result["rolling_left_out"] == len(triggers)
        # The triggers stay: receiving is allowed.
        assert len(store.get_triggers_for_remote(remote.id)) == len(triggers)


class TestTheDoorsAsk:
    @pytest.mark.parametrize(
        "name", ["ws_wig_make_device", "ws_wigs_supersede", "ws_trigger_remote_make_device"],
    )
    def test_each_websocket_door_asks_before_it_adds(self, name):
        from custom_components.hair import websocket_api as ws

        source = inspect.getsource(getattr(ws, name))
        check = source.index("_suspected_row(")
        assert check < source.index("device.add_command(command)", check)

    def test_the_export_callers_pass_the_store(self):
        from custom_components.hair import websocket_api as ws

        source = inspect.getsource(ws)
        assert "build_wig_from_device(device)" not in source
        assert source.count("signal_store=") >= 2

    def test_creating_a_trigger_does_not_ask(self):
        from custom_components.hair import signal_monitor, websocket_api

        for module, name in (
            (signal_monitor.SignalMonitor, "copy_signals_to_trigger_remote"),
            (websocket_api, "ws_create_trigger"),
        ):
            source = inspect.getsource(getattr(module, name))
            assert "suspected_row" not in source
            assert "_suspected_row" not in source


# ---------------------------------------------------------------------------
# What never flags
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestWhatNeverFlags:
    async def _six(self, fake_hass, captures, hz=433_420_000):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, captures, clock, hz=hz)
        cards = store_.get_all_devices()
        assert cards
        for card in cards:
            assert card.rolling_state != ROLLING_SUSPECTED, card.fingerprint
        return cards

    async def test_a_read_family_mc64(self, fake_hass):
        cards = await self._six(fake_hass, [
            _mc_capture(_mc_bytes(counter=100 + 37 * i, button=1 << i)) for i in range(6)
        ])
        assert all(not c.fingerprint.startswith(rf_format.PREFIX) for c in cards)

    async def test_a_read_family_wistar(self, fake_hass):
        await self._six(fake_hass, [
            _ws_frame(counter=10 + 9 * i, channel=1 + 2 * (i % 3), button=(0x80, 0x40)[i % 2]) * 4
            for i in range(6)
        ])

    async def test_a_fixed_identity_remote(self, fake_hass):
        cards = await self._six(fake_hass, [
            _fan_frame("01101", code) * 4 for code in (0x20, 0x10, 0x08, 0x04, 0x02, 0x01)
        ], hz=303_875_000)
        assert [c.fingerprint for c in cards] == ["DEV:RF:uc7078t:0D"]

    async def test_an_address_first_remote(self, fake_hass):
        cards = await self._six(fake_hass, [
            _pt_frame(0x950E40 + i) * 4 for i in range(6)
        ])
        assert all(c.fingerprint.count(":") == 4 for c in cards)

    @pytest.mark.usefixtures("unread")
    async def test_an_old_pulse_count_card(self, fake_hass):
        with patch.object(rf_format, "format_key", MagicMock(return_value=None)):
            cards = await self._six(fake_hass, [_code(i) for i in range(6)])
        assert all(not c.fingerprint.startswith(rf_format.PREFIX) for c in cards)

    @pytest.mark.usefixtures("unread")
    @pytest.mark.parametrize("source", ["manual", "plucked"])
    async def test_a_clipped_or_plucked_card(self, fake_hass, source):
        monitor, store_, clock = _rig(fake_hass)
        store_.add_device(UnknownDevice(
            fingerprint=CARD, source=source, medium=MEDIUM_RF, rolling_state="none",
        ))
        await _presses(fake_hass, monitor, [_code(i) for i in range(6)], clock)
        card = _card(store_)
        assert card.source == source
        assert card.rolling_state != ROLLING_SUSPECTED


class TestTheRule:
    def test_an_infrared_card(self):
        card = UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_IR)
        row = UnknownSignal(fingerprint="x", medium=MEDIUM_IR)
        assert every_press_card(card, row) is False

    def test_a_sniffed_format_card(self):
        card = UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_RF)
        row = UnknownSignal(fingerprint="x", medium=MEDIUM_RF)
        assert every_press_card(card, row) is True
        row.decoded_fingerprint = "RF:mc64:1"
        assert every_press_card(card, row) is False


# ---------------------------------------------------------------------------
# The store and the payloads
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", [None, "none", "absent"])
def test_an_old_card_loads_and_saves_as_it_was(state):
    data = UnknownDevice(
        fingerprint=CARD, source="sniffed", medium=MEDIUM_RF, rolling_state="none",
    ).to_dict()
    if state == "absent":
        del data["rolling_state"]
    else:
        data["rolling_state"] = state
    once = UnknownDevice.from_dict(json.loads(json.dumps(data))).to_dict()
    twice = UnknownDevice.from_dict(json.loads(json.dumps(once))).to_dict()
    assert once == twice
    assert once["rolling_state"] == (None if state == "absent" else state)
    assert {k: v for k, v in once.items() if k != "rolling_state"} == {
        k: v for k, v in data.items() if k != "rolling_state"
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestThePanelIsTold:
    async def test_the_detected_event_carries_the_state(self, fake_hass):
        monitor, _store, clock = _rig(fake_hass)
        fake_hass.bus.async_fire = MagicMock()
        await _presses(fake_hass, monitor, [_code(i) for i in range(5)], clock)
        events = [
            c.args[1] for c in fake_hass.bus.async_fire.call_args_list
            if c.args[0] == EVENT_SIGNAL_DETECTED
        ]
        assert [e["rolling_state"] for e in events] == ["none"] * 4 + [ROLLING_SUSPECTED]

    async def test_the_card_summary_and_its_rows(self, fake_hass):
        from custom_components.hair.tests.test_decoded_tx_consistency import _make_connection
        from custom_components.hair.websocket_api import (
            _unknown_device_summary,
            ws_get_unknown_device,
        )

        monitor, store_, _clock, card = await _flagged(fake_hass)
        assert _unknown_device_summary(card)["rolling_state"] == ROLLING_SUSPECTED
        fake_hass.data[DOMAIN] = {"entry-1": {
            "signal_monitor": monitor, "signal_store": store_, "store": None,
            "device_manager": MagicMock(),
        }}
        conn = _make_connection()
        await ws_get_unknown_device(fake_hass, conn, {"id": 1, "device_id": card.id})
        result = conn.send_result.call_args[0][1]
        assert result["rolling_state"] == ROLLING_SUSPECTED
        assert result["signals"]
        assert all(row["rf_suspected"] is True for row in result["signals"])

    async def test_an_unflagged_cards_rows_say_nothing(self, fake_hass):
        from custom_components.hair.tests.test_decoded_tx_consistency import _make_connection
        from custom_components.hair.websocket_api import ws_get_unknown_device

        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        card = _card(store_)
        fake_hass.data[DOMAIN] = {"entry-1": {
            "signal_monitor": monitor, "signal_store": store_, "store": None,
            "device_manager": MagicMock(),
        }}
        conn = _make_connection()
        await ws_get_unknown_device(fake_hass, conn, {"id": 1, "device_id": card.id})
        result = conn.send_result.call_args[0][1]
        assert not any(row.get("rf_suspected") for row in result["signals"])


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


class TestThePanel:
    def test_the_types(self):
        types_ts = _read("types.ts")
        assert "rolling_state?: string | null;" in types_ts
        assert "rf_suspected?: boolean;" in types_ts

    def test_the_line_on_a_flagged_card(self):
        line = _read("recognize-line.ts")
        assert 'card.rolling_state !== "suspected"' in line
        source = _read("ir-signal-monitor.ts")
        assert "this._renderRecognizeLine(device)" in source
        assert 't("recognize.detected_before")' in source

    def test_a_held_row_shows_only_its_trash(self):
        source = _read("ir-signal-monitor.ts")
        start = source.index("private _renderSignalActions(")
        body = source[start:source.index('class="action-btn assign-btn', start)]
        assert "if (heldRow(sig))" in body
        held = body[body.index("if (heldRow(sig))"):]
        assert "_renderTrash(device, sig)" in held
        for chip in ("assign-btn", "test-btn", "trigger-btn", "renderEditBtn"):
            assert chip not in held

    def test_test_and_assign_say_nothing_of_it(self):
        source = _read("ir-signal-monitor.ts")
        start = source.index('class="action-btn test-btn"')
        button = source[start:source.index("</button>", start)]
        assert "rf_suspected" not in button
        assert "every_press_different" not in button
        assert "rf_suspected" not in _read("ir-assign-signal-dialog.ts")

    def test_every_language_has_the_line(self):
        english = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
        assert english["recognize.detected_before"] == (
            "Changing codes detected. This remote has"
        )
        files = sorted((SRC / "locales").glob("*.json"))
        assert len(files) == 12
        for path in files:
            text = json.loads(path.read_text(encoding="utf-8"))
            line = text.get("recognize.detected_before", "") + text.get(
                "recognize.detected_after", ""
            )
            assert line and "\u2014" not in line, path.name


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestARemoteThatRepeatsSharesTheCard:
    """A fixed-code remote of the same kind is filed on the same card.
    Its buttons have each been heard as two presses, which no remote
    that changes its code on every press can do."""

    async def _both(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        fixed = [_code(100 + i) for i in range(3)]
        await _presses(fake_hass, monitor, fixed + fixed, clock)
        card = _card(store_)
        assert [row.hit_count for row in card.signals] == [2, 2, 2]
        command = _command_from(card.signals[0])
        kept = {row.id for row in card.signals}
        await _presses(fake_hass, monitor, [_code(i) for i in range(12)], clock)
        assert _suspected(card)
        return monitor, store_, clock, card, command, kept

    async def test_its_rows_are_never_trimmed(self, fake_hass):
        _monitor, _store, _clock, card, _command, kept = await self._both(fake_hass)
        assert kept <= {row.id for row in card.signals}
        once = [row for row in card.signals if row.hit_count < 2]
        assert len(once) == SUSPECTED_MAX_ROWS

    async def test_its_rows_and_commands_are_still_sent(self, fake_hass):
        _monitor, store_, _clock, card, command, kept = await self._both(fake_hass)
        for row in card.signals:
            assert store_.suspected_row(row) is (row.id not in kept)
        assert not store_.suspected_row(command)

    async def test_a_row_heard_once_is_held_back(self, fake_hass):
        _monitor, store_, _clock, card, _command, _kept = await self._both(fake_hass)
        once = next(row for row in card.signals if row.hit_count < 2)
        assert store_.suspected_row(_command_from(once))

    async def test_only_the_held_rows_are_marked(self, fake_hass):
        from custom_components.hair.tests.test_decoded_tx_consistency import _make_connection
        from custom_components.hair.websocket_api import ws_get_unknown_device

        monitor, store_, _clock, card, _command, kept = await self._both(fake_hass)
        learned = next(row for row in card.signals if row.id not in kept)
        learned.decoded_fingerprint = "RFL:fmt:0123"
        fake_hass.data[DOMAIN] = {"entry-1": {
            "signal_monitor": monitor, "signal_store": store_, "store": None,
            "device_manager": MagicMock(),
        }}
        conn = _make_connection()
        await ws_get_unknown_device(fake_hass, conn, {"id": 1, "device_id": card.id})
        rows = conn.send_result.call_args[0][1]["signals"]
        for row in rows:
            held = row["id"] not in kept and row["id"] != learned.id
            assert row.get("rf_suspected", False) is held, row["id"]
        assert any(row.get("rf_suspected") for row in rows)

    async def test_listen_closed_does_not_take_them(self, fake_hass):
        monitor, store_, clock, card, command, kept = await self._both(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(20, 40)], clock)
        assert kept <= {row.id for row in card.signals}
        assert not store_.suspected_row(command)


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestPressedAgainNeedsTimeBetween:
    """A second capture of a code soon after its first is the same press
    arriving in two pieces, not a second press: it proves nothing about
    the remote."""

    @pytest.mark.parametrize("gap", [0.8, 2.9])
    async def test_a_second_capture_soon_after_changes_nothing(self, fake_hass, gap):
        monitor, store_, clock, card = await _flagged(fake_hass)
        before = {r.id for r in card.signals}
        await _press(fake_hass, monitor, _code(20), clock)
        (row,) = [r for r in card.signals if r.id not in before]
        clock.t += gap
        await _press(fake_hass, monitor, _code(20), clock)
        assert _suspected(card)
        assert not row.pressed_again
        assert store_.suspected_row(row)
        assert store_.suspected_row(_command_from(row))

    async def test_a_second_press_later_counts(self, fake_hass):
        monitor, _store, clock, card = await _flagged(fake_hass)
        before = {r.id for r in card.signals}
        await _press(fake_hass, monitor, _code(20), clock)
        (row,) = [r for r in card.signals if r.id not in before]
        clock.t += 3.0
        await _press(fake_hass, monitor, _code(20), clock)
        assert not _suspected(card)
        assert row.pressed_again

    async def test_a_row_from_before_a_restart_is_old_enough(self, fake_hass):
        monitor, _store, clock, card = await _flagged(fake_hass)
        before = {r.id for r in card.signals}
        await _press(fake_hass, monitor, _code(20), clock)
        (row,) = [r for r in card.signals if r.id not in before]
        monitor._row_first.clear()
        clock.t += 0.8
        await _press(fake_hass, monitor, _code(20), clock)
        assert row.pressed_again

    def test_the_row_keeps_it(self):
        row = UnknownSignal(fingerprint="f", pressed_again=True)
        assert "pressed_again" not in UnknownSignal(fingerprint="f").to_dict()
        assert UnknownSignal.from_dict(row.to_dict()).pressed_again is True
