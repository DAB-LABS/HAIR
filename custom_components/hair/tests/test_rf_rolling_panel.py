"""Pairing in the panel: what the server tells it, and where it reads it.

Pairing starts from the remote's Sniffer card: the card says
the remote uses a rolling code and offers Pair this; paired, it shows the
handshake glyph, Pair again and Forget, and so does the Remote card. A
paired Learn still reports the card. A Remote's settings show a Pairing
row for each rolling remote among its triggers. The panel pins are source
checks on the twelve locales, the card and the dialogs. Every remote ID
and counter here is made up.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.hair.const import DOMAIN
from custom_components.hair.rf_pairing import LEARN_PAIRED
from custom_components.hair.tests.test_rf_rolling_learn import _pairs, _press
from custom_components.hair.tests.test_rf_rolling_pairing import NOW
from custom_components.hair.tests.test_websocket_api import _make_connection, _wire_hass

SEC = "secplus_v1"
SRC = Path(__file__).parent.parent / "frontend" / "src"


def _trigger(decoded: str | None):
    return SimpleNamespace(decoded_fingerprint=decoded)


@pytest.mark.asyncio
class TestTheLearnStatus:
    async def test_a_paired_learn_names_the_remotes_sniffer_card(self, fake_hass, monkeypatch):
        from custom_components.hair import websocket_api
        from custom_components.hair.websocket_api import ws_rolling_learn_status

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        monitor.rolling_card_id = MagicMock(return_value="card-7")
        _wire_hass(fake_hass, signal_monitor=monitor)
        session = monitor.rolling_pairs.learn_start(500.0)
        for counter, at in ((300, 501.0), (303, 502.0)):
            monitor.rolling_pairs.learn_offer(
                _press(SEC, "A1", counter), at, NOW, name_for=lambda f, r: None,
            )
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 503.0)
        conn = _make_connection()
        await ws_rolling_learn_status(
            fake_hass, conn,
            {"id": 5, "type": "hair/rolling/learn/status", "session_id": session.id},
        )
        status = conn.send_result.call_args.args[1]
        assert status["state"] == LEARN_PAIRED
        assert status["card_id"] == "card-7"
        monitor.rolling_card_id.assert_called_once_with(SEC, "A1")

    async def test_an_unpaired_learn_has_no_card(self, fake_hass, monkeypatch):
        from custom_components.hair import websocket_api
        from custom_components.hair.websocket_api import ws_rolling_learn_status

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        _wire_hass(fake_hass, signal_monitor=monitor)
        session = monitor.rolling_pairs.learn_start(500.0)
        monkeypatch.setattr(websocket_api.time, "monotonic", lambda: 501.0)
        conn = _make_connection()
        await ws_rolling_learn_status(
            fake_hass, conn,
            {"id": 5, "type": "hair/rolling/learn/status", "session_id": session.id},
        )
        assert conn.send_result.call_args.args[1]["card_id"] is None


@pytest.mark.asyncio
class TestTheLearnStart:
    async def _start(self, fake_hass, family, remote):
        from custom_components.hair.websocket_api import ws_rolling_learn_start

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        monitor.rolling_seeds = MagicMock(return_value={})
        _wire_hass(fake_hass, signal_monitor=monitor)
        conn = _make_connection()
        await ws_rolling_learn_start(fake_hass, conn, {
            "id": 9, "type": "hair/rolling/learn/start",
            "family": family, "remote": remote,
        })
        return monitor, conn

    async def test_a_keeloq_remote_is_refused(self, fake_hass):
        monitor, conn = await self._start(fake_hass, "keeloq", "0ABCDEF")
        assert conn.send_error.call_args.args[1] == "not_syncable"
        conn.send_result.assert_not_called()
        assert not monitor.rolling_pairs.learning(0.0)

    async def test_a_somfy_remote_starts(self, fake_hass):
        _monitor, conn = await self._start(fake_hass, "somfy_rts", "0C0FFE")
        conn.send_error.assert_not_called()
        assert "session_id" in conn.send_result.call_args.args[1]


class TestTheCardLookup:
    def test_the_card_is_found_by_the_remotes_key(self, fake_hass):
        from custom_components.hair.tests.test_websocket_api import _make_signal_monitor

        monitor = _make_signal_monitor(fake_hass)
        card = SimpleNamespace(id="card-9", fingerprint="DEV:RF:secplus_v1:A1", label=None)
        monitor._signal_store.get_device_by_fingerprint = MagicMock(
            side_effect=lambda fp: card if fp == card.fingerprint else None
        )
        assert monitor.rolling_card_id(SEC, "A1") == "card-9"
        assert monitor.rolling_card_id(SEC, "B2") is None


@pytest.mark.asyncio
class TestARemotesRollingRemotes:
    async def _call(self, fake_hass, triggers, remote=True):
        from custom_components.hair.websocket_api import ws_rolling_remote_info

        monitor = MagicMock()
        monitor.rolling_pairs = await _pairs()
        monitor.rolling_pairs.pair(SEC, "A1", "Garage", counter=300, now_iso=NOW)
        _wire_hass(fake_hass, signal_monitor=monitor)
        store = MagicMock()
        store.get_trigger_remote = MagicMock(return_value=MagicMock() if remote else None)
        store.get_triggers_for_remote = MagicMock(return_value=triggers)
        fake_hass.data[DOMAIN]["entry-1"]["store"] = store
        conn = _make_connection()
        await ws_rolling_remote_info(
            fake_hass, conn,
            {"id": 6, "type": "hair/rolling/remote_info", "trigger_remote_id": "r1"},
        )
        return conn

    async def test_each_rolling_remote_once_with_its_pairing(self, fake_hass):
        conn = await self._call(fake_hass, [
            _trigger("RF:secplus_v1:A1:1"),
            _trigger("RF:secplus_v1:A1:2"),
            _trigger("RF:somfy_rts:0C0FFE:2"),
            _trigger("RF:keeloq:0ABCDEF:S0"),
            _trigger("RF:ev1527:950E4:1"),
            _trigger(None),
            _trigger("NEC:0x04:0x08"),
        ])
        remotes = conn.send_result.call_args.args[1]["remotes"]
        assert [(r["family"], r["remote"]) for r in remotes] == [
            (SEC, "A1"), ("somfy_rts", "0C0FFE"),
        ]
        assert remotes[0]["family_name"] == "Security+"
        assert remotes[0]["pairing"]["name"] == "Garage"
        assert "counter" not in remotes[0]["pairing"]
        assert remotes[1]["pairing"] is None

    async def test_a_keeloq_remote_is_not_listed(self, fake_hass):
        conn = await self._call(fake_hass, [_trigger("RF:keeloq:0ABCDEF:S0")])
        assert conn.send_result.call_args.args[1] == {"remotes": []}

    async def test_a_remote_with_no_rolling_triggers_has_none(self, fake_hass):
        conn = await self._call(fake_hass, [_trigger("RF:ev1527:950E4:1")])
        assert conn.send_result.call_args.args[1] == {"remotes": []}

    async def test_an_unknown_remote(self, fake_hass):
        conn = await self._call(fake_hass, [], remote=False)
        assert conn.send_error.call_args.args[1] == "not_found"


class TestThePanel:
    KEYS = (
        "pair.other_remote", "pair.fixed_code", "pair.section",
        "pair.pair_this", "pair.forget", "pair.since", "pair.refused", "pair.clear",
        "pair.out_of_step", "pair.not_a_lock", "pair.hint", "pair.press_any",
        "pair.paired_glyph", "pair.pair_again", "pair.on_card", "pair.channel_button",
    )
    GONE = (
        "addtr.tab_learn", "pair.start", "pair.press_twice", "pair.learn_first",
        "pair.no_card", "pair.not_paired", "pair.learn_again", "pair.step_pick",
        "pair.step_listen", "pair.heard_here", "pair.waiting", "pair.one_press",
        "pair.paired", "pair.timed_out", "pair.try_again", "pair.one_more",
    )

    def test_every_locale_has_every_pairing_string(self):
        locales = sorted((SRC / "locales").glob("*.json"))
        assert len(locales) == 12
        en = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
        for path in locales:
            strings = json.loads(path.read_text(encoding="utf-8"))
            for key in self.KEYS:
                assert key in strings, f"{path.name} lacks {key}"
                for value in ("{name}", "{date}", "{count}", "{time}", "{family}",
                              "{channel}", "{button}"):
                    assert (value in en[key]) == (value in strings[key]), (path.name, key)
            for key in self.GONE:
                assert key not in strings, f"{path.name} still has {key}"

    def test_the_sniffer_card_pairs_its_remote(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert "<ir-rolling-learn" in source
        assert "d.rolling?.paired" in source
        assert "ICON_PAIRED" in source
        assert "rollingPairForget(" in source
        # The sync line's words live in the line itself (ir-rolling-learn).
        line = (SRC / "ir-rolling-learn.ts").read_text(encoding="utf-8")
        assert 't("pair.pair_again")' in line
        assert "namedRow(sig)" in source

    def test_the_add_dialog_has_no_learn_tab(self):
        source = (SRC / "ir-add-trigger-remote-dialog.ts").read_text(encoding="utf-8")
        assert '"learn"' not in source
        assert "<ir-rolling-learn" not in source

    def test_the_remote_card_shows_the_glyph(self):
        source = (SRC / "ir-device-list.ts").read_text(encoding="utf-8")
        assert "remote.paired" in source and "ICON_PAIRED" in source

    def test_the_glyph_is_a_clock(self):
        source = (SRC / "ir-icons.ts").read_text(encoding="utf-8")
        assert "MDI clock-outline" in source

    def test_the_settings_dialog_has_a_pairing_card(self):
        source = (SRC / "ir-trigger-remote-settings-dialog.ts").read_text(encoding="utf-8")
        assert "rollingRemoteInfo(" in source
        assert "<ir-rolling-learn" in source
        assert "rollingPairForget(" in source
        assert 't("pair.on_card")' in source
        assert 't("pair.pair_again")' in source

    def test_the_learn_element_asks_for_its_status_and_cancels_on_close(self):
        source = (SRC / "ir-rolling-learn.ts").read_text(encoding="utf-8")
        assert "rollingLearnStart(" in source
        assert "rollingLearnStatus(" in source
        assert "rollingLearnCancel(" in source
        assert "disconnectedCallback" in source
