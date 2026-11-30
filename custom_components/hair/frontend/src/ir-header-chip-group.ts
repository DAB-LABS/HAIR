/**
 * Collapse-to-active header chip group (add-popups, signpost 3,
 * Track 1 item 5).
 *
 * Generalizes the pattern s11's "Header pin management" demo
 * introduced (`.hw-picker` / `.hdr-chip` in the mockup's own JS/CSS --
 * see that file's script block): a labeled row of toggle chips that
 * shows only the ON ones by default, with a "+" that expands it to
 * show every option (on and off) for editing, collapsing back down on
 * an outside click or Escape. NOT a timer -- the mockup's own callout
 * calls that out explicitly as the wrong mechanism (unpredictable,
 * pauses mid-decision, etc).
 *
 * This did NOT already exist in the real app before this component --
 * checked before writing anything (see the coding-plan-review that
 * flagged this back to the owner): ir-emitter-picker.ts and
 * ir-receiver-picker.ts, the two existing chip pickers, always render
 * every chip, on and off, with no collapse state at all. That
 * "always-open" behavior is INTENTIONAL and stays exactly as-is in
 * every dialog context (Add dialogs, assign-signal, promote) per
 * owner direction -- picking hardware for something you're actively
 * configuring wants to see every option at a glance, no "+" required.
 * This component is therefore a NEW, separate piece used only on the
 * two detail-page headers (ir-device-detail.ts's Emitters: + gated
 * Pin: groups, and ir-device-list.ts's inline Remote detail's
 * Receivers: + gated Pin: group) -- a glanceable summary that expands
 * on demand, not a replacement for the dialog pickers.
 *
 * Deliberately generic: takes rows + a raw `tone` color string rather
 * than any origin/kind-color lookup of its own, so it doesn't need to
 * know whether it's showing emitters, receivers, or pins -- the
 * consumer picks the token per call site (ORIGIN_COLORS.device,
 * ORIGIN_COLORS.remote, or PIN_BLUE from ir-pin-flag.ts).
 *
 * LAYOUT REWORKED for punch list item 9 (`header-pin-layout-handoff.md`,
 * owner-approved 2026-08-16), reconciled against this shipped component
 * per punch list item 11: the handoff's mockups were built before this
 * component was on a branch anyone could read, so its LAYOUT lands here
 * while this component's BEHAVIOR (reports the full new "on" list, the
 * parent refetches so the chips show what the backend actually kept)
 * is what stays.
 *
 * The layout change is one shape, and it buys two properties at once.
 * The label used to sit INSIDE the same wrapping flex as the chips,
 * which meant a wrapped second line of chips slid back under the label,
 * and two stacked groups could not line their colons up because each
 * label was only as wide as its own text. Now the label is a
 * fixed-width, right-justified flex item and the chips live in a
 * `flex-wrap` SIBLING, so wrapped lines always land under the chips
 * column and every row sharing a `labelWidth` shares a colon. Do not
 * "simplify" this back to text-align or a margin on the label alone --
 * the fixed-width-sibling shape is what makes both true together.
 *
 * `labelWidth` is derived per surface, not arbitrary: 80px on the
 * Remote header (sized to "RECEIVERS:", 10 characters) and 76px on the
 * Device header (sized to "EMITTERS:", 9). Re-measure against the
 * longest label in that column before adding a new one.
 *
 * The label text and the button glyph both follow the row's own live
 * pill count, not a static "is this editable" flag: zero chips on and
 * the label reads `labelEmpty` with a lone "+", one or more and it
 * reads `label` with "±". That rule holds for Receivers/Emitters too,
 * even though those are rarely empty in practice -- it is
 * row-state-driven, not row-identity-driven. `labelEmpty` is optional
 * and falls back to `label`, which is how the Receivers/Emitters rows
 * keep one caption in both states.
 *
 * Owner ruling 2026-08-16, the one place this deliberately parts from
 * the mockup: while the group is EXPANDED the button reads "×", not
 * the +/± glyph the mockup keeps. The mockup leaned on a border color
 * to say "open"; this component already had an explicit close
 * affordance and it stays.
 *
 * Selection on the pill, health on the dot (ember, 2026-10-19). The
 * pill says whether a row is on (tone border and wash) or off (grey,
 * hidden while collapsed). A row that sets `online` also gets a health
 * dot on every chip, on or off: solid green when HA can reach it, a
 * hollow ember ring when it cannot, and the one alarm, an ember edge
 * and wash, when it is on and offline. The Emitters and Receivers rows
 * set it; the Pin rows leave it undefined, because a Remote or a
 * Device has no health of its own, and keep the tone dot. The shared
 * healthDotStyles in ir-header-chip-styles.ts draws all of it.
 *
 * (The `readonly` prop retired in signpost 4, Track 4. It existed so
 * the gated Pin groups could be browsed while having no backend to
 * call; they have one now, and a prop whose only consumer went live
 * is dead weight.)
 *
 * Click-outside / Escape collapse is per-instance (each instance adds
 * its own document listeners while connected, mirroring the mockup's
 * global `collapseAllPickers()` but without a singleton registry --
 * Lit doesn't need one). A click that originates inside this
 * component's own composed path never collapses it, so clicking the
 * "+" or a chip doesn't immediately re-collapse the group it just
 * opened; two groups on the same page can be expanded independently.
 *
 * Fires `chips-changed` with detail: { value: string[] } (the full new
 * list of "on" row ids) -- same shape ir-emitter-picker.ts's
 * `emitters-changed` and ir-receiver-picker.ts's `receivers-changed`
 * already use, so a consumer wiring this in place of either dialog
 * picker can reuse its existing handler unchanged.
 */
import { LitElement, css, html } from "lit";
import { customElement, property, state } from "./decorators.js";
import { goneChipStyles, headerChipStyles } from "./ir-header-chip-styles.js";
import { healthChipClass, healthDotClass, healthPhrase } from "./entity-health.js";
import { t } from "./localize.js";

export interface HeaderChipRow {
    id: string;
    name: string;
    on: boolean;
    /** Health, for emitter and receiver rows: whether HA can reach the
     *  entity (entity-health.ts). Undefined on Pin rows, which keep the
     *  plain tone dot. */
    online?: boolean;
    /** Tooltip name when it should differ from `name`: an emitter's
     *  chip says its name once, its tooltip keeps HA's full one. */
    title?: string;
    /** In the scope, but Home Assistant no longer has it (receiver
     *  scope): drawn as a gone chip whose x fires `chip-remove`. Always
     *  `on`, so it shows while the row is collapsed. */
    gone?: boolean;
}

@customElement("ir-header-chip-group")
export class IrHeaderChipGroup extends LitElement {
    /** Caption while the row holds at least one "on" chip. */
    @property() public label = "";

    /** Caption while the row holds none -- optional, falls back to
     *  `label` so a row with one caption in both states says nothing. */
    @property() public labelEmpty = "";

    /** Fixed width of the label column, in px. Every row on the same
     *  header passes the same value; that is what aligns the colons. */
    @property({ type: Number }) public labelWidth = 80;

    @property({ attribute: false }) public rows: HeaderChipRow[] = [];

    /** Raw CSS color for "on" chips, the dot, and the border -- see the
     *  file header on why this stays a plain string. */
    @property() public tone = "var(--primary-color)";

    @property({ type: Boolean }) public disabled = false;

    /** Words in place of the chips while none is on and the row is
     *  collapsed ("Every receiver" for a Remote with no scope).
     *  Optional; without it the row shows only its button, as before. */
    @property() public emptyText = "";

    /** The x's words on a gone chip ("Remove from this Remote"). */
    @property() public removeLabel = "";

    @state() private _expanded = false;

    private _onDocClick = (e: MouseEvent): void => {
        if (!this._expanded) return;
        if (e.composedPath().includes(this)) return;
        this._expanded = false;
    };

    private _onDocKeydown = (e: KeyboardEvent): void => {
        if (e.key === "Escape" && this._expanded) this._expanded = false;
    };

    connectedCallback(): void {
        super.connectedCallback();
        document.addEventListener("click", this._onDocClick);
        document.addEventListener("keydown", this._onDocKeydown);
    }

    disconnectedCallback(): void {
        document.removeEventListener("click", this._onDocClick);
        document.removeEventListener("keydown", this._onDocKeydown);
        super.disconnectedCallback();
    }

    private _toggleExpanded(): void {
        if (this.disabled) return;
        this._expanded = !this._expanded;
    }

    private _toggleChip(row: HeaderChipRow): void {
        if (this.disabled || !this._expanded) return;
        const newIds = this.rows
            .map((r) => (r.id === row.id ? { ...r, on: !r.on } : r))
            .filter((r) => r.on)
            .map((r) => r.id);
        this.dispatchEvent(
            new CustomEvent("chips-changed", {
                detail: { value: newIds },
                bubbles: true,
                composed: true,
            }),
        );
    }

    render() {
        const on = this.rows.filter((r) => r.on);
        const visible = this._expanded ? this.rows : on;
        // Both the caption and the glyph read the live count, per the
        // handoff's row-state rule. "×" while expanded is the owner's
        // one deviation from the mockup (see the file header).
        const caption = on.length === 0 && this.labelEmpty ? this.labelEmpty : this.label;
        const glyph = this._expanded ? "×" : on.length === 0 ? "+" : "±";
        return html`
            <div class="hdr-row" style="--tone:${this.tone}">
                <span class="hdr-row-label" style="width:${this.labelWidth}px">${caption}</span>
                <div class="hdr-row-pills ${this._expanded ? "expanded" : ""}">
                    ${on.length === 0 && !this._expanded && this.emptyText
                        ? html`<span class="empty-text">${this.emptyText}</span>`
                        : ""}
                    ${visible.map((row) =>
                        row.gone ? this._renderGoneChip(row) : this._renderChip(row),
                    )}
                    <button
                        class="add-btn"
                        ?disabled=${this.disabled}
                        title=${this._expanded ? t("common.close") : t("hdrchips.expand_title")}
                        aria-label=${this._expanded ? t("common.close") : t("hdrchips.expand_title")}
                        @click=${this._toggleExpanded}
                    >${glyph}</button>
                </div>
            </div>
        `;
    }

    /** A receiver Home Assistant no longer has: the word on the chip,
     *  the id in its tooltip, and an x that asks the parent to remove it
     *  (the parent decides whether that needs asking first). The chip
     *  itself never toggles. */
    private _renderGoneChip(row: HeaderChipRow) {
        const words = t("hdrchips.gone_title", { name: row.title ?? row.name });
        return html`
            <span class="chip gone" role="group" aria-label=${words} title=${words}>
                <span class="gone-mark" aria-hidden="true"></span>
                <span class="chip-name gone-name">${row.name}</span>
                <span class="gone-word">${t("hdrchips.gone")}</span>
                <button
                    class="gone-x"
                    ?disabled=${this.disabled}
                    title=${this.removeLabel}
                    aria-label="${this.removeLabel}: ${row.name}"
                    @click=${(e: Event) => this._removeChip(row, e)}
                >×</button>
            </span>
        `;
    }

    private _removeChip(row: HeaderChipRow, e: Event): void {
        e.stopPropagation();
        if (this.disabled) return;
        this.dispatchEvent(
            new CustomEvent("chip-remove", {
                detail: { id: row.id },
                bubbles: true,
                composed: true,
            }),
        );
    }

    private _renderChip(row: HeaderChipRow) {
        const health = row.online !== undefined;
        const cls = health
            ? healthChipClass(row.on, row.online === true) || "off"
            : row.on
              ? "on"
              : "off";
        const dot = health ? `dot ${healthDotClass(row.online === true)}` : "dot";
        // "{name}, online, selected": the word stays off the chip and
        // reaches the tooltip and the accessible name. A Pin row has no
        // health to report and says only whether it is selected.
        const words = health
            ? healthPhrase(row.online === true, row.on, t)
            : row.on
              ? t("common.selected")
              : t("common.not_selected");
        return html`
            <button
                class="chip ${cls}"
                role="switch"
                aria-checked=${row.on ? "true" : "false"}
                aria-label="${row.name}, ${words}"
                ?disabled=${this.disabled}
                title="${row.title ?? row.name}, ${words}"
                @click=${() => this._toggleChip(row)}
            >
                <span class=${dot}></span>
                <span class="chip-name">${row.name}</span>
            </button>
        `;
    }

    static styles = [
        headerChipStyles,
        goneChipStyles,
        css`
            .empty-text {
                padding-top: 3px;
                font-size: 11.5px;
                color: var(--secondary-text-color);
            }
        `,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-header-chip-group": IrHeaderChipGroup;
    }
}
