"""RF hear fix round 1 (owner's desktop bench, 2026-11-06): the backend
pieces behind the Sniffer's receiver row.

Item 6: every receiver gets a pill, so ``hair/receivers/capture`` takes
``include_always_on`` and adds a status row per always-on infrared
receiver (HAIR's own observer left out); pills bloom only when HAIR
takes a code from their receiver, which ``_note_heard`` now tells the
panel (``hair_receiver_heard``), at most once per receiver per 0.3 s.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import receiver_window as rw
from custom_components.hair.const import EVENT_RECEIVER_HEARD, TWEEZER_OBSERVER_ATTR
from custom_components.hair.tests.test_receiver_window import (  # noqa: F401
    ATHOM_RX,
    OFFICE_RX,
    RX,
    _entries,
    _fresh,
    _Hass,
    _infrared,
    _loaded_store,
    _Registry,
    _registry,
    _state,
    v020,
)

OBSERVER = "infrared.hair_tweezer"


def _hass():
    return _Hass({
        RX: v020(),
        ATHOM_RX: _state(),  # always on: no capture attributes at all
        OFFICE_RX: _state("unavailable"),
        OBSERVER: _state(**{TWEEZER_OBSERVER_ATTR: True}),
    })


class TestEveryReceiverOnTheRow:
    @pytest.mark.asyncio
    async def test_always_on_infrared_rows_only_when_asked(self):
        hass = _hass()
        store = await _loaded_store(hass)
        receivers = (RX, OFFICE_RX, ATHOM_RX, OBSERVER)
        with _registry(_Registry(_entries())), _infrared(hass, receivers):
            plain = rw.capture_receivers(hass, store)
            every = rw.capture_receivers(hass, store, include_always_on=True)
        assert [r["receiver_entity_id"] for r in plain] == [RX]
        ids = [r["receiver_entity_id"] for r in every]
        assert RX in ids and ATHOM_RX in ids and OFFICE_RX in ids
        assert OBSERVER not in ids

    @pytest.mark.asyncio
    async def test_a_status_row_has_nothing_to_open_or_set(self):
        hass = _hass()
        store = await _loaded_store(hass)
        with _registry(_Registry(_entries())), _infrared(hass):
            rows = rw.capture_receivers(hass, store, include_always_on=True)
        athom = next(r for r in rows if r["receiver_entity_id"] == ATHOM_RX)
        assert athom["always_on"] is True
        assert (athom["medium"], athom["capture_device"], athom["software_window"]) == (
            "ir", False, False,
        )
        assert athom["switch_entity_id"] is None and athom["device_switches"] == []
        assert athom["frequency_select"] is None and athom["window_length"] is None
        assert athom["capturing"] is False and athom["available"] is True
        office = next(r for r in rows if r["receiver_entity_id"] == OFFICE_RX)
        assert office["available"] is False
        capture = next(r for r in rows if r["receiver_entity_id"] == RX)
        assert "always_on" not in capture

    @pytest.mark.asyncio
    async def test_rows_are_ordered_by_device_name(self):
        hass = _hass()
        store = await _loaded_store(hass)
        with _registry(_Registry(_entries())), _infrared(hass):
            rows = rw.capture_receivers(hass, store, include_always_on=True)
        names = [r["name"].casefold() for r in rows]
        assert names == sorted(names)

    def test_the_door_passes_the_flag(self):
        from custom_components.hair.websocket_api import ws_capture_receivers

        conn = MagicMock()
        with patch(
            "custom_components.hair.websocket_api.capture_receivers", return_value=[]
        ) as rows:
            ws_capture_receivers(MagicMock(), conn, {"id": 1, "include_always_on": True})
            ws_capture_receivers(MagicMock(), conn, {"id": 2})
        assert rows.call_args_list[0].kwargs == {"include_always_on": True}
        assert rows.call_args_list[1].kwargs == {"include_always_on": False}


class TestTheHeardEvent:
    def _monitor(self):
        from custom_components.hair.signal_monitor import SignalMonitor

        monitor = SignalMonitor.__new__(SignalMonitor)
        monitor._last_heard_at = {}
        monitor._hass = MagicMock()
        return monitor

    def test_heard_tells_the_panel_once_per_burst_per_receiver(self):
        monitor = self._monitor()
        clock = [0.0, 0.1, 0.2, 0.5]
        with patch("custom_components.hair.signal_monitor.monotonic", side_effect=clock):
            monitor._note_heard("infrared.a")
            monitor._note_heard("infrared.a")  # same press: no second bloom
            monitor._note_heard("radio_frequency.b")
            monitor._note_heard("infrared.a")  # a later press
        fired = monitor._hass.bus.async_fire.call_args_list
        assert [(c.args[0], c.args[1]["receiver_entity_id"]) for c in fired] == [
            (EVENT_RECEIVER_HEARD, "infrared.a"),
            (EVENT_RECEIVER_HEARD, "radio_frequency.b"),
            (EVENT_RECEIVER_HEARD, "infrared.a"),
        ]

    def test_nothing_for_no_receiver(self):
        monitor = self._monitor()
        monitor._note_heard(None)
        monitor._hass.bus.async_fire.assert_not_called()

    def test_the_event_name(self):
        assert EVENT_RECEIVER_HEARD == "hair_receiver_heard"


class TestThePickerMenu:
    """Owner bench, 19:27: the pickers' menus painted under the pills and
    rows after them (each pill is its own stacking context). The menu is
    a manual popover, in the browser's top layer."""

    def test_the_menu_is_a_popover_shown_on_render(self):
        from pathlib import Path

        src = (
            Path(__file__).parent.parent / "frontend" / "src" / "ir-pill-picker.ts"
        ).read_text(encoding="utf-8")
        flat = " ".join(src.split())
        assert 'class="menu" role="menu" popover="manual"' in flat
        assert 'typeof menu.showPopover === "function" && !menu.matches(":popover-open")' in flat
        menu = flat.split(".menu {", 1)[1].split("}", 1)[0]
        assert "inset: auto;" in menu and "margin: 0;" in menu


class TestTheHiddenGlyph:
    """Owner bench, 19:35: the hidden glyph glowed once and never again,
    and its dot sat off in the button's corner."""

    def _flat(self, name: str = "hidden-activity.ts"):
        # Since 2026-11-16 the eye's ring and dot live in
        # hidden-activity.ts, shared with the IR and RF glyphs.
        from pathlib import Path

        src = (Path(__file__).parent.parent / "frontend" / "src" / name).read_text(
            encoding="utf-8"
        )
        return " ".join(src.split())

    def test_every_press_restarts_the_glow(self):
        monitor = self._flat("ir-signal-monitor.ts")
        handler = monitor.split("private _onHiddenActivity(): void {", 1)[1].split("}", 1)[0]
        assert "this._hiddenRemotes.ping();" in handler
        body = self._flat().split("ping(): void {", 1)[1].split("clearDot(): void {", 1)[0]
        assert body.index("this.glow = false;") < body.index("requestAnimationFrame(")
        assert body.count("requestAnimationFrame(") == 2
        assert "this.glow = true;" in body

    def test_the_eye_itself_glows_and_the_dot_sits_on_it(self):
        flat = self._flat()
        assert (
            ".show-glyph.hidden-glow ha-svg-icon, .show-glyph.hidden-glow .hair-proto"
            " { animation: hidden-eye 3.8s ease-out; }"
        ) in flat
        assert "@keyframes hidden-eye" in flat and "drop-shadow(0 0 6px" in flat
        dot = flat.split(".hidden-dot {", 1)[1].split("}", 1)[0]
        # Beside the glyph's corner, about 10% smaller (owner, 2026-11-17
        # 08:07 PT): in the button's top right, inside its hit area.
        assert "top: 0;" in dot and "right: 0;" in dot
        assert "width: 7px;" in dot and "height: 7px;" in dot
        # The glyph's own look moved to filter-glyph-styles.ts (item 14).
        from pathlib import Path

        shared = " ".join(
            (Path(__file__).parent.parent / "frontend" / "src" / "filter-glyph-styles.ts")
            .read_text(encoding="utf-8")
            .split()
        )
        glyph = shared.split(".show-glyph {", 1)[1].split("}", 1)[0]
        assert "opacity:" not in glyph


class TestGrabOnlyOnTheGlyph:
    """Item 9 (owner, 20:13 PT): the grip and the grab cursor only while
    the pointer is over the glyph in the handle slot, never the row."""

    def _css(self):
        from pathlib import Path

        src = (
            Path(__file__).parent.parent / "frontend" / "src" / "ir-signal-monitor.ts"
        ).read_text(encoding="utf-8")
        return " ".join(src.split())

    def test_the_swap_follows_the_handle_not_the_row(self):
        css = self._css()
        assert ".device-row:hover .remote-handle" not in css
        assert ".remote-handle:hover .handle-glyph," in css
        assert ".remote-handle:hover .remote-grip," in css

    def test_only_the_handle_grabs_and_drags(self):
        css = self._css()
        assert 'handle: ".remote-handle",' in css
        row = css.split(".device-row {", 1)[1].split("}", 1)[0]
        assert "cursor: grab" not in row


class TestTheFilterGlyphs:
    """Owner, 20:46 and 20:54 PT: the glyphs sit just above the remotes,
    lit in the remote cards' stroke blue."""

    def test_bottom_and_stroke_blue(self):
        from pathlib import Path

        src = (
            Path(__file__).parent.parent / "frontend" / "src" / "ir-signal-monitor.ts"
        ).read_text(encoding="utf-8")
        flat = " ".join(src.split())
        glyphs = flat.split(".show-glyphs {", 1)[1].split("}", 1)[0]
        assert "margin-bottom: -9px;" in glyphs
        shared = " ".join(
            (Path(__file__).parent.parent / "frontend" / "src" / "filter-glyph-styles.ts")
            .read_text(encoding="utf-8")
            .split()
        )
        lit = shared.split(".show-glyph.on {", 1)[1].split("}", 1)[0]
        stroke = "color-mix(in srgb, var(--primary-color) 30%, transparent);"
        assert stroke in lit
        assert f"border-color: {stroke}" in flat


class TestAFilterIsNotAReload:
    """Item 10 (owner, 21:01 PT): the glyphs filter the rows in place;
    "Searching for signals" is for a list with nothing to show."""

    def _flat(self):
        from pathlib import Path

        src = (
            Path(__file__).parent.parent / "frontend" / "src" / "ir-signal-monitor.ts"
        ).read_text(encoding="utf-8")
        return " ".join(src.split())

    def test_hidden_off_drops_rows_without_a_fetch(self):
        body = self._flat().split("private _toggleShow(kind: keyof SnifferShow): void {", 1)[1]
        body = body.split("/** The remotes the lit glyphs show. */", 1)[0]
        off = body.split("} else {", 1)[1]
        assert "this._devices = this._devices.filter((d) => !d.dismissed);" in off
        assert "_load(" not in off
        assert body.count("void this._load();") == 1

    def test_the_scanning_state_only_with_nothing_on_screen(self):
        flat = self._flat()
        scanning = '${this._loading && this._devices.length === 0 ? html`<div class="loading">'
        count = '${!this._loading || this._devices.length > 0 ? html`<span class="toolbar-count"'
        assert scanning in flat and count in flat

    def test_an_older_answer_never_overwrites_a_newer_one(self):
        body = self._flat().split("private async _load(): Promise<void> {", 1)[1]
        body = body.split("/** Best-effort: the Listen row is extra", 1)[0]
        assert "const seq = ++this._loadSeq;" in body
        assert body.index("if (seq !== this._loadSeq) return;") < body.index("this._devices =")
        assert "if (seq === this._loadSeq) this._loading = false;" in body
        assert ": unknowns.filter((d) => !d.dismissed);" in body


class TestTheNoSwitchMessage:
    """Owner, 21:40 PT: the hardware cards lost their controls in round 1,
    so the message points at the caret on the receiver's pill."""

    def test_it_points_at_the_pill(self):
        import json
        from pathlib import Path

        locales = Path(__file__).parent.parent / "frontend" / "src" / "locales"
        en = json.loads((locales / "en.json").read_text(encoding="utf-8"))
        assert en["listen.no_switch_error"] == (
            "Nothing opens {name}'s capture window yet. Choose its switch with the "
            "caret on its pill at the top of the Sniffer."
        )
        for path in locales.glob("*.json"):
            text = json.loads(path.read_text(encoding="utf-8"))["listen.no_switch_error"]
            assert "{name}" in text and "Sniffer" in text, path.name


class TestEveryCardHasAGlyph:
    """Item 13 (owner, 00:19 PT): the climate-matrix ACs made from wigs,
    and a matrix remote with no triggers, drew no medium glyph. Their
    codes live in the matrix, which only holds infrared codes."""

    def _rows(self, *media):
        from types import SimpleNamespace

        return [SimpleNamespace(medium=m) for m in media]

    def test_a_matrix_with_no_flat_rows_is_infrared(self):
        from custom_components.hair.websocket_api import _media

        assert _media([], matrix=True) == ["ir"]
        assert _media(self._rows("rf"), matrix=True) == ["ir", "rf"]

    def test_rows_without_a_stored_medium_are_infrared(self):
        from custom_components.hair.websocket_api import _media

        assert _media(self._rows(None, "ir")) == ["ir"]
        assert _media(self._rows("rf")) == ["rf"]

    def test_nothing_to_go_on_draws_nothing(self):
        from custom_components.hair.websocket_api import _media

        assert _media([]) == []

    def test_both_cards_pass_their_matrix(self):
        from pathlib import Path

        src = (Path(__file__).parent.parent / "websocket_api.py").read_text(encoding="utf-8")
        assert '"media": _media(device.commands, matrix=device.climate_matrix),' in src
        assert '"media": _media(triggers, matrix=remote.climate_matrix),' in src


class TestTwoReceiversOnOneDevice:
    """Two infrared receivers on one board would both show the board's
    name; each gains its own entity name."""

    HOLD_RX = "infrared.athom_hold"

    def _setup(self, hold_name, proxy_name="Athom IR Proxy IR Proxy Receiver"):
        from custom_components.hair.tests.test_receiver_window import (
            ATHOM_DEVICE,
            _entry,
        )

        hass = _Hass({
            RX: v020(),
            ATHOM_RX: _state(friendly_name=proxy_name),
            self.HOLD_RX: _state(friendly_name=hold_name),
            OFFICE_RX: _state("unavailable"),
        })
        entries = [*_entries(), _entry(self.HOLD_RX, "reg-0032", ATHOM_DEVICE)]
        return hass, entries

    @pytest.mark.asyncio
    async def test_each_gains_its_own_name(self):
        hass, entries = self._setup("Hold Receiver")
        store = await _loaded_store(hass)
        receivers = (RX, OFFICE_RX, ATHOM_RX, self.HOLD_RX)
        with _registry(_Registry(entries)), _infrared(hass, receivers):
            rows = rw.capture_receivers(hass, store, include_always_on=True)
        names = {r["receiver_entity_id"]: r["name"] for r in rows}
        # Already starting with the device's name: used as it is.
        assert names[ATHOM_RX] == "Athom IR Proxy IR Proxy Receiver"
        # Not starting with it: the device's name, then the entity's.
        assert names[self.HOLD_RX] == "Athom IR Proxy Hold Receiver"
        # Alone on their devices: the device's name.
        assert names[RX] == "Living Room RM4"
        assert names[OFFICE_RX] == "Office RM mini"

    @pytest.mark.asyncio
    async def test_one_receiver_on_its_device_keeps_the_device_name(self):
        hass = _hass()
        hass.set(ATHOM_RX, _state(friendly_name="Athom IR Proxy IR Proxy Receiver"))
        store = await _loaded_store(hass)
        with _registry(_Registry(_entries())), _infrared(hass):
            rows = rw.capture_receivers(hass, store, include_always_on=True)
        athom = next(r for r in rows if r["receiver_entity_id"] == ATHOM_RX)
        assert athom["name"] == "Athom IR Proxy"
