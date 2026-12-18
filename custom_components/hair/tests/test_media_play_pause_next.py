"""Play/Pause, Next and Previous on a media player.

- Play/Pause is one button that both plays and pauses. Mapped, it gives
  the card its play and pause controls and Home Assistant's
  ``media_play_pause``, and the state flips with each press.
- Next and Previous drive Home Assistant's next and previous track. A
  TV with no Next and Previous buttons uses Channel Up and Down for
  them, as Home Assistant's own TV integrations do.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.media_player import (
    MediaPlayerEntityFeature,
    MediaPlayerState,
)

from custom_components.hair.command_templates import ACTION_ICONS, ACTION_OPTIONS
from custom_components.hair.const import CommandCategory, CommandSource, DeviceType
from custom_components.hair.device_manager import AUTO_MAP_RULES, auto_map_feature
from custom_components.hair.media_player import HAIRMediaPlayerEntity
from custom_components.hair.models import EntityConfig, IRCommand, IRDevice
from custom_components.hair.remote_state import REMOTE_TRACKED_KEYS
from custom_components.hair.send_signal import DeviceSent

F = MediaPlayerEntityFeature


def _device(names, mapping):
    commands = [
        IRCommand(
            id=f"c{i}", name=name, category=CommandCategory.CUSTOM,
            source=CommandSource.CAPTURED, protocol="NEC", code="0x1234",
        )
        for i, name in enumerate(names)
    ]
    return IRDevice(
        id="dev-1", name="Player", device_type=DeviceType.MEDIA_PLAYER,
        emitter_entity_ids=["infrared.blaster"], commands=commands,
        entity_config=EntityConfig(command_mapping=dict(mapping)),
    )


def _player(device, state=MediaPlayerState.ON):
    manager = MagicMock()
    manager.async_send_command = AsyncMock()
    entity = HAIRMediaPlayerEntity(device, manager)
    entity.async_write_ha_state = MagicMock()
    entity.hass = MagicMock()
    entity._state = state
    return entity, manager


def _sent(manager):
    return [call.args[1] for call in manager.async_send_command.await_args_list]


def _features(mapping):
    names = sorted(set(mapping.values()))
    return int(HAIRMediaPlayerEntity(_device(names, mapping), MagicMock()).supported_features)


# --- Play/Pause -------------------------------------------------------------


def test_play_pause_gives_both_play_and_pause():
    features = _features({"play_pause": "PP"})
    assert features & F.PLAY
    assert features & F.PAUSE


def test_play_pause_flips_and_sends_once_each_time():
    player, manager = _player(_device(["PP"], {"play_pause": "PP"}))
    asyncio.run(player.async_media_play_pause())
    assert player.state == MediaPlayerState.PLAYING
    asyncio.run(player.async_media_play_pause())
    assert player.state == MediaPlayerState.PAUSED
    assert _sent(manager) == ["c0", "c0"]


def test_pause_through_play_pause_only_when_playing():
    player, manager = _player(_device(["PP"], {"play_pause": "PP"}), MediaPlayerState.PLAYING)
    asyncio.run(player.async_media_pause())
    assert _sent(manager) == ["c0"]
    assert player.state == MediaPlayerState.PAUSED
    asyncio.run(player.async_media_pause())
    assert _sent(manager) == ["c0"]  # already paused: nothing sent


def test_play_through_play_pause_only_when_not_playing():
    player, manager = _player(_device(["PP"], {"play_pause": "PP"}), MediaPlayerState.PAUSED)
    asyncio.run(player.async_media_play())
    asyncio.run(player.async_media_play())
    assert _sent(manager) == ["c0"]
    assert player.state == MediaPlayerState.PLAYING


def test_separate_play_and_pause_keys_win():
    player, manager = _player(
        _device(["P", "Pa", "PP"], {"play": "P", "pause": "Pa", "play_pause": "PP"}),
        MediaPlayerState.PLAYING,
    )
    asyncio.run(player.async_media_play())
    asyncio.run(player.async_media_pause())
    assert _sent(manager) == ["c0", "c1"]


def test_without_play_pause_the_toggle_uses_play_and_pause():
    player, manager = _player(_device(["P", "Pa"], {"play": "P", "pause": "Pa"}))
    asyncio.run(player.async_media_play_pause())
    asyncio.run(player.async_media_play_pause())
    assert _sent(manager) == ["c0", "c1"]
    assert player.state == MediaPlayerState.PAUSED


def test_a_heard_play_pause_flips_the_state():
    device = _device(["PP"], {"play_pause": "PP"})
    player, _ = _player(device, MediaPlayerState.PLAYING)
    player._handle_device_sent(DeviceSent(
        device_id=device.id, command_id="c0", command_name="PP", origin="button",
    ))
    assert player.state == MediaPlayerState.PAUSED


def test_a_typed_remote_can_follow_play_pause():
    assert "play_pause" in REMOTE_TRACKED_KEYS[DeviceType.MEDIA_PLAYER]


# --- Next and Previous ------------------------------------------------------


def test_next_and_previous_drive_the_track_controls():
    features = _features({"next": "N", "previous": "P"})
    assert features & F.NEXT_TRACK
    assert features & F.PREVIOUS_TRACK
    player, manager = _player(_device(["N", "P"], {"next": "N", "previous": "P"}))
    asyncio.run(player.async_media_next_track())
    asyncio.run(player.async_media_previous_track())
    assert _sent(manager) == ["c0", "c1"]


def test_channels_stand_in_when_next_and_previous_are_not_mapped():
    features = _features({"channel_up": "Ch+", "channel_down": "Ch-"})
    assert features & F.NEXT_TRACK
    assert features & F.PREVIOUS_TRACK
    channels = {"channel_up": "Ch+", "channel_down": "Ch-"}
    player, manager = _player(_device(["Ch+", "Ch-"], channels))
    asyncio.run(player.async_media_next_track())
    asyncio.run(player.async_media_previous_track())
    assert _sent(manager) == ["c0", "c1"]


def test_next_wins_over_channel_up():
    player, manager = _player(_device(["N", "Ch+"], {"next": "N", "channel_up": "Ch+"}))
    asyncio.run(player.async_media_next_track())
    assert _sent(manager) == ["c0"]


def test_track_presses_leave_the_state_alone():
    player, _ = _player(_device(["N"], {"next": "N"}), MediaPlayerState.PLAYING)
    asyncio.run(player.async_media_next_track())
    assert player.state == MediaPlayerState.PLAYING


def test_no_track_controls_without_the_keys():
    features = _features({"play": "P"})
    assert not features & F.NEXT_TRACK
    assert not features & F.PREVIOUS_TRACK


# --- The list, the names, the icons -----------------------------------------


def test_the_keys_are_offered_with_the_card_names():
    keys = [key for key, _ in ACTION_OPTIONS[DeviceType.MEDIA_PLAYER]]
    for key in ("play_pause", "next", "previous"):
        assert key in keys
        assert key in ACTION_ICONS


@pytest.mark.parametrize(("name", "key"), [
    ("Play/Pause", "play_pause"), ("Play Pause", "play_pause"),
    ("Next", "next"), ("Previous", "previous"), ("Prev", "previous"),
])
def test_the_usual_names_map(name, key):
    assert auto_map_feature(name, DeviceType.MEDIA_PLAYER) == key


def test_the_new_names_are_in_the_table():
    for name in ("play/pause", "play pause", "next", "previous", "prev"):
        assert name in AUTO_MAP_RULES
