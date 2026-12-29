"""A family's opening frame names no setting.

PANASONIC216 codes are a constant opening frame and a settings frame.
A press the map reads is known by its settings frame. A press too rough
for the map falls back to the opening, which every setting shares. A
file can also hold a damaged code no map reads, stored under that same
opening. Every code here is a field pack's, damaged by the test.
"""

from __future__ import annotations

import dataclasses

import pytest

from custom_components.hair import identity as idm
from custom_components.hair.field_readers import read_settings
from custom_components.hair.ir_command import ProntoCommand, raw_to_pronto
from custom_components.hair.matrix_listener import (
    TIER_NORM_FP,
    _index_to_payload,
    _payload_to_index,
    build_cell_index,
)
from custom_components.hair.wig_format import cell_key

from . import merged_group_shapes as shapes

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
