/**
 * A receiver scope that outlives its receiver, the pure half.
 *
 * A Remote hears only through the receivers in its scope, and an empty
 * scope hears through every receiver. The backend renames a receiver in
 * every scope when Home Assistant renames it (receiver_scope.py) and
 * says which ids are gone (`receiver_scope_gone`). These are the panel's
 * rules for showing that, free of lit so the node tests run them.
 */

/** Where a scope stands:
 *  - "every": empty, so it hears through every receiver;
 *  - "fine": nothing in it is gone;
 *  - "some_gone": some receivers in it are gone, at least one isn't;
 *  - "all_gone": every receiver in it is gone, so nothing can fire it. */
export type ScopeState = "every" | "fine" | "some_gone" | "all_gone";

export function scopeState(
    scope: readonly string[],
    gone: readonly string[] | undefined,
): ScopeState {
    if (scope.length === 0) return "every";
    const goneSet = new Set(gone ?? []);
    const count = scope.filter((id) => goneSet.has(id)).length;
    if (count === 0) return "fine";
    return count === scope.length ? "all_gone" : "some_gone";
}

/** The gone ids, in the scope's own order. */
export function goneInScope(
    scope: readonly string[],
    gone: readonly string[] | undefined,
): string[] {
    const goneSet = new Set(gone ?? []);
    return scope.filter((id) => goneSet.has(id));
}

/** What a gone chip shows: the id without its domain
 *  ("bench_433_mhz_receiver"), since the chip itself says what kind of
 *  thing it is. Its tooltip keeps the whole id. */
export function goneName(entityId: string): string {
    const dot = entityId.indexOf(".");
    return dot >= 0 ? entityId.slice(dot + 1) : entityId;
}

/** The scope without one receiver, and whether that leaves it empty,
 *  which widens it to every receiver (the last x asks first). */
export function withoutReceiver(
    scope: readonly string[],
    entityId: string,
): { next: string[]; widens: boolean } {
    const next = scope.filter((id) => id !== entityId);
    return { next, widens: next.length === 0 && scope.length > 0 };
}
