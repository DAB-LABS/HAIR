"""A speed cycle's burst of presses ends, whatever moves the count.

A power sensor's "off" puts the count back to its start. With no settle
window it can arrive between two presses, and a burst that pressed until
the count reached the target then had no end.

With a settle time, a reading from before a press is dropped instead: the
window the press opens reads the source again.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from .test_fan_speed_cycle import (  # noqa: F401
    CYCLE,
    POWER,
    REAL_SLEEP,
    _fan,
    no_wait,
)
from .test_fan_speed_cycle import _device as _cycle_device

ENOUGH = 40
CYCLE_ONLY = {"speed_cycle": "Speed Cycle"}


def _device(*args, settle: float | None = 0, **kwargs):
    """No settle window, unless a test asks: nothing else holds a reading
    back while the burst runs."""
    device = _cycle_device(*args, **kwargs)
    device.power_sensor_entity_id = "sensor.plug"
    device.power_settle_s = settle
    return device


def _on_each_press(fan, act) -> None:
    """Call ``act`` while each press is going out. Gives up at ENOUGH, so
    a burst with no end fails the test instead of hanging it."""

    async def _send(device_id, command_id, **kwargs):
        fan.sent.append(command_id)
        if len(fan.sent) >= ENOUGH:
            raise RuntimeError("the burst has no end")
        act()

    fan.manager.async_send_command = AsyncMock(side_effect=_send)


@pytest.mark.parametrize("steps", [2, 3, 10])
@pytest.mark.parametrize(
    ("off", "turn_on"), [(True, "resume"), (False, "speed_1"), (False, "resume")]
)
async def test_a_sensor_off_during_a_burst_does_not_restart_it(
    no_wait, steps, off, turn_on  # noqa: F811
):
    fan = await _fan(no_wait, _device(CYCLE_ONLY, steps, off, turn_on))
    fan.at(0)
    _on_each_press(fan, lambda: fan.verdict("off"))
    await fan.entity.async_set_percentage(100)
    assert fan.sent == [CYCLE] * (steps if off else steps - 1)
    # The verdict is applied once the burst is over.
    assert fan.entity.is_on is False


async def test_an_off_that_was_taken_back_leaves_the_fan_on(no_wait):  # noqa: F811
    fan = await _fan(no_wait, _device(off=True))
    fan.at(0)
    words = iter(["off", "off", "on"])
    _on_each_press(fan, lambda: fan.verdict(next(words)))
    await fan.entity.async_set_percentage(100)
    assert fan.sent == [CYCLE] * 3
    assert (fan.entity.is_on, fan.entity.percentage) == (True, 100)
    assert fan.entity._cycle_pos == 3


async def test_a_verdict_after_the_burst_applies_at_once(no_wait):  # noqa: F811
    fan = await _fan(no_wait, _device(off=True))
    fan.at(0)
    await fan.entity.async_set_percentage(100)
    fan.verdict("off")
    assert (fan.entity.is_on, fan.entity._cycle_pos) == (False, 0)


async def test_a_verdict_waits_for_a_second_request_too(no_wait):  # noqa: F811
    """The second finds nothing left to press. Applied between the two, an
    "off" would have it press the whole way again."""
    fan = await _fan(no_wait, _device(off=True))
    fan.at(0)
    fan.gate = asyncio.Event()
    _on_each_press(fan, lambda: fan.verdict("off"))
    calls = [
        asyncio.ensure_future(fan.entity.async_set_percentage(100))
        for _ in range(2)
    ]
    for _ in range(5):
        await REAL_SLEEP(0)
    fan.gate.set()
    await asyncio.gather(*calls)
    assert fan.sent == [CYCLE] * 3
    assert fan.entity.is_on is False


async def test_a_verdict_from_before_the_off_press_is_dropped(no_wait):  # noqa: F811
    fan = await _fan(no_wait, _device())
    fan.at(1)
    _on_each_press(fan, lambda: fan.verdict("on"))
    await fan.entity.async_turn_off()
    assert fan.sent == [POWER]
    assert fan.entity.is_on is False
    assert fan.entity._held_verdict is None


async def test_a_failed_burst_still_applies_the_verdict(no_wait):  # noqa: F811
    fan = await _fan(no_wait, _device(off=True))
    fan.at(1)

    async def _send(*args, **kwargs):
        fan.verdict("off")
        raise RuntimeError("no emitter")

    fan.manager.async_send_command = AsyncMock(side_effect=_send)
    with pytest.raises(RuntimeError):
        await fan.entity.async_set_percentage(100)
    assert (fan.entity.is_on, fan.entity._cycle_requests) == (False, 0)


@pytest.mark.parametrize("steps", [2, 3, 10])
@pytest.mark.parametrize("off", [True, False])
async def test_one_request_never_presses_more_than_the_cycle_is_long(
    no_wait, steps, off  # noqa: F811
):
    """Even when something moves the count off its way at every press."""
    fan = await _fan(no_wait, _device(CYCLE_ONLY, steps, off))
    length = steps + 1 if off else steps
    waking = False

    def _always_past():
        entity = fan.entity
        if waking and len(fan.sent) == 1:
            entity._cycle_pos = 0
        else:
            entity._cycle_pos = entity._cycle_target

    fan.at(0)
    _on_each_press(fan, _always_past)
    await fan.entity.async_set_percentage(100)
    assert len(fan.sent) == length

    # Without off in the cycle, the press that wakes the fan counts too.
    waking = not off
    fan.sent.clear()
    fan.at(0, is_on=False)
    await fan.entity.async_set_percentage(100)
    assert len(fan.sent) == length


async def test_a_new_target_has_presses_of_its_own(no_wait):  # noqa: F811
    """The limit is one request's: a redirect still reaches its speed."""
    fan = await _fan(no_wait, _device(CYCLE_ONLY, 3))
    fan.at(0)
    later = []

    def _redirect():
        if len(fan.sent) == 2:
            later.append(asyncio.ensure_future(fan.entity.async_set_percentage(33)))

    _on_each_press(fan, _redirect)
    await fan.entity.async_set_percentage(100)
    await asyncio.gather(*later)
    assert fan.sent == [CYCLE] * 3
    assert (fan.entity.percentage, fan.entity._cycle_pos) == (33, 0)


@pytest.mark.parametrize("settle", [None, 5])
@pytest.mark.parametrize(
    ("start", "target", "old_news", "pressed"),
    [(0, 100, "off", 3), (3, 0, "on", 1), (1, 0, "on", 3)],
)
async def test_a_reading_from_before_the_first_press_changes_nothing(
    no_wait, settle, start, target, old_news, pressed  # noqa: F811
):
    """The settle window opens when the first press has gone out. What the
    plug says while it is on its way was true before it, and the fan shows
    what was asked. None is the default settle time."""
    fan = await _fan(no_wait, _device(CYCLE_ONLY, 3, True, settle=settle))
    fan.at(start, is_on=start > 0)

    def _first_only():
        if len(fan.sent) == 1:
            fan.verdict(old_news)

    _on_each_press(fan, _first_only)
    await fan.entity.async_set_percentage(target)
    assert fan.sent == [CYCLE] * pressed
    assert fan.entity.is_on is (target > 0)
    if target:
        assert fan.entity.percentage == target
    assert fan.entity._cycle_pos == (3 if target else 0)
    assert fan.entity._held_verdict is None

    # Asked again, it is there already. A count put back by the old
    # reading would press on to another speed.
    if target:
        await fan.entity.async_set_percentage(target)
    else:
        await fan.entity.async_turn_off()
    assert fan.sent == [CYCLE] * pressed


async def test_a_failed_press_opens_no_window_so_the_reading_counts(
    no_wait,  # noqa: F811
):
    fan = await _fan(no_wait, _device(off=True, settle=None))
    fan.at(1)

    async def _send(*args, **kwargs):
        fan.verdict("off")
        raise RuntimeError("no emitter")

    fan.manager.async_send_command = AsyncMock(side_effect=_send)
    with pytest.raises(RuntimeError):
        await fan.entity.async_set_percentage(100)
    assert fan.entity.is_on is False
