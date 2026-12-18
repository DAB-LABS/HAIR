/**
 * A rolling remote's sync line, on its Sniffer card (the word users
 * see is "sync").
 *
 * At rest: the clock and the state on the left ("Not synced yet.", or
 * "Synced today" / "Synced for N days" with the date in its tooltip,
 * plus any amber note the card passes); on the right, icons only, sized
 * like the row icons: a clock with a plus (Sync this remote / Sync
 * again) and, once synced, a clock with an x (Unsync). Hovering an icon
 * swaps the left text for what it does: "Sync again" in blue, "Unsync"
 * in ember. Unsync confirms in place (KEEP / UNSYNC), then fires
 * `unsync-confirmed`; the card does the forgetting.
 *
 * Syncing, the line itself changes; nothing pops up:
 * - the clock pulses, "Press any button on the remote.", and one empty
 *   dot per press the Learn wants (one when HAIR already heard a fresh
 *   press from this remote, else two); each press heard fills one;
 *   Cancel sits on the right;
 * - synced: the clock and "Synced" go green for two seconds, and
 *   `learn-paired` fires with the status so the card can refresh;
 * - timed out: "No press heard", with the plus again.
 *
 * The start is a Learn on the server for that one remote
 * (hair/rolling/learn/start with its family and address). It asks where
 * the Learn stands once a second (hair/rolling/learn/status). Leaving
 * (the card closing) cancels a Learn still running. Receive only:
 * nothing here sends.
 */
import { LitElement, html, css, nothing } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t, tp } from "./localize.js";
import { EMBER_VAR } from "./ir-header-chip-styles.js";
import { ICON_FORGET_PAIRING, ICON_PAIR_AGAIN, ICON_PAIRED } from "./ir-icons.js";
import { pairedAge, syncDots } from "./rolling-channel.js";
import type { HairApi, RollingLearnStatus } from "./api.js";

const POLL_MS = 1000;
/** How long the line stays green after syncing. */
const PAIRED_SHOW_MS = 2000;
const ICON_CANCEL =
    "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z";

/** The status line's locale key while syncing. Pure, for the node tests. */
export function learnLine(status: RollingLearnStatus | null): { key: string } {
    if (!status) return { key: "pair.press_any" };
    switch (status.state) {
        case "waiting":
        case "one_press":
            return { key: "pair.press_any" };
        case "paired":
            return { key: "pair.paired_glyph" };
        default:
            return { key: "pair.no_press" };
    }
}

function fmtDate(iso: string | null | undefined): string {
    if (!iso) return "";
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleString();
}

@customElement("ir-rolling-learn")
export class IrRollingLearn extends LitElement {
    @property({ attribute: false }) public api?: HairApi;
    /** The remote to sync: its family and address (the card's). */
    @property({ attribute: false }) public family: string | null = null;
    @property({ attribute: false }) public remote: string | null = null;
    /** The name to give it; unset uses its card's. */
    @property({ attribute: false }) public name = "";
    /** Synced already: the age shows, and Unsync is offered. */
    @property({ attribute: false }) public synced = false;
    /** When it was synced (ISO), for the age and its tooltip. */
    @property({ attribute: false }) public learnedAt: string | null = null;
    /** Amber notes for the left side (refused codes, out of step). */
    @property({ attribute: false }) public notes: string[] = [];
    /** The plus's tooltip; "Sync again" or "Sync this remote" by default. */
    @property({ attribute: false }) public startLabel = "";
    /** Start as soon as it is shown (the Settings dialog, whose own
     *  button already said Sync again). */
    @property({ type: Boolean }) public autostart = false;

    @state() private _status: RollingLearnStatus | null = null;
    @state() private _error: string | null = null;
    @state() private _hover: "again" | "unsync" | null = null;
    @state() private _confirm = false;
    private _wants = 2;
    private _sessionId: string | null = null;
    private _timer: number | null = null;
    private _settle: number | null = null;

    firstUpdated(): void {
        if (this.autostart) void this._start();
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        this._stop(true);
        if (this._settle !== null) window.clearTimeout(this._settle);
    }

    private get _running(): boolean {
        const state = this._status?.state;
        return this._sessionId !== null && (state === "waiting" || state === "one_press");
    }

    private _againLabel(): string {
        return this.startLabel || (this.synced ? t("pair.pair_again") : t("pair.pair_this"));
    }

    private async _start(e?: Event): Promise<void> {
        e?.stopPropagation();
        if (!this.api) return;
        this._stop(true);
        this._error = null;
        this._hover = null;
        this._confirm = false;
        try {
            const started = await this.api.rollingLearnStart({
                name: this.name.trim() || undefined,
                family: this.family ?? undefined,
                remote: this.remote ?? undefined,
            });
            this._sessionId = started.session_id;
            this._wants = started.wants === 1 ? 1 : 2;
            this._status = {
                session_id: started.session_id,
                state: "waiting",
                pairing: null,
                fixed_code_heard: false,
                other_remote_heard: false,
                remaining_s: started.timeout_s,
                card_id: null,
                receiver: null,
                wants: this._wants,
                heard: 0,
            };
            this._timer = window.setInterval(() => void this._poll(), POLL_MS);
        } catch (err) {
            this._error = (err as Error).message;
        }
    }

    private _cancel(e: Event): void {
        e.stopPropagation();
        this._stop(true);
        this._status = null;
    }

    private async _poll(): Promise<void> {
        if (!this.api || !this._sessionId) return;
        try {
            const status = await this.api.rollingLearnStatus(this._sessionId);
            this._status = status;
            if (status.state === "paired") {
                this._stop(false);
                this.dispatchEvent(
                    new CustomEvent("learn-paired", {
                        detail: status,
                        bubbles: true,
                        composed: true,
                    }),
                );
                // Green for a moment, then the line settles to the card's.
                this._settle = window.setTimeout(() => {
                    this._settle = null;
                    this._status = null;
                    this._sessionId = null;
                }, PAIRED_SHOW_MS);
            } else if (status.state === "timed_out") {
                this._stop(false);
            }
        } catch (err) {
            this._error = (err as Error).message;
            this._stop(false);
        }
    }

    /** Stop asking; with `cancel`, also end a Learn still running. */
    private _stop(cancel: boolean): void {
        if (this._timer !== null) {
            window.clearInterval(this._timer);
            this._timer = null;
        }
        if (cancel && this._sessionId && this.api && this._running) {
            void this.api.rollingLearnCancel(this._sessionId).catch(() => undefined);
        }
        if (cancel) this._sessionId = null;
    }

    private _unsync(e: Event): void {
        e.stopPropagation();
        this._confirm = false;
        this._hover = null;
        this.dispatchEvent(
            new CustomEvent("unsync-confirmed", { bubbles: true, composed: true }),
        );
    }

    private _notes(status: RollingLearnStatus | null, done: boolean) {
        const notes = [
            ...(status?.other_remote_heard ? [t("pair.other_remote")] : []),
            ...(status?.fixed_code_heard && !done ? [t("pair.fixed_code")] : []),
            ...(this._error ? [this._error] : []),
        ];
        return notes.map((note) => html`<span class="note">${note}</span>`);
    }

    private _icon(path: string, label: string, cls: string, onClick: (e: Event) => void, hover?: "again" | "unsync") {
        return html`<button
            class="icon-btn ${cls}"
            title=${label}
            aria-label=${label}
            @click=${onClick}
            @mouseenter=${hover === "again"
                ? () => (this._hover = "again")
                : hover === "unsync"
                  ? () => (this._hover = "unsync")
                  : undefined}
            @mouseleave=${() => (this._hover = null)}
            @focus=${hover ? () => (this._hover = hover) : undefined}
            @blur=${() => (this._hover = null)}
        >
            <ha-svg-icon .path=${path}></ha-svg-icon>
        </button>`;
    }

    private _renderSyncing(status: RollingLearnStatus | null) {
        const dots = syncDots(status ?? { wants: this._wants, heard: 0 });
        return html`<div class="line" @click=${(e: Event) => e.stopPropagation()}>
            <span class="lead">
                <span class="clock pulse"><ha-svg-icon .path=${ICON_PAIRED}></ha-svg-icon></span>
                <span class="words" role="status" aria-live="polite">${t("pair.press_any")}</span>
                <span class="dots" aria-hidden="true"
                    >${Array.from(
                        { length: dots.wants },
                        (_, i) => html`<i class=${i < dots.filled ? "on" : ""}></i>`,
                    )}</span
                >
                ${this._notes(status, false)}
            </span>
            <span class="end"
                >${this._icon(ICON_CANCEL, t("common.cancel"), "cancel", (e) => this._cancel(e))}</span
            >
        </div>`;
    }

    private _renderConfirm() {
        return html`<div class="line confirm" @click=${(e: Event) => e.stopPropagation()}>
            <span class="lead">
                <span class="clock unsync"><ha-svg-icon .path=${ICON_FORGET_PAIRING}></ha-svg-icon></span>
                <span class="words" role="alert">${t("pair.unsync_confirm")}</span>
            </span>
            <span class="end">
                <button class="text-btn keep" @click=${(e: Event) => {
                    e.stopPropagation();
                    this._confirm = false;
                }}>${t("pair.keep")}</button>
                <button class="text-btn unsync" @click=${this._unsync}>${t("pair.forget")}</button>
            </span>
        </div>`;
    }

    private _restText() {
        if (this._hover === "again") {
            return html`<span class="words again">${this._againLabel()}</span>`;
        }
        if (this._hover === "unsync") {
            return html`<span class="words unsync">${t("pair.forget")}</span>`;
        }
        if (!this.synced) {
            return html`<span class="words">${t("pair.hint")}</span>`;
        }
        const age = pairedAge(this.learnedAt);
        return html`<span class="words" title=${t("pair.since", { date: fmtDate(this.learnedAt) })}
            >${"count" in age ? tp(age.key, age.count) : t(age.key)}</span
        >`;
    }

    render() {
        const status = this._status;
        if (this._running) return this._renderSyncing(status);
        if (status?.state === "paired") {
            return html`<div class="line" @click=${(e: Event) => e.stopPropagation()}>
                <span class="lead">
                    <span class="clock done"><ha-svg-icon .path=${ICON_PAIRED}></ha-svg-icon></span>
                    <span class="words done" role="status" aria-live="polite"
                        >${t(learnLine(status).key)}</span
                    >
                    ${this._notes(status, true)}
                </span>
            </div>`;
        }
        if (this._confirm) return this._renderConfirm();
        const timedOut = status?.state === "timed_out";
        return html`<div class="line" @click=${(e: Event) => e.stopPropagation()}>
            <span class="lead">
                <span class="clock ${this.synced && !timedOut ? "synced" : "quiet"}"
                    ><ha-svg-icon .path=${ICON_PAIRED}></ha-svg-icon
                ></span>
                ${timedOut && !this._hover
                    ? html`<span class="words" role="status" aria-live="polite"
                          >${t(learnLine(status).key)}</span
                      >`
                    : this._restText()}
                ${this._hover ? nothing : this.notes.map((note) => html`<span class="note">${note}</span>`)}
                ${this._notes(status, false)}
            </span>
            <span class="end">
                ${this._icon(ICON_PAIR_AGAIN, this._againLabel(), "again", (e) => void this._start(e), "again")}
                ${this.synced
                    ? this._icon(
                          ICON_FORGET_PAIRING,
                          t("pair.forget"),
                          "unsync",
                          (e) => {
                              e.stopPropagation();
                              this._hover = null;
                              this._confirm = true;
                          },
                          "unsync",
                      )
                    : nothing}
            </span>
        </div>`;
    }

    static styles = css`
        :host {
            display: block;
        }
        .line {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px 12px;
            font-size: 0.9rem;
            min-height: 30px;
        }
        .lead {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 4px 10px;
            min-width: 0;
        }
        /* The confirm's sentence wraps beside its clock, never under it. */
        .line.confirm .lead {
            flex-wrap: nowrap;
        }
        .line.confirm .words {
            flex: 1 1 auto;
            min-width: 0;
        }
        .end {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            flex: 0 0 auto;
        }
        .clock {
            position: relative;
            display: inline-flex;
            align-items: center;
            color: var(--secondary-text-color);
            flex: 0 0 auto;
        }
        .clock ha-svg-icon {
            --mdc-icon-size: 20px;
            width: 20px;
            height: 20px;
        }
        .clock.synced,
        .clock.pulse {
            color: var(--primary-color);
        }
        .clock.done,
        .words.done {
            color: var(--success-color, #43a047);
        }
        .words.done {
            font-weight: 500;
        }
        .clock.unsync,
        .words.unsync {
            color: ${EMBER_VAR};
        }
        .words.again {
            color: var(--primary-color);
        }
        /* A slow ring, not a spinner. */
        .clock.pulse::after {
            content: "";
            position: absolute;
            inset: -3px;
            border-radius: 50%;
            border: 2px solid var(--primary-color);
            animation: ring 1.8s ease-out infinite;
        }
        @keyframes ring {
            from {
                transform: scale(1);
                opacity: 0.6;
            }
            to {
                transform: scale(1.6);
                opacity: 0;
            }
        }
        .dots {
            display: inline-flex;
            gap: 5px;
        }
        .dots i {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            border: 1.5px solid var(--primary-color);
            box-sizing: border-box;
            transition: background 200ms ease, box-shadow 200ms ease;
        }
        .dots i.on {
            background: var(--primary-color);
            box-shadow: 0 0 6px var(--primary-color);
        }
        .note {
            font-size: 0.8rem;
            color: var(--warning-color, #ffa600);
        }
        /* Sized and coloured like the row's edit and delete icons. */
        .icon-btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            background: none;
            border: none;
            padding: 3px;
            border-radius: 4px;
            cursor: pointer;
            color: var(--disabled-text-color, #999);
            transition: background 150ms ease, color 150ms ease;
        }
        .icon-btn ha-svg-icon {
            --mdc-icon-size: 18px;
        }
        .icon-btn.again:hover,
        .icon-btn.again:focus-visible,
        .icon-btn.cancel:hover {
            background: rgba(100, 181, 246, 0.2);
            color: #64b5f6;
        }
        .icon-btn.unsync:hover,
        .icon-btn.unsync:focus-visible {
            background: color-mix(in srgb, ${EMBER_VAR} 20%, transparent);
            color: ${EMBER_VAR};
        }
        /* KEEP and UNSYNC, in the action buttons' grammar. */
        .text-btn {
            font-size: 0.75rem;
            font-weight: 500;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            padding: 4px 12px;
            border-radius: 4px;
            background: none;
            cursor: pointer;
            font-family: inherit;
        }
        .text-btn.keep {
            color: var(--primary-color);
            border: 1px solid var(--divider-color);
        }
        .text-btn.unsync {
            color: ${EMBER_VAR};
            border: 1px solid ${EMBER_VAR};
        }
        @media (prefers-reduced-motion: reduce) {
            .clock.pulse::after {
                animation: none;
                opacity: 0;
            }
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-rolling-learn": IrRollingLearn;
    }
}
