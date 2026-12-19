"""Climate entity platform for HAIR (preset-based and matrix-based).

Two operating modes since Cold Cuts (v0.8.8), selected by
``IRDevice.climate_matrix``:

- PRESET mode (the original): discrete mapped commands (mode_cool,
  fan_low, temp_22...) from ``entity_config``. Untouched by Cold Cuts.
- MATRIX mode: the device carries a full climate state lattice in
  ``hair/matrices/<device_id>.matrix.json``; every user action resolves
  to ONE cell via ``wig_climate.resolve_cell`` and transmits that
  cell's complete-state Pronto. Vocabulary (fan/swing strings) is
  verbatim from the file -- the strings are lookup keys AND entity
  attribute values (addendum section 3).
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.climate import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    ATTR_SWING_MODE,
    ATTR_TEMPERATURE,
    SWING_OFF,
    SWING_ON,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util.unit_conversion import TemperatureConverter

from .after_off import async_after_off
from .const import DOMAIN, TOGGLE_POWER_ON_GAP_S, CommandSource, DeviceType
from .matrix_store import SIGNAL_MATRIX_CHANGED
from .models import IRDevice
from .power_monitor import SIGNAL_POWER_VERDICT, PowerVerdict
from .send_follow import follows, mapped_keys, toggle_already_there, toggles_power
from .send_signal import (
    ORIGIN_ENTITY,
    SIGNAL_DEVICE_SENT,
    DeviceSent,
)
from .wig_climate import (
    ModeCapabilities,
    cell_display_name,
    combined_temperature_range,
    ha_mode_for,
    matrix_capabilities,
    resolve_cell,
    state_display_name,
    unit_letter,
)
from .wig_format import cell_key

if TYPE_CHECKING:
    from .wig_format import ClimateCell, ClimateMatrix

# Home Assistant 2026.11 serves the climate temperature members as
# native_temperature_unit, native_current_temperature and
# native_target_temperature, and warns when an entity provides or reads the
# older names. HAIR provides the native names when the base class has them
# and the older names otherwise, never both. Remove this switch, and the
# older names, once hacs.json's minimum Home Assistant is 2026.11.
_NATIVE_TEMPERATURE = hasattr(ClimateEntity, "native_temperature_unit")

_LOGGER = logging.getLogger(__name__)

HVAC_MODE_TO_FEATURE: dict[HVACMode, str] = {
    HVACMode.COOL: "mode_cool",
    HVACMode.HEAT: "mode_heat",
    HVACMode.FAN_ONLY: "mode_fan_only",
    HVACMode.DRY: "mode_dry",
    HVACMode.AUTO: "mode_auto",
}

FAN_MODE_TO_FEATURE: dict[str, str] = {
    "low": "fan_low",
    "medium": "fan_medium",
    "high": "fan_high",
    "auto": "fan_auto",
}

# Swing on a flat AC: one button that toggles the louvres, or a code
# each way. Any of them gives the entity Home Assistant's swing control,
# with the two states on and off.
SWING_TOGGLE_KEY = "swing_toggle"
SWING_STATE_TO_FEATURE: dict[str, str] = {
    SWING_ON: "swing_on",
    SWING_OFF: "swing_off",
}
SWING_KEYS: tuple[str, ...] = (SWING_TOGGLE_KEY, *SWING_STATE_TO_FEATURE.values())


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    device_manager = data["device_manager"]
    factory = data["entity_factory"]

    entities: dict[str, HAIRClimateEntity] = {}

    @callback
    def _on_add(device: IRDevice) -> None:
        if device.device_type != DeviceType.AC:
            return
        if device.id in entities:
            return
        entity = HAIRClimateEntity(device, device_manager)
        entities[device.id] = entity
        async_add_entities([entity])

    @callback
    def _on_remove(device_id: str) -> None:
        entity = entities.pop(device_id, None)
        if entity is not None:
            hass.async_create_task(entity.async_remove())

    @callback
    def _on_update(device: IRDevice) -> None:
        entity = entities.get(device.id)
        if entity is not None:
            entity.update_device(device)

    factory.register_platform_hooks(
        "climate",
        on_add=_on_add,
        on_remove=_on_remove,
        on_update=_on_update,
    )
    factory.register_platform("climate", async_add_entities)

    for device in device_manager.get_all_devices():
        _on_add(device)


@dataclass
class _ClimateExtraStoredData(ExtraStoredData):
    """Reboot-survival payload for HAIRClimateEntity (098-final-review.md,
    "THE REQUIRED FIX: restore re-reads display-unit temperature as
    native").

    Home Assistant's state machine reports a climate entity's
    temperature attributes in the INSTALL's display unit, converting
    from whatever unit the entity itself declares --
    and matrix mode declares the FILE's native unit, which can differ
    from the install's display unit (see ``_declared_unit``'s
    docstring below). The old restore path read
    ``last_state.attributes[ATTR_TEMPERATURE]`` back as if it were
    already native, which silently applies one uncompensated
    display-unit conversion every restart: 23C -> 73.4 (as if F) ->
    164 -> 327 -> ... compounding without bound.

    This payload sidesteps the guesswork entirely: written and read
    only by this entity, always in the exact unit ``_target_temperature``
    already holds internally, so restore never has to infer which unit
    a bare number is in. See ``_restore_native_temperature`` for the
    one-time fallback path an entity takes on the first restart after
    this fix ships, before it has ever written this payload.
    """

    native_target_temperature: float | None
    # The person's last explicit fan and swing (GH #168): what a mode
    # switch goes back to once a mode offers them again. Optional, so a
    # payload written before they existed still reads.
    wanted_fan: str | None = None
    wanted_swing: str | None = None
    # The mode an entity restored OFF turns back on into, and whose fan
    # and swing lists it offers while off. The state only says "off".
    last_active_hvac_mode: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> _ClimateExtraStoredData | None:
        try:
            raw = restored["native_target_temperature"]
        except KeyError:
            return None

        def _text(key: str) -> str | None:
            value = restored.get(key)
            return value if isinstance(value, str) else None

        return cls(
            native_target_temperature=float(raw) if raw is not None else None,
            wanted_fan=_text("wanted_fan"),
            wanted_swing=_text("wanted_swing"),
            last_active_hvac_mode=_text("last_active_hvac_mode"),
        )


class HAIRClimateEntity(RestoreEntity, ClimateEntity):
    """IR-controlled climate device (preset-based or matrix-based)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, device: IRDevice, device_manager) -> None:
        self._device = device
        self._manager = device_manager
        self._attr_unique_id = f"hair_{device.id}_climate"
        self._attr_name = None
        self._hvac_mode = HVACMode.OFF
        self._target_temperature: float | None = None
        self._fan_mode: str | None = None
        # Matrix mode state (Cold Cuts). The matrix itself loads in
        # async_added_to_hass through the manager's cache (blocking
        # file I/O never runs in a constructor called on the loop).
        self._swing_mode: str | None = None
        # WANTED, BESIDE SHOWN (GH #168). ``_fan_mode``, ``_swing_mode``
        # and ``_target_temperature`` are what the card shows: the cell
        # that actually went out. These are the person's last explicit
        # choices, which every resolve asks for first, so a mode that
        # lacks a value sends its own and the next mode that has it goes
        # back to it. None means "nothing chosen": resolve then asks for
        # the shown value, which is what it always did.
        self._wanted_fan: str | None = None
        self._wanted_swing: str | None = None
        self._wanted_temperature: float | None = None
        self._matrix: ClimateMatrix | None = None
        # Per-mode capabilities of the loaded matrix, computed once per
        # load (wig_climate.matrix_capabilities).
        self._caps_matrix: ClimateMatrix | None = None
        self._caps: dict[str, ModeCapabilities] = {}
        self._temp_range: tuple[float, float] | None = None
        self._matrix_changed_unsub = None
        # Display name of the last transmitted cell ("Off"/"On" for
        # the power codes): the device page's current-cell readout
        # (owner ruling Q2). Display grammar since the second half
        # (owner ruling 2026-07-29): the machine cell_key never
        # appears on a user surface. None until the first send.
        self._matrix_cell: str | None = None
        # Climate presets: the star (climate-presets-star.md). The
        # starred command last sent through async_set_preset_mode, or
        # None. Every other setter clears it (see the actions below) so
        # the attribute never claims a preset the unit has since moved
        # off.
        #
        # SUPERSEDED 2026-08-23. The original reasoning, kept because it
        # is the argument the new rule has to answer:
        #
        #   Deliberately NOT restored across restarts: this is an
        #   assumed-state entity, nothing tells us the unit is still in
        #   that state after a reboot, and None is the honest answer.
        #
        # That is sound in isolation and inconsistent in place. The
        # audit (state-restore-audit.md, section 2c) put it plainly:
        # the same argument applies verbatim to hvac_mode, temperature,
        # fan_mode and swing_mode, which this file HAS always restored.
        # HAIR was willing to say "this AC is in cool at 73 with the fan
        # high" on no evidence and unwilling to say "and that
        # combination is the preset you named" -- and on the audit's own
        # device the preset was a NAME for exactly that restored triple.
        # The card was already claiming the state and only declining to
        # name it.
        #
        # RULED (owner, 2026-08-23, GH #115): restore it, WITH A MATCH
        # CHECK. The preset comes back only when the restored
        # mode/fan/temp still resolve to that starred command's own
        # cell. Any miss leaves it None. That answers the honesty
        # concern on its own terms rather than by ignoring it: the
        # attribute can never claim a preset the restored state
        # contradicts, which is a stronger guarantee than never
        # claiming anything. See _async_restore_state.
        self._preset_mode: str | None = None
        # Power monitoring (Device Settings, 0.9.8). The mode this
        # entity was in the last time it went off (by any means -- a
        # HAIR send or a power-verdict correction), so a later "on"
        # verdict has something to restore instead of guessing AUTO.
        # None only until the entity has ever been on.
        self._last_active_hvac_mode: HVACMode | None = None
        self._power_verdict_unsub: CALLBACK_TYPE | None = None
        self._device_sent_unsub: CALLBACK_TYPE | None = None
        # Climate room sensors (Device Settings, climate-sensors.md,
        # riding 0.9.8). Display-only mirror of a configured
        # thermometer/hygrometer -- no verdicts, no thresholds, and
        # unlike power this never corrects assumed on/off state or
        # sends IR. None until a sensor is configured and has reported
        # at least one valid reading.
        self._current_temperature: float | None = None
        self._current_humidity: float | None = None
        self._sensor_unsub: CALLBACK_TYPE | None = None
        self._seed_target_temperature()

    @property
    def _matrix_mode(self) -> bool:
        return self._device.climate_matrix

    async def async_added_to_hass(self) -> None:
        # Real HA calls the base hook (a no-op) here; the matrix load
        # is this entity's only other lifecycle need.
        if self._matrix_mode and self._matrix is None:
            await self._async_load_matrix()
        await self._async_restore_state()
        # Here, after the restore has been awaited, and not at the end of
        # the restore itself: that returns early on three paths, and an
        # entity with nothing to restore must register all the same.
        # The provider is read when a pinned send is resolved, so a send
        # that waited in the coalescer sees the state at send time.
        self._manager.register_climate_state(
            self._device.id, self._native_climate_state
        )
        self._power_verdict_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_POWER_VERDICT, self._handle_power_verdict
        )
        # The card follows what HAIR sends (0.10.1 item 7, GH #105).
        # Same shape as the power-verdict subscription right above, and
        # it layers UNDER it: a send is belief, the plug is evidence.
        self._device_sent_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_DEVICE_SENT, self._handle_device_sent
        )
        # A repair can rewrite one cell of a live device. Without this
        # the entity would keep transmitting the bytes it loaded at
        # startup, which are the broken ones.
        self._matrix_changed_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_MATRIX_CHANGED, self._handle_matrix_changed
        )
        self._subscribe_sensors()

    async def async_will_remove_from_hass(self) -> None:
        # Only our own registration: another entity for this device may
        # have registered since, and it must outlive this removal.
        self._manager.unregister_climate_state(
            self._device.id, self._native_climate_state
        )
        if self._power_verdict_unsub is not None:
            self._power_verdict_unsub()
            self._power_verdict_unsub = None
        if self._device_sent_unsub is not None:
            self._device_sent_unsub()
            self._device_sent_unsub = None
        if self._matrix_changed_unsub is not None:
            self._matrix_changed_unsub()
            self._matrix_changed_unsub = None
        self._unsubscribe_sensors()

    async def _async_restore_state(self) -> None:
        """Reboot survival (Device Settings, 0.9.8). Seeds mode,
        setpoint, fan, and swing from the entity's state before this
        restart. The power monitor's STARTUP SEED (power_monitor.py,
        commit 2) corrects the mode immediately after if a sensor is
        configured -- restore only has to get close, a configured
        sensor's evidence always wins.

        Matrix mode re-validates the restored combination against the
        CURRENT matrix via resolve_cell: the lattice may have changed
        since last run (a re-fit, a re-adopt), and a combination that
        no longer resolves is discarded wholesale rather than applied
        partially -- falls back to the blank state __init__ already
        set, not an error.
        """
        last_state = await self.async_get_last_state()
        if last_state is None:
            return
        try:
            restored_mode = HVACMode(last_state.state)
        except ValueError:
            return
        restored_temp = await self._restore_native_temperature(last_state)
        restored_fan = last_state.attributes.get(ATTR_FAN_MODE)
        restored_swing = last_state.attributes.get(ATTR_SWING_MODE)

        if self._matrix_mode:
            # The person's last explicit choices, when this entity wrote
            # them (GH #168); the shown values otherwise, which is all an
            # entity from before had.
            wanted_fan, wanted_swing = restored_fan, restored_swing
            extra = await self.async_get_last_extra_data()
            stored = (
                _ClimateExtraStoredData.from_dict(extra.as_dict())
                if extra is not None else None
            )
            if stored is not None:
                if stored.wanted_fan is not None:
                    wanted_fan = stored.wanted_fan
                if stored.wanted_swing is not None:
                    wanted_swing = stored.wanted_swing
            # 098-final-review.md's required fix: a sanity clamp on
            # top of the native-unit read above, so a value already
            # corrupted by the old bug (or any other bad number that
            # somehow made it into storage) self-heals to a real,
            # in-range setpoint on the next restart instead of
            # resurrecting forever. Cheap and safe either way --
            # resolve_cell below snaps to the nearest real cell
            # regardless, but it validates the COMBINATION, not the
            # raw value that gets written to _target_temperature.
            # The range is the one the entity offers (GH #168): the
            # cells', not the frame's.
            if restored_temp is not None and self._matrix is not None:
                low, high = self._matrix_temp_range()
                restored_temp = min(max(restored_temp, low), high)
            cell = None
            if restored_mode != HVACMode.OFF:
                file_mode = self._file_mode_for(restored_mode)
                cell = (
                    resolve_cell(
                        self._matrix, file_mode, wanted_fan, wanted_swing,
                        restored_temp,
                    )
                    if file_mode is not None and self._matrix is not None
                    else None
                )
                if cell is None:
                    return
            self._hvac_mode = restored_mode
            self._wanted_fan = wanted_fan
            self._wanted_swing = wanted_swing
            self._wanted_temperature = restored_temp
            if cell is not None:
                # SHOWN IS THE CELL (GH #168): what the card shows is the
                # state the restored combination resolves to, so a value
                # this mode does not have cannot come back on the card.
                # The restored setpoint goes first: in a mode with no
                # real temperature the cell leaves it, rather than the
                # seed the load wrote, as the value kept for later.
                if restored_temp is not None:
                    self._target_temperature = restored_temp
                self._show_cell(cell)
            else:
                self._fan_mode = restored_fan
                self._swing_mode = restored_swing
                if restored_temp is not None:
                    self._target_temperature = restored_temp
            if cell is not None:
                # matrix_cell, RE-DERIVED rather than read back
                # (restore completeness, 2026-08-23). It was never
                # scoped out; the readout simply postdates the 0.9.8
                # restore list (it arrived with 0.10.1 item 7 / GH
                # #105) and nobody added it when the feature landed, so
                # the device page's current-cell line went blank after
                # every restart.
                #
                # Re-derived from the cell the restored combination
                # just resolved to, rather than read from the stored
                # attribute, because re-derivation CANNOT disagree with
                # the restored values. A stored string could: the
                # lattice may have changed under it, or the display
                # unit may have (the name carries a converted
                # temperature), and then the readout would name a cell
                # the entity is not in. Same derivation the live
                # setters use, so the two doors cannot drift.
                self._matrix_cell = self._cell_display_name(cell)
                self._restore_preset(last_state, cell)
            else:
                # Restored OFF. The live async_turn_off writes exactly
                # this, so the readout agrees with itself whichever way
                # the entity got here. The preset stays None because
                # turning off clears it.
                self._matrix_cell = state_display_name("off")
        else:
            self._hvac_mode = restored_mode
            if restored_temp is not None:
                self._target_temperature = restored_temp
            if restored_fan is not None:
                self._fan_mode = restored_fan
            if restored_swing in SWING_STATE_TO_FEATURE:
                self._swing_mode = restored_swing
        if restored_mode != HVACMode.OFF:
            self._last_active_hvac_mode = restored_mode
        else:
            # Restored OFF: the state does not say which mode it was on
            # in last. Without it, the lists offered while off, and an
            # "on" that goes back to the last mode, used the first mode,
            # which may offer no fan at all, until it was turned on once.
            self._last_active_hvac_mode = await self._restore_last_active_mode()

    async def _restore_last_active_mode(self) -> HVACMode | None:
        """The mode this entity was last on in, from its own payload.
        None when it wrote none, or when the mode is no longer one this
        entity offers (a re-fit, a re-adopt, a changed mapping)."""
        extra = await self.async_get_last_extra_data()
        stored = (
            _ClimateExtraStoredData.from_dict(extra.as_dict())
            if extra is not None else None
        )
        if stored is None or stored.last_active_hvac_mode is None:
            return None
        try:
            mode = HVACMode(stored.last_active_hvac_mode)
        except ValueError:
            return None
        if mode == HVACMode.OFF or mode not in self.hvac_modes:
            return None
        return mode

    async def _restore_native_temperature(self, last_state: State) -> float | None:
        """The restored target temperature, in THIS entity's native
        unit -- the one ``_target_temperature`` always holds (098-
        final-review.md's required fix).

        Prefers ``extra_restore_state_data``: this entity's own
        payload from before its last shutdown, already native, no
        unit inference needed. Falls back to
        ``last_state.attributes[ATTR_TEMPERATURE]`` -- converting it
        from the install's display unit for matrix-mode entities only,
        since matrix mode is the one case where the entity's native
        unit (the FILE's unit) can differ from the install's display
        unit (see ``_declared_unit``'s docstring). Preset mode's
        native unit already IS the install's display unit by design,
        so its fallback stays a straight, unconverted read, same as
        before this fix.

        The fallback only fires for an entity that has never written
        the extra-data payload yet -- the one restart right after this
        fix ships. Every restart after that reads its own number back
        untouched, forever.
        """
        extra = await self.async_get_last_extra_data()
        if extra is not None:
            restored = _ClimateExtraStoredData.from_dict(extra.as_dict())
            if restored is not None:
                return restored.native_target_temperature
        raw_temp = last_state.attributes.get(ATTR_TEMPERATURE)
        if raw_temp is None:
            return None
        value = float(raw_temp)
        if self._matrix_mode and self.hass is not None:
            display_unit = self.hass.config.units.temperature_unit
            native_unit = self._declared_unit()
            if display_unit and display_unit != native_unit:
                value = TemperatureConverter.convert(value, display_unit, native_unit)
        return value

    @property
    def extra_restore_state_data(self) -> _ClimateExtraStoredData:
        # The temperature restore resolves with is the wanted one where
        # the person chose one (GH #168), which is the shown one on a
        # preset device and on any matrix entity nobody has set yet.
        target = (
            self._wanted_temperature if self._wanted_temperature is not None
            else self._target_temperature
        )
        return _ClimateExtraStoredData(
            target, wanted_fan=self._wanted_fan, wanted_swing=self._wanted_swing,
            last_active_hvac_mode=self._last_active_hvac_mode,
        )

    def _capture_active_mode(self) -> None:
        """Remember the mode about to be left, before flipping to OFF.

        Called at every transition to OFF -- a HAIR send or a power
        verdict -- so a later "on" verdict can restore last non-off
        mode/setpoint/fan/swing (the setpoint/fan/swing fields are
        never cleared on off, so remembering the mode is the only
        piece that would otherwise be lost).
        """
        if self._hvac_mode != HVACMode.OFF:
            self._last_active_hvac_mode = self._hvac_mode

    # -- the card follows what HAIR sends (0.10.1 item 7, GH #105) ------
    #
    # Until 0.10.1 only this entity's OWN services moved state, so the
    # STATE MATRIX card's SEND, a command row's SEND (including a saved
    # STATE row), a pinned Remote's retransmit and a HAIR button entity
    # all reached the air conditioner and left the thermostat card
    # where it was. mode0192 filed #105 about the preset half; the
    # owner's ruling in the same breath was the general one: ANY send
    # HAIR makes to a climate Device should move the card.
    #
    # SENT ONLY. A matrix Remote hearing the wall handset does not
    # touch the card unless it is PINNED, and then it is the pinned
    # SEND that does, arriving here like any other send.
    #
    # UNDER THE PLUG, NOT OVER IT. The 0.9.8 power monitor's rule is
    # unchanged: the sensor is evidence, assumed state is belief, so a
    # power verdict still overrides whatever was last sent. A verdict is
    # every plug report outside the hysteresis gap, held back only
    # inside the settle window that follows each send (0.17.2,
    # power_monitor.py). A HAIR "on" the unit never received shows on
    # until that window ends and is then corrected back to OFF by the
    # plug's current reading.

    @callback
    def _handle_device_sent(self, sent: DeviceSent) -> None:
        """Follow a landed send from anywhere in HAIR."""
        if sent.device_id != self._device.id:
            return
        if not follows(sent):
            # This entity's own service call. Its setter has already
            # written the state it intended, with the exact cell in
            # hand; re-deriving it here would write state twice and let
            # the derived reading overwrite the exact one.
            return
        if self._apply_sent(sent):
            self.async_write_ha_state()

    def _hvac_for_file_mode(self, file_mode: str | None) -> HVACMode | None:
        """The HA mode for a file mode key: the inverse of _file_mode_for."""
        if not file_mode:
            return None
        ha_value = ha_mode_for(file_mode)
        if ha_value is None:
            return None
        try:
            return HVACMode(ha_value)
        except ValueError:
            return None

    def _reverse_command_mapping(self) -> dict[str, str]:
        """``{command name (casefolded): feature key}``.

        The inverse of ``entity_config.command_mapping``, built per call
        rather than cached: a mapping change arrives through
        update_device with no signal of its own, and the map is a
        handful of entries.
        """
        return {
            str(name).casefold(): key
            for key, name in self._device.entity_config.command_mapping.items()
            if name
        }

    def _apply_sent(self, sent: DeviceSent) -> bool:
        """Move local state to match a send. True when anything moved.

        Shared by the dispatcher handler and this entity's own preset
        path, so a preset and a card SEND of the same cell land on
        exactly the same state. The caller writes state; this only
        decides.
        """
        before = (
            self._hvac_mode, self._fan_mode, self._swing_mode,
            self._target_temperature, self._matrix_cell, self._preset_mode,
        )
        if self._matrix_mode:
            self._apply_sent_matrix(sent)
        else:
            self._apply_sent_flat(sent)
        # A starred send IS an HA preset selection; anything else clears
        # the attribute, exactly as every setter on this entity does, so
        # it never claims a preset the unit has since moved off.
        self._preset_mode = sent.command_name if sent.starred else None
        after = (
            self._hvac_mode, self._fan_mode, self._swing_mode,
            self._target_temperature, self._matrix_cell, self._preset_mode,
        )
        return before != after

    def _native_climate_state(self) -> dict[str, Any] | None:
        """Where this entity is, in the FILE's vocabulary and unit.

        What the matrix listener reads to name a pinned send whose code
        the file stores under several settings (see
        ``DeviceManager.climate_state``). Native on purpose:
        ``_target_temperature`` is already in the file's unit, while the
        HA state attribute is converted to the install's, and an exact
        match against the file's temperatures would silently miss on a
        mixed-unit install. None outside matrix mode. ``mode`` is None
        while OFF, and for a mode the file does not map; ``off`` says
        which, for the card's Send on a toggle unit (GH #183).
        """
        if not self._matrix_mode:
            return None
        off = self._hvac_mode == HVACMode.OFF
        return {
            "mode": None if off else self._file_mode_for(self._hvac_mode),
            "fan": self._fan_mode,
            "swing": self._swing_mode,
            "temp": self._target_temperature,
            "off": off,
        }

    def _apply_sent_matrix(self, sent: DeviceSent) -> None:
        if sent.power in ("off", "on") and self._toggle_power:
            # A TOGGLE FLIPS, NEVER SETS (GH #183). The unit's power code
            # turns it the other way whichever of the file's power codes
            # was named, so the card goes the other way too.
            self._flip_power()
            return
        if sent.power == "off":
            self._capture_active_mode()
            self._hvac_mode = HVACMode.OFF
            self._matrix_cell = state_display_name("off")
            return
        if sent.power == "on":
            if self._hvac_mode == HVACMode.OFF:
                self._hvac_mode = (
                    self._last_active_hvac_mode
                    or self._first_matrix_hvac_mode()
                )
            self._matrix_cell = state_display_name("on")
            return
        cell = sent.matrix_cell
        if not cell:
            # A send with no coordinates: an extras button riding along
            # on a matrix device. It may still be starred, which the
            # caller handles; it moves no dimension.
            return
        if cell.get("lattice") is not None:
            # AN EXTRAS CELL MOVES THE READOUT AND NOTHING ELSE
            # (extras-in-the-matrix-card.md item 5b). Its coordinates
            # name a cell in an extras lattice, and the thermostat is
            # driven by the MAIN one: applying them here would move the
            # dial to a main-lattice state nothing transmitted, and do
            # it silently, because every coordinate the two lattices
            # share carries a different code.
            #
            # One difference from the branch above, and it is the
            # point: a plain button's name is not a state, so that one
            # leaves the readout alone. An extras cell IS a state, so
            # the readout says "(eco) cool / fan: auto / 22", which is
            # true, while the dial stays where the main lattice put it,
            # which is also true.
            self._matrix_cell = sent.command_name
            return
        # A cell reaching a toggle unit believed OFF sets its settings and
        # leaves it off (GH #183): the cell's power bit is clear, so the
        # unit stays off, and the card keeps the mode for the next on.
        stays_off = self._toggle_power and self._hvac_mode == HVACMode.OFF
        if cell.get("spanned"):
            self._apply_merged_group(cell)
        else:
            self._apply_coordinates(cell)
        if stays_off and self._hvac_mode != HVACMode.OFF:
            self._last_active_hvac_mode = self._hvac_mode
            self._hvac_mode = HVACMode.OFF
        # The readout says what went out, in the same display grammar
        # the Mirror row carries, which is exactly the send's name.
        self._matrix_cell = sent.command_name

    def _apply_coordinates(self, cell: dict[str, Any]) -> None:
        """Move every dimension the cell names."""
        mode = self._hvac_for_file_mode(cell.get("mode"))
        if mode is not None:
            self._hvac_mode = mode
        # A followed send is the state the unit is in, and the handset
        # press or preset behind it is the latest choice: it moves the
        # wanted values with the shown ones (GH #168).
        if cell.get("fan") is not None:
            self._fan_mode = cell["fan"]
            self._wanted_fan = cell["fan"]
        if cell.get("swing") is not None:
            self._swing_mode = cell["swing"]
            self._wanted_swing = cell["swing"]
        # In a mode whose temperature changes no code the setpoint stays
        # where the person put it, as ``_show_cell`` keeps it for HAIR's
        # own sends: the dial is hidden there, and the kept value is what
        # the next mode with a dial goes out at (GH #168).
        caps = self._capabilities().get(cell.get("mode"))
        if cell.get("temp") is not None and (
            caps is None or caps.has_temperature
        ):
            self._wanted_temperature = float(cell["temp"])
            # The cell's temp is in the FILE's unit, which is the unit
            # this entity declares in matrix mode, so it is already
            # native and HA converts for the card (_declared_unit's
            # docstring). No conversion here would be one too many.
            self._target_temperature = float(cell["temp"])

    def _apply_merged_group(self, cell: dict[str, Any]) -> None:
        """Follow a send whose code the file stores under several cells.

        A pinned remote's dry press goes out with the right bytes, but
        the file stores that one code at every dry temperature, so the
        send cannot say which temperature the handset showed. Moving
        the dial to the cell the send was resolved to would move it to
        whichever of those the file listed last, and the next cool from
        Home Assistant would then go out at that temperature: a change
        nobody asked for. So the card keeps what it can keep, and only
        where the result is still a cell that carries this code.

        A WHOLE COORDINATE, NOT A DIMENSION AT A TIME. The candidate is
        the card's current value on each spanned dimension and the
        cell's value everywhere else. It is adopted only when it is one
        of the group's members, because a group need not be every
        combination of its values: a fan that is in the group and a
        temperature that is in the group can still name a cell of
        another code. Otherwise the cell's own coordinates are adopted,
        as before. That gives up an in-group fan for the
        representative's when another dimension is outside the group,
        which always still lands on a member.

        THE DIAL STAYS WHERE IT IS when the unit demonstrably ignores
        temperature on the adopted branch (``temp_free``: the file
        stores every cell of it as this code). The handset's setpoint is
        unknown to us, and the dial where the user left it is what makes
        the next cool go out at the temperature they chose. Where the
        group covers only part of its branch the adopted temperature
        stands: there the unit does read it.

        A state code turns the card on. When the adopted mode is one the
        file does not map and the card is OFF, the first mapped member is
        adopted whole, never its mode alone, which could name another
        code.
        """
        spanned = cell.get("spanned") or {}
        if not isinstance(spanned, dict):
            spanned = {}
        # Tuples, whatever the send carried: a member that came through
        # JSON is a list, and a tuple candidate is never "in" a list of
        # lists. An entry that is not four coordinates is skipped rather
        # than trusted: this runs inside the dispatcher's callback, and
        # a malformed list must cost the card nothing worse than not
        # keeping a value.
        ordered = []
        raw_members = cell.get("members") or ()
        if not isinstance(raw_members, (list, tuple)):
            raw_members = ()
        for member in raw_members:
            if not isinstance(member, (list, tuple)) or len(member) != 4:
                continue
            if not all(v is None or isinstance(v, str) for v in member[:3]):
                continue
            temp = member[3]
            if temp is not None and (
                isinstance(temp, bool) or not isinstance(temp, (int, float))
            ):
                continue
            ordered.append((
                member[0], member[1], member[2],
                None if temp is None else float(temp),
            ))
        members = set(ordered)
        current = {
            "mode": (
                None if self._hvac_mode == HVACMode.OFF
                else self._file_mode_for(self._hvac_mode)
            ),
            "fan": self._fan_mode,
            "swing": self._swing_mode,
            "temp": (
                None if self._target_temperature is None
                else float(self._target_temperature)
            ),
        }
        dims = ("mode", "fan", "swing", "temp")
        own = (
            cell.get("mode"), cell.get("fan"), cell.get("swing"),
            None if cell.get("temp") is None else float(cell["temp"]),
        )
        candidate = tuple(
            current[dim] if dim in spanned else own[position]
            for position, dim in enumerate(dims)
        )
        adopted = candidate if (
            candidate[0] is not None and candidate in members
        ) else own
        before_temp = self._target_temperature
        before_wanted_temp = self._wanted_temperature
        was_off = self._hvac_mode == HVACMode.OFF
        self._apply_coordinates(dict(zip(dims, adopted, strict=True)))
        if (
            "temp" in spanned
            and cell.get("temp_free")
            and before_temp is not None
        ):
            self._target_temperature = before_temp
            self._wanted_temperature = before_wanted_temp
        if was_off and self._hvac_mode == HVACMode.OFF:
            for member in ordered:
                if self._hvac_for_file_mode(member[0]) is not None:
                    self._apply_coordinates(
                        dict(zip(dims, member, strict=True))
                    )
                    break

    def _apply_sent_flat(self, sent: DeviceSent) -> None:
        feature = self._reverse_command_mapping().get(
            sent.command_name.casefold()
        )
        if feature is None:
            # An unmapped command, starred or not, moves nothing. That
            # is mode0192's own suggestion for special-function presets
            # ("Sleep", "Turbo") and matches #105's skip-if-no-matrix-
            # correspondence line.
            return
        if toggles_power(mapped_keys(self._device, sent)):
            # A TOGGLE FLIPS (GH #183, one rule with every other
            # platform's send_follow.power_after). Until 1.2 this was an
            # on-transition only, which was wrong every second press of
            # a real toggle; the power sensor corrects either.
            self._flip_power()
            return
        if feature == "turn_off":
            self._capture_active_mode()
            self._hvac_mode = HVACMode.OFF
            return
        if feature == "turn_on":
            if self._hvac_mode == HVACMode.OFF:
                self._hvac_mode = HVACMode.AUTO
            return
        for mode, key in HVAC_MODE_TO_FEATURE.items():
            if key == feature:
                self._hvac_mode = mode
                return
        for fan, key in FAN_MODE_TO_FEATURE.items():
            if key == feature:
                self._fan_mode = fan
                return
        if feature in SWING_KEYS:
            if sent.command_name.casefold() in self._swing_toggle_names:
                self._swing_mode = (
                    SWING_OFF if self._flat_swing_mode == SWING_ON else SWING_ON
                )
            else:
                self._swing_mode = SWING_ON if feature == "swing_on" else SWING_OFF
            return
        if feature.startswith("temp_"):
            with contextlib.suppress(ValueError):
                self._target_temperature = float(feature[len("temp_"):])

    def _flip_power(self) -> None:
        """Follow a power toggle: the other state from the one believed.

        Off goes to the last mode the unit was in (the file's first, or
        AUTO for a preset device, when it has never been on), exactly as
        an "on" power verdict restores it.
        """
        if self._hvac_mode == HVACMode.OFF:
            fallback = (
                self._first_matrix_hvac_mode()
                if self._matrix_mode else HVACMode.AUTO
            )
            self._hvac_mode = self._last_active_hvac_mode or fallback
            if self._matrix_mode:
                self._matrix_cell = state_display_name("on")
        else:
            self._capture_active_mode()
            self._hvac_mode = HVACMode.OFF
            if self._matrix_mode:
                self._matrix_cell = state_display_name("off")

    @property
    def _wake_with_on(self) -> bool:
        """Send the file's own "on" code before a state from off (GH #323).

        For a matrix that has one, unless the user unticked it. Not for a
        one-Power-button unit, whose own path already sends its power
        code first (GH #183) and must not send it twice.
        """
        return (
            self._matrix_mode
            and not self._toggle_power
            and self._matrix is not None
            and self._matrix.on is not None
            and self._device.entity_config.wake_with_on
        )

    @property
    def _toggle_power(self) -> bool:
        """A matrix device whose power code toggles (GH #183)."""
        return self._matrix_mode and self._device.power_toggles is True

    @callback
    def _handle_power_verdict(self, device_id: str, verdict: PowerVerdict) -> None:
        """Apply a power_monitor.py verdict to assumed state.

        Bookkeeping only -- NEVER sends IR. "off": the mode goes OFF,
        same as a HAIR-initiated off; setpoint/fan/swing are left
        untouched so they're there to come back to. "on" while
        currently off: restore the last non-off mode (setpoint/fan/
        swing need no restoring -- they were never cleared), falling
        back to the same synthetic first-mode/AUTO convention
        async_turn_on already uses for a device that has never been on.

        Two edits with 0.10.1 item 7, both because a send now sets more
        than the mode. An "off" verdict clears the preset and the cell
        readout: the unit is demonstrably no longer in that preset, and
        leaving either would keep a stale claim on the card next to an
        OFF state. An "on" verdict restores ``_last_active_hvac_mode``,
        which the send handler now refreshes by construction, so "the
        last mode" means the last one HAIR actually SENT rather than the
        last one a service call happened to set.
        """
        if device_id != self._device.id:
            return
        if verdict == "off":
            self._capture_active_mode()
            self._hvac_mode = HVACMode.OFF
            self._preset_mode = None
            if self._matrix_mode:
                self._matrix_cell = state_display_name("off")
        else:
            if self._hvac_mode == HVACMode.OFF:
                fallback = (
                    self._first_matrix_hvac_mode()
                    if self._matrix_mode else HVACMode.AUTO
                )
                self._hvac_mode = self._last_active_hvac_mode or fallback
        self.async_write_ha_state()

    # -- room sensors (climate-sensors.md) -------------------------------
    #
    # Entity-side and display only, mirroring power_monitor.py's
    # subscription mechanics (one async_track_state_change_event per
    # configured sensor, evaluated once immediately at subscribe time
    # as a startup seed, then again on every event) without any of its
    # verdict/threshold machinery -- there is nothing here to classify,
    # just a reading to mirror or drop.
    #
    # Resubscribe on settings change rides update_device(), the same
    # entity_factory on_update hook this class already uses to repaint
    # after any device-record change (DeviceManager.async_update_device
    # calls it on every settings save, not just power-field ones) --
    # no PowerMonitor-style central tracking needed, this hook is
    # already exactly that for a single entity.

    def _subscribe_sensors(self) -> None:
        temp_id = self._device.temperature_sensor_entity_id
        humidity_id = self._device.humidity_sensor_entity_id
        ids = [sensor_id for sensor_id in (temp_id, humidity_id) if sensor_id]
        if not ids:
            return

        @callback
        def _on_state_change(event: Event) -> None:
            # GH #91: announce the fresh reading, or the dashboard card
            # serves the last WRITTEN value until an unrelated update
            # (a command, a power verdict) happens to flush state. Only
            # on an actual change: a measurement sensor can re-report
            # the same number.
            if self._apply_sensor_reading(
                event.data.get("entity_id"), event.data.get("new_state")
            ):
                self.async_write_ha_state()

        self._sensor_unsub = async_track_state_change_event(
            self.hass, ids, _on_state_change
        )
        # Startup seed, same rule as the power monitor's: evaluate the
        # CURRENT reading now rather than waiting for the next event.
        seeded = False
        if temp_id:
            seeded = self._apply_sensor_reading(
                temp_id, self.hass.states.get(temp_id)
            )
        if humidity_id:
            seeded = (
                self._apply_sensor_reading(
                    humidity_id, self.hass.states.get(humidity_id)
                )
                or seeded
            )
        # GH #91, the same announce rule for the seed: a reboot or a
        # settings save should show the room immediately, not the last
        # value written before it. Both call paths (async_added_to_hass
        # and the update_device hook) only reach here with hass set.
        if seeded and self.hass is not None:
            self.async_write_ha_state()

    def _unsubscribe_sensors(self) -> None:
        if self._sensor_unsub is not None:
            self._sensor_unsub()
            self._sensor_unsub = None

    def _apply_sensor_reading(
        self, entity_id: str | None, state: State | None
    ) -> bool:
        """Mirror one reading; True when the stored value changed."""
        if entity_id == self._device.temperature_sensor_entity_id:
            value = self._read_temperature(state)
            changed = value != self._current_temperature
            self._current_temperature = value
            return changed
        if entity_id == self._device.humidity_sensor_entity_id:
            value = self._read_numeric(state)
            changed = value != self._current_humidity
            self._current_humidity = value
            return changed
        return False

    def _read_temperature(self, state: State | None) -> float | None:
        value = self._read_numeric(state)
        if value is None or state is None:
            return value
        sensor_unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        target_unit = self._declared_unit()
        if not sensor_unit or sensor_unit == target_unit:
            return value
        return TemperatureConverter.convert(value, sensor_unit, target_unit)

    @staticmethod
    def _read_numeric(state: State | None) -> float | None:
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    async def _async_load_matrix(self) -> None:
        self._matrix = await self._manager.async_get_matrix(self._device.id)
        # Rebuilt on the next read (GH #168): a repair may have changed
        # the cells of the very object the manager hands back.
        self._caps_matrix = None
        if self._matrix is not None and self._target_temperature is None:
            # Seed the dial for the same reason presets seed (v0.6.1
            # bench find: no draggable target while None). Midpoint of
            # the range the cells cover (GH #168), snapped to the file's
            # precision; local state only, nothing transmits.
            m = self._matrix
            low, high = self._matrix_temp_range()
            step = m.precision or 1.0
            mid = (low + high) / 2
            self._target_temperature = low + round((mid - low) / step) * step

    # -- per-mode capabilities (GH #168) --------------------------------

    def _capabilities(self) -> dict[str, ModeCapabilities]:
        """Per-mode capabilities of the loaded matrix, built once per
        load: the properties read them on every state write. Every
        reload drops them (``_async_load_matrix``), since a cell repair
        rewrites bytes in place and the reload hands back the same
        object."""
        if self._matrix is None:
            return {}
        if self._caps_matrix is not self._matrix:
            self._caps = matrix_capabilities(self._matrix)
            self._temp_range = combined_temperature_range(
                self._matrix, self._caps
            )
            self._caps_matrix = self._matrix
        return self._caps

    def _matrix_temp_range(self) -> tuple[float, float]:
        """One temperature range for every mode, from the cells."""
        self._capabilities()
        if self._temp_range is None:  # no matrix: the file's bounds are moot
            return (0.0, 0.0)
        return self._temp_range

    def _list_mode_capabilities(self) -> ModeCapabilities | None:
        """The capabilities the card offers now: the current mode's, or
        while OFF, the mode the entity turns back on into (the last one
        it was in, else the file's first). None when that mode has no
        cells, and the frame's lists then answer as they always did."""
        mode = self._hvac_mode
        if mode == HVACMode.OFF:
            mode = self._last_active_hvac_mode or self._first_matrix_hvac_mode()
        file_mode = self._file_mode_for(mode)
        if file_mode is None:
            return None
        return self._capabilities().get(file_mode)

    def _mode_has_temperature(self) -> bool:
        caps = self._list_mode_capabilities()
        return True if caps is None else caps.has_temperature

    def _show_cell(self, cell: ClimateCell) -> None:
        """Show what went out: the cell's fan and swing, and its
        temperature where the mode reads one (GH #168). The wanted
        values stay as they are, for the next mode that offers them.

        In a mode where temperature changes no code the setpoint is
        left where the person put it: the dial is hidden there, and the
        kept value is what the next mode with a dial goes out at, the
        rule the merged-group follow already applies."""
        self._fan_mode = cell.fan
        self._swing_mode = cell.swing
        caps = self._capabilities().get(cell.mode)
        if cell.temp is not None and (caps is None or caps.has_temperature):
            self._target_temperature = cell.temp

    @callback
    def _handle_matrix_changed(self, owner_id: str) -> None:
        """Re-read the lattice a repair just rewrote."""
        if owner_id != self._device.id or not self._matrix_mode:
            return
        if self.hass is not None:
            self.hass.async_create_task(self._async_refresh_matrix())

    async def _async_refresh_matrix(self) -> None:
        await self._async_load_matrix()
        self.async_write_ha_state()

    def _declared_unit(self) -> str:
        """The unit this entity declares to HA, and the one every
        temperature it holds is in. HAIR's own code reads it here, never
        through the property HA reads (see ``_NATIVE_TEMPERATURE``).

        Preset mode: the installation's unit. Matrix mode: the
        FILE's native unit. Mirror images, both correct.

        Presets are unit-agnostic integers (a "Temp 22" command is 22
        in whatever unit the user's HA runs), so the entity must
        declare the installation's unit. Hardcoding Fahrenheit made a
        metric user's 16..30C presets display as -9C to -3C (the
        third-party review's B3, surfaced for real by GH #45).

        Matrix temps are the exact opposite (owner ruling 2026-07-29):
        data-native file numbers, each one a real state the remote
        encodes. Declaring the matrix's own unit hands HA core the
        truth, and core then converts BOTH ways dynamically -- the
        thermostat card displays 16C as 61F on an imperial install,
        and a 61F set-temperature comes back to this entity as 16.1C
        for resolve_cell to snap. Declaring the install's unit here
        instead (the preset rule) would relabel 16C as 16F: the GH #45
        bug, mirrored.
        """
        if self._matrix_mode:
            m = self._matrix
            if m is not None and m.unit == "F":
                return UnitOfTemperature.FAHRENHEIT
            return UnitOfTemperature.CELSIUS
        if self.hass is not None:
            return self.hass.config.units.temperature_unit
        return UnitOfTemperature.FAHRENHEIT

    def _get_target_temperature(self) -> float | None:
        """The setpoint, in ``_declared_unit``.

        None in a matrix mode where temperature changes no code (GH
        #168): the frontend hides the dial for a null target, and a
        static dry mode has nothing to set. The setpoint is kept, and
        comes back in the next mode that has one.
        """
        if (
            self._matrix_mode
            and self._matrix is not None
            and not self._mode_has_temperature()
        ):
            return None
        return self._target_temperature

    def _get_current_temperature(self) -> float | None:
        """The configured room sensor's last reading, converted to this
        entity's declared unit (climate-sensors.md). None with no
        sensor configured, or while its state is unavailable, unknown,
        or non-numeric -- the card drops the reading rather than
        holding a stale number.
        """
        return self._current_temperature

    # Exactly one set of names, chosen at import (see _NATIVE_TEMPERATURE).
    if _NATIVE_TEMPERATURE:
        native_temperature_unit = property(_declared_unit)
        native_target_temperature = property(_get_target_temperature)
        native_current_temperature = property(_get_current_temperature)
    else:
        temperature_unit = property(_declared_unit)
        target_temperature = property(_get_target_temperature)
        current_temperature = property(_get_current_temperature)

    def _seed_target_temperature(self) -> None:
        """Give the thermostat dial a handle to grab.

        The dial renders no draggable target while the target
        temperature is None, and nothing else can set the first
        target, so a preset-equipped entity would be stuck read-only
        (v0.6.1 bench find). Seed the median preset; purely local
        state, nothing transmits until the user actually drags.
        """
        if self._target_temperature is not None:
            return
        presets = self._device.entity_config.temperature_presets
        if presets:
            ordered = sorted(presets)
            self._target_temperature = float(ordered[len(ordered) // 2])

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self._device.id)},
            "name": self._device.name,
            "manufacturer": self._device.manufacturer or "HAIR",
            "model": self._device.model or "Air Conditioner",
        }

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = (
            ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        )
        # Climate presets: the star. Starred commands are the only
        # source of HA preset modes and they behave identically in
        # both operating modes, so the bit lands before the branches
        # split. Gated on the RESOLVED list rather than the raw
        # ``starred`` field: advertising PRESET_MODE with nothing to
        # select would put an empty picker on the more-info dialog.
        # The two agree in practice -- delete prunes the name -- so
        # this only ever differs on a store edited by hand.
        if self.preset_modes:
            features |= ClimateEntityFeature.PRESET_MODE
        if self._matrix_mode:
            m = self._matrix
            if m is not None:
                if m.fan_modes:
                    features |= ClimateEntityFeature.FAN_MODE
                if m.swing_modes:
                    features |= ClimateEntityFeature.SWING_MODE
                # Temperature is a per-branch dimension (census): only
                # a matrix with at least one temp-bearing cell can
                # honor a target, so only that matrix offers the dial.
                if any(c.temp is not None for c in m.cells):
                    features |= ClimateEntityFeature.TARGET_TEMPERATURE
            return features
        config = self._device.entity_config

        if config.fan_modes:
            features |= ClimateEntityFeature.FAN_MODE
        if self._has_flat_swing:
            features |= ClimateEntityFeature.SWING_MODE
        if config.temperature_presets:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE

        return features

    @property
    def hvac_modes(self) -> list[HVACMode]:
        if self._matrix_mode:
            # OFF plus the file's declared modes through the alias map,
            # order preserved -- the file's order is the remote's order.
            modes: list[HVACMode] = [HVACMode.OFF]
            if self._matrix is not None:
                for raw in self._matrix.modes:
                    ha_value = ha_mode_for(raw)
                    if ha_value is None:
                        continue
                    try:
                        mode = HVACMode(ha_value)
                    except ValueError:
                        continue
                    if mode not in modes:
                        modes.append(mode)
            return modes
        modes = [HVACMode.OFF]
        configured = self._device.entity_config.hvac_modes or []
        for raw in configured:
            try:
                mode = HVACMode(raw)
            except ValueError:
                continue
            if mode not in modes:
                modes.append(mode)
        if len(modes) == 1:
            # GH #58: an AC with power mapped but no discrete mode
            # commands (the common remote that cycles modes on the unit)
            # otherwise offers OFF as its only state, leaving the climate
            # card with no way to turn the unit on. Advertise AUTO as the
            # synthetic on-state: async_set_hvac_mode already falls back
            # to turn_on/power_toggle for an unmapped mode, and
            # async_turn_on already wakes into AUTO.
            mapping = self._device.entity_config.command_mapping
            if "turn_on" in mapping or "power_toggle" in mapping:
                modes.append(HVACMode.AUTO)
        return modes

    @property
    def hvac_mode(self) -> HVACMode:
        return self._hvac_mode

    @property
    def current_humidity(self) -> float | None:
        """The configured humidity sensor's last reading, a raw
        percentage passed through as-is (no unit conversion applies).
        Same None rules as current_temperature.
        """
        return self._current_humidity

    @property
    def min_temp(self) -> float:
        # ONE RANGE FOR EVERY MODE (GH #168 note, section 1): Home
        # Assistant checks a set_temperature against the range as it
        # stands before the call's own hvac_mode applies, so a per-mode
        # range would refuse "heat to 30" sent while in cool. The range
        # comes from the cells, so a thinned matrix narrows it.
        if self._matrix_mode and self._matrix is not None:
            return self._matrix_temp_range()[0]
        presets = self._device.entity_config.temperature_presets
        if presets:
            return float(min(presets))
        return 60.0

    @property
    def max_temp(self) -> float:
        if self._matrix_mode and self._matrix is not None:
            return self._matrix_temp_range()[1]
        presets = self._device.entity_config.temperature_presets
        if presets:
            return float(max(presets))
        return 86.0

    @property
    def target_temperature_step(self) -> float | None:
        # Matrix files declare their own precision (0.5-degree remotes
        # exist in the census); preset mode keeps HA's default step, as
        # it always has (None = base behavior).
        if self._matrix_mode and self._matrix is not None:
            return float(self._matrix.precision)
        return None

    @property
    def fan_modes(self) -> list[str] | None:
        if self._matrix_mode:
            if self._matrix is None:
                return None
            # Verbatim file vocabulary, never normalized: these strings
            # are the resolve_cell lookup keys (addendum section 3).
            # The CURRENT MODE's fans (GH #168), so Home Assistant offers
            # and accepts only what this mode can send; None when the
            # mode has no fan to choose.
            caps = self._list_mode_capabilities()
            if caps is None:
                return list(self._matrix.fan_modes) or None
            return list(caps.fans) or None
        return list(self._device.entity_config.fan_modes or []) or None

    @property
    def fan_mode(self) -> str | None:
        # Never a value outside the list (GH #168): a mode with no fan to
        # choose shows none. The sent fan is still kept for the readout.
        if self._matrix_mode and self._matrix is not None:
            caps = self._list_mode_capabilities()
            if caps is not None and not caps.fans:
                return None
        return self._fan_mode

    @property
    def _has_flat_swing(self) -> bool:
        """A flat AC with a swing command mapped: toggle, on or off."""
        if self._matrix_mode:
            return False
        mapping = self._device.entity_config.command_mapping
        return any(mapping.get(key) for key in SWING_KEYS)

    @property
    def _swing_toggle_names(self) -> frozenset[str]:
        """The swing commands that toggle, casefolded: Swing Toggle's, and
        one command mapped to both Swing On and Swing Off. A Swing On or
        Swing Off that is also one of these is sent as the toggle."""
        mapping = self._device.entity_config.command_mapping
        names = set()
        if mapping.get(SWING_TOGGLE_KEY):
            names.add(mapping[SWING_TOGGLE_KEY].casefold())
        on, off = mapping.get("swing_on"), mapping.get("swing_off")
        if on and off and on.casefold() == off.casefold():
            names.add(on.casefold())
        return frozenset(names)

    @property
    def _flat_swing_mode(self) -> str:
        """The swing a flat AC is believed to be in. Off until a swing
        command goes out, as power is off until one does."""
        return self._swing_mode if self._swing_mode == SWING_ON else SWING_OFF

    @property
    def swing_modes(self) -> list[str] | None:
        # A matrix lists the file's swings, verbatim for the same
        # lookup-key reason as fans. A flat AC has on and off.
        if self._matrix_mode and self._matrix is not None:
            caps = self._list_mode_capabilities()
            if caps is None:
                return list(self._matrix.swing_modes) or None
            return list(caps.swings) or None
        if self._has_flat_swing:
            return [SWING_ON, SWING_OFF]
        return None

    @property
    def swing_mode(self) -> str | None:
        # The same rule as ``fan_mode`` (GH #168).
        if self._matrix_mode:
            if self._matrix is not None:
                caps = self._list_mode_capabilities()
                if caps is not None and not caps.swings:
                    return None
            return self._swing_mode
        if self._has_flat_swing:
            return self._flat_swing_mode
        return None

    @property
    def preset_modes(self) -> list[str] | None:
        """The starred commands, in the device's own command order.

        Climate presets: the star (climate-presets-star.md). The
        stored ``starred`` list is in click order; what the picker
        shows is the row order of the device page, so a user reading
        the more-info dialog sees the same sequence they see on the
        command list. Filtered to commands that still exist -- the
        delete prune should keep the two in step, so this is a belt
        against a hand-edited store rather than a live case.

        None (not an empty list) when nothing is starred, so the
        picker is absent rather than empty.
        """
        starred = {
            name.casefold() for name in self._device.entity_config.starred
        }
        if not starred:
            return None
        names = [
            command.name
            for command in self._device.commands
            if command.name.casefold() in starred
        ]
        return names or None

    @property
    def preset_mode(self) -> str | None:
        return self._preset_mode

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self._matrix_mode:
            return None
        # The device page's current-cell readout (owner ruling Q2):
        # which complete state the unit last received from HAIR.
        return {"matrix_cell": self._matrix_cell}

    # -- matrix mode actions (Cold Cuts) --------------------------------
    #
    # Shared shape: update the LOCAL state the user asked for, then
    # resolve the full target state to one cell and transmit it --
    # every matrix send is a complete state, so fan/swing/temp always
    # travel together. While OFF, setters store state without sending
    # (no surprise blasts; the stored state rides out on the next
    # mode/on action). A resolve miss logs and sends nothing: matrices
    # are SPARSE (census: 158 explicit nulls) and a missing state is
    # file fact, not an error to throw at the user.
    #
    # Matrix mode NEVER reads entity_config.command_mapping: every
    # send resolves from the matrix file, so the Map action is
    # meaningless on a matrix device and the frontend simply hides it
    # (Cold Cuts second half, 2026-07-29) -- no backend enforcement,
    # because a stale mapping is inert here by construction. The
    # documented door: if preset modes ever revive on matrix devices,
    # the mapping comes back through _send, not through these paths.
    #
    # Home Assistant PRESET MODES (climate-presets-star.md) are not
    # that door and do not reopen it: a starred command is sent by id
    # through async_send_command, never resolved through
    # command_mapping, so the Map door stays shut in both modes. Note
    # the vocabulary clash the plan calls out -- "preset mode" in this
    # file's own names means the flat mapped-commands operating mode,
    # which is a different thing from HA's preset_mode selector.

    def _file_mode_for(self, hvac_mode: HVACMode) -> str | None:
        """The file's verbatim mode key for an HA mode, or None.

        First declared mode whose alias maps to the requested HA value:
        the exact inverse of how hvac_modes was built, so anything the
        entity offered can be mapped back.
        """
        if self._matrix is None:
            return None
        for raw in self._matrix.modes:
            if ha_mode_for(raw) == str(hvac_mode):
                return raw
        return None

    def _cell_display_name(self, cell: ClimateCell) -> str:
        """This cell's readout name, in the install's display unit.

        The display grammar names the send (owner ruling 2026-07-29,
        mockup CC4): the Mirror row and the matrix_cell attribute both
        read "cool / fan: auto / 22", never the compact fittings key.
        The temperature part converts to the INSTALL's unit (unit
        ruling 2026-07-29: live surfaces convert dynamically), so a
        C-file cell on an imperial install reads
        "cool / fan: auto / 72".

        Factored out of ``_async_send_cell`` 2026-08-23 so restore can
        re-derive the readout through the same derivation the live
        setters use. Two doors, one answer; if this ever changes, it
        changes for both at once.
        """
        m = self._matrix
        display_unit = (
            unit_letter(self.hass.config.units.temperature_unit)
            if self.hass is not None else None
        )
        return cell_display_name(
            cell,
            unit=m.unit if m is not None else "C",
            display_unit=display_unit,
            precision=m.precision if m is not None else 1.0,
        )

    def _restore_preset(self, last_state: State, cell: ClimateCell) -> None:
        """Restore the starred preset, but only if it still fits.

        The ruled middle path (owner, 2026-08-23, GH #115; see the
        superseded reasoning in ``__init__``). The stored preset name
        comes back ONLY when the restored mode/fan/temp resolve to the
        same cell that starred command itself resolves to. Any miss --
        the name is not starred any more, the command was deleted, it
        carries no coordinates, or the lattice moved under it -- leaves
        the preset None and touches nothing else.

        That is what keeps the attribute from ever claiming a preset
        the restored state contradicts, which was the whole force of
        the original refusal.

        A STATE row carries its own coordinates on ``sent_state``
        (0.10.1 item 7). A row minted before that and never matched by
        the setup backfill has none, and there is no re-validating a
        preset whose cell cannot be named: the live setter treats such
        a row as readout-only and refuses to parse display grammar, and
        so does this. Refusing here costs a preset name after a
        restart; guessing would cost the guarantee above.
        """
        name = last_state.attributes.get(ATTR_PRESET_MODE)
        if not name or name not in (self.preset_modes or []):
            return
        command = self._device.get_command_by_name(name)
        if command is None:
            return
        state = command.sent_state or {}
        if not state:
            return
        if state.get("lattice") is not None:
            # An extras STATE row can be starred like any other, and
            # restoring one would claim a preset for a state the
            # thermostat is not in: the coordinates below resolve
            # against the MAIN lattice, where the same coordinates are
            # a different code (item 5b). The docstring above already
            # rules this by analogy -- a miss leaves the preset None
            # and touches nothing else. Refusing costs a preset name
            # after a restart; guessing costs the guarantee.
            return
        starred_cell = resolve_cell(
            self._matrix,
            state.get("mode"),
            state.get("fan"),
            state.get("swing"),
            state.get("temp"),
        ) if self._matrix is not None else None
        if starred_cell is None or cell_key(starred_cell) != cell_key(cell):
            return
        self._preset_mode = name

    async def _async_send_cell(self, cell: ClimateCell) -> None:
        name = self._cell_display_name(cell)
        power_start = (
            self._device.entity_config.power_retry_on
            and self._hvac_mode == HVACMode.OFF
            and not self._toggle_power
            and not self._wake_with_on
        )
        await self._manager.async_send_matrix_cell(
            self._device.id, name, cell.pronto, cell.send_count,
            # Own send: the dispatcher handler ignores origin "entity"
            # because the lines below already write the exact state
            # this cell IS, with the cell in hand (0.10.1 item 7).
            cell={
                "mode": cell.mode, "fan": cell.fan,
                "swing": cell.swing, "temp": cell.temp,
            },
            origin=ORIGIN_ENTITY,
            **({"matrix_start": True} if power_start else {}),
        )
        self._matrix_cell = name
        # Show what actually went out: resolve_cell picks the nearest
        # available temperature, and falls back to the mode's own fan
        # and swing where the wanted ones are missing, and displaying a
        # state the unit never received would be a quiet lie (GH #168
        # for fan and swing; the temperature has always snapped).
        self._show_cell(cell)

    async def _async_resolve_and_send(self, hvac_mode: HVACMode) -> bool:
        cell = self._resolve_matrix_cell(hvac_mode)
        if cell is None:
            return False
        await self._async_send_cell(cell)
        return True

    def _resolve_matrix_cell(self, hvac_mode: HVACMode) -> ClimateCell | None:
        """The cell a send in ``hvac_mode`` would transmit, or None (and
        a warning saying why)."""
        if self._matrix is None:
            _LOGGER.warning(
                "Climate matrix for %s is not loaded; nothing sent",
                self._device.name,
            )
            return None
        file_mode = self._file_mode_for(hvac_mode)
        if file_mode is None:
            _LOGGER.warning(
                "No matrix mode on %s maps to %s; nothing sent",
                self._device.name, hvac_mode,
            )
            return None
        # Ask for the person's last explicit choices first (GH #168):
        # a mode that lacks one sends its own, and the next mode that
        # has it goes back to it.
        cell = resolve_cell(
            self._matrix, file_mode,
            self._wanted_fan if self._wanted_fan is not None else self._fan_mode,
            self._wanted_swing if self._wanted_swing is not None
            else self._swing_mode,
            self._wanted_temperature if self._wanted_temperature is not None
            else self._target_temperature,
        )
        if cell is None:
            _LOGGER.warning(
                "Matrix for %s has no cell for mode %s; nothing sent",
                self._device.name, file_mode,
            )
        return cell

    async def _async_send_power_code(self, power: str) -> bool:
        """Send a toggle unit's one power code (GH #183): ``on`` when the
        file has one, else ``off``. ``power`` is the state it is sent to
        reach, which the entity knows and says, so the power monitor
        expects it."""
        m = self._matrix
        if m is None:
            _LOGGER.warning(
                "Climate matrix for %s is not loaded; nothing sent",
                self._device.name,
            )
            return False
        name = state_display_name(power)
        await self._manager.async_send_matrix_cell(
            self._device.id, name, m.on or m.off,
            power=power, origin=ORIGIN_ENTITY,
        )
        self._matrix_cell = name
        return True

    async def _async_toggle_on(self, hvac_mode: HVACMode) -> None:
        """Turn the unit on into ``hvac_mode``: on first, then the cell.

        Two doors. A toggle unit (GH #183): its one power code, which is
        a full state frame with its own settings. A unit whose file has
        its own "on" code and ignores a state while off (GH #323,
        ``_wake_with_on``): that code. Either way the cell has to come
        second for the unit to end in the state asked for; the gap is
        ``TOGGLE_POWER_ON_GAP_S`` for both. A single frame carrying both
        is what the handset sends, and needs the protocol's field map.

        Both are sends the power monitor reads as "on", and the second
        replaces the window the first opened, so the settle time runs
        from the cell, the last frame out.
        """
        if self._toggle_power:
            if not await self._async_send_power_code("on"):
                return
            await asyncio.sleep(TOGGLE_POWER_ON_GAP_S)
            await self._async_resolve_and_send(hvac_mode)
            return
        # The wake path resolves first: a state the file doesn't have
        # sends nothing at all, not a bare "on" (GH #323).
        cell = self._resolve_matrix_cell(hvac_mode)
        if cell is None or not await self._async_send_power_code("on"):
            return
        await asyncio.sleep(TOGGLE_POWER_ON_GAP_S)
        await self._async_send_cell(cell)

    async def _async_matrix_off(self) -> None:
        if self._toggle_power:
            # Only when the unit is believed on: off while off would turn
            # it on (GH #183).
            sent = False
            if self._hvac_mode != HVACMode.OFF:
                sent = await self._async_send_power_code("off")
            self._capture_active_mode()
            self._hvac_mode = HVACMode.OFF
            self.async_write_ha_state()
            if sent:
                await self._after_off(resend=self._async_resend_power_off)
            return
        sent = False
        if self._matrix is None:
            _LOGGER.warning(
                "Climate matrix for %s is not loaded; nothing sent",
                self._device.name,
            )
        else:
            name = state_display_name("off")
            await self._manager.async_send_matrix_cell(
                self._device.id, name, self._matrix.off,
                power="off", origin=ORIGIN_ENTITY,
            )
            self._matrix_cell = name
            sent = True
        self._capture_active_mode()
        self._hvac_mode = HVACMode.OFF
        self.async_write_ha_state()
        if sent:
            await self._after_off(resend=self._async_resend_off_cell)

    async def _async_resend_off_cell(self, origin: str) -> bool:
        """The matrix's Off again, for the after-off command: the device
        has no Off command row, its Off is the file's off code."""
        if self._matrix is None:
            return False
        await self._manager.async_send_matrix_cell(
            self._device.id, state_display_name("off"), self._matrix.off,
            power="off", origin=origin,
        )
        return True

    async def _async_resend_power_off(self, origin: str) -> bool:
        """A toggle unit's one power code again, for the after-off
        command (GH #183's code, sent to reach off)."""
        m = self._matrix
        if m is None:
            return False
        await self._manager.async_send_matrix_cell(
            self._device.id, state_display_name("off"), m.on or m.off,
            power="off", origin=origin,
        )
        return True

    def _first_matrix_hvac_mode(self) -> HVACMode:
        """The on-state to display after a bare power-on.

        The file's first mode when one maps; AUTO otherwise (the same
        synthetic-on convention preset mode uses for GH #58).
        """
        modes = self.hvac_modes
        return modes[1] if len(modes) > 1 else HVACMode.AUTO

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._preset_mode = None
        if self._matrix_mode:
            if hvac_mode == HVACMode.OFF:
                await self._async_matrix_off()
                return
            if (
                self._toggle_power or self._wake_with_on
            ) and self._hvac_mode == HVACMode.OFF:
                # A mode from off is a turn on (GH #183, GH #323). A
                # temperature with a mode in the same call comes here
                # too; a bare temperature, fan or swing change from off
                # still sends nothing and waits for the mode.
                await self._async_toggle_on(hvac_mode)
            else:
                await self._async_resolve_and_send(hvac_mode)
            # Assumed-state entity: the mode records the user's intent
            # even on a sparse miss (the attr shows what really went
            # out last).
            self._hvac_mode = hvac_mode
            self.async_write_ha_state()
            return
        if hvac_mode == HVACMode.OFF:
            sent = False
            if not self._toggle_already_there(("turn_off", "power_toggle"), False):
                sent = await self._send("turn_off", "power_toggle")
            self._capture_active_mode()
            self._hvac_mode = HVACMode.OFF
            self.async_write_ha_state()
            if sent:
                await self._after_off()
            return

        feature = HVAC_MODE_TO_FEATURE.get(hvac_mode)
        if feature and await self._send(feature):
            self._hvac_mode = hvac_mode
            self.async_write_ha_state()
            return
        # Fall back to power-on if no mode-specific command was captured.
        if self._toggle_already_there(("turn_on", "power_toggle"), True):
            # The unit is believed on and power-on is the toggle: pressing
            # it would turn the unit off (GH #229 point 1). There is no
            # command for this mode, so nothing is sent and the mode the
            # entity shows stays as it is.
            self.async_write_ha_state()
            return
        if await self._send("turn_on", "power_toggle"):
            self._hvac_mode = hvac_mode
            self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        raw_target = kwargs.get(ATTR_TEMPERATURE)
        if raw_target is None:
            return
        # THE MODE IN THE SAME CALL (GH #168 note, section 2.1). Home
        # Assistant validates the range and then hands the whole call
        # here, ``hvac_mode`` included, and nowhere else: it never calls
        # set_hvac_mode for a set_temperature. So the mode is this
        # method's to apply, together with the temperature.
        raw_mode = kwargs.get(ATTR_HVAC_MODE)
        hvac_mode = HVACMode(raw_mode) if raw_mode is not None else None
        self._preset_mode = None
        if self._matrix_mode:
            self._target_temperature = float(raw_target)
            self._wanted_temperature = float(raw_target)
            if hvac_mode is not None:
                # One send: the mode path resolves the cell for the new
                # mode at the temperature just stored, or turns the unit
                # off and keeps the temperature for the next mode.
                await self.async_set_hvac_mode(hvac_mode)
                return
            if self._hvac_mode != HVACMode.OFF and self._mode_has_temperature():
                # _async_send_cell snaps the dial to the transmitted
                # cell's temperature. In a mode where temperature changes
                # no code the value is kept for the next mode and nothing
                # is sent (GH #168).
                await self._async_resolve_and_send(self._hvac_mode)
            self.async_write_ha_state()
            return
        # Bind a definitely-non-None float before the lambda below: mypy
        # does not carry the None-narrowing into a nested closure, so
        # ``target`` must already be a plain float where the lambda captures it.
        target = float(raw_target)
        presets = self._device.entity_config.temperature_presets or []
        snapped = (
            float(min(presets, key=lambda t: abs(t - target)))
            if presets else None
        )
        if hvac_mode == HVACMode.OFF:
            # Off with a temperature: keep the temperature, send no
            # temperature command to a unit being turned off, then off.
            self._target_temperature = target if snapped is None else snapped
            await self.async_set_hvac_mode(HVACMode.OFF)
            return
        if hvac_mode is not None and hvac_mode != self._hvac_mode:
            # Mode first, then temperature: the order a person presses
            # them. A mode the entity already shows is not pressed again.
            await self.async_set_hvac_mode(hvac_mode)
        if snapped is not None:
            target = snapped
            await self._send(f"temp_{int(snapped)}")
        self._target_temperature = target
        self.async_write_ha_state()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        self._preset_mode = None
        if self._matrix_mode:
            self._fan_mode = fan_mode
            self._wanted_fan = fan_mode
            if self._hvac_mode != HVACMode.OFF:
                await self._async_resolve_and_send(self._hvac_mode)
            self.async_write_ha_state()
            return
        feature = FAN_MODE_TO_FEATURE.get(fan_mode.lower())
        if feature and await self._send(feature):
            self._fan_mode = fan_mode
            self.async_write_ha_state()

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        if not self._matrix_mode:
            await self._async_set_flat_swing(swing_mode)
            return
        self._preset_mode = None
        self._swing_mode = swing_mode
        self._wanted_swing = swing_mode
        if self._hvac_mode != HVACMode.OFF:
            await self._async_resolve_and_send(self._hvac_mode)
        self.async_write_ha_state()

    async def _async_set_flat_swing(self, swing_mode: str) -> None:
        """Swing on a flat AC: the code for the state asked for when the
        remote has one, else the toggle, sent only when the louvres are
        believed to be in the other state (as power is)."""
        if swing_mode not in SWING_STATE_TO_FEATURE:
            return
        absolute = SWING_STATE_TO_FEATURE[swing_mode]
        absolute_name = self._device.entity_config.command_mapping.get(absolute)
        if absolute_name and absolute_name.casefold() not in self._swing_toggle_names:
            sent = await self._send(absolute)
        elif self._flat_swing_mode == swing_mode:
            return
        else:
            # The toggle, or the one command mapped both ways.
            sent = await self._send(SWING_TOGGLE_KEY, absolute)
        if sent:
            self._preset_mode = None
            self._swing_mode = swing_mode
            self.async_write_ha_state()

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Send the starred command named by ``preset_mode``.

        Climate presets: the star (climate-presets-star.md). One
        gesture, no vocabulary: the preset IS a command on this
        device, so the send is the ordinary command send -- on a
        matrix device the starred row is a real stored command
        carrying its cell's Pronto (``source == "matrix"``), so the
        same call covers both operating modes.

        A preset always transmits, including while the entity reads
        OFF: selecting a preset is an explicit "go there", unlike the
        matrix dial setters that store state and wait (plan section
        3.3).

        THE DIAL NOW FOLLOWS (0.10.1 item 7, GH #105). climate-presets-
        star.md 3.3's "leave the dial where it was" is REVERSED: a
        preset moves mode, fan, swing and temperature like any other
        send. What changed is not the appetite for parsing the display
        name -- that is still refused -- but that a STATE row now
        CARRIES its coordinates (``IRCommand.sent_state``), so the
        state can be read as data instead of guessed from grammar.
        A preset with no coordinates behind it still moves nothing but
        the attribute, which is mode0192's own suggestion for
        special-function presets.

        The state effect goes through the same ``_apply_sent`` the
        dispatcher handler uses, applied directly here because the
        dispatch this send raises is tagged origin "entity" and the
        handler ignores it. One derivation, two doors.
        """
        command = self._device.get_command_by_name(preset_mode)
        if command is None or preset_mode not in (self.preset_modes or []):
            _LOGGER.warning(
                "No starred command named %s on %s; nothing sent",
                preset_mode, self._device.name,
            )
            return
        state = command.sent_state or {}
        power = state.get("power")
        if (
            self._wake_with_on
            and self._hvac_mode == HVACMode.OFF
            and command.source == CommandSource.MATRIX
            and state.get("mode")
            and not power
            # A starred state from off wakes the unit first (GH #323),
            # as a mode does.
            and await self._async_send_power_code("on")
        ):
            await asyncio.sleep(TOGGLE_POWER_ON_GAP_S)
        await self._manager.async_send_command(
            self._device.id, command.id, origin=ORIGIN_ENTITY
        )
        self._apply_sent(DeviceSent(
            device_id=self._device.id,
            command_id=command.id,
            command_name=command.name,
            matrix_cell=None if power else (dict(state) or None),
            power=power,
            starred=True,
            origin=ORIGIN_ENTITY,
        ))
        if (
            self._matrix_mode
            and command.source == CommandSource.MATRIX
            and not state
        ):
            # A STATE row minted before item 7 and never matched by the
            # setup backfill: no coordinates to move the dial with, but
            # its name IS its cell's display name (that is how
            # save-state-as-command mints it), so the readout can still
            # follow. Better than nothing, and exactly what 0.10.0 did.
            self._matrix_cell = command.name
        self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        self._preset_mode = None
        if self._toggle_power:
            # GH #183: on from off is the power code then the cell; on
            # while on is the cell alone, never the power code, which
            # would turn the unit off.
            if self._hvac_mode == HVACMode.OFF:
                target = (
                    self._last_active_hvac_mode
                    or self._first_matrix_hvac_mode()
                )
                await self._async_toggle_on(target)
            else:
                target = self._hvac_mode
                await self._async_resolve_and_send(target)
            self._hvac_mode = target
            self.async_write_ha_state()
            return
        if self._matrix_mode:
            m = self._matrix
            if m is not None and m.on is not None:
                # A dedicated power-on code exists: send it and let the
                # unit resume its own last state.
                name = state_display_name("on")
                await self._manager.async_send_matrix_cell(
                    self._device.id, name, m.on,
                    power="on", origin=ORIGIN_ENTITY,
                )
                self._matrix_cell = name
                if self._hvac_mode == HVACMode.OFF:
                    self._hvac_mode = self._first_matrix_hvac_mode()
            else:
                # No bare on code (common in the census): waking the
                # unit IS selecting a state, so resolve in the first
                # mode.
                target = self._first_matrix_hvac_mode()
                await self._async_resolve_and_send(target)
                self._hvac_mode = target
            self.async_write_ha_state()
            return
        if not self._toggle_already_there(("turn_on", "power_toggle"), True):
            await self._send("turn_on", "power_toggle")
        if self._hvac_mode == HVACMode.OFF:
            self._hvac_mode = HVACMode.AUTO
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        self._preset_mode = None
        if self._matrix_mode:
            await self._async_matrix_off()
            return
        sent = False
        if not self._toggle_already_there(("turn_off", "power_toggle"), False):
            sent = await self._send("turn_off", "power_toggle")
        self._capture_active_mode()
        self._hvac_mode = HVACMode.OFF
        self.async_write_ha_state()
        if sent:
            await self._after_off()

    def _toggle_already_there(self, keys: tuple[str, ...], want_on: bool) -> bool:
        """Preset mode: would the power press for ``keys`` toggle the unit
        the wrong way (GH #229 point 1)? Matrix mode never asks."""
        return toggle_already_there(
            self._device, self._device.entity_config.command_mapping, keys,
            self._hvac_mode != HVACMode.OFF, want_on,
        )

    @callback
    def update_device(self, device: IRDevice) -> None:
        self._device = device
        # Presets can appear after entity creation (the assign path adds
        # "Temp N" commands to a live device); seed the dial then too.
        self._seed_target_temperature()
        if (
            device.climate_matrix
            and self._matrix is None
            and self.hass is not None
        ):
            # A device that just gained (or was created with) a matrix:
            # load it off-loop, then repaint. Loaded matrices are never
            # re-read here -- matrix files only change through manager
            # paths that recreate the device.
            self.hass.async_create_task(self._async_refresh_matrix())
        if self.hass is None:
            # Race: entity instantiated and tracked in the platform's local
            # dict but not yet registered with HA via async_add_entities.
            # The state from __init__ is correct; HA writes it once the
            # registration coroutine completes.
            return
        # Room sensors: a save can add, change, or clear either one, so
        # re-derive the subscription unconditionally rather than diffing
        # old vs. new ids -- the same unconditional teardown+resubscribe
        # shape PowerMonitor.rebuild_device uses for the identical reason.
        self._unsubscribe_sensors()
        self._subscribe_sensors()
        self.async_write_ha_state()

    async def _after_off(self, **kwargs: Any) -> None:
        """The after-off command, once this entity's own Off went out
        (``after_off.async_after_off``). A typed Remote's entity
        overrides it to send nothing (``RemoteStateMixin``)."""
        await async_after_off(self._manager, self._device, **kwargs)

    async def _send(self, *feature_keys: str) -> bool:
        mapping = self._device.entity_config.command_mapping
        for key in feature_keys:
            command_name = mapping.get(key)
            if command_name is None:
                continue
            command = self._device.get_command_by_name(command_name)
            if command is not None:
                await self._manager.async_send_command(
                    self._device.id, command.id, origin=ORIGIN_ENTITY
                )
                return True
        _LOGGER.warning(
            "No mapped IR command on %s for features %s",
            self._device.name,
            feature_keys,
        )
        return False
