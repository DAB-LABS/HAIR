"""Recognize Remote: an old button is replaced only on evidence that it
is the same physical button, and no two live rules ever name one press.

A made-up fob: 8 fixed bits, a 12-bit serial, a 16-bit counter (most
significant bit first), one-hot buttons; 44 bits, Manchester. Two fobs
whose serials differ only in their low bits, beside the counter, can
make rules that agree on every position both hold: the guard band of
one session drops exactly the bits where they differ.
"""
from __future__ import annotations

import random

import pytest

from custom_components.hair import rf_learn
from custom_components.hair.rf_format import is_recognized_key
from custom_components.hair.rf_recognize import STATUS_RECOGNIZED
from custom_components.hair.tests.test_rf_family_mc64 import _capture as _mc_capture
from custom_components.hair.tests.test_rf_format_key import unread  # noqa: F401 (fixture)
from custom_components.hair.tests.test_rf_learn import _fresh_caches, _rig  # noqa: F401
from custom_components.hair.tests.test_rf_recognize import (
    _judge,
    _press,
    _trigger_on,
    _wired_triggers,
)

pytestmark = pytest.mark.usefixtures("unread")

ONE_HOT = (0x01, 0x02, 0x04)
FOB_1, FOB_2 = 0x847, 0x841
# Counters at which the two sessions' rules agree on every position both
# hold (found on bits alone, ``test_the_pair_agrees_on_bits``).
START_1, START_2 = 0x40, 0x33B1


def _word(serial, button, counter):
    return (0xA5 << 36) | (serial << 24) | ((counter & 0xFFFF) << 8) | button


def _bits(serial, button, counter):
    return f"{_word(serial, button, counter):044b}"


class _Fob:
    def __init__(self, serial, counter):
        self.serial, self.counter = serial, counter

    def press(self, button):
        word = _word(self.serial, button, self.counter)
        self.counter += 1
        return _mc_capture(list((word << 4).to_bytes(6, "big")), nbits=44)


def _rules_on_bits(serial, first):
    presses, counter = [], first
    for _ in (1, 2):
        for i in range(3):
            for _ in range(4):
                presses.append((i, _bits(serial, ONE_HOT[i], counter)))
                counter += 1
    out = []
    for i in range(3):
        result = _judge(presses, i, 3)
        assert isinstance(result, rf_learn.Learned)
        out.append(rf_learn.record("mc", 650, result))
    return out


def test_the_pair_agrees_on_bits():
    """Without evidence, the old judgement took the second fob for the
    first: the remote's positions agree and every rule ``replaces``."""
    first = _rules_on_bits(FOB_1, START_1 + 5)
    second = _rules_on_bits(FOB_2, START_2 + 5)
    assert rf_learn.same_remote(second, first)
    assert all(any(rf_learn.replaces(n, o) for n in second) for o in first)
    # The second fob's rules also name the first fob's presses.
    assert all(
        rf_learn.matches(rf_learn.rule_from_text(_text(n)), _bits(FOB_1, b, START_1 + 100))
        for n, b in zip(second, ONE_HOT, strict=True)
    )


def _text(record):
    return f"{record['bits']}:{record['mask']}-{record['value']}"


def _kind(store_):
    return next(
        (c for c in store_.get_all_devices() if c.fingerprint.startswith("DEV:RF:fmt")),
        None,
    )


def _own(store_):
    return sorted(
        (c for c in store_.get_all_devices() if is_recognized_key(c.fingerprint)),
        key=lambda c: c.first_seen,
    )


async def _recognize(fake_hass, monitor, store_, clock, fob):
    """Five presses, then a three-button session, two rounds. Returns the
    session's result, wherever it went, and the session's presses."""
    from unittest.mock import MagicMock

    from custom_components.hair.const import EVENT_RECOGNIZE_UPDATED

    for k in range(5):
        await _press(fake_hass, monitor, fob.press(ONE_HOT[k % 3]), clock)
    kind = _kind(store_)
    assert monitor.recognize.start(kind.id, clock.t, buttons=3) is None
    fake_hass.bus.async_fire = MagicMock()
    session = []
    for _ in (1, 2):
        for button in ONE_HOT:
            for _ in range(4):
                session.append(_bits(fob.serial, button, fob.counter))
                await _press(fake_hass, monitor, fob.press(button), clock)
    results = [
        c.args[1]["result"] for c in fake_hass.bus.async_fire.call_args_list
        if c.args[0] == EVENT_RECOGNIZE_UPDATED and c.args[1].get("result")
    ]
    return (results[-1] if results else None), session


def _named_by(store_, bits):
    """Every live rule that names these bits, with its card."""
    return [
        (card.id, rf_learn.record_fingerprint(rule))
        for card in _own(store_)
        for rule in card.rf_learned
        if rf_learn.matches(rf_learn.rule_from_text(_text(rule)), bits)
    ]


async def _pair(fake_hass, serial_2=FOB_2, start_2=START_2):
    monitor, store_, clock = _rig(fake_hass)
    fob_1 = _Fob(FOB_1, START_1)
    result_1, session_1 = await _recognize(fake_hass, monitor, store_, clock, fob_1)
    card_1 = store_.get_device(result_1["card_id"])
    fob_2 = _Fob(serial_2, start_2)
    result_2, session_2 = await _recognize(fake_hass, monitor, store_, clock, fob_2)
    return monitor, store_, clock, card_1, fob_1, fob_2, result_1, result_2, session_1, session_2


@pytest.mark.asyncio
async def test_a_second_fob_takes_nothing_from_the_first(fake_hass):
    monitor, store_, clock, card_1, fob_1, fob_2, _r1, result_2, _s1, session_2 = (
        await _pair(fake_hass)
    )
    rows_1 = list(card_1.signals)
    for row, name in zip(rows_1, ("Up", "Stop", "Down"), strict=True):
        await monitor.set_signal_alias(card_1.id, row.id, name)
    assert result_2["status"] == STATUS_RECOGNIZED and result_2["keep_names"] is False
    # The second fob has a card of its own; the first keeps all three.
    assert result_2["card_id"] != card_1.id and len(_own(store_)) == 2
    assert card_1.rf_retired == [] and len(card_1.rf_learned) == 3
    assert [r.alias for r in card_1.signals] == ["Up", "Stop", "Down"]
    card_2 = store_.get_device(result_2["card_id"])
    # Every press of either fob is named by exactly one live rule, its own.
    for k in range(40):
        for button in ONE_HOT:
            for fob, card in ((fob_1, card_1), (fob_2, card_2)):
                found = _named_by(store_, _bits(fob.serial, button, fob.counter + k))
                assert [c for c, _ in found] == [card.id]
    for bits in session_2:
        assert [c for c, _ in _named_by(store_, bits)] == [card_2.id]
    # The first fob's triggers fire for it only.
    hair, fires = _wired_triggers(fake_hass, monitor)
    trigger = _trigger_on(hair, card_1.signals[0], "Up")
    button = next(b for b in ONE_HOT if any(
        f == card_1.signals[0].decoded_fingerprint
        for _, f in _named_by(store_, _bits(FOB_1, b, fob_1.counter)))
    )
    await _press(fake_hass, monitor, fob_2.press(button), clock)
    assert fires == []
    await _press(fake_hass, monitor, fob_1.press(button), clock)
    assert fires == [trigger.id]


@pytest.mark.asyncio
async def test_a_sweep_of_second_fobs(fake_hass):
    """Random second fobs on the same layout, seeded: no button of the
    first fob is retired and no press of either fob is named by two live
    rules or by none."""
    rng = random.Random(1216)
    retired = dead = pairs = 0
    for _ in range(120):
        serial = rng.randrange(1, 0xFFF)
        if serial == FOB_1:
            continue
        start = rng.randrange(0x40, 0xF000)
        _m, store_, _c, card_1, fob_1, fob_2, _r1, result_2, _s1, _s2 = await _pair(
            fake_hass, serial, start,
        )
        if result_2 is None or result_2["status"] != STATUS_RECOGNIZED:
            continue
        pairs += 1
        retired += len(card_1.rf_retired)
        for k in range(8):
            for button in ONE_HOT:
                for fob in (fob_1, fob_2):
                    found = _named_by(store_, _bits(fob.serial, button, fob.counter + k))
                    if len(found) != 1:
                        dead += 1
                        if dead < 6:
                            print("DEAD", hex(fob.serial), hex(start), len(found),
                                  [[r["mask"] for r in c.rf_learned] for c in _own(store_)])
    assert pairs >= 100
    assert (retired, dead) == (0, 0)


def _kill(card, store_):
    """Make the card's rules stop naming its fob's presses: each also holds
    the counter's five lowest bits at 11111, positions every session sees
    move (a session that starts at a multiple of 32 never reaches 31).
    Its rows keep the identity of the rule they were named by."""
    for i, rule in enumerate(list(card.rf_learned)):
        old = rf_learn.record_fingerprint(rule)
        width = len(rule["mask"])
        mask = int(rule["mask"], 16) | 0x1F00
        value = int(rule["value"], 16) | 0x1F00
        dead = dict(rule, mask=f"{mask:0{width}x}", value=f"{value:0{width}x}")
        card.rf_learned[i] = dead
        for row in card.signals:
            if row.decoded_fingerprint == old:
                store_.forget_signal(row)
                row.decoded_fingerprint = rf_learn.record_fingerprint(dead)
                store_.index_signal(card, row)


@pytest.mark.asyncio
async def test_a_card_whose_kind_no_longer_reads(fake_hass):
    """A stored recognized card whose ``rf_kind`` does not parse, its
    rules dead: the same fob recognized again replaces them on that card,
    and every press is named by one live rule."""
    monitor, store_, clock = _rig(fake_hass)
    fob = _Fob(FOB_1, START_1)
    result_1, _session = await _recognize(fake_hass, monitor, store_, clock, fob)
    card_1 = store_.get_device(result_1["card_id"])
    for row, name in zip(card_1.signals, ("Up", "Stop", "Down"), strict=True):
        await monitor.set_signal_alias(card_1.id, row.id, name)
    card_1.rf_kind = "not a key"
    _kill(card_1, store_)
    fob.counter = (fob.counter | 0x1F) + 1
    result_2, session = await _recognize(fake_hass, monitor, store_, clock, fob)
    assert result_2["card_id"] == card_1.id and len(_own(store_)) == 1
    assert sorted(r["name"] for r in card_1.rf_retired) == ["Down", "Stop", "Up"]
    assert result_2["keep_names"] is False  # no trigger was made from them
    for bits in session:
        assert [c for c, _ in _named_by(store_, bits)] == [card_1.id]
    for k in range(40):
        for button in ONE_HOT:
            assert len(_named_by(store_, _bits(FOB_1, button, fob.counter + k))) == 1


def test_the_stored_press_is_named_after_a_kill():
    """The died-rules kill (``test_rf_recognize._kill_rules``): a new
    rule for the same button names the old row's stored press, which is
    the first kind of evidence."""
    first = _rules_on_bits(FOB_1, START_1 + 5)
    second = _rules_on_bits(FOB_1, START_1 + 600)
    for old, new, button in zip(first, second, ONE_HOT, strict=True):
        stored = _bits(FOB_1, button, START_1 + 5)
        assert rf_learn.matches(rf_learn.rule_from_text(_text(old)), stored)
        assert rf_learn.matches(rf_learn.rule_from_text(_text(new)), stored)
