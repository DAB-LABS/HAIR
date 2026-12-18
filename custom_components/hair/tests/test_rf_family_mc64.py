"""MC64: the 64-bit counting code of a SmartWave RE606 blind remote.

No datasheet or published description was found, so the layout is read
from presses of a SmartWave RE606 remote, which were not kept. Every
value in this file is made up.

- Manchester, a half-symbol of about 650 us: high then low is 1, low
  then high is 0. The receiver hears one high half before the first bit.
- 64 bits, 8 bytes, MSB first: byte 0 and bytes 5 and 6 never change
  (the remote's address), byte 1 is the button, bytes 2 and 3 a 16-bit
  counter in the clear, byte 4 the channel, byte 7 a checksum.
- The checksum: the sum of bytes 0 to 6, plus 0xAA, mod 256.
- Each channel keeps its own counter, which its buttons share.

The counter is read, never shown: the code is rolling for HAIR's rules,
so a captured one is never sent.
"""
from __future__ import annotations

import random

import pytest

from custom_components.hair import rf_family, rf_frames
from custom_components.hair.rf_family import (
    CERTAINTY_DECODED,
    family_of,
    rolling_family,
    rolling_identity,
)
from custom_components.hair.tests.test_rf_family import _frame as _pt_frame
from custom_components.hair.tests.test_rf_family_keeloq import _bits as _kl_bits
from custom_components.hair.tests.test_rf_family_keeloq import _word as _kl_word
from custom_components.hair.tests.test_rf_family_somfy import _frame as _somfy_frame
from custom_components.hair.tests.test_rf_family_space_first import _sf_frame

# Made up: a remote address (bytes 0, 5, 6), a channel, a button, a count.
ADDRESS = (0x3C, 0x7E, 0x19)
CHANNEL = 0x42
BUTTON = 0x01
COUNTER = 0x0123
GAP = 30_000


def _bytes(
    *, address=ADDRESS, channel=CHANNEL, button=BUTTON, counter=COUNTER,
    good_check: bool = True,
) -> list[int]:
    data = [
        address[0], button, counter >> 8, counter & 0xFF,
        channel, address[1], address[2],
    ]
    check = (sum(data) + 0xAA) & 0xFF
    if not good_check:
        check ^= 0x01
    return [*data, check]


def _frame(
    data: list[int] | None = None,
    *,
    half: float = 650.0,
    lead: bool = True,
    mark_widening: float = 0.0,
    spread: float = 0.0,
    seed: int = 0,
    gap: int | None = GAP,
    nbits: int = 64,
    broken: tuple[int, ...] = (),
    idle_mark: int | None = None,
    preamble: int = 0,
) -> list[int]:
    """One frame as HAIR files it: the lead half, the bits, the gap.

    ``idle_mark`` files it as an Athom does: no gap, and the receiver's
    idle run on from the last bit as one long mark (about 6 ms), which
    takes in the last bit's high half when it ends high.

    ``preamble`` files it as the CC1101 does with a short idle: that many
    pulses of about 300 us, a 6.8 ms run, then the bits, every level the
    other way up from the Athom's, so the bits' last high half is lost
    in the silence after them.
    """
    rng = random.Random(seed)
    data = data if data is not None else _bytes()
    bits = [(byte >> (7 - i)) & 1 for byte in data for i in range(8)][:nbits]
    levels = [1] if lead else []
    for index, bit in enumerate(bits):
        first, second = (1, 0) if bit else (0, 1)
        if index in broken:  # no edge in the middle: not Manchester
            second = first
        levels += [first, second]
    runs: list[int] = []
    for level in levels:
        if runs and (runs[-1] > 0) == bool(level):
            runs[-1] += 1 if level else -1
        else:
            runs.append(1 if level else -1)
    if runs[0] < 0:
        runs.pop(0)  # a frame starts on a mark
    if preamble:
        if runs[-1] > 0:
            runs.pop()  # the CC1101's space: lost after the frame
        widths = [round(300 * (1 + rng.uniform(-0.05, 0.05))) for _ in range(preamble)]
        widths.append(6775)
        widths += [round(abs(c) * half * (1 + rng.uniform(-spread, spread))) for c in runs]
        return [w if i % 2 == 0 else -w for i, w in enumerate(widths)]
    timed = []
    for count in runs:
        width = abs(count) * half * (1 + rng.uniform(-spread, spread))
        if count > 0:
            timed.append(round(width + mark_widening))
        else:
            timed.append(-round(max(width - mark_widening, 1)))
    if idle_mark is not None:
        if timed[-1] > 0:
            timed[-1] += idle_mark
        else:
            timed.append(idle_mark)
        return timed
    if timed[-1] < 0:
        timed.pop()  # a last low half runs into the gap
    if gap is not None:
        timed.append(-gap)
    return timed


def _capture(data: list[int] | None = None, *, repeats: int = 4, **kwargs) -> list[int]:
    """A whole press: the same frame, several times."""
    out: list[int] = []
    for _ in range(repeats):
        out += _frame(data, **kwargs)
    return out


def _fields(result) -> dict[str, str]:
    return dict(result.fields)


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


class TestTheFamily:
    def test_it_is_shown_with_its_evidence(self):
        spec = rf_family.FAMILIES["mc64"]
        assert spec.shown is True
        assert spec.name == "MC64"
        assert "SmartWave RE606" in spec.aliases
        assert "RE606" in spec.evidence

    def test_a_frame(self):
        result = family_of(_frame())
        assert result.family == "mc64"
        assert result.certainty == CERTAINTY_DECODED
        assert result.unit_us == 650
        assert _fields(result) == {
            "address": "3C7E19", "channel": "42", "button": "01",
        }

    @pytest.mark.parametrize("button", [0x01, 0x02, 0x04, 0x12, 0x13])
    def test_every_button_seen_on_the_bench(self, button):
        assert _fields(family_of(_frame(_bytes(button=button))))["button"] == f"{button:02X}"

    @pytest.mark.parametrize("last", [0, 1])
    def test_both_last_bits(self, last):
        data = _bytes()
        # Make bit 63 the wanted value with a checksum that still holds:
        # move the counter until the checksum's low bit matches.
        for counter in range(COUNTER, COUNTER + 4):
            data = _bytes(counter=counter)
            if data[7] & 1 == last:
                break
        assert data[7] & 1 == last
        assert family_of(_frame(data)).family == "mc64"

    @pytest.mark.parametrize("last", [0, 1])
    def test_as_the_athom_files_it(self, last):
        """As measured, every frame the Athom files ends in a mark of about
        6 ms: the Athom's idle, holding the last high half when the last
        bit is 0."""
        for counter in range(COUNTER, COUNTER + 4):
            data = _bytes(counter=counter)
            if data[7] & 1 == last:
                break
        frame = _frame(data, idle_mark=6000, mark_widening=20, spread=0.05)
        assert frame[-1] > 6000 if last == 0 else frame[-1] == 6000
        assert _fields(family_of(frame))["address"] == "3C7E19"
        assert rolling_identity(frame).rolling == data[2] << 8 | data[3]

    @pytest.mark.parametrize("last", [0, 1])
    @pytest.mark.parametrize("seed", range(3))
    def test_behind_the_preamble_as_the_cc1101_files_it(self, last, seed):
        """The CC1101 hears the whole transmission once its idle is short:
        about 118 pulses of 300 us, a 6.8 ms run, then the bits, its levels
        the other way up from the Athom's."""
        for counter in range(COUNTER, COUNTER + 4):
            data = _bytes(counter=counter)
            if data[7] & 1 == last:
                break
        frame = _frame(data, preamble=118, spread=0.05, seed=seed)
        assert len(frame) > 200 and frame[118] == 6775
        assert _fields(family_of(frame))["channel"] == "42"
        assert rolling_identity(frame).rolling == data[2] << 8 | data[3]
        assert len(rf_family._fitting_reads(tuple(frame))) == 1

    def test_a_preamble_with_nothing_behind_it(self):
        frame = _frame(preamble=118)[:119]
        assert family_of(frame) is None

    def test_without_the_lead_half(self):
        assert family_of(_frame(lead=False)).family == "mc64"

    @pytest.mark.parametrize("half", [560.0, 620.0, 650.0, 700.0, 760.0])
    def test_the_clock_is_read_from_the_frame(self, half):
        result = family_of(_frame(half=half))
        assert result.family == "mc64"
        assert abs(result.unit_us - half) <= 2


class TestTheRollingPart:
    def test_no_field_carries_the_counter(self):
        one = family_of(_frame(_bytes(counter=10)))
        two = family_of(_frame(_bytes(counter=0xBEEF)))
        assert one.fields == two.fields

    def test_it_is_rolling(self):
        assert rolling_family(_frame()) == "mc64"

    def test_its_identity(self):
        read = rolling_identity(_frame())
        assert read.family == "mc64"
        assert read.remote == "3C7E19-42"
        assert read.button == "01"
        assert read.rolling == COUNTER
        assert read.fingerprint == "RF:mc64:3C7E19-42:01"
        # One card for the remote, its channels and buttons as rows.
        assert read.device_key == "DEV:RF:mc64:3C7E19"

    def test_every_press_of_one_button_is_one_identity(self):
        reads = [rolling_identity(_frame(_bytes(counter=c))) for c in (5, 11, 0xFFFE)]
        assert len({r.fingerprint for r in reads}) == 1
        assert [r.rolling for r in reads] == [5, 11, 0xFFFE]

    def test_another_channel_is_another_remote_on_the_same_card(self):
        one = rolling_identity(_frame())
        other = rolling_identity(_frame(_bytes(channel=0x43)))
        assert other.remote != one.remote
        assert other.device_key == one.device_key

    def test_another_remote_is_another_card(self):
        one = rolling_identity(_frame())
        other = rolling_identity(_frame(_bytes(address=(0x3C, 0x7E, 0x1A))))
        assert other.device_key != one.device_key


class TestMeasuredReceivers:
    @pytest.mark.parametrize("seed", range(4))
    def test_the_athoms_widening_and_spread(self, seed):
        frame = _frame(mark_widening=20, spread=0.08, seed=seed)
        assert family_of(frame).family == "mc64"

    @pytest.mark.parametrize("seed", range(4))
    def test_the_rm4_pros_widening(self, seed):
        frame = _frame(mark_widening=60, spread=0.05, seed=seed)
        assert family_of(frame).family == "mc64"


class TestHairFilesTheFrame:
    def test_a_whole_press_votes_a_frame_that_reads_as_mc64(self):
        analysis = rf_frames.analyze(_capture())
        assert analysis is not None
        assert family_of(analysis.frame).family == "mc64"
        assert rolling_identity(analysis.frame).remote == "3C7E19-42"


class TestRefusals:
    def test_a_bad_checksum(self):
        assert family_of(_frame(_bytes(good_check=False))) is None
        assert rolling_family(_frame(_bytes(good_check=False))) is None

    @pytest.mark.parametrize("nbits", [48, 56, 72])
    def test_another_length(self, nbits):
        data = [*_bytes(), 0x5A]
        assert family_of(_frame(data, nbits=nbits)) is None

    @pytest.mark.parametrize("index", [0, 17, 40])
    def test_a_bit_with_no_middle_edge(self, index):
        assert family_of(_frame(broken=(index,))) is None

    def test_a_width_of_three_halves(self):
        frame = _frame()
        frame[10] = 1950 if frame[10] > 0 else -1950
        assert family_of(frame) is None

    @pytest.mark.parametrize("half", [300.0, 1200.0])
    def test_a_clock_out_of_range(self, half):
        assert family_of(_frame(half=half)) is None


class TestEveryShapeRefusesTheOthers:
    @pytest.mark.parametrize("seed", range(3))
    def test_mc64_is_read_by_its_shape_only(self, seed):
        frame = _frame(mark_widening=20, spread=0.08, seed=seed)
        assert len(rf_family._fitting_reads(tuple(frame))) == 1

    @pytest.mark.parametrize("seed", range(3))
    def test_the_other_families_are_not_mc64(self, seed):
        for frame in (
            _pt_frame(0x950E49, seed=seed, short_spread=0.2),
            _sf_frame("101000111110", seed=seed, short_spread=0.2),
            _kl_word(_kl_bits(), seed=seed, short_spread=0.2),
            _somfy_frame(spread=0.1, seed=seed),
        ):
            assert rf_family._mc64(tuple(frame)) is None
