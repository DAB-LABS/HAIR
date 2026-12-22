/**
 * Recognize Remote, on a Sniffer card whose code keeps changing: what
 * the card's line shows, the strip of tiles during a session, and how
 * the card's rows are drawn. Pure, for the node tests; ir-signal-monitor
 * draws what these return.
 *
 * The line:
 * - closed: "Changing codes detected. This remote has [n] buttons that
 *   send signals.", the Recognize button (waiting for a number) and the
 *   x that closes the line;
 * - unread: the same mark on a card filed by pulse count alone, whose
 *   codes no format reads: one sentence saying so and the same x, with
 *   no Recognize button (a session needs a format to read);
 * - strip: a session, or its recognized result: the instruction, Cancel
 *   (or the x once done) and a row of tiles, one per button
 *   (``recognizeStrip``);
 * - not_recognized: the result and the x, which clears the result only;
 * - timed_out: the session ended with no press for two minutes, with the
 *   Recognize button (the same number again) and the same x;
 * - none: no line.
 *
 * A session runs on the kind's card, the one whose code keeps changing.
 * A recognized result belongs to the remote's own card (``card_id``): the
 * strip shows there, with the x, and the panel opens that card
 * (``cardToOpen``).
 *
 * The rows: a code heard once on such a card ("held") shows only its
 * trash. A recognized button's row (an ``RFL:`` identity) shows its
 * name, Trigger, the pencil and the trash, never Assign or Test: it is
 * heard, never sent.
 */

/** Presses of each button in each round (``RECOGNIZE_PRESSES``). */
export const RECOGNIZE_PRESSES = 4;

/** The most buttons a session asks for (``RECOGNIZE_MAX_BUTTONS``). */
export const RECOGNIZE_MAX_BUTTONS = 10;

/** More tiles than this shrink to one line, with no chevrons and no
 *  return mark. */
export const RECOGNIZE_ROW_TILES = 8;

/** The identity prefix of a press a recognized button names. */
const LEARNED_PREFIX = "RFL:";

export interface RecognizeResult {
    status: "recognized" | "not_recognized" | "timed_out";
    recognized?: number[];
    failed?: number[];
    /** Button number ("1", "2", ...) to the identity its row carries. */
    fingerprints?: Record<string, string>;
    /** The card's old buttons had names that triggers were made from:
     *  the same names keep them. */
    keep_names?: boolean;
    /** The card the result belongs to: for a recognized remote, its own
     *  card. */
    card_id?: string;
}

/** A card's session, as ``hair/rf/recognize/state`` and the
 *  ``hair_recognize_updated`` event give it. */
export interface RecognizeState {
    active: boolean;
    round: 1 | 2 | "retry" | null;
    /** 1-based button being asked for. */
    button: number | null;
    buttons: number | null;
    presses: number;
    /** The number of buttons last picked for the card, kept while
     *  Home Assistant runs. */
    count?: number | null;
    result: RecognizeResult | null;
}

/** What of a card the line reads. */
export interface RecognizeCard {
    /** The card's key: a pulse-count key (``DEV:RF:<edges>:h<n>``)
     *  marks a card whose codes no format reads. */
    fingerprint?: string | null;
    dismissed?: boolean;
    rolling_state?: string | null;
    rolling_notice_dismissed?: boolean;
}

export type LineKind =
    | "none" | "closed" | "unread" | "strip" | "not_recognized" | "timed_out";

export interface LineView {
    kind: LineKind;
    /** The words of a one-line result, as a locale key and its parameters. */
    text: { key: string; params: Record<string, string> } | null;
    /** The Recognize button shows. */
    canStart: boolean;
}

const NONE: LineView = { kind: "none", text: null, canStart: false };
const CLOSED: LineView = { kind: "closed", text: null, canStart: true };
const UNREAD: LineView = {
    kind: "unread", text: { key: "recognize.unread_format", params: {} }, canStart: false,
};

/** A card keyed by its codes' pulse count alone (``rf_format.
 *  is_pulse_count_key``): no format reads its codes. */
export function isPulseCountKey(key: string | null | undefined): boolean {
    return typeof key === "string" && /^DEV:RF:\d+:h\d+$/.test(key);
}
const STRIP: LineView = { kind: "strip", text: null, canStart: false };

/** The line a card shows. A session wins over everything, then a
 *  result, then the closed line on a marked card. A recognized remote's
 *  own card is never marked: it shows only its result. */
export function recognizeLine(
    card: RecognizeCard | null | undefined,
    state: RecognizeState | null | undefined,
): LineView {
    if (!card || card.dismissed) return NONE;
    if (state?.active) return STRIP;
    const result = state?.result;
    if (result?.status === "recognized") return STRIP;
    if (result?.status === "not_recognized") {
        return { ...NONE, kind: "not_recognized", text: { key: "recognize.not_recognized", params: {} } };
    }
    if (result?.status === "timed_out") {
        return {
            kind: "timed_out", text: { key: "recognize.timed_out", params: {} }, canStart: true,
        };
    }
    if (card.rolling_notice_dismissed) return NONE;
    if (card.rolling_state !== "suspected") return NONE;
    return isPulseCountKey(card.fingerprint) ? UNREAD : CLOSED;
}

/** The card the panel opens when a session's state arrives: the
 *  recognized remote's own card, once, when its result first shows. */
export function cardToOpen(
    state: RecognizeState | null | undefined,
    before: RecognizeState | null | undefined,
): string | null {
    const result = state?.result;
    if (!state || state.active || result?.status !== "recognized" || !result.card_id) {
        return null;
    }
    if (before && !before.active && before.result?.status === "recognized") return null;
    return result.card_id;
}

/** One tile of the strip: a button and its two rows of dots. */
export interface TileView {
    /** The button's number, from 1. */
    n: number;
    /** Dots filled in the top row (the first time round), 0 to 4. */
    top: number;
    /** Dots filled in the bottom row (the second time round), 0 to 4. */
    bottom: number;
    /** The bottom row is dim: the first time round is still going. */
    bottomFaint: boolean;
    /** active (glows), wait (dimmed, not reached yet) or done. */
    state: "active" | "wait" | "done";
    /** ok: recognized; bad: asked again or not recognized. */
    mark: "ok" | "bad" | null;
}

export interface StripView {
    instruction: { key: string; params: Record<string, string> };
    tiles: TileView[];
    /** The session is over and recognized: the x instead of Cancel. */
    done: boolean;
    cancel: boolean;
    /** A faint chevron between tiles, and the return mark after them. */
    chevrons: boolean;
    returnMark: boolean;
    /** The return mark is blue: the first time round has just ended. */
    returnLit: boolean;
    /** More than ``RECOGNIZE_ROW_TILES`` tiles: they shrink to one line. */
    many: boolean;
    /** The row marks at the left, "1st" and "2nd". */
    firstMark: "full" | "soft";
    secondMark: "full" | "dim";
}

const clamp = (n: number | null | undefined): number =>
    Math.max(0, Math.min(RECOGNIZE_PRESSES, n ?? 0));

/** The strip for a session, or for its recognized result; null for
 *  anything else. Each tile's dots follow from the state: in the first
 *  time round the tiles before the active one are full on top; in the
 *  second every top row is full and the tiles before the active one are
 *  full below too; a retry refills the bottom row of the button asked
 *  again. */
export function recognizeStrip(state: RecognizeState | null | undefined): StripView | null {
    if (!state) return null;
    const result = state.result;
    if (!state.active && result?.status !== "recognized") return null;
    const done = !state.active;
    let count: number;
    if (done) {
        const numbers = [...(result?.recognized ?? []), ...(result?.failed ?? [])];
        count = state.count || Math.max(0, ...numbers);
    } else {
        count = state.buttons ?? state.count ?? 0;
    }
    const round = state.round;
    const active = (state.button ?? 1) - 1;
    const presses = clamp(state.presses);
    const failed = new Set(result?.failed ?? []);
    const tiles: TileView[] = [];
    for (let i = 0; i < count; i++) {
        const n = i + 1;
        if (done) {
            tiles.push({
                n, top: 4, bottom: 4, bottomFaint: false, state: "done",
                mark: failed.has(n) ? "bad" : "ok",
            });
        } else if (round === 1) {
            tiles.push({
                n,
                top: i < active ? 4 : i === active ? presses : 0,
                bottom: 0,
                bottomFaint: true,
                state: i === active ? "active" : i < active ? "done" : "wait",
                mark: null,
            });
        } else if (round === 2) {
            tiles.push({
                n, top: 4,
                bottom: i < active ? 4 : i === active ? presses : 0,
                bottomFaint: false,
                state: i === active ? "active" : "done",
                mark: null,
            });
        } else {
            tiles.push({
                n, top: 4,
                bottom: i === active ? presses : 4,
                bottomFaint: false,
                state: i === active ? "active" : "done",
                mark: i === active ? "bad" : null,
            });
        }
    }
    let instruction: StripView["instruction"];
    if (done) {
        instruction = {
            key: result?.keep_names ? "recognize.recognized_again" : "recognize.recognized",
            params: {},
        };
    } else if (round === 1) {
        instruction = { key: "recognize.press_all", params: {} };
    } else if (round === 2) {
        instruction = { key: "recognize.once_more", params: {} };
    } else {
        instruction = { key: "recognize.press_again", params: { n: String(active + 1) } };
    }
    const many = count > RECOGNIZE_ROW_TILES;
    return {
        instruction,
        tiles,
        done,
        cancel: !done,
        chevrons: !many,
        // The return mark belongs to the first time round and the turn:
        // gone once the session is over and while a button is asked again.
        returnMark: !many && !done && round !== "retry",
        returnLit: !done && round === 2 && active === 0 && presses === 0,
        many,
        firstMark: round === 1 && !done ? "full" : "soft",
        secondMark: round === 1 && !done ? "dim" : "full",
    };
}

/** The number of buttons a line starts Recognize Remote with. The
 *  panel's own pick (``local``, 0 for none) is a choice still pending on
 *  the closed line, the only line with the dropdown; every other line
 *  takes the server's ``count``, which a start on any tab sets. */
export function recognizeCount(
    kind: LineKind,
    local: number | null | undefined,
    state: RecognizeState | null | undefined,
): number | null {
    if (kind === "closed" && local != null) return local || null;
    return state?.count || null;
}

/** The picks left once a start has gone through: the card's own entry
 *  goes, so the server's count is the one source from then on. */
export function afterStart(
    picks: Record<string, number>,
    cardId: string,
): Record<string, number> {
    const rest = { ...picks };
    delete rest[cardId];
    return rest;
}

/** Width the row marks take at the left of the tiles, in px. */
const MARKS_PX = 36;
/** A tile and the chevron after it, in px. */
const TILE_PX = 76;
const CHEVRON_PX = 14;
/** The smallest a tile shrinks to when there are more than
 *  ``RECOGNIZE_ROW_TILES`` of them, and the gap between those, in px. */
const SHRUNK_TILE_PX = 60;
const SHRUNK_GAP_PX = 6;

/** The narrowest strip, in px of its content box, that holds ``count``
 *  tiles on one line with the row marks. */
export function stripOneLineWidth(count: number): number {
    if (count <= 0) return 0;
    if (count > RECOGNIZE_ROW_TILES) {
        return MARKS_PX + count * SHRUNK_TILE_PX + (count - 1) * SHRUNK_GAP_PX;
    }
    return MARKS_PX + count * TILE_PX + (count - 1) * CHEVRON_PX;
}

/** The class a tile row carries for its number of tiles. */
export function stripRowClass(count: number): string {
    return `t${count}`;
}

/** The container rules that lay a row out as an even grid of four
 *  tiles per line, with no row marks, chevrons or return mark, when the
 *  strip is too narrow to hold its tiles on one line. One rule per
 *  number of tiles, from 1 to ``RECOGNIZE_MAX_BUTTONS``. */
export function stripGridCss(): string {
    const rules: string[] = [];
    for (let n = 1; n <= RECOGNIZE_MAX_BUTTONS; n++) {
        const row = `.rr-row.${stripRowClass(n)}`;
        rules.push(
            `@container rr-strip (max-width: ${stripOneLineWidth(n) - 1}px) {` +
                ` ${row} { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }` +
                ` ${row} .rr-marks, ${row} .rr-chev, ${row} .rr-gap, ${row} .rr-ret { display: none; }` +
                ` ${row} .rr-tile { width: auto; min-width: 0; }` +
                ` }`,
        );
    }
    return rules.join("\n");
}

/** What of a row the rules read. */
export interface RecognizeRow {
    alias?: string | null;
    decoded_fingerprint?: string | null;
    rf_suspected?: boolean;
    pressed_again?: boolean;
}

/** A row a recognized button names. */
export function learnedRow(row: RecognizeRow): boolean {
    return typeof row.decoded_fingerprint === "string"
        && row.decoded_fingerprint.startsWith(LEARNED_PREFIX);
}

/** A code heard once on a card whose code keeps changing: it shows only
 *  its trash. A code heard on two presses, or a recognized button's row,
 *  is not one. */
export function heldRow(row: RecognizeRow): boolean {
    return !!row.rf_suspected && !row.pressed_again && !learnedRow(row);
}

/** The button number of a recognized row: from the result's identities
 *  when it has this row's, else its place among the card's recognized
 *  rows. Null for any other row. */
export function recognizedButton(
    rows: RecognizeRow[],
    row: RecognizeRow,
    result?: RecognizeResult | null,
): number | null {
    if (!learnedRow(row)) return null;
    for (const [n, fingerprint] of Object.entries(result?.fingerprints ?? {})) {
        if (fingerprint === row.decoded_fingerprint) return Number(n);
    }
    const index = rows
        .filter(learnedRow)
        .findIndex((r) => r.decoded_fingerprint === row.decoded_fingerprint);
    return index < 0 ? null : index + 1;
}

/** A recognized row with no name yet opens its name box at once. */
export function opensNameBox(row: RecognizeRow): boolean {
    return learnedRow(row) && !row.alias;
}
