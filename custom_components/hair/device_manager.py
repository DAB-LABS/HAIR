"""Device CRUD and entity lifecycle management."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .command_templates import ACTION_OPTIONS
from .const import (
    ASSIGN_SERVICE_TIMEOUT_S,
    DEFAULT_CARRIER_FREQUENCY,
    DOMAIN,
    EMITTER_STAGGER_GAP_S,
    MAX_DITTO_COUNT,
    MAX_SEND_COUNT,
    NO_EMITTER_FOR_MEDIUM,
    SEND_REPEAT_GAP,
    CommandCategory,
    CommandSource,
    DeviceType,
)
from .device_registry_compat import device_by_identifier
from .entity_factory import EntityFactory
from .models import IRCommand, IRDevice, is_group, is_rf
from .power_monitor import PowerMonitor, is_power_command
from .rf_send import SendRefusedError, is_radio_entity
from .storage import HAIRStore
from .vocabulary import localized_auto_map

if TYPE_CHECKING:
    from .trigger_manager import TriggerManager
    from .wig_format import ClimateMatrix

_LOGGER = logging.getLogger(__name__)


__all__ = ["DeviceManager", "SendRefusedError"]

# Maps a captured command name (lowercased) → a feature key on the entity.
# The key space is platform-specific; the entity reads
# ``entity_config.command_mapping[<feature key>]`` to find the command name.
# Temp N naming convention for AC target temperatures (v0.6.1, GH #45).
# Matches "Temp 24", "Temp: 24", "Temperature 24" (case-insensitive,
# 1-3 digits). The degree value is unit-agnostic; HA interprets it in
# the installation's unit system.
_TEMP_COMMAND_PATTERN = re.compile(
    r"temp(?:erature)?\s*:?\s*(\d{1,3})", re.IGNORECASE
)

AUTO_MAP_RULES: dict[str, str] = {
    "power": "power_toggle",
    "power on": "turn_on",
    "power off": "turn_off",
    "volume up": "volume_up",
    "volume down": "volume_down",
    "mute": "mute",
    "channel up": "channel_up",
    "channel down": "channel_down",
    "source/input": "select_source",
    "source": "select_source",
    "input": "select_source",
    "up": "navigate_up",
    "down": "navigate_down",
    "left": "navigate_left",
    "right": "navigate_right",
    "select/ok": "navigate_select",
    "back/return": "navigate_back",
    "mode: cool": "mode_cool",
    "mode: heat": "mode_heat",
    "mode: fan": "mode_fan_only",
    "mode: dry": "mode_dry",
    "mode: auto": "mode_auto",
    "fan: low": "fan_low",
    "fan: medium": "fan_medium",
    "fan: high": "fan_high",
    "fan: auto": "fan_auto",
    "speed up": "speed_up",
    "speed down": "speed_down",
    # The full name only. A bare "speed" is left unmapped: it names
    # too many different buttons to guess which one it is.
    "speed cycle": "speed_cycle",
    "speed 1": "speed_1",
    "speed 2": "speed_2",
    "speed 3": "speed_3",
    "speed 4": "speed_4",
    "speed 5": "speed_5",
    "speed 6": "speed_6",
    "speed 7": "speed_7",
    "speed 8": "speed_8",
    "speed 9": "speed_9",
    "speed 10": "speed_10",
    "oscillate": "oscillate",
    # Fan direction (GH #349): the action labels themselves, so every
    # locale's rendering of them maps too (vocabulary.py). A bare
    # "Forward" or "Reverse" is a media button here; on a fan it is
    # read by ``_FAN_NAMES`` below.
    "direction forward": "direction_forward",
    "direction reverse": "direction_reverse",
    "direction toggle": "direction_toggle",
    "speed 1 (reverse)": "speed_1_reverse",
    "speed 2 (reverse)": "speed_2_reverse",
    "speed 3 (reverse)": "speed_3_reverse",
    "speed 4 (reverse)": "speed_4_reverse",
    "speed 5 (reverse)": "speed_5_reverse",
    "speed 6 (reverse)": "speed_6_reverse",
    "speed 7 (reverse)": "speed_7_reverse",
    "speed 8 (reverse)": "speed_8_reverse",
    "speed 9 (reverse)": "speed_9_reverse",
    "speed 10 (reverse)": "speed_10_reverse",
    "swing toggle": "swing_toggle",
    "swing on": "swing_on",
    "swing off": "swing_off",
    "timer": "timer",
    # Light
    "on": "turn_on",
    "off": "turn_off",
    "brightness up": "brightness_up",
    "brightness down": "brightness_down",
    "color temp warmer": "color_temp_warmer",
    "color temp cooler": "color_temp_cooler",
    # Cover / screen
    "open": "open_cover",
    "close": "close_cover",
    # Media transport
    "guide": "guide",
    "menu": "menu",
    "play": "play",
    "pause": "pause",
    "rewind": "rewind",
    "fast forward": "fast_forward",
    # One button that both plays and pauses, and the track keys.
    "play/pause": "play_pause",
    "play pause": "play_pause",
    "next": "next",
    "previous": "previous",
    "prev": "previous",
    # Names other code sets give the same buttons. Each maps to a key
    # above; a name that could mean more than one button is left out
    # (Exit, Enter, Home, Setup, an "Input HDMI 1"-style input, Swing,
    # Rotate, Dimmer, Forward, Reverse, Skip, a bare Fan Speed).
    "power toggle": "power_toggle",
    "direction up": "navigate_up",
    "direction down": "navigate_down",
    "direction left": "navigate_left",
    "direction right": "navigate_right",
    "cursor up": "navigate_up",
    "cursor down": "navigate_down",
    "cursor left": "navigate_left",
    "cursor right": "navigate_right",
    "arrow up": "navigate_up",
    "arrow down": "navigate_down",
    "arrow left": "navigate_left",
    "arrow right": "navigate_right",
    "up arrow": "navigate_up",
    "down arrow": "navigate_down",
    "left arrow": "navigate_left",
    "right arrow": "navigate_right",
    "select": "navigate_select",
    "ok": "navigate_select",
    "cursor enter": "navigate_select",
    "back": "navigate_back",
    "return": "navigate_back",
    "menu main": "menu",
    "main menu": "menu",
    "epg": "guide",
    # The one input button that steps through the inputs, as "source"
    # and "input" are; a named input ("Input HDMI 1") is not this key.
    "input next": "select_source",
    "mute toggle": "mute",
    "vol up": "volume_up",
    "vol down": "volume_down",
    "volume +": "volume_up",
    "volume -": "volume_down",
    # A media player's Stop. On a screen ``auto_map_feature`` turns it
    # into the cover's own ``stop_cover`` (``_SCREEN_ACTIONS`` below).
    "stop": "stop",
    "fan speed up": "speed_up",
    "fan speed down": "speed_down",
    "oscillation": "oscillate",
    # Names from other code sets, read after spacing and punctuation are
    # folded (``_compact``): "Vol+" and "VOL_UP" are "vol up", and a
    # trailing + or - is up or down. Flipper's universal remotes write
    # "Vol_dn" and "Ch_next"; their "Ch_prev" is left out, because on a
    # TV remote "Ch Prev" is the last channel, not Channel Down.
    # Each name maps only on a type that offers its key (the type
    # filter in ``auto_map_feature``), so "Skip >>" is never a fan key.
    "vol dn": "volume_down",
    "ch up": "channel_up",
    "ch down": "channel_down",
    "ch next": "channel_up",
    "volume mute toggle": "mute",
    "power on/off": "power_toggle",
    "on/off": "power_toggle",
    "speed dn": "speed_down",
    "ff": "fast_forward",
    "ff>>": "fast_forward",
    "fast fwd": "fast_forward",
    "rew": "rewind",
    "rew<<": "rewind",
    "scan>>": "fast_forward",
    "scan<<": "rewind",
    "scan forward": "fast_forward",
    "scan back": "rewind",
    "skip>>": "next",
    "skip<<": "previous",
    "skip forward": "next",
    "skip back": "previous",
    "track>>": "next",
    "track<<": "previous",
    "track forward": "next",
    "track back": "previous",
    "track +": "next",
    "track -": "previous",
    "cursor step up": "navigate_up",
    "cursor step down": "navigate_down",
    "cursor step left": "navigate_left",
    "cursor step right": "navigate_right",
    "channel/program +": "channel_up",
    "channel/program -": "channel_down",
    "home": "home",
    "info": "info",
    "info/display": "info",
    "info/recall": "info",
    "sleep timer": "timer",
    "input scroll": "select_source",
    "input select/scroll": "select_source",
    "cursor enter/select": "navigate_select",
}

# Words a locale uses for an action that another language's remotes use
# for something else: Dutch "Start" is Home, but a disc player's Start
# is Play; French "Bas" is Down, but an audio remote's Bas is bass.
# Left out of the localized lookup, which reads every locale, except on
# a screen, where Down can only be the shade's Close (GH #313).
_LOCALIZED_LEFT_OUT: frozenset[str] = frozenset({"start", "bas"})

# Prefixes some code sets put before every name: LIRC's "KEY_POWER" and
# a device prefix such as "tv-vol+". Dropped before the lookup.
_NAME_PREFIXES: tuple[str, ...] = ("key_", "tv-")

_SPACES = re.compile(r"[\s_]+")
_ARROWS = re.compile(r"(>>+|<<+)")


def _spaced(name: str) -> str:
    """A name casefolded, its known prefix dropped, underscores read as
    spaces and runs of spaces as one, with nothing at either end."""
    folded = name.casefold().strip()
    for prefix in _NAME_PREFIXES:
        if folded.startswith(prefix) and len(folded) > len(prefix):
            folded = folded[len(prefix):]
            break
    return _SPACES.sub(" ", folded).strip()


def _compact(name: str) -> str:
    """``_spaced`` without spaces or word hyphens, and an arrow run as
    two: "Fast-Forward", "FastForward" and "fast forward" are one name,
    as are "FF>>>" and "ff >>". A hyphen at the end stays, as minus."""
    spaced = _spaced(name)
    body, minus = (spaced[:-1], "-") if spaced.endswith("-") else (spaced, "")
    body = _ARROWS.sub(lambda m: m.group(1)[:2], body.replace("-", " "))
    return body.replace(" ", "") + minus


def _compact_rules() -> dict[str, str]:
    table: dict[str, str] = {}
    for name, key in AUTO_MAP_RULES.items():
        table.setdefault(_compact(name), key)
    return table


_COMPACT_RULES: dict[str, str] = _compact_rules()


def _compact_feature(name: str) -> str | None:
    """The English rules after folding: the name itself, then a trailing
    + or - read as up or down ("Channel +", "Vol-")."""
    compact = _compact(name)
    feature = _COMPACT_RULES.get(compact)
    if feature is None and len(compact) > 1 and compact[-1] in "+-":
        word = "up" if compact[-1] == "+" else "down"
        feature = _COMPACT_RULES.get(compact[:-1] + word)
    return feature


def _key_held(device: IRDevice, key: str) -> bool:
    """A key mapped to a command the device still has."""
    name = device.entity_config.command_mapping.get(key)
    return bool(name) and device.get_command_by_name(name) is not None


def _command_mapped(device: IRDevice, name: str) -> bool:
    """The command already holds a key its type offers (any key, on a
    type with no action list)."""
    offered = _offered(device.device_type)
    folded = name.casefold()
    return any(
        value and value.casefold() == folded
        and (offered is None or key in offered)
        for key, value in device.entity_config.command_mapping.items()
    )


def _offered(device_type: str | None) -> frozenset[str] | None:
    """The keys a type offers, or None for a type with no list (Other,
    or none), which keeps every key as before."""
    try:
        options = ACTION_OPTIONS.get(DeviceType(device_type)) if device_type else None
    except ValueError:
        return None
    if not options:
        return None
    return frozenset(key for key, _ in options)


# The table above gives a name one key for every type, so a few names a
# screen's remote uses land on another type's action, which the cover
# does not read (GH #313). On a screen the key is translated to the
# cover's own after the lookup, so every locale's synonym and the Screen
# template's "Stop" follow at once. Up is open and Down is close, the
# shade and blind convention; an awning or a projector screen that runs
# the other way is one Map action away.
_SCREEN_ACTIONS: dict[str, str] = {
    "stop": "stop_cover",
    "navigate_up": "open_cover",
    "navigate_down": "close_cover",
}

# Names that mean Stop only on a screen. French "Arrêt" is Off in the
# shared table (a TV's power key); on a shade remote it is the stop key.
_SCREEN_NAMES: dict[str, str] = {
    "arrêt": "stop_cover",
    "arret": "stop_cover",
}


# Names that mean direction only on a fan (GH #349). The shared table
# leaves "Forward" and "Reverse" out, because on a media player they are
# transport buttons. A bare "Reverse" is the one button that reverses;
# the Mode switch on a Summer/Winter remote sends an absolute code.
_FAN_NAMES: dict[str, str] = {
    "reverse": "direction_toggle",
    "forward": "direction_forward",
    "forward mode": "direction_forward",
    "reverse mode": "direction_reverse",
    "summer mode": "direction_forward",
    "winter mode": "direction_reverse",
}

# A fan speed that names its direction: "Winter Fan Speed 3", "Summer
# Speed 2", "Speed 4 Reverse". Summer and forward are the plain speed;
# winter and reverse are its reverse twin. English only: the localized
# table reads whole labels, not patterns.
_FAN_DIRECTION_SPEED_PATTERN = re.compile(
    r"(?:(?P<before>summer|winter|forward|reverse)\s+)?(?:fan\s+)?speed\s*:?\s*"
    r"(?P<n>\d{1,2})(?:\s+\(?(?P<after>summer|winter|forward|reverse)\)?)?",
    re.IGNORECASE,
)
_REVERSE_WORDS = frozenset({"winter", "reverse"})


def _fan_feature(name: str) -> str | None:
    """A fan-only name's action key, or None (GH #349)."""
    folded = _spaced(name)
    own = _FAN_NAMES.get(folded)
    if own is not None:
        return own
    match = _FAN_DIRECTION_SPEED_PATTERN.fullmatch(folded)
    if match is None:
        return None
    words = [w for w in (match["before"], match["after"]) if w]
    number = int(match["n"])
    if len(words) != 1 or not 1 <= number <= 10:
        return None
    suffix = "_reverse" if words[0] in _REVERSE_WORDS else ""
    return f"speed_{number}{suffix}"


def auto_map_feature(name: str, device_type: str | None) -> str | None:
    """The action key a command or button NAME maps to, or None.

    The one lookup behind auto-map: the English rules, then the
    localized synonyms every shipped locale adds (vocabulary.py), then
    the English rules again with spacing and punctuation folded
    (``_compact_feature``), then, on an air conditioner, the "Temp 24"
    pattern. On a fan, the names and the "Winter Fan Speed 3" pattern
    that mean direction there first (``_fan_feature``, GH #349). On a
    screen, the few keys that belong to another type's action are
    translated to the cover's own (``_SCREEN_ACTIONS``,
    ``_SCREEN_NAMES``). Last, a key the type does not offer is dropped
    (``_offered``), so a TV never stores a fan's speed. Pure, so a
    Device's commands (``DeviceManager._auto_map_command``) and a typed
    Remote's buttons (``remote_state.fill_mapping``, round 2a) map the
    same name to the same key.
    """
    folded = name.casefold()
    if device_type == DeviceType.SCREEN:
        own = _SCREEN_NAMES.get(_spaced(name))
        if own is not None:
            return own
    if device_type == DeviceType.FAN:
        own = _fan_feature(name)
        if own is not None:
            return own
    feature = AUTO_MAP_RULES.get(folded)
    if feature is None:
        localized = localized_auto_map(AUTO_MAP_RULES)
        spaced = _spaced(name)
        if device_type == DeviceType.SCREEN or spaced not in _LOCALIZED_LEFT_OUT:
            feature = localized.get(folded) or localized.get(spaced)
    if feature is None:
        feature = _compact_feature(name)
    if feature is None and device_type == DeviceType.AC:
        match = _TEMP_COMMAND_PATTERN.fullmatch(_spaced(name))
        if match is not None:
            # A temperature is not in the action list: it is the
            # thermostat's own step, so the type filter lets it through.
            return f"temp_{int(match.group(1))}"
    if feature is not None and device_type == DeviceType.SCREEN:
        feature = _SCREEN_ACTIONS.get(feature, feature)
    offered = _offered(device_type)
    if feature is not None and offered is not None and feature not in offered:
        # A key this type never reads: a TV does not store "Speed 3".
        return None
    return feature


def heal_screen_stop(store: HAIRStore) -> bool:
    """Put a screen's Stop on the cover's own action (GH #313). True if
    anything changed, so the caller saves once.

    Before ``_SCREEN_ACTIONS``, a screen Device's "Stop" command was
    auto-mapped to ``stop``, which the cover does not read, so the cover
    had no Stop. Here a Screen Device's ``stop`` key becomes
    ``stop_cover``, or is dropped when ``stop_cover`` is already mapped
    (a user who fixed it by hand keeps that). A typed screen Remote never
    stored the wrong key (its fill keeps only keys the cover tracks), so
    it lost its Stop button outright: it gets ``stop_cover`` from a
    button whose name now maps there, when nothing holds that key and
    the button holds no other. Run at setup, after the localized table
    is primed; nothing to heal costs one walk and no save.
    """
    changed = False
    for device in store.get_all_devices():
        if device.device_type != DeviceType.SCREEN:
            continue
        mapping = device.entity_config.command_mapping
        if "stop" not in mapping:
            continue
        name = mapping.pop("stop")
        mapping.setdefault("stop_cover", name)
        changed = True
    for remote in store.get_all_trigger_remotes():
        if remote.device_type != DeviceType.SCREEN or remote.climate_matrix:
            continue
        mapping = remote.entity_config.command_mapping
        if "stop_cover" in mapping:
            continue
        held = set(mapping.values())
        for trigger in store.get_triggers_for_remote(remote.id):
            if trigger.id in held:
                continue
            if auto_map_feature(trigger.name or "", DeviceType.SCREEN) == "stop_cover":
                mapping["stop_cover"] = trigger.id
                changed = True
                break
    return changed


class DeviceManager:
    """Manage IR device lifecycle."""

    def __init__(
        self,
        hass: HomeAssistant,
        store: HAIRStore,
        entity_factory: EntityFactory,
        config_entry_id: str,
        power_monitor: PowerMonitor | None = None,
    ) -> None:
        self._hass = hass
        self._store = store
        self._entity_factory = entity_factory
        self._config_entry_id = config_entry_id
        # Optional: absent in tests that don't exercise power monitoring.
        # Rebuilt/torn down alongside entities so a sensor picked, changed,
        # or cleared in the settings dialog takes effect without a reload.
        self._power_monitor = power_monitor
        # Parsed climate matrices by device id (Cold Cuts). Loaded from
        # hair/matrices/ on first ask, held for the install's lifetime:
        # matrix files only change through adopt/duplicate/delete, all
        # of which run through this manager, so the cache never goes
        # stale behind our back. Misses are NOT cached, so a file that
        # appears later (restored backup) is picked up on the next ask.
        self._matrix_cache: dict[str, ClimateMatrix] = {}
        # Each matrix climate entity's current state, by device id, as a
        # callable the entity registers once it has restored. Read by
        # the matrix listener when a pinned send's code is one the file
        # stores under several settings, to name the send after the
        # setting the card is already on rather than the one the file
        # listed last. Never read for bytes.
        self._climate_states: dict[str, Callable[[], dict | None]] = {}
        # When each device's last send stops occupying the air
        # (monotonic seconds): the blasters ack before they finish
        # sending, and a grouped command counts its delay from the end.
        self._air_end: dict[str, float] = {}
        # Grouped commands running now, as (device id, command id): one
        # run per group at a time (grouped-signals.md).
        self._groups_running: set[tuple[str, str]] = set()

    # --- The climate entity's current state ------------------------------

    def register_climate_state(
        self, device_id: str, provider: Callable[[], dict | None]
    ) -> None:
        """Let the listener ask this device's climate entity where it is.

        Called by the entity after its restore, so the first answer is
        the restored state. A second registration for the same device
        replaces the first, which is what an entity re-added under a new
        entity id does.
        """
        self._climate_states[device_id] = provider

    def unregister_climate_state(
        self, device_id: str, provider: Callable[[], dict | None]
    ) -> None:
        """Forget a provider, but only if it is still the registered one.

        Compared with ``==``: a bound method is a fresh object every
        time it is read, so ``is`` would never match and nothing would
        ever be unregistered, while ``==`` still tells two entities'
        methods apart. A removed entity that was already replaced must
        not take its successor's registration with it.
        """
        if self._climate_states.get(device_id) == provider:
            self._climate_states.pop(device_id, None)

    def climate_state(self, device_id: str) -> dict | None:
        """The device's climate entity's current state, or None.

        ``{"mode", "fan", "swing", "temp", "off"}`` in the file's own
        vocabulary and unit, ``mode`` None while the entity is OFF.
        None when no entity has registered (a disabled entity, or the
        moment between a receiver's subscription and the climate
        platform adding the entity) or the entity is not in matrix mode.
        A provider that fails costs the send its name, never the send.
        """
        provider = self._climate_states.get(device_id)
        if provider is None:
            return None
        try:
            return provider()
        except Exception:
            _LOGGER.debug(
                "Climate state for device %s could not be read",
                device_id, exc_info=True,
            )
            return None

    async def async_create_device(self, device: IRDevice) -> IRDevice:
        """Create a new IR device, register in HA registry, create entities."""
        self._store.add_device(device)
        await self._store.async_save()
        self._register_ha_device(device)
        await self._entity_factory.async_create_entities(device)
        if self._power_monitor is not None:
            self._power_monitor.rebuild_device(device)
        return device

    async def async_update_device(self, device: IRDevice) -> IRDevice:
        self._store.update_device(device)
        # Signpost 4, Track 1. This is the single funnel every command
        # add, edit and delete persists through (see async_update_command
        # and the assign paths), so re-deriving pin maps here covers
        # every device-side content change with one hook instead of one
        # per call site. Only remotes actually pinned to this device are
        # touched, and it lands before the save so it costs no extra
        # write.
        from .pin_bindings import rederive_remotes_for_device

        rederive_remotes_for_device(self._store, device.id)
        await self._store.async_save()
        self._register_ha_device(device)
        await self._entity_factory.async_update_entities(device)
        if self._power_monitor is not None:
            self._power_monitor.rebuild_device(device)
        return device

    async def async_update_command(
        self,
        device_id: str,
        command_id: str,
        *,
        name: str | None = None,
        pronto: str | None = None,
        rf_code: str | None = None,
        rf_frequency_hz: int | None = None,
        send_count: int | None = None,
        repeat_count: int | None = None,
        send_spacing_ms: int | None = None,
        set_send_spacing: bool = False,
        send_spacing_block_us: Any = None,
        set_send_spacing_block: bool = False,
        trigger_manager: TriggerManager | None = None,
    ) -> dict[str, Any]:
        """Edit a device command's name and/or code in place.

        An infrared command's code is Pronto (``pronto``); a radio
        command's is a paste (``rf_code``, read by ``rf_paste``), with its
        frequency (``rf_frequency_hz``, alone or with the code). Each kind
        refuses the other's code with ``wrong_medium_code`` (RF send, T3).

        On a name change: guard against a duplicate name on the device,
        then cascade the action mappings (every ``command_mapping`` value
        equal to the old name moves to the new name) and report the count.
        On a Pronto change: re-evaluate the new code as a fresh capture
        (``code`` / ``raw_timings`` / ``byte_hash`` / ``decoded_*`` /
        ``frequency``) and rewire any bound trigger when the S/L
        fingerprint changes. Persists through :meth:`async_update_device`
        so the known-command reverse index rebuilds (a code edit changes
        its keys) and the entity ``update_device`` hooks fire.

        Returns ``{success, command, triggers, mappings_updated}`` on
        success, or ``{success: False, code, error}``.
        """
        from .ir_command import ProntoCommand
        from .pronto_validator import normalized_pronto, validate_pronto
        from .protocol_decode import rebuild_reproduces, try_decode_identity

        device = self._store.get_device(device_id)
        if device is None:
            return {"success": False, "code": "device_not_found",
                    "error": "Device not found"}
        command = device.get_command(command_id)
        if command is None:
            return {"success": False, "code": "command_not_found",
                    "error": "Command not found"}
        # Each kind of command takes its own kind of code (RF send, T3):
        # Pronto would turn a radio frame into an infrared code, and a
        # radio paste an infrared row into a radio one.
        if (pronto is not None and is_rf(command)) or (
            (rf_code is not None or rf_frequency_hz is not None) and not is_rf(command)
        ):
            return {"success": False, "code": "wrong_medium_code",
                    "error": "That code is for the other kind of command"}
        rf_result = None
        if rf_code is not None:
            from . import rf_paste

            rf_result = rf_paste.validate(rf_code, rf_frequency_hz)
            if not rf_result["ok"]:
                return {"success": False, "code": rf_result["code"],
                        "error": rf_result.get("error", "Not a radio code")}

        rewire: dict[str, list[str]] = {"rewired": [], "skipped": []}
        mappings_updated = 0

        # --- name change: collision guard + mapping cascade ---
        if name is not None:
            new_name = name.strip()
            if not new_name:
                return {"success": False, "code": "invalid_name",
                        "error": "Command name cannot be empty"}
            if new_name.casefold() != command.name.casefold():
                clash = device.get_command_by_name(new_name)
                if clash is not None and clash.id != command.id:
                    return {
                        "success": False, "code": "duplicate_name",
                        "error": "Another command on this device has that name",
                    }
                old_name = command.name
                command.name = new_name
                # Cascade every mapping whose value is the old command name.
                mapping = device.entity_config.command_mapping
                for key, val in mapping.items():
                    if val.casefold() == old_name.casefold():
                        mapping[key] = new_name
                        mappings_updated += 1
                # Climate presets: the star. A starred command's name IS
                # the preset name on the climate entity, so a rename has
                # to travel the same way the action mappings just did --
                # otherwise the star stays lit on a row whose preset
                # silently vanished from the more-info dialog.
                starred = device.entity_config.starred
                for index, entry in enumerate(starred):
                    if entry.casefold() == old_name.casefold():
                        starred[index] = new_name
                # The after-off command is picked by name, so it travels
                # with a rename too.
                picked = device.entity_config.after_off_command
                if picked and picked.casefold() == old_name.casefold():
                    device.entity_config.after_off_command = new_name

        # --- pronto change: recompute identity + rewire triggers ---
        if pronto is not None:
            result = validate_pronto(pronto)
            if not result.valid:
                return {
                    "success": False, "code": "invalid_pronto",
                    "error": (result.errors[0] if result.errors
                              else "Invalid Pronto code"),
                }
            new_code = result.normalized
            from .identity import canonical_fingerprint as _canon_fp

            old_fp = _canon_fp(
                command.protocol, command.code, command.raw_timings
            )
            # Captured BEFORE the mutations below: a sub-threshold edit
            # (Sony code A to code B) changes only the byte_hash -- and
            # rewire needs the old byte-level AND decoded values to repoint
            # precisely (v0.5.8 unified identity).
            old_byte_hash = command.byte_hash
            old_decoded_fingerprint = command.decoded_fingerprint
            # The editor sends the code with every save, a rename
            # included, so only a code that actually changed is judged
            # below; an untouched code keeps the raw flag the user chose.
            code_changed = normalized_pronto(command.code) != new_code
            # Canonical (wire) identity for the edited code; the stored
            # code text stays as the user typed it (identity.py).
            from .identity import canonical_byte_hash, canonical_fingerprint

            new_fp = canonical_fingerprint("PRONTO", new_code, [])
            new_byte_hash = canonical_byte_hash(new_code)
            try:
                raw = ProntoCommand(new_code).get_raw_timings()
            except Exception:  # bad code falls back to no decoded timings
                raw = None
            identity = try_decode_identity(raw)
            decoded_protocol = identity.protocol if identity else None
            decoded_address = identity.address if identity else None
            decoded_command = identity.command if identity else None
            decoded_fingerprint = identity.fingerprint if identity else None
            command.protocol = "PRONTO"
            command.code = new_code
            command.raw_timings = list(raw) if raw else None
            command.byte_hash = new_byte_hash
            command.frequency = (
                round(result.frequency_khz * 1000)
                if result.frequency_khz
                else DEFAULT_CARRIER_FREQUENCY
            )
            command.decoded_protocol = decoded_protocol
            command.decoded_address = decoded_address
            command.decoded_command = decoded_command
            command.decoded_fingerprint = decoded_fingerprint
            command.decoded_extras = (
                dict(identity.extras) if identity and identity.extras else None
            )
            # RE-DERIVED with the bytes it describes. This block runs
            # only inside the pronto-change branch, so a knob-only edit
            # leaves the verdict exactly as it was.
            command.decode_covers = (
                identity.covers_capture if identity else None
            )
            # A code the rebuild would not reproduce is saved to be sent
            # as written (GH #325): a 40kHz Pioneer code decodes as NEC
            # and would otherwise go out rebuilt at 38kHz. Only ever
            # set here, never cleared, so the toggle stays the user's.
            if code_changed and not rebuild_reproduces(
                identity, command.frequency
            ):
                command.tx_force_raw = True
            # Rewire on ANY identity component changing (v0.5.8): a
            # sub-threshold edit shifts only the byte_hash, never the S/L
            # fingerprint, and would otherwise orphan a scoped trigger.
            if (
                trigger_manager is not None
                and new_fp
                and (
                    new_fp != old_fp
                    or new_byte_hash != old_byte_hash
                    or decoded_fingerprint != old_decoded_fingerprint
                )
            ):
                rewire = await trigger_manager.rewire(
                    old_fp, new_fp, "PRONTO", new_code,
                    old_byte_hash=old_byte_hash,
                    new_byte_hash=new_byte_hash,
                    old_decoded_fingerprint=old_decoded_fingerprint,
                    new_decoded_fingerprint=decoded_fingerprint,
                )

        # --- radio code or frequency (RF send, T3) ---
        if rf_result is not None:
            from . import rf_paste
            from .const import RF_PROTOCOL
            from .identity import canonical_fingerprint as _rf_fp

            old_fp = _rf_fp(command.protocol, command.code, command.raw_timings)
            old_byte_hash = command.byte_hash
            rf_paste.apply_code(command, rf_result)
            if send_count is not None:
                # Before the rewire, so a trigger repointed to this code
                # takes the count this same edit sets (review 6).
                command.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))
            new_fp = rf_result["fingerprint"]
            if trigger_manager is not None and new_fp and (
                new_fp != old_fp or command.byte_hash != old_byte_hash
            ):
                rewire = await trigger_manager.rewire(
                    old_fp, new_fp, RF_PROTOCOL, None,
                    old_byte_hash=old_byte_hash,
                    new_byte_hash=command.byte_hash,
                    source_row=command,
                )
        elif rf_frequency_hz is not None:
            from . import rf_paste

            rf_paste.set_frequency(command, rf_frequency_hz)

        # --- whole-frame send count ---
        if send_count is not None:
            command.send_count = max(1, min(int(send_count), MAX_SEND_COUNT))

        # --- NEC ditto count ---
        if repeat_count is not None:
            command.repeat_count = max(0, min(int(repeat_count), MAX_DITTO_COUNT))

        # --- Send spacing (GH #151) ---
        # ``set_send_spacing`` separates a payload that omitted the field
        # from one that sent null, because None is a legitimate stored
        # value here: it is what puts the row back on the old path. The
        # websocket door has already validated the number against the
        # bounds, the air-time cap and the device's emitters.
        # The length the spacing was worked out against comes with it
        # (``send_plan.store_spacing_block`` says how each case is read).
        # The editor sends it for the code, dittos and Bypass on screen,
        # so the order it saves the pin in does not matter.
        from .send_plan import clear_block_for_single_send, store_spacing_block

        if set_send_spacing:
            previous_spacing = command.send_spacing_ms
            command.send_spacing_ms = send_spacing_ms
            store_spacing_block(
                command, previous_spacing,
                block_us=send_spacing_block_us,
                block_given=set_send_spacing_block,
            )
        else:
            clear_block_for_single_send(command)

        await self.async_update_device(device)
        return {
            "success": True,
            "command": command.to_dict(),
            "triggers": rewire,
            "mappings_updated": mappings_updated,
        }

    async def async_reorder_devices(self, ordered_ids: list[str]) -> None:
        """Reorder the device list and persist. Raises ValueError on a
        stale/mismatched id list (see ``HAIRStore.reorder_devices``)."""
        self._store.reorder_devices(ordered_ids)
        await self._store.async_save()

    async def async_remove_device(self, device_id: str) -> bool:
        device = self._store.get_device(device_id)
        if device is None:
            return False
        await self._entity_factory.async_remove_entities(device_id)

        registry = dr.async_get(self._hass)
        ha_device = device_by_identifier(
            registry, (DOMAIN, device.id), self._config_entry_id
        )
        if ha_device is not None:
            registry.async_remove_device(ha_device.id)

        self._store.remove_device(device_id)
        # Both halves of the delete commit together: the store's single
        # save below covers the device removal and the unpin.
        self._unpin_deleted_device(device_id)
        await self._store.async_save()
        if self._power_monitor is not None:
            self._power_monitor.remove_device(device_id)
        self._forget_matrix_caches(device_id)

        # Matrix file cleanup (Cold Cuts): best-effort, AFTER the store
        # commit -- a full disk or bad permission must never resurrect
        # a device the user already deleted, and an orphaned matrix
        # file is inert (nothing reads it without the device id).
        self._matrix_cache.pop(device_id, None)
        if device.climate_matrix:
            try:
                from .matrix_store import delete_matrix

                await self._hass.async_add_executor_job(
                    delete_matrix, self._hass.config.config_dir, device_id
                )
            except Exception:
                _LOGGER.warning(
                    "Could not delete matrix file for device %s",
                    device_id, exc_info=True,
                )
        return True

    def _unpin_deleted_device(self, device_id: str) -> int:
        """Strip a deleted device's id out of every Remote that pinned it.

        The mirror of the starred prune a command delete already does.
        A pin that outlives its device is not inert: ``pin_bindings``
        skips an id it cannot resolve, so the remote drives nothing,
        while every surface that reads "pinned" off a non-empty
        ``pinned_device_ids`` (the Devices card, the settings dialog,
        the Mirror's "Pinned to") keeps saying it is pinned. A remote
        whose only pin was the deleted device is then pinned to nothing
        and says otherwise.

        Bindings are cleaned in the same pass, including a key with no
        matching pin, so the derived map can never outlive the pin that
        justified it. Returns how many remotes were touched.
        """
        touched = 0
        for remote in self._store.get_all_trigger_remotes():
            if (
                device_id not in remote.pinned_device_ids
                and device_id not in remote.bindings
            ):
                continue
            remote.pinned_device_ids = [
                d for d in remote.pinned_device_ids if d != device_id
            ]
            remote.drop_pin_mode(device_id)
            remote.bindings.pop(device_id, None)
            remote.updated_at = datetime.now(UTC).isoformat()
            self._store.update_trigger_remote(remote)
            touched += 1
            _LOGGER.info(
                "Unpinned Remote '%s' from deleted Device %s",
                remote.name, device_id,
            )
        return touched

    def _forget_matrix_caches(self, device_id: str) -> None:
        """Drop the matrix listener's per-device state for a gone device.

        A pinned matrix Device is indexed through the LISTENER's cache,
        not this manager's, because ``_cell_by_identity`` asks its
        lattice "which of your cells is this frame?" (Track 4). Deleting
        the device left that index, its parsed matrix and its
        already-reported unmapped pairings in memory for the rest of the
        run. Inert once the pins above are gone, and still worth not
        holding. Best effort: hygiene must never fail a delete the store
        has already committed.
        """
        self._climate_states.pop(device_id, None)
        data = self._hass.data.get(DOMAIN, {}).get(self._config_entry_id)
        listener = data.get("matrix_listener") if data else None
        if listener is None:
            return
        try:
            listener.forget_matrix(device_id)
        except Exception:
            _LOGGER.debug(
                "Could not drop the matrix listener's caches for device %s",
                device_id, exc_info=True,
            )

    async def async_get_matrix(self, device_id: str) -> ClimateMatrix | None:
        """The device's climate matrix, cache-first (Cold Cuts).

        The climate entity calls this from ``async_added_to_hass`` and
        again on updates until a matrix lands; file I/O runs on the
        executor. None = no file or an unreadable one (matrix_store
        logs the reason), and the entity refuses sends rather than
        guessing.
        """
        cached = self._matrix_cache.get(device_id)
        if cached is not None:
            return cached
        from .matrix_store import load_matrix

        matrix = await self._hass.async_add_executor_job(
            load_matrix, self._hass.config.config_dir, device_id
        )
        if matrix is not None:
            self._matrix_cache[device_id] = matrix
        return matrix

    async def async_add_command(
        self, device_id: str, command: IRCommand, *, placement: str = "append"
    ) -> IRCommand:
        device = self._store.get_device(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        device.add_command(command, placement=placement)
        self._auto_map_command(device, command)
        self._store.update_device(device)
        await self._store.async_save()
        await self._entity_factory.async_update_entities(device)
        return command

    async def async_set_group_steps(
        self, device_id: str, command_id: str, steps: list[Any]
    ) -> IRCommand:
        """Replace a grouped command's steps, checked (``grouped``)."""
        from .grouped import check_steps

        device = self._store.get_device(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        command = device.get_command(command_id)
        if command is None or not is_group(command):
            raise KeyError(f"Unknown grouped command {command_id}")
        check_steps(self, steps)
        for step in steps:
            target = self._store.get_device(step.device_id)
            row = target.get_command(step.command_id) if target else None
            if target is not None and row is not None:
                step.device_name = target.name
                step.command_name = row.name
        command.steps = steps
        self._store.update_device(device)
        await self._store.async_save()
        return command

    async def async_apply_auto_map(
        self, device_id: str, command_id: str
    ) -> IRDevice | None:
        """Apply the action auto-map to an already-stored command and refresh.

        The assign path (``signal_monitor.assign_*``) creates the command via
        the model's ``add_command``, which -- unlike the learn path's
        ``async_add_command`` -- does not run ``_auto_map_command``. Call this
        after an assign so a command whose name matches a standard action
        (Power, Fan: Auto, Mode: Cool, ...) gets mapped, the AC fan/hvac modes
        get registered, and the entities refresh to expose them. A no-op for a
        custom name with no standard action. Returns the updated device.
        """
        device = self._store.get_device(device_id)
        if device is None:
            return None
        command = device.get_command(command_id)
        if command is None:
            return device
        self._auto_map_command(device, command)
        return await self.async_update_device(device)

    async def async_remove_command(
        self, device_id: str, command_id: str
    ) -> bool:
        device = self._store.get_device(device_id)
        if device is None:
            return False

        command = device.get_command(command_id)
        removed = device.remove_command(command_id)
        if not removed:
            return False

        if command is not None:
            self._unmap_command(device, command)

        self._store.update_device(device)
        await self._store.async_save()
        await self._entity_factory.async_update_entities(device)
        return True

    async def async_replace_command(
        self,
        device_id: str,
        command_id: str,
        new_command: IRCommand,
    ) -> bool:
        device = self._store.get_device(device_id)
        if device is None:
            return False
        if not device.replace_command(command_id, new_command):
            return False
        self._auto_map_command(device, new_command)
        self._store.update_device(device)
        await self._store.async_save()
        await self._entity_factory.async_update_entities(device)
        return True

    def _signal_monitor(self) -> Any | None:
        """Resolve the SignalMonitor for Mirror send auditing (v0.6.6).

        Looked up lazily through hass.data to avoid a construction-order
        dependency; None (and silently no audit) when unavailable, e.g.
        in tests that build a bare DeviceManager.
        """
        domain_data = self._hass.data.get(DOMAIN)
        if not isinstance(domain_data, dict):
            return None
        entry = domain_data.get(self._config_entry_id)
        if not isinstance(entry, dict):
            return None
        return entry.get("signal_monitor")

    # --- The cell porthole (v0.9.5) --------------------------------
    #
    # A matrix device grows coordinate-named command rows for the cells
    # the comb doubted. Those rows are VIEWS of lattice cells, so an
    # edit or a delete through one has to reach the matrix store rather
    # than the command record -- otherwise the row and the lattice drift
    # apart and the climate entity keeps transmitting the code the
    # person just replaced.
    #
    # Both writers go through here so the cache invalidation cannot be
    # forgotten at a call site: async_get_matrix caches, and a stale
    # cache is exactly the bug that looks fixed on the bench and comes
    # back at the next restart.

    async def async_write_matrix(
        self, device_id: str, matrix: ClimateMatrix
    ) -> None:
        """Persist a device's lattice and refresh what everything reads."""
        from .matrix_store import write_matrix

        await self._hass.async_add_executor_job(
            write_matrix, self._hass.config.config_dir, device_id, matrix
        )
        self._matrix_cache[device_id] = matrix

    @staticmethod
    def _cell_matches(cell: Any, coords: dict[str, Any]) -> bool:
        """Does this cell sit at those coordinates?

        Compared field by field rather than by cell_key, because a key
        is a formatted string and a temperature that round-tripped
        through JSON as 23 rather than 23.0 would stop matching its own
        row. The numeric compare does not care.
        """
        if cell.mode != coords.get("mode"):
            return False
        if (cell.fan or None) != (coords.get("fan") or None):
            return False
        if (cell.swing or None) != (coords.get("swing") or None):
            return False
        a, b = cell.temp, coords.get("temp")
        if a is None or b is None:
            return a is None and b is None
        return abs(float(a) - float(b)) < 1e-6

    async def async_replace_cell(
        self, device_id: str, coords: dict[str, Any], pronto: str
    ) -> bool:
        """Write new bytes into one lattice cell. False if it is gone."""
        matrix = await self.async_get_matrix(device_id)
        if matrix is None:
            return False
        for cell in matrix.cells:
            if self._cell_matches(cell, coords):
                cell.pronto = pronto
                await self.async_write_matrix(device_id, matrix)
                return True
        return False

    async def async_delete_cell(
        self, device_id: str, coords: dict[str, Any]
    ) -> bool:
        """Remove one cell from the lattice. False if it is already gone.

        Sparse lattices are legal, so this leaves a working matrix: the
        climate entity simply stops offering that state.
        """
        matrix = await self.async_get_matrix(device_id)
        if matrix is None:
            return False
        keep = [c for c in matrix.cells if not self._cell_matches(c, coords)]
        if len(keep) == len(matrix.cells):
            return False
        matrix.cells = keep
        await self.async_write_matrix(device_id, matrix)
        return True

    @staticmethod
    def _sent_for_command(device: IRDevice, command: IRCommand, origin: str):
        """Describe a stored-command send structurally (0.10.1 item 7).

        Coordinates come off the command record, never off its name: a
        STATE row's name is display grammar that converts units live and
        froze at mint time, so reading state back out of it would be a
        guess dressed as a fact.
        """
        from .send_signal import DeviceSent

        state = command.sent_state or {}
        power = state.get("power")
        cell = None if power else (dict(state) or None)
        starred = command.name.casefold() in {
            name.casefold() for name in device.entity_config.starred
        }
        return DeviceSent(
            device_id=device.id,
            command_id=command.id,
            command_name=command.name,
            matrix_cell=cell,
            power=power,
            starred=starred,
            origin=origin,
        )

    async def async_test_send(
        self,
        device_id: str,
        pronto: str,
        *,
        send_count: int = 1,
        label: str = "Test",
        heard_future: Any | None = None,
    ) -> set[str]:
        """Transmit candidate bytes once, saving nothing.

        The fix flow has to let somebody point a candidate at the real
        unit BEFORE it is written anywhere -- that press is the whole
        gate on the write. So this takes raw Pronto rather than a stored
        command id, and there is deliberately no path from here to the
        store: it rides the same all-emitters resilience machinery every
        other send uses (``_async_broadcast``) and then forgets.

        Raw ALWAYS, never the canonical re-encode. A candidate is being
        judged on what it will actually transmit once written, and
        re-encoding it from a decoded identity would test bytes the
        device is not about to store.

        ``heard_future`` is the echo hook behind the TEST button's
        SENT . HEARD reading, carried exactly as ``async_send_command``
        carries it. The fix flow reuses that button, so without this the
        button could never show HEARD there -- not because nothing was
        heard, but because nobody was listening for it. Forwarded
        untouched to ``_async_broadcast``, which arms the Mirror audit
        before transmitting; None keeps the old behaviour for callers
        that do not care.
        """
        device = self._store.get_device(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        if not device.emitter_entity_ids:
            raise RuntimeError(f"Device {device_id} has no emitters configured")

        from .ir_command import build_command

        ir_cmd = build_command(protocol="PRONTO", code=pronto)
        return await self._async_broadcast(
            device, ir_cmd, label, send_count=max(1, min(int(send_count), 10)),
            # No stored row exists yet: this is a candidate being judged
            # before anything is written, so there is no saved spacing to
            # honour and the test press rides the old path (GH #151).
            send_spacing_ms=None,
            heard_future=heard_future,
        )

    async def async_send_command(
        self,
        device_id: str,
        command_id: str,
        heard_future: Any | None = None,
        pinned: bool = False,
        origin: str | None = None,
        group_label: str | None = None,
        rf_skipped: list[dict[str, str]] | None = None,
    ) -> Any:
        """Send a stored IR command via all configured emitters (broadcast).

        A grouped command runs its steps instead (``grouped.py``), each
        one back through this method, and the run's ``GroupResult`` is
        returned; every other command returns None. ``group_label`` is
        the group a step belongs to, for the Mirror's label.
        ``rf_skipped``, when given, gathers each radio transmitter that was
        up but could not take the code's band while another sent it, for
        the panel's Test line.

        Uses ``homeassistant.components.infrared.async_send_command``
        (HA 2026.4+) which accepts an ``infrared_protocols.Command``
        instance wrapping the raw timings or Pronto hex.

        The command is sent to every emitter in the device's
        ``emitter_entity_ids`` list for maximum coverage.
        """
        device = self._store.get_device(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        command = device.get_command(command_id)
        if command is None:
            raise KeyError(f"Unknown command {command_id} on device {device_id}")

        # A GROUPED COMMAND sends nothing of its own: its steps go out
        # through their own devices, so it needs no emitter here.
        if is_group(command):
            from .grouped import async_run_group
            from .send_signal import ORIGIN_MANAGER

            return await async_run_group(
                self, device, command,
                pinned=pinned, origin=origin or ORIGIN_MANAGER,
            )

        if not device.emitter_entity_ids:
            raise RuntimeError(f"Device {device_id} has no emitters configured")

        # EACH COMMAND GOES TO ITS OWN KIND OF EMITTER (RF send, T1). This
        # is the one door every send of a device command passes (the
        # panel's Test, an HA button, every entity action, a pinned
        # retransmit), so a radio frame can never reach an infrared
        # emitter and the reverse: a radio row goes only to the device's
        # radio transmitters, an infrared row only to the rest.
        if is_rf(command):
            from .send_signal import ORIGIN_MANAGER

            await self._async_broadcast_rf(
                device,
                command,
                command.name,
                heard_future=heard_future,
                pinned=pinned,
                sent=self._sent_for_command(
                    device, command, origin or ORIGIN_MANAGER
                ),
                group_label=group_label,
                rf_skipped=rf_skipped,
            )
            return None

        from .ir_command import (
            build_command,
            build_decoded_command,
            carrier_or_default,
        )
        from .protocol_decode import carrier_allows_rebuild

        # Prefer canonical encode-from-decoded when the command carries a
        # decoded protocol identity and the user has not pinned it to the
        # captured timings. This transmits clean library-encoded timings
        # rather than replaying captured (receiver-distorted) ones, which
        # fixes replay failures against non-TSOP destinations (GH #14).
        # Falls back to Pronto/raw replay when undecodable, opted out, or
        # the library is unavailable.
        #
        # NEVER FOR A MATRIX STATE (GH #134). An AC state blob is a long
        # opaque payload, and a decoder looking for a short addressed
        # frame can find one inside it by coincidence: the reported case
        # was a false KASEIKYO48 match that re-encoded a whole climate
        # state into a meaningless 99-timing frame. Re-encoding is only
        # ever safe where the decode describes the WHOLE signal, and on
        # a state row it does not.
        #
        # Both clauses carry weight and neither is redundant. A saved
        # STATE row has historically set source alone and never
        # matrix_cell, so the source clause is load-bearing on its own.
        # (The other half of this used to read that a device clone
        # drops matrix_cell. It does not any more: since GH #134 the
        # clone roster carries matrix_cell, and drops it only when the
        # caller's lattice copy failed, so a cloned porthole is now
        # guarded by both clauses rather than by source alone.)
        #
        # AND NOW THE GENERAL CASE (GH #134). The matrix guard below
        # catches the shape the bug was reported on; the verdict catches
        # the bug. A decode that does not explain its own capture is a
        # decode of something else that happened to be inside it, and
        # re-encoding from it emits a frame the device never sent --
        # whatever kind of row it is sitting on. Doors without matrix
        # provenance (Sniffer assign, save-captured, wig adopt) were the
        # ones still open, and this is what closes them.
        #
        # ONLY FALSE BLOCKS. Absent means not yet judged and is trusted,
        # because a decoder whose accounting this repo cannot verify
        # must not silently stop transmitting canonically.
        #
        # The decoded identity fields stay exactly as they are. They
        # serve press matching, pin bindings and Mirror echo, none of
        # which transmit anything; this guards the send path only.
        ir_cmd = None
        is_matrix_state = (
            command.matrix_cell is not None
            or command.source == CommandSource.MATRIX
        )
        from .dyson_counter import counter_for_send, is_dyson

        # The Dyson rolling counter is the DEVICE's, not the row's
        # (GH #33): every Dyson command on this device reads the same
        # one, in the handset's three-value order. Worked out here and
        # recorded only once the send lands, below.
        dyson_counter: int | None = None
        send_extras = command.decoded_extras
        if (
            command.decoded_fingerprint
            and not command.tx_force_raw
            and not is_matrix_state
            and command.decode_covers is not False
            and carrier_allows_rebuild(
                command.decoded_protocol, command.frequency
            )
        ):
            if (
                is_dyson(command.decoded_protocol)
                and command.decoded_address is not None
            ):
                dyson_counter = counter_for_send(
                    device, command.decoded_address, command.decoded_extras
                )
                send_extras = {
                    **(command.decoded_extras or {}),
                    "counter": dyson_counter,
                }
            ir_cmd = build_decoded_command(
                command.decoded_protocol,
                command.decoded_address,
                command.decoded_command,
                repeat_count=command.repeat_count or 0,
                decoded_extras=send_extras,
            )
        decoded_tx = ir_cmd is not None
        if ir_cmd is None:
            ir_cmd = build_command(
                protocol=command.protocol,
                code=command.code,
                raw_timings=command.raw_timings,
                frequency=carrier_or_default(command.frequency),
                repeat_count=command.repeat_count or 0,
            )
            # A code sent as captured carries its repeats in its bytes,
            # and the count adds none. Said on the command, which is
            # what the Mirror records the send's dittos from, so it
            # never shows dittos that did not go out (review of #358).
            ir_cmd.repeat_count = 0

        from .send_plan import effective_spacing_ms
        from .send_signal import ORIGIN_MANAGER

        # Broadcast through the shared emitter path; raises when every
        # emitter fails, so the code below only runs on a landed send.
        await self._async_broadcast(
            device,
            ir_cmd,
            command.name,
            command_name=command.name,
            send_count=max(1, command.send_count or 1),
            # The field alone picks the path (GH #151). None here is a
            # row saved before this feature landed, and it transmits
            # exactly as it always did. A value is read for the block
            # being sent now, not the one it was set against.
            send_spacing_ms=effective_spacing_ms(
                command.send_spacing_ms,
                ir_cmd,
                command.send_count,
                command.send_spacing_block_us,
            ),
            decoded_fingerprint=(
                command.decoded_fingerprint
                if not command.tx_force_raw else None
            ),
            heard_future=heard_future,
            pinned=pinned,
            sent=self._sent_for_command(
                device, command, origin or ORIGIN_MANAGER
            ),
            group_label=group_label,
        )

        # Per-press protocol state (v0.6.0 toggles, v0.7.1 counters):
        # one send-command call is one logical press, so advance once
        # when AT LEAST ONE send landed (GH #65: "loop finished without
        # raising" desynced state when a late emitter failed after the
        # device already got the frame from an earlier one) --
        # send_count > 1 deliberately re-sends the same state. The
        # decoded fingerprint excludes both fields, so the reverse
        # index is unaffected and a bare save is safe.
        # - RC-5-family toggle: flips 0/1 per press.
        # - Dyson rolling counter: one per device and address, in the
        #   handset's order 0, 2, 1 (GH #33; ``dyson_counter``). The fan
        #   rejects a frame reusing the last counter it accepted, from
        #   any button, so the device records what it just sent and
        #   every Dyson command on it sends the next one.
        if decoded_tx and (command.decoded_extras or dyson_counter is not None):
            advanced = False
            if command.decoded_extras and "toggle" in command.decoded_extras:
                command.decoded_extras["toggle"] = (
                    int(command.decoded_extras["toggle"]) ^ 1
                )
                advanced = True
            if dyson_counter is not None:
                from .dyson_counter import record_sent

                record_sent(
                    device, command.decoded_address, dyson_counter,
                    command.decoded_extras,
                )
                advanced = True
            if advanced:
                self._store.update_device(device)
                await self._store.async_save()

    def _note_air_end(self, device_id: str, air_s: float) -> None:
        """Record when this device's send stops occupying the air."""
        self._air_end[device_id] = time.monotonic() + max(0.0, air_s)

    def air_left_s(self, device_id: str) -> float:
        """Seconds until this device's last send is off the air, or 0."""
        end = self._air_end.get(device_id)
        return max(0.0, end - time.monotonic()) if end is not None else 0.0

    def async_follow_heard(self, sent: Any) -> None:
        """Move a pinned device's entity for a press it was not sent.

        TOGGLE POWER, PIECE 2 (GH #183). A pin that follows a toggle
        lands here instead of on the send path: the device heard its own
        handset, so nothing goes out, and the entity flips its power as
        the send would have made it. Same signal as a landed send, with
        ``heard=True`` so nothing reads it as bytes on the air.
        """
        from .send_signal import SIGNAL_DEVICE_SENT

        async_dispatcher_send(
            self._hass, SIGNAL_DEVICE_SENT, replace(sent, heard=True)
        )

    async def async_follow_command(
        self, device_id: str, command_id: str
    ) -> None:
        """``async_follow_heard`` for a flat device's command: the
        description ``async_send_command`` would have dispatched."""
        device = self._store.get_device(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        command = device.get_command(command_id)
        if command is None:
            raise KeyError(f"Unknown command {command_id} on device {device_id}")
        from .send_signal import ORIGIN_MANAGER

        self.async_follow_heard(
            self._sent_for_command(device, command, ORIGIN_MANAGER)
        )

    async def _async_broadcast(
        self,
        device: IRDevice,
        ir_cmd: Any,
        send_name: str,
        *,
        send_count: int = 1,
        send_spacing_ms: int | None = None,
        decoded_fingerprint: str | None = None,
        heard_future: Any | None = None,
        pinned: bool = False,
        sent: Any | None = None,
        command_name: str | None = None,
        group_label: str | None = None,
        power_retry: bool = False,
    ) -> set[str]:
        """The shared all-emitters transmit path (GH #65 semantics).

        Extracted from ``async_send_command`` for Cold Cuts so matrix
        cell sends ride the EXACT same resilience machinery instead of
        a third path: pre-skip known-down emitters, per-emitter guard
        with the assign timeout, a failing emitter dropped from later
        frames, Mirror audit armed BEFORE transmitting, degrade
        notifications raised and self-dismissed identically. Succeeds
        (returns the landed set) when at least one (emitter, frame)
        landed; raises RuntimeError with the honest "all unavailable"
        message otherwise. ``send_name`` is the command-name channel
        for the Mirror label and the log lines ("<device> / <name>").

        ``sent`` (0.10.1 item 7) is what to tell the entities about this
        send. Dispatched only once at least one emitter has ACCEPTED it:
        a send that failed everywhere changed nothing on the unit, so
        moving the climate card for it would be a lie. None means say
        nothing, which is what a fitting send and every caller that does
        not care pass.
        """
        # Lazy import: infrared component only available at runtime on
        # HA 2026.4+.
        from homeassistant.components.infrared import (
            async_send_command as ir_send,
        )

        from .ir_command import TERMINATOR_SPACE_US, block_duration_us
        from .send_plan import (
            emitter_platform,
            is_unmodulated,
            plan_send,
            refuse_unmodulated,
            silence_us,
        )
        from .tx_gate import gated_send

        power_monitor = self._power_monitor
        if power_monitor is not None and sent is not None and not power_retry:
            async def resend() -> None:
                # Repeat the resolved payload as a single logical press.
                await self._async_broadcast(
                    device, ir_cmd, send_name, send_count=1,
                    send_spacing_ms=send_spacing_ms,
                    decoded_fingerprint=decoded_fingerprint,
                    sent=replace(sent), command_name=command_name,
                    power_retry=True,
                )

            if power_monitor.prepare_power_retry(
                device, sent, resend, pinned=pinned
            ):
                send_count = 1

        def drop_power_retry() -> None:
            # A send that reached no emitter leaves no retry waiting.
            if power_monitor is not None and sent is not None and not power_retry:
                power_monitor.cancel_power_retry(device.id, sent)

        # Emitter resilience (GH #65, rvgfox): multi-emitter is the
        # redundancy feature, so one napping blaster must never block
        # the others or paint a red toast on a command that actually
        # fired. Pre-skip emitters HA already knows are down; the
        # per-send guard below is the real backstop, because a wifi
        # proxy can fail at SEND time while its state still reads fine
        # (the Athom in the report did exactly that).
        skipped: dict[str, str] = {}
        attempt_ids: list[str] = []
        carrierless = is_unmodulated(ir_cmd)
        # An infrared code goes to the device's infrared emitters only
        # (RF send, T1): a device may hold radio transmitters too, and
        # those never see an infrared frame. Every device stored before
        # radio could be sent has only infrared emitters, so this is the
        # list it always had.
        infrared_ids = [
            e for e in device.emitter_entity_ids if not is_radio_entity(e)
        ]
        if not infrared_ids:
            drop_power_retry()
            # N19: a stored command names itself; a Test or a climate
            # cell is not a code with a name, and keeps the short form.
            raise SendRefusedError(
                NO_EMITTER_FOR_MEDIUM,
                f"{command_name} is an infrared code and {device.name} has no "
                "infrared emitter. Add one in the device's settings."
                if command_name
                else f"{device.name} has no infrared emitter",
            )
        for emitter_id in infrared_ids:
            state = self._hass.states.get(emitter_id)
            # "unavailable" is down. "unknown" is merely NEVER USED: an
            # infrared emitter's state is the timestamp of its last
            # send, None until the first one -- so skipping "unknown"
            # made a fresh install unable to send its first command
            # ever (GH #83, Lilian877 + Warpshock: every emitter
            # pre-skipped, "All emitters unavailable" on a clean
            # setup). The per-send guard below catches an emitter that
            # is actually dead but not yet marked, exactly as the
            # comment above has always said.
            if state is not None and state.state == "unavailable":
                skipped[emitter_id] = state.state
                continue
            # A NON-MODULATED CODE IS REFUSED, NOT DOWNGRADED (item 6).
            # A Pronto ``0100`` code carries no carrier on purpose, and
            # an emitter that cannot transmit one would either modulate
            # it at its own rate or drop the carrier word on the floor.
            # Either way the device hears something it was not sent, so
            # the emitter is skipped here with a reason the person can
            # read, exactly as an unavailable one is.
            refusal = refuse_unmodulated(
                ir_cmd, emitter_platform(self._hass, emitter_id)
            )
            if refusal is not None:
                skipped[emitter_id] = refusal
                continue
            attempt_ids.append(emitter_id)
        if not attempt_ids:
            drop_power_retry()
            self._notify_emitter_degraded(device, skipped)
            if carrierless:
                raise RuntimeError(
                    f"No emitter on {device.name} can send a non-modulated "
                    "code, and HAIR will not send one with a carrier it "
                    "was not given"
                )
            raise RuntimeError(
                f"All emitters for {device.name} are unavailable"
            )

        # How long this send will occupy the air, and (on the new path)
        # the shape it will occupy it with. Both are computed BEFORE
        # record_send because the Mirror's echo ticket is armed there:
        # an expectation that does not know how long the burst lasts
        # closes its window in the middle of one (GH #151).
        block_us = block_duration_us(ir_cmd.get_raw_timings())
        plans: dict[str, Any] = {}
        burst: tuple[int, int] | None = None
        if send_spacing_ms is None:
            # Old path: every frame is its own terminated call, the
            # loop paces them, and the gate staggers emitter changes.
            air_s = (
                send_count * (block_us + TERMINATOR_SPACE_US) / 1_000_000
                + (send_count - 1) * SEND_REPEAT_GAP
            )
            if len(attempt_ids) > 1:
                air_s += (
                    send_count * len(attempt_ids) - 1
                ) * EMITTER_STAGGER_GAP_S
        else:
            # New path: each emitter's plan knows its own air exactly,
            # so the total is theirs plus the holds between them. The
            # hold is sized on the LONGEST plan on the device, because
            # a mixed device's slowest emitter is the one still keying
            # up when the next one starts.
            for emitter_id in attempt_ids:
                plans[emitter_id] = plan_send(
                    ir_cmd,
                    send_count,
                    send_spacing_ms,
                    emitter_platform(self._hass, emitter_id),
                )
            air_s = sum(plan.air_s for plan in plans.values())
            if len(attempt_ids) > 1:
                air_s += (len(attempt_ids) - 1) * max(
                    EMITTER_STAGGER_GAP_S,
                    max(plan.air_s for plan in plans.values()),
                )
            burst = (send_count, silence_us(block_us, send_spacing_ms))

        # The Mirror (v0.6.6): audit this send and arm echo attribution
        # BEFORE transmitting, so every emitter's state beacon reads as
        # HAIR's own and the loopback captures enrich the Mirror row
        # instead of entering the Sniffer. Attempted emitters only, so
        # the row's "via" names the blasters that actually keyed up.
        signal_monitor = self._signal_monitor()
        if signal_monitor is not None:
            signal_monitor.record_send(
                ir_cmd,
                # Provenance for the Mirror's chip (signpost 4, Track
                # 4). A pinned retransmit is a HAIR device send in
                # every mechanical sense, so it takes the same path,
                # but a user reading the Mirror needs to tell "the
                # handset drove this" from "I pressed the button in
                # the panel". The prefix is the channel; ir-mirror.ts
                # reads it the same way it already reads the test and
                # fitting prefixes.
                _mirror_label(device.name, send_name, pinned, group_label),
                attempt_ids,
                decoded_fingerprint=decoded_fingerprint,
                # Passed explicitly: send_count is this method's loop
                # bound below and is never written onto ir_cmd, so the
                # Mirror cannot read it back off the Command.
                send_count=send_count,
                # The caller's echo hook, when it wants one. The TEST
                # button's SENT . HEARD reading comes from here: the
                # Mirror already attributes this send's own loopback,
                # so reporting whether it came back costs one future
                # rather than a second capture path.
                heard_future=heard_future,
                # How long the air is busy, and with what shape. The
                # echo ticket widens its window by the first and
                # matches the burst list with the second.
                air_s=air_s,
                burst=burst,
                # What the Candy Drawer's TX block names.
                device_name=device.name,
                command_name=send_name,
                origin=getattr(sent, "origin", None),
            )

        # Whole-frame repetition: transmit the built Command send_count times
        # to every emitter, with a short pause between frames so the receiver
        # registers them as distinct presses. send_count defaults to 1.
        # Sends route through the transmit gate, which staggers emitter
        # CHANGES so a multi-emitter broadcast doesn't superimpose in the
        # air at a receiver that hears both blasters (see tx_gate).
        # Per-emitter guard (GH #65): a failing emitter is recorded and
        # dropped from later frames (no point stacking timeouts on a
        # dead unit); the command succeeds when at least one (emitter,
        # frame) landed.
        landed: set[str] = set()
        # GH #98: the wire copy ends on a bounded trailing space
        # (RM4 Pro firmware garbles mark-terminated streams; the
        # 16-bit Zigbee formats bound its size). Transmit-only --
        # ir_cmd's own array stays identity-stable.
        from .ir_command import TerminatedCommand

        failures: dict[str, str] = {}
        # How long the last call that went out keeps the air busy after
        # its ack: a grouped command waits for it before its next step.
        last_air_s = 0.0
        if send_spacing_ms is None:
            # OLD ROW: today's path, line for line. Frame-outer loop,
            # SEND_REPEAT_GAP between frames, emitters alternating, one
            # terminator per frame. A row that has never been saved
            # since this feature landed transmits exactly as it did
            # before it (GH #151).
            wire_cmd = TerminatedCommand(ir_cmd)
            for i in range(send_count):
                if i:
                    await asyncio.sleep(SEND_REPEAT_GAP)
                for emitter_id in attempt_ids:
                    if emitter_id in failures:
                        continue
                    try:
                        await asyncio.wait_for(
                            gated_send(
                                self._hass, emitter_id, wire_cmd, ir_send
                            ),
                            timeout=ASSIGN_SERVICE_TIMEOUT_S,
                        )
                        landed.add(emitter_id)
                        last_air_s = (block_us + TERMINATOR_SPACE_US) / 1_000_000
                    except TimeoutError:
                        failures[emitter_id] = "timed out"
                    except Exception as err:
                        failures[emitter_id] = str(err) or type(err).__name__
        else:
            # NEW ROW: each emitter gets its whole burst as one bundled
            # call (or the fewest chunks a platform cap allows), so the
            # spacing is what the list says. An emitter that cannot take
            # a bundle gets today's per-frame calls with today's pause,
            # which is what the editor's "approximate" line warns about.
            # Emitter-outer, because there is nothing left to interleave.
            for emitter_id in attempt_ids:
                plan = plans[emitter_id]
                _LOGGER.debug(
                    "Send %s / %s via %s: %s, %d call(s), %.3fs of air",
                    device.name, send_name, emitter_id,
                    "exact" if plan.exact else "incapable",
                    plan.chunks, plan.air_s,
                )
                for index, call in enumerate(plan.calls):
                    if emitter_id in failures:
                        break
                    if index and plan.sleep_s > 0:
                        await asyncio.sleep(plan.sleep_s)
                    wire_cmd = (
                        TerminatedCommand(call.command)
                        if call.terminate
                        else call.command
                    )
                    try:
                        await asyncio.wait_for(
                            gated_send(
                                self._hass, emitter_id, wire_cmd, ir_send,
                                air_s=call.air_s,
                            ),
                            timeout=ASSIGN_SERVICE_TIMEOUT_S,
                        )
                        landed.add(emitter_id)
                        last_air_s = call.air_s
                    except TimeoutError:
                        failures[emitter_id] = "timed out"
                    except Exception as err:
                        failures[emitter_id] = str(err) or type(err).__name__

        if not landed:
            drop_power_retry()
            # Every attempt failed: honest message, not the raw driver
            # string (details go to the log).
            _LOGGER.warning(
                "Send %s / %s: every emitter failed: %s",
                device.name, send_name,
                {**skipped, **failures},
            )
            self._notify_emitter_degraded(
                device, {**skipped, **failures}
            )
            raise RuntimeError(
                f"All emitters for {device.name} are unavailable"
            )
        if failures or skipped:
            # Partial success is SILENT success (invisible resilience
            # is the point of redundancy); the log keeps the receipt,
            # and the persistent notification below is the one visible
            # trace (GH #65 bench, queued 2026-07-27: "the user should
            # know one of their transmitters is out").
            _LOGGER.warning(
                "Send %s / %s went out via %s; skipped/failed: %s",
                device.name, send_name, sorted(landed),
                {**skipped, **failures},
            )
            self._notify_emitter_degraded(
                device, {**skipped, **failures}
            )
        self._note_air_end(device.id, last_air_s)
        # Self-healing: an emitter that answered clears its own
        # notification, so a Broadlink coming back from a power blip
        # tidies up without the user hunting for a dismiss button.
        for emitter_id in landed:
            self._dismiss_emitter_notification(emitter_id)
        # THE CARD FOLLOWS WHAT HAIR SENDS (0.10.1 item 7, GH #105).
        # Here and only here: every device send passes through this
        # method, and by this line at least one emitter has accepted it.
        if sent is not None:
            from .send_signal import SIGNAL_DEVICE_SENT

            async_dispatcher_send(self._hass, SIGNAL_DEVICE_SENT, sent)
        return landed

    async def _async_broadcast_rf(
        self,
        device: IRDevice,
        command: IRCommand,
        send_name: str,
        *,
        heard_future: Any | None = None,
        pinned: bool = False,
        sent: Any | None = None,
        group_label: str | None = None,
        rf_skipped: list[dict[str, str]] | None = None,
    ) -> set[str]:
        """The radio twin of ``_async_broadcast`` (RF send, T1).

        The same contract, line for line: refusals the user can act on
        raise ``SendRefusedError`` before anything is sent; transmitters
        HA knows are down are pre-skipped; each call is guarded with the
        assign timeout and a failing transmitter dropped; the Mirror's
        echo ticket is armed BEFORE transmitting; the degrade
        notification is raised and self-dismissed the same way; the
        entities hear about the send once one transmitter accepted it.
        A twin and not a branch, so the infrared send stays as it is.
        """
        from .rf_send import async_transmit, plan_radio_send

        if (
            self._power_monitor is not None
            and sent is not None
            and is_power_command(device, sent)
        ):
            self._power_monitor.cancel_power_retry(device.id)

        plan = plan_radio_send(
            self._hass, command, list(device.emitter_entity_ids), device.name,
            command_name=getattr(command, "name", None),
        )
        unavailable = {
            e: why for e, why in plan.skipped.items() if why == "unavailable"
        }
        if not plan.attempted:
            self._notify_emitter_degraded(device, unavailable, medium="rf")
            raise RuntimeError(
                f"All radio transmitters for {device.name} are unavailable"
            )

        monitor = self._signal_monitor()
        if monitor is not None:
            monitor.record_send_rf(
                command,
                plan,
                _mirror_label(device.name, send_name, pinned, group_label),
                heard_future=heard_future,
                device_name=device.name,
                command_name=send_name,
                origin=getattr(sent, "origin", None),
            )

        await async_transmit(self._hass, plan)

        if not plan.landed:
            _LOGGER.warning(
                "Send %s / %s: every radio transmitter failed: %s",
                device.name, send_name, {**plan.skipped, **plan.failures},
            )
            self._notify_emitter_degraded(
                device, {**unavailable, **plan.failures}, medium="rf"
            )
            raise RuntimeError(
                f"All radio transmitters for {device.name} are unavailable"
            )
        if plan.failures or plan.skipped:
            _LOGGER.warning(
                "Send %s / %s went out via %s; skipped/failed: %s",
                device.name, send_name, sorted(plan.landed),
                {**plan.skipped, **plan.failures},
            )
            if unavailable or plan.failures:
                self._notify_emitter_degraded(
                    device, {**unavailable, **plan.failures}, medium="rf"
                )
        self._note_air_end(device.id, plan.air_s)
        for entity_id in plan.landed:
            self._dismiss_emitter_notification(entity_id)
        if rf_skipped is not None:
            rf_skipped.extend(self._band_skips(plan, command))
        if sent is not None:
            from .send_signal import SIGNAL_DEVICE_SENT

            async_dispatcher_send(self._hass, SIGNAL_DEVICE_SENT, sent)
        return plan.landed

    def _band_skips(self, plan: Any, command: IRCommand) -> list[dict[str, str]]:
        """Transmitters that were up but could not take the band."""
        from .const import RF_FREQUENCY_UNSUPPORTED
        from .rf_band import band_label

        frequency_hz = getattr(command, "rf_frequency_hz", None)
        if not frequency_hz:
            return []
        skips: list[dict[str, str]] = []
        for entity_id, fit in plan.fits.items():
            if fit.ok or fit.code != RF_FREQUENCY_UNSUPPORTED:
                continue
            state = self._hass.states.get(entity_id)
            name = (
                (state.attributes or {}).get("friendly_name") if state is not None else None
            ) or entity_id
            skips.append({
                "entity_id": entity_id,
                "name": str(name),
                "band": band_label(frequency_hz),
            })
        return skips

    async def async_send_matrix_cell(
        self,
        device_id: str,
        cell_name: str,
        pronto: str,
        send_count: int = 1,
        heard_future: Any | None = None,
        pinned: bool = False,
        cell: dict[str, Any] | None = None,
        power: str | None = None,
        origin: str | None = None,
        matrix_start: bool = False,
    ) -> None:
        """Send one climate matrix cell's raw Pronto (Cold Cuts).

        Rides ``_async_broadcast`` so a matrix send behaves EXACTLY
        like a stored-command send: same pre-skip, same per-emitter
        guard and timeout, same "all unavailable" contract, same
        degrade notifications, and the Mirror row labeled with the
        cell key ("Bedroom AC / cool/auto/23"). Deliberately raw
        Pronto replay with no decoded re-encode attempt: AC frames are
        long state blobs the decoders do not cover, and the matrix
        file's code IS the ground truth (census finding).

        ``heard_future`` (Second Fitting v3 punch list item 14): the
        same echo hook ``async_send_command`` has always accepted.
        Before this it was silently dropped here, so a matrix TEST
        could only ever report SENT -- the Mirror's echo matching is
        content-based (decoded fingerprint / signal fingerprint), not
        a command-table lookup, so it already recognized a cell's own
        echo; the wire to report that back just never existed.

        ``cell`` and ``power`` (0.10.1 item 7) are the COORDINATES of
        what is going out, so the climate card can follow it. Every
        caller already holds them: the STATE MATRIX card resolved them,
        the pinned retransmit heard them, the entity's own setters
        chose them. They travel structurally rather than being parsed
        back out of ``cell_name``, which is display grammar that
        converts units live. Omitting both means a send with no state
        meaning, which moves nothing.
        """
        device = self._store.get_device(device_id)
        if device is None:
            raise KeyError(f"Unknown device {device_id}")
        if not device.emitter_entity_ids:
            raise RuntimeError(f"Device {device_id} has no emitters configured")

        from .ir_command import build_command
        from .send_signal import ORIGIN_MANAGER, DeviceSent

        ir_cmd = build_command(protocol="PRONTO", code=pronto)
        await self._async_broadcast(
            device, ir_cmd, cell_name,
            send_count=max(1, send_count or 1),
            # A matrix cell is not a row and carries no spacing field
            # (design R4): the lattice is thousands of cells with one
            # shared cadence, and nowhere to put a per-cell number.
            send_spacing_ms=None,
            heard_future=heard_future,
            # Signpost 4, Track 4: a heard state driving a pinned
            # matrix Device rides here, and the Mirror row has to read
            # "Pinned send" like any other retransmit.
            pinned=pinned,
            sent=DeviceSent(
                device_id=device.id,
                command_name=cell_name,
                matrix_cell=dict(cell) if cell else None,
                power=power,
                origin=origin or ORIGIN_MANAGER,
                matrix_start=matrix_start,
            ),
        )

    # --- Saved STATE rows learn their coordinates (0.10.1 item 7) ------
    #
    # A STATE row minted before item 7 carries only its cell's BYTES, so
    # sending one told the climate card nothing and a preset (which IS a
    # starred STATE row) could not move the dial. The repair is to match
    # each row's Pronto back against the device's CURRENT lattice: the
    # file is the only thing entitled to say what a state is, and
    # matching against today's file means a re-fit can never leave a row
    # claiming a state the device no longer has.
    #
    # Runs here rather than in storage.async_load because the lattice
    # lives in its own file behind this manager's cache, which does not
    # exist yet when the store loads. A row that matches nothing stays
    # unstamped and simply does not move the card.

    @staticmethod
    def _pronto_key(pronto: str | None) -> str | None:
        """Compare Pronto by content, not by whitespace and case.

        A STATE row stores the FILE's text (``wig_signal_identity``
        returns it verbatim), so exact equality is the common case; this
        only keeps a hand-edited file's spacing from costing a match.
        """
        from .wig_climate import pronto_text_key

        return pronto_text_key(pronto)

    async def async_backfill_sent_states(self) -> int:
        """Stamp saved STATE rows with the cell they transmit.

        Returns how many rows were stamped, for the setup log and the
        tests. Folds every device's changes into one save.
        """
        from .const import CommandSource

        total = 0
        changed = False
        for device in self._store.get_all_devices():
            if not device.climate_matrix:
                continue
            pending = [
                command
                for command in device.commands
                if command.source == CommandSource.MATRIX
                and command.sent_state is None
                and command.matrix_cell is None
            ]
            if not pending:
                continue
            matrix = await self.async_get_matrix(device.id)
            if matrix is None:
                continue
            lattice: dict[str, dict[str, Any]] = {}
            for cell in matrix.cells:
                key = self._pronto_key(cell.pronto)
                if key is not None:
                    lattice[key] = {
                        "mode": cell.mode, "fan": cell.fan,
                        "swing": cell.swing, "temp": cell.temp,
                    }
            # Power codes last: a lattice that spells a cell with the
            # same bytes as its own off code is malformed, and reading
            # such a row as power is the safer of the two answers.
            for kind, pronto in (("off", matrix.off), ("on", matrix.on)):
                key = self._pronto_key(pronto)
                if key is not None:
                    lattice[key] = {"power": kind}
            stamped = 0
            for command in pending:
                state = lattice.get(self._pronto_key(command.code))
                if state is not None:
                    command.sent_state = dict(state)
                    stamped += 1
            if stamped:
                total += stamped
                changed = True
                self._store.update_device(device)
            _LOGGER.info(
                "Stamped %d of %d saved STATE rows with their cell on '%s'",
                stamped, len(pending), device.name,
            )
        if changed:
            await self._store.async_save()
        return total

    # --- Emitter-degrade notifications (GH #65 rider, v0.8.1) ---
    #
    # The resilience fix made partial failure a silent success, which is
    # right for the send but wrong for the human: a dead blaster should
    # not stay invisible until the day its twin dies too. One persistent
    # notification per unresponsive emitter (stable id, so repeats
    # replace instead of stack), self-dismissed the next time that
    # emitter answers. Notifications must never break a send, so every
    # path here swallows its own errors.

    @staticmethod
    def _emitter_notification_id(emitter_id: str) -> str:
        return f"hair_emitter_down_{emitter_id}"

    def _notify_emitter_degraded(
        self, device: IRDevice, problems: dict[str, str], medium: str = "ir"
    ) -> None:
        try:
            from homeassistant.components import persistent_notification

            kind, title = (
                ("transmitter", "radio transmitter") if medium == "rf"
                else ("emitter", "IR emitter")
            )
            for emitter_id, reason in problems.items():
                state = self._hass.states.get(emitter_id)
                attrs = getattr(state, "attributes", None) or {}
                name = attrs.get("friendly_name") or emitter_id
                persistent_notification.async_create(
                    self._hass,
                    (
                        f"{name} did not answer while sending to "
                        f"{device.name} ({reason}). Check its power and "
                        "network. This notice clears itself the next "
                        f"time the {kind} answers."
                    ),
                    title=f"HAIR: {title} not responding",
                    notification_id=self._emitter_notification_id(
                        emitter_id
                    ),
                )
        except Exception:  # pragma: no cover - never break a send
            _LOGGER.debug(
                "Could not raise emitter-degrade notification",
                exc_info=True,
            )

    def _dismiss_emitter_notification(self, emitter_id: str) -> None:
        try:
            from homeassistant.components import persistent_notification

            persistent_notification.async_dismiss(
                self._hass, self._emitter_notification_id(emitter_id)
            )
        except Exception:  # pragma: no cover - never break a send
            pass

    async def async_set_command_tx_force_raw(
        self, device_id: str, command_id: str, tx_force_raw: bool
    ) -> bool:
        """Toggle a command's ``tx_force_raw`` flag and persist.

        When True, transmit replays the captured Pronto/raw timings instead
        of re-encoding from the decoded value -- the per-command escape
        hatch for the rare destination that wants the captured timings.
        """
        device = self._store.get_device(device_id)
        if device is None:
            return False
        command = device.get_command(command_id)
        if command is None:
            return False
        command.tx_force_raw = tx_force_raw
        self._store.update_device(device)
        await self._store.async_save()
        return True

    async def async_set_starred(
        self, device_id: str, command_name: str, starred: bool
    ) -> list[str] | None:
        """Star or unstar a command, and persist.

        A starred command becomes a Home Assistant preset on the
        device's climate entity, named exactly what the command is
        named (climate-presets-star.md). One gesture, no dialog: this
        is the whole write path behind the star glyph on the command
        row.

        Idempotent in both directions -- starring an already-starred
        command, or unstarring one that was never starred, changes
        nothing and writes nothing. Returns the resulting list of
        starred names, or None when the device or the command does not
        exist.

        Persists through :meth:`async_update_device` rather than a bare
        save so the entity ``update_device`` hooks fire and the climate
        entity re-reads its presets; a bare save would leave the
        more-info dialog showing the previous set until a restart.
        """
        device = self._store.get_device(device_id)
        if device is None:
            return None
        command = device.get_command_by_name(command_name)
        if command is None:
            return None

        current = list(device.entity_config.starred)
        target = command.name.casefold()
        present = any(name.casefold() == target for name in current)
        if starred == present:
            # Already in the asked-for state: no write, no entity
            # refresh, and no reshuffle of the click order.
            return current
        if starred:
            # Store the command's own name, not the caller's spelling,
            # so the preset reads exactly as the row does.
            updated = [*current, command.name]
        else:
            updated = [
                name for name in current if name.casefold() != target
            ]

        device.entity_config.starred = updated
        await self.async_update_device(device)
        return list(device.entity_config.starred)

    def _register_ha_device(self, device: IRDevice) -> None:
        registry = dr.async_get(self._hass)
        registry.async_get_or_create(
            config_entry_id=self._config_entry_id,
            identifiers={(DOMAIN, device.id)},
            name=device.name,
            manufacturer=device.manufacturer or "HAIR",
            model=device.model or _human_device_type(device.device_type),
        )

    def _auto_map_command(self, device: IRDevice, command: IRCommand) -> None:
        if is_group(command):
            # A group never grabs an action by its name; it is mapped by
            # hand (grouped-signals.md).
            return
        # The name lookup is ``auto_map_feature``: the English rules, the
        # localized template names (v0.6.8 "French Braid": accepting a
        # localized template stores the localized string as the command
        # name, which the synonyms table recognizes across every shipped
        # locale at once), and the AC "Temp 24" pattern.
        feature = auto_map_feature(command.name, device.device_type)
        if feature is None:
            return
        # Only a free key, and only for a command that has none: a key
        # someone mapped is never taken, and a command keeps the one
        # action it holds, as the Map action menu keeps it to one.
        if _key_held(device, feature) or _command_mapped(device, command.name):
            return
        device.entity_config.command_mapping[feature] = command.name
        if (
            device.device_type == DeviceType.AC
            and feature.startswith("temp_")
            and feature[5:].isdigit()
        ):
            # Pattern rule (v0.6.1, GH #45): "Temp 24" / "Temp: 24" /
            # "Temperature 24" on an AC device maps to the temp_24
            # feature the climate entity already dispatches to, and
            # registers 24 as a temperature preset so the thermostat
            # card gains the step. Unit-agnostic: presets are plain
            # integers interpreted in the installation's unit system,
            # so 16..30 behaves as Celsius on a metric install.
            degrees = int(feature[5:])
            presets = list(device.entity_config.temperature_presets or [])
            if degrees not in presets:
                presets.append(degrees)
                device.entity_config.temperature_presets = sorted(presets)
            return

        # Track surfaced HVAC and fan modes for the climate entity so the
        # supported_features dynamic computation has something to read.
        if device.device_type == DeviceType.AC:
            if feature.startswith("mode_"):
                modes = list(device.entity_config.hvac_modes or [])
                mode_token = feature.removeprefix("mode_")
                hvac_token = {
                    "cool": "cool",
                    "heat": "heat",
                    "fan_only": "fan_only",
                    "dry": "dry",
                    "auto": "auto",
                }.get(mode_token)
                if hvac_token and hvac_token not in modes:
                    modes.append(hvac_token)
                    device.entity_config.hvac_modes = modes
            elif feature.startswith("fan_"):
                modes = list(device.entity_config.fan_modes or [])
                token = feature.removeprefix("fan_")
                if token not in modes:
                    modes.append(token)
                    device.entity_config.fan_modes = modes

    def auto_map_for_type(self, device: IRDevice) -> None:
        """After a type change: map the device's commands by name into the
        new type's free keys. Run in the same save as the change. What is
        already mapped stays; a command that holds one of the new type's
        keys keeps it."""
        for command in list(device.commands):
            self._auto_map_command(device, command)

    def _unmap_command(self, device: IRDevice, command: IRCommand) -> None:
        # A deleted after-off pick falls back to the device's Off.
        picked = device.entity_config.after_off_command
        if picked and picked.casefold() == command.name.casefold():
            device.entity_config.after_off_command = None
        # Climate presets: the star. Deleting a starred command has to
        # drop the star too, the same way it drops the action mapping
        # below -- a preset naming a command that no longer exists
        # would advertise a mode the entity could never send.
        device.entity_config.starred = [
            name
            for name in device.entity_config.starred
            if name.casefold() != command.name.casefold()
        ]
        mapping = device.entity_config.command_mapping
        for key, value in list(mapping.items()):
            if value.casefold() == command.name.casefold():
                mapping.pop(key, None)
                # Deleting a temp command retires its preset too, so the
                # thermostat's min/max and snap targets track reality.
                if key.startswith("temp_") and key[5:].isdigit():
                    degrees = int(key[5:])
                    presets = list(
                        device.entity_config.temperature_presets or []
                    )
                    if degrees in presets:
                        presets.remove(degrees)
                        device.entity_config.temperature_presets = (
                            sorted(presets) or None
                        )

    def get_device(self, device_id: str) -> IRDevice | None:
        return self._store.get_device(device_id)

    def get_all_devices(self) -> list[IRDevice]:
        return self._store.get_all_devices()


def _mirror_label(
    device_name: str, send_name: str, pinned: bool, group_label: str | None
) -> str:
    """The Mirror's label for a send: "<device> / <command>", with the
    pinned prefix, and the group it ran in when it was a group's step."""
    label = f"{device_name} / {send_name}"
    if group_label:
        label = f"{group_label}: {label}"
    return f"Pinned send: {label}" if pinned else label


def prime_localized_auto_map() -> None:
    """Build the localized name->action table (blocking file I/O).

    Called once from ``async_setup_entry`` via the executor so the
    first assign-time auto-map never reads files on the event loop.
    """
    localized_auto_map(AUTO_MAP_RULES)


def _human_device_type(device_type: DeviceType) -> str:
    return {
        DeviceType.MEDIA_PLAYER: "Media Player",
        DeviceType.AC: "Air Conditioner",
        DeviceType.FAN: "Fan",
        DeviceType.LIGHT: "Light",
        DeviceType.SWITCH: "Switch",
        DeviceType.SCREEN: "Screen / Shade",
        DeviceType.OTHER: "IR Device",
    }.get(device_type, "IR Device")


def category_for_command_name(name: str) -> CommandCategory:
    """Best-effort category classification for a command name."""
    lowered = name.casefold()
    if "power" in lowered:
        return CommandCategory.POWER
    if "volume" in lowered or "mute" in lowered:
        return CommandCategory.VOLUME
    if "channel" in lowered:
        return CommandCategory.CHANNEL
    if any(
        token in lowered
        for token in ("up", "down", "left", "right", "ok", "back", "select")
    ):
        return CommandCategory.NAVIGATION
    if "mode" in lowered:
        return CommandCategory.MODE
    if "fan" in lowered or "speed" in lowered:
        return CommandCategory.FAN_SPEED
    if "temp" in lowered:
        return CommandCategory.TEMPERATURE
    return CommandCategory.CUSTOM
