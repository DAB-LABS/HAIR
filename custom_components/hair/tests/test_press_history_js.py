"""The Held mark and the Mirror's history popover, in the panel.

``press-history.ts`` decides what the Held mark shows (only a held latest
press, its seconds) and which day a press falls on; it is transpiled with
the repo's own TypeScript and run under node, as ``test_candy_text_js.py``
does. Skipped when the frontend toolchain is not installed; the source
pins at the bottom run everywhere.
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
LOCALES = SRC / "locales"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

DRIVER = """
import { heldSeconds, formatSeconds, pressDay } from "./press-history.js";

const now = new Date(2026, 11, 13, 14, 30, 0);
const at = (d, h) => new Date(2026, 11, d, h, 0, 0).toISOString();
const out = {
    released: heldSeconds({ attributes: { event_type: "long_press_end", duration_s: 6.84 } }),
    pressed: heldSeconds({ attributes: { event_type: "single_press", duration_s: 0.1 } }),
    heldNow: heldSeconds({ attributes: { event_type: "long_press_start" } }),
    noDuration: heldSeconds({ attributes: { event_type: "long_press_end" } }),
    oddDuration: heldSeconds({ attributes: { event_type: "long_press_end", duration_s: "6" } }),
    noState: heldSeconds(undefined),
    unknown: heldSeconds({ attributes: {} }),
    fmt: [6.84, 0.36, 2, 12.4, 61].map(formatSeconds),
    days: [pressDay(at(13, 9), now), pressDay(at(12, 21), now), pressDay(at(10, 8), now),
           pressDay("not a time", now)],
};
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("pressjs")
    subprocess.run(
        [
            str(TSC), "src/press-history.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler", "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")], check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


def test_the_pill_only_for_a_held_latest_press(run):
    assert run["released"] == 6.84
    for key in ("pressed", "heldNow", "noDuration", "oddDuration", "noState", "unknown"):
        assert run[key] is None, key


def test_seconds_one_decimal_under_ten(run):
    assert run["fmt"] == ["6.8", "0.4", "2.0", "12", "61"]


def test_today_yesterday_earlier(run):
    assert run["days"] == ["today", "yesterday", "earlier", "earlier"]


# --- source pins -----------------------------------------------------------


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_the_heard_rows_caret_is_its_own_button_the_row_still_links():
    mirror = _src("ir-mirror.ts")
    # A heard row's link has no chevron of its own; a send's keeps it.
    flat = re.sub(r"\s+", " ", mirror)
    assert '${inner}${heardRow ? nothing : html`<svg class="go"' in flat
    assert "${heardRow && r.triggerId ? this._renderHistoryButton(r.triggerId, r.title)" in flat
    button = mirror.split("private _renderHistoryButton(", 1)[1].split("\n    }\n", 1)[0]
    assert "e.stopPropagation();" in button and 'aria-expanded=' in button
    assert "<ir-press-history" in mirror and '@close=${() => (this._history = null)}' in mirror


def test_the_held_pill_in_the_mirror_and_on_a_sniffer_row_with_a_button():
    mirror = _src("ir-mirror.ts")
    assert ".entityId=${this._buttonEntity(r.triggerId)}" in mirror
    sniffer = _src("ir-signal-monitor.ts")
    flat = re.sub(r"\s+", " ", sniffer)
    assert 'slot="trailing" .hass=${this.hass} .entityId=${this._buttonEntityFor(sig)}' in flat
    finder = sniffer.split("private _buttonEntityFor(", 1)[1].split("\n    }\n", 1)[0]
    assert "triggerMatchesSignal(tr, signal)" in finder and "button_entity_id" in finder


def test_the_popover_opens_in_the_top_layer_and_scrolls_about_ten():
    src = _src("ir-press-history.ts")
    assert 'popover="manual"' in src
    updated = src.split("protected updated(): void {", 1)[1].split("\n    }\n", 1)[0]
    assert "panel.showPopover();" in updated
    styles = src.split("static styles", 1)[1]
    panel = styles.split(".panel {", 1)[1].split("}", 1)[0]
    for rule in ("position: fixed;", "inset: auto;", "margin: 0;"):
        assert rule in panel, rule
    lst = styles.split(".list {", 1)[1].split("}", 1)[0]
    assert "max-height: 262px;" in lst and "overflow-y: auto;" in lst
    # Its own scrolling does not close it; a page scroll does.
    assert 'e.type === "scroll" && e.composedPath().includes(this)' in src
    mirror = _src("ir-mirror.ts")
    toggle = mirror.split("private _toggleHistory(", 1)[1].split("\n    }\n", 1)[0]
    assert "Math.max(8, Math.min(box.right - 340, window.innerWidth - 348))" in toggle


def test_its_caret_closes_it_again():
    # The popover's outside click runs first (capture phase): a click on
    # the caret that opened it is the caret's to answer, which closes it.
    src = _src("ir-press-history.ts")
    outside = src.split("private _outside = (e: Event) => {", 1)[1].split("\n    };\n", 1)[0]
    assert "if (this.opener && path.includes(this.opener)) return;" in outside
    mirror = _src("ir-mirror.ts")
    assert ".opener=${this._history.opener}" in mirror
    toggle = mirror.split("private _toggleHistory(", 1)[1].split("\n    }\n", 1)[0]
    assert "opener: button" in toggle
    assert toggle.index("this._history = null;") < toggle.index("opener: button")


def test_no_presses_reads_true_for_an_excluded_button_too():
    english = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
    assert english["presses.none"] == "No presses in Home Assistant's history."


def test_it_asks_the_door_by_trigger():
    api = _src("api.ts")
    door = api.split("getMirrorPresses(triggerId: string)", 1)[1].split("\n    }\n", 1)[0]
    assert 'type: "hair/mirror/presses"' in door and "trigger_id: triggerId" in door


KEYS = (
    "held.title", "presses.open", "presses.title", "presses.count",
    "presses.today", "presses.yesterday", "presses.loading", "presses.no_history",
    "presses.none", "presses.failed", "presses.held_now", "presses.foot",
)


def test_the_held_mark_is_a_small_stopwatch_and_a_number():
    # Owner, 12-14: no outline, no circle, no "s"; small, so it falls
    # away at the end of the row. The hover still says "Held 9.1 s".
    src = _src("ir-held-pill.ts")
    render = src.split("render() {", 1)[1].split("static styles", 1)[0]
    assert "${shown}</span" in render and "held.seconds" not in render
    assert 't("held.title", { seconds: shown })' in render
    styles = src.split("static styles", 1)[1]
    held = styles.split(".held {", 1)[1].split("}", 1)[0]
    assert "border" not in held and "background" not in held and "padding" not in held
    assert "color: var(--secondary-text-color);" in held
    assert "font-size: 11px;" in held
    for path in sorted(LOCALES.glob("*.json")):
        assert "held.seconds" not in json.loads(path.read_text(encoding="utf-8")), path.name


def test_twelve_locales_carry_the_words_with_their_placeholders():
    english = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
    files = sorted(LOCALES.glob("*.json"))
    assert len(files) == 12 and (LOCALES / "zh-Hant.json") in files
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in KEYS:
            assert data.get(key), (path.name, key)
            assert set(re.findall(r"\{\w+\}", data[key])) == set(
                re.findall(r"\{\w+\}", english[key])
            ), (path.name, key)
            assert "—" not in data[key], (path.name, key)
