"""The sync line on the Sniffer card.

- The word is SYNC wherever a user sees pairing a rolling remote: "Not
  synced yet." / "Synced today" / "Synced for N days" / "Sync again",
  and "Unsync" on the forget side, which confirms in place.
- The sync line: icons only on the right; hovering one swaps the left
  text ("Sync again" in blue, "Unsync" in ember); the dots start empty,
  one per press the Learn wants, one filled per press heard.
- A row that arrives with a real name (an MC64 row: its channel and
  button) gets two lines, like a Device command row: the name, quiet
  hits, age and band, the chip and the actions on line 1; the diamonds
  alone, display only, on line 2. The name renames in place.
- IR rows and fixed-code radio rows are as on main, frequency column
  included. The header keeps its band, with the small clock after it.

The pure rules run under node (skipped without the toolchain); the
strings and source pins run everywhere.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

COMPONENT = Path(__file__).parent.parent
FRONTEND = COMPONENT / "frontend"
SRC = FRONTEND / "src"
LOCALES = SRC / "locales"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def _en() -> dict:
    return json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))


DRIVER = r"""
import { syncDots, namedRow } from "./rolling-channel.js";

console.log(JSON.stringify({
    dots: [
        syncDots({ state: "waiting", wants: 1, heard: 0 }),
        syncDots({ state: "waiting", wants: 2, heard: 0 }),
        syncDots({ state: "one_press", wants: 2, heard: 1 }),
        syncDots({ state: "paired", wants: 1, heard: 1 }),
        syncDots({ state: "waiting" }),
        syncDots(null),
    ],
    named: [
        // The name comes with the row from the server (rf_row_name, read
        // from the family's map); the panel reads no identity.
        namedRow({ medium: "rf", rf_row_name: {
            channel: { key: "channel", value: "6" },
            button: { key: "button", value: "4" },
            text: "Channel 6 \u00b7 Button 4",
        } }),
        namedRow({ medium: "rf", rf_row_name: null }),
        namedRow({ medium: "rf", decoded_fingerprint: "RF:mc64:81C003-86:04" }),
        namedRow({ medium: "ir", rf_row_name: {
            channel: null, button: { key: "up" }, text: "Up",
        } }),
        namedRow({ medium: "rf" }),
    ],
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("syncline")
    subprocess.run(
        [
            str(TSC), "src/rolling-channel.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler", "--skipLibCheck",
            "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60, env={**os.environ},
    )
    return json.loads(result.stdout)


class TestTheDots:
    def test_one_per_press_it_wants_one_filled_per_press_heard(self, run):
        assert run["dots"] == [
            {"wants": 1, "filled": 0},
            {"wants": 2, "filled": 0},
            {"wants": 2, "filled": 1},
            {"wants": 1, "filled": 1},
            {"wants": 2, "filled": 0},
            {"wants": 2, "filled": 0},
        ]


class TestWhichRowsGetTwoLines:
    def test_only_a_row_that_arrives_with_a_name(self, run):
        assert run["named"] == [
            {
                "channel": {"key": "channel", "value": "6"},
                "button": {"key": "button", "value": "4"},
                "text": "Channel 6 \u00b7 Button 4",
            },
            None, None, None, None,
        ]


class TestTheWords:
    def test_sync_in_english(self):
        en = _en()
        assert en["pair.hint"] == "Not synced yet."
        assert en["pair.age_today"] == "Synced today"
        assert en["pair.age_days.other"] == "Synced for {count} days"
        assert en["pair.pair_again"] == "Sync again"
        assert en["pair.forget"] == "Unsync"
        assert en["pair.paired_glyph"] == "Synced"
        assert en["pair.keep"] == "Keep"
        assert en["pair.channel_button"] == "Channel {channel} · Button {button}"

    def test_no_user_facing_pairing_word_left(self):
        for key, value in _en().items():
            if key.startswith("pair."):
                assert "pair" not in value.lower(), key

    def test_the_confirm_says_what_unsync_does(self):
        # Forget clears the stored counters; the buttons keep working,
        # and only the in-memory replay check is left, which a restart
        # empties. Not "where a press came from".
        sentence = _en()["pair.unsync_confirm"]
        assert sentence.startswith("Unsync this remote?")
        assert "keep working" in sentence and "restart" in sentence
        assert "came from" not in sentence

    @pytest.mark.parametrize("path", sorted(LOCALES.glob("*.json")), ids=lambda p: p.stem)
    def test_every_locale_has_the_new_keys(self, path):
        strings = json.loads(path.read_text(encoding="utf-8"))
        for key in ("pair.unsync_confirm", "pair.keep"):
            assert key in strings, f"{path.name} lacks {key}"
            assert "—" not in strings[key]
        assert "{family}" not in strings["pair.hint"]

    def test_candy_says_synced(self):
        candy = _read("candy-text.ts")
        assert '"synced, in step"' in candy
        assert '"synced, new channel (not fired)"' in candy
        assert '"paired,' not in candy


class TestTheLine:
    def test_icons_only_with_the_left_text_swapped_on_hover(self):
        learn = _read("ir-rolling-learn.ts")
        assert '(this._hover = "again")' in learn
        assert '(this._hover = "unsync")' in learn
        assert 'class="words again"' in learn and 'class="words unsync"' in learn
        assert 't("pair.pair_again")' in learn and 't("pair.forget")' in learn

    def test_unsync_confirms_in_place(self):
        learn = _read("ir-rolling-learn.ts")
        assert 't("pair.unsync_confirm")' in learn
        assert 't("pair.keep")' in learn
        assert '"unsync-confirmed"' in learn

    def test_unsync_in_the_settings_dialog_asks_too(self):
        dialog = _read("ir-trigger-remote-settings-dialog.ts")
        assert "@click=${() => (this._confirming = key)}" in dialog
        assert 't("pair.unsync_confirm")' in dialog and 't("pair.keep")' in dialog
        assert "@click=${() => (this._confirming = null)}" in dialog
        # Only the confirm's own Unsync button forgets.
        assert dialog.count("this._forget(info)") == 1

    def test_dots_from_the_status(self):
        learn = _read("ir-rolling-learn.ts")
        assert "syncDots(" in learn
        assert 'class="bar"' not in learn

    def test_the_card_hands_the_line_its_state(self):
        monitor = _read("ir-signal-monitor.ts")
        line = monitor.split("private _renderPairing(", 1)[1].split("\n    }\n", 1)[0]
        assert ".synced=${!!pairing}" in line
        assert "@unsync-confirmed=" in line


class TestTheRows:
    def test_a_named_row_has_two_lines(self):
        monitor = _read("ir-signal-monitor.ts")
        assert "namedRow(sig)" in monitor
        assert 'class="signal-row named' in monitor
        assert 'class="named-top"' in monitor and 'class="named-diamonds"' in monitor
        assert 'class="named-meta' in monitor

    def test_its_name_renames_in_place(self):
        alias = _read("ir-signal-alias.ts")
        assert "defaultName" in alias
        assert 'class="editable-name ' in alias

    def test_ir_and_fixed_rows_show_their_frequency_as_on_main(self):
        monitor = _read("ir-signal-monitor.ts")
        flat = " ".join(monitor.split())
        assert (
            '>${signalCarrier(sig) || (sig.medium === "rf" ? t("listen.band_unknown") : "")}</span'
        ) in flat
        assert "rowShowsCarrier" not in monitor

    def test_the_header_clock_after_the_band(self):
        monitor = _read("ir-signal-monitor.ts")
        stats = monitor.split('<span class="device-stats', 1)[1]
        stats = stats.split("${d.device_address", 1)[0]
        band = stats.index('class="stat band"')
        assert stats.index('class="paired-glyph"', band) > band


class TestTheChipIsPartOfTheName:
    """On a two-line row the protocol chip goes on the left of line 1,
    after the quiet hits, age and band: it is part of the name, not of
    the buttons. The actions stay on the right."""

    def _named(self):
        monitor = _read("ir-signal-monitor.ts")
        return monitor.split("private _renderNamedRow(", 1)[1].split("\n    }\n", 1)[0]

    def test_after_the_meta_before_the_actions(self):
        row = self._named()
        meta = row.index('class="named-meta')
        chip = row.index("<ir-protocol-chip")
        end = row.index('class="named-end"')
        assert meta < chip < end

    def test_not_among_the_actions(self):
        end = self._named().split('class="named-end"', 1)[1]
        assert "<ir-protocol-chip" not in end
