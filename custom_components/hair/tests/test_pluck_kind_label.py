"""A Plucker card shows its kind, and a split name says which is which.

Follow-up to GH #339: a store name holding both infrared and radio codes
plucks as two cards. They are named "Living Room (IR)" and "Living Room
(RF)" while both still carry the shared name, so a card the user renamed
is never touched; a name of one kind stays as it is. The Clipper file
import that splits does the same, and cards split before this are named
on load. The suffix is a saved name, so it is the same in every
language. Every Plucker card shows the kind glyph the Sniffer's and the
Devices tab's cards show, in the drag-handle slot as the Sniffer has it.

Every code here is synthetic.
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from custom_components.hair.const import MEDIUM_IR, MEDIUM_RF
from custom_components.hair.models import UnknownDevice, UnknownSignal
from custom_components.hair.tests.test_websocket_api import _make_signal_monitor

from .test_learned_code_stores import BROADLINK_STORE, _write_store
from .test_learned_store_ws import _result, _wire
from .test_pluck_ghost_doors import BROADLINK_ID, _import
from .test_pluck_radio_card import PRONTO, _cards, _ir, _radio
from .test_rf_wigs import frame, keyfob  # noqa: F401  (fixtures)

PLUCK = Path(__file__).parent.parent / "frontend" / "src" / "ir-pluck.ts"


class TestAPluck:
    async def test_a_split_name_says_which_is_which(self, fake_hass, tmp_path):
        _write_store(tmp_path, BROADLINK_STORE, {"Living Room": {
            "power": _ir(), "gate": _radio(),
        }})
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "Living Room")
        cards = _cards(store, "Living Room")
        base = cards[MEDIUM_IR].label.removesuffix(" (IR)")
        assert cards[MEDIUM_IR].label == f"{base} (IR)"
        assert cards[MEDIUM_RF].label == f"{base} (RF)"

    async def test_a_name_of_one_kind_stays_as_it_is(self, fake_hass, tmp_path):
        _write_store(
            tmp_path, BROADLINK_STORE, {"tv": {"power": _ir()}, "plugs": {"on": _radio()}}
        )
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "tv")
        await _import(fake_hass, BROADLINK_ID, "plugs")
        for name in ("tv", "plugs"):
            (card,) = _cards(store, name).values()
            assert not card.label.endswith((" (IR)", " (RF)"))

    async def test_a_re_pluck_keeps_the_names_and_a_rename(self, fake_hass, tmp_path):
        _write_store(tmp_path, BROADLINK_STORE, {"den": {"power": _ir(), "gate": _radio()}})
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "den")
        cards = _cards(store, "den")
        named = cards[MEDIUM_IR].label
        cards[MEDIUM_RF].label = "Gate"  # the user's own name
        _result(await _import(fake_hass, BROADLINK_ID, "den"))
        cards = _cards(store, "den")
        assert (cards[MEDIUM_IR].label, cards[MEDIUM_RF].label) == (named, "Gate")

    async def test_a_store_name_that_gains_its_other_kind_is_named(
        self, fake_hass, tmp_path
    ):
        _write_store(tmp_path, BROADLINK_STORE, {"den": {"power": _ir()}})
        store = _wire(fake_hass, tmp_path)
        await _import(fake_hass, BROADLINK_ID, "den")
        (only,) = _cards(store, "den").values()
        base = only.label
        _write_store(tmp_path, BROADLINK_STORE, {"den": {"power": _ir(), "gate": _radio()}})
        await _import(fake_hass, BROADLINK_ID, "den")
        cards = _cards(store, "den")
        assert cards[MEDIUM_IR] is only
        assert (only.label, cards[MEDIUM_RF].label) == (f"{base} (IR)", f"{base} (RF)")


class TestOnLoad:
    def _pair(self, store, ir_label: str, rf_label: str):
        made = []
        for medium, label in ((MEDIUM_IR, ir_label), (MEDIUM_RF, rf_label)):
            card = UnknownDevice(
                fingerprint=f"plucked:{medium}", source="plucked", label=label,
                store_integration="broadlink", store_id="s", store_subdevice="den",
                medium=medium,
            )
            card.signals = [UnknownSignal(fingerprint=f"fp{medium}", byte_hash=medium,
                                          medium=medium)]
            store.add_device(card)
            made.append(card)
        return made

    def test_a_pair_split_before_is_named_once(self, fake_hass):
        store = _make_signal_monitor(fake_hass)._signal_store
        ir, rf = self._pair(store, "Den", "Den")
        assert store.settle_card_media() == 1
        assert (ir.label, rf.label) == ("Den (IR)", "Den (RF)")
        assert store.settle_card_media() == 0  # safe to run again

    def test_a_pair_the_user_renamed_is_left_alone(self, fake_hass):
        store = _make_signal_monitor(fake_hass)._signal_store
        ir, rf = self._pair(store, "Den", "Den gate")
        assert store.settle_card_media() == 0
        assert (ir.label, rf.label) == ("Den", "Den gate")


class TestTheClipper:
    @pytest.fixture
    def monitor(self, fake_hass):
        monitor = _make_signal_monitor(fake_hass)
        monitor._signal_store.async_save = AsyncMock()
        return monitor

    def _entries(self, wig_frame):
        return [
            {"name": "Power", "code": PRONTO},
            {"name": "Open", "medium": "rf",
             "rf": {"frequency_hz": 433_920_000, "frame": wig_frame, "modulation": "ook"}},
        ]

    @pytest.mark.asyncio
    async def test_a_file_of_both_kinds_names_both_and_merges_again(
        self, monitor, frame  # noqa: F811  (the wig tests' fixture)
    ):
        first = await monitor.import_manual_remote("Keyfob", self._entries(frame))
        cards = {c.medium: c for c in monitor._signal_store.get_all_devices()}
        assert (cards[MEDIUM_IR].label, cards[MEDIUM_RF].label) == (
            "Keyfob (IR)", "Keyfob (RF)")
        again = await monitor.import_manual_remote(
            "Keyfob", self._entries(frame), merge_existing=True
        )
        assert sorted(again["device_ids"]) == sorted(first["device_ids"])
        assert len(monitor._signal_store.get_all_devices()) == 2


class TestThePanel:
    def _src(self) -> str:
        return re.sub(r"\s+", " ", PLUCK.read_text())

    def test_the_glyph_is_the_drag_handle_as_in_the_sniffer(self):
        src = self._src()
        assert 'handle: ".remote-handle",' in src
        handle = src.split('<button class="remote-handle"', 1)[1].split("</button>", 1)[0]
        assert "${renderProtoGlyph(unknownKind(d.medium), 18)}" in handle
        assert '<ha-svg-icon class="remote-grip" .path=${ICON_GRIP}>' in handle
        # It swaps to the grip on hover or focus, and the glyph stays on touch.
        assert "@media (hover: hover) { .remote-handle:hover .handle-glyph," in src
        assert "protoGlyphStyles" in src.split("static styles", 1)[1][:400]

    def test_the_glyph_is_grey_at_rest_as_the_sniffers_and_the_grip_is_slate(self):
        src = self._src()
        grey = (
            ".remote-handle .handle-glyph .hair-proto {"
            " --hair-proto-source: var(--secondary-text-color);"
            " --hair-proto-signal: var(--secondary-text-color); }"
        )
        assert grey in src
        assert grey in re.sub(r"\s+", " ", (PLUCK.parent / "ir-signal-monitor.ts").read_text())
        assert ".remote-handle .remote-grip { --mdc-icon-size: 18px; color: #455a64;" in src
