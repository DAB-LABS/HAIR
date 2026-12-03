/**
 * The header chip group's look, shared (BroadSniff Listen, 2026-10-17).
 *
 * Moved out of ir-header-chip-group.ts unchanged, so the Sniffer's
 * Listen row (ir-listen-row.ts) wears exactly the same label column,
 * chip anatomy and tone rules as the device pages' Emitters, Receivers
 * and Pin rows. The two components differ in behaviour (the chip group
 * collapses to its "on" chips and toggles only while expanded; a Listen
 * chip toggles on one tap and carries a countdown), not in look, and
 * one style module keeps them from drifting apart. Change the look
 * here, once.
 *
 * Chip health (ember, 2026-10-19) lives here too: healthDotStyles is
 * the one fragment every emitter and receiver chip reads for its
 * online dot, offline ring and selected-offline alarm, and
 * hairHealthTokens declares the colours on the panel host.
 */
import { css, unsafeCSS } from "lit";
import {
    DEEP_GREEN,
    DIAMOND_LONG,
    DIAMOND_SHORT,
    DULL_GRAY,
    EMBER,
    EMBER_RGB,
    HAIR_GOLD,
    ONLINE_GREEN,
    PICKED_GREEN,
    REST_GREY,
} from "./hair-colors.js";

/* Chip health (ember, 2026-10-19): the colours, read from the panel
   host's custom properties. The literal values live once, in
   entity-health.ts; they are only the fallback here, for a chip
   mounted outside the panel. */
export const EMBER_VAR = css`var(--hair-ember, ${unsafeCSS(EMBER)})`;
export const ONLINE_VAR = css`var(--hair-online, ${unsafeCSS(ONLINE_GREEN)})`;
/* The same two colors dulled toward gray, for a dot whose chip is not
   picked (owner, 2026-11-14). */
export const DULL_VAR = css`var(--hair-dull-gray, ${unsafeCSS(DULL_GRAY)})`;
export const ONLINE_DULL = css`color-mix(in srgb, ${ONLINE_VAR} 45%, ${DULL_VAR})`;
export const EMBER_DULL = css`color-mix(in srgb, ${EMBER_VAR} 50%, ${DULL_VAR})`;
/* The rest of the palette (hair-colors.ts, chip and dot audit), with the
   same fallback rule. */
export const PICKED_VAR = css`var(--hair-picked, ${unsafeCSS(PICKED_GREEN)})`;
export const GREY_VAR = css`var(--hair-grey, ${unsafeCSS(REST_GREY)})`;
export const GOLD_VAR = css`var(--hair-gold, ${unsafeCSS(HAIR_GOLD)})`;
export const DEEP_GREEN_VAR = css`var(--hair-deep-green, ${unsafeCSS(DEEP_GREEN)})`;
export const DIAMOND_LONG_VAR = css`var(--hair-diamond-long, ${unsafeCSS(DIAMOND_LONG)})`;
export const DIAMOND_SHORT_VAR = css`var(--hair-diamond-short, ${unsafeCSS(DIAMOND_SHORT)})`;

/** HAIR's colours as custom properties (hair-colors.ts). The panel
 *  host (ha-panel-ir-devices.ts) declares them, so every surface under
 *  it reads one definition. */
export const hairTokens = css`
    :host {
        --hair-ember: ${unsafeCSS(EMBER)};
        --hair-ember-rgb: ${unsafeCSS(EMBER_RGB)};
        --hair-online: ${unsafeCSS(ONLINE_GREEN)};
        --hair-dull-gray: ${unsafeCSS(DULL_GRAY)};
        --hair-grey: ${unsafeCSS(REST_GREY)};
        --hair-picked: ${unsafeCSS(PICKED_GREEN)};
        --hair-deep-green: ${unsafeCSS(DEEP_GREEN)};
        --hair-gold: ${unsafeCSS(HAIR_GOLD)};
        --hair-diamond-long: ${unsafeCSS(DIAMOND_LONG)};
        --hair-diamond-short: ${unsafeCSS(DIAMOND_SHORT)};
    }
`;
/** The name the health round gave it. */
export const hairHealthTokens = hairTokens;

/** Selection on the pill, health on the dot (ember, 2026-10-19).
 *
 *  One fragment for every emitter and receiver chip: the device
 *  header's Emitters row, the Remote header's Receivers row, the
 *  emitter and receiver pickers and the Listen chip's offline ring. (The
 *  Devices tab's hardware cards carry health on their badges instead,
 *  in ember from the same token.) Each surface keeps its own dot size and its own
 *  "on" class for selection; this adds only the health states, and only
 *  to a dot that carries `online` or `offline`, so a filter chip's dot
 *  (Mirror, Closet) is never touched.
 *
 *    not selected, online   grey pill, solid dull green dot
 *    not selected, offline  grey pill, hollow dull ember ring
 *    selected, online       tone pill, bright green dot, glow
 *    selected, offline      ember edge and wash, bright ember ring, no glow
 *
 *  Bright means picked (owner, 2026-11-14): an unpicked chip's dot is
 *  its health color dulled toward gray, so "connected" never reads as
 *  "on". Rows with nothing to pick (a search list, a source row) take
 *  the dull dot too. Hollow keeps meaning offline everywhere, so the
 *  two states differ in shape as well as color.
 *
 *  The ring is a shape change as well as a colour change, so it reads
 *  for red-green colour blindness. It is one pixel wider than the
 *  surface's dot (--hair-ring, 7px here, 8px in the pickers). Glow is
 *  the mark of live and in use, so nothing offline glows.
 *
 *  Load it after the surface's own chip rules: its selected-state
 *  rules tie on specificity with them and win on order. */
export const healthDotStyles = css`
    .dot.online {
        background: ${ONLINE_DULL};
        box-shadow: none;
    }
    .dot.offline {
        box-sizing: border-box;
        width: var(--hair-ring, 7px);
        height: var(--hair-ring, 7px);
        background: transparent;
        border: 1.6px solid ${EMBER_DULL};
        box-shadow: none;
    }
    .on .dot.online {
        background: ${ONLINE_VAR};
        box-shadow: 0 0 5px color-mix(in srgb, ${ONLINE_VAR} 65%, transparent);
    }
    .on .dot.offline {
        background: transparent;
        border-color: ${EMBER_VAR};
        box-shadow: none;
    }
    /* The one alarm: selected and offline. */
    .on.down {
        border-color: color-mix(in srgb, ${EMBER_VAR} 60%, transparent);
        background: color-mix(in srgb, ${EMBER_VAR} 9%, transparent);
    }
    /* A dot outside a chip that names the one in use (hair-colors.ts
       dotClass): full colour, no glow, since no pill carries it. */
    .dot.bright.online {
        background: ${ONLINE_VAR};
    }
    .dot.bright.offline {
        border-color: ${EMBER_VAR};
    }
`;

/** The picker chip (chip and dot audit, owner 2026-11-14 19:15 PT): one
 *  anatomy for the emitter and receiver pickers, which each carried
 *  their own copy. A picked chip is filled in the panel's one picked
 *  green, the header rows' green, so a chip picked in a dialog and one
 *  picked on a header look the same. Load healthDotStyles after it.
 *
 *    .pchip            the pill
 *    .pchip.on         picked: green edge and wash
 *    .pchip .dot       the dot's size; health colours come from
 *                      healthDotStyles, rest grey from here
 */
export const pickerChipStyles = css`
    .pchip {
        display: inline-flex;
        align-items: center;
        gap: 7px;
        padding: 4px 11px 4px 9px;
        border: 1px solid var(--divider-color);
        border-radius: 14px;
        background: none;
        font-family: inherit;
        font-size: 12px;
        color: var(--secondary-text-color);
        cursor: pointer;
        transition: border-color 140ms ease, background 140ms ease,
            color 140ms ease;
    }
    .pchip:hover:not(:disabled) {
        border-color: var(--secondary-text-color);
    }
    .pchip:disabled {
        cursor: default;
        opacity: 0.55;
    }
    .pchip:focus-visible {
        outline: 2px solid #4dabf7;
        outline-offset: 2px;
    }
    .pchip .dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: ${GREY_VAR};
        flex: none;
    }
    .pchip.on {
        border-color: ${PICKED_VAR};
        background: color-mix(in srgb, ${PICKED_VAR} 14%, transparent);
        color: var(--primary-text-color);
    }
`;

export const headerChipStyles = css`
    /* The host fills the header's row column rather than shrinking
       to its own content: the label's fixed width plus a flexible
       chips column is the whole mechanism, and an inline-block host
       would collapse the flexible half. */
    :host {
        display: block;
    }
    .hdr-row {
        display: flex;
        align-items: flex-start;
        gap: 12px;
    }
    /* Fixed width comes from the consumer (labelWidth), so every row
       on a header shares one colon line. Right-justified against
       that width; padding-top lines the cap height up with the first
       row of chips rather than their box tops. */
    .hdr-row-label {
        flex-shrink: 0;
        text-align: right;
        padding-top: 5px;
        font-size: 0.66rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: var(--secondary-text-color);
        white-space: nowrap;
    }
    /* min-width: 0 is load-bearing -- without it the column takes a
       content-based minimum from its own nowrap chips and overflows
       sideways instead of wrapping in place. */
    .hdr-row-pills {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 7px;
    }
    .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 3px 10px 3px 8px;
        border: 1px solid var(--divider-color);
        border-radius: 14px;
        background: none;
        font-family: inherit;
        font-size: 11.5px;
        color: var(--secondary-text-color);
        cursor: default;
        transition: border-color 140ms ease, background 140ms ease,
            color 140ms ease;
    }
    .hdr-row-pills.expanded .chip {
        cursor: pointer;
    }
    .hdr-row-pills.expanded .chip:hover:not(:disabled) {
        border-color: var(--tone);
    }
    .chip:disabled {
        cursor: default;
        opacity: 0.55;
    }
    .chip.readonly {
        opacity: 0.7;
        cursor: default !important;
    }
    .chip-name {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        max-width: 160px;
    }
    .dot {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: ${GREY_VAR};
        flex: none;
    }
    .chip.on {
        border-color: var(--tone);
        background: color-mix(in srgb, var(--tone) 14%, transparent);
        color: var(--primary-text-color);
    }
    .chip.on .dot {
        background: var(--tone);
        box-shadow: 0 0 5px color-mix(in srgb, var(--tone) 65%, transparent);
    }
    .add-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 22px;
        height: 22px;
        border-radius: 50%;
        border: 1px dashed var(--divider-color);
        background: none;
        color: var(--secondary-text-color);
        font-size: 13px;
        line-height: 1;
        cursor: pointer;
        font-family: inherit;
    }
    .add-btn:hover:not(:disabled) {
        border-color: var(--tone);
        color: var(--tone);
    }
    .add-btn:disabled {
        cursor: default;
        opacity: 0.55;
    }
    /* Filter chips (chip size pass, 2026-10-17). The Mirror's and the
       Closet's filter rows, and the Closet picker in the Add Device
       dialog, wear this same .chip at this same size (22px: 3px of
       padding over 11.5px text, a 1px border, the 14px radius) instead
       of three bigger copies of their own. The "on" state and the dot
       are the ones above, toned by the consumer's --tone, as here.
       What differs is behaviour: a filter chip toggles on one tap, so
       it is clickable at rest and shows its tone on hover, where a
       header chip only does while its group is expanded. */
    .chip.filter {
        cursor: pointer;
    }
    .chip.filter:hover:not(:disabled) {
        border-color: var(--tone);
    }
    .chip.filter:disabled {
        cursor: default;
    }
    .chip.filter:focus-visible {
        outline: 2px solid #4dabf7;
        outline-offset: 2px;
    }
    /* The search box beside a filter row, at the chip's height, radius
       and text size, so each row reads as one height. A consumer with
       an icon inside the box keeps its own left padding. Written as
       input.chip-search so it also outranks the dialog styles' generic
       input[type="text"] rule in a component that loads those first
       (the Closet does). */
    input.chip-search {
        height: 22px;
        box-sizing: border-box;
        padding: 0 10px;
        border: 1px solid var(--divider-color);
        border-radius: 14px;
        background: none;
        color: var(--primary-text-color);
        font-family: inherit;
        font-size: 11.5px;
    }
    input.chip-search:focus {
        outline: none;
        border-color: var(--tone, var(--primary-color));
    }
    ${healthDotStyles}
`;

/* A receiver in a scope that Home Assistant no longer has (receiver
   scope). Grey, never ember: a dashed
   dull-grey edge, no wash, the id in italics, the word "gone" on the
   chip, and a slashed ring in the dot's slot, since there is nothing to
   be online or offline. Its x removes it. Shared by the header chips,
   the receiver picker and a trigger row's scope chip; no new colour. */
export const goneChipStyles = css`
    .gone {
        border: 1px dashed ${DULL_VAR} !important;
        background: none !important;
        color: var(--secondary-text-color) !important;
    }
    .gone .gone-name {
        font-style: italic;
    }
    .gone .gone-word {
        font-size: 10.5px;
        color: var(--secondary-text-color);
        flex: none;
    }
    .gone-mark {
        box-sizing: border-box;
        width: 8px;
        height: 8px;
        flex: none;
        position: relative;
        border: 1.3px solid ${DULL_VAR};
        border-radius: 50%;
    }
    .gone-mark::after {
        content: "";
        position: absolute;
        left: 2.1px;
        top: -1px;
        width: 1.3px;
        height: 8px;
        background: ${DULL_VAR};
        transform: rotate(45deg);
    }
    .gone-x {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 16px;
        height: 16px;
        margin: 0 -4px 0 0;
        padding: 0;
        border: none;
        border-radius: 50%;
        background: none;
        color: var(--secondary-text-color);
        font-family: inherit;
        font-size: 12px;
        line-height: 1;
        cursor: pointer;
        flex: none;
    }
    .gone-x:hover:not(:disabled) {
        background: color-mix(in srgb, ${DULL_VAR} 22%, transparent);
        color: var(--primary-text-color);
    }
    .gone-x:focus-visible {
        outline: 2px solid #4dabf7;
        outline-offset: 1px;
    }
    .gone-x:disabled {
        cursor: default;
        opacity: 0.55;
    }
`;

/** MDI menu-down and check (@mdi/js 7.4.47): the split chip's caret and
 *  a picked row's tick. */
export const SPLIT_CARET = "M7,10L12,15L17,10H7Z";
export const SPLIT_CHECK = "M21,7L9,19L3.5,13.5L4.91,12.09L9,16.17L19.59,5.59L21,7Z";

/**
 * The split chip's caret half and its menu's tick and rule, shared by
 * the capture-receiver chip (ir-capture-switch-menu.ts) and the
 * Mirror's Emitters and Receivers pills (ir-mirror-split-pill.ts), so
 * the two cannot drift. Colours come from the chip around the caret,
 * ``--split-fg`` and ``--split-bg``.
 */
export const splitCaretStyles = css`
    /* The caret half of the split chip: the chip's own colours,
       behind a thin divider. Visibly just the arrow plus 2px each
       side (owner bench, 2026-10-21); the ::before below is the
       24 by 24px hit area a thumb needs. */
    .caret-btn {
        position: relative;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        padding: 0 2px;
        border: none;
        border-left: 1px solid color-mix(in srgb, var(--split-fg, currentColor) 35%, transparent);
        border-radius: 0 4px 4px 0;
        font: inherit;
        color: var(--split-fg, var(--secondary-text-color));
        background: var(--split-bg, var(--secondary-background-color));
        cursor: pointer;
    }
    .caret-btn .caret {
        width: 13px;
        height: 13px;
        flex: none;
        margin: 0 -1px;
        fill: currentColor;
    }
    /* Invisible, centred on the caret, wider and taller than it. */
    .caret-btn::before {
        content: "";
        position: absolute;
        top: 50%;
        left: 50%;
        width: 24px;
        height: 24px;
        transform: translate(-50%, -50%);
    }
    .caret-btn.open,
    .caret-btn:focus-visible {
        outline: none;
        box-shadow: inset 0 0 0 1px var(--split-fg, var(--primary-color));
    }
    .caret-btn:disabled {
        cursor: not-allowed;
    }
    .menu {
        position: fixed;
        z-index: 20;
        min-width: 250px;
        max-width: min(340px, calc(100vw - 24px));
        background: var(--card-background-color);
        border: 1px solid var(--divider-color);
        border-radius: 8px;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
        padding: 6px 0;
        font-size: 0.85rem;
    }
    .check {
        width: 15px;
        height: 15px;
        flex: none;
        margin-left: auto;
        fill: var(--primary-color);
    }
    .div {
        height: 1px;
        background: var(--divider-color);
        margin: 5px 0;
    }
`;
