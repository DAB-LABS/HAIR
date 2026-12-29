"""A family's opening frame names no setting.

PANASONIC216 codes are a constant opening frame and a settings frame.
A press the map reads is known by its settings frame. A press too rough
for the map falls back to the opening, which every setting shares. A
file can also hold a damaged code no map reads, stored under that same
opening. Every code here is a field pack's, damaged by the test.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import MagicMock

import pytest

from custom_components.hair import identity as idm
from custom_components.hair.field_readers import read_settings
from custom_components.hair.ir_command import ProntoCommand, raw_to_pronto
from custom_components.hair.matrix_listener import (
    TIER_NORM_FP,
    MatrixListener,
    _index_to_payload,
    _payload_to_index,
    build_cell_index,
)
from custom_components.hair.models import TriggerRemote
from custom_components.hair.storage import HAIRStore
from custom_components.hair.wig_format import cell_key

from . import merged_group_shapes as shapes
from .test_tolerant_identity import wig_trigger

FAMILY = "PANASONIC216"


def _signed(code: str) -> list[int]:
    return [
        abs(v) if i % 2 == 0 else -abs(v)
        for i, v in enumerate(ProntoCommand(code).get_raw_timings())
    ]


def damage(code: str) -> str:
    """The code with one space of its settings frame stretched, so its
    opening is whole and no map reads it."""
    train = _signed(code)
    at = len(train) - 41
    at += at % 2 == 0
    train[at] *= 4
    damaged = raw_to_pronto(train, frequency=38000)
    assert read_settings(damaged) is None
    return damaged


def _norm(code: str) -> str | None:
    return idm.norm_fingerprint(ProntoCommand(code).get_raw_timings())


@pytest.fixture(scope="module")
def pack():
    matrix = shapes.pack_matrix(f"{FAMILY}.json")
    cells = []
    seen = set()
    for cell in matrix.cells:
        if cell.pronto and cell.pronto not in seen:
            seen.add(cell.pronto)
            cells.append(cell)
    return dataclasses.replace(matrix, off=None, on=None), cells


def _with(matrix, cells):
    return dataclasses.replace(matrix, cells=list(cells))


def _hears(index, code: str):
    return index.match(None, None, None, _norm(code), None, code)


def test_every_rough_press_gives_the_opening(pack):
    """The premise: rough presses of different settings are one value,
    and it is not the value of any whole code."""
    _matrix, cells = pack
    values = {_norm(damage(c.pronto)) for c in cells[:12]}
    assert len(values) == 1
    assert values.isdisjoint(_norm(c.pronto) for c in cells)
    assert values == {idm.shared_opening_fingerprint(
        ProntoCommand(cells[0].pronto).get_raw_timings())}


def test_a_damaged_setting_does_not_answer_for_the_others(pack):
    matrix, cells = pack
    cells = cells[:12]
    broken = dataclasses.replace(cells[3], pronto=damage(cells[3].pronto))
    for lattice in (
        [*cells[:3], broken, *cells[4:]], [broken, cells[0]],
        [cells[0], broken],
    ):
        index = build_cell_index(_with(matrix, lattice))
        for cell in cells:
            assert _hears(index, damage(cell.pronto)) is None


def test_a_remote_with_one_setting_names_nothing(pack):
    matrix, cells = pack
    index = build_cell_index(_with(matrix, cells[:1]))
    for cell in cells[1:12]:
        assert _hears(index, damage(cell.pronto)) is None


def test_a_clean_press_is_still_heard(pack):
    matrix, cells = pack
    index = build_cell_index(_with(matrix, cells[:12]))
    for cell in cells[:12]:
        hit, tier = _hears(index, cell.pronto)
        assert (hit.cell_key, tier) == (cell_key(cell), TIER_NORM_FP)


def test_a_stored_index_refuses_the_opening_too(pack):
    matrix, cells = pack
    broken = dataclasses.replace(cells[0], pronto=damage(cells[0].pronto))
    index = _payload_to_index(_index_to_payload(
        build_cell_index(_with(matrix, [broken, *cells[1:4]])), "h", "C"))
    assert index
    assert _hears(index, damage(cells[5].pronto)) is None
    assert _hears(index, cells[1].pronto) is not None


def test_a_code_known_by_its_first_frame_has_no_opening(pack):
    _matrix, cells = pack
    train = ProntoCommand(damage(cells[0].pronto)).get_raw_timings()
    assert idm.shared_opening_fingerprint(train) is None
    assert idm.shared_opening_fingerprint([]) is None


# --- a trigger on the damaged setting ----------------------------------------


@pytest.fixture
def wired(pack, tmp_path):
    """A store and listener wired as setup wires them, one climate Remote
    with one damaged setting, and a trigger on that setting."""
    matrix, cells = pack
    cells = cells[:12]
    broken = damage(cells[3].pronto)
    lattice = _with(matrix, [
        *cells[:3], dataclasses.replace(cells[3], pronto=broken), *cells[4:],
    ])
    remote = TriggerRemote(id="r1", name="AC", climate_matrix=True)
    store = HAIRStore(MagicMock())
    store._loaded = True
    store._trigger_remotes[remote.id] = remote
    hass = MagicMock()
    hass.config.config_dir = str(tmp_path)
    listener = MatrixListener(hass, store)
    store.set_waveform_refusal(listener.refuses_waveform)
    trigger = wig_trigger(broken, "Damaged", remote.id, origin="matrix")
    store._triggers[trigger.id] = trigger
    listener._index_cache[remote.id] = build_cell_index(lattice)
    return store, listener, trigger, cells


def _fires(store, code: str) -> list:
    # The value alone: the tiers above need the trigger's own bytes.
    return store.get_triggers_for_signal(
        None, None, "heard", "heard", None, _norm(code), None)


def test_a_trigger_on_the_damaged_setting_does_not_fire_for_others(wired):
    store, _listener, trigger, cells = wired
    for cell in cells:
        assert _norm(damage(cell.pronto)) == _norm(trigger.code)
        assert _fires(store, damage(cell.pronto)) == []


def test_it_stays_quiet_after_a_restart(wired):
    store, listener, _trigger, cells = wired
    listener._index_cache["r1"] = _payload_to_index(
        _index_to_payload(listener._index_cache["r1"], "h", "C"))
    assert _fires(store, damage(cells[0].pronto)) == []


def test_it_stays_quiet_until_the_index_is_built(wired):
    store, listener, trigger, _cells = wired
    listener._index_cache.clear()
    assert _fires(store, trigger.code) == []


def test_a_remote_whose_matrix_is_unreadable_keeps_its_triggers(wired):
    store, listener, trigger, _cells = wired
    listener._index_cache.clear()
    listener._unindexed.add("r1")
    assert _fires(store, trigger.code) == [trigger]
    listener.invalidate("r1")
    assert _fires(store, trigger.code) == []


@pytest.mark.asyncio
async def test_a_build_with_no_matrix_marks_the_remote(wired):
    _store, listener, _trigger, _cells = wired
    listener._index_cache.clear()

    async def job(func, *args):
        return func(*args)

    listener._hass.async_add_executor_job = job
    assert await listener._async_build_index("r1") is None
    assert "r1" in listener._unindexed


def test_a_trigger_on_a_good_setting_fires(wired):
    store, _listener, _trigger, cells = wired
    good = wig_trigger(cells[0].pronto, "Good", "r1", origin="matrix")
    store._triggers[good.id] = good
    assert _fires(store, cells[0].pronto) == [good]


def test_a_button_added_by_hand_keeps_its_match(wired, pack):
    """Its code is no setting of the Remote, so its index knows nothing
    of the value and has nothing to say about it."""
    store, _listener, _trigger, _cells = wired
    other = pack[1][20]
    added = wig_trigger(other.pronto, "Added", "r1", origin="clip")
    store._triggers[added.id] = added
    assert _fires(store, other.pronto) == [added]


def test_two_settings_that_share_a_value_both_keep_their_triggers(wired):
    """The index names neither. A trigger on one of them still fires, as
    it did before the Remote was asked anything."""
    store, listener, _trigger, cells = wired
    index = listener._index_cache["r1"]
    value = _norm(cells[0].pronto)
    index.norm_fp.refs.pop(value)
    index.norm_fp.ambiguous.add(value)
    good = wig_trigger(cells[0].pronto, "Good", "r1", origin="matrix")
    store._triggers[good.id] = good
    assert _fires(store, cells[0].pronto) == [good]


def test_other_remotes_triggers_are_not_asked(wired):
    store, _listener, trigger, _cells = wired
    trigger.trigger_remote_id = None
    assert _fires(store, trigger.code) == [trigger]
