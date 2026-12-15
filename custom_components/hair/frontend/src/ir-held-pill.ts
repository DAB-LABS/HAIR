/**
 * The Held mark: a small stopwatch and the seconds, with no unit, no
 * outline and no fill, so it falls away at the end of the row (owner).
 * Its hover says "Held 9.1 s". Shown only when a button's latest press
 * was held (press-history.ts); a regular press shows nothing. The same
 * mark wherever a hold can be shown: a heard row in the Mirror, its
 * history popover, and a Sniffer row that has a button.
 *
 * ``entityId`` is the trigger's Button entity; the mark reads its state
 * from ``hass``, so it changes the moment a press ends. ``seconds``
 * draws a given length instead (the history popover's lines).
 */
import { LitElement, html, css, nothing, svg } from "lit";
import { customElement, property } from "./decorators.js";
import { t } from "./localize.js";
import { formatSeconds, heldSeconds } from "./press-history.js";

// A stopwatch: mdi:timer-outline, @mdi/js 7.4.47 (card-icons.ts).
export const STOPWATCH_PATH =
    "M12,20A7,7 0 0,1 5,13A7,7 0 0,1 12,6A7,7 0 0,1 19,13A7,7 0 0,1 12,20M19.03,7.39L20.45,5.97C20,5.46 19.55,5 19.04,4.56L17.62,6C16.07,4.74 14.12,4 12,4A9,9 0 0,0 3,13A9,9 0 0,0 12,22C17,22 21,17.97 21,13C21,10.88 20.26,8.93 19.03,7.39M11,14H13V8H11M15,1H9V3H15V1Z";

@customElement("ir-held-pill")
export class IrHeldPill extends LitElement {
    @property({ attribute: false }) public hass?: any;
    @property({ attribute: false }) public entityId: string | null = null;
    @property({ attribute: false }) public seconds: number | null = null;

    private _seconds(): number | null {
        if (this.seconds !== null && this.seconds !== undefined) return this.seconds;
        if (!this.entityId) return null;
        return heldSeconds(this.hass?.states?.[this.entityId]);
    }

    render() {
        const seconds = this._seconds();
        if (seconds === null) return nothing;
        const shown = formatSeconds(seconds);
        const label = t("held.title", { seconds: shown });
        return html`<span class="held" title=${label} aria-label=${label}
            ><svg viewBox="0 0 24 24" aria-hidden="true">${svg`<path d=${STOPWATCH_PATH} />`}</svg
            >${shown}</span
        >`;
    }

    static styles = css`
        :host {
            display: inline-flex;
            vertical-align: middle;
        }
        .held {
            display: inline-flex;
            align-items: center;
            gap: 2px;
            color: var(--secondary-text-color);
            font-size: 11px;
            line-height: 14px;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }
        .held svg {
            width: 11px;
            height: 11px;
            fill: currentColor;
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-held-pill": IrHeldPill;
    }
}
