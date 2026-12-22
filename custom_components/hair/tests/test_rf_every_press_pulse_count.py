"""A radio remote whose every press is a different code, in a format no
reader reads.

Such a remote's codes file on a card keyed by pulse count alone
(``DEV:RF:<edges>:h<n>``). The card gets the same rule a format card
has: five new codes in a row inside ten minutes, none heard again, mark
it; it keeps its newest eight once-heard rows; nothing on it is ever
sent; a row heard again as a new press clears the mark. Recognize Remote
needs a format to read, so it is not offered there: the panel shows one
line with no button, and the server refuses a session.

Every code here is made up: three mark widths, so no format reads them,
and a body no family reader knows.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.hair import rf_family, rf_format
from custom_components.hair.const import (
    DOMAIN,
    EVERY_PRESS_DIFFERENT_PRESSES,
    EVERY_PRESS_DIFFERENT_WINDOW_S,
    MEDIUM_RF,
    RF_MIN_BODY_EDGES,
    RF_ROLLING_CODE,
    ROLLING_SUSPECTED,
    SUSPECTED_MAX_ROWS,
)
from custom_components.hair.models import UnknownSignal
from custom_components.hair.rf_format import is_pulse_count_key, unread_by_any
from custom_components.hair.rf_frames import analyze
from custom_components.hair.rf_recognize import NOT_MARKED
from custom_components.hair.rf_send import SendRefusedError, plan_radio_send, rolling_row
from custom_components.hair.signal_monitor import every_press_card
from custom_components.hair.signal_store import _unread_card_key, changing_row
from custom_components.hair.tests.test_rf_every_press_different import (
    OTHER,
    _command_from,
    _hair_device,
    _press,
    _presses,
    _rig,
)
from custom_components.hair.tests.test_rf_family import _frame as _pt_frame
from custom_components.hair.tests.test_rf_family_mc64 import _bytes as _mc_bytes
from custom_components.hair.tests.test_rf_family_mc64 import _capture as _mc_capture
from custom_components.hair.tests.test_rf_hear import RECEIVER, _state
from custom_components.hair.websocket_api import _mark_suspected

FRONTEND = Path(__file__).parent.parent / "frontend"
SRC = FRONTEND / "src"
TSC = FRONTEND / "node_modules" / ".bin" / "tsc"
TOOLCHAIN_MISSING = not TSC.exists() or shutil.which("node") is None

# Three mark widths: the plain reader wants two, so no format reads it.
_WIDTHS = (300, 650, 1000)
_SYMBOLS = 40
_SPACES = (450, 900)
_GAP = 9_000


@pytest.fixture(autouse=True)
def _fresh_caches():
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()
    yield
    for cached in (rf_family._family_of, rf_family._rolling_family,
                   rf_family._rolling_identity):
        cached.cache_clear()


def _frame(n: int) -> list[int]:
    """One made-up frame, a new one for each ``n``: a short first mark,
    then marks of all three widths (the widest at a fixed place, so it
    is always there), each with a space of one of two widths, and a
    short closing mark."""
    rng = random.Random(7_000 + n)
    marks = [300] + [rng.choices(_WIDTHS, (45, 45, 10))[0] for _ in range(_SYMBOLS - 1)]
    marks[10] = 1000
    out: list[int] = []
    for mark in marks:
        out += [mark, rng.choice(_SPACES)]
    return [*out, 300, _GAP]


def _code(n: int, copies: int = 4) -> list[int]:
    """A whole press: the frame, several times, signed as a receiver
    gives it."""
    raw: list[int] = []
    for _ in range(copies):
        raw += _frame(n)
    return [v if i % 2 == 0 else -v for i, v in enumerate(raw)]


def _key() -> str:
    found = analyze(_code(0))
    assert found is not None
    return found.device_key


def _card(store_):
    return store_.get_device_by_fingerprint(_key())


def _suspected(card) -> bool:
    return card is not None and card.rolling_state == ROLLING_SUSPECTED


async def _flagged(fake_hass, n=EVERY_PRESS_DIFFERENT_PRESSES):
    monitor, store_, clock = _rig(fake_hass)
    await _presses(fake_hass, monitor, [_code(i) for i in range(n)], clock)
    card = _card(store_)
    assert _suspected(card)
    return monitor, store_, clock, card


# ---------------------------------------------------------------------------
# The key and the codes
# ---------------------------------------------------------------------------


class TestTheKey:
    @pytest.mark.parametrize("key", ["DEV:RF:193:h0", "DEV:RF:82:h12", "DEV:RF:8:h1"])
    def test_a_pulse_count_key(self, key):
        assert is_pulse_count_key(key)

    @pytest.mark.parametrize("key", [
        "DEV:RF:fmt:pwm:350:24",           # a format card
        "DEV:RF:rfl:0123456789ab",         # a recognized remote
        "DEV:RF:49:h0:0123456789ab",       # the address-first kind
        "DEV:IR:193:h0",
        "DEV:RF:193",
        "DEV:RF:x:h0",
        "DEV:RF:193:hx",
        None,
        193,
    ])
    def test_not_a_pulse_count_key(self, key):
        assert not is_pulse_count_key(key)

    def test_the_made_up_codes_are_read_by_nothing(self):
        keys = set()
        for n in range(40):
            found = analyze(_code(n))
            assert found is not None
            assert found.body_edges >= RF_MIN_BODY_EDGES
            assert unread_by_any(found.frame, 433_920_000)
            assert rf_format.format_key(found.frame) is None
            keys.add(found.device_key)
        assert len(keys) == 1
        assert is_pulse_count_key(keys.pop())


class TestTheRule:
    def _device(self, key):
        return types.SimpleNamespace(medium=MEDIUM_RF, source="sniffed", fingerprint=key)

    def _row(self, frame, decoded=None):
        return types.SimpleNamespace(
            decoded_fingerprint=decoded, raw_timings=frame, rf_frequency_hz=433_920_000,
        )

    def test_an_unread_code_on_a_pulse_count_card(self):
        found = analyze(_code(1))
        assert every_press_card(self._device(found.device_key), self._row(found.frame))

    def test_a_code_a_family_reads_on_a_pulse_count_card(self):
        """A fixed-code remote filed by pulse count, read by a family
        with no map: never a code that changes on every press."""
        frame = _pt_frame(0x5A3C21)
        assert rf_family.read_by_a_family(frame, frequency_hz=433_920_000)
        assert not every_press_card(self._device("DEV:RF:49:h1"), self._row(frame))

    def test_a_row_with_an_identity(self):
        found = analyze(_code(1))
        row = self._row(found.frame, decoded="RF:somebody:01")
        assert not every_press_card(self._device(found.device_key), row)

    def test_the_address_first_kind_is_never_counted(self):
        found = analyze(_code(1))
        assert not every_press_card(
            self._device(found.device_key + ":0123456789ab"), self._row(found.frame),
        )

    def test_a_format_card_is_as_it_was(self):
        """A format card counts any row with no identity, whatever its
        frame: the frame is not read again."""
        device = self._device(rf_format.PREFIX + ":pwm:350:24")
        assert every_press_card(device, self._row(_pt_frame(0x5A3C21)))
        assert every_press_card(device, self._row(None))

    def test_no_frame_is_not_counted(self):
        assert not unread_by_any(None)
        assert not unread_by_any([])
        assert not every_press_card(self._device("DEV:RF:82:h0"), self._row(None))


# ---------------------------------------------------------------------------
# The mark
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestTheMark:
    async def test_five_new_codes_mark_the_card(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(5)], clock)
        card = _card(store_)
        assert _suspected(card)
        assert card.hit_count == 5
        assert len(card.signals) == 5

    async def test_four_do_not(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(4)], clock)
        card = _card(store_)
        assert card is not None
        assert card.rolling_state == "none"

    async def test_a_code_heard_again_clears_the_mark(self, fake_hass):
        monitor, _store, clock, card = await _flagged(fake_hass)
        await _presses(fake_hass, monitor, [_code(2)], clock)
        assert card.rolling_state == "none"
        await _presses(fake_hass, monitor, [_code(i) for i in range(20, 24)], clock)
        assert not _suspected(card)
        await _presses(fake_hass, monitor, [_code(24)], clock)
        assert _suspected(card)

    async def test_a_trimmed_button_pressed_twice_clears_the_mark(self, fake_hass):
        """Its first press files as a new code; the second, a few seconds
        later, is the one that says the remote repeats its codes."""
        monitor, _store, clock, card = await _flagged(fake_hass, 12)
        assert analyze(_code(0)).frame_hash not in {s.byte_hash for s in card.signals}
        await _presses(fake_hass, monitor, [_code(0)], clock, gap=4.0)
        assert _suspected(card)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        assert card.rolling_state == "none"

    async def test_an_old_run_starts_again(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(4)], clock)
        clock.t += EVERY_PRESS_DIFFERENT_WINDOW_S
        await _presses(fake_hass, monitor, [_code(i) for i in range(10, 14)], clock)
        card = _card(store_)
        assert not _suspected(card)
        await _presses(fake_hass, monitor, [_code(14)], clock)
        assert _suspected(card)

    async def test_one_press_on_two_receivers_counts_once(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        for i in range(4):
            await _press(fake_hass, monitor, _code(2 * i), clock, RECEIVER)
            clock.t += 0.2
            await _press(fake_hass, monitor, _code(2 * i + 1), clock, OTHER)
            clock.t += 10.0
        card = _card(store_)
        assert card.hit_count == 4
        assert not _suspected(card)
        await _press(fake_hass, monitor, _code(50), clock, OTHER)
        assert _suspected(card)

    async def test_the_card_keeps_its_newest_eight(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(i) for i in range(12)], clock)
        card = _card(store_)
        assert _suspected(card)
        assert len(card.signals) == SUSPECTED_MAX_ROWS
        assert card.hit_count == 12

    @pytest.mark.parametrize("gap", [0.5, 1.2, 2.9])
    async def test_a_press_heard_in_two_pieces_is_heard_once(self, fake_hass, gap):
        """The first code comes again soon after: two hits on its row, but
        one press. The run goes on, the card is marked, the row is held
        back, and it goes in its turn like any row heard once."""
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock, gap=gap)
        await _presses(fake_hass, monitor, [_code(i) for i in range(5)], clock)
        card = _card(store_)
        first = card.signals[-1]
        assert first.hit_count == 2
        assert not first.pressed_again
        assert _suspected(card)
        assert store_.suspected_row(first)
        await _presses(fake_hass, monitor, [_code(i) for i in range(5, 9)], clock)
        assert _suspected(card)
        assert len(card.signals) == SUSPECTED_MAX_ROWS
        assert first.id not in {row.id for row in card.signals}

    @pytest.mark.parametrize("gap", [3.0, 3.1])
    async def test_the_same_code_three_seconds_later_is_a_second_press(self, fake_hass, gap):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock, gap=gap)
        await _presses(fake_hass, monitor, [_code(i) for i in range(5)], clock)
        card = _card(store_)
        assert card.signals[-1].pressed_again
        assert not _suspected(card)

    async def test_recognize_is_refused(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        assert monitor.recognize.start(card.id, buttons=3) == NOT_MARKED


# ---------------------------------------------------------------------------
# Nothing on a marked card is sent
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestNothingIsSent:
    async def test_test(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        fake_hass.states.get = MagicMock(return_value=_state("radio_frequency.tx"))
        result = await monitor.test_signal(card.signals[0].id, "radio_frequency.tx")
        assert result["success"] is False
        assert result["code"] == RF_ROLLING_CODE

    async def test_assign(self, fake_hass):
        monitor, _store, _clock, card = await _flagged(fake_hass)
        device = _hair_device()
        monitor._hair_store.get_device = MagicMock(return_value=device)
        result = await monitor.assign_signal(
            card.id, card.signals[0].id, "hd1", "Up", "custom",
        )
        assert result["code"] == RF_ROLLING_CODE
        assert device.commands == []

    async def test_a_command_made_before_the_mark(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        command = _command_from(_card(store_).signals[0])
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        with pytest.raises(SendRefusedError) as before:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert before.value.code != RF_ROLLING_CODE
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 5)], clock)
        assert store_.suspected_row(command)
        with pytest.raises(SendRefusedError) as after:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert after.value.code == RF_ROLLING_CODE

    async def test_a_command_whose_row_was_trimmed_off(self, fake_hass):
        monitor, store_, clock = _rig(fake_hass)
        await _presses(fake_hass, monitor, [_code(0)], clock)
        command = _command_from(_card(store_).signals[0])
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 12)], clock)
        card = _card(store_)
        assert command.byte_hash not in {s.byte_hash for s in card.signals}
        found = _unread_card_key(command.raw_timings, store_.card_keys(), 433_420_000)
        assert found == card.fingerprint
        assert store_.suspected_row(command)
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert err.value.code == RF_ROLLING_CODE

    async def test_the_hold_lifts_with_the_mark(self, fake_hass):
        from custom_components.hair.signal_monitor import _rolling_refusal

        monitor, store_, clock, card = await _flagged(fake_hass)
        kept = card.signals[-1]
        assert _rolling_refusal(kept, store_) is not None
        await _presses(fake_hass, monitor, [_code(1)], clock)
        assert card.rolling_state == "none"
        assert _rolling_refusal(kept, store_) is None


# ---------------------------------------------------------------------------
# Rows the mark says nothing about
# ---------------------------------------------------------------------------


def _file(store_, card, frame, **fields):
    """A row an older version filed on this card by pulse count."""
    found = analyze(frame * 4)
    row = UnknownSignal(
        fingerprint=found.fingerprint, byte_hash=found.frame_hash,
        raw_timings=list(found.frame), medium=MEDIUM_RF,
        rf_frequency_hz=433_420_000, **fields,
    )
    card.signals.append(row)
    store_.index_signal(card, row)
    return row


def _at(seconds: float) -> str:
    return (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)).isoformat()


@pytest.mark.asyncio
class TestRowsTheMarkSaysNothingAbout:
    async def _older(self, fake_hass, frames, **fields):
        """A pulse-count card with older rows on it, then five new codes."""
        monitor, store_, clock = _rig(fake_hass)
        fake_hass.data[DOMAIN] = {"entry-1": {"signal_store": store_}}
        await _presses(fake_hass, monitor, [_code(0)], clock)
        card = _card(store_)
        rows = [_file(store_, card, f, **fields) for f in frames]
        await _presses(fake_hass, monitor, [_code(i) for i in range(1, 5)], clock)
        assert _suspected(card)
        return monitor, store_, clock, card, rows

    async def test_a_remote_a_family_reads(self, fake_hass):
        """Twelve buttons HAIR reads, heard once each: none is held back
        and none is trimmed, however many new codes come."""
        frames = [_pt_frame(0x5A3C21 + 0x010101 * i) for i in range(12)]
        assert all(rf_family.read_by_a_family(f, frequency_hz=433_420_000) for f in frames)
        monitor, store_, clock, card, rows = await self._older(
            fake_hass, frames, hit_count=1
        )
        commands = [_command_from(row) for row in rows]
        await _presses(fake_hass, monitor, [_code(i) for i in range(5, 20)], clock)
        assert _suspected(card)
        assert {r.id for r in rows} <= {r.id for r in card.signals}
        assert len(card.signals) == 12 + SUSPECTED_MAX_ROWS
        for row, command in zip(rows, commands, strict=True):
            assert not store_.suspected_row(row)
            assert not store_.suspected_row(command)
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, commands[0], [], "Fan")
        assert err.value.code != RF_ROLLING_CODE

    async def test_the_panel_is_told_the_same(self, fake_hass):
        _m, store_, _c, card, (row,) = await self._older(
            fake_hass, [_pt_frame(0x5A3C21)], hit_count=1
        )
        for catalog in (store_, None):
            shown = [s.to_dict() for s in card.signals]
            _mark_suspected(card, shown, catalog)
            assert [s["id"] for s in shown if not s.get("rf_suspected")] == [row.id]

    async def test_a_format_reads_it(self, fake_hass):
        frame = _pt_frame(0x5A3C1, bits=20, unit=1600.0)
        assert not rf_family.read_by_a_family(frame, frequency_hz=433_420_000)
        assert rf_format.format_key(frame) is not None
        _m, store_, _c, _on, (row,) = await self._older(
            fake_hass, [frame], hit_count=1
        )
        assert not store_.suspected_row(row)

    async def test_a_rolling_familys_row_is_still_refused(self, fake_hass):
        """The mark lets it go; its own check does not."""
        found = analyze(_mc_capture(_mc_bytes(counter=100, button=1)))
        _m, store_, _c, _on, (row,) = await self._older(
            fake_hass, [list(found.frame)], hit_count=1
        )
        assert not store_.suspected_row(row)
        command = _command_from(row)
        assert rolling_row(command) is not None
        with pytest.raises(SendRefusedError) as err:
            plan_radio_send(fake_hass, command, [], "Fan")
        assert err.value.code == RF_ROLLING_CODE

    async def test_an_unread_code_pressed_before_the_update(self, fake_hass):
        """Twenty presses on a card that never kept ``pressed_again``."""
        monitor, store_, clock, card, (row,) = await self._older(
            fake_hass, [_frame(900)], hit_count=20, first_seen=_at(0), last_seen=_at(3600),
        )
        assert not store_.suspected_row(row)
        assert not store_.suspected_row(_command_from(row))
        await _presses(fake_hass, monitor, [_code(i) for i in range(5, 20)], clock)
        assert row in card.signals
        await _presses(fake_hass, monitor, [_code(900)], clock)
        assert card.rolling_state == "none"

    @pytest.mark.parametrize(("hits", "apart", "held"), [
        (1, 3600, True),
        (2, 2.9, True),
        (2, 3.9, True),   # the last second can be another receiver's copy
        (2, 4.0, False),
        (2, 3600, False),
    ])
    async def test_the_count_and_the_times(self, fake_hass, hits, apart, held):
        _m, _store, _c, card = await _flagged(fake_hass)
        row = UnknownSignal(
            raw_timings=_frame(900), medium=MEDIUM_RF, hit_count=hits,
            first_seen=_at(0), last_seen=_at(apart),
        )
        assert changing_row(card, row) is held

    async def test_unreadable_times_prove_nothing(self, fake_hass):
        _m, _store, _c, card = await _flagged(fake_hass)
        row = UnknownSignal(
            raw_timings=_frame(900), medium=MEDIUM_RF, hit_count=9,
            first_seen="?", last_seen=_at(9),
        )
        assert changing_row(card, row)

    def test_a_format_card_is_as_it_was(self):
        """There only ``pressed_again`` tells, as before."""
        card = types.SimpleNamespace(fingerprint=rf_format.PREFIX + ":pwm:350:24")
        row = UnknownSignal(
            raw_timings=_pt_frame(0x5A3C21), medium=MEDIUM_RF, hit_count=20,
            first_seen=_at(0), last_seen=_at(3600),
        )
        assert changing_row(card, row)
        row.pressed_again = True
        assert not changing_row(card, row)


def test_a_trimmed_row_with_no_card_is_not_held():
    found = analyze(_code(3))
    assert _unread_card_key(found.frame, [], 433_920_000) is None
    assert _unread_card_key(found.frame, ["DEV:RF:1:h0"], 433_920_000) is None


# ---------------------------------------------------------------------------
# Noise
# ---------------------------------------------------------------------------


def _noise(rng: random.Random) -> list[int]:
    """Made-up receiver noise near two widths, the worst plain case,
    with an occasional long idle."""
    out = []
    for _ in range(rng.randint(40, 400)):
        value = rng.choice((350, 1050)) + rng.randint(-120, 120)
        if rng.random() < 0.04:
            value = rng.randint(5_000, 12_000)
        out.append(value)
    return [v if i % 2 == 0 else -v for i, v in enumerate(out)]


def test_noise_almost_never_files_a_row():
    """The vote keeps noise out: two whole frames must agree."""
    rng = random.Random(401)
    filed = 0
    for _ in range(3_000):
        found = analyze(_noise(rng))
        if found is not None and found.body_edges >= RF_MIN_BODY_EDGES:
            filed += 1
    assert filed <= 3


@pytest.mark.asyncio
async def test_noise_marks_no_card(fake_hass):
    monitor, store_, clock = _rig(fake_hass)
    # Single noise frames go to the burst assembler, which reads the
    # loop's clock and arms a timer.
    fake_hass.loop.time = MagicMock(side_effect=lambda: clock.t)
    fake_hass.loop.call_later = MagicMock()
    fake_hass.loop.call_at = MagicMock()
    rng = random.Random(402)
    await _presses(fake_hass, monitor, [_noise(rng) for _ in range(300)], clock, gap=2.0)
    assert not any(
        card.rolling_state == ROLLING_SUSPECTED for card in store_.get_all_devices()
    )


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------

DRIVER = """
import * as line from "./recognize-line.js";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const calls = JSON.parse(input);
console.log(JSON.stringify(calls.map(([name, args]) => line[name](...args))));
"""


@pytest.fixture(scope="module")
def call(tmp_path_factory):
    if TOOLCHAIN_MISSING:
        pytest.skip("frontend toolchain not installed (node_modules / node)")
    out = tmp_path_factory.mktemp("pulsecountjs")
    subprocess.run(
        [
            str(TSC), "src/recognize-line.ts",
            "--module", "esnext", "--target", "es2022",
            "--moduleResolution", "bundler",
            "--skipLibCheck", "--outDir", str(out),
        ],
        cwd=FRONTEND, check=True, capture_output=True, timeout=180,
    )
    (out / "driver.mjs").write_text(DRIVER, encoding="utf-8")

    def run(name, *args):
        result = subprocess.run(
            ["node", str(out / "driver.mjs")],
            input=json.dumps([[name, list(args)]]), check=True,
            capture_output=True, text=True, timeout=60,
        )
        return json.loads(result.stdout)[0]

    return run


MARKED = {"dismissed": False, "rolling_state": "suspected"}


class TestThePanel:
    def test_a_marked_pulse_count_card_has_no_recognize(self, call):
        view = call("recognizeLine", {**MARKED, "fingerprint": "DEV:RF:193:h0"}, None)
        assert view == {
            "kind": "unread",
            "text": {"key": "recognize.unread_format", "params": {}},
            "canStart": False,
        }

    def test_a_marked_format_card_is_as_it_was(self, call):
        view = call(
            "recognizeLine", {**MARKED, "fingerprint": rf_format.PREFIX + ":pwm:350:24"}, None,
        )
        assert view["kind"] == "closed" and view["canStart"] is True

    def test_an_unmarked_or_closed_card_has_no_line(self, call):
        assert call("recognizeLine", {"fingerprint": "DEV:RF:193:h0"}, None)["kind"] == "none"
        closed = {**MARKED, "fingerprint": "DEV:RF:193:h0", "rolling_notice_dismissed": True}
        assert call("recognizeLine", closed, None)["kind"] == "none"

    @pytest.mark.parametrize("key", [
        "DEV:RF:193:h0", "DEV:RF:82:h12", "DEV:RF:fmt:pwm:350:24",
        "DEV:RF:49:h0:0123456789ab", "DEV:RF:193", "DEV:IR:193:h0", "",
    ])
    def test_the_panel_reads_the_key_as_the_server_does(self, call, key):
        assert call("isPulseCountKey", key) is is_pulse_count_key(key)

    def test_its_x_closes_the_line_for_good(self):
        source = (SRC / "ir-signal-monitor.ts").read_text(encoding="utf-8")
        assert 'view.kind === "closed" || view.kind === "unread"' in source

    def test_every_language_has_the_line(self):
        values = {}
        for path in sorted((SRC / "locales").glob("*.json")):
            locale = json.loads(path.read_text(encoding="utf-8"))
            assert "recognize.unread_format" in locale, path.name
            values[path.stem] = locale["recognize.unread_format"]
        assert len(values) == 12
        assert values["en"] == (
            "Changing codes detected. HAIR can't read this remote's format yet,"
            " so its codes can't be sent."
        )
        assert all(v != values["en"] for k, v in values.items() if k != "en")
