/**
 * What the hold timing glyph on a receiver's Sniffer pill does
 * (ir-hold-toggle.ts), as plain functions so the node tests run them.
 *
 * The glyph is one switch. On, the receiver times holds for its main
 * receiver; off, it is an ordinary receiver. A receiver HAIR recognizes
 * for sure is on without a click (hold_ear.py), so the click a user
 * usually makes is "off". Turning it on needs to know which receiver is
 * the main one: the only other always-on infrared receiver on the
 * device, or the one HAIR suggests. Only when a device has two or more
 * and HAIR suggests none does the glyph ask which.
 *
 * A lone ESPHome receiver with no hold receiver at all shows the glyph
 * grey as a hint (``hold_hint``, hold_ear.py): some boards can add one.
 * Its click opens the page that says how; it switches nothing.
 */
import type { CaptureReceiverRow } from "./types.js";

export interface HoldToggleState {
    /** It times holds for ``main`` now. */
    on: boolean;
    /** HAIR thinks it is a hold receiver that is off, sure of its main
     *  receiver or not. It shows no differently from off; it decides
     *  the click's receiver. */
    suggested: boolean;
    /** The main receiver: the one it times holds for, or the one a click
     *  turns it on for. Null when the click has to ask. */
    main: string | null;
    /** The receivers to ask between, when the click has to ask. */
    chooser: string[];
    /** Its partner is on and times this one's holds (``main`` names it):
     *  it shows off, stays in place, and a click changes nothing. */
    taken: boolean;
    /** No hold receiver on its board: the grey hint, whose click opens
     *  the docs. */
    hint: boolean;
}

/** Where the hint's click goes: the Held buttons section of the
 *  receiver timing page. */
export const HOLD_DOCS_URL =
    "https://github.com/DAB-LABS/HAIR/blob/main/docs/receiver-timing.md#held-buttons";

/** What a click does: save ``set`` (null turns it off, remembering
 *  ``declined`` so it is not suggested again), or ask which receiver. */
export type HoldClick =
    | { set: string | null; declined: string | null }
    | { choose: string[] }
    | { docs: string }
    | { none: true };

/** Whether a pill gets the glyph at all: a receiver that is, or could
 *  be, a hold receiver (``hold_candidate``, hold_ear.py). It keeps it
 *  through on and off, and a main receiver never has one, so a click
 *  never makes a glyph appear or vanish on another pill. */
export function hasHoldToggle(row: CaptureReceiverRow): boolean {
    return !!row.hold_for || !!row.hold_candidate || !!row.hold_hint;
}

export function holdToggle(row: CaptureReceiverRow): HoldToggleState {
    const off = { on: false, suggested: false, chooser: [] as string[], taken: false, hint: false };
    if (row.hold_for) return { ...off, on: true, main: row.hold_for };
    // Only one of a pair can be on: with its partner on, this one shows
    // off and stays where it is.
    if (row.hold_ear) return { ...off, main: row.hold_ear, taken: true };
    if (row.hold_hint && !row.hold_candidate) return { ...off, main: null, hint: true };
    const ids = (row.hold_choices ?? []).map((c) => c.entity_id);
    if (row.hold_suggested && ids.includes(row.hold_suggested)) {
        return { ...off, suggested: true, main: row.hold_suggested };
    }
    const likely = !!row.hold_likely;
    if (ids.length === 1) return { ...off, suggested: likely, main: ids[0] };
    return { ...off, suggested: likely, main: null, chooser: ids };
}

export function holdClick(state: HoldToggleState): HoldClick {
    if (state.hint) return { docs: HOLD_DOCS_URL };
    if (state.taken) return { none: true };
    if (state.on) return { set: null, declined: state.main };
    if (state.main) return { set: state.main, declined: null };
    return { choose: state.chooser };
}

/** The glyph's hover text. Two looks only, on and off (owner): a
 *  suggestion and a click that asks which receiver both read as off. */
export function holdTitleKey(state: HoldToggleState): string {
    if (state.on) return "hold.title_on";
    if (state.taken) return "hold.title_taken";
    if (state.hint) return "hold.title_hint";
    return "hold.title_off";
}
