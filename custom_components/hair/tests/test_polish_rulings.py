"""Source guards for the 2026-08-02 bench pass.

Every assertion here stands for a defect found on the bench that the
type checker cannot see: a control with no way to close it, a tooltip
promising a click the surface refuses, a reserved slot that was never
reserved. They read the TypeScript rather than run it, which is the
same tactic test_locales.py already uses for the panel source -- cheap,
and enough to catch a regression that would otherwise only show up in
a screenshot months later.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "frontend" / "src"
LOCALES = SRC / "locales"
LOCALE_NAMES = (
    "en", "de", "es", "fr", "it", "ja", "nl", "pl", "pt", "ru", "zh", "zh-Hant",
)


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


class TestDittoIsNecOnly:
    """Measured against infrared-protocols, not assumed: NEC appends a
    4-entry repeat frame, and Samsung32, RC-5, Sharp and Sony all
    duplicate the whole frame instead. Only the first is a ditto, so
    only NEC gets the knob.

    The Sharp and Sony readings were corrected on 2026-09-12 against
    5.8.1; the original note had them ignoring repeat_count. The gate
    is unchanged either way, and ir-tx-knobs.ts carries the same
    correction beside the table it comes from."""

    def test_the_predicate_names_nec(self):
        text = _read("ir-tx-knobs.ts")
        assert 'DITTO_PROTOCOL = "NEC"' in text
        assert "export function isDittoable" in text

    def test_bypassed_rows_are_refused_before_the_protocol_check(self):
        text = _read("ir-tx-knobs.ts")
        body = text.split("export function isDittoable", 1)[1]
        body = body.split("}", 1)[0]
        assert "if (bypassed) return false;" in body

    def test_the_edit_surface_uses_the_shared_predicate(self):
        """Not a hand-rolled copy: two gates that could drift apart is
        how the fitting dialog came to offer dittos on protocols the
        editor already refused. That dialog was the second surface and
        it is gone (v0.9.5); the shared predicate stays, because the
        next surface to grow a ditto knob must reach for it rather
        than write the gate again."""
        text = _read("ir-signal-editor.ts")
        assert 'from "./ir-tx-knobs.js"' in text
        assert "isDittoable(" in text

    def test_the_display_glyph_is_gated_like_the_send(self):
        """It used to report whatever a row stored, so a value could be
        found and corrected. Since #358 a count on a protocol without a
        ditto never reaches the air, so the glyph shows only where the
        count is sent, through the same predicate as the edit surface
        (the #358 follow-up)."""
        text = _read("ir-tx-knobs.ts")
        render = text.split("render()", 1)[1]
        assert "isDittoable(this.protocol, this.bypassed)" in render


class TestRowControlsCannotStagger:
    """Anything variable in a row's flex run moves the fixed controls
    that follow it, and REPLACE drew a staircase down the list.

    The dialog those staircases appeared in is gone (v0.9.5). What the
    pass produced that outlived it is ir-test-button: the send result
    was extracted onto the button that produced it, as its own
    component, and the save dialog inherited it. These guards follow
    the component.
    """

    def test_the_result_rides_the_button_that_produced_it(self):
        """Inline it shoved the controls; on a line below it read as
        orphaned, and matrix rows never rendered that line at all. It
        lives on TEST now, and TEST is its own component (owner ruling
        2026-08-02), which is why it survived the dialog."""
        text = _read("ir-test-button.ts")
        assert 'color="grey"' in text
        assert "testbtn.sent" in text and "testbtn.heard" in text

    def test_the_host_does_not_own_the_flash(self):
        """The extraction is only real if the state went with it: the
        surface that USES the button holds none of the flash's."""
        host = _read("ir-save-perfect-dialog.ts")
        for leftover in ("FLASH_HOLD_MS", "_flashTimers", "_flashResult"):
            assert leftover not in host
        assert "<ir-test-button" in host

    def test_the_button_cannot_change_width_when_the_label_changes(self):
        """All three labels laid out in one grid cell, only the active
        one visible. A button that resized would recreate the exact
        staggering this pass removed."""
        text = _read("ir-test-button.ts")
        stack = text.split("\n        .stack {", 1)[1].split("}", 1)[0]
        assert "display: grid" in stack
        lay = text.split("\n        .lay {", 1)[1].split("}", 1)[0]
        assert "grid-area: 1 / 1" in lay
        assert "visibility: hidden" in lay

    def test_the_hold_is_five_seconds_and_the_timer_is_cleaned_up(self):
        text = _read("ir-test-button.ts")
        assert "FLASH_HOLD_MS = 5000" in text
        disconnect = text.split("disconnectedCallback", 1)[1]
        disconnect = disconnect.split("\n    private", 1)[0]
        assert "_clearTimer()" in disconnect

    def test_the_flash_reports_this_press_not_the_history(self):
        """A row heard once and missed twice must not keep claiming
        HEARD."""
        text = _read("ir-test-button.ts")
        assert 'this._show(heard ? "heard" : "sent");' in text

    def test_the_button_never_claims_the_device_responded(self):
        """Heard means the code went over the air, not that the fan
        spun. The check stays the human's act -- that line is what
        keeps this button from quietly rebuilding the fitting room."""
        text = _read("ir-test-button.ts")
        assert "STATELESS ABOUT PROOF" in text
        # Assert the CONTRACT, not vocabulary: prose about verdicts is
        # fine, an API for recording one is not. Its whole public
        # surface is send / disabledReason / count, and the only event
        # it raises is a failure report.
        props = set(re.findall(r"public (\w+)", text))
        # idleLabelKey is presentation only -- the word the button shows
        # at rest -- and carries no verdict (owner-ruled 2026-08-28).
        assert props == {"send", "disabledReason", "count", "idleLabelKey"}, props
        body = text.split("*/", 1)[1]
        assert body.count("dispatchEvent") == 1
        assert '"test-failed"' in body


class TestRowButtonsAcknowledgeTheMouse:
    """TEST was already gated on an emitter being picked but looked
    identical either way, and nothing in the row answered a hover or a
    press.

    The verdict buttons, APPLY and DISCARD that carried the rest of
    these guards were the fitting session's, and went with it. What the
    ruling is really about -- a control that can act says so under the
    mouse, and a control that cannot says THAT -- outlived them, so it
    is asserted here against the button every surface now shares and
    against the save dialog that replaced the row run.
    """

    @pytest.mark.parametrize(
        "selector",
        [".tbtn:hover:not(:disabled)", ".tbtn:active:not(:disabled)"],
    )
    def test_the_shared_test_button_answers_the_mouse(self, selector):
        assert selector in _read("ir-test-button.ts")

    def test_a_disabled_test_says_why(self):
        """The gate that started this: a TEST with no emitter behind it
        looked exactly like one that would fire."""
        text = _read("ir-test-button.ts")
        assert "disabledReason" in text
        assert "title=" in text

    def test_the_save_dialogs_actions_answer_the_mouse(self):
        """Second Fitting amendment v2 retires the Save-as-new toggle
        (``.as-new-btn``) along with it -- the verb is derived, nobody
        picks it, so there is no longer a footer control to switch."""
        text = _read("ir-save-perfect-dialog.ts")
        for selector in (
            ".save-wig-btn:hover:not(:disabled)",
            ".reason-btn:hover",
        ):
            assert selector in text, selector
        assert ".as-new-btn" not in text


class TestReadOnlyChipsDoNotInviteClicks:
    """The decoded tooltip ended "Click to send the captured code
    as-is" on every surface, including the fitting rows, where toggling
    would roll the content hash mid-attestation and is deliberately
    impossible."""

    def test_the_action_half_is_conditional_on_being_live(self):
        text = _read("ir-protocol-chip.ts")
        assert "const live = this.interactive && !this.disabled;" in text
        assert "chip.decoded_action" in text
        assert "chip.bypass_action" in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_no_locale_still_bakes_the_click_into_the_description(
        self, locale,
    ):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "chip.decoded_action" in data
        assert "chip.bypass_action" in data
        # The description must not carry a second sentence telling the
        # reader to click; that is what the action key is for.
        assert data["chip.decoded_tip"].count(".") <= 1


class TestCombKeysAbutTheirDiagnosis:
    """A fixed 200px key column left a name and the sentence explaining
    it on opposite sides of a gutter (owner bench 2026-08-02).

    The two-column grid that replaced it is itself gone now: a class
    opens into findings GROUPED BY DIAGNOSIS, so the sentence is a
    heading printed once and the keys are chips beneath it. There is no
    gutter left to be ragged, which is the strongest form of the fix.
    The invariant survives its mechanism: a coordinate and the words
    about it are never separated by dead space.
    """

    def test_the_fixed_column_is_gone(self):
        text = _read("ir-comb-report.ts")
        assert "grid-template-columns: 200px 1fr" not in text
        assert "grid-template-columns: max-content" not in text

    def test_the_diagnosis_is_a_heading_over_its_own_keys(self):
        text = _read("ir-comb-report.ts")
        assert ".dh {" in text and ".keys {" in text
        # The heading owns the sentence; the chips sit under it.
        assert 'class="dh"' in text and 'class="keys"' in text

    def test_the_chips_wrap_rather_than_column(self):
        """Ninety coordinates in a fixed column is the wall this whole
        pass exists to remove."""
        block = _read("ir-comb-report.ts").split("\n            .keys {", 1)[1]
        block = block.split("}", 1)[0]
        assert "flex-wrap: wrap" in block


class TestCombOpensOnArrival:
    """An arriving wig's codes have never been checked against each
    other on this install, and the moment to learn that 48 of them
    disagree is before the fitting, not after."""

    def test_upload_opens_the_ledger(self):
        text = _read("ir-wigs.ts")
        assert "_combAfterUpload" in text
        upload = text.split("_uploadText", 1)[1].split("_renderReceiptLine", 1)[0]
        assert "_combAfterUpload" in upload

    def test_only_when_exactly_one_wig_landed(self):
        """A foreign format converts to as many wigs as the file holds,
        and five stacked dialogs is not a report."""
        text = _read("ir-wigs.ts")
        assert "fresh.length === 1" in text

    def test_duplicates_do_not_reopen_it(self):
        text = _read("ir-wigs.ts")
        assert "files.filter((f) => !f.duplicate_of)" in text

    def test_adopt_opens_the_ledger_for_wigs_only(self):
        """Adopting from the library builds a device from catalog
        entries; there is no file to comb."""
        text = _read("ir-wigs.ts")
        block = text.split(
            "private async _onWigAdopted(", 1,
        )[1].split("\n    private", 1)[0]
        assert "this._adoptWig?.filename" in block
        assert "_combAfterUpload(adopted)" in block


class TestClosetTakesOneFile:
    """The loop hung every dropped file but wrote the receipt fresh
    each time, so a five-file drop reported the fifth and the other
    four landed with no trace."""

    def test_browse_no_longer_offers_multiple(self):
        assert "input.multiple = true" not in _read("ir-wigs.ts")

    def test_the_drop_keeps_its_guard(self):
        text = _read("ir-wigs.ts")
        drop = text.split("private async _onDrop", 1)[1].split("_browse", 1)[0]
        assert "_acceptsOne(" in drop

    def test_browse_can_only_bring_one(self):
        """Browse used to share the drop's guard. It now goes through
        the shared picker, which never offers more than one file, so
        there is nothing for the guard to refuse (ghost tile buttons,
        owner 2026-11-13)."""
        browse = _read("ir-wigs.ts").split("private async _browse", 1)[1]
        browse = browse.split("\n    }\n", 1)[0]
        assert "pickOneFile()" in browse
        assert "multiple" not in _read("file-pick.ts")

    def test_a_refused_drop_hangs_nothing(self):
        text = _read("ir-wigs.ts")
        drop = text.split("_onDrop", 1)[1].split("_browse", 1)[0]
        assert "for (const file of" not in drop

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_the_refusal_is_translated(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "{count}" in data["wigs.upload_one_at_a_time"]


class TestClosetRowsLineUp:
    """.row-actions is margin-left:auto, so anything missing at the end
    drags everything before it sideways: a library row with no DELETE
    sat 64px right of a local one and the download icons never lined up
    down the list (owner bench 2026-08-02).

    The ghost that used to hold DELETE's place rendered the real
    localized label, so the reservation stayed correct in any language.
    That was sound reasoning right up until the polish pass made DELETE
    an icon: a text-width ghost against an 18px can would have re-broken
    the very alignment it was added to fix, inverted. A fixed 30px slot
    is locale-proof by construction, so the ghost is gone and the trash
    was the fourth slot. The invariant is unchanged; only the mechanism.

    Edit-and-actions Commit 3 (2026-08-11, owner-approved five-surface
    rollout) moved edit out of its own leading slot to sit flush against
    trash instead, matching every other surface's edit-trash-group
    pairing. Comb kept its own 30px .glyph-slot at that point.

    The download-button pass (2026-08-11) moved download a second time,
    out of its own .glyph-slot and into the SAME edit-trash-group,
    between edit and trash (owner ruling: "place it between the edit
    and delete buttons"). Unlike edit and trash, download is NOT
    conditional on row.wig -- library rows can download too -- so a
    plain flex-end-packed group would slide it flush against the right
    edge on library rows (where it is the group's only content) instead
    of holding the middle position it has on local rows, reintroducing
    the exact column-drift bug this row already has one fix for. Each
    of the three buttons gets its own fixed 24px .icon-slot instead, so
    download's x-position never moves.

    The comb-relocation pass (2026-08-12, owner ruling: "move that comb
    glyph over to after the signals listing next to the name") moved
    comb a second time too, this time OUT of .row-actions entirely and
    into the row's ordinary left-to-right flow, between .wig-count and
    .fit-tick. .glyph-slot's fixed-width reservation existed only to
    protect .row-actions's right-anchored contents from drifting when
    something conditional was missing; comb isn't in that group anymore
    so it doesn't need the reservation, the same way .wig-model and
    .fit-tick already sit unwrapped earlier in the row with no drift
    issue. .glyph-slot itself -- CSS rule and markup both -- is gone.
    """

    def test_the_ghost_is_gone(self):
        assert "delete-ghost" not in _read("ir-wigs.ts")

    def test_glyph_slot_is_gone(self):
        """Comb was the only thing that ever used .glyph-slot; once it
        moved out of .row-actions the reservation had nothing left to
        protect. Neither the markup nor the CSS rule should exist --
        checked as actual code constructs, not a blanket string ban,
        since the class docstring and nearby comments still reference
        the old name by design, as history."""
        text = _read("ir-wigs.ts")
        assert 'class="glyph-slot"' not in text
        assert ".glyph-slot {" not in text

    def test_comb_sits_between_count_and_check(self):
        """Owner-specified order: name, signal count, comb, the perfect-
        fit checkmark -- all in the row's normal flow, not inside
        .row-actions."""
        text = _read("ir-wigs.ts")
        row = text.split("_renderRow(row: ClosetRow)", 1)[1]
        row = row.split("_renderEditor", 1)[0]
        count_at = row.index('class="wig-count"')
        comb_at = row.index('class="copy-glyph"')
        check_at = row.index('class="fit-tick')
        assert count_at < comb_at < check_at

    def test_comb_is_outside_row_actions(self):
        text = _read("ir-wigs.ts")
        row = text.split("_renderRow(row: ClosetRow)", 1)[1]
        row = row.split("_renderEditor", 1)[0]
        comb_at = row.index('class="copy-glyph"')
        row_actions_at = row.index('class="row-actions"')
        assert comb_at < row_actions_at

    def test_edit_download_and_trash_share_one_group(self):
        """One combined, always-rendered edit-trash-group at the end of
        the row, holding all three of edit/download/trash instead of
        each getting a separate slot."""
        text = _read("ir-wigs.ts")
        row = text.split("_renderRow(row: ClosetRow)", 1)[1]
        row = row.split("_renderEditor", 1)[0]
        assert row.count('<span class="edit-trash-group">') == 1
        group = row.split('<span class="edit-trash-group">', 1)[1]
        assert group.count('<span class="icon-slot">') == 3

    def test_download_sits_between_edit_and_trash(self):
        """Source order inside the group IS visual order (a plain flex
        row, no explicit ordering) -- renderEditBtn, then
        renderDownloadBtn, then the trash-btn markup."""
        text = _read("ir-wigs.ts")
        row = text.split("_renderRow(row: ClosetRow)", 1)[1]
        row = row.split("_renderEditor", 1)[0]
        group = row.split('<span class="edit-trash-group">', 1)[1]
        edit_at = group.index("renderEditBtn")
        download_at = group.index("renderDownloadBtn")
        trash_at = group.index('class="trash-btn"')
        assert edit_at < download_at < trash_at

    def test_the_icon_slots_are_a_fixed_width(self):
        """Three 24px slots, not one flex-end-packed group -- see the
        class docstring for why a single packed width would have let
        download drift between library and local rows."""
        text = _read("ir-wigs.ts")
        block = text.split(".edit-trash-group .icon-slot {", 1)[1].split(
            "}", 1
        )[0]
        assert "width: 24px" in block
        assert "flex: none" in block


TRASH_MODULES = (
    "ir-command-row.ts",
    "ir-mirror.ts",
    "ir-signal-monitor.ts",
    "ir-clips.ts",
    "ir-pluck.ts",
    "ir-wigs.ts",
)


class TestOneTrashCanInTheTree:
    """ICON_TRASH lived in ir-device-list.ts, which was fine while
    exactly one surface drew a can. Nine more is how two definitions
    drift: one gets a tweak, the other does not, and the panel quietly
    ships two cans.
    """

    def test_the_path_has_exactly_one_home(self):
        assert "export const ICON_TRASH" in _read("ir-icons.ts")
        assert "const ICON_TRASH =" not in _read("ir-device-list.ts")

    def test_every_consumer_imports_it(self):
        for module in (*TRASH_MODULES, "ir-device-list.ts"):
            assert 'from "./ir-icons.js"' in _read(module), module

    def test_the_fifty_by_fifty_viewbox_travels_with_it(self):
        """It is the owner's own drawing, not MDI's delete-outline, so
        it is not in MDI's 24x24 box. A consumer that forgets renders a
        speck in the corner."""
        assert 'TRASH_VIEWBOX = "0 0 50 50"' in _read("ir-icons.ts")
        for module in (*TRASH_MODULES, "ir-device-list.ts"):
            text = _read(module)
            assert text.count("ICON_TRASH") == text.count("TRASH_VIEWBOX"), (
                module
            )

    def test_it_is_drawn_at_eighteen_not_sixteen(self):
        """The argyle pattern fills in below about 17px, and that
        detail is what makes it the house can rather than any can."""
        block = _read("ir-icons.ts").split(".trash-btn ha-svg-icon {", 1)[1]
        assert "--mdc-icon-size: 18px" in block.split("}", 1)[0]


class TestEverythingThatDeletesIsEmber:
    """Three delete colours were in play: ember on the text chips,
    material red on the two trash icons that already shipped, crimson in
    the wig dialogs. Choosing ember for the can collapsed the first two,
    which left the two shipped icons as the odd ones out. Two
    conventions for the same act is the exact failure the ruling avoids.

    (The crimson in the wig dialogs is pre-existing drift, out of this
    pass's scope, and now the only delete colour that is not ember.)
    """

    def test_the_shared_button_hovers_ember(self):
        block = _read("ir-icons.ts").split(
            ".trash-btn:hover:not(:disabled) {", 1
        )[1].split("}", 1)[0]
        assert "#e65100" in block
        # Wash alpha bumped 12% -> 20% (owner bugfix ruling 2026-08-12):
        # the same alpha value read as a visible box on white for
        # trash's dark, saturated ember but washed out to nothing for
        # edit's lighter pastel blue at the old 12%. All four shared
        # buttons' washes moved to a uniform 20% together, not just the
        # ones that were visibly broken -- see the doc comment above
        # trashButtonStyles for the full reasoning.
        assert "rgba(230, 81, 0, 0.2)" in block

    def test_material_red_is_gone_from_the_shipped_icons(self):
        text = _read("ir-device-list.ts")
        assert "#f44336" not in text
        assert "244, 67, 54" not in text


class TestEveryTrashIsNamed:
    """Nine buttons lost their text label. A button whose accessible
    name WAS its text content is anonymous the moment the text goes.
    """

    @pytest.mark.parametrize("module", TRASH_MODULES)
    def test_each_trash_button_is_titled_and_labelled(self, module):
        text = _read(module)
        for block in text.split('class="trash-btn"')[1:]:
            head = block.split(">", 1)[0]
            assert "title=" in head, module
            assert "aria-label=" in head, module

    def test_the_trigger_trash_became_focusable(self):
        """It shipped as a bare ha-svg-icon with a click handler, so it
        was unreachable by keyboard for as long as it has existed. The
        trigger row, trash button included, later moved out of
        ir-device-list.ts into its own component."""
        text = _read("ir-trigger-row.ts")
        before, block = text.split('class="trash-btn"', 1)
        assert "aria-label=" in block.split(">", 1)[0]
        # The tag it opens now, not the tag it used to open.
        assert before.rstrip().endswith("<button")


class TestTwoBugsFoundInTheSweepPath:
    """Neither is polish. Both were found by reading every delete
    control in the panel in one sitting, which is the only reason they
    surfaced at all.
    """

    def test_plucks_clear_all_is_translatable(self):
        """It shipped a hardcoded English string where both its
        siblings call t(), so it has never been translated in nine
        languages."""
        text = _read("ir-pluck.ts")
        assert "\n                              Clear All\n" not in text
        assert 't("sniffer.clear_all")' in text

    def test_the_device_page_has_its_own_delete_label(self):
        """It wore devlist.del_device_title, which is a dialog HEADING
        elsewhere. One key across two surfaces means neither can ever
        be worded for where it sits."""
        assert 'devlist.del_device_title' not in _read("ir-device-detail.ts")
        assert 'devdetail.delete_device' in _read("ir-device-detail.ts")

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_both_new_keys_exist_everywhere(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "devdetail.delete_device" in data
        assert "sniffer.clear_all" in data


class TestTheRawPinFollowsTheBytes:
    """RULED 2026-08-03, one of the two questions v0.9.5 parked.

    A pin is a claim a SPECIFIC capture earned -- "these bytes break
    when re-encoded". New bytes have not earned it, so replacing a
    command's code clears the pin and the chip re-derives from the live
    decode. The person re-pins deliberately.

    The old ruling (2026-08-01) said REPLACE STARTS FRESH for the same
    reason, inside the fitting dialog, where bytes and the decision
    about them were written in one hash roll. That dialog is gone and
    the hazard it named went with it -- per-row digests carry the
    binding now -- but the reasoning survived the machinery.
    """

    def test_the_reset_is_keyed_on_the_code_differing(self):
        """Not on the input event firing. Typing a character and
        deleting it again must leave the pin alone, or an undo destroys
        a setting nobody meant to touch."""
        text = _read("ir-signal-editor.ts")
        body = text.split("private _syncPinToPronto()", 1)[1]
        body = body.split("\n    private ", 1)[0]
        assert "this.initialPronto.trim()" in body
        assert "this.initialTxForceRaw" in body

    def test_both_real_change_paths_call_it(self):
        """Paste and Listen. A path that changes the code without
        syncing leaves a pin attached to bytes that never earned it."""
        text = _read("ir-signal-editor.ts")
        for fn in ("_onProntoInput", "_onCaptured"):
            body = text.split(f"private {fn}", 1)[1]
            body = body.split("\n    private ", 1)[0]
            assert "_syncPinToPronto()" in body, fn

    def test_the_carrier_snap_does_not_clear_it(self):
        """Snapping re-times the SAME waveform to a standard frequency.
        It is a normalisation of the capture that earned the pin, not a
        replacement for it."""
        text = _read("ir-signal-editor.ts")
        body = text.split("private async _snap(", 1)[1]
        body = body.split("\n    private ", 1)[0]
        assert "_syncPinToPronto()" not in body


class TestProvenanceMarkersAreGone:
    """RULED 2026-08-03, the second parked question.

    ``captured`` / ``pasted`` / ``tuned`` recorded how a row's bytes got
    there. That was load-bearing exactly once: a marker implied a hash
    roll, which was how a Changed Codes row could count toward
    completeness. Per-row digests carry that binding directly now, the
    device is the only place codes change hands, and nothing has
    rendered a marker since the fitting dialog's chips went.

    Asserted by NAME rather than by behaviour because the constants no
    longer exist: a reintroduction would be unread freight written into
    a file somebody signs.
    """

    @pytest.mark.parametrize("module", ["wig_save.py", "wig_fitting.py"])
    def test_no_backend_module_writes_a_marker(self, module):
        text = (Path(__file__).parent.parent / module).read_text(
            encoding="utf-8"
        )
        # The docstring in wig_fitting explains the retirement, so the
        # check is for the CONSTANT, not the English word.
        assert "PROVENANCE_KEY" not in text
        assert "PROVENANCE_POWER_KEY" not in text

    def test_the_dead_writer_went_with_them(self):
        """``_write_row_code`` had no callers left at all: its flat
        replace caller died with the fitting dialog and nothing
        replaced it."""
        text = (
            Path(__file__).parent.parent / "wig_fitting.py"
        ).read_text(encoding="utf-8")
        assert "_write_row_code" not in text.split('"""', 2)[2]
        assert "_merge_provenance" not in text.split('"""', 2)[2]


class TestTheFooterIsOneRow:
    """DELETE DEVICE moved up beside the add buttons (owner 2026-08-03).

    It sat on its own full-width line, which was right when SAVE TO
    CLOSET was stacked above it; SAVE moved to the header in FR5 and
    left one button alone under a mostly empty row.

    The pin has to be margin-left:auto and NOT the container's
    justify-content. space-between distributes per WRAPPED LINE, so a
    card narrow enough to break the four buttons 2-and-2 would spread
    the second line to both edges with a hole in the middle.
    """

    def test_the_full_width_break_is_gone(self):
        text = _read("ir-device-detail.ts")
        # The class may survive in a comment explaining its removal;
        # what must not survive is a rule or an element using it.
        assert ".delete-row {" not in text
        assert 'class="delete-row"' not in text

    def test_the_button_is_pinned_not_distributed(self):
        text = _read("ir-device-detail.ts")
        pin = text.split(".footer-actions > .delete-btn {", 1)[1]
        assert "margin-left: auto" in pin.split("}", 1)[0]
        foot = text.split("\n        .footer-actions {", 1)[1]
        assert "space-between" not in foot.split("}", 1)[0]

    def test_the_dead_label_rule_went(self):
        """.add-label was styled and never rendered."""
        assert ".add-label" not in _read("ir-device-detail.ts")


class TestThePerfectFitBanner:
    """The one control that turns a save into a signed claim was a bare
    checkbox under a hairline rule, at the same weight as the form
    labels above it. Nothing marked the boundary between DESCRIBING a
    wig and MAKING A CLAIM about it, and those are different acts.
    """

    def test_it_is_dashed_at_rest_and_solid_when_armed(self):
        text = _read("ir-save-perfect-dialog.ts")
        rest = text.split("\n            .fit-block {", 1)[1].split("}", 1)[0]
        assert "dashed" in rest
        armed = text.split(".fit-block.on {", 1)[1].split("}", 1)[0]
        assert "border-style: solid" in armed

    def test_it_arms_without_a_click(self):
        """Second Fitting v3 punch list item 3 (owner bench,
        2026-08-06): choosing VALIDATE FOR PERFECT FIT at the decision
        window fork IS the arming -- there is no click-to-arm control
        left inside this dialog for a stray click to disarm."""
        text = _read("ir-save-perfect-dialog.ts")
        assert "_onHeadClick" not in text
        assert "_togglePerfect" not in text
        assert "_setPerfect" not in text
        head = text.split('<div class="fit-head">', 1)[1].split(
            "</div>", 1
        )[0]
        assert "@click" not in head

    def test_the_check_line_is_not_a_control(self):
        """The checkbox is gone from this route entirely (spec section
        4) -- the line under `.fit-check` states what is happening, it
        is not something to click, so there is nothing left to guard
        against a bubbled label click."""
        text = _read("ir-save-perfect-dialog.ts")
        block = text.split('<div class="fit-check">', 1)[1].split(
            "</div>", 1
        )[0]
        assert "<input" not in block

    def test_the_gray_limbo_state_is_gone(self):
        """The lattice gate is the only refusal left in this block, and
        it explains why attestation is disabled -- there is no manual
        arm/disarm toggle left for a gray unarmed state to sit under."""
        text = _read("ir-save-perfect-dialog.ts")
        rendering = text.split("private _renderFitting()", 1)[1]
        rendering = rendering.split("\n    private", 1)[0]
        assert "lattice_blocks_attestation" in rendering
        assert "this._armed" in rendering


class TestTheFittingsLineIsADoor:
    """Closes the item parked during v0.9.5. The count was grey text
    under a grey paragraph and the people behind it were unreachable.
    """

    def test_it_opens_the_ledger(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert "ir-claims-ledger" in text
        assert "_ledgerOpen" in text

    def test_the_copy_is_cardinal_not_ordinal(self):
        """The first draft read "you would be the {n}rd person", which
        is right for 3 and wrong for 2, 4 and 21. Fixing it properly
        needs an ordinal plural ruleset tp() does not have, and ja/ru/pl
        have no such construction at all."""
        text = _read("ir-save-perfect-dialog.ts")
        assert "joining_ordinal" not in text
        assert "joining_proven" in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_no_locale_bakes_an_ordinal_suffix(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key, value in data.items():
            if key.startswith("wigs.save.joining_proven"):
                assert "{count}rd" not in value
                assert "{count}th" not in value
                assert "{n}rd" not in value


class TestSavingRefreshesTheDeviceCard:
    """Bug (bench 2026-08-06): after Save as New / Update / Perfect
    Fit succeeds, the device card never refetched, so
    this.device.source_wig_id stayed stale and UPDATE CLOSET WIG kept
    missing on the very next Save to Closet open -- only a hard page
    refresh forced the refetch that made it appear. All three save
    dialogs already dispatch a bubbling, composed "wig-saved"
    CustomEvent on success; the fix wired it to the same _refresh()
    helper every other mutating action in this file already used.

    Bench fix (2026-08-07): a separate diagnosis
    (docs/internal/plans/second-fitting-vanishing-receipts-diagnosis.md)
    found that calling _refresh() straight from "wig-saved" was itself
    why the save receipts never appeared -- the refetch it triggers
    rebuilds this element (and the open dialog inside it) before the
    receipt ever paints. The refresh is now deferred: "wig-saved" only
    records that one is owed, and _closeSaveFlow runs it once the
    dialog is actually closed -- still strictly before the next Save
    to Closet open, which is all this bug's original fix ever needed.
    """

    def test_all_three_save_dialogs_defer_to_close(self):
        text = _read("ir-device-detail.ts")
        assert text.count("@wig-saved=${this._onWigSaved}") == 3
        assert "@wig-saved=${this._refresh}" not in text

    def test_wig_saved_only_sets_the_flag(self):
        handler = _read("ir-device-detail.ts").split(
            "private _onWigSaved = (): void => {", 1
        )[1].split("\n    };", 1)[0]
        assert "this._pendingWigSaved = true;" in handler
        assert "_refresh(" not in handler
        assert "device-changed" not in handler

    def test_close_save_flow_runs_the_deferred_refresh(self):
        text = _read("ir-device-detail.ts")
        close = text.split(
            "private _closeSaveFlow = (): void => {", 1
        )[1].split("\n    };", 1)[0]
        assert "this._pendingWigSaved = false;" in close
        assert "this._refresh();" in close
        # Guarded, not unconditional -- a close with nothing pending
        # (Cancel, a route-window dismiss) must not refetch either.
        assert "if (this._pendingWigSaved)" in close

    def test_the_dialogs_actually_dispatch_what_this_listens_for(self):
        assert 'new CustomEvent("wig-saved"' in _read(
            "ir-save-new-dialog.ts"
        )
        assert 'new CustomEvent("wig-saved"' in _read(
            "ir-save-update-dialog.ts"
        )
        assert 'new CustomEvent("wig-saved"' in _read(
            "ir-save-perfect-dialog.ts"
        )


class TestThePerfectFitExplainerAlignsWithItsLabel:
    """Bench feedback 2026-08-06: the description and the joining box
    under "Make this a perfect fit" sat indented 24px right of the
    label -- a checkbox-row indent convention (skipping past the
    checkbox glyph on the propose/oath rows) that does not apply
    here, since this particular .fit-check is a bare label with no
    checkbox. Flushed left to the label's own edge; the joining box
    widened to fill the freed space."""

    def test_the_gate_and_explainer_are_flush_left(self):
        text = _read("ir-save-perfect-dialog.ts")
        gate = text.split(".fit-gate {", 1)[1].split("}", 1)[0]
        assert "margin: 6px 0 0 0;" in gate
        explainer = text.split(".fit-explainer {", 1)[1].split("}", 1)[0]
        assert "margin: 6px 0 8px 0;" in explainer

    def test_the_joining_box_is_flush_left_and_full_width(self):
        text = _read("ir-save-perfect-dialog.ts")
        block = text.split(".joining {", 1)[1].split("}", 1)[0]
        assert "width: 100%;" in block
        assert "margin: 11px 0 0 0;" in block
        assert "box-sizing: border-box;" in block


class TestTheJoiningBoxIsOneLine:
    """Bench feedback (2026-08-07): "See the fitting it already
    carries" used to be forced onto its own line below the notice
    sentence by ``display: block`` on both spans. Both now fall back
    to inline, so the two run together and wrap as one paragraph."""

    def test_neither_span_forces_its_own_line(self):
        text = _read("ir-save-perfect-dialog.ts")
        j_line = text.split(".joining .j-line {", 1)[1].split("}", 1)[0]
        assert "display: block" not in j_line
        j_see = text.split(".joining .j-see {", 1)[1].split("}", 1)[0]
        assert "display: block" not in j_see
        assert "margin-top" not in j_see


class TestTheSelfCaseJoiningBoxIsFinal:
    """Second Fitting v3 punch list round three, item 11 (completing
    round two): the self case is one box, house amber, no handle --
    it can only ever be your own key."""

    def test_the_self_case_drops_the_handle_param(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert "handle: self.handle" not in text
        assert 'date: self!.date ?? ""' in text
        assert 'class="joining ${isSelf ? "joining-self" : ""}"' in text

    def test_the_self_case_wears_house_amber_not_blue(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert ".joining-self {" in text
        block = text.split(".joining-self {", 1)[1].split("}", 1)[0]
        assert "217, 164, 65" in block

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_drops_the_handle_token(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "{handle}" not in data["wigs.save.joining_self_notice"]


class TestTheRenameHelperNamesTheFile:
    """Second Fitting v3 punch list round three, item 16: terser,
    names the actual file being renamed, not the wig."""

    def test_perfect_dialog_interpolates_the_filename(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert (
            'filename: this._plan?.source_filename ?? ""' in text
        )

    def test_update_dialog_interpolates_the_filename(self):
        text = _read("ir-save-update-dialog.ts")
        assert 'filename: this.plan.source_filename ?? ""' in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_uses_the_filename_token(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "{filename}" in data["wigs.save.rename_wig_warning"]
        assert "{name}" not in data["wigs.save.rename_wig_warning"]


class TestTheUpdateDialogsTwoChipsShowTheDelta:
    """Second Fitting v3 punch list round three, item 17: the wig
    name anchors the top chip in bold house-link blue; the bottom
    chip names the actual remove/add delta instead of a bare
    count."""

    def test_the_top_chip_uses_its_own_key_not_the_shared_one(self):
        text = _read("ir-save-update-dialog.ts")
        graded = text.split("private get _gradedLine()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "supersede.update_fitted_perfect" in graded
        # Perfect-or-nothing (owner ruling 2026-08-07): the "scoped"
        # grade retired, so this getter has only the amber PERFECT FIT
        # line left to give -- there is no second key to keep separate
        # from the shared one any more.
        assert "supersede.fitted_scoped" not in graded

    def test_the_top_chip_name_is_bold_and_blue(self):
        text = _read("ir-save-update-dialog.ts")
        assert text.count("_renderGradedPerfectLine(") == 2
        assert '<b class="replaced-name">${name}</b>' in text

    def test_the_add_side_reads_the_unmatched_device_rows(self):
        text = _read("ir-save-update-dialog.ts")
        added = text.split("private get _addedRowsLine()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "if (!this._diverged) return null;" in added
        assert "!r.matched" in added
        assert "supersede.added" in added

    def test_names_truncate_past_four(self):
        text = _read("ir-save-update-dialog.ts")
        names = text.split("private _formatNames(", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "MAX = 4" in names
        assert "supersede.topup_more" in names

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_added_side_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "supersede.update_fitted_perfect" in data, (
            f"{locale} missing key"
        )
        assert "supersede.added.one" in data, f"{locale} missing key"
        assert "supersede.added.other" in data, f"{locale} missing key"


class TestTheWiglessChipIsGreenNotYellow:
    """Second Fitting v3 punch list round three, item 18: creating a
    wig is information, not danger."""

    def test_the_source_missing_chip_uses_the_wig_icon_not_a_warning(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert '<div class="source-missing-info">' in text
        assert 'import { ICON_WIG } from "./ir-wigs.js";' in text
        chip = text.split(
            '<div class="source-missing-info">', 1
        )[1].split("</div>`", 1)[0]
        assert "ha-svg-icon" in chip
        assert "wigs.save.source_missing" in chip

    def test_the_chip_wears_house_green(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert ".source-missing-info {" in text
        block = text.split(".source-missing-info {", 1)[1].split(
            ".fitted-line {", 1
        )[0]
        assert "79, 158, 90" in block


class TestTheAdoptCopyIsUseCopy:
    """Exit-sweep note 1 (2026-08-16): "Adopt" is fine as internal/
    backend vocabulary (_adopt(), AdoptResult, wigs.adopted, HA's own
    "device is adopted" integration language) but not in copy a person
    reads. These five keys were the flagged holdouts -- the Clipper
    signpost dialog's heading and its two button labels, plus the two
    lines of body copy that explain the fork. English is asserted
    directly; the other nine locales got the same verb-root swap by
    hand (each already had its own "adopt" translation and its own
    established common.use word) but aren't proofread by this suite."""

    def test_the_english_copy_says_use_not_adopt(self):
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        for key in (
            "wigs.adopt",
            "clips.signpost_body",
            "clips.signpost_wig_road",
            "clips.adopt_flat",
            "clips.adopt_wig",
            # Punch list item 2 strays (signpost 3 bench round,
            # 2026-08-17): missing from this list is exactly how they
            # shipped unnoticed the first time.
            "clips.signpost_gone_hint",
            "comb.handoff_adopt",
        ):
            assert "Adopt" not in data[key], f"{key} still says Adopt: {data[key]!r}"
            assert "adopt" not in data[key], f"{key} still says adopt: {data[key]!r}"

    def test_the_stray_adopt_strings_are_gone_in_every_locale(self):
        """Punch list item 2 (signpost 3 bench round, 2026-08-17): the
        specific buggy word each language used, keyed by the two keys
        that slipped through the first adopt->use pass. ja is skipped
        for signpost_gone_hint -- that sentence never said "adopt" in
        Japanese to begin with, nothing to regress there."""
        buggy_words_by_lang = {
            "de": "adoptieren",
            "es": "adoptarla",
            "fr": "adopter",
            "it": "adottarla",
            "nl": "adopteren",
            "pl": "adoptować",
            "pt": "adotá-la",
            "ru": "усыновить",
        }
        for lang, buggy in buggy_words_by_lang.items():
            data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
            assert buggy not in data["clips.signpost_gone_hint"], (
                f"{lang}: clips.signpost_gone_hint still has {buggy!r}: "
                f"{data['clips.signpost_gone_hint']!r}"
            )
        for lang in ("de", "es", "fr", "it", "nl", "pl", "pt", "ru", "zh", "zh-Hant"):
            data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
            assert data["comb.handoff_adopt"].strip(), f"{lang}: comb.handoff_adopt is empty"
        ja_data = json.loads((LOCALES / "ja.json").read_text(encoding="utf-8"))
        assert "導入" not in ja_data["comb.handoff_adopt"], (
            f"ja: comb.handoff_adopt still has 導入 (introduce/adopt): "
            f"{ja_data['comb.handoff_adopt']!r}"
        )


class TestTheSourcePickerTabsAreLive:
    """Track 4 bench gate (2026-08-17, signpost-3-coding-plan.md
    section 3a): the Sniffer/Clipper/Plucker/Remotes tabs in both Add
    dialogs rendered real rows behind a "Preview" flag with Create
    disabled -- the backend they need (promoted_from_unknown_id on
    hair/device/create and hair/trigger-remote/create, Track 2 item 2;
    the trigger-remote/make-device mirror path, Track 2 item 7) had
    already shipped and just was never called from here. These guard
    the wiring, not the backend (websocket_api.py has its own tests)."""

    def test_the_picker_no_longer_renders_a_preview_flag(self):
        text = _read("ir-source-picker.ts")
        assert "preview-tag" not in text
        assert "remotepicker.preview_flag" not in text

    def test_the_picker_rows_are_clickable_not_blanket_inert(self):
        text = _read("ir-source-picker.ts")
        assert 'class="row inert" inert' not in text
        assert '"row-picked"' in text
        assert "private _pick(row: SourcePickRow): void" in text

    def test_the_add_device_dialog_has_no_inert_tab_gate(self):
        text = _read("ir-add-controlled-device-dialog.ts")
        assert "function isInertTab" not in text

    def test_the_add_device_dialog_calls_the_promoted_and_mirror_paths(self):
        text = _read("ir-add-controlled-device-dialog.ts")
        assert "promoted_from_unknown_id: this._pickedSourceRow!.id" in text
        assert "this.api.remoteMakeDevice(" in text

    def test_the_add_remote_dialog_has_no_inert_tab_gate(self):
        text = _read("ir-add-trigger-remote-dialog.ts")
        assert "function isInertTab" not in text

    def test_the_add_remote_dialog_calls_the_promoted_path(self):
        text = _read("ir-add-trigger-remote-dialog.ts")
        assert "promoted_from_unknown_id: this._pickedSourceRow!.id" in text

    @pytest.mark.parametrize("lang", LOCALE_NAMES)
    def test_pick_row_required_lands_in_every_locale(self, lang):
        data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        assert "common.pick_row_required" in data
        assert data["common.pick_row_required"].strip()


class TestTheCompactPanelHeader:
    """Second Fitting v3 punch list round three, item 19: the banner
    image is gone, replaced by a slim left-aligned brand block on the
    content column's own edge, not the viewport corner.

    Signpost 3, second revision (2026-08-15): the brand block moved
    again -- off its own row entirely and into the tab row, shrunk to
    46px and pushed to the row's right end via margin-left: auto, per
    the owner's "not use as much header space... tuck it in next to
    the tabs" follow-up.

    Signpost 3, third revision (2026-08-15): HAIR now sits to the
    LEFT of the mascot (was: mascot then HAIR) with the mascot hard
    against the row's right edge, and the mascot carries its own 5px
    top/bottom margin so it reads as framed rather than floating."""

    def test_the_banner_image_is_gone(self):
        text = _read("ha-panel-ir-devices.ts")
        assert "header-banner" not in text
        assert "hair-header.png" not in text

    def test_the_brand_block_lives_in_the_tab_row(self):
        """Signpost 3, second revision (2026-08-15): the brand block's
        own centered row is gone -- it now sits inside .tab-bar,
        pushed to the row's right end, bottom-aligned with the tab
        labels. See the class docstring addendum."""
        text = _read("ha-panel-ir-devices.ts")
        assert "hair-brand-mark-character.png" in text
        tab_bar_idx = text.index('<div class="tab-bar">')
        mirror_tab_idx = text.index('class="tab mirror-tab', tab_bar_idx)
        brand_block_idx = text.index('<div class="brand-block">', mirror_tab_idx)
        # brand-block markup comes after the last (mirror) tab button,
        # i.e. it is the tab row's last child, not a separate row above it.
        assert tab_bar_idx < mirror_tab_idx < brand_block_idx
        block = text.split(".brand-block {", 1)[1].split("}", 1)[0]
        assert "margin-left: auto" in block

    def test_the_mark_is_46px_tall(self):
        """Signpost 3, second revision (2026-08-15): dropped from 92px
        to 46px (~50%) when the brand block moved into the tab row --
        46px roughly matches a tab button's own rendered height, so
        the two bottom-align onto one visual row."""
        text = _read("ha-panel-ir-devices.ts")
        block = text.split(".brand-mark {", 1)[1].split("}", 1)[0]
        assert "height: 46px" in block

    def test_the_brand_block_has_only_the_mark_left(self):
        """Punch list item 5, owner ruling (signpost 3 bench round,
        2026-08-17): the "HAIR" wordmark is dropped -- the sidebar
        already carries the name, the character carries the identity.
        Supersedes the third revision's brand-name-left-of-mark
        ordering test, which asserted a position for an element that
        no longer exists. See TestPanelHeaderDropsTheWordmark for the
        rest of this item's coverage."""
        text = _read("ha-panel-ir-devices.ts")
        block_start = text.index('<div class="brand-block">')
        block_end = text.index("</div>", block_start)
        block = text[block_start:block_end]
        assert 'class="brand-name"' not in block
        assert 'class="brand-mark"' in block

    def test_the_mark_has_a_5px_buffer(self):
        """Signpost 3, third revision (2026-08-15): the mascot was
        reading as "floating" without its own vertical buffer -- now
        carries an explicit 5px top/bottom margin, independent of the
        tab buttons' own height, so the tab-bar row grows to fit it
        while the tab buttons stay pinned to the divider line."""
        text = _read("ha-panel-ir-devices.ts")
        block = text.split(".brand-mark {", 1)[1].split("}", 1)[0]
        assert "margin: 5px 0" in block

    def test_the_panel_no_longer_renders_a_shared_tagline(self):
        """Signpost 3, third revision (2026-08-15): the tagline row
        moved into each tab's own component (see
        TestTheTabsIntroduceThemselves) -- the panel shell no longer
        renders or styles one itself."""
        text = _read("ha-panel-ir-devices.ts")
        assert ".tab-tagline {" not in text
        assert "_tagline()" not in text
        assert '<div class="tab-bar">' in text



class TestTheTabRowIsOneLine:
    """The tab row slides when the tabs do not fit, whatever the screen's
    width: a docked sidebar leaves the panel less room than that says."""

    @staticmethod
    def _rule(selector: str) -> tuple[str, int]:
        """A rule's body, and how many braces it sits inside."""
        css = _read("ha-panel-ir-devices.ts").split("static styles", 1)[1]
        start = css.index(selector + " {")
        depth = css[:start].count("{") - css[:start].count("}")
        return css[start:].split("{", 1)[1].split("}", 1)[0], depth

    def test_it_slides_at_every_width(self):
        _, top = self._rule(".tab-bar")
        body, depth = self._rule(".tab-scroll")
        assert depth == top, "the sliding row must not sit in a media query"
        assert "overflow-x: auto" in body
        assert "min-width: 0" in body
        assert "flex-wrap: wrap" not in body
        for edge in (".tab-scroll.fade-start", ".tab-scroll.fade-end"):
            assert self._rule(edge)[1] == top

    def test_the_tabs_and_the_mascot_do_not_shrink(self):
        tab, _ = self._rule(".tab-scroll .tab")
        assert "flex: none" in tab
        assert "white-space: nowrap" in tab
        assert "flex: none" in self._rule(".brand-block")[0]

    def test_the_active_tab_follows_a_new_width(self):
        text = _read("ha-panel-ir-devices.ts")
        observer = text.split("new ResizeObserver(", 1)[1].split("});", 1)[0]
        assert "_followTabRowWidth()" in observer
        follow = text.split("private _followTabRowWidth()", 1)[1].split("\n    }", 1)[0]
        assert "if (width === this._tabRowWidth) return;" in follow
        assert "_scrollActiveTabIntoView(true)" in follow


class TestTheTabsIntroduceThemselves:
    """Signpost 3, third follow-up (2026-08-15): every non-Devices tab
    used to show its own name twice -- once in its own icon+title+count
    toolbar, once in the panel's separate all-caps tagline row below
    the tab bar. Owner: "the Sniffer header needs the same treatment
    as the Devices header in that it should be all caps, and then we
    should move the title of the page down to be the description...
    The title of the page should be completely removed, as it will be
    redundant."

    Fourth revision (2026-08-16): the first attempt at this (dropping
    the icon+title, leaving a bare description-only line) was wrong.
    The owner's actual reference is ir-device-list.ts's own Devices/
    Remotes toolbar: icon + uppercase title + count + the description
    running INLINE right after the count (dash-prefixed), all one
    element -- not a separate header row. Sniffer, Clipper, Plucker,
    Closet, and Mirror now mirror that exact pattern, each owning its
    own icon and accent color as before."""

    @pytest.mark.parametrize(
        "filename,old_marker",
        [
            ("ir-signal-monitor.ts", '<span class="title">'),
            ("ir-clips.ts", '<span class="title">'),
            ("ir-pluck.ts", '<span class="title">'),
            ("ir-wigs.ts", '<div class="page-title">'),
            ("ir-mirror.ts", '<div class="tab-head">'),
        ],
    )
    def test_the_old_per_page_title_is_gone(self, filename, old_marker):
        text = _read(filename)
        assert old_marker not in text

    @pytest.mark.parametrize(
        "filename,icon_const,accent",
        [
            ("ir-signal-monitor.ts", "ICON_SIGNAL", "var(--primary-color)"),
            ("ir-clips.ts", "ICON_CLIPPER", "#b87333"),
            ("ir-pluck.ts", "ICON_PLUCK", "#455a64"),
            ("ir-wigs.ts", "ICON_WIG", "var(--wigs-accent)"),
            ("ir-mirror.ts", "ICON_MIRROR", "#607d8b"),
        ],
    )
    def test_every_tab_matches_the_devices_toolbar_pattern(
        self, filename, icon_const, accent
    ):
        """Icon, uppercase title, count, and an inline dash-tagline --
        same anatomy as ir-device-list.ts's own Devices/Remotes
        toolbar, same accent color each tab already wore before this
        round of changes."""
        text = _read(filename)
        assert '<span class="toolbar-title">' in text
        assert f"<ha-svg-icon .path=${{{icon_const}}}></ha-svg-icon>" in text
        assert '<span class="toolbar-count"' in text
        assert '<span class="toolbar-tagline"' in text
        title_css = text.split(".toolbar-title {", 1)[1].split("}", 1)[0]
        assert "text-transform: uppercase" in title_css
        icon_css = text.split(".toolbar-title ha-svg-icon {", 1)[1].split("}", 1)[0]
        assert accent in icon_css

    @pytest.mark.parametrize(
        "filename",
        [
            "ir-signal-monitor.ts",
            "ir-clips.ts",
            "ir-pluck.ts",
            "ir-wigs.ts",
            "ir-mirror.ts",
        ],
    )
    def test_no_tab_has_a_bare_standalone_tagline_row(self, filename):
        """The fourth revision's whole point: the description is part
        of the title element, not a separate row sitting below it."""
        text = _read(filename)
        assert '<div class="tab-tagline">' not in text

    def test_pluck_title_lost_its_hair_prefix(self):
        """pluck.title was "HAIR Plucker" -- the odd one out, since
        sniffer/clips/wigs had their "HAIR " prefix stripped in an
        earlier pass. Left alone it would render "HAIR PLUCKER (...)"
        instead of matching its four siblings."""
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["pluck.title"] == "Plucker"

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    @pytest.mark.parametrize(
        "tagline_key,title_key",
        [
            ("panel.tagline.sniffer", "sniffer.title"),
            ("panel.tagline.clips", "clips.title"),
            ("panel.tagline.mirror", "mirror.title"),
            ("panel.tagline.wigs", "wigs.title"),
        ],
    )
    def test_tagline_strings_no_longer_prefix_their_own_name(
        self, locale, tagline_key, title_key
    ):
        """The composed .tab-tagline line now builds "NAME (count) -
        description" from *.title plus panel.tagline.X in code -- if
        panel.tagline.X still carried its own "Name - " prefix the
        name would render twice."""
        data = json.loads((LOCALES / f"{locale}.json").read_text(encoding="utf-8"))
        name = data[title_key]
        tagline = data[tagline_key]
        assert not tagline.startswith(f"{name} - ")


class TestTheCombReportAnchorsNearCenter:
    """Second Fitting v3 punch list round three, item 20: the top
    edge itself moves to a computed near-center instead of a flat
    5vh, with a documented TYPICAL REPORT HEIGHT constant and a
    mobile-safe dvh repeat."""

    def test_the_padding_is_computed_not_flat(self):
        text = _read("ir-comb-report.ts")
        assert "padding: 5vh 0;" not in text
        overlay = text.split(".overlay {", 1)[1].split("}", 1)[0]
        assert "max(6vh, calc((100vh - 620px) / 2))" in overlay
        assert "max(6vh, calc((100dvh - 620px) / 2))" in overlay
        assert "padding-bottom: 6vh;" in overlay

    def test_the_constant_is_documented(self):
        text = _read("ir-comb-report.ts")
        assert "TYPICAL REPORT HEIGHT" in text

    def test_the_top_anchoring_rationale_survives(self):
        """The two-paint growth and tall-report scroll reasoning from
        the 2026-08-03 bench stays -- only the anchor position
        moved."""
        text = _read("ir-comb-report.ts")
        assert "TOP-ANCHORED, not centred" in text
        assert "align-items: flex-start" in text


class TestTheLedgerClearsTheTopLayer:
    """The door opened and nothing appeared to happen.

    As of HA 2026.7 <ha-dialog> wraps <wa-dialog>, which opens a real
    <dialog> with showModal(). That promotes it to the browser's TOP
    LAYER, which sits above the entire z-index scale and makes
    everything outside it inert. The ledger's overlay carried
    z-index 100 from the shared dialog styles and was both invisible
    and unclickable behind the save dialog (bench 2026-08-03).

    Only another modal dialog stacks above a modal dialog, so the
    ledger opens one of its own. Verified in the live frontend: with a
    modal ha-dialog open, the element at the viewport centre is the
    ledger.
    """

    def test_the_ledger_opens_a_native_modal(self):
        text = _read("ir-claims-ledger.ts")
        assert "showModal()" in text
        assert "<dialog" in text

    def test_the_carrier_keeps_the_panel_cosmetics(self):
        """The native element buys the top layer and draws nothing:
        every visible pixel still comes from .overlay and .dialog, so
        the ledger matches the panel's other pop-ups."""
        text = _read("ir-claims-ledger.ts")
        assert "dialog.top-layer" in text
        assert "dialog.top-layer::backdrop" in text
        assert 'class="overlay"' in text

    def test_escape_and_the_backdrop_close_it(self):
        """A native dialog closes itself on Escape without telling the
        parent, which would leave _ledgerOpen true and the door dead."""
        text = _read("ir-claims-ledger.ts")
        assert "@cancel=" in text

    def test_the_checklist_does_not_touch_the_door(self):
        """Two bordered objects butted together read as one control."""
        text = _read("ir-save-perfect-dialog.ts")
        assert ".fit-head + .fit-list" in text


class TestClosingTheLedgerKeepsTheSaveDialog:
    """One event name, two owners, one level apart.

    The device page mounts <ir-save-perfect-dialog @closed=...> and unmounts
    it on that event. The save dialog mounts <ir-claims-ledger
    @closed=...> and does the same. A COMPOSED event crosses shadow
    boundaries, so closing the ledger reached the device page as well
    and took the half-filled save form down with it (bench 2026-08-03).
    """

    def test_the_ledger_close_does_not_escape_its_shadow_root(self):
        text = _read("ir-claims-ledger.ts")
        assert 'new CustomEvent("closed", { bubbles: true, composed: false })' in (
            " ".join(text.split())
        )

    def test_both_owners_still_listen_for_the_same_name(self):
        """If either handler is ever renamed, the pairing this test
        protects stops existing and the assertion should be revisited
        rather than deleted."""
        assert "@closed=" in _read("ir-save-perfect-dialog.ts")
        assert "@closed=" in _read("ir-device-detail.ts")


class TestTheLedgerRowIsABox:
    """The alias and its verdict came apart on the bench.

    The row list was a three-column grid and each row rendered two
    cells, because the third column existed for the orphan note that
    most rows do not have. Every row therefore started one column
    further along than the last. A row that owns its own children
    cannot drift however many of them it has.
    """

    def test_the_row_is_no_longer_loose_cells(self):
        text = _read("ir-claims-ledger.ts")
        rows = text.split(".rows {", 1)[1]
        assert "display: contents" not in rows
        assert "grid-template-columns: 1fr 1fr" in rows

    def test_the_row_carries_a_leader_to_its_verdict(self):
        """A short alias and a long verdict with a hole between them
        read as two unrelated words."""
        text = _read("ir-claims-ledger.ts")
        assert 'class="leader"' in text
        assert ".leader {" in text

    def test_it_falls_to_one_column_when_narrow(self):
        text = _read("ir-claims-ledger.ts")
        assert "max-width: 560px" in text


class TestEveryFittingIsADisclosure:
    """A wig that travels collects fittings, and four people at twelve
    rows each is a wall. The closed head keeps who, signature, tier and
    counts, which is everything anybody scans a ledger for; opening it
    is what buys the row by row detail.
    """

    def test_the_head_is_a_button_not_a_div(self):
        """A chevron alone is a 15px target beside 500px of dead text
        that looks just as pressable."""
        text = _read("ir-claims-ledger.ts")
        assert 'class="ehead"' in text
        assert "aria-expanded=" in text

    def test_a_lone_fitting_opens_itself(self):
        """One collapsed row is a chevron hiding the whole dialog."""
        text = " ".join(_read("ir-claims-ledger.ts").split())
        assert "if (entries.length === 1) return new Set([0]);" in text

    def test_your_own_fitting_is_the_one_that_opens(self):
        text = " ".join(_read("ir-claims-ledger.ts").split())
        assert "entries.findIndex((e) => e.mine)" in text

    def test_opening_one_does_not_shut_another(self):
        """Free rather than accordion: the question people bring here is
        who disagreed with whom about which row, and that needs two
        entries on screen at once."""
        text = " ".join(_read("ir-claims-ledger.ts").split())
        assert "_flip(this._open, index)" in text

    def test_the_row_cap_rose_with_the_pairing(self):
        """Two rows per line, so 24 is twelve lines. It was 6 when the
        rows ran one per line."""
        text = _read("ir-claims-ledger.ts")
        assert "const PREVIEW_ROWS = 24;" in text

    def test_show_all_uses_the_plural_helper(self):
        """claims.show_all only exists as .one and .other, so the plain
        t() call it used to make could never resolve."""
        text = _read("ir-claims-ledger.ts")
        assert 'tp("claims.show_all"' in text
        assert 't("claims.show_all"' not in text


class TestEmittersShowSelectionAndHealth:
    """Selection on the pill, health on the dot (ember, 2026-10-19).

    Rewritten from TestEmittersHaveThreeStates. That class pinned the
    old picker: health shown only for an assigned emitter, in amber,
    through a DEAD_STATES set and three "picker.state_*" words. The
    point it made still stands, and is why this class keeps its place:
    HA knows which emitters are unreachable, device_manager skips them
    at send time, and a picker that throws that away can list a blaster
    unplugged for a week with nothing on screen to say so. What changed
    is the model: every chip shows health, selected or not, and offline
    is ember (owner, 2026-10-18 and 2026-10-19).
    """

    def test_the_picker_reads_health_from_the_shared_rule(self):
        options = " ".join(_read("emitter-options.ts").split())
        assert "available: isEntityOnline(states, entityId)," in options
        assert "DEAD_STATES" not in options
        assert "DEAD_STATES" not in _read("ir-emitter-picker.ts")
        # GH #83: "unknown" means never-used, not down. The one rule
        # names only "unavailable", and a missing state.
        rule = _read("entity-health.ts")
        body = rule.split("export function isEntityOnline", 1)[1].split("\n}", 1)[0]
        assert "if (!st) return false;" in body
        assert 'return st.state !== "unavailable";' in body
        assert '"unknown"' not in body

    def test_every_chip_shows_health_selected_or_not(self):
        """The old picker said nothing about an unassigned emitter that
        was down. The new one shows the ring whether or not it is
        assigned; only the alarm is kept for the assigned case."""
        text = " ".join(_read("ir-emitter-picker.ts").split())
        assert "const down = on && !em.available;" not in text
        assert "const cls = healthChipClass(on, em.available);" in text
        assert '<span class="dot ${healthDotClass(em.available)}"></span>' in text

    def test_the_state_word_is_not_printed_beside_the_name(self):
        """The dot is the state. A word spelled out beside every chip
        turns a row of three emitters into a row of six things to read,
        which is the opposite of what the capsule is for."""
        text = _read("ir-emitter-picker.ts")
        assert 'class="st"' not in text
        # It still reaches anyone who needs it: "{name}, online, selected".
        assert "const word = healthPhrase(em.available, on, t);" in text
        # Plus a transmitter's fit note, when it has one (RF send round).
        assert 'aria-label="${em.name}, ${said}"' in text
        assert "title=" in text

    def test_no_amber_on_an_emitter_chip(self):
        """Amber read as "attention", the same gold family the Listen
        chip uses for "ready". The down state is ember now."""
        for name in ("ir-emitter-picker.ts", "ir-header-chip-styles.ts"):
            text = _read(name)
            assert "217, 164, 65" not in text, name
            assert "#d9a441" not in text, name
            assert "#e8dcc2" not in text, name

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_health_words(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key in (
            "common.online",
            "common.offline",
            "common.selected",
            "common.not_selected",
            "devlist.offline_label",
            "devlist.offline_title",
            "listen.offline_title",
        ):
            assert key in data, f"{locale} missing {key}"

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_the_old_state_words_are_retired(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key in (
            "picker.state_on",
            "picker.state_off",
            "picker.state_unavailable",
        ):
            assert key not in data, f"{locale} still carries {key}"

    def test_nothing_reads_the_old_state_words(self):
        for path in sorted(SRC.glob("*.ts")):
            assert "picker.state_" not in path.read_text(encoding="utf-8"), path.name

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_the_dropdown_keys_are_gone(self, locale):
        """There is no dropdown to add from and no all-selected state,
        because every emitter is always on screen. The broadcast note
        went with them: the rule is true, but a permanent line of prose
        under a control nobody asked a question of is furniture."""
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "picker.add_emitter" not in data
        assert "picker.all_emitters_selected" not in data
        assert "picker.broadcast_note" not in data


class TestTheMetadataRowIsTwoColumns:
    """An 80px column reserved for two words, with the controls left
    floating in what remained. Each control gets the full width of its
    own column.

    Owner ruling 2026-08-15: Type is the exception -- its label now
    sits beside its control on one line (matching
    ir-header-chip-group.ts's own label style) instead of stacked
    above it, and its column is sized to content (max-content) instead
    of a flat 200px, so it stops looking oversized next to short
    values and reclaims width for Emitters.

    Punch list item 9 (2026-08-16) retired the metadata ROW itself:
    Type, the chip groups and the gear all moved into the single header
    block above, so there are no columns left to size. The two rulings
    this class exists for outlived the row -- no fixed label gutter, and
    Type's label beside its control rather than stacked above it -- so
    the class stays, pointed at where they live now. The header's own
    layout is guarded by TestHeaderPinLayout at the end of this file.
    """

    def test_the_label_gutter_is_gone(self):
        text = _read("ir-device-detail.ts")
        assert "grid-template-columns: 80px 1fr" not in text
        assert ".meta-label" not in text
        assert ".meta-value" not in text

    def test_the_picker_gets_its_label_back(self):
        """It was suppressed because the gutter already carried one.
        There is no gutter."""
        assert "--picker-label-display: none" not in _read(
            "ir-device-detail.ts"
        )

    def test_type_no_longer_competes_with_emitters_for_width(self):
        """The 2026-08-15 answer was a max-content grid column, so Type
        stopped looking oversized beside a short value like "Fan" while
        Emitters took the rest of the row.

        SUPERSEDED by punch list item 9 (header-pin-layout-handoff.md):
        the grid is gone and Type moved under the name, inside the title
        block, on the grounds that Type is a property of the device
        rather than a hardware picker like Emitters and Pinned. Nothing
        competes for that width any more, so the sizing rule has nothing
        left to size. What still has to hold is that neither the grid
        nor its old fixed label gutter comes back."""
        text = _read("ir-device-detail.ts")
        assert "grid-template-columns" not in text
        assert '<div class="device-meta">' not in text

    def test_the_label_sits_beside_its_control(self):
        """Owner ruling 2026-08-15: Type used to stack its label above
        the dropdown; it's inline now, one line, colon baked into the
        locale string the same way hdrchips.emitters_label carries its
        own -- so this checks the flex row, not just the selector's
        continued existence. Still true after item 9 moved the row under
        the name; the row's align-self went with the grid that needed
        it."""
        text = _read("ir-device-detail.ts")
        assert 'class="sl"' in text and ".stack .sl {" in text
        assert ".stack {" in text
        stack = text.split(".stack {", 1)[1].split("}", 1)[0]
        assert "display: flex;" in stack
        assert "align-items: center;" in stack
        picker = _read("ir-emitter-picker.ts")
        assert "<label>" in picker
        assert 'class="capsule"' not in picker

    def test_the_columns_stack_when_narrow(self):
        text = _read("ir-device-detail.ts")
        assert "max-width: 700px" in text

    def test_the_toggle_kept_the_event_contract(self):
        """Add and remove collapsed into one toggle, but the event the
        three embedding dialogs listen for is byte-identical, which is
        why none of them needed touching."""
        text = _read("ir-emitter-picker.ts")
        assert 'new CustomEvent("emitters-changed"' in text
        assert "_onAdd" not in text and "_onRemove" not in text


class TestTheCombReportLeadsWithConsequence:
    """It used to group by check class and give every class an identical
    card, which is the backend's ordering rendered faithfully and made a
    wig with nine cosmetic artefacts look exactly as alarming as one
    carrying a code that answers a press and sets the wrong state. The
    ranking existed; it was not visible in the first two seconds, which
    is the only part most people read.
    """

    def test_every_suspect_class_has_a_bucket(self):
        """A class with no bucket renders NOWHERE AT ALL, so a check
        added server-side must fail here until the frontend places it.
        That is the point of reading the backend's own tuple."""
        from custom_components.hair.wig_comb import (
            ADVISORY_CHECKS,
            SEVERITY_ORDER,
        )

        block = _read("ir-comb-report.ts").split("const CONSEQUENCE", 1)[1]
        block = block.split("};", 1)[0]
        for check in SEVERITY_ORDER:
            if check in ADVISORY_CHECKS:
                continue
            assert check in block, check

    def test_the_buckets_are_worst_first(self):
        text = _read("ir-comb-report.ts")
        assert 'BUCKETS = ["wrong", "ignored", "cosmetic"]' in text

    def test_an_empty_bucket_is_omitted_not_shown_at_zero(self):
        """A card reading "0 will do the wrong thing" is reassurance
        wearing the costume of a warning."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "if (classes.length) out.push([bucket, classes]);" in text

    def test_the_tally_carries_a_denominator(self):
        """48 findings is catastrophic on a seven-button remote and
        unremarkable on a 288-cell lattice, and it is the same 48."""
        text = _read("ir-comb-report.ts")
        assert "comb.tally" in text
        assert "private get _total()" in text

    def test_the_tally_is_what_the_buckets_add_up_to(self):
        """It is deliberately NOT report.suspects. duplicate-labels is
        advisory server-side so it never counts as a suspect, a correct
        call, but it still earns a cosmetic bucket here. A report that
        lists a finding and leaves it out of its own total is arguing
        with itself in front of the reader."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "const total = this._flagged(buckets);" in text
        assert "this._report.suspects" not in text

    def test_the_classes_inside_a_bucket_still_use_the_backend_order(self):
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "SEVERITY_ORDER.filter(" in text


class TestTheCombReportOpensOnAChevron:
    """Today every group gets a Show all whether it has three findings
    or twenty-two, and opening one closes nothing but reveals the same
    sentence printed nineteen times."""

    def test_a_single_finding_gets_no_chevron(self):
        """Its summary line already IS the finding. There is nothing
        behind the chevron to show."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "const openable = findings.length > 1;" in text

    def test_several_classes_can_be_open_at_once(self):
        """Comparing frame shape against malformed frame should not
        mean shutting one of them."""
        text = _read("ir-comb-report.ts")
        assert "_expanded = new Set<string>()" in text

    def test_the_whole_row_is_the_target(self):
        """Not a 16px chevron beside 500px of text that looks just as
        pressable."""
        text = _read("ir-comb-report.ts")
        assert ".srow.can {" in text
        assert "cursor: pointer" in text.split(".srow.can {", 1)[1]

    def test_the_retired_preview_keys_are_gone(self):
        text = _read("ir-comb-report.ts")
        assert "comb.show_all" not in text
        assert "comb.showing" not in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_no_locale_still_carries_them(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "comb.show_all" not in data
        assert "comb.showing" not in data


class TestFindingsGroupByDiagnosis:
    """Frame shape on the Samsung has twenty-two findings and two facts
    in it: nineteen codes send one burst pair too many, three send two
    too many. Printing the same sentence nineteen times was never
    nineteen facts.
    """

    def test_the_key_is_an_array_not_a_concatenation(self):
        """Joining the message key and the params with a separator
        means picking a character that cannot appear in either, and
        getting that wrong silently merges two different facts."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "JSON.stringify([f.message, sorted])" in text

    def test_param_keys_are_sorted(self):
        """JSON.stringify follows insertion order, and two findings
        carrying the same params in a different order are the same
        fact."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "Object.keys(params) .sort()" in text or (
            "Object.keys(params).sort()" in text
        )

    def test_row_identity_never_rides_in_params(self):
        """The whole merge depends on it: identity lives in Finding.keys
        and params carries only the diagnostic substitutions. If a check
        ever puts a row key in params, every finding becomes its own
        group and this degrades silently rather than loudly."""
        src = (
            Path(__file__).parent.parent / "wig_comb.py"
        ).read_text(encoding="utf-8")
        for line in src.splitlines():
            if "params={" in line or "params = {" in line:
                assert "keys" not in line.split("params", 1)[1], line


class TestTheCombReportHandsOff:
    """The footer says only a fitting proves them ON THE DEVICE. The
    handoff is the way to the device, so the two read as one thought.
    It is also the only place the panel says that a comb suspect
    surfaces as an ordinary command row wearing a comb glyph, which is
    the thing nobody would guess.
    """

    def test_it_can_reach_the_device(self):
        text = _read("ir-comb-report.ts")
        assert "navigate-device" in text

    def test_the_navigate_event_matches_the_existing_contract(self):
        """A bare device_id detail, the same shape ir-wigs already
        dispatches and the panel already handles. Zero new plumbing."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert "detail: device.device_id," in text

    def test_the_adopt_offer_reaches_the_closets_own_dialog(self):
        """One adopt path, not two."""
        assert "adopt-wig" in _read("ir-comb-report.ts")
        assert "@adopt-wig=" in _read("ir-wigs.ts")

    def test_a_clean_comb_offers_nothing(self):
        """There is nothing to go and fix."""
        text = " ".join(_read("ir-comb-report.ts").split())
        assert (
            "if (!this._report || !this._buckets().length) return nothing;"
            in text
        )

    def test_the_glyph_appears_once_and_it_is_in_the_explainer(self):
        """It used to decorate a heading that already says Combing."""
        text = _read("ir-comb-report.ts")
        assert "combmark" not in text
        assert 'class="explain"' in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_new_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key in (
            "comb.explain_lead",
            "comb.explain_lint",
            "comb.tally",
            "comb.bucket_wrong",
            "comb.bucket_ignored",
            "comb.bucket_cosmetic",
            "comb.sev_wrong",
            "comb.sev_ignored",
            "comb.sev_cosmetic",
            "comb.handoff_adopt",
            "comb.handoff_adopt_body",
            "comb.handoff_open_body",
            "comb.open_device",
        ):
            assert key in data, f"{locale} missing {key}"

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_the_lead_keeps_its_placeholder(self, locale):
        """The render splits on {lint} to bold the joke. A translation
        that drops it loses the bold and half the sentence."""
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "{lint}" in data["comb.explain_lead"], locale


class TestDownloadsCarryTheTier:
    """The download filename now comes from the SERVER, composed from the
    wig's own fields (v0.9.7 Second Fitting). The client no longer builds
    a name at all: ``_tieredFilename`` is gone and ``_download`` uses the
    server's ``download_filename`` verbatim. A row and a filename still
    can never disagree, because both read the same claims -- and the
    dotted suffix that failed the shop's upload is gone with the client
    composer. The field-derived naming logic is proven against the pure
    function in test_supersession.py."""

    def test_the_client_no_longer_composes_a_name(self):
        text = _read("ir-wigs.ts")
        assert "_tieredFilename" not in text
        # The dotted suffixes went with it.
        assert '".perfect-fit"' not in text
        assert '".fitted"' not in text

    def test_the_download_uses_the_server_name(self):
        text = _read("ir-wigs.ts")
        download = text.split("private async _download(", 1)[1]
        download = download.split("private async _downloadLibrary", 1)[0]
        assert "download_filename" in download
        assert "_tieredFilename" not in download


class TestTheLegacyDropIsAnnounced:
    """Import sets pre-claims fittings aside (hard rule 6) and the
    backend has always reported the count; the receipt now says it.
    A drop nobody is told about reads as silent data loss to the one
    person it happens to."""

    def test_the_receipt_counts_dropped_fittings(self):
        text = _read("ir-wigs.ts")
        assert "dropped_fittings" in text
        assert "wigs.upload_dropped_fittings" in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_notice(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "wigs.upload_dropped_fittings.one" in data, locale
        assert "wigs.upload_dropped_fittings.other" in data, locale


class TestTheChecklistLearnsWhatChanged:
    """Second Fitting amendment v2 (owner-ruled on the bench
    2026-08-04), replacing the v0.9.7 device-only-row guard this class
    used to pin. The owner's ruling on missing rows was "option 2,
    deliberately": a wig row the device no longer covers always
    diverges the save to SUCCESSION now, never feeding a per-row
    exclusion picker. The verb stops being a toggle the person sets and
    becomes something ``build_save_plan`` derives from digest
    divergence, proven server-side in test_supersession /
    test_ws_wig_save; this class pins what the dialog does with that
    derived variant. The retirement is the point as much as the
    addition: the marker chip, its note, the nudge, and the Save-as-new
    toggle they pointed at all leave with this ruling, so half of what
    follows asserts they are GONE, not just that something replaced
    them.
    """

    def test_the_old_exclusion_picker_is_gone(self):
        text = _read("ir-save-perfect-dialog.ts")
        for dead in (
            "_isDeviceOnly",
            "_renderDeviceOnlyRow",
            "_renderNudge",
            "_saveAsNew",
            "_confirmNew",
            "device-only",
            "nudge-line",
        ):
            assert dead not in text, dead

    def test_the_verb_is_derived_not_sent(self):
        """The perfect-fit dialog still never tells the server which
        verb it is -- ``build_save_plan`` derives CREATE / UPDATE /
        SUCCESSION from the device's own digests there, so a stale
        dialog cannot steer a save down a verb the device has
        outgrown. Second Fitting v3 punch list item 2 carves out
        exactly one exception at the wire level: Save As New sends
        `mode: "create"` to force a mint regardless of the derivation,
        since choosing that route IS the signal -- but the field is
        typed to the single literal "create", not a general verb the
        caller could otherwise steer with."""
        text = _read("ir-save-perfect-dialog.ts")
        assert 'this._plan?.variant === "succession"' in text
        save_device = text.split("private async _saveDevice()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "mode:" not in save_device
        # Scoped to the wigsSave payload: matrixSend has its own
        # unrelated "mode" (an HVAC mode string), elsewhere in this
        # file, that a bare substring check would false-match.
        wigs_save_payload = _read("api.ts").split(
            "wigsSave(payload: {", 1
        )[1].split("}): Promise<SaveResult>", 1)[0]
        assert 'mode?: "create";' in wigs_save_payload
        assert "mode?: string" not in wigs_save_payload

    def test_missing_rows_always_diverge_now(self):
        """Owner ruling on missing rows, option 2: no per-row
        disposition, no memory needed -- a missing row is a removal,
        full stop."""
        text = _read("ir-save-perfect-dialog.ts")
        assert "SavePlanMissingRow" in text
        assert "_renderRemovalRow" in text

    def test_the_changes_section_titles_the_delta(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert "wigs.save.changes_title" in text
        assert "changes-divider" in text

    def test_additions_are_ordinary_attestable_rows(self):
        """An addition is a command on the device with no row in the
        source wig. Second Fitting amendment v2: it travels in the
        successor and attests exactly like a matched row -- it is
        never excluded from the perfect-fit denominator the way the
        retired device-only treatment excluded it.

        The "+" delta-mark that used to draw on an addition row
        retired 2026-08-08 (owner feedback: it and the unchecked
        row's strikethrough both read as "this was removed," which is
        backwards for a row nobody has attested yet). `isAddition`
        itself stays -- it still gates the "addition" row class --
        the glyph is what's gone."""
        text = _read("ir-save-perfect-dialog.ts")
        assert "isAddition" in text
        assert "delta-mark add" not in text
        # No filter narrows attestableRows below allRows any more.
        attestable = text.split(
            "private get _attestableRows()", 1
        )[1].split("\n    private", 1)[0]
        assert "filter" not in attestable

    def test_removals_are_struck_and_cannot_be_checked(self):
        """A removal renders for column rhythm but the checkbox is
        DISABLED -- nobody can vouch for a command that is not there
        -- and there is no TEST, since there is nothing on the device
        left to send."""
        text = _read("ir-save-perfect-dialog.ts")
        block = text.split("private _renderRemovalRow", 1)[1].split(
            "\n    private", 1
        )[0]
        assert 'type="checkbox" disabled' in block
        assert "ir-test-button" not in block
        assert "delta-mark remove" in block
        assert "wigs.save.row_leaves_wig" in block

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_changes_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "wigs.save.changes_title" in data, locale
        assert "wigs.save.row_leaves_wig" in data, locale

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_no_locale_still_carries_the_retired_keys(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for dead in (
            "wigs.save.save_as_new",
            "wigs.save.row_not_in_wig",
            "wigs.save.row_not_in_wig_note",
            "wigs.save.back_to_saved",
            "wigs.save.new_confirm_heading",
            "wigs.save.new_confirm_body",
            "wigs.save.new_confirm_yes",
        ):
            assert dead not in data, f"{locale} still has {dead}"
        assert not any(
            k.startswith("wigs.save.not_in_wig_nudge") for k in data
        ), locale


class TestSupersedeDialog:
    """v0.9.7 Second Fitting: the drop bar's replace-flow invitation --
    an arriving Wig that names a local ancestor. Second Fitting v3,
    Commit 5 retires this component's other caller (Save as new's
    self-supersession confirm): a diverged, sourced Perfect Fit save
    now mints its successor and retires the ancestor in the same
    write, so there is no second decision dialog left to open. The
    component itself, and everything below, still describes the drop
    bar exactly as before.

    Two states off one block: friendly when the local copy carries
    forward whole, guarded when it holds a row the successor lacks. The
    guard informs; REPLACE stays the primary either way (owner ruling
    2026-08-03: unfilled in the guarded state, never demoted out of the
    slot).
    """

    def test_the_drop_bar_hosts_the_component(self):
        """Second Fitting v3, Commit 5: the self-supersession caller
        (Save as new's post-save confirm) retired, so the drop bar is
        this component's only remaining live caller."""
        assert 'import "./ir-supersede-dialog.js"' in _read("ir-wigs.ts")
        assert "<ir-supersede-dialog" in _read("ir-wigs.ts")

    def test_the_state_is_derived_from_the_block_not_a_flag(self):
        """friendly vs guarded is a fact about the data -- whether the
        local copy loses a row -- not a mode the host sets. A boolean the
        caller passes could disagree with lost_digests; the derived
        getter cannot."""
        text = _read("ir-supersede-dialog.ts")
        assert "private get _guarded()" in text
        assert "lost_digests?.length" in text

    def test_the_friendly_state_reads_as_an_invitation(self):
        text = _read("ir-supersede-dialog.ts")
        assert "supersede.carried_all" in text

    def test_the_guarded_state_names_what_is_lost_in_amber(self):
        """Amber, and only here: the one place a row does not carry."""
        text = _read("ir-supersede-dialog.ts")
        assert "supersede.lost" in text
        assert ".lost-callout" in text

    def test_replace_keeps_the_primary_slot_when_guarded(self):
        """Owner ruling 2026-08-03: the guard informs, it does not
        demote. REPLACE is one button with a modifier class -- not a
        second button, not a reordering of the action row -- and it goes
        unfilled rather than trading places with KEEP BOTH."""
        joined = " ".join(_read("ir-supersede-dialog.ts").split())
        assert 'replace ${this._guarded' in joined
        guarded = _read("ir-supersede-dialog.ts").split(
            ".replace.guarded {", 1
        )[1].split("}", 1)[0]
        assert "background: none" in guarded

    def test_replace_is_disabled_until_the_host_answers(self):
        """The host re-verifies the pair server-side; REPLACE waits on
        that call. A second press mid-flight would fire a second
        supersede against a file the first already deleted."""
        text = _read("ir-supersede-dialog.ts")
        assert "?disabled=${this._busy}" in text
        replace = text.split("private _replace()", 1)[1].split(
            "private ", 1
        )[0]
        assert "if (this._busy) return;" in replace
        assert "this._busy = true;" in replace

    def test_keep_both_sends_no_supersede_call(self):
        """KEEP BOTH is the null action: both files stand, nothing is
        deleted or relinked. The doorway's handler may not reach the
        supersede endpoint."""
        wigs = _read("ir-wigs.ts")
        kb = wigs.split("private _onSupersedeKeepBoth", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "wigsSupersede" not in kb

    def test_replace_is_the_call_the_doorway_makes(self):
        """REPLACE's handler reaches the endpoint, so the button is
        wired, not inert."""
        wigs = _read("ir-wigs.ts")
        rep = wigs.split("private async _onSupersedeReplace", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "this.api.wigsSupersede(" in rep

    def test_the_top_up_choices_default_on(self):
        """A device that came from the ancestor should follow by
        default; the checkboxes let the fitter opt a device out, not have
        to opt every one in."""
        seed = _read("ir-supersede-dialog.ts").split("updated()", 1)[1].split(
            "}", 1
        )[0]
        assert "new Set(this.block.devices.map" in seed

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_supersede_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key in (
            "supersede.title",
            "supersede.body",
            "supersede.carried_all",
            "supersede.refit_note",
            "supersede.replace",
            "supersede.keep_both",
            "supersede.receipt_replaced",
            "supersede.receipt_kept",
            # Amendment v2 section 2.
            "supersede.receipt_cancelled",
            "supersede.topup_names",
            "supersede.topup_none",
            "supersede.list_and",
            "supersede.fitted_perfect",
            # Second Fitting v3 punch list round three, item 17: the
            # Update dialog's own top-chip key, not the drop-bar
            # import confirm's shared supersede.fitted_perfect above.
            "supersede.update_fitted_perfect",
            # Amendment v2 section 3: the reverse-direction import check.
            "supersede.reverse_title",
            "supersede.reverse_message",
            "supersede.reverse_import_anyway",
        ):
            assert key in data, f"{locale} missing {key}"
        for key in (
            "supersede.lost",
            # Second Fitting v3 punch list round three, item 17: the
            # add side of the same delta supersede.lost names for
            # removals.
            "supersede.added",
            "supersede.device_follows",
            # Amendment v2 section 2: names, not counts -- the old
            # count-only "supersede.topup" pair retires with it.
            "supersede.topup_more",
            # supersede.fitted_scoped retired with the fitted tier
            # itself (perfect-or-nothing, owner ruling 2026-08-07): an
            # incomplete ancestor grades as no state at all now, so
            # there is no second, "scoped" line left to translate.
        ):
            assert f"{key}.one" in data, f"{locale} missing {key}.one"
            assert f"{key}.other" in data, f"{locale} missing {key}.other"
        assert "supersede.topup.one" not in data, locale
        assert "supersede.topup.other" not in data, locale
        assert "supersede.fitted_scoped.one" not in data, locale
        assert "supersede.fitted_scoped.other" not in data, locale

    def test_cancel_is_the_drop_bar_doorways_own_button(self):
        """Owner ruling: "Cancel means undo this import." The
        self-supersession caller this component used to also serve
        (Save as new's now-retired confirm, Second Fitting v3 Commit 5)
        is gone, and with it the only reason CANCEL was ever
        conditional (Commit 6) -- it renders unconditionally now."""
        dialog = _read("ir-supersede-dialog.ts")
        assert "cancel-import" in dialog
        assert "private _cancel()" in dialog
        actions = dialog.split('<div class="dialog-actions">', 1)[1].split(
            "</div>", 1
        )[0]
        assert "this.self" not in actions
        assert "@click=${this._cancel}" in actions
        assert "common.cancel" in actions

    def test_cancel_deletes_the_arrival_and_receipts_it(self):
        """CANCEL is not Keep Both with extra steps -- it undoes the
        import outright, so the just-written file goes away."""
        wigs = _read("ir-wigs.ts")
        assert "@cancel-import=${this._onSupersedeCancelImport}" in wigs
        handler = wigs.split(
            "private async _onSupersedeCancelImport", 1
        )[1].split("\n    private", 1)[0]
        assert "this.api.wigsDelete(s.newFilename)" in handler
        assert "supersede.receipt_cancelled" in handler

    def test_cancel_guards_against_a_second_press(self):
        """Mirrors REPLACE's own guard: the host call is in flight once,
        never twice."""
        cancel = _read("ir-supersede-dialog.ts").split(
            "private _cancel()", 1
        )[1].split("\n    private", 1)[0]
        assert "if (this._busy) return;" in cancel
        assert "this._busy = true;" in cancel

    def test_top_up_names_the_missing_commands_not_just_counts(self):
        """Amendment v2 section 2: "Add Timer and Breeze Mode to
        {device}", not a bare count -- the old ``missing_commands``
        pluralization is gone from the row."""
        text = _read("ir-supersede-dialog.ts")
        assert "d.missing_aliases" in text
        assert "supersede.topup_names" in text
        assert "supersede.topup_none" in text
        assert '"supersede.topup"' not in text
        names = text.split("private _formatNames", 1)[1].split(
            "\n    render()", 1
        )[0]
        assert "MAX = 4" in names
        assert "supersede.topup_more" in names

    def test_the_graded_ceremony_reads_old_fittings(self):
        """Amendment v2 section 2: no claims is light (nothing extra
        renders); a PERFECT FIT gets the amber-family weight of a lost
        row.

        Two branches again (two names, ruled 2026-09-16). Between
        2026-08-07 and that ruling there was one: an ancestor whose
        fitting covered part of itself graded as no state at all, so
        replacing it said nothing. It says something now -- somebody's
        work on their own hardware is retiring with the file -- at the
        informational weight .follows wears, not the amber one. The
        wording is new with the key: "scoped" is not coming back, and
        neither is the .fitted-line class it rendered under.
        """
        text = _read("ir-supersede-dialog.ts")
        assert "block?.old_fittings" in text
        assert "supersede.fitted_scoped" not in text
        assert "scoped" not in text
        assert "supersede.fitted_perfect" in text
        assert "supersede.fitted_partial" in text
        assert ".fitted-line" not in text
        assert ".fitted-callout" in text
        assert ".fitted-partial" in text

    def test_the_self_doorway_support_is_retired(self):
        """Second Fitting v3, Commit 6: the self-supersession caller
        (Save as new's post-save confirm) has been gone since Commit 5,
        and nothing left calling this component ever sets self or
        viewerHandle -- the drop bar (this component's sole remaining
        caller) never did. The dead props and the branching they drove
        do not ride along. The equivalent filtering rule lives on where
        it is actually used, ported inline in ir-save-perfect-dialog.ts's
        own closing screen (Commit 5), covered separately in
        TestThePerfectFitDialog."""
        text = _read("ir-supersede-dialog.ts")
        assert "public self" not in text
        assert "public viewerHandle" not in text
        assert "this.self" not in text
        assert "this.viewerHandle" not in text
        fitted = text.split("private get _fitted()", 1)[1].split(
            "\n    updated()", 1
        )[0]
        # Nobody left to credit is nobody left to credit -- an anonymous
        # fitting with no handle at all still empties the list.
        assert "if (!who.length) return null;" in fitted


class TestReverseImportCheck:
    """Amendment v2 section 3 (owner bench find): ancestry only ever
    points backward, so a re-dropped ORIGINAL wig, once its successor
    already exists in this closet, would otherwise file as a silent
    twin nothing else in the funnel ever notices. The dialog fires
    BEFORE filing -- unlike the forward doorway's CANCEL, which deletes
    an arrival already written, Cancel here means the upload never
    happened at all."""

    def test_the_dialog_reuses_the_plain_confirm_not_the_doorway(self):
        """Only one decision here -- Import Anyway or Cancel -- so the
        elaborate replace/keep-both/cancel component would be the wrong
        anatomy. The plain two-action ir-confirm-dialog, already used
        for the clip-matrix confirm, is the right size."""
        wigs = _read("ir-wigs.ts")
        render = wigs.split(
            "private _renderReverseSupersede()", 1
        )[1].split("\n    private", 1)[0]
        assert "<ir-confirm-dialog" in render
        assert "<ir-supersede-dialog" not in render
        assert "supersede.reverse_title" in render
        assert "supersede.reverse_message" in render
        assert "supersede.reverse_import_anyway" in render

    def test_import_anyway_resends_the_same_upload_confirmed(self):
        """Cancel just drops the held state; Import Anyway is the one
        path that actually resends -- with the SAME text and filename
        the first call held onto, and confirmed set so the check does
        not fire a second time on the identical text."""
        wigs = _read("ir-wigs.ts")
        render = wigs.split(
            "private _renderReverseSupersede()", 1
        )[1].split("\n    private", 1)[0]
        assert "@confirmed=" in render
        assert (
            "this._uploadText(target.text, target.filename, true)"
            in render
        )
        assert (
            "@closed=${() => (this._reverseSupersede = null)}" in render
        )

    def test_cancel_deletes_nothing_unlike_the_forward_doorway(self):
        """Nothing has filed yet while this dialog is open, so its
        Cancel is a pure state drop -- no wigsDelete call anywhere near
        it, unlike the forward doorway's own CANCEL button."""
        wigs = _read("ir-wigs.ts")
        render = wigs.split(
            "private _renderReverseSupersede()", 1
        )[1].split("\n    private", 1)[0]
        assert "wigsDelete" not in render

    def test_the_check_is_read_before_the_generic_failure_branch(self):
        """A blocked reverse-supersession response is NOT a failure --
        result.success is still true -- so the generic
        ``!result.success`` branch must never see it first, or a normal
        drop-bar arrival would flash a false "upload failed" line before
        the dialog ever had a chance to render."""
        wigs = _read("ir-wigs.ts")
        body = wigs.split(
            "private async _uploadText", 1
        )[1].split("\n    private", 1)[0]
        assert "result.reverse_supersession" in body
        assert "!result.success" in body
        assert body.index("result.reverse_supersession") < body.index(
            "!result.success"
        )

    def test_the_held_state_carries_what_a_resend_needs(self):
        """Import Anyway has to resend the identical text against the
        identical filename -- both have to survive from the first call
        to the confirm, since nothing else in the component remembers
        them."""
        text = _read("ir-wigs.ts")
        assert "_reverseSupersede:" in text
        state = text.split("_reverseSupersede:", 1)[1].split(
            "| null = null;", 1
        )[0]
        assert "text: string;" in state
        assert "filename: string;" in state

    def test_the_api_call_only_sends_confirmed_when_true(self):
        """A bare always-present flag would put ``confirmed: false`` on
        every ordinary drop; the guard is that a fresh upload's message
        never carries the key at all, matching the optional-filename
        convention already on this call."""
        api = _read("api.ts")
        wu = api.split("wigsUpload(", 1)[1].split(
            "\n    wigsSupersede", 1
        )[0]
        assert "confirmed?: boolean" in wu
        assert "reverse_supersession?: ReverseSupersessionBlock" in wu
        assert "if (confirmed) msg.confirmed = true;" in wu


class TestTheSaveDialogsStopSwappingContentToo:
    """Bench fix, part 2 (2026-08-07): one persistent <ha-dialog>
    (TestTheSaveDialogsStopSwappingHaDialog, below) stopped the
    open()/close() race between two dialog *elements*, but live
    re-testing against the deployed instance turned up a second
    failure mode on the same mechanism -- swapping the dialog's
    entire light-DOM *content* in one Lit commit (every form field
    removed, an unrelated receipt tree added) could still take the
    dialog dark sometime after the swap, with no explicit close()
    call anywhere in this codebase. The form and the done screen now
    both live in permanently-mounted wrapper <div>s, toggled with a
    plain `hidden` attribute -- the dialog's direct children never
    change identity or count for the component's whole life."""

    @pytest.mark.parametrize(
        "component",
        (
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ),
    )
    def test_render_has_no_done_form_ternary(self, component):
        """The old swap was `${this._done ? this._renderDone() :
        this._renderForm()}` directly inside <ha-dialog> -- that
        exact ternary should be gone from render()'s body."""
        text = _read(component)
        body = text.split("render() {", 1)[1].split("\n    }", 1)[0]
        assert "this._done ? this._renderDone() : this._renderForm()" \
            not in body

    @pytest.mark.parametrize(
        "component",
        (
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ),
    )
    def test_render_wraps_both_screens_with_hidden_toggles(self, component):
        text = _read(component)
        body = text.split("render() {", 1)[1].split("\n    }", 1)[0]
        assert "?hidden=${!!this._done}" in body
        assert "?hidden=${!this._done}" in body
        assert "${this._renderForm()}" in body
        assert "${this._renderDone()}" in body

    @pytest.mark.parametrize(
        "component",
        (
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ),
    )
    def test_render_done_tolerates_null(self, component):
        """_renderDone() is now mounted (behind `hidden`) before
        there is anything to show, so it has to survive being called
        with `_done` still null instead of asserting it away."""
        text = _read(component)
        done = text.split("private _renderDone()", 1)[1]
        done = done.split("\n    private", 1)[0]
        assert "if (!this._done) return html" in done \
            or "const done = this._done;" in done


class TestTheSaveDialogsStopSwappingHaDialog:
    """Bench fix (2026-08-07): "Saving a new wig, perfect fitting a
    wig, or updating a wig no longer pops up the confirmation that the
    wig was created." Reproduced live: the form and the receipt were
    two separate ``<ha-dialog>`` elements, swapped on save. As of HA
    2026.7, ``<ha-dialog>`` opens a real native ``<dialog>`` under the
    hood (``showModal()``); removing one mid-transition to open the
    other raced the outgoing ``close()`` against the incoming
    ``showModal()`` -- an uncaught ``InvalidStateError: Transition was
    aborted``, seen in the browser console, that took the whole dialog
    off-screen before the receipt ever painted. The save itself always
    succeeded; only the confirmation was crashing invisibly.

    This retires ``TestTheConfirmThatKilledItself``'s guard along with
    the swap it protected against: the shadow-containment check in
    ``_close`` existed only because the form's ``<ha-dialog>`` could be
    swapped out from under a still-firing event. One ``<ha-dialog>``
    now stays open for each dialog's whole life -- there is nothing
    left to swap, and nothing left for ``_close`` to guard against.
    """

    @pytest.mark.parametrize(
        "component",
        (
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ),
    )
    def test_exactly_one_ha_dialog_opens_per_component(self, component):
        """Scoped to render()'s own body, not the whole file -- the
        bench-fix doc comments above it mention <ha-dialog> in prose
        too, and counting those would make this test lie."""
        text = _read(component)
        body = text.split("render() {", 1)[1].split("\n    }", 1)[0]
        assert body.count("<ha-dialog") == 1

    @pytest.mark.parametrize(
        "component",
        (
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ),
    )
    def test_close_no_longer_checks_shadow_containment(self, component):
        """The guard protected against a stale event from a REMOVED
        dialog. With nothing removed and re-added anymore, a plain
        dispatch is both sufficient and honest about why."""
        text = _read(component)
        body = text.split("private _close(): void {", 1)[1]
        body = body.split("\n    }", 1)[0]
        assert "shadowRoot" not in body
        assert 'new CustomEvent("closed"' in body

    @pytest.mark.parametrize(
        "component",
        (
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ),
    )
    def test_done_content_no_longer_wraps_its_own_dialog(self, component):
        """``_renderDone`` used to open a second ``<ha-dialog>``; it now
        returns bare content that the one persistent dialog wraps."""
        text = _read(component)
        done = text.split("private _renderDone()", 1)[1]
        done = done.split("\n    private", 1)[0]
        assert "<ha-dialog" not in done


class TestNoSuccessionSaveIsSilent:
    """Bench addendum ruling (2026-08-05): v2 hung the whole checklist
    inside the perfect-fit box, so an unfitted SUCCESSION save showed
    nothing -- no checklist, no delta, no hint that saving was about
    to mint a successor. The changes section now renders on any
    succession, armed or not; CREATE and plain UPDATE are untouched,
    since only a diverged digest set ever set ``_isSuccession`` true."""

    def test_the_list_renders_on_any_succession_not_just_when_armed(self):
        text = _read("ir-save-perfect-dialog.ts")
        body = text.split("private _renderFitting()", 1)[1]
        body = body.split("\n    private", 1)[0]
        assert "this._isSuccession" in body
        # The attestation block is a separate condition and stays
        # perfect-fit only -- unarmed, nothing is being signed, so
        # there is nothing there to show regardless of the verb.
        # Second Fitting v3 punch list item 3: "armed" is now a
        # computed getter (route choice IS the arming), not a
        # manually-ticked field -- same gate, new name.
        attest_call = body.split("this._renderAttestation()", 1)[0]
        assert "this._armed ? " in attest_call.rsplit("${", 1)[1]

    def test_the_list_computes_read_only_for_an_unarmed_succession(self):
        text = _read("ir-save-perfect-dialog.ts")
        body = text.split("private _renderList()", 1)[1]
        body = body.split("\n    private", 1)[0]
        assert "const readOnly = succession && !this._armed;" in body
        assert "this._renderRow(row, false, readOnly)" in body
        assert "this._renderRow(row, true, readOnly)" in body
        # The "N of M rows attested" progress line reads as an
        # in-progress attestation -- wrong message entirely for a
        # preview where nothing is checkable at all (perfect-or-
        # nothing, owner ruling 2026-08-07: the line is neutral and
        # always-on now, so readOnly is the only thing that still
        # hides it).
        progress = body.split("attest-progress", 1)[0]
        assert "${readOnly" in progress
        assert '? ""' in progress.rsplit("${readOnly", 1)[1]

    def test_a_read_only_row_disables_and_unchecks_the_box(self):
        text = _read("ir-save-perfect-dialog.ts")
        body = text.split("private _renderRow(", 1)[1]
        body = body.split("\n    private", 1)[0]
        assert "readOnly = false" in body.split(")", 1)[0]
        assert "const checked = readOnly ? false" in body
        assert "?disabled=${readOnly}" in body
        # Nobody can decline a row they cannot check. The comb gate
        # (RULED 2026-08-08) added a third guard: only a lattice
        # checklist cell offers the picker at all, so an unchecked
        # flat row -- including a comb-flagged porthole -- renders no
        # reason picker either, whatever readOnly says.
        assert "!this._isCell(row)" in body
        assert "this._renderReasons(row)" in body

    def test_create_and_plain_update_stay_silent_unarmed(self):
        """The clause is ``this._armed || this._isSuccession``
        specifically -- not a blanket drop of the perfect-fit gate,
        which would have put the checklist in front of every CREATE
        and UPDATE whether anything diverged or not. Second Fitting v3
        punch list item 3: ``_armed`` is the computed getter (route
        choice IS the arming) that replaced the old manually-ticked
        ``_perfect`` field."""
        text = _read("ir-save-perfect-dialog.ts")
        body = text.split("private _renderFitting()", 1)[1]
        body = body.split("\n    private", 1)[0]
        list_call = body.split("this._renderList()", 1)[0]
        assert "this._armed || this._isSuccession" in list_call
        assert "this._isSuccession" in list_call.rsplit("||", 1)[1]


class TestTheDecisionWindow:
    """Second Fitting v3: SAVE TO CLOSET opens a small decision window
    first, always, instead of deriving a verb silently and asking the
    replace question after the save. Three routes -- SAVE AS NEW,
    UPDATE CLOSET WIG, VALIDATE FOR PERFECT FIT -- each meant to open
    its own dialog with no morphing between them (owner: "each of
    those dialogs is their own"). Commit 3 builds and wires the window
    itself; Commits 4-5 give two of its three routes their own real
    destination -- until then every route opens the one save dialog
    that exists today, carrying the plan the window already fetched.
    """

    def test_three_routes_render_in_the_route_list(self):
        text = _read("ir-save-route-dialog.ts")
        route_list = text.split('<div class="route-list">', 1)[1].split(
            "</div>", 1
        )[0]
        for key in (
            "wigs.route.save_as_new",
            "wigs.route.update_closet_wig",
            "wigs.route.fit_wig",
        ):
            assert key in route_list, key

    def test_update_is_gated_on_a_source_wig(self):
        """Owner: "if somebody created a device that doesn't have a
        wig, there is nothing to update." Second Fitting v3 punch list
        item 6: the gate is now a public ``hasSource`` property the
        host sets synchronously from the device's own
        ``source_wig_id`` -- known before the plan fetch even starts,
        so the route list is correct on first paint and never shifts
        once the plan streams in."""
        text = _read("ir-save-route-dialog.ts")
        assert "@property({ type: Boolean }) public hasSource = false;" in text
        route_list = text.split('<div class="route-list">', 1)[1].split(
            "</div>", 1
        )[0]
        idx = route_list.index("wigs.route.update_closet_wig")
        assert "this.hasSource" in route_list[max(0, idx - 300):idx]
        # SAVE AS NEW and VALIDATE FOR PERFECT FIT stay offered
        # regardless of divergence (spec section 1) -- only UPDATE is
        # conditional in this list.
        new_idx = route_list.index("wigs.route.save_as_new")
        assert "this.hasSource" not in route_list[max(0, new_idx - 80):new_idx]

    def test_the_summary_covers_matching_diverged_and_from_scratch(self):
        text = _read("ir-save-route-dialog.ts")
        summary = text.split("private get _summaryLine()", 1)[1].split(
            "\n    private", 1
        )[0]
        # From-scratch: no source to compare against, no line at all.
        # Also null while the plan is still in flight (item 6) --
        # the skeleton placeholder covers that case in render().
        assert "if (!this.plan || !this.hasSource) return null;" in summary
        # Matching: the plan's own derived verb decides it, never a
        # second comparison done here.
        assert 'this.plan.variant !== "succession"' in summary
        assert "wigs.route.summary_matches" in summary
        # Diverged: counted off the same rows / missing_rows the
        # checklist below already draws its own list from.
        assert "r.matched" in summary
        assert "this.plan.missing_rows.length" in summary
        assert "wigs.route.summary_diverged" in summary

    def test_cancel_closes_the_window_and_fires_no_route(self):
        text = _read("ir-save-route-dialog.ts")
        close = text.split("private _close(): void", 1)[1].split(
            "\n    private", 1
        )[0]
        assert '"closed"' in close
        assert '"route"' not in close
        actions = text.split('<div class="dialog-actions">', 1)[1].split(
            "</div>", 1
        )[0]
        assert "this._close" in actions
        assert "common.cancel" in actions
        # The overlay's own click-outside is the same close, not a
        # second, silently-different exit.
        assert '<div class="overlay" @click=${this._close}>' in text

    def test_save_to_closet_opens_the_window_not_the_old_dialog_directly(
        self,
    ):
        detail = _read("ir-device-detail.ts")
        assert "@click=${this._openSaveRoute}" in detail
        assert "@click=${() => (this._saveWigOpen = true)}" not in detail
        opener = detail.split(
            "private async _openSaveRoute()", 1
        )[1].split("\n    private", 1)[0]
        assert "this.api.wigsSavePlan(" in opener
        assert "this._saveRoutePlan =" in opener
        # A failed fetch still gets the person to a working dialog
        # rather than a dead button -- Commit 4 renamed the flag but
        # kept the same fallback: land on the interim Perfect-Fit-route
        # dialog, which retries the fetch itself.
        assert 'this._saveRoute = "perfect";' in opener

    def test_the_window_and_the_next_dialog_never_show_together(self):
        """Second Fitting v3 punch list item 6: the window's own
        visibility now gates on ``_saveRouteOpen`` (set synchronously
        the moment SAVE TO CLOSET is chosen) rather than waiting on
        the plan fetch to land -- but the mutual-exclusion with
        whichever dialog the chosen route opens next is unchanged."""
        joined = " ".join(_read("ir-device-detail.ts").split())
        assert (
            "this._saveRouteOpen && !this._saveRoute ? html`<ir-save-route-dialog"
            in joined
        )

    def test_the_fetched_plan_rides_into_the_next_dialog_unrefetched(self):
        """The window fetches the plan once; whichever dialog the
        chosen route opens next reads that same object, never calling
        wigsSavePlan a second time for the same click."""
        detail = _read("ir-device-detail.ts")
        assert ".plan=${this._saveRoutePlan}" in detail
        save = _read("ir-save-perfect-dialog.ts")
        assert "public plan: SavePlan | null = null;" in save
        first_updated = save.split("async firstUpdated()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert "this.plan ??" in first_updated

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_route_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key in (
            "wigs.route.source_from",
            "wigs.route.source_none",
            "wigs.route.summary_matches",
            "wigs.route.summary_diverged",
            "wigs.route.save_as_new",
            "wigs.route.update_closet_wig",
            "wigs.route.fit_wig",
        ):
            assert key in data, f"{locale} missing {key}"
        for key in ("wigs.route.added", "wigs.route.removed"):
            assert f"{key}.one" in data, f"{locale} missing {key}.one"
            assert f"{key}.other" in data, f"{locale} missing {key}.other"


class TestTheStrippedSaveDialogs:
    """Second Fitting v3, Commit 4: Save as New and Update Closet Wig
    are their own dialogs now, both built off the metadata form alone
    -- no perfect-fit checkbox, no checklist, no attestation. That
    ceremony stays exclusive to Fit This Wig (Commit 5).
    """

    @pytest.mark.parametrize(
        "component", ("ir-save-new-dialog.ts", "ir-save-update-dialog.ts"),
    )
    def test_neither_stripped_dialog_carries_the_old_ceremony(
        self, component,
    ):
        text = _read(component)
        for token in (
            "perfect_label", "_renderList(", "_renderRow(",
            "_renderAttestation", "fit-check", "ir-tx-knobs",
            "ir-test-button",
        ):
            assert token not in text, f"{component} still has {token}"

    def test_both_stripped_dialogs_share_the_metadata_fields_module(self):
        for component in (
            "ir-save-new-dialog.ts", "ir-save-update-dialog.ts",
        ):
            text = _read(component)
            assert 'from "./ir-save-metadata-fields.js"' in text
            assert "renderMetadataFields(" in text

    def test_save_as_new_never_reads_the_supersession_block(self):
        """Spec section 2 / section 6: the post-save self-doorway
        confirm retires as a decision point. Save as New's receipt
        never opens ir-supersede-dialog, whatever the result carries."""
        text = _read("ir-save-new-dialog.ts")
        assert "supersession" not in text
        assert "ir-supersede-dialog" not in text

    def test_save_as_new_never_sends_replace(self):
        save = _read("ir-save-new-dialog.ts").split(
            "private async _save()", 1,
        )[1].split("\n    render()", 1)[0]
        assert "replace" not in save

    def test_update_sends_replace_only_when_diverged(self):
        text = _read("ir-save-update-dialog.ts")
        save = text.split("private async _save()", 1)[1].split(
            "\n    render()", 1
        )[0]
        assert "this._diverged ? { replace: true }" in " ".join(
            save.split()
        )

    def test_the_graded_and_lost_rows_lines_are_diverged_only(self):
        text = _read("ir-save-update-dialog.ts")
        graded = text.split("private get _gradedLine()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "if (!this._diverged) return null;" in graded
        assert "supersede.update_fitted_perfect" in graded
        # Perfect-or-nothing (owner ruling 2026-08-07): the "scoped"
        # grade retired, so there is no second key left in here.
        assert "supersede.fitted_scoped" not in graded
        lost = text.split("private get _lostRowsLine()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "if (!this._diverged) return null;" in lost
        assert "supersede.lost" in lost
        assert "this.plan.missing_rows" in lost

    def test_a_stale_replace_refusal_reopens_the_window_not_an_error(self):
        """Coding plan Commit 4: the not_diverged refusal from Commit 2
        surfaces as a plain re-open of the decision window with a
        fresh plan, not a banner the person has to dismiss by hand."""
        dialog = _read("ir-save-update-dialog.ts")
        save = dialog.split("private async _save()", 1)[1].split(
            "\n    render()", 1
        )[0]
        assert 'code === "not_diverged"' in save
        assert '"stale-replace"' in save
        detail = _read("ir-device-detail.ts")
        assert "@stale-replace=${this._onStaleReplace}" in detail
        handler = detail.split(
            "private _onStaleReplace = async ()", 1
        )[1].split("\n    private", 1)[0]
        assert "this._saveRoute = null;" in handler
        assert "this._openSaveRoute()" in handler

    def test_the_window_routes_new_and_update_to_their_own_dialogs(self):
        detail = _read("ir-device-detail.ts")
        joined = " ".join(detail.split())
        assert (
            'this._saveRoute === "new" && this._saveRoutePlan ? html`<ir-save-new-dialog'
            in joined
        )
        assert (
            'this._saveRoute === "update" && this._saveRoutePlan ? html`<ir-save-update-dialog'
            in joined
        )
        assert (
            'this._saveRoute === "perfect" ? html`<ir-save-perfect-dialog'
            in joined
        )

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_receipt_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for key in (
            "wigs.route.replaced_receipt", "wigs.route.updated_metadata",
        ):
            assert key in data, f"{locale} missing {key}"


class TestThePerfectFitDialog:
    """Second Fitting v3, coding plan Commit 5: the perfect-fit section
    of the old combined dialog promoted to its own dialog and its own
    route, retiring ir-save-wig-dialog.ts -- the file every other
    stripped dialog was already extracted out of. The checklist, TEST,
    the changes section, and the signing rules ride over unchanged
    (pinned by the renamed classes above); what this class pins is new:
    the always-replaces rule, the retirement of the post-save confirm,
    and the routing that points here instead of the retired combined
    dialog.
    """

    def test_the_old_combined_dialog_is_retired(self):
        assert not (SRC / "ir-save-wig-dialog.ts").exists()

    def test_diverged_sourced_saves_always_replace(self):
        """Owner ruling: "ALWAYS replaces." Picking this route and
        signing the oath already was the decision, so the mint and the
        retirement happen in the same write -- no second confirm left
        to ask it again."""
        text = _read("ir-save-perfect-dialog.ts")
        save_device = text.split("private async _saveDevice()", 1)[1]
        save_device = save_device.split("\n    private", 1)[0]
        assert (
            "this._isSuccession ? { replace: true }" in " ".join(
                save_device.split()
            )
        )

    def test_replace_never_fires_without_a_diverged_source(self):
        """A from-scratch mint or a plain matching UPDATE has nothing
        to replace -- the same ternary that arms replace on succession
        is the only thing that could ever send it, and it is gated on
        _isSuccession alone, never a blanket true."""
        text = _read("ir-save-perfect-dialog.ts")
        save_device = text.split("private async _saveDevice()", 1)[1]
        save_device = save_device.split("\n    private", 1)[0]
        assert save_device.count("replace: true") == 1

    def test_no_keep_both_anywhere_in_this_flow(self):
        """Spec acceptance item 5: no Keep Both anywhere in this flow.
        The retired self-supersede machinery -- the second confirm's
        import, its markup, and its state -- carries none of it
        forward. The component itself is still named in an explanatory
        comment (the top-up seed mirrors its `updated()` pattern), so
        this checks USAGE, not the bare name."""
        text = _read("ir-save-perfect-dialog.ts")
        assert '<ir-supersede-dialog' not in text
        assert 'ir-supersede-dialog.js' not in text
        for dead in (
            "_selfSupersede",
            "_closeAll",
            "_renderSelfSupersede",
            "keep-both",
            "KeepBoth",
        ):
            assert dead not in text, dead

    def test_the_closing_screen_is_a_pure_notification_on_a_replace(self):
        """Second Fitting v3 punch list item 13 (supersedes round one
        item 5's anatomy above): no REPLACE / KEEP BOTH choice on the
        closing screen, and no top-up offer either -- the decision
        already happened, and a device wanting the successor's new
        commands picks them up through the adopt path instead. The
        receipt is a pure notification: both names bold and blue, one
        CLOSE button, nothing else."""
        text = _read("ir-save-perfect-dialog.ts")
        render_done = text.split("private _renderDone()", 1)[1]
        render_done = render_done.split("\n    private", 1)[0]
        replaced_branch = render_done.split("if (replaced) {", 1)[1]
        replaced_branch = replaced_branch.split("const line =", 1)[0]
        assert "this._renderReplacedLine(" in replaced_branch
        assert "wigs.route.replaced_receipt" not in replaced_branch
        assert "_renderTopup" not in replaced_branch
        assert "topupCandidates" not in replaced_branch
        assert replaced_branch.count('t("common.close")') == 1
        assert "common.cancel" not in replaced_branch

    def test_the_top_up_machinery_is_retired_from_this_dialog(self):
        """Second Fitting v3 punch list item 13: the top-up offer that
        used to live on this dialog's closing screen -- state, getters,
        methods, the updated() seeding hook, the CSS, the
        SupersedeDevice import -- is gone with the receipt it used to
        sit under. A device wanting the successor's new commands picks
        them up through the adopt path instead, not a second act
        bolted onto the receipt."""
        text = _read("ir-save-perfect-dialog.ts")
        for dead in (
            "_sendTopup",
            "_saveAndClose",
            "_formatTopupNames",
            "_toggleTopup",
            "_topupCandidates",
            "_topupDevices",
            "wigsTopUp",
            "_renderTopup",
            "SupersedeDevice",
        ):
            assert dead not in text, dead

    def test_the_graded_line_filters_the_signers_own_handle(self):
        """Ported from ir-supersede-dialog's self doorway, and renamed
        by Second Fitting v3 punch list item 13 when the line moved
        from the closing screen to before the click: replacing a wig
        you yourself just fitted needs no warning about yourself."""
        text = _read("ir-save-perfect-dialog.ts")
        graded = text.split("private get _gradedLine()", 1)[1]
        graded = graded.split("\n    private", 1)[0]
        assert "this._handle.trim().toLowerCase()" in graded
        assert "if (!who.length) return null;" in graded

    def test_the_dialog_wears_one_heading(self):
        """No morphing (spec section 1): the route's dialog wears one
        name, form or done, CREATE or UPDATE or SUCCESSION alike.
        Bench fix (2026-08-07) folded the done screen's two branches
        back into the one <ha-dialog> that now stays open for the
        component's whole life (TestTheSaveDialogsStopSwappingHaDialog),
        so there is exactly one heading site left to name, not three."""
        text = _read("ir-save-perfect-dialog.ts")
        headings = re.findall(
            r'heading=\$\{t\("([^"]+)"\)\}', text
        )
        assert headings == ["wigs.route.fit_wig"]

    def test_the_form_uses_the_shared_metadata_module(self):
        """Consistent with Save as New and Update Closet Wig
        (TestTheStrippedSaveDialogs): one metadata form, one module."""
        text = _read("ir-save-perfect-dialog.ts")
        assert 'from "./ir-save-metadata-fields.js"' in text
        assert "renderMetadataFields(" in text

    def test_the_route_wires_to_the_new_dialog(self):
        detail = _read("ir-device-detail.ts")
        assert 'import "./ir-save-perfect-dialog.js";' in detail
        assert 'import "./ir-save-wig-dialog.js";' not in detail

    def test_the_top_up_only_endpoint_call_is_retired_from_the_api(self):
        """Second Fitting v3 punch list item 13: wigsTopUp() had
        exactly one caller in the whole frontend -- this dialog's own
        _sendTopup(), itself retired above -- and is removed with it.
        The underlying ws_wigs_supersede endpoint and its topup_only
        branch stay in service for wigsSupersede(), ir-wigs.ts's own
        adopt path."""
        text = _read("api.ts")
        assert "wigsTopUp(" not in text
        assert "wigsSupersede(" in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_perfect_fit_vocabulary(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        # Second Fitting v3 punch list item 5: the checklist's own
        # "N of M checked" line and the standard Save/Cancel anatomy
        # replaced the old dedicated top-up confirm button and its
        # "sent" receipt -- wigs.route.send_topup and
        # wigs.route.topup_sent are retired, see
        # TestTheSweepThatClosedTheSecondFork below.
        assert "wigs.route.topup_offer" in data, f"{locale} missing key"

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_every_locale_carries_the_same_key_notice_vocabulary(self, locale):
        """Second Fitting v3 punch list item 1: the same-fitter
        re-sign notice named up front, before the click."""
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "wigs.save.same_key_notice" in data, f"{locale} missing key"


class TestTheSweepThatClosedTheSecondFork:
    """Second Fitting v3 punch list, item 5: the closing confirm lost
    its dedicated top-up button and "sent" receipt when the block
    collapsed to standard Save/Cancel anatomy with an inline checklist
    -- these two keys outlived the markup that read them, the same
    shape as TestTheSweepThatClosedTheFork above for Commit 6."""

    def test_the_retired_topup_keys_are_gone_from_the_dialog(self):
        text = _read("ir-save-perfect-dialog.ts")
        assert "wigs.route.send_topup" not in text
        assert "wigs.route.topup_sent" not in text

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_the_dead_topup_keys_carry_no_locale_entry(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "wigs.route.send_topup" not in data
        assert "wigs.route.topup_sent" not in data


class TestTheSweepThatClosedTheFork:
    """Second Fitting v3, coding plan Commit 6: the sweep. Nothing new
    for the user to see -- this class pins the two loose ends the build
    order deliberately left for last: a locale key that outlived the
    dialog that used it, and a plural gap the delta summary shipped
    with in Commit 3 (Polish and Russian resolve counts of 2-4 and 5+
    to "few"/"many" categories that were never filled, so those counts
    silently fell back to the "other" string instead)."""

    def test_the_retired_dialogs_own_heading_key_is_gone(self):
        """wigs.save.update_heading belonged to the single shared
        heading the old combined dialog toggled between CREATE and
        UPDATE. Commits 3-5 gave every routed dialog its own dedicated
        heading key instead (wigs.route.save_as_new,
        wigs.route.update_closet_wig, wigs.route.fit_wig),
        so nothing has read this key since the combined dialog was
        retired in Commit 5."""
        assert "wigs.save.update_heading" not in _read("ir-device-detail.ts")
        for name in (
            "ir-save-route-dialog.ts",
            "ir-save-new-dialog.ts",
            "ir-save-update-dialog.ts",
            "ir-save-perfect-dialog.ts",
        ):
            assert "wigs.save.update_heading" not in _read(name)

    @pytest.mark.parametrize("locale", LOCALE_NAMES)
    def test_the_dead_heading_key_carries_no_locale_entry(self, locale):
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert "wigs.save.update_heading" not in data

    @pytest.mark.parametrize("locale", ("pl", "ru"))
    @pytest.mark.parametrize("base", ("wigs.route.added", "wigs.route.removed"))
    def test_the_delta_summary_carries_every_slavic_plural_category(
        self, locale, base
    ):
        """Commit 3 shipped one/other for the delta summary's added/
        removed counts but left few/many missing on the two locales
        whose plural rules actually have those categories -- every
        other pluralized key in pl.json and ru.json carries all four
        (see e.g. wigs.signals, comb.diag_count), so a count of 2-4 or
        5+ was silently falling back to the "other" string's grammar
        instead of the correct one."""
        data = json.loads(
            (LOCALES / f"{locale}.json").read_text(encoding="utf-8")
        )
        for category in ("one", "few", "many", "other"):
            key = f"{base}.{category}"
            assert key in data, f"{locale} missing {key}"


class TestRemoteCardReactsToTriggerToggle:
    """Punch list item 3 (2026-08-17): toggling a trigger on/off in a
    remote's detail drawer did not move the Remote card's ON:/OFF:
    badges until reload. _toggleTriggerEnabled() only refreshed its
    own local drawer state; the overview card's counts come from
    `triggerRemotes`, a property the panel shell owns and only
    re-fetches on its own remote-* events."""

    def test_toggle_dispatches_a_remote_trigger_toggled_event(self):
        text = _read("ir-device-list.ts")
        block = text.split(
            "private async _toggleTriggerEnabled(", 1,
        )[1].split("\n    private", 1)[0]
        assert 'new CustomEvent("remote-trigger-toggled"' in block
        assert "bubbles: true, composed: true" in block

    def test_the_shell_wires_the_toggle_event_to_a_refresh(self):
        text = _read("ha-panel-ir-devices.ts")
        assert "@remote-trigger-toggled=${this._onRemoteChanged}" in text


class TestRemoteCardDropsTheTriggerCountLine:
    """Punch list item 4, owner ruling (2026-08-17), corrected 2026-08-16
    after a live bench catch: the "N triggers" line under the remote
    name is redundant now the ON:/OFF: badges exist. Applies to every
    overview card, including the HAIR Triggers drawer's own -- the
    original patch only touched the per-remote cards' loop and missed
    the drawer's separate template, so "HAIR Triggers" kept showing
    "7 triggers" under its name after the rest of the round had
    already shipped. Only the two expanded-detail parenthesized counts
    (drawer's own and the per-remote's) are untouched now."""

    def test_the_overview_card_no_longer_shows_the_count_line(self):
        # Between the name and the footer there is only a typed Remote's
        # type line (heard state round 2a, the Device card's meta line);
        # still no trigger count. The medium glyphs sit in the footer,
        # after the pills. A paired rolling
        # remote's glyph sits in the header, beside the name.
        text = _read("ir-device-list.ts")
        assert (
            '<div class="card-name">${remote.name}</div>\n'
            "                                ${remote.paired\n"
            '                                    ? html`<span class="paired-glyph" '
            'title=${t("pair.paired_glyph")}\n'
            "                                          ><ha-svg-icon .path=${ICON_PAIRED}>"
            "</ha-svg-icon\n"
            "                                      ></span>`\n"
            '                                    : ""}\n'
            "                            </div>\n"
            "                            ${this._renderMeta(\n"
            "                                remote.device_type ? "
            't(DEVICE_TYPE_LABEL_KEYS[remote.device_type]) : "",\n'
            "                            )}\n"
            '                            <div class="card-footer">'
        ) in text

    def test_the_drawer_overview_card_no_longer_shows_the_count_line(self):
        text = _read("ir-device-list.ts")
        assert (
            '${this._triggerDrawer?.name ?? t("devlist.trigger_drawer_default_name")}\n'
            "                        </div>\n"
            "                    </div>\n"
            '                    <div class="card-footer">'
        ) in text

    def test_the_detail_trigger_count_survives_on_the_drawer(self):
        text = _read("ir-device-list.ts")
        # Was two (the drawer's own and the named remote's) when this
        # class was written. Punch list item 9 supersedes for the named
        # remote: header-pin-layout-handoff.md drops its "(N triggers)"
        # suffix so the title returns to one line, on the grounds that
        # the "Triggers (N)" section heading sits directly under the
        # same card. The drawer's count is outside item 9's scope by
        # ruling and stays -- that is the one left.
        assert text.count('tp("trow.header_count"') == 1


class TestPanelHeaderDropsTheWordmark:
    """Punch list item 5, owner ruling (2026-08-17): the "HAIR" word
    goes from the panel header; the character mascot stays. Layout
    only, same spirit as the 0.5.0 toolbar-title removal -- not a
    documented feature. alt="HAIR" on the character image is left
    alone: it's non-visual (screen reader only) and correctly
    describes the graphic, not visible on-screen text."""

    def test_the_wordmark_span_is_gone(self):
        text = _read("ha-panel-ir-devices.ts")
        assert 'class="brand-name"' not in text
        assert '<span class="brand-name">HAIR</span>' not in text

    def test_the_character_image_and_its_alt_text_survive(self):
        text = _read("ha-panel-ir-devices.ts")
        assert 'class="brand-mark"' in text
        assert 'alt="HAIR"' in text

    def test_the_dead_css_rule_is_gone(self):
        text = _read("ha-panel-ir-devices.ts")
        assert ".brand-name {" not in text


class TestLocaleFirstPaintRace:
    """Punch list item 7 (2026-08-17, fix-if-cheap): the tab bar's own
    t()-driven labels painted stale for one frame after a language
    switch, because setPanelLanguage() ran in updated() -- after this
    component's own render already committed with the old language --
    and nothing asked for a follow-up render."""

    def test_updated_requests_a_rerender_on_actual_language_change(self):
        text = _read("ha-panel-ir-devices.ts")
        block = text.split(
            "protected updated(", 1,
        )[1].split("\n    private _init", 1)[0]
        assert "setPanelLanguage(this.hass.language)" in block
        assert "this.hass.language !== this._lastLanguage" in block
        assert "this.requestUpdate()" in block

    def test_the_language_tracking_field_exists(self):
        text = _read("ha-panel-ir-devices.ts")
        assert "private _lastLanguage?: string;" in text
class TestAddDialogFormClaritySections:
    """Punch list item 6, owner-approved 2026-08-16: both Add dialogs
    restructure into three always-labeled .dlg-section blocks. The
    Create button loses its per-tab tint (static green, matching
    ir-duplicate-device-dialog.ts) and the Name field gets a live
    (input-bound, not blur-time) "Required" attention treatment,
    distinct from the existing submit-time red --error-color alert."""

    def test_add_device_dialog_calls_all_three_sections(self):
        text = _read("ir-add-controlled-device-dialog.ts")
        assert "${this._renderSourceSection(sourceColor)}" in text
        assert "${this._renderDeviceSection()}" in text
        assert "${this._renderEmittersSection()}" in text

    def test_add_device_dialog_create_button_has_no_tab_tint(self):
        text = _read("ir-add-controlled-device-dialog.ts")
        assert 'class="action-btn create-btn"' in text
        # The old per-tab inline fill is gone from the button entirely.
        assert 'style="background:${color};border-color:${color};"' not in text

    def test_add_device_dialog_name_field_is_live_required(self):
        text = _read("ir-add-controlled-device-dialog.ts")
        body = text.split("private _renderDeviceSection()", 1)[1]
        body = body.split("private _renderEmittersSection", 1)[0]
        assert 'class="field ${nameEmpty ? "req-empty" : ""}"' in body
        assert "field-req-caption" in body
        # Live-bound: same @input handler the field already used, not a
        # new @blur-time check -- the attention treatment tracks _name
        # on every keystroke via the nameEmpty local, not a submit gate.
        assert "@input=${(e: Event) => {" in body
        assert "this._nameEdited = true;" in body

    def test_add_trigger_remote_dialog_calls_all_three_sections(self):
        text = _read("ir-add-trigger-remote-dialog.ts")
        assert "_renderSourceSection" in text
        assert "private _renderRemoteSection()" in text
        assert "private _renderReceiversSection()" in text

    def test_add_trigger_remote_dialog_create_button_has_no_tab_tint(self):
        text = _read("ir-add-trigger-remote-dialog.ts")
        assert 'class="action-btn create-btn"' in text
        assert 'style="background:${color};border-color:${color};"' not in text

    def test_add_trigger_remote_dialog_name_field_is_live_required(self):
        text = _read("ir-add-trigger-remote-dialog.ts")
        body = text.split("private _renderRemoteSection()", 1)[1]
        body = body.split("private _renderReceiversSection", 1)[0]
        assert 'class="field ${nameEmpty ? "req-empty" : ""}"' in body
        assert "field-req-caption" in body

    def test_both_dialogs_share_the_section_head_css(self):
        for name in (
            "ir-add-controlled-device-dialog.ts",
            "ir-add-trigger-remote-dialog.ts",
        ):
            text = _read(name)
            assert ".dlg-section-head {" in text
            assert '.field.req-empty input[type="text"] {' in text

    def test_the_new_locale_keys_exist_in_every_language(self):
        for lang in LOCALE_NAMES:
            data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
            assert "adddc.section_source" in data
            assert "adddc.type_label" in data
            assert "adddc.name_required_caption" in data
            assert "adddc.preview_dropped" in data
            assert "addtr.section_source" in data
            assert "addtr.name_required_caption" in data


class TestTriggerDialogAimsAtAnyRemote:
    """Punch list item 8, ruled 2026-08-10, re-scoped 2026-08-17, built
    2026-08-16: a REMOTE picker in create mode (drawer preselected,
    every named TriggerRemote listed, "+ New Remote" last), a fixed
    label in edit mode (no moving a trigger between remotes once
    created), and the receiver picker gated on the drawer being the
    effective target either way."""

    def test_is_drawer_target_covers_both_edit_and_create_modes(self):
        text = _read("ir-trigger-dialog.ts")
        body = text.split("private get _isDrawerTarget()", 1)[1]
        body = body.split("private _remoteName", 1)[0]
        assert "this.trigger.trigger_remote_id ?? null" in body
        assert "this._selectedRemoteId" in body
        assert "return id === null;" in body

    def test_create_payload_carries_the_selected_remote(self):
        text = _read("ir-trigger-dialog.ts")
        assert "trigger_remote_id: this._selectedRemoteId," in text

    def test_edit_mode_shows_a_fixed_non_interactive_label(self):
        text = _read("ir-trigger-dialog.ts")
        assert '<div class="remote-fixed">' in text
        assert "this._remoteName(this.trigger!.trigger_remote_id!)" in text

    def test_create_mode_shows_the_picker_with_drawer_then_remotes_then_new(self):
        text = _read("ir-trigger-dialog.ts")
        body = text.split('<div class="remote-picker-list">', 1)[1]
        body = body.split("<!-- Name -->", 1)[0]
        drawer_idx = body.index("this._pickRemote(null)")
        remotes_idx = body.index("this._triggerRemotes.map")
        new_idx = body.index("this._openAddRemote")
        assert drawer_idx < remotes_idx < new_idx
        assert 't("trigger.new_remote_option")' in body

    def test_receiver_section_is_gated_on_the_drawer_target(self):
        text = _read("ir-trigger-dialog.ts")
        assert "${this._isDrawerTarget" in text
        # The old gate (present only on an already-saved trigger) would
        # have missed the create-mode case entirely.
        assert "this.trigger?.trigger_remote_id ?" not in text

    def test_add_remote_dialog_is_nested_and_wired_to_the_picker(self):
        text = _read("ir-trigger-dialog.ts")
        assert 'import "./ir-add-trigger-remote-dialog.js";' in text
        assert "${this._showAddRemote" in text
        assert "<ir-add-trigger-remote-dialog" in text
        assert "@remote-created=${this._onRemoteCreated}" in text

    def test_the_new_locale_key_exists_in_every_language(self):
        for lang in LOCALE_NAMES:
            data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
            assert "trigger.new_remote_option" in data


class TestTriggerPopoverNamesTheOwningRemote:
    """Punch list item 8: each popover row now names its owning remote
    (the drawer or a named TriggerRemote), self-fetched off an optional
    `.api` the same way ir-receiver-picker.ts already self-fetches its
    own chip labels -- a caller that never sets `.api` keeps rendering
    exactly as before."""

    def test_api_is_optional_and_self_fetches_on_first_set(self):
        text = _read("ir-trigger-popover.ts")
        assert "api?: HairApi;" in text
        assert 'changed.has("api") && this.api && !this._remotesLoaded' in text

    def test_render_meta_prefixes_the_row_with_the_owning_remote(self):
        text = _read("ir-trigger-popover.ts")
        assert ">${this._renderMeta(trig)}</span" in text
        body = text.split("private _renderMeta(trig: IRTrigger): string {", 1)[1]
        body = body.split("private _friendly", 1)[0]
        assert "trig.trigger_remote_id" in body
        assert 't("popover.trigger_on_remote"' in body
        # Only the drawer-owned case still appends the existing scope
        # text -- a remote-owned trigger's receiver scope is inert.
        assert "this._renderScope(trig)" in body

    def test_all_four_consumers_wire_api_into_the_popover(self):
        for name in ("ir-clips.ts", "ir-pluck.ts", "ir-mirror.ts", "ir-signal-monitor.ts"):
            text = _read(name)
            idx = text.index("<ir-trigger-popover")
            snippet = text[idx : idx + 200]
            assert ".api=${this.api}" in snippet

    def test_the_new_locale_key_exists_in_every_language(self):
        for lang in LOCALE_NAMES:
            data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
            assert "popover.trigger_on_remote" in data


class TestHeaderPinLayout:
    """Punch list items 9 and 11, `header-pin-layout-handoff.md`,
    owner-approved 2026-08-16 (Remote) and 2026-08-16 (Device).

    The handoff's mockups were built before the pin chip group was on a
    branch anyone could read, so item 11 rules the reconciliation: the
    shipped component's BEHAVIOR stays (it reports the full new "on"
    list and the parent refetches, so the chips show what the backend
    actually kept) and the handoff's LAYOUT lands on top of it.

    What these guard is the layout half, because every one of them is a
    property a screenshot shows and a type checker does not: a wrapped
    row of chips sliding back under its label, two rows whose colons
    drift apart, and the owner's bench note that the X and the gear
    "seem to move" when the rows above them grow.
    """

    def test_the_label_is_a_sibling_of_the_wrapping_chips_column(self):
        # The whole mechanism. The label used to sit INSIDE the same
        # flex-wrap as the chips, which is what let a wrapped line fall
        # back under it. A fixed-width label plus a flexible sibling
        # gives wrap-under-pills and colon alignment at once -- do not
        # let either revert to text-align or a margin on the label.
        # The CSS lives in ir-header-chip-styles.ts since BroadSniff
        # Listen (2026-10-17), shared with the Listen row; read both.
        text = _read("ir-header-chip-group.ts") + _read("ir-header-chip-styles.ts")
        row = text.split('<div class="hdr-row"', 1)[1].split("`;", 1)[0]
        assert 'class="hdr-row-label"' in row
        assert 'class="hdr-row-pills' in row
        assert row.index('hdr-row-label') < row.index('hdr-row-pills')
        assert "chip" not in row.split('class="hdr-row-pills', 1)[0].split(
            'class="hdr-row-label"', 1,
        )[1].split("</span>", 1)[0]
        assert "flex-shrink: 0;" in text.split(".hdr-row-label {", 1)[1].split("}", 1)[0]
        pills = text.split(".hdr-row-pills {", 1)[1].split("}", 1)[0]
        assert "flex: 1;" in pills
        assert "min-width: 0;" in pills
        assert "flex-wrap: wrap;" in pills

    def test_the_label_column_widths_are_derived_per_surface(self):
        # 80px fits "RECEIVERS:" (10 chars), 76px fits "EMITTERS:" (9).
        # They differ on purpose; each is the longest label its own
        # column carries now that the pin row says "PINNED:" instead of
        # "Pinned Devices:". Re-measure before adding a longer one.
        remote = _read("ir-device-list.ts")
        device = _read("ir-device-detail.ts")
        assert "const REMOTE_HDR_LABEL_W = 80;" in remote
        assert "const DEVICE_HDR_LABEL_W = 76;" in device
        # Every chip group on a header passes its header's constant --
        # a row that skips it is a row whose colon drifts.
        assert remote.count("<ir-header-chip-group") == 2
        assert remote.count(".labelWidth=${REMOTE_HDR_LABEL_W}") == 2
        assert device.count("<ir-header-chip-group") == 2
        assert device.count(".labelWidth=${DEVICE_HDR_LABEL_W}") == 2

    def test_the_caption_and_glyph_follow_the_row_state(self):
        # Row-state-driven, not row-identity-driven: the rule holds for
        # Receivers/Emitters too, so it still reads right if a remote
        # ever legitimately has zero receivers.
        text = _read("ir-header-chip-group.ts")
        body = text.split("    render() {", 1)[1].split("    private _renderChip", 1)[0]
        assert "const on = this.rows.filter((r) => r.on);" in body
        assert 'on.length === 0 && this.labelEmpty ? this.labelEmpty : this.label' in body
        assert 'on.length === 0 ? "+" : "±"' in body
        # Owner ruling 2026-08-16, the one deliberate departure from
        # the mockup, which keeps the +/- glyph while open behind a
        # border color instead. The close glyph is U+00D7, escaped
        # here because ruff reads a literal one as an ambiguous "x"
        # (RUF001).
        assert 'this._expanded ? "\u00d7"' in body

    def test_both_headers_anchor_the_actions_column_structurally(self):
        # The fix for "right now it seems to move". A stretched column
        # with space-between pins its first child to the top edge and
        # its last to the bottom edge however tall the rows beside it
        # grow. Absolute corners would break the moment a row wraps,
        # since the card's height is content-driven.
        for name in ("ir-device-list.ts", "ir-device-detail.ts"):
            text = _read(name)
            block = text.split(".rdetail-actions {", 1)[1].split("}", 1)[0]
            assert "flex-direction: column;" in block
            assert "justify-content: space-between;" in block
            assert "align-self: stretch;" in block
            assert "position: absolute" not in block

    def test_the_remote_actions_column_puts_the_x_above_the_gear(self):
        text = _read("ir-device-list.ts")
        block = text.split('<div class="rdetail-actions">', 1)[1].split("</section>", 1)[0]
        assert block.index("collapse-btn") < block.index("settings-btn")

    def test_the_device_actions_column_anchors_save_and_x_together(self):
        # Device-specific: the top child is a ROW of two buttons, so
        # Save to Closet and X anchor to the top edge as one cluster
        # and the gear still rides alone at the bottom.
        text = _read("ir-device-detail.ts")
        block = text.split('<div class="rdetail-actions">', 1)[1].split("</section>", 1)[0]
        top = block.split('<div class="actions-top">', 1)[1].split("</div>", 1)[0]
        assert top.index("stc-btn") < top.index("collapse-btn")
        assert block.index("actions-top") < block.index("settings-btn")

    def test_the_device_header_moves_type_under_the_name(self):
        # Type is a property of the device, so it sits with the name
        # rather than in a hardware-picker row beside Emitters/Pinned.
        # The old .device-meta grid that carried it is gone entirely.
        text = _read("ir-device-detail.ts")
        assert '<div class="device-meta">' not in text
        title = text.split('<div class="rtitle-block">', 1)[1].split(
            '<div class="rdetail-divider">', 1,
        )[0]
        assert title.index('class="name-row"') < title.index('class="stack"')
        assert 't("devdetail.type")' in title

    def test_both_headers_carry_the_full_height_divider(self):
        # New on the Device header (it had none), restored from a short
        # stub on the Remote header.
        for name in ("ir-device-list.ts", "ir-device-detail.ts"):
            text = _read(name)
            assert '<div class="rdetail-divider"></div>' in text
            block = text.split(".rdetail-divider {", 1)[1].split("}", 1)[0]
            assert "align-self: stretch;" in block

    def test_the_pin_row_reads_one_pinned_caption_in_every_language(self):
        # Deliberate reversal of the earlier "Pinned Devices:" /
        # "Pinned Remotes:" ruling: the row's own pill color already
        # carries the kind (blue for a device, gold for a remote), so
        # the fuller wording was judged redundant. Not an oversight to
        # "fix" back.
        for lang in LOCALE_NAMES:
            data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
            assert "hdrchips.pin_label_full" in data
            assert "hdrchips.pin_label_empty" in data
            assert "hdrchips.pin_label_full_remotes" not in data
            assert "hdrchips.pin_label_full_devices" not in data
        for name in ("ir-device-list.ts", "ir-device-detail.ts"):
            text = _read(name)
            assert 't("hdrchips.pin_label_full")' in text
            assert 't("hdrchips.pin_label_empty")' in text
            assert "pin_label_full_remotes" not in text
            assert "pin_label_full_devices" not in text

    def test_the_pin_pills_keep_their_kind_colors(self):
        # The color always names the kind of thing the pill points at,
        # never the header it happens to be on: a blue pill is a device,
        # a gold pill is a remote. The two "Pinned:" labels reading the
        # same is exactly why this has to stay split.
        remote = _read("ir-device-list.ts")
        device = _read("ir-device-detail.ts")
        assert ".tone=${PIN_BLUE}" in remote
        assert ".tone=${ORIGIN_COLORS.remote}" in device

    def test_the_trigger_drawer_header_is_left_alone(self):
        # Item 9's scope is the Remote and Device detail headers, no
        # other surfaces. The drawer shares .trh-header, so the new
        # layer is additive (.trh-header.rdetail-top) rather than a
        # rewrite of the base rules the drawer still stands on.
        text = _read("ir-device-list.ts")
        drawer = text.split('<div class="expanded-detail trigger-drawer-detail">', 1)[1]
        drawer = drawer.split("</section>", 1)[0]
        assert 'class="header trh-header"' in drawer
        assert "rdetail-top" not in drawer
        assert 'class="header-left"' in drawer
        assert 'class="trh-count"' in drawer
        assert ".trh-header.rdetail-top {" in text


class TestRemotesGhostTileIsAlwaysCompact:
    """0.10.1 item 6, owner on production after the 0.10.0 release.

    With no named Remote the Remotes ghost tile read "+ Add a Remote /
    Drag a code-set file or click", and flipped to the compact
    "(+) Click to add, or drop a Wig, SmartIR, Flipper, LIRC, or Girr
    file" as soon as one Remote existed. Two causes in one line:
    ir-device-list passed `.empty=${triggerRemotes.length === 0}`, which
    selected a middle "fuller" layout, and that layout's copy was the
    only user-reachable string the 08-16 redline had held back. So a
    fresh install read held English until its first Remote.

    The Remotes grid is never truly empty -- the HAIR Triggers drawer
    always occupies a card -- so the tile always has a neighbour and the
    compact layout is the right one at every count. The fuller layout is
    deleted rather than re-copied: nothing else wanted it, and `spanFull`
    went with it since Devices only ever passed the two together.
    Devices keeps the full layout for the genuine zero-devices case.
    """

    def test_the_remotes_tile_takes_no_empty_binding(self):
        text = _read("ir-device-list.ts")
        remotes = text.split('kind="remote"')[1].split("</ir-ghost-tile>")[0]
        assert ".empty=" not in remotes
        assert ".spanFull=" not in remotes

    def test_devices_keeps_its_zero_devices_layout(self):
        text = _read("ir-device-list.ts")
        assert ".empty=${true}" in text
        assert 'kind="device"' in text

    def test_the_fuller_layout_and_its_held_english_are_gone(self):
        text = _read("ir-ghost-tile.ts")
        assert "hintFuller" not in text
        assert ".gt-tile-fuller {" not in text
        # The retired sentence survives in the class docstring above as
        # history, so the ban is on the code construct, not the words.
        assert 'hintFuller: "' not in text

    def test_span_full_is_retired(self):
        """Checked as code constructs: the file header still names the
        prop as history, by design."""
        text = _read("ir-ghost-tile.ts")
        assert "public spanFull" not in text
        assert "this.spanFull" not in text

    def test_remotes_carries_no_full_layout_copy(self):
        """The remaining held English on the Remotes side was
        unreachable rather than wrong, which is exactly how it came back
        the first time: a string nothing renders is a string nobody
        redlines, waiting for a consumer to reach it. Deleted, so a
        future full-layout Remotes tile has to ask for its copy."""
        text = _read("ir-ghost-tile.ts")
        remote = text.split("    remote: {")[1].split("};")[0]
        assert "title:" not in remote
        assert "hintFull:" not in remote

    def test_a_remotes_tile_handed_empty_renders_compact(self):
        """The component decides the layout now, rather than trusting
        the binding. Without this a future edit to ir-device-list would
        render a Remotes tile with an undefined title."""
        text = _read("ir-ghost-tile.ts")
        assert 'const full = this.empty && this.kind === "device";' in text
        assert "${full" in text
        assert "${this.empty" not in text

    def test_the_compact_hint_is_still_the_localized_one(self):
        """The layout the user now always sees is the redlined one, and
        it reads through t() in all ten dictionaries."""
        text = _read("ir-ghost-tile.ts")
        assert "${t(copy.hintCompactKey)}" in text
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            assert data["ghost.hint_compact_remote"]
            assert data["ghost.hint_compact_device"]
class TestTheGhostTileHasTwoButtons:
    """Owner, 2026-11-13 (ir-2026-11-13-ghost-tile-plus-and-folder.md,
    ir-2026-11-13-go-ghost-tile-kobe.md).

    The whole tile used to be the control: a click anywhere opened the
    Add dialog, and the only way to import from the home page was a
    drop, which a phone has nothing to drag from. The round plus is
    replaced by two square buttons, a plus that opens the Add dialog
    and a folder that opens the file dialog and imports through the
    path a drop uses. A click on the rest of the tile does nothing; a
    drop still imports. Both tiles, Devices and Remotes, and both
    layouts.
    """

    def test_the_buttons_draw_the_tiles_own_edge(self):
        # Owner, 2026-11-14 10:02 PT on VM999 (ir-2026-11-14-ghost-buttons-
        # dashed.md): the buttons dashed like the card, from the card's
        # own value so the two cannot drift. The sheet lives in
        # ghost-tile-styles.ts since 1.5.0, shared with the Plucker.
        text = " ".join(_read("ghost-tile-styles.ts").split())
        edge = "border: var(--gt-edge-width) var(--gt-edge-style) var(--gt-edge-color);"
        assert text.count(edge) == 2
        assert (
            ".gt-tile { --gt-edge-width: 1.5px; --gt-edge-style: dashed; "
            "--gt-edge-color: var(--divider-color);"
        ) in text
        assert ".gt-tile.gt-dragover { --gt-edge-style: solid; }" in text
        btn = text.split(".gt-btn { position: relative;", 1)[1].split("}", 1)[0]
        assert edge in btn
        # The tile's states move the properties, never the border itself.
        styles = text.split("export const ghostTileStyles", 1)[1]
        assert "border-color:" not in styles and "border-style:" not in styles
        # A visible focus ring stays: the dashed edge is not a focus mark.
        assert ".gt-btn:focus-visible { outline: 2px solid currentColor;" in text

    def test_the_buttons_are_the_smaller_size(self):
        # Owner, 2026-11-14 07:56 PT on VM999 (ir-2026-11-14-ghost-buttons-
        # smaller.md): about 20% smaller, 32 to 26 px and 40 to 32 px, the
        # icons with them, and a finger still gets a usable target.
        text = " ".join(_read("ghost-tile-styles.ts").split())
        assert ".gt-btn { position: relative; width: 26px; height: 26px;" in text
        assert ".gt-buttons-lg .gt-btn { width: 32px; height: 32px; border-radius: 6px; }" in text
        assert ".gt-btn svg { width: 14px; height: 14px;" in text
        assert ".gt-buttons-lg .gt-btn svg { width: 18px; height: 18px; }" in text
        assert (
            '@media (pointer: coarse) { .gt-btn::after { content: ""; '
            "position: absolute; inset: -4px; } }"
        ) in text

    def test_the_empty_page_hint_names_the_buttons_and_every_format(self):
        # Owner, 2026-11-14 07:01 PT (ir-2026-11-14-ghost-tile-text-approved.md):
        # the full layout lists the compact tile's formats and points at
        # the buttons above it, not at a click on the tile.
        text = _read("ir-ghost-tile.ts")
        formats = "Wig, SmartIR, Flipper, LIRC, Girr, Harmony, Global Cache, Tasmota, or irdb"
        assert f'hintFull: "Drag a {formats} file here, or use the buttons above",' in text
        assert f'aria: "Add Device -- or drop a {formats} file",' in text
        assert f'aria: "Add Remote -- or drop a {formats} file",' in text
        assert "click to add" not in text
        en = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert en["ghost.hint_compact_device"].endswith(f"{formats} file")

    def test_the_tile_is_no_longer_a_button(self):
        text = _read("ir-ghost-tile.ts")
        render = text.split("render() {", 1)[1]
        assert 'role="group"' in render
        assert 'role="button"' not in render
        assert 'tabindex="0"' not in render
        assert "@click=${this._onClick}" not in text
        assert "@keydown=" not in render

    def test_a_drop_still_lands_on_the_tile(self):
        render = _read("ir-ghost-tile.ts").split("render() {", 1)[1]
        assert "@drop=${this._onDrop}" in render
        assert "@dragover=${this._onDragOver}" in render

    def test_two_native_buttons_in_both_layouts(self):
        text = _read("ir-ghost-tile.ts")
        buttons = text.split("private _renderButtons", 1)[1].split(
            "\n    }\n", 1
        )[0]
        assert buttons.count("<button") == 2
        assert buttons.count('type="button"') == 2
        assert "@click=${this._onAdd}" in buttons
        assert "@click=${this._onFolder}" in buttons
        render = text.split("render() {", 1)[1]
        assert "this._renderButtons(true)" in render
        assert "this._renderButtons(false)" in render

    def test_each_button_is_named_from_existing_strings(self):
        buttons = _read("ir-ghost-tile.ts").split(
            "private _renderButtons", 1
        )[1].split("\n    }\n", 1)[0]
        assert '"device" ? "adddev.heading" : "addtr.heading"' in buttons
        assert 't("wigs.drop.browse")' in buttons
        assert buttons.count("aria-label=") == 2
        assert buttons.count("title=") == 2
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for key in ("adddev.heading", "addtr.heading", "wigs.drop.browse"):
                assert data[key], (name, key)

    def test_the_plus_does_what_the_tile_did(self):
        add = _read("ir-ghost-tile.ts").split("private _onAdd", 1)[1].split(
            "\n    }\n", 1
        )[0]
        assert 'new CustomEvent("add-click"' in add

    def test_the_folder_goes_through_the_drop_path(self):
        """The same event a drop fires, so the host's drop handler does
        the reading, the upload, the supersession offer and the dialog:
        nothing new on the import side."""
        folder = _read("ir-ghost-tile.ts").split("private async _onFolder", 1)[
            1
        ].split("\n    }\n", 1)[0]
        assert "await pickOneFile()" in folder
        assert "if (!file) return;" in folder
        assert '"files-dropped"' in folder
        assert "files: [file]" in folder
        # Nothing on the tile waits for the dialog: the one flag it sets
        # is set only after a file came back, so a cancel changes nothing.
        rest = folder.replace("this.dispatchEvent", "").replace(
            "this._refocusFolder = true;", ""
        )
        assert "this._" not in rest
        assert folder.index("if (!file) return;") < folder.index(
            "this._refocusFolder = true;"
        )

    def test_one_picker_and_one_list(self):
        pick = _read("file-pick.ts")
        assert "export const CODESET_ACCEPT" in pick
        assert "input.accept = CODESET_ACCEPT;" in pick
        assert '"cancel"' in pick
        for name in ("ir-wigs.ts", "ir-ghost-tile.ts"):
            text = _read(name)
            assert 'from "./file-pick.js"' in text, name
            assert ".json,.ir,.conf" not in text, name

    def test_only_the_buttons_take_the_pointer(self):
        text = _read("ghost-tile-styles.ts")
        tile = text.split("\n    .gt-tile {", 1)[1].split("}", 1)[0]
        assert "cursor: default;" in tile
        btn = text.split("\n    .gt-btn {", 1)[1].split("}", 1)[0]
        assert "cursor: pointer;" in btn

    def test_keyboard_focus_on_a_button_lights_the_tile(self):
        """Keyboard focus only: a mouse click leaves the button
        focused, and :focus-within kept the tile lit after it."""
        text = _read("ghost-tile-styles.ts")
        assert ".gt-tile:has(.gt-btn:focus-visible)" in text
        assert ".gt-tile:focus-within" not in text
        assert ".gt-tile:focus-visible" not in text
        assert ".gt-btn:focus-visible" in text

    def test_focus_comes_back_to_the_folder_after_its_import(self):
        """The busy render has no buttons, so the focused folder left
        the page mid-import and a keyboard user landed at the top
        (fresh review, 2026-11-14)."""
        text = _read("ir-ghost-tile.ts")
        folder = text.split("private async _onFolder", 1)[1].split(
            "\n    }\n", 1
        )[0]
        assert "this._refocusFolder = true;" in folder
        updated = text.split("protected updated(", 1)[1].split("\n    }\n", 1)[0]
        assert 'changed.get("busy") === true' in updated
        assert "!this.busy" in updated
        assert '.querySelector<HTMLButtonElement>(".gt-folder")' in updated

    def test_one_import_at_a_time_across_both_tiles(self):
        """_dropBusy is one field for both tiles. A second import while
        the first uploads would move the busy state and clear it early;
        with folder buttons that takes taps alone."""
        drop = _read("ir-device-list.ts").split(
            "private async _onGhostTileDrop", 1
        )[1].split("this._dropBusy = kind;", 1)[0]
        assert "if (this._dropBusy) return;" in drop


class TestTheGhostDropAnswersAReverseSupersession:
    """R3 (issue 11, owner ruled 2026-08-30).

    The drop path used to answer a reverse-supersession result with a
    bare ``return``, which ate the drop: the closet already held a
    newer version of that wig, wigs/upload wrote nothing and said so,
    and the tile just stopped. The bug is as old as the drop path and
    was unreachable until repairs started minting successors, at which
    point the owner dropped a file and watched a spinner turn into
    nothing. Round one's busy state is what made the silence visible.

    What the person is doing on this tile is CREATING A DEVICE, so the
    answer leads with the wig they almost certainly want. Three
    choices, no silent return left anywhere on the path.
    """

    def test_the_silent_return_is_gone(self):
        text = _read("ir-device-list.ts")
        assert "if (result.reverse_supersession) return;" not in text

    def test_the_held_drop_carries_what_a_resend_needs(self):
        """IMPORT THIS FILE ANYWAY has to resend the identical bytes
        under the identical name, and nothing else on this component
        remembers either once the dialog is up."""
        text = _read("ir-device-list.ts")
        state = text.split("_dropSupersede: {", 1)[1].split(
            "} | null = null;", 1
        )[0]
        assert "text: string;" in state
        assert "filename: string;" in state
        assert 'kind: "device" | "remote";' in state

    def test_the_dialog_offers_all_three(self):
        text = _read("ir-device-list.ts")
        block = text.split("private _renderDropSupersede()", 1)[1].split(
            "</ir-confirm-dialog>", 1
        )[0]
        assert 'confirmLabel=${t("supersede.drop_newer_use")}' in block
        assert 'altLabel=${t("supersede.drop_newer_import")}' in block
        assert "@confirmed=${this._onDropUseNewer}" in block
        assert "@alt-action=${this._onDropImportAnyway}" in block
        # Cancel is the dialog's own close, and it has to be wired or
        # the third choice is unreachable.
        assert "@closed=" in block

    def test_import_anyway_resends_the_same_bytes_confirmed(self):
        """Confirmed is the one thing that gets past the reverse check
        server-side; a fresh upload of the same text would be blocked
        again, forever."""
        text = _read("ir-device-list.ts")
        body = text.split("private async _onDropImportAnyway(", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "held.text, held.filename, true" in body

    def test_use_the_newer_one_files_nothing(self):
        """Choosing the successor is not a reason to write the dropped
        file. It goes into the create dialog on the wig already in the
        closet, and the dropped bytes are dropped."""
        text = _read("ir-device-list.ts")
        body = text.split("private _onDropUseNewer(", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert "wigsUpload" not in body

    def test_one_reader_builds_the_row_for_both_answers(self):
        """A landed file's entry and the successor's row are the same
        shape out of the same function on the server, so a second
        reader here would be a second place to get it wrong."""
        text = _read("ir-device-list.ts")
        assert text.count("const wig: WigInfo = {") == 1
        assert "this._offerWig(kind, landed[0]);" in text
        assert "this._offerWig(held.kind, {" in text

    def test_the_confirm_dialogs_third_button_is_opt_in(self):
        """Every other caller of this dialog passes no altLabel and
        must keep rendering exactly two buttons."""
        text = _read("ir-confirm-dialog.ts")
        assert "public altLabel" in text
        assert "${this.altLabel" in text
        assert 'new CustomEvent("alt-action"' in text
class TestTheDetangleSectionIsItsOwnBlock:
    """R4 (issue 12, owner ruled 2026-08-30), superseding the placement
    ruled the day before.

    Round one put the detangle rows under the "Commands (N)" header,
    which read on the box as "the tangles are inside the commands".
    That is a claim about what these rows ARE, and it is the wrong one:
    they are work ABOUT the commands, not commands. The section is now
    its own block, fully above and outside that header, carrying its
    own attention line and at most three rows, and keeping the
    command-row visual language it adopted in round one.
    """

    def test_the_section_sits_above_the_commands_block(self):
        text = _read("ir-device-detail.ts")
        assert text.index("</ir-tangle-section>") < text.index(
            '<div class="commands-section">'
        )

    def test_it_renders_exactly_once(self):
        """Two of them would double every finding on the page."""
        text = _read("ir-device-detail.ts")
        assert text.count("<ir-tangle-section") == 1

    def test_the_commands_header_no_longer_wraps_it(self):
        """The header and the section must not share a parent: the
        block between the Commands header and the command list is the
        exact place this section is no longer allowed to be."""
        text = _read("ir-device-detail.ts")
        block = text.split('<div class="commands-section">', 1)[1].split(
            "</div>", 1
        )[0]
        assert "ir-tangle-section" not in block

    def test_the_section_still_carries_its_own_attention_line(self):
        """Outside the Commands header it has nothing else to announce
        it, so the header line is now load-bearing rather than
        decorative."""
        text = _read("ir-tangle-section.ts")
        assert 't("tangles.section_header")' in text

    def test_the_rows_still_read_as_command_rows(self):
        """The placement changed; the visual language did not. The
        cells keep the command row's three-part top line and the comb
        in the status slot (owner ruling batch, 2026-08-29)."""
        text = _read("ir-tangle-section.ts")
        assert 'class="trow ' in text
        assert 'class="top-line"' in text
        assert "comb-glyph" in text
class TestABucketOpensUnderItsOwnCard:
    """R5 (issue 13, owner ruled 2026-08-30).

    The three panels used to render after the whole card stack, so
    clicking LISTEN opened its rows underneath the DECIDE card. The
    rows then read as DECIDE's rows, which is worse than untidy on a
    surface whose entire job is telling three kinds of work apart. A
    card and the bucket it opens are one block now, and the other
    cards keep their order around it.
    """

    def test_each_card_carries_its_own_bucket(self):
        text = _read("ir-tangle-section.ts")
        block = text.split('class="tcard-block ', 1)[1].split(
            "</div>", 1
        )[0]
        assert "this._renderCard(entry.card, entry.sentence)" in block
        assert "bucket(entry.card)" in block

    def test_no_panel_renders_outside_a_card_block(self):
        """The three elements must appear exactly once each, inside the
        one bucket helper. A second copy anywhere is the old layout
        growing back."""
        text = _read("ir-tangle-section.ts")
        for tag in ("<ir-tangle-fix", "<ir-tangle-listen",
                    "<ir-tangle-decide"):
            assert text.count(tag) == 1

    def test_the_bucket_is_gated_on_the_card_that_owns_it(self):
        text = _read("ir-tangle-section.ts")
        body = text.split("const bucket = (card: CardKey)", 1)[1].split(
            "};", 1
        )[0]
        assert "if (this._open !== card) return nothing;" in body

    def test_the_cards_keep_one_order(self):
        """Built once, in one order, and opening one does not rebuild
        the list differently -- a card that moved when its own bucket
        opened would take the reader's place on the page with it."""
        text = _read("ir-tangle-section.ts")
        body = text.split(
            "const cards: { card: CardKey; sentence: string }[] = [];", 1
        )[1].split("return html`", 1)[0]
        assert body.index('card: "fix"') < body.index('card: "listen"')
        assert body.index('card: "listen"') < body.index('card: "decide"')
class TestTheListenButtonSaysWhatItIsDoing:
    """R6 (issue 14, owner ruled 2026-08-30).

    Clicking LISTEN replaced the button's label with three pulsing
    dots. The owner's read was that the button had gone dark: the dots
    explain nothing, and nothing on the button ever acknowledged the
    press it was sitting there asking for. Three states now, and each
    one says which it is -- idle Listen, a greyed but visibly alive
    wait, and Heard from the moment a press arrives through judgment
    and apply.

    The button moved into the Fix popup on 2026-09-03. It is the same
    button making the same three claims; these pins follow it rather
    than being retired with the card that used to hold it.
    """

    def test_the_button_has_three_states(self):
        """Idle says LISTEN, waiting animates the dots, a landed press
        says HEARD. Round two tried a grayed word for the middle state
        and the owner ruled the dots back (2026-08-30): the dots were
        never the problem, the problem was that nothing acknowledged
        the press, so they ran on and read as a dead button. With HEARD
        arriving at the end they read as what they are."""
        text = _read("ir-signal-editor.ts")
        block = text.split(
            'class="action-btn listen-btn ${this._tangleHeard', 1
        )[1].split("</button>", 1)[0]
        assert 't("tangles.listen_heard")' in block
        assert 't("tangles.listen")' in block
        assert 'class="pulse"' in block
        assert '"pulsing"' in block

    def test_the_grayed_word_treatment_is_gone(self):
        """Superseded the same day it shipped. Leaving the class behind
        would leave two waiting treatments in one file, one of them
        unreachable."""
        for name in ("ir-tangle-listen.ts", "ir-signal-editor.ts"):
            text = _read(name)
            assert ".listen-btn.waiting" not in text, name
            assert "tangle-breathe" not in text, name

    def test_the_dots_hold_still_for_reduced_motion(self):
        """Three dots at rest still read as a distinct state, and the
        button says HEARD when the press lands either way."""
        text = _read("ir-signal-editor.ts")
        assert "@media (prefers-reduced-motion: reduce)" in text
        block = text.split(
            "@media (prefers-reduced-motion: reduce)", 1
        )[1].split("}", 2)[0]
        assert ".pulse .dot" in block

    def test_heard_is_not_faded_out(self):
        """The shared disabled style is a 50 percent fade, which would
        leave the one word the person is waiting to read as the
        faintest thing in the row."""
        text = _read("ir-signal-editor.ts")
        assert ".listen-btn.heard:disabled {" in text

    def test_heard_and_waiting_cannot_both_be_on(self):
        text = _read("ir-signal-editor.ts")
        assert (
            "const waiting = this._tangleListening && !this._tangleHeard;"
            in text
        )

    def test_a_press_that_does_not_settle_returns_to_waiting(self):
        """A garbled press and a mismatch both leave the row listening,
        so the button has to stop saying Heard and go back to asking.
        Without this it would sit on Heard forever while the person
        pressed again."""
        text = _read("ir-signal-editor.ts")
        body = text.split("private async _onTangleEvent(", 1)[1].split(
            "\n    /** A settled press", 1
        )[0]
        assert body.count("this._tangleHeard = false;") == 3, body.count(
            "this._tangleHeard = false;"
        )

    def test_the_apply_path_clears_it_too(self):
        text = _read("ir-signal-editor.ts")
        body = text.split("private async _finishTangleCapture(", 1)[1].split(
            "\n    /** What else this press", 1
        )[0]
        assert "this._tangleHeard = false;" in body

    def test_use_it_anyway_never_claims_a_press_arrived(self):
        """USE IT ANYWAY applies a press already heard and judged; the
        listen button is not reporting anything new during that write,
        and _busy already disables it."""
        text = _read("ir-signal-editor.ts")
        body = text.split("private async _useTangleAnyway(", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert "_tangleHeard" not in body
class TestTheWitnessMatchTranslatesTheField:
    """Issue 18, ship-blocker for the witness flow.

    ``reads_as`` is keyed by map field name, ``coordinates`` by cell
    axis, and the witness comparison read one with the other's key. For
    every temperature cluster the asked value came back undefined, so a
    capture reading exactly the right value went to the ladder. The
    backend side is pinned in test_tangles_listing.py; these hold the
    frontend's mirror of the bridge honest.
    """

    def test_the_frontend_mirrors_the_backends_field_map(self):
        """THE PARITY PIN. Two copies of one table is the arrangement
        that caused this, so the copies are compared rather than
        trusted. A field added on the backend without its mirror makes
        that field's clusters unmatchable in exactly the old way."""
        from custom_components.hair.wig_comb import FIELD_COORDINATE

        text = _read("ir-tangle-copy.ts")
        block = text.split(
            "export const FIELD_COORDINATE", 1
        )[1].split("};", 1)[0]
        mirrored = dict(re.findall(r'(\w+):\s*"(\w+)"', block))
        assert mirrored == FIELD_COORDINATE

    def test_power_is_not_an_axis_on_either_side(self):
        """A cell that does not mention power is on, which is the rule
        pre_read applies, so the mirror applies it too rather than
        reading undefined and calling the press a miss."""
        from custom_components.hair.wig_comb import POWER_FIELD

        text = _read("ir-tangle-copy.ts")
        assert f'export const POWER_FIELD = "{POWER_FIELD}"' in text
        body = text.split("export function claimedFor(", 1)[1].split(
            "\n}", 1
        )[0]
        assert 'coordinates[POWER_FIELD] ?? "on"' in body

    def test_the_witness_branch_asks_for_the_translation(self):
        text = _read("ir-signal-editor.ts")
        branch = text.split("if (isWitness && cluster?.field) {", 1)[1].split(
            "} else {", 1
        )[0]
        assert "claimedFor(cluster.field, coords)" in branch
        assert "sameReading(witnessed, asked)" in branch
        # The exact expression that could never match.
        assert "coords?.[cluster.field]" not in branch

    def test_a_reading_and_a_claim_compare_as_numbers_when_they_are(self):
        """A lattice writes 26 and a reading comes back 26.0. Compared
        as text those are two different temperatures."""
        text = _read("ir-tangle-copy.ts")
        body = text.split("export function sameReading(", 1)[1].split(
            "\n}", 1
        )[0]
        assert "Number(reading)" in body
        assert "Number(claim)" in body
        assert "Number.isFinite(a) && Number.isFinite(b)" in body

    def test_labels_are_not_case_folded(self):
        """Mode and fan vocabularies ride verbatim through this whole
        surface (the 2026-07-29 addendum), so two labels differing only
        in case are two labels, not one."""
        text = _read("ir-tangle-copy.ts")
        body = text.split("export function sameReading(", 1)[1].split(
            "\n}", 1
        )[0]
        assert "toLowerCase" not in body
        assert "String(reading).trim() === String(claim).trim()" in body

    def test_the_ladder_speaks_the_panels_unit(self):
        """T5. The reading is a native lattice value, and quoting it raw
        put "Heard 26" under a row named 79, which reads as the panel
        disagreeing with itself rather than with the remote."""
        text = _read("ir-signal-editor.ts")
        assert "fieldWords(" in text
        body = text.split("const heard = fieldWords(", 1)[1].split(
            ");", 1
        )[0]
        assert "this.matrixUnit" in body
        assert "installUnit(this.hass)" in body

    def test_only_temperature_converts(self):
        """Every other field is a vocabulary label and has no unit to
        convert into."""
        text = _read("ir-tangle-copy.ts")
        body = text.split("export function fieldWords(", 1)[1].split(
            "\n}", 1
        )[0]
        assert 'if (field !== "temperature") return String(value);' in body
        assert "displayTemp(" in body
class TestTheSectionNeverWearsAnotherDevicesListing:
    """Issue 22, wrong-data class.

    The Marantz's page rendered the Panasonic's eleven findings. The
    Marantz's own listing is provably empty, so every row on that page
    was another device's, and every one of them opened a flow that
    would have written somewhere else. The section reset its open card
    and its held plans on a device change and kept the listing itself,
    which is the one piece of state that IS the previous device.
    """

    def test_the_listing_is_dropped_before_the_refetch(self):
        text = _read("ir-tangle-section.ts")
        body = text.split("private _forget(): void {", 1)[1].split(
            "\n    }", 1
        )[0]
        assert "this._listing = null;" in body

    def test_everything_that_belongs_to_the_old_device_goes(self):
        """The listing was the one that mattered and the one that was
        missed, but a held witness plan belongs to one lattice and the
        wig-updated line belongs to the device that was repaired."""
        text = _read("ir-tangle-section.ts")
        body = text.split("private _forget(): void {", 1)[1].split(
            "\n    }", 1
        )[0]
        for field in ("_open", "_witnessPlans", "_justRetired",
                      "_lastWigWrite", "_error"):
            assert f"this.{field} =" in body

    def test_the_device_change_forgets_before_it_asks(self):
        text = _read("ir-tangle-section.ts")
        body = text.split("updated(changed: Map<string, unknown>)", 1)[1].split(
            "\n    }", 1
        )[0]
        assert body.index("this._forget();") < body.index("this._refresh()")

    def test_a_failed_fetch_says_so_instead_of_keeping_the_old_rows(self):
        """Silently keeping the last good listing is the same bug
        arrived at from the other side: rows on screen that describe a
        device nobody is looking at."""
        text = _read("ir-tangle-section.ts")
        body = text.split("private async _refresh()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert "catch (err)" in body
        assert "this._listing = null;" in body
        assert "this._error =" in body

    def test_a_late_answer_for_a_device_we_left_is_dropped(self):
        """Two quick switches can land the first device's response
        after the second has asked. A listing is one device's answer,
        not the newest one."""
        text = _read("ir-tangle-section.ts")
        body = text.split("private async _refresh()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert "const asked = this.deviceId;" in body
        assert body.count("if (this.deviceId !== asked) return;") == 2

    def test_the_section_is_keyed_to_the_device(self):
        """Belt and braces: even if the internal reset were ever
        undone, a keyed switch remounts the element clean."""
        text = _read("ir-device-detail.ts")
        block = text.split("<ir-tangle-section", 1)[0]
        assert block.rstrip().endswith("html`") or "keyed(" in block[-200:]
        assert "keyed(\n                this.device.id," in text

    def test_the_error_line_is_localized(self):
        text = _read("ir-tangle-section.ts")
        assert 't("tangles.load_failed")' in text


class TestTheCommandsListHearsAboutARepair:
    """Issue 17. The section refetches after an apply; the command rows
    above it kept their old props, so the REPAIRED badge only appeared
    after the owner closed the device and opened it again. Round
    three's backend also clears the comb mark when repaired bytes comb
    clean, and TRIGGER is gated on that mark, so the stale rows were
    hiding a button that had just come back."""

    def test_the_detail_listens_for_the_mutation(self):
        text = _read("ir-device-detail.ts")
        assert "@tangle-mutated=${this._onTangleMutated}" in text

    def test_it_refetches_the_device_and_rebuilds_the_rows(self):
        text = _read("ir-device-detail.ts")
        body = text.split(
            "private _onTangleMutated = async (): Promise<void> => {", 1
        )[1].split("};", 1)[0]
        assert "this.api.getDevice(this.device.id)" in body
        assert "this._commandsListVersion++" in body

    def test_it_does_not_fire_the_rebuild_cascade(self):
        """_refresh() dispatches device-changed, which rebuilds this
        element from ir-device-list -- and would close the tangle flow
        the person is standing in after every accept. That cascade is
        the 2026-08-07 bench lesson this file already records.

        Keyed on the EVENT rather than on the word, since P8 added a
        comment that names the cascade in order to say this is not it.
        A pin that a comment can trip is a pin that gets loosened by
        whoever trips it, which is the wrong outcome twice over."""
        text = _read("ir-device-detail.ts")
        body = text.split(
            "private _onTangleMutated = async (): Promise<void> => {", 1
        )[1].split("};", 1)[0]
        assert 'CustomEvent("device-changed"' not in body
        assert "this._refresh()" not in body

    def test_it_hands_the_fresh_device_up_instead(self):
        """P8. The refetch was never the problem. ``device`` is a
        property ir-device-list hands down from its own cache, so the
        fresh device survived only until that list rendered for any
        reason, and then the stale copy came back down and the
        repaired row wore its old bytes again. The child hands its
        copy up on a quiet event that rebuilds nothing."""
        text = _read("ir-device-detail.ts")
        body = text.split(
            "private _onTangleMutated = async (): Promise<void> => {", 1
        )[1].split("};", 1)[0]
        assert 'CustomEvent("device-refreshed"' in body
        assert "detail: { device: fresh }" in body

    def test_the_list_takes_that_copy_for_its_cache(self):
        """The other half. An event nobody listens to fixes nothing."""
        text = _read("ir-device-list.ts")
        assert "@device-refreshed=${this" in text
        body = text.split(
            "private _onExpandedDeviceRefreshed(ev: CustomEvent): void {", 1
        )[1].split("\n    }", 1)[0]
        assert "this._expandedDevice = fresh;" in body
        # Guarded on the id: a refresh that resolves after the person
        # collapsed the card is about a device this element is no
        # longer showing.
        assert "fresh.id !== this.expandedDeviceId" in body
class TestTheOpenBucketIsOneBlockWithItsCard:
    """Issue 19. Round two put the bucket under the right card; it
    still read as a second thing that had appeared near the card rather
    than as the card opening. The bucket painted its own rounded panel,
    with its own background and an 8px gap above it, and DECIDE's work
    area carried a copper left border that was the card chrome leaking
    down. Card and bucket are one surface now."""

    BUCKETS = ("ir-tangle-fix.ts", "ir-tangle-listen.ts",
               "ir-tangle-decide.ts")

    def test_no_bucket_paints_its_own_panel(self):
        for name in self.BUCKETS:
            body = _read(name).split(".work {", 1)[1].split("}", 1)[0]
            assert "margin: 0;" in body, name
            assert "background: none;" in body, name
            assert "border-radius: 0;" in body, name

    def test_the_block_paints_the_box_when_it_is_open(self):
        text = _read("ir-tangle-section.ts")
        body = text.split(".tcard-block.open {", 1)[1].split("}", 1)[0]
        assert "background: var(--primary-background-color)" in body
        assert "border-radius: 4px" in body

    def test_the_cards_corners_join_the_rows_below_it(self):
        """Rounded on top, square where the rows meet it, so the seam
        the old layout showed is gone."""
        text = _read("ir-tangle-section.ts")
        body = text.split(".tcard-block.open .trow {", 1)[1].split("}", 1)[0]
        assert "background: none;" in body
        assert "border-radius: 4px 4px 0 0;" in body

    def test_the_stray_copper_edge_is_gone(self):
        text = _read("ir-tangle-decide.ts")
        assert "border-left: 3px solid var(--tangle-copper" not in text


class TestTheFitGateIsTheDialogsOneMessage:
    """Owner amendment 2026-08-30, from the Komeco QA pass.

    P4 put a red notice where the Perfect Fit action was, and left the
    propose-changes block rendering above it: a yellow box, a checkbox
    and an explanation of attesting, stacked on top of a notice whose
    whole content is that nothing can be attested yet. Two prompts,
    the dead one first.

    Pinned BOTH ways, because the amendment is a pair of claims and
    only one of them is about what disappears.
    """

    @staticmethod
    def _fitting_body():
        text = _read("ir-save-perfect-dialog.ts")
        return text.split("private _renderFitting() {", 1)[1].split(
            "\n    }", 1
        )[0]

    @staticmethod
    def _squash(text):
        """Whitespace-insensitive, so a reflow of this template does
        not read as a behaviour change."""
        return " ".join(text.split())

    def test_the_gate_takes_the_propose_block_down(self):
        body = self._squash(self._fitting_body())
        assert (
            "${this._tanglesBlock ? nothing : this._renderLatticeChanges()}"
            in body
        )

    def test_the_notice_is_the_only_thing_the_head_says(self):
        """The head is the notice OR the ordinary fitting head, never
        both: they are the two branches of one condition, in that
        order. Read as positions rather than by slicing the head out,
        because either branch carries markup of its own and any
        delimiter that closes one of them also closes tags inside
        it."""
        body = self._squash(self._fitting_body())
        head_at = body.index('<div class="fit-head">')
        ternary = body.index("${this._tanglesBlock ?", head_at)
        notice = body.index(
            'tp("tangles.fit_blocked", this._openTangles)', ternary)
        otherwise = body.index(": html`", notice)
        label = body.index("wigs.save.perfect_label", otherwise)
        explainer = body.index("wigs.save.explainer", otherwise)
        assert head_at < ternary < notice < otherwise < label
        assert otherwise < explainer
        # One notice and one ordinary head, not a notice added beside
        # an offer that still renders.
        assert body.count('tp("tangles.fit_blocked"') == 1
        assert body.count("wigs.save.perfect_label") == 1

    def test_the_propose_flow_returns_unchanged_when_the_gate_clears(self):
        """The other half of the amendment, and the one a careless fix
        would break: this is suppressed at the CALL, not gutted. The
        block itself still carries its head, its cell chips and its
        propose checkbox, so a device that combs clean gets back
        exactly what it had."""
        text = _read("ir-save-perfect-dialog.ts")
        body = text.split("private _renderLatticeChanges() {", 1)[1].split(
            "\n    }", 1
        )[0]
        assert "wigs.save.lattice_changed" in body
        assert "wigs.save.propose_lattice" in body
        assert "this._toggleProposeLattice" in body
        assert 'class="lattice-block"' in body
        # And it is reached from exactly one place, which is the
        # condition above. A second unguarded call would put the box
        # back on screen with the gate still up.
        assert text.count("this._renderLatticeChanges()") == 1

    def test_a_succession_still_says_what_it_is_replacing(self):
        """NOT suppressed, and deliberately so. The amendment names
        the propose block; the checklist is a different disclosure,
        and "a succession save is never silent" is a standing rule
        that open tangle rows are not a reason to break. Flagged for
        review rather than assumed either way."""
        body = self._squash(self._fitting_body())
        assert (
            "${this._armed || this._isSuccession ? this._renderList() : \"\"}"
            in body
        )


class TestTheWholeCardOpensIt:
    """Owner ruled 2026-08-30: the card cell is the click target, and
    the right-side button stays as the visual call to action."""

    def test_the_cell_carries_the_handler(self):
        text = _read("ir-tangle-section.ts")
        block = text.split('class="trow ${this._loading', 1)[1].split(
            "<div class=\"top-line\">", 1
        )[0]
        assert "@click=" in block
        assert "this._toggle(card)" in block

    def test_the_chevron_does_not_handle_its_own_click(self):
        """One handler, not two racing. The chevron is inside the cell,
        so a click on it (and Enter on it, since it is a real button)
        lands on the cell by bubbling."""
        text = _read("ir-tangle-section.ts")
        button = text.split('class="tcard-chevron ${card}', 1)[1].split(
            "</button>", 1
        )[0]
        assert "@click=" not in button

    def test_the_chevron_is_still_a_button(self):
        """It is the keyboard control for this row; the clickable cell
        is a mouse convenience on top of it. A control with no word has
        to say what it is some other way, so it carries aria-expanded
        and borrows the card's own sentence as its accessible name,
        which says more than either Fix or Close did."""
        text = _read("ir-tangle-section.ts")
        assert (
            '<button\n                            class="tcard-chevron' in text
        )
        assert 'aria-expanded=${isOpen ? "true" : "false"}' in text
        assert 'aria-labelledby="tname-${card}"' in text
        assert '<div class="name-line" id="tname-${card}">' in text

    def test_the_chevron_hand_rolls_no_chip_anatomy(self):
        """P7 ruled that this control must not grow a private copy of
        the shared chip anatomy. It is not a chip at all now, which
        honours the same ruling by leaving nothing to drift: no border,
        no fill, no type treatment of its own. The shared chip module
        went with the chip it was there for."""
        text = _read("ir-tangle-section.ts")
        assert "tcard-btn" not in text
        assert "actionChipStyles" not in text
        assert "ir-action-chip-styles" not in text
        body = text.split(".tcard-chevron {", 1)[1].split("}", 1)[0]
        assert "border: none;" in body
        assert "background: none;" in body
        for owned_by_a_chip in (
            "font-size:", "text-transform:", "letter-spacing:",
            "border-radius:",
        ):
            assert owned_by_a_chip not in body

    def test_a_loading_section_is_not_clickable(self):
        text = _read("ir-tangle-section.ts")
        block = text.split('class="trow ${this._loading', 1)[1].split(
            "</div>", 1
        )[0]
        assert "if (!this._loading) this._toggle(card);" in block


class TestEveryCardsCallToActionReadsFix:
    """Owner ruled 2026-08-30. The three cards each open a different
    flow, but from the reader's side the offer is the same one: fix
    this. The colors and the comb glyphs are what tell the cards
    apart."""

    def test_the_cards_two_words_retired_with_the_button(self):
        """Fix and Close were the card button's words. A chevron says
        which way it is by pointing, so neither word has a control left
        to sit on and both are gone from all ten files. The ROW's Fix
        button is a different control and keeps its own."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for gone in (
                "tangles.open_fix", "tangles.open_decide", "tangles.close",
            ):
                assert gone not in data, f"{name}: {gone}"
            assert data["tangles.open_listen"], name
        text = _read("ir-tangle-section.ts")
        assert "tangles.close" not in text
        assert "tangles.open_" not in text

    def test_the_chevron_keeps_its_own_card_color(self):
        """Blue FIX, amber LISTEN, copper DECIDE: the colors the comb
        glyph beside it already carries, so the hinge and the glyph
        cannot come to disagree about which card this is. The color
        rides on the button now rather than on a raw svg, because
        ha-svg-icon fills with currentColor."""
        text = _read("ir-tangle-section.ts")
        for card, token in (("fix", "--tangle-blue"),
                            ("listen", "--tangle-amber"),
                            ("decide", "--tangle-copper")):
            body = text.split(
                f".tcard-chevron.{card} {{", 1
            )[1].split("}", 1)[0]
            assert token in body, card

    def test_the_glyphs_still_match_their_cards(self):
        text = _read("ir-tangle-section.ts")
        for card, token in (("fix", "--tangle-blue"),
                            ("listen", "--tangle-amber"),
                            ("decide", "--tangle-copper")):
            body = text.split(
                f".comb-glyph.{card} svg {{", 1
            )[1].split("}", 1)[0]
            assert token in body, card

    def test_the_chevron_points_down_closed_and_up_open(self):
        """Two paths swapped, which is what the Sniffer and Clipper
        cards do. The turned single path it used before said the same
        thing in a way nothing else on the panel said it."""
        section = _read("ir-tangle-section.ts")
        assert "${isOpen\n                                    ? ICON_CHEVRON_UP" \
            in section
        assert "rotate(180deg)" not in section
        icons = _read("ir-icons.ts")
        assert "export const ICON_CHEVRON_DOWN" in icons
        assert "export const ICON_CHEVRON_UP" in icons

    def test_the_rows_underneath_keep_their_fix_buttons(self):
        """Only the card-level open and close changed."""
        listen = _read("ir-tangle-listen.ts")
        assert 't("tangles.open_listen")' in listen
        assert 'class="action-btn fix-btn"' in listen

class TestTheFixPopupOnAListenRow:
    """0.14.1 B1, as descoped by the owner on 2026-09-02.

    A Listen row gets a Fix entry that opens the ordinary command editor
    in a trimmed mode: code box, paste, live validation, carrier snap,
    and the row's own reason line leading the dialog. The fields that
    mean nothing to a repair are not rendered.

    IT IS THE SAME COMPONENT. A person repairing a code and a person
    editing one are doing the same thing to the same bytes, and a second
    dialog would be a second place for the validation and the snap to
    drift apart.

    THE PRESS FLOW JOINED IT on 2026-09-03, which is what the class
    below pins. What stays true here is the paste half: the same
    trimmed dialog, the same shared apply door, the same refusal.
    """

    def test_the_row_can_open_it(self):
        text = _read("ir-tangle-listen.ts")
        assert "this._fixing = row" in text
        assert "<ir-signal-editor" in text
        block = text.split("<ir-signal-editor", 1)[1].split(
            "</ir-signal-editor>", 1
        )[0]
        squashed = " ".join(block.split())
        assert ".tangleTarget=${this._fixing.id}" in squashed
        assert ".tangleReason=${this._reasonText(this._fixing)}" in squashed
        assert "allowSnap" in squashed

    def test_it_serves_flat_and_matrix_rows_alike(self):
        """One row renderer, so both kinds reach it. A matrix row and a
        flat row differ in what their name says, not in how they are
        repaired."""
        text = _read("ir-tangle-listen.ts")
        # The Fix button lives in the shared row body, not behind any
        # cell-versus-command branch.
        body = text.split("private _renderRow(row: TangleRow)", 1)[1]
        assert "this._fixing = row" in body
        assert 'target.kind === "cell"' not in body

    def test_the_inline_press_flow_left_the_card(self):
        """THIS PIN WAS ITS OWN OPPOSITE UNTIL 2026-09-03.

        It stood for the descoped half of 0.14.1: Listen armed in place
        and the popup only pasted. The owner then ruled the other way,
        so the claim is rewritten rather than deleted -- the card is now
        pinned to have NO press flow of its own, which is the same
        boundary guarded from the other side.
        """
        text = _read("ir-tangle-listen.ts")
        assert "this._arm(" not in text
        assert "tangleListen" not in text
        assert 't("tangles.listen")' not in text
        # The popup is where it went, and it kept the word.
        editor = _read("ir-signal-editor.ts")
        assert "this.api.tangleListen(" in editor
        assert 't("tangles.listen")' in editor

    def test_the_trimmed_fields_are_gone_in_the_tangle_context(self):
        """Name, send times and dittos describe a stored command. A
        tangle row is a repair to some bytes, and offering to rename it
        here would offer to rename the wrong thing."""
        text = _read("ir-signal-editor.ts")
        squashed = " ".join(text.split())
        assert "${this._isTangle ? \"\" : html`<div class=\"field\">" in squashed
        assert 'class="field tx-knobs" ?hidden=${this._isTangle}' in squashed
        assert "this.initialObservedRepeatCount > 0 && !this._isTangle" in squashed
        assert "showTriggerNote && !this._isTangle" in squashed

    def test_but_the_ordinary_editor_still_has_them(self):
        """The other half of the same claim: this trimmed a context, not
        the component. Outside the tangle context every field is exactly
        where it was."""
        text = _read("ir-signal-editor.ts")
        assert "editor.pronto_code" in text
        assert "assign.send_times" in text
        assert "assign.ditto_count" in text
        assert "editor.alias_placeholder" in text

    def test_the_popup_pastes_through_the_shared_apply_door(self):
        """No new server surface. Source paste, and a refusal raises the
        same declared-override ladder the capture road raises."""
        text = _read("ir-signal-editor.ts")
        body = text.split("private async _applyToTangle(", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "this.api.tangleApply(" in body
        assert 'source: "paste"' in body
        assert "reading_disagreed_required" in body
        assert "readingDisagreed: true" in body
        assert 't("tangles.use_anyway")' in text


class TestTheProtocolChipDoesNotOfferADeadToggle:
    """0.14.1 B2, and it only makes sense beside A2.

    A matrix state row still decodes as something, often by coincidence.
    The send path now ignores that decode for these rows and always
    replays the stored bytes, so a chip offering to switch between
    decoded and captured offers a choice with one side.

    It keeps SAYING the protocol. What a row decodes as is true, and the
    chip already has a describe-only mode built for the fitting rows, so
    nothing new had to be invented to stop it inviting a press.
    """

    def test_a_matrix_state_row_gets_a_describing_chip(self):
        text = _read("ir-command-row.ts")
        block = text.split("<ir-protocol-chip", 1)[1].split(
            "</ir-protocol-chip>", 1
        )[0]
        # Whitespace-squashed: the template wraps this binding across
        # two lines, and a reflow of it is not a behaviour change.
        squashed = " ".join(block.split())
        assert "?interactive=${!this ._chipIsInformational}" in squashed or (
            "?interactive=${!this._chipIsInformational}" in squashed
        )
        # The matrix half of that predicate, unchanged. The coverage
        # half joined it in GH #134 and is pinned in its own class;
        # what this line holds is that a STATE row still reaches the
        # describing mode, by whatever name the predicate now has.
        text = _read("ir-command-row.ts")
        body = text.split("_chipIsInformational(): boolean {", 1)[1].split(
            "}", 1
        )[0]
        assert "this._isMatrixState" in body
        # Still named, still shown: only the invitation goes away.
        assert ".protocol=${this.command" in squashed

    def test_it_reads_both_fields_the_send_guard_reads(self):
        """A clone keeps source and drops matrix_cell; a saved STATE row
        has historically set source alone. Either field on its own
        leaves a real shape presenting a toggle the backend ignores."""
        text = _read("ir-command-row.ts")
        body = text.split("private get _isMatrixState()", 1)[1].split(
            "\n    }", 1
        )[0]
        assert "matrix_cell != null" in body
        assert 'source === "matrix"' in body

    def test_a_captured_button_keeps_its_live_chip(self):
        """The toggle is real everywhere the decode describes the whole
        signal, which is every ordinary captured button."""
        text = _read("ir-command-row.ts")
        block = text.split("<ir-protocol-chip", 1)[1].split(
            "</ir-protocol-chip>", 1
        )[0]
        assert "@toggle-bypass=" in block
        assert "toggle-tx-raw" in block


class TestTheDimensionWordIsSaidOnce:
    """0.14.1 B4. A swing-bearing matrix rendered "Heat, Fan Low, Swing
    Swing, 61F".

    Vocabulary values are verbatim from the source file and a great many
    lattices spell the swing-is-on value as the word "swing", so
    prefixing every value with its dimension name produced a stutter on
    exactly the files that use the obvious spelling.
    """

    def test_the_composer_collapses_an_exact_repeat(self):
        text = _read("ir-tangle-copy.ts")
        body = text.split("function dimensionWords(", 1)[1].split(
            "\n}", 1
        )[0]
        assert "shown.toLowerCase() === dimension.toLowerCase()" in body
        assert "? dimension" in body

    def test_both_dimensions_go_through_it(self):
        """Fan and swing compose the same way, so the fix cannot hold on
        one of them and rot on the other."""
        text = _read("ir-tangle-copy.ts")
        assert 'dimensionWords("Fan", coords.fan)' in text
        assert 'dimensionWords("Swing", coords.swing)' in text
        assert "`Swing ${titleCase(" not in text
        assert "`Fan ${titleCase(" not in text

    def test_a_real_setting_keeps_its_label(self):
        """The guard that stops this being a regression of its own.
        Only an EXACT match collapses: Wide, Vertical and Full are all
        saying something the bare dimension does not, and Off is
        dropped earlier and never reaches the composer at all.
        """
        text = _read("ir-tangle-copy.ts")
        body = text.split("function dimensionWords(", 1)[1].split(
            "\n}", 1
        )[0]
        # An equality test, not a substring test: "Swing Vertical" must
        # not collapse just because it contains the dimension word.
        assert "includes(" not in body
        assert "startsWith(" not in body
        assert 'coords.swing !== "off"' in text


class TestDecideSaysTrueThingsInWords:
    """Issue 20, from the owner's screenshot of a matrix DECIDE pair:
    "Two buttons are both named 07f385d0-..." over two rows that
    rendered correctly as "Heat, Fan Turbo, Swing Swing, 63/64F". Two
    defects in one line. The name fell back to an id, and the sentence
    itself was untrue of a matrix pair, which shares BYTES rather than
    a name."""

    def test_a_matrix_pair_gets_its_own_sentence(self):
        text = _read("ir-tangle-decide.ts")
        assert 't("tangles.decide_pair_intro_matrix")' in text
        block = text.split('<div class="pair-intro">', 1)[1].split(
            "</div>", 1
        )[0]
        assert "isMatrix" in block

    def test_a_matrix_pair_is_the_one_with_a_cell_in_it(self):
        text = _read("ir-tangle-decide.ts")
        assert 'row.target.kind === "cell"' in text

    def test_the_intro_says_the_rows_own_words(self):
        """The uuid used to be interpolated straight into the
        sentence."""
        text = _read("ir-tangle-decide.ts")
        block = text.split('t("tangles.decide_pair_intro", {', 1)[1].split(
            "})", 1
        )[0]
        assert "this._displayName(rowA)" in block
        assert "command_id" not in block

    def test_the_rename_box_does_not_open_on_a_uuid(self):
        text = _read("ir-tangle-decide.ts")
        body = text.split("private _startRename(", 1)[1].split(
            "\n    }", 1
        )[0]
        assert "this._displayName(row)" in body
        assert "command_id" not in body

    def test_the_matrix_sentence_names_nothing(self):
        """It cannot: the two states have different names and that was
        never the problem with them."""
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.decide_pair_intro_matrix"] == (
            "These two states carry the same code."
        )
        assert "{" not in data["tangles.decide_pair_intro_matrix"]


class TestKeepBothSettlesThePair:
    """Issue 21, ruled 2026-08-30. Enter used to resolve the whole pair
    and move on, which answers the question on the person's behalf, and
    nothing on the row said the name could be clicked at all."""

    def test_enter_commits_the_text_and_nothing_else(self):
        text = _read("ir-tangle-decide.ts")
        body = text.split("private async _commitRename(", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "this._names = new Map(this._names).set(row.id, name);" in body
        assert "_resolved" not in body

    def test_keep_both_is_what_settles_it(self):
        text = _read("ir-tangle-decide.ts")
        body = text.split("_keepBoth(pair", 1)[1].split("\n    }", 1)[0]
        assert '"kept"' in body

    def test_keep_both_records_the_answer(self):
        """SUPERSEDES test_keep_both_writes_nothing (issue 23, ruled
        for the pre-release).

        The old rule was that the rename had already written and a
        kept pair had nothing left to save. That was wrong about what
        a kept pair IS. Settling it in a member field meant the
        decision lived exactly as long as the panel stayed open:
        reload and the same pair asked the same question again, with
        the person's answer nowhere on the device. KEEP is the
        endpoint that exists to record it."""
        text = _read("ir-tangle-decide.ts")
        body = text.split("_keepBoth(pair", 1)[1].split("\n    }", 1)[0]
        assert "this.api.tangleKeep(" in body
        assert "_emitMutated(" in body

    def test_it_answers_both_rows_in_one_call(self):
        """One decision about two rows is one save and one successor
        wig. Answering them one at a time would mint two."""
        text = _read("ir-tangle-decide.ts")
        body = text.split("_keepBoth(pair", 1)[1].split("\n    }", 1)[0]
        assert "pair.rows.map((row) => row.id)" in body
        assert "this.api.tangleKeep(\n                this.deviceId, ids, true)" in body

    def test_a_refused_answer_does_not_look_settled(self):
        """The failure mode this whole item is about, arrived at from
        the other side: a card that says kept while the device knows
        nothing about it. The resolved mark is written INSIDE the try,
        after the call returns, and a refusal surfaces instead."""
        text = _read("ir-tangle-decide.ts")
        body = text.split("_keepBoth(pair", 1)[1].split("\n    }", 1)[0]
        assert "} catch (err) {" in body
        assert "this._error = " in body
        assert body.index('"kept"') < body.index("} catch (err) {")

    def test_keep_both_is_dark_until_the_names_actually_differ(self):
        text = _read("ir-tangle-decide.ts")
        assert (
            "this._displayName(rowA) !== this._displayName(rowB)" in text
        )
        block = text.split('class="action-btn keep-both"', 1)[1].split(
            "</button>", 1
        )[0]
        assert "?disabled=${!namesDiffer" in block

    def test_a_kept_pair_does_not_claim_a_duplicate_was_removed(self):
        text = _read("ir-tangle-decide.ts")
        block = text.split('<div class="pair-intro done">', 1)[1].split(
            "</div>", 1
        )[0]
        assert '"tangles.decide_kept"' in block
        assert '"tangles.decide_removed"' in block
        assert 'settled === "kept"' in block

    def test_each_editable_name_carries_a_pencil(self):
        text = _read("ir-tangle-decide.ts")
        assert "renderEditBtn(" in text
        assert 't("cmdrow.rename")' in text

    def test_a_cell_gets_no_pencil(self):
        """A lattice cell has no name of its own to change; its pair is
        about the bytes two states share, so the pencil would open a
        box that cannot answer the question."""
        text = _read("ir-tangle-decide.ts")
        assert 'const renameable = row.target.kind === "command";' in text
        assert "editing || !renameable" in text

    def test_the_hint_tells_people_the_name_is_clickable(self):
        text = _read("ir-tangle-decide.ts")
        assert 't("tangles.decide_pair_hint")' in text
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.decide_pair_hint"] == (
            "Click a name to change it, or delete the extra."
        )


class TestDecidesRowActionsAreTheStandardOnes:
    """T12 and T14. The send button was already the shipped one and is
    pinned here so it stays that way; the delete affordance was a text
    button with a bespoke inline confirm bar and is now the panel's own
    trash can and confirm dialog."""

    def test_the_send_button_is_the_shipped_one_unforked(self):
        text = _read("ir-tangle-decide.ts")
        assert 'import "./ir-test-button.js";' in text
        assert "<ir-test-button" in text
        block = text.split("<ir-test-button", 1)[1].split("</ir-test-button>", 1)[0]
        assert ".send=${() => this._send(row)}" in block
        assert '.idleLabelKey=${"tangles.send"}' in block

    def test_it_is_wired_exactly_as_the_fix_rows_wire_it(self):
        """Unforked means the same component AND the same contract."""
        decide = _read("ir-tangle-decide.ts").split("<ir-test-button", 1)[1]
        fix = _read("ir-tangle-fix.ts").split("<ir-test-button", 1)[1]
        for needle in (".send=", ".idleLabelKey=${\"tangles.send\"}"):
            assert needle in decide.split("</ir-test-button>", 1)[0]
            assert needle in fix.split("</ir-test-button>", 1)[0]

    def test_delete_is_the_panels_trash_can(self):
        text = _read("ir-tangle-decide.ts")
        assert 'class="trash-btn"' in text
        assert "ICON_TRASH" in text
        assert "trashButtonStyles" in text
        assert 't("cmdrow.delete_title")' in text

    def test_delete_asks_the_standard_confirm(self):
        text = _read("ir-tangle-decide.ts")
        assert "<ir-confirm-dialog" in text
        assert 't("devdetail.del_cmd_title")' in text
        assert 't("devdetail.del_cmd_msg"' in text
        assert ".destructive=${true}" in text

    def test_the_bespoke_confirm_bar_is_gone(self):
        text = _read("ir-tangle-decide.ts")
        assert "confirmbar" not in text

    def test_the_keys_the_old_affordance_used_are_gone_everywhere(self):
        """Left behind they would be three dead strings in ten files,
        and the next reader would have to work out which surface they
        belonged to."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for key in ("tangles.delete", "tangles.delete_confirm",
                        "tangles.cancel"):
                assert key not in data, f"{name}: {key}"
class TestTheListenCardSaysFix:
    """Owner ruling 2026-08-30, copy. The card said the presses would
    "finish these", which describes the flow rather than what the
    person gets out of it. Every other card on this surface offers to
    fix something; this one now says so too."""

    def test_english_reads_as_ruled(self):
        """Owner ruled again 2026-09-04: SHOULD, not WILL. The presses
        are the person's to make and the panel cannot promise what a
        receiver will hear."""
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.card_listen.other"] == (
            "{count} presses from your remote should fix these codes."
        )
        assert data["tangles.card_listen.one"] == (
            "{count} press from your remote should fix this code."
        )

    def test_every_variant_in_every_language_moved(self):
        """Including pl and ru's few and many, which a sweep that only
        looked for one and other would have left saying finish."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            variants = [
                key for key in data
                if key.startswith("tangles.card_listen.")
            ]
            assert variants, name
            for key in variants:
                assert "{count}" in data[key], f"{name}: {key}"

    def test_the_one_variant_keeps_its_count(self):
        """A hard "1" is safe in English, where the one-category is
        exactly one. Russian's one-category covers 1, 21, 31 and so on,
        so a literal there would read "1 press" beside twenty-one of
        them. With the placeholder it renders the ruled sentence for
        every case English's own one-variant covers, and stays true
        everywhere else."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            assert "{count}" in data["tangles.card_listen.one"], name


class TestTheListenRowHasOneButton:
    """Owner ruled 2026-09-03. A Listen row carried three controls to
    one job -- an inline Listen, a Skip for now, and the 0.14.1 Fix
    that opened the paste popup -- and two of them could only do half
    of it. The row now offers Fix and nothing else.
    """

    def test_the_row_renders_exactly_one_action(self):
        text = _read("ir-tangle-listen.ts")
        body = text.split("private _renderRow(row: TangleRow)", 1)[1]
        body = body.split("static styles", 1)[0]
        assert body.count("<button") == 1, body.count("<button")
        assert 't("tangles.open_listen")' in body

    def test_the_one_button_wears_the_cards_own_word(self):
        """Every card on this surface says Fix. This one is not an
        exception now that it is the only control on the row."""
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.open_listen"] == "Fix"

    def test_skip_for_now_is_gone_from_the_surface(self):
        """Closing the popup is the skip. It records nothing and the
        row stays, so there is nothing for a control to say."""
        text = _read("ir-tangle-listen.ts")
        assert "tangles.skip_for_now" not in text
        assert "_skip(" not in text
        assert '"skipped"' not in text

    def test_no_card_logic_waits_for_every_row_to_settle(self):
        """Rows are independent. The all-settled sweep was what made a
        row's fate the card's business, and it was also the only thing
        holding the closing line hostage."""
        text = _read("ir-tangle-listen.ts")
        assert "_maybeClose" not in text
        assert "allSettled" not in text
        assert "_closing" not in text

    def test_the_retired_strings_are_gone_from_all_ten(self):
        """Left behind they would be two dead strings in ten files, and
        the next reader would have to work out which surface they
        belonged to."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for key in ("tangles.skip_for_now", "tangles.listen_captured"):
                assert key not in data, f"{name}: {key}"

    def test_the_words_the_flow_still_needs_survived(self):
        """The retirement was two keys, not a sweep. Everything the
        relocated ladder says is still there, in every language."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for key in (
                "tangles.listen",
                "tangles.listen_heard",
                "tangles.listen_garbled",
                "tangles.listen_timeout",
                "tangles.use_anyway",
            ):
                assert key in data, f"{name}: {key}"


class TestThePopupOwnsTheWholeLadder:
    """The substance of the round: arm, teardown, read-back, the
    plain-words mismatches, the three-miss answer and the timeout all
    moved into the editor's tangle context with their behaviour intact.

    They are pinned here as the flow, not as a file layout, because the
    ruling was that the BEHAVIOUR survives the move.
    """

    def _flow(self) -> str:
        return _read("ir-signal-editor.ts")

    def test_a_clean_press_applies_it(self):
        """No accept step and no second gesture: a press that reads as
        this row's own state is the repair, so it is written and the
        popup gets out of the way."""
        text = self._flow()
        body = text.split("private async _onTangleEvent(", 1)[1]
        body = body.split("private async _finishTangleCapture", 1)[0]
        assert "if (good) {" in body
        assert "await this._finishTangleCapture(capture.pronto, false);" in body
        settle = text.split("private async _finishTangleCapture(", 1)[1]
        settle = settle.split("private async _planCascade", 1)[0]
        assert "this.api.tangleApply(" in settle
        assert 'source: "capture"' in settle
        assert "sendsFired: 0" in settle

    def test_a_mismatch_says_what_was_heard(self):
        """And says it in the panel's unit, which is the whole of T5:
        quoting the lattice value raw put "Heard 26" under a row named
        79 and read as the panel disagreeing with itself."""
        text = self._flow()
        body = text.split("private async _onTangleEvent(", 1)[1]
        assert "const heard = fieldWords(" in body
        assert "this.matrixUnit," in body
        assert "installUnit(this.hass)," in body
        squashed = " ".join(body.split())
        assert 't(`tangles.listen_mismatch_${rung}`, { heard })' in squashed
        assert 't(`tangles.listen_mismatch_${rung}_noread`)' in squashed

    def test_a_witness_row_is_judged_on_its_field_not_on_matches(self):
        """Bench finding 1. A legitimate witness press can honestly read
        matches false, because it demonstrates a value from another
        cell's coordinates."""
        text = self._flow()
        body = text.split("private async _onTangleEvent(", 1)[1]
        assert 'cluster?.mechanic === "witness"' in body
        assert "const asked = claimedFor(cluster.field, coords);" in body
        assert "good = sameReading(witnessed, asked);" in body
        # And the flat wig's unreadable verdict is still not a miss.
        # The ternary became an if on 2026-09-04, when the OTHER null
        # -- a mapped wig whose map could not read the press -- stopped
        # being accepted with it. The flat half of the claim is
        # unchanged and is what this line still holds: with no map,
        # tangleMapped is false and the press goes straight through.
        assert "if (claim === null || claim === undefined) {" in body
        assert (
            "good = !(this.tangleMapped && "
            "capture.verdict.protocol === null);"
        ) in body

    def test_three_misses_offer_use_it_anyway(self):
        text = self._flow()
        body = text.split("private async _onTangleEvent(", 1)[1]
        assert "const rung = misses >= 3 ? 3 : misses === 1 ? 1 : 2;" in body
        assert 'this._raiseTangleLadder(capture.pronto, "capture");' in body
        assert 't("tangles.use_anyway")' in text

    def test_and_saying_yes_records_the_press_it_was_raised_for(self):
        """The bytes the ladder applies are the ones that were HEARD,
        never the row's own still-wrong bytes and never whatever ended
        up in the box, and they go out declared."""
        text = self._flow()
        body = text.split("private async _useTangleAnyway(", 1)[1]
        body = body.split("\n    /**", 1)[0]
        assert "const pronto = this._tangleLadderPronto;" in body
        assert 'this._tangleLadderSource === "capture"' in body
        assert "await this._finishTangleCapture(pronto, true);" in body
        settle = text.split("private async _finishTangleCapture(", 1)[1]
        assert "readingDisagreed: true" in settle

    def test_the_timeout_says_so(self):
        """And does not call the dead unsubscribe on the way (issue 4)."""
        text = self._flow()
        body = text.split("private async _onTangleEvent(", 1)[1]
        head = body.split("const capture =", 1)[0]
        assert 'event.type === "tangle_listen_timeout"' in head
        assert "this._tangleUnlisten = null;" in head
        assert 't("tangles.listen_timeout")' in head

    def test_a_garbled_press_is_not_a_miss(self):
        """Nothing was read, so there is nothing to disagree with and
        the ladder does not advance."""
        text = self._flow()
        body = text.split("private async _onTangleEvent(", 1)[1]
        garbled = body.split("if (!capture.decoded) {", 1)[1]
        garbled = garbled.split("}", 1)[0]
        assert 't("tangles.listen_garbled")' in garbled
        assert "_tangleMisses" not in garbled

    def test_closing_the_popup_drops_the_arm(self):
        """Closing IS the skip, and a skip that left the server armed
        would spend the next press on a row nobody is looking at."""
        text = self._flow()
        body = text.split("disconnectedCallback(): void {", 1)[1]
        body = body.split("\n    private", 1)[0]
        assert "void this._tangleTeardown();" in body

    def test_the_paste_road_is_untouched(self):
        """0.14.1's half, re-pinned from this side: same door, same
        source, same refusal, and a cross-reading paste still needs the
        declaration before it is written."""
        text = self._flow()
        body = text.split("private async _applyToTangle(", 1)[1]
        body = body.split("\n    /** The ladder, from either road", 1)[0]
        assert "this.api.tangleApply(" in body
        assert 'source: "paste"' in body
        assert "reading_disagreed_required" in body
        assert 'this._raiseTangleLadder(this._pronto, "paste");' in body

    def test_a_paste_never_claims_a_press(self):
        """The closing receipt says "Got your press. N codes replaced".
        A paste that added itself to that tally would put words in the
        person's hands they never did."""
        text = self._flow()
        paste = text.split("private async _applyToTangle(", 1)[1]
        paste = paste.split("\n    /** The ladder, from either road", 1)[0]
        assert "this._afterTangleApply(result, 0, 0);" in paste
        press = text.split("private async _finishTangleCapture(", 1)[1]
        press = press.split("private async _planCascade", 1)[0]
        assert "this._afterTangleApply(result, 1, gained);" in press


class TestTheCascadeStillReachesThePerson:
    """A press that licenses more fixes has to say so. LISTEN used to
    say it when every row in the card had settled, which is exactly the
    logic the one-button ruling removed, so it says it on the apply
    instead -- on the section, beside the Fixes ready card it points
    at, which is where the person is looking once the popup closes.
    """

    def test_the_press_reports_what_it_licensed(self):
        text = _read("ir-signal-editor.ts")
        plan = text.split("private async _planCascade(", 1)[1]
        assert "this.api.tanglePlan(" in plan
        assert 'cluster?.mechanic !== "witness"' in plan
        assert "tangle-batch-planned" in plan
        assert "return gained;" in plan

    def test_only_a_press_carries_a_gain(self):
        """A paste is bytes somebody already had; a plan built off one
        would be claiming the remote did something it did not."""
        text = _read("ir-signal-editor.ts")
        paste = text.split("private async _applyToTangle(", 1)[1]
        paste = paste.split("\n    /** The ladder, from either road", 1)[0]
        assert "_planCascade" not in paste

    def test_the_section_holds_it_and_renders_it(self):
        text = _read("ir-tangle-section.ts")
        assert "_cascade: { count: number; gained: number } | null" in text
        handler = text.split("private _handleMutated =", 1)[1]
        handler = handler.split("private _handleBatchPlanned", 1)[0]
        assert "const gained = ev.detail.gained ?? 0;" in handler
        assert "this._cascade = { count: this._pressReplaced, gained };" in handler

    def test_the_line_is_in_the_rendered_template(self):
        """Not in a branch that only a settled card could reach: it
        renders from the section's own body, above the cards."""
        text = _read("ir-tangle-section.ts")
        body = text.split("protected render()", 1)[1]
        body = body.split("private _renderCard(", 1)[0]
        squashed = " ".join(body.split())
        assert "${this._cascade ? html`<div class=\"cascade-line\">" in squashed
        assert 'tp("tangles.listen_closing", this._cascade.count, {' in squashed
        assert "gained: this._cascade.gained," in squashed

    def test_the_sentence_still_names_where_the_fixes_went(self):
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        for key in ("tangles.listen_closing.one", "tangles.listen_closing.other"):
            assert "{gained}" in data[key]
            assert "Fixes ready" in data[key]

    def test_the_two_older_receipts_are_untouched(self):
        """"Your wig has been updated." and the fixed count still land
        on the section exactly as they did."""
        text = _read("ir-tangle-section.ts")
        assert 'tp("tangles.listen_receipt", this._pressReplaced)' in text
        assert 't("tangles.updated")' in text
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.updated"] == "Your wig has been updated."
        assert "Your wig has been updated." in data["tangles.listen_receipt.one"]

    def test_a_device_change_forgets_it(self):
        """It belongs to the device that was just repaired."""
        text = _read("ir-tangle-section.ts")
        forget = text.split("private _forget(): void {", 1)[1]
        forget = forget.split("}", 1)[0]
        assert "this._cascade = null;" in forget


class TestThePopupLeadsWithThePressRoad:
    """Owner walkthrough, 2026-09-03, finding 1.

    Landing on the Fix popup showed a large code box first with Listen
    beneath it, which reads as "paste something" and buries the road
    most repairs actually take. The ruled order in the tangle context is
    the reason line, one plain sentence, the Listen affordance, then the
    code box.

    ORDER ONLY. Nothing was added to the dialog or taken out of it, and
    the ordinary editor keeps the sequence it has always had, which the
    second pin holds.
    """

    def _dialog(self) -> str:
        text = _read("ir-signal-editor.ts")
        squashed = " ".join(text.split())
        # The window's body is built once and wrapped in <ha-dialog>, or
        # handed whole to the Clipper's add window when embedded.
        return squashed.split("const body = html`", 1)[1].split(
            "if (this.embedded) return body;", 1
        )[0]

    def test_the_tangle_context_renders_in_the_ruled_order(self):
        """The reason left the body for the window's header and the
        press button left for the footer. What is left in the body, in
        order, is the sentence, whatever the press flow last said, and
        the code box."""
        dialog = self._dialog()
        assert 'class="tangle-reason"' not in dialog
        intro = dialog.index("this._renderTangleIntro()")
        status = dialog.index("this._renderTangleStatus()")
        box = dialog.index("this._renderCodeBox()")
        assert intro < status < box, (intro, status, box)

    def test_the_command_editor_leads_with_replace_and_the_rest_with_the_box(self):
        """The other half of the same claim: a context was reordered,
        not the component. In the command editor "Replace this code" and
        its Listen sit above the box (windowed receivers, round 3, owner
        2026-10-19), so the box, its validation, its pill and its snap
        read together. Creating or editing a signal has no Replace block,
        and the box leads as before."""
        dialog = self._dialog()
        assert (
            "html`${this._renderReplace()} ${this._renderCodeBox()}`" in dialog
        )
        assert ": html`${this._renderCodeBox()}`}" in dialog

    def test_the_orders_are_one_ternary_chain(self):
        """The repair, the command editor, and everything else: three
        arrangements in one expression, so there is no fourth to drift
        into."""
        dialog = self._dialog()
        assert (
            "${this._isTangle ? html`${this._renderTangleIntro()} "
            "${this._renderTangleStatus()} ${this._renderCodeBox()}` "
            ": this._isCommand ? html`${this._renderReplace()} ${this._renderCodeBox()}` "
            ": html`${this._renderCodeBox()}`}"
        ) in dialog

    def test_the_validation_still_follows_the_box_it_describes(self):
        dialog = self._dialog()
        assert dialog.index("this._renderCodeBox()") < dialog.index(
            "this._renderFeedback()"
        )

    def test_the_box_carries_no_label_in_a_repair(self):
        """Owner ruled 2026-09-03. The sentence above the box already
        says what it holds and what to do with it, so the label over it
        was a third line saying one thing. The ordinary editor keeps
        its own label, and the retired string is gone from en.json."""
        text = _read("ir-signal-editor.ts")
        box = text.split("private _renderCodeBox()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "tangles.popup_code_label" not in box
        assert 't(this.embedded ? "addcode.code_label" : "editor.pronto_code")' in box
        assert '${this._isTangle\n                    ? ""' in box
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert "tangles.popup_code_label" not in data

    def test_the_box_is_held_back_until_it_is_touched(self):
        """Muted and short on landing, an ordinary field once focused.
        The JS sizing has to honour it too: it fits the box to its
        content, so a long Pronto would tower over the press road no
        matter what the stylesheet said."""
        text = _read("ir-signal-editor.ts")
        box = text.split("private _renderCodeBox()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "const held = this._isTangle && !this._codeFocused;" in box
        assert "@focus=${() => (this._codeFocused = true)}" in box
        assert "@blur=${() => (this._codeFocused = false)}" in box
        assert "textarea.held {" in text
        assert "textarea.held:focus {" in text
        sizing = text.split("updated(): void {", 1)[1].split("\n    }", 1)[0]
        assert "const held = this._isTangle && !this._codeFocused;" in sizing
        assert "held ? 96" in sizing

    def test_the_box_does_not_take_the_cursor_in_a_repair(self):
        """Autofocus would put the caret in the very field the ruling
        de-emphasised, which is the old landing view by another road."""
        text = _read("ir-signal-editor.ts")
        box = text.split("private _renderCodeBox()", 1)[1].split(
            "\n    private", 1
        )[0]
        assert "?autofocus=${!this._isTangle}" in box
        assert "autofocus\n" not in box

    def test_the_sentence_is_a_locale_string_in_all_ten(self):
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            assert "tangles.popup_intro" in data, name

    def test_english_reads_as_ruled(self):
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.popup_intro"] == (
            "To fix this, listen to a live press from your remote or "
            "paste the proper code into the box below."
        )

    def test_every_sentence_is_its_own_language(self):
        """The pin that held every translation to that file's own
        Listen word retired with the sentence that quoted it: the ruled
        English names no button now, it describes the action. What
        stays checkable is that ten files say ten different things."""
        seen = {}
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            seen[name] = data["tangles.popup_intro"]
        assert len(set(seen.values())) == len(seen), seen

    def test_the_new_strings_carry_no_dashes(self):
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            value = data["tangles.popup_intro"]
            for bad in ("\u2014", "\u2013", " -- "):
                assert bad not in value, f"{name}: {bad!r}"

class TestTheListRendersWhatTheCountCounted:
    """Owner walkthrough, 2026-09-03, finding 2, on the surface.

    The section recomputes the listen rows from the freshly refetched
    listing and the header sentence counts THAT array. The card was
    rendering a copy of it taken once in connectedCallback, and a card
    whose bucket stays open is never re-created, so the copy never
    caught up. One list, two readers, two answers.

    THE COPY IS THE BUG, so it is pinned gone rather than pinned
    refreshed. An array read by both cannot disagree with itself, and
    there is no refresh path left to forget.
    """

    def test_the_card_renders_the_rows_it_was_given(self):
        text = _read("ir-tangle-listen.ts")
        assert "${this.rows.map((row) => this._renderRow(row))}" in text

    def test_it_holds_no_copy_of_them(self):
        """THIS IS THE PIN THAT FAILS ON THE WALKTHROUGH BUILD. The
        copy and the one hook that filled it are both gone."""
        text = _read("ir-tangle-listen.ts")
        assert "_snapshot" not in text
        assert "connectedCallback" not in text

    def test_the_section_counts_the_same_array_it_hands_down(self):
        text = _read("ir-tangle-section.ts")
        body = text.split("protected render()", 1)[1]
        assert "const listenRows = bucketListenRows(" in body
        assert ".rows=${listenRows}" in body
        assert 'tp("tangles.card_listen", listenRows.length)' in body


class TestTheFixWindowRedesign:
    """Owner's bench walk of the popup, 2026-09-03.

    Six changes to the TANGLE context of ir-signal-editor and none to
    the ordinary editor: the reason takes the window's header, the
    sentence is rewritten, the code box loses its heading and its
    label, Listen moves to the footer's lower left, Create turns green,
    and the card above opens with a chevron instead of a word.

    THE ORDINARY EDITOR IS THE CONTROL GROUP. Every pin here that says
    a thing left the repair has a partner saying it is still where it
    was for everyone else.
    """

    def _dialog(self) -> str:
        text = _read("ir-signal-editor.ts")
        squashed = " ".join(text.split())
        # The window's body is built once and wrapped in <ha-dialog>, or
        # handed whole to the Clipper's add window when embedded.
        return squashed.split("const body = html`", 1)[1].split(
            "if (this.embedded) return body;", 1
        )[0]

    def test_the_reason_is_the_windows_header(self):
        """It was a light gray line inside the body under a title that
        read Create signal over a repair. It is the header now, in the
        slot and the treatment every other window in the panel uses for
        one, and the wrong title is gone with it."""
        text = _read("ir-signal-editor.ts")
        block = text.split("const heading =", 1)[1].split(";", 1)[0]
        assert "this._isTangle && this.tangleReason" in block
        assert "? this.tangleReason" in block
        # The fallback for every other context, and for a row whose
        # check class this build has no sentence for, is untouched.
        for key in ("editor.edit_command", "editor.edit_signal",
                    "editor.create_signal"):
            assert key in block, key
        assert 'heading=${heading}' in " ".join(text.split())
        assert 'class="tangle-reason"' not in text

    def test_listen_sits_in_the_footer(self):
        """Lower left, on the line where the window's other two
        decisions are made, ahead of the spacer that holds Cancel and
        the primary to the right."""
        dialog = self._dialog()
        actions = dialog.split('<div class="dialog-actions">', 1)[1]
        listen = actions.index("this._renderTangleListenButton()")
        spacer = actions.index('<span class="spacer">')
        cancel = actions.index("common.cancel")
        assert listen < spacer < cancel, (listen, spacer, cancel)
        # And nowhere else: the body's press block is gone.
        assert "_renderTangleListen()" not in dialog

    def test_the_dots_moved_with_the_button(self):
        """Owner ruling with a pin behind it (issue 14). Three states,
        and the middle one animates."""
        text = _read("ir-signal-editor.ts")
        button = text.split(
            "private _renderTangleListenButton()", 1
        )[1].split("\n    /**", 1)[0]
        assert 'class="pulse"' in button
        assert button.count('<span class="dot">') == 3
        assert 't("tangles.listen")' in button
        assert 't("tangles.listen_heard")' in button
        assert "@media (prefers-reduced-motion: reduce)" in text
        reduced = text.split(
            "@media (prefers-reduced-motion: reduce)", 1
        )[1].split("}", 2)[0]
        assert ".pulse .dot" in reduced

    def test_the_corner_button_reads_bright(self):
        """It keeps the amber it has worn on this surface all along:
        the Fix chip that opens this window and the dots inside this
        very button are the same yellow. HEARD's green still wins,
        because it is declared after."""
        text = _read("ir-signal-editor.ts")
        amber = text.index(".dialog-actions .listen-btn {")
        body = text[amber:].split("}", 1)[0]
        assert "--tangle-amber" in body
        assert text.index(".listen-btn.heard {") > amber

    def test_the_press_flows_line_stays_on_the_press_road(self):
        """The button went to the footer; what the flow says did not,
        because a footer has no room for a sentence. It renders only
        when there is something to say."""
        text = _read("ir-signal-editor.ts")
        status = text.split("private _renderTangleStatus()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert 't("editor.listen_hint")' in status
        assert "this._tangleMessage" in status
        assert "if (!line) return \"\";" in status

    def test_create_is_green_in_a_repair(self):
        text = _read("ir-signal-editor.ts")
        assert 'class="action-btn create-btn ${this._isTangle' in text
        body = text.split(".create-btn.tangle {", 1)[1].split("}", 1)[0]
        assert "#2e7d32" in body

    def test_the_ordinary_editor_keeps_its_copper_create(self):
        """The green is a two-class rule on top, so every other dialog
        that uses this button, and this one outside a repair, is
        untouched."""
        text = _read("ir-signal-editor.ts")
        body = text.split("\n        .create-btn {", 1)[1].split("}", 1)[0]
        assert "#b87333" in body

    def test_replace_this_code_is_gone_from_the_repair(self):
        """It was a heading over a block whose only member has left for
        the footer, and it said what the sentence above it now says.
        The ordinary editor's Replace block keeps it."""
        text = _read("ir-signal-editor.ts")
        tangle = text.split(
            "private _renderTangleListenButton()", 1
        )[1].split("private _renderCodeBox()", 1)[0]
        assert "editor.replace_title" not in tangle
        ordinary = text.split("private _renderReplace()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert 't("editor.replace_title")' in ordinary
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["editor.replace_title"] == "Replace this code"

    def test_the_ordinary_editors_layout_is_untouched(self):
        """The control group, in one pin: in the command editor the
        Replace block leads (round 3, owner 2026-10-19), the box follows
        with its own label, and the press button is inside the Replace
        block rather than in the footer."""
        text = _read("ir-signal-editor.ts")
        dialog = self._dialog()
        assert (
            "html`${this._renderReplace()} ${this._renderCodeBox()}`"
            in dialog
        )
        box = text.split("private _renderCodeBox()", 1)[1].split(
            "\n    private", 1
        )[0]
        # Its own label; the Clipper's add window gives the box its own.
        flat_box = " ".join(box.split())
        assert (
            'html`<label >${t(this.embedded ? "addcode.code_label" '
            ': "editor.pronto_code")}</label >`'
        ) in flat_box
        ordinary = text.split("private _renderReplace()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert 'class="replace-row"' in ordinary
        assert 'class="action-btn listen-btn ${this._listening' in ordinary


class TestTheCardsChevronIsThePanelsChevron:
    """Owner ruled 2026-09-04, style. The detangle card's disclosure
    was a rotated 18px raw svg. The Sniffer and Clipper cards swap two
    24px mdi paths through ha-svg-icon, and a card that stacks with
    them should not read as a smaller kind of control."""

    def test_it_swaps_the_same_two_paths_those_cards_use(self):
        icons = _read("ir-icons.ts")
        down = icons.split("ICON_CHEVRON_DOWN =", 1)[1].split(";", 1)[0]
        up = icons.split("ICON_CHEVRON_UP =", 1)[1].split(";", 1)[0]
        # The Sniffer, Clipper and Plucker all left this family on
        # 2026-09-12: their row chevron is a stroked path with its own
        # weight (owner ruling after the first visual pass of the
        # remote-header redesign), pinned in TestTheSnifferRowCornerControls.
        # The detangle card keeps the two mdi paths on its own.
        assert "M7.41,8.58" in down
        assert "M7.41,15.41" in up

    def test_it_is_the_panels_disclosure_size(self):
        text = _read("ir-tangle-section.ts")
        body = text.split(".tcard-chevron ha-svg-icon {", 1)[1].split(
            "}", 1)[0]
        assert "--mdc-icon-size: 24px;" in body
        # The 18px raw-svg box it replaced is gone, not left behind.
        assert ".tcard-chevron svg {" not in text

    def test_it_keeps_everything_the_last_round_gave_it(self):
        """A restyle, not a redesign: the comb coloring, the state it
        announces, and the name it borrows all survive."""
        text = _read("ir-tangle-section.ts")
        assert 'aria-expanded=${isOpen ? "true" : "false"}' in text
        assert 'aria-labelledby="tname-${card}"' in text
        assert '<div class="name-line" id="tname-${card}">' in text
        assert 'class="tcard-chevron ${card}"' in text


class TestListenReadsAsCreatesEqual:
    """Owner ruled 2026-09-04, style. The footer offers a press and a
    save. They are equally the point of the window, and an outlined
    chip beside a solid Create read as the lesser of the two."""

    def _footer_rule(self, text, selector):
        return text.split(selector, 1)[1].split("}", 1)[0]

    def test_listen_is_filled_in_the_tangle_amber(self):
        text = _read("ir-signal-editor.ts")
        body = self._footer_rule(text, ".dialog-actions .listen-btn {")
        assert "background: var(--tangle-amber, #b89930);" in body
        assert "color: #fff;" in body
        assert "font-weight: 600;" in body

    def test_the_dots_survive_the_fill(self):
        """Owner ruling with a pin behind it (issue 14). They were
        amber on the card's background, which is the fill they now sit
        on, so keeping the declaration would have kept the dots and
        lost the ability to see them."""
        text = _read("ir-signal-editor.ts")
        button = text.split(
            "private _renderTangleListenButton()", 1
        )[1].split("\n    /**", 1)[0]
        assert 'class="pulse"' in button
        assert button.count('<span class="dot">') == 3
        body = self._footer_rule(
            text, ".dialog-actions .listen-btn .pulse .dot {")
        assert "background: #fff;" in body
        assert "@media (prefers-reduced-motion: reduce)" in text
        reduced = text.split(
            "@media (prefers-reduced-motion: reduce)", 1
        )[1].split("}", 2)[0]
        assert ".pulse .dot" in reduced

    def test_heard_still_goes_green(self):
        """A green word on an amber fill is not a state change anybody
        can read, so on the filled button the fill turns instead."""
        text = _read("ir-signal-editor.ts")
        body = self._footer_rule(text, ".dialog-actions .listen-btn.heard {")
        assert "background: #2e7d32;" in body
        assert ".listen-btn.heard:disabled {" in text

    def test_the_ordinary_editors_listen_is_untouched(self):
        """Every rule this round added is scoped to .dialog-actions.
        The Replace block's outlined Listen is not in the footer."""
        text = _read("ir-signal-editor.ts")
        ordinary = text.split("private _renderReplace()", 1)[1].split(
            "\n    /**", 1
        )[0]
        assert 'class="action-btn listen-btn ${this._listening' in ordinary
        assert "dialog-actions" not in ordinary
        body = self._footer_rule(text, "\n        .listen-btn {")
        assert "background" not in body


class TestTheUnreadablePressIsNotAnAcceptableNull:
    """Owner field case, 2026-09-04. A Samsung remote pressed at a BAXI
    cell read back as nothing, the flow accepted the foreign code
    because ``matches`` was null, and the comb re-flagged the row on
    the next pass.

    The two nulls and what tells them apart are measured against the
    real doors in test_tangle_unreadable_press.py. What is pinned here
    is the branch that consumes them, which lives in TypeScript.
    """

    def _branch(self) -> str:
        text = _read("ir-signal-editor.ts")
        body = text.split("private async _onTangleEvent(", 1)[1]
        return body.split("if (good) {", 1)[0]

    def test_the_flat_wigs_null_still_accepts(self):
        """The ruled behaviour, unchanged. Reading it as a miss made
        recapture structurally impossible on flat wigs (issue 3)."""
        branch = self._branch()
        assert "good = !(this.tangleMapped && capture.verdict.protocol === null);" \
            in branch

    def test_it_takes_both_signals_to_separate_them(self):
        """Neither alone does it: an unmapped wig and a mapped wig that
        could not read the press both arrive with no protocol."""
        branch = self._branch()
        assert "this.tangleMapped" in branch
        assert "capture.verdict.protocol === null" in branch
        assert "claim === true" in branch

    def test_a_readable_verdict_is_judged_exactly_as_before(self):
        branch = self._branch()
        assert "const claim = capture.verdict.matches;" in branch
        assert "} else {\n                good = claim === true;" in branch

    def test_the_map_coverage_comes_off_the_listing(self):
        """It cannot come off the verdict, which does not know it. The
        card holds the listing already, so nothing new is fetched and
        nothing new is on the wire."""
        editor = _read("ir-signal-editor.ts")
        assert "@property({ type: Boolean }) public tangleMapped = false;" \
            in editor
        card = _read("ir-tangle-listen.ts")
        assert '.tangleMapped=${this.listing.field_tier === "read"}' in card

    def test_the_ladder_it_climbs_is_the_one_that_already_existed(self):
        """No new rungs and no new strings: with nothing to quote, the
        existing noread wording is what renders, and the third rung is
        the same Use It Anyway."""
        editor = _read("ir-signal-editor.ts")
        assert 't(`tangles.listen_mismatch_${rung}_noread`)' in editor
        assert "this._raiseTangleLadder(capture.pronto, \"capture\");" in editor
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        for rung in (1, 2, 3):
            assert f"tangles.listen_mismatch_{rung}_noread" in data


class TestTheFixCardsRuledCopy:
    """Owner ruled 2026-09-04. The Fixes card said the correct codes
    were already in the file, which is true and does not say what the
    person is being asked to do. It names HAIR as what built the
    replacements now, and asks for a test and an accept."""

    def test_english_reads_as_ruled(self):
        data = json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))
        assert data["tangles.card_fix.other"] == (
            "{count} codes are storing the wrong signal. HAIR built "
            "replacements from the correct codes already in this file. "
            "Test and accept the ones that work."
        )
        assert data["tangles.card_fix.one"] == (
            "{count} code is storing the wrong signal. HAIR built a "
            "replacement from the correct codes already in this file. "
            "Test and accept it if it works."
        )
        assert data["tangles.fix_case.other"] == (
            "We built replacements from the correct codes already in "
            "this file."
        )
        assert data["tangles.fix_case.one"] == (
            "We built a replacement from the correct codes already in "
            "this file."
        )

    def test_the_case_line_dropped_its_count_everywhere(self):
        """It no longer opens with a tally, so the placeholder went
        with the clause -- including pl and ru's few and many, which
        placeholder parity checks against the English other."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            variants = [k for k in data
                        if k.startswith("tangles.fix_case.")]
            assert variants, name
            for key in variants:
                assert "{count}" not in data[key], f"{name}: {key}"

    def test_the_two_card_lines_kept_theirs(self):
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for family in ("tangles.card_fix.", "tangles.card_listen."):
                variants = [k for k in data if k.startswith(family)]
                assert variants, f"{name}: {family}"
                for key in variants:
                    assert "{count}" in data[key], f"{name}: {key}"

    def test_every_language_names_hair(self):
        """It is a brand name, so it rides through untranslated -- and
        the sentence is about what HAIR did, so a translation that
        dropped it would be describing nobody."""
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for key in [k for k in data if k.startswith("tangles.card_fix.")]:
                assert "HAIR" in data[key], f"{name}: {key}"

    def test_the_new_copy_carries_no_dashes(self):
        for name in LOCALE_NAMES:
            data = json.loads(
                (LOCALES / f"{name}.json").read_text(encoding="utf-8")
            )
            for key in data:
                if not key.startswith((
                    "tangles.card_fix.", "tangles.fix_case.",
                    "tangles.card_listen.",
                )):
                    continue
                for bad in ("\u2014", "\u2013", " -- "):
                    assert bad not in data[key], f"{name}: {key}"


class TestTheSnifferRowCornerControls:
    """The remote-header redesign, owner-approved 2026-08-22, narrowed
    to the Sniffer (fixup 2, 2026-09-12).

    The row's delete moved out of the inline button cluster and into
    the card's top-right corner as an X; Dismiss and Restore stopped
    being text buttons and became an eye-off and an eye in the
    bottom-right; the chevron became a round button of its own. The
    Clipper and the Plucker are deliberately NOT part of this round and
    keep their inline cans, so these pins are Sniffer-only on purpose.
    """

    def test_the_inline_cluster_is_use_and_nothing_else(self):
        text = _read("ir-signal-monitor.ts")
        row = text.split("_renderDevice(d: UnknownDeviceSummary)", 1)[1]
        row = row.split("_renderExpanded", 1)[0]
        cluster = row.split('<span class="row-btns">', 1)[1]
        cluster = cluster.split("</span>", 1)[0]
        assert "adopt-btn" in cluster
        assert "trash-btn" not in cluster
        assert "device-dismiss-btn" not in cluster

    def test_the_text_buttons_are_gone_not_merely_hidden(self):
        """They were replaced, not kept as a fallback. A surviving
        second road is how two ways to hide a remote drift apart."""
        text = _read("ir-signal-monitor.ts")
        assert "device-dismiss-btn" not in text

    def test_the_corner_controls_exist_and_are_named(self):
        text = _read("ir-signal-monitor.ts")
        for cls in ("corner-delete", "corner-hide", "corner-restore"):
            assert f"corner-btn {cls}" in text or f'"{cls}"' in text, cls
        for block in text.split('class="corner-btn')[1:]:
            head = block.split(">", 1)[0]
            assert "title=" in head
            assert "aria-label=" in head

    def test_delete_still_asks_the_same_dialog(self):
        """Only the trigger's position and glyph moved. The confirm is
        the one the row always used."""
        text = _read("ir-signal-monitor.ts")
        block = text.split('class="corner-btn corner-delete"', 1)[1]
        assert "this._deleteRemote = d;" in block.split("</button>", 1)[0]
        assert "<ir-confirm-dialog" in text

    def test_hide_and_restore_keep_their_no_confirm_behaviour(self):
        text = _read("ir-signal-monitor.ts")
        block = text.split('class="corner-btn ${d.dismissed', 1)[1]
        block = block.split("</button>", 1)[0]
        # Renamed to hide / unhide with the Hidden chip (RF hear round 1,
        # ruling Q1); still no confirm.
        assert "this._unhide(d.id)" in block
        assert "this._hide(d.id)" in block
        assert "ir-confirm-dialog" not in block

    def test_the_three_opacity_stages_are_all_there(self):
        text = _read("ir-signal-monitor.ts")
        rest = text.split(".corner-btn {", 1)[1].split("}", 1)[0]
        assert "opacity: 0.08" in rest
        assert ".device-row:hover .corner-btn {" in text
        hover = text.split(".device-row:hover .corner-btn {", 1)[1].split("}", 1)[0]
        assert "opacity: 0.5" in hover

    def test_hiding_does_not_borrow_deletes_red(self):
        """Delete is ember because it is destructive. Hiding is not, so
        it is blue going out of sight and green coming back."""
        text = _read("ir-signal-monitor.ts")
        delete = text.split(".corner-delete:hover {", 1)[1].split("}", 1)[0]
        assert "#e65100" in delete
        hide = text.split(".corner-hide:hover {", 1)[1].split("}", 1)[0]
        assert "77, 171, 247" in hide
        restore = text.split(".corner-restore:hover {", 1)[1].split("}", 1)[0]
        assert "#4caf50" in restore

    def test_touch_gets_the_middle_stage_permanently(self):
        """Owner ruling 2026-09-12. A reveal whose middle stage is
        row-hover has no middle stage on a touchscreen, so without this
        the rest state would be the near-invisible one and nobody would
        find either control."""
        text = _read("ir-signal-monitor.ts")
        assert "@media (hover: none) {" in text
        # The remote handle has a hover-none block of its own (RF hear
        # round 1); the corner buttons' is the one that names them.
        blocks = [b.split("}", 1)[0] for b in text.split("@media (hover: none) {")[1:]]
        corner = [b for b in blocks if ".corner-btn" in b]
        assert corner and "opacity: 0.5" in corner[0]

    def test_the_chevron_numbers_are_tunable_in_one_place(self):
        """Owner ruling 2026-09-12: these three are being tuned live,
        so they are custom properties on the button rather than
        literals sprinkled through the rule."""
        text = _read("ir-signal-monitor.ts")
        block = text.split(".expand-btn {", 1)[1].split("}", 1)[0]
        assert "--hair-chevron-size: 32px" in block
        assert "--hair-chevron-glyph: 22px" in block
        assert "--hair-chevron-weight:" in block
        assert "width: var(--hair-chevron-size)" in block

    def test_the_chevron_is_bare_and_stroked(self):
        """Owner ruling 2026-09-12, after the first visual pass: no
        circle, no ring, no hover wash. Weight comes from a stroked
        path, not a filled MDI glyph, and open is a rotation of the
        same path rather than a second one."""
        text = _read("ir-signal-monitor.ts")
        block = text.split(".expand-btn {", 1)[1].split("}", 1)[0]
        assert "border: 0" in block
        assert "border-radius" not in block
        assert "margin-right: 24px" in block
        hover = text.split(".expand-btn:hover {", 1)[1].split("}", 1)[0]
        assert "background" not in hover
        glyph = text.split(".expand-btn .chevron {", 1)[1].split("}", 1)[0]
        assert "stroke: currentColor" in glyph
        assert "stroke-width: var(--hair-chevron-weight)" in glyph
        assert "fill: none" in glyph
        markup = text.split('class="expand-btn"', 1)[1].split("</button>", 1)[0]
        assert 'd="M6 9l6 6 6-6"' in markup
        assert "ha-svg-icon" not in markup
        assert "chevron-open" in markup

    def test_the_chevron_is_reachable_by_keyboard(self):
        """It was a bare ha-svg-icon with no handler: the row's own
        click did the work, so Tab never reached it."""
        text = _read("ir-signal-monitor.ts")
        assert "expand-icon" not in text
        block = text.split('class="expand-btn"', 1)[1].split("</button>", 1)[0]
        assert "this._toggleExpand(d.id)" in block
        assert "e.stopPropagation()" in block
        assert "aria-expanded=" in block

    def test_the_card_stopped_clipping_and_the_row_took_it_over(self):
        """Measured in a browser: from about a 20px card radius up, the
        card's own rounding ate the outer corner of a corner button.
        The clipping only ever existed for the hit flash, so the flash
        clips itself now."""
        text = _read("ir-signal-monitor.ts")
        card = text.split(".device {", 1)[1].split("}", 1)[0]
        assert "overflow: visible" in card
        assert "position: relative" in card
        assert ".device-row.row-expanded {" in text
        # The row is slotted inside an ha-card, and inherit reads the
        # slot's radius (zero), which drew square hover corners past the
        # card's round ones (owner bench 2026-09-12). It follows the
        # card's own token instead, one pixel inside the card border.
        row = text.split(".device-row {\n            /* NOT border-radius: inherit", 1)[1]
        row = row.split("}", 1)[0]
        assert "border-radius: calc(var(--ha-card-border-radius, 12px) - 1px)" in row
        assert "border-radius: inherit" not in row

    def test_the_row_has_room_for_two_stacked_corner_boxes(self):
        """Two 24px boxes at a 4px inset need 56px of card. The 32px
        chevron already produces it; the floor keeps it true if the
        chevron is tuned down, so the two hit areas cannot overlap."""
        text = _read("ir-signal-monitor.ts")
        block = text.split(".device-row {\n            display: flex;", 1)[1]
        block = block.split("}", 1)[0]
        assert "min-height: 56px" in block
        assert "padding: 12px 16px" in block

    def test_the_footer_speaks_of_hiding_not_dismissing(self):
        """RF hear round 1, ruling Q1: the footer's Show hidden button
        became the header's Hidden chip, and "dismissed" left the keys
        as well as the words."""
        data = json.loads(
            (LOCALES / "en.json").read_text(encoding="utf-8")
        )
        assert "sniffer.show_dismissed" not in data
        assert data["sniffer.filter.hidden"] == "Hidden"
        assert data["sniffer.hide"] == "Hide"
        assert "dismiss" not in data["sniffer.filter.hidden_title"].lower()

    def test_the_footer_glow_and_dot_are_untouched(self):
        """The transient pulse and the sticky dot around new
        hidden-remote activity are a separate mechanism, and moved with
        the button onto the Hidden chip (RF hear round 1, ruling Q1)."""
        # Since 2026-11-16 the eye's ring and dot live in
        # hidden-activity.ts, shared with the IR and RF glyphs.
        text = _read("ir-signal-monitor.ts")
        assert '"hidden-glow"' in text
        assert "private readonly _hiddenRemotes = new HiddenActivity(this);" in text
        assert '<span class="hidden-dot"' in text

    def test_the_clipper_and_the_plucker_got_the_same_corner_delete(self):
        """Owner ruling 2026-09-12, after the Sniffer pass was locked:
        the other two tabs get the corner X, the bare chevron, the row
        radius and the touch rule, and NO eye (they have no hide
        concept). Their per-signal cans inside the expanded list stay;
        only the remote header's inline can went."""
        for name in ("ir-clips.ts", "ir-pluck.ts"):
            text = _read(name)
            assert 'class="corner-btn corner-delete"' in text, name
            assert "corner-hide" not in text, name
            assert "corner-restore" not in text, name
            assert 'class="expand-btn"' in text, name
            assert 'd="M6 9l6 6 6-6"' in text, name
            assert "expand-icon" not in text, name
            assert "@media (hover: none)" in text, name
            assert "border-radius: calc(var(--ha-card-border-radius, 12px) - 1px)" in text, name
            header = text.split('class="device-row ${expanded', 1)[1].split("</div>", 1)[0]
            assert 'class="trash-btn"' not in header, name
            assert 'class="trash-btn"' in text, name  # the signal rows


class TestSaveNoLongerNeedsAChange:
    """Owner ruling 2026-09-12.

    The editor's Save was gated on _dirty in edit mode, so opening a
    row to check it left Close as the only way out: the button that
    says Save was greyed precisely when somebody wanted to confirm what
    was already there. A save with no changes is a no-op the doors
    already handle.
    """

    def test_edit_mode_does_not_require_a_change(self):
        text = _read("ir-signal-editor.ts")
        block = text.split("private get _canSave(): boolean {", 1)[1]
        block = block.split("\n    }", 1)[0]
        assert "this._dirty" not in block
        assert "return true;" in block

    def test_the_refusals_still_hold_it_shut(self):
        """Validity and a spacing the door would reject are answers the
        dialog already has, which is not the same as saving an
        unchanged row."""
        text = _read("ir-signal-editor.ts")
        block = text.split("private get _canSave(): boolean {", 1)[1]
        block = block.split("\n    }", 1)[0]
        assert "this._validation?.valid !== true" in block
        assert "this._spacingRefusal !== null" in block
        assert "this._busy" in block

    def test_dirty_still_drives_the_trigger_note(self):
        """The note about a bound trigger moving is about a CHANGE, so
        it keeps the gate Save gave up."""
        text = _read("ir-signal-editor.ts")
        assert "this._isEdit && this.hasTrigger && this._dirty" in text
