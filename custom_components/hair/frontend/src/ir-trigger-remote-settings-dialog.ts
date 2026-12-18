/**
 * Remote settings dialog: the Remote-detail sibling of
 * ir-device-settings-dialog.ts, opened from the gear in the Remote
 * detail header (ir-device-list.ts). A separate, smaller component
 * rather than a "kind" prop on the Device dialog. The Remote's name and
 * receivers live in its header, not here.
 *
 * Its settings are the Device dialog's plain list
 * (settings-section-styles.ts): a grey heading per group, one row per
 * setting.
 *   - Power, for a typed Remote whose type has power (a media player,
 *     fan, light or switch): the Device's own source rows
 *     (ir-power-source-section.ts), so a state source corrects the
 *     Remote's entity as it corrects a Device's. It is never copied to
 *     or from a Device; each is set on its own.
 *   - Cover, for a Remote typed as a screen: its kind of cover (GH
 *     #313), the Device dialog's row (ir-cover-class-field.ts). Made
 *     from a Device, a Remote starts with the Device's kind.
 *   - Pairing, for a Remote that holds a rolling remote's triggers
 *     (Security+, Somfy RTS, MC64): one row per rolling remote, saying
 *     whether it is paired, old codes refused, and out of step, with
 *     Pair again (ir-rolling-learn.ts) and Forget pairing. A remote not
 *     paired yet is paired from its Sniffer card, which this row says.
 *     Pairing is saved as it happens, not by Save.
 *   - Pinned devices, for a Remote pinned to any Device: one row per
 *     Device, the same row the Device's own settings show for the pin
 *     (ir-pin-row.ts): what the pin does with the presses (send every
 *     press, every press but Power, or track only) and its Ignore
 *     echoes box. A pin is one record whichever end edits it. Each
 *     Device is read on open for its name and whether its power goes
 *     round on one button; a Device that can't be read is left out.
 *     Saved by Save.
 *   - Make a Device, the last group's row, with its button: this dialog only
 *     asks for the mint (request-make-device) and ir-device-list.ts's
 *     <ir-promote-dialog> makes it.
 *
 * The footer is the Device dialog's: Delete on the left; Duplicate and,
 * with the Power, the Cover or the Pinned devices group, Save on the
 * right. A Remote with nothing to
 * save here gets no Save. Delete and Duplicate dispatch request-delete
 * and request-duplicate, so the Remote card's own flows do the work.
 */
import { LitElement, html, css } from "lit";
import { customElement, property, state } from "./decorators.js";
import { panelLanguage, t, tp } from "./localize.js";
import { pairedAge } from "./rolling-channel.js";
import { dialogStyles } from "./ir-dialog-styles.js";
import type { HairApi, RollingRemoteInfo } from "./api.js";
import "./ir-rolling-learn.js";
import type { CoverDeviceClass, TriggerRemoteInfo } from "./types.js";
import { coverClassForSave, coverClassShown } from "./cover-class.js";
import { renderCoverClassField } from "./ir-cover-class-field.js";
import { settingsSectionStyles } from "./settings-section-styles.js";
import type { IrPowerSourceSection } from "./ir-power-source-section.js";
import "./ir-power-source-section.js";
import { EMBER_VAR } from "./ir-header-chip-styles.js";
import { pinIgnoresEchoes, pinModeOf, pinWrite, type PinMode } from "./pin-mode.js";
import { renderPinRow } from "./ir-pin-row.js";

/** A Device this Remote pins, as the Pinned devices group needs it. */
interface PinnedDevice {
    id: string;
    name: string;
    /** Whether its power goes round on one button (GH #183), which
     *  offers "every press except Power". */
    toggles: boolean;
}

@customElement("ir-trigger-remote-settings-dialog")
export class IrTriggerRemoteSettingsDialog extends LitElement {
    @property({ attribute: false }) public api?: HairApi;
    @property({ attribute: false }) public hass: any;
    @property({ attribute: false }) public remote!: TriggerRemoteInfo;

    @state() private _busy = false;
    @state() private _error: string | null = null;
    @state() private _coverClass: CoverDeviceClass = "shade";
    /** The rolling remotes among this Remote's triggers, each with its
     *  pairing; null until read. The Pairing group shows when any. */
    @state() private _rolling: RollingRemoteInfo[] | null = null;
    /** The remote being learned ("family:remote"), if any. */
    @state() private _learning: string | null = null;
    /** The remote whose Unsync waits for a yes ("family:remote"), if any. */
    @state() private _confirming: string | null = null;
    /** The Devices this Remote pins, read on open; null until read. */
    @state() private _pinned: PinnedDevice[] | null = null;
    /** Each pin's chosen mode and Ignore echoes box, by Device id. */
    @state() private _modes: Record<string, PinMode> = {};
    @state() private _ignoreEchoes: Record<string, boolean> = {};

    firstUpdated(): void {
        this._coverClass = coverClassShown(this.remote.cover_device_class);
        const ids = this.remote.pinned_device_ids ?? [];
        this._modes = Object.fromEntries(ids.map((id) => [id, pinModeOf(this.remote, id)]));
        this._ignoreEchoes = Object.fromEntries(
            ids.map((id) => [id, pinIgnoresEchoes(this.remote, id)]),
        );
        void this._loadRolling();
        void this._loadPinned();
    }

    /** Each pinned Device's name and toggle power, from its own record.
     *  One that can't be read is left out: its row could offer the
     *  wrong choices. */
    private async _loadPinned(): Promise<void> {
        const ids = this.remote.pinned_device_ids ?? [];
        if (!this.api || !ids.length) {
            this._pinned = [];
            return;
        }
        const api = this.api;
        const read = await Promise.all(
            ids.map(async (id): Promise<PinnedDevice | null> => {
                try {
                    const device = await api.getDevice(id);
                    return {
                        id,
                        name: device.name,
                        toggles: device.power_is_toggle === true,
                    };
                } catch {
                    return null;
                }
            }),
        );
        this._pinned = read.filter((d): d is PinnedDevice => d !== null);
    }

    private _renderPinned() {
        return (this._pinned ?? []).map((device) =>
            renderPinRow({
                id: `pin-dev-${device.id}`,
                name: device.name,
                mode: this._modes[device.id] ?? "send",
                ignoreEchoes: this._ignoreEchoes[device.id] ?? true,
                toggles: device.toggles,
                busy: this._busy,
                onMode: (mode) => (this._modes = { ...this._modes, [device.id]: mode }),
                onIgnoreEchoes: (ignore) =>
                    (this._ignoreEchoes = { ...this._ignoreEchoes, [device.id]: ignore }),
            }),
        );
    }

    /** Whether this save has written any pin yet. */
    private _pinsWritten = false;

    /** Write each pin whose mode or Ignore echoes box changed; true
     *  when any did. */
    private async _writePins(): Promise<boolean> {
        if (!this.api) return false;
        let changed = false;
        for (const device of this._pinned ?? []) {
            const write = pinWrite(
                {
                    mode: pinModeOf(this.remote, device.id),
                    ignoreEchoes: pinIgnoresEchoes(this.remote, device.id),
                },
                {
                    mode: this._modes[device.id] ?? "send",
                    ignoreEchoes: this._ignoreEchoes[device.id] ?? true,
                },
                device.toggles,
            );
            if (!write) continue;
            await this.api.setPinMode(
                this.remote.id, device.id, write.mode, write.ignoreEchoes,
            );
            this._pinsWritten = true;
            changed = true;
        }
        return changed;
    }

    private async _loadRolling(): Promise<void> {
        if (!this.api) return;
        try {
            const { remotes } = await this.api.rollingRemoteInfo(this.remote.id);
            this._rolling = remotes;
        } catch {
            // No Pairing group is the honest fallback: the rest of the
            // settings work without it.
            this._rolling = [];
        }
    }

    private async _forget(info: RollingRemoteInfo): Promise<void> {
        this._confirming = null;
        if (!this.api) return;
        try {
            await this.api.rollingPairForget(info.family, info.remote);
            await this._loadRolling();
        } catch (err) {
            this._error = (err as Error).message;
        }
    }

    private async _clear(info: RollingRemoteInfo): Promise<void> {
        if (!this.api) return;
        try {
            await this.api.rollingPairClear(info.family, info.remote);
            await this._loadRolling();
        } catch (err) {
            this._error = (err as Error).message;
        }
    }

    private _onLearned(): void {
        this._learning = null;
        void this._loadRolling();
    }

    private _renderRolling(info: RollingRemoteInfo) {
        const key = `${info.family}:${info.remote}`;
        const pairing = info.pairing;
        const learning = this._learning === key;
        const confirming = this._confirming === key;
        return html`
            <div class="rowc pair-row">
                <span class="lab">${info.family_name} ${info.remote}</span>
                <span class="val">
                    <span
                        class="pair-state"
                        title=${pairing ? t("pair.since", { date: _date(pairing.learned_at) }) : ""}
                        >${pairing ? _age(pairing.learned_at) : t("pair.on_card")}</span
                    >
                    ${learning || !pairing || confirming
                        ? ""
                        : html`<button
                              class="action-btn pair-btn"
                              ?disabled=${this._busy}
                              @click=${() => (this._learning = key)}
                          >
                              ${t("pair.pair_again")}
                          </button>`}
                    ${pairing && !learning && !confirming
                        ? html`<button
                              class="action-btn forget-btn"
                              ?disabled=${this._busy}
                              @click=${() => (this._confirming = key)}
                          >
                              ${t("pair.forget")}
                          </button>`
                        : ""}
                </span>
                ${confirming
                    ? html`<p class="help pair-warn" role="alert">
                          ${t("pair.unsync_confirm")}
                          <button class="action-btn" @click=${() => (this._confirming = null)}>
                              ${t("pair.keep")}
                          </button>
                          <button class="action-btn forget-btn" @click=${() => this._forget(info)}>
                              ${t("pair.forget")}
                          </button>
                      </p>`
                    : ""}
                ${pairing && pairing.refused > 0
                    ? html`<p class="help pair-warn">
                          ${t("pair.refused", {
                              count: String(pairing.refused),
                              time: _time(pairing.last_refused),
                          })}
                          <button class="link-btn" @click=${() => this._clear(info)}>
                              ${t("pair.clear")}
                          </button>
                      </p>`
                    : ""}
                ${pairing?.out_of_step
                    ? html`<p class="help pair-warn">${t("pair.out_of_step")}</p>`
                    : ""}
                ${learning
                    ? html`<div class="help pair-learn">
                          <ir-rolling-learn
                              .api=${this.api}
                              .family=${info.family}
                              .remote=${info.remote}
                              .name=${pairing?.name ?? this.remote.name}
                              .startLabel=${t("pair.pair_again")}
                              autostart
                              @learn-paired=${this._onLearned}
                          ></ir-rolling-learn>
                      </div>`
                    : ""}
            </div>
        `;
    }

    /** A typed Remote whose type has power gets the Power group, and
     * Save with it. */
    private get _hasPower(): boolean {
        return this.remote.power_eligible === true;
    }

    /** A Remote typed as a screen gets the Cover group, and Save with
     * it. A Remote gets one of the two at most: a screen has no
     * power. */
    private get _hasCover(): boolean {
        return this.remote.device_type === "screen";
    }

    /** A Remote pinned to a Device it could read gets the Pinned
     * devices group, and Save with it. */
    private get _hasPins(): boolean {
        return (this._pinned ?? []).length > 0;
    }

    /** Whether there is anything here to save. */
    private get _saves(): boolean {
        return this._hasPower || this._hasCover || this._hasPins;
    }

    private get _power(): IrPowerSourceSection | null {
        return this.renderRoot?.querySelector("ir-power-source-section") ?? null;
    }

    private _close(): void {
        this.dispatchEvent(
            new CustomEvent("closed", { bubbles: true, composed: true }),
        );
    }

    private _requestDuplicate(): void {
        this.dispatchEvent(
            new CustomEvent("request-duplicate", { bubbles: true, composed: true }),
        );
        this._close();
    }

    private _requestDelete(): void {
        this.dispatchEvent(
            new CustomEvent("request-delete", { bubbles: true, composed: true }),
        );
        this._close();
    }

    /** "Make a Device": this dialog does not mint anything itself,
     *  ir-device-list.ts's <ir-promote-dialog> (sourceRemoteId mode)
     *  does, the same ask-and-get-out-of-the-way shape as Duplicate and
     *  Delete. */
    private _requestMakeDevice(): void {
        this.dispatchEvent(
            new CustomEvent("request-make-device", { bubbles: true, composed: true }),
        );
        this._close();
    }

    private async _save(): Promise<void> {
        if (this._busy || !this.api) return;
        const power = this._hasPower ? this._power : null;
        if (this._hasPower && !power) return;
        const validation = power?.validationError;
        if (validation) {
            this._error = validation;
            return;
        }
        this._busy = true;
        this._error = null;
        try {
            if (power) {
                await this.api.setTriggerRemotePower(this.remote.id, power.patch());
                this.dispatchEvent(
                    new CustomEvent("remote-power-changed", {
                        bubbles: true,
                        composed: true,
                    }),
                );
            }
            if (this._hasCover) {
                await this.api.setTriggerRemoteCoverClass(
                    this.remote.id,
                    coverClassForSave(this._coverClass),
                );
                this.dispatchEvent(
                    new CustomEvent("remote-cover-changed", {
                        bubbles: true,
                        composed: true,
                    }),
                );
            }
            await this._writePins();
            this._close();
        } catch (err) {
            this._error = (err as Error).message;
        } finally {
            this._busy = false;
            // The same event the Device dialog sends for a pin, so both
            // ends and the cards read the stored pin again; sent for
            // every pin written, even when a later one failed.
            if (this._pinsWritten) {
                this._pinsWritten = false;
                this.dispatchEvent(
                    new CustomEvent("remote-pins-changed", {
                        bubbles: true,
                        composed: true,
                    }),
                );
            }
        }
    }

    render() {
        const power = this._power;
        const problem = power?.validationError ?? null;
        return html`
            <ha-dialog
                open
                heading=${t("devsettings.remote_title")}
                scrimClickAction=""
                @closed=${this._close}
            >
                <div ?hidden=${!this._error}>
                    <ha-alert alert-type="error">${this._error}</ha-alert>
                </div>
                <div class="list">
                    <section class="group-power" ?hidden=${!this._hasPower}>
                        <div class="grp">${t("devsettings.power_title")}</div>
                        ${this._hasPower
                            ? html`<ir-power-source-section
                                  .hass=${this.hass}
                                  .source=${this.remote}
                                  .busy=${this._busy}
                                  forRemote
                                  @power-source-change=${() => this.requestUpdate()}
                              ></ir-power-source-section>`
                            : ""}
                    </section>
                    <section class="group-cover" ?hidden=${!this._hasCover}>
                        <div class="grp">${t("devsettings.cover_title")}</div>
                        ${this._hasCover
                            ? renderCoverClassField(
                                  this._coverClass,
                                  this._busy,
                                  (kind) => (this._coverClass = kind),
                              )
                            : ""}
                    </section>
                    <section class="group-pairing" ?hidden=${!this._rolling?.length}>
                        <div class="grp">${t("pair.section")}</div>
                        ${(this._rolling ?? []).map((info) => this._renderRolling(info))}
                        <p class="help pair-limit">${t("pair.not_a_lock")}</p>
                    </section>
                    <section class="group-pins" ?hidden=${!this._hasPins}>
                        <div class="grp">${t("devsettings.pinned_devices_label")}</div>
                        ${this._renderPinned()}
                    </section>
                    <section class="group-more">
                        <div class="grp">${t("devsettings.more_label")}</div>
                        <div class="rowc section-convert">
                            <span class="lab">${t("devsettings.make_device_source")}</span>
                            <span class="val">
                                <button
                                    class="action-btn convert-btn"
                                    @click=${this._requestMakeDevice}
                                >
                                    ${t("devsettings.make_device_title")}
                                </button>
                                <span class="now">${t("devsettings.make_device_text")}</span>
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
                    ${this._saves
                        ? html`<button
                              class="action-btn save-btn"
                              @click=${this._save}
                              ?disabled=${this._busy || !!problem}
                          >
                              ${this._busy ? t("common.saving") : t("common.save")}
                          </button>`
                        : ""}
                </div>
            </ha-dialog>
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
            /* The Device settings dialog's footer, so the two read as one
               family: Delete alone on the left, the constructive side on
               the right, greys but for Save. Save shows only with the
               Power, the Cover or the Pinned devices group. */
            .dialog-actions .save-btn {
                background: #3f8a4b;
                border-color: #3f8a4b;
                color: #fff;
            }
            .dialog-actions .save-btn:hover:not(:disabled) {
                background: #3f8a4b;
                opacity: 0.9;
            }
            .pair-state {
                margin-right: 4px;
            }
            .pair-warn {
                color: var(--warning-color);
            }
            .forget-btn {
                border-color: ${EMBER_VAR};
                color: ${EMBER_VAR};
            }
            .link-btn {
                background: none;
                border: none;
                padding: 0 0 0 6px;
                font: inherit;
                color: var(--primary-color);
                cursor: pointer;
                text-decoration: underline;
            }
            .pair-learn {
                grid-column: 1 / -1;
                padding: 6px 0 2px;
            }
            .pair-limit {
                margin-top: 4px;
            }
        `,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-trigger-remote-settings-dialog": IrTriggerRemoteSettingsDialog;
    }
}

function _date(iso: string | null): string {
    if (!iso) return "";
    const when = new Date(iso);
    return Number.isNaN(when.getTime()) ? iso : when.toLocaleDateString(panelLanguage());
}

/** "Paired today" or "Paired for N days"; the date is the tooltip. */
function _age(iso: string | null): string {
    const age = pairedAge(iso);
    return "count" in age ? tp(age.key, age.count) : t(age.key);
}

function _time(iso: string | null): string {
    if (!iso) return "";
    const when = new Date(iso);
    return Number.isNaN(when.getTime())
        ? iso
        : when.toLocaleTimeString(panelLanguage(), { hour: "2-digit", minute: "2-digit" });
}
