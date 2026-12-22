/**
 * The loading scene: the wig under the dryer, with steam puffing out of
 * the sides, heat rising, a slight hum, and candy stripes scrolling in
 * the sign's window.
 *
 * It holds a box of the scene's size from the moment it is placed, so
 * nothing below moves when the art appears or when it gives up. The art
 * fades in once LOADING_SCENE_DELAY_MS has passed AND every layer has
 * loaded; a quicker load is gone before then and never shows it. The
 * images are in the box from the start, hidden, so they are fetched
 * during the delay. If they are still coming when the delay ends, the
 * label shows in the box until they are all in: a half-drawn scene
 * (steam with no wig) is never shown.
 *
 * The art is decorative and hidden from screen readers; the ``label``
 * ("Loading...") stays in the box as visually hidden text. If any image
 * fails to load, the box shows the label instead, at the same size.
 * With reduced motion the scene shows still. When the art first shows,
 * the element fires ``scene-shown`` so its host can keep it a minimum
 * time (LOADING_SCENE_MIN_SHOW_MS).
 *
 * Usage:
 *   <ir-loading-scene .label=${t("common.loading_plain")}></ir-loading-scene>
 */
import { LitElement, html, css, nothing, unsafeCSS } from "lit";
import { customElement, property, state } from "./decorators.js";
import {
    LOADING_SCENE_DELAY_MS,
    LOADING_SCENE_FADE_MS,
    SCENE_H,
    SCENE_LAYERS,
    SCENE_MAX_WIDTH_PX,
    SCENE_W,
    SCENE_WINDOW,
    STRIPE_CREAM,
    STRIPE_RED,
    WINDOW_NAVY,
    boxStyle,
    layerUrl,
    sceneView,
} from "./loading-scene.js";

@customElement("ir-loading-scene")
export class IrLoadingScene extends LitElement {
    /** The words a screen reader hears, and what the box shows while the
     * art is late or after it failed. */
    @property({ type: String }) label = "";

    @state() private _delayPassed = false;
    /** Layers that have fired ``load``. Not reset on reconnect: the
     * images stay in the DOM and do not load again. */
    @state() private _loaded = 0;
    @state() private _failed = false;

    private _timer: number | undefined;
    private _view = "wait";
    private _announced = false;

    connectedCallback(): void {
        super.connectedCallback();
        this._delayPassed = false;
        this._timer = window.setTimeout(() => {
            this._delayPassed = true;
        }, LOADING_SCENE_DELAY_MS);
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        if (this._timer !== undefined) window.clearTimeout(this._timer);
        this._timer = undefined;
    }

    /** Tell the host, once, that the art is up (``scene-shown``), so it
     * can keep it a minimum time instead of blinking it away. */
    updated(): void {
        if (this._view === "art" && !this._announced) {
            this._announced = true;
            this.dispatchEvent(new CustomEvent("scene-shown"));
        }
    }

    private _onLoad(): void {
        this._loaded += 1;
    }

    private _onError(): void {
        this._failed = true;
    }

    render() {
        const view = sceneView({
            delayPassed: this._delayPassed,
            loaded: this._loaded,
            total: SCENE_LAYERS.length,
            failed: this._failed,
        });
        this._view = view;
        const words = view === "label" || view === "plain";
        return html`
            <div class="box ${view}">
                <span class=${words ? "words" : "sr-only"} role="status"
                    >${this.label}</span
                >
                ${view === "plain"
                    ? nothing
                    : html`<div
                          class="stage ${view === "art" ? "shown" : ""}"
                          aria-hidden="true"
                      >
                          <div class="window" style=${boxStyle(SCENE_WINDOW)}>
                              <div class="stripes"></div>
                          </div>
                          ${SCENE_LAYERS.map(
                              (layer) => html`<img
                                  class=${layer.motion}
                                  style=${boxStyle(layer)}
                                  src=${layerUrl(layer)}
                                  alt=""
                                  draggable="false"
                                  decoding="async"
                                  @load=${this._onLoad}
                                  @error=${this._onError}
                              />`,
                          )}
                      </div>`}
            </div>
        `;
    }

    static styles = css`
        :host {
            display: block;
        }
        .box {
            position: relative;
            width: min(100%, ${SCENE_MAX_WIDTH_PX}px);
            aspect-ratio: ${SCENE_W} / ${SCENE_H};
            margin: 24px auto;
            container-type: inline-size;
        }
        /* The label, shown in the box while the art is late or after it
           failed: where the old plain line sat, in its color. */
        .words {
            position: absolute;
            inset: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            text-align: center;
            color: var(--secondary-text-color);
        }
        .sr-only {
            position: absolute;
            width: 1px;
            height: 1px;
            padding: 0;
            margin: -1px;
            overflow: hidden;
            clip: rect(0, 0, 0, 0);
            white-space: nowrap;
            border: 0;
        }
        .stage {
            /* One art pixel, so the motion scales with the scene. */
            --u: calc(100cqw / ${SCENE_W});
            position: absolute;
            inset: 0;
            opacity: 0;
            transition: opacity ${LOADING_SCENE_FADE_MS}ms ease-out;
            pointer-events: none;
            user-select: none;
        }
        .stage.shown {
            opacity: 1;
        }
        /* Nothing moves while the scene is still hidden. */
        .stage:not(.shown) img,
        .stage:not(.shown) .stripes {
            animation-play-state: paused;
        }
        img {
            position: absolute;
            display: block;
        }
        .window {
            position: absolute;
            overflow: hidden;
            border-radius: calc(${SCENE_WINDOW.r} * var(--u));
            background: ${unsafeCSS(WINDOW_NAVY)};
        }
        .stripes {
            width: 100%;
            height: 100%;
            background: repeating-linear-gradient(
                115deg,
                ${unsafeCSS(STRIPE_RED)} 0 calc(12 * var(--u)),
                ${unsafeCSS(STRIPE_CREAM)} calc(12 * var(--u)) calc(24 * var(--u))
            );
            background-size: calc(53 * var(--u)) 100%;
            animation: stripes 0.9s linear infinite;
        }
        .puff-l1 {
            animation: puff-l 2.2s ease-out infinite;
        }
        .puff-l2 {
            animation: puff-l 2.2s ease-out 0.9s infinite;
        }
        .puff-r {
            animation: puff-r 2.4s ease-out 0.4s infinite;
        }
        .heat {
            animation: heat 1.8s ease-out infinite;
        }
        .hum {
            animation: hum 1.2s ease-in-out infinite;
        }
        .puff-l1,
        .puff-l2,
        .puff-r,
        .heat {
            opacity: 0;
        }
        @keyframes stripes {
            from {
                background-position: 0 0;
            }
            to {
                background-position: calc(53 * var(--u)) 0;
            }
        }
        @keyframes puff-l {
            0% {
                transform: translate(calc(26 * var(--u)), calc(6 * var(--u)))
                    scale(0.55);
                opacity: 0;
            }
            25% {
                opacity: 1;
            }
            100% {
                transform: translate(calc(-22 * var(--u)), calc(-8 * var(--u)))
                    scale(1.08);
                opacity: 0;
            }
        }
        @keyframes puff-r {
            0% {
                transform: translate(calc(-26 * var(--u)), calc(6 * var(--u)))
                    scale(0.55);
                opacity: 0;
            }
            25% {
                opacity: 1;
            }
            100% {
                transform: translate(calc(22 * var(--u)), calc(-8 * var(--u)))
                    scale(1.08);
                opacity: 0;
            }
        }
        @keyframes heat {
            0% {
                transform: translateY(calc(8 * var(--u)));
                opacity: 0;
            }
            30% {
                opacity: 0.95;
            }
            100% {
                transform: translateY(calc(-12 * var(--u)));
                opacity: 0;
            }
        }
        @keyframes hum {
            0%,
            100% {
                transform: translateY(0);
            }
            50% {
                transform: translateY(calc(-1.5 * var(--u)));
            }
        }
        /* Reduced motion: the still scene, puffs and heat shown. */
        @media (prefers-reduced-motion: reduce) {
            .stage {
                transition: none;
            }
            .stage img,
            .stage .stripes {
                animation: none !important;
                opacity: 1;
            }
        }
    `;
}

declare global {
    interface HTMLElementTagNameMap {
        "ir-loading-scene": IrLoadingScene;
    }
}
