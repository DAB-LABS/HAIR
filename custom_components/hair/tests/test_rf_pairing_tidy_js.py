"""The pairing line on the Sniffer card.

- The glyph is a clock: prominent on the left of the pairing line, small
  and muted after the name on the cards. Pair again is a clock with a
  plus, Forget a clock with an x, both on the right, sized like the
  row's icons.
- "Synced today" or "Synced for N days", the date in
  the tooltip. The sync line itself, the two-line MC64 row and the rows'
  frequency are pinned in test_rf_sync_line_js.py.
- A card whose rows differ says "Mixed bands".

The pure rules run under node with the repo's TypeScript (skipped
without the toolchain); the source pins run everywhere.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

COMPONENT = Path(__file__).parent.parent
FRONTEND = COMPONENT / "frontend"
SRC = FRONTEND / "src"
LOCALES = SRC / "locales"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

MDI_CLOCK = (
    "M12,20A8,8 0 0,0 20,12A8,8 0 0,0 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20M12,2A10,10 0 0,1 "
    "22,12A10,10 0 0,1 12,22C6.47,22 2,17.5 2,12A10,10 0 0,1 12,2M12.5,7V12.25L17,14.92L16.25,"
    "16.15L11,13V7H12.5Z"
)


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


DRIVER = r"""
import { pairedAge } from "./rolling-channel.js";

const at = (s) => new Date(s);
console.log(JSON.stringify({
    age: [
        pairedAge("2026-12-10T08:00:00", at("2026-12-10T23:00:00")),
        pairedAge("2026-12-09T23:30:00", at("2026-12-10T00:10:00")),
        pairedAge("2026-10-26T12:00:00", at("2026-12-10T12:00:00")),
        pairedAge("2026-12-11T12:00:00", at("2026-12-10T12:00:00")),
        pairedAge("not a date", at("2026-12-10T12:00:00")),
    ],
}));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("pairtidy")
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
        check=True, capture_output=True, text=True, timeout=60,
        env={**os.environ, "TZ": "America/Los_Angeles"},
    )
    return json.loads(result.stdout)


class TestTheAge:
    def test_today_then_days(self, run):
        assert run["age"] == [
            {"key": "pair.age_today"},
            {"key": "pair.age_days", "count": 1},
            {"key": "pair.age_days", "count": 45},
            {"key": "pair.age_today"},
            {"key": "pair.age_today"},
        ]


class TestTheStrings:
    KEYS = (
        "pair.age_today", "pair.no_press",
        "pair.age_days.one", "pair.age_days.other", "sniffer.mixed_bands",
    )

    @pytest.mark.parametrize("path", sorted(LOCALES.glob("*.json")), ids=lambda p: p.stem)
    def test_every_locale_has_them(self, path):
        strings = json.loads(path.read_text(encoding="utf-8"))
        en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        for key in self.KEYS:
            assert key in strings, f"{path.name} lacks {key}"
            for value in ("{count}", "{channel}", "{button}"):
                assert (value in en[key]) == (value in strings[key]), (path.name, key)
            assert "\u2014" not in strings[key]

    @pytest.mark.parametrize("name", ["pl.json", "ru.json"])
    def test_few_and_many_where_the_language_has_them(self, name):
        strings = json.loads((LOCALES / name).read_text(encoding="utf-8"))
        assert "pair.age_days.few" in strings and "pair.age_days.many" in strings

    def test_the_english(self):
        en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert en["pair.age_today"] == "Synced today"
        assert en["pair.age_days.one"] == "Synced for {count} day"
        assert en["pair.age_days.other"] == "Synced for {count} days"
        assert en["pair.no_press"] == "No press heard"
        assert en["sniffer.mixed_bands"] == "Mixed bands"


class TestTheGlyphs:
    def test_a_clock_a_clock_plus_and_a_clock_x(self):
        icons = _read("ir-icons.ts")
        assert "MDI clock-outline" in icons and MDI_CLOCK in icons
        assert "MDI clock-plus-outline" in icons and "export const ICON_PAIR_AGAIN" in icons
        assert "MDI clock-remove-outline" in icons and "export const ICON_FORGET_PAIRING" in icons
        assert "handshake" not in icons

    def test_the_card_glyph_is_small_and_muted(self):
        for name in ("ir-signal-monitor.ts", "ir-device-list.ts"):
            source = _read(name)
            block = source.split(".paired-glyph {", 1)[1].split("}", 1)[0]
            assert "var(--secondary-text-color)" in block, name
            sized = source.split(".paired-glyph ha-svg-icon {", 1)[1].split("}", 1)[0]
            assert "14px" in sized, name


class TestWhilePairing:
    def test_no_number_counts_down(self):
        learn = _read("ir-rolling-learn.ts")
        assert "remaining_s)" not in learn


class TestTheSummary:
    def test_a_card_whose_rows_differ_says_mixed(self):
        from custom_components.hair.const import MEDIUM_RF
        from custom_components.hair.websocket_api import _unknown_device_medium

        def card(*hz):
            return SimpleNamespace(medium=MEDIUM_RF, signals=[
                SimpleNamespace(rf_frequency_hz=h, last_seen=f"2026-12-10T0{i}:00")
                for i, h in enumerate(hz)
            ])

        assert _unknown_device_medium(card(433_920_000, 433_950_000))["rf_mixed"] is False
        assert _unknown_device_medium(card(433_920_000, 315_000_000))["rf_mixed"] is True
        assert _unknown_device_medium(card(None))["rf_mixed"] is False
