/**
 * The renamed buttons Update Closet Wig writes back into the wig.
 *
 * The save plan already marks a row `renamed` when it matched a wig row
 * by its code but the device calls it something else. Names sit outside
 * every digest, so writing them changes no code identity and leaves
 * every signature valid; the server applies them as rename proposals,
 * the same ones Perfect Fit sends.
 *
 * Offered only on matching content. A diverged save writes a successor
 * from the device's own names, and a new wig has no rows to rename.
 * Lattice checklist rows are samples of a matrix, not buttons, so they
 * are never offered.
 */
import type { SavePlan, SavePlanRow } from "./types.js";

export interface RenameProposal {
    digest: string;
    alias_at_claim: string;
    alias: string;
}

export function renameCandidates(
    plan: Pick<SavePlan, "variant"> & { rows?: SavePlanRow[] },
): SavePlanRow[] {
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

/** Every offered rename except the ones the person unticked. Each
 * carries the pair of digest and the wig's current name, so two rows
 * on one code each move only themselves. */
export function renameProposals(
    rows: SavePlanRow[],
    unticked: ReadonlySet<string>,
): RenameProposal[] {
    return rows
        .filter((row) => !unticked.has(renameKey(row)))
        .map((row) => ({
            digest: row.digest,
            alias_at_claim: row.wig_alias ?? "",
            alias: row.alias,
        }));
}
