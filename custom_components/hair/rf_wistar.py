"""Wistar RE30x: the frame of a Wistar blind remote, built and read.

SPEC TABLE: Wistar RE30x
========================

Sources: the README of github.com/bricodx/wistar-volet-mqtt (MIT),
which describes the one-channel WSRE1101N; and presses of a five-channel
WSRE302, measured and not kept. Facts only, no code taken. Every
value in the tests is made up, except the README's own worked example.

| Fact | Wistar RE30x |
|---|---|
| Radio | OOK, 433.92 MHz |
| Coding | Manchester, a half-symbol of about 400 us |
| Bit | carrier then silence is 1, silence then carrier is 0 |
| Before the bits | about 440 alternating half-symbols ending on carrier,
  then about 4.06 ms of silence |
| Frame | one opening bit, always 1, then 8 bytes, the first bit sent first |
| Copies | 4 for a short press, about 6.19 ms apart; 8 or more is a long press |
| Byte 0 | K: a CRC-8 (polynomial 0x07, start 0, no reflection) over the
  channel mask, the button, the address high and low bytes, the channel
  byte and byte 6 as sent |
| Byte 1 | K xor the channel mask |
| Byte 2 | K xor the button |
| Bytes 3, 4 | K xor the remote's address, high byte first |
| Byte 5 | K xor the channel byte |
| Byte 6 | the counter xor the button xor the channel byte; not mixed with K |
| Byte 7 | K again |
| Buttons | 0x80 up, 0x40 stop, 0x20 down, 0xA0 up and down together |
| One channel | mask 0, channel byte 0xFF |
| Five channels | mask one bit per channel (0x1F all), channel byte 0 to 4
  (5 all), the button's lowest bit set |
| Counter | eight bits, up by one a press, one for the whole remote |

What follows (derived): K changes with the counter and is mixed into
bytes 1 to 5, so every byte of the frame moves on every press; inside
one frame K cancels and the fields are plain. There is no key. The
README counts byte 6 xor the button downward: that is this counter's
complement, because a one-channel remote's channel byte is 0xFF. The
code is rolling for HAIR's rules, so a captured one is never sent; this
module builds a frame only from a remote number and fields it is given,
and nothing in HAIR sends one.

Not known: whether a motor checks the counter, and the five-channel
remote's code for up and down together (built here as the one-channel
code with the lowest bit set, as its other buttons are).
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median

FREQUENCY_HZ = 433_920_000
HALF_US = 400
# A receiver's half-symbol, for a frame to be read as this family.
HALF_BAND_US = (300.0, 480.0)
_ONE_HALF = (0.6, 1.45)
_TWO_HALVES = (1.55, 2.5)
# Anything this long is not a bit: the pause before a frame, or after it.
_LONG_US = 2500.0

LEAD_HALVES = 439
LEAD_GAP_US = 4060
FRAME_GAP_US = 6190
COPIES = 4
# Eight copies or more is a long press.
_LONG_PRESS_COPIES = 8

BUTTON_UP = 0x80
BUTTON_STOP = 0x40
BUTTON_DOWN = 0x20
BUTTON_PAIR = 0xA0  # up and down together
_BUTTONS = frozenset({BUTTON_UP, BUTTON_STOP, BUTTON_DOWN, BUTTON_PAIR})

ONE_CHANNEL = "one_channel"
FIVE_CHANNEL = "five_channel"
DIALECTS = (ONE_CHANNEL, FIVE_CHANNEL)
_ONE_CHANNEL_BYTE = 0xFF
_FIVE_CHANNEL_FLAG = 0x01
_BITS = 64
_HALVES = 2 * (_BITS + 1)


@dataclass(frozen=True)
class Press:
    """One frame's fields, as they are once K is taken out."""

    address: int
    mask: int
    button: int
    channel: int
    counter: int


def crc8(data: bytes | bytearray | list[int]) -> int:
    """CRC-8, polynomial 0x07, start 0, no reflection, no final xor."""
    crc = 0
    for byte in data:
        crc ^= byte & 0xFF
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def next_counter(counter: int) -> int:
    """The counter of the press after this one."""
    return (counter + 1) & 0xFF


def pack(press: Press) -> bytes:
    """The eight bytes of a press."""
    byte6 = (press.counter ^ press.button ^ press.channel) & 0xFF
    fields = [
        press.mask & 0xFF, press.button & 0xFF,
        (press.address >> 8) & 0xFF, press.address & 0xFF,
        press.channel & 0xFF,
    ]
    k = crc8([*fields, byte6])
    return bytes([k, *(k ^ value for value in fields), byte6, k])


def unpack(data: bytes | bytearray | list[int] | None) -> Press | None:
    """The press eight bytes carry, or None when the check fails."""
    if data is None or len(data) != 8:
        return None
    k = data[0]
    if data[7] != k:
        return None
    mask, button, high, low, channel = (k ^ value for value in data[1:6])
    if crc8([mask, button, high, low, channel, data[6]]) != k:
        return None
    return Press(
        address=high << 8 | low, mask=mask, button=button, channel=channel,
        counter=data[6] ^ button ^ channel,
    )


# The buttons as a one-channel remote sends them; a five-channel remote
# sets the lowest bit. Up and down together is left out: a press that
# rare can wait for a second copy.
_PLAIN_BUTTONS = frozenset({BUTTON_UP, BUTTON_STOP, BUTTON_DOWN})
_ALL_CHANNELS = 0x05
_ALL_MASK = 0x1F


def sensible(press: Press) -> bool:
    """Do a press's fields agree with each other as a remote sends them?

    - one channel: channel byte 0xFF, mask 0, a button with the lowest
      bit clear;
    - five channels: channel byte 0 to 4 with that channel's mask bit,
      or 5 with all five bits, and a button with the lowest bit set;
    - the button is up, stop or down.

    A frame whose CRC-8 happens to pass after damage almost never meets
    all of these, so one copy of a press is trusted only when it does.
    """
    flag = press.button & _FIVE_CHANNEL_FLAG
    if press.button & ~_FIVE_CHANNEL_FLAG & 0xFF not in _PLAIN_BUTTONS:
        return False
    if press.channel == _ONE_CHANNEL_BYTE:
        return press.mask == 0 and not flag
    if 0 <= press.channel < _ALL_CHANNELS:
        mask = 1 << press.channel
    elif press.channel == _ALL_CHANNELS:
        mask = _ALL_MASK
    else:
        return False
    return press.mask == mask and bool(flag)


def trusted_alone(timings: list[int] | tuple[int, ...] | None) -> bool:
    """Is one copy of this frame enough: it reads, and its fields are
    ``sensible``?"""
    press = read_frame(timings)
    return press is not None and sensible(press)


def own_press(
    dialect: str, address: int, channel: int | None, button: int, counter: int
) -> Press:
    """A press built from a remote number and fields given here.

    ``channel`` is 1 to 5 for a five-channel remote and None for a
    one-channel one. ``button`` is one of the four button codes.
    """
    if dialect not in DIALECTS:
        raise ValueError(f"unknown dialect: {dialect}")
    if not 0 <= address <= 0xFFFF:
        raise ValueError("the address is sixteen bits")
    if button not in _BUTTONS:
        raise ValueError("unknown button")
    if not 0 <= counter <= 0xFF:
        raise ValueError("the counter is eight bits")
    if dialect == ONE_CHANNEL:
        return Press(address, 0x00, button, _ONE_CHANNEL_BYTE, counter)
    if channel is None or not 1 <= channel <= 5:
        raise ValueError("a five-channel remote has channels 1 to 5")
    return Press(
        address, 1 << (channel - 1), button | _FIVE_CHANNEL_FLAG, channel - 1, counter
    )


def frame_halves(data: bytes | bytearray | list[int]) -> list[int]:
    """A frame as half-symbol levels: the opening 1, then the bits."""
    halves = [1, 0]
    for byte in data:
        for shift in range(7, -1, -1):
            halves += [1, 0] if (byte >> shift) & 1 else [0, 1]
    return halves


def _runs(halves: list[int], half: int) -> list[int]:
    runs: list[int] = []
    for level in halves:
        if runs and (runs[-1] > 0) == bool(level):
            runs[-1] += half if level else -half
        else:
            runs.append(half if level else -half)
    return runs


def frame_timings(data: bytes | bytearray | list[int], half: int = HALF_US) -> list[int]:
    """One frame as signed microseconds, marks positive, with no pause."""
    return _runs(frame_halves(data), half)


def press_timings(
    data: bytes | bytearray | list[int], *, copies: int = COPIES, half: int = HALF_US
) -> list[int]:
    """A whole short press: the lead-in, then the frame ``copies`` times.

    Never a long press: eight copies or more is refused.
    """
    if not 1 <= copies < _LONG_PRESS_COPIES:
        raise ValueError("a short press is 1 to 7 copies")
    timings = [half if index % 2 == 0 else -half for index in range(LEAD_HALVES)]
    timings.append(-LEAD_GAP_US)
    frame = frame_timings(data, half)
    for _ in range(copies):
        timings += frame
        if timings[-1] < 0:
            timings[-1] -= FRAME_GAP_US
        else:
            timings.append(-FRAME_GAP_US)
    return timings


def _halves_of(width: float, half: float) -> int | None:
    ratio = width / half
    if _ONE_HALF[0] <= ratio <= _ONE_HALF[1]:
        return 1
    if _TWO_HALVES[0] <= ratio <= _TWO_HALVES[1]:
        return 2
    return None


def read_frame(timings: list[int] | tuple[int, ...] | None) -> Press | None:
    """The press a receiver's frame carries, or None.

    ``timings`` alternate mark and space from a mark. A lead-in and
    earlier copies are skipped: the bits read are the ones after the
    last pause, not counting a pause that ends the capture.
    """
    if not timings:
        return None
    edges = [abs(int(value)) for value in timings]
    longs = [index for index, width in enumerate(edges[:-1]) if width > _LONG_US]
    start = longs[-1] + 1 if longs else 0
    # After a pause (a space) comes a mark; a frame filed alone starts on one.
    if start % 2:
        return None
    edges = edges[start:]
    if len(edges) < _BITS:
        return None
    shortest = min(edges)
    half = median(width for width in edges if width <= _ONE_HALF[1] * shortest)
    if not HALF_BAND_US[0] <= half <= HALF_BAND_US[1]:
        return None
    # A long last run is the silence after the frame, run on from the
    # last bit's low half when the bit is a 1.
    if edges[-1] > _TWO_HALVES[1] * half:
        edges = edges[:-1]
    levels: list[int] = []
    level = 1
    for width in edges:
        count = _halves_of(width, half)
        if count is None:
            return None
        levels += [level] * count
        level ^= 1
    if len(levels) == _HALVES - 1:
        levels.append(1 - levels[-1])
    if len(levels) != _HALVES or levels[:2] != [1, 0]:
        return None
    bits: list[int] = []
    for first, second in zip(levels[2::2], levels[3::2], strict=True):
        if first == second:
            return None
        bits.append(first)
    return unpack(
        bytes(int("".join(map(str, bits[8 * i: 8 * i + 8])), 2) for i in range(8))
    )
