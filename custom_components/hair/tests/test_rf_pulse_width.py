"""Issue #406: pulse-width frames with a constant inter-pulse space.

These synthetic patterns are not actual device-control codes.
"""
from __future__ import annotations

import pytest

from custom_components.hair import rf_frames as rf
from custom_components.hair.const import RF_WINDOW_MAX_S

from . import test_rf_always_on as ao

FREQ = 433_920_000
PATTERN = "00110101" * 5 + "0"
OTHER = PATTERN[:-1] + "1"


def _frame(pattern=PATTERN, *, jitter=0):
    edges = [2400 + jitter, -240]
    for index, bit in enumerate(pattern):
        mark = 1000 if bit == "0" else 1560
        edges.extend([mark + (-1)**index * jitter, -240 + (-1)**index * (jitter // 4)])
    return edges


def test_width_frame_identity_and_jitter():
    a = rf.identity_of_frame(_frame())
    b = rf.identity_of_frame(_frame(jitter=24))
    other = rf.identity_of_frame(_frame(OTHER))
    assert a is not None and b is not None and other is not None
    assert a.fingerprint == b.fingerprint != other.fingerprint
    assert a.frame_hash == b.frame_hash != other.frame_hash
    assert a.device_key == b.device_key == other.device_key
    assert rf.analyze(_frame()) is None  # one copy does not constitute a press


def test_short_space_quantization_does_not_change_identity():
    frame = _frame()
    frame[3:12:2] = [-187, -219, -250, -281, -301]
    a = rf.identity_of_frame(_frame())
    b = rf.identity_of_frame(frame)
    assert b is not None and a.fingerprint == b.fingerprint
    assert a.frame_hash == b.frame_hash


def test_sync_mark_delimits_repeated_frames_in_one_capture():
    frame = _frame()
    heard = rf.analyze(frame + _frame(jitter=12) + frame)
    assert heard is not None
    assert heard.votes == 3
    assert heard.gap_us == 238
    assert heard.fingerprint == rf.identity_of_frame(frame).fingerprint
    assert rf.identity_of_frame(heard.frame).fingerprint == heard.fingerprint
    assert rf.analyze(frame + _frame(OTHER)) is None


@pytest.mark.parametrize("frame", [
    [1000, -240] * 41,                           # one mark width
    [1000, -240] * 40 + [1560, -240],             # one mark outlier
    [1000, -240, 1560, -240] * 4,                 # a short scrap
    _frame("0011" * 3),                          # too short
])
def test_width_noise_is_not_a_body(frame):
    assert rf.identity_of_frame(frame) is None
    assert rf.analyze(frame * 4) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("whole_burst", [False, True])
async def test_sniffer_files_two_buttons_and_deduplicates_copies(fake_hass, whole_burst):
    loop = ao.FakeLoop()
    monitor, store = ao._monitor(fake_hass, loop)
    monitor.rf_always_on.attach(ao.RID)
    monitor.rf_always_on.window(ao.RID).open("multiple", RF_WINDOW_MAX_S)
    run = ao._Run(fake_hass, loop, monitor)
    start = loop.now
    schedule = []
    for offset, pattern in ((0.0, PATTERN), (1.5, OTHER), (3.0, PATTERN)):
        frame = _frame(pattern)
        if whole_burst:
            schedule.append((start + offset, frame + _frame(pattern, jitter=12) + frame))
        else:
            schedule.extend((start + offset + i * 0.063, frame) for i in range(3))
    await run.feed(schedule, frequency=FREQ)
    devices = store.get_all_devices()
    rows = [signal for device in devices for signal in device.signals]
    assert len(devices) == 1
    assert len(rows) == 2
    assert {row.fingerprint for row in rows} == {
        rf.identity_of_frame(_frame(pattern)).fingerprint for pattern in (PATTERN, OTHER)
    }
    assert sorted(row.hit_count for row in rows) == [1, 2]
    assert all(row.rf_frequency_hz == FREQ for row in rows)
    assert all(row.rf_repeats_observed >= 2 for row in rows)


@pytest.mark.asyncio
async def test_sniffer_does_not_file_one_unconfirmed_width_frame(fake_hass):
    loop = ao.FakeLoop()
    monitor, store = ao._monitor(fake_hass, loop)
    monitor.rf_always_on.attach(ao.RID)
    monitor.rf_always_on.window(ao.RID).open("multiple", RF_WINDOW_MAX_S)
    await ao._Run(fake_hass, loop, monitor).feed([(loop.now, _frame())], frequency=FREQ)
    assert store.get_all_devices() == []
