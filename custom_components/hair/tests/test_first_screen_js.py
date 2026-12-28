"""The Sniffer's first screen, said for the receivers an install has.

``first-screen.ts`` decides, per pill, which card the Sniffer shows while
it has no remote cards: no receiver, ready (always-on infrared only),
needs a click, a mix, and every receiver offline; which group (infrared,
radio) holds which labelled list (always listening, click to capture,
needs a switch) and which pills, which sentences a list teaches with
(sweeping included), what each inline pill shows beside its name, that
one name shows once per medium, and when the frequency hint shows. The rules are transpiled
with the repo's TypeScript and run under node (skipped without the
toolchain); the source pins at the bottom run everywhere.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import ClassVar

import pytest

FRONTEND = Path(__file__).parent.parent / "frontend"
SRC = FRONTEND / "src"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"

TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

DRIVER = """
import * as first from "./first-screen.js";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const calls = JSON.parse(input);
console.log(JSON.stringify(calls.map(([name, args]) => first[name](...args))));
"""


@pytest.fixture(scope="module")
def call(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("firstscreenjs")
    subprocess.run(
        [
            str(TSC), "src/first-screen.ts",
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


def _tune(hz=433_920_000, form="select", kind="hz"):
    return {"form": form, "now": {"kind": kind, "hz": hz if kind == "hz" else None}}


def pill(name, look, medium="ir", tune=None, seconds=None, shown=True):
    return {
        "receiver": f"infrared.{name.lower().replace(' ', '_')}",
        "name": name, "medium": medium, "look": look, "shown": shown,
        "tune": tune, "seconds": seconds,
    }


LIVING = pill("Living Room", "status")
OFFICE = pill("Office CC1101", "hearing", "rf", _tune(), 30)
RM4 = pill("RM4 Pro", "idle", "ir", None, 30)
ATHOM = pill("Athom", "hearing", "rf", _tune(form="fixed"), 30)
NO_SWITCH = pill("Learner", "waiting", "ir")
DOWN = pill("Down", "offline", "rf", _tune(), 30)


def groups(screen):
    return [g["medium"] for g in screen["groups"]]


def group(screen, medium):
    found = [g for g in screen["groups"] if g["medium"] == medium]
    assert len(found) == 1, screen["groups"]
    return found[0]


def kinds(g):
    return [lst["kind"] for lst in g["lists"]]


def lst(screen, medium, kind):
    found = [x for x in group(screen, medium)["lists"] if x["kind"] == kind]
    assert len(found) == 1, group(screen, medium)
    return found[0]


def lines(x):
    return [(ln["key"], ln.get("count")) for ln in x["lines"]]


def names(x):
    return [p["name"] for p in x["pills"]]


def last(screen):
    return screen["last"]["key"] if screen["last"] else None


class TestTheStates:
    def test_no_receiver(self, call):
        s = call("firstScreen", [])
        assert s["state"] == "none"
        assert s["title"]["key"] == "first.none_title"
        assert s["body"]["key"] == "first.none_body"
        assert s["groups"] == [] and s["last"] is None
        assert s["hint"]["key"] == "first.none_hint"
        assert s["link"] == {
            "key": "first.link_receivers",
            "href": "https://github.com/DAB-LABS/HAIR#requirements",
        }

    def test_ready(self, call):
        s = call("firstScreen", [LIVING])
        assert s["state"] == "ready"
        assert s["title"]["key"] == "first.ready_title"
        assert groups(s) == ["ir"]
        ir = group(s, "ir")
        assert ir["heading"] == "first.ir_heading" and ir["hint"] is None
        assert kinds(ir) == ["always"]
        x = lst(s, "ir", "always")
        assert x["label"] == "first.label_always"
        assert lines(x) == [("first.always_text", 1)]
        assert names(x) == ["Living Room"]
        assert x["pills"][0]["always"] is True
        assert x["pills"][0]["pressable"] is False
        assert last(s) == "first.last_step"
        assert s["hint"] is None
        assert s["link"]["href"] == "https://github.com/DAB-LABS/HAIR#capture-a-remote"

    def test_ready_with_two(self, call):
        s = call("firstScreen", [LIVING, pill("Bedroom", "status")])
        x = lst(s, "ir", "always")
        assert names(x) == ["Living Room", "Bedroom"]
        assert lines(x) == [("first.always_text", 2)]

    def test_needs_a_click(self, call):
        s = call("firstScreen", [OFFICE])
        assert s["state"] == "click"
        assert s["title"]["key"] == "first.heard_title"
        assert groups(s) == ["rf"]
        rf = group(s, "rf")
        assert rf["heading"] == "first.rf_heading"
        assert kinds(rf) == ["click"]
        x = lst(s, "rf", "click")
        assert x["label"] == "first.label_click"
        assert lines(x) == [("first.rf_click_text", 1)]
        p = x["pills"][0]
        assert p["mhz"] == "433.92" and p["seconds"] == 30 and p["sweep"] is False
        assert p["pressable"] is True
        assert rf["hint"]["key"] == "first.hint_frequency"
        assert s["hint"] is None
        assert last(s) == "first.last_step"

    def test_a_mix(self, call):
        s = call("firstScreen", [LIVING, OFFICE, RM4])
        assert s["state"] == "mix"
        assert s["title"]["key"] == "first.heard_title"
        assert groups(s) == ["ir", "rf"]
        assert kinds(group(s, "ir")) == ["always", "click"]
        assert names(lst(s, "ir", "always")) == ["Living Room"]
        click = lst(s, "ir", "click")
        assert names(click) == ["RM4 Pro"]
        assert lines(click) == [("first.ir_click_text", 1)]
        assert click["pills"][0]["seconds"] == 30 and click["pills"][0]["mhz"] is None
        assert group(s, "ir")["hint"] is None
        assert names(lst(s, "rf", "click")) == ["Office CC1101"]
        assert group(s, "rf")["hint"]["key"] == "first.hint_frequency"
        assert last(s) == "first.last_step"

    def test_radio_comes_after_infrared_whatever_the_order(self, call):
        s = call("firstScreen", [OFFICE, RM4])
        assert groups(s) == ["ir", "rf"]

    def test_a_mix_with_several_of_each(self, call):
        s = call("firstScreen", [
            LIVING, pill("Bedroom", "status"), OFFICE, RM4, pill("Den", "idle"),
        ])
        assert names(lst(s, "ir", "always")) == ["Living Room", "Bedroom"]
        click = lst(s, "ir", "click")
        assert names(click) == ["RM4 Pro", "Den"]
        assert lines(click) == [("first.ir_click_text", 2)]

    def test_an_open_window_is_still_a_click_pill(self, call):
        for look in ("open", "sweep"):
            s = call("firstScreen", [pill("Office", look, "rf", _tune(), 30)])
            assert s["state"] == "click"
            assert lst(s, "rf", "click")["pills"][0]["pressable"] is True

    def test_an_always_on_radio_receiver_is_a_click_pill(self, call):
        # An always-on radio receiver's pill is a software window: it
        # reads "hearing", so the card lists it to click.
        s = call("firstScreen", [LIVING, OFFICE])
        assert s["state"] == "mix"
        assert kinds(group(s, "ir")) == ["always"]
        assert kinds(group(s, "rf")) == ["click"]
        assert lst(s, "rf", "click")["pills"][0]["always"] is False


class TestTheBench:
    """Two infrared receivers on one board, both named for it; a capture
    device; three radio receivers."""

    PILLS: ClassVar[list[dict]] = [
        {**pill("Athom IR-RF", "status"), "receiver": "infrared.athom_ir_proxy"},
        {**pill("Athom IR-RF", "status"), "receiver": "infrared.athom_ir_hold"},
        {**pill("Broadlink RM4 Pro", "idle", "ir", None, 30), "receiver": "infrared.rm4"},
        {**pill("Athom IR-RF", "hearing", "rf", _tune(), 30), "receiver": "radio_frequency.athom"},
        {**pill("Broadlink RM4 Pro", "idle", "rf", _tune(form="fixed"), 30),
         "receiver": "radio_frequency.rm4"},
        {**pill("ESP32 CC1101", "hearing", "rf", _tune(315_000_000), 30),
         "receiver": "radio_frequency.cc1101"},
    ]

    def test_the_card(self, call):
        s = call("firstScreen", self.PILLS)
        assert s["state"] == "mix"
        assert kinds(group(s, "ir")) == ["always", "click"]
        assert names(lst(s, "ir", "always")) == ["Athom IR-RF"]
        assert lines(lst(s, "ir", "always")) == [("first.always_text", 1)]
        assert names(lst(s, "ir", "click")) == ["Broadlink RM4 Pro"]
        rf = lst(s, "rf", "click")
        assert names(rf) == ["Athom IR-RF", "Broadlink RM4 Pro", "ESP32 CC1101"]
        assert [p["mhz"] for p in rf["pills"]] == ["433.92", "433.92", "315"]
        assert lines(rf) == [("first.rf_click_text", 3)]
        assert group(s, "rf")["hint"]["key"] == "first.hint_frequency"

    def test_two_names_on_one_board_both_show(self, call):
        pills = [dict(p) for p in self.PILLS]
        pills[0]["name"] = "Athom IR-RF IR Proxy Receiver"
        pills[1]["name"] = "Athom IR-RF IR Hold Receiver"
        s = call("firstScreen", pills)
        x = lst(s, "ir", "always")
        assert names(x) == ["Athom IR-RF IR Proxy Receiver", "Athom IR-RF IR Hold Receiver"]
        assert lines(x) == [("first.always_text", 2)]


class TestOneNamePerList:
    def test_two_always_pills_with_one_name(self, call):
        s = call("firstScreen", [
            {**LIVING, "receiver": "infrared.a"}, {**LIVING, "receiver": "infrared.b"},
        ])
        x = lst(s, "ir", "always")
        assert names(x) == ["Living Room"] and lines(x) == [("first.always_text", 1)]

    def test_two_click_pills_with_one_name_act_on_the_first(self, call):
        s = call("firstScreen", [
            {**RM4, "receiver": "infrared.first"}, {**RM4, "receiver": "infrared.second"},
        ])
        x = lst(s, "ir", "click")
        assert [p["receiver"] for p in x["pills"]] == ["infrared.first"]
        assert x["pills"][0]["pressable"] is True
        assert lines(x) == [("first.ir_click_text", 1)]

    def test_a_click_pill_named_as_an_always_pill_shows_in_its_own_list(self, call):
        for pills in ([LIVING, {**RM4, "name": "Living Room"}],
                      [{**RM4, "name": "Living Room"}, LIVING]):
            s = call("firstScreen", pills)
            assert kinds(group(s, "ir")) == ["always", "click"]
            assert names(lst(s, "ir", "always")) == ["Living Room"]
            assert names(lst(s, "ir", "click")) == ["Living Room"]

    def test_two_radio_pills_with_one_name_on_two_frequencies_both_show(self, call):
        high = pill("Attic", "hearing", "rf", _tune(433_920_000), 30)
        low = {**pill("Attic", "hearing", "rf", _tune(315_000_000), 30),
               "receiver": "radio_frequency.attic_315"}
        x = lst(call("firstScreen", [high, low]), "rf", "click")
        assert [p["mhz"] for p in x["pills"]] == ["433.92", "315"]
        assert lines(x) == [("first.rf_click_text", 2)]

    def test_two_radio_pills_with_one_name_on_one_frequency_show_once(self, call):
        first = pill("Attic", "hearing", "rf", _tune(), 30)
        second = {**first, "receiver": "radio_frequency.attic_b"}
        x = lst(call("firstScreen", [first, second]), "rf", "click")
        assert [p["receiver"] for p in x["pills"]] == [first["receiver"]]

    def test_the_same_name_in_both_media_shows_in_both(self, call):
        s = call("firstScreen", [{**RM4, "name": "Board"}, {**OFFICE, "name": "Board"}])
        assert names(lst(s, "ir", "click")) == ["Board"]
        assert names(lst(s, "rf", "click")) == ["Board"]

    def test_one_per_name(self, call):
        a, b, c = pill("A", "idle"), pill("A", "status"), pill("B", "idle")
        assert [p["look"] for p in call("onePerName", [a, b, c])] == ["idle", "idle"]
        sweep = pill("A", "idle", "rf", _tune(kind="sweep"))
        tuned = pill("A", "idle", "rf", _tune())
        assert len(call("onePerName", [sweep, tuned, {**tuned}])) == 2


class TestTheEdges:
    def test_every_receiver_offline(self, call):
        s = call("firstScreen", [DOWN])
        assert s["state"] == "offline"
        assert s["title"] == {"key": "first.offline_title", "count": 1}
        assert s["body"] == {"key": "first.offline_body", "count": 1}
        assert s["groups"] == [] and s["hint"] is None
        assert s["last"] is None and s["link"] is None
        two = call("firstScreen", [DOWN, pill("Gone", "offline")])
        assert two["title"]["count"] == 2

    def test_offline_pills_are_left_out(self, call):
        s = call("firstScreen", [DOWN, OFFICE, pill("Gone", "offline")])
        assert s["state"] == "click"
        assert groups(s) == ["rf"]
        assert names(lst(s, "rf", "click")) == ["Office CC1101"]
        s = call("firstScreen", [DOWN, LIVING])
        assert s["state"] == "ready"
        assert groups(s) == ["ir"]

    def test_no_switch_alone(self, call):
        s = call("firstScreen", [NO_SWITCH])
        assert s["state"] == "click"
        assert kinds(group(s, "ir")) == ["waiting"]
        x = lst(s, "ir", "waiting")
        assert x["label"] == "first.label_switch"
        assert lines(x) == [("first.no_switch", None)]
        assert names(x) == ["Learner"]
        assert x["pills"][0]["pressable"] is False and x["pills"][0]["always"] is False
        assert group(s, "ir")["hint"] is None
        assert last(s) == "first.last_step"

    def test_no_switch_beside_a_click_pill(self, call):
        s = call("firstScreen", [NO_SWITCH, RM4])
        assert kinds(group(s, "ir")) == ["click", "waiting"]
        assert names(lst(s, "ir", "click")) == ["RM4 Pro"]

    def test_no_switch_in_a_mix(self, call):
        s = call("firstScreen", [LIVING, NO_SWITCH])
        assert s["state"] == "mix"
        assert kinds(group(s, "ir")) == ["always", "waiting"]


class TestTheRadioSentences:
    @pytest.mark.parametrize("tune", [
        _tune(form="none", kind="none"), _tune(kind="unknown"), None,
    ])
    def test_no_frequency_number(self, call, tune):
        s = call("firstScreen", [pill("Office", "hearing", "rf", tune, 30)])
        p = lst(s, "rf", "click")["pills"][0]
        assert p["mhz"] is None and p["seconds"] == 30

    def test_no_seconds(self, call):
        s = call("firstScreen", [pill("Office", "idle", "rf", _tune(), None)])
        p = lst(s, "rf", "click")["pills"][0]
        assert p["mhz"] == "433.92" and p["seconds"] is None

    def test_every_pill_sweeps(self, call):
        for p in (
            pill("Office", "hearing", "rf", _tune(kind="sweep"), 30),
            pill("Office", "sweep", "rf", _tune(), 30),
        ):
            s = call("firstScreen", [p])
            x = lst(s, "rf", "click")
            assert lines(x) == [("first.rf_sweep_text", 1)]
            assert x["pills"][0]["sweep"] is True

    def test_sweeping_beside_tuned(self, call):
        sweep = pill("Scanner", "hearing", "rf", _tune(kind="sweep"), 30)
        s = call("firstScreen", [OFFICE, sweep])
        x = lst(s, "rf", "click")
        assert lines(x) == [("first.rf_click_text", 2), ("first.rf_sweep_text", 1)]
        assert [p["sweep"] for p in x["pills"]] == [False, True]

    def test_infrared_has_no_frequency(self, call):
        s = call("firstScreen", [RM4])
        p = lst(s, "ir", "click")["pills"][0]
        assert p["mhz"] is None and p["badge"] == "IR" and p["sweep"] is False

    def test_a_hidden_pill_is_not_pressed(self, call):
        s = call("firstScreen", [{**OFFICE, "shown": False}])
        assert lst(s, "rf", "click")["pills"][0]["pressable"] is False


class TestTheHint:
    def test_only_a_radio_click_pill_that_can_change(self, call):
        def hint(pills):
            s = call("firstScreen", pills)
            return [g["hint"]["key"] for g in s["groups"] if g["hint"]]

        assert hint([RM4]) == []
        assert hint([ATHOM]) == []
        none = pill("Auto", "hearing", "rf", _tune(form="none", kind="none"), 30)
        assert hint([none]) == []
        assert hint([pill("N", "idle", "rf", _tune(form="number"))]) == ["first.hint_frequency"]
        assert hint([LIVING, OFFICE]) == ["first.hint_frequency"]
        assert hint([LIVING, RM4]) == []

    def test_the_hint_sits_in_the_radio_group(self, call):
        s = call("firstScreen", [LIVING, RM4, OFFICE])
        assert group(s, "ir")["hint"] is None
        assert group(s, "rf")["hint"]["key"] == "first.hint_frequency"


class TestTheWords:
    def test_tokens(self, call):
        assert call("splitTokens", "Click {use} on it.") == [
            {"text": "Click "}, {"token": "use"}, {"text": " on it."},
        ]


class TestThePanel:
    def _read(self, name):
        return (SRC / name).read_text(encoding="utf-8")

    def test_the_card_draws_from_the_rules(self):
        source = self._read("ir-signal-monitor.ts")
        assert 'from "./first-screen.js"' in source
        assert "firstScreen(" in source
        assert "sniffer.norx_" not in source and "sniffer.empty_title" not in source
        assert "screen.groups.map(" in source and "group.lists.map(" in source
        assert "first-steps" not in source and "joinParts" not in source

    def test_an_inline_pill_only_asks_the_row(self):
        source = self._read("ir-signal-monitor.ts")
        start = source.index("private _pressInline(")
        body = source[start:source.index("\n    }\n", start)]
        assert "row?.press(receiver)" in body
        for door in ("receiverListen", "this.api", "callService"):
            assert door not in body
        # An inline pill presses the receiver it carries, and nothing else
        # in the card opens a window.
        start = source.index("private _renderInlinePill(")
        draw = source[start:source.index("\n    }\n", start)]
        assert "this._pressInline(pill.receiver)" in draw
        for door in ("receiverListen", "this.api", "callService", ".press("):
            assert door not in draw
        start = source.index("private _renderFirstScreen(")
        card = source[start:source.index("private _visibleDevices(", start)]
        assert card.count("this._pressInline(") == 1
        assert card.count(".press(") == 1

    def test_a_failed_read_keeps_the_rows_and_claims_nothing(self):
        source = self._read("ir-signal-monitor.ts")
        start = source.index("private async _loadListenRows(")
        body = source[start:source.index("\n    }\n", start)]
        tried, failed = body.split("} catch {")
        # Only a read that worked says the rows are known.
        assert "this._listenRows = await this.api.captureReceivers(true);" in tried
        assert "this._listenRowsLoaded = true;" in tried
        assert "_listenRows" not in failed.replace("// Keep the rows held", "")
        # The card is drawn only once the rows are known.
        start = source.index("private _renderFirstScreen(")
        card = source[start:source.index("firstScreen(pills)", start)]
        assert "!this._listenRowsLoaded" in card and "sniffer.scanning" in card
        assert source.count("this._listenRowsLoaded = ") == 1

    def test_the_row_runs_the_chips_own_press(self):
        row = self._read("ir-listen-row.ts")
        start = row.index("public press(")
        body = row[start:row.index("\n    }\n", start)]
        assert "chip.press()" in body and "this.api" not in body
        chip = self._read("ir-listen-chip.ts")
        start = chip.index("public press(")
        body = chip[start:chip.index("\n    }\n", start)]
        assert "pillPressable(look)" in body
        assert "this._press(look, live.on)" in body

    def test_every_language_has_the_words(self):
        english = json.loads((SRC / "locales" / "en.json").read_text(encoding="utf-8"))
        wanted = [k for k in english if k.startswith("first.")]
        assert wanted
        for path in sorted((SRC / "locales").glob("*.json")):
            text = json.loads(path.read_text(encoding="utf-8"))
            for key in wanted:
                assert text.get(key), (path.name, key)
                assert "\u2014" not in text[key], (path.name, key)
