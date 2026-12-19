"""Recognize Remote: a session that learns a marked card's buttons from
the order they are pressed.

Every remote here is made up (``test_rf_learn``): a serial number, a
button, a counter that steps by one a press, and a "hopping" field mixed
from the counter by a made-up sum (no real cipher).
"""
from __future__ import annotations

import statistics
import types
from functools import partial
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hair import rf_learn, rf_recognize
from custom_components.hair.const import (
    DOMAIN,
    EVENT_RECOGNIZE_UPDATED,
    EVENT_SIGNAL_UPDATED,
    MEDIUM_RF,
    RECOGNIZE_IDLE_S,
    RF_PROTOCOL,
    RF_RECOGNIZED_ROW,
    RF_ROLLING_CODE,
    ROLLING_NONE,
    ROLLING_SUSPECTED,
)
from custom_components.hair.models import (
    IRCommand,
    IRTrigger,
    UnknownDevice,
    copy_rf_signal,
)
from custom_components.hair.rf_learn import (
    LEARN_MIN_OWN_BITS,
    SCOPE_REMOTE,
    TOO_FEW_PRESSES,
    Learned,
    Refused,
    learn,
    learn_alone,
    matches,
)
from custom_components.hair.rf_recognize import (
    FOREIGN_PRESS,
    ROUND_RETRY,
    STATUS_NOT_RECOGNIZED,
    STATUS_RECOGNIZED,
    STATUS_TIMED_OUT,
    foreign_presses,
)
from custom_components.hair.rf_send import SendRefusedError, plan_radio_send, rolling_row
from custom_components.hair.storage import HAIRStore
from custom_components.hair.tests.test_decoded_tx_consistency import _make_connection
from custom_components.hair.tests.test_radio_trigger_signal import (  # noqa: F401 (fixture)
    _make_device,
    store,
)
from custom_components.hair.tests.test_rf_format_key import unread  # noqa: F401 (fixture)
from custom_components.hair.tests.test_rf_hear import RECEIVER, _Modulation, _state
from custom_components.hair.tests.test_rf_learn import (  # noqa: F401 (fixture)
    CARD,
    NEIGHBOUR,
    SERIAL,
    _b,
    _capture,
    _Clock,
    _command_from,
    _fresh_caches,
    _hop,
    _rig,
)
from custom_components.hair.trigger_manager import TriggerManager

OTHER_RECEIVER = "radio_frequency.attic_receiver"
BUTTONS = (0x11, 0x22, 0x44, 0x88, 0x18)


# ---------------------------------------------------------------------------
# The flow on bits alone: what a session hands the engine
# ---------------------------------------------------------------------------


def _flow(buttons, start, *, serial=SERIAL, hopping=True):
    """Round 1 then round 2, four presses of each button in order, the
    counter stepping one a press. Returns the presses in order as
    ``(button index, bits)`` and the next counter."""
    presses = []
    counter = start
    for _round in (1, 2):
        for i, button in enumerate(buttons):
            for _ in range(4):
                presses.append((i, _b(serial, button, counter, hopping=hopping)))
                counter += 1
    return presses, counter


def _judge(presses, i, n):
    """The session's judgement of button ``i``: the foreign check, then
    the engine (``rf_recognize.Recognizer._judge``)."""
    flagged = foreign_presses([b for _i, b in presses], [j for j, _b in presses])
    own_idx = [k for k, (j, _b) in enumerate(presses) if j == i]
    if any(k in flagged for k in own_idx):
        return Refused(FOREIGN_PRESS)
    own = [presses[k][1] for k in own_idx]
    groups = [
        [b for k, (j, b) in enumerate(presses) if j == g and k not in flagged]
        for g in range(n) if g != i
    ]
    others = [b for group in groups for b in group]
    if n == 1:
        return learn_alone(own[:4], own[4:])
    if not others:
        return Refused(TOO_FEW_PRESSES)
    return learn(own[:4], others, own[4:], groups=groups)


def _standard(button, start, other, *, hopping=True):
    """The engine's own 4 + 8 + 4, the other button pressed between."""
    first = [_b(SERIAL, button, start + k, hopping=hopping) for k in range(4)]
    rest = [_b(SERIAL, other, start + 4 + k, hopping=hopping) for k in range(8)]
    second = [_b(SERIAL, button, start + 12 + k, hopping=hopping) for k in range(4)]
    return learn(first, rest, second), start + 16


def _wrong(rule, button, others, end, *, hopping=True, later=300):
    """Presses a rule names that are not its button's: the remote's other
    buttons and a neighbour's remote of the same kind."""
    wrong = 0
    for k in range(later):
        for other in others:
            wrong += matches(rule, _b(SERIAL, other, end + k, hopping=hopping))
        wrong += matches(rule, _b(NEIGHBOUR, button, end + k, hopping=hopping))
    for counter in range(0, 0x10000, 509):
        wrong += matches(rule, _b(NEIGHBOUR, button, counter, hopping=hopping))
    return wrong


def _life(rule, button, end, *, hopping=True):
    """Presses of the button after the session until the first its rule
    does not name."""
    for k in range(400):
        if not matches(rule, _b(SERIAL, button, end + k, hopping=hopping)):
            return k
    return 400


class TestTwoButtons:
    """A two-button remote gives each button four presses of the other
    between its sittings and four after, where the engine was made for
    eight between. Measured against the engine's own 4 + 8 + 4."""

    STARTS = range(0, 0xFFF0, 257)
    A, B = 0x11, 0x22

    @pytest.mark.parametrize("hopping", [True, False])
    def test_no_rule_names_another_button_or_a_neighbour(self, hopping):
        made = 0
        for start in self.STARTS:
            presses, end = _flow((self.A, self.B), start, hopping=hopping)
            for i, (button, other) in enumerate(((self.A, self.B), (self.B, self.A))):
                result = _judge(presses, i, 2)
                if isinstance(result, Learned):
                    made += 1
                    assert _wrong(result.rule, button, (other,), end, hopping=hopping) == 0
        assert made > len(self.STARTS) // 2

    @pytest.mark.parametrize("hopping", [True, False])
    def test_against_eight_between(self, hopping):
        """Neither way names a wrong press. The two-button way makes
        somewhat fewer rules, and they hold for fewer of the presses after:
        a button's presses span twelve presses, not sixteen, so more of a
        counter in the clear is in its rule."""
        tally = {"standard": [0, 0, 0, []], "two": [0, 0, 0, []]}
        for start in self.STARTS:
            result, end = _standard(self.A, start, self.B, hopping=hopping)
            line = tally["standard"]
            if isinstance(result, Learned):
                line[0] += 1
                line[2] += _wrong(result.rule, self.A, (self.B,), end, hopping=hopping)
                line[3].append(_life(result.rule, self.A, end, hopping=hopping))
            else:
                line[1] += 1
            presses, end = _flow((self.A, self.B), start, hopping=hopping)
            for i, button in enumerate((self.A, self.B)):
                result = _judge(presses, i, 2)
                line = tally["two"]
                if isinstance(result, Learned):
                    line[0] += 1
                    other = self.B if button == self.A else self.A
                    line[2] += _wrong(result.rule, button, (other,), end, hopping=hopping)
                    line[3].append(_life(result.rule, button, end, hopping=hopping))
                else:
                    line[1] += 1
        standard, two = tally["standard"], tally["two"]
        assert standard[2] == 0 and two[2] == 0
        made_standard = standard[0] / (standard[0] + standard[1])
        made_two = two[0] / (two[0] + two[1])
        assert made_two > made_standard - 0.2
        life_standard = sorted(standard[3])[len(standard[3]) // 2]
        life_two = sorted(two[3])[len(two[3]) // 2]
        assert life_two <= life_standard

    def test_more_buttons_put_more_presses_between(self):
        """With three buttons or more, a button's sittings are as far
        apart as the engine's own, or further."""
        for n in (3, 5):
            presses, _end = _flow(BUTTONS[:n], 0x200)
            own = [k for k, (j, _b) in enumerate(presses) if j == 0]
            assert own[4] - own[3] - 1 >= 8


# ---------------------------------------------------------------------------
# How long a rule keeps naming its button
# ---------------------------------------------------------------------------


def _word(serial, button, counter, *, hopping, lsb):
    """A made-up press as bits: serial (24), button (8), counter (16, sent
    either end first), then the hopping field (16), or a fixed word in its
    place for the plain-counter remote."""
    counter &= 0xFFFF
    sent = int(f"{counter:016b}"[::-1], 2) if lsb else counter
    hop = _hop(counter) if hopping else 0xA55A
    return f"{(serial << 40) | (button << 32) | (sent << 16) | hop:064b}"


def _short_word(serial, button, counter, *, hopping, lsb):
    """A made-up press with a 12-bit serial right beside the counter:
    button (8), serial (12), counter (16, either end first), hopping
    field (16)."""
    counter &= 0xFFFF
    sent = int(f"{counter:016b}"[::-1], 2) if lsb else counter
    hop = _hop(counter) if hopping else 0xA55A
    serial &= 0xFFF
    return f"{(button << 44) | (serial << 32) | (sent << 16) | hop:052b}"


_LIFE_CAP = 1000
_LIFE_BUTTONS = (0x11, 0x22, 0x44)


def _lifetime(flow, *, hopping, lsb, starts=range(0, 0xFFF0, 1031),
              buttons=None, make=_word):
    """For each start, the rules a flow makes and how many later presses
    each keeps naming its button (up to ``_LIFE_CAP``), with the wrong
    presses it names: the remote's other buttons over the next 300
    presses, a neighbour's remote of the same make over the next 300 and
    across its whole counter. Returns (rules made, tries, lifetimes,
    wrong). ``buttons`` are the remote's button codes, ``make`` its
    press."""
    word = partial(make, hopping=hopping, lsb=lsb)
    codes = _LIFE_BUTTONS if buttons is None else buttons
    made = tries = wrong = 0
    lives: list[int] = []
    for start in starts:
        if flow == "4+8+4":
            a, b = codes[:2]
            first = [word(SERIAL, a, start + k) for k in range(4)]
            rest = [word(SERIAL, b, start + 4 + k) for k in range(8)]
            second = [word(SERIAL, a, start + 12 + k) for k in range(4)]
            results = [(learn(first, rest, second), a, (b,), start + 16)]
        else:
            n = {"one button": 1, "two buttons": 2, "three buttons": 3,
                 "four buttons": 4, "ten buttons": 10}[flow]
            buttons = codes[:n]
            presses, counter = [], start
            for _round in (1, 2):
                for i, button in enumerate(buttons):
                    for _ in range(4):
                        presses.append((i, word(SERIAL, button, counter)))
                        counter += 1
            results = [
                (_judge(presses, i, n), button,
                 tuple(b for b in buttons if b != button), counter)
                for i, button in enumerate(buttons)
            ]
        for result, button, others, end in results:
            tries += 1
            if not isinstance(result, Learned):
                continue
            made += 1
            mask, value = result.rule.mask, result.rule.value

            def names(bits, mask=mask, value=value):
                return int(bits, 2) & mask == value

            life = 0
            while life < _LIFE_CAP and names(word(SERIAL, button, end + life)):
                life += 1
            lives.append(life)
            for k in range(300):
                wrong += sum(names(word(SERIAL, o, end + k)) for o in others)
                wrong += names(word(NEIGHBOUR, button, end + k))
            wrong += sum(names(word(NEIGHBOUR, button, c)) for c in range(0, 0x10000, 509))
    return made, tries, lives, wrong


_FLOWS = ("4+8+4", "one button", "two buttons", "three buttons")
_REMOTES = [
    pytest.param(False, False, id="plain-msb"),
    pytest.param(False, True, id="plain-lsb"),
    pytest.param(True, False, id="hopping-msb"),
    pytest.param(True, True, id="hopping-lsb"),
]
# Share of tries that make a rule, per remote kind and flow (measured).
# The tries that make none are sessions in which the counter carries
# across many bits at once, which the foreign-press guard reads as
# another remote's presses.
_MADE = {
    False: {"4+8+4": 1.0, "one button": 0.94, "two buttons": 0.95, "three buttons": 0.98},
    True: {"4+8+4": 1.0, "one button": 0.92, "two buttons": 0.95, "three buttons": 0.98},
}
# The same without the guard band (measured): a held-back press on which
# the counter carries then fails the holdout, and a bit of the hopping
# field that held still by chance is in the rule.
_MADE_WITHOUT_BAND = {
    False: {"4+8+4": 0.8, "one button": 0.8, "two buttons": 0.7, "three buttons": 0.79},
    True: {"4+8+4": 0.45, "one button": 0.48, "two buttons": 0.5, "three buttons": 0.45},
}


class TestLifetime:
    """A rule on a remote that sends a counter in the clear: the counter's
    high bits stand still through the session, and in the rule they
    would stop it naming its button at the next carry. The guard band
    (``rf_learn.LEARN_GUARD_BAND``) leaves them out."""

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    @pytest.mark.parametrize("flow", _FLOWS)
    def test_with_the_band(self, flow, hopping, lsb):
        made, tries, lives, wrong = _lifetime(flow, hopping=hopping, lsb=lsb)
        assert wrong == 0
        assert made / tries >= _MADE[hopping][flow] - 0.02
        assert statistics.median(lives) == _LIFE_CAP
        surviving = sum(life >= _LIFE_CAP for life in lives) / len(lives)
        # The engine's own 4+8+4 has no grouping of the other presses, so a
        # hopping bit at the frame's end that held still by chance can pass
        # for the button field: 28 of 29 there. A session passes its
        # buttons' groups.
        assert surviving >= (0.95 if flow == "4+8+4" else 1.0)

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    @pytest.mark.parametrize("flow", _FLOWS)
    def test_without_the_band(self, flow, hopping, lsb, monkeypatch):
        """What the band is for: without it the same rules name their
        button for a handful of presses."""
        monkeypatch.setattr(rf_learn, "LEARN_GUARD_BAND", 0)
        made, tries, lives, wrong = _lifetime(flow, hopping=hopping, lsb=lsb)
        assert wrong == 0
        assert made / tries >= _MADE_WITHOUT_BAND[hopping][flow] - 0.02
        assert statistics.median(lives) <= 10
        assert sum(life >= _LIFE_CAP for life in lives) == 0

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    def test_a_wider_band_eats_the_serial(self, hopping, lsb, monkeypatch):
        """A band of 24 reaches past the button into the serial number on
        the side a counter sent least significant bit first lies. Without
        the remote floor a rule then names the neighbour's remote (why the
        band is 12); with it, such a rule is refused."""
        assert rf_learn.LEARN_GUARD_BAND == 12
        monkeypatch.setattr(rf_learn, "LEARN_GUARD_BAND", 24)
        starts = range(0, 0xFFF0, 4099)
        wrong = sum(
            _lifetime(flow, hopping=hopping, lsb=lsb, starts=starts)[3] for flow in _FLOWS
        )
        assert wrong == 0
        monkeypatch.setattr(rf_learn, "LEARN_MIN_REMOTE_BITS", 0)
        wrong = sum(
            _lifetime(flow, hopping=hopping, lsb=lsb, starts=starts)[3] for flow in _FLOWS
        )
        assert (wrong > 0) is (lsb and not hopping)


# ---------------------------------------------------------------------------
# Buttons that differ in one or two bits
# ---------------------------------------------------------------------------

ONE_HOT = (0x01, 0x02, 0x04)
BINARY = (0x00, 0x01, 0x02, 0x03)
_FEW_BITS = [
    pytest.param("one-hot-2", ONE_HOT[:2], "two buttons", id="one-hot-2"),
    pytest.param("one-hot-3", ONE_HOT, "three buttons", id="one-hot-3"),
    pytest.param("binary-4", BINARY, "four buttons", id="binary-4"),
]
# Share of tries that make a rule in a session (measured).
_FEW_MADE = {
    (False, "one-hot-2"): 0.95, (False, "one-hot-3"): 0.98, (False, "binary-4"): 0.99,
    (True, "one-hot-2"): 0.95, (True, "one-hot-3"): 0.98, (True, "binary-4"): 0.99,
}


TEN = tuple(range(10))


class TestTenButtons:
    """Ten buttons coded as binary numbers 0 to 9: the most a session asks
    for."""

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    def test_a_sweep(self, hopping, lsb):
        made, tries, lives, wrong = _lifetime(
            "ten buttons", hopping=hopping, lsb=lsb, buttons=TEN,
            starts=range(0, 0xFFF0, 4099),
        )
        assert wrong == 0
        # Rules made out of 160 tries (16 starts, ten buttons each).
        assert tries == 160
        assert made == _TEN_MADE[(hopping, lsb)]
        assert sum(life >= _LIFE_CAP for life in lives) == len(lives)


_TEN_MADE = {(False, False): 160, (False, True): 160, (True, False): 160, (True, True): 160}


def _aligned_session(serial, n, first, *, lsb, hopping=False):
    """A session of ``n`` buttons (one-hot up to eight, binary 1 to
    ``n`` beyond), its first press at counter ``first``: each button's
    judgement, Learned or the refusal's reason."""
    codes = [1 << i for i in range(n)] if n <= 8 else list(range(1, n + 1))
    presses, counter = [], first
    for _round in (1, 2):
        for i in range(n):
            for _ in range(4):
                presses.append((i, _word(serial, codes[i], counter, hopping=hopping, lsb=lsb)))
                counter += 1
    return [
        "ok" if isinstance(result, Learned) else result.reason
        for result in (_judge(presses, i, n) for i in range(n))
    ]


class TestTheCounterLinesUpWithTheSittings:
    """Four presses a sitting and a plain counter: a session whose first
    press is at counter 1 mod 4 holds back, as the last press of every
    sitting, the press where the counter carries into its third bit. The
    held-back presses then differ in bits that stood still over the six
    the rule is built from, all of them in the counter's still high part
    beside its moving bits. Every alignment, mod 4, 8 and 16, is
    recognized. A bit of a hopping field that held still by chance over
    the six and moved on a held-back press lies inside the changing run,
    and is left out the same way."""

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    @pytest.mark.parametrize("n", [2, 3, 4, 5, 10])
    def test_every_alignment(self, n, hopping, lsb):
        serials = [0x6B2D47, 0x13A5F1, 0xC0FFEE, 0x2468AC, 0x5A5A5A]
        failed = {}
        for offset in range(16):
            for serial in serials:
                got = _aligned_session(serial, n, 0x0400 + offset, lsb=lsb, hopping=hopping)
                if any(reason != "ok" for reason in got):
                    failed[(offset, serial)] = got
        assert failed == {}

    def test_the_held_back_press_is_where_the_counter_carries(self):
        # Counter 1, 2, 3 then 4: the fourth sets the third bit, which the
        # first three held at 0.
        assert [(c >> 2) & 1 for c in (0x401, 0x402, 0x403, 0x404)] == [0, 0, 0, 1]


class TestFewButtonBits:
    """Buttons coded one-hot, or as two binary bits, differ from each other
    in one or two positions. A session knows which press was which
    button, so a position this button holds and another button holds at
    the other value tells them apart; two such positions are enough."""

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    @pytest.mark.parametrize(("key", "buttons", "flow"), _FEW_BITS)
    def test_a_session_recognizes_them(self, key, buttons, flow, hopping, lsb):
        made, tries, lives, wrong = _lifetime(
            flow, hopping=hopping, lsb=lsb, buttons=buttons,
        )
        assert wrong == 0
        assert made / tries >= _FEW_MADE[(hopping, key)] - 0.02
        assert made / tries > 0.4
        assert statistics.median(lives) == _LIFE_CAP
        assert sum(life >= _LIFE_CAP for life in lives) == len(lives)

    @pytest.mark.parametrize(("hopping", "lsb"), _REMOTES)
    def test_the_engines_own_flow_wants_four(self, hopping, lsb):
        """Without the session's grouping, the other presses are one
        heap: four positions where some other press differs. Kept at four
        there; the session always groups."""
        made, _tries, _lives, wrong = _lifetime(
            "4+8+4", hopping=hopping, lsb=lsb, buttons=ONE_HOT,
        )
        assert wrong == 0
        assert made == 0
        assert rf_learn.LEARN_MIN_BUTTON_BITS == 4

    def test_the_numbers(self):
        assert rf_learn.LEARN_MIN_GROUP_BUTTON_BITS == 2
        assert rf_learn.LEARN_MIN_REMOTE_BITS == 16


# ---------------------------------------------------------------------------
# What is left of the remote
# ---------------------------------------------------------------------------


class TestTooLittleRemote:
    """A 12-bit serial right beside a counter sent least significant bit
    first is all inside the guard band. What is left would tell the
    buttons apart but not this remote from a neighbour's."""

    @pytest.mark.parametrize("flow", ["two buttons", "three buttons", "4+8+4"])
    def test_no_rule_and_never_a_neighbour(self, flow):
        made, tries, _lives, wrong = _lifetime(
            flow, hopping=True, lsb=True, make=_short_word,
        )
        assert tries and made == 0
        assert wrong == 0

    def test_the_reason(self):
        reasons = set()
        for start in range(0, 0x4000, 257):
            presses, counter = [], start
            for _round in (1, 2):
                for i, button in enumerate(_LIFE_BUTTONS[:2]):
                    for _ in range(4):
                        presses.append((i, _short_word(SERIAL, button, counter,
                                                        hopping=True, lsb=True)))
                        counter += 1
            reasons |= {_judge(presses, i, 2) for i in range(2)}
        assert not any(isinstance(r, Learned) for r in reasons)

    def test_the_reason_when_the_buttons_take_the_rest(self):
        """An 8-bit serial and 16-bit button codes that differ everywhere:
        what tells the buttons apart is most of the rule, and the 8 bits
        left cannot tell this remote from a neighbour's."""

        def press(button, counter):
            return f"{0x5A:08b}{button:016b}{_hop(counter):016b}{_hop(counter + 7):016b}"

        reasons = set()
        for start in range(0, 0x4000, 257):
            presses, counter = [], start
            for _round in (1, 2):
                for i, button in enumerate((0x00FF, 0xFF00)):
                    for _ in range(4):
                        presses.append((i, press(button, counter)))
                        counter += 1
            reasons |= {_judge(presses, i, 2) for i in range(2)}
        assert Refused(rf_learn.TOO_LITTLE_REMOTE) in reasons
        assert not any(isinstance(r, Learned) for r in reasons)


class TestTooLittleOfTheSerial:
    """A 24-bit serial, a counter sent least significant bit first right
    after it, then three one-hot buttons in four bits: the guard band
    takes 12 bits of the serial, and 13 positions that are not the
    buttons' are left, under ``LEARN_MIN_REMOTE_BITS``. Not recognized:
    a lower floor would let a neighbour's remote match now and then."""

    @staticmethod
    def _press(button, counter):
        counter &= 0xFFFF
        sent = int(f"{counter:016b}"[::-1], 2)
        return f"{SERIAL:024b}{sent:016b}{button:04b}"

    def test_never_recognized(self):
        reasons = set()
        for start in range(0, 0x8000, 263):
            presses, counter = [], start
            for _round in (1, 2):
                for i, button in enumerate(ONE_HOT):
                    for _ in range(4):
                        presses.append((i, self._press(button, counter)))
                        counter += 1
            reasons |= {_judge(presses, i, 3) for i in range(3)}
        assert not any(isinstance(r, Learned) for r in reasons)
        assert Refused(rf_learn.TOO_LITTLE_REMOTE) in reasons
        assert rf_learn.LEARN_MIN_REMOTE_BITS == 16


# ---------------------------------------------------------------------------
# One button: the remote
# ---------------------------------------------------------------------------


class TestOneButton:
    def test_the_engine_needs_others_for_a_button(self):
        presses, _end = _flow((0x11,), 0x300)
        bits = [b for _i, b in presses]
        assert learn(bits[:4], [], bits[4:]) == Refused(TOO_FEW_PRESSES)

    def test_a_rule_that_names_the_remote(self):
        made = 0
        for start in range(0x100, 0x900, 37):
            presses, end = _flow((0x11,), start)
            bits = [b for _i, b in presses]
            result = learn_alone(bits[:4], bits[4:])
            if not isinstance(result, Learned):
                continue
            made += 1
            assert result.scope == SCOPE_REMOTE
            assert result.button_bits == 0
            assert result.rule.size >= LEARN_MIN_OWN_BITS
            assert _wrong(result.rule, 0x11, (), end) == 0
            stored = rf_learn.record("mc", 650, result)
            assert stored["scope"] == SCOPE_REMOTE
            fp = rf_learn.record_fingerprint(stored)
            assert fp.endswith(":remote") and rf_learn.is_learned(fp)
            assert rf_learn.find("mc", 650, bits[-1], [stored], 0.15) == fp
        assert made > 10

    def test_the_same_checks(self):
        presses, _end = _flow((0x11,), 0x300)
        bits = [b for _i, b in presses]
        assert learn_alone(bits[:3], bits[4:]) == Refused(TOO_FEW_PRESSES)
        assert learn_alone([bits[0]] * 4, [bits[0]] * 4) == Refused(
            rf_learn.COUNTER_NOT_MOVING
        )
        assert learn_alone(bits[:4], [*bits[4:7], bits[7][:-1]]) == Refused(
            rf_learn.MIXED_FORMATS
        )

    def test_a_button_rule_is_stored_as_it_was(self):
        presses, _end = _flow((0x11, 0x22), _good_start((0x11, 0x22)) + 5)
        result = _judge(presses, 0, 2)
        assert isinstance(result, Learned) and result.scope is None
        stored = rf_learn.record("mc", 650, result)
        assert "scope" not in stored
        assert not rf_learn.record_fingerprint(stored).endswith(":remote")


# ---------------------------------------------------------------------------
# Another remote's presses
# ---------------------------------------------------------------------------


class TestForeignPresses:
    def test_a_clean_session_rarely_has_one(self):
        flagged = sessions = 0
        for start in range(0, 0xFFF0, 131):
            for n in (1, 2, 3, 5):
                presses, _end = _flow(BUTTONS[:n], start)
                sessions += 1
                flagged += bool(foreign_presses(
                    [b for _i, b in presses], [i for i, _b in presses]
                ))
        # The changing part of a frame, or a counter carrying at the very
        # start or end of a session, can look like one now and then; it
        # only costs a button its recognition.
        assert flagged / sessions < 0.1

    def test_a_neighbour_press_anywhere_is_found(self):
        for start in range(0x40, 0x4000, 397):
            for n in (1, 2, 3):
                presses, _end = _flow(BUTTONS[:n], start)
                for k in range(1, len(presses) - 1):
                    i = presses[k][0]
                    mixed = list(presses)
                    mixed[k] = (i, _b(NEIGHBOUR, BUTTONS[i], 0x8000 + start + k))
                    found = foreign_presses([b for _i, b in mixed], [j for j, _b in mixed])
                    assert k in found

    @pytest.mark.parametrize("hopping", [True, False])
    def test_never_a_wrong_recognition(self, hopping):
        """One press of a neighbour's remote, at any place in the session:
        a button is recognized only by a rule that names neither the
        neighbour's buttons nor the remote's other buttons."""
        made = 0
        for start in range(0x40, 0x8000, 1031):
            for n in (1, 2, 3):
                presses, end = _flow(BUTTONS[:n], start, hopping=hopping)
                for k in range(len(presses)):
                    i = presses[k][0]
                    mixed = list(presses)
                    mixed[k] = (i, _b(NEIGHBOUR, BUTTONS[i], 0x8000 + start + k,
                                      hopping=hopping))
                    for j in range(n):
                        result = _judge(mixed, j, n)
                        if not isinstance(result, Learned):
                            continue
                        made += 1
                        others = [b for b in BUTTONS[:n] if b != BUTTONS[j]]
                        assert _wrong(result.rule, BUTTONS[j], others, end,
                                      hopping=hopping, later=60) == 0
        assert made > 0


# ---------------------------------------------------------------------------
# The session through the monitor
# ---------------------------------------------------------------------------


class _Remote:
    """A made-up remote whose counter steps one a press."""

    def __init__(self, serial=SERIAL, counter=0x200):
        self.serial = serial
        self.counter = counter

    def press(self, button):
        capture = _capture(self.serial, button, self.counter)
        self.counter += 1
        return capture


async def _press(fake_hass, monitor, capture, clock, receiver=RECEIVER, advance=10.0):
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
    clock.t += advance


def _good_start(buttons, *, at=0x200):
    """The first counter from ``at`` where the session on bits recognizes
    every button and the next press of each is named by its rule (the
    made-up remote's counter is in the clear, so some starts give rules
    that the next carry ends)."""
    n = len(buttons)
    for start in range(at, at + 4000):
        presses, end = _flow(buttons, start + 5)
        results = [_judge(presses, i, n) for i in range(n)]
        if not all(isinstance(r, Learned) for r in results):
            continue
        if not all(matches(r.rule, _b(SERIAL, b, end + k))
                   for r, b in zip(results, buttons, strict=True) for k in range(3)):
            continue
        return start
    raise AssertionError("no start")


async def _marked(fake_hass, remote, buttons=BUTTONS):
    """A card marked "suspected" by five presses of the remote."""
    monitor, store_, clock = _rig(fake_hass)
    for k in range(5):
        await _press(fake_hass, monitor, remote.press(buttons[k % len(buttons)]), clock)
    card = store_.get_device_by_fingerprint(CARD)
    assert card is not None and card.rolling_state == ROLLING_SUSPECTED
    return monitor, store_, clock, card


async def _round(fake_hass, monitor, clock, remote, buttons):
    for button in buttons:
        for _ in range(4):
            await _press(fake_hass, monitor, remote.press(button), clock)


async def _session(fake_hass, buttons, *, start=None):
    """A marked card and a whole session on it, recognized. Returns the
    recognized remote's own card."""
    start = _good_start(buttons) if start is None else start
    remote = _Remote(counter=start)
    monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
    assert monitor.recognize.start(card.id, clock.t, buttons=len(buttons)) is None
    await _round(fake_hass, monitor, clock, remote, buttons)
    await _round(fake_hass, monitor, clock, remote, buttons)
    return monitor, store_, clock, _own_card(store_), remote


def _own_card(store_, n=0):
    """The ``n``-th recognized remote's card, oldest first."""
    from custom_components.hair.rf_format import is_recognized_key

    cards = sorted(
        (c for c in store_.get_all_devices() if is_recognized_key(c.fingerprint)),
        key=lambda c: c.first_seen,
    )
    return cards[n]


def _state_of(monitor, card, clock):
    return monitor.recognize.state(card.id, clock.t)


def _last_result(monitor, store_, card, clock):
    """A finished session's result: on the kind's card for a session that
    recognized nothing, else on the newest recognized remote's card."""
    result = _state_of(monitor, card, clock)["result"]
    if result is not None:
        return result
    from custom_components.hair.rf_format import is_recognized_key

    own = [c for c in store_.get_all_devices() if is_recognized_key(c.fingerprint)]
    newest = max(own, key=lambda c: c.first_seen)
    return _state_of(monitor, newest, clock)["result"]


def _rows(card, fp):
    return [s for s in card.signals if s.decoded_fingerprint == fp]


def _bits_of(row):
    from custom_components.hair.rf_format import read_bits

    return read_bits(row.raw_timings)[1]


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestTheSession:
    async def test_the_order_decides_the_button(self, fake_hass):
        buttons = BUTTONS[:2]
        start = _good_start(buttons)
        remote = _Remote(counter=start)
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        assert monitor.recognize.start(card.id, clock.t, buttons=len(buttons)) is None
        state = _state_of(monitor, card, clock)
        assert state == {
            "active": True, "round": 1, "button": 1, "buttons": 2,
            "presses": 0, "count": 2, "result": None,
        }
        for k in range(4):
            await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
            state = _state_of(monitor, card, clock)
            if k < 3:
                assert (state["button"], state["presses"]) == (1, k + 1)
        assert (state["round"], state["button"], state["presses"]) == (1, 2, 0)
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        state = _state_of(monitor, card, clock)
        assert (state["round"], state["button"], state["buttons"]) == (2, 1, 2)
        await _round(fake_hass, monitor, clock, remote, buttons)
        state = _state_of(monitor, card, clock)
        assert state["active"] is False and state["result"] is None
        own = _own_card(_store)
        state = _state_of(monitor, own, clock)
        assert state["result"]["status"] == STATUS_RECOGNIZED
        assert state["result"]["recognized"] == [1, 2]
        assert state["result"]["failed"] == []
        assert state["result"]["card_id"] == own.id

    async def test_repeats_and_a_second_receivers_copy_count_once(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        capture = remote.press(buttons[0])
        await _press(fake_hass, monitor, capture, clock, advance=0.2)
        # The same frame again from the same receiver: a repeat.
        await _press(fake_hass, monitor, capture, clock, advance=0.2)
        # The same press heard by another receiver as the same code.
        await _press(fake_hass, monitor, capture, clock, OTHER_RECEIVER, advance=0.2)
        assert _state_of(monitor, card, clock)["presses"] == 1
        # Another receiver's copy read as another code, within the press.
        copy = _capture(SERIAL, buttons[0], remote.counter + 7000)
        await _press(fake_hass, monitor, copy, clock, OTHER_RECEIVER, advance=10.0)
        assert _state_of(monitor, card, clock)["presses"] == 1
        await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
        assert _state_of(monitor, card, clock)["presses"] == 2

    async def test_a_code_already_on_the_card_is_no_press(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        old = _capture(SERIAL, buttons[0], remote.counter - 1)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _press(fake_hass, monitor, old, clock)
        assert _state_of(monitor, card, clock)["presses"] == 0

    async def test_the_count_is_given_at_the_start(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        for bad in (0, 11, -1, None, "3", 2.5, True):
            assert monitor.recognize.start(card.id, clock.t, buttons=bad) == "bad_count"
        assert monitor.recognize.active(card.id) is False
        assert _state_of(monitor, card, clock)["count"] is None
        assert monitor.recognize.start(card.id, clock.t, buttons=10) is None
        state = _state_of(monitor, card, clock)
        assert (state["buttons"], state["count"]) == (10, 10)

    async def test_the_count_is_kept(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=3)
        monitor.recognize.cancel(card.id)
        state = _state_of(monitor, card, clock)
        assert (state["active"], state["count"], state["buttons"]) == (False, 3, None)
        monitor.recognize.start(card.id, clock.t, buttons=4)
        clock.t += RECOGNIZE_IDLE_S
        state = _state_of(monitor, card, clock)
        assert state["result"]["status"] == STATUS_TIMED_OUT
        assert state["count"] == 4
        # Clearing the result leaves the count.
        monitor.recognize.cancel(card.id)
        assert _state_of(monitor, card, clock)["count"] == 4
        assert _state_of(monitor, card, clock)["result"] is None

    async def test_a_deleted_card_is_forgotten(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        rec = monitor.recognize
        # A result and a count, then the card is deleted.
        rec.start(card.id, clock.t, buttons=3)
        clock.t += RECOGNIZE_IDLE_S
        assert _state_of(monitor, card, clock)["result"]["status"] == STATUS_TIMED_OUT
        assert (await monitor.delete_sniffed_remote(card.id))["success"] is True
        assert card.id not in rec.card_ids()
        state = rec.state(card.id, clock.t)
        assert (state["count"], state["result"], state["active"]) == (None, None, False)

    async def test_a_session_ends_with_its_deleted_card(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        rec = monitor.recognize
        rec.start(card.id, clock.t, buttons=2)
        monitor.clear_all("sniffed")
        assert rec.active(card.id) is False
        assert card.id not in rec.card_ids()

    async def test_too_many_buttons_waits_then_times_out(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=3)
        await _round(fake_hass, monitor, clock, remote, buttons)
        state = _state_of(monitor, card, clock)
        assert (state["round"], state["button"], state["presses"]) == (1, 3, 0)
        clock.t += RECOGNIZE_IDLE_S
        assert _state_of(monitor, card, clock)["result"]["status"] == STATUS_TIMED_OUT
        assert card.rf_learned == [] and card.rf_recognized is False

    async def test_ten_buttons_end_to_end(self, fake_hass):
        monitor, _store, clock, card, _remote = await _session(fake_hass, TEN)
        result = _state_of(monitor, card, clock)["result"]
        assert result["status"] == STATUS_RECOGNIZED
        assert result["recognized"] == list(range(1, 11))
        assert len(card.rf_learned) == 10

    async def test_too_few_buttons_is_a_shorter_session(self, fake_hass):
        buttons = BUTTONS[:3]
        remote = _Remote(counter=_good_start(buttons[:2]))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons[:2])
        monitor.recognize.start(card.id, clock.t, buttons=2)
        await _round(fake_hass, monitor, clock, remote, buttons[:2])
        state = _state_of(monitor, card, clock)
        assert (state["round"], state["button"]) == (2, 1)
        await _round(fake_hass, monitor, clock, remote, buttons[:2])
        result = _last_result(monitor, _store, card, clock)
        assert result["status"] == STATUS_RECOGNIZED and result["recognized"] == [1, 2]

    @pytest.mark.parametrize("n", [1, 2, 5])
    async def test_one_two_and_five_buttons(self, fake_hass, n):
        buttons = BUTTONS[:n]
        monitor, _store, clock, card, _remote = await _session(fake_hass, buttons)
        result = _state_of(monitor, card, clock)["result"]
        assert result["status"] == STATUS_RECOGNIZED
        assert result["recognized"] == list(range(1, n + 1))
        assert len(card.rf_learned) == n
        assert [r["name"] for r in card.rf_learned] == [f"Button {i}" for i in range(1, n + 1)]
        if n == 1:
            assert card.rf_learned[0]["scope"] == SCOPE_REMOTE
            assert result["fingerprints"]["1"].endswith(":remote")
        else:
            assert all("scope" not in r for r in card.rf_learned)
        assert set(result["fingerprints"].values()) == {
            rf_learn.record_fingerprint(r) for r in card.rf_learned
        }

    async def test_a_second_start_is_busy_and_an_unmarked_card_refused(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        assert monitor.recognize.start(card.id, clock.t, buttons=len(buttons)) is None
        assert monitor.recognize.start(card.id, clock.t, buttons=len(buttons)) == "busy"
        assert monitor.recognize.start("nope", clock.t, buttons=2) == "not_found"
        plain = UnknownDevice(fingerprint=CARD + "x", source="sniffed", medium=MEDIUM_RF,
                              rolling_state=ROLLING_NONE)
        store_.add_device(plain)
        assert monitor.recognize.start(plain.id, clock.t, buttons=2) == "not_marked"

    async def test_a_recognized_remotes_card_runs_no_session(self, fake_hass):
        """Sessions run on the kind's card; a remote's own card is never
        marked."""
        buttons = BUTTONS[:2]
        monitor, _store, clock, card, _remote = await _session(fake_hass, buttons)
        assert card.rf_recognized is True and card.rolling_state == ROLLING_NONE
        assert monitor.recognize.start(card.id, clock.t, buttons=2) == "not_marked"
        assert monitor.recognize.active(card.id) is False

    async def test_a_code_heard_again_ends_the_session(self, fake_hass):
        """The card's mark clears when one of its codes is heard on a second
        press: that remote repeats a code, so its buttons need no
        recognizing. The session ends with no result and no change."""
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        again = _capture(SERIAL, buttons[0], remote.counter - 1)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        for _ in range(2):
            await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
        assert _state_of(monitor, card, clock)["presses"] == 2
        fake_hass.bus.async_fire = MagicMock()
        await _press(fake_hass, monitor, again, clock)
        assert card.rolling_state == ROLLING_NONE
        state = _state_of(monitor, card, clock)
        assert state["active"] is False and state["result"] is None
        pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                  if c.args[0] == EVENT_RECOGNIZE_UPDATED]
        assert pushed and pushed[-1]["active"] is False
        assert card.rf_learned == [] and card.rf_recognized is False

    async def test_cancel_changes_nothing(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons[:1])
        assert monitor.recognize.cancel(card.id) is True
        assert monitor.recognize.cancel(card.id) is False
        assert _state_of(monitor, card, clock)["active"] is False
        assert _state_of(monitor, card, clock)["result"] is None
        # The last button's presses after the cancel are ordinary codes.
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        assert card.rf_learned == [] and card.rf_recognized is False
        assert all(not s.decoded_fingerprint for s in card.signals)
        assert len(card.signals) == 8

    async def test_it_ends_after_idle(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _press(fake_hass, monitor, remote.press(buttons[0]), clock, advance=0.0)
        assert monitor.recognize.state(card.id, clock.t + RECOGNIZE_IDLE_S - 1)["active"]
        assert monitor.recognize.active(card.id)
        # A press after the session ended starts nothing.
        clock.t += RECOGNIZE_IDLE_S
        fake_hass.bus.async_fire = MagicMock()
        await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
        state = _state_of(monitor, card, clock)
        assert state["active"] is False
        assert state["result"]["status"] == STATUS_TIMED_OUT
        assert card.rf_learned == [] and card.rf_recognized is False
        pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                  if c.args[0] == EVENT_RECOGNIZE_UPDATED]
        assert pushed and pushed[-1]["result"]["status"] == STATUS_TIMED_OUT

    async def test_the_lazy_check_says_so_too(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        fake_hass.bus.async_fire = MagicMock()
        state = monitor.recognize.state(card.id, clock.t + RECOGNIZE_IDLE_S)
        assert state["active"] is False
        assert state["result"]["status"] == STATUS_TIMED_OUT
        pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                  if c.args[0] == EVENT_RECOGNIZE_UPDATED]
        assert pushed and pushed[-1]["result"]["status"] == STATUS_TIMED_OUT

    async def test_a_start_clears_a_timed_out_or_failed_result(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        clock.t += RECOGNIZE_IDLE_S
        assert _state_of(monitor, card, clock)["result"]["status"] == STATUS_TIMED_OUT
        assert monitor.recognize.start(card.id, clock.t, buttons=len(buttons)) is None
        state = _state_of(monitor, card, clock)
        assert state["active"] is True and state["result"] is None
        # The same after a session that recognized nothing.
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, (buttons[1], buttons[0]))
        while _state_of(monitor, card, clock)["active"]:
            i = _state_of(monitor, card, clock)["button"] - 1
            await _round(fake_hass, monitor, clock, remote, [buttons[1 - i]])
        assert _state_of(monitor, card, clock)["result"]["status"] == STATUS_NOT_RECOGNIZED
        assert monitor.recognize.start(card.id, clock.t, buttons=len(buttons)) is None
        assert _state_of(monitor, card, clock)["result"] is None

    async def test_cancel_ends_silently(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        assert monitor.recognize.cancel(card.id) is True
        assert _state_of(monitor, card, clock)["result"] is None

    async def test_the_timer_ends_it(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        timers = []
        monitor._hass.loop.call_later = MagicMock(
            side_effect=lambda delay, fn: timers.append((delay, fn)) or MagicMock()
        )
        with patch("custom_components.hair.rf_recognize.time.monotonic",
                   return_value=clock.t):
            monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        assert timers[-1][0] == RECOGNIZE_IDLE_S
        with patch("custom_components.hair.rf_recognize.time.monotonic",
                   return_value=clock.t + RECOGNIZE_IDLE_S):
            fake_hass.bus.async_fire = MagicMock()
            timers[-1][1]()
        assert monitor.recognize.active(card.id) is False
        pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                  if c.args[0] == EVENT_RECOGNIZE_UPDATED]
        assert pushed and pushed[-1]["result"]["status"] == STATUS_TIMED_OUT
        assert pushed[-1]["active"] is False

    async def test_each_change_is_pushed(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        fake_hass.bus.async_fire = MagicMock()
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
        monitor.recognize.cancel(card.id)
        pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                  if c.args[0] == EVENT_RECOGNIZE_UPDATED]
        assert [(p["device_id"], p["active"], p["presses"]) for p in pushed] == [
            (card.id, True, 0), (card.id, True, 1), (card.id, False, 0),
        ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestFailures:
    async def test_a_neighbours_press_fails_its_button_never_a_wrong_one(self, fake_hass):
        buttons = BUTTONS[:3]
        remote = _Remote(counter=_good_start(buttons))
        neighbour = _Remote(NEIGHBOUR, counter=0x8000)
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        for k in range(4):
            capture = neighbour.press(buttons[0]) if k == 1 else remote.press(buttons[0])
            await _press(fake_hass, monitor, capture, clock)
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        await _round(fake_hass, monitor, clock, remote, buttons)
        state = _state_of(monitor, card, clock)
        # Button 1 is asked for again; its first round still holds the
        # neighbour's press, so it fails again.
        assert (state["round"], state["button"]) == (ROUND_RETRY, 1)
        while _state_of(monitor, card, clock)["active"]:
            button = buttons[_state_of(monitor, card, clock)["button"] - 1]
            await _round(fake_hass, monitor, clock, remote, [button])
        result = _last_result(monitor, _store, card, clock)
        assert 1 in result["failed"]
        rules = _store.learned_rules()
        assert len(rules) == len(result["recognized"])
        for k in range(40):
            for button in buttons:
                bits = _b(NEIGHBOUR, button, neighbour.counter + k)
                assert rf_learn.find("mc", 650, bits, rules, 0.15) is None
            bits = _b(SERIAL, buttons[0], remote.counter + k)
            assert rf_learn.find("mc", 650, bits, rules, 0.15) is None

    async def test_two_buttons_and_a_neighbour_recognize_nothing_wrong(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        neighbour = _Remote(NEIGHBOUR, counter=0x8000)
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        for k in range(4):
            capture = neighbour.press(buttons[0]) if k == 2 else remote.press(buttons[0])
            await _press(fake_hass, monitor, capture, clock)
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        await _round(fake_hass, monitor, clock, remote, buttons)
        while _state_of(monitor, card, clock)["active"]:
            assert _state_of(monitor, card, clock)["round"] == ROUND_RETRY
            button = buttons[_state_of(monitor, card, clock)["button"] - 1]
            await _round(fake_hass, monitor, clock, remote, [button])
        result = _last_result(monitor, _store, card, clock)
        assert 1 in result["failed"]
        for k in range(40):
            for button in buttons:
                bits = _b(NEIGHBOUR, button, neighbour.counter + k)
                assert rf_learn.find("mc", 650, bits, _store.learned_rules(), 0.15) is None

    async def test_a_retry_that_succeeds(self, fake_hass):
        """The wrong button pressed in round 2: both buttons fail, and
        four right presses of each recognize them."""
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _round(fake_hass, monitor, clock, remote, buttons)
        for k in range(4):
            await _press(fake_hass, monitor,
                         remote.press(buttons[1] if k == 0 else buttons[0]), clock)
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        state = _state_of(monitor, card, clock)
        assert (state["round"], state["button"], state["presses"]) == (ROUND_RETRY, 1, 0)
        assert card.rf_learned == []
        await _round(fake_hass, monitor, clock, remote, buttons[:1])
        state = _state_of(monitor, card, clock)
        if state["active"]:
            assert (state["round"], state["button"]) == (ROUND_RETRY, 2)
            await _round(fake_hass, monitor, clock, remote, buttons[1:])
        result = _last_result(monitor, _store, card, clock)
        assert 1 in result["recognized"]
        assert result["status"] == STATUS_RECOGNIZED

    async def test_a_second_failure_leaves_it_unrecognized(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        before = [s.id for s in card.signals]
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _round(fake_hass, monitor, clock, remote, buttons)
        # Round 2 and both retries are the wrong button.
        await _round(fake_hass, monitor, clock, remote, (buttons[1], buttons[0]))
        while _state_of(monitor, card, clock)["active"]:
            i = _state_of(monitor, card, clock)["button"] - 1
            await _round(fake_hass, monitor, clock, remote, [buttons[1 - i]])
        result = _state_of(monitor, card, clock)["result"]
        assert result == {
            "status": STATUS_NOT_RECOGNIZED, "recognized": [], "failed": [1, 2],
            "reasons": {"1": "nothing_constant", "2": "nothing_constant"},
            "fingerprints": {}, "keep_names": False, "card_id": card.id,
        }
        assert card.rf_learned == [] and card.rf_recognized is False
        assert before


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestAfterRecognized:
    async def test_rows_and_what_is_kept(self, fake_hass):
        """The remote's card holds its recognized rows and nothing else; the
        kind's card, all of whose rows were that remote's, is gone."""
        buttons = BUTTONS[:2]
        monitor, store_, clock, card, remote = await _session(fake_hass, buttons)
        result = _state_of(monitor, card, clock)["result"]
        fps = [result["fingerprints"][str(i)] for i in (1, 2)]
        assert card.rf_recognized is True
        assert {s.decoded_fingerprint for s in card.signals} == set(fps)
        for fp in fps:
            rows = _rows(card, fp)
            assert len(rows) == 1
            assert rows[0].hit_count == 8 and rows[0].alias == ""
        assert card.hit_count == 16
        assert store_.get_device_by_fingerprint(CARD) is None
        # A code no rule names (a neighbour's) goes to the kind's card,
        # made again and marked from its first code.
        neighbour = _Remote(NEIGHBOUR, counter=0x8000)
        await _press(fake_hass, monitor, neighbour.press(buttons[0]), clock)
        kind = store_.get_device_by_fingerprint(CARD)
        assert kind is not None and kind.rolling_state == ROLLING_SUSPECTED
        assert len(kind.signals) == 1 and len(card.signals) == 2
        # A recognized button's next press lands on its row.
        await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
        assert _rows(card, fps[0])[0].hit_count == 9
        assert card.hit_count == 17 and len(kind.signals) == 1

    async def test_the_remotes_card_in_the_payloads(self, fake_hass):
        from custom_components.hair import websocket_api as ws

        buttons = BUTTONS[:2]
        monitor, store_, _clock, card, _remote = await _session(fake_hass, buttons)
        _wire(fake_hass, monitor, store_)
        conn = _make_connection()
        await ws.ws_get_unknown_device(fake_hass, conn, {"id": 1, "device_id": card.id})
        payload = conn.send_result.call_args[0][1]
        assert payload["rf_recognized"] is True
        assert all(not r.get("rf_suspected") for r in payload["signals"])
        assert "rf_unnamed_run" not in payload and "recognize_again" not in payload
        assert ws._unknown_device_summary(card)["signal_count"] == 2

    async def test_a_fixed_code_of_the_kind_shows_and_sends(self, fake_hass):
        """A code of the kind heard on a second press is a code its remote
        repeats: it clears the kind's card's mark, shows, and sends."""
        from custom_components.hair import websocket_api as ws

        buttons = BUTTONS[:2]
        monitor, store_, clock, _card, _remote = await _session(fake_hass, buttons)
        fixed = _capture(0x2B7E15, 0x55, 7, hopping=False)
        await _press(fake_hass, monitor, fixed, clock)
        kind = store_.get_device_by_fingerprint(CARD)
        assert kind.rolling_state == ROLLING_SUSPECTED
        await _press(fake_hass, monitor, fixed, clock)
        row = next(s for s in kind.signals if s.pressed_again)
        assert not row.decoded_fingerprint and row.hit_count == 2
        assert kind.rolling_state == ROLLING_NONE
        _wire(fake_hass, monitor, store_)
        conn = _make_connection()
        await ws.ws_get_unknown_device(fake_hass, conn, {"id": 1, "device_id": kind.id})
        shown = next(r for r in conn.send_result.call_args[0][1]["signals"]
                     if r["id"] == row.id)
        assert not shown.get("rf_suspected")
        assert rolling_row(row) is None
        assert not store_.suspected_row(row)

    async def test_cancel_forgets_a_finished_result(self, fake_hass):
        buttons = BUTTONS[:2]
        monitor, _store, clock, card, _remote = await _session(fake_hass, buttons)
        assert _state_of(monitor, card, clock)["result"]["status"] == STATUS_RECOGNIZED
        rows = [(s.id, s.hit_count, s.alias) for s in card.signals]
        learned = list(card.rf_learned)
        fake_hass.bus.async_fire = MagicMock()
        assert monitor.recognize.cancel(card.id) is True
        state = _state_of(monitor, card, clock)
        assert state["active"] is False and state["result"] is None
        pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                  if c.args[0] == EVENT_RECOGNIZE_UPDATED]
        assert pushed and pushed[-1]["result"] is None
        # Nothing else on the card changes.
        assert [(s.id, s.hit_count, s.alias) for s in card.signals] == rows
        assert card.rf_learned == learned and card.rf_recognized is True
        assert monitor.recognize.cancel(card.id) is False

    async def test_another_remotes_rows_stay_on_the_kinds_card(self, fake_hass):
        """A row no new rule names (here a neighbour's code heard on two
        presses, which the card never trims) stays on the kind's card,
        which stays as it was."""
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock = _rig(fake_hass)
        theirs = _capture(NEIGHBOUR, buttons[0], 0x8000)
        for _ in range(2):
            await _press(fake_hass, monitor, theirs, clock)
        for k in range(5):
            await _press(fake_hass, monitor, remote.press(buttons[k % 2]), clock)
        card = store_.get_device_by_fingerprint(CARD)
        assert card.rolling_state == ROLLING_SUSPECTED
        monitor.recognize.start(card.id, clock.t, buttons=len(buttons))
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons)
        own = _own_card(store_)
        assert _state_of(monitor, own, clock)["result"]["status"] == STATUS_RECOGNIZED
        assert store_.get_device(card.id) is card
        assert [_bits_of(s)[:24] for s in card.signals] == [f"{NEIGHBOUR:024b}"]
        assert card.rolling_state == ROLLING_SUSPECTED
        assert card.rf_learned == [] and card.rf_recognized is False

    async def test_the_press_reaches_the_triggers(self, fake_hass):
        buttons = BUTTONS[:2]
        monitor, _store, clock, card, remote = await _session(fake_hass, buttons)
        fp = _state_of(monitor, card, clock)["result"]["fingerprints"]["1"]
        row = _rows(card, fp)[0]
        hair = HAIRStore(fake_hass)
        hair._loaded = True
        trigger = IRTrigger(
            name="Button 1", signal_fingerprint=row.fingerprint, protocol=RF_PROTOCOL,
            byte_hash=row.byte_hash, decoded_fingerprint=row.decoded_fingerprint,
        )
        copy_rf_signal(row, trigger)
        hair.add_trigger(trigger)
        fires: list = []
        manager = TriggerManager(fake_hass, hair)
        manager.register_entity_callback(lambda tid, _data: fires.append(tid))
        monitor._trigger_manager = manager
        await _press(fake_hass, monitor, remote.press(buttons[0]), clock)
        assert fires == [trigger.id]
        await _press(fake_hass, monitor, remote.press(buttons[1]), clock)
        assert fires == [trigger.id]

    async def test_every_send_door_refuses_it(self, fake_hass):
        buttons = BUTTONS[:2]
        monitor, store_, clock, card, _remote = await _session(fake_hass, buttons)
        fp = _state_of(monitor, card, clock)["result"]["fingerprints"]["1"]
        row = _rows(card, fp)[0]
        assert rolling_row(row) is not None
        command = _command_from(row)
        assert rolling_row(command) is not None
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, ["radio_frequency.tx"], "Blind")
        assert err.value.code == RF_ROLLING_CODE
        # With the mark cleared, the identity alone still refuses it.
        card.rolling_state = ROLLING_NONE
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, ["radio_frequency.tx"], "Blind")
        assert err.value.code == RF_ROLLING_CODE
        fake_hass.states.get = MagicMock(return_value=_state("radio_frequency.tx"))
        result = await monitor.test_signal(row.id, "radio_frequency.tx")
        assert result["success"] is False and result["code"] == RF_ROLLING_CODE
        bare = IRCommand(name="x", decoded_fingerprint=fp)
        assert rolling_row(bare) is not None

    async def test_its_code_cannot_be_edited(self, fake_hass):
        buttons = BUTTONS[:2]
        monitor, _store, clock, card, remote = await _session(fake_hass, buttons)
        fp = _state_of(monitor, card, clock)["result"]["fingerprints"]["1"]
        row = _rows(card, fp)[0]
        before = (row.decoded_fingerprint, row.byte_hash, list(row.raw_timings))
        text = " ".join(map(str, remote.press(buttons[1])))
        result = await monitor.edit_signal_rf(card.id, row.id, rf_code=text)
        assert (result["success"], result["code"]) == (False, RF_RECOGNIZED_ROW)
        assert (row.decoded_fingerprint, row.byte_hash, list(row.raw_timings)) == before
        # Its name still can be.
        result = await monitor.edit_signal_rf(card.id, row.id, alias="Up")
        assert result["success"] is True and row.alias == "Up"

    async def test_the_card_round_trips(self, fake_hass):
        buttons = BUTTONS[:2]
        _m, _store, _clock, card, _remote = await _session(fake_hass, buttons)
        data = card.to_dict()
        assert data["rf_recognized"] is True
        again = UnknownDevice.from_dict(data)
        assert again.rf_recognized is True
        assert again.rf_learned == card.rf_learned


# ---------------------------------------------------------------------------
# The card's notice
# ---------------------------------------------------------------------------


class TestModel:
    def test_the_flags_are_written_only_when_true(self):
        card = UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_RF,
                             rolling_state=ROLLING_SUSPECTED)
        data = card.to_dict()
        assert "rf_recognized" not in data and "rolling_notice_dismissed" not in data
        again = UnknownDevice.from_dict(data)
        assert again.rf_recognized is False and again.rolling_notice_dismissed is False
        card.rf_recognized = True
        card.rolling_notice_dismissed = True
        data = card.to_dict()
        assert data["rf_recognized"] is True and data["rolling_notice_dismissed"] is True
        again = UnknownDevice.from_dict(data)
        assert again.rf_recognized is True and again.rolling_notice_dismissed is True
        assert "rf_recognized" not in again._extra

    def test_only_true_reads_as_true(self):
        data = UnknownDevice(fingerprint=CARD, medium=MEDIUM_RF).to_dict()
        data["rf_recognized"] = "yes"
        assert UnknownDevice.from_dict(data).rf_recognized is False


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestNotice:
    async def test_dismiss_round_trips_and_clears_with_the_mark(self, fake_hass):
        from custom_components.hair.websocket_api import _unknown_device_summary

        remote = _Remote(counter=0x300)
        monitor, store_, clock, card = await _marked(fake_hass, remote)
        assert _unknown_device_summary(card)["rolling_notice_dismissed"] is False
        assert store_.set_notice_dismissed(card.id) is True
        assert store_.set_notice_dismissed("nope") is False
        assert card.rolling_notice_dismissed is True
        assert _unknown_device_summary(card)["rolling_notice_dismissed"] is True
        assert UnknownDevice.from_dict(card.to_dict()).rolling_notice_dismissed is True
        # A row heard again as a new press clears the mark and the flag.
        await _press(fake_hass, monitor, _capture(SERIAL, BUTTONS[0], 0x300), clock)
        assert card.rolling_state == ROLLING_NONE
        assert card.rolling_notice_dismissed is False


# ---------------------------------------------------------------------------
# Recognized buttons that stop being recognized: run it again
# ---------------------------------------------------------------------------


def _kill_rules(card, store_):
    """Make the card's rules stop naming its remote's presses, as rules
    that held a field which only looked still would: each rule also holds
    the hopping field's first twelve bits at 0 (positions a new session
    sees move, so they are not that remote's own). Its rows keep the
    identity of the rule they were named by."""
    for i, rule in enumerate(list(card.rf_learned)):
        old = rf_learn.record_fingerprint(rule)
        bits = int(rule["bits"])
        hop = ((1 << 12) - 1) << 4
        mask = int(rule["mask"], 16) | hop
        value = int(rule["value"], 16) & ~hop
        width = len(rule["value"])
        dead = dict(rule, mask=f"{mask:0{width}x}", value=f"{value:0{width}x}")
        assert bits == 64
        card.rf_learned[i] = dead
        for row in card.signals:
            if row.decoded_fingerprint == old:
                store_.forget_signal(row)
                row.decoded_fingerprint = rf_learn.record_fingerprint(dead)
                store_.index_signal(card, row)


def _wired_triggers(fake_hass, monitor):
    hair = HAIRStore(fake_hass)
    hair._loaded = True
    hair.async_save = AsyncMock()
    fires: list = []
    manager = TriggerManager(fake_hass, hair)
    manager.register_entity_callback(lambda tid, _data: fires.append(tid))
    monitor._trigger_manager = manager
    monitor._hair_store.get_all_triggers = hair.get_all_triggers
    return hair, fires


def _trigger_on(hair, row, name, remote_id=None):
    trigger = IRTrigger(
        name=name, signal_fingerprint=row.fingerprint, protocol=RF_PROTOCOL,
        byte_hash=row.byte_hash, decoded_fingerprint=row.decoded_fingerprint,
        trigger_remote_id=remote_id,
    )
    copy_rf_signal(row, trigger)
    hair.add_trigger(trigger)
    return trigger


async def _stopped(fake_hass, buttons=BUTTONS[:2], names=("Up", "Down")):
    """A remote recognized, its rows named, triggers on them, then its
    rules dead and five codes heard that nothing names: on the kind's
    card again, marked from its first code. Returns the remote's card."""
    monitor, store_, clock, card, remote = await _session(fake_hass, buttons)
    result = _state_of(monitor, card, clock)["result"]
    rows = [_rows(card, result["fingerprints"][str(i + 1)])[0] for i in range(len(buttons))]
    for row, name in zip(rows, names, strict=False):
        await monitor.set_signal_alias(card.id, row.id, name)
    _kill_rules(card, store_)
    hair, fires = _wired_triggers(fake_hass, monitor)
    triggers = [_trigger_on(hair, row, row.alias or f"t{i}") for i, row in enumerate(rows)]
    old = [row.decoded_fingerprint for row in rows]
    assert store_.get_device_by_fingerprint(CARD) is None
    for k in range(5):
        await _press(fake_hass, monitor, remote.press(buttons[k % len(buttons)]), clock)
    assert fires == []
    kind = store_.get_device_by_fingerprint(CARD)
    assert kind is not None and kind.rolling_state == ROLLING_SUSPECTED
    return monitor, store_, clock, card, remote, hair, fires, triggers, old


async def _again(fake_hass, monitor, clock, card, remote, buttons=BUTTONS[:2]):
    """Recognize Remote run again on the kind's card; the result, on the
    card it went to."""
    store_ = monitor._signal_store
    kind = store_.get_device_by_fingerprint(CARD)
    assert monitor.recognize.start(kind.id, clock.t, buttons=len(buttons)) is None
    await _round(fake_hass, monitor, clock, remote, buttons)
    await _round(fake_hass, monitor, clock, remote, buttons)
    return _last_result(monitor, store_, kind, clock)


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestRecognizeAgain:
    async def test_a_press_nothing_names_brings_the_line_back(self, fake_hass):
        """The kind is known to change: one code no rule names makes its
        card again, marked at once, and the remote's card keeps its
        result."""
        buttons = BUTTONS[:2]
        monitor, store_, clock, card, _remote = await _session(fake_hass, buttons)
        assert store_.get_device_by_fingerprint(CARD) is None
        neighbour = _Remote(NEIGHBOUR, counter=0x8000)
        await _press(fake_hass, monitor, neighbour.press(buttons[0]), clock)
        kind = store_.get_device_by_fingerprint(CARD)
        assert kind.rolling_state == ROLLING_SUSPECTED
        assert all(store_.suspected_row(s) for s in kind.signals)
        assert monitor.recognize.start(kind.id, clock.t, buttons=2) is None
        assert _state_of(monitor, card, clock)["result"]["status"] == STATUS_RECOGNIZED

    async def test_a_carry_over_tells_every_tab(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, _fires, triggers, _old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        first = _rows(card, result["fingerprints"]["1"])[0]
        second = _rows(card, result["fingerprints"]["2"])[0]
        fake_hass.bus.async_fire = MagicMock()
        await monitor.set_signal_alias(card.id, second.id, "Open")
        assert not [c for c in fake_hass.bus.async_fire.call_args_list
                    if c.args[0] == EVENT_SIGNAL_UPDATED]
        await monitor.set_signal_alias(card.id, first.id, "Up")
        updated = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                   if c.args[0] == EVENT_SIGNAL_UPDATED]
        assert updated == [{"signal_fingerprint": first.fingerprint}]
        assert triggers[0].decoded_fingerprint == first.decoded_fingerprint
        # Through the editor's name box too.
        fake_hass.bus.async_fire = MagicMock()
        await monitor.edit_signal_rf(card.id, second.id, alias="Down")
        updated = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                   if c.args[0] == EVENT_SIGNAL_UPDATED]
        assert updated == [{"signal_fingerprint": second.fingerprint}]

    async def test_a_second_session_retires_the_old_buttons(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        old_rules = [rf_learn.record_fingerprint(r) for r in card.rf_learned]
        result = await _again(fake_hass, monitor, clock, card, remote)
        assert result["status"] == STATUS_RECOGNIZED
        assert result["keep_names"] is True
        # The same remote: its own card, no other.
        assert result["card_id"] == card.id
        assert len(_store.recognized_cards(CARD)) == 1
        assert _store.get_device_by_fingerprint(CARD) is None
        new = set(result["fingerprints"].values())
        assert not new & set(old)
        assert {rf_learn.record_fingerprint(r) for r in card.rf_learned} == new
        assert not set(old_rules) & new
        assert all(row.decoded_fingerprint not in old for row in card.signals)
        assert [(r["name"], r["decoded_fingerprint"]) for r in card.rf_retired] == [
            ("Up", old[0]), ("Down", old[1]),
        ]
        # The old triggers point at the old identities and fire on nothing.
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert fires == []
        assert triggers[0].decoded_fingerprint == old[0]

    async def test_the_same_name_keeps_the_trigger(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        place = next(r["order"] for r in card.rf_retired if r["name"] == "Up")
        reply = await monitor.set_signal_alias(card.id, row.id, "  up ")
        assert reply["success"] is True
        assert triggers[0].decoded_fingerprint == row.decoded_fingerprint
        assert triggers[0].byte_hash == row.byte_hash
        assert triggers[1].decoded_fingerprint == old[1]
        assert [r["name"] for r in card.rf_retired] == ["Down"]
        assert card.signals.index(row) == place
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert fires == [triggers[0].id]
        await _press(fake_hass, monitor, remote.press(BUTTONS[1]), clock)
        assert fires == [triggers[0].id]
        # Never sent, old identity or new.
        assert rolling_row(triggers[0]) is not None
        assert rolling_row(row) is not None
        assert rolling_row(IRCommand(name="x", decoded_fingerprint=old[1])) is not None

    async def test_a_remotes_button_follows(self, fake_hass):
        from custom_components.hair.models import TriggerRemote

        monitor, _store, clock, card, remote, hair, fires, _triggers, old = (
            await _stopped(fake_hass)
        )
        handset = TriggerRemote(name="Blind")
        hair.add_trigger_remote(handset)
        old_row_fp = next(
            s for s in card.signals if s.decoded_fingerprint == old[1]
        )
        button = _trigger_on(hair, old_row_fp, "Down", remote_id=handset.id)
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["2"])[0]
        await monitor.set_signal_alias(card.id, row.id, "Down")
        assert button.decoded_fingerprint == row.decoded_fingerprint
        assert button.trigger_remote_id == handset.id
        await _press(fake_hass, monitor, remote.press(BUTTONS[1]), clock)
        assert button.id in fires

    async def test_another_name_keeps_nothing(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        await monitor.set_signal_alias(card.id, row.id, "Open")
        assert triggers[0].decoded_fingerprint == old[0]
        assert len(card.rf_retired) == 2
        for _ in range(3):
            for button in BUTTONS[:2]:
                await _press(fake_hass, monitor, remote.press(button), clock)
        assert fires == []

    async def test_the_same_name_twice_first_wins(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, _fires, triggers, _old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        first = _rows(card, result["fingerprints"]["1"])[0]
        second = _rows(card, result["fingerprints"]["2"])[0]
        await monitor.set_signal_alias(card.id, second.id, "Up")
        await monitor.set_signal_alias(card.id, first.id, "Up")
        assert triggers[0].decoded_fingerprint == second.decoded_fingerprint
        assert first.alias == "Up"

    async def test_a_row_carries_once(self, fake_hass):
        """A row that took a retired button's triggers, renamed to another
        retired name, is only renamed: one press never fires two
        buttons' triggers."""
        monitor, _store, clock, card, remote, _hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        await monitor.set_signal_alias(card.id, row.id, "Up")
        assert triggers[0].decoded_fingerprint == row.decoded_fingerprint
        await monitor.set_signal_alias(card.id, row.id, "Down")
        assert row.alias == "Down"
        assert triggers[1].decoded_fingerprint == old[1]
        assert [r["name"] for r in card.rf_retired] == ["Down"]
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert fires == [triggers[0].id]

    async def test_a_row_with_its_own_trigger_takes_over_too(self, fake_hass):
        """A row with a trigger of its own, named as a retired button,
        takes that button's triggers as well: the press fires both, each
        once, and its own trigger is left as it was."""
        monitor, _store, clock, card, remote, hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        own = _trigger_on(hair, row, "Mine")
        mine = (own.signal_fingerprint, own.byte_hash, own.decoded_fingerprint)
        assert row.decoded_fingerprint not in card.rf_took
        await monitor.set_signal_alias(card.id, row.id, "Up")
        assert card.rf_took == [row.decoded_fingerprint]
        assert triggers[0].decoded_fingerprint == row.decoded_fingerprint
        assert triggers[1].decoded_fingerprint == old[1]
        assert (own.signal_fingerprint, own.byte_hash, own.decoded_fingerprint) == mine
        assert len(hair.get_all_triggers()) == 3
        assert [r["name"] for r in card.rf_retired] == ["Down"]
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert sorted(fires) == sorted([own.id, triggers[0].id])
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert sorted(fires) == sorted([own.id, triggers[0].id] * 2)

    async def test_a_row_with_its_own_trigger_takes_over_once(self, fake_hass):
        monitor, _store, clock, card, remote, hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        own = _trigger_on(hair, row, "Mine")
        await monitor.set_signal_alias(card.id, row.id, "Up")
        await monitor.set_signal_alias(card.id, row.id, "Down")
        assert row.alias == "Down"
        assert triggers[1].decoded_fingerprint == old[1]
        assert [r["name"] for r in card.rf_retired] == ["Down"]
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert sorted(fires) == sorted([own.id, triggers[0].id])

    async def test_the_taking_over_is_kept(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, _fires, _triggers, _old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        assert "rf_took" not in card.to_dict()
        assert UnknownDevice.from_dict(card.to_dict()).rf_took == []
        row = _rows(card, result["fingerprints"]["1"])[0]
        await monitor.set_signal_alias(card.id, row.id, "Up")
        assert card.to_dict()["rf_took"] == [row.decoded_fingerprint]
        again = UnknownDevice.from_dict(card.to_dict())
        assert again.rf_took == [row.decoded_fingerprint]

    async def test_a_new_row_of_a_button_that_took_over_takes_nothing(
        self, fake_hass
    ):
        """The mark is the button's, not the row's: its row deleted and
        heard again, a new name on the new row takes nothing, and the
        other retired button's triggers wait for their own button."""
        monitor, _store, clock, card, remote, _hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        await monitor.set_signal_alias(card.id, row.id, "Up")
        assert triggers[0].decoded_fingerprint == row.decoded_fingerprint
        reply = await monitor.delete_signal(card.id, row.id)
        assert reply["success"] is True
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        fires.clear()
        fresh = _rows(card, result["fingerprints"]["1"])[0]
        assert fresh.id != row.id
        await monitor.set_signal_alias(card.id, fresh.id, "Down")
        assert triggers[1].decoded_fingerprint == old[1]
        assert [r["name"] for r in card.rf_retired] == ["Down"]
        second = _rows(card, result["fingerprints"]["2"])[0]
        await monitor.set_signal_alias(card.id, second.id, "Down")
        assert triggers[1].decoded_fingerprint == second.decoded_fingerprint
        assert card.rf_retired == []
        await _press(fake_hass, monitor, remote.press(BUTTONS[0]), clock)
        assert fires == [triggers[0].id]
        await _press(fake_hass, monitor, remote.press(BUTTONS[1]), clock)
        assert fires == [triggers[0].id, triggers[1].id]

    async def test_a_retired_button_leaves_the_mark(self, fake_hass):
        """A button whose rule a later round retires takes its mark with
        it: the list holds only the card's own buttons."""
        monitor, store_, clock, card, remote, _hair, _fires, _triggers, _old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["1"])[0]
        await monitor.set_signal_alias(card.id, row.id, "Up")
        assert card.rf_took == [row.decoded_fingerprint]
        store_.retire_buttons(card, {row.decoded_fingerprint})
        assert card.rf_took == []
        assert "rf_took" not in card.to_dict()

    async def test_the_editors_name_box_carries_too(self, fake_hass):
        monitor, _store, clock, card, remote, _hair, fires, triggers, old = (
            await _stopped(fake_hass)
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        row = _rows(card, result["fingerprints"]["2"])[0]
        reply = await monitor.edit_signal_rf(card.id, row.id, alias="Down")
        assert reply["success"] is True
        assert triggers[1].decoded_fingerprint == row.decoded_fingerprint
        assert triggers[0].decoded_fingerprint == old[0]
        await _press(fake_hass, monitor, remote.press(BUTTONS[1]), clock)
        assert fires == [triggers[1].id]

    async def test_unnamed_old_buttons_do_not_ask_to_keep_names(self, fake_hass):
        monitor, _store, clock, card, remote, *_rest = await _stopped(
            fake_hass, names=("", "")
        )
        result = await _again(fake_hass, monitor, clock, card, remote)
        assert result["status"] == STATUS_RECOGNIZED
        assert result["keep_names"] is False
        assert [r["name"] for r in card.rf_retired] == ["", ""]

    async def test_not_recognized_changes_nothing(self, fake_hass):
        monitor, store_, clock, card, remote, *_rest = await _stopped(fake_hass)
        rules = [dict(r) for r in card.rf_learned]
        learned_rows = [s.id for s in card.signals]
        kind = store_.get_device_by_fingerprint(CARD)
        buttons = BUTTONS[:2]
        monitor.recognize.start(kind.id, clock.t, buttons=len(buttons))
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, (buttons[1], buttons[0]))
        while _state_of(monitor, kind, clock)["active"]:
            i = _state_of(monitor, kind, clock)["button"] - 1
            await _round(fake_hass, monitor, clock, remote, [buttons[1 - i]])
        assert _state_of(monitor, kind, clock)["result"]["status"] == STATUS_NOT_RECOGNIZED
        assert card.rf_learned == rules
        assert [s.id for s in card.signals] == learned_rows
        assert card.rf_retired == []
        assert store_.get_device(kind.id) is kind

    async def test_the_closed_line_follows_the_mark(self, fake_hass):
        """On the kind's card the closed line goes with its mark, as on
        any marked card."""
        monitor, store_, clock, _card, *_rest = await _stopped(fake_hass)
        kind = store_.get_device_by_fingerprint(CARD)
        assert store_.set_notice_dismissed(kind.id) is True
        fixed = _capture(0x2B7E15, 0x55, 7, hopping=False)
        await _press(fake_hass, monitor, fixed, clock)
        await _press(fake_hass, monitor, fixed, clock)
        assert kind.rolling_state == ROLLING_NONE
        assert kind.rolling_notice_dismissed is False


class TestRetiredModel:
    def test_written_only_when_present(self):
        card = UnknownDevice(fingerprint=CARD, source="sniffed", medium=MEDIUM_RF)
        assert "rf_retired" not in card.to_dict()
        card.rf_retired = [{"name": "Up", "decoded_fingerprint": "RFL:mc-64:ff-01", "order": 2}]
        data = card.to_dict()
        assert data["rf_retired"] == card.rf_retired
        again = UnknownDevice.from_dict(data)
        assert again.rf_retired == card.rf_retired
        assert "rf_retired" not in again._extra
        data["rf_retired"] = ["junk", {"name": "x"}]
        assert UnknownDevice.from_dict(data).rf_retired == []


# ---------------------------------------------------------------------------
# The websocket doors
# ---------------------------------------------------------------------------


def _wire(fake_hass, monitor, store_):
    fake_hass.data[DOMAIN] = {"entry-1": {
        "signal_monitor": monitor, "signal_store": store_, "store": None,
        "device_manager": MagicMock(),
    }}


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestWebsocket:
    async def test_the_session_doors(self, fake_hass):
        from custom_components.hair import websocket_api as ws

        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        _wire(fake_hass, monitor, store_)
        conn = _make_connection()
        clocked = patch("custom_components.hair.rf_recognize.time.monotonic",
                        side_effect=lambda: clock.t)
        clocked.start()
        await ws.ws_rf_recognize_start(
            fake_hass, conn, {"id": 1, "device_id": card.id, "buttons": 2}
        )
        assert conn.send_result.call_args[0][1]["active"] is True
        await ws.ws_rf_recognize_start(
            fake_hass, conn, {"id": 2, "device_id": card.id, "buttons": 2}
        )
        assert conn.send_error.call_args[0][:2] == (2, "busy")
        await _round(fake_hass, monitor, clock, remote, buttons)
        await ws.ws_rf_recognize_state(fake_hass, conn, {"id": 5, "device_id": card.id})
        state = conn.send_result.call_args[0][1]
        assert (state["round"], state["buttons"], state["count"]) == (2, 2, 2)
        await ws.ws_rf_recognize_cancel(fake_hass, conn, {"id": 6, "device_id": card.id})
        assert conn.send_result.call_args[0][1] == {"cancelled": True}
        await ws.ws_rf_recognize_start(
            fake_hass, conn, {"id": 7, "device_id": card.id, "buttons": 0}
        )
        assert conn.send_error.call_args[0][:2] == (7, "bad_count")
        await ws.ws_rf_recognize_start(fake_hass, conn, {"id": 8, "device_id": "nope",
                                                         "buttons": 2})
        assert conn.send_error.call_args[0][:2] == (8, "not_found")
        card.rolling_state = ROLLING_NONE
        await ws.ws_rf_recognize_start(fake_hass, conn, {"id": 9, "device_id": card.id,
                                                         "buttons": 2})
        assert conn.send_error.call_args[0][:2] == (9, "not_marked")
        clocked.stop()

    async def test_dismiss_and_the_payloads(self, fake_hass):
        from custom_components.hair import websocket_api as ws

        remote = _Remote(counter=0x300)
        monitor, store_, clock, card = await _marked(fake_hass, remote)
        _wire(fake_hass, monitor, store_)
        conn = _make_connection()
        await ws.ws_rf_notice_dismiss(fake_hass, conn, {"id": 1, "device_id": card.id})
        assert conn.send_result.call_args[0][1] == {"dismissed": True}
        await ws.ws_rf_notice_dismiss(fake_hass, conn, {"id": 2, "device_id": "nope"})
        assert conn.send_error.call_args[0][:2] == (2, "not_found")
        monitor.recognize.start(card.id, clock.t, buttons=3)
        clocked = patch("custom_components.hair.rf_recognize.time.monotonic",
                        return_value=clock.t)
        clocked.start()
        await ws.ws_get_unknown_device(fake_hass, conn, {"id": 3, "device_id": card.id})
        result = conn.send_result.call_args[0][1]
        assert result["rolling_notice_dismissed"] is True
        assert result["rf_recognized"] is False
        assert result["recognize"]["active"] is True
        await ws.ws_get_unknown_devices(fake_hass, conn, {"id": 4})
        summary = next(d for d in conn.send_result.call_args[0][1] if d["id"] == card.id)
        assert summary["rolling_notice_dismissed"] is True
        assert summary["rf_recognized"] is False
        assert summary["recognize"]["active"] is True
        clocked.stop()



class TestDoorsInSource:
    NAMES = ("ws_rf_recognize_start", "ws_rf_recognize_cancel",
             "ws_rf_recognize_state", "ws_rf_notice_dismiss")

    def test_the_start_schema_takes_a_count_and_next_is_gone(self):
        import inspect

        from custom_components.hair import websocket_api as ws

        source = inspect.getsource(ws)
        assert "rf/recognize/next" not in source
        assert not hasattr(ws, "ws_rf_recognize_next")
        start = source[source.rindex("@websocket_api.require_admin", 0,
                                     source.index("async def ws_rf_recognize_start(")):
                       source.index("async def ws_rf_recognize_start(")]
        assert 'vol.Required("buttons"): vol.All(int, vol.Range(min=1, max=10))' in start

    def test_registered_and_admin_only(self):
        import inspect

        from custom_components.hair import websocket_api as ws

        source = inspect.getsource(ws)
        for name in self.NAMES:
            assert f"async_register_command(hass, {name})" in source
            head = source[:source.index(f"async def {name}(")]
            head = head[head.rindex("@websocket_api.require_admin"):]
            assert head.count("\nasync def ") == 0 and head.count("\ndef ") == 0


def test_the_module_says_nothing_is_sent():
    assert "nothing sends it" in (rf_recognize.__doc__ or "")


# ---------------------------------------------------------------------------
# Why a button was not recognized
# ---------------------------------------------------------------------------

LOGGER_NAME = "custom_components.hair.rf_recognize"


def _failing(monitor, reasons):
    """Make the session's judge refuse button ``i`` for ``reasons[i]``,
    a reason or a list of reasons, one per time it is judged; every other
    button is judged as usual."""
    rec = monitor.recognize
    real = rec._judge
    asked: dict[int, int] = {}

    def judge(session, i):
        if i not in reasons:
            return real(session, i)
        given = reasons[i]
        if isinstance(given, list):
            k = asked.get(i, 0)
            asked[i] = k + 1
            given = given[min(k, len(given) - 1)]
        return {"success": False, "reason": given}

    rec._judge = judge


def _finish_lines(caplog):
    return [
        r.getMessage() for r in caplog.records
        if r.name == LOGGER_NAME and r.levelname == "INFO"
    ]


def _clean(line, card, store_):
    import re

    assert "RFL:" not in line
    assert not re.search(r"[01]{9,}", line)
    for device in store_.get_all_devices():
        for row in device.signals:
            assert row.id not in line
            assert row.fingerprint not in line
    assert card.id in line


@pytest.mark.asyncio
@pytest.mark.usefixtures("unread")
class TestTheReasons:
    async def test_a_round_that_recognizes_nothing_says_why(self, fake_hass, caplog):
        caplog.set_level("DEBUG", logger=LOGGER_NAME)
        buttons = BUTTONS[:3]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        _failing(monitor, {
            0: rf_learn.HOLDOUT_FAILED, 1: rf_learn.TOO_LITTLE_REMOTE,
            2: rf_learn.MIXED_FORMATS,
        })
        monitor.recognize.start(card.id, clock.t, buttons=3)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons)
        # Each failed button is asked for again, and fails again.
        for button in buttons:
            await _round(fake_hass, monitor, clock, remote, [button])
        result = _state_of(monitor, card, clock)["result"]
        assert result["status"] == STATUS_NOT_RECOGNIZED
        assert result["failed"] == [1, 2, 3]
        assert result["reasons"] == {
            "1": "holdout_failed", "2": "too_little_remote", "3": "mixed_formats",
        }
        lines = _finish_lines(caplog)
        assert lines == [
            f"Recognize Remote on {card.id}: not_recognized; recognized none; "
            "failed 1 (holdout_failed), 2 (too_little_remote), 3 (mixed_formats)"
        ]
        _clean(lines[0], card, store_)
        decided = [
            r.getMessage() for r in caplog.records
            if r.name == LOGGER_NAME and r.levelname == "DEBUG"
        ]
        assert len(decided) == 6
        for line in decided:
            assert "RFL:" not in line

    async def test_a_recognized_round_says_why_one_failed(self, fake_hass, caplog):
        caplog.set_level("INFO", logger=LOGGER_NAME)
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        _failing(monitor, {1: rf_learn.NOTHING_CONSTANT})
        monitor.recognize.start(card.id, clock.t, buttons=2)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        result = _last_result(monitor, store_, card, clock)
        assert result["status"] == STATUS_RECOGNIZED
        assert (result["recognized"], result["failed"]) == ([1], [2])
        assert result["reasons"] == {"2": "nothing_constant"}
        lines = _finish_lines(caplog)
        own = _own_card(store_)
        assert lines == [
            f"Recognize Remote on {own.id}: recognized; recognized 1; "
            "failed 2 (nothing_constant)"
        ]
        _clean(lines[0], own, store_)

    async def test_a_button_left_out_for_another_remote_says_so(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        rec = monitor.recognize
        real = rec._weigh

        def weigh(won, presses):
            rules, replaced = real(won, presses)
            rules.pop(1, None)
            return rules, replaced

        rec._weigh = weigh
        rec.start(card.id, clock.t, buttons=2)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons)
        result = _last_result(monitor, store_, card, clock)
        assert (result["recognized"], result["failed"]) == ([1], [2])
        assert result["reasons"] == {"2": rf_recognize.OTHER_BUTTON}

    async def test_a_recognized_round_with_none_failed_has_no_reasons(self, fake_hass):
        monitor, _store, clock, card, _remote = await _session(fake_hass, BUTTONS[:2])
        result = _state_of(monitor, card, clock)["result"]
        assert result["failed"] == [] and result["reasons"] == {}

    async def test_a_timed_out_round_keeps_what_it_knew(self, fake_hass, caplog):
        caplog.set_level("INFO", logger=LOGGER_NAME)
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        _failing(monitor, {0: rf_learn.HOLDOUT_FAILED})
        monitor.recognize.start(card.id, clock.t, buttons=2)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons)
        # Button 1 is asked for again; nothing more is pressed.
        clock.t += RECOGNIZE_IDLE_S
        result = _state_of(monitor, card, clock)["result"]
        assert result["status"] == STATUS_TIMED_OUT
        assert result["failed"] == []
        assert result["reasons"] == {"1": "holdout_failed"}
        lines = _finish_lines(caplog)
        assert lines == [
            f"Recognize Remote on {card.id}: timed_out; recognized none; "
            "failed 1 (holdout_failed)"
        ]
        _clean(lines[0], card, store_)

    async def test_a_round_timed_out_before_judging_makes_up_nothing(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, _store, clock, card = await _marked(fake_hass, remote, buttons)
        monitor.recognize.start(card.id, clock.t, buttons=2)
        await _round(fake_hass, monitor, clock, remote, buttons[:1])
        clock.t += RECOGNIZE_IDLE_S
        result = _state_of(monitor, card, clock)["result"]
        assert result["status"] == STATUS_TIMED_OUT
        assert result["reasons"] == {}

    async def test_the_retry_keeps_the_latest_reason(self, fake_hass):
        buttons = BUTTONS[:2]
        remote = _Remote(counter=_good_start(buttons))
        monitor, store_, clock, card = await _marked(fake_hass, remote, buttons)
        _failing(monitor, {1: [rf_learn.HOLDOUT_FAILED, rf_learn.COUNTER_NOT_MOVING]})
        monitor.recognize.start(card.id, clock.t, buttons=2)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons)
        await _round(fake_hass, monitor, clock, remote, buttons[1:])
        result = _last_result(monitor, store_, card, clock)
        assert result["failed"] == [2]
        assert result["reasons"] == {"2": "counter_not_moving"}
