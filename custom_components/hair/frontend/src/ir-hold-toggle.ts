/**
 * The hold timing glyph on an always-on infrared receiver's Sniffer pill
 * (hold_ear.py).
 *
 * A board can carry two infrared receivers on one sensor: the main one,
 * which hands over a held button only after it is let go (it waits long
 * enough to keep an air conditioner press whole), and a second one with
 * a short wait, which reports every repeat as it happens, like a
 * stopwatch. Hold timing is shown and switched here, on the second
 * receiver's pill. On, HAIR stops counting what it hears as presses and
 * uses it only to time holds.
 *
 * One glyph, one click, two looks: blue when on and grey when off
 * (owner). A receiver HAIR recognizes for sure is on without a click
 * (hold_ear.py), and normally stays on; the user's click is "off", for a
 * problem or for not wanting hold timing, and is remembered. Where HAIR
 * is not sure it leaves it off. The main receiver is the only other
 * always-on infrared receiver on the device, or the one HAIR suggests;
 * only when there are two or more and HAIR suggests none does a click
 * ask which (hold-toggle.ts). Saves through ``hair/receivers/hold_for`` and
 * fires ``hold-ear-changed`` so the Sniffer re-reads its rows. Every
 * click and keydown stops here.
 *
 * A lone ESPHome receiver with no hold receiver shows the glyph grey as
 * a hint: some boards can add one. Its click opens the page that says
 * how, in a new tab; it saves nothing.
 */
import { LitElement, html, css, nothing, svg } from "lit";
import type { HairApi } from "./api.js";
import { customElement, property, state } from "./decorators.js";
import { entityFullName } from "./entity-names.js";
import { t } from "./localize.js";
import type { CaptureReceiverRow } from "./types.js";
import { hasHoldToggle, holdClick, holdTitleKey, holdToggle } from "./hold-toggle.js";

export { hasHoldToggle } from "./hold-toggle.js";

// A stopwatch: mdi:timer-outline, @mdi/js 7.4.47 (card-icons.ts).
const STOPWATCH = svg`<path d="M12,20A7,7 0 0,1 5,13A7,7 0 0,1 12,6A7,7 0 0,1 19,13A7,7 0 0,1 12,20M19.03,7.39L20.45,5.97C20,5.46 19.55,5 19.04,4.56L17.62,6C16.07,4.74 14.12,4 12,4A9,9 0 0,0 3,13A9,9 0 0,0 12,22C17,22 21,17.97 21,13C21,10.88 20.26,8.93 19.03,7.39M11,14H13V8H11M15,1H9V3H15V1Z" />`;

@customElement("ir-hold-toggle")
export class IrHoldToggle extends LitElement {
    @property({ attribute: false }) public hass?: any;
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public row!: CaptureReceiverRow;
    @property({ type: Boolean, reflect: true }) public disabled = false;

    /** Open only when a click has to ask which receiver. */
    @state() private _chooser: { top: number; left: number; ids: string[] } | null = null;
    @state() private _busy = false;
    @state() private _error = "";

    disconnectedCallback(): void {
        super.disconnectedCallback();
        this._unlisten();
    }

    private _stop = (e: Event) => e.stopPropagation();

    private _name(entityId: string): string {
        if (this.hass?.states?.[entityId]) return entityFullName(this.hass, entityId);
        return this.row.hold_choices?.find((c) => c.entity_id === entityId)?.name ?? entityId;
    }

    private _outside = (e: Event) => {
        if (!e.composedPath().includes(this)) this._closeChooser();
    };
    private _away = () => this._closeChooser();

    private _listen(): void {
        document.addEventListener("click", this._outside, true);
        window.addEventListener("scroll", this._away, true);
        window.addEventListener("resize", this._away);
    }

    private _unlisten(): void {
        document.removeEventListener("click", this._outside, true);
        window.removeEventListener("scroll", this._away, true);
        window.removeEventListener("resize", this._away);
    }

    private _closeChooser(): void {
        this._chooser = null;
        this._unlisten();
    }

    private _openChooser(ids: string[]): void {
        const target = this.renderRoot.querySelector<HTMLElement>(".glyph");
        const box = (target ?? this).getBoundingClientRect();
        const left = Math.max(8, Math.min(box.left, window.innerWidth - 348));
        this._chooser = { top: box.bottom + 4, left, ids };
        this._listen();
    }

    /** The chooser goes to the browser's top layer: the Sniffer pill is
     *  its own stacking context (isolation, overflow hidden), so a fixed
     *  menu inside it painted under the rows that follow (owner bench).
     *  As ir-pill-picker.ts. A browser without popovers keeps it fixed. */
    protected updated(): void {
        const menu = this.renderRoot.querySelector<HTMLElement & { showPopover?: () => void }>(".menu");
        if (menu && typeof menu.showPopover === "function" && !menu.matches(":popover-open")) {
            menu.showPopover();
        }
    }

    private _click(): void {
        if (this._chooser) {
            this._closeChooser();
            return;
        }
        if (this.disabled || this._busy) return;
        this._error = "";
        const action = holdClick(holdToggle(this.row));
        if ("none" in action) return;
        if ("docs" in action) {
            window.open(action.docs, "_blank", "noopener");
            return;
        }
        if ("choose" in action) {
            this._openChooser(action.choose);
            return;
        }
        void this._save(action.set, action.declined);
    }

    private async _save(main: string | null, declined: string | null): Promise<void> {
        this._closeChooser();
        if (this._busy) return;
        this._busy = true;
        this._error = "";
        try {
            await this.api.setHoldFor(this.row.receiver_entity_id, main, declined);
            this.dispatchEvent(
                new CustomEvent("hold-ear-changed", {
                    detail: { receiver_entity_id: this.row.receiver_entity_id, hold_for: main },
                    bubbles: true,
                    composed: true,
                }),
            );
        } catch {
            this._error = t("hold.save_failed");
        } finally {
            this._busy = false;
        }
    }

    render() {
        if (!this.row || !hasHoldToggle(this.row)) return nothing;
        const s = holdToggle(this.row);
        const title = this._error || t(holdTitleKey(s), { main: s.main ? this._name(s.main) : "" });
        return html`
            <span class="wrap" @click=${this._stop} @keydown=${(e: KeyboardEvent) => {
                e.stopPropagation();
                if (e.key === "Escape") this._closeChooser();
            }}>
                <button
                    class="glyph ${s.on ? "on" : "off"}"
                    title=${title}
                    aria-label=${title}
                    aria-pressed=${s.hint ? nothing : s.on ? "true" : "false"}
                    aria-disabled=${s.taken ? "true" : "false"}
                    ?disabled=${this.disabled || this._busy}
                    @click=${this._click}
                >
                    <svg viewBox="0 0 24 24" aria-hidden="true">${STOPWATCH}</svg>
                </button>
                ${this._chooser ? this._renderChooser(this._chooser.ids) : nothing}
            </span>
        `;
    }

    private _renderChooser(ids: string[]) {
        return html`
            <div
                class="menu"
                role="menu"
                popover="manual"
                style="top:${this._chooser!.top}px;left:${this._chooser!.left}px"
            >
                <div class="head">${t("hold.choose_title")}</div>
                ${ids.map(
                    (id) => html`<button class="item" role="menuitem" @click=${() => void this._save(id, null)}>
                        <span class="txt">
                            <span class="iname">${t("hold.times_for", { name: this._name(id) })}</span>
                            <span class="iid">${id}</span>
                        </span>
                    </button>`,
                )}
            </div>
        `;
    }

    static styles = css`
        :host {
            display: inline-flex;
            --hold-on: var(--primary-color);
        }
        .wrap {
            display: inline-flex;
            align-items: center;
        }
        .glyph {
            position: relative;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 18px;
            height: 18px;
            padding: 0;
            border: none;
            border-radius: 50%;
            background: none;
            cursor: pointer;
        }
        .glyph svg {
            width: 14px;
            height: 14px;
            fill: currentColor;
        }
        /* On: lit. */
        .glyph.on {
            color: var(--hold-on);
        }
        /* Off: grey. Two looks only, blue and grey (owner). */
        .glyph.off {
            color: var(--secondary-text-color);
        }
        .glyph.off svg {
            opacity: 0.55;
        }
        .glyph:hover,
        .glyph:focus-visible {
            outline: none;
            background: color-mix(in srgb, currentColor 12%, transparent);
        }
        .glyph:hover svg,
        .glyph:focus-visible svg {
            opacity: 1;
        }
        /* Its partner is on: it looks off, and is not a button to press. */
        .glyph[aria-disabled="true"] {
            cursor: default;
        }
        .glyph:disabled {
            cursor: default;
            opacity: 0.35;
        }
        .menu {
            position: fixed;
            z-index: 20;
            /* The popover's own defaults (centred, inset 0) undone: it
               sits where the glyph put it. */
            inset: auto;
            margin: 0;
            color: var(--primary-text-color);
            overflow: visible;
            min-width: 250px;
            max-width: min(340px, calc(100vw - 24px));
            background: var(--card-background-color);
            border: 1px solid var(--divider-color);
            border-radius: 8px;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
            padding: 6px 0;
            font-size: 0.85rem;
        }
        .head {
            padding: 8px 14px 6px;
            font-weight: 600;
            font-size: 0.85rem;
        }
        .item {
            display: flex;
            align-items: center;
            width: 100%;
            padding: 7px 14px;
            border: none;
            background: none;
            font: inherit;
            text-align: left;
            color: var(--primary-text-color);
            cursor: pointer;
        }
        .item:hover,
        .item:focus-visible {
            outline: none;
            background: var(--secondary-background-color);
        }
        .txt {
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
        .iid {
            font-size: 0.7rem;
            color: var(--secondary-text-color);
            margin-top: 1px;
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-hold-toggle": IrHoldToggle;
    }
}
