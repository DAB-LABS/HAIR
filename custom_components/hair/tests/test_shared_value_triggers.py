"""A trigger on a climate Remote and a value several settings share.

The normalized value is the long and short pattern of one frame. Settings
whose codes differ elsewhere can share it, and a press then says only that
it was one of them. Codes are built from round numbers by the test, or
are a field pack's with an edge changed by the test.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import MagicMock

import pytest

from custom_components.hair import signal_monitor as sm
from custom_components.hair.field_readers import read_settings
from custom_components.hair.identity import norm_fingerprint_of_code
from custom_components.hair.ir_command import raw_to_pronto
from custom_components.hair.matrix_listener import (
    MatrixListener,
    _build_and_store_index,
    _load_stored_index,
    build_cell_index,
)
from custom_components.hair.matrix_store import write_matrix
from custom_components.hair.models import CaptureResult, TriggerRemote
from custom_components.hair.storage import HAIRStore
from custom_components.hair.wig_format import ClimateCell

from .test_matrix_listener import _matrix
from .test_norm_levels import BITS, GAP, _train
from .test_read_bytes_identity import _air
from .test_shared_opening import _signed, pack  # noqa: F401
from .test_tolerant_identity import wig_trigger

PRESSES = [
    *(("esphome", n) for n in (0, 3, 4, 7, 12, 19)),
    *(("broadlink", n) for n in (0, 1, 2, 5)),
]


def _code(first: str, second: str, speed: float = 1.0) -> str:
    train = [*_train(first), GAP, *_train(second), GAP]
    return raw_to_pronto(
        [round(v * speed) * (1 if i % 2 == 0 else -1)
         for i, v in enumerate(train)],
        frequency=38000)


OTHER = BITS[::-1]
#: One first frame, different second frames: one value, different codes.
LOW, HIGH = _code(BITS, "1100110101"), _code(BITS, "0011001010")
#: One code at two speeds: one value, one pattern, two byte hashes.
SILENT, AUTO = _code(OTHER, "1100110101"), _code(OTHER, "1100110101", 1.2)
#: A value of its own.
ALONE = _code("10" * 20, "1100110101")


def _setting(fan: str, code: str) -> ClimateCell:
    return ClimateCell(mode="cool", fan=fan, temp=22.0, pronto=code)


def _lattice(**codes: str):
    return dataclasses.replace(
        _matrix(), off=None, on=None,
        cells=[_setting(fan, code) for fan, code in codes.items()])


FULL = _lattice(low=LOW, high=HIGH, silent=SILENT, auto=AUTO, alone=ALONE)


class _Remote:
    """One climate Remote, wired as setup wires it."""

    def __init__(self, tmp_path, matrix):
        self.path = tmp_path
        self.store = HAIRStore(MagicMock())
        self.store._loaded = True
        self.store._trigger_remotes["r1"] = TriggerRemote(
            id="r1", name="AC", climate_matrix=True)
        hass = MagicMock()
        hass.config.config_dir = str(tmp_path)
        self.listener = MatrixListener(hass, self.store)
        self.store.set_waveform_refusal(self.listener.refuses_waveform)
        write_matrix(tmp_path, "r1", matrix)
        self.listener._index_cache["r1"] = _build_and_store_index(
            str(tmp_path), "r1", matrix, "C")

    def restart(self) -> None:
        stored = _load_stored_index(str(self.path), "r1", "C")
        assert stored is not None
        self.listener._index_cache["r1"] = stored

    def trigger(self, code: str, origin: str = "matrix"):
        trigger = wig_trigger(code, "T", "r1", origin=origin)
        self.store._triggers = {trigger.id: trigger}
        return trigger

    def fires(self, code: str) -> list:
        """The value alone: the tiers above need the trigger's bytes."""
        return self.store.get_triggers_for_signal(
            None, None, "heard", "heard", None,
            norm_fingerprint_of_code(code), None)

    def hears(self, code: str, decoder: bool = True) -> int:
        """How many of ten rough presses fire, on every tier. Without the
        decoder a press has no partial decode, which would keep it from
        the normalized tier."""
        fired = 0
        for transmitter, press in PRESSES:
            heard, _glitched = _air(code, press, transmitter, salt=code[-40:])
            signal = sm.normalize(CaptureResult(
                protocol="PRONTO", code=heard, raw_timings=_signed(heard),
                frequency=38000))
            fired += bool(self.store.get_triggers_for_signal(
                "PRONTO", heard, signal.sig_fp, signal.byte_hash,
                signal.decoded_fingerprint if decoder else None,
                signal.norm_fp, signal.decode_covers if decoder else None))
        return fired


@pytest.fixture(params=["built", "after a restart"])
def remote(request, tmp_path):
    made = _Remote(tmp_path, FULL)
    if request.param != "built":
        made.restart()
    return made


def test_the_premise():
    value = norm_fingerprint_of_code
    assert value(LOW) == value(HIGH) is not None
    assert value(SILENT) == value(AUTO) is not None
    assert len({value(LOW), value(SILENT), value(ALONE)}) == 3
    index = build_cell_index(FULL)
    assert index.norm_fp.ambiguous == {value(LOW), value(SILENT)}
    assert index.shared == {value(LOW)}


def test_a_value_different_codes_share_stays_quiet(remote):
    for code in (LOW, HIGH):
        remote.trigger(code)
        assert remote.fires(LOW) == []
        assert remote.hears(LOW) == remote.hears(HIGH) == 0
        remote.store.set_waveform_refusal(None)
        assert remote.hears(LOW) > 0 and remote.hears(HIGH) > 0
        remote.store.set_waveform_refusal(remote.listener.refuses_waveform)


def test_settings_that_share_one_code_still_fire(remote):
    for code in (SILENT, AUTO):
        trigger = remote.trigger(code)
        assert remote.fires(SILENT) == remote.fires(AUTO) == [trigger]


def test_a_setting_with_its_own_value_fires(remote):
    trigger = remote.trigger(ALONE)
    assert remote.fires(ALONE) == [trigger]
    assert remote.fires(LOW) == remote.fires(SILENT) == []


def test_a_button_added_by_hand_still_fires(remote):
    """The index has never heard of its value."""
    added = _code("0110" * 10, "1100110101")
    trigger = remote.trigger(added, origin="clip")
    assert remote.fires(added) == [trigger]


def test_an_exact_press_of_a_shared_value_still_fires(remote):
    """Only the lowest tier is refused. The trigger's own bytes are not."""
    trigger = remote.trigger(LOW)
    assert remote.store.get_triggers_for_signal(
        "PRONTO", LOW, trigger.signal_fingerprint, trigger.byte_hash,
        None, norm_fingerprint_of_code(LOW), None) == [trigger]


def test_an_index_without_the_shared_values_is_not_read(tmp_path):
    from custom_components.hair.matrix_store import (
        load_cell_index,
        write_cell_index,
    )

    _Remote(tmp_path, FULL)
    payload = load_cell_index(tmp_path, "r1")
    assert payload["shared"] == [norm_fingerprint_of_code(LOW)]
    del payload["shared"]
    write_cell_index(tmp_path, "r1", payload)
    assert _load_stored_index(str(tmp_path), "r1", "C") is None


@pytest.mark.asyncio
async def test_a_file_with_only_shared_values_stays_quiet_after_a_restart(
    tmp_path
):
    """Its index answers nothing, so it is built again at each start. The
    trigger is quiet until then and after."""
    remote = _Remote(tmp_path, dataclasses.replace(
        _lattice(low=LOW, high=HIGH), off=_code(BITS, "1010101010")))
    listener = remote.listener
    assert not listener._index_cache["r1"]

    async def job(func, *args):
        return func(*args)

    listener._hass.async_add_executor_job = job
    listener._hass.config.units.temperature_unit = "\u00b0C"
    listener._index_cache.clear()
    remote.trigger(LOW)
    assert remote.fires(LOW) == []
    assert await listener._async_build_index("r1") == "built"
    assert "r1" not in listener._unindexed
    assert remote.fires(LOW) == remote.fires(HIGH) == []


# --- two shapes met in SmartIR files -------------------------------------------


@pytest.mark.parametrize("restart", [False, True])
def test_smartir_1032_damaged_setting_fires_for_no_other(
    pack, tmp_path, restart  # noqa: F811
):
    """File 1032 holds 300 PANASONIC216 settings, and in cool / auto / 16
    one edge shrank to 131 us, so no map reads it. A trigger made from it
    fires for no press of another setting. The pack is of the same family
    and the damage is made the same way."""
    matrix, cells = pack
    train = _signed(cells[3].pronto)
    train[301] = -131
    damaged = raw_to_pronto(train, frequency=38000)
    assert read_settings(damaged) is None
    remote = _Remote(tmp_path, dataclasses.replace(matrix, cells=[
        *cells[:3], dataclasses.replace(cells[3], pronto=damaged),
        *cells[4:],
    ]))
    if restart:
        remote.restart()
    others = [c.pronto for i, c in enumerate(cells) if i != 3][::8]
    assert len(others) == 20

    def fired(decoder: bool) -> int:
        return sum(remote.hears(code, decoder) for code in others)

    remote.trigger(damaged)
    assert fired(True) == fired(False) == 0
    # Without the guard it fires for them, so the zero above is the guard's.
    remote.store.set_waveform_refusal(None)
    assert fired(False) > 0
    remote.store.set_waveform_refusal(remote.listener.refuses_waveform)
    # A sound setting's trigger fires for its own presses.
    remote.trigger(others[0])
    assert remote.hears(others[0], decoder=False) > 0


def test_smartir_1383_and_1220_button_added_by_hand_with_a_settings_code(
    tmp_path
):
    """In 1383 two fans at 17 degrees send one pattern, and in 1220 two
    fans do at eight temperatures. A hand-added button whose value is that
    of one setting in the file fires for that setting too, since the two
    presses are alike. It fires for no other setting, and not at all when
    the file itself has two codes for the value."""
    one = _Remote(tmp_path, _lattice(low=LOW, silent=SILENT, alone=ALONE))
    trigger = one.trigger(HIGH, origin="clip")
    assert one.fires(HIGH) == one.fires(LOW) == [trigger]
    assert one.hears(SILENT) == one.hears(ALONE) == 0

    both = _Remote(tmp_path, FULL)
    both.trigger(HIGH, origin="clip")
    assert both.fires(HIGH) == both.fires(LOW) == []
