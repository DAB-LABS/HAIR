/**
 * The Wigs tab (v0.7.0 Big Wig) -- the closet of portable code sets.
 *
 * Brand rows per the owner-approved C6/C8 mockups: one collapsible row
 * per brand (the panel's established expand gesture), Unbranded bucket
 * pinned at TOP, alphabetical always, no drag reorder -- the closet is
 * a reference catalog and the sort IS the feature. Uniform 14px count
 * dots (slate = library codebooks inside, oxblood = your wigs inside;
 * bare dot = 1, numbered = more); the toolbar filter chips wear the
 * same dots and ARE the legend. Search matches brand and wig names and
 * auto-expands hits.
 *
 * Wig rows: source dot, name, signal count, then a fixed-width glyph
 * slot (copy glyph opens the editor popover, user wigs only; library
 * rows stay non-editable but carry download / CLIP / ADOPT since
 * v0.8.1 via the codebook->wig snapshot primitive) and TRY ON flush
 * right. TRY ON materializes through the same import path as the
 * Clipper picker:
 * fresh decode per signal, and re-trying a wig collapses onto the
 * existing clipped remote instead of minting a twin.
 *
 * The editor dialog carries the plain-English origin sentence (the
 * tested/untested fact is diagnostic, not navigational -- design
 * history in wigs.md section 5), NAME / BRAND / MODEL / NOTES, and
 * SAVE / DOWNLOAD / DELETE. Download tries a blob anchor and falls
 * back to copy-JSON -- the panel iframe taught us to distrust it
 * (v0.5.x clipboard affair).
 *
 * Accent: oxblood leather (owner ruling 2026-07-20) -- the barber
 * chair, not the AI-design plum the early mockups wore.
 *
 * Authoritative design: docs/internal/plans/wigs-tab-mockup-c8.html.
 */
import { LitElement, html, css } from "lit";
import { toolbarStyles } from "./ir-toolbar-styles.js";
import { headerChipStyles } from "./ir-header-chip-styles.js";
import { customElement, property, state } from "./decorators.js";
import { t, tp } from "./localize.js";
import {
    ICON_TRASH,
    TRASH_VIEWBOX,
    downloadButtonStyles,
    editButtonStyles,
    renderDownloadBtn,
    renderEditBtn,
    trashButtonStyles,
} from "./ir-icons.js";
import { HairApi } from "./api.js";
import { renderKindField } from "./ir-save-metadata-fields.js";
import { dialogStyles } from "./ir-dialog-styles.js";
import { actionChipStyles } from "./ir-action-chip-styles.js";
import { popoverStyles } from "./ir-popover-styles.js";
import { COMB_PATH } from "./ir-comb-report.js";
import "./ir-comb-report.js";
import { displayTemp, installUnit } from "./temperature.js";
import "./ir-confirm-dialog.js";
import "./ir-supersede-dialog.js";
import "./ir-count-dot.js";
import "./ir-loading-scene.js";
import { refreshOutcome } from "./closet-refresh.js";
import "./ir-claims-ledger.js";
import "./ir-promote-dialog.js";
import "./ir-promote-remote-dialog.js";
import "./ir-use-fork-popup.js";
import "./ir-pin-prompt-dialog.js";
import type {
    CodeBrand,
    CodeCodebook,
    CombSummary,
    FittingSummary,
    IRDevice,
    KindEntry,
    LinkedEntry,
    MatrixSummary,
    ReverseSupersessionBlock,
    SupersessionBlock,
    TriggerRemoteInfo,
    WigInfo,
    WigInvalid,
    WigsList,
} from "./types.js";
import { PINNING_UI_ENABLED } from "./ir-pin-flag.js";
import { singleOppositeLink } from "./ir-pin-link-match.js";
import { wigSubFiles } from "./rf-code.js";
import { pickOneFile } from "./file-pick.js";

type FilterChip = "all" | "library" | "yours" | "perfect";

interface ClosetRow {
    // One entry a brand row can hold: a library codebook or a local wig.
    source: "library" | "local";
    id: string; // codebook id ("module:Class" or "wig:<filename>")
    label: string;
    signalCount: number;
    signalNames: string[];
    wig?: WigInfo;
}

/** The USE fork's two possible sources on this surface (signpost 3,
 *  Track 3 item 1) -- mirrors _onAdoptClick's own wig-vs-codebook
 *  discrimination, which predates this track. */
type UseForkSource =
    | { kind: "wig"; wig: WigInfo }
    | { kind: "codebook"; row: ClosetRow };

interface BrandRow {
    key: string;
    label: string;
    unbranded: boolean;
    rows: ClosetRow[];
}

const UNBRANDED_KEY = "_unbranded";

// Wig (SVG Repo, owner-supplied images/wig.svg), scaled to the 24x24
// tool-icon box like the clippers, mirror, and tweezers before it.
export const ICON_WIG =
    "M 2.45,21.37 C 1.74,20.36 1.30,18.28 0.95,18.06 C 0.59,17.83 0.40,15.85 0.57,15.36 C 0.74,14.87 0.11,13.99 0.01,13.26 C -0.08,12.53 0.44,11.84 0.42,11.52 C 0.41,11.20 0.22,9.08 1.02,7.47 C 1.45,6.62 2.67,5.28 3.93,4.70 C 5.05,4.18 6.23,4.38 6.31,4.25 C 6.46,3.98 7.34,2.27 7.95,2.45 C 7.11,3.28 7.24,4.21 7.24,4.21 C 7.24,4.21 10.07,2.34 12.34,2.45 C 14.61,2.56 19.16,5.47 19.31,5.56 C 19.46,5.66 18.97,4.63 18.11,3.50 C 18.97,3.54 20.34,6.20 20.51,6.35 C 20.68,6.50 20.79,6.37 20.51,5.23 C 21.09,5.30 21.33,6.87 21.63,7.44 C 21.93,8.00 22.79,8.02 22.72,10.13 C 24.03,10.21 24.22,14.05 23.80,14.78 C 23.63,17.29 23.21,18.34 22.79,19.31 C 22.37,20.29 21.82,21.56 21.82,21.56 C 21.82,21.56 21.95,17.42 21.24,14.39 C 20.74,12.26 19.60,10.98 18.71,10.79 C 16.55,10.34 12.30,10.70 11.81,11.30 C 10.72,11.69 5.38,9.87 4.28,10.73 C 3.64,11.24 2.89,13.16 2.90,14.67 C 2.91,15.73 3.57,15.53 3.61,16.58 C 3.63,17.16 3.06,17.54 2.75,18.45 C 2.50,19.18 2.50,20.39 2.45,21.37";

// Shared expand chevrons -- the same mdi paths the Sniffer/Clipper
// cards use, so every disclosure arrow in the panel is one glyph.
const ICON_EXPAND = "M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z";
const ICON_COLLAPSE = "M7.41,15.41L12,10.83L16.59,15.41L18,14L12,8L6,14L7.41,15.41Z";

// The drop-bar title names the formats the closet accepts; each
// name links to the format's home. The locale strings carry {wig}-style
// placeholders so every language keeps its own sentence around the
// untranslated format names (localize.ts owner ruling), and the render
// splits on the placeholders instead of substituting text.
// Harmony and irdb are named without a link.
const DROP_FORMAT_LINKS: Record<string, { label: string; url?: string }> = {
    wig: {
        label: "Wig",
        // Points at the community wig-sharing repo now that it exists,
        // replacing the docs/wig-format.md link (owner ruling 2026-07-29).
        url: "https://github.com/DAB-LABS/WigShop",
    },
    smartir: {
        label: "SmartIR",
        url: "https://github.com/smartHomeHub/SmartIR",
    },
    flipper: {
        label: "Flipper",
        url: "https://github.com/logickworkshop/Flipper-IRDB",
    },
    lirc: { label: "LIRC", url: "https://lirc.sourceforge.net/remotes/" },
    girr: { label: "Girr", url: "https://www.harctoolbox.org/Girr.html" },
    harmony: { label: "Harmony" },
    globalcache: { label: "Global Cache", url: "https://www.globalcache.com/" },
    tasmota: {
        label: "Tasmota",
        url: "https://tasmota.github.io/docs/Tasmota-IR/",
    },
    irdb: { label: "irdb" },
};
const DROP_FORMAT_SPLIT =
    /\{(wig|smartir|flipper|lirc|girr|harmony|globalcache|tasmota|irdb)\}/g;

/** The last Closet list this page received.
 *
 * The panel removes the Closet when another tab is chosen and builds a
 * new one on the way back, so without this every return waited a full
 * hair/wigs/list round trip behind the loading scene. A return now
 * shows this list at once and refreshes quietly; the rows update in
 * place when the fresh list lands. Every successful refresh replaces
 * it. It lives as long as the page: a reload (including signing out
 * and back in, which reloads) starts with none. */
let _heldList: WigsList | null = null;

@customElement("ir-wigs")
export class IrWigs extends LitElement {
    @property({ attribute: false }) public api!: HairApi;
    @property({ attribute: false }) public hass?: any;

    @state() private _loading = true;
    @state() private _error: string | null = null;
    @state() private _wigs: WigInfo[] = [];
    @state() private _invalid: WigInvalid[] = [];
    @state() private _library: CodeBrand[] = [];
    @state() private _libraryVersion: string | null = null;
    @state() private _search = "";
    @state() private _filter: FilterChip = "all";
    @state() private _openBrands: Set<string> = new Set();
    @state() private _dragOver = false;
    @state() private _notice: string | null = null;
    @state() private _noticeKind: "ok" | "warn" = "ok";
    // The drop bar's receipt: persists until the NEXT drop (owner
    // ruling) so "where did it go" stays answered.
    @state() private _receipt: string | null = null;
    @state() private _receiptKind: "ok" | "dup" | "warn" = "ok";
    @state() private _receiptFiles: {
        filename: string;
        name: string;
        brand: string | null;
        duplicate_of: string | null;
        duplicates?: { filename: string; brand: string | null }[];
    }[] = [];
    @state() private _receiptSuffix = "";
    // The drop-bar doorway: an arriving Wig named an ancestor still here.
    @state() private _supersede: {
        block: SupersessionBlock;
        newFilename: string;
    } | null = null;
    // The reverse-direction re-confirm (v0.9.7 Second Fitting, amendment
    // v2 section 3): the arrival names an id a newer LOCAL wig already
    // supersedes. Holds the original text/filename so Import Anyway can
    // resend the identical upload with confirmed set.
    @state() private _reverseSupersede: {
        block: ReverseSupersessionBlock;
        text: string;
        filename: string;
    } | null = null;
    @state() private _bloomId: string | null = null;
    private _pendingScrollId: string | null = null;
    @state() private _busyId: string | null = null;
    // The claims ledger: the row's check opens the record of who
    // attested what. Read only -- attesting happens on the device, at
    // SAVE TO CLOSET (v0.9.5).
    @state() private _ledgerWig: WigInfo | null = null;
    // Smart Perm: the wig whose comb report is open.
    @state() private _combWig: WigInfo | null = null;
    // Adopt Device (v0.8.1): the wig the promote dialog is open for.
    @state() private _adoptWig: WigInfo | null = null;
    // Adopt from a library row: the codebook row instead (no wig file).
    @state() private _adoptCodebook: ClosetRow | null = null;
    // USE fork (signpost 3, Track 3 item 1): staged source while the
    // fork popup is open, and the resolved remote-door target once
    // "Use as a Remote" is picked -- mirrors _adoptWig/_adoptCodebook's
    // shape for the device door.
    @state() private _forkSource: UseForkSource | null = null;
    // USE fork pin-prompt trigger (Track 3 item 5): the opposite-kind
    // link staged between the fork pick and the mint's own completion,
    // and the resolved target once it lands. Only the "wig" door
    // stages a candidate -- a library "codebook" row has no
    // linked_devices to read here, so it stays null rather than
    // guessing (ir-pin-link-match.ts). Null whenever PINNING_UI_ENABLED
    // is false too.
    @state() private _pinLinkCandidate: LinkedEntry | null = null;
    @state() private _pinPromptTarget: {
        remoteId: string;
        remoteName: string;
        deviceId: string;
        deviceName: string;
    } | null = null;
    @state() private _promoteRemoteTarget: {
        wigFilename?: string;
        codebookId?: string;
        suggestedName: string;
        previewCount: number;
        isMatrix: boolean;
    } | null = null;
    @state() private _linkedPopoverId: string | null = null;
    private _linkedPopoverPos = { top: 0, left: 0 };
    @state() private _peekId: string | null = null;
    private _peekPos = { top: 0, left: 0 };
    private _peekNames: string[] = [];
    // Matrix rows peek a SUMMARY, not 300 cell names (Cold Cuts,
    // owner ruling 2026-07-28): vocabularies and the temp range.
    private _peekMatrix: MatrixSummary | null = null;
    // The gated matrix clip (Cold Cuts second half, 2026-07-29): CLIP
    // on a matrix row confirms first -- the open clip mints one
    // Clipper row per state, and 2,689 rows must be a choice, never a
    // surprise. Non-matrix rows keep the instant clip.
    @state() private _clipConfirm: ClosetRow | null = null;

    // Editor dialog state.
    @state() private _editing: WigInfo | null = null;
    @state() private _editName = "";
    @state() private _editBrand = "";
    @state() private _editModel = "";
    @state() private _editKind = "";
    /** The file's own word when the list cannot place it, and whether
     * anybody picked. An untouched dropdown sends no kind at all, so
     * editing the brand on a wig whose kind the list does not know
     * leaves that word exactly where it is (ruled 2026-09-16). */
    @state() private _editKindRaw = "";
    private _editKindTouched = false;
    /** The kind vocabulary, fetched once per session. */
    @state() private _kinds: KindEntry[] = [];
    @state() private _editNotes = "";
    // Identifier fields (v0.8.0): single input each; commas become
    // the format's list form server-side.
    @state() private _editFccId = "";
    @state() private _editUpc = "";
    @state() private _editAsin = "";
    @state() private _editOem = "";
    @state() private _editBusy = false;
    @state() private _editError: string | null = null;
    @state() private _confirmDelete: WigInfo | null = null;

    private _noticeTimer: number | undefined;
    // The loading scene's minimum showing (see _refresh).
    @state() private _sceneHold = false;
    private _sceneShownAt: number | null = null;
    private _sceneHoldTimer: number | undefined;
    // Numbers each refresh; see _refresh.
    private _refreshSeq = 0;

    connectedCallback(): void {
        super.connectedCallback();
        if (_heldList) {
            this._applyList(_heldList);
            this._loading = false;
            void this._refresh(true);
        } else {
            void this._refresh();
        }
        void this._loadKinds();
    }

    /** The kind vocabulary, once per session (the api caches it). The
     * closet needs it for the editor's dropdown and for seeding the
     * adopt dialog's device type; a failure leaves both falling back
     * to what the wig already says. */
    private async _loadKinds(): Promise<void> {
        try {
            this._kinds = (await this.api.wigsKinds()).kinds;
        } catch {
            this._kinds = [];
        }
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        if (this._noticeTimer) window.clearTimeout(this._noticeTimer);
        if (this._sceneHoldTimer) window.clearTimeout(this._sceneHoldTimer);
        this._sceneHoldTimer = undefined;
        this._sceneHold = false;
    }

    private _applyList(list: WigsList): void {
        this._wigs = list.wigs;
        this._invalid = list.invalid;
        this._library = list.library;
        this._libraryVersion = list.library_version;
    }

    /** The loading scene's art has appeared; see _refresh's guard. */
    private _onSceneShown(): void {
        this._sceneShownAt = performance.now();
    }

    /** Reload the closet. ``quiet`` skips the loading state, which
     * matters more than it sounds: render() short-circuits to a
     * spinner while loading, so a normal refresh removes every open
     * dialog from the DOM and rebuilds it from scratch. That is fine
     * for refreshes that follow a dialog closing, and wrong for one
     * that happens WHILE a dialog is open -- rebuilding it would throw
     * away whatever the person has typed into it (owner bench
     * 2026-07-30, when a replace mid-fitting reset the session's
     * emitter and send-times picks). */
    private async _refresh(quiet = false): Promise<void> {
        // Refreshes can overlap (a return's quiet one, then a change's
        // full one); only the newest one's reply counts. See
        // closet-refresh.ts.
        const seq = ++this._refreshSeq;
        if (!quiet) {
            // A scene already on screen (still loading, or in its
            // minimum) keeps the time its art appeared.
            const sceneUp = this._loading || this._sceneHold;
            if (this._sceneHoldTimer) window.clearTimeout(this._sceneHoldTimer);
            this._sceneHoldTimer = undefined;
            this._sceneHold = false;
            if (!sceneUp) this._sceneShownAt = null;
            this._loading = true;
        }
        let list: WigsList | null = null;
        let failure: Error | null = null;
        try {
            list = await this.api.wigsList();
        } catch (err) {
            failure = err as Error;
        }
        const outcome = refreshOutcome({
            seq,
            latest: this._refreshSeq,
            loading: this._loading,
            shownAt: this._sceneShownAt,
            now: performance.now(),
        });
        if (!outcome.apply) return;
        if (list) {
            _heldList = list;
            this._applyList(list);
            this._error = null;
        } else {
            this._error = t("wigs.load_failed", {
                message: failure?.message ?? "",
            });
        }
        // Once the scene's art is up, it stays at least
        // LOADING_SCENE_MIN_SHOW_MS so it never blinks. A load that
        // ended before the art showed is never held back.
        if (outcome.holdMs > 0) {
            this._sceneHold = true;
            this._sceneHoldTimer = window.setTimeout(() => {
                this._sceneHoldTimer = undefined;
                this._sceneHold = false;
            }, outcome.holdMs);
        }
        if (outcome.endLoading) this._loading = false;
    }

    /** Open the comb ledger on a wig named by filename.
     *
     * The upload and adopt receipts carry a filename; the report wants
     * the live WigInfo, so it is looked up in the list _refresh has
     * just reloaded. Silently does nothing if the lookup misses --
     * an unopened report is a far smaller failure than an exception
     * thrown over a successful import. */
    private _combAfterUpload(filename: string | undefined): void {
        if (!filename) return;
        const wig = this._wigs.find((w) => w.filename === filename);
        if (wig) this._combWig = wig;
    }

    private _flash(message: string, kind: "ok" | "warn" = "ok"): void {
        this._noticeKind = kind;
        this._notice = message;
        if (this._noticeTimer) window.clearTimeout(this._noticeTimer);
        this._noticeTimer = window.setTimeout(() => {
            this._notice = null;
        }, 5000);
    }

    // --- Closet assembly ---

    private _brandKeyFor(brand: string | null): string {
        if (!brand || !brand.trim()) return UNBRANDED_KEY;
        return brand.trim().toLowerCase().replace(/\s+/g, "_");
    }

    private _brandRows(): BrandRow[] {
        const byKey = new Map<string, BrandRow>();
        for (const brand of this._library) {
            byKey.set(brand.brand, {
                key: brand.brand,
                label: brand.label,
                unbranded: brand.brand === UNBRANDED_KEY,
                rows: brand.codebooks
                    .filter((c: CodeCodebook) => c.source !== "local")
                    .map((c: CodeCodebook) => ({
                        source: "library" as const,
                        id: c.id,
                        label: c.label,
                        signalCount: c.functions.length,
                        signalNames: c.functions.map((f) => f.name),
                    })),
            });
        }
        for (const wig of this._wigs) {
            const key = this._brandKeyFor(wig.brand);
            let row = byKey.get(key);
            if (!row) {
                row = {
                    key,
                    label:
                        key === UNBRANDED_KEY
                            ? t("wigs.unbranded")
                            : (wig.brand ?? "").trim(),
                    unbranded: key === UNBRANDED_KEY,
                    rows: [],
                };
                byKey.set(key, row);
            }
            row.rows.push({
                source: "local",
                id: `wig:${wig.filename}`,
                label: wig.name,
                signalCount: wig.signal_count,
                signalNames: wig.signals ?? [],
                wig,
            });
        }
        const all = [...byKey.values()].filter((b) => b.rows.length > 0);
        for (const brand of all) {
            brand.rows.sort((a, b) =>
                a.label.toLowerCase().localeCompare(b.label.toLowerCase()),
            );
        }
        // Unbranded pinned at top, then the alphabet.
        all.sort((a, b) => {
            if (a.unbranded !== b.unbranded) return a.unbranded ? -1 : 1;
            return a.label.toLowerCase().localeCompare(b.label.toLowerCase());
        });
        return all;
    }

    private _visibleRows(brand: BrandRow): ClosetRow[] {
        let rows = brand.rows;
        if (this._filter === "library") {
            rows = rows.filter((r) => r.source === "library");
        } else if (this._filter === "yours") {
            rows = rows.filter((r) => r.source === "local");
        } else if (this._filter === "perfect") {
            // ONE CHIP, NOT TWO (fitting: two names, ruled
            // 2026-09-16). "Fitted" and "Not fitted" split the closet
            // into a state and its absence, which said a wig nobody
            // has finished proving is missing something. It is not:
            // that is what most shared wigs are. What is worth
            // filtering for is the earned name, so the chip is keyed
            // on the tick's own state -- the same judgment the green
            // check makes, and no second opinion beside it.
            rows = rows.filter((r) => r.wig?.fitting?.state === "perfect");
        }
        const query = this._search.trim().toLowerCase();
        if (query && !brand.label.toLowerCase().includes(query)) {
            rows = rows.filter((r) => this._rowMatches(r, query));
        }
        return rows;
    }

    /** Search coverage beyond the label (v0.8.1, paying off the
     * v0.8.0 identifiers block): the kind and every identifier value,
     * so typing a UPC straight off the box (or "candles") finds the
     * wig. Library rows have neither and keep the label-only match. */
    private _rowMatches(r: ClosetRow, query: string): boolean {
        if (r.label.toLowerCase().includes(query)) return true;
        const wig = r.wig;
        if (!wig) return false;
        if (wig.kind?.toLowerCase().includes(query)) return true;
        for (const value of Object.values(wig.identifiers ?? {})) {
            const list = Array.isArray(value) ? value : [value];
            if (
                list.some((v) =>
                    String(v).toLowerCase().includes(query),
                )
            ) {
                return true;
            }
        }
        return false;
    }

    private _isOpen(brand: BrandRow, visible: ClosetRow[]): boolean {
        const query = this._search.trim().toLowerCase();
        if (query) {
            // Search auto-expands hits.
            return visible.length > 0;
        }
        return this._openBrands.has(brand.key);
    }

    private _toggleBrand(key: string): void {
        const open = new Set(this._openBrands);
        if (open.has(key)) open.delete(key);
        else open.add(key);
        this._openBrands = open;
    }

    /**
     * The signal peek (owner ask, 2026-07-20): clicking a row's signal
     * count opens a read-only list of the signal names -- the shop
     * window, not the workbench; the Clipper stays the real signal
     * viewer (c6 two-level ruling intact: this is a popover, not a
     * third hierarchy level). Same fixed-position anatomy as the
     * linked-devices popover so the gesture is already familiar.
     */
    private _togglePeek(row: ClosetRow, e: Event): void {
        e.stopPropagation();
        if (this._peekId === row.id) {
            this._peekId = null;
            return;
        }
        const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
        this._peekPos = { top: rect.bottom + 6, left: rect.left };
        this._peekNames = row.signalNames;
        this._peekMatrix = row.wig?.matrix ?? null;
        this._peekId = row.id;
    }

    /** The peek's temperature line, converted to the viewer's install
     * unit when it differs from the file's (unit ruling 2026-07-29:
     * displays convert dynamically, the summary payload stays
     * native). Whole-degree fallback for the conversion: the summary
     * carries no precision, and corpus bounds are whole degrees. */
    private _renderPeekTempRange(): string {
        const m = this._peekMatrix!;
        const viewUnit = installUnit(this.hass);
        return t("wigs.peek.temp", {
            min: displayTemp(m.min_temp, m.unit, viewUnit),
            max: displayTemp(m.max_temp, m.unit, viewUnit),
            unit: viewUnit,
        });
    }

    private _renderPeek() {
        if (!this._peekId) return "";
        if (!this._peekMatrix && this._peekNames.length === 0) return "";
        // Matrix rows: the shop window shows the shape of the lattice
        // (modes / fans / swings / temp range), never a cell list --
        // 300 rows is not a popover (owner ruling 2026-07-28).
        const body = this._peekMatrix
            ? html`<div class="peek-entry">
                      ${t("wigs.peek.modes", {
                          list: this._peekMatrix.modes.join(", "),
                      })}
                  </div>
                  ${this._peekMatrix.fan_modes.length
                      ? html`<div class="peek-entry">
                            ${t("wigs.peek.fans", {
                                list: this._peekMatrix.fan_modes.join(
                                    ", ",
                                ),
                            })}
                        </div>`
                      : ""}
                  ${this._peekMatrix.swing_modes.length
                      ? html`<div class="peek-entry">
                            ${t("wigs.peek.swings", {
                                list: this._peekMatrix.swing_modes.join(
                                    ", ",
                                ),
                            })}
                        </div>`
                      : ""}
                  <div class="peek-entry">
                      ${this._renderPeekTempRange()}
                  </div>`
            : this._peekNames.map(
                  (name) => html`<div class="peek-entry">${name}</div>`,
              );
        return html`<div
                class="linked-scrim"
                @click=${() => (this._peekId = null)}
            ></div>
            <div
                class="peek-popover"
                style="top: ${this._peekPos.top}px; left: ${this._peekPos
                    .left}px;"
            >
                ${body}
            </div>`;
    }

    // --- Try on ---

    private async _tryOn(
        row: ClosetRow,
        includeMatrix = false,
    ): Promise<void> {
        this._busyId = row.id;
        try {
            const result = await this.api.importCodeRemote(
                row.id,
                undefined,
                includeMatrix,
            );
            if (includeMatrix) {
                // The matrix clip's receipt (2026-07-28): the confirm
                // promised "up to N", so the receipt reports what was
                // actually created and, when byte-identical cells
                // collapsed under the one-code-per-remote rule, says
                // where the shortfall went. Non-matrix clips keep the
                // plain tried-on flash below.
                const duplicates = result.duplicates ?? 0;
                this._flash(
                    duplicates > 0
                        ? t("wigs.clip_matrix_done_duplicates", {
                              imported: String(result.imported),
                              duplicates: String(duplicates),
                          })
                        : t("wigs.clip_matrix_done", {
                              imported: String(result.imported),
                          }),
                );
            } else {
                this._flash(
                    t("wigs.tried_on", {
                        name: result.device.label ?? row.label,
                    }),
                );
            }
            this.dispatchEvent(
                new CustomEvent("wig-tried-on", {
                    detail: result.device,
                    bubbles: true,
                    composed: true,
                }),
            );
        } catch (err) {
            this._flash(
                t("wigs.try_on_failed", { message: (err as Error).message }),
                "warn",
            );
        } finally {
            this._busyId = null;
        }
    }

    /** What the open clip will mint at most: every cell, Off, On when
     * the matrix has one, and the wig's flat extras (its plain
     * signals). */
    private _clipCount(row: ClosetRow): number {
        const matrix = row.wig?.matrix;
        if (!matrix) return row.signalCount;
        // An upper bound, not an exact count: byte-identical duplicate
        // cells collapse on the Clipper (one-code-per-remote rule), so
        // the true number is unknowable upfront. The confirm text says
        // "up to" for the same reason.
        return matrix.cells + 1 + (matrix.has_on ? 1 : 0) + row.signalCount;
    }

    /** CLIP click: matrix rows confirm the row count first; signal
     * wigs keep today's instant clip. */
    private _onClipClick(row: ClosetRow): void {
        if (row.wig?.matrix) {
            this._clipConfirm = row;
            return;
        }
        void this._tryOn(row);
    }

    private _renderClipConfirm() {
        const row = this._clipConfirm;
        if (!row) return "";
        const count = this._clipCount(row);
        const message =
            t("wigs.clip_matrix_confirm", { count: String(count) }) +
            (count > 500 ? ` ${t("wigs.clip_matrix_slow")}` : "");
        return html`<ir-confirm-dialog
            title=${row.label}
            message=${message}
            confirmLabel=${t("wigs.clip_it")}
            @confirmed=${() => {
                const target = this._clipConfirm!;
                this._clipConfirm = null;
                void this._tryOn(target, true);
            }}
            @closed=${() => (this._clipConfirm = null)}
        ></ir-confirm-dialog>`;
    }

    private _renderSupersede() {
        const s = this._supersede;
        if (!s) return "";
        return html`<ir-supersede-dialog
            .block=${s.block}
            .newFilename=${s.newFilename}
            @replace=${this._onSupersedeReplace}
            @keep-both=${this._onSupersedeKeepBoth}
            @cancel-import=${this._onSupersedeCancelImport}
            @closed=${() => (this._supersede = null)}
        ></ir-supersede-dialog>`;
    }

    /** The reverse-direction re-confirm (v0.9.7 Second Fitting,
     * amendment v2 section 3): the arrival names an id a newer LOCAL
     * wig already lists as superseded. Same dialog anatomy as the
     * clip-matrix confirm above -- a plain two-action ir-confirm-dialog,
     * not the elaborate replace/keep-both/cancel doorway, because
     * there is only ever one decision here. */
    private _renderReverseSupersede() {
        const r = this._reverseSupersede;
        if (!r) return "";
        return html`<ir-confirm-dialog
            title=${t("supersede.reverse_title")}
            message=${t("supersede.reverse_message", {
                name: r.block.name,
                count: String(r.block.signal_count),
            })}
            confirmLabel=${t("supersede.reverse_import_anyway")}
            @confirmed=${() => {
                const target = this._reverseSupersede!;
                this._reverseSupersede = null;
                void this._uploadText(target.text, target.filename, true);
            }}
            @closed=${() => (this._reverseSupersede = null)}
        ></ir-confirm-dialog>`;
    }

    private async _onSupersedeReplace(e: CustomEvent): Promise<void> {
        const { newFilename, oldFilename, relink, topupDeviceIds } = e.detail;
        const oldName = this._supersede?.block.old_name ?? oldFilename;
        try {
            await this.api.wigsSupersede(
                newFilename, oldFilename, relink, topupDeviceIds,
            );
            // Name what happened onto the existing receipt line.
            this._receiptSuffix = [
                this._receiptSuffix,
                t("supersede.receipt_replaced", { name: oldName }),
            ].filter(Boolean).join(" · ");
            this._supersede = null;
            await this._refresh();
        } catch (err) {
            this._receiptKind = "warn";
            this._receiptFiles = [];
            this._receipt = (err as Error).message;
            this._supersede = null;
        }
    }

    private _onSupersedeKeepBoth(): void {
        this._receiptSuffix = [
            this._receiptSuffix,
            t("supersede.receipt_kept"),
        ].filter(Boolean).join(" · ");
        this._supersede = null;
    }

    /** CANCEL, drop-bar doorway only (owner ruling: "Cancel means undo
     * this import"): the arrival just written is deleted outright, not
     * merely dismissed -- Keep Both is the dismiss-and-leave-it action;
     * this one undoes the import. */
    private async _onSupersedeCancelImport(): Promise<void> {
        const s = this._supersede;
        if (!s) return;
        try {
            await this.api.wigsDelete(s.newFilename);
            this._receiptSuffix = [
                this._receiptSuffix,
                t("supersede.receipt_cancelled"),
            ].filter(Boolean).join(" · ");
        } catch (err) {
            this._receiptKind = "warn";
            this._receipt = (err as Error).message;
        } finally {
            this._supersede = null;
            await this._refresh();
        }
    }

    // --- Upload (drop bar + browse) ---

    private async _uploadText(
        text: string, filename = "", confirmed = false,
    ): Promise<void> {
        try {
            const result = await this.api.wigsUpload(text, filename, confirmed);
            // Reverse-direction check first: dialog before filing, so
            // nothing here has written anything yet -- Cancel is just
            // dropping this state, not undoing a file already on disk
            // (that is the forward doorway's CANCEL, further below).
            if (result.reverse_supersession) {
                this._reverseSupersede = {
                    block: result.reverse_supersession,
                    text,
                    filename,
                };
                return;
            }
            if (!result.success) {
                this._receiptKind = "warn";
                this._receiptFiles = [];
                this._receipt = t("wigs.upload_failed", {
                    reason: (result.errors ?? []).join("; "),
                });
                return;
            }
            const files = result.files ?? [];
            const anyDup = files.some((f) => f.duplicate_of);
            this._receiptFiles = files;
            const suffixes: string[] = [];
            if ((result.skipped ?? []).length > 0) {
                suffixes.push(t("wigs.upload_partial", {
                    count: String(result.skipped!.length),
                }));
            }
            // Old whole-file fittings are set aside on import -- they
            // cannot become per-row claims (hard rule 6), and a drop
            // nobody is told about reads as silent data loss. The
            // count comes from the same entries the receipt renders.
            const dropped = files.reduce(
                (n, f) => n + (f.dropped_fittings ?? 0), 0,
            );
            if (dropped > 0) {
                suffixes.push(tp("wigs.upload_dropped_fittings", dropped));
            }
            this._receiptSuffix = suffixes.join(" \u00b7 ");
            this._receiptKind = anyDup ? "dup" : "ok";
            this._receipt = "files";

            // Still no auto-jump: the receipt's name/brand links are
            // the invitation, and the user pulls rather than being
            // shoved down the list. Just make sure a Library filter
            // cannot hide the arrival if they DO click.
            if (this._filter === "library") this._filter = "all";
            await this._refresh();
            // The comb IS shown unasked, which is the one exception
            // (owner ruling 2026-08-02) and a different thing from
            // jumping: an arriving wig's codes have never been checked
            // against each other on this install, and the moment to
            // learn that 48 of them disagree is now, not after a
            // fitting. Only when exactly one wig landed -- a foreign
            // format can convert to five at once, and five stacked
            // dialogs is not a report.
            // A superseding Wig opens the replace dialog instead of the
            // auto-comb: two stacked dialogs is not a report, and the
            // replace decision comes first. The comb stays a click away.
            if (result.supersession && result.filename) {
                this._supersede = {
                    block: result.supersession,
                    newFilename: result.filename,
                };
            } else {
                const fresh = files.filter((f) => !f.duplicate_of);
                if (fresh.length === 1) {
                    this._combAfterUpload(fresh[0].filename);
                }
            }
        } catch (err) {
            this._receiptKind = "warn";
            this._receiptFiles = [];
            this._receipt = t("wigs.upload_failed", {
                reason: (err as Error).message,
            });
        }
    }

    /**
     * Receipt line with the wig name and brand as links (owner ask):
     * the localized template is formatted with sentinel characters and
     * split, so the links land wherever the language puts the
     * placeholders.
     */
    private _renderReceiptLine() {
        if (this._receiptFiles.length === 0) {
            return html`${this._receipt}`;
        }
        const parts = this._receiptFiles.map((f) => {
            const brandLabel = f.brand?.trim() || t("wigs.unbranded");
            const dups = f.duplicates ?? [];
            const template = t(
                f.duplicate_of
                    ? "wigs.receipt.duplicate"
                    : "wigs.receipt.hung",
                { name: "\u0001", brand: "\u0002", brands: "\u0003" },
            );
            // The {brands} sentinel becomes one clickable link per
            // closet location already holding this device (owner ask,
            // 2026-07-20) -- each jumps to THAT duplicate's row.
            const brandsList = dups.map(
                (dup, i) => html`${i > 0 ? ", " : ""}<button
                        class="receipt-link"
                        @click=${() =>
                            this._jumpToWig({
                                filename: dup.filename,
                                brand: dup.brand,
                            })}
                    >${dup.brand?.trim() || t("wigs.unbranded")}</button>`,
            );
            const segments = template.split(/([\u0001\u0002\u0003])/);
            return html`${segments.map((seg) =>
                seg === "\u0001"
                    ? html`<button
                          class="receipt-link"
                          @click=${() => this._jumpToWig(f)}
                      >${f.name}</button>`
                    : seg === "\u0002"
                      ? html`<button
                            class="receipt-link"
                            @click=${() => this._jumpToBrand(f)}
                        >${brandLabel}</button>`
                      : seg === "\u0003"
                        ? html`${brandsList}`
                        : html`${seg}`,
            )}`;
        });
        return html`${parts.map(
            (part, i) => html`${i > 0 ? html` \u00b7 ` : ""}${part}`,
        )}${this._receiptSuffix
            ? html` \u00b7 ${this._receiptSuffix}`
            : ""}`;
    }

    /**
     * Drop-bar title with each accepted format linked to its home
     * (owner ask, 2026-07-29). Splitting on the placeholder tokens
     * keeps the alternation text/token, so the links land wherever
     * the language puts them. stopPropagation keeps a link click from
     * reaching the drop-bar's handlers.
     */
    private _renderDropTitle() {
        const segments = t("wigs.drop.title").split(DROP_FORMAT_SPLIT);
        return html`${segments.map((seg, i) => {
            const link = i % 2 === 1 ? DROP_FORMAT_LINKS[seg] : undefined;
            if (link && !link.url) return html`${link.label}`;
            return link
                ? html`<a
                      class="fmt-link"
                      href=${link.url}
                      target="_blank"
                      rel="noopener"
                      @click=${(e: Event) => e.stopPropagation()}
                      >${link.label}</a
                  >`
                : html`${seg}`;
        })}`;
    }

    private _jumpToWig(f: { filename: string; brand: string | null }): void {
        const open = new Set(this._openBrands);
        open.add(this._brandKeyFor(f.brand));
        this._openBrands = open;
        const id = `wig:${f.filename}`;
        this._pendingScrollId = id;
        this._bloomId = id;
        window.setTimeout(() => {
            this._bloomId = null;
        }, 2600);
    }

    private _jumpToBrand(f: { brand: string | null }): void {
        const key = this._brandKeyFor(f.brand);
        const open = new Set(this._openBrands);
        open.add(key);
        this._openBrands = open;
        this._pendingScrollId = `brand:${key}`;
    }

    updated(): void {
        if (!this._pendingScrollId) return;
        const row = this.shadowRoot?.querySelector(
            `[data-row-id="${CSS.escape(this._pendingScrollId)}"], ` +
                `[data-brand-id="${CSS.escape(this._pendingScrollId)}"]`,
        );
        if (row) {
            row.scrollIntoView({ behavior: "smooth", block: "center" });
            this._pendingScrollId = null;
        }
    }

    /** One file per drop (owner ruling 2026-08-02).
     *
     * The loop that used to be here hung every dropped file but wrote
     * the receipt fresh each time, so a five-file drop reported the
     * fifth and the other four landed with no trace. Refusing the
     * whole drop is the honest version: nothing arrives that the
     * fitter cannot see arrive. */
    private async _onDrop(e: DragEvent): Promise<void> {
        e.preventDefault();
        this._dragOver = false;
        const files = Array.from(e.dataTransfer?.files ?? []);
        if (files.length === 0) return;
        if (!this._acceptsOne(files.length)) return;
        await this._uploadText(await files[0].text(), files[0].name);
    }

    /** The shared picker (file-pick.ts): one file, the same accepted
     * types as the ghost tile's folder button. It never offers more
     * than one, so the drop's one-file refusal has nothing to refuse
     * here. */
    private async _browse(): Promise<void> {
        const file = await pickOneFile();
        if (!file) return;
        await this._uploadText(await file.text(), file.name);
    }

    /** Guard for a drop, which can carry several files (Browse offers
     * one): true when exactly one file came in, false after posting
     * the refusal receipt. */
    private _acceptsOne(count: number): boolean {
        if (count <= 1) return true;
        this._receiptKind = "warn";
        this._receiptFiles = [];
        this._receiptSuffix = "";
        this._receipt = t("wigs.upload_one_at_a_time", {
            count: String(count),
        });
        return false;
    }

    // --- Editor dialog ---

    private _openEditor(wig: WigInfo): void {
        this._editing = wig;
        this._editName = wig.name;
        this._editBrand = wig.brand ?? "";
        this._editModel = wig.model ?? "";
        this._editNotes = wig.notes ?? "";
        const ident = (key: string): string => {
            const value = wig.identifiers?.[key];
            if (!value) return "";
            return Array.isArray(value) ? value.join(", ") : value;
        };
        this._editFccId = ident("fcc_id");
        this._editUpc = ident("upc");
        this._editAsin = ident("asin");
        this._editOem = ident("oem");
        // Server-derived: which option the dropdown selects, and the
        // file's own word when the list could not place it. The editor
        // used not to prefill kind at all, so every save through this
        // popover quietly cleared it.
        this._editKind = wig.kind_key ?? "";
        this._editKindRaw = wig.kind_raw ?? "";
        this._editKindTouched = false;
        this._editError = null;
    }

    /** Seed the promote dialog's type from the wig's kind (ruled
     * 2026-07-28): the deferred type-inference, nearly free now that
     * kind exists. A kind the list cannot place falls back to empty,
     * which is the dialog's own default.
     *
     * The table this used to carry is gone (one list, one dropdown,
     * ruled 2026-09-16): every entry's device type comes from
     * KIND_LIST over hair/wigs/kinds, which is how "screen" ended up
     * in here and in wig_export and in neither suggestion list. Takes
     * the row's ``kind_key`` -- the server has already run the alias
     * map, so "blinds" arrives as windowcovering and seeds SCREEN. */
    private _typeFromKind(kind: string | null | undefined): string {
        if (!kind) return "";
        const entry = this._kinds.find((k) => k.key === kind);
        return entry?.device_type ?? "";
    }

    /**
     * ADOPT DEVICE click, count-dot convention (v0.6.6 Assign/Trigger
     * precedent, owner ask 2026-07-27): zero linked devices opens the
     * adopt dialog directly; one or more opens the linked-devices
     * popover, which carries its own "+ new device" accent entry for
     * adopting again.
     */
    private _onAdoptClick(row: ClosetRow, e: Event): void {
        if (!row.wig) {
            // Library row (v0.8.1): no wig file, no linked scan --
            // straight to the fork on the codebook road.
            this._openUseFork({ kind: "codebook", row });
            return;
        }
        if (!row.wig.linked_devices?.length) {
            this._openUseFork({ kind: "wig", wig: row.wig });
            return;
        }
        this._toggleLinkedPopover(row.id, e);
    }

    /** USE fork (signpost 3, Track 3 item 1): one popup, two device/
     *  remote doors, four surfaces -- this is the Closet entry point. */
    private _openUseFork(source: UseForkSource): void {
        this._forkSource = source;
    }

    private _forkSourceName(): string {
        const f = this._forkSource;
        if (!f) return "";
        return f.kind === "wig" ? f.wig.name : f.row.label;
    }

    private _forkSourceLine(): string {
        const f = this._forkSource;
        if (!f) return "";
        if (f.kind === "wig") {
            return t("usefork.source_wig", {
                count: String(f.wig.signal_count),
            });
        }
        return t("usefork.source_library", {
            count: String(f.row.signalCount),
        });
    }

    private _onForkUseDevice(): void {
        const f = this._forkSource;
        this._forkSource = null;
        if (!f) return;
        if (f.kind === "wig") {
            this._adoptWig = f.wig;
            this._pinLinkCandidate = singleOppositeLink(
                f.wig.linked_devices,
                "remote",
            );
        } else {
            this._adoptCodebook = f.row;
        }
    }

    private _onForkUseRemote(): void {
        const f = this._forkSource;
        this._forkSource = null;
        if (!f) return;
        if (f.kind === "wig") {
            this._promoteRemoteTarget = {
                wigFilename: f.wig.filename,
                suggestedName: f.wig.name,
                previewCount: f.wig.signal_count,
                isMatrix: !!f.wig.matrix,
            };
            this._pinLinkCandidate = singleOppositeLink(
                f.wig.linked_devices,
                "device",
            );
        } else {
            this._promoteRemoteTarget = {
                codebookId: f.row.id,
                suggestedName: f.row.label,
                previewCount: f.row.signalCount,
                isMatrix: false,
            };
        }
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
        await this._refresh();
    }

    private _toggleLinkedPopover(rowId: string, e: Event): void {
        e.stopPropagation();
        if (this._linkedPopoverId === rowId) {
            this._linkedPopoverId = null;
            return;
        }
        const rect = (
            e.currentTarget as HTMLElement
        ).getBoundingClientRect();
        // Right-aligned under the Adopt button (the anchor now lives on
        // the row's right edge), mirroring the Assign popover's math.
        this._linkedPopoverPos = {
            top: rect.bottom + 6,
            left: Math.max(8, rect.right - 220),
        };
        this._linkedPopoverId = rowId;
    }

    private _renderLinkedWigPopover() {
        if (!this._linkedPopoverId) return "";
        const wig = this._wigs.find(
            (w) => `wig:${w.filename}` === this._linkedPopoverId,
        );
        const linked = wig?.linked_devices ?? [];
        if (!wig || linked.length === 0) return "";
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
                    ${tp("wigs.linked", linked.length)}
                </div>
                <button
                    class="popover-item accent"
                    @click=${(e: Event) => {
                        e.stopPropagation();
                        this._linkedPopoverId = null;
                        this._openUseFork({ kind: "wig", wig });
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
                            this.dispatchEvent(
                                new CustomEvent("navigate-device", {
                                    detail:
                                        entry.kind === "device"
                                            ? entry.device_id
                                            : entry.remote_id,
                                    bubbles: true,
                                    composed: true,
                                }),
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

    private _originSentence(origin: string | null): string {
        if (!origin) return t("wigs.origin.unknown");
        if (origin.startsWith("converted")) {
            const parts = origin.split(":");
            return t("wigs.origin.converted", {
                format: parts[1] ?? "another format",
            });
        }
        if (origin.startsWith("plucked")) return t("wigs.origin.plucked");
        const known: Record<string, string> = {
            captured: t("wigs.origin.captured"),
            clipped: t("wigs.origin.clipped"),
            device: t("wigs.origin.device"),
            library: t("wigs.origin.library"),
        };
        return known[origin] ?? t("wigs.origin.unknown");
    }

    private async _saveEdit(): Promise<void> {
        if (!this._editing) return;
        this._editBusy = true;
        this._editError = null;
        try {
            const result = await this.api.wigsUpdate(this._editing.filename, {
                name: this._editName.trim() || this._editing.name,
                brand: this._editBrand.trim(),
                model: this._editModel.trim(),
                // Only when somebody picked (ruled 2026-09-16): an
                // untouched dropdown leaves the file's own word alone,
                // which is what keeps a brand fix from rewriting a kind
                // the list cannot place -- or from rewriting an alias
                // to its key behind the person's back.
                ...(this._editKindTouched ? { kind: this._editKind } : {}),
                notes: this._editNotes.trim(),
                fcc_id: this._editFccId.trim(),
                upc: this._editUpc.trim(),
                asin: this._editAsin.trim(),
                oem: this._editOem.trim(),
            });
            if (!result.success) {
                // The one refusal the panel can word itself: the
                // server names the value in English, and the panel
                // knows which value it sent (ruled 2026-09-16).
                this._editError =
                    result.error_code === "invalid_kind"
                        ? t("wigs.error.invalid_kind", {
                              value: this._editKind,
                          })
                        : (result.errors ?? []).join("; ");
                return;
            }
            this._editing = null;
            await this._refresh();
        } catch (err) {
            this._editError = (err as Error).message;
        } finally {
            this._editBusy = false;
        }
    }

    private async _downloadText(
        filename: string, text: string, type = "application/json",
    ): Promise<void> {
        try {
            const blob = new Blob([text], { type });
            const url = URL.createObjectURL(blob);
            const anchor = document.createElement("a");
            anchor.href = url;
            anchor.download = filename;
            anchor.click();
            URL.revokeObjectURL(url);
        } catch {
            // The iframe is hostile to downloads on some hosts; the
            // clipboard fallback keeps the file reachable.
            await navigator.clipboard.writeText(text);
            this._flash(t("wigs.editor.copied"));
        }
    }

    private async _download(wig: WigInfo | null): Promise<void> {
        if (!wig) return;
        try {
            // The tier now rides in the name the server composes from the
            // wig's own fields (<brand>-<kind>-<model>[-<tier>]), so the
            // filename and the row's check glyph can never disagree and
            // the client no longer composes a name at all. Hyphenated,
            // never dotted -- the dot was what failed the shop's upload.
            const { download_filename, text } = await this.api.wigsGet(
                wig.filename,
            );
            await this._downloadText(download_filename, text);
            // A wig with radio rows (hair-wig/5) also gives each one as a
            // Flipper .sub, the format radio codes travel in outside HAIR.
            for (const sub of wigSubFiles(text, download_filename)) {
                await this._downloadText(sub.filename, sub.text, "text/plain");
            }
        } catch (err) {
            this._flash((err as Error).message);
        }
    }

    /** Download for a library row (v0.8.1): the codebook rendered as
     * wig text through the snapshot primitive, nothing saved. */
    private async _downloadLibrary(row: ClosetRow): Promise<void> {
        try {
            const { filename, text } = await this.api.wigRender(row.id);
            await this._downloadText(filename, text);
        } catch (err) {
            this._flash((err as Error).message, "warn");
        }
    }

    private async _confirmDeleteWig(): Promise<void> {
        const wig = this._confirmDelete;
        this._confirmDelete = null;
        if (!wig) return;
        try {
            await this.api.wigsDelete(wig.filename);
            this._editing = null;
            await this._refresh();
        } catch (err) {
            this._flash((err as Error).message, "warn");
        }
    }

    // --- Render ---

    private _counts(): {
        all: number;
        library: number;
        yours: number;
        perfect: number;
    } {
        const library = this._library.reduce(
            (n, b) =>
                n +
                b.codebooks.filter((c: CodeCodebook) => c.source !== "local")
                    .length,
            0,
        );
        const yours = this._wigs.length;
        // Matches the "perfect" filter above: the tick's own state,
        // which is one person's claims covering every row. A wig with
        // a fitting that covers part of itself is still just a wig
        // here, and the ledger is where that fitting reads.
        const perfect = this._wigs.filter(
            (w) => w.fitting?.state === "perfect",
        ).length;
        return {
            all: library + yours,
            library,
            yours,
            perfect,
        };
    }

    render() {
        if (this._loading || this._sceneHold) {
            return html`<ir-loading-scene
                .label=${t("common.loading_plain")}
                @scene-shown=${this._onSceneShown}
            ></ir-loading-scene>`;
        }
        const counts = this._counts();
        const brands = this._brandRows();
        return html`
            <div class="toolbar">
                <div class="toolbar-title-group">
                    <span class="toolbar-title">
                        <ha-svg-icon .path=${ICON_WIG}></ha-svg-icon>
                        ${t("wigs.title")}
                        <span class="toolbar-count"
                            >(${tp("wigs.count", counts.all)})</span
                        ><span class="toolbar-tagline"
                            ><span class="toolbar-dash">- </span>${t("panel.tagline.wigs")}</span
                        >
                    </span>
                </div>
            </div>
            <div
                class="drop-bar ${this._dragOver ? "over" : ""} ${this
                    ._receipt
                    ? `receipt-${this._receiptKind}`
                    : ""}"
                @dragover=${(e: DragEvent) => {
                    e.preventDefault();
                    this._dragOver = true;
                }}
                @dragleave=${() => (this._dragOver = false)}
                @drop=${this._onDrop}
            >
                <span class="drop-icon"
                    >${this._receipt
                        ? this._receiptKind === "warn"
                            ? html`&#9888;`
                            : html`&#10003;`
                        : html`&#8853;`}</span
                >
                <div>
                    ${this._receipt
                        ? html`<div class="t1">
                                  ${this._renderReceiptLine()}
                              </div>
                              <div class="t2">${this._renderDropTitle()}</div>`
                        : html`<div class="t1">${this._renderDropTitle()}</div>
                              <div class="t2">${t("wigs.drop.hint")}</div>`}
                </div>
                <button class="browse" @click=${this._browse}>
                    ${t("wigs.drop.browse")}
                </button>
            </div>

            ${this._error
                ? html`<ha-alert alert-type="error">${this._error}</ha-alert>`
                : ""}
            ${this._notice
                ? html`<div class="notice ${this._noticeKind}">
                      ${this._notice}
                  </div>`
                : ""}

            <div class="toolbar">
                <input
                    class="chip-search search"
                    type="text"
                    .value=${this._search}
                    placeholder=${t("wigs.search")}
                    @input=${(e: Event) =>
                        (this._search = (e.target as HTMLInputElement).value)}
                />
                <button
                    class="chip filter fchip ${this._filter === "all" ? "on" : ""}"
                    @click=${() => (this._filter = "all")}
                >
                    ${t("wigs.chip.all", { count: String(counts.all) })}
                </button>
                <button
                    class="chip filter fchip ${this._filter === "library" ? "on" : ""}"
                    @click=${() => (this._filter = "library")}
                >
                    <span class="dot lib"></span>
                    ${t("wigs.chip.library", { count: String(counts.library) })}
                </button>
                <button
                    class="chip filter fchip ${this._filter === "yours" ? "on" : ""}"
                    @click=${() => (this._filter = "yours")}
                >
                    <span class="dot mine"></span>
                    ${t("wigs.chip.yours", { count: String(counts.yours) })}
                </button>
                <button
                    class="chip filter fchip ${this._filter === "perfect" ? "on" : ""}"
                    @click=${() => (this._filter = "perfect")}
                >
                    <span class="chip-tick">&check;</span>
                    ${t("wigs.chip.perfect", {
                        count: String(counts.perfect),
                    })}
                </button>
                ${this._libraryVersion
                    ? html`<span class="lib-ver"
                          >${t("wigs.library_version", {
                              version: this._libraryVersion,
                          })}</span
                      >`
                    : ""}
            </div>

            ${counts.all === 0
                ? html`<div class="empty">${t("wigs.empty")}</div>`
                : html`<div class="brands">
                      ${brands.map((brand) => this._renderBrand(brand))}
                  </div>`}
            ${this._invalid.map(
                (bad) => html`<div class="invalid-row">
                    &#9888;&nbsp;${t("wigs.invalid_file", {
                        filename: bad.filename,
                        reason: `${bad.errors[0] ?? ""}.`,
                    })}
                </div>`,
            )}
            ${this._renderPeek()}
            ${this._renderClipConfirm()}
            ${this._renderSupersede()}
            ${this._renderReverseSupersede()}
            ${this._renderEditor()}
            ${this._adoptWig
                ? html`<ir-promote-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .suggestedName=${this._adoptWig.name}
                      .suggestedType=${this._typeFromKind(
                          this._adoptWig.kind_key,
                      )}
                      .isMatrix=${!!this._adoptWig.matrix}
                      .wigFilename=${this._adoptWig.filename}
                      @device-created=${this._onWigAdopted}
                      @closed=${() => (this._adoptWig = null)}
                  ></ir-promote-dialog>`
                : ""}
            ${this._adoptCodebook
                ? html`<ir-promote-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .suggestedName=${this._adoptCodebook.label}
                      .codebookId=${this._adoptCodebook.id}
                      @device-created=${this._onWigAdopted}
                      @closed=${() => (this._adoptCodebook = null)}
                  ></ir-promote-dialog>`
                : ""}
            ${this._forkSource
                ? html`<ir-use-fork-popup
                      .sourceName=${this._forkSourceName()}
                      .sourceLine=${this._forkSourceLine()}
                      @use-device=${this._onForkUseDevice}
                      @use-remote=${this._onForkUseRemote}
                      @closed=${() => (this._forkSource = null)}
                  ></ir-use-fork-popup>`
                : ""}
            ${this._promoteRemoteTarget
                ? html`<ir-promote-remote-dialog
                      .api=${this.api}
                      .hass=${this.hass}
                      .suggestedName=${this._promoteRemoteTarget
                          .suggestedName}
                      .wigFilename=${this._promoteRemoteTarget.wigFilename ??
                      ""}
                      .codebookId=${this._promoteRemoteTarget.codebookId ??
                      ""}
                      .previewCount=${this._promoteRemoteTarget.previewCount}
                      .isMatrix=${this._promoteRemoteTarget.isMatrix}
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
            ${this._renderLinkedWigPopover()}
            ${this._combWig
                ? html`<ir-comb-report
                      .api=${this.api}
                      .wig=${this._combWig}
                      @combed=${() => void this._refresh(true)}
                      @closed=${() => (this._combWig = null)}
                      @adopt-wig=${(e: CustomEvent) => {
                          // The report's handoff offers USE when the
                          // wig is on no device yet. It hands the wig
                          // straight to the fork the closet row's own
                          // USE would have opened, so there is one
                          // use path and not two.
                          this._combWig = null;
                          this._openUseFork({
                              kind: "wig",
                              wig: e.detail as WigInfo,
                          });
                      }}
                  ></ir-comb-report>`
                : ""}
            ${this._ledgerWig
                ? html`<ir-claims-ledger
                      .api=${this.api}
                      .wig=${this._ledgerWig}
                      @closed=${() => (this._ledgerWig = null)}
                  ></ir-claims-ledger>`
                : ""}
        `;
    }

    private async _onWigAdopted(e: CustomEvent<IRDevice>): Promise<void> {
        const name =
            this._adoptWig?.name ?? this._adoptCodebook?.label ?? "";
        // Held before the fields are cleared: the comb runs on the wig
        // that was adopted, and only when a wig is what was adopted.
        // The codebook path has no file to comb -- adopting from the
        // library builds a device from catalog entries.
        const adopted = this._adoptWig?.filename;
        const link = this._pinLinkCandidate;
        this._pinLinkCandidate = null;
        this._adoptWig = null;
        this._adoptCodebook = null;
        this._flash(t("wigs.adopted", { name }), "ok");
        if (PINNING_UI_ENABLED && link?.kind === "remote" && e.detail) {
            this._pinPromptTarget = {
                remoteId: link.remote_id,
                remoteName: link.remote_name,
                deviceId: e.detail.id,
                deviceName: e.detail.name,
            };
        }
        await this._refresh();
        // Same reasoning as the upload: a wig becoming a live device is
        // the last moment before its codes start being pressed in
        // anger (owner ruling 2026-08-02).
        this._combAfterUpload(adopted);
    }

    private _renderBrand(brand: BrandRow) {
        const visible = this._visibleRows(brand);
        if (visible.length === 0 && this._search.trim()) return "";
        if (visible.length === 0 && this._filter !== "all") return "";
        const open = this._isOpen(brand, visible);
        const libCount = brand.rows.filter(
            (r) => r.source === "library",
        ).length;
        const mineCount = brand.rows.filter(
            (r) => r.source === "local",
        ).length;
        return html`
            <div
                class="brand ${open ? "open" : ""} ${brand.unbranded
                    ? "unbranded"
                    : ""}"
                data-brand-id="brand:${brand.key}"
            >
                <div
                    class="brand-head"
                    @click=${() => this._toggleBrand(brand.key)}
                >
                    <span class="brand-name">${brand.label}</span>
                    <span class="dots">
                        ${libCount > 0
                            ? html`<span class="count-chip lib"
                                  >${tp("wigs.count", libCount)}</span
                              >`
                            : ""}
                        ${mineCount > 0
                            ? html`<span class="count-chip mine"
                                  >${tp("wigs.count", mineCount)}</span
                              >`
                            : ""}
                    </span>
                    <ha-svg-icon
                        class="chev"
                        .path=${open ? ICON_COLLAPSE : ICON_EXPAND}
                    ></ha-svg-icon>
                </div>
                ${open
                    ? html`<div class="wigs-list">
                          ${visible.map((row) => this._renderRow(row))}
                      </div>`
                    : ""}
            </div>
        `;
    }

    /** The comb glyph's state class. Neutral grey with no glow covers BOTH
     * "nobody has combed this" and "combed, nothing found" (owner ruling
     * CG3); the tooltip is what separates them. Red outranks yellow by
     * taxonomy rather than count -- one duplicated neighbour is worse than
     * thirty-four malformed frames, because the device answers that one. */
    /**
     * The check's tooltip: the derived detail the glyph cannot carry.
     *
     * Perfect or nothing (owner ruling 2026-08-07): the tick's caller
     * only ever renders this for a truthy ``state``, which is
     * "perfect" or nothing at all now -- so this is reached exactly
     * once, for the one state left to describe. An incomplete bundle
     * still exists and still counts (``fitters``/``covered`` stay in
     * the payload -- display of history is not judgment), but it has
     * no tick to hang a tooltip on any more; the ledger is where it
     * reads now.
     */
    private _fitTitle(fitting: FittingSummary): string {
        const who = (fitting.perfect_by ?? []).filter(Boolean);
        return who.length
            ? t("wigs.fit_tick.perfect_by", { who: who.join(", ") })
            : t("wigs.fit_tick.perfect");
    }

    private _combState(wig: WigInfo): string {
        const comb = wig.comb;
        if (!comb) return "";
        if (comb.suspects > 0) return comb.dangerous ? "bad" : "warn";
        // Clean, but only across what the comb could actually judge.
        // A receipt that checked six of seven codes is not the same
        // claim as a receipt that checked all seven, and the shop's
        // fourth ask was precisely that the two must not look alike
        // (fitting integrity R1). Colourless on purpose: this is not a
        // verdict about the wig, so it gets neither green nor amber.
        //
        // R2 widens it, answering R1's own open call. A structurally
        // spotless wig that no field map claims passed every check HAIR
        // owns and had not one byte of its payload read: the structural
        // tier's "checked" is a full count of a narrower question. That
        // wig gets its own state rather than sharing the partial halo,
        // because "we looked at some of it" and "we could not read any
        // of it" are different sentences and the second one is the one
        // the shop's case two was.
        if (this._unread(comb)) return "unread";
        return this._partlyChecked(comb) ? "partial" : "";
    }

    /** Combed, but the field tier verified nothing: no map claims the
     * protocol, or one does and every field declined. "0 of N cells
     * verified" -- which is not a clean bill and must not look like
     * one. Null coverage or a release-one receipt is not this: an old
     * receipt cannot be asked a question that did not exist. */
    private _unread(comb: CombSummary): boolean {
        const protocol = comb.coverage?.protocol;
        if (!protocol) return false;
        if (!protocol.id) return true;
        const fields = Object.values(comb.coverage?.fields || {});
        return fields.every((slot) => slot.checked === 0);
    }

    private _partlyChecked(comb: CombSummary): boolean {
        const coverage = comb.coverage;
        if (!coverage) return false;
        return coverage.checked < coverage.codes;
    }

    private _combTitle(wig: WigInfo): string {
        const comb = wig.comb;
        if (!comb) return t("comb.action");
        if (comb.suspects === 0) {
            if (this._unread(comb))
                return comb.coverage?.protocol?.id
                    ? t("comb.tip_unverified", {
                          protocol: comb.coverage.protocol.id,
                          codes: String(comb.coverage?.codes ?? 0),
                      })
                    : t("comb.tip_unmapped", {
                          codes: String(comb.coverage?.codes ?? 0),
                      });
            return this._partlyChecked(comb)
                ? t("comb.tip_partial", {
                      checked: String(comb.coverage?.checked ?? 0),
                      codes: String(comb.coverage?.codes ?? 0),
                  })
                : t("comb.tip_clean", { date: comb.date ?? "" });
        }
        return tp("comb.tip_suspects", comb.suspects);
    }

    private _renderRow(row: ClosetRow) {
        return html`
            <div
                class="wig-row ${this._bloomId === row.id ? "bloom" : ""}"
                data-row-id=${row.id}
            >
                <span class="wdot ${row.source === "local" ? "mine" : "lib"}"
                ></span>
                <span class="wig-name">${row.label}</span>
                ${row.wig?.model?.trim()
                    ? html`<span class="wig-model"
                          >&ndash; ${row.wig.model.trim()}</span
                      >`
                    : ""}
                <button
                    class="wig-count"
                    @click=${(e: Event) => this._togglePeek(row, e)}
                >
                    ${row.wig?.matrix
                        ? tp("wigs.states", row.wig.matrix.cells)
                        : tp("wigs.signals", row.signalCount)}
                </button>
                ${row.wig
                    ? html`<button
                          class="copy-glyph"
                          title=${this._combTitle(row.wig)}
                          @click=${() => (this._combWig = row.wig!)}
                      >
                          <svg
                              class="comb-glyph ${this._combState(row.wig)}"
                              viewBox="0 0 512 512"
                              width="15"
                              height="15"
                              aria-hidden="true"
                          >
                              <path d=${COMB_PATH}></path>
                          </svg>
                      </button>`
                    : ""}
                ${row.wig?.fitting?.state
                    ? html`<button
                          class="fit-tick ${row.wig.fitting.state} ${row
                              .wig.fitting.user_state === "perfect"
                              ? "yours"
                              : ""} ${row.wig.matrix ? "matrix" : ""}"
                          title=${this._fitTitle(row.wig.fitting)}
                          @click=${() => (this._ledgerWig = row.wig!)}
                      >
                          &check;
                      </button>`
                    : ""}
                <span class="row-actions">
                    <button
                        class="action-btn adopt-btn"
                        title=${row.wig?.linked_devices?.length
                            ? tp(
                                  "wigs.linked",
                                  row.wig.linked_devices.length,
                              )
                            : t("usefork.open_title")}
                        @click=${(e: Event) =>
                            this._onAdoptClick(row, e)}
                    >
                        ${t("common.use")}<ir-count-dot
                            color="green"
                            .count=${row.wig?.linked_devices
                                ?.length ?? 0}
                        ></ir-count-dot>
                    </button>
                    <button
                        class="action-btn clip-btn"
                        ?disabled=${this._busyId === row.id}
                        @click=${() => this._onClipClick(row)}
                    >
                        ${t("wigs.clip_it")}
                    </button>
                    <span class="edit-trash-group">
                        <span class="icon-slot">
                            ${row.wig
                                ? renderEditBtn(
                                      () => this._openEditor(row.wig!),
                                      t("wigs.edit"),
                                  )
                                : ""}
                        </span>
                        <span class="icon-slot">
                            ${renderDownloadBtn(
                                () =>
                                    row.wig
                                        ? void this._download(row.wig)
                                        : void this._downloadLibrary(row),
                                t("wigs.editor.download"),
                            )}
                        </span>
                        <span class="icon-slot">
                            ${row.wig
                                ? html`<button
                                      class="trash-btn"
                                      title=${t("wigs.delete_title")}
                                      aria-label=${t("wigs.delete_title")}
                                      @click=${() =>
                                          (this._confirmDelete = row.wig!)}
                                  >
                                      <ha-svg-icon
                                          .path=${ICON_TRASH}
                                          .viewBox=${TRASH_VIEWBOX}
                                      ></ha-svg-icon>
                                  </button>`
                                : ""}
                        </span>
                    </span>
                </span>
            </div>
        `;
    }

    private _renderEditor() {
        // One dialog at a time (the stacked-dialog z-order bug, owner
        // bench find 2026-07-20): while a delete confirmation is up --
        // opened from the editor OR straight from a row's delete glyph
        // -- it replaces the editor; Cancel restores whatever was open.
        if (this._confirmDelete) {
            return html`
                <ha-dialog
                    open
                    heading=${t("common.are_you_sure")}
                    scrimClickAction=""
                    @closed=${() => (this._confirmDelete = null)}
                >
                    <div class="confirm-msg">
                        ${t("wigs.delete_confirm", {
                            filename: this._confirmDelete.filename,
                        })}
                    </div>
                    <div class="dialog-actions wig-actions">
                        <span class="spacer"></span>
                        <button
                            class="action-btn cancel-btn"
                            @click=${() => (this._confirmDelete = null)}
                        >
                            ${t("common.cancel")}
                        </button>
                        <button
                            class="action-btn delete-btn"
                            @click=${this._confirmDeleteWig}
                        >
                            ${t("common.delete")}
                        </button>
                    </div>
                </ha-dialog>
            `;
        }
        const wig = this._editing;
        if (!wig) return "";
        return html`
            <ha-dialog
                open
                heading=${wig.name}
                scrimClickAction=""
                @closed=${() => (this._editing = null)}
            >
                ${this._editError
                    ? html`<ha-alert alert-type="error"
                          >${this._editError}</ha-alert
                      >`
                    : ""}
                <div class="origin-line">
                    ${this._originSentence(wig.origin)}
                </div>
                <div class="field">
                    <label>${t("common.name")}</label>
                    <input
                        type="text"
                        .value=${this._editName}
                        @input=${(e: Event) =>
                            (this._editName = (
                                e.target as HTMLInputElement
                            ).value)}
                    />
                </div>
                <div class="field">
                    <label>${t("wigs.editor.brand")}</label>
                    <input
                        type="text"
                        .value=${this._editBrand}
                        @input=${(e: Event) =>
                            (this._editBrand = (
                                e.target as HTMLInputElement
                            ).value)}
                    />
                </div>
                <div class="field">
                    <label>${t("wigs.editor.model")}</label>
                    <input
                        type="text"
                        .value=${this._editModel}
                        @input=${(e: Event) =>
                            (this._editModel = (
                                e.target as HTMLInputElement
                            ).value)}
                    />
                </div>
                ${renderKindField(
                    {
                        kind: this._editKind,
                        kindRaw: this._editKindRaw,
                        kinds: this._kinds,
                    },
                    {
                        setKind: (v) => {
                            this._editKind = v;
                            this._editKindTouched = true;
                        },
                    },
                )}
                <div class="ident-grid">
                    <div class="field">
                        <label>${t("wigs.editor.fcc_id")}</label>
                        <input
                            type="text"
                            .value=${this._editFccId}
                            @input=${(e: Event) =>
                                (this._editFccId = (
                                    e.target as HTMLInputElement
                                ).value)}
                        />
                    </div>
                    <div class="field">
                        <label>${t("wigs.editor.upc")}</label>
                        <input
                            type="text"
                            .value=${this._editUpc}
                            @input=${(e: Event) =>
                                (this._editUpc = (
                                    e.target as HTMLInputElement
                                ).value)}
                        />
                    </div>
                    <div class="field">
                        <label>${t("wigs.editor.asin")}</label>
                        <input
                            type="text"
                            .value=${this._editAsin}
                            @input=${(e: Event) =>
                                (this._editAsin = (
                                    e.target as HTMLInputElement
                                ).value)}
                        />
                    </div>
                    <div class="field">
                        <label>${t("wigs.editor.oem")}</label>
                        <input
                            type="text"
                            .value=${this._editOem}
                            @input=${(e: Event) =>
                                (this._editOem = (
                                    e.target as HTMLInputElement
                                ).value)}
                        />
                    </div>
                </div>
                <div class="ident-hint">${t("wigs.editor.ids_hint")}</div>
                <div class="field">
                    <label>${t("wigs.editor.notes")}</label>
                    <textarea
                        rows="2"
                        placeholder=${t("wigs.editor.notes_placeholder")}
                        .value=${this._editNotes}
                        @input=${(e: Event) =>
                            (this._editNotes = (
                                e.target as HTMLTextAreaElement
                            ).value)}
                    ></textarea>
                </div>
                <div class="dialog-actions wig-actions">
                    <button
                        class="action-btn delete-btn"
                        @click=${() => (this._confirmDelete = wig)}
                    >
                        ${t("common.delete")}
                    </button>
                    <button
                        class="action-btn"
                        @click=${() => void this._download(this._editing)}
                    >
                        ${t("wigs.editor.download")}
                    </button>
                    <span class="spacer"></span>
                    <button
                        class="action-btn cancel-btn"
                        @click=${() => (this._editing = null)}
                    >
                        ${t("common.cancel")}
                    </button>
                    <button
                        class="action-btn save-btn"
                        ?disabled=${this._editBusy}
                        @click=${this._saveEdit}
                    >
                        ${this._editBusy
                            ? t("common.saving")
                            : t("common.save")}
                    </button>
                </div>
            </ha-dialog>
        `;
    }

    static styles = [dialogStyles, headerChipStyles, actionChipStyles, popoverStyles, trashButtonStyles, editButtonStyles, downloadButtonStyles, css`
        /* Oxblood leather, the closet's accent (owner ruling 2026-07-20). */
        :host {
            --wigs-accent: #8e3b3b;
            --wigs-accent-soft: rgba(142, 59, 59, 0.14);
            --wigs-accent-border: rgba(142, 59, 59, 0.45);
            --wigs-lib: #78909c;
            display: block;
        }
        .empty {
            padding: 40px 16px;
            text-align: center;
            color: var(--secondary-text-color);
        }
        .notice {
            margin-bottom: 12px;
            padding: 8px 14px;
            border-radius: 8px;
            color: var(--primary-text-color);
            font-size: 13px;
        }
        /* Success wears green (positive outcome, owner ruling); only a
           failure gets the warning tint. */
        .notice.ok {
            background: rgba(46, 125, 50, 0.12);
            border: 1px solid rgba(46, 125, 50, 0.45);
        }
        .notice.warn {
            background: rgba(230, 81, 0, 0.1);
            border: 1px solid rgba(230, 81, 0, 0.45);
        }
        .drop-bar {
            /* Idle: quiet gray furniture with the closet's oxblood as
               a dashed accent stroke only (owner ruling: a full red
               field reads as danger, not invitation). */
            border: 2px dashed var(--wigs-accent-border);
            border-radius: 10px;
            background: rgba(120, 144, 156, 0.08);
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 11px 16px;
            color: var(--secondary-text-color);
            margin-bottom: 14px;
        }
        .drop-bar.over {
            background: rgba(142, 59, 59, 0.28);
        }
        /* The bar IS the receipt after a drop (owner ruling): green for
           hung, yellow for a duplicate, warning tint for a failure;
           persists until the next drop replaces it. */
        .drop-bar.receipt-ok {
            background: rgba(46, 125, 50, 0.07);
            border-color: rgba(46, 125, 50, 0.55);
            color: #66bb6a;
            transition: background 0.4s ease, border-color 0.4s ease;
        }
        .drop-bar.receipt-dup {
            background: rgba(245, 166, 35, 0.12);
            border-color: rgba(245, 166, 35, 0.55);
            color: #f5a623;
            transition: background 0.4s ease, border-color 0.4s ease;
        }
        .drop-bar.receipt-warn {
            background: rgba(230, 81, 0, 0.1);
            border-color: rgba(230, 81, 0, 0.55);
            color: #e65100;
            transition: background 0.4s ease, border-color 0.4s ease;
        }
        .receipt-link {
            background: none;
            border: none;
            padding: 0;
            font: inherit;
            color: inherit;
            font-weight: 600;
            text-decoration: underline;
            text-underline-offset: 2px;
            cursor: pointer;
        }
        .drop-bar.receipt-ok .browse,
        .drop-bar.receipt-dup .browse,
        .drop-bar.receipt-warn .browse {
            border-color: currentColor;
            color: inherit;
        }
        .drop-icon {
            font-size: 19px;
        }
        .drop-bar .t1 {
            font-size: 13px;
            font-weight: 500;
        }
        .drop-bar .t2 {
            font-size: 11.5px;
            opacity: 0.75;
        }
        /* Format links in the drop-bar title: same dim ink as the
           surrounding sentence, underline only on hover -- reference,
           not call to action. */
        .drop-bar .fmt-link {
            color: inherit;
            text-decoration: none;
        }
        .drop-bar .fmt-link:hover {
            text-decoration: underline;
            text-underline-offset: 2px;
        }
        .drop-bar .browse {
            margin-left: auto;
            font-size: 12px;
            font-weight: 500;
            border: 1px solid var(--divider-color);
            color: var(--secondary-text-color);
            background: var(--card-background-color, #fff);
            border-radius: 6px;
            padding: 5px 12px;
            cursor: pointer;
        }
        .drop-bar .browse:hover {
            border-color: var(--wigs-accent);
            color: var(--wigs-accent);
        }
        .toolbar {
            display: flex;
            gap: 8px;
            align-items: center;
            margin-bottom: 14px;
            flex-wrap: wrap;
        }
        /* The filter row is the header's .chip and .chip-search
           (headerChipStyles, ir-header-chip-styles.ts): one size, one
           "on" state and one dot with the device pages' chips, the
           Mirror's filters and the Sniffer's Listen row (chip size
           pass, 2026-10-17). What stays here is the closet's own: the
           oxblood tone, and the library and yours dots keeping their
           own colours on or off, so a chip still says which shelf it
           picks. Behaviour is untouched. */
        .search {
            --tone: var(--wigs-accent);
            flex: 1 1 220px;
        }
        .fchip {
            --tone: var(--wigs-accent);
        }
        .fchip .dot.lib {
            background: var(--wigs-lib);
        }
        .fchip .dot.mine {
            background: var(--wigs-accent);
        }
        .lib-ver {
            font-size: 11.5px;
            color: var(--secondary-text-color);
            margin-left: auto;
        }
        .brands {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        .brand {
            border: 1px solid var(--divider-color);
            border-radius: 10px;
            background: var(--card-background-color);
            overflow: hidden;
        }
        .brand.open {
            border-color: var(--wigs-accent-border);
        }
        .brand.unbranded {
            border-style: dashed;
        }
        .brand.unbranded .brand-name {
            color: var(--secondary-text-color);
        }
        .brand-head {
            display: flex;
            align-items: center;
            gap: 10px;
            padding: 0 16px;
            height: 54px;
            cursor: pointer;
        }
        .brand.open .brand-head {
            background: var(--wigs-accent-soft);
        }
        .brand-name {
            font-size: 14.5px;
            font-weight: 500;
            color: var(--primary-text-color);
        }
        .dots {
            margin-left: auto;
            display: flex;
            align-items: center;
            gap: 6px;
        }
        /* Count chips (owner re-ruling 2026-07-20, supersedes the c6
           14px dots): same anatomy as the linked-devices chip, worded
           counts, slate = library / oxblood = yours. */
        .count-chip {
            font-size: 0.7rem;
            font-weight: 500;
            font-family: inherit;
            padding: 2px 8px;
            border-radius: 4px;
            text-transform: uppercase;
            letter-spacing: 0.03em;
            white-space: nowrap;
            flex-shrink: 0;
            /* One width for every chip, sized for "99 devices", so the
               column of chips reads as a column (owner ruling). */
            min-width: 92px;
            box-sizing: border-box;
            text-align: center;
        }
        .count-chip.lib {
            background: rgba(120, 144, 156, 0.15);
            color: var(--wigs-lib);
            border: 1px solid rgba(120, 144, 156, 0.3);
        }
        .count-chip.mine {
            background: rgba(142, 59, 59, 0.15);
            color: #b06a6a;
            border: 1px solid rgba(142, 59, 59, 0.35);
        }
        .chev {
            color: var(--secondary-text-color);
            --mdc-icon-size: 20px;
            margin-left: 4px;
        }
        .brand.open .chev {
            color: var(--wigs-accent);
        }
        .wigs-list {
            border-top: 1px solid var(--divider-color);
        }
        .wig-row {
            display: flex;
            align-items: center;
            gap: 10px;
            padding: 0 16px 0 30px;
            height: 46px;
            border-bottom: 1px solid var(--divider-color);
            font-size: 13.5px;
        }
        .wig-row:last-child {
            border-bottom: none;
        }
        /* Landing bloom: the freshly-hung wig glows briefly so the eye
           finds where the drop went (same cue language as the Mirror's
           live-send bloom). */
        .wig-row.bloom {
            animation: wig-bloom 2.4s ease-out;
        }
        @keyframes wig-bloom {
            0% {
                background: rgba(46, 125, 50, 0.35);
            }
            100% {
                background: transparent;
            }
        }
        .wdot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            flex: none;
        }
        .wdot.lib {
            background: var(--wigs-lib);
        }
        .wdot.mine {
            background: var(--wigs-accent);
        }
        /* Signpost 3, fourth revision (2026-08-16): matches
           ir-device-list.ts's Devices/Remotes toolbar exactly (owner
           ruling) -- icon + uppercase title + count + inline
           dash-tagline, all one line. */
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
            color: var(--wigs-accent);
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
        .wig-name {
            font-weight: 500;
            color: var(--primary-text-color);
        }
        /* Model rides inline after the name in secondary gray (owner
           ask, 2026-07-20): keeps the 46px row and reads as a detail,
           not a second name. */
        .wig-model {
            color: var(--secondary-text-color);
            font-size: 12.5px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .wig-count {
            font-size: 12px;
            color: var(--secondary-text-color);
            background: none;
            border: none;
            padding: 0;
            font-family: inherit;
            cursor: pointer;
            text-decoration: underline dotted transparent;
        }
        .wig-count:hover {
            color: var(--primary-text-color);
            text-decoration-color: var(--secondary-text-color);
        }
        .linked-scrim {
            position: fixed;
            inset: 0;
            z-index: 39;
        }
        .peek-popover {
            position: fixed;
            z-index: 40;
            min-width: 180px;
            max-height: 260px;
            overflow-y: auto;
            background: var(--card-background-color);
            border: 1px solid var(--divider-color);
            border-radius: 8px;
            box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25);
            padding: 6px 4px;
        }
        .peek-entry {
            padding: 5px 12px;
            font-size: 12.5px;
            color: var(--primary-text-color);
        }
        .row-actions {
            margin-left: auto;
            display: flex;
            align-items: center;
            /* 4px, the signal-row tolerance (owner ruling 2026-07-28:
               one button rhythm everywhere -- the Clipper/Sniffer
               signal rows set it, everything else matches). Delete
               sits at the same gap, exactly like the signal rows. */
            gap: 4px;
        }
        /* .glyph-slot (comb's old fixed-width reservation) is gone as
           of the comb-relocation pass below -- the width-30px wrapper
           existed only because .row-actions{margin-left:auto} anchors
           its contents to the row's right edge, and anything missing
           there drags everything after it sideways (a library row
           with no DELETE once sat 64px right of a local one, DELETE's
           width plus the 4px gap -- owner bench 2026-08-02). Comb no
           longer lives inside .row-actions (owner ruling 2026-08-12:
           "move that comb glyph over to after the signals listing
           next to the name"), so it isn't subject to that anchoring
           and doesn't need the reservation -- same reasoning that
           already let .wig-model and .fit-tick sit unwrapped earlier
           in the row: nothing after comb in the row's normal left-to-
           right flow needs to hold a fixed position the way things
           inside the right-anchored group do.

           DELETE's own reservation is still very much alive, just
           renamed and generalized: see .icon-slot below. */
        /* Edit + download + trash sit as one unit, hover boxes butted
           with zero gap -- same pairing ir-command-row.ts's device-
           detail rows use (edit-and-actions bench passes, 2026-08-11),
           now with download inserted between them (owner ruling
           2026-08-11: "place it between the edit and delete buttons").
           Each of the three gets its own fixed 24px .icon-slot rather
           than one flex-end-packed row, because download is NOT
           conditional on row.wig the way edit and trash are -- a plain
           packed row would slide download flush against the far right
           edge on library rows (where it's the only thing rendering)
           instead of holding the middle position it has on local rows,
           the same column-drift bug the old .glyph-slot existed to
           prevent. Three 24px slots (72px total) keep download's
           x-position fixed regardless of which of its neighbors are
           present, same "reserved regardless of content" rule
           .glyph-slot used to apply to comb, applied per-icon instead
           of per-group. */
        /* align-items: flex-end, not center (owner ruling 2026-08-12:
           "I'm trying to get their lower lines to line up ... the
           Download button looks one pixel above the bottom of the
           trash can and the Edit button"). Edit and trash's own boxes
           are exactly 24px tall, so they fill the slot and this is a
           no-op for them either way. Download's box is a shade under
           24px (its icon is deliberately smaller than edit/trash's,
           several bench passes running) -- centered, that shortfall
           split into an equal gap top and bottom, so download's
           bottom edge sat visibly above its neighbors'. Bottom-
           anchoring removes the gap where it's visible and leaves it
           at the top instead, where the row's own line spacing
           already hides it. */
        .edit-trash-group {
            display: flex;
            align-items: flex-end;
            gap: 0;
            flex: none;
        }
        .edit-trash-group .icon-slot {
            width: 24px;
            display: flex;
            justify-content: center;
            align-items: flex-end;
            flex: none;
        }
        /* Comb moved out of .row-actions and into the row's ordinary
           flow (owner ruling 2026-08-12), sitting between .wig-count
           and .fit-tick -- see the comment above .icon-slot for why
           it no longer needs a fixed-width reservation the way it did
           inside the right-anchored group. No sizing/position rules
           here beyond the row's own gap; .comb-glyph below still
           carries the warn/bad glow states, untouched by the move. */
        .copy-glyph {
            font-size: 14px;
            color: var(--secondary-text-color);
            background: none;
            border: none;
            cursor: pointer;
        }
        .copy-glyph:hover {
            color: var(--wigs-accent);
        }
        /* Row-button palette (owner re-ruling 2026-07-28, consistency
           pass): ADOPT green, CLIP gold/copper, DELETE last. Border
           alpha stays quieter than the text across the family (owner
           bench note 2026-07-27). FIT was the blue one between ADOPT
           and CLIP; it went in v0.9.5 (ruled 2026-08-03), because
           proving a wig now means adopting it and pressing the buttons
           on the device. ADOPT is the path. */

        /* The row's check (owner ruling 2026-07-26, re-ruled
           2026-08-07 to perfect or nothing): green = somebody proved
           the whole wig, nothing = anything less, including a signed
           attestation that carries exclusions -- the ledger is where
           that reads now, not the tick. The check itself opens the
           ledger. */
        .fit-tick {
            font-size: 13px;
            font-weight: 700;
            flex: none;
            cursor: pointer;
            background: none;
            border: none;
            padding: 0 2px;
            line-height: 1;
        }
        .fit-tick:hover {
            filter: brightness(1.25);
        }
        .fit-tick.perfect {
            color: #66bb6a;
        }
        /* YOUR perfect fit glows, statically -- the one state you
           earned yourself (owner ruling 2026-07-27). Someone else's
           perfect fit is the same green, flat; partials stay flat
           amber. */
        .fit-tick.perfect.yours {
            text-shadow:
                0 0 6px rgba(102, 187, 106, 0.9),
                0 0 12px rgba(102, 187, 106, 0.45);
        }
        /* Matrix wigs' stateful signature (owner design 2026-07-28:
           green check, blue glow, "like a cold glow"): the check keeps
           its fitted color, the GLOW goes cold blue -- faint for any
           fitting, brighter when YOUR fitting is perfect. Signal wigs
           keep the green glow above untouched. */
        .fit-tick.matrix {
            text-shadow: 0 0 6px rgba(79, 195, 247, 0.55);
        }
        .fit-tick.matrix.perfect.yours {
            text-shadow:
                0 0 6px rgba(79, 195, 247, 0.95),
                0 0 12px rgba(79, 195, 247, 0.5);
        }
        .chip-tick {
            font-size: 11px;
            font-weight: 700;
            color: #66bb6a;
        }
        /* ADOPT DEVICE (v0.8.1): the closet-native make-it-live action,
           first in the row and green (owner re-ruling 2026-07-28 --
           the oxblood chip retired with the color-consistency pass;
           green matches the Assign family and its own linked dot). */
        .action-btn.adopt-btn {
            color: #4caf50;
            border-color: rgba(76, 175, 80, 0.3);
            position: relative; /* anchor for the green linked-count dot */
            text-transform: uppercase; /* USE cutover -- see locale patch note */
        }
        .action-btn.adopt-btn:hover:not(:disabled) {
            background: rgba(76, 175, 80, 0.08);
        }
        /* Linked-devices popover (v0.8.1 dot conversion, owner ask
           2026-07-27): the shared action-popover anatomy replaces the
           left-side chip -- count now rides the ADOPT button's dot. */
        .linked-chevron {
            --mdc-icon-size: 14px;
            color: var(--secondary-text-color);
            flex: none;
        }
        /* CLIP is the shared action-chip anatomy (same radius, padding,
           and uppercase as every other button) in the Clipper's copper,
           because it does the same kind of thing as Add Remote. Delete
           is the stock shared delete chip, untouched. Matrix rows got
           CLIP back in the second half (owner ruling 2026-07-29),
           gated behind a row-count confirm -- the open clip mints one
           Clipper row per state. */
        .action-btn.clip-btn {
            color: #b87333;
            border-color: rgba(184, 115, 51, 0.35);
        }
        .action-btn.clip-btn:hover:not(:disabled) {
            background: rgba(184, 115, 51, 0.08);
        }
        .try-btn:disabled {
            opacity: 0.5;
        }
        .invalid-row {
            margin-top: 14px;
            display: flex;
            gap: 10px;
            align-items: center;
            background: rgba(230, 81, 0, 0.08);
            border: 1px solid rgba(230, 81, 0, 0.4);
            border-radius: 8px;
            padding: 9px 14px;
            font-size: 12.5px;
            color: var(--warning-color, #e65100);
        }
        /* Editor dialog */
        .ident-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            column-gap: 10px;
        }
        .ident-hint {
            font-size: 11px;
            color: var(--secondary-text-color);
            margin: -5px 0 11px;
            line-height: 1.4;
        }
        /* Inside a .field the hint sits directly under its input (no
           12px field margin to eat), so the -5px pull-up above would
           overlap the input box (owner bench find 2026-07-28). */
        .field .ident-hint {
            margin: 4px 0 0;
        }
        .origin-line {
            display: flex;
            gap: 8px;
            align-items: flex-start;
            background: rgba(255, 160, 0, 0.1);
            border: 1px solid rgba(255, 160, 0, 0.4);
            border-radius: 8px;
            padding: 9px 12px;
            font-size: 12.5px;
            line-height: 1.45;
            margin-bottom: 12px;
            color: var(--primary-text-color);
        }
        .field {
            margin-bottom: 11px;
        }
        .field label {
            display: block;
            font-size: 11px;
            color: var(--secondary-text-color);
            letter-spacing: 0.4px;
            margin-bottom: 3px;
            text-transform: uppercase;
        }
        .field input,
        .field textarea {
            width: 100%;
            box-sizing: border-box;
            border: 1px solid var(--divider-color);
            border-radius: 6px;
            padding: 7px 10px;
            font-size: 13px;
            font-family: inherit;
            background: var(--card-background-color);
            color: var(--primary-text-color);
        }
        .field input:focus,
        .field textarea:focus {
            outline: none;
            border-color: var(--wigs-accent);
        }
        .editor-actions {
            display: flex;
            align-items: center;
            gap: 16px;
            padding-top: 10px;
            border-top: 1px solid var(--divider-color);
        }
        .wig-actions {
            display: flex;
            gap: 8px;
            align-items: center;
        }
        .wig-actions .save-btn {
            background: var(--wigs-accent);
            border-color: var(--wigs-accent);
            color: #fff;
        }
        .wig-actions .delete-btn {
            color: var(--error-color, #c62828);
            border-color: var(--error-color, #c62828);
        }
        /* The comb glyph (Smart Perm, ruled CG3 at glow level C): ALWAYS
           the neutral glyph grey, like edit and download, and 15px against
           their 16. Only the glow moves, so a closet of clean wigs stays
           calm and colour appears only when something is actually wrong. */
        .comb-glyph {
            fill: currentColor;
        }
        .comb-glyph.warn {
            filter: drop-shadow(0 0 2px rgba(255, 193, 7, 0.55))
                drop-shadow(0 0 4px rgba(255, 193, 7, 0.32));
        }
        .comb-glyph.bad {
            filter: drop-shadow(0 0 2px rgba(255, 82, 82, 0.55))
                drop-shadow(0 0 5px rgba(255, 82, 82, 0.4));
        }
        /* Combed, nothing found, but not everything was looked at. A
           neutral halo in the glyph's own grey: visible enough to ask a
           question, colourless enough not to answer one. */
        .comb-glyph.partial {
            filter: drop-shadow(0 0 2px rgba(150, 160, 170, 0.75))
                drop-shadow(0 0 4px rgba(150, 160, 170, 0.45));
        }
        /* Nothing was read. Not a glow but a HOLLOW comb: the fill
           drops out and only the outline remains, so the difference
           from clean survives a glance, a greyscale screen and a
           colour-blind reader. Still colourless, still not a verdict --
           the shape says "this is an outline of a check", which is
           exactly what a wig no map claims received. */
        .comb-glyph.unread {
            fill: none;
            stroke: currentColor;
            stroke-width: 14;
            opacity: 0.75;
        }
        .spacer {
            flex: 1;
        }
        .confirm-msg {
            padding: 4px 0 10px;
            font-size: 13.5px;
            line-height: 1.5;
        }
    `, toolbarStyles];
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-wigs": IrWigs;
    }
}
