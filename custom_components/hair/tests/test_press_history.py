"""A heard button's recent presses, read from Home Assistant's history.

The Mirror's caret opens them (press_history.py). Each trigger's Button
entity fires Pressed, Held and Released with ``duration_s``; Home
Assistant's recorder keeps that history, so HAIR stores nothing. The
rows are built the way the Button entity's state is: the event's type
and the data ``trigger_manager._button_data`` gives it. Names, times and
receivers are made up.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import press_history as ph
from custom_components.hair.const import (
    BUTTON_EVENT_HELD,
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    BUTTON_EVENT_TYPES,
)
from custom_components.hair.models import IRTrigger
from custom_components.hair.storage import HAIRStore
from custom_components.hair.trigger_manager import TriggerManager

T0 = datetime(2026, 12, 13, 19, 42, 7, tzinfo=UTC)
RX = "infrared.bench_main"
BUTTON = "event.bench_volume_up_button"


def _at(seconds_before: float) -> str:
    return (T0 - timedelta(seconds=seconds_before)).isoformat()


def _button_state(kind: str, **info) -> dict:
    """The Button entity's state attributes for one event: Home
    Assistant's event attributes plus the data HAIR fires it with."""
    hass = MagicMock()
    store = HAIRStore(hass)
    store._loaded = True
    trigger = IRTrigger(name="Volume up", protocol="pronto", code="0000 0001")
    store.add_trigger(trigger)
    manager = TriggerManager(hass, store)
    manager.resolve_receiver_area = lambda rid: ("office", "Office")
    data = manager._button_data(trigger, kind, {"receiver": RX, **info})
    return {
        "event_types": list(BUTTON_EVENT_TYPES),
        "event_type": kind,
        **data,
        "device_class": "button",
        "friendly_name": "Office TV Volume up - Button",
    }


def _ev(seconds_before: float, kind: str, **info):
    return _at(seconds_before), _button_state(kind, **info)


class TestFold:
    def test_a_held_press_is_one_line_with_its_length_from_its_start(self):
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_RELEASED, duration_s=6.8),
            _ev(6.3, BUTTON_EVENT_HELD),
        ])
        assert presses == [{
            "at": _at(6.8), "held": True, "duration_s": 6.8,
            "receiver": RX, "held_now": False,
        }]

    def test_presses_newest_first_taps_and_holds(self):
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_RELEASED, duration_s=2.5),
            _ev(2.0, BUTTON_EVENT_HELD),
            _ev(12, BUTTON_EVENT_PRESSED, duration_s=0.1),
            _ev(15, BUTTON_EVENT_PRESSED),
        ])
        assert [(p["held"], p["duration_s"]) for p in presses] == [
            (True, 2.5), (False, 0.1), (False, None),
        ]
        assert presses[1]["at"] == _at(12.1)

    def test_a_button_held_right_now(self):
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_HELD),
            _ev(30, BUTTON_EVENT_PRESSED),
        ], now=T0 + timedelta(seconds=2))
        assert presses[0] == {
            "at": _at(0), "held": True, "duration_s": None,
            "receiver": RX, "held_now": True,
        }
        assert presses[1]["held"] is False

    def test_a_held_whose_release_was_lost_is_held_not_now(self):
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_PRESSED),
            _ev(60, BUTTON_EVENT_HELD),  # Home Assistant restarted mid-hold
        ])
        assert presses[1]["held"] is True and presses[1]["held_now"] is False

    def test_a_held_left_by_a_restart_mid_hold_is_not_held_now(self):
        # Home Assistant restored a Held with no Released: older than its
        # own hold timeout, so the button is not held now.
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_HELD),
        ], now=T0 + timedelta(minutes=5))
        assert presses[0]["held"] is True and presses[0]["held_now"] is False

    def test_the_receiver_is_the_one_the_event_names(self):
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_RELEASED, duration_s=2.5),
            _ev(2.0, BUTTON_EVENT_HELD),
            _ev(12, BUTTON_EVENT_PRESSED, duration_s=0.1),
        ])
        assert [p["receiver"] for p in presses] == [RX, RX]

    def test_rows_a_restart_wrote_again_are_one_press(self):
        # The entity restores its last event after each restart or reload,
        # and the recorder writes it as a new row: the same state (the
        # event's time) again, newer than the presses before the restart.
        pressed = _ev(100, BUTTON_EVENT_PRESSED, duration_s=0.1)
        released = _ev(300, BUTTON_EVENT_RELEASED, duration_s=2.5)
        held = _ev(302, BUTTON_EVENT_HELD)
        rows = [
            pressed, pressed, pressed,  # two restarts after the tap
            pressed,
            released,  # a restart after the hold
            released, held,
            _ev(500, BUTTON_EVENT_PRESSED, duration_s=0.1),
        ]
        presses = ph.fold_presses(rows)
        assert [(p["held"], p["duration_s"]) for p in presses] == [
            (False, 0.1), (True, 2.5), (False, 0.1),
        ]

    def test_rows_are_read_in_the_events_order(self):
        # A restored row is written later than it happened.
        rows = [
            _ev(300, BUTTON_EVENT_RELEASED, duration_s=2.5),
            _ev(100, BUTTON_EVENT_PRESSED),
            _ev(302, BUTTON_EVENT_HELD),
        ]
        presses = ph.fold_presses(rows)
        assert [p["held"] for p in presses] == [False, True]
        assert presses[1]["duration_s"] == 2.5

    def test_states_that_are_not_presses_are_skipped(self):
        presses = ph.fold_presses([
            ("unavailable", {}),
            ("unknown", {"event_type": None}),
            (_at(5), {}),
            _ev(10, BUTTON_EVENT_PRESSED),
        ])
        assert len(presses) == 1

    def test_the_cap(self):
        many = [_ev(i * 10, BUTTON_EVENT_PRESSED) for i in range(80)]
        assert len(ph.fold_presses(many)) == ph.PRESS_HISTORY_MAX
        assert ph.PRESS_HISTORY_MAX == 50

    def test_a_strange_duration_is_no_duration(self):
        presses = ph.fold_presses([
            _ev(0, BUTTON_EVENT_RELEASED, duration_s="long"),
            _ev(1, BUTTON_EVENT_PRESSED, duration_s=True),
        ])
        assert presses[0]["duration_s"] is None and presses[1]["duration_s"] is None


def _recorder(states):
    """Home Assistant's recorder as the door uses it."""
    calls: list[tuple] = []

    def changes(hass, start, end, entity_id, no_attributes, descending, limit, include):
        calls.append((start, end, entity_id, no_attributes, descending, limit, include))
        return {entity_id: [SimpleNamespace(state=w, attributes=a) for w, a in states]}

    class _Instance:
        async def async_add_executor_job(self, fn, *args):
            return fn(*args)

    module = ModuleType("homeassistant.components.recorder")
    module.get_instance = lambda hass: _Instance()
    module.history = SimpleNamespace(state_changes_during_period=changes)
    return module, calls


def _hass_with(components):
    return SimpleNamespace(config=SimpleNamespace(components=set(components)))


class TestTheDoor:
    @pytest.mark.asyncio
    async def test_read_newest_first_with_attributes_and_a_cap(self):
        module, calls = _recorder([
            _ev(0, BUTTON_EVENT_RELEASED, duration_s=6.8),
            _ev(6.3, BUTTON_EVENT_HELD),
            _ev(20, BUTTON_EVENT_PRESSED),
        ])
        with (
            patch.dict(sys.modules, {"homeassistant.components.recorder": module}),
            patch.object(ph, "button_entity_id", return_value=BUTTON),
        ):
            result = await ph.recent_presses(_hass_with({"recorder"}), "t1")
        assert result["available"] is True and result["entity_id"] == BUTTON
        assert [p["held"] for p in result["presses"]] == [True, False]
        start, end, entity_id, no_attributes, descending, limit, include = calls[0]
        assert entity_id == BUTTON and end is None
        assert (no_attributes, descending, include) == (False, True, False)
        assert limit == ph.PRESS_HISTORY_ROWS == ph.PRESS_HISTORY_MAX * 3
        assert datetime.now(UTC) - start >= timedelta(days=ph.PRESS_HISTORY_DAYS - 1)

    @pytest.mark.asyncio
    async def test_no_recorder_or_no_button_says_so(self):
        module, calls = _recorder([_ev(0, BUTTON_EVENT_PRESSED)])
        with (
            patch.dict(sys.modules, {"homeassistant.components.recorder": module}),
            patch.object(ph, "button_entity_id", return_value=BUTTON),
        ):
            # The recorder's code is there, but it is not loaded.
            result = await ph.recent_presses(_hass_with(set()), "t1")
        assert result == {"available": False, "entity_id": BUTTON, "presses": []}
        assert calls == []
        with patch.object(ph, "button_entity_id", return_value=None):
            result = await ph.recent_presses(_hass_with({"recorder"}), "t1")
        assert result["available"] is False and result["presses"] == []

    def test_the_button_entity_is_found_by_its_unique_id(self):
        from custom_components.hair.entity_factory import trigger_button_unique_id

        registry = MagicMock()
        registry.async_get_entity_id = MagicMock(return_value=BUTTON)
        with patch("homeassistant.helpers.entity_registry.async_get", return_value=registry):
            assert ph.button_entity_id(MagicMock(), "t1") == BUTTON
        registry.async_get_entity_id.assert_called_once_with(
            "event", "hair", trigger_button_unique_id("t1")
        )

    def test_the_door_is_registered_and_admin_only(self):
        from custom_components.hair import websocket_api as ws

        src = Path(ws.__file__).read_text(encoding="utf-8")
        assert "async_register_command(hass, ws_mirror_presses)" in src
        block = src[src.index('f"{WS_PREFIX}/mirror/presses"') - 200:]
        assert "@websocket_api.require_admin" in block[:200]

    def test_the_recorder_is_an_after_dependency(self):
        # hassfest wants every component HAIR imports in the manifest. An
        # after dependency, so HAIR still loads where the recorder is off.
        manifest = json.loads(
            (Path(ph.__file__).parent / "manifest.json").read_text(encoding="utf-8")
        )
        assert "recorder" in manifest["after_dependencies"]
        assert "recorder" not in manifest["dependencies"]

    @pytest.mark.asyncio
    async def test_the_websocket_door(self):
        from custom_components.hair.websocket_api import ws_mirror_presses

        conn = MagicMock()
        answer = {"available": True, "entity_id": BUTTON, "presses": []}

        async def fake(hass, trigger_id):
            assert trigger_id == "t1"
            return answer

        with patch.object(ph, "recent_presses", fake):
            await ws_mirror_presses(MagicMock(), conn, {"id": 1, "trigger_id": "t1"})
        conn.send_result.assert_called_once_with(1, answer)

        async def broken(hass, trigger_id):
            raise RuntimeError("recorder busy")

        conn = MagicMock()
        with patch.object(ph, "recent_presses", broken):
            await ws_mirror_presses(MagicMock(), conn, {"id": 2, "trigger_id": "t1"})
        assert conn.send_error.call_args.args[1] == "presses_failed"

    @pytest.mark.asyncio
    async def test_the_trigger_list_carries_each_button_entity(self, fake_hass):
        from custom_components.hair.models import IRTrigger
        from custom_components.hair.websocket_api import ws_get_triggers

        from .test_websocket_api import _make_connection, _wire_triggers

        store = _wire_triggers(fake_hass)
        store.get_all_triggers_ordered = MagicMock(
            return_value=[IRTrigger(id="t1", name="Volume Up", protocol="NEC", code="0x1")]
        )
        conn = _make_connection()
        with patch.object(ph, "button_entity_id", return_value=BUTTON):
            await ws_get_triggers(fake_hass, conn, {"id": 1, "type": "hair/triggers"})
        rows = conn.send_result.call_args[0][1]
        assert rows[0]["button_entity_id"] == BUTTON
