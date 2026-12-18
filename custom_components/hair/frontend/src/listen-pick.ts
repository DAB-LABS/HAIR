/**
 * Which receiver to listen on: the pure rules behind ir-listen-on-picker.
 * Nothing here imports Lit or touches the DOM, so the node tests run it
 * as it ships.
 */

/** A picker row's line: whether listening opens a window. */
export function listenOnSubKey(row: { capture: boolean }): string {
    return row.capture ? "listen.opens_window" : "listen.always";
}

/** The menu's place: under the box, or over it when the window has
 *  no room below and there is room above. */
export function menuPlace(
    box: { top: number; bottom: number; left: number },
    menuHeight: number,
    viewport: { width: number; height: number },
    menuWidth = 260,
): { top: number; left: number } {
    const left = Math.max(8, Math.min(box.left, viewport.width - menuWidth - 8));
    const below = box.bottom + 4;
    const above = box.top - 4 - menuHeight;
    if (below + menuHeight <= viewport.height - 8 || above < 8) return { top: below, left };
    return { top: above, left };
}
