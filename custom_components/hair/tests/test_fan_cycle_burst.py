"""A speed cycle's burst of presses ends, whatever moves the count.

A power sensor's "off" puts the count back to its start. With no settle
window it can arrive between two presses, and a burst that pressed until
the count reached the target then had no end.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from .test_fan_speed_cycle import (  # noqa: F401
    CYCLE,
    POWER,
    REAL_SLEEP,
    _device,
    _fan,
    no_wait,
)

ENOUGH = 40
CYCLE_ONLY = {"speed_cycle": "Speed Cycle"}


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
