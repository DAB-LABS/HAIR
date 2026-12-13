/**
 * A heard button's recent presses, in a small popover from the caret at
 * the end of its Mirror row (owner's pick: a popover, not a row that
 * opens, since there is little to fill one). About ten lines show, and it
 * scrolls to the last 50: when each press started, which receiver heard
 * it, and the Held pill when it was held. Read from Home Assistant's
 * history of the button's entity (``hair/mirror/presses``); nothing is
 * kept for it. Read only: nothing to copy, nothing to change.
 *
 * The parent places it under the caret (``top``/``left``, viewport) and
 * drops it on ``close``: a click outside, Escape, a scroll or a resize.
 * It goes to the browser's top layer, as ir-pill-picker.ts does, so the
 * rows below never paint over it.
 */
import { LitElement, html, css, nothing } from "lit";
import type { HairApi } from "./api.js";
import { customElement, property, state } from "./decorators.js";
import { entityFullName } from "./entity-names.js";
import "./ir-held-pill.js";
import { t } from "./localize.js";
import { pressDay, type PressEntry, type PressHistory } from "./press-history.js";

@customElement("ir-press-history")
export class IrPressHistory extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public hass?: any;
    @property({ attribute: false }) public triggerId = "";
    @property({ attribute: false }) public name = "";
    @property({ type: Number }) public top = 0;
    @property({ type: Number }) public left = 0;
    /** The receiver's short name, as the Mirror's heard line says it. */
    @property({ attribute: false }) public nameOf?: (entityId: string) => string;
    /** The button that opened it: a click there is that button's to
     *  answer (it closes the popover), not an outside click. */
    @property({ attribute: false }) public opener?: HTMLElement;

    @state() private _history: PressHistory | null = null;
    @state() private _failed = false;

    connectedCallback(): void {
        super.connectedCallback();
        document.addEventListener("click", this._outside, true);
        window.addEventListener("scroll", this._away, true);
        window.addEventListener("resize", this._away);
        document.addEventListener("keydown", this._key, true);
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        document.removeEventListener("click", this._outside, true);
        window.removeEventListener("scroll", this._away, true);
        window.removeEventListener("resize", this._away);
        document.removeEventListener("keydown", this._key, true);
    }

    protected willUpdate(changed: Map<string, unknown>): void {
        if (changed.has("triggerId") && this.triggerId) void this._load();
    }

    /** To the browser's top layer, as ir-pill-picker.ts. A browser
     *  without popovers keeps the fixed panel. */
    protected updated(): void {
        const panel = this.renderRoot.querySelector<HTMLElement & { showPopover?: () => void }>(".panel");
        if (panel && typeof panel.showPopover === "function" && !panel.matches(":popover-open")) {
            panel.showPopover();
        }
    }

    private async _load(): Promise<void> {
        this._history = null;
        this._failed = false;
        try {
            this._history = await this.api.getMirrorPresses(this.triggerId);
        } catch {
            this._failed = true;
        }
    }

    private _close(): void {
        this.dispatchEvent(new CustomEvent("close", { bubbles: true, composed: true }));
    }

    private _outside = (e: Event) => {
        const path = e.composedPath();
        if (path.includes(this)) return;
        if (this.opener && path.includes(this.opener)) return;
        this._close();
    };
    private _away = (e: Event) => {
        // The list's own scrolling is not a reason to close.
        if (e.type === "scroll" && e.composedPath().includes(this)) return;
        this._close();
    };
    private _key = (e: KeyboardEvent) => {
        if (e.key === "Escape") this._close();
    };

    private _receiver(entityId: string | null): string {
        if (!entityId) return "";
        if (this.nameOf) return this.nameOf(entityId);
        if (this.hass?.states?.[entityId]) return entityFullName(this.hass, entityId);
        return entityId;
    }

    private _when(p: PressEntry): string {
        const at = new Date(p.at);
        const locale = this.hass?.locale?.language ?? this.hass?.language;
        const time = at.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit", second: "2-digit" });
        const day = pressDay(p.at, new Date());
        if (day === "today") return t("presses.today", { time });
        if (day === "yesterday") return t("presses.yesterday", { time });
        return at.toLocaleString(locale, {
            month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
        });
    }

    private _renderBody() {
        if (this._failed) return html`<div class="empty">${t("presses.failed")}</div>`;
        if (!this._history) return html`<div class="empty">${t("presses.loading")}</div>`;
        if (!this._history.available) return html`<div class="empty">${t("presses.no_history")}</div>`;
        if (this._history.presses.length === 0) return html`<div class="empty">${t("presses.none")}</div>`;
        return html`<div class="list" role="list">
            ${this._history.presses.map(
                (p) => html`<div class="line" role="listitem">
                    <span class="when">${this._when(p)}</span>
                    <span class="rx">${this._receiver(p.receiver)}</span>
                    ${p.held && p.duration_s !== null
                        ? html`<ir-held-pill .seconds=${p.duration_s}></ir-held-pill>`
                        : p.held_now
                          ? html`<span class="now">${t("presses.held_now")}</span>`
                          : nothing}
                </div>`,
            )}
        </div>`;
    }

    render() {
        const count = this._history?.presses.length ?? 0;
        return html`<div
            class="panel"
            role="dialog"
            aria-label=${t("presses.title", { name: this.name })}
            popover="manual"
            style="top:${this.top}px;left:${this.left}px"
            @click=${(e: Event) => e.stopPropagation()}
        >
            <div class="head">
                <span class="name">${this.name}</span>
                ${count > 0 ? html`<span class="count">${t("presses.count", { count })}</span>` : nothing}
            </div>
            ${this._renderBody()}
            <div class="foot">${t("presses.foot")}</div>
        </div>`;
    }

    static styles = css`
        .panel {
            position: fixed;
            z-index: 20;
            /* The popover's own defaults (centred, inset 0) undone: it
               sits where the caret put it. */
            inset: auto;
            margin: 0;
            overflow: visible;
            width: min(340px, calc(100vw - 16px));
            box-sizing: border-box;
            padding: 0;
            color: var(--primary-text-color);
            background: var(--card-background-color);
            border: 1px solid var(--divider-color);
            border-radius: 8px;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
            font-size: 13px;
        }
        .head {
            display: flex;
            justify-content: space-between;
            gap: 8px;
            padding: 9px 14px 7px;
            border-bottom: 1px solid var(--divider-color);
        }
        .name {
            font-weight: 600;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .count {
            color: var(--secondary-text-color);
            font-size: 12px;
            white-space: nowrap;
        }
        /* About ten lines show; the rest scroll. */
        .list {
            max-height: 262px;
            overflow-y: auto;
            padding: 4px 0;
        }
        .line {
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 4px 14px;
            min-height: 18px;
        }
        .when {
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }
        .rx {
            flex: 1;
            min-width: 0;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            color: var(--secondary-text-color);
        }
        .now {
            font-size: 11.5px;
            color: var(--primary-color);
            white-space: nowrap;
        }
        .empty {
            padding: 14px;
            color: var(--secondary-text-color);
        }
        .foot {
            padding: 6px 14px 8px;
            border-top: 1px solid var(--divider-color);
            font-size: 11.5px;
            color: var(--secondary-text-color);
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-press-history": IrPressHistory;
    }
}
