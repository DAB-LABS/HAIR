/**
 * Plucker tab -- pull IR codes off existing vendor blasters into HAIR.
 *
 * Mirrors the Clipper (ir-clips) card + dialog structure. Each card is a
 * plucked blaster (one vendor entity + one appliance), holding plucked
 * signals. "+ Pluck Signal" fires the vendor send service at the HAIR
 * Tweezer and captures the code. Reuses the shared Assign / Trigger / Test /
 * Confirm dialogs and the inline alias editor. Slate accent (#455a64).
 *
 * Plucked blasters are never dismissed or evicted; the refresh model is
 * delete-and-recreate, so there is no Show Dismissed / Promote machinery.
 *
 * GHOSTS, NOT A DIALOG (1.5.0). There is no Add Blaster step. Under the plucked remotes the tab
 * shows a ghost for everything it could still pluck, built by
 * pluck-ghosts.ts: one per un-plucked sub-device of a learned-code
 * store, one tweezer ghost per blaster that replays by name, and a
 * disabled ghost, with its reason, for what can never pluck. A ghost is
 * the Devices page add tile (ghost-tile-styles.ts, the same sheet),
 * dimmer at rest, and the whole tile is the click:
 *   - a store ghost plucks that sub-device on click, and the new remote
 *     takes the top of the list;
 *   - a tweezer ghost opens in place to Appliance and Command; Pluck or
 *     Enter runs it, and only a code that came back makes a remote, so
 *     a failed first pluck leaves nothing behind. The ghost stays for
 *     the next appliance.
 */
import { LitElement, html, css, type PropertyValues } from "lit";
import { toolbarStyles } from "./ir-toolbar-styles.js";
import { actionChipStyles } from "./ir-action-chip-styles";
import { popoverStyles } from "./ir-popover-styles.js";
import { ghostTileStyles } from "./ghost-tile-styles.js";
import { BOTTOM_TOAST_MS, bottomToastStyles } from "./bottom-toast-styles.js";
import {
    buildGhosts,
    idsToTop,
    landingSentence,
    tweezerRemoteName,
    type PluckGhost,
} from "./pluck-ghosts.js";
import { mediaFor, unknownKind } from "./media-kind.js";
import { protoGlyphStyles, protoLabel, renderProtoGlyph } from "./ir-proto-glyph.js";
import type { Medium } from "./types.js";
import { customElement, property, state } from "./decorators.js";
import { t, tp } from "./localize.js";
import {
    ICON_TRASH,
    TRASH_VIEWBOX,
    editButtonStyles,
    renderEditBtn,
    trashButtonStyles,
} from "./ir-icons.js";
import { keyed } from "lit/directives/keyed.js";
import { repeat } from "lit/directives/repeat.js";
import Sortable from "sortablejs";
import { HairApi, canPluckByName, pluckEmptyBlocks } from "./api.js";
import "./ir-assign-signal-dialog.js";
import "./ir-confirm-dialog.js";
import "./ir-pluck-signal-dialog.js";
import "./ir-promote-dialog.js";
import "./ir-promote-remote-dialog.js";
import "./ir-use-fork-popup.js";
import "./ir-pin-prompt-dialog.js";
import "./ir-protocol-chip.js";
import "./ir-signal-alias.js";
import "./ir-signal-editor.js";
import "./ir-tx-knobs.js";
import "./ir-test-emitter-dialog.js";
import "./ir-rf-editor.js";
import { carrierParts } from "./sniffer-filter.js";
import { substitutedHz, testRefusal } from "./rf-errors.js";
import { bandLabel } from "./rf-band.js";
import { bandNumber } from "./ir-listen-state.js";
import { assignSendCount } from "./rf-send-count.js";
import "./ir-trigger-dialog.js";
import "./ir-count-dot.js";
import "./ir-trigger-popover.js";
import "./ir-assigned-popover.js";
import { triggerMatchesSignal } from "./types.js";
import type {
    AssignResult,
    DeviceSummary,
    IRDevice,
    LearnedStore,
    IRTrigger,
    LinkedEntry,
    PluckSource,
    PluckVendor,
    ReceiverInfo,
    SignalAssignment,
    TriggerRemoteInfo,
    UnknownDevice,
    UnknownDeviceSummary,
    UnknownSignal,
} from "./types.js";
import { PINNING_UI_ENABLED } from "./ir-pin-flag.js";
import { singleOppositeLink } from "./ir-pin-link-match.js";

// Tweezers (SVG Repo, scaled to a 24x24 box), the Plucker / HAIR Tweezer motif.
const ICON_PLUCK =
    "M0.861,24c-0.22,0-0.441-0.084-0.609-0.252c-0.336-0.336-0.336-0.882,0-1.218l1.563-1.563c1.648-1.649,3.474-4.166,5.588-7.082c2.984-4.116,6.367-8.781,10.695-13.109c0.081-0.081,0.178-0.145,0.284-0.189l1.283-0.523c0.441-0.18,0.943,0.032,1.123,0.472l-0.472,1.123L19.194,2.116c-4.175,4.199-7.478,8.755-10.397,12.78c-0.275,0.379-0.545,0.752-0.811,1.117c0.365-0.266,0.738-0.536,1.117-0.811C13.128,12.284,17.685,8.98,21.884,4.806l0.457-1.121L23.464,3.212c0.44,0.18,0.652,0.682,0.472,1.123l-0.523,1.283c-0.043,0.106-0.107,0.203-0.188,0.284c-4.329,4.329-8.994,7.711-13.109,10.695c-2.915,2.114-5.433,3.939-7.082,5.588l-1.563,1.563C1.302,23.916,1.082,24,0.861,24z";
// Tray with an arrow into it (moved from the retired Add Blaster
// dialog): a store ghost, codes coming out of a file and into HAIR.
const ICON_TRAY_DOWN =
    "M2,12H4V17H20V12H22V17A2,2 0 0,1 20,19H4A2,2 0 0,1 2,17V12M12,15L17,10H14V3H10V10H7L12,15Z";
// MDI alert-circle: a ghost that can't pluck, and says why.
const ICON_ALERT =
    "M13,13H11V7H13M13,17H11V15H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 12,2Z";
const ICON_CLOSE =
    "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z";
const ICON_GRIP =
    "M7,19V17H9V19H7M11,19V17H13V19H11M15,19V17H17V19H15M7,15V13H9V15H7M11,15V13H13V15H11M15,15V13H17V15H15M7,11V9H9V11H7M11,11V9H13V11H11M15,11V9H17V11H15M7,7V5H9V7H7M11,7V5H13V7H11M15,7V5H17V7H15Z";

const REORDER_DEBOUNCE_MS = 500;

/** A plucked row's carrier, as the Clipper says it: the band for a radio
 *  row ("433.92 MHz"), kHz for infrared, nothing for a radio row with no
 *  frequency. A radio row's stored ``frequency`` is the infrared field's
 *  default and means nothing for it. */
function pluckCarrier(sig: UnknownSignal): string {
    const parts = carrierParts(sig);
    if (!parts) return "";
    return "band" in parts ? t("listen.band", { band: parts.band }) : `${parts.khz} kHz`;
}

@customElement("ir-pluck")
export class IrPluck extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public hass?: any;
    @property() public pendingEntity = "";

    @state() private _devices: UnknownDeviceSummary[] = [];
    // The source roll behind the empty card. Re-read on every _load(),
    // which runs when the tab is activated, so a first learned code
    // shows up on the next visit without a panel reload.
    @state() private _pluckSources: PluckSource[] = [];
    @state() private _hairDevices: DeviceSummary[] = [];
    @state() private _triggers: IRTrigger[] = [];
    @state() private _loading = true;
    @state() private _error: string | null = null;
    @state() private _expandedId: string | null = null;
    @state() private _expandedDevice: UnknownDevice | null = null;
    @state() private _confirmClearAll = false;
    @state() private _deleteRemoteId: string | null = null;
    @state() private _deleteRemoteLabel = "";
    @state() private _deleteRemoteCount = 0;

    // entity_id -> integration domain, from the discovery list.
    private _vendorIntegration: Record<string, string> = {};

    // Inline rename
    @state() private _editingDeviceId: string | null = null;
    @state() private _editLabel = "";

    // Ghosts (1.5.0). The stores and vendors are what they are drawn
    // from; the rest is per-ghost state, keyed by PluckGhost.key.
    @state() private _stores: LearnedStore[] = [];
    @state() private _vendors: PluckVendor[] = [];
    @state() private _ghostBusy: string | null = null;
    @state() private _ghostErrors: Record<string, string> = {};
    @state() private _openTweezer: string | null = null;
    @state() private _twAppliance = "";
    @state() private _twCommand = "";
    @state() private _toast: string | null = null;
    private _toastTimer: number | null = null;
    // The Devices tab's "open in Plucker" names a blaster once; it is
    // acted on when the ghosts first arrive, then forgotten.
    private _pendingHandled = "";

    // Dialog state
    @state() private _promoteTarget: UnknownDeviceSummary | null = null;
    // USE fork (signpost 3, Track 3 item 1): the Plucker entry point.
    // No matrix-clip signpost on this surface (plucked rows never
    // carry source_wig).
    @state() private _forkTarget: UnknownDeviceSummary | null = null;
    // USE fork pin-prompt trigger (Track 3 item 5): the opposite-kind
    // link staged between the fork pick and the mint's own completion,
    // and the resolved target once it lands. Null whenever
    // PINNING_UI_ENABLED is false or singleOppositeLink found none/
    // more-than-one (ir-pin-link-match.ts -- no heuristics).
    @state() private _pinLinkCandidate: LinkedEntry | null = null;
    @state() private _pinPromptTarget: {
        remoteId: string;
        remoteName: string;
        deviceId: string;
        deviceName: string;
    } | null = null;
    @state() private _promoteRemoteTarget: {
        sourceUnknownId: string;
        suggestedName: string;
        previewCount: number;
        /** The plucked remote's kind, for the receiver picker. */
        medium: Medium;
    } | null = null;
    @state() private _linkedPopoverId: string | null = null;
    private _linkedPopoverPos = { top: 0, left: 0 };
    @state() private _pluckDialog: { device: UnknownDevice; integration: string } | null =
        null;
    @state() private _editSignal: { deviceId: string; signal: UnknownSignal } | null =
        null;
    @state() private _assignSignal: {
        deviceId: string;
        signal: UnknownSignal;
        label: string | null;
    } | null = null;
    @state() private _deleteSignal: { deviceId: string; signal: UnknownSignal } | null =
        null;
    @state() private _triggerDialog: { signal: UnknownSignal; deviceId: string } | null =
        null;
    @state() private _triggerEditDialog: IRTrigger | null = null;
    @state() private _triggerPopover: {
        deviceId: string;
        signal: UnknownSignal;
        top: number;
        left: number;
    } | null = null;
    // Assigned-commands popover (v0.6.6); mirrors the trigger popover flow.
    @state() private _assignedPopover: {
        deviceId: string;
        signal: UnknownSignal;
        label: string | null;
        top: number;
        left: number;
    } | null = null;
    @state() private _receivers: ReceiverInfo[] = [];
    private _unsubUpdated: (() => Promise<void>) | null = null;
    @state() private _confirmDeleteTriggerId: string | null = null;
    @state() private _testDialog: { signal: UnknownSignal } | null = null;
    @state() private _testEmitters: string[] = [];
    @state() private _testingSignalId: string | null = null;
    @state() private _testResult: string | null = null;

    // Drag-to-reorder
    @state() private _remotesVersion = 0;
    @state() private _signalsVersion = 0;
    private _remotesSortable: Sortable | null = null;
    private _signalsSortable: Sortable | null = null;
    private _signalsSortableContainer: HTMLElement | null = null;
    private _pendingRemotesSave: number | null = null;
    private _pendingSignalsSave: number | null = null;

    connectedCallback(): void {
        super.connectedCallback();
        void this._load();
        void this._subscribeUpdated();
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        void this._unsubscribeUpdated();
        this._removePopoverDismiss();
        this._remotesSortable?.destroy();
        this._remotesSortable = null;
        this._signalsSortable?.destroy();
        this._signalsSortable = null;
        this._signalsSortableContainer = null;
        if (this._pendingRemotesSave !== null) clearTimeout(this._pendingRemotesSave);
        if (this._pendingSignalsSave !== null) clearTimeout(this._pendingSignalsSave);
        if (this._toastTimer !== null) clearTimeout(this._toastTimer);
    }

    protected updated(changed: PropertyValues): void {
        super.updated(changed);
        if (changed.has("_editingDeviceId") && this._editingDeviceId) {
            const input = this.shadowRoot?.querySelector<HTMLInputElement>(".rename-input");
            input?.focus();
            input?.select();
        }
        this._syncSortables();
        this._consumePending();
    }

    private _syncSortables(): void {
        const remotes = this.renderRoot.querySelector(".device-list") as HTMLElement | null;
        if (remotes && !this._remotesSortable) {
            this._attachRemotesSortable(remotes);
        } else if (!remotes && this._remotesSortable) {
            this._remotesSortable.destroy();
            this._remotesSortable = null;
        }

        const sig = this.renderRoot.querySelector(".signal-list") as HTMLElement | null;
        const canDrag = !!this._expandedDevice;
        if (
            sig &&
            canDrag &&
            (!this._signalsSortable || this._signalsSortableContainer !== sig)
        ) {
            this._signalsSortable?.destroy();
            this._attachSignalsSortable(sig);
        } else if ((!sig || !canDrag) && this._signalsSortable) {
            this._signalsSortable.destroy();
            this._signalsSortable = null;
            this._signalsSortableContainer = null;
        }
    }

    private _attachRemotesSortable(container: HTMLElement): void {
        this._remotesSortable = Sortable.create(container, {
            handle: ".remote-handle",
            animation: 150,
            ghostClass: "sortable-ghost",
            onEnd: (e) => {
                const { oldIndex, newIndex } = e;
                if (
                    oldIndex === undefined ||
                    newIndex === undefined ||
                    oldIndex === newIndex
                ) {
                    return;
                }
                const devices = [...this._devices];
                const [moved] = devices.splice(oldIndex, 1);
                devices.splice(newIndex, 0, moved);
                this._devices = devices;
                this._remotesSortable?.destroy();
                this._remotesSortable = null;
                this._purgeChildren(container, "ha-card");
                this._remotesVersion++;
                this._scheduleRemotesSave(devices.map((d) => d.id));
            },
        });
    }

    private _attachSignalsSortable(container: HTMLElement): void {
        if (!this._expandedDevice) return;
        this._signalsSortableContainer = container;
        this._signalsSortable = Sortable.create(container, {
            handle: ".signal-grip",
            animation: 150,
            ghostClass: "sortable-ghost",
            onEnd: (e) => {
                const { oldIndex, newIndex } = e;
                if (
                    oldIndex === undefined ||
                    newIndex === undefined ||
                    oldIndex === newIndex
                ) {
                    return;
                }
                const dev = this._expandedDevice;
                if (!dev) return;
                const signals = [...dev.signals];
                const [moved] = signals.splice(oldIndex, 1);
                signals.splice(newIndex, 0, moved);
                this._expandedDevice = { ...dev, signals };
                this._signalsSortable?.destroy();
                this._signalsSortable = null;
                this._signalsSortableContainer = null;
                this._purgeChildren(container, ".signal-row");
                this._signalsVersion++;
                this._scheduleSignalsSave(
                    dev.id,
                    signals.map((s) => s.id),
                );
            },
        });
    }

    private _purgeChildren(container: HTMLElement, selector: string): void {
        for (const el of Array.from(container.querySelectorAll(selector))) {
            el.remove();
        }
    }

    private _scheduleRemotesSave(deviceIds: string[]): void {
        if (this._pendingRemotesSave !== null) clearTimeout(this._pendingRemotesSave);
        this._pendingRemotesSave = window.setTimeout(async () => {
            this._pendingRemotesSave = null;
            try {
                await this.api.reorderUnknownDevices("plucked", deviceIds);
            } catch (err) {
                this._error = `Reorder failed: ${(err as Error).message}`;
                await this._load();
            }
        }, REORDER_DEBOUNCE_MS);
    }

    private _scheduleSignalsSave(deviceId: string, signalIds: string[]): void {
        if (this._pendingSignalsSave !== null) clearTimeout(this._pendingSignalsSave);
        this._pendingSignalsSave = window.setTimeout(async () => {
            this._pendingSignalsSave = null;
            try {
                await this.api.reorderUnknownSignals(deviceId, signalIds);
            } catch (err) {
                this._error = `Reorder failed: ${(err as Error).message}`;
                await this._refreshExpanded();
            }
        }, REORDER_DEBOUNCE_MS);
    }

    private async _load(): Promise<void> {
        this._loading = true;
        try {
            const [unknowns, hairDevs, triggers, vendors, learned] = await Promise.all([
                this.api.getUnknownDevices({
                    include_dismissed: false,
                    min_hits: 0,
                    source: "plucked",
                }),
                this.api.listDevices(),
                this.api.listTriggers(),
                this.api.listPluckVendors().catch(() => ({ vendors: [] })),
                this.api
                    .listLearnedStores()
                    .catch(() => ({ stores: [], sources: [] })),
            ]);
            this._devices = unknowns;
            this._hairDevices = hairDevs;
            this._triggers = triggers;
            this._vendorIntegration = this._mapIntegrations(vendors.vendors);
            this._vendors = vendors.vendors;
            this._stores = learned.stores ?? [];
            this._pluckSources = learned.sources ?? [];
            this._error = null;
            this.api
                .listReceivers()
                .then((r) => {
                    this._receivers = r;
                })
                .catch(() => {
                    this._receivers = [];
                });
        } catch (err) {
            this._error = `Failed to load: ${(err as Error).message}`;
        } finally {
            this._loading = false;
        }
    }

    private _mapIntegrations(vendors: PluckVendor[]): Record<string, string> {
        const map: Record<string, string> = {};
        for (const v of vendors) {
            for (const b of v.blasters) {
                map[b.entity_id] = v.integration;
            }
        }
        return map;
    }

    private async _refreshExpanded(): Promise<void> {
        if (!this._expandedId) return;
        try {
            this._expandedDevice = await this.api.getUnknownDevice(this._expandedId);
        } catch {
            this._expandedId = null;
            this._expandedDevice = null;
        }
    }

    // --- Ghosts (1.5.0) ---

    private get _ghosts(): PluckGhost[] {
        return buildGhosts(this._stores, this._vendors, this._pluckSources);
    }

    private _showToast(text: string): void {
        this._toast = text;
        if (this._toastTimer !== null) clearTimeout(this._toastTimer);
        this._toastTimer = window.setTimeout(() => {
            this._toast = null;
            this._toastTimer = null;
        }, BOTTOM_TOAST_MS);
    }

    private _setGhostError(key: string, message: string | null): void {
        const next = { ...this._ghostErrors };
        if (message) next[key] = message;
        else delete next[key];
        this._ghostErrors = next;
    }

    /** Reload, then put these remotes at the top of the plucked list.
     *  New remotes land at the top. The order is
     *  saved through the same door a drag uses. */
    private async _landAtTop(ids: string[]): Promise<void> {
        await this._load();
        if (ids.length === 0) return;
        const order = idsToTop(
            this._devices.map((d) => d.id),
            ids,
        );
        if (order.join() === this._devices.map((d) => d.id).join()) return;
        const byId = new Map(this._devices.map((d) => [d.id, d]));
        this._devices = order
            .map((id) => byId.get(id))
            .filter((d): d is UnknownDeviceSummary => d !== undefined);
        this._remotesVersion++;
        try {
            await this.api.reorderUnknownDevices("plucked", order);
        } catch (err) {
            this._error = `Reorder failed: ${(err as Error).message}`;
            await this._load();
        }
    }

    /** A store ghost: the whole tile is the click. A busy ghost ignores
     *  further clicks until its own pluck resolves; the server also
     *  answers a repeat with "already present", so nothing doubles. */
    private async _pluckGhost(g: PluckGhost): Promise<void> {
        if (g.kind !== "store" || !g.storeId || this._ghostBusy === g.key) return;
        this._ghostBusy = g.key;
        this._setGhostError(g.key, null);
        try {
            const summary = await this.api.importLearnedStore(g.storeId, g.subdevice);
            this._showToast(landingSentence(summary, t, tp));
            await this._landAtTop(summary.device_ids ?? []);
        } catch (err) {
            this._setGhostError(g.key, (err as Error).message);
        } finally {
            if (this._ghostBusy === g.key) this._ghostBusy = null;
        }
    }

    private _onGhostKey(g: PluckGhost, e: KeyboardEvent): void {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        if (g.kind === "store") void this._pluckGhost(g);
        else if (g.kind === "tweezer") this._toggleTweezer(g);
    }

    private _toggleTweezer(g: PluckGhost): void {
        if (this._openTweezer === g.key) {
            this._openTweezer = null;
            return;
        }
        this._openTweezer = g.key;
        this._twAppliance = "";
        this._twCommand = "";
        this._setGhostError(g.key, null);
        void this.updateComplete.then(() =>
            this.renderRoot
                .querySelector<HTMLInputElement>(".pk-open .pk-appliance")
                ?.focus(),
        );
    }

    /**
     * A tweezer ghost's Pluck (or Enter). The order is the point: run
     * the command first, and only when codes came back create the
     * remote and its signals. Creating the remote first would leave an
     * empty "blaster: appliance" behind every time a first command
     * failed. Every code that came back is kept, under its suggested
     * alias; a signal that isn't wanted is deleted on the remote.
     */
    private async _runTweezer(g: PluckGhost): Promise<void> {
        if (g.kind !== "tweezer" || !g.entityId || this._ghostBusy === g.key) return;
        const appliance = this._twAppliance.trim();
        const command = this._twCommand.trim();
        if (!appliance) {
            this._setGhostError(g.key, t("pluckdlg.appliance_required"));
            return;
        }
        if (!command) {
            this._setGhostError(g.key, t("assign.command_required"));
            return;
        }
        this._ghostBusy = g.key;
        this._setGhostError(g.key, null);
        try {
            const result = await this.api.runPluck({
                integration: g.integration,
                vendor_entity_id: g.entityId,
                appliance,
                command_name: command,
            });
            if (result.error) {
                this._setGhostError(g.key, result.message ?? t("pluckdlg.pluck_failed"));
                return;
            }
            const caps = result.signals ?? [];
            if (caps.length === 0) {
                this._setGhostError(g.key, t("pluckdlg.no_response"));
                return;
            }
            const device = await this.api.createPluckedBlaster({
                vendor_entity_id: g.entityId,
                appliance,
                name: tweezerRemoteName(g.blasterName ?? g.name, appliance),
            });
            for (const cap of caps) {
                await this.api.createPluckedSignal({
                    device_id: device.id,
                    pronto: cap.code ?? "",
                    command_name: cap.plucked_command_name,
                    alias: cap.suggested_alias,
                });
            }
            this._openTweezer = null;
            await this._landAtTop([device.id]);
            this._expandedId = device.id;
            await this._refreshExpanded();
        } catch (err) {
            this._setGhostError(g.key, (err as Error).message);
        } finally {
            if (this._ghostBusy === g.key) this._ghostBusy = null;
        }
    }

    private _onTweezerKey(g: PluckGhost, e: KeyboardEvent): void {
        e.stopPropagation();
        if (e.key === "Enter") {
            e.preventDefault();
            void this._runTweezer(g);
        } else if (e.key === "Escape") {
            this._openTweezer = null;
        }
    }

    /**
     * The Devices tab's "open in Plucker" for a blaster that replays by
     * name: open its tweezer ghost and bring it into view. It used to
     * preselect that blaster in the Add Blaster dialog, which is gone.
     * Acted on once per request, when the ghosts first include it.
     */
    private _consumePending(): void {
        const entity = this.pendingEntity;
        if (!entity) {
            // Cleared by the panel once handled, so the same blaster can
            // be asked for again later.
            this._pendingHandled = "";
            return;
        }
        if (entity === this._pendingHandled || this._loading) return;
        const g = this._ghosts.find(
            (x) => x.kind === "tweezer" && x.entityId === entity,
        );
        this._pendingHandled = entity;
        this.dispatchEvent(
            new CustomEvent("plucker-pending-consumed", {
                bubbles: true,
                composed: true,
            }),
        );
        if (!g) return;
        this._toggleTweezer(g);
        void this.updateComplete.then(() =>
            this.renderRoot
                .querySelector(".pk-open")
                ?.scrollIntoView({ block: "center", behavior: "smooth" }),
        );
    }

    private _openPluckSignal(device: UnknownDevice, e: Event): void {
        e.stopPropagation();
        const integration = device.vendor_entity_id
            ? (this._vendorIntegration[device.vendor_entity_id] ?? "")
            : "";
        if (!integration) {
            this._error =
                t("pluck.vendor_unavailable");
            return;
        }
        this._pluckDialog = { device, integration };
    }

    private async _onSignalsCreated(): Promise<void> {
        this._pluckDialog = null;
        await this._refreshExpanded();
        await this._load();
    }

    private _openEditSignal(deviceId: string, sig: UnknownSignal, e: Event): void {
        e.stopPropagation();
        this._editSignal = { deviceId, signal: sig };
    }

    private async _onSignalEdited(): Promise<void> {
        this._editSignal = null;
        await this._refreshExpanded();
        await this._load();
    }

    private _openDeleteRemote(device: UnknownDeviceSummary): void {
        this._deleteRemoteId = device.id;
        this._deleteRemoteLabel = device.label || "this blaster";
        this._deleteRemoteCount = device.signal_count;
    }

    private async _confirmDeleteRemote(): Promise<void> {
        const id = this._deleteRemoteId;
        this._deleteRemoteId = null;
        if (!id) return;
        try {
            await this.api.deletePluckedBlaster(id);
            if (this._expandedId === id) {
                this._expandedId = null;
                this._expandedDevice = null;
            }
            await this._load();
        } catch (err) {
            this._error = `Delete failed: ${(err as Error).message}`;
        }
    }

    private async _doClearAll(): Promise<void> {
        this._confirmClearAll = false;
        try {
            await this.api.clearUnknowns("plucked");
            this._devices = [];
            this._expandedId = null;
            this._expandedDevice = null;
        } catch (err) {
            this._error = `Clear failed: ${(err as Error).message}`;
        }
    }

    // --- Alias / rename ---

    /** Pin a plucked signal to raw replay, or unpin it.
     *
     * The same control the Clipper carries, and it matters more here:
     * a store pluck WASHES what it can, re-encoding a decoded code from
     * canonical timings, and a receiver that only ever liked the
     * original capture needs somewhere to say so. Without the pill
     * there was no way to say it, on rows HAIR had just re-encoded.
     */
    private async _onToggleBypass(
        deviceId: string,
        signalId: string,
        bypass: boolean,
    ): Promise<void> {
        try {
            await this.api.setSignalTxForceRaw(deviceId, signalId, bypass);
            await this._refreshExpanded();
        } catch (err: any) {
            this._error = err?.message ?? String(err);
        }
    }

    private _onAliasChanged(e: CustomEvent<{ id: string; alias: string }>): void {
        const { id, alias } = e.detail;
        if (!this._expandedDevice) return;
        this._expandedDevice = {
            ...this._expandedDevice,
            signals: this._expandedDevice.signals.map((s) =>
                s.id === id ? { ...s, alias } : s,
            ),
        };
    }

    private _startRename(d: UnknownDeviceSummary, e: Event): void {
        e.stopPropagation();
        this._editingDeviceId = d.id;
        this._editLabel = d.label ?? "";
    }

    private async _commitRename(deviceId: string): Promise<void> {
        const label = this._editLabel.trim();
        this._editingDeviceId = null;
        try {
            const result = await this.api.renameUnknown(deviceId, label);
            const idx = this._devices.findIndex((d) => d.id === deviceId);
            if (idx >= 0) {
                const copy = [...this._devices];
                copy[idx] = { ...copy[idx], label: result.label };
                this._devices = copy;
            }
        } catch (err) {
            this._error = `Rename failed: ${(err as Error).message}`;
        }
    }

    private _onRenameKeydown(deviceId: string, e: KeyboardEvent): void {
        if (e.key === "Enter") {
            void this._commitRename(deviceId);
        } else if (e.key === "Escape") {
            this._editingDeviceId = null;
        }
    }

    // --- Assign / Delete / Test / Trigger (reuse shared dialogs) ---

    private _openAssign(
        deviceId: string,
        signal: UnknownSignal,
        label?: string | null,
    ): void {
        this._assignSignal = { deviceId, signal, label: label ?? null };
    }

    /** Assign-button click router (v0.6.6, mirrors the Trigger flow):
     * zero assignments opens the Assign dialog directly; 1+ shows the
     * assigned popover with "+ new assignment" and click-through rows. */
    private _onAssignClick(
        deviceId: string,
        signal: UnknownSignal,
        label: string | null | undefined,
        ev?: Event,
    ): void {
        if (!signal.assigned_to?.length) {
            this._openAssign(deviceId, signal, label);
            return;
        }
        const btn = ev?.currentTarget as HTMLElement | undefined;
        const rect = btn?.getBoundingClientRect();
        this._assignedPopover = {
            deviceId,
            signal,
            label: label ?? null,
            top: rect ? rect.bottom + 4 : 120,
            left: rect ? Math.max(8, rect.right - 220) : 120,
        };
        this._installPopoverDismiss();
    }

    private _closeAssignedPopover(): void {
        this._assignedPopover = null;
        this._removePopoverDismiss();
    }

    private _onAssignedPopoverCreateNew(): void {
        const p = this._assignedPopover;
        this._closeAssignedPopover();
        if (p) this._openAssign(p.deviceId, p.signal, p.label);
    }

    private _onAssignedPopoverOpen(ev: CustomEvent): void {
        const a = ev.detail as SignalAssignment | undefined;
        this._closeAssignedPopover();
        if (!a) return;
        this.dispatchEvent(
            new CustomEvent("navigate-device", {
                detail: a.device_id,
                bubbles: true,
                composed: true,
            }),
        );
    }

    private async _onSignalAssigned(_ev: CustomEvent<AssignResult>): Promise<void> {
        this._assignSignal = null;
        await this._load();
        await this._refreshExpanded();
    }

    /**
     * ADOPT DEVICE (owner ask 2026-07-28), identical to the Sniffer's
     * and Clipper's conversion: the promote chip and the linked-count
     * chip collapse into one green button at the row's right edge,
     * wearing the count-dot convention. Zero linked devices opens the
     * promote dialog directly (the old name-first gate goes with the
     * chip; the dialog asks for a name anyway); one or more opens the
     * shared action-popover with "+ new device" plus one navigable
     * row per device.
     */
    private _onAdoptClick(d: UnknownDeviceSummary, e: Event): void {
        e.stopPropagation();
        if (!d.linked_devices?.length) {
            this._forkTarget = d;
            return;
        }
        this._toggleLinkedPopover(d.id, e);
    }

    private _onForkUseDevice(): void {
        const d = this._forkTarget;
        this._forkTarget = null;
        if (!d) return;
        this._promoteTarget = d;
        this._pinLinkCandidate = singleOppositeLink(
            d.linked_devices,
            "remote",
        );
    }

    private _onForkUseRemote(): void {
        const d = this._forkTarget;
        this._forkTarget = null;
        if (!d) return;
        this._promoteRemoteTarget = {
            sourceUnknownId: d.id,
            suggestedName: d.label ?? "",
            previewCount: d.signal_count,
            medium: unknownKind(d.medium),
        };
        this._pinLinkCandidate = singleOppositeLink(
            d.linked_devices,
            "device",
        );
    }

    private async _onRemotePromoted(
        e: CustomEvent<TriggerRemoteInfo>,
    ): Promise<void> {
        this._promoteRemoteTarget = null;
        const link = this._pinLinkCandidate;
        this._pinLinkCandidate = null;
        if (PINNING_UI_ENABLED && link?.kind === "device" && e.detail) {
            this._pinPromptTarget = {
                remoteId: e.detail.id,
                remoteName: e.detail.name,
                deviceId: link.device_id,
                deviceName: link.device_name,
            };
        }
        await this._load();
    }

    private _toggleLinkedPopover(deviceId: string, e: Event): void {
        e.stopPropagation();
        if (this._linkedPopoverId === deviceId) {
            this._linkedPopoverId = null;
            return;
        }
        const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
        // Right-aligned under the Adopt button (the anchor sits at the
        // row's right edge), mirroring the Assign popover's math.
        this._linkedPopoverPos = {
            top: rect.bottom + 6,
            left: Math.max(8, rect.right - 220),
        };
        this._linkedPopoverId = deviceId;
    }

    private _renderLinkedPopover() {
        if (!this._linkedPopoverId) return "";
        const d = this._devices.find(
            (dev) => dev.id === this._linkedPopoverId,
        );
        const linked = d?.linked_devices ?? [];
        if (!d || linked.length === 0) return "";
        return html`<div
                class="linked-scrim"
                @click=${() => (this._linkedPopoverId = null)}
            ></div>
            <div
                class="action-popover"
                style="top: ${this._linkedPopoverPos.top}px; left: ${this
                    ._linkedPopoverPos.left}px;"
            >
                <div class="popover-header">
                    ${tp("sniffer.linked", linked.length)}
                </div>
                <button
                    class="popover-item accent"
                    @click=${(e: Event) => {
                        e.stopPropagation();
                        this._linkedPopoverId = null;
                        this._forkTarget = d;
                    }}
                >
                    <span>${t("wigs.linked_new")}</span>
                </button>
                <div class="popover-divider"></div>
                ${linked.map(
                    (entry) => html`<button
                        class="popover-item"
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._linkedPopoverId = null;
                            this._navigateToDevice(
                                entry.kind === "device"
                                    ? entry.device_id
                                    : entry.remote_id,
                            );
                        }}
                    >
                        <span class="popover-kind-badge kind-${entry.kind}"
                            >${entry.kind === "device"
                                ? t("common.kind_device")
                                : t("common.kind_remote")}</span
                        >
                        <span class="popover-name"
                            >${entry.kind === "device"
                                ? entry.device_name
                                : entry.remote_name}</span
                        >
                        <ha-svg-icon
                            class="linked-chevron"
                            .path=${"M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z"}
                        ></ha-svg-icon>
                    </button>`,
                )}
            </div>`;
    }

    private _navigateToDevice(deviceId: string): void {
        this.dispatchEvent(
            new CustomEvent("navigate-device", {
                detail: deviceId,
                bubbles: true,
                composed: true,
            }),
        );
    }

    private async _onDevicePromoted(
        e: CustomEvent<IRDevice>,
    ): Promise<void> {
        this._promoteTarget = null;
        const link = this._pinLinkCandidate;
        this._pinLinkCandidate = null;
        if (PINNING_UI_ENABLED && link?.kind === "remote" && e.detail) {
            this._pinPromptTarget = {
                remoteId: link.remote_id,
                remoteName: link.remote_name,
                deviceId: e.detail.id,
                deviceName: e.detail.name,
            };
        }
        await this._load();
    }

    private _openDelete(deviceId: string, signal: UnknownSignal): void {
        this._deleteSignal = { deviceId, signal };
    }

    private async _confirmDelete(): Promise<void> {
        if (!this._deleteSignal) return;
        const { deviceId, signal } = this._deleteSignal;
        this._deleteSignal = null;
        try {
            await this.api.deleteSignal(deviceId, signal.id);
            await this._load();
            await this._refreshExpanded();
        } catch (err) {
            this._error = `Delete failed: ${(err as Error).message}`;
        }
    }

    private _openTestDialog(signal: UnknownSignal): void {
        this._testDialog = { signal };
    }

    /** The name a transmitter goes by in Home Assistant. */
    private _emitterName(entityId: string): string {
        const name = this.hass?.states?.[entityId]?.attributes?.friendly_name;
        return typeof name === "string" && name ? name : entityId;
    }

    private async _sendTest(e: CustomEvent): Promise<void> {
        if (!this._testDialog) return;
        const { signal } = this._testDialog;
        const emitters = e.detail.emitters as string[];
        if (emitters.length === 0) return;
        this._testingSignalId = signal.id;
        this._testResult = null;
        this._testDialog = null;
        try {
            const results = await Promise.allSettled(
                emitters.map((eid) => this.api.testSignal(signal.id, eid)),
            );
            const sent = results.filter(
                (r) => r.status === "fulfilled" && r.value.sent,
            ).length;
            const total = emitters.length;
            // A refusal (a rolling code, a band the transmitter can't
            // reach) is said at the bottom of the panel, naming the
            // transmitter, as on the Clipper; the row keeps its Test.
            const band = signal.medium === "rf" && signal.rf_frequency_hz
                ? bandLabel(signal.rf_frequency_hz)
                : null;
            const refused = results
                .map((r, i) =>
                    r.status === "rejected"
                        ? testRefusal(r.reason, this._emitterName(emitters[i]), band)
                        : null,
                )
                .find((m) => m !== null);
            const at = substitutedHz(results);
            if (refused) {
                this._showToast(refused);
                this._testingSignalId = null;
                return;
            } else if (at !== null && sent > 0) {
                this._testResult = t("mirror.sent_at", { band: bandNumber(at) });
            } else if (sent === total) {
                this._testResult = total === 1 ? t("mirror.sent") : t("mirror.sent_all_n", { sent, total });
            } else if (sent === 0) {
                this._testResult = t("mirror.failed");
            } else {
                this._testResult = `Sent (${sent}/${total})`;
            }
        } catch {
            this._testResult = "Error";
        }
        setTimeout(() => {
            this._testResult = null;
            this._testingSignalId = null;
        }, 3000);
    }

    /** Identity-aware trigger matching (v0.5.8): fingerprint + byte_hash. */
    private _hasTrigger(signal: UnknownSignal): boolean {
        return this._triggers.some((t) => triggerMatchesSignal(t, signal));
    }

    private _triggerCountFor(signal: UnknownSignal): number {
        return this._triggers.filter((t) => triggerMatchesSignal(t, signal))
            .length;
    }

    private _openTriggerDialog(
        deviceId: string,
        signal: UnknownSignal,
        ev?: Event,
    ): void {
        const matches = this._triggers.filter((t) =>
            triggerMatchesSignal(t, signal),
        );
        if (matches.length === 0) {
            this._triggerDialog = { signal, deviceId };
            return;
        }
        const btn = ev?.currentTarget as HTMLElement | undefined;
        const rect = btn?.getBoundingClientRect();
        this._triggerPopover = {
            deviceId,
            signal,
            top: rect ? rect.bottom + 4 : 120,
            left: rect ? Math.max(8, rect.right - 220) : 120,
        };
        this._installPopoverDismiss();
    }

    private _closeTriggerPopover(): void {
        this._triggerPopover = null;
        this._removePopoverDismiss();
    }

    private _onPopoverCreateNew(): void {
        const p = this._triggerPopover;
        this._closeTriggerPopover();
        if (p) this._triggerDialog = { signal: p.signal, deviceId: p.deviceId };
    }

    private _onPopoverEditTrigger(ev: CustomEvent): void {
        const t = ev.detail as IRTrigger | undefined;
        this._closeTriggerPopover();
        if (t) this._triggerEditDialog = t;
    }

    private _onDocClickForPopover = (ev: Event): void => {
        const path = ev.composedPath();
        const trig = this.shadowRoot?.querySelector("ir-trigger-popover");
        const asgn = this.shadowRoot?.querySelector("ir-assigned-popover");
        if ((trig && path.includes(trig)) || (asgn && path.includes(asgn))) {
            return;
        }
        this._closeTriggerPopover();
        this._closeAssignedPopover();
    };

    private _onScrollForPopover = (): void => {
        this._closeTriggerPopover();
        this._closeAssignedPopover();
    };

    private _installPopoverDismiss(): void {
        setTimeout(() => {
            document.addEventListener("click", this._onDocClickForPopover, true);
            window.addEventListener("scroll", this._onScrollForPopover, true);
        }, 0);
    }

    private _removePopoverDismiss(): void {
        document.removeEventListener("click", this._onDocClickForPopover, true);
        window.removeEventListener("scroll", this._onScrollForPopover, true);
    }

    private async _subscribeUpdated(): Promise<void> {
        try {
            this._unsubUpdated = await this.api.subscribeSignalUpdated(() => {
                void this._refreshAfterSignalUpdate();
            });
        } catch {
            // Non-fatal.
        }
    }

    private async _unsubscribeUpdated(): Promise<void> {
        if (this._unsubUpdated) {
            await this._unsubUpdated();
            this._unsubUpdated = null;
        }
    }

    private async _refreshAfterSignalUpdate(): Promise<void> {
        try {
            this._triggers = await this.api.listTriggers();
        } catch {
            // Non-fatal.
        }
        if (this._expandedId) {
            try {
                this._expandedDevice = await this.api.getUnknownDevice(
                    this._expandedId,
                );
            } catch {
                // Non-fatal.
            }
        }
    }

    private _closeTriggerDialog(): void {
        this._triggerDialog = null;
        this._triggerEditDialog = null;
    }

    private _requestDeleteTrigger(triggerId: string): void {
        this._confirmDeleteTriggerId = triggerId;
    }

    private async _doDeleteTrigger(): Promise<void> {
        if (!this._confirmDeleteTriggerId) return;
        const id = this._confirmDeleteTriggerId;
        this._confirmDeleteTriggerId = null;
        this._triggerEditDialog = null;
        try {
            await this.api.deleteTrigger(id);
            this._triggers = await this.api.listTriggers();
        } catch {
            // Non-fatal.
        }
    }

    private async _onTriggerSaved(): Promise<void> {
        this._triggerDialog = null;
        this._triggerEditDialog = null;
        try {
            this._triggers = await this.api.listTriggers();
        } catch {
            // Non-fatal.
        }
    }

    private async _toggleExpand(deviceId: string): Promise<void> {
        if (this._expandedId === deviceId) {
            this._expandedId = null;
            this._expandedDevice = null;
            return;
        }
        this._expandedId = deviceId;
        await this._refreshExpanded();
    }

    // --- Render ---

    /** What an empty Plucker says for itself.
     *
     *  The tab renders always now, so this card is the feature's front
     *  door for anybody who has nothing to pluck -- and there are three
     *  ways to arrive at it: a Broadlink that never learned a code, a
     *  replay vendor with no IR appliances set up, or no pluckable
     *  integration at all. One block per source answers all three,
     *  because each says what that source reads.
     *
     *  LAYOUT (owner ruling 2026-08-27, off the live screenshots): the
     *  whole card is centered to match its own headline and footer, and
     *  each source is a BLOCK -- the provider's display name as a small
     *  label above, the body centered beneath, no colon anywhere. The
     *  name comes from the sources payload rather than the string, so
     *  the sentence reads as a sentence in every language and the brand
     *  is never said twice.
     *
     *  No buttons, no error styling, and no line telling anybody what
     *  to do next: an empty Plucker is a normal condition, the card
     *  reads calm, and every line ends on a fact.
     */
    private _renderEmpty() {
        const blocks = pluckEmptyBlocks(this._pluckSources, t, "tab");
        return html`
            <ha-card class="empty">
                <ha-svg-icon class="empty-icon" .path=${ICON_PLUCK}></ha-svg-icon>
                <p class="empty-lead">${t("pluck.empty.headline")}</p>
                ${blocks.map(
                    (block) => html`
                        <div class="empty-source">
                            <div class="empty-source-name">${block.name}</div>
                            <p class="empty-source-body">${block.body}</p>
                        </div>
                    `,
                )}
                <p class="hint">${t("pluck.empty.footer")}</p>
            </ha-card>
        `;
    }

    render() {
        const count = this._devices.length;
        const ghosts = this._loading ? [] : this._ghosts;
        return html`
            <div class="toolbar">
                <div class="toolbar-title-group">
                    <span class="toolbar-title">
                        <ha-svg-icon .path=${ICON_PLUCK}></ha-svg-icon>
                        ${t("pluck.title")}
                        ${!this._loading
                            ? html`<span class="toolbar-count"
                                  >(${tp("pluckstore.n_remotes", count)})</span
                              ><span class="toolbar-tagline"
                                  ><span class="toolbar-dash">- </span>${t("panel.tagline.plucker")}</span
                              >`
                            : ""}
                    </span>
                </div>
            </div>

            ${this._error
                ? html`<ha-alert alert-type="error">${this._error}</ha-alert>`
                : ""}

            ${this._loading
                ? html`<div class="loading">${t("common.loading_plain")}</div>`
                : count === 0 && ghosts.length === 0
                  ? this._renderEmpty()
                  : html`
                        ${count > 0
                            ? html`<div class="device-list">
                                  ${keyed(
                                      this._remotesVersion,
                                      repeat(
                                          this._devices,
                                          (d) => d.id,
                                          (d) => this._renderDevice(d),
                                      ),
                                  )}
                              </div>`
                            : ""}
                        ${count > 0
                            ? html`<div class="clear-all-row">
                                  <button
                                      class="action-btn delete-btn"
                                      title=${t("pluck.clear_all_title")}
                                      @click=${() => (this._confirmClearAll = true)}
                                  >
                                      ${t("sniffer.clear_all")}
                                  </button>
                              </div>`
                            : ""}
                        ${this._renderGhosts(ghosts)}
                    `}


            ${this._toast
                ? html`<div class="bottom-toast" role="status">${this._toast}</div>`
                : ""}

            ${this._renderDialogs()}
        `;
    }

    /**
     * Everything that could still be plucked, under the plucked remotes
     * (and their Clear All, which only ever removes plucked ones) and
     * outside their sortable list, so a drag never counts a ghost. No
     * label: the faded look says what they are.
     */
    private _renderGhosts(ghosts: PluckGhost[]) {
        if (ghosts.length === 0) return "";
        return html`
            <div class="ghost-list">
                ${repeat(
                    ghosts,
                    (g) => g.key,
                    (g) => this._renderGhost(g),
                )}
            </div>
        `;
    }

    private _renderGhost(g: PluckGhost) {
        const busy = this._ghostBusy === g.key;
        const error = this._ghostErrors[g.key];
        if (g.kind === "tweezer" && this._openTweezer === g.key) {
            return this._renderOpenTweezer(g, busy, error);
        }
        const disabled = g.kind === "disabled";
        const glyph =
            g.kind === "tweezer" ? ICON_PLUCK : disabled ? ICON_ALERT : ICON_TRAY_DOWN;
        const title = disabled
            ? this._reasonText(g)
            : g.kind === "tweezer"
              ? t("pluck.ghost.tweezer_open_title")
              : t("pluckstore.action.aria", { name: g.name });
        const hint = disabled
            ? html`<span class="gt-tile-hint pk-reason">${this._reasonText(g)}</span>`
            : g.kind === "tweezer"
              ? html`<span class="gt-tile-hint">${t("pluck.ghost.tweezer_hint")}</span>`
              : html`<span class="gt-tile-hint"
                    >${tp("pluckstore.n_codes", g.codes ?? 0)}</span
                >`;
        const source =
            g.kind === "tweezer"
                ? t("pluck.ghost.by_name", { source: g.source })
                : g.source;
        return html`
            <div
                class="gt-tile gt-tile-compact pk ${disabled ? "pk-disabled" : ""} ${busy
                    ? "gt-busy"
                    : ""}"
                role=${disabled ? "group" : "button"}
                tabindex=${disabled ? "-1" : "0"}
                aria-disabled=${disabled ? "true" : "false"}
                aria-busy=${busy ? "true" : "false"}
                title=${title}
                @click=${() =>
                    g.kind === "store"
                        ? void this._pluckGhost(g)
                        : g.kind === "tweezer"
                          ? this._toggleTweezer(g)
                          : undefined}
                @keydown=${(e: KeyboardEvent) => this._onGhostKey(g, e)}
            >
                ${busy
                    ? html`<span class="gt-spinner pk-glyph-spin" aria-hidden="true"></span>`
                    : html`<ha-svg-icon class="pk-glyph" .path=${glyph}></ha-svg-icon>`}
                <span class="gt-tile-title pk-name">${g.name}</span>
                ${busy
                    ? html`<span class="gt-tile-hint">${t("pluckdlg.plucking")}</span>`
                    : hint}
                <span class="gt-tile-hint pk-source">${source}</span>
                ${error ? html`<span class="pk-error">${error}</span>` : ""}
                ${disabled
                    ? ""
                    : html`<span class="gt-buttons pk-plus" aria-hidden="true"
                          ><span class="gt-btn gt-add"
                              ><svg viewBox="0 0 24 24">
                                  <line x1="12" y1="5" x2="12" y2="19"></line>
                                  <line x1="5" y1="12" x2="19" y2="12"></line></svg></span
                      ></span>`}
            </div>
        `;
    }

    /** The tweezer ghost, opened in place: Appliance and Command in the
     *  header, Pluck beside them (Enter does the same), and the signals
     *  list underneath, empty until the first code makes the remote. */
    private _renderOpenTweezer(g: PluckGhost, busy: boolean, error: string | undefined) {
        const name = tweezerRemoteName(g.blasterName ?? g.name, this._twAppliance);
        return html`
            <div class="gt-tile gt-tile-compact pk pk-open" role="group" aria-label=${g.name}>
                <div class="pk-row">
                    <ha-svg-icon
                        class="pk-glyph pk-close"
                        .path=${ICON_PLUCK}
                        title=${t("sniffer.collapse")}
                        @click=${() => (this._openTweezer = null)}
                    ></ha-svg-icon>
                    <span
                        class="gt-tile-title pk-name pk-close"
                        title=${t("sniffer.collapse")}
                        @click=${() => (this._openTweezer = null)}
                        >${g.name}</span
                    >
                    <span class="pk-fields">
                        <label>
                            <span>${t("pluckdlg.appliance")}</span>
                            <input
                                class="rename-input pk-appliance"
                                type="text"
                                .value=${this._twAppliance}
                                placeholder=${t("pluckdlg.appliance_placeholder")}
                                title=${g.applianceLabel || t("pluckdlg.appliance")}
                                ?disabled=${busy}
                                @input=${(e: Event) =>
                                    (this._twAppliance = (e.target as HTMLInputElement).value)}
                                @keydown=${(e: KeyboardEvent) => this._onTweezerKey(g, e)}
                            />
                        </label>
                        <label>
                            <span>${t("assign.command_name")}</span>
                            <input
                                class="rename-input pk-command"
                                type="text"
                                .value=${this._twCommand}
                                placeholder=${t("pluckdlg.command_placeholder")}
                                title=${t("pluckdlg.command_help")}
                                ?disabled=${busy}
                                @input=${(e: Event) =>
                                    (this._twCommand = (e.target as HTMLInputElement).value)}
                                @keydown=${(e: KeyboardEvent) => this._onTweezerKey(g, e)}
                            />
                        </label>
                    </span>
                    <span class="gt-tile-hint pk-source"
                        >${t("pluck.ghost.by_name", { source: g.source })}</span
                    >
                    <button
                        class="action-btn create-btn pk-go"
                        ?disabled=${busy}
                        @click=${() => void this._runTweezer(g)}
                    >
                        ${busy ? t("pluckdlg.plucking") : t("pluckdlg.pluck")}
                    </button>
                </div>
                <div class="expanded pk-body">
                    <div class="signal-header">
                        <span>${t("sniffer.signals_head", { count: 0 })}</span>
                    </div>
                    ${error
                        ? html`<div class="pk-error pk-error-block">${error}</div>`
                        : ""}
                    <div class="no-signals-row">
                        <span class="no-signals"
                            >${t("pluck.ghost.tweezer_empty", { name })}</span
                        >
                    </div>
                    ${g.applianceHelp
                        ? html`<div class="pk-help">${g.applianceHelp}</div>`
                        : ""}
                </div>
            </div>
        `;
    }

    private _reasonText(g: PluckGhost): string {
        if (g.reason === "unreadable") return t("pluckstore.unreadable");
        if (g.reason === "radio_only") return t("pluck.ghost.radio_only");
        return t("pluckstore.empty_reason");
    }

    private _renderDevice(d: UnknownDeviceSummary) {
        const expanded = this._expandedId === d.id;
        return html`
            <ha-card class="device pluck-device">
                <div
                    class="device-row ${expanded ? "row-expanded" : ""}"
                    @click=${() => this._toggleExpand(d.id)}
                >
                    <div class="device-info">
                        <div class="device-header">
                            ${this._editingDeviceId === d.id
                                ? html`<input
                                      class="rename-input"
                                      type="text"
                                      .value=${this._editLabel}
                                      @input=${(e: Event) => {
                                          this._editLabel = (
                                              e.target as HTMLInputElement
                                          ).value;
                                      }}
                                      @keydown=${(e: KeyboardEvent) =>
                                          this._onRenameKeydown(d.id, e)}
                                      @blur=${() => void this._commitRename(d.id)}
                                      @click=${(e: Event) => e.stopPropagation()}
                                  />`
                                : html`<button
                                          class="remote-handle"
                                          aria-label=${t("sniffer.drag_handle", {
                                              medium: protoLabel(unknownKind(d.medium)),
                                              name: d.label ?? t("pluck.blaster_fallback"),
                                          })}
                                          title=${t("devdetail.drag")}
                                          @click=${(e: Event) => e.stopPropagation()}
                                      >
                                          <span class="handle-glyph"
                                              >${renderProtoGlyph(unknownKind(d.medium), 18)}</span
                                          >
                                          <ha-svg-icon class="remote-grip" .path=${ICON_GRIP}></ha-svg-icon>
                                      </button>
                                      <span
                                          class="protocol"
                                          title=${t("cmdrow.rename")}
                                          @click=${(e: Event) => this._startRename(d, e)}
                                          >${d.label ?? t("pluck.blaster_fallback")}</span
                                      >`}
                            ${d.appliance
                                ? html`<span
                                      class="appliance-badge"
                                      @click=${(e: Event) => e.stopPropagation()}
                                      >${d.appliance}</span
                                  >`
                                : ""}
                            <span class="stat"
                                ><strong>${d.signal_count}</strong>
                                ${d.signal_count === 1 ? "signal" : "signals"}</span
                            >
                        </div>
                    </div>
                    <span class="row-btns">
                    <button
                        class="action-btn adopt-btn"
                        title=${d.linked_devices?.length
                            ? tp("sniffer.linked", d.linked_devices.length)
                            : t("usefork.open_title")}
                        @click=${(e: Event) => this._onAdoptClick(d, e)}
                    >${t("common.use")}<ir-count-dot
                            color="green"
                            .count=${d.linked_devices?.length ?? 0}
                        ></ir-count-dot></button>
                    </span>
                    <button
                        class="expand-btn"
                        title=${expanded ? t("sniffer.collapse") : t("sniffer.expand")}
                        aria-label=${expanded ? t("sniffer.collapse") : t("sniffer.expand")}
                        aria-expanded=${expanded ? "true" : "false"}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._toggleExpand(d.id);
                        }}
                    >
                        <svg
                            class="chevron ${expanded ? "chevron-open" : ""}"
                            viewBox="0 0 24 24"
                            aria-hidden="true"
                        >
                            <path d="M6 9l6 6 6-6"></path>
                        </svg>
                    </button>
                    <button
                        class="corner-btn corner-delete"
                        title=${t("pluck.delete_blaster_title")}
                        aria-label=${t("pluck.delete_blaster_title")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._openDeleteRemote(d);
                        }}
                    >
                        <ha-svg-icon .path=${ICON_CLOSE}></ha-svg-icon>
                    </button>
                </div>

                ${expanded && this._expandedDevice
                    ? this._renderExpanded(this._expandedDevice)
                    : ""}
            </ha-card>
        `;
    }

    private _renderExpanded(device: UnknownDevice) {
        return html`
            <div class="expanded">
                <div class="signal-header">
                    <span>${t("sniffer.signals_head", { count: device.signals.length })}</span>
                    ${canPluckByName(device)
                        ? html`<button
                              class="create-signal-btn"
                              title=${t("pluck.pluck_signal_title")}
                              @click=${(e: Event) => this._openPluckSignal(device, e)}
                          >
                              ${t("pluck.pluck_signal")}
                          </button>`
                        : ""}
                </div>
                ${device.signals.length === 0
                    ? html`<div class="no-signals-row">
                          <span class="no-signals"
                              >${t("pluck.no_signals")}</span
                          >
                      </div>`
                    : html`
                          <div class="signal-list">
                              ${keyed(
                                  this._signalsVersion,
                                  repeat(
                                      device.signals,
                                      (sig) => sig.id,
                                      (sig) =>
                                          this._renderSignal(device.id, sig, device.label),
                                  ),
                              )}
                          </div>
                      `}
            </div>
        `;
    }

    private _renderSignal(deviceId: string, sig: UnknownSignal, label: string | null) {
        const isTesting = this._testingSignalId === sig.id;
        return html`
            <div class="signal-row">
                <ha-svg-icon
                    class="signal-grip"
                    .path=${ICON_GRIP}
                    title=${t("devdetail.drag")}
                ></ha-svg-icon>
                <div class="signal-info">
                    <ir-signal-alias
                        .api=${this.api}
                        .deviceId=${deviceId}
                        .signal=${sig}
                        @alias-changed=${this._onAliasChanged}
                        @alias-error=${(e: CustomEvent) => (this._error = e.detail)}
                    >
                        <ir-tx-knobs
                            slot="trailing"
                            .sendCount=${sig.send_count}
                            .spacingMs=${sig.send_spacing_ms ?? null}
                            .repeatCount=${sig.repeat_count}
                            .decoded=${!!sig.decoded_protocol}
                            .protocol=${sig.decoded_protocol}
                            .bypassed=${!!sig.tx_force_raw}
                            .sendsKey=${"mirror.sends_times"}
                        ></ir-tx-knobs>
                    </ir-signal-alias>
                </div>
                <div class="chip-col">
                    ${sig.medium === "rf"
                        ? // A radio row, as the Clipper draws one: its family,
                          // read-only, or nothing; the band beside it says radio.
                          html`<ir-protocol-chip .family=${sig.rf_family ?? null}></ir-protocol-chip>`
                        : html`<ir-protocol-chip
                              .protocol=${sig.decoded_protocol ?? null}
                              .bypass=${!!sig.tx_force_raw}
                              interactive
                              @toggle-bypass=${(e: CustomEvent) =>
                                  this._onToggleBypass(
                                      deviceId,
                                      sig.id,
                                      e.detail.bypass,
                                  )}
                          ></ir-protocol-chip>`}
                </div>
                <div class="signal-meta">
                    ${isTesting && this._testResult
                        ? html`<span class="test-result">${this._testResult}</span>`
                        : html`<span>${pluckCarrier(sig)}</span>`}
                </div>
                <div class="signal-actions">
                    <button
                        class="action-btn assign-btn"
                        title=${sig.assignment_count && sig.assigned_to?.length
                            ? (sig.assignment_count === 1
                                ? `Assigned to ${sig.assigned_to[0].device_name} / ${sig.assigned_to[0].command_name}`
                                : `Assigned to ${sig.assignment_count} commands:\n- ${sig.assigned_to.map((a) => `${a.device_name} / ${a.command_name}`).join("\n- ")}`)
                            : t("mirror.assign_title")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._onAssignClick(deviceId, sig, label, e);
                        }}
                    >
                        ${t("assign.assign")}<ir-count-dot
                            color="green"
                            .count=${sig.assignment_count ?? 0}
                        ></ir-count-dot>
                    </button>
                    <button
                        class="action-btn test-btn"
                        ?disabled=${isTesting}
                        title=${t("clips.test_title")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._openTestDialog(sig);
                        }}
                    >
                        ${isTesting ? (this._testResult ?? t("mirror.sending")) : t("mirror.test")}
                    </button>
                    <button
                        class="action-btn trigger-btn"
                        title=${this._hasTrigger(sig)
                            ? t("mirror.trigger_edit")
                            : t("sniffer.trigger_create")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._openTriggerDialog(deviceId, sig, e);
                        }}
                    >
                        ${t("cmdrow.trigger")}<ir-count-dot
                            color="yellow"
                            .count=${this._triggerCountFor(sig)}
                        ></ir-count-dot>
                    </button>
                    <span class="edit-trash-group">
                        ${sig.code || sig.medium === "rf"
                            ? renderEditBtn(
                                  (e: Event) =>
                                      this._openEditSignal(deviceId, sig, e),
                                  t("cmdrow.edit_code"),
                              )
                            : ""}
                        <button
                            class="trash-btn"
                            title=${t("pluck.delete_signal_title")}
                            aria-label=${t("pluck.delete_signal_title")}
                            @click=${(e: Event) => {
                                e.stopPropagation();
                                this._openDelete(deviceId, sig);
                            }}
                        >
                            <ha-svg-icon
                                .path=${ICON_TRASH}
                                .viewBox=${TRASH_VIEWBOX}
                            ></ha-svg-icon>
                        </button>
                    </span>
                </div>
            </div>
        `;
    }

    private _renderDialogs() {
        return html`
            ${this._promoteTarget
                ? html`<ir-promote-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .suggestedName=${this._promoteTarget.label ?? ""}
                      .sourceUnknownId=${this._promoteTarget.id}
                      .media=${mediaFor(unknownKind(this._promoteTarget.medium))}
                      @device-created=${this._onDevicePromoted}
                      @closed=${() => (this._promoteTarget = null)}
                  ></ir-promote-dialog>`
                : ""}

            ${this._forkTarget
                ? html`<ir-use-fork-popup
                      .sourceName=${this._forkTarget.label ?? ""}
                      .sourceLine=${t("usefork.source_plucker", {
                          count: String(this._forkTarget.signal_count),
                      })}
                      @use-device=${this._onForkUseDevice}
                      @use-remote=${this._onForkUseRemote}
                      @closed=${() => (this._forkTarget = null)}
                  ></ir-use-fork-popup>`
                : ""}
            ${this._promoteRemoteTarget
                ? html`<ir-promote-remote-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .medium=${this._promoteRemoteTarget.medium}
                      .suggestedName=${this._promoteRemoteTarget.suggestedName}
                      .sourceUnknownId=${this._promoteRemoteTarget
                          .sourceUnknownId}
                      .previewCount=${this._promoteRemoteTarget.previewCount}
                      @remote-created=${this._onRemotePromoted}
                      @closed=${() => (this._promoteRemoteTarget = null)}
                  ></ir-promote-remote-dialog>`
                : ""}
            ${this._pinPromptTarget && this.api
                ? html`<ir-pin-prompt-dialog
                      .api=${this.api}
                      .remoteId=${this._pinPromptTarget.remoteId}
                      .remoteName=${this._pinPromptTarget.remoteName}
                      .deviceId=${this._pinPromptTarget.deviceId}
                      .deviceName=${this._pinPromptTarget.deviceName}
                      @pinned=${() => (this._pinPromptTarget = null)}
                      @closed=${() => (this._pinPromptTarget = null)}
                  ></ir-pin-prompt-dialog>`
                : ""}

            ${this._pluckDialog
                ? html`<ir-pluck-signal-dialog
                      .api=${this.api}
                      .blaster=${this._pluckDialog.device}
                      .integration=${this._pluckDialog.integration}
                      @signals-created=${this._onSignalsCreated}
                      @closed=${() => (this._pluckDialog = null)}
                  ></ir-pluck-signal-dialog>`
                : ""}

            ${this._editSignal?.signal.medium === "rf"
                ? html`<ir-rf-editor
                      .api=${this.api}
                      .deviceId=${this._editSignal.deviceId}
                      .signalId=${this._editSignal.signal.id}
                      .initialFrame=${this._editSignal.signal.raw_timings ?? []}
                      .initialFrequencyHz=${this._editSignal.signal.rf_frequency_hz ?? null}
                      .initialFrequencySource=${this._editSignal.signal.rf_frequency_source ?? null}
                      .initialGapUs=${this._editSignal.signal.rf_frame_gap_us ?? null}
                      .initialAlias=${this._editSignal.signal.alias ?? ""}
                      .initialSendCount=${assignSendCount(this._editSignal.signal)}
                      .repeatsObserved=${this._editSignal.signal.rf_repeats_observed ?? null}
                      .initialFamily=${this._editSignal.signal.rf_family ?? null}
                      .hasTrigger=${this._hasTrigger(this._editSignal.signal)}
                      @signal-edited=${this._onSignalEdited}
                      @delete-requested=${() => {
                          const { deviceId, signal } = this._editSignal!;
                          this._editSignal = null;
                          this._openDelete(deviceId, signal);
                      }}
                      @closed=${() => (this._editSignal = null)}
                  ></ir-rf-editor>`
                : this._editSignal
                ? html`<ir-signal-editor
                      .api=${this.api}
                      .deviceId=${this._editSignal.deviceId}
                      .signalId=${this._editSignal.signal.id}
                      .initialPronto=${this._editSignal.signal.code_export ??
                          this._editSignal.signal.code ??
                          ""}
                      .initialAlias=${this._editSignal.signal.alias ?? ""}
                      .initialSendCount=${this._editSignal.signal.send_count ?? 1}
                      .initialSendSpacingMs=${this._editSignal.signal
                          .send_spacing_ms ?? null}
                      .initialSendSpacingBlockUs=${this._editSignal.signal
                          .send_spacing_block_us ?? null}
                      .initialDitto=${this._editSignal.signal.repeat_count ?? 1}
                      .initialObservedRepeatCount=${this._editSignal.signal
                          .observed_repeat_count ?? 0}
                      .hasTrigger=${this._hasTrigger(this._editSignal.signal)}
                      @signal-edited=${this._onSignalEdited}
                      @delete-requested=${() => {
                          const { deviceId, signal } = this._editSignal!;
                          this._editSignal = null;
                          this._openDelete(deviceId, signal);
                      }}
                      @closed=${() => (this._editSignal = null)}
                  ></ir-signal-editor>`
                : ""}

            ${this._assignSignal
                ? html`<ir-assign-signal-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .unknownDeviceId=${this._assignSignal.deviceId}
                      .signal=${this._assignSignal.signal}
                      .suggestedDeviceName=${this._assignSignal.label ?? ""}
                      .initialMode=${"existing"}
                      @signal-assigned=${this._onSignalAssigned}
                      @closed=${() => (this._assignSignal = null)}
                  ></ir-assign-signal-dialog>`
                : ""}

            ${this._deleteSignal
                ? html`<ir-confirm-dialog
                      title=${t("sniffer.del_signal_title")}
                      message=${t("sniffer.del_signal_msg")}
                      confirmLabel="Delete"
                      .destructive=${true}
                      @confirmed=${this._confirmDelete}
                      @closed=${() => (this._deleteSignal = null)}
                  ></ir-confirm-dialog>`
                : ""}

            ${this._confirmClearAll
                ? html`<ir-confirm-dialog
                      title=${t("pluck.clear_all_confirm_title")}
                      message=${t("pluck.clear_all_confirm_msg")}
                      confirmLabel="Clear All"
                      .destructive=${true}
                      @confirmed=${this._doClearAll}
                      @closed=${() => (this._confirmClearAll = false)}
                  ></ir-confirm-dialog>`
                : ""}

            ${this._deleteRemoteId
                ? html`<ir-confirm-dialog
                      title=${t("pluck.del_blaster_confirm_title")}
                      message=${this._deleteRemoteCount > 0
                          ? tp("clips.del_remote_msg_n", this._deleteRemoteCount, { name: this._deleteRemoteLabel ?? "" })
                          : t("clips.del_remote_msg", { name: this._deleteRemoteLabel ?? "" })}
                      confirmLabel="Delete"
                      .destructive=${true}
                      @confirmed=${this._confirmDeleteRemote}
                      @closed=${() => (this._deleteRemoteId = null)}
                  ></ir-confirm-dialog>`
                : ""}

            ${this._triggerPopover
                ? html`<ir-trigger-popover
                      .api=${this.api}
                      .triggers=${this._triggers.filter((t) =>
                          triggerMatchesSignal(t, this._triggerPopover!.signal),
                      )}
                      .receivers=${this._receivers}
                      .top=${this._triggerPopover.top}
                      .left=${this._triggerPopover.left}
                      @create-new=${this._onPopoverCreateNew}
                      @edit-trigger=${this._onPopoverEditTrigger}
                  ></ir-trigger-popover>`
                : ""}

            ${this._assignedPopover
                ? html`<ir-assigned-popover
                      .assignments=${this._assignedPopover.signal.assigned_to ?? []}
                      .top=${this._assignedPopover.top}
                      .left=${this._assignedPopover.left}
                      @create-new=${this._onAssignedPopoverCreateNew}
                      @open-assignment=${this._onAssignedPopoverOpen}
                  ></ir-assigned-popover>`
                : ""}

            ${this._triggerDialog
                ? html`<ir-trigger-dialog
                      .api=${this.api}
                      .signalFingerprint=${this._triggerDialog.signal.fingerprint}
                      .byteHash=${this._triggerDialog.signal.byte_hash ?? null}
                      .decodedFingerprint=${this._triggerDialog.signal.decoded_fingerprint ?? null}
                      .protocol=${this._triggerDialog.signal.protocol}
                      .code=${this._triggerDialog.signal.code}
                      .slPattern=${this._triggerDialog.signal.sl_pattern ?? null}
                      .alias=${this._triggerDialog.signal.alias || null}
                      @trigger-saved=${this._onTriggerSaved}
                      @closed=${this._closeTriggerDialog}
                  ></ir-trigger-dialog>`
                : ""}

            ${this._triggerEditDialog
                ? html`<ir-trigger-dialog
                      .api=${this.api}
                      .trigger=${this._triggerEditDialog}
                      @trigger-saved=${this._onTriggerSaved}
                      @closed=${this._closeTriggerDialog}
                      @trigger-delete=${(e: CustomEvent) =>
                          this._requestDeleteTrigger(e.detail.triggerId)}
                  ></ir-trigger-dialog>`
                : ""}

            ${this._confirmDeleteTriggerId
                ? html`<ir-confirm-dialog
                      title=${t("mirror.del_trigger_title")}
                      message=${t("devdetail.del_trigger_msg")}
                      confirmLabel="Delete"
                      .destructive=${true}
                      @confirmed=${this._doDeleteTrigger}
                      @closed=${() => (this._confirmDeleteTriggerId = null)}
                  ></ir-confirm-dialog>`
                : ""}

            ${this._testDialog
                ? html`<ir-test-emitter-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .value=${this._testEmitters}
                      .media=${[this._testDialog.signal.medium ?? "ir"]}
                      .rfFrequencyHz=${this._testDialog.signal.rf_frequency_hz ?? null}
                      @emitters-changed=${(e: CustomEvent) =>
                          (this._testEmitters = e.detail.value)}
                      @send=${this._sendTest}
                      @closed=${() => (this._testDialog = null)}
                  ></ir-test-emitter-dialog>`
                : ""}
            ${this._renderLinkedPopover()}
        `;
    }

    static styles = [actionChipStyles, popoverStyles, trashButtonStyles, editButtonStyles, ghostTileStyles, bottomToastStyles, protoGlyphStyles, css`
        /* GHOSTS (1.5.0). The tile is ghost-tile-styles.ts, the Devices
           page add tile's own sheet; these rules only lay it out as a
           row the width of the list, and set two things of the
           Plucker's own:
             - dimmer at rest: the ghost's TEXT and glyph sit at 0.3
               (the Devices tile dims everything to 0.55), so the
               ghosts fade into the background. The dashed edge, the
               plus and the plus's square are drawn at about the same
               strength as that text instead of being dimmed with it,
               so the tile still reads as a tile: the secondary text
               token mixed to 30%, no new colour. Everything comes up
               to full on hover and keyboard focus. Picked by eye in
               both themes.
             - the hover colour is the Plucker's own slate (#78909c, the
               old Add Blaster button's), where the Devices tiles use
               their section colours. */
        .ghost-list {
            display: flex;
            flex-direction: column;
            gap: 8px;
            margin-top: 16px;
        }
        .gt-tile.pk {
            --pk-rest: color-mix(in srgb, var(--secondary-text-color) 30%, transparent);
            opacity: 1;
            --gt-edge-color: var(--pk-rest);
            flex-direction: row;
            flex-wrap: wrap;
            justify-content: flex-start;
            text-align: left;
            gap: 4px 10px;
            padding: 10px 12px 10px 16px;
            min-height: 56px;
            box-sizing: border-box;
            cursor: pointer;
        }
        .gt-tile.pk:not(.pk-open) > :not(.pk-plus) {
            opacity: 0.3;
            transition: opacity 150ms ease;
        }
        .gt-tile.pk .pk-plus {
            color: var(--pk-rest);
        }
        .gt-tile.pk:hover,
        .gt-tile.pk:focus-visible {
            --gt-edge-color: #78909c;
            color: #78909c;
            background: var(--secondary-background-color);
            outline: none;
        }
        .gt-tile.pk:hover > :not(.pk-plus),
        .gt-tile.pk:focus-visible > :not(.pk-plus),
        .gt-tile.pk.gt-busy > :not(.pk-plus) {
            opacity: 1;
        }
        .gt-tile.pk:hover .pk-plus,
        .gt-tile.pk:focus-visible .pk-plus {
            color: inherit;
        }
        .gt-tile.pk.gt-busy {
            cursor: progress;
        }
        /* A disabled ghost lifts only to the tile's old rest on hover,
           enough to read its reason, with no wash and no colour. */
        .gt-tile.pk.pk-disabled {
            cursor: default;
        }
        .gt-tile.pk.pk-disabled:hover {
            --gt-edge-color: var(--pk-rest);
            color: var(--secondary-text-color);
            background: none;
        }
        .gt-tile.pk.pk-disabled:hover > * {
            opacity: 0.55;
        }
        .gt-tile.pk .gt-tile-title {
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 100%;
        }
        .pk-glyph {
            --mdc-icon-size: 16px;
            flex: none;
        }
        .pk-glyph-spin {
            flex: none;
            width: 12px;
            height: 12px;
        }
        .pk-reason {
            font-style: italic;
        }
        .gt-tile.pk .pk-plus {
            margin: 0 0 0 auto;
        }
        .pk-error,
        .pk-error-block {
            font-size: 0.8rem;
            color: var(--error-color, #db4437);
            flex-basis: 100%;
            padding-left: 26px;
        }
        .pk-error-block {
            padding: 4px 8px;
        }
        /* The tweezer ghost, opened: lit and still dashed, a card. */
        .gt-tile.pk.pk-open {
            opacity: 1;
            flex-direction: column;
            align-items: stretch;
            padding: 0;
            gap: 0;
            cursor: default;
            --gt-edge-color: #78909c;
        }
        .gt-tile.pk.pk-open:hover {
            background: none;
            color: inherit;
        }
        .pk-row {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 6px 10px;
            padding: 10px 12px 10px 16px;
            min-height: 56px;
            box-sizing: border-box;
            color: var(--secondary-text-color);
        }
        .pk-close {
            cursor: pointer;
        }
        .pk-fields {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
        }
        .pk-fields label {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            font-size: 0.75rem;
            color: var(--secondary-text-color);
        }
        .pk-fields .rename-input {
            font-weight: 400;
            width: 130px;
        }
        .pk-go {
            margin-left: auto;
        }
        .gt-tile.pk.pk-open .pk-body {
            border-top: var(--gt-edge-width) var(--gt-edge-style) var(--gt-edge-color);
            text-align: left;
        }
        .pk-help {
            font-size: 0.8rem;
            color: var(--secondary-text-color);
            padding: 2px 8px 0;
        }

        /* Edit + trash sit as one unit, hover boxes butted with zero
           gap -- same pairing ir-command-row.ts's device-detail rows
           use (edit-and-actions bench passes, 2026-08-11), rolled out
           here unchanged. */
        .edit-trash-group {
            display: inline-flex;
            align-items: center;
            gap: 0;
        }
        .linked-scrim {
            position: fixed;
            inset: 0;
            z-index: 39;
        }
        /* Linked-devices popover (2026-07-28 adopt polish): the shared
           action-popover anatomy replaces the bespoke list -- the count
           rides the ADOPT button's dot now. */
        .linked-chevron {
            --mdc-icon-size: 14px;
            color: var(--secondary-text-color);
            flex: none;
        }

        :host {
            display: block;
        }
        /* Matches ir-device-list.ts's Devices/Remotes toolbar exactly
           (owner ruling): icon + uppercase title + count + inline
           dash-tagline, all one line -- not a separate header row. */
        .toolbar {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 16px;
            flex-wrap: wrap;
            gap: 8px;
        }
        .toolbar-title-group {
            display: flex;
        }
        .toolbar-title {
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 1.1rem;
            font-weight: 500;
            color: var(--primary-text-color);
            text-transform: uppercase;
            letter-spacing: 0.03em;
        }
        .toolbar-title ha-svg-icon {
            --mdc-icon-size: 24px;
            color: #455a64;
        }
        .toolbar-count {
            font-weight: 400;
            color: var(--secondary-text-color);
            font-size: 0.9rem;
            text-transform: uppercase;
        }
        .toolbar-tagline {
            font-size: 0.8rem;
            font-weight: 400;
            color: var(--secondary-text-color);
            text-transform: uppercase;
            letter-spacing: 0.03em;
        }
        .toolbar-actions {
            display: flex;
            align-items: center;
            gap: 8px;
        }
        /* Toolbar "+ Add Blaster": shared chip anatomy, slate accent. */
        .action-btn.create-btn {
            color: #78909c;
            border-color: #78909c;
        }
        .action-btn.create-btn:hover:not(:disabled) {
            background: rgba(120, 144, 156, 0.12);
        }
        /* Card-internal "+ Pluck Signal": borderless slate text action
           (no chip, no stroke -- owner ruling), one pixel up from its
           old size, font color matching the Add Blaster accent. */
        .create-signal-btn {
            border: none;
            background: none;
            padding: 0;
            font-size: 10px;
            font-weight: 500;
            font-family: inherit;
            text-transform: uppercase;
            letter-spacing: 0.03em;
            color: #78909c;
            cursor: pointer;
        }
        .create-signal-btn:hover:not(:disabled) {
            background: none;
            text-decoration: underline;
        }
        .clear-all-row {
            display: flex;
            justify-content: flex-end;
            margin-top: 16px;
        }
        .loading,
        .empty {
            padding: 48px 24px;
            text-align: center;
            color: var(--secondary-text-color);
        }
        .empty-icon {
            --mdc-icon-size: 48px;
            color: #455a64;
            opacity: 0.5;
            margin-bottom: 16px;
        }
        .empty h3 {
            color: var(--primary-text-color);
            margin: 8px 0;
        }
        .empty-lead {
            color: var(--primary-text-color);
            margin: 8px auto 20px;
            max-width: 52ch;
        }
        .empty-source {
            margin: 0 auto 18px;
            max-width: 48ch;
        }
        /* The panel's existing small-label style (.toolbar-tagline). */
        .empty-source-name {
            font-size: 0.8rem;
            font-weight: 400;
            color: var(--secondary-text-color);
            text-transform: uppercase;
            letter-spacing: 0.03em;
            margin-bottom: 4px;
        }
        .empty-source-body {
            margin: 0;
        }
        .hint {
            font-size: 0.85rem;
            font-style: italic;
        }
        .device-list {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        .device.pluck-device {
            border: 1px solid rgba(69, 90, 100, 0.3);
            /* The row clips its own hover highlight now (see the
               border-radius rule on .device-row); the card stopped
               clipping so the corner delete can sit on its edge without
               a big-radius theme eating the button (remote-header
               redesign, extended to this tab 2026-09-12). */
            overflow: visible;
        }
        .device-row {
            display: flex;
            align-items: center;
            padding: 12px 16px;
            cursor: pointer;
            gap: 12px;
            /* The corner delete anchors to the header row (remote-header
               redesign, 2026-09-12); two 24px corner boxes at a 4px inset
               need 56px of row. */
            position: relative;
            box-sizing: border-box;
            min-height: 56px;
            /* Three header actions now (2026-07-29 footer merge): let the
               row wrap on narrow viewports instead of crushing the name. */
            flex-wrap: wrap;
        }
        .device-row {
            /* NOT border-radius: inherit. The card is an ha-card and the
               row is slotted content: inherit reads the slot's radius,
               which is zero, so the hover and flash backgrounds drew
               square corners past the card's round ones once the card
               stopped clipping (owner bench 2026-09-12). Follow the
               card's own token instead, one pixel tighter so the row
               nests inside the card's 1px border. */
            border-radius: calc(var(--ha-card-border-radius, 12px) - 1px);
        }
        .device-row.row-expanded {
            border-bottom-left-radius: 0;
            border-bottom-right-radius: 0;
        }
        .device-row:hover {
            background: var(--secondary-background-color);
        }
        /* Header actions sit inside one 4px-gap group (one-button-rhythm
           ruling 2026-07-28/29): the panel's signal rows keep buttons at a
           4px beat, so the card header matches instead of spreading its
           buttons across the row's 12px gap. */
        .row-btns {
            display: flex;
            align-items: center;
            gap: 4px;
            flex-wrap: wrap;
        }
        .device-info {
            flex: 1;
            min-width: 0;
        }
        .device-header {
            display: flex;
            align-items: center;
            gap: 8px;
            flex-wrap: wrap;
        }
        /* Remote drag handle, as the Sniffer's (GH #339 follow-up): the
           remote's IR or RF glyph sits in the slot left of the name and
           swaps to the grip while the pointer is over it, or it has focus.
           The glyph is grey at rest, dot and lines both, as the Sniffer
           draws its own; the grip is the Plucker's slate. The slot never
           changes width, so the name never shifts. On touch there is no
           hover: the glyph stays. */
        .remote-handle {
            position: relative;
            flex: none;
            width: 24px;
            height: 24px;
            padding: 0;
            border: none;
            background: none;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            cursor: grab;
            border-radius: 4px;
        }
        .remote-handle:active {
            cursor: grabbing;
        }
        .remote-handle:focus-visible {
            outline: 2px solid var(--primary-color);
            outline-offset: 1px;
        }
        .remote-handle .handle-glyph .hair-proto {
            --hair-proto-source: var(--secondary-text-color);
            --hair-proto-signal: var(--secondary-text-color);
        }
        .remote-handle .handle-glyph,
        .remote-handle .remote-grip {
            position: absolute;
            inset: 0;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            transition: opacity 120ms ease;
        }
        .remote-handle .remote-grip {
            --mdc-icon-size: 18px;
            color: #455a64;
            opacity: 0;
        }
        @media (hover: hover) {
            .remote-handle:hover .handle-glyph,
            .remote-handle:focus-visible .handle-glyph {
                opacity: 0;
            }
            .remote-handle:hover .remote-grip,
            .remote-handle:focus-visible .remote-grip {
                opacity: 1;
            }
        }
        @media (hover: none) {
            .remote-handle:focus-visible .handle-glyph {
                opacity: 0;
            }
            .remote-handle:focus-visible .remote-grip {
                opacity: 1;
            }
        }
        @media (prefers-reduced-motion: reduce) {
            .remote-handle .handle-glyph,
            .remote-handle .remote-grip {
                transition: none;
            }
        }
        .signal-grip {
            --mdc-icon-size: 16px;
            color: var(--secondary-text-color);
            cursor: grab;
            flex-shrink: 0;
            opacity: 0.6;
            transition: opacity 120ms ease;
        }
        .signal-grip:hover {
            opacity: 1;
        }
        .signal-grip:active {
            cursor: grabbing;
        }
        ha-card.sortable-ghost,
        .signal-row.sortable-ghost {
            opacity: 0.4;
        }
        .protocol {
            font-weight: 600;
            font-size: 0.95rem;
            cursor: text;
            border-bottom: 1px dashed transparent;
            transition: border-color 150ms ease;
        }
        .protocol:hover {
            border-bottom-color: #455a64;
        }
        .rename-input {
            font-weight: 600;
            font-size: 0.95rem;
            font-family: inherit;
            border: 1px solid #455a64;
            border-radius: 4px;
            padding: 2px 6px;
            background: var(--card-background-color, #fff);
            color: var(--primary-text-color);
            outline: none;
            width: 160px;
        }
        .appliance-badge {
            font-size: 0.7rem;
            font-weight: 500;
            font-family: inherit;
            padding: 2px 8px;
            border-radius: 4px;
            letter-spacing: 0.02em;
            white-space: nowrap;
            flex-shrink: 0;
            background: rgba(69, 90, 100, 0.15);
            color: #455a64;
            border: 1px solid rgba(69, 90, 100, 0.35);
        }
        /* ADOPT DEVICE (2026-07-28): the promote and linked-count chips
           collapsed into one green button at the row's right edge,
           matching the Sniffer's, Clipper's, and closet's. */
        .action-btn.adopt-btn {
            flex-shrink: 0;
            color: #4caf50;
            border-color: rgba(76, 175, 80, 0.3);
            position: relative; /* anchor for the green linked-count dot */
            text-transform: uppercase; /* USE cutover -- see locale patch note */
        }
        .action-btn.adopt-btn:hover:not(:disabled) {
            background: rgba(76, 175, 80, 0.08);
        }
        .stat {
            font-size: 0.85rem;
            color: var(--secondary-text-color);
        }
        .stat strong {
            color: var(--primary-text-color);
        }
        .expand-btn {
            /* Bare chevron (owner, 2026-09-12, after the first visual
               pass): no circle, no ring, no hover wash. The weight comes
               from a stroked path instead of the filled MDI glyph, so
               it reads as a deliberate control rather than a thin mark
               at the row's edge. The three custom properties are the
               live tuning knobs; edit them in the inspector and report
               the numbers back. */
            --hair-chevron-size: 32px;
            --hair-chevron-glyph: 22px;
            --hair-chevron-weight: 2.5;
            width: var(--hair-chevron-size);
            height: var(--hair-chevron-size);
            flex-shrink: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 0;
            border: 0;
            background: none;
            color: var(--secondary-text-color);
            cursor: pointer;
            transition: color 150ms ease;
            /* Room between the chevron and the corner controls: 24px
               puts the chevron's right edge 10px clear of the corner
               button's left edge (owner, second visual pass
               2026-09-12: chevron and corner controls read as one
               tighter group). */
            margin-right: 24px;
            /* And between USE and the chevron: the row's own gap is
               12px; this brings it to 20, so USE sits clear of the
               chevron even when its linked-count dot is showing. */
            margin-left: 8px;
        }
        .expand-btn .chevron {
            width: var(--hair-chevron-glyph);
            height: var(--hair-chevron-glyph);
            fill: none;
            stroke: currentColor;
            stroke-width: var(--hair-chevron-weight);
            stroke-linecap: round;
            stroke-linejoin: round;
            transition: transform 150ms ease;
        }
        .expand-btn .chevron-open {
            transform: rotate(180deg);
        }
        .expand-btn:hover {
            color: var(--primary-text-color);
        }
        .corner-btn {
            position: absolute;
            right: 6px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 24px;
            height: 24px;
            padding: 3px;
            border: none;
            border-radius: 4px;
            background: none;
            cursor: pointer;
            color: var(--disabled-text-color, #999);
            opacity: 0.08;
            transition: background 150ms ease, color 150ms ease,
                opacity 150ms ease;
            z-index: 2;
        }
        .corner-delete {
            top: 4px;
        }
        .device-row:hover .corner-btn {
            opacity: 0.5;
        }
        .corner-delete:hover {
            opacity: 1;
            background: rgba(230, 81, 0, 0.2);
            color: #e65100;
        }
        @media (hover: none) {
            .corner-btn {
                opacity: 0.5;
            }
        }
        .expanded {
            border-top: 1px solid var(--divider-color);
            padding: 12px 16px 16px;
        }
        .signal-header {
            display: flex;
            align-items: center;
            gap: 6px;
            font-size: 0.85rem;
            font-weight: 500;
            margin-bottom: 8px;
        }
        .no-signals-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            padding: 6px 8px;
        }
        .no-signals {
            font-size: 0.85rem;
            color: var(--secondary-text-color);
            font-style: italic;
        }
        .signal-list {
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .signal-row {
            display: flex;
            align-items: center;
            padding: 6px 8px;
            background: var(--primary-background-color);
            border-radius: 4px;
            gap: 8px;
            flex-wrap: wrap;
        }
        /* Mobile layout. The row keeps the flex layout it uses at every
           other width; only the action buttons get a rule, claiming a
           full flex line so they land in their own band underneath.

           It used to switch to a 2-column grid here, which is what put a
           wide empty gap next to the drag handle: grid auto-placement
           dropped the tiny grip into the 1fr column and pushed the real
           content (alias or diamonds) into the narrow auto column beside
           it. Only .signal-actions had an explicit placement, so it was
           the one thing that landed where intended. flex-basis reaches
           the same end without disturbing how anything else flows.

           Right-aligned by owner ruling 2026-08-23: the button line then
           ends on exactly the same x as the chip / frequency line above
           it, so the two share a right edge instead of the buttons
           hanging under the drag handle. */
        @media (max-width: 768px) {
            .signal-actions {
                flex-basis: 100%;
                justify-content: flex-end;
                flex-wrap: wrap;
            }
        }
        /* The floor matters more than it looks. .signal-info is the only
           shrinkable item on the row's first line -- chip-col and
           signal-actions are fixed and signal-meta is nowrap -- so as the
           window narrows it absorbs the entire deficit. With min-width 0
           it was squeezed to 4px before the line finally overflowed
           enough to wrap the actions, and the diamonds inside it stacked
           into a 2-wide column 367px tall. Ten pixels of window width
           then swung the row between 384px and 80px. A floor makes the
           line run out of room while this still has usable width, so the
           actions wrap early and that cliff never forms. Measured
           2026-08-23: worst-case row height 416px -> 101px, worst
           width-to-height jump 304px -> 22px. */
        .signal-info {
            flex: 1;
            min-width: 180px;
        }
        /* The same fixed 96px centred column the Sniffer and the Clipper
           use, so all three lists read alike. */
        .chip-col {
            flex: 0 0 96px;
            display: flex;
            justify-content: center;
            align-items: center;
        }
        .signal-meta {
            display: flex;
            gap: 12px;
            font-size: 0.8rem;
            color: var(--secondary-text-color);
            white-space: nowrap;
        }
        .test-result {
            color: #2e7d32;
            font-weight: 500;
        }
        .signal-actions {
            display: flex;
            gap: 4px;
            flex-shrink: 0;
        }
    `, toolbarStyles];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-pluck": IrPluck;
    }
}
