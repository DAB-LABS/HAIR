/**
 * Thin wrapper around HA's WebSocket API for the HAIR backend.
 *
 * The HA frontend exposes a connection on the panel host element via
 * the `hass` property; we use `hass.connection.sendMessagePromise` for
 * one-shot commands and `hass.connection.subscribeMessage` for
 * streaming listen events.
 */
// The ONE runtime import this module has, and the rule for adding any
// other: it must itself import nothing but types. ``matrix-lattice.ts``
// does, so tsc emits it beside this module and the pair still runs
// under node, which is what the helper tests below rely on.
import { latticeFields } from "./matrix-lattice.js";
import type { CandyEvent } from "./candy-text.js";
import type { PinMode } from "./pin-mode.js";
import type {
    ActionOption,
    CoverDeviceClass,
    GroupCandidateDevice,
    GroupRunResult,
    GroupUser,
    AssignResult,
    CandidateVerdict,
    CaptureReceiverRow,
    HardwareFacts,
    RfTransmitter,
    RfValidation,
    RfReceiverItem,
    ReceiverTuneResult,
    ReceiverTuning,
    WindowMode,
    ClaimsLedger,
    CodeBrand,
    CombReport,
    CommandListenEvent,
    CommandTemplate,
    DeleteSignalResult,
    DeviceSummary,
    DeviceTypeId,
    DismissActivityEvent,
    IRCommand,
    IRDevice,
    IRTrigger,
    KindEntry,
    LearnedStore,
    LearnedStoreImport,
    MatrixCellDetail,
    MatrixCells,
    MatrixThinResult,
    MatrixThinShape,
    PluckRunResult,
    PluckSource,
    PluckVendor,
    PluckedStoreRecord,
    ProntoValidation,
    ReceiverHardwareInfo,
    ReceiverInfo,
    RemoteNeedsPress,
    ReverseSupersessionBlock,
    SavePlan,
    SaveResult,
    SendSpacingInfo,
    SignalRemovedEvent,
    SignalSourceId,
    SignalUpdatedEvent,
    SpeedCycleTurnOn,
    SupersedeResult,
    SupersessionBlock,
    TangleApplyBatchResult,
    TangleApplyResult,
    TangleAttestation,
    TangleBatchCandidate,
    TangleBatchPlan,
    TangleCaptureEvent,
    TangleCluster,
    TangleDonor,
    TangleFinding,
    TangleKeepResult,
    TangleListenEvent,
    TangleListenTimeoutEvent,
    TangleListing,
    TangleRevertResult,
    TangleRevertRunResult,
    TangleRow,
    TangleTarget,
    TangleTestSendResult,
    TangleWriteThrough,
    TestSignalResult,
    TriggerDrawerInfo,
    TriggerFiredEvent,
    TriggerRemoteInfo,
    RemoteStateResult,
    RemoteTypeId,
    MirrorHeardRow,
    UnknownDevice,
    UnknownDeviceSummary,
    UnknownSignal,
    UnknownSignalEvent,
    WigSignalIdentity,
    WigsList,
    MatrixSummary,
    CombSummary,
} from "./types.js";
import type { PressHistory } from "./press-history.js";
import type { RecognizeState } from "./recognize-line.js";

interface HaConnection {
    sendMessagePromise<T = unknown>(message: Record<string, unknown>): Promise<T>;
    subscribeMessage<T = unknown>(
        callback: (message: T) => void,
        message: Record<string, unknown>,
    ): Promise<() => Promise<void>>;
    subscribeEvents<T = unknown>(
        callback: (event: { event_type: string; data: T }) => void,
        eventType: string,
    ): Promise<() => Promise<void>>;
}

interface HassLike {
    connection: HaConnection;
}

/** Session cache for hair/wigs/kinds; see HairApi.wigsKinds. */
let _kindsPromise: Promise<{ kinds: KindEntry[] }> | null = null;

export class HairApi {
    constructor(private readonly hass: HassLike) {}

    listDevices(): Promise<DeviceSummary[]> {
        return this.hass.connection.sendMessagePromise<DeviceSummary[]>({
            type: "hair/devices",
        });
    }

    getDevice(deviceId: string): Promise<IRDevice> {
        return this.hass.connection.sendMessagePromise<IRDevice>({
            type: "hair/device",
            device_id: deviceId,
        });
    }

    createDevice(payload: {
        name: string;
        device_type: DeviceTypeId;
        emitter_entity_ids: string[];
        manufacturer?: string | null;
        model?: string | null;
        promoted_from_unknown_id?: string | null;
    }): Promise<IRDevice> {
        return this.hass.connection.sendMessagePromise<IRDevice>({
            type: "hair/device/create",
            ...payload,
        });
    }

    updateDevice(
        deviceId: string,
        patch: Partial<{
            name: string;
            manufacturer: string | null;
            model: string | null;
            emitter_entity_ids: string[];
            device_type: string;
            // Device Settings (0.9.8): power-sensor-based state
            // correction. Sending power_sensor_entity_id: null clears
            // it, which the backend also forces both thresholds to
            // null for (thresholds without a sensor are meaningless).
            power_sensor_entity_id: string | null;
            power_off_below_w: number | null;
            power_on_above_w: number | null;
            // null returns the device to the default settle time;
            // 0 turns the window off. Cleared with the sensor.
            power_settle_s: number | null;
            // Climate room sensors (climate-sensors.md), riding 0.9.8:
            // independent of each other and of the power fields above
            // -- either clears on its own with a null.
            temperature_sensor_entity_id: string | null;
            humidity_sensor_entity_id: string | null;
            // Fan speed cycle (GH Discussion #201): null clears the
            // number of speeds, which turns speed control back off.
            fan_speed_steps: number | null;
            speed_cycle_includes_off: boolean;
            speed_cycle_turn_on: SpeedCycleTurnOn;
            // Toggle power (GH #183): a matrix device's power code
            // toggles. Refused on a device without a matrix.
            power_toggles: boolean;
            // A screen's kind of cover (GH #313): null is the default,
            // shade.
            cover_device_class: CoverDeviceClass | null;
            // GH #323: send the file's "on" before a state from off.
            wake_with_on: boolean;
            // The after-off command. A null command is the device's own
            // Off; the gap is whole milliseconds, 200 to 5000.
            after_off: boolean;
            after_off_command: string | null;
            after_off_gap_ms: number;
        }>,
    ): Promise<IRDevice> {
        return this.hass.connection.sendMessagePromise<IRDevice>({
            type: "hair/device/update",
            device_id: deviceId,
            ...patch,
        });
    }

    deleteDevice(deviceId: string): Promise<{ removed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ removed: boolean }>({
            type: "hair/device/delete",
            device_id: deviceId,
        });
    }

    duplicateDevice(deviceId: string, newName: string): Promise<IRDevice> {
        return this.hass.connection.sendMessagePromise<IRDevice>({
            type: "hair/device/duplicate",
            device_id: deviceId,
            new_name: newName,
        });
    }

    /** A new, empty grouped command on a device (grouped-signals.md). */
    groupCreate(deviceId: string): Promise<{ command: IRCommand; device: IRDevice }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/command/group/create",
            device_id: deviceId,
        });
    }

    /** Replace a grouped command's steps; answers the device as it is now. */
    groupSetSteps(
        deviceId: string,
        commandId: string,
        steps: { device_id: string; command_id: string; delay_ms: number }[],
    ): Promise<{ device: IRDevice }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/command/group/steps",
            device_id: deviceId,
            command_id: commandId,
            steps,
        });
    }

    /** Every device and its commands, for the step picker. */
    groupCandidates(deviceId: string): Promise<{ devices: GroupCandidateDevice[] }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/command/group/candidates",
            device_id: deviceId,
        });
    }

    /** The grouped commands a delete would leave a missing step in. */
    groupUsedBy(deviceId: string, commandId?: string): Promise<{ groups: GroupUser[] }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/command/group/used-by",
            device_id: deviceId,
            ...(commandId ? { command_id: commandId } : {}),
        });
    }

    deleteCommand(deviceId: string, commandId: string): Promise<{ removed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ removed: boolean }>({
            type: "hair/command/delete",
            device_id: deviceId,
            command_id: commandId,
        });
    }

    setCommandTxForceRaw(
        deviceId: string,
        commandId: string,
        txForceRaw: boolean,
    ): Promise<{ tx_force_raw: boolean }> {
        return this.hass.connection.sendMessagePromise<{ tx_force_raw: boolean }>({
            type: "hair/command/set-tx-force-raw",
            device_id: deviceId,
            command_id: commandId,
            tx_force_raw: txForceRaw,
        });
    }

    /**
     * Persist a new command order for a device.
     *
     * ``commandIds`` must list every command currently on the device
     * exactly once -- the backend rejects mismatched sets with an
     * ``invalid_format`` error. Returns the canonical updated device so
     * the caller can reconcile any drift since the drag started.
     */
    reorderCommands(deviceId: string, commandIds: string[]): Promise<IRDevice> {
        return this.hass.connection.sendMessagePromise<IRDevice>({
            type: "hair/device/reorder-commands",
            device_id: deviceId,
            command_ids: commandIds,
        });
    }

    /**
     * Persist a new order for the HAIR device list. ``deviceIds`` must
     * list every device exactly once; the backend rejects a mismatched
     * set with ``invalid_format``.
     */
    reorderDevices(deviceIds: string[]): Promise<{ reordered: boolean }> {
        return this.hass.connection.sendMessagePromise<{ reordered: boolean }>({
            type: "hair/devices/reorder",
            device_ids: deviceIds,
        });
    }

    /** Transmit one command. ``heard`` reports whether the Mirror
     * caught this send's own echo within its wait -- the TEST button's
     * SENT . HEARD reading. A send nothing hears is still a send.
     * ``skipped`` names each RF transmitter that was up but could not
     * take the code's band while another sent it. */
    sendCommand(
        deviceId: string,
        commandId: string,
    ): Promise<{
        sent: boolean;
        heard: boolean;
        receiver: string | null;
        group?: GroupRunResult;
        skipped?: SkippedTransmitter[];
    }> {
        return this.hass.connection.sendMessagePromise<{
            sent: boolean;
            heard: boolean;
            receiver: string | null;
            group?: GroupRunResult;
            skipped?: SkippedTransmitter[];
        }>({
            type: "hair/command/send",
            device_id: deviceId,
            command_id: commandId,
        });
    }

    listTemplates(deviceType: DeviceTypeId): Promise<CommandTemplate[]> {
        return this.hass.connection.sendMessagePromise<CommandTemplate[]>({
            type: "hair/templates",
            device_type: deviceType,
        });
    }

    /** The receiving hardware, for the Devices tab's cards. */
    listReceiverHardware(): Promise<ReceiverHardwareInfo[]> {
        return this.hass.connection.sendMessagePromise<ReceiverHardwareInfo[]>({
            type: "hair/receivers/hardware",
        });
    }

    /** The receivers to pick from. ``includeHold`` adds hold ears, which
     *  no picker offers, for code that must know every receiver entity
     *  (telling receivers from emitters). */
    listReceivers(includeHold = false): Promise<ReceiverInfo[]> {
        return this.hass.connection.sendMessagePromise<ReceiverInfo[]>({
            type: "hair/receivers",
            ...(includeHold ? { include_hold: true } : {}),
        });
    }

    /** Pair a receiver as another's hold timing, or unpair it (null).
     *  ``declined``: a suggested receiver the user turned down. */
    setHoldFor(
        receiverEntityId: string,
        mainEntityId: string | null,
        declined?: string | null,
    ): Promise<{ receiver_entity_id: string; hold_for: string | null }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/receivers/hold_for",
            receiver_entity_id: receiverEntityId,
            main_entity_id: mainEntityId,
            ...(declined ? { declined } : {}),
        });
    }

    /** The capture devices: receivers that hear only while a capture
     *  window is open, from any integration. Empty when there are none. */
    captureReceivers(includeAlwaysOn = false): Promise<CaptureReceiverRow[]> {
        return this.hass.connection.sendMessagePromise<CaptureReceiverRow[]>({
            type: "hair/receivers/capture",
            ...(includeAlwaysOn ? { include_always_on: true } : {}),
        });
    }

    /** HAIR took a code from a receiver: a row minted or bumped, or a
     *  trigger matched (``hair_receiver_heard``, throttled per
     *  receiver). Never fired for a code HAIR drops. */
    async subscribeReceiverHeard(
        onEvent: (event: { receiver_entity_id: string }) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeEvents<{ receiver_entity_id: string }>(
            (ev) => onEvent(ev.data),
            "hair_receiver_heard",
        );
    }

    /** Open or close a capture device's window. Takes the receiver; the
     *  server resolves what to toggle. A software window opens with the
     *  length and mode kept on the receiver unless told otherwise. */
    receiverListen(receiverEntityId: string, on: boolean): Promise<{ on: boolean }> {
        return this.hass.connection.sendMessagePromise<{ on: boolean }>({
            type: "hair/receivers/listen",
            receiver_entity_id: receiverEntityId,
            on,
        });
    }

    /** Each radio receiver's tuning: whether HAIR can set where it
     *  listens, what it holds now and its limits (listening PR 1). */
    receiverTuning(): Promise<{ receivers: ReceiverTuning[] }> {
        return this.hass.connection.sendMessagePromise({ type: "hair/rf/receiver_tuning" });
    }

    /** Set where a radio receiver listens: a frequency, or one of its
     *  select's options by name (the only way to pick a sweep). The
     *  answer says whether it took: confirmed, did not change, or
     *  cannot be tuned. */
    receiverTune(
        receiverEntityId: string,
        pick: { hz: number } | { option: string },
    ): Promise<ReceiverTuneResult> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/rf/receiver_tune",
            receiver_entity_id: receiverEntityId,
            ...("hz" in pick ? { frequency_hz: pick.hz } : { option: pick.option }),
        });
    }

    /** Keep the length and mode of an always-on radio receiver's next
     *  software window (the Sniffer's pickers). */
    setWindowPrefs(
        receiverEntityId: string,
        seconds: number,
        mode: WindowMode,
    ): Promise<{ window_seconds: number; window_mode: WindowMode }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/receivers/window_prefs",
            receiver_entity_id: receiverEntityId,
            seconds,
            mode,
        });
    }

    /** When HAIR last heard each receiver and last sent through each
     *  emitter, for the Devices tab's hardware rows. */
    hardwareFacts(): Promise<HardwareFacts> {
        return this.hass.connection.sendMessagePromise<HardwareFacts>({
            type: "hair/hardware/facts",
        });
    }

    /** Read a pasted radio code, live (``hair/rf/validate``). A
     *  refusal comes back as ``ok: false`` with a code, not an error. */
    rfValidate(text: string, frequencyHz?: number | null): Promise<RfValidation> {
        return this.hass.connection.sendMessagePromise<RfValidation>({
            type: "hair/rf/validate",
            text,
            ...(frequencyHz ? { frequency_hz: frequencyHz } : {}),
        });
    }

    /** Edit a Sniffer radio row's code or frequency. */
    editRfSignal(payload: {
        device_id: string;
        signal_id: string;
        rf_code?: string;
        rf_frequency_hz?: number;
        alias?: string;
        send_count?: number;
    }): Promise<{ signal: UnknownSignal; triggers: { rewired: string[]; skipped: string[] } }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/unknown/signal/edit-rf",
            ...payload,
        });
    }

    /** A pasted radio code onto a clipped remote (RF send, T6): the
     *  radio half of ``hair/clip/create-signal``. */
    createRfSignal(payload: {
        device_id: string;
        rf_code: string;
        rf_frequency_hz?: number;
        alias?: string;
        send_count?: number;
    }): Promise<{ signal: UnknownSignal }> {
        return this.hass.connection.sendMessagePromise<{ signal: UnknownSignal }>({
            type: "hair/clip/create-signal",
            ...payload,
        });
    }

    /** Every radio transmitter, and with a frequency, whether each can
     *  send it by the send path's own rule (``hair/rf/transmitters``). */
    rfTransmitters(frequencyHz?: number | null): Promise<RfTransmitter[]> {
        return this.hass.connection.sendMessagePromise<RfTransmitter[]>({
            type: "hair/rf/transmitters",
            ...(frequencyHz ? { frequency_hz: frequencyHz } : {}),
        });
    }

    /** The always-on radio receivers' windows, one item per change
     *  (``hair/receivers/rf/subscribe``). The door's snapshot is its
     *  result, which a subscription does not hand on, so the panel
     *  starts from the capture door's software rows (same fields). */
    subscribeRfReceivers(onItem: (item: RfReceiverItem) => void): Promise<() => void> {
        return this.hass.connection.subscribeMessage<RfReceiverItem>(onItem, {
            type: "hair/receivers/rf/subscribe",
        });
    }

    /** Choose what opens a capture device's window: a switch or an
     *  input_boolean. Kept by the receiver's registry entry. */
    setCaptureSwitch(receiverEntityId: string, entityId: string): Promise<{ entity_id: string }> {
        return this.hass.connection.sendMessagePromise<{ entity_id: string }>({
            type: "hair/receivers/capture_switch",
            receiver_entity_id: receiverEntityId,
            entity_id: entityId,
        });
    }

    getSnifferStatus(): Promise<{ has_receivers: boolean }> {
        return this.hass.connection.sendMessagePromise<{ has_receivers: boolean }>({
            type: "hair/sniffer/status",
        });
    }

    getCodeBrands(): Promise<CodeBrand[]> {
        return this.hass.connection.sendMessagePromise<CodeBrand[]>({
            type: "hair/codes/brands",
        });
    }

    importCodeRemote(
        codebookId: string,
        name?: string,
        includeMatrix?: boolean,
    ): Promise<{
        device: UnknownDevice;
        imported: number;
        skipped: number;
        // Duplicate-guard subset of skipped (2026-07-28): the matrix
        // clip's receipt names collapsed byte-identical cells so the
        // "up to {count}" promise and the created count reconcile.
        duplicates: number;
        merged?: boolean;
    }> {
        const msg: Record<string, unknown> = {
            type: "hair/codes/import-remote",
            codebook_id: codebookId,
        };
        if (name) msg.name = name;
        // The gated matrix clip (Cold Cuts second half): only ever sent
        // as an explicit true -- the backend default is closed.
        if (includeMatrix) msg.include_matrix = true;
        return this.hass.connection.sendMessagePromise(msg);
    }

    // --- Matrix cell browser (Cold Cuts second half, v0.8.8) ---

    matrixCells(deviceId: string): Promise<MatrixCells> {
        return this.hass.connection.sendMessagePromise<MatrixCells>({
            type: "hair/devices/matrix-cells",
            device_id: deviceId,
        });
    }

    /** The same lattice, read off a Remote instead of a Device
     * (signpost 4, Track M). Byte-identical payload -- the card is one
     * component in two moods -- with no send or command sibling,
     * because nothing transmits from a Remote. */
    remoteMatrixCells(remoteId: string): Promise<MatrixCells> {
        return this.hass.connection.sendMessagePromise<MatrixCells>({
            type: "hair/trigger-remote/matrix-cells",
            remote_id: remoteId,
        });
    }

    /** ONE cell's code, display name and identity, by the coordinates
     * remoteMatrixCells already handed over (signpost 4, Track M).
     * Read-only: this is what pre-fills the trigger dialog through each
     * of the three doors, and asking neither stores nor transmits
     * anything. Coordinates go over verbatim -- the backend resolves
     * exactly and never snaps -- and ``power`` is EXCLUSIVE with the
     * cell dimensions rather than winning over them, so a trigger about
     * to be minted can never quietly become a different one than the
     * card previewed. */
    remoteMatrixCell(
        remoteId: string,
        pick: {
            mode?: string | null;
            fan?: string | null;
            swing?: string | null;
            temp?: number | null;
            power?: "on" | "off" | null;
            axis?: string | null;
            lattice?: string | null;
        },
    ): Promise<MatrixCellDetail> {
        const msg: Record<string, unknown> = {
            type: "hair/trigger-remote/matrix-cell",
            remote_id: remoteId,
        };
        if (pick.power) {
            msg.power = pick.power;
        } else {
            if (pick.mode != null) msg.mode = pick.mode;
            if (pick.fan != null) msg.fan = pick.fan;
            if (pick.swing != null) msg.swing = pick.swing;
            if (pick.temp != null) msg.temp = pick.temp;
        }
        // WHICH LATTICE, or nothing (extras card round 2). Spread on
        // both branches rather than only the cell one: this layer is a
        // transport and makes no policy, so the door answers a power
        // request carrying a lattice by its own documented rule (this
        // door reports it as a client bug) instead of having it
        // quietly stripped here.
        Object.assign(msg, latticeFields(pick));
        return this.hass.connection.sendMessagePromise<MatrixCellDetail>(msg);
    }

    /** Fire one exact cell, or a power code. Coordinates must be read
     * off matrixCells verbatim -- the backend resolves exactly, never
     * snaps. Resolves to the display-grammar name it sent as, plus
     * the same SENT . HEARD reading sendCommand reports -- a cell
     * send rides the identical Mirror echo hook (Second Fitting v3
     * punch list item 14). */
    matrixSend(
        deviceId: string,
        state: {
            mode?: string;
            fan?: string | null;
            swing?: string | null;
            temp?: number | null;
            power?: "on" | "off";
            axis?: string | null;
            lattice?: string | null;
        },
    ): Promise<{ sent: string; heard: boolean; receiver: string | null }> {
        // The pair comes OFF the spread and goes back on through the
        // helper: spread raw, a main-lattice pick would put
        // ``axis: null, lattice: null`` on a message that has never
        // carried them, and a half pair would reach the door as the
        // client bug it refuses (extras card round 2).
        const { axis, lattice, ...coords } = state;
        return this.hass.connection.sendMessagePromise<{
            sent: string;
            heard: boolean;
            receiver: string | null;
        }>({
            type: "hair/devices/matrix-send",
            device_id: deviceId,
            ...coords,
            ...latticeFields({ axis, lattice }),
        });
    }

    /** Save one exact cell, or a power code, as a stored command
     * (display-grammar name, source "matrix", replace-by-name).
     * Exactly one of mode or power is required -- mirrors
     * matrixSend's own power-wins contract (matrix-power-row.md item
     * 2). Returns the full device. */
    matrixCommand(
        deviceId: string,
        state: {
            mode?: string;
            fan?: string | null;
            swing?: string | null;
            temp?: number | null;
            power?: "on" | "off";
            axis?: string | null;
            lattice?: string | null;
        },
    ): Promise<IRDevice> {
        // Same shape as matrixSend, for the same reason.
        const { axis, lattice, ...coords } = state;
        return this.hass.connection.sendMessagePromise<IRDevice>({
            type: "hair/devices/matrix-command",
            device_id: deviceId,
            ...coords,
            ...latticeFields({ axis, lattice }),
        });
    }

    /** Remove the states a device does not have (thinning-plan.md 2).
     * Sends the WHOLE desired shape, never a diff: a lattice or a mode
     * absent from ``shape`` is removed. Returns the record, the wig
     * write-through's own answer, and the full device to reload from. */
    matrixThin(
        deviceId: string,
        shape: MatrixThinShape,
    ): Promise<MatrixThinResult> {
        return this.hass.connection.sendMessagePromise<MatrixThinResult>({
            type: "hair/devices/matrix-thin",
            device_id: deviceId,
            keep_on: shape.keep_on,
            lattices: shape.lattices,
        });
    }

    // --- Wigs (v0.7.0 Big Wig) ---

    wigsList(): Promise<WigsList> {
        return this.hass.connection.sendMessagePromise<WigsList>({
            type: "hair/wigs/list",
        });
    }

    wigsUpload(
        text: string,
        filename?: string,
        // Set on the resend that follows an owner Import Anyway, so the
        // reverse-supersession check below does not fire twice on the
        // same text (v0.9.7 Second Fitting, amendment v2 section 3).
        confirmed?: boolean,
    ): Promise<{
        success: boolean;
        filename?: string;
        filenames?: string[];
        files?: {
            filename: string;
            name: string;
            brand: string | null;
            // THE PICKER ROW (B4): everything the drop path needs to
            // build its row, computed by the upload itself. Before
            // this it ran a whole wigs/list to find the one row whose
            // filename it already knew.
            model?: string | null;
            kind?: string | null;
            signal_count?: number;
            matrix?: MatrixSummary | null;
            comb?: CombSummary | null;
            duplicate_of: string | null;
            // Every closet wig holding an identical device (owner ask,
            // 2026-07-20): the receipt lists all of them, clickably.
            duplicates?: { filename: string; brand: string | null }[];
            // Pre-claims fittings set aside on import (they cannot
            // become per-row claims); the receipt announces the count.
            dropped_fittings?: number;
        }[];
        format?: string;
        skipped?: string[];
        errors?: string[];
        // The replace-flow invitation, when the arrival names an ancestor
        // still in this closet (v0.9.7 Second Fitting).
        supersession?: SupersessionBlock;
        // The arrival names an id a newer LOCAL wig already lists as
        // superseded -- nothing files until the owner says Import
        // Anyway (v0.9.7 Second Fitting, amendment v2 section 3).
        reverse_supersession?: ReverseSupersessionBlock;
    }> {
        const msg: Record<string, unknown> = {
            type: "hair/wigs/upload",
            text,
        };
        if (filename) msg.filename = filename;
        if (confirmed) msg.confirmed = true;
        return this.hass.connection.sendMessagePromise(msg);
    }

    /** Perform the replace a superseding Wig invites: delete the old
     * file, repoint its devices, top up the chosen ones (v0.9.7). The
     * server re-verifies the pair, so a stale confirm refuses cleanly. */
    wigsSupersede(
        newFilename: string,
        oldFilename: string,
        relink: boolean,
        topupDeviceIds: string[],
    ): Promise<SupersedeResult> {
        return this.hass.connection.sendMessagePromise<SupersedeResult>({
            type: "hair/wigs/supersede",
            new_filename: newFilename,
            old_filename: oldFilename,
            relink,
            topup_device_ids: topupDeviceIds,
        });
    }

    /** Comb one wig and refresh its receipt. Always re-combs rather than
     * serving the stored report: the receipt may predate a Replace. */
    /** Pin a catalog signal to raw replay, or unpin it (Highlights,
     * GH #78). The Sniffer / Clipper twin of the device command toggle. */
    setSignalTxForceRaw(
        deviceId: string,
        signalId: string,
        txForceRaw: boolean,
    ): Promise<{ tx_force_raw: boolean }> {
        return this.hass.connection.sendMessagePromise<{
            tx_force_raw: boolean;
        }>({
            type: "hair/unknown/signal/set-tx-force-raw",
            device_id: deviceId,
            signal_id: signalId,
            tx_force_raw: txForceRaw,
        });
    }

    wigsComb(filename: string): Promise<CombReport> {
        return this.hass.connection.sendMessagePromise<CombReport>({
            type: "hair/wigs/comb",
            filename,
        });
    }

    wigsDelete(filename: string): Promise<{ deleted: boolean }> {
        return this.hass.connection.sendMessagePromise<{ deleted: boolean }>({
            type: "hair/wigs/delete",
            filename,
        });
    }

    wigsGet(filename: string): Promise<{
        filename: string;
        text: string;
        download_filename: string;
    }> {
        return this.hass.connection.sendMessagePromise<{
            filename: string;
            text: string;
            download_filename: string;
        }>({ type: "hair/wigs/get", filename });
    }

    /** The kind vocabulary, in dropdown order (ruled 2026-09-16).
     *
     * One list, one place: KIND_LIST on the server. Cached for the
     * session in a module-level promise below -- it is a constant, and
     * three dialogs plus the closet asking on every open would be a
     * round trip each for a list that cannot have changed. The cache
     * is module-level rather than per-instance because a new HairApi
     * is built whenever the panel's `hass` object changes, which has
     * nothing to do with the vocabulary. */
    wigsKinds(): Promise<{ kinds: KindEntry[] }> {
        if (_kindsPromise === null) {
            _kindsPromise = this.hass.connection
                .sendMessagePromise<{ kinds: KindEntry[] }>({
                    type: "hair/wigs/kinds",
                })
                .catch((err) => {
                    // A failed fetch must not poison the session: the
                    // next opener asks again rather than inheriting a
                    // rejected promise forever.
                    _kindsPromise = null;
                    throw err;
                });
        }
        return _kindsPromise;
    }

    wigsUpdate(
        filename: string,
        patch: Partial<{
            name: string;
            brand: string;
            model: string;
            kind: string;
            notes: string;
            fcc_id: string;
            upc: string;
            asin: string;
            oem: string;
        }>,
    ): Promise<{
        success: boolean;
        filename?: string;
        errors?: string[];
        /** Set when the refusal has a code the panel can word itself;
         * today only "invalid_kind". */
        error_code?: string;
    }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/wigs/update",
            filename,
            ...patch,
        });
    }

    // --- Attestation (read side) ---

    /** The ledger: who attested what about this wig, in full detail.
     *
     * A pure read, and the only claims command there is. Attesting
     * happens through wigsSave, on the device that was tested; there
     * is nothing here to write with. */
    wigsClaims(filename: string): Promise<ClaimsLedger> {
        return this.hass.connection.sendMessagePromise<ClaimsLedger>({
            type: "hair/wigs/claims",
            filename,
        });
    }

    /** What SAVE TO CLOSET is about to do, for the dialog to draw:
     * CREATE or UPDATE, the rows, what matched, what to prefill. A
     * photograph, not a session -- nothing is held between this and the
     * save that follows. */
    wigsSavePlan(deviceId: string): Promise<SavePlan> {
        return this.hass.connection.sendMessagePromise<SavePlan>({
            type: "hair/wigs/save_plan",
            device_id: deviceId,
        });
    }

    /** Save a device to the closet. The verb is derived server-side
     * (Second Fitting amendment v2) from the device's own state at
     * save time for every route but one: Save As New sends
     * `mode: "create"` (v3 punch list item 2) to say the route itself
     * was the caller's choice, forcing a mint even over matching
     * content -- every other field here is still read fresh from the
     * device, never taken on the caller's word. */
    wigsSave(payload: {
        device_id: string;
        /** Second Fitting v3 punch list item 2: set only by the Save
         * As New dialog. Forces a mint regardless of what the fresh
         * server-side derivation would otherwise pick, and drops any
         * `replace` riding in the same payload -- Save As New never
         * touches the existing wig. */
        mode?: "create";
        name?: string;
        brand?: string;
        model?: string;
        notes?: string;
        kind?: string;
        fcc_id?: string;
        upc?: string;
        asin?: string;
        oem?: string;
        attest?: {
            claims: { digest: string; verdict: string }[];
            handle?: string;
            github?: string;
            note?: string;
            renames?: {
                digest: string;
                alias_at_claim: string;
                alias: string;
            }[];
        };
        /** MATRIX UPDATE: send the repaired lattice upstream. */
        propose_lattice?: boolean;
        /** Second Fitting v3: the Update Closet Wig dialog's own
         * intent, set when its plan already says the device diverged.
         * The server re-derives the verb fresh and refuses a stale
         * one rather than acting on this alone. */
        replace?: boolean;
    }): Promise<SaveResult> {
        return this.hass.connection.sendMessagePromise<SaveResult>({
            type: "hair/wigs/save",
            ...payload,
        });
    }

    /** Arm the Sniffer for one capture into the command editor's Pronto
     * box. Emits a single command_capture or command_listen_timeout;
     * call the returned unsubscribe on cancel or when the dialog
     * closes. With a receiver, only that receiver's presses count, and
     * a capture device's window is opened for the listen and closed
     * with it (server side, so a closed tab still closes it). */
    async commandListen(
        onEvent: (event: CommandListenEvent) => void,
        receiverEntityId?: string,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeMessage<CommandListenEvent>(
            onEvent,
            {
                type: "hair/command/listen",
                ...(receiverEntityId ? { receiver_entity_id: receiverEntityId } : {}),
            },
        );
    }

    wigMakeDevice(
        source: { filename: string } | { codebookId: string },
        name: string,
        deviceType: DeviceTypeId,
        emitterEntityIds: string[],
    ): Promise<IRDevice & { copied: number; skipped: number }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/wigs/make-device",
            ...("filename" in source
                ? { filename: source.filename }
                : { codebook_id: source.codebookId }),
            name,
            device_type: deviceType,
            emitter_entity_ids: emitterEntityIds,
        });
    }

    /**
     * "Make a Device" mirror-door mint (signpost 3, Track 3.5, owner-
     * directed 2026-08-15): wigMakeDevice's twin, sourced from a live
     * Remote's own triggers instead of a closet wig
     * (hair/trigger-remote/make-device). No matrix concept on a
     * Remote's triggers, so device_type is a free pick, same as the
     * Manual add-device tab.
     */
    remoteMakeDevice(
        remoteId: string,
        name: string,
        deviceType: DeviceTypeId,
        emitterEntityIds: string[],
    ): Promise<IRDevice & { copied: number; needs_press?: RemoteNeedsPress[] }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/trigger-remote/make-device",
            remote_id: remoteId,
            name,
            device_type: deviceType,
            emitter_entity_ids: emitterEntityIds,
        });
    }

    /**
     * Signpost 3, Track 2 item 2 / Track 3 item 1: USE as a Remote,
     * Closet door -- mints a named Remote straight from a wig (EITHER
     * a closet filename or a library codebook_id, same shape
     * wigMakeDevice uses), seeding one trigger per discrete signal in
     * one backend call (hair/wigs/make-remote). Mirrors wigMakeDevice
     * exactly except there is no device_type/emitter concept on the
     * remote side.
     */
    wigMakeRemote(
        source: { filename: string } | { codebookId: string },
        name: string,
        receiverScope: string[],
    ): Promise<TriggerRemoteInfo> {
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo>({
            type: "hair/wigs/make-remote",
            ...("filename" in source
                ? { filename: source.filename }
                : { codebook_id: source.codebookId }),
            name,
            receiver_scope: receiverScope,
        });
    }

    /**
     * "Make a Remote" mirror-door mint (signpost 3, Track 3.5, owner-
     * directed 2026-08-15): wigMakeRemote's twin, sourced from a live
     * Device's own commands instead of a closet wig
     * (hair/device/make-remote). Matrix-cell porthole rows are
     * excluded server-side, same discrete-press subset the device
     * picker already applies -- nothing for the caller to filter.
     */
    deviceMakeRemote(
        deviceId: string,
        name: string,
        receiverScope: string[],
    ): Promise<TriggerRemoteInfo> {
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo>({
            type: "hair/device/make-remote",
            device_id: deviceId,
            name,
            receiver_scope: receiverScope,
        });
    }

    wigRender(
        codebookId: string,
    ): Promise<{ text: string; name: string; filename: string }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/wigs/render",
            codebook_id: codebookId,
        });
    }


    // --- Action Mapping ---

    getActionOptions(deviceType: DeviceTypeId): Promise<ActionOption[]> {
        return this.hass.connection.sendMessagePromise<ActionOption[]>({
            type: "hair/device/action-options",
            device_type: deviceType,
        });
    }

    updateMapping(
        deviceId: string,
        commandName: string,
        actionKey: string | null,
    ): Promise<{ mapping: Record<string, string>; starred?: string[] }> {
        return this.hass.connection.sendMessagePromise<{
            mapping: Record<string, string>;
            starred?: string[];
        }>({
            type: "hair/device/update-mapping",
            device_id: deviceId,
            command_name: commandName,
            action_key: actionKey,
        });
    }

    /** Star or unstar a command (climate-presets-star.md).
     *
     * A starred command becomes a Home Assistant preset on the
     * device's climate entity, named exactly what the command is
     * named. Returns the resulting list so the row repaints without a
     * second round trip. Separate from updateMapping on purpose: a
     * command can be both mapped and starred, which one mapping key
     * per command could never express.
     */
    starCommand(
        deviceId: string,
        commandName: string,
        starred: boolean,
    ): Promise<{ starred: string[] }> {
        return this.hass.connection.sendMessagePromise<{ starred: string[] }>({
            type: "hair/device/star",
            device_id: deviceId,
            command_name: commandName,
            starred,
        });
    }

    // --- Signal Monitor (Unknown Devices) ---

    getUnknownDevices(options?: {
        include_dismissed?: boolean;
        min_hits?: number;
        source?: SignalSourceId;
    }): Promise<UnknownDeviceSummary[]> {
        return this.hass.connection.sendMessagePromise<UnknownDeviceSummary[]>({
            type: "hair/unknown/devices",
            ...options,
        });
    }

    /** The Mirror's heard rows: known buttons as the Sniffer counts them. */
    getMirrorHeard(): Promise<MirrorHeardRow[]> {
        return this.hass.connection.sendMessagePromise<MirrorHeardRow[]>({
            type: "hair/mirror/heard",
        });
    }

    /** A heard button's recent presses, from Home Assistant's history of
     *  its Button entity (press_history.py). */
    getMirrorPresses(triggerId: string): Promise<PressHistory> {
        return this.hass.connection.sendMessagePromise<PressHistory>({
            type: "hair/mirror/presses",
            trigger_id: triggerId,
        });
    }

    getUnknownDevice(deviceId: string): Promise<UnknownDevice> {
        return this.hass.connection.sendMessagePromise<UnknownDevice>({
            type: "hair/unknown/device",
            device_id: deviceId,
        });
    }

    dismissUnknown(deviceId: string): Promise<{ dismissed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ dismissed: boolean }>({
            type: "hair/unknown/dismiss",
            device_id: deviceId,
        });
    }

    undismissUnknown(deviceId: string): Promise<{ undismissed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ undismissed: boolean }>({
            type: "hair/unknown/undismiss",
            device_id: deviceId,
        });
    }

    /** Close a radio card's "This code keeps changing." line. */
    dismissRfNotice(deviceId: string): Promise<{ dismissed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ dismissed: boolean }>({
            type: "hair/rf/notice/dismiss",
            device_id: deviceId,
        });
    }

    /** Recognize Remote on a card whose code keeps changing: start a
     *  session, end round 1's list ("No more buttons"), cancel it, or
     *  ask where it stands. */
    rfRecognizeStart(deviceId: string): Promise<RecognizeState> {
        return this.hass.connection.sendMessagePromise<RecognizeState>({
            type: "hair/rf/recognize/start",
            device_id: deviceId,
        });
    }

    rfRecognizeNext(deviceId: string): Promise<RecognizeState> {
        return this.hass.connection.sendMessagePromise<RecognizeState>({
            type: "hair/rf/recognize/next",
            device_id: deviceId,
        });
    }

    rfRecognizeCancel(deviceId: string): Promise<{ cancelled: boolean }> {
        return this.hass.connection.sendMessagePromise<{ cancelled: boolean }>({
            type: "hair/rf/recognize/cancel",
            device_id: deviceId,
        });
    }

    rfRecognizeState(deviceId: string): Promise<RecognizeState> {
        return this.hass.connection.sendMessagePromise<RecognizeState>({
            type: "hair/rf/recognize/state",
            device_id: deviceId,
        });
    }

    /** Every change of a Recognize Remote session, on any card
     *  (``hair_recognize_updated``). Returns an unsubscribe function. */
    async subscribeRecognizeUpdated(
        onEvent: (event: RecognizeState & { device_id: string }) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeEvents<RecognizeState & { device_id: string }>(
            (ev) => onEvent(ev.data),
            "hair_recognize_updated",
        );
    }

    assignSignal(payload: {
        device_id: string;
        signal_id: string;
        hair_device_id: string;
        command_name: string;
        command_category?: string;
        send_count?: number;
        repeat_count?: number;
    }): Promise<AssignResult> {
        return this.hass.connection.sendMessagePromise<AssignResult>({
            type: "hair/unknown/assign",
            ...payload,
        });
    }

    assignToNewDevice(payload: {
        device_id: string;
        signal_id: string;
        device_name: string;
        device_type: string;
        emitter_entity_ids: string[];
        command_name: string;
        command_category?: string;
        send_count?: number;
        repeat_count?: number;
    }): Promise<AssignResult> {
        return this.hass.connection.sendMessagePromise<AssignResult>({
            type: "hair/unknown/assign-new-device",
            ...payload,
        });
    }

    deleteSignal(
        deviceId: string,
        signalId: string,
    ): Promise<DeleteSignalResult> {
        return this.hass.connection.sendMessagePromise<DeleteSignalResult>({
            type: "hair/unknown/signal/delete",
            device_id: deviceId,
            signal_id: signalId,
        });
    }

    testSignal(
        signalId: string,
        emitterEntityId?: string,
    ): Promise<TestSignalResult> {
        const msg: Record<string, unknown> = {
            type: "hair/unknown/test",
            signal_id: signalId,
        };
        if (emitterEntityId) {
            msg.emitter_entity_id = emitterEntityId;
        }
        return this.hass.connection.sendMessagePromise<TestSignalResult>(msg);
    }

    renameUnknown(
        deviceId: string,
        label: string,
    ): Promise<{ label: string | null }> {
        return this.hass.connection.sendMessagePromise<{ label: string | null }>({
            type: "hair/unknown/rename",
            device_id: deviceId,
            label,
        });
    }

    clearUnknowns(source?: SignalSourceId): Promise<{ cleared: boolean }> {
        return this.hass.connection.sendMessagePromise<{ cleared: boolean }>({
            type: "hair/unknown/clear",
            ...(source ? { source } : {}),
        });
    }

    setSignalAlias(
        deviceId: string,
        signalId: string,
        alias: string,
    ): Promise<{ alias: string }> {
        return this.hass.connection.sendMessagePromise<{ alias: string }>({
            type: "hair/unknown/signal/set-alias",
            device_id: deviceId,
            signal_id: signalId,
            alias,
        });
    }

    /**
     * Persist a new order for one tab's remotes (Sniffer or Clipper).
     * ``deviceIds`` must be exactly the devices of that ``source``; the
     * backend rejects a mismatched set with ``invalid_format``.
     */
    reorderUnknownDevices(
        source: SignalSourceId,
        deviceIds: string[],
    ): Promise<{ reordered: boolean }> {
        return this.hass.connection.sendMessagePromise<{ reordered: boolean }>({
            type: "hair/unknown/reorder",
            source,
            device_ids: deviceIds,
        });
    }

    /**
     * Persist a new order for the signals within one remote. ``signalIds``
     * must list every signal on the remote exactly once; the backend rejects
     * a mismatched set with ``invalid_format``.
     */
    reorderUnknownSignals(
        deviceId: string,
        signalIds: string[],
    ): Promise<{ reordered: boolean }> {
        return this.hass.connection.sendMessagePromise<{ reordered: boolean }>({
            type: "hair/unknown/signal/reorder",
            device_id: deviceId,
            signal_ids: signalIds,
        });
    }

    // --- Clips (manual remotes / signals) ---

    createRemote(name: string): Promise<UnknownDevice> {
        return this.hass.connection.sendMessagePromise<UnknownDevice>({
            type: "hair/clip/create-remote",
            name,
        });
    }

    createSignal(payload: {
        device_id: string;
        pronto: string;
        alias?: string;
        send_count?: number;
        repeat_count?: number;
        send_spacing_ms?: number | null;
        send_spacing_block_us?: number | null;
    }): Promise<{ signal: UnknownSignal }> {
        return this.hass.connection.sendMessagePromise<{ signal: UnknownSignal }>({
            type: "hair/clip/create-signal",
            ...payload,
        });
    }

    editSignalPronto(payload: {
        device_id: string;
        signal_id: string;
        pronto: string;
        alias?: string | null;
        send_count?: number;
        repeat_count?: number;
        send_spacing_ms?: number | null;
        send_spacing_block_us?: number | null;
    }): Promise<{
        signal: UnknownSignal;
        triggers: { rewired: string[]; skipped: string[] };
    }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/unknown/signal/edit-pronto",
            ...payload,
        });
    }

    /** ``repair`` applies a repair the server offered (``repair_offer``);
     *  it is sent only when given. */
    validatePronto(
        pronto: string,
        repair?: string,
        asInfrared = false,
    ): Promise<ProntoValidation> {
        return this.hass.connection.sendMessagePromise<ProntoValidation>({
            type: "hair/clip/validate-pronto",
            pronto,
            ...(repair ? { repair } : {}),
            // Raw timings read as infrared (the add window only).
            ...(asInfrared ? { as_infrared: true } : {}),
        });
    }

    /** Everything the editor needs to render the send-spacing line
     *  (GH #151). Read-only: computed on request, stored nowhere. The
     *  editor asks on open, when the send count crosses 1, and when the
     *  code box's validated code changes. */
    sendSpacingInfo(payload: {
        pronto?: string | null;
        protocol?: string | null;
        code?: string | null;
        raw_timings?: number[] | null;
        frequency?: number | null;
        decoded_protocol?: string | null;
        decoded_address?: number | null;
        decoded_command?: number | null;
        decoded_fingerprint?: string | null;
        decode_covers?: boolean | null;
        tx_force_raw?: boolean;
        send_count?: number;
        repeat_count?: number;
        send_spacing_ms?: number | null;
        send_spacing_block_us?: number | null;
        restate?: boolean;
        device_id?: string | null;
        command_id?: string | null;
    }): Promise<SendSpacingInfo> {
        return this.hass.connection.sendMessagePromise<SendSpacingInfo>({
            type: "hair/send_spacing_info",
            ...payload,
        });
    }

    snapPreview(payload: {
        pronto: string;
        target_frequency: number;
    }): Promise<{ pronto: string; frequency_khz: number }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/unknown/signal/snap-preview",
            ...payload,
        });
    }

    updateCommand(payload: {
        device_id: string;
        command_id: string;
        name?: string;
        pronto?: string;
        /** A radio command's code and frequency (RF send round). */
        rf_code?: string;
        rf_frequency_hz?: number;
        send_count?: number;
        repeat_count?: number;
        send_spacing_ms?: number | null;
        send_spacing_block_us?: number | null;
    }): Promise<{
        command: IRCommand;
        triggers: { rewired: string[]; skipped: string[] };
        mappings_updated: number;
    }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/command/update",
            ...payload,
        });
    }

    deleteRemote(deviceId: string): Promise<{ deleted: boolean }> {
        return this.hass.connection.sendMessagePromise<{ deleted: boolean }>({
            type: "hair/clip/delete-remote",
            device_id: deviceId,
        });
    }

    deleteSniffedRemote(deviceId: string): Promise<{ deleted: boolean }> {
        return this.hass.connection.sendMessagePromise<{ deleted: boolean }>({
            type: "hair/unknown/delete-remote",
            device_id: deviceId,
        });
    }

    // --- Plucker (vendor code import) ---

    listPluckVendors(): Promise<{
        vendors: PluckVendor[];
        plucked_stores: PluckedStoreRecord[];
    }> {
        return this.hass.connection.sendMessagePromise<{
            vendors: PluckVendor[];
            plucked_stores: PluckedStoreRecord[];
        }>({
            type: "hair/pluck/list-vendors",
        });
    }

    /**
     * Learned-code stores found under .storage (0.10.3).
     *
     * Cheap: counts only, no decoding, so the Plucker can call it on
     * every load. Each store also lists its sub-devices (1.5.0), which
     * is what the Plucker's ghosts are drawn from.
     */
    listLearnedStores(): Promise<{
        stores: LearnedStore[];
        sources: PluckSource[];
    }> {
        return this.hass.connection.sendMessagePromise<{
            stores: LearnedStore[];
            sources: PluckSource[];
        }>({
            type: "hair/pluck/stores/list",
        });
    }

    /** Import a store and return its landing numbers: one sub-device
     *  when ``subdevice`` is given (a Plucker ghost), the whole store
     *  when it is not. */
    importLearnedStore(
        storeId: string,
        subdevice?: string,
    ): Promise<LearnedStoreImport> {
        return this.hass.connection.sendMessagePromise<LearnedStoreImport>({
            type: "hair/pluck/stores/import",
            store_id: storeId,
            ...(subdevice !== undefined ? { subdevice } : {}),
        });
    }

    /** Forget a plucked store's row. The plucked remotes stay. */
    forgetPluckedStore(recordId: string): Promise<{ forgotten: boolean }> {
        return this.hass.connection.sendMessagePromise<{ forgotten: boolean }>({
            type: "hair/pluck/stores/forget",
            record_id: recordId,
        });
    }

    runPluck(payload: {
        integration: string;
        vendor_entity_id: string;
        appliance: string;
        command_name: string;
    }): Promise<PluckRunResult> {
        return this.hass.connection.sendMessagePromise<PluckRunResult>({
            type: "hair/pluck/run",
            ...payload,
        });
    }

    createPluckedBlaster(payload: {
        vendor_entity_id: string;
        appliance: string;
        name: string;
    }): Promise<UnknownDevice> {
        return this.hass.connection.sendMessagePromise<UnknownDevice>({
            type: "hair/pluck/create-blaster",
            ...payload,
        });
    }

    createPluckedSignal(payload: {
        device_id: string;
        pronto: string;
        command_name: string;
        alias?: string;
    }): Promise<UnknownSignal> {
        return this.hass.connection.sendMessagePromise<UnknownSignal>({
            type: "hair/pluck/create-signal",
            ...payload,
        });
    }

    deletePluckedBlaster(deviceId: string): Promise<{ deleted: boolean }> {
        return this.hass.connection.sendMessagePromise<{ deleted: boolean }>({
            type: "hair/pluck/delete-blaster",
            device_id: deviceId,
        });
    }

    /**
     * Subscribe to live unknown-signal events via HA bus.
     * Returns an unsubscribe function.
     */
    async subscribeUnknownSignals(
        onEvent: (event: UnknownSignalEvent) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeEvents<UnknownSignalEvent>(
            (ev) => onEvent(ev.data),
            "hair_signal_detected",
        );
    }

    /**
     * Subscribe to signal-removed events (fired when signals are deleted
     * or assigned). Returns an unsubscribe function.
     */
    async subscribeSignalRemoved(
        onEvent: (event: SignalRemovedEvent) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeEvents<SignalRemovedEvent>(
            (ev) => onEvent(ev.data),
            "hair_signal_removed",
        );
    }

    /**
     * Subscribe to signal-updated events (fired when a signal's assignment
     * set changes: an assign, or a device command referencing it is added or
     * removed). Backed by the ``hair_signal_updated`` HA bus event. The
     * Sniffer/Clipper/Plucker wire this to refresh the green Assign badge and
     * yellow trigger dot live across browser tabs. Returns an unsubscribe fn.
     */
    async subscribeSignalUpdated(
        onEvent: (event: SignalUpdatedEvent) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeEvents<SignalUpdatedEvent>(
            (ev) => onEvent(ev.data),
            "hair_signal_updated",
        );
    }

    /**
     * Subscribe to dismiss-activity events. Fires (rate-limited) when a
     * signal arrives from a remote whose device fingerprint is in the
     * dismiss set. Backed by the ``hair_dismiss_activity`` HA bus event
     * which signal_monitor emits at Step 4 before dropping the signal.
     *
     * The Sniffer wires this to its "Show Dismissed" button glow + dot
     * indicator. The signal itself is NOT delivered through this channel
     * (and intentionally never reaches storage either) -- only the
     * device_fingerprint comes through, so consumers can tell which
     * dismissed remote is still firing without re-exposing the signal.
     */
    async subscribeDismissActivity(
        onEvent: (event: DismissActivityEvent) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeEvents<DismissActivityEvent>(
            (ev) => onEvent(ev.data),
            "hair_dismiss_activity",
        );
    }

    // --- Triggers ---

    listTriggers(): Promise<IRTrigger[]> {
        return this.hass.connection.sendMessagePromise<IRTrigger[]>({
            type: "hair/triggers",
        });
    }

    createTrigger(payload: {
        name: string;
        signal_fingerprint?: string;
        protocol?: string | null;
        code?: string | null;
        min_hits?: number;
        source_device_id?: string | null;
        source_command_id?: string | null;
        receiver_entity_ids?: string[];
        byte_hash?: string | null;
        decoded_fingerprint?: string | null;
        // Add Popups signpost 2, Track 3. Both optional/absent by
        // default -- the drawer's own + Add Trigger dialog never sends
        // either and stays drawer-owned/origin-less, unaffected.
        trigger_remote_id?: string | null;
        origin?: string | null;
    }): Promise<IRTrigger> {
        return this.hass.connection.sendMessagePromise<IRTrigger>({
            type: "hair/trigger/create",
            ...payload,
        });
    }

    /**
     * Add Popups signpost 2, Track 3: create a named trigger remote.
     * Manual tab calls this alone (0 triggers seeded); Closet/Device
     * tabs call it first, then loop createTrigger() with
     * trigger_remote_id set to the result's id (wigSignals() /
     * getDevice() supply what to loop over).
     */
    createTriggerRemote(payload: {
        name: string;
        receiver_scope?: string[];
        origin?: string | null;
        // Signpost 3, Track 2 item 2 / Track 3 item 1: set when this
        // remote is minted from a Sniffer/Clipper/Plucker catalog row
        // (the USE fork's non-Closet doors) -- every signal on that
        // row becomes a named trigger in capture order, and origin
        // defaults to "remote" server-side when this is set and origin
        // is omitted. Manual-tab creation (Track 2 3) omits this
        // entirely, exactly as before.
        promoted_from_unknown_id?: string | null;
    }): Promise<TriggerRemoteInfo> {
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo>({
            type: "hair/trigger-remote/create",
            ...payload,
        });
    }

    /**
     * Add Popups signpost 2, Track 3: delete a named remote (takes its
     * triggers with it, per the release-a.md ruling -- enforced
     * server-side). The dialog's only caller today is its own
     * best-effort rollback when Closet/Device seeding fails partway
     * through the create loop.
     */
    // --- Paired rolling remotes (rf_pairing) -----------------------------

    /** Start a Learn: two presses of the same rolling remote. With
     *  ``family`` and ``remote``, only that remote is learned. */
    rollingLearnStart(opts: {
        name?: string;
        family?: string;
        remote?: string;
        /** Take presses from this receiver only. */
        receiver?: string;
    } = {}): Promise<{ session_id: string; timeout_s: number; wants?: number }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/rolling/learn/start",
            ...(opts.name ? { name: opts.name } : {}),
            ...(opts.family && opts.remote
                ? { family: opts.family, remote: opts.remote }
                : {}),
            ...(opts.receiver ? { receiver: opts.receiver } : {}),
        });
    }

    rollingLearnStatus(sessionId: string): Promise<RollingLearnStatus> {
        return this.hass.connection.sendMessagePromise<RollingLearnStatus>({
            type: "hair/rolling/learn/status",
            session_id: sessionId,
        });
    }

    rollingLearnCancel(sessionId: string): Promise<{ cancelled: boolean }> {
        return this.hass.connection.sendMessagePromise<{ cancelled: boolean }>({
            type: "hair/rolling/learn/cancel",
            session_id: sessionId,
        });
    }

    /** The rolling remotes among a Remote's triggers, with their pairing. */
    rollingRemoteInfo(triggerRemoteId: string): Promise<{ remotes: RollingRemoteInfo[] }> {
        return this.hass.connection.sendMessagePromise<{ remotes: RollingRemoteInfo[] }>({
            type: "hair/rolling/remote_info",
            trigger_remote_id: triggerRemoteId,
        });
    }

    rollingPairForget(family: string, remote: string): Promise<{ forgotten: boolean }> {
        return this.hass.connection.sendMessagePromise<{ forgotten: boolean }>({
            type: "hair/rolling/pair/forget",
            family,
            remote,
        });
    }

    rollingPairClear(family: string, remote: string): Promise<{ cleared: boolean }> {
        return this.hass.connection.sendMessagePromise<{ cleared: boolean }>({
            type: "hair/rolling/pair/clear",
            family,
            remote,
        });
    }

    deleteTriggerRemote(remoteId: string): Promise<{ removed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ removed: boolean }>({
            type: "hair/trigger-remote/delete",
            remote_id: remoteId,
        });
    }

    /**
     * Add Popups signpost 2, Track 4: list all named trigger remotes
     * (the HAIR Triggers drawer is separate -- getTriggerDrawer() /
     * listTriggers() cover it). Track 3 deliberately left this
     * unwritten ("no caller yet"); the Trigger Remotes section's card
     * list and its + Add button's post-create/-delete refresh are that
     * caller now.
     */
    listTriggerRemotes(): Promise<TriggerRemoteInfo[]> {
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo[]>({
            type: "hair/trigger-remotes",
        });
    }

    /**
     * Persist a new order for the named Remotes (the Remotes section's
     * drag). ``remoteIds`` must be the complete current set, or the
     * backend rejects it with ``invalid_format``. Mirrors
     * ``reorderDevices``.
     */
    reorderTriggerRemotes(remoteIds: string[]): Promise<{ reordered: boolean }> {
        return this.hass.connection.sendMessagePromise<{ reordered: boolean }>({
            type: "hair/trigger-remotes/reorder",
            remote_ids: remoteIds,
        });
    }

    /**
     * Add Popups signpost 2, Track 5: rename a named remote (the
     * expand view's header rename-in-place, same pattern as
     * renameTriggerDrawer above but scoped to one remote_id).
     */
    renameTriggerRemote(
        remoteId: string,
        name: string,
    ): Promise<TriggerRemoteInfo> {
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo>({
            type: "hair/trigger-remote/rename",
            remote_id: remoteId,
            name,
        });
    }

    /**
     * Add Popups signpost 2, Track 5: clone a named remote AND its
     * triggers under a new name (owner ruling 2026-08-14 -- unlike
     * duplicateDevice above, this one's triggers ARE copied; see
     * ir-duplicate-trigger-remote-dialog.ts and the backend
     * ws_duplicate_trigger_remote docstring for the full semantics).
     */
    duplicateTriggerRemote(
        remoteId: string,
        newName: string,
        // Track 2 item 6: the duplicate dialog footer's receiver-chip
        // picker override. Omit to inherit the source's scope
        // unchanged (the pre-item-6 default); pass a list, including
        // an empty one, to set it explicitly.
        receiverScope?: string[],
    ): Promise<TriggerRemoteInfo> {
        const msg: Record<string, unknown> = {
            type: "hair/trigger-remote/duplicate",
            remote_id: remoteId,
            new_name: newName,
        };
        if (receiverScope !== undefined) msg.receiver_scope = receiverScope;
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo>(msg);
    }

    /**
     * Add Popups signpost 2, Track 5 follow-up (owner bench request,
     * 2026-08-14): set a named remote's receiver_scope after creation
     * -- the expand view's own ir-receiver-picker, mirroring
     * ir-device-detail.ts's emitter picker up top. Remote-level only,
     * same field the Add Trigger Remote dialog's footer picker
     * already writes at creation.
     */
    /**
     * Give a Remote a type, change it, or clear it (heard state, round
     * 2a). A change or clear removes the old state entity for good;
     * the panel warns first.
     */
    /** A typed Remote's state source: the Device's four keys and rules
     *  (hair/trigger-remote/set-power). */
    setTriggerRemotePower(
        remoteId: string,
        source: {
            power_sensor_entity_id: string | null;
            power_off_below_w: number | null;
            power_on_above_w: number | null;
            power_settle_s: number | null;
        },
    ): Promise<RemoteStateResult> {
        return this.hass.connection.sendMessagePromise<RemoteStateResult>({
            type: "hair/trigger-remote/set-power",
            remote_id: remoteId,
            ...source,
        });
    }

    /** A screen Remote's kind of cover (GH #313); null is shade. */
    setTriggerRemoteCoverClass(
        remoteId: string,
        coverDeviceClass: CoverDeviceClass | null,
    ): Promise<RemoteStateResult> {
        return this.hass.connection.sendMessagePromise<RemoteStateResult>({
            type: "hair/trigger-remote/set-cover-class",
            remote_id: remoteId,
            cover_device_class: coverDeviceClass,
        });
    }

    setTriggerRemoteType(
        remoteId: string,
        deviceType: RemoteTypeId | null,
        dryRun = false,
    ): Promise<RemoteStateResult> {
        return this.hass.connection.sendMessagePromise<RemoteStateResult>({
            type: "hair/trigger-remote/set-type",
            remote_id: remoteId,
            device_type: deviceType,
            dry_run: dryRun,
        });
    }

    /** Map one of a Remote's buttons to an action, or clear it (round 2a). */
    updateTriggerRemoteMapping(
        remoteId: string,
        triggerId: string,
        actionKey: string | null,
    ): Promise<RemoteStateResult> {
        return this.hass.connection.sendMessagePromise<RemoteStateResult>({
            type: "hair/trigger-remote/update-mapping",
            remote_id: remoteId,
            trigger_id: triggerId,
            action_key: actionKey,
        });
    }

    setTriggerRemoteReceiverScope(
        remoteId: string,
        receiverScope: string[],
    ): Promise<TriggerRemoteInfo> {
        return this.hass.connection.sendMessagePromise<TriggerRemoteInfo>({
            type: "hair/trigger-remote/set-receiver-scope",
            remote_id: remoteId,
            receiver_scope: receiverScope,
        });
    }

    /**
     * Pin storage (signpost 3, Track 2 item 5 / section 0b): add a
     * device to a remote's pinned_device_ids. Storage only -- no
     * retransmit/derivation behavior until signpost 4. First real
     * caller is ir-pin-prompt-dialog.ts's "Pin" button (Track 3.5);
     * the header Pin: chip group stays a readonly preview
     * (PINNING_UI_ENABLED) until that signpost.
     */
    pinTriggerRemoteDevice(
        remoteId: string,
        deviceId: string,
    ): Promise<PinResult> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/trigger-remote/pin",
            remote_id: remoteId,
            device_id: deviceId,
        });
    }

    /** What a pin does with its remote's presses (GH #294, GH #183):
     *  "send" every press, "except_power" (a toggle-power device only),
     *  or "track", sending nothing. ``ignoreEchoes`` (GH #378), when
     *  given, checks or unchecks the pin's Ignore echoes box; a Track
     *  only pin always reads checked. Either may be left out, and is
     *  then left as stored. */
    setPinMode(
        remoteId: string,
        deviceId: string,
        mode?: PinMode,
        ignoreEchoes?: boolean,
    ): Promise<{
        follow_only_device_ids: string[];
        track_only_device_ids: string[];
        echoes_heard_device_ids: string[];
    }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/trigger-remote/pin-mode",
            remote_id: remoteId,
            device_id: deviceId,
            ...(mode === undefined ? {} : { mode }),
            ...(ignoreEchoes === undefined ? {} : { ignore_echoes: ignoreEchoes }),
        });
    }

    /** Unpin, the reverse of pinTriggerRemoteDevice above. Not yet
     *  called anywhere (the chip group that will call it is gated),
     *  added alongside pin for symmetry. */
    unpinTriggerRemoteDevice(
        remoteId: string,
        deviceId: string,
    ): Promise<{ pinned_device_ids: string[] }> {
        return this.hass.connection.sendMessagePromise({
            type: "hair/trigger-remote/unpin",
            remote_id: remoteId,
            device_id: deviceId,
        });
    }

    /**
     * Add Popups signpost 2, Track 3: a wig's discrete-signal identities
     * (matrix cells excluded -- see the backend docstring), for the Add
     * Trigger Remote dialog's Closet tab to seed one createTrigger()
     * call per signal. Same EITHER/OR source shape wigMakeDevice uses.
     */
    wigSignals(
        source: { filename: string } | { codebookId: string },
    ): Promise<{ signals: WigSignalIdentity[] }> {
        return this.hass.connection.sendMessagePromise<{ signals: WigSignalIdentity[] }>({
            type: "hair/wigs/signals",
            ...("filename" in source
                ? { filename: source.filename }
                : { codebook_id: source.codebookId }),
        });
    }

    updateTrigger(
        triggerId: string,
        patch: Partial<{
            name: string;
            min_hits: number;
            enabled: boolean;
            receiver_entity_ids: string[];
            byte_hash: string | null;
            decoded_fingerprint: string | null;
        }>,
    ): Promise<IRTrigger> {
        return this.hass.connection.sendMessagePromise<IRTrigger>({
            type: "hair/trigger/update",
            trigger_id: triggerId,
            ...patch,
        });
    }

    deleteTrigger(triggerId: string): Promise<{ removed: boolean }> {
        return this.hass.connection.sendMessagePromise<{ removed: boolean }>({
            type: "hair/trigger/delete",
            trigger_id: triggerId,
        });
    }

    /**
     * Persist a new order for the HAIR Triggers drawer's row list
     * (Track B). ``triggerIds`` must list every trigger currently in
     * the drawer exactly once; the backend rejects a mismatched set
     * with ``invalid_format``. Mirrors ``reorderDevices``/
     * ``reorderCommands``.
     */
    reorderTriggers(triggerIds: string[]): Promise<{ reordered: boolean }> {
        return this.hass.connection.sendMessagePromise<{ reordered: boolean }>({
            type: "hair/trigger/reorder",
            trigger_ids: triggerIds,
        });
    }

    /** The HAIR Triggers drawer's identity (Track B header). */
    getTriggerDrawer(): Promise<TriggerDrawerInfo> {
        return this.hass.connection.sendMessagePromise<TriggerDrawerInfo>({
            type: "hair/trigger-drawer",
        });
    }

    /** Rename the HAIR Triggers drawer (header rename-in-place). */
    renameTriggerDrawer(name: string): Promise<TriggerDrawerInfo> {
        return this.hass.connection.sendMessagePromise<TriggerDrawerInfo>({
            type: "hair/trigger-drawer/rename",
            name,
        });
    }

    /**
     * Subscribe to real-time trigger-fired events via WS subscription.
     * Returns an unsubscribe function.
     */
    async subscribeTriggerFired(
        onEvent: (event: TriggerFiredEvent) => void,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeMessage<TriggerFiredEvent>(
            onEvent,
            { type: "hair/trigger/subscribe" },
        );
    }

    /**
     * Subscribe to the Candy Drawer's raw feed: every frame heard and
     * every send made, while subscribed. Admin only. Returns an
     * unsubscribe function; nothing is kept on either side after it.
     * ``static`` also asks for every single radio static capture; the
     * per-receiver summaries come either way.
     */
    async subscribeCandy(
        onEvent: (event: CandyEvent) => void,
        opts: { static?: boolean } = {},
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeMessage<CandyEvent>(
            onEvent,
            opts.static
                ? { type: "hair/candy/subscribe", static: true }
                : { type: "hair/candy/subscribe" },
        );
    }

    // --- Tangles: the fix flow (device-scoped findings, PR #129) ---

    /** List every open Tangles finding on a device -- derived live from
     * the comb on every call, never stored. */
    tangles(deviceId: string): Promise<TangleListing> {
        return this.hass.connection.sendMessagePromise<TangleListing>({
            type: "hair/device/tangles",
            device_id: deviceId,
        });
    }

    /** Read a candidate's bytes against a target's own label (or just
     * decode it, with no target) before committing to anything. Pure
     * read -- nothing armed, nothing written. */
    tanglePreRead(
        deviceId: string,
        pronto: string,
        target?: string,
    ): Promise<CandidateVerdict> {
        return this.hass.connection.sendMessagePromise<CandidateVerdict>({
            type: "hair/device/tangle/pre-read",
            device_id: deviceId,
            pronto,
            ...(target !== undefined ? { target } : {}),
        });
    }

    /** Fire a candidate at the real unit once. Nothing is saved; the
     * user watches the device and decides. */
    tangleTestSend(
        deviceId: string,
        pronto: string,
        sendCount = 1,
    ): Promise<TangleTestSendResult> {
        return this.hass.connection.sendMessagePromise<TangleTestSendResult>({
            type: "hair/device/tangle/test-send",
            device_id: deviceId,
            pronto,
            send_count: sendCount,
        });
    }

    /** Arm a one-shot capture for a target (or none, for a bare
     * listen), decorated with a pre-read verdict once something
     * arrives. Resolves immediately with {listening:true}; the single
     * capture or timeout event follows separately. Call the returned
     * unsubscribe on cancel or when the row stops listening -- only
     * one row may listen at a time. */
    async tangleListen(
        deviceId: string,
        onEvent: (event: TangleListenEvent) => void,
        target?: string,
        receiverEntityId?: string,
    ): Promise<() => Promise<void>> {
        return this.hass.connection.subscribeMessage<TangleListenEvent>(
            onEvent,
            {
                type: "hair/device/tangle/listen",
                device_id: deviceId,
                ...(target !== undefined ? { target } : {}),
                ...(receiverEntityId ? { receiver_entity_id: receiverEntityId } : {}),
            },
        );
    }

    /** The one door through the no-cell-editing wall: commit candidate
     * bytes to one cell/command with full provenance. ``tested: true``
     * is required -- a repair is committed after a press, not before
     * one -- and a candidate that reads as something else needs
     * ``readingDisagreed: true`` declared explicitly rather than
     * applied silently. ``sendsFired`` is this target's real send
     * tally, so the receipt can only claim air evidence it has. */
    tangleApply(payload: {
        deviceId: string;
        target: string;
        pronto: string;
        tested: boolean;
        sendsFired: number;
        source?: string;
        detail?: Record<string, unknown>;
        readingDisagreed?: boolean;
    }): Promise<TangleApplyResult> {
        return this.hass.connection.sendMessagePromise<TangleApplyResult>({
            type: "hair/device/tangle/apply",
            device_id: payload.deviceId,
            target: payload.target,
            pronto: payload.pronto,
            tested: payload.tested,
            sends_fired: payload.sendsFired,
            ...(payload.source !== undefined
                ? { source: payload.source }
                : {}),
            ...(payload.detail !== undefined
                ? { detail: payload.detail }
                : {}),
            ...(payload.readingDisagreed !== undefined
                ? { reading_disagreed: payload.readingDisagreed }
                : {}),
        });
    }

    /** Undo the single most recent repair on one target. One step of
     * undo only, not a history. */
    tangleRevert(
        deviceId: string,
        target: string,
    ): Promise<TangleRevertResult> {
        return this.hass.connection.sendMessagePromise<TangleRevertResult>({
            type: "hair/device/tangle/revert",
            device_id: deviceId,
            target,
        });
    }

    /** Resolve a candidate for every member of one cluster before
     * anything is written, plus the deterministic proof sample the UI
     * can say it will air-test. Pure read -- nothing armed. */
    tanglePlan(payload: {
        deviceId: string;
        cluster: string;
        witness?: string;
        witnessTarget?: string;
        candidates?: Record<string, unknown>;
    }): Promise<TangleBatchPlan> {
        return this.hass.connection.sendMessagePromise<TangleBatchPlan>({
            type: "hair/device/tangle/plan",
            device_id: payload.deviceId,
            cluster: payload.cluster,
            ...(payload.witness !== undefined
                ? { witness: payload.witness }
                : {}),
            ...(payload.witnessTarget !== undefined
                ? { witness_target: payload.witnessTarget }
                : {}),
            ...(payload.candidates !== undefined
                ? { candidates: payload.candidates }
                : {}),
        });
    }

    /** Re-plans server-side (never trusts a client-supplied plan) and
     * writes every member of one cluster in a single all-or-nothing
     * batch once the given sample has proven out. */
    tangleApplyBatch(payload: {
        deviceId: string;
        cluster: string;
        tested: boolean;
        testedTargets: string[];
        sendsFired: Record<string, number>;
        witness?: string;
        witnessTarget?: string;
        candidates?: Record<string, unknown>;
        readingDisagreed?: boolean;
    }): Promise<TangleApplyBatchResult> {
        return this.hass.connection.sendMessagePromise<TangleApplyBatchResult>(
            {
                type: "hair/device/tangle/apply-batch",
                device_id: payload.deviceId,
                cluster: payload.cluster,
                tested: payload.tested,
                tested_targets: payload.testedTargets,
                sends_fired: payload.sendsFired,
                ...(payload.witness !== undefined
                    ? { witness: payload.witness }
                    : {}),
                ...(payload.witnessTarget !== undefined
                    ? { witness_target: payload.witnessTarget }
                    : {}),
                ...(payload.candidates !== undefined
                    ? { candidates: payload.candidates }
                    : {}),
                ...(payload.readingDisagreed !== undefined
                    ? { reading_disagreed: payload.readingDisagreed }
                    : {}),
            },
        );
    }

    /** Undo every write recorded under one batch run id. */
    tangleRevertRun(
        deviceId: string,
        run: string,
    ): Promise<TangleRevertRunResult> {
        return this.hass.connection.sendMessagePromise<TangleRevertRunResult>(
            {
                type: "hair/device/tangle/revert-run",
                device_id: deviceId,
                run,
            },
        );
    }

    /** Record a KEEP attestation: the finding stays truthfully flagged
     * in the comb, but this row leaves the open worklist until its
     * bytes or map version change. ``tested: true`` is required --
     * keeping a code means having tried it. */
    /** Record the human answer behind one row, or behind several
     * rows settled by a single decision (issue 23).
     *
     * ONE CALL, not a loop. A duplicate pair kept on purpose is one
     * answer about two rows, and answering them one at a time would
     * write two records in two saves and mint two successor wigs for
     * a decision the person made once. The backend takes ``targets``
     * for exactly that and resolves every row before it stores any of
     * them, so a pair can never end up half answered.
     *
     * The single-target form stays because every other caller has one
     * row and the endpoint still takes ``target`` on its own. */
    tangleKeep(
        deviceId: string,
        target: string | readonly string[],
        tested: boolean,
        note?: string,
    ): Promise<TangleKeepResult> {
        const many = Array.isArray(target);
        return this.hass.connection.sendMessagePromise<TangleKeepResult>({
            type: "hair/device/tangle/keep",
            device_id: deviceId,
            ...(many ? { targets: [...target] } : { target }),
            tested,
            ...(note !== undefined ? { note } : {}),
        });
    }
}


/**
 * Can anything be plucked RIGHT NOW?
 *
 * The one rule shared by every ACTION PICKER that offers Plucker as a
 * source. Deliberately not the rule the Plucker TAB uses, and the
 * distinction is the whole point of this branch:
 *
 *   DISCOVERY SURFACES ALWAYS SHOW. The tab renders unconditionally,
 *   like Devices, Sniffer, Clipper, Closet and Mirror, and explains
 *   itself when it is empty. Hiding it is what made the feature
 *   invisible on exactly the hardware it was built for, twice.
 *
 *   ACTION PICKERS SHOW WHAT WORKS NOW. A dialog offering "pick a
 *   source for this new device" must not offer a route that cannot
 *   act, because there is nothing behind it to pick.
 *
 * One helper rather than a copy per site, so the next change to the
 * rule cannot miss one -- the previous arrangement had three sites and
 * two of them only claimed, in a comment, to agree with the third.
 */
/** What a drop that filed several remotes at once should say.
 *
 * A PURE FUNCTION RETURNING A KEY AND ITS PARAMS, never a sentence.
 * ``api.ts`` has one runtime import, ``matrix-lattice.ts``, which
 * itself imports nothing but types, so tsc emits the two together and
 * they run under node -- that is what lets the test RUN this rule
 * rather than read it, the way the two pluck helpers below are
 * already run. Localizing here would pull in ``localize.ts`` and
 * everything behind it, and take that away.
 *
 * Names are listed in the order the server filed them and capped, so a
 * forty-block file does not paint a paragraph. The count is always
 * exact; when the list is capped, the key carries the remainder.
 */
/** A paired rolling remote, as the panel sees it: never a counter. */
export interface RollingPairing {
    family: string;
    remote: string;
    name: string;
    learned_at: string;
    refused: number;
    last_refused: string | null;
    out_of_step: boolean;
}

export type RollingLearnState = "waiting" | "one_press" | "paired" | "timed_out";

export interface RollingLearnStatus {
    session_id: string;
    state: RollingLearnState;
    pairing: RollingPairing | null;
    fixed_code_heard: boolean;
    other_remote_heard: boolean;
    remaining_s: number;
    /** Presses the Learn wants (1 when a fresh press is remembered, else
     *  2) and presses heard: the sync line's dots. */
    wants?: number;
    heard?: number;
    /** The learned remote's Sniffer card, once paired. */
    card_id: string | null;
    /** The receiver the Learn takes presses from; null takes any. */
    receiver?: string | null;
}

export interface RollingRemoteInfo {
    family: string;
    family_name: string;
    remote: string;
    pairing: RollingPairing | null;
    /** The receiver that last heard this remote since HA started. */
    heard_by?: string | null;
}

/** An RF transmitter that was up but could not take a code's band while
 *  another transmitter on the device sent it (the Test line). */
export interface SkippedTransmitter {
    entity_id: string;
    name: string;
    band: string;
}

export interface LandedNotice {
    key: string;
    params: Record<string, string | number>;
}

/** What hair/trigger-remote/pin answers. A typed Remote that mapped
 *  nothing is filled from the Device just pinned (round 2a polish), and
 *  the fill_* fields say so, as set-type's do. */
export interface PinResult {
    pinned_device_ids: string[];
    fill_source?: "pin" | null;
    fill_count?: number;
    fill_device_name?: string | null;
}

/** The sentence a pin that filled buttons flashes: remotetype.fill_pin,
 *  the type pick's own words. Null when the pin filled nothing. Returns
 *  the key and its values so callers translate with tp(), as
 *  landedManyNotice below does. */
export function pinFillNotice(
    result: PinResult | null | undefined,
): { key: string; count: number; params: Record<string, string> } | null {
    const count = result?.fill_count ?? 0;
    if (result?.fill_source !== "pin" || count <= 0) return null;
    return {
        key: "remotetype.fill_pin",
        count,
        params: { device: result.fill_device_name ?? "" },
    };
}

export function landedManyNotice(
    filenames: string[],
    count: number,
): LandedNotice {
    const shown = filenames.slice(0, 4);
    const rest = count - shown.length;
    if (rest > 0) {
        return {
            key: "wigs.upload_landed_many_capped",
            params: { count, names: shown.join(", "), rest },
        };
    }
    return {
        key: "wigs.upload_landed_many",
        params: { count, names: shown.join(", ") },
    };
}

/**
 * Can this Plucker remote take "+ Pluck signal"?
 *
 * Plucking a signal replays one command by name through the remote's
 * vendor entity and appliance, so only a remote made with both (a
 * blaster made on this tab) can. A remote read from a learned-code
 * store has neither: its codes came from the store, and new ones come
 * the same way, by plucking the store again. A blaster whose vendor
 * integration is not loaded still shows the button, and the tab says
 * why it can't run.
 */
export function canPluckByName(device: {
    source?: string | null;
    vendor_entity_id?: string | null;
    appliance?: string | null;
} | null | undefined): boolean {
    return (
        device?.source === "plucked" &&
        !!device.vendor_entity_id &&
        !!device.appliance
    );
}

export function anyPluckReadyNow(sources: PluckSource[] | null | undefined): boolean {
    return (sources ?? []).some((source) =>
        Object.values(source.ready).includes(true),
    );
}

/**
 * One source's block on an empty Plucker card.
 *
 * ``name`` renders as a small centered label above ``body`` (owner
 * layout ruling, 2026-08-27, from the live screenshots). It comes from
 * the sources payload and is NEVER baked into the translated string,
 * which is why every body sentence starts clean with no brand prefix
 * and no colon: the name is already on screen, one line up, in every
 * language at once.
 */
export interface PluckEmptyBlock {
    integration: string;
    name: string;
    body: string;
}

/**
 * The empty Plucker card's source blocks, in render order.
 *
 * One block per SOURCE, never per mechanism: Tuya Local is registered
 * under both and is still one thing a person has. The rule, from the
 * plan's section 3:
 *
 *   ready anywhere  -> no block at all (there is something to pluck
 *                      from this source, so the card is not the place
 *                      to talk about it)
 *   loaded, nothing ready -> that source's own body
 *   not loaded      -> that source's own not-installed body, or the
 *                      generic one when it has none
 *
 * Key resolution, most specific first, because round two gave one
 * source a dialog-only wording and another its own not-installed
 * sentence:
 *
 *   loaded      pluck.empty.source.<id>_dialog (dialog only)
 *               pluck.empty.source.<id>
 *   not loaded  pluck.empty.source.<id>.not_installed
 *               pluck.empty.not_installed
 *
 * One source is exempt from the not-loaded line entirely. HAIR reads
 * OpenIRBlaster's code library for people who already have one; it is
 * not a route HAIR suggests setting up. Its block appears only where it
 * applies: the integration is loaded, or a store of its codes is
 * sitting in .storage. See UNADVERTISED_SOURCES below.
 *
 * A source that resolves to nothing contributes no block rather than
 * printing its own key at the user: `t()` falls back to en and then to
 * the key itself, and a raw `pluck.empty.source.foo` on screen is
 * worse than silence. A provider added later needs its own key added
 * with it, or it inherits the generic not-installed line.
 */
/**
 * Sources HAIR can read but does not recommend.
 *
 * A source in here gets a block only when this install actually has it.
 * Everything else still gets its not-installed line, which is what makes
 * the empty tab a shop window for the routes worth taking.
 */
const UNADVERTISED_SOURCES = new Set(["openirblaster"]);

export function pluckEmptyBlocks(
    sources: PluckSource[] | null | undefined,
    translate: (key: string, subs?: Record<string, string | number>) => string,
    where: "tab" | "dialog" = "tab",
): PluckEmptyBlock[] {
    const resolve = (keys: string[]): string | null => {
        for (const key of keys) {
            const line = translate(key);
            if (line !== key) return line;
        }
        return null;
    };
    const blocks: PluckEmptyBlock[] = [];
    for (const source of sources ?? []) {
        if (Object.values(source.ready).includes(true)) continue;
        // Loaded, or a store of its codes on disk. Written as the rule
        // reads rather than leaning on the line above: a source with a
        // store is ready, and a reader should not have to notice that to
        // see that this block only appears where it applies.
        const present = source.loaded || source.ready.storage === true;
        if (UNADVERTISED_SOURCES.has(source.integration) && !present) continue;
        const base = `pluck.empty.source.${source.integration}`;
        const body = source.loaded
            ? resolve(
                  where === "dialog"
                      ? [`${base}_dialog`, base]
                      : [base],
              )
            : resolve([`${base}.not_installed`, "pluck.empty.not_installed"]);
        if (body === null) continue;
        blocks.push({
            integration: source.integration,
            name: source.name,
            body,
        });
    }
    return blocks;
}
