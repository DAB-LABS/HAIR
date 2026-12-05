/**
 * The Power group's source rows: a state source and what is read from
 * it.
 *
 * One element for every settings dialog that has a Power group, a
 * Device's and a typed Remote's, so the two can never drift apart:
 * the Power state picker with its reading beside it, the two
 * thresholds for a watts source, and the Power settle time. The dialog
 * around it owns the group heading, the Save and the group's other rows
 * (a matrix Device's Power button rows go above it). Its rows are the
 * dialog's (settings-section-styles.ts).
 *
 * The picker is the dialogs' one sensor picker (ir-sensor-picker.ts),
 * here with two groups: the "sensor" entities that look like power
 * sensors (device_class "power", or a W/kW unit), then the on/off
 * entities a state can be read from (state-source.ts).
 *
 * The dialog reads the result through ``validationError`` and
 * ``patch()``, and hears every edit as a ``power-source-change`` event,
 * so its Save keeps up. A validation problem shows under the row it is
 * about.
 */
import { LitElement, html, css, type TemplateResult } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t } from "./localize.js";
import { settingsSectionStyles } from "./settings-section-styles.js";
import "./ir-sensor-picker.js";
import type { SensorPickerGroup } from "./ir-sensor-picker.js";
import {
    isOnOffEntity,
    settleCapFor,
    settleDefaultFor,
    settleOnPick,
    stateSourceCandidates,
    stateSourcePatch,
} from "./state-source.js";

/** The four stored fields a Device and a typed Remote share. */
export interface PowerSource {
    power_sensor_entity_id: string | null;
    power_off_below_w: number | null;
    power_on_above_w: number | null;
    power_settle_s: number | null;
}

const DEFAULT_OFF_BELOW_W = 5;
const DEFAULT_ON_ABOVE_W = 10;

/** A live reading, for the Power source and the room sensors alike. */
export interface ReadoutState {
    state?: string;
    attributes?: { unit_of_measurement?: string };
}

@customElement("ir-power-source-section")
export class IrPowerSourceSection extends LitElement {
    @property({ attribute: false }) public hass: any;
    /** What is stored now; the fields start from it. */
    @property({ attribute: false }) public source: PowerSource | null = null;
    @property({ type: Boolean }) public busy = false;
    /** A typed Remote's rows: its window opens on a heard Power press
     * rather than a send, and the words say so. */
    @property({ type: Boolean }) public forRemote = false;

    /** "" = no source, otherwise a power sensor or an on/off entity id
     *  from the picker. */
    @state() private _sensorChoice = "";
    @state() private _offBelow = "";
    @state() private _onAbove = "";
    @state() private _settle = "";
    private _loaded = false;

    willUpdate(): void {
        if (this._loaded || this.source === null) return;
        this._loaded = true;
        const source = this.source;
        this._sensorChoice = source.power_sensor_entity_id ?? "";
        this._offBelow =
            source.power_off_below_w?.toString() ?? String(DEFAULT_OFF_BELOW_W);
        this._onAbove =
            source.power_on_above_w?.toString() ?? String(DEFAULT_ON_ABOVE_W);
        // ?? and not ||: a stored 0 is the opt-out and must show as 0.
        this._settle =
            source.power_settle_s?.toString() ??
            String(settleDefaultFor(source.power_sensor_entity_id));
    }

    updated(changed: Map<string, unknown>): void {
        const fields = ["_sensorChoice", "_offBelow", "_onAbove", "_settle"];
        if (fields.some((name) => changed.has(name))) {
            this.dispatchEvent(new CustomEvent("power-source-change"));
        }
    }

    /** What is wrong with the fields, or null. An on/off entity is read
     * by its state: no thresholds to check. */
    get validationError(): string | null {
        if (!this._sensorChoice) return null;
        if (isOnOffEntity(this._sensorChoice)) return null;
        const off = parseFloat(this._offBelow);
        const on = parseFloat(this._onAbove);
        if (Number.isNaN(off) || Number.isNaN(on)) {
            return t("devsettings.validation_incomplete");
        }
        if (on < off) {
            return t("devsettings.validation_order");
        }
        return null;
    }

    /** The four fields to save, as the update doors take them. */
    patch(): PowerSource {
        const sensorId = this._sensorChoice || null;
        return stateSourcePatch(
            sensorId,
            this._offBelow,
            this._onAbove,
            sensorId ? this._settleForSave() : null,
        );
    }

    /** A row of the picker was chosen ("" is None). */
    private _pickSource(entityId: string): void {
        if (this.busy || entityId === this._sensorChoice) return;
        const previous = this._sensorChoice;
        this._sensorChoice = entityId;
        if (entityId) {
            this._settle = settleOnPick(entityId, this._settle, previous);
        }
    }

    /** The picker's two groups, power sensors then on/off entities. */
    private _sourceGroups(): SensorPickerGroup[] {
        const groups = stateSourceCandidates(
            this.hass?.states ?? {},
            this.hass?.entities ?? {},
            this.source?.power_sensor_entity_id ?? null,
        );
        return [
            { label: t("devsettings.power_group_label"), items: groups.power },
            {
                label: t("devsettings.onoff_group_label"),
                hint: t("devsettings.onoff_group_hint"),
                items: groups.onOff,
            },
        ];
    }

    /** What the settle field saves as. A device still on its source's
     * default that nobody changed stays on the default (null), so it
     * keeps following it; an empty field also means the default.
     * Anything else is clamped into the range the backend accepts for
     * the chosen source. */
    private _settleForSave(): number | null {
        const value = parseFloat(this._settle);
        if (Number.isNaN(value)) return null;
        if (
            this.source?.power_settle_s == null &&
            value === settleDefaultFor(this._sensorChoice)
        ) {
            return null;
        }
        return Math.min(
            settleCapFor(this._sensorChoice),
            Math.max(0, value),
        );
    }

    render() {
        const id = this._sensorChoice;
        const onOff = isOnOffEntity(id);
        const problem = this.validationError;
        const sourceLabel = t("devsettings.power_group_state");
        return html`
            <div class="rowc power-source-row">
                <span class="lab">${sourceLabel}</span>
                <span class="val">
                    <ir-sensor-picker
                        class="power-source"
                        .hass=${this.hass}
                        .groups=${this._sourceGroups()}
                        .value=${id}
                        .label=${sourceLabel}
                        .busy=${this.busy}
                        @value-changed=${(e: CustomEvent<{ value: string }>) =>
                            this._pickSource(e.detail.value)}
                    ></ir-sensor-picker>
                    ${id
                        ? html`<span class="now"
                              >${readoutText(this.hass?.states?.[id], onOff)}</span
                          >`
                        : ""}
                </span>
                ${id
                    ? ""
                    : html`<p class="help">
                          ${t(
                              this.forRemote
                                  ? "devsettings.power_source_none_help_remote"
                                  : "devsettings.power_source_none_help",
                          )}
                      </p>`}
            </div>
            ${id && !onOff
                ? html`
                      <div class="rowc">
                          <label class="lab" for="off-below"
                              >${t("devsettings.off_below_row")}</label
                          >
                          <span class="val">
                              <input
                                  id="off-below"
                                  type="number"
                                  .value=${this._offBelow}
                                  @input=${(e: Event) =>
                                      (this._offBelow = (
                                          e.target as HTMLInputElement
                                      ).value)}
                                  ?disabled=${this.busy}
                              />
                              <span class="now">W</span>
                          </span>
                      </div>
                      <div class="rowc">
                          <label class="lab" for="on-above"
                              >${t("devsettings.on_above_row")}</label
                          >
                          <span class="val">
                              <input
                                  id="on-above"
                                  type="number"
                                  .value=${this._onAbove}
                                  @input=${(e: Event) =>
                                      (this._onAbove = (
                                          e.target as HTMLInputElement
                                      ).value)}
                                  ?disabled=${this.busy}
                              />
                              <span class="now">W</span>
                          </span>
                          ${problem
                              ? html`<p class="help err" role="alert">${problem}</p>`
                              : ""}
                      </div>
                  `
                : ""}
            ${id
                ? html`
                      <div class="rowc">
                          <label class="lab" for="settle"
                              >${t("devsettings.power_settle_label")}</label
                          >
                          <span class="val">
                              <input
                                  id="settle"
                                  type="number"
                                  min="0"
                                  max=${settleCapFor(id)}
                                  step="1"
                                  .value=${this._settle}
                                  @input=${(e: Event) =>
                                      (this._settle = (
                                          e.target as HTMLInputElement
                                      ).value)}
                                  ?disabled=${this.busy}
                              />
                              <span class="now"
                                  >${t("devsettings.power_settle_text")}</span
                              >
                          </span>
                      </div>
                  `
                : ""}
        `;
    }

    static styles = [
        settingsSectionStyles,
        css`
            :host {
                display: block;
                container-type: inline-size;
            }
        `,
    ];
}

/** A live reading as the grey words beside its picker: "742 W" or
 * "21.5 °C" for a number, "now on" for an on/off source, as its state
 * is ("now home"). */
export function readoutText(
    state: ReadoutState | undefined,
    onOff = false,
): string {
    if (!state || state.state === undefined) {
        return t("devsettings.readout_unavailable");
    }
    if (onOff) return t("devsettings.readout_state", { value: state.state });
    const raw = parseFloat(state.state);
    const unit = state.attributes?.unit_of_measurement ?? "";
    const value = Number.isNaN(raw) ? state.state : `${raw}`;
    return unit ? `${value} ${unit}` : value;
}

/** The same reading, for a template. */
export function renderReadout(
    state: ReadoutState | undefined,
    onOff = false,
): TemplateResult {
    return html`<span class="now">${readoutText(state, onOff)}</span>`;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-power-source-section": IrPowerSourceSection;
    }
}
