"""Held buttons, phase 1: the Button entity, the Signal entity, and how
captures reach them.

- The Button entity: "{name} - Button", device class button, the three
  standard types shown as Pressed, Held and Released in every
  translation, a neutral unique id the orphan sweep keeps while its
  trigger lives, and the promised fields on each event.
- The Signal entity: renamed "{name} - Signal" by translation, its
  ir_command_received shown as "Heard", visible, its id and events
  unchanged. The orphan sweep removes a trigger row with a suffix HAIR
  no longer makes.
- TriggerManager feeds the hold tracker before the fire window, so
  suppressed captures still continue a press; min hits gates Pressed
  only; NEC dittos continue the press their receiver last matched.
- THE SAFETY PROPERTY: the same captures give the same fires, hits and
  events on the Signal entity whether or not hold timing is passed.
- The signal monitor's helpers read a capture's timing and never raise;
  a ditto after an echo continues nothing.
- A radio burst says whether the hold cap cut it.

Timings are hand-written; no real remote's code is used.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.hair.const import (
    BUTTON_EVENT_HELD,
    BUTTON_EVENT_PRESSED,
    BUTTON_EVENT_RELEASED,
    BUTTON_EVENT_TYPES,
)
from custom_components.hair.entity_factory import (
    classify_unique_id,
    trigger_button_unique_id,
    trigger_unique_id,
)
from custom_components.hair.event import (
    EVENT_TYPE,
    HAIRTriggerButtonEntity,
    HAIRTriggerEventEntity,
)
from custom_components.hair.hold_tracker import HoldTracker, Sample
from custom_components.hair.models import IRTrigger, TriggerRemote
from custom_components.hair.storage import HAIRStore
from custom_components.hair.trigger_manager import TriggerManager

from .test_hold_tracker import _Clock

COMPONENT = Path(__file__).parent.parent
TRANSLATIONS = sorted((COMPONENT / "translations").glob("*.json"))
FIELDS = {
    "trigger_id", "button", "remote_id", "remote_name",
    "receiver_entity_id", "receiver_area_id", "receiver_area_name",
}


# --- the entities -----------------------------------------------------------

def _trigger(name="Volume up", **kw) -> IRTrigger:
    return IRTrigger(name=name, signal_fingerprint="fp1", protocol="pronto",
                     code="0000 0001", **kw)


class TestTheButtonEntity:
    def test_it_is_a_button_with_the_three_standard_types(self):
        entity = HAIRTriggerButtonEntity(_trigger())
        assert str(entity._attr_device_class) == "button"
        assert entity._attr_event_types == [
            "single_press", "long_press_start", "long_press_end",
        ]
        assert tuple(entity._attr_event_types) == BUTTON_EVENT_TYPES

    def test_its_name_comes_from_the_translation_with_the_trigger_name(self):
        entity = HAIRTriggerButtonEntity(_trigger("Volume up"))
        assert entity._attr_translation_key == "button"
        assert entity._attr_translation_placeholders == {"name": "Volume up"}
        assert not hasattr(entity, "_attr_name") or entity._attr_name is None

    def test_its_unique_id_is_the_triggers_plus_button(self):
        t = _trigger()
        entity = HAIRTriggerButtonEntity(t)
        assert entity._attr_unique_id == f"hair_trigger_{t.id}_button"
        assert entity._attr_unique_id == trigger_button_unique_id(t.id)

    def test_it_is_visible(self):
        entity = HAIRTriggerButtonEntity(_trigger())
        assert getattr(entity, "_attr_entity_registry_visible_default", True) is True

    def test_it_lives_on_the_triggers_device(self):
        t = _trigger()
        button = HAIRTriggerButtonEntity(t, "rem1", "Office TV")
        signal = HAIRTriggerEventEntity(t, "rem1", "Office TV")
        assert button.device_info == signal.device_info

    def test_fire_refuses_before_its_add_and_for_an_unknown_type(self):
        entity = HAIRTriggerButtonEntity(_trigger())
        assert entity.fire(BUTTON_EVENT_PRESSED) is False
        entity.hass = MagicMock()
        entity.entity_id = "event.office_tv_volume_up_button"
        entity.async_write_ha_state = MagicMock()
        assert entity.fire("ir_command_received") is False
        assert entity.fire(BUTTON_EVENT_HELD, {"button": "Volume up"}) is True
        assert entity._last_event_type == BUTTON_EVENT_HELD
        assert entity._last_event_attributes == {
            "button": "Volume up", "trigger_id": entity.trigger.id,
        }
        entity.async_write_ha_state.assert_called_once()

    def test_a_rename_renames_it(self):
        t = _trigger("Volume up")
        entity = HAIRTriggerButtonEntity(t)
        entity.hass = MagicMock()
        entity.entity_id = "event.x"
        entity.async_write_ha_state = MagicMock()
        t.name = "Louder"
        entity.update_trigger(t)
        assert entity._attr_translation_placeholders == {"name": "Louder"}
        entity.async_write_ha_state.assert_called_once()


class TestTheSignalEntity:
    def test_its_id_and_events_are_unchanged(self):
        t = _trigger()
        signal = HAIRTriggerEventEntity(t)
        assert signal._attr_unique_id == f"hair_trigger_{t.id}"
        assert signal._attr_event_types == [EVENT_TYPE]
        assert getattr(signal, "_attr_device_class", None) is None

    def test_it_is_named_signal_by_translation(self):
        signal = HAIRTriggerEventEntity(_trigger("Power"))
        assert signal._attr_translation_key == "signal"
        assert signal._attr_translation_placeholders == {"name": "Power"}
        assert not hasattr(signal, "_attr_name") or signal._attr_name is None

    def test_it_is_visible(self):
        signal = HAIRTriggerEventEntity(_trigger())
        assert getattr(signal, "_attr_entity_registry_visible_default", True) is True

    def test_a_rename_renames_it(self):
        t = _trigger("Power")
        signal = HAIRTriggerEventEntity(t)
        signal.async_write_ha_state = MagicMock()
        t.name = "On"
        signal.update_trigger(t)
        assert signal._attr_translation_placeholders == {"name": "On"}


class TestTheTranslations:
    @pytest.mark.parametrize("path", TRANSLATIONS, ids=lambda p: p.name)
    def test_every_translation_names_both_and_labels_the_three(self, path):
        events = json.loads(path.read_text(encoding="utf-8"))["entity"]["event"]
        for key in ("button", "signal"):
            name = events[key]["name"]
            assert name.startswith("{name} - ")
            assert name.count("{") == 1
            assert "\u2014" not in name
        labels = events["button"]["state_attributes"]["event_type"]["state"]
        assert set(labels) == set(BUTTON_EVENT_TYPES)
        assert all(label.strip() for label in labels.values())
        heard = events["signal"]["state_attributes"]["event_type"]["state"]
        assert set(heard) == {"ir_command_received"}
        assert heard["ir_command_received"].strip()
        assert "press" not in events

    def test_english_reads_pressed_held_released(self):
        en = json.loads((COMPONENT / "translations" / "en.json").read_text())
        events = en["entity"]["event"]
        assert events["button"]["name"] == "{name} - Button"
        assert events["signal"]["name"] == "{name} - Signal"
        assert events["signal"]["state_attributes"]["event_type"]["state"] == {
            "ir_command_received": "Heard",
        }
        assert events["button"]["state_attributes"]["event_type"]["state"] == {
            "single_press": "Pressed",
            "long_press_start": "Held",
            "long_press_end": "Released",
        }

    def test_thirteen_translations(self):
        assert len(TRANSLATIONS) == 13


class TestTheOrphanSweep:
    def test_a_button_row_belongs_to_its_trigger(self):
        t = _trigger()
        owner = classify_unique_id(trigger_button_unique_id(t.id))
        assert owner is not None
        assert owner.family == "trigger"
        assert owner.trigger_id == t.id

    def test_the_signal_row_still_reads_as_before(self):
        t = _trigger()
        owner = classify_unique_id(trigger_unique_id(t.id))
        assert owner.family == "trigger"
        assert owner.trigger_id == t.id


@pytest.fixture
def mock_hass():
    hass = MagicMock()
    hass.async_create_task = lambda coro, *a, **kw: coro.close()
    return hass


@pytest.fixture
def store(mock_hass):
    s = HAIRStore(mock_hass)
    s._loaded = True
    return s


class _TmClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t


def _manager(mock_hass, store, monkeypatch):
    """A TriggerManager on a fake clock, with its tracker on the same."""
    tm_clock = _TmClock()
    monkeypatch.setattr("custom_components.hair.trigger_manager.time", tm_clock)
    clock = _Clock()
    clock.t = tm_clock.t
    manager = TriggerManager(mock_hass, store)
    manager._holds = HoldTracker(
        emit=manager._emit_button, call_later=clock.call_later, now=clock.now
    )
    presses: list[tuple[str, str]] = []
    fires: list[str] = []
    manager.datas = []
    manager.register_button_callback(
        lambda tid, kind, data: (presses.append((tid, kind)), manager.datas.append(data))
    )
    manager.register_entity_callback(lambda tid, _data: fires.append(tid))
    return manager, clock, tm_clock, presses, fires


def _cap(manager, clock, tm_clock, start, length, idle=0.080, rid="infrared.rx"):
    at = start + length + idle
    clock.run_until(at)
    tm_clock.t = at
    return manager.on_signal_captured(
        "fp1", "pronto", "0000 0001", receiver_entity_id=rid,
        hold_sample=Sample(start=start, end=start + length, at=at),
    )


class TestFeeding:
    def test_suppressed_captures_still_continue_the_press(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        # A whole-frame repeater held for 2 s: frames every 108 ms.
        k = 0
        while 0.108 * k <= 2.0:
            _cap(manager, clock, tm, t0 + 0.108 * k, 0.060)
            k += 1
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]
        # The existing entity re-fired on its anchored ramp, as before.
        assert len(fires) > 1

    def test_min_hits_gates_pressed_on_the_nth_tap(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger(min_hits=3))
        t0 = tm.t
        for k in range(3):  # three taps a second apart
            _cap(manager, clock, tm, t0 + 1.0 * k, 0.068)
            clock.run_until(t0 + 1.0 * k + 0.9)
            tm.t = clock.t
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]
        assert len(fires) == 1  # the Signal entity agrees: the third tap

    def test_min_hits_never_gates_a_hold(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger(min_hits=3))
        t0 = tm.t
        for k in range(20):
            _cap(manager, clock, tm, t0 + 0.108 * k, 0.060)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]

    def test_without_hold_timing_the_tracker_sees_nothing(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        manager.on_signal_captured("fp1", "pronto", "0000 0001")
        clock.run_until(tm.t + 5)
        assert presses == []
        assert fires != []

    def test_a_disabled_trigger_reports_nothing(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger(enabled=False))
        _cap(manager, clock, tm, tm.t, 0.068)
        clock.run_until(tm.t + 5)
        assert presses == []

    def test_a_tracker_error_never_reaches_the_capture_path(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, _presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        manager._holds = MagicMock()
        manager._holds.observe.side_effect = RuntimeError("boom")
        assert _cap(manager, clock, tm, tm.t, 0.068) != []


class TestTheFields:
    def test_every_event_names_the_remote_the_button_and_the_room(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        remote = TriggerRemote(id="rem1", name="Office TV")
        store.add_trigger_remote(remote)
        store.add_trigger(_trigger("Volume up", trigger_remote_id="rem1"))
        monkeypatch.setattr(
            manager, "resolve_receiver_area",
            lambda rid: ("office", "Office") if rid == "infrared.rx" else (None, None),
        )
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.068)
        clock.run_until(t0 + 2)
        for k in range(20):
            _cap(manager, clock, tm, t0 + 3 + 0.108 * k, 0.060)
        clock.run_until(t0 + 10)
        kinds = [kind for _, kind in presses]
        assert kinds == [BUTTON_EVENT_PRESSED, BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]
        pressed, held, released = manager.datas
        for data in manager.datas:
            assert set(data) >= FIELDS
            assert data["button"] == "Volume up"
            assert data["remote_id"] == "rem1"
            assert data["remote_name"] == "Office TV"
            assert data["receiver_entity_id"] == "infrared.rx"
            assert data["receiver_area_id"] == "office"
            assert data["receiver_area_name"] == "Office"
        assert set(pressed) == FIELDS | {"duration_s"}
        assert set(held) == FIELDS
        assert set(released) == FIELDS | {"duration_s", "heard_live"}
        assert released["heard_live"] is True
        assert released["duration_s"] == pytest.approx(0.108 * 19 + 0.060, abs=0.06)

    def test_the_drawer_has_no_remote_id_and_its_own_name(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, _presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger("Doorbell"))
        _cap(manager, clock, tm, tm.t, 0.068)
        clock.run_until(tm.t + 2)
        (data,) = manager.datas
        assert data["remote_id"] is None
        assert data["remote_name"] == store.get_trigger_drawer_name()

    def test_two_receivers_name_the_first(self, mock_hass, store, monkeypatch):
        manager, clock, tm, _presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.068, rid="infrared.a")
        _cap(manager, clock, tm, t0, 0.068, idle=0.1, rid="infrared.b")
        clock.run_until(t0 + 2)
        (data,) = manager.datas
        assert data["receiver_entity_id"] == "infrared.a"


class TestMoreOfARadioPress:
    """A split radio press votes at its second copy; its later frames go
    to the hold tracker through ``on_more`` and nowhere else."""

    def _more(self, manager, clock, tm, start, end, rid="infrared.rx"):
        clock.run_until(end)
        tm.t = end
        manager.on_more(rid, Sample(start=start, end=end, at=end))

    def test_a_held_radio_key_is_held_then_released(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.100)  # the press, at its second copy
        for k in range(3, 40):
            self._more(manager, clock, tm, t0, t0 + 0.05 * k)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]
        assert len(fires) == 1

    def test_a_tap_stays_pressed(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.100)
        self._more(manager, clock, tm, t0, t0 + 0.15)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]

    def test_more_on_another_receiver_continues_nothing(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.100)
        for k in range(3, 40):
            self._more(manager, clock, tm, t0, t0 + 0.05 * k, rid="infrared.other")
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]


class TestDittos:
    def _ditto(self, manager, clock, tm, start, rid="infrared.rx"):
        at = start + 0.012 + 0.080
        clock.run_until(at)
        tm.t = at
        manager.on_ditto(rid, Sample(start=start, end=start + 0.012, at=at))

    def test_dittos_continue_the_press_their_receiver_matched(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.120)  # frame plus first ditto
        for k in range(2, 20):
            self._ditto(manager, clock, tm, t0 + 0.108 * k)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]
        assert len(fires) == 1  # dittos never reach the existing entity

    def test_a_ditto_on_another_receiver_continues_nothing(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.120)
        for k in range(2, 20):
            self._ditto(manager, clock, tm, t0 + 0.108 * k, rid="infrared.other")
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]

    def test_a_late_ditto_starts_nothing(self, mock_hass, store, monkeypatch):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.120)
        self._ditto(manager, clock, tm, t0 + 2.0)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]

    def test_another_buttons_capture_takes_the_receivers_dittos(
        self, mock_hass, store, monkeypatch
    ):
        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        _cap(manager, clock, tm, t0, 0.120)
        at = t0 + 0.3
        clock.run_until(at)
        tm.t = at
        manager.on_signal_captured(
            "other", "pronto", "0000 0002", receiver_entity_id="infrared.rx",
            hold_sample=Sample(start=at - 0.2, end=at - 0.08, at=at),
        )
        for k in range(3, 20):
            self._ditto(manager, clock, tm, t0 + 0.108 * k)
        clock.run_until(t0 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]


# --- the safety property ----------------------------------------------------

def _sequences():
    """Capture trains: (start, length, receiver) per capture."""
    tap = [(0.0, 0.068, "infrared.a")]
    double = [(0.0, 0.068, "infrared.a"), (0.250, 0.068, "infrared.a")]
    hold = [(0.108 * k, 0.060, "infrared.a") for k in range(20)]
    two = [x for k in range(12) for x in (
        (0.108 * k, 0.060, "infrared.a"), (0.108 * k + 0.02, 0.060, "infrared.b"),
    )]
    ac = [(0.430 * k, 0.330, "infrared.a") for k in range(3)]
    slow = [(1.0 * k, 0.068, "infrared.a") for k in range(4)]
    return [tap, double, hold, two, ac, slow]


@pytest.mark.parametrize("train", _sequences(), ids=["tap", "double", "hold", "two", "ac", "slow"])
@pytest.mark.parametrize("min_hits", [1, 2])
def test_the_existing_entity_fires_the_same_with_or_without_hold_timing(
    train, min_hits, mock_hass, monkeypatch
):
    """Merge condition: hold timing changes nothing that exists."""
    results = []
    for with_timing in (False, True):
        store = HAIRStore(mock_hass)
        store._loaded = True
        t = _trigger(min_hits=min_hits, id="t-safety")
        store.add_trigger(t)
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        bus = []
        mock_hass.bus.async_fire = lambda *a, _bus=bus, **kw: _bus.append(a[0])
        fired_lists = []
        t0 = tm.t
        for start, length, rid in sorted(train):
            at = t0 + start + length + 0.08
            clock.run_until(at)
            tm.t = at
            kw = {}
            if with_timing:
                kw["hold_sample"] = Sample(start=t0 + start, end=t0 + start + length, at=at)
            fired_lists.append(manager.on_signal_captured(
                "fp1", "pronto", "0000 0001", receiver_entity_id=rid, **kw
            ))
        clock.run_until(t0 + 60)
        results.append((fired_lists, list(fires), list(bus), t.fire_count))
        if not with_timing:
            assert presses == []
    assert results[0] == results[1]


# --- the signal monitor's helpers -------------------------------------------

class TestSignalMonitorHelpers:
    def _monitor(self):
        from custom_components.hair.signal_monitor import SignalMonitor

        monitor = SignalMonitor.__new__(SignalMonitor)
        monitor._ditto_anchor = {}
        monitor._trigger_manager = MagicMock()
        monitor._rf_bursts = {}
        return monitor

    def test_a_capture_gives_its_timing(self):
        monitor = self._monitor()
        parsed = SimpleNamespace(raw_timings=[9000, -4500, 560, -80_000])
        sample = monitor._hold_sample(parsed, SimpleNamespace(raw_timings=None), None)
        assert sample is not None
        assert sample.end == pytest.approx(sample.at - 0.080)

    def test_an_unreadable_capture_gives_nothing_and_never_raises(self):
        monitor = self._monitor()
        assert monitor._hold_sample(None, None, None) is None

    def test_a_burst_span_is_used_as_it_is(self):
        monitor = self._monitor()
        parsed = SimpleNamespace(hold_span=(1.0, 2.49, 1.5, 0.05), raw_timings=[1, -1])
        sample = monitor._hold_sample(parsed, None, None)
        assert (sample.start, sample.end, sample.next_within, sample.unit) == (
            1.0, 2.49, 1.5, 0.05,
        )

    def test_a_ditto_after_an_echo_continues_nothing(self):
        monitor = self._monitor()
        signal = SimpleNamespace(timings=[9000, -2250, 560, -80_000])
        monitor._hold_ditto(signal, "infrared.rx", "infrared.rx")
        monitor._trigger_manager.on_ditto.assert_not_called()

    def test_a_ditto_with_its_anchor_continues_its_press(self):
        monitor = self._monitor()
        monitor._ditto_anchor["infrared.rx"] = (None, 0.0, None)
        signal = SimpleNamespace(timings=[9000, -2250, 560, -80_000])
        monitor._hold_ditto(signal, "infrared.rx", "infrared.rx")
        monitor._trigger_manager.on_ditto.assert_called_once()


# --- a radio burst: its press at the second copy, then more of it -----------

class TestBurstSpan:
    """A split radio press votes at its second agreeing copy (rf_burst):
    the press carries its span so far, and every later frame tells the
    Button entities the press is still on the air (``on_more``), so a
    hold is heard while it lasts."""

    def _assembler(self, monkeypatch):
        from custom_components.hair import rf_burst

        monkeypatch.setattr(rf_burst, "vote", lambda frames: SimpleNamespace())
        monkeypatch.setattr(rf_burst, "_agreed", lambda frames: True)
        monkeypatch.setattr(
            "custom_components.hair.rf_tune.restamp", lambda signal, tuned: signal
        )
        clock = _Clock()
        seen, more = [], []
        assembler = rf_burst.BurstAssembler(
            on_burst=lambda *_a: seen.append(assembler.last_ended),
            on_lone=lambda _fp: None,
            on_more=lambda _fp, opened, last: more.append((opened, last)),
            call_at=lambda when, fn: clock.call_later(when - clock.t, fn),
            now=clock.now,
        )
        return assembler, clock, seen, more

    def test_a_held_key_is_one_press_and_more_after_it(self, monkeypatch):
        from custom_components.hair.const import RF_BURST_HOLD_S

        assembler, clock, seen, more = self._assembler(monkeypatch)
        t = 0.0
        while t <= 2.0:
            clock.run_until(t)
            assembler.add("fp", ("piece", "parts"))
            t += 0.05
        clock.run_until(5.0)
        assert len(seen) == 1
        (first,) = seen
        assert first[0] == pytest.approx(0.0) and first[1] == pytest.approx(0.05)
        # Every frame after the vote said the press was still on the air,
        # the burst after the hold cap's cut included.
        opened = sorted({opened for opened, _last in more})
        assert len(opened) == 2 and opened[0] == pytest.approx(0.0)
        assert opened[1] >= RF_BURST_HOLD_S - 0.05
        assert max(last for _opened, last in more) == pytest.approx(2.0, abs=0.06)

    def test_a_tap_is_one_press(self, monkeypatch):
        assembler, clock, seen, more = self._assembler(monkeypatch)
        for t in (0.0, 0.05, 0.10):
            clock.run_until(t)
            assembler.add("fp", ("piece", "parts"))
        clock.run_until(2.0)
        assert [s[2] for s in seen] == [False]
        assert len(more) == 1


class TestTheSweepKeepsLiveTriggerRows:
    def _sweep(self, rows, triggers):
        from custom_components.hair.entity_factory import reconcile_orphan_entities

        from .test_orphan_entities import ENTRY_ID, FakeRegistry, FakeStore, _registry_patch

        registry = FakeRegistry(rows)
        with _registry_patch(registry):
            result = reconcile_orphan_entities(
                MagicMock(), ENTRY_ID, FakeStore(triggers=triggers)
            )
        return result, registry

    def test_live_kept_gone_removed(self):
        live = _trigger("Volume up")
        gone_id = "0b3a0f8e-5d0c-4a52-9e11-1b2c3d4e5f60"
        result, registry = self._sweep([
            ("event.tv_volume_up", trigger_unique_id(live.id)),
            ("event.tv_volume_up_button", trigger_button_unique_id(live.id)),
            ("event.tv_old_button", trigger_button_unique_id(gone_id)),
        ], [live])
        assert result.removed == 1
        assert registry.removed == ["event.tv_old_button"]

    def test_a_retired_suffix_is_cleaned_even_while_its_trigger_lives(self):
        """The "_press" rows an unreleased build made (on the test box)."""
        live = _trigger("Volume up")
        _result, registry = self._sweep([
            ("event.tv_volume_up", trigger_unique_id(live.id)),
            ("event.tv_volume_up_button", trigger_button_unique_id(live.id)),
            ("event.tv_volume_up_press", f"hair_trigger_{live.id}_press"),
        ], [live])
        assert registry.removed == ["event.tv_volume_up_press"]
        assert classify_unique_id(f"hair_trigger_{live.id}_press").suffix == "_press"


class TestTheIcons:
    def test_the_pair_has_its_own_icons_by_translation_key(self):
        icons = json.loads((COMPONENT / "icons.json").read_text(encoding="utf-8"))
        events = icons["entity"]["event"]
        assert events["signal"] == {"default": "mdi:signal"}
        assert events["button"] == {"default": "mdi:gesture-tap"}

    def test_the_keys_are_the_entities_translation_keys(self):
        icons = json.loads((COMPONENT / "icons.json").read_text(encoding="utf-8"))
        assert HAIRTriggerButtonEntity._attr_translation_key in icons["entity"]["event"]
        assert HAIRTriggerEventEntity._attr_translation_key in icons["entity"]["event"]

    def test_neither_entity_hard_codes_an_icon(self):
        """So a user's own icon in the entity settings always wins."""
        assert getattr(HAIRTriggerButtonEntity, "_attr_icon", None) is None
        assert getattr(HAIRTriggerEventEntity, "_attr_icon", None) is None


class TestARadioPressBridgesADropout:
    """A radio press from a board that hands over one frame per capture
    keeps a release floor of ``HOLD_RADIO_RELEASE_MIN_S``: a few copies
    the board misses mid-hold do not close the press as a tap
    (single_press before long_press_start)."""

    def _more(self, manager, clock, tm, start, end, *, floor):
        clock.run_until(end)
        tm.t = end
        manager.on_more("infrared.rx", Sample(start=start, end=end, at=end, release_floor=floor))

    def _press(self, manager, clock, tm, start, end, *, floor):
        clock.run_until(end)
        tm.t = end
        return manager.on_signal_captured(
            "fp1", "pronto", "0000 0001", receiver_entity_id="infrared.rx",
            hold_sample=Sample(start=start, end=end, at=end, unit=0.11, release_floor=floor),
        )

    def _hold(self, mock_hass, store, monkeypatch, frames, floor):
        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        self._press(manager, clock, tm, t0, t0 + frames[1], floor=floor)
        for t in frames[2:]:
            self._more(manager, clock, tm, t0, t0 + t, floor=floor)
        clock.run_until(t0 + 10)
        return [kind for _, kind in presses], fires

    HOLE = [0.0, 0.11, 0.22] + [round(0.11 * k, 2) for k in range(5, 13)]

    def test_a_hold_with_a_hole_is_one_hold(self, mock_hass, store, monkeypatch):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S

        kinds, fires = self._hold(
            mock_hass, store, monkeypatch, self.HOLE, HOLD_RADIO_RELEASE_MIN_S
        )
        assert kinds == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]
        assert len(fires) == 1

    def test_a_tap_is_still_pressed_once(self, mock_hass, store, monkeypatch):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S

        kinds, fires = self._hold(
            mock_hass, store, monkeypatch, [0.0, 0.11, 0.22], HOLD_RADIO_RELEASE_MIN_S
        )
        assert kinds == [BUTTON_EVENT_PRESSED]
        assert len(fires) == 1

    def test_the_trigger_fires_at_the_press_not_at_the_release(
        self, mock_hass, store, monkeypatch
    ):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S

        manager, clock, tm, _presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        fired = self._press(manager, clock, tm, t0, t0 + 0.11, floor=HOLD_RADIO_RELEASE_MIN_S)
        assert fired and len(fires) == 1

    def test_a_tap_is_pressed_after_the_floor(self, mock_hass, store, monkeypatch):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S

        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        self._press(manager, clock, tm, t0, t0 + 0.11, floor=HOLD_RADIO_RELEASE_MIN_S)
        clock.run_until(t0 + 0.11 + HOLD_RADIO_RELEASE_MIN_S - 0.05)
        assert presses == []
        clock.run_until(t0 + 0.11 + HOLD_RADIO_RELEASE_MIN_S + 0.05)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED]

    def test_two_presses_a_floor_apart_are_two(self, mock_hass, store, monkeypatch):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S

        manager, clock, tm, presses, _fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        self._press(manager, clock, tm, t0, t0 + 0.11, floor=HOLD_RADIO_RELEASE_MIN_S)
        t1 = t0 + 0.11 + HOLD_RADIO_RELEASE_MIN_S + 0.2
        self._press(manager, clock, tm, t1, t1 + 0.11, floor=HOLD_RADIO_RELEASE_MIN_S)
        clock.run_until(t1 + 10)
        assert [kind for _, kind in presses] == [BUTTON_EVENT_PRESSED, BUTTON_EVENT_PRESSED]


class TestTheMonitorSetsTheFloor:
    def test_a_burst_press_and_its_more_carry_it(self, fake_hass):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S
        from custom_components.hair.tests.test_rf_hear import _monitor

        monitor, _store = _monitor(fake_hass)
        parsed = SimpleNamespace(hold_span=(10.0, 10.11, 0.0, 0.11), raw_timings=[500, -500])
        sample = monitor._hold_sample(parsed, SimpleNamespace(raw_timings=None), None)
        assert sample.release_floor == HOLD_RADIO_RELEASE_MIN_S
        seen = []
        monitor._trigger_manager = SimpleNamespace(on_more=lambda rid, s: seen.append(s))
        monitor._candy = False
        monitor._rf_burst_more("rx", "fp", 10.0, 10.3)
        assert seen and seen[0].release_floor == HOLD_RADIO_RELEASE_MIN_S

    def test_a_whole_capture_has_none(self, fake_hass):
        from custom_components.hair.tests.test_rf_hear import _monitor

        monitor, _store = _monitor(fake_hass)
        parsed = SimpleNamespace(hold_span=None, rf_capture_raw=None, raw_timings=[500, -500, 500])
        sample = monitor._hold_sample(parsed, SimpleNamespace(raw_timings=None), None)
        assert sample.release_floor == 0.0


class TestARadioBurstNeedsLongerToBeHeld:
    """A radio press from a board that hands over one frame per capture
    is Held only once it has aired ``HOLD_RADIO_HOLD_MIN_S``: a remote
    that sends a fixed burst of about half a second however long its
    button is down then always reads as a press, where the half-second
    floor made each press a coin toss between Pressed and Held."""

    def _run(self, mock_hass, store, monkeypatch, frames, *, hold_floor):
        from custom_components.hair.const import HOLD_RADIO_RELEASE_MIN_S

        manager, clock, tm, presses, fires = _manager(mock_hass, store, monkeypatch)
        store.add_trigger(_trigger())
        t0 = tm.t
        kw = {"release_floor": HOLD_RADIO_RELEASE_MIN_S, "hold_floor": hold_floor}
        clock.run_until(t0 + frames[1])
        tm.t = t0 + frames[1]
        manager.on_signal_captured(
            "fp1", "pronto", "0000 0001", receiver_entity_id="infrared.rx",
            hold_sample=Sample(
                start=t0, end=t0 + frames[1], at=t0 + frames[1], unit=0.05, **kw
            ),
        )
        seen_at = {}
        for t in frames[2:]:
            clock.run_until(t0 + t)
            tm.t = t0 + t
            manager.on_more("infrared.rx", Sample(start=t0, end=t0 + t, at=t0 + t, **kw))
            for _, kind in presses:
                seen_at.setdefault(kind, t)
        clock.run_until(t0 + 10)
        return [kind for _, kind in presses], fires, seen_at

    # Ten frames 50 ms apart, then two more a little late: 0.45 to 0.7 s
    # on the air, the fixed burst as a board with jitter hands it over.
    BURST = tuple(round(0.05 * k, 2) for k in range(10))
    LATE = (*BURST, 0.6, 0.7)
    HOLD = tuple(round(0.05 * k, 2) for k in range(27))  # 1.3 s

    @pytest.mark.parametrize("late", [False, True])
    def test_a_fixed_burst_is_a_press(self, mock_hass, store, monkeypatch, late):
        from custom_components.hair.const import HOLD_RADIO_HOLD_MIN_S

        kinds, fires, _ = self._run(
            mock_hass, store, monkeypatch, self.LATE if late else self.BURST,
            hold_floor=HOLD_RADIO_HOLD_MIN_S,
        )
        assert kinds == [BUTTON_EVENT_PRESSED]
        assert len(fires) == 1

    def test_without_the_floor_the_late_burst_reads_held(
        self, mock_hass, store, monkeypatch
    ):
        """What the floor is for: the same frames with no floor."""
        kinds, _fires, _ = self._run(
            mock_hass, store, monkeypatch, self.LATE, hold_floor=0.0
        )
        assert kinds == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]

    def test_a_real_hold_is_held_once_it_has_aired_the_floor(
        self, mock_hass, store, monkeypatch
    ):
        from custom_components.hair.const import HOLD_RADIO_HOLD_MIN_S

        kinds, fires, seen_at = self._run(
            mock_hass, store, monkeypatch, self.HOLD, hold_floor=HOLD_RADIO_HOLD_MIN_S
        )
        assert kinds == [BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED]
        assert len(fires) == 1
        # Not before the floor, and by the frame after it.
        assert HOLD_RADIO_HOLD_MIN_S <= seen_at[BUTTON_EVENT_HELD] <= HOLD_RADIO_HOLD_MIN_S + 0.05

    def test_the_floor_is_eight_tenths_of_a_second(self):
        from custom_components.hair.const import HOLD_MIN_S, HOLD_RADIO_HOLD_MIN_S

        assert HOLD_RADIO_HOLD_MIN_S == 0.8
        assert HOLD_RADIO_HOLD_MIN_S > HOLD_MIN_S

    def test_a_long_first_capture_still_sets_a_longer_threshold(self):
        from custom_components.hair.hold_tracker import _Press

        press = _Press(start=0.0, first_len=0.3, last_end=0.3, last_at=0.3, hold_floor=0.8)
        assert press.threshold == 1.2
        assert _Press(start=0.0, first_len=0.05, last_end=0.05, last_at=0.05).threshold == 0.5


class TestTheMonitorSetsTheHoldFloor:
    def test_a_burst_press_and_its_more_carry_it(self, fake_hass):
        from custom_components.hair.const import HOLD_RADIO_HOLD_MIN_S
        from custom_components.hair.tests.test_rf_hear import _monitor

        monitor, _store = _monitor(fake_hass)
        parsed = SimpleNamespace(hold_span=(10.0, 10.11, 0.0, 0.11), raw_timings=[500, -500])
        sample = monitor._hold_sample(parsed, SimpleNamespace(raw_timings=None), None)
        assert sample.hold_floor == HOLD_RADIO_HOLD_MIN_S
        seen = []
        monitor._trigger_manager = SimpleNamespace(on_more=lambda rid, s: seen.append(s))
        monitor._candy = False
        monitor._rf_burst_more("rx", "fp", 10.0, 10.3)
        assert seen and seen[0].hold_floor == HOLD_RADIO_HOLD_MIN_S

    def test_a_whole_capture_has_none(self, fake_hass):
        from custom_components.hair.tests.test_rf_hear import _monitor

        monitor, _store = _monitor(fake_hass)
        parsed = SimpleNamespace(hold_span=None, rf_capture_raw=None, raw_timings=[500, -500, 500])
        sample = monitor._hold_sample(parsed, SimpleNamespace(raw_timings=None), None)
        assert sample.hold_floor == 0.0
