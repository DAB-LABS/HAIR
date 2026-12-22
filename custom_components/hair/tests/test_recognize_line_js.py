"""Recognize Remote, on a Sniffer card whose code keeps changing.

``recognize-line.ts`` says what the card's one line shows (idle, asking,
the result, or nothing) and how the card's rows are drawn: a code heard
once shows only its trash, a recognized button's row its name box,
Trigger, pencil and trash. The rules are transpiled with the repo's
TypeScript and run under node (skipped without the toolchain); the
source pins at the bottom run everywhere.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parent.parent / "frontend"
SRC = FRONTEND / "src"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"

TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

DRIVER = """
import * as line from "./recognize-line.js";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const calls = JSON.parse(input);
console.log(JSON.stringify(calls.map(([name, args]) => line[name](...args))));
"""


@pytest.fixture(scope="module")
def call(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("recognizelinejs")
    subprocess.run(
        [
            str(TSC), "src/recognize-line.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")

    def run(name, *args):
        result = subprocess.run(
            ["node", str(out / "driver.mjs")],
            input=json.dumps([[name, list(args)]]), check=True,
            capture_output=True, text=True, timeout=60,
        )
        return json.loads(result.stdout)[0]

    return run


MARKED = {"dismissed": False, "rolling_state": "suspected"}


def _state(**kw):
    base = {
        "active": False, "round": None, "button": None, "buttons": None,
        "presses": 0, "count": None, "result": None,
    }
    return {**base, **kw}


def _result(status, fingerprints=None, recognized=(), failed=()):
    return {
        "status": status, "recognized": list(recognized), "failed": list(failed),
        "fingerprints": fingerprints or {},
    }


def _running(n, round_, button, presses=0):
    return _state(active=True, round=round_, button=button, buttons=n, presses=presses,
                  count=n)


def _tiles(view):
    """Each tile as (number, top dots, bottom dots, state, mark)."""
    return [(t["n"], t["top"], t["bottom"], t["state"], t["mark"]) for t in view["tiles"]]


class TestTheLine:
    def test_a_marked_card_shows_the_closed_line(self, call):
        view = call("recognizeLine", MARKED, None)
        assert view["kind"] == "closed"
        assert view["canStart"] is True

    def test_no_line_on_another_card(self, call):
        assert call("recognizeLine", {"rolling_state": None}, None)["kind"] == "none"
        assert call("recognizeLine", {"rolling_state": "none"}, _state())["kind"] == "none"

    def test_no_line_on_a_hidden_card(self, call):
        card = {**MARKED, "dismissed": True}
        assert call("recognizeLine", card, None)["kind"] == "none"
        assert call("recognizeLine", card, _running(3, 1, 1))["kind"] == "none"

    def test_the_x_closes_it(self, call):
        card = {**MARKED, "rolling_notice_dismissed": True}
        assert call("recognizeLine", card, _state())["kind"] == "none"

    def test_a_session_is_the_strip_even_after_the_x(self, call):
        card = {**MARKED, "rolling_notice_dismissed": True}
        view = call("recognizeLine", card, _running(3, 1, 1))
        assert view["kind"] == "strip" and view["canStart"] is False

    def test_a_recognized_result_is_the_strip(self, call):
        card = {**MARKED, "rf_recognized": True}
        view = call("recognizeLine", card, _state(result=_result("recognized", recognized=[1])))
        assert view["kind"] == "strip"

    def test_a_failure_and_a_timeout_are_one_line(self, call):
        view = call("recognizeLine", MARKED, _state(result=_result("not_recognized")))
        assert view["kind"] == "not_recognized"
        assert view["text"] == {"key": "recognize.not_recognized", "params": {}}
        assert view["canStart"] is False
        view = call("recognizeLine", MARKED, _state(result={"status": "timed_out"}, count=3))
        assert view["kind"] == "timed_out"
        assert view["text"] == {"key": "recognize.timed_out", "params": {}}
        assert view["canStart"] is True
        # Shown even after the closed line's x.
        closed = {**MARKED, "rolling_notice_dismissed": True}
        timed = _state(result={"status": "timed_out"})
        assert call("recognizeLine", closed, timed)["kind"] == "timed_out"

    def test_a_cleared_result_goes_back_to_the_closed_line(self, call):
        assert call("recognizeLine", MARKED, _state(count=3))["kind"] == "closed"
        closed = {**MARKED, "rolling_notice_dismissed": True}
        assert call("recognizeLine", closed, _state())["kind"] == "none"

    def test_a_remotes_own_card_shows_only_its_result(self, call):
        """A recognized remote's card is never marked: no closed line,
        the strip with its result, nothing once the result is cleared."""
        own = {"rolling_state": "none", "rf_recognized": True}
        assert call("recognizeLine", own, _state())["kind"] == "none"
        done = _state(result={**_result("recognized", recognized=[1, 2]), "card_id": "r"})
        assert call("recognizeLine", own, done)["kind"] == "strip"
        assert call("recognizeLine", own, None)["kind"] == "none"

    def test_the_kinds_card_after_the_round(self, call):
        """The kind's card left with rows no rule names shows its closed
        line again: the result went to the remote's card."""
        assert call("recognizeLine", MARKED, _state(count=2))["kind"] == "closed"


class TestTheCardToOpen:
    def test_a_recognized_result_opens_the_remotes_card(self, call):
        done = _state(result={**_result("recognized", recognized=[1]), "card_id": "r1"})
        assert call("cardToOpen", done, None) == "r1"
        assert call("cardToOpen", done, _running(2, 2, 2)) == "r1"

    def test_once_only(self, call):
        done = _state(result={**_result("recognized", recognized=[1]), "card_id": "r1"})
        assert call("cardToOpen", done, done) is None

    def test_nothing_else_opens_a_card(self, call):
        assert call("cardToOpen", None, None) is None
        assert call("cardToOpen", _running(2, 1, 1), None) is None
        failed = _state(result={**_result("not_recognized"), "card_id": "k"})
        assert call("cardToOpen", failed, None) is None
        timed = _state(result={"status": "timed_out", "card_id": "k"})
        assert call("cardToOpen", timed, None) is None
        # The kind's card's own state after the round: no result.
        assert call("cardToOpen", _state(count=2), _running(2, 2, 4)) is None
        # A result with no card named opens nothing.
        assert call("cardToOpen", _state(result=_result("recognized")), None) is None


class TestTheStrip:
    def test_none_without_a_session_or_a_recognized_result(self, call):
        assert call("recognizeStrip", _state()) is None
        assert call("recognizeStrip", None) is None
        assert call("recognizeStrip", _state(result=_result("not_recognized"))) is None
        assert call("recognizeStrip", _state(result={"status": "timed_out"})) is None

    def test_just_opened(self, call):
        view = call("recognizeStrip", _running(3, 1, 1))
        assert view["instruction"] == {"key": "recognize.press_all", "params": {}}
        assert _tiles(view) == [
            (1, 0, 0, "active", None), (2, 0, 0, "wait", None), (3, 0, 0, "wait", None),
        ]
        assert all(t["bottomFaint"] for t in view["tiles"])
        assert (view["chevrons"], view["returnMark"], view["returnLit"]) == (True, True, False)
        assert (view["firstMark"], view["secondMark"]) == ("full", "dim")
        assert (view["cancel"], view["done"], view["many"]) == (True, False, False)

    def test_mid_first_round(self, call):
        view = call("recognizeStrip", _running(3, 1, 2, presses=2))
        assert _tiles(view) == [
            (1, 4, 0, "done", None), (2, 2, 0, "active", None), (3, 0, 0, "wait", None),
        ]

    def test_the_turn(self, call):
        view = call("recognizeStrip", _running(3, 2, 1, presses=0))
        assert view["instruction"] == {"key": "recognize.once_more", "params": {}}
        assert _tiles(view) == [
            (1, 4, 0, "active", None), (2, 4, 0, "done", None), (3, 4, 0, "done", None),
        ]
        assert not any(t["bottomFaint"] for t in view["tiles"])
        assert view["returnLit"] is True
        assert (view["firstMark"], view["secondMark"]) == ("soft", "full")

    def test_second_round(self, call):
        view = call("recognizeStrip", _running(3, 2, 2, presses=3))
        assert _tiles(view) == [
            (1, 4, 4, "done", None), (2, 4, 3, "active", None), (3, 4, 0, "done", None),
        ]
        assert view["returnLit"] is False
        # The first press of round 2 already ends the turn.
        assert call("recognizeStrip", _running(3, 2, 1, presses=1))["returnLit"] is False

    def test_a_retry(self, call):
        view = call("recognizeStrip", _running(3, "retry", 2, presses=1))
        assert view["instruction"] == {"key": "recognize.press_again", "params": {"n": "2"}}
        assert _tiles(view) == [
            (1, 4, 4, "done", None), (2, 4, 1, "active", "bad"), (3, 4, 4, "done", None),
        ]
        assert view["returnLit"] is False and view["cancel"] is True
        # The return mark is gone while a button is asked again.
        assert view["returnMark"] is False and view["chevrons"] is True

    def test_the_return_mark_through_the_rounds(self, call):
        assert call("recognizeStrip", _running(3, 1, 2, presses=2))["returnMark"] is True
        assert call("recognizeStrip", _running(3, 2, 1))["returnMark"] is True
        assert call("recognizeStrip", _running(3, 2, 3, presses=3))["returnMark"] is True
        done = _state(result=_result("recognized", recognized=[1, 2, 3]), count=3)
        assert call("recognizeStrip", done)["returnMark"] is False

    def test_done(self, call):
        result = {**_result("recognized", recognized=[1, 3], failed=[2]), "keep_names": False}
        view = call("recognizeStrip", _state(result=result, count=3))
        assert view["done"] is True and view["cancel"] is False
        assert view["returnMark"] is False and view["returnLit"] is False
        assert view["instruction"] == {"key": "recognize.recognized", "params": {}}
        assert _tiles(view) == [
            (1, 4, 4, "done", "ok"), (2, 4, 4, "done", "bad"), (3, 4, 4, "done", "ok"),
        ]
        again = {**result, "keep_names": True}
        view = call("recognizeStrip", _state(result=again, count=3))
        assert view["instruction"]["key"] == "recognize.recognized_again"
        # Without the count, the result's own numbers say how many.
        assert len(call("recognizeStrip", _state(result=result))["tiles"]) == 3

    @pytest.mark.parametrize("n", [1, 3, 8, 9, 10])
    def test_tile_counts(self, call, n):
        view = call("recognizeStrip", _running(n, 1, 1, presses=1))
        assert [t["n"] for t in view["tiles"]] == list(range(1, n + 1))
        assert view["many"] is (n > 8)
        assert view["chevrons"] is (n <= 8)
        assert view["returnMark"] is (n <= 8)

    def test_ten_mid_round_two(self, call):
        view = call("recognizeStrip", _running(10, 2, 7, presses=2))
        tiles = _tiles(view)
        assert tiles[:6] == [(i, 4, 4, "done", None) for i in range(1, 7)]
        assert tiles[6] == (7, 4, 2, "active", None)
        assert tiles[7:] == [(i, 4, 0, "done", None) for i in range(8, 11)]

    def test_the_dots_never_overflow(self, call):
        view = call("recognizeStrip", _running(2, 1, 1, presses=9))
        assert view["tiles"][0]["top"] == 4


class TestTheCount:
    """The panel's pick is pending only on the closed line; the server's
    count is the one source once a start has gone through."""

    def test_the_closed_line_takes_the_pending_pick(self, call):
        state = _state(count=3)
        assert call("recognizeCount", "closed", 5, state) == 5
        # "-" picked: nothing, whatever the server says.
        assert call("recognizeCount", "closed", 0, state) is None
        # No pick on this tab: the server's number.
        assert call("recognizeCount", "closed", None, state) == 3
        assert call("recognizeCount", "closed", None, _state()) is None

    def test_other_lines_take_the_servers_count(self, call):
        timed_out = _state(result=_result("timed_out"), count=4)
        # An old pick on this tab never reaches the timed-out line.
        assert call("recognizeCount", "timed_out", 7, timed_out) == 4
        assert call("recognizeCount", "timed_out", None, timed_out) == 4
        assert call("recognizeCount", "strip", 7, _running(3, 1, 1)) == 3
        assert call("recognizeCount", "timed_out", 7, None) is None

    def test_a_start_drops_the_cards_pick(self, call):
        assert call("afterStart", {"a": 3, "b": 5}, "a") == {"b": 5}
        assert call("afterStart", {"b": 5}, "a") == {"b": 5}


class TestTheGrid:
    """A strip too narrow for its tiles on one line lays them out four
    to a line, with no row marks, chevrons or return mark."""

    def test_the_width_one_line_needs(self, call):
        # Row marks 36, tiles 76 with a 14 chevron between; more than
        # eight tiles shrink to 60 with 6 between.
        assert call("stripOneLineWidth", 0) == 0
        assert call("stripOneLineWidth", 1) == 112
        assert call("stripOneLineWidth", 3) == 292
        assert call("stripOneLineWidth", 4) == 382
        assert call("stripOneLineWidth", 8) == 742
        assert call("stripOneLineWidth", 9) == 624
        assert call("stripOneLineWidth", 10) == 690

    def test_three_fit_a_phone_and_four_do_not(self, call):
        # A phone strip's content box is about 300 px wide.
        assert call("stripOneLineWidth", 3) <= 300 < call("stripOneLineWidth", 4)
        # A desktop strip holds every count on one line.
        assert all(call("stripOneLineWidth", n) <= 800 for n in range(1, 11))

    def test_the_row_class(self, call):
        assert call("stripRowClass", 4) == "t4"
        assert call("stripRowClass", 10) == "t10"

    def test_the_rules(self, call):
        rules = call("stripGridCss").split("\n")
        assert len(rules) == 10
        four = rules[3]
        assert four.startswith("@container rr-strip (max-width: 381px) {")
        assert (
            ".rr-row.t4 { display: grid;"
            " grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }"
        ) in four
        for part in (".rr-marks", ".rr-chev", ".rr-gap", ".rr-ret"):
            assert f".rr-row.t4 {part}" in four
        assert "display: none;" in four
        assert "(max-width: 689px)" in rules[9] and ".rr-row.t10 " in rules[9]


ONCE = {"rf_suspected": True, "decoded_fingerprint": None}
AGAIN = {"rf_suspected": True, "pressed_again": True}
UP = {"rf_suspected": True, "decoded_fingerprint": "RFL:fmt:a", "alias": None}
DOWN = {"rf_suspected": True, "decoded_fingerprint": "RFL:fmt:b", "alias": "Down"}


class TestTheRows:
    def test_a_code_heard_once_is_held(self, call):
        assert call("heldRow", ONCE) is True

    def test_a_code_heard_twice_is_not(self, call):
        assert call("heldRow", AGAIN) is False

    def test_a_recognized_row_is_not(self, call):
        assert call("heldRow", UP) is False
        assert call("learnedRow", UP) is True
        assert call("learnedRow", ONCE) is False

    def test_an_ordinary_row_is_not(self, call):
        assert call("heldRow", {"decoded_fingerprint": "NEC:0x1:0x2"}) is False

    def test_the_name_box_opens_until_named(self, call):
        assert call("opensNameBox", UP) is True
        assert call("opensNameBox", DOWN) is False
        assert call("opensNameBox", ONCE) is False

    def test_the_button_number(self, call):
        rows = [DOWN, ONCE, UP]
        # By place among the recognized rows...
        assert call("recognizedButton", rows, rows[2], None) == 2
        # ...or by the result, which knows which button each one was.
        result = _result("recognized", {"1": "RFL:fmt:a", "2": "RFL:fmt:b"})
        assert call("recognizedButton", rows, rows[2], result) == 1
        assert call("recognizedButton", rows, rows[1], result) is None


class TestThePanel:
    def test_the_monitor_draws_from_the_rules(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert 'from "./recognize-line.js"' in source
        assert "recognizeLine(" in source
        assert "hair/rf/notice/dismiss" in (SRC / "api.ts").read_text(encoding="utf-8")

    def test_the_session_doors(self):
        api = (SRC / "api.ts").read_text(encoding="utf-8")
        for door in ("start", "cancel", "state"):
            assert f'"hair/rf/recognize/{door}"' in api
        assert "hair/rf/recognize/next" not in api and "rfRecognizeNext" not in api
        assert "rfRecognizeStart(deviceId: string, buttons: number)" in api
        assert '"hair_recognize_updated"' in api
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert "this._subscribeRecognize()" in source
        assert "this._unsubscribeRecognize()" in source

    def test_every_row_is_listed_and_counted(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        start = source.index("private _renderExpanded(")
        body = source[start:source.index('<div class="signal-list">', start) + 400]
        assert "const shown = device.signals;" in body
        assert "signal_count: detail.signals.length" in source
        assert "if (ev.hit_count === 1) {" in source
        for name in ("rf_unnamed", "shownRows", "unnamedRow", "recognize_again"):
            assert name not in source, name
        types_ts = (SRC / "types.ts").read_text(encoding="utf-8")
        assert "rf_unnamed" not in types_ts and "recognize_again" not in types_ts

    def test_a_recognized_rows_code_is_read_only(self):
        editor = (SRC / "ir-rf-editor.ts").read_text(encoding="utf-8")
        assert "@property({ type: Boolean }) public codeLocked = false;" in editor
        assert "?readonly=${this.codeLocked}" in editor
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert ".codeLocked=${learnedRow(this._editSignal.signal)}" in source

    def test_a_recognized_result_opens_the_remotes_card(self):
        line = (SRC / "recognize-line.ts").read_text(encoding="utf-8")
        assert "keep_names?: boolean;" in line and "card_id?: string;" in line
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert "const open = cardToOpen(state, before);" in source
        assert "void this._openRecognized(open);" in source
        start = source.index("private async _openRecognized(")
        body = source[start:source.index("private async _unsubscribeRecognize(", start)]
        assert "await this._load();" in body
        assert "this._expandedId = cardId;" in body
        # A card that cannot be read leaves no empty open slot.
        assert (
            "this._expandedId = null;\n            this._expandedDevice = null;\n"
            "            return;"
        ) in body
        assert "scrollIntoView(" in body
        assert "data-card-id=${d.id}" in source

    def test_the_closed_line_and_the_strip(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        start = source.index("private _renderRecognizeLine(")
        body = source[start:source.index("private async _startRecognize(", start)]
        # Recognize waits for a number; Cancel is a button; the x on the
        # closed line closes it for good, on a result clears the result.
        assert "?disabled=${!count}" in body
        assert '<button class="rr-cancel"' in body
        assert 't("common.cancel")' in body
        assert 't("recognize.detected_before")' in body
        assert 't("recognize.detected_after")' in body
        assert (
            'view.kind === "closed" || view.kind === "unread"\n'
            "                    ? this._dismissRecognizeLine"
        ) in body
        assert "recognizeStrip(" in body
        assert "no_more" not in source and "rfRecognizeNext" not in source
        # The row carries its tile count, and the strip is the container
        # the grid rules ask about.
        assert '<div class="rr-row ${stripRowClass(strip.tiles.length)}' in body
        assert "unsafeCSS(stripGridCss())" in source
        # The count is read through the rule, and a start drops the pick.
        assert "recognizeCount(view.kind, this._recognizeCount[device.id], state)" in body
        assert "this._recognizeCount = afterStart(this._recognizeCount, deviceId);" in source
        # The dropdown says what it chooses: the sentence around it.
        assert (
            'aria-label=${[t("recognize.detected_before"), "...",'
            ' t("recognize.detected_after")]'
        ) in body

    def test_the_line_and_strip_take_their_colors_from_the_theme(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        start = source.index("/* Recognize Remote's line on a card")
        block = source[start:source.index(".pair-warn {", start)]
        assert "color-scheme" not in block
        # The only hex values are fallbacks inside a theme variable.

        for match in re.finditer(r"#[0-9a-fA-F]{3,6}\b", block):
            line = block[block.rfind("\n", 0, match.start()) + 1:block.find("\n", match.end())]
            assert "var(--" in line, line
        for surface in (
            "background: var(--primary-background-color);",
            "border: 1px solid var(--divider-color);",
            "color: var(--disabled-text-color, var(--secondary-text-color));",
            "background: var(--secondary-background-color);",
        ):
            assert surface in block
        assert "color-mix(in srgb, var(--primary-color) var(--rr-glow), transparent)" in block
        dark = (
            ":host([dark]) {\n            --heard-alpha: 0.12;\n"
            "            --rr-glow: 55%;\n            --rr-faint: 0.25;"
        )
        assert dark in source
        assert "container: rr-strip / inline-size;" in source

    def test_the_press_dots_are_the_sync_dots(self):
        assert "syncDotsStyles" in (SRC / "ir-rolling-learn.ts").read_text(encoding="utf-8")
        assert "syncDotsStyles" in (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")

    def test_a_recognized_row_sends_nothing(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        start = source.index("private _renderSignalActions(")
        body = source[start:source.index("private _renderTrash(", start)]
        assert "const learned = learnedRow(sig);" in body
        for chip in ("assign-btn", "test-btn"):
            gate = '${learned ? nothing : html`<button\n                class="action-btn '
            assert gate + chip in body

    def test_only_the_idle_x_dismisses(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")

        def method(name):
            start = source.index(f"private async {name}(")
            return source[start:source.index("\n    }\n", start)]

        assert "dismissRfNotice" in method("_dismissRecognizeLine")
        clear = method("_clearRecognizeResult")
        assert "rfRecognizeCancel" in clear and "dismissRfNotice" not in clear
        assert 'view.kind === "closed"' in source

    def test_the_name_box_opens(self):
        alias = (SRC / "ir-signal-alias.ts").read_text(encoding="utf-8")
        assert "@property({ type: Boolean }) public open = false;" in alias
        assert "this.placeholder || t(\"alias.placeholder\")" in alias
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert "?open=${opensNameBox(sig)}" in source

    def test_every_language_has_the_words(self):
        english = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
        assert {k: v for k, v in english.items() if k.startswith("recognize.")} == {
            "recognize.dismiss": "Dismiss",
            "recognize.start": "Recognize",
            "recognize.detected_before": "Changing codes detected. This remote has",
            "recognize.detected_after": "buttons that send signals.",
            "recognize.press_all": (
                "Press each button 4 times, one after another. Then once more round."
            ),
            "recognize.once_more": "Once more round, same order.",
            "recognize.first": "1st",
            "recognize.second": "2nd",
            "recognize.then_again": "then again",
            "recognize.press_again": "Press button {n} 4 more times",
            "recognize.button": "Button {n}",
            "recognize.recognized": "Remote recognized.",
            "recognize.recognized_again": (
                "Remote recognized. Use the same names to keep triggers."
            ),
            "recognize.not_recognized": "Couldn't recognize this remote.",
            "recognize.timed_out": "Recognize Remote timed out.",
            "recognize.unread_format": (
                "Changing codes detected. HAIR can't read this remote's format"
                " yet, so its codes can't be sent."
            ),
        }
        assert "sniffer.every_press_different" not in english
        halves = ("recognize.detected_before", "recognize.detected_after")
        for path in sorted((SRC / "locales").glob("*.json")):
            text = json.loads(path.read_text(encoding="utf-8"))
            for key in [k for k in english if k.startswith("recognize.")]:
                # Either half of the sentence may be empty where the
                # language puts the number first or last.
                assert key in text and (text[key] or key in halves), (path.name, key)
                assert "\u2014" not in text[key], (path.name, key)
            assert text[halves[0]] or text[halves[1]], path.name
            assert "recognize.no_more" not in text and "recognize.press_first" not in text
            assert "sniffer.every_press_different" not in text
