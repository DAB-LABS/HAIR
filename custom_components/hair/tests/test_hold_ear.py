"""Hold receivers: a second infrared receiver that only says "still held".

Hold timing is on by itself for a receiver HAIR recognizes for sure: its
own integration-given name or unique id says "hold", and its device has
exactly one other always-on infrared receiver, whose own name does not.
Otherwise the user turns it on; turning it off is remembered, by
registry entry id. A hold receiver's captures leave the capture path at
the very top: the Candy Drawer prints them, and nothing else reads them.
It is left out of every receiver picker. Entity names and timings are
made up.
"""
from __future__ import annotations

import contextlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import hold_ear as he
from custom_components.hair import receiver_window as rw
from custom_components.hair.receiver_window import CaptureDeviceError

from .test_receiver_window import (
    _Hass,
    _infrared,
    _loaded_store,
    _MemStore,
    _Registry,
    _state,
    v020,
)

DEVICE = "dev-bench"
MAIN = "infrared.bench_ir_proxy_receiver"
MAIN_ENTRY = "reg-main"
HOLD = "infrared.bench_ir_hold_receiver"
HOLD_ENTRY = "reg-hold"
# A third receiver on the same board, and one on another board.
SPARE = "infrared.bench_ir_spare_receiver"
SPARE_ENTRY = "reg-spare"
OTHER = "infrared.kitchen_ir_receiver"
OTHER_ENTRY = "reg-other"
OTHER_DEVICE = "dev-kitchen"
# A capture device on the bench board (its window is not HAIR's to time).
WINDOWED = "infrared.bench_learn_receiver"
WINDOWED_ENTRY = "reg-windowed"


def _entry(entity_id, entry_id, device_id, original_name, unique_id=None, name=None,
           platform="esphome"):
    return SimpleNamespace(
        id=entry_id, entity_id=entity_id, device_id=device_id,
        disabled_by=None, name=name, original_name=original_name,
        unique_id=unique_id or f"aa:bb-infrared-{original_name.lower().replace(' ', '_')}",
        platform=platform,
    )


# A hold receiver HAIR can't recognize for sure: only the name the user
# gave it says "hold".
USER_NAMED = {
    "original_name": "IR Receiver 2",
    "unique_id": "aa:bb-infrared-ir_receiver_2",
    "name": "Hold",
}


def _entries(*, spare=False, windowed=False, hold=None):
    hold = hold or {}
    entries = [
        _entry(MAIN, MAIN_ENTRY, DEVICE, "IR Proxy Receiver"),
        _entry(HOLD, HOLD_ENTRY, DEVICE, hold.get("original_name", "IR Hold Receiver"),
               hold.get("unique_id"), hold.get("name")),
        _entry(OTHER, OTHER_ENTRY, OTHER_DEVICE, "IR Proxy Receiver"),
    ]
    if spare:
        entries.append(_entry(SPARE, SPARE_ENTRY, DEVICE, "IR Spare"))
    if windowed:
        entries.append(_entry(WINDOWED, WINDOWED_ENTRY, DEVICE, "IR Learn"))
    return entries


@contextlib.contextmanager
def _bench(*, spare=False, windowed=False, states=None, hold=None):
    hass = _Hass({
        MAIN: _state("on"), HOLD: _state("on"), OTHER: _state("on"),
        SPARE: _state("on"), WINDOWED: v020(),
        **(states or {}),
    })
    registry = _Registry(_entries(spare=spare, windowed=windowed, hold=hold))
    receivers = [e.entity_id for e in registry.entries]
    devices = {
        DEVICE: SimpleNamespace(name="Bench Athom", name_by_user=None),
        OTHER_DEVICE: SimpleNamespace(name="Kitchen Athom", name_by_user=None),
    }

    def for_device(reg, device_id, **_kw):
        return [e for e in reg.entries if e.device_id == device_id]

    with (
        patch.object(rw.er, "async_get", return_value=registry),
        patch.object(rw.er, "async_entries_for_device", side_effect=for_device),
        patch.object(rw.dr, "async_get", return_value=SimpleNamespace(async_get=devices.get)),
        _infrared(hass, receivers=receivers),
    ):
        yield hass, registry


@pytest.fixture(autouse=True)
def _fresh():
    _MemStore.loaded = None
    _MemStore.saved = []
    with patch.object(rw, "Store", _MemStore):
        yield


class TestPairing:
    @pytest.mark.asyncio
    async def test_a_pair_is_kept_by_entry_id_and_survives_a_rename(self):
        with _bench() as (hass, registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            assert he.hold_main(hass, HOLD, store) == MAIN
            assert _MemStore.saved[-1]["receivers"][HOLD_ENTRY]["hold_for"] == MAIN_ENTRY
            registry.rename(MAIN, "infrared.renamed_main")
            assert he.hold_main(hass, HOLD, store) == "infrared.renamed_main"

    @pytest.mark.asyncio
    async def test_a_pair_reloads_and_unpairs(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(
                hass, {HOLD_ENTRY: {"capture": False, "switch": None, "hold_for": MAIN_ENTRY}}
            )
            assert he.hold_main(hass, HOLD, store) == MAIN
            he.set_hold_for(hass, HOLD, None, store)
            assert he.hold_main(hass, HOLD, store) is None

    @pytest.mark.asyncio
    async def test_a_receiver_moved_to_another_device_breaks_the_pair(self):
        with _bench() as (hass, registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            registry.async_get(MAIN).device_id = OTHER_DEVICE
            assert he.hold_main(hass, HOLD, store) is None

    @pytest.mark.asyncio
    async def test_only_an_always_on_receiver_on_the_same_device(self):
        with _bench(spare=True, windowed=True) as (hass, _registry):
            store = await _loaded_store(hass)
            assert he.hold_choices(hass, HOLD, store) == sorted([MAIN, SPARE])
            for main in (OTHER, WINDOWED, HOLD, "infrared.nothing"):
                with pytest.raises(CaptureDeviceError) as err:
                    he.set_hold_for(hass, HOLD, main, store)
                assert err.value.code == he.HOLD_NOT_PAIRABLE_CODE
            # A capture device is never a hold ear itself.
            assert he.hold_choices(hass, WINDOWED, store) == []

    @pytest.mark.asyncio
    async def test_a_main_receiver_has_one_hold_ear_and_is_never_one(self):
        with _bench(spare=True) as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            assert he.hold_choices(hass, MAIN, store) == []
            # A hold ear is not offered as anyone's main receiver.
            assert he.hold_choices(hass, SPARE, store) == [MAIN]
            he.set_hold_for(hass, SPARE, MAIN, store)
            assert he.hold_main(hass, SPARE, store) == MAIN
            assert he.hold_main(hass, HOLD, store) is None
            assert he.hold_ears(hass, store) == {SPARE: MAIN}


def _rows(hass):
    from custom_components.hair.websocket_api import ws_capture_receivers

    conn = MagicMock()
    ws_capture_receivers(hass, conn, {"id": 1, "include_always_on": True})
    return {r["receiver_entity_id"]: r for r in conn.send_result.call_args.args[1]}


class TestOnByItself:
    """A receiver HAIR recognizes for sure times holds without a click."""

    @pytest.mark.asyncio
    async def test_recognized_and_never_touched_is_on(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            assert he.hold_main(hass, HOLD, store) == MAIN
            assert he.hold_ears(hass, store) == {HOLD: MAIN}
            rows = _rows(hass)
            assert rows[HOLD]["hold_for"] == MAIN
            assert rows[HOLD]["hold_suggested"] is None
            assert rows[HOLD]["hold_likely"] is False
            # Its main receiver knows, and offers nothing of its own.
            assert rows[MAIN]["hold_ear"] == HOLD
            assert rows[MAIN]["hold_choices"] == []
            # Nothing was written: it is on because it is recognized.
            assert _MemStore.saved == []

    @pytest.mark.asyncio
    async def test_by_its_unique_id_alone(self):
        hold = {"original_name": "Receiver B", "unique_id": "aa:bb-infrared-ir_hold_receiver"}
        with _bench(hold=hold) as (hass, _registry):
            store = await _loaded_store(hass)
            assert he.hold_main(hass, HOLD, store) == MAIN

    @pytest.mark.asyncio
    async def test_turned_off_stays_off_and_is_not_suggested(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, None, store, declined=MAIN)
            assert he.hold_main(hass, HOLD, store) is None
            assert store.hold_declined(HOLD_ENTRY) == MAIN_ENTRY
            row = _rows(hass)[HOLD]
            assert (row["hold_for"], row["hold_suggested"]) == (None, None)
            assert row["hold_likely"] is False
            assert [c["entity_id"] for c in row["hold_choices"]] == [MAIN]
            # A click turns it back on, for good.
            he.set_hold_for(hass, HOLD, MAIN, store)
            assert he.hold_main(hass, HOLD, store) == MAIN
            assert store.hold_for(HOLD_ENTRY) == MAIN_ENTRY

    @pytest.mark.asyncio
    async def test_turning_off_without_naming_the_main_still_sticks(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, None, store)
            assert he.hold_main(hass, HOLD, store) is None
            assert store.hold_declined(HOLD_ENTRY) == MAIN_ENTRY

    @pytest.mark.asyncio
    async def test_an_existing_install_keeps_what_the_user_chose(self):
        with _bench() as (hass, _registry):
            off = {"capture": False, "switch": None, "hold_declined": MAIN_ENTRY}
            store = await _loaded_store(hass, {HOLD_ENTRY: off})
            assert he.hold_main(hass, HOLD, store) is None
        with _bench() as (hass, _registry):
            on = {"capture": False, "switch": None, "hold_for": MAIN_ENTRY}
            store = await _loaded_store(hass, {HOLD_ENTRY: on})
            assert he.hold_main(hass, HOLD, store) == MAIN

    @pytest.mark.asyncio
    async def test_not_sure_with_two_possible_mains_stays_off_with_the_cue(self):
        with _bench(spare=True) as (hass, _registry):
            store = await _loaded_store(hass)
            assert he.hold_main(hass, HOLD, store) is None
            row = _rows(hass)[HOLD]
            assert row["hold_for"] is None and row["hold_suggested"] is None
            assert row["hold_likely"] is True
            assert [c["entity_id"] for c in row["hold_choices"]] == sorted([MAIN, SPARE])

    @pytest.mark.asyncio
    async def test_not_sure_when_only_the_users_name_says_hold(self):
        with _bench(hold=USER_NAMED) as (hass, _registry):
            store = await _loaded_store(hass)
            assert he.hold_main(hass, HOLD, store) is None
            row = _rows(hass)[HOLD]
            assert (row["hold_suggested"], row["hold_likely"]) == (MAIN, True)

    @pytest.mark.asyncio
    async def test_not_when_the_main_says_hold_too(self):
        with _bench() as (hass, registry):
            registry.async_get(MAIN).original_name = "IR Hold Receiver 2"
            store = await _loaded_store(hass)
            assert he.hold_main(hass, HOLD, store) is None

    @pytest.mark.asyncio
    async def test_a_main_with_another_hold_receiver_is_not_taken(self):
        with _bench(spare=True) as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, SPARE, MAIN, store)
            # SPARE times holds for MAIN, so HOLD is not sure of anything.
            assert he.hold_main(hass, HOLD, store) is None

    @pytest.mark.asyncio
    async def test_a_rename_keeps_on_and_keeps_off(self):
        with _bench() as (hass, registry):
            store = await _loaded_store(hass)
            entry = registry.async_get(HOLD)
            entry.name = "Living room"  # the user's name; the integration's stays
            registry.rename(HOLD, "infrared.living_room")
            assert he.hold_main(hass, "infrared.living_room", store) == MAIN
            he.set_hold_for(hass, "infrared.living_room", None, store, declined=MAIN)
            registry.rename("infrared.living_room", "infrared.renamed_again")
            assert he.hold_main(hass, "infrared.renamed_again", store) is None

    @pytest.mark.asyncio
    async def test_the_main_receiver_removed(self):
        with _bench() as (hass, registry):
            store = await _loaded_store(hass)
            assert he.hold_main(hass, HOLD, store) == MAIN
            registry.remove(MAIN)
            # Alone on its device: an ordinary receiver again, and its
            # captures count.
            assert he.hold_main(hass, HOLD, store) is None
            assert he.hold_choices(hass, HOLD, store) == []
            monitor = _monitor(hass)
            with patch.object(monitor, "_process_parsed_signal") as process:
                monitor._on_received_signal(_signal(NEC), HOLD)
            assert process.call_count == 1

    @pytest.mark.asyncio
    async def test_the_capture_path_takes_it_without_a_click(self):
        with _bench() as (hass, _registry):
            await _loaded_store(hass)
            monitor = _monitor(hass)
            with patch.object(monitor, "_process_parsed_signal") as process:
                assert monitor._on_received_signal(_signal(NEC), HOLD) is False
                monitor._on_received_signal(_signal(NEC), MAIN)
            assert [c.args[1] for c in process.call_args_list] == [MAIN]


class TestWhichPillsShowTheStopwatch:
    """Only a receiver that is, or could be, a hold receiver shows one, and
    it keeps it through on and off: a main receiver never shows one, so
    nothing disappears and no pill moves on a click."""

    @pytest.mark.asyncio
    async def test_through_on_and_off_only_the_hold_receiver(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            for step in ("recognized", "off", "on again"):
                if step == "off":
                    he.set_hold_for(hass, HOLD, None, store)
                elif step == "on again":
                    he.set_hold_for(hass, HOLD, MAIN, store)
                rows = _rows(hass)
                assert rows[HOLD]["hold_candidate"] is True, step
                assert rows[MAIN]["hold_candidate"] is False, step
                assert rows[OTHER]["hold_candidate"] is False, step

    @pytest.mark.asyncio
    async def test_two_set_by_the_user_both_stay_through_every_click(self):
        # Both receivers clicked off in an earlier build: both show a
        # stopwatch, and turning either on removes neither.
        with _bench() as (hass, _registry):
            off_main = {"capture": False, "switch": None, "hold_declined": HOLD_ENTRY}
            off_hold = {"capture": False, "switch": None, "hold_declined": MAIN_ENTRY}
            store = await _loaded_store(hass, {MAIN_ENTRY: off_main, HOLD_ENTRY: off_hold})
            for step in ("both off", "hold on", "hold off", "main on"):
                if step == "hold on":
                    he.set_hold_for(hass, HOLD, MAIN, store)
                elif step == "hold off":
                    he.set_hold_for(hass, HOLD, None, store)
                elif step == "main on":
                    he.set_hold_for(hass, MAIN, HOLD, store)
                rows = _rows(hass)
                assert rows[HOLD]["hold_candidate"] is True, step
                assert rows[MAIN]["hold_candidate"] is True, step
            # Only one of a pair can be on: the other shows off, and names
            # the receiver timing its holds.
            assert rows[MAIN]["hold_for"] == HOLD
            assert rows[HOLD]["hold_for"] is None and rows[HOLD]["hold_ear"] == MAIN

    @pytest.mark.asyncio
    async def test_the_one_that_is_not_on_cannot_be_turned_on_over_it(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            with pytest.raises(CaptureDeviceError):
                he.set_hold_for(hass, MAIN, HOLD, store)

    @pytest.mark.asyncio
    async def test_not_sure_shows_on_the_likely_one_only(self):
        with _bench(spare=True) as (hass, _registry):
            await _loaded_store(hass)
            rows = _rows(hass)
            assert rows[HOLD]["hold_candidate"] is True
            assert rows[MAIN]["hold_candidate"] is False
            assert rows[SPARE]["hold_candidate"] is False

    @pytest.mark.asyncio
    async def test_a_receiver_with_nothing_to_say_shows_none(self):
        hold = {"original_name": "IR Receiver 2", "unique_id": "aa:bb-infrared-ir_receiver_2"}
        with _bench(hold=hold) as (hass, _registry):
            await _loaded_store(hass)
            rows = _rows(hass)
            assert rows[HOLD]["hold_candidate"] is False
            assert rows[MAIN]["hold_candidate"] is False


class TestTheGreyHint:
    """A grey stopwatch on an ESPHome receiver with no hold receiver: some
    boards can add one. Only where its device has exactly one infrared
    receiver, and only an always-on one."""

    @pytest.mark.asyncio
    async def test_a_lone_esphome_receiver_shows_it(self):
        with _bench() as (hass, _registry):
            await _loaded_store(hass)
            rows = _rows(hass)
            assert rows[OTHER]["hold_hint"] is True
            assert rows[OTHER]["hold_candidate"] is False

    @pytest.mark.asyncio
    async def test_a_board_with_two_receivers_shows_it_on_neither(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            for step in ("recognized", "off"):
                if step == "off":
                    he.set_hold_for(hass, HOLD, None, store)
                rows = _rows(hass)
                assert rows[MAIN]["hold_hint"] is False, step
                assert rows[HOLD]["hold_hint"] is False, step

    @pytest.mark.asyncio
    async def test_a_board_whose_other_receiver_is_a_capture_device_shows_none(self):
        # Exactly one infrared receiver, counted as the board has them,
        # not as HAIR times them.
        with _bench(windowed=True) as (hass, registry):
            registry.entries = [e for e in registry.entries if e.entity_id != HOLD]
            await _loaded_store(hass)
            assert _rows(hass)[MAIN]["hold_hint"] is False

    @pytest.mark.asyncio
    async def test_not_on_another_integrations_receiver(self):
        with _bench() as (hass, registry):
            other = next(e for e in registry.entries if e.entity_id == OTHER)
            other.platform = "broadlink"
            await _loaded_store(hass)
            assert _rows(hass)[OTHER]["hold_hint"] is False

    @pytest.mark.asyncio
    async def test_not_on_a_capture_device(self):
        with _bench(states={OTHER: v020()}) as (hass, _registry):
            store = await _loaded_store(hass)
            # Its window is not HAIR's to time: a capture device's row, and
            # no hint.
            row = _rows(hass)[OTHER]
            assert row.get("always_on") is not True
            assert row.get("hold_hint", False) is False
            assert he.hold_hint(hass, OTHER, store) is False

    def test_a_failed_lookup_offers_no_hint(self):
        from custom_components.hair.receiver_window import _NO_HOLD

        assert _NO_HOLD["hold_hint"] is False


class TestTheSuggestion:
    @pytest.mark.asyncio
    async def test_a_receiver_the_user_named_for_holds_is_suggested_at_once(self):
        with _bench(hold=USER_NAMED) as (hass, _registry):
            store = await _loaded_store(hass)
            suggester = he.HoldEarSuggester(hass)
            assert suggester.suggested(HOLD, store) == MAIN
            # The main receiver's name says nothing about holds.
            assert suggester.suggested(MAIN, store) is None

    @pytest.mark.asyncio
    async def test_the_name_rule_needs_exactly_one_choice(self):
        with _bench(spare=True) as (hass, _registry):
            store = await _loaded_store(hass)
            assert he.HoldEarSuggester(hass).suggested(HOLD, store) is None

    @pytest.mark.asyncio
    async def test_a_turned_down_suggestion_is_not_offered_again(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, None, store, declined=MAIN)
            assert he.HoldEarSuggester(hass).suggested(HOLD, store) is None
            assert store.hold_declined(HOLD_ENTRY) == MAIN_ENTRY

    @pytest.mark.asyncio
    async def test_the_receiver_that_always_hands_the_frame_over_first(self):
        frame = [4500, -4500, 560, -1690, 560, -560]
        jittered = [4480, -4520, 570, -1700, 560, -560]
        with _bench(spare=True) as (hass, _registry):
            store = await _loaded_store(hass)
            now = SimpleNamespace(t=100.0)
            suggester = he.HoldEarSuggester(hass, now=lambda: now.t)
            for _ in range(he.HOLD_SUGGEST_AFTER):
                suggester.observe(SPARE, frame)  # short idle: first
                now.t += 0.07
                suggester.observe(MAIN, jittered)
                now.t += 2.0
            assert suggester.suggested(SPARE, store) == MAIN
            assert suggester.suggested(MAIN, store) is None

    @pytest.mark.asyncio
    async def test_no_suggestion_when_the_order_changes_or_frames_differ(self):
        frame = [4500, -4500, 560, -1690]
        other_code = [9000, -4500, 560, -560]
        with _bench(spare=True) as (hass, _registry):
            store = await _loaded_store(hass)
            now = SimpleNamespace(t=100.0)
            suggester = he.HoldEarSuggester(hass, now=lambda: now.t)
            for i in range(he.HOLD_SUGGEST_AFTER + 1):
                first, second = (SPARE, MAIN) if i else (MAIN, SPARE)
                suggester.observe(first, frame)
                now.t += 0.07
                suggester.observe(second, frame)
                now.t += 2.0
            assert suggester.suggested(SPARE, store) is None
            for _ in range(5):
                suggester.observe(OTHER, frame)  # another board
                now.t += 0.07
                suggester.observe(MAIN, other_code)  # another code
                now.t += 2.0
            assert suggester.suggested(OTHER, store) is None


class TestReviewFixes:
    """The review of the first full version: real evidence before a
    suggestion, a store that cannot make a device deaf, and the rules
    the mutations showed were not pinned."""

    @pytest.mark.asyncio
    async def test_two_ordinary_receivers_a_few_ms_apart_are_not_suggested(self):
        frame = [4500, -4500, 560, -1690, 560, -560]
        back = {"original_name": "IR Back Receiver", "unique_id": "aa:bb-infrared-ir_back"}
        with _bench(hold=back) as (hass, _registry):
            store = await _loaded_store(hass)
            now = SimpleNamespace(t=100.0)
            suggester = he.HoldEarSuggester(hass, now=lambda: now.t)
            for _ in range(he.HOLD_SUGGEST_AFTER + 3):
                suggester.observe(HOLD, frame)
                now.t += 0.004  # one node reporting both, in a fixed order
                suggester.observe(MAIN, frame)
                now.t += 2.0
            assert suggester.suggested(HOLD, store) is None
            row = _rows(hass)[HOLD]
            assert row["hold_suggested"] is None and row["hold_likely"] is False
            assert row["hold_candidate"] is False

    @pytest.mark.asyncio
    async def test_a_lead_a_short_idle_gives_is_suggested(self):
        frame = [4500, -4500, 560, -1690, 560, -560]
        back = {"original_name": "IR Back Receiver", "unique_id": "aa:bb-infrared-ir_back"}
        with _bench(hold=back) as (hass, _registry):
            store = await _loaded_store(hass)
            now = SimpleNamespace(t=100.0)
            suggester = he.HoldEarSuggester(hass, now=lambda: now.t)
            for _ in range(he.HOLD_SUGGEST_AFTER):
                suggester.observe(HOLD, frame)
                now.t += he.HOLD_LEAD_MIN_S + 0.005
                suggester.observe(MAIN, frame)
                now.t += 2.0
            assert suggester.suggested(HOLD, store) == MAIN

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("ahead_s", "suggested"), [
        (he.HOLD_LEAD_MIN_S - 0.001, False),
        (he.HOLD_LEAD_MIN_S + 0.001, True),
        (he.HOLD_COINCIDE_S + 0.01, False),
    ])
    async def test_the_lead_floor_and_ceiling_exactly(self, ahead_s, suggested):
        frame = [4500, -4500, 560, -1690, 560, -560]
        back = {"original_name": "IR Back Receiver", "unique_id": "aa:bb-infrared-ir_back"}
        with _bench(hold=back) as (hass, _registry):
            store = await _loaded_store(hass)
            now = SimpleNamespace(t=100.0)
            suggester = he.HoldEarSuggester(hass, now=lambda: now.t)
            for _ in range(he.HOLD_SUGGEST_AFTER):
                suggester.observe(HOLD, frame)
                now.t += ahead_s
                suggester.observe(MAIN, frame)
                now.t += 2.0
            assert (suggester.suggested(HOLD, store) == MAIN) is suggested

    @pytest.mark.asyncio
    async def test_a_cycle_in_the_store_leaves_both_hearing(self):
        with _bench() as (hass, _registry):
            cycle = {
                HOLD_ENTRY: {"capture": False, "switch": None, "hold_for": MAIN_ENTRY},
                MAIN_ENTRY: {"capture": False, "switch": None, "hold_for": HOLD_ENTRY},
            }
            store = await _loaded_store(hass, cycle)
            assert he.hold_main(hass, HOLD, store) is None
            assert he.hold_main(hass, MAIN, store) is None
            assert he.hold_ears(hass, store) == {}
            monitor = _monitor(hass)
            with patch.object(monitor, "_process_parsed_signal") as process:
                monitor._on_received_signal(_signal(NEC), HOLD)
                monitor._on_received_signal(_signal(NEC), MAIN)
            assert process.call_count == 2

    @pytest.mark.asyncio
    async def test_a_second_chosen_ear_for_one_main_is_not_kept(self):
        with _bench(spare=True) as (hass, _registry):
            two = {
                SPARE_ENTRY: {"capture": False, "switch": None, "hold_for": MAIN_ENTRY},
                HOLD_ENTRY: {"capture": False, "switch": None, "hold_for": MAIN_ENTRY},
            }
            store = await _loaded_store(hass, two)
            ears = he.hold_ears(hass, store)
            assert list(ears.values()) == [MAIN]

    @pytest.mark.parametrize(("name", "says"), [
        ("IR Hold Receiver", True),
        ("aa:bb/0/infrared/ir_hold_receiver", True),
        ("HOLD", True),
        ("Household IR", False),
        ("Threshold receiver", False),
        ("IR Holder", False),
    ])
    def test_the_word_rule_is_a_whole_word(self, name, says):
        assert he._says_hold(name) is says

    @pytest.mark.asyncio
    async def test_not_recognized_when_its_main_already_has_a_chosen_ear(self):
        # The chosen ear is a receiver HAIR would not time (a capture
        # device), so HOLD's only possible main is still MAIN.
        with _bench(windowed=True) as (hass, _registry):
            chosen = {WINDOWED_ENTRY: {"capture": False, "switch": None, "hold_for": MAIN_ENTRY}}
            store = await _loaded_store(hass, chosen)
            assert he.hold_recognized(hass, HOLD, store) is None


class TestTheDoors:
    @pytest.mark.asyncio
    async def test_the_sniffers_rows_carry_the_hold_toggle(self):
        from custom_components.hair.websocket_api import ws_capture_receivers

        with _bench(hold=USER_NAMED) as (hass, _registry):
            await _loaded_store(hass)
            conn = MagicMock()
            ws_capture_receivers(hass, conn, {"id": 1, "include_always_on": True})
            rows = {r["receiver_entity_id"]: r for r in conn.send_result.call_args.args[1]}
            hold = rows[HOLD]
            assert hold["hold_for"] is None
            assert [c["entity_id"] for c in hold["hold_choices"]] == [MAIN]
            assert hold["hold_suggested"] == MAIN
            assert hold["hold_likely"] is True
            assert rows[OTHER]["hold_choices"] == []
            assert rows[OTHER]["hold_likely"] is False

    @pytest.mark.asyncio
    async def test_the_pairing_door(self):
        from custom_components.hair.websocket_api import ws_set_hold_for

        with _bench() as (hass, _registry):
            await _loaded_store(hass)
            conn = MagicMock()
            ws_set_hold_for(hass, conn, {
                "id": 1, "receiver_entity_id": HOLD, "main_entity_id": MAIN,
            })
            assert conn.send_result.call_args.args[1] == {
                "receiver_entity_id": HOLD, "hold_for": MAIN,
            }
            ws_set_hold_for(hass, conn, {
                "id": 2, "receiver_entity_id": HOLD, "main_entity_id": OTHER,
            })
            assert conn.send_error.call_args.args[1] == he.HOLD_NOT_PAIRABLE_CODE

    @pytest.mark.asyncio
    async def test_a_hold_ear_is_in_no_picker(self):
        from custom_components.hair.websocket_api import ws_get_receivers

        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            conn = MagicMock()
            await ws_get_receivers(hass, conn, {"id": 1})
            listed = [r["entity_id"] for r in conn.send_result.call_args.args[1]]
            assert HOLD not in listed and MAIN in listed
            await ws_get_receivers(hass, conn, {"id": 2, "include_hold": True})
            rows = {r["entity_id"]: r for r in conn.send_result.call_args.args[1]}
            assert rows[HOLD]["hold_for"] == MAIN
            assert "hold_for" not in rows[MAIN]


# --- the capture path ------------------------------------------------------


def _monitor(hass):
    from custom_components.hair.signal_monitor import SignalMonitor

    from .test_signal_monitor import _make_hair_store, _make_signal_store

    hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
    hass.bus = SimpleNamespace(async_fire=MagicMock(), async_listen=MagicMock())
    return SignalMonitor(hass, _make_signal_store(hass), _make_hair_store(), MagicMock())


def _signal(timings):
    return SimpleNamespace(timings=list(timings), modulation=38000)


NEC = [9000, -4500, *([560, -560] * 32), 560]
DITTO = [9000, -2250, 560]


class TestTheCapturePath:
    @pytest.mark.asyncio
    async def test_a_paired_hold_ear_reaches_only_the_candy_drawer_and_hold_timing(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            monitor = _monitor(hass)
            events: list[dict] = []
            monitor.candy_subscribe(events.append)
            with patch.object(monitor, "_process_parsed_signal") as process:
                # It answers Home Assistant False: nothing HAIR answers for.
                assert monitor._on_received_signal(_signal(NEC), HOLD) is False
                assert monitor._on_received_signal(_signal(DITTO), HOLD) is False
            process.assert_not_called()
            hass.async_create_task.assert_not_called()
            assert HOLD not in monitor._ditto_anchor
            assert [e["stage"] for e in events] == ["hold", "hold"]
            assert events[0]["entity_id"] == HOLD
            assert events[0]["verdict"] is None
            assert events[0]["raw"] == NEC

    @pytest.mark.asyncio
    async def test_its_frame_goes_to_hold_timing_under_its_main_receiver(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            monitor = _monitor(hass)
            manager = monitor._trigger_manager
            with patch.object(monitor, "_process_parsed_signal"):
                monitor._on_received_signal(_signal(NEC), HOLD)
            manager.on_hold_ear_frame.assert_called_once()
            args, kwargs = manager.on_hold_ear_frame.call_args
            assert args[:2] == (HOLD, MAIN)
            assert kwargs["sample"].end <= kwargs["sample"].at
            manager.on_signal_captured.assert_not_called()
            manager.on_hold_ear_ditto.assert_not_called()

    @pytest.mark.asyncio
    async def test_its_ditto_continues_its_own_press(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            monitor = _monitor(hass)
            manager = monitor._trigger_manager
            monitor._on_received_signal(_signal(DITTO), HOLD)
            manager.on_hold_ear_ditto.assert_called_once()
            assert manager.on_hold_ear_ditto.call_args.args[:2] == (HOLD, MAIN)
            manager.on_hold_ear_frame.assert_not_called()
            manager.on_ditto.assert_not_called()

    @pytest.mark.asyncio
    async def test_hairs_own_send_continues_nothing_and_spends_no_claim(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            monitor = _monitor(hass)
            manager = monitor._trigger_manager
            with patch.object(monitor, "_echo_recognized", return_value=True) as echo:
                monitor._on_received_signal(_signal(NEC), HOLD)
            # Asked read only, for the hold receiver: the main receiver's
            # claim is left for the main receiver.
            assert echo.call_args.args[1] == HOLD
            manager.hold_ear_echo.assert_called_once_with(HOLD)
            manager.on_hold_ear_frame.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_echo_question_names_its_main_receiver(self):
        """A pin's Ignore echoes box (GH #378) lists receivers, never
        their hold receivers, so the read-only claim is asked as MAIN."""
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            monitor = _monitor(hass)
            with patch.object(monitor, "_echo_recognized", return_value=False) as echo:
                monitor._on_received_signal(_signal(NEC), HOLD)
            assert echo.call_args.args[1] == HOLD
            assert echo.call_args.kwargs["main"] == MAIN

    @pytest.mark.asyncio
    async def test_a_hold_timing_error_never_reaches_home_assistant(self):
        with _bench() as (hass, _registry):
            store = await _loaded_store(hass)
            he.set_hold_for(hass, HOLD, MAIN, store)
            monitor = _monitor(hass)
            manager = monitor._trigger_manager
            manager.on_hold_ear_frame.side_effect = RuntimeError("boom")
            manager.on_hold_ear_ditto.side_effect = RuntimeError("boom")
            assert monitor._on_received_signal(_signal(NEC), HOLD) is False
            assert monitor._on_received_signal(_signal(DITTO), HOLD) is False

    @pytest.mark.asyncio
    async def test_its_main_receiver_and_an_unpaired_one_are_untouched(self):
        with _bench(hold=USER_NAMED) as (hass, _registry):
            store = await _loaded_store(hass)
            monitor = _monitor(hass)
            with patch.object(monitor, "_process_parsed_signal") as process:
                monitor._on_received_signal(_signal(NEC), HOLD)  # unpaired
                he.set_hold_for(hass, HOLD, MAIN, store)
                monitor._on_received_signal(_signal(NEC), MAIN)
            assert process.call_count == 2
            assert [c.args[1] for c in process.call_args_list] == [HOLD, MAIN]

    @pytest.mark.asyncio
    async def test_an_unpaired_receiver_is_watched_for_the_suggestion(self):
        with _bench(hold=USER_NAMED) as (hass, _registry):
            await _loaded_store(hass)
            monitor = _monitor(hass)
            with (
                patch.object(monitor, "_process_parsed_signal"),
                patch.object(monitor.hold_suggester, "observe") as observe,
            ):
                monitor._on_received_signal(_signal(NEC), HOLD)
            observe.assert_called_once_with(HOLD, NEC)

    def test_a_broken_lookup_never_stops_a_capture(self):
        hass = SimpleNamespace(data=None)
        monitor = SimpleNamespace(
            _hass=hass, _candy=False,
            hold_suggester=SimpleNamespace(observe=MagicMock(side_effect=RuntimeError)),
        )
        from custom_components.hair.signal_monitor import SignalMonitor

        assert SignalMonitor._hold_ear_capture(monitor, _signal(NEC), HOLD, 0.0) is False
