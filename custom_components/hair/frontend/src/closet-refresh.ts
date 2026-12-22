/**
 * What a Closet refresh may do with its reply, kept apart from the
 * element so it can be checked under node.
 *
 * Refreshes can overlap: coming back to the Closet starts a quiet one,
 * and a change made before it answers starts a full one. Replies can
 * land in either order. Only the newest refresh's reply counts: an
 * older one must not overwrite a newer list (or become the held copy),
 * and must not switch the loading state off while the newest is still
 * running.
 */
import { sceneHoldMs } from "./loading-scene.js";

export interface RefreshReply {
    /** This refresh's number. */
    seq: number;
    /** The newest refresh's number, now. */
    latest: number;
    /** Whether the loading scene is on screen now (a full load running). */
    loading: boolean;
    /** When the scene's art appeared, or null if it has not. */
    shownAt: number | null;
    now: number;
}

export interface RefreshOutcome {
    /** Apply the list (or the error), and keep it as the held copy. */
    apply: boolean;
    /** End the loading state. */
    endLoading: boolean;
    /** Keep the scene this much longer once loading ends (ms). */
    holdMs: number;
}

export function refreshOutcome(r: RefreshReply): RefreshOutcome {
    if (r.seq !== r.latest) {
        return { apply: false, endLoading: false, holdMs: 0 };
    }
    return {
        apply: true,
        endLoading: true,
        holdMs: r.loading ? sceneHoldMs(r.shownAt, r.now) : 0,
    };
}
