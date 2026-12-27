"""Power-sensor based state correction for HAIR entities.

IR is one-way: a HAIR entity's on/off state is an ASSUMPTION based on the
last command sent. A configured power sensor is the first real feedback
loop -- somebody turns a device off with its physical remote, the sensed
draw goes away, and this module tells the entity to correct itself
instead of lying until the next HAIR send.

Owns one ``async_track_state_change_event`` subscription per device that
has ``power_sensor_entity_id`` configured. The source is either a power
sensor in watts or an on/off entity (models.py ``ON_OFF_DOMAINS``: a binary
sensor, switch, media player and so on). On each reading it classifies
the value, against the device's two thresholds for watts or by the state
itself for an on/off entity, and dispatches a verdict
that platform entities apply to their assumed state. A verdict is EVERY
reading outside the hysteresis gap, not only a threshold crossing: the
monitor keeps no last verdict, so a HAIR send the device never received
is still corrected by the next report. This module knows nothing about
platforms -- see ``climate.py`` / ``media_player.py`` / ``fan.py`` /
``light.py`` / ``switch.py`` for the entity-side correction (commit 3 of
the device settings + power sensor plan, ``docs/internal/plans/
device-settings-power-sensor-coding-plan.md``).

State model (owner-confirmed 2026-08-08, full detail in the design doc):
a verdict OVERRIDES both the last-sent assumption and any restored
(post-reboot) state -- the sensor is evidence, assumed state is just
belief. Readings inside the hysteresis band, or an unavailable/
unknown/non-numeric sensor, hold: no correction fires either way, so a
dead plug can never turn the house off. On (re)subscribe -- startup,
reload, or the sensor setting changing -- the current reading is
evaluated immediately rather than waiting for the next state-change
event, so a device switched off while HA was down reads off within
seconds of restart.

THE SETTLE WINDOW (0.17.2). Evidence wins, but not mid-spin-up. A plug
reports every 10 to 30 seconds, so the first report after a HAIR send is
usually the OLD draw: without a guard it flips the entity back to its
old state and the report after that flips it forward again. Every send
HAIR makes to a watched device (``SIGNAL_DEVICE_SENT``, whoever asked
for it) therefore opens a window of ``power_settle_seconds(device)``.
Inside the window readings are classified as before but not dispatched,
with one exception: when the send's expected state is known, a verdict
that agrees with it closes the window at once and is dispatched (the
early clear). When the window runs out, the handback evaluates the
current reading the way the seed does, with one difference: it
dispatches only a reading the plug reported after the send. A plug that
reports less often than the settle time still holds the pre-send reading
when the window closes, and that reading is not evidence about the send;
dispatching it would bring the flicker back at the end of the window.
The window is closed either way, so the plug's next real report is
dispatched as usual: a device that never got the IR is corrected at the
end of the window when the plug has reported since the send, and at its
next report otherwise.

An on/off source is the exception to that last rule: at the end of its
window its current state wins, whenever it was reported. A helper or a
template binary sensor writes its state only when it changes, so its
reading at the end is nearly always from before the send, and it never
reports again on its own: under the plug's rule a send the device
never received would stand until somebody flipped the source. A
watt plug reports on its own interval, which is why it keeps the rule.
A source that comes round to the send ends the window early, and one
that agreed all along changes nothing when it wins, so what matters at
the end is a disagreement, or after a toggle, which promises nothing,
whatever the source says. The cost is a source slower than its window:
its stale state wins at the end and its late change puts it right
again, so an on/off source defaults to a longer window
(``models.default_power_settle_s``).

The latest send wins, except that an active power retry keeps its window
through sends that do not change power. A window is
never persisted, so after a restart there is none and the seed behaves
as it always has. ``power_settle_s = 0`` is no window at all, which is
the old behaviour exactly. ``docs/internal/plans/power-bands.md``
section 2 and ``power-fed-state.md`` section 4 are the design.

TYPED REMOTES. A typed Remote whose type has power (``remote_state.
remote_power_eligible``) can have a state source of its own, with the
Device's four fields and every rule above, unchanged. Its entries are
keyed ``remote:<id>`` beside the Devices' plain ids, and its verdicts go
out on ``SIGNAL_REMOTE_POWER_VERDICT`` instead. A Remote sends nothing,
so what opens its settle window is a heard press that changes power: a
confirmed fire (``SIGNAL_REMOTE_PRESSED``) of a button mapped to
``turn_on``, ``turn_off`` or ``power_toggle``. On says on, off says off
and a toggle promises nothing, as a Device's send does. Any other press
opens no window. ``sync_remotes`` keeps the subscriptions in step with
the store, and a Remote's entity asks for the seed again once it is
listening (``SIGNAL_REMOTE_POWER_RESEED``).
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN, DeviceType
from .models import IRDevice, TriggerRemote, is_on_off_entity, power_settle_seconds
from .remote_state import (
    SIGNAL_REMOTE_POWER_RESEED,
    SIGNAL_REMOTE_POWER_VERDICT,
    SIGNAL_REMOTE_PRESSED,
    RemotePressed,
    remote_entity_config,
    remote_power_eligible,
)
from .send_follow import SPEED_CYCLE, keys_for_trigger, mapped_keys
from .send_signal import ORIGIN_AFTER_OFF, ORIGIN_ENTITY, SIGNAL_DEVICE_SENT, DeviceSent
from .storage import HAIRStore

_LOGGER = logging.getLogger(__name__)

# Dispatched as (device_id, verdict). One signal, not a signal-per-device
# family, mirroring SIGNAL_ADD_ENTITY's shape in entity_factory.py --
# subscribers filter on the device_id argument themselves.
SIGNAL_POWER_VERDICT = f"{DOMAIN}_power_verdict"

PowerVerdict = Literal["on", "off"]

# An on/off entity's state is the verdict, by its own domain's words: one
# row for each of ``ON_OFF_DOMAINS`` (models.py), so a word means
# something only where it is listed. Anything else holds, which covers
# unavailable, unknown, and a GPS tracker's zone names ("Work"), none of
# which says whether the device is on. Thresholds do not apply to them.
_ON_OFF: dict[str, PowerVerdict] = {"on": "on", "off": "off"}
_ON_OFF_OR_HOME: dict[str, PowerVerdict] = {
    **_ON_OFF, "home": "on", "not_home": "off",
}
_ON_OFF_STATES: dict[str, dict[str, PowerVerdict]] = {
    "binary_sensor": _ON_OFF_OR_HOME,
    "switch": _ON_OFF_OR_HOME,
    "input_boolean": _ON_OFF_OR_HOME,
    "device_tracker": _ON_OFF_OR_HOME,
    "media_player": {
        **_ON_OFF,
        "idle": "on",
        "playing": "on",
        "paused": "on",
        "buffering": "on",
        "standby": "off",
    },
    "remote": _ON_OFF,
    "light": _ON_OFF,
    "fan": _ON_OFF,
    "humidifier": _ON_OFF,
}


def classify_power_reading(
    state: State | None,
    off_below_w: float | None,
    on_above_w: float | None,
) -> PowerVerdict | None:
    """Classify a state-source reading.

    An on/off entity (``ON_OFF_DOMAINS``) is read by its state alone and
    the thresholds are ignored: see ``_ON_OFF_STATES``.

    A power sensor is classified against the device's thresholds:
    ``"off"`` at or below ``off_below_w``, ``"on"`` at or above
    ``on_above_w``, or ``None`` to hold (no correction) -- covering the
    hysteresis band itself, an unset/incomplete threshold pair,
    unavailable/unknown state, and a non-numeric reading. A ``kW``
    reading is converted to watts first so both thresholds and callers
    only ever compare in watts.
    """
    if state is not None and is_on_off_entity(state.entity_id):
        domain = state.entity_id.split(".", 1)[0]
        return _ON_OFF_STATES[domain].get(state.state)
    if off_below_w is None or on_above_w is None:
        return None
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None
    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPower.KILO_WATT:
        value *= 1000
    if value <= off_below_w:
        return "off"
    if value >= on_above_w:
        return "on"
    return None


# The window's clock. Monotonic, so a wall-clock jump cannot stretch or
# end a window; a module attribute so tests can move it.
_monotonic = time.monotonic


def _utcnow() -> datetime:
    """Wall-clock now, to compare with a state's ``last_reported``.

    Home Assistant stamps ``last_reported`` in UTC wall-clock time, so
    the send has to be stamped on the same clock (the monotonic one
    above cannot be compared with it). Same value as
    ``homeassistant.util.dt.utcnow``; a module attribute so tests can
    move it.
    """
    return datetime.now(UTC)

# Mapped actions whose send says which way the device should end up. A
# toggle, or a command mapped to anything else, says nothing.
_EXPECTED_BY_ACTION: tuple[tuple[str, PowerVerdict], ...] = (
    ("turn_on", "on"),
    ("turn_off", "off"),
)


def expected_power_state(
    device: IRDevice, sent: DeviceSent
) -> PowerVerdict | None:
    """The on/off state a send should leave the device in, if known.

    Taken from the send's structure and the device's own mapping, never
    from a command name: the matrix's power codes say it outright, any
    lattice cell is a running state, and a flat command says it only
    when it is the one mapped to turn on or turn off.
    """
    if sent.power in ("on", "off"):
        if device.power_toggles is True and sent.origin != ORIGIN_ENTITY:
            # A toggle's power code says only "the other state" (GH
            # #183). The entity's own setters send it knowing which way
            # it goes and say so; any other door does not know.
            return None
        return sent.power  # type: ignore[return-value]
    if sent.matrix_cell:
        return "on"
    if sent.command_id is None:
        return None
    command = device.get_command(sent.command_id)
    if command is None:
        return None
    name = command.name.casefold()
    mapping = device.entity_config.command_mapping
    # A command that is the device's toggle promises nothing, whatever
    # else it is mapped to: with turn_on and power_toggle on one button,
    # a turn_off falls back to that button, and reading it as "on" would
    # let a stale running-draw report clear the window early.
    if str(mapping.get("power_toggle") or "").casefold() == name:
        return None
    hits = {
        verdict
        for action, verdict in _EXPECTED_BY_ACTION
        if str(mapping.get(action) or "").casefold() == name
    }
    return hits.pop() if len(hits) == 1 else None


#: A Remote's entries in the monitor's tables: ``remote:<id>``, beside
#: the Devices' plain ids (both are uuids, so the two never meet).
_REMOTE_KEY = "remote:"

_POWER_KEYS = frozenset({"turn_on", "turn_off", "power_toggle"})


def is_power_command(device: IRDevice, sent: DeviceSent) -> bool:
    """Whether a send can supersede a pending power command.

    A full matrix cell carries the running state, including power. Replaying
    an older cell would also undo the newer cell's settings. An ambiguous
    power mapping or toggle can supersede a retry without itself being eligible.
    """
    keys = mapped_keys(device, sent)
    if sent.power in ("on", "off") or sent.matrix_cell or keys & _POWER_KEYS:
        return True
    # A fan whose power is driven by speed commands can wake on a named
    # speed or reach off through the cycle button. Flat climate mode codes
    # likewise select a running state. These can change power even without
    # a dedicated power mapping, but are not eligible for a retry themselves.
    if device.device_type == DeviceType.FAN:
        return SPEED_CYCLE in keys or any(
            key.startswith("speed_")
            and key.removeprefix("speed_").removesuffix("_reverse").isdigit()
            for key in keys
        )
    return device.device_type == DeviceType.AC and any(key.startswith("mode_") for key in keys)


def _remote_key(remote_id: str) -> str:
    return _REMOTE_KEY + remote_id


def expected_press_state(keys: frozenset[str]) -> PowerVerdict | None:
    """The on/off state a Remote's heard press says, if it says one.

    ``keys`` are the action keys the pressed button is mapped to. As
    for a Device's send, a toggle promises nothing whatever else the
    button is mapped to, and a button mapped to both on and off says
    nothing either.
    """
    if "power_toggle" in keys:
        return None
    on, off = "turn_on" in keys, "turn_off" in keys
    if on and not off:
        return "on"
    if off and not on:
        return "off"
    return None


@dataclass(slots=True)
class _PowerRetry:
    """At most one resend for the corresponding successful transmission."""

    sent: DeviceSent
    resend: Callable[[], Awaitable[None]]
    task: asyncio.Task[None] | None = None


@dataclass(slots=True, eq=False)
class _SettleWindow:
    """One open window. Compared by identity, never by value.

    The timer carries the window object itself, and fires only if that
    same object is still the device's window. A window replaced by a
    later send, cancelled by a removal, or belonging to a device that
    was deleted and re-created under the same id is therefore inert
    even if its timer somehow ran.
    """

    sent_at: float
    # The same moment on the wall clock, for the handback's test of
    # ``State.last_reported`` (see the module docstring).
    sent_wall: datetime
    expected: PowerVerdict | None
    handle: Any = None
    retry: _PowerRetry | None = None


def _power_contradicts_send(
    owner: IRDevice | TriggerRemote, state: State | None, window: _SettleWindow
) -> bool:
    """Only a newer, unambiguous reading is evidence for a retry."""
    reported = getattr(state, "last_reported", None)
    if reported is None or reported <= window.sent_wall:
        return False
    verdict = classify_power_reading(
        state, owner.power_off_below_w, owner.power_on_above_w
    )
    return verdict is not None and verdict != window.expected


class PowerMonitor:
    """Tracks the state sources of Devices and typed Remotes and
    dispatches on/off verdicts.

    Its tables are keyed by a Device's id or a Remote's ``remote:<id>``.
    """

    def __init__(self, hass: HomeAssistant, store: HAIRStore) -> None:
        self._hass = hass
        self._store = store
        self._unsub: dict[str, CALLBACK_TYPE] = {}
        self._windows: dict[str, _SettleWindow] = {}
        self._power_retries: dict[str, _PowerRetry] = {}
        self._unsub_sent: CALLBACK_TYPE | None = None
        self._unsub_pressed: CALLBACK_TYPE | None = None
        self._unsub_reseed: CALLBACK_TYPE | None = None
        # The source each watched Remote is subscribed to, so
        # sync_remotes can tell what changed.
        self._remote_sources: dict[str, str] = {}

    def start(self) -> None:
        """Subscribe every stored device that has a sensor configured.

        Must be called AFTER platform entities are set up (i.e. after
        ``async_forward_entry_setups``), since subscribing immediately
        evaluates and dispatches the sensor's current reading (the
        startup seed) -- an entity that isn't listening yet would miss
        it. ``__init__.py`` calls this right alongside
        ``SignalMonitor.async_start()``, in the same order.
        """
        if self._unsub_sent is None:
            self._unsub_sent = async_dispatcher_connect(
                self._hass, SIGNAL_DEVICE_SENT, self._on_device_sent
            )
            self._unsub_pressed = async_dispatcher_connect(
                self._hass, SIGNAL_REMOTE_PRESSED, self._on_remote_pressed
            )
            self._unsub_reseed = async_dispatcher_connect(
                self._hass, SIGNAL_REMOTE_POWER_RESEED, self._on_remote_reseed
            )
        for device in self._store.get_all_devices():
            self._subscribe(device.id, device.power_sensor_entity_id)
        for remote in self._store.get_all_trigger_remotes():
            self.rebuild_remote(remote)

    def stop(self) -> None:
        for name in ("_unsub_sent", "_unsub_pressed", "_unsub_reseed"):
            unsub = getattr(self, name)
            if unsub is not None:
                unsub()
                setattr(self, name, None)
        for key in list(self._power_retries):
            self.cancel_power_retry(key)
        for key in list(self._windows):
            self._cancel_window(key)
        for unsub in self._unsub.values():
            unsub()
        self._unsub.clear()
        self._remote_sources.clear()

    def rebuild_device(self, device: IRDevice) -> None:
        """Re-subscribe a single device after create/update.

        Called from ``DeviceManager`` so a sensor picked, changed, or
        cleared in the settings dialog takes effect immediately -- no
        integration reload needed. Safe to call for a device with no
        sensor configured; it simply tears down any prior subscription.

        An open settle window survives the rebuild with its deadline
        unchanged: its timer is cancelled and a fresh one armed for what
        is left, under the device's new settle value. Almost every edit
        lands here (a rename, a mapping, a command saved), so dropping
        the window would let the re-subscribe seed dispatch the stale
        reading the window was holding back, and the edit would flicker
        the entity. With the sensor cleared or the value set to 0 the
        window simply ends.
        """
        self.cancel_power_retry(device.id)
        self._rebuild(device.id, device, device.power_sensor_entity_id)

    def remove_device(self, device_id: str) -> None:
        """Tear down a device's subscription and window after it is deleted."""
        self.cancel_power_retry(device_id)
        self._cancel_window(device_id)
        self._unsubscribe(device_id)

    def rebuild_remote(self, remote: TriggerRemote) -> None:
        """``rebuild_device`` for a typed Remote: after its source, its
        thresholds or its type change. A Remote whose type cannot show
        power is not watched, whatever source it stores."""
        sensor_id = (
            remote.power_sensor_entity_id if remote_power_eligible(remote) else None
        )
        self._rebuild(_remote_key(remote.id), remote, sensor_id)
        if sensor_id:
            self._remote_sources[remote.id] = sensor_id
        else:
            self._remote_sources.pop(remote.id, None)

    def remove_remote(self, remote_id: str) -> None:
        """Tear down a Remote's subscription and window after it is deleted."""
        key = _remote_key(remote_id)
        self._cancel_window(key)
        self._unsubscribe(key)
        self._remote_sources.pop(remote_id, None)

    def sync_remotes(self) -> None:
        """Match the watched Remotes to the store. Idempotent.

        Called wherever a Remote changes (``event.sync_remote_entities``),
        so a Remote that is deleted, retyped or duplicated is picked up.
        A change of thresholds alone is the set-power door's, which
        calls ``rebuild_remote`` itself. Before ``start`` it does
        nothing: start subscribes everything.
        """
        if self._unsub_sent is None:
            return
        live = {remote.id: remote for remote in self._store.get_all_trigger_remotes()}
        for remote_id in list(self._remote_sources):
            if remote_id not in live:
                self.remove_remote(remote_id)
        for remote in live.values():
            wanted = (
                remote.power_sensor_entity_id
                if remote_power_eligible(remote)
                else None
            )
            if wanted != self._remote_sources.get(remote.id):
                self.rebuild_remote(remote)

    # -- internals ---------------------------------------------------

    def _owner(self, key: str) -> IRDevice | TriggerRemote | None:
        """The Device or watched Remote a table key stands for."""
        if key.startswith(_REMOTE_KEY):
            remote = self._store.get_trigger_remote(key[len(_REMOTE_KEY):])
            if remote is None or not remote_power_eligible(remote):
                return None
            return remote
        return self._store.get_device(key)

    def _dispatch(self, key: str, verdict: PowerVerdict) -> None:
        if key.startswith(_REMOTE_KEY):
            async_dispatcher_send(
                self._hass,
                SIGNAL_REMOTE_POWER_VERDICT,
                key[len(_REMOTE_KEY):],
                verdict,
            )
            return
        async_dispatcher_send(self._hass, SIGNAL_POWER_VERDICT, key, verdict)

    def _rebuild(
        self,
        key: str,
        owner: IRDevice | TriggerRemote,
        sensor_id: str | None,
    ) -> None:
        window = self._windows.get(key)
        self._cancel_window(key)
        self._unsubscribe(key)
        if window is not None and sensor_id:
            remaining = (
                window.sent_at + power_settle_seconds(owner) - _monotonic()
            )
            if remaining > 0:
                self._open_window(
                    key,
                    window.sent_at,
                    window.sent_wall,
                    window.expected,
                    remaining,
                )
        self._subscribe(key, sensor_id)

    def _subscribe(self, key: str, sensor_id: str | None) -> None:
        if not sensor_id:
            return

        @callback
        def _on_state_change(event: Event) -> None:
            self._evaluate(key, event.data.get("new_state"))

        self._unsub[key] = async_track_state_change_event(
            self._hass, [sensor_id], _on_state_change
        )
        # Startup seed (state-model rule 4): evaluate the CURRENT
        # reading now rather than waiting for the next state change.
        self._evaluate(key, self._hass.states.get(sensor_id))

    def _unsubscribe(self, key: str) -> None:
        unsub = self._unsub.pop(key, None)
        if unsub is not None:
            unsub()

    def _evaluate(self, key: str, state: State | None) -> None:
        owner = self._owner(key)
        if owner is None:
            return
        verdict = classify_power_reading(
            state, owner.power_off_below_w, owner.power_on_above_w
        )
        if verdict is None:
            return
        # The gate. Every path to a dispatch comes through here: a live
        # report, the seed at (re)subscribe, and the handback when a
        # window runs out.
        window = self._windows.get(key)
        if window is not None:
            if window.expected is None or verdict != window.expected:
                return
            # A retry uses fresh feedback even if a seed agrees with the command.
            if window.retry is not None and self._power_retries.get(key) is window.retry:
                reported = getattr(state, "last_reported", None)
                if reported is None or reported <= window.sent_wall:
                    return
                self.cancel_power_retry(key)
            self._cancel_window(key)
        self._dispatch(key, verdict)

    def prepare_power_retry(
        self,
        device: IRDevice,
        sent: DeviceSent,
        resend: Callable[[], Awaitable[None]],
        *,
        pinned: bool,
    ) -> bool:
        """Use a single initial press when feedback can verify a power command."""
        if not is_power_command(device, sent):
            return False
        self.cancel_power_retry(device.id)
        sensor_id = device.power_sensor_entity_id
        if (
            not sensor_id
            or is_on_off_entity(sensor_id)
            or device.id not in self._unsub
            or power_settle_seconds(device) <= 0
            or pinned
            or sent.heard
            or sent.origin != ORIGIN_ENTITY
            or device.power_toggles is True
            or (sent.matrix_cell and not sent.matrix_start)
        ):
            return False
        expected = expected_power_state(device, sent)
        config = device.entity_config
        if not (
            (expected == "on" and config.power_retry_on)
            or (expected == "off" and config.power_retry_off and not config.after_off)
        ):
            return False
        self._power_retries[device.id] = _PowerRetry(sent, resend)
        return True

    def cancel_power_retry(self, device_id: str, sent: DeviceSent | None = None) -> None:
        """Cancel the pending retry, optionally only for a specific send."""
        retry = self._power_retries.get(device_id)
        if retry is None or (sent is not None and sent is not retry.sent):
            return
        del self._power_retries[device_id]
        if retry.task is not None:
            retry.task.cancel()

    async def _run_power_retry(self, key: str, window: _SettleWindow) -> None:
        retry = window.retry
        if retry is None or self._power_retries.get(key) is not retry:
            return
        owner = self._owner(key)
        if owner is None or not owner.power_sensor_entity_id:
            return
        state = self._hass.states.get(owner.power_sensor_entity_id)
        try:
            if _power_contradicts_send(owner, state, window):
                _LOGGER.debug(
                    "Retrying %s power %s after contradictory feedback", key, window.expected
                )
                await retry.resend()
                return
        except Exception:
            _LOGGER.warning(
                "The power feedback retry on %s did not go out", key, exc_info=True
            )
        finally:
            if self._power_retries.get(key) is retry:
                del self._power_retries[key]
        self._evaluate(key, self._hass.states.get(owner.power_sensor_entity_id))

    # -- the settle window ---------------------------------------------

    @callback
    def _on_device_sent(self, sent: DeviceSent) -> None:
        """Open a window for a landed send to a watched device."""
        if sent.origin == ORIGIN_AFTER_OFF:
            # The after-off command's second press: the first send's
            # window, and the "off" it expects, stand.
            return
        device_id = sent.device_id
        if device_id not in self._unsub:
            # No sensor, so nothing to hold back.
            return
        device = self._store.get_device(device_id)
        if device is None:
            return
        retry = self._power_retries.get(device_id)
        if retry is not None and not is_power_command(device, sent):
            # Volume, input and other independent sends neither replace the
            # power expectation nor move its feedback deadline.
            return
        # The latest send wins: whatever window was open is replaced,
        # expected state and all.
        self._cancel_window(device_id)
        settle = power_settle_seconds(device)
        if settle <= 0:
            return
        if sent.heard:
            self.cancel_power_retry(device_id)
        self._open_window(
            device_id,
            _monotonic(),
            _utcnow(),
            expected_power_state(device, sent),
            settle,
            retry=retry if retry is not None and retry.sent is sent else None,
        )

    @callback
    def _on_remote_pressed(self, pressed: RemotePressed) -> None:
        """Open a window for a watched Remote's heard power press."""
        key = _remote_key(pressed.remote_id)
        if key not in self._unsub:
            return
        remote = self._owner(key)
        if remote is None:
            return
        keys = keys_for_trigger(
            remote_entity_config(remote).command_mapping, pressed.trigger_id
        )
        if not keys & _POWER_KEYS:
            # Volume, speed and the rest say nothing about power.
            return
        self._cancel_window(key)
        settle = power_settle_seconds(remote)
        if settle <= 0:
            return
        self._open_window(
            key, _monotonic(), _utcnow(), expected_press_state(keys), settle
        )

    @callback
    def _on_remote_reseed(self, remote_id: str) -> None:
        """A Remote's entity is listening now: the seed again, through
        the same gate as every other reading."""
        key = _remote_key(remote_id)
        sensor_id = self._remote_sources.get(remote_id)
        if key not in self._unsub or not sensor_id:
            return
        self._evaluate(key, self._hass.states.get(sensor_id))

    def _open_window(
        self,
        key: str,
        sent_at: float,
        sent_wall: datetime,
        expected: PowerVerdict | None,
        delay: float,
        *,
        retry: _PowerRetry | None = None,
    ) -> None:
        window = _SettleWindow(
            sent_at=sent_at, sent_wall=sent_wall, expected=expected, retry=retry
        )
        window.handle = self._hass.loop.call_later(
            delay, self._on_window_closed, key, window
        )
        self._windows[key] = window

    def _cancel_window(self, key: str) -> None:
        window = self._windows.pop(key, None)
        if window is not None and window.handle is not None:
            window.handle.cancel()

    def _on_window_closed(self, key: str, window: _SettleWindow) -> None:
        """The window ran out: hand the last word back to the sensor."""
        if self._windows.get(key) is not window:
            return
        del self._windows[key]
        owner = self._owner(key)
        if owner is None or key not in self._unsub:
            return
        sensor_id = owner.power_sensor_entity_id
        if not sensor_id:
            return
        # The seed, with one difference for a power sensor: a reading
        # the plug reported before the send is not evidence about it.
        # On a plug slower than the settle time that reading is the
        # pre-send draw, and dispatching it would flicker the entity
        # here instead of at the plug's next report. Hold it; the
        # window is closed, so that next report is dispatched as usual.
        # An on/off source may never report again, so its state wins
        # whenever it was reported (the module docstring).
        state = self._hass.states.get(sensor_id)
        if window.retry is not None and self._power_retries.get(key) is window.retry:
            if _power_contradicts_send(owner, state, window):
                window.retry.task = self._hass.async_create_task(
                    self._run_power_retry(key, window), name=f"hair power retry {key}"
                )
                return
            self.cancel_power_retry(key)
        if not is_on_off_entity(sensor_id):
            reported = getattr(state, "last_reported", None)
            if reported is None or reported < window.sent_wall:
                return
        self._evaluate(key, state)
