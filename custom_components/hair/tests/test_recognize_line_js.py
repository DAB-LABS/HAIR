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
        "presses": 0, "can_finish_list": False, "result": None,
    }
    return {**base, **kw}


def _result(status, fingerprints=None):
    return {
        "status": status, "recognized": [], "failed": [],
        "fingerprints": fingerprints or {},
    }


class TestTheLine:
    def test_a_marked_card_is_idle(self, call):
        view = call("recognizeLine", MARKED, None)
        assert view["kind"] == "idle"
        assert view["text"]["key"] == "sniffer.every_press_different"
        assert view["dots"] == 0

    def test_no_line_on_another_card(self, call):
        assert call("recognizeLine", {"rolling_state": None}, None)["kind"] == "none"
        assert call("recognizeLine", {"rolling_state": "none"}, _state())["kind"] == "none"

    def test_no_line_on_a_hidden_card(self, call):
        card = {**MARKED, "dismissed": True}
        assert call("recognizeLine", card, None)["kind"] == "none"
        active = _state(active=True, round=1, button=1)
        assert call("recognizeLine", card, active)["kind"] == "none"

    def test_the_x_closes_it(self, call):
        card = {**MARKED, "rolling_notice_dismissed": True}
        assert call("recognizeLine", card, _state())["kind"] == "none"

    def test_a_result_shows_even_after_the_x(self, call):
        card = {**MARKED, "rolling_notice_dismissed": True}
        done = _state(result=_result("not_recognized"))
        assert call("recognizeLine", card, done)["kind"] == "not_recognized"

    def test_a_cleared_failure_goes_back_to_idle(self, call):
        # The result's x clears the result only: the card asks again...
        assert call("recognizeLine", MARKED, _state())["kind"] == "idle"
        # ...unless the idle line was closed before.
        closed = {**MARKED, "rolling_notice_dismissed": True}
        assert call("recognizeLine", closed, _state())["kind"] == "none"

    def test_a_cleared_success_has_no_line(self, call):
        card = {**MARKED, "rf_recognized": True}
        assert call("recognizeLine", card, _state())["kind"] == "none"

    def test_a_recognized_card_with_no_result_has_no_line(self, call):
        card = {**MARKED, "rf_recognized": True}
        assert call("recognizeLine", card, _state())["kind"] == "none"

    def test_a_recognized_card_asks_again(self, call):
        card = {**MARKED, "rf_recognized": True, "recognize_again": True}
        view = call("recognizeLine", card, _state())
        assert view["kind"] == "idle"
        assert view["text"]["key"] == "sniffer.every_press_different"
        closed = {**card, "rolling_notice_dismissed": True}
        assert call("recognizeLine", closed, _state())["kind"] == "none"
        quiet = {**card, "recognize_again": False}
        assert call("recognizeLine", quiet, _state())["kind"] == "none"

    def test_a_second_result_asks_for_the_same_names(self, call):
        card = {**MARKED, "rf_recognized": True}
        again = {**_result("recognized"), "keep_names": True}
        view = call("recognizeLine", card, _state(result=again))
        assert view["kind"] == "recognized"
        assert view["text"]["key"] == "recognize.recognized_again"
        plain = {**_result("recognized"), "keep_names": False}
        view = call("recognizeLine", card, _state(result=plain))
        assert view["text"]["key"] == "recognize.recognized"

    def test_a_timed_out_round(self, call):
        view = call("recognizeLine", MARKED, _state(result={"status": "timed_out"}))
        assert view["kind"] == "timed_out"
        assert view["text"] == {"key": "recognize.timed_out", "params": {}}
        assert view["canStart"] is True
        # Shown even after the idle line's x, as other results are.
        closed = {**MARKED, "rolling_notice_dismissed": True}
        assert call("recognizeLine", closed, _state(result={"status": "timed_out"}))[
            "kind"] == "timed_out"

    def test_only_the_idle_line_and_a_timed_out_one_can_start(self, call):
        assert call("recognizeLine", MARKED, _state())["canStart"] is True
        for result in (_result("recognized"), _result("not_recognized")):
            assert call("recognizeLine", MARKED, _state(result=result))["canStart"] is False
        active = _state(active=True, round=1, button=1)
        assert call("recognizeLine", MARKED, active)["canStart"] is False

    def test_the_returned_line_wins_over_an_old_result(self, call):
        card = {**MARKED, "rf_recognized": True, "recognize_again": True}
        old = _state(result=_result("recognized"))
        view = call("recognizeLine", card, old)
        assert view["kind"] == "idle" and view["canStart"] is True
        # A session wins over everything.
        active = _state(active=True, round=1, button=1, result=_result("recognized"))
        assert call("recognizeLine", card, active)["kind"] == "asking"
        # The returned line closed by its x: the old result does not come back.
        closed = {**card, "rolling_notice_dismissed": True}
        assert call("recognizeLine", closed, old)["kind"] == "none"
        # Without the returned line, the result shows.
        quiet = {**card, "recognize_again": False}
        assert call("recognizeLine", quiet, old)["kind"] == "recognized"

    def test_round_one(self, call):
        view = call(
            "recognizeLine", MARKED,
            _state(active=True, round=1, button=2, presses=2),
        )
        assert view["kind"] == "asking"
        assert view["text"] == {"key": "recognize.press_first", "params": {}}
        assert view["label"] == {"key": "recognize.button", "params": {"n": "2"}}
        assert (view["dots"], view["filled"]) == (4, 2)
        assert view["canFinish"] is False

    def test_the_list_can_end(self, call):
        view = call(
            "recognizeLine", MARKED,
            _state(active=True, round=1, button=3, presses=0, can_finish_list=True),
        )
        assert view["canFinish"] is True
        assert view["filled"] == 0

    @pytest.mark.parametrize("round_", [2, "retry"])
    def test_round_two_and_a_retry(self, call, round_):
        view = call(
            "recognizeLine", MARKED,
            _state(active=True, round=round_, button=1, buttons=2, presses=3),
        )
        assert view["text"] == {"key": "recognize.press_again", "params": {"n": "1"}}
        assert view["label"]["params"] == {"n": "1"}
        assert view["filled"] == 3
        assert view["canFinish"] is False

    def test_a_session_shows_even_after_the_x(self, call):
        card = {**MARKED, "rolling_notice_dismissed": True}
        view = call("recognizeLine", card, _state(active=True, round=1, button=1))
        assert view["kind"] == "asking"

    def test_the_dots_never_overflow(self, call):
        view = call("recognizeLine", MARKED, _state(active=True, round=1, button=1, presses=9))
        assert view["filled"] == 4

    def test_the_results(self, call):
        card = {**MARKED, "rf_recognized": True}
        view = call("recognizeLine", card, _state(result=_result("recognized")))
        assert view["kind"] == "recognized"
        assert view["text"]["key"] == "recognize.recognized"
        view = call("recognizeLine", MARKED, _state(result=_result("not_recognized")))
        assert view["kind"] == "not_recognized"
        assert view["text"]["key"] == "recognize.not_recognized"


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

    def test_an_unnamed_row_is_hidden(self, call):
        unnamed = {**ONCE, "rf_unnamed": True}
        assert call("unnamedRow", unnamed) is True
        assert call("unnamedRow", ONCE) is False
        assert call("unnamedRow", UP) is False
        assert call("shownRows", [UP, unnamed, AGAIN, ONCE]) == [UP, AGAIN, ONCE]
        assert call("shownRows", []) == []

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
        for door in ("start", "next", "cancel", "state"):
            assert f'"hair/rf/recognize/{door}"' in api
        assert '"hair_recognize_updated"' in api
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert "this._subscribeRecognize()" in source
        assert "this._unsubscribeRecognize()" in source

    def test_unnamed_rows_are_not_listed_or_counted(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        start = source.index("private _renderExpanded(")
        body = source[start:source.index('<div class="signal-list">', start) + 400]
        assert "const shown = shownRows(device.signals);" in body
        assert 't("sniffer.signals_head", { count: shown.length })' in body
        assert "repeat(\n                            shown," in body
        assert "signal_count: shownRows(detail.signals).length" in source
        assert "if (ev.hit_count === 1 && !ev.rf_unnamed)" in source
        types_ts = (SRC / "types.ts").read_text(encoding="utf-8")
        assert "rf_unnamed?: boolean;" in types_ts

    def test_a_recognized_rows_code_is_read_only(self):
        editor = (SRC / "ir-rf-editor.ts").read_text(encoding="utf-8")
        assert "@property({ type: Boolean }) public codeLocked = false;" in editor
        assert "?readonly=${this.codeLocked}" in editor
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert ".codeLocked=${learnedRow(this._editSignal.signal)}" in source

    def test_the_line_comes_back_on_the_card(self):
        types_ts = (SRC / "types.ts").read_text(encoding="utf-8")
        assert "recognize_again?: boolean;" in types_ts
        line = (SRC / "recognize-line.ts").read_text(encoding="utf-8")
        assert "keep_names?: boolean;" in line

    def test_the_start_button_follows_the_view(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        start = source.index("private _renderRecognizeLine(")
        body = source[start:source.index("private async _startRecognize(", start)]
        assert "if (view.canStart)" in body
        assert 'view.kind === "idle"\n                    ? this._dismissRecognizeLine' in body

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
        assert 'view.kind === "idle"' in source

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
            "recognize.start": "Recognize Remote",
            "recognize.press_first": "Press a button 4 times",
            "recognize.press_again": "Press button {n} 4 more times",
            "recognize.button": "Button {n}",
            "recognize.no_more": "No more buttons",
            "recognize.recognized": "Remote recognized.",
            "recognize.recognized_again": (
                "Remote recognized. Use the same names to keep triggers."
            ),
            "recognize.not_recognized": "Couldn't recognize this remote.",
            "recognize.timed_out": "Recognize Remote timed out.",
        }
        for path in sorted((SRC / "locales").glob("*.json")):
            text = json.loads(path.read_text(encoding="utf-8"))
            for key in [k for k in english if k.startswith("recognize.")]:
                assert text.get(key), (path.name, key)
                assert "\u2014" not in text[key], (path.name, key)
