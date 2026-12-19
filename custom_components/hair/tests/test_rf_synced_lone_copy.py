"""A synced radio remote's press taken on one readable copy.

A press from a one-frame-per-capture receiver is taken when two copies
of it agree (``RF_MIN_FRAMES``). On a noisy receiver only one clean copy
of a press may arrive. A copy that reads as a press of a remote the user
synced, in step with its stored counter, is taken at once on that one
copy, for the families whose one frame carries its own check, address
and counter (``rf_pairing.ONE_COPY_FAMILIES``). Everything else still
needs two agreeing copies.

Made-up remote numbers only.
"""
from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import candy_feed, rf_family, rf_registry, rf_wistar
from custom_components.hair.const import EVENT_SIGNAL_DETECTED, RF_WINDOW_MAX_S
from custom_components.hair.rf_family import rolling_identity
from custom_components.hair.rf_pairing import ONE_COPY_FAMILIES, PAIRABLE, RollingPairs

from . import test_rf_always_on as ao
from .test_rf_family_mc64 import _bytes as _mc64_bytes
from .test_rf_family_mc64 import _frame as _mc64_frame
from .test_rf_family_somfy import _frame as _somfy_frame
from .test_rf_family_somfy import _plain as _somfy_plain
from .test_rf_family_wistar import _frame as _wistar_frame
from .test_rf_rolling_pairing import NOW, _Disk

FREQ = 433_920_000
OTHER = "radio_frequency.other_rf_receiver"
COPY_S = 0.056


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


# One builder per family: the frame of a press whose counter is ``n``
# presses on from the first.


def _wistar(n: int) -> list[int]:
    return _wistar_frame(counter=0x28 + n)


def _mc64(n: int) -> list[int]:
    step = rf_registry.counter_rule("mc64").step
    return _mc64_frame(_mc64_bytes(counter=0x0200 + n * step))


def _somfy(n: int) -> list[int]:
    return _somfy_frame(_somfy_plain(rolling=0x0200 + n))


# Taken on one copy.
BUILDERS = {"wistar": _wistar}
# Pairable, but a lone copy still waits for its twin.
NOT_TAKEN = {"mc64": _mc64, "somfy_rts": _somfy}
ALL = {**BUILDERS, **NOT_TAKEN}


class _Rig:
    """A monitor on the fake loop with a pairing store, a trigger
    manager that fires one trigger per press, and both receivers."""

    def __init__(self, fake_hass):
        self.hass = fake_hass
        self.loop = ao.FakeLoop()
        self.mon, self.store = ao._monitor(fake_hass, self.loop)
        self.mon.rf_always_on.attach(ao.RID)
        self.mon.rf_always_on.attach(OTHER)
        self.manager = MagicMock()
        self.manager.on_signal_captured = MagicMock(return_value=["trig-1"])
        self.mon._trigger_manager = self.manager
        self.run = ao._Run(fake_hass, self.loop, self.mon)

    async def load(self):
        self.mon.rolling_pairs = RollingPairs(self.hass, store=_Disk())
        await self.mon.rolling_pairs.async_load()

    def pair(self, frame):
        ident = rolling_identity(frame, frequency_hz=FREQ)
        self.mon.rolling_pairs.pair(
            ident.family, ident.remote, "Blind",
            counter=int(ident.rolling), now_iso=NOW,
        )
        return ident

    def pairing(self, frame):
        ident = rolling_identity(frame, frequency_hz=FREQ)
        return self.mon.rolling_pairs.get(ident.family, ident.remote)

    async def arrive(self, frame, receiver=ao.RID) -> bool:
        """One capture now, the pipeline drained, the clock not moved on."""
        with patch(
            "custom_components.hair.signal_monitor.time.monotonic",
            side_effect=lambda: self.loop.now,
        ), patch(
            "custom_components.hair.signal_monitor.time.time",
            side_effect=lambda: self.loop.now,
        ):
            answer = self.mon._on_rf_signal(
                types.SimpleNamespace(timings=frame, frequency=FREQ, modulation="ook"),
                receiver,
            )
            await self.run.drain()
        return answer

    async def wait(self, seconds):
        with patch(
            "custom_components.hair.signal_monitor.time.monotonic",
            side_effect=lambda: self.loop.now,
        ), patch(
            "custom_components.hair.signal_monitor.time.time",
            side_effect=lambda: self.loop.now,
        ):
            self.loop.advance_to(self.loop.now + seconds)
            await self.run.drain()

    async def card(self, frame):
        """The remote's card, made by a two-copy press in a Listen window."""
        self.mon.rf_always_on.window(ao.RID).open("multiple", RF_WINDOW_MAX_S)
        await self.arrive(frame)
        await self.wait(COPY_S)
        await self.arrive(frame)
        await self.wait(3.0)
        self.mon.rf_always_on.window(ao.RID).close()
        assert self.rows(), "the card was not made"

    def rows(self):
        return [s for d in self.store.get_all_devices() for s in d.signals]

    def hits(self):
        return sum(s.hit_count for s in self.rows())

    def detected(self):
        return sum(
            1 for c in self.hass.bus.async_fire.call_args_list
            if c.args[0] == EVENT_SIGNAL_DETECTED
        )

    def fires(self):
        return self.manager.on_signal_captured.call_count

    def counts(self, receiver=ao.RID):
        return dict(self.mon.rf_always_on.counters(receiver) or {})

    def snapshot(self, receiver=ao.RID):
        counts = self.counts(receiver)
        return {
            "hits": self.hits(),
            "detected": self.detected(),
            "fires": self.fires(),
            "matched": counts.get("matched", 0),
            "lone": counts.get("lone_frames", 0),
        }


def _moved(before, after):
    return {key: after[key] - before[key] for key in before}


async def _rig(fake_hass, family="wistar"):
    rig = _Rig(fake_hass)
    await rig.load()
    build = ALL[family]
    await rig.card(build(0))
    return rig, build


# ---------------------------------------------------------------------------
# Which families
# ---------------------------------------------------------------------------


def test_the_one_copy_families_are_pairable_and_whole_framed():
    assert frozenset({"wistar"}) == ONE_COPY_FAMILIES
    assert ONE_COPY_FAMILIES <= PAIRABLE
    # MC64 checks with an 8-bit sum over a wide window, Somfy RTS with
    # four bits, and Security+ 1.0 arrives as two halves.
    for family in ("mc64", "somfy_rts", "secplus_v1"):
        assert family in PAIRABLE
        assert family not in ONE_COPY_FAMILIES


# ---------------------------------------------------------------------------
# 1, 10: synced, in step, one copy alone
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(BUILDERS))
async def test_a_synced_in_step_copy_is_taken_on_arrival(fake_hass, family):
    rig, build = await _rig(fake_hass, family)
    rig.pair(build(1))
    rows = {s.id for s in rig.rows()}
    before = rig.snapshot()
    frame = build(2)
    answer = await rig.arrive(frame)
    # The press lands on the button's own row.
    assert {s.id for s in rig.rows()} == rows
    # At arrival: the clock has not moved, no wait for a twin.
    moved = _moved(before, rig.snapshot())
    assert moved == {"hits": 1, "detected": 1, "fires": 1, "matched": 1, "lone": 0}
    assert answer is True
    ident = rolling_identity(frame, frequency_hz=FREQ)
    pairing = rig.pairing(frame)
    assert pairing.counters[rf_family_counter_key(ident)] == int(ident.rolling) % (
        rf_registry.counter_rule(family).modulo
    )
    # The burst ends quietly: no lone frame, no second press, no near miss.
    await rig.wait(3.0)
    assert _moved(before, rig.snapshot()) == moved
    assert rig.counts().get("near_miss", 0) == 0


def rf_family_counter_key(ident):
    from custom_components.hair.rf_pairing import _counter_key

    return _counter_key(ident.family, ident.remote)


# ---------------------------------------------------------------------------
# 2: unsynced, one copy
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(ALL))
async def test_an_unsynced_copy_alone_is_a_lone_frame(fake_hass, family):
    rig, build = await _rig(fake_hass, family)
    before = rig.snapshot()
    answer = await rig.arrive(build(1))
    assert answer is False
    await rig.wait(3.0)
    assert _moved(before, rig.snapshot()) == {
        "hits": 0, "detected": 0, "fires": 0, "matched": 0, "lone": 1,
    }


# ---------------------------------------------------------------------------
# Pairable families that are not taken on one copy
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(NOT_TAKEN))
async def test_a_synced_in_step_copy_alone_still_waits(fake_hass, family):
    rig, build = await _rig(fake_hass, family)
    rig.pair(build(1))
    frame = build(2)
    pairing = rig.pairing(frame)
    held = dict(pairing.counters)
    before = rig.snapshot()
    assert _ask(rig, frame, 1) is False
    assert await rig.arrive(frame) is False
    assert _moved(before, rig.snapshot())["hits"] == 0
    await rig.wait(3.0)
    assert _moved(before, rig.snapshot()) == {
        "hits": 0, "detected": 0, "fires": 0, "matched": 0, "lone": 1,
    }
    assert dict(pairing.counters) == held


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(NOT_TAKEN))
async def test_a_synced_in_step_press_of_two_copies_is_taken(fake_hass, family):
    rig, build = await _rig(fake_hass, family)
    rig.pair(build(1))
    before = rig.snapshot()
    frame = build(2)
    await rig.arrive(frame)
    await rig.wait(COPY_S)
    await rig.arrive(frame)
    await rig.wait(3.0)
    assert _moved(before, rig.snapshot()) == {
        "hits": 1, "detected": 1, "fires": 1, "matched": 1, "lone": 0,
    }


# ---------------------------------------------------------------------------
# 3: synced, but out of step or behind
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_out_of_step_one_copy_is_not_taken(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    frame = build(1 + 65)
    pairing = rig.pairing(frame)
    held = dict(pairing.counters), dict(pairing.pendings)
    before = rig.snapshot()
    assert await rig.arrive(frame) is False
    await rig.wait(3.0)
    # As before: a lone frame, and the pairing does not move.
    assert _moved(before, rig.snapshot()) == {
        "hits": 0, "detected": 0, "fires": 0, "matched": 0, "lone": 1,
    }
    assert (dict(pairing.counters), dict(pairing.pendings)) == held


@pytest.mark.asyncio
async def test_out_of_step_two_copies_still_refused(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    before = rig.snapshot()
    frame = build(1 + 65)
    await rig.arrive(frame)
    await rig.wait(COPY_S)
    await rig.arrive(frame)
    await rig.wait(3.0)
    moved = _moved(before, rig.snapshot())
    assert (moved["hits"], moved["detected"], moved["fires"], moved["lone"]) == (0, 0, 0, 0)


@pytest.mark.asyncio
async def test_an_old_count_one_copy_is_not_taken(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(5))
    frame = build(3)
    pairing = rig.pairing(frame)
    refused = pairing.refused
    before = rig.snapshot()
    assert await rig.arrive(frame) is False
    await rig.wait(3.0)
    assert _moved(before, rig.snapshot()) == {
        "hits": 0, "detected": 0, "fires": 0, "matched": 0, "lone": 1,
    }
    # One copy never reaches the counter's check that records a refusal.
    assert pairing.refused == refused


# ---------------------------------------------------------------------------
# 4: the press's copies each in a capture of their own
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(BUILDERS))
async def test_four_copies_are_one_press(fake_hass, family):
    rig, build = await _rig(fake_hass, family)
    rig.pair(build(1))
    before = rig.snapshot()
    frame = build(2)
    for _ in range(4):
        await rig.arrive(frame)
        await rig.wait(COPY_S)
    await rig.wait(3.0)
    moved = _moved(before, rig.snapshot())
    assert (moved["hits"], moved["detected"], moved["fires"], moved["lone"]) == (1, 1, 1, 0)
    assert moved["matched"] == 1
    assert rig.counts().get("near_miss", 0) == 0


# ---------------------------------------------------------------------------
# 5: two receivers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_two_receivers_one_press(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    before = rig.snapshot()
    frame = build(2)
    await rig.arrive(frame, ao.RID)
    await rig.arrive(frame, OTHER)
    await rig.wait(COPY_S)
    await rig.arrive(frame, OTHER)
    await rig.wait(3.0)
    moved = _moved(before, rig.snapshot())
    assert (moved["hits"], moved["detected"], moved["fires"]) == (1, 1, 1)
    row = rig.rows()[0]
    assert OTHER in (row.last_heard_by or [])


@pytest.mark.asyncio
async def test_a_second_receiver_with_one_copy_is_as_before(fake_hass):
    """The second receiver's lone copy reads held, not new: it is not
    taken, and ends as a lone frame there as it does today."""
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    before = rig.snapshot()
    other_before = rig.counts(OTHER).get("lone_frames", 0)
    frame = build(2)
    await rig.arrive(frame, ao.RID)
    assert await rig.arrive(frame, OTHER) is False
    await rig.wait(3.0)
    moved = _moved(before, rig.snapshot())
    assert (moved["hits"], moved["detected"], moved["fires"]) == (1, 1, 1)
    assert rig.counts(OTHER).get("lone_frames", 0) == other_before + 1


# ---------------------------------------------------------------------------
# 6: a spoiled copy
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_spoiled_copy_is_static(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    good = rf_wistar.pack(rf_wistar.own_press(
        rf_wistar.FIVE_CHANNEL, 0x2D91, 2, rf_wistar.BUTTON_UP, 0x28 + 2,
    ))
    spoiled = bytearray(good)
    spoiled[4] ^= 0x10
    frame = _wistar_frame(data=bytes(spoiled))
    assert rolling_identity(frame, frequency_hz=FREQ) is None
    before = rig.snapshot()
    assert await rig.arrive(frame) is False
    await rig.wait(3.0)
    moved = _moved(before, rig.snapshot())
    assert (moved["hits"], moved["detected"], moved["fires"], moved["matched"]) == (0, 0, 0, 0)


# ---------------------------------------------------------------------------
# 7: a long hold
# ---------------------------------------------------------------------------


async def _held(fake_hass, *, paired, start_counter):
    """A Wistar button held 3 s, the same count on every copy, heard by a
    real trigger manager with a trigger on the button's row."""
    from .test_rf_hold_is_one_press import _copies, _run
    from .test_rf_rolling_pairing import _pairs

    code = _wistar(start_counter)
    pairs = await _pairs()
    if paired:
        ident = rolling_identity(code)
        pairs.pair(ident.family, ident.remote, "Blind",
                   counter=int(ident.rolling) - 1, now_iso=NOW)

    def hook(mon):
        mon.rolling_pairs = pairs
        mon._rolling_pairs_loaded = True

    seen = await _run(
        fake_hass, _copies(code, 0.0, 3.0, step=COPY_S), trigger_code=code,
        monitor_hook=hook,
    )
    return seen


@pytest.mark.asyncio
async def test_a_three_second_hold_is_one_press(fake_hass):
    from .test_rf_hold_is_one_press import _kinds

    synced = await _held(fake_hass, paired=True, start_counter=2)
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    unsynced = await _held(fake_hass, paired=False, start_counter=2)
    assert len(synced.fires) == 1
    assert synced.fires[0] == pytest.approx(0.0, abs=0.005)
    assert list(synced.hits.values()) == [1]
    assert len(synced.calls) == 1
    # The Button entity hears the hold as it does from two copies: one
    # press held, Pressed once.
    assert _kinds(synced) == _kinds(unsynced)
    assert _kinds(synced).count("long_press_start") == 1


# ---------------------------------------------------------------------------
# 8: ten presses, one copy each
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(BUILDERS))
async def test_ten_presses_one_copy_each(fake_hass, family):
    rig, build = await _rig(fake_hass, family)
    rig.pair(build(1))
    before = rig.snapshot()
    for n in range(2, 12):
        assert await rig.arrive(build(n)) is True
        await rig.wait(2.5)
    moved = _moved(before, rig.snapshot())
    assert moved == {"hits": 10, "detected": 10, "fires": 10, "matched": 10, "lone": 0}


# ---------------------------------------------------------------------------
# 9: the receiver callback agrees, and asking moves nothing
# ---------------------------------------------------------------------------


def _ask(rig, frame, frames):
    from custom_components.hair.rf_frames import (
        bodied_pieces,
        capture_of_piece,
        split_frames,
    )

    piece, parts = bodied_pieces(split_frames(frame))[0]
    with patch(
        "custom_components.hair.signal_monitor.time.monotonic",
        side_effect=lambda: rig.loop.now,
    ):
        return rig.mon._rf_answer(
            capture_of_piece(piece, parts), ao.RID, frames=frames,
            signal=types.SimpleNamespace(timings=frame, frequency=FREQ),
        )


@pytest.mark.asyncio
async def test_the_answer_for_one_copy_only_reads(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    pairing = rig.pairing(build(1))
    held = (dict(pairing.counters), dict(pairing.pendings), pairing.refused)
    before = rig.snapshot()
    in_step = build(2)
    out_of_step = build(1 + 65)
    spoiled = bytearray(rf_wistar.pack(rf_wistar.own_press(
        rf_wistar.FIVE_CHANNEL, 0x2D91, 2, rf_wistar.BUTTON_UP, 0x28 + 2,
    )))
    spoiled[4] ^= 0x10
    answers = [
        _ask(rig, frame, 1)
        for frame in (in_step, out_of_step, build(0), _wistar_frame(data=bytes(spoiled)))
    ]
    assert answers == [True, False, False, False]
    assert (dict(pairing.counters), dict(pairing.pendings), pairing.refused) == held
    assert _moved(before, rig.snapshot()) == {
        "hits": 0, "detected": 0, "fires": 0, "matched": 0, "lone": 0,
    }


@pytest.mark.asyncio
async def test_the_answer_for_an_unsynced_copy_is_no(fake_hass):
    rig, build = await _rig(fake_hass)
    assert _ask(rig, build(1), 1) is False


# ---------------------------------------------------------------------------
# The Candy Drawer
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_drawer_prints_one_frame_and_the_press(fake_hass):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    events: list[dict] = []
    rig.mon.candy_subscribe(events.append, static=True)
    await rig.arrive(build(2))
    await rig.wait(3.0)
    stages = [e["stage"] for e in events if e.get("dir") == "rx"]
    assert stages == [candy_feed.STAGE_FRAME, candy_feed.STAGE_PRESS]
    press = next(e for e in events if e["stage"] == candy_feed.STAGE_PRESS)
    assert press["frames"] == 1
    assert press["paired"] == "in_step"
    assert not any(e.get("reason") == candy_feed.STATIC_LONE for e in events)


@pytest.mark.asyncio
async def test_one_copy_is_a_short_press_on_the_button(fake_hass):
    from .test_rf_hold_is_one_press import _kinds, _run
    from .test_rf_rolling_pairing import _pairs

    code = _wistar(2)
    pairs = await _pairs()
    ident = rolling_identity(code)
    pairs.pair(ident.family, ident.remote, "Blind",
               counter=int(ident.rolling) - 1, now_iso=NOW)

    def hook(mon):
        mon.rolling_pairs = pairs
        mon._rolling_pairs_loaded = True

    one = await _run(fake_hass, [(0.0, code, ao.RID)], trigger_code=code,
                     monitor_hook=hook)
    assert len(one.fires) == 1
    assert _kinds(one) == ["single_press"]


# ---------------------------------------------------------------------------
# A copy whose check passes but whose fields make no sense
# ---------------------------------------------------------------------------

WISTAR_ADDRESS = 0x2D91  # the Wistar builder's made-up address


def _wistar_bytes(n, *, mask=0x02, button=0x81, channel=0x01):
    """Eight bytes with a valid check, from fields given as they are."""
    return rf_wistar.pack(rf_wistar.Press(
        address=WISTAR_ADDRESS, mask=mask, button=button, channel=channel,
        counter=0x28 + n,
    ))


NONSENSE = {
    "button": {"button": 0xE3},
    "mask": {"mask": 0x25},
    "lowest_bit": {"button": 0x80},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(NONSENSE))
async def test_a_checked_copy_with_nonsense_fields_waits(fake_hass, kind):
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    frame = _wistar_frame(data=_wistar_bytes(2, **NONSENSE[kind]))
    ident = rolling_identity(frame, frequency_hz=FREQ)
    # It reads as a press of the synced remote, in step.
    assert ident is not None and ident.family == "wistar"
    assert rig.pairing(frame) is rig.pairing(build(1))
    pairing = rig.pairing(frame)
    held = dict(pairing.counters)
    before = rig.snapshot()
    assert _ask(rig, frame, 1) is False
    assert await rig.arrive(frame) is False
    await rig.wait(3.0)
    assert _moved(before, rig.snapshot()) == {
        "hits": 0, "detected": 0, "fires": 0, "matched": 0, "lone": 1,
    }
    assert dict(pairing.counters) == held


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(NONSENSE))
async def test_the_same_copy_twice_is_a_press_as_before(fake_hass, kind):
    """Two agreeing copies keep the two-copy rule: in step, the press is
    filed, fires and moves the counter, whatever its fields."""
    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    frame = _wistar_frame(data=_wistar_bytes(2, **NONSENSE[kind]))
    ident = rolling_identity(frame, frequency_hz=FREQ)
    pairing = rig.pairing(frame)
    before = rig.snapshot()
    await rig.arrive(frame)
    await rig.wait(COPY_S)
    await rig.arrive(frame)
    await rig.wait(3.0)
    moved = _moved(before, rig.snapshot())
    assert (moved["detected"], moved["fires"], moved["matched"], moved["lone"]) == (
        1, 1, 1, 0,
    )
    assert pairing.counters[rf_family_counter_key(ident)] == int(ident.rolling)


SENSIBLE = {
    # A one-channel remote: channel byte 0xFF, no mask, plain buttons.
    "one_channel": [
        {"mask": 0x00, "button": button, "channel": 0xFF}
        for button in (0x80, 0x40, 0x20)
    ],
    # A five-channel remote: channel 0 to 4 with its bit, 5 with all
    # five, the buttons' lowest bit set.
    "five_channel": [
        {"mask": 1 << channel, "button": button, "channel": channel}
        for channel in range(5) for button in (0x81, 0x41, 0x21)
    ] + [
        {"mask": 0x1F, "button": button, "channel": 0x05}
        for button in (0x81, 0x41, 0x21)
    ],
}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(SENSIBLE))
async def test_sensible_copies_are_taken(fake_hass, kind):
    rig, _build = await _rig(fake_hass)
    for index, fields in enumerate(SENSIBLE[kind]):
        frame = _wistar_frame(data=_wistar_bytes(2 + 2 * index, **fields))
        ident = rolling_identity(frame, frequency_hz=FREQ)
        rig.mon.rolling_pairs.pair(
            ident.family, ident.remote, "Blind", counter=int(ident.rolling) - 1,
            now_iso=NOW,
        )
        before = rig.snapshot()
        assert await rig.arrive(frame) is True, fields
        moved = _moved(before, rig.snapshot())
        assert (moved["detected"], moved["fires"], moved["matched"]) == (1, 1, 1), fields
        await rig.wait(2.5)


def _take_one(rig, frame):
    from custom_components.hair.rf_frames import bodied_pieces, split_frames

    pieces = bodied_pieces(split_frames(frame))
    if len(pieces) != 1:
        return None
    with patch(
        "custom_components.hair.signal_monitor.time.monotonic",
        side_effect=lambda: rig.loop.now,
    ):
        return rig.mon._rf_take_one(
            pieces[0], types.SimpleNamespace(timings=frame, frequency=FREQ), ao.RID,
        )


SWEEP = 200_000


@pytest.mark.asyncio
async def test_random_damage_is_never_taken_on_one_copy(fake_hass):
    import random

    rig, build = await _rig(fake_hass)
    rig.pair(build(1))
    good = bytearray(_wistar_bytes(2))
    assert _take_one(rig, _wistar_frame(data=bytes(good))) is not None
    rng = random.Random(20261217)
    checked = 0
    for _ in range(SWEEP):
        data = bytearray(good)
        for index in rng.sample(range(8), rng.randint(1, 3)):
            data[index] = rng.randrange(256)
        if data == good:
            continue
        press = rf_wistar.unpack(data)
        if press is None or press.address != WISTAR_ADDRESS:
            continue
        checked += 1
        assert _take_one(rig, _wistar_frame(data=bytes(data))) is None, data.hex()
    assert checked > 0
