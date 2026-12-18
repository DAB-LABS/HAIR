"""Wistar RE30x: the frame of a Wistar blind remote, built and read back.

Published for the one-channel WSRE1101N in the README of
github.com/bricodx/wistar-volet-mqtt (MIT; facts only, no code), and
read from presses of a five-channel remote, measured and not kept.
Every remote number in this file is made up, except the README's own
worked example, which uses a number it calls fictitious.

- Manchester, a half-symbol of about 400 us: carrier then silence is 1.
- One opening bit, always 1, then 8 bytes, the first bit sent first.
- Byte 0 is K, a CRC-8 (polynomial 0x07, start 0) over the channel
  mask, the button, the two address bytes, the channel byte and byte 6
  as sent. Bytes 1 to 5 are those five values, each xor K. Byte 6 is
  the counter xor the button xor the channel byte, not mixed with K.
  Byte 7 is K again.
- A one-channel remote sends a channel mask of 0 and a channel byte of
  0xFF; a five-channel remote one bit per channel and the channel
  counted from 0 (5 for all), and sets the button's lowest bit.
- The counter is eight bits and goes up by one a press. (The README
  counts the same byte downward: it leaves the channel byte out.)
"""
from __future__ import annotations

import itertools

import pytest

from custom_components.hair import rf_wistar
from custom_components.hair.rf_wistar import (
    BUTTON_DOWN,
    BUTTON_PAIR,
    BUTTON_STOP,
    BUTTON_UP,
    FIVE_CHANNEL,
    ONE_CHANNEL,
    Press,
)

# The README's worked example: address 0x5A3CFF, up, its counter 0x24.
README_BYTES = bytes.fromhex("4e4ece1472b1a44e")
# Made up.
ADDRESS = 0x2D91


class TestTheCheck:
    def test_crc8_of_nothing_is_zero(self):
        assert rf_wistar.crc8(b"") == 0

    def test_crc8_matches_the_standard_check_value(self):
        # CRC-8 with polynomial 0x07 and no reflection: "123456789" is 0xF4.
        assert rf_wistar.crc8(b"123456789") == 0xF4

    def test_a_leading_zero_leaves_it_unchanged(self):
        # Why one rule serves both remotes: a one-channel remote's mask is 0.
        assert rf_wistar.crc8(bytes([0, 1, 2, 3])) == rf_wistar.crc8(bytes([1, 2, 3]))


class TestThePublishedExample:
    def test_it_unpacks(self):
        press = rf_wistar.unpack(README_BYTES)
        assert press == Press(
            address=0x5A3C, mask=0x00, button=0x80, channel=0xFF, counter=0xDB
        )

    def test_its_counter_is_the_readmes_seen_from_the_other_side(self):
        # The README's N is byte 6 xor the button; HAIR also takes the
        # channel byte out, which for 0xFF is the complement.
        assert rf_wistar.unpack(README_BYTES).counter == 0x24 ^ 0xFF

    def test_it_packs_back_to_the_same_bytes(self):
        assert rf_wistar.pack(rf_wistar.unpack(README_BYTES)) == README_BYTES

    def test_the_one_channel_dialect_builds_it(self):
        press = rf_wistar.own_press(ONE_CHANNEL, 0x5A3C, None, BUTTON_UP, 0xDB)
        assert rf_wistar.pack(press) == README_BYTES


class TestPackAndUnpack:
    @pytest.mark.parametrize("counter", [0, 1, 0x7F, 0x80, 0xFE, 0xFF])
    @pytest.mark.parametrize("button", [BUTTON_UP, BUTTON_STOP, BUTTON_DOWN, BUTTON_PAIR])
    def test_every_press_reads_back(self, counter, button):
        for dialect, channel in ((ONE_CHANNEL, None), (FIVE_CHANNEL, 1), (FIVE_CHANNEL, 5)):
            press = rf_wistar.own_press(dialect, ADDRESS, channel, button, counter)
            assert rf_wistar.unpack(rf_wistar.pack(press)) == press

    def test_the_first_and_last_byte_are_the_check(self):
        data = rf_wistar.pack(rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 2, BUTTON_UP, 9))
        assert data[0] == data[7]

    def test_one_flipped_bit_is_refused(self):
        data = bytearray(
            rf_wistar.pack(rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 2, BUTTON_UP, 9))
        )
        for index in range(8):
            for bit in range(8):
                broken = bytearray(data)
                broken[index] ^= 1 << bit
                assert rf_wistar.unpack(bytes(broken)) is None, (index, bit)

    def test_the_wrong_length_is_refused(self):
        assert rf_wistar.unpack(README_BYTES[:7]) is None
        assert rf_wistar.unpack(README_BYTES + b"\x00") is None

    def test_the_counter_wraps_at_eight_bits(self):
        assert rf_wistar.next_counter(0xFF) == 0
        assert rf_wistar.next_counter(0x10) == 0x11


class TestTheDialects:
    def test_five_channel_sets_a_mask_bit_and_counts_from_zero(self):
        for channel in range(1, 6):
            press = rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, channel, BUTTON_UP, 0)
            assert press.mask == 1 << (channel - 1)
            assert press.channel == channel - 1

    def test_five_channel_sets_the_buttons_lowest_bit(self):
        press = rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 1, BUTTON_STOP, 0)
        assert press.button == BUTTON_STOP | 0x01

    def test_one_channel_has_no_mask_and_a_channel_byte_of_ff(self):
        press = rf_wistar.own_press(ONE_CHANNEL, ADDRESS, None, BUTTON_DOWN, 0)
        assert (press.mask, press.channel, press.button) == (0x00, 0xFF, BUTTON_DOWN)

    @pytest.mark.parametrize("channel", [0, 6, None])
    def test_five_channel_refuses_a_channel_it_does_not_have(self, channel):
        with pytest.raises(ValueError):
            rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, channel, BUTTON_UP, 0)

    @pytest.mark.parametrize("address", [-1, 0x10000])
    def test_an_address_outside_sixteen_bits_is_refused(self, address):
        with pytest.raises(ValueError):
            rf_wistar.own_press(ONE_CHANNEL, address, None, BUTTON_UP, 0)

    def test_an_unknown_dialect_or_button_is_refused(self):
        with pytest.raises(ValueError):
            rf_wistar.own_press("six_channel", ADDRESS, 1, BUTTON_UP, 0)
        with pytest.raises(ValueError):
            rf_wistar.own_press(ONE_CHANNEL, ADDRESS, None, 0x10, 0)


class TestTheFrameOnTheAir:
    def test_a_frame_is_an_opening_one_and_sixty_four_bits(self):
        halves = rf_wistar.frame_halves(README_BYTES)
        assert len(halves) == 130
        assert halves[:2] == [1, 0]
        bits = [halves[i] for i in range(2, 130, 2)]
        assert bytes(
            int("".join(map(str, bits[8 * i: 8 * i + 8])), 2) for i in range(8)
        ) == README_BYTES

    def test_every_bit_has_an_edge_in_the_middle(self):
        halves = rf_wistar.frame_halves(README_BYTES)
        assert all(halves[i] != halves[i + 1] for i in range(0, 130, 2))

    def test_the_timings_start_on_a_mark_and_alternate(self):
        timings = rf_wistar.frame_timings(README_BYTES)
        assert timings[0] > 0
        assert all((a > 0) != (b > 0) for a, b in itertools.pairwise(timings))
        assert {abs(t) for t in timings} <= {rf_wistar.HALF_US, 2 * rf_wistar.HALF_US}
        assert sum(abs(t) for t in timings) == 130 * rf_wistar.HALF_US

    def test_the_timings_read_back(self):
        for dialect, channel in ((ONE_CHANNEL, None), (FIVE_CHANNEL, 3)):
            for counter in (0, 0x55, 0xAA, 0xFF):
                press = rf_wistar.own_press(dialect, ADDRESS, channel, BUTTON_DOWN, counter)
                timings = rf_wistar.frame_timings(rf_wistar.pack(press))
                assert rf_wistar.read_frame(timings) == press

    def test_a_press_is_a_lead_in_and_four_copies(self):
        press = rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 1, BUTTON_UP, 7)
        data = rf_wistar.pack(press)
        timings = rf_wistar.press_timings(data)
        frame = rf_wistar.frame_timings(data)
        lead = timings[: rf_wistar.LEAD_HALVES]
        # A square wave that ends on carrier, then the pause, then the frame.
        assert len(lead) % 2 == 1
        assert all(abs(t) == rf_wistar.HALF_US for t in lead)
        assert lead[0] > 0 and lead[-1] > 0
        assert timings[rf_wistar.LEAD_HALVES] == -rf_wistar.LEAD_GAP_US
        longs = [i for i, t in enumerate(timings) if t <= -rf_wistar.FRAME_GAP_US]
        assert len(longs) == rf_wistar.COPIES == 4
        assert timings[-1] < 0  # ends in silence
        # Each copy is the frame, its last low half run into the pause.
        start = rf_wistar.LEAD_HALVES + 1
        for end in longs:
            copy = timings[start:end + 1]
            assert rf_wistar.read_frame(copy) == press
            assert [abs(t) for t in copy[: len(frame) - 1]] == [abs(t) for t in frame[:-1]]
            start = end + 1

    def test_a_press_never_sends_a_long_press(self):
        # Eight or more copies is a long press, which moves a blind to
        # its favourite position on Stop.
        with pytest.raises(ValueError):
            rf_wistar.press_timings(README_BYTES, copies=8)
        with pytest.raises(ValueError):
            rf_wistar.press_timings(README_BYTES, copies=0)

    def test_the_whole_press_reads_back_as_hair_hears_it(self):
        press = rf_wistar.own_press(ONE_CHANNEL, ADDRESS, None, BUTTON_STOP, 0x42)
        timings = rf_wistar.press_timings(rf_wistar.pack(press))
        assert rf_wistar.read_frame(timings) == press


class TestReadingARealReceiversFrame:
    def _heard(self, press, *, half=400.0, widen=0.0, tail=6300):
        timings = rf_wistar.frame_timings(rf_wistar.pack(press))
        out = []
        for t in timings:
            scale = abs(t) / rf_wistar.HALF_US
            width = scale * half + (widen if t > 0 else -widen)
            out.append(round(width) if t > 0 else -round(width))
        if out[-1] < 0:
            out[-1] -= tail
        else:
            out.append(-tail)
        return out

    @pytest.mark.parametrize("half", [370.0, 400.0, 430.0])
    @pytest.mark.parametrize("widen", [-30.0, 0.0, 30.0])
    def test_a_stretched_or_widened_frame_reads(self, half, widen):
        press = rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 4, BUTTON_UP, 0x99)
        assert rf_wistar.read_frame(self._heard(press, half=half, widen=widen)) == press

    def test_a_frame_at_another_speed_is_not_one(self):
        press = rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 4, BUTTON_UP, 0x99)
        assert rf_wistar.read_frame(self._heard(press, half=650.0)) is None

    def test_a_frame_with_a_missing_bit_is_not_one(self):
        press = rf_wistar.own_press(FIVE_CHANNEL, ADDRESS, 4, BUTTON_UP, 0x99)
        heard = self._heard(press)
        assert rf_wistar.read_frame(heard[2:]) is None
        assert rf_wistar.read_frame([]) is None
        assert rf_wistar.read_frame(None) is None

    def test_a_frame_that_opens_on_a_zero_is_not_one(self):
        # The same bytes with the opening bit sent as 0: silence, then
        # carrier, so the receiver's frame starts one half late.
        timings = rf_wistar.frame_timings(README_BYTES)
        if timings[0] > rf_wistar.HALF_US:
            late = [timings[0] - rf_wistar.HALF_US, *timings[1:]]
        else:
            late = timings[2:]
        assert rf_wistar.read_frame(late) is None
