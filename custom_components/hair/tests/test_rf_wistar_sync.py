"""Syncing a Wistar RE30x remote: an 8-bit counter, one for the remote.

The standing window (1,024 presses) cannot judge a counter that wraps
at 256, so the family's map gives its own rule: one counter for the
whole remote, whatever the channel or the button, and a press fires
when it is 1 to 64 presses ahead. Every value here is made up.
"""
from __future__ import annotations

import pytest

from custom_components.hair import rf_family, rf_registry
from custom_components.hair.rf_family import rolling_identity
from custom_components.hair.rf_pairing import (
    HELD,
    LEARN_ONE_PRESS,
    LEARN_PAIRED,
    NEW,
    OUT_OF_STEP,
    REPLAY,
    RollingPairs,
)
from custom_components.hair.rf_replay import RollingReplay
from custom_components.hair.rf_wistar import BUTTON_DOWN, BUTTON_STOP, ONE_CHANNEL
from custom_components.hair.tests.test_rf_family_wistar import _frame
from custom_components.hair.tests.test_rf_rolling_pairing import NOW, _Disk, _pairs

WISTAR = "wistar"
ADDRESS = "2D91"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield


def _read(counter: int, **kwargs):
    return rolling_identity(_frame(counter=counter, **kwargs))


def test_the_rule_is_the_maps():
    rule = rf_registry.family(WISTAR).counter
    assert (rule.bits, rule.step, rule.ahead, rule.scope) == (8, 1, 64, "remote")
    assert rule.modulo == 256
    assert rule.window == 64
    # The standing window, for a family whose map names none.
    assert rf_registry.family("mc64").counter.window == 6144


@pytest.mark.asyncio
class TestTheCounter:
    async def test_ahead_fires_behind_is_refused(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, f"{ADDRESS}-01", "Blind", counter=100, now_iso=NOW)
        assert pairs.check(_read(101), 10.0, NOW) == NEW
        assert pairs.check(_read(101), 10.5, NOW) == HELD
        assert pairs.check(_read(102), 20.0, NOW) == NEW
        assert pairs.check(_read(100), 30.0, NOW) == REPLAY
        assert pairs.check(_read(102), 40.0, NOW) == REPLAY
        assert pairs.get(WISTAR, ADDRESS).refused == 2

    async def test_the_window_is_64_presses(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, ADDRESS, "Blind", counter=100, now_iso=NOW)
        assert pairs.check(_read(164), 10.0, NOW) == NEW
        pairs.pair(WISTAR, ADDRESS, "Blind", counter=100, now_iso=NOW)
        assert pairs.check(_read(165), 20.0, NOW) == OUT_OF_STEP

    async def test_out_of_step_comes_back_with_the_next_press(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, ADDRESS, "Blind", counter=100, now_iso=NOW)
        assert pairs.check(_read(200), 10.0, NOW) == OUT_OF_STEP
        assert pairs.check(_read(201), 20.0, NOW) == NEW

    async def test_far_ahead_is_behind_on_eight_bits(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, ADDRESS, "Blind", counter=100, now_iso=NOW)
        # 128 or more ahead is the same as behind: refused, never queued.
        assert pairs.check(_read(228), 10.0, NOW) == REPLAY
        assert pairs.check(_read(229), 20.0, NOW) == REPLAY

    async def test_the_counter_wraps_at_256(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, ADDRESS, "Blind", counter=250, now_iso=NOW)
        assert pairs.check(_read(3), 10.0, NOW) == NEW
        assert pairs.get(WISTAR, ADDRESS).counters == {ADDRESS: 3}

    async def test_one_counter_for_every_channel_and_button(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, f"{ADDRESS}-01", "Blind", counter=100, now_iso=NOW)
        # Another channel is not a baseline of its own: it is the same
        # counter, so ahead fires and behind is a recording.
        assert pairs.check(_read(101, channel=4), 10.0, NOW) == NEW
        assert pairs.check(_read(102, channel=1, button=BUTTON_DOWN), 20.0, NOW) == NEW
        assert pairs.check(_read(101, channel=3, button=BUTTON_STOP), 30.0, NOW) == REPLAY
        assert pairs.get(WISTAR, ADDRESS).counters == {ADDRESS: 102}

    async def test_a_one_channel_remote(self):
        pairs = await _pairs()
        first = _read(7, dialect=ONE_CHANNEL)
        assert first.remote == f"{ADDRESS}-FF"
        pairs.pair(WISTAR, first.remote, "Blind", counter=7, now_iso=NOW)
        assert pairs.check(_read(8, dialect=ONE_CHANNEL), 10.0, NOW) == NEW
        assert pairs.check(_read(7, dialect=ONE_CHANNEL), 20.0, NOW) == REPLAY

    async def test_asking_only_moves_nothing(self):
        pairs = await _pairs()
        pairs.pair(WISTAR, ADDRESS, "Blind", counter=100, now_iso=NOW)
        assert pairs.check(_read(101), 10.0, NOW, record=False) == NEW
        assert pairs.check(_read(90), 10.0, NOW, record=False) == REPLAY
        assert pairs.get(WISTAR, ADDRESS).counters == {ADDRESS: 100}
        assert pairs.get(WISTAR, ADDRESS).refused == 0

    async def test_it_is_kept_across_a_restart(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(WISTAR, f"{ADDRESS}-02", "Blind", counter=100, now_iso=NOW)
        assert pairs.check(_read(105), 10.0, NOW) == NEW
        disk.write_delayed()
        again = RollingPairs(None, store=disk)
        await again.async_load()
        assert again.get(WISTAR, ADDRESS).counters == {ADDRESS: 105}
        assert again.check(_read(105), 500.0, NOW) == REPLAY
        assert again.check(_read(106), 510.0, NOW) == NEW


@pytest.mark.asyncio
class TestLearn:
    async def test_two_presses_sync_the_remote(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        pairs.learn_offer(_read(40), 101.0, NOW, name_for=lambda f, r: "Blind")
        assert pairs.learn_status(session.id, 102.0).state == LEARN_ONE_PRESS
        pairs.learn_offer(_read(41), 103.0, NOW, name_for=lambda f, r: "Blind")
        status = pairs.learn_status(session.id, 104.0)
        assert status.state == LEARN_PAIRED
        assert (status.pairing.family, status.pairing.remote) == (WISTAR, ADDRESS)
        assert status.pairing.counters == {ADDRESS: 41}

    async def test_the_second_press_may_be_another_button_of_the_remote(self):
        # One counter for the remote: any of its buttons moves it on.
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        pairs.learn_offer(_read(40), 101.0, NOW, name_for=lambda f, r: None)
        pairs.learn_offer(
            _read(41, channel=5, button=BUTTON_STOP), 103.0, NOW,
            name_for=lambda f, r: None,
        )
        assert pairs.learn_status(session.id, 104.0).state == LEARN_PAIRED

    async def test_a_recording_of_the_first_press_does_not_sync(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0)
        pairs.learn_offer(_read(40), 101.0, NOW, name_for=lambda f, r: None)
        pairs.learn_offer(_read(40), 103.0, NOW, name_for=lambda f, r: None)
        pairs.learn_offer(_read(39), 104.0, NOW, name_for=lambda f, r: None)
        assert pairs.learn_status(session.id, 105.0).state == LEARN_ONE_PRESS

    async def test_a_press_heard_lately_on_any_channel_is_the_first(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=WISTAR, remote=ADDRESS,
            seeds={f"{ADDRESS}-03": (40, 95.0)},
        )
        assert session.wants == 1
        pairs.learn_offer(_read(41, channel=1), 101.0, NOW, name_for=lambda f, r: None)
        assert pairs.learn_status(session.id, 102.0).state == LEARN_PAIRED


class TestUnsynced:
    def test_a_remote_that_is_not_synced_is_left_as_it_was(self):
        """No in-memory judging of an 8-bit counter: half its range is 127
        presses, which a remote used in another room passes in days, and
        the memory would then refuse it until the next restart."""
        replay = RollingReplay()
        assert replay.check(_read(100), 10.0) == NEW
        assert replay.check(_read(90), 20.0) == NEW
        assert rf_registry.family(WISTAR).counter.unsynced_check is False

    def test_the_families_judged_unsynced_today_still_are(self):
        for family in ("somfy_rts", "secplus_v1", "mc64"):
            assert rf_registry.family(family).counter.unsynced_check is True
