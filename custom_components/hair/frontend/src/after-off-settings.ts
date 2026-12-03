/**
 * The after-off command's settings, the pure half.
 *
 * A unit that asks to confirm before it turns off gets a second command
 * after Off, a gap after the first. These are the rules the Power
 * card's "How the unit turns off" group runs on, kept free of lit so the
 * test harness can run them under node. The backend enforces the same
 * range (const.py AFTER_OFF_GAP_MS_MIN / AFTER_OFF_GAP_MS_MAX).
 */

export const AFTER_OFF_GAP_DEFAULT_MS = 1000;
export const AFTER_OFF_GAP_MIN_MS = 200;
export const AFTER_OFF_GAP_MAX_MS = 5000;

/** The gap field's text as stored milliseconds: whole tenths of a
 * second, held to 0.2 to 5. An empty or unreadable field keeps the
 * default rather than refusing the save, the same as the backend reads
 * a stored value it cannot use. */
export function afterOffGapMsForSave(text: string): number {
    const seconds = Number.parseFloat(text);
    if (!Number.isFinite(seconds)) return AFTER_OFF_GAP_DEFAULT_MS;
    const ms = Math.round(seconds * 10) * 100;
    return Math.min(AFTER_OFF_GAP_MAX_MS, Math.max(AFTER_OFF_GAP_MIN_MS, ms));
}

/** The gap the field opens on, in seconds as text. */
export function afterOffGapShown(ms: number | undefined): string {
    return String((ms ?? AFTER_OFF_GAP_DEFAULT_MS) / 1000);
}
