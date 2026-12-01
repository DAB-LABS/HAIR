/**
 * One row in the HAIR Triggers drawer's expanded detail (Trigger
 * Remotes signpost 1, Track B item 7). Sibling component to
 * ir-command-row.ts, and deliberately built to the same two-line
 * anatomy that command-row-restructure.md settled: a full-height-
 * stable top line plus a diamond fingerprint isolated on its own
 * wrapping line underneath.
 *
 * RULED anatomy (trigger-remotes-mockup-t2a.html, owner-approved
 * 2026-08-12, three iteration rounds -- this supersedes the earlier
 * anatomy sketched in ux.md 3.3 and the design brief, both of which
 * predate the final pass and disagree with it on where the protocol
 * chip, min_hits knob, and the hit-count/last-fired readout live):
 *
 *   Line 1 LEFT (name cluster): drag grip (slotted, see below), name
 *     with in-place rename, the min_hits "button press count" knob
 *     (icon+number, ir-tx-knobs.ts's ICON_REPEAT glyph reused here --
 *     shown only when min_hits > 1, same conditional that knob's own
 *     send-count already uses), then the protocol chip. Name and
 *     arming facts read together.
 *   Line 1 RIGHT (trailing cluster, pinned flush right via
 *     margin-left: auto): the receiver-scope chip when scoped (drawer
 *     semantics -- the picker stays per-trigger HERE, not a header
 *     concept), the live hit count + last-fired read as ONE phrase
 *     inside a reserved, right-justified width (144px, the mockup's
 *     bench starting point -- see .alive-text below for why the WHOLE
 *     phrase is gated and not just the digit count), the enabled
 *     toggle, a hairline divider, then edit-left-of-delete per the
 *     settled six-surface anatomy (edit-button-pass.md).
 *   Line 2: S/L diamonds alone, full width, wrapping freely -- unlike
 *     command-row-restructure.md, the protocol chip and the aliveness
 *     readout stay UP on line 1 here rather than following the
 *     diamonds down.
 *
 * NO Test chip (ux.md 3.3, deliberate absence -- a trigger cannot be
 * fired on demand; the brief's own words: "leave the absence honest").
 *
 * The drag grip is a light-DOM <slot>, not drawn in this component's
 * own shadow DOM -- SortableJS's ``handle`` option matches against the
 * light DOM tree from the drag gesture's real event target, and a
 * shadow-encapsulated icon is invisible to that traversal. Same
 * technique ir-command-row.ts's own status slot uses; see
 * ir-device-list.ts for the supplied `<ha-svg-icon slot="grip">`.
 */
import { LitElement, html, css, nothing } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t, tp } from "./localize.js";
import {
    ICON_TRASH,
    TRASH_VIEWBOX,
    trashButtonStyles,
    editButtonStyles,
    renderEditBtn,
} from "./ir-icons.js";
import { actionChipStyles } from "./ir-action-chip-styles.js";
import { bloomStyles } from "./ir-bloom-styles.js";
import { mapActionStyles } from "./ir-map-action-styles.js";
import { goneChipStyles } from "./ir-header-chip-styles.js";
import { goneName } from "./receiver-scope.js";
import { relTime, triggerRowStyles } from "./ir-trigger-row-styles.js";
import "./ir-protocol-chip.js";
import type {
    IRTrigger,
    PinMapEntry,
    ReceiverInfo,
} from "./types.js";
import { PIN_BLUE } from "./ir-pin-flag.js";
import { RF_TRIGGER_PROTOCOL } from "./receiver-medium.js";

// mdi:repeat -- imported verbatim from ir-tx-knobs.ts's own (unexported)
// ICON_REPEAT, reused here for the min_hits "button press count" knob
// (owner ruling 2026-08-13: same icon+number idiom, not a text badge).
const ICON_MIN_HITS =
    "M17,17H7V14L3,18L7,22V19H19V13H17M7,7H17V10L21,6L17,2V5H5V11H7V7Z";

@customElement("ir-trigger-row")
export class IrTriggerRow extends LitElement {
    @property({ attribute: false }) public trigger!: IRTrigger;
    /** Resolves receiver_entity_ids to friendly names for the scope chip. */
    @property({ attribute: false }) public receivers: ReceiverInfo[] = [];
    @property({ type: Boolean }) public busy = false;
    /** True while this row's fire-bloom glow is active (see
     *  ir-bloom-styles.ts's BloomTracker; the parent owns the sequence). */
    @property({ type: Boolean }) public bloom = false;
    /** Signpost 4, Track 4: what this trigger drives on the owning
     *  remote's pinned devices, already resolved to names by the
     *  backend (see TriggerRemoteInfo.pin_map -- the frontend has no
     *  device commands to resolve against). */
    @property({ attribute: false }) public mappings: PinMapEntry[] = [];
    /** True when the owning remote has at least one pinned device.
     *  Gates the whole treatment, so an unpinned remote's rows stay
     *  quiet instead of every one of them reading "unmapped". */
    @property({ type: Boolean }) public showMappings = false;
    /** A typed Remote (heard state, round 2a): show the action label a
     *  Device's command rows show, and say which action this button is
     *  mapped to (its label, or null for unmapped). An untyped Remote's
     *  rows show nothing. */
    @property({ type: Boolean }) public showActionMapping = false;
    @property({ attribute: false }) public actionLabel: string | null = null;

    @state() private _editingName = false;
    @state() private _draftName = "";

    private _emit(name: string, e?: Event): void {
        const buttonRect =
            (e?.currentTarget as HTMLElement | undefined)?.getBoundingClientRect() ??
            null;
        this.dispatchEvent(
            new CustomEvent(name, {
                detail: { trigger: this.trigger, buttonRect },
                bubbles: true,
                composed: true,
            }),
        );
    }

    // ---------------------------------------------------------------
    // Inline rename (riding alias history server-side; see
    // device_trigger.py -- this row just sends the new name)
    // ---------------------------------------------------------------

    private _startRename(e: Event): void {
        if (this.busy) return;
        e.stopPropagation();
        this._draftName = this.trigger.name;
        this._editingName = true;
        void this.updateComplete.then(() => {
            const input =
                this.shadowRoot?.querySelector<HTMLInputElement>(".name-input");
            input?.focus();
            input?.select();
        });
    }

    private _commitRename(): void {
        if (!this._editingName) return;
        const name = this._draftName.trim();
        this._editingName = false;
        if (!name || name === this.trigger.name) return;
        this.dispatchEvent(
            new CustomEvent("rename-trigger", {
                detail: { trigger: this.trigger, name },
                bubbles: true,
                composed: true,
            }),
        );
    }

    private _onRenameKeydown(e: KeyboardEvent): void {
        if (e.key === "Enter") {
            e.preventDefault();
            this._commitRename();
        } else if (e.key === "Escape") {
            this._editingName = false;
        }
    }

    // ---------------------------------------------------------------
    // Diamonds (S/L fingerprint) -- same Pronto-hex decode as
    // ir-command-row.ts / ir-trigger-dialog.ts. Not extracted to a
    // shared helper in this pass (restraint discipline: this commit
    // adds a row, it does not go refactor two existing components
    // that already carry their own copy).
    // ---------------------------------------------------------------

    private _prontoSlArray(hex: string): boolean[] | null {
        const words = hex.trim().split(/\s+/);
        if (words.length < 6) return null;
        const burst1 = parseInt(words[2], 16);
        const burst2 = parseInt(words[3], 16);
        const total = burst1 + burst2;
        const timings = words.slice(4);
        if (timings.length < total * 2) return null;
        const result: boolean[] = [];
        for (let i = 0; i < total * 2; i++) {
            const val = parseInt(timings[i], 16);
            result.push(val >= 0x30); // true = Long, false = Short
        }
        return result.length > 0 ? result : null;
    }

    private _renderDiamonds() {
        const { protocol, code, sl_pattern } = this.trigger;
        // A radio trigger: the server's diamonds, the fingerprint's own
        // S/L reading (owner, 2026-11-15). Infrared reads its Pronto.
        if (sl_pattern) {
            return html`<span class="diamonds">${[...sl_pattern].map((c) =>
                c === "L"
                    ? html`<span class="diamond long">&#9670;</span>`
                    : html`<span class="diamond short">&#9671;</span>`
            )}</span>`;
        }
        if (protocol?.toUpperCase() !== "PRONTO" || !code) return nothing;
        const arr = this._prontoSlArray(code);
        if (!arr) return nothing;
        return html`<span class="diamonds">${arr.map((isLong) =>
            isLong
                ? html`<span class="diamond long">&#9670;</span>`
                : html`<span class="diamond short">&#9671;</span>`
        )}</span>`;
    }

    // ---------------------------------------------------------------
    // Receiver scope (drawer-only per-trigger scoping, v0.5.7)
    // ---------------------------------------------------------------

    private _friendly(entityId: string): string {
        const match = this.receivers.find((r) => r.entity_id === entityId);
        return match?.name ?? entityId;
    }

    /** The pin readout: one chip per pinned device this trigger
     *  drives, or a single "unmapped" when the remote is pinned and
     *  nothing on those devices matches this trigger's content. The
     *  second case is the honest answer rather than a gap -- a user
     *  who pins two devices needs to see which buttons found nothing
     *  on them. */
    private _renderMappings() {
        if (!this.showMappings) return nothing;
        if (this.mappings.length === 0) {
            return html`<span class="pin-chip unmapped"
                title=${t("trow.unmapped_title")}
                >${t("trow.unmapped")}</span
            >`;
        }
        return html`${this.mappings.map(
            (m) => html`<span
                class="pin-chip"
                style="border-color:${PIN_BLUE};color:${PIN_BLUE}"
                title=${t("trow.drives_title", {
                    device: m.device_name,
                    command: m.command_name,
                })}
                >&#8594;&nbsp;${t("trow.drives", {
                    device: m.device_name,
                    command: m.command_name,
                })}</span
            >`,
        )}`;
    }

    /** The chips are wrapped rather than emitted as bare siblings so
     *  that narrow widths have something to give a line of its own --
     *  see .trow-scope below. The wrapper is display: contents until
     *  the breakpoint, so on a full-width row the chips still lay out
     *  as the direct flex children of .trow-controls they always were
     *  and nothing about the wide layout moves. */
    private _renderScope() {
        const ids = this.trigger.receiver_entity_ids ?? [];
        if (ids.length === 0) return nothing;
        // A receiver Home Assistant no longer has is the gone chip, by
        // its id: removed in the trigger's own dialog (receiver scope).
        const gone = new Set(this.trigger.receiver_ids_gone ?? []);
        return html`<div class="trow-scope">
            ${ids.map((id) =>
                gone.has(id)
                    ? html`<span
                          class="scope-chip gone"
                          title=${t("hdrchips.gone_title", { name: id })}
                          ><span class="gone-name">${goneName(id)}</span>
                          <span class="gone-word">${t("hdrchips.gone")}</span></span
                      >`
                    : html`<span class="scope-chip">${this._friendly(id)}</span>`,
            )}
        </div>`;
    }

    // ---------------------------------------------------------------
    // Aliveness readout: hit count + last fired, one reserved-width,
    // right-justified phrase (see .alive-text below for why the whole
    // phrase is gated, not just the digit count).
    // ---------------------------------------------------------------

    /** Relative time like "2 min ago", now from the shared helper:
     *  the LAST HEARD row (Track M) renders the same phrase in the
     *  same row anatomy, which is the second consumer that turns "a
     *  small local copy" into a thing worth extracting. */
    private _relTime(iso: string | null): string {
        return relTime(iso);
    }

    private _renderAlive() {
        const hits = this.trigger.fire_count;
        const body =
            hits > 0
                ? html`<span class="hit-n">${hits}</span> ${tp(
                      "sniffer.hit_word",
                      hits,
                  )} &middot; ${this._relTime(this.trigger.last_fired_at)}`
                : t("trow.never_fired");
        return html`<span class="alive-text">${body}</span>`;
    }

    /** The same label ir-command-row.ts draws, without its width
     *  reservation: a Remote's rows carry the alive phrase's reserved
     *  width instead, which already holds the column steady. */
    private _renderActionLabel() {
        if (!this.showActionMapping) return nothing;
        return html`<button
            class="map-action-label"
            ?data-mapped=${!!this.actionLabel}
            ?disabled=${this.busy}
            @click=${(e: Event) => this._emit("map-action", e)}
            title=${t("cmdrow.map_action")}
            aria-label=${t("cmdrow.map_action")}
        ><span class="action-visible">${this.actionLabel
            ? html`<span class="map-arrow" aria-hidden="true">&#8594;</span
                  ><span class="map-label">${this.actionLabel}</span>`
            : html`<span class="map-plus" aria-hidden="true">+</span
                  ><span class="map-label">${t("cmdrow.map_action_label")}</span>`}</span
        ></button>`;
    }

    render() {
        const trig = this.trigger;
        const minHits = trig.min_hits;
        return html`
            <div
                class="trow ${trig.enabled ? "" : "disabled"} ${this.bloom
                    ? "bloom"
                    : ""}"
            >
                <div class="trow-top">
                    <div class="trow-grip">
                        <slot name="grip"></slot>
                    </div>
                    <div class="trow-namewrap">
                        ${this._editingName
                            ? html`<input
                                  class="name-input"
                                  type="text"
                                  .value=${this._draftName}
                                  @input=${(e: Event) =>
                                      (this._draftName = (
                                          e.target as HTMLInputElement
                                      ).value)}
                                  @keydown=${this._onRenameKeydown}
                                  @blur=${this._commitRename}
                                  ?disabled=${this.busy}
                              />`
                            : html`<span
                                  class="trow-name editable-name"
                                  title=${t("cmdrow.rename")}
                                  @click=${this._startRename}
                                  >${trig.name}<span class="rename-pencil"
                                      >&#9998;</span
                                  ></span
                              >`}
                        ${minHits > 1
                            ? html`<span
                                  class="min-hits-knob"
                                  title=${t("trow.min_hits_tooltip", {
                                      count: minHits,
                                  })}
                                  ><ha-svg-icon
                                      .path=${ICON_MIN_HITS}
                                  ></ha-svg-icon
                                  >${minHits}</span
                              >`
                            : nothing}
                        ${trig.origin === "matrix"
                            ? html`<span class="state-chip"
                                  >${t("devices.state_chip")}</span
                              >`
                            : nothing}
                        ${trig.medium === "rf" || trig.protocol === RF_TRIGGER_PROTOCOL
                            ? // A radio trigger: its family, or nothing. Never
                              // "RF_RAW", the protocol's internal name.
                              html`<ir-protocol-chip
                                  .family=${trig.rf_family ?? null}
                              ></ir-protocol-chip>`
                            : html`<ir-protocol-chip
                                  .protocol=${trig.protocol}
                              ></ir-protocol-chip>`}
                    </div>
                    <div class="trow-controls">
                        ${this._renderActionLabel()}
                        ${this._renderMappings()} ${this._renderScope()}
                        ${this._renderAlive()}
                        <button
                            class="action-btn ${trig.enabled
                                ? "assign-btn"
                                : "dismiss-btn"} toggle-btn"
                            ?disabled=${this.busy}
                            @click=${(e: Event) => this._emit("toggle-enabled", e)}
                        >${trig.enabled ? t("devlist.on") : t("devlist.off")}</button>
                        <span class="ctrl-divider"></span>
                        <span class="edit-trash-group">
                            ${renderEditBtn(
                                (e: Event) => this._emit("edit-trigger", e),
                                t("cmdrow.edit_trigger"),
                                this.busy,
                            )}
                            <button
                                class="trash-btn"
                                title=${t("devlist.delete_trigger")}
                                aria-label=${t("devlist.delete_trigger")}
                                ?disabled=${this.busy}
                                @click=${(e: Event) => this._emit("delete-trigger", e)}
                            >
                                <ha-svg-icon
                                    .path=${ICON_TRASH}
                                    .viewBox=${TRASH_VIEWBOX}
                                ></ha-svg-icon>
                            </button>
                        </span>
                    </div>
                </div>
                <div class="trow-diamonds">${this._renderDiamonds()}</div>
            </div>
        `;
    }

    static styles = [
        trashButtonStyles,
        editButtonStyles,
        actionChipStyles,
        bloomStyles,
        mapActionStyles,
        goneChipStyles,
        // The two-line row shape, shared with the matrix Remote's LAST
        // HEARD row (Track M, decision 8). Everything below is what
        // only a real trigger has.
        triggerRowStyles,
        css`
            :host(:not(:last-of-type)) {
                margin-bottom: 4px;
            }
            .trow.disabled {
                opacity: 0.5;
            }
            .trow.disabled .diamond {
                opacity: 0.7;
            }
            .editable-name {
                cursor: pointer;
                position: relative;
                display: inline-flex;
                align-items: center;
                border-bottom: 1px dashed transparent;
                transition: border-color 150ms ease;
            }
            .editable-name:hover {
                border-bottom-color: var(--primary-color);
            }
            /* Out of layout flow so it reserves no width, matching
               ir-command-row.ts's own rename pencil -- the name-to-chip
               gap stays the true flex gap regardless of hover state. */
            .rename-pencil {
                position: absolute;
                left: 100%;
                margin-left: 4px;
                top: 50%;
                transform: translateY(-50%);
                pointer-events: none;
                font-size: 0.7rem;
                color: var(--secondary-text-color);
                opacity: 0;
                transition: opacity 150ms ease;
            }
            .editable-name:hover .rename-pencil {
                opacity: 1;
            }
            .name-input {
                font-size: 0.92rem;
                font-weight: 500;
                font-family: inherit;
                border: none;
                border-bottom: 2px solid var(--primary-color);
                background: transparent;
                color: var(--primary-text-color);
                outline: none;
                padding: 0 0 1px;
                min-width: 120px;
            }
            /* Button-press-count (min_hits) knob -- same icon+number
               idiom as ir-tx-knobs.ts's own send-count glyph. */
            .min-hits-knob {
                display: inline-flex;
                align-items: center;
                gap: 1px;
                font-size: 9px;
                font-weight: 600;
                color: var(--warning-color, #ff9800);
                font-variant-numeric: tabular-nums;
                white-space: nowrap;
            }
            .min-hits-knob ha-svg-icon {
                --mdc-icon-size: 12px;
            }
            /* flex-wrap is what stops a scoped row escaping the card.
               This cluster holds the emitter chips, each nowrap, and
               .alive-text's reserved 144px, so its width is set by how
               many receivers a trigger is scoped to and how long their
               friendly names are. Measured intrinsic demand against the
               ~330px a 390px phone gives the row: 252px unscoped, 325px
               with one short chip, 473px with the owner's two
               ("HAIR ONE" + "ATHOM RF IR REMOTE 2"), 608px with three.
               .trow-top already wraps, so the cluster could drop to a
               line of its own -- but with nothing breakable inside it,
               it then ran off the card and made the whole drawer
               scroll sideways.

               Deliberately NOT inside the media query below. Wrapping
               is a no-op at any width where the cluster already fits,
               and this drawer renders inside a dashboard card that can
               be narrow on a wide screen, where a viewport query would
               never fire -- the same width-driven-not-viewport-driven
               reasoning the .signal-info floor was built on. */
            .trow-controls {
                display: flex;
                align-items: center;
                gap: 6px;
                margin-left: auto;
                flex-wrap: wrap;
                justify-content: flex-end;
            }
            /* Transparent to layout until the breakpoint: the chips
               remain direct flex children of .trow-controls exactly as
               before, so the wide row is unchanged down to the gap. */
            .trow-scope {
                display: contents;
            }
            /* Below this the emitter chips read as their own band
               rather than as a prefix to the readout (owner ruling
               2026-08-23, taken together with the wrap above). Becoming
               a real box with flex-basis: 100% claims a full line of
               the wrapped cluster, so a trigger scoped to several
               receivers lists them cleanly instead of pushing the
               toggle and the trash can off the row.

               700px matches the narrow-width breakpoint the Device and
               Remote headers already use; a second number here would
               mean two answers to the same question. */
            @media (max-width: 700px) {
                .trow-scope {
                    display: flex;
                    flex-wrap: wrap;
                    align-items: center;
                    justify-content: flex-end;
                    gap: 6px;
                    flex-basis: 100%;
                }
            }
            /* Pin readout (signpost 4, Track 4). Shares the scope
               action idiom (mobile-polish ruling 2026-08-04): arrow
               plus name, mapped-blue text, a LABEL and not a button --
               no border, no background, no padding. It states where a
               press goes; it is not something to press. The mapped
               variant takes PIN_BLUE inline from ir-pin-flag.ts rather
               than duplicating the token here (owner ruling
               2026-08-15: do not merge the pin and Sniffer blues).
               "unmapped" reads in the same ruling's empty-gray -- it
               is an absence, not a second colour of fact. */
            .pin-chip {
                font-size: 11px;
                white-space: nowrap;
            }
            .pin-chip.unmapped {
                color: var(--secondary-text-color);
            }
            /* The chip may wrap inside itself. Found on the bench, not
               in the width arithmetic that drove the wrap above: a
               receiver named "Home Theater Equipment Rack Infrared
               Receiver Number Five" makes a single chip about 388px
               wide, which is wider than the whole row on a phone. One
               unbreakable chip longer than its container overflows no
               matter how the container wraps, so the cluster wrapping
               alone still left it 128px outside the card at 320px.

               white-space: normal PERMITS wrapping rather than forcing
               it -- a chip with room still renders on one line, so wide
               rows are unaffected and this needs no breakpoint.
               overflow-wrap covers the other end of the same problem, a
               single token longer than the line, which is what an
               entity_id shown as its own fallback name would be.

               Wrapping and not an ellipsis on purpose: which receiver a
               trigger is scoped to is the fact this chip exists to
               state, so it re-lays out and keeps the whole name rather
               than trimming it to fit. */
            .scope-chip.gone {
                display: inline-flex;
                gap: 5px;
                text-transform: none;
                letter-spacing: 0;
            }
            .scope-chip {
                font-size: 10px;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                border: 1px solid var(--divider-color);
                border-radius: 4px;
                padding: 2px 7px;
                color: var(--secondary-text-color);
                white-space: normal;
                overflow-wrap: anywhere;
            }
            /* STATE: this trigger was minted off a lattice cell rather
               than off a captured button (origin "matrix"). Cold blue,
               byte for byte the .state-chip a device's matrix-sourced
               command row wears -- the same fact deserves the same
               badge on both sides of the pinning intersection, so the
               declaration is copied from ir-command-row.ts rather than
               re-tuned. Not in ir-trigger-row-styles.ts: that module's
               contract is what BOTH rows must agree on, and the LAST
               HEARD row never carries this chip. A third consumer is
               what would earn the extraction. */
            .state-chip {
                font-size: 9px;
                font-weight: 600;
                letter-spacing: 0.05em;
                text-transform: uppercase;
                line-height: 1.4;
                padding: 1px 5px;
                border-radius: 4px;
                color: #58a6d8;
                background: rgba(88, 166, 216, 0.12);
                border: 1px solid rgba(88, 166, 216, 0.45);
            }
            /* The toggle reuses actionChipStyles' semantic pair (ON =
               assign-btn's green, OFF = dismiss-btn's neutral gray)
               rather than a third bespoke on/off pill -- Track B's own
               sequencing note calls for this row to share
               actionChipStyles. No local size override -- the toggle
               takes the exact same chip weight (padding, font-size,
               1px border stroke) as every other actionChipStyles
               consumer, including the device detail's Test/Trigger
               buttons (owner ruling 2026-08-13: "same weight, so same
               size and stroke and everything"). */
            .ctrl-divider {
                width: 1px;
                align-self: stretch;
                background: var(--divider-color);
                margin: 0 1px;
                opacity: 0.8;
            }
            .edit-trash-group {
                display: inline-flex;
                align-items: center;
                gap: 0;
            }
            /* Live hit count + last-fired ("the aliveness fact") --
               owner ruling 2026-08-13, amended the same day (bench
               catch): gating just the digit count wasn't enough --
               "just now" vs "4 min ago" vs "never fired" vary by up to
               ten characters, so the TOGGLE right after this block was
               still sliding left/right with it even though edit/delete
               (pinned via .trow-controls' margin-left: auto) looked
               stable. Fix: reserve the WHOLE phrase's width, not just
               the number, and right-justify inside it -- the toggle's
               own left edge is what needs to be gated. 144px is the
               mockup's bench starting point ("999 hits · 59 min ago"
               with room to spare); tune against real copy on the bench.

               The basis is now shrinkable (0 1 rather than 0 0). The
               reservation is an alignment device for a LIST of rows
               read against each other, and it was buying that alignment
               at the cost of 144px a cramped row could not refuse.
               Shrinking is a last resort -- the cluster wraps first --
               so any row with room still reserves the full width and
               the wide layout is unchanged.

               Below the breakpoint the reservation is dropped outright:
               the cluster is on its own line there, so there is nothing
               beside it to align against, and 144px was close to half
               of the width a phone gives the entire row. */
            .alive-text {
                display: inline-block;
                width: 144px;
                flex: 0 1 144px;
                font-size: 0.74rem;
                color: var(--secondary-text-color);
                white-space: nowrap;
                text-align: right;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            @media (max-width: 700px) {
                .alive-text {
                    width: auto;
                    flex: 0 1 auto;
                }
            }
            .alive-text .hit-n {
                color: var(--primary-text-color);
                font-weight: 500;
                font-variant-numeric: tabular-nums;
            }
        `,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-trigger-row": IrTriggerRow;
    }
}
