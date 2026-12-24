/**
 * Signal Monitor tab -- shows unknown IR devices detected by the
 * always-on SignalMonitor backend. Supports live WebSocket push so
 * new signals appear in real time without polling.
 */
import { LitElement, html, css, nothing, unsafeCSS, type PropertyValues } from "lit";
import { toolbarStyles } from "./ir-toolbar-styles.js";
import { actionChipStyles } from "./ir-action-chip-styles";
import { BloomTracker, bloomStyles } from "./ir-bloom-styles.js";
import { popoverStyles } from "./ir-popover-styles.js";
import { mediaFor, unknownKind } from "./media-kind.js";
import type { Medium } from "./types.js";
import { customElement, property, state } from "./decorators.js";
import { formatLanguage, t, tp } from "./localize.js";
import { substitutedHz, testRefusal } from "./rf-errors.js";
import { BOTTOM_TOAST_MS, bottomToastStyles } from "./bottom-toast-styles.js";
import { bandLabel } from "./rf-band.js";
import {
    ICON_PAIRED,
    ICON_TRASH,
    TRASH_VIEWBOX,
    editButtonStyles,
    renderEditBtn,
    trashButtonStyles,
} from "./ir-icons.js";
import { keyed } from "lit/directives/keyed.js";
import { repeat } from "lit/directives/repeat.js";
import Sortable from "sortablejs";
import { HairApi } from "./api.js";
import "./ir-assign-signal-dialog.js";
import "./ir-confirm-dialog.js";
import "./ir-promote-dialog.js";
import "./ir-promote-remote-dialog.js";
import "./ir-use-fork-popup.js";
import "./ir-pin-prompt-dialog.js";
import { renderDiamonds } from "./ir-signal-alias.js";
import "./ir-signal-editor.js";
import "./ir-rf-editor.js";
import "./ir-test-emitter-dialog.js";
import "./ir-trigger-dialog.js";
import "./ir-count-dot.js";
import "./ir-trigger-popover.js";
import "./ir-assigned-popover.js";
import "./ir-tx-knobs.js";
import "./ir-held-pill.js";
import "./ir-listen-row.js";
import type { IrListenRow } from "./ir-listen-row.js";
import { lengthLabel, listenPillStyles, pillTone } from "./ir-listen-chip.js";
import {
    firstScreen,
    splitTokens,
    type FirstLine,
    type FirstList,
    type FirstPill,
    type InlinePill,
} from "./first-screen.js";
import "./ir-rolling-learn.js";
import { namedRow, rowNameText, type RowName } from "./rolling-channel.js";
import {
    heldRow,
    learnedRow,
    opensNameBox,
    RECOGNIZE_MAX_BUTTONS,
    recognizeLine,
    recognizeStrip,
    cardToOpen,
    recognizeCount,
    afterStart,
    stripGridCss,
    stripRowClass,
    recognizedButton,
    type RecognizeState,
} from "./recognize-line.js";
import { syncDotsStyles } from "./sync-dots-styles.js";
import { DIAMOND_LONG_VAR, DIAMOND_SHORT_VAR, EMBER_VAR, headerChipStyles } from "./ir-header-chip-styles.js";
import { protoGlyphStyles, protoLabel, renderProtoGlyph } from "./ir-proto-glyph.js";
import { filterGlyphStyles } from "./filter-glyph-styles.js";
import { browserStorage, hiddenMedium, loadMediaShow, saveMediaShow } from "./media-filter.js";
import { HiddenActivity, hiddenActivityStyles } from "./hidden-activity.js";
import {
    SNIFFER_SHOW_DEFAULT,
    carrierParts,
    snifferShows,
    type SnifferShow,
} from "./sniffer-filter.js";
import { movedWithin, reorderInSlots } from "./reorder-slots.js";
import { arrivalBloomKey, badgeSolid, bandNumber, captureSignature, lastHeardTarget } from "./ir-listen-state.js";
import { MIRROR_DEVICE_FP, triggerMatchesSignal } from "./types.js";
import type {
    AssignResult,
    CaptureReceiverRow,
    DeviceSummary,
    IRDevice,
    IRTrigger,
    LinkedEntry,
    ReceiverInfo,
    SignalAssignment,
    SignalRemovedEvent,
    TriggerRemoteInfo,
    UnknownDeviceSummary,
    UnknownDevice,
    UnknownSignal,
    UnknownSignalEvent,
} from "./types.js";
import { PINNING_UI_ENABLED } from "./ir-pin-flag.js";
import { singleOppositeLink } from "./ir-pin-link-match.js";
import { assignSendCount } from "./rf-send-count.js";

/** Format an ISO timestamp to a short locale string. */
function fmtTime(iso: string): string {
    try {
        const d = new Date(iso);
        return d.toLocaleString(formatLanguage(), {
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
        });
    } catch {
        return iso;
    }
}

/** Relative time like "3 min ago". */
function relTime(iso: string): string {
    try {
        const diff = Date.now() - new Date(iso).getTime();
        if (diff < 60_000) return t("rel.just_now");
        if (diff < 3_600_000) return t("rel.min_ago", { count: Math.floor(diff / 60_000) });
        if (diff < 86_400_000) return t("rel.h_ago", { count: Math.floor(diff / 3_600_000) });
        return t("rel.d_ago", { count: Math.floor(diff / 86_400_000) });
    } catch {
        return "";
    }
}

// MDI path: mdi:access-point. The first screen's receiver.
const ICON_RECEIVER =
    "M4.93,4.93C3.12,6.74 2,9.24 2,12C2,14.76 3.12,17.26 4.93,19.07L6.34,17.66C4.89,16.22 4,14.22 4,12C4,9.79 4.89,7.78 6.34,6.34L4.93,4.93M19.07,4.93L17.66,6.34C19.11,7.78 20,9.79 20,12C20,14.22 19.11,16.22 17.66,17.66L19.07,19.07C20.88,17.26 22,14.76 22,12C22,9.24 20.88,6.74 19.07,4.93M7.76,7.76C6.67,8.85 6,10.35 6,12C6,13.65 6.67,15.15 7.76,16.24L9.17,14.83C8.45,14.11 8,13.11 8,12C8,10.89 8.45,9.89 9.17,9.17L7.76,7.76M16.24,7.76L14.83,9.17C15.55,9.89 16,10.89 16,12C16,13.11 15.55,14.11 14.83,14.83L16.24,16.24C17.33,15.15 18,13.65 18,12C18,10.35 17.33,8.85 16.24,7.76M12,10A2,2 0 0,0 10,12A2,2 0 0,0 12,14A2,2 0 0,0 14,12A2,2 0 0,0 12,10Z";

// Signal-stream (SVG Repo, scaled to a 24x24 box).
const ICON_SIGNAL =
    "M12 9.188c-1.553 0-2.812 1.259-2.812 2.812s1.259 2.812 2.812 2.812c1.553 0 2.812-1.259 2.812-2.812v0c-0.002-1.552-1.26-2.81-2.812-2.812h-0zM12 13.688c-0.932 0-1.688-0.755-1.688-1.688s0.755-1.688 1.688-1.688c0.932 0 1.688 0.755 1.688 1.688v0c-0.002 0.931-0.756 1.686-1.688 1.688h-0zM2.062 12c0.16-2.665 1.25-5.049 2.948-6.856l-0.005 0.006c0.098-0.101 0.159-0.239 0.159-0.392 0-0.31-0.252-0.562-0.562-0.562-0.153 0-0.291 0.061-0.393 0.16l0-0c-1.906 1.998-3.125 4.667-3.27 7.618l-0.001 0.028c0.146 2.979 1.365 5.647 3.275 7.652l-0.005-0.005c0.101 0.098 0.239 0.159 0.392 0.159 0.31 0 0.562-0.252 0.562-0.562 0-0.152-0.061-0.291-0.16-0.392l0 0c-1.694-1.8-2.785-4.185-2.94-6.821l-0.002-0.03zM6.647 12c0.113-1.859 0.874-3.523 2.058-4.784l-0.004 0.004c0.098-0.101 0.159-0.239 0.159-0.392 0-0.31-0.252-0.562-0.562-0.562-0.153 0-0.291 0.061-0.392 0.16l0-0c-1.39 1.457-2.278 3.403-2.383 5.554l-0.001 0.02c0.105 2.171 0.994 4.117 2.386 5.577l-0.003-0.004c0.102 0.104 0.244 0.167 0.4 0.167 0.31 0 0.562-0.251 0.562-0.562 0-0.156-0.064-0.297-0.167-0.399l-0-0c-1.183-1.256-1.944-2.92-2.053-4.759l-0.001-0.021zM19.793 4.355c-0.102-0.101-0.241-0.164-0.396-0.164-0.31 0-0.562 0.252-0.562 0.562 0 0.154 0.062 0.294 0.162 0.395l-0-0c1.691 1.802 2.782 4.185 2.94 6.82l0.002 0.03c-0.16 2.665-1.249 5.05-2.947 6.857l0.005-0.006c-0.105 0.102-0.17 0.244-0.17 0.403 0 0.31 0.252 0.562 0.562 0.562 0.158 0 0.301-0.065 0.404-0.171l0-0c1.906-1.999 3.125-4.667 3.268-7.618l0.001-0.028c-0.146-2.978-1.364-5.647-3.274-7.65l0.005 0.005zM15.299 6.425c-0.102 0.102-0.165 0.242-0.165 0.398 0 0.154 0.062 0.295 0.164 0.397l-0-0c1.181 1.257 1.942 2.92 2.054 4.758l0.001 0.022c-0.114 1.86-0.875 3.523-2.059 4.784l0.004-0.004c-0.101 0.102-0.164 0.241-0.164 0.396 0 0.311 0.252 0.563 0.563 0.563 0.155 0 0.295-0.062 0.397-0.164l-0 0c1.389-1.458 2.277-3.404 2.383-5.555l0.001-0.02c-0.105-2.172-0.994-4.118-2.388-5.578l0.003 0.003c-0.101-0.102-0.242-0.165-0.397-0.165s-0.295 0.063-0.397 0.165l-0 0z";

// MDI path: mdi:eye-off-outline
const ICON_HIDE =
    "M2,5.27L3.28,4L20,20.72L18.73,22L15.65,18.92C14.5,19.3 13.28,19.5 12,19.5C7,19.5 2.73,16.39 1,12C1.69,10.24 2.79,8.69 4.19,7.46L2,5.27M12,9A3,3 0 0,1 15,12C15,12.35 14.94,12.69 14.83,13L11,9.17C11.31,9.06 11.65,9 12,9M12,4.5C17,4.5 21.27,7.61 23,12C22.18,14.08 20.79,15.88 19,17.19L17.58,15.76C18.94,14.82 20.06,13.54 20.82,12C19.17,8.64 15.76,6.5 12,6.5C10.91,6.5 9.84,6.68 8.84,7L7.3,5.47C8.74,4.85 10.33,4.5 12,4.5M3.18,12C4.83,15.36 8.24,17.5 12,17.5C12.69,17.5 13.37,17.43 14,17.29L11.72,15C10.29,14.85 9.15,13.71 9,12.28L5.6,8.87C4.61,9.72 3.78,10.78 3.18,12Z";

// MDI path: mdi:close. The corner delete's glyph (remote-header
// redesign, owner-approved 2026-08-22): the row's delete moved out of
// the inline button cluster and into the card's top-right corner, and
// an X reads as "remove this" at a corner where a can would read as a
// second, unrelated control.
const ICON_CLOSE =
    "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z";

// MDI path: mdi:autorenew. A card whose code keeps changing.
const ICON_KEEPS_CHANGING =
    "M12,6V9L16,5L12,1V4A8,8 0 0,0 4,12C4,13.57 4.46,15.03 5.24,16.26L6.7,14.8C6.25,13.97 6,13 6,12A6,6 0 0,1 12,6M18.76,7.74L17.3,9.2C17.74,10.04 18,11 18,12A6,6 0 0,1 12,18V15L8,19L12,23V20A8,8 0 0,0 20,12C20,10.43 19.54,8.97 18.76,7.74Z";

// MDI path: mdi:alert-circle. A button asked for again, or not recognized.
const ICON_ASKED_AGAIN =
    "M13,13H11V7H13M13,17H11V15H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z";

// MDI path: mdi:keyboard-return. After the last tile: round again.
const ICON_ROUND_AGAIN = "M19,7V11H5.83L9.41,7.41L8,6L2,12L8,18L9.41,16.58L5.83,13H21V7H19Z";

// MDI path: mdi:check-circle. A remote recognized.
const ICON_RECOGNIZED =
    "M12 2C6.5 2 2 6.5 2 12S6.5 22 12 22 22 17.5 22 12 17.5 2 12 2M10 17L5 12L6.41 10.59L10 14.17L17.59 6.58L19 8L10 17Z";

// MDI path: mdi:delete-outline
const ICON_CLEAR =
    "M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19M8,9H16V19H8V9M15.5,4L14.5,3H9.5L8.5,4H5V6H19V4H15.5Z";

// MDI path: mdi:eye-outline
const ICON_RESTORE =
    "M12,9A3,3 0 0,1 15,12A3,3 0 0,1 12,15A3,3 0 0,1 9,12A3,3 0 0,1 12,9M12,4.5C17,4.5 21.27,7.61 23,12C21.27,16.39 17,19.5 12,19.5C7,19.5 2.73,16.39 1,12C2.73,7.61 7,4.5 12,4.5M3.18,12C4.83,15.36 8.24,17.5 12,17.5C15.76,17.5 19.17,15.36 20.82,12C19.17,8.64 15.76,6.5 12,6.5C8.24,6.5 4.83,8.64 3.18,12Z";

// MDI path: mdi:pencil-outline
const ICON_PENCIL =
    "M14.06,9L15,9.94L5.92,19H5V18.08L14.06,9M17.66,3C17.41,3 17.15,3.1 16.96,3.29L15.13,5.12L18.88,8.87L20.71,7.04C21.1,6.65 21.1,6.02 20.71,5.63L18.37,3.29C18.17,3.09 17.92,3 17.66,3M14.06,6.19L3,17.25V21H6.75L17.81,9.94L14.06,6.19Z";

// MDI path: mdi:chevron-down
// MDI path: mdi:chevron-up
// MDI: drag (six-dot grip) -- same handle used by the command reorder.
const ICON_GRIP =
    "M7,19V17H9V19H7M11,19V17H13V19H11M15,19V17H17V19H15M7,15V13H9V15H7M11,15V13H13V15H11M15,15V13H17V15H15M7,11V9H9V11H7M11,11V9H13V11H11M15,11V9H17V11H15M7,7V5H9V7H7M11,7V5H13V7H11M15,7V5H17V7H15Z";

/** Debounce delay (ms) between a drop and the persist call. */
const REORDER_DEBOUNCE_MS = 500;


/** A radio remote's band ("433.92 MHz"), or null. */
export function remoteBand(d: { medium?: string; rf_frequency_hz?: number | null }): string | null {
    if (d.medium !== "rf") return null;
    const parts = carrierParts(d);
    return parts && "band" in parts ? t("listen.band", { band: parts.band }) : null;
}

/** A signal row's carrier: the band for radio ("433.92 MHz"), kHz for
 *  infrared, and nothing for a radio row heard with no carrier. */
export function signalCarrier(sig: { medium?: string; rf_frequency_hz?: number | null; frequency: number }): string {
    const parts = carrierParts(sig);
    if (!parts) return "";
    return "band" in parts ? t("listen.band", { band: parts.band }) : `${parts.khz} kHz`;
}

/** Where a radio row's frequency came from, as one short phrase for its
 *  tooltip, kept simple. A radio row HAIR cannot vouch for reads "band
 *  unknown", never 433.92. Infrared rows have no phrase. */
export function carrierSourceKey(sig: { medium?: string; rf_frequency_hz?: number | null; rf_frequency_source?: string | null }): string | null {
    if (sig.medium !== "rf") return null;
    if (!sig.rf_frequency_hz) return "listen.src_unknown";
    switch (sig.rf_frequency_source) {
        case "signal":
            return "listen.src_signal";
        case "window":
            return "listen.src_window";
        case "tuned":
            return "listen.src_tuned";
        case "receiver":
            return "listen.src_receiver";
        default:
            return null;
    }
}

/** A signal row's carrier tooltip: the carrier, then where it came from
 *  ("433.00 MHz, receiver setting"), or the carrier alone. */
export function carrierTitle(sig: { medium?: string; rf_frequency_hz?: number | null; rf_frequency_source?: string | null; frequency: number }): string {
    const key = carrierSourceKey(sig);
    const carrier = signalCarrier(sig);
    if (!key) return carrier;
    if (!carrier) return t(key);
    return t("listen.src_join", { carrier, source: t(key) });
}

@customElement("ir-signal-monitor")
export class IrSignalMonitor extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public hass?: any;

    @state() private _devices: UnknownDeviceSummary[] = [];
    @state() private _hairDevices: DeviceSummary[] = [];
    @state() private _loading = true;
    /** Which _load owns the list; an older one's answer is dropped. */
    private _loadSeq = 0;
    @state() private _deleteRemote: UnknownDeviceSummary | null = null;
    @state() private _linkedPopoverId: string | null = null;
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
    private _linkedPopoverPos = { top: 0, left: 0 };
    @state() private _error: string | null = null;
    /** What the receiver pills show, as the Listen row reports it; null
     *  until it has. */
    @state() private _firstPills: FirstPill[] | null = null;
    /** The receiver rows have been read: set by a read that worked. A
     *  read that fails leaves it, and the rows held, as they were. */
    @state() private _listenRowsLoaded = false;
    /** The SHOW chips (RF hear round 1): every remote, infrared only,
     *  radio only, or the hidden ones. Hidden is the one way to see a
     *  hidden remote; the bottom bar's button is gone. IR and RF are
     *  remembered in this browser like the homepage's glyphs; the hidden
     *  eye is a peek and always starts off. */
    @state() private _show: SnifferShow = {
        ...SNIFFER_SHOW_DEFAULT,
        ...loadMediaShow(browserStorage(), "sniffer"),
        hidden: false,
    };
    @state() private _expandedId: string | null = null;
    @state() private _expandedDevice: UnknownDevice | null = null;
    /** Rows blooming right now: ``dev:<remote id>`` for a collapsed
     *  remote's header row, ``sig:<signal id>`` for a signal row in the
     *  open remote (BroadSniff Listen, 2026-10-17). Replaces the old
     *  header-only ``row-flash``. */
    @state() private _bloomed = new Set<string>();
    private _bloom = new BloomTracker();
    /** One row per capture device, for the Listen row. Empty, and the
     *  row absent, when no receiver is a capture device. */
    @state() private _listenRows: CaptureReceiverRow[] = [];
    /** ``captureSignature`` at the last read of the Listen rows. */
    private _captureSig: string | undefined = undefined;
    /** Where the "last heard" tint goes this render; worked out once
     *  per update in willUpdate (see lastHeardTarget). */
    private _heard: { deviceId: string | null; signalId: string | null } = {
        deviceId: null,
        signalId: null,
    };
    @state() private _flashStats = new Set<string>();
    /** Last 2 signal ids that received a hit (most recent first). */
    @state() private _recentSignalIds: string[] = [];
    /** Signal ids currently in glow animation. */
    @state() private _glowSignalIds = new Set<string>();
    /** Signal ids whose hit count is currently flashing. */
    @state() private _hitFlashSignalIds = new Set<string>();
    @state() private _confirmClearAll = false;

    // Trigger state
    @state() private _triggers: IRTrigger[] = [];
    @state() private _triggerDialog: {
        signal: UnknownSignal;
        deviceId: string;
    } | null = null;
    @state() private _triggerEditDialog: IRTrigger | null = null;
    @state() private _confirmDeleteTriggerId: string | null = null;
    // Trigger picker popover (v0.5.7): shown when 1+ triggers already bind a
    // signal's fingerprint; zero-trigger click opens the Create dialog directly.
    @state() private _triggerPopover: {
        deviceId: string;
        signal: UnknownSignal;
        top: number;
        left: number;
    } | null = null;
    // Assigned-commands popover (v0.6.6): shown when 1+ HAIR commands
    // already carry a signal's identity; zero-assignment click opens the
    // Assign dialog directly. Mirrors the trigger popover's flow.
    @state() private _assignedPopover: {
        deviceId: string;
        signal: UnknownSignal;
        label: string | null;
        top: number;
        left: number;
    } | null = null;
    // Receiver list for the popover's scope subtitles (best-effort load).
    @state() private _receivers: ReceiverInfo[] = [];
    private _unsubUpdated: (() => Promise<void>) | null = null;

    // Inline rename state
    @state() private _editingDeviceId: string | null = null;
    @state() private _editLabel = "";

    // Dialog state
    @state() private _promoteTarget: UnknownDeviceSummary | null = null;
    // USE fork (signpost 3, Track 3 item 1): the Sniffer entry point.
    // No matrix-clip signpost on this surface (sniffed rows never
    // carry source_wig), so the fork's only source shape is the row
    // itself -- see ir-clips.ts for the two-source (catalog + wig
    // road) version.
    @state() private _forkTarget: UnknownDeviceSummary | null = null;
    @state() private _promoteRemoteTarget: {
        sourceUnknownId: string;
        suggestedName: string;
        previewCount: number;
        /** The Sniffer remote's kind, for the receiver picker. */
        medium: Medium;
    } | null = null;
    @state() private _assignSignal: {
        deviceId: string;
        signal: UnknownSignal;
        label: string | null;
        initialMode: "existing" | "new";
    } | null = null;
    @state() private _deleteSignal: { deviceId: string; signal: UnknownSignal } | null = null;
    @state() private _editSignal: { deviceId: string; signal: UnknownSignal } | null = null;
    @state() private _testingSignalId: string | null = null;
    @state() private _testResult: string | null = null;
    /** A refused Test, said at the bottom of the panel (send review N14). */
    @state() private _refusalToast: string | null = null;
    private _refusalTimer: number | undefined;
    // Dialog state for the Test emitter picker. ``_testEmitters`` persists
    // across opens (session-level memory) so users testing five signals
    // in a row don't have to re-pick the same emitter each time.
    @state() private _testDialog: { signal: UnknownSignal } | null = null;
    @state() private _testEmitters: string[] = [];

    // Something hidden is still arriving (hidden-activity.ts): the eye
    // rings and keeps a dot when a hidden remote is heard, and the IR
    // and RF glyphs do the same when a signal of a switched-off medium
    // is heard (owner, 2026-11-16 13:08 PT). One behaviour, three holders.
    private readonly _hiddenRemotes = new HiddenActivity(this);
    private readonly _hiddenMedia = {
        ir: new HiddenActivity(this),
        rf: new HiddenActivity(this),
    };

    private _unsubLive: (() => Promise<void>) | null = null;
    private _unsubRemoved: (() => Promise<void>) | null = null;
    private _unsubHidden: (() => Promise<void>) | null = null;
    private _unsubRecognize: (() => Promise<void>) | null = null;
    /** Each card's Recognize Remote session, as the server last said. */
    @state() private _recognize: Record<string, RecognizeState> = {};
    /** The number of buttons picked on a card's closed line, before
     *  Recognize. 0 when the pick was cleared. */
    @state() private _recognizeCount: Record<string, number> = {};

    // Drag-to-reorder (remotes + signals-within-a-remote).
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
        void this._subscribeLive();
        void this._subscribeRemoved();
        void this._subscribeHiddenActivity();
        void this._subscribeUpdated();
        void this._subscribeRecognize();
    }

    protected willUpdate(changed: PropertyValues): void {
        super.willUpdate(changed);
        this._heard = lastHeardTarget(this._devices, this._expandedId, this._expandedDevice);
        // A card read from the server brings its Recognize Remote session
        // (an open one shows again after a reload); events keep it current.
        const card = this._expandedDevice;
        if (changed.has("_expandedDevice") && card?.recognize) {
            const before = changed.get("_expandedDevice") as UnknownDevice | null | undefined;
            if (before?.recognize !== card.recognize) {
                this._recognize = { ...this._recognize, [card.id]: card.recognize };
            }
        }
        // The last-heard wash is toned per theme (see --heard-alpha).
        this.toggleAttribute("dark", Boolean(this.hass?.themes?.darkMode));
        // A capture device added or removed changes the entity
        // registry, and HA hands the panel a new ``hass.entities`` for
        // it; one that loads, goes unavailable or comes back changes
        // which receivers say ``capturing``. Re-read the Listen rows
        // then, and only then: ordinary state changes (a window
        // opening) change neither.
        if (changed.has("hass")) {
            const before = (changed.get("hass") as any)?.entities;
            const now = this.hass?.entities;
            const sig = captureSignature(this.hass?.states);
            const sigMoved = this._captureSig !== undefined && sig !== this._captureSig;
            this._captureSig = sig;
            if ((before !== undefined && now !== undefined && before !== now) || sigMoved) {
                void this._loadListenRows();
            }
        }
    }

    protected updated(changed: PropertyValues): void {
        super.updated(changed);
        // Auto-focus the rename input when it appears.
        if (changed.has("_editingDeviceId") && this._editingDeviceId) {
            const input = this.shadowRoot?.querySelector<HTMLInputElement>(".rename-input");
            if (input) {
                input.focus();
                input.select();
            }
        }
        this._syncSortables();
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        void this._unsubscribeLive();
        void this._unsubscribeRemoved();
        void this._unsubscribeHiddenActivity();
        void this._unsubscribeUpdated();
        void this._unsubscribeRecognize();
        this._removePopoverDismiss();
        this._remotesSortable?.destroy();
        this._remotesSortable = null;
        this._signalsSortable?.destroy();
        this._signalsSortable = null;
        this._signalsSortableContainer = null;
        if (this._pendingRemotesSave !== null) clearTimeout(this._pendingRemotesSave);
        if (this._pendingSignalsSave !== null) clearTimeout(this._pendingSignalsSave);
    }

    /** Attach / detach SortableJS for the remote list and the open
     *  remote's signal list, tracking container swaps so a re-render or
     *  an expand change rebinds cleanly. */
    private _syncSortables(): void {
        const remotes = this.renderRoot.querySelector(".device-list") as HTMLElement | null;
        // Reordering works under any filter: the remotes showing move
        // among their own slots (reorder-slots.ts).
        if (remotes && !this._remotesSortable) {
            this._attachRemotesSortable(remotes);
        } else if (!remotes && this._remotesSortable) {
            this._remotesSortable.destroy();
            this._remotesSortable = null;
        }

        const sig = this.renderRoot.querySelector(".signal-list") as HTMLElement | null;
        const canDrag = !!this._expandedDevice && !this._expandedDevice.dismissed;
        if (sig && canDrag && (!this._signalsSortable || this._signalsSortableContainer !== sig)) {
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
                // The indexes are among the remotes showing. A glyph or
                // the eye may hide some: those keep their slots, and the
                // ones showing move among the slots they hold.
                const shown = movedWithin(this._visibleDevices(), e.oldIndex, e.newIndex);
                if (!shown) return;
                const devices = reorderInSlots(this._devices, shown, (d) => d.id);
                if (!devices) return;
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
                if (oldIndex === undefined || newIndex === undefined || oldIndex === newIndex) {
                    return;
                }
                // Read id + signals from the CURRENT expanded device so the
                // device id always matches the signals being sent, even if
                // the user switched remotes after this handler was bound
                // (Lit reuses the .signal-list element across remotes).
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
                this._scheduleSignalsSave(dev.id, signals.map((s) => s.id));
            },
        });
    }

    /** Remove leftover children SortableJS may have left outside keyed()'s
     *  managed range, so the rebuild starts from a clean container. */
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
                await this.api.reorderUnknownDevices("sniffed", deviceIds);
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
            }
        }, REORDER_DEBOUNCE_MS);
    }

    private async _load(): Promise<void> {
        this._loading = true;
        const seq = ++this._loadSeq;
        try {
            const [unknowns, hairDevs, triggers] = await Promise.all([
                this.api.getUnknownDevices({
                    include_dismissed: this._show.hidden,
                    source: "sniffed",
                }),
                this.api.listDevices(),
                this.api.listTriggers(),
            ]);
            // A later load owns the list: an earlier answer, say from a
            // hidden toggle flipped back, never overwrites it.
            if (seq !== this._loadSeq) return;
            this._devices = this._show.hidden
                ? unknowns
                : unknowns.filter((d) => !d.dismissed);
            this._hairDevices = hairDevs;
            this._triggers = triggers;
            this._error = null;
            void this._loadListenRows();
            // Best-effort: receiver names for the trigger popover scope labels.
            // Never let a pre-2026.6 HA (no receiver API) break the main load.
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
            if (seq === this._loadSeq) this._loading = false;
        }
    }

    /** Best-effort: the Listen row is extra, and a failure to read it
     *  must never break the Sniffer. */
    private async _loadListenRows(): Promise<void> {
        try {
            // Every receiver, always-on infrared ones as status pills.
            this._listenRows = await this.api.captureReceivers(true);
            this._listenRowsLoaded = true;
        } catch {
            // Keep the rows held: a read that failed says nothing about
            // which receivers there are.
        }
    }

    private _bloomRow(key: string): void {
        this._bloom.trigger(
            key,
            () => {
                this._bloomed = new Set([...this._bloomed, key]);
            },
            () => {
                if (!this._bloomed.has(key)) return;
                const next = new Set(this._bloomed);
                next.delete(key);
                this._bloomed = next;
            },
        );
    }

    private async _subscribeLive(): Promise<void> {
        try {
            this._unsubLive = await this.api.subscribeUnknownSignals((ev) => {
                this._onLiveSignal(ev);
            });
        } catch {
            // Non-fatal: live updates just won't work.
        }
    }

    private async _unsubscribeLive(): Promise<void> {
        if (this._unsubLive) {
            await this._unsubLive();
            this._unsubLive = null;
        }
    }

    private async _subscribeRemoved(): Promise<void> {
        try {
            this._unsubRemoved = await this.api.subscribeSignalRemoved(
                (ev: SignalRemovedEvent) => {
                    // Refresh list when a signal is removed (assigned or deleted).
                    void this._load();
                    // If the expanded device was affected, refresh or collapse.
                    if (this._expandedId === ev.device_id) {
                        if (ev.device_removed) {
                            this._expandedId = null;
                            this._expandedDevice = null;
                        } else {
                            void this._toggleExpand(ev.device_id);
                            void this._toggleExpand(ev.device_id);
                        }
                    }
                },
            );
        } catch {
            // Non-fatal.
        }
    }

    private async _unsubscribeRemoved(): Promise<void> {
        if (this._unsubRemoved) {
            await this._unsubRemoved();
            this._unsubRemoved = null;
        }
    }

    // --- Hidden-activity surface (the Hidden chip's glow + dot) ---

    /**
     * Subscribe to the hidden-activity bus event. Each event represents
     * a signal that arrived from a remote in the persisted hidden set
     * and got dropped from the live feed -- but the user should still
     * know it is firing so they can decide whether to restore it.
     *
     * The signal itself is not delivered through this channel; only the
     * device_fingerprint is needed to (a) trigger the button glow and
     * (b) flip the persistent dot. Multiple events from the same
     * fingerprint just re-trigger the glow timer.
     */
    private async _subscribeHiddenActivity(): Promise<void> {
        try {
            this._unsubHidden = await this.api.subscribeDismissActivity(
                () => this._onHiddenActivity(),
            );
        } catch {
            // Non-fatal -- the glow + dot just won't surface.
        }
    }

    private async _unsubscribeHiddenActivity(): Promise<void> {
        if (this._unsubHidden) {
            await this._unsubHidden();
            this._unsubHidden = null;
        }
    }

    /**
     * Handle one hidden-activity event. Restarts the glow hold timer
     * (so a held-down button keeps the button lit instead of flickering)
     * and sets the persistent dot until the user clicks through.
     */
    private _onHiddenActivity(): void {
        this._hiddenRemotes.ping();
    }

    // --- Inline rename ---

    private _startRename(d: UnknownDeviceSummary, e: Event): void {
        e.stopPropagation();
        this._editingDeviceId = d.id;
        this._editLabel = d.label ?? d.protocol ?? "";
    }

    private async _commitRename(deviceId: string): Promise<void> {
        const label = this._editLabel.trim();
        this._editingDeviceId = null;
        try {
            const result = await this.api.renameUnknown(deviceId, label);
            // Update local state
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

    private _cancelRename(): void {
        this._editingDeviceId = null;
    }

    private _onRenameKeydown(deviceId: string, e: KeyboardEvent): void {
        if (e.key === "Enter") {
            void this._commitRename(deviceId);
        } else if (e.key === "Escape") {
            this._cancelRename();
        }
    }

    /**
     * ADOPT DEVICE (owner ask 2026-07-28, the closet polish landing
     * here too): the promote chip and the linked-count chip collapse
     * into one green button next to Hide, wearing the count-dot
     * convention (v0.6.6 Assign/Trigger precedent). Zero linked
     * devices opens the promote dialog directly; one or more opens
     * the shared action-popover anatomy with a "+ new device" accent
     * entry and one navigable row per device. Linkage is identity
     * truth computed server-side (stored promote link plus per-signal
     * assignment targets), so renames on either side never break it
     * (the promote-rename anomaly, owner bench find).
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

    private _closePromote(): void {
        this._promoteTarget = null;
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

    // --- Signal action handlers ---

    private _openAssign(
        deviceId: string,
        signal: UnknownSignal,
        label?: string | null,
        initialMode?: "existing" | "new",
    ): void {
        this._assignSignal = {
            deviceId,
            signal,
            label: label ?? null,
            initialMode: initialMode ?? "existing",
        };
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
        // Bubble up to the panel: switch to the Devices tab and expand
        // the assignment's device card.
        this.dispatchEvent(
            new CustomEvent("navigate-device", {
                detail: a.device_id,
                bubbles: true,
                composed: true,
            }),
        );
    }

    private _closeAssign(): void {
        this._assignSignal = null;
    }

    private async _onSignalAssigned(_ev: CustomEvent<AssignResult>): Promise<void> {
        this._assignSignal = null;
        // The signal-removed subscription will auto-refresh the list.
        // But do a manual reload as a fallback.
        await this._load();
        if (this._expandedId) {
            try {
                this._expandedDevice = await this.api.getUnknownDevice(this._expandedId);
            } catch {
                this._expandedId = null;
                this._expandedDevice = null;
            }
        }
    }

    private _openDelete(deviceId: string, signal: UnknownSignal): void {
        this._deleteSignal = { deviceId, signal };
    }

    private _closeDelete(): void {
        this._deleteSignal = null;
    }

    private _openEditSignal(
        deviceId: string,
        signal: UnknownSignal,
        e: Event,
    ): void {
        e.stopPropagation();
        this._editSignal = { deviceId, signal };
    }

    private async _onSignalEdited(): Promise<void> {
        this._editSignal = null;
        await this._load();
        // The open signal list is rendered from _expandedDevice, not the
        // _devices summaries, so re-fetch it to surface the edited code/alias
        // without needing a re-expand.
        if (this._expandedId) {
            try {
                this._expandedDevice = await this.api.getUnknownDevice(this._expandedId);
            } catch {
                this._expandedId = null;
                this._expandedDevice = null;
            }
        }
    }

    private async _confirmDelete(): Promise<void> {
        if (!this._deleteSignal) return;
        const { deviceId, signal } = this._deleteSignal;
        this._deleteSignal = null;
        try {
            await this.api.deleteSignal(deviceId, signal.id);
            // Signal-removed event will refresh; manual fallback:
            await this._load();
        } catch (err) {
            this._error = `Delete failed: ${(err as Error).message}`;
        }
    }

    private _openTestDialog(signal: UnknownSignal): void {
        this._testDialog = { signal };
    }

    private _closeTestDialog(): void {
        this._testDialog = null;
    }

    /** The name a transmitter goes by in Home Assistant. */
    private _emitterName(entityId: string): string {
        const name = this.hass?.states?.[entityId]?.attributes?.friendly_name;
        return typeof name === "string" && name ? name : entityId;
    }

    private _showRefusal(text: string): void {
        this._refusalToast = text;
        window.clearTimeout(this._refusalTimer);
        this._refusalTimer = window.setTimeout(() => (this._refusalToast = null), BOTTOM_TOAST_MS);
    }

    private async _sendTest(e: CustomEvent): Promise<void> {
        if (!this._testDialog) return;
        const { signal } = this._testDialog;
        const emitters = e.detail.emitters as string[];
        if (emitters.length === 0) return;

        this._testingSignalId = signal.id;
        this._testResult = null;
        // Close the dialog immediately so the row's "Sending..." toast is
        // visible against the live feed background, not the dialog scrim.
        this._testDialog = null;

        try {
            const results = await Promise.allSettled(
                emitters.map((eid) =>
                    this.api.testSignal(signal.id, eid),
                ),
            );
            const sent = results.filter(
                (r) => r.status === "fulfilled" && r.value.sent,
            ).length;
            const total = emitters.length;
            // A refusal is said at the bottom of the panel, naming the
            // transmitter the user picked; the row keeps its Test button
            // (send review N14).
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
                this._showRefusal(refused);
                this._testingSignalId = null;
                return;
            } else if (at !== null && sent > 0) {
                // A fixed-frequency transmitter sent at its own band.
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

    // --- Trigger helpers ---

    /** Check if a signal already has a trigger (identity-aware, v0.5.8). */
    private _hasTrigger(signal: UnknownSignal): boolean {
        return this._triggers.some((t) => triggerMatchesSignal(t, signal));
    }

    /** The Button entity of the first trigger that answers this code,
     *  whose last event the Held mark reads; null for a code no button
     *  answers to, which nothing judges as held. */
    private _buttonEntityFor(signal: UnknownSignal): string | null {
        return (
            this._triggers.find((tr) => triggerMatchesSignal(tr, signal))?.button_entity_id ?? null
        );
    }

    /** Count triggers bound to a signal (yellow dot count). */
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
        // Zero triggers: open the Create dialog directly (no popover).
        if (matches.length === 0) {
            this._triggerDialog = { signal, deviceId };
            return;
        }
        // 1+ triggers: show the picker popover near the Trigger button.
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

    // Dismiss the popovers on an outside click or any scroll (bound refs so
    // add/removeEventListener pair up). One handler pair covers both the
    // trigger and assigned popovers; only one is ever open at a time.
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
        // Defer so the click that opened the popover doesn't immediately close it.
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

    private async _subscribeRecognize(): Promise<void> {
        try {
            this._unsubRecognize = await this.api.subscribeRecognizeUpdated((ev) => {
                const { device_id, ...state } = ev;
                const before = this._recognize[device_id];
                this._recognize = { ...this._recognize, [device_id]: state };
                // A recognized remote's result opens its own card; the
                // kind's card it was pressed on may be gone.
                const open = cardToOpen(state, before);
                if (open) {
                    void this._openRecognized(open);
                    return;
                }
                // A session that ended with a result changed the card's
                // rows: read them again.
                if (!state.active && state.result && (!before || before.active)) {
                    void this._load();
                    if (this._expandedId === device_id) void this._refreshAfterSignalUpdate();
                }
            });
        } catch {
            // Non-fatal: the line follows the card's next load.
        }
    }

    /** Open a recognized remote's card and bring it into view. */
    private async _openRecognized(cardId: string): Promise<void> {
        await this._load();
        this._expandedId = cardId;
        try {
            this._expandedDevice = await this.api.getUnknownDevice(cardId);
        } catch {
            this._expandedId = null;
            this._expandedDevice = null;
            return;
        }
        await this.updateComplete;
        const card = this.renderRoot.querySelector(
            `ha-card[data-card-id="${cardId}"]`,
        ) as HTMLElement | null;
        card?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }

    private async _unsubscribeRecognize(): Promise<void> {
        if (this._unsubRecognize) {
            await this._unsubRecognize();
            this._unsubRecognize = null;
        }
    }

    /** A signal's assignment set changed: refresh triggers + the expanded
     * device so the green Assign and yellow trigger dots reflect it live. */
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
        // Reload triggers list.
        try {
            this._triggers = await this.api.listTriggers();
        } catch {
            // Non-fatal.
        }
    }

    private _onLiveSignal(ev: UnknownSignalEvent): void {
        // Mirror pushes (v0.6.6) are the house's own sends; the Mirror tab
        // renders them. Without this guard every HAIR send would look like
        // an unknown device and trigger a full list reload.
        if (ev.device_fingerprint === MIRROR_DEVICE_FP) return;
        // A signal of a switched-off medium: its glyph rings and keeps a
        // dot, as the eye does for a hidden remote. A hidden remote's
        // press never comes this way (the server drops it from the live
        // feed and sends dismiss activity), so it rings the eye only.
        const hidden = hiddenMedium(this._show, ev.medium);
        if (hidden) this._hiddenMedia[hidden].ping();
        const now = new Date().toISOString();

        // Update the matching device in our local list, or add a new one.
        const idx = this._devices.findIndex((d) => d.id === ev.device_id);
        if (idx >= 0) {
            const updated = { ...this._devices[idx] };
            updated.hit_count = ev.device_hit_count ?? ev.hit_count;
            updated.last_seen = now;
            // N15: a radio hit carries the row's carrier after the hit, and
            // the remote's band is its most recently heard row's that has
            // one, so a hit on a row with no carrier leaves it as it is.
            if (ev.medium === "rf" && typeof ev.rf_frequency_hz === "number") {
                updated.rf_frequency_hz = ev.rf_frequency_hz;
            }
            // hit_count === 1 means a brand-new signal was created.
            if (ev.hit_count === 1) {
                updated.signal_count = (updated.signal_count ?? 0) + 1;
            }
            const copy = [...this._devices];
            copy[idx] = updated;
            this._devices = copy;
        } else {
            // New device appeared; reload the full list to get all fields.
            void this._load();
            return;
        }

        // Update per-signal hit count in expanded view.
        if (this._expandedDevice && this._expandedId === ev.device_id) {
            const sigIdx = this._expandedDevice.signals.findIndex(
                (s) => s.id === ev.signal_id,
            );
            if (sigIdx >= 0) {
                const updatedSig = { ...this._expandedDevice.signals[sigIdx] };
                updatedSig.hit_count = ev.hit_count;
                updatedSig.last_seen = now;
                if (ev.medium === "rf" && ev.rf_frequency_hz !== undefined) {
                    updatedSig.rf_frequency_hz = ev.rf_frequency_hz;
                    updatedSig.rf_frequency_source = ev.rf_frequency_source ?? null;
                }
                const sigs = [...this._expandedDevice.signals];
                sigs[sigIdx] = updatedSig;
                this._expandedDevice = {
                    ...this._expandedDevice,
                    hit_count: ev.device_hit_count ?? ev.hit_count,
                    last_seen: now,
                    signals: sigs,
                };
            } else {
                // New signal on already-expanded device -- re-fetch to pick it up.
                void this.api.getUnknownDevice(ev.device_id).then((detail) => {
                    if (this._expandedId === ev.device_id) {
                        this._expandedDevice = detail;
                        // Sync collapsed row signal_count from fetched detail.
                        const dIdx = this._devices.findIndex((d) => d.id === ev.device_id);
                        if (dIdx >= 0) {
                            const synced = { ...this._devices[dIdx], signal_count: detail.signals.length };
                            const dCopy = [...this._devices];
                            dCopy[dIdx] = synced;
                            this._devices = dCopy;
                        }
                    }
                }).catch(() => {});
            }
        }

        // The arrival bloom, in the Sniffer's blue: on the signal's own
        // row when its remote is open, on the remote's header row when
        // it is collapsed. A signal new to the open remote blooms as
        // soon as the re-fetch above renders its row.
        const open = this._expandedId === ev.device_id && this._expandedDevice !== null;
        this._bloomRow(arrivalBloomKey(ev.device_id, ev.signal_id, open));

        // Flash collapsed stats (hit count / signal count) with accent color.
        this._flashStats = new Set([...this._flashStats, ev.device_id]);
        setTimeout(() => {
            const next = new Set(this._flashStats);
            next.delete(ev.device_id);
            this._flashStats = next;
        }, 1500);

        // Track the last 2 active signal ids for Assign button highlighting.
        // Keyed by signal id, not fingerprint: two signals on a remote can
        // share a fingerprint, so a fingerprint key would highlight both.
        if (ev.signal_id) {
            const recent = [ev.signal_id, ...this._recentSignalIds.filter(
                (sid) => sid !== ev.signal_id,
            )].slice(0, 2);
            this._recentSignalIds = recent;

            // Trigger glow animation on the Assign button.
            this._glowSignalIds = new Set([...this._glowSignalIds, ev.signal_id]);
            setTimeout(() => {
                const next = new Set(this._glowSignalIds);
                next.delete(ev.signal_id);
                this._glowSignalIds = next;
            }, 1200);

            // Trigger hit count flash animation.
            this._hitFlashSignalIds = new Set([...this._hitFlashSignalIds, ev.signal_id]);
            setTimeout(() => {
                const next = new Set(this._hitFlashSignalIds);
                next.delete(ev.signal_id);
                this._hitFlashSignalIds = next;
            }, 1200);
        }
    }

    private _onAliasChanged(
        e: CustomEvent<{ id: string; alias: string }>,
    ): void {
        const { id, alias } = e.detail;
        if (!this._expandedDevice) return;
        this._expandedDevice = {
            ...this._expandedDevice,
            signals: this._expandedDevice.signals.map((s) =>
                s.id === id ? { ...s, alias } : s,
            ),
        };
    }

    /** Pin a catalog signal to raw replay, or unpin it (Highlights).
     * Optimistic: the row repaints immediately and the server call
     * follows, matching how the alias edit behaves one row over. */
    private async _onToggleBypass(
        deviceId: string,
        signalId: string,
        bypass: boolean,
    ): Promise<void> {
        if (this._expandedDevice) {
            this._expandedDevice = {
                ...this._expandedDevice,
                signals: this._expandedDevice.signals.map((s) =>
                    s.id === signalId ? { ...s, tx_force_raw: bypass } : s,
                ),
            };
        }
        try {
            await this.api.setSignalTxForceRaw(deviceId, signalId, bypass);
        } catch {
            // Put it back: the pin changes what transmits, so a failed
            // write must not leave the row claiming otherwise.
            if (this._expandedDevice) {
                this._expandedDevice = {
                    ...this._expandedDevice,
                    signals: this._expandedDevice.signals.map((s) =>
                        s.id === signalId
                            ? { ...s, tx_force_raw: !bypass }
                            : s,
                    ),
                };
            }
        }
    }

    private async _toggleExpand(deviceId: string): Promise<void> {
        if (this._expandedId === deviceId) {
            this._expandedId = null;
            this._expandedDevice = null;
            return;
        }
        this._expandedId = deviceId;
        try {
            this._expandedDevice = await this.api.getUnknownDevice(deviceId);
        } catch {
            this._expandedDevice = null;
        }
    }


    private async _confirmDeleteRemote(): Promise<void> {
        const device = this._deleteRemote;
        this._deleteRemote = null;
        if (!device) return;
        try {
            await this.api.deleteSniffedRemote(device.id);
            this._expandedId = null;
        } catch (err) {
            this._error = (err as Error).message;
        }
        await this._load();
    }

    private async _hide(deviceId: string): Promise<void> {
        try {
            await this.api.dismissUnknown(deviceId);
            await this._load();
            if (this._expandedId === deviceId) {
                this._expandedId = null;
                this._expandedDevice = null;
            }
        } catch (err) {
            this._error = `Hide failed: ${(err as Error).message}`;
        }
    }

    private async _unhide(deviceId: string): Promise<void> {
        try {
            await this.api.undismissUnknown(deviceId);
            await this._load();
        } catch (err) {
            this._error = `Restore failed: ${(err as Error).message}`;
        }
    }

    private async _doClearAll(): Promise<void> {
        this._confirmClearAll = false;
        try {
            await this.api.clearUnknowns();
            this._devices = [];
            this._expandedId = null;
            this._expandedDevice = null;
        } catch (err) {
            this._error = `Clear failed: ${(err as Error).message}`;
        }
    }

    /** A filter glyph (fix round 1, item 3). The hidden glyph reloads
     *  with or without the hidden remotes, and lighting it clears its
     *  dot: the user has acknowledged the hidden-activity surface;
     *  further events can re-light it. The glow runs out on its own. */
    private _toggleShow(kind: keyof SnifferShow): void {
        this._show = { ...this._show, [kind]: !this._show[kind] };
        if (kind !== "hidden") {
            // Showing a medium again is the look that clears its dot.
            if (this._show[kind]) this._hiddenMedia[kind].clearDot();
            saveMediaShow(browserStorage(), "sniffer", this._show);
            return;
        }
        // Item 10: a filter, never a reload. Turning hidden off drops
        // the hidden remotes where they are; turning it on fetches them
        // while the rows on screen stay until the new set lands.
        if (this._show.hidden) {
            this._hiddenRemotes.clearDot();
            void this._load();
        } else {
            this._devices = this._devices.filter((d) => !d.dismissed);
        }
    }

    /** The card the Sniffer shows while it has no remote cards, said
     *  for the receivers this install has (first-screen.ts). Until the
     *  receiver rows are read, the scanning line. */
    private _renderFirstScreen() {
        const pills = this._listenRows.length === 0 ? [] : this._firstPills;
        if (!this._listenRowsLoaded || pills === null) {
            return html`<div class="loading">${t("sniffer.scanning")}</div>`;
        }
        const screen = firstScreen(pills);
        const words = (k: { key: string; count?: number }) =>
            k.count === undefined ? t(k.key) : tp(k.key, k.count);
        return html`
            <ha-card class="empty first-screen">
                <ha-svg-icon class="empty-icon" .path=${ICON_RECEIVER}></ha-svg-icon>
                <h3>${words(screen.title)}</h3>
                ${screen.body ? html`<p class="first-body">${words(screen.body)}</p>` : nothing}
                ${screen.groups.map(
                    (group) => html`<section class="first-group">
                        <h4>${t(group.heading)}</h4>
                        ${group.lists.map((list) => this._renderFirstList(list))}
                        ${group.hint
                            ? html`<p class="first-hint">${this._renderFirstLine(group.hint)}</p>`
                            : nothing}
                    </section>`,
                )}
                ${screen.hint ? html`<p class="first-hint">${this._renderFirstLine(screen.hint)}</p>` : nothing}
                ${screen.last ? html`<p class="first-last">${this._renderFirstLine(screen.last)}</p>` : nothing}
                ${screen.link
                    ? html`<a class="first-link" href=${screen.link.href} target="_blank" rel="noopener"
                          >${t(screen.link.key)}</a
                      >`
                    : nothing}
            </ha-card>
        `;
    }

    /** One labelled list of the first screen: its label, its sentences,
     *  and its pills on a line of their own. */
    private _renderFirstList(list: FirstList) {
        return html`<div class="first-list">
            <div class="first-label">${t(list.label)}</div>
            ${list.lines.map((l) => html`<p class="first-line">${this._renderFirstLine(l)}</p>`)}
            <div class="first-pills">${list.pills.map((pill) => this._renderInlinePill(pill))}</div>
        </div>`;
    }

    /** One sentence of the first screen, with the card button's own
     *  word, bold, where ``{use}`` stands. */
    private _renderFirstLine(line: FirstLine) {
        const words = line.count === undefined
            ? t(line.key, line.params)
            : tp(line.key, line.count, line.params);
        return splitTokens(words).map((part) => {
            if ("text" in part) return part.text;
            if (part.token === "use") return html`<b>${t("common.use")}</b>`;
            return nothing;
        });
    }

    /** A receiver pill inside the first screen, coloured as the pill
     *  above. An always-on one is a label; any other is a button that
     *  presses the pill above. */
    private _renderInlinePill(pill: InlinePill) {
        // What the pill above shows beside its name: a radio pill its
        // frequency (or Sweep), an infrared one its window's length.
        const extra = pill.badge === "RF"
            ? pill.sweep
                ? t("listen.sweep")
                : pill.mhz
                  ? t("rfedit.mhz", { mhz: pill.mhz })
                  : pill.seconds ? lengthLabel(pill.seconds) : null
            : pill.seconds ? lengthLabel(pill.seconds) : null;
        const inner = html`<span class="rx-badge ${badgeSolid(pill.look) ? "solid" : "hollow"}"
                >${pill.badge}</span
            ><span class="pill-name">${pill.name}</span>${extra
                ? html`<span class="first-pill-extra">${extra}</span>`
                : nothing}`;
        if (pill.always) {
            return html`<span class="pill first-pill look-${pill.look}" style="--tone:${pillTone(pill.look)}"
                >${inner}</span
            >`;
        }
        return html`<button
            class="pill first-pill look-${pill.look}"
            style="--tone:${pillTone(pill.look)}"
            ?disabled=${!pill.pressable}
            @click=${() => this._pressInline(pill.receiver)}
        >${inner}</button>`;
    }

    /** An inline pill's click: the pill above does what its own click
     *  does, and says how it went. */
    private _pressInline(receiver: string): void {
        const row = this.renderRoot.querySelector<IrListenRow>("ir-listen-row");
        row?.press(receiver);
    }

    /** The remotes the lit glyphs show. */
    private _visibleDevices(): UnknownDeviceSummary[] {
        return this._devices.filter((d) => snifferShows(this._show, d));
    }

    /** The three filter glyphs, right-justified at the end of the
     *  receiver row: IR, RF and hidden, lit in the Sniffer's blue when
     *  that kind is shown, grey when it is filtered out. */
    private _renderShowGlyphs() {
        const glyphs: { kind: keyof SnifferShow; label: string; icon: unknown }[] = [
            { kind: "ir", label: t("sniffer.filter.infrared"), icon: renderProtoGlyph("ir", 18) },
            { kind: "rf", label: t("sniffer.filter.radio"), icon: renderProtoGlyph("rf", 18) },
            {
                kind: "hidden",
                label: t("sniffer.filter.hidden_title"),
                icon: html`<ha-svg-icon .path=${ICON_HIDE}></ha-svg-icon>`,
            },
        ];
        return html`<div class="show-glyphs" role="group" aria-label=${t("sniffer.filter.label")}>
            ${glyphs.map((g) => {
                const activity = g.kind === "hidden" ? this._hiddenRemotes : this._hiddenMedia[g.kind];
                return html`<button
                    class="show-glyph ${this._show[g.kind] ? "on" : ""} ${activity.glow ? "hidden-glow" : ""}"
                    aria-pressed=${this._show[g.kind] ? "true" : "false"}
                    aria-label=${g.label}
                    title=${g.label}
                    @click=${() => this._toggleShow(g.kind)}
                >
                    ${g.icon}
                    ${activity.dot ? html`<span class="hidden-dot" aria-hidden="true"></span>` : nothing}
                </button>`;
            })}
        </div>`;
    }

    render() {
        return html`
            <div class="toolbar">
                <div class="toolbar-title-group">
                    <span class="toolbar-title">
                        <ha-svg-icon .path=${ICON_SIGNAL}></ha-svg-icon>
                        ${t("sniffer.title")}
                        ${!this._loading || this._devices.length > 0
                            ? html`<span class="toolbar-count"
                                  >(${tp("sniffer.remotes", this._devices.length)})</span
                              ><span class="toolbar-tagline"
                                  ><span class="toolbar-dash">- </span>${t("panel.tagline.sniffer")}</span
                              >`
                            : ""}
                    </span>
                </div>
            </div>

            <div class="sniffer-head">
                ${this._listenRows.length > 0
                    ? html`<ir-listen-row
                          class="listen-row"
                          .hass=${this.hass}
                          .api=${this.api}
                          .rows=${this._listenRows}
                          .show=${this._show}
                          @first-pills=${(e: CustomEvent<FirstPill[]>) => (this._firstPills = e.detail)}
                          @capture-switch-changed=${() => void this._loadListenRows()}
                          @hold-ear-changed=${() => void this._loadListenRows()}
                      ></ir-listen-row>`
                    : nothing}
                ${this._renderShowGlyphs()}
            </div>

            ${this._error
                ? html`<ha-alert alert-type="error">${this._error}</ha-alert>`
                : ""}

            ${this._loading && this._devices.length === 0
                ? html`<div class="loading">${t("sniffer.scanning")}</div>`
                : this._devices.length === 0
                  ? this._renderFirstScreen()
                  : this._visibleDevices().length === 0
                    ? html`<div class="filter-empty">${t("sniffer.filter.none")}</div>`
                    : html`
                        <div class="device-list">
                            ${keyed(
                                this._remotesVersion,
                                repeat(
                                    this._visibleDevices(),
                                    (d) => d.id,
                                    (d) => this._renderDevice(d),
                                ),
                            )}
                        </div>
                    `}

            <div class="bottom-bar">
                ${this._devices.length > 0 || this._show.hidden
                    ? html`<button
                          class="action-btn delete-btn"
                          title=${t("sniffer.clear_all_title")}
                          @click=${() => (this._confirmClearAll = true)}
                      >
                          ${t("sniffer.clear_all")}
                      </button>`
                    : ""}
            </div>

            ${this._assignSignal
                ? html`
                      <ir-assign-signal-dialog
                          .api=${this.api}
                          .hass=${this.hass}
                          .unknownDeviceId=${this._assignSignal.deviceId}
                          .signal=${this._assignSignal.signal}
                          .suggestedDeviceName=${this._assignSignal.label ?? ""}
                          .initialMode=${this._assignSignal.initialMode}
                          @signal-assigned=${this._onSignalAssigned}
                          @closed=${this._closeAssign}
                      ></ir-assign-signal-dialog>
                  `
                : ""}

            ${this._promoteTarget
                ? html`
                      <ir-promote-dialog
                          .api=${this.api}
                          .hass=${this.hass}
                          .suggestedName=${this._promoteTarget.label ?? ""}
                          .sourceUnknownId=${this._promoteTarget.id}
                          .media=${mediaFor(unknownKind(this._promoteTarget.medium))}
                          @device-created=${this._onDevicePromoted}
                          @closed=${this._closePromote}
                      ></ir-promote-dialog>
                  `
                : ""}
            ${this._forkTarget
                ? html`<ir-use-fork-popup
                      .sourceName=${this._forkTarget.label ?? ""}
                      .sourceLine=${t("usefork.source_sniffer", {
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
            ${this._renderLinkedPopover()}
            ${this._deleteRemote
                ? html`<ir-confirm-dialog
                      title=${t("clips.del_remote_confirm_title")}
                      message=${t("sniffer.del_remote_msg", {
                          name: this._deleteRemote.label ?? "this remote",
                      })}
                      confirmLabel=${t("common.delete")}
                      .destructive=${true}
                      @confirmed=${this._confirmDeleteRemote}
                      @closed=${() => (this._deleteRemote = null)}
                  ></ir-confirm-dialog>`
                : ""}

            ${this._deleteSignal
                ? html`
                      <ir-confirm-dialog
                          title=${t("sniffer.del_signal_title")}
                          message=${t("sniffer.del_signal_msg")}
                          confirmLabel="Delete"
                          .destructive=${true}
                          @confirmed=${this._confirmDelete}
                          @closed=${this._closeDelete}
                      ></ir-confirm-dialog>
                  `
                : ""}

            ${this._editSignal
                ? this._editSignal.signal.medium === "rf"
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
                          .codeLocked=${learnedRow(this._editSignal.signal)}
                          @signal-edited=${this._onSignalEdited}
                          @delete-requested=${() => {
                              const { deviceId, signal } = this._editSignal!;
                              this._editSignal = null;
                              this._openDelete(deviceId, signal);
                          }}
                          @closed=${() => (this._editSignal = null)}
                      ></ir-rf-editor>`
                    : html`<ir-signal-editor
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
                      .initialTxForceRaw=${!!this._editSignal.signal
                          .tx_force_raw}
                      .initialObservedRepeatCount=${this._editSignal.signal
                          .observed_repeat_count ?? 0}
                      .allowSnap=${true}
                      @signal-edited=${this._onSignalEdited}
                      @delete-requested=${() => {
                          const { deviceId, signal } = this._editSignal!;
                          this._editSignal = null;
                          this._openDelete(deviceId, signal);
                      }}
                      @closed=${() => (this._editSignal = null)}
                  ></ir-signal-editor>`
                : ""}

            ${this._confirmClearAll
                ? html`
                      <ir-confirm-dialog
                          title=${t("sniffer.clear_all_confirm_title")}
                          message=${t("sniffer.clear_all_confirm_msg")}
                          confirmLabel="Clear All"
                          .destructive=${true}
                          @confirmed=${this._doClearAll}
                          @closed=${() => (this._confirmClearAll = false)}
                      ></ir-confirm-dialog>
                  `
                : ""}

            ${this._triggerPopover
                ? html`
                      <ir-trigger-popover
                          .api=${this.api}
                          .triggers=${this._triggers.filter((t) =>
                              triggerMatchesSignal(
                                  t,
                                  this._triggerPopover!.signal,
                              ),
                          )}
                          .receivers=${this._receivers}
                          .top=${this._triggerPopover.top}
                          .left=${this._triggerPopover.left}
                          @create-new=${this._onPopoverCreateNew}
                          @edit-trigger=${this._onPopoverEditTrigger}
                      ></ir-trigger-popover>
                  `
                : ""}
            ${this._assignedPopover
                ? html`
                      <ir-assigned-popover
                          .assignments=${this._assignedPopover.signal.assigned_to ?? []}
                          .top=${this._assignedPopover.top}
                          .left=${this._assignedPopover.left}
                          @create-new=${this._onAssignedPopoverCreateNew}
                          @open-assignment=${this._onAssignedPopoverOpen}
                      ></ir-assigned-popover>
                  `
                : ""}
            ${this._triggerDialog
                ? html`
                      <ir-trigger-dialog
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
                      ></ir-trigger-dialog>
                  `
                : ""}
            ${this._testDialog
                ? html`
                      <ir-test-emitter-dialog
                          .api=${this.api}
                          .hass=${this.hass}
                          .value=${this._testEmitters}
                          .media=${[this._testDialog.signal.medium ?? "ir"]}
                          .rfFrequencyHz=${this._testDialog.signal.rf_frequency_hz ?? null}
                          @emitters-changed=${(e: CustomEvent) =>
                              (this._testEmitters = e.detail.value)}
                          @send=${this._sendTest}
                          @closed=${this._closeTestDialog}
                      ></ir-test-emitter-dialog>
                  `
                : ""}
            ${this._triggerEditDialog
                ? html`
                      <ir-trigger-dialog
                          .api=${this.api}
                          .trigger=${this._triggerEditDialog}
                          @trigger-saved=${this._onTriggerSaved}
                          @closed=${this._closeTriggerDialog}
                          @trigger-delete=${(e: CustomEvent) =>
                              this._requestDeleteTrigger(e.detail.triggerId)}
                      ></ir-trigger-dialog>
                  `
                : ""}
            ${this._confirmDeleteTriggerId
                ? html`
                      <ir-confirm-dialog
                          title=${t("mirror.del_trigger_title")}
                          message=${t("devdetail.del_trigger_msg")}
                          confirmLabel="Delete"
                          .destructive=${true}
                          @confirmed=${this._doDeleteTrigger}
                          @closed=${() => (this._confirmDeleteTriggerId = null)}
                      ></ir-confirm-dialog>
                  `
                : ""}
            ${this._refusalToast
                ? html`<div class="bottom-toast" role="status">${this._refusalToast}</div>`
                : nothing}
        `;
    }

    private _renderDevice(d: UnknownDeviceSummary) {
        const expanded = this._expandedId === d.id;
        const blooming = this._bloomed.has(`dev:${d.id}`);
        const statsFlash = this._flashStats.has(d.id);

        return html`
            <ha-card
                class="device ${d.dismissed ? "hidden-remote" : ""}"
                data-card-id=${d.id}
            >
                <div
                    class="device-row ${blooming ? "bloom" : ""} ${this._heard.deviceId === d.id ? "last-heard" : ""} ${
                        expanded ? "row-expanded" : ""
                    }"
                    @click=${() => this._toggleExpand(d.id)}
                >
                    <div class="device-info">
                        <div class="device-header">
                            ${this._editingDeviceId === d.id
                                ? html`<input
                                      class="rename-input"
                                      type="text"
                                      .value=${this._editLabel}
                                      @input=${(e: Event) => { this._editLabel = (e.target as HTMLInputElement).value; }}
                                      @keydown=${(e: KeyboardEvent) => this._onRenameKeydown(d.id, e)}
                                      @blur=${() => void this._commitRename(d.id)}
                                      @click=${(e: Event) => e.stopPropagation()}
                                  />`
                                : html`<button
                                          class="remote-handle"
                                          aria-label=${t("sniffer.drag_handle", {
                                              medium: protoLabel(d.medium ?? "ir", remoteBand(d)),
                                              name: d.label ?? d.protocol ?? t("common.raw"),
                                          })}
                                          title=${t("devdetail.drag")}
                                          @click=${(e: Event) => e.stopPropagation()}
                                      >
                                          <span class="handle-glyph"
                                              >${renderProtoGlyph(d.medium ?? "ir", 18, remoteBand(d))}</span
                                          >
                                          <ha-svg-icon class="remote-grip" .path=${ICON_GRIP}></ha-svg-icon>
                                      </button>
                                      ${d.dismissed
                                          ? html`<span class="protocol locked"
                                                >${d.label ?? d.protocol ?? t("common.raw")}</span
                                            >`
                                          : html`<span
                                                class="protocol"
                                                title=${t("cmdrow.rename")}
                                                @click=${(e: Event) => this._startRename(d, e)}
                                            >${d.label ?? d.protocol ?? t("common.raw")}</span>`}`}
                            <span class="device-stats ${statsFlash ? "stats-flash" : ""}">
                                <span class="stat"
                                    ><strong>${d.hit_count}</strong>
                                    ${tp("sniffer.hit_word", d.hit_count)}</span
                                >
                                <span class="stat"
                                    ><strong>${d.signal_count}</strong>
                                    ${tp("sniffer.signal_word", d.signal_count)}</span
                                >
                                <span class="stat last-seen" title=${fmtTime(d.last_seen)}>${relTime(d.last_seen)}</span>
                                ${d.medium === "rf" && d.rf_mixed
                                    ? html`<span class="stat band">${t("sniffer.mixed_bands")}</span>`
                                    : d.medium === "rf" && remoteBand(d)
                                      ? html`<span class="stat band">${remoteBand(d)}</span>`
                                      : nothing}
                                ${d.rolling?.paired
                                    ? html`<span class="paired-glyph" title=${t("pair.paired_glyph")}
                                          ><ha-svg-icon .path=${ICON_PAIRED}></ha-svg-icon
                                      ></span>`
                                    : nothing}
                            </span>
                            ${d.device_address
                                ? html`<span class="address">${t("sniffer.addr", { address: d.device_address })}</span>`
                                : ""}
                            ${d.dismissed
                                ? html`<span class="hidden-badge">${t("sniffer.hidden_badge")}</span>`
                                : ""}
                        </div>
                    </div>
                    <span class="row-btns">
                    ${d.dismissed
                        ? ""
                        : html`<button
                              class="action-btn adopt-btn"
                              title=${d.linked_devices?.length
                                  ? tp(
                                        "sniffer.linked",
                                        d.linked_devices.length,
                                    )
                                  : t("usefork.open_title")}
                              @click=${(e: Event) =>
                                  this._onAdoptClick(d, e)}
                          >${t("common.use")}<ir-count-dot
                                  color="green"
                                  .count=${d.linked_devices?.length ?? 0}
                              ></ir-count-dot></button>`}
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
                    ${d.dismissed
                        ? ""
                        : html`<button
                              class="corner-btn corner-delete"
                              title=${t("sniffer.delete_remote_title")}
                              aria-label=${t("sniffer.delete_remote_title")}
                              @click=${(e: Event) => {
                                  e.stopPropagation();
                                  this._deleteRemote = d;
                              }}
                          >
                              <ha-svg-icon .path=${ICON_CLOSE}></ha-svg-icon>
                          </button>`}
                    <button
                        class="corner-btn ${d.dismissed
                            ? "corner-restore"
                            : "corner-hide"}"
                        title=${d.dismissed
                            ? t("sniffer.restore")
                            : t("sniffer.hide")}
                        aria-label=${d.dismissed
                            ? t("sniffer.restore")
                            : t("sniffer.hide")}
                        @click=${(e: Event) => {
                            e.stopPropagation();
                            if (d.dismissed) {
                                void this._unhide(d.id);
                            } else {
                                void this._hide(d.id);
                            }
                        }}
                    >
                        <ha-svg-icon
                            .path=${d.dismissed ? ICON_RESTORE : ICON_HIDE}
                        ></ha-svg-icon>
                    </button>
                </div>

                ${expanded ? this._renderNarrowActions(d) : ""}
                ${expanded && this._expandedDevice
                    ? this._renderExpanded(this._expandedDevice)
                    : ""}
            </ha-card>
        `;
    }

    /**
     * The row's X and hide eye, for a phone (mobile pass, 2026-10-17).
     *
     * Below 768px the two corner controls leave the row so the name and
     * the stats get its whole width, and they appear here instead, at
     * the top of the open row, as labelled buttons with the same
     * handlers: delete opens the same confirmation, hide and restore
     * call the same API. Hidden on a desktop, where the corner controls
     * stay as they are.
     */
    private _renderNarrowActions(d: UnknownDeviceSummary) {
        return html`
            <div class="row-actions-narrow">
                <button
                    class="action-btn hide-btn"
                    title=${d.dismissed ? t("sniffer.restore") : t("sniffer.hide")}
                    @click=${(e: Event) => {
                        e.stopPropagation();
                        if (d.dismissed) {
                            void this._unhide(d.id);
                        } else {
                            void this._hide(d.id);
                        }
                    }}
                >
                    <ha-svg-icon
                        .path=${d.dismissed ? ICON_RESTORE : ICON_HIDE}
                    ></ha-svg-icon>
                    ${d.dismissed ? t("sniffer.restore") : t("sniffer.hide")}
                </button>
                ${d.dismissed
                    ? ""
                    : html`<button
                          class="action-btn delete-btn"
                          title=${t("sniffer.delete_remote_title")}
                          @click=${(e: Event) => {
                              e.stopPropagation();
                              this._deleteRemote = d;
                          }}
                      >
                          <ha-svg-icon .path=${ICON_CLOSE}></ha-svg-icon>
                          ${t("common.delete")}
                      </button>`}
            </div>
        `;
    }

    /** A rolling remote's sync line ("sync" is the word users
     *  see). The line owns its look (ir-rolling-learn): the
     *  clock and the state on the left, icons only on the right, hover
     *  text, Unsync confirmed in place, the dots while syncing. The card
     *  hands it the state and does the unsyncing. */
    private _renderPairing(device: UnknownDevice) {
        const rolling = device.rolling!;
        const pairing = rolling.paired ? rolling.pairing : null;
        const notes = pairing
            ? [
                  ...(pairing.refused > 0
                      ? [
                            t("pair.refused", {
                                count: String(pairing.refused),
                                time: pairing.last_refused ? fmtTime(pairing.last_refused) : "",
                            }),
                        ]
                      : []),
                  ...(pairing.out_of_step ? [t("pair.out_of_step")] : []),
              ]
            : [];
        return html`<ir-rolling-learn
            class="pair-strip ${pairing ? "paired" : ""}"
            .api=${this.api}
            .family=${rolling.family}
            .remote=${rolling.remote}
            .name=${pairing?.name ?? device.label ?? ""}
            .synced=${!!pairing}
            .learnedAt=${pairing?.learned_at ?? null}
            .notes=${notes}
            @learn-paired=${this._onCardPaired}
            @unsync-confirmed=${() => void this._forgetPairing(rolling.family, rolling.remote)}
            @click=${(e: Event) => e.stopPropagation()}
        ></ir-rolling-learn>`;
    }

    private _onCardPaired = (): void => {
        void this._load();
        void this._refreshAfterSignalUpdate();
    };

    private async _forgetPairing(family: string, remote: string): Promise<void> {
        try {
            await this.api.rollingPairForget(family, remote);
        } catch {
            // The card shows what the server holds on the next load.
        }
        void this._load();
        void this._refreshAfterSignalUpdate();
    }

    /** A row that arrives with a name of its own (an MC64 or a Wistar
     *  row; the server sends the name with the row): two lines,
     *  as a Device command row. Line 1: the grip, the name (renamed in place),
     *  quiet hits, age and band, then the protocol chip (it belongs to the
     *  naming), and the actions on the right. Line 2: the
     *  diamonds alone, display only. */
    private _renderNamedRow(
        device: UnknownDevice,
        sig: UnknownSignal,
        named: RowName,
        flags: {
            blooming: boolean;
            isLatest: boolean;
            isPrevious: boolean;
            isGlowing: boolean;
            isHitFlash: boolean;
        },
    ) {
        const parts = carrierParts(sig);
        const band = parts && "band" in parts ? parts.band : t("listen.band_unknown");
        return html`
            <div
                class="signal-row named ${flags.blooming ? "bloom" : ""} ${this._heard.signalId === sig.id ? "last-heard" : ""}"
            >
                ${device.dismissed
                    ? ""
                    : html`<ha-svg-icon
                          class="signal-grip"
                          .path=${ICON_GRIP}
                          title=${t("devdetail.drag")}
                      ></ha-svg-icon>`}
                <div class="named-body">
                    <div class="named-top">
                        <ir-signal-alias
                            named
                            .defaultName=${rowNameText(named, t)}
                            .api=${this.api}
                            .deviceId=${device.id}
                            .signal=${sig}
                            ?disabled=${device.dismissed}
                            @alias-changed=${this._onAliasChanged}
                        ></ir-signal-alias>
                        <span
                            class="named-meta ${flags.isHitFlash ? "hit-flash" : ""}"
                            title=${[fmtTime(sig.last_seen), carrierTitle(sig)].filter(Boolean).join("\n")}
                            >${sig.hit_count} ${tp("sniffer.hit_word", sig.hit_count)} ·
                            ${relTime(sig.last_seen)} · ${band}</span
                        >
                        <ir-protocol-chip .family=${sig.rf_family ?? null}></ir-protocol-chip>
                        <span class="named-end">
                            ${this._renderSignalActions(
                                device, sig, flags.isLatest, flags.isPrevious, flags.isGlowing,
                            )}
                        </span>
                    </div>
                    <div class="named-diamonds" aria-hidden="true">${renderDiamonds(sig.sl_pattern)}</div>
                </div>
            </div>
        `;
    }

    /** A Sniffer row's actions (ASSIGN, TEST, TRIGGER, edit, delete), the
     *  same on the one-line row and the two-line named row. */
    private _renderSignalActions(
        device: UnknownDevice,
        sig: UnknownSignal,
        isLatest: boolean,
        isPrevious: boolean,
        isGlowing: boolean,
    ) {
        // A code heard once on a card whose code keeps changing: only
        // its trash.
        if (heldRow(sig)) {
            return html`<div class="signal-actions">
                <span class="edit-trash-group">${this._renderTrash(device, sig)}</span>
            </div>`;
        }
        // A recognized button's row is heard, never sent: no Assign, no
        // Test.
        const learned = learnedRow(sig);
        return html`
        <div class="signal-actions">
            ${learned ? nothing : html`<button
                class="action-btn assign-btn ${isLatest ? "recent-latest" : ""} ${isPrevious ? "recent-previous" : ""} ${isGlowing ? "glow" : ""}"
                @click=${(e: Event) => {
                    e.stopPropagation();
                    this._onAssignClick(device.id, sig, device.label, e);
                }}
                ?disabled=${device.dismissed}
                title=${sig.assignment_count && sig.assigned_to?.length
                    ? (sig.assignment_count === 1
                        ? t("mirror.assigned_one", {
                              device: sig.assigned_to[0].device_name,
                              command: sig.assigned_to[0].command_name,
                          })
                        : t("mirror.assigned_n", { count: sig.assignment_count }) + `\n- ${sig.assigned_to.map((a) => `${a.device_name} / ${a.command_name}`).join("\n- ")}`)
                    : (device.dismissed
                        ? t("sniffer.restore_first")
                        : t("mirror.assign_title"))}
            >${t("assign.assign")}<ir-count-dot
                    color="green"
                    .count=${sig.assignment_count ?? 0}
                ></ir-count-dot></button>`}
            ${learned ? nothing : html`<button
                class="action-btn test-btn"
                @click=${(e: Event) => {
                    e.stopPropagation();
                    this._openTestDialog(sig);
                }}
                ?disabled=${device.dismissed || this._testingSignalId === sig.id}
                title=${device.dismissed
                    ? t("sniffer.restore_first")
                    : t("mirror.test_title")}
            >${this._testingSignalId === sig.id
                ? (this._testResult ?? t("mirror.sending"))
                : t("mirror.test")}</button>`}
            <button
                class="action-btn trigger-btn"
                @click=${(e: Event) => {
                    e.stopPropagation();
                    this._openTriggerDialog(device.id, sig, e);
                }}
                ?disabled=${device.dismissed}
                title=${this._hasTrigger(sig)
                    ? t("mirror.trigger_edit")
                    : (device.dismissed
                        ? t("sniffer.restore_first")
                        : t("sniffer.trigger_create"))}
            >${t("cmdrow.trigger")}<ir-count-dot
                    color="yellow"
                    .count=${this._triggerCountFor(sig)}
                ></ir-count-dot></button>
            <span class="edit-trash-group">
                ${sig.code || sig.medium === "rf"
                    ? renderEditBtn(
                          (e: Event) =>
                              this._openEditSignal(
                                  device.id,
                                  sig,
                                  e,
                              ),
                          t("cmdrow.edit_code"),
                          device.dismissed,
                      )
                    : ""}
                ${this._renderTrash(device, sig)}
            </span>
        </div>
        `;
    }

    /** "Button {n}" in a recognized row's name box; "" for any other. */
    private _recognizedPlaceholder(device: UnknownDevice, sig: UnknownSignal): string {
        const result = (this._recognize[device.id] ?? device.recognize)?.result ?? null;
        const n = recognizedButton(device.signals, sig, result);
        return n === null ? "" : t("recognize.button", { n: String(n) });
    }

    private _renderTrash(device: UnknownDevice, sig: UnknownSignal) {
        return html`<button
            class="trash-btn"
            title=${t("sniffer.delete_signal_title")}
            aria-label=${t("sniffer.delete_signal_title")}
            @click=${(e: Event) => {
                e.stopPropagation();
                this._openDelete(device.id, sig);
            }}
        >
            <ha-svg-icon
                .path=${ICON_TRASH}
                .viewBox=${TRASH_VIEWBOX}
            ></ha-svg-icon>
        </button>`;
    }

    /** The one line of a card whose code keeps changing
     *  (recognize-line.ts says what it shows). */
    private _renderRecognizeLine(device: UnknownDevice) {
        const state = this._recognize[device.id] ?? device.recognize ?? null;
        const view = recognizeLine(device, state);
        if (view.kind === "none") return nothing;
        // The closed (or unread) line's x closes the line for good; a result's x
        // clears the result only.
        const x = html`<button
            class="every-press-x"
            title=${t("recognize.dismiss")}
            aria-label=${t("recognize.dismiss")}
            @click=${() =>
                void (view.kind === "closed" || view.kind === "unread"
                    ? this._dismissRecognizeLine(device.id)
                    : this._clearRecognizeResult(device.id))}
        ><ha-svg-icon .path=${ICON_CLOSE}></ha-svg-icon></button>`;
        const count = recognizeCount(view.kind, this._recognizeCount[device.id], state);
        const go = html`<button
            class="rr-go"
            ?disabled=${!count}
            @click=${() => count && void this._startRecognize(device.id, count)}
        >${t("recognize.start")}</button>`;
        const stop = (e: Event) => e.stopPropagation();
        if (view.kind === "strip") {
            const strip = recognizeStrip(state);
            if (!strip) return nothing;
            return html`<div class="rr-strip" @click=${stop}>
                <div class="rr-top">
                    ${strip.done
                        ? html`<ha-svg-icon class="rr-ok" .path=${ICON_RECOGNIZED}></ha-svg-icon>`
                        : nothing}
                    <span class="rr-instr" role="status" aria-live="polite"
                        >${t(strip.instruction.key, strip.instruction.params)}</span
                    >
                    ${strip.cancel
                        ? html`<button class="rr-cancel"
                              @click=${() => void this._recognizeCancel(device.id)}
                          >${t("common.cancel")}</button>`
                        : x}
                </div>
                <div class="rr-row ${stripRowClass(strip.tiles.length)} ${strip.many ? "many" : ""}">
                    <div class="rr-marks" aria-hidden="true">
                        <span class="sp"></span>
                        <div class="rows">
                            <span class=${strip.firstMark}>${t("recognize.first")}</span>
                            <span class=${strip.secondMark}>${t("recognize.second")}</span>
                        </div>
                    </div>
                    ${strip.tiles.map((tile, i) => html`${i
                        ? strip.chevrons
                            ? html`<span class="rr-chev" aria-hidden="true">&gt;</span>`
                            : html`<span class="rr-gap"></span>`
                        : nothing}<div class="rr-tile ${tile.state}">
                        ${tile.mark
                            ? html`<ha-svg-icon
                                  class="rr-mark ${tile.mark}"
                                  .path=${tile.mark === "ok" ? ICON_RECOGNIZED : ICON_ASKED_AGAIN}
                              ></ha-svg-icon>`
                            : nothing}
                        <span class="rr-lbl">${t("recognize.button", { n: String(tile.n) })}</span>
                        <div class="rr-dots">
                            <span class="dots">${[0, 1, 2, 3].map(
                                (k) => html`<i class=${k < tile.top ? "on" : ""}></i>`,
                            )}</span>
                            <span class="dots ${tile.bottomFaint ? "faint" : ""}">${[0, 1, 2, 3].map(
                                (k) => html`<i class=${k < tile.bottom ? "on" : ""}></i>`,
                            )}</span>
                        </div>
                    </div>`)}
                    ${strip.returnMark
                        ? html`<div class="rr-ret ${strip.returnLit ? "turn" : ""}">
                              <ha-svg-icon .path=${ICON_ROUND_AGAIN}></ha-svg-icon>
                              <span>${t("recognize.then_again")}</span>
                          </div>`
                        : nothing}
                </div>
            </div>`;
        }
        if (view.kind === "closed") {
            return html`<div class="rr-line" @click=${stop}>
                <ha-svg-icon class="rr-glyph" .path=${ICON_KEEPS_CHANGING}></ha-svg-icon>
                <span class="rr-sent">${t("recognize.detected_before")}
                    <span class="rr-dd"><select
                        class="rr-count ${count ? "" : "empty"}"
                        aria-label=${[t("recognize.detected_before"), "...", t("recognize.detected_after")]
                            .filter((part) => part)
                            .join(" ")}
                        .value=${count ? String(count) : ""}
                        @change=${(e: Event) => this._pickRecognizeCount(device.id, e)}
                    >
                        <option value="" ?selected=${!count}>-</option>
                        ${Array.from({ length: RECOGNIZE_MAX_BUTTONS }, (_, i) => html`<option
                            value=${String(i + 1)}
                            ?selected=${count === i + 1}
                        >${i + 1}</option>`)}
                    </select></span>
                    ${t("recognize.detected_after")}</span>
                <span class="rr-brow">${go}</span>
                ${x}
            </div>`;
        }
        // unread, not_recognized and timed_out: one line.
        return html`<div class="rr-line" @click=${stop}>
            <ha-svg-icon class="rr-glyph" .path=${ICON_KEEPS_CHANGING}></ha-svg-icon>
            <span class="rr-sent" role="status" aria-live="polite"
                >${view.text ? t(view.text.key, view.text.params) : nothing}</span
            >
            ${view.canStart ? html`<span class="rr-brow">${go}</span>` : nothing}
            ${x}
        </div>`;
    }

    /** The number of buttons picked on the closed line, kept here until
     *  Recognize sends it (the server keeps it from then on). */
    private _pickRecognizeCount(deviceId: string, e: Event): void {
        const value = Number((e.target as HTMLSelectElement).value);
        this._recognizeCount = {
            ...this._recognizeCount,
            [deviceId]: value >= 1 && value <= RECOGNIZE_MAX_BUTTONS ? value : 0,
        };
    }

    /** Recognize Remote: start for a number of buttons, cancel. A
     *  refusal changes nothing on the line. */
    private async _startRecognize(deviceId: string, buttons: number): Promise<void> {
        try {
            const state = await this.api.rfRecognizeStart(deviceId, buttons);
            this._recognize = { ...this._recognize, [deviceId]: state };
            this._recognizeCount = afterStart(this._recognizeCount, deviceId);
        } catch (err) {
            console.warn("HAIR: Recognize Remote did not start", err);
        }
    }

    private async _recognizeCancel(deviceId: string): Promise<void> {
        try {
            await this.api.rfRecognizeCancel(deviceId);
            this._recognize = {
                ...this._recognize,
                [deviceId]: await this.api.rfRecognizeState(deviceId),
            };
        } catch (err) {
            console.warn("HAIR: Recognize Remote did not cancel", err);
        }
    }

    /** A result's x: the result goes, here and on the server, so a
     *  reload or another tab does not show it again. The card then shows
     *  what it showed before the session. */
    private async _clearRecognizeResult(deviceId: string): Promise<void> {
        const state = this._recognize[deviceId];
        if (state?.result) {
            this._recognize = { ...this._recognize, [deviceId]: { ...state, result: null } };
        }
        try {
            await this.api.rfRecognizeCancel(deviceId);
        } catch (err) {
            console.warn("HAIR: clearing the result failed", err);
        }
    }

    /** The idle line's x: the line closes now, and stays closed. */
    private async _dismissRecognizeLine(deviceId: string): Promise<void> {
        if (this._expandedDevice?.id === deviceId) {
            this._expandedDevice = { ...this._expandedDevice, rolling_notice_dismissed: true };
        }
        this._devices = this._devices.map((d) =>
            d.id === deviceId ? { ...d, rolling_notice_dismissed: true } : d,
        );
        try {
            await this.api.dismissRfNotice(deviceId);
        } catch (err) {
            console.warn("HAIR: closing the line failed", err);
        }
    }

    private _renderExpanded(device: UnknownDevice) {
        const shown = device.signals;
        return html`
            <div class="expanded">
                <div class="signal-header">
                    <span>${t("sniffer.signals_head", { count: shown.length })}</span>
                    <span class="first-seen">${t("sniffer.first_seen", { time: fmtTime(device.first_seen) })}</span>
                </div>
                ${device.rolling && !device.dismissed ? this._renderPairing(device) : nothing}
                ${this._renderRecognizeLine(device)}
                <div class="signal-list">
                    ${keyed(
                        this._signalsVersion,
                        repeat(
                            shown,
                            (sig) => sig.id,
                            (sig) => {
                            const recentIdx = this._recentSignalIds.indexOf(sig.id);
                            const isLatest = recentIdx === 0;
                            const isPrevious = recentIdx === 1;
                            const isGlowing = this._glowSignalIds.has(sig.id);
                            const isHitFlash = this._hitFlashSignalIds.has(sig.id);
                            const blooming = this._bloomed.has(`sig:${sig.id}`);
                            const named = namedRow(sig);
                            if (named) {
                                return this._renderNamedRow(device, sig, named, {
                                    blooming, isLatest, isPrevious, isGlowing, isHitFlash,
                                });
                            }
                            return html`
                            <div
                                class="signal-row ${blooming ? "bloom" : ""} ${this._heard.signalId === sig.id ? "last-heard" : ""}"
                            >
                                ${device.dismissed
                                    ? ""
                                    : html`<ha-svg-icon
                                          class="signal-grip"
                                          .path=${ICON_GRIP}
                                          title=${t("devdetail.drag")}
                                      ></ha-svg-icon>`}
                                <div class="signal-info">
                                    <ir-signal-alias
                                        .api=${this.api}
                                        .deviceId=${device.id}
                                        .signal=${sig}
                                        ?open=${opensNameBox(sig)}
                                        .placeholder=${this._recognizedPlaceholder(device, sig)}
                                        ?disabled=${device.dismissed || heldRow(sig)}
                                        @alias-changed=${this._onAliasChanged}
                                    >
                                        <ir-tx-knobs
                                            slot="trailing"
                                            .sendCount=${sig.send_count}
                                            .spacingMs=${sig.send_spacing_ms ??
                                            null}
                                            .repeatCount=${sig.repeat_count}
                                            .decoded=${!!sig.decoded_protocol}
                                            .bypassed=${!!sig.tx_force_raw}
                                            .sendsKey=${"mirror.sends_times"}
                                        ></ir-tx-knobs>
                                        <ir-held-pill
                                            slot="trailing"
                                            .hass=${this.hass}
                                            .entityId=${this._buttonEntityFor(sig)}
                                        ></ir-held-pill>
                                    </ir-signal-alias>
                                </div>
                                <div class="chip-col">
                                    ${sig.medium === "rf"
                                        ? // A radio row: its family, read-only, or nothing.
                                          html`<ir-protocol-chip
                                              .family=${sig.rf_family ?? null}
                                          ></ir-protocol-chip>`
                                        : html`<ir-protocol-chip
                                              .protocol=${sig.decoded_protocol ?? null}
                                              .bypass=${!!sig.tx_force_raw}
                                              interactive
                                              ?disabled=${device.dismissed}
                                              @toggle-bypass=${(e: CustomEvent) =>
                                                  this._onToggleBypass(
                                                      device.id,
                                                      sig.id,
                                                      e.detail.bypass,
                                                  )}
                                          ></ir-protocol-chip>`}
                                </div>
                                <div class="hits-col ${isHitFlash ? "hit-flash" : ""}">
                                    ${sig.hit_count}
                                    ${tp("sniffer.hit_word", sig.hit_count)}
                                </div>
                                <div class="signal-meta">
                                    <span
                                        class="meta-time"
                                        title=${fmtTime(sig.last_seen)}
                                        >${relTime(sig.last_seen)}</span
                                    >
                                    <span class="meta-freq" title=${carrierTitle(sig)}
                                        >${signalCarrier(sig) ||
                                        (sig.medium === "rf" ? t("listen.band_unknown") : "")}</span
                                    >
                                </div>
                                ${this._renderSignalActions(device, sig, isLatest, isPrevious, isGlowing)}
                            </div>
                        `;
                            },
                        ),
                    )}
                </div>
            </div>
        `;
    }

    static styles = [actionChipStyles, syncDotsStyles, listenPillStyles, popoverStyles, trashButtonStyles, editButtonStyles, bloomStyles, headerChipStyles, protoGlyphStyles, bottomToastStyles, filterGlyphStyles, hiddenActivityStyles, css`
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
            color: var(--primary-color);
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
            gap: 8px;
        }

        /* Clear All anchor below the unknown-devices list.
           Moved out of the top toolbar in v0.2.1 to pair visually with
           the new "Clear All also wipes the hidden list" semantic, and
           to force the user to scroll past what they are about to delete
           before pressing the destructive button. */
        .clear-all-row {
            display: flex;
            justify-content: flex-end;
            margin-top: 16px;
        }
        /* Clear All, right-aligned (the Show hidden button above it left
           for the Hidden chip, RF hear round 1). */
        .bottom-bar {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 8px;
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
            color: var(--disabled-text-color);
            margin-bottom: 16px;
        }
        .empty h3 {
            color: var(--primary-text-color);
            margin: 8px 0;
        }
        .hint {
            font-size: 0.85rem;
            font-style: italic;
        }
        /* The first screen: a centered card, a group per medium with a
           modest heading, the receivers named as pills that wrap on a
           phone. */
        .first-screen {
            max-width: 620px;
            margin: 8px auto 0;
            padding: 32px 28px 24px;
            box-sizing: border-box;
        }
        .first-screen .empty-icon {
            margin-bottom: 8px;
            color: var(--secondary-text-color);
        }
        .first-screen h3 {
            font-size: 1.15rem;
            font-weight: 500;
        }
        .first-body {
            margin: 6px 0 0;
            color: var(--primary-text-color);
            line-height: 1.5;
        }
        .first-group,
        .first-last {
            max-width: 460px;
            margin: 20px auto 0;
            text-align: left;
            color: var(--primary-text-color);
        }
        .first-group h4 {
            margin: 0 0 -4px;
            font-size: 1rem;
            font-weight: 500;
        }
        .first-list {
            margin: 14px 0 0;
        }
        .first-label {
            font-size: 0.72rem;
            font-weight: 600;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            color: var(--secondary-text-color);
        }
        .first-line {
            margin: 2px 0 0;
            line-height: 1.5;
        }
        .first-pills {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-top: 6px;
        }
        .first-group .first-hint {
            margin-top: 8px;
            text-align: left;
        }
        .first-last {
            line-height: 1.6;
            padding-top: 14px;
            border-top: 1px solid var(--divider-color);
        }
        .first-hint {
            margin: 12px 0 0;
            font-size: 0.85rem;
            line-height: 1.55;
            color: var(--secondary-text-color);
        }
        .first-link {
            display: inline-block;
            margin-top: 14px;
            font-size: 0.85rem;
            color: var(--primary-color);
            text-decoration: none;
        }
        .first-link:hover {
            text-decoration: underline;
        }
        .first-pill {
            vertical-align: middle;
            margin: 0;
            font-family: inherit;
            line-height: normal;
        }
        button.first-pill:disabled {
            cursor: default;
            opacity: 0.6;
        }
        .first-pill-extra {
            color: var(--secondary-text-color);
            white-space: nowrap;
        }

        .device-list {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }

        .device {
            transition: box-shadow 200ms ease;
            position: relative;
            /* NOT overflow: hidden any more, and the spec asked why.
               Measured in a real browser at the card radii themes
               actually use: at HA's default 12px nothing is clipped,
               but from about 20px up the rounded corner starts eating
               the outer corner of a 24px button inset 6px, which is
               the whole hit target's edge and its hover wash with it.
               Clipping was only ever there for the hit flash, so the
               flash now clips itself on .device-row (below) and the
               card stops clipping anything. */
            overflow: visible;
            /* Subtle stroke in the Sniffer's accent blue (the radio-icon
               colour) at the same 0.3 as the Clips copper stroke. The
               rgba line is a fallback for webviews without color-mix. */
            border: 1px solid rgba(33, 150, 243, 0.3);
            border-color: color-mix(in srgb, var(--primary-color) 30%, transparent);
        }
        /* Arrival (BroadSniff Listen, 2026-10-17): the shared bloom
           from ir-bloom-styles, in the Sniffer's own blue (HA primary).
           It lands on the row the signal belongs to: the signal's row
           when its remote is open, the remote's header row when it is
           collapsed (that row is then the whole card). It replaces the
           old header-only row-flash, which lit the header of an open
           remote and left the user hunting for the row that fired. The
           Assign button's own glow still plays on top. */
        .device-row.bloom,
        .signal-row.bloom {
            --bloom-rgb: 3, 169, 244;
            --bloom-peak: #03a9f4;
            --bloom-edge: #4fc3f7;
        }
        /* Last heard: a faint wash of the arrival blue on the one row
           heard most recently, kept until the next signal lands
           anywhere. On a collapsed remote it is the header row, which
           is the whole card; inside an open remote it is the signal
           row. No border and no shadow (round 2, owner: "I like the
           glow, but I don't like the remaining stroke"): it is the
           only row with a different ground, which is enough, and it
           leaves the Assign button the loudest thing on the row. The
           signal row's wash is layered over the row's own ground, so
           the row stays opaque. Hover, declared further down, still
           shows over it. */
        .device-row.last-heard {
            background: rgba(3, 169, 244, var(--heard-alpha));
        }
        .signal-row.last-heard {
            background: linear-gradient(
                    rgba(3, 169, 244, var(--heard-alpha)),
                    rgba(3, 169, 244, var(--heard-alpha))
                ),
                var(--primary-background-color);
        }
        /* How much of the blue the wash carries. One number does not
           serve both themes: 7 percent read as near-black on a dark
           card and as nothing on white (owner, on the real box,
           2026-10-17). The host carries a "dark" attribute from HA's theme. */
        :host {
            --heard-alpha: 0.14;
            /* The active tile's glow is softer on a light page, and the
               second row's faint dots a little stronger. */
            --rr-glow: 35%;
            --rr-faint: 0.4;
        }
        :host([dark]) {
            --heard-alpha: 0.12;
            --rr-glow: 55%;
            --rr-faint: 0.25;
        }
        /* The row's own rounding, taken over from the card. A
           collapsed row IS the whole card, so it rounds all four
           corners; an expanded one is only the top of it and keeps its
           bottom edge square against the divider below. */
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
        .device.hidden-remote {
            opacity: 0.6;
        }

        .device-row {
            display: flex;
            align-items: center;
            padding: 12px 16px;
            cursor: pointer;
            gap: 12px;
            /* The corner controls anchor to the HEADER ROW, not the
               card (owner bench 2026-09-12): anchored to the card, the
               eye slid to the bottom of the signal list whenever a row
               was open. Both controls belong to the header. */
            position: relative;
            /* Four header actions now (2026-07-29 footer merge): let the
               row wrap on narrow viewports instead of crushing the name. */
            flex-wrap: wrap;
            /* The two corner controls are 24px boxes stacked on the
               right edge with a 4px inset each, so the card needs 56px
               of inside height or their hit areas overlap and the one
               below steals clicks from the one above. The 32px chevron
               already produces exactly that; this floor keeps it true
               if --hair-chevron-size is tuned down. Padding is
               untouched, per the spec's "must not change" list. */
            box-sizing: border-box;
            min-height: 56px;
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
        .protocol {
            font-weight: 600;
            font-size: 0.95rem;
            cursor: text;
            border-bottom: 1px dashed transparent;
            transition: border-color 150ms ease;
        }
        .device-icon {
            --mdc-icon-size: 16px;
            color: var(--primary-color);
            flex-shrink: 0;
        }
        /* Remote drag handle (replaces the radio icon): blue, matches tab. */
        /* The remote's drag handle (glyph spec, RF hear round 1): a real
           button in a fixed 24px slot holding the protocol glyph, which
           crossfades to the blue grip on row hover or handle focus (about
           120ms; instant under reduced motion). The whole slot is the
           drag target, glyph or grip; the slot never changes width, so
           the name never shifts. On touch there is no hover: the glyph
           stays. */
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
        /* Grey, dot and lines both (fix round 1, item 4): the glyph
           labels the row; it does not call for the eye. */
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
            color: var(--primary-color);
            opacity: 0;
        }
        /* Grab only on the glyph (fix round 1, item 9): the grip shows
           while the pointer is over the handle itself, never for the
           whole row, whose own click targets keep the default cursor. */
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
        /* Signal drag handle: gray, same as the hits / time / frequency meta. */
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
        /* SortableJS marks the element being dragged. */
        ha-card.sortable-ghost,
        .signal-row.sortable-ghost {
            opacity: 0.4;
        }
        .protocol:not(.locked):hover {
            border-bottom-color: var(--primary-color);
        }
        .protocol.locked {
            cursor: default;
        }
        .edit-icon {
            --mdc-icon-size: 14px;
            color: var(--secondary-text-color);
            cursor: pointer;
            opacity: 0.4;
            transition: opacity 150ms ease;
        }
        .device-header:hover .edit-icon {
            opacity: 0.8;
        }
        .edit-icon:hover {
            opacity: 1 !important;
            color: var(--primary-color);
        }
        /* ADOPT DEVICE (2026-07-28): the promote and linked-count chips
           collapsed into one green button next to Hide, matching the
           closet's -- green family, dot as the count. */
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
        .rename-input {
            font-weight: 600;
            font-size: 0.95rem;
            font-family: inherit;
            border: 1px solid var(--primary-color);
            border-radius: 4px;
            padding: 2px 6px;
            background: var(--card-background-color, #fff);
            color: var(--primary-text-color);
            outline: none;
            width: 140px;
        }
        .address {
            font-size: 0.8rem;
            color: var(--secondary-text-color);
            font-family: monospace;
        }
        .hidden-badge {
            font-size: 0.7rem;
            background: var(--disabled-color, #999);
            color: white;
            padding: 1px 6px;
            border-radius: 4px;
            text-transform: uppercase;
        }
        .device-stats {
            display: inline-flex;
            align-items: center;
            gap: 12px;
            font-size: 0.85rem;
            color: var(--secondary-text-color);
        }
        .stat strong {
            color: var(--primary-text-color);
        }
        /* THE CORNER CONTROLS (remote-header redesign, owner-approved
           2026-08-22; Sniffer only this round, the Clipper and the
           Plucker keep their inline cans).
           Three stages, and the middle one is the whole idea: nearly
           invisible until you are looking at this row at all, plain
           grey once you are, and only coloured once you are on the
           control itself. Delete and hide are rare, and one of them is
           destructive, so they recede until wanted while the chevron
           stays the obviously-clickable thing on the row's right edge.

           Vertical inset is 4px, not the spec's 6px. The spec assumed
           the corner boxes fit in space the row already leaves empty;
           measured, they do not. A 24px box at a 6px inset needs 60px
           of card and the row is 56px inside, so at 6px the two boxes
           overlapped by 4px and the lower one took clicks meant for
           the upper. 4px is the inset that makes two 24px boxes meet
           exactly, with no overlap. Horizontal inset stays 6px, which
           is what the chevron's clearance is measured from. */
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
        .corner-btn ha-svg-icon {
            --mdc-icon-size: 18px;
        }
        .corner-delete {
            top: 4px;
        }
        .corner-hide,
        .corner-restore {
            bottom: 4px;
        }
        .corner-hide ha-svg-icon,
        .corner-restore ha-svg-icon {
            /* A shade smaller than the X above it (owner, 2026-09-12):
               the eye is a round glyph and reads larger than an X of
               the same nominal size, so 18px minus about 7% evens the
               pair out; the owner settled on 15px after seeing 16.7
               live. The 24px hit box is unchanged. */
            --mdc-icon-size: 15px;
        }
        .device-row:hover .corner-btn {
            opacity: 0.5;
        }
        /* Delete keeps the house can's exact hover treatment, ember on
           an ember wash, so the act reads the same wherever it lives. */
        .corner-delete:hover {
            opacity: 1;
            background: rgba(230, 81, 0, 0.2);
            color: #e65100;
        }
        /* Hiding is not destructive, so it does not borrow delete's
           red. Blue going out of sight, green coming back. */
        .corner-hide:hover {
            opacity: 1;
            background: rgba(77, 171, 247, 0.2);
            color: var(--focus-blue, #4dabf7);
        }
        .corner-restore:hover {
            opacity: 1;
            background: rgba(76, 175, 80, 0.2);
            color: #4caf50;
        }
        /* TOUCH (owner ruling 2026-09-12). A three-stage reveal whose
           middle stage is row-hover has no middle stage on a
           touchscreen, so the rest state would be the near-invisible
           one and nobody would find either control. Where there is no
           hover at all, both sit permanently at the row-hover level:
           still grey, still uncoloured, but visible. Their own tap
           still runs the rules above. */
        @media (hover: none) {
            .corner-btn {
                opacity: 0.5;
            }
        }

        /* THE CHEVRON (Row B of the r3 mockup). A round hit target with
           nothing in it at rest but a faint ring, and a soft grey wash
           on hover -- the same wash language the corner controls use,
           circular instead of rounded-square.

           The three numbers are custom properties because the owner is
           tuning them live (ruling 2026-09-12). The border is declared
           at rest rather than added on hover so hovering can never
           change the button's size. */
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

        .expanded {
            border-top: 1px solid var(--divider-color);
            padding: 12px 16px 16px;
        }
        .signal-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.85rem;
            font-weight: 500;
            margin-bottom: 8px;
        }
        .first-seen {
            color: var(--secondary-text-color);
            font-weight: 400;
        }
        /* A rolling remote's line, above its rows. */
        .pair-strip {
            display: block;
            margin: 0 0 10px;
            padding: 6px 8px 6px 10px;
            border-radius: 8px;
            background: var(--secondary-background-color);
            font-size: 0.85rem;
        }
        .pair-hint {
            color: var(--primary-text-color);
        }
        /* Recognize Remote's line on a card whose code keeps changing:
           the glyph, the sentence with the number of buttons, Recognize
           and the x on one line; on a phone the button gets a line of
           its own. */
        .rr-line {
            display: flex;
            align-items: center;
            gap: 12px;
            margin: 0 0 10px;
            padding: 6px 8px 6px 10px;
            border-radius: 8px;
            background: var(--secondary-background-color);
            font-size: 0.85rem;
            color: var(--primary-text-color);
        }
        .rr-glyph {
            --mdc-icon-size: 20px;
            width: 20px;
            height: 20px;
            flex: none;
            color: var(--primary-color);
        }
        .rr-sent {
            flex: 1;
            min-width: 0;
            line-height: 1.6;
        }
        .rr-brow {
            flex: none;
            display: flex;
        }
        /* The dropdown and its chevron, drawn from the theme. */
        .rr-dd {
            position: relative;
            display: inline-flex;
            vertical-align: middle;
            margin: 0 4px;
            top: -1px;
        }
        .rr-dd::after {
            content: "";
            position: absolute;
            right: 4px;
            top: 3px;
            width: 14px;
            height: 14px;
            pointer-events: none;
            background: var(--secondary-text-color);
            -webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M7 10l5 5 5-5' fill='none' stroke='black' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center / 14px no-repeat;
            mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M7 10l5 5 5-5' fill='none' stroke='black' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center / 14px no-repeat;
        }
        .rr-count {
            width: 56px;
            height: 20px;
            box-sizing: border-box;
            border: 1px solid var(--divider-color);
            border-radius: 6px;
            background: var(--primary-background-color);
            color: var(--primary-text-color);
            font-family: inherit;
            font-size: 0.8rem;
            padding: 0 18px 0 8px;
            -webkit-appearance: none;
            appearance: none;
            cursor: pointer;
        }
        .rr-count.empty {
            color: var(--disabled-text-color, var(--secondary-text-color));
        }
        .rr-count:focus {
            outline: none;
            border-color: var(--primary-color);
        }
        .rr-count option {
            background: var(--card-background-color);
            color: var(--primary-text-color);
        }
        /* Recognize: filled, as the panel's primary action. */
        .rr-go {
            flex: none;
            background: var(--primary-color);
            color: var(--text-primary-color, #fff);
            border: none;
            border-radius: 4px;
            padding: 7px 14px;
            font-size: 0.8rem;
            font-weight: 500;
            font-family: inherit;
            white-space: nowrap;
            cursor: pointer;
        }
        .rr-go:disabled {
            background: var(--divider-color);
            color: var(--secondary-text-color);
            opacity: 0.75;
            cursor: default;
        }
        /* The strip of a session: the instruction and Cancel, then one
           tile per button with its two rows of dots. */
        .rr-strip {
            container: rr-strip / inline-size;
            margin: 0 0 10px;
            padding: 10px 12px 12px;
            border-radius: 8px;
            background: var(--secondary-background-color);
            font-size: 0.85rem;
        }
        .rr-top {
            display: flex;
            align-items: flex-start;
            gap: 10px;
            min-height: 28px;
            margin-bottom: 10px;
        }
        .rr-instr {
            flex: 1;
            color: var(--primary-text-color);
            line-height: 1.4;
        }
        .rr-ok {
            --mdc-icon-size: 18px;
            width: 18px;
            height: 18px;
            flex: none;
            color: var(--success-color, #43a047);
        }
        .rr-cancel {
            flex: none;
            background: none;
            border: 1px solid var(--divider-color);
            border-radius: 6px;
            color: var(--primary-text-color);
            font-family: inherit;
            font-size: 0.8rem;
            font-weight: 500;
            padding: 4px 12px;
            line-height: 1.3;
            cursor: pointer;
        }
        .rr-row {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            row-gap: 10px;
        }
        .rr-row.many {
            flex-wrap: nowrap;
        }
        .rr-marks {
            height: 64px;
            display: flex;
            flex-direction: column;
            justify-content: center;
            gap: 6px;
            margin-right: 8px;
            font-size: 0.68rem;
            color: var(--secondary-text-color);
            flex: none;
        }
        .rr-marks .sp {
            height: 11px;
        }
        .rr-marks .rows {
            display: flex;
            flex-direction: column;
            gap: 5px;
        }
        .rr-marks .rows span {
            height: 8px;
            line-height: 8px;
            transition: opacity 250ms ease;
        }
        .rr-marks .dim {
            opacity: 0.3;
        }
        .rr-marks .soft {
            opacity: 0.65;
        }
        .rr-tile {
            position: relative;
            width: 76px;
            height: 64px;
            border-radius: 10px;
            border: 1px solid var(--divider-color);
            background: var(--primary-background-color);
            box-sizing: border-box;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 6px;
            flex: none;
            transition: border-color 250ms ease, box-shadow 250ms ease, opacity 250ms ease;
        }
        .rr-row.many .rr-tile {
            flex: 1 1 0;
            width: auto;
            min-width: 0;
        }
        .rr-tile.active {
            border-color: var(--primary-color);
            box-shadow: 0 0 0 1px var(--primary-color),
                0 0 14px color-mix(in srgb, var(--primary-color) var(--rr-glow), transparent);
        }
        .rr-tile.wait {
            opacity: 0.45;
        }
        .rr-lbl {
            font-size: 0.72rem;
            line-height: 11px;
            height: 11px;
            color: var(--secondary-text-color);
            white-space: nowrap;
        }
        .rr-tile.active .rr-lbl {
            color: var(--primary-text-color);
        }
        .rr-dots {
            display: flex;
            flex-direction: column;
            gap: 5px;
        }
        .rr-tile .dots i.on {
            box-shadow: none;
        }
        .rr-tile.active .dots i.on {
            box-shadow: 0 0 6px var(--primary-color);
        }
        .rr-tile .dots.faint i {
            opacity: var(--rr-faint);
        }
        /* A badge on the tile's top-right corner, ringed in the strip's
           color so it reads against the border. */
        .rr-mark {
            position: absolute;
            top: -6px;
            right: -6px;
            --mdc-icon-size: 16px;
            width: 16px;
            height: 16px;
            border-radius: 50%;
            background: var(--secondary-background-color);
            box-shadow: 0 0 0 2px var(--secondary-background-color);
        }
        .rr-mark.ok {
            color: var(--success-color, #43a047);
        }
        .rr-mark.bad {
            color: var(--warning-color, #f5a623);
        }
        .rr-chev {
            flex: none;
            width: 14px;
            text-align: center;
            color: var(--secondary-text-color);
            opacity: 0.5;
            font-size: 0.8rem;
            line-height: 1;
        }
        .rr-gap {
            flex: none;
            width: 6px;
        }
        .rr-ret {
            flex: none;
            margin-left: 10px;
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 2px;
            color: var(--secondary-text-color);
            opacity: 0.6;
            font-size: 0.68rem;
            transition: color 250ms ease, opacity 250ms ease;
        }
        .rr-ret ha-svg-icon {
            --mdc-icon-size: 18px;
            width: 18px;
            height: 18px;
        }
        .rr-ret.turn {
            color: var(--primary-color);
            opacity: 1;
        }
        @media (max-width: 600px) {
            .rr-line {
                flex-wrap: wrap;
                align-items: flex-start;
                row-gap: 8px;
            }
            .rr-line .every-press-x {
                order: 1;
                margin-top: 2px;
            }
            .rr-brow {
                order: 2;
                flex-basis: 100%;
                justify-content: flex-end;
            }
            .rr-strip {
                padding: 10px;
            }
            /* No chevrons on a phone: the tiles keep the small gap. */
            .rr-chev {
                width: 6px;
                visibility: hidden;
            }
        }
        .every-press-x {
            flex: none;
            width: 20px;
            height: 20px;
            margin-left: 2px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            background: none;
            border: none;
            padding: 0;
            border-radius: 4px;
            cursor: pointer;
            color: var(--secondary-text-color);
            opacity: 0.6;
            transition: background 150ms ease, opacity 150ms ease;
        }
        .every-press-x ha-svg-icon {
            --mdc-icon-size: 14px;
            width: 14px;
            height: 14px;
        }
        .every-press-x:hover {
            background: var(--divider-color);
            opacity: 1;
        }
        .pair-warn {
            color: var(--warning-color, #ffa600);
        }
        /* The prominent clock, left of the pairing line. */
        .pair-clock {
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }
        .pair-clock ha-svg-icon {
            color: var(--primary-color);
            --mdc-icon-size: 20px;
            width: 20px;
            height: 20px;
        }
        /* Forget, sized and coloured like the row's delete icon. */
        .pair-forget {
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
        .pair-forget:hover {
            background: color-mix(in srgb, ${EMBER_VAR} 20%, transparent);
            color: ${EMBER_VAR};
        }
        .pair-forget ha-svg-icon {
            --mdc-icon-size: 18px;
        }
        /* The small, muted clock after a paired card's name. */
        .paired-glyph {
            display: inline-flex;
            align-items: center;
            color: var(--secondary-text-color);
            flex: 0 0 auto;
        }
        .paired-glyph ha-svg-icon {
            --mdc-icon-size: 14px;
            width: 14px;
            height: 14px;
        }
        .channel-chip {
            font-size: 0.75rem;
            color: var(--secondary-text-color);
            white-space: nowrap;
        }
        .signal-list {
            display: flex;
            flex-direction: column;
            gap: 4px;
        }
        .signal-row {
            display: flex;
            align-items: center;
            /* One pixel of the old 6px 8px padding is now a transparent
               border, so the bloom has an
               edge to colour without the row changing size. */
            padding: 5px 7px;
            border: 1px solid transparent;
            /* Match the page background so the Sniffer signal rows blend
               with the panel backdrop instead of reading as highlighted
               peach strips, mirroring the device-detail command row
               treatment. Device-row hover (above) and action-btn hover
               (below) still use --secondary-background-color so hover
               feedback stays distinguishable. */
            background: var(--primary-background-color);
            border-radius: 4px;
            gap: 8px;
            flex-wrap: wrap;
        }
        /* A row that arrives with a name (an MC64 row): two lines, on the
           Device command row's anatomy (ir-command-row). The grip, then a body
           whose first line is the name, the quiet meta and the protocol
           chip, with the actions pushed right; the second line is the
           diamonds alone, under the name's first letter. */
        .signal-row.named {
            flex-wrap: nowrap;
            align-items: flex-start;
            padding: 7px 9px;
        }
        .signal-row.named .signal-grip {
            margin-top: 6px;
        }
        .named-body {
            display: flex;
            flex-direction: column;
            gap: 4px;
            flex: 1 1 auto;
            min-width: 0;
        }
        .named-top {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 4px 12px;
            min-height: 28px;
        }
        .named-meta {
            font-size: 0.8rem;
            color: var(--secondary-text-color);
            white-space: nowrap;
            transition: color 300ms ease;
        }
        .named-meta.hit-flash {
            color: var(--primary-color);
        }
        .named-end {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            margin-left: auto;
            flex-wrap: wrap;
            justify-content: flex-end;
        }
        .named-diamonds {
            display: flex;
            flex-wrap: wrap;
            gap: 1px;
            line-height: 1;
        }
        .named-diamonds .diamond {
            font-size: 0.7rem;
        }
        .named-diamonds .diamond.long {
            color: ${DIAMOND_LONG_VAR};
        }
        .named-diamonds .diamond.short {
            color: ${DIAMOND_SHORT_VAR};
        }
        @media (max-width: 768px) {
            /* On a phone the actions take their own line between the
               name and the diamonds, as the Device row wraps. */
            .named-end {
                flex-basis: 100%;
            }
        }
        /* Mobile layout.
           On narrow viewports the diamond pattern inside .signal-info
           wraps internally into a tall column, and flex/align-center
           floats the action buttons (Assign / Test / Trigger / Delete)
           into the vertical middle of the row with huge whitespace
           above and below. Giving .signal-actions a full flex line of
           its own settles them into their own band underneath, which is
           what that whitespace needed.

           This was a 2-column grid until 2026-08-22, and the grid is
           what put a wide empty gap next to the drag handle: auto-
           placement dropped the tiny grip into the 1fr column and pushed
           the real content (alias or diamonds) into the narrow auto
           column beside it. Only .signal-actions carried an explicit
           placement, so it was the one thing that landed where intended.
           flex-basis fixes the button band the grid was added for
           without rearranging everything above it.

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
        /* A remote's row on a phone (mobile pass, 2026-10-17): one rule
           whatever the numbers are. The name is the first line and the
           stats are always the second, lined up under the name; USE
           and the chevron stay on the row; the X and the hide eye move
           into the open row (_renderNarrowActions), so nothing on the
           row has to fight the name for width. */
        .row-actions-narrow {
            display: none;
        }
        @media (max-width: 768px) {
            /* One grid for the whole row: the info wrappers step aside
               (display: contents) so the stats line can run the row's
               full width, under USE and the chevron too, and never has
               to break a number from its word, even at 320px. */
            .device-row {
                display: grid;
                grid-template-columns: auto minmax(0, 1fr) auto auto;
                grid-template-areas:
                    "grip name btns chev"
                    "stats stats stats stats"
                    "extra extra extra extra";
                align-items: center;
                column-gap: 8px;
                row-gap: 2px;
                padding: 10px 12px;
                min-height: 0;
            }
            .device-info,
            .device-header {
                display: contents;
            }
            .device-row .remote-handle {
                grid-area: grip;
            }
            .device-row .protocol,
            .device-row .rename-input {
                grid-area: name;
                min-width: 0;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
            }
            .device-row .row-btns {
                grid-area: btns;
            }
            .device-row .expand-btn {
                grid-area: chev;
            }
            .device-stats {
                grid-area: stats;
                padding-left: 26px;
                flex-wrap: wrap;
                column-gap: 12px;
                row-gap: 0;
            }
            .device-stats .stat {
                white-space: nowrap;
            }
            .device-row .address,
            .device-row .hidden-badge {
                grid-column: 1 / -1;
                justify-self: start;
                margin-left: 26px;
            }
            .corner-btn {
                display: none;
            }
            .expand-btn {
                margin-right: 0;
                margin-left: 4px;
            }
            .row-actions-narrow {
                display: flex;
                justify-content: flex-end;
                gap: 8px;
                padding: 10px 12px;
                border-top: 1px solid var(--divider-color);
            }
            .row-actions-narrow + .expanded {
                border-top: none;
                padding-top: 4px;
            }
            .row-actions-narrow ha-svg-icon {
                --mdc-icon-size: 16px;
            }
        }
        /* Fixed, centred columns (owner ruling 2026-08-01). Anchoring the
           chip to the label would make it walk left and right down the
           list, because rows show a diamond run until they are named and
           an alias after. The hits move into their own column for the
           same reason, so the two stack cleanly whatever the diamonds do.
           A row that decoded nothing holds the column EMPTY rather than
           absent, keeping everything after it on one vertical line. */
        /* 88px, measured rather than guessed: the widest label the chip
           can render is SYMPHONY12 at 83.5px (SAMSUNG32 is 77, BYPASS
           54). Every pixel not spent here goes to the diamonds, because
           .signal-info is flex:1 and takes whatever the fixed columns
           leave. */
        .chip-col {
            flex: 0 0 88px;
            display: flex;
            justify-content: center;
            align-items: center;
        }
        /* 52px. "9999 hits" measures 45.4px, so four digits never
           needed the 72px an earlier pass reserved for them. */
        .hits-col {
            flex: 0 0 52px;
            text-align: center;
            font-size: 11px;
            color: var(--secondary-text-color);
            white-space: nowrap;
        }
        /* The floor matters more than it looks. .signal-info is the only
           shrinkable item on the row's first line -- chip-col, hits-col
           and signal-actions are all fixed, and signal-meta is nowrap --
           so as the window narrows it absorbs the entire deficit. With
           min-width 0 it was squeezed to 4px before the line finally
           overflowed enough to wrap the actions, and the diamonds inside
           it stacked into a 2-wide column 367px tall. Ten pixels of
           window width then swung the row between 384px and 80px.
           A floor makes the line run out of room while this still has
           usable width, so the actions wrap early and that cliff never
           forms. Measured 2026-08-23: worst-case row height 416px -> 101px,
           worst width-to-height jump 304px -> 22px. */
        .signal-info {
            flex: 1;
            min-width: 180px;
        }
        .signal-code {
            font-size: 0.82rem;
            word-break: break-all;
        }
        .signal-short-label {
            font-size: 0.82rem;
            color: var(--secondary-text-color);
            font-style: italic;
        }
        .diamonds {
            display: inline-flex;
            gap: 1px;
            flex-wrap: wrap;
            line-height: 1;
        }
        .diamond {
            font-size: 0.7rem;
        }
        .diamond.long {
            color: ${DIAMOND_LONG_VAR};
        }
        .diamond.short {
            color: ${DIAMOND_SHORT_VAR};
        }
        /* Fixed, centred cells for the same reason the chip and hits
           columns are fixed (owner ruling 2026-08-01). The relative time
           is the one string in the row whose width really moves: "5d
           ago" measures 34px and "13h ago" 40px, and because
           .signal-info is flex:1 it surrendered that difference, sliding
           the chip and the hits a few pixels row to row. Nothing here
           may size to its content.

           58px is set by the LONGEST form, which is minutes rather than
           days: relTime yields "{count} min ago" below the hour, so
           "59 min ago" (55.6px) is wider than "365d ago" (46.7) or even
           "1000d ago" (53). Days keep counting rather than rolling into
           years, so a signal heard three years ago reads "1095d ago"
           and still fits.

           The frequency column is sized for a radio band, "433.92 MHz"
           (about 64px) since RF hear round 1; infrared's widest carrier,
           "455 kHz", is 40.9px. */
        .signal-meta {
            display: flex;
            gap: 8px;
            font-size: 0.8rem;
            color: var(--secondary-text-color);
            white-space: nowrap;
        }
        .meta-time {
            flex: 0 0 58px;
            text-align: center;
        }
        .meta-freq {
            flex: 0 0 66px;
            text-align: center;
        }
        .signal-actions {
            display: flex;
            gap: 4px;
            flex-shrink: 0;
        }

        /* The receiver row under the title (fix round 1): the pills,
           then the three filter glyphs right-justified on the same
           line. On a phone the glyphs take their own line, still
           right-justified, under the pills. */
        /* The glyphs sit on the bottom line, right above the remotes
           they filter (owner 18:20), however many lines the pills take. */
        .sniffer-head {
            display: flex;
            align-items: flex-end;
            gap: 8px;
            margin: 4px 0 12px;
        }
        .sniffer-head .listen-row {
            flex: 1 1 auto;
            min-width: 0;
            margin: 0;
        }
        .show-glyphs {
            flex: none;
            display: inline-flex;
            align-items: center;
            gap: 2px;
            margin-left: auto;
            /* Down into the head's bottom margin, so the glyphs sit just
               above the remotes they filter (owner, 20:46 PT). */
            margin-bottom: -9px;
        }
        @media (max-width: 600px) {
            .sniffer-head {
                flex-wrap: wrap;
            }
            .sniffer-head .listen-row {
                flex-basis: 100%;
            }
            .show-glyphs {
                width: 100%;
                justify-content: flex-end;
            }
        }
        /* The glyphs themselves: filterGlyphStyles, shared with the
           homepage's Devices and Remotes headers (item 14). */
        .filter-empty {
            padding: 24px;
            text-align: center;
            color: var(--secondary-text-color);
            font-size: 0.85rem;
        }

        /* The ring and the dot on the eye and the IR and RF glyphs:
           hiddenActivityStyles (hidden-activity.ts). */

        /* Latest signal: deep green fill (AA contrast with the white
           label) with a mint rim that previews the hit ring. Locked
           design: sniffer-hit-glow.md -- the earlier same-green halo
           read as a blob against the fill. */
        .action-btn.assign-btn.recent-latest {
            color: #fff;
            background: #2e7d32;
            border-color: #69f0ae;
        }
        .action-btn.assign-btn.recent-latest:hover {
            background: #1b5e20;
        }

        /* Previous signal: muted green outline Assign button */
        .action-btn.assign-btn.recent-previous {
            color: rgba(46, 125, 50, 0.6);
            border-color: rgba(46, 125, 50, 0.25);
            background: rgba(46, 125, 50, 0.06);
        }
        .action-btn.assign-btn.recent-previous:hover {
            background: rgba(46, 125, 50, 0.12);
        }

        /* Hit pulse: the mint rim blooms into a ring, brighter than
           the fill so the halo separates instead of blobbing. */
        .action-btn.assign-btn.glow {
            animation: assign-glow 1.4s ease-out;
        }
        @keyframes assign-glow {
            0% { box-shadow: 0 0 0 0 rgba(105, 240, 174, 0.9); }
            35% { box-shadow: 0 0 0 2px #69f0ae, 0 0 12px 5px rgba(105, 240, 174, 0.55); }
            100% { box-shadow: 0 0 0 0 rgba(105, 240, 174, 0); }
        }

        /* Hit count flash animation */
        .signal-meta .hit-flash {
            animation: hit-count-glow 1.2s ease-out;
        }
        @keyframes hit-count-glow {
            0% { color: #2e7d32; text-shadow: 0 0 6px rgba(46, 125, 50, 0.8); }
            100% { color: inherit; text-shadow: none; }
        }

        /* Collapsed stats flash on hit */
        .device-stats.stats-flash strong {
            color: var(--primary-color);
            transition: color 300ms ease;
        }
    `, unsafeCSS(stripGridCss()), toolbarStyles];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-signal-monitor": IrSignalMonitor;
    }
}
