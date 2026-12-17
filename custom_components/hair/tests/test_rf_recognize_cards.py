"""Recognize Remote: each recognized remote gets a card of its own.

The kind's card (``DEV:RF:fmt:...``) is where a remote's buttons are
pressed for a session; a ``recognized`` session moves that remote to a
card of its own (``DEV:RF:rfl:...``), its rules and rows there. A kind
with a recognized remote is known to change: its new codes are kept with
Listen closed and its card is marked from its first code. A second
session is the same remote, or another, by its own positions
(``rf_learn.same_remote``). Every remote here is made up
(``test_rf_learn``).
"""
from __future__ import annotations

import pytest

from custom_components.hair import rf_learn
from custom_components.hair.const import (
    EVENT_RECOGNIZE_UPDATED,
    RF_WINDOW_MAX_S,
    ROLLING_NONE,
    ROLLING_SUSPECTED,
)
from custom_components.hair.models import TriggerRemote, UnknownDevice
from custom_components.hair.rf_format import (
    RECOGNIZED_PREFIX,
    is_recognized_key,
    read_bits,
)
from custom_components.hair.rf_recognize import (
    STATUS_NOT_RECOGNIZED,
    STATUS_RECOGNIZED,
    STATUS_TIMED_OUT,
)
from custom_components.hair.storage import HAIRStore
from custom_components.hair.tests import test_rf_always_on as ao
from custom_components.hair.tests.test_rf_format_key import unread  # noqa: F401 (fixture)
from custom_components.hair.tests.test_rf_learn import (  # noqa: F401 (fixture)
    CARD,
    NEIGHBOUR,
    SERIAL,
    _b,
    _capture,
    _fresh_caches,
    _rig,
)
from custom_components.hair.tests.test_rf_recognize import (
    BUTTONS,
    RECOGNIZE_IDLE_S,
    _good_start,
    _kill_rules,
    _last_result,
    _marked,
    _own_card,
    _press,
    _Remote,
    _round,
    _rows,
    _session,
    _state_of,
    _trigger_on,
    _wired_triggers,
)
from custom_components.hair.trigger_manager import TriggerManager

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("unread")]

TWO = BUTTONS[:2]


def _own_cards(store_):
    return sorted(
        (c for c in store_.get_all_devices() if is_recognized_key(c.fingerprint)),
        key=lambda c: c.first_seen,
    )


async def _recognize(fake_hass, monitor, clock, remote, buttons=TWO):
    """A session on the kind's card, two rounds; the result where it went."""
    store_ = monitor._signal_store
    kind = store_.get_device_by_fingerprint(CARD)
    assert monitor.recognize.start(kind.id, clock.t, buttons=len(buttons)) is None
    await _round(fake_hass, monitor, clock, remote, buttons)
    await _round(fake_hass, monitor, clock, remote, buttons)
    return _last_result(monitor, store_, kind, clock)


async def _five(fake_hass, monitor, clock, remote, buttons=TWO):
    for k in range(5):
        await _press(fake_hass, monitor, remote.press(buttons[k % len(buttons)]), clock)


# ---------------------------------------------------------------------------
# 1. The remote's own card
# ---------------------------------------------------------------------------


async def test_a_recognized_remote_gets_a_card_of_its_own(fake_hass):
    remote = _Remote(counter=_good_start(TWO))
    monitor, store_, clock, kind = await _marked(fake_hass, remote, TWO)
    labels_before = {c.label for c in store_.get_all_devices()}
    result = await _recognize(fake_hass, monitor, clock, remote)
    own = _own_card(store_)
    assert result["status"] == STATUS_RECOGNIZED and result["card_id"] == own.id
    assert own.fingerprint.startswith(f"{RECOGNIZED_PREFIX}:") and own.id != kind.id
    assert own.rf_kind == kind.fingerprint == CARD
    assert own.rf_recognized is True and own.rolling_state == ROLLING_NONE
    assert own.source == "sniffed" and own.medium == kind.medium
    assert own.label.startswith("Remote ") and own.label not in labels_before
    assert [r["name"] for r in own.rf_learned] == ["Button 1", "Button 2"]
    assert {s.decoded_fingerprint for s in own.signals} == set(result["fingerprints"].values())
    assert kind.rf_learned == [] and kind.rf_recognized is False
    learned = {rf_learn.record_fingerprint(r) for r in store_.learned_rules()}
    assert learned == set(result["fingerprints"].values())
    # Written to the store only when set, and read back.
    assert UnknownDevice.from_dict(own.to_dict()).rf_kind == CARD
    assert "rf_kind" not in kind.to_dict()


# ---------------------------------------------------------------------------
# 2. The kind's card afterwards
# ---------------------------------------------------------------------------


async def test_the_kinds_card_goes_when_nothing_is_left(fake_hass):
    remote = _Remote(counter=_good_start(TWO))
    monitor, store_, clock, kind = await _marked(fake_hass, remote, TWO)
    await _recognize(fake_hass, monitor, clock, remote)
    assert store_.get_device(kind.id) is None
    assert kind.id not in monitor.recognize.card_ids()


async def test_the_kinds_card_stays_with_rows_no_rule_names(fake_hass):
    """A button that failed leaves its presses on the kind's card, which
    stays marked with its rows held back."""
    buttons = BUTTONS[:3]
    remote = _Remote(counter=_good_start(buttons))
    monitor, store_, clock, kind = await _marked(fake_hass, remote, buttons)
    monitor.recognize.start(kind.id, clock.t, buttons=3)
    await _round(fake_hass, monitor, clock, remote, buttons)
    # Round 2 and the retry of button 3: another remote's button.
    other = _Remote(NEIGHBOUR, counter=0x8000)
    await _round(fake_hass, monitor, clock, remote, buttons[:2])
    for _ in range(4):
        await _press(fake_hass, monitor, other.press(buttons[2]), clock)
    while _state_of(monitor, kind, clock)["active"]:
        for _ in range(4):
            await _press(fake_hass, monitor, other.press(buttons[2]), clock)
    result = _last_result(monitor, store_, kind, clock)
    assert result["status"] == STATUS_RECOGNIZED and 3 in result["failed"]
    assert store_.get_device(kind.id) is kind
    assert kind.signals and kind.rolling_state == ROLLING_SUSPECTED
    assert all(store_.suspected_row(s) for s in kind.signals)
    rules = _own_card(store_).rf_learned
    for row in kind.signals:
        fmt, bits = read_bits(row.raw_timings)
        assert rf_learn.find(fmt.coding, fmt.unit_us, bits, rules, 0.15) is None


# ---------------------------------------------------------------------------
# 3. The result belongs to the remote's card
# ---------------------------------------------------------------------------


async def test_the_result_is_the_remotes_card(fake_hass):
    from unittest.mock import MagicMock

    remote = _Remote(counter=_good_start(TWO))
    monitor, store_, clock, kind = await _marked(fake_hass, remote, TWO)
    monitor.recognize.start(kind.id, clock.t, buttons=2)
    await _round(fake_hass, monitor, clock, remote, TWO)
    fake_hass.bus.async_fire = MagicMock()
    await _round(fake_hass, monitor, clock, remote, TWO)
    own = _own_card(store_)
    pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
              if c.args[0] == EVENT_RECOGNIZE_UPDATED]
    mine = [p for p in pushed if p["device_id"] == own.id]
    assert mine and mine[-1]["result"]["status"] == STATUS_RECOGNIZED
    assert mine[-1]["result"]["card_id"] == own.id
    theirs = [p for p in pushed if p["device_id"] == kind.id]
    assert theirs and theirs[-1]["active"] is False and theirs[-1]["result"] is None
    assert _state_of(monitor, own, clock)["result"]["card_id"] == own.id


async def test_not_recognized_timed_out_and_cancel_stay_on_the_kinds_card(fake_hass):
    remote = _Remote(counter=_good_start(TWO))
    monitor, store_, clock, kind = await _marked(fake_hass, remote, TWO)
    monitor.recognize.start(kind.id, clock.t, buttons=2)
    await _round(fake_hass, monitor, clock, remote, TWO)
    await _round(fake_hass, monitor, clock, remote, (TWO[1], TWO[0]))
    while _state_of(monitor, kind, clock)["active"]:
        i = _state_of(monitor, kind, clock)["button"] - 1
        await _round(fake_hass, monitor, clock, remote, [TWO[1 - i]])
    result = _state_of(monitor, kind, clock)["result"]
    assert result["status"] == STATUS_NOT_RECOGNIZED and result["card_id"] == kind.id
    assert _own_cards(store_) == []
    monitor.recognize.start(kind.id, clock.t, buttons=2)
    clock.t += RECOGNIZE_IDLE_S
    result = _state_of(monitor, kind, clock)["result"]
    assert result["status"] == STATUS_TIMED_OUT and result["card_id"] == kind.id
    monitor.recognize.start(kind.id, clock.t, buttons=2)
    assert monitor.recognize.cancel(kind.id) is True
    assert _state_of(monitor, kind, clock)["active"] is False


# ---------------------------------------------------------------------------
# 4. Later presses
# ---------------------------------------------------------------------------


async def test_a_recognized_press_lands_on_its_row_with_the_kinds_card_gone(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    assert store_.get_device_by_fingerprint(CARD) is None
    fp = _state_of(monitor, own, clock)["result"]["fingerprints"]["1"]
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert _rows(own, fp)[0].hit_count == 9
    assert store_.get_device_by_fingerprint(CARD) is None


async def test_a_recognized_press_lands_on_its_row_with_the_kinds_card_there(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x8000).press(TWO[0]), clock)
    kind = store_.get_device_by_fingerprint(CARD)
    assert kind is not None
    fp = _state_of(monitor, own, clock)["result"]["fingerprints"]["2"]
    await _press(fake_hass, monitor, remote.press(TWO[1]), clock)
    assert _rows(own, fp)[0].hit_count == 9 and len(kind.signals) == 1


async def test_a_deleted_row_comes_back_on_the_remotes_card(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    fp = _state_of(monitor, own, clock)["result"]["fingerprints"]["1"]
    row = _rows(own, fp)[0]
    assert (await monitor.delete_signal(own.id, row.id))["success"] is True
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert len(_rows(own, fp)) == 1
    assert store_.get_device_by_fingerprint(CARD) is None


async def test_a_code_no_rule_names_marks_the_kinds_card_from_its_first_code(fake_hass):
    monitor, store_, clock, _own, _remote = await _session(fake_hass, TWO)
    assert store_.known_to_change(CARD) is True
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x8000).press(TWO[0]), clock)
    kind = store_.get_device_by_fingerprint(CARD)
    assert kind.rolling_state == ROLLING_SUSPECTED and len(kind.signals) == 1
    assert store_.suspected_row(kind.signals[0]) is True


class _Always:
    """An always-on receiver (``test_rf_always_on``): with Listen closed a
    new code is kept only by the rules for keeping one."""

    def __init__(self, fake_hass):
        self.loop = ao.FakeLoop()
        self.monitor, self.store = ao._monitor(fake_hass, self.loop)
        self.monitor.rf_always_on.attach(ao.RID)
        self.run = ao._Run(fake_hass, self.loop, self.monitor)
        self.window = self.monitor.rf_always_on.window(ao.RID)
        self.hair = HAIRStore(fake_hass)
        self.hair._loaded = True
        from unittest.mock import AsyncMock

        self.hair.async_save = AsyncMock()
        self.fires: list = []
        manager = TriggerManager(fake_hass, self.hair)
        manager.register_entity_callback(lambda tid, _data: self.fires.append(tid))
        self.monitor._trigger_manager = manager
        self.monitor._hair_store.get_all_triggers = self.hair.get_all_triggers

    async def press(self, remote, button, times=1):
        for _ in range(times):
            capture = remote.press(button)
            await self.run.feed([(self.loop.now + 10.0, capture)])

    def kind(self):
        return self.store.get_device_by_fingerprint(CARD)

    def state(self, card):
        return self.monitor.recognize.state(card.id, self.loop.now)

    async def recognize(self, remote, buttons=TWO):
        kind = self.kind()
        assert self.monitor.recognize.start(kind.id, self.loop.now, buttons=len(buttons)) is None
        for _ in (1, 2):
            for button in buttons:
                await self.press(remote, button, times=4)
        return _last_result(self.monitor, self.store, kind, types_clock(self.loop))


def types_clock(loop):
    import types

    return types.SimpleNamespace(t=loop.now)


async def test_a_known_kind_keeps_its_codes_with_listen_closed(fake_hass):
    bench = _Always(fake_hass)
    remote = _Remote(counter=_good_start(TWO))
    # Unknown, Listen closed: nothing is kept.
    await bench.press(remote, TWO[0])
    assert bench.store.get_all_devices() == []
    bench.window.open("multiple", RF_WINDOW_MAX_S)
    for k in range(5):
        await bench.press(remote, TWO[k % 2])
    bench.window.close()
    assert bench.kind().rolling_state == ROLLING_SUSPECTED
    result = await bench.recognize(remote)
    assert result["status"] == STATUS_RECOGNIZED and bench.kind() is None
    # Listen closed: another remote's first code of the kind is kept, on
    # the kind's card made again and marked.
    other = _Remote(NEIGHBOUR, counter=0x8000)
    await bench.press(other, TWO[0])
    kind = bench.kind()
    assert kind is not None and kind.rolling_state == ROLLING_SUSPECTED
    assert len(kind.signals) == 1


# ---------------------------------------------------------------------------
# 5. Same remote or another
# ---------------------------------------------------------------------------


async def test_the_same_remote_again_replaces_its_buttons_on_its_card(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    result = _state_of(monitor, own, clock)["result"]
    rows = [_rows(own, result["fingerprints"][str(i)])[0] for i in (1, 2)]
    for row, name in zip(rows, ("Up", "Down"), strict=True):
        await monitor.set_signal_alias(own.id, row.id, name)
    _kill_rules(own, store_)
    hair, fires = _wired_triggers(fake_hass, monitor)
    trigger = _trigger_on(hair, rows[0], "Up")
    await _five(fake_hass, monitor, clock, remote)
    assert fires == []
    again = await _recognize(fake_hass, monitor, clock, remote)
    assert again["card_id"] == own.id and again["keep_names"] is True
    assert _own_cards(store_) == [own]
    assert [r["name"] for r in own.rf_retired] == ["Up", "Down"]
    row = _rows(own, again["fingerprints"]["1"])[0]
    await monitor.set_signal_alias(own.id, row.id, "Up")
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert fires == [trigger.id]


async def test_another_remote_of_the_kind_gets_its_own_card(fake_hass):
    monitor, store_, clock, first, remote_a = await _session(fake_hass, TWO)
    rules_a = [dict(r) for r in first.rf_learned]
    rows_a = [(s.id, s.decoded_fingerprint) for s in first.signals]
    result_a = _state_of(monitor, first, clock)["result"]
    row_a = _rows(first, result_a["fingerprints"]["1"])[0]
    await monitor.set_signal_alias(first.id, row_a.id, "Up")
    hair, fires = _wired_triggers(fake_hass, monitor)
    trigger_a = _trigger_on(hair, row_a, "Up")
    remote_b = _Remote(NEIGHBOUR, counter=_good_start(TWO))
    await _five(fake_hass, monitor, clock, remote_b)
    result_b = await _recognize(fake_hass, monitor, clock, remote_b)
    second = store_.get_device(result_b["card_id"])
    assert second is not first and _own_cards(store_) == [first, second]
    assert result_b["keep_names"] is False and second.rf_retired == []
    assert first.rf_learned == rules_a
    assert [(s.id, s.decoded_fingerprint) for s in first.signals] == rows_a
    # A second remote's "Up" takes nothing of the first's.
    row_b = _rows(second, result_b["fingerprints"]["1"])[0]
    await monitor.set_signal_alias(second.id, row_b.id, "Up")
    assert trigger_a.decoded_fingerprint == row_a.decoded_fingerprint
    trigger_b = _trigger_on(hair, row_b, "Up B")
    # Interleaved presses land on their own cards and fire only their own
    # button's trigger.
    for _ in range(3):
        await _press(fake_hass, monitor, remote_a.press(TWO[0]), clock)
        await _press(fake_hass, monitor, remote_b.press(TWO[0]), clock)
    assert fires == [trigger_a.id, trigger_b.id] * 3
    # A thousand presses each, interleaved: every one named by its own
    # remote's rule, never the other's.
    rules = store_.learned_rules()
    owner = {rf_learn.record_fingerprint(r): c.id for c in (first, second)
             for r in c.rf_learned}
    wrong = 0
    for k in range(1000):
        for remote, card in ((remote_a, first), (remote_b, second)):
            for button in TWO:
                bits = _b(remote.serial, button, remote.counter + k)
                found = rf_learn.find("mc", 650, bits, rules, 0.15)
                wrong += found is None or owner[found] != card.id
    assert wrong == 0


async def test_each_channel_gets_a_card_of_its_own(fake_hass):
    """A channel field beside the serial (serial 16 bits, channel 8,
    then button, counter and hopping field): the channel's bits are among
    the remote's own positions, so each channel recognized in its own
    session is another remote, with its own card."""
    start = _good_start(TWO)

    class _Channel(_Remote):
        def __init__(self, channel):
            super().__init__(serial=(0x6B2D << 8) | channel, counter=start)

    one, two = _Channel(1), _Channel(2)
    monitor, store_, clock, _kind = await _marked(fake_hass, one, TWO)
    first = await _recognize(fake_hass, monitor, clock, one)
    await _five(fake_hass, monitor, clock, two)
    second = await _recognize(fake_hass, monitor, clock, two)
    assert first["card_id"] != second["card_id"]
    assert len(_own_cards(store_)) == 2


# ---------------------------------------------------------------------------
# 6. What went away
# ---------------------------------------------------------------------------


async def test_a_remotes_card_receives_no_unnamed_code(fake_hass):
    monitor, _store, clock, own, _remote = await _session(fake_hass, TWO)
    other = _Remote(NEIGHBOUR, counter=0x8000)
    for k in range(6):
        await _press(fake_hass, monitor, other.press(TWO[k % 2]), clock)
    assert all(rf_learn.is_learned(s.decoded_fingerprint) for s in own.signals)
    assert not hasattr(monitor, "recognize_again") and not hasattr(monitor, "unnamed_run")


# ---------------------------------------------------------------------------
# 7. Hidden and deleted cards
# ---------------------------------------------------------------------------


async def test_a_hidden_kinds_card_stops_growing_and_presses_still_land(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x8000).press(TWO[0]), clock)
    kind = store_.get_device_by_fingerprint(CARD)
    assert monitor.dismiss_device(kind.id) is True
    rows = len(kind.signals)
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x9000).press(TWO[1]), clock)
    assert len(kind.signals) == rows
    fp = _state_of(monitor, own, clock)["result"]["fingerprints"]["1"]
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert _rows(own, fp)[0].hit_count == 9


async def test_a_deleted_kinds_card_comes_back(fake_hass):
    monitor, store_, clock, _own, _remote = await _session(fake_hass, TWO)
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x8000).press(TWO[0]), clock)
    kind = store_.get_device_by_fingerprint(CARD)
    assert (await monitor.delete_sniffed_remote(kind.id))["success"] is True
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x9000).press(TWO[1]), clock)
    back = store_.get_device_by_fingerprint(CARD)
    assert back is not None and back.id != kind.id
    assert back.rolling_state == ROLLING_SUSPECTED


async def test_deleting_the_remotes_card_ends_its_rules_and_the_kinds_change(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    fp = _state_of(monitor, own, clock)["result"]["fingerprints"]["1"]
    hair, fires = _wired_triggers(fake_hass, monitor)
    trigger = _trigger_on(hair, _rows(own, fp)[0], "Up")
    assert (await monitor.delete_sniffed_remote(own.id))["success"] is True
    assert store_.learned_rules() == [] and store_.known_to_change(CARD) is False
    assert own.id not in monitor.recognize.card_ids()
    # The trigger stays, asleep; the press is an unread code again.
    assert hair.get_trigger(trigger.id) is trigger
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert fires == []
    kind = store_.get_device_by_fingerprint(CARD)
    assert kind is not None and kind.rolling_state == ROLLING_NONE


# ---------------------------------------------------------------------------
# 8. Triggers and Remotes follow identities, not cards
# ---------------------------------------------------------------------------


async def test_a_trigger_keeps_firing_through_the_kinds_card_coming_and_going(fake_hass):
    monitor, store_, clock, own, remote = await _session(fake_hass, TWO)
    fp = _state_of(monitor, own, clock)["result"]["fingerprints"]["2"]
    hair, fires = _wired_triggers(fake_hass, monitor)
    trigger = _trigger_on(hair, _rows(own, fp)[0], "Down")
    await _press(fake_hass, monitor, remote.press(TWO[1]), clock)
    await _press(fake_hass, monitor, _Remote(NEIGHBOUR, 0x8000).press(TWO[0]), clock)
    kind = store_.get_device_by_fingerprint(CARD)
    await _press(fake_hass, monitor, remote.press(TWO[1]), clock)
    await monitor.delete_sniffed_remote(kind.id)
    await _press(fake_hass, monitor, remote.press(TWO[1]), clock)
    assert fires == [trigger.id] * 3


async def test_a_remote_made_from_the_remotes_card_works(fake_hass):
    monitor, _store, clock, own, remote = await _session(fake_hass, TWO)
    hair, fires = _wired_triggers(fake_hass, monitor)
    monitor._hair_store = hair
    handset = TriggerRemote(name="Blind")
    hair.add_trigger_remote(handset)
    result = await monitor.copy_signals_to_trigger_remote(own.id, handset.id)
    assert len(result["triggers"]) == 2
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert len(fires) == 1


# ---------------------------------------------------------------------------
# The fake remote's walk, Listen closed after the first remote's marking
# ---------------------------------------------------------------------------


async def test_two_remotes_walk(fake_hass):
    bench = _Always(fake_hass)
    a = _Remote(counter=_good_start(TWO))
    bench.window.open("multiple", RF_WINDOW_MAX_S)
    for k in range(5):
        await bench.press(a, TWO[k % 2])
    bench.window.close()
    result_a = await bench.recognize(a)
    card_a = bench.store.get_device(result_a["card_id"])
    assert bench.kind() is None
    # A new remote: its first presses are kept with Listen closed, and
    # the kind's card is back and marked.
    b = _Remote(NEIGHBOUR, counter=_good_start(TWO))
    for k in range(5):
        await bench.press(b, TWO[k % 2])
    assert bench.kind().rolling_state == ROLLING_SUSPECTED
    result_b = await bench.recognize(b)
    card_b = bench.store.get_device(result_b["card_id"])
    assert card_b is not card_a and bench.kind() is None
    ups = []
    for card, result in ((card_a, result_a), (card_b, result_b)):
        row = _rows(card, result["fingerprints"]["1"])[0]
        ups.append(_trigger_on(bench.hair, row, f"Up {card.label}"))
    bench.fires.clear()
    for _ in range(3):
        await bench.press(a, TWO[0])
        await bench.press(b, TWO[0])
        await bench.press(a, TWO[1])
        await bench.press(b, TWO[1])
    assert bench.fires == [ups[0].id, ups[1].id] * 3
    for card, result in ((card_a, result_a), (card_b, result_b)):
        assert [_rows(card, result["fingerprints"][str(i)])[0].hit_count for i in (1, 2)] == [
            11, 11,
        ]


# ---------------------------------------------------------------------------
# A later session of the same remote: only the buttons it replaces go
# ---------------------------------------------------------------------------


FIVE = BUTTONS[:5]


async def _three_of_five(fake_hass):
    """Five buttons picked: buttons 4 and 5 are pressed the wrong way round
    in round 2 and in their retries, so three are recognized and two
    fail."""
    remote = _Remote(counter=_good_start(FIVE))
    monitor, store_, clock, kind = await _marked(fake_hass, remote, FIVE)
    monitor.recognize.start(kind.id, clock.t, buttons=5)
    await _round(fake_hass, monitor, clock, remote, FIVE)
    await _round(fake_hass, monitor, clock, remote, (*FIVE[:3], FIVE[4], FIVE[3]))
    while _state_of(monitor, kind, clock)["active"]:
        i = _state_of(monitor, kind, clock)["button"] - 1
        await _round(fake_hass, monitor, clock, remote, [FIVE[7 - i]])
    result = _last_result(monitor, store_, kind, clock)
    assert result["recognized"] == [1, 2, 3] and result["failed"] == [4, 5]
    own = store_.get_device(result["card_id"])
    return monitor, store_, clock, own, remote, result


async def test_recognizing_the_failed_buttons_keeps_the_others(fake_hass):
    monitor, store_, clock, own, remote, result = await _three_of_five(fake_hass)
    rows = [_rows(own, result["fingerprints"][str(i)])[0] for i in (1, 2, 3)]
    for row, name in zip(rows, ("Up", "Stop", "Down"), strict=True):
        await monitor.set_signal_alias(own.id, row.id, name)
    hair, fires = _wired_triggers(fake_hass, monitor)
    triggers = [_trigger_on(hair, row, row.alias) for row in rows]
    kind = store_.get_device_by_fingerprint(CARD)
    assert kind is not None and kind.rolling_state == ROLLING_SUSPECTED
    # The two others, alone, on the kind's card.
    await _five(fake_hass, monitor, clock, remote, FIVE[3:])
    again = await _recognize(fake_hass, monitor, clock, remote, FIVE[3:])
    assert again["card_id"] == own.id and again["recognized"] == [1, 2]
    assert again["keep_names"] is False
    assert own.rf_retired == [] and len(own.rf_learned) == 5
    assert [(r.id, r.alias) for r in own.signals if r in rows] == [
        (r.id, r.alias) for r in rows
    ]
    assert store_.get_device_by_fingerprint(CARD) is None
    fires.clear()
    for button in FIVE[:3]:
        await _press(fake_hass, monitor, remote.press(button), clock)
    assert fires == [t.id for t in triggers]


async def test_only_the_buttons_whose_rules_died_are_replaced(fake_hass):
    buttons = BUTTONS[:3]
    monitor, store_, clock, own, remote = await _session(fake_hass, buttons)
    result = _state_of(monitor, own, clock)["result"]
    rows = [_rows(own, result["fingerprints"][str(i)])[0] for i in (1, 2, 3)]
    for row, name in zip(rows, ("Up", "Stop", "Down"), strict=True):
        await monitor.set_signal_alias(own.id, row.id, name)
    # Buttons 1 and 2 die; button 3 still works.
    alive = dict(own.rf_learned[2])
    held = own.rf_learned.pop(2)
    _kill_rules(own, store_)
    own.rf_learned.append(held)
    hair, fires = _wired_triggers(fake_hass, monitor)
    triggers = [_trigger_on(hair, row, row.alias) for row in rows]
    stored = [read_bits(r.raw_timings) for r in rows[:2]]
    await _five(fake_hass, monitor, clock, remote, buttons[:2])
    again = await _recognize(fake_hass, monitor, clock, remote, buttons[:2])
    assert again["card_id"] == own.id and again["keep_names"] is True
    # The evidence: each new rule names its old row's stored press.
    for i, (fmt, bits) in enumerate(stored, start=1):
        new = next(r for r in own.rf_learned
                   if rf_learn.record_fingerprint(r) == again["fingerprints"][str(i)])
        assert rf_learn.find(fmt.coding, fmt.unit_us, bits, [new], 0.15)
    assert sorted(r["name"] for r in own.rf_retired) == ["Stop", "Up"]
    assert alive in own.rf_learned and len(own.rf_learned) == 3
    assert rows[2] in own.signals and rows[2].alias == "Down"
    new = [_rows(own, again["fingerprints"][str(i)])[0] for i in (1, 2)]
    for row, name in zip(new, ("Up", "Stop"), strict=True):
        await monitor.set_signal_alias(own.id, row.id, name)
    fires.clear()
    for button in buttons:
        await _press(fake_hass, monitor, remote.press(button), clock)
    assert fires == [t.id for t in triggers]


async def test_one_button_alone_twice_makes_two_cards(fake_hass):
    """With one rule a side nothing tells the remote's positions from the
    button's, and the values differ on the button: another remote."""
    one = BUTTONS[:1]
    monitor, store_, clock, first, remote = await _session(fake_hass, one)
    await _five(fake_hass, monitor, clock, remote, BUTTONS[1:2])
    again = await _recognize(fake_hass, monitor, clock, remote, BUTTONS[1:2])
    assert again["status"] == STATUS_RECOGNIZED
    assert again["card_id"] != first.id and len(_own_cards(store_)) == 2


async def test_one_neighbour_press_makes_a_card_with_the_line(fake_hass):
    """On a kind known to change, Listen closed: the first code of a
    neighbour's remote is kept on the kind's card, marked at once, so the
    card shows the line from that one press."""
    bench = _Always(fake_hass)
    remote = _Remote(counter=_good_start(TWO))
    bench.window.open("multiple", RF_WINDOW_MAX_S)
    for k in range(5):
        await bench.press(remote, TWO[k % 2])
    bench.window.close()
    await bench.recognize(remote)
    assert bench.kind() is None
    await bench.press(_Remote(NEIGHBOUR, counter=0x8000), TWO[0])
    kind = bench.kind()
    assert len(kind.signals) == 1
    assert kind.rolling_state == ROLLING_SUSPECTED and not kind.rolling_notice_dismissed
    assert bench.store.suspected_row(kind.signals[0]) is True


# ---------------------------------------------------------------------------
# Buttons retired on more than one card
# ---------------------------------------------------------------------------


async def _alone(fake_hass, monitor, clock, remote, button):
    """One button recognized alone on the kind's card; its result."""
    for _ in range(5):
        await _press(fake_hass, monitor, remote.press(button), clock)
    return await _recognize(fake_hass, monitor, clock, remote, (button,))


async def test_names_retired_on_two_cards_both_carry(fake_hass):
    from unittest.mock import MagicMock

    monitor, store_, clock, card_1, remote = await _session(fake_hass, BUTTONS[:1])
    result_2 = await _alone(fake_hass, monitor, clock, remote, BUTTONS[1])
    card_2 = store_.get_device(result_2["card_id"])
    assert card_2 is not card_1
    up, stop = card_1.signals[0], card_2.signals[0]
    await monitor.set_signal_alias(card_1.id, up.id, "Up")
    await monitor.set_signal_alias(card_2.id, stop.id, "Stop")
    _kill_rules(card_1, store_)
    _kill_rules(card_2, store_)
    hair, fires = _wired_triggers(fake_hass, monitor)
    triggers = [_trigger_on(hair, up, "Up"), _trigger_on(hair, stop, "Stop")]
    await _five(fake_hass, monitor, clock, remote, TWO)
    fake_hass.bus.async_fire = MagicMock()
    again = await _recognize(fake_hass, monitor, clock, remote, TWO)
    assert again["recognized"] == [1, 2] and again["keep_names"] is True
    assert again["card_id"] == card_1.id
    # One card remains, holding both records; the other is gone with its
    # result, and the panel is told so.
    assert _own_cards(store_) == [card_1] and store_.get_device(card_2.id) is None
    assert sorted(r["name"] for r in card_1.rf_retired) == ["Stop", "Up"]
    assert card_2.id not in monitor.recognize.card_ids()
    pushed = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
              if c.args[0] == EVENT_RECOGNIZE_UPDATED and c.args[1]["device_id"] == card_2.id]
    assert pushed and pushed[-1]["result"] is None and pushed[-1]["active"] is False
    for i, name in ((1, "Up"), (2, "Stop")):
        row = _rows(card_1, again["fingerprints"][str(i)])[0]
        await monitor.set_signal_alias(card_1.id, row.id, name)
    fires.clear()
    for button in TWO:
        await _press(fake_hass, monitor, remote.press(button), clock)
    assert fires == [t.id for t in triggers]


# ---------------------------------------------------------------------------
# A cross-matching fob: the old rule names the new presses, the new rule
# fails the old stored press
# ---------------------------------------------------------------------------


OTHER_SERIAL = SERIAL ^ 0x000100  # one serial bit the rules hold


def _loosen(card, store_, buttons):
    """Make some of a card's rules stop holding the one serial bit where
    the other fob differs, so they name its presses too. Rows follow."""
    bit = 1 << (64 - 1 - 15)
    for i in buttons:
        rule = card.rf_learned[i]
        old = rf_learn.record_fingerprint(rule)
        width = len(rule["mask"])
        mask = int(rule["mask"], 16) & ~bit
        value = int(rule["value"], 16) & ~bit
        loose = dict(rule, mask=f"{mask:0{width}x}", value=f"{value:0{width}x}")
        card.rf_learned[i] = loose
        for row in card.signals:
            if row.decoded_fingerprint == old:
                store_.forget_signal(row)
                row.decoded_fingerprint = rf_learn.record_fingerprint(loose)
                store_.index_signal(card, row)


async def _other_fob_session(fake_hass, monitor, store_, clock, card_1, loosen):
    """The other fob recognized on the kind's card, both buttons; fob 1's
    rules ``loosen`` are made to name its presses as the session finishes.
    Through the monitor a press one live rule names is filed on that
    rule's card and never counted by a session, so only a press two
    rules name, or a rule that changed while the session ran, can be
    named by an old rule at the finish. Returns the result, wherever it
    went."""
    from unittest.mock import MagicMock, patch

    other = _Remote(OTHER_SERIAL, counter=_good_start(TWO))
    await _five(fake_hass, monitor, clock, other, TWO)
    kind = store_.get_device_by_fingerprint(CARD)
    weigh = monitor.recognize._weigh

    def loosened(*args):
        _loosen(card_1, store_, loosen)
        return weigh(*args)

    fake_hass.bus.async_fire = MagicMock()
    with patch.object(monitor.recognize, "_weigh", side_effect=loosened):
        assert monitor.recognize.start(kind.id, clock.t, buttons=2) is None
        await _round(fake_hass, monitor, clock, other, TWO)
        await _round(fake_hass, monitor, clock, other, TWO)
    results = [c.args[1]["result"] for c in fake_hass.bus.async_fire.call_args_list
               if c.args[0] == EVENT_RECOGNIZE_UPDATED and c.args[1].get("result")]
    return results[-1], kind, other


async def test_a_cross_matching_button_is_left_as_it_was(fake_hass):
    """The old rule names the new presses of button 1 and the new rule
    fails the old button's stored press: another remote's button. Fob 1
    keeps it, its row, name and rule; button 1 is not recognized. Button
    2 is recognized beside fob 1's: the loosened rule no longer holds the
    bit where the fobs differ, so on the positions both sets hold they
    agree (``same_remote``), which adds and takes nothing."""
    monitor, store_, clock, card_1, remote = await _session(fake_hass, TWO)
    up = _rows(card_1, _state_of(monitor, card_1, clock)["result"]["fingerprints"]["1"])[0]
    await monitor.set_signal_alias(card_1.id, up.id, "Up")
    result, _kind, _other = await _other_fob_session(
        fake_hass, monitor, store_, clock, card_1, [0],
    )
    assert result["status"] == STATUS_RECOGNIZED
    assert result["recognized"] == [2] and result["failed"] == [1]
    assert result["card_id"] == card_1.id and len(_own_cards(store_)) == 1
    assert len(card_1.rf_learned) == 3 and card_1.rf_retired == []
    assert up in card_1.signals and up.alias == "Up"
    assert up.decoded_fingerprint == rf_learn.record_fingerprint(card_1.rf_learned[0])
    hair, fires = _wired_triggers(fake_hass, monitor)
    trigger = _trigger_on(hair, up, "Up")
    await _press(fake_hass, monitor, remote.press(TWO[0]), clock)
    assert fires == [trigger.id]


async def test_every_button_cross_matching_changes_nothing(fake_hass):
    monitor, store_, clock, card_1, _remote = await _session(fake_hass, TWO)
    result, kind, _other = await _other_fob_session(
        fake_hass, monitor, store_, clock, card_1, [0, 1],
    )
    rules = [dict(r) for r in card_1.rf_learned]
    assert len(rules) == 2
    assert result["status"] == "not_recognized" and result["card_id"] == kind.id
    assert result["failed"] == [1, 2] and result["recognized"] == []
    assert _own_cards(store_) == [card_1] and card_1.rf_learned == rules
    assert card_1.rf_retired == [] and store_.get_device(kind.id) is kind
