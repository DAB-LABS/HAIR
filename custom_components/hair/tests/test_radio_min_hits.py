"""Min hits counts radio presses, end to end.

A radio trigger that asks for several presses fires once, on the press
that completes them, however many receivers hear each press: a second
receiver's copy of a press is not a second hit. The pieces are pinned
elsewhere (the hit count on an infrared code, a row's hits per press on
two receivers); this drives the whole path, from a receiver's captures
through the burst vote to a real trigger's fire.

The presses are the IT-104 keyfob fixture: five buttons, three or four
presses each, about a second apart.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair.models import IRTrigger
from custom_components.hair.storage import HAIRStore
from custom_components.hair.trigger_manager import TriggerManager

from . import test_rf_always_on as ao

SECOND = "radio_frequency.cc1101_board"
FIXTURE = "athom-433-it104-150us-6ms-presses.json.gz"
# Two captures of one press sit this close; two presses never do.
SAME_PRESS_S = 0.5


async def _replay(fake_hass, receivers, make_manager):
    """Feed the fixture to ``receivers``, the second 30 ms behind the first."""
    loop = ao.FakeLoop()
    mon, _store = ao._monitor(fake_hass, loop)
    mon._trigger_manager = make_manager(loop)
    for rid in receivers:
        mon.rf_always_on.attach(rid)
        mon.rf_always_on.window(rid).open("multiple", ao.RF_WINDOW_MAX_S)
    run = ao._Run(fake_hass, loop, mon)
    schedule = ao._schedule(ao._load(FIXTURE)["captures"], loop.now)
    feed = sorted(
        [
            (at + 0.03 * index, timings, rid)
            for index, rid in enumerate(receivers)
            for at, timings in schedule
        ],
        key=lambda item: item[0],
    )
    now = {"side_effect": lambda: loop.now}
    with patch("custom_components.hair.signal_monitor.time.monotonic", **now), \
            patch("custom_components.hair.signal_monitor.time.time", **now), \
            patch("custom_components.hair.trigger_manager.time.monotonic", **now):
        for at, timings, rid in feed:
            loop.advance_to(at)
            await run.drain()
            mon._on_rf_signal(ao._signal(timings), rid)
            await run.drain()
        loop.advance_to(loop.now + 2.0)
        await run.drain()
    return loop


async def _presses(fake_hass):
    """Every button of the fixture: its identity and when each press came."""
    seen: dict[str, dict] = {}

    def recorder(loop):
        manager = MagicMock()

        def captured(fingerprint, protocol, code, _dev=None, _rid=None, byte_hash=None, *_a, **_k):
            button = seen.setdefault(
                fingerprint,
                {"fingerprint": fingerprint, "protocol": protocol, "code": code,
                 "byte_hash": byte_hash, "at": []},
            )
            if not button["at"] or loop.now - button["at"][-1] > SAME_PRESS_S:
                button["at"].append(loop.now)
            return []

        manager.on_signal_captured = captured
        return manager

    await _replay(fake_hass, [ao.RID], recorder)
    return list(seen.values())


async def _fires(fake_hass, receivers, button, min_hits):
    """When a trigger on ``button`` fired, on the replay's own clock."""
    fires: list[float] = []

    def real(loop):
        store = HAIRStore(fake_hass)
        store._loaded = True
        store.add_trigger(
            IRTrigger(
                name="Lamp", signal_fingerprint=button["fingerprint"],
                protocol=button["protocol"], code=button["code"],
                byte_hash=button["byte_hash"], min_hits=min_hits,
            )
        )
        manager = TriggerManager(fake_hass, store)
        manager.register_entity_callback(lambda _tid, _data: fires.append(loop.now))
        return manager

    await _replay(fake_hass, receivers, real)
    return fires


@pytest.mark.asyncio
class TestARadioTriggerWithMinHits:
    async def test_the_fixture_has_a_button_pressed_four_times(self, fake_hass):
        presses = await _presses(fake_hass)
        assert sorted(len(button["at"]) for button in presses) == [3, 3, 3, 4, 4]

    @pytest.mark.parametrize("receivers", [[ao.RID], [ao.RID, SECOND]])
    async def test_three_hits_fire_once_on_the_third_press(self, fake_hass, receivers):
        button = next(b for b in await _presses(fake_hass) if len(b["at"]) == 4)
        fires = await _fires(fake_hass, receivers, button, 3)
        assert len(fires) == 1
        third, fourth = button["at"][2], button["at"][3]
        # At the third press, as the first receiver hears it: not at the
        # second, which two receivers counting twice would make it.
        assert third <= fires[0] < third + SAME_PRESS_S < fourth

    @pytest.mark.parametrize("receivers", [[ao.RID], [ao.RID, SECOND]])
    async def test_two_hits_fire_on_the_second_and_fourth_press(self, fake_hass, receivers):
        button = next(b for b in await _presses(fake_hass) if len(b["at"]) == 4)
        fires = await _fires(fake_hass, receivers, button, 2)
        assert len(fires) == 2
        for fired, press in zip(fires, (button["at"][1], button["at"][3]), strict=True):
            assert press <= fired < press + SAME_PRESS_S

    async def test_two_receivers_fire_when_one_does(self, fake_hass):
        for button in await _presses(fake_hass):
            for min_hits in (1, 2, 3):
                one = await _fires(fake_hass, [ao.RID], button, min_hits)
                two = await _fires(fake_hass, [ao.RID, SECOND], button, min_hits)
                assert one == two, (len(button["at"]), min_hits)

    async def test_a_button_pressed_three_times_never_reaches_four(self, fake_hass):
        button = next(b for b in await _presses(fake_hass) if len(b["at"]) == 3)
        assert await _fires(fake_hass, [ao.RID, SECOND], button, 4) == []
