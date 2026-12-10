/**
 * UPDATE CLOSET WIG (Second Fitting v3, coding plan Commit 4).
 *
 * The stripped recut, Save as New's sibling: the same metadata form,
 * but Save OVERRIDES the existing wig instead of minting a twin.
 * Under the hood, exactly the machinery already built and verified in
 * earlier commits -- this dialog only decides WHEN to ask for it:
 *
 * - Diverged content: the plan already says so (fetched by the
 *   decision window before this dialog opened), so Save sends
 *   `replace: true`. The server mints the successor and immediately
 *   runs the supersede action after the write (Commit 2) -- no post-
 *   save confirm, because the user already chose this by picking the
 *   route. The receipt names both acts.
 * - Matching content: today's plain UPDATE -- metadata edits applied
 *   in place, `replace` omitted. "Nothing changed" refuses honestly.
 *   A button renamed on the device is listed, ticked, and written
 *   into the wig as a rename (update-renames.ts); unticking one keeps
 *   that name on the device only.
 *
 * Kept from v2's safety nets, rendered BEFORE the click instead of
 * after the save (spec section 3): when the wig being overridden
 * carries anyone's fittings, the graded line renders inline, amber for
 * a perfect fit; when replacing would discard rows the local wig
 * carries that the device lacks, the lost-rows line names them. Both
 * read straight off the plan the decision window already fetched --
 * informing, not blocking, never a second network round trip.
 *
 * No checklist here, no attestation -- that whole ceremony belongs to
 * VALIDATE FOR PERFECT FIT alone (Commit 5). This dialog only ever
 * touches metadata, button names and, on diverged content, the
 * mint-and-replace act. The renames ride an attest block with no
 * claims in it, which the server reads as names only: nothing is
 * signed or appended.
 *
 * Bench fix (2026-08-07): the form and the receipt used to be two
 * separate <ha-dialog> elements, swapped on save -- see
 * ir-save-new-dialog.ts's header comment for the full write-up (an
 * uncaught InvalidStateError on the swap, reproduced live, was taking
 * the confirmation off-screen before it ever painted). One
 * <ha-dialog> now stays open for the component's whole life; only the
 * content inside it swaps between the form and the receipt.
 */
import { LitElement, html, css } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t, tp } from "./localize.js";
import { dialogStyles } from "./ir-dialog-styles.js";
import {
    renderMetadataFields,
    type MetadataFieldSetters,
    type MetadataFieldValues,
} from "./ir-save-metadata-fields.js";
import type { HairApi } from "./api.js";
import {
    WIG_ALIAS_MAX,
    initialUnticked,
    renameCandidates,
    renameKey,
    renameProposals,
    tooLong,
    wouldDuplicate,
} from "./update-renames.js";
import type {
    KindEntry,
    SavePlan,
    SavePlanRow,
    SaveResult,
} from "./types.js";

/** Second Fitting v3 punch list item 13: splits the localized
 * replaced-receipt sentence on its own {old}/{new} placeholder
 * tokens so only the two wig names carry the bold+blue styling,
 * whatever order the sentence puts them in per language. */
const REPLACED_RECEIPT_SPLIT = /\{(old|new)\}/g;

/** Second Fitting v3 punch list item 17: same technique as
 * REPLACED_RECEIPT_SPLIT above -- splits the top chip's sentence on
 * its own {name}/{who} tokens so only the wig name carries the
 * bold+blue .replaced-name styling. */
const GRADED_PERFECT_SPLIT = /\{(name|who)\}/g;

@customElement("ir-save-update-dialog")
export class IrSaveUpdateDialog extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property() public sourceId = "";
    @property({ attribute: false }) public plan!: SavePlan;

    @state() private _name = "";
    @state() private _brand = "";
    @state() private _model = "";
    @state() private _notes = "";
    @state() private _fccId = "";
    @state() private _upc = "";
    @state() private _asin = "";
    @state() private _oem = "";
    /** One list, one dropdown (ruled 2026-09-16). ``_kind`` is a
     * KIND_LIST key or "" for not set; ``_kindRaw`` is the file's own
     * word when the list could not place it; ``_kindTouched`` is what
     * keeps an untouched dropdown from rewriting that word -- the save
     * sends no kind at all unless somebody actually picked one. */
    @state() private _kind = "";
    @state() private _kindRaw = "";
    @state() private _kinds: KindEntry[] = [];
    private _kindTouched = false;
    @state() private _busy = false;
    @state() private _error: string | null = null;
    @state() private _done: SaveResult | null = null;
    /** Renamed buttons the person unticked. Ticked is the default:
     * someone who renamed a button and presses Update expects the
     * name saved. A rename that would give two rows one name starts
     * unticked (initialUnticked). */
    @state() private _unticked = new Set<string>();

    private get _diverged(): boolean {
        return this.plan.variant === "succession";
    }

    private get _renameRows(): SavePlanRow[] {
        return renameCandidates(this.plan);
    }

    private _toggleRename(key: string): void {
        const next = new Set(this._unticked);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        this._unticked = next;
    }

    firstUpdated(): void {
        const md = this.plan.metadata ?? {};
        this._name = md.name ?? "";
        this._brand = md.brand ?? "";
        this._model = md.model ?? "";
        this._notes = md.notes ?? "";
        this._fccId = md.fcc_id ?? "";
        this._upc = md.upc ?? "";
        this._asin = md.asin ?? "";
        this._oem = md.oem ?? "";
        this._kind = md.kind_key ?? "";
        this._kindRaw = md.kind_raw ?? "";
        this._unticked = initialUnticked(this.plan);
        void this._loadKinds();
    }

    /** The vocabulary, once per session (the api caches it). A failure
     * leaves the dropdown holding whatever the file already said,
     * which is better than an empty list that looks like a choice. */
    private async _loadKinds(): Promise<void> {
        try {
            this._kinds = (await this.api.wigsKinds()).kinds;
        } catch {
            this._kinds = [];
        }
    }

    private get _metadataValues(): MetadataFieldValues {
        return {
            name: this._name,
            brand: this._brand,
            model: this._model,
            notes: this._notes,
            fccId: this._fccId,
            upc: this._upc,
            asin: this._asin,
            oem: this._oem,
            kind: this._kind,
            kindRaw: this._kindRaw,
            kinds: this._kinds,
        };
    }

    private get _metadataSetters(): MetadataFieldSetters {
        return {
            setName: (v) => (this._name = v),
            setBrand: (v) => (this._brand = v),
            setModel: (v) => (this._model = v),
            setNotes: (v) => (this._notes = v),
            setFccId: (v) => (this._fccId = v),
            setUpc: (v) => (this._upc = v),
            setAsin: (v) => (this._asin = v),
            setOem: (v) => (this._oem = v),
            setKind: (v) => {
                this._kind = v;
                this._kindTouched = true;
            },
        };
    }

    /** Renaming the name field on an UPDATE renames the wig itself
     * (Commit 8's ruling, unchanged here): it never forks a new file. */
    private get _renameWarning(): string | null {
        const before = (this.plan.metadata?.name ?? "").trim();
        if (!before || this._name.trim() === before) return null;
        // Second Fitting v3 punch list item 16: names the actual
        // file being renamed, terser than the old "this renames
        // {name} itself" copy.
        return t("wigs.save.rename_wig_warning", {
            filename: this.plan.source_filename ?? "",
        });
    }

    /** The graded line: null when there is nothing to grade (no
     * claims at all on the wig about to be overridden), matching the
     * self-supersession confirm's own "no claims is light" rule.
     *
     * Perfect-or-nothing (owner ruling 2026-08-07): ``grade.state`` can
     * no longer be "scoped" -- an incomplete ancestor grades as no
     * state at all, which the guard above already returns null for --
     * so this only ever has the amber PERFECT FIT line left to give. */
    private get _gradedLine(): {
        amber: boolean;
        text: string;
        name: string;
        who: string;
    } | null {
        if (!this._diverged) return null;
        const grade = this.plan.old_fitting_grade;
        if (!grade || grade.state !== "perfect") return null;
        const name = this.plan.source_wig_name ?? "";
        const who = grade.handles.join(", ");
        // Second Fitting v3 punch list item 17: a dedicated key, not
        // the drop-bar import confirm's shared supersede.fitted_perfect
        // (ir-supersede-dialog.ts, untouched this round) -- called
        // WITHOUT substitution so {name}/{who} stay literal for
        // _renderGradedPerfectLine's split-render below.
        return {
            amber: true,
            text: t("supersede.update_fitted_perfect"),
            name,
            who,
        };
    }

    /** The lost-rows line: rows the wig being overridden carries that
     * the device does not -- exactly the plan's own `missing_rows`,
     * the same digest comparison the checklist elsewhere already
     * draws its removals from. Never shown on matching content: there
     * is nothing about to be discarded when nothing is being
     * replaced. */
    private get _lostRowsLine(): string | null {
        if (!this._diverged) return null;
        const missing = this.plan.missing_rows ?? [];
        if (!missing.length) return null;
        return tp("supersede.lost", missing.length, {
            count: String(missing.length),
            names: this._formatNames(missing.map((r) => r.alias)),
        });
    }

    /** Second Fitting v3 punch list item 17: the add side of the same
     * delta _lostRowsLine names for removals -- rows the DEVICE
     * carries that the wig being overridden does not. `matched` is
     * false exactly when a device row didn't pair with a source wig
     * row (the plan's own comparison, already carrying aliases
     * client-side, not a client-side guess). */
    private get _addedRowsLine(): string | null {
        if (!this._diverged) return null;
        const added = (this.plan.rows ?? []).filter((r) => !r.matched);
        if (!added.length) return null;
        return tp("supersede.added", added.length, {
            count: String(added.length),
            names: this._formatNames(added.map((r) => r.alias)),
        });
    }

    /** Names, not counts (amendment v2 section 2's rule): truncate
     * past four so a big diff does not turn the chip into a wall of
     * text. Mirrors ir-supersede-dialog.ts's own _formatNames. */
    private _formatNames(names: string[]): string {
        const MAX = 4;
        if (names.length <= 1) return names[0] ?? "";
        const and = t("supersede.list_and");
        if (names.length <= MAX) {
            return `${names.slice(0, -1).join(", ")} ${and} ${
                names[names.length - 1]
            }`;
        }
        const more = names.length - MAX;
        return `${names.slice(0, MAX).join(", ")} ${and} ${tp(
            "supersede.topup_more",
            more,
            { count: String(more) },
        )}`;
    }

    /** Second Fitting v3 punch list item 17: same technique
     * _renderReplacedLine above uses -- splits the localized sentence
     * on its own placeholder tokens so only the wig name carries the
     * bold+blue styling, whatever order each language's word order
     * puts it in. "who" stays plain text. */
    private _renderGradedPerfectLine(
        template: string,
        name: string,
        who: string,
    ) {
        const segments = template.split(GRADED_PERFECT_SPLIT);
        return html`${segments.map((seg) =>
            seg === "name"
                ? html`<b class="replaced-name">${name}</b>`
                : seg === "who"
                  ? html`${who}`
                  : html`${seg}`,
        )}`;
    }

    private _metadata(): Record<string, string> {
        const out: Record<string, string> = {};
        const pairs: [string, string][] = [
            ["name", this._name],
            ["brand", this._brand],
            ["model", this._model],
            ["notes", this._notes],
            ["fcc_id", this._fccId],
            ["upc", this._upc],
            ["asin", this._asin],
            ["oem", this._oem],
        ];
        for (const [key, value] of pairs) {
            if (value.trim()) out[key] = value.trim();
        }
        // Only when somebody picked. An untouched dropdown sends
        // nothing, so a file whose word the list cannot place keeps it
        // (ruled 2026-09-16) and an alias is not quietly rewritten to
        // its key by a save that was about the brand. An empty pick is
        // deliberate and does clear the field, which is why this sits
        // outside the non-empty filter above.
        if (this._kindTouched) out.kind = this._kind;
        return out;
    }

    /** Bench fix (2026-08-07): one `<ha-dialog>` now stays open for
     * this component's whole life -- see ir-save-new-dialog.ts's
     * header comment for why the form/receipt swap this used to
     * guard against is gone, not just patched. Plain dispatch, no
     * target to check. */
    private _close(): void {
        this.dispatchEvent(
            new CustomEvent("closed", { bubbles: true, composed: true }),
        );
    }

    private async _save(): Promise<void> {
        if (this._busy) return;
        this._busy = true;
        this._error = null;
        const renames = renameProposals(this._renameRows, this._unticked);
        try {
            const result = await this.api.wigsSave({
                device_id: this.sourceId,
                ...this._metadata(),
                ...(this._diverged ? { replace: true } : {}),
                ...(renames.length
                    ? { attest: { claims: [], renames } }
                    : {}),
            });
            this.dispatchEvent(
                new CustomEvent("wig-saved", {
                    detail: result,
                    bubbles: true,
                    composed: true,
                }),
            );
            this._done = result;
        } catch (err) {
            // Coding plan Commit 4: the stale-replace refusal from
            // Commit 2 (the device now matches its source, changed
            // while this dialog sat open) surfaces as a plain re-open
            // of the decision window with a fresh plan -- not another
            // error banner the person has to parse and act on
            // themselves.
            const code = (err as { code?: string }).code;
            if (code === "not_diverged") {
                this.dispatchEvent(
                    new CustomEvent("stale-replace", {
                        bubbles: true,
                        composed: true,
                    }),
                );
                return;
            }
            // Every rename unticked and nothing else changed: say which
            // buttons could have been saved, rather than "nothing
            // changed" beside a list of changes.
            const rows = this._renameRows.filter((r) => !tooLong(r));
            if (code === "nothing_to_update" && rows.length) {
                this._error = t("wigs.save.update_renames_unticked", {
                    names: this._formatNames(rows.map((r) => r.alias)),
                });
                return;
            }
            this._error = (err as Error).message;
        } finally {
            this._busy = false;
        }
    }

    /** Bench fix, part 2 (2026-08-07): matches
     * ir-save-new-dialog.ts's own part-2 fix -- see that file's
     * header comment for the full story. The form and the done
     * screen both live in permanently-mounted wrapper <div>s here
     * too, toggled with `hidden` rather than swapped by Lit, so the
     * dialog's direct children never change identity or count. */
    render() {
        return html`
            <ha-dialog
                open
                heading=${t("wigs.route.update_closet_wig")}
                scrimClickAction=""
                @closed=${this._close}
            >
                <div ?hidden=${!!this._done}>${this._renderForm()}</div>
                <div ?hidden=${!this._done}>${this._renderDone()}</div>
            </ha-dialog>
        `;
    }

    private _renderForm() {
        const graded = this._gradedLine;
        const lost = this._lostRowsLine;
        const added = this._addedRowsLine;
        return html`
            ${this._error
                ? html`<ha-alert alert-type="error"
                      >${this._error}</ha-alert
                  >`
                : ""}
            ${graded
                ? html`<div
                      class=${graded.amber
                          ? "fitted-callout"
                          : "fitted-line"}
                  >
                      ${graded.amber
                          ? this._renderGradedPerfectLine(
                                graded.text,
                                graded.name,
                                graded.who,
                            )
                          : graded.text}
                  </div>`
                : ""}
            ${lost || added
                ? html`<div class="lost-callout">
                      ${lost ? html`<div>${lost}</div>` : ""}
                      ${added ? html`<div>${added}</div>` : ""}
                  </div>`
                : ""}
            ${this._renderRenames()}
            ${renderMetadataFields(
                this._metadataValues,
                this._metadataSetters,
                this._renameWarning,
            )}
            <div class="dialog-actions">
                <span class="spacer"></span>
                <button
                    class="action-btn cancel-btn"
                    @click=${this._close}
                    ?disabled=${this._busy}
                >
                    ${t("common.cancel")}
                </button>
                <button
                    class="action-btn save-wig-btn"
                    @click=${this._save}
                    ?disabled=${this._busy}
                >
                    ${this._busy ? t("common.saving") : t("common.save")}
                </button>
            </div>
        `;
    }

    /** The renamed buttons, ticked by default. Each line reads as
     * Perfect Fit's does: what the wig calls it, what you call it. */
    private _renderRenames() {
        const rows = this._renameRows;
        if (!rows.length) return "";
        return html`
            <div class="renames">
                <div class="renames-title">
                    ${t("wigs.save.update_renames_title")}
                </div>
                <div class="renames-hint">
                    ${t("wigs.save.update_renames_hint")}
                </div>
                ${rows.map((row) => {
                    const key = renameKey(row);
                    const long = tooLong(row);
                    const twin =
                        !long &&
                        wouldDuplicate(this.plan, row, this._unticked);
                    return html`
                        <label class="rename-pick">
                            <input
                                type="checkbox"
                                .checked=${!long && !this._unticked.has(key)}
                                ?disabled=${this._busy || long}
                                @change=${() => this._toggleRename(key)}
                            />
                            <span>
                                ${t("wigs.save.rename_line", {
                                    theirs: row.wig_alias ?? "",
                                    yours: row.alias,
                                })}
                                ${long
                                    ? html`<span class="rename-note"
                                          >${t(
                                              "wigs.save.update_renames_too_long",
                                              { max: String(WIG_ALIAS_MAX) },
                                          )}</span
                                      >`
                                    : twin
                                      ? html`<span class="rename-note"
                                            >${t(
                                                "wigs.save.update_renames_duplicate",
                                                { name: row.alias },
                                            )}</span
                                        >`
                                      : ""}
                            </span>
                        </label>
                    `;
                })}
            </div>
        `;
    }

    /** Rendered even before there is anything to show (see the
     * bench fix part 2 comment on render()) -- stays behind `hidden`
     * until `_done` lands, so the dialog's children never change
     * count or identity when the save actually completes. */
    private _renderDone() {
        if (!this._done) return html``;
        const done = this._done;
        // Second Fitting v3 punch list item 13 (supersedes round one
        // item 5's anatomy): a replace's receipt names both wigs, bold
        // and blue, not their filenames -- this dialog never had
        // top-up/retirement machinery to strip, so only the line
        // content changes.
        const line = done.replaced
            ? this._renderReplacedLine(
                  done.replaced.old_name,
                  this._name.trim(),
              )
            : t("wigs.route.updated_metadata", {
                  filename: done.filename ?? "",
              });
        const stale = done.stale_renames ?? [];
        return html`
            <div class="saved-line">${line}</div>
            ${stale.length
                ? html`<ha-alert alert-type="warning"
                      >${t("wigs.save.stale_renames", {
                          names: stale.join(", "),
                      })}</ha-alert
                  >`
                : ""}
            <div class="dialog-actions">
                <button class="action-btn" @click=${this._close}>
                    ${t("common.close")}
                </button>
            </div>
        `;
    }

    /** Second Fitting v3 punch list item 13: splitting the localized
     * sentence on its own {old}/{new} tokens -- rather than
     * substituting plain text into them -- keeps each language's own
     * word order while still letting just the two names carry the
     * style. Same technique ir-save-perfect-dialog.ts's own replace
     * receipt uses. */
    private _renderReplacedLine(oldName: string, newName: string) {
        const segments = t("wigs.route.replaced_receipt").split(
            REPLACED_RECEIPT_SPLIT,
        );
        return html`${segments.map((seg) =>
            seg === "old"
                ? html`<b class="replaced-name">${oldName}</b>`
                : seg === "new"
                  ? html`<b class="replaced-name">${newName}</b>`
                  : html`${seg}`,
        )}`;
    }

    static styles = [
        dialogStyles,
        css`
            ha-alert {
                display: block;
                margin: 8px 0;
            }
            .pair-grid {
                display: grid;
                grid-template-columns: 1fr 1fr;
                column-gap: 10px;
            }
            .ident-hint {
                font-size: 11px;
                color: var(--secondary-text-color);
                margin: -5px 0 10px;
                line-height: 1.4;
            }
            .saved-line {
                font-size: 0.95rem;
                color: var(--primary-text-color);
                margin: 4px 0 8px;
            }
            /* Amber, matching ir-supersede-dialog's own family exactly:
               a fitting about to retire and a row about to be lost are
               the same weight of news wherever they render. */
            .fitted-callout,
            .lost-callout {
                margin: 0 0 12px;
                padding: 10px 12px;
                border-radius: 6px;
                border: 1px solid rgba(217, 164, 65, 0.45);
                background: rgba(217, 164, 65, 0.07);
                color: var(--primary-text-color);
                font-size: 0.85rem;
                line-height: 1.5;
            }
            .fitted-line {
                margin: 0 0 12px;
                font-size: 0.9rem;
                line-height: 1.5;
                color: var(--primary-text-color);
            }
            /* Second Fitting v3 punch list item 17: the bottom chip
               can show one or two lines (remove, add) in the same
               box, as the diff dictates. */
            .lost-callout > div + div {
                margin-top: 4px;
            }
            /* Amber, matching the house family above (.fitted-callout /
               .lost-callout): renaming the wig here is the same weight
               of news, right where it's being typed. */
            .rename-warn {
                margin: 6px 0 0;
                padding: 8px 10px;
                border-radius: 6px;
                border: 1px solid rgba(217, 164, 65, 0.45);
                background: rgba(217, 164, 65, 0.07);
                color: var(--primary-text-color);
                font-size: 0.85rem;
                line-height: 1.5;
            }
            /* Second Fitting v3 punch list item 13: the replace
               receipt's two names, bold and blue -- matching
               ir-save-perfect-dialog.ts's own .replaced-name. */
            .replaced-name {
                font-weight: 600;
                color: #64b5f6;
            }
            .renames {
                margin: 0 0 12px;
                padding: 10px 12px;
                border-radius: 6px;
                border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3));
                font-size: 0.85rem;
                line-height: 1.5;
                color: var(--primary-text-color);
            }
            .renames-title {
                font-weight: 600;
            }
            .renames-hint {
                color: var(--secondary-text-color);
                margin: 0 0 6px;
            }
            .rename-pick {
                display: flex;
                align-items: flex-start;
                gap: 8px;
                cursor: pointer;
            }
            .rename-pick + .rename-pick {
                margin-top: 4px;
            }
            .rename-pick input {
                margin: 3px 0 0;
                flex: none;
            }
            .rename-pick span {
                overflow-wrap: anywhere;
            }
            /* Amber, the house colour for news about to land. */
            .rename-note {
                display: block;
                color: #d9a441;
            }
            .save-wig-btn {
                background: #3f8a4b;
                color: #fff;
                border-color: #3f8a4b;
            }
            .save-wig-btn:hover:not(:disabled) {
                opacity: 0.9;
            }
        `,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-save-update-dialog": IrSaveUpdateDialog;
    }
}
