"""Pinned remotes: the Ignore echoes box (GH #378).

A pinned relay mints an echo ticket so the remote does not hear its own
send and repeat it. The ticket and the post-send guard after it claim
every capture of the relayed button for about two seconds, so a volume
button tapped again inside that time was swallowed. A pin's Ignore
echoes box, checked by default, keeps that. Unchecked, the user says the
remote's receivers cannot hear the device's emitter, and its relays are
not claimed on them at all.

What is pinned here:

- the list on the remote: saved only when not empty, absent means every
  pin ignores echoes, dropped with its pin, by Track only, and at load
  when it outlives its pin;
- the door: the optional field checks and unchecks it, leaves it alone
  when omitted, and a Track only pin always reads checked;
- the claims: an unchecked pin's relay is claimed on none of its
  remote's receivers, not by budget, guard or garble, and taps of the
  same button 0.4 s apart all reach the remote; every other receiver,
  and every other send, claims as before; a remote with no scope means
  every receiver; a hold ear answers as its receiver (the capture path
  half is in test_hold_ear.py); a radio ticket carries it too;
- the trigger manager sends an unchecked pin's relay marked and a
  checked pin's, a follow's and any other send unmarked;
- the breaker on an unchecked pin, simulated with a send that takes
  time and an emitter that acks before its burst has played: a held
  button, a fast sweep and slow taps relay every press; a loop stops by
  itself after the probe at any send and echo time, a spaced burst's
  several echoes included; a loop that still fires after the air
  margin is cut once its chain has run a minute, and one that fires
  fast by the rate backstop; a hold runs the full minute, is cut there
  and is called a hold; a loop's silent probes warn, a hand clears
  them and they decay; a checked pin is as before.
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair.const import (
    PINNED_CHAIN_MAX_S,
    PINNED_LOOP_MAX_SENDS,
    PINNED_LOOP_MAX_SENDS_ECHOES_HEARD,
    PINNED_PROBE_AFTER,
    PINNED_PROBE_MARGIN_S,
    PINNED_PROBE_S,
    PINNED_SILENT_PROBES_DECAY_S,
    PINNED_SILENT_PROBES_WARN,
)
from custom_components.hair.ir_command import RawTimingsCommand
from custom_components.hair.models import TriggerRemote
from custom_components.hair.pin_echo import (
    ALL_RECEIVERS,
    current_no_claim_on,
    may_claim,
    no_claim_on_for,
    relaying_with_echoes_heard,
)
from custom_components.hair.pin_retransmit import RetransmitDispatcher

from .test_echo_ticket_lifetime import FRAME, RX, _capture, rig  # noqa: F401
from .test_pin_retransmit import _Sender, _TaskHass
from .test_rf_send import captures, keyfob  # noqa: F401
from .test_toggle_power_matrix import _device, _flat_device, _Manager, _ws

RX2 = "infrared.kitchen_rx"
BROADLINK = "infrared.cabinet_broadlink"

# ---------------------------------------------------------------------------
# The list on the remote
# ---------------------------------------------------------------------------


class TestStorage:
    def test_every_pin_ignores_echoes_until_unchecked(self):
        remote = TriggerRemote(id="r", pinned_device_ids=["d"])
        assert remote.ignores_echoes("d") is True
        assert "echoes_heard_device_ids" not in remote.to_dict()
        assert TriggerRemote.from_dict(
            {"id": "r", "pinned_device_ids": ["d"]}
        ).echoes_heard_device_ids == []

    def test_unchecking_and_checking_report_a_change_once(self):
        remote = TriggerRemote(id="r", pinned_device_ids=["d"])
        assert remote.set_ignore_echoes("d", False) is True
        assert remote.set_ignore_echoes("d", False) is False
        assert remote.echoes_heard_device_ids == ["d"]
        assert remote.ignores_echoes("d") is False
        assert remote.set_ignore_echoes("d", True) is True
        assert remote.echoes_heard_device_ids == []

    def test_the_list_round_trips(self):
        remote = TriggerRemote(id="r", pinned_device_ids=["d", "e"])
        remote.set_ignore_echoes("e", False)
        data = remote.to_dict()
        assert data["echoes_heard_device_ids"] == ["e"]
        loaded = TriggerRemote.from_dict(data)
        assert loaded.ignores_echoes("d") is True
        assert loaded.ignores_echoes("e") is False

    def test_a_track_only_pin_has_nothing_to_ignore(self):
        remote = TriggerRemote(id="r", pinned_device_ids=["d"])
        remote.set_ignore_echoes("d", False)
        remote.set_pin_mode("d", "track")
        assert remote.ignores_echoes("d") is True
        loaded = TriggerRemote.from_dict({
            "id": "r", "pinned_device_ids": ["d", "e"],
            "track_only_device_ids": ["d"],
            "echoes_heard_device_ids": ["d", "e"],
        })
        assert loaded.echoes_heard_device_ids == ["e"]

    def test_the_other_modes_keep_the_box(self):
        remote = TriggerRemote(id="r", pinned_device_ids=["d"])
        remote.set_ignore_echoes("d", False)
        remote.set_pin_mode("d", "except_power")
        remote.set_pin_mode("d", "send")
        assert remote.ignores_echoes("d") is False

    def test_it_goes_with_the_pin(self):
        remote = TriggerRemote(id="r", pinned_device_ids=["d"])
        remote.set_ignore_echoes("d", False)
        remote.drop_pin_mode("d")
        assert remote.echoes_heard_device_ids == []

    def test_a_mark_without_its_pin_is_pruned_at_load(self, fake_hass):
        from custom_components.hair.storage import HAIRStore

        store = HAIRStore(fake_hass)
        store.add_device(_device())
        remote = TriggerRemote(id="r", pinned_device_ids=["dev-1"],
                               echoes_heard_device_ids=["dev-1", "gone"])
        store.add_trigger_remote(remote)
        assert store._prune_dangling_pins(remote) is True
        assert remote.echoes_heard_device_ids == ["dev-1"]

    def test_deleting_the_device_drops_it(self):
        from custom_components.hair.device_manager import DeviceManager

        remote = TriggerRemote(id="r", pinned_device_ids=["dev-1", "other"],
                               echoes_heard_device_ids=["dev-1", "other"])
        store = MagicMock()
        store.get_all_trigger_remotes = MagicMock(return_value=[remote])
        manager = DeviceManager(MagicMock(), store, MagicMock(), "entry-1")
        manager._unpin_deleted_device("dev-1")
        assert remote.echoes_heard_device_ids == ["other"]


# ---------------------------------------------------------------------------
# The door
# ---------------------------------------------------------------------------


def _msg(**fields):
    return {"id": 7, "type": "hair/trigger-remote/pin-mode",
            "remote_id": "tr1", "device_id": "dev1", "mode": "send", **fields}


class TestTheDoor:
    @pytest.mark.asyncio
    async def test_unchecks_and_checks(self, fake_hass):
        from custom_components.hair.websocket_api import ws_set_pin_mode

        remote = TriggerRemote(id="tr1", name="Handset", pinned_device_ids=["dev1"])
        store, conn = _ws(fake_hass, remote, _flat_device({"turn_on": "Power"}))
        await ws_set_pin_mode(fake_hass, conn, _msg(ignore_echoes=False))
        assert remote.echoes_heard_device_ids == ["dev1"]
        assert conn.send_result.call_args.args[1]["echoes_heard_device_ids"] == ["dev1"]
        await ws_set_pin_mode(fake_hass, conn, _msg(ignore_echoes=True))
        assert remote.echoes_heard_device_ids == []
        assert store.async_save.await_count == 2

    @pytest.mark.asyncio
    async def test_omitted_leaves_it_and_saves_nothing(self, fake_hass):
        from custom_components.hair.websocket_api import ws_set_pin_mode

        remote = TriggerRemote(id="tr1", name="Handset", pinned_device_ids=["dev1"],
                               echoes_heard_device_ids=["dev1"])
        store, conn = _ws(fake_hass, remote, _flat_device({"turn_on": "Power"}))
        await ws_set_pin_mode(fake_hass, conn, _msg())
        assert remote.echoes_heard_device_ids == ["dev1"]
        store.async_save.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_box_alone_leaves_the_mode(self, fake_hass):
        """A dialog writes only what changed in it (GH #378 follow-up):
        no mode, and the stored mode stays."""
        from custom_components.hair.websocket_api import ws_set_pin_mode

        remote = TriggerRemote(id="tr1", name="Handset", pinned_device_ids=["dev1"])
        remote.set_pin_mode("dev1", "except_power")
        store, conn = _ws(fake_hass, remote, _flat_device({"power_toggle": "Power"}))
        msg = _msg(ignore_echoes=False)
        del msg["mode"]
        await ws_set_pin_mode(fake_hass, conn, msg)
        assert remote.pin_mode("dev1") == "except_power"
        assert remote.echoes_heard_device_ids == ["dev1"]
        assert store.async_save.await_count == 1

    @pytest.mark.asyncio
    async def test_the_mode_alone_leaves_the_box(self, fake_hass):
        from custom_components.hair.websocket_api import ws_set_pin_mode

        remote = TriggerRemote(id="tr1", name="Handset", pinned_device_ids=["dev1"],
                               echoes_heard_device_ids=["dev1"])
        _store, conn = _ws(fake_hass, remote, _flat_device({"power_toggle": "Power"}))
        await ws_set_pin_mode(fake_hass, conn, _msg(mode="except_power"))
        assert remote.pin_mode("dev1") == "except_power"
        assert remote.echoes_heard_device_ids == ["dev1"]

    @pytest.mark.asyncio
    async def test_the_box_alone_on_a_track_only_pin_stays_checked(self, fake_hass):
        from custom_components.hair.websocket_api import ws_set_pin_mode

        remote = TriggerRemote(id="tr1", name="Handset", pinned_device_ids=["dev1"])
        remote.set_pin_mode("dev1", "track")
        store, conn = _ws(fake_hass, remote, _flat_device({"turn_on": "Power"}))
        msg = _msg(ignore_echoes=False)
        del msg["mode"]
        await ws_set_pin_mode(fake_hass, conn, msg)
        assert remote.echoes_heard_device_ids == []
        store.async_save.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_track_only_pin_always_reads_checked(self, fake_hass):
        from custom_components.hair.websocket_api import ws_set_pin_mode

        remote = TriggerRemote(id="tr1", name="Handset", pinned_device_ids=["dev1"])
        _store, conn = _ws(fake_hass, remote, _flat_device({"turn_on": "Power"}))
        await ws_set_pin_mode(fake_hass, conn, _msg(mode="track", ignore_echoes=False))
        assert remote.track_only_device_ids == ["dev1"]
        assert remote.echoes_heard_device_ids == []


# ---------------------------------------------------------------------------
# The claims
# ---------------------------------------------------------------------------


def _relay(monitor, clock, no_claim_on, *, send_count: int = 1):
    """A relay sent the way the trigger manager sends one, armed by the
    emitter's beacon 0.15 s in."""
    with relaying_with_echoes_heard(no_claim_on):
        monitor.record_send(
            RawTimingsCommand(FRAME), "Pinned send: Amplifier / Volume Up",
            [BROADLINK], send_count=send_count, air_s=0.07 * send_count,
            burst=None,
        )
    exp = monitor._echo_expectations[-1]
    monitor._arm_expectation(exp, clock.t + 0.15)
    return exp


async def _tap(monitor, tm, clock, at: float, receiver: str = RX) -> bool:
    """A handset tap ``at`` seconds after the relay; True if it reached
    the remote."""
    clock.t = 1000.0 + at
    tm.on_signal_captured.reset_mock()
    await monitor._process_parsed_signal(_capture(), receiver_entity_id=receiver)
    return tm.on_signal_captured.called


class TestTheClaims:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("send_count", [1, 3])
    async def test_every_tap_of_the_same_button_reaches_the_remote(
        self, rig, send_count  # noqa: F811
    ):
        monitor, tm, clock, _loop = rig
        exp = _relay(monitor, clock, frozenset({RX}), send_count=send_count)
        assert exp["no_claim_on"] == frozenset({RX})
        # Inside the budget, the guard and the garble window alike.
        for at in (0.2, 0.4, 0.8, 1.2, 1.6, 2.0, 2.4, 2.8):
            assert await _tap(monitor, tm, clock, at), at

    @pytest.mark.asyncio
    async def test_a_checked_pin_still_swallows_them(self, rig):  # noqa: F811
        monitor, tm, clock, _loop = rig
        _relay(monitor, clock, None)
        assert not await _tap(monitor, tm, clock, 0.4)
        assert not await _tap(monitor, tm, clock, 1.2)

    @pytest.mark.asyncio
    async def test_after_the_budget_the_guard_would_claim(self, rig):  # noqa: F811
        """The guard alone: budget spent on another receiver's echo does
        not reopen it for this one, and its own budget is spent first."""
        monitor, tm, clock, _loop = rig
        exp = _relay(monitor, clock, frozenset({RX}))
        exp["claims_left"] = {RX: 0}
        assert await _tap(monitor, tm, clock, 0.5)

    @pytest.mark.asyncio
    async def test_the_garble_swallow_skips_it_too(self, rig):  # noqa: F811
        monitor, tm, clock, _loop = rig
        exp = _relay(monitor, clock, frozenset({RX}))
        # Past the identity windows, inside the garble window.
        exp["expires"] = 1000.0
        exp["guard_until"] = 0.0
        assert await _tap(monitor, tm, clock, 2.0)

    @pytest.mark.asyncio
    async def test_another_receiver_claims_as_before(self, rig):  # noqa: F811
        monitor, tm, clock, _loop = rig
        _relay(monitor, clock, frozenset({RX}))
        assert not await _tap(monitor, tm, clock, 0.4, receiver=RX2)

    @pytest.mark.asyncio
    async def test_a_remote_with_no_scope_means_every_receiver(self, rig):  # noqa: F811
        monitor, tm, clock, _loop = rig
        _relay(monitor, clock, no_claim_on_for([]))
        assert await _tap(monitor, tm, clock, 0.4, receiver=RX2)
        assert await _tap(monitor, tm, clock, 0.8, receiver=RX)

    @pytest.mark.asyncio
    async def test_any_other_send_is_claimed_on_the_same_receiver(self, rig):  # noqa: F811
        """The panel's send of the same command, after the relay."""
        monitor, tm, clock, _loop = rig
        _relay(monitor, clock, frozenset({RX}))
        clock.t = 1000.5
        _relay(monitor, clock, None)
        assert not await _tap(monitor, tm, clock, 0.8)

    def test_a_hold_ear_answers_as_its_receiver(self, rig):  # noqa: F811
        from custom_components.hair.signal_monitor import normalize

        from .test_echo_ticket_lifetime import _capture as capture

        monitor, _tm, clock, _loop = rig
        _relay(monitor, clock, frozenset({RX}))
        clock.t = 1000.4
        n = normalize(capture())
        ear = "infrared.athom_hold_rx"
        assert monitor._echo_recognized(n, ear, main=RX) is False
        assert monitor._echo_recognized(n, ear, main=RX2) is True
        assert monitor._echo_recognized(n, RX) is False

    def test_outside_a_relay_nothing_is_marked(self):
        assert current_no_claim_on() is None
        with relaying_with_echoes_heard(frozenset({RX})):
            assert current_no_claim_on() == frozenset({RX})
        assert current_no_claim_on() is None

    @pytest.mark.asyncio
    async def test_another_task_never_sees_the_mark(self):
        seen = []

        async def elsewhere():
            seen.append(current_no_claim_on())

        task = asyncio.ensure_future(elsewhere())
        with relaying_with_echoes_heard(frozenset({RX})):
            await asyncio.sleep(0)
            await task
        assert seen == [None]

    def test_may_claim(self):
        assert may_claim(None, RX)
        assert not may_claim(ALL_RECEIVERS, RX)
        assert not may_claim(ALL_RECEIVERS, None)
        assert not may_claim(frozenset({RX}), RX)
        assert may_claim(frozenset({RX}), RX2)
        assert may_claim(frozenset({RX}), None)


class TestARadioTicket:
    @pytest.mark.asyncio
    async def test_carries_it_and_a_hearing_is_a_press(
        self, fake_hass, keyfob, captures  # noqa: F811
    ):
        from . import test_rf_send as rf

        monitor, store = rf._monitor(fake_hass)
        fake_hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        row = rf._radio_command(keyfob.frame)
        with relaying_with_echoes_heard(frozenset({rf.ATHOM_RX})):
            monitor.record_send_rf(row, rf._plan(row, rf.ATHOM_TX), "Pinned send: Plug / On")
        ticket = monitor._echo_expectations[-1]
        assert ticket["no_claim_on"] == frozenset({rf.ATHOM_RX})
        ticket["armed_at"] = 0.0
        ticket["expires"] = float("inf")
        ticket["guard_until"] = float("inf")
        await rf.TestEcho()._hear(fake_hass, monitor, [rf._signed(captures[0]["pulses"])])
        assert len(store.get_all_devices()) == 1


# ---------------------------------------------------------------------------
# The trigger manager
# ---------------------------------------------------------------------------


class _MarkManager(_Manager):
    """Records the mark each send was made under."""

    def __init__(self):
        super().__init__()
        self.marks: list = []

    async def async_send_command(self, device_id, command_id, heard_future=None,
                                 pinned=False):
        self.marks.append(current_no_claim_on())
        await super().async_send_command(device_id, command_id, heard_future, pinned)

    async def async_follow_command(self, device_id, command_id):
        self.marks.append(current_no_claim_on())
        await super().async_follow_command(device_id, command_id)


def _manager(fake_hass, *, ignore: bool, scope: list[str], mode: str = "send"):
    from custom_components.hair.storage import HAIRStore
    from custom_components.hair.trigger_manager import TriggerManager

    store = HAIRStore(fake_hass)
    store.add_device(_flat_device({"power_toggle": "Power"}))
    remote = TriggerRemote(id="rem1", name="Handset", pinned_device_ids=["dev1"],
                           receiver_scope=scope)
    remote.set_pin_mode("dev1", mode)
    remote.set_ignore_echoes("dev1", ignore)
    store.add_trigger_remote(remote)
    manager = _MarkManager()
    hass = _TaskHass()
    hass.bus = fake_hass.bus
    return TriggerManager(hass, store, manager), manager


class TestTheTriggerManager:
    @pytest.mark.asyncio
    async def test_an_unchecked_pin_sends_marked_with_its_scope(self, fake_hass):
        tm, manager = _manager(fake_hass, ignore=False, scope=[RX])
        await tm._send_bound_command("dev1", "cmd1", "rem1")
        assert manager.marks == [frozenset({RX})]
        assert current_no_claim_on() is None

    @pytest.mark.asyncio
    async def test_no_scope_marks_every_receiver(self, fake_hass):
        tm, manager = _manager(fake_hass, ignore=False, scope=[])
        await tm._send_bound_command("dev1", "cmd1", "rem1")
        assert manager.marks == [ALL_RECEIVERS]

    @pytest.mark.asyncio
    async def test_a_checked_pin_sends_unmarked(self, fake_hass):
        tm, manager = _manager(fake_hass, ignore=True, scope=[RX])
        await tm._send_bound_command("dev1", "cmd1", "rem1")
        assert manager.marks == [None]

    @pytest.mark.asyncio
    async def test_without_a_remote_nothing_is_marked(self, fake_hass):
        tm, manager = _manager(fake_hass, ignore=False, scope=[RX])
        await tm._send_bound_command("dev1", "cmd1")
        assert manager.marks == [None]

    def test_the_breaker_reads_the_pin(self, fake_hass):
        from custom_components.hair.pin_retransmit import FOLLOW_TARGET_PREFIX

        tm, _ = _manager(fake_hass, ignore=False, scope=[RX])
        assert tm._pin_hears_echoes(("rem1", "dev1", "cmd1")) is True
        assert tm._pin_hears_echoes(("rem1", "dev1", FOLLOW_TARGET_PREFIX + "cmd1")) is False
        assert tm._pin_hears_echoes(("gone", "dev1", "cmd1")) is False
        tm, _ = _manager(fake_hass, ignore=True, scope=[RX])
        assert tm._pin_hears_echoes(("rem1", "dev1", "cmd1")) is False

    def test_the_dispatcher_reads_the_devices_air(self, fake_hass):
        """An emitter can ack before a bundled burst has played: the
        probe counts from the device's own air end."""
        tm, manager = _manager(fake_hass, ignore=False, scope=[RX])
        manager.air_left_s = lambda device_id: 1.25 if device_id == "dev1" else 0.0
        assert tm._pin_air_left(("rem1", "dev1", "cmd1")) == 1.25
        assert tm._pin_air_left(("rem1", "other", "cmd1")) == 0.0
        assert tm._retransmit._air_left_s(("rem1", "dev1", "cmd1")) == 1.25
        del manager.air_left_s
        assert tm._pin_air_left(("rem1", "dev1", "cmd1")) == 0.0

    @pytest.mark.asyncio
    async def test_the_dispatcher_hands_over_the_remote(self, fake_hass):
        tm, manager = _manager(fake_hass, ignore=False, scope=[RX])
        assert tm._retransmit.dispatch(("rem1", "dev1", "cmd1"))
        await tm._hass.drain()
        assert manager.sent == [("dev1", "cmd1")]
        assert manager.marks == [frozenset({RX})]


# ---------------------------------------------------------------------------
# The breaker
# ---------------------------------------------------------------------------

T = ("rem1", "dev1", "cmd1")


class _Clock:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    c = _Clock()
    with patch("custom_components.hair.pin_retransmit.monotonic", c):
        yield c


class _Sim:
    """The dispatcher on a fake clock with sends that take ``send_s``.

    ``hand`` is the times a person makes the trigger fire. ``echo_s``,
    when set, is a loop: each send's finish makes the trigger fire again
    that long after (several delays: several echoes a send). ``air_s``
    is what the emitter still plays after it acks, as a bundled burst
    does; like the transmit gate, a send waits for the previous one's
    air before it starts."""

    def __init__(self, clock, *, send_s, heard=True, echo_s=None, air_s=0.0,
                 tell_air=True):
        self.clock = clock
        self.send_s = send_s
        self.air_s = air_s
        self.air_end = 0.0
        # One delay, or several: a loop that fires more than once a send.
        self.echo_s = [echo_s] if isinstance(echo_s, float | int) else echo_s
        self.sent: list[float] = []
        self.events: list[tuple[float, int, str, object]] = []
        self._seq = 0
        self.hass = _TaskHass()
        self.d = RetransmitDispatcher(
            self.hass, self._send, echoes_heard=lambda t: heard,
            air_left=(lambda t: self.air_end - self.clock.t) if tell_air else None,
        )

    async def _send(self, device_id, command_id, remote_id):
        future = asyncio.get_running_loop().create_future()
        self.sent.append(self.clock.t)
        start = max(self.clock.t, self.air_end)
        self._at(start + self.send_s, "finish", future)
        await future

    def _at(self, t, kind, payload=None):
        self._seq += 1
        self.events.append((t, self._seq, kind, payload))

    async def _settle(self):
        for _ in range(6):
            await asyncio.sleep(0)

    async def run(self, hand: list[float], until: float):
        for t in hand:
            self._at(5000.0 + t, "fire")
        while self.events:
            self.events.sort(key=lambda e: (e[0], e[1]))
            t, _, kind, payload = self.events.pop(0)
            if t > 5000.0 + until:
                break
            self.clock.t = t
            if kind == "fire":
                self.d.dispatch(T)
            else:
                self.air_end = t + self.air_s
                payload.set_result(None)
                for delay in self.echo_s or ():
                    self._at(t + delay, "fire")
            await self._settle()
        return len(self.sent)


def _every(step: float, until: float) -> list[float]:
    return [round(i * step, 6) for i in range(int(until / step) + 1)]


class TestTheBreaker:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("send_s", [0.05, 0.2, 0.4, 0.6])
    async def test_a_held_button_relays_through(self, clock, send_s):
        """Fires every 0.33 s, the trigger's dedup, for 25 s."""
        sim = _Sim(clock, send_s=send_s)
        hand = _every(0.33, 25.0)
        sent = await sim.run(hand, until=26.0)
        assert not sim.d.is_cooling_down(T)
        # A fire that lands mid-send waits behind it, so a slow send
        # relays the latest press each time it frees up; the probe costs
        # one or two presses once.
        expected = len(hand) if send_s < 0.33 else 25.0 / send_s
        assert sent >= expected * 0.9 - 2, (sent, expected)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("send_s", [0.05, 0.2])
    async def test_a_fast_sweep_sends_every_tap(self, clock, send_s):
        sim = _Sim(clock, send_s=send_s)
        hand = _every(0.4, 12.0)
        assert await sim.run(hand, until=13.0) == len(hand)
        assert not sim.d.is_cooling_down(T)

    @pytest.mark.asyncio
    async def test_slow_taps_send_every_tap(self, clock):
        sim = _Sim(clock, send_s=0.05)
        hand = _every(1.2, 20.0)
        assert await sim.run(hand, until=21.0) == len(hand)

    @pytest.mark.asyncio
    async def test_a_burst_that_ends_at_the_probe_loses_its_last_tap(self, clock):
        """The price, documented: the probe cannot tell this from a loop."""
        sim = _Sim(clock, send_s=0.05)
        hand = _every(0.4, 0.4 * PINNED_PROBE_AFTER)
        assert len(hand) == PINNED_PROBE_AFTER + 1
        assert await sim.run(hand, until=10.0) == PINNED_PROBE_AFTER

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("send_s", "echo_s"), [
        (0.05, 0.05), (0.2, 0.1), (0.3, 0.325), (0.6, 0.0), (0.05, 0.7),
        (0.3, PINNED_PROBE_S - 0.05),
    ])
    async def test_a_loop_stops_by_itself(self, clock, send_s, echo_s):
        """One press, then its own echoes, whatever the send and echo
        times, as long as the echo lands within the probe."""
        sim = _Sim(clock, send_s=send_s, echo_s=echo_s)
        sent = await sim.run([0.0], until=60.0)
        assert sent == PINNED_PROBE_AFTER
        assert not sim.d.is_cooling_down(T)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("frames", [2, 3, 5])
    async def test_a_spaced_burst_on_an_early_ack_stops_by_itself(self, clock, frames):
        """Send times N at 500 ms spacing on an emitter that acks at once:
        an echo per frame, the last ones after the ack (the re-check's
        G1, which ran 100 sends in 120 s)."""
        air = 0.5 * (frames - 1) + 0.1
        sim = _Sim(clock, send_s=0.05, air_s=air,
                   echo_s=[0.15 + 0.5 * i for i in range(frames)])
        sent = await sim.run([0.0], until=120.0)
        assert sent <= PINNED_PROBE_AFTER + 1
        assert not sim.d.is_cooling_down(T)

    @pytest.mark.asyncio
    async def test_a_hold_through_a_long_burst_relays_through(self, clock):
        sim = _Sim(clock, send_s=0.05, air_s=1.1)
        hand = _every(0.33, 25.0)
        sent = await sim.run(hand, until=26.0)
        assert not sim.d.is_cooling_down(T)
        # Each send holds the air 1.15 s, so the latest press goes out
        # as each frees up.
        assert sent >= 25.0 / 1.15 * 0.9 - 2

    @pytest.mark.asyncio
    async def test_a_loop_that_still_fires_after_the_margin_is_cut_in_a_minute(
        self, clock, caplog
    ):
        """An echo the probe cannot tell from a hand, at a rate under the
        backstop: the chain's own minute cuts it."""
        late = PINNED_PROBE_MARGIN_S + 0.3
        sim = _Sim(clock, send_s=1.0, echo_s=[0.1, late], tell_air=False)
        with caplog.at_level("WARNING"):
            await sim.run([0.0], until=PINNED_CHAIN_MAX_S + 10.0)
        assert sim.d.is_cooling_down(T)
        assert sim.sent[-1] - sim.sent[0] <= PINNED_CHAIN_MAX_S + 1.0
        assert len(sim.sent) < PINNED_LOOP_MAX_SENDS_ECHOES_HEARD
        assert any("without a break" in r.getMessage() for r in caplog.records)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("send_s", [0.05, 0.2])
    async def test_a_hold_runs_the_full_minute_and_is_called_a_hold(
        self, clock, caplog, send_s
    ):
        """A button held down, firing every 0.33 s (the trigger's dedup),
        for 75 s: it relays until the chain limit, is cut there and not
        before, and the warning says a held button, not a loop."""
        sim = _Sim(clock, send_s=send_s)
        with caplog.at_level("WARNING"):
            await sim.run(_every(0.33, 75.0), until=76.0)
        assert sim.d.is_cooling_down(T)
        relayed = sim.sent[-1] - sim.sent[0]
        assert PINNED_CHAIN_MAX_S - 1.0 <= relayed <= PINNED_CHAIN_MAX_S + 0.5
        assert len(sim.sent) >= PINNED_CHAIN_MAX_S / 0.33 * 0.95
        assert len(sim.sent) < PINNED_LOOP_MAX_SENDS_ECHOES_HEARD
        warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
        assert len(warnings) == 1
        assert "as a button held down does" in warnings[0]
        assert "loop" not in warnings[0]

    @pytest.mark.asyncio
    async def test_a_loop_that_fires_fast_is_cut_by_the_backstop(self, clock):
        sim = _Sim(clock, send_s=0.05, echo_s=[0.05, 0.6], tell_air=False)
        sent = await sim.run([0.0], until=60.0)
        assert sent == PINNED_LOOP_MAX_SENDS_ECHOES_HEARD
        assert sim.d.is_cooling_down(T)

    @pytest.mark.asyncio
    async def test_silent_probes_in_a_row_warn(self, clock, caplog):
        sim = _Sim(clock, send_s=0.1, echo_s=0.1)
        presses = [i * 10.0 for i in range(PINNED_SILENT_PROBES_WARN + 1)]
        with caplog.at_level("WARNING"):
            await sim.run(presses, until=presses[-1] + 5.0)
        warnings = [r for r in caplog.records if "loop stopped" in r.getMessage()]
        # The probe is judged silent at the next fire, so the press after
        # the last loop is the one that warns.
        assert len(warnings) == 1
        assert "Ignore echoes" in warnings[0].getMessage()
        assert len(sim.sent) == PINNED_PROBE_AFTER * len(presses)

    @pytest.mark.asyncio
    async def test_silent_probes_far_apart_never_warn(self, clock, caplog):
        sim = _Sim(clock, send_s=0.1, echo_s=0.1)
        gap = PINNED_SILENT_PROBES_DECAY_S + 60.0
        presses = [i * gap for i in range(PINNED_SILENT_PROBES_WARN + 1)]
        with caplog.at_level("WARNING"):
            await sim.run(presses, until=presses[-1] + 5.0)
        assert not [r for r in caplog.records if "loop stopped" in r.getMessage()]

    @pytest.mark.asyncio
    async def test_a_hand_during_a_probe_clears_the_count(self, clock, caplog):
        sim = _Sim(clock, send_s=0.1, echo_s=0.1)
        presses = [0.0, 10.0]
        later = [40.0, 50.0, 60.0]
        with caplog.at_level("WARNING"):
            await sim.run(presses, until=15.0)
            # Between the loops, a person holds the button: no echo.
            sim.echo_s = None
            await sim.run([20.0 + x for x in _every(0.33, 5.0)], until=30.0)
            sim.echo_s = [0.1]
            await sim.run(later, until=65.0)
        assert not [r for r in caplog.records if "loop stopped" in r.getMessage()]

    @pytest.mark.asyncio
    async def test_a_hand_proves_only_its_own_chain(self, clock):
        """A hold, then later a press that loops: the loop is still
        stopped, after its own count."""
        sim = _Sim(clock, send_s=0.1)
        hold = _every(0.33, 5.0)
        await sim.run(hold, until=6.0)
        before = len(sim.sent)
        sim.echo_s = [0.1]
        await sim.run([10.0], until=40.0)
        assert len(sim.sent) - before == PINNED_PROBE_AFTER

    @pytest.mark.asyncio
    async def test_a_checked_pin_is_as_before(self, clock):
        sim = _Sim(clock, send_s=0.05, heard=False)
        sent = await sim.run(_every(0.4, 15.0), until=16.0)
        assert sent == PINNED_LOOP_MAX_SENDS
        assert sim.d.is_cooling_down(T)

    @pytest.mark.asyncio
    async def test_the_sender_gets_the_remote(self, clock):
        hass = _TaskHass()
        calls = []

        async def send(device_id, command_id, remote_id):
            calls.append((device_id, command_id, remote_id))

        d = RetransmitDispatcher(hass, send)
        d.dispatch(T)
        await hass.drain()
        assert calls == [("dev1", "cmd1", "rem1")]

    @pytest.mark.asyncio
    async def test_a_pin_it_cannot_read_keeps_the_old_breaker(self, clock):
        def boom(target):
            raise RuntimeError("store gone")

        hass, sender = _TaskHass(), _Sender()
        sender.gate.set()
        d = RetransmitDispatcher(hass, sender, echoes_heard=boom)
        sent = 0
        for _ in range(PINNED_LOOP_MAX_SENDS + 3):
            sent += d.dispatch(T)
            await hass.drain()
            clock.t += 0.1
        assert sent == PINNED_LOOP_MAX_SENDS

    def test_the_numbers_hang_together(self):
        assert PINNED_PROBE_AFTER >= 2
        assert PINNED_PROBE_S > 0
