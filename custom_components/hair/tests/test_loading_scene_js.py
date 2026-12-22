"""The Closet's loading scene.

``loading-scene.ts`` holds the scene's layout and timing; this transpiles
it and runs it under node, like ``test_candy_surface_js.py``. The element
itself (``ir-loading-scene.ts``) needs a DOM, so it is checked at the
source and in the built bundle.

The node-driven tests are SKIPPED when the frontend toolchain is not
installed (CI runs pytest without node_modules). The rest run everywhere.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).parent.parent / "frontend"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
SRC = FRONTEND / "src"
ART = FRONTEND / "loading"
DIST = FRONTEND / "dist" / "ha-panel-ir-devices.js"

TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

DRIVER = """
import {
    SCENE_W, SCENE_H, SCENE_MAX_WIDTH_PX, LOADING_SCENE_DELAY_MS,
    LOADING_SCENE_FADE_MS, LOADING_SCENE_MIN_SHOW_MS, sceneHoldMs,
    LOADING_SCENE_ASSETS, SCENE_LAYERS, SCENE_WINDOW,
    STRIPE_RED, STRIPE_CREAM, WINDOW_NAVY, LOADING_SCENE_ART_VERSION,
    layerUrl, boxStyle, sceneView,
} from "./loading-scene.js";
import { refreshOutcome } from "./closet-refresh.js";

// Two overlapping refreshes: a return's quiet one (1), then a change's full
// one (2), its scene's art up at t=1000.
const QUIET = 1, FULL = 2;
const reply = (seq, now, loading = true) =>
    refreshOutcome({ seq, latest: FULL, loading, shownAt: 1000, now });

const view = (delayPassed, loaded, failed = false) =>
    sceneView({ delayPassed, loaded, total: SCENE_LAYERS.length, failed });

console.log(JSON.stringify({
    w: SCENE_W, h: SCENE_H, max: SCENE_MAX_WIDTH_PX,
    delay: LOADING_SCENE_DELAY_MS, fade: LOADING_SCENE_FADE_MS,
    assets: LOADING_SCENE_ASSETS,
    layers: SCENE_LAYERS,
    window: SCENE_WINDOW,
    colors: [STRIPE_RED, STRIPE_CREAM, WINDOW_NAVY],
    urls: SCENE_LAYERS.map(layerUrl),
    whole: boxStyle({ x: 0, y: 0, w: SCENE_W, h: SCENE_H }),
    windowStyle: boxStyle(SCENE_WINDOW),
    artVersion: LOADING_SCENE_ART_VERSION,
    minShow: LOADING_SCENE_MIN_SHOW_MS,
    refresh: {
        // Old over new: the full reply lands, then the older quiet one.
        newFirst: reply(FULL, 1100),
        oldLast: reply(QUIET, 1900, false),
        // Scene cut short: the quiet reply lands while the full one runs.
        quietWhileFull: reply(QUIET, 1100),
        fullAfterThat: reply(FULL, 1150),
        // A lone quiet refresh (a return, nothing else running).
        loneQuiet: refreshOutcome({ seq: 3, latest: 3, loading: false, shownAt: null, now: 50 }),
        // A full load whose art never showed.
        fullNoArt: refreshOutcome({ seq: 4, latest: 4, loading: true, shownAt: null, now: 50 }),
    },
    hold: {
        neverShown: sceneHoldMs(null, 5000),
        endedRightAfter: sceneHoldMs(1000, 1050),
        endedAtOnce: sceneHoldMs(1000, 1000),
        endedLate: sceneHoldMs(1000, 1400),
        endedLater: sceneHoldMs(1000, 3000),
    },
    views: {
        early: view(false, 0),
        earlyAllIn: view(false, 6),
        late: view(true, 0),
        lateFiveIn: view(true, 5),
        ready: view(true, 6),
        failedEarly: view(false, 2, true),
        failedAfterAll: view(true, 6, true),
        noLayers: sceneView({ delayPassed: true, loaded: 0, total: 0, failed: false }),
    },
}));
"""


@pytest.fixture(scope="module")
def scene(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("loadingscenejs")
    subprocess.run(
        [
            str(TSC), "src/loading-scene.ts", "src/closet-refresh.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


class TestLayout:
    def test_the_canvas_and_the_size_on_screen(self, scene):
        assert (scene["w"], scene["h"]) == (484, 544)
        # Drawn no wider than the art, so it is never scaled up.
        assert scene["max"] == 200
        assert scene["max"] <= scene["w"]

    def test_quick_loads_skip_it(self, scene):
        assert scene["delay"] == 250
        assert scene["fade"] == 150

    def test_every_layer_is_on_the_canvas(self, scene):
        for layer in scene["layers"]:
            assert layer["x"] >= 0 and layer["y"] >= 0
            assert layer["x"] + layer["w"] <= scene["w"]
            assert layer["y"] + layer["h"] <= scene["h"]

    def test_back_to_front_with_the_sign_last(self, scene):
        names = [layer["name"] for layer in scene["layers"]]
        assert names == ["heat", "puff_l1", "puff_l2", "puff_r", "scene", "sign"]
        assert scene["layers"][-1]["motion"] == ""

    def test_the_stripes_run_in_the_signs_window(self, scene):
        sign = scene["layers"][-1]
        win = scene["window"]
        assert (win["x"], win["y"]) == (sign["x"] + 57, sign["y"] + 48)
        assert (win["w"], win["h"], win["r"]) == (366, 21, 11)

    def test_red_and_cream_on_navy(self, scene):
        assert scene["colors"] == ["#c8202f", "#f6ead0", "#16263e"]

    def test_served_from_the_panel_assets(self, scene):
        assert scene["assets"] == "/hair_panel/assets/loading"
        assert scene["urls"][0] == "/hair_panel/assets/loading/heat.webp?v=1"
        for url in scene["urls"]:
            name = url.rsplit("/", 1)[1].split("?", 1)[0]
            assert (ART / name).is_file()

    def test_the_address_carries_the_art_version(self, scene):
        # The assets path is cached for a long time under fixed names.
        assert all(
            url.endswith(f"?v={scene['artVersion']}") for url in scene["urls"]
        )

    def test_nothing_shows_before_the_delay(self, scene):
        assert scene["views"]["early"] == "wait"
        assert scene["views"]["earlyAllIn"] == "wait"

    def test_the_art_shows_only_once_every_layer_is_in(self, scene):
        assert scene["views"]["ready"] == "art"
        # One layer still coming (say the wig itself): the words, never a
        # scene with steam and no wig.
        assert scene["views"]["lateFiveIn"] == "label"
        assert scene["views"]["late"] == "label"
        assert scene["views"]["noLayers"] == "label"

    def test_a_failed_layer_gives_the_plain_words_for_good(self, scene):
        assert scene["views"]["failedEarly"] == "plain"
        assert scene["views"]["failedAfterAll"] == "plain"

    def test_the_art_stays_a_minimum_once_shown(self, scene):
        assert scene["minShow"] == 400
        hold = scene["hold"]
        assert hold["endedRightAfter"] == 350
        assert hold["endedAtOnce"] == 400
        assert hold["endedLate"] == 0
        assert hold["endedLater"] == 0

    def test_a_load_whose_art_never_showed_is_never_held(self, scene):
        assert scene["hold"]["neverShown"] == 0

    def test_an_older_reply_never_overwrites_a_newer_list(self, scene):
        r = scene["refresh"]
        assert r["newFirst"]["apply"] is True
        # The older quiet reply, landing last: no list, no held copy, no
        # loading change.
        assert r["oldLast"] == {"apply": False, "endLoading": False, "holdMs": 0}

    def test_an_older_quiet_reply_never_cuts_the_scene_short(self, scene):
        r = scene["refresh"]
        assert r["quietWhileFull"] == {
            "apply": False, "endLoading": False, "holdMs": 0,
        }
        # The full one, landing 150 ms after the art: applied, and the
        # scene kept for the rest of its 400 ms.
        assert r["fullAfterThat"] == {
            "apply": True, "endLoading": True, "holdMs": 250,
        }

    def test_a_lone_quiet_refresh_and_a_quick_full_load_hold_nothing(self, scene):
        r = scene["refresh"]
        assert r["loneQuiet"] == {"apply": True, "endLoading": True, "holdMs": 0}
        assert r["fullNoArt"] == {"apply": True, "endLoading": True, "holdMs": 0}

    def test_boxes_scale_with_the_scene(self, scene):
        assert scene["whole"] == "left:0%;top:0%;width:100%;height:100%"
        assert scene["windowStyle"].startswith("left:12.1901%;top:89.3382%")


# --- source level, runs everywhere ------------------------------------------


def _element() -> str:
    return (SRC / "ir-loading-scene.ts").read_text(encoding="utf-8")


class TestArt:
    def test_six_webp_files_and_nothing_else(self):
        names = sorted(p.name for p in ART.iterdir())
        assert names == [
            "heat.webp", "puff_l1.webp", "puff_l2.webp",
            "puff_r.webp", "scene.webp", "sign.webp",
        ]

    def test_small(self):
        total = sum(p.stat().st_size for p in ART.iterdir())
        assert total < 80 * 1024

    def test_the_files_are_webp(self):
        for path in ART.iterdir():
            head = path.read_bytes()[:12]
            assert head[:4] == b"RIFF" and head[8:12] == b"WEBP", path.name


class TestElement:
    def test_it_registers_through_the_guard(self):
        text = _element()
        assert '@customElement("ir-loading-scene")' in text
        assert re.search(
            r"import\s*\{[^}]*\bcustomElement\b[^}]*\}\s*from\s*\"\./decorators\.js\"",
            text,
        )

    def test_it_is_in_the_built_bundle(self):
        bundle = DIST.read_text(encoding="utf-8")
        assert '"ir-loading-scene"' in bundle
        assert "/hair_panel/assets/loading" in bundle

    def test_the_art_is_hidden_from_screen_readers(self):
        text = _element()
        assert 'aria-hidden="true"' in text
        assert 'alt=""' in text
        # The words stay, as visually hidden text.
        assert 'class=${words ? "words" : "sr-only"} role="status"' in text

    def test_reduced_motion_stops_the_animation(self):
        text = _element()
        block = text.split("@media (prefers-reduced-motion: reduce)", 1)[1]
        assert "animation: none !important" in block
        assert "transition: none" in block
        # As specific as the rules that hide the puffs and heat between
        # breaths, so the still scene shows them.
        assert ".stage img," in block
        assert "opacity: 1" in block

    def test_every_layer_reports_in(self):
        text = _element()
        assert "@load=${this._onLoad}" in text
        assert "@error=${this._onError}" in text
        assert "total: SCENE_LAYERS.length" in text

    def test_a_failed_image_keeps_the_box_and_shows_the_words(self):
        text = _element()
        # The box stays (so the page does not jump); the stage goes.
        assert '<div class="box ${view}">' in text
        assert 'view === "plain"\n                    ? nothing' in text
        assert 'const words = view === "label" || view === "plain";' in text

    def test_the_box_is_held_while_the_art_waits(self):
        text = _element()
        assert "aspect-ratio: ${SCENE_W} / ${SCENE_H}" in text
        assert "width: min(100%, ${SCENE_MAX_WIDTH_PX}px)" in text
        assert "LOADING_SCENE_DELAY_MS" in text
        assert "window.clearTimeout(this._timer)" in text


def _closet() -> str:
    return (SRC / "ir-wigs.ts").read_text(encoding="utf-8")


def _method(text: str, head: str) -> str:
    """The body of the method whose line starts with ``head``, up to the
    next method at the same indent."""
    body = text.split(head, 1)[1]
    return re.split(r"\n    (?:private |public )?(?:async )?[_a-zA-Z]+\(", body, maxsplit=1)[0]


class TestCloset:
    def test_the_closet_shows_it_while_loading(self):
        text = _closet()
        assert 'import "./ir-loading-scene.js";' in text
        branch = text.split("if (this._loading || this._sceneHold) {", 1)[1].split(
            "</ir-loading-scene>", 1
        )[0]
        assert branch.lstrip().startswith("return html`<ir-loading-scene")
        assert '.label=${t("common.loading_plain")}' in branch
        assert "@scene-shown=${this._onSceneShown}" in branch
        assert 'class="loading"' not in text


class TestReturningToTheCloset:
    def test_the_last_list_is_held_for_the_page(self):
        text = _closet()
        # Module level, outside the class: it outlives the element.
        held = text.index("let _heldList: WigsList | null = null;")
        assert held < text.index("export class IrWigs")

    def test_a_return_shows_the_held_list_and_refreshes_quietly(self):
        body = _method(_closet(), "    connectedCallback(): void {")
        assert "if (_heldList) {" in body
        assert "this._applyList(_heldList);" in body
        assert "this._loading = false;" in body
        assert "void this._refresh(true);" in body
        # No held list (the first open): the normal loading state.
        assert body.count("void this._refresh();") == 1

    def test_only_the_newest_successful_refresh_replaces_it(self):
        body = _method(_closet(), "    private async _refresh(quiet = false)")
        assert "const seq = ++this._refreshSeq;" in body
        assert "latest: this._refreshSeq," in body
        # Nothing is touched before the newest-reply check.
        check = body.index("if (!outcome.apply) return;")
        assert body.index("_heldList = list;") > check
        assert body.index("this._error = t(\"wigs.load_failed\"") > check
        ok, failed = body.split("} else {", 1)
        assert "_heldList = list;" in ok
        # A failed refresh keeps what is on screen and says so above it.
        assert "_heldList" not in failed

    def test_a_quiet_refresh_never_switches_the_scene_off_at_its_start(self):
        body = _method(_closet(), "    private async _refresh(quiet = false)")
        start = body.split("try {", 1)[0]
        assert "this._loading = !quiet" not in body
        assert "this._loading = true;" in start.split("if (!quiet) {", 1)[1]

    def test_the_hold_comes_from_the_outcome(self):
        body = _method(_closet(), "    private async _refresh(quiet = false)")
        assert "loading: this._loading," in body
        assert "if (outcome.holdMs > 0) {" in body
        assert "if (outcome.endLoading) this._loading = false;" in body

    def test_the_hold_timer_is_cleared_when_the_closet_goes(self):
        body = _method(_closet(), "    disconnectedCallback(): void {")
        assert "window.clearTimeout(this._sceneHoldTimer)" in body

    def test_the_scene_says_when_its_art_is_up(self):
        text = _element()
        assert 'this.dispatchEvent(new CustomEvent("scene-shown"))' in text
        assert 'if (this._view === "art" && !this._announced)' in text
