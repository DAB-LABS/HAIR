import { MEDIA_SHOW_DEFAULT, type MediaShow } from "./media-filter.js";
import type { Medium } from "./types.js";

/**
 * The Mirror's filter (sent and heard, 1.7), as plain functions so the
 * rules can be run under node in the tests (test_mirror_filter_js.py).
 *
 * Two groups, Emitters and Receivers, each a split pill: the body turns
 * the group on or off, the caret ticks members. A sent row is filtered
 * by the emitters it went out through, a heard row by the receivers
 * that heard its last press. A group keeps its ticks while it is off,
 * so turning it back on restores them. Ticks are a list, or null for
 * "every one", so a member that appears later is shown without being
 * ticked by hand.
 *
 * Not heard narrows to sends no receiver heard, and so means nothing
 * while Emitters is off: it is greyed then and ignored here. A send
 * counts as not heard only when HAIR has a receiver of its own kind,
 * infrared or radio, that could have heard it (readsNotHeard). Search,
 * the IR / RF glyphs and both groups are ANDed.
 *
 * The IR and RF glyphs are the other tabs' (media-filter.ts): each its
 * own on and off, both on to start, and a kind whose glyph is off has
 * its rows hidden.
 */

/** Ticked members, or null for every one. */
export type Picks = string[] | null;

export interface GroupState {
    on: boolean;
    picks: Picks;
}

export interface FilterState {
    emitters: GroupState;
    receivers: GroupState;
    notHeard: boolean;
    media: MediaShow;
    search: string;
}

export interface FilterRow {
    kind: "sent" | "heard";
    /** A sent row's emitters. */
    emitters: string[];
    /** A heard row's receivers (its last press). */
    receivers: string[];
    /** A sent row that reads "not heard" (readsNotHeard); never a heard row. */
    notHeard: boolean;
    medium: string;
    /** Everything the search box matches against. */
    text: string;
}

export const ALL_ON: GroupState = { on: true, picks: null };

export function initialState(media: MediaShow = MEDIA_SHOW_DEFAULT): FilterState {
    return {
        emitters: { ...ALL_ON },
        receivers: { ...ALL_ON },
        notHeard: false,
        media: { ir: media.ir, rf: media.rf },
        search: "",
    };
}

/** One IR / RF glyph clicked: that kind on or off, the other as it is. */
export function toggleMedium(state: FilterState, kind: keyof MediaShow): FilterState {
    return { ...state, media: { ...state.media, [kind]: !state.media[kind] } };
}

/** Both glyphs off: nothing can show, and the list says so. */
export function mediaOff(state: FilterState): boolean {
    return !state.media.ir && !state.media.rf;
}

export function isTicked(group: GroupState, id: string): boolean {
    return group.picks === null || group.picks.includes(id);
}

/** Tick or untick one member. Ticking every member is "every one"
 *  again, and any tick turns the group on. */
export function tick(group: GroupState, id: string, universe: string[]): GroupState {
    const current = group.picks === null ? [...universe] : [...group.picks];
    const next = isTicked(group, id)
        ? current.filter((p) => p !== id)
        : [...current, id];
    const all = universe.length > 0 && universe.every((u) => next.includes(u));
    return { on: true, picks: all ? null : next };
}

export function pickAll(_group: GroupState): GroupState {
    return { on: true, picks: null };
}

export function pickNone(_group: GroupState): GroupState {
    return { on: true, picks: [] };
}

/** The pill's body: on or off, ticks kept either way. */
export function toggleGroup(group: GroupState): GroupState {
    return { on: !group.on, picks: group.picks };
}

/** What the pill says: "(7)" when every member is ticked, "2 of 7"
 *  when narrowed. ``picked`` is null for the first. */
export function pillCount(
    group: GroupState,
    universe: string[],
): { picked: number | null; total: number } {
    const total = universe.length;
    if (group.picks === null) return { picked: null, total };
    const picked = universe.filter((u) => group.picks!.includes(u)).length;
    return picked === total ? { picked: null, total } : { picked, total };
}

/** Whether a send reads "not heard": no receiver heard it, and HAIR has
 *  a receiver of its kind that could have. */
export function readsNotHeard(
    medium: string,
    heardBy: string[],
    receiverMedia: Medium[],
): boolean {
    return heardBy.length === 0 && receiverMedia.includes(medium === "rf" ? "rf" : "ir");
}

/** Not heard only means something while sends are shown. */
export function notHeardEnabled(state: FilterState): boolean {
    return state.emitters.on;
}

export function bothOff(state: FilterState): boolean {
    return !state.emitters.on && !state.receivers.on;
}

function inGroup(group: GroupState, members: string[]): boolean {
    if (!group.on) return false;
    if (group.picks === null) return true;
    return members.some((m) => group.picks!.includes(m));
}

export function rowVisible(row: FilterRow, state: FilterState): boolean {
    if (row.kind === "sent") {
        if (!inGroup(state.emitters, row.emitters)) return false;
    } else {
        if (!inGroup(state.receivers, row.receivers)) return false;
    }
    if (state.notHeard && notHeardEnabled(state) && !row.notHeard) return false;
    if (!(row.medium === "rf" ? state.media.rf : state.media.ir)) return false;
    const q = state.search.trim().toLowerCase();
    if (q && !row.text.toLowerCase().includes(q)) return false;
    return true;
}

export function filterRows<T extends FilterRow>(rows: T[], state: FilterState): T[] {
    return rows.filter((r) => rowVisible(r, state));
}
