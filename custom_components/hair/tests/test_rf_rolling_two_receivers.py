"""A rolling remote's press heard by two receivers.

The replay check is shared by every receiver, so the second receiver's
copy of a press (the same counter, moments later) reads as more of the
same press. It is still that receiver hearing the remote: its row is
stamped as heard by both, its receiver blooms, and it counts as matched
on that receiver. It isn't filed or fired a second time. Every value
here is made up.
"""
from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_family
from custom_components.hair.const import RF_WINDOW_MAX_S
from custom_components.hair.tests.test_rf_always_on import RID, FakeLoop, _monitor, _Run
from custom_components.hair.tests.test_rf_family_mc64 import _bytes, _frame

OTHER = "radio_frequency.bench_cc1101_rf_receiver"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


async def _feed(run, items):
    """``_Run.feed`` for captures from more than one receiver."""
    loop = run.loop
    with patch(
        "custom_components.hair.signal_monitor.time.monotonic",
        side_effect=lambda: loop.now,
    ), patch(
        "custom_components.hair.signal_monitor.time.time",
        side_effect=lambda: loop.now,
    ):
        for at, receiver, timings in items:
            loop.advance_to(at)
            await run.drain()
            run.monitor._on_rf_signal(
                types.SimpleNamespace(timings=timings, frequency=None, modulation="ook"),
                receiver,
            )
            await run.drain()
        loop.advance_to(loop.now + 2.0)
        await run.drain()


def _pairs_with(fake_hass, disk):
    from custom_components.hair.rf_pairing import RollingPairs

    return RollingPairs(fake_hass, store=disk)


def _press(counter: int, start: float, first: str, second: str):
    """One press, four frames, heard by both receivers; ``first``'s burst
    ends first, so it votes first."""
    frame = _frame(_bytes(counter=counter), idle_mark=6000)
    out = []
    for k in range(4):
        out.append((start + 0.12 * k, first, frame))
        out.append((start + 0.12 * k + 0.03, second, frame))
    return out


async def _hear(
    fake_hass, *, window_open: bool, first: str = RID, second: str = OTHER,
    paired: bool = False,
):
    loop = FakeLoop()
    monitor, store = _monitor(fake_hass, loop)
    for receiver in (RID, OTHER):
        monitor.rf_always_on.attach(receiver)
    run = _Run(fake_hass, loop, monitor)
    triggers = MagicMock()
    triggers.on_signal_captured = MagicMock(return_value=[])
    triggers.recognizes = MagicMock(return_value=False)
    monitor._trigger_manager = triggers
    heard = []
    monitor._note_heard = MagicMock(side_effect=heard.append)

    async def press(counter):
        await _feed(run, _press(counter, loop.now + 5, first, second))

    # The row exists: the first press with every window open.
    for receiver in (RID, OTHER):
        monitor.rf_always_on.window(receiver).open("multiple", RF_WINDOW_MAX_S)
    await press(1000)
    if paired:
        from custom_components.hair.rf_family import rolling_identity
        from custom_components.hair.tests.test_rf_rolling_pairing import NOW, _Disk

        monitor.rolling_pairs = _pairs_with(fake_hass, _Disk())
        await monitor.rolling_pairs.async_load()
        identity = rolling_identity(_frame(_bytes(counter=1000)))
        monitor.rolling_pairs.pair(
            identity.family, identity.remote, "Blind", counter=1000, now_iso=NOW
        )
    if not window_open:
        for receiver in (RID, OTHER):
            monitor.rf_always_on.window(receiver).close()
    triggers.on_signal_captured.reset_mock()
    heard.clear()
    before = {r: dict(monitor.rf_always_on.counters(r)) for r in (RID, OTHER)}
    await press(1006)
    after = {r: dict(monitor.rf_always_on.counters(r)) for r in (RID, OTHER)}
    rows = [s for d in store.get_all_devices() for s in d.signals]
    return monitor, rows, triggers, heard, before, after


@pytest.mark.asyncio
@pytest.mark.parametrize("window_open", [False, True])
@pytest.mark.parametrize("first", [RID, OTHER])
async def test_both_receivers_are_stamped_and_the_press_counts_once(
    fake_hass, window_open, first
):
    second = OTHER if first == RID else RID
    _, rows, triggers, heard, before, after = await _hear(
        fake_hass, window_open=window_open, first=first, second=second,
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.hit_count == 2  # one for each press, not one per receiver
    assert row.last_heard_by == [first, second]
    assert triggers.on_signal_captured.call_count == 1
    assert first in heard and second in heard
    for receiver in (RID, OTHER):
        assert after[receiver]["matched"] - before[receiver]["matched"] == 1
        assert after[receiver]["new_window_closed"] == before[receiver]["new_window_closed"]


@pytest.mark.asyncio
async def test_a_held_button_on_one_receiver_still_counts_once(fake_hass):
    """The same receiver hearing more of the same press is a held button:
    nothing more is stamped or counted for it."""
    loop = FakeLoop()
    monitor, store = _monitor(fake_hass, loop)
    monitor.rf_always_on.attach(RID)
    monitor.rf_always_on.window(RID).open("multiple", RF_WINDOW_MAX_S)
    run = _Run(fake_hass, loop, monitor)
    frame = _frame(_bytes(counter=1000), idle_mark=6000)
    start = loop.now + 5
    # Two bursts of the same counter 1.2 s apart: one held press.
    await run.feed([(start + 0.12 * k, frame) for k in range(4)])
    await run.feed([(start + 1.2 + 0.12 * k, frame) for k in range(4)])
    rows = [s for d in store.get_all_devices() for s in d.signals]
    assert [r.hit_count for r in rows] == [1]
    assert monitor.rf_always_on.counters(RID)["matched"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("first", [RID, OTHER])
async def test_a_paired_remote_the_same(fake_hass, first):
    second = OTHER if first == RID else RID
    monitor, rows, triggers, heard, _before, _after = await _hear(
        fake_hass, window_open=False, first=first, second=second, paired=True,
    )
    assert [r.hit_count for r in rows] == [2]
    assert rows[0].last_heard_by == [first, second]
    assert triggers.on_signal_captured.call_count == 1
    assert first in heard and second in heard
    (pairing,) = monitor.rolling_pairs._pairs.values()
    assert (pairing.counter, pairing.refused) == (1006, 0)


@pytest.mark.asyncio
async def test_the_rolling_remotes_kept_in_memory_are_capped(fake_hass, monkeypatch):
    """More rolling remotes than the cap leave at most the cap kept, the
    newest ones; a press still lists every receiver that heard it."""
    from custom_components.hair import signal_monitor
    from custom_components.hair.rf_family import rolling_identity

    assert signal_monitor.ROLLING_REMOTES_KEPT == 256
    monkeypatch.setattr(signal_monitor, "ROLLING_REMOTES_KEPT", 2)
    loop = FakeLoop()
    monitor, store = _monitor(fake_hass, loop)
    for receiver in (RID, OTHER):
        monitor.rf_always_on.attach(receiver)
        monitor.rf_always_on.window(receiver).open("multiple", RF_WINDOW_MAX_S)
    run = _Run(fake_hass, loop, monitor)
    triggers = MagicMock()
    triggers.on_signal_captured = MagicMock(return_value=[])
    triggers.recognizes = MagicMock(return_value=False)
    monitor._trigger_manager = triggers
    addresses = [(0x10 + n, 0x22, 0x33) for n in range(5)]
    for address in addresses:
        frame = _frame(_bytes(address=address, counter=1000), idle_mark=6000)
        start = loop.now + 5
        items = []
        for k in range(4):
            items.append((start + 0.12 * k, RID, frame))
            items.append((start + 0.12 * k + 0.03, OTHER, frame))
        await _feed(run, items)
    assert len(monitor._rolling_heard_by) == 2
    assert len(monitor._rolling_press_heard) <= 2
    assert len(monitor._rolling_last_new) <= 2
    newest = [
        rolling_identity(_frame(_bytes(address=a, counter=1000))) for a in addresses[-2:]
    ]
    assert list(monitor._rolling_heard_by) == [(i.family, i.remote) for i in newest]
    assert monitor.rolling_heard_by(newest[-1].family, newest[-1].remote) == RID
    last = monitor._rolling_press_heard[(newest[-1].family, newest[-1].remote)]
    assert last == {RID, OTHER}
    rows = [s for d in store.get_all_devices() for s in d.signals]
    assert len(rows) == 5
    assert all(r.last_heard_by == [RID, OTHER] for r in rows)
