/**
 * Shared signal-alias control used by both the Clips and Sniffer tabs.
 *
 * Renders a signal's S/L diamonds when it has no alias; once named, the
 * alias replaces the diamonds ("alias" in copper-amber + the name in the
 * diamond blue). Click the diamonds (or the alias) to edit inline; the x
 * clears it back to the diamonds, Enter/blur saves, Esc cancels.
 *
 * A row that arrives with a name of its own (``named``, an MC64 row's
 * "Channel 6 · Button 4", ``defaultName``) shows that name instead, as
 * a Device command row does: a dashed underline and a pencil on hover,
 * a click to rename in place. Its diamonds are drawn by the host on a
 * line of their own (``renderDiamonds``), display only. Saving the
 * default name stores nothing, so the row keeps following it.
 *
 * With ``open``, the name box is open from the start while the row has
 * no name, and stays open until it has one (a recognized button's row,
 * ``placeholder`` "Button 3"). It takes no focus by itself.
 *
 * Owns its own edit state and persists via api.setSignalAlias. Emits
 * ``alias-changed`` ({ id, alias }) on save so the host can sync
 * its local model, and ``alias-error`` (message) on failure.
 */
import { LitElement, html, css, type PropertyValues, type TemplateResult } from "lit";
import { DIAMOND_LONG_VAR, DIAMOND_SHORT_VAR } from "./ir-header-chip-styles.js";
import { customElement, property, state } from "./decorators.js";
import { t } from "./localize.js";
import type { HairApi } from "./api.js";
import type { UnknownSignal } from "./types.js";

// mdi:pencil-outline
const ICON_PENCIL =
    "M14.06,9L15,9.94L5.92,19H5V18.08L14.06,9M17.66,3C17.41,3 17.15,3.1 16.96,3.29L15.13,5.12L18.88,8.87L20.71,7.04C21.1,6.65 21.1,6.02 20.71,5.63L18.37,3.29C18.17,3.09 17.92,3 17.66,3M14.06,6.19L3,17.25V21H6.75L17.81,9.94L14.06,6.19Z";

/** A signal's long and short diamonds, display only: the two-line
 *  row's second line draws them with this (its host styles
 *  ``.diamond.long`` and ``.diamond.short``). */
export function renderDiamonds(pattern: string | null | undefined): TemplateResult {
    return html`${[...(pattern ?? "")].map((ch) =>
        ch === "L"
            ? html`<span class="diamond long">◆</span>`
            : html`<span class="diamond short">◇</span>`,
    )}`;
}

@customElement("ir-signal-alias")
export class IrSignalAlias extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property() public deviceId = "";
    @property({ attribute: false }) public signal!: UnknownSignal;
    @property({ type: Boolean }) public disabled = false;
    /** The row arrives with a name: show and rename that, not diamonds. */
    @property({ type: Boolean }) public named = false;
    /** The name it arrives with ("Channel 6 · Button 4"). */
    @property({ attribute: false }) public defaultName = "";

    /** Open the name box at once while the row has no name. */
    @property({ type: Boolean }) public open = false;
    /** The name box's placeholder, in place of the usual one. */
    @property() public placeholder = "";

    @state() private _editing = false;
    @state() private _draft = "";
    /** The box opened by itself: it takes no focus. */
    private _openedQuietly = false;

    /** The name just saved, until the host's row carries it. */
    private _saved = "";

    /** The box stays open: ``open`` and the row has no name. */
    private get _stayOpen(): boolean {
        return this.open && !this.signal?.alias && !this._saved;
    }

    protected willUpdate(changed: PropertyValues): void {
        if (changed.has("signal") && this.signal?.alias) this._saved = "";
        if (this._stayOpen && !this._editing && !this.disabled) {
            this._draft = "";
            this._editing = true;
            this._openedQuietly = true;
        } else if (this._editing && this._openedQuietly && !this._stayOpen) {
            this._editing = false;
        }
        super.willUpdate(changed);
    }

    protected updated(changed: PropertyValues): void {
        if (changed.has("_editing") && this._editing && !this._openedQuietly) {
            const input = this.shadowRoot?.querySelector<HTMLInputElement>(".alias-input");
            input?.focus();
            input?.select();
        }
    }

    private _startEdit(e?: Event): void {
        if (this.disabled) return;
        e?.stopPropagation();
        this._draft = this.signal.alias || (this.named ? this.defaultName : "");
        this._openedQuietly = false;
        this._editing = true;
    }

    private _onKeydown(e: KeyboardEvent): void {
        if (e.key === "Enter") {
            void this._commit();
        } else if (e.key === "Escape" && !this._stayOpen) {
            this._editing = false;
        }
    }

    private async _commit(): Promise<void> {
        if (!this._editing) return;
        let alias = this._draft.trim();
        if (!alias && this._stayOpen) return;
        this._editing = false;
        // The name it arrives with is no alias: keep following it.
        if (this.named && alias === this.defaultName) alias = "";
        if (alias === (this.signal.alias ?? "")) return;
        await this._save(alias);
    }

    private async _clear(): Promise<void> {
        this._editing = false;
        await this._save("");
    }

    private async _save(alias: string): Promise<void> {
        this._saved = alias;
        try {
            await this.api.setSignalAlias(this.deviceId, this.signal.id, alias);
            this.dispatchEvent(
                new CustomEvent("alias-changed", {
                    detail: { id: this.signal.id, alias },
                    bubbles: true,
                    composed: true,
                }),
            );
        } catch (err) {
            this._saved = "";
            this.requestUpdate();
            this.dispatchEvent(
                new CustomEvent("alias-error", {
                    detail: (err as Error).message,
                    bubbles: true,
                    composed: true,
                }),
            );
        }
    }

    render() {
        const sig = this.signal;
        if (this._editing) {
            return html`
                <span class="alias-edit" @click=${(e: Event) => e.stopPropagation()}>
                    <input
                        class="alias-input"
                        type="text"
                        .value=${this._draft}
                        placeholder=${this.placeholder || t("alias.placeholder")}
                        @input=${(e: Event) => {
                            this._draft = (e.target as HTMLInputElement).value;
                        }}
                        @keydown=${this._onKeydown}
                        @blur=${() => void this._commit()}
                    />
                    ${this._stayOpen
                        ? ""
                        : html`<button
                              class="alias-clear"
                              title=${t("alias.clear")}
                              @mousedown=${(e: Event) => e.preventDefault()}
                              @click=${() => void this._clear()}
                          >✕</button>`}
                </span>
            `;
        }
        if (this.named) {
            return html`<span
                class="editable-name ${this.disabled ? "locked" : ""}"
                title=${this.disabled ? "" : t("cmdrow.rename")}
                @click=${(e: Event) => this._startEdit(e)}
                >${sig.alias || this.defaultName}<span class="rename-pencil">&#9998;</span></span
            >`;
        }
        if (sig.alias) {
            return html`
                <span
                    class="alias-display ${this.disabled ? "locked" : ""}"
                    title=${this.disabled ? "" : t("alias.edit")}
                    @click=${(e: Event) => this._startEdit(e)}
                >
                    <span class="alias-label">${t("alias.tag")}</span>
                    <span class="alias-name">${sig.alias}</span>
                </span>
                <span class="trailing"><slot name="trailing"></slot></span>
            `;
        }
        return html`
            <span
                class="diamonds-wrap ${this.disabled ? "locked" : ""}"
                title=${this.disabled ? "" : t("alias.name")}
                @click=${(e: Event) => this._startEdit(e)}
            >
                ${sig.sl_pattern
                    ? html`<span class="diamonds"
                          >${[...sig.sl_pattern].map((ch) =>
                              ch === "L"
                                  ? html`<span class="diamond long">◆</span>`
                                  : html`<span class="diamond short">◇</span>`,
                          )}<span
                              class="trailing"
                              @click=${(e: Event) => e.stopPropagation()}
                              ><slot name="trailing"></slot></span
                          ></span
                      >`
                    : html`<span class="signal-short-label">${t("alias.unnamed")}</span
                          ><span
                              class="trailing"
                              @click=${(e: Event) => e.stopPropagation()}
                              ><slot name="trailing"></slot></span
                          >`}
                <ha-svg-icon class="alias-pencil" .path=${ICON_PENCIL}></ha-svg-icon>
            </span>
        `;
    }

    static styles = css`
        :host {
            display: inline-flex;
            align-items: center;
            min-width: 0;
        }
        .diamonds-wrap {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            cursor: pointer;
        }
        .diamonds-wrap.locked,
        .alias-display.locked {
            cursor: default;
        }
        .diamonds-wrap.locked .alias-pencil {
            display: none;
        }
        .diamonds {
            display: inline-flex;
            gap: 1px;
            flex-wrap: wrap;
            align-items: center;
            line-height: 1;
        }
        /* The TX-knob glyphs ride INSIDE the diamond run rather than
           beside this component (owner ruling, 2026-08-01). As an
           outside sibling they were fine next to a short alias but fell
           to the line below whenever the diamonds wrapped, because a
           wrapping run fills the row and a shadow host cannot share a
           line with its own overflow. Slotted in here they wrap with the
           diamonds and land immediately after the last one, which is
           where they read as belonging to the signal.

           The click guard matters: the diamond area opens the alias
           editor, and clicking a send-count glyph should not rename the
           signal. */
        .trailing {
            display: inline-flex;
            align-items: center;
            margin-left: 7px;
        }
        .trailing:empty {
            display: none;
        }
        .diamond {
            font-size: 0.7rem;
        }
        .diamond.long {
            color: ${DIAMOND_LONG_VAR};
        }
        .diamond.short {
            color: ${DIAMOND_SHORT_VAR};
        }
        .signal-short-label {
            font-size: 0.82rem;
            color: var(--secondary-text-color);
            font-style: italic;
        }
        .alias-pencil {
            --mdc-icon-size: 13px;
            color: var(--secondary-text-color);
            opacity: 0;
            transition: opacity 150ms ease;
        }
        .diamonds-wrap:hover .alias-pencil {
            opacity: 0.7;
        }
        .alias-display {
            display: inline-flex;
            align-items: baseline;
            gap: 7px;
            cursor: pointer;
        }
        .alias-label {
            font-size: 0.6rem;
            letter-spacing: 0.5px;
            text-transform: uppercase;
            color: #ba7517;
        }
        .alias-name {
            font-size: 0.9rem;
            color: var(--primary-color);
        }
        /* A named row's name, as a Device command row's (ir-command-row). */
        .editable-name {
            cursor: pointer;
            position: relative;
            display: inline-flex;
            align-items: center;
            font-weight: 500;
            font-size: 0.95rem;
            color: var(--primary-text-color);
            border-bottom: 1px dashed transparent;
            transition: border-color 150ms ease;
        }
        .editable-name:hover {
            border-bottom-color: var(--primary-color);
        }
        .editable-name.locked {
            cursor: default;
        }
        .editable-name.locked:hover {
            border-bottom-color: transparent;
        }
        .rename-pencil {
            position: absolute;
            left: 100%;
            top: 50%;
            transform: translate(-50%, -50%);
            pointer-events: none;
            font-size: 0.7rem;
            color: var(--secondary-text-color);
            opacity: 0;
            transition: opacity 150ms ease;
        }
        .editable-name:not(.locked):hover .rename-pencil {
            opacity: 1;
        }
        .alias-edit {
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }
        .alias-input {
            font-size: 0.85rem;
            font-family: inherit;
            border: 1px solid #b87333;
            border-radius: 4px;
            padding: 2px 6px;
            background: var(--card-background-color, #fff);
            color: var(--primary-text-color);
            outline: none;
            width: 150px;
        }
        .alias-clear {
            border: 1px solid var(--divider-color);
            border-radius: 4px;
            background: none;
            color: var(--secondary-text-color);
            cursor: pointer;
            font-size: 0.8rem;
            line-height: 1;
            padding: 3px 6px;
            transition: color 150ms ease, border-color 150ms ease;
        }
        .alias-clear:hover {
            color: #e65100;
            border-color: rgba(230, 81, 0, 0.4);
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-signal-alias": IrSignalAlias;
    }
}
