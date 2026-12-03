"""Two radio sends on one transmitter do not overlap on the air (GH #347).

Two devices on one radio transmitter, called together, put two bursts a
few milliseconds apart: the service call returns before the first burst
is done. The radio gate now holds the second send until the first send's
planned air time has passed. A send's own repeats are one burst and
never wait on each other; a send with no planned air time, and every
infrared send on one emitter, pass straight through as before.
"""
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from custom_components.hair import tx_gate
from custom_components.hair.tx_gate import gated_send

RF_SEND = Path(__file__).parent.parent / "rf_send.py"


@pytest.fixture(autouse=True)
def _fresh_gate():
    tx_gate.reset_for_test()
    yield
    tx_gate.reset_for_test()


async def _noop(hass, emitter_id, cmd):
    return None


async def _sleeps_of(*calls) -> list[float]:
    """Run the calls one after another and return what the gate slept."""
    sleeps: list[float] = []

    async def fake_sleep(s):
        sleeps.append(s)

    with patch.object(tx_gate.asyncio, "sleep", fake_sleep):
        for kwargs in calls:
            await gated_send(None, kwargs.pop("emitter"), "cmd", _noop, **kwargs)
    return sleeps


@pytest.mark.asyncio
async def test_a_second_radio_send_waits_out_the_first_ones_air():
    sleeps = await _sleeps_of(
        {"emitter": "radio_frequency.tx", "air_s": 0.5, "medium": "rf"},
        {"emitter": "radio_frequency.tx", "air_s": 0.5, "medium": "rf"},
    )
    assert len(sleeps) == 1
    assert 0.45 < sleeps[0] <= 0.5


@pytest.mark.asyncio
async def test_a_sends_own_repeats_never_wait_on_each_other():
    burst = object()
    sleeps = await _sleeps_of(*(
        {"emitter": "radio_frequency.tx", "air_s": 0.05, "medium": "rf", "burst": burst}
        for _ in range(5)
    ))
    assert sleeps == []


@pytest.mark.asyncio
async def test_the_next_send_after_a_burst_waits_for_its_last_frame():
    burst = object()
    sleeps = await _sleeps_of(
        {"emitter": "radio_frequency.tx", "air_s": 0.05, "medium": "rf", "burst": burst},
        {"emitter": "radio_frequency.tx", "air_s": 0.05, "medium": "rf", "burst": burst},
        {"emitter": "radio_frequency.tx", "air_s": 0.05, "medium": "rf", "burst": object()},
    )
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 0.05


@pytest.mark.asyncio
async def test_a_radio_send_with_no_planned_air_passes_as_before():
    sleeps = await _sleeps_of(
        {"emitter": "radio_frequency.tx", "medium": "rf"},
        {"emitter": "radio_frequency.tx", "medium": "rf"},
    )
    assert sleeps == []


@pytest.mark.asyncio
async def test_infrared_on_one_emitter_passes_as_before():
    # Spaced sends and frame repeats pace themselves on the infrared gate.
    sleeps = await _sleeps_of(
        {"emitter": "infrared.a", "air_s": 1.25},
        {"emitter": "infrared.a", "air_s": 1.25},
    )
    assert sleeps == []


@pytest.mark.asyncio
async def test_a_radio_emitter_change_keeps_todays_hold():
    sleeps = await _sleeps_of(
        {"emitter": "radio_frequency.a", "air_s": 0.06, "medium": "rf"},
        {"emitter": "radio_frequency.b", "medium": "rf"},
    )
    assert len(sleeps) == 1
    assert 0 < sleeps[0] <= max(tx_gate.EMITTER_STAGGER_GAP_S, 0.06)


@pytest.mark.asyncio
async def test_two_devices_called_together_do_not_overlap():
    """Two covers on one transmitter in one service call: both sends start
    at once, and the second keys up only after the first one's air."""
    started: list[float] = []

    async def sender(hass, emitter_id, cmd):
        started.append(time.monotonic())

    air = 0.15
    await asyncio.gather(
        gated_send(None, "radio_frequency.tx", "a", sender, air_s=air, medium="rf"),
        gated_send(None, "radio_frequency.tx", "b", sender, air_s=air, medium="rf"),
    )
    assert len(started) == 2
    assert started[1] - started[0] >= air * 0.9


def test_a_radio_send_names_its_burst():
    src = re.sub(r"\s+", " ", RF_SEND.read_text())
    assert 'air_s=per_call_air, medium="rf", burst=plan,' in src
