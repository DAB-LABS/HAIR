/**
 * The after-off command's settings, the pure half.
 *
 * A unit that asks to confirm before it turns off gets a second command
 * after Off, a wait after the first. The Power card says it as one
 * sentence in line with its checkbox, "Send [command] [seconds] seconds
 * after Off", with both as dropdowns. These are the rules that sentence
 * runs on, kept free of lit so the test harness can run them under node.
 * The backend keeps the stored range (const.py AFTER_OFF_GAP_MS_MIN /
 * AFTER_OFF_GAP_MS_MAX).
 */

export const AFTER_OFF_GAP_DEFAULT_MS = 1000;

/** The waits the dropdown offers, in milliseconds. */
export const AFTER_OFF_GAP_CHOICES_MS: readonly number[] = [
    500, 1000, 1500, 2000, 3000, 4000, 5000,
];

/** The dropdown's waits: the list, plus a stored value that is not on
 * it, so a value saved another way shows as itself rather than being
 * changed by opening the settings. */
export function afterOffGapChoices(storedMs: number | undefined): number[] {
    const choices = [...AFTER_OFF_GAP_CHOICES_MS];
    if (
        typeof storedMs === "number" &&
        Number.isInteger(storedMs) &&
        storedMs > 0 &&
        !choices.includes(storedMs)
    ) {
        choices.push(storedMs);
        choices.sort((a, b) => a - b);
    }
    return choices;
}

/** A wait as the dropdown shows it: seconds, no trailing zeros. */
export function secondsLabel(ms: number): string {
    return String(ms / 1000);
}

/** One piece of a translated sentence: its words, or a control's slot. */
export type SentencePart = { text: string } | { slot: string };

/** A translated sentence with ``{name}`` placeholders, cut into words
 * and slots in the order the locale writes them, so each language can
 * put the dropdowns where its grammar wants them. Empty words drop. */
export function sentenceParts(template: string): SentencePart[] {
    const parts: SentencePart[] = [];
    const pattern = /\{(\w+)\}/g;
    let last = 0;
    for (let match = pattern.exec(template); match; match = pattern.exec(template)) {
        const text = template.slice(last, match.index).trim();
        if (text) parts.push({ text });
        parts.push({ slot: match[1] });
        last = match.index + match[0].length;
    }
    const tail = template.slice(last).trim();
    if (tail) parts.push({ text: tail });
    return parts;
}
