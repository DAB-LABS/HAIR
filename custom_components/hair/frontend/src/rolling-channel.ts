/** One part of a row's name: a name key the locales hold as
 *  ``rfname.<key>``, and its value where it has one ("Channel {value}"). */
export interface RowWord {
    key: string;
    value?: string;
}

/**
 * A radio row's name, as the server sends it with the row
 * (``rf_row_name``): the channel, where the row has one to name, and
 * the button. The server reads it from the row's identity by its
 * family's map, so nothing here knows a family. ``text`` is the name in
 * English.
 */
export interface RowName {
    channel: RowWord | null;
    button: RowWord;
    text?: string;
}

type Translate = (key: string, params?: Record<string, string | number>) => string;

/**
 * A row's name in the viewer's language: "Channel 2 · Button 1",
 * "Channel 1 · Up", "All channels · Stop", "Button 5A". A numbered
 * channel with a numbered button keeps the one phrase the locales
 * already hold for it. Pure, for the node tests.
 */
export function rowNameText(name: RowName, t: Translate): string {
    const { channel, button } = name;
    if (channel?.key === "channel" && button.key === "button") {
        return t("pair.channel_button", {
            channel: channel.value ?? "",
            button: button.value ?? "",
        });
    }
    const word = (w: RowWord) =>
        t(`rfname.${w.key}`, w.value === undefined ? undefined : { value: w.value });
    return [channel, button]
        .filter((w): w is RowWord => !!w)
        .map(word)
        .join(" \u00b7 ");
}

/**
 * How long a remote has been paired, as a locale key: "Paired today",
 * else "Paired for N days" by calendar day in the viewer's time zone.
 * The exact date goes in the tooltip. A date that can't be read, or one
 * ahead of now, reads as today. Pure, for the node tests.
 */
export function pairedAge(
    learnedAt: string | null | undefined,
    now: Date = new Date(),
): { key: "pair.age_today" } | { key: "pair.age_days"; count: number } {
    const at = new Date(learnedAt ?? "");
    if (Number.isNaN(at.getTime())) return { key: "pair.age_today" };
    const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    // Rounded, so a day that changes the clock still counts as one.
    const days = Math.round((day(now) - day(at)) / 86_400_000);
    return days < 1 ? { key: "pair.age_today" } : { key: "pair.age_days", count: days };
}

/**
 * The sync line's dots while syncing: one per press the Learn wants,
 * one filled per press heard (empty from the start, one
 * dot when one press is enough). A status from before ``wants`` existed
 * reads as two. Pure, for the node tests.
 */
export function syncDots(
    status: { state?: string; wants?: number; heard?: number } | null | undefined,
): { wants: number; filled: number } {
    const wants = status?.wants === 1 ? 1 : 2;
    const filled = Math.max(0, Math.min(wants, status?.heard ?? 0));
    return { wants, filled };
}

/**
 * A Sniffer row that arrives with a name of its own, so it gets the
 * two-line row (name above, diamonds below): a radio row the server
 * sent a name with, because its family's map names its rows. Its
 * default name is that name: "Channel 6 · Button 4", "Channel 1 · Up".
 * Every other row keeps the one-line row, its diamonds its identity.
 * Pure, for the node tests.
 */
export function namedRow(sig: {
    medium?: string;
    rf_row_name?: RowName | null;
}): RowName | null {
    const name = sig.medium === "rf" ? sig.rf_row_name : null;
    return name && name.button && typeof name.button.key === "string" ? name : null;
}
