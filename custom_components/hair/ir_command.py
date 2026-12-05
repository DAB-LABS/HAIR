"""Adapter bridging HAIR's stored IR data to infrared_protocols.Command.

As of infrared-protocols v2.0.0 (HA 2026.5), ``get_raw_timings()`` returns
``list[int]`` with signed microsecond values (positive = mark, negative =
space).  Earlier versions (v1.x, HA 2026.4) used a ``Timing`` dataclass.
This module targets the v2.0 contract so it works on HA 2026.5+ and remains
forward-compatible.  The v1.x ESPHome emitter flattened ``Timing`` objects
to signed ints at the call site, so flat ints also work there.
"""
from __future__ import annotations

import logging

try:
    from infrared_protocols import Command
except ImportError:  # test environment without infrared_protocols
    import abc

    class Command(abc.ABC):  # type: ignore[no-redef]
        """Minimal stand-in for infrared_protocols.Command."""

        repeat_count: int
        modulation: int

        def __init__(self, *, modulation: int, repeat_count: int = 0) -> None:
            self.modulation = modulation
            self.repeat_count = repeat_count

        @abc.abstractmethod
        def get_raw_timings(self) -> list[int]:
            """Get raw timings as signed microsecond integers."""

_LOGGER = logging.getLogger(__name__)

# Pronto hex word 0 == 0x0000 means "learned / raw" format.
_PRONTO_LEARNED = 0x0000
# The unmodulated learned format. Same layout as ``0000`` -- the second
# word is still what the timing words count in -- but the emitter holds
# the LED on for the mark instead of modulating it. Devices driven
# without a carrier (some plasma displays, powerline and mains-signalled
# gear) are what it exists for.
_PRONTO_UNMODULATED = 0x0100
# Pronto frequency is encoded as 1_000_000 / (word[1] * 0.241246).
_PRONTO_FREQ_FACTOR = 0.241246


# The transmit-side trailing terminator (GH #93 -> GH #98). Two
# hardware constraints meet at the emitter: 16-bit formats (Tuya and
# ZoSung blasters behind Zigbee2MQTT) reject any timing value over
# 65,535us, so a captured Broadlink RM's ~102ms learning-timeout gap
# cannot ride out as-is (GH #93) -- while Broadlink RM4 Pro firmware
# garbles a pulse stream that does not END on a space, because every
# packet the device ever produces itself ends with that same capture
# timeout (GH #98: dead commands, one transmitting a bogus ~8ms
# trailing mark the source never contained; the RM4 Mini tolerated
# the identical stream). 0.9.8's constructor strip satisfied the
# first constraint and violated the second. A BOUNDED terminator,
# added ONLY at the transmit boundary, satisfies both: 50ms fits
# uint16 with margin, exceeds the largest interior frame gap in the
# SmartIR corpus (the Daikin 35ms), and is dead air to any receiver.
TERMINATOR_SPACE_US = 50_000


def _normalize_trailing_space(timings: list[int]) -> None:
    """End the array on a bounded space, in place.

    Oversized trailing space -> clamped to TERMINATOR_SPACE_US.
    Ends on a mark (every stripped replay, and gapless 0.9.8-era
    imports) -> a terminator space is appended. A small trailing
    space passes untouched. Empty -> no-op.
    """
    if not timings:
        return
    if timings[-1] < 0:
        if -timings[-1] > TERMINATOR_SPACE_US:
            timings[-1] = -TERMINATOR_SPACE_US
        return
    timings.append(-TERMINATOR_SPACE_US)


class TerminatedCommand(Command):
    """Transmit-boundary wrapper adding the bounded terminator.

    Wraps the command actually handed to an emitter (gated_send in
    device_manager._async_broadcast and signal_monitor's test path)
    so its timing array ends on a bounded space. Parse-side consumers
    (identity, triggers, decode, storage) construct ProntoCommand /
    RawTimingsCommand directly and are NEVER wrapped: the constructor
    strip below has been part of signal identity since 0.9.8 and must
    stay byte-stable, or every stored identity splits again.
    """

    def __init__(self, inner: Command) -> None:
        # Deliberately no super().__init__: modulation and
        # repeat_count delegate through __getattr__ below, so the
        # wrapper never has to introspect (or get ahead of) whatever
        # the inner command carries.
        self._inner = inner

    def get_raw_timings(self) -> list[int]:
        timings = list(self._inner.get_raw_timings())
        _normalize_trailing_space(timings)
        return timings

    def __getattr__(self, name: str):
        # Transparent for everything else (decoded fields, toggle
        # counters, whatever the platform or the Mirror inspects):
        # only the timing array differs from the inner command.
        return getattr(self._inner, name)


def stripped_block(timings: list[int]) -> list[int]:
    """A copy of ``timings`` with any trailing space removed.

    The unit whole-frame spacing is measured over. Most library
    encoders already end on a mark, but Sharp's ends on a -40ms space
    of its own, and a block that carried that space would put it
    INSIDE the gap and land every repeat 40ms early.
    """
    out = list(timings)
    if out and out[-1] < 0:
        out.pop()
    return out


def block_duration_us(timings: list[int]) -> int:
    """How long the stripped block occupies the air, in microseconds."""
    return sum(abs(v) for v in stripped_block(timings))


class RepeatedCommand(Command):
    """Transmit-boundary wrapper bundling whole-frame repeats.

    One timing list carrying ``count`` copies of the inner command's
    block separated by ``silence_us`` of quiet, so the spacing between
    frames is what the list says instead of what the scheduler and the
    emitter queue happen to produce. Only rows that carry a stored
    ``send_spacing_ms`` are built this way; a row without one takes the
    frame-per-call loop it always took.

    WRAPPER ORDER, and only one order is right:
    ``TerminatedCommand(RepeatedCommand(inner))``. The reverse would put
    a 50ms terminator inside every gap and silently add 50ms to each
    one. Each copy of the block is stripped before the silence goes in,
    so an encoder that ends on a space cannot overshoot either.

    Parse-side consumers (identity, triggers, decode, storage) never see
    this wrapper or the terminator; both live at the transmit boundary,
    exactly as TerminatedCommand's docstring describes.

    ``trailing_silence`` is for the seam between chunks when a platform
    cap splits one burst across several calls: the chunk ends on its own
    gap so the spacing survives the seam. Such a chunk must NOT be
    wrapped in TerminatedCommand -- _normalize_trailing_space CLAMPS a
    trailing space over 50ms down to 50ms, which would cut the seam to
    the terminator. send_plan marks those calls terminate=False and
    wraps only the last one.
    """

    def __init__(
        self,
        inner: Command,
        count: int,
        silence_us: int,
        trailing_silence: bool = False,
    ) -> None:
        # Deliberately no super().__init__, for the reason
        # TerminatedCommand gives: everything but the timing array
        # delegates to the inner command.
        self._inner = inner
        self._count = max(1, int(count))
        self._silence_us = max(0, int(silence_us))
        self._trailing_silence = bool(trailing_silence)

    def get_raw_timings(self) -> list[int]:
        block = stripped_block(self._inner.get_raw_timings())
        out = list(block)
        for _ in range(self._count - 1):
            out.append(-self._silence_us)
            out.extend(block)
        if self._trailing_silence:
            out.append(-self._silence_us)
        return out

    @property
    def planned_air_us(self) -> int:
        """Microseconds of air this call occupies, silences included."""
        block_us = block_duration_us(self._inner.get_raw_timings())
        total = self._count * block_us + (self._count - 1) * self._silence_us
        if self._trailing_silence:
            total += self._silence_us
        return total

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


class ProntoCommand(Command):
    """Wrap a Pronto hex string as an infrared_protocols.Command."""

    def __init__(
        self,
        pronto_hex: str,
        *,
        repeat_count: int = 0,
    ) -> None:
        if not isinstance(pronto_hex, str):
            # The signature says str and a .storage row can still hand
            # us an int. Raising the family every caller already catches
            # keeps a corrupt row costing itself rather than raising an
            # AttributeError out of split() and through the identity
            # layer into the catalog load.
            raise ValueError("Pronto hex must be a string")
        words = [int(w, 16) for w in pronto_hex.split()]
        if len(words) < 4:
            raise ValueError("Pronto hex too short (need at least 4 words)")

        freq_word = words[1]
        if freq_word == 0:
            raise ValueError("Pronto frequency word is zero")

        # ``0100`` IS THE SAME LAYOUT WITH NO CARRIER. The second word
        # still sets the period the timing words count in, so the maths
        # below is unchanged; what changes is that there is no carrier
        # to report, and a modulation of 0 is how that travels. Any
        # other header is the validator's business, not this class's:
        # it has always read words[1] and ignored words[0].
        self._unmodulated = words[0] == _PRONTO_UNMODULATED
        self._timebase_hz = round(
            1_000_000 / (freq_word * _PRONTO_FREQ_FACTOR)
        )
        self._frequency = 0 if self._unmodulated else self._timebase_hz
        self._period_us = freq_word * _PRONTO_FREQ_FACTOR  # microseconds per period

        burst1_pairs = words[2]
        burst2_pairs = words[3]
        total_pairs = burst1_pairs + burst2_pairs
        timing_words = words[4:]

        if len(timing_words) < total_pairs * 2:
            raise ValueError(
                f"Pronto hex declares {total_pairs} pairs but only "
                f"{len(timing_words)} timing words remain"
            )

        self._timings: list[int] = []
        for i in range(total_pairs):
            mark_periods = timing_words[i * 2]
            space_periods = timing_words[i * 2 + 1]
            mark_us = round(mark_periods * self._period_us)
            space_us = round(space_periods * self._period_us)
            self._timings.append(mark_us)
            if space_us > 0:
                self._timings.append(-space_us)

        # SmartIR trailing gap (smartir-trailing-gap.md, 4a): drop a
        # trailing space of any size before it reaches an emitter. This
        # is safe because a transmitter stops at the end of the
        # timings array regardless of what the final value is -- the
        # source formats themselves say a trailing silence is
        # meaningless on transmit. Left in place, this same value is a
        # captured Broadlink RM's ~102ms learning-mode timeout, which
        # 16-bit emitters (Tuya/ZoSung) reject outright (GH #93). A trailing
        # MARK is left untouched -- that would be a malformed code, a
        # different problem for the comb, not this strip. The transmit
        # boundary re-adds a BOUNDED trailing space after this strip
        # (GH #98, TerminatedCommand above): the strip is part of
        # signal identity and stays; the wire gets its terminator.
        if self._timings and self._timings[-1] < 0:
            self._timings.pop()

        super().__init__(
            modulation=self._frequency,
            repeat_count=repeat_count,
        )

    @property
    def timebase_hz(self) -> int:
        """The frequency the timing words count periods of.

        The same number as ``modulation`` for a modulated code. For a
        ``0100`` code it is the only one of the two that exists, and
        it is what a re-encode has to be handed so the words come back
        the width they went in at.
        """
        return self._timebase_hz

    @property
    def unmodulated(self) -> bool:
        """True for a ``0100`` code: no carrier, timings as written."""
        return self._unmodulated

    def get_raw_timings(self) -> list[int]:
        """Return signed microsecond timings (positive=mark, negative=space)."""
        return list(self._timings)


class RawTimingsCommand(Command):
    """Wrap raw microsecond timings (alternating mark/space ints)."""

    def __init__(
        self,
        raw_timings: list[int],
        *,
        frequency: int = 38000,
        repeat_count: int = 0,
    ) -> None:
        # Normalise to signed convention: positive=mark, negative=space.
        # Input may be [mark, space, mark, space] (all positive) or
        # [mark, -space, mark, -space] (already signed).
        self._timings: list[int] = []
        for i, val in enumerate(raw_timings):
            if i % 2 == 0:
                # Mark (odd index in 0-based = even position = mark)
                self._timings.append(abs(val))
            else:
                # Space
                self._timings.append(-abs(val))

        # SmartIR trailing gap (smartir-trailing-gap.md, 4a): same strip
        # as ProntoCommand above -- sniffed raw rows carry their own
        # receiver-side trailing gaps, and the same transmit-safety
        # reasoning applies (see the comment there for the full case).
        if self._timings and self._timings[-1] < 0:
            self._timings.pop()

        super().__init__(
            modulation=frequency,
            repeat_count=repeat_count,
        )

    def get_raw_timings(self) -> list[int]:
        """Return signed microsecond timings (positive=mark, negative=space)."""
        return list(self._timings)


def carrier_or_default(value: int | None, default: int = 38000) -> int:
    """The carrier to use for ``value``, defaulting only when it is absent.

    ZERO IS A CARRIER, AND IT MEANS "NO CARRIER". Every reader of a
    frequency in this integration used to spell the default as
    ``value or 38000``, which is right for ``None`` and wrong for ``0``:
    a non-modulated row (a Pronto ``0100`` code, the format that exists
    for devices driven without a carrier) came out of that expression
    modulated at 38 kHz, and the two sites on the transmit path put it
    on the air that way. Import phase 1 replaces all of them with this,
    so a zero survives every hop and only a missing value defaults.

    The transmit path then refuses rather than lying: see
    ``send_plan.can_send_unmodulated``.
    """
    if value is None:
        return default
    return int(value)


def raw_to_pronto(
    timings: list[int],
    frequency: int = 38000,
    *,
    timebase_hz: int | None = None,
) -> str:
    """Convert signed microsecond timings to a Pronto hex string.

    This is the inverse of ``ProntoCommand``: given raw mark/space
    microsecond values and a carrier frequency, produce a Pronto hex
    string suitable for storage and fingerprinting.

    Args:
        timings: Signed microsecond values (positive=mark, negative=space).
            May also be unsigned alternating mark/space.
        frequency: Carrier frequency in Hz (default 38 kHz). **Zero means
            no carrier**: the result carries the ``0100`` header rather
            than ``0000`` and the device drives its emitter without
            modulating it.
        timebase_hz: The frequency whose period the timing words are
            counted in. Only meaningful for a non-modulated code, where
            the second word is a time base rather than a carrier; a
            modulated code counts in periods of its own carrier and this
            argument is ignored. Defaults to 38 kHz, which is what every
            ``0100`` code in circulation uses.

    Returns:
        Pronto hex string (e.g. "0000 006D 0016 0000 ...").
    """
    if not timings:
        raise ValueError("Cannot encode empty timings to Pronto hex")
    if frequency < 0:
        raise ValueError(f"Invalid carrier frequency: {frequency}")

    # A ``0100`` code has no carrier, and its second word is the time
    # base the timing words count in. Everything below is identical
    # either way: the layout of the two formats is the same and only
    # the header word and the meaning of the second word differ.
    modulated = frequency > 0
    base_hz = frequency if modulated else carrier_or_default(timebase_hz)
    if base_hz <= 0:
        raise ValueError(f"Invalid Pronto time base: {base_hz}")

    # Pronto frequency word: freq_word = 1_000_000 / (frequency * 0.241246)
    freq_word = round(1_000_000 / (base_hz * _PRONTO_FREQ_FACTOR))
    period_us = freq_word * _PRONTO_FREQ_FACTOR  # microseconds per period

    # Build mark/space pairs from raw timings.
    pairs: list[tuple[int, int]] = []
    i = 0
    while i < len(timings):
        mark_us = abs(timings[i])
        space_us = abs(timings[i + 1]) if i + 1 < len(timings) else 0
        mark_periods = round(mark_us / period_us)
        space_periods = round(space_us / period_us)
        pairs.append((mark_periods, space_periods))
        i += 2

    # Pronto format: type(0000) freq burst1_count burst2_count timing_words...
    # All pairs go into burst sequence 1; burst sequence 2 is empty.
    words: list[int] = [
        _PRONTO_LEARNED if modulated else _PRONTO_UNMODULATED,
        freq_word, len(pairs), 0,
    ]
    for mark, space in pairs:
        words.extend([mark, space])

    return " ".join(f"{w:04X}" for w in words)


def pronto_for_export(pronto: str) -> str:
    """The form of ``pronto`` to put in front of a person (GH #144).

    Stored codes end in a ZERO-LENGTH trailing space. That is
    deliberate: the constructor strip above has been part of signal
    identity since 0.9.8, and the transmit boundary re-adds a bounded
    terminator on its way to the emitter (TerminatedCommand). Nobody
    who only ever sends a code notices.

    People who COPY one do. A code lifted out of the panel and pasted
    into another tool arrives with no inter-frame gap at all, which
    reads as malformed and misbehaves against hardware whose AGC wants
    one (GH #144). So anything HAIR SHOWS a human carries the real
    terminator, and the zero-gap form stays what it always was: a
    storage detail.

    DISPLAY-TIME, NOT COPY-TIME (ruled). The panel runs in an iframe
    with no clipboard-write grant, so the copy affordance is
    select-the-textarea-and-let-the-user-press-copy, and text that is
    not displayed cannot be selected.

    The same two helpers the transmit path uses, in the same order, so
    the terminator here and the terminator on the wire can never come
    to differ. Raises what ``ProntoCommand`` raises for a code that
    will not parse; callers that show a stored code fall back to it.
    """
    command = ProntoCommand(pronto)
    timings = command.get_raw_timings()
    _normalize_trailing_space(timings)
    return raw_to_pronto(
        timings,
        frequency=command.modulation,
        timebase_hz=command.timebase_hz,
    )


def snap_pronto(pronto: str, target_frequency: int) -> str:
    """Re-encode a normalized Pronto string at a standard carrier.

    Derives the raw mark/space timings from the Pronto and re-encodes them at
    ``target_frequency`` via :func:`raw_to_pronto`, preserving the burst
    timings while correcting the carrier. The caller validates ``pronto`` and
    that ``target_frequency`` is a known standard.
    """
    raw = ProntoCommand(pronto).get_raw_timings()
    return raw_to_pronto(raw, frequency=target_frequency)


# THE PROTOCOLS WHOSE REPEAT IS A DITTO (GH #356). NEC, Apple and
# Kaseikyo append a short repeat frame, and JVC the frame without its
# leader: what a handset sends while the button stays down, never a
# second press. Most other encoders (Samsung32, Sony, Sharp, RC-5, RC-6,
# Marantz, RCA, NEC42, TDC-38) repeat by sending the WHOLE frame again,
# and a device can read that as a second press: a toggle (Eject, Menu,
# Power) then undoes itself. Whole frames are Send count's job, so the
# Ditto count stays stored on those rows and never reaches the air.
# (Nokia32 and Dyson ignore the count either way.)
#
# Kaseikyo's labels carry the frame's bit count (KASEIKYO48), so its
# family is matched the way ``protocol_decode.get_spec`` reads a
# variant: the family name followed by digits only. That rule is kept
# to the families listed in DITTO_BIT_FAMILIES, so NEC42, a family of
# its own, never reads as NEC.
#
# This is the same list the panel offers the Ditto box for
# (DITTO_PROTOCOLS and DITTO_BIT_FAMILIES in frontend/src/ir-tx-knobs.ts),
# so a box greyed out there is a count that does nothing here. A test
# keeps the two equal.
DITTO_PROTOCOLS: frozenset[str] = frozenset({"NEC", "APPLE", "JVC", "KASEIKYO"})
DITTO_BIT_FAMILIES: frozenset[str] = frozenset({"KASEIKYO"})


def takes_dittos(protocol: str | None) -> bool:
    """Does a row decoded as ``protocol`` send its Ditto count?"""
    label = (protocol or "").upper()
    if not label:
        return False
    if label in DITTO_PROTOCOLS:
        return True
    return any(
        label.startswith(family) and label[len(family):].isdigit()
        for family in DITTO_BIT_FAMILIES
    )


def build_decoded_command(
    decoded_protocol: str | None,
    decoded_address: int | None,
    decoded_command: int | None,
    *,
    repeat_count: int = 0,
    decoded_extras: dict[str, int] | None = None,
) -> Command | None:
    """Build a protocol-native Command from decoded fields, or ``None``.

    Returns a canonical-timing Command when the decoded protocol is
    registered on the rebuild tier, so transmit re-encodes clean timings
    instead of replaying captured (receiver-distorted) ones -- the
    frafall (GH #14) fix, generalized to every registered protocol in
    v0.6.0. ``decoded_extras`` carries protocol state the re-encode
    needs (RC-5/Marantz toggle, Sharp extension). Returns ``None`` when
    the protocol is unregistered, identity-only, a field is missing, or
    the library is unavailable, so the caller falls back to Pronto/raw
    replay.

    ``repeat_count`` is the row's Ditto count, and it reaches the
    encoder only for a protocol in ``DITTO_PROTOCOLS`` (GH #356). See
    that constant for why.
    """
    from .protocol_decode import build_protocol_command

    cmd = build_protocol_command(
        decoded_protocol,
        decoded_address,
        decoded_command,
        extras=decoded_extras,
    )
    if cmd is None:
        return None
    if repeat_count and takes_dittos(decoded_protocol):
        cmd.repeat_count = repeat_count
    return cmd


def build_command(
    *,
    protocol: str | None = None,
    code: str | None = None,
    raw_timings: list[int] | None = None,
    frequency: int = 38000,
    repeat_count: int = 0,
) -> Command:
    """Factory: build the right Command subclass from HAIR's stored data.

    Pronto hex is identified by ``protocol`` being "PRONTO" (case-insensitive)
    or by ``code`` starting with "0000 " (Pronto learned format marker).

    Falls back to RawTimingsCommand when raw timing ints are available.

    Raises ValueError if neither Pronto hex nor raw timings are usable.
    """
    from .const import RF_NO_FRAME_MESSAGE, RF_PROTOCOL

    if protocol == RF_PROTOCOL and not raw_timings:
        # Every radio send goes through rf_send, which refuses an empty
        # row first. This is the backstop for one that did not, so the
        # refusal says what is wrong in radio words (radio trigger fix).
        raise ValueError(RF_NO_FRAME_MESSAGE)
    is_pronto = False
    if (protocol and protocol.upper() == "PRONTO") or (
        code and (code.startswith("0000 ") or code.startswith("0100 "))
    ):
        is_pronto = True

    if is_pronto and code:
        return ProntoCommand(code, repeat_count=repeat_count)

    if raw_timings:
        return RawTimingsCommand(
            raw_timings,
            frequency=frequency,
            repeat_count=repeat_count,
        )

    raise ValueError(
        "Cannot build IR command: no Pronto hex code and no raw timings"
    )
