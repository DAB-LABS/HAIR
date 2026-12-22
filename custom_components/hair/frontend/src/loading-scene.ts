/**
 * The loading scene's layout and timing, kept apart from the element so
 * the numbers can be checked under node without a DOM.
 *
 * The art is drawn on a 484 by 544 canvas. Every layer is a transparent
 * webp cut from that canvas, served from the panel's assets folder like
 * the brand mark. The candy stripes are not an image: they scroll inside
 * the sign's empty window, behind the sign.
 */

/** Canvas size of the art, in art pixels. */
export const SCENE_W = 484;
export const SCENE_H = 544;

/** Widest the scene is drawn. It shrinks below this on narrow screens,
 * and never grows past it, so the art is never scaled up. */
export const SCENE_MAX_WIDTH_PX = 200;

/** A load that finishes sooner than this never shows the scene, so a
 * quick Closet does not flash it. */
export const LOADING_SCENE_DELAY_MS = 250;

/** Once the art has appeared, it stays at least this long, so a load
 * that ends just after it shows does not blink it away. Only ever
 * applies after the art was shown. */
export const LOADING_SCENE_MIN_SHOW_MS = 400;

/** How long the scene takes to fade in once the delay has passed. */
export const LOADING_SCENE_FADE_MS = 150;

/** Where the layers are served (see __init__.py, /hair_panel/assets). */
export const LOADING_SCENE_ASSETS = "/hair_panel/assets/loading";

/** Part of every layer's address. The assets path is served with long
 * cache headers and the file names stay the same, so bump this whenever
 * any of the art changes, or browsers can mix old layers with new ones. */
export const LOADING_SCENE_ART_VERSION = "1";

export interface SceneLayer {
    /** File name without the extension. */
    name: string;
    x: number;
    y: number;
    w: number;
    h: number;
    /** The motion class, or "" for a layer that holds still. */
    motion: "" | "heat" | "puff-l1" | "puff-l2" | "puff-r" | "hum";
}

/** Back to front. The puffs sit behind the scene so they drift out from
 * under the dryer; the sign is last so it frames the stripes. */
export const SCENE_LAYERS: readonly SceneLayer[] = [
    { name: "heat", x: 127, y: 2, w: 300, h: 166, motion: "heat" },
    { name: "puff_l1", x: 81, y: 135, w: 104, h: 63, motion: "puff-l1" },
    { name: "puff_l2", x: 114, y: 191, w: 66, h: 45, motion: "puff-l2" },
    { name: "puff_r", x: 331, y: 163, w: 120, h: 85, motion: "puff-r" },
    { name: "scene", x: 85, y: 66, w: 342, h: 423, motion: "hum" },
    { name: "sign", x: 2, y: 438, w: 480, h: 104, motion: "" },
];

/** The sign's empty window, where the stripes run: sign x + 57, y + 48. */
export const SCENE_WINDOW = { x: 59, y: 486, w: 366, h: 21, r: 11 } as const;

/** Stripe colors, from the art: red and cream on a navy window. */
export const STRIPE_RED = "#c8202f";
export const STRIPE_CREAM = "#f6ead0";
export const WINDOW_NAVY = "#16263e";

export function layerUrl(layer: SceneLayer): string {
    return `${LOADING_SCENE_ASSETS}/${layer.name}.webp?v=${LOADING_SCENE_ART_VERSION}`;
}

/** What the scene's box holds right now.
 * - "wait": nothing visible yet (the delay has not passed); the label is
 *   there for screen readers only.
 * - "label": the delay has passed but the art is not all in, so the
 *   label shows in the box. A half-loaded scene is never shown: the
 *   steam without the wig under it makes no sense.
 * - "art": the delay has passed and every layer has loaded.
 * - "plain": a layer failed; the label shows in the box for good.
 */
export type SceneView = "wait" | "label" | "art" | "plain";

export function sceneView(s: {
    delayPassed: boolean;
    loaded: number;
    total: number;
    failed: boolean;
}): SceneView {
    if (s.failed) return "plain";
    if (!s.delayPassed) return "wait";
    return s.total > 0 && s.loaded >= s.total ? "art" : "label";
}

/** How much longer to keep the scene when a load ends at ``now``:
 * nothing if the art never showed (``shownAt`` null), else whatever is
 * left of LOADING_SCENE_MIN_SHOW_MS since it appeared. */
export function sceneHoldMs(shownAt: number | null, now: number): number {
    if (shownAt === null) return 0;
    return Math.max(0, LOADING_SCENE_MIN_SHOW_MS - (now - shownAt));
}

function pct(value: number, of: number): string {
    return `${+((value / of) * 100).toFixed(4)}%`;
}

/** A box in art pixels as CSS percentages of the canvas, so the whole
 * scene scales with its container. */
export function boxStyle(box: {
    x: number;
    y: number;
    w: number;
    h: number;
}): string {
    return (
        `left:${pct(box.x, SCENE_W)};top:${pct(box.y, SCENE_H)};` +
        `width:${pct(box.w, SCENE_W)};height:${pct(box.h, SCENE_H)}`
    );
}
