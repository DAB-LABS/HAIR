/**
 * A rolling remote's row, in words: "Channel 2 · button 1"
 * for an MC64 handset, whose plus and minus pick the channel. Read from
 * the row's decoded identity, ``RF:mc64:<address>-<channel>:<button>``,
 * both in hex. The handset numbers its channels from 0x80, so 0x82 is
 * Channel 2. The button keeps the code the row's details show (13 stays
 * 13), less its leading zero. Null for any other row. Pure, for the
 * node tests.
 */
export function channelButton(
    decodedFingerprint: string | null | undefined,
): { channel: string; button: string } | null {
    const parts = (decodedFingerprint ?? "").split(":");
    if (parts.length !== 4 || parts[0] !== "RF" || parts[1] !== "mc64") return null;
    const dash = parts[2].indexOf("-");
    if (dash < 0) return null;
    const channel = parseInt(parts[2].slice(dash + 1), 16);
    if (Number.isNaN(channel) || !/^[0-9A-Fa-f]+$/.test(parts[3])) return null;
    return {
        channel: String(channel >= 0x80 ? channel - 0x80 : channel),
        button: parts[3].replace(/^0+(?=.)/, "").toUpperCase(),
    };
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
 * two-line row (name above, diamonds below): a radio row whose identity
 * carries a channel and a button (MC64 today). Its default name is
 * "Channel 6 · Button 4". Every other row keeps the one-line row, its
 * diamonds its identity. Pure, for the node tests.
 */
export function namedRow(sig: {
    medium?: string;
    decoded_fingerprint?: string | null;
}): { channel: string; button: string } | null {
    return sig.medium === "rf" ? channelButton(sig.decoded_fingerprint) : null;
}
