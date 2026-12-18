"""Pairing a remote, not one of its codes.

A pairing is a remote: its family and its address. An MC64 handset's
channels each keep their own counter, so a pairing holds one counter per
channel, and a channel HAIR hasn't heard from yet takes its first press
as its baseline (filed, not fired). Pairing starts from the remote's Sniffer card: one more
press is enough when HAIR still remembers the press that made the card,
two otherwise. A rolling remote whose card exists keeps new buttons and
channels with Listen closed. Every value here is made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.hair import rf_family
from custom_components.hair.const import PAIR_SEED_S, RF_WINDOW_MAX_S
from custom_components.hair.rf_family import rolling_address, rolling_identity
from custom_components.hair.rf_pairing import (
    BASELINE,
    LEARN_ONE_PRESS,
    LEARN_PAIRED,
    NEW,
    REPLAY,
    RollingPairs,
)
from custom_components.hair.tests.test_rf_family_mc64 import _bytes, _frame
from custom_components.hair.tests.test_rf_rolling_pairing import NOW, _Disk, _pairs

MC64 = "mc64"
ADDRESS = "3C7E19"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


def _read(counter: int, channel: int = 0x42, button: int = 0x01):
    return rolling_identity(_frame(_bytes(counter=counter, channel=channel, button=button)))


# ---------------------------------------------------------------------------
# One pairing per remote, a counter per channel
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTheRemote:
    async def test_the_address(self):
        assert rolling_address(MC64, f"{ADDRESS}-42") == ADDRESS
        assert rolling_address("secplus_v1", "368B624E") == "368B624E"
        assert _read(1).remote == f"{ADDRESS}-42"

    async def test_a_pairing_is_the_address(self):
        pairs = await _pairs()
        pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        pairing = pairs.get(MC64, f"{ADDRESS}-42")
        assert pairing is pairs.get(MC64, ADDRESS)
        assert pairing.remote == ADDRESS
        assert pairing.counters == {f"{ADDRESS}-42": 1000}
        assert pairs.get(MC64, f"{ADDRESS}-40") is pairing

    async def test_another_channel_is_taken_on_at_its_first_press(self):
        pairs = await _pairs()
        pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        # Channel 40 was never heard: its first press is its baseline.
        assert pairs.check(_read(5, channel=0x40), 10.0, NOW) == BASELINE
        pairing = pairs.get(MC64, ADDRESS)
        assert pairing.counters == {f"{ADDRESS}-42": 1000, f"{ADDRESS}-40": 5}
        # From then on it is checked like the first channel.
        assert pairs.check(_read(11, channel=0x40), 20.0, NOW) == NEW
        assert pairs.check(_read(5, channel=0x40), 30.0, NOW) == REPLAY
        # And each channel only against its own counter.
        assert pairs.check(_read(1006, channel=0x42), 40.0, NOW) == NEW
        assert pairing.refused == 1

    async def test_the_peek_takes_nothing_on(self):
        pairs = await _pairs()
        pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        assert pairs.check(_read(5, channel=0x40), 10.0, NOW, record=False) == BASELINE
        assert pairs.get(MC64, ADDRESS).counters == {f"{ADDRESS}-42": 1000}

    async def test_forget_and_clear_by_either_name(self):
        pairs = await _pairs()
        pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        pairs.check(_read(1000), 1.0, NOW)
        pairs.check(_read(990), 10.0, NOW)
        assert pairs.clear_refused(MC64, f"{ADDRESS}-40") is True
        assert pairs.get(MC64, ADDRESS).refused == 0
        assert pairs.forget(MC64, ADDRESS) is True
        assert pairs.get(MC64, f"{ADDRESS}-42") is None

    async def test_the_panel_never_sees_a_counter(self):
        pairs = await _pairs()
        pairing = pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        shown = pairing.to_dict()
        assert shown["remote"] == ADDRESS
        assert "counter" not in shown and "counters" not in shown
        assert "1000" not in str(shown)


# ---------------------------------------------------------------------------
# The store, and the one-time conversion of a pairing kept per channel
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTheStore:
    async def test_a_saved_pairing_comes_back(self):
        disk = _Disk()
        pairs = await _pairs(disk)
        pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        pairs.check(_read(5, channel=0x40), 10.0, NOW)
        disk.write_delayed()
        again = await _pairs(disk)
        assert again.get(MC64, ADDRESS).counters == {
            f"{ADDRESS}-42": 1000, f"{ADDRESS}-40": 5,
        }

    async def test_a_pairing_saved_per_channel_is_read_as_its_remote(self):
        """A store with one record per channel: each becomes its
        address's pairing, keeping its counter, refused count and name."""
        disk = _Disk({"pairs": [
            {"family": MC64, "remote": f"{ADDRESS}-42", "name": "Remote 48",
             "learned_at": NOW, "counter": 846, "refused": 1,
             "last_refused": NOW},
            {"family": "secplus_v1", "remote": "368B624E", "name": "Remote 40",
             "learned_at": NOW, "counter": 2801409042, "refused": 0,
             "last_refused": None},
        ]})
        pairs = await _pairs(disk)
        mc64 = pairs.get(MC64, ADDRESS)
        assert (mc64.name, mc64.learned_at, mc64.refused, mc64.last_refused) == (
            "Remote 48", NOW, 1, NOW,
        )
        assert mc64.counters == {f"{ADDRESS}-42": 846}
        secplus = pairs.get("secplus_v1", "368B624E")
        assert secplus.counters == {"368B624E": 2801409042}
        assert secplus.refused == 0
        # Written back in the new shape, and read the same way again.
        pairs._save()
        disk.write_delayed()
        assert all("counters" in record and "counter" not in record
                   for record in disk.data["pairs"])
        again = await _pairs(disk)
        assert again.get(MC64, ADDRESS).counters == {f"{ADDRESS}-42": 846}
        assert again.get(MC64, ADDRESS).refused == 1

    async def test_two_channels_saved_apart_join_one_remote(self):
        disk = _Disk({"pairs": [
            {"family": MC64, "remote": f"{ADDRESS}-42", "name": "Blind",
             "learned_at": NOW, "counter": 846, "refused": 1, "last_refused": NOW},
            {"family": MC64, "remote": f"{ADDRESS}-40", "name": "Blind 2",
             "learned_at": NOW, "counter": 12, "refused": 2, "last_refused": NOW},
        ]})
        pairs = await _pairs(disk)
        pairing = pairs.get(MC64, ADDRESS)
        assert pairing.counters == {f"{ADDRESS}-42": 846, f"{ADDRESS}-40": 12}
        assert pairing.refused == 3
        assert len(pairs.all()) == 1


# ---------------------------------------------------------------------------
# Pairing from the card: one more press when HAIR remembers the first
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestFromTheCard:
    async def test_one_press_after_a_remembered_one(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=MC64, remote=ADDRESS,
            seeds={f"{ADDRESS}-42": (1000, 95.0)},
        )
        pairs.learn_offer(_read(1006), 101.0, NOW, name_for=lambda f, r: "Remote 48")
        status = pairs.learn_status(session.id, 102.0)
        assert status.state == LEARN_PAIRED
        assert status.pairing.remote == ADDRESS
        assert status.pairing.name == "Remote 48"

    async def test_two_presses_when_the_first_is_too_old(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            1000.0, family=MC64, remote=ADDRESS,
            seeds={f"{ADDRESS}-42": (1000, 1000.0 - PAIR_SEED_S - 1)},
        )
        pairs.learn_offer(_read(1006), 1001.0, NOW, name_for=lambda f, r: None)
        assert pairs.learn_status(session.id, 1002.0).state == LEARN_ONE_PRESS
        pairs.learn_offer(_read(1012), 1003.0, NOW, name_for=lambda f, r: None)
        assert pairs.learn_status(session.id, 1004.0).state == LEARN_PAIRED

    async def test_a_remembered_press_ahead_of_this_one_is_no_proof(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=MC64, remote=ADDRESS, seeds={f"{ADDRESS}-42": (1000, 95.0)},
        )
        pairs.learn_offer(_read(994), 101.0, NOW, name_for=lambda f, r: None)
        assert pairs.learn_status(session.id, 102.0).state == LEARN_ONE_PRESS

    async def test_another_remote_is_ignored(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, family=MC64, remote="ABCDEF", seeds={})
        pairs.learn_offer(_read(1006), 101.0, NOW, name_for=lambda f, r: None)
        status = pairs.learn_status(session.id, 102.0)
        assert status.other_remote_heard is True
        assert status.state != LEARN_PAIRED

    async def test_any_channel_of_the_card_pairs_it(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=MC64, remote=ADDRESS, seeds={f"{ADDRESS}-40": (10, 95.0)},
        )
        pairs.learn_offer(_read(16, channel=0x40), 101.0, NOW, name_for=lambda f, r: None)
        status = pairs.learn_status(session.id, 102.0)
        assert status.state == LEARN_PAIRED
        assert status.pairing.counters == {f"{ADDRESS}-40": 16}


def test_the_seed_age_is_ten_minutes():
    assert PAIR_SEED_S == 600


# ---------------------------------------------------------------------------
# Through the monitor: the card, the seeds, and Listen closed
# ---------------------------------------------------------------------------


async def _always_on(fake_hass):
    from custom_components.hair.tests.test_rf_always_on import RID, FakeLoop, _monitor, _Run

    loop = FakeLoop()
    monitor, store = _monitor(fake_hass, loop)
    monitor.rf_always_on.attach(RID)
    monitor.rolling_pairs = RollingPairs(fake_hass, store=_Disk())
    await monitor.rolling_pairs.async_load()
    run = _Run(fake_hass, loop, monitor)
    window = monitor.rf_always_on.window(RID)

    async def press(counter, channel=0x42, button=0x01, address=None):
        kwargs = {"counter": counter, "channel": channel, "button": button}
        if address is not None:
            kwargs["address"] = address
        frame = _frame(_bytes(**kwargs), idle_mark=6000)
        start = loop.now + 5
        await run.feed([(start + 0.12 * k, frame) for k in range(4)])

    return monitor, store, window, press, RID


def _rows(store):
    return sorted(
        (s.decoded_fingerprint, s.hit_count)
        for d in store.get_all_devices() for s in d.signals
    )


@pytest.mark.asyncio
class TestListenClosed:
    async def test_a_carded_remote_keeps_new_buttons_and_channels(self, fake_hass):
        monitor, store, window, press, rid = await _always_on(fake_hass)
        window.open("multiple", RF_WINDOW_MAX_S)
        await press(1000)
        window.close()
        await press(1006, button=0x02)
        await press(20, channel=0x40, button=0x04)
        assert len(store.get_all_devices()) == 1
        assert _rows(store) == [
            (f"RF:mc64:{ADDRESS}-40:04", 1),
            (f"RF:mc64:{ADDRESS}-42:01", 1),
            (f"RF:mc64:{ADDRESS}-42:02", 1),
        ]
        assert monitor.rf_always_on.counters(rid)["new_window_closed"] == 0

    async def test_a_remote_with_no_card_is_still_dropped(self, fake_hass):
        monitor, store, _window, press, rid = await _always_on(fake_hass)
        await press(1000)
        assert store.get_all_devices() == []
        assert monitor.rf_always_on.counters(rid)["new_window_closed"] == 1

    async def test_a_fixed_code_is_still_dropped(self, fake_hass):
        """Only a rolling remote's card keeps new codes: a fixed-code card
        keeps the rows it has, as today."""
        from custom_components.hair.tests.test_rf_always_on import _load, _schedule

        monitor, store, _window, _press, rid = await _always_on(fake_hass)
        from custom_components.hair.tests.test_rf_always_on import _Run

        run = _Run(fake_hass, monitor._hass.loop, monitor)
        captures = _load("athom-433-it104-150us-6ms-presses.json.gz")["captures"]
        await run.feed(_schedule(captures, monitor._hass.loop.now))
        assert store.get_all_devices() == []
        assert monitor.rf_always_on.counters(rid)["new_window_closed"] >= 1


@pytest.mark.asyncio
class TestTheMonitor:
    async def test_the_card_gives_the_learn_its_seeds(self, fake_hass):
        monitor, store, window, press, _rid = await _always_on(fake_hass)
        window.open("multiple", RF_WINDOW_MAX_S)
        await press(1000)
        window.close()
        seeds = monitor.rolling_seeds(MC64, ADDRESS)
        assert list(seeds) == [f"{ADDRESS}-42"]
        assert seeds[f"{ADDRESS}-42"][0] == 1000
        session = monitor.rolling_pairs.learn_start(
            monitor._hass.loop.now, family=MC64, remote=ADDRESS, seeds=seeds,
        )
        await press(1006)
        status = monitor.rolling_pairs.learn_status(session.id, monitor._hass.loop.now)
        assert status.state == LEARN_PAIRED
        assert status.pairing.name == store.get_all_devices()[0].label

    async def test_the_card_says_what_it_is(self, fake_hass):
        monitor, store, window, press, _rid = await _always_on(fake_hass)
        window.open("multiple", RF_WINDOW_MAX_S)
        await press(1000)
        card = store.get_all_devices()[0]
        info = monitor.rolling_card_info(card)
        assert info == {
            "family": MC64, "family_name": "MC64", "remote": ADDRESS,
            "paired": False, "pairing": None,
        }
        monitor.rolling_pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        info = monitor.rolling_card_info(card)
        assert info["paired"] is True and info["pairing"]["name"] == "Blind"

    async def test_a_keeloq_card_offers_no_sync(self, fake_hass):
        from types import SimpleNamespace

        monitor, _store, _window, _press, _rid = await _always_on(fake_hass)
        card = SimpleNamespace(fingerprint="DEV:RF:keeloq:0ABCDEF")
        assert monitor.rolling_card_info(card) is None

    async def test_a_fixed_code_card_is_not_rolling(self, fake_hass):
        from types import SimpleNamespace

        monitor, _store, _window, _press, _rid = await _always_on(fake_hass)
        card = SimpleNamespace(fingerprint="DEV:RF:sl:abcd")
        assert monitor.rolling_card_info(card) is None


# ---------------------------------------------------------------------------
# The Candy Drawer: what a paired press says, and no .sub for rolling codes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTheCandyWords:
    async def _heard(self, fake_hass, presses):
        monitor, _store, window, press, _rid = await _always_on(fake_hass)
        events = []
        monitor._candy = True
        monitor._candy_emit = MagicMock(side_effect=events.append)
        monitor._candy_static_hit = MagicMock()
        monitor.rolling_pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        window.open("multiple", RF_WINDOW_MAX_S)
        for kwargs in presses:
            await press(**kwargs)
        return monitor, events

    async def test_in_step_and_a_new_channel(self, fake_hass):
        _monitor, events = await self._heard(fake_hass, [
            {"counter": 1006}, {"counter": 20, "channel": 0x40},
        ])
        presses = [e for e in events if e.get("stage") == "press"]
        assert [e["paired"] for e in presses] == ["in_step", "new_channel"]
        assert all(e["rolling"] is True for e in presses)

    async def test_a_refused_press_says_paired(self, fake_hass):
        monitor, _events = await self._heard(fake_hass, [
            {"counter": 1006}, {"counter": 994},
        ])
        reasons = [call.args[-1] for call in monitor._candy_static_hit.call_args_list]
        assert reasons[-1] == "paired_replay"


class TestTheRollingFlag:
    def test_a_fixed_code_is_not_rolling(self):
        from custom_components.hair import candy_feed
        from custom_components.hair.tests.test_rf_family import _frame as _fixed

        frame = _fixed(0x950E49)
        event = candy_feed.rf_frame_event(
            ts=1.0, entity_id="radio_frequency.x", name=None, frame=frame, gap_us=None,
            gap_source="assumed", fingerprint="rf:x", frame_hash="ab", body_edges=48,
            frequency_hz=None, frequency_source=None, raw=frame,
        )
        assert event["rolling"] is False
        mc = _frame(_bytes(counter=1))
        event = candy_feed.rf_frame_event(
            ts=1.0, entity_id="radio_frequency.x", name=None, frame=mc, gap_us=None,
            gap_source="assumed", fingerprint="rf:x", frame_hash="ab", body_edges=128,
            frequency_hz=None, frequency_source=None, raw=mc,
        )
        assert event["rolling"] is True


# ---------------------------------------------------------------------------
# What the panel is told
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestThePanel:
    async def test_a_remote_with_a_paired_button_says_so(self, fake_hass):
        from types import SimpleNamespace

        from custom_components.hair.websocket_api import _remote_paired

        monitor, _store, _window, _press, _rid = await _always_on(fake_hass)
        data = {"signal_monitor": monitor}
        triggers = [SimpleNamespace(decoded_fingerprint=f"RF:mc64:{ADDRESS}-40:02")]
        assert _remote_paired(data, triggers) is False
        monitor.rolling_pairs.pair(MC64, f"{ADDRESS}-42", "Blind", counter=1000, now_iso=NOW)
        # Any channel of the paired remote counts.
        assert _remote_paired(data, triggers) is True
        ir = SimpleNamespace(decoded_fingerprint="NEC:0x04:0x08")
        assert _remote_paired(data, [ir]) is False
        assert _remote_paired({}, triggers) is False

    async def test_the_receiver_that_heard_a_remote_by_its_address(self, fake_hass):
        monitor, _store, window, press, rid = await _always_on(fake_hass)
        window.open("multiple", RF_WINDOW_MAX_S)
        await press(1000, channel=0x40)
        await press(1006)
        assert monitor.rolling_heard_by(MC64, ADDRESS) == rid
        assert monitor.rolling_heard_by(MC64, f"{ADDRESS}-40") == rid
        assert monitor.rolling_heard_by(MC64, "ABCDEF") is None


@pytest.mark.asyncio
class TestHowManyPressesItWants:
    """The sync line's dots: one per press it wants, one filled per press
    heard (one dot when one press is enough)."""

    async def test_one_when_a_fresh_press_is_remembered(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=MC64, remote=ADDRESS, seeds={f"{ADDRESS}-42": (1000, 95.0)},
        )
        status = session.to_dict(100.5)
        assert (status["wants"], status["heard"]) == (1, 0)

    async def test_two_without_one(self):
        pairs = await _pairs()
        session = pairs.learn_start(100.0, family=MC64, remote=ADDRESS, seeds={})
        assert (session.to_dict(100.5)["wants"], session.to_dict(100.5)["heard"]) == (2, 0)

    async def test_two_when_the_remembered_one_is_too_old(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            1000.0, family=MC64, remote=ADDRESS,
            seeds={f"{ADDRESS}-42": (1000, 1000.0 - PAIR_SEED_S - 1)},
        )
        assert session.to_dict(1000.5)["wants"] == 2

    async def test_a_press_that_did_not_pair_makes_it_two_with_one_heard(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=MC64, remote=ADDRESS, seeds={f"{ADDRESS}-42": (1000, 95.0)},
        )
        pairs.learn_offer(_read(994), 101.0, NOW, name_for=lambda f, r: None)
        status = pairs.learn_status(session.id, 102.0).to_dict(102.0)
        assert (status["wants"], status["heard"]) == (2, 1)

    async def test_paired_fills_them(self):
        pairs = await _pairs()
        session = pairs.learn_start(
            100.0, family=MC64, remote=ADDRESS, seeds={f"{ADDRESS}-42": (1000, 95.0)},
        )
        pairs.learn_offer(_read(1006), 101.0, NOW, name_for=lambda f, r: None)
        status = pairs.learn_status(session.id, 102.0).to_dict(102.0)
        assert status["state"] == LEARN_PAIRED
        assert status["heard"] == status["wants"] == 1
