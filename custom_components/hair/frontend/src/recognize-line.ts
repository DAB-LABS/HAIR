/**
 * Recognize Remote, on a Sniffer card whose code keeps changing: what
 * the card's one line shows, and how its rows are drawn. Pure, for the
 * node tests; ir-signal-monitor draws what these return.
 *
 * The line:
 * - idle: "This code keeps changing.", the Recognize Remote button and
 *   the x that closes the line;
 * - asking: "Press a button 4 times" (round 1) or "Press button {n} 4
 *   more times" (round 2 and a button asked again), four dots filled
 *   per press, "Button {n}", "No more buttons" when the list can end,
 *   and Cancel;
 * - recognized / not_recognized: the session's result and the x, which
 *   clears the result only: the card then shows what it showed before
 *   (the idle line, unless its x closed it);
 * - timed_out: the session ended with no press for two minutes, with the
 *   Recognize Remote button and the same x;
 * - none: no line.
 *
 * The rows: a code heard once on such a card ("held") shows only its
 * trash. A recognized button's row (an ``RFL:`` identity) shows its
 * name, Trigger, the pencil and the trash, never Assign or Test: it is
 * heard, never sent.
 */

/** Presses of each button in each round (``RECOGNIZE_PRESSES``). */
export const RECOGNIZE_PRESSES = 4;

/** The identity prefix of a press a recognized button names. */
const LEARNED_PREFIX = "RFL:";

export interface RecognizeResult {
    status: "recognized" | "not_recognized" | "timed_out";
    recognized: number[];
    failed: number[];
    /** Button number ("1", "2", ...) to the identity its row carries. */
    fingerprints: Record<string, string>;
    /** The card's old buttons had names that triggers were made from:
     *  the same names keep them. */
    keep_names?: boolean;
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
    can_finish_list: boolean;
    result: RecognizeResult | null;
}

/** What of a card the line reads. */
export interface RecognizeCard {
    dismissed?: boolean;
    rolling_state?: string | null;
    rf_recognized?: boolean;
    /** A recognized card whose buttons stopped being recognized. */
    recognize_again?: boolean;
    rolling_notice_dismissed?: boolean;
}

export type LineKind =
    | "none" | "idle" | "asking" | "recognized" | "not_recognized" | "timed_out";

export interface LineView {
    kind: LineKind;
    /** The line's words, as a locale key and its parameters. */
    text: { key: string; params: Record<string, string> } | null;
    /** The quiet label after the dots ("Button {n}"). */
    label: { key: string; params: Record<string, string> } | null;
    /** Dots drawn, and how many are filled. 0 when there are none. */
    dots: number;
    filled: number;
    /** "No more buttons" shows. */
    canFinish: boolean;
    /** The Recognize Remote button shows. */
    canStart: boolean;
}

const NONE: LineView = {
    kind: "none", text: null, label: null, dots: 0, filled: 0, canFinish: false,
    canStart: false,
};

const IDLE: LineView = {
    ...NONE, kind: "idle", text: { key: "sniffer.every_press_different", params: {} },
    canStart: true,
};

/** The line a card shows. A session wins over everything. Then a
 *  recognized card whose buttons have stopped being recognized
 *  (``recognize_again``) shows the idle line again, so Recognize Remote
 *  can run again, over any old result. A result shows only otherwise. */
export function recognizeLine(
    card: RecognizeCard | null | undefined,
    state: RecognizeState | null | undefined,
): LineView {
    if (!card || card.dismissed) return NONE;
    if (state?.active) {
        const n = String(state.button ?? 1);
        return {
            kind: "asking",
            text: state.round === 1
                ? { key: "recognize.press_first", params: {} }
                : { key: "recognize.press_again", params: { n } },
            label: { key: "recognize.button", params: { n } },
            dots: RECOGNIZE_PRESSES,
            filled: Math.max(0, Math.min(RECOGNIZE_PRESSES, state.presses ?? 0)),
            canFinish: !!state.can_finish_list,
            canStart: false,
        };
    }
    if (card.rf_recognized && card.recognize_again) {
        return card.rolling_notice_dismissed ? NONE : IDLE;
    }
    const result = state?.result;
    if (result?.status === "recognized") {
        const key = result.keep_names ? "recognize.recognized_again" : "recognize.recognized";
        return { ...NONE, kind: "recognized", text: { key, params: {} } };
    }
    if (result?.status === "not_recognized") {
        return {
            ...NONE, kind: "not_recognized", text: { key: "recognize.not_recognized", params: {} },
        };
    }
    if (result?.status === "timed_out") {
        return {
            ...NONE, kind: "timed_out", text: { key: "recognize.timed_out", params: {} },
            canStart: true,
        };
    }
    if (card.rolling_notice_dismissed) return NONE;
    if (card.rf_recognized || card.rolling_state !== "suspected") return NONE;
    return IDLE;
}

/** What of a row the rules read. */
export interface RecognizeRow {
    alias?: string | null;
    decoded_fingerprint?: string | null;
    rf_suspected?: boolean;
    rf_unnamed?: boolean;
    pressed_again?: boolean;
}

/** A code no rule names on a card whose buttons were recognized, heard
 *  once: kept, and not shown. */
export function unnamedRow(row: RecognizeRow): boolean {
    return !!row.rf_unnamed;
}

/** The rows a card shows. */
export function shownRows<T extends RecognizeRow>(rows: T[]): T[] {
    return rows.filter((row) => !unnamedRow(row));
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
