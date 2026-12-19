"""Recognize Remote: a rule for one button of a remote whose every
press is a different code.

The user presses the button four times, other buttons of the same remote
eight times, and the button four times more. The positions that stood
still on the button's presses, with their values, are its rule. A later
press that agrees with the rule is that button: it files on one row, and
a trigger on that row fires. The rule is for receiving only: a press it
names is a code heard on the air, and nothing sends it.

Every remote here is made up: a serial number, a button, a counter that
steps by one a press, and a "hopping" field mixed from the counter by a
made-up sum of multiplications and shifts (no real cipher).
"""
from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_family, rf_format, rf_frames, rf_learn
from custom_components.hair.const import (
    DOMAIN,
    MEDIUM_RF,
    RF_PROTOCOL,
    RF_ROLLING_CODE,
    ROLLING_SUSPECTED,
    SUSPECTED_MAX_ROWS,
    CommandCategory,
)
from custom_components.hair.models import (
    IRCommand,
    IRDevice,
    IRTrigger,
    UnknownDevice,
    UnknownSignal,
    copy_rf_signal,
)
from custom_components.hair.rf_learn import (
    COUNTER_NOT_MOVING,
    HOLDOUT_FAILED,
    LEARN_FIRST,
    LEARN_HOLDOUT,
    LEARN_MIN_OWN_BITS,
    LEARN_OTHERS,
    LEARN_SECOND,
    MIXED_FORMATS,
    NOTHING_CONSTANT,
    REMOTE_ONLY,
    TOO_FEW_PRESSES,
    Learned,
    Refused,
    Rule,
    learn,
    matches,
    rule_from_text,
)
from custom_components.hair.rf_send import SendRefusedError, plan_radio_send, rolling_row
from custom_components.hair.signal_monitor import _apply_signal_provenance, every_press_card
from custom_components.hair.storage import HAIRStore
from custom_components.hair.tests.test_radio_trigger_signal import (  # noqa: F401 (fixtures)
    _make_device,
    _remote,
    _wire,
    store,
)
from custom_components.hair.tests.test_rf_family_mc64 import _capture as _mc_capture
from custom_components.hair.tests.test_rf_format_key import (  # noqa: F401 (fixture)
    _ppm,
    _pwm,
    unread,
)
from custom_components.hair.tests.test_rf_hear import RECEIVER, _Modulation, _monitor, _state
from custom_components.hair.trigger_manager import TriggerManager

CARD = "DEV:RF:fmt:mc:650:64"
SERIAL = 0x5A3C91
NEIGHBOUR = 0x5A3D17
TAUGHT = 0x11
OTHER_BUTTONS = (0x22, 0x44, 0x88)
# A session start whose rule holds for the presses the tests make after it.
START = 0x138


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


# ---------------------------------------------------------------------------
# The made-up remotes
# ---------------------------------------------------------------------------


def _hop(counter: int, width: int = 16) -> int:
    """A made-up field that looks different on every press."""
    x = (counter * 0x9E3B + 0x1F35) & 0xFFFF
    x ^= x >> 7
    x = (x * 0x2C1D + 0x00B7) & 0xFFFF
    x ^= x >> 9
    return x & ((1 << width) - 1)


def _bytes(serial=SERIAL, button=TAUGHT, counter=0, *, hopping=True) -> list[int]:
    """Serial (24 bits), button (8), counter (16), hopping field (16)."""
    hop = _hop(counter) if hopping else 0xA55A
    return [
        serial >> 16, (serial >> 8) & 0xFF, serial & 0xFF, button,
        counter >> 8, counter & 0xFF, hop >> 8, hop & 0xFF,
    ]


def _bits(data: list[int]) -> str:
    return "".join(f"{byte:08b}" for byte in data)


def _b(serial=SERIAL, button=TAUGHT, counter=0, **kwargs) -> str:
    return _bits(_bytes(serial, button, counter, **kwargs))


def _capture(serial=SERIAL, button=TAUGHT, counter=0, **kwargs) -> list[int]:
    """A whole Manchester press as a receiver hands it over."""
    return _mc_capture(_bytes(serial, button, counter, **kwargs))


def _frame(serial=SERIAL, button=TAUGHT, counter=0, **kwargs) -> list[int]:
    """The voted frame a row of that press stores."""
    return list(rf_frames.analyze(_capture(serial, button, counter, **kwargs)).frame)


def _session(make, start=START, *, serial=SERIAL, button=TAUGHT, others=OTHER_BUTTONS,
             **kwargs):
    """The 4 + 8 + 4 presses, the counter stepping one a press."""
    first = [make(serial, button, start + i, **kwargs) for i in range(LEARN_FIRST)]
    rest = [
        make(serial, others[i % len(others)], start + LEARN_FIRST + i, **kwargs)
        for i in range(LEARN_OTHERS)
    ]
    base = start + LEARN_FIRST + LEARN_OTHERS
    second = [make(serial, button, base + i, **kwargs) for i in range(LEARN_SECOND)]
    return first, rest, second


def _counter_bit(rule: Rule, k: int) -> bool:
    """Is bit ``k`` of the counter (0 the lowest) in the rule's mask?"""
    index = 47 - k  # the counter is bits 32 to 47, first sent first
    return bool(rule.mask >> (rule.bits - 1 - index) & 1)


def _field_in_mask(rule: Rule, start: int, length: int) -> bool:
    return all(rule.mask >> (rule.bits - 1 - i) & 1 for i in range(start, start + length))


def test_the_numbers():
    assert (LEARN_FIRST, LEARN_OTHERS, LEARN_SECOND) == (4, 8, 4)
    assert LEARN_HOLDOUT == 2
    assert LEARN_MIN_OWN_BITS == 16


# ---------------------------------------------------------------------------
# Reading the bits
# ---------------------------------------------------------------------------


class TestReadBits:
    @pytest.mark.usefixtures("unread")
    def test_manchester(self):
        for counter in (0, 1, 0x1234, 0xFFFF):
            data = _bytes(counter=counter)
            fmt, bits = rf_format.read_bits(_frame(counter=counter))
            assert bits == _bits(data)
            assert fmt == rf_format.read_format(_frame(counter=counter))
            assert (fmt.coding, fmt.bits) == ("mc", 64)

    def test_pulse_width(self):
        word = [1, 0, 0, 1, 1, 1, 0, 1, 0, 0, 0, 1, 1, 0, 1, 0] * 2
        frame = _pwm(word, widening=40, spread=0.05, seed=3)
        fmt, bits = rf_format.read_bits(frame)
        assert bits == "".join(map(str, word))
        assert fmt == rf_format.read_format(frame)
        assert fmt.coding == "pwm"

    def test_pulse_distance(self):
        word = [0, 1, 1, 0, 1, 0, 0, 0, 1, 1, 1, 0] * 4
        frame = _ppm(word, spread=0.05, seed=4)
        fmt, bits = rf_format.read_bits(frame)
        assert bits == "".join(map(str, word))
        assert fmt == rf_format.read_format(frame)
        assert fmt.coding == "ppm"

    def test_no_coding_no_bits(self):
        assert rf_format.read_bits(None) is None
        assert rf_format.read_bits([500, -500, 500]) is None
        assert rf_format.read_bits([1000, -300] * 30) is None

    @pytest.mark.usefixtures("unread")
    def test_read_format_is_what_it_was(self):
        """read_bits leaves read_format and the card key as they were."""
        assert rf_format.format_key(_frame(counter=5)) == CARD
        assert rf_format.format_key(_pwm([1, 0] * 16)) == "DEV:RF:fmt:pwm:1050:32"


# ---------------------------------------------------------------------------
# Learning
# ---------------------------------------------------------------------------


class TestLearn:
    def test_four_eight_four_is_learned(self):
        result = learn(*_session(_b))
        assert isinstance(result, Learned), result
        rule = result.rule
        # The serial and the button stood still and are in the rule.
        assert _field_in_mask(rule, 0, 32)
        assert rule.value >> 32 == (SERIAL << 8) | TAUGHT
        assert result.button_bits >= 4
        assert result.presses == LEARN_FIRST + LEARN_SECOND
        # Every position that changed on the button's presses is out.
        first, _rest, second = _session(_b)
        taught = [int(b, 2) for b in first + second]
        changed = 0
        for value in taught:
            changed |= value ^ taught[0]
        assert rule.mask & changed == 0
        for k in range(4):
            assert not _counter_bit(rule, k)

    def test_the_rule_names_later_presses_of_the_button(self):
        rule = learn(*_session(_b)).rule
        assert all(matches(rule, _b(counter=START + 16 + i)) for i in range(20))

    def test_the_identity_is_stable(self):
        a = learn(*_session(_b)).rule
        b = learn(*_session(_b)).rule
        assert a == b
        assert rf_learn.fingerprint("mc", a) == rf_learn.fingerprint("mc", b)
        fp = rf_learn.fingerprint(rf_format.Format("mc", 650, 64), a)
        assert fp == f"RFL:mc-64:{a.mask:016x}-{a.value:016x}"
        assert rf_learn.is_learned(fp)
        assert rule_from_text(a.text) == a
        assert a.text == f"64:{a.mask:016x}-{a.value:016x}"

    def test_presses_with_their_kind(self):
        kind = ("mc", 64)
        first, rest, second = _session(_b)
        result = learn(
            [(kind, b) for b in first], [(kind, b) for b in rest], [(kind, b) for b in second],
        )
        assert isinstance(result, Learned)

    def test_a_pulse_width_remote(self):
        """The same rule on a pulse-width remote, read from its frames."""

        def press(serial, button, counter):
            frame = _pwm([int(c) for c in _b(serial, button, counter)][:48])
            return rf_format.read_bits(frame)[1]

        result = learn(*_session(press))
        assert isinstance(result, Learned), result
        assert _field_in_mask(result.rule, 0, 32)


class TestRefusals:
    def test_too_few_presses(self):
        first, rest, second = _session(_b)
        assert learn(first[:3], rest, second) == Refused(TOO_FEW_PRESSES)
        assert learn(first, rest[:7], second) == Refused(TOO_FEW_PRESSES)
        assert learn(first, rest, second[:3]) == Refused(TOO_FEW_PRESSES)
        assert learn([], [], []) == Refused(TOO_FEW_PRESSES)

    def test_a_held_button_is_one_press(self):
        """A held button repeats one frame: equal codes count once."""
        first, rest, second = _session(_b)
        held = [first[0], first[1], first[1], first[2]]
        assert learn(held, rest, second) == Refused(TOO_FEW_PRESSES)
        assert learn(first, rest, [second[0]] * 4) == Refused(TOO_FEW_PRESSES)
        # A code of the first sitting heard again in the second is no new press.
        assert learn(first, rest, [first[3], *second[1:]]) == Refused(TOO_FEW_PRESSES)
        assert learn(first, [rest[0]] * 8, second) == Refused(TOO_FEW_PRESSES)

    def test_a_fixed_code_is_counter_not_moving(self):
        code = _b(counter=7)
        rest = _session(_b)[1]
        assert learn([code] * 4, rest, [code] * 4) == Refused(COUNTER_NOT_MOVING)

    def test_mixed_formats(self):
        first, rest, second = _session(_b)
        assert learn(first, rest, [*second[:3], second[3][:-1]]) == Refused(MIXED_FORMATS)
        assert learn(
            [(("mc", 64), b) for b in first], [(("mc", 64), b) for b in rest],
            [(("pwm", 64), b) for b in second],
        ) == Refused(MIXED_FORMATS)
        assert learn(first, rest, [*second[:3], "01x" * 21 + "0"]) == Refused(MIXED_FORMATS)

    def test_holdout_failed(self):
        """A bit away from any changing field that held on six presses and
        moved on a held-back one: here the serial number's first bit."""
        counters = ([0x10, 0x11, 0x12, 0x13], [0x1C, 0x1D, 0x1E, 0x1F])
        first = [_b(counter=c, hopping=False) for c in counters[0]]
        second = [_b(counter=c, hopping=False) for c in counters[1][:3]]
        second.append(_b(serial=SERIAL ^ 0x800000, counter=0x1F, hopping=False))
        rest = [_b(button=OTHER_BUTTONS[i % 3], counter=0x14 + i, hopping=False)
                for i in range(8)]
        assert learn(first, rest, second) == Refused(HOLDOUT_FAILED)

    def test_a_carry_on_a_held_back_press_is_the_counters(self):
        """The counter carries into a higher bit only on a held-back press
        (0x1E to 0x20): that bit and the one carried into lie beside the
        counter's moving bits, so the rule leaves them out and the press is
        judged on the rest."""
        counters = ([0x10, 0x11, 0x12, 0x13], [0x1C, 0x1D, 0x1E, 0x20])
        first = [_b(counter=c, hopping=False) for c in counters[0]]
        second = [_b(counter=c, hopping=False) for c in counters[1]]
        rest = [_b(button=OTHER_BUTTONS[i % 3], counter=0x14 + i, hopping=False)
                for i in range(8)]
        learned = learn(first, rest, second)
        assert isinstance(learned, Learned)
        # No bit of the counter (positions 32 to 47) is in the rule.
        rule = learned.rule
        assert not any(rule.mask >> (rule.bits - 1 - i) & 1 for i in range(32, 48))
        assert not matches(learned.rule, _b(serial=NEIGHBOUR, counter=0x21, hopping=False))
        for other in OTHER_BUTTONS:
            assert not matches(learned.rule, _b(button=other, counter=0x21, hopping=False))

    def test_remote_only_when_buttons_share_everything_that_stands_still(self):
        """The button is mixed into the changing part, so what stands still
        is the remote's alone."""

        def mixed(serial, button, counter):
            hop = _hop(counter) ^ (button * 0x0101)
            return _bits([serial >> 16, (serial >> 8) & 0xFF, serial & 0xFF, 0,
                          counter >> 8, counter & 0xFF, hop >> 8, hop & 0xFF])

        assert learn(*_session(mixed, others=(2, 3, 4), button=1)) == Refused(REMOTE_ONLY)
        # Never a rule over a few hundred sessions: a bit that held still by
        # chance never passes for the button.
        verdicts = {
            type(learn(*_session(mixed, start, others=(2, 3, 4), button=1))).__name__
            for start in range(0x100, 0x400, 3)
        }
        assert verdicts == {"Refused"}

    def test_nothing_constant(self):
        """A short serial and a short button: too little stands still."""

        def short(serial, button, counter):
            return f"{serial:06b}{button:04b}{_hop(counter, 14):014b}"

        result = learn(*_session(short, 0x10, serial=5, button=1, others=(2, 3, 4)))
        assert result == Refused(NOTHING_CONSTANT)


class TestQuickPresses:
    """A counter that looks fixed because the presses came quickly."""

    def test_bits_that_had_not_moved_yet_are_not_kept(self):
        start = 0xFF0
        first, rest, second = _session(_b, start, hopping=False)
        # Within the first sitting only the two lowest bits moved.
        alone = rf_learn._still(first)
        within = Rule(64, alone, int(first[0], 2) & alone)
        assert _counter_bit(within, 2) and _counter_bit(within, 3)
        # Across both sittings, after eight other presses, they are out.
        rule = learn(first, rest, second).rule
        for k in range(4):
            assert not _counter_bit(rule, k)
        assert _field_in_mask(rule, 0, 32)

    def test_a_counter_carrying_between_the_sittings(self):
        """Quick presses on both sides of a carry: everything the carry
        moved is out, the still bits above it are in the guard band, and a
        later press past the next carries still matches."""
        start = 0xFFC
        first, rest, second = _session(_b, start, hopping=False)
        result = learn(first, rest, second)
        assert isinstance(result, Learned), result
        # The carry moved bits 0 to 12; bits 13 to 15 stood still beside
        # them and are left out with them.
        assert not any(_counter_bit(result.rule, k) for k in range(16))
        # The band reaches the serial's last bit; the button stays in.
        assert _field_in_mask(result.rule, 0, 23)
        assert _field_in_mask(result.rule, 24, 8)
        for counter in (0x1009, 0x1FFF, 0x2000, 0x8000, 0xFFFF):
            assert matches(result.rule, _b(counter=counter, hopping=False))

    def test_high_bits_still_in_each_sitting_but_moved_between(self):
        start = 0x0FC  # first 0x0FC..0x0FF, second 0x108..0x10B
        first, rest, second = _session(_b, start, hopping=False)
        for group in (first, second):
            still = rf_learn._still(group)
            assert _counter_bit(Rule(64, still, 0), 8)
        rule = learn(first, rest, second).rule
        assert not _counter_bit(rule, 8)

    def test_held_back_presses_taken_quickly_still_check(self):
        """The held-back press is the last of each sitting: a bit that
        moves only there refuses the rule (see test_holdout_failed), and
        one that never moved keeps matching."""
        start = 0x0F0
        first, rest, second = _session(_b, start, hopping=False)
        result = learn(first, rest, second)
        assert isinstance(result, Learned)
        assert matches(result.rule, first[-1]) and matches(result.rule, second[-1])


class TestNeighbour:
    def test_another_remote_of_the_same_make_never_matches(self):
        rule = learn(*_session(_b)).rule
        for counter in range(0, 0x10000, 211):
            assert not matches(rule, _b(NEIGHBOUR, TAUGHT, counter))
        for counter in range(300):
            assert not matches(rule, _b(NEIGHBOUR, TAUGHT, START + counter))

    def test_the_remotes_other_buttons_never_match(self):
        rule = learn(*_session(_b)).rule
        for button in OTHER_BUTTONS:
            for counter in range(START, START + 300):
                assert not matches(rule, _b(SERIAL, button, counter))


class TestFind:
    def test_the_stored_rule_finds_its_press(self):
        result = learn(*_session(_b))
        stored = rf_learn.record("mc", 650, result, name="Up", learned_at="t")
        assert stored["mask"] == f"{result.rule.mask:016x}"
        fp = rf_learn.record_fingerprint(stored)
        assert fp == rf_learn.fingerprint("mc", result.rule)
        assert rf_learn.find("mc", 655, _b(counter=START + 20), [stored], 0.15) == fp
        assert rf_learn.find("mc", 900, _b(counter=START + 20), [stored], 0.15) is None
        assert rf_learn.find("pwm", 650, _b(counter=START + 20), [stored], 0.15) is None
        assert rf_learn.find("mc", 650, _b(NEIGHBOUR, counter=START), [stored], 0.15) is None

    def test_two_rules_naming_one_press_name_nothing(self):
        result = learn(*_session(_b))
        stored = rf_learn.record("mc", 650, result)
        wider = dict(stored, mask=f"{0xFFFFFF << 40:016x}",
                     value=f"{SERIAL << 40:016x}")
        assert rf_learn.find("mc", 650, _b(counter=START + 20), [stored, wider], 0.15) is None
        assert rf_learn.find("mc", 650, _b(counter=START + 20), [stored, dict(stored)], 0.15)


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------


def _store_with_card(fake_hass, rows=()):
    _mon, store_ = _monitor(fake_hass)
    card = UnknownDevice(
        fingerprint=CARD, protocol=RF_PROTOCOL, source="sniffed", medium=MEDIUM_RF,
        rolling_state="none", signals=list(rows),
    )
    store_.add_device(card)
    for row in rows:
        store_.index_signal(card, row)
    return store_, card


def _row(capture) -> UnknownSignal:
    found = rf_frames.analyze(capture)
    return UnknownSignal(
        fingerprint=found.fingerprint, byte_hash=found.frame_hash, protocol=RF_PROTOCOL,
        raw_timings=list(found.frame), medium=MEDIUM_RF,
    )


@pytest.mark.usefixtures("unread")
class TestTheStore:
    def test_learn_from_rows_of_the_card(self, fake_hass):
        first, rest, second = _session(_capture)
        rows = {key: [_row(f) for f in group]
                for key, group in (("first", first), ("rest", rest), ("second", second))}
        store_, card = _store_with_card(fake_hass, [r for g in rows.values() for r in g])
        result = store_.learn_button(
            card.id, [r.id for r in rows["first"]], [r.id for r in rows["rest"]],
            [r.id for r in rows["second"]], name="Up",
        )
        assert result["success"] is True, result
        assert result["fingerprint"].startswith("RFL:mc-64:")
        assert len(card.rf_learned) == 1
        stored = card.rf_learned[0]
        assert set(stored) == {"coding", "bits", "unit_us", "mask", "value", "name",
                               "presses", "learned_at"}
        assert (stored["coding"], stored["bits"], stored["name"]) == ("mc", 64, "Up")
        assert stored["presses"] == 8
        assert stored["learned_at"]
        assert store_.learned_rules() == [stored]

    def test_learn_from_frames(self, fake_hass):
        store_, card = _store_with_card(fake_hass)
        result = store_.learn_button(card.id, *_session(_frame))
        assert result["success"] is True, result

    def test_a_refusal_stores_nothing(self, fake_hass):
        store_, card = _store_with_card(fake_hass)
        first, rest, second = _session(_frame)
        result = store_.learn_button(card.id, first[:3], rest, second)
        assert result == {"success": False, "reason": TOO_FEW_PRESSES}
        assert card.rf_learned == []

    def test_an_unreadable_press_is_mixed_formats(self, fake_hass):
        store_, card = _store_with_card(fake_hass)
        first, rest, second = _session(_frame)
        result = store_.learn_button(card.id, first, rest, [*second[:3], [900, -300] * 40])
        assert result == {"success": False, "reason": MIXED_FORMATS}

    def test_only_a_sniffed_format_card(self, fake_hass):
        _mon, store_ = _monitor(fake_hass)
        for card in (
            UnknownDevice(fingerprint="DEV:RF:mc64:3C7E19", source="sniffed", medium=MEDIUM_RF),
            UnknownDevice(fingerprint=CARD, source="manual", medium=MEDIUM_RF),
            UnknownDevice(fingerprint=CARD, source="sniffed"),
        ):
            store_.add_device(card)
            result = store_.learn_button(card.id, *_session(_frame))
            assert result["success"] is False
            assert card.rf_learned == []
        assert store_.learn_button("nope", *_session(_frame))["success"] is False

    def test_the_same_rule_twice_is_refused_and_one_is_removed(self, fake_hass):
        store_, card = _store_with_card(fake_hass)
        fp = store_.learn_button(card.id, *_session(_frame))["fingerprint"]
        again = store_.learn_button(card.id, *_session(_frame))
        assert again["success"] is False
        assert len(card.rf_learned) == 1
        assert store_.remove_learned(card.id, "RFL:nothing") is False
        assert store_.remove_learned(card.id, fp) is True
        assert card.rf_learned == []
        assert store_.learned_rules() == []

    def test_the_trim_spares_recognized_rows_and_rows_pressed_again(self, fake_hass):
        rows = [_row(_capture(button=OTHER_BUTTONS[i % 3], counter=START + i))
                for i in range(SUSPECTED_MAX_ROWS + 4)]
        recognized = _row(_capture(counter=START + 40))
        recognized.decoded_fingerprint = "RFL:mc-64:ffffffff00000000-5a3c911100000000"
        again = _row(_capture(counter=START + 41))
        again.pressed_again = True
        store_, card = _store_with_card(fake_hass, [recognized, again, *rows])
        card.rolling_state = ROLLING_SUSPECTED
        assert store_.trim_suspected(card) == 4
        assert recognized in card.signals and again in card.signals
        assert len(card.signals) == SUSPECTED_MAX_ROWS + 2

    def test_an_old_card_round_trips_as_it_was(self):
        card = UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_RF,
                             rolling_state="suspected")
        data = card.to_dict()
        assert "rf_learned" not in data
        again = UnknownDevice.from_dict(dict(data))
        assert again.rf_learned == []
        assert again.to_dict() == data

    def test_a_card_with_a_rule_round_trips(self):
        stored = rf_learn.record("mc", 650, learn(*_session(_b)), name="Up", learned_at="t")
        card = UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_RF,
                             rf_learned=[stored])
        data = card.to_dict()
        assert data["rf_learned"] == [stored]
        again = UnknownDevice.from_dict(dict(data))
        assert again.rf_learned == [stored]
        assert again.to_dict() == data
        assert "rf_learned" not in again._extra


# ---------------------------------------------------------------------------
# The monitor
# ---------------------------------------------------------------------------


class _Clock:
    def __init__(self):
        self.t = 1_000.0


async def _press(fake_hass, monitor, capture, clock, receiver=RECEIVER):
    tasks: list = []
    fake_hass.async_create_task = MagicMock(side_effect=tasks.append)
    fake_hass.states.get = MagicMock(return_value=_state(
        RECEIVER, capturing=True, capture_phase="listening", frequency_hz=433_420_000,
    ))
    signal = types.SimpleNamespace(
        timings=list(capture), frequency=None, modulation=_Modulation.OOK,
    )
    with patch("custom_components.hair.signal_monitor.time.time", return_value=clock.t), \
            patch("custom_components.hair.signal_monitor.time.monotonic",
                  return_value=clock.t), \
            patch("custom_components.hair.trigger_manager.time.monotonic",
                  return_value=clock.t):
        monitor._on_rf_signal(signal, receiver)
        while tasks:
            await tasks.pop(0)
    clock.t += 10.0


def _rig(fake_hass):
    monitor, store_ = _monitor(fake_hass)
    manager = MagicMock()
    manager.on_signal_captured = MagicMock(return_value=[])
    monitor._trigger_manager = manager
    return monitor, store_, _Clock()


async def _taught(fake_hass):
    """The session pressed through the monitor, then the button learned."""
    monitor, store_, clock = _rig(fake_hass)
    first, rest, second = _session(_capture)
    for capture in first + rest + second:
        await _press(fake_hass, monitor, capture, clock)
    card = store_.get_device_by_fingerprint(CARD)
    assert card is not None and card.rolling_state == ROLLING_SUSPECTED
    result = store_.learn_button(card.id, *_session(_frame), name="Up")
    assert result["success"] is True, result
    return monitor, store_, clock, card, result["fingerprint"]


def _learned_rows(card, fp):
    return [s for s in card.signals if s.decoded_fingerprint == fp]


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestTheMonitor:
    async def test_later_presses_file_on_one_row(self, fake_hass):
        monitor, store_, clock, card, fp = await _taught(fake_hass)
        for i in range(10):
            await _press(fake_hass, monitor, _capture(counter=START + 16 + i), clock)
        rows = _learned_rows(card, fp)
        assert len(rows) == 1
        assert rows[0].hit_count == 10
        assert rows[0].decoded_protocol is None
        assert store_.get_all_devices() == [card]

    async def test_other_buttons_still_mint_their_own_rows(self, fake_hass):
        monitor, _store, clock, card, fp = await _taught(fake_hass)
        await _press(fake_hass, monitor, _capture(counter=START + 16), clock)
        before = {s.id for s in card.signals}
        for i in range(3):
            await _press(fake_hass, monitor,
                         _capture(button=OTHER_BUTTONS[i], counter=START + 17 + i), clock)
        new = [s for s in card.signals if s.id not in before]
        assert len(new) == 3
        assert all(s.decoded_fingerprint is None for s in new)
        assert len(_learned_rows(card, fp)) == 1

    async def test_a_neighbours_remote_files_on_its_own_rows(self, fake_hass):
        monitor, _store, clock, card, fp = await _taught(fake_hass)
        for i in range(6):
            await _press(fake_hass, monitor, _capture(NEIGHBOUR, TAUGHT, START + 16 + i), clock)
        assert _learned_rows(card, fp) == []
        assert all(s.decoded_fingerprint is None for s in card.signals)

    async def test_the_mark_and_the_run_stay(self, fake_hass):
        monitor, _store, clock, card, fp = await _taught(fake_hass)
        run = list(monitor._card_runs[card.id][:1])
        hits = card.hit_count
        for i in range(6):
            await _press(fake_hass, monitor, _capture(counter=START + 16 + i), clock)
        assert card.rolling_state == ROLLING_SUSPECTED
        assert monitor._card_runs[card.id][:1] == run
        # Each press of the learned button is still a press of the card.
        assert card.hit_count == hits + 6
        row = _learned_rows(card, fp)[0]
        assert every_press_card(card, row) is False

    async def test_the_learned_row_is_never_trimmed(self, fake_hass):
        monitor, _store, clock, card, fp = await _taught(fake_hass)
        await _press(fake_hass, monitor, _capture(counter=START + 16), clock)
        for i in range(20):
            await _press(fake_hass, monitor,
                         _capture(button=OTHER_BUTTONS[i % 3], counter=START + 17 + i), clock)
        assert len(_learned_rows(card, fp)) == 1
        others = [s for s in card.signals if s.decoded_fingerprint != fp]
        assert len(others) == SUSPECTED_MAX_ROWS

    async def test_a_trigger_on_the_row_fires_on_a_new_code(self, fake_hass):
        monitor, _store, clock, card, fp = await _taught(fake_hass)
        await _press(fake_hass, monitor, _capture(counter=START + 16), clock)
        row = _learned_rows(card, fp)[0]
        hair = HAIRStore(fake_hass)
        hair._loaded = True
        trigger = IRTrigger(
            name="Up", signal_fingerprint=row.fingerprint, protocol=RF_PROTOCOL,
            byte_hash=row.byte_hash, decoded_fingerprint=row.decoded_fingerprint,
        )
        copy_rf_signal(row, trigger)
        hair.add_trigger(trigger)
        fires: list = []
        manager = TriggerManager(fake_hass, hair)
        manager.register_entity_callback(lambda tid, _data: fires.append(tid))
        monitor._trigger_manager = manager
        await _press(fake_hass, monitor, _capture(counter=START + 17), clock)
        assert fires == [trigger.id]
        await _press(fake_hass, monitor, _capture(button=0x22, counter=START + 18), clock)
        await _press(fake_hass, monitor, _capture(NEIGHBOUR, TAUGHT, START + 19), clock)
        assert fires == [trigger.id]
        await _press(fake_hass, monitor, _capture(counter=START + 20), clock)
        assert fires == [trigger.id, trigger.id]

    async def test_the_normalizer_reads_the_rules_it_is_given(self, fake_hass):
        _m, store_, _clock, _card, fp = await _taught(fake_hass)
        from custom_components.hair.signal_monitor import _normalize_rf

        rules = store_.learned_rules()
        analysis = rf_frames.analyze(_capture(counter=START + 30))
        parsed = types.SimpleNamespace(
            protocol=RF_PROTOCOL, raw_timings=list(analysis.frame), rf=analysis,
        )
        assert _normalize_rf(parsed, learned=rules).decoded_fingerprint == fp
        assert _normalize_rf(parsed).decoded_fingerprint is None
        assert _normalize_rf(parsed, learned=rules).dev_fp == CARD


# ---------------------------------------------------------------------------
# Never sent
# ---------------------------------------------------------------------------


def _command_from(row) -> IRCommand:
    command = IRCommand(
        name="Up", category=CommandCategory.CUSTOM, protocol=row.protocol,
        raw_timings=list(row.raw_timings),
    )
    _apply_signal_provenance(command, row)
    command.rf_frequency_hz = command.rf_frequency_hz or 433_920_000
    return command


async def _learned_row(fake_hass):
    """A learned row on a card whose mark is cleared, so every refusal
    below stands on the learned identity alone."""
    monitor, store_, clock, card, fp = await _taught(fake_hass)
    await _press(fake_hass, monitor, _capture(counter=START + 16), clock)
    card.rolling_state = "none"
    row = _learned_rows(card, fp)[0]
    assert not store_.suspected_row(row)
    return monitor, store_, card, row


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestNeverSent:
    async def test_the_one_check(self, fake_hass):
        _m, _store, _card, row = await _learned_row(fake_hass)
        assert rolling_row(row) is not None
        assert rolling_row(_command_from(row)) is not None
        bare = IRCommand(name="x", decoded_fingerprint="RFL:mc-64:ff-01")
        assert rolling_row(bare) is not None

    async def test_test(self, fake_hass):
        monitor, _store, _card, row = await _learned_row(fake_hass)
        fake_hass.states.get = MagicMock(return_value=_state("radio_frequency.tx"))
        result = await monitor.test_signal(row.id, "radio_frequency.tx")
        assert result["success"] is False
        assert result["code"] == RF_ROLLING_CODE

    async def test_assign(self, fake_hass):
        monitor, _store, card, row = await _learned_row(fake_hass)
        device = IRDevice(id="hd1", name="Blind")
        monitor._hair_store.get_device = MagicMock(return_value=device)
        result = await monitor.assign_signal(card.id, row.id, "hd1", "Up", "custom")
        assert result["code"] == RF_ROLLING_CODE
        assert device.commands == []

    async def test_assign_to_a_new_device(self, fake_hass):
        monitor, _store, card, row = await _learned_row(fake_hass)
        result = await monitor.assign_to_new_device(
            device_id=card.id, signal_id=row.id, device_name="Blind",
            device_type="switch", emitter_entity_ids=["radio_frequency.tx"],
            command_name="Up", command_category="custom",
        )
        assert result["code"] == RF_ROLLING_CODE

    async def test_make_a_device_from_the_card(self, fake_hass):
        monitor, _store, card, row = await _learned_row(fake_hass)
        card.signals = [row]
        device = IRDevice(id="hd1", name="Blind")
        monitor._hair_store.get_device = MagicMock(return_value=device)
        result = await monitor.copy_signals_to_device(card.id, "hd1")
        assert result["copied"] == 0
        assert result["rolling_left_out"] == 1
        assert device.commands == []

    @pytest.mark.parametrize("gone", ["row", "card", "store"])
    async def test_the_send_path(self, fake_hass, gone):
        _m, store_, card, row = await _learned_row(fake_hass)
        command = _command_from(row)
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        if gone == "row":
            card.remove_signal_by_id(row.id)
            store_.forget_signal(row)
        elif gone == "card":
            store_.remove_device(card.id)
        else:
            fake_hass.data.pop(DOMAIN, None)
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, ["radio_frequency.tx"], "Blind")
        assert err.value.code == RF_ROLLING_CODE

    async def test_the_wig_export_leaves_it_out(self, fake_hass):
        from custom_components.hair.wig_export import build_wig_from_device

        _m, _store, _card, row = await _learned_row(fake_hass)
        device = IRDevice(id="hd1", name="Blind")
        device.add_command(_command_from(row))
        build = build_wig_from_device(device)
        assert build.wig is None or build.wig.signals == []
        assert build.skipped == 1

    async def test_the_remote_make_device_door_after_the_card_is_gone(
        self, fake_hass, store,  # noqa: F811
    ):
        _m, catalog, card, row = await _learned_row(fake_hass)
        trigger = IRTrigger(
            name="Up", signal_fingerprint=row.fingerprint, protocol=RF_PROTOCOL,
            byte_hash=row.byte_hash, decoded_fingerprint=row.decoded_fingerprint,
        )
        copy_rf_signal(row, trigger)
        remote = _remote(store, trigger)
        catalog.remove_device(card.id)
        _wire(fake_hass, store, catalog)
        device, result = await _make_device(fake_hass, store, remote.id)
        assert device.commands == []
        assert result["rolling_left_out"] == 1
        # Receiving stays allowed: the trigger is kept.
        assert len(store.get_triggers_for_remote(remote.id)) == 1

    async def test_a_copied_trigger_keeps_the_identity(self, fake_hass):
        _m, _store, _card, row = await _learned_row(fake_hass)
        trigger = IRTrigger(name="Up", signal_fingerprint=row.fingerprint,
                            protocol=RF_PROTOCOL)
        copy_rf_signal(row, trigger)
        assert trigger.decoded_fingerprint == row.decoded_fingerprint
        command = IRCommand(name="Up")
        copy_rf_signal(trigger, command)
        assert rolling_row(command) is not None


# ---------------------------------------------------------------------------
# An RFL identity is no family
# ---------------------------------------------------------------------------


class TestNoFamily:
    FP = "RFL:mc-64:ffffffff00000000-5a3c911100000000"

    def test_the_readers_of_family_identities_pass_it_by(self):
        from custom_components.hair import rf_registry

        assert rf_registry.row_name(self.FP) is None
        assert rf_family.channel_button(self.FP) is None

    def test_the_monitor_does_not_take_it_for_a_rolling_remote(self, fake_hass):
        monitor, store_ = _monitor(fake_hass)
        store_.add_device(UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_RF))
        assert monitor._rolling_card_kept(self.FP, CARD) is False
        assert monitor.rolling_card_info(store_.get_device_by_fingerprint(CARD)) is None

    def test_the_websocket_pairing_check(self):
        from custom_components.hair import websocket_api as ws

        trigger = IRTrigger(name="Up", signal_fingerprint="f", decoded_fingerprint=self.FP)
        monitor = MagicMock()
        monitor.rolling_pairs.get = MagicMock(return_value=object())
        assert ws._remote_paired({"signal_monitor": monitor}, [trigger]) is False
