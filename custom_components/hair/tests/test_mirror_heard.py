"""The Mirror's heard rows (1.7): known buttons, as the Sniffer counts them.

Two halves. The catalog row learns which receivers heard its latest
press (``last_heard_by``, stamped where ``hit_count`` is), and
``mirror_heard_rows`` picks the catalog rows an enabled trigger answers
to, with the trigger and the Remote it sits on. Nothing else is stored.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.hair import signal_monitor as sm
from custom_components.hair.const import MIRROR_DEVICE_FP
from custom_components.hair.models import (
    IRTrigger,
    TriggerRemote,
    UnknownDevice,
    UnknownSignal,
)
from custom_components.hair.signal_monitor import SignalMonitor
from custom_components.hair.signal_store import SignalStore
from custom_components.hair.storage import HAIRStore
from custom_components.hair.websocket_api import mirror_heard_rows

FIXTURES = Path(__file__).parent / "fixtures" / "grouping"
OFFICE = "infrared.office_rx"
DEN = "infrared.den_rx"


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t


class _Received:
    def __init__(self, timings: list[int], modulation: int = 38000) -> None:
        self.timings = timings
        self.modulation = modulation


def _hass():
    hass = MagicMock()
    hass.loop = MagicMock()
    hass.loop.call_later = MagicMock(return_value=MagicMock())
    hass.async_create_task = MagicMock(side_effect=lambda coro: coro)
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
    hass.bus = MagicMock()
    hass.bus.async_listen = MagicMock(return_value=MagicMock())
    hass.bus.async_fire = MagicMock()
    hass.services = MagicMock()
    hass.services.async_call = AsyncMock()
    hass.states = MagicMock()
    hass.states.get = MagicMock(return_value=MagicMock())
    return hass


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(sm.time, "monotonic", c.monotonic)
    return c


@pytest.fixture
def candle() -> dict:
    return json.loads((FIXTURES / "candle-on-air.json").read_text())


@pytest.fixture
def rig():
    hass = _hass()
    store = SignalStore(hass)
    store._loaded = True
    store.async_save = AsyncMock()
    hair = MagicMock()
    hair.get_all_devices = MagicMock(return_value=[])
    hair.get_device = MagicMock(return_value=None)
    hair.async_save = AsyncMock()
    hair.match_command = MagicMock(return_value=None)
    monitor = SignalMonitor(hass, store, hair)
    # Timing guards have their own tests; here they would eat presses.
    monitor._check_rate_limit = lambda *_a, **_k: True
    monitor._check_repeat = lambda *_a, **_k: True
    return hass, store, monitor


async def _press(hass, monitor, sig: dict, receiver: str | None) -> None:
    monitor._on_received_signal(
        _Received(list(sig["raw_timings"]), sig.get("frequency") or 38000),
        receiver,
    )
    if hass.async_create_task.called:
        coro = hass.async_create_task.call_args[0][0]
        if hasattr(coro, "__await__"):
            await coro
        hass.async_create_task.reset_mock()


def _only_row(store) -> UnknownSignal:
    rows = [s for d in store.get_all_devices() for s in d.signals]
    assert len(rows) == 1
    return rows[0]


class TestLastHeardBy:
    async def test_one_press_heard_by_two_receivers_lists_both(self, rig, clock, candle):
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.2
        await _press(hass, monitor, candle, DEN)
        assert _only_row(store).last_heard_by == [OFFICE, DEN]

    async def test_the_same_receiver_twice_in_one_press_is_listed_once(self, rig, clock, candle):
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.3
        await _press(hass, monitor, candle, OFFICE)
        assert _only_row(store).last_heard_by == [OFFICE]

    async def test_a_later_press_starts_the_list_over(self, rig, clock, candle):
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 0.2
        await _press(hass, monitor, candle, DEN)
        clock.t += 5.0
        await _press(hass, monitor, candle, DEN)
        row = _only_row(store)
        assert row.last_heard_by == [DEN]
        # Two presses: the den's copy of the first adds no hit
        # (hits count presses).
        assert row.hit_count == 2

    async def test_a_capture_naming_no_receiver_leaves_the_list(self, rig, clock, candle):
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        clock.t += 5.0
        await _press(hass, monitor, candle, None)
        assert _only_row(store).last_heard_by == [OFFICE]

    async def test_a_hidden_remote_row_is_stamped_as_it_counts(self, rig, clock, candle):
        hass, store, monitor = rig
        await _press(hass, monitor, candle, OFFICE)
        device = store.get_all_devices()[0]
        device.dismissed = True
        clock.t += 5.0
        await _press(hass, monitor, candle, DEN)
        row = _only_row(store)
        assert row.hit_count == 2
        assert row.last_heard_by == [DEN]

    def test_the_field_round_trips_and_is_not_written_while_unset(self):
        row = UnknownSignal(fingerprint="SL", last_heard_by=[OFFICE, DEN])
        assert UnknownSignal.from_dict(row.to_dict()).last_heard_by == [OFFICE, DEN]
        bare = UnknownSignal(fingerprint="SL")
        assert "last_heard_by" not in bare.to_dict()
        assert UnknownSignal.from_dict(bare.to_dict()).last_heard_by is None

    def test_a_stored_list_survives_as_a_known_key(self):
        data = UnknownSignal(fingerprint="SL").to_dict()
        data["last_heard_by"] = [OFFICE]
        row = UnknownSignal.from_dict(data)
        assert row.last_heard_by == [OFFICE]
        assert row.to_dict()["last_heard_by"] == [OFFICE]


def _catalog_row(fp: str, hits: int, **kw) -> UnknownSignal:
    return UnknownSignal(fingerprint=fp, hit_count=hits, **kw)


@pytest.fixture
def hair_store():
    store = HAIRStore(MagicMock())
    store._loaded = True
    return store


class TestHeardRows:
    def _trigger(self, store, fp: str, name: str, remote: str | None = None, **kw):
        trig = IRTrigger(name=name, signal_fingerprint=fp, trigger_remote_id=remote, **kw)
        store.add_trigger(trig)
        return trig

    def test_a_row_a_trigger_answers_to_is_heard_with_its_remote(self, hair_store):
        remote = TriggerRemote(name="TV Remote")
        hair_store.add_trigger_remote(remote)
        trig = self._trigger(hair_store, "SLSL", "Power", remote.id)
        row = _catalog_row("SLSL", 12, last_heard_by=[OFFICE])
        device = UnknownDevice(fingerprint="dev", label="Remote 3", signals=[row])
        out = mirror_heard_rows([device], hair_store)
        assert len(out) == 1
        h = out[0]
        assert h["device_id"] == device.id
        assert h["trigger_id"] == trig.id
        assert h["trigger_name"] == "Power"
        assert h["remote_id"] == remote.id
        assert h["remote_name"] == "TV Remote"
        assert h["signal"]["hit_count"] == 12
        assert h["signal"]["last_heard_by"] == [OFFICE]

    def test_the_drawer_is_named_as_the_user_named_it(self, hair_store):
        hair_store.set_trigger_drawer_name("Loose buttons")
        self._trigger(hair_store, "SLSL", "Doorbell")
        device = UnknownDevice(fingerprint="dev", signals=[_catalog_row("SLSL", 1)])
        h = mirror_heard_rows([device], hair_store)[0]
        assert h["remote_id"] is None
        assert h["remote_name"] == "Loose buttons"

    def test_rows_no_trigger_answers_to_are_not_heard_rows(self, hair_store):
        self._trigger(hair_store, "SLSL", "Power")
        device = UnknownDevice(
            fingerprint="dev",
            signals=[_catalog_row("SLSL", 3), _catalog_row("LLLL", 40)],
        )
        out = mirror_heard_rows([device], hair_store)
        assert [h["signal"]["fingerprint"] for h in out] == ["SLSL"]

    def test_a_disabled_trigger_makes_no_heard_row(self, hair_store):
        self._trigger(hair_store, "SLSL", "Power", enabled=False)
        device = UnknownDevice(fingerprint="dev", signals=[_catalog_row("SLSL", 3)])
        assert mirror_heard_rows([device], hair_store) == []

    def test_a_row_never_heard_is_left_out(self, hair_store):
        self._trigger(hair_store, "SLSL", "Power")
        device = UnknownDevice(fingerprint="dev", signals=[_catalog_row("SLSL", 0)])
        assert mirror_heard_rows([device], hair_store) == []

    def test_the_mirrors_own_rows_are_sends_not_heard_rows(self, hair_store):
        self._trigger(hair_store, "SLSL", "Power")
        mirror = UnknownDevice(
            fingerprint=MIRROR_DEVICE_FP, source="echo",
            signals=[_catalog_row("SLSL", 9, source="echo")],
        )
        assert mirror_heard_rows([mirror], hair_store) == []

    def test_two_triggers_on_one_code_make_one_row(self, hair_store):
        a = self._trigger(hair_store, "SLSL", "Power")
        b = self._trigger(hair_store, "SLSL", "Power again")
        device = UnknownDevice(fingerprint="dev", signals=[_catalog_row("SLSL", 2)])
        out = mirror_heard_rows([device], hair_store)
        assert len(out) == 1
        assert set(out[0]["trigger_ids"]) == {a.id, b.id}


class TestTheWebsocketCommand:
    def test_registered_and_admin_only(self):
        from custom_components.hair import websocket_api as ws

        src = Path(ws.__file__).read_text(encoding="utf-8")
        assert "async_register_command(hass, ws_mirror_heard)" in src
        block = src[src.index('f"{WS_PREFIX}/mirror/heard"') - 200:]
        assert "@websocket_api.require_admin" in block[:200]

    def test_it_asks_for_what_the_sniffer_shows(self):
        """Hidden remotes are left out the way the Sniffer leaves them."""
        from custom_components.hair import websocket_api as ws

        src = Path(ws.__file__).read_text(encoding="utf-8")
        body = src[src.index("async def ws_mirror_heard"):]
        body = body[: body.index("\n\n\n")]
        assert "get_unknown_devices(include_dismissed=False, min_hits=0)" in body
