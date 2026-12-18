"""The card for a radio code no reader reads: its kind, not its pulses.

Until now such a code was filed by how many pulses its frame has. In a
Manchester code that count changes with the data, so one remote was
spread over a card per count, and a receiver that also hears the
lead-in never agreed with one that does not. The card is now keyed by
what kind of code it is: its coding, its unit and how many bits a press
carries.

Only a code HAIR has not filed before gets such a card. A code a reader
reads, and the 24-symbol address-first kind (EV1527, PT2262), keep the
key they have. Every code here is made up.
"""
from __future__ import annotations

import random
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_family, rf_format, rf_frames
from custom_components.hair.rf_format import Format, format_key, nearest_card, read_format
from custom_components.hair.tests.test_rf_family import _frame as _pt_frame
from custom_components.hair.tests.test_rf_family_mc64 import _bytes as _mc_bytes
from custom_components.hair.tests.test_rf_family_mc64 import _capture as _mc_capture
from custom_components.hair.tests.test_rf_family_mc64 import _frame as _mc_frame
from custom_components.hair.tests.test_rf_family_space_first import _sf_frame
from custom_components.hair.tests.test_rf_family_wistar import _frame as _ws_frame
from custom_components.hair.tests.test_rf_hear import _monitor
from custom_components.hair.tests.test_rf_rolling_pairing import _hear, _triggers


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


@pytest.fixture
def unread(monkeypatch):
    """Switch the MC64 and Wistar readers off: their frames are then
    codes no reader reads, which is what this key is for."""
    table = {
        key: spec for key, spec in rf_family.FAMILIES.items()
        if key not in ("mc64", "wistar")
    }
    monkeypatch.setattr(rf_family, "FAMILIES", table)


def _widths(pairs, *, widening=0.0, spread=0.0, seed=0, gap=12_000, sync=None):
    """Mark-first pairs as a receiver files them."""
    rng = random.Random(seed)
    out: list[int] = []
    for mark, space in ([sync] if sync else []) + list(pairs):
        out.append(round(mark * (1 + rng.uniform(-spread, spread)) + widening))
        out.append(-round(max(space * (1 + rng.uniform(-spread, spread)) - widening, 1)))
    out.append(round(pairs[0][0] + widening))  # the closing mark
    if gap:
        out.append(-gap)
    return out


def _pwm(bits, *, unit=350.0, **kwargs):
    """Pulse-width, 1:2 and 2:1, a period of three units."""
    return _widths(
        [(2 * unit, unit) if bit else (unit, 2 * unit) for bit in bits], **kwargs
    )


def _ppm(bits, *, unit=300.0, **kwargs):
    """Pulse-distance: one mark width, a space of one unit or five."""
    return _widths(
        [(unit, 5 * unit) if bit else (unit, unit) for bit in bits], **kwargs
    )


def _random_bits(n, seed):
    rng = random.Random(seed)
    return [rng.randrange(2) for _ in range(n)]


class TestPulseWidth:
    def test_its_kind(self):
        read = read_format(_pwm(_random_bits(32, 1)))
        assert (read.coding, read.bits) == ("pwm", 32)
        # The unit of a pulse-width code is its period: mark and space
        # together, which a receiver's widening of marks cancels in.
        assert read.unit_us == 1050

    def test_every_code_of_the_remote_is_one_key(self):
        keys = {format_key(_pwm(_random_bits(32, seed))) for seed in range(40)}
        assert keys == {"DEV:RF:fmt:pwm:1050:32"}

    def test_two_receivers_agree(self):
        bits = _random_bits(32, 3)
        athom = read_format(_pwm(bits, widening=20, spread=0.06, seed=1))
        rm4 = read_format(_pwm(bits, widening=60, spread=0.03, seed=2))
        assert (athom.coding, athom.bits) == (rm4.coding, rm4.bits) == ("pwm", 32)
        assert abs(athom.unit_us - rm4.unit_us) <= 0.04 * 1050

    def test_a_sync_pair_in_front_is_not_counted(self):
        frame = _pwm(_random_bits(40, 5), sync=(4800, 1500))
        assert format_key(frame) == "DEV:RF:fmt:pwm:1050:40"

    def test_another_length_is_another_kind(self):
        assert format_key(_pwm(_random_bits(36, 1))) == "DEV:RF:fmt:pwm:1050:36"


class TestPulseDistance:
    def test_its_kind(self):
        read = read_format(_ppm(_random_bits(48, 2)))
        assert (read.coding, read.bits) == ("ppm", 48)
        # Its unit is the short pair: the mark and the short space.
        assert read.unit_us == 600

    def test_every_code_is_one_key(self):
        keys = {format_key(_ppm(_random_bits(48, seed))) for seed in range(40)}
        assert keys == {"DEV:RF:fmt:ppm:600:48"}


class TestManchester:
    """The case the pulse count failed: the count follows the bits."""

    def test_the_pulse_count_moves_and_the_key_does_not(self, unread):
        frames = [_mc_frame(_mc_bytes(counter=c, button=b))
                  for c in range(0, 4000, 97) for b in (1, 2, 4)]
        counts = {len(rf_frames.canonical_edges(f)) for f in frames}
        assert len(counts) > 4
        assert {format_key(f) for f in frames} == {"DEV:RF:fmt:mc:650:64"}

    def test_a_receiver_that_hears_the_lead_in_agrees(self, unread):
        """The CC1101 hears about 118 short pulses and a long run before
        the bits, every level the other way up."""
        for counter in (1, 500, 0xFFFF):
            data = _mc_bytes(counter=counter)
            assert format_key(_mc_frame(data, preamble=118)) == "DEV:RF:fmt:mc:650:64"
            assert format_key(_mc_frame(data)) == "DEV:RF:fmt:mc:650:64"

    def test_a_receiver_whose_idle_runs_on_from_the_last_bit_agrees(self, unread):
        for counter in range(0, 64):
            frame = _mc_frame(_mc_bytes(counter=counter), idle_mark=6000)
            assert format_key(frame) == "DEV:RF:fmt:mc:650:64", counter

    def test_a_real_receivers_spread(self, unread):
        for seed in range(20):
            frame = _mc_frame(
                _mc_bytes(counter=seed * 31), spread=0.08, mark_widening=20, seed=seed,
            )
            read = read_format(frame)
            assert (read.coding, read.bits) == ("mc", 64)
            assert abs(read.unit_us - 650) <= 30

    def test_an_opening_bit_does_not_make_the_count_wobble(self, unread):
        """A Wistar frame is one opening bit and 64 more; its last half
        can run into the silence. It is 65 every time."""
        keys = {
            format_key(_ws_frame(counter=c, channel=ch, button=b))
            for c in range(0, 256, 7) for ch in (1, 3, 5) for b in (0x80, 0x40, 0x20)
        }
        assert keys == {"DEV:RF:fmt:mc:400:65"}

    def test_a_frame_that_is_not_manchester(self, unread):
        frame = _mc_frame(_mc_bytes(), broken=(20, 21, 40))
        assert format_key(frame) is None


class TestWhatKeepsItsKey:
    def test_noise_and_short_frames_have_no_kind(self):
        assert read_format(None) is None
        assert read_format([]) is None
        assert read_format([400, -400, 400, -9000]) is None
        rng = random.Random(4)
        for _ in range(200):
            noise = [rng.randrange(60, 4000) * (1 if i % 2 == 0 else -1) for i in range(60)]
            assert read_format(noise) is None

    def test_a_run_of_one_width_has_no_kind(self):
        assert read_format([300, -300] * 240 + [300]) is None

    def test_a_reader_never_raises(self):
        for frame in ([0] * 50, [1] * 51, [1, -1] * 30, [5, -5, 0, 0] * 20):
            assert read_format(frame) is None


class TestTheUnit:
    def test_the_key_holds_the_unit_to_ten_microseconds(self):
        assert Format("mc", 653, 64).key == "DEV:RF:fmt:mc:650:64"
        assert Format("mc", 656, 64).key == "DEV:RF:fmt:mc:660:64"

    def test_a_code_joins_the_card_of_its_kind_within_fifteen_percent(self):
        cards = ["DEV:RF:fmt:mc:650:64", "DEV:RF:24:h0", "DEV:RF:fmt:mc:400:65",
                 "DEV:RF:fmt:pwm:650:64", "DEV:RF:mc64:3C7E19"]
        assert nearest_card("DEV:RF:fmt:mc:680:64", cards) == "DEV:RF:fmt:mc:650:64"
        assert nearest_card("DEV:RF:fmt:mc:570:64", cards) == "DEV:RF:fmt:mc:650:64"
        # Too far, another length, another coding: a card of its own.
        assert nearest_card("DEV:RF:fmt:mc:800:64", cards) == "DEV:RF:fmt:mc:800:64"
        assert nearest_card("DEV:RF:fmt:mc:650:56", cards) == "DEV:RF:fmt:mc:650:56"
        assert nearest_card("DEV:RF:fmt:ppm:650:64", cards) == "DEV:RF:fmt:ppm:650:64"

    def test_the_nearest_of_two(self):
        cards = ["DEV:RF:fmt:mc:600:64", "DEV:RF:fmt:mc:690:64"]
        assert nearest_card("DEV:RF:fmt:mc:650:64", cards) == "DEV:RF:fmt:mc:690:64"
        assert nearest_card("DEV:RF:fmt:mc:640:64", cards) == "DEV:RF:fmt:mc:600:64"

    def test_any_other_key_is_left_alone(self):
        cards = ["DEV:RF:fmt:mc:650:64"]
        for key in ("DEV:RF:24:h0", "DEV:RF:49:h0:0123456789ab", "DEV:RF:mc64:3C7E19",
                    "DEV:RF:fmt:mc:x:64", "DEV:RF:fmt", ""):
            assert nearest_card(key, cards) == key


# ---------------------------------------------------------------------------
# Through the monitor
# ---------------------------------------------------------------------------


def _cards(store):
    return {device.fingerprint: len(device.signals) for device in store.get_all_devices()}


@pytest.mark.asyncio
class TestFiling:
    async def test_an_unread_manchester_remote_is_one_card(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        captures = [_mc_capture(_mc_bytes(counter=c, button=b))
                    for c, b in ((10, 1), (16, 1), (700, 2), (706, 4), (3000, 1))]
        await _hear(fake_hass, monitor, captures)
        assert _cards(store) == {"DEV:RF:fmt:mc:650:64": 5}

    async def test_both_receivers_share_the_card(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        # A second receiver's clock reads the unit a little off the
        # first's; the lead-in a receiver may hear in front is covered
        # above, frame by frame.
        await _hear(fake_hass, monitor, [
            _mc_capture(_mc_bytes(counter=10)),
            _mc_capture(_mc_bytes(counter=16), half=680.0),
            _mc_capture(_mc_bytes(counter=22), half=610.0, mark_widening=30),
        ])
        assert _cards(store) == {"DEV:RF:fmt:mc:650:64": 3}

    async def test_a_code_a_reader_reads_keeps_its_card(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=10))])
        assert list(_cards(store)) == ["DEV:RF:mc64:3C7E19"]

    async def test_a_fixed_code_a_reader_reads_keeps_its_card(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        frame = _sf_frame("101101001110")
        await _hear(fake_hass, monitor, [frame * 4])
        (key,) = _cards(store)
        assert not key.startswith(rf_format.PREFIX)
        assert key == rf_frames.analyze(frame * 4).device_key

    async def test_the_address_first_kind_keeps_its_card(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        frame = _pt_frame(0x950E49)
        await _hear(fake_hass, monitor, [frame * 4])
        (key,) = _cards(store)
        assert key == rf_frames.analyze(frame * 4).device_key
        assert key.count(":") == 4

    async def test_a_code_of_no_kind_keeps_the_card_it_would_have_had(self, fake_hass, unread):
        capture = _mc_capture(_mc_bytes(), broken=(20, 21, 40))
        analysis = rf_frames.analyze(capture)
        if analysis is None:
            pytest.skip("the broken frame has no body to file")
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear(fake_hass, monitor, [capture])
        assert list(_cards(store)) == [analysis.device_key]


@pytest.mark.asyncio
class TestNothingMovesOnUpgrade:
    async def test_a_row_filed_before_stays_and_a_new_code_joins_its_card(
        self, fake_hass, unread,
    ):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        old_key = rf_frames.analyze(old).device_key
        # As a build before this one filed it: by its pulse count.
        with patch.object(rf_format, "format_key", MagicMock(return_value=None)):
            await _hear(fake_hass, monitor, [old])
        assert _cards(store) == {old_key: 1}
        before = store.get_device_by_fingerprint(old_key)
        label, row = before.label, before.signals[0].id

        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16)), old])
        # The one card of its kind takes the new code.
        assert _cards(store) == {old_key: 2}
        after = store.get_device_by_fingerprint(old_key)
        (kept,) = [s for s in after.signals if s.id == row]
        assert after.label == label
        assert kept.hit_count == 2

    async def test_a_dismissed_kind_stays_dismissed_for_a_near_unit(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=10))])
        (card,) = store.get_all_devices()
        store.add_dismissed(card.fingerprint)
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16), half=680.0)])
        assert _cards(store) == {"DEV:RF:fmt:mc:650:64": 1}
