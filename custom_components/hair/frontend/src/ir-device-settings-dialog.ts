/**
 * Device settings dialog (Device Settings, 0.9.8, coding plan commit
 * 5 of 6). Opens from the settings button (mustache gear, RULED
 * 2026-08-09 -- see ir-icons.ts) in the device detail meta row
 * (ir-device-detail.ts) and holds whatever per-device settings don't
 * belong on the main card: power monitoring, and climate temperature/
 * humidity sensors (climate-sensors-coding-plan.md).
 *
 * `settingsSections(device)` is the single source of truth for which
 * power/climate sections a device gets INSIDE this dialog. It once
 * also gated the settings button's own visibility in
 * ir-device-detail.ts, but coding plan item 0.2 (Track 1 item 6, s10)
 * made the gear universal across every device type -- the button
 * always shows now, and this dialog's convert/Duplicate/Delete rows
 * are unconditional too, so an empty-sections device (a plain media
 * player, say) still opens a real, useful dialog rather than a
 * near-blank one (bench-verified at the Track 3.4 checkpoint).
 * It returns `'power'` for the device types that can plausibly draw
 * current (ac, media_player, fan, light, switch), `'climate'` for any
 * device carrying a loaded matrix (climate-sensors.md), `'cover'` for a
 * screen (its kind of cover, GH #313), and `[]` for everything else
 * (other) -- a matrix AC device gets both power and climate.
 *
 * The sections are one plain list (settings-section-styles.ts holds
 * the rule): a grey heading per group, then one row per setting, its
 * label on the left and its control on the right. Nothing folds, so
 * every setting a device has is on screen, and a validation problem
 * shows under the row it is about. Make a Remote is the last group's
 * row, with its button.
 *
 * STRINGS: commit 5 shipped every user-facing string here as a plain
 * English literal rather than routing through t()/en.json, since
 * touching en.json without the matching nine-locale sync would have
 * broken the parity tests (tests/test_locales.py). Commit 6 wired
 * everything through the "devsettings.*" locale namespace (plus the
 * existing common.close/common.save/common.saving keys for the
 * action bar) and added the nine-language translations alongside it,
 * landing both halves together so the tree stayed green throughout.
 * Climate sensors (commit 3 of climate-sensors-coding-plan.md) added
 * four more devsettings.* keys the same way, ten-language sync
 * included in the same commit rather than queued for later.
 *
 * Bench fix pattern reused from ir-save-new-dialog.ts: one persistent
 * <ha-dialog> for the component's whole life, its direct children
 * never changing identity or count -- HA 2026.7's real showModal()/
 * close() transition throws an uncaught InvalidStateError if the
 * dialog's content is swapped wholesale mid-transition instead of
 * toggled with `?hidden`.
 *
 * THE POWER GROUP'S SOURCE ROWS (the Power source picker and its
 * reading, the thresholds and the Power settle time) are
 * ir-power-source-section.ts, which the Remote settings dialog uses
 * too; this dialog adds the matrix Power button rows and Confirm off
 * above them. The room sensors use the same picker
 * (ir-sensor-picker.ts), offering the sensors whose device_class is
 * "temperature" or "humidity" (state-source.ts sensorsOfClass); a
 * stored sensor the filter no longer matches is still offered, so it
 * is never lost.
 */
import { LitElement, html, css } from "lit";
import { customElement, property, state } from "./decorators.js";
import { t } from "./localize.js";
import { dialogStyles } from "./ir-dialog-styles.js";
import {
    pinIgnoresEchoes,
    pinModeChoices,
    pinModeOf,
    pinModeShown,
    pinShowsIgnoreEchoes,
    type PinMode,
} from "./pin-mode.js";
import type { HairApi } from "./api.js";
import type {
    CoverDeviceClass,
    DeviceTypeId,
    IRDevice,
    SpeedCycleTurnOn,
    TriggerRemoteInfo,
} from "./types.js";
import {
    coverClassForSave,
    coverClassLabelKey,
    coverClassShown,
} from "./cover-class.js";
import { renderCoverClassField } from "./ir-cover-class-field.js";
import {
    AFTER_OFF_GAP_DEFAULT_MS,
    afterOffGapChoices,
    ownOffCommand,
    pickableCommands,
    secondsLabel,
    sentenceParts,
    shownPick,
} from "./after-off-settings.js";
import {
    MAX_SPEED_STEPS,
    MIN_SPEED_STEPS,
    hasSpeedCycle,
    hasSpeedSteps,
    speedStepsForSave,
} from "./speed-cycle-settings.js";
import { settingsSectionStyles } from "./settings-section-styles.js";
import {
    type IrPowerSourceSection,
    renderReadout,
} from "./ir-power-source-section.js";
import "./ir-sensor-picker.js";
import { sensorsOfClass, type SourceStateShape } from "./state-source.js";

export type SettingsSectionId =
    | "power"
    | "climate"
    | "speed_cycle"
    | "speed_steps"
    | "cover";

const POWER_ELIGIBLE_TYPES: ReadonlySet<DeviceTypeId> = new Set([
    "ac",
    "media_player",
    "fan",
    "light",
    "switch",
]);

/** Single source of truth for which sections a device gets. See the
 * file header comment -- this must stay in lockstep between the
 * settings button (ir-device-detail.ts) and this dialog. CLIMATE
 * (climate-sensors.md) is matrix-gated, not device-type-gated: a
 * device's full payload carries `matrix` exactly when it has a loaded
 * climate lattice, so that field alone decides it. SPEED CYCLE (GH
 * Discussion #201) is for a fan with a Speed Cycle command mapped.
 * SPEED STEPS is for a fan stepped by Speed Up and Down alone: only the
 * number of speeds, so one slider step is one press.
 * COVER (GH #313) is for a screen, whatever it has mapped. */
export function settingsSections(
    device: Pick<IRDevice, "device_type" | "matrix"> &
        Partial<Pick<IRDevice, "entity_config">>,
): SettingsSectionId[] {
    const sections: SettingsSectionId[] = [];
    if (POWER_ELIGIBLE_TYPES.has(device.device_type)) {
        sections.push("power");
    }
    if (hasSpeedCycle(device)) {
        sections.push("speed_cycle");
    }
    if (hasSpeedSteps(device)) {
        sections.push("speed_steps");
    }
    if (device.matrix) {
        sections.push("climate");
    }
    if (device.device_type === "screen") {
        sections.push("cover");
    }
    return sections;
}

@customElement("ir-device-settings-dialog")
export class IrDeviceSettingsDialog extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public hass: any;
    @property({ attribute: false }) public device!: IRDevice;
    /** Every Remote, for the pins section (GH #183): the ones whose
     * pinned_device_ids hold this device are listed there. */
    @property({ attribute: false }) public triggerRemotes: TriggerRemoteInfo[] =
        [];

    // Climate room sensors (climate-sensors.md, riding 0.9.8). Same ""
    // = none convention as the power picker above, but independent of
    // it and of each other -- either can be picked, changed, or
    // cleared without touching the other.
    @state() private _temperatureChoice = "";
    @state() private _humidityChoice = "";
    // Fan speed cycle. "" = no number of speeds set.
    @state() private _speedSteps = "";
    @state() private _cycleIncludesOff = false;
    @state() private _cycleTurnOn: SpeedCycleTurnOn = "resume";
    // A screen's kind of cover; shade is the default.
    @state() private _coverClass: CoverDeviceClass = "shade";
    // Toggle power (GH #183): the matrix setting. Per pinning Remote,
    // what the pin does with its presses (GH #294, ``pin-mode.ts``).
    @state() private _powerToggles = false;
    // GH #323: a matrix with its own "on" code sends it before a state
    // from off. Absent in the stored config reads as ticked.
    @state() private _wakeWithOn = true;
    // The after-off command: on, the picked command ("" is the device's
    // own Off) and the wait in milliseconds, one of the dropdown's.
    @state() private _afterOff = false;
    @state() private _afterOffCommand = "";
    @state() private _afterOffGapMs = AFTER_OFF_GAP_DEFAULT_MS;
    @state() private _modes: Record<string, PinMode> = {};
    // Each pin's Ignore echoes box (GH #378), by remote id.
    @state() private _ignoreEchoes: Record<string, boolean> = {};
    @state() private _busy = false;
    @state() private _error: string | null = null;

    firstUpdated(): void {
        this._powerToggles = this.device.power_toggles === true;
        this._wakeWithOn = this.device.entity_config?.wake_with_on !== false;
        const afterOff = this.device.entity_config;
        this._afterOff = afterOff?.after_off === true;
        // A picked command that is gone reads as the device's Off, which
        // is what goes out; the line under the picker says so.
        // "Off" for none, for a pick that is gone (Off is what goes out,
        // and the line under the sentence says so), and for a pick that
        // names the device's own off, which sends the same thing.
        this._afterOffCommand = this.device.after_off_command_gone
            ? ""
            : shownPick(afterOff?.after_off_command, this._ownOff());
        this._afterOffGapMs = afterOff?.after_off_gap_ms ?? AFTER_OFF_GAP_DEFAULT_MS;
        this._modes = Object.fromEntries(
            this._pinningRemotes().map((r) => [r.id, pinModeOf(r, this.device.id)]),
        );
        this._ignoreEchoes = Object.fromEntries(
            this._pinningRemotes().map((r) => [r.id, pinIgnoresEchoes(r, this.device.id)]),
        );
        this._temperatureChoice = this.device.temperature_sensor_entity_id ?? "";
        this._humidityChoice = this.device.humidity_sensor_entity_id ?? "";
        const config = this.device.entity_config;
        this._speedSteps = config?.fan_speed_steps?.toString() ?? "";
        this._cycleIncludesOff = config?.speed_cycle_includes_off === true;
        this._cycleTurnOn =
            config?.speed_cycle_turn_on === "speed_1" ? "speed_1" : "resume";
        this._coverClass = coverClassShown(config?.cover_device_class);
    }

    /** Whether a group is drawn for this device at all. */
    private _shows(key: SettingsSectionId | "relay"): boolean {
        if (key === "relay") return this._showsRelay();
        return settingsSections(this.device).includes(key);
    }

    /** The sensors of one device class a room-sensor picker offers
     * (climate-sensors.md): device_class only, no unit-based fallback,
     * since temperature and humidity sensors reliably declare it. */
    private _sensorsOfClass(deviceClass: string, current: string | null) {
        return sensorsOfClass(
            (this.hass?.states ?? {}) as Record<string, SourceStateShape>,
            deviceClass,
            current,
        );
    }

    /** The Speeds row's problem, shown under it (speed cycle or steps). */
    private get _speedError(): string | null {
        const sections = settingsSections(this.device);
        return (sections.includes("speed_cycle") || sections.includes("speed_steps")) &&
            Number.isNaN(speedStepsForSave(this._speedSteps))
            ? t("devsettings.validation_speed_steps")
            : null;
    }

    private get _validationError(): string | null {
        const speed = this._speedError;
        if (speed) return speed;
        if (!settingsSections(this.device).includes("power")) return null;
        return this._power?.validationError ?? null;
    }

    /** The Power group's source rows (ir-power-source-section.ts). */
    private get _power(): IrPowerSourceSection | null {
        return this.renderRoot?.querySelector("ir-power-source-section") ?? null;
    }

    /** Bench fix (see file header): plain dispatch, one persistent
     * dialog, no target to check. */
    private _close(): void {
        this.dispatchEvent(
            new CustomEvent("closed", { bubbles: true, composed: true }),
        );
    }

    /** Dual-entry with ir-device-list.ts's card-corner Duplicate icon
     *  (Track 1 item 6, s10): this dialog does not implement
     *  duplication itself, it just asks for it and gets out of the
     *  way. Composed so it bubbles straight through ir-device-detail.ts
     *  (its host) to ir-device-list.ts's <ir-device-detail>
     *  instantiation, which reuses its existing
     *  _openDuplicateDialog/ir-duplicate-device-dialog flow verbatim. */
    private _requestDuplicate(): void {
        this.dispatchEvent(
            new CustomEvent("request-duplicate", { bubbles: true, composed: true }),
        );
        this._close();
    }

    /** Dual-entry with the card's hover-trash icon, same one flow
     *  (Track 1 item 6, s10 callout: "one delete flow, two entry
     *  points"). See ir-device-detail.ts's own _requestDelete for the
     *  footer button's identical treatment and why this consolidates
     *  what used to be a third, separate implementation. */
    private _requestDelete(): void {
        this.dispatchEvent(
            new CustomEvent("request-delete", { bubbles: true, composed: true }),
        );
        this._close();
    }

    /** "Make a Remote" mirror-door mint (signpost 3, Track 3.5,
     *  owner-directed 2026-08-15). Same ask-and-get-out-of-the-way
     *  shape as _requestDuplicate/_requestDelete above -- this dialog
     *  does not mint anything itself, ir-device-list.ts's
     *  <ir-promote-remote-dialog> (sourceDeviceId mode) does, reached
     *  by composed bubbling through this dialog's host exactly like
     *  those two requests already are. */
    private _requestMakeRemote(): void {
        this.dispatchEvent(
            new CustomEvent("request-make-remote", { bubbles: true, composed: true }),
        );
        this._close();
    }

    /** The Remotes this device is pinned to (GH #183). */
    private _pinningRemotes(): TriggerRemoteInfo[] {
        return this.triggerRemotes.filter((r) =>
            (r.pinned_device_ids ?? []).includes(this.device.id),
        );
    }

    /** Whether the device's power goes round on one button: the matrix
     * setting as ticked now, or a flat device's toggle mapping. Decides
     * whether a pin can leave out Power. */
    private _toggles(): boolean {
        return this.device.matrix
            ? this._powerToggles
            : this.device.power_is_toggle === true;
    }

    /** Whether the pinned remotes group shows: some Remote pins this device
     * (GH #294; it showed only on toggle-power devices before). Outside
     * the settingsSections() list on purpose: it reads Remotes, and the
     * gear no longer depends on sections. */
    private _showsRelay(): boolean {
        return this._pinningRemotes().length > 0;
    }

    private async _save(): Promise<void> {
        if (this._busy) return;
        const validation = this._validationError;
        if (validation) {
            this._error = validation;
            return;
        }
        this._busy = true;
        this._error = null;
        const sections = settingsSections(this.device);
        const patch: Parameters<HairApi["updateDevice"]>[1] = {};
        if (sections.includes("power") && this._power) {
            Object.assign(patch, this._power.patch());
        }
        if (this.device.matrix) {
            patch.power_toggles = this._powerToggles;
        }
        if (this.device.matrix?.has_on) {
            patch.wake_with_on = this._wakeWithOn;
        }
        if (sections.includes("power")) {
            patch.after_off = this._afterOff;
            patch.after_off_command = this._afterOffCommand || null;
            patch.after_off_gap_ms = this._afterOffGapMs;
        }
        if (sections.includes("climate")) {
            patch.temperature_sensor_entity_id = this._temperatureChoice || null;
            patch.humidity_sensor_entity_id = this._humidityChoice || null;
        }
        if (sections.includes("speed_cycle")) {
            patch.fan_speed_steps = speedStepsForSave(this._speedSteps);
            patch.speed_cycle_includes_off = this._cycleIncludesOff;
            patch.speed_cycle_turn_on = this._cycleTurnOn;
        }
        if (sections.includes("speed_steps")) {
            patch.fan_speed_steps = speedStepsForSave(this._speedSteps);
        }
        if (sections.includes("cover")) {
            patch.cover_device_class = coverClassForSave(this._coverClass);
        }
        try {
            await this.api.updateDevice(this.device.id, patch);
            const relayChanged = await this._savePinModes();
            if (relayChanged) {
                this.dispatchEvent(
                    new CustomEvent("remote-pins-changed", {
                        bubbles: true,
                        composed: true,
                    }),
                );
            }
            // Bare event, no detail -- matches the house convention
            // (ir-device-list.ts _onExpandedDeviceChanged): the
            // ancestor always does a full refetch on device-changed
            // rather than trusting an event payload, so there is
            // nothing this dialog needs to carry.
            this.dispatchEvent(
                new CustomEvent("device-changed", {
                    bubbles: true,
                    composed: true,
                }),
            );
            this._close();
        } catch (err) {
            this._error = (err as Error).message;
        } finally {
            this._busy = false;
        }
    }

    /** Write each pin whose mode or Ignore echoes box changed; true
     * when any did. Runs after the device's own save, so a power toggle
     * ticked here is stored before a pin asks to leave out Power. */
    private async _savePinModes(): Promise<boolean> {
        let changed = false;
        const toggles = this._toggles();
        for (const remote of this._pinningRemotes()) {
            const chosen = this._modes[remote.id];
            if (chosen === undefined) continue;
            const mode = pinModeShown(chosen, toggles);
            const before = pinModeOf(remote, this.device.id);
            // A Track only pin has no box: the server reads it checked.
            const ignore = pinShowsIgnoreEchoes(mode)
                ? (this._ignoreEchoes[remote.id] ?? true)
                : true;
            const ignoredBefore = pinIgnoresEchoes(remote, this.device.id);
            if (mode === before && ignore === ignoredBefore) continue;
            await this.api.setPinMode(remote.id, this.device.id, mode, ignore);
            changed = true;
        }
        return changed;
    }

    render() {
        return html`
            <ha-dialog
                open
                heading=${t("devsettings.title")}
                scrimClickAction=""
                @closed=${this._close}
            >
                ${this._renderBody()}
            </ha-dialog>
        `;
    }

    private _renderBody() {
        return html`
            <div ?hidden=${!this._error}>
                <ha-alert alert-type="error">${this._error}</ha-alert>
            </div>
            <div class="list">
                <section class="group-power" ?hidden=${!this._shows("power")}>
                    <div class="grp">${t("devsettings.power_title")}</div>
                    ${this._renderPowerRows()}
                </section>
                <section class="group-climate" ?hidden=${!this._shows("climate")}>
                    <div class="grp">${t("devsettings.room_sensors_label")}</div>
                    ${this._renderClimateRows()}
                </section>
                <section
                    class="group-speed-cycle"
                    ?hidden=${!this._shows("speed_cycle")}
                >
                    <div class="grp">${t("devsettings.speed_cycle_section_label")}</div>
                    ${this._renderSpeedCycleRows()}
                </section>
                <section
                    class="group-speed-steps"
                    ?hidden=${!this._shows("speed_steps")}
                >
                    <div class="grp">${t("devsettings.speed_steps_section_label")}</div>
                    ${this._renderSpeedsRow("speed-steps-updown")}
                    <p class="help">${t("devsettings.speed_steps_help")}</p>
                </section>
                <section class="group-cover" ?hidden=${!this._shows("cover")}>
                    <div class="grp">${t("devsettings.cover_title")}</div>
                    ${renderCoverClassField(
                        this._coverClass,
                        this._busy,
                        (kind) => (this._coverClass = kind),
                    )}
                </section>
                <section class="group-relay" ?hidden=${!this._shows("relay")}>
                    <div class="grp">${t("devsettings.relay_section_label")}</div>
                    ${this._renderRelayRows()}
                </section>
                <section class="group-more">
                    <div class="grp">${t("devsettings.more_label")}</div>
                    <div class="rowc section-convert">
                        <span class="lab">${t("devsettings.make_remote_source")}</span>
                        <span class="val">
                            <button
                                class="action-btn convert-btn"
                                @click=${this._requestMakeRemote}
                            >
                                ${t("devsettings.make_remote_title")}
                            </button>
                            <span class="now">${t("devsettings.make_remote_text")}</span>
                        </span>
                    </div>
                </section>
            </div>
            <div class="dialog-actions">
                <button
                    class="action-btn delete-btn"
                    @click=${this._requestDelete}
                    ?disabled=${this._busy}
                >
                    ${t("devsettings.delete")}
                </button>
                <span class="actions-spacer"></span>
                <button
                    class="action-btn duplicate-btn"
                    @click=${this._requestDuplicate}
                    ?disabled=${this._busy}
                >
                    ${t("devsettings.duplicate")}
                </button>
                <button
                    class="action-btn save-btn"
                    @click=${this._save}
                    ?disabled=${this._busy || !!this._validationError}
                >
                    ${this._busy ? t("common.saving") : t("common.save")}
                </button>
            </div>
        `;
    }

    /** Whether the "wake with On" row shows (GH #323): a matrix with its
     * own "on" code, and not while the one-Power-button tick is on,
     * whose path already sends its power code first. */
    private _showsWakeWithOn(): boolean {
        return this.device.matrix?.has_on === true && !this._powerToggles;
    }

    /** A row whose value is a checkbox and the grey words after it. The
     * row label and the words both label the box. */
    private _tickRow(
        id: string,
        label: string,
        words: string,
        checked: boolean,
        onChange: (checked: boolean) => void,
    ) {
        return html`
            <div class="rowc">
                <label class="lab" for=${id}>${label}</label>
                <span class="val">
                    <label class="tick">
                        <input
                            id=${id}
                            class=${id}
                            type="checkbox"
                            .checked=${checked}
                            @change=${(e: Event) =>
                                onChange((e.target as HTMLInputElement).checked)}
                            ?disabled=${this._busy}
                        />
                        ${words ? html`<span class="now">${words}</span>` : ""}
                    </label>
                </span>
            </div>
        `;
    }

    /** The Power group: a matrix Device's Power button rows (one Power
     * button and, when its file has an "on" code, wake with On), then
     * Confirm off, then the source rows every settings dialog with a
     * Power group shares (ir-power-source-section.ts). */
    private _renderPowerRows() {
        return html`
            ${this.device.matrix
                ? this._tickRow(
                      "power-toggles",
                      t("devsettings.power_toggles_row"),
                      t("devsettings.power_toggles_text"),
                      this._powerToggles,
                      (on) => (this._powerToggles = on),
                  )
                : ""}
            ${this._showsWakeWithOn()
                ? this._tickRow(
                      "wake-with-on",
                      t("devsettings.wake_with_on_row"),
                      t("devsettings.wake_with_on_text"),
                      this._wakeWithOn,
                      (on) => (this._wakeWithOn = on),
                  )
                : ""}
            ${this._renderAfterOff()}
            <ir-power-source-section
                .hass=${this.hass}
                .source=${this.device}
                .busy=${this._busy}
                @power-source-change=${() => this.requestUpdate()}
            ></ir-power-source-section>
        `;
    }

    /** Confirm off: the after-off command, as one sentence after its
     * checkbox, "Send [command] [seconds] seconds after Off". The
     * sentence is one translated template, so each locale puts the two
     * dropdowns where its grammar wants them; they are greyed while the
     * box is unticked. A Device's setting, so it is never greyed for a
     * pinned Remote; presses a pinned Remote relays are sent once, as
     * heard, and the line under it says so. */
    private _renderAfterOff() {
        const pinned = this._pinningRemotes().length > 0;
        const gone =
            this.device.after_off_command_gone === true && this._afterOffCommand === "";
        const slots: Record<string, unknown> = {
            command: this._renderAfterOffCommand(),
            seconds: this._renderAfterOffGap(),
        };
        return html`
            <div class="rowc after-off-row">
                <label class="lab" for="after-off"
                    >${t("devsettings.power_group_confirm_off")}</label
                >
                <span class="val after-off-sentence">
                    <input
                        id="after-off"
                        type="checkbox"
                        class="after-off"
                        .checked=${this._afterOff}
                        @change=${(e: Event) =>
                            (this._afterOff = (e.target as HTMLInputElement).checked)}
                        ?disabled=${this._busy}
                    />
                    ${sentenceParts(t("devsettings.after_off_sentence")).map((part) =>
                        "slot" in part
                            ? (slots[part.slot] ?? "")
                            : html`<span>${part.text}</span>`,
                    )}
                </span>
                ${pinned
                    ? html`<p class="help after-off-pinned">
                          ${t("devsettings.after_off_pinned")}
                      </p>`
                    : ""}
                ${gone
                    ? html`<p class="help after-off-gone">
                          ${t("devsettings.after_off_gone")}
                      </p>`
                    : ""}
            </div>
        `;
    }

    /** The command this device's own Off sends, which "Off" stands for,
     * so the list leaves it out. */
    private _ownOff(): string | null {
        return ownOffCommand(
            this.device.entity_config?.command_mapping,
            this.device.commands.map((c) => c.name),
            Boolean(this.device.matrix),
        );
    }

    /** The sentence's first dropdown: "Off" first and by default (what
     * the device sends for Off), then every other command by name. */
    private _renderAfterOffCommand() {
        return html`<span class="select-wrap after-off-select">
            <select
                class="after-off-command"
                aria-label=${t("devsettings.power_group_confirm_off")}
                .value=${this._afterOffCommand}
                @change=${(e: Event) =>
                    (this._afterOffCommand = (e.target as HTMLSelectElement).value)}
                ?disabled=${this._busy || !this._afterOff}
            >
                <option value="" ?selected=${this._afterOffCommand === ""}>
                    ${t("devsettings.after_off_default")}
                </option>
                ${pickableCommands(
                    this.device.commands.map((c) => c.name),
                    this._ownOff(),
                ).map(
                    (name) => html`<option
                        value=${name}
                        ?selected=${this._afterOffCommand === name}
                    >
                        ${name}
                    </option>`,
                )}
            </select>
            <span class="select-chevron" aria-hidden="true"></span>
        </span>`;
    }

    /** The sentence's second dropdown: the wait, in seconds. */
    private _renderAfterOffGap() {
        const stored = this.device.entity_config?.after_off_gap_ms;
        return html`<span class="select-wrap after-off-select">
            <select
                class="after-off-gap"
                aria-label=${t("devsettings.power_group_confirm_off")}
                .value=${String(this._afterOffGapMs)}
                @change=${(e: Event) =>
                    (this._afterOffGapMs = Number(
                        (e.target as HTMLSelectElement).value,
                    ))}
                ?disabled=${this._busy || !this._afterOff}
            >
                ${afterOffGapChoices(stored).map(
                    (ms) => html`<option
                        value=${String(ms)}
                        ?selected=${this._afterOffGapMs === ms}
                    >
                        ${secondsLabel(ms)}
                    </option>`,
                )}
            </select>
            <span class="select-chevron" aria-hidden="true"></span>
        </span>`;
    }

    /** Pinned remotes (GH #294, GH #183): one row per Remote pinning
     * this device, its name and one menu: send every press, send every
     * press but Power (a toggle-power device only), or track only and
     * send nothing. What the choice does is the menu's tooltip. After
     * the menu, on a pin that sends, the Ignore echoes box (GH #378),
     * checked by default, its hover line saying when to uncheck it. */
    private _renderRelayRows() {
        const toggles = this._toggles();
        const choices = pinModeChoices(toggles);
        return this._pinningRemotes().map((remote) => {
            const mode = pinModeShown(this._modes[remote.id] ?? "send", toggles);
            return html`
                <div class="rowc pin-row">
                    <label class="lab pin-remote-name" for=${`pin-${remote.id}`}
                        >${remote.name}</label
                    >
                    <span class="val">
                        <span class="select-wrap">
                            <select
                                id=${`pin-${remote.id}`}
                                title=${t(`devsettings.pin_mode_${mode}_desc`)}
                                .value=${mode}
                                @change=${(e: Event) =>
                                    (this._modes = {
                                        ...this._modes,
                                        [remote.id]: (e.target as HTMLSelectElement)
                                            .value as PinMode,
                                    })}
                                ?disabled=${this._busy}
                            >
                                ${choices.map(
                                    (choice) => html`<option
                                        value=${choice}
                                        ?selected=${mode === choice}
                                    >
                                        ${t(`devsettings.pin_mode_${choice}`)}
                                    </option>`,
                                )}
                            </select>
                            <span class="select-chevron" aria-hidden="true"></span>
                        </span>
                        ${pinShowsIgnoreEchoes(mode)
                            ? html`<label
                                  class="tick pin-ignore-echoes"
                                  title=${t("devsettings.pin_ignore_echoes_desc")}
                              >
                                  <input
                                      type="checkbox"
                                      .checked=${this._ignoreEchoes[remote.id] ?? true}
                                      @change=${(e: Event) =>
                                          (this._ignoreEchoes = {
                                              ...this._ignoreEchoes,
                                              [remote.id]: (e.target as HTMLInputElement)
                                                  .checked,
                                          })}
                                      ?disabled=${this._busy}
                                  />
                                  <span class="now">${t("devsettings.pin_ignore_echoes")}</span>
                              </label>`
                            : ""}
                    </span>
                </div>
            `;
        });
    }

    /** The number of speeds, shared by the speed cycle and the Speed
     * Up and Down section. Each section renders its own row (both stay
     * in the DOM behind ?hidden), so each input gets its own id. */
    private _renderSpeedsRow(id: string) {
        const problem = this._speedError;
        return html`
            <div class="rowc">
                <label class="lab" for=${id}>${t("devsettings.speeds_row")}</label>
                <span class="val">
                    <input
                        id=${id}
                        type="number"
                        min=${MIN_SPEED_STEPS}
                        max=${MAX_SPEED_STEPS}
                        step="1"
                        .value=${this._speedSteps}
                        @input=${(e: Event) =>
                            (this._speedSteps = (e.target as HTMLInputElement).value)}
                        ?disabled=${this._busy}
                    />
                </span>
                ${problem ? html`<p class="help err" role="alert">${problem}</p>` : ""}
            </div>
        `;
    }

    /** Fan speed cycle (GH Discussion #201): the number of speeds the
     * one button steps through, whether off is one of them, and where
     * turning the fan on lands when it is not. The help line is the
     * honest part: HAIR counts presses, it does not read the speed. */
    private _renderSpeedCycleRows() {
        const drift = html`<p class="help">
            ${t("devsettings.speed_cycle_drift_short")}
        </p>`;
        return html`
            ${this._renderSpeedsRow("speed-steps")}
            <div class="rowc">
                <label class="lab" for="speed-off">${t("devsettings.speed_off_row")}</label>
                <span class="val">
                    <input
                        id="speed-off"
                        type="checkbox"
                        .checked=${this._cycleIncludesOff}
                        @change=${(e: Event) =>
                            (this._cycleIncludesOff = (
                                e.target as HTMLInputElement
                            ).checked)}
                        ?disabled=${this._busy}
                    />
                </span>
                ${this._cycleIncludesOff ? drift : ""}
            </div>
            ${this._cycleIncludesOff
                ? ""
                : html`
                      <div class="rowc">
                          <label class="lab" for="speed-turn-on"
                              >${t("devsettings.speed_cycle_turn_on_label")}</label
                          >
                          <span class="val">
                              <span class="select-wrap">
                                  <select
                                      id="speed-turn-on"
                                      .value=${this._cycleTurnOn}
                                      @change=${(e: Event) =>
                                          (this._cycleTurnOn = (
                                              e.target as HTMLSelectElement
                                          ).value as SpeedCycleTurnOn)}
                                      ?disabled=${this._busy}
                                  >
                                      <option
                                          value="resume"
                                          ?selected=${this._cycleTurnOn === "resume"}
                                      >
                                          ${t("devsettings.speed_cycle_turn_on_resume")}
                                      </option>
                                      <option
                                          value="speed_1"
                                          ?selected=${this._cycleTurnOn === "speed_1"}
                                      >
                                          ${t("devsettings.speed_cycle_turn_on_speed_1")}
                                      </option>
                                  </select>
                                  <span class="select-chevron" aria-hidden="true"></span>
                              </span>
                          </span>
                          ${drift}
                      </div>
                  `}
        `;
    }

    /** Room sensors (climate-sensors.md): two pickers, each with its
     * reading beside it. Either can be picked, changed, or cleared
     * without touching the other. */
    private _renderClimateRows() {
        const row = (
            id: string,
            label: string,
            deviceClass: string,
            stored: string | null | undefined,
            value: string,
            onPick: (entityId: string) => void,
        ) => html`
            <div class="rowc">
                <span class="lab" id=${`${id}-label`}>${label}</span>
                <span class="val">
                    <ir-sensor-picker
                        class=${id}
                        .hass=${this.hass}
                        .groups=${[{ items: this._sensorsOfClass(deviceClass, stored ?? null) }]}
                        .value=${value}
                        .label=${label}
                        .busy=${this._busy}
                        @value-changed=${(e: CustomEvent<{ value: string }>) =>
                            onPick(e.detail.value)}
                    ></ir-sensor-picker>
                    ${value ? renderReadout(this.hass?.states?.[value]) : ""}
                </span>
            </div>
        `;
        return html`
            ${row(
                "temperature-sensor",
                t("devsettings.temperature_row"),
                "temperature",
                this.device.temperature_sensor_entity_id,
                this._temperatureChoice,
                (id) => (this._temperatureChoice = id),
            )}
            ${row(
                "humidity-sensor",
                t("devsettings.humidity_row"),
                "humidity",
                this.device.humidity_sensor_entity_id,
                this._humidityChoice,
                (id) => (this._humidityChoice = id),
            )}
        `;
    }

    static styles = [
        dialogStyles,
        settingsSectionStyles,
        css`
            ha-alert {
                display: block;
                margin: 8px 0;
            }
            /* Confirm off's sentence: the box, words and two dropdowns
               in one flow that wraps between them on a narrow dialog. */
            .after-off-sentence {
                gap: 6px;
            }
            /* A long command name is cut short rather than pushing the
               sentence onto a second line. */
            .val .after-off-command {
                max-width: 96px;
            }
            /* Destructive alone on the left, constructive pair on the
               right, with a growing spacer between. The dialog's own X
               closes it. Greys but for Save, which keeps the panel's
               green as the one primary button. */
            .dialog-actions .save-btn {
                background: #3f8a4b;
                border-color: #3f8a4b;
                color: #fff;
            }
            .dialog-actions .save-btn:hover:not(:disabled) {
                background: #3f8a4b;
                opacity: 0.9;
            }
        `,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-device-settings-dialog": IrDeviceSettingsDialog;
    }
}
