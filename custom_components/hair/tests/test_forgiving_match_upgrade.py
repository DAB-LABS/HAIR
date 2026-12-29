"""An install from before the normalized levels moved keeps what it had.

The store below is written under the earlier rule and read under this
one. Triggers, bindings and the matrix file are untouched; only the
derived cell index is built again.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hair import identity as idm
from custom_components.hair import matrix_listener as ml
from custom_components.hair.ir_command import raw_to_pronto
from custom_components.hair.matrix_store import (
    load_cell_index,
    write_cell_index,
    write_matrix,
)
from custom_components.hair.models import IRCommand, IRDevice, TriggerRemote
from custom_components.hair.storage import HAIRStore
from custom_components.hair.wig_identity import wig_signal_identity

from .test_matrix_listener import _matrix, _warm_listener
from .test_norm_levels import BITS, _leader_code
from .test_tolerant_identity import wig_trigger

NEVER = 10**6


@pytest.fixture
def earlier_rule():
    """The two-level split at the widest gap, wherever it is."""
    with (
        patch.object(idm, "NORM_SPACE_GROUP", (NEVER, 1.2)),
        patch.object(idm, "NORM_MARK_GROUP", (NEVER, 1.4)),
        patch.object(idm, "NORM_FRAME_MIN_EDGES", 0),
        patch.object(ml, "INDEX_FORMAT", "hair-cell-index/11"),
    ):
        idm.norm_fingerprint_of_code.cache_clear()
        yield
    idm.norm_fingerprint_of_code.cache_clear()


def _pronto(leader: int, bits: str) -> str:
    train = [*_leader_code(leader, bits), 40000]
    return raw_to_pronto(
        [v if i % 2 == 0 else -v for i, v in enumerate(train)],
        frequency=38000)


#: Per button: the leader's space in the remote's file and the device's.
BUTTONS = {
    "same side": (3050, 3025, BITS),
    "across the gap": (3200, 3050, BITS[::-1]),
}


def _command(code: str, name: str) -> IRCommand:
    identity = wig_signal_identity(code)
    return IRCommand(
        id=name, name=name, protocol="PRONTO", code=code,
        # Its own hash, so only the normalized tier can join the pair.
        byte_hash="file " + name,
        decoded_fingerprint=identity.decoded_fingerprint,
    )


def _store() -> HAIRStore:
    store = HAIRStore(MagicMock())
    store._loaded = True
    device = IRDevice(id="d1", name="Fan", source_wig_id="w1")
    remote = TriggerRemote(
        id="r1", name="Fan remote", origin="closet", pinned_device_ids=["d1"])
    for order, (name, (ours, theirs, bits)) in enumerate(BUTTONS.items()):
        device.commands.append(_command(_pronto(theirs, bits), name))
        trigger = wig_trigger(_pronto(ours, bits), name, "r1")
        assert trigger.decoded_fingerprint is None
        trigger.id, trigger.order = name, order
        store._triggers[name] = trigger
    store._data["d1"] = device
    store._trigger_remotes["r1"] = remote
    return store


async def _load(stored: dict) -> HAIRStore:
    store = HAIRStore(MagicMock())
    store._store = MagicMock()
    store._store.async_load = AsyncMock(return_value=stored)
    store.async_save = AsyncMock()
    await store.async_load()
    return store


@pytest.fixture
def before(earlier_rule):
    store = _store()
    store._backfill_pin_bindings()
    return json.loads(json.dumps(store._serialize()))


@pytest.mark.asyncio
async def test_no_trigger_or_binding_is_lost(before):
    was = before["trigger_remotes"][0]["bindings"]
    idm.norm_fingerprint_of_code.cache_clear()
    with (
        patch.object(idm, "NORM_SPACE_GROUP", (4, 1.2)),
        patch.object(idm, "NORM_MARK_GROUP", (8, 1.4)),
        patch.object(idm, "NORM_FRAME_MIN_EDGES", 12),
    ):
        loaded = await _load(json.loads(json.dumps(before)))
        now = loaded.get_trigger_remote("r1").bindings

    assert was == {"d1": {"same side": "same side"}}
    assert now == {"d1": {name: name for name in BUTTONS}}
    after = json.loads(json.dumps(loaded._serialize()))
    assert after["triggers"] == before["triggers"]


def _written_index(tmp_path, matrix) -> dict:
    write_matrix(tmp_path, "r1", matrix)
    ml._build_and_store_index(str(tmp_path), "r1", matrix, "C")
    return load_cell_index(tmp_path, "r1")


def test_the_earlier_index_is_not_read(tmp_path):
    payload = _written_index(tmp_path, _matrix())
    assert ml._load_stored_index(str(tmp_path), "r1", "C") is not None
    for old in ("11", "12", "13", "14"):
        payload["format"] = f"hair-cell-index/{old}"
        assert write_cell_index(tmp_path, "r1", payload) is True
        assert ml._load_stored_index(str(tmp_path), "r1", "C") is None


@pytest.mark.asyncio
async def test_the_first_start_builds_the_index_once(tmp_path):
    payload = _written_index(tmp_path, _matrix())
    payload["format"] = "hair-cell-index/11"
    write_cell_index(tmp_path, "r1", payload)
    remote = TriggerRemote(id="r1", name="AC", climate_matrix=True)

    for builds in (1, 0):
        _hass, _unused, listener = _warm_listener(remote, config_dir=tmp_path)
        with patch.object(
            ml, "build_cell_index", wraps=ml.build_cell_index
        ) as build:
            await listener.async_warm_indexes()
        assert build.call_count == builds
        assert listener._index_cache["r1"]
    assert load_cell_index(tmp_path, "r1")["format"] == ml.INDEX_FORMAT
