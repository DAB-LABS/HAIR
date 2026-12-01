/**
 * Reusable multi-receiver picker: a label and a row of toggle chips.
 *
 * Converted in place to the ir-emitter-picker.ts toggle-chip pattern
 * (add-popups-signpost-2-coding-plan.md section 2, ruled 2026-08-13
 * then reversed to in-place-everywhere in section 10 -- "We are going
 * to replace the receiver picker in all the places, including its
 * current place... replace the existing one in place and then use it
 * everywhere"). Every consumer inherits the new rendering automatically
 * since the public contract (`.api`, `.value`, `disabled`, the
 * `receivers-changed` event with `detail: { value: string[] }`) is
 * unchanged -- as of this conversion that's exactly one consumer,
 * ir-trigger-dialog.ts (Track 0's 2026-08-13 consumer sweep), plus the
 * new Add Trigger Remote dialog's footer landing in Track 3.
 *
 * Replaces the old ADD-via-dropdown / REMOVE-via-chip-x model (selected
 * receivers shown as chips, unselected ones in a <select>) with the
 * emitter picker's own: every known receiver always renders as a
 * toggle chip, default OFF/grey, click to turn ON/green. No dropdown,
 * no add/remove-x, no "Default all receivers" copy -- the empty,
 * all-grey state IS the explanation, same as an emitter picker with
 * nothing lit needs no caption.
 *
 * Selection on the pill, health on the dot (ember, 2026-10-19), the
 * same model as ir-emitter-picker.ts: a receiver's health is read live
 * from `hass.states` (entity-health.ts), so a receiver that drops off
 * shows a hollow ember ring, and the ember alarm when it is selected,
 * and turns green again without a reload. That needs `.hass`, which
 * every consumer now passes; without it the chips keep the plain dot
 * rather than calling every receiver offline.
 *
 * Stored semantics are unchanged: zero chips selected still serializes
 * as empty/unscoped ("any receiver"), so a remote created with nothing
 * clicked on keeps hearing new receivers added later, same as before.
 * Unlike the emitter picker there is still NO auto-select -- leaving
 * the field empty is the meaningful default, not a first-render
 * convenience fill.
 *
 * Usage:
 *   <ir-receiver-picker
 *       .api=${this.api}
 *       .hass=${this.hass}
 *       .value=${["infrared.garage_receiver"]}
 *       @receivers-changed=${(e) => this._ids = e.detail.value}
 *   ></ir-receiver-picker>
 *
 * Fires `receivers-changed` with detail: { value: string[] }
 */
import { LitElement, html, css } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t } from "./localize.js";
import type { HairApi } from "./api.js";
import type { Medium, ReceiverInfo } from "./types.js";
import { receiverMedium, receiversOf } from "./receiver-medium.js";
import {
    healthChipClass,
    healthDotClass,
    healthPhrase,
    isEntityOnline,
} from "./entity-health.js";
import {
    goneChipStyles,
    healthDotStyles,
    ONLINE_VAR,
    pickerChipStyles,
} from "./ir-header-chip-styles.js";
import { goneName } from "./receiver-scope.js";

@customElement("ir-receiver-picker")
export class IrReceiverPicker extends LitElement {
    /** HAIR API client. Required -- the receiver list comes from it. */
    @property({ attribute: false }) public api?: HairApi;

    /** Home Assistant, for each receiver's health. Live: a new hass
     *  object re-renders the chips. */
    @property({ attribute: false }) public hass?: any;

    /** Currently selected receiver entity IDs. */
    @property({ attribute: false }) public value: string[] = [];

    /** Disable all interactions. */
    @property({ type: Boolean }) public disabled = false;

    /** Ids in `value` that Home Assistant no longer has (receiver
     *  scope). Each is drawn as a gone chip after the listed receivers,
     *  and its x takes it out of `value`. */
    @property({ attribute: false }) public gone: string[] = [];

    /** List only this medium's receivers (a trigger's own medium, N18);
     *  null lists every receiver. Each chip names its medium either
     *  way, because an Athom's two receivers share one device name. */
    @property({ attribute: false }) public medium: Medium | null = null;

    @state() private _receivers: ReceiverInfo[] = [];
    private _receiversLoaded = false;

    updated(changed: Map<string, unknown>): void {
        super.updated(changed);
        if (changed.has("api") && this.api && !this._receiversLoaded) {
            this._receiversLoaded = true;
            void this._loadReceivers();
        }
    }

    private async _loadReceivers(): Promise<void> {
        if (!this.api) return;
        try {
            this._receivers = await this.api.listReceivers();
        } catch {
            // Pre-2026.6 HA versions don't expose receivers; treat as empty.
            this._receivers = [];
        }
    }

    /** One control where there were two (mirrors ir-emitter-picker.ts's
     *  own note): a chip's on state IS the selection, there is no
     *  separate add-then-remove gesture anymore. */
    private _toggle(entityId: string): void {
        if (this.disabled) return;
        this._fireChange(
            this.value.includes(entityId)
                ? this.value.filter((id) => id !== entityId)
                : [...this.value, entityId],
        );
    }

    private _fireChange(newValue: string[]): void {
        this.value = newValue;
        this.dispatchEvent(
            new CustomEvent("receivers-changed", {
                detail: { value: newValue },
                bubbles: true,
                composed: true,
            }),
        );
    }

    render() {
        return html`
            <label>${t("picker.receivers_label")}</label>
            <div class="chips">
                ${this._listed().length === 0 && this._goneSelected().length === 0
                    ? html`<span class="no-receivers"
                          >${t("picker.no_receivers")}</span
                      >`
                    : this._listed().map((r) => this._renderChip(r))}
                ${this._goneSelected().map((id) => this._renderGoneChip(id))}
            </div>
        `;
    }

    /** The gone ids still selected, in `value`'s order. */
    private _goneSelected(): string[] {
        const gone = new Set(this.gone);
        return this.value.filter((id) => gone.has(id));
    }

    private _renderGoneChip(id: string) {
        const words = t("hdrchips.gone_title", { name: id });
        const remove = t("picker.remove_receiver");
        return html`
            <span class="pchip rx gone" role="group" aria-label=${words} title=${words}>
                <span class="gone-mark" aria-hidden="true"></span>
                <span class="rx-name gone-name">${goneName(id)}</span>
                <span class="gone-word">${t("hdrchips.gone")}</span>
                <button
                    class="gone-x"
                    ?disabled=${this.disabled}
                    title=${remove}
                    aria-label="${remove}: ${id}"
                    @click=${() => this._toggle(id)}
                >×</button>
            </span>
        `;
    }

    /** The receivers this picker offers. */
    private _listed(): ReceiverInfo[] {
        return receiversOf(this._receivers, this.medium);
    }

    private _renderChip(r: ReceiverInfo) {
        const on = this.value.includes(r.entity_id);
        const medium = t(receiverMedium(r) === "rf" ? "proto.rf" : "proto.ir");
        // No hass, no health: a plain dot, never a false "offline".
        const health = this.hass !== undefined;
        const online = health && isEntityOnline(this.hass.states, r.entity_id);
        const cls = health ? healthChipClass(on, online) : on ? "on" : "";
        const word = health
            ? healthPhrase(online, on, t)
            : t(on ? "common.selected" : "common.not_selected");
        return html`
            <button
                class="pchip rx ${cls}"
                role="switch"
                aria-checked=${on ? "true" : "false"}
                aria-label="${r.name} ${medium}, ${word}"
                ?disabled=${this.disabled}
                title="${r.name} ${medium}, ${word} · ${r.entity_id}"
                @click=${() => this._toggle(r.entity_id)}
            >
                <span class="dot ${health ? healthDotClass(online) : ""}"></span>
                <span class="rx-name">${r.name}</span>
                <span class="rx-medium">${medium}</span>
            </button>
        `;
    }

    static styles = [pickerChipStyles, css`
        :host {
            /* The offline ring, one pixel wider than this picker's
               7px dot (healthDotStyles). */
            --hair-ring: 8px;
            display: var(--picker-host-display, block);
            align-items: var(--picker-host-align, flex-start);
            gap: var(--picker-host-gap, 0);
        }
        label {
            display: var(--picker-label-display, block);
            font-size: 0.7rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: var(--secondary-text-color);
            margin-bottom: var(--picker-label-margin-bottom, 5px);
            flex-shrink: 0;
        }
        .chips {
            display: flex;
            flex-wrap: wrap;
            gap: 7px;
            padding-top: 2px;
            flex: 1 1 auto;
            min-width: 0;
        }
        /* The chip itself is the shared picker chip (pickerChipStyles),
           as in the emitter picker. */
        .rx-medium {
            font-size: 10px;
            font-weight: 600;
            letter-spacing: 0.04em;
            opacity: 0.75;
            flex: none;
        }
        .rx-name {
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 200px;
        }
        /* Without hass (no health to show) a selected chip keeps the
           plain lit dot it always had, from the shared token. */
        .pchip.on .dot:not(.online):not(.offline) {
            background: ${ONLINE_VAR};
        }
        .no-receivers {
            font-size: 0.85rem;
            color: var(--secondary-text-color);
            font-style: italic;
        }
    `, healthDotStyles, goneChipStyles];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-receiver-picker": IrReceiverPicker;
    }
}
