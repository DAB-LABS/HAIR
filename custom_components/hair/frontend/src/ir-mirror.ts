/**
 * The Mirror tab (v0.6.6) -- what your house transmits, and since 1.7
 * what it hears: its known buttons, pressed by a person.
 *
 * Heard rows (1.7): one per known button, a catalog row an enabled
 * trigger answers to (hair/mirror/heard), with the Sniffer's own count,
 * last-heard time and receivers. Sent and heard mix, newest first, each
 * marked by the glyph stack at its left: the IR / RF glyph over an
 * upload arrow (sent) or a download arrow (heard), in two greys. A
 * heard row carries the same actions as a sent one, on its own catalog
 * row: Delete removes it from the Sniffer too, and it comes back on the
 * next press. Everything left of the buttons is one link: a heard row
 * to its trigger on its Remote, a sent row to its command on its HAIR
 * Device (a send no HAIR Device made is not a link).
 *
 * Renders the synthetic Mirror catalog device (source "echo",
 * fingerprint "hair-mirror") the SignalMonitor maintains: one row per
 * distinct send identity, created at SEND time and enriched with
 * heard_by when a receiver echoes it back. Every HA-originated IR
 * transmission lands here -- HAIR device commands, catalog tests,
 * automations, and foreign integrations caught by emitter state
 * beacons -- with its provenance and its journey (via which emitter,
 * heard in which areas).
 *
 * A log with a wipe rag: no dismiss, no reorder, no clear-all, but a
 * per-row Delete that clears the ledger entry -- the row returns on
 * the next send of the same identity, the same resurrection semantics
 * the Sniffer has, so removal cannot damage the audit (owner ruling,
 * v0.6.6 bench, reversing the earlier no-delete stance). Rows carry
 * the Sniffer's exact action chips (Assign / Test / Trigger / Delete
 * via the shared actionChipStyles -- this is the first tab to never
 * own a private copy) with the v0.5.7 corner count-dots. Triggers
 * created here are legitimate: they fire when the identity arrives
 * from OUTSIDE Home Assistant (the echo gate keeps the house's own
 * sends from tripping them), and the trigger dialog says so in one
 * line (mirrorContext).
 *
 * "Not heard" renders neutral grey, not amber: plenty of homes are
 * transmit-only, and normal is not an alarm. The Not heard FILTER chip
 * keeps its amber for troubleshooting findability (the dead-LED
 * finder). Zero-receiver homes suppress the heard clause entirely.
 *
 * Authoritative design: docs/internal/mockups/mirror-tab-mockup-m5.html.
 */
import { assignSendCount } from "./rf-send-count.js";
import { LitElement, html, css, nothing, svg } from "lit";
import { familyShort, familyTitle } from "./rf-family-label.js";
import { toolbarStyles } from "./ir-toolbar-styles.js";
import {
    headerChipStyles,
    splitCaretStyles,
    SPLIT_CARET,
    SPLIT_CHECK,
} from "./ir-header-chip-styles.js";
import {
    bothOff,
    filterRows,
    initialState,
    isTicked,
    mediaOff,
    notHeardEnabled,
    pickAll,
    pickNone,
    pillCount,
    readsNotHeard,
    tick,
    toggleGroup,
    toggleMedium,
    type FilterState,
    type GroupState,
} from "./mirror-filter.js";
import { actionChipStyles } from "./ir-action-chip-styles";
import { customElement, property, state } from "./decorators.js";
import { t, tp } from "./localize.js";
import {
    ICON_CONSOLE,
    ICON_TRASH,
    TRASH_VIEWBOX,
    editButtonStyles,
    renderEditBtn,
    trashButtonStyles,
} from "./ir-icons.js";
import { HairApi } from "./api.js";
import { sendRefusal, substitutedHz } from "./rf-errors.js";
import { protoLabel, renderProtoGlyph, protoGlyphStyles } from "./ir-proto-glyph.js";
import { filterGlyphStyles } from "./filter-glyph-styles.js";
import {
    browserStorage,
    loadMediaShow,
    saveMediaShow,
    type MediaShow,
} from "./media-filter.js";
import { bandNumber } from "./ir-listen-state.js";
import { bandLabel } from "./rf-band.js";
import type { Medium } from "./types.js";
import { BloomTracker, bloomStyles } from "./ir-bloom-styles.js";
import "./ir-assign-signal-dialog.js";
import "./ir-confirm-dialog.js";
import "./ir-signal-editor.js";
import "./ir-rf-editor.js";
import "./ir-test-emitter-dialog.js";
import "./ir-trigger-dialog.js";
import "./ir-count-dot.js";
import "./ir-trigger-popover.js";
import "./ir-assigned-popover.js";
import "./ir-tx-knobs.js";
import "./ir-held-pill.js";
import "./ir-press-history.js";
import { findPanelHost } from "./ir-candy-drawer.js";
import type { CandyLabels } from "./candy-console.js";
import { openCandyPopout } from "./candy-controller.js";
import { chooseSurface } from "./candy-surface.js";
import {
    MIRROR_DEVICE_FP,
    MIRROR_UNKNOWN_FP_PREFIX,
    triggerMatchesSignal,
} from "./types.js";
import type {
    AssignResult,
    DeviceSummary,
    IRTrigger,
    MirrorHeardRow,
    ReceiverInfo,
    SignalAssignment,
    UnknownDevice,
    UnknownSignal,
    UnknownSignalEvent,
} from "./types.js";

/** Relative time like "2m" (compact, for the row meta). */
function relShort(iso: string | undefined): string {
    if (!iso) return "";
    try {
        const diff = Date.now() - new Date(iso).getTime();
        if (diff < 60_000) return t("rel.just_now");
        if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m`;
        if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}h`;
        return `${Math.floor(diff / 86_400_000)}d`;
    } catch {
        return "";
    }
}

// Hand mirror (SVG Repo, owner-supplied images/mirror-makeup-svgrepo-com.svg),
// rotated 45 degrees to the tool-icon diagonal (head top-right, handle
// bottom-left, matching the clippers and tweezers) and scaled to a 24x24 box.
const ICON_MIRROR =
    "M 19.39,4.60 C 16.51,1.71 11.78,1.71 8.89,4.60 C 6.00,7.49 6.00,12.21 8.89,15.10 C 11.78,17.99 16.51,17.99 19.39,15.10 C 22.28,12.21 22.28,7.49 19.39,4.60 M 9.29,14.70 C 6.63,12.03 6.63,7.67 9.29,5.00 C 11.96,2.34 16.32,2.34 18.99,5.00 C 21.66,7.67 21.66,12.03 18.99,14.70 C 16.32,17.36 11.96,17.36 9.29,14.70 M 4.85,19.14 C 4.29,18.58 3.40,18.58 2.83,19.14 C 2.27,19.71 2.27,20.60 2.83,21.16 C 3.40,21.73 4.29,21.73 4.85,21.16 C 5.42,20.60 5.42,19.71 4.85,19.14 M 3.24,20.76 C 2.89,20.41 2.89,19.89 3.24,19.55 C 3.58,19.20 4.10,19.20 4.45,19.55 C 4.79,19.89 4.79,20.41 4.45,20.76 C 4.10,21.10 3.58,21.10 3.24,20.76 M 22.99,9.57 C 22.91,7.10 21.84,4.82 19.98,3.20 C 16.65,0.28 11.62,0.26 8.31,3.20 C 5.52,5.67 4.57,9.49 5.86,12.96 C 6.33,14.19 6.02,15.55 5.13,16.43 C 4.65,16.92 4.04,17.24 3.40,17.32 C 2.79,17.40 2.25,17.71 1.82,18.13 C 0.75,19.20 0.73,21.00 1.78,22.09 C 1.80,22.11 1.82,22.13 1.84,22.15 C 2.37,22.68 3.07,22.98 3.82,23.00 C 4.61,23.02 5.32,22.72 5.88,22.15 C 6.31,21.73 6.57,21.18 6.67,20.60 C 6.77,19.93 7.07,19.34 7.56,18.86 C 8.45,17.97 9.82,17.69 11.03,18.13 C 14.28,19.36 17.96,18.56 20.40,16.11 C 22.12,14.39 23.07,11.99 22.99,9.57 M 11.23,17.61 C 9.82,17.08 8.20,17.40 7.15,18.45 C 6.59,19.02 6.22,19.75 6.10,20.51 C 6.02,21.00 5.80,21.42 5.46,21.77 C 5.01,22.21 4.43,22.43 3.82,22.43 C 3.17,22.43 2.61,22.19 2.18,21.73 C 1.34,20.84 1.38,19.42 2.21,18.56 C 2.55,18.21 2.99,17.97 3.48,17.89 C 4.25,17.77 4.97,17.40 5.54,16.84 C 6.59,15.79 6.93,14.19 6.39,12.76 C 5.17,9.53 6.06,5.93 8.69,3.63 C 11.80,0.88 16.49,0.88 19.60,3.63 C 19.74,3.73 19.88,3.87 20.00,3.99 C 21.49,5.49 22.36,7.45 22.42,9.57 C 22.48,11.89 21.64,14.07 20.00,15.71 C 17.70,18.01 14.26,18.74 11.23,17.61 M 17.58,10.86 L 10.71,10.86 C 10.55,10.86 10.43,10.98 10.43,11.14 C 10.43,11.22 10.47,11.30 10.51,11.34 C 10.55,11.38 10.63,11.43 10.71,11.43 L 17.58,11.43 C 17.74,11.43 17.86,11.30 17.86,11.14 C 17.86,10.98 17.72,10.88 17.58,10.86 M 17.88,8.54 C 17.88,8.38 17.76,8.25 17.60,8.25 L 10.73,8.25 C 10.57,8.25 10.45,8.38 10.45,8.54 C 10.45,8.62 10.49,8.70 10.53,8.74 C 10.57,8.78 10.65,8.82 10.73,8.82 L 17.60,8.82 C 17.72,8.82 17.86,8.68 17.88,8.54";

/** The separator record_send/_match_echo bake into echo_source. */
const VIA_SEP = " -- via ";

/** Debounce between a live push and the full device re-fetch. */
const REFRESH_DEBOUNCE_MS = 300;

/** The glyph stack's arrows (@mdi/js 7.4.47 tray-arrow-up and -down):
 *  up is a send, down is a press heard. */
const TRAY_UP =
    "M2 12H4V17H20V12H22V17C22 18.11 21.11 19 20 19H4C2.9 19 2 18.11 2 17V12M12 2L6.46 7.46L7.88 8.88L11 5.75V15H13V5.75L16.13 8.88L17.55 7.45L12 2Z";
const TRAY_DOWN =
    "M2 12H4V17H20V12H22V17C22 18.11 21.11 19 20 19H4C2.9 19 2 18.11 2 17V12M12 15L17.55 9.54L16.13 8.13L13 11.25V2H11V11.25L7.88 8.13L6.46 9.55L12 15Z";

/** The mark at the end of a row that opens somewhere (@mdi/js 7.4.47
 *  chevron-right). */
const CHEVRON_RIGHT = "M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z";

type SplitGroup = "emitters" | "receivers";

/** Where a row's link goes: the card to open and the row inside it. */
interface RowLink {
    /** A HAIR Device, a Remote, or the HAIR Triggers drawer. */
    id: string;
    /** The command or trigger to bring into view, or null to open the
     *  card alone. */
    focus: string | null;
    label: string;
}

/** The Devices tab's id for the HAIR Triggers drawer (ir-device-list.ts). */
const TRIGGER_DRAWER_ID = "__hair_triggers_drawer__";

interface MirrorRowView {
    kind: "sent" | "heard";
    /** A heard row's trigger: its Held mark and its history. */
    triggerId?: string;
    /** The catalog device that holds the row: the Mirror's own for a
     *  send, the Sniffer remote for a heard button. */
    deviceId: string;
    sig: UnknownSignal;
    title: string;
    pill: string | null;
    pillRaw: boolean;
    /** A radio row's pill tooltip: its family's label and fields. */
    pillTitle: string;
    via: string;
    viaFull: string;
    emitters: string[];
    /** A heard row's receivers (its last press). */
    receivers: string[];
    /** A sent row no receiver heard, when one could have. */
    notHeard: boolean;
    medium: string;
    /** What the search box matches. */
    text: string;
    link: RowLink | null;
    chip: string;
    heard: string | null; // null = no clause (no receiver could have heard it)
    heardOk: boolean;
    // Foreign send that was never heard: no code, no identity, dead
    // action buttons. These rows swap the whole sub-line for a plain
    // explanation (owner wording, shampoo bench) -- the row was
    // mistaken for a bug twice because it looked broken, not honest.
    unknownSend: boolean;
}

@customElement("ir-mirror")
export class IrMirror extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public hass?: any;

    @state() private _device: UnknownDevice | null = null;
    @state() private _loading = true;
    /** The Candy Drawer is open (nothing about it outlives a close). */
    @state() private _candyOpen = false;
    @state() private _error: string | null = null;
    @state() private _triggers: IRTrigger[] = [];
    @state() private _receivers: ReceiverInfo[] = [];
    /** The kinds of receiver HAIR is listening to (hair/sniffer/status). */
    @state() private _receiverMedia: Medium[] = ["ir", "rf"];
    /** Emitters, Receivers, Not heard, IR / RF and search
     *  (mirror-filter.ts). Lives only while the tab is open. */
    @state() private _fs: FilterState = initialState(
        loadMediaShow(browserStorage(), "mirror"),
    );
    /** Which split pill's list is showing. */
    @state() private _menuOpen: SplitGroup | null = null;
    /** The heard rows (hair/mirror/heard). */
    @state() private _heard: MirrorHeardRow[] = [];
    /** The heard row whose recent presses are open, under its caret. */
    @state() private _history: {
        triggerId: string;
        name: string;
        top: number;
        left: number;
        opener: HTMLElement;
    } | null = null;
    /** HAIR's Devices, so a send can link to the Device that made it. */
    @state() private _hairDevices: DeviceSummary[] = [];
    @state() private _bloomIds = new Set<string>();
    // Sequence-numbered fire tracker (ir-bloom-styles.ts, Track B bloom
    // extraction) -- replaces the bare setTimeout+Set pair below, which
    // let a fast repeat send's glow get cut short by the first send's
    // still-pending timeout (the same v0.7.2 bug the trigger card had).
    private _bloomTracker = new BloomTracker();

    // Dialog / popover state (the Sniffer's row-action vocabulary)
    @state() private _assignSignal: {
        signal: UnknownSignal;
        initialMode: "existing" | "new";
    } | null = null;
    @state() private _assignedPopover: {
        signal: UnknownSignal;
        top: number;
        left: number;
    } | null = null;
    @state() private _triggerDialog: UnknownSignal | null = null;
    @state() private _triggerEditDialog: IRTrigger | null = null;
    @state() private _triggerPopover: {
        signal: UnknownSignal;
        top: number;
        left: number;
    } | null = null;
    @state() private _confirmDeleteTriggerId: string | null = null;
    @state() private _deleteSignal: UnknownSignal | null = null;
    @state() private _editSignal: UnknownSignal | null = null;
    @state() private _testDialog: UnknownSignal | null = null;
    @state() private _testEmitters: string[] = [];
    @state() private _testingSignalId: string | null = null;
    @state() private _testResult: string | null = null;

    private _unsubSignals: (() => Promise<void>) | null = null;
    private _unsubUpdated: (() => Promise<void>) | null = null;
    private _refreshTimer: number | null = null;
    private _heardTimer: number | null = null;

    connectedCallback(): void {
        super.connectedCallback();
        void this._load();
        void this._subscribe();
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        void this._unsubscribe();
        this._removePopoverDismiss();
        // The emitter dropdown's outside-click and Escape listeners
        // live on the document, so they outlive this element unless
        // they are taken down with it (punch list item 15).
        this._closeMenu();
        if (this._refreshTimer !== null) {
            clearTimeout(this._refreshTimer);
            this._refreshTimer = null;
        }
        if (this._heardTimer !== null) {
            clearTimeout(this._heardTimer);
            this._heardTimer = null;
        }
    }

    // -----------------------------------------------------------------
    // Data
    // -----------------------------------------------------------------

    private get _hasReceivers(): boolean {
        return this._receiverMedia.length > 0;
    }

    private async _load(): Promise<void> {
        this._loading = true;
        try {
            const [summaries, triggers, status, heard, hairDevices] = await Promise.all([
                this.api.getUnknownDevices({ source: "echo", min_hits: 0 }),
                this.api.listTriggers(),
                this.api.getSnifferStatus(),
                this.api.getMirrorHeard().catch(() => [] as MirrorHeardRow[]),
                this.api.listDevices().catch(() => [] as DeviceSummary[]),
            ]);
            this._triggers = triggers;
            this._heard = heard;
            this._hairDevices = hairDevices;
            // Between an update and Home Assistant's restart, the server's
            // answer doesn't name the kinds yet.
            this._receiverMedia =
                status.receiver_media ?? (status.has_receivers ? ["ir", "rf"] : []);
            // Its pill goes with the last receiver, so the filter does too.
            if (!this._hasReceivers) this._fs = { ...this._fs, notHeard: false };
            const mirror = summaries.find(
                (d) => d.fingerprint === MIRROR_DEVICE_FP,
            );
            this._device = mirror
                ? await this.api.getUnknownDevice(mirror.id)
                : null;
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

    private async _refreshHeard(): Promise<void> {
        try {
            this._heard = await this.api.getMirrorHeard();
        } catch {
            // Non-fatal: the sends still show.
        }
    }

    private async _refreshDevice(): Promise<void> {
        if (!this._device) {
            await this._load();
            return;
        }
        try {
            this._device = await this.api.getUnknownDevice(this._device.id);
        } catch {
            await this._load();
        }
    }

    private async _subscribe(): Promise<void> {
        try {
            this._unsubSignals = await this.api.subscribeUnknownSignals(
                (ev) => this._onLiveSignal(ev),
            );
        } catch {
            // Non-fatal.
        }
        try {
            this._unsubUpdated = await this.api.subscribeSignalUpdated(() => {
                void this._refreshDots();
            });
        } catch {
            // Non-fatal.
        }
    }

    private async _unsubscribe(): Promise<void> {
        if (this._unsubSignals) {
            await this._unsubSignals();
            this._unsubSignals = null;
        }
        if (this._unsubUpdated) {
            await this._unsubUpdated();
            this._unsubUpdated = null;
        }
    }

    /** Assignment/trigger dots changed elsewhere: refresh both. */
    private async _refreshDots(): Promise<void> {
        try {
            this._triggers = await this.api.listTriggers();
        } catch {
            // Non-fatal.
        }
        await Promise.all([this._refreshDevice(), this._refreshHeard()]);
    }

    private _onLiveSignal(ev: UnknownSignalEvent): void {
        if (ev.device_fingerprint !== MIRROR_DEVICE_FP) {
            // A press the Sniffer counted. It may be a known button (a
            // heard row, or one whose row was deleted and is back), so
            // the heard rows are read again, debounced like the sends.
            if (this._heard.some((h) => h.signal.id === ev.signal_id)) {
                this._bloom(ev.signal_id);
            }
            if (this._heardTimer !== null) clearTimeout(this._heardTimer);
            this._heardTimer = window.setTimeout(() => {
                this._heardTimer = null;
                void this._refreshHeard();
            }, REFRESH_DEBOUNCE_MS);
            return;
        }
        this._bloom(ev.signal_id);

        // Debounced re-fetch: a dial drag can fire many sends per second.
        if (this._refreshTimer !== null) clearTimeout(this._refreshTimer);
        this._refreshTimer = window.setTimeout(() => {
            this._refreshTimer = null;
            void this._refreshDevice();
        }, REFRESH_DEBOUNCE_MS);
    }

    /** Silver bloom on the touched row while you watch. */
    private _bloom(signalId: string): void {
        this._bloomTracker.trigger(
            signalId,
            () => {
                this._bloomIds = new Set([...this._bloomIds, signalId]);
            },
            () => {
                const next = new Set(this._bloomIds);
                next.delete(signalId);
                this._bloomIds = next;
            },
        );
    }

    // -----------------------------------------------------------------
    // Row derivation
    // -----------------------------------------------------------------

    private _friendlyReceiver(entityId: string): string {
        const match = this._receivers.find((r) => r.entity_id === entityId);
        if (match?.name) return match.name;
        const st = this.hass?.states?.[entityId];
        return st?.attributes?.friendly_name ?? entityId;
    }

    /** Resolve a receiver's HA area name, or null (v0.5.7 machinery:
     * entity area first, then its device's area). */
    private _receiverArea(entityId: string): string | null {
        const ent = this.hass?.entities?.[entityId];
        const areaId =
            ent?.area_id ??
            (ent?.device_id
                ? this.hass?.devices?.[ent.device_id]?.area_id
                : null);
        if (!areaId) return null;
        return this.hass?.areas?.[areaId]?.name ?? null;
    }

    private _decodedDisplay(sig: UnknownSignal): string | null {
        const fp = sig.decoded_fingerprint;
        if (!fp) return null;
        const parts = fp.split(":");
        if (parts.length >= 3) {
            return `${parts[0]} ${parts[1]} : ${parts.slice(2).join(":")}`;
        }
        return fp;
    }

    private _rowView(sig: UnknownSignal): MirrorRowView {
        const src = sig.echo_source ?? "";
        const sepIdx = src.indexOf(VIA_SEP);
        const label = sepIdx >= 0 ? src.slice(0, sepIdx) : src;
        const viaFull = sepIdx >= 0 ? src.slice(sepIdx + VIA_SEP.length) : "";
        const emitters = viaFull ? viaFull.split(", ") : [];

        let chip: string;
        let labelTitle: string | null = null;
        // "<device> / <command>" when a HAIR Device made this send, so
        // the row can link to that command.
        let deviceSend: string | null = null;
        // "Manual test send[: <alias>]" is the current label for a
        // catalog-tab Test press; "Catalog test[: <alias>]" is its
        // pre-rename form, still present on rows persisted before the
        // v0.6.6 bench rename. Either way the chip is the provenance and
        // the title falls through to the identity chain below. Chips
        // render Title Case per the owner's bench ruling.
        const testPrefix = ["Manual test send", "Catalog test"].find((p) =>
            label.startsWith(p),
        );
        // A fitting-session send: its own provenance chip so a
        // 300-signal fitting never read as mystery traffic. Nothing
        // writes this source any more -- the fitting dialog had its own
        // send path and v0.9.5 deleted it, so testing now goes out
        // through the device gate like every other press. The reader
        // stays for the rows already on disk: a stored Mirror row does
        // not get relabelled because the code that made it retired.
        const fittingPrefix = label.startsWith("Fitting send")
            ? "Fitting send"
            : undefined;
        // A pinned Remote drove this send (signpost 4, Track 4). It is
        // a device send in every mechanical sense, so it would
        // otherwise read as one; the point of its own chip is that a
        // user watching the Mirror can tell "the handset did this"
        // from "I pressed the button in the panel", which is the whole
        // story a proxied press is supposed to tell.
        const pinnedPrefix = label.startsWith("Pinned send")
            ? "Pinned send"
            : undefined;
        if (label === "automation send") {
            chip = t("mirror.chip_automation");
        } else if (label === "integration send") {
            chip = t("mirror.chip_integration");
        } else if (pinnedPrefix) {
            // The row already names the source device on the left, so
            // the chip names what the pin IS rather than repeating the
            // mechanism (owner bench 2026-08-19). The label carries
            // "<device> / <command>"; the device is everything before
            // the first separator.
            const pinnedRest =
                label
                    .slice(pinnedPrefix.length)
                    .replace(/^:\s*/, "")
                    .trim();
            const slash = pinnedRest.indexOf(" / ");
            chip = t("mirror.chip_pinned", {
                device: slash >= 0 ? pinnedRest.slice(0, slash) : pinnedRest,
            });
            labelTitle = pinnedRest || null;
            deviceSend = pinnedRest;
        } else if (fittingPrefix) {
            chip = t("mirror.chip_fitting");
            labelTitle =
                label
                    .slice(fittingPrefix.length)
                    .replace(/^:\s*/, "")
                    .trim() || null;
        } else if (testPrefix) {
            chip = t("mirror.chip_test");
            labelTitle =
                label.slice(testPrefix.length).replace(/^:\s*/, "").trim() ||
                null;
        } else if (label) {
            chip = t("mirror.chip_device");
            labelTitle = label;
            deviceSend = label;
        } else {
            chip = t("mirror.chip_send");
        }

        // Unknown-send rows are detected by fingerprint prefix, NOT by
        // the title chain bottoming out: rows persisted before shampoo
        // carry a backend-stamped alias "Unknown send" that would win
        // the chain and defeat the detection (bench catch -- the served
        // bundle was current and the row still rendered the old way).
        // That legacy alias is treated as absent; a user-renamed row
        // keeps its custom alias as the title, hint intact.
        const unknownSend = (sig.fingerprint ?? "").startsWith(
            MIRROR_UNKNOWN_FP_PREFIX,
        );
        const alias =
            unknownSend && sig.alias === "Unknown send" ? "" : sig.alias;

        // Title chain: alias > send label > decoded identity > the S/L
        // diamonds (the panel's established unnamed-signal identity) >
        // the unknown-send title (foreign, never heard, nothing known).
        const chainTitle =
            alias ||
            labelTitle ||
            this._decodedDisplay(sig) ||
            (sig.sl_pattern
                ? [...sig.sl_pattern]
                      .map((ch) => (ch === "L" ? "◆" : "◇"))
                      .join("")
                : null);
        const title = chainTitle || t("mirror.unknown_title");

        // A radio row names its family, or shows no pill: never "RF_RAW",
        // the protocol's internal name (owner 2026-11-14, ruling 4).
        const radio = sig.medium === "rf";
        const pill = radio ? familyShort(sig.rf_family) : (sig.decoded_protocol ?? sig.protocol);
        const pillRaw = !radio && !sig.decoded_protocol;
        const pillTitle = radio ? familyTitle(sig.rf_family) : "";

        const via =
            emitters.length > 2
                ? t("mirror.via_n", { count: emitters.length })
                : viaFull
                  ? t("mirror.via", { name: viaFull })
                  : "";

        // With no receiver of the send's own kind there is no "not heard":
        // nothing could have heard it, and grey on every such row would be
        // alarm without information. The clause says LAST heard (owner
        // bench note): heard_by resets on every send and describes only
        // the most recent one, while the row aggregates many sends --
        // "heard in Office" over-claimed.
        let heard: string | null = null;
        let heardOk = false;
        const by = sig.heard_by ?? [];
        const notHeard = readsNotHeard(sig.medium ?? "ir", by, this._receiverMedia);
        if (notHeard) {
            heard = t("mirror.not_heard");
        } else if (by.length > 0) {
            heardOk = true;
            const where = this._where(by);
            heard =
                where.kind === "areas"
                    ? t("mirror.heard_in", { areas: where.text })
                    : t("mirror.heard_by", { names: where.text });
        }

        return {
            kind: "sent",
            deviceId: this._device?.id ?? "",
            receivers: [],
            notHeard,
            medium: sig.medium ?? "ir",
            text: [
                title,
                pill ?? "",
                viaFull,
                chip,
                sig.decoded_fingerprint ?? "",
                sig.alias ?? "",
            ].join(" "),
            link: this._commandLink(sig, deviceSend),
            sig,
            title,
            pill: pill ?? null,
            pillRaw,
            pillTitle,
            via,
            viaFull,
            emitters,
            chip,
            heard,
            heardOk,
            unknownSend,
        };
    }

    /** Rooms when every receiver has one, else the receivers' names. */
    private _where(receivers: string[]): { kind: "areas" | "names"; text: string } {
        const areas = receivers.map((r) => this._receiverArea(r));
        if (areas.every((a) => a !== null)) {
            return { kind: "areas", text: [...new Set(areas as string[])].join(", ") };
        }
        return {
            kind: "names",
            text: receivers.map((r) => this._friendlyReceiver(r)).join(", "),
        };
    }

    /** A HAIR Device's send links to where it came from: the command
     *  it sent when the row's assignments name it ("<device> /
     *  <command>", the send's own label), else that Device's card when
     *  the Device still exists (a climate state, or a command renamed
     *  since). A send no HAIR Device made, or one whose Device is gone,
     *  is not a link. */
    private _commandLink(sig: UnknownSignal, deviceSend: string | null): RowLink | null {
        if (!deviceSend) return null;
        // A group or a sequence sent from a Device puts its own name in
        // front ("Grouped signal: Candles / Off", "On + Flicker: Candles
        // / On"), so the label is tried whole and after each ": ".
        const labels = [deviceSend];
        for (let i = deviceSend.indexOf(": "); i >= 0; i = deviceSend.indexOf(": ", i + 2)) {
            labels.push(deviceSend.slice(i + 2));
        }
        for (const label of labels) {
            const link = this._linkFor(sig, label);
            if (link) return link;
        }
        return null;
    }

    private _linkFor(sig: UnknownSignal, label: string): RowLink | null {
        const hit = (sig.assigned_to ?? []).find(
            (a) => `${a.device_name} / ${a.command_name}` === label,
        );
        if (hit) {
            return {
                id: hit.device_id,
                focus: hit.command_id,
                label: t("mirror.open_command", {
                    command: hit.command_name,
                    device: hit.device_name,
                }),
            };
        }
        // The Device's name is the label up to its first " / "; a
        // longer name that itself holds " / " is matched whole.
        const named = this._hairDevices.filter(
            (d) => label === d.name || label.startsWith(`${d.name} / `),
        );
        if (named.length === 0) return null;
        // The longest name wins, so "A / B" beats "A" for "A / B / On".
        const longest = Math.max(...named.map((d) => d.name.length));
        const best = named.filter((d) => d.name.length === longest);
        if (best.length !== 1) return null; // two Devices share the name
        return {
            id: best[0].id,
            focus: null,
            label: t("mirror.open_device", { device: best[0].name }),
        };
    }

    /** One heard row: a known button, as the Sniffer counts it. */
    private _heardView(h: MirrorHeardRow): MirrorRowView {
        const sig = h.signal;
        const radio = sig.medium === "rf";
        const pill = radio ? familyShort(sig.rf_family) : (sig.decoded_protocol ?? sig.protocol);
        const receivers = sig.last_heard_by ?? [];
        const rel = relShort(sig.last_seen);
        const when =
            rel === t("rel.just_now") ? rel : t("mirror.ago", { rel });
        const times = tp("mirror.heard_times", sig.hit_count);
        let heard: string;
        if (receivers.length > 0) {
            const where = this._where(receivers);
            heard = t("mirror.heard_line", {
                times,
                when,
                where:
                    where.kind === "areas"
                        ? t("mirror.in_areas", { areas: where.text })
                        : t("mirror.by_receivers", { names: where.text }),
            });
        } else {
            heard = t("mirror.heard_line_nowhere", { times, when });
        }
        const title = h.trigger_name || sig.alias || this._decodedDisplay(sig) || "";
        return {
            kind: "heard",
            triggerId: h.trigger_id,
            deviceId: h.device_id,
            sig,
            title,
            pill: pill ?? null,
            pillRaw: !radio && !sig.decoded_protocol,
            pillTitle: radio ? familyTitle(sig.rf_family) : "",
            via: "",
            viaFull: "",
            emitters: [],
            receivers,
            notHeard: false,
            medium: sig.medium ?? "ir",
            text: [
                title,
                pill ?? "",
                h.remote_name,
                sig.alias ?? "",
                sig.decoded_fingerprint ?? "",
                receivers.map((r) => this._friendlyReceiver(r)).join(" "),
            ].join(" "),
            link: {
                id: h.remote_id ?? TRIGGER_DRAWER_ID,
                focus: h.trigger_id,
                label: t("mirror.open_button", {
                    button: h.trigger_name,
                    remote: h.remote_name,
                }),
            },
            chip: h.remote_name,
            heard,
            heardOk: true,
            unknownSend: false,
        };
    }

    private _rows(): MirrorRowView[] {
        // Latest on top, always, sent and heard mixed. A re-sent identity
        // or a pressed button bumps its row back to the top rather than
        // flashing somewhere mid-list (owner bench note). The Mirror has
        // no manual order -- recency IS its order.
        const rows = [
            ...(this._device?.signals ?? []).map((s) => this._rowView(s)),
            ...this._heard.map((h) => this._heardView(h)),
        ];
        return rows.sort((a, b) =>
            (b.sig.last_seen ?? "").localeCompare(a.sig.last_seen ?? ""),
        );
    }

    private _filteredRows(rows: MirrorRowView[]): MirrorRowView[] {
        return filterRows(rows, this._fs);
    }

    /** The Emitters list: every emitter a send went out through. */
    private _emitterUniverse(rows: MirrorRowView[]): string[] {
        const seen = new Set<string>();
        for (const r of rows) r.emitters.forEach((e) => seen.add(e));
        return [...seen];
    }

    /** The Receivers list: HAIR's receivers, and any a heard row names
     *  that has since gone. */
    private _receiverUniverse(rows: MirrorRowView[]): string[] {
        const seen = new Set<string>(this._receivers.map((r) => r.entity_id));
        for (const r of rows) r.receivers.forEach((e) => seen.add(e));
        return [...seen];
    }

    /** The catalog device a row's actions act on. */
    private _deviceIdOf(sig: UnknownSignal): string | null {
        const heard = this._heard.find((h) => h.signal.id === sig.id);
        return heard ? heard.device_id : (this._device?.id ?? null);
    }

    private _isHeard(sig: UnknownSignal | null): boolean {
        return !!sig && this._heard.some((h) => h.signal.id === sig.id);
    }

    // -----------------------------------------------------------------
    // Dots (identity-aware, v0.5.8)
    // -----------------------------------------------------------------

    private _triggerCountFor(signal: UnknownSignal): number {
        return this._triggers.filter((t) => triggerMatchesSignal(t, signal))
            .length;
    }

    // -----------------------------------------------------------------
    // Row actions -- the Sniffer's vocabulary, minus delete (it's a log)
    // -----------------------------------------------------------------

    private _onAssignClick(signal: UnknownSignal, ev?: Event): void {
        if (!this._deviceIdOf(signal)) return;
        if (!signal.assigned_to?.length) {
            this._assignSignal = { signal, initialMode: "existing" };
            return;
        }
        const btn = ev?.currentTarget as HTMLElement | undefined;
        const rect = btn?.getBoundingClientRect();
        this._assignedPopover = {
            signal,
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
        if (p) this._assignSignal = { signal: p.signal, initialMode: "existing" };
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
        await this._refreshDots();
    }

    private _openTriggerDialog(signal: UnknownSignal, ev?: Event): void {
        const matches = this._triggers.filter((t) =>
            triggerMatchesSignal(t, signal),
        );
        if (matches.length === 0) {
            this._triggerDialog = signal;
            return;
        }
        const btn = ev?.currentTarget as HTMLElement | undefined;
        const rect = btn?.getBoundingClientRect();
        this._triggerPopover = {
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
        if (p) this._triggerDialog = p.signal;
    }

    private _onPopoverEditTrigger(ev: CustomEvent): void {
        const t = ev.detail as IRTrigger | undefined;
        this._closeTriggerPopover();
        if (t) this._triggerEditDialog = t;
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

    private _closeTriggerDialog(): void {
        this._triggerDialog = null;
        this._triggerEditDialog = null;
    }

    private _requestDeleteTrigger(triggerId: string): void {
        this._closeTriggerDialog();
        this._confirmDeleteTriggerId = triggerId;
    }

    private async _confirmDeleteTrigger(): Promise<void> {
        const id = this._confirmDeleteTriggerId;
        this._confirmDeleteTriggerId = null;
        if (!id) return;
        try {
            await this.api.deleteTrigger(id);
            this._triggers = await this.api.listTriggers();
        } catch (err) {
            this._error = t("common.delete_failed", { message: (err as Error).message });
        }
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

    private async _sendTest(e: CustomEvent): Promise<void> {
        if (!this._testDialog) return;
        const signal = this._testDialog;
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
            // A refusal says why in a sentence (a radio code with no
            // frequency, a transmitter that cannot send it).
            const refused = results
                .map((r) => (r.status === "rejected" ? sendRefusal(r.reason) : null))
                .find((m) => m !== null);
            const at = substitutedHz(results);
            if (refused) {
                this._testResult = refused;
            } else if (at !== null && sent > 0) {
                this._testResult = t("mirror.sent_at", { band: bandNumber(at) });
            } else if (sent === total) {
                this._testResult =
                    total === 1
                        ? t("mirror.sent")
                        : t("mirror.sent_all_n", { sent, total });
            } else if (sent === 0) {
                this._testResult = t("mirror.failed");
            } else {
                this._testResult = t("mirror.sent_partial", { sent, total });
            }
        } catch {
            this._testResult = t("mirror.error");
        }
        setTimeout(() => {
            this._testResult = null;
            this._testingSignalId = null;
        }, 3000);
    }

    private async _onSignalEdited(): Promise<void> {
        this._editSignal = null;
        await Promise.all([this._refreshDevice(), this._refreshHeard()]);
    }

    /** Delete clears the ledger entry; the row returns on the next send
     * of the same identity (uniform with the Sniffer's resurrection
     * semantics -- delete is "clear this entry", never "never again").
     * Added on the v0.6.6 bench, reversing the earlier no-delete ruling:
     * stale test entries needed a way out, and resurrection makes
     * removal harmless to the audit.
     *
     * A heard row's Delete is the Sniffer's own (1.7): its
     * catalog row goes, count and all, and comes back on the next press.
     * The trigger is not touched. */
    private async _confirmDeleteSignal(): Promise<void> {
        const sig = this._deleteSignal;
        this._deleteSignal = null;
        const deviceId = sig ? this._deviceIdOf(sig) : null;
        if (!sig || !deviceId) return;
        try {
            await this.api.deleteSignal(deviceId, sig.id);
            await Promise.all([this._refreshDevice(), this._refreshHeard()]);
        } catch (err) {
            this._error = t("common.delete_failed", { message: (err as Error).message });
        }
    }

    // -----------------------------------------------------------------
    // Render
    // -----------------------------------------------------------------

    render() {
        const rows = this._rows();
        const filtered = this._filteredRows(rows);

        return html`
            <div class="toolbar">
                <div class="toolbar-title-group">
                    <span class="toolbar-title">
                        <ha-svg-icon .path=${ICON_MIRROR}></ha-svg-icon>
                        ${t("mirror.title")}
                        ${!this._loading
                            ? html`<span class="toolbar-count"
                                  >(${tp("mirror.signals", rows.length)})</span
                              ><span class="toolbar-tagline"
                                  ><span class="toolbar-dash">- </span>${t("panel.tagline.mirror")}</span
                              >`
                            : ""}
                    </span>
                </div>
                <button
                    class="candy-btn"
                    title=${t("candy.title")}
                    aria-label=${t("candy.title")}
                    @click=${this._openCandy}
                >
                    <ha-svg-icon .path=${ICON_CONSOLE}></ha-svg-icon>
                </button>
            </div>
            ${this._error
                ? html`<div class="error">${this._error}</div>`
                : ""}
            ${this._loading && !this._device && this._heard.length === 0
                ? html`<div class="loading">${t("panel.loading")}</div>`
                : rows.length === 0
                  ? this._renderEmpty()
                  : html`
                        ${this._renderStats(rows)}
                        ${this._renderToolbar(rows)}
                        <div class="rows">
                            ${bothOff(this._fs)
                                ? html`<div class="no-match">
                                      ${t("mirror.both_off")}
                                  </div>`
                                : mediaOff(this._fs)
                                  ? html`<div class="no-match">
                                        ${t("mirror.media_off")}
                                    </div>`
                                  : filtered.length === 0
                                  ? html`<div class="no-match">
                                        ${t("mirror.no_match")}
                                    </div>`
                                  : filtered.map((r) => this._renderRow(r))}
                        </div>
                    `}
            ${this._renderDialogs()}
            ${this._candyOpen
                ? html`<ir-candy-drawer
                      .api=${this.api}
                      .labels=${this._candyLabels()}
                      .zone=${this._candyZone()}
                      .bounds=${findPanelHost(this)}
                      @closed=${() => (this._candyOpen = false)}
                  ></ir-candy-drawer>`
                : ""}
            ${this._history
                ? html`<ir-press-history
                      .api=${this.api}
                      .hass=${this.hass}
                      .triggerId=${this._history.triggerId}
                      .name=${this._history.name}
                      .top=${this._history.top}
                      .left=${this._history.left}
                      .opener=${this._history.opener}
                      .nameOf=${(id: string) => this._friendlyReceiver(id)}
                      @close=${() => (this._history = null)}
                  ></ir-press-history>`
                : nothing}
        `;
    }

    /** A trigger's Button entity, whose last event the Held mark reads. */
    private _buttonEntity(triggerId: string | undefined): string | null {
        if (!triggerId) return null;
        return this._triggers.find((tr) => tr.id === triggerId)?.button_entity_id ?? null;
    }

    /** The caret at the end of a heard row: the row itself still opens
     *  its Remote; the caret opens the button's recent presses. */
    private _renderHistoryButton(triggerId: string, name: string) {
        const open = this._history?.triggerId === triggerId;
        return html`<button
            class="hist-btn ${open ? "open" : ""}"
            title=${t("presses.open")}
            aria-label=${t("presses.open")}
            aria-expanded=${open ? "true" : "false"}
            @click=${(e: Event) => {
                e.stopPropagation();
                this._toggleHistory(triggerId, name, e.currentTarget as HTMLElement);
            }}
        >
            <svg viewBox="0 0 24 24" aria-hidden="true">${svg`<path d=${CHEVRON_RIGHT} />`}</svg>
        </button>`;
    }

    private _toggleHistory(triggerId: string, name: string, button: HTMLElement): void {
        if (this._history?.triggerId === triggerId) {
            this._history = null;
            return;
        }
        const box = button.getBoundingClientRect();
        // Right-aligned under the caret, and kept on screen.
        const left = Math.max(8, Math.min(box.right - 340, window.innerWidth - 348));
        this._history = { triggerId, name, top: box.bottom + 4, left, opener: button };
    }

    /** The Candy Drawer: its own window where it can be, else a dialog
     * over the panel (candy-surface.ts). Opened straight from the click,
     * before any await, so popup blockers let the window through. */
    private _openCandy = (): void => {
        const surface = chooseSurface({
            external: Boolean(this.hass?.auth?.external),
            viewportWidth: window.innerWidth,
        });
        if (
            surface === "popout" &&
            openCandyPopout({
                api: this.api,
                labels: this._candyLabels(),
                zone: this._candyZone(),
                title: `HAIR ${t("candy.title")}`,
            })
        ) {
            return;
        }
        this._candyOpen = true;
    };

    /** HA's profile setting: the browser's zone, or the server's. */
    private _candyZone(): string | undefined {
        return this.hass?.locale?.time_zone === "server"
            ? this.hass?.config?.time_zone || undefined
            : undefined;
    }

    private _candyLabels(): CandyLabels {
        return {
            title: t("candy.title"),
            pause: t("candy.pause"),
            resume: t("candy.resume"),
            queued: (count) => t("candy.queued", { count }),
            clear: t("candy.clear"),
            copy: t("candy.copy"),
            rx: t("candy.rx"),
            tx: t("candy.tx"),
            ir: t("proto.ir"),
            rf: t("proto.rf"),
            known: t("candy.known"),
            unknown: t("candy.unknown"),
            static: t("candy.static"),
            staticHidden: t("candy.static_hidden"),
            jumpLatest: t("candy.jump_latest"),
            opened: t("candy.opened"),
            capped: (count) => t("candy.capped", { count }),
            closed: t("candy.closed"),
            close: t("common.close"),
            copied: t("editor.copied"),
            pressCopy: t("editor.press_copy"),
        };
    }

    private _renderStats(rows: MirrorRowView[]) {
        const notHeard = rows.filter((r) => r.notHeard).length;
        const emitters = this._emitterUniverse(rows);
        const receivers = this._receiverUniverse(rows);
        // Presses heard on known buttons, as the Sniffer counts them.
        const heard = rows
            .filter((r) => r.kind === "heard")
            .reduce((n, r) => n + (r.sig.hit_count ?? 0), 0);
        const last = this._device?.last_seen;
        return html`
            <div class="stats">
                <div class="stat">
                    <div class="v">${this._device?.hit_count ?? 0}</div>
                    <div class="l">${t("mirror.stat_sends")}</div>
                </div>
                ${this._hasReceivers
                    ? html`
                          <div class="stat">
                              <div class="v">${heard}</div>
                              <div class="l">${t("mirror.stat_heard")}</div>
                          </div>
                      `
                    : ""}
                ${this._hasReceivers
                    ? html`
                          <div class="stat">
                              <div class="v ${notHeard ? "warn" : ""}">
                                  ${notHeard}
                              </div>
                              <div class="l">${t("mirror.stat_not_heard")}</div>
                          </div>
                      `
                    : ""}
                <div class="stat">
                    <div class="v">${emitters.length} / ${receivers.length}</div>
                    <div class="l">${t("mirror.stat_emitters_receivers")}</div>
                </div>
                <div class="stat">
                    <div class="v">${rows.length}</div>
                    <div class="l">${t("mirror.stat_signals")}</div>
                </div>
                <span class="updated">
                    ${this._hasReceivers
                        ? last
                            ? relShort(last) === t("rel.just_now")
                                ? t("mirror.last_send_just")
                                : t("mirror.last_send_ago", { rel: relShort(last) })
                            : ""
                        : t("mirror.no_receivers")}
                </span>
            </div>
        `;
    }

    /** The filter header (sent and heard, 1.7): Search, the Emitters
     * and Receivers split pills, Not heard, and the IR / RF glyphs at
     * the far right.
     *
     * History, kept because it was decided twice. Until 1.7 this row
     * was four pills holding ONE value (All, Not heard, or one
     * emitter), and multi-select had been tried in two rounds and set
     * aside, the search box being the answer for several emitters at
     * once. 1.7 reverses that: heard rows made the Mirror two lists in
     * one, and the split pills filter each by its own devices. The row still does not grow with the house: two pills,
     * whatever the number of emitters or receivers; only their lists
     * get longer, and those scroll past 280px. The rules themselves
     * are plain functions in mirror-filter.ts, run under node in
     * test_mirror_filter_js.py.
     */
    private _renderToolbar(rows: MirrorRowView[]) {
        const notHeard = rows.filter((r) => r.notHeard).length;
        const emitters = this._emitterUniverse(rows);
        const receivers = this._receiverUniverse(rows);
        const nhEnabled = notHeardEnabled(this._fs);
        return html`
            <div class="filter-bar">
                <div class="search-pill-wrap">
                    <svg class="search-icon" viewBox="0 0 24 24" fill="none"
                        stroke="currentColor" stroke-width="2"
                        stroke-linecap="round" stroke-linejoin="round"
                        aria-hidden="true">
                        <circle cx="11" cy="11" r="7"></circle>
                        <line x1="20" y1="20" x2="16" y2="16"></line>
                    </svg>
                    <input
                        class="chip-search search-pill"
                        type="text"
                        placeholder=${t("mirror.search")}
                        .value=${this._fs.search}
                        @input=${(e: Event) => {
                            this._fs = {
                                ...this._fs,
                                search: (e.target as HTMLInputElement).value,
                            };
                        }}
                    />
                </div>
                ${this._renderSplitPill("emitters", emitters, rows)}
                ${this._renderSplitPill("receivers", receivers, rows)}
                ${this._hasReceivers
                    ? html`
                          <button
                              class="chip filter fchip warnc ${this._fs.notHeard && nhEnabled ? "on" : ""}"
                              aria-pressed=${this._fs.notHeard && nhEnabled ? "true" : "false"}
                              ?disabled=${!nhEnabled}
                              @click=${() =>
                                  (this._fs = { ...this._fs, notHeard: !this._fs.notHeard })}
                          >
                              <span class="dot"></span>
                              ${t("mirror.filter_not_heard", { count: notHeard })}
                          </button>
                      `
                    : ""}
                ${this._renderMediaGlyphs()}
            </div>
        `;
    }

    /** The IR and RF filter glyphs at the far right: the other tabs'
     * own control and look (filterGlyphStyles), each glyph its own on
     * and off, both on to start, remembered in this browser like the
     * Sniffer's. */
    private _renderMediaGlyphs() {
        const glyphs: { kind: keyof MediaShow; label: string; medium: Medium }[] = [
            { kind: "ir", label: t("sniffer.filter.infrared"), medium: "ir" },
            { kind: "rf", label: t("sniffer.filter.radio"), medium: "rf" },
        ];
        const show = this._fs.media;
        return html`<div class="show-glyphs" role="group" aria-label=${t("sniffer.filter.label")}>
            ${glyphs.map(
                (g) => html`<button
                    class="show-glyph ${show[g.kind] ? "on" : ""}"
                    aria-pressed=${show[g.kind] ? "true" : "false"}
                    aria-label=${g.label}
                    title=${g.label}
                    @click=${() => {
                        this._fs = toggleMedium(this._fs, g.kind);
                        saveMediaShow(browserStorage(), "mirror", this._fs.media);
                    }}
                >
                    ${renderProtoGlyph(g.medium, 18)}
                </button>`,
            )}
        </div>`;
    }

    /** One split pill: the body turns its group on and off, the caret
     * opens its ticked list with All and None. The caret is the
     * capture-receiver chip's own (splitCaretStyles). */
    private _renderSplitPill(
        group: SplitGroup,
        universe: string[],
        rows: MirrorRowView[],
    ) {
        const state: GroupState = this._fs[group];
        const { picked, total } = pillCount(state, universe);
        const word = group === "emitters" ? "emitters" : "receivers";
        const label =
            picked === null
                ? t(`mirror.filter_${word}`, { count: total })
                : t(`mirror.filter_${word}_of`, { picked, count: total });
        const open = this._menuOpen === group;
        const counts = new Map<string, number>();
        for (const r of rows) {
            const members = group === "emitters" ? r.emitters : r.receivers;
            for (const m of members) counts.set(m, (counts.get(m) ?? 0) + 1);
        }
        const name = (id: string) =>
            group === "receivers" ? this._friendlyReceiver(id) : id;
        return html`
            <div class="split-wrap" data-group=${group}>
                <span class="split chip filter fchip ${state.on ? "on" : ""}">
                    <button
                        class="split-body"
                        aria-pressed=${state.on ? "true" : "false"}
                        @click=${() => this._setGroup(group, toggleGroup(state))}
                    >
                        <span class="dot"></span>
                        <span class="split-label">${label}</span>
                    </button>
                    <button
                        class="caret-btn ${open ? "open" : ""}"
                        title=${t(`mirror.choose_${word}`)}
                        aria-label=${t(`mirror.choose_${word}`)}
                        aria-haspopup="menu"
                        aria-expanded=${open ? "true" : "false"}
                        @click=${() => this._toggleMenu(group)}
                    >
                        <svg class="caret" viewBox="0 0 24 24" aria-hidden="true">${svg`<path d=${SPLIT_CARET} />`}</svg>
                    </button>
                </span>
                ${open
                    ? html`
                          <div class="split-menu" role="menu">
                              <div class="split-all-none">
                                  <button
                                      class="split-cmd"
                                      role="menuitem"
                                      @click=${() => this._setGroup(group, pickAll(state))}
                                  >${t("mirror.pick_all")}</button>
                                  <button
                                      class="split-cmd"
                                      role="menuitem"
                                      @click=${() => this._setGroup(group, pickNone(state))}
                                  >${t("mirror.pick_none")}</button>
                              </div>
                              <div class="div" role="separator"></div>
                              ${universe.map((id) => {
                                  const ticked = isTicked(state, id);
                                  return html`<button
                                      class="split-option ${ticked ? "picked" : ""}"
                                      role="menuitemcheckbox"
                                      aria-checked=${ticked ? "true" : "false"}
                                      title=${name(id)}
                                      @click=${() =>
                                          this._setGroup(group, tick(state, id, universe))}
                                  >
                                      <span class="tick">${ticked
                                          ? html`<svg class="check" viewBox="0 0 24 24" aria-hidden="true">${svg`<path d=${SPLIT_CHECK} />`}</svg>`
                                          : nothing}</span>
                                      <span class="rname">${name(id)}</span>
                                      <span class="rcount">${counts.get(id) ?? 0}</span>
                                  </button>`;
                              })}
                          </div>
                      `
                    : nothing}
            </div>
        `;
    }

    private _setGroup(group: SplitGroup, next: GroupState): void {
        this._fs = { ...this._fs, [group]: next };
    }

    private _toggleMenu(group: SplitGroup): void {
        if (this._menuOpen === group) {
            this._closeMenu();
            return;
        }
        const wasOpen = this._menuOpen !== null;
        this._menuOpen = group;
        if (!wasOpen) {
            // Outside-click and Escape both close, and both are captured
            // on the document because the click that closes can land
            // anywhere, including inside another shadow root.
            document.addEventListener("click", this._onDocClick, true);
            document.addEventListener("keydown", this._onMenuKeydown, true);
        }
    }

    private _closeMenu(): void {
        if (this._menuOpen === null) return;
        this._menuOpen = null;
        document.removeEventListener("click", this._onDocClick, true);
        document.removeEventListener("keydown", this._onMenuKeydown, true);
    }

    /** Anything outside the open pill and its list closes the list.
     * composedPath is what makes this work across the shadow boundary:
     * event.target from out here is the host, not the inner button. */
    private _onDocClick = (e: Event): void => {
        const wrap = this.renderRoot.querySelector(
            `.split-wrap[data-group="${this._menuOpen}"]`,
        );
        if (wrap && e.composedPath().includes(wrap)) return;
        this._closeMenu();
    };

    /** Escape closes AND hands focus back to the caret -- closing into
     * nothing would strand a keyboard user mid-row. */
    private _onMenuKeydown = (e: KeyboardEvent): void => {
        if (e.key !== "Escape") return;
        e.stopPropagation();
        const group = this._menuOpen;
        this._closeMenu();
        const caret = this.renderRoot.querySelector(
            `.split-wrap[data-group="${group}"] .caret-btn`,
        ) as HTMLElement | null;
        caret?.focus();
    };

    private _renderRow(r: MirrorRowView) {
        const sig = r.sig;
        const bloom = this._bloomIds.has(sig.id);
        // A radio row has no code text; its frame is what it sends.
        const actionable = !!sig.code || sig.medium === "rf";
        const isTesting = this._testingSignalId === sig.id;
        const heardRow = r.kind === "heard";
        // Both counts are optional on the wire and mean 1 when absent.
        // The indicators below only render above 1, so the fallback never
        // reaches a tooltip; binding them here is what gives TypeScript
        // the narrowing it cannot infer from a `??` inside the guard.
        const sendCount = sig.send_count ?? 1;
        const repeatCount = sig.repeat_count ?? 1;
        const band =
            sig.medium === "rf" && sig.rf_frequency_hz
                ? bandLabel(sig.rf_frequency_hz)
                : null;
        // The glyph stack: the IR / RF glyph over the direction arrow,
        // one name for both ("IR, sent").
        const stackLabel = `${protoLabel(sig.medium ?? "ir", band)}, ${t(
            heardRow ? "mirror.dir_heard" : "mirror.dir_sent",
        )}`;
        const inner = html`
            <span class="dir-stack kind-${r.kind}" role="img" aria-label=${stackLabel} title=${stackLabel}>
                ${renderProtoGlyph(sig.medium ?? "ir", 16, band)}
                <svg class="dir-arrow" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
                    ${svg`<path d=${heardRow ? TRAY_DOWN : TRAY_UP} />`}
                </svg>
            </span>
            <div class="mrow-main">
                <div class="mrow-title">
                    <span class="name">${r.title}</span>
                    ${r.pill
                        ? html`<span
                              class="pill ${r.pillRaw ? "raw" : ""}"
                              title=${r.pillTitle || nothing}
                              >${r.pill}</span
                          >`
                        : ""}
                    ${heardRow
                        ? html`<ir-held-pill
                              .hass=${this.hass}
                              .entityId=${this._buttonEntity(r.triggerId)}
                          ></ir-held-pill>`
                        : html`<ir-tx-knobs
                              .sendCount=${sendCount}
                              .spacingMs=${sig.send_spacing_ms ?? null}
                              .repeatCount=${repeatCount}
                              .decoded=${!!sig.decoded_protocol}
                              .protocol=${sig.decoded_protocol}
                              .sendsKey=${"mirror.sends_times"}
                          ></ir-tx-knobs>`}
                </div>
                ${r.unknownSend
                    ? html`
                          <div class="mrow-hint">
                              ${t("mirror.unknown_hint").split("{name}")[0]}<em
                                  class="hint-emitter"
                                  >${r.emitters[0] ?? t("mirror.the_blaster")}</em
                              >${t("mirror.unknown_hint").split("{name}")[1] ?? ""}
                          </div>
                      `
                    : heardRow
                      ? html`
                            <div class="mrow-sub">
                                <span class="heard-line" title=${r.heard ?? ""}
                                    >${r.heard}</span
                                >
                                <span class="src-chip">${r.chip}</span>
                            </div>
                        `
                      : html`
                            <div class="mrow-sub">
                                ${r.via
                                    ? html`<span class="via" title=${r.viaFull}
                                          >${r.via}</span
                                      >`
                                    : ""}
                                ${r.heard !== null
                                    ? html`
                                          <span class="arrow"
                                              >&#10142;</span
                                          >
                                          <span
                                              class=${r.heardOk
                                                  ? "heard"
                                                  : "not-heard"}
                                              title=${r.heard}
                                              >${r.heard}</span
                                          >
                                      `
                                    : ""}
                                <span class="src-chip">${r.chip}</span>
                            </div>
                        `}
            </div>
            <span class="counts"
                >${heardRow
                    ? ""
                    : html`${sig.hit_count}
                      ${sig.hit_count === 1 ? "send" : "sends"}${sig.last_seen
                          ? html` &middot; ${relShort(sig.last_seen)}`
                          : ""}`}</span
            >
        `;
        const link = r.link;
        return html`
            <div class="mrow kind-${r.kind} ${link ? "linked" : ""} ${bloom ? "bloom" : ""}">
                ${link
                    ? html`<a
                          class="mrow-link"
                          href="#"
                          aria-label=${link.label}
                          title=${link.label}
                          @click=${(e: Event) => {
                              e.preventDefault();
                              this._navigate(link);
                          }}
                          >${inner}${heardRow
                              ? nothing
                              : html`<svg class="go" viewBox="0 0 24 24" aria-hidden="true">${svg`<path d=${CHEVRON_RIGHT} />`}</svg>`}</a
                      >`
                    : html`<div class="mrow-link">${inner}</div>`}
                ${heardRow && r.triggerId
                    ? this._renderHistoryButton(r.triggerId, r.title)
                    : nothing}
                    <span class="mrow-btns">
                    <button
                        class="action-btn assign-btn"
                        ?disabled=${!actionable}
                        title=${!actionable
                            ? t("mirror.assign_disabled")
                            : sig.assignment_count && sig.assigned_to?.length
                              ? sig.assignment_count === 1
                                  ? t("mirror.assigned_one", {
                                        device: sig.assigned_to[0].device_name,
                                        command: sig.assigned_to[0].command_name,
                                    })
                                  : t("mirror.assigned_n", { count: sig.assignment_count }) + `\n- ${sig.assigned_to.map((a) => `${a.device_name} / ${a.command_name}`).join("\n- ")}`
                              : t("mirror.assign_title")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._onAssignClick(sig, e);
                        }}
                    >${t("assign.assign")}<ir-count-dot
                            color="green"
                            .count=${sig.assignment_count ?? 0}
                        ></ir-count-dot></button>
                    <button
                        class="action-btn test-btn"
                        ?disabled=${!actionable || isTesting}
                        title=${actionable
                            ? t("mirror.test_title")
                            : t("mirror.test_disabled")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._testDialog = sig;
                        }}
                    >${isTesting
                        ? (this._testResult ?? t("mirror.sending"))
                        : t("mirror.test")}</button>
                    <button
                        class="action-btn trigger-btn"
                        ?disabled=${!actionable}
                        title=${!actionable
                            ? t("mirror.trigger_disabled")
                            : this._triggerCountFor(sig) > 0
                              ? t("mirror.trigger_edit")
                              : t("mirror.trigger_create")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            this._openTriggerDialog(sig, e);
                        }}
                    >${t("cmdrow.trigger")}<ir-count-dot
                            color="yellow"
                            .count=${this._triggerCountFor(sig)}
                        ></ir-count-dot></button>
                    <span class="edit-trash-group">
                        ${actionable
                            ? renderEditBtn((e: Event) => {
                                  e.stopPropagation();
                                  this._editSignal = sig;
                              }, t("cmdrow.edit_code"))
                            : ""}
                        <button
                            class="trash-btn"
                            title=${t(heardRow ? "mirror.delete_heard_title" : "mirror.delete_title")}
                            aria-label=${t(heardRow ? "mirror.delete_heard_title" : "mirror.delete_title")}
                            @click=${(e: Event) => {
                                e.stopPropagation();
                                this._deleteSignal = sig;
                            }}
                        >
                            <ha-svg-icon
                                .path=${ICON_TRASH}
                                .viewBox=${TRASH_VIEWBOX}
                            ></ha-svg-icon>
                        </button>
                    </span>
                    </span>
            </div>
        `;
    }

    /** A row's link: open the Devices tab on the card that holds the
     * row's command or trigger, and bring that row into view. */
    private _navigate(link: RowLink): void {
        this.dispatchEvent(
            new CustomEvent("navigate-row", {
                detail: { id: link.id, focus: link.focus },
                bubbles: true,
                composed: true,
            }),
        );
    }

    private _renderEmpty() {
        return html`
            <div class="empty">
                <ha-svg-icon
                    class="empty-icon"
                    .path=${ICON_MIRROR}
                ></ha-svg-icon>
                <div class="empty-title">${t("mirror.empty_title")}</div>
                <div class="empty-sub">
                    ${t("mirror.empty_sub")}
                </div>
            </div>
        `;
    }

    private _renderDialogs() {
        return html`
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
                      .signalFingerprint=${this._triggerDialog.fingerprint}
                      .byteHash=${this._triggerDialog.byte_hash ?? null}
                      .decodedFingerprint=${this._triggerDialog.decoded_fingerprint ?? null}
                      .protocol=${this._triggerDialog.protocol}
                      .code=${this._triggerDialog.code}
                      .slPattern=${this._triggerDialog.sl_pattern ?? null}
                      .alias=${this._triggerDialog.alias || null}
                      .mirrorContext=${!this._isHeard(this._triggerDialog)}
                      @trigger-saved=${this._onTriggerSaved}
                      @closed=${this._closeTriggerDialog}
                  ></ir-trigger-dialog>`
                : ""}
            ${this._triggerEditDialog
                ? html`<ir-trigger-dialog
                      .api=${this.api}
                      .trigger=${this._triggerEditDialog}
                      .mirrorContext=${true}
                      @trigger-saved=${this._onTriggerSaved}
                      @closed=${this._closeTriggerDialog}
                      @trigger-delete=${(e: CustomEvent) =>
                          this._requestDeleteTrigger(e.detail.triggerId)}
                  ></ir-trigger-dialog>`
                : ""}
            ${this._confirmDeleteTriggerId
                ? html`<ir-confirm-dialog
                      title=${t("mirror.del_trigger_title")}
                      message=${t("mirror.del_trigger_msg")}
                      confirmLabel=${t("common.delete")}
                      .destructive=${true}
                      @confirmed=${this._confirmDeleteTrigger}
                      @closed=${() => (this._confirmDeleteTriggerId = null)}
                  ></ir-confirm-dialog>`
                : ""}
            ${this._deleteSignal
                ? html`<ir-confirm-dialog
                      title=${t("mirror.clear_title")}
                      message=${this._isHeard(this._deleteSignal)
                          ? t("mirror.clear_heard_msg")
                          : t("mirror.clear_msg")}
                      confirmLabel=${t("common.delete")}
                      .destructive=${true}
                      @confirmed=${this._confirmDeleteSignal}
                      @closed=${() => (this._deleteSignal = null)}
                  ></ir-confirm-dialog>`
                : ""}
            ${this._assignSignal && this._deviceIdOf(this._assignSignal.signal)
                ? html`<ir-assign-signal-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .unknownDeviceId=${this._deviceIdOf(this._assignSignal.signal)}
                      .signal=${this._assignSignal.signal}
                      .suggestedDeviceName=${""}
                      .initialMode=${this._assignSignal.initialMode}
                      @signal-assigned=${this._onSignalAssigned}
                      @closed=${() => (this._assignSignal = null)}
                  ></ir-assign-signal-dialog>`
                : ""}
            ${this._editSignal && this._deviceIdOf(this._editSignal)
                ? this._editSignal.medium === "rf"
                    ? html`<ir-rf-editor
                          .api=${this.api}
                          .deviceId=${this._deviceIdOf(this._editSignal)}
                          .signalId=${this._editSignal.id}
                          .initialFrame=${this._editSignal.raw_timings ?? []}
                          .initialFrequencyHz=${this._editSignal.rf_frequency_hz ?? null}
                          .initialFrequencySource=${this._editSignal.rf_frequency_source ?? null}
                          .initialGapUs=${this._editSignal.rf_frame_gap_us ?? null}
                          .initialAlias=${this._editSignal.alias ?? ""}
                          .initialSendCount=${assignSendCount(this._editSignal)}
                          .repeatsObserved=${this._editSignal.rf_repeats_observed ?? null}
                          .initialFamily=${this._editSignal.rf_family ?? null}
                          @signal-edited=${this._onSignalEdited}
                          @delete-requested=${() => {
                              const sig = this._editSignal;
                              this._editSignal = null;
                              this._deleteSignal = sig;
                          }}
                          @closed=${() => (this._editSignal = null)}
                      ></ir-rf-editor>`
                    : html`<ir-signal-editor
                      .api=${this.api}
                      .deviceId=${this._deviceIdOf(this._editSignal)}
                      .signalId=${this._editSignal.id}
                      .initialPronto=${this._editSignal.code_export ??
                          this._editSignal.code ??
                          ""}
                      .initialAlias=${this._editSignal.alias ?? ""}
                      .initialSendCount=${this._editSignal.send_count ?? 1}
                      .initialSendSpacingMs=${this._editSignal
                          .send_spacing_ms ?? null}
                      .initialSendSpacingBlockUs=${this._editSignal
                          .send_spacing_block_us ?? null}
                      .initialDitto=${this._editSignal.repeat_count ?? 1}
                      .initialObservedRepeatCount=${this._editSignal
                          .observed_repeat_count ?? 0}
                      .hasTrigger=${this._triggerCountFor(this._editSignal) > 0}
                      @signal-edited=${this._onSignalEdited}
                      @delete-requested=${() => {
                          const sig = this._editSignal;
                          this._editSignal = null;
                          this._deleteSignal = sig;
                      }}
                      @closed=${() => (this._editSignal = null)}
                  ></ir-signal-editor>`
                : ""}
            ${this._testDialog
                ? html`<ir-test-emitter-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .value=${this._testEmitters}
                      .media=${[this._testDialog.medium ?? "ir"]}
                      .rfFrequencyHz=${this._testDialog.rf_frequency_hz ?? null}
                      @emitters-changed=${(e: CustomEvent) =>
                          (this._testEmitters = e.detail.value)}
                      @send=${this._sendTest}
                      @closed=${() => (this._testDialog = null)}
                  ></ir-test-emitter-dialog>`
                : ""}
        `;
    }

    static styles = [
        headerChipStyles,
        splitCaretStyles,
        actionChipStyles,
        protoGlyphStyles,
        filterGlyphStyles,
        trashButtonStyles,
        editButtonStyles,
        bloomStyles,
        css`
            /* Edit + trash sit as one unit, hover boxes butted with
               zero gap -- same pairing ir-command-row.ts's device-
               detail rows use (edit-and-actions bench passes,
               2026-08-11), rolled out here unchanged. */
            .edit-trash-group {
                display: inline-flex;
                align-items: center;
                gap: 0;
            }
            /* The glyph stack's two greys (1.7): a send in the
               brighter one, a press heard in the light one. The IR / RF
               glyph takes its row's shade. */
            :host {
                display: block;
                --hair-mirror-sent: var(--secondary-text-color);
                --hair-mirror-heard: color-mix(in srgb, var(--secondary-text-color) 50%, transparent);
            }
            .loading,
            .no-match {
                text-align: center;
                color: var(--secondary-text-color);
                padding: 24px;
            }

            /* Signpost 3, fourth revision (2026-08-16): matches
               ir-device-list.ts's Devices/Remotes toolbar exactly
               (owner ruling) -- icon + uppercase title + count +
               inline dash-tagline, all one line. */
            .toolbar {
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 12px;
                flex-wrap: wrap;
                gap: 8px;
            }
            .toolbar-title-group {
                display: flex;
                /* Basis 0 so the title never pushes the Candy Drawer's
                   button onto a line of its own; the tagline wraps
                   inside the title instead. */
                flex: 1 1 0%;
                min-width: 0;
            }
            /* The Candy Drawer's button: top right of the title row,
               always there, rows or not, at every width. */
            .candy-btn {
                flex: none;
                align-self: flex-start;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 32px;
                height: 32px;
                padding: 0;
                border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
                border-radius: 6px;
                background: transparent;
                color: var(--secondary-text-color, #727272);
                cursor: pointer;
            }
            .candy-btn:hover {
                color: var(--primary-text-color, #212121);
                border-color: var(--secondary-text-color, #727272);
            }
            .candy-btn ha-svg-icon {
                --mdc-icon-size: 20px;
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
                color: #607d8b;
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
            .error {
                color: var(--error-color, #db4437);
                padding: 8px 0;
            }

            /* Stats strip: the silver sheen lives here, as texture.
               Deliberately slim (owner bench note: less air above and
               below) -- values and labels sit on one line per stat. */
            .stats {
                display: flex;
                align-items: baseline;
                gap: 22px;
                background: var(--secondary-background-color);
                border: 1px solid var(--divider-color);
                border-radius: 8px;
                padding: 6px 14px;
                margin-bottom: 12px;
                background-image: linear-gradient(
                    105deg,
                    transparent 42%,
                    rgba(144, 164, 174, 0.12) 50%,
                    transparent 58%
                );
            }
            .stat {
                display: flex;
                align-items: baseline;
                gap: 5px;
            }
            .stat .v {
                font-size: 15px;
                font-weight: 600;
                color: var(--primary-text-color);
            }
            .stat .l {
                font-size: 10.5px;
                color: var(--secondary-text-color);
                letter-spacing: 0.4px;
            }
            .stat .v.warn {
                color: #e65100;
            }
            .stats .updated {
                margin-left: auto;
                font-size: 11.5px;
                color: var(--secondary-text-color);
            }

            /* Toolbar (1.7): Search, Emitters, Receivers, Not heard,
               and the IR / RF glyphs at the far right. The row cannot
               grow with the house: it holds the same pills however
               many emitters and receivers exist; only the split pills'
               own lists get longer. */
            /* Its own class, NOT .toolbar. That name already belongs
               to the page header row above, whose rule declares
               justify-content: space-between -- and with equal
               specificity the later rule won, spreading these four
               fixed-width pills across the full width. The old filter
               row survived the collision only because its search input
               was flex: 1 1 180px and ate the slack, so the
               space-between never had anywhere to push. Fixed widths
               made it visible. */
            .filter-bar {
                display: flex;
                gap: 8px;
                align-items: center;
                margin-bottom: 14px;
                flex-wrap: wrap;
                position: relative;
            }
            /* The filter chips are the header's .chip (headerChipStyles,
               ir-header-chip-styles.ts): one size, one "on" state, one
               dot, shared with the device pages' Emitters and Pin rows
               and the Sniffer's Listen row (chip size pass,
               2026-10-17). What stays here is the Mirror's own: the
               tones (Emitters and Receivers green, Not heard amber,
               1.7), and the dot showing its tone
               faintly while off, so Not heard reads as a warning
               before it is picked. */
            .fchip {
                --tone: #2e7d32;
                flex: none;
            }
            .fchip .dot {
                background: color-mix(in srgb, var(--tone) 55%, #4d5359);
            }
            .fchip.warnc {
                --tone: #e65100;
            }
            /* The split pills (Emitters, Receivers): one chip, its body
               a button that turns the group on and off, its caret the
               capture-receiver chip's own (splitCaretStyles). Off is
               the chip's resting outline and grey; on and narrowed
               share the one green look. */
            .split-wrap {
                position: relative;
                flex: none;
            }
            .chip.split {
                padding: 0;
                gap: 0;
                overflow: hidden;
                --split-fg: var(--secondary-text-color);
                --split-bg: transparent;
            }
            .chip.split.on {
                --split-fg: var(--tone);
            }
            /* Off is off at a glance: a grey dot,
               no green edge, and a hover that only brightens the grey.
               An on pill keeps the shared green hover. */
            .chip.split:not(.on) .dot {
                background: color-mix(in srgb, var(--secondary-text-color) 55%, transparent);
            }
            .chip.split.filter:not(.on):hover:not(:disabled) {
                border-color: color-mix(in srgb, var(--secondary-text-color) 70%, transparent);
                color: var(--primary-text-color);
                --split-fg: var(--primary-text-color);
            }
            .split-body {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                padding: 3px 8px 3px 8px;
                border: none;
                background: none;
                font: inherit;
                color: inherit;
                cursor: pointer;
                max-width: 220px;
            }
            .split-body:focus-visible {
                outline: none;
                box-shadow: inset 0 0 0 1px var(--split-fg);
                border-radius: 14px 0 0 14px;
            }
            .split-label {
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .chip.split .caret-btn {
                border-radius: 0 14px 14px 0;
                padding: 0 6px 0 4px;
            }
            /* Only these lists ever grow, and past 280px only they
               scroll -- never the pill row above them. */
            .split-menu {
                position: absolute;
                top: calc(100% + 6px);
                left: 0;
                min-width: 260px;
                /* The rows ellipsize their name, which needs something
                   to ellipsize AGAINST; the full name is each row's
                   title. */
                max-width: 420px;
                max-height: 280px;
                overflow-y: auto;
                background: var(--card-background-color);
                border: 1px solid var(--divider-color);
                border-radius: 10px;
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
                z-index: 30;
                padding: 6px;
            }
            .split-all-none {
                display: flex;
                gap: 4px;
            }
            .split-cmd {
                flex: 1;
                padding: 6px 10px;
                border: none;
                border-radius: 6px;
                background: none;
                cursor: pointer;
                font: inherit;
                font-size: 12.5px;
                color: var(--primary-color);
                text-align: center;
            }
            .split-cmd:hover,
            .split-cmd:focus-visible {
                outline: none;
                background: var(--secondary-background-color);
            }
            .split-menu .div {
                margin: 5px 0;
            }
            /* A real button per row, not a click-only div: Tab reaches
               each one and Enter or Space activates it for free. */
            .split-option {
                width: 100%;
                padding: 7px 10px;
                border: none;
                border-radius: 6px;
                background: none;
                cursor: pointer;
                font-size: 12.5px;
                font-family: inherit;
                color: var(--primary-text-color);
                display: flex;
                align-items: center;
                gap: 8px;
                text-align: left;
            }
            .split-option:hover,
            .split-option:focus-visible {
                outline: none;
                background: var(--secondary-background-color);
            }
            .split-option .tick {
                width: 15px;
                height: 15px;
                flex: none;
                display: inline-flex;
            }
            .split-option .check {
                margin-left: 0;
                fill: #2e7d32;
            }
            .split-option .rname {
                flex: 1;
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .split-option .rcount {
                color: var(--secondary-text-color);
                font-size: 11.5px;
                flex: none;
            }
            /* IR / RF at the far right of the row: the other tabs'
               glyphs (filterGlyphStyles), pushed to the end. */
            .show-glyphs {
                margin-left: auto;
                display: inline-flex;
                align-items: center;
                gap: 2px;
            }
            /* Search is the shared .chip-search (headerChipStyles), the
               chips' own height and rounding, so the row reads as one
               height; here it keeps a fixed width that neither grows
               nor gets squeezed, and room on the left for its icon. */
            .search-pill-wrap {
                position: relative;
                flex: 0 0 190px;
            }
            .search-pill-wrap .search-icon {
                position: absolute;
                left: 11px;
                top: 50%;
                transform: translateY(-50%);
                width: 12px;
                height: 12px;
                color: var(--secondary-text-color);
                pointer-events: none;
            }
            input.search-pill {
                --tone: #607d8b;
                width: 100%;
                padding: 0 10px 0 28px;
            }

            /* Rows: each send is its own rounded card (owner bench note),
               matching the card language of the Devices, Sniffer, and
               Clipper surfaces instead of a welded table. */
            .rows {
                display: flex;
                flex-direction: column;
                gap: 8px;
            }
            .mrow {
                display: flex;
                align-items: center;
                gap: 12px;
                padding: 10px 16px;
                border: 1px solid var(--divider-color);
                border-radius: 10px;
                background: var(--card-background-color);
                /* Carries the soft exit after the bloom class drops --
                   same durations as the trigger card. */
                transition: box-shadow 300ms ease, border-color 300ms ease,
                            background 400ms ease;
            }
            /* Only a row that goes somewhere answers the pointer, so a
               row with nowhere to go reads as plain, not broken: the
               link's card lifts its edge and lights its chevron on
               hover; a plain row does nothing at all. */
            .mrow.linked:hover {
                background: var(--secondary-background-color);
                border-color: color-mix(in srgb, var(--primary-color) 45%, var(--divider-color));
            }
            /* The chevron at the end of a link, faint at rest, so a
               link reads as one before the pointer reaches it. */
            .mrow-link .go {
                flex: none;
                width: 18px;
                height: 18px;
                margin-left: -4px;
                fill: color-mix(in srgb, var(--secondary-text-color) 55%, transparent);
                transition: fill 140ms ease, transform 140ms ease;
            }
            .mrow.linked:hover .go {
                fill: var(--primary-color);
                transform: translateX(2px);
            }
            /* A heard row's caret: its own button, which opens the
               button's recent presses (ir-press-history.ts). */
            .hist-btn {
                flex: none;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                width: 28px;
                height: 28px;
                margin-left: -6px;
                padding: 0;
                border: none;
                border-radius: 50%;
                background: none;
                color: color-mix(in srgb, var(--secondary-text-color) 75%, transparent);
                cursor: pointer;
            }
            .hist-btn svg {
                width: 20px;
                height: 20px;
                fill: currentColor;
                transition: transform 140ms ease;
            }
            .hist-btn:hover,
            .hist-btn:focus-visible,
            .hist-btn.open {
                outline: none;
                color: var(--primary-text-color);
                background: var(--secondary-background-color);
            }
            .hist-btn.open svg {
                transform: rotate(90deg);
            }
            .mrow-title ir-held-pill {
                margin-left: 2px;
            }
            /* The silver bloom a send makes while you watch: the WHOLE
               card glows and fades (owner bench note -- the old left-edge
               chip read as a sliver). Now rides the shared .bloom class
               (ir-bloom-styles.ts, Track B bloom extraction) -- same
               shape and timing the trigger row/card use, silver here via
               these three custom-property overrides instead of the
               module's gold default. The old mirror-bloom keyframes and
               the .mrow.bloom border/background "snap-back" base rule
               (a one-more-pass-before-fade flourish) are retired with
               it: the shared module doesn't reproduce that nuance for
               any of its three consumers, trading a small polish detail
               for one real animation instead of three drifting copies. */
            .mrow.bloom {
                --bloom-rgb: 144, 164, 174;
                --bloom-peak: #b0bec5;
                --bloom-edge: #90a4ae;
            }
            .mrow-main {
                min-width: 0;
            }
            /* Everything left of the buttons (1.7): one link
               when the row has somewhere to go, the same box when it
               has not. */
            .mrow-link {
                flex: 1;
                min-width: 0;
                display: flex;
                align-items: center;
                gap: 12px;
                color: inherit;
                text-decoration: none;
                border-radius: 6px;
            }
            a.mrow-link {
                cursor: pointer;
            }
            /* A link reads as one at rest: its name carries a faint
               dotted underline, solid on hover. */
            a.mrow-link .name {
                /* Room under the text for the line: the name clips its
                   overflow, which would cut it off on a row whose title
                   holds no pill to make the line taller. */
                padding-bottom: 4px;
                margin-bottom: -4px;
                text-decoration: underline dotted;
                text-decoration-color: color-mix(in srgb, var(--secondary-text-color) 70%, transparent);
                text-underline-offset: 3px;
            }
            a.mrow-link:hover .name {
                text-decoration-style: solid;
                text-decoration-color: currentColor;
            }
            a.mrow-link:focus-visible {
                outline: 2px solid #4dabf7;
                outline-offset: 3px;
            }
            /* The glyph stack: the IR / RF glyph over the direction
               arrow, both at the glyph's width, in the row's grey. */
            .dir-stack {
                flex: none;
                display: inline-flex;
                flex-direction: column;
                align-items: center;
                gap: 2px;
                width: 16px;
                --stack-shade: var(--hair-mirror-sent);
                color: var(--stack-shade);
            }
            .dir-stack.kind-heard {
                --stack-shade: var(--hair-mirror-heard);
            }
            .dir-stack .hair-proto {
                --hair-proto-source: var(--stack-shade);
                --hair-proto-signal: var(--stack-shade);
            }
            .dir-arrow {
                fill: currentColor;
                flex: none;
            }
            .heard-line {
                color: var(--secondary-text-color);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .mrow-title {
                display: flex;
                align-items: center;
                gap: 8px;
                font-size: 14px;
            }
            .mrow-title .name {
                font-weight: 500;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .pill {
                font-size: 10px;
                letter-spacing: 0.4px;
                font-weight: 500;
                padding: 2px 7px;
                border-radius: 9px;
                background: rgba(33, 150, 243, 0.12);
                color: #1565c0;
                white-space: nowrap;
            }
            .pill.raw {
                background: rgba(230, 140, 60, 0.12);
                color: #b87333;
            }
            /* TX-knob indicators, same anatomy as the command rows'. */
            .mrow-sub {
                margin-top: 4px;
                font-size: 12px;
                color: var(--secondary-text-color);
                display: flex;
                align-items: center;
                gap: 6px;
                flex-wrap: wrap;
            }
            /* Unknown-send explanation: replaces the whole sub-line on
               foreign never-heard rows (owner wording). Plain prose, so
               it wraps like a sentence rather than flexing like chips. */
            .mrow-hint {
                margin-top: 4px;
                font-size: 12px;
                color: var(--secondary-text-color);
                line-height: 1.45;
                max-width: 46em;
            }
            /* The emitter's name reads as part of the sentence without
               a marker (owner bench note); italic says "this is YOUR
               device's name, not our words." */
            .mrow-hint .hint-emitter {
                font-style: italic;
            }
            .arrow {
                color: #b0bec5;
            }
            .heard {
                color: #2e7d32;
            }
            /* Neutral grey, not amber: one-way homes are normal. */
            .not-heard {
                color: #90a4ae;
            }
            .src-chip {
                font-size: 10.5px;
                padding: 1px 8px;
                border-radius: 8px;
                background: rgba(96, 125, 139, 0.12);
                color: #546e7a;
                white-space: nowrap;
            }
            /* The action buttons group at the signal-row tolerance
               (4px, owner ruling 2026-07-28: one button rhythm
               everywhere); the 10px meta gap stays for the counts
               and code glyph around them. */
            .mrow-btns {
                flex: none;
                display: flex;
                align-items: center;
                gap: 4px;
            }
            .counts {
                margin-left: auto;
                flex: none;
                white-space: nowrap;
                font-size: 12px;
                color: var(--secondary-text-color);
            }
            /* A Mirror row on a phone (mobile pass, 2026-10-17). The
               desktop row is two columns, the description and the
               meta, and a phone folded it: the meta's nowrap pushed
               the row past the screen and the description became a
               column of single words. Below 768px the row is laid out
               for the width instead -- the link becomes a grid, its
               wrappers step aside (display: contents) and their pieces
               take places in it: the glyph stack beside the first two
               lines; the name; the protocol chip, the send knobs and
               the emitter on one line; the send count and age, with
               the source chip at the far end; "last heard ..." as one
               line that truncates (the full text is its tooltip); and
               the actions two by two. Nothing moves on a desktop. */
            @media (max-width: 768px) {
                /* The link's pieces take places in one grid; the
                   buttons stay their own block under it. */
                .mrow {
                    display: flex;
                    flex-direction: column;
                    align-items: stretch;
                    gap: 6px;
                    padding: 10px 12px;
                }
                .mrow-link {
                    display: grid;
                    grid-template-columns: auto auto auto minmax(0, 1fr) auto;
                    grid-template-areas:
                        "stack name name name name"
                        "stack pill knobs via via"
                        "counts counts counts counts chip"
                        "heard heard heard heard heard";
                    align-items: center;
                    column-gap: 8px;
                    row-gap: 6px;
                }
                /* The stack keeps its column beside the name and the
                   line under it, so the row is no taller. */
                .dir-stack {
                    grid-area: stack;
                    align-self: center;
                }
                .mrow-main,
                .mrow-title,
                .mrow-sub {
                    display: contents;
                }
                .mrow-title .name {
                    grid-area: name;
                    min-width: 0;
                }
                .mrow .pill {
                    grid-area: pill;
                    justify-self: start;
                }
                .mrow ir-tx-knobs {
                    grid-area: knobs;
                }
                .mrow .via {
                    grid-area: via;
                    min-width: 0;
                    white-space: nowrap;
                    overflow: hidden;
                    text-overflow: ellipsis;
                }
                .mrow .arrow {
                    display: none;
                }
                .mrow .heard,
                .mrow .not-heard,
                .mrow .heard-line {
                    grid-area: heard;
                    min-width: 0;
                    white-space: nowrap;
                    overflow: hidden;
                    text-overflow: ellipsis;
                }
                .mrow .src-chip {
                    grid-area: chip;
                    justify-self: end;
                }
                .mrow .counts {
                    grid-area: counts;
                    margin-left: 0;
                }
                .mrow-hint {
                    grid-column: 2 / -1;
                }
                /* No column for it in the phone grid; the dotted name
                   still marks the link. */
                .mrow-link .go {
                    display: none;
                }
                /* The history caret sits in the row's top corner. */
                .mrow {
                    position: relative;
                }
                .hist-btn {
                    position: absolute;
                    top: 6px;
                    right: 6px;
                }
                .mrow-btns {
                    grid-area: btns;
                    display: grid;
                    grid-template-columns: 1fr 1fr;
                    gap: 6px;
                }
                .mrow-btns .action-btn {
                    justify-content: center;
                }
                .mrow-btns .edit-trash-group {
                    justify-self: center;
                }
                /* The stats strip: two rows of three, the last send
                   kept on one line in the second row's spare room. */
                .stats {
                    display: grid;
                    grid-template-columns: repeat(3, minmax(0, auto));
                    justify-content: space-between;
                    row-gap: 4px;
                    column-gap: 12px;
                    padding: 8px 12px;
                }
                .search-pill-wrap {
                    flex: 1 1 100%;
                }
                .stats .updated {
                    grid-column: span 2;
                    margin-left: 0;
                    justify-self: end;
                    white-space: nowrap;
                    align-self: baseline;
                }
            }
            /* Empty state: the feature explaining itself. */
            .empty {
                text-align: center;
                padding: 44px 20px 52px;
            }
            .empty-icon {
                --mdc-icon-size: 44px;
                color: #607d8b;
                margin-bottom: 12px;
            }
            .empty-title {
                font-size: 15px;
                font-weight: 500;
                color: var(--primary-text-color);
            }
            .empty-sub {
                font-size: 12.5px;
                color: var(--secondary-text-color);
                margin-top: 6px;
                max-width: 420px;
                margin-left: auto;
                margin-right: auto;
                line-height: 1.5;
            }
        `,
        toolbarStyles,
    ];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-mirror": IrMirror;
    }
}
