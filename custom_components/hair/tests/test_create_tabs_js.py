"""Which source tabs the two create dialogs show.

``create-tabs.ts`` decides it: Manual and Closet always; Sniffer,
Clipper, Plucker, Remotes (create Device) and Device (create Remote)
only while their source holds something; nothing but Manual and Closet
until the sources are counted; and a dialog asked to stand on a hidden
tab stands on Manual. The rules are transpiled with the repo's
TypeScript and run under node (skipped without the toolchain); the
source pins on the two dialogs run everywhere.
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
import * as tabs from "./create-tabs.js";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const calls = JSON.parse(input);
console.log(JSON.stringify(calls.map(([name, args]) => tabs[name](...args))));
"""

DEVICE_ORDER = ["manual", "closet", "sniffer", "clipper", "plucker", "remotes"]
REMOTE_ORDER = ["manual", "closet", "device", "sniffer", "clipper", "plucker"]


@pytest.fixture(scope="module")
def call(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("createtabsjs")
    subprocess.run(
        [
            str(TSC), "src/create-tabs.ts",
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


class TestShownTabs:
    def test_a_fresh_install_shows_manual_and_closet(self, call):
        empty = {"sniffer": 0, "clipper": 0, "plucker": 0, "remotes": 0}
        assert call("shownTabs", DEVICE_ORDER, empty) == ["manual", "closet"]
        empty = {"device": 0, "sniffer": 0, "clipper": 0, "plucker": 0}
        assert call("shownTabs", REMOTE_ORDER, empty) == ["manual", "closet"]

    def test_not_counted_yet(self, call):
        assert call("shownTabs", DEVICE_ORDER, None) == ["manual", "closet"]

    def test_a_source_with_something_shows(self, call):
        counts = {"sniffer": 1, "clipper": 0, "plucker": 0, "remotes": 0}
        assert call("shownTabs", DEVICE_ORDER, counts) == ["manual", "closet", "sniffer"]

    def test_everything_shows_in_order(self, call):
        counts = {"sniffer": 2, "clipper": 1, "plucker": 3, "remotes": 1}
        assert call("shownTabs", DEVICE_ORDER, counts) == DEVICE_ORDER
        counts = {"device": 4, "sniffer": 0, "clipper": 0, "plucker": 1}
        assert call("shownTabs", REMOTE_ORDER, counts) == [
            "manual", "closet", "device", "plucker",
        ]

    def test_a_missing_count_reads_as_empty(self, call):
        assert call("shownTabs", DEVICE_ORDER, {}) == ["manual", "closet"]


class TestTabToOpen:
    def test_a_shown_tab_opens(self, call):
        assert call("tabToOpen", "sniffer", ["manual", "closet", "sniffer"]) == "sniffer"

    def test_a_hidden_tab_opens_manual(self, call):
        assert call("tabToOpen", "plucker", ["manual", "closet"]) == "manual"


def _flat(name: str) -> str:
    return " ".join((SRC / name).read_text(encoding="utf-8").split())


@pytest.mark.parametrize(
    ("name", "order", "counted"),
    [
        (
            "ir-add-controlled-device-dialog.ts",
            '["manual", "closet", "sniffer", "clipper", "plucker", "remotes"]',
            "remotes: this.triggerRemotes.length,",
        ),
        (
            "ir-add-trigger-remote-dialog.ts",
            '["manual", "closet", "device", "sniffer", "clipper", "plucker"]',
            "device: this._deviceCount,",
        ),
    ],
)
class TestTheDialogs:
    def test_the_row_draws_the_shown_tabs(self, name, order, counted):
        source = _flat(name)
        assert 'import { shownTabs, tabToOpen } from "./create-tabs.js";' in source
        assert f"return shownTabs<Tab>( {order}," in source
        assert counted in source
        drawn = "${this._shownTabs().map((tab) => this._renderTab(tab, this._tabLabel(tab)), )}"
        assert drawn in source

    def test_the_row_waits_for_the_counts(self, name, order, counted):
        source = _flat(name)
        assert 'style=${this._counted ? "" : "visibility:hidden"}' in source
        assert "const open = tabToOpen(this._activeTab, this._shownTabs());" in source
        # Counted once, and not in drop mode, which has no tab row.
        assert "if (this.api && !this._countAsked && !this._dropMode) {" in source

    def test_the_sources_are_read_at_once(self, name, order, counted):
        source = _flat(name)
        assert "kinds.map((kind) => this._fetchRows(kind))" in source
        assert "Promise.all(" in source

    def test_no_tab_is_written_out_by_hand(self, name, order, counted):
        source = _flat(name)
        for tab in ("manual", "closet", "sniffer", "clipper", "plucker", "remotes", "device"):
            assert f'this._renderTab("{tab}"' not in source


def test_the_main_navigation_keeps_every_tab():
    """The panel's own tab row is not the dialogs': all six main tabs
    render with no condition."""
    panel = (SRC / "ha-panel-ir-devices.ts").read_text(encoding="utf-8")
    for tab in ("devices", "sniffer", "clips", "plucker", "wigs", "mirror"):
        assert f'@click=${{() => this._switchTab("{tab}")}}' in panel
