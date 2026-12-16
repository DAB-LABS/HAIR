/**
 * Shared TypeScript type definitions for the HAIR admin panel.
 *
 * Mirrors the Python dataclasses in custom_components/hair/models.py.
 * Field names use snake_case to match the WebSocket payloads emitted
 * by websocket_api.py.
 */

export type { RfFamily, RfFamilyField } from "./rf-family-label.js";
import type { RfFamily } from "./rf-family-label.js";

export type DeviceTypeId =
    | "media_player"
    | "ac"
    | "fan"
    | "light"
    | "switch"
    | "screen"
    | "other";

export type CommandCategoryId =
    | "power"
    | "volume"
    | "channel"
    | "navigation"
    | "mode"
    | "temperature"
    | "fan_speed"
    | "brightness"
    | "color_temp"
    | "cover"
    | "media_control"
    | "custom";

/** One step of a grouped command, as the server resolves it. */
export interface GroupStepView {
    device_id: string;
    command_id: string;
    delay_ms: number;
    device_name: string;
    command_name: string;
    /** Its command (or device) was deleted: it shows its last names. */
    missing: boolean;
    medium?: Medium;
    protocol?: string | null;
    rf_frequency_hz?: number | null;
}

export interface GroupView {
    steps: GroupStepView[];
    devices: string[];
    missing: number;
    run_ms: number;
}

/** What one Test of a grouped command did. */
export interface GroupRunResult {
    total: number;
    sent: number;
    busy: boolean;
    failures: {
        index: number;
        device_name: string;
        command_name: string;
        reason: "missing" | "group" | "failed";
        detail: string;
    }[];
}

/** The step picker's list (``hair/command/group/candidates``). */
export interface GroupCandidateDevice {
    id: string;
    name: string;
    here: boolean;
    blaster: boolean;
    /** A climate matrix device: its cells are not commands. */
    matrix: boolean;
    /** The media its commands use, infrared first (the Devices page's). */
    media: Medium[];
    commands: {
        id: string;
        name: string;
        reason: "group" | "rolling" | "lattice" | "no_blaster" | null;
        medium: Medium;
        protocol?: string | null;
        rf_frequency_hz?: number | null;
    }[];
}

export interface GroupUser {
    device_id: string;
    device_name: string;
    command_id: string;
    command_name: string;
}

export interface ActionOption {
    key: string;
    label: string;
}

export type CommandSourceId = "captured" | "database" | "imported" | "matrix";

/** The kinds of receiving hardware the Devices tab and setup count
 *  (``hair/receivers/hardware``). */
export type ReceiverHardwareTypeId = "esphome" | "native";

/** A repair's record, as tangles.py's build_provenance writes it
 * under the command's/cell's `hair_repair` extra key (PROVENANCE_KEY).
 * IRCommand.to_dict() carries every unknown key through unchanged
 * (models.py's _with_extra), so this already rides the ordinary
 * command-list payload -- nothing on the backend had to change for
 * the frontend to type and read it. */
export interface TangleRepairRecord {
    origin: string;
    source: "capture" | "donor" | "paste" | "synthesized";
    applied: string;
    tested: boolean;
    tier: string;
    /** How many times this row was really sent before it was accepted,
     * recorded verbatim. ``tier`` reads ``air-tested`` only where that
     * evidence exists. Absent on records written before the receipt
     * ruling (2026-08-28). */
    sends_fired?: number | null;
    prior: { pronto: string; digest: string };
    finding: { key: string; classes: string[] };
    map?: { id: string; version: number | string } | null;
    run?: string | null;
    tested_cells?: string[] | null;
    detail?: Record<string, unknown> | null;
    reading_disagreed?: {
        user_attested: boolean;
        reads_as: Record<string, unknown>;
        claims: Record<string, unknown>;
        mismatches: unknown[];
    } | null;
}

export interface IRCommand {
    id: string;
    name: string;
    category: CommandCategoryId;
    source: CommandSourceId;
    protocol: string | null;
    code: string | null;
    raw_timings?: number[] | null;
    /** Radio commands only (RF send round): the medium, the carrier
     *  and where it came from, and the gap. */
    medium?: Medium;
    rf_frequency_hz?: number | null;
    rf_frequency_source?: string | null;
    rf_frame_gap_us?: number | null;
    rf_frame_gap_source?: string | null;
    /** How many agreeing frames the press it came from carried. */
    rf_repeats_observed?: number | null;
    /** Radio rows only (decoder round 2): the family the server read from
     *  the frame, or null when no shown family fits (rf-family-label.ts).
     *  Infrared rows carry no key. */
    rf_family?: RfFamily | null;
    /** Radio rows only: the diamonds, S and L over the frame's body, by
     *  the fingerprint's own rule. Derived at read time, never stored. */
    sl_pattern?: string | null;
    frequency: number;
    repeat_count: number;
    // Whole-frame send count (v0.4.x): transmit the built signal this many
    // times (1 = once). Drives the orange row indicator and the editor field.
    send_count: number;
    // Start-to-start spacing between those sends, in milliseconds
    // (GH #151). Null or absent is an OLD row: it keeps today's send
    // path exactly, and only a save through the editor gives it a
    // value. Delivery, not identity -- outside every digest.
    send_spacing_ms?: number | null;
    // The planned block, in microseconds, the spacing was set against
    // (review M1). Absent on an older row.
    send_spacing_block_us?: number | null;
    // Decoded protocol identity (v0.4.0). Present when the command was
    // decoded as a known protocol; gates the canonical-TX toggle and labels
    // its button (e.g. NEC).
    decoded_protocol?: string | null;
    decoded_fingerprint?: string | null;
    // Protocol state beyond the identity (v0.6.0): RC-5/Marantz toggle,
    // Sharp extension. Server-managed; surfaced for display only.
    decoded_extras?: Record<string, number> | null;
    /** A grouped command (grouped-signals.md): its steps, resolved by
     *  the server. Present only on a grouped command, whose protocol is
     *  "GROUP"; `isGroup` (group-steps.ts) is the one test. */
    group?: GroupView;
    // Byte-level identity (v0.3.4 tiebreaker; identity since v0.5.8).
    // Was missing from this interface -- the device-detail trigger dialog
    // reads it -- which surfaced as a TS2339 build warning.
    byte_hash?: string | null;
    /** The server's frame-coverage verdict (GH #134). False means the
     *  decode does not describe the whole signal, so the row transmits
     *  its stored bytes; absent means not judged, and is trusted. */
    decode_covers?: boolean | null;
    /** The copyable form of the code (GH #144): the same bytes with
     *  the real 50ms terminator the stored form leaves off. Derived by
     *  the server on every payload, never stored. Absent for a
     *  non-Pronto row or a code that will not parse, and callers fall
     *  back to `code`. */
    code_export?: string | null;
    tx_force_raw?: boolean;
    // The comb doubted this row in the wig it was adopted from
    // (v0.9.5). Display only: it colours a dot on the row so the
    // person can test exactly what was doubted. Nothing refuses a send
    // because of it.
    comb_suspect?: boolean;
    /** WHICH comb finding flagged it, e.g. "duplicated-neighbour".
     * The marker's tooltip says what the comb found rather than a
     * generic "suspect". */
    comb_finding?: string | null;
    /** A repair's record, when a fix flow has rewritten this row's
     * bytes (Phase 2 tangles ruling, 2026-08-27): the comb's suspect
     * flag is stamped once at mint and stays, by owner ruling, so a
     * repaired row can carry both -- this is what lets the row say so
     * rather than looking like unresolved doubt. */
    hair_repair?: TangleRepairRecord | null;
    /** A PORTHOLE to a lattice cell: every action through this row
     * acts on the matrix, so delete removes the cell and the confirm
     * names the coordinates. */
    matrix_cell?: Record<string, unknown> | null;
    created_at: string;
}

export interface CommandTemplate {
    name: string;
    category: CommandCategoryId;
    essential: boolean;
}

// Code database picker (Add Remote): the introspected brand -> codebook ->
// function tree from the installed infrared-protocols codebooks.
export interface CodeFunction {
    id: string;
    name: string;
}

export interface CodeCodebook {
    id: string;
    label: string;
    functions: CodeFunction[];
    // "library" = installed infrared-protocols codebook; "local" = a wig
    // from /config/hair/wigs/. Absent on pre-0.7.0 payloads -> library.
    source?: "library" | "local";
}

export interface CodeBrand {
    brand: string;
    label: string;
    codebooks: CodeCodebook[];
}

// Cold Cuts (v0.8.8): the climate-matrix summary block. Served on
// wigs/list entries and full device payloads (owner ruling 2026-07-28)
// so matrix rows and the device page render counts, vocabularies, and
// temp bounds without ever loading cells.
export interface MatrixSummary {
    cells: number;
    // Whether the matrix carries a discrete On power code (many files
    // only have Off). Bounds the clip-confirm count.
    has_on: boolean;
    modes: string[];
    fan_modes: string[];
    swing_modes: string[];
    // Bounds are NATIVE file numbers with the file's unit riding
    // along (unit ruling 2026-07-29): consumers convert for display
    // per render, the payload never pre-converts.
    min_temp: number;
    max_temp: number;
    unit: "C" | "F";
    // What a trim cost, for the summary line's last clause (owner
    // ruling 2026-09-22). Present only on a trimmed matrix: "from" is
    // the size before the FIRST trim, "to" what it holds now.
    trimmed?: { from: number; to: number };
}

// One cell's coordinates in the cell-browser payload (Cold Cuts second
// half, hair/devices/matrix-cells). Single-letter keys because the
// census worst case is 2,689 cells; a dimension the cell does not
// carry is OMITTED, never null. These coordinates round-trip verbatim
// into matrix-send and matrix-command.
export interface MatrixCellCoord {
    m: string;
    f?: string;
    s?: string;
    t?: number;
}

// The full matrix-cells payload: bounds, precision, vocabulary lists
// (matrix_summary ordering: declared first, observed strays after),
// has_on, and every cell as coordinates without a byte of Pronto.
/** One extras lattice, as the browse payload ships it
 * (extras-in-the-matrix-card.md 6). ``key`` is the source file's own
 * word for it, verbatim, and the three vocabulary lists are the
 * lattice's OWN: an extra is usually narrower than the main one, so a
 * browser reading its axes off the matrix would offer values that do
 * not exist. */
export interface MatrixLattice {
    axis: string;
    key: string;
    modes: string[];
    fan_modes: string[];
    swing_modes: string[];
    cells: MatrixCellCoord[];
}

export interface MatrixCells {
    min_temp: number;
    max_temp: number;
    precision: number;
    // The matrix's native unit (unit ruling 2026-07-29). Cell temps
    // and bounds above are in it; displays convert, computations
    // (absent tiles, coordinates) never do.
    unit: "C" | "F";
    modes: string[];
    fan_modes: string[];
    swing_modes: string[];
    has_on: boolean;
    cells: MatrixCellCoord[];
    // Absent entirely on a matrix with no extras, which is every
    // payload this client saw before hair-wig/4 existed.
    lattices?: MatrixLattice[];
}

// Combined linked-count entry (signpost 3, Track 2 item 0.1 / Track 3
// item 1): a source (a closet wig, or a Sniffer/Clipper/Plucker
// catalog remote) can now feed BOTH a HAIR device and a HAIR trigger
// remote, so the popover list the USE button's linked-count dot opens
// is one kind-tagged union instead of two lists the UI would have to
// merge itself. Every entry the backend sends carries `kind` now
// (ws_get_unknown_devices, ws_wigs_list) -- there is no legacy
// kind-less shape left to support, so this is a real discriminated
// union, not an optional field bolted onto the old shape.
export type LinkedEntry =
    | { kind: "device"; device_id: string; device_name: string }
    | { kind: "remote"; remote_id: string; remote_name: string };

// Wigs (v0.7.0 Big Wig): portable code sets in /config/hair/wigs/.
/** One word in the kind vocabulary, as hair/wigs/kinds serves it.
 *
 * One list, one dropdown (ruled 2026-09-16): KIND_LIST in
 * wig_format.py is the only source of truth and the panel reads it
 * over the wire. There is deliberately no copy of the words here --
 * the drift this replaced was two hand-maintained arrays plus a
 * self-growing datalist, which is how "screen" came to exist in the
 * type table and nowhere else. */
export interface KindEntry {
    key: string;
    device_type: string;
    label_key: string;
}

export interface WigInfo {
    filename: string;
    name: string;
    brand: string | null;
    model: string | null;
    notes: string | null;
    origin: string | null;
    signal_count: number;
    // Signal aliases for the count-click peek popover (v0.7.0).
    signals?: string[];
    // What the device IS ("candles", "tv"): squashed lowercase slug,
    // set at signing or in the editor (v0.8.0). THE FILE'S OWN WORD,
    // which may be one the list retired or never had.
    kind?: string | null;
    /** Which dropdown option that word means: a KIND_LIST key, "other"
     * when the list cannot place it, "" when the file carries no kind.
     * Server-derived through the alias map (2026-09-16). */
    kind_key?: string;
    /** The file's word, present only when the list could not place it,
     * so the editor can show what it is about to replace. */
    kind_raw?: string | null;
    // Product identity anchors (v0.8.0): fcc_id / upc / asin / oem
    // conventions, single or multiple values. Editor fields shipped
    // with v0.8.0; closet search matches these since v0.8.1.
    identifiers?: Record<string, string | string[]> | null;
    // Fitting summary (Perfect Fit): drives the row check marks and
    // the Perfect Fit filter chip, computed server-side.
    fitting?: FittingSummary;
    // Adopt Device (v0.8.1): HAIR devices already carrying this wig's
    // codes, by tiered identity match. Combined with the trigger-remote
    // half (signpost 3, Track 2 item 0.1) -- see LinkedEntry below.
    linked_devices?: LinkedEntry[];
    // Cold Cuts (v0.8.8): non-null for matrix wigs. Drives the "N
    // states" chip, the peek summary, CLIP suppression, and the
    // fit-tick's cold blue glow.
    matrix?: MatrixSummary | null;
    // Smart Perm: the stored comb receipt, or null when nobody has
    // combed this wig. Drives the comb glyph's glow.
    comb?: CombSummary | null;
}

// The vote behind a repeat disagreement (fitting integrity R1). Repeats
// of one press should be identical; when they are not, this says how many
// were compared, how many distinct things they said, and where inside the
// frame they parted company. Shown, never summarized: the person fitting
// and the shop reviewing both have to be able to judge the judgment.
export interface RepeatVote {
    frames: number;
    readings: number;
    positions: number[];
}

// Combing (Smart Perm phase 2): the closet's code check.
export interface CombFinding {
    check: string;
    keys: string[];
    // A localization key plus its substitutions; the backend never ships
    // prebaked English.
    message: string;
    params?: Record<string, string>;
}

// What the closet row needs to draw the comb glyph. null on a wig with no
// receipt, which means NOBODY HAS COMBED IT -- deliberately not the same
// as clean, which is a receipt carrying zero suspects.
export interface CombSummary {
    suspects: number;
    date: string | null;
    version: number | null;
    // True when a duplicated neighbour is present: the class the device
    // answers while setting the wrong state. Drives red over yellow.
    dangerous: boolean;
    counts: Record<string, number>;
    // What the comb looked at and what it declined to look at (receipt
    // version 2). null on an older receipt, and that absence is the
    // honest answer: a receipt written before coverage existed cannot
    // say what it did not check, so the closet draws it as unknown
    // rather than as a clean bill.
    coverage?: CombCoverage | null;
}

// Per check id: how many codes it judged, and a tally of the ones it
// declined, by reason. Release two adds per-protocol readable counts to
// the same shape.
export interface CombCoverage {
    codes: number;
    checked: number;
    checks: Record<
        string,
        { checked: number; declined: Record<string, number> }
    >;
    // Which field map read this wig, and how much of it the field tier
    // could actually read. `id` is null when no map claims the codes --
    // the "protocol unmapped, 0 of N verified" line, which has to look
    // structurally unlike a clean report rather than merely say less.
    // Absent on a release-one receipt, which never ran a field tier.
    protocol?: {
        id: string | null;
        codes: number;
        readable: number;
        declined: Record<string, number>;
        // Families that were seen but did not carry enough of the wig
        // to be named. Present only when one was rejected, and worth
        // showing: "one code in this remote looked like GREE" is a
        // near miss a reader should hear about rather than a silence.
        rejected?: Record<string, number>;
    } | null;
    // Per field name: how many codes the sweep compared, and what it
    // declined. A partial map is legal and useful; this is where a
    // reader sees exactly how partial.
    fields?: Record<
        string,
        { checked: number; declined: Record<string, number> }
    >;
}

export interface CombReport extends CombSummary {
    filename: string;
    name: string;
    matrix: boolean;
    findings: CombFinding[];
    truncated?: number;
    // Rows the comb did not judge because they are pinned to raw. It
    // records these in the receipt already; naming them here is what
    // stops a clean report implying a check that never ran.
    skipped?: string[];
}

// Attestation: claims about wigs.
/**
 * The closet row's check, derived from claims.
 *
 * Perfect or nothing (owner ruling 2026-08-07, retiring the three-tier
 * RULED 2026-08-03 shape): null (no complete attestation -- nothing at
 * all, or a signed bundle that does not cover every row) or "perfect"
 * (at least one person's claims cover every row). An incomplete bundle
 * still counts toward `fitters`/`covered` -- display of history is not
 * judgment -- it just has no state of its own for the tick to show.
 * Green is keyed to ONE person's complete coverage -- union coverage
 * never inflates it, and rides in the tooltip instead.
 */
export interface FittingSummary {
    state: "perfect" | null;
    user_state: "perfect" | null;
    /** How many people have attested at all. */
    fitters: number;
    /** Who has a perfect fit, for the tooltip. */
    perfect_by: string[];
    /** Union coverage across every fitter. Tooltip material only. */
    covered: number;
    total: number;
}

/** One row inside one person's attestation, as the ledger shows it. */
export interface ClaimRow {
    /** What the row was called WHEN CLAIMED. Display context: the alias
     * is not in the digest, so a rename never orphans a claim. */
    alias: string;
    digest: string;
    verdict: "worked" | "not_on_device" | "wont_work";
    /** False when the wig no longer has a row with this digest: the
     * recipe was edited after somebody proved it. Not an error and not
     * hidden -- it is the most useful thing the ledger can say. */
    present: boolean;
}

/** One signed attestation: one person, one sitting, one wig. */
export interface ClaimBundle {
    handle: string | null;
    github: string | null;
    date: string | null;
    note: string | null;
    /** null = unsigned. A bad signature discredits the ATTRIBUTION,
     * never the data, and the wording has to say which. */
    signed: "valid" | "invalid" | null;
    key_fingerprint: string | null;
    complete: boolean;
    worked: number;
    excluded: number;
    orphaned: number;
    /** Matrix only: the lattice this checklist vouched for. */
    cells_hash: string | null;
    /** Matrix only, null on a flat wig: whether that lattice is still
     * the one on the file. */
    lattice_current: boolean | null;
    mine: boolean;
    rows: ClaimRow[];
}

/** The read-only ledger (hair/wigs/claims).
 *
 * It replaced a tab inside the fitting dialog. There is deliberately
 * no write command paired with this one: attestation happens once, at
 * SAVE TO CLOSET, on the device that was actually tested.
 */
export interface ClaimsLedger {
    filename: string;
    name: string;
    wig_id: string | null;
    matrix: boolean;
    /** Flat rows on the wig. 0 for a matrix wig, whose claims bind the
     * lattice as a set rather than a list of digests. */
    total: number;
    /** Union coverage across every attestation. */
    covered: number;
    entries: ClaimBundle[];
}

// One event from the command editor's Replace section. Same shape as
// the fitting variant, its own event names: both surfaces can be open
// at once during the release that carries them, and a shared name would
// cross their wires.
export type CommandListenEvent =
    | {
          type: "command_capture";
          pronto: string;
          decoded: boolean;
          protocol: string | null;
          receiver: string | null;
          // Present only when this capture's own repeats disagree with
          // each other. A notice, never a gate: the capture lands.
          repeats_disagree?: RepeatVote;
      }
    | { type: "command_listen_timeout" }
    | ReceiverArmFailedEvent;

/** One line of the attestation list, as the dialog draws it. */
export interface SavePlanRow {
    /** The device command this row came from. TEST sends through this;
     * claims come back keyed by digest. Both ends agree on which
     * physical command is meant, which they would not if the row were
     * identified by position -- a command with no usable Pronto never
     * becomes a wig signal, so the two lists are not parallel. */
    command_id: string;
    alias: string;
    digest: string;
    send_count: number;
    ditto_count: number;
    bypass: boolean;
    protocol: string | null;
    wig_index: number | null;
    /** A radio command row's family, or null; null on every infrared
     *  row (wig_save.py). */
    rf_family?: RfFamily | null;
    /** Set when this row matched a source wig row (UPDATE or
     * SUCCESSION): what the WIG calls it. */
    wig_alias: string | null;
    matched: boolean;
    /** Matched by bytes but not by name: the rename line. UPDATE only
     * -- a SUCCESSION successor is authored from the device's current
     * alias directly, so there is no upstream file to propose a
     * rename onto. */
    renamed: boolean;
    /** MATRIX ONLY. A checklist row addresses a cell by coordinate
     * rather than a command by id: TEST sends these, and they compose
     * the row's human label. */
    section?: string | null;
    mode?: string | null;
    fan?: string | null;
    swing?: string | null;
    temp?: number | null;
    temp_less?: boolean;
    temp_role?: string | null;
    power?: string | null;
    /** The comb gate (RULED 2026-08-08). Set on a porthole row minted
     * over a comb-flagged cell -- threaded from the device command's
     * own flag, never recomputed here. */
    comb_suspect?: boolean;
    /** The comb's finding for this row, tooltip material only. */
    comb_finding?: string | null;
    /** Which extras lattice a checklist row samples. Absent on every
     * other row, which is every row of a wig without extras, so such a
     * plan reads exactly as it always did. TEST must carry both, or it
     * sends the main lattice's code at the same coordinates. */
    axis?: string | null;
    lattice?: string | null;
}

/** A wig row nothing on the device covers. Second Fitting amendment v2
 * (owner ruling on missing rows, option 2): always a removal now,
 * diverging the save to SUCCESSION -- rendered struck-through with a
 * disabled checkbox, never an exclusion candidate. */
export interface SavePlanMissingRow {
    wig_index: number;
    alias: string;
    digest: string;
}

/** One way the device's lattice differs from the wig it came from. */
export interface CellChange {
    /** "changed" | "deleted" | "added". */
    kind: string;
    /** Coordinate name, matching what the porthole row on the device
     * calls the same cell. */
    label: string;
    mode: string | null;
    fan: string | null;
    swing: string | null;
    temp: number | null;
}

export interface SavePlan {
    /** Second Fitting amendment v2: the verb is derived server-side,
     * never picked by the caller. "succession" mints a successor wig
     * when the device's commands have diverged from the source wig's
     * rows by digest. */
    variant: "create" | "update" | "succession";
    rows: SavePlanRow[];
    missing_rows: SavePlanMissingRow[];
    source_filename: string | null;
    source_wig_id: string | null;
    source_wig_name: string | null;
    /** The device remembers a wig the closet no longer holds. The save
     * falls back to CREATE and says so. */
    source_missing: boolean;
    converted_from: string | null;
    metadata: Record<string, string>;
    skipped: number;
    notes: string[];
    /** How many fittings the source wig already carries. Shown so an
     * UPDATE reads as joining a record rather than starting one. */
    existing_fittings: number;
    /** MATRIX ONLY: the lattice the checklist vouches for, and the
     * units its temperatures are written in. The hash is display and
     * provenance only -- the server stamps the bundle from the matrix
     * it reads at save time, never from this. */
    cells_hash: string | null;
    unit: "C" | "F";
    precision: number;
    /** MATRIX UPDATE only: how the device's lattice differs from the
     * wig's. Non-empty blocks the matrix attestation, because a
     * checklist bundle binds cells_hash, a SET -- signing a diverged
     * lattice would bind bytes the fitter never tested. */
    cell_changes: CellChange[];
    lattice_diverged: boolean;
    /** A climate matrix device. Its lattice lives in the climate
     * entity, not the command list, so the rows above are only its
     * depth-0 extras and the perfect-fit block stays closed. */
    matrix: boolean;
    /** SUCCESSION only (Second Fitting v3): the source wig's own
     * fitting history, graded, for the Update Closet Wig dialog's
     * inline warning before the click. Null state means present but
     * unproved -- nothing extra renders, same as no claims at all. */
    old_fitting_grade: {
        state: "perfect" | null;
        count: number;
        handles: string[];
    } | null;
    /** Save as New only (Second Fitting v3 punch list, item 4): a
     * shelf-collision-safe default name, present whenever there is a
     * source wig regardless of divergence. Update and Perfect Fit
     * prefill from metadata.name verbatim instead -- a replace keeps
     * the source wig's name. */
    suggested_new_name: string | null;
    /** Second Fitting v3 punch list, item 1: this install already has
     * a bundle on the wig being attested. Present only on a
     * not-diverged plan with a same-key match -- append_claims will
     * replace that bundle rather than add a second one. */
    same_key_notice: { handle: string | null; date: string | null } | null;
}

/** A device that came from the superseded Wig, and how many of the
 * arrival's rows it still lacks (v0.9.7 Second Fitting). */
export interface SupersedeDevice {
    id: string;
    name: string;
    missing_commands: number;
    /** The arrival's rows this device still lacks, by alias (amendment
     * v2 section 2: the confirm names them, not just counts them).
     * Same length as ``missing_commands``, file order. */
    missing_aliases: string[];
}

/** The superseded wig's own fitting history, graded for the confirm
 * (amendment v2 section 2). ``handles`` is every handle that ever
 * fitted the ancestor, first-seen order, regardless of whether their
 * claims were complete -- it credits the grade AND answers the self
 * doorway's "is anyone other than me on this ancestor" question,
 * which needs everyone, not just the perfect ones. */
export interface SupersedeOldFittings {
    count: number;
    state: "perfect" | null;
    handles: string[];
    /** Union coverage across every bundle on the ancestor, and the row
     * count it is measured against. The dialog names a partial fitting
     * by what it covers (fitting: two names, ruled 2026-09-16), so the
     * two numbers ride with the grade rather than being fetched again
     * from the ledger. */
    covered: number;
    total: number;
}

/** The replace-flow invitation the server computes at both doorways: an
 * arriving Wig meets an ancestor still in the closet. */
export interface SupersessionBlock {
    old_filename: string;
    old_name: string;
    old_signals: number;
    new_signals: number;
    /** Rows of the local copy the arrival does not carry, by digest. Empty
     * in the friendly state; non-empty arms the guarded one. */
    lost_digests: string[];
    lost_aliases: string[];
    devices: SupersedeDevice[];
    old_fittings: SupersedeOldFittings;
}

/** The reverse-direction import check (v0.9.7 Second Fitting, amendment
 * v2 section 3): the arrival names an id that a wig ALREADY in this
 * closet lists as an ancestor it superseded. ``name``/``signal_count``
 * describe that newer local wig, not the arrival -- the dialog reads
 * "a newer wig here supersedes this one: {name}, {n} signals." */
export interface ReverseSupersessionBlock {
    name: string;
    signal_count: number;
    // R2 (issue 11): the superseding wig's own picker row rides with
    // the answer, so a drop that hits this branch can offer to build
    // from the newer wig without a second round trip through
    // wigs/list. Same field set a landed upload entry carries, out of
    // the same function on the server, so the two cannot describe a
    // wig differently.
    filename: string;
    brand?: string | null;
    model?: string | null;
    kind?: string | null;
    matrix?: MatrixSummary | null;
    comb?: CombSummary | null;
}

/** The outcome of hair/wigs/supersede, per device, for the receipt. */
export interface SupersedeResult {
    deleted: boolean;
    old_filename: string;
    new_filename: string;
    devices: {
        id: string;
        name: string;
        relinked: boolean;
        commands_added: number;
    }[];
}

export interface SaveResult {
    filename: string | null;
    wig_id: string | null;
    signal_count: number;
    skipped: number;
    attested: number;
    /** What the server actually wrote. A SUCCESSION save still comes
     * back "create" -- it mints a wig the same way a CREATE does, so
     * the supersession fires from ``supersession`` below rather than
     * from this field. */
    variant: "create" | "update";
    notes: string[];
    /** Renames that matched nothing. Reported, never silent. */
    stale_renames: string[];
    /** What the fresh comb receipt says about the file just written. */
    suspects: number;
    /** Lattice cells this save proposed upstream. */
    cells_proposed: number;
    /** Present when Save as new mints a self-superseding Wig whose
     * ancestor is still local: the second doorway (v0.9.7). Second
     * Fitting v3's Save as New dialog deliberately never acts on this
     * -- the post-save confirm it used to open is retired as a
     * decision point (spec section 6); only the import doorway still
     * reads it. */
    supersession?: SupersessionBlock;
    /** Present when Update Closet Wig's `replace: true` auto-replaced
     * an ancestor as part of this same save (Second Fitting v3,
     * Commit 2): the dual-act receipt, "Saved as <file>; replaced
     * <old>." */
    replaced?: {
        old_filename: string;
        /** Second Fitting v3 punch list item 13: the receipt names
         * this wig, not its filename. */
        old_name: string;
        deleted: boolean;
        devices: { id: string; name: string }[];
    };
}

export interface WigInvalid {
    filename: string;
    errors: string[];
}

export interface WigsList {
    wigs: WigInfo[];
    invalid: WigInvalid[];
    library: CodeBrand[];
    library_version: string | null;
}

export interface EntityConfig {
    platform: string;
    command_mapping: Record<string, string>;
    temperature_presets?: number[] | null;
    hvac_modes?: string[] | null;
    fan_modes?: string[] | null;
    swing_modes?: string[] | null;
    // Climate presets: the star (climate-presets-star.md). Command
    // names starred on an AC device, in click order; the climate
    // entity turns them into Home Assistant preset modes. Optional
    // because a payload written before the field existed simply
    // omits it -- read it as empty, never as a missing device.
    starred?: string[];
    // Fan speed cycle (GH Discussion #201). Absent while unset: the
    // backend writes them only once someone sets them.
    fan_speed_steps?: number | null;
    speed_cycle_includes_off?: boolean;
    speed_cycle_turn_on?: SpeedCycleTurnOn;
    // A screen's kind of cover (GH #313). Absent while it is the
    // default, shade.
    cover_device_class?: CoverDeviceClass | null;
    // GH #323: a matrix AC with its own "on" code sends it before a
    // state from off. Absent means on; the backend writes it only off.
    wake_with_on?: boolean;
    // The after-off command: a second command after Off, for a unit
    // that asks to confirm. Each is absent while it is the default
    // (off; the device's own Off; 1000 ms).
    after_off?: boolean;
    after_off_command?: string | null;
    after_off_gap_ms?: number;
}

/** Where a fan whose speed cycle has no off lands when turned on. */
export type SpeedCycleTurnOn = "resume" | "speed_1";

/** The kinds of cover a screen can be (cover-class.ts). */
export type CoverDeviceClass =
    | "awning"
    | "blind"
    | "curtain"
    | "shade"
    | "shutter"
    | "garage"
    | "gate";

/** Add Popups signpost 2, Track 1B/3: a named trigger remote --
 * position-independent from any single device, position-dependent on
 * nothing but its own row in storage.py. Mirrors TriggerRemote.to_dict()
 * plus the two websocket-only riders (ha_device_id, trigger_count) every
 * list/create/rename response adds. */
export interface TriggerRemoteInfo {
    id: string;
    name: string;
    /** A button of it is a press of a paired rolling remote: the card's
     *  clock glyph. */
    paired?: boolean;
    receiver_scope: string[];
    // The ids in receiver_scope that Home Assistant no longer has
    // (receiver-scope.ts). The list call only; absent reads as none.
    receiver_scope_gone?: string[];
    origin: string | null;
    created_at: string;
    updated_at: string;
    ha_device_id: string | null;
    trigger_count: number;
    /** Which media the remote's triggers use, infrared first. */
    media?: Medium[];
    // Add Popups signpost 3, Track 2 item 0.6 / Track 3 item 2: the
    // Remote card's ON:/OFF: badge line reads these two straight off
    // the list call, no per-remote follow-up.
    enabled_count: number;
    disabled_count: number;
    // Signpost 4, Track 4. Which devices this remote drives, and what
    // each of its triggers drives on them -- resolved to names by the
    // backend so a trigger row can render without fetching every
    // pinned device just to read command names. A trigger with no
    // mapping is absent from pin_map entirely.
    pinned_device_ids: string[];
    // Toggle power (GH #183): pinned devices that follow a heard power
    // toggle instead of being sent it. Absent from the list = relays.
    follow_only_device_ids?: string[];
    // Track only (GH #294): pinned devices sent nothing; their state
    // follows every press. Wins over the list above.
    track_only_device_ids?: string[];
    // Ignore echoes unchecked (GH #378): pinned devices whose relays
    // are not claimed as echoes on this remote's receivers. Absent from
    // the list = the box is checked, as on every pin before it.
    echoes_heard_device_ids?: string[];
    pin_map: Record<string, PinMapEntry[]>;
    // Where this remote came from. Both are backend fields the payload
    // has always carried; they are declared here as of signpost 4,
    // Track M. Mutually exclusive in practice: a remote is minted from
    // a closet wig or from a device, never both.
    source_wig_id: string | null;
    source_device_id: string | null;
    // Signpost 4, Track 4: the derived button map, ids only
    // ({device_id: {trigger_id: command_id}}). pin_map above is the
    // same fact resolved to names and is what rows render from; this
    // is here because an empty inner map is how "pinned, nothing
    // matched" reads apart from "not pinned at all".
    bindings: Record<string, Record<string, string>>;
    // Signpost 4, Track M: the hear-side lattice. climate_matrix is
    // the stored flag; matrix is the same summary block a device
    // payload carries, null for a flat remote or an unreadable file.
    climate_matrix: boolean;
    matrix: MatrixSummary | null;
    // The most recent state heard, or null for "Nothing heard yet".
    last_heard: LastHeard | null;
    // A typed Remote (heard state, round 2a): its type, or null for
    // none; its mapping from action key to TRIGGER id (trackable keys
    // only); the keys a button can be mapped to; and the state entity a
    // type change would remove, named in the panel's warning.
    device_type: RemoteTypeId | null;
    command_mapping: Record<string, string>;
    action_options: ActionOption[];
    state_entity_id: string | null;
    // A typed Remote's state source: whether its type reads one, and
    // the Device's four fields, null while there is none.
    power_eligible: boolean;
    power_sensor_entity_id: string | null;
    power_off_below_w: number | null;
    power_on_above_w: number | null;
    power_settle_s: number | null;
    // A screen Remote's kind of cover, null for the default, shade.
    // Optional: a payload from before the field simply omits it.
    cover_device_class?: CoverDeviceClass | null;
}

/** A radio button "Make a Device" made with nothing to send yet (radio
 *  trigger fix): it refuses until its button is pressed once near a
 *  radio receiver. Listed in the make-device result, in the Remote's
 *  order. */
export interface RemoteNeedsPress {
    command_id: string;
    name: string;
}

/** The Device types a Remote can take: the ones with a state entity. */
export type RemoteTypeId = "media_player" | "fan" | "light" | "switch" | "screen";

export const REMOTE_TYPES: RemoteTypeId[] = [
    "media_player",
    "fan",
    "light",
    "switch",
    "screen",
];

/** What hair/trigger-remote/set-type and /update-mapping answer. */
export interface RemoteStateResult {
    remote_id: string;
    removed_entity_id?: string | null;
    // What picking the type does to the buttons (set-type only): kept,
    // pin, names or none, or null on a clear. With dry_run, nothing
    // has changed yet; the panel's confirm dialog reads these first.
    dry_run?: boolean;
    fill_source?: "kept" | "pin" | "names" | "none" | null;
    fill_count?: number;
    fill_device_name?: string | null;
    device_type: RemoteTypeId | null;
    command_mapping: Record<string, string>;
    action_options: ActionOption[];
    state_entity_id: string | null;
}

/** The most recent decoded state a matrix Remote heard (signpost 4,
 * Track M). Persisted on the remote, so it is already filled on the
 * first render after a reload -- one stored fact behind three
 * surfaces: the card's rest ring, its slim readout, and the LAST HEARD
 * row. ``power`` is set only for a power frame; a climate frame
 * carries its coordinates in the key and its words in the name. */
export interface LastHeard {
    cell_key: string;
    cell_name: string;
    power: "on" | "off" | null;
    // The heard cell's coordinates, in the matrix's NATIVE unit, so the
    // card can ring the chips and the tile it came from without
    // re-parsing the display name (which is unit-converted and
    // localized). Absent dimensions are null, matching exact_cell.
    mode: string | null;
    fan: string | null;
    swing: string | null;
    temp: number | null;
    // Which lattice the heard state belongs to, null for the main one
    // and for a power code. The backend has sent both since the
    // listener learned extras; declaring them is what lets door 1's
    // + Trigger forward them rather than drop them. Optional, because
    // a row persisted before then carries neither.
    axis?: string | null;
    lattice?: string | null;
    // What the press does NOT pin down: a file that stores one code
    // under several settings (dry at every temperature, when the unit
    // ignores it there) cannot say which of them was pressed. Each
    // dimension the stored cells disagree on, with its values; empty
    // on a press that pins every setting. The coordinates above stay
    // the representative's, for door 1 and the branch seed.
    spanned?: Record<string, (string | number | null)[]>;
    // On a spanned press only: every member cell's coordinates,
    // [mode, fan, swing, temp], so a tile rings only on a cell that
    // really carries this code. Optional, like ``spanned``: a row
    // persisted before them carries neither.
    members?: (string | number | null)[][];
    at: string;
    sl_pattern: string | null;
    receiver_entity_id: string | null;
    receiver_area_name: string | null;
}

/** One "this trigger drives that command over there" fact. */
export interface PinMapEntry {
    device_name: string;
    command_name: string;
}

/** Add Popups signpost 2, Track 3: one wig signal's derived identity,
 * as returned by hair/wigs/signals -- everything
 * ir-add-trigger-remote-dialog.ts needs to seed a hair/trigger/create
 * call without re-deriving fingerprint/byte_hash/decoded_fingerprint
 * itself (there is no Pronto decoder on the frontend). */
export interface WigSignalIdentity {
    name: string;
    signal_fingerprint: string;
    code: string | null;
    byte_hash: string | null;
    decoded_fingerprint: string | null;
}

/** One matrix cell's code and identity, fetched by coordinates
 *  (signpost 4, Track M). The cell browser ships no Pronto by design --
 *  thousands of cells, and the browser needs coordinates rather than
 *  codes -- so the three doors that mint a trigger off the lattice ask
 *  for the single cell they are about to use. */
export interface MatrixCellDetail {
    pronto: string;
    name: string;
    identity: {
        signal_fingerprint: string;
        byte_hash: string | null;
        decoded_fingerprint: string | null;
        decoded_protocol: string | null;
    };
}

export interface IRDevice {
    id: string;
    name: string;
    device_type: DeviceTypeId;
    /** The stored flag: the device's codes live in a climate matrix.
     *  `matrix` below is its summary, null when the file can't be read. */
    climate_matrix?: boolean;
    manufacturer: string | null;
    model: string | null;
    emitter_entity_ids: string[];
    commands: IRCommand[];
    entity_config: EntityConfig;
    database_id: string | null;
    created_at: string;
    updated_at: string;
    command_count: number;
    // Cold Cuts (v0.8.8): the state-matrix summary on full device
    // payloads, null for devices without a matrix. Feeds the device
    // page's compact matrix card.
    matrix?: MatrixSummary | null;
    // Second Fitting v3 punch list item 6: the closet wig this device
    // was captured from, if any -- the backend always serializes it
    // (models.py IRDevice.to_dict), and the decision window's
    // synchronous ``hasSource`` gate (whether UPDATE CLOSET WIG is
    // even offered) reads straight off this field, no fetch needed.
    source_wig_id: string | null;
    // Device Settings (0.9.8), commit 1: power-sensor-based state
    // correction. All three null means "not configured" -- the
    // settings dialog (ir-device-settings-dialog.ts) is the only
    // frontend surface that writes these.
    power_sensor_entity_id: string | null;
    power_off_below_w: number | null;
    power_on_above_w: number | null;
    // The settle window (0.17.2): seconds after a HAIR send before the
    // power sensor can overrule the entity. null is the backend
    // default (20), 0 is no window. Never treat null as 0.
    power_settle_s: number | null;
    // Climate room sensors (climate-sensors.md, riding 0.9.8), commit
    // 1: which thermometer/hygrometer feeds this device's thermostat
    // card. Both null means "not configured" -- unlike power, the two
    // are independent (either can be set or cleared on its own).
    temperature_sensor_entity_id: string | null;
    humidity_sensor_entity_id: string | null;
    // Toggle power (GH #183). power_toggles is the stored setting, for a
    // matrix device whose power code toggles; power_is_toggle is whether
    // the device's power goes round on one button at all (that setting,
    // or a flat device's power_toggle mapping), which decides how its
    // pins treat a heard power press. Both on full payloads only.
    power_toggles?: boolean;
    power_is_toggle?: boolean;
    // The after-off command's picked name is gone; Off goes out instead.
    after_off_command_gone?: boolean;
    // Exit-to-entity (exit-to-entity-link.md): the HA device-registry
    // id this IR device resolves to, null when it has no registry
    // entry (no entities yet). The detail header's go-to-HA glyph
    // renders only when this is set -- no dead buttons.
    ha_device_id: string | null;
}

export interface DeviceSummary {
    id: string;
    name: string;
    device_type: DeviceTypeId;
    manufacturer: string | null;
    model: string | null;
    emitter_entity_ids: string[];
    command_count: number;
    /** Which media the device's commands use, infrared first; the card
     *  draws one protocol glyph each (RF hear round 1). */
    media?: Medium[];
    created_at: string;
    updated_at: string;
    ha_device_id: string | null;
}

/** Infrared or radio. */
export type Medium = "ir" | "rf";

/** One piece of receiving hardware (``hair/receivers/hardware``): a
 *  native receiver entity, or an ESPHome device seen on the legacy
 *  bridge, for the Devices tab's cards. */
export interface ReceiverHardwareInfo {
    type: ReceiverHardwareTypeId;
    device_id: string;
    name: string;
    config_entry_id: string | null;
    receiver_entity_id?: string;
    /** Radio entries say so (RF hear round 1); infrared ones may omit it. */
    medium?: Medium;
    ha_device_id?: string | null;
    /** Radio: false for a capture device, true for one that hears all
     *  the time (its Listen pill opens HAIR's own software window). */
    always_on?: boolean;
    software_window?: boolean;
    supported_frequency_ranges?: [number, number][] | null;
}

/** Whether a radio transmitter can send one frequency, by the send
 *  path's own rule: a fixed-frequency transmitter close enough to the
 *  row's Hz sends at its own (``substituted``). ``code`` says why not:
 *  ``rf_frequency_unsupported``, ``rf_no_frequency`` or ``no_ranges``
 *  (the transmitter declares no frequency). */
export interface RfFit {
    ok: boolean;
    send_hz: number | null;
    substituted: boolean;
    code: string | null;
}

/** A pasted radio code read (``hair/rf/validate``). */
export interface RfValidation {
    ok: boolean;
    code?: string;
    error?: string;
    format?: "sub" | "timings" | "broadlink";
    frames_found?: number;
    frames_agreeing?: number;
    frame?: number[];
    frequency_hz?: number | null;
    frequency_source?: string | null;
    gap_us?: number;
    gap_source?: string;
    repeats_observed?: number;
    fingerprint?: string;
    frame_hash?: string;
    /** The diamonds: S and L over the frame's body, the fingerprint's own
     *  reading (rf_frames.identity_of_frame). Absent when the frame has
     *  no body. */
    sl_pattern?: string;
    sub_text?: string;
    /** The family the pasted code reads as, by the same reader the saved
     *  row's pill uses, or null; absent on a refusal. */
    rf_family?: RfFamily | null;
    /** The rolling family the pasted code reads as ("keeloq",
     *  "somfy_rts"), a code HAIR keeps but never sends, or null. The
     *  check fails open to null; absent on a refusal. */
    rf_rolling?: "keeloq" | "somfy_rts" | null;
    /** Which medium the text is (``paste_medium``), as the infrared
     *  door says too. */
    medium?: PasteMedium;
    /** For raw timings ("either"): the kind the add window shows first. */
    guess?: "ir" | "rf";
}

/** One radio transmitter (``hair/rf/transmitters``). */
export interface RfTransmitter {
    entity_id: string;
    name: string;
    ha_device_id: string | null;
    available: boolean;
    ranges: [number, number][];
    /** Its one frequency when it declares a single fixed one. */
    fixed_hz: number | null;
    fit: RfFit | null;
}

/** ``hair/hardware/facts``: when HAIR last took a code from each
 *  receiver and last sent through each emitter, since it started. */
export interface HardwareFacts {
    heard: Record<string, string>;
    sent: Record<string, string>;
}

/** One frequency option a capture device declares (``frequency_options``):
 *  its select's option and the carrier it stands for, null for sweep. */
export interface FrequencyOption {
    option: string;
    hz: number | null;
}

export type WindowMode = "sliding" | "single" | "multiple";

/** One always-on radio receiver's window, as ``hair/receivers/rf/subscribe``
 *  pushes it (Shaq's for-kobe-frontend.md). */
export interface RfReceiverItem {
    receiver_entity_id: string;
    capturing: boolean;
    window_ends_at: string | null;
    capture_mode: WindowMode | null;
    counters: Record<string, number | string> | null;
    /** Radio codes the current or last window heard and HAIR couldn't
     *  read; 0 when that window also heard one it could. */
    unread_radio: number;
    /** When that window opened: its key. Null while unread_radio is 0. */
    unread_window_opened_at: string | null;
    /** Codes HAIR read but couldn't tell what kind of remote sent (two
     *  family shapes fit), since that window's last clean code. */
    ambiguous_radio: number;
    /** When that window opened: its key. Null while ambiguous_radio is 0. */
    ambiguous_window_opened_at: string | null;
}

export interface ReceiverInfo {
    entity_id: string;
    name: string;
    /** What the receiver hears; hair/receivers always sends it. */
    medium?: Medium;
    /** A hold ear (listed only when asked for): the receiver it times
     *  holds for. Never offered in a picker. */
    hold_for?: string;
}

/** Error codes the receiver doors send with a reason of their own, so
 *  the panel can say it in the user's language. */
export const RECEIVER_ARM_FAILED = "receiver_arm_failed";
export const NO_CAPTURE_SWITCH = "no_capture_switch";
export const RECEIVER_UNAVAILABLE = "receiver_unavailable";

/** A listen that was running ended because its capture device's window
 *  would not open (or snapped shut as soon as HAIR opened it). */
export interface ReceiverArmFailedEvent {
    type: "receiver_arm_failed";
    /** The device, as the server names it. */
    name: string;
    message: string;
}

/** Where the Devices tab sends a core Broadlink owner who wants their
 *  remote to listen as well as send. */
export const BROADSNIFF_URL = "https://github.com/DAB-LABS/broadsniff";

/** Where the switch that opens a capture window came from. */
export type CaptureSwitchSource = "user" | "declared" | "device" | "software";

/** One capture device (``hair/receivers/capture``): an infrared receiver
 *  that hears only while a capture window is open, from any
 *  integration that says so with a boolean ``capturing`` attribute
 *  (docs/receivers.md). The panel reads the window's live
 *  state from the receiver entity in ``hass``. */
/** One radio receiver's tuning, as HAIR finds it (``hair/rf/receiver_tuning``,
 *  listening PR 1): tunable when its device has one enabled frequency
 *  number, with what that number holds now and its limits. */
export interface ReceiverTuning {
    receiver_entity_id: string;
    tunable: boolean;
    number_entity: string | null;
    available: boolean;
    current_mhz: number | null;
    min_mhz: number | null;
    max_mhz: number | null;
    /** The ranges the receiver declares through core, in Hz. */
    declared: [number, number][];
    /** A receiver with no tuning number that declares one frequency:
     *  ``current_mhz`` is that frequency, and it cannot be changed. */
    fixed?: boolean;
    /** The one receiver description (``rf_receive.receiver_frequency``).
     *  How the frequency is set: a select of presets, a number for any
     *  value, both, one fixed value, or nothing. All in Hz. */
    form: "select" | "number" | "both" | "fixed" | "none";
    /** Where the receiver says it can listen, [[min, max], ...]. */
    ranges: [number, number][];
    /** What HAIR will set on it, in Hz: the declared ranges, or else
     *  its number's own limits; empty when there's nothing to set. */
    accepts: [number, number][];
    /** The select's options in order; ``hz`` null is a sweep, and the
     *  ``number`` one is the option the number feeds ("Other..."). */
    presets: FrequencyPreset[];
    select: string | null;
    number: {
        entity_id: string;
        min_hz: number | null;
        max_hz: number | null;
        step_hz: number | null;
        source: "declared" | "found";
    } | null;
    /** Where it listens now, by the server's order of sources. */
    now: {
        kind: "hz" | "sweep" | "unknown" | "none";
        hz: number | null;
        source: "receiver" | "number" | "select" | "fixed" | null;
    };
    /** False for a moment after HAIR set it, while codes heard are not
     *  stamped with it. The panel shows ``now`` regardless. */
    trusted: boolean;
    windowed: boolean;
    listening: boolean;
}

/** One option of a receiver's frequency select. */
export interface FrequencyPreset {
    option: string;
    hz: number | null;
    current: boolean;
    number?: boolean;
}

/** What a tune came to (``hair/rf/receiver_tune``): always an answer,
 *  never an error, for each outcome. */
export interface ReceiverTuneResult {
    result: "confirmed" | "did_not_change" | "cannot_tune" | "not_accepted";
    current_mhz: number | null;
    /** On ``not_accepted``: what the receiver takes, in Hz. */
    accepts?: [number, number][];
    /** On ``not_accepted``: the value tried (the panel adds it). */
    hz?: number;
    /** The receiver's row, read after the set. */
    row?: ReceiverTuning;
}

export interface CaptureReceiverRow {
    receiver_entity_id: string;
    name: string;
    ha_device_id: string | null;
    /** False while the receiver's integration has it unavailable or not
     *  loaded; the card stays RX-CAPTURE with its chip disabled. */
    available: boolean;
    /** What HAIR toggles to open the window, or null until one is chosen. */
    switch_entity_id: string | null;
    source: CaptureSwitchSource | null;
    /** The ``switch`` entities on the receiver's own device, for the picker. */
    device_switches: { entity_id: string; name: string }[];
    /** Which medium the device captures. */
    medium: "ir" | "rf";
    /** Radio only: what the open window is doing, or null. */
    capture_phase: "sweeping" | "listening" | null;
    /** Radio only: the carrier the open window listens on, or null. */
    frequency_hz: number | null;
    /** True for a hardware capture device; false for a software-window row. */
    capture_device: boolean;
    /** True for an opted-in always-on radio receiver (no switch). */
    software_window: boolean;
    /** True for an always-on infrared receiver: a status row on the
     *  Sniffer's receiver row, nothing to open (fix round 1). */
    always_on?: boolean;
    /** The window is open now. */
    capturing: boolean;
    /** When the open window closes (ISO 8601), or null. */
    window_ends_at: string | null;
    /** The open window's mode, or null. */
    capture_mode: "sliding" | "single" | "multiple" | null;
    /** What the Sniffer's pickers drive on a capture device: its own
     *  declared entities (each on its own device), or null. */
    frequency_select: string | null;
    window_length: string | null;
    capture_mode_select: string | null;
    /** The frequency select's options HAIR offers, in order. */
    frequency_options: FrequencyOption[];
    /** A software window's next length and mode (null on a capture device). */
    window_seconds: number | null;
    window_mode: WindowMode | null;
    /** As on RfReceiverItem: radio codes the current or last window
     *  couldn't read, and when that window opened. 0 / null for IR. */
    unread_radio: number;
    unread_window_opened_at: string | null;
    /** As on RfReceiverItem: codes two family shapes fit. 0 / null for IR. */
    ambiguous_radio: number;
    ambiguous_window_opened_at: string | null;
    /** Hold timing (hold_ear.py), on an always-on infrared receiver's
     *  status row: the receiver it times holds for (chosen or
     *  recognized), what it could time them for, what HAIR suggests,
     *  whether HAIR thinks it is a hold receiver that is off (the cue),
     *  and, on a main receiver, the receiver timing its holds. */
    hold_for?: string | null;
    hold_choices?: { entity_id: string; name: string }[];
    hold_suggested?: string | null;
    hold_likely?: boolean;
    /** Its pill shows the stopwatch: it is, or could be, a hold receiver. */
    hold_candidate?: boolean;
    hold_ear?: string | null;
    /** The grey hint: an ESPHome receiver with no hold receiver on its
     *  board (hold_ear.py). */
    hold_hint?: boolean;
}

// ---------------------------------------------------------------------------
// Signal Monitor (unknown devices)
// ---------------------------------------------------------------------------

export type SignalSourceId = "sniffed" | "manual" | "plucked" | "echo";

// The Mirror's synthetic catalog device (v0.6.6). Rows under this
// fingerprint are send-audit entries, rendered by the Mirror tab and
// filtered out of the Sniffer's live feed.
export const MIRROR_DEVICE_FP = "hair-mirror";

// Fingerprint prefix of the Mirror's unknown-send rows (foreign send,
// never heard, no code). Mirrors MIRROR_UNKNOWN_SEND_FP_PREFIX in
// const.py; the Mirror tab detects these rows by prefix to render the
// explanatory hint in place of the normal sub-line.
export const MIRROR_UNKNOWN_FP_PREFIX = "mirror-unknown::";

export interface UnknownSignal {
    // Stable per-signal identity. The fingerprint is NOT unique on a remote
    // (two distinct commands can share an S/L pattern), so all per-signal
    // operations and the row key use this id. Triggers key on
    // (fingerprint, byte_hash) since v0.5.8; see triggerMatchesSignal().
    id: string;
    fingerprint: string;
    byte_hash?: string | null;
    protocol: string | null;
    code: string | null;
    raw_timings: number[];
    frequency: number;
    /** Radio rows only (RF hear round 1): the medium and the carrier in
     *  Hz; an infrared row carries neither. */
    medium?: Medium;
    rf_frequency_hz?: number | null;
    /** Where the frequency came from: signal, receiver, window, user or
     *  assumed (RF send round, the editor's source line). */
    rf_frequency_source?: string | null;
    /** Radio rows only (decoder round 2): the family the server read from
     *  the frame, or null when no shown family fits (rf-family-label.ts).
     *  Infrared rows carry no key. */
    rf_family?: RfFamily | null;
    /** The rolling family this row reads as ("keeloq", "somfy_rts"), or
     *  null. HAIR never sends a rolling code it heard, so such a row cannot be a
     *  device command. Infrared rows carry no key. */
    rf_rolling?: "keeloq" | "somfy_rts" | null;
    /** True on every row of a card whose every press is different.
     *  Absent otherwise. */
    rf_suspected?: boolean;
    /** True on a row of a card whose buttons were recognized that no rule
     *  names and that was heard once: kept, and not shown. */
    rf_unnamed?: boolean;
    /** The row's code was heard on two presses: its remote repeats it. */
    pressed_again?: boolean;
    /** Radio rows only: the row's name where its family names its rows
     *  ("Channel 1 · Up"), as name keys (rolling-channel.ts), or null. */
    rf_row_name?: import("./rolling-channel.js").RowName | null;
    rf_frame_gap_us?: number | null;
    rf_frame_gap_source?: string | null;
    /** How many agreeing frames one press carried (RF hear round 1);
     *  seeds a radio row's send count (send review F5). */
    rf_repeats_observed?: number | null;
    hit_count: number;
    first_seen: string;
    last_seen: string;
    sl_pattern?: string | null;
    source?: SignalSourceId;
    alias?: string;
    plucked_command_name?: string | null;
    // Decoded protocol identity, populated when the signal matches a known
    // protocol (NEC today). Mirrors the same fields on IRCommand. Optional
    // because non-decoded signals leave them null.
    decoded_protocol?: string | null;
    decoded_address?: number | null;
    decoded_command?: number | null;
    decoded_fingerprint?: string | null;
    decoded_extras?: Record<string, number> | null;
    // User-tunable TX knobs (mirror IRCommand) plus the capture-side ditto
    // observation surfaced as an editor hint.
    repeat_count?: number;
    send_count?: number;
    // Start-to-start spacing between whole-frame repeats (GH #151).
    // Null or absent means the signal has never been tuned and stays
    // on today's send path.
    send_spacing_ms?: number | null;
    // The planned block, in microseconds, the spacing was set against
    // (review M1). Absent on an older signal.
    send_spacing_block_us?: number | null;
    // Send the captured Pronto verbatim instead of re-encoding from the
    // decoded identity (Highlights, GH #78). The third knob of the same
    // kind: set here, carried onto the command at assign, into a wig at
    // export. A user decision that survives re-capture.
    /** The server's frame-coverage verdict (GH #134). False means the
     *  decode does not describe the whole signal, so the row transmits
     *  its stored bytes; absent means not judged, and is trusted. */
    decode_covers?: boolean | null;
    /** The copyable form of the code (GH #144): the same bytes with
     *  the real 50ms terminator the stored form leaves off. Derived by
     *  the server on every payload, never stored. Absent for a
     *  non-Pronto row or a code that will not parse, and callers fall
     *  back to `code`. */
    code_export?: string | null;
    tx_force_raw?: boolean;
    observed_repeat_count?: number;
    // Derived at serialization, never stored, and present ONLY when this
    // capture's repeat frames disagree with each other (fitting
    // integrity R1). The assign dialog says so inline.
    repeats_disagree?: RepeatVote;
    // Assignment provenance (dots polish, v0.5.7; structured payloads for
    // the assigned popover, v0.6.6). Number of HAIR device commands whose
    // identity matches this signal, plus one structured entry per match:
    // names render the popover rows, ids drive click-through navigation
    // to the device card.
    assignment_count?: number;
    assigned_to?: SignalAssignment[];
    // The Mirror (v0.6.6, source "echo" rows only). echo_source is the
    // provenance display string "<label> -- via <friendly emitters>";
    // heard_by lists the receiver entity_ids that echoed the LAST send
    // (empty = sent, not heard).
    echo_source?: string | null;
    heard_by?: string[] | null;
    // Catalog rows (the Mirror's heard rows, 1.7): the receivers that
    // heard the row's most recent press. Absent until it is next heard.
    last_heard_by?: string[] | null;
}

// One catalog-signal-to-HAIR-command assignment link (v0.6.6, assigned
// popover). Serialized by websocket_api._assignment_index.
export interface SignalAssignment {
    device_id: string;
    device_name: string;
    command_id: string;
    command_name: string;
}

export interface UnknownDeviceSummary {
    id: string;
    fingerprint: string;
    protocol: string | null;
    device_address: string | null;
    label: string | null;
    signal_count: number;
    hit_count: number;
    first_seen: string;
    last_seen: string;
    dismissed: boolean;
    source?: SignalSourceId;
    order?: number;
    vendor_entity_id?: string | null;
    appliance?: string | null;
    // The HAIR objects this remote feeds (v0.7.0; combined device+
    // remote kind tagging added signpost 3, Track 2 item 0.1): stored
    // promote link(s) plus per-signal assignment targets, resolved
    // live by id. See LinkedEntry.
    linked_devices?: LinkedEntry[];
    // Cold Cuts (v0.8.8): the matrix-clip provenance stamp. Non-null
    // only for remotes clipped open (include_matrix) from a matrix
    // wig; drives the adopt signpost.
    source_wig?: { filename: string; cells_hash: string } | null;
    // Resolved live against the closet, list call only and only for
    // stamped remotes: filename intact, renamed (cells hash still
    // matches a closet wig), or honestly gone.
    source_wig_state?: "present" | "renamed" | "gone";
    // The wig's CURRENT filename; present/renamed only.
    source_wig_filename?: string;
    /** Radio remotes only (RF hear round 1): the medium, and the carrier
     *  of the most recently heard signal that has one. */
    medium?: Medium;
    rf_frequency_hz?: number | null;
    /** Its radio rows are on more than one band ("Mixed bands"). */
    rf_mixed?: boolean;
    /** A rolling remote's card: its family, address and
     *  pairing. Null or absent for any other card. */
    rolling?: RollingCardInfo | null;
    /** Radio cards only: "suspected" when every press of the remote is a
     *  different code; "none", null or absent otherwise. */
    rolling_state?: string | null;
    /** Radio cards only: Recognize Remote recognized its buttons. */
    rf_recognized?: boolean;
    /** Radio cards only: a recognized card whose buttons stopped being
     *  recognized; its line shows again. */
    recognize_again?: boolean;
    /** Radio cards only: the x closed the card's "keeps changing" line. */
    rolling_notice_dismissed?: boolean;
    /** Radio cards only: where a Recognize Remote session on the card
     *  stands, and its last result. */
    recognize?: import("./recognize-line.js").RecognizeState | null;
}

/** What a Sniffer card says about its rolling remote. Never a counter. */
export interface RollingCardInfo {
    family: string;
    family_name: string;
    /** The remote's address: what is paired. */
    remote: string;
    paired: boolean;
    pairing: {
        name: string;
        learned_at: string;
        refused: number;
        last_refused: string | null;
        out_of_step: boolean;
    } | null;
}

export interface UnknownDevice {
    id: string;
    fingerprint: string;
    protocol: string | null;
    device_address: string | null;
    label: string | null;
    signals: UnknownSignal[];
    hit_count: number;
    first_seen: string;
    last_seen: string;
    dismissed: boolean;
    source?: SignalSourceId;
    order?: number;
    vendor_entity_id?: string | null;
    appliance?: string | null;
    rolling?: RollingCardInfo | null;
    /** Radio cards only: "suspected" when every press of the remote is a
     *  different code; "none", null or absent otherwise. */
    rolling_state?: string | null;
    /** Radio cards only: Recognize Remote recognized its buttons. */
    rf_recognized?: boolean;
    /** Radio cards only: a recognized card whose buttons stopped being
     *  recognized; its line shows again. */
    recognize_again?: boolean;
    /** Radio cards only: the x closed the card's "keeps changing" line. */
    rolling_notice_dismissed?: boolean;
    /** Radio cards only: where a Recognize Remote session on the card
     *  stands, and its last result. */
    recognize?: import("./recognize-line.js").RecognizeState | null;
}

// ---------------------------------------------------------------------------
// Plucker (vendor code import)
// ---------------------------------------------------------------------------

export interface PluckBlaster {
    entity_id: string;
    name: string;
}

export interface PluckVendor {
    integration: string;
    name: string;
    appliance_label?: string | null;
    appliance_help?: string | null;
    blasters: PluckBlaster[];
}

/**
 * One pluckable SOURCE and where it stands (hair/pluck/stores/list).
 *
 * Not a list of what can be plucked now -- ``PluckVendor`` and
 * ``LearnedStore`` are that. This is what the install could EVER pluck,
 * which is the question the empty Plucker tab answers, and the two
 * being conflated is what hid the tab from the people it was built for.
 *
 * COLLAPSED PER INTEGRATION. Tuya Local is registered under both
 * mechanisms and is one source with two ways in, not two sources, so
 * ``mechanisms`` is a list and ``ready`` is keyed by mechanism --
 * carrying only the mechanisms that source actually has (Broadlink is
 * storage-only, so its ``ready`` has one key).
 *
 * A source with ``loaded`` false is not installed here at all, and
 * still lists: the empty card doubles as the feature's shop window.
 */
export interface PluckSource {
    integration: string;
    name: string;
    mechanisms: string[];
    loaded: boolean;
    ready: Record<string, boolean>;
}

/**
 * One discovered learned-code store (hair/pluck/stores/list).
 *
 * ``friendly_name`` is already resolved server-side from the config
 * entry and, for Broadlink, the device registry, so the panel never has
 * to show a MAC. ``error`` is null, or the receipt for a store that
 * would not parse: such a store still renders a card, it just cannot be
 * plucked.
 */
export interface LearnedStore {
    store_id: string;
    integration: string;
    friendly_name: string;
    subdevices: number;
    codes: number;
    ir_codes: number;
    rf_codes: number;
    error: string | null;
    /** One entry per sub-device (Plucker ghosts, 1.5.0). Absent on a
     *  server older than that; empty when ``error`` is set. */
    remotes?: LearnedStoreRemote[];
}

/**
 * One sub-device of a learned-code store (hair/pluck/stores/list).
 *
 * ``device_id`` is the plucked remote for this (integration, store,
 * sub-device), found by that key and never by label, or null when there
 * is none: null is what makes it a ghost on the Plucker tab.
 */
export interface LearnedStoreRemote {
    subdevice: string;
    /** What a pluck names the remote: "<store>: <sub-device>", or the
     *  store's name alone for a flat code list. */
    label: string;
    codes: number;
    ir_codes: number;
    rf_codes: number;
    pluckable: boolean;
    reason: "empty" | "radio_only" | null;
    device_id: string | null;
}

/**
 * The landing numbers (hair/pluck/stores/import).
 *
 * Every clause the landing sentence can print has a counter here, and
 * every zero-count clause is omitted when it is rendered.
 */
export interface LearnedStoreImport {
    remotes: number;
    signals: number;
    washed: number;
    kept_raw: number;
    toggle_pairs: number;
    rf_receipted: number;
    no_timings: number;
    already_present: number;
    /** Radio codes landed as radio rows (they are counted in ``signals``
     *  too), and how many of those are rolling: kept, never sent. Absent
     *  on a server that sets radio aside. ``rf_receipted`` is then radio
     *  that didn't read. */
    rf_imported?: number;
    rf_rolling?: number;
    /** The remote(s) this import touched (1.5.0), so the panel can put
     *  a new one at the top. Absent on an older server. */
    device_ids?: string[];
}

/** The record behind a plucked store's row on the Devices tab. */
export interface PluckedStoreRecord {
    id: string;
    integration: string;
    store_id: string;
    friendly_name: string;
    kind: string;
    first_plucked?: string | null;
    last_plucked?: string | null;
}

export interface PluckedSignalPreview {
    code: string | null;
    protocol: string | null;
    frequency: number;
    raw_timings: number[];
    fingerprint: string;
    byte_hash?: string | null;
    decoded_protocol?: string | null;
    decoded_address?: number | null;
    decoded_command?: number | null;
    decoded_fingerprint?: string | null;
    decoded_extras?: Record<string, number> | null;
    plucked_command_name: string;
    suggested_alias: string;
}

export interface PluckRunResult {
    signals?: PluckedSignalPreview[];
    error?: string;
    message?: string;
}

/**
 * Result of validating a pasted Pronto code (hair/clip/validate-pronto).
 * Mirrors ProntoValidationResult in pronto_validator.py.
 */
/** What ``hair/send_spacing_info`` answers with (GH #151).
 *
 * Every number here is computed by the same backend functions the save
 * doors and the send path use, so the editor never has to reimplement
 * an estimate or a cap and then disagree with the server about it. */
export interface SendSpacingInfo {
    /** The stored value, echoed back. Null on an old row. */
    send_spacing_ms: number | null;
    /** The value the send uses for the block it sends today. Differs
     *  from the value asked about only when the request asked for a
     *  restate and that value no longer fits the code: its length moved
     *  since the number was worked out, or the gap was shorter than the
     *  code itself. */
    effective_ms: number | null;
    /** True when effective_ms differs from the stored value. */
    restated: boolean;
    /** What this code's repeats are spaced at today, near enough to
     *  show: the number the box is filled with when it is empty. */
    estimate_ms: number | null;
    min_ms: number;
    max_ms: number;
    /** The stripped block's own length. Null when no code was given. */
    block_ms: number | null;
    /** The same, exact: the length the box's number belongs to once it
     *  has been read for this code. */
    block_us: number | null;
    /** Real air time for the count and the value being shown. */
    air_ms: number | null;
    air_limit_ms: number;
    /** True when the code is longer than the spacing asked for, so the
     *  silence floor decides the gap instead of the number. */
    floor_hit: boolean;
    /** Present only when the request named a device. */
    emitters: Array<{
        entity_id: string;
        name: string;
        capability: "exact" | "incapable";
    }>;
}

export interface ProntoValidation {
    valid: boolean;
    errors: string[];
    warnings: string[];
    frequency_khz: number | null;
    burst_pair_count: number | null;
    normalized: string;
    recognized_protocol?: string | null;
    /** Present only when the paste was a code in another format (a Tuya
     *  or Broadlink base64 code, a Global Cache sendir command, a Tasmota
     *  code) that the server read into Pronto; ``normalized`` is then that
     *  Pronto. Absent for every Pronto paste. */
    source_format?: PasteSource;
    /** A refused paste that a known repair could read: the repair's id.
     *  The editor offers it; asking again with that id applies it. */
    repair_offer?: string;
    /** Present with ``source_format`` when the code was read through a
     *  repair the person accepted: that repair's id. */
    repaired?: string;
    /** Which medium the text is (``paste_medium``), whatever this door
     *  made of it: the add window shows the radio editor for "rf". */
    medium?: PasteMedium;
    /** For raw timings ("either"): the kind the add window shows first. */
    guess?: "ir" | "rf";
}

/** Which medium a pasted text is: a list of timings is "either". */
export type PasteMedium = "ir" | "rf" | "either" | null;

/** The formats the paste box converts into Pronto. */
export type PasteSource =
    | "tuya"
    | "broadlink"
    | "globalcache"
    | "tasmota"
    | "tasmota_raw"
    | "timings";

/** One heard row on the Mirror (hair/mirror/heard): a catalog row a
 *  trigger answers to, with its trigger and the Remote it sits on. */
export interface MirrorHeardRow {
    device_id: string;
    device_label: string | null;
    signal: UnknownSignal;
    trigger_id: string;
    trigger_name: string;
    trigger_ids: string[];
    /** null is the HAIR Triggers drawer. */
    remote_id: string | null;
    remote_name: string;
}

export interface UnknownSignalEvent {
    device_id: string;
    device_fingerprint: string;
    signal_id: string;
    signal_fingerprint: string;
    protocol: string | null;
    code: string | null;
    hit_count: number;
    device_hit_count: number;
    /** The receiver that heard the press; null on the legacy ESPHome
     *  bridge and on HAIR's own Mirror rows. */
    receiver_entity_id?: string | null;
    /** A radio hit only: the row's carrier and its source after the hit
     *  (N15), so the Sniffer's band cell follows a better source. */
    medium?: Medium;
    rf_frequency_hz?: number | null;
    rf_frequency_source?: string | null;
    /** Radio rows only (decoder round 2): the family the server read from
     *  the frame, or null when no shown family fits (rf-family-label.ts).
     *  Infrared rows carry no key. */
    rf_family?: RfFamily | null;
    /** A code no rule names on a card whose buttons were recognized: kept,
     *  and not shown. */
    rf_unnamed?: boolean;
}

// ---------------------------------------------------------------------------
// Signal Action results
// ---------------------------------------------------------------------------

export interface AssignResult {
    assigned: boolean;
    command_id?: string;
    device_id?: string;
}

export interface TestSignalResult {
    sent: boolean;
    /** Radio rows (RF send round): the Hz that went on the air, and
     *  whether it was the transmitter's own fixed frequency rather than
     *  the row's. */
    frequency_hz?: number;
    substituted?: boolean;
}

export interface DeleteSignalResult {
    deleted: boolean;
    device_removed: boolean;
}

export interface SignalRemovedEvent {
    device_id: string;
    signal_id: string;
    device_removed: boolean;
}

/**
 * Fired (rate-limited) when a signal arrives from a remote whose device
 * fingerprint is in the persisted dismiss set. Drives the Sniffer's
 * Show Dismissed button glow + dot indicator. The signal itself is NOT
 * stored or shown in the live feed -- this event is informational only.
 */
export interface DismissActivityEvent {
    device_fingerprint: string;
}

// ---------------------------------------------------------------------------
// Triggers
// ---------------------------------------------------------------------------

export interface IRTrigger {
    id: string;
    name: string;
    /** Its Button entity, whose last event the Held mark reads
     *  (hair/triggers; press_history.py). */
    button_entity_id?: string | null;
    signal_fingerprint: string;
    /** "rf" on a radio trigger; absent on infrared (RF hear round 1). */
    medium?: Medium;
    protocol: string | null;
    /** Radio rows only (decoder round 2): the family the server read from
     *  the frame, or null when no shown family fits (rf-family-label.ts).
     *  Infrared rows carry no key. */
    rf_family?: RfFamily | null;
    /** Radio rows only: the diamonds, S and L over the frame's body, by
     *  the fingerprint's own rule. Derived at read time, never stored. */
    sl_pattern?: string | null;
    code: string | null;
    min_hits: number;
    enabled: boolean;
    source_device_id: string | null;
    source_command_id: string | null;
    created_at: string;
    updated_at: string;
    // Receiver scope (location-aware triggers, v0.5.7). Empty = any receiver.
    receiver_entity_ids: string[];
    // A drawer trigger's receivers that Home Assistant no longer has
    // (receiver-scope.ts). Empty on a Remote's triggers, which hear
    // through the Remote's scope; absent reads as none.
    receiver_ids_gone?: string[];
    // Byte-level identity (v0.5.8). null/absent = legacy trigger, matches
    // any byte_hash on the fingerprint. Set = fires only on its button.
    byte_hash?: string | null;
    // Decoded protocol identity (v0.5.8 unified identity). The strongest
    // identity tier; jitter-immune, so it survives the S/L fingerprint
    // flipping on boundary protocols (Sony). null/absent = not decoded.
    decoded_fingerprint?: string | null;
    // List position for the automation-editor dropdown (device_trigger.py)
    // and the drawer's own drag reorder (Trigger Remotes signpost 1).
    // null/absent = not yet assigned; the backend's load-time backfill
    // fills it from list position, so this should only read null for a
    // trigger the frontend itself just optimistically constructed before
    // the create round-trip returns.
    order?: number | null;
    // Owning remote (Add Popups signpost 2, Track 1B backend field;
    // this frontend declaration was added in Track 5). null/absent =
    // the HAIR Triggers drawer. See models.py's IRTrigger.trigger_remote_id
    // for the full field doc -- this mirrors it, not a fresh concept.
    trigger_remote_id?: string | null;
    // Which door minted this trigger (Add Popups signpost 2, Track 3
    // backend field; declared here in signpost 4, Track M). The panel
    // reads exactly one value: "matrix" earns the cold-blue STATE chip
    // on the row, the same chip a device's matrix-sourced command wears
    // for the same reason. Every other value, and null, render nothing.
    origin?: string | null;
    // Alias history (device_trigger.py rename tolerance). Not rendered by
    // the panel; carried here only so the frontend type mirrors the
    // backend's to_dict() shape in full.
    alias_history?: string[];
    // Cumulative fire count and last-fire timestamp (Track B "aliveness"
    // fact -- ir-trigger-row.ts). fire_count increments once per
    // CONFIRMED fire (the min_hits chain completing), not once per raw
    // hit. last_fired_at is an ISO timestamp, or null if the trigger has
    // never fired since this field existed.
    fire_count: number;
    last_fired_at: string | null;
}

/**
 * Whether a trigger belongs to a catalog signal / command row (v0.5.8
 * unified identity).
 *
 * Tiered rule, mirroring the backend's SignalIdentity: the highest
 * identity tier BOTH sides carry decides -- decoded fingerprint, then
 * byte_hash, then the S/L fingerprint. A tier only one side carries is
 * skipped; a decided-tier mismatch is final (no fallthrough). Notably
 * there is NO fingerprint-equality precondition anymore: a Sony row whose
 * coarse fingerprint flipped across the classification boundary still
 * shows its trigger via byte_hash. Sub-threshold sibling rows (shared
 * fingerprint, different hashes) stay separated exactly as before, which
 * keeps the yellow dot, the trigger popover, and the editor from
 * attributing one button's triggers to its siblings.
 */
export function triggerMatchesSignal(
    trigger: IRTrigger,
    signal: {
        fingerprint: string;
        byte_hash?: string | null;
        decoded_fingerprint?: string | null;
    },
): boolean {
    const tDec = trigger.decoded_fingerprint ?? null;
    const sDec = signal.decoded_fingerprint ?? null;
    if (tDec !== null && sDec !== null) return tDec === sDec;
    const tBh = trigger.byte_hash ?? null;
    const sBh = signal.byte_hash ?? null;
    if (tBh !== null && sBh !== null) return tBh === sBh;
    return trigger.signal_fingerprint === signal.fingerprint;
}

/** The HAIR Triggers drawer's identity (Track B header: rename-in-place
 *  + exit-to-entity). ha_device_id is null until the first trigger's
 *  event entity registers the device (empty-state case). */
export interface TriggerDrawerInfo {
    name: string;
    ha_device_id: string | null;
}

export interface TriggerFiredEvent {
    // Absent on a real fire; "state_heard" when a matrix Remote heard
    // one of its lattice states (signpost 4, Track M). The push rides
    // the trigger subscription rather than a second subscribe command,
    // so every consumer discriminates on this.
    kind?: "state_heard";
    trigger_id: string;
    trigger_name: string;
    hit_count: number;
    /** The trigger's stored fire_count AFTER this fire (issue 125).
     * Assign it; never add to it. ``timestamp`` is the same instant
     * the row's last_fired_at was stamped with, so the two facts the
     * aliveness line renders both ride this one push. */
    fire_count: number;
    protocol: string | null;
    code: string | null;
    source_remote: string | null;
    timestamp: string;
    // Location-aware fields (v0.5.7). Null for legacy captures or a receiver
    // whose device has no HA area assignment.
    receiver_entity_id: string | null;
    receiver_area_id: string | null;
    receiver_area_name: string | null;
}

/**
 * Fired when a signal's assignment set changes (assign, or a device command
 * referencing it is added/removed). Lets the Sniffer/Clipper/Plucker refresh
 * the green Assign badge and yellow trigger dot on other browser tabs.
 */
export interface SignalUpdatedEvent {
    signal_fingerprint: string;
}

/**
 * Tangles (the detangle surface, PR #129): every open comb finding on
 * one device as a row a repair surface can act on. Rows are DERIVED on
 * every ``hair/device/tangles`` call and never stored -- there is no
 * tangle record to migrate or refresh, the next call just combs
 * different bytes and reaches a different answer.
 */

export interface TangleTarget {
    kind: "cell" | "command";
    key: string;
    command_id?: string;
    coordinates?:
        | { mode: string; fan: string; swing: string; temp: string }
        | { power: "on" | "off" };
}

/** One comb Finding, worst-first, as attached to a TangleRow. */
export interface TangleFinding {
    check: string;
    keys: string[];
    params: Record<string, unknown>;
    [key: string]: unknown;
}

/** A cell whose current bytes already read as what a flagged cell
 * needs -- found by donor search, nothing built or inferred. */
export interface TangleDonor {
    key: string;
    coordinates: Record<string, string>;
    pronto: string;
    digest: string;
    reasoning: Record<string, unknown>;
}

/** ``pre_read``'s answer: a candidate's bytes read and compared
 * against a target's own label under the lattice's voted field map.
 * ``matches`` stays null when nothing was comparable -- never invented
 * as false. */
export interface CandidateVerdict {
    reads_as: Record<string, unknown> | null;
    claims: Record<string, unknown> | null;
    raw_read: Record<string, unknown> | null;
    raw_expected: Record<string, unknown> | null;
    mismatches: string[];
    matches: boolean | null;
    protocol: string | null;
    declined: string | null;
    integrity: Record<string, unknown> | null;
    frame_vote: Record<string, unknown> | null;
    decoded: boolean;
}

/** A KEEP outcome (hair/device/tangle/keep): the finding stays
 * truthfully flagged in the comb, but this row leaves the open
 * worklist until its bytes or map version change. */
export interface TangleAttestation {
    key: string;
    target: string;
    digest: string;
    map_id: string;
    map_version: number | string;
    tested: boolean;
    note?: string | null;
    timestamp: string;
}

export interface TangleRow {
    id: string;
    target: TangleTarget;
    classes: string[];
    findings: TangleFinding[];
    pronto: string;
    digest: string;
    has_donor: boolean;
    donor: TangleDonor | null;
    donor_abstain: string | null;
    verdict: CandidateVerdict | null;
    /** Present only on rows already answered by KEEP -- these live in
     * ``TangleListing.attested``, not ``TangleListing.rows``. */
    attested?: TangleAttestation | null;
    /** The server's tangles.is_unusual for this open row (GH #177):
     * every class is in ``TangleListing.unusual_classes`` and HAIR has
     * no candidate for it. Set on ``rows`` only. */
    unusual?: boolean;
}

export interface TangleCluster {
    id: string;
    rule:
        | "same-shift"
        | "same-reading"
        | "identical-bytes"
        | "same-field"
        | "singleton";
    cause: string;
    mechanic: "donor" | "witness" | "recapture";
    check: string;
    field: string | null;
    members: string[];
    size: number;
    detail: Record<string, unknown>;
}

export interface TangleListing {
    rows: TangleRow[];
    clusters: TangleCluster[];
    /** Comb ADVISORY findings -- these never become rows. */
    advisories: TangleFinding[];
    attested: TangleRow[];
    matrix: boolean;
    coverage: Record<string, unknown>;
    protocol: string | null;
    field_tier: "read" | "protocol-unmapped" | "no-lattice";
    candidate_sources: ("donor" | "capture" | "paste")[];
    /** tangles.UNUSUAL_CLASSES, served so the list lives in one place.
     * Bucketing reads each row's ``unusual`` flag; this is the list
     * behind it, for anything that needs to name the classes. */
    unusual_classes?: string[];
}

/** What every mutating tangle command reports under ``wig``: whether
 * completing this step wrote a new version of the device's source wig
 * through the existing successor machinery. "Your wig has been
 * updated." renders only when ``written`` is true. */
export interface TangleWriteThrough {
    written: boolean;
    reason?: string;
    filename?: string;
    wig_id?: string;
    replaced?: string;
}

/** The whole desired shape ``hair/devices/matrix-thin`` takes
 * (thinning-plan.md 2). Built by ``matrix-thin.ts``'s thinPayload. */
export interface MatrixThinShape {
    keep_on: boolean;
    lattices: Array<{
        axis: string | null;
        key: string | null;
        modes: Array<{
            mode: string;
            fans: string[] | null;
            swings: string[] | null;
            temps: number[] | null;
        }>;
    }>;
}

/** What the thinning door answers: the record it wrote, the repairs'
 * write-through result, and the full device to reload from. */
export interface MatrixThinResult {
    thinned: Record<string, unknown>;
    wig: TangleWriteThrough;
    device: IRDevice;
}

export interface TangleCaptureEvent {
    type: "tangle_capture";
    pronto: string;
    decoded: boolean;
    protocol: string | null;
    receiver: string | null;
    repeats_disagree?: Record<string, unknown>;
    verdict: CandidateVerdict;
    /** Echoed back only when the arming call carried a target. */
    target?: string;
}

export interface TangleListenTimeoutEvent {
    type: "tangle_listen_timeout";
}

export type TangleListenEvent =
    | TangleCaptureEvent
    | TangleListenTimeoutEvent
    | ReceiverArmFailedEvent;

export interface TangleApplyResult {
    applied: true;
    target: string;
    provenance: Record<string, unknown>;
    verdict: CandidateVerdict;
    wig: TangleWriteThrough;
}

export interface TangleRevertResult {
    reverted: true;
    target: string;
    was: Record<string, unknown>;
    wig: TangleWriteThrough;
}

export interface TangleBatchCandidate {
    pronto: string;
    digest: string;
    origin: "capture" | "donor" | "paste" | "synthesized";
    verdict: CandidateVerdict;
    [key: string]: unknown;
}

/** ``hair/device/tangle/plan``'s answer: a candidate for every member
 * of one cluster, and the deterministic proof sample the UI can say
 * it will air-test before anything is written. Pure read. */
export interface TangleBatchPlan {
    cluster: string;
    candidates: Record<string, TangleBatchCandidate>;
    sample: string[];
    declined: Record<string, string>;
    refused: string | null;
    witness: {
        digest: string;
        field: string;
        value: unknown;
        reads_as: unknown;
    } | null;
}

export interface TangleApplyBatchResult {
    applied: number;
    run: string;
    cluster: string;
    air_tested: string[];
    declined: Record<string, string>;
    wig: TangleWriteThrough;
}

export interface TangleRevertRunResult {
    reverted: number;
    run: string;
    wig: TangleWriteThrough;
}

export interface TangleKeepResult {
    attested: true;
    target: string;
    record: Record<string, unknown>;
    /** Every row this call answered, and the record written for each
     * (issue 23). ``target`` and ``record`` are the first of these and
     * stay for callers that only ever send one. */
    targets: string[];
    records: Record<string, unknown>[];
    wig: TangleWriteThrough;
}

/** hair/device/tangle/test-send's result (owner-ruled 2026-08-27 to
 * match sendCommand/matrixSend's shape exactly, after the SEND-button
 * reuse finding: the button's .send contract needs `heard` to choose
 * between SENT and SENT . HEARD, and every other send command already
 * reports it this way). */
export interface TangleTestSendResult {
    sent: boolean;
    heard: boolean;
    receiver: string | null;
    emitters: string[];
}
