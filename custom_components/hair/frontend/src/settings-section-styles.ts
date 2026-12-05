/**
 * The settings dialogs' layout: one plain list, label left, control
 * right, as the Remote header's Receivers and Pin rows are.
 *
 * THE RULE. Nothing folds. A dialog's settings sit under small grey
 * group headings (.grp), one row each (.rowc): a label (.lab) in a
 * fixed column, and what is set (.val) beside it, followed by a grey
 * word or reading where one helps (.now). A row's help, one sentence or
 * none, goes under its value (.help). Below 400 px wide the label goes
 * above its control.
 *
 * ONE CONTROL. Every select, number field and sensor picker is the same
 * height and text size, and as wide as what it shows; a number field is
 * a fixed short width. Checkboxes and chevrons are greys.
 *
 * COLOUR. Greys only: names in the text colour, labels, readings, help
 * and chevrons in the secondary text colour, borders in the divider
 * colour, and focus in Home Assistant's primary colour, as every input
 * in the panel has it. A validation problem is a help line in Home
 * Assistant's error colour. A new setting adds a row and no colour of
 * its own.
 *
 * The device and Remote settings dialogs and the elements inside them
 * (ir-power-source-section.ts, ir-sensor-picker.ts) include these
 * styles.
 */
import { css, unsafeCSS } from "lit";

/** The one chevron, drawn as a mask so it takes a CSS colour. */
const CHEVRON = unsafeCSS(
    "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M7 10l5 5 5-5z'/%3E%3C/svg%3E\")",
);

export const settingsSectionStyles = css`
    :host {
        --settings-ctl-height: 26px;
        --settings-ctl-font: 12.5px;
    }

    /* The list, and the width its rows answer to. */
    .list {
        container-type: inline-size;
        margin-top: -8px;
    }
    .grp {
        margin: 14px 0 4px;
        padding-bottom: 4px;
        border-bottom: 1px solid var(--divider-color);
        font-size: 11px;
        font-weight: 600;
        letter-spacing: 0.05em;
        text-transform: uppercase;
        color: var(--secondary-text-color);
    }
    .rowc {
        display: grid;
        grid-template-columns: 132px minmax(0, 1fr);
        gap: 4px 12px;
        align-items: center;
        padding: 5px 0;
        font-size: 13.5px;
        color: var(--primary-text-color);
    }
    .rowc > .lab {
        font-size: 13px;
        color: var(--secondary-text-color);
        overflow-wrap: anywhere;
    }
    .rowc > .val {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        align-items: center;
        min-width: 0;
    }
    .rowc > .help {
        grid-column: 2;
    }
    .help {
        margin: 0;
        font-size: 12px;
        line-height: 1.4;
        color: var(--secondary-text-color);
    }
    .help.err {
        color: var(--error-color);
    }
    .now {
        font-size: 12px;
        color: var(--secondary-text-color);
    }
    @container (max-width: 400px) {
        .rowc {
            grid-template-columns: minmax(0, 1fr);
            gap: 3px;
        }
        .rowc > .help {
            grid-column: 1;
        }
    }

    /* The one control. */
    .val select,
    .val input[type="number"] {
        box-sizing: border-box;
        width: auto;
        max-width: 100%;
        height: var(--settings-ctl-height);
        padding: 0 9px;
        border: 1px solid var(--divider-color);
        border-radius: 6px;
        background: var(--card-background-color);
        color: var(--primary-text-color);
        font-family: inherit;
        font-size: var(--settings-ctl-font);
    }
    .val select {
        appearance: none;
        -webkit-appearance: none;
        padding-right: 24px;
        text-overflow: ellipsis;
    }
    .val input[type="number"] {
        width: 56px;
        text-align: right;
    }
    .val select:focus,
    .val input[type="number"]:focus {
        outline: none;
        border-color: var(--primary-color);
    }
    .val select:disabled,
    .val input:disabled {
        opacity: 0.5;
    }
    .val select option {
        color: var(--primary-text-color);
        background: var(--card-background-color);
    }
    .select-wrap {
        position: relative;
        display: inline-flex;
        max-width: 100%;
    }
    .select-chevron {
        width: 16px;
        height: 16px;
        flex: none;
        background-color: var(--secondary-text-color);
        -webkit-mask: ${CHEVRON} center / 16px no-repeat;
        mask: ${CHEVRON} center / 16px no-repeat;
        pointer-events: none;
    }
    .select-wrap .select-chevron {
        position: absolute;
        top: 50%;
        right: 5px;
        transform: translateY(-50%);
    }
    .val input[type="checkbox"] {
        width: 14px;
        height: 14px;
        margin: 0;
        accent-color: var(--secondary-text-color);
    }
    /* A checkbox and the words after it, one label. */
    .tick {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        cursor: pointer;
    }

    /* The footer's buttons and a row's (Make a Remote): the controls'
       height, greys but for Save. */
    .dialog-actions .action-btn,
    .val .action-btn {
        height: var(--settings-ctl-height);
        padding: 0 12px;
        border-radius: 6px;
        font-size: var(--settings-ctl-font);
        font-weight: 400;
        color: var(--primary-text-color);
        white-space: nowrap;
    }
    .dialog-actions .action-btn:hover:not(:disabled),
    .val .action-btn:hover:not(:disabled) {
        background: var(--secondary-background-color);
    }
    .dialog-actions .delete-btn {
        color: var(--secondary-text-color);
    }
    .dialog-actions {
        margin-top: 14px;
        padding-top: 12px;
    }
`;
