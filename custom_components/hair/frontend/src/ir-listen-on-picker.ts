/**
 * Which receiver to listen on: one picker, shared by the signal
 * editor's Listen and the rolling-remote Learn. Not ir-receiver-picker, which picks a trigger's
 * receivers, several at a time.
 *
 * Closed, it is one box: the picked receiver's health dot, bright,
 * because it names the receiver in use, then its name (or the host's
 * own words, such as the editor's "Listen on {name}"), then a caret.
 * Open, it lists every receiver offered, one row each: a dull dot, the
 * name, a line under it saying whether the receiver opens a capture
 * window or is always listening, and an optional extra after that line
 * (its MHz, "last heard this remote"). Choosing fires ``pick`` with the
 * receiver; the host keeps the choice.
 *
 * The menu goes to the browser's top layer as a popover, like the
 * pill's own pickers, so neither a dialog's scroll box nor a pill's
 * stacking context can clip or cover it. It opens under the box, or
 * over it when the window has no room below (the Fix window's footer).
 * A browser without popovers keeps the same menu, fixed to the window.
 *
 * ``split`` joins the box to a button on its left (the editor's Listen),
 * as one control in two halves.
 */
import { LitElement, html, css, nothing, svg } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t } from "./localize.js";
import { dotClass } from "./hair-colors.js";
import { isEntityOnline } from "./entity-health.js";
import { dialogStyles } from "./ir-dialog-styles.js";
import { healthDotStyles } from "./ir-header-chip-styles.js";
import type { ListenChoice } from "./ir-listen-state.js";
import { listenOnSubKey, menuPlace } from "./listen-pick.js";

const CARET = svg`<path d="M7,10L12,15L17,10H7Z" />`;
const CHECK = svg`<path d="M21,7L9,19L3.5,13.5L4.91,12.09L9,16.17L19.59,5.59L21,7Z" />`;

/** One receiver the picker offers. */
export interface ListenOnRow extends ListenChoice {
    /** Said after the row's own line, such as "433.92 MHz", or empty. */
    extra?: string;
}

@customElement("ir-listen-on-picker")
export class IrListenOnPicker extends LitElement {
    @property({ attribute: false }) public hass?: any;
    @property({ attribute: false }) public rows: ListenOnRow[] = [];
    /** The receiver picked now. */
    @property({ attribute: false }) public value: string | null = null;
    /** The box's words; empty reads the picked receiver's name. */
    @property({ attribute: false }) public label = "";
    @property({ type: Boolean, reflect: true }) public disabled = false;
    /** Joined to a button on its left, as one control. */
    @property({ type: Boolean, reflect: true }) public split = false;

    @state() private _menu: { top: number; left: number } | null = null;
    /** False until the open menu has been measured and placed. */
    private _placed = false;

    disconnectedCallback(): void {
        super.disconnectedCallback();
        this._close();
    }

    /** Close the menu, if it is open (the host's own Listen does). */
    public close(): void {
        this._close();
    }

    private get _current(): ListenOnRow | null {
        return this.rows.find((r) => r.entityId === this.value) ?? null;
    }

    private _online(entityId: string): boolean {
        return isEntityOnline(this.hass?.states, entityId);
    }

    /** Bright on the closed box, which names the receiver in use; dull
     *  in the menu, where nothing is picked yet. */
    private _dot(entityId: string, bright = false) {
        return html`<span class="dot rx-dot ${dotClass(this._online(entityId), bright)}"></span>`;
    }

    private _health(entityId: string): string {
        return t(this._online(entityId) ? "common.online" : "common.offline");
    }

    private _outside = (e: Event) => {
        if (!e.composedPath().includes(this)) this._close();
    };
    private _away = (e: Event) => {
        // The menu's own scroll keeps it open.
        if (e.type === "scroll" && e.composedPath().includes(this)) return;
        this._close();
    };

    private _close(): void {
        if (this._menu === null) return;
        this._menu = null;
        document.removeEventListener("click", this._outside, true);
        window.removeEventListener("scroll", this._away, true);
        window.removeEventListener("resize", this._away);
    }

    private _open(): void {
        if (this.disabled || this.rows.length === 0) return;
        const box = this.renderRoot.querySelector<HTMLElement>(".pick")?.getBoundingClientRect();
        if (!box) return;
        this._placed = false;
        this._menu = { top: box.bottom + 4, left: Math.max(8, box.left) };
        document.addEventListener("click", this._outside, true);
        window.addEventListener("scroll", this._away, true);
        window.addEventListener("resize", this._away);
    }

    /** A Listen starting disables the box: an open menu goes with it. */
    protected willUpdate(changed: Map<string, unknown>): void {
        if (changed.has("disabled") && this.disabled) this._close();
    }

    /** Top layer first, then placed from the menu's own size. */
    protected updated(): void {
        const menu = this.renderRoot.querySelector<HTMLElement & { showPopover?: () => void }>(
            ".rx-menu",
        );
        if (!menu) return;
        if (typeof menu.showPopover === "function" && !menu.matches(":popover-open")) {
            menu.showPopover();
        }
        if (this._placed) return;
        this._placed = true;
        const box = this.renderRoot.querySelector<HTMLElement>(".pick")?.getBoundingClientRect();
        if (box) {
            const place = menuPlace(
                box,
                menu.offsetHeight,
                { width: window.innerWidth, height: window.innerHeight },
                menu.offsetWidth,
            );
            menu.style.top = `${place.top}px`;
            menu.style.left = `${place.left}px`;
        }
        (
            menu.querySelector<HTMLElement>(".rx-item.cur") ??
            menu.querySelector<HTMLElement>(".rx-item")
        )?.focus();
    }

    private _pick(entityId: string): void {
        this._close();
        if (entityId === this.value) return;
        this.dispatchEvent(
            new CustomEvent("pick", { detail: { value: entityId }, bubbles: true, composed: true }),
        );
    }

    private _onKey(e: KeyboardEvent): void {
        if (e.key === "Escape" && this._menu !== null) {
            // Close the menu, not the dialog around it.
            e.stopPropagation();
            e.preventDefault();
            this._close();
            this.renderRoot.querySelector<HTMLElement>(".pick")?.focus();
            return;
        }
        if (this._menu === null || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
        e.preventDefault();
        const items = Array.from(this.renderRoot.querySelectorAll<HTMLElement>(".rx-item"));
        const at = items.indexOf((this.renderRoot as ShadowRoot).activeElement as HTMLElement);
        const next = e.key === "ArrowDown" ? Math.min(items.length - 1, at + 1) : Math.max(0, at - 1);
        items[next]?.focus();
    }

    render() {
        const current = this._current;
        if (!current) return nothing;
        return html`<span class="wrap" @keydown=${this._onKey}>
            <button
                class="action-btn pick ${this._menu ? "open" : ""}"
                title="${t("listen.pick_receiver")}: ${current.name}, ${this._health(current.entityId)}"
                aria-haspopup="menu"
                aria-expanded=${this._menu ? "true" : "false"}
                ?disabled=${this.disabled}
                @click=${() => (this._menu ? this._close() : this._open())}
            >
                ${this._dot(current.entityId, true)}
                <span class="rx-name">${this.label || current.name}</span>
                <svg class="caret" viewBox="0 0 24 24" aria-hidden="true">${CARET}</svg>
            </button>
            ${this._menu
                ? html`<div
                      class="rx-menu"
                      role="menu"
                      popover="manual"
                      style="top:${this._menu.top}px;left:${this._menu.left}px"
                  >
                      ${this.rows.map(
                          (c) => html`<button
                              class="rx-item ${c.entityId === current.entityId ? "cur" : ""}"
                              role="menuitemradio"
                              aria-checked=${c.entityId === current.entityId ? "true" : "false"}
                              title="${c.name}, ${this._health(c.entityId)} · ${c.entityId}"
                              @click=${() => this._pick(c.entityId)}
                          >
                              ${this._dot(c.entityId)}
                              <span class="rx-txt">
                                  <span>${c.name}</span>
                                  <span class="rx-sub"
                                      >${t(listenOnSubKey(c))}${c.extra
                                          ? html` · <span class="rx-extra">${c.extra}</span>`
                                          : nothing}</span
                                  >
                              </span>
                              ${c.entityId === current.entityId
                                  ? html`<svg class="check" viewBox="0 0 24 24" aria-hidden="true">${CHECK}</svg>`
                                  : nothing}
                          </button>`,
                      )}
                  </div>`
                : nothing}
        </span>`;
    }

    static styles = [
        dialogStyles,
        css`
            :host {
                display: inline-flex;
                align-items: stretch;
                min-width: 0;
                max-width: 100%;
            }
            .wrap {
                display: inline-flex;
                align-items: stretch;
                min-width: 0;
            }
            .pick {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                min-width: 0;
                max-width: 260px;
                padding: 6px 8px 6px 10px;
                color: var(--primary-text-color);
                text-transform: none;
            }
            :host([split]) .pick {
                max-width: 220px;
                margin-left: -1px;
                padding-top: 0;
                padding-bottom: 0;
                border-top-left-radius: 0;
                border-bottom-left-radius: 0;
                color: var(--secondary-text-color);
            }
            .pick:hover:not(:disabled) {
                background: var(--secondary-background-color);
            }
            .pick.open,
            .pick:focus-visible {
                outline: none;
                border-color: var(--primary-color);
            }
            .rx-name {
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            /* The health dot's size; its colour and ring come from the
               shared healthDotStyles (loaded last). */
            .rx-dot {
                width: 6px;
                height: 6px;
                border-radius: 50%;
                flex: none;
                --hair-ring: 7px;
            }
            .caret {
                width: 16px;
                height: 16px;
                flex: none;
                fill: currentColor;
            }
            .rx-menu {
                position: fixed;
                /* The popover's own defaults (centred, inset 0) undone. */
                inset: auto;
                margin: 0;
                z-index: 20;
                overflow: auto;
                max-height: calc(100vh - 16px);
                color: var(--primary-text-color);
                min-width: 230px;
                max-width: min(320px, calc(100vw - 16px));
                background: var(--card-background-color);
                border: 1px solid var(--divider-color);
                border-radius: 8px;
                box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
                padding: 6px 0;
            }
            .rx-item {
                display: flex;
                align-items: center;
                gap: 9px;
                width: 100%;
                padding: 8px 14px;
                border: none;
                background: none;
                font: inherit;
                font-size: 0.85rem;
                text-align: left;
                color: var(--primary-text-color);
                cursor: pointer;
            }
            .rx-item:hover,
            .rx-item:focus-visible {
                outline: none;
                background: var(--secondary-background-color);
            }
            .rx-item.cur {
                background: color-mix(in srgb, var(--primary-color) 10%, transparent);
            }
            .rx-item .rx-dot {
                width: 7px;
                height: 7px;
                --hair-ring: 8px;
            }
            .rx-txt {
                display: flex;
                flex-direction: column;
                min-width: 0;
            }
            .rx-sub {
                font-size: 0.72rem;
                color: var(--secondary-text-color);
            }
            .rx-extra {
                font-variant-numeric: tabular-nums;
            }
            .check {
                width: 14px;
                height: 14px;
                flex: none;
                margin-left: auto;
                fill: var(--primary-color);
            }
        `,
        healthDotStyles,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-listen-on-picker": IrListenOnPicker;
    }
}
