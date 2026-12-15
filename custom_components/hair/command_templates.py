"""Command templates and action options per device type.

Templates are surfaced in the admin panel as dropdown options so users
know what to capture. Action options define the canonical action keys
that entity platforms use to determine which features to expose.
"""
from __future__ import annotations

from .const import CommandCategory, DeviceType
from .models import CommandTemplate

COMMAND_TEMPLATES: dict[DeviceType, list[CommandTemplate]] = {
    DeviceType.MEDIA_PLAYER: [
        CommandTemplate("Power On", CommandCategory.POWER, essential=True),
        CommandTemplate("Power Off", CommandCategory.POWER, essential=True),
        CommandTemplate("Volume Up", CommandCategory.VOLUME, essential=True),
        CommandTemplate("Volume Down", CommandCategory.VOLUME, essential=True),
        CommandTemplate("Mute", CommandCategory.VOLUME, essential=True),
        CommandTemplate("Source/Input", CommandCategory.NAVIGATION, essential=True),
        CommandTemplate("Channel Up", CommandCategory.CHANNEL, essential=False),
        CommandTemplate("Channel Down", CommandCategory.CHANNEL, essential=False),
        CommandTemplate("Up", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Down", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Left", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Right", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Select/OK", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Back/Return", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Guide", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Menu", CommandCategory.NAVIGATION, essential=False),
        CommandTemplate("Play", CommandCategory.MEDIA_CONTROL, essential=False),
        CommandTemplate("Pause", CommandCategory.MEDIA_CONTROL, essential=False),
        CommandTemplate("Stop", CommandCategory.MEDIA_CONTROL, essential=False),
        CommandTemplate("Rewind", CommandCategory.MEDIA_CONTROL, essential=False),
        CommandTemplate("Fast Forward", CommandCategory.MEDIA_CONTROL, essential=False),
    ],
    DeviceType.AC: [
        CommandTemplate("Power On", CommandCategory.POWER, essential=True),
        CommandTemplate("Power Off", CommandCategory.POWER, essential=True),
        CommandTemplate("Mode: Cool", CommandCategory.MODE, essential=True),
        CommandTemplate("Mode: Heat", CommandCategory.MODE, essential=False),
        CommandTemplate("Mode: Fan", CommandCategory.MODE, essential=False),
        CommandTemplate("Mode: Dry", CommandCategory.MODE, essential=False),
        CommandTemplate("Mode: Auto", CommandCategory.MODE, essential=False),
        CommandTemplate("Fan: Low", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Fan: Medium", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Fan: High", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Fan: Auto", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Swing Toggle", CommandCategory.CUSTOM, essential=False),
    ],
    DeviceType.FAN: [
        CommandTemplate("Power", CommandCategory.POWER, essential=True),
        CommandTemplate("Speed Up", CommandCategory.FAN_SPEED, essential=True),
        CommandTemplate("Speed Down", CommandCategory.FAN_SPEED, essential=True),
        # One button that steps round the speeds (GH Discussion #201).
        CommandTemplate("Speed Cycle", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Oscillate", CommandCategory.CUSTOM, essential=False),
        CommandTemplate("Timer", CommandCategory.CUSTOM, essential=False),
        CommandTemplate("Speed 1", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 2", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 3", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 4", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 5", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 6", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 7", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 8", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 9", CommandCategory.FAN_SPEED, essential=False),
        CommandTemplate("Speed 10", CommandCategory.FAN_SPEED, essential=False),
    ],
    DeviceType.LIGHT: [
        CommandTemplate("On", CommandCategory.POWER, essential=True),
        CommandTemplate("Off", CommandCategory.POWER, essential=True),
        CommandTemplate("Brightness Up", CommandCategory.BRIGHTNESS, essential=False),
        CommandTemplate("Brightness Down", CommandCategory.BRIGHTNESS, essential=False),
        CommandTemplate("Color Temp Warmer", CommandCategory.COLOR_TEMP, essential=False),
        CommandTemplate("Color Temp Cooler", CommandCategory.COLOR_TEMP, essential=False),
    ],
    DeviceType.SWITCH: [
        CommandTemplate("On", CommandCategory.POWER, essential=True),
        CommandTemplate("Off", CommandCategory.POWER, essential=True),
    ],
    DeviceType.SCREEN: [
        CommandTemplate("Open", CommandCategory.COVER, essential=True),
        CommandTemplate("Close", CommandCategory.COVER, essential=True),
        CommandTemplate("Stop", CommandCategory.COVER, essential=False),
    ],
    DeviceType.OTHER: [
        CommandTemplate("Power", CommandCategory.POWER, essential=True),
    ],
}


def get_templates_for_device_type(
    device_type: DeviceType | str,
) -> list[CommandTemplate]:
    """Return the templates for ``device_type``."""
    if isinstance(device_type, str):
        try:
            device_type = DeviceType(device_type)
        except ValueError:
            device_type = DeviceType.OTHER
    return list(COMMAND_TEMPLATES.get(device_type, []))


# ---------------------------------------------------------------------------
# Action options: canonical action keys per device type
# ---------------------------------------------------------------------------
# Each entry is (action_key, human_label). The action_key is stored in
# EntityConfig.command_mapping and read by entity platforms to determine
# which HA features to expose.

#: The media player's Named Input pick (GH #377). Not stored in the
#: mapping: the update-mapping door puts the command in ``starred``.
NAMED_INPUT_KEY = "input"

ACTION_OPTIONS: dict[DeviceType, list[tuple[str, str]]] = {
    DeviceType.MEDIA_PLAYER: [
        ("turn_on", "Power On"),
        ("turn_off", "Power Off"),
        ("power_toggle", "Power Toggle"),
        ("volume_up", "Volume Up"),
        ("volume_down", "Volume Down"),
        ("mute", "Mute"),
        ("select_source", "Source/Input"),
        # One input by name (GH #377): the command joins the media
        # player's input list, named as the command is. Kept in the
        # device's ``starred`` list, not in the mapping, so several
        # commands can each be one.
        ("input", "Named Input"),
        ("channel_up", "Channel Up"),
        ("channel_down", "Channel Down"),
        ("navigate_up", "Up"),
        ("navigate_down", "Down"),
        ("navigate_left", "Left"),
        ("navigate_right", "Right"),
        ("navigate_select", "Select/OK"),
        ("navigate_back", "Back/Return"),
        ("guide", "Guide"),
        ("menu", "Menu"),
        ("home", "Home"),
        ("info", "Info"),
        ("play", "Play"),
        ("pause", "Pause"),
        ("stop", "Stop"),
        ("play_pause", "Play/Pause"),
        ("next", "Next"),
        ("previous", "Previous"),
        ("rewind", "Rewind"),
        ("fast_forward", "Fast Forward"),
        ("timer", "Timer"),
    ],
    DeviceType.AC: [
        ("turn_on", "Power On"),
        ("turn_off", "Power Off"),
        ("power_toggle", "Power Toggle"),
        ("mode_cool", "Mode: Cool"),
        ("mode_heat", "Mode: Heat"),
        ("mode_fan_only", "Mode: Fan"),
        ("mode_dry", "Mode: Dry"),
        ("mode_auto", "Mode: Auto"),
        ("fan_low", "Fan: Low"),
        ("fan_medium", "Fan: Medium"),
        ("fan_high", "Fan: High"),
        ("fan_auto", "Fan: Auto"),
        ("swing_toggle", "Swing Toggle"),
        ("swing_on", "Swing On"),
        ("swing_off", "Swing Off"),
        ("timer", "Timer"),
    ],
    DeviceType.FAN: [
        ("turn_on", "Power"),
        ("turn_off", "Power Off"),
        ("power_toggle", "Power Toggle"),
        ("speed_up", "Speed Up"),
        ("speed_down", "Speed Down"),
        ("speed_cycle", "Speed Cycle"),
        ("oscillate", "Oscillate"),
        ("timer", "Timer"),
        # Direction (GH #349): an absolute code each way, or one button
        # that reverses. Flat, as every other fan action is.
        ("direction_forward", "Direction Forward"),
        ("direction_reverse", "Direction Reverse"),
        ("direction_toggle", "Direction Toggle"),
        ("speed_1", "Speed 1"),
        ("speed_2", "Speed 2"),
        ("speed_3", "Speed 3"),
        ("speed_4", "Speed 4"),
        ("speed_5", "Speed 5"),
        ("speed_6", "Speed 6"),
        ("speed_7", "Speed 7"),
        ("speed_8", "Speed 8"),
        ("speed_9", "Speed 9"),
        ("speed_10", "Speed 10"),
        # A remote whose every speed code carries its direction sends
        # these to run the fan in reverse (GH #349).
        ("speed_1_reverse", "Speed 1 (Reverse)"),
        ("speed_2_reverse", "Speed 2 (Reverse)"),
        ("speed_3_reverse", "Speed 3 (Reverse)"),
        ("speed_4_reverse", "Speed 4 (Reverse)"),
        ("speed_5_reverse", "Speed 5 (Reverse)"),
        ("speed_6_reverse", "Speed 6 (Reverse)"),
        ("speed_7_reverse", "Speed 7 (Reverse)"),
        ("speed_8_reverse", "Speed 8 (Reverse)"),
        ("speed_9_reverse", "Speed 9 (Reverse)"),
        ("speed_10_reverse", "Speed 10 (Reverse)"),
    ],
    DeviceType.LIGHT: [
        ("turn_on", "On"),
        ("turn_off", "Off"),
        # One button that switches the light both ways (GH #344). The
        # entity already sends it for on and off, and only when the
        # light is not already where it is wanted.
        ("power_toggle", "Power Toggle"),
        ("brightness_up", "Brightness Up"),
        ("brightness_down", "Brightness Down"),
        ("color_temp_warmer", "Color Temp Warmer"),
        ("color_temp_cooler", "Color Temp Cooler"),
    ],
    DeviceType.SWITCH: [
        ("turn_on", "On"),
        ("turn_off", "Off"),
        ("power_toggle", "Power Toggle"),
    ],
    DeviceType.SCREEN: [
        ("open_cover", "Open"),
        ("close_cover", "Close"),
        ("stop_cover", "Stop"),
    ],
    DeviceType.OTHER: [],
}


# The names remote dashboard cards send through ``remote.send_command``
# for the keys HAIR calls something else. A card's generic IR remote
# sends "up", "center", "volume_mute" and so on; each of these resolves
# to the HAIR action key mapped on the device, so the card works with no
# renaming. Names a card shares with HAIR (menu, guide, fast_forward,
# rewind, channel_up, volume_up, play, pause, stop, home, info) need no
# entry.
REMOTE_KEY_ALIASES: dict[str, str] = {
    "up": "navigate_up",
    "down": "navigate_down",
    "left": "navigate_left",
    "right": "navigate_right",
    "center": "navigate_select",
    "select": "navigate_select",
    "back": "navigate_back",
    "volume_mute": "mute",
    "power": "power_toggle",
    "power_on": "turn_on",
    "power_off": "turn_off",
    "source": "select_source",
    "sleep_timer": "timer",
}

# The icon a command's button entity takes from the action mapped to
# it. A command with no mapped action keeps the button's own icon.
ACTION_ICONS: dict[str, str] = {
    "turn_on": "mdi:power-on",
    "turn_off": "mdi:power-off",
    "power_toggle": "mdi:power",
    "volume_up": "mdi:volume-plus",
    "volume_down": "mdi:volume-minus",
    "mute": "mdi:volume-mute",
    "select_source": "mdi:import",
    "channel_up": "mdi:chevron-double-up",
    "channel_down": "mdi:chevron-double-down",
    "navigate_up": "mdi:chevron-up",
    "navigate_down": "mdi:chevron-down",
    "navigate_left": "mdi:chevron-left",
    "navigate_right": "mdi:chevron-right",
    "navigate_select": "mdi:checkbox-blank-circle-outline",
    "navigate_back": "mdi:arrow-u-left-top",
    "guide": "mdi:television-guide",
    "menu": "mdi:menu",
    "home": "mdi:home",
    "info": "mdi:information-outline",
    "play": "mdi:play",
    "pause": "mdi:pause",
    "stop": "mdi:stop",
    "play_pause": "mdi:play-pause",
    "next": "mdi:skip-next",
    "previous": "mdi:skip-previous",
    "rewind": "mdi:rewind",
    "fast_forward": "mdi:fast-forward",
    "timer": "mdi:timer-outline",
}


def get_action_options(
    device_type: DeviceType | str,
) -> list[dict[str, str]]:
    """Return the action options for a device type as dicts."""
    if isinstance(device_type, str):
        try:
            device_type = DeviceType(device_type)
        except ValueError:
            return []
    return [
        {"key": key, "label": label}
        for key, label in ACTION_OPTIONS.get(device_type, [])
    ]
