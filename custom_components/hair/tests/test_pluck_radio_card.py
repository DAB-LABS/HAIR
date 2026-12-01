"""A plucked or clipped remote is one kind: infrared or radio (GH #339).

Plucking a Broadlink store that held RM4 Pro radio codes made a remote
whose rows were radio but whose card said nothing, so the panel read it
as infrared and Make a Device offered infrared emitters. Now a store's
infrared and radio codes under one name land on two cards with that
name, one of each kind, as the Sniffer keeps one kind per remote it
hears; a re-pluck lands on the same two cards; a Clipper file of both
kinds clips onto two remotes; and cards plucked before the fix are split
or marked on load, with the link to a Device or Remote made from them
following the half that holds its codes.

Every code here is synthetic, in the layout each store uses.
"""
from __future__ import annotations

import base64
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.hair.const import MEDIUM_IR, MEDIUM_RF
from custom_components.hair.models import (
    IRCommand,
    IRTrigger,
    UnknownDevice,
    UnknownSignal,
)
from custom_components.hair.tests.test_rf_paste import IT104_B64
from custom_components.hair.tests.test_websocket_api import _make_signal_monitor
from custom_components.hair.websocket_api import _unknown_device_summary

from .test_learned_code_stores import BROADLINK_STORE, _broadlink_code, _write_store
from .test_learned_store_ws import _result, _wire
from .test_pluck_ghost_doors import BROADLINK_ID, _import
from .test_rf_paste_rm4_header import GAP, LONG, SHORT, _ticks

PRONTO = "0000 006D 0002 0000 0010 0010 0010 0010"


def _b64(packet: bytes) -> str:
    return base64.b64encode(packet).decode("ascii")


def _ir(n: int = 0) -> str:
    return _broadlink_code([9000, -4500, *([560, -1690] * n), 560, -560, 560])


def _radio(button: str = "101100101001100111010010", carrier: int = 433_920) -> str:
    """An RM4 Pro capture of a made-up fixed code, eight frames."""
    frame: list[int] = []
    for bit in button:
        frame += [LONG, -SHORT] if bit == "1" else [SHORT, -LONG]
    frame += [SHORT, -GAP]
    body = carrier.to_bytes(4, "little") + _ticks(frame * 8) + bytes([0, 0x05, 0xDC])
    return _b64(bytes([0xB1, 0xC0]) + len(body).to_bytes(2, "little") + body)


_OTHER = "011010011100101010010110"


def _cards(store, subdevice: str) -> dict[str, UnknownDevice]:
    found = [d for d in store.get_all_devices() if d.store_subdevice == subdevice]
    assert len({d.medium for d in found}) == len(found), "two cards of one kind"
    return {d.medium: d for d in found}


def _filed_on(store, signal_id: str) -> set[str]:
    """The cards the signal index files a row under."""
    return {
        dev.id
        for bucket in store._sig_index.values()
        for dev, sig in bucket
        if sig.id == signal_id
    }


class TestAPluck:
    async def test_a_sub_device_of_radio_codes_is_a_radio_card(self, fake_hass, tmp_path):
        _write_store(tmp_path, BROADLINK_STORE, {"plugs": {
            "on": _radio(),
            "off": _radio(_OTHER, 315_000),
        }})
        store = _wire(fake_hass, tmp_path)
        _result(await _import(fake_hass, BROADLINK_ID, "plugs"))
        card = _cards(store, "plugs")[MEDIUM_RF]
        assert len(card.signals) == 2
        assert _unknown_device_summary(card)["medium"] == MEDIUM_RF
        # It survives a save and a load, as a Sniffer card does.
        assert UnknownDevice.from_dict(card.to_dict()).medium == MEDIUM_RF

    async def test_an_infrared_sub_device_is_unchanged(self, fake_hass, tmp_path):
        _write_store(tmp_path, BROADLINK_STORE, {"tv": {"power": _ir()}})
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "tv")
        cards = _cards(store, "tv")
        assert list(cards) == [MEDIUM_IR]
        assert "medium" not in _unknown_device_summary(cards[MEDIUM_IR])

    async def test_a_sub_device_of_both_kinds_is_two_cards(self, fake_hass, tmp_path):
        _write_store(tmp_path, BROADLINK_STORE, {"mixed": {
            "power": _ir(),
            "gate": _radio(),
        }})
        store = _wire(fake_hass, tmp_path)
        result = _result(await _import(fake_hass, BROADLINK_ID, "mixed"))
        cards = _cards(store, "mixed")
        assert sorted(cards) == [MEDIUM_IR, MEDIUM_RF]
        # One name, told apart by kind (the follow-up's "(IR)" and "(RF)").
        assert cards[MEDIUM_IR].label.removesuffix(" (IR)") == (
            cards[MEDIUM_RF].label.removesuffix(" (RF)")
        )
        assert [s.medium for s in cards[MEDIUM_IR].signals] == [MEDIUM_IR]
        assert [s.medium for s in cards[MEDIUM_RF].signals] == [MEDIUM_RF]
        assert result["remotes"] == 2
        assert sorted(result["device_ids"]) == sorted(c.id for c in cards.values())

    async def test_a_re_pluck_lands_on_the_same_two_cards(self, fake_hass, tmp_path):
        _write_store(tmp_path, BROADLINK_STORE, {"mixed": {
            "power": _ir(), "gate": _radio(),
        }})
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "mixed")
        ids = {k: c.id for k, c in _cards(store, "mixed").items()}
        _write_store(tmp_path, BROADLINK_STORE, {"mixed": {
            "power": _ir(), "vol": _ir(1), "gate": _radio(), "door": _radio(_OTHER),
        }})
        second = _result(await _import(fake_hass, BROADLINK_ID, "mixed"))
        assert second["already_present"] == 2
        cards = _cards(store, "mixed")
        assert {k: c.id for k, c in cards.items()} == ids
        assert len(cards[MEDIUM_IR].signals) == 2
        assert len(cards[MEDIUM_RF].signals) == 2

    async def test_a_re_pluck_splits_a_card_plucked_before_the_fix(
        self, fake_hass, tmp_path
    ):
        _write_store(tmp_path, BROADLINK_STORE, {"mixed": {
            "power": _ir(), "gate": _radio(),
        }})
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "mixed")
        cards = _cards(store, "mixed")
        # Fold it back into one card, as 1.5.0 left it.
        old = cards[MEDIUM_IR]
        old.signals += cards[MEDIUM_RF].signals
        store.remove_device(cards[MEDIUM_RF].id)
        second = _result(await _import(fake_hass, BROADLINK_ID, "mixed"))
        assert second["already_present"] == 2
        cards = _cards(store, "mixed")
        assert cards[MEDIUM_IR].id == old.id
        assert sorted(cards) == [MEDIUM_IR, MEDIUM_RF]


class TestOnLoad:
    def _store(self, fake_hass):
        return _make_signal_monitor(fake_hass)._signal_store

    def _row(self, medium: str, n: int) -> UnknownSignal:
        return UnknownSignal(fingerprint=f"fp{n}", byte_hash=f"h{n}", medium=medium)

    def _add(self, store, source: str, *media: str) -> UnknownDevice:
        device = UnknownDevice(
            fingerprint=f"{source}:{len(media)}", source=source, label="Den",
            store_integration="broadlink", store_id="s", store_subdevice="den",
        )
        device.signals = [self._row(m, i) for i, m in enumerate(media)]
        store.add_device(device)
        for row in device.signals:
            store.index_signal(device, row)
        return device

    def _hair(self, devices=None, remotes=None):
        """A HAIR store holding Devices and Remotes made from a card."""
        devices, remotes = devices or {}, remotes or {}
        hair = MagicMock()
        hair.get_device = lambda i: devices.get(i)
        hair.get_trigger_remote = lambda i: object() if i in remotes else None
        hair.get_triggers_for_remote = lambda i: remotes.get(i, [])
        return hair

    def _device(self, *media: str):
        device = MagicMock()
        device.commands = [IRCommand(name=f"c{i}", code="x", medium=m)
                           for i, m in enumerate(media)]
        return device

    def test_a_plucked_card_of_both_kinds_is_split_in_two(self, fake_hass):
        store = self._store(fake_hass)
        card = self._add(store, "plucked", MEDIUM_IR, MEDIUM_RF, MEDIUM_RF)
        radio_ids = [s.id for s in card.signals[1:]]
        assert store.settle_card_media() == 2  # the split, and the pair named
        cards = _cards(store, "den")
        assert cards[MEDIUM_IR] is card  # the card keeps its id
        assert [s.medium for s in card.signals] == [MEDIUM_IR]
        half = cards[MEDIUM_RF]
        assert [s.id for s in half.signals] == radio_ids  # rows move as they are
        assert (half.label, half.store_id, half.source) == ("Den (RF)", "s", "plucked")
        assert half.fingerprint == f"plucked:{half.id}"
        # The signal index files each radio row on its new card only.
        assert all(_filed_on(store, i) == {half.id} for i in radio_ids)
        # Settled: a second load changes nothing and saves nothing.
        assert store.settle_card_media() == 0

    def test_the_link_follows_the_half_that_holds_its_codes(self, fake_hass):
        store = self._store(fake_hass)
        hair = self._hair(
            devices={"radio-dev": self._device(MEDIUM_RF),
                     "both-dev": self._device(MEDIUM_IR, MEDIUM_RF)},
            remotes={"radio-rem": [IRTrigger(name="t", medium=MEDIUM_RF)]},
        )
        to_radio = self._add(store, "plucked", MEDIUM_IR, MEDIUM_RF)
        to_radio.promoted_to, to_radio.promoted_to_remote = "radio-dev", "radio-rem"
        store.settle_card_media(hair)
        half = _cards(store, "den")[MEDIUM_RF]
        assert (half.promoted_to, half.promoted_to_remote) == ("radio-dev", "radio-rem")
        assert (to_radio.promoted_to, to_radio.promoted_to_remote) == (None, None)

        store2 = self._store(fake_hass)
        both = self._add(store2, "plucked", MEDIUM_IR, MEDIUM_RF)
        both.promoted_to = "both-dev"
        store2.settle_card_media(hair)
        cards = _cards(store2, "den")
        assert cards[MEDIUM_IR].promoted_to == cards[MEDIUM_RF].promoted_to == "both-dev"

    def test_an_infrared_or_missing_link_stays_put(self, fake_hass):
        store = self._store(fake_hass)
        hair = self._hair(devices={"ir-dev": self._device(MEDIUM_IR)})
        card = self._add(store, "plucked", MEDIUM_IR, MEDIUM_RF)
        card.promoted_to, card.promoted_to_remote = "ir-dev", "gone"
        store.settle_card_media(hair)
        half = _cards(store, "den")[MEDIUM_RF]
        assert (card.promoted_to, card.promoted_to_remote) == ("ir-dev", "gone")
        assert (half.promoted_to, half.promoted_to_remote) == (None, None)

    def test_single_kind_cards_are_marked_not_split(self, fake_hass):
        store = self._store(fake_hass)
        plucked = self._add(store, "plucked", MEDIUM_RF, MEDIUM_RF)
        clipped = self._add(store, "manual", MEDIUM_RF)
        heard = self._add(store, "sniffed", MEDIUM_RF)  # the Sniffer's own call
        user_mixed = self._add(store, "manual", MEDIUM_IR, MEDIUM_RF)
        empty = self._add(store, "plucked")
        empty.store_subdevice = "attic"  # its own name, not a pair with `plucked`
        assert store.settle_card_media() == 2
        assert (plucked.medium, clipped.medium) == (MEDIUM_RF, MEDIUM_RF)
        assert (heard.medium, user_mixed.medium, empty.medium) == (MEDIUM_IR,) * 3
        assert len(store.get_all_devices()) == 5  # nothing split

    def test_removing_the_last_infrared_code_makes_it_radio(self, fake_hass):
        store = self._store(fake_hass)
        card = self._add(store, "manual", MEDIUM_IR, MEDIUM_RF)
        assert card.remove_signal_by_id(card.signals[0].id)
        assert card.medium == MEDIUM_RF


class TestTheClipper:
    @pytest.fixture
    def monitor(self, fake_hass):
        monitor = _make_signal_monitor(fake_hass)
        monitor._signal_store.async_save = AsyncMock()
        return monitor

    @pytest.mark.asyncio
    async def test_a_clip_of_radio_codes_is_a_radio_card(self, monitor):
        remote = await monitor.create_manual_remote("Fobs")
        assert (await monitor.create_manual_rf_signal(remote.id, IT104_B64))["success"]
        card = monitor._signal_store.get_device(remote.id)
        assert card.medium == MEDIUM_RF
        assert _unknown_device_summary(card)["medium"] == MEDIUM_RF

    @pytest.mark.asyncio
    async def test_a_file_of_one_kind_is_one_remote(self, monitor):
        result = await monitor.import_manual_remote(
            "TV", [{"name": "Power", "code": PRONTO}]
        )
        assert result["imported"] == 1 and len(result["device_ids"]) == 1
        card = monitor._signal_store.get_device(result["device"]["id"])
        assert card.medium == MEDIUM_IR
