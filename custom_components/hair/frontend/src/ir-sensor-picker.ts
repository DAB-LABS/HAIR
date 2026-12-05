/**
 * The settings dialogs' one sensor picker: the state source and the
 * room sensors use it alike, so every sensor field looks and answers
 * the same.
 *
 * House-built rather than <ha-entity-picker>: that component leans on
 * the lazy-loaded <ha-combo-box>/<ha-textfield> family, which renders
 * as an empty, unfocusable shell inside a custom panel. The closed
 * field is one line, sized to what it shows: the entity's health dot
 * and its name, with the entity id in its tooltip. It opens a floating
 * list (a combobox; ir-capture-switch-menu.ts is the nearest
 * precedent): a search over None, then each group under its heading,
 * each row the name over the entity id. The list goes to the browser's
 * top layer, as the pill pickers' menus do (ir-pill-picker.ts), so no
 * dialog surface or scroll area can clip it, however few settings the
 * dialog has. The search matches a name or an
 * entity id and never hides the chosen row; how the field and the list
 * answer clicks and keys is pickerStep's (state-source.ts). What to
 * offer is the caller's: it passes the groups, and the value it
 * stores, so a stored entity the filter no longer matches is still
 * offered and never lost.
 *
 * A pick is told as a ``value-changed`` event, its detail the entity id
 * ("" for None).
 */
import { LitElement, html, css } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t } from "./localize.js";
import { dialogStyles } from "./ir-dialog-styles.js";
import { isEntityOnline } from "./entity-health.js";
import { dotClass } from "./hair-colors.js";
import { healthDotStyles } from "./ir-header-chip-styles.js";
import { popoverStyles } from "./ir-popover-styles.js";
import { settingsSectionStyles } from "./settings-section-styles.js";
import {
    PANEL_GAP,
    PICKER_CLOSED,
    filterCandidates,
    pickerOptionsOf,
    pickerStep,
    placePanel,
    type PanelPlacement,
    type PickerEvent,
    type PickerState,
    type SourceCandidate,
} from "./state-source.js";

/** One group of the open list. A group without a label shows no
 * heading (a picker with a single group). */
export interface SensorPickerGroup {
    label?: string;
    hint?: string;
    items: SourceCandidate[];
}

/** The open list is never narrower than this, however short the closed
 * field is; placePanel keeps it inside the window. */
const PANEL_MIN_WIDTH = 300;

/** Is focus, through any shadow roots, on something a user types into
 * or presses? */
function focusIsOnAControl(): boolean {
    let el: Element | null = document.activeElement;
    while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
    if (!el || el === document.body) return false;
    return el.matches(
        "input, textarea, select, button, a[href], [contenteditable=''], [contenteditable='true'], [tabindex]:not([tabindex='-1'])",
    );
}

@customElement("ir-sensor-picker")
export class IrSensorPicker extends LitElement {
    @property({ attribute: false }) public hass: any;
    @property({ attribute: false }) public groups: SensorPickerGroup[] = [];
    /** The chosen entity id, "" for None. */
    @property() public value = "";
    /** The field's accessible name: the row label it sits beside. */
    @property() public label = "";
    @property({ type: Boolean }) public busy = false;

    /** Closed, or open with its search and the option the arrow keys
     * are on (state-source.ts pickerStep). */
    @state() private _picker: PickerState = PICKER_CLOSED;
    /** Where the open list floats, and the correction for a containing
     * block that is not the window (see _placePanel). */
    @state() private _panel: PanelPlacement | null = null;
    @state() private _panelShift = { dx: 0, dy: 0 };
    private _trackFrame = 0;
    private _trackedBox = "";

    disconnectedCallback(): void {
        super.disconnectedCallback();
        this._stopPanelTracking();
    }

    /** The open list goes to the top layer. A browser without popovers
     * keeps the fixed list. */
    protected updated(): void {
        const panel = this.renderRoot.querySelector<
            HTMLElement & { showPopover?: () => void }
        >(".source-panel");
        if (
            panel &&
            typeof panel.showPopover === "function" &&
            !panel.matches(":popover-open")
        ) {
            panel.showPopover();
        }
    }

    private _shown(query: string, keep: boolean): SourceCandidate[][] {
        const current = keep ? this.value || null : null;
        return this.groups.map((g) => filterCandidates(g.items, query, current));
    }

    private _pick(entityId: string): void {
        if (this.busy || entityId === this.value) return;
        this.value = entityId;
        this.dispatchEvent(
            new CustomEvent("value-changed", { detail: { value: entityId } }),
        );
    }

    /**
     * Every click and key on the picker goes through pickerStep; this
     * carries out what the step asks. A handled key is cancelled and
     * stopped here, so Escape closes the list and never reaches the
     * dialog around it.
     */
    private _pickerEvent(event: PickerEvent, dom?: Event): void {
        if (this.busy && !this._picker.open) return;
        const chosen = this.value;
        const step = pickerStep(this._picker, event, chosen, (query, keep = true) =>
            pickerOptionsOf(this._shown(query, keep)),
        );
        if (step.handled && dom) {
            dom.preventDefault();
            dom.stopPropagation();
        }
        const wasOpen = this._picker.open;
        this._picker = step.state;
        if (step.pick !== undefined) this._pick(step.pick);
        if (!wasOpen && step.state.open) {
            // Placed before the first render: a list that is not yet
            // visible cannot take focus.
            const field = this.renderRoot.querySelector<HTMLElement>(".source-field");
            if (field) {
                this._panel = placePanel(this._panelBox(field), {
                    width: window.innerWidth,
                    height: window.innerHeight,
                });
            }
            this._startPanelTracking();
        }
        if (wasOpen && !step.state.open) this._stopPanelTracking();
        void this.updateComplete.then(() => {
            const root = this.renderRoot;
            if (step.focusSearch) {
                root.querySelector<HTMLInputElement>(".source-search")?.focus();
            }
            if (step.focusField && event.kind !== "outside") {
                root.querySelector<HTMLElement>(".source-field")?.focus();
            }
            root.querySelector<HTMLElement>(".source-row.active")?.scrollIntoView({
                block: "nearest",
            });
        });
    }

    /** The box the list is placed from: the field's, widened to the
     * list's least width. */
    private _panelBox(field: HTMLElement) {
        const r = field.getBoundingClientRect();
        return {
            top: r.top,
            bottom: r.bottom,
            left: r.left,
            width: Math.max(r.width, PANEL_MIN_WIDTH),
        };
    }

    /**
     * A press anywhere but the field or the list closes it. Focus goes
     * back to the field once the press is over, unless the press put it
     * on another control, which is where the user meant it to go.
     */
    private _onOutsidePointer = (e: Event): void => {
        const path = e.composedPath();
        const field = this.renderRoot.querySelector<HTMLElement>(".source-field");
        const panel = this.renderRoot.querySelector(".source-panel");
        if ((field && path.includes(field)) || (panel && path.includes(panel))) {
            return;
        }
        this._pickerEvent({ kind: "outside" });
        window.addEventListener(
            "pointerup",
            () =>
                setTimeout(() => {
                    if (!focusIsOnAControl()) field?.focus();
                }),
            { once: true, capture: true },
        );
    };

    /**
     * While the list is open it follows the field. Any of the scroll
     * areas between here and the window can move it, and a scroll event
     * from inside another shadow root never reaches a listener out
     * here, so the field's box is checked once a frame instead, and the
     * list placed again when it or the window changes.
     */
    private _startPanelTracking(): void {
        document.addEventListener("pointerdown", this._onOutsidePointer, true);
        this._trackedBox = "";
        const tick = () => {
            const field = this.renderRoot.querySelector<HTMLElement>(".source-field");
            if (field) {
                const r = field.getBoundingClientRect();
                const box = `${r.top},${r.left},${r.width},${r.height},${window.innerWidth},${window.innerHeight}`;
                if (box !== this._trackedBox) {
                    this._trackedBox = box;
                    void this._placePanel(field);
                }
            }
            this._trackFrame = requestAnimationFrame(tick);
        };
        this._trackFrame = requestAnimationFrame(tick);
    }

    private _stopPanelTracking(): void {
        document.removeEventListener("pointerdown", this._onOutsidePointer, true);
        cancelAnimationFrame(this._trackFrame);
        this._trackFrame = 0;
        this._panel = null;
    }

    /**
     * Fixed, from the field's box (placePanel), so no scroll area in the
     * dialog clips it and it floats over what follows. Fixed means the
     * window only when no ancestor makes itself the containing block (a
     * transform does); the list is measured once placed, and any
     * difference from where it was meant to be is kept as a shift.
     */
    private async _placePanel(field: HTMLElement): Promise<void> {
        const r = this._panelBox(field);
        const place = placePanel(r, {
            width: window.innerWidth,
            height: window.innerHeight,
        });
        this._panel = place;
        await this.updateComplete;
        const panel = this.renderRoot.querySelector<HTMLElement>(".source-panel");
        if (!panel || !this._picker.open) return;
        const got = panel.getBoundingClientRect();
        const dx = place.left - got.left;
        const dy = place.up
            ? r.top - PANEL_GAP - got.bottom
            : r.bottom + PANEL_GAP - got.top;
        if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
            this._panelShift = {
                dx: this._panelShift.dx + dx,
                dy: this._panelShift.dy + dy,
            };
        }
    }

    render() {
        return html`${this._renderField()}
        ${this._picker.open ? this._renderPanel() : ""}`;
    }

    /**
     * The closed field: the health dot and the name on one line, or
     * None alone, with the caret on the right; the entity id is in the
     * tooltip. A combobox: click, Enter, Space or Arrow Down opens the
     * list.
     */
    private _renderField() {
        const id = this.value;
        const known = this.groups
            .flatMap((g) => g.items)
            .find((c) => c.entityId === id);
        const name = id
            ? (known?.name ?? this.hass?.states?.[id]?.attributes?.friendly_name ?? id)
            : t("devsettings.sensor_none");
        const open = this._picker.open;
        return html`<div
            class="source-field ${open ? "open" : ""}"
            role="combobox"
            tabindex=${this.busy ? "-1" : "0"}
            aria-label=${this.label}
            aria-haspopup="listbox"
            aria-expanded=${open ? "true" : "false"}
            aria-controls="source-listbox"
            aria-disabled=${this.busy ? "true" : "false"}
            title=${id ? `${name} · ${id}` : name}
            @click=${(e: Event) => this._pickerEvent({ kind: "field-click" }, e)}
            @keydown=${(e: KeyboardEvent) =>
                this._pickerEvent({ kind: "field-key", key: e.key }, e)}
        >
            ${id ? this._renderDot(id, true) : ""}
            <span class="iname">${name}</span>
            <span class="select-chevron" aria-hidden="true"></span>
        </div>`;
    }

    /**
     * The open list, floating over the dialog (ir-popover-styles): the
     * search, which takes focus, then None and the groups. The arrow
     * keys move the active option from the search
     * (aria-activedescendant); headings are not options.
     */
    private _renderPanel() {
        const shown = this._shown(this._picker.query, true);
        const place = this._panel;
        const options = pickerOptionsOf(shown);
        const optionId = (entityId: string) =>
            `source-opt-${options.indexOf(entityId)}`;
        const active = this._picker.active;
        const style = place
            ? [
                  `left:${place.left + this._panelShift.dx}px`,
                  `width:${place.width}px`,
                  `max-height:${place.maxHeight}px`,
                  place.up
                      ? `bottom:${place.bottom - this._panelShift.dy}px`
                      : `top:${place.top + this._panelShift.dy}px`,
              ].join(";")
            : "visibility:hidden";
        const row = (entityId: string, name: string) =>
            this._renderRow(entityId, name, optionId(entityId), active);
        const found = shown.reduce((n, items) => n + items.length, 0);
        return html`<div
            class="action-popover source-panel ${place?.up ? "up" : ""}"
            popover="manual"
            style=${style}
            @keydown=${(e: KeyboardEvent) =>
                this._pickerEvent({ kind: "panel-key", key: e.key }, e)}
        >
            <input
                class="source-search"
                type="text"
                .value=${this._picker.query}
                placeholder=${t("devsettings.source_search")}
                aria-label=${t("devsettings.source_search")}
                aria-controls="source-listbox"
                aria-activedescendant=${active !== null && options.includes(active)
                    ? optionId(active)
                    : ""}
                @input=${(e: Event) =>
                    this._pickerEvent({
                        kind: "query",
                        value: (e.target as HTMLInputElement).value,
                    })}
            />
            <div
                class="source-list"
                id="source-listbox"
                role="listbox"
                aria-label=${this.label}
            >
                ${row("", t("devsettings.sensor_none"))}
                ${this.groups.map((group, i) => {
                    const items = shown[i];
                    if (!items.length) return "";
                    if (!group.label) {
                        return items.map((c) => row(c.entityId, c.name));
                    }
                    return html`<div role="group" aria-label=${group.label}>
                        <div class="source-group" aria-hidden="true">
                            ${group.label}
                            ${group.hint
                                ? html`<span class="source-group-hint">${group.hint}</span>`
                                : ""}
                        </div>
                        ${items.map((c) => row(c.entityId, c.name))}
                    </div>`;
                })}
                ${found === 0
                    ? html`<div class="source-none">${t("devsettings.source_no_match")}</div>`
                    : ""}
            </div>
        </div>`;
    }

    /** The health dot: bright on the closed field, which names the
     *  entity in use, dull in the list, where nothing is picked yet, as
     *  every picker's dots are. None has a ring in the list, where it
     *  is one of the options, and no dot on the closed field. */
    private _renderDot(entityId: string, bright = false) {
        return entityId
            ? html`<span
                  class="dot ${dotClass(isEntityOnline(this.hass?.states, entityId), bright)}"
              ></span>`
            : html`<span class="dot dot-none"></span>`;
    }

    /** One option of the open list, the shape of the RX-CAPTURE switch
     * search (ir-capture-switch-menu.ts): the health dot, the name over
     * the entity id, the chosen row tinted, the active one outlined.
     * None has no id. Not a button: the search keeps focus, so a press
     * here must not take it. */
    private _renderRow(
        entityId: string,
        name: string,
        id: string,
        active: string | null,
    ) {
        const chosen = this.value === entityId;
        return html`<div
            id=${id}
            class="source-row ${chosen ? "cur" : ""} ${active === entityId ? "active" : ""}"
            role="option"
            aria-selected=${chosen ? "true" : "false"}
            title=${entityId ? `${name} · ${entityId}` : name}
            @pointerdown=${(e: Event) => e.preventDefault()}
            @click=${() => this._pickerEvent({ kind: "row", entityId })}
        >
            ${this._renderDot(entityId)}
            <span class="txt">
                <span class="iname">${name}</span>
                ${entityId ? html`<span class="iid">${entityId}</span>` : ""}
            </span>
        </div>`;
    }

    static styles = [
        dialogStyles,
        settingsSectionStyles,
        css`
            :host {
                display: inline-block;
                min-width: 0;
                max-width: 100%;
                vertical-align: middle;
            }
            /* The closed field: one control of the settings rows
               (settings-section-styles.ts .ctl), sized to its name. */
            .source-field {
                display: flex;
                align-items: center;
                gap: 7px;
                position: relative;
                box-sizing: border-box;
                max-width: 100%;
                height: var(--settings-ctl-height);
                padding: 0 24px 0 9px;
                border: 1px solid var(--divider-color);
                border-radius: 6px;
                background: var(--card-background-color);
                color: var(--primary-text-color);
                font-size: var(--settings-ctl-font);
                white-space: nowrap;
                cursor: pointer;
            }
            .source-field:focus,
            .source-field.open {
                outline: none;
                border-color: var(--primary-color);
            }
            .source-field[aria-disabled="true"] {
                cursor: default;
                opacity: 0.6;
            }
            .source-field .select-chevron {
                position: absolute;
                top: 50%;
                right: 5px;
                transform: translateY(-50%);
            }
            /* The popover's own defaults (centred, inset 0) undone: the
               list is placed from the field. */
            .action-popover.source-panel {
                inset: auto;
                margin: 0;
                display: flex;
                flex-direction: column;
                max-width: none;
                min-width: 0;
                box-sizing: border-box;
                padding: 6px;
                overflow: hidden;
            }
            .source-panel .source-search {
                flex: none;
                margin-bottom: 6px;
            }
            .source-list {
                flex: 1 1 auto;
                min-height: 0;
                overflow-y: auto;
                border-top: 1px solid var(--divider-color);
            }
            .source-group {
                display: flex;
                flex-direction: column;
                gap: 2px;
                padding: 9px 10px 5px;
                border-bottom: 1px solid var(--divider-color);
                background: var(--secondary-background-color);
                font-size: 0.7rem;
                text-transform: uppercase;
                letter-spacing: 0.06em;
                color: var(--secondary-text-color);
            }
            .source-group-hint {
                font-size: 0.75rem;
                text-transform: none;
                letter-spacing: normal;
                line-height: 1.35;
            }
            .source-row {
                display: flex;
                align-items: center;
                gap: 10px;
                padding: 7px 10px;
                border-bottom: 1px solid var(--divider-color);
                font-size: 0.9rem;
                color: var(--primary-text-color);
                cursor: pointer;
            }
            .source-row:hover {
                background: var(--secondary-background-color);
            }
            .source-row.cur {
                background: color-mix(in srgb, var(--primary-color) 10%, transparent);
            }
            .source-row.active {
                box-shadow: inset 0 0 0 1px var(--primary-color);
            }
            .dot {
                width: 7px;
                height: 7px;
                border-radius: 50%;
                flex: none;
            }
            .dot-none {
                box-sizing: border-box;
                border: 1.4px solid var(--secondary-text-color);
            }
            .source-row .txt {
                display: flex;
                flex-direction: column;
                min-width: 0;
            }
            .iname,
            .iid {
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .source-row .iid {
                font-size: 0.7rem;
                color: var(--secondary-text-color);
                margin-top: 1px;
            }
            .source-none {
                padding: 14px 10px;
                color: var(--secondary-text-color);
                font-style: italic;
            }
        `,
        popoverStyles,
        healthDotStyles,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-sensor-picker": IrSensorPicker;
    }
}
