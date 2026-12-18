"""A new unread radio code joins the old card of its kind.

A remote filed before cards were keyed by kind sits on a card keyed by
its pulse count. A button of it first heard now is a code of the same
kind: when exactly one sniffed radio card holds codes of that kind and
no card keyed by kind exists yet, the code joins that card, so the
remote stays on one card. Two such cards, or none, and the code gets a
card of its kind, as before. A card whose codes a reader reads never
takes an unread code. Every code here is made up.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_family, rf_format, rf_frames
from custom_components.hair.const import MEDIUM_RF
from custom_components.hair.signal_monitor import unread_kind
from custom_components.hair.tests.test_rf_family_mc64 import _bytes as _mc_bytes
from custom_components.hair.tests.test_rf_family_mc64 import _capture as _mc_capture
from custom_components.hair.tests.test_rf_family_wistar import _frame as _ws_frame
from custom_components.hair.tests.test_rf_fan_remote import _frame as _fan_frame
from custom_components.hair.tests.test_rf_hear import _monitor
from custom_components.hair.tests.test_rf_rolling_pairing import _hear, _triggers

KIND = "DEV:RF:fmt:mc:650:64"
_CACHES = ("_family_of", "_rolling_family", "_rolling_identity", "_fixed_identity")


def _clear():
    for name in _CACHES:
        getattr(rf_family, name).cache_clear()


@pytest.fixture(autouse=True)
def _fresh_caches():
    _clear()
    yield
    _clear()


def _readers_off(monkeypatch, *keys):
    table = {k: v for k, v in rf_family.FAMILIES.items() if k not in keys}
    monkeypatch.setattr(rf_family, "FAMILIES", table)
    _clear()


@pytest.fixture
def unread(monkeypatch):
    """MC64 and Wistar frames are codes no reader reads."""
    _readers_off(monkeypatch, "mc64", "wistar")


def _cards(store):
    return {device.fingerprint: len(device.signals) for device in store.get_all_devices()}


def _ws_capture(**kwargs):
    return _ws_frame(**kwargs) * 4


async def _old(fake_hass, monitor, captures):
    """File captures as a build before kinds did: by pulse count."""
    with patch.object(rf_format, "format_key", MagicMock(return_value=None)):
        await _hear(fake_hass, monitor, captures)


def _old_key(capture):
    return rf_frames.analyze(capture).device_key


def _two_counters_on_two_cards():
    """Two MC64 codes whose pulse counts differ: two old cards."""
    first = _mc_capture(_mc_bytes(counter=10))
    for counter in range(11, 400):
        other = _mc_capture(_mc_bytes(counter=counter))
        if _old_key(other) != _old_key(first):
            return first, other
    raise AssertionError("no second pulse count")


def _merge(store, into, *others):
    """Rows of other cards moved onto one, as a store loaded from disk
    may hold them."""
    for other in others:
        into.signals.extend(other.signals)
        store.remove_device(other.id)
    store.rebuild_signal_index()


@pytest.mark.asyncio
class TestOneOldCard:
    async def test_new_codes_join_it(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        old_key = _old_key(old)
        assert _cards(store) == {old_key: 1}

        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16, button=2))])
        assert _cards(store) == {old_key: 2}
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=700, button=4))])
        assert _cards(store) == {old_key: 3}

    async def test_a_new_button_pressed_again_stays_on_its_row(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        new = _mc_capture(_mc_bytes(counter=16, button=2))
        await _hear(fake_hass, monitor, [new, old, new])
        assert _cards(store) == {_old_key(old): 2}

    async def test_no_old_card_makes_a_card_of_its_kind(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=10))])
        assert _cards(store) == {KIND: 1}

    async def test_a_card_of_its_kind_wins_over_an_old_card(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        # A card of the kind is already there (another remote's code,
        # filed while the old card was not looked at).
        other_remote = _mc_capture(_mc_bytes(address=(0x11, 0x22, 0x33), counter=5))
        with patch.object(store, "card_of_kind", MagicMock(return_value=None)):
            await _hear(fake_hass, monitor, [other_remote])
        assert _cards(store) == {_old_key(old): 1, KIND: 1}
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=900, button=4))])
        assert _cards(store) == {_old_key(old): 1, KIND: 2}


@pytest.mark.asyncio
class TestNoGuess:
    async def test_two_old_cards_of_the_kind(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        first, second = _two_counters_on_two_cards()
        await _old(fake_hass, monitor, [first, second])
        before = _cards(store)
        assert len(before) == 2
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=3000, button=4))])
        assert _cards(store) == {**before, KIND: 1}

    async def test_another_unit_is_another_kind(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10), half=800.0)
        await _old(fake_hass, monitor, [old])
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16))])
        assert _cards(store) == {_old_key(old): 1, KIND: 1}

    async def test_a_unit_within_fifteen_percent_is_the_kind(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10), half=700.0)
        await _old(fake_hass, monitor, [old])
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16))])
        assert _cards(store) == {_old_key(old): 2}

    async def test_another_length_is_another_kind(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _ws_capture()
        await _old(fake_hass, monitor, [old])
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16))])
        assert _cards(store) == {_old_key(old): 1, KIND: 1}

    async def test_another_coding_is_another_kind(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _old(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=10))])
        assert store.card_of_kind("DEV:RF:fmt:pwm:650:64", unread_kind) is None
        assert store.card_of_kind("DEV:RF:fmt:ppm:650:64", unread_kind) is None
        assert store.card_of_kind(KIND, unread_kind) is not None

    async def test_a_card_of_mixed_kinds(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old, _ws_capture()])
        assert len(_cards(store)) == 2
        mc_card = store.get_device_by_fingerprint(_old_key(old))
        others = [d for d in store.get_all_devices() if d is not mc_card]
        _merge(store, mc_card, *others)
        assert _cards(store) == {_old_key(old): 2}
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16))])
        assert _cards(store) == {_old_key(old): 2, KIND: 1}


@pytest.mark.asyncio
class TestReadCardsNeverTakeAnUnreadCode:
    async def test_old_mc64_rows(self, fake_hass, monkeypatch):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        _readers_off(monkeypatch, "mc64")
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        monkeypatch.undo()
        _clear()
        # The reader is back: the old rows read as MC64. A code of the
        # same kind the reader does not read (its check byte is wrong).
        await _hear(fake_hass, monitor, [
            _mc_capture(_mc_bytes(counter=16, good_check=False)),
        ])
        assert _cards(store) == {_old_key(old): 1, KIND: 1}

    async def test_old_wistar_rows(self, fake_hass, monkeypatch):
        monitor, store = _monitor(fake_hass)
        _readers_off(monkeypatch, "wistar")
        old = _ws_capture()
        await _old(fake_hass, monitor, [old])
        monkeypatch.undo()
        _clear()
        kind = rf_format.read_format(_ws_frame()).key
        assert store.card_of_kind(kind, unread_kind) is None

    async def test_old_fan_remote_rows(self, fake_hass, monkeypatch):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        _readers_off(monkeypatch, "uc7078t")
        old = _fan_frame("01101", 0x20) * 4
        await _old(fake_hass, monitor, [old, _fan_frame("01101", 0x10) * 4])
        monkeypatch.undo()
        _clear()
        assert rf_family.fixed_identity(
            _fan_frame("01101", 0x20), frequency_hz=303_875_000
        ) is not None
        before = _cards(store)
        # Whatever kind its frames are, the card is never one for an
        # unread code: its rows are read.
        read = rf_format.read_format(_fan_frame("01101", 0x20))
        for kind in ([read.key] if read else []) + [
            "DEV:RF:fmt:pwm:1050:12", "DEV:RF:fmt:ppm:600:12", KIND,
        ]:
            assert store.card_of_kind(kind, unread_kind) is None
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16, good_check=False))])
        assert _cards(store) == {**before, KIND: 1}


@pytest.mark.asyncio
class TestHiddenAndOtherCards:
    async def test_a_hidden_old_card_takes_the_code_and_stays_hidden(
        self, fake_hass, unread,
    ):
        """As on a hidden card of its kind: the new code is not stored
        and nothing reaches the live feed; the card is not shown again."""
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        card = store.get_device_by_fingerprint(_old_key(old))
        assert monitor.dismiss_device(card.id)
        fake_hass.bus.async_fire.reset_mock()
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16, button=2))])
        assert _cards(store) == {_old_key(old): 1}
        assert card.dismissed and store.is_dismissed(_old_key(old))
        fired = [c.args[1] for c in fake_hass.bus.async_fire.call_args_list
                 if len(c.args) > 1 and isinstance(c.args[1], dict)]
        assert {"device_fingerprint": _old_key(old)} in fired

    @pytest.mark.parametrize("source", ["manual", "plucked", "echo"])
    async def test_clipped_plucked_and_mirror_cards(self, fake_hass, unread, source):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        store.get_device_by_fingerprint(_old_key(old)).source = source
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=16))])
        assert _cards(store) == {_old_key(old): 1, KIND: 1}

    async def test_an_infrared_card(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        old = _mc_capture(_mc_bytes(counter=10))
        await _old(fake_hass, monitor, [old])
        card = store.get_device_by_fingerprint(_old_key(old))
        assert card.medium == MEDIUM_RF
        card.medium = "ir"
        for signal in card.signals:
            signal.medium = "ir"
        assert store.card_of_kind(KIND, unread_kind) is None

    async def test_a_card_of_its_kind_is_not_searched_again(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear(fake_hass, monitor, [_mc_capture(_mc_bytes(counter=10))])
        assert store.card_of_kind(KIND, unread_kind) is None


@pytest.mark.asyncio
class TestRowsLookedAt:
    async def test_the_first_rows_decide(self, fake_hass, unread):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        captures = [_mc_capture(_mc_bytes(counter=c, button=b))
                    for c, b in ((10, 1), (16, 2), (40, 4), (90, 8), (150, 16),
                                 (220, 32), (300, 64), (390, 128))]
        await _old(fake_hass, monitor, [*captures, _ws_capture()])
        cards = store.get_all_devices()
        wistar = [d for d in cards if d.fingerprint == _old_key(_ws_capture())]
        main = next(d for d in cards if d not in wistar)
        _merge(store, main, *[d for d in cards if d is not main and d not in wistar])
        _merge(store, main, *wistar)
        assert len(main.signals) == len(captures) + 1
        assert main.signals[-1].raw_timings is not None
        # Eight rows of the kind first; the ninth, of another kind, is
        # past the rows looked at.
        assert store.card_of_kind(KIND, unread_kind) == main.fingerprint
