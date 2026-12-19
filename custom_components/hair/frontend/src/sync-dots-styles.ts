/**
 * The press dots: one ring per press asked for, filled as each is
 * heard. The sync line (ir-rolling-learn) and the Recognize Remote line
 * on a Sniffer card draw them the same:
 *
 *   <span class="dots"><i class="on"></i><i></i></span>
 */
import { css } from "lit";

export const syncDotsStyles = css`
    .dots {
        display: inline-flex;
        gap: 5px;
    }
    .dots i {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        border: 1.5px solid var(--primary-color);
        box-sizing: border-box;
        transition: background 200ms ease, box-shadow 200ms ease;
    }
    .dots i.on {
        background: var(--primary-color);
        box-shadow: 0 0 6px var(--primary-color);
    }
`;
