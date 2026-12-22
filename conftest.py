"""Root-level conftest: create HA API stubs for unit testing.

The HAIR integration targets HA 2026.4+. This sandbox has Python 3.10 and
no compatible HA version. We create lightweight stubs of every HA module
that HAIR imports so pure-logic unit tests can run.

Integration tests against a real HA instance run on the HA Dev VM (VM999).
"""
from __future__ import annotations

import datetime
import enum
import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

# Python 3.10 fallback -- datetime.UTC was added in 3.11.
if not hasattr(datetime, "UTC"):
    datetime.UTC = datetime.timezone.utc  # type: ignore[attr-defined]  # noqa: UP017

try:
    from enum import StrEnum
except ImportError:
    # Python 3.10 fallback -- inject into enum module so HAIR's const.py works.
    # Real StrEnum (3.11+) has str(member) == member.value. The default 3.10
    # (str, Enum) gives "ClassName.MEMBER". Override __str__ to match 3.11+.
    class StrEnum(str, enum.Enum):  # noqa: UP042  # type: ignore[no-redef]
        def __str__(self) -> str:
            return self.value

        @staticmethod
        def _generate_next_value_(name, start, count, last_values):
            return name.lower()

    enum.StrEnum = StrEnum  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Helper to create stub module hierarchies
# ---------------------------------------------------------------------------

def _stub(dotted: str, attrs: dict | None = None) -> ModuleType:
    """Create a stub module and all its parent packages."""
    parts = dotted.split(".")
    for i in range(1, len(parts) + 1):
        name = ".".join(parts[:i])
        if name not in sys.modules:
            sys.modules[name] = ModuleType(name)
    mod = sys.modules[dotted]
    for k, v in (attrs or {}).items():
        setattr(mod, k, v)
    return mod


# ---------------------------------------------------------------------------
# homeassistant.core
# ---------------------------------------------------------------------------
_stub("homeassistant")


class _State:
    """Minimal stub of homeassistant.core.State (power_monitor.py).

    ``last_reported`` defaults to the moment the state is made, as Home
    Assistant's does; the settle window's handback compares it with the
    send.
    """

    def __init__(
        self, entity_id="", state="unknown", attributes=None,
        last_reported=None,
    ):
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes or {}
        self.last_reported = last_reported or datetime.datetime.now(
            datetime.UTC
        )


# homeassistant.exceptions: the errors an entity raises to a service call.
class _HomeAssistantError(Exception):
    pass


class _ServiceValidationError(_HomeAssistantError):
    pass


_stub("homeassistant.exceptions", {
    "HomeAssistantError": _HomeAssistantError,
    "ServiceValidationError": _ServiceValidationError,
})

_stub("homeassistant.core", {
    "HomeAssistant": MagicMock,
    "callback": lambda fn: fn,
    "CALLBACK_TYPE": None,  # type alias, not used at runtime in tests
    "Event": MagicMock,
    "State": _State,
    # Instance, not the class: code compares `hass.state is not
    # CoreState.running`, and attribute access must auto-create.
    "CoreState": MagicMock(),
})

# ---------------------------------------------------------------------------
# homeassistant.const
# ---------------------------------------------------------------------------

class _Platform(StrEnum):
    REMOTE = "remote"
    MEDIA_PLAYER = "media_player"
    CLIMATE = "climate"
    FAN = "fan"
    LIGHT = "light"
    SWITCH = "switch"
    COVER = "cover"
    BUTTON = "button"
    EVENT = "event"

class _UnitOfTemperature:
    FAHRENHEIT = "°F"
    CELSIUS = "°C"
    KELVIN = "K"

class _UnitOfPower(StrEnum):
    WATT = "W"
    KILO_WATT = "kW"

_stub("homeassistant.const", {
    "Platform": _Platform,
    "UnitOfTemperature": _UnitOfTemperature,
    "UnitOfPower": _UnitOfPower,
    "EVENT_HOMEASSISTANT_STARTED": "homeassistant_started",
    "EVENT_HOMEASSISTANT_STOP": "homeassistant_stop",
    # Shutdown stage 3, the one HA reserves for persisting what stage 2
    # left behind. __init__ flushes the Sniffer catalog on it, because a
    # graceful restart never unloads a config entry and the catalog's
    # debounce timer dies with the loop. Values verified against core's
    # own const.py, not guessed.
    "EVENT_HOMEASSISTANT_FINAL_WRITE": "homeassistant_final_write",
    "STATE_UNAVAILABLE": "unavailable",
    "STATE_UNKNOWN": "unknown",
    "STATE_ON": "on",
    "STATE_OFF": "off",
    # Cover's two real states (restore completeness, 2026-08-23). Real
    # HA has carried both since forever; the stub only ever needed the
    # on/off pair because no HAIR platform read a cover's state back
    # until cover.py gained RestoreEntity.
    "STATE_CLOSED": "closed",
    "STATE_OPEN": "open",
    "ATTR_UNIT_OF_MEASUREMENT": "unit_of_measurement",
    "__version__": "2026.7.0",
})

# ---------------------------------------------------------------------------
# homeassistant.config_entries
# ---------------------------------------------------------------------------

class _ConfigEntry:
    def __init__(self, **kw):
        self.entry_id = kw.get("entry_id", "test-entry")
        self.data = kw.get("data", {})
        self.options = kw.get("options", {})
        self.title = kw.get("title", "HAIR")

    def add_update_listener(self, listener):
        return lambda: None

    def async_on_unload(self, unsub):
        pass

class _ConfigFlowResult(dict):
    pass

class _ConfigFlow:
    domain = ""
    VERSION = 1
    def __init_subclass__(cls, domain=None, **kw):
        if domain:
            cls.domain = domain

class _OptionsFlow:
    pass

_stub("homeassistant.config_entries", {
    "ConfigEntry": _ConfigEntry,
    "ConfigFlow": _ConfigFlow,
    "OptionsFlow": _OptionsFlow,
    "ConfigFlowResult": _ConfigFlowResult,
})

# Also make it importable as `from homeassistant import config_entries`
sys.modules["homeassistant"].config_entries = sys.modules["homeassistant.config_entries"]

# ---------------------------------------------------------------------------
# homeassistant.components.*
# ---------------------------------------------------------------------------
_stub("homeassistant.components")
_stub("homeassistant.components.http", {
    "StaticPathConfig": type("StaticPathConfig", (), {"__init__": lambda *a, **kw: None}),
})
_stub("homeassistant.components.panel_custom", {
    "async_register_panel": MagicMock(),
})
_stub("homeassistant.components.frontend", {
    "async_remove_panel": MagicMock(),
})
class _InfraredEmitterEntity:
    """Stub base for the HAIR Tweezer (HA 2026.6+ InfraredEmitterEntity)."""
    _attr_has_entity_name = True
    _attr_should_poll = False
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.infrared", {
    "async_get_emitters": MagicMock(return_value=[]),
    "InfraredEmitterEntity": _InfraredEmitterEntity,
    "InfraredEntity": _InfraredEmitterEntity,
})
_stub("homeassistant.components.persistent_notification", {
    "async_create": MagicMock(),
    "async_dismiss": MagicMock(),
})
_stub("homeassistant.components.websocket_api", {
    "require_admin": lambda fn: fn,
    "websocket_command": lambda schema: lambda fn: fn,
    "async_response": lambda fn: fn,
    "async_register_command": MagicMock(),
    "ActiveConnection": MagicMock,
})
_stub("homeassistant.components.diagnostics", {
    "async_redact_data": lambda data, keys: data,
})

# Entity base classes
class _RemoteEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

class _MediaPlayerEntityFeature:
    TURN_ON = 1
    TURN_OFF = 2
    VOLUME_STEP = 4
    VOLUME_MUTE = 8
    SELECT_SOURCE = 16
    PLAY = 16384
    PAUSE = 32768
    STOP = 65536
    PREVIOUS_TRACK = 131072
    NEXT_TRACK = 262144
    def __init__(self, val=0): self._val = val
    def __or__(self, other):
        if isinstance(other, int):
            return _MediaPlayerEntityFeature(self._val | other)
        return _MediaPlayerEntityFeature(self._val | other._val)
    def __ior__(self, other): return self.__or__(other)
    def __int__(self): return self._val

class _MediaPlayerState(StrEnum):
    ON = "on"
    OFF = "off"
    IDLE = "idle"
    PLAYING = "playing"
    PAUSED = "paused"

class _MediaPlayerEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.remote", {"RemoteEntity": _RemoteEntity})
_stub("homeassistant.components.media_player", {
    "MediaPlayerEntity": _MediaPlayerEntity,
    "MediaPlayerEntityFeature": _MediaPlayerEntityFeature,
    "MediaPlayerState": _MediaPlayerState,
    # Attribute keys, needed since media_player.py restores volume and
    # mute from a stored state (restore completeness, 2026-08-23).
    "ATTR_MEDIA_VOLUME_LEVEL": "volume_level",
    "ATTR_MEDIA_VOLUME_MUTED": "is_volume_muted",
})

class _ClimateEntityFeature:
    TURN_ON = 1
    TURN_OFF = 2
    TARGET_TEMPERATURE = 4
    FAN_MODE = 8
    SWING_MODE = 16
    # Climate presets: the star (climate-presets-star.md). Bit value
    # is arbitrary here as it is for every flag above -- the stub only
    # has to keep them distinct; real HA numbers them differently.
    PRESET_MODE = 32
    def __init__(self, val=0): self._val = val
    def __or__(self, other):
        if isinstance(other, int):
            return _ClimateEntityFeature(self._val | other)
        return _ClimateEntityFeature(self._val | other._val)
    def __ior__(self, other): return self.__or__(other)

class _HVACMode(StrEnum):
    OFF = "off"
    COOL = "cool"
    HEAT = "heat"
    FAN_ONLY = "fan_only"
    DRY = "dry"
    AUTO = "auto"
    HEAT_COOL = "heat_cool"

class _ClimateEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    _attr_temperature_unit = "°F"
    _enable_turn_on_off_backwards_compatibility = False
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.climate", {
    "ATTR_TEMPERATURE": "temperature",
    "ATTR_FAN_MODE": "fan_mode",
    "ATTR_HVAC_MODE": "hvac_mode",
    "ATTR_SWING_MODE": "swing_mode",
    # Needed since climate.py restores the starred preset with a match
    # check (restore completeness, 2026-08-23).
    "ATTR_PRESET_MODE": "preset_mode",
    "SWING_ON": "on",
    "SWING_OFF": "off",
    "ClimateEntity": _ClimateEntity,
    "ClimateEntityFeature": _ClimateEntityFeature,
    "HVACMode": _HVACMode,
})

class _FanEntityFeature:
    SET_SPEED = 1
    OSCILLATE = 2
    DIRECTION = 4
    PRESET_MODE = 8
    TURN_ON = 16
    TURN_OFF = 32
    def __init__(self, val=0): self._val = val
    def __or__(self, other):
        if isinstance(other, int):
            return _FanEntityFeature(self._val | other)
        return _FanEntityFeature(self._val | other._val)
    def __ior__(self, other): return self.__or__(other)

class _FanEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.fan", {
    "FanEntity": _FanEntity,
    "FanEntityFeature": _FanEntityFeature,
    # Attribute keys, needed since fan.py restores percentage and
    # oscillating from a stored state (restore completeness,
    # 2026-08-23). Same strings real HA uses.
    "ATTR_PERCENTAGE": "percentage",
    "ATTR_OSCILLATING": "oscillating",
    # Fan direction (GH #349): fan.py restores and reports it. Same
    # strings real HA uses.
    "ATTR_DIRECTION": "direction",
    "DIRECTION_FORWARD": "forward",
    "DIRECTION_REVERSE": "reverse",
})

# --- homeassistant.util.percentage ---


def _percentage_to_ordered_list_item(ordered_list, percentage):
    list_len = len(ordered_list)
    for offset, speed in enumerate(ordered_list):
        list_position = offset + 1
        upper_bound = (list_position * 100) / list_len
        if percentage <= upper_bound:
            return speed
    return ordered_list[-1]


def _ordered_list_item_to_percentage(ordered_list, item):
    list_len = len(ordered_list)
    list_position = ordered_list.index(item) + 1
    return (list_position * 100) // list_len


_stub("homeassistant.util.percentage", {
    "percentage_to_ordered_list_item": _percentage_to_ordered_list_item,
    "ordered_list_item_to_percentage": _ordered_list_item_to_percentage,
})

# --- homeassistant.util.unit_conversion (climate room sensors, 0.9.8) ---
#
# Real HA implements this as a generic linear-unit converter; climate.py
# only ever calls TemperatureConverter.convert(value, from_unit, to_unit)
# for C/F/K, so the stub just needs matching input/output behavior for
# those three, not the real class hierarchy.


class _TemperatureConverter:
    @classmethod
    def convert(cls, value: float, from_unit: str, to_unit: str) -> float:
        if from_unit == to_unit:
            return value
        celsius = cls._to_celsius(value, from_unit)
        return cls._from_celsius(celsius, to_unit)

    @staticmethod
    def _to_celsius(value: float, unit: str) -> float:
        if unit == _UnitOfTemperature.FAHRENHEIT:
            return (value - 32) * 5 / 9
        if unit == _UnitOfTemperature.KELVIN:
            return value - 273.15
        return value

    @staticmethod
    def _from_celsius(value: float, unit: str) -> float:
        if unit == _UnitOfTemperature.FAHRENHEIT:
            return value * 9 / 5 + 32
        if unit == _UnitOfTemperature.KELVIN:
            return value + 273.15
        return value


_stub("homeassistant.util.unit_conversion", {
    "TemperatureConverter": _TemperatureConverter,
})

# --- Light ---

class _ColorMode(StrEnum):
    ONOFF = "onoff"
    BRIGHTNESS = "brightness"

class _LightEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

class _LightEntityFeature:
    pass  # HAIR doesn't use feature flags for light

_stub("homeassistant.components.light", {
    "LightEntity": _LightEntity,
    "LightEntityFeature": _LightEntityFeature,
    "ColorMode": _ColorMode,
})

# --- Switch ---

class _SwitchEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.switch", {
    "SwitchEntity": _SwitchEntity,
})

# --- Cover ---

class _CoverEntityFeature:
    OPEN = 1
    CLOSE = 2
    STOP = 8
    def __init__(self, val=0): self._val = val
    def __or__(self, other):
        if isinstance(other, int):
            return _CoverEntityFeature(self._val | other)
        return _CoverEntityFeature(self._val | other._val)
    def __ior__(self, other): return self.__or__(other)
    def __int__(self): return self._val

class _CoverDeviceClass(StrEnum):
    AWNING = "awning"
    BLIND = "blind"
    CURTAIN = "curtain"
    DAMPER = "damper"
    DOOR = "door"
    GARAGE = "garage"
    GATE = "gate"
    SHADE = "shade"
    SHUTTER = "shutter"
    WINDOW = "window"

class _CoverEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.cover", {
    "CoverEntity": _CoverEntity,
    "CoverDeviceClass": _CoverDeviceClass,
    "CoverEntityFeature": _CoverEntityFeature,
})

# --- Button ---

class _ButtonEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

_stub("homeassistant.components.button", {
    "ButtonEntity": _ButtonEntity,
})

# --- Event ---

class _EventEntity:
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_event_types: list[str] = []  # noqa: RUF012
    hass = None  # mirrors HA's Entity class attribute (None pre-registration)
    def __init_subclass__(cls, **kw): pass

    @property
    def event_types(self):
        return self._attr_event_types

    def _trigger_event(self, event_type, event_attributes=None):
        # As HA's EventEntity: a type outside event_types is refused,
        # which is what a "Last pressed" fire racing its sync would hit.
        if event_type not in self.event_types:
            raise ValueError(f"Invalid event type {event_type}")
        self._last_event_type = event_type
        self._last_event_attributes = event_attributes

    def async_write_ha_state(self): pass

class _EventDeviceClass(StrEnum):
    # As HA's: the press entities (held buttons) are buttons.
    DOORBELL = "doorbell"
    BUTTON = "button"
    MOTION = "motion"

_stub("homeassistant.components.event", {
    "EventEntity": _EventEntity,
    "EventDeviceClass": _EventDeviceClass,
})

# ---------------------------------------------------------------------------
# homeassistant.helpers.*
# ---------------------------------------------------------------------------
_stub("homeassistant.helpers")

_mock_registry = MagicMock()
_stub("homeassistant.helpers.device_registry", {
    "async_get": MagicMock(return_value=_mock_registry),
    "async_entries_for_config_entry": MagicMock(return_value=[]),
    "DeviceEntry": MagicMock,
    # Learned-code store pluck (0.10.3): a Broadlink store is named
    # after its device, reached through the MAC connection.
    "CONNECTION_NETWORK_MAC": "mac",
    "format_mac": lambda mac: str(mac).lower(),
})

_mock_entity_registry = MagicMock()
_stub("homeassistant.helpers.entity_registry", {
    "async_get": MagicMock(return_value=_mock_entity_registry),
    "async_entries_for_device": MagicMock(return_value=[]),
    # The setup-time orphan sweep (GH #186) walks this entry's rows.
    # Empty by default: a test that cares supplies its own registry.
    "async_entries_for_config_entry": MagicMock(return_value=[]),
    "RegistryEntry": MagicMock,
})

_mock_area_registry = MagicMock()
_stub("homeassistant.helpers.area_registry", {
    "async_get": MagicMock(return_value=_mock_area_registry),
    "AreaEntry": MagicMock,
})

_stub("homeassistant.helpers.entity_platform", {
    "AddEntitiesCallback": MagicMock,
})

# State-machine domain trackers (receiver hot-plug, v0.5.8). The stubs
# only need to exist for import and to hand back an unsubscribe callable;
# tests that exercise the trackers patch the signal_monitor module
# attributes to capture the callbacks.
_stub("homeassistant.helpers.event", {
    "async_track_state_added_domain": lambda hass, domain, action: MagicMock(),
    "async_track_state_removed_domain": lambda hass, domain, action: MagicMock(),
    "async_track_state_change_event": lambda hass, ids, action: MagicMock(),
})
_stub("homeassistant.helpers.dispatcher", {
    "async_dispatcher_send": MagicMock(),
    "async_dispatcher_connect": MagicMock(),
})


class _ExtraStoredData:
    """Stub of homeassistant.helpers.restore_state.ExtraStoredData.

    Real HA makes this an ABC with an abstract as_dict(); the stub
    skips the ABC machinery (tests construct concrete subclasses
    directly, never this base) but keeps the same shape so
    climate.py's _ClimateExtraStoredData(ExtraStoredData) subclasses
    identically against the stub and the real thing.
    """

    def as_dict(self):
        raise NotImplementedError


class _RestoreEntity:
    """Stub of homeassistant.helpers.restore_state.RestoreEntity."""

    async def async_get_last_state(self):
        return None

    async def async_get_last_extra_data(self):
        return None

    @property
    def extra_restore_state_data(self):
        return None


_stub("homeassistant.helpers.restore_state", {
    "RestoreEntity": _RestoreEntity,
    "ExtraStoredData": _ExtraStoredData,
})


class _Store:
    """Minimal stub of homeassistant.helpers.storage.Store.

    HONOURS THE MIGRATION HOOK, because HAIR now ships a migration that
    runs from it. HA calls ``_async_migrate_func`` when the version on
    disk is older than the version the Store was constructed with, and a
    stub that never called it would let a broken migration pass every
    test in the suite.

    Behaviour is unchanged for every existing caller: a store that has
    never been written holds no data and migrates nothing, and anything
    written through ``async_save`` is stamped with the current version,
    so a save/load round trip is the identity it always was. Seed an old
    payload with ``seed_stored`` to exercise a migration.
    """
    def __init__(self, hass, version, key, *, minor_version=1,
                 atomic_writes=False, private=False, encoder=None):
        self._data = None
        self.version = version
        self.minor_version = minor_version
        self.key = key
        self._stored_version = version
        self._stored_minor = minor_version

    def seed_stored(self, data, version=None, minor_version=None):
        """Put a payload on disk as if an older release had written it."""
        self._data = data
        self._stored_version = (
            self.version if version is None else version
        )
        self._stored_minor = (
            self.minor_version if minor_version is None else minor_version
        )

    async def async_load(self):
        if self._data is None:
            return None
        stored = (self._stored_version, self._stored_minor)
        if stored < (self.version, self.minor_version):
            self._data = await self._async_migrate_func(
                self._stored_version, self._stored_minor, self._data
            )
            self._stored_version = self.version
            self._stored_minor = self.minor_version
        return self._data

    async def async_save(self, data):
        self._data = data
        self._stored_version = self.version
        self._stored_minor = self.minor_version

_stub("homeassistant.helpers.storage", {"Store": _Store})

# ---------------------------------------------------------------------------
# homeassistant.const additions (device_trigger.py, Trigger Remotes
# signpost 1) -- CONF_DEVICE_ID/CONF_DOMAIN/CONF_PLATFORM/CONF_TYPE are
# generic device_automation trigger-config keys, not previously needed by
# any other stubbed module. _stub() is additive (setattr per key onto the
# already-created module), so this just extends the block above.
# ---------------------------------------------------------------------------
_stub("homeassistant.const", {
    "CONF_DEVICE_ID": "device_id",
    "CONF_DOMAIN": "domain",
    "CONF_PLATFORM": "platform",
    "CONF_TYPE": "type",
})

# ---------------------------------------------------------------------------
# homeassistant.components.device_automation /
# homeassistant.components.homeassistant.triggers.event /
# homeassistant.helpers.trigger / homeassistant.helpers.typing
#
# device_trigger.py (Trigger Remotes signpost 1) delegates the actual
# listening to HA's own event-trigger platform. Real voluptuous is
# available in this sandbox (see the try/except fallback further down),
# so these are genuine vol.Schema objects -- device_trigger.py's own
# TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend({...}) and the
# TRIGGER_SCHEMA(config) calls in async_validate_trigger_config /
# async_attach_trigger run against real validation instead of a
# passthrough, which is worth having given rename-tolerance correctness
# hinges on the exact dict shape built at attach time.
#
# async_attach_trigger below is a permissive default (returns a MagicMock
# unsubscribe callable). test_device_trigger.py monkeypatches
# `custom_components.hair.device_trigger.event_trigger.async_attach_trigger`
# directly per-test to capture the constructed event_data filter, rather
# than simulating a full working HA event bus -- fake_hass/mock_hass's
# hass.bus.async_listen is a disconnected MagicMock in this suite (see
# tests/conftest.py), not real pub/sub. True end-to-end firing is
# verified on the bench (VM999), not in this sandbox tier.
# ---------------------------------------------------------------------------
import voluptuous as vol  # noqa: E402  -- real package, confirmed available

_device_trigger_base_schema = vol.Schema(
    {
        vol.Required("platform"): "device",
        vol.Required("domain"): str,
        vol.Required("device_id"): str,
    },
    extra=vol.ALLOW_EXTRA,
)
_stub("homeassistant.components.device_automation", {
    "DEVICE_TRIGGER_BASE_SCHEMA": _device_trigger_base_schema,
})

_event_trigger_schema = vol.Schema(
    {
        vol.Required("platform"): "event",
        vol.Required("event_type"): str,
        vol.Optional("event_data"): dict,
    },
    extra=vol.ALLOW_EXTRA,
)


async def _stub_event_async_attach_trigger(
    hass, config, action, trigger_info, *, platform_type="event"
):
    """Permissive default; tests monkeypatch this per-case (see module doc above)."""
    return MagicMock()


_stub("homeassistant.components.homeassistant.triggers.event", {
    "CONF_PLATFORM": "platform",
    "CONF_EVENT_TYPE": "event_type",
    "CONF_EVENT_DATA": "event_data",
    "TRIGGER_SCHEMA": _event_trigger_schema,
    "async_attach_trigger": _stub_event_async_attach_trigger,
})


class _TriggerActionType:
    """Stub of homeassistant.helpers.trigger.TriggerActionType.

    A Callable protocol at runtime; device_trigger.py only uses it as a
    type annotation (from __future__ import annotations makes it a
    string), so the stub never needs to be callable itself.
    """


class _TriggerInfo(dict):
    """Stub of homeassistant.helpers.trigger.TriggerInfo (a TypedDict at
    runtime; same annotation-only usage as _TriggerActionType above)."""


_stub("homeassistant.helpers.trigger", {
    "TriggerActionType": _TriggerActionType,
    "TriggerInfo": _TriggerInfo,
})

_stub("homeassistant.helpers.typing", {"ConfigType": dict})

# ---------------------------------------------------------------------------
# voluptuous (used by websocket_api.py and config_flow.py)
# ---------------------------------------------------------------------------
try:
    import voluptuous  # noqa: F401
except ImportError:
    _vol = _stub("voluptuous", {
        "Any": lambda *a: a,
        "Required": lambda key, **kw: key,
        "Optional": lambda key, **kw: key,
        "Schema": lambda schema: schema,
        "All": lambda *a: a,
        "Range": lambda **kw: kw,
        "Length": lambda **kw: kw,
        "In": lambda vals: vals,
        "Coerce": lambda t: t,
    })


# ---------------------------------------------------------------------------
# The decoder registry, at the end of every run
# ---------------------------------------------------------------------------
def pytest_terminal_summary(terminalreporter):
    """Name the library decoders in use, and any waiting for a decision.

    A CI leg whose library has gained a decoder HAIR has neither adopted
    nor recorded a reason to hold says so here, in the log, without anyone
    reading diagnostics. Written in the terminal summary rather than the
    report header because CI runs with ``-q``, which hides the header.
    ``ADOPTED_UPSTREAM_DECODERS`` and ``HELD_UPSTREAM_DECODERS`` in
    protocol_decode have the rule.
    """
    from custom_components.hair.protocol_decode import (
        registered_protocols,
        undecided_upstream_decoders,
    )

    upstream = [r["protocol"] for r in registered_protocols() if r["source"] == "upstream"]
    waiting = undecided_upstream_decoders()
    terminalreporter.write_line(
        f"HAIR registry: upstream {', '.join(upstream) or 'none'}; "
        f"library decoders waiting for a decision: {', '.join(waiting) or 'none'}"
    )


def _stub_mocks() -> list[MagicMock]:
    """Every mock object the stubs above leave in a homeassistant module.

    They live for the whole session, and a mock keeps a record of every
    call made to it (and to its return value). A radio replay calls the
    entity registry several times per capture, so over a full run those
    records grew to gigabytes per worker.
    """
    from unittest.mock import NonCallableMock

    found: dict[int, MagicMock] = {}
    for name, module in list(sys.modules.items()):
        if not name.startswith("homeassistant"):
            continue
        for value in vars(module).values():
            if isinstance(value, NonCallableMock):
                found[id(value)] = value
    return list(found.values())


_STUB_MOCKS: list[MagicMock] | None = None


@pytest.fixture(autouse=True)
def _forget_stub_calls():
    """Clear the session-wide stub mocks' call records after each test.

    Only the records go: return values and side effects a stub was given
    above stay. A test that needs a stub's calls reads them inside itself.
    """
    yield
    global _STUB_MOCKS
    if _STUB_MOCKS is None:
        _STUB_MOCKS = _stub_mocks()
    for stub in _STUB_MOCKS:
        stub.reset_mock()
