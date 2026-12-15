/**
 * A heard button's presses, as the Mirror's history popover and the
 * Held mark read them (press_history.py). Plain functions, so the node
 * tests run them.
 *
 * The Held mark shows only when a button's latest press was held, with
 * its length in seconds; a regular press shows nothing (owner). It reads
 * the button's own Home Assistant entity: its state is the last event,
 * and a Released carries ``duration_s``.
 */

/** One press from ``hair/mirror/presses``, newest first. */
export interface PressEntry {
    /** When it started (ISO). */
    at: string;
    held: boolean;
    /** Seconds; null when Home Assistant did not say. */
    duration_s: number | null;
    receiver: string | null;
    /** Held right now: no Released yet. */
    held_now: boolean;
}

export interface PressHistory {
    /** False with no recorder, or no Button entity for the trigger. */
    available: boolean;
    entity_id: string | null;
    presses: PressEntry[];
}

/** The Released event type Home Assistant's button entities use. */
export const RELEASED = "long_press_end";

/** Seconds the latest press was held, or null when it was not held. */
export function heldSeconds(state: { attributes?: Record<string, unknown> } | null | undefined): number | null {
    const attrs = state?.attributes;
    if (!attrs || attrs.event_type !== RELEASED) return null;
    const value = attrs.duration_s;
    return typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
}

/** "6.8", "12", "0.4": one decimal under ten seconds, whole above. */
export function formatSeconds(seconds: number): string {
    if (seconds >= 10) return String(Math.round(seconds));
    return (Math.round(seconds * 10) / 10).toFixed(1);
}

/** Which day a press falls on, from the viewer's own clock. */
export function pressDay(iso: string, now: Date): "today" | "yesterday" | "earlier" {
    const at = new Date(iso);
    if (Number.isNaN(at.getTime())) return "earlier";
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    if (at.getTime() >= midnight) return "today";
    if (at.getTime() >= midnight - 86_400_000) return "yesterday";
    return "earlier";
}
