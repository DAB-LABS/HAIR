/**
 * What a device type change does, for the confirmation the device page
 * shows before it saves one: what happens to the device's Home
 * Assistant entity, and what the change takes away.
 *
 * The starred list means climate presets on an air conditioner and
 * named inputs on a media player, so leaving either type clears it
 * (``device/update`` in websocket_api.py). The names are listed in the
 * device's own command order, as the entity shows them. Pure, so the
 * test harness runs it under node.
 */
import type { IRDevice } from "./types.js";

export interface TypeChangeRemovals {
    /** "presets" on an air conditioner, "inputs" on a media player. */
    kind: "presets" | "inputs" | null;
    names: string[];
}

export function typeChangeRemovals(
    device: Pick<IRDevice, "device_type" | "commands"> &
        Partial<Pick<IRDevice, "entity_config">>,
    newType: string,
): TypeChangeRemovals {
    const kind =
        device.device_type === "ac"
            ? "presets"
            : device.device_type === "media_player"
              ? "inputs"
              : null;
    if (kind === null || newType === device.device_type) {
        return { kind: null, names: [] };
    }
    const starred = new Set(
        (device.entity_config?.starred ?? []).map((name) => name.toLowerCase()),
    );
    const names = (device.commands ?? [])
        .map((command) => command.name)
        .filter((name) => starred.has(name.toLowerCase()));
    return names.length ? { kind, names } : { kind: null, names: [] };
}

/**
 * What happens to the device's own Home Assistant entity. Other has
 * none of its own (every device has the remote entity, which stays), so
 * a change from Other adds one, a change to Other removes one, and any
 * other change replaces it with one of the new type.
 */
export type TypeChangeEntity = "replace" | "add" | "remove";

export function typeChangeEntity(oldType: string, newType: string): TypeChangeEntity {
    if (oldType === "other") return "add";
    if (newType === "other") return "remove";
    return "replace";
}
