"""The Mirror's filter (sent and heard, 1.7), actually executed.

``mirror-filter.ts`` holds the rules behind the Emitters and Receivers
split pills, Not heard, the IR / RF glyphs and search. Multi-select
reverses the one-value filter the Mirror had until 1.7, so every step is
pinned here: tick, untick, All, None, off then on keeps the ticks, and
each combined with search, IR / RF and Not heard.

This transpiles the module and runs it under node, like
``test_candy_surface_js.py``. The node-driven tests are SKIPPED when the
frontend toolchain is not installed (CI runs pytest without
node_modules); the source pins at the bottom run everywhere.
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

TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

def _row(rid, kind, emitters, receivers, heard_by, medium, text):
    return {
        "id": rid, "kind": kind, "emitters": emitters, "receivers": receivers,
        "notHeard": kind == "sent" and not heard_by, "medium": medium, "text": text,
    }


ROWS = [
    _row("s-e1", "sent", ["E1"], [], ["R1"], "ir", "TV Power HAIR Device"),
    _row("s-e2", "sent", ["E2"], [], ["R2"], "rf", "Gate Open"),
    _row("s-both", "sent", ["E1", "E2"], [], ["R1"], "ir", "Fan Speed"),
    _row("s-nh", "sent", ["E2"], [], [], "ir", "Lamp Off"),
    _row("h-r1", "heard", [], ["R1"], ["R1"], "ir", "Power TV Remote"),
    _row("h-r2", "heard", [], ["R1", "R2"], ["R1", "R2"], "rf", "Doorbell Gate Remote"),
    _row("h-old", "heard", [], [], [], "ir", "Volume up TV Remote"),
]

# Four sends and three heard buttons. E1 and E2 are emitters, R1 and R2
# receivers. "s-nh" was not heard back; "h-old" was heard before 1.7 and
# names no receiver yet.
DRIVER = r"""
import * as f from "./mirror-filter.js";

const rows = __ROWS__;
const E = ["E1", "E2"];
const R = ["R1", "R2"];
const ids = (s) => f.filterRows(rows, s).map((r) => r.id);
const base = f.initialState();
const S = (over) => ({ ...f.initialState(), ...over });

const out = {};
out.all = ids(base);

// Tick and untick.
let em = f.tick(base.emitters, "E2", E);           // untick E2 from "every one"
out.untickE2 = { group: em, rows: ids(S({ emitters: em })), count: f.pillCount(em, E) };
let em2 = f.tick(em, "E2", E);                       // tick it back: every one again
out.tickBack = { group: em2, count: f.pillCount(em2, E) };
let rc = f.tick(base.receivers, "R1", R);            // receivers: R2 only
out.onlyR2 = { group: rc, rows: ids(S({ receivers: rc })), count: f.pillCount(rc, R) };

// All and None.
const none = f.pickNone(base.emitters);
out.none = { group: none, rows: ids(S({ emitters: none })), count: f.pillCount(none, E) };
out.allAgain = f.pickAll(none);
const noneThenTick = f.tick(none, "E1", E);
out.noneThenTick = { group: noneThenTick, rows: ids(S({ emitters: noneThenTick })) };

// Off then on keeps the ticks.
const off = f.toggleGroup(em);
out.off = { group: off, rows: ids(S({ emitters: off })) };
const on = f.toggleGroup(off);
out.backOn = { group: on, rows: ids(S({ emitters: on })) };
out.tickWhileOff = f.tick(off, "E2", E);

// Both off.
const bothOff = S({
    emitters: f.toggleGroup(base.emitters),
    receivers: f.toggleGroup(base.receivers),
});
out.bothOff = { flag: f.bothOff(bothOff), rows: ids(bothOff), flagBase: f.bothOff(base) };

// Which sends read "not heard", by the kinds of receiver HAIR has.
out.reads = Object.fromEntries(
    [[], ["ir"], ["rf"], ["ir", "rf"]].map((media) => [
        media.join("+") || "none",
        {
            ir: f.readsNotHeard("ir", [], media),
            rf: f.readsNotHeard("rf", [], media),
            heardIr: f.readsNotHeard("ir", ["R1"], media),
            heardRf: f.readsNotHeard("rf", ["R1"], media),
        },
    ]),
);

// Not heard, alone and with each of the others.
out.notHeard = ids(S({ notHeard: true }));
out.notHeardEmittersOff = {
    enabled: f.notHeardEnabled(S({ notHeard: true, emitters: f.toggleGroup(base.emitters) })),
    rows: ids(S({ notHeard: true, emitters: f.toggleGroup(base.emitters) })),
};
out.notHeardE1 = ids(S({ notHeard: true, emitters: f.tick(base.emitters, "E2", E) }));
out.notHeardSearch = ids(S({ notHeard: true, search: "lamp" }));
const IR_ONLY = { ir: true, rf: false };
const RF_ONLY = { ir: false, rf: true };
const NO_MEDIA = { ir: false, rf: false };
out.notHeardIr = ids(S({ notHeard: true, media: IR_ONLY }));
out.notHeardRf = ids(S({ notHeard: true, media: RF_ONLY }));

// Search, IR / RF, with the ticks.
out.searchTv = ids(S({ search: "tv" }));
out.searchTvCase = ids(S({ search: "  TV " }));
out.searchTvOnlyE2 = ids(S({ search: "tv", emitters: em }));
out.rf = ids(S({ media: RF_ONLY }));
out.rfOnlyR2 = ids(S({ media: RF_ONLY, receivers: rc }));
out.irNoneReceivers = ids(S({ media: IR_ONLY, receivers: f.pickNone(base.receivers) }));

// The IR / RF glyphs, the other tabs' way: each its own on and off.
out.mediaStart = base.media;
const irOff = f.toggleMedium(base, "ir");
out.irOff = { media: irOff.media, rows: ids(irOff), off: f.mediaOff(irOff) };
const irBack = f.toggleMedium(irOff, "ir");
out.irBack = { media: irBack.media, rows: ids(irBack) };
const rfOff = f.toggleMedium(base, "rf");
out.rfOff = ids(rfOff);
const noMedia = f.toggleMedium(rfOff, "ir");
out.noMedia = {
    media: noMedia.media, rows: ids(noMedia),
    off: f.mediaOff(noMedia), offBase: f.mediaOff(base),
};
out.noMediaSearch = ids(S({ media: NO_MEDIA, search: "tv" }));
out.noMediaNotHeard = ids(S({ media: NO_MEDIA, notHeard: true }));
out.rfOffSearch = ids(S({ media: IR_ONLY, search: "gate" }));
out.irOffSearch = ids(S({ media: RF_ONLY, search: "gate" }));
out.rfOffPills = ids(S({ media: IR_ONLY, emitters: em, receivers: rc }));
out.irOffNotHeard = ids(S({ media: RF_ONLY, notHeard: true }));
out.stored = f.initialState({ ir: false, rf: true }).media;
// Off, then the pills off and on: the glyphs keep their state.
const pillsCycled = { ...irOff, emitters: f.toggleGroup(f.toggleGroup(irOff.emitters)) };
out.pillsKeepMedia = pillsCycled.media;

// A member that is gone from the list no longer counts as picked.
out.stale = f.pillCount({ on: true, picks: ["E1", "GONE"] }, E);
out.isTicked = [f.isTicked(base.emitters, "E9"), f.isTicked(em, "E2"), f.isTicked(em, "E1")];

console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def res(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("mirrorfilterjs")
    subprocess.run(
        [
            str(TSC), "src/mirror-filter.ts",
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


SENT = ["s-e1", "s-e2", "s-both", "s-nh"]
HEARD = ["h-r1", "h-r2", "h-old"]


class TestTickAndUntick:
    def test_everything_shows_at_first(self, res):
        assert res["all"] == SENT + HEARD

    def test_untick_narrows_sends_and_leaves_heard_rows(self, res):
        r = res["untickE2"]
        assert r["group"] == {"on": True, "picks": ["E1"]}
        # A send through E1 and E2 still shows under E1.
        assert r["rows"] == ["s-e1", "s-both", *HEARD]
        assert r["count"] == {"picked": 1, "total": 2}

    def test_ticking_every_member_is_every_one_again(self, res):
        assert res["tickBack"]["group"] == {"on": True, "picks": None}
        assert res["tickBack"]["count"] == {"picked": None, "total": 2}

    def test_receivers_narrow_heard_rows_by_their_last_press(self, res):
        r = res["onlyR2"]
        assert r["count"] == {"picked": 1, "total": 2}
        # h-r2 was heard by R1 and R2; h-old names no receiver yet.
        assert r["rows"] == [*SENT, "h-r2"]

    def test_is_ticked(self, res):
        assert res["isTicked"] == [True, False, True]


class TestAllAndNone:
    def test_none_shows_no_sends_and_says_zero_of_two(self, res):
        r = res["none"]
        assert r["group"] == {"on": True, "picks": []}
        assert r["rows"] == HEARD
        assert r["count"] == {"picked": 0, "total": 2}

    def test_all_is_every_one(self, res):
        assert res["allAgain"] == {"on": True, "picks": None}

    def test_a_tick_after_none_picks_just_that_one(self, res):
        assert res["noneThenTick"]["group"] == {"on": True, "picks": ["E1"]}
        assert res["noneThenTick"]["rows"] == ["s-e1", "s-both", *HEARD]

    def test_a_member_gone_from_the_list_is_not_counted(self, res):
        assert res["stale"] == {"picked": 1, "total": 2}


class TestOffAndOn:
    def test_off_hides_the_group_and_keeps_its_ticks(self, res):
        assert res["off"]["group"] == {"on": False, "picks": ["E1"]}
        assert res["off"]["rows"] == HEARD

    def test_on_again_restores_the_same_ticks(self, res):
        assert res["backOn"]["group"] == {"on": True, "picks": ["E1"]}
        assert res["backOn"]["rows"] == ["s-e1", "s-both", *HEARD]

    def test_a_tick_while_off_turns_the_group_on(self, res):
        assert res["tickWhileOff"] == {"on": True, "picks": None}

    def test_both_off_shows_nothing_and_says_so(self, res):
        assert res["bothOff"] == {"flag": True, "rows": [], "flagBase": False}


class TestNotHeard:
    @pytest.mark.parametrize(
        ("receivers", "infrared", "radio"),
        [
            ("none", False, False),
            ("ir", True, False),
            ("rf", False, True),
            ("ir+rf", True, True),
        ],
    )
    def test_a_send_reads_not_heard_only_with_a_receiver_of_its_kind(
        self, res, receivers, infrared, radio,
    ):
        assert res["reads"][receivers] == {
            "ir": infrared, "rf": radio, "heardIr": False, "heardRf": False,
        }

    def test_not_heard_shows_only_sends_nobody_heard(self, res):
        assert res["notHeard"] == ["s-nh"]

    def test_greyed_and_ignored_while_emitters_is_off(self, res):
        r = res["notHeardEmittersOff"]
        assert r["enabled"] is False
        assert r["rows"] == HEARD

    def test_with_the_emitter_ticks(self, res):
        # s-nh went out through E2 only, and E2 is unticked.
        assert res["notHeardE1"] == []

    def test_with_search(self, res):
        assert res["notHeardSearch"] == ["s-nh"]

    def test_with_ir_and_rf(self, res):
        assert res["notHeardIr"] == ["s-nh"]
        assert res["notHeardRf"] == []


class TestTheMediaGlyphs:
    """Each glyph its own on and off, as on the other tabs."""

    def test_both_on_to_start(self, res):
        assert res["mediaStart"] == {"ir": True, "rf": True}

    def test_ir_off_hides_ir_rows_and_on_brings_them_back(self, res):
        assert res["irOff"]["media"] == {"ir": False, "rf": True}
        assert res["irOff"]["rows"] == ["s-e2", "h-r2"]
        assert res["irOff"]["off"] is False
        assert res["irBack"]["media"] == {"ir": True, "rf": True}
        assert res["irBack"]["rows"] == SENT + HEARD

    def test_rf_off_hides_rf_rows(self, res):
        assert res["rfOff"] == ["s-e1", "s-both", "s-nh", "h-r1", "h-old"]

    def test_both_off_shows_nothing_and_says_so(self, res):
        r = res["noMedia"]
        assert r["media"] == {"ir": False, "rf": False}
        assert r["rows"] == []
        assert r["off"] is True and r["offBase"] is False

    def test_both_off_with_search_and_not_heard(self, res):
        assert res["noMediaSearch"] == []
        assert res["noMediaNotHeard"] == []

    def test_one_off_with_search(self, res):
        assert res["rfOffSearch"] == []
        assert res["irOffSearch"] == ["s-e2", "h-r2"]

    def test_one_off_with_the_pills(self, res):
        # Emitters E1 only, Receivers R2 only, RF off.
        assert res["rfOffPills"] == ["s-e1", "s-both"]

    def test_one_off_with_not_heard(self, res):
        assert res["irOffNotHeard"] == []

    def test_the_stored_choice_starts_the_state(self, res):
        assert res["stored"] == {"ir": False, "rf": True}

    def test_the_pills_leave_the_glyphs_alone(self, res):
        assert res["pillsKeepMedia"] == {"ir": False, "rf": True}


class TestSearchAndMedium:
    def test_search_matches_sent_and_heard(self, res):
        assert res["searchTv"] == ["s-e1", "h-r1", "h-old"]

    def test_search_ignores_case_and_spaces(self, res):
        assert res["searchTvCase"] == res["searchTv"]

    def test_search_with_ticks(self, res):
        assert res["searchTvOnlyE2"] == ["s-e1", "h-r1", "h-old"]

    def test_rf(self, res):
        assert res["rf"] == ["s-e2", "h-r2"]

    def test_rf_with_receiver_ticks(self, res):
        assert res["rfOnlyR2"] == ["s-e2", "h-r2"]

    def test_ir_with_no_receivers(self, res):
        assert res["irNoneReceivers"] == ["s-e1", "s-both", "s-nh"]


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


class TestSourcePins:
    """Run everywhere, toolchain or not."""

    def test_the_mirror_filters_through_the_module(self):
        src = _src("ir-mirror.ts")
        assert "filterRows(rows, this._fs)" in src
        assert 'from "./mirror-filter.js"' in src

    def test_the_one_value_filter_is_gone_and_its_history_kept(self):
        src = _src("ir-mirror.ts")
        assert "_filter ===" not in src
        assert "multi-select had been tried in two rounds" in src

    def test_the_row_the_count_and_the_pill_share_one_rule(self):
        src = _src("ir-mirror.ts")
        assert 'readsNotHeard(sig.medium ?? "ir", by, this._receiverMedia)' in src
        assert src.count("rows.filter((r) => r.notHeard).length") == 2
        assert (
            "this._receiverMedia = status.receiver_media ?? "
            '(status.has_receivers ? ["ir", "rf"] : []);'
        ) in " ".join(src.split())

    def test_not_heard_keeps_its_amber_and_greys_with_emitters(self):
        src = _src("ir-mirror.ts")
        assert "fchip warnc" in src
        assert "?disabled=${!nhEnabled}" in src
        assert "--tone: #e65100;" in src

    def test_the_split_pills_share_the_capture_chips_caret(self):
        mirror = _src("ir-mirror.ts")
        capture = _src("ir-capture-switch-menu.ts")
        assert "splitCaretStyles" in mirror and "splitCaretStyles" in capture
        assert ".caret-btn {" not in capture
        assert "export const splitCaretStyles" in _src("ir-header-chip-styles.ts")

    def test_the_media_glyphs_are_the_other_tabs_control(self):
        src = _src("ir-mirror.ts")
        assert "filterGlyphStyles," in src
        assert 'class="show-glyph ${show[g.kind] ? "on" : ""}"' in src
        assert 'saveMediaShow(browserStorage(), "mirror", this._fs.media);' in src
        assert ".medium-glyph" not in src
        assert 'return section === "sniffer" || section === "mirror"' in _src("media-filter.ts")

    def test_both_media_off_says_so_in_one_line(self):
        src = _src("ir-mirror.ts")
        assert '${t("mirror.media_off")}' in src

    def test_a_row_with_nowhere_to_go_does_not_answer_the_pointer(self):
        src = _src("ir-mirror.ts")
        assert ".mrow.linked:hover {" in src
        assert "\n            .mrow:hover {" not in src
        assert "text-decoration: underline dotted;" in src

    def test_a_send_links_to_its_device_when_the_command_is_not_known(self):
        src = _src("ir-mirror.ts")
        body = src[src.index("    private _linkFor("):src.index("    /** One heard row:")]
        assert "focus: hit.command_id," in body
        assert "focus: null," in body
        assert 'if (best.length !== 1) return null; // two Devices share the name' in body
        assert "this._focusRowId = e.detail.focus ?? FOCUS_CARD;" in _src("ha-panel-ir-devices.ts")

    def test_an_off_pill_looks_off_and_its_hover_stays_grey(self):
        src = _src("ir-mirror.ts")
        dot = src[src.index(".chip.split:not(.on) .dot {"):]
        assert "secondary-text-color" in dot[: dot.index("}")]
        hover = src[src.index(".chip.split.filter:not(.on):hover:not(:disabled) {"):]
        hover = hover[: hover.index("}")]
        assert "--tone" not in hover and "secondary-text-color" in hover

    def test_a_link_shows_a_chevron_and_a_plain_row_does_not(self):
        src = _src("ir-mirror.ts")
        # A send's link carries the chevron; a heard row's caret is its
        # own button beside the link (test_press_history_js.py).
        flat = re.sub(r"\s+", " ", src)
        assert '>${inner}${heardRow ? nothing : html`<svg class="go"' in flat
        assert '<div class="mrow-link">${inner}</div>' in src
        assert ".mrow.linked:hover .go {" in src

    def test_a_group_or_sequence_send_links_to_its_device(self):
        src = _src("ir-mirror.ts")
        body = src[src.index("    private _commandLink("):src.index("    private _linkFor(")]
        assert 'deviceSend.indexOf(": ")' in body

    def test_a_narrowed_pill_keeps_its_brackets(self):
        import json

        for name in sorted((SRC / "locales").glob("*.json")):
            loc = json.loads(name.read_text(encoding="utf-8"))
            for group in ("emitters", "receivers"):
                full = loc[f"mirror.filter_{group}"]
                narrowed = loc[f"mirror.filter_{group}_of"]
                wide = "\uff08" in full  # the full-width bracket
                opening, closing = ("\uff08", "\uff09") if wide else ("(", ")")
                assert narrowed.count(opening) == 1, (name.name, narrowed)
                assert narrowed.endswith(closing), (name.name, narrowed)

    def test_the_glyph_greys_are_custom_properties(self):
        src = _src("ir-mirror.ts")
        assert "--hair-mirror-sent:" in src
        assert "--hair-mirror-heard:" in src

    def test_row_buttons_are_outside_the_link(self):
        src = _src("ir-mirror.ts")
        row = src[src.index("    private _renderRow("):src.index("    private _navigate(")]
        link_end = row.index('<div class="mrow-link">${inner}</div>')
        assert row.index('<span class="mrow-btns">') > link_end
        assert 'class="mrow-btns"' not in row[: row.index("const link = r.link;")]
