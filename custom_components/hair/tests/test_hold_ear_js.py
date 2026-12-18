"""Hold receivers in the panel: the pill's hold timing glyph and the
Candy Drawer's line.

``hold-toggle.ts`` decides what the glyph on a receiver's pill does: it
is one switch, on or off, and only asks which receiver when a device
could have more than one main receiver and HAIR suggests none.
``candy-text.ts`` prints a hold receiver's frame as timing, not a press.
Both are transpiled with the repo's own TypeScript and run under node,
as ``test_candy_text_js.py`` does. Skipped when the frontend toolchain is
not installed; the source pins at the bottom run everywhere.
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
import {
    hasHoldToggle, holdToggle, holdClick, holdTitleKey, HOLD_DOCS_URL,
} from "./hold-toggle.js";
import { formatBlock } from "./candy-text.js";

const base = { receiver_entity_id: "infrared.bench_hold", always_on: true, hold_candidate: true };
const one = { ...base, hold_choices: [{ entity_id: "infrared.bench_main", name: "Bench main" }] };
const two = { ...base, hold_choices: [
    { entity_id: "infrared.bench_main", name: "Bench main" },
    { entity_id: "infrared.bench_other", name: "Bench other" },
] };
const show = (row) => {
    const s = holdToggle(row);
    return { ...s, click: holdClick(s), title: holdTitleKey(s) };
};
const out = {
    none: hasHoldToggle({ ...base, hold_candidate: false, hold_choices: [] }),
    mainReceiver: hasHoldToggle({
        receiver_entity_id: "infrared.bench_main", always_on: true, hold_candidate: false,
        hold_choices: [{ entity_id: "infrared.bench_hold", name: "Bench hold" }],
    }),
    candidate: hasHoldToggle(one),
    one: show(one),
    oneSuggested: show({ ...one, hold_suggested: "infrared.bench_main" }),
    twoSuggested: show({ ...two, hold_suggested: "infrared.bench_other" }),
    twoNone: show(two),
    twoLikely: show({ ...two, hold_likely: true }),
    staleSuggestion: show({ ...two, hold_suggested: "infrared.gone" }),
    on: show({ ...base, hold_for: "infrared.bench_main", hold_choices: [] }),
    taken: show({
        receiver_entity_id: "infrared.bench_main", always_on: true, hold_candidate: true,
        hold_for: null, hold_choices: [], hold_ear: "infrared.bench_hold",
    }),
    onHasToggle: hasHoldToggle({ ...base, hold_for: "infrared.bench_main", hold_choices: [] }),
    lone: {
        has: hasHoldToggle({
            receiver_entity_id: "infrared.kitchen", always_on: true,
            hold_candidate: false, hold_choices: [], hold_hint: true,
        }),
        ...show({
            receiver_entity_id: "infrared.kitchen", always_on: true,
            hold_candidate: false, hold_choices: [], hold_hint: true,
        }),
    },
    loneNoHint: hasHoldToggle({
        receiver_entity_id: "infrared.kitchen", always_on: true,
        hold_candidate: false, hold_choices: [], hold_hint: false,
    }),
    docsUrl: HOLD_DOCS_URL,
    hold: formatBlock({
        ts: 1793473471.218, dir: "rx", medium: "ir", stage: "hold", verdict: null,
        entity_id: "infrared.bench_hold", name: "Bench hold",
        protocol: null, address: null, command: null, fingerprint: null, covers: null,
        carrier_hz: 38000, frames: 1, pronto: null, raw: [4500, -4500, 560],
        ditto: false, echo: null, echo_of: null, echo_via: null,
    }, "UTC"),
};
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("holdearjs")
    subprocess.run(
        [
            str(TSC), "src/hold-toggle.ts", "src/candy-text.ts",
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


def test_no_choice_no_glyph(run):
    assert run["none"] is False
    assert run["onHasToggle"] is True


def test_only_a_candidate_shows_it_never_a_main_receiver(run):
    # A main receiver could pair the other way round, but never shows a
    # stopwatch, so nothing disappears when its hold receiver turns on.
    assert run["mainReceiver"] is False
    assert run["candidate"] is True


def test_one_possible_main_receiver_is_one_click_on(run):
    one = run["one"]
    assert (one["on"], one["suggested"], one["main"], one["chooser"]) == (
        False, False, "infrared.bench_main", [],
    )
    assert one["click"] == {"set": "infrared.bench_main", "declined": None}
    assert one["title"] == "hold.title_off"


def test_a_suggestion_is_one_click_and_reads_as_off(run):
    s = run["oneSuggested"]
    assert (s["on"], s["suggested"], s["main"]) == (False, True, "infrared.bench_main")
    assert s["click"] == {"set": "infrared.bench_main", "declined": None}
    # Two looks only, blue and grey (owner): a suggestion reads as off.
    assert s["title"] == "hold.title_off"


def test_two_possible_mains_the_suggested_one_is_the_click(run):
    s = run["twoSuggested"]
    assert (s["main"], s["chooser"]) == ("infrared.bench_other", [])
    assert s["click"] == {"set": "infrared.bench_other", "declined": None}


def test_not_sure_which_main_asks_which(run):
    s = run["twoLikely"]
    assert (s["on"], s["suggested"], s["main"]) == (False, True, None)
    assert s["click"] == {"choose": ["infrared.bench_main", "infrared.bench_other"]}
    assert s["title"] == "hold.title_off"


def test_two_possible_mains_and_no_suggestion_asks_which(run):
    for key in ("twoNone", "staleSuggestion"):
        s = run[key]
        assert (s["on"], s["suggested"], s["main"]) == (False, False, None), key
        assert s["chooser"] == ["infrared.bench_main", "infrared.bench_other"], key
        assert s["click"] == {"choose": ["infrared.bench_main", "infrared.bench_other"]}, key
        assert s["title"] == "hold.title_off", key


def test_the_other_of_a_pair_shows_off_and_stays_put(run):
    # Its partner is on: it stays, grey, names the receiver timing its
    # holds, and a click changes nothing (no swap by accident).
    s = run["taken"]
    assert (s["on"], s["suggested"], s["main"], s["chooser"]) == (
        False, False, "infrared.bench_hold", [],
    )
    assert s["taken"] is True
    assert s["click"] == {"none": True}
    assert s["title"] == "hold.title_taken"


def test_on_click_turns_it_off_and_is_not_suggested_again(run):
    s = run["on"]
    assert (s["on"], s["main"]) == (True, "infrared.bench_main")
    assert s["click"] == {"set": None, "declined": "infrared.bench_main"}
    assert s["title"] == "hold.title_on"


def test_a_lone_esphome_receiver_shows_the_grey_hint(run):
    assert run["lone"]["has"] is True
    assert run["loneNoHint"] is False
    lone = run["lone"]
    assert lone["hint"] is True and lone["on"] is False and lone["taken"] is False
    assert lone["title"] == "hold.title_hint"


def test_the_hints_click_opens_the_docs_and_saves_nothing(run):
    assert run["lone"]["click"] == {"docs": run["docsUrl"]}
    assert run["docsUrl"] == (
        "https://github.com/DAB-LABS/HAIR/blob/main/docs/receiver-timing.md#held-buttons"
    )


def test_the_hint_links_to_a_section_that_exists():
    docs = (FRONTEND.parent.parent.parent / "docs" / "receiver-timing.md").read_text(
        encoding="utf-8"
    )
    assert "\n## Held buttons\n" in docs


def test_the_hints_click_opens_a_new_tab():
    src = (SRC / "ir-hold-toggle.ts").read_text(encoding="utf-8")
    click = src.split("private _click(): void {", 1)[1].split("\n    }\n", 1)[0]
    assert 'window.open(action.docs, "_blank", "noopener");' in click
    assert click.index('"docs" in action') < click.index("this._save(")


def test_a_hold_frame_prints_as_timing_not_a_press(run):
    lines = run["hold"].split("\n")
    assert "hold timing, not a press" in lines[0]
    assert "new" not in lines[0]
    assert len(lines) == 2 and lines[1].startswith("Raw")


# --- source pins -----------------------------------------------------------


def test_the_sniffer_rereads_its_rows_after_a_pairing():
    src = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
    assert "@hold-ear-changed=${() => void this._loadListenRows()}" in src


def test_emitter_lists_still_know_hold_ears_are_receivers():
    for name in ("ir-device-list.ts", "ir-emitter-picker.ts"):
        assert "listReceivers(true)" in (SRC / name).read_text(encoding="utf-8")
    assert "receivers.filter((r) => !r.hold_for)" in (SRC / "ir-device-list.ts").read_text(
        encoding="utf-8"
    )


def test_the_pill_carries_the_hold_glyph_not_a_caret():
    chip = (SRC / "ir-listen-chip.ts").read_text(encoding="utf-8")
    assert 'import "./ir-hold-toggle.js";' in chip
    assert "hasHoldToggle(row)" in chip
    assert "<ir-hold-toggle" in chip and "ir-hold-ear-menu" not in chip
    assert not (SRC / "ir-hold-ear-menu.ts").exists()
    assert not (SRC / "hold-ear-menu-items.ts").exists()


def test_on_and_off_look_different_at_rest():
    src = (SRC / "ir-hold-toggle.ts").read_text(encoding="utf-8")
    assert 'class="glyph ${s.on ? "on" : "off"}"' in src
    assert 'aria-pressed=${s.hint ? nothing : s.on ? "true" : "false"}' in src
    styles = src.split("static styles", 1)[1]
    on_css = styles.split(".glyph.on {", 1)[1].split("}", 1)[0]
    off_css = styles.split(".glyph.off {", 1)[1].split("}", 1)[0]
    off_svg = styles.split(".glyph.off svg {", 1)[1].split("}", 1)[0]
    assert "color: var(--hold-on);" in on_css
    assert "color: var(--secondary-text-color);" in off_css and "opacity: 0.55;" in off_svg
    # Two looks only, blue and grey (owner): no gold dot, ever.
    assert 'class="hint"' not in src and ".hint" not in styles and "HAIR_GOLD" not in src


def test_the_chooser_opens_in_the_top_layer_and_stays_on_screen():
    # Only when a device could have more than one main receiver and HAIR
    # suggests none. Over the rows below, as ir-pill-picker.ts.
    src = (SRC / "ir-hold-toggle.ts").read_text(encoding="utf-8")
    render = src.split("private _renderChooser(", 1)[1].split("static styles", 1)[0]
    assert 'popover="manual"' in render
    updated = src.split("protected updated(): void {", 1)[1].split("\n    }\n", 1)[0]
    assert "menu.showPopover();" in updated
    styles = src.split("static styles", 1)[1]
    menu_css = styles.split(".menu {", 1)[1].split("}", 1)[0]
    for rule in ("position: fixed;", "inset: auto;", "margin: 0;", "overflow: visible;"):
        assert rule in menu_css, rule
    opener = src.split("private _openChooser(", 1)[1].split("\n    }\n", 1)[0]
    assert "Math.max(8, Math.min(box.left, window.innerWidth - 348))" in opener


NEW_KEYS = (
    "hold.title_off", "hold.title_on",
    "hold.choose_title", "hold.times_for", "hold.save_failed", "hold.title_taken",
    "hold.title_hint",
)
GONE_KEYS = (
    "hold.caret", "hold.caret_suggested", "hold.menu_title", "hold.explain",
    "hold.suggested", "hold.not_hold", "hold.word", "hold.pill_title",
    "hold.title_suggested", "hold.title_choose",
)


def test_twelve_locales_carry_the_glyph_words_with_their_placeholders():
    english = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
    files = sorted(LOCALES.glob("*.json"))
    assert len(files) == 12 and (LOCALES / "zh-Hant.json") in files
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in NEW_KEYS:
            assert data.get(key), (path.name, key)
            assert set(re.findall(r"\{\w+\}", data[key])) == set(
                re.findall(r"\{\w+\}", english[key])
            ), (path.name, key)
            assert "\u2014" not in data[key], (path.name, key)
        for key in GONE_KEYS:
            assert key not in data, (path.name, key)


def test_the_english_is_his_wording_in_title_case():
    en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
    assert en["hold.title_on"] == "Recognizing Holds: Click for Individual Presses"
    assert en["hold.title_off"] == "Individual Presses: Click to Recognize Holds"
    assert en["hold.title_taken"] == "Individual Presses: {main} Recognizes Holds"
    assert en["hold.title_hint"] == "No Hold Receiver: Some ESPHome Boards Can Add One"


def test_the_stopwatch_alone_says_the_state_no_hold_word_on_the_pill():
    chip = (SRC / "ir-listen-chip.ts").read_text(encoding="utf-8")
    assert "holdWord" not in chip and 't("hold.' not in chip
