"""Auto-map knows the button names other code sets give the same buttons.

Imported code sets name their buttons their own way: one family writes
"Power Toggle", "Direction Up" and "Select", another (in capitals,
title-cased on import) "Cursor Up" and "Menu Main". Each name below maps
to an action key HAIR already has; a name that could mean more than one
button is left out. Every name that mapped before maps the same way.
"""
from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.hair.command_templates import ACTION_OPTIONS
from custom_components.hair.const import DeviceType
from custom_components.hair.device_manager import (
    AUTO_MAP_RULES,
    DeviceManager,
    _compact,
    auto_map_feature,
)
from custom_components.hair.models import IRCommand, IRDevice
from custom_components.hair.remote_state import FILL_NAMES, plan_fill
from custom_components.hair.vocabulary import _build, localized_auto_map
from custom_components.hair.wig_adapters import convert

from .test_remote_state import _remote, _trigger

FIXTURES = Path(__file__).parent / "fixtures" / "adapters"

# The table before this round, verbatim. Every entry must still map the
# same way.
PINNED_BEFORE = {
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
    "swing toggle": "swing_toggle",
    "timer": "timer",
    "on": "turn_on",
    "off": "turn_off",
    "brightness up": "brightness_up",
    "brightness down": "brightness_down",
    "color temp warmer": "color_temp_warmer",
    "color temp cooler": "color_temp_cooler",
    "open": "open_cover",
    "close": "close_cover",
    "guide": "guide",
    "menu": "menu",
    "play": "play",
    "pause": "pause",
    "rewind": "rewind",
    "fast forward": "fast_forward",
}

NEW = {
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
    "input next": "select_source",
    "mute toggle": "mute",
    "vol up": "volume_up",
    "vol down": "volume_down",
    "volume +": "volume_up",
    "volume -": "volume_down",
    "stop": "stop",
    "fan speed up": "speed_up",
    "fan speed down": "speed_down",
    "oscillation": "oscillate",
}

# Considered and left out: no key, or more than one button.
# Fan direction (GH #349): the new action labels, so every locale's
# rendering of them maps too.
DIRECTION_349 = {
    "direction forward": "direction_forward",
    "direction reverse": "direction_reverse",
    "direction toggle": "direction_toggle",
    **{f"speed {i} (reverse)": f"speed_{i}_reverse" for i in range(1, 11)},
}

# Left out of the shared table, but read on a fan, where they can only
# mean direction (GH #349). On every other type they still map nothing.
FAN_ONLY = {"forward": "direction_forward", "reverse": "direction_toggle"}

# The Play/Pause, Next and Previous keys: "Play/Pause" was left out while
# it could only have meant Play or Pause. It now has a key of its own.
MEDIA_KEYS = {
    "play/pause": "play_pause",
    "play pause": "play_pause",
    "next": "next",
    "previous": "previous",
    "prev": "previous",
}

# Swing on a flat AC: the code each way, beside Swing Toggle.
SWING = {"swing on": "swing_on", "swing off": "swing_off"}

# Wider names: other code sets' spellings, read after folding, and the
# Home, Info and Timer keys a media player now has.
WIDER = {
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

LEFT_OUT = [
    "exit", "enter", "setup", "channel prev",
    "previous channel", "input hdmi 1", "input tv", "input select",
    "standby", "forward", "reverse", "skip", "fan speed",
    "fan", "speed", "swing", "rotate", "dimmer", "dim", "bright", "light",
    "open/close", "eject", "sleep", "arrow enter", "digit 1", "1",
]

ALL_TYPES = [
    DeviceType.MEDIA_PLAYER, DeviceType.AC, DeviceType.FAN,
    DeviceType.LIGHT, DeviceType.SWITCH, DeviceType.SCREEN, DeviceType.OTHER,
]


def _types_offering(key: str) -> list[DeviceType]:
    return [t for t in ALL_TYPES if key in {k for k, _ in ACTION_OPTIONS[t]}]


def _map(device_type, names):
    """A Device of this type gets these commands, each auto-mapped."""
    device = IRDevice(name="Test", device_type=device_type)
    manager = DeviceManager.__new__(DeviceManager)
    for name in names:
        command = IRCommand(name=name)
        device.add_command(command)
        manager._auto_map_command(device, command)
    return device.entity_config.command_mapping


class TestTable:
    def test_existing_entries_are_unchanged(self):
        for name, key in PINNED_BEFORE.items():
            assert AUTO_MAP_RULES[name] == key, name

    def test_the_table_is_exactly_the_old_one_plus_the_new_names(self):
        assert AUTO_MAP_RULES == {
            **PINNED_BEFORE, **NEW, **DIRECTION_349, **MEDIA_KEYS, **SWING,
            **WIDER,
        }
        assert not set(SWING) & (
            set(NEW) | set(PINNED_BEFORE) | set(DIRECTION_349) | set(MEDIA_KEYS)
        )
        assert not set(WIDER) & (
            set(NEW) | set(PINNED_BEFORE) | set(DIRECTION_349) | set(MEDIA_KEYS)
            | set(SWING)
        )
        assert not set(MEDIA_KEYS) & (set(NEW) | set(PINNED_BEFORE) | set(DIRECTION_349))
        assert not set(NEW) & set(PINNED_BEFORE)
        assert not set(DIRECTION_349) & (set(NEW) | set(PINNED_BEFORE))

    def test_every_new_key_is_an_action_some_type_offers(self):
        for name, key in {**NEW, **SWING, **WIDER}.items():
            assert _types_offering(key), (name, key)

    def test_names_are_casefolded(self):
        for name in {**NEW, **SWING, **WIDER}:
            assert name == name.casefold()

    def test_no_two_names_fold_to_one_with_different_keys(self):
        keys: dict[str, set[str]] = {}
        for name, key in AUTO_MAP_RULES.items():
            keys.setdefault(_compact(name), set()).add(key)
        assert {c: k for c, k in keys.items() if len(k) > 1} == {}


class TestNewNames:
    @pytest.mark.parametrize("name,key", sorted(NEW.items()))
    def test_maps_on_every_type_that_offers_the_key(self, name, key):
        for device_type in _types_offering(key):
            for spelling in (name, name.title(), name.upper()):
                assert auto_map_feature(spelling, device_type) == key
                assert _map(device_type, [spelling]) == {key: spelling}

    @pytest.mark.parametrize("name", LEFT_OUT)
    def test_left_out_names_stay_unmapped(self, name):
        for device_type in ALL_TYPES:
            if device_type == DeviceType.FAN and name in FAN_ONLY:
                assert auto_map_feature(name, device_type) == FAN_ONLY[name]
                continue
            assert auto_map_feature(name, device_type) is None, name

    def test_a_bare_speed_stays_unmapped(self):
        assert auto_map_feature("Speed", DeviceType.FAN) is None
        assert auto_map_feature("Fan Speed", DeviceType.FAN) is None


class TestWiderNames:
    @pytest.mark.parametrize("name,key", sorted(WIDER.items()))
    def test_maps_on_every_type_that_offers_the_key(self, name, key):
        for device_type in _types_offering(key):
            assert auto_map_feature(name, device_type) == key
            assert auto_map_feature(name.upper(), device_type) == key

    @pytest.mark.parametrize("name,key", [
        # Spacing, underscores and hyphens.
        ("Volume Up ", "volume_up"),
        ("  Mute", "mute"),
        ("VOLUME_UP", "volume_up"),
        ("Volume  Up", "volume_up"),
        ("Fast-Forward", "fast_forward"),
        ("FastForward", "fast_forward"),
        ("Play_Pause", "play_pause"),
        ("PlayPause", "play_pause"),
        # A trailing + or - is up or down.
        ("Vol+", "volume_up"),
        ("Vol -", "volume_down"),
        ("Ch+", "channel_up"),
        ("CHANNEL -", "channel_down"),
        ("Channel +", "channel_up"),
        # Arrow runs.
        ("FF>>>", "fast_forward"),
        ("REW <<<", "rewind"),
        ("Skip >>", "next"),
        ("SCAN<<", "rewind"),
        # Flipper.
        ("Vol_up", "volume_up"),
        ("Vol_dn", "volume_down"),
        ("Ch_next", "channel_up"),
        # LIRC.
        ("KEY_VOLUMEUP", "volume_up"),
        ("KEY_POWER", "power_toggle"),
        ("KEY_MUTE", "mute"),
        ("KEY_PLAYPAUSE", "play_pause"),
        ("KEY_CHANNELDOWN", "channel_down"),
        ("KEY_HOME", "home"),
        # A device prefix.
        ("tv-vol+", "volume_up"),
        ("tv-mute", "mute"),
        ("tv-cursor_step_left", "navigate_left"),
    ])
    def test_folded_names_on_a_media_player(self, name, key):
        assert auto_map_feature(name, DeviceType.MEDIA_PLAYER) == key

    @pytest.mark.parametrize("name", [
        "-", "+", "-/--", "1-", "KEY_", "tv-", "key_1", "Temp+", "Search +",
        "Scan +", "Channel Previous", "Track", "Skip", "Sleep",
    ])
    def test_still_unmapped(self, name):
        assert auto_map_feature(name, DeviceType.MEDIA_PLAYER) is None

    def test_a_fan_reads_folded_speed_names(self):
        assert auto_map_feature("Speed_Dn", DeviceType.FAN) == "speed_down"
        assert auto_map_feature("Speed +", DeviceType.FAN) == "speed_up"
        assert auto_map_feature("Speed_3", DeviceType.FAN) == "speed_3"
        assert auto_map_feature("Winter_Speed_2", DeviceType.FAN) == "speed_2_reverse"

    def test_an_ac_reads_folded_temperatures(self):
        assert auto_map_feature("Temp_24", DeviceType.AC) == "temp_24"
        assert auto_map_feature(" Temp 22 ", DeviceType.AC) == "temp_22"
        assert auto_map_feature("Temp 24", DeviceType.MEDIA_PLAYER) is None

    def test_a_localized_name_with_a_trailing_space(self):
        assert auto_map_feature("Lautstärke + ", DeviceType.MEDIA_PLAYER) == (
            auto_map_feature("Lautstärke +", DeviceType.MEDIA_PLAYER)
        )


class TestTypeFilter:
    """A name maps only to a key its type offers. Before this, a TV
    stored "Speed 3" as ``speed_3``, which nothing on it reads."""

    @pytest.mark.parametrize("device_type,name", [
        (DeviceType.MEDIA_PLAYER, "Speed 3"),
        (DeviceType.MEDIA_PLAYER, "Oscillate"),
        (DeviceType.MEDIA_PLAYER, "Mode: Cool"),
        (DeviceType.MEDIA_PLAYER, "Brightness Up"),
        (DeviceType.MEDIA_PLAYER, "Swing On"),
        (DeviceType.FAN, "Volume Up"),
        (DeviceType.FAN, "Up"),
        (DeviceType.AC, "Play"),
        (DeviceType.AC, "Speed Up"),
        (DeviceType.LIGHT, "Mute"),
        (DeviceType.SWITCH, "Brightness Up"),
        (DeviceType.SCREEN, "Volume Up"),
    ])
    def test_a_key_the_type_does_not_offer_is_not_stored(self, device_type, name):
        assert auto_map_feature(name, device_type) is None
        assert _map(device_type, [name]) == {}

    def test_every_type_stores_only_keys_it_offers(self):
        for device_type in ALL_TYPES:
            offered = {k for k, _ in ACTION_OPTIONS[device_type]}
            if not offered:
                continue
            for name in AUTO_MAP_RULES:
                key = auto_map_feature(name, device_type)
                assert key is None or key in offered, (device_type, name, key)

    def test_a_type_with_no_list_keeps_every_key(self):
        assert auto_map_feature("Speed 3", DeviceType.OTHER) == "speed_3"
        assert auto_map_feature("Volume Up", None) == "volume_up"

    def test_a_screen_still_gets_its_own_stop(self):
        assert auto_map_feature("Stop", DeviceType.SCREEN) == "stop_cover"
        assert auto_map_feature("Up", DeviceType.SCREEN) == "open_cover"


# What the irdb census maps on a media player (TestIrdbCensus).
CENSUS_MAPPED = {
    "BACK": "navigate_back",
    "CHANNEL +": "channel_up",
    "CHANNEL -": "channel_down",
    "CHANNEL DOWN": "channel_down",
    "CHANNEL UP": "channel_up",
    "CURSOR DOWN": "navigate_down",
    "CURSOR ENTER": "navigate_select",
    "CURSOR ENTER/SELECT": "navigate_select",
    "CURSOR LEFT": "navigate_left",
    "CURSOR RIGHT": "navigate_right",
    "CURSOR UP": "navigate_up",
    "FF>>>": "fast_forward",
    "GUIDE": "guide",
    "HOME": "home",
    "INFO": "info",
    "INFO / RECALL": "info",
    "INFO/DISPLAY": "info",
    "INPUT SCROLL": "select_source",
    "INPUT SELECT/SCROLL": "select_source",
    "MENU": "menu",
    "MUTE": "mute",
    "OK": "navigate_select",
    "PAUSE": "pause",
    "PLAY": "play",
    "POWER": "power_toggle",
    "POWER OFF": "turn_off",
    "POWER ON": "turn_on",
    "POWER ON/OFF": "power_toggle",
    "POWER TOGGLE": "power_toggle",
    "RETURN": "navigate_back",
    "REW <<<": "rewind",
    "REWIND": "rewind",
    "SCAN BACK": "rewind",
    "SCAN FORWARD": "fast_forward",
    "SCAN<<": "rewind",
    "SCAN>>": "fast_forward",
    "SKIP <<": "previous",
    "SKIP >>": "next",
    "STOP": "stop",
    "TIMER": "timer",
    "TRACK +": "next",
    "TRACK -": "previous",
    "TRACK <<": "previous",
    "TRACK >>": "next",
    "TRACK BACK": "previous",
    "TRACK FORWARD": "next",
    "VOLUME DOWN": "volume_down",
    "VOLUME MUTE TOGGLE": "mute",
    "VOLUME UP": "volume_up",
    "tv-channel/program+": "channel_up",
    "tv-channel/program-": "channel_down",
    "tv-cursor_step_down": "navigate_down",
    "tv-cursor_step_left": "navigate_left",
    "tv-cursor_step_right": "navigate_right",
    "tv-cursor_step_up": "navigate_up",
    "tv-info": "info",
    "tv-mute": "mute",
    "tv-pause": "pause",
    "tv-play": "play",
    "tv-stop": "stop",
    "tv-vol+": "volume_up",
    "tv-vol-": "volume_down",
}


class TestIrdbCensus:
    """Every distinct function name in five irdb code sets (an LG
    Blu-ray, a Sony TV, a Panasonic TV, a JVC D-VHS and a Philips), read
    as a media player. Before this change 26 of the 313 mapped. The rest
    are mostly digits, colour keys, picture-in-picture and teletext,
    which have no key."""

    def _names(self) -> list[str]:
        path = Path(__file__).parent / "fixtures" / "automap" / "irdb_function_names.txt"
        text = path.read_text(encoding="utf-8")
        return [line for line in text.splitlines() if line and not line.startswith("#")]

    def test_the_census_reads_313_names(self):
        assert len(self._names()) == 313

    def test_what_maps_on_a_media_player(self):
        mapped = {
            name: key
            for name in self._names()
            if (key := auto_map_feature(name, DeviceType.MEDIA_PLAYER))
        }
        assert mapped == CENSUS_MAPPED


class TestBenchImports:
    """The three import fixtures, made into a Device the way Make HAIR
    Device does: each signal's alias becomes a command, auto-mapped."""

    def _mapped(self, fixture, device_type=DeviceType.MEDIA_PLAYER):
        result = convert((FIXTURES / fixture).read_text(), fixture)
        wigs = result.wigs or ([result.wig] if result.wig else [])
        assert len(wigs) == 1
        names = [signal.alias for signal in wigs[0].signals]
        return _map(device_type, names)

    def test_harmony(self):
        assert self._mapped("harmony_device_with_commands_fixture_audio_fa-2100.json") == {
            "power_toggle": "Power Toggle",
            "mute": "Mute",
            "volume_up": "Volume Up",
            "volume_down": "Volume Down",
        }

    def test_global_cache(self):
        assert self._mapped("globalcache_codeset.csv") == {
            "power_toggle": "Power",
            "volume_up": "Volume Up",
            "volume_down": "Volume Down",
            "mute": "Mute",
            "channel_up": "Channel Up",
            "channel_down": "Channel Down",
            "guide": "Guide",
            "menu": "Menu Main",
        }

    def test_tasmota(self):
        assert self._mapped("tasmota_codes.txt") == {
            "power_toggle": "Power",
            "volume_up": "Volume Up",
            "volume_down": "Volume Down",
            "mute": "Mute",
            "select_source": "Input",
            "menu": "Menu",
            "guide": "Guide",
        }


class TestTypedRemote:
    def test_the_fill_by_names_picks_up_new_names(self):
        triggers = [
            _trigger("t1", "Power Toggle"),
            _trigger("t2", "Stop"),
            _trigger("t3", "Vol Up"),
            _trigger("t4", "Direction Up"),
        ]
        store = MagicMock()
        store.get_triggers_for_remote = MagicMock(return_value=triggers)
        store.get_device = MagicMock(return_value=None)
        plan = plan_fill(store, _remote(None), DeviceType.MEDIA_PLAYER)
        assert plan.source == FILL_NAMES
        # Direction Up maps on a Device, but a Remote tracks only what
        # its entity can follow from presses alone.
        assert plan.mapping == {
            "power_toggle": "t1", "stop": "t2", "volume_up": "t3",
        }


class TestLocalizedTable:
    def test_no_collisions(self, caplog):
        caplog.set_level(logging.INFO, logger="custom_components.hair.vocabulary")
        table = _build(dict(AUTO_MAP_RULES))
        assert not [r for r in caplog.records if "collision" in r.getMessage()]
        # English always wins: no localized synonym points a new name
        # at a different key.
        for name, key in NEW.items():
            assert table.get(name, key) == key

    def test_translations_join_for_names_with_a_vocab_label(self):
        table = localized_auto_map(AUTO_MAP_RULES)
        assert table["ein/aus"] == "power_toggle"
        assert table["stopp"] == "stop"


class TestAScreensOwnActions:
    def test_a_screens_stop_is_the_covers_stop(self):
        """GH #313. One key per name in the shared table: Stop is ``stop``,
        the media player's. On a screen it is translated to ``stop_cover``
        after the lookup, so every key a screen gets is one it offers."""
        mapping = _map(DeviceType.SCREEN, ["Open", "Close", "Stop"])
        assert mapping == {
            "open_cover": "Open", "close_cover": "Close", "stop_cover": "Stop",
        }
        offered = {k for k, _ in ACTION_OPTIONS[DeviceType.SCREEN]}
        assert set(mapping) <= offered

    def test_a_media_players_stop_is_unchanged(self):
        assert _map(DeviceType.MEDIA_PLAYER, ["Stop"]) == {"stop": "Stop"}
