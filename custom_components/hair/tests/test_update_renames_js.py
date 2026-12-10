"""Which renames Update Closet Wig offers and sends (GH #375).

``update-renames.ts`` is a plain module; this transpiles it with the
repo's own TypeScript and runs it under node, the way
``test_rf_frontend_js.py`` does. Skipped when the frontend toolchain is
not installed (CI runs pytest without node_modules); the source pins at
the bottom run everywhere.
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


def _row(command_id, alias, wig_alias, *, renamed, section=None, digest=None):
    return {
        "command_id": command_id,
        "alias": alias,
        "wig_alias": wig_alias,
        "digest": digest or f"d-{command_id}",
        "matched": wig_alias is not None,
        "renamed": renamed,
        "section": section,
    }


ROWS = [
    _row("c1", "On", "Signal 1", renamed=True),
    _row("c2", "Off", "Signal 2", renamed=True),
    _row("c3", "Signal 3", "Signal 3", renamed=False),
    _row("c4", "Dim", None, renamed=False),
    # A lattice checklist sample is not a button: never offered.
    _row("", "Cool 24", "Cool 24 old", renamed=True, section="main"),
    # Two buttons on one code with different names in the wig: each
    # rename carries its own pair, so neither moves the other.
    _row("c5", "Mute A", "Mute", renamed=True, digest="d-same"),
    _row("c6", "Mute B", "Mute 2", renamed=True, digest="d-same"),
]

DRIVER = """
import { renameCandidates, renameKey, renameProposals } from "./update-renames.js";
const rows = __ROWS__;
const update = { variant: "update", rows };
const out = {
    offered: renameCandidates(update).map(renameKey),
    succession: renameCandidates({ variant: "succession", rows }).map(renameKey),
    create: renameCandidates({ variant: "create", rows }).map(renameKey),
    no_rows: renameCandidates({ variant: "update" }).map(renameKey),
    all_ticked: renameProposals(renameCandidates(update), new Set()),
    one_unticked: renameProposals(renameCandidates(update), new Set(["cmd:c2"])),
};
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("updaterenamesjs")
    subprocess.run(
        [
            str(TSC),
            "src/update-renames.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(
        DRIVER.replace("__ROWS__", json.dumps(ROWS)), encoding="utf-8"
    )
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


class TestWhatIsOffered:
    def test_renamed_buttons_only(self, run):
        assert run["offered"] == ["cmd:c1", "cmd:c2", "cmd:c5", "cmd:c6"]

    def test_nothing_on_a_diverged_or_new_wig(self, run):
        """A successor or a new wig is written from the device's own
        names, so there is nothing to propose onto."""
        assert run["succession"] == []
        assert run["create"] == []
        assert run["no_rows"] == []


class TestWhatIsSent:
    def test_ticked_by_default(self, run):
        assert run["all_ticked"] == [
            {"digest": "d-c1", "alias_at_claim": "Signal 1", "alias": "On"},
            {"digest": "d-c2", "alias_at_claim": "Signal 2", "alias": "Off"},
            {"digest": "d-same", "alias_at_claim": "Mute", "alias": "Mute A"},
            {"digest": "d-same", "alias_at_claim": "Mute 2", "alias": "Mute B"},
        ]

    def test_an_unticked_rename_is_not_sent(self, run):
        assert [r["alias"] for r in run["one_unticked"]] == ["On", "Mute A", "Mute B"]


# --- Source pins: run everywhere, toolchain or not. ---


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_the_update_dialog_sends_the_renames_as_an_empty_attestation():
    src = _src("ir-save-update-dialog.ts")
    assert "renameProposals(" in src
    assert "attest: { claims: [], renames }" in src


def test_the_update_dialog_words_the_refusal_with_the_renames():
    src = _src("ir-save-update-dialog.ts")
    assert '"nothing_to_update"' in src
    assert "wigs.save.update_renames_unticked" in src
