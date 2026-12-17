"""Constants for the HAIR integration."""
from __future__ import annotations

from enum import StrEnum

DOMAIN = "hair"
STORAGE_KEY = "hair_devices"
STORAGE_VERSION = 1
# Bumped to 2 by the protocol pack: the Dyson rolling counter moved from
# the F byte's low two bits to its high two, so every stored DYSON row's
# function and counter have to be recomputed. The remap is a bijection
# and is NOT idempotent, so it runs from the store's migration hook,
# exactly once, rather than from the load-time backfill chain.
# Bumped to 3 by RF send: radio commands assigned before HAIR could send
# radio kept the default send_count of 1; they are seeded once from the
# frames their press carried (``rf_send.seed_stored_send_counts``). Run
# from the migration hook so a count of 1 a person sets later stays 1.
STORAGE_VERSION_MINOR = 3

CONF_EMITTER_ENTITY_ID = "emitter_entity_id"
CONF_DEVICE_TYPE = "device_type"
CONF_DEVICE_NAME = "device_name"
CONF_MANUFACTURER = "manufacturer"
CONF_MODEL = "model"
DEFAULT_CARRIER_FREQUENCY = 38000
DEFAULT_REPEAT_COUNT = 1
# Whole-frame "send N times" for a device command. Orthogonal to the NEC
# ditto repeat_count above: this loops the entire built frame, protocol-
# agnostically. 1 = transmit once (default). MAX_SEND_COUNT caps the value.
#
# SEND_REPEAT_GAP paces OLD ROWS ONLY -- a row with no stored
# send_spacing_ms, which is every row until somebody saves it. Those take
# the frame-outer loop they always took, and this is the sleep between
# frames. It is NOT what sets the spacing a receiver sees: the measured
# start-to-start is the block plus the 50ms terminator plus about 60ms of
# pipeline, and this sleep sits inside that (bench 2026-09-08). A row that
# carries a spacing value builds its repeats into ONE timing list instead,
# and the only place this constant still applies to such a row is the
# incapable-emitter branch of its plan (send_plan.py), where a bundle
# cannot be delivered and the frames go out one at a time exactly as they
# do today.
MAX_SEND_COUNT = 10
SEND_REPEAT_GAP = 0.1

# --- Send spacing (bundled whole-frame repeats) -----------------------------
# Bounds for a row's stored ``send_spacing_ms``, start-to-start over the
# stripped block. Validated in ONE place (the websocket save doors and the
# wig reader); the editor reads them off the payload rather than hardcoding.
SEND_SPACING_MIN_MS = 20
SEND_SPACING_MAX_MS = 1000

# --- Grouped signals ----------------------------------------------------------
# A grouped command runs other commands in order with a delay between
# them (grouped-signals.md). The delay is counted from the END of the
# previous step's signal, not its start: the blasters accept a code
# before they finish sending it, and a long frame or a burst of Send
# times can stay on the air for up to SEND_AIR_TIME_MAX_MS after that.
# The floor is the quiet the transmit gate already leaves between two
# blasters (EMITTER_STAGGER_GAP_S), which also covers the pipeline
# wobble the bench measured and keeps two steps' Mirror echoes apart.
GROUP_DELAY_MIN_MS = 300
GROUP_DELAY_MAX_MS = 60_000
# A new step starts at the floor, with its minus greyed, so the row
# shows it can only go bigger.
GROUP_DELAY_DEFAULT_MS = 300
GROUP_MAX_STEPS = 20
# Delays plus each step's air time. Stops a typo turning a button into a
# ten-minute job; a button press waits for the whole run.
GROUP_RUN_MAX_MS = 120_000
# Floor for the silence inserted between blocks. A spacing shorter than the
# block itself cannot be honoured -- the code is simply longer than the
# number -- so the blocks go out back to back separated by this much and
# the editor says so.
SEND_SILENCE_FLOOR_US = 10_000
# Ceiling on the REAL air time of one send: count x block + (count - 1) x
# silence. Ditto frames live inside the block, so this sees them, which is
# what keeps a 20-ditto row at 10 sends from becoming a 21 second burst.
SEND_AIR_TIME_MAX_MS = 3000
# Measured pipeline overhead between whole-frame sends on the old path
# (HA call, API, emitter queue): the mean of the bench residual, which
# spans roughly -25 to +120ms per gap. Good enough to LABEL an estimate,
# never good enough to hit a target with a sleep -- so this is used by the
# editor's estimate and by mint, and never in the send path.
PIPELINE_MS = 60
# Per-platform ceilings on one bundled call. ESPHome takes a raw timing
# list over its protobuf API and is bounded by entry count; Broadlink is
# bounded by packet BYTES, not by any per-value limit (its per-value
# ceiling is about 2.0s, far above SEND_SPACING_MAX_MS).
SINGLE_LIST_MAX_ENTRIES = 2000
BROADLINK_MAX_PACKET_BYTES = 1500  # provisional, to be set by bench B4
# Slack added to every echo window on top of the send's own planned air
# time, so a burst whose last frame arrives late still lands inside its
# ticket's life. Covers the measured per-gap residual (roughly -25 to
# +120ms) with room for a slow emitter queue.
MIRROR_ECHO_MARGIN_S = 0.5

# Garbled-echo swallow (shampoo, owner design 2026-07-18). When HAIR's
# own send comes back damaged -- merged tail, truncated head, shard --
# it decodes as nothing, misses the identity claim, and would mint a
# junk Sniffer row. An unclaimed, UNDECODABLE capture arriving inside
# the send window is swallowed as a garbled echo when its S/L pattern
# fuzzy-matches a live expectation's transmitted pattern within this
# edit-distance ratio (edits / capture length). Captures that decode
# cleanly are NEVER swallowed regardless of similarity: a clean decode
# with a non-matching fingerprint is a real, different signal (e.g. the
# user pressing candles-off two seconds after testing candles-on).
ECHO_GARBLE_SIMILARITY = 0.35

# Minimum quiet time (seconds) between HAIR-originated transmissions on
# DIFFERENT emitters. Two blasters keying up at once superimpose their
# marks and spaces at any receiver in range of both; the hybrid arrives
# as a valid pulse train that decodes as nothing, fails the echo claim,
# and mints a junk Sniffer row (owner bench 2026-07-18: dual-emitter
# test of a SAMSUNG32 signal). Enforced by tx_gate.gated_send, measured
# from the previous send's service ack.
#
# MINIMUM, not the whole answer. The ack says the blaster accepted the
# bytes, not that it finished radiating them, so this figure is only an
# allowance for an ordinary frame's post-ack transmit time. A send that
# knows its own PLANNED air time hands it to the gate, which holds for
# max(this, that) instead -- a bundled burst keeps the air for over a
# second and this constant alone would let the next emitter talk over
# its tail (send spacing, GH #151). Same-emitter pacing (SEND_REPEAT_GAP)
# is untouched -- devices queue their own back-to-back sends.
EMITTER_STAGGER_GAP_S = 0.3

# Maximum delay (seconds) between a captured main frame and any NEC ditto from
# the same source device for the ditto to attribute to that frame. NEC dittos
# arrive every ~110ms; this 1.0s window covers up to ~9 consecutive dittos,
# enough for an intentional press-and-hold. Longer than that is treated as a
# fresh unrelated press.
REPEAT_ATTRIBUTION_WINDOW = 1.0

# The infrared receiver callback's answer (Home Assistant 2027.1): whether
# HAIR recognized the frame. The echo of HAIR's own send counts as
# recognized; this is the one switch if that should change.
RECEIVER_ECHO_RECOGNIZED = True
# The radio receiver callback's answer for the later frames of one press
# (a held button, the repeats a remote sends anyway): the same as the
# first frame's while this is True; False after the first when it is
# False. One switch while the rule for repeats is settled.
RF_RECEIVER_REPEATS_RECOGNIZED = True

# Maximum delay (seconds) between two successive attributed dittos in the same
# burst. NEC dittos arrive ~110ms apart; > 250ms means the burst is over and
# the next short signal starts a new orphan burst. Closes the cross-remote
# attribution edge case (see ditto-count plan Section 1).
DITTO_INTER_FRAME_MAX_S = 0.25

# Maximum ditto count exposed in the UI. Mirrors MAX_SEND_COUNT for symmetric
# clamping. NEC has no hard spec ceiling, but 20 covers an intentional 2-second
# hold-down and prevents pathological values.
MAX_DITTO_COUNT = 20

PLATFORMS = ["remote", "media_player", "climate", "fan", "light", "switch", "cover"]

PANEL_URL = "hair"
PANEL_TITLE = "HAIR"
PANEL_ICON = "mdi:remote"

WS_PREFIX = "hair"

EVENT_SIGNAL_DETECTED = f"{DOMAIN}_signal_detected"
EVENT_SIGNAL_REMOVED = f"{DOMAIN}_signal_removed"
# Fired when HAIR takes a code from a receiver: a Sniffer row minted or
# bumped, or a trigger matched (RF hear fix round 1). Carries
# {receiver_entity_id}; the Sniffer's receiver pills bloom on it. Never
# fired for a code HAIR drops (noise, a new radio code with the window
# closed), and throttled per receiver.
EVENT_RECEIVER_HEARD = f"{DOMAIN}_receiver_heard"
RECEIVER_HEARD_MIN_GAP_S = 0.3
# Fired when a signal's assignment set changes (assign, or a device command
# referencing it is added/removed). Carries {signal_fingerprint}. Lets other
# browser tabs refresh the green Assign badge and yellow trigger dot live.
EVENT_SIGNAL_UPDATED = f"{DOMAIN}_signal_updated"
# Fired (rate-limited) when a signal arrives whose device fingerprint is in
# the persisted dismiss set. Drives the Sniffer's "Show Dismissed" button
# glow + dot indicator so users can tell that dismissed remotes are still
# active without bringing those signals back into the live feed.
EVENT_DISMISS_ACTIVITY = f"{DOMAIN}_dismiss_activity"

# ---------------------------------------------------------------------------
# Receiver mode detection
# ---------------------------------------------------------------------------
# Legacy ESPHome event bus bridge (pre-2026.6).
LEGACY_ESPHOME_IR_EVENT = "esphome.remote_received"
# Native infrared receiver API (HA 2026.6+).
NATIVE_RECEIVER_AVAILABLE = "native_receiver_available"

# ---------------------------------------------------------------------------
# Signal Monitor
# ---------------------------------------------------------------------------
SIGNAL_STORAGE_KEY = "hair_unknown_signals"
SIGNAL_STORAGE_VERSION = 1
# The unknown-signal catalog does its schema evolution with load-time
# backfills, so this minor version exists only for changes a backfill
# cannot express. 2 is the Dyson counter split: see STORAGE_VERSION_MINOR.
SIGNAL_STORAGE_VERSION_MINOR = 2
SIGNAL_BUFFER_MAX_DEVICES = 500
# Signal caps (GH #72, 2026-07-29). Ambient noise on a subscribed RF
# receiver minted 104k signals / 340MB / 500 phantom remotes in 33
# hours on one install, and the load-time heal froze HA for ~15 min
# per boot at that size. The device cap above held; per-signal growth
# was unbounded (largest phantom device: 40,779 rows). A real remote
# stays far below 200 distinct signals (a full AC matrix is ~100).
# Sniffed only; clipped/plucked remotes are user creations and exempt.
SIGNAL_MAX_SIGNALS_PER_DEVICE = 200
SIGNAL_MAX_TOTAL_SIGNALS = 20000
SIGNAL_EVICT_AGE_DAYS = 30
SIGNAL_EVICT_MIN_HITS = 5
# How many presses a sniffed remote needs before the Sniffer lists its
# card. One: a code only reaches the catalog through a capture window (or
# matches a row already there), so the first press is the user's own.
SIGNAL_CLUSTER_THRESHOLD = 1
SIGNAL_REPEAT_SUPPRESS_MS = 300
# One press heard by several receivers reaches the catalog row as one
# capture per receiver, close together. Captures this close to the
# row's previous one gather into the same ``last_heard_by`` list.
HEARD_BY_PRESS_S = 1.0
SIGNAL_SAVE_DEBOUNCE_S = 30
SIGNAL_SAVE_MAX_DELAY_S = 300
SIGNAL_RATE_LIMIT_PER_SEC = 10
SIGNAL_WS_PUSH_RATE_LIMIT = 5
SIGNAL_RAW_QUANTIZE_BIN_US = 50
SIGNAL_RAW_FINGERPRINT_LEN = 64

# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------
# min_hits accumulation window, anchored at the FIRST press of a chain
# (v0.6.6): all min_hits presses must land within this many seconds of the
# first one, exactly as the trigger dialog's "within 5s" copy states. A
# press arriving after the window closes starts a fresh chain. (Pre-0.6.6
# the window slid on every press, letting slow chains accumulate across an
# unbounded total span.) Distinct from MULTI_RECEIVER_DEDUP_WINDOW_S below,
# which collapses one physical press seen by several receivers.
TRIGGER_HIT_RESET_WINDOW_S = 5
EVENT_TRIGGER_FIRED = f"{DOMAIN}_trigger_fired"
# A matrix Remote heard one of its own lattice states (signpost 4,
# Track M). Its own event, not a trigger fire: the lattice never
# auto-mints trigger rows, so there is no trigger_id to carry, and an
# automation keys on the coordinates instead (mode / fan / swing /
# temperature, or power). Payload also carries the v0.5.7 location
# trio, resolved the same way a fire resolves it.
EVENT_STATE_HEARD = f"{DOMAIN}_state_heard"
# Alias history cap (Trigger Remotes signpost 1, device_trigger rename
# tolerance). A renamed trigger retires its old name here so a device
# trigger's stored subtype (the automation editor's dropdown never stores
# an ID, only the display name) keeps resolving after any number of
# renames. Capped and FIFO-trimmed from the oldest end so a trigger that
# gets renamed constantly does not grow this list unbounded; 10 covers any
# realistic rename history with room to spare.
TRIGGER_ALIAS_HISTORY_MAX = 10
# Trigger dedup window (v0.5.7, resized v0.5.8). A single physical press
# captured by several receivers within this window counts as one press per
# (trigger, fingerprint): it increments a trigger's hit state once and fires
# each matching trigger at most once. Composes with min_hits (distinct
# presses still accumulate).
#
# Since v0.5.8 the window SLIDES (each suppressed capture refreshes it), so it
# must only cover the gap BETWEEN consecutive frames of one press, not the
# whole burst. It is sized against the widest inter-frame gap we know of:
# Sony SIRC repeats a full frame about every 45ms while a button is held.
# 100ms leaves real headroom for a jittery receiver without approaching a
# human double-press interval (150ms+ between distinct presses, since a
# release and re-press cannot happen faster).
MULTI_RECEIVER_DEDUP_WINDOW_S = 0.100

# The matrix listener's own window (owner ruling 2026-08-18, after the
# dress rehearsal): ONE PRESS IS ONE EVENT. An AC state frame is not a
# repeat frame the way Sony's is -- the code is two complete frames of
# one press, and the bench measured them arriving 103 to 148 ms apart
# through a real receiver, just outside the 100 ms above. Every press of
# a two-frame cell therefore fired hair_state_heard twice and saved the
# store twice. Nobody could see it before the receiver-tolerant tier,
# because these codes never matched at all over the air.
#
# 400 ms, RAISED FROM 300 (owner ruling 2026-08-18, second bench pass).
# Fifty presses through the ESPHome transmitter put 29 of 30 AC presses
# inside 300 ms and one at 330, which counted twice. A human cannot
# release and re-press an air conditioner's handset inside 400 ms, so
# the wider window costs nothing real and turns that split into the
# non-event it always was.
#
# Keyed on (remote, cell) rather than the remote alone, so a deliberate
# change of state inside the window -- cool 23 then off -- is still two
# events.
MATRIX_STATE_DEDUP_WINDOW_S = 0.400

# Trigger fire dedup (owner ruling 2026-08-18, after the regression bench).
# ONE TAP IS ONE FIRE, including on a handset that repeats the whole frame
# while the button is down.
#
# The bench measured a Samsung32 handset repeating its full frame every 102
# to 119 ms on an ordinary tap. That sits just outside the 100 ms
# MULTI_RECEIVER_DEDUP_WINDOW_S the trigger path used to borrow, so a single
# tap fired two to four times, and which it was came down to about ten
# milliseconds of jitter. Sony's 45 ms repeats were the only spacing that
# window was ever sized against; a full-frame repeater was not.
#
# ANCHORED, NOT SLIDING. The stamp is written only when a capture is allowed
# through, never when one is suppressed. That is the difference that makes a
# held button usable: with a sliding window a hold is one fire for as long as
# the frames keep coming, and the release is invisible; anchored, the window
# expires on schedule and the next repeat re-fires.
#
# 300 ms (owner ruling 2026-08-18, second pass and CONFIRMED on a third:
# 300 stands. A later bench tap whose frames spanned 318 ms fired twice,
# which is the rule working -- the boundary moves under the thumb wherever
# it is put, and 400 would collide with MATRIX_STATE_DEDUP_WINDOW_S).
# Sized by measurement, twice. At 250 the bench ran three Volume Up taps
# whose frame trains were 219, 213 and 215 ms -- every one folded to a
# single fire, but with only 30 ms of margin. A Volume Down tap in the same
# session ran 254 ms and fired twice, six milliseconds outside the window.
# 300 covers the whole measured spread of a deliberate tap and still sits
# far below a release-and-re-press, which cannot happen faster than about
# 150 ms and in practice is far slower.
#
# The other reason for 300: it is SIGNAL_REPEAT_SUPPRESS_MS. The Sniffer
# already counted one tap once while the trigger path counted it twice, and
# the two disagreeing about what a press was is exactly the fault this
# constant exists to fix. Three gates remain -- the Sniffer at 300, this at
# 300, the matrix at 400 -- and a unified capture stage is expected to
# supersede all three; until then these two at least agree.
#
# What it costs a held button: the cadence is whenever the first frame
# past the window arrives, so it follows the handset's own repeat rate.
# At the measured 100-110 ms that is one fire every 324 to 400 ms, between
# 2.5 and 3 a second (at 250 ms the bench measured seven fires across a
# two-second hold, 318 ms apart). A held volume button simply steps a
# little slower.
#
# Composes with MATRIX_STATE_DEDUP_WINDOW_S above: the mechanism is shared and
# the window is chosen per row. A row that is BOTH file-sourced and multi-frame
# keeps the wider 400 ms (its two frames can be 148 ms apart and it has no
# repeat behaviour to preserve); every other row gets this one. The wider
# window always wins where it applies.
TRIGGER_FIRE_DEDUP_WINDOW_S = 0.300

# PRESS CUES (GH #237). The windows above are timing alone, and a quick
# double press lands inside them: the second press is counted as a repeat
# of the first. Some protocols say in the frame itself that a new press
# began, and press_cues.py reads that before the windows do:
#
# - Rule N, the NEC-style protocols. A held button sends one full frame
#   and then short dittos, which never reach the windows (they are
#   dropped as repeats before decode). So a second full frame of the same
#   button, more than one repeat period after the first, is a new press.
#   A full frame sooner than that is a remote that repeats whole frames
#   (a Pioneer decodes as NEC and repeats every 89 ms); that button is
#   remembered as such and left to the windows from then on.
# - Rule T, the toggle protocols. The toggle bit flips on every press, so
#   a frame whose toggle differs from the previous one is a new press.
# - Rule J, JVC. Only the first frame of a press carries the leader, and
#   a capture decodes as JVC only when it has one.
#
# A cue only ever says "new press" or nothing. Nothing leaves the windows
# exactly as they were, so a capture that counts today still counts.
#
# The periods are each protocol's repeat period, start to start, from its
# decoder (NEC, Apple and NEC42 108 ms; RC5 and Marantz 114; RC6 107;
# Nokia32 about 100; JVC 41 to 58 with a fixed 23.6 ms leadout, so its
# longest). No cue fires sooner than PRESS_CUE_REPEAT_FACTOR periods after
# the previous frame: 1.2 leaves room for receiver jitter (Samsung32's
# 108 ms period measured 102 to 119 ms on the bench) and stays under the
# quickest double press a hand makes (130 ms for NEC, where the frame alone
# takes 67.5 ms to send). Rule N also reads that same bound as the line
# between "repeats whole frames" and "a new press".
#
# Kaseikyo is left out on purpose: most Panasonic remotes repeat the
# whole frame, so its full frames say nothing about a press without a
# repeat marker to learn from.
PRESS_CUE_REPEAT_FACTOR = 1.2
PRESS_CUE_REPEAT_PERIOD_S: dict[str, float] = {
    "NEC": 0.108,
    "APPLE": 0.108,
    "NEC42": 0.108,
    "NEC42EXT": 0.108,
    "RC5": 0.114,
    "MARANTZ": 0.114,
    "RC6": 0.107,
    "NOKIA32": 0.100,
    "JVC": 0.058,
}
PRESS_CUE_DITTO_PROTOCOLS = frozenset({"NEC", "APPLE", "NEC42", "NEC42EXT"})
PRESS_CUE_TOGGLE_PROTOCOLS = frozenset({"RC5", "MARANTZ", "RC6", "NOKIA32"})
PRESS_CUE_LEADER_PROTOCOLS = frozenset({"JVC"})
# How long a button's last frame is remembered on a receiver. Ten minutes
# keeps a learned "repeats whole frames" in mind across a session of use;
# a button not heard for longer is judged by the windows alone on its
# first frame back, which is what happens today.
PRESS_CUE_TTL_S = 600.0

# HELD BUTTONS (phase 1). Each trigger has a Button entity beside it
# whose events are Home Assistant's standard button types, so its
# Button pressed, Button held, Hold ended and Is being held work on any
# remote HAIR hears. hold_tracker.py decides them from timing alone,
# never from the protocol, and only reads captures.
#
# A press is HELD once its signal has been on the air for
# HOLD_MIN_S, or for HOLD_FIRST_FACTOR times its first capture when
# that is longer: an air conditioner message of about 300 ms that the
# handset sends two or three times must never read as a hold, and no TV
# or radio remote's first capture comes near 125 ms.
HOLD_MIN_S = 0.5
HOLD_FIRST_FACTOR = 4.0
# A press is OVER when nothing has arrived for the release gap:
# HOLD_RELEASE_FACTOR times the press's median gap between frames,
# never under HOLD_RELEASE_MIN_S (Wi-Fi jitter: a 50 ms train arrives
# 7 to 119 ms apart through an ESPHome proxy) and never over
# HOLD_RELEASE_MAX_S. 2.5 periods: one dropped frame keeps the press.
HOLD_RELEASE_MIN_S = 0.25
HOLD_RELEASE_FACTOR = 2.5
HOLD_RELEASE_MAX_S = 1.0
# A radio press from a board that hands over one frame per capture
# (a burst, rf_burst) keeps at least this long a release gap: such a
# board misses a few copies mid-hold, and at 0.25 s a hole of three
# missed frames would close a hold as a tap before it was held. Only
# the Button entity's Pressed waits longer; the trigger fires at the
# burst's vote as before.
HOLD_RADIO_RELEASE_MIN_S = 0.6
# And such a press is HELD only once it has aired this long: a remote
# that sends a fixed burst of about half a second however long its
# button is down airs 0.4 to 0.7 s as a board with jitter hands it
# over, which HOLD_MIN_S made a coin toss between Pressed and Held. A
# remote that repeats while held is Held once it has aired this long.
HOLD_RADIO_HOLD_MIN_S = 0.8
# And at least this many times the code's own length (the first capture,
# or its repeat period): an air conditioner handset that sends its
# 300 ms message again after a 100 ms pause sends one press.
HOLD_UNIT_PAUSE_FACTOR = 1.5
# Home Assistant ends a hold after 30 s (button.const.HOLD_TIMEOUT);
# HAIR says Released at the same moment, so the two agree.
HOLD_TIMEOUT_S = 30.0
# A press a hold receiver hears (hold_ear.py) is over at the first of:
# the main receiver's capture, HOLD_EAR_MAIN_GRACE_S after it arrives
# unless the hold receiver hears the button again by then (a main
# receiver that hands over each repeat on its own, or a full buffer
# handed over before the release); or HOLD_EAR_QUIET_S with nothing from
# the hold receiver, when the main receiver's capture never comes. An
# ESPHome board can hand a long hold's captures over in bunches about a
# second apart (bench, 12-11), so the quiet has to outlast one.
HOLD_EAR_MAIN_GRACE_S = 0.25
HOLD_EAR_QUIET_S = 1.2
# Inside that grace, only a hold receiver frame this soon after the main
# capture continues the press: about one repeat period, the most a real
# continuation takes (an NEC repeat about 40 ms after it, a full buffer
# handed over mid-hold about 108 ms). A later frame is the next press.
HOLD_EAR_CONTINUE_S = 0.15
# The repeat period a hold receiver's arrivals can stand for, at most:
# frames of one press that land in different bunches would otherwise
# stretch a tap past the hold threshold.
HOLD_EAR_PERIOD_MAX_S = 0.15
# The Button entity's event types: Home Assistant's standard ones, shown
# as "Pressed", "Held" and "Released" by the translations.
BUTTON_EVENT_PRESSED = "single_press"
BUTTON_EVENT_HELD = "long_press_start"
BUTTON_EVENT_RELEASED = "long_press_end"
BUTTON_EVENT_TYPES = (BUTTON_EVENT_PRESSED, BUTTON_EVENT_HELD, BUTTON_EVENT_RELEASED)

# Pronto S/L classification threshold (in Pronto timing units).
# Timing words below this are "short" (S), above are "long" (L).
# Real-world IR remotes cluster around ~0x20 (short) and ~0x40 (long)
# with a clear gap between ~0x24 and ~0x3D.
PRONTO_SL_THRESHOLD = 0x30
# Timing words above this are treated as end-of-signal gaps.
# Must be high enough to include NEC/Samsung/JVC/LG lead-in marks
# (0x100-0x200 range) but low enough to catch real inter-frame gaps
# (typically 0x0800+).
PRONTO_GAP_THRESHOLD = 0x0400
# Number of S/L pairs from the preamble used for device grouping.
PRONTO_DEVICE_PREAMBLE_PAIRS = 1
# NEC-family address length in burst pairs (8 address bits = 8 pairs).
# Used for device grouping when a lead-in mark is detected.
PRONTO_NEC_ADDRESS_PAIRS = 8
# Byte-hash quantization bin, in Pronto timing units (carrier cycles).
# The byte hash is a tiebreaker layered on top of the S/L fingerprint:
# two signals that share an S/L pattern but differ in their quantized
# timing bytes are stored as distinct signals rather than merged. Each
# timing word is rounded to the nearest multiple of this bin before
# hashing. N=20 is empirically the only bin size that collapses
# same-button captures across NEC, RC-5, Sony SIRC, and Samsung at
# typical receiver jitter (+/-3 cycles) while still distinguishing
# protocols whose long pulse sits below PRONTO_SL_THRESHOLD (Panasonic
# at 46 cycles, TCL112 at 40). Boundary placement matters more than bin
# width; do not retune without re-running the protocol-matrix sweep.
# Exposed as a tunable for unusually noisy capture environments.
PRONTO_BYTE_HASH_BIN = 20
ASSIGN_SERVICE_TIMEOUT_S = 10

# ---------------------------------------------------------------------------
# Protocol decode (infrared-protocols integration, v0.4.0 Phase A)
# ---------------------------------------------------------------------------
# Canonical string form of a decoded signal's identity, used as the
# decoded_fingerprint for decoded-first matching. The address is always
# rendered as 16-bit (the library emits a 16-bit NEC address; standard
# 8-bit NEC has high byte == ~low) and the command as 8-bit. Example for
# NEC(address=0xFB04, command=0x08): "NEC:0xFB04:0x08".
DECODED_FINGERPRINT_FORMAT = "{protocol}:{address:#06x}:{command:#04x}"
# Protocol-family label stored in decoded_protocol for NEC-family signals.
DECODED_PROTOCOL_NEC = "NEC"

# ---------------------------------------------------------------------------
# Plucker (vendor code import via observer emitter, v0.5.0)
# ---------------------------------------------------------------------------
# Per-pluck capture window. The vendor service call is awaited (blocking),
# so happy-path captures land synchronously within the await; this timeout
# is the safety net for a vendor call that returns without dispatching a
# Command to the HAIR Tweezer.
PLUCK_TIMEOUT_S = 5
# Marker attribute set on the HAIR Tweezer observer-emitter entity so HAIR
# can filter it out of its own emitter pickers while leaving it visible to
# HA's general infrared emitter list (vendor services must be able to target
# it).
TWEEZER_OBSERVER_ATTR = "hair_observer"

# --- The Mirror (v0.6.6) ----------------------------------------------------
# Synthetic Sniffer-store device that logs every HA-originated IR
# transmission (send-time rows; echoes enrich with heard_by). Rendered by
# the Mirror tab; the Sniffer filters it out of its own feed.
MIRROR_DEVICE_FP = "hair-mirror"
MIRROR_DEVICE_LABEL = "Mirror"

# --- Fitting REPLACE (Smart Perm) -------------------------------------------
# How long the fitting dialog's LISTEN window stays armed waiting for the
# user to press the real remote at a receiver. Long, because the flow is
# "read which state to set, walk to the unit, set it, aim, press" -- the
# capture dialog's tighter window suits a user already holding the remote.
FITTING_LISTEN_TIMEOUT_S = 60.0
# How long after a send (or a foreign emitter beacon) an arriving capture
# may still be claimed as that send's echo. Generous for slow emitters
# (Broadlink queueing) and multi-frame sends.
MIRROR_ECHO_TTL_S = 2.5
# A state beacon on an emitter within this window of HAIR's own recorded
# send on that emitter is HAIR's own beacon, not a foreign integration's.
# 3.0s, not 1.0: the mark is set BEFORE the send loop, and a queued
# Broadlink can take over a second to actually transmit and write its
# state -- at 1.0s the bench caught HAIR mistaking its own send for a
# foreign integration's (which then claimed stray captures as echoes).
# Matches the echo TTL's generosity for slow emitters.
MIRROR_OWN_BEACON_WINDOW_S = 3.0
# Pinned-remote echo defense (signpost 4, Track 3a). A ticket is armed
# by the emitter's own state beacon, which core writes on every
# platform send. PINNED_TICKET_ARM_FALLBACK_S arms it anyway if no
# beacon arrives: an emitter that never writes state would otherwise
# leave the ticket dead and the echo unsuppressed, which is the
# failure mode that breeds a loop. The fallback is still strictly
# after the send began, so pre-send frames can never spend a ticket.
PINNED_TICKET_ARM_FALLBACK_S = 1.5
# The post-send identity guard: how long after the beacon a capture of
# a just-sent identity is echo-classified regardless of ticket
# accounting. The ticket does the precise per-receiver bookkeeping for
# heard_by; this is the safety floor under it. Bench-tuned.
PINNED_ECHO_GUARD_S = 1.0
# Loop breaker. More than PINNED_LOOP_MAX_SENDS retransmits for one
# remote/device/command inside PINNED_LOOP_WINDOW_S cuts that binding
# for PINNED_LOOP_COOLDOWN_S. Deliberately blunt: a runaway and an
# implausibly long button hold look alike from the dispatcher, so the
# threshold sits above any plausible hold and below a loop's runtime.
# The observed runaway ran at ~0.63 s per send, which trips this in
# about thirteen seconds instead of the forty-plus it actually ran.
PINNED_LOOP_WINDOW_S = 20.0
PINNED_LOOP_MAX_SENDS = 20
PINNED_LOOP_COOLDOWN_S = 60.0
# A PIN WITH IGNORE ECHOES UNCHECKED (GH #378). Its remote's receivers
# no longer swallow its relays' echoes, so a tapped or held button
# relays two or three times a second, and only a loop's reliance on its
# own relays tells it apart (pin_retransmit's docstring): after
# PINNED_PROBE_AFTER relays in a chain, fires are held back until the
# last send has been off the air for PINNED_PROBE_MARGIN_S, and a fire
# within PINNED_PROBE_S after that proves a hand (PINNED_PROBE_S after a
# send leaves the air also ends a chain). PINNED_SILENT_PROBES_WARN
# probes that hear none, each within PINNED_SILENT_PROBES_DECAY_S of the
# last, warn. Under the probe, a chain is cut after PINNED_CHAIN_MAX_S,
# and the rate backstop for such a pin is its own, above the ~180 sends
# a held button makes in a minute (a fire every 0.33 s), so a hold runs
# the full minute and the backstop only meets a loop faster than a hand.
# Bench-tuned.
PINNED_PROBE_AFTER = 8
PINNED_PROBE_MARGIN_S = 0.5
PINNED_PROBE_S = 1.5
PINNED_SILENT_PROBES_WARN = 3
PINNED_SILENT_PROBES_DECAY_S = 600.0
PINNED_CHAIN_MAX_S = 60.0
PINNED_LOOP_WINDOW_ECHOES_HEARD_S = 60.0
PINNED_LOOP_MAX_SENDS_ECHOES_HEARD = 200

# What a pinned remote does with a press it hears, per pinned device
# (GH #294; GH #183 for except Power). Stored as two lists on the remote
# (``TriggerRemote.pin_mode``), named here for the door and the panel.
PIN_MODE_SEND = "send"
PIN_MODE_EXCEPT_POWER = "except_power"
PIN_MODE_TRACK = "track"
PIN_MODES = (PIN_MODE_SEND, PIN_MODE_EXCEPT_POWER, PIN_MODE_TRACK)
# TOGGLE POWER ON (GH #183). A matrix device whose power code toggles is
# turned on with two sends: the power code, then the wanted cell. The
# power code is a full state frame of its own (orthobots' DAIKIN64 file
# stores it as cool / auto / 16 with the power bit set), so it goes
# first and the cell second, and the unit ends in the cell's state.
# The gap lets the unit finish acting on the first frame (on a split
# unit, the beep, the louvre and the board waking) before the second
# arrives. NO UNIT HAS BEEN MEASURED: 800 ms is the design note's
# proposal, kept by the owner, and a bench may move it. It is twice
# MATRIX_STATE_DEDUP_WINDOW_S, so a receiver hearing both frames is past
# the window a handset press is counted in, and short enough for the two
# sends to feel like one action.
TOGGLE_POWER_ON_GAP_S = 0.8
# The after-off command: some units (projectors, some TVs) ask to confirm
# before they turn off, so Off needs a second press. The gap is the
# user's, from the end of the first send's air to the start of the
# second, in milliseconds.
AFTER_OFF_GAP_MS_DEFAULT = 1000
AFTER_OFF_GAP_MS_MIN = 200
AFTER_OFF_GAP_MS_MAX = 5000
# Synthetic per-emitter fingerprint prefix for foreign sends that no
# receiver heard (identity unknown, send still audited).
MIRROR_UNKNOWN_SEND_FP_PREFIX = "mirror-unknown::"
# Directory (relative to this package) holding the pluckable YAML registry,
# one file per vendor integration. Files starting with "_" are skipped by
# the loader (templates, drafts).
PLUCKABLE_DIRNAME = "pluckable"
# Schema versions the running HAIR knows how to validate. A file declaring a
# version not in this set is skipped (higher version: needs a newer HAIR).
PLUCKABLE_SCHEMA_VERSIONS = (1,)


class DeviceType(StrEnum):
    """IR device types."""

    MEDIA_PLAYER = "media_player"
    AC = "ac"
    FAN = "fan"
    LIGHT = "light"
    SWITCH = "switch"
    SCREEN = "screen"
    OTHER = "other"


class CommandCategory(StrEnum):
    """IR command categories."""

    POWER = "power"
    VOLUME = "volume"
    CHANNEL = "channel"
    NAVIGATION = "navigation"
    MODE = "mode"
    TEMPERATURE = "temperature"
    FAN_SPEED = "fan_speed"
    BRIGHTNESS = "brightness"
    COLOR_TEMP = "color_temp"
    COVER = "cover"
    MEDIA_CONTROL = "media_control"
    CUSTOM = "custom"


class CommandSource(StrEnum):
    """How a command was obtained."""

    CAPTURED = "captured"
    DATABASE = "database"
    IMPORTED = "imported"
    # Saved off a device's climate matrix (Cold Cuts second half,
    # 2026-07-29: save-state-as-command). Rides the existing source
    # field because that field already IS the origin story: the
    # frontend renders the STATE origin chip on source == "matrix"
    # with no extra payload key, and to_dict/from_dict round-trip it
    # for free.
    MATRIX = "matrix"


class ReceiverHardwareType(StrEnum):
    """How HAIR hears a piece of receiving hardware (receiver_discovery)."""

    ESPHOME = "esphome"
    NATIVE = "native"


# ---------------------------------------------------------------------------
# Radio frequency (RF hear, round 1)
# ---------------------------------------------------------------------------
#
# A row's medium. Rows without the field are infrared, which is every row
# stored before radio existed, so ``MEDIUM_IR`` is never written.
MEDIUM_IR = "ir"
MEDIUM_RF = "rf"
# The protocol an RF row carries. Its ``code`` is None and ``raw_timings``
# is the canonical frame: there is no Pronto form for a radio carrier.
RF_PROTOCOL = "RF_RAW"
# A capture mints or bumps a row only when this many of its whole frames
# agree on one fingerprint. Every fixed-code family repeats its frame at
# least four times per press; a glitch almost never repeats.
RF_MIN_FRAMES = 2
# A radio code becomes a new row only when its body has at least this many
# edges. Receiver noise sometimes repeats a body of four to six edges
# within a burst; no fixed-code remote's body comes near this. Known rows
# are not affected: a match counts and fires whatever its length.
RF_MIN_BODY_EDGES = 8
# A radio code that passed no vote counts as "heard, can't read" only when
# its body has at least this many edges: a rolling code's word is long
# (KeeLoq's 66 bits are 132), and the receiver noise that sometimes
# clears the floor above stays well short of this.
RF_UNREAD_MIN_EDGES = 48
# The inter-frame gap stored for a code whose gap was never seen inside a
# capture and that no encoder family reads (a family's own gap is used
# when one does: ``rf_frames.unmeasured_gap``). PROVISIONAL. A longer gap
# is NOT always accepted where a shorter one is: a PT2262 or EV1527
# receiver takes its 31 T space as the sync, and one would not take
# 30 ms as one (GH #4).
RF_ASSUMED_FRAME_GAP_US = 30_000
# An address-first 24-symbol frame (the two-width PWM bodies of the
# EV1527 and PT2262 class): 24 symbols of two edges plus the sync mark.
# Its grouping key keeps the first 32 body edges, which is 16 of EV1527's
# 20 address bits and exactly PT2262's 8 address trits, never a data bit.
RF_ADDRESS_FIRST_BODY_EDGES = 49
RF_ADDRESS_HEAD_EDGES = 32
# Where an RF row's carrier came from (plan 5.7, the ladder).
RF_FREQUENCY_SOURCE_SIGNAL = "signal"
RF_FREQUENCY_SOURCE_WINDOW = "window"
RF_FREQUENCY_SOURCE_RECEIVER = "receiver"
# The receiver's own tuning number, read when the capture arrived
# (listening PR 1, ``rf_tune``).
RF_FREQUENCY_SOURCE_TUNED = "tuned"
# Where an RF row's inter-frame gap came from: measured inside a capture;
# taken from the encoder family the frame reads as, from that family's
# datasheet (a PT2262's 31 T sync), when no capture held the gap; or
# assumed (``RF_ASSUMED_FRAME_GAP_US``) when no family reads the frame.
# A measured gap always wins, then the family's, then the assumed one.
RF_GAP_MEASURED = "measured"
RF_GAP_FAMILY = "family"
RF_GAP_ASSUMED = "assumed"
# Retired by RF send T1: HAIR sends radio now. Kept until the panel's
# string for it goes (the doors' "until both land"); nothing raises it.
RF_SEND_UNSUPPORTED = "rf_send_unsupported"
# Why a send was refused (RF send, T1; the doors' section 2). The panel
# says each from its code; the message beside it is English, for the log.
NO_EMITTER_FOR_MEDIUM = "no_emitter_for_medium"
RF_NO_FREQUENCY = "rf_no_frequency"
# A radio command with no frame: one "Make a Device" minted from a radio
# Remote before the radio trigger fix, or one still waiting for its
# button to be heard once. Refused before anything else is checked.
RF_NO_FRAME = "rf_no_frame"
RF_NO_FRAME_MESSAGE = (
    "This radio command has no code to send. Press its button on the remote "
    "once while HAIR is listening, or paste the code in the code editor."
)
RF_FREQUENCY_UNSUPPORTED = "rf_frequency_unsupported"
# A rolling-code row (KeeLoq, Somfy RTS) is a captured code: never sent. A
# receiver ignores or desyncs on a code it has already seen. The message
# makes no promise about triggers, which cannot match a rolling code yet.
RF_ROLLING_CODE = "rf_rolling_code"
RF_ROLLING_CODE_MESSAGE = (
    "This is a rolling code: the remote changes it on every press, so HAIR "
    "never sends it."
)
# A KeeLoq word with all four buttons is a pairing word, not a button:
# no trigger is made on it.
RF_ROLLING_SEED = "rf_rolling_seed"
# A radio card no reader reads, whose every press is a new code: this many
# new codes in a row inside the window, with no row heard a second time,
# mark the card "suspected". Its rows are then capped, it keeps new codes
# with Listen closed, and nothing on it is ever sent. A row heard again
# as a new press clears the mark.
ROLLING_NONE = "none"
ROLLING_SUSPECTED = "suspected"
EVERY_PRESS_DIFFERENT_PRESSES = 5
EVERY_PRESS_DIFFERENT_WINDOW_S = 600
SUSPECTED_MAX_ROWS = 8
# A radio row counts as pressed again when a new press of it comes at
# least this long after its first: sooner, the second capture can be the
# same press arriving in two pieces.
PRESSED_AGAIN_MIN_S = 3.0
# Recognize Remote (rf_recognize): presses of each button in each round,
# and how long a session waits for a press before it ends.
RECOGNIZE_PRESSES = 4
RECOGNIZE_IDLE_S = 120.0
# The most buttons a session asks for.
RECOGNIZE_MAX_BUTTONS = 10
# On a card whose buttons were recognized, this many new codes in a row
# that no rule names, with no recognized button heard between, bring the
# card's line back so Recognize Remote can run again.
RECOGNIZE_AGAIN_RUN = 5
# Fired on every change of a Recognize Remote session, with the card's
# ``device_id`` and its state (``rf_recognize.Recognizer.state``).
EVENT_RECOGNIZE_UPDATED = f"{DOMAIN}_recognize_updated"
RF_EVERY_PRESS_MESSAGE = (
    "This remote's code changes on every press, so this code can't be sent."
)
RF_ROLLING_SEED_MESSAGE = "This is a pairing word, not a button."
# A recognized button's row (an ``RFL:`` identity): its code is the
# button's rule's, and a pasted code would lose it.
RF_RECOGNIZED_ROW = "rf_recognized_row"
RF_RECOGNIZED_ROW_MESSAGE = (
    "This is a recognized button: its code can't be edited, only its name."
)
RF_PLATFORM_NOT_LOADED = "rf_platform_not_loaded"
# A transmitter that declares no frequency ((0, 0) or nothing): the
# picker's reason, never a send.
RF_NO_RANGES = "no_ranges"
# A fixed-frequency transmitter (one range, min == max) this close to a
# row's carrier sends at its own value: its radio is fixed there anyway,
# and core would otherwise refuse a row learned at 433.84 MHz on a puck
# declared at 433.92. Under the 500 kHz between 433.42 and 433.92.
RF_SEND_SUBSTITUTE_TOLERANCE_HZ = 400_000
# A CC1101 tunes 300 to 348, 387 to 464 and 779 to 928 MHz (TI CC1101
# datasheet, "Frequency bands"). ESPHome hands Home Assistant one range
# per radio entity, so a CC1101 config can only declare the whole span,
# and a send asked for in a gap goes nowhere while HAIR calls it sent. An
# ESPHome transmitter that declares exactly this span is read as these
# three bands (rf_send.transmitter_ranges). Anything else it declares is
# trusted as it stands.
CC1101_SPAN_HZ = (300_000_000, 928_000_000)
CC1101_BANDS_HZ = (
    (300_000_000, 348_000_000),
    (387_000_000, 464_000_000),
    (779_000_000, 928_000_000),
)
# A paired rolling remote (rf_pairing): a press fires when its counter is
# 1 to this many presses ahead of the last one accepted. Further ahead is
# out of step until the very next press. Security+ 1.0 counts 3 a press,
# so its window is 3,072 counts, as its own receivers use.
PAIR_WINDOW_PRESSES = 1024
PAIR_STORAGE_KEY = "hair_rolling_pairs"
# A paired remote's counter is written this long after a press, and on stop.
PAIR_SAVE_DELAY_S = 1.0
# How long a Learn session waits for its two presses.
PAIR_LEARN_S = 30.0
# Pairing from a remote's Sniffer card: a press HAIR heard from that
# remote this recently counts as the first of the two, so one more press
# pairs it. Older than this, or not remembered (a restart), it asks for
# two. Memory only.
PAIR_SEED_S = 600.0
# A radio row's sends when nothing measured its repeats; a measured
# count seeds from rf_repeats_observed, never below RF_MIN_SEND_COUNT.
RF_DEFAULT_SEND_COUNT = 4
RF_MIN_SEND_COUNT = 2
# The error code a Pronto edit of an RF row returns: a radio frame has no
# Pronto form. Renames and send counts are not refused.
RF_EDIT_UNSUPPORTED = "rf_edit_unsupported"
# A receiver that reports one frame per capture (its idle ends a capture
# at every inter-frame gap) delivers a press in pieces. The pieces of one
# fingerprint are collected into a burst; the burst ends when no piece
# of that fingerprint has arrived for RF_BURST_SILENCE_S, or at
# RF_BURST_HOLD_S after it began, and then votes as one capture. A held
# key therefore becomes a burst every RF_BURST_HOLD_S, and each burst
# that opens within RF_BURST_SILENCE_S of the last copy of one cut that
# way, voting the same code, is the same press going on: a held key is
# one press however long it is held. At most RF_PENDING_MAX bursts are
# open per receiver; the oldest closes first.
RF_BURST_SILENCE_S = 0.2
RF_BURST_HOLD_S = 1.5
RF_PENDING_MAX = 64
# A burst votes at its second agreeing copy (rf_burst). A burst still
# holding one frame that is worth waiting for (a family reader knows it,
# or it looks like a deliberate code: rf_frames.looks_deliberate) waits
# up to RF_LONE_WAIT_S for its twin instead of RF_BURST_SILENCE_S; a twin
# found after the silence must match it edge for edge (rf_frames.twins:
# each width within RF_TWIN_TOLERANCE, or RF_TWIN_FLOOR_US). A lone frame
# whose fingerprint comes back within RF_NEAR_MISS_S is a near miss.
RF_LONE_WAIT_S = 1.0
RF_NEAR_MISS_S = 1.0
RF_TWIN_TOLERANCE = 0.15
RF_TWIN_FLOOR_US = 60
# A deliberate code, for a frame no reader knows: at least this many body
# edges, its widths in at most RF_DELIBERATE_WIDTHS clusters (a width more
# than RF_DELIBERATE_SPLIT times the last starts a new one), every width
# within RF_DELIBERATE_SPREAD of its cluster's median. Measured on the two
# noise hours: no noise frame passes.
RF_DELIBERATE_MIN_EDGES = 24
RF_DELIBERATE_WIDTHS = 4
RF_DELIBERATE_SPLIT = 2.0
RF_DELIBERATE_SPREAD = 0.35
# HAIR's own listen window for an always-on radio receiver: the mode and
# length a Listen opens with, and the lengths the listen door accepts.
RF_SOFTWARE_WINDOW_MODE = "sliding"
RF_SOFTWARE_WINDOW_S = 30
RF_SOFTWARE_WINDOW_MIN_S = 5
# THE CEILING (owner ruling 2026-11-05). A software window closes this
# long after it opened, in every mode, whatever a sliding window's codes
# or a listen holding it would otherwise do: on a busy receiver a
# neighbour's keyfob once a minute would keep a sliding window open all
# afternoon, minting a card for every stranger's remote. Reopening is
# one click. The length one open asks for is capped at it too.
RF_WINDOW_MAX_S = 300
RF_SOFTWARE_WINDOW_MAX_S = RF_WINDOW_MAX_S
# How often, at most, the always-on push sends a change of counters only.
RF_COUNTER_PUSH_INTERVAL_S = 1.0
