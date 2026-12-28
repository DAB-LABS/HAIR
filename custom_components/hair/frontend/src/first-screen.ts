/**
 * The Sniffer's first screen: the card it shows while it has no remote
 * cards, said for the receivers this install has. Pure, for the node
 * tests; ir-signal-monitor draws what ``firstScreen`` returns.
 *
 * The state is decided per pill (ir-listen-state.ts ``pillLook``), not
 * per medium:
 * - an "always" pill (look ``status``): an always-on infrared receiver;
 *   every code reaches HAIR, nothing to press;
 * - a "click" pill (``idle``, ``hearing``, and ``open`` or ``sweep``
 *   while its window is open): a new remote is filed only while its
 *   window is open, which a click on the pill does. An always-on radio
 *   receiver is one: it fires the codes HAIR knows, but files a new
 *   remote only inside its window;
 * - ``waiting``: a capture device with no switch chosen yet;
 * - ``offline``: the receiver does not answer.
 *
 * States:
 * - ``none``: no receiver at all;
 * - ``ready``: every usable pill is an always pill;
 * - ``click``: no always pill, at least one that needs a click (or one
 *   waiting for its switch);
 * - ``mix``: always pills and pills that need a click;
 * - ``offline``: every receiver is offline.
 * Offline pills are left out of the sentences while any pill is usable.
 *
 * Under the title the card has one group per medium that has a usable
 * receiver, infrared first. A group holds labelled lists: the pills
 * that always listen, the pills to click, and the capture devices that
 * wait for a switch. Each list has a label, a sentence that teaches
 * what to do, and its pills on a line of their own; a list shows only
 * when it has a pill. The window length and the frequency sit on the
 * inline pill, not in the sentence. Within one list, pills that show the
 * same name are named once (radio pills only when they are also on the
 * same frequency); a click on the one left acts on the first of them.
 * The radio group carries the frequency hint. The card ends
 * with the line about the remote's card.
 *
 * A sentence's words are a locale key; ``{use}`` in them stands for the
 * card button's own word, bold.
 */
import type { PillLook } from "./ir-listen-state.js";
import { hzToMhz } from "./rf-code.js";

/** "Which receivers work" and "How capturing works". */
export const RECEIVERS_DOC_URL = "https://github.com/DAB-LABS/HAIR#requirements";
export const CAPTURING_DOC_URL = "https://github.com/DAB-LABS/HAIR#capture-a-remote";

/** What the card reads of one pill above. */
export interface FirstPill {
    receiver: string;
    name: string;
    medium: "ir" | "rf";
    look: PillLook;
    /** The pill above is on screen (the Sniffer's filters can hide it). */
    shown: boolean;
    /** A radio pill's tuning, as its tune box reads it, or null. */
    tune: { form: string; now: { kind: string; hz: number | null } } | null;
    /** The window's length the pill shows, or null. */
    seconds: number | null;
}

/** A pill inside the card. */
export interface InlinePill {
    receiver: string;
    name: string;
    badge: "IR" | "RF";
    look: PillLook;
    /** "433.92" when the pill above shows a frequency number, else null. */
    mhz: string | null;
    /** The window's length the pill above shows, or null. */
    seconds: number | null;
    /** A radio pill that looks for the frequency itself. */
    sweep: boolean;
    /** An always pill: shown, never pressed. */
    always: boolean;
    /** A click runs the pill above's own press. */
    pressable: boolean;
}

/** One sentence of the card. ``count`` set means the key is a plural
 *  family. */
export interface FirstLine {
    key: string;
    params: Record<string, string>;
    count?: number;
}

export type FirstListKind = "always" | "click" | "waiting";

/** One labelled list: its label, its sentences, its pills. */
export interface FirstList {
    kind: FirstListKind;
    label: string;
    lines: FirstLine[];
    pills: InlinePill[];
}

/** One medium's part of the card: a heading and its lists. */
export interface FirstGroup {
    medium: "ir" | "rf";
    heading: string;
    lists: FirstList[];
    /** The frequency hint, under the lists, or null. */
    hint: FirstLine | null;
}

export type FirstState = "none" | "ready" | "click" | "mix" | "offline";

export interface FirstScreen {
    state: FirstState;
    title: { key: string; count?: number };
    body: { key: string; count?: number } | null;
    groups: FirstGroup[];
    /** The no-receiver hint, or null. */
    hint: FirstLine | null;
    /** The closing line about the remote's card, or null. */
    last: FirstLine | null;
    link: { key: string; href: string } | null;
}

const CLICK_LOOKS: readonly PillLook[] = ["idle", "hearing", "open", "sweep"];

function line(key: string, count?: number): FirstLine {
    return count === undefined ? { key, params: {} } : { key, params: {}, count };
}

/** Whether a radio pill looks for the frequency itself. */
function sweeping(pill: FirstPill): boolean {
    return pill.medium === "rf" && (pill.look === "sweep" || pill.tune?.now.kind === "sweep");
}

/** The frequency number a radio pill shows, or null ("auto", "band
 *  unknown", "Sweep", or not read yet). */
export function pillMhz(pill: FirstPill): string | null {
    if (pill.medium !== "rf" || !pill.tune) return null;
    const now = pill.tune.now;
    return now.kind === "hz" && now.hz ? hzToMhz(now.hz) : null;
}

/** The pill as the card shows it. */
export function inlinePill(pill: FirstPill): InlinePill {
    const always = pill.look === "status";
    return {
        receiver: pill.receiver,
        name: pill.name,
        badge: pill.medium === "rf" ? "RF" : "IR",
        look: pill.look,
        mhz: pillMhz(pill),
        seconds: pill.seconds && pill.seconds > 0 ? pill.seconds : null,
        sweep: sweeping(pill),
        always,
        pressable: pill.shown && CLICK_LOOKS.includes(pill.look),
    };
}

/** What a pill shows in a list: its name, and for a radio pill its
 *  frequency too. Two pills that show the same are one to the reader. */
function shownAs(p: FirstPill): string {
    if (p.medium !== "rf") return p.name;
    const now = p.tune?.now;
    const tuned = now ? `${now.kind}:${now.hz ?? ""}` : "";
    return `${p.name}\u0000${tuned}`;
}

/** One list's pills with a repeat dropped: the first of each name stays,
 *  in order. A radio pill repeats another only on the same frequency. */
export function onePerName(pills: FirstPill[]): FirstPill[] {
    const seen = new Set<string>();
    return pills.filter((p) => {
        const key = shownAs(p);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

/** The click list's sentences. Infrared: a short window. Radio: one
 *  frequency at a time; a sweeping pill adds how it finds the frequency,
 *  and when every pill sweeps that sentence stands alone. */
function clickLines(medium: "ir" | "rf", pills: FirstPill[]): FirstLine[] {
    if (medium === "ir") return [line("first.ir_click_text", pills.length)];
    const sweeps = pills.filter(sweeping).length;
    if (sweeps === pills.length) return [line("first.rf_sweep_text", sweeps)];
    const lines = [line("first.rf_click_text", pills.length)];
    if (sweeps) lines.push(line("first.rf_sweep_text", sweeps));
    return lines;
}

/** The hint: a radio click pill whose frequency can be changed (its
 *  tune box has a menu). */
function tuningHint(click: FirstPill[]): FirstLine | null {
    const changeable = click.some(
        (p) => p.medium === "rf" && p.tune !== null && p.tune.form !== "fixed" && p.tune.form !== "none",
    );
    return changeable ? line("first.hint_frequency") : null;
}

function list(kind: FirstListKind, lines: FirstLine[], pills: FirstPill[]): FirstList {
    const label = kind === "always"
        ? "first.label_always"
        : kind === "click" ? "first.label_click" : "first.label_switch";
    return { kind, label, lines, pills: pills.map(inlinePill) };
}

/** One medium's group, or null when it has no usable receiver. */
function group(medium: "ir" | "rf", usable: FirstPill[]): FirstGroup | null {
    const mine = usable.filter((p) => p.medium === medium);
    if (mine.length === 0) return null;
    const always = onePerName(mine.filter((p) => p.look === "status"));
    const click = onePerName(mine.filter((p) => CLICK_LOOKS.includes(p.look)));
    const waiting = onePerName(mine.filter((p) => p.look === "waiting"));
    const lists: FirstList[] = [];
    if (always.length) {
        lists.push(list("always", [line("first.always_text", always.length)], always));
    }
    if (click.length) lists.push(list("click", clickLines(medium, click), click));
    if (waiting.length) lists.push(list("waiting", [line("first.no_switch")], waiting));
    if (lists.length === 0) return null;
    return {
        medium,
        heading: medium === "ir" ? "first.ir_heading" : "first.rf_heading",
        lists,
        hint: medium === "rf" ? tuningHint(click) : null,
    };
}

const LAST = (): FirstLine => line("first.last_step");

/** The card for these pills. */
export function firstScreen(pills: FirstPill[]): FirstScreen {
    if (pills.length === 0) {
        return {
            state: "none",
            title: { key: "first.none_title" },
            body: { key: "first.none_body" },
            groups: [],
            hint: line("first.none_hint"),
            last: null,
            link: { key: "first.link_receivers", href: RECEIVERS_DOC_URL },
        };
    }
    const usable = pills.filter((p) => p.look !== "offline");
    if (usable.length === 0) {
        return {
            state: "offline",
            title: { key: "first.offline_title", count: pills.length },
            body: { key: "first.offline_body", count: pills.length },
            groups: [],
            hint: null,
            last: null,
            link: null,
        };
    }
    const always = usable.some((p) => p.look === "status");
    const needs = usable.some((p) => p.look !== "status");
    const state: FirstState = !needs ? "ready" : always ? "mix" : "click";
    const groups = (["ir", "rf"] as const)
        .map((medium) => group(medium, usable))
        .filter((g): g is FirstGroup => g !== null);
    return {
        state,
        title: { key: state === "ready" ? "first.ready_title" : "first.heard_title" },
        body: null,
        groups,
        hint: null,
        last: LAST(),
        link: { key: "first.link_capturing", href: CAPTURING_DOC_URL },
    };
}

/** A line's words cut at the tokens left in them (``{use}``), which
 *  the template draws itself. */
export type TextPart = { text: string } | { token: string };

export function splitTokens(words: string): TextPart[] {
    const out: TextPart[] = [];
    for (const piece of words.split(/(\{[a-z]+\})/)) {
        const token = /^\{([a-z]+)\}$/.exec(piece);
        if (token) out.push({ token: token[1] });
        else if (piece) out.push({ text: piece });
    }
    return out;
}
