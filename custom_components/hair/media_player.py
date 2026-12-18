"""Media player entity platform for HAIR."""
from __future__ import annotations

import contextlib
import logging
from typing import Any

from homeassistant.components.media_player import (
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .after_off import async_after_off
from .const import DOMAIN, DeviceType
from .models import EntityConfig, IRDevice
from .power_monitor import SIGNAL_POWER_VERDICT, PowerVerdict
from .remote_state import RemoteStateMixin, register_remote_platform
from .send_follow import follows, mapped_keys, one_of, power_after, toggle_already_there
from .send_signal import ORIGIN_ENTITY, SIGNAL_DEVICE_SENT, DeviceSent

_LOGGER = logging.getLogger(__name__)

#: The stored states that mean the set was on. Playback itself is not
#: restored (HAIR cannot know it still holds), only that it was on.
# The stored states that restore as ON. These are MediaPlayerState's
# string values (a StrEnum, so a stored state compares equal to them).
_RESTORES_ON = frozenset({STATE_ON, "playing", "paused", "idle", "buffering"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    device_manager = data["device_manager"]
    factory = data["entity_factory"]

    entities: dict[str, HAIRMediaPlayerEntity] = {}

    @callback
    def _on_add(device: IRDevice) -> None:
        if device.device_type != DeviceType.MEDIA_PLAYER:
            return
        if device.id in entities:
            return
        entity = HAIRMediaPlayerEntity(device, device_manager)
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
        "media_player",
        on_add=_on_add,
        on_remove=_on_remove,
        on_update=_on_update,
    )
    factory.register_platform("media_player", async_add_entities)
    # A typed Remote's own media player (heard state, round 2a).
    register_remote_platform(
        hass, entry.entry_id, "media_player", async_add_entities, HAIRRemoteMediaPlayerEntity
    )

    for device in device_manager.get_all_devices():
        _on_add(device)


class HAIRMediaPlayerEntity(RestoreEntity, MediaPlayerEntity):
    """IR-controlled media player."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_assumed_state = True

    def __init__(self, device: IRDevice, device_manager) -> None:
        self._device = device
        self._manager = device_manager
        self._attr_unique_id = f"hair_{device.id}_media_player"
        self._attr_name = None
        self._init_state()
        # Power monitoring (Device Settings, 0.9.8). None until
        # async_added_to_hass connects; None again after removal.
        self._power_verdict_unsub: CALLBACK_TYPE | None = None
        # What HAIR sends from anywhere else (heard state, round 1).
        self._device_sent_unsub: CALLBACK_TYPE | None = None

    def _init_state(self) -> None:
        """The assumed state before any restore or press."""
        self._state = MediaPlayerState.OFF
        self._volume_level = 0.5
        self._is_muted = False
        # The input HAIR last sent, by its command's name (GH #377).
        self._source: str | None = None

    @property
    def _entity_config(self) -> EntityConfig:
        """Where this entity reads its mapping and settings (round 2a).

        A typed Remote's entity subclasses this class and answers with
        the Remote's own config (``remote_state.RemoteStateMixin``).
        """
        return self._device.entity_config

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self._device.id)},
            "name": self._device.name,
            "manufacturer": self._device.manufacturer or "HAIR",
            "model": self._device.model or "Media Player",
        }

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = MediaPlayerEntityFeature(0)
        mapping = self._entity_config.command_mapping

        if "turn_on" in mapping or "power_toggle" in mapping:
            features |= MediaPlayerEntityFeature.TURN_ON
        if "turn_off" in mapping or "power_toggle" in mapping:
            features |= MediaPlayerEntityFeature.TURN_OFF
        if "volume_up" in mapping or "volume_down" in mapping:
            features |= MediaPlayerEntityFeature.VOLUME_STEP
        if "mute" in mapping:
            features |= MediaPlayerEntityFeature.VOLUME_MUTE
        # The input picker comes from the named inputs alone (GH #377).
        # ``select_source`` is the one button that steps to the next
        # input: it gives no list, so it gives no picker.
        if self._input_names():
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
        # One Play/Pause button gives the card both controls.
        if "play" in mapping or "play_pause" in mapping:
            features |= MediaPlayerEntityFeature.PLAY
        if "pause" in mapping or "play_pause" in mapping:
            features |= MediaPlayerEntityFeature.PAUSE
        if "stop" in mapping:
            features |= MediaPlayerEntityFeature.STOP
        # Channel Up and Down stand in for Next and Previous on a set
        # that has no track buttons, as Home Assistant's TV integrations
        # do.
        if "next" in mapping or "channel_up" in mapping:
            features |= MediaPlayerEntityFeature.NEXT_TRACK
        if "previous" in mapping or "channel_down" in mapping:
            features |= MediaPlayerEntityFeature.PREVIOUS_TRACK

        return features

    @property
    def state(self) -> MediaPlayerState:
        return self._state

    @property
    def volume_level(self) -> float | None:
        return self._volume_level

    def _input_names(self) -> list[str]:
        """The named inputs (GH #377): the commands mapped to Named
        Input, kept in the ``starred`` list, in the device's own command
        order. A Remote has no commands of its own, so none."""
        starred = {name.casefold() for name in self._entity_config.starred}
        if not starred:
            return []
        commands = getattr(self._device, "commands", None) or []
        return [c.name for c in commands if c.name.casefold() in starred]

    @property
    def source_list(self) -> list[str] | None:
        return self._input_names() or None

    @property
    def source(self) -> str | None:
        """The input HAIR last sent. IR does not confirm the switch, so
        this is what was sent, not what the set reports."""
        if self._source is None:
            return None
        wanted = self._source.casefold()
        for name in self._input_names():
            if name.casefold() == wanted:
                return name
        return None

    async def async_select_source(self, source: str) -> None:
        wanted = source.casefold()
        command = next(
            (
                c for c in self._device.commands
                if c.name in self._input_names() and c.name.casefold() == wanted
            ),
            None,
        )
        if command is None:
            raise ServiceValidationError(
                f"{self._device.name} has no input named {source}"
            )
        await self._manager.async_send_command(
            self._device.id, command.id, origin=ORIGIN_ENTITY
        )
        self._source = command.name
        self.async_write_ha_state()

    @property
    def is_volume_muted(self) -> bool | None:
        return self._is_muted

    async def async_added_to_hass(self) -> None:
        await self._async_restore_state()
        self._power_verdict_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_POWER_VERDICT, self._handle_power_verdict
        )
        # The entity follows what HAIR sends, as climate has since GH
        # #105: a button entity, remote.send_command, a panel send or a
        # pinned Remote's retransmit. Layered UNDER the power verdict
        # above: a send is belief, the plug is evidence.
        self._device_sent_unsub = async_dispatcher_connect(
            self.hass, SIGNAL_DEVICE_SENT, self._handle_device_sent
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._power_verdict_unsub is not None:
            self._power_verdict_unsub()
            self._power_verdict_unsub = None
        if self._device_sent_unsub is not None:
            self._device_sent_unsub()
            self._device_sent_unsub = None

    async def _async_restore_state(self) -> None:
        """Reboot survival (Device Settings, 0.9.8). Seeds assumed
        state from the entity's state before this restart -- the power
        monitor's STARTUP SEED (power_monitor.py, commit 2) corrects it
        immediately after if a sensor is configured, so restore only
        has to get close.

        PLAYBACK STATE STAYS CLAMPED to plain ON/OFF, like the verdict
        handler: HAIR has no way to know whether a restored PLAYING/
        PAUSED/IDLE state still holds, so it isn't restored. But every
        one of those says the set was ON, so it restores as ON (owner
        ruling 2026-10-21, heard state round 1). Before, only a literal
        "on" did, and once sends moved the entity into PLAYING or
        PAUSED, a restart turned a playing TV "off". Off, standby,
        unknown and unavailable restore as OFF, as before.

        VOLUME AND MUTE ADDED 2026-08-23 (state-restore-audit.md, GH
        #115). They were dropped by the same 0.9.8 scoping rule that
        caught fan's percentage -- "on/off platforms restore is_on" --
        without a comment naming it here.

        The reasoning is not the same as playback's, which is why they
        move and playback does not. A stepped IR volume is a guess
        either way, but 0.5 is a WORSE guess than the last value this
        entity actually held: the default is a number nobody chose,
        while the stored one is at least where the user left it. Mute
        is worse still -- flipping silently to false across a restart
        is the kind of thing that gets blamed on the TV.

        Same type tolerance as fan: a missing, None or unconvertible
        value falls back to __init__'s default rather than raising, so
        a pre-fix stored state behaves exactly as it does today.
        """
        last_state = await self.async_get_last_state()
        if last_state is None:
            return
        self._state = (
            MediaPlayerState.ON
            if last_state.state in _RESTORES_ON
            else MediaPlayerState.OFF
        )

        volume = last_state.attributes.get(ATTR_MEDIA_VOLUME_LEVEL)
        if volume is not None:
            with contextlib.suppress(TypeError, ValueError):
                self._volume_level = max(0.0, min(1.0, float(volume)))

        muted = last_state.attributes.get(ATTR_MEDIA_VOLUME_MUTED)
        if muted is not None:
            self._is_muted = bool(muted)

        source = last_state.attributes.get("source")
        if isinstance(source, str):
            self._source = source

    @callback
    def _handle_power_verdict(self, device_id: str, verdict: PowerVerdict) -> None:
        """Apply a power_monitor.py verdict to assumed state.

        Bookkeeping only -- NEVER sends IR. Lands on the plain ON/OFF
        states (design doc: "media_player: on"), not a guess at
        playing/paused -- HAIR has no way to know what the physical
        remote resumed.
        """
        if device_id != self._device.id:
            return
        self._apply_power_verdict(verdict)

    @callback
    def _apply_power_verdict(self, verdict: PowerVerdict) -> None:
        """The verdict's effect, shared by a Device's entity and a
        typed Remote's (``remote_state.RemoteStateMixin``)."""
        self._state = MediaPlayerState.ON if verdict == "on" else MediaPlayerState.OFF
        self.async_write_ha_state()

    @callback
    def _handle_device_sent(self, sent: DeviceSent) -> None:
        """Follow a landed send from anywhere in HAIR but this entity.

        Lands where this entity's own setter for the same key would
        have: on, off, a 0.05 volume step, mute flipped, PLAYING,
        PAUSED or IDLE. Rules for a command mapped to several keys are
        in ``send_follow``.
        """
        if sent.device_id != self._device.id or not follows(sent):
            return
        if sent.starred and self._input_names():
            # A named input went out (GH #377). Found by the command's
            # current name, so a rename since the send still lands.
            command = (
                self._device.get_command(sent.command_id) if sent.command_id else None
            )
            self._source = command.name if command is not None else sent.command_name
            self.async_write_ha_state()
            return
        keys = mapped_keys(self._device, sent)
        if "select_source" in keys and self._source is not None:
            # The button that steps to the next input: which one is now
            # on is unknown.
            self._source = None
            self.async_write_ha_state()
        if keys:
            self._apply_keys(keys)

    @callback
    def _apply_keys(self, keys: frozenset[str]) -> None:
        """Apply the keys one command carries, and write if anything moved.

        Shared by a Device's sends and a typed Remote's presses.
        """
        before = (self._state, self._volume_level, self._is_muted)
        power = power_after(keys, self._state != MediaPlayerState.OFF)
        if power is not None:
            self._state = MediaPlayerState.ON if power else MediaPlayerState.OFF
        if self._state != MediaPlayerState.OFF:
            if "play_pause" in keys or (
                "play" in keys and "pause" in keys and "stop" not in keys
            ):
                # One Play/Pause button.
                self._state = (
                    MediaPlayerState.PAUSED
                    if self._state == MediaPlayerState.PLAYING
                    else MediaPlayerState.PLAYING
                )
            else:
                playback = one_of(keys, "play", "pause", "stop")
                if playback is not None:
                    self._state = {
                        "play": MediaPlayerState.PLAYING,
                        "pause": MediaPlayerState.PAUSED,
                        "stop": MediaPlayerState.IDLE,
                    }[playback]
        step = one_of(keys, "volume_up", "volume_down")
        if step is not None and self._volume_level is not None:
            delta = 0.05 if step == "volume_up" else -0.05
            self._volume_level = max(0.0, min(1.0, self._volume_level + delta))
        if "mute" in keys:
            self._is_muted = not self._is_muted
        if (self._state, self._volume_level, self._is_muted) != before:
            self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        # A toggle sent to a device already believed in the wanted state
        # would flip it the wrong way (GH #229 point 1); a discrete code
        # always sends.
        if not self._toggle_already_there(("turn_on", "power_toggle"), True):
            await self._send("turn_on", "power_toggle")
        self._state = MediaPlayerState.ON
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        sent = False
        if not self._toggle_already_there(("turn_off", "power_toggle"), False):
            sent = await self._send("turn_off", "power_toggle")
        self._state = MediaPlayerState.OFF
        self.async_write_ha_state()
        if sent:
            await self._after_off()

    def _toggle_already_there(self, keys: tuple[str, ...], want_on: bool) -> bool:
        """Would the power press for ``keys`` toggle the wrong way?"""
        return toggle_already_there(
            self._device, self._entity_config.command_mapping, keys,
            self._state != MediaPlayerState.OFF, want_on,
        )

    async def async_volume_up(self) -> None:
        await self._send("volume_up")
        if self._volume_level is not None:
            self._volume_level = min(1.0, self._volume_level + 0.05)
        self.async_write_ha_state()

    async def async_volume_down(self) -> None:
        await self._send("volume_down")
        if self._volume_level is not None:
            self._volume_level = max(0.0, self._volume_level - 0.05)
        self.async_write_ha_state()

    async def async_mute_volume(self, mute: bool) -> None:
        # Mute is a toggle: sent only when the set is not already where
        # it is asked to be, or it would undo itself.
        if mute != self._is_muted:
            await self._send("mute")
        self._is_muted = mute
        self.async_write_ha_state()

    def _mapped(self, key: str) -> bool:
        return bool(self._entity_config.command_mapping.get(key))

    async def async_media_play(self) -> None:
        # A Play/Pause button stands in for Play, sent only when not
        # already playing, or it would pause.
        if self._mapped("play") or not self._mapped("play_pause"):
            await self._send("play")
        elif self._state != MediaPlayerState.PLAYING:
            await self._send("play_pause")
        self._state = MediaPlayerState.PLAYING
        self.async_write_ha_state()

    async def async_media_pause(self) -> None:
        if self._mapped("pause") or not self._mapped("play_pause"):
            await self._send("pause")
        elif self._state == MediaPlayerState.PLAYING:
            await self._send("play_pause")
        self._state = MediaPlayerState.PAUSED
        self.async_write_ha_state()

    async def async_media_play_pause(self) -> None:
        """One press of Play/Pause: the state flips. Without that
        button, Play or Pause by the state, as Home Assistant does."""
        playing = self._state == MediaPlayerState.PLAYING
        if not self._mapped("play_pause"):
            if playing:
                await self.async_media_pause()
            else:
                await self.async_media_play()
            return
        await self._send("play_pause")
        self._state = MediaPlayerState.PAUSED if playing else MediaPlayerState.PLAYING
        self.async_write_ha_state()

    async def async_media_next_track(self) -> None:
        await self._send("next", "channel_up")

    async def async_media_previous_track(self) -> None:
        await self._send("previous", "channel_down")

    async def async_media_stop(self) -> None:
        await self._send("stop")
        self._state = MediaPlayerState.IDLE
        self.async_write_ha_state()

    @callback
    def update_device(self, device: IRDevice) -> None:
        self._device = device
        if self.hass is None:
            # Race: entity instantiated and tracked in the platform's local
            # dict but not yet registered with HA via async_add_entities.
            # The state from __init__ is correct; HA writes it once the
            # registration coroutine completes.
            return
        self.async_write_ha_state()

    async def _after_off(self, **kwargs: Any) -> None:
        """The after-off command, once this entity's own Off went out
        (``after_off.async_after_off``). A typed Remote's entity
        overrides it to send nothing (``RemoteStateMixin``)."""
        await async_after_off(self._manager, self._device, **kwargs)

    async def _send(self, *feature_keys: str) -> bool:
        mapping = self._entity_config.command_mapping
        for key in feature_keys:
            command_name = mapping.get(key)
            if command_name is None:
                continue
            command = self._device.get_command_by_name(command_name)
            if command is not None:
                # ORIGIN_ENTITY: the setter writes its own state, so the
                # send-follow handler above must skip this send, or a
                # power_toggle would turn the TV on and straight off.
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


class HAIRRemoteMediaPlayerEntity(RemoteStateMixin, HAIRMediaPlayerEntity):
    """A typed Remote's media player (heard state, round 2a).

    Every state rule, setter, feature and restore is HAIRMediaPlayerEntity's; the
    mixin makes it read the Remote's own mapping, follow the Remote's
    own presses, and send nothing.
    """

    _remote_platform = "media_player"
