/**
 * The renamed buttons Update Closet Wig writes back into the wig.
 *
 * The save plan already marks a row `renamed` when it matched a wig row
 * by its code but the device calls it something else. A command with
 * no name of its own is never marked: its "Command N" is a stand-in,
 * not a name anybody chose. Names sit outside every digest, so writing
 * them changes no code identity and leaves every signature valid; the
 * server applies them as rename proposals, the same ones Perfect Fit
 * sends.
 *
 * Offered only on matching content. A diverged save writes a successor
 * from the device's own names, and a new wig has no rows to rename.
 * Lattice checklist rows are samples of a matrix, not buttons, so they
 * are never offered.
 *
 * Two guards before anything is sent:
 * - A name longer than the save accepts is shown but cannot be ticked,
 *   so one long name never fails the whole Update.
 * - A name another button in the wig would also carry is shown with a
 *   warning and starts unticked. Ticking it anyway is a choice made in
 *   view of the warning, never a silent one.
 */
import type { SavePlan, SavePlanRow } from "./types.js";

/** The longest name the save accepts for a row (``_RENAME_SCHEMA`` in
 * websocket_api.py). Counted in characters, as the server counts. */
export const WIG_ALIAS_MAX = 200;

export interface RenameProposal {
    digest: string;
    alias_at_claim: string;
    alias: string;
}

type PlanLike = Pick<SavePlan, "variant"> & {
    rows?: SavePlanRow[];
    missing_rows?: { wig_index: number; alias: string }[];
};

export function renameCandidates(plan: PlanLike): SavePlanRow[] {
    if (plan.variant !== "update") return [];
    return (plan.rows ?? []).filter(
        (row) => row.renamed && row.section == null && !!row.command_id,
    );
}

/** One key per button. Two buttons can share a code, so the digest
 * alone would tick or untick both. */
export function renameKey(row: SavePlanRow): string {
    return `cmd:${row.command_id}`;
}

export function tooLong(row: SavePlanRow): boolean {
    return [...row.alias].length > WIG_ALIAS_MAX;
}

function sameName(a: string, b: string): boolean {
    return a.trim().toLowerCase() === b.trim().toLowerCase();
}

/** What each wig row would be called after the save, by wig row,
 * with the given renames unticked. Rows the device no longer covers
 * keep their names; an Update never removes them. */
function namesAfter(
    plan: PlanLike,
    unticked: ReadonlySet<string>,
): Map<number, string> {
    const names = new Map<number, string>();
    for (const row of plan.rows ?? []) {
        if (row.wig_index != null) names.set(row.wig_index, row.wig_alias ?? "");
    }
    for (const row of plan.missing_rows ?? []) names.set(row.wig_index, row.alias);
    for (const row of renameCandidates(plan)) {
        if (row.wig_index == null || tooLong(row)) continue;
        if (!unticked.has(renameKey(row))) names.set(row.wig_index, row.alias);
    }
    return names;
}

/** True when ticking this rename would leave two rows in the wig with
 * one name, with the other ticks as they are. Another rename to the
 * same new name counts as ticked even when it is not, so two buttons
 * renamed alike both carry the warning, rather than both sitting
 * unticked with nothing to say why. */
export function wouldDuplicate(
    plan: PlanLike,
    row: SavePlanRow,
    unticked: ReadonlySet<string>,
): boolean {
    if (row.wig_index == null) return false;
    const ticked = new Set(unticked);
    ticked.delete(renameKey(row));
    for (const other of renameCandidates(plan)) {
        if (sameName(other.alias, row.alias)) ticked.delete(renameKey(other));
    }
    for (const [index, name] of namesAfter(plan, ticked)) {
        if (index !== row.wig_index && sameName(name, row.alias)) return true;
    }
    return false;
}

/** The starting ticks: every rename ticked, except one that would give
 * two rows one name with every other rename ticked. A too-long name is
 * never sent whatever its box says, so it needs no entry here. */
export function initialUnticked(plan: PlanLike): Set<string> {
    const none = new Set<string>();
    const out = new Set<string>();
    for (const row of renameCandidates(plan)) {
        if (!tooLong(row) && wouldDuplicate(plan, row, none)) {
            out.add(renameKey(row));
        }
    }
    return out;
}

/** Every offered rename that is ticked and short enough to save. Each
 * carries the pair of digest and the wig's current name, so two rows
 * on one code each move only themselves. */
export function renameProposals(
    rows: SavePlanRow[],
    unticked: ReadonlySet<string>,
): RenameProposal[] {
    return rows
        .filter((row) => !tooLong(row) && !unticked.has(renameKey(row)))
        .map((row) => ({
            digest: row.digest,
            alias_at_claim: row.wig_alias ?? "",
            alias: row.alias,
        }));
}
