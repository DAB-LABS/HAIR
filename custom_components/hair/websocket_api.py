"""WebSocket API for HAIR frontend communication."""
from __future__ import annotations

import functools
import logging
import time
import uuid
from types import SimpleNamespace
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

from . import pluck
from .command_templates import (
    NAMED_INPUT_KEY,
    get_action_options,
    get_templates_for_device_type,
)
from .const import (
    AFTER_OFF_GAP_MS_MAX,
    AFTER_OFF_GAP_MS_MIN,
    DEFAULT_CARRIER_FREQUENCY,
    DOMAIN,
    EVENT_SIGNAL_UPDATED,
    FITTING_LISTEN_TIMEOUT_S,
    MAX_DITTO_COUNT,
    MAX_SEND_COUNT,
    MEDIUM_IR,
    MEDIUM_RF,
    MIRROR_DEVICE_FP,
    PIN_MODE_EXCEPT_POWER,
    PIN_MODE_TRACK,
    PIN_MODES,
    RF_PROTOCOL,
    RF_ROLLING_SEED,
    RF_ROLLING_SEED_MESSAGE,
    RF_SOFTWARE_WINDOW_MAX_S,
    RF_SOFTWARE_WINDOW_MIN_S,
    ROLLING_SUSPECTED,
    SEND_AIR_TIME_MAX_MS,
    SEND_SPACING_MAX_MS,
    SEND_SPACING_MIN_MS,
    WS_PREFIX,
    CommandSource,
    DeviceType,
)
from .device_manager import DeviceManager, SendRefusedError
from .device_registry_compat import device_by_identifier, hair_config_entry_id
from .emitters import (
    EMITTER_WRONG_MEDIUM,
    emitter_medium,
    emitters_error,
    of_medium,
    transmitter_items,
)
from .frequency_standards import IR_CARRIER_STANDARDS_HZ
from .identity import (
    SignalIdentity,
    canonical_fingerprint,
)
from .models import (
    COVER_DEVICE_CLASSES,
    FAN_SPEED_STEPS_MAX,
    FAN_SPEED_STEPS_MIN,
    ON_OFF_DOMAINS,
    SPEED_CYCLE_TURN_ON_CHOICES,
    IRCommand,
    IRDevice,
    IRTrigger,
    TriggerRemote,
    band_mhz,
    copy_rf_signal,
    is_group,
    is_on_off_entity,
    is_rf,
    max_power_settle_s,
    valid_after_off_gap_ms,
    valid_fan_speed_steps,
)
from .paste_medium import MEDIUM_EITHER, medium_of, timings_guess
from .pasted_code import (
    CARRIER_NOTE,
    coerce_pasted_code,
)
from .pronto_validator import validate_pronto
from .receiver_discovery import list_receiver_hardware
from .receiver_scope import receivers_gone
from .receiver_window import (
    CaptureDeviceError,
    ReceiverArmError,
    arm_for,
    async_set_listening,
    capture_receivers,
    set_choice,
)
from .rf_send import rolling_row
from .signal_monitor import SignalMonitor
from .signal_store import SignalStore, unnamed_row
from .trigger_manager import TriggerManager
from .wig_format import VERDICTS

_LOGGER = logging.getLogger(__name__)


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all WebSocket commands.

    Idempotent -- registering the same command twice is harmless because
    we guard with a hass.data flag.
    """
    if hass.data.get(f"{DOMAIN}_ws_registered"):
        return
    hass.data[f"{DOMAIN}_ws_registered"] = True

    websocket_api.async_register_command(hass, ws_get_devices)
    websocket_api.async_register_command(hass, ws_get_device)
    websocket_api.async_register_command(hass, ws_create_device)
    websocket_api.async_register_command(hass, ws_update_device)
    websocket_api.async_register_command(hass, ws_delete_device)
    websocket_api.async_register_command(hass, ws_duplicate_device)
    websocket_api.async_register_command(hass, ws_delete_command)
    websocket_api.async_register_command(hass, ws_command_update)
    websocket_api.async_register_command(hass, ws_send_spacing_info)
    websocket_api.async_register_command(hass, ws_set_command_tx_force_raw)
    websocket_api.async_register_command(hass, ws_reorder_commands)
    websocket_api.async_register_command(hass, ws_reorder_devices)
    websocket_api.async_register_command(hass, ws_send_command)
    websocket_api.async_register_command(hass, ws_group_create)
    websocket_api.async_register_command(hass, ws_group_set_steps)
    websocket_api.async_register_command(hass, ws_group_candidates)
    websocket_api.async_register_command(hass, ws_group_used_by)
    websocket_api.async_register_command(hass, ws_get_command_templates)
    websocket_api.async_register_command(hass, ws_receiver_hardware)
    websocket_api.async_register_command(hass, ws_get_receivers)
    websocket_api.async_register_command(hass, ws_capture_receivers)
    websocket_api.async_register_command(hass, ws_set_hold_for)
    websocket_api.async_register_command(hass, ws_receiver_listen)
    websocket_api.async_register_command(hass, ws_receiver_window_prefs)
    websocket_api.async_register_command(hass, ws_hardware_facts)
    websocket_api.async_register_command(hass, ws_rf_transmitters)
    websocket_api.async_register_command(hass, ws_rf_validate)
    websocket_api.async_register_command(hass, ws_rf_receiver_tuning)
    websocket_api.async_register_command(hass, ws_rf_receiver_tune)
    websocket_api.async_register_command(hass, ws_unknown_signal_edit_rf)
    websocket_api.async_register_command(hass, ws_rf_subscribe)
    websocket_api.async_register_command(hass, ws_set_capture_switch)
    websocket_api.async_register_command(hass, ws_get_sniffer_status)

    # Matrix device detail (Cold Cuts second half)
    websocket_api.async_register_command(hass, ws_device_matrix_cells)
    websocket_api.async_register_command(hass, ws_device_matrix_send)
    websocket_api.async_register_command(hass, ws_device_matrix_command)
    websocket_api.async_register_command(hass, ws_device_matrix_thin)
    # The hear side of the same lattice (signpost 4, Track M)
    websocket_api.async_register_command(hass, ws_trigger_remote_matrix_cells)
    websocket_api.async_register_command(hass, ws_trigger_remote_matrix_cell)

    # Signal Monitor (unknown devices)
    websocket_api.async_register_command(hass, ws_get_unknown_devices)
    websocket_api.async_register_command(hass, ws_get_unknown_device)
    websocket_api.async_register_command(hass, ws_mirror_heard)
    websocket_api.async_register_command(hass, ws_mirror_presses)
    websocket_api.async_register_command(hass, ws_dismiss_unknown)
    websocket_api.async_register_command(hass, ws_undismiss_unknown)
    websocket_api.async_register_command(hass, ws_assign_signal)
    websocket_api.async_register_command(hass, ws_assign_new_device)
    websocket_api.async_register_command(hass, ws_delete_signal)
    websocket_api.async_register_command(hass, ws_test_signal)
    websocket_api.async_register_command(hass, ws_rename_unknown)
    websocket_api.async_register_command(hass, ws_clear_unknowns)
    websocket_api.async_register_command(hass, ws_set_signal_alias)
    websocket_api.async_register_command(hass, ws_reorder_unknown_devices)
    websocket_api.async_register_command(hass, ws_reorder_unknown_signals)

    # Clips (manual remotes / signals)
    websocket_api.async_register_command(hass, ws_clip_create_remote)
    websocket_api.async_register_command(hass, ws_pluck_list_vendors)
    websocket_api.async_register_command(hass, ws_pluck_run)
    websocket_api.async_register_command(hass, ws_pluck_create_blaster)
    websocket_api.async_register_command(hass, ws_pluck_create_signal)
    websocket_api.async_register_command(hass, ws_pluck_delete_blaster)
    websocket_api.async_register_command(hass, ws_pluck_stores_list)
    websocket_api.async_register_command(hass, ws_pluck_stores_import)
    websocket_api.async_register_command(hass, ws_pluck_stores_forget)
    websocket_api.async_register_command(hass, ws_clip_create_signal)
    websocket_api.async_register_command(hass, ws_signal_set_tx_force_raw)
    websocket_api.async_register_command(hass, ws_unknown_signal_edit_pronto)
    websocket_api.async_register_command(hass, ws_unknown_signal_snap_preview)
    websocket_api.async_register_command(hass, ws_clip_validate_pronto)
    websocket_api.async_register_command(hass, ws_clip_delete_remote)
    websocket_api.async_register_command(hass, ws_delete_sniffed_remote)

    # Code database picker (Add Remote)
    websocket_api.async_register_command(hass, ws_codes_get_brands)
    websocket_api.async_register_command(hass, ws_codes_import_remote)

    # Wigs (the closet)
    websocket_api.async_register_command(hass, ws_wigs_list)
    websocket_api.async_register_command(hass, ws_wigs_upload)
    websocket_api.async_register_command(hass, ws_wigs_delete)
    websocket_api.async_register_command(hass, ws_wigs_supersede)
    websocket_api.async_register_command(hass, ws_wigs_get)
    websocket_api.async_register_command(hass, ws_wigs_kinds)
    websocket_api.async_register_command(hass, ws_wigs_claims)
    websocket_api.async_register_command(hass, ws_wigs_update)
    websocket_api.async_register_command(hass, ws_command_listen)
    websocket_api.async_register_command(hass, ws_wigs_save_plan)
    websocket_api.async_register_command(hass, ws_wigs_save)
    websocket_api.async_register_command(hass, ws_wigs_comb)
    # Add Popups signpost 2, Track 3: Closet-tab signal identities
    # for the Add Trigger Remote dialog's seeding loop.
    websocket_api.async_register_command(hass, ws_wig_signals)

    # Fitting (Perfect Fit)
    websocket_api.async_register_command(hass, ws_wig_make_device)
    websocket_api.async_register_command(hass, ws_trigger_remote_make_device)
    websocket_api.async_register_command(hass, ws_wig_snapshot)
    websocket_api.async_register_command(hass, ws_wig_render)

    # Action mapping
    websocket_api.async_register_command(hass, ws_get_action_options)
    websocket_api.async_register_command(hass, ws_update_mapping)
    websocket_api.async_register_command(hass, ws_device_star)
    websocket_api.async_register_command(hass, ws_device_tangles)
    websocket_api.async_register_command(hass, ws_tangle_pre_read)
    websocket_api.async_register_command(hass, ws_tangle_test_send)
    websocket_api.async_register_command(hass, ws_tangle_listen)
    websocket_api.async_register_command(hass, ws_tangle_apply)
    websocket_api.async_register_command(hass, ws_tangle_revert)
    websocket_api.async_register_command(hass, ws_tangle_plan)
    websocket_api.async_register_command(hass, ws_tangle_apply_batch)
    websocket_api.async_register_command(hass, ws_tangle_revert_run)
    websocket_api.async_register_command(hass, ws_tangle_keep)

    # Triggers
    websocket_api.async_register_command(hass, ws_get_triggers)
    websocket_api.async_register_command(hass, ws_create_trigger)
    websocket_api.async_register_command(hass, ws_update_trigger)
    websocket_api.async_register_command(hass, ws_delete_trigger)
    websocket_api.async_register_command(hass, ws_subscribe_triggers)
    websocket_api.async_register_command(hass, ws_subscribe_candy)
    websocket_api.async_register_command(hass, ws_reorder_triggers)
    websocket_api.async_register_command(hass, ws_get_trigger_drawer)
    websocket_api.async_register_command(hass, ws_rename_trigger_drawer)

    # Trigger Remotes (Add Popups signpost 2, Track 1B-B2/B3)
    websocket_api.async_register_command(hass, ws_list_trigger_remotes)
    websocket_api.async_register_command(hass, ws_set_trigger_remote_cover_class)
    websocket_api.async_register_command(hass, ws_reorder_trigger_remotes)
    websocket_api.async_register_command(hass, ws_create_trigger_remote)
    websocket_api.async_register_command(hass, ws_wig_make_remote)
    websocket_api.async_register_command(hass, ws_device_make_remote)
    websocket_api.async_register_command(hass, ws_rename_trigger_remote)
    websocket_api.async_register_command(hass, ws_delete_trigger_remote)
    websocket_api.async_register_command(hass, ws_duplicate_trigger_remote)
    websocket_api.async_register_command(hass, ws_pin_trigger_remote_device)
    websocket_api.async_register_command(hass, ws_unpin_trigger_remote_device)
    websocket_api.async_register_command(hass, ws_set_pin_mode)
    websocket_api.async_register_command(hass, ws_set_trigger_remote_receiver_scope)
    # Typed Remotes (heard state, round 2a).
    websocket_api.async_register_command(hass, ws_set_trigger_remote_type)
    websocket_api.async_register_command(hass, ws_set_trigger_remote_power)
    websocket_api.async_register_command(hass, ws_update_trigger_remote_mapping)
    websocket_api.async_register_command(hass, ws_rolling_pairs)
    websocket_api.async_register_command(hass, ws_rolling_pair_clear)
    websocket_api.async_register_command(hass, ws_rolling_pair_forget)
    websocket_api.async_register_command(hass, ws_rolling_learn_start)
    websocket_api.async_register_command(hass, ws_rolling_learn_status)
    websocket_api.async_register_command(hass, ws_rolling_learn_cancel)
    websocket_api.async_register_command(hass, ws_rolling_remote_info)
    websocket_api.async_register_command(hass, ws_rf_recognize_start)
    websocket_api.async_register_command(hass, ws_rf_recognize_next)
    websocket_api.async_register_command(hass, ws_rf_recognize_cancel)
    websocket_api.async_register_command(hass, ws_rf_recognize_state)
    websocket_api.async_register_command(hass, ws_rf_notice_dismiss)


def _get_first_entry_data(hass: HomeAssistant) -> dict[str, Any] | None:
    """Return the first entry's hass.data for HAIR.

    HAIR is a hub integration with at most one entry per HA instance.
    """
    entries = hass.data.get(DOMAIN, {})
    for value in entries.values():
        if isinstance(value, dict) and "device_manager" in value:
            return value
    return None


def _ha_device_id(hass: HomeAssistant, device: IRDevice) -> str | None:
    """Resolve this IR device's HA device-registry id, if it has one.

    Feeds the exit-to-entity link (docs/internal/plans/exit-to-entity-
    link.md): the frontend renders no glyph at all when this is None,
    since there is nowhere in HA to send the user. Same identifier
    tuple every entity platform's own device_info already registers
    under -- (DOMAIN, device.id), see e.g. switch.py's device_info.
    """
    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, device.id), hair_config_entry_id(hass)
    )
    return ha_device.id if ha_device is not None else None


def _device_summary(device: IRDevice, hass: HomeAssistant) -> dict[str, Any]:
    return {
        "id": device.id,
        "name": device.name,
        "device_type": str(device.device_type),
        "manufacturer": device.manufacturer,
        "model": device.model,
        "emitter_entity_ids": list(device.emitter_entity_ids),
        "power_sensor_entity_id": device.power_sensor_entity_id,
        "power_off_below_w": device.power_off_below_w,
        "power_on_above_w": device.power_on_above_w,
        # The stored value, None included: the panel shows the default
        # for None, and a save of an untouched dialog sends None back
        # so the device keeps following the default.
        "power_settle_s": device.power_settle_s,
        "temperature_sensor_entity_id": device.temperature_sensor_entity_id,
        "humidity_sensor_entity_id": device.humidity_sensor_entity_id,
        "command_count": len(device.commands),
        # The protocol glyphs on the Devices tab's card (RF hear round 1).
        "media": _media(device.commands, matrix=device.climate_matrix),
        "created_at": device.created_at,
        "updated_at": device.updated_at,
        "ha_device_id": _ha_device_id(hass, device),
    }


def _media(rows: Any, *, matrix: bool = False) -> list[str]:
    """Which media a device's commands or a remote's triggers use.

    Infrared first, the order the card draws the glyphs in. A climate
    matrix counts as infrared: its codes live in the matrix, not in the
    flat rows, and a matrix only ever holds infrared codes (fix round 1,
    item 13: matrix ACs made from wigs drew no glyph). Empty when there
    is nothing to go on: the card then draws no glyph.
    """

    present = {
        getattr(row, "medium", MEDIUM_IR) or MEDIUM_IR
        for row in rows if not is_group(row)
    }
    if matrix:
        present.add(MEDIUM_IR)
    return [m for m in (MEDIUM_IR, MEDIUM_RF) if m in present]


def _augment_groups(hass: HomeAssistant, device: IRDevice, rows: Any) -> None:
    """Give each grouped command its resolved steps (``group``): names
    as they are now, missing steps marked, devices touched, run time."""
    from .grouped import group_payload

    data = _get_first_entry_data(hass)
    manager = data.get("device_manager") if data else None
    if manager is None or not rows:
        return
    for row, command in zip(rows, device.commands, strict=False):
        if is_group(command) and row.get("id") == command.id:
            row["group"] = group_payload(manager, command)


def _augment_rf_family(rows: Any) -> None:
    """Give each radio row its family label and its diamonds, worked out
    from the row's own timings for the panel (never stored, never part
    of the identity), and ``rf_rolling``: the rolling family it reads
    as, or None. Infrared rows are left as they are.

    The diamonds (``sl_pattern``, owner 2026-11-15: radio rows get them
    wherever infrared rows do) are the fingerprint's own S/L reading of
    the stored frame, ``rf_frames.identity_of_frame``, the call a Sniffer
    row's ``to_dict`` already makes, so the diamonds and HAIR's identity
    never disagree. A row that already carries them keeps its own. The
    family decoders read the frame by their own shapes, not through
    ``rf_frames``, so the two cannot share one reading; each is cached
    per frame.
    """
    from .rf_family import family_payload, rolling_family
    from .rf_registry import row_name

    for row in rows or []:
        if isinstance(row, dict) and row.get("medium") == MEDIUM_RF:
            # The row's name where its family's map gives one ("Channel 1
            # \u00b7 Up"), as name keys the panel has words for; else None.
            name = row_name(row.get("decoded_fingerprint"))
            row["rf_row_name"] = name.to_dict() if name is not None else None
            # Whether the row is a rolling code HAIR will not send, so a
            # door can say so before it is pressed. Guarded inside: a
            # decoder failure gives None, and the row stays sendable, as
            # at the send path.
            # Read with the row's own frequency: a family may be read only
            # near its own (``rf_family.family_of``).
            heard_hz = row.get("rf_frequency_hz")
            row["rf_rolling"] = rolling_family(row.get("raw_timings"), frequency_hz=heard_hz)
            # A label never costs the page: a decoder failure on one row
            # is logged at debug and that row goes out with no label.
            try:
                row["rf_family"] = family_payload(
                    row.get("raw_timings"), frequency_hz=heard_hz
                )
            except Exception:
                _LOGGER.debug("Radio family label failed", exc_info=True)
                row["rf_family"] = None
            # The same rule for the diamonds: a failure costs this row its
            # diamonds, never the page.
            if row.get("sl_pattern") is None:
                try:
                    row["sl_pattern"] = _rf_sl_pattern(row.get("raw_timings"))
                except Exception:
                    _LOGGER.debug("Radio diamonds failed", exc_info=True)
                    row["sl_pattern"] = None


def _mark_suspected(card: Any, rows: Any, signal_store: Any = None) -> None:
    """``rf_suspected`` on each row of a card whose every press is
    different that is held back: never sent, so the panel offers no
    Test, Assign or Trigger on it. A row heard on two presses is a code
    its remote repeats, and a recognized button's row (``RFL:``) is a
    button: neither is marked. The catalog's ``suspected_row`` answers
    for each row when it is given; without it, a row heard on two
    presses is the one left unmarked."""
    from .rf_learn import is_learned

    if getattr(card, "rolling_state", None) != ROLLING_SUSPECTED:
        return
    by_id = {getattr(s, "id", None): s for s in getattr(card, "signals", None) or []}
    for row in rows or []:
        if not isinstance(row, dict) or is_learned(row.get("decoded_fingerprint")):
            continue
        signal = by_id.get(row.get("id"))
        if signal is not None and signal_store is not None:
            held = _suspected_row(signal_store, signal)
        else:
            held = row.get("pressed_again") is not True
        if held:
            row["rf_suspected"] = True


def _mark_unnamed(card: Any, rows: Any) -> None:
    """``rf_unnamed`` on each row of a card whose buttons were recognized
    that no rule names and that was heard on one press only: the panel
    does not show it (``signal_store.unnamed_row``)."""
    by_id = {getattr(s, "id", None): s for s in getattr(card, "signals", None) or []}
    for row in rows or []:
        signal = by_id.get(row.get("id")) if isinstance(row, dict) else None
        if signal is not None and unnamed_row(card, signal):
            row["rf_unnamed"] = True


def _unnamed_run(monitor: Any, card_id: str) -> int:
    """A recognized card's run of codes no rule names (``unnamed_run``),
    or 0 when the monitor cannot say."""
    count = getattr(monitor, "unnamed_run", None)
    if count is None:
        return 0
    try:
        found = count(card_id)
    except Exception:  # a payload must never fail for a count
        _LOGGER.debug("Unnamed run lookup failed", exc_info=True)
        return 0
    return found if isinstance(found, int) else 0


def _recognize_again(monitor: Any, card_id: str) -> bool:
    """Has a recognized card's line come back (``recognize_again``)?
    False when the monitor cannot say."""
    again = getattr(monitor, "recognize_again", None)
    if again is None:
        return False
    try:
        return again(card_id) is True
    except Exception:  # a payload must never fail for its line
        _LOGGER.debug("Recognize again lookup failed", exc_info=True)
        return False


def _rf_sl_pattern(timings: Any) -> str | None:
    """A stored radio frame's diamonds, or None when it has no body."""
    if not timings:
        return None
    return _rf_sl_pattern_of(tuple(int(v) for v in timings))


@functools.lru_cache(maxsize=1024)
def _rf_sl_pattern_of(frame: tuple[int, ...]) -> str | None:
    from .rf_frames import identity_of_frame

    identity = identity_of_frame(list(frame))
    return identity.sl_pattern if identity is not None else None


async def _device_full(
    hass: HomeAssistant, device: IRDevice
) -> dict[str, Any]:
    full = device.to_dict()
    _augment_rf_family(full.get("commands"))
    _augment_groups(hass, device, full.get("commands"))
    # The store record omits an unset settle time (models.py, so the
    # default stays a default); the panel always gets the key, null
    # meaning the default, the same as the list summary sends.
    full["power_settle_s"] = device.power_settle_s
    # Toggle power (GH #183): the stored setting, always present for the
    # panel, and whether the device's power goes round on one button at
    # all, setting or mapping, which is what decides how its pins behave.
    from .send_follow import device_toggles_power

    full["power_toggles"] = device.power_toggles
    full["power_is_toggle"] = device_toggles_power(device)
    full["command_count"] = len(device.commands)
    full["ha_device_id"] = _ha_device_id(hass, device)
    # The after-off command's picked name no longer resolves, so the
    # device's own Off goes out instead; the settings dialog says so.
    from .after_off import picked_command_gone

    full["after_off_command_gone"] = picked_command_gone(device)
    # The matrix summary rides the full payload (owner ruling
    # 2026-07-28) so the device page renders its state-matrix card
    # without a second round trip. Loading goes through the manager's
    # cache exactly like the climate entity's own load; any miss
    # (no manager, no file, unreadable file) is an honest null, the
    # same shape non-matrix devices carry.
    full["matrix"] = None
    if device.climate_matrix:
        data = _get_first_entry_data(hass)
        manager = data.get("device_manager") if data else None
        if manager is not None:
            matrix = await manager.async_get_matrix(device.id)
            if matrix is not None:
                from .wig_climate import matrix_summary

                full["matrix"] = matrix_summary(matrix)
    return full


# --- Send spacing (GH #151) --------------------------------------------

# The save doors are the ONE place a stored ``send_spacing_ms`` is
# checked. Three refusals, each with its own code so the editor can say
# which one happened rather than painting a generic red box:
#
#   spacing_out_of_range  the number is outside the stored bounds
#   spacing_air_time      count x block + gaps exceeds the air-time cap
#   spacing_unsupported   this device has no emitter that can honour it
#
# HA's ``send_error`` carries a code and a message and nothing else, so
# the numbers ride in the message text. The editor does not parse them
# back out: it reads them structurally from ``send_spacing_info``, which
# computes the same figures from the same functions.


def _spacing_emitters_for(hass: HomeAssistant, device_id: str | None) -> list[str]:
    """The emitters a spacing has to be judged against.

    A HAIR device answers with its own. A catalog or clipped remote has
    none of its own -- the row is not bound to anything until somebody
    adopts it -- so the question widens to whether this install has an
    emitter that could ever honour the value; the adopt door then asks
    the narrow question again against the real device.
    """
    data = _get_first_entry_data(hass)
    store = data.get("store") if data else None
    if store is not None and device_id:
        device = store.get_device(device_id)
        if device is not None:
            return list(device.emitter_entity_ids)
    try:
        from .const import TWEEZER_OBSERVER_ATTR

        return [
            state.entity_id
            for state in hass.states.async_all("infrared")
            if not state.attributes.get(TWEEZER_OBSERVER_ATTR)
        ]
    except Exception:  # a lookup must never turn into a refusal
        return []


def _suspected_row(signal_store: Any, row: Any) -> bool:
    """Is the row from a Sniffer card whose every press is different?
    Such a row is never sent, so no door makes a command of it. A lookup
    that fails answers no; the send path asks again."""
    check = getattr(signal_store, "suspected_row", None)
    if check is None:
        return False
    try:
        return check(row) is True
    except Exception:
        _LOGGER.debug("Every-press check failed", exc_info=True)
        return False


def _signal_by_ids(
    data: dict[str, Any] | None, device_id: str, signal_id: str
) -> Any:
    """A catalog signal, or None. Lookup only; the door still validates."""
    store = data.get("signal_store") if data else None
    if store is None:
        return None
    device = store.get_device(device_id)
    return device.get_signal_by_id(signal_id) if device is not None else None


def _command_by_ids(
    data: dict[str, Any] | None, device_id: str, command_id: str
) -> Any:
    """A stored device command, or None. Lookup only."""
    store = data.get("store") if data else None
    if store is None:
        return None
    device = store.get_device(device_id)
    return device.get_command(command_id) if device is not None else None


def _spacing_emitter_list(
    hass: HomeAssistant, emitter_entity_ids: list[str]
) -> list[dict[str, Any]]:
    """Per-emitter capability, for the editor's note."""
    from .send_plan import capability, emitter_platform

    out: list[dict[str, Any]] = []
    for entity_id in emitter_entity_ids:
        state = hass.states.get(entity_id)
        name = entity_id
        if state is not None:
            name = state.attributes.get("friendly_name") or entity_id
        out.append({
            "entity_id": entity_id,
            "name": name,
            "capability": capability(emitter_platform(hass, entity_id)),
        })
    return out


def _check_send_spacing(
    hass: HomeAssistant,
    value: Any,
    *,
    send_count: Any,
    inner: Any,
    emitter_entity_ids: list[str],
) -> tuple[int | None, tuple[str, str] | None]:
    """Validate one payload's spacing. Returns (stored value, error).

    The stored value is None whenever the row should stay an old row,
    which includes a send count of 1: a burst of one has nothing to
    space, and a number stored there would put the row on the bundled
    path for no reason.
    """
    from .send_plan import capability, emitter_platform, realised_air_ms

    if value is None:
        return None, None
    count = max(1, int(send_count or 1))
    if count <= 1:
        return None, None
    value = int(value)
    if not SEND_SPACING_MIN_MS <= value <= SEND_SPACING_MAX_MS:
        return None, (
            "spacing_out_of_range",
            f"Send spacing must be between {SEND_SPACING_MIN_MS} and "
            f"{SEND_SPACING_MAX_MS} ms",
        )
    if inner is not None:
        from .ir_command import block_duration_us

        air_ms = realised_air_ms(inner, count, value)
        if air_ms > SEND_AIR_TIME_MAX_MS:
            block_ms = round(
                block_duration_us(inner.get_raw_timings()) / 1000
            )
            fits = max(
                (
                    n for n in range(1, count)
                    if realised_air_ms(inner, n, value) <= SEND_AIR_TIME_MAX_MS
                ),
                default=0,
            )
            return None, (
                "spacing_air_time",
                f"{count} sends of a {block_ms} ms code at {value} ms "
                f"apart is {air_ms} ms on the air, over the "
                f"{SEND_AIR_TIME_MAX_MS} ms limit; "
                + (
                    "even one send does not fit" if fits == 0
                    else "at most 1 send fits at this spacing" if fits == 1
                    else f"at most {fits} sends fit at this spacing"
                ),
            )
    # Refused only when HAIR KNOWS the answer is no. An empty list means
    # nothing could be resolved, and a lookup that came back empty is not
    # evidence that a device cannot honour a cadence.
    if emitter_entity_ids and not any(
        capability(emitter_platform(hass, entity_id)) == "exact"
        for entity_id in emitter_entity_ids
    ):
        return None, (
            "spacing_unsupported",
            "No emitter on this device can send an exact spacing: "
            + ", ".join(emitter_entity_ids),
        )
    return value, None


def _pronto_frequency(pronto: str) -> int | None:
    """The carrier a save door stores for this Pronto, or None.

    The same reading every door makes when it takes a pasted or edited
    code (``frequency_khz``, else the default carrier), so a stand-in
    answers the carrier rule in ``would_send_decoded`` the way the
    saved row will.
    """
    try:
        result = validate_pronto(pronto)
    except Exception:  # an unreadable code fails its own validator
        return None
    if not result.valid:
        return None
    return (
        round(result.frequency_khz * 1000)
        if result.frequency_khz
        else DEFAULT_CARRIER_FREQUENCY
    )


def _spacing_row_for_pronto(
    pronto: str,
    *,
    repeat_count: int = 0,
    tx_force_raw: bool = False,
    like: Any = None,
) -> Any:
    """A stand-in row for a code that has no stored row yet.

    The decode is the point. A bare Pronto measured as raw is the frame
    and nothing else, but the send path re-encodes a decodable row from
    its identity WITH its dittos, and on NEC a ditto count of 8 turns a
    64.6 ms frame into a 1.03 s block. A door that judged the bare frame
    accepted a spacing the code cannot hold and an air time the cap
    exists to refuse (QA on VM999, 2026-09-12).

    So this runs the same identify step the paste scan already runs to
    say "Recognized as NEC", and hands the decoded fields to
    ``build_like_send_path`` exactly as a stored row would. The coverage
    verdict comes from the same decode, so a code whose label does not
    describe every frame is measured raw here for the same reason it
    would transmit raw (GH #134).

    The stand-in is the row as the save will leave it, because
    ``would_send_decoded`` decides rebuild or replay from more than the
    decode. ``frequency`` is the carrier the door will store for these
    bytes, so the carrier rule answers as it will at send. ``like`` is
    the stored row the code is replacing, when there is one: a door
    keeps that row's ``source`` and ``matrix_cell`` through a code edit,
    and a matrix row that decodes is replayed at send, so a stand-in
    without them measured a rebuild the send never builds. Nothing else
    comes from ``like``: the dittos and the raw pin are the caller's,
    which is what is on screen, except where the save itself will set
    the pin: a new or changed code the rebuild would not reproduce is
    saved to be sent as written (GH #325), so it is measured that way.
    """
    from .ir_command import ProntoCommand
    from .pronto_validator import normalized_pronto
    from .protocol_decode import rebuild_reproduces, try_decode_identity

    identity = None
    try:
        identity = try_decode_identity(ProntoCommand(pronto).get_raw_timings())
    except Exception:  # an unbuildable code fails its own validator
        identity = None
    frequency = _pronto_frequency(pronto)
    code_changed = like is None or (
        normalized_pronto(getattr(like, "code", None))
        != normalized_pronto(pronto)
    )
    if code_changed and not rebuild_reproduces(identity, frequency):
        tx_force_raw = True
    matrix_cell = getattr(like, "matrix_cell", None)
    return SimpleNamespace(
        protocol="PRONTO",
        code=pronto,
        raw_timings=None,
        frequency=frequency,
        repeat_count=repeat_count,
        tx_force_raw=tx_force_raw,
        decoded_protocol=getattr(identity, "protocol", None),
        decoded_address=getattr(identity, "address", None),
        decoded_command=getattr(identity, "command", None),
        decoded_fingerprint=getattr(identity, "fingerprint", None),
        decoded_extras=(
            dict(identity.extras)
            if identity is not None and identity.extras else None
        ),
        decode_covers=getattr(identity, "covers_capture", None),
        matrix_cell=dict(matrix_cell) if matrix_cell else None,
        source=getattr(like, "source", None),
    )


_ROW_FIELDS = (
    "protocol", "code", "raw_timings", "frequency", "repeat_count",
    "tx_force_raw", "decoded_protocol", "decoded_address",
    "decoded_command", "decoded_fingerprint", "decoded_extras",
    "decode_covers", "matrix_cell", "source",
)


def _spacing_row_with(row: Any, repeat_count: int, tx_force_raw: bool) -> Any:
    """``row`` as the save is about to leave it, for measuring only.

    A knob-only edit changes the ditto count without touching the code,
    and on a decodable row the ditto count IS part of the block. Judging
    the stored row unchanged would measure the block the row has rather
    than the one it is about to have.
    """
    fields = {name: getattr(row, name, None) for name in _ROW_FIELDS}
    fields["repeat_count"] = repeat_count
    fields["tx_force_raw"] = tx_force_raw
    return SimpleNamespace(**fields)


def _spacing_block(
    pronto: str | None,
    row: Any = None,
    *,
    repeat_count: Any = None,
    tx_force_raw: Any = None,
) -> Any:
    """The block a spacing is measured against, or None.

    ALWAYS through ``build_like_send_path``, never from a bare Pronto:
    that function is what the send path itself uses, so the block a
    door judges is the block the emitter will get, dittos included.

    A door that is creating or replacing a code has no stored row for
    the new bytes, so the code is decoded into a stand-in first (see
    ``_spacing_row_for_pronto``); measuring the raw frame there was the
    defect QA found on VM999. The stored row, when there is one, lends
    the stand-in what a code edit keeps (its matrix provenance).
    ``repeat_count`` and ``tx_force_raw`` are the payload's values when
    it carries them, so a knob-only edit is measured against the knobs
    it is setting rather than the stored ones.
    """
    try:
        from .send_plan import build_like_send_path

        effective_repeat = (
            int(repeat_count)
            if repeat_count is not None
            else (getattr(row, "repeat_count", 0) or 0)
        )
        effective_raw = (
            bool(tx_force_raw)
            if tx_force_raw is not None
            else bool(getattr(row, "tx_force_raw", False))
        )
        if pronto:
            return build_like_send_path(
                _spacing_row_for_pronto(
                    pronto,
                    repeat_count=effective_repeat,
                    tx_force_raw=effective_raw,
                    like=row,
                )
            )
        if row is not None:
            return build_like_send_path(
                _spacing_row_with(row, effective_repeat, effective_raw)
            )
    except Exception:  # an unbuildable code fails its own validator
        return None
    return None


# --- Device Operations ---

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/devices",
})
@websocket_api.async_response
async def ws_get_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_result(msg["id"], [])
        return
    manager: DeviceManager = data["device_manager"]
    devices = [_device_summary(d, hass) for d in manager.get_all_devices()]
    connection.send_result(msg["id"], devices)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_get_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_found", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return
    connection.send_result(msg["id"], await _device_full(hass, device))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/create",
    vol.Required("name"): str,
    vol.Required("device_type"): str,
    vol.Required("emitter_entity_ids"): [str],
    vol.Optional("manufacturer"): vol.Any(str, None),
    vol.Optional("model"): vol.Any(str, None),
    vol.Optional("promoted_from_unknown_id"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_create_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    # Emitters are checked before anything is written (RF send, T2):
    # infrared emitters and radio transmitters, mixed, and nothing else.
    emitter_error = emitters_error(hass, list(msg["emitter_entity_ids"]))
    if emitter_error is not None:
        connection.send_error(msg["id"], *emitter_error)
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]

    try:
        device_type = DeviceType(msg["device_type"])
    except ValueError:
        connection.send_error(msg["id"], "invalid_format", "Unknown device_type")
        return

    device = IRDevice(
        name=msg["name"],
        device_type=device_type,
        manufacturer=msg.get("manufacturer"),
        model=msg.get("model"),
        emitter_entity_ids=list(msg["emitter_entity_ids"]),
    )
    await manager.async_create_device(device)

    # Make HAIR Device (v0.7.0): the whole remote becomes the device.
    # Copy every catalog signal in as a command (owner ruling -- promote
    # no longer creates an empty shell), auto-map the lot so entity
    # features light up, and stamp the identity link so the linked chip
    # survives renames on either side.
    source_unknown = msg.get("promoted_from_unknown_id")
    rolling_left_out = 0
    if source_unknown:
        monitor: SignalMonitor = data["signal_monitor"]
        copy = await monitor.copy_signals_to_device(
            source_unknown, device.id
        )
        if copy.get("success") and copy.get("copied"):
            for command in device.commands:
                manager._auto_map_command(device, command)
            await manager.async_update_device(device)
        rolling_left_out = copy.get("rolling_left_out", 0)
        await monitor.mark_promoted(source_unknown, device.id)

    result = await _device_full(hass, device)
    # Rolling-code rows are never commands: the panel says how many the
    # new device was made without.
    result["rolling_left_out"] = rolling_left_out
    connection.send_result(msg["id"], result)


def _resolve_power_source(
    hass: HomeAssistant, current: Any, msg: dict[str, Any], owner: str
) -> tuple[str | None, float | None, float | None, float | None] | str:
    """The four state-source fields a request leaves, or why it is refused.

    Shared by ``device/update`` and ``trigger-remote/set-power``, so a
    Device and a typed Remote take a source by one set of rules.
    ``current`` is the Device or Remote, whose stored values stand for
    any key the request leaves out; ``owner`` names it in a refusal.
    Nothing is written here: the caller writes all four, or none.
    """
    new_sensor = msg.get("power_sensor_entity_id", current.power_sensor_entity_id)
    if new_sensor is not None and not (
        new_sensor.startswith("sensor.") or is_on_off_entity(new_sensor)
    ):
        return (
            "power_sensor_entity_id must be a sensor entity or an on/off "
            "entity (" + ", ".join(ON_OFF_DOMAINS) + ")"
        )
    if new_sensor is not None:
        # A HAIR entity's state is what HAIR assumed, so as a source it
        # would only ever confirm itself.
        entry = er.async_get(hass).async_get(new_sensor)
        if entry is not None and entry.platform == DOMAIN:
            return f"a HAIR entity cannot be a {owner}'s state source"
    if new_sensor is None:
        # Thresholds without a sensor are meaningless, and so is a
        # settle time: all three clear with the sensor.
        new_off_below = None
        new_on_above = None
        new_settle = None
    else:
        new_off_below = msg.get("power_off_below_w", current.power_off_below_w)
        new_on_above = msg.get("power_on_above_w", current.power_on_above_w)
        if is_on_off_entity(new_sensor):
            # An on/off entity is read by its state; thresholds sent with
            # it are cleared rather than refused.
            new_off_below = None
            new_on_above = None
        # None is the source's default (default_power_settle_s); 0 is
        # no window at all. The two are different and stay different.
        new_settle = msg.get("power_settle_s", current.power_settle_s)
    settle_cap = max_power_settle_s(new_sensor)
    if new_settle is not None and not 0 <= new_settle <= settle_cap:
        return f"power_settle_s must be from 0 to {settle_cap:g} seconds"
    if (
        new_off_below is not None
        and new_on_above is not None
        and new_on_above < new_off_below
    ):
        return "power_on_above_w must be at or above power_off_below_w"
    return new_sensor, new_off_below, new_on_above, new_settle


def _cover_device_class_error(msg: dict[str, Any]) -> str | None:
    """Why a ``cover_device_class`` in ``msg`` is refused, or None. Absent
    and None (back to shade) are fine; otherwise one of
    ``COVER_DEVICE_CLASSES``. Shared by the Device and Remote doors."""
    value = msg.get("cover_device_class")
    if value is None or value in COVER_DEVICE_CLASSES:
        return None
    return "cover_device_class must be one of " + ", ".join(COVER_DEVICE_CLASSES)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/update",
    vol.Required("device_id"): str,
    vol.Optional("name"): str,
    vol.Optional("manufacturer"): vol.Any(str, None),
    vol.Optional("model"): vol.Any(str, None),
    vol.Optional("emitter_entity_ids"): [str],
    vol.Optional("device_type"): str,
    vol.Optional("power_sensor_entity_id"): vol.Any(str, None),
    vol.Optional("power_off_below_w"): vol.Any(vol.Coerce(float), None),
    vol.Optional("power_on_above_w"): vol.Any(vol.Coerce(float), None),
    # Range-checked in the handler, with the other power fields, so a
    # bad value is refused before anything on the device is touched.
    vol.Optional("power_settle_s"): vol.Any(vol.Coerce(float), None),
    vol.Optional("temperature_sensor_entity_id"): vol.Any(str, None),
    vol.Optional("humidity_sensor_entity_id"): vol.Any(str, None),
    # Fan speed cycle (GH Discussion #201). Range-checked in the
    # handler, together, before anything on the device is touched.
    vol.Optional("fan_speed_steps"): vol.Any(int, None),
    vol.Optional("speed_cycle_includes_off"): bool,
    vol.Optional("speed_cycle_turn_on"): str,
    # Toggle power (GH #183): a matrix device's power code toggles.
    vol.Optional("power_toggles"): bool,
    # A screen's cover device class (GH #313); None is the default,
    # shade. Checked in the handler before anything is written.
    vol.Optional("cover_device_class"): vol.Any(str, None),
    # GH #323: a matrix device with its own "on" code sends it before a
    # state when the unit is believed off.
    vol.Optional("wake_with_on"): bool,
    # The after-off command (after_off.py): a second command after Off.
    # The command is a name on this device, or None for the device's own
    # Off; both are checked in the handler before anything is written.
    vol.Optional("after_off"): bool,
    vol.Optional("after_off_command"): vol.Any(str, None),
    vol.Optional("after_off_gap_ms"): int,
})
@websocket_api.async_response
async def ws_update_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return
    # Emitters are checked before anything is written (RF send, T2):
    # infrared emitters and radio transmitters, mixed, and nothing else.
    # Only the ones being added: a device that already holds an emitter
    # HAIR can no longer send through (an old remote.* entry) is not
    # stuck, since the picker hands its list back unchanged.
    if "emitter_entity_ids" in msg:
        added = [
            entity_id for entity_id in msg["emitter_entity_ids"]
            if entity_id not in device.emitter_entity_ids
        ]
        emitter_error = emitters_error(hass, added)
        if emitter_error is not None:
            connection.send_error(msg["id"], *emitter_error)
            return

    # The speed cycle settings are checked before ANY field is
    # written, so a refused request leaves the device as it was.
    if "fan_speed_steps" in msg and not (
        msg["fan_speed_steps"] is None
        or valid_fan_speed_steps(msg["fan_speed_steps"])
    ):
        connection.send_error(
            msg["id"],
            "invalid_format",
            f"fan_speed_steps must be from {FAN_SPEED_STEPS_MIN} to "
            f"{FAN_SPEED_STEPS_MAX}",
        )
        return
    cover_error = _cover_device_class_error(msg)
    if cover_error is not None:
        connection.send_error(msg["id"], "invalid_format", cover_error)
        return
    if (
        "speed_cycle_turn_on" in msg
        and msg["speed_cycle_turn_on"] not in SPEED_CYCLE_TURN_ON_CHOICES
    ):
        connection.send_error(
            msg["id"],
            "invalid_format",
            "speed_cycle_turn_on must be one of "
            + ", ".join(SPEED_CYCLE_TURN_ON_CHOICES),
        )
        return

    if "after_off_gap_ms" in msg and not valid_after_off_gap_ms(
        msg["after_off_gap_ms"]
    ):
        connection.send_error(
            msg["id"],
            "invalid_format",
            f"after_off_gap_ms must be from {AFTER_OFF_GAP_MS_MIN} to "
            f"{AFTER_OFF_GAP_MS_MAX}",
        )
        return
    if msg.get("after_off_command") and (
        device.get_command_by_name(msg["after_off_command"]) is None
    ):
        connection.send_error(
            msg["id"],
            "invalid_format",
            "after_off_command must be one of this device's commands",
        )
        return

    if msg.get("power_toggles") and not device.climate_matrix:
        # The setting is the matrix's: a flat device says which code
        # toggles through its mapping (power_toggle), already.
        connection.send_error(
            msg["id"],
            "invalid_format",
            "power_toggles is for a device with a state matrix",
        )
        return

    if "name" in msg:
        device.name = msg["name"]
    if "power_toggles" in msg:
        device.power_toggles = msg["power_toggles"]
    if "manufacturer" in msg:
        device.manufacturer = msg["manufacturer"]
    if "model" in msg:
        device.model = msg["model"]
    if "emitter_entity_ids" in msg:
        device.emitter_entity_ids = list(msg["emitter_entity_ids"])
    if "device_type" in msg:
        # TYPE LOCK (matrix-power-row.md item 4, ruled 2026-08-08): the
        # type is load-bearing wiring on a matrix device, not a label --
        # entity_factory.DEVICE_TYPE_TO_PLATFORM is what mints the
        # climate entity the lattice exists to drive, keyed off exactly
        # this field. Flipping an air conditioner to "fan" here would
        # tear that entity down mid-automation and orphan the cells; no
        # legitimate journey ends there, since a matrix only ever
        # arrives through a climate import or capture. The frontend
        # already replaces the type dropdown with a static label on a
        # matrix device (item 4); this is the belt to that belt's
        # braces, so a stale client can't do what the current UI no
        # longer offers.
        if device.climate_matrix:
            connection.send_error(
                msg["id"],
                "invalid_format",
                "Device type is fixed by its state matrix",
            )
            return
        new_type = DeviceType(msg["device_type"])
        # The starred list means presets on an air conditioner and named
        # inputs on a media player (GH #377): it belongs to the type that
        # made it, so it does not cross a type change and turn one into
        # the other.
        if new_type != device.device_type and device.device_type in (
            DeviceType.AC, DeviceType.MEDIA_PLAYER,
        ):
            device.entity_config.starred = []
        type_changed = new_type != device.device_type
        device.device_type = new_type
        if type_changed:
            # Auto-map stores only keys the type reads, so a device made
            # with the wrong type has nothing for the right one until its
            # commands are read again by name. Free keys only.
            manager.auto_map_for_type(device)

    # Power monitoring fields validate together before anything is
    # written to ``device``: a bad sensor id or a bad threshold
    # ordering must not leave the live object half-mutated.
    if any(
        key in msg
        for key in (
            "power_sensor_entity_id",
            "power_off_below_w",
            "power_on_above_w",
            "power_settle_s",
        )
    ):
        resolved = _resolve_power_source(hass, device, msg, "Device")
        if isinstance(resolved, str):
            connection.send_error(msg["id"], "invalid_format", resolved)
            return
        (
            device.power_sensor_entity_id,
            device.power_off_below_w,
            device.power_on_above_w,
            device.power_settle_s,
        ) = resolved

    # Climate room sensors validate together too, same "nothing
    # half-mutated on a rejected request" reasoning as the power
    # block above -- but unlike power, the two are NOT a coupled
    # group: each keeps whatever value it already had when the other
    # one is the only key present in msg, so setting or clearing one
    # never disturbs the other.
    if any(
        key in msg
        for key in (
            "temperature_sensor_entity_id",
            "humidity_sensor_entity_id",
        )
    ):
        new_temp_sensor = msg.get(
            "temperature_sensor_entity_id",
            device.temperature_sensor_entity_id,
        )
        new_humidity_sensor = msg.get(
            "humidity_sensor_entity_id", device.humidity_sensor_entity_id
        )
        if new_temp_sensor is not None and not new_temp_sensor.startswith(
            "sensor."
        ):
            connection.send_error(
                msg["id"],
                "invalid_format",
                "temperature_sensor_entity_id must be a sensor entity",
            )
            return
        if new_humidity_sensor is not None and not new_humidity_sensor.startswith(
            "sensor."
        ):
            connection.send_error(
                msg["id"],
                "invalid_format",
                "humidity_sensor_entity_id must be a sensor entity",
            )
            return
        device.temperature_sensor_entity_id = new_temp_sensor
        device.humidity_sensor_entity_id = new_humidity_sensor

    # Fan speed cycle: validated at the top; each key is independent.
    config = device.entity_config
    if "fan_speed_steps" in msg:
        config.fan_speed_steps = msg["fan_speed_steps"]
    if "speed_cycle_includes_off" in msg:
        config.speed_cycle_includes_off = msg["speed_cycle_includes_off"]
    if "speed_cycle_turn_on" in msg:
        config.speed_cycle_turn_on = msg["speed_cycle_turn_on"]
    if "cover_device_class" in msg:
        config.cover_device_class = msg["cover_device_class"]
    if "wake_with_on" in msg:
        config.wake_with_on = msg["wake_with_on"]
    if "after_off" in msg:
        config.after_off = msg["after_off"]
    if "after_off_command" in msg:
        # Stored by the command's own spelling, so the rename cascade's
        # casefold match and the settings picker agree.
        picked = msg["after_off_command"]
        command = device.get_command_by_name(picked) if picked else None
        config.after_off_command = command.name if command is not None else None
    if "after_off_gap_ms" in msg:
        config.after_off_gap_ms = msg["after_off_gap_ms"]

    await manager.async_update_device(device)
    connection.send_result(msg["id"], await _device_full(hass, device))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/delete",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_delete_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    removed = await manager.async_remove_device(msg["device_id"])
    if not removed:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return
    connection.send_result(msg["id"], {"removed": True})


# --- Command Operations ---

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/send",
    vol.Required("device_id"): str,
    vol.Required("command_id"): str,
})
@websocket_api.async_response
async def ws_send_command(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    # The echo hook behind the TEST button's SENT . HEARD reading. The
    # Mirror already attributes this send's own loopback; waiting on it
    # briefly turns that into an answer the button can show. A send that
    # nothing hears is still a send -- heard is a bonus fact, never a
    # condition -- so a timeout reports heard=false rather than failing.
    import asyncio

    from .wig_fitting import FITTING_HEARD_WAIT_S

    heard_future: asyncio.Future[str | None] = (
        asyncio.get_running_loop().create_future()
    )
    from .grouped import GroupResult, GroupRunError

    # A radio transmitter that was up but could not take the band while
    # another sent the code: the Test line names it.
    rf_skipped: list[dict[str, str]] = []
    try:
        outcome = await manager.async_send_command(
            msg["device_id"], msg["command_id"], heard_future=heard_future,
            rf_skipped=rf_skipped,
        )
    except GroupRunError as err:
        heard_future.cancel()
        connection.send_result(
            msg["id"], {"sent": False, "heard": False, "receiver": None,
                        "group": err.result.to_dict()},
        )
        return
    except KeyError as err:
        heard_future.cancel()
        connection.send_error(msg["id"], "not_found", str(err))
        return
    except SendRefusedError as err:
        heard_future.cancel()
        connection.send_error(msg["id"], err.code, str(err))
        return
    except Exception as err:
        heard_future.cancel()
        _LOGGER.error("Send command failed: %s", err, exc_info=True)
        connection.send_error(msg["id"], "send_failed", str(err))
        return

    if isinstance(outcome, GroupResult):
        # A group's steps each hear their own; the button reports how
        # many went out and which did not.
        heard_future.cancel()
        connection.send_result(
            msg["id"], {"sent": outcome.sent > 0 or outcome.skipped_busy,
                        "heard": False, "receiver": None,
                        "group": outcome.to_dict()},
        )
        return
    receiver: str | None = None
    try:
        receiver = await asyncio.wait_for(
            heard_future, FITTING_HEARD_WAIT_S
        )
        heard = True
    except (TimeoutError, asyncio.CancelledError):
        heard_future.cancel()
        heard = False
    result: dict[str, Any] = {"sent": True, "heard": heard, "receiver": receiver}
    if rf_skipped:
        result["skipped"] = rf_skipped
    connection.send_result(msg["id"], result)


# --- Grouped commands (grouped-signals.md) ---------------------------------

_STEP_SCHEMA = vol.Schema({
    vol.Required("device_id"): str,
    vol.Required("command_id"): str,
    vol.Optional("delay_ms"): vol.Coerce(int),
}, extra=vol.REMOVE_EXTRA)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/group/create",
    vol.Required("device_id"): str,
    vol.Optional("name"): str,
})
@websocket_api.async_response
async def ws_group_create(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add an empty grouped command to a device, under a name no other
    command on it has, at the head of the list like any new command."""
    from .models import GROUP_PROTOCOL

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return
    base = (msg.get("name") or "").strip() or "Grouped signal"
    name, n = base, 1
    while device.get_command_by_name(name) is not None:
        n += 1
        name = f"{base} {n}"
    command = IRCommand(name=name, protocol=GROUP_PROTOCOL, steps=[])
    await manager.async_add_command(device.id, command, placement="top")
    connection.send_result(msg["id"], {
        "command": command.to_dict(),
        "device": await _device_full(hass, device),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/group/steps",
    vol.Required("device_id"): str,
    vol.Required("command_id"): str,
    vol.Required("steps"): [_STEP_SCHEMA],
})
@websocket_api.async_response
async def ws_group_set_steps(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Replace a grouped command's steps: added, removed, reordered or a
    delay changed. Refused with a code the panel words (``grouped``)."""
    from .const import GROUP_DELAY_DEFAULT_MS
    from .grouped import StepsRefused
    from .models import GroupStep

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    steps = [
        GroupStep(
            device_id=item["device_id"],
            command_id=item["command_id"],
            delay_ms=item.get("delay_ms", GROUP_DELAY_DEFAULT_MS),
        )
        for item in msg["steps"]
    ]
    # A missing step keeps the names it had, so it can still say what
    # it was after the panel hands it back.
    device = manager.get_device(msg["device_id"])
    old = device.get_command(msg["command_id"]) if device else None
    known = {
        (s.device_id, s.command_id): s for s in (old.steps or ())
    } if old is not None else {}
    for step in steps:
        before = known.get((step.device_id, step.command_id))
        if before is not None:
            step.device_name = before.device_name
            step.command_name = before.command_name
    try:
        await manager.async_set_group_steps(
            msg["device_id"], msg["command_id"], steps
        )
    except KeyError as err:
        connection.send_error(msg["id"], "not_found", str(err))
        return
    except StepsRefused as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    device = manager.get_device(msg["device_id"])
    connection.send_result(msg["id"], {"device": await _device_full(hass, device)})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/group/candidates",
    vol.Required("device_id"): str,
})
@callback
def ws_group_candidates(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Every device and its commands, for the step picker."""
    from .grouped import step_candidates

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    connection.send_result(msg["id"], {
        "devices": step_candidates(data["device_manager"], msg["device_id"]),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/group/used-by",
    vol.Required("device_id"): str,
    vol.Optional("command_id"): str,
})
@callback
def ws_group_used_by(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The grouped commands a delete would leave a missing step in: of
    one command, or with no command, of a whole device."""
    from .grouped import groups_using

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    connection.send_result(msg["id"], {
        "groups": groups_using(
            data["device_manager"], msg["device_id"], msg.get("command_id")
        ),
    })


def _porthole_cell(
    manager: DeviceManager, device_id: str, command_id: str
) -> dict[str, Any] | None:
    """The lattice coordinates behind a command row, or None.

    None means an ordinary command, which is every row on a device that
    is not a matrix and every row on a matrix device except the handful
    the comb doubted.
    """
    device = manager.get_device(device_id)
    if device is None:
        return None
    command = device.get_command(command_id)
    if command is None:
        return None
    return command.matrix_cell or None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/delete",
    vol.Required("device_id"): str,
    vol.Required("command_id"): str,
})
@websocket_api.async_response
async def ws_delete_command(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    # Capture the removed command's signal fingerprint before deletion so we
    # can notify other browser tabs that this signal's assignment set changed
    # (v0.5.7 hair_signal_updated: refreshes the green Assign badge live).

    sig_fp: str | None = None
    device = manager.get_device(msg["device_id"])
    if device is not None:
        cmd = device.get_command(msg["command_id"])
        if cmd is not None and not is_group(cmd):
            sig_fp = canonical_fingerprint(
                cmd.protocol, cmd.code, cmd.raw_timings
            )
    # The row is a porthole, so deleting it deletes the CELL. Sparse
    # lattices are already legal, so what is left is a working matrix
    # that simply stops offering that state.
    cell = _porthole_cell(manager, msg["device_id"], msg["command_id"])
    if cell is not None:
        removed_cell = await manager.async_delete_cell(msg["device_id"], cell)
        if removed_cell:
            # AND TELL EVERYTHING THAT HOLDS A COPY (owner bench
            # 2026-09-22). The manager's own cache is refreshed by the
            # write, but a live climate entity loaded its matrix once
            # and would go on offering -- and transmitting -- the cell
            # this just deleted, until the next restart.
            _signal_matrix_changed(hass, msg["device_id"])

    removed = await manager.async_remove_command(
        msg["device_id"], msg["command_id"]
    )
    if not removed:
        connection.send_error(msg["id"], "not_found", "Command not found")
        return
    if sig_fp:
        hass.bus.async_fire(EVENT_SIGNAL_UPDATED, {"signal_fingerprint": sig_fp})
    connection.send_result(msg["id"], {"removed": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/set-tx-force-raw",
    vol.Required("device_id"): str,
    vol.Required("command_id"): str,
    vol.Required("tx_force_raw"): bool,
})
@websocket_api.async_response
async def ws_set_command_tx_force_raw(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Toggle a command's ``tx_force_raw`` (use captured timings) flag.

    When True, transmit replays the captured Pronto/raw timings rather
    than re-encoding from the decoded value. The per-command escape hatch
    for the rare destination that wants the captured timings.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    updated = await manager.async_set_command_tx_force_raw(
        msg["device_id"], msg["command_id"], msg["tx_force_raw"]
    )
    if not updated:
        connection.send_error(msg["id"], "not_found", "Command not found")
        return
    connection.send_result(msg["id"], {"tx_force_raw": msg["tx_force_raw"]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/duplicate",
    vol.Required("device_id"): str,
    vol.Required("new_name"): str,
})
@websocket_api.async_response
async def ws_duplicate_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clone an existing HAIR device under a new name.

    Every command and the entity_config come along; triggers and ids do
    not. See ``IRDevice.clone`` for the field-by-field copy semantics.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    source = manager.get_device(msg["device_id"])
    if source is None:
        connection.send_error(msg["id"], "not_found", "Source device not found")
        return

    new_name = msg["new_name"].strip()
    if not new_name:
        connection.send_error(
            msg["id"], "invalid_format", "Name cannot be empty"
        )
        return

    clone = source.clone(new_name)
    if source.climate_matrix:
        # The matrix file rides along under the clone's id (Cold Cuts)
        # BEFORE the device exists, so the climate entity created below
        # never races a missing file. A failed copy clears the flag:
        # a device claiming a matrix it does not have would leave the
        # entity permanently refusing sends with no visible reason.
        from .matrix_store import copy_matrix

        copied = await hass.async_add_executor_job(
            copy_matrix, hass.config.config_dir, source.id, clone.id
        )
        if not copied:
            clone.climate_matrix = False
            # And the porthole rows lose their coordinates with it
            # (GH #134). The roster carries matrix_cell now, so without
            # this the copy would hold windows onto a lattice that was
            # never written -- and deleting one of those rows deletes a
            # cell that does not exist.
            for cloned_command in clone.commands:
                cloned_command.matrix_cell = None
    await manager.async_create_device(clone)
    connection.send_result(msg["id"], await _device_full(hass, clone))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/reorder-commands",
    vol.Required("device_id"): str,
    vol.Required("command_ids"): [str],
})
@websocket_api.async_response
async def ws_reorder_commands(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder a device's commands to match the given ID list.

    The full canonical device is returned so the frontend can reconcile
    its view if it drifted from server state (e.g. another tab added a
    command mid-drag).
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    try:
        device.reorder_commands(list(msg["command_ids"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return

    await manager.async_update_device(device)
    connection.send_result(msg["id"], await _device_full(hass, device))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/devices/reorder",
    vol.Required("device_ids"): [str],
})
@websocket_api.async_response
async def ws_reorder_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder the HAIR device list to match the given id list."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    try:
        await manager.async_reorder_devices(list(msg["device_ids"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"], {"reordered": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/templates",
    vol.Required("device_type"): str,
})
@websocket_api.async_response
async def ws_get_command_templates(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    templates = get_templates_for_device_type(msg["device_type"])
    connection.send_result(
        msg["id"], [t.to_dict() for t in templates]
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/hardware",
})
@websocket_api.async_response
async def ws_receiver_hardware(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The receiving hardware, for the Devices tab's Receivers and
    Proxies cards (receiver_discovery.py)."""
    connection.send_result(msg["id"], await list_receiver_hardware(hass))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers",
    # Hold ears (hold_ear.py) are left out of every picker; the panel
    # asks for them only where it must know every receiver entity, to
    # tell receivers from emitters.
    vol.Optional("include_hold", default=False): bool,
})
@websocket_api.async_response
async def ws_get_receivers(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return native IR receiver entities (HA 2026.6+).

    Returns an empty list on older HA versions. A receiver paired as
    another's hold timing is left out unless ``include_hold``; then it
    carries ``hold_for``, the receiver it times holds for.
    """
    from .hold_ear import hold_ears

    holds = hold_ears(hass)
    include_hold = msg.get("include_hold", False)
    receivers: list[dict[str, Any]] = []
    try:
        from homeassistant.components.infrared import (  # type: ignore[attr-defined]
            async_get_receivers,
        )

        from .receiver_filter import is_rf_receiver

        entity_registry = er.async_get(hass)
        device_registry = dr.async_get(hass)

        entity_ids = async_get_receivers(hass)
        for entity_id in entity_ids:
            if is_rf_receiver(hass, entity_id):
                # GH #72: never subscribed, so never offered in the
                # receiver picker either.
                continue
            state = hass.states.get(entity_id)
            name = entity_id
            if state is not None:
                name = state.attributes.get("friendly_name", entity_id)
            # Prefer the owning device's own name over the entity's
            # friendly_name, which HA auto-composes as "<device name>
            # <entity name>" (e.g. "Anthem RF IR remote 1 IR Proxy
            # Receiver") -- accurate, but not what a user picking a
            # receiver from a short list wants to read (owner bench
            # catch 2026-08-14).
            entry = entity_registry.async_get(entity_id)
            if entry is not None and entry.device_id is not None:
                device = device_registry.async_get(entry.device_id)
                if device is not None:
                    name = device.name_by_user or device.name or name
            if entity_id in holds:
                if not include_hold:
                    continue
                receivers.append({
                    "entity_id": entity_id,
                    "name": str(name),
                    "medium": "ir",
                    "hold_for": holds[entity_id],
                })
                continue
            receivers.append({
                "entity_id": entity_id,
                "name": str(name),
                "medium": "ir",
            })
    except (ImportError, AttributeError):
        pass  # Pre-2026.6: no native receiver API.

    # The radio receivers HAIR hears: every one, capture device or
    # always-on, since HAIR subscribes to all of them (ece6f74). A radio
    # trigger's picker lists only these (N18), so an always-on receiver
    # such as the Athom's has to be here.
    from .rf_receive import rf_receiver_ids

    for entity_id in rf_receiver_ids(hass):
        state = hass.states.get(entity_id)
        name = entity_id if state is None else state.attributes.get("friendly_name", entity_id)
        entry = er.async_get(hass).async_get(entity_id)
        if entry is not None and entry.device_id is not None:
            device = dr.async_get(hass).async_get(entry.device_id)
            if device is not None:
                name = device.name_by_user or device.name or name
        receivers.append({
            "entity_id": entity_id,
            "name": str(name),
            "medium": "rf",
        })

    connection.send_result(msg["id"], receivers)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/capture",
    # The Sniffer's receiver row: every receiver, always-on infrared
    # ones as status rows (RF hear fix round 1).
    vol.Optional("include_always_on", default=False): bool,
})
@callback
def ws_capture_receivers(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The capture devices, for the Sniffer's Listen row, the Devices
    cards and the code editor's Listen (receiver_window.py).

    Empty when no receiver is a capture device. Each row names the
    receiver, its device, whether it is available, the entity HAIR
    toggles to open its window (or null) and where that came from, and
    the switches on its device for the card's picker.
    """
    connection.send_result(
        msg["id"],
        capture_receivers(
            hass, include_always_on=msg.get("include_always_on", False)
        ),
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/listen",
    vol.Required("receiver_entity_id"): str,
    vol.Required("on"): bool,
    # Software windows only (always-on radio receivers); a capture
    # device's window is its own, and these are ignored for it.
    vol.Optional("mode"): vol.In(("sliding", "single", "multiple")),
    vol.Optional("seconds"): vol.All(
        int, vol.Range(min=RF_SOFTWARE_WINDOW_MIN_S, max=RF_SOFTWARE_WINDOW_MAX_S)
    ),
})
@websocket_api.async_response
async def ws_receiver_listen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Open or close a capture device's window, or an always-on radio
    receiver's software window.

    Takes the receiver, never the entity to toggle: that is resolved
    from the receiver under the safety rule, so this door cannot toggle
    anything a capture device does not own or the user did not choose.
    An always-on radio receiver has no switch: its window is
    HAIR's own (rf_window.py), opened with ``mode`` and ``seconds``
    (sliding, 30 s by default; never past the five-minute ceiling).
    """
    from .receiver_window import RECEIVER_UNAVAILABLE_CODE
    from .rf_receive import is_always_on
    from .rf_window import rf_always_on

    receiver = msg["receiver_entity_id"]
    always_on = rf_always_on(hass)
    window = always_on.window(receiver) if always_on is not None else None
    if window is not None:
        if msg["on"]:
            # Unasked, the window opens as the user last set it on the
            # Sniffer's pickers (kept on the receiver's record).
            seconds, mode = _window_prefs(hass, receiver)
            window.open(msg.get("mode", mode), msg.get("seconds", seconds))
        else:
            window.close()
        connection.send_result(msg["id"], {"on": msg["on"], **window.state()})
        return
    if receiver.startswith("radio_frequency.") and is_always_on(hass.states.get(receiver)):
        # Heard from the moment it appears: this one has appeared but the
        # tracker has not caught up with it yet.
        connection.send_error(
            msg["id"], RECEIVER_UNAVAILABLE_CODE,
            f"{receiver} is not being heard yet",
        )
        return
    try:
        await async_set_listening(hass, msg["receiver_entity_id"], msg["on"])
    except CaptureDeviceError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    except ReceiverArmError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    except Exception as err:
        connection.send_error(msg["id"], "listen_failed", str(err))
        return
    # While it is open, what this receiver hears counts as recognized
    # (the receiver callback's answer, Home Assistant 2027.1).
    data = _get_first_entry_data(hass)
    monitor = data.get("signal_monitor") if data else None
    note = getattr(monitor, "window_opened" if msg["on"] else "window_closed", None)
    if note is not None:
        note(msg["receiver_entity_id"])
    connection.send_result(msg["id"], {"on": msg["on"]})


def _window_prefs(hass: HomeAssistant, receiver: str) -> tuple[int, str]:
    """The length and mode a receiver's software window opens with."""
    from homeassistant.helpers import entity_registry as er

    from .receiver_window import _store, default_window

    store = _store(hass)
    entry = er.async_get(hass).async_get(receiver)
    if store is None or entry is None:
        return default_window()
    return store.window_prefs(entry.id)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/window_prefs",
    vol.Required("receiver_entity_id"): str,
    vol.Required("seconds"): vol.All(
        int, vol.Range(min=RF_SOFTWARE_WINDOW_MIN_S, max=RF_SOFTWARE_WINDOW_MAX_S)
    ),
    vol.Required("mode"): vol.In(("sliding", "single", "multiple")),
})
@callback
def ws_receiver_window_prefs(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Keep the length and mode of a radio receiver's next software window.

    Set from the Sniffer's pickers on an always-on radio receiver's
    pill; applies to the next window, never the open one. Kept
    on the receiver's CaptureReceiverStore record (registry entry id),
    so a rename keeps it and every browser shows the same. A capture
    device's settings are its own entities, which the panel sets
    directly, so it is refused here.
    """
    from homeassistant.helpers import entity_registry as er

    from .receiver_window import _store, says_capture
    from .rf_receive import is_rf_receiver_state

    receiver = msg["receiver_entity_id"]
    state = hass.states.get(receiver)
    if not receiver.startswith("radio_frequency.") or (
        state is not None and not is_rf_receiver_state(state)
    ):
        connection.send_error(
            msg["id"], "unknown_receiver", f"{receiver} is not a radio receiver"
        )
        return
    if state is not None and says_capture(state):
        connection.send_error(
            msg["id"], "capture_device",
            f"{receiver} is a capture device; its own entities set its window",
        )
        return
    store = _store(hass)
    entry = er.async_get(hass).async_get(receiver)
    if store is None or entry is None:
        connection.send_error(
            msg["id"], "not_registered", f"{receiver} has no registry entry"
        )
        return
    store.set_window_prefs(entry.id, msg["seconds"], msg["mode"])
    seconds, mode = store.window_prefs(entry.id)
    connection.send_result(msg["id"], {"window_seconds": seconds, "window_mode": mode})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/hardware/facts",
})
@callback
def ws_hardware_facts(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The one fact each hardware row shows on the Devices tab.

    ``heard``: receiver entity id to when HAIR last took a code from it
    (a new row, a known row counting up, or a trigger match; never
    noise, a dropped radio code or an echo of HAIR's own send).
    ``sent``: emitter entity id to when HAIR last sent through it. Both
    in memory since HAIR started, so an entity HAIR has not heard or
    used since then is absent, and the card leaves its column blank.
    """
    data = _get_first_entry_data(hass)
    monitor = data.get("signal_monitor") if isinstance(data, dict) else None
    if monitor is None:
        connection.send_result(msg["id"], {"heard": {}, "sent": {}})
        return
    connection.send_result(msg["id"], monitor.hardware_facts())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/transmitters",
    vol.Optional("frequency_hz"): vol.All(int, vol.Range(min=1)),
})
@callback
def ws_rf_transmitters(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Every radio transmitter, for the emitter picker (RF send, T2).

    Each item names the transmitter, the ranges it declares, its one
    frequency when it is fixed, and, when ``frequency_hz`` is asked,
    whether it can send that frequency by the send path's own rule
    (``rf_send.transmitter_fit``). An empty list when the radio
    frequency platform is not loaded.
    """
    connection.send_result(msg["id"], transmitter_items(hass, msg.get("frequency_hz")))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/rf/subscribe",
})
@callback
def ws_rf_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The always-on radio receivers' windows and counters, live.

    The result is a snapshot, one item per receiver HAIR is hearing as
    always-on; then one event per change for one receiver, in the same
    shape: at once for a window opening, closing or moving its end, at
    most once a second for counters alone. A receiver HAIR stops hearing
    (gone, unavailable, or now a capture device) sends a last item with
    ``counters: null``.
    """
    from .rf_window import rf_always_on

    always_on = rf_always_on(hass)
    if always_on is None:
        connection.send_result(msg["id"], [])
        return
    msg_id = msg["id"]
    unsubscribe = always_on.subscribe(
        lambda item: connection.send_event(msg_id, item)
    )
    connection.subscriptions[msg_id] = unsubscribe
    connection.send_result(msg_id, always_on.snapshot())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/capture_switch",
    vol.Required("receiver_entity_id"): str,
    vol.Required("entity_id"): str,
})
@callback
def ws_set_capture_switch(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Choose what opens a capture device's window (the card's picker).

    Only a switch or an input_boolean; the choice is kept by the
    receiver's registry entry id. A receiver that declares a valid
    capture_switch is refused with ``capture_switch_declared``: its
    switch is final (owner ruling, 2026-10-20).
    """
    try:
        set_choice(hass, msg["receiver_entity_id"], msg["entity_id"])
    except CaptureDeviceError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"], {"entity_id": msg["entity_id"]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/receivers/hold_for",
    vol.Required("receiver_entity_id"): str,
    # The receiver it times holds for; null unpairs it.
    vol.Required("main_entity_id"): vol.Any(str, None),
    # Unpairing a suggestion: the suggested receiver, so it is not
    # suggested again.
    vol.Optional("declined"): vol.Any(str, None),
})
@callback
def ws_set_hold_for(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pair a receiver as another's hold timing, or unpair it (hold_ear.py).

    Only an always-on infrared receiver on the main receiver's own
    device; anything else is refused with ``hold_not_pairable``.
    """
    from .hold_ear import hold_main, set_hold_for

    receiver = msg["receiver_entity_id"]
    try:
        set_hold_for(
            hass, receiver, msg["main_entity_id"], declined=msg.get("declined")
        )
    except CaptureDeviceError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(
        msg["id"], {"receiver_entity_id": receiver, "hold_for": hold_main(hass, receiver)}
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/sniffer/status",
})
@websocket_api.async_response
async def ws_get_sniffer_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return Sniffer status so the empty state can explain itself.

    ``has_receivers`` is False when no native receiver is currently
    subscribed and no ESPHome bridge has fired this session, which means
    "no receiver is set up" rather than "no signals seen yet". Receivers
    are tracked dynamically (v0.5.8 hot-plug), so this can flip to True
    without a reload; known cosmetic limitation: the frontend fetches it
    on load only, so after a hot-plug the empty state persists until a
    tab refresh -- and once a signal actually arrives, the device-count
    gate bypasses the empty state anyway.
    """
    data = _get_first_entry_data(hass)
    has_receivers = False
    if data is not None:
        monitor: SignalMonitor = data["signal_monitor"]
        has_receivers = monitor.has_receivers
    connection.send_result(msg["id"], {"has_receivers": has_receivers})


# --- Code database picker ---


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/codes/brands",
})
@websocket_api.async_response
async def ws_codes_get_brands(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the picker tree (brand -> codebook -> function): installed
    infrared-protocols codebooks intermixed with local wigs from the
    closet, each codebook tagged ``source: "library" | "local"`` so the
    picker can dot provenance without splitting the alphabet."""
    from .code_library import get_combined_tree

    # Walks the codebook package on disk, imports modules, and scans the
    # wig folder, so it is offloaded to the executor.
    tree = await hass.async_add_executor_job(
        get_combined_tree, hass.config.config_dir
    )
    connection.send_result(msg["id"], tree)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/codes/import-remote",
    vol.Required("codebook_id"): vol.All(str, vol.Length(max=200)),
    vol.Optional("name"): vol.All(str, vol.Length(max=200)),
    vol.Optional("function_ids"): [vol.All(str, vol.Length(max=200))],
    # Cold Cuts second half (2026-07-29): the gated matrix clip. Only
    # meaningful for wig ids whose wig carries a climate block; the
    # gate defaults closed so 2,689 Clipper rows are always an explicit
    # choice.
    vol.Optional("include_matrix", default=False): bool,
})
@websocket_api.async_response
async def ws_codes_import_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Materialize a codebook OR a local wig into a clipped remote, one
    signal per function, each aliased to its function name and (when the
    code decodes) pre-populated with its protocol identity for canonical
    transmit. Wig imports decode FRESH here (raw-first contract) and
    collapse onto an existing same-named clipped remote instead of
    minting a twin (wigs.md section 6). With ``include_matrix`` a
    matrix wig's cells and power codes come along, named by the display
    grammar, and the remote is stamped with wig provenance for the
    adopt signpost (owner ruling CC5)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    from .code_library import (
        codebook_label,
        materialize_codebook,
        materialize_wig,
        parse_wig_id,
    )

    source_wig: dict[str, Any] | None = None
    wig_filename = parse_wig_id(msg["codebook_id"])
    if wig_filename is not None:
        from .wig_store import load_wig

        include_matrix = msg.get("include_matrix", False)
        # Mint-time naming (unit ruling 2026-07-29): clipped cell
        # names freeze in the install's unit as of THIS moment.
        from .wig_climate import unit_letter

        display_unit = unit_letter(hass.config.units.temperature_unit)
        # Both calls do file I/O and fresh decode; off the event loop.
        entries = await hass.async_add_executor_job(
            materialize_wig,
            hass.config.config_dir,
            msg["codebook_id"],
            msg.get("function_ids"),
            include_matrix,
            display_unit,
        )
        wig = await hass.async_add_executor_job(
            load_wig, hass.config.config_dir, wig_filename
        )
        default_name = wig.name if wig else "Imported Remote"
        merge = True
        if include_matrix and wig is not None and wig.climate is not None:
            from .wig_format import cells_content_hash

            # The stamp the adopt signpost resolves at list time
            # (owner ruling CC5): filename for the cheap check, cells
            # hash for the rename-safe fallback. Hashing a worst-case
            # matrix serializes megabytes; executor, not loop.
            cells_hash = await hass.async_add_executor_job(
                cells_content_hash, wig.climate
            )
            source_wig = {
                "filename": wig_filename,
                "cells_hash": cells_hash,
            }
    else:
        # materialize_codebook imports library modules from disk; keep it
        # off the event loop.
        entries = await hass.async_add_executor_job(
            materialize_codebook, msg["codebook_id"], msg.get("function_ids")
        )
        default_name = codebook_label(msg["codebook_id"]) or "Imported Remote"
        merge = False
    if not entries:
        connection.send_error(
            msg["id"], "no_codes", "No usable codes for that selection"
        )
        return
    monitor: SignalMonitor = data["signal_monitor"]
    name = msg.get("name") or default_name
    result = await monitor.import_manual_remote(
        name, entries, merge_existing=merge, source_wig=source_wig
    )
    connection.send_result(msg["id"], result)


# --- Signal Monitor (Unknown Devices) ---


def _assignment_index(
    hair_devices: list[IRDevice],
) -> list[tuple[SignalIdentity, dict[str, str]]]:
    """List every HAIR command as ``(identity, assignment payload)``.

    A catalog signal is "assigned" when a HAIR device command re-encodes to
    the same identity. ``IRCommand`` carries no stored fingerprint, so it is
    computed here exactly as ``storage._rebuild_command_index`` does. The
    payload is structured (v0.6.6, assigned popover): ``device_id`` and
    ``command_id`` give the frontend a click-through navigation target,
    ``device_name`` / ``command_name`` render the popover rows. (Pre-0.6.6
    this was a bare ``"<device>.<command>"`` tooltip string.)

    Tiered identity (v0.5.8 unified identity): matching is the exact
    pairwise rule via ``SignalIdentity.same_as`` in
    ``_augment_signals_with_assignments`` -- a linear scan rather than a
    dict, because the deciding tier depends on which layers BOTH sides
    carry, which no single-key index expresses (a hash-only capture must
    still reach a decoded command at tier 2 across a Sony fingerprint
    flip). Command counts are small and this runs on the per-device fetch,
    so the scan is cheap; correctness of the dot beats micro-optimization.
    """

    entries: list[tuple[SignalIdentity, dict[str, str]]] = []
    for device in hair_devices:
        for command in device.commands:
            if is_group(command):
                continue  # no code to assign (grouped-signals.md)
            # Per-command resilience (GH #108): one unreadable command
            # used to abort this walk, and with it the Sniffer list, the
            # wig list and every page that shows an assignment dot.
            try:
                fp = canonical_fingerprint(
                    command.protocol, command.code, command.raw_timings
                )
            except Exception:
                _LOGGER.warning(
                    "Skipping command '%s' (%s) on device '%s' (%s) while "
                    "building the assignment index: its identity could not "
                    "be computed from its stored code",
                    getattr(command, "name", "?"),
                    getattr(command, "id", "?"),
                    getattr(device, "name", "?"),
                    getattr(device, "id", "?"),
                )
                continue
            if not fp:
                continue
            entries.append((
                SignalIdentity(
                    command.decoded_fingerprint, command.byte_hash, fp
                ),
                {
                    "device_id": device.id,
                    "device_name": device.name,
                    "command_id": command.id,
                    "command_name": command.name,
                },
            ))
    return entries


def _augment_signals_with_assignments(
    device_dict: dict[str, Any],
    assignment_index: list[tuple[SignalIdentity, dict[str, str]]],
) -> None:
    """Annotate each serialized signal with its assignment count + list.

    Mutates ``device_dict['signals']`` in place, adding ``assignment_count``
    and ``assigned_to`` (dots polish, v0.5.7; structured payloads for the
    assigned popover as of v0.6.6). Matching is the tiered
    identity rule (v0.5.8 unified identity, ``SignalIdentity.same_as``):
    assigning one sub-threshold button (Sony et al) lights the green dot
    on that row only, and the dot survives the row's coarse fingerprint
    flipping across the classification boundary, matching the trigger and
    known-command matchers.
    """
    from .identity import SignalIdentity

    for sig in device_dict.get("signals", []):
        ident = SignalIdentity(
            sig.get("decoded_fingerprint"),
            sig.get("byte_hash"),
            sig.get("fingerprint") or "",
        )
        assigned = [
            label
            for cmd_ident, label in assignment_index
            if ident.same_as(cmd_ident)
        ]
        sig["assignment_count"] = len(assigned)
        sig["assigned_to"] = assigned


def _linked_hair_devices(
    device,
    assignment_index: list[tuple[SignalIdentity, dict[str, str]]],
    hair_by_id: dict[str, Any],
) -> list[dict[str, str]]:
    """The HAIR devices this catalog remote feeds, by identity.

    Union of the stored promote link (resolved live by id, so renames
    on either side never break it -- the GH promote-rename anomaly) and
    every device any of the remote's signals is assigned into (the
    many-to-many truth: one universal remote can feed several HAIR
    devices). Deleted devices drop out naturally because resolution
    fails.
    """
    linked: dict[str, str] = {}
    if device.promoted_to:
        target = hair_by_id.get(device.promoted_to)
        if target is not None:
            linked[target.id] = target.name
    for sig in device.signals:
        identity = SignalIdentity(
            sig.decoded_fingerprint, sig.byte_hash, sig.fingerprint
        )
        for entry_identity, payload in assignment_index:
            if identity.same_as(entry_identity):
                linked[payload["device_id"]] = payload["device_name"]
    return [
        {"device_id": did, "device_name": name}
        for did, name in linked.items()
    ]


def _trigger_assignment_index(
    triggers: list[IRTrigger],
    remotes_by_id: dict[str, TriggerRemote],
) -> list[tuple[SignalIdentity, dict[str, str]]]:
    """List every named-remote trigger as ``(identity, remote payload)``.

    The trigger-side sibling of ``_assignment_index`` (signpost 3,
    Track 2 item 4 / item 0.1's "remote half" of the combined USE-dot
    count). Unlike ``IRCommand``, ``IRTrigger`` already stores its
    identity fields (``signal_fingerprint`` / ``byte_hash`` /
    ``decoded_fingerprint``) at creation, so no ``EventParser`` recompute
    is needed here. Drawer-owned triggers (``trigger_remote_id is None``)
    are excluded -- the HAIR Triggers drawer is not a Remote, and a
    catalog remote or wig already showing linked there would otherwise
    double-count it under the combined dot.
    """
    entries: list[tuple[SignalIdentity, dict[str, str]]] = []
    for trig in triggers:
        if not trig.trigger_remote_id:
            continue
        remote = remotes_by_id.get(trig.trigger_remote_id)
        if remote is None:
            continue
        entries.append((
            SignalIdentity(
                trig.decoded_fingerprint, trig.byte_hash,
                trig.signal_fingerprint,
            ),
            {"remote_id": remote.id, "remote_name": remote.name},
        ))
    return entries


def _linked_hair_remotes(
    device,
    trigger_index: list[tuple[SignalIdentity, dict[str, str]]],
    remotes_by_id: dict[str, TriggerRemote],
) -> list[dict[str, str]]:
    """The named Remotes this catalog remote feeds, by identity.

    The remote-side sibling of ``_linked_hair_devices`` (signpost 3,
    Track 2 item 4). Same union shape: the stored promote link
    (``UnknownDevice.promoted_to_remote``, resolved live by id so a
    rename on either side never breaks it -- the GH promote-rename
    anomaly, remote half) plus every named Remote any of this catalog
    remote's signals is assigned into as a trigger.
    """
    linked: dict[str, str] = {}
    if device.promoted_to_remote:
        target = remotes_by_id.get(device.promoted_to_remote)
        if target is not None:
            linked[target.id] = target.name
    for sig in device.signals:
        identity = SignalIdentity(
            sig.decoded_fingerprint, sig.byte_hash, sig.fingerprint
        )
        for entry_identity, payload in trigger_index:
            if identity.same_as(entry_identity):
                linked[payload["remote_id"]] = payload["remote_name"]
    return [
        {"remote_id": rid, "remote_name": name}
        for rid, name in linked.items()
    ]


def _unknown_device_summary(device) -> dict[str, Any]:
    """Build a summary dict for an unknown device."""
    return {
        "id": device.id,
        "fingerprint": device.fingerprint,
        "protocol": device.protocol,
        "device_address": device.device_address,
        "label": device.label,
        # The rows the card shows: a code no rule names on a card whose
        # buttons were recognized is kept and not shown (``unnamed_row``).
        "signal_count": sum(not unnamed_row(device, s) for s in device.signals),
        "hit_count": device.hit_count,
        "first_seen": device.first_seen,
        "last_seen": device.last_seen,
        "dismissed": device.dismissed,
        "source": device.source,
        "source_wig": dict(device.source_wig) if device.source_wig else None,
        **_unknown_device_medium(device),
    }


def _unknown_device_medium(device: Any) -> dict[str, Any]:
    """A radio remote's medium and carrier, for the Sniffer's row.

    Written only for radio, so an infrared summary is unchanged. The
    carrier is that of the most recently heard signal that has one.
    """

    if getattr(device, "medium", None) != MEDIUM_RF:
        return {}
    heard = [
        s for s in device.signals
        if isinstance(getattr(s, "rf_frequency_hz", None), int)
    ]
    heard.sort(key=lambda s: s.last_seen or "", reverse=True)
    return {
        "medium": MEDIUM_RF,
        "rf_frequency_hz": heard[0].rf_frequency_hz if heard else None,
        # Rows on more than one band: the header says "Mixed bands" and
        # each row shows its own.
        "rf_mixed": len({band_mhz(s.rf_frequency_hz) for s in heard}) > 1,
        # "suspected" when every press of the remote is different.
        "rolling_state": getattr(device, "rolling_state", None),
        # Recognize Remote recognized its buttons; the user closed the
        # card's "every press is different" line.
        "rf_recognized": bool(getattr(device, "rf_recognized", False)),
        "rolling_notice_dismissed": bool(
            getattr(device, "rolling_notice_dismissed", False)
        ),
    }


def _resolve_source_wig_states(
    config_dir: str, stamps: list[dict[str, Any]]
) -> list[tuple[str, str | None]]:
    """Resolve clip stamps against the closet: present/renamed/gone.

    The adopt signpost's live check (owner ruling CC5, 2026-07-29),
    rename-safe by design: filename first (one cheap directory glob,
    no parsing), then ``cells_content_hash`` over the closet's PARSED
    matrix wigs -- a wig the user renamed still points home because
    its cells did not change. Anything else is honestly "gone".

    Blocking file I/O; callers run this on the executor. The hash
    index is built lazily and at most once per call, so a list where
    every stamped file still exists never parses a single wig.
    """
    from .wig_format import WIG_SUFFIX, cells_content_hash
    from .wig_store import scan_wigs, wigs_dir

    directory = wigs_dir(config_dir)
    names: set[str] = set()
    if directory.is_dir():
        names = {p.name for p in directory.glob(f"*{WIG_SUFFIX}")}
    hash_index: dict[str, str] | None = None
    out: list[tuple[str, str | None]] = []
    for stamp in stamps:
        filename = stamp.get("filename")
        if filename and filename in names:
            out.append(("present", filename))
            continue
        if hash_index is None:
            hash_index = {}
            for loaded in scan_wigs(config_dir).wigs:
                if loaded.wig.climate is None:
                    continue
                # setdefault: on a hash tie the name-sorted scan's
                # first file wins, deterministically.
                hash_index.setdefault(
                    cells_content_hash(loaded.wig.climate),
                    loaded.path.name,
                )
        renamed = hash_index.get(stamp.get("cells_hash") or "")
        if renamed is not None:
            out.append(("renamed", renamed))
        else:
            out.append(("gone", None))
    return out


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/devices",
    vol.Optional("include_dismissed", default=False): bool,
    vol.Optional("min_hits"): vol.Any(int, None),
    # "echo" serves the Mirror tab its synthetic device (v0.6.6). The
    # clear and reorder commands deliberately do NOT accept "echo": the
    # Mirror is a log -- it has no clear-all and no manual order.
    vol.Optional("source"): vol.Any(
        "sniffed", "manual", "plucked", "echo", None
    ),
})
@websocket_api.async_response
async def ws_get_unknown_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return unknown devices sorted by activity."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_result(msg["id"], [])
        return
    monitor: SignalMonitor = data["signal_monitor"]
    devices = monitor.get_unknown_devices(
        include_dismissed=msg.get("include_dismissed", False),
        min_hits=msg.get("min_hits"),
        source=msg.get("source"),
    )
    store = data.get("store")
    hair_devices = store.get_all_devices() if store else []
    index = _assignment_index(hair_devices)
    hair_by_id = {d.id: d for d in hair_devices}
    # Item 0.1's remote half: same shape, trigger-remote side.
    trigger_remotes = store.get_all_trigger_remotes() if store else []
    remotes_by_id = {r.id: r for r in trigger_remotes}
    all_triggers = store.get_all_triggers() if store else []
    trigger_index = _trigger_assignment_index(all_triggers, remotes_by_id)
    summaries = []
    for d in devices:
        summary = _unknown_device_summary(d)
        # A rolling remote's card: its family, address and pairing.
        summary["rolling"] = monitor.rolling_card_info(d)
        if summary.get("medium") == MEDIUM_RF:
            # Where a Recognize Remote session on the card stands.
            summary["recognize"] = _recognize_state(monitor, d.id)
            summary["rf_unnamed_run"] = _unnamed_run(monitor, d.id)
            summary["recognize_again"] = _recognize_again(monitor, d.id)
        # ONE combined, kind-tagged list (owner ruling, coding-plan.md
        # section 0 item 1): no per-kind split in the payload shape for
        # the UI to un-merge.
        summary["linked_devices"] = [
            {**entry, "kind": "device"}
            for entry in _linked_hair_devices(d, index, hair_by_id)
        ] + [
            {**entry, "kind": "remote"}
            for entry in _linked_hair_remotes(d, trigger_index, remotes_by_id)
        ]
        summaries.append(summary)
    # Adopt signpost (Cold Cuts second half, owner ruling CC5):
    # resolve wig provenance ONLY for remotes carrying the clip stamp,
    # so the everyday list call pays nothing. File I/O on the executor.
    stamped = [
        (i, d.source_wig)
        for i, d in enumerate(devices)
        if d.source_wig
    ]
    if stamped:
        states = await hass.async_add_executor_job(
            _resolve_source_wig_states,
            hass.config.config_dir,
            [stamp for _i, stamp in stamped],
        )
        for (i, _stamp), (state, filename) in zip(
            stamped, states, strict=True
        ):
            summaries[i]["source_wig_state"] = state
            if filename is not None:
                summaries[i]["source_wig_filename"] = filename
    connection.send_result(msg["id"], summaries)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/device",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_get_unknown_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return a single unknown device with all its signals."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    device = monitor.get_unknown_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Unknown device not found")
        return
    result = device.to_dict()
    result["rolling"] = monitor.rolling_card_info(device)
    if getattr(device, "medium", None) == MEDIUM_RF:
        result["rf_recognized"] = bool(device.rf_recognized)
        result["rolling_notice_dismissed"] = bool(device.rolling_notice_dismissed)
        result["recognize"] = _recognize_state(monitor, device.id)
        result["rf_unnamed_run"] = _unnamed_run(monitor, device.id)
        result["recognize_again"] = _recognize_again(monitor, device.id)
        _mark_unnamed(device, result.get("signals"))
    _augment_rf_family(result.get("signals"))
    _mark_suspected(device, result.get("signals"), data.get("signal_store"))
    # Annotate each signal with its HAIR-command assignment count for the green
    # Assign dot (dots polish, v0.5.7). Non-critical enrichment: if the HAIR
    # store is not wired, the signals simply carry no assignment info.
    store = data.get("store")
    if store is not None:
        _augment_signals_with_assignments(
            result, _assignment_index(store.get_all_devices())
        )
    connection.send_result(msg["id"], result)


def mirror_heard_rows(
    devices: list[Any],
    hair_store: Any,
) -> list[dict[str, Any]]:
    """The Mirror's heard rows: known buttons, as the Sniffer counts them.

    A heard row is a catalog row that an enabled trigger answers to, so
    a button on a Remote or in HAIR Triggers. Its count, last-heard time
    and receivers are the Sniffer row's own (``hit_count``, ``last_seen``,
    ``last_heard_by``): nothing here is stored. The Mirror's own rows are
    sends, never heard rows, and a row never heard (a hand-made row with
    no presses yet) has nothing to show. ``devices`` is what the Sniffer
    shows, so a remote the user has hidden is left out with it.
    """
    from .identity import norm_fingerprint_of_code

    rows: list[dict[str, Any]] = []
    for device in devices:
        if device.fingerprint == MIRROR_DEVICE_FP:
            continue
        for signal in device.signals:
            if signal.hit_count <= 0:
                continue
            triggers = hair_store.get_triggers_for_signal(
                signal.protocol,
                signal.code,
                signal.fingerprint,
                signal.byte_hash,
                signal.decoded_fingerprint,
                norm_fingerprint_of_code(signal.code)
                if not signal.decoded_fingerprint else None,
                signal.decode_covers,
            )
            if not triggers:
                continue
            first = triggers[0]
            remote = (
                hair_store.get_trigger_remote(first.trigger_remote_id)
                if first.trigger_remote_id else None
            )
            row = signal.to_dict()
            _mark_suspected(device, [row])
            rows.append({
                "device_id": device.id,
                "device_label": device.label,
                "signal": row,
                "trigger_id": first.id,
                "trigger_name": first.name,
                "trigger_ids": [t.id for t in triggers],
                # None is the HAIR Triggers drawer, under its own name.
                "remote_id": remote.id if remote is not None else None,
                "remote_name": (
                    remote.name if remote is not None
                    else hair_store.get_trigger_drawer_name()
                ),
            })
    return rows


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/mirror/heard",
})
@websocket_api.async_response
async def ws_mirror_heard(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the Mirror's heard rows (mirror_heard_rows)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    store = data.get("store")
    if store is None:
        connection.send_result(msg["id"], [])
        return
    rows = mirror_heard_rows(
        monitor.get_unknown_devices(include_dismissed=False, min_hits=0),
        store,
    )
    signals = [row["signal"] for row in rows]
    _augment_rf_family(signals)
    _augment_signals_with_assignments(
        {"signals": signals}, _assignment_index(store.get_all_devices())
    )
    connection.send_result(msg["id"], rows)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/mirror/presses",
    vol.Required("trigger_id"): str,
})
@websocket_api.async_response
async def ws_mirror_presses(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A heard button's recent presses, read only from Home Assistant's
    history of its Button entity (press_history.py). Nothing is stored."""
    from .press_history import recent_presses

    try:
        result = await recent_presses(hass, msg["trigger_id"])
    except Exception as err:  # a recorder that cannot answer now
        connection.send_error(msg["id"], "presses_failed", str(err))
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/dismiss",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_dismiss_unknown(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Dismiss an unknown device (hide from list)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    if not monitor.dismiss_device(msg["device_id"]):
        connection.send_error(msg["id"], "not_found", "Unknown device not found")
        return
    connection.send_result(msg["id"], {"dismissed": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/undismiss",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_undismiss_unknown(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Restore a dismissed unknown device."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    if not monitor.undismiss_device(msg["device_id"]):
        connection.send_error(msg["id"], "not_found", "Unknown device not found")
        return
    connection.send_result(msg["id"], {"undismissed": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/assign",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
    vol.Required("hair_device_id"): str,
    vol.Required("command_name"): str,
    vol.Optional("command_category", default="custom"): str,
    vol.Optional("send_count"): vol.All(
        int, vol.Range(min=1, max=MAX_SEND_COUNT)
    ),
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
    vol.Optional("repeat_count"): vol.All(
        int, vol.Range(min=0, max=MAX_DITTO_COUNT)
    ),
})
@websocket_api.async_response
async def ws_assign_signal(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Assign an unknown signal as a named command on a HAIR device."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    source_signal = _signal_by_ids(
        data, msg["device_id"], msg["signal_id"]
    )
    # The one place a saved spacing is checked (GH #151). Refused
    # before anything is written, so a row never lands holding a value
    # its own editor would reject.
    spacing, spacing_error = _check_send_spacing(
        hass, msg.get("send_spacing_ms"),
        send_count=msg.get("send_count") or getattr(source_signal, "send_count", 1),
        inner=_spacing_block(
            None, source_signal,
            repeat_count=msg.get("repeat_count"),
        ),
        emitter_entity_ids=_spacing_emitters_for(hass, msg["hair_device_id"]),
    )
    if spacing_error is not None:
        connection.send_error(msg["id"], spacing_error[0], spacing_error[1])
        return
    result = await monitor.assign_signal(
        msg["device_id"],
        msg["signal_id"],
        msg["hair_device_id"],
        msg["command_name"],
        msg.get("command_category", "custom"),
        send_count=msg.get("send_count"),
        repeat_count=msg.get("repeat_count"),
        send_spacing_ms=spacing,
        set_send_spacing="send_spacing_ms" in msg,
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "assign_failed"),
            result.get("error", "Assign failed"),
        )
        return
    # The assign path does not run the action auto-map the learn path does;
    # apply it now so a standard-action command (Fan: Auto, etc.) maps and
    # the device's entities refresh.
    device_manager: DeviceManager = data["device_manager"]
    await device_manager.async_apply_auto_map(
        msg["hair_device_id"], result["command_id"]
    )
    connection.send_result(msg["id"], {
        "assigned": True,
        "command_id": result["command_id"],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/test",
    vol.Required("signal_id"): str,
    vol.Optional("emitter_entity_id"): str,
})
@websocket_api.async_response
async def ws_test_signal(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send an unknown signal through an emitter for verification."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return

    monitor: SignalMonitor = data["signal_monitor"]
    # The row's medium picks which emitters can send it (RF send, T2):
    # an infrared row through an infrared emitter, a radio row through a
    # radio transmitter. An unknown signal id falls through to the
    # monitor, which says signal_not_found as before.
    signal = None
    for remote in monitor._signal_store.get_all_devices():
        signal = remote.get_signal_by_id(msg["signal_id"])
        if signal is not None:
            break
    medium = MEDIUM_RF if getattr(signal, "medium", None) == MEDIUM_RF else MEDIUM_IR

    emitter_id = msg.get("emitter_entity_id")
    named = emitter_medium(emitter_id) if emitter_id else None
    if signal is not None and named is not None and named != medium:
        connection.send_error(
            msg["id"], EMITTER_WRONG_MEDIUM,
            f"{emitter_id} cannot send a "
            + ("radio" if medium == MEDIUM_RF else "infrared") + " code",
        )
        return
    if not emitter_id:
        # Default to the first emitter of the row's medium configured on
        # any HAIR device.
        store = data["store"]
        for dev in store.get_all_devices():
            mine = of_medium(list(dev.emitter_entity_ids), medium)
            if mine:
                emitter_id = mine[0]
                break
    if not emitter_id:
        connection.send_error(msg["id"], "no_emitter", "No emitter entity configured")
        return

    result = await monitor.test_signal(
        msg["signal_id"], emitter_id
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "test_failed"),
            result.get("error", "Test failed"),
        )
        return
    # A radio Test says what went on the air (addendum a): the carrier,
    # and whether a fixed transmitter sent its own instead of the row's.
    connection.send_result(msg["id"], {
        "sent": True,
        **{k: result[k] for k in ("frequency_hz", "substituted") if k in result},
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/rename",
    vol.Required("device_id"): str,
    vol.Required("label"): str,
})
@websocket_api.async_response
async def ws_rename_unknown(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Rename an unknown device with a user-friendly label."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    signal_store: SignalStore = data["signal_store"]
    device = signal_store.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Unknown device not found")
        return
    label = msg["label"].strip()
    device.label = label if label else None
    await signal_store.async_save()
    connection.send_result(msg["id"], {"label": device.label})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/assign-new-device",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
    vol.Required("device_name"): str,
    vol.Required("device_type"): str,
    vol.Required("emitter_entity_ids"): [str],
    vol.Required("command_name"): str,
    vol.Optional("command_category", default="custom"): str,
    vol.Optional("send_count"): vol.All(
        int, vol.Range(min=1, max=MAX_SEND_COUNT)
    ),
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
    vol.Optional("repeat_count"): vol.All(
        int, vol.Range(min=0, max=MAX_DITTO_COUNT)
    ),
})
@websocket_api.async_response
async def ws_assign_new_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a new HAIR device and assign an unknown signal atomically."""
    # Emitters are checked before anything is written (RF send, T2):
    # infrared emitters and radio transmitters, mixed, and nothing else.
    emitter_error = emitters_error(hass, list(msg["emitter_entity_ids"]))
    if emitter_error is not None:
        connection.send_error(msg["id"], *emitter_error)
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    source_signal = _signal_by_ids(
        data, msg["device_id"], msg["signal_id"]
    )
    # The one place a saved spacing is checked (GH #151). Refused
    # before anything is written, so a row never lands holding a value
    # its own editor would reject.
    spacing, spacing_error = _check_send_spacing(
        hass, msg.get("send_spacing_ms"),
        send_count=msg.get("send_count") or getattr(source_signal, "send_count", 1),
        inner=_spacing_block(
            None, source_signal,
            repeat_count=msg.get("repeat_count"),
        ),
        emitter_entity_ids=list(msg["emitter_entity_ids"]),
    )
    if spacing_error is not None:
        connection.send_error(msg["id"], spacing_error[0], spacing_error[1])
        return
    result = await monitor.assign_to_new_device(
        msg["device_id"],
        msg["signal_id"],
        msg["device_name"],
        msg["device_type"],
        list(msg["emitter_entity_ids"]),
        msg["command_name"],
        msg.get("command_category", "custom"),
        send_count=msg.get("send_count"),
        repeat_count=msg.get("repeat_count"),
        send_spacing_ms=spacing,
        set_send_spacing="send_spacing_ms" in msg,
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "assign_failed"),
            result.get("error", "Assign failed"),
        )
        return

    # Register HA device + entities now that both stores are persisted.
    device_mgr = data["device_manager"]
    new_device = result["device"]
    # Apply the action auto-map before creating entities, so the new device's
    # feature entities (e.g. an AC's fan/hvac modes) come up already mapped.
    command = new_device.get_command(result["command_id"])
    if command is not None:
        device_mgr._auto_map_command(new_device, command)
        device_mgr._store.update_device(new_device)
        await device_mgr._store.async_save()
    device_mgr._register_ha_device(new_device)
    await device_mgr._entity_factory.async_create_entities(new_device)

    connection.send_result(msg["id"], {
        "assigned": True,
        "device_id": result["device_id"],
        "command_id": result["command_id"],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/delete",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
})
@websocket_api.async_response
async def ws_delete_signal(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a single unknown signal."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.delete_signal(
        msg["device_id"], msg["signal_id"]
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "delete_failed"),
            result.get("error", "Delete failed"),
        )
        return
    connection.send_result(msg["id"], {
        "deleted": True,
        "device_removed": result.get("device_removed", False),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/clear",
    vol.Optional("source"): vol.Any("sniffed", "manual", "plucked", None),
})
@websocket_api.async_response
async def ws_clear_unknowns(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Wipe unknown signals. Optional ``source`` scopes it to one tab."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    monitor.clear_all(msg.get("source"))
    connection.send_result(msg["id"], {"cleared": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/set-alias",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
    vol.Required("alias"): str,
})
@websocket_api.async_response
async def ws_set_signal_alias(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set or clear the alias on a signal (Clips). Empty clears it."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.set_signal_alias(
        msg["device_id"], msg["signal_id"], msg["alias"]
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "set_alias_failed"),
            result.get("error", "Failed to set alias"),
        )
        return
    connection.send_result(msg["id"], {"alias": result["alias"]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/reorder",
    vol.Required("source"): vol.Any("sniffed", "manual", "plucked"),
    vol.Required("device_ids"): [str],
})
@websocket_api.async_response
async def ws_reorder_unknown_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder one tab's remotes (Sniffer or Clipper) to match the list."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    signal_store: SignalStore = data["signal_store"]
    try:
        signal_store.reorder_devices(msg["source"], list(msg["device_ids"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    await signal_store.async_save()
    connection.send_result(msg["id"], {"reordered": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/reorder",
    vol.Required("device_id"): str,
    vol.Required("signal_ids"): [str],
})
@websocket_api.async_response
async def ws_reorder_unknown_signals(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder the signals within one remote to match the id list."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    signal_store: SignalStore = data["signal_store"]
    device = signal_store.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Unknown device not found")
        return
    try:
        device.reorder_signals(list(msg["signal_ids"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    await signal_store.async_save()
    connection.send_result(msg["id"], {"reordered": True})


# --- Plucker (vendor code import) ---


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/list-vendors",
})
@websocket_api.async_response
async def ws_pluck_list_vendors(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return candidate pluckable blasters per the two-stage discovery."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    registry = data.get("pluckable_registry", [])
    vendors = pluck.list_vendors(hass, registry)
    # The Devices tab's Blasters section shows both kinds of source: the
    # replay-capable hardware discovered above, and the learned-code
    # stores this install has actually plucked. The second half is a
    # record, not a device, so it comes from the catalog store rather
    # than from discovery.
    signal_store: SignalStore = data["signal_store"]
    connection.send_result(
        msg["id"],
        {
            "vendors": vendors,
            "plucked_stores": signal_store.get_plucked_stores(),
        },
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/run",
    vol.Required("integration"): str,
    vol.Required("vendor_entity_id"): str,
    vol.Required("appliance"): str,
    vol.Required("command_name"): str,
})
@websocket_api.async_response
async def ws_pluck_run(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Fire a vendor send service at the HAIR Tweezer and return captures.

    The payload is either ``{"signals": [...]}`` or
    ``{"error": code, "message": text}``; both go back as a normal result so
    the Pluck dialog can render the inline error states (vendor_error,
    no_response, unknown).
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    registry = data.get("pluckable_registry", [])
    vendor_entry = next(
        (e for e in registry if e.get("integration") == msg["integration"]),
        None,
    )
    if vendor_entry is None:
        connection.send_error(
            msg["id"],
            "unknown_vendor",
            "No pluckable is registered for that integration",
        )
        return
    result = await pluck.run_pluck(
        hass,
        entry_data=data,
        vendor_entry=vendor_entry,
        vendor_entity_id=msg["vendor_entity_id"],
        appliance=msg["appliance"].strip(),
        command_name=msg["command_name"].strip(),
    )
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/create-blaster",
    vol.Required("vendor_entity_id"): str,
    vol.Required("appliance"): str,
    vol.Required("name"): str,
})
@websocket_api.async_response
async def ws_pluck_create_blaster(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a plucked blaster (vendor entity + appliance, both required)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    vendor_entity_id = msg["vendor_entity_id"].strip()
    appliance = msg["appliance"].strip()
    name = msg["name"].strip()
    if not vendor_entity_id or not appliance:
        connection.send_error(
            msg["id"], "invalid_input", "Vendor entity and appliance are required"
        )
        return
    monitor: SignalMonitor = data["signal_monitor"]
    device = await monitor.create_plucked_blaster(vendor_entity_id, appliance, name)
    connection.send_result(msg["id"], device.to_dict())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/create-signal",
    vol.Required("device_id"): str,
    vol.Required("pronto"): str,
    vol.Required("command_name"): str,
    vol.Optional("alias", default=""): str,
})
@websocket_api.async_response
async def ws_pluck_create_signal(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Persist a plucked signal onto a named plucked blaster."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    command_name = msg["command_name"].strip()
    if not command_name:
        connection.send_error(msg["id"], "invalid_name", "Command name is required")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.create_plucked_signal(
        msg["device_id"], msg["pronto"], command_name, msg.get("alias", "")
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "create_failed"),
            result.get("error", "Failed to create signal"),
        )
        return
    connection.send_result(msg["id"], result["signal"])


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/delete-blaster",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_pluck_delete_blaster(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a plucked blaster and its signals (delete-and-recreate model)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.delete_manual_remote(msg["device_id"])
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "delete_failed"),
            result.get("error", "Failed to delete blaster"),
        )
        return
    connection.send_result(msg["id"], {"deleted": True})


# --- Plucker: learned-code stores (0.10.3, mechanism two) ---
#
# Two commands, and they are deliberately lopsided. Listing is CHEAP and
# happens every time the dialog opens: counts only, no decoding, one
# file read per store. Importing is the expensive one and only happens
# when someone clicks a card.
#
# Per-item resilience throughout (the 0.10.2 rule): one unreadable store
# comes back carrying its receipt and never removes its siblings from
# the list, because a dialog that blanks tells the user nothing about
# what it could not read.


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/stores/list",
})
@websocket_api.async_response
async def ws_pluck_stores_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Discovered learned-code stores, counted but not decoded.

    Each entry carries store_id, integration, friendly_name (resolved
    from the config entry and, for Broadlink, the device registry, so a
    MAC is a lookup key and never something the user reads), the
    subdevice and code counts, the IR/RF split, and ``error``: null, or
    the receipt for a store that would not parse.

    ``sources`` rides along (constant-tab plan, 2026-08-27): every
    pluckable source this build knows and where each stands, whether or
    not it has a store here. It answers the empty tab's question --
    what COULD this install pluck -- which is a different question from
    ``stores``, and conflating the two is what hid the tab. It rides
    this response rather than arriving on a new command because the
    panel already makes this call.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    registry = data.get("pluckable_registry", [])
    stores = await pluck.list_stores(hass, registry, data.get("signal_store"))
    sources = await pluck.list_sources(hass, registry)
    connection.send_result(msg["id"], {"stores": stores, "sources": sources})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/stores/import",
    vol.Required("store_id"): str,
    vol.Optional("subdevice"): str,
})
@websocket_api.async_response
async def ws_pluck_stores_import(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Import one store, or one sub-device of it, and return the numbers.

    Without ``subdevice`` the whole store lands, as it always has. With
    it, one sub-device lands as one remote: the Plucker's ghosts pluck
    that way. ``subdevice`` is the key from ``stores/list`` exactly as
    sent, never trimmed, since it is a key in someone else's file.

    The result is the landing summary, so every clause the panel can
    print has a counter here (remotes, signals, washed, kept_raw,
    toggle_pairs, rf_imported, rf_rolling, rf_receipted, no_timings,
    already_present), plus
    ``device_ids``: the remotes this import landed on, new or already
    there. ``unknown_subdevice`` means the store no longer has it.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    registry = data.get("pluckable_registry", [])
    result = await pluck.run_store_pluck(
        hass,
        entry_data=data,
        registry=registry,
        store_id=msg["store_id"].strip(),
        subdevice=msg.get("subdevice"),
    )
    if "error" in result:
        connection.send_error(
            msg["id"], result["error"], result.get("message", "Pluck failed")
        )
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/pluck/stores/forget",
    vol.Required("record_id"): str,
})
@websocket_api.async_response
async def ws_pluck_stores_forget(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove a plucked store's Devices-tab row. The remotes stay.

    Deleting the record forgets where a set of remotes came from and
    nothing else, which is the existing blaster-delete semantics applied
    to a source that has no entity behind it. Re-plucking the same store
    brings the row back and, thanks to the tiered duplicate guard, adds
    no signals.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    signal_store: SignalStore = data["signal_store"]
    if not signal_store.remove_plucked_store(msg["record_id"]):
        connection.send_error(
            msg["id"], "not_found", "That plucked store record is already gone"
        )
        return
    await signal_store.async_save()
    connection.send_result(msg["id"], {"forgotten": True})


# --- Clips (manual remotes / signals) ---


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/clip/create-remote",
    vol.Required("name"): str,
})
@websocket_api.async_response
async def ws_clip_create_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a new clipped (manual) remote."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "invalid_name", "Remote name is required")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    device = await monitor.create_manual_remote(name)
    connection.send_result(msg["id"], device.to_dict())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/clip/create-signal",
    vol.Required("device_id"): str,
    # One code: an infrared Pronto (or a code the paste box turns into
    # one), or a radio code with its frequency (RF send, T6).
    vol.Exclusive("pronto", "code"): str,
    vol.Exclusive("rf_code", "code"): vol.All(str, vol.Length(max=200_000)),
    vol.Optional("rf_frequency_hz"): vol.All(
        int, vol.Range(min=1_000_000, max=10_000_000_000)
    ),
    vol.Optional("alias", default=""): str,
    vol.Optional("repeat_count"): vol.All(
        int, vol.Range(min=0, max=MAX_DITTO_COUNT)
    ),
    vol.Optional("send_count"): vol.All(
        int, vol.Range(min=1, max=MAX_SEND_COUNT)
    ),
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
    # The length the spacing was worked out against; null when the
    # editor does not know it. Bound-checked, never trusted as sent.
    vol.Optional("send_spacing_block_us"): object,
    vol.Optional("tx_force_raw"): bool,
})
@websocket_api.async_response
async def ws_clip_create_signal(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Validate and add a pasted signal to a clipped remote.

    A radio code (``rf_code``) is read as the radio editor reads one and
    takes no infrared knobs; a Pronto takes the infrared path as before.
    """
    if "rf_code" in msg:
        await _clip_create_rf_signal(hass, connection, msg)
        return
    if "pronto" not in msg:
        connection.send_error(
            msg["id"], "invalid_format", "Provide pronto or rf_code"
        )
        return
    if not _coerce_paste(connection, msg):
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    # The one place a saved spacing is checked (GH #151). Refused
    # before anything is written, so a row never lands holding a value
    # its own editor would reject.
    spacing, spacing_error = _check_send_spacing(
        hass, msg.get("send_spacing_ms"),
        send_count=msg.get("send_count"),
        inner=_spacing_block(
            msg["pronto"],
            repeat_count=msg.get("repeat_count"),
            tx_force_raw=msg.get("tx_force_raw"),
        ),
        emitter_entity_ids=_spacing_emitters_for(hass, None),
    )
    if spacing_error is not None:
        connection.send_error(msg["id"], spacing_error[0], spacing_error[1])
        return
    result = await monitor.create_manual_signal(
        msg["device_id"], msg["pronto"], msg.get("alias", ""),
        repeat_count=msg.get("repeat_count"),
        send_count=msg.get("send_count"),
        tx_force_raw=msg.get("tx_force_raw"),
        send_spacing_ms=spacing,
        send_spacing_block_us=msg.get("send_spacing_block_us"),
        set_send_spacing_block="send_spacing_block_us" in msg,
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "create_failed"),
            result.get("error", "Failed to create signal"),
        )
        return
    connection.send_result(msg["id"], {"signal": result["signal"]})


async def _clip_create_rf_signal(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The radio half of ``hair/clip/create-signal`` (RF send, T6)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.create_manual_rf_signal(
        msg["device_id"], msg["rf_code"],
        rf_frequency_hz=msg.get("rf_frequency_hz"),
        alias=msg.get("alias", ""),
        send_count=msg.get("send_count"),
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "create_failed"),
            result.get("error", "Failed to create signal"),
        )
        return
    connection.send_result(msg["id"], {"signal": result["signal"]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/set-tx-force-raw",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
    vol.Required("tx_force_raw"): bool,
})
@websocket_api.async_response
async def ws_signal_set_tx_force_raw(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Pin a catalog signal to raw replay, or unpin it.

    The Sniffer / Clipper twin of the device command's toggle. Setting it
    here is what lets the intent survive assign, export and adopt rather
    than dying on the clipped remote where the user found the problem.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(
            msg["id"], "not_configured", "HAIR not configured"
        )
        return
    monitor: SignalMonitor = data["signal_monitor"]
    ok = await monitor.set_signal_tx_force_raw(
        msg["device_id"], msg["signal_id"], msg["tx_force_raw"]
    )
    if not ok:
        connection.send_error(
            msg["id"], "not_found", "Signal not found"
        )
        return
    connection.send_result(msg["id"], {"tx_force_raw": msg["tx_force_raw"]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/edit-pronto",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
    vol.Required("pronto"): str,
    vol.Optional("alias"): vol.Any(str, None),
    vol.Optional("repeat_count"): vol.All(
        int, vol.Range(min=0, max=MAX_DITTO_COUNT)
    ),
    vol.Optional("send_count"): vol.All(
        int, vol.Range(min=1, max=MAX_SEND_COUNT)
    ),
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
    vol.Optional("send_spacing_block_us"): object,
})
@websocket_api.async_response
async def ws_unknown_signal_edit_pronto(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Edit a stored signal's Pronto in place, re-evaluated as a capture."""
    if not _coerce_paste(connection, msg):
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    edited_signal = _signal_by_ids(data, msg["device_id"], msg["signal_id"])
    # The one place a saved spacing is checked (GH #151). Refused
    # before anything is written, so a row never lands holding a value
    # its own editor would reject.
    spacing, spacing_error = _check_send_spacing(
        hass, msg.get("send_spacing_ms"),
        send_count=msg.get("send_count") or getattr(edited_signal, "send_count", 1),
        inner=_spacing_block(
            msg["pronto"], edited_signal,
            repeat_count=msg.get("repeat_count"),
        ),
        emitter_entity_ids=_spacing_emitters_for(hass, None),
    )
    if spacing_error is not None:
        connection.send_error(msg["id"], spacing_error[0], spacing_error[1])
        return
    result = await monitor.edit_signal_pronto(
        msg["device_id"], msg["signal_id"], msg["pronto"], msg.get("alias"),
        repeat_count=msg.get("repeat_count"),
        send_count=msg.get("send_count"),
        send_spacing_ms=spacing,
        set_send_spacing="send_spacing_ms" in msg,
        send_spacing_block_us=msg.get("send_spacing_block_us"),
        set_send_spacing_block="send_spacing_block_us" in msg,
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "edit_failed"),
            result.get("error", "Failed to edit signal"),
        )
        return
    connection.send_result(
        msg["id"],
        {"signal": result["signal"], "triggers": result["triggers"]},
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/clip/validate-pronto",
    vol.Required("pronto"): str,
    vol.Optional("repair"): str,
    # Raw timings, read as infrared at 38 kHz (the add window's pick).
    vol.Optional("as_infrared"): bool,
})
@websocket_api.async_response
async def ws_clip_validate_pronto(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Validate a Pronto string and return live feedback (no save).

    Paste acceptance, slice 1: a Tuya or Broadlink base64 code is read
    into Pronto first (``pasted_code``) and validated as that Pronto, so
    the editor sees the carrier, the pair count and the decode the stored
    code will have. Such a response carries ``source_format`` and a
    warning naming the assumed carrier; a Pronto paste gets neither and
    is answered exactly as before.

    A paste no reader takes but a known repair could
    (``pasted_code.PASTE_REPAIRS``) is refused as before and the response
    carries ``repair_offer``, the repair's id. Asking again with
    ``repair`` set to that id applies it, if the paste still matches, and
    the response is a converted one that also carries ``repaired``. A
    repaired Broadlink code gets the same carrier warning as any other.
    Nothing is saved here, and the save doors never repair.
    """
    pasted = coerce_pasted_code(
        msg["pronto"],
        apply_repair=msg.get("repair"),
        as_infrared=msg.get("as_infrared", False),
    )
    result = validate_pronto(pasted.pronto)
    if pasted.error:
        result.valid = False
        result.errors = [pasted.error]
        result.warnings = []
        result.frequency_khz = None
        result.burst_pair_count = None
    converted = pasted.source in CARRIER_NOTE
    if converted:
        result.warnings[0:0] = [CARRIER_NOTE[pasted.source], *pasted.notes]
    # Surface the recognized protocol (NEC today) during the paste scan, so
    # the dialog can show "Recognized as NEC". Decode lives here, not in the
    # pure validator. infrared-protocols is imported once at setup, so this
    # is CPU-only on an already-loaded module.
    recognized: str | None = None
    if result.valid:
        from .ir_command import ProntoCommand
        from .protocol_decode import decode_to_fields

        try:
            raw = ProntoCommand(result.normalized).get_raw_timings()
        except Exception:
            raw = None
        recognized = decode_to_fields(raw)[0]
    connection.send_result(msg["id"], {
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
        "frequency_khz": result.frequency_khz,
        "burst_pair_count": result.burst_pair_count,
        "normalized": result.normalized,
        "recognized_protocol": recognized,
        **({"source_format": pasted.source} if converted else {}),
        **({"repaired": pasted.repaired} if converted and pasted.repaired else {}),
        **({"repair_offer": pasted.repair_offer} if pasted.repair_offer else {}),
        # Which medium the text is (paste_medium), whatever this door made
        # of it: the Clipper's add window shows the other editor when the
        # paste is radio.
        **_medium_answer(msg["pronto"]),
    })


def _medium_answer(text: str) -> dict[str, str | None]:
    """``medium`` for a validate answer, and for raw timings, which can
    be either, ``guess``: the kind the add window shows first."""
    medium = medium_of(text)
    if medium == MEDIUM_EITHER:
        return {"medium": medium, "guess": timings_guess(text)}
    return {"medium": medium}


def _coerce_paste(
    connection: websocket_api.ActiveConnection | None,
    msg: dict[str, Any],
    key: str = "pronto",
) -> bool:
    """Swap a pasted Tuya or Broadlink base64 code in ``msg`` for Pronto.

    Every door that takes the code box's text runs this first, so the
    rest of the handler, and whatever it stores, only ever sees Pronto:
    the base64 text is not kept. Pronto, and text nothing can read, pass
    through untouched and meet the door's own validation exactly as
    before. The two refusals the helper owns (several codes in one
    paste, a Broadlink RF packet) are sent as ``invalid_pronto`` and
    return False; with no connection (an informational door) the text is
    simply left as it was.
    """
    text = msg.get(key)
    if not isinstance(text, str) or not text.strip():
        return True
    pasted = coerce_pasted_code(text)
    if pasted.error:
        if connection is None:
            return True
        connection.send_error(msg["id"], "invalid_pronto", pasted.error)
        return False
    msg[key] = pasted.pronto
    return True


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/update",
    vol.Required("device_id"): str,
    vol.Required("command_id"): str,
    vol.Optional("name"): str,
    vol.Optional("pronto"): str,
    # A radio command's code and frequency (RF send, T3).
    vol.Optional("rf_code"): str,
    vol.Optional("rf_frequency_hz"): vol.All(int, vol.Range(min=1_000_000, max=10_000_000_000)),
    vol.Optional("send_count"): vol.All(
        int, vol.Range(min=1, max=MAX_SEND_COUNT)
    ),
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
    # The length the spacing was worked out against; null when the
    # editor does not know it. Bound-checked, never trusted as sent.
    vol.Optional("send_spacing_block_us"): object,
    vol.Optional("repeat_count"): vol.All(
        int, vol.Range(min=0, max=MAX_DITTO_COUNT)
    ),
})
@websocket_api.async_response
async def ws_command_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Edit a device command's name and/or Pronto in place.

    Persists through ``async_update_device`` so the known-command index
    rebuilds and entity hooks fire; rewires a bound trigger on an S/L
    fingerprint change and cascades action mappings on a rename.
    """
    if not _coerce_paste(connection, msg):
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    device_manager: DeviceManager = data["device_manager"]
    trigger_manager: TriggerManager = data["trigger_manager"]

    # A porthole row edits the LATTICE, not just this record. Written
    # first: if the cell is gone the row is stale, and updating the
    # command anyway would leave a row claiming bytes no cell carries.
    cell = _porthole_cell(device_manager, msg["device_id"], msg["command_id"])
    if cell is not None and msg.get("pronto"):
        from .wig_climate import pronto_text_key

        matrix = await device_manager.async_get_matrix(msg["device_id"])
        before = next(
            (
                lattice_cell.pronto for lattice_cell in (
                    matrix.cells if matrix is not None else ()
                )
                if device_manager._cell_matches(lattice_cell, cell)
            ),
            None,
        )
        if not await device_manager.async_replace_cell(
            msg["device_id"], cell, msg["pronto"]
        ):
            connection.send_error(
                msg["id"], "cell_missing",
                "That cell is no longer in the device's matrix",
            )
            return
        # A lattice whose bytes changed says so like every other
        # writer's: the listener's index of this device still records
        # the old bytes at this cell, and the climate entity still holds
        # them. The editor sends the Pronto with every save, a rename
        # included, and an unchanged code is no reason to rebuild an
        # index, which on a large lattice is many seconds.
        if pronto_text_key(before) != pronto_text_key(msg["pronto"]):
            _signal_matrix_changed(hass, msg["device_id"])

    stored = _command_by_ids(data, msg["device_id"], msg["command_id"])
    # The one place a saved spacing is checked (GH #151). Refused
    # before anything is written, so a row never lands holding a value
    # its own editor would reject.
    spacing, spacing_error = _check_send_spacing(
        hass, msg.get("send_spacing_ms"),
        send_count=msg.get("send_count") or getattr(stored, "send_count", 1),
        inner=_spacing_block(
            msg.get("pronto"), stored,
            repeat_count=msg.get("repeat_count"),
        ),
        emitter_entity_ids=_spacing_emitters_for(hass, msg["device_id"]),
    )
    if spacing_error is not None:
        connection.send_error(msg["id"], spacing_error[0], spacing_error[1])
        return
    result = await device_manager.async_update_command(
        msg["device_id"],
        msg["command_id"],
        name=msg.get("name"),
        pronto=msg.get("pronto"),
        rf_code=msg.get("rf_code"),
        rf_frequency_hz=msg.get("rf_frequency_hz"),
        send_count=msg.get("send_count"),
        repeat_count=msg.get("repeat_count"),
        send_spacing_ms=spacing,
        set_send_spacing="send_spacing_ms" in msg,
        send_spacing_block_us=msg.get("send_spacing_block_us"),
        set_send_spacing_block="send_spacing_block_us" in msg,
        trigger_manager=trigger_manager,
    )
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "update_failed"),
            result.get("error", "Failed to update command"),
        )
        return
    connection.send_result(msg["id"], {
        "command": result["command"],
        "triggers": result["triggers"],
        "mappings_updated": result["mappings_updated"],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/validate",
    vol.Required("text"): vol.All(str, vol.Length(max=200_000)),
    vol.Optional("frequency_hz"): vol.All(int, vol.Range(min=1_000_000, max=10_000_000_000)),
})
@callback
def ws_rf_validate(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Read a pasted radio code for the editor, live (RF send, T3).

    Flipper ``.sub``, a list of signed timings, or Broadlink RF base64.
    Answers what the code would become: the frame, how many frames were
    found and agreed, the frequency and where it came from, the gap, the
    identity and the ``.sub`` text; or ``ok: false`` with a code
    (``rf-send-doors.md`` section 5). A refusal is a result, not an
    error, so the editor can say it under the box as the user types.
    """
    from . import rf_paste

    connection.send_result(
        msg["id"],
        {
            **rf_paste.validate(msg["text"], msg.get("frequency_hz")),
            # Which medium the text is (paste_medium), as the infrared
            # door says too, so the add window follows one answer.
            **_medium_answer(msg["text"]),
        },
    )


@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/receiver_tuning",
})
@callback
def ws_rf_receiver_tuning(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Every radio receiver's frequency row, for the Sniffer's frequency
    control: its form, ranges, presets, select and number, where it
    listens now and whether that can be trusted
    (``rf_receive.receiver_frequency``). The earlier chip's fields
    (``rf_tune.describe``) ride along in the same row."""
    from .rf_receive import receiver_frequency, rf_receiver_ids
    from .rf_tune import describe

    connection.send_result(msg["id"], {
        "receivers": [
            {**describe(hass, rid), **receiver_frequency(hass, rid)}
            for rid in rf_receiver_ids(hass)
        ],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/receiver_tune",
    vol.Required("receiver_entity_id"): str,
    vol.Optional("frequency_hz"): vol.All(int, vol.Range(min=1_000_000, max=10_000_000_000)),
    vol.Optional("option"): vol.All(str, vol.Length(min=1, max=255)),
})
@websocket_api.async_response
async def ws_rf_receiver_tune(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set where a radio receiver listens: ``frequency_hz`` (any value) or
    ``option`` (a preset by name, the only way to pick a sweep), exactly
    one of them.

    The answer is a result, not an error, so the control can say it:
    ``confirmed`` with where it listens now, ``did_not_change`` with
    where it still listens, ``cannot_tune`` when HAIR has no way to set
    it there, or ``not_accepted`` with ``accepts`` for a value outside
    what the receiver accepts (nothing is set).
    ``row`` is the receiver's frequency row, read after.
    """
    from .rf_receive import is_rf_receiver_state, receiver_frequency
    from .rf_tune import async_set_frequency

    receiver = msg["receiver_entity_id"]
    if not is_rf_receiver_state(hass.states.get(receiver)):
        connection.send_error(msg["id"], "not_found", f"{receiver} is not a radio receiver")
        return
    if ("frequency_hz" in msg) == ("option" in msg):
        connection.send_error(
            msg["id"], "invalid_format", "Give frequency_hz or option, not both"
        )
        return
    try:
        result = await async_set_frequency(
            hass, receiver,
            frequency_hz=msg.get("frequency_hz"), option=msg.get("option"),
        )
    except Exception as err:  # the number's or the select's service refused
        _LOGGER.debug("Tuning %s failed", receiver, exc_info=True)
        connection.send_error(msg["id"], "tune_failed", str(err))
        return
    connection.send_result(msg["id"], {**result, "row": receiver_frequency(hass, receiver)})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/edit-rf",
    vol.Required("device_id"): str,
    vol.Required("signal_id"): str,
    vol.Optional("rf_code"): vol.All(str, vol.Length(max=200_000)),
    vol.Optional("rf_frequency_hz"): vol.All(int, vol.Range(min=1_000_000, max=10_000_000_000)),
    vol.Optional("alias"): vol.Any(str, None),
    vol.Optional("send_count"): vol.All(int, vol.Range(min=1, max=MAX_SEND_COUNT)),
})
@websocket_api.async_response
async def ws_unknown_signal_edit_rf(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Edit a Sniffer radio row's code or frequency (RF send, T3)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.edit_signal_rf(
        msg["device_id"], msg["signal_id"],
        rf_code=msg.get("rf_code"),
        rf_frequency_hz=msg.get("rf_frequency_hz"),
        alias=msg.get("alias"),
        send_count=msg.get("send_count"),
    )
    if not result["success"]:
        connection.send_error(
            msg["id"], result.get("code", "edit_failed"), result.get("error", "Edit failed")
        )
        return
    connection.send_result(msg["id"], {"signal": result["signal"], "triggers": result["triggers"]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/send_spacing_info",
    vol.Optional("pronto"): vol.Any(None, str),
    vol.Optional("protocol"): vol.Any(None, str),
    vol.Optional("code"): vol.Any(None, str),
    vol.Optional("raw_timings"): vol.Any(None, [int]),
    vol.Optional("frequency"): vol.Any(None, int),
    vol.Optional("decoded_protocol"): vol.Any(None, str),
    vol.Optional("decoded_address"): vol.Any(None, int),
    vol.Optional("decoded_command"): vol.Any(None, int),
    vol.Optional("decoded_fingerprint"): vol.Any(None, str),
    vol.Optional("decode_covers"): vol.Any(None, bool),
    vol.Optional("tx_force_raw"): bool,
    vol.Optional("send_count", default=1): int,
    vol.Optional("repeat_count", default=0): int,
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
    # The length the box's number was worked out against, and whether to
    # read the number for the code as it now stands. The editor asks for
    # that whenever it knows the length, or the number is the row's
    # untouched stored value; a number typed for the code as it is goes
    # through as typed. The length is bound-checked, never trusted.
    vol.Optional("send_spacing_block_us"): object,
    vol.Optional("restate", default=False): bool,
    vol.Optional("device_id"): vol.Any(None, str),
    # The command the editor is on, looked up on ``device_id`` only. It
    # lends the measurement its matrix provenance and nothing else; an
    # unknown id measures as if none was sent.
    vol.Optional("command_id"): vol.Any(None, str),
})
@callback
def ws_send_spacing_info(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Everything the editor needs to render the send-spacing line.

    Computed on request, never stored: the editor asks when it opens,
    when the send count crosses 1, and when the code box's validated
    code changes. Every number here comes from the same functions the
    save doors and the send path use, so an estimate the editor shows
    and a refusal a door raises can never disagree (GH #151).
    """
    # Informational only: a code that converts is measured as its
    # Pronto, and anything else is left for the code below to judge.
    _coerce_paste(None, msg)
    from .ir_command import block_duration_us
    from .send_plan import (
        SEND_SILENCE_FLOOR_US,
        effective_spacing_ms,
        estimate_spacing_ms,
        plausible_block_us,
        realised_air_ms,
        silence_us,
    )

    code = msg.get("code") or msg.get("pronto")
    repeat_count = int(msg.get("repeat_count") or 0)
    tx_force_raw = bool(msg.get("tx_force_raw"))
    if msg.get("decoded_fingerprint") or msg.get("raw_timings") or not code:
        # The caller already knows what this row is, or is handing over
        # raw timings that have no Pronto to decode.
        row = SimpleNamespace(
            protocol=msg.get("protocol")
            or ("PRONTO" if msg.get("pronto") else None),
            code=code,
            raw_timings=msg.get("raw_timings"),
            frequency=msg.get("frequency"),
            repeat_count=repeat_count,
            tx_force_raw=tx_force_raw,
            decoded_protocol=msg.get("decoded_protocol"),
            decoded_address=msg.get("decoded_address"),
            decoded_command=msg.get("decoded_command"),
            decoded_fingerprint=msg.get("decoded_fingerprint"),
            decoded_extras=None,
            decode_covers=msg.get("decode_covers"),
            matrix_cell=None,
            source=None,
        )
    else:
        # The editor holds the code and the recognized protocol NAME,
        # never the decoded address and command, so a payload that
        # carries no fingerprint has to be decoded here or the block is
        # the bare frame with no dittos in it. That understated a
        # ditto-carrying NEC row by a factor of sixteen and let a
        # spacing through that the air-time cap exists to refuse (QA on
        # VM999, 2026-09-12).
        #
        # On an existing command the stand-in is that command as the
        # save will leave it: a matrix row that decodes is replayed at
        # send, so measuring it as a rebuild recorded a length the send
        # never builds (round-3 review). Only the command's own device
        # is searched, and an id that is not on it is ignored.
        stored_command = None
        if msg.get("command_id") and msg.get("device_id"):
            stored_command = _command_by_ids(
                _get_first_entry_data(hass),
                msg["device_id"], msg["command_id"],
            )
        row = _spacing_row_for_pronto(
            code, repeat_count=repeat_count, tx_force_raw=tx_force_raw,
            like=stored_command,
        )
    inner = _spacing_block(None, row)
    count = max(1, int(msg.get("send_count") or 1))
    stored = msg.get("send_spacing_ms")
    emitters = _spacing_emitters_for(hass, msg.get("device_id"))

    block_us: int | None = None
    block_ms: int | None = None
    estimate: int | None = None
    air_ms: int | None = None
    floor_hit = False
    effective = stored
    if inner is not None:
        block_us = block_duration_us(inner.get_raw_timings())
        block_ms = round(block_us / 1000)
        estimate = estimate_spacing_ms(inner)
        # A stored value is read for the block this row sends today,
        # exactly as the send sites read it, so the box can open on the
        # number that will actually be used (review M1).
        if msg.get("restate") and stored is not None:
            effective = effective_spacing_ms(
                stored, inner, count,
                plausible_block_us(msg.get("send_spacing_block_us")),
            )
        # The figure the editor is about to show is the effective value
        # when there is one and the estimate otherwise, because that is
        # what the box will contain.
        shown = effective if effective is not None else estimate
        air_ms = realised_air_ms(inner, count, shown)
        # The floor bites when the code is simply longer than the number
        # asked for. Worth saying out loud: the frames still go out, just
        # not at the cadence typed.
        floor_hit = silence_us(block_us, shown) == SEND_SILENCE_FLOOR_US

    connection.send_result(msg["id"], {
        "send_spacing_ms": stored,
        "effective_ms": effective,
        "restated": effective != stored,
        "estimate_ms": estimate,
        "min_ms": SEND_SPACING_MIN_MS,
        "max_ms": SEND_SPACING_MAX_MS,
        "block_ms": block_ms,
        # Exact, so the editor can hand the save door the length its
        # number now belongs to.
        "block_us": block_us,
        "air_ms": air_ms,
        "air_limit_ms": SEND_AIR_TIME_MAX_MS,
        "floor_hit": floor_hit,
        "emitters": (
            _spacing_emitter_list(hass, emitters)
            if msg.get("device_id") else []
        ),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/signal/snap-preview",
    vol.Required("pronto"): str,
    vol.Required("target_frequency"): int,
})
@websocket_api.async_response
async def ws_unknown_signal_snap_preview(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Re-encode a Pronto at a standard carrier and return it (no save).

    Pure transform behind the editor's snap-to-standard action: validate the
    code, re-derive its timings, and re-encode at the requested standard. The
    user commits the staged result through the normal edit-pronto path.
    """
    if not _coerce_paste(connection, msg):
        return
    result = validate_pronto(msg["pronto"])
    if not result.valid:
        connection.send_error(
            msg["id"],
            "invalid_pronto",
            result.errors[0] if result.errors else "Invalid Pronto code",
        )
        return
    target = msg["target_frequency"]
    if target not in IR_CARRIER_STANDARDS_HZ:
        connection.send_error(
            msg["id"], "invalid_target", "Target is not a standard carrier"
        )
        return

    from .ir_command import snap_pronto

    try:
        snapped = snap_pronto(result.normalized, target)
    except Exception as err:  # defensive: never leak a stack trace to the WS
        connection.send_error(msg["id"], "snap_failed", str(err))
        return
    connection.send_result(msg["id"], {
        "pronto": snapped,
        "frequency_khz": round(target / 1000, 1),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/clip/delete-remote",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_clip_delete_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a clipped (manual) remote."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.delete_manual_remote(msg["device_id"])
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "delete_failed"),
            result.get("error", "Failed to delete remote"),
        )
        return
    connection.send_result(msg["id"], {"deleted": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/unknown/delete-remote",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_delete_sniffed_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a sniffed remote and all its signals (resurrects on
    re-hearing, same semantics as per-row delete)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor: SignalMonitor = data["signal_monitor"]
    result = await monitor.delete_sniffed_remote(msg["device_id"])
    if not result["success"]:
        connection.send_error(
            msg["id"],
            result.get("code", "delete_failed"),
            result.get("error", "Failed to delete remote"),
        )
        return
    connection.send_result(msg["id"], {"deleted": True})


# --- Action Mapping ---


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/action-options",
    vol.Required("device_type"): str,
})
@websocket_api.async_response
async def ws_get_action_options(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the canonical action options for a device type."""
    options = get_action_options(msg["device_type"])
    connection.send_result(msg["id"], options)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/update-mapping",
    vol.Required("device_id"): str,
    vol.Required("command_name"): str,
    vol.Optional("action_key"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_update_mapping(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set or clear the action mapping for a command on a device.

    If ``action_key`` is provided, maps the command to that action.
    If ``action_key`` is None or absent, clears any existing mapping
    for that command.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    command_name = msg["command_name"]
    action_key = msg.get("action_key")
    mapping = device.entity_config.command_mapping

    # Clear any existing mapping that points to this command.
    for key, value in list(mapping.items()):
        if value.casefold() == command_name.casefold():
            del mapping[key]

    # A media player's Named Input (GH #377) is not a key in the mapping:
    # the command joins the input list, kept in ``starred`` (whose rename
    # and delete rules already exist), so several commands can each be
    # one. Any other pick, or a clear, takes the command out of it.
    named_input = device.device_type == DeviceType.MEDIA_PLAYER
    if named_input:
        starred = device.entity_config.starred
        starred[:] = [
            name for name in starred if name.casefold() != command_name.casefold()
        ]
        if action_key == NAMED_INPUT_KEY:
            command = device.get_command_by_name(command_name)
            starred.append(command.name if command is not None else command_name)
            action_key = None

    # If a new action_key is provided, also clear whatever was
    # previously mapped to that key (reassignment).
    if action_key:
        mapping.pop(action_key, None)
        mapping[action_key] = command_name

    await manager.async_update_device(device)
    connection.send_result(msg["id"], {
        "mapping": dict(mapping),
        "starred": list(device.entity_config.starred),
    })


# --- Climate presets: the star ---


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/star",
    vol.Required("device_id"): str,
    vol.Required("command_name"): str,
    vol.Required("starred"): bool,
})
@websocket_api.async_response
async def ws_device_star(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Star or unstar a command (climate-presets-star.md).

    A starred command becomes a Home Assistant preset on the device's
    climate entity, named exactly what the command is named. Returns
    the resulting ``starred`` list so the caller can repaint the row
    without a second round trip; the same list also rides
    ``entity_config`` on any later full device payload.

    Deliberately NOT part of ``device/update-mapping``: that handler
    enforces one mapping key per command, and a command can be both
    mapped and starred.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]
    starred = await manager.async_set_starred(
        msg["device_id"], msg["command_name"], msg["starred"]
    )
    if starred is None:
        connection.send_error(
            msg["id"], "not_found", "Device or command not found"
        )
        return
    connection.send_result(msg["id"], {"starred": starred})


# --- Triggers ---


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/triggers",
})
@websocket_api.async_response
async def ws_get_triggers(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return all triggers, ordered (Trigger Remotes signpost 1, Track B:
    the drawer's row list renders in the persisted ``order``, not
    insertion/dict order -- the same field the automation-editor
    dropdown (Track A, device_trigger.py) already sorts by)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_result(msg["id"], [])
        return
    store = data["store"]
    triggers = store.get_all_triggers_ordered()
    rows = [t.to_dict() for t in triggers]
    # A radio trigger's family label, for the Remotes page pill (a label
    # only, never stored; guarded per row).
    _augment_rf_family(rows)
    # A drawer trigger's own receivers that Home Assistant no longer has
    # (receiver_scope.py). A Remote's triggers hear through the Remote's
    # scope, which the Remote list reports.
    from .press_history import button_entity_id

    for trigger, row in zip(triggers, rows, strict=True):
        row["receiver_ids_gone"] = (
            receivers_gone(hass, trigger.receiver_entity_ids)
            if trigger.trigger_remote_id is None
            else []
        )
        # Its Button entity, whose last event the panel's Held mark reads.
        row["button_entity_id"] = button_entity_id(hass, trigger.id)
    connection.send_result(msg["id"], rows)



RECEIVER_WRONG_MEDIUM = "receiver_wrong_medium"


def _fill_radio_trigger(data: dict[str, Any], trigger: Any, source_cmd: Any) -> None:
    """Give a new radio trigger its signal (radio trigger fix).

    From the command it was made from when it has its frame; else the
    Sniffer catalog row of the same code; else any device command of the
    same code. None of them: the trigger is made all the same and waits
    for its button to be heard once.
    """
    from .identity import SignalIdentity

    source = None
    if source_cmd is not None and is_rf(source_cmd) and source_cmd.raw_timings:
        source = source_cmd
    signal_store = data.get("signal_store")
    # By the frame hash only: two buttons of one remote can share a
    # fingerprint, so a trigger with no hash waits rather than take a
    # sibling's frame (review 3).
    if source is None and signal_store is not None and trigger.byte_hash:
        found = signal_store.find_filed_signal(
            SignalIdentity(None, trigger.byte_hash, trigger.signal_fingerprint),
            prune=False,
        )
        if found is not None and is_rf(found[1]) and found[1].raw_timings:
            source = found[1]
    if source is None:
        source = data["store"].radio_command_with_frame(trigger.byte_hash)
    if source is not None:
        copy_rf_signal(source, trigger)


def _receiver_medium_error(trigger_medium: str, entity_ids: list[str]) -> str | None:
    """Why a trigger's receiver scope cannot stand, or None when it can.

    N18: a radio trigger scoped to an infrared receiver never fires,
    because its code arrives on a radio receiver, and the other way
    round. A receiver whose domain names no medium is left alone.
    """
    wrong = [
        entity_id
        for entity_id in entity_ids
        if emitter_medium(entity_id) not in (None, trigger_medium)
    ]
    if not wrong:
        return None
    hears = "a radio" if trigger_medium == MEDIUM_RF else "an infrared"
    return f"{', '.join(wrong)} cannot hear {hears} trigger"

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger/create",
    vol.Required("name"): str,
    vol.Optional("signal_fingerprint", default=""): str,
    vol.Optional("protocol"): vol.Any(str, None),
    vol.Optional("code"): vol.Any(str, None),
    vol.Optional("min_hits", default=1): int,
    vol.Optional("source_device_id"): vol.Any(str, None),
    vol.Optional("source_command_id"): vol.Any(str, None),
    vol.Optional("receiver_entity_ids"): [str],
    vol.Optional("byte_hash"): vol.Any(str, None),
    vol.Optional("decoded_fingerprint"): vol.Any(str, None),
    # Add Popups signpost 2, Track 3: owning remote + creation-door
    # provenance. Both default to None/absent, matching the pre-Track-3
    # behavior exactly (drawer-owned, no origin) -- the drawer's own
    # "+ Add Trigger" dialog never sends either and is unaffected.
    vol.Optional("trigger_remote_id"): vol.Any(str, None),
    vol.Optional("origin"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_create_trigger(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a new trigger."""

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]

    sig_fp = msg.get("signal_fingerprint", "")
    protocol = msg.get("protocol")
    code = msg.get("code")
    # Byte-level identity (v0.5.8). Honored only when the client sends it
    # explicitly (or derived from a source command below); the protocol+code
    # auto-derive branch deliberately does NOT compute one server-side, so a
    # stale cached frontend degrades to a legacy-broad trigger, which is the
    # pre-0.5.8 behavior.
    byte_hash = msg.get("byte_hash")
    # Decoded identity (v0.5.8 unified identity). Unlike byte_hash, this IS
    # server-derived from the code when the client did not send it: decode
    # is checksum-validated, so a derived value can only be the code's true
    # identity or None -- it cannot mis-scope the trigger the way a
    # recomputed (bin-quantized, snap-fragile) hash could. Mirrors what the
    # load-time backfill would do at next restart anyway; deriving here
    # just activates tier-1 matching immediately.
    decoded_fingerprint = msg.get("decoded_fingerprint")

    # Auto-compute fingerprint from protocol+code when not provided.
    if not sig_fp and (protocol or code):
        # Canonical (wire) identity: a trigger created from a pasted or
        # wig-supplied code has to match the real press, which arrives
        # rebuilt from raw timings (identity.py's canonical-form block).
        sig_fp = canonical_fingerprint(protocol, code, None)

    # Resolve the source command when one was given. Two jobs, independently
    # gated: fill a missing fingerprint, and (v0.5.8) derive the byte_hash.
    # The hash derive must NOT hang off `not sig_fp` -- the device-detail
    # trigger dialog always sends protocol+code, so the fingerprint is
    # already resolved by here and a gated derive would never run, leaving
    # every trigger created from a command row legacy-broad. That is the
    # exact bug this release exists to fix, on the path a user hits right
    # after assigning a signal.
    source_cmd = None
    if msg.get("source_command_id") and msg.get("source_device_id"):
        dm = data.get("device_manager")
        if dm:
            device = dm.get_device(msg["source_device_id"])
            if device:
                cmd = device.get_command(msg["source_command_id"])
                source_cmd = cmd
                if cmd:
                    if not sig_fp:
                        sig_fp = canonical_fingerprint(
                            cmd.protocol, cmd.code, cmd.raw_timings,
                        )
                    if not protocol:
                        protocol = cmd.protocol
                    if not code:
                        code = cmd.code
                    # NOTE: a hash inherited from a snapped or re-encoded
                    # command code may differ from what live captures of the
                    # same button hash to (snap rescales timing words).
                    # Accepted trade-off; the command's own identity is
                    # still the most precise thing we know here. Under
                    # tiered matching, the command's decoded identity
                    # (below) additionally rescues exactly that mismatch
                    # for decodable protocols.
                    if byte_hash is None:
                        byte_hash = cmd.byte_hash
                    if decoded_fingerprint is None:
                        decoded_fingerprint = cmd.decoded_fingerprint

    if not sig_fp:
        connection.send_error(
            msg["id"], "missing_fingerprint",
            "Cannot compute signal fingerprint. Provide signal_fingerprint, "
            "protocol+code, or source_device_id+source_command_id."
        )
        return

    # v0.5.7: multiple triggers per fingerprint are legal -- users create
    # per-receiver-scoped triggers on the same signal (different rooms). The
    # frontend routes through the trigger popover's explicit "+ new trigger"
    # action, so a second trigger on a known fingerprint is intentional. No
    # duplicate rejection.
    trigger = IRTrigger(
        name=msg["name"],
        signal_fingerprint=sig_fp,
        protocol=protocol,
        code=code,
        min_hits=msg.get("min_hits", 1),
        source_device_id=msg.get("source_device_id"),
        source_command_id=msg.get("source_command_id"),
        receiver_entity_ids=list(msg.get("receiver_entity_ids") or []),
        byte_hash=byte_hash,
        decoded_fingerprint=decoded_fingerprint,
        # Add Popups signpost 2, Track 3.
        trigger_remote_id=msg.get("trigger_remote_id"),
        origin=msg.get("origin"),
    )
    problem = _receiver_medium_error(trigger.medium, trigger.receiver_entity_ids)
    if problem is not None:
        connection.send_error(msg["id"], RECEIVER_WRONG_MEDIUM, problem)
        return
    if is_rf(trigger):
        _fill_radio_trigger(data, trigger, source_cmd)
        from .rf_family import rolling_identity

        rolling = rolling_identity(
            trigger.raw_timings, frequency_hz=getattr(trigger, "rf_frequency_hz", None)
        )
        if rolling is not None and rolling.seed:
            connection.send_error(
                msg["id"], RF_ROLLING_SEED, RF_ROLLING_SEED_MESSAGE
            )
            return
        if rolling is not None:
            # A rolling code's trigger fires on every press of its button:
            # it matches on the fixed part, as the press is filed.
            trigger.decoded_fingerprint = rolling.fingerprint
    if trigger.decoded_fingerprint is None and trigger.code:
        # Safe server-side derive (see the comment at the top of the
        # handler); same computation as the load-time trigger backfill.
        from .ir_command import ProntoCommand
        from .protocol_decode import decode_to_fields

        try:
            _raw = ProntoCommand(trigger.code).get_raw_timings()
        except (ValueError, IndexError):
            _raw = None
        _, _, _, derived = decode_to_fields(_raw)
        trigger.decoded_fingerprint = derived
    store.add_trigger(trigger)
    # Signpost 4, Track 1: a new trigger may map onto commands of
    # devices already pinned to its remote, so the map is recomputed
    # before the save rather than waiting for the next restart.
    from .pin_bindings import rederive_all_pinned

    rederive_all_pinned(store)
    await store.async_save()

    # Create the event entity.
    from .event import sync_trigger_entities

    entry_id = data["config_entry"].entry_id
    sync_trigger_entities(hass, entry_id, trigger=trigger)
    # Its Remote's "Last pressed" gains the button as an event type.
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    connection.send_result(msg["id"], trigger.to_dict())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger/update",
    vol.Required("trigger_id"): str,
    vol.Optional("name"): str,
    vol.Optional("min_hits"): int,
    vol.Optional("enabled"): bool,
    vol.Optional("receiver_entity_ids"): [str],
    vol.Optional("byte_hash"): vol.Any(str, None),
    vol.Optional("decoded_fingerprint"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_update_trigger(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Update a trigger's name, min_hits, or enabled state."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    trigger = store.get_trigger(msg["trigger_id"])
    if trigger is None:
        connection.send_error(msg["id"], "not_found", "Trigger not found")
        return
    if "receiver_entity_ids" in msg:
        # Checked before anything changes, so a refused update leaves
        # the whole trigger as it was.
        problem = _receiver_medium_error(
            trigger.medium, list(msg["receiver_entity_ids"] or [])
        )
        if problem is not None:
            connection.send_error(msg["id"], RECEIVER_WRONG_MEDIUM, problem)
            return

    from datetime import UTC, datetime

    if "name" in msg:
        # Trigger Remotes signpost 1: retire the old name into alias
        # history rather than overwriting it, so a device trigger built
        # against the old name keeps resolving (device_trigger.py).
        trigger.rename(msg["name"])
    if "min_hits" in msg:
        trigger.min_hits = max(1, msg["min_hits"])
    if "enabled" in msg:
        trigger.enabled = msg["enabled"]
    if "receiver_entity_ids" in msg:
        # Receiver scope (v0.5.7). Empty list = any receiver (backward compat).
        trigger.receiver_entity_ids = list(msg["receiver_entity_ids"] or [])
    if "byte_hash" in msg:
        # Byte-level identity (v0.5.8). None = legacy-broad matching.
        if is_rf(trigger) and msg["byte_hash"] != trigger.byte_hash:
            # A radio trigger's frame belongs to its code: moved to another
            # code, it gives up the old frame and takes the new one's, or
            # waits for a press (radio trigger fix, review 2).
            trigger.raw_timings = None
            trigger.byte_hash = msg["byte_hash"]
            _fill_radio_trigger(data, trigger, None)
        trigger.byte_hash = msg["byte_hash"]
    if "decoded_fingerprint" in msg:
        # Decoded identity (v0.5.8 unified identity). None = no tier-1.
        trigger.decoded_fingerprint = msg["decoded_fingerprint"]
    trigger.updated_at = datetime.now(UTC).isoformat()

    store.update_trigger(trigger)
    # An edit can change the trigger's identity (byte_hash, decoded
    # fingerprint, a re-snapped code), which is exactly what the map is
    # keyed on -- so the map is stale the moment this returns unless it
    # is rebuilt here.
    from .pin_bindings import rederive_all_pinned

    rederive_all_pinned(store)
    await store.async_save()

    # Update event entity name if changed.
    entities = data.get("_trigger_entities", {})
    entity = entities.get(trigger.id)
    if entity is not None:
        entity.update_trigger(trigger)
    # And its Button entity, whose name carries the trigger's.
    button = data.get("_trigger_button_entities", {}).get(trigger.id)
    if button is not None:
        button.update_trigger(trigger)
    # A rename renames the button's "Last pressed" event type.
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    connection.send_result(msg["id"], trigger.to_dict())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger/delete",
    vol.Required("trigger_id"): str,
})
@websocket_api.async_response
async def ws_delete_trigger(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a trigger."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    removed = store.remove_trigger(msg["trigger_id"])
    if not removed:
        connection.send_error(msg["id"], "not_found", "Trigger not found")
        return
    from .pin_bindings import rederive_all_pinned

    rederive_all_pinned(store)
    await store.async_save()

    # Remove the event entity.
    from .event import sync_trigger_entities

    entry_id = data["config_entry"].entry_id
    sync_trigger_entities(hass, entry_id, removed_id=msg["trigger_id"])
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    connection.send_result(msg["id"], {"removed": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger/subscribe",
})
@websocket_api.async_response
async def ws_subscribe_triggers(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Subscribe to real-time trigger fire events (for card glow)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return

    trigger_manager: TriggerManager = data["trigger_manager"]

    @callback
    def _on_trigger_fired(event_data: dict[str, Any]) -> None:
        connection.send_event(msg["id"], {
            "type": "trigger_fired",
            **event_data,
        })

    trigger_manager.subscribe(_on_trigger_fired)

    @callback
    def _on_disconnect() -> None:
        trigger_manager.unsubscribe(_on_trigger_fired)

    connection.subscriptions[msg["id"]] = _on_disconnect
    connection.send_result(msg["id"], {"subscribed": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/candy/subscribe",
    vol.Optional("static", default=False): bool,
})
@websocket_api.async_response
async def ws_subscribe_candy(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Stream the Candy Drawer: every frame heard and every send made.

    With ``static``, also every radio static capture; without it, a
    summary of them every 5 s per receiver.

    Admin only. Events go to this connection and nowhere else: nothing
    is stored and nothing is fired on the bus. Unsubscribing, or the
    connection closing, stops the stream; with no subscriber left the
    monitor builds nothing.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return

    monitor: SignalMonitor = data["signal_monitor"]
    msg_id = msg["id"]

    @callback
    def _on_candy(event: dict[str, Any]) -> None:
        connection.send_event(msg_id, event)

    monitor.candy_subscribe(_on_candy, static=bool(msg.get("static")))

    @callback
    def _on_disconnect() -> None:
        monitor.candy_unsubscribe(_on_candy)

    connection.subscriptions[msg_id] = _on_disconnect
    connection.send_result(msg_id, {"subscribed": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger/reorder",
    vol.Required("trigger_ids"): [str],
})
@websocket_api.async_response
async def ws_reorder_triggers(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder the HAIR Triggers drawer's row list.

    Mirrors ``hair/devices/reorder`` and ``hair/device/reorder-commands``
    (Trigger Remotes signpost 1, Track B: ir-trigger-row.ts drag reorder).
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    try:
        store.reorder_triggers(list(msg["trigger_ids"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    await store.async_save()
    # "Last pressed" lists a Remote's buttons in its button order.
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)
    connection.send_result(msg["id"], {"reordered": True})


def _trigger_drawer_ha_device_id(hass: HomeAssistant) -> str | None:
    """Resolve the HAIR Triggers drawer's HA device-registry id, if any.

    None until the first trigger's event entity registers the device
    (empty-state ruling, design brief section "Empty state": "No HA
    device link yet -- there's nothing registered until the first
    trigger lands"). Mirrors ``_ha_device_id`` above, keyed on the
    drawer's own fixed identifier instead of a per-device id.
    """
    from .event import TRIGGER_DEVICE_ID

    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, TRIGGER_DEVICE_ID), hair_config_entry_id(hass)
    )
    return ha_device.id if ha_device is not None else None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-drawer",
})
@websocket_api.async_response
async def ws_get_trigger_drawer(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the HAIR Triggers drawer's identity (name + HA device link).

    Trigger Remotes signpost 1, Track B header: name (rename-in-place),
    the exit-to-entity glyph (only rendered by the frontend when
    ``ha_device_id`` is not None). Trigger count is not included here --
    the frontend already holds the full trigger list via
    ``hair/triggers`` and can just take its length, so this stays a
    two-field payload instead of a second source of truth for a count.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    connection.send_result(msg["id"], {
        "name": store.get_trigger_drawer_name(),
        "ha_device_id": _trigger_drawer_ha_device_id(hass),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-drawer/rename",
    vol.Required("name"): str,
})
@websocket_api.async_response
async def ws_rename_trigger_drawer(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Rename the HAIR Triggers drawer.

    Updates the stored name (the single source of truth new entities
    register under, see event.py) and, when the drawer already has a
    live HA device-registry entry, that entry's own ``name`` directly --
    HA only syncs an entity's ``device_info`` into the registry at
    entity-add time, not on every state write, so a bare
    ``async_write_ha_state()`` after the rename would not reach the
    registry on its own. ``name`` (the integration-owned base name),
    not ``name_by_user`` (HA's own "user overrode this via Settings"
    field) -- this rename comes from HAIR's own panel and IS the new
    canonical name, the same relationship every other HAIR device's
    name already has to its own registry entry (no device carries a
    manual dr.async_update_device call for its own rename either; see
    ws_update_device).
    """
    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "invalid_format", "Name is required")
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    store.set_trigger_drawer_name(name)
    await store.async_save()

    from .event import TRIGGER_DEVICE_ID, resync_drawer_name

    entry_id = data["config_entry"].entry_id
    resync_drawer_name(hass, entry_id, name)

    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, TRIGGER_DEVICE_ID), entry_id
    )
    if ha_device is not None:
        registry.async_update_device(ha_device.id, name=name)

    connection.send_result(msg["id"], {
        "name": name,
        "ha_device_id": ha_device.id if ha_device is not None else None,
    })


# --- Trigger Remotes (Add Popups signpost 2, Track 1B-B2/B3;
#     eager registration added signpost 3, Track 2 item 1) ---
#
# A named remote is a real HA device, same as a controlled device.
# Signpost 3 (brief 7b, owner-ruled 2026-08-14): the registry entry is
# created EAGERLY at remote creation via _register_trigger_remote_ha_device
# below, not lazily at first trigger -- an empty remote is a real,
# honestly-empty HA device from second one, so the exit-to-entity glyph
# works immediately and nobody dead-ends. Rename/delete already
# sync/remove the entry defensively (``if ha_device is not None``),
# which keeps working unchanged for both newly-eager remotes (always
# found now) and any pre-existing empty remote from before this patch.


def _trigger_remote_ha_device_id(hass: HomeAssistant, remote_id: str) -> str | None:
    """Resolve a named remote's HA device-registry id, if any.

    Always populated for a remote created after signpost 3's eager
    registration; may still be None for an empty remote created before
    that change shipped, until its first trigger lands and an event
    entity registers the device the old lazy way (event.py's
    ``_device_identity_for_trigger``) -- mirrors
    ``_trigger_drawer_ha_device_id`` above, keyed on the remote's own
    id instead of the drawer's fixed identifier.
    """
    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, remote_id), hair_config_entry_id(hass)
    )
    return ha_device.id if ha_device is not None else None


def _invalidate_remote_matrix(data: dict[str, Any], remote_id: str) -> None:
    """Drop the listener's cached matrix for one remote.

    Called by every door that writes, copies or deletes a remote's
    matrix file (signpost 4, Track M). The cache is held for the
    install's lifetime on the argument that nothing changes a matrix
    behind our back, so every door that DOES change one has to say so
    here. A no-op when no listener is registered, which is the shape
    hand-built test entry data carries.
    """
    listener = data.get("matrix_listener")
    if listener is not None:
        listener.invalidate(remote_id)


def _warm_remote_matrix(data: dict[str, Any], remote_id: str) -> None:
    """Build the index for a lattice that was just written (0.10.1 item 3).

    Called by the MINT doors only, never by the delete one. Setup warms
    every lattice the store already knows about, so this is what keeps a
    remote created mid-run from paying the first-frame miss the setup
    warm exists to remove.
    """
    listener = data.get("matrix_listener")
    if listener is not None:
        listener.warm_index(remote_id)


async def _remote_matrix(
    hass: HomeAssistant, data: dict[str, Any], remote: TriggerRemote
) -> Any | None:
    """One remote's parsed matrix, or None when it has none.

    Goes through the listener's cache when there is one; falls back to
    a direct executor load otherwise, so a caller assembled without a
    listener reads the truth off disk rather than reporting a matrix
    remote as flat.
    """
    if not remote.climate_matrix:
        return None
    listener = data.get("matrix_listener")
    if listener is not None:
        return await listener.async_get_matrix(remote.id)
    from .matrix_store import load_matrix

    return await hass.async_add_executor_job(
        load_matrix, hass.config.config_dir, remote.id
    )


def _register_trigger_remote_ha_device(
    hass: HomeAssistant, config_entry_id: str, remote: TriggerRemote
) -> str:
    """Eagerly register a named remote's HA device-registry entry.

    Signpost 3 (brief 7b): called at remote creation (and duplication,
    which mints a new remote the same way) instead of waiting for the
    first trigger's event entity to register it. Field shape matches
    ``HAIRTriggerEventEntity.device_info`` in event.py exactly
    (manufacturer "HAIR", model "IR Triggers") so the eager write here
    and any later entity-driven write agree byte for byte -- HA's
    registry merge is then a no-op either way, never two device rows.
    Returns the HA device id.
    """
    registry = dr.async_get(hass)
    ha_device = registry.async_get_or_create(
        config_entry_id=config_entry_id,
        identifiers={(DOMAIN, remote.id)},
        name=remote.name,
        manufacturer="HAIR",
        model="IR Triggers",
    )
    return ha_device.id


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remotes/reorder",
    vol.Required("remote_ids"): [str],
})
@websocket_api.async_response
async def ws_reorder_trigger_remotes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reorder the named Remotes to match the given id list.

    The Remotes section's drag, the twin of ``hair/devices/reorder``. The
    order is the store's, so every list of Remotes follows it: the
    section itself and the Remote pickers elsewhere in the panel.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    try:
        store.reorder_trigger_remotes(list(msg["remote_ids"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    await store.async_save()
    connection.send_result(msg["id"], {"reordered": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remotes",
})
@websocket_api.async_response
async def ws_list_trigger_remotes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return every named trigger remote, each carrying its HA device
    link (if any) and owned-trigger count -- the Trigger Remotes
    section renders one card per row from this alone, no per-remote
    follow-up call. The drawer itself is never in this list; it is not
    a TriggerRemote row (see ``TriggerRemote`` in models.py)."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_result(msg["id"], [])
        return
    store = data["store"]
    remotes = store.get_all_trigger_remotes()
    result = []
    for remote in remotes:
        # Item 0.6: the s11 Remote-card ON:/OFF: badges (mockup-s11.html
        # section 0a) read straight off this list call -- no per-remote
        # follow-up, the same one-call rule the list has carried since
        # Track 1B.
        triggers = store.get_triggers_for_remote(remote.id)
        enabled_count = sum(1 for t in triggers if t.enabled)
        # Signpost 4, Track 4: what each trigger actually drives, named.
        # remote.bindings stores ids, and a trigger row needs words, so
        # the resolution happens here rather than making the frontend
        # fetch every pinned device just to read command names. Same
        # one-call rule the ON:/OFF: badges follow. Triggers with no
        # mapping are simply absent -- the UI says "unmapped" only when
        # the remote has pins at all, so an unpinned remote stays quiet.
        pin_map: dict[str, list[dict[str, str]]] = {}
        for pinned_id in remote.pinned_device_ids:
            pinned_device = store.get_device(pinned_id)
            if pinned_device is None:
                continue
            command_names = {c.id: c.name for c in pinned_device.commands}
            for trigger_id, command_id in (
                remote.bindings.get(pinned_id) or {}
            ).items():
                name = command_names.get(command_id)
                if name is None:
                    continue
                pin_map.setdefault(trigger_id, []).append({
                    "device_name": pinned_device.name,
                    "command_name": name,
                })
        # Signpost 4, Track M: the hear-side lattice summary, the same
        # shape and the same helper _device_full puts on a device.
        # This list IS the detail payload (the one-call rule), so the
        # card renders without a follow-up; the listener's cache is
        # what keeps a per-refresh summary off the disk.
        matrix_summary_block = None
        matrix = await _remote_matrix(hass, data, remote)
        if matrix is not None:
            from .wig_climate import matrix_summary

            matrix_summary_block = matrix_summary(matrix)
        result.append({
            **remote.to_dict(),
            "ha_device_id": _trigger_remote_ha_device_id(hass, remote.id),
            "trigger_count": len(triggers),
            "media": _media(triggers, matrix=remote.climate_matrix),
            "enabled_count": enabled_count,
            "disabled_count": len(triggers) - enabled_count,
            "pin_map": pin_map,
            # Always present for the panel, empty meaning every pin
            # relays (GH #183); the store omits it while empty.
            "follow_only_device_ids": list(remote.follow_only_device_ids),
            # The same for Track only (GH #294).
            "track_only_device_ids": list(remote.track_only_device_ids),
            # And for Ignore echoes unchecked (GH #378).
            "echoes_heard_device_ids": list(remote.echoes_heard_device_ids),
            "matrix": matrix_summary_block,
            # The ids in its scope Home Assistant no longer has, so the
            # card can show them as gone (receiver_scope.py).
            "receiver_scope_gone": receivers_gone(hass, remote.receiver_scope),
            # A paired rolling remote among its buttons: the card's glyph.
            "paired": _remote_paired(data, triggers),
            **_remote_state_payload(hass, remote),
        })
    connection.send_result(msg["id"], result)


def _remote_paired(data: dict[str, Any], triggers: list[Any]) -> bool:
    """Is any button of this Remote a press of a paired rolling remote?"""
    from .rf_pairing import PAIRABLE

    monitor = data.get("signal_monitor")
    if monitor is None:
        return False
    for trigger in triggers:
        parts = (getattr(trigger, "decoded_fingerprint", None) or "").split(":")
        if (
            len(parts) == 4 and parts[0] == "RF" and parts[1] in PAIRABLE
            and monitor.rolling_pairs.get(parts[1], parts[2]) is not None
        ):
            return True
    return False


def _remote_state_payload(hass: HomeAssistant, remote: Any) -> dict[str, Any]:
    """What the panel needs about a Remote's type (heard state, round 2a).

    ``command_mapping`` is the part the entity reads (trackable keys
    only), ``action_options`` the keys a button can be mapped to, and
    ``state_entity_id`` the entity a type change would remove, which the
    panel names in its warning.
    """
    from .remote_state import (
        remote_action_options,
        remote_power_eligible,
        remote_state_entity_id,
        tracked_mapping,
    )

    return {
        "device_type": remote.device_type,
        "command_mapping": tracked_mapping(
            remote.device_type, remote.entity_config.command_mapping
        ),
        "action_options": remote_action_options(remote.device_type),
        "state_entity_id": remote_state_entity_id(hass, remote),
        # A typed Remote's state source, always present for the panel
        # (the store omits it while unset), and whether its type reads it.
        "power_eligible": remote_power_eligible(remote),
        "power_sensor_entity_id": remote.power_sensor_entity_id,
        "power_off_below_w": remote.power_off_below_w,
        "power_on_above_w": remote.power_on_above_w,
        "power_settle_s": remote.power_settle_s,
        # A screen Remote's cover device class (None is shade).
        "cover_device_class": remote.entity_config.cover_device_class,
    }


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/set-type",
    vol.Required("remote_id"): str,
    vol.Required("device_type"): vol.Any(str, None),
    vol.Optional("dry_run", default=False): bool,
})
@websocket_api.async_response
async def ws_set_trigger_remote_type(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Give a Remote a type, change it, or clear it (round 2a).

    A type gives the Remote a state entity of that type; changing or
    clearing it removes the old entity for good (its registry row is
    forgotten, GH #186) and the panel warns before it asks. The mapping
    is kept across a clear, so setting the type back restores it. An AC
    (matrix) Remote has its STATE MATRIX and takes no type.

    PICKING A TYPE FILLS THE BUTTONS (owner bench, 2026-10-22) when the
    Remote maps none this type can track: from the one pinned Device of
    that type, through the pin's bindings, else by the buttons' names
    (``remote_state.plan_fill``). A mapping that is there is never
    touched.

    ``dry_run`` reports what would happen and changes nothing, so the
    panel's confirm dialog can say it first: ``fill_source`` (``kept``,
    ``pin``, ``names``, ``none``, or None on a clear), ``fill_count``,
    ``fill_device_name`` and ``removed_entity_id``.

    Returns the Remote's state payload plus those fields;
    ``removed_entity_id`` is the entity that went (or would go), if any.
    """
    from .remote_state import (
        REMOTE_TYPES,
        apply_fill,
        plan_fill,
        remote_state_entity_id,
    )

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    device_type = msg["device_type"] or None
    if device_type is not None and device_type not in REMOTE_TYPES:
        connection.send_error(
            msg["id"], "invalid_format", f"A Remote cannot be a {device_type}"
        )
        return
    if device_type is not None and remote.climate_matrix:
        connection.send_error(
            msg["id"], "invalid_format",
            "An air-conditioner Remote keeps its state matrix and takes no type",
        )
        return

    changed = device_type != remote.device_type
    removed_entity_id = remote_state_entity_id(hass, remote) if changed else None
    plan = plan_fill(store, remote, device_type) if changed and device_type else None
    fill = {
        "fill_source": plan.source if plan is not None else None,
        "fill_count": plan.count if plan is not None else 0,
        "fill_device_name": plan.device_name if plan is not None else None,
    }
    if msg.get("dry_run", False):
        connection.send_result(msg["id"], {
            "remote_id": remote.id,
            "dry_run": True,
            "removed_entity_id": removed_entity_id,
            **fill,
            **_remote_state_payload(hass, remote),
        })
        return

    if changed:
        from datetime import UTC, datetime

        remote.device_type = device_type
        if plan is not None:
            apply_fill(remote, plan)
        remote.updated_at = datetime.now(UTC).isoformat()
        store.update_trigger_remote(remote)
        await store.async_save()

        from .event import sync_remote_entities

        sync_remote_entities(hass, data["config_entry"].entry_id)

    connection.send_result(msg["id"], {
        "remote_id": remote.id,
        "removed_entity_id": removed_entity_id,
        **fill,
        **_remote_state_payload(hass, remote),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/set-cover-class",
    vol.Required("remote_id"): str,
    vol.Required("cover_device_class"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_set_trigger_remote_cover_class(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set a typed screen Remote's cover device class (GH #313), or clear
    it back to shade with None. The Device door's check; only a Remote
    whose type is a screen takes one. Nothing is written on a refusal.
    The Remote's cover entity shows the change at once. Returns the
    Remote's state payload.
    """
    from .remote_state import remote_platform

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    if remote_platform(remote) != "cover":
        connection.send_error(
            msg["id"],
            "invalid_format",
            "Only a screen Remote has a cover device class",
        )
        return
    cover_error = _cover_device_class_error(msg)
    if cover_error is not None:
        connection.send_error(msg["id"], "invalid_format", cover_error)
        return

    from datetime import UTC, datetime

    remote.entity_config.cover_device_class = msg["cover_device_class"]
    remote.updated_at = datetime.now(UTC).isoformat()
    store.update_trigger_remote(remote)
    await store.async_save()
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)
    connection.send_result(msg["id"], {
        "remote_id": remote.id,
        **_remote_state_payload(hass, remote),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/set-power",
    vol.Required("remote_id"): str,
    vol.Optional("power_sensor_entity_id"): vol.Any(str, None),
    vol.Optional("power_off_below_w"): vol.Any(vol.Coerce(float), None),
    vol.Optional("power_on_above_w"): vol.Any(vol.Coerce(float), None),
    vol.Optional("power_settle_s"): vol.Any(vol.Coerce(float), None),
})
@websocket_api.async_response
async def ws_set_trigger_remote_power(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Give a typed Remote a state source, change it, or clear it.

    The Device's four keys with the Device's rules (``_resolve_power_
    source``): a power sensor in watts with its two thresholds, or an
    on/off entity, and the settle window. Only a Remote whose type can
    show power takes one (``remote_state.remote_power_eligible``).
    Nothing is written on a refusal. The power monitor re-subscribes the
    Remote at once. Returns the Remote's state payload.
    """
    from .remote_state import remote_power_eligible

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    if not remote_power_eligible(remote):
        connection.send_error(
            msg["id"],
            "invalid_format",
            "Only a media player, fan, light or switch Remote can have a state source",
        )
        return
    resolved = _resolve_power_source(hass, remote, msg, "Remote")
    if isinstance(resolved, str):
        connection.send_error(msg["id"], "invalid_format", resolved)
        return

    from datetime import UTC, datetime

    (
        remote.power_sensor_entity_id,
        remote.power_off_below_w,
        remote.power_on_above_w,
        remote.power_settle_s,
    ) = resolved
    remote.updated_at = datetime.now(UTC).isoformat()
    store.update_trigger_remote(remote)
    await store.async_save()
    power_monitor = data.get("power_monitor")
    if power_monitor is not None:
        power_monitor.rebuild_remote(remote)
    connection.send_result(msg["id"], {
        "remote_id": remote.id,
        **_remote_state_payload(hass, remote),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/update-mapping",
    vol.Required("remote_id"): str,
    vol.Required("trigger_id"): str,
    vol.Optional("action_key"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_update_trigger_remote_mapping(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Map one of a Remote's buttons to an action, or clear it (round 2a).

    The same rules as ``device/update-mapping``: a button carries one
    key, and a key reassigned to another button moves. Only a key the
    Remote's entity can track is accepted (no dead controls).
    """
    from .remote_state import REMOTE_TRACKED_KEYS

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    trigger = store.get_trigger(msg["trigger_id"])
    if trigger is None or trigger.trigger_remote_id != remote.id:
        connection.send_error(msg["id"], "not_found", "Button not found on this Remote")
        return
    action_key = msg.get("action_key") or None
    if action_key is not None and action_key not in REMOTE_TRACKED_KEYS.get(
        remote.device_type or "", frozenset()
    ):
        connection.send_error(
            msg["id"], "invalid_format",
            f"A {remote.device_type or 'Remote with no type'} cannot follow {action_key}",
        )
        return

    mapping = remote.entity_config.command_mapping
    for key, value in list(mapping.items()):
        if value == trigger.id:
            del mapping[key]
    if action_key is not None:
        mapping[action_key] = trigger.id

    from datetime import UTC, datetime

    remote.updated_at = datetime.now(UTC).isoformat()
    store.update_trigger_remote(remote)
    await store.async_save()

    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)
    connection.send_result(msg["id"], {
        "remote_id": remote.id,
        **_remote_state_payload(hass, remote),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/create",
    vol.Required("name"): str,
    vol.Optional("receiver_scope"): [str],
    vol.Optional("origin"): vol.Any(str, None),
    vol.Optional("promoted_from_unknown_id"): vol.Any(str, None),
})
@websocket_api.async_response
async def ws_create_trigger_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Create a named remote (Manual tab of the Add Trigger Remote
    dialog, Track 3), OR mint one from a Sniffer/Clipper/Plucker
    catalog remote when ``promoted_from_unknown_id`` is set (signpost
    3, Track 2 item 2 -- the "USE as a Remote" fork's non-Manual
    tabs). Same field name and shape as ws_create_device's
    ``promoted_from_unknown_id``, covering all three catalog sources
    at once since they differ only by UnknownDevice.source, not by
    shape. Closet-wig-sourced creation is its own command,
    ws_wig_make_remote, mirroring how ws_wig_make_device is separate
    from ws_create_device's promote path."""
    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "invalid_format", "Name is required")
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    source_unknown = msg.get("promoted_from_unknown_id")
    remote = TriggerRemote(
        name=name,
        receiver_scope=list(msg.get("receiver_scope") or []),
        origin=msg.get("origin") or ("remote" if source_unknown else None),
    )
    store.add_trigger_remote(remote)
    await store.async_save()

    ha_device_id = _register_trigger_remote_ha_device(
        hass, data["config_entry"].entry_id, remote
    )

    # Sniffer promote / Clipper / Plucker (signpost 3, Track 2 item 2):
    # every signal on the source catalog remote becomes a named trigger
    # in capture order. No matrix guard needed -- catalog remotes are
    # always flat signal lists, see this patch's module docstring.
    trigger_count = 0
    if source_unknown:
        monitor: SignalMonitor = data["signal_monitor"]
        copy = await monitor.copy_signals_to_trigger_remote(
            source_unknown, remote.id
        )
        if copy.get("success"):
            from .event import sync_trigger_entities

            entry_id = data["config_entry"].entry_id
            for trig in copy.get("triggers", []):
                sync_trigger_entities(hass, entry_id, trigger=trig)
            trigger_count = len(copy.get("triggers", []))
        await monitor.mark_promoted_remote(source_unknown, remote.id)

    # Its "Last pressed" entity, with or without buttons yet.
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    connection.send_result(msg["id"], {
        **remote.to_dict(),
        "ha_device_id": ha_device_id,
        "trigger_count": trigger_count,
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/rename",
    vol.Required("remote_id"): str,
    vol.Required("name"): str,
})
@websocket_api.async_response
async def ws_rename_trigger_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Rename a named remote.

    Mirrors ``ws_rename_trigger_drawer``: updates the stored row (the
    source new entities register under), pushes the new name onto any
    already-live event entities (``event.resync_remote_name``), and --
    same registry-sync-only-at-entity-add-time reasoning as the drawer
    -- updates the HA device registry entry directly when one already
    exists.
    """
    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "invalid_format", "Name is required")
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return

    from datetime import UTC, datetime

    remote.name = name
    remote.updated_at = datetime.now(UTC).isoformat()
    store.update_trigger_remote(remote)
    await store.async_save()

    from .event import resync_remote_name

    entry_id = data["config_entry"].entry_id
    resync_remote_name(hass, entry_id, remote.id, name)
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, remote.id), entry_id
    )
    if ha_device is not None:
        registry.async_update_device(ha_device.id, name=name)

    connection.send_result(msg["id"], {
        **remote.to_dict(),
        "ha_device_id": ha_device.id if ha_device is not None else None,
        "trigger_count": len(store.get_triggers_for_remote(remote.id)),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/set-receiver-scope",
    vol.Required("remote_id"): str,
    vol.Required("receiver_scope"): [str],
})
@websocket_api.async_response
async def ws_set_trigger_remote_receiver_scope(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Set a named remote's receiver_scope after creation.

    Add Popups signpost 2, Track 5 follow-up (owner bench request,
    2026-08-14): the Add Trigger Remote dialog's footer picker was the
    only way to set this before now -- nothing let a user change it on
    an existing remote. Remote-level only, same field
    ir-add-trigger-remote-dialog.ts already writes at creation; this
    does not touch any trigger's own receiver_entity_ids (the
    2026-08-10 ruling keeps those two concepts separate -- no
    per-trigger receiver UI on a named remote's rows, only this one
    remote-wide scope).
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return

    from datetime import UTC, datetime

    remote.receiver_scope = list(msg["receiver_scope"])
    remote.updated_at = datetime.now(UTC).isoformat()
    store.update_trigger_remote(remote)
    await store.async_save()

    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, remote.id), hair_config_entry_id(hass)
    )
    connection.send_result(msg["id"], {
        **remote.to_dict(),
        "ha_device_id": ha_device.id if ha_device is not None else None,
        "trigger_count": len(store.get_triggers_for_remote(remote.id)),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/delete",
    vol.Required("remote_id"): str,
})
@websocket_api.async_response
async def ws_delete_trigger_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a named remote AND every trigger it owns
    (delete-takes-its-triggers, Release A ruling).

    Mirrors ``DeviceManager.async_remove_device``'s ordering: remove
    the owned event entities first, then explicitly remove the HA
    device-registry entry (entity removal alone does not clean up an
    otherwise-orphaned device), then commit the store change. Its
    matrix file (signpost 4, Track M) goes the same way that method
    disposes of a device's: best-effort, AFTER the store commit, so a
    full disk or a bad permission can never resurrect a remote the
    user already deleted. An orphaned matrix file is inert -- nothing
    reads one without the id that names it.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    # Read before removal: the flag lives on the remote row, and
    # remove_trigger_remote returns its triggers, not the remote.
    doomed = store.get_trigger_remote(msg["remote_id"])
    had_matrix = doomed is not None and doomed.climate_matrix
    removed = store.remove_trigger_remote(msg["remote_id"])
    if removed is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    await store.async_save()

    _invalidate_remote_matrix(data, msg["remote_id"])
    if had_matrix:
        from .matrix_store import delete_matrix

        try:
            await hass.async_add_executor_job(
                delete_matrix, hass.config.config_dir, msg["remote_id"]
            )
        except Exception:
            _LOGGER.warning(
                "Could not delete matrix file for remote %s",
                msg["remote_id"], exc_info=True,
            )

    from .event import sync_trigger_entities

    entry_id = data["config_entry"].entry_id
    for trigger in removed:
        sync_trigger_entities(hass, entry_id, removed_id=trigger.id)
    # Its "Last pressed" goes with it, registry row included.
    from .event import sync_remote_entities

    sync_remote_entities(hass, entry_id, removed_remote_id=msg["remote_id"])

    registry = dr.async_get(hass)
    ha_device = device_by_identifier(
        registry, (DOMAIN, msg["remote_id"]), entry_id
    )
    if ha_device is not None:
        registry.async_remove_device(ha_device.id)

    connection.send_result(msg["id"], {
        "removed": True,
        "removed_trigger_ids": [t.id for t in removed],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/pin",
    vol.Required("remote_id"): str,
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_pin_trigger_remote_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add a device to a remote's pin list (signpost 3, Track 2 item 5
    / section 0b). Storage only -- no retransmit, no derivation, no
    live behavior; see TriggerRemote.pinned_device_ids's docstring.
    Idempotent: pinning an already-pinned device is a no-op, not an
    error, matching the set semantics of the header Pin: chip group
    it feeds (signpost 4).
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    device_id = msg["device_id"]
    if device_id not in remote.pinned_device_ids:
        from datetime import UTC, datetime

        remote.pinned_device_ids.append(device_id)
        # A NEW pin on a toggle-power device follows its toggle rather
        # than relaying it (owner ruling, GH #183): the usual reason to
        # pin an air conditioner's own handset is that the unit hears it
        # too, and relaying a toggle then turns the unit back. A pin made
        # before this, or onto a device that toggles only later, relays
        # as it always did; ``trigger-remote/pin-relay`` changes either.
        from .send_follow import device_toggles_power

        pinned_device = store.get_device(device_id)
        if (
            pinned_device is not None
            and device_toggles_power(pinned_device)
            and device_id not in remote.follow_only_device_ids
        ):
            remote.follow_only_device_ids.append(device_id)
        remote.updated_at = datetime.now(UTC).isoformat()
        # Signpost 4, Track 1: a pin with no derived button map drives
        # nothing, so derivation is part of pinning rather than a
        # follow-up call a caller could forget to make.
        from .pin_bindings import rederive_remote

        rederive_remote(store, remote)
        store.update_trigger_remote(remote)
        await store.async_save()
    # A typed Remote that maps nothing takes its buttons from the Device
    # it is pinned to, once the bindings above say which button is which
    # (owner bench, 2026-10-27; ``remote_state.fill_on_pin``). Run on a
    # repeated pin too, so pinning again fills a Remote typed before the
    # fill existed. Never over a mapping that is there.
    from .remote_state import fill_on_pin

    fill = fill_on_pin(store, remote, device_id)
    if fill is not None:
        from datetime import UTC, datetime

        remote.updated_at = datetime.now(UTC).isoformat()
        store.update_trigger_remote(remote)
        await store.async_save()
        from .event import sync_remote_entities

        sync_remote_entities(hass, data["config_entry"].entry_id)
    # A pinned matrix device's index is what a send reads its merged
    # groups from, and nothing else builds it for a device pinned while
    # running whose words match its remote's: without this the dial
    # rule would stay off for that pairing until a restart. Only for a
    # matrix remote, the only kind whose sends read it.
    device = store.get_device(device_id)
    listener = data.get("matrix_listener")
    if (
        listener is not None
        and remote.climate_matrix
        and device is not None
        and device.climate_matrix
    ):
        listener.warm_index(device_id)
    connection.send_result(msg["id"], {
        "pinned_device_ids": list(remote.pinned_device_ids),
        "follow_only_device_ids": list(remote.follow_only_device_ids),
        "track_only_device_ids": list(remote.track_only_device_ids),
        # What the pin filled, as set-type reports it.
        "fill_source": fill.source if fill is not None else None,
        "fill_count": fill.count if fill is not None else 0,
        "fill_device_name": fill.device_name if fill is not None else None,
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/unpin",
    vol.Required("remote_id"): str,
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_unpin_trigger_remote_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove a device from a remote's pin list. Storage only, same
    scope as ws_pin_trigger_remote_device. Idempotent: unpinning a
    device that was never pinned is a no-op, not an error.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    device_id = msg["device_id"]
    if device_id in remote.pinned_device_ids:
        from datetime import UTC, datetime

        remote.pinned_device_ids.remove(device_id)
        # How the pin behaved goes with the pin (GH #183, GH #294).
        remote.drop_pin_mode(device_id)
        remote.updated_at = datetime.now(UTC).isoformat()
        # The unpinned device's map goes with it: derive_bindings walks
        # pinned devices only, so re-deriving here drops the stale entry
        # in the same write that drops the pin. No orphan can outlive
        # the pin and drive a device the user just detached.
        from .pin_bindings import rederive_remote

        rederive_remote(store, remote)
        store.update_trigger_remote(remote)
        await store.async_save()
    connection.send_result(msg["id"], {
        "pinned_device_ids": list(remote.pinned_device_ids),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/pin-mode",
    vol.Required("remote_id"): str,
    vol.Required("device_id"): str,
    # Each is optional, and left as stored when omitted, so a settings
    # dialog writes only what was changed in it (GH #378 follow-up).
    vol.Optional("mode"): vol.In(PIN_MODES),
    # The pin's Ignore echoes box (GH #378).
    vol.Optional("ignore_echoes"): bool,
})
@websocket_api.async_response
async def ws_set_pin_mode(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Choose what a pin does with the presses its remote hears.

    ``send``: every press is sent to the device, for a device out of the
    handset's sight. ``except_power``: every press but the power toggle
    (GH #183), for a toggle-power device that hears its own Power button;
    refused on a device without one. ``track``: nothing is sent and the
    device's entity follows every press (GH #294), for a device that
    hears the remote itself. Both stored lists are written together.

    ``ignore_echoes`` (GH #378), when given, checks or unchecks the pin's
    Ignore echoes box. A Track only pin sends nothing and has no box: it
    always reads checked, whatever is asked.

    Either may be omitted and is then left as stored, so a dialog opened
    before the other end of the pin saved writes back only what changed
    in it.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return
    device_id = msg["device_id"]
    if device_id not in remote.pinned_device_ids:
        connection.send_error(
            msg["id"], "not_found", "That device is not pinned to this remote"
        )
        return
    mode = msg.get("mode")
    if mode == PIN_MODE_EXCEPT_POWER:
        from .send_follow import device_toggles_power

        device = store.get_device(device_id)
        if device is None or not device_toggles_power(device):
            connection.send_error(
                msg["id"], "invalid_mode",
                "That device has no one-button power to leave out",
            )
            return
    changed = mode is not None and remote.set_pin_mode(device_id, mode)
    if "ignore_echoes" in msg and remote.pin_mode(device_id) != PIN_MODE_TRACK:
        changed = remote.set_ignore_echoes(
            device_id, msg["ignore_echoes"]
        ) or changed
    if changed:
        from datetime import UTC, datetime

        remote.updated_at = datetime.now(UTC).isoformat()
        store.update_trigger_remote(remote)
        await store.async_save()
    connection.send_result(msg["id"], {
        "follow_only_device_ids": list(remote.follow_only_device_ids),
        "track_only_device_ids": list(remote.track_only_device_ids),
        "echoes_heard_device_ids": list(remote.echoes_heard_device_ids),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/duplicate",
    vol.Required("remote_id"): str,
    vol.Required("new_name"): str,
    # Track 2 item 6: the duplicate dialog footer's receiver-chip
    # picker, defaulting to the source's scope but overridable before
    # Create. Omitted entirely (not just empty) means "inherit the
    # source's scope unchanged" -- the pre-item-6 behavior, preserved
    # for any other caller of this endpoint. An explicit empty list is
    # a real override (unscoped), not "no opinion".
    vol.Optional("receiver_scope"): [str],
})
@websocket_api.async_response
async def ws_duplicate_trigger_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clone a named trigger remote AND its triggers under a new name.

    Add Popups signpost 2, Track 5 (owner ruling 2026-08-14): unlike
    ``ws_duplicate_device``, which explicitly excludes triggers (see
    ``IRDevice.clone``'s own docstring), a trigger remote's triggers
    are its entire content -- an empty duplicate would just be a
    second empty shell, which ``ws_create_trigger_remote`` already
    covers. Every trigger is copied with a fresh id, the source's
    enabled state carried over as-is (owner-accepted trade-off: if the
    source remote is still receiving real signals, both it and the
    copy fire until the user turns off or deletes the ones they do
    not want live -- ir-duplicate-trigger-remote-dialog.ts's own hint
    text says this plainly), fire_count/last_fired_at/alias_history
    reset to a clean slate, and receiver_entity_ids forced empty --
    named-remote rows never carry per-trigger receiver scope
    (2026-08-10 ruling), only the remote-level receiver_scope, which
    the clone already inherited via ``TriggerRemote.clone``.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    source = store.get_trigger_remote(msg["remote_id"])
    if source is None:
        connection.send_error(msg["id"], "not_found", "Trigger remote not found")
        return

    new_name = msg["new_name"].strip()
    if not new_name:
        connection.send_error(
            msg["id"], "invalid_format", "Name cannot be empty"
        )
        return

    clone = source.clone(new_name)
    if "receiver_scope" in msg:
        clone.receiver_scope = list(msg["receiver_scope"])
    if clone.climate_matrix:
        # Same shape as ws_duplicate_device: the file rides along under
        # the copy's id, and a failed copy clears the flag rather than
        # leaving a remote that claims a lattice it cannot read.
        #
        # No porthole rows to drop here, unlike the device duplicate: a
        # trigger remote carries triggers, not commands.
        from .matrix_store import copy_matrix

        copied_matrix = await hass.async_add_executor_job(
            copy_matrix, hass.config.config_dir, source.id, clone.id
        )
        if copied_matrix:
            _invalidate_remote_matrix(data, clone.id)
            _warm_remote_matrix(data, clone.id)
        else:
            clone.climate_matrix = False
    store.add_trigger_remote(clone)

    from .event import sync_trigger_entities

    entry_id = data["config_entry"].entry_id
    copied: list[IRTrigger] = []
    new_ids: dict[str, str] = {}
    for trig in store.get_triggers_for_remote(source.id):
        new_trigger = IRTrigger(
            name=trig.name,
            signal_fingerprint=trig.signal_fingerprint,
            protocol=trig.protocol,
            code=trig.code,
            min_hits=trig.min_hits,
            enabled=trig.enabled,
            source_device_id=trig.source_device_id,
            source_command_id=trig.source_command_id,
            receiver_entity_ids=[],
            byte_hash=trig.byte_hash,
            decoded_fingerprint=trig.decoded_fingerprint,
            trigger_remote_id=clone.id,
            # The CODE's provenance, not the click's. Duplicating is a
            # manual action and the clone's own origin says so, but a
            # copied trigger still holds the bytes its source got from
            # wherever it got them -- stamping "manual" here told the
            # identity rules a wig-minted row had been typed by hand
            # (2026-08-18, receiver-tolerant identity).
            origin=trig.origin,
        )
        if is_rf(trig):
            copy_rf_signal(trig, new_trigger)
        store.add_trigger(new_trigger)
        sync_trigger_entities(hass, entry_id, trigger=new_trigger)
        copied.append(new_trigger)
        new_ids[trig.id] = new_trigger.id

    # A typed Remote's copy keeps its type, and its mapping follows the
    # buttons to their new ids (round 2a). A key whose button did not
    # copy is dropped.
    clone.entity_config.command_mapping = {
        key: new_ids[trigger_id]
        for key, trigger_id in clone.entity_config.command_mapping.items()
        if trigger_id in new_ids
    }

    await store.async_save()
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    ha_device_id = _register_trigger_remote_ha_device(
        hass, entry_id, clone
    )

    connection.send_result(msg["id"], {
        **clone.to_dict(),
        "ha_device_id": ha_device_id,
        "trigger_count": len(copied),
    })


# --- Wigs (v0.7.0 Big Wig): the closet over WebSocket ---
#
# All closet I/O is blocking file work and runs in the executor. Filename
# inputs are guarded by safe_wig_filename inside wig_store; upload text is
# schema-validated BEFORE anything touches disk (wigs.md section 4).


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/list",
})
@websocket_api.async_response
async def ws_wigs_list(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The Wigs tab payload: local wigs with metadata, invalid files
    with their validation reasons, library codebooks for the brand rows,
    and the library version stamp for the toolbar. Each wig carries its
    fitting summary so the fitted / not fitted filter and the row
    markers never recompute from raw fittings (fitting-flow.md 5.2)."""
    # Second Fitting v3 punch list item 8: "yours" is keyed on this
    # install's public signing key, not the typed handle against the
    # HA username -- see claims_summary's install_key parameter.
    from .fitting_signing import async_get_public_key

    install_key = await async_get_public_key(hass)

    entry_data = _get_first_entry_data(hass)

    def _scan() -> dict[str, Any]:
        from .code_library import get_tree, library_available
        from .wig_climate import matrix_summary
        from .wig_comb import receipt_summary
        from .wig_fitting import claims_summary
        from .wig_store import scan_wigs

        scan = scan_wigs(hass.config.config_dir)
        # Adopt Device (v0.8.1): which HAIR devices already carry this
        # wig's codes, by the same tiered identity match the catalog
        # rows use. Identities come content-hash cached.
        store = entry_data.get("store") if entry_data else None
        hair_devices = store.get_all_devices() if store else []
        index = _assignment_index(hair_devices)
        # Item 0.1's remote half: same shape, trigger-remote side.
        trigger_remotes = store.get_all_trigger_remotes() if store else []
        all_triggers = store.get_all_triggers() if store else []
        remotes_by_id = {r.id: r for r in trigger_remotes}
        trigger_index = _trigger_assignment_index(
            all_triggers, remotes_by_id
        )
        library = get_tree() if library_available() else []
        try:
            from importlib.metadata import version

            lib_version = version("infrared-protocols")
        except Exception:
            lib_version = None
        return {
            "wigs": [
                {
                    "filename": loaded.path.name,
                    "name": loaded.wig.name,
                    "brand": loaded.wig.brand,
                    "model": loaded.wig.model,
                    "notes": loaded.wig.notes,
                    "origin": loaded.wig.origin,
                    "signal_count": len(loaded.wig.signals),
                    "signals": [
                        sig.alias for sig in loaded.wig.signals
                    ],
                    "kind": loaded.wig.kind,
                    # What the dropdown should select, and the file's
                    # own word when the list cannot place it (ruled
                    # 2026-09-16). Derived here so the closet does not
                    # re-implement the alias map, and beside ``kind``
                    # rather than instead of it: ``kind`` is still what
                    # the file says, which is what search and the
                    # download name read.
                    **_kind_fields(loaded.wig.kind),
                    "identifiers": loaded.wig.identifiers,
                    # The closet's matrix summary (owner ruling
                    # 2026-07-28): state count, vocabularies, and temp
                    # bounds so matrix rows render their "N states"
                    # chip and peek summary without loading cells.
                    "matrix": (
                        matrix_summary(loaded.wig.climate)
                        if loaded.wig.climate is not None else None
                    ),
                    "fitting": claims_summary(loaded.wig, install_key),
                    # The comb glyph's state. None means NO RECEIPT --
                    # nobody has combed this wig -- which is deliberately
                    # not the same as clean, and the row draws the same
                    # plain grey for both with the tooltip telling them
                    # apart (owner ruling CG3).
                    "comb": receipt_summary(loaded.wig),
                    "linked_devices": [
                        {**entry, "kind": "device"}
                        for entry in _wig_linked_devices(
                            loaded.wig, index, hair_devices
                        )
                    ] + [
                        {**entry, "kind": "remote"}
                        for entry in _wig_linked_remotes(
                            loaded.wig, trigger_index, trigger_remotes
                        )
                    ],
                }
                for loaded in scan.wigs
            ],
            "invalid": [
                {"filename": bad.path.name, "errors": bad.errors}
                for bad in scan.invalid
            ],
            "library": library,
            "library_version": lib_version,
        }

    connection.send_result(
        msg["id"], await hass.async_add_executor_job(_scan)
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/upload",
    # 4 MB, raised from 1 MB (Smart Perm). The old cap was well under the
    # format's own 16 MB ceiling, so the two largest wigs in a real closet
    # could not be re-dropped -- and those are exactly the big SmartIR
    # lattices combing exists to examine. 4 MB rather than the full 16
    # deliberately: aiohttp's WebSocket frame limit defaults to 4 MiB, so a
    # larger schema cap would move the failure from a message we can
    # explain to a connection drop we cannot. Anything bigger goes in
    # through the wigs folder, which never touches a WS frame; the drop
    # zone says so rather than just refusing.
    vol.Required("text"): vol.All(str, vol.Length(min=2, max=4_000_000)),
    vol.Optional("filename"): vol.All(str, vol.Length(max=300)),
    # The reverse-supersession re-confirm (v0.9.7 Second Fitting,
    # amendment v2 section 3): set once the owner has seen the "a newer
    # wig here supersedes this one" dialog and chosen Import Anyway, so
    # the second call skips straight past the check that would
    # otherwise fire again on the identical text.
    vol.Optional("confirmed", default=False): bool,
})
@websocket_api.async_response
async def ws_wigs_upload(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The import funnel (wigs.md section 8): a native wig writes
    straight to the closet; a recognized foreign format (SmartIR,
    Flipper .ir, LIRC) converts to wigs first, stamped
    ``converted:<format>``. Either way, validation happens BEFORE
    anything touches disk, and per-signal conversion skips come back
    as reasons instead of vanishing.

    Ancestry only ever points backward -- a successor names the wig it
    replaced, never the reverse -- so a re-dropped ORIGINAL, once its
    successor already exists in this closet, would otherwise file as a
    silent twin nothing else ever looks at (owner bench find, amendment
    v2 section 3). The reverse lookup catches it here, before anything
    touches disk: unlike the forward doorway's CANCEL, which deletes an
    arrival already written, Cancel on THIS dialog means the upload
    never happened at all.
    """

    def _upload() -> dict[str, Any]:
        from datetime import UTC, datetime

        from .wig_adapters import convert, sniff
        from .wig_climate import matrix_summary
        from .wig_comb import comb_wig, receipt_summary, stamp_receipt
        from .wig_format import (
            drop_legacy_fittings,
            parse_wig,
            serialize_wig,
            wig_content_hash,
        )
        from .wig_store import scan_wigs, write_wig_text

        text = msg["text"]
        today = datetime.now(UTC).date().isoformat()

        def _combed(wig) -> dict[str, Any] | None:
            """Comb before the file lands, and stamp what was found.

            Import is the cheapest moment in a wig's life to look: no
            fittings, no signatures, no shop copies, and it is precisely
            the moment you know a converter was involved. The receipt
            rides in wig extra, outside every canonical hash, so this
            never changes what the wig IS -- only what is known about it.
            """
            stamp_receipt(wig, comb_wig(wig), today)
            return receipt_summary(wig)

        # Content hashes of everything already hanging, so a re-dropped
        # file gets a duplicate receipt (yellow, owner ruling) instead
        # of silently minting -2, -3, ... twins. The file still writes:
        # keeping it is the user's call, the receipt just tells them.
        # wig_content_hash, not signals_content_hash (2026-07-28):
        # matrix wigs carry empty/near-empty flat signal lists, so
        # hashing only the signals made EVERY matrix wig collide on the
        # empty-list hash (owner bench: a Mitsubishi drop got "already
        # in Toyotomi"). wig_content_hash is cells-aware for matrix
        # wigs and byte-identical to the old hash for signal wigs.
        scanned = scan_wigs(hass.config.config_dir).wigs
        existing: dict[str, list[dict[str, Any]]] = {}
        for loaded in scanned:
            existing.setdefault(
                wig_content_hash(loaded.wig), []
            ).append({
                "filename": loaded.path.name,
                "brand": loaded.wig.brand,
            })

        def _row_fields(wig, filename: str) -> dict[str, Any]:
            """THE PICKER ROW (B4, issue 6). Everything here is already
            computed by the work this handler does anyway, and the drop
            path used to go and get it again by running a whole
            wigs/list -- a re-scan and re-parse of EVERY wig in the
            closet, with claims, receipts and matrix summaries for each,
            to find the one row whose filename it had known since the
            write. The wait was long enough that the owner doubted the
            drop had registered. wigs/list is unchanged; this is the
            drop path's shortcut, not a replacement for it.

            Lifted out of ``_entry`` for R2 (issue 11): the
            reverse-supersession answer hands back the SUCCESSOR's row
            in exactly this shape, so the drop path can offer to create
            from the newer wig without a second round trip. One
            definition, so the two answers cannot drift into describing
            a wig differently.
            """
            return {
                "filename": filename,
                "name": wig.name,
                "brand": wig.brand,
                "model": wig.model,
                "kind": wig.kind,
                **_kind_fields(wig.kind),
                "signal_count": len(wig.signals),
                "matrix": (
                    matrix_summary(wig.climate)
                    if wig.climate is not None else None
                ),
            }

        def _entry(wig, filename: str) -> dict[str, Any]:
            matches = existing.get(
                wig_content_hash(wig), []
            )
            return {
                **_row_fields(wig, filename),
                "duplicate_of": (
                    matches[0]["filename"] if matches else None
                ),
                "duplicates": matches,
            }

        result = parse_wig(text)
        if result.ok:
            # REVERSE SUPERSESSION (v0.9.7 Second Fitting, amendment v2
            # section 3, owner bench find). The forward check below
            # asks what THIS wig supersedes; this asks who supersedes
            # THIS wig -- a closet wig whose own supersedes chain
            # already names the arrival's id outranks it, and nothing
            # else in the funnel would ever notice. Checked against the
            # id the file itself carries, before anything touches disk,
            # so Cancel here can mean "nothing filed" rather than the
            # forward doorway's "delete what just filed".
            if not msg.get("confirmed") and result.wig.wig_id:
                for loaded in scanned:
                    if result.wig.wig_id in loaded.wig.supersedes:
                        return {
                            "success": True,
                            "filenames": [],
                            "files": [],
                            # R2 (issue 11): the answer carries the
                            # SUPERSEDING wig's own picker row, so the
                            # ghost-drop path can offer "use the newer
                            # one" and go straight into the create
                            # dialog with it. Additive -- name and
                            # signal_count keep their meaning and their
                            # place, and the Wigs tab's re-confirm
                            # dialog reads exactly what it always did.
                            # The comb is this wig's EXISTING receipt,
                            # not a fresh comb run: it was combed when
                            # it arrived, and re-combing a closet wig
                            # here would stamp a receipt nothing ever
                            # writes back.
                            "reverse_supersession": {
                                **_row_fields(
                                    loaded.wig, loaded.path.name,
                                ),
                                "comb": receipt_summary(loaded.wig),
                            },
                        }

            # Pre-claims fittings are DROPPED on import (hard rule 6),
            # keyed on the SHAPE of each entry rather than the file's
            # major -- this branch itself wrote /3 files carrying the
            # old whole-wig shape before claims landed, so the stamp
            # cannot be trusted to describe the block. They cannot
            # become claims: a whole-file hash says "all these bytes"
            # and carries no information about which rows anybody
            # actually proved, so converting one would manufacture
            # evidence nobody gave.
            dropped = drop_legacy_fittings(result.wig)
            comb = _combed(result.wig)
            # The receipt means the file written is no longer byte-for-byte
            # what was dropped, so it goes out through the serializer -- the
            # same shape every edit re-saves in.
            filename = write_wig_text(
                hass.config.config_dir, serialize_wig(result.wig),
                result.wig.name,
            )
            if filename is None:
                return {"success": False, "errors": ["could not write file"]}
            entry = _entry(result.wig, filename)
            entry["comb"] = comb
            entry["dropped_fittings"] = dropped
            out: dict[str, Any] = {
                "success": True,
                "filename": filename,
                "filenames": [filename],
                "files": [entry],
                "format": "wig",
                "skipped": [],
                "folds": [],
                "dropped_fittings": dropped,
            }
            # SUPERSESSION (v0.9.7 Second Fitting). The file is written --
            # it arrived, it files. When it names an ancestor still in
            # this closet, the response also carries the replace-flow
            # invitation. The block is an invitation, not a hold.
            from .wig_save import detect_supersession

            supersession = detect_supersession(
                hass.config.config_dir, result.wig, devices
            )
            if supersession is not None:
                out["supersession"] = supersession
            return out

        # Not a wig: sniff for a foreign format before reporting the
        # wig-schema errors (a SmartIR file failing wig validation is
        # noise; the real answer is "convert it"). A file two formats
        # claim at the same rank is not "nothing": convert() answers it
        # with the refusal naming both, which is the useful message.
        sniffed = sniff(text, msg.get("filename", ""))
        if sniffed.format is None and not sniffed.candidates:
            return {"success": False, "errors": result.errors}
        converted = convert(text, msg.get("filename", ""))
        if converted.error and not converted.wigs:
            return {"success": False, "errors": [converted.error]}
        # The flash promises "see the wig notes" for skipped signals, so
        # the reasons genuinely go into the notes (owner catch: the
        # pointer used to point at nothing).
        if converted.skipped:
            summary = "; ".join(converted.skipped[:8])
            if len(converted.skipped) > 8:
                summary += f"; and {len(converted.skipped) - 8} more"
            for wig in converted.wigs:
                base = (wig.notes or "").rstrip(". ")
                wig.notes = f"{base}. Import notes: {summary}"[:1900]
        filenames: list[str] = []
        files: list[dict[str, Any]] = []
        for wig in converted.wigs:
            comb = _combed(wig)
            filename = write_wig_text(
                hass.config.config_dir, serialize_wig(wig), wig.name
            )
            if filename is not None:
                filenames.append(filename)
                entry = _entry(wig, filename)
                entry["comb"] = comb
                files.append(entry)
        if not filenames:
            return {"success": False, "errors": ["could not write files"]}
        return {
            "success": True,
            "filename": filenames[0],
            "filenames": filenames,
            "files": files,
            "format": converted.format,
            "skipped": converted.skipped,
            # Named, not silent: the one place import transforms rather
            # than transcodes.
            "folds": converted.folds,
        }

    # Fetched on the loop and handed to the executor job: the arriving
    # wig's ancestry is matched against the devices this closet holds.
    data = _get_first_entry_data(hass)
    store = data.get("store") if data else None
    devices = list(store.get_all_devices()) if store is not None else []
    connection.send_result(
        msg["id"], await hass.async_add_executor_job(_upload)
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/comb",
    vol.Required("filename"): vol.All(str, vol.Length(max=300)),
})
@websocket_api.async_response
async def ws_wigs_comb(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Comb one wig on demand and refresh its receipt.

    Import is where combing pays off most, but a wig is not static: a
    REPLACE changes its codes, and a receipt written before that describes
    codes which no longer exist. This is how the receipt catches up -- and
    how the wigs that predate combing entirely get looked at at all.

    Runs in the executor. A 2,689-cell Mitsubishi is real, the checks walk
    every cell several times, and none of that belongs on the event loop.
    """
    def _comb() -> dict[str, Any] | None:
        from datetime import UTC, datetime

        from .wig_comb import comb_wig, stamp_receipt
        from .wig_format import serialize_wig
        from .wig_store import (
            forget_wig,
            load_wig,
            safe_wig_filename,
            wigs_dir,
        )

        filename = msg["filename"]
        if not safe_wig_filename(filename):
            return None
        wig = load_wig(hass.config.config_dir, filename)
        if wig is None:
            return None
        report = comb_wig(wig)
        stamp_receipt(
            wig, report, datetime.now(UTC).date().isoformat()
        )
        path = wigs_dir(hass.config.config_dir) / filename
        if path.is_file():
            path.write_text(serialize_wig(wig), encoding="utf-8")
            forget_wig(hass.config.config_dir, filename)
        return {
            "filename": filename,
            "name": wig.name,
            "matrix": wig.climate is not None,
            **wig.extra["comb"],
        }

    result = await hass.async_add_executor_job(_comb)
    if result is None:
        connection.send_error(msg["id"], "not_found", "Wig not found")
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/delete",
    vol.Required("filename"): vol.All(str, vol.Length(max=300)),
})
@websocket_api.async_response
async def ws_wigs_delete(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Delete a local wig file (user wigs only by construction; library
    codebooks are not files in the closet).

    Bench report (2026-08-06): deleting a wig left every device that
    pointed at it holding a dead ``source_wig_id`` -- UPDATE CLOSET
    WIG kept offering itself on a file that no longer existed, "From:"
    read blank, and the summary line claimed a match it had no file
    left to check. The supersede/replace path already relinks
    affected devices to the successor when a file goes away; a plain
    delete has no successor to relink to, so it clears the pointer
    instead.
    """
    from .wig_store import delete_wig, load_wig

    def _load_id() -> str | None:
        wig = load_wig(hass.config.config_dir, msg["filename"])
        return wig.wig_id if wig is not None else None

    wig_id = await hass.async_add_executor_job(_load_id)

    deleted = await hass.async_add_executor_job(
        delete_wig, hass.config.config_dir, msg["filename"]
    )

    cleared: list[str] = []
    if deleted and wig_id:
        data = _get_first_entry_data(hass)
        if data is not None:
            store = data["store"]
            manager: DeviceManager = data["device_manager"]
            for device in store.get_all_devices():
                if device.source_wig_id == wig_id:
                    device.source_wig_id = None
                    await manager.async_update_device(device)
                    cleared.append(device.id)

    connection.send_result(
        msg["id"], {"deleted": deleted, "devices_cleared": cleared}
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/supersede",
    vol.Required("new_filename"): vol.All(str, vol.Length(max=300)),
    vol.Optional("old_filename", default=""): vol.All(
        str, vol.Length(max=300)
    ),
    vol.Optional("relink", default=True): bool,
    vol.Optional("topup_device_ids", default=list): [
        vol.All(str, vol.Length(max=100))
    ],
    # Second Fitting v3, Commit 5: a diverged, sourced Perfect Fit save
    # already deletes and relinks inside hair/wigs/save's own write
    # (Commit 2's replace: true). The closing screen's top-up offer
    # reaches this same endpoint afterward for the delta alone, no
    # pair, no delete.
    vol.Optional("topup_only", default=False): bool,
})
@websocket_api.async_response
async def ws_wigs_supersede(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Perform the replace a superseding wig invites (v0.9.7), or, with
    ``topup_only`` set (Second Fitting v3, Commit 5), just the topup
    half alone.

    The full path: delete the superseded file, repoint its devices to
    the successor, and top up each chosen device with the arrival's
    rows it lacks. The pair is RE-VERIFIED first -- the old file's id
    must still appear in the new file's ancestry -- because the closet
    can change while the dialog is open, and a stale confirm must
    refuse rather than delete the wrong file. Rows a device already
    has (by digest) are never touched.

    The topup-only path exists because Commit 2's ``replace: true`` on
    ``hair/wigs/save`` already does the delete-and-relink half of this
    inside the SAME write a diverged, sourced Perfect Fit save
    performs -- calling this endpoint's full path afterward would try
    to re-verify and delete a file that is already gone. ``topup_only``
    skips straight to the topup loop against the wig ``new_filename``
    already names: no pair, no delete.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    manager: DeviceManager = data["device_manager"]

    topup_only = bool(msg.get("topup_only", False))
    old_filename = msg.get("old_filename") or ""

    if topup_only:

        def _load_new() -> Any:
            from .wig_store import load_wig

            return load_wig(hass.config.config_dir, msg["new_filename"])

        new_wig = await hass.async_add_executor_job(_load_new)
        if new_wig is None:
            connection.send_error(msg["id"], "not_found", "Wig not found")
            return
        old_id = None
        new_id = new_wig.wig_id
        deleted = False
        relink = False
    else:
        if not old_filename:
            connection.send_error(
                msg["id"], "old_filename_required",
                "old_filename is required unless topup_only is set",
            )
            return

        def _load() -> tuple[Any, Any]:
            from .wig_store import load_wig

            return (
                load_wig(hass.config.config_dir, msg["new_filename"]),
                load_wig(hass.config.config_dir, old_filename),
            )

        new_wig, old_wig = await hass.async_add_executor_job(_load)
        if new_wig is None or old_wig is None:
            connection.send_error(msg["id"], "not_found", "Wig not found")
            return

        old_id = old_wig.wig_id
        new_id = new_wig.wig_id
        # The pair re-verify: the old file's id must still be in the new
        # file's ancestry, or the closet changed under the dialog and this
        # confirm is stale. Refuse cleanly rather than delete the wrong file.
        if not old_id or old_id not in new_wig.supersedes:
            connection.send_error(
                msg["id"], "pair_changed",
                "These wigs are no longer a supersession pair",
            )
            return

        def _delete() -> bool:
            from .wig_store import delete_wig

            return delete_wig(hass.config.config_dir, old_filename)

        deleted = await hass.async_add_executor_job(_delete)
        relink = bool(msg.get("relink", True))

    from .wig_format import signal_row_digest, wig_row_digests

    topup_ids = set(msg.get("topup_device_ids") or [])

    identities: list[Any] | None = None
    findings: dict[str, Any] = {}
    suspects: set[str] = set()
    if topup_ids:
        from .wig_comb import suspect_findings
        from .wig_identity import wig_signal_identities

        identities = await hass.async_add_executor_job(
            wig_signal_identities, new_wig
        )
        findings = suspect_findings(new_wig)
        suspects = set(findings)

    receipts: list[dict[str, Any]] = []
    for device in store.get_all_devices():
        do_relink = (
            relink and old_id is not None and device.source_wig_id == old_id
        )
        do_topup = device.id in topup_ids
        if not (do_relink or do_topup):
            continue
        relinked = False
        if do_relink:
            device.source_wig_id = new_id
            relinked = True
        added = 0
        if do_topup and identities is not None:
            from .wig_export import build_wig_from_device

            build = build_wig_from_device(
                device, signal_store=data.get("signal_store")
            )
            have = (
                set(wig_row_digests(build.wig))
                if build.wig is not None else set()
            )
            for i, (sig, ident) in enumerate(
                zip(new_wig.signals, identities, strict=True), start=1
            ):
                # Only the delta: a row the device already has, by digest,
                # is never re-minted (no twin commands on a top-up).
                if ident is None or signal_row_digest(sig) in have:
                    continue
                command = _command_from_wig_signal(
                    sig, ident, suspects, findings, i
                )
                # Never a captured rolling code: HAIR never sends one it heard.
                if rolling_row(command) is not None or _suspected_row(
                    data.get("signal_store"), command
                ):
                    continue
                device.add_command(command)
                manager._auto_map_command(device, command)
                added += 1
        await manager.async_update_device(device)
        receipts.append({
            "id": device.id,
            "name": device.name,
            "relinked": relinked,
            "commands_added": added,
        })

    connection.send_result(msg["id"], {
        "deleted": deleted,
        "old_filename": old_filename,
        "new_filename": msg["new_filename"],
        "devices": receipts,
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/claims",
    vol.Required("filename"): vol.All(str, vol.Length(max=300)),
})
@websocket_api.async_response
async def ws_wigs_claims(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The ledger: who attested what about this wig, in full detail.

    A pure read. It replaced a tab inside the fitting dialog, which
    could reach the rows it was reporting on; this cannot, and there is
    deliberately no companion write command to pair it with. Everything
    in the payload is derived at read time from the claims on the file,
    so an edited row shows up as orphaned the moment it is edited
    rather than whenever somebody remembers to invalidate something.
    """
    # Second Fitting v3 punch list item 8: same key-based "mine" as
    # the Wigs tab summary -- see claims_summary's install_key.
    from .fitting_signing import async_get_public_key

    install_key = await async_get_public_key(hass)

    def _read() -> dict[str, Any] | None:
        from .wig_fitting import claims_ledger
        from .wig_format import parse_wig
        from .wig_store import read_wig_text

        text = read_wig_text(hass.config.config_dir, msg["filename"])
        if text is None:
            return None
        parsed = parse_wig(text)
        if not parsed.ok or parsed.wig is None:
            return None
        return claims_ledger(parsed.wig, install_key)

    ledger = await hass.async_add_executor_job(_read)
    if ledger is None:
        connection.send_error(msg["id"], "not_found", "Wig not found")
        return
    connection.send_result(
        msg["id"], {"filename": msg["filename"], **ledger}
    )


#: Refusal code for a write whose ``kind`` is not on KIND_LIST and not
#: an alias of anything on it. The schemas still accept any string of a
#: sane length, so an old client reaches the handler and gets told what
#: is wrong rather than being cut off at the door with a validation
#: error it cannot read.
INVALID_KIND = "invalid_kind"


def _invalid_kind_message(value: str) -> str:
    """Name the value. "Invalid kind" alone leaves somebody guessing
    which of the fields they submitted the server disliked."""
    return (
        f'"{value.strip()}" is not a kind HAIR knows. '
        "Pick one from the list."
    )


def _kind_fields(raw: str | None) -> dict[str, Any]:
    """``kind_key`` and ``kind_raw`` for a wig payload.

    The dropdown needs to know which option to select and whether the
    file says something the list cannot place; both come off
    ``kind_display`` so the panel never carries a second copy of the
    alias map. ``kind_raw`` is None whenever the file's word and the
    list's word are the same thing.
    """
    from .wig_format import kind_display

    key, raw_value = kind_display(raw)
    return {"kind_key": key, "kind_raw": raw_value}


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/kinds",
})
@callback
def ws_wigs_kinds(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The kind vocabulary, in dropdown order.

    ONE LIST, ONE PLACE (ruled 2026-09-16). The list lives in
    ``wig_format.KIND_LIST`` and the panel reads it from here rather
    than carrying a copy, which is how the old eleven words managed to
    exist in three hand-maintained places and disagree with each other.
    Each entry hands over the key a file stores, the device type it
    seeds in the adopt dialog, and the locale key for its label -- the
    panel translates, the server never does.

    Synchronous and argument-free: it is a constant, so there is
    nothing to read off disk and nothing to wait for. The panel asks
    once per session.
    """
    from .wig_format import KIND_LIST

    connection.send_result(msg["id"], {
        "kinds": [
            {
                "key": entry.key,
                "device_type": entry.device_type,
                "label_key": entry.label_key,
            }
            for entry in KIND_LIST
        ],
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/get",
    vol.Required("filename"): vol.All(str, vol.Length(max=300)),
})
@websocket_api.async_response
async def ws_wigs_get(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Raw file text for the editor popover's download / copy-JSON.

    These are the SHARE paths, and they hand back the file BYTE FOR
    BYTE. They used to strip first: while a fitting was a session, a
    file could carry a draft or a half-walked checklist, and shipping
    one of those to a stranger would have shared progress dressed as an
    attestation. v0.9.5 deleted the state that made stripping necessary
    -- a fitting is now a bundle of claims written once at save, so
    nothing on disk is ever mid-flight, and every claim on the file is
    already something somebody signed and meant. Handing back the
    original bytes is therefore both simpler and more honest, and it
    keeps hand-authored formatting intact on an ordinary download."""
    def _read() -> tuple[str | None, str | None]:
        from .wig_format import download_filename, parse_wig
        from .wig_store import read_wig_text

        text = read_wig_text(hass.config.config_dir, msg["filename"])
        if text is None:
            return None, None
        # The download name comes from the wig's own fields (v0.9.7), so
        # it needs the parsed wig. A file that will not parse still
        # downloads under its on-disk name rather than failing the share.
        result = parse_wig(text)
        dl = (
            download_filename(result.wig)
            if result.wig is not None else msg["filename"]
        )
        return text, dl

    text, dl = await hass.async_add_executor_job(_read)
    if text is None:
        connection.send_error(msg["id"], "not_found", "Wig not found")
        return

    connection.send_result(
        msg["id"],
        {
            "filename": msg["filename"],
            "text": text,
            "download_filename": dl,
        },
    )


# Identifier keys editable through the update/export dialogs. UI
# sends single strings; commas split into the format's list form
# (rebadged families carry several UPCs -- wig_format rationale).
_WS_IDENTIFIER_KEYS = ("fcc_id", "upc", "asin", "oem")


def _parse_identifier_input(value: str) -> str | list[str] | None:
    """Dialog input -> identifiers value: None / single / comma list."""
    parts = [p.strip() for p in value.split(",") if p.strip()]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else parts


def _apply_identifier_edits(wig: Any, msg: dict[str, Any]) -> None:
    """Fold the dialog's identifier fields into ``wig.identifiers``.

    A field absent from the message is untouched; present-but-empty
    clears the key; the block drops entirely when nothing remains
    (absent stays absent -- wig_format contract). Keys outside the
    blessed set (hand-authored) are preserved untouched.
    """
    if not any(key in msg for key in _WS_IDENTIFIER_KEYS):
        return
    identifiers = dict(wig.identifiers or {})
    for key in _WS_IDENTIFIER_KEYS:
        if key not in msg:
            continue
        parsed = _parse_identifier_input(msg[key])
        if parsed is None:
            identifiers.pop(key, None)
        else:
            identifiers[key] = parsed
    wig.identifiers = identifiers or None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/update",
    vol.Required("filename"): vol.All(str, vol.Length(max=300)),
    vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Optional("brand"): vol.All(str, vol.Length(max=200)),
    vol.Optional("model"): vol.All(str, vol.Length(max=200)),
    vol.Optional("notes"): vol.All(str, vol.Length(max=2000)),
    vol.Optional("kind"): vol.All(str, vol.Length(max=100)),
    vol.Optional("fcc_id"): vol.All(str, vol.Length(max=200)),
    vol.Optional("upc"): vol.All(str, vol.Length(max=200)),
    vol.Optional("asin"): vol.All(str, vol.Length(max=200)),
    vol.Optional("oem"): vol.All(str, vol.Length(max=200)),
})
@websocket_api.async_response
async def ws_wigs_update(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Editor popover SAVE: update name/brand/model/notes in place.

    The file keeps its filename (renaming on every name edit would break
    anything the user points at the path); signals and unknown keys ride
    through untouched via the parser's preservation contract. An empty
    string clears an optional field."""
    def _update() -> dict[str, Any]:
        from .wig_format import serialize_wig
        from .wig_store import (
            forget_wig,
            load_wig,
            safe_wig_filename,
            wigs_dir,
        )

        filename = msg["filename"]
        wig = load_wig(hass.config.config_dir, filename)
        if wig is None or not safe_wig_filename(filename):
            return {"success": False, "errors": ["wig not found"]}
        if "name" in msg:
            wig.name = msg["name"].strip() or wig.name
        for key in ("brand", "model", "notes"):
            if key in msg:
                setattr(wig, key, msg[key].strip() or None)
        if "kind" in msg:
            # One list (ruled 2026-09-16): a write must name a word on
            # it. The dropdown cannot produce anything else, so this
            # catches an old client or a hand-rolled payload rather
            # than a person, and it refuses instead of storing a word
            # the shop and the next closet will not recognise. An empty
            # string still clears the field, as it always did, and a
            # caller that leaves ``kind`` out entirely leaves the
            # file's own word alone.
            from .wig_format import normalize_kind

            if not msg["kind"].strip():
                wig.kind = None
            else:
                key = normalize_kind(msg["kind"])
                if key is None:
                    return {
                        "success": False,
                        "errors": [_invalid_kind_message(msg["kind"])],
                        "error_code": INVALID_KIND,
                    }
                wig.kind = key
        _apply_identifier_edits(wig, msg)
        path = wigs_dir(hass.config.config_dir) / filename
        path.write_text(serialize_wig(wig), encoding="utf-8")
        forget_wig(hass.config.config_dir, filename)
        return {"success": True, "filename": filename}

    connection.send_result(
        msg["id"], await hass.async_add_executor_job(_update)
    )


# ---------------------------------------------------------------------------
# SAVE TO CLOSET (v0.9.5 Fitting Room): plan, then save
# ---------------------------------------------------------------------------
# Two commands, replacing the fitting family. ``save_plan`` answers what
# the dialog should draw -- CREATE or UPDATE, which rows matched, which
# wig rows nothing covers, what metadata to prefill. ``save`` performs
# it with the person's explicit answers. Nothing is remembered between
# the two: the plan is a photograph, not a session, and a save that
# disagrees with a stale plan simply reports what it actually did.


def _resolve_source(
    hass: HomeAssistant, device: IRDevice
) -> tuple[Any | None, str | None]:
    """The closet wig this device was adopted from, and its filename.

    Resolves by ``wig_id``, never by filename, so renaming a closet file
    does not orphan a device. (None, None) when the device has no source
    or the file is gone; the caller degrades to CREATE and says so.
    """
    if not device.source_wig_id:
        return None, None
    from .wig_store import find_wig_by_id, load_wig

    filename = find_wig_by_id(hass.config.config_dir, device.source_wig_id)
    if filename is None:
        return None, None
    return load_wig(hass.config.config_dir, filename), filename


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/save_plan",
    vol.Required("device_id"): vol.All(str, vol.Length(max=100)),
})
@websocket_api.async_response
async def ws_wigs_save_plan(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """What SAVE TO CLOSET is about to do, for the dialog to draw."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    device = data["store"].get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "HAIR device not found")
        return


    manager: DeviceManager = data["device_manager"]
    matrix = (
        await manager.async_get_matrix(device.id)
        if device.climate_matrix else None
    )
    # This install's public key, for the same-key re-sign notice
    # (Second Fitting v3 punch list, item 1). Fetched here, on the loop,
    # because the storage read is async; handed to the executor job
    # below rather than looked up from inside it.
    from .fitting_signing import async_get_public_key

    signing_key_b64 = await async_get_public_key(hass)
    # Off the loop: resolving the source scans the closet and the
    # checklist decodes a dozen or two prontos. Bounded, but not free,
    # and this runs on a human's click rather than a timer.
    plan = await hass.async_add_executor_job(
        _build_plan, hass, device, matrix, signing_key_b64
    )
    connection.send_result(msg["id"], plan.as_dict())


def _build_plan(
    hass: HomeAssistant,
    device: IRDevice,
    matrix: Any,
    signing_key_b64: str | None = None,
) -> Any:
    from .wig_save import build_save_plan
    from .wig_store import scan_wigs

    source_wig, filename = _resolve_source(hass, device)
    # Bench addendum (2026-08-05): the shelf, for a SUCCESSION's
    # differentiated default name to count past. Already off the loop
    # (see the executor-job comment on the caller below), so one more
    # directory scan alongside the source-wig resolve is the same
    # tradeoff already made there, not a new one.
    existing_names = [
        loaded.wig.name for loaded in scan_wigs(hass.config.config_dir).wigs
    ]
    return build_save_plan(
        device, source_wig, filename, matrix, existing_names,
        signing_key_b64,
    )


_CLAIM_SCHEMA = vol.Schema({
    vol.Required("digest"): vol.All(str, vol.Length(max=64)),
    vol.Required("verdict"): vol.In(list(VERDICTS)),
})

_RENAME_SCHEMA = vol.Schema({
    vol.Required("digest"): vol.All(str, vol.Length(max=64)),
    vol.Required("alias_at_claim"): vol.All(str, vol.Length(max=200)),
    vol.Required("alias"): vol.All(str, vol.Length(max=200)),
})

_ATTEST_SCHEMA = vol.Schema({
    vol.Required("claims"): [_CLAIM_SCHEMA],
    vol.Optional("handle"): vol.All(str, vol.Length(max=200)),
    vol.Optional("github"): vol.All(str, vol.Length(max=200)),
    vol.Optional("note"): vol.All(str, vol.Length(max=2000)),
    vol.Optional("renames"): [_RENAME_SCHEMA],
})


def _attestation_from(msg: dict[str, Any]) -> Any | None:
    raw = msg.get("attest")
    if not raw:
        return None
    from .wig_claims import RenameProposal
    from .wig_save import Attestation

    return Attestation(
        # Later claims about the same row win. A dialog cannot produce
        # two verdicts for one digest, so this only bites a hand-rolled
        # caller, and last-one-wins is the least surprising of the ways
        # to resolve it.
        claims={c["digest"]: c["verdict"] for c in raw["claims"]},
        handle=(raw.get("handle") or "").strip() or None,
        github=(raw.get("github") or "").strip() or None,
        note=(raw.get("note") or "").strip() or None,
        renames=[
            RenameProposal(
                digest=r["digest"],
                alias_at_claim=r["alias_at_claim"],
                alias=r["alias"].strip(),
            )
            for r in raw.get("renames") or []
            if r["alias"].strip()
        ],
    )


def _claiming(attestation: Any | None) -> bool:
    """Does this block actually claim anything about any row?

    AN EMPTY CHECKLIST IS NOT AN ATTESTATION (fitting: two names,
    ruled 2026-09-16). The dialog lets a save through with nothing
    ticked now -- that writes the wig and no bundle -- and it sends no
    attest block at all in that case. A block can still arrive with no
    claims in it from a caller that has renames to propose and nothing
    proved, and from anything driving the endpoint directly.

    Either way nothing signs: a bundle with no rows is a signature
    over an empty promise, it would count as a fitter in the ledger,
    and it would say a person vouched for a wig they said nothing
    about. The rename side of such a block is a content edit rather
    than a claim, so it rides on; only the claims are read as absent.
    """
    return attestation is not None and not attestation.is_empty()


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/save",
    vol.Required("device_id"): vol.All(str, vol.Length(max=100)),
    #: Second Fitting v3 punch list item 2: the one explicit route
    #: signal from the caller. The verb (CREATE / UPDATE /
    #: SUCCESSION) is still derived server-side from device-vs-source
    #: digest comparison for every route except this one -- "create"
    #: means the caller chose SAVE AS NEW at the decision window
    #: fork, which mints unconditionally regardless of what the
    #: fresh derivation says, and never auto-replaces the source wig
    #: even when "replace" rides along in the same payload. Any
    #: other value, or absent, is ignored; the derivation still
    #: governs.
    vol.Optional("mode"): vol.In(["create", "update"]),
    vol.Optional("name"): vol.All(str, vol.Length(max=200)),
    vol.Optional("brand"): vol.All(str, vol.Length(max=200)),
    vol.Optional("model"): vol.All(str, vol.Length(max=200)),
    vol.Optional("notes"): vol.All(str, vol.Length(max=2000)),
    vol.Optional("kind"): vol.All(str, vol.Length(max=100)),
    vol.Optional("fcc_id"): vol.All(str, vol.Length(max=200)),
    vol.Optional("upc"): vol.All(str, vol.Length(max=200)),
    vol.Optional("asin"): vol.All(str, vol.Length(max=200)),
    vol.Optional("oem"): vol.All(str, vol.Length(max=200)),
    vol.Optional("attest"): _ATTEST_SCHEMA,
    #: MATRIX UPDATE: send the repaired lattice upstream. Explicit,
    #: because a content proposal is a different act from attesting.
    vol.Optional("propose_lattice"): bool,
    #: Second Fitting v3: the decision window's UPDATE CLOSET WIG route
    #: sets this when its own fetched plan says the device has diverged
    #: -- the caller declaring "I mean to override", not a literal
    #: instruction taken on faith. The server re-derives the plan fresh
    #: (below) and only acts on this when that fresh check still agrees;
    #: see ws_wigs_save's docstring.
    vol.Optional("replace"): bool,
})
@websocket_api.async_response
async def ws_wigs_save(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save a device to the closet: a new wig, its own successor, or
    claims onto its source.

    THE VERB IS DERIVED (Second Fitting amendment v2, owner-ruled on
    the bench 2026-08-04), not taken from the caller. UPDATE only when
    the device's commands still match its source wig's rows by digest;
    any addition or removal is SUCCESSION, which mints a successor
    instead of attesting a row set the device has outgrown; no source
    is CREATE. Deriving it fresh here -- the same computation the
    save_plan preview just showed the dialog -- means a stale client
    cannot steer a save down a verb the device no longer supports, and
    a race where the device changed while the dialog sat open resolves
    exactly as a fresh preview would.

    Second Fitting v3 adds ``replace`` (below): the decision window's
    UPDATE CLOSET WIG route sets it when the plan it already fetched
    says the device has diverged, meaning the click means "mint the
    successor and immediately override" rather than the old two-step
    of minting, then confirming a supersede separately. The verb is
    still derived fresh right here, never taken from ``replace``
    itself -- a stale ``replace: true`` against a device that turns out
    to match its source (changed while the dialog sat open) refuses
    rather than silently doing an unintended plain update.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    device = data["store"].get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "HAIR device not found")
        return

    # One list (ruled 2026-09-16), checked at the door so the answer can
    # name the value. Both save verbs write kind further down -- the
    # UPDATE branch through _apply_metadata, the mint through _do_create
    # -- and refusing here means neither of them has to invent a way to
    # report it from inside an executor job. An empty string still
    # clears the field; an absent one leaves it alone.
    if msg.get("kind", "").strip():
        from .wig_format import normalize_kind

        if normalize_kind(msg["kind"]) is None:
            connection.send_error(
                msg["id"], INVALID_KIND, _invalid_kind_message(msg["kind"]),
            )
            return

    from .fitting_signing import async_get_private_key

    attestation = _attestation_from(msg)
    # The key is fetched for a block that claims something, never for
    # one that does not: nothing signs an empty checklist (see
    # ``_claiming``), so there is nothing here to fetch a key for.
    key = await async_get_private_key(hass) if _claiming(attestation) else None

    manager: DeviceManager = data["device_manager"]
    matrix = (
        await manager.async_get_matrix(device.id)
        if device.climate_matrix else None
    )

    # THE PERFECT FIT GATE (issue 26, owner ruled 2026-08-30). A
    # fitting is a claim that somebody proved these codes on their own
    # hardware, and a device with open tangle rows has codes nobody has
    # proved anything about yet. Detangle first, then fit.
    #
    # The gate is on the SIGNING, not on saving: a plain Save to Closet
    # carries no attestation and is refused by nothing here. It is on
    # MATRIX devices, per the ruling -- a flat device's findings are
    # answered row by row through the same checklist, which is the
    # arrangement the fit flow was built for.
    #
    # The frontend hides the Perfect Fit action entirely when rows are
    # open, so nobody should reach this. It stands behind that for
    # anything calling the endpoint directly, which is exactly why a
    # ruled UI shape does not make a server-side check redundant.
    #
    # UNUSUAL ROWS DO NOT COUNT (owner ruled 2026-09-27, GH #177). A
    # code that only looks unusual is not a claim that it is wrong, so
    # it stays open and marked but does not hold the signing up.
    if _claiming(attestation) and matrix is not None:
        from .tangles import FIT_HAS_TANGLES, blocking_rows, list_tangles

        open_rows = await hass.async_add_executor_job(
            lambda: blocking_rows(list_tangles(device, matrix))
        )
        if open_rows:
            connection.send_error(
                msg["id"], FIT_HAS_TANGLES,
                f"{len(open_rows)} codes on this device still need "
                "attention. Fix them before fitting.",
            )
            return

    # A matrix bundle binds the lattice as a set, because a sampled
    # checklist vouches for the set rather than for the rows it walked.
    # STAMPED HERE, from the matrix this server just read -- never
    # carried back from the dialog. A claim about a lattice must bind
    # the lattice that exists, not one the caller says it saw.
    if _claiming(attestation) and matrix is not None:
        from .wig_format import cells_content_hash

        attestation.cells_hash = cells_content_hash(matrix)

    # Off the loop, same as the save_plan preview: resolving the source
    # scans the closet and the plan decodes the checklist.
    plan = await hass.async_add_executor_job(_build_plan, hass, device, matrix)

    from .wig_save import VARIANT_UPDATE

    replace = bool(msg.get("replace", False))

    # Second Fitting v3 punch list item 2: "create" is the caller
    # saying SAVE AS NEW was the route chosen at the decision window
    # fork. That route always mints, never replaces -- so it skips
    # the UPDATE branch below entirely, and any "replace" riding
    # along in the same payload is dropped rather than honored, since
    # Save As New leaves the existing wig untouched by ruling.
    force_create = msg.get("mode") == "create"
    if force_create:
        replace = False

    if plan.variant == VARIANT_UPDATE and not force_create:
        if replace:
            # The caller's plan said SUCCESSION when the dialog opened;
            # this server's fresh derivation says the device now
            # matches its source. Something changed underneath the
            # dialog -- refuse rather than guess which the caller meant.
            connection.send_error(
                msg["id"], "not_diverged",
                "This device now matches its source wig; there is "
                "nothing to replace. Close and reopen to see the "
                "current state.",
            )
            return
        outcome = await _do_update(hass, msg, device, attestation, key)
        refusals = _UPDATE_REFUSALS
    else:
        # CREATE and SUCCESSION are the same act at this layer: mint a
        # wig from the device's current commands and attest against
        # its own rows. What makes SUCCESSION a succession -- the
        # ancestry stamp, the supersession detection -- is entirely a
        # function of device.source_wig_id, which _do_create already
        # reads (Commits 2 and 5). Nothing here needs to say which one
        # this is. ``replace`` rides along and only fires when the
        # mint actually names a local ancestor to supersede -- a
        # from-scratch device has none, so it is inert there.
        # Also reached whenever force_create routed this here
        # instead of the UPDATE branch above -- replace is already
        # forced False in that case, so this call never
        # auto-supersedes on the Save As New route (item 2:
        # existing wig untouched).
        outcome = await _do_create(
            hass, msg, device, attestation, key, replace=replace,
        )
        refusals = _CREATE_REFUSALS

    if isinstance(outcome, str):
        connection.send_error(
            msg["id"], outcome,
            refusals.get(
                outcome, "Nothing to write: no fitting, and nothing changed"
            ),
        )
        return
    connection.send_result(msg["id"], outcome)


async def _do_update(
    hass: HomeAssistant,
    msg: dict[str, Any],
    device: IRDevice,
    attestation: Any | None,
    key: str | None,
) -> dict[str, Any] | str:
    """Write the device's changes back onto its source wig.

    RETURNS rather than sends (C10). It used to answer the connection
    directly, which made it reachable only from a websocket handler --
    and the wig write-through has to reach the same machinery from the
    repair path, where there is no dialog and no message id. So the
    wire moved out to ``ws_wigs_save`` and what is left is the act
    itself: a result dict, or one of ``_UPDATE_REFUSALS``' keys.
    """
    manager: DeviceManager = _get_first_entry_data(hass)["device_manager"]
    device_matrix = (
        await manager.async_get_matrix(device.id)
        if device.climate_matrix else None
    )

    def _write() -> dict[str, Any] | str:
        from .wig_save import lattice_diff, reject_flat_exclusions, update_text
        from .wig_store import (
            find_wig_by_id,
            forget_wig,
            load_wig,
            read_wig_text,
            wigs_dir,
        )

        filename = find_wig_by_id(
            hass.config.config_dir, device.source_wig_id or ""
        )
        if filename is None:
            return "source_missing"
        text = read_wig_text(hass.config.config_dir, filename)
        wig = load_wig(hass.config.config_dir, filename)
        if text is None or wig is None:
            return "source_missing"

        if reject_flat_exclusions(attestation, wig):
            return "exclusion_on_flat_row"

        # An attest block with no claims in it is not an attestation
        # (see ``_claiming``): nothing binds the lattice, nothing gets
        # signed, and nothing is appended. Its rename proposals still
        # travel, because proposing a name is a content edit.
        claiming = _claiming(attestation)
        renames = list(attestation.renames) if attestation else []

        # Metadata edits are a legitimate content PR (plan Section 4:
        # they ride the PR as reviewed changes), so an update carries
        # them even with no fitting attached. What hard rule 3 protects
        # is the SIGNALS block; a brand correction touches none of it.
        changes = lattice_diff(device_matrix, wig.climate)
        propose = bool(msg.get("propose_lattice")) and bool(changes)

        # THE GATE. A checklist bundle binds cells_hash, which is a
        # SET, so a lattice that has moved away from the wig's cannot
        # be attested as-is: signing would bind bytes the fitter never
        # tested. Proposing the repair resolves it, because then the
        # lattice being bound is the one going into the file.
        if claiming and changes and not propose:
            return "lattice_diverged"

        edits = _metadata_edits(wig, msg)
        if not claiming and not propose and not edits and not renames:
            # NOW the refusal is honest: nothing was attested and
            # nothing was changed, so writing would produce a shop PR
            # that says nothing.
            return "nothing_to_update"

        written = update_text(
            text, wig, attestation, key if claiming else None,
            mutate=(lambda w: _apply_metadata(w, edits)) if edits else None,
            device_matrix=device_matrix,
            cell_changes=changes if propose else None,
        )
        if written is None:
            return "source_missing"
        new_text, result = written
        (wigs_dir(hass.config.config_dir) / filename).write_text(
            new_text, encoding="utf-8"
        )
        forget_wig(hass.config.config_dir, filename)
        result.filename = filename
        result.notes = [*result.notes, *(
            [f"metadata: {', '.join(sorted(edits))}"] if edits else []
        )]
        return result.as_dict()

    return await hass.async_add_executor_job(_write)


_UPDATE_REFUSALS = {
    "source_missing":
        "The wig this device came from is not in the closet",
    "lattice_diverged":
        "This device's states no longer match the wig's. Propose the "
        "changes, save as a new wig, or save without attesting.",
    "nothing_to_update":
        "Nothing to write: no fitting, and nothing changed",
    "exclusion_on_flat_row":
        "An exclusion reason can only be given on a matrix checklist "
        "cell.",
}


#: Metadata the save dialog may edit on an UPDATE. Identifiers ride
#: separately through _apply_identifier_edits, which owns the
#: comma-to-list parsing every other surface already uses.
_META_FIELDS = ("name", "brand", "model", "notes", "kind")
_IDENT_FIELDS = _WS_IDENTIFIER_KEYS


def _metadata_edits(wig: Any, msg: dict[str, Any]) -> dict[str, str]:
    """Which submitted metadata fields DIFFER from what the wig says.

    Compared rather than assumed, because the dialog prefills from the
    wig and sends every field back. Treating "present" as "changed"
    would make an untouched dialog claim a metadata change, and the one
    thing an attestation PR must not look like is a content change.
    """
    edits: dict[str, str] = {}
    for key in _META_FIELDS:
        if key not in msg:
            continue
        value = msg[key].strip()
        current = getattr(wig, key, None) or ""
        if key == "name" and not value:
            # A wig with no name is not a thing the format allows, so a
            # cleared box means "leave it", not "erase it".
            continue
        if value != current:
            edits[key] = value
    identifiers = wig.identifiers or {}
    for key in _IDENT_FIELDS:
        if key not in msg:
            continue
        value = msg[key].strip()
        current = identifiers.get(key)
        current = ", ".join(current) if isinstance(current, list) else (
            current or ""
        )
        if value != current:
            edits[key] = value
    return edits


def _apply_metadata(wig: Any, edits: dict[str, str]) -> None:
    for key in _META_FIELDS:
        if key not in edits:
            continue
        if key == "kind":
            # ws_wigs_save refused an off-list word before this ran, so
            # the only way to reach it with one is a caller that never
            # went through the wire. Keep the file's own word in that
            # case rather than storing something the list does not
            # know: this helper has no connection to refuse on.
            from .wig_format import normalize_kind

            if not edits[key]:
                wig.kind = None
            else:
                wig.kind = normalize_kind(edits[key]) or wig.kind
        else:
            setattr(wig, key, edits[key] or None)
    if any(key in edits for key in _IDENT_FIELDS):
        _apply_identifier_edits(wig, edits)


async def _do_create(
    hass: HomeAssistant,
    msg: dict[str, Any],
    device: IRDevice,
    attestation: Any | None,
    key: str | None,
    replace: bool = False,
    mark_repair: bool = False,
) -> dict[str, Any] | str:
    """Mint the wig (CREATE or SUCCESSION); optionally auto-replace.

    RETURNS rather than sends (C10), for the reason given on
    ``_do_update``: the repair write-through needs this machinery and
    has no connection to answer. A refusal comes back as one of
    ``_CREATE_REFUSALS``' keys.

    ``mark_repair`` stamps the minted file as one the repair flow made.
    That stamp is what later write-throughs read to decide they may
    supersede: this machinery deletes only files it wrote itself, so a
    contributor's original is never the thing that disappears.

    ``replace`` (Second Fitting v3) asks that, when this mint names a
    local ancestor to supersede, the supersede runs immediately after
    the write -- the same act ``ws_wigs_supersede`` performs, folded
    into this one round trip instead of a second confirm. It is inert
    whenever the mint does not turn out to be a supersession: a
    from-scratch device stamps no ancestry, so ``detect_supersession``
    finds nothing to replace, and ``replace`` simply does nothing.
    """
    from .wig_export import build_wig_from_device

    data = _get_first_entry_data(hass)
    manager: DeviceManager = data["device_manager"]
    store = data.get("store")
    devices = list(store.get_all_devices()) if store is not None else []
    matrix = (
        await manager.async_get_matrix(device.id)
        if device.climate_matrix else None
    )
    build = build_wig_from_device(
        device, matrix, signal_store=data.get("signal_store")
    )
    if build.wig is None:
        return "no_signals"
    from .wig_save import reject_flat_exclusions

    if reject_flat_exclusions(attestation, build.wig):
        return "exclusion_on_flat_row"
    # An attest block with no claims in it is not an attestation (see
    # ``_claiming``). A mint has no rename side to preserve -- renames
    # rewrite an existing file's aliases and this wig is being born --
    # so the whole block drops, and the wig is written unsigned.
    if not _claiming(attestation):
        attestation, key = None, None
    if mark_repair:
        from .tangles import REPAIR_SUCCESSOR

        build.wig.extra[REPAIR_SUCCESSOR] = True
    if msg.get("name", "").strip():
        build.wig.name = msg["name"].strip()
    for field_name in ("brand", "model", "notes"):
        if msg.get(field_name, "").strip():
            setattr(build.wig, field_name, msg[field_name].strip())
    if msg.get("kind", "").strip():
        # Refused at ws_wigs_save's door for anything arriving on the
        # wire; an off-list word can only get here from a direct
        # caller, and the export's own seeded kind is the better answer
        # than a word the list does not know.
        from .wig_format import normalize_kind

        build.wig.kind = normalize_kind(msg["kind"]) or build.wig.kind
    _apply_identifier_edits(build.wig, msg)

    def _write() -> dict[str, Any] | None:
        from .wig_format import compose_supersedes
        from .wig_save import create_text
        from .wig_store import write_wig_text

        # SUPERSESSION STAMP (v0.9.7 Second Fitting). A sourced device
        # saved as new is a successor: its ancestry is the source id,
        # then the source file's own ancestry when that file still
        # resolves locally (the chain extends), or the source id alone
        # when it does not (source_missing -- the one link still known to
        # be true). A from-scratch device (no source) stamps nothing. The
        # head is the DEVICE's source id, never the resolved file's
        # current id: the two differ once the closet copy is itself
        # replaced, and the device's pointer is the honest parent.
        if device.source_wig_id:
            source_wig, _ = _resolve_source(hass, device)
            build.wig.supersedes = compose_supersedes(
                device.source_wig_id,
                source_wig.supersedes if source_wig is not None else None,
            )
            # BRAND, MODEL, NOTES AND THE IDENTITY ANCHORS COME ALONG
            # (owner bench 2026-09-22). The device holds none of them,
            # so a mint built from the device arrived blank in all four
            # and a repaired or thinned successor lost the wig's own
            # brand and model. Only empty fields are filled, so the
            # dialog's own values, applied above, still win.
            if source_wig is not None:
                from .wig_export import carry_descriptive

                carry_descriptive(build.wig, source_wig)

        text, result = create_text(build, attestation, key)
        filename = write_wig_text(
            hass.config.config_dir, text, build.wig.name
        )
        if filename is None:
            return None
        result.filename = filename
        out = result.as_dict()
        # SUPERSESSION second doorway (v0.9.7 Second Fitting). A
        # self-superseded wig is born in the closet without ever touching
        # the drop bar -- the person who adds an eighth button to their
        # own perfect-fitted wig and saves as new. When the wig just
        # written names an ancestor still local, the response carries the
        # SAME block the upload path returns, so the same dialog fires.
        from .wig_save import detect_supersession

        supersession = detect_supersession(
            hass.config.config_dir, build.wig, devices
        )
        if supersession is not None:
            out["supersession"] = supersession
            if replace:
                # Second Fitting v3: UPDATE CLOSET WIG on diverged
                # content auto-replaces -- the user already chose this
                # by picking that route, so there is no second confirm
                # to wait for. Same pair re-verify ws_wigs_supersede
                # does: the old file's id must still be in the new
                # file's ancestry, belt-and-suspenders against a race
                # inside this same write.
                from .wig_store import delete_wig, load_wig

                old_filename = supersession["old_filename"]
                old_wig = load_wig(hass.config.config_dir, old_filename)
                old_id = old_wig.wig_id if old_wig is not None else None
                if old_id and old_id in build.wig.supersedes:
                    deleted = delete_wig(hass.config.config_dir, old_filename)
                    out["replaced"] = {
                        "old_filename": old_filename,
                        "old_name": supersession["old_name"],
                        "deleted": deleted,
                        # Relinking touches HA's device registry, which
                        # needs the event loop -- collected here, acted
                        # on by the caller once this executor job
                        # returns.
                        "device_ids": [
                            d.id for d in devices if d.source_wig_id == old_id
                        ],
                    }
        return out

    result = await hass.async_add_executor_job(_write)
    if result is None:
        return "write_failed"

    # The device now has a wig in the closet, so it remembers it: the
    # next SAVE TO CLOSET offers UPDATE instead of minting a second copy
    # of something that already exists. Saving as new later is still
    # available, behind the confirm, which is where that decision
    # belongs.
    if result.get("wig_id"):
        device.source_wig_id = result["wig_id"]
        await manager.async_update_device(device)

    replaced = result.get("replaced")
    if replaced:
        receipts: list[dict[str, Any]] = []
        for device_id in replaced.pop("device_ids", []):
            relinked_device = store.get_device(device_id) if store else None
            if relinked_device is None:
                continue
            relinked_device.source_wig_id = result["wig_id"]
            await manager.async_update_device(relinked_device)
            receipts.append({
                "id": relinked_device.id, "name": relinked_device.name,
            })
        replaced["devices"] = receipts

    return result


_CREATE_REFUSALS = {
    "no_signals": "No exportable signals on that device",
    "exclusion_on_flat_row":
        "An exclusion reason can only be given on a matrix checklist "
        "cell.",
    "write_failed": "Could not write the wig file",
}


# ---------------------------------------------------------------------------
# Fitting (Perfect Fit): the closet's proving ground
# ---------------------------------------------------------------------------
# Session state lives in the wig file itself (fitting-flow.md 13.3);
# these four commands are thin delegates to FittingManager. The user's
# HA username keys the draft, so two admins fitting the same wig hold
# independent drafts.



def _fitting_username(connection: websocket_api.ActiveConnection) -> str:
    user = getattr(connection, "user", None)
    name = getattr(user, "name", None)
    # Stripped: HA display names can carry stray whitespace ("David "
    # on the live test box), and the finish path strips handles -- an
    # unstripped username here would fork resume-matching.
    return (name or "").strip() or "user"



async def _arm_listen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    capture_event: str,
    timeout_event: str,
    decorate: Any = None,
    keep_listening: bool = False,
) -> None:
    """Arm the Sniffer for captures into a Replace box.

    A subscription, not a one-shot: the window has to be cancellable
    from the dialog (Cancel, or simply closing it), and the house
    already listens this way for capture sessions.

    ONE CAPTURE OR MANY is the caller's call, and the two answers are
    both right for their own surface. A Replace box holds one code, so
    the command editor and the fitting row take the default: forward
    the first capture and stop. The fix flow's LISTEN needs the
    opposite, because its mismatch ladder counts misses on ONE arm --
    with a single-shot window the third rung is unreachable through
    real presses, however many times somebody presses. Those callers
    pass ``keep_listening`` and the window stays open: every capture
    forwards, and teardown waits for the client to unsubscribe or for
    the timeout.

    The timeout is a silence window, not a total budget, so it is
    restarted after each forwarded capture. A ladder that dropped its
    listener mid-climb because the person took a moment between presses
    would fail in exactly the way this argument exists to prevent.

    It rides ``signal_monitor``'s existing subscriber feed rather than
    opening a second capture path. That feed also carries MIRROR rows,
    which matters more than it sounds: every send HAIR makes echoes
    back through it, so without the Mirror filter below, pressing SEND
    on the row being replaced would land HAIR's own transmission in the
    box and present it as the remote's.

    The event NAMES are the only thing that differs between callers,
    because listening is genuinely context-free: it hears whatever the
    room emits and hands back one Pronto. What the caller does with it
    -- fill a fitting row, fill a command-edit box -- is the caller's
    business, and pretending the subscription knew would be inventing a
    scope it does not have.

    ONE RECEIVER, OR ALL OF THEM (windowed receivers, round 3). With a
    ``receiver_entity_id`` the listen forwards only presses that
    receiver heard. When that receiver is a capture device, which hears
    only while a capture window is open, the listen opens the window
    before it answers and closes it in the same ``_finish`` that already
    runs on a capture, a timeout, the panel's unsubscribe and a dropped
    connection, so closing the tab closes the window. A window the user
    opened is left open. A ``single``-mode window is the whole listen:
    when it closes with nothing forwarded, the listen ends with the
    caller's timeout event. The fix flow's ladder (``keep_listening``)
    re-opens it after a code instead (owner ruling 2026-10-19), and an
    empty close still ends it. A window that will not open ends the
    listen with ``receiver_arm_failed``: as the error before the answer,
    or as an event once the listen is running. Without a receiver,
    nothing here changes and the listen hears everything.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor = data["signal_monitor"]
    signal_store = data["signal_store"]
    msg_id = msg["id"]
    receiver = msg.get("receiver_entity_id") or None
    state: dict[str, Any] = {"done": False, "timer": None, "arm": None}

    def _finish() -> None:
        state["done"] = True
        monitor.unsubscribe(_on_signal)
        closed = getattr(monitor, "listen_closed", None)
        if closed is not None:
            closed(state.pop("listen", None))
        timer = state.pop("timer", None)
        if timer is not None:
            timer.cancel()
        arm = state.pop("arm", None)
        if arm is not None:
            hass.async_create_task(arm.async_stop())
        connection.subscriptions.pop(msg_id, None)

    @callback
    def _on_arm_failed(err: ReceiverArmError) -> None:
        if state["done"]:
            return
        state["arm"] = None  # it detached itself; nothing to close
        _finish()
        connection.send_event(msg_id, {
            "type": ReceiverArmError.code,
            "name": err.name,
            "message": str(err),
        })

    @callback
    def _on_window_closed() -> None:
        # A single-mode window closed and the listen ends with it.
        if state["done"]:
            return
        _finish()
        connection.send_event(msg_id, {"type": timeout_event})

    @callback
    def _on_signal(summary: dict[str, Any]) -> None:
        if state["done"]:
            return
        # HAIR's own transmissions, and the foreign ones it audits: the
        # Mirror logs what was SENT, never what a remote pressed.
        if summary.get("device_fingerprint") == MIRROR_DEVICE_FP:
            return
        if receiver is not None and summary.get("receiver_entity_id") != receiver:
            return
        device = signal_store.get_device(summary.get("device_id") or "")
        signal = (
            device.get_signal_by_id(summary.get("signal_id") or "")
            if device is not None else None
        )
        pronto = getattr(signal, "code", None)
        if (
            signal is None
            or getattr(signal, "protocol", None) != "PRONTO"
            or not pronto
        ):
            # Raw timings that would not encode to Pronto: nothing to
            # put in the box, so keep listening rather than closing the
            # window with nothing in it.
            return
        heard = getattr(signal, "heard_by", None) or []
        arm = state.get("arm")
        if arm is not None:
            arm.note_code()
        if keep_listening:
            # Stay armed, and give the next press a fresh silence
            # window. Teardown is the client's job now, or the
            # timeout's.
            timer = state.get("timer")
            if timer is not None:
                timer.cancel()
            state["timer"] = hass.loop.call_later(
                FITTING_LISTEN_TIMEOUT_S, _on_timeout
            )
        else:
            _finish()
        # Repeats of one press should be identical, and the moment to say
        # otherwise is now, while the remote is still in somebody's hand
        # and pressing the button again costs nothing (fitting integrity
        # R1, design plan 1a). WARN AND ALLOW: the capture lands either
        # way, exactly like the rough-capture line beside it.
        from .wig_comb import frame_disagreement

        vote = frame_disagreement(pronto)
        payload = {
            "type": capture_event,
            "pronto": pronto,
            "decoded": bool(getattr(signal, "decoded_fingerprint", None)),
            "protocol": getattr(signal, "decoded_protocol", None),
            "receiver": heard[-1] if heard else None,
        }
        if vote is not None:
            payload["repeats_disagree"] = vote.as_dict()
        if decorate is not None:
            # The fix flow adds what the capture READS AS against the
            # target it was aimed at, so the surface can answer in the
            # device's own words without a second round trip. Everything
            # above stays identical -- one listen path, one capture
            # notice, one set of semantics.
            decorate(payload)
        connection.send_event(msg_id, payload)

    @callback
    def _on_timeout() -> None:
        if state["done"]:
            return
        _finish()
        connection.send_event(msg_id, {"type": timeout_event})

    if receiver is not None:
        try:
            arm = arm_for(
                hass, receiver,
                on_failure=_on_arm_failed,
                on_window_closed=_on_window_closed,
                reopen_after_code=keep_listening,
            )
            if arm is not None:
                await arm.async_start()
        except CaptureDeviceError as err:
            connection.send_error(msg_id, err.code, str(err))
            return
        except ReceiverArmError as err:
            connection.send_error(msg_id, err.code, str(err))
            return
        state["arm"] = arm

    monitor.subscribe(_on_signal)
    # While it is open, what this receiver hears counts as recognized
    # (the receiver callback's answer, Home Assistant 2027.1).
    opened = getattr(monitor, "listen_opened", None)
    state["listen"] = opened(receiver) if opened is not None else None
    state["timer"] = hass.loop.call_later(
        FITTING_LISTEN_TIMEOUT_S, _on_timeout
    )
    connection.subscriptions[msg_id] = _finish
    connection.send_result(msg_id, {"listening": True})



@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/command/listen",
    vol.Optional("receiver_entity_id"): str,
})
@websocket_api.async_response
async def ws_command_listen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Arm the Sniffer for one capture into the command editor.

    Replace moved to where it always belonged: editing a command on
    device detail. Grab a code live from the air or paste one, in place.
    A heard code populates the Pronto box directly -- there is no accept
    step, because the box IS the accept: the validation line and the
    protocol pill re-evaluate against it, listening again re-captures,
    and nothing commits until Save.

    An optional ``receiver_entity_id`` listens on that receiver alone,
    opening its capture window if it is a capture device.
    """
    await _arm_listen(
        hass, connection, msg, "command_capture", "command_listen_timeout"
    )


def _row_protocol(pronto: str) -> str | None:
    """Decode one fitting row's protocol name, or None.

    Wigs carry no decoded fields by design, so the name has to be
    derived on read. Bounded work: a signal wig runs tens of rows and a
    matrix wig runs the 12-to-20-row dimension checklist, never the full
    lattice. Runs inside the executor read.
    """
    from .ir_command import ProntoCommand
    from .protocol_decode import try_decode_identity

    try:
        timings = ProntoCommand(pronto).get_raw_timings()
    except Exception:
        return None
    identity = try_decode_identity(timings)
    return identity.protocol if identity else None



# ---------------------------------------------------------------------------
# Adopt Device (v0.8.1): a wig becomes a HAIR device in one step
# ---------------------------------------------------------------------------


def _wig_linked_devices(
    wig: Any,
    assignment_index: list[tuple[SignalIdentity, dict[str, str]]],
    hair_devices: list[IRDevice] | None = None,
) -> list[dict[str, str]]:
    """The HAIR devices this wig's codes already live in.

    The wig-side sibling of ``_linked_hair_devices``. Two ways in, and
    a matrix wig needs the second one:

    IDENTITY. Every flat signal in the wig, matched pairwise against
    every HAIR command. Many-to-many falls out of this for free -- adopt
    one wig twice, living room and bedroom, and both devices chip up.

    THE STORED POINTER. ``IRDevice.source_wig_id`` is the wig's UUID,
    written at adopt and never by hand. This used to say there was no
    such pointer, which stopped being true in v0.9.5.

    Adding it is not a nicety. A MATRIX WIG HAS NO FLAT SIGNALS -- its
    codes are lattice cells, and cells are not commands, so neither side
    of the identity match has anything to compare (Samsung AR: 0
    signals, 750 cells). Every matrix wig therefore read as adopted by
    nobody, forever: the closet's linked chip stayed dark, the adopt
    popover never appeared, and the comb report went on offering ADOPT
    to a wig already sitting on a device (bench 2026-08-03).

    Matching the lattice by identity instead would mean deriving an
    identity for several hundred cells on both sides of a pairwise scan,
    on a call that runs every time the closet lists. The pointer is
    exact, already written, and costs one comparison per device.

    THE POINTER WINS (Second Fitting v3 punch list item 7). A device
    that already carries a ``source_wig_id`` chips ONLY the wig it
    points to. Identity matching is a fallback for devices with no
    pointer at all -- it must never ALSO chip a pointed device onto
    some other wig just because a signal happens to still content-match
    there (e.g. a Save as New repoint where the untouched flat rows
    still identity-match the retired ancestor). Without this, a moved
    device double-chipped both its old and new wig forever.
    """
    linked: dict[str, str] = {}
    wig_id = getattr(wig, "wig_id", None)
    pointed_device_ids: set[str] = set()
    for device in hair_devices or []:
        if device.source_wig_id:
            pointed_device_ids.add(device.id)
        if wig_id and device.source_wig_id == wig_id:
            linked[device.id] = device.name

    from .wig_identity import wig_signal_identities

    for ident in wig_signal_identities(wig):
        if ident is None:
            continue
        identity = SignalIdentity(
            ident.decoded_fingerprint, ident.byte_hash, ident.fingerprint
        )
        for entry_identity, payload in assignment_index:
            if payload["device_id"] in pointed_device_ids:
                continue
            if identity.same_as(entry_identity):
                linked[payload["device_id"]] = payload["device_name"]
    return [
        {"device_id": did, "device_name": name}
        for did, name in linked.items()
    ]


def _wig_linked_remotes(
    wig: Any,
    trigger_index: list[tuple[SignalIdentity, dict[str, str]]],
    trigger_remotes: list[TriggerRemote] | None = None,
) -> list[dict[str, str]]:
    """The named Remotes this wig's codes already live in.

    The wig-side sibling of ``_linked_hair_remotes``, mirroring
    ``_wig_linked_devices``'s pointer-wins design exactly (signpost 3,
    Track 2 item 4). ``TriggerRemote.source_wig_id`` is the remote-side
    twin of ``IRDevice.source_wig_id``: a remote carrying the pointer
    chips ONLY the wig it points to, and identity matching is the
    fallback for remotes with no pointer at all (codebook-made remotes,
    or ones made before this field existed) -- same reasoning as the
    device side's matrix-wig fix (a matrix wig's cells are not flat
    signals, so a remote made from one may have nothing to identity-
    match with).
    """
    linked: dict[str, str] = {}
    wig_id = getattr(wig, "wig_id", None)
    pointed_remote_ids: set[str] = set()
    for remote in trigger_remotes or []:
        if remote.source_wig_id:
            pointed_remote_ids.add(remote.id)
        if wig_id and remote.source_wig_id == wig_id:
            linked[remote.id] = remote.name

    from .wig_identity import wig_signal_identities

    for ident in wig_signal_identities(wig):
        if ident is None:
            continue
        identity = SignalIdentity(
            ident.decoded_fingerprint, ident.byte_hash, ident.fingerprint
        )
        for entry_identity, payload in trigger_index:
            if payload["remote_id"] in pointed_remote_ids:
                continue
            if identity.same_as(entry_identity):
                linked[payload["remote_id"]] = payload["remote_name"]
    return [
        {"remote_id": rid, "remote_name": name}
        for rid, name in linked.items()
    ]


def _command_from_wig_signal(
    sig: Any, ident: Any, suspects: set[str], findings: dict[str, Any],
    index: int,
) -> Any:
    """Mint one device command from a wig signal + its decoded identity.

    THE adopt machinery for turning a wig row into a command, shared by
    Adopt Device and the supersession top-up so the two can never drift:
    same naming, same decoded fields, same send/ditto/bypass carriage,
    same comb flags. The wig STATES what each row needs, so the catalog
    defaults never overrule it.
    """
    from .mint import mint_command
    from .models import CommandCategory

    name = sig.alias.strip() or f"Signal {index}"
    if getattr(sig, "rf", None) is not None:
        return _wig_radio_command(sig, name, suspects, findings)
    # WHERE THE BYTES CAME FROM (2026-08-18). The default mint stamps
    # CAPTURED, which is true of a sniffed row and of nothing here: this
    # command came out of a wig file and never crossed the air. The
    # receiver-tolerant identity tier reads this field, and IMPORTED is
    # the value the enum already has for it (the panel renders no chip
    # for it; the STATE chip is gated on "matrix" alone).
    #
    # The wig states what a row needs, per signal, so that is what the
    # device gets -- explicit 0 ditto included, or the catalog default
    # would resurrect a repeat the wig says nothing about. The comb
    # fields are keyed by the wig's alias, which is what the comb
    # recorded and what this command was just named after; a later
    # rename does not clear them.
    return mint_command(
        name=name,
        category=CommandCategory.CUSTOM,
        source=CommandSource.IMPORTED,
        protocol="PRONTO",
        code=ident.pronto,
        raw_timings=list(ident.raw_timings),
        frequency=ident.frequency,
        send_count=max(1, sig.send_count or 1),
        # A wig that carries a spacing adopts with it; a wig without
        # one adopts as an OLD row and stays on today's send path
        # until the user opens it and saves (design R4). Adopt never
        # invents a value, which is why the estimate is switched off
        # here and nowhere else.
        send_spacing_ms=sig.send_spacing_ms,
        estimate_spacing=False,
        repeat_count=sig.ditto_count,
        tx_force_raw=sig.bypass_protocol,
        identity=ident,
        comb_suspect=sig.alias in suspects,
        comb_finding=findings.get(sig.alias),
    )


def _wig_radio_command(
    sig: Any, name: str, suspects: set[str], findings: dict[str, Any],
) -> Any:
    """A wig's radio row (hair-wig/5) as a device command.

    Written by ``rf_paste.apply_code`` from ``result_of_frame``, the
    paths the editor's paste takes, so an adopted radio row is the row a
    paste of the same code would have made: one frame, the gap last when
    the wig gave it, the frequency with source ``signal`` (the wig says
    the Hz). ``send_count`` and the spacing ride as on an infrared row;
    a radio row has no dittos and no raw pin.
    """
    from .mint import mint_command
    from .models import CommandCategory
    from .rf_paste import apply_code, result_of_frame

    result = result_of_frame(
        sig.rf.frame, sig.rf.frequency_hz, sig.rf.frame_gap_us
    )
    command = mint_command(
        name=name,
        category=CommandCategory.CUSTOM,
        source=CommandSource.IMPORTED,
        protocol=RF_PROTOCOL,
        send_count=max(1, sig.send_count or 1),
        send_spacing_ms=sig.send_spacing_ms,
        estimate_spacing=False,
        repeat_count=0,
        comb_suspect=sig.alias in suspects,
        comb_finding=findings.get(sig.alias),
    )
    apply_code(command, result)
    command.rf_modulation = sig.rf.modulation.upper()
    return command


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/make-device",
    vol.Exclusive("filename", "wig_source"): vol.All(
        str, vol.Length(max=300)
    ),
    vol.Exclusive("codebook_id", "wig_source"): vol.All(
        str, vol.Length(max=300)
    ),
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Required("device_type"): str,
    vol.Required("emitter_entity_ids"): [str],
})
@websocket_api.async_response
async def ws_wig_make_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Adopt Device: create a HAIR device straight from a closet wig.

    Direct copy, NO Clipper residue (owner ruling 2026-07-21): every
    wig signal becomes a command named by its alias, identities stamped
    fresh from the wig's Pronto, auto-mapped so entity features light
    up. Brand and model ride over from the wig. A cancelled dialog
    calls nothing, so there is never an orphan to clean up.

    Source is EITHER a closet ``filename`` or a library ``codebook_id``
    (v0.8.1 library rows): the codebook path renders a transient wig
    through the snapshot primitive and adopts it identically, writing
    nothing to the closet.

    Matrix wigs (hair-wig/2, Cold Cuts) adopt as AC devices only: the
    matrix writes to its own ``hair/matrices/`` file keyed by the new
    device id, ``climate_matrix`` flags the device, and the flat
    signals (the depth-0 extras) still copy as ordinary commands with
    auto-map running over THEM only -- the cells are the climate
    entity's, not the command list's.
    """
    # Emitters are checked before anything is written (RF send, T2):
    # infrared emitters and radio transmitters, mixed, and nothing else.
    emitter_error = emitters_error(hass, list(msg["emitter_entity_ids"]))
    if emitter_error is not None:
        connection.send_error(msg["id"], *emitter_error)
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]

    try:
        device_type = DeviceType(msg["device_type"])
    except ValueError:
        connection.send_error(msg["id"], "invalid_format", "Unknown device_type")
        return

    filename = msg.get("filename")
    codebook_id = msg.get("codebook_id")
    if filename is None and codebook_id is None:
        connection.send_error(
            msg["id"], "invalid_format",
            "Provide filename or codebook_id",
        )
        return

    if filename is not None:
        from .wig_store import load_wig

        wig = await hass.async_add_executor_job(
            load_wig, hass.config.config_dir, filename
        )
    else:
        from .code_library import build_wig_from_codebook

        wig = await hass.async_add_executor_job(
            build_wig_from_codebook, codebook_id
        )
    if wig is None:
        connection.send_error(msg["id"], "not_found", "Wig not found")
        return

    matrix = wig.climate
    if matrix is not None and device_type != DeviceType.AC:
        # The matrix IS a thermostat lattice; adopting it as anything
        # else would strand the cells (only the climate entity reads
        # them). The frontend seeds "ac" from kind, so this only fires
        # on a stale or hand-rolled caller.
        connection.send_error(
            msg["id"], "invalid_format",
            "matrix wigs adopt as AC devices",
        )
        return

    from .wig_comb import suspect_findings
    from .wig_identity import wig_signal_identities

    identities = await hass.async_add_executor_job(
        wig_signal_identities, wig
    )

    # What the comb doubted rides onto the device (v0.9.5). Read from
    # the stored receipt, so adopting never re-combs; a wig nobody has
    # combed simply carries no doubts. Matrix wigs bring their depth-0
    # extras through the same loop, which is how suspect extras end up
    # visible in the commands area rather than lost behind the lattice.
    findings = suspect_findings(wig)
    suspects = set(findings)

    # A closet wig written before v0.9.5 has no identity yet. Backfill
    # it in the file, not just in memory, so the device and the wig
    # agree from here on. Codebook adopts render a transient wig that
    # was never in the closet, so there is nothing to backfill and
    # nothing to inherit.
    adopted_wig_id: str | None = None
    if filename:
        from .wig_store import backfill_wig_id

        adopted_wig_id = await hass.async_add_executor_job(
            backfill_wig_id, hass.config.config_dir, filename
        )

    device = IRDevice(
        name=msg["name"],
        device_type=device_type,
        manufacturer=wig.brand,
        model=wig.model,
        emitter_entity_ids=list(msg["emitter_entity_ids"]),
        climate_matrix=matrix is not None,
        # WHERE IT CAME FROM (v0.9.5). Adopting a closet wig records
        # that wig's identity, and the PRESENCE of it is what later
        # makes SAVE TO CLOSET offer "update <wig>" instead of minting
        # a second copy of something the closet already has.
        #
        # Only the FILE path carries one. A codebook adopt renders a
        # transient wig that was never in the closet and has no
        # identity to inherit, so it stays None and saves as a new wig,
        # which is the truth about it.
        source_wig_id=adopted_wig_id,
    )
    if matrix is not None:
        # The matrix file lands BEFORE the device exists (Cold Cuts):
        # async_create_device spins up the climate entity, whose
        # added-to-hass hook loads the matrix -- writing after would
        # race it. A write failure refuses the whole adopt, so a
        # cancelled or failed dialog still never leaves an orphan.
        # Cell seeding therefore happens HERE, before the write: the
        # cells never reach the signal loop below, and raising them
        # after the device exists would race the same hook.
        from .matrix_store import write_matrix

        try:
            await hass.async_add_executor_job(
                write_matrix, hass.config.config_dir, device.id, matrix
            )
        except OSError as err:
            connection.send_error(
                msg["id"], "write_failed",
                f"Could not write the matrix file: {err}",
            )
            return
    await manager.async_create_device(device)

    copied = 0
    skipped = 0
    rolling_left_out = 0
    for i, (sig, ident) in enumerate(
        zip(wig.signals, identities, strict=True), start=1
    ):
        if ident is None:
            skipped += 1
            continue
        command = _command_from_wig_signal(sig, ident, suspects, findings, i)
        # A rolling code is never a command: the device is made without
        # it, and counted. So is a row of a remote whose every press is
        # different.
        if rolling_row(command) is not None or _suspected_row(
            data.get("signal_store"), command
        ):
            rolling_left_out += 1
            continue
        device.add_command(command)
        manager._auto_map_command(device, command)
        copied += 1

    # EXTRACTION LEAVES (owner ruled 2026-08-30: in during QA, out
    # before launch). A flagged lattice cell used to get a
    # coordinate-named command row here, because before the Detangler
    # that row WAS the anomaly workflow -- the only way the command
    # toolset could reach a defective cell. The detangle surface is
    # that workflow now, and it reaches every finding without minting
    # anything, so a fresh adopt no longer copies a slice of the
    # lattice into the commands area.
    #
    # NOTHING ELSE RETIRES. Devices adopted before this still carry
    # their pulled rows, and every piece of machinery that serves them
    # stays exactly where it was: portholes_for keeps a repair in sync
    # with the cell it copied, rederive_comb_stamps keeps their marks
    # honest, the write-through keeps their wig current. Only the mint
    # is gone, so the population stops growing and the ones that exist
    # keep working.
    cell_rows = 0

    await manager.async_update_device(device)
    result = await _device_full(hass, device)
    result["copied"] = copied
    result["skipped"] = skipped
    result["rolling_left_out"] = rolling_left_out
    result["cell_rows"] = cell_rows
    result["matrix_cells"] = len(matrix.cells) if matrix is not None else 0
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/make-device",
    vol.Required("remote_id"): str,
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Required("device_type"): str,
    vol.Required("emitter_entity_ids"): [str],
})
@websocket_api.async_response
async def ws_trigger_remote_make_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """"Make a Device" mirror-door mint (signpost 3, Track 3.5, owner-
    directed 2026-08-15): create a HAIR device straight from a live
    Remote's own triggers -- ws_wig_make_device's twin, sourced from a
    named Remote instead of a closet wig, and the reverse direction of
    ws_device_make_remote above.

    Mirrors ws_wig_make_device's own create-empty-then-fill shape
    (async_create_device on an empty device, then add_command +
    _auto_map_command per row, then one async_update_device) rather
    than building the command list up front, so this stays a drop-in
    sibling of that established loop.

    A Remote's triggers never store raw_timings -- IRTrigger only ever
    needed enough identity to MATCH an incoming signal, not enough to
    TRANSMIT one. Rebuilding it from the trigger's Pronto ``code`` via
    ``ProntoCommand(code).get_raw_timings()`` is the exact backfill
    DeviceManager.async_update_command already runs on a manual Pronto
    edit; wrapped the same way, a bad or absent code yields a command
    with no raw_timings rather than refusing the whole mint (that
    command just will not TX until a later edit fixes it, same
    tolerance the Pronto-edit path itself has for a bad code).

    A Remote's TRIGGERS are always flat, so the loop below never mints
    a cell row. The Remote itself may still carry a lattice, though
    (signpost 4, Track M): when it does, the matrix file is byte-copied
    under the new device's id BEFORE the device exists -- the climate
    entity's added-to-hass hook loads it, so writing afterwards would
    race it, the same ordering ws_wig_make_device keeps -- the device
    is flagged ``climate_matrix``, and its type is FORCED to AC
    regardless of what the caller asked for. Forcing rather than
    refusing (ws_wig_make_device's answer to the same situation) is
    deliberate on this door: the closet dialog seeds its type from the
    wig's kind and can only send a wrong one when hand-rolled, while
    this door's dialog offers the user a free choice and would
    otherwise dead-end a mint they legitimately asked for. The result
    carries ``forced_ac`` so the caller can say what happened. A failed
    copy leaves the device flat and says so in ``matrix_copied``,
    rather than minting a climate entity with no lattice to send.

    Origin recorded "remote", source recorded as the remote's id
    (IRDevice.source_remote_id) -- the Track 3.5 pin prompt's trivial
    "content match", mirroring the other direction above.
    """
    # Emitters are checked before anything is written (RF send, T2):
    # infrared emitters and radio transmitters, mixed, and nothing else.
    emitter_error = emitters_error(hass, list(msg["emitter_entity_ids"]))
    if emitter_error is not None:
        connection.send_error(msg["id"], *emitter_error)
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    manager: DeviceManager = data["device_manager"]

    try:
        device_type = DeviceType(msg["device_type"])
    except ValueError:
        connection.send_error(msg["id"], "invalid_format", "Unknown device_type")
        return

    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Remote not found")
        return

    matrix_copied = False
    forced_ac = False
    if remote.climate_matrix:
        forced_ac = device_type != DeviceType.AC
        device_type = DeviceType.AC

    device = IRDevice(
        name=msg["name"],
        device_type=device_type,
        emitter_entity_ids=list(msg["emitter_entity_ids"]),
        origin="remote",
        source_remote_id=remote.id,
    )
    if remote.climate_matrix:
        from .matrix_store import copy_matrix

        matrix_copied = await hass.async_add_executor_job(
            copy_matrix, hass.config.config_dir, remote.id, device.id
        )
        if matrix_copied:
            device.climate_matrix = True
        else:
            # Nothing to send from: an AC device with no lattice would
            # spin up a climate entity that refuses every command with
            # no visible reason. Stay flat and report it.
            forced_ac = False
            device.device_type = DeviceType(msg["device_type"])
    await manager.async_create_device(device)

    from .identity import file_sourced_trigger
    from .mint import mint_command, mint_from_code
    from .models import rf_needs_press

    copied = 0
    # Radio buttons the Remote had no code for: made all the same, so
    # they keep their place and their mapping, and listed so the dialog
    # can say which to press once (radio trigger fix, answer 2).
    needs_press: list[dict[str, str]] = []
    rolling_left_out = 0
    triggers = store.get_triggers_for_remote(remote.id)
    # Make a Device from a typed Remote copies its button mapping to the
    # new Device when the Device takes the Remote's type (owner ruling
    # 2026-10-22, round 2a): the Remote's mapping, in the new command
    # names, replaces what auto-map would guess.
    copy_mapping = (
        remote.device_type is not None
        and not device.climate_matrix
        and str(device.device_type) == remote.device_type
    )
    command_name_by_trigger: dict[str, str] = {}
    for i, trig in enumerate(triggers, start=1):
        # THE REPAIR RULE (GH #134). This door used to copy the
        # trigger's decoded_fingerprint across and fill in none of the
        # triple beside it, so the row claimed an identity nothing here
        # derived and the send path had nothing to rebuild from.
        # mint_from_code re-derives all five from the code and drops the
        # copied fingerprint when its own read disagrees.
        #
        # The trigger's provenance carries over with its bytes: a
        # Remote minted from a wig gives a device whose commands came
        # from that file (2026-08-18). The byte hash is the trigger's
        # own, which is the one thing here that is not derivable.
        command_source = (
            CommandSource.IMPORTED
            if file_sourced_trigger(trig, store)
            else CommandSource.CAPTURED
        )
        if is_rf(trig):
            # A radio trigger holds its own signal, as an infrared one
            # holds its code (owner ruling 2026-11-13): the command is
            # copied from it, never rebuilt from a Pronto code it does
            # not have.
            command = mint_command(
                name=trig.name.strip() or f"Trigger {i}",
                source=command_source,
                protocol=RF_PROTOCOL,
                estimate_spacing=False,
                repeat_count=0,
                byte_hash=trig.byte_hash,
            )
            copy_rf_signal(trig, command)
            # A rolling code is never a command: it stays a trigger on the
            # Remote, and the new Device is made without it. So is a code
            # of a remote whose every press is different.
            if rolling_row(command) is not None or _suspected_row(
                data.get("signal_store"), command
            ):
                rolling_left_out += 1
                continue
            if rf_needs_press(command):
                needs_press.append({"command_id": command.id, "name": command.name})
        else:
            command = mint_from_code(
                name=trig.name.strip() or f"Trigger {i}",
                protocol=trig.protocol,
                code=trig.code,
                byte_hash=trig.byte_hash,
                claimed_fingerprint=trig.decoded_fingerprint,
                source=command_source,
            )
        device.add_command(command)
        command_name_by_trigger[trig.id] = command.name
        if not copy_mapping:
            manager._auto_map_command(device, command)
        copied += 1

    if copy_mapping:
        from .remote_state import copy_remote_settings, device_mapping_from_remote

        device.entity_config.command_mapping = device_mapping_from_remote(
            remote, command_name_by_trigger
        )
        copy_remote_settings(remote, device.entity_config)

    await manager.async_update_device(device)
    result = await _device_full(hass, device)
    result["copied"] = copied
    result["matrix_copied"] = matrix_copied
    result["forced_ac"] = forced_ac
    result["needs_press"] = needs_press
    result["rolling_left_out"] = rolling_left_out
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/make-remote",
    vol.Exclusive("filename", "wig_source"): vol.All(
        str, vol.Length(max=300)
    ),
    vol.Exclusive("codebook_id", "wig_source"): vol.All(
        str, vol.Length(max=300)
    ),
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Optional("receiver_scope"): [str],
})
@websocket_api.async_response
async def ws_wig_make_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """USE as a Remote: create a named Remote straight from a closet
    wig (signpost 3, Track 2 item 2 -- the Closet door of "three
    doors, one machinery").

    Mirrors ws_wig_make_device's source resolution (EITHER a closet
    ``filename`` or a library ``codebook_id``) and identity resolution
    exactly, but mints IRTrigger rows instead of IRCommand rows and
    skips everything device-only: no emitter picker, no
    climate_matrix flag, no porthole/cell_rows minting. THE MATRIX
    RULE (trigger-remotes-release-a.md): a matrix wig's lattice cells
    live in ``wig.climate.cells``, never in ``wig.signals`` -- the same
    flat-signal loop ws_wig_make_device already runs for a matrix wig's
    depth-0 extras is naturally matrix-rule-compliant here too, with no
    separate guard needed, and no AC-device-type restriction applies
    since a Remote has no device type at all. Origin recorded "closet".

    THE LATTICE NOW RIDES ALONG (signpost 4, Track M). The matrix rule
    is unchanged -- no trigger is minted per cell, the depth-0 extras
    are still the only rows -- but the lattice itself is COPIED to
    ``hair/matrices/<remote_id>.matrix.json`` so the remote can HEAR
    its own states. Written BEFORE the remote exists, and a write
    failure refuses the whole mint: the device door's argument (never
    leave something claiming a matrix it does not have) holds here even
    though no entity races the file, because the remote's card, its
    listener and its LAST HEARD row all read the flag.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]

    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "invalid_format", "Name is required")
        return

    filename = msg.get("filename")
    codebook_id = msg.get("codebook_id")
    if filename is None and codebook_id is None:
        connection.send_error(
            msg["id"], "invalid_format",
            "Provide filename or codebook_id",
        )
        return

    if filename is not None:
        from .wig_store import load_wig

        wig = await hass.async_add_executor_job(
            load_wig, hass.config.config_dir, filename
        )
    else:
        from .code_library import build_wig_from_codebook

        wig = await hass.async_add_executor_job(
            build_wig_from_codebook, codebook_id
        )
    if wig is None:
        connection.send_error(msg["id"], "not_found", "Wig not found")
        return

    from .wig_identity import wig_signal_identities

    identities = await hass.async_add_executor_job(
        wig_signal_identities, wig
    )

    # WHERE IT CAME FROM (signpost 3, Track 2 item 4), the remote-side
    # twin of ws_wig_make_device's adopted_wig_id: only the FILE path
    # carries a pointer for the combined linked-count dot to read back
    # (_wig_linked_remotes). A codebook make renders a transient wig
    # that was never in the closet, so it stays None, same as the
    # device side.
    source_wig_id: str | None = None
    if filename:
        from .wig_store import backfill_wig_id

        source_wig_id = await hass.async_add_executor_job(
            backfill_wig_id, hass.config.config_dir, filename
        )

    matrix = wig.climate
    remote = TriggerRemote(
        name=name,
        receiver_scope=list(msg.get("receiver_scope") or []),
        origin="closet",
        source_wig_id=source_wig_id,
        climate_matrix=matrix is not None,
    )
    if matrix is not None:
        from .matrix_store import write_matrix

        try:
            await hass.async_add_executor_job(
                write_matrix, hass.config.config_dir, remote.id, matrix
            )
        except OSError as err:
            connection.send_error(
                msg["id"], "write_failed",
                f"Could not write the matrix file: {err}",
            )
            return
        _invalidate_remote_matrix(data, remote.id)
        _warm_remote_matrix(data, remote.id)
    store.add_trigger_remote(remote)

    triggers: list[IRTrigger] = []
    for i, (sig, ident) in enumerate(
        zip(wig.signals, identities, strict=True), start=1
    ):
        if ident is None:
            continue
        trig_name = sig.alias.strip() or f"Signal {i}"
        # A radio row (hair-wig/5) makes a radio trigger: no code, the
        # frame's fingerprint and hash, which is what a radio receiver's
        # capture of the same button reads as. RF_PROTOCOL sets the
        # trigger's medium.
        radio = ident.medium == MEDIUM_RF
        trigger = IRTrigger(
            name=trig_name,
            signal_fingerprint=ident.fingerprint,
            protocol=RF_PROTOCOL if radio else "PRONTO",
            code=None if radio else ident.pronto,
            byte_hash=ident.byte_hash,
            decoded_fingerprint=ident.decoded_fingerprint,
            trigger_remote_id=remote.id,
            origin="closet",
        )
        if radio:
            # The signal the wig-to-device door would send, so a Remote
            # made from a wig makes the same device that wig would.
            copy_rf_signal(_wig_radio_command(sig, trig_name, set(), {}), trigger)
        store.add_trigger(trigger)
        triggers.append(trigger)

    await store.async_save()

    ha_device_id = _register_trigger_remote_ha_device(
        hass, data["config_entry"].entry_id, remote
    )

    from .event import sync_trigger_entities

    entry_id = data["config_entry"].entry_id
    for trig in triggers:
        sync_trigger_entities(hass, entry_id, trigger=trig)
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    result = {
        **remote.to_dict(),
        "ha_device_id": ha_device_id,
        "trigger_count": len(triggers),
        "matrix_cells": len(matrix.cells) if matrix is not None else 0,
    }
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/make-remote",
    vol.Required("device_id"): str,
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Optional("receiver_scope"): [str],
})
@websocket_api.async_response
async def ws_device_make_remote(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """"Make a Remote" mirror-door mint (signpost 3, Track 3.5, owner-
    directed 2026-08-15): create a named Remote straight from a live
    Device's own commands -- ws_wig_make_remote's twin, sourced from a
    device instead of a closet wig.

    Mints one IRTrigger per eligible command, reading identity straight
    off the already-live IRCommand (protocol/code/byte_hash/
    decoded_fingerprint are same-named on both dataclasses, near-direct
    copy) rather than through wig_identity's decode-a-signal detour --
    the device's commands already carry that identity from whatever
    door created them. Only signal_fingerprint needs deriving, via
    EventParser.signal_fingerprint, the same helper
    DeviceManager.async_update_command's own Pronto-edit path uses to
    recompute it.

    THE MATRIX RULE (trigger-remotes-release-a.md): any command with
    matrix_cell set is a porthole view into a lattice cell (v0.9.5,
    ``_mint_cell_rows``), not a real discrete press, and is skipped --
    the same discrete-press subset the device picker already applies
    elsewhere in HAIR. A matrix device may legitimately mint zero
    triggers this way (a climate card with no assigned buttons); that
    is not an error, it just yields an unusually thin Remote, same as
    a matrix wig with no depth-0 extras on the wig-sourced door.

    THE LATTICE COMES WITH IT (signpost 4, Track M). A matrix device's
    matrix file is byte-copied under the new remote's id, so the
    remote hears exactly what the device sends. Unlike the closet
    door, a failed copy does NOT refuse the mint: the triggers above
    are the user's actual ask and a device with an unreadable matrix
    file is already broken on its own page. The flag stays false and
    the result says ``matrix_copied: false`` so the caller can tell
    the user the lattice did not come across.

    Origin recorded "device", source recorded as the device's id
    (TriggerRemote.source_device_id) -- the Track 3.5 pin prompt's
    trivial "content match".
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    manager: DeviceManager = data["device_manager"]

    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "invalid_format", "Name is required")
        return

    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .identity import canonical_fingerprint

    remote = TriggerRemote(
        name=name,
        receiver_scope=list(msg.get("receiver_scope") or []),
        origin="device",
        source_device_id=device.id,
    )
    matrix_copied = False
    if device.climate_matrix:
        from .matrix_store import copy_matrix

        matrix_copied = await hass.async_add_executor_job(
            copy_matrix, hass.config.config_dir, device.id, remote.id
        )
        remote.climate_matrix = matrix_copied
        if matrix_copied:
            _invalidate_remote_matrix(data, remote.id)
            _warm_remote_matrix(data, remote.id)
    store.add_trigger_remote(remote)

    triggers: list[IRTrigger] = []
    for i, command in enumerate(device.commands, start=1):
        if command.matrix_cell is not None or is_group(command):
            continue
        trig_name = command.name.strip() or f"Command {i}"
        trigger = IRTrigger(
            name=trig_name,
            # Canonical (wire) identity, so the minted trigger matches
            # the real handset press (identity.py's canonical-form
            # block); the command's own code text is untouched.
            signal_fingerprint=canonical_fingerprint(
                command.protocol, command.code, command.raw_timings
            ),
            protocol=command.protocol,
            code=command.code,
            byte_hash=command.byte_hash,
            decoded_fingerprint=command.decoded_fingerprint,
            source_device_id=device.id,
            source_command_id=command.id,
            trigger_remote_id=remote.id,
            origin="device",
        )
        if is_rf(trigger):
            copy_rf_signal(command, trigger)
        store.add_trigger(trigger)
        triggers.append(trigger)

    # The new Remote takes the Device's type and its mapping, followed
    # through the buttons just made from the commands (round 2a).
    from .remote_state import seed_from_device

    seed_from_device(remote, device, triggers)
    store.update_trigger_remote(remote)

    await store.async_save()

    ha_device_id = _register_trigger_remote_ha_device(
        hass, data["config_entry"].entry_id, remote
    )

    from .event import sync_trigger_entities

    entry_id = data["config_entry"].entry_id
    for trig in triggers:
        sync_trigger_entities(hass, entry_id, trigger=trig)
    from .event import sync_remote_entities

    sync_remote_entities(hass, data["config_entry"].entry_id)

    result = {
        **remote.to_dict(),
        "ha_device_id": ha_device_id,
        "trigger_count": len(triggers),
        "matrix_copied": matrix_copied,
    }
    connection.send_result(msg["id"], result)


def _cell_row_name(
    cell: Any,
    others: list[Any],
    unit: str = "C",
    display_unit: str | None = None,
    precision: float = 1.0,
) -> str:
    """A flagged cell's row name: "Cool 24", coordinates only as needed.

    Mode and temperature read as a state a person can set on their
    remote, which is the whole point -- the row's name IS the
    set-your-remote-to-this instruction. Fan and swing join only when
    two flagged cells would otherwise wear the same name, because a
    lattice usually carries several fan speeds per temperature and two
    identical rows help nobody.

    UNITS (issue 15, owner ruled 2026-08-30). The instruction has to
    match the dial the person is looking at, so the temperature is
    minted in the install's own unit -- "Cool 64" on a Fahrenheit
    house, from the same 18C cell. This is the standing rule for a
    PERSISTED name (owner ruling 2026-07-29, wig_climate): machine
    keys stay file-native forever, displays convert, and a minted name
    freezes in whatever unit was active when it was minted. Existing
    devices are never renamed. The conversion is display_temp_str, the
    one the tangle row's own name already goes through on the
    frontend, so the two surfaces cannot drift apart on the number.
    The zero-extra-arg form stays valid and native.
    """
    from .wig_climate import display_temp_str

    base = [cell.mode.capitalize() if cell.mode else "Cell"]
    if cell.temp is not None:
        base.append(
            display_temp_str(cell.temp, unit, display_unit, precision)
        )
    short = " ".join(base)
    clashes = [
        c for c in others
        if c is not cell
        and c.mode == cell.mode
        and (c.temp is None) == (cell.temp is None)
        and (c.temp is None or abs(float(c.temp) - float(cell.temp)) < 1e-6)
    ]
    if not clashes:
        return short
    extra = [v for v in (cell.fan, cell.swing) if v]
    return " ".join([*base, *extra]) if extra else short


def _mint_cell_rows(
    device: IRDevice,
    matrix: Any,
    findings: dict[str, str],
    display_unit: str | None = None,
) -> int:
    """Give every comb-flagged cell a command row. Returns how many.

    RETIRED FROM THE ADOPT PATH (owner ruled 2026-08-30, "in during QA,
    out before launch"): nothing calls this any more, and a new caller
    would put the extraction back. It stays, with its tests, because
    devices adopted during the QA rounds carry rows this minted and
    named, and the rules those names were formed under are worth being
    able to read while those devices are still in the field.

    NOT ABSORBED INTO mint_command (GH #134), deliberately: it is dead
    code kept as a record, and moving it would make it look live again.
    It mints no decoded fields and so needs no coverage verdict; the
    rows it left in the field are judged by the load backfill like any
    other.

    Keyed off the same suspect set the flat rows use, matched to cells
    by ``cell_key`` -- the comb records cell findings under exactly that
    key, so no second vocabulary is invented here.

    ``display_unit`` is the install's temperature unit at the moment of
    adopt; the names freeze in it (issue 15). Omitted, the names stay
    in the matrix's own unit, which is what every caller did before
    this argument existed.
    """
    if not findings:
        return 0
    from .models import CommandCategory, CommandSource, IRCommand
    from .wig_format import cell_key

    flagged = [c for c in matrix.cells if cell_key(c) in findings]
    minted = 0
    for cell in flagged:
        command = IRCommand(
            name=_cell_row_name(
                cell, flagged, matrix.unit, display_unit, matrix.precision,
            ),
            category=CommandCategory.CUSTOM,
            source=CommandSource.MATRIX,
            protocol="PRONTO",
            code=cell.pronto,
            send_count=max(1, cell.send_count or 1),
            # Cells carry no dittos (plan 5.5), and an inherited catalog
            # default would invent one.
            repeat_count=0,
            matrix_cell={
                "mode": cell.mode, "fan": cell.fan,
                "swing": cell.swing, "temp": cell.temp,
            },
            comb_suspect=True,
            comb_finding=findings.get(cell_key(cell)),
        )
        # Deliberately NOT auto-mapped: these are repair portholes, not
        # buttons the entity should start offering as features.
        device.add_command(command)
        minted += 1
    return minted



@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/signals",
    vol.Exclusive("filename", "wig_source"): vol.All(
        str, vol.Length(max=300)
    ),
    vol.Exclusive("codebook_id", "wig_source"): vol.All(
        str, vol.Length(max=300)
    ),
})
@websocket_api.async_response
async def ws_wig_signals(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Add Popups signpost 2, Track 3: a wig's discrete signals with
    identity already derived, for the Add Trigger Remote dialog's
    Closet tab to seed one hair/trigger/create call per signal.

    Deliberately read-only and narrow -- it does not create anything,
    it just hands back what ws_wig_make_device already computes for
    itself when adopting a wig as a device: each signal's fingerprint,
    byte_hash, and decoded_fingerprint, via the exact same
    wig_signal_identity() helper. Matrix cells are never included --
    ``wig.signals`` is the flat/depth-0 list already, the matrix lives
    in its own structure (see ws_wig_make_device's docstring) -- so a
    pure-matrix wig legitimately returns an empty list, not an error.

    Same source resolution as ws_wig_make_device: EITHER a closet
    ``filename`` or a library ``codebook_id`` (the codebook path
    renders a transient wig, nothing written to the closet). A signal
    whose Pronto fails to validate is skipped, same as
    wig_signal_identities() does for its other caller.
    """
    filename = msg.get("filename")
    codebook_id = msg.get("codebook_id")
    if filename is None and codebook_id is None:
        connection.send_error(
            msg["id"], "invalid_format",
            "Provide filename or codebook_id",
        )
        return

    if filename is not None:
        from .wig_store import load_wig

        wig = await hass.async_add_executor_job(
            load_wig, hass.config.config_dir, filename
        )
    else:
        from .code_library import build_wig_from_codebook

        wig = await hass.async_add_executor_job(
            build_wig_from_codebook, codebook_id
        )
    if wig is None:
        connection.send_error(msg["id"], "not_found", "Wig not found")
        return

    from .wig_identity import wig_signal_identities

    identities = await hass.async_add_executor_job(
        wig_signal_identities, wig
    )

    signals = []
    for index, (sig, identity) in enumerate(
        zip(wig.signals, identities, strict=True)
    ):
        # A radio row (hair-wig/5) is left out: this list seeds infrared
        # trigger rows from a Pronto code, and a radio trigger is made
        # from the Sniffer, where the receiver heard it.
        if identity is None or identity.medium != MEDIUM_IR:
            continue
        signals.append({
            "name": sig.alias.strip() or f"Signal {index}",
            "signal_fingerprint": identity.fingerprint,
            "code": identity.pronto,
            "byte_hash": identity.byte_hash,
            "decoded_fingerprint": identity.decoded_fingerprint,
        })

    connection.send_result(msg["id"], {"signals": signals})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/snapshot",
    vol.Required("codebook_id"): vol.All(str, vol.Length(max=300)),
})
@websocket_api.async_response
async def ws_wig_snapshot(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Snapshot a library codebook into the closet (v0.8.1).

    The FIT road for library rows: fittings live in wig files, so
    fitting a codebook first materializes it as a wig. Dedup is by
    signals content hash -- fitting the same codebook twice (or after
    a manual Download-and-upload) lands in the ONE existing file
    instead of minting a twin, which is what keeps every fitting of a
    given render accumulating in the same ledger.
    """

    def _snapshot() -> dict[str, Any] | None:
        from .code_library import build_wig_from_codebook
        from .wig_format import serialize_wig, wig_content_hash
        from .wig_store import scan_wigs, write_wig_text

        wig = build_wig_from_codebook(msg["codebook_id"])
        if wig is None:
            return None
        # wig_content_hash on the scan side too (2026-07-28): the closet
        # scan includes matrix wigs, and hashing their near-empty flat
        # signal lists is the same collision class the upload dedup hit.
        # Codebook wigs carry no climate block, so the incoming side is
        # byte-identical to the old signals hash.
        content = wig_content_hash(wig)
        for loaded in scan_wigs(hass.config.config_dir).wigs:
            if wig_content_hash(loaded.wig) == content:
                return {
                    "filename": loaded.path.name,
                    "name": loaded.wig.name,
                    "existed": True,
                }
        filename = write_wig_text(
            hass.config.config_dir, serialize_wig(wig), wig.name
        )
        if filename is None:
            return None
        return {"filename": filename, "name": wig.name, "existed": False}

    result = await hass.async_add_executor_job(_snapshot)
    if result is None:
        connection.send_error(msg["id"], "not_found", "Codebook not found")
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/wigs/render",
    vol.Required("codebook_id"): vol.All(str, vol.Length(max=300)),
})
@websocket_api.async_response
async def ws_wig_render(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Render a library codebook as downloadable wig text (v0.8.1).

    The Download road for library rows: same snapshot primitive, but
    nothing touches the closet -- the text goes straight out as a file.
    The suggested filename slugifies the wig name with no collision
    dodging (it is a browser download, not a closet write).
    """

    def _render() -> dict[str, Any] | None:
        from .code_library import build_wig_from_codebook
        from .wig_format import serialize_wig, wig_filename

        wig = build_wig_from_codebook(msg["codebook_id"])
        if wig is None:
            return None
        return {
            "text": serialize_wig(wig),
            "name": wig.name,
            "filename": wig_filename(wig.name),
        }

    result = await hass.async_add_executor_job(_render)
    if result is None:
        connection.send_error(msg["id"], "not_found", "Codebook not found")
        return
    connection.send_result(msg["id"], result)


# --- Matrix device detail (Cold Cuts second half, 2026-07-29) ---
#
# The device page's cell browser rides three commands: matrix-cells
# lists the lattice without a byte of Pronto, matrix-send fires one
# exact cell (or a power code), and matrix-command saves one exact cell
# as a stored command. All three resolve EXACTLY -- the frontend sends
# coordinates read off matrix-cells, so snapping here would only paper
# over a stale client. The entity's resolve_cell keeps its snapping;
# these are different callers with different contracts.


async def _matrix_for_request(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> tuple[Any, Any, Any] | None:
    """Shared entry: (data, device, matrix), or None after send_error."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return None
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return None
    matrix = None
    if device.climate_matrix:
        matrix = await manager.async_get_matrix(device.id)
    if matrix is None:
        # Covers both a non-matrix device and an unreadable matrix
        # file; matrix_store already logged the reason for the latter.
        connection.send_error(
            msg["id"], "not_found", "Device has no readable climate matrix"
        )
        return None
    return data, device, matrix


def _matrix_cells_payload(matrix: Any) -> dict[str, Any]:
    """The cell-browser payload for one lattice, device or remote.

    One body, two endpoints (signpost 4, Track M): the remote's card is
    the device card in hear mode and must read byte-identical bytes, so
    the shape lives here rather than being copied into a sibling
    handler that would drift by the second change.
    """
    from .wig_climate import matrix_summary

    def _compact(source: list[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for c in source:
            cell: dict[str, Any] = {"m": c.mode}
            if c.fan is not None:
                cell["f"] = c.fan
            if c.swing is not None:
                cell["s"] = c.swing
            if c.temp is not None:
                cell["t"] = c.temp
            out.append(cell)
        return out

    def _vocab(source: list[Any]) -> dict[str, list[str]]:
        """One lattice's own vocabulary, by ``matrix_summary``'s rule.

        Declared order first, observed strays after, never-observed
        dropped. The declared lists are the matrix's, because an extra
        declares none of its own; what makes the answer the extra's is
        that only ITS cells are observed. An extra is usually narrower
        than the main lattice -- one real file's ``eco`` carries fan
        ``auto`` alone across four modes -- so reading the axes off the
        matrix would offer the card values that do not exist.
        """
        modes: list[str] = []
        fans: list[str] = []
        swings: list[str] = []
        for c in source:
            if c.mode not in modes:
                modes.append(c.mode)
            if c.fan is not None and c.fan not in fans:
                fans.append(c.fan)
            if c.swing is not None and c.swing not in swings:
                swings.append(c.swing)

        def _ordered(declared: list[str], observed: list[str]) -> list[str]:
            out = [v for v in declared if v in observed]
            out += [v for v in observed if v not in out]
            return out

        return {
            "modes": _ordered(matrix.modes, modes),
            "fan_modes": _ordered(matrix.fan_modes, fans),
            "swing_modes": _ordered(matrix.swing_modes, swings),
        }

    summary = matrix_summary(matrix)
    cells = _compact(matrix.cells)
    # EVERY LATTICE, IN ONE PAYLOAD (extras-in-the-matrix-card.md 6).
    # The main lattice stays exactly where it is at the top level, so a
    # client that ignores this key behaves as it always did, and a
    # matrix with no extras serializes byte for byte what it did
    # before: the key is omitted entirely rather than sent empty.
    lattices = [
        {
            "axis": extra.axis,
            "key": extra.key,
            **_vocab(extra.cells),
            "cells": _compact(extra.cells),
        }
        for extra in (getattr(matrix, "extras", None) or ())
    ]
    return {
        # Native bounds plus the native unit (unit ruling 2026-07-29):
        # the frontend converts for display per render and computes
        # absent tiles from these native numbers, never the converse.
        "min_temp": matrix.min_temp,
        "max_temp": matrix.max_temp,
        "precision": matrix.precision,
        "unit": matrix.unit,
        "modes": summary["modes"],
        "fan_modes": summary["fan_modes"],
        "swing_modes": summary["swing_modes"],
        "has_on": matrix.on is not None,
        "cells": cells,
        **({"lattices": lattices} if lattices else {}),
    }


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/devices/matrix-cells",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_device_matrix_cells(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The cell browser payload: the whole lattice WITHOUT prontos.

    The census worst case is 2,689 cells, so cells carry single-letter
    keys and OMIT dimensions the cell does not have -- three spelled
    nulls per cell would cost tens of kilobytes for pure padding. The
    vocabulary lists follow the matrix_summary ordering rule (declared
    order first, observed strays after, never-observed dropped). The
    frontend round-trips these coordinates verbatim into matrix-send
    and matrix-command.
    """
    resolved = await _matrix_for_request(hass, connection, msg)
    if resolved is None:
        return
    _data, _device, matrix = resolved
    connection.send_result(msg["id"], _matrix_cells_payload(matrix))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/matrix-cells",
    vol.Required("remote_id"): str,
})
@websocket_api.async_response
async def ws_trigger_remote_matrix_cells(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The same cell browser, for a Remote's heard-side lattice.

    Identical bytes to the device endpoint above (shared body), because
    the remote's card is the device's card in hear mode. No send
    sibling and no command sibling: nothing transmits from a Remote.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Remote not found")
        return
    matrix = await _remote_matrix(hass, data, remote)
    if matrix is None:
        # Covers both a flat remote and an unreadable matrix file;
        # matrix_store already logged the reason for the latter.
        connection.send_error(
            msg["id"], "not_found", "Remote has no readable climate matrix"
        )
        return
    connection.send_result(msg["id"], _matrix_cells_payload(matrix))


def _lattice_for_request(matrix: Any, msg: dict[str, Any]) -> Any:
    """The ``ClimateExtra`` this request names, or None for the main one.

    ONE PLACE, FOUR DOORS (extras-in-the-matrix-card.md 3a, coding plan
    item 1 as amended 2026-09-19). ``_matrix_pick`` calls this and so
    does matrix-send's inline cell branch, which picks its own cell for
    a reason of its own (see 4a and the two doors' power rules). No
    door carries a private copy of the validation, so the four cannot
    drift into four readings of the same two fields.

    THE EXTRA ITSELF, not its cells. ``matrix-command`` needs the axis
    and the key for the display name and for ``sent_state``, and
    re-deriving them from the message after validating it is exactly
    how the two come to disagree.

    Both fields absent is the main lattice, which is every request any
    client sent before this existed. One without the other is a client
    bug and says so. A pair naming no extra on this matrix is
    ``not_found`` and NEVER the main lattice: every coordinate the
    lattices share carries a different code, so a fallback would
    transmit the wrong frame and call it a success.

    Raises ``_MatrixPickError``, which every caller already hands
    straight to ``send_error``.
    """
    axis = msg.get("axis")
    lattice = msg.get("lattice")
    if axis is None and lattice is None:
        return None
    if axis is None or lattice is None:
        raise _MatrixPickError(
            "invalid_format",
            "Provide both axis and lattice, or neither",
        )
    for extra in getattr(matrix, "extras", None) or ():
        if extra.axis == axis and extra.key == lattice:
            return extra
    raise _MatrixPickError(
        "not_found", f"No {axis} lattice named {lattice} on this matrix"
    )


class _MatrixPickError(Exception):
    """One lattice coordinate set that did not resolve.

    Carries the websocket error code alongside the message so a caller
    can hand both straight to ``send_error`` without re-deciding which
    failure it was.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _matrix_pick(
    hass: HomeAssistant, matrix: Any, msg: dict[str, Any]
) -> tuple[str, str, int, dict[str, Any]]:
    """Resolve coordinates to ``(name, Pronto, send count, state)``.

    ``state`` (0.10.1 item 7) is the coordinates themselves, handed back
    rather than thrown away: a STATE row minted here has to remember
    which state it transmits, and the display name it also returns is
    grammar, not data -- it converts units live and freezes at mint
    time, so it can never be parsed back into coordinates later.

    ``power`` and ``mode`` are EXCLUSIVE here, unlike matrix-send where
    power deliberately wins over stale cell coordinates: the callers
    below are minting something that gets kept (a stored command, a
    trigger), so an ambiguous request is a client bug worth reporting
    rather than papering over.

    The name is built at call time in the install's unit (unit ruling
    2026-07-29). What each caller then does with it differs -- a stored
    command freezes it, a trigger's name is the user's to edit in the
    dialog -- but the string they start from is the same one the card's
    Set-state line previewed.
    """
    from .wig_climate import (
        cell_display_name,
        exact_cell,
        state_display_name,
        unit_letter,
    )

    power = msg.get("power")
    mode = msg.get("mode")
    if power is not None and mode is not None:
        raise _MatrixPickError("invalid_format", "Provide power or mode")
    if power is not None:
        # POWER PLUS A LATTICE IS A CLIENT BUG HERE, and deliberately
        # not on matrix-send (coding plan 4a). Off and on belong to the
        # matrix, never to a lattice, and this door mints something that
        # gets kept, so an ambiguous request is worth reporting rather
        # than papering over -- the same footing as power plus mode
        # directly above.
        if msg.get("axis") is not None or msg.get("lattice") is not None:
            raise _MatrixPickError(
                "invalid_format", "Power codes belong to the matrix, "
                "not to a lattice",
            )
        pronto = matrix.off if power == "off" else matrix.on
        if pronto is None:
            raise _MatrixPickError("not_found", "This matrix has no on code")
        return state_display_name(power), pronto, 1, {"power": power}
    if mode is None:
        raise _MatrixPickError("invalid_format", "Provide power or mode")
    extra = _lattice_for_request(matrix, msg)
    cell = exact_cell(
        matrix, mode, msg.get("fan"), msg.get("swing"), msg.get("temp"),
        cells=None if extra is None else extra.cells,
    )
    if cell is None:
        raise _MatrixPickError("not_found", "No cell at those coordinates")
    name = cell_display_name(
        cell,
        unit=matrix.unit,
        display_unit=unit_letter(hass.config.units.temperature_unit),
        precision=matrix.precision,
        lattice=None if extra is None else extra.key,
    )
    state: dict[str, Any] = {
        "mode": cell.mode, "fan": cell.fan,
        "swing": cell.swing, "temp": cell.temp,
    }
    if extra is not None:
        # WHICH LATTICE, carried with the coordinates rather than
        # inferred from them later: the same coordinates exist in the
        # main lattice under a different code (item 5).
        state["axis"] = extra.axis
        state["lattice"] = extra.key
    return name, cell.pronto, cell.send_count, state


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/trigger-remote/matrix-cell",
    vol.Required("remote_id"): str,
    vol.Optional("mode"): str,
    vol.Optional("axis"): str,
    vol.Optional("lattice"): str,
    vol.Optional("fan"): vol.Any(str, None),
    vol.Optional("swing"): vol.Any(str, None),
    vol.Optional("temp"): vol.Any(int, float, None),
    vol.Optional("power"): vol.Any("on", "off"),
})
@websocket_api.async_response
async def ws_trigger_remote_matrix_cell(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """ONE cell, with the bytes the cell browser deliberately omits.

    matrix-cells ships the whole lattice without a byte of Pronto, and
    that no-bytes contract is the point: the census worst case is 2,689
    cells and the browser needs coordinates, not codes. But the three
    doors that mint a trigger off the lattice -- the LAST HEARD row,
    the action bar on a heard cell, the action bar on a never-heard one
    -- each need exactly one cell's code and identity to pre-fill the
    dialog with. So they ask for the one, by the coordinates they
    already hold.

    Identity is derived here rather than shipped from the file because
    a wig carries raw Pronto and no decoded fields, and because a
    trigger minted off a cell must match the same frame heard off the
    air. ``wig_signal_identity`` is the same derivation the matrix
    listener's own cell index uses, so the trigger created through this
    door and the state that fires it agree by construction.

    Read-only: nothing is stored and nothing transmits. The remote is a
    listener.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    remote = store.get_trigger_remote(msg["remote_id"])
    if remote is None:
        connection.send_error(msg["id"], "not_found", "Remote not found")
        return
    matrix = await _remote_matrix(hass, data, remote)
    if matrix is None:
        connection.send_error(
            msg["id"], "not_found", "Remote has no readable climate matrix"
        )
        return
    try:
        name, pronto, _send_count, _state = _matrix_pick(hass, matrix, msg)
    except _MatrixPickError as err:
        connection.send_error(msg["id"], err.code, err.message)
        return

    from .wig_identity import wig_signal_identity

    ident = await hass.async_add_executor_job(wig_signal_identity, pronto)
    if ident is None:
        # Possible only for a hand-edited matrix file whose code no
        # longer validates; refuse honestly rather than hand the dialog
        # a code it cannot mint a matching trigger from.
        connection.send_error(
            msg["id"], "invalid_format", "The code does not validate"
        )
        return
    connection.send_result(msg["id"], {
        # The file text, which is what a trigger stores as its code --
        # the canonical form is an identity detail, not a payload one.
        "pronto": ident.pronto,
        "name": name,
        "identity": {
            "signal_fingerprint": ident.fingerprint,
            "byte_hash": ident.byte_hash,
            "decoded_fingerprint": ident.decoded_fingerprint,
            # For the dialog's protocol line. Null for every AC lattice
            # frame in the corpus so far, which is why the LAST HEARD
            # row draws no protocol chip yet.
            "decoded_protocol": ident.decoded_protocol,
        },
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/devices/matrix-send",
    vol.Required("device_id"): str,
    vol.Optional("mode"): str,
    vol.Optional("axis"): str,
    vol.Optional("lattice"): str,
    vol.Optional("fan"): vol.Any(str, None),
    vol.Optional("swing"): vol.Any(str, None),
    vol.Optional("temp"): vol.Any(int, float, None),
    vol.Optional("power"): vol.Any("on", "off"),
})
@websocket_api.async_response
async def ws_device_matrix_send(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send one exact cell, or a power code, from the cell browser.

    ``power`` sends the matrix's off/on code and wins over any cell
    coordinates; otherwise the exact cell resolves or errors
    ``not_found`` (matrices are sparse -- an absent combination is
    file fact and the browser shows it as such). Sends ride
    ``async_send_matrix_cell`` under the display-grammar name, so the
    Mirror row reads exactly like the entity's own sends.
    """
    resolved = await _matrix_for_request(hass, connection, msg)
    if resolved is None:
        return
    data, device, matrix = resolved
    from .wig_climate import (
        cell_display_name,
        exact_cell,
        state_display_name,
        unit_letter,
    )

    manager: DeviceManager = data["device_manager"]
    power = msg.get("power")
    power_first = False
    if power is not None:
        pronto = matrix.off if power == "off" else matrix.on
        if pronto is None:
            connection.send_error(
                msg["id"], "not_found", "This matrix has no on code"
            )
            return
        name = state_display_name(power)
        send_count = 1
        cell_state: dict[str, Any] | None = None
    else:
        mode = msg.get("mode")
        if mode is None:
            connection.send_error(
                msg["id"], "invalid_format", "Provide power or mode"
            )
            return
        # POWER ALREADY WON ABOVE, lattice and all (coding plan 4a).
        # This door lets power beat stale cell coordinates, and a
        # lattice is part of those coordinates, so power plus a lattice
        # sends the power code and says nothing -- the rule this door
        # already had, with one more field under it. The _matrix_pick
        # doors refuse the same combination, because they mint
        # something that gets kept. That difference is deliberate.
        try:
            extra = _lattice_for_request(matrix, msg)
        except _MatrixPickError as err:
            connection.send_error(msg["id"], err.code, err.message)
            return
        cell = exact_cell(
            matrix, mode, msg.get("fan"), msg.get("swing"), msg.get("temp"),
            cells=None if extra is None else extra.cells,
        )
        if cell is None:
            connection.send_error(
                msg["id"], "not_found", "No cell at those coordinates"
            )
            return
        # The Mirror label converts to the install's unit LIVE (unit
        # ruling 2026-07-29): nothing persists here, so nothing
        # freezes -- switch the install's unit tomorrow and tomorrow's
        # sends read in tomorrow's unit.
        name = cell_display_name(
            cell,
            unit=matrix.unit,
            display_unit=unit_letter(hass.config.units.temperature_unit),
            precision=matrix.precision,
            lattice=None if extra is None else extra.key,
        )
        pronto = cell.pronto
        send_count = cell.send_count
        # The card follows this send (0.10.1 item 7): the coordinates
        # go with it structurally, since ``name`` above is display
        # grammar and converts units live. The lattice rides with them
        # for the same reason -- the same coordinates name a different
        # code in the main lattice, so without it the card would follow
        # this send to the wrong tile (item 5).
        cell_state = {
            "mode": cell.mode, "fan": cell.fan,
            "swing": cell.swing, "temp": cell.temp,
        }
        if extra is not None:
            cell_state["axis"] = extra.axis
            cell_state["lattice"] = extra.key
        # A TOGGLE UNIT BELIEVED OFF GETS POWER FIRST (GH #183). Every
        # cell carries the power bit clear, so a cell alone sets the
        # settings and leaves the unit off; the card's Send means "go to
        # this state", which the entity does the same way: the power
        # code, the gap, then the cell. The power send flips the card
        # on, so the cell that follows moves it as on any other unit.
        # No entity answering (disabled, or not yet added) means no
        # belief to act on, and the cell goes alone as before.
        if device.power_toggles is True and (matrix.on or matrix.off):
            current = manager.climate_state(device.id)
            power_first = isinstance(current, dict) and (
                current.get("off") is True
            )
    # The echo hook behind the TEST button's SENT . HEARD reading
    # (Second Fitting v3 punch list item 14): a cell send rides the
    # exact same Mirror hook a stored command's TEST does via
    # _async_broadcast, so the same wait-and-report pattern
    # ws_send_command already uses applies here unchanged.
    import asyncio

    from .wig_fitting import FITTING_HEARD_WAIT_S

    heard_future: asyncio.Future[str | None] = (
        asyncio.get_running_loop().create_future()
    )
    try:
        if power_first:
            from .const import TOGGLE_POWER_ON_GAP_S

            await manager.async_send_matrix_cell(
                msg["device_id"], state_display_name("on"),
                matrix.on or matrix.off, power="on",
            )
            await asyncio.sleep(TOGGLE_POWER_ON_GAP_S)
        await manager.async_send_matrix_cell(
            msg["device_id"], name, pronto, send_count,
            heard_future=heard_future,
            cell=cell_state,
            power=power,
        )
    except Exception as err:
        heard_future.cancel()
        _LOGGER.error("Matrix send failed: %s", err, exc_info=True)
        connection.send_error(msg["id"], "send_failed", str(err))
        return

    receiver: str | None = None
    try:
        receiver = await asyncio.wait_for(heard_future, FITTING_HEARD_WAIT_S)
        heard = True
    except (TimeoutError, asyncio.CancelledError):
        heard_future.cancel()
        heard = False
    connection.send_result(
        msg["id"], {"sent": name, "heard": heard, "receiver": receiver}
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/devices/matrix-command",
    vol.Required("device_id"): str,
    vol.Optional("mode"): str,
    vol.Optional("axis"): str,
    vol.Optional("lattice"): str,
    vol.Optional("fan"): vol.Any(str, None),
    vol.Optional("swing"): vol.Any(str, None),
    vol.Optional("temp"): vol.Any(int, float, None),
    vol.Optional("power"): vol.Any("on", "off"),
})
@websocket_api.async_response
async def ws_device_matrix_command(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Save one exact cell, or a power code, as a stored command
    (save-state-as-command).

    ``power`` promotes the matrix's off/on code the same way
    matrix-send's power path does -- it wins over any cell
    coordinates, and mode is required only when power is absent
    (matrix-power-row.md item 2). Either path becomes an IRCommand
    named by the display grammar, identity stamped fresh from its
    Pronto -- the same per-signal stamping ws_wig_make_device does, so
    a saved state matches its off-the-air twin everywhere identities
    are compared. The command's ``source`` is CommandSource.MATRIX,
    which is the whole origin mechanism: the frontend renders the
    STATE origin chip off ``command.source == "matrix"`` with no extra
    payload key. ``add_command`` replaces by name, so saving the same
    state twice refreshes the one command instead of stacking twins.
    No auto-map runs on either path: matrix-mode climate never reads
    command_mapping (see climate.py), and a display-grammar name
    matches no standard action anyway -- the stored "Power Off"
    command exists for dashboards, buttons, and automations, which is
    exactly what the LG R09AWN report (matrix-power-row.md) was
    missing.
    """
    resolved = await _matrix_for_request(hass, connection, msg)
    if resolved is None:
        return
    data, device, matrix = resolved
    from .wig_identity import wig_signal_identity

    # Mint-time naming (unit ruling 2026-07-29): the saved command's
    # name freezes in the install's unit as of NOW and never rewrites,
    # even if the install later changes units. The frontend's Set-state
    # line previews this exact string. The resolution itself is shared
    # with the remote side's matrix-cell door, which mints a trigger
    # off the same coordinates under the same power-or-mode rule.
    try:
        name, pronto, send_count, state = _matrix_pick(hass, matrix, msg)
    except _MatrixPickError as err:
        connection.send_error(msg["id"], err.code, err.message)
        return

    ident = await hass.async_add_executor_job(wig_signal_identity, pronto)
    if ident is None:
        # Possible only for a hand-edited matrix file whose cell (or
        # off/on code) no longer validates; refuse honestly rather
        # than store a command that cannot transmit.
        connection.send_error(
            msg["id"], "invalid_format", "The code does not validate"
        )
        return
    # WHICH STATE THIS ROW IS (0.10.1 item 7). Stamped at mint from the
    # coordinates the pick already resolved, so sending the row later
    # moves the climate card exactly as the card's own SEND does -- and
    # so a preset, which IS a starred STATE row, moves the dial rather
    # than only the readout. NOT ``matrix_cell``: that field marks a
    # porthole, and deleting a porthole deletes the lattice cell.
    #
    # Cells carry no dittos (plan 5.5), and an inherited catalog default
    # would invent one. The porthole mint has always said so; this door
    # did not, so the same cell sent from the card and from its saved
    # row could differ by a repeat nobody asked for.
    from .mint import mint_command

    command = mint_command(
        name=name,
        source=CommandSource.MATRIX,
        protocol="PRONTO",
        code=ident.pronto,
        raw_timings=list(ident.raw_timings),
        frequency=ident.frequency,
        send_count=max(1, send_count or 1),
        repeat_count=0,
        identity=ident,
        sent_state=dict(state),
    )
    device.add_command(command, placement="top")
    manager: DeviceManager = data["device_manager"]
    await manager.async_update_device(device)
    connection.send_result(msg["id"], await _device_full(hass, device))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/devices/matrix-thin",
    vol.Required("device_id"): str,
    vol.Required("keep_on"): bool,
    # Validated by the thinning arithmetic, not here, so every refusal
    # names what it refused and where; a schema miss would only say
    # "invalid format" about a nested list.
    vol.Required("lattices"): list,
    # Accepted by the schema ONLY so the door can refuse them by name.
    # Off is how the wig turns the unit off and is never the shape's to
    # decide; without these HA would reject the key with a generic
    # message that never says why.
    vol.Optional("off"): object,
    vol.Optional("keep_off"): object,
})
@websocket_api.async_response
async def ws_device_matrix_thin(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Remove the states a device does not have (thinning-plan.md 2, 3).

    Takes the WHOLE desired shape, never a diff. A lattice absent from
    ``lattices`` is removed, a mode absent from its lattice is removed,
    and a kept mode keeps the cells whose values survive on every axis.
    Every refusal is ``invalid_format`` naming the thing refused
    (``matrix_thin.ThinRefused``), including the shape that removes
    nothing, which is decided after the new matrix is built.

    In order: resolve; build the new matrix and its record; write it
    ONCE and tell everything that holds a copy; remove the portholes of
    removed cells; write the wig through; answer with the device payload
    the card reloads from and the write-through's own answer.

    THE WRITE-THROUGH IS THE REPAIRS' ``_write_through``, unchanged: it
    mints beside the contributor's original the first time and
    supersedes only files it wrote itself, so the original wig is the
    undo and nothing here deletes it.
    """
    resolved = await _matrix_for_request(hass, connection, msg)
    if resolved is None:
        return
    data, device, matrix = resolved
    from .matrix_thin import (
        ThinRefused,
        porthole_addresses,
        porthole_record,
        thin_matrix,
    )

    for key in ("off", "keep_off"):
        if key in msg:
            connection.send_error(
                msg["id"], "invalid_format",
                f"off cannot be removed or addressed ({key!r}); it is how "
                "the wig turns the unit off",
            )
            return
    try:
        outcome = thin_matrix(matrix, msg["lattices"], msg["keep_on"])
    except ThinRefused as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return

    # PORTHOLES GO WITH THEIR CELLS (plan section 3, step 3). A porthole
    # is a view of a lattice cell; one whose cell is gone is the GH #134
    # bug, and the exporter would mint it into the successor as a flat
    # signal. Identified by ``matrix_cell``, never by name. Commands with
    # no ``matrix_cell`` are real flat signals and are never touched.
    doomed: list[tuple[Any, dict[str, Any]]] = []
    for command in device.commands:
        if not command.matrix_cell:
            continue
        cell = porthole_addresses(command.matrix_cell, outcome.removed)
        if cell is not None:
            doomed.append(
                (command, porthole_record(command.id, command.matrix_cell, cell))
            )
    outcome.record["portholes_removed"] = [entry for _c, entry in doomed]

    manager: DeviceManager = data["device_manager"]
    # ONE WRITE, through the manager so its cache holds the new matrix,
    # then the same signal a repair sends: the climate entity loaded its
    # matrix once and would otherwise go on offering the removed states.
    try:
        await manager.async_write_matrix(device.id, outcome.matrix)
    except (OSError, ValueError) as err:
        connection.send_error(msg["id"], "write_failed", str(err))
        return
    _signal_matrix_changed(hass, device.id)

    # After the write, not before: a matrix write that failed must not
    # have cost the device its portholes on the way.
    for command, _entry in doomed:
        fingerprint = canonical_fingerprint(
            command.protocol, command.code, command.raw_timings
        )
        await manager.async_remove_command(device.id, command.id)
        if fingerprint:
            hass.bus.async_fire(
                EVENT_SIGNAL_UPDATED, {"signal_fingerprint": fingerprint}
            )

    device = manager.get_device(device.id) or device
    connection.send_result(msg["id"], {
        "thinned": outcome.record,
        "wig": await _write_through(hass, device),
        "device": await _device_full(hass, device),
    })


# --- Tangles: the fix flow (device-scoped findings) ---


async def _device_and_matrix(
    hass: HomeAssistant, device_id: str
) -> tuple[IRDevice | None, Any]:
    """Resolve a device and its lattice, or (None, None).

    One helper for every tangle handler so the listing, the pre-read
    and the guarded write can never disagree about what a device id
    resolves to.
    """
    data = _get_first_entry_data(hass)
    if data is None:
        return None, None
    manager: DeviceManager = data["device_manager"]
    device = manager.get_device(device_id)
    if device is None:
        return None, None
    matrix = (
        await manager.async_get_matrix(device.id)
        if device.climate_matrix else None
    )
    return device, matrix


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangles",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_device_tangles(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Every open finding on one device, derived from its live state.

    Derived per call and never stored: combing what is on the device
    now is the only reading that survives a repair (tangles.py module
    docstring). The lattice work runs in the executor -- a 1,156-cell
    comb is real arithmetic and the event loop is not the place for it.
    """
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import list_tangles

    listing = await hass.async_add_executor_job(
        list_tangles, device, matrix
    )
    connection.send_result(msg["id"], listing.as_dict())


def _resolve_target(listing: Any, target_id: str) -> Any:
    """The row a fix names, or None. One place, so every handler agrees."""
    for row in listing.rows:
        if row.id == target_id:
            return row
    return None


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/pre-read",
    vol.Required("device_id"): str,
    vol.Required("pronto"): vol.All(str, vol.Length(max=20000)),
    vol.Optional("target"): str,
})
@websocket_api.async_response
async def ws_tangle_pre_read(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """What a candidate reads as, before anything is written.

    Pure read: no store is touched and nothing is armed. ``target`` is
    the row this candidate is proposed for; without it the bytes are
    still read and reported, there is simply no claim to check them
    against and the verdict says so rather than inventing a failure.
    """
    if not _coerce_paste(connection, msg):
        return
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import list_tangles, pre_read, project_device, read_lattice

    def _read() -> dict[str, Any] | str:
        coordinates = None
        if msg.get("target"):
            row = _resolve_target(list_tangles(device, matrix), msg["target"])
            if row is None:
                return "unknown_target"
            coordinates = row.target.coordinates
        wig, _sources = project_device(device, matrix)
        lattice = read_lattice(matrix, wig)
        return pre_read(lattice, msg["pronto"], coordinates).as_dict()

    result = await hass.async_add_executor_job(_read)
    if isinstance(result, str):
        connection.send_error(
            msg["id"], result, "That target carries no current finding")
        return
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/test-send",
    vol.Required("device_id"): str,
    vol.Required("pronto"): vol.All(str, vol.Length(max=20000)),
    vol.Optional("send_count", default=1): vol.All(int, vol.Range(min=1, max=10)),
    # Accepted and ignored (GH #151). The tangle editor hides the
    # spacing box -- a candidate is being judged before anything is
    # written, so there is no stored row for a cadence to belong to --
    # but a client that sends the field must not get a schema error.
    vol.Optional("send_spacing_ms"): vol.Any(None, int),
})
@websocket_api.async_response
async def ws_tangle_test_send(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send candidate bytes at the real unit. Nothing is saved.

    This is the press the guarded write is gated on, and it has to
    happen before the write or it proves nothing.

    Answers with ``heard`` the same way ``ws_send_command`` does, and
    for the same reason: the fix flow reuses the TEST button, so a
    result without ``heard`` left that button permanently unable to
    show SENT . HEARD here -- not because nothing was heard, but
    because nobody waited for it. Same future, same
    ``FITTING_HEARD_WAIT_S``, same rule that a send nothing hears is
    still a send: a timeout reports ``heard: false`` and never an
    error. ``emitters`` stays, because the fix flow's own receipts
    already read it.
    """
    if not _coerce_paste(connection, msg):
        return
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    manager: DeviceManager = data["device_manager"]

    import asyncio

    from .wig_fitting import FITTING_HEARD_WAIT_S

    heard_future: asyncio.Future[str | None] = (
        asyncio.get_running_loop().create_future()
    )
    try:
        landed = await manager.async_test_send(
            msg["device_id"], msg["pronto"],
            send_count=msg.get("send_count", 1),
            heard_future=heard_future,
        )
    except KeyError:
        heard_future.cancel()
        connection.send_error(msg["id"], "not_found", "Device not found")
        return
    except RuntimeError as err:
        heard_future.cancel()
        connection.send_error(msg["id"], "send_failed", str(err))
        return

    receiver: str | None = None
    try:
        receiver = await asyncio.wait_for(heard_future, FITTING_HEARD_WAIT_S)
        heard = True
    except (TimeoutError, asyncio.CancelledError):
        heard_future.cancel()
        heard = False
    connection.send_result(msg["id"], {
        "sent": True,
        "heard": heard,
        "receiver": receiver,
        "emitters": sorted(landed),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/listen",
    vol.Required("device_id"): str,
    vol.Optional("target"): str,
    vol.Optional("receiver_entity_id"): str,
})
@websocket_api.async_response
async def ws_tangle_listen(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Arm the Sniffer for captures aimed at a target.

    Rides the same listen path the command editor uses, so a capture
    arrives here exactly as it arrives there, R1 capture notice and
    all. What this adds is CONTEXT: the capture is pre-read against the
    target's own label before the event leaves, so the surface can say
    what it heard in the device's own words without a second round trip.

    CAPTURES, PLURAL. This arm stays open (``keep_listening``) because
    the LISTEN ladder counts mismatches on one arm: hear 18 when 19 was
    asked for, say so, hear it again, say so again, and on the third
    offer USE IT ANYWAY -- the rung that admits our READING may be at
    fault rather than the remote. A single-shot window made that third
    rung unreachable no matter how many times somebody pressed, because
    the second press had nobody listening for it. Found on the bench
    with real hardware.
    """
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import list_tangles, pre_read, project_device, read_lattice

    def _context() -> tuple[Any, Any] | str:
        coordinates = None
        if msg.get("target"):
            row = _resolve_target(list_tangles(device, matrix), msg["target"])
            if row is None:
                return "unknown_target"
            coordinates = row.target.coordinates
        wig, _sources = project_device(device, matrix)
        return read_lattice(matrix, wig), coordinates

    prepared = await hass.async_add_executor_job(_context)
    if isinstance(prepared, str):
        connection.send_error(
            msg["id"], prepared, "That target carries no current finding")
        return
    lattice, coordinates = prepared

    def _decorate(payload: dict[str, Any]) -> None:
        verdict = pre_read(lattice, payload["pronto"], coordinates)
        payload["verdict"] = verdict.as_dict()
        # DECODED MEANS READABLE, and this is the only place that knows
        # the second way to read something. The generic flag underneath
        # is the general protocol classifier, which does not recognise
        # AC protocols at all -- so a byte-perfect ZHLT01 press arrived
        # decoded false and the surface, obeying the flag, called it
        # garbled while the very same event carried a clean field-tier
        # reading of it. Widened here rather than in _arm_listen
        # because the field tier is this caller's knowledge: the
        # command editor and the fitting row have no lattice to read
        # against and their flag is right as it stands.
        payload["decoded"] = bool(payload.get("decoded")) or verdict.readable
        if msg.get("target"):
            payload["target"] = msg["target"]

    await _arm_listen(
        hass, connection, msg, "tangle_capture", "tangle_listen_timeout",
        decorate=_decorate, keep_listening=True,
    )


async def _write_through(
    hass: HomeAssistant, device: IRDevice
) -> dict[str, Any]:
    """Push a finished repair back into the user's wig. C10.

    The ruling (tangles-backend.md section 4, 2026-08-27) is that a
    person who repairs an adopted device does not then have to go and
    save it: the closet copy follows the device on its own, and the
    UI's "Your wig has been updated." is allowed to render only once
    this says it did.

    It invokes the SHIPPED save machinery rather than a second copy of
    it -- the same ``_do_create`` / ``_do_update`` the save dialog
    drives, which is why those two stopped owning the connection. The
    synthetic ``msg`` here is not a pretend websocket message; it is
    the arguments dict those functions have always taken, carrying the
    two things this caller has an opinion about: keep the wig's own
    name, and yes, propose the lattice.

    WHAT IT WILL AND WILL NOT DELETE. A mint stamps ``REPAIR_SUCCESSOR``
    on what it writes, and ``replace`` is set only when the device's
    CURRENT source carries that stamp. So the first repair on an
    adopted device mints beside the contributor's original and leaves
    it standing; every repair after that supersedes the version before
    it. The closet settles at two files -- theirs, and the repaired one
    -- instead of one file per click.

    NEVER RAISES INTO THE REPAIR. The bytes are already on the device
    and on disk by the time this runs; a wig that could not be written
    is a thing to REPORT, not a reason to unwind a good repair. Every
    failure comes back as ``{"written": False, "reason": ...}``.
    """
    from .tangles import REPAIR_SUCCESSOR, WROTE_NOT_ADOPTED

    if not device.source_wig_id:
        return {"written": False, "reason": WROTE_NOT_ADOPTED}

    source_wig, _filename = await hass.async_add_executor_job(
        _resolve_source, hass, device
    )
    if source_wig is None:
        return {"written": False, "reason": "source_missing"}

    # ALWAYS A MINT, never the UPDATE branch, and this is not an
    # oversight. UPDATE edits the source file's text in place and can
    # carry a lattice diff -- which is all the save dialog needs. A
    # repair produces three things beyond changed bytes: a provenance
    # record per cell, any KEEP attestations the person recorded, and
    # a fresh comb receipt over the result. Those exist only in the
    # wig the EXPORTER builds out of the device, so a write-through
    # that took the UPDATE branch would silently drop them, and a KEEP
    # (which changes no bytes at all) would refuse with
    # "nothing_to_update" while the person watched their answer not
    # arrive. Minting rebuilds from the device every time and carries
    # all of it.
    msg: dict[str, Any] = {
        # The wig keeps its OWN name. build_wig_from_device would name
        # the successor after the DEVICE, so a person who renamed the
        # device in Home Assistant would watch their wig quietly get
        # renamed on their next repair.
        "name": source_wig.name or "",
    }
    outcome = await _do_create(
        hass, msg, device, None, None,
        replace=bool((source_wig.extra or {}).get(REPAIR_SUCCESSOR)),
        mark_repair=True,
    )

    if isinstance(outcome, str):
        return {"written": False, "reason": outcome}
    written: dict[str, Any] = {
        "written": True,
        "filename": outcome.get("filename"),
        "wig_id": outcome.get("wig_id"),
    }
    replaced = outcome.get("replaced")
    if replaced:
        written["replaced"] = replaced.get("old_filename")
    return written


def _apply_source(msg: dict[str, Any]) -> str:
    from .tangles import (
        ORIGIN_CAPTURE,
        ORIGIN_DONOR,
        ORIGIN_PASTE,
        ORIGIN_TRIM,
    )

    # An unrecognised origin falls back to paste rather than refusing:
    # the bytes are what matter and the origin is a label on them. Trim
    # joins the list in 0.14.1 B3 so a trimmed repair records what it
    # actually was instead of arriving as somebody else's paste.
    source = msg.get("source") or ORIGIN_PASTE
    return source if source in {
        ORIGIN_DONOR, ORIGIN_CAPTURE, ORIGIN_PASTE, ORIGIN_TRIM,
        "synthesized",
    } else ORIGIN_PASTE


async def _keep_the_override(
    hass: HomeAssistant,
    device: Any,
    matrix: Any,
    row: Any,
    lattice: Any,
    verdict: Any,
    declared: bool,
) -> dict[str, Any] | None:
    """Record the standing answer behind a USE IT ANYWAY. B2, issue 8.

    Only where there is an answer to record. A declared override whose
    bytes still read as the disputed value is a person overruling the
    map, and that has to survive the next listing or the surface asks
    again -- the exact loop the owner reproduced on the practice AC.
    Bytes that read clean after the write record nothing: the finding
    clears on its own arithmetic and an attestation would be claiming a
    dispute that no longer exists.

    Called after the write and before the save, so the digest it keys on
    is the one now on the device and one save carries both.
    """
    if not declared or verdict.matches is not False:
        return None

    from .tangles import attest_override

    record = await hass.async_add_executor_job(
        attest_override, device, matrix, row, lattice
    )
    if record is None:
        return None
    device.tangle_attestations = [
        existing for existing in device.tangle_attestations
        if existing.get("key") != record["key"]
    ]
    device.tangle_attestations.append(record)
    return record


async def _write_matrix_and_signal(
    hass: HomeAssistant, device: IRDevice, matrix: Any
) -> str | None:
    """Persist a repaired lattice and tell everything that holds one.

    The dispatch is not optional. A climate entity loads its matrix once
    and, before the fix flow, was right to: matrix files only changed
    when a device was created. A repair changes one under a live entity,
    and without the signal the unit would go on receiving the bytes the
    repair replaced.
    """
    from .matrix_store import write_matrix

    try:
        await hass.async_add_executor_job(
            write_matrix, hass.config.config_dir, device.id, matrix
        )
    except (OSError, ValueError) as err:
        return str(err)

    _signal_matrix_changed(hass, device.id)
    return None


def _signal_matrix_changed(hass: HomeAssistant, device_id: str) -> None:
    """Tell everything holding a copy of one device's lattice that it
    changed: the matrix listener's index, and every live climate entity.

    Lifted out of ``_write_matrix_and_signal`` unchanged so the thinning
    door sends exactly what a repair sends rather than a second copy of
    it.
    """
    from .matrix_store import SIGNAL_MATRIX_CHANGED

    data = _get_first_entry_data(hass)
    listener = data.get("matrix_listener") if data else None
    if listener is not None:
        # The lattice CHANGED, so every cached index and reading built
        # from it is answering about a file that no longer exists.
        listener.invalidate(device_id)
        # And rebuilt now, for a device some matrix remote is pinned
        # to: its sends read their merged groups from that index, and
        # nothing else rebuilds it while the remote's words and the
        # device's agree. Only for such a device, since on a Pi a large
        # lattice is many seconds of an executor thread.
        store = data.get("store")
        if store is not None and any(
            remote.climate_matrix and device_id in remote.pinned_device_ids
            for remote in store.get_all_trigger_remotes()
        ):
            listener.warm_index(device_id)
    async_dispatcher_send(hass, SIGNAL_MATRIX_CHANGED, device_id)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/apply",
    vol.Required("device_id"): str,
    vol.Required("target"): str,
    vol.Required("pronto"): vol.All(str, vol.Length(max=20000)),
    vol.Required("tested"): bool,
    #: How many times the surface actually fired this row's code. The
    #: evidence behind an air-tested tier, and zero is a perfectly
    #: normal answer: accepting a repair without pressing anything is
    #: allowed, it just does not get to claim the room.
    vol.Optional("sends_fired"): vol.All(int, vol.Range(min=0)),
    vol.Optional("source"): str,
    vol.Optional("detail"): dict,
    vol.Optional("reading_disagreed"): bool,
})
@websocket_api.async_response
async def ws_tangle_apply(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Write one repair, with its record and its undo.

    THE ONLY DOOR through the no-cell-editing wall, and it is narrow on
    purpose: it takes a finding reference, refuses a target that carries
    no current finding, and is not reachable as a general cell editor.

    ``tested`` is required and is RECORDED, never verified. The server
    cannot watch somebody's air conditioner respond; what it can do is
    write down that the claim was made and let the receipt carry it.

    ``reading_disagreed`` is the escalation ladder's third rung. A
    consistent mismatch is evidence about OUR reading rather than about
    the person pressing the button, so the write is allowed -- but only
    when it is declared, and the record then carries what the reading
    said so repeated off-by-ones in one family can accumulate into the
    map-defect report they are.
    """
    if not _coerce_paste(connection, msg):
        return
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .pronto_validator import validate_pronto
    from .tangles import (
        APPLY_BAD_CANDIDATE,
        APPLY_DISAGREEMENT_UNDECLARED,
        APPLY_NO_FINDING,
        APPLY_NOT_TESTED,
        DECLARE_UNREAD,
        build_provenance,
        declaration_needed,
        holders_for_target,
        list_tangles,
        pre_read,
        project_device,
        read_lattice,
        rederive_comb_stamps,
        sweep_comb_stamps_if_retired,
        target_is_gone,
        write_repair,
    )

    if not msg["tested"]:
        connection.send_error(
            msg["id"], APPLY_NOT_TESTED,
            "A repair is committed after a press, not before one",
        )
        return
    if not validate_pronto(msg["pronto"]).valid:
        connection.send_error(
            msg["id"], APPLY_BAD_CANDIDATE, "That is not a usable code")
        return

    def _prepare() -> Any:
        listing = list_tangles(device, matrix)
        row = _resolve_target(listing, msg["target"])
        if row is None:
            return APPLY_NO_FINDING
        wig, _sources = project_device(device, matrix)
        lattice = read_lattice(matrix, wig)
        verdict = pre_read(lattice, msg["pronto"], row.target.coordinates)
        return row, lattice, verdict

    prepared = await hass.async_add_executor_job(_prepare)
    if isinstance(prepared, str):
        connection.send_error(
            msg["id"], prepared,
            "That target carries no current finding",
        )
        return
    row, lattice, verdict = prepared

    declared = bool(msg.get("reading_disagreed"))
    needed = declaration_needed(lattice, row.target, verdict.as_dict())
    if needed is not None and not declared:
        connection.send_error(
            msg["id"], APPLY_DISAGREEMENT_UNDECLARED,
            "The map does not read these bytes at all; say so to apply "
            "anyway" if needed == DECLARE_UNREAD else
            "These bytes read as something else; say so to apply anyway",
        )
        return

    provenance = build_provenance(
        source=_apply_source(msg),
        prior_pronto=row.pronto,
        lattice=lattice,
        row=row,
        tested=True,
        # No tier argument: it derives from the send evidence. This
        # call used to take the default, which was air-tested, so
        # every single apply claimed the room whether or not anybody
        # had pressed anything (ruled a ship-blocker 2026-08-28).
        sends_fired=msg.get("sends_fired", 0),
        detail=msg.get("detail"),
        disagreed=verdict.as_dict() if declared else None,
    )

    manager: DeviceManager = _get_first_entry_data(hass)["device_manager"]
    if row.target.kind == "cell":
        # ONE RESOLVER FOR EVERY TARGET (owner bench 2026-09-23): a
        # cell, or the matrix's own Off / On through a PowerHolder.
        # This door used to search ``matrix.cells`` for the key "off",
        # find nothing, and answer "That cell is gone" -- which is what
        # a person capturing a Fujitsu's power code was told.
        holders = holders_for_target(
            device, matrix, row.target.kind, row.target.key,
            row.target.coordinates,
        )
        if not holders:
            connection.send_error(
                msg["id"], APPLY_NO_FINDING,
                target_is_gone(row.target.kind, row.target.key))
            return
        for holder in holders:
            write_repair(holder, msg["pronto"], provenance)
        # A cell's portholes are copies taken at adopt, and they are
        # what TEST sends, so they move with it; a power code has none.
        portholes = holders[1:]
        failure = await _write_matrix_and_signal(hass, device, matrix)
        if failure is not None:
            connection.send_error(msg["id"], "write_failed", failure)
            return
        attested = await _keep_the_override(
            hass, device, matrix, row, lattice, verdict, declared,
        )
        # AFTER THE ANSWER, NOT BEFORE (owner ruled 2026-08-30). A mark
        # is an unanswered doubt, and a USE IT ANYWAY is an answer. Read
        # the marks before the override is on the device and the listing
        # still shows the row open, so the mark stays on a row nobody is
        # being asked about any more -- and nothing would ever come back
        # to take it off. Nothing here changes bytes, so the digest the
        # attestation keyed on is still the one it was built from.
        rederive_comb_stamps(device, matrix, portholes)
        sweep_comb_stamps_if_retired(device, matrix)
        await manager.async_update_device(device)
    else:
        command = device.get_command(row.target.command_id or "")
        if command is None:
            connection.send_error(
                msg["id"], APPLY_NO_FINDING,
                target_is_gone(row.target.kind, row.target.key))
            return
        write_repair(command, msg["pronto"], provenance)
        attested = await _keep_the_override(
            hass, device, matrix, row, lattice, verdict, declared,
        )
        # After the answer, not before: the same rule as the cell
        # branch above, for the same reason.
        rederive_comb_stamps(device, matrix, [command])
        sweep_comb_stamps_if_retired(device, matrix)
        # Through async_update_device, so the known-command index
        # rebuilds on the new bytes and the entity hooks fire (gotcha 6).
        await manager.async_update_device(device)

    connection.send_result(msg["id"], {
        "applied": True,
        "target": row.id,
        "provenance": provenance,
        "verdict": verdict.as_dict(),
        "attested": attested,
        "wig": await _write_through(hass, device),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/revert",
    vol.Required("device_id"): str,
    vol.Required("target"): str,
})
@websocket_api.async_response
async def ws_tangle_revert(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Put back what a repair replaced. One step, not a history."""
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import (
        APPLY_NOTHING_TO_REVERT,
        TARGET_CELL,
        is_power_key,
        portholes_for,
        read_repair,
        rederive_comb_stamps,
        resolve_holder,
        revert_repair,
    )

    kind, _, key = msg["target"].partition(":")
    manager: DeviceManager = _get_first_entry_data(hass)["device_manager"]

    if kind == TARGET_CELL:
        # The same resolver the apply door uses, so an Off that could be
        # repaired can also be undone (owner bench 2026-09-23).
        holder = resolve_holder(device, matrix, kind, key)
        if holder is None or read_repair(holder) is None:
            connection.send_error(
                msg["id"], APPLY_NOTHING_TO_REVERT,
                "Nothing was repaired here",
            )
            return
        portholes = [] if is_power_key(key) else portholes_for(device, {
            "mode": holder.mode, "fan": holder.fan,
            "swing": holder.swing, "temp": holder.temp,
        })
        record = revert_repair(holder)
        for porthole in portholes:
            revert_repair(porthole)
        # The mark goes back with the bytes: an undo that left the
        # stamp cleared would leave TRIGGER showing on a row that is
        # broken again (issue 16, pointing the other way).
        rederive_comb_stamps(device, matrix, portholes)
        failure = await _write_matrix_and_signal(hass, device, matrix)
        if failure is not None:
            connection.send_error(msg["id"], "write_failed", failure)
            return
        await manager.async_update_device(device)
    else:
        command = device.get_command(key)
        if command is None or read_repair(command) is None:
            connection.send_error(
                msg["id"], APPLY_NOTHING_TO_REVERT,
                "Nothing was repaired here",
            )
            return
        record = revert_repair(command)
        rederive_comb_stamps(device, matrix, [command])
        await manager.async_update_device(device)

    # UNDO writes through too (owner call, 2026-08-27). The old bytes
    # are back on the device; leaving the closet holding the repaired
    # ones would put the wig silently AHEAD of the device it came from,
    # which is the same lie the write-through exists to prevent.
    connection.send_result(
        msg["id"], {"reverted": True, "target": msg["target"],
                    "was": record,
                    "wig": await _write_through(hass, device)})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/plan",
    vol.Required("device_id"): str,
    vol.Required("cluster"): str,
    vol.Optional("witness"): vol.All(str, vol.Length(max=20000)),
    vol.Optional("witness_target"): str,
    vol.Optional("candidates"): dict,
})
@websocket_api.async_response
async def ws_tangle_plan(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """What a run would do, and which cells it wants pressed at.

    Pure. Nothing is written and nothing is armed; this exists so the
    surface can say "we will send 2 test signals" and know which two,
    and so the sample a person is asked to prove is the sample the write
    then records.
    """
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import list_tangles, plan_batch, project_device, read_lattice

    def _plan() -> dict[str, Any]:
        listing = list_tangles(device, matrix)
        wig, _sources = project_device(device, matrix)
        lattice = read_lattice(matrix, wig)
        return plan_batch(
            listing, lattice, msg["cluster"],
            witness=msg.get("witness"),
            witness_target=msg.get("witness_target"),
            supplied=msg.get("candidates"),
        ).as_dict()

    connection.send_result(
        msg["id"], await hass.async_add_executor_job(_plan))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/apply-batch",
    vol.Required("device_id"): str,
    vol.Required("cluster"): str,
    vol.Required("tested"): bool,
    vol.Required("tested_targets"): [str],
    #: Per-row send tallies, keyed by target id. A row the surface
    #: actually fired is air-tested on its own evidence, on top of the
    #: sample the run pressed at.
    vol.Optional("sends_fired"): {str: vol.All(int, vol.Range(min=0))},
    vol.Optional("witness"): vol.All(str, vol.Length(max=20000)),
    vol.Optional("witness_target"): str,
    vol.Optional("candidates"): dict,
    vol.Optional("reading_disagreed"): bool,
})
@websocket_api.async_response
async def ws_tangle_apply_batch(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """One cause, one run: prove a sample on air, then write all of it.

    The precedent is the dimension check, which attests axes rather than
    walking six hundred cells. A run presses at a representative sample
    spanning the card's modes and, on a pass, writes every member in one
    batch -- with each cell's record honest about which tier it got:
    air-tested, or rule-derived by a rule that was air-tested on named
    cells.

    NO PARTIAL BATCHES, EVER. Everything is resolved and read before
    anything moves, and a failure anywhere leaves the lattice
    byte-identical to what it was. That is not only failure handling: on
    a shifted column, applying one cell of a cause at a time leaves the
    repaired cell byte-identical to its still-broken neighbour, so the
    batch is the correct unit of work as well as the safe one.
    """
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import (
        APPLY_DISAGREEMENT_UNDECLARED,
        APPLY_NOT_TESTED,
        BATCH_EMPTY,
        BATCH_SAMPLE_SHORT,
        TARGET_CELL,
        TIER_AIR_TESTED,
        TIER_RULE_DERIVED,
        build_provenance,
        declaration_needed,
        holders_for_target,
        list_tangles,
        plan_batch,
        project_device,
        read_lattice,
        rederive_comb_stamps,
        repair_bytes,
        repair_extras,
        restore_holder,
        sample_covers_modes,
        sweep_comb_stamps_if_retired,
        target_is_gone,
        write_repair,
    )

    if not msg["tested"]:
        connection.send_error(
            msg["id"], APPLY_NOT_TESTED,
            "A run is committed after a press, not before one",
        )
        return

    def _prepare() -> Any:
        listing = list_tangles(device, matrix)
        wig, _sources = project_device(device, matrix)
        lattice = read_lattice(matrix, wig)
        plan = plan_batch(
            listing, lattice, msg["cluster"],
            witness=msg.get("witness"),
            witness_target=msg.get("witness_target"),
            supplied=msg.get("candidates"),
        )
        return listing, lattice, plan

    listing, lattice, plan = await hass.async_add_executor_job(_prepare)
    if plan.refused:
        connection.send_error(
            msg["id"], plan.refused, "There is nothing to apply here")
        return

    rows = {row.id: row for row in listing.rows}
    members = list(plan.candidates)
    tested_targets = [t for t in msg["tested_targets"] if t in plan.candidates]
    if not tested_targets or not sample_covers_modes(
            rows, members, tested_targets):
        connection.send_error(
            msg["id"], BATCH_SAMPLE_SHORT,
            "Every mode this covers has to be proved on air",
        )
        return

    declared = bool(msg.get("reading_disagreed"))
    disagreeing = [
        member for member, candidate in plan.candidates.items()
        if declaration_needed(
            lattice, rows[member].target, candidate["verdict"]) is not None
    ]
    if disagreeing and not declared:
        connection.send_error(
            msg["id"], APPLY_DISAGREEMENT_UNDECLARED,
            "Some of these read as something else, or the map does not "
            "read them at all; say so to apply anyway",
        )
        return

    run = uuid.uuid4().hex
    fired: dict[str, int] = {
        key: max(0, int(value or 0))
        for key, value in (msg.get("sends_fired") or {}).items()
    }
    snapshot: list[tuple[Any, str, dict[str, Any]]] = []
    writes: list[tuple[Any, str, dict[str, Any]]] = []
    for member in members:
        row = rows[member]
        candidate = plan.candidates[member]
        provenance = build_provenance(
            source=candidate["origin"],
            prior_pronto=row.pronto,
            lattice=lattice,
            row=row,
            tested=True,
            sends_fired=fired.get(member, 0),
            # The batch keeps its two tiers. What changes is that a row
            # the surface actually fired earns air-tested on its own
            # evidence too, instead of only by being in the sample.
            tier=(TIER_AIR_TESTED
                  if member in tested_targets or fired.get(member, 0)
                  else TIER_RULE_DERIVED),
            run=run,
            tested_keys=[rows[t].target.key for t in tested_targets],
            detail={k: v for k, v in candidate.items()
                    if k in ("donor", "sibling", "witness_digest")},
            disagreed=(candidate["verdict"] if declared
                       and member in disagreeing else None),
        )
        # THE SHARED RESOLVER, so a run that includes a power row
        # writes the matrix's Off or On rather than hunting for a cell
        # by that name (owner bench 2026-09-23).
        key = (
            row.target.key if row.target.kind == TARGET_CELL
            else (row.target.command_id or "")
        )
        holders = holders_for_target(
            device, matrix, row.target.kind, key, row.target.coordinates,
        )
        if not holders:
            connection.send_error(
                msg["id"], BATCH_EMPTY,
                f"{target_is_gone(row.target.kind, key)}, so this run "
                "cannot be applied")
            return
        for each in holders:
            snapshot.append(
                (each, repair_bytes(each), dict(repair_extras(each))))
            writes.append((each, candidate["pronto"], provenance))

    # Resolved, read and validated. Only now does anything move.
    for holder, pronto, provenance in writes:
        write_repair(holder, pronto, provenance)
    # ONCE, after every write in the run (issue 16). Per row it would
    # comb the device N times and read each repair against a lattice
    # the rest of the run had not landed in yet.
    rederive_comb_stamps(device, matrix, [holder for holder, _, _ in writes])
    sweep_comb_stamps_if_retired(device, matrix)

    if matrix is not None:
        failure = await _write_matrix_and_signal(hass, device, matrix)
        if failure is not None:
            for holder, pronto, extras in snapshot:
                restore_holder(holder, pronto, extras)
            connection.send_error(msg["id"], "write_failed", failure)
            return

    manager: DeviceManager = _get_first_entry_data(hass)["device_manager"]
    await manager.async_update_device(device)
    connection.send_result(msg["id"], {
        "applied": len(members),
        "run": run,
        "cluster": msg["cluster"],
        "air_tested": sorted(tested_targets),
        "declined": plan.declined,
        "wig": await _write_through(hass, device),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/revert-run",
    vol.Required("device_id"): str,
    vol.Required("run"): str,
})
@websocket_api.async_response
async def ws_tangle_revert_run(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Undo a whole run. One APPLY is one undo."""
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import (
        APPLY_NOTHING_TO_REVERT,
        read_repair,
        record_holders,
        rederive_comb_stamps,
        revert_repair,
    )

    # Cells, commands AND the two power codes: a power repair's record
    # lives on the matrix, so a run that touched one was invisible to
    # this undo before (owner bench 2026-09-23).
    holders = [
        holder for holder in record_holders(device, matrix)
        if (read_repair(holder) or {}).get("run") == msg["run"]
    ]
    if not holders:
        connection.send_error(
            msg["id"], APPLY_NOTHING_TO_REVERT, "No such run on this device")
        return
    for holder in holders:
        revert_repair(holder)
    # The undo has to move the stamp back too. A revert restores the
    # bytes the comb doubted; leaving the mark cleared would leave
    # TRIGGER showing on a row that is broken again, which is the same
    # lie as issue 16 pointing the other way.
    rederive_comb_stamps(device, matrix, holders)

    if matrix is not None:
        failure = await _write_matrix_and_signal(hass, device, matrix)
        if failure is not None:
            connection.send_error(msg["id"], "write_failed", failure)
            return
    manager: DeviceManager = _get_first_entry_data(hass)["device_manager"]
    await manager.async_update_device(device)
    connection.send_result(
        msg["id"], {"reverted": len(holders), "run": msg["run"],
                    "wig": await _write_through(hass, device)})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/device/tangle/keep",
    vol.Required("device_id"): str,
    # One target, or several answered together (issue 23). Exclusive
    # rather than a list-only rewrite: every existing caller sends one
    # target and keeps working unchanged, which is the same shape
    # ws_wig_signals already uses for its two source keys.
    vol.Exclusive("target", "keep_target"): str,
    vol.Exclusive("targets", "keep_target"): vol.All(
        [str], vol.Length(min=1, max=8)
    ),
    vol.Required("tested"): bool,
    vol.Optional("note"): vol.All(str, vol.Length(max=500)),
})
@websocket_api.async_response
async def ws_tangle_keep(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The other outcome: looked at it, it works, keep it.

    A finding is a doubt about bytes, and a person with the hardware in
    front of them can answer it. This records that answer -- the target,
    the exact bytes it is about, the classes it answers, the map version
    that raised them, and the same tested assertion the write requires.

    Nothing is deleted. The finding stands in the receipt and the wig
    carries both the math and the human's answer, because the record of
    a disagreement is worth keeping long after somebody settled it.
    What changes is the SURFACE: the row leaves the work list, the
    command behind it drops its mark and gets its TRIGGER back, and
    re-combing stays quiet about it for exactly as long as the bytes
    and the map hold still. Move either one and the attestation stops
    matching, the row returns, and the mark comes back on its own.

    SEVERAL AT ONCE (issue 23). A duplicate pair is one decision about
    two rows: KEEP BOTH means both of these are wanted. Answering them
    one at a time would write two records in two saves and mint two
    successor wigs for a single human answer, so the endpoint takes
    ``targets`` and settles them together -- one save, one write
    through, one supersession. Every row is resolved and every
    attestation built before anything is stored, so a target that has
    no current finding refuses the whole call rather than leaving half
    a pair answered.
    """
    device, matrix = await _device_and_matrix(hass, msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "Device not found")
        return

    from .tangles import (
        KEEP_NO_FINDING,
        KEEP_NOT_TESTED,
        build_attestation,
        holders_for_rows,
        list_tangles,
        project_device,
        read_lattice,
        rederive_comb_stamps,
    )

    if not msg["tested"]:
        connection.send_error(
            msg["id"], KEEP_NOT_TESTED,
            "Keeping a code means having tried it",
        )
        return

    targets = msg.get("targets") or (
        [msg["target"]] if msg.get("target") else []
    )
    if not targets:
        connection.send_error(
            msg["id"], KEEP_NO_FINDING, "Nothing was named to keep")
        return

    def _prepare() -> Any:
        listing = list_tangles(device, matrix)
        rows = []
        for target in targets:
            row = _resolve_target(listing, target)
            if row is None:
                return KEEP_NO_FINDING
            rows.append(row)
        wig, _sources = project_device(device, matrix)
        return rows, read_lattice(matrix, wig)

    prepared = await hass.async_add_executor_job(_prepare)
    if isinstance(prepared, str):
        connection.send_error(
            msg["id"], prepared, "That target carries no current finding")
        return
    rows, lattice = prepared

    records = [
        build_attestation(row, lattice, note=msg.get("note"))
        for row in rows
    ]
    keys = {record["key"] for record in records}
    device.tangle_attestations = [
        existing for existing in device.tangle_attestations
        if existing.get("key") not in keys
    ]
    device.tangle_attestations.extend(records)
    row = rows[0]
    record = records[0]
    # AN ANSWER SETTLES ITS OWN ROW AT ONCE (owner ruled 2026-08-30).
    #
    # A mark is an unanswered doubt, so storing the answer is the
    # moment the doubt stops. Re-read the commands behind the rows
    # just answered, against the listing as it stands now: those rows
    # have moved to ``attested``, so the marks come off and TRIGGER
    # comes back. The device does not have to come all the way clean
    # for that to be true of the rows it does answer.
    #
    # And when it DOES come clean, an answer was the last thing it was
    # waiting on: that is the retire moment, and every command is
    # re-read on the same terms the apply paths sweep on, so the
    # untouched twin releases here too.
    settled = list_tangles(device, matrix)
    rederive_comb_stamps(
        device,
        matrix,
        list(device.commands)
        if not settled.rows
        else holders_for_rows(device, rows),
        listing=settled,
    )
    manager: DeviceManager = _get_first_entry_data(hass)["device_manager"]
    await manager.async_update_device(device)
    # KEEP is a DECIDE outcome and it changes what the wig SAYS, even
    # though it changes no bytes: the attestation rides out in the
    # receipt beside the finding it answers. So it writes through on
    # the same terms as a repair.
    connection.send_result(
        msg["id"], {"attested": True, "target": row.id, "record": record,
                    "targets": [r.id for r in rows], "records": records,
                    "wig": await _write_through(hass, device)})


# --- Paired rolling remotes (rf_pairing) -----------------------------------


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{WS_PREFIX}/rolling/pairs"})
@websocket_api.async_response
async def ws_rolling_pairs(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The paired rolling remotes, for their cards. Never a counter."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    pairs = data["signal_monitor"].rolling_pairs
    connection.send_result(msg["id"], {"pairs": [p.to_dict() for p in pairs.all()]})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rolling/pair/clear",
    vol.Required("family"): str,
    vol.Required("remote"): str,
})
@websocket_api.async_response
async def ws_rolling_pair_clear(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Clear a paired remote's refused count and time."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    pairs = data["signal_monitor"].rolling_pairs
    if not pairs.clear_refused(msg["family"], msg["remote"]):
        connection.send_error(msg["id"], "not_found", "That remote is not paired")
        return
    connection.send_result(msg["id"], {"cleared": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rolling/pair/forget",
    vol.Required("family"): str,
    vol.Required("remote"): str,
})
@websocket_api.async_response
async def ws_rolling_pair_forget(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Forget a paired remote: its presses are judged as before pairing."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    pairs = data["signal_monitor"].rolling_pairs
    if not pairs.forget(msg["family"], msg["remote"]):
        connection.send_error(msg["id"], "not_found", "That remote is not paired")
        return
    connection.send_result(msg["id"], {"forgotten": True})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rolling/learn/start",
    vol.Optional("name"): str,
    vol.Inclusive("family", "remote"): str,
    vol.Inclusive("remote", "remote"): str,
    vol.Optional("receiver"): str,
})
@websocket_api.async_response
async def ws_rolling_learn_start(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Start a Learn: the panel then asks for its status until it ends.

    With ``family`` and ``remote``, only that remote is learned (Learn
    again on an existing remote's settings). With ``receiver``, only
    presses that receiver hears are taken.
    """
    from .const import PAIR_LEARN_S

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    monitor = data["signal_monitor"]
    pairs = monitor.rolling_pairs
    family, remote = msg.get("family"), msg.get("remote")
    from .rf_pairing import PAIRABLE

    if family is not None and family not in PAIRABLE:
        # A KeeLoq remote's counter can't be read, so it can't be synced.
        connection.send_error(
            msg["id"], "not_syncable", f"A {family} remote can't be synced"
        )
        return
    seeds = None
    if family and remote:
        # From a remote's card: a press HAIR heard from it lately is the
        # first of the two, so one more press pairs it.
        from .rf_family import rolling_address

        seeds = monitor.rolling_seeds(family, rolling_address(family, remote))
    session = pairs.learn_start(
        time.monotonic(), name=msg.get("name"),
        family=family, remote=remote,
        receiver=msg.get("receiver"), seeds=seeds,
    )
    connection.send_result(
        msg["id"],
        {"session_id": session.id, "timeout_s": PAIR_LEARN_S, "wants": session.wants},
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rolling/learn/status",
    vol.Required("session_id"): str,
})
@websocket_api.async_response
async def ws_rolling_learn_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Where a Learn stands: waiting, one press, paired or timed out."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    pairs = data["signal_monitor"].rolling_pairs
    now = time.monotonic()
    session = pairs.learn_status(msg["session_id"], now)
    if session is None:
        connection.send_error(msg["id"], "not_found", "No such Learn")
        return
    result = session.to_dict(now)
    # The learned remote's Sniffer card: the Add dialog makes a Remote
    # from it.
    result["card_id"] = (
        data["signal_monitor"].rolling_card_id(
            session.pairing.family, session.pairing.remote
        )
        if session.pairing is not None else None
    )
    connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rolling/learn/cancel",
    vol.Required("session_id"): str,
})
@websocket_api.async_response
async def ws_rolling_learn_cancel(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    pairs = data["signal_monitor"].rolling_pairs
    connection.send_result(msg["id"], {"cancelled": pairs.learn_cancel(msg["session_id"])})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rolling/remote_info",
    vol.Required("trigger_remote_id"): str,
})
@websocket_api.async_response
async def ws_rolling_remote_info(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The rolling remotes among a Remote's triggers, each with its
    pairing (or None), for the Pairing card in the Remote's settings."""
    from .rf_family import FAMILIES
    from .rf_pairing import PAIRABLE

    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    store = data["store"]
    if store.get_trigger_remote(msg["trigger_remote_id"]) is None:
        connection.send_error(msg["id"], "not_found", "Remote not found")
        return
    monitor = data["signal_monitor"]
    pairs = monitor.rolling_pairs
    from .rf_family import rolling_address

    seen: list[tuple[str, str]] = []
    for trigger in store.get_triggers_for_remote(msg["trigger_remote_id"]):
        parts = (trigger.decoded_fingerprint or "").split(":")
        if len(parts) != 4 or parts[0] != "RF" or parts[1] not in PAIRABLE:
            continue
        # One entry per remote: its channels share one pairing.
        key = (parts[1], rolling_address(parts[1], parts[2]))
        if key not in seen:
            seen.append(key)
    remotes = []
    for family, remote in seen:
        spec = FAMILIES.get(family)
        pairing = pairs.get(family, remote)
        remotes.append({
            "family": family,
            "family_name": spec.name if spec is not None else family,
            "remote": remote,
            "pairing": pairing.to_dict() if pairing is not None else None,
            "heard_by": monitor.rolling_heard_by(family, remote),
        })
    connection.send_result(msg["id"], {"remotes": remotes})


# --- Recognize Remote (rf_recognize) ----------------------------------------


def _recognize_state(monitor: Any, card_id: str) -> dict[str, Any] | None:
    """A card's Recognize Remote state, or None when the monitor has no
    sessions to ask."""
    recognizer = getattr(monitor, "recognize", None)
    if recognizer is None:
        return None
    try:
        state = recognizer.state(card_id)
    except Exception:  # a summary must never fail for its session line
        _LOGGER.debug("Recognize Remote state failed", exc_info=True)
        return None
    return state if isinstance(state, dict) else None


_RECOGNIZE_MESSAGES = {
    "not_found": "Unknown device not found",
    "not_marked": "Only a card whose every press is different can recognize its buttons",
    "busy": "This card is already recognizing its buttons",
    "already_recognized": "This remote's buttons are already recognized.",
    "not_active": "No Recognize Remote on this card",
    "not_now": "Finish the button being pressed first",
}


def _recognizer(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg_id: int,
) -> Any | None:
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg_id, "not_configured", "HAIR not configured")
        return None
    return data["signal_monitor"].recognize


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/recognize/start",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_rf_recognize_start(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Start Recognize Remote on a card whose every press is different."""
    recognizer = _recognizer(hass, connection, msg["id"])
    if recognizer is None:
        return
    refused = recognizer.start(msg["device_id"])
    if refused is not None:
        connection.send_error(msg["id"], refused, _RECOGNIZE_MESSAGES[refused])
        return
    connection.send_result(msg["id"], recognizer.state(msg["device_id"]))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/recognize/next",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_rf_recognize_next(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """No more buttons: round 1's list ends and round 2 begins."""
    recognizer = _recognizer(hass, connection, msg["id"])
    if recognizer is None:
        return
    refused = recognizer.no_more_buttons(msg["device_id"])
    if refused is not None:
        connection.send_error(msg["id"], refused, _RECOGNIZE_MESSAGES[refused])
        return
    connection.send_result(msg["id"], recognizer.state(msg["device_id"]))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/recognize/cancel",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_rf_recognize_cancel(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """End a session with no change to the card."""
    recognizer = _recognizer(hass, connection, msg["id"])
    if recognizer is None:
        return
    connection.send_result(
        msg["id"], {"cancelled": recognizer.cancel(msg["device_id"])}
    )


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/recognize/state",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_rf_recognize_state(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Where a card's session stands, and its last result."""
    recognizer = _recognizer(hass, connection, msg["id"])
    if recognizer is None:
        return
    connection.send_result(msg["id"], recognizer.state(msg["device_id"]))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): f"{WS_PREFIX}/rf/notice/dismiss",
    vol.Required("device_id"): str,
})
@websocket_api.async_response
async def ws_rf_notice_dismiss(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Close a card's "every press is different" line. Nothing else
    changes."""
    data = _get_first_entry_data(hass)
    if data is None:
        connection.send_error(msg["id"], "not_configured", "HAIR not configured")
        return
    if not data["signal_store"].set_notice_dismissed(msg["device_id"]):
        connection.send_error(msg["id"], "not_found", _RECOGNIZE_MESSAGES["not_found"])
        return
    connection.send_result(msg["id"], {"dismissed": True})
