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


def _row(command_id, alias, wig_alias, *, renamed, wig_index, section=None, digest=None):
    return {
        "command_id": command_id,
        "alias": alias,
        "wig_alias": wig_alias,
        "wig_index": wig_index,
        "digest": digest or f"d-{command_id}",
        "matched": wig_alias is not None,
        "renamed": renamed,
        "section": section,
    }


LONG = "x" * 201
EDGE = "\u00e9" * 200  # 200 characters, 400 bytes: still allowed

ROWS = [
    _row("c1", "On", "Signal 1", renamed=True, wig_index=0),
    _row("c2", "Off", "Signal 2", renamed=True, wig_index=1),
    _row("c3", "Signal 3", "Signal 3", renamed=False, wig_index=2),
    _row("c4", "Dim", None, renamed=False, wig_index=None),
    # A lattice checklist sample is not a button: never offered, with or
    # without a command behind it.
    _row("", "Cool 24", "Cool 24 old", renamed=True, wig_index=3, section="main"),
    _row("c9", "Heat 20", "Heat 20 old", renamed=True, wig_index=4, section="main"),
    # A flat row with no command behind it is not a button either.
    _row("", "Loose", "Loose old", renamed=True, wig_index=5),
    # Two buttons on one code with different names in the wig: each
    # rename carries its own pair, so neither moves the other.
    _row("c5", "Mute A", "Mute", renamed=True, wig_index=6, digest="d-same"),
    _row("c6", "Mute B", "Mute 2", renamed=True, wig_index=7, digest="d-same"),
    _row("c7", LONG, "Long", renamed=True, wig_index=8),
    _row("c8", EDGE, "Edge", renamed=True, wig_index=9),
]

# Duplicates. Wig rows: Power, Volume, Input, Mute, Extra1, Extra2;
# Mute is on the wig only. Twins are caught whatever the case.
DUP_ROWS = [
    _row("p", "volume", "Power", renamed=True, wig_index=0),
    _row("v", "Power", "Volume", renamed=True, wig_index=1),
    _row("i", "MUTE ", "Input", renamed=True, wig_index=2),
    _row("x", "Extra", "Extra1", renamed=True, wig_index=4),
    _row("y", "Extra", "Extra2", renamed=True, wig_index=5),
]
DUP_MISSING = [{"wig_index": 3, "alias": "Mute", "digest": "d-m"}]

DRIVER = """
import {
    WIG_ALIAS_MAX, initialUnticked, renameCandidates, renameKey,
    renameProposals, tooLong, wouldDuplicate,
} from "./update-renames.js";
const rows = __ROWS__;
const update = { variant: "update", rows };
const dup = { variant: "update", rows: __DUP_ROWS__, missing_rows: __DUP_MISSING__ };
const dupStart = initialUnticked(dup);
const dupRows = renameCandidates(dup);
const out = {
    max: WIG_ALIAS_MAX,
    offered: renameCandidates(update).map(renameKey),
    too_long: renameCandidates(update).filter(tooLong).map(renameKey),
    succession: renameCandidates({ variant: "succession", rows }).map(renameKey),
    create: renameCandidates({ variant: "create", rows }).map(renameKey),
    no_rows: renameCandidates({ variant: "update" }).map(renameKey),
    start: [...initialUnticked(update)],
    all_ticked: renameProposals(renameCandidates(update), initialUnticked(update)),
    one_unticked: renameProposals(renameCandidates(update), new Set(["cmd:c2"])),
    dup_start: [...dupStart].sort(),
    dup_warn_at_start: dupRows.filter((r) => wouldDuplicate(dup, r, dupStart)).map(renameKey),
    dup_sent_at_start: renameProposals(dupRows, dupStart).map((p) => p.alias),
    dup_warn_after_ticking_x: dupRows
        .filter((r) => wouldDuplicate(dup, r, new Set(["cmd:i", "cmd:y"])))
        .map(renameKey),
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
    driver = (
        DRIVER.replace("__ROWS__", json.dumps(ROWS))
        .replace("__DUP_ROWS__", json.dumps(DUP_ROWS))
        .replace("__DUP_MISSING__", json.dumps(DUP_MISSING))
    )
    (out / "driver.mjs").write_text(driver, encoding="utf-8")
    result = subprocess.run(
        ["node", str(out / "driver.mjs")],
        check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


class TestWhatIsOffered:
    def test_renamed_buttons_only(self, run):
        assert run["offered"] == [
            "cmd:c1", "cmd:c2", "cmd:c5", "cmd:c6", "cmd:c7", "cmd:c8",
        ]

    def test_nothing_on_a_diverged_or_new_wig(self, run):
        """A successor or a new wig is written from the device's own
        names, so there is nothing to propose onto."""
        assert run["succession"] == []
        assert run["create"] == []
        assert run["no_rows"] == []

    def test_a_name_longer_than_the_save_accepts_is_shown_not_sent(self, run):
        """Counted in characters, as the server counts: 200 accented
        letters still fit."""
        assert run["max"] == 200
        assert run["too_long"] == ["cmd:c7"]


class TestWhatIsSent:
    def test_ticked_by_default(self, run):
        assert run["start"] == []
        assert [r["alias"] for r in run["all_ticked"]] == [
            "On", "Off", "Mute A", "Mute B", "\u00e9" * 200,
        ]
        assert run["all_ticked"][0] == {
            "digest": "d-c1", "alias_at_claim": "Signal 1", "alias": "On",
        }
        assert run["all_ticked"][2]["digest"] == run["all_ticked"][3]["digest"]

    def test_an_unticked_rename_is_not_sent(self, run):
        assert "Off" not in [r["alias"] for r in run["one_unticked"]]
        assert "On" in [r["alias"] for r in run["one_unticked"]]


class TestTwoButtonsOneName:
    def test_a_swap_is_not_a_duplicate(self, run):
        """Power and Volume trade names: ticked together, no two rows
        share one."""
        assert "cmd:p" not in run["dup_start"]
        assert "cmd:v" not in run["dup_start"]

    def test_a_name_the_wig_already_has_starts_unticked(self, run):
        """Input renamed to Mute, which a wig-only row carries; case and
        trailing space do not hide it."""
        assert "cmd:i" in run["dup_start"]

    def test_two_renames_to_one_name_both_start_unticked(self, run):
        assert "cmd:x" in run["dup_start"]
        assert "cmd:y" in run["dup_start"]

    def test_nothing_that_would_duplicate_is_sent_by_default(self, run):
        assert run["dup_sent_at_start"] == ["volume", "Power"]

    def test_every_line_that_starts_unticked_says_why(self, run):
        assert run["dup_warn_at_start"] == ["cmd:i", "cmd:x", "cmd:y"]

    def test_the_warning_stays_on_a_line_ticked_anyway(self, run):
        """Ticking one Extra keeps the warning on both: the other is one
        tick away from the clash."""
        assert run["dup_warn_after_ticking_x"] == ["cmd:i", "cmd:x", "cmd:y"]

    def test_a_swap_carries_no_warning(self, run):
        assert "cmd:p" not in run["dup_warn_at_start"]
        assert "cmd:v" not in run["dup_warn_at_start"]


# --- Source pins: run everywhere, toolchain or not. ---


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_the_update_dialog_sends_the_renames_as_an_empty_attestation():
    src = _src("ir-save-update-dialog.ts")
    assert "renameProposals(" in src
    assert "attest: { claims: [], renames }" in src


def test_the_update_dialog_starts_from_the_guarded_ticks():
    src = _src("ir-save-update-dialog.ts")
    assert "this._unticked = initialUnticked(this.plan);" in src
    assert "renameProposals(this._renameRows, this._unticked)" in src
    assert "wouldDuplicate(this.plan, row, this._unticked)" in src
    assert "?disabled=${this._busy || long}" in src


def test_the_name_cap_matches_the_save_schema():
    """The dialog's cap is the server's: a longer name would fail the
    whole Update."""
    import voluptuous as vol

    from custom_components.hair.websocket_api import _RENAME_SCHEMA

    assert "export const WIG_ALIAS_MAX = 200;" in _src("update-renames.ts")
    ok = {"digest": "d", "alias_at_claim": "a", "alias": "\u00e9" * 200}
    _RENAME_SCHEMA(ok)
    with pytest.raises(vol.Invalid):
        _RENAME_SCHEMA({**ok, "alias": "x" * 201})


def test_the_wigs_own_name_is_not_capped():
    """The row's current name is only matched, never written, and a wig
    saved from a Device can carry a longer one."""
    from custom_components.hair.websocket_api import _RENAME_SCHEMA

    for length in (201, 240):
        _RENAME_SCHEMA({"digest": "d", "alias_at_claim": "x" * length, "alias": "Lamp On"})


def test_the_update_dialog_words_the_refusal_with_the_renames():
    src = _src("ir-save-update-dialog.ts")
    assert '"nothing_to_update"' in src
    assert "wigs.save.update_renames_unticked" in src
