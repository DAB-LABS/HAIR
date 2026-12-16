"""The shared Listen-on picker, and pairing's one road, in the panel.

- The picker is one shared element, ir-listen-on-picker, which the
  signal editor's Listen uses: a bright dot closed and dull dots open, a
  line per row, its menu in the top layer.
- A pill inside a dialog has no exit arrow.
- Pairing starts from the remote's Sniffer card, so it has
  no receiver to pick: one button, then one line, with no countdown.

The pure rules run under node with the repo's TypeScript (skipped
without the toolchain); the source pins run everywhere.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

COMPONENT = Path(__file__).parent.parent
FRONTEND = COMPONENT / "frontend"
SRC = FRONTEND / "src"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


DRIVER = r"""
import { listenOnSubKey, menuPlace } from "./listen-pick.js";

const vp = { width: 1000, height: 800 };
console.log(JSON.stringify({
    sub: [listenOnSubKey({ capture: true }), listenOnSubKey({ capture: false })],
    place: {
        below: menuPlace({ top: 100, bottom: 130, left: 50 }, 200, vp),
        above: menuPlace({ top: 700, bottom: 730, left: 50 }, 200, vp),
        no_room_either: menuPlace({ top: 100, bottom: 130, left: 50 }, 760, vp),
        right_edge: menuPlace({ top: 100, bottom: 130, left: 980 }, 200, vp),
    },
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("learnpick")
    subprocess.run(
        [
            str(TSC), "src/listen-pick.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler", "--resolveJsonModule", "--skipLibCheck",
            "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


class TestTheRows:
    def test_the_line_says_window_or_always(self, run):
        assert run["sub"] == ["listen.opens_window", "listen.always"]

    def test_the_menu_opens_below_or_above(self, run):
        assert run["place"] == {
            "below": {"top": 134, "left": 50},
            "above": {"top": 496, "left": 50},
            "no_room_either": {"top": 134, "left": 50},
            "right_edge": {"top": 134, "left": 732},
        }


class TestTheSharedPicker:
    def test_top_layer_and_a_pick_event(self):
        picker = _read("ir-listen-on-picker.ts")
        assert '@customElement("ir-listen-on-picker")' in picker
        assert 'popover="manual"' in picker
        assert "menu.showPopover();" in picker
        assert 'new CustomEvent("pick", { detail: { value: entityId }' in picker
        # Escape closes the menu, not the dialog around it.
        assert 'e.key === "Escape" && this._menu !== null' in picker
        assert "e.stopPropagation();" in picker

    def test_the_editor_uses_it(self):
        assert "<ir-listen-on-picker" in _read("ir-signal-editor.ts")
        # The editor's own menu is gone.
        editor = _read("ir-signal-editor.ts")
        for gone in ("_rxMenu", "_rxDot", ".rx-menu", ".rx-pick"):
            assert gone not in editor, gone


class TestNoExitInADialog:
    def test_the_pill_hides_its_arrow(self):
        chip = _read("ir-listen-chip.ts")
        assert '@property({ type: Boolean, attribute: "no-exit" }) public noExit = false;' in chip
        assert "${row.ha_device_id && !this.noExit" in chip

    def test_the_row_passes_it_on(self):
        row = _read("ir-listen-row.ts")
        assert "?no-exit=${this.noExit}" in row



class TestPairFromTheCard:
    def test_no_receiver_to_pick(self):
        learn = _read("ir-rolling-learn.ts")
        for gone in ("<ir-listen-on-picker", "<ir-listen-row", "_receiver", "LEARN_RECEIVER_KEY"):
            assert gone not in learn, gone
        assert "learnReceiver" not in _read("listen-pick.ts")

    def test_its_remote_goes_to_the_server(self):
        learn = _read("ir-rolling-learn.ts")
        assert "family: this.family ?? undefined," in learn
        assert "remote: this.remote ?? undefined," in learn
        assert 'key: "pair.press_any"' in learn

    def test_no_countdown(self):
        learn = _read("ir-rolling-learn.ts")
        assert "remaining_s)" not in learn
        assert 'class="left"' not in learn

    def test_running_out_says_so(self):
        # "No press heard", with the start icon again.
        en = json.loads(_read("locales/en.json"))
        assert en["pair.no_press"] == "No press heard"
        assert 'return { key: "pair.no_press" };' in _read("ir-rolling-learn.ts")

    def test_the_old_filler_line_is_not_there(self):
        assert "needs filling" not in _read("ir-rolling-learn.ts")
        en = json.loads(_read("locales/en.json"))
        assert not any("needs filling" in v for v in en.values() if isinstance(v, str))


class TestEscapeInADialog:
    """Escape on a pill's open menu closes the menu, not the dialog the
    pill sits in: the open menu takes the key's default."""

    def test_the_pill_menus_take_escape(self):
        assert "if (this._menu !== null) e.preventDefault();" in _read("ir-pill-picker.ts")
        assert "if (this._panel !== null) e.preventDefault();" in _read("ir-listen-tune.ts")
        assert "if (this._menu !== null) e.preventDefault();" in _read("ir-capture-switch-menu.ts")

    def test_the_listen_on_menu_takes_escape(self):
        picker = _read("ir-listen-on-picker.ts")
        block = picker[picker.index('if (e.key === "Escape" && this._menu !== null) {'):]
        assert "e.preventDefault();" in block[:400]


# The panel no longer reads a row's identity: the server sends the name
# with the row (``rf_row_name``, from the family's map), and the panel
# puts it in words. So the cases are the server's names for these
# identities, and the words are checked against the server's own.
CHANNEL_ROWS = [
    "RF:mc64:81C003-82:01",
    "RF:mc64:81C003-85:13",
    "RF:mc64:81C003-80:02",
    "RF:mc64:81C003-05:04",
    "RF:wistar:5A3C-00:81",
    "RF:wistar:5A3C-05:41",
    "RF:wistar:5A3C-FF:20",
    "RF:wistar:5A3C-02:5A",
    "RF:somfy_rts:0C0FFE:2",
    "RF:mc64:81C003:01",
    "NEC:0x04:0x08",
    None,
]

CHANNEL_DRIVER = r"""
import { readFileSync } from "node:fs";
import { namedRow, rowNameText } from "./rolling-channel.js";

const en = JSON.parse(readFileSync(__EN__, "utf-8"));
const t = (key, subs) => {
    let s = en[key] ?? key;
    for (const [k, v] of Object.entries(subs ?? {})) s = s.split(`{${k}}`).join(String(v));
    return s;
};
console.log(JSON.stringify(__ROWS__.map((name) => {
    const named = namedRow({ medium: "rf", rf_row_name: name });
    return named ? rowNameText(named, t) : null;
})));
"""


@pytest.fixture(scope="module")
def channels(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("channel")
    subprocess.run(
        [
            str(TSC), "src/rolling-channel.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler", "--skipLibCheck",
            "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    from custom_components.hair import rf_registry

    names = [rf_registry.row_name(fp) for fp in CHANNEL_ROWS]
    driver = CHANNEL_DRIVER.replace(
        "__EN__", json.dumps(str(SRC / "locales" / "en.json"))
    ).replace(
        "__ROWS__", json.dumps([n.to_dict() if n else None for n in names])
    )
    (out / "driver.mjs").write_text(driver, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


class TestChannelAndButton:
    def test_a_named_row_in_words(self, channels):
        assert channels == [
            "Channel 2 \u00b7 Button 1",
            "Channel 5 \u00b7 Button 13",
            "Channel 0 \u00b7 Button 2",
            "Channel 5 \u00b7 Button 4",
            "Channel 1 \u00b7 Up",
            "All channels \u00b7 Stop",
            "Down",
            "Channel 3 \u00b7 Button 5A",
            None,
            None,
            None,
            None,
        ]

    def test_the_panels_words_are_the_servers(self, channels):
        from custom_components.hair import rf_registry

        names = [rf_registry.row_name(fp) for fp in CHANNEL_ROWS]
        assert channels == [n.text if n else None for n in names]

    def test_the_panel_knows_no_family(self):
        source = _read("rolling-channel.ts")
        for family in ("mc64", "wistar", "keeloq", "somfy", "secplus"):
            assert family not in source.lower(), family
