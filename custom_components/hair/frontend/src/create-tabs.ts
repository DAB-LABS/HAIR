/**
 * Which source tabs the two create dialogs show
 * (ir-add-controlled-device-dialog.ts, ir-add-trigger-remote-dialog.ts).
 *
 * Manual and Closet always show. Every other source tab (Sniffer,
 * Clipper, Plucker, Remotes, Device) shows only while its source holds
 * something to create from, so a fresh install shows Manual and Closet
 * alone. Pure, for the node tests.
 */

/** The tabs that show whatever their sources hold. */
export const ALWAYS_SHOWN = ["manual", "closet"] as const;

/** ``order`` with the empty source tabs left out. ``counts`` is null
 *  until the dialog has counted its sources. */
export function shownTabs<T extends string>(
    order: readonly T[],
    counts: Partial<Record<T, number>> | null,
): T[] {
    return order.filter(
        (tab) =>
            (ALWAYS_SHOWN as readonly string[]).includes(tab) ||
            (counts !== null && (counts[tab] ?? 0) > 0),
    );
}

/** The tab to stand on: the one asked for while it shows, else Manual. */
export function tabToOpen<T extends string>(asked: T, shown: readonly T[]): T | "manual" {
    return shown.includes(asked) ? asked : "manual";
}
