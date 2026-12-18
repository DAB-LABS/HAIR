/**
 * One pin's row, as both ends of a pin show it: the Device settings
 * dialog's PINNED REMOTES group (one row per Remote pinning the Device)
 * and the Remote settings dialog's PINNED DEVICES group (one row per
 * Device the Remote pins). A pin is one record whichever end edits it,
 * so the row is one too.
 *
 * The other end's name, one menu (send every press, send every press
 * but Power on a toggle-power device, or track only and send nothing;
 * what the choice does is the menu's tooltip), and after the menu, on a
 * pin that sends, the Ignore echoes box (GH #378), checked by default,
 * its hover line saying when to uncheck it. The rules are pin-mode.ts;
 * the look is the host dialog's settings-section-styles.ts.
 */
import { html } from "lit";
import { t } from "./localize.js";
import {
    pinModeChoices,
    pinModeShown,
    pinShowsIgnoreEchoes,
    type PinMode,
} from "./pin-mode.js";

export interface PinRowProps {
    /** A unique id for the menu, so the name labels it. */
    id: string;
    /** The other end's name: the Remote's on a Device, the Device's on
     *  a Remote. */
    name: string;
    mode: PinMode;
    ignoreEchoes: boolean;
    /** Whether the Device's power goes round on one button, which
     *  offers "every press except Power". */
    toggles: boolean;
    busy: boolean;
    onMode: (mode: PinMode) => void;
    onIgnoreEchoes: (ignore: boolean) => void;
}

export function renderPinRow(p: PinRowProps) {
    const choices = pinModeChoices(p.toggles);
    const mode = pinModeShown(p.mode, p.toggles);
    return html`
        <div class="rowc pin-row">
            <label class="lab pin-name" for=${p.id}>${p.name}</label>
            <span class="val">
                <span class="select-wrap">
                    <select
                        id=${p.id}
                        title=${t(`devsettings.pin_mode_${mode}_desc`)}
                        .value=${mode}
                        @change=${(e: Event) =>
                            p.onMode((e.target as HTMLSelectElement).value as PinMode)}
                        ?disabled=${p.busy}
                    >
                        ${choices.map(
                            (choice) => html`<option
                                value=${choice}
                                ?selected=${mode === choice}
                            >
                                ${t(`devsettings.pin_mode_${choice}`)}
                            </option>`,
                        )}
                    </select>
                    <span class="select-chevron" aria-hidden="true"></span>
                </span>
                ${pinShowsIgnoreEchoes(mode)
                    ? html`<label
                          class="tick pin-ignore-echoes"
                          title=${t("devsettings.pin_ignore_echoes_desc")}
                      >
                          <input
                              type="checkbox"
                              .checked=${p.ignoreEchoes}
                              @change=${(e: Event) =>
                                  p.onIgnoreEchoes((e.target as HTMLInputElement).checked)}
                              ?disabled=${p.busy}
                          />
                          <span class="now">${t("devsettings.pin_ignore_echoes")}</span>
                      </label>`
                    : ""}
            </span>
        </div>
    `;
}
