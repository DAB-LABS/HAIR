"""A fixed-code remote with an identity: the UC7078T ceiling fan remote.

Its frame is a valid HT12E frame, so it is read by the reader HT12E
has, and its map says which of those frames are its own: twelve bits,
the first always 1, five switch bits, and exactly one of six button
bits. A map that names a remote wins over a map that names a chip
(``specific_to``), so the frame is labelled as the remote.

Gate and garage remotes send frames of the same shape, on 315 MHz and
433.92 MHz, so the map claims a frame only when it was heard near the
remote's own 303.875 MHz (``on_bits.within_hz``). Heard anywhere else,
or on a frequency HAIR doesn't know, the frame is the HT12E frame it
always was.

It is the first fixed code with an ``identity``: one Sniffer card per
switch setting and named rows, and it is still sent, clipped and saved
like any fixed code. Nothing a user already has moves: a row filed
before is found by its own identity and stays on its card, and its
triggers and its Remote go on matching.

Every switch setting here is made up.
"""
from __future__ import annotations

from functools import partial
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from custom_components.hair import rf_family, rf_registry, rf_send
from custom_components.hair.models import IRTrigger
from custom_components.hair.rf_registry import MapError, parse_map
from custom_components.hair.tests.test_rf_family_space_first import _sf_frame
from custom_components.hair.tests.test_rf_hear import _monitor
from custom_components.hair.tests.test_rf_rolling_pairing import _hear, _triggers

FAN = "uc7078t"
FAN_HZ = 303_875_000
GATE_HZ = 433_920_000
US_HZ = 315_000_000
MAPS = Path(__file__).resolve().parents[1] / "rf_maps"
# The published order of the six button bits, first sent first.
BUTTONS = {"high": 0x20, "medium": 0x10, "low": 0x08, "reverse": 0x04, "off": 0x02,
           "light": 0x01}
WORDS = {"high": "High", "medium": "Medium", "low": "Low", "reverse": "Reverse",
         "off": "Off", "light": "Light"}


# Every press of the fan remote is heard on its own frequency.
_hear_fan = partial(_hear, frequency_hz=FAN_HZ)


def _raw(family: str = FAN) -> dict:
    return yaml.safe_load((MAPS / f"{family}.yaml").read_text(encoding="utf-8"))


def _published(switches: str, button: int) -> str:
    """The twelve bits as the published descriptions write them."""
    return "1" + switches + f"{button:06b}"


def _frame(switches: str = "10110", button: int = 0x20, **kwargs) -> list[int]:
    # The chip's datasheet calls the long mark a 0; the published
    # descriptions of this remote call it a 1.
    bits = "".join("0" if bit == "1" else "1" for bit in _published(switches, button))
    return _sf_frame(bits, **kwargs)


@pytest.fixture(autouse=True)
def _fresh_caches():
    caches = (rf_family._family_of, rf_family._rolling_family,
              rf_family._rolling_identity, rf_family._fixed_identity)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


@pytest.fixture
def before(monkeypatch):
    """A build before this family: the frame is an HT12E frame and no more."""
    table = {k: v for k, v in rf_family.FAMILIES.items() if k != FAN}
    monkeypatch.setattr(rf_family, "FAMILIES", table)
    return monkeypatch


class TestTheLabel:
    def test_the_remote_wins_over_the_chip(self):
        found = rf_family.family_of(_frame(), frequency_hz=FAN_HZ)
        assert found.family == FAN
        assert found.label == "UC7078T"
        assert dict(found.fields) == {"address": "16", "button": "20"}

    def test_before_it_was_an_ht12e_frame(self, before):
        reads = rf_family._fitting_reads(tuple(_frame()), frequency_hz=FAN_HZ)
        assert [fit.key for read in reads for fit in read.fits] == ["ht12e", "came"]

    def test_only_its_own_frames_are_taken(self):
        ht12e = ["ht12e", "came"]
        for switches, button in (
            ("10110", 0x00),  # no button
            ("10110", 0x30),  # two buttons
            ("10110", 0x3F),
        ):
            reads = rf_family._fitting_reads(
                tuple(_frame(switches, button)), frequency_hz=FAN_HZ
            )
            assert [fit.key for read in reads for fit in read.fits] == ht12e
        # The first bit is always 1.
        bits = "1" + "".join("0" if b == "1" else "1" for b in _published("10110", 0x20)[1:])
        reads = rf_family._fitting_reads(tuple(_sf_frame(bits)), frequency_hz=FAN_HZ)
        assert [fit.key for read in reads for fit in read.fits] == ht12e

    def test_another_unit_is_not_this_remote(self):
        reads = rf_family._fitting_reads(tuple(_frame(unit=700.0)), frequency_hz=FAN_HZ)
        assert FAN not in [fit.key for read in reads for fit in read.fits]

    def test_a_longer_ht12e_class_frame_is_untouched(self):
        frame = _sf_frame("101101001110" * 2)
        assert FAN not in [
            fit.key
            for read in rf_family._fitting_reads(tuple(frame), frequency_hz=FAN_HZ)
            for fit in read.fits
        ]

    def test_the_gap_its_next_word_makes_is_the_chips(self, before):
        frame = _frame(gap_units=None)
        chip = rf_family.family_gap_us(frame, frequency_hz=FAN_HZ)
        before.undo()
        assert rf_family.family_gap_us(frame, frequency_hz=FAN_HZ) == chip


class TestTheIdentity:
    def test_a_card_per_switch_setting_and_a_row_per_button(self):
        found = rf_family.fixed_identity(_frame("10110", BUTTONS["off"]), frequency_hz=FAN_HZ)
        assert (found.family, found.remote, found.button) == (FAN, "16", "02")
        assert found.device_key == "DEV:RF:uc7078t:16"
        assert found.fingerprint == "RF:uc7078t:16:02"
        assert found.rolling is None
        other = rf_family.fixed_identity(_frame("00101", BUTTONS["off"]), frequency_hz=FAN_HZ)
        assert other.device_key == "DEV:RF:uc7078t:05"

    def test_two_receivers_read_one_identity(self):
        athom = rf_family.fixed_identity(
            _frame(mark_widening=20, short_spread=0.06, seed=1), frequency_hz=FAN_HZ
        )
        rm4 = rf_family.fixed_identity(
            _frame(mark_widening=60, unit=345.0, seed=2), frequency_hz=FAN_HZ - 400_000
        )
        assert athom is not None and athom == rm4

    def test_it_is_not_a_rolling_code(self):
        frame = _frame()
        assert rf_family.rolling_identity(frame, frequency_hz=FAN_HZ) is None
        assert rf_family.rolling_family(frame, frequency_hz=FAN_HZ) is None
        assert FAN not in rf_family.ROLLING_FAMILIES
        assert rf_registry.family(FAN).rolling is False
        row = MagicMock(medium="rf", raw_timings=frame, rf_frequency_hz=FAN_HZ)
        assert rf_send.rolling_row(row) is None

    def test_a_rolling_frame_has_no_fixed_identity(self):
        from custom_components.hair.tests.test_rf_family_mc64 import _frame as mc64

        assert rf_family.fixed_identity(mc64(), frequency_hz=FAN_HZ) is None
        assert rf_family.fixed_identity(
            _sf_frame("101101001110" * 2), frequency_hz=FAN_HZ
        ) is None
        assert rf_family.fixed_identity(None, frequency_hz=FAN_HZ) is None

    @pytest.mark.parametrize("button", list(BUTTONS))
    def test_the_rows_are_named(self, button):
        found = rf_family.fixed_identity(_frame(button=BUTTONS[button]), frequency_hz=FAN_HZ)
        name = rf_registry.row_name(found.fingerprint)
        assert name.text == WORDS[button]
        assert name.to_dict() == {
            "channel": None, "button": {"key": button}, "text": WORDS[button],
        }

    def test_the_rolling_families_are_the_ones_they_were(self):
        assert set(rf_family.ROLLING_FAMILIES) == {
            "keeloq", "mc64", "secplus_v1", "somfy_rts", "wistar",
        }


class TestTheRules:
    def test_a_fixed_code_may_have_an_identity_and_names(self):
        found = parse_map(_raw())
        assert found.identity is not None and found.names is not None
        assert found.rolling is False and found.counter is None

    def test_bits_are_read_only_from_a_reader_that_gives_them(self):
        raw = _raw()
        raw["reader"] = "secplus_v1"
        with pytest.raises(MapError, match="bits"):
            parse_map(raw)

    def test_a_bit_outside_the_frame_is_refused(self):
        raw = _raw()
        raw["on_bits"]["fields"]["button"]["bits"] = [6, 7, 8, 9, 10, 12]
        with pytest.raises(MapError, match="bit 12"):
            parse_map(raw)

    def test_the_identity_names_fields_the_bits_give(self):
        raw = _raw()
        del raw["on_bits"]["fields"]["address"]
        with pytest.raises(MapError, match="address"):
            parse_map(raw)

    def test_specific_to_names_families_of_the_same_reader(self):
        for other in ("mc64", "ev1527", "nothing"):
            raw = _raw()
            raw["specific_to"] = [other]
            with pytest.raises(MapError, match="specific_to"):
                rf_registry.check_maps({**rf_registry.families(), FAN: parse_map(raw)})

    def test_a_map_says_what_makes_a_frame_its_own(self):
        raw = _raw()
        del raw["on_bits"]
        with pytest.raises(MapError, match="on_bits"):
            parse_map(raw)


# ---------------------------------------------------------------------------
# Nothing a user already has moves
# ---------------------------------------------------------------------------


def _presses(switches="01101"):
    return [_frame(switches, code) * 4 for code in BUTTONS.values()]


def _state(store):
    return {
        device.fingerprint: sorted(
            (s.id, s.fingerprint, s.byte_hash, s.decoded_fingerprint, s.alias)
            for s in device.signals
        )
        for device in store.get_all_devices()
    }


@pytest.mark.asyncio
class TestNothingMoves:
    """A store made by a build before this one, then this build."""

    async def _old_store(self, fake_hass, before):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear_fan(fake_hass, monitor, _presses())
        before.undo()
        for cached in (rf_family._family_of, rf_family._fixed_identity):
            cached.cache_clear()
        return monitor, store

    async def test_what_the_old_build_filed(self, fake_hass, before):
        _, store = await self._old_store(fake_hass, before)
        (card,) = store.get_all_devices()
        assert card.fingerprint == "DEV:RF:25:h0"
        assert len(card.signals) == 6
        assert all(s.decoded_fingerprint is None for s in card.signals)

    async def test_every_button_pressed_again_lands_on_its_old_row(self, fake_hass, before):
        monitor, store = await self._old_store(fake_hass, before)
        was = _state(store)
        hits = {s.id: s.hit_count for d in store.get_all_devices() for s in d.signals}
        # Twice more, the second time as another receiver hears it.
        await _hear_fan(fake_hass, monitor, _presses())
        await _hear_fan(fake_hass, monitor, [
            _frame("01101", code, mark_widening=25, seed=3) * 4 for code in BUTTONS.values()
        ])
        assert _state(store) == was
        now = {s.id: s.hit_count for d in store.get_all_devices() for s in d.signals}
        assert set(now) == set(hits)
        assert all(now[row] > hits[row] for row in hits)

    async def test_it_is_the_same_after_a_restart(self, fake_hass, before):
        """Nothing at load reads a radio row again: no identity is
        stamped on an old row, and no row changes card."""
        from custom_components.hair.signal_store import _transform_loaded

        _, store = await self._old_store(fake_hass, before)
        was = _state(store)
        devices, _dismissed, dirty = _transform_loaded(store._serialize())
        again = {
            d.fingerprint: sorted(
                (s.id, s.fingerprint, s.byte_hash, s.decoded_fingerprint, s.alias)
                for s in d.signals
            )
            for d in devices.values()
        }
        assert again == was
        assert dirty is False

    async def test_its_triggers_and_its_remote_still_match(self, fake_hass, before):
        monitor, store = await self._old_store(fake_hass, before)
        (card,) = store.get_all_devices()
        # As Make a Remote minted them from the old rows.
        buttons = [
            IRTrigger(
                name=f"Signal {i}", signal_fingerprint=s.fingerprint, protocol=s.protocol,
                code=s.code, byte_hash=s.byte_hash,
                decoded_fingerprint=s.decoded_fingerprint, trigger_remote_id="remote-1",
            )
            for i, s in enumerate(card.signals, start=1)
        ]
        manager = monitor._trigger_manager
        await _hear_fan(fake_hass, monitor, _presses())
        heard = [call.kwargs or call.args for call in manager.on_signal_captured.call_args_list]
        assert len(heard) >= 6
        for signal, button in zip(card.signals, buttons, strict=True):
            new = rf_family.fixed_identity(
                signal.raw_timings, frequency_hz=signal.rf_frequency_hz
            )
            assert new is not None  # this build gives the press an identity
            # The press as this build hears it: the row's own fingerprint
            # and hash, and now a decoded identity the old button lacks.
            assert button.matches_signal(
                signal.fingerprint, signal.byte_hash, new.fingerprint, None,
            )
            others = [b for b in buttons if b is not button]
            assert not any(
                b.matches_signal(signal.fingerprint, signal.byte_hash, new.fingerprint, None)
                for b in others
            )

    async def test_its_rows_can_still_be_sent(self, fake_hass, before):
        _, store = await self._old_store(fake_hass, before)
        (card,) = store.get_all_devices()
        assert all(rf_send.rolling_row(s) is None for s in card.signals)

    async def test_a_remote_never_filed_gets_the_new_card(self, fake_hass, before):
        monitor, store = await self._old_store(fake_hass, before)
        was = _state(store)
        await _hear_fan(fake_hass, monitor, _presses("00101"))
        now = _state(store)
        assert now["DEV:RF:25:h0"] == was["DEV:RF:25:h0"]
        assert sorted(now) == ["DEV:RF:25:h0", "DEV:RF:uc7078t:05"]
        assert sorted(row[3] for row in now["DEV:RF:uc7078t:05"]) == sorted(
            f"RF:uc7078t:05:{code:02X}" for code in BUTTONS.values()
        )

    async def test_a_deleted_row_pressed_again_goes_to_the_new_card(self, fake_hass, before):
        """The one way a remote filed before ends up on two cards: the
        user deletes a row, and its button is then a code never filed."""
        monitor, store = await self._old_store(fake_hass, before)
        (card,) = store.get_all_devices()
        gone = card.signals[0]
        card.signals.remove(gone)
        await _hear_fan(fake_hass, monitor, _presses())
        now = _state(store)
        assert len(now["DEV:RF:25:h0"]) == 5
        assert len(now.get("DEV:RF:uc7078t:0D", [])) == 1


@pytest.mark.asyncio
class TestAFreshInstall:
    async def test_one_card_six_named_rows(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear_fan(fake_hass, monitor, _presses())
        (card,) = store.get_all_devices()
        assert card.fingerprint == "DEV:RF:uc7078t:0D"
        names = sorted(
            rf_registry.row_name(s.decoded_fingerprint).text for s in card.signals
        )
        assert names == sorted(WORDS.values())

    async def test_another_receiver_hits_the_same_rows(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear_fan(fake_hass, monitor, _presses())
        await _hear_fan(fake_hass, monitor, [
            _frame("01101", code, mark_widening=40, unit=345.0, seed=9) * 4
            for code in BUTTONS.values()
        ])
        (card,) = store.get_all_devices()
        assert len(card.signals) == 6


# ---------------------------------------------------------------------------
# Only on its own frequency
# ---------------------------------------------------------------------------


def _claimed(frame, frequency_hz) -> bool:
    return FAN in [
        fit.key
        for read in rf_family._fitting_reads(tuple(frame), frequency_hz=frequency_hz)
        for fit in read.fits
    ]


class TestItsOwnFrequency:
    @pytest.mark.parametrize("button", list(BUTTONS))
    def test_on_its_frequency_every_button_is_named(self, button):
        frame = _frame("01101", BUTTONS[button])
        assert rf_family.family_of(frame, frequency_hz=FAN_HZ).label == "UC7078T"
        found = rf_family.fixed_identity(frame, frequency_hz=FAN_HZ)
        assert found.fingerprint == f"RF:uc7078t:0D:{BUTTONS[button]:02X}"
        assert rf_registry.row_name(found.fingerprint).text == WORDS[button]

    @pytest.mark.parametrize("frequency_hz", [GATE_HZ, US_HZ, None])
    @pytest.mark.parametrize("button", list(BUTTONS))
    def test_anywhere_else_it_is_the_frame_it_always_was(
        self, button, frequency_hz, monkeypatch
    ):
        frame = _frame("01101", BUTTONS[button])
        now = rf_family.family_of(frame, frequency_hz=frequency_hz)
        assert now.label == "HT12E"
        assert rf_family.fixed_identity(frame, frequency_hz=frequency_hz) is None
        assert not _claimed(frame, frequency_hz)
        table = {k: v for k, v in rf_family.FAMILIES.items() if k != FAN}
        monkeypatch.setattr(rf_family, "FAMILIES", table)
        rf_family._family_of.cache_clear()
        assert rf_family.family_of(frame, frequency_hz=frequency_hz) == now

    def test_no_frequency_is_not_its_frequency(self):
        assert rf_family.family_of(_frame()).label == "HT12E"
        assert rf_family.fixed_identity(_frame()) is None

    def test_the_edge_of_its_band(self):
        frame = _frame()
        assert _claimed(frame, FAN_HZ - 2_000_000)
        assert _claimed(frame, FAN_HZ + 2_000_000)
        assert not _claimed(frame, FAN_HZ - 2_000_001)
        assert not _claimed(frame, FAN_HZ + 2_000_001)

    def test_a_frequency_that_is_not_a_number_is_not_known(self):
        for odd in ("303875000x", 0, -FAN_HZ, object()):
            assert not _claimed(_frame(), odd)

    def test_how_many_twelve_bit_codes_it_claims(self):
        """Over every twelve-bit code: none heard on 433.92 MHz, and on its
        own frequency the 192 its map describes (the first bit set, any
        of 32 switch settings, one of six buttons)."""
        counts = {GATE_HZ: 0, US_HZ: 0, FAN_HZ: 0}
        for code in range(1 << 12):
            frame = _sf_frame(f"{code:012b}", unit=340.0)
            for frequency_hz in counts:
                counts[frequency_hz] += _claimed(frame, frequency_hz)
        assert counts == {GATE_HZ: 0, US_HZ: 0, FAN_HZ: 192}

    def test_a_cached_answer_never_crosses_frequencies(self):
        frame = _frame()
        assert rf_family.fixed_identity(frame, frequency_hz=FAN_HZ) is not None
        assert rf_family.fixed_identity(frame, frequency_hz=GATE_HZ) is None
        assert rf_family.family_of(frame, frequency_hz=FAN_HZ).label == "UC7078T"
        assert rf_family.family_of(frame, frequency_hz=GATE_HZ).label == "HT12E"

    def test_a_stored_row_is_read_with_its_own_frequency(self):
        from custom_components.hair.websocket_api import _augment_rf_family

        frame = _frame("01101", BUTTONS["light"])
        rows = [
            {"medium": "rf", "raw_timings": frame, "rf_frequency_hz": FAN_HZ,
             "decoded_fingerprint": "RF:uc7078t:0D:01"},
            {"medium": "rf", "raw_timings": frame, "rf_frequency_hz": GATE_HZ,
             "decoded_fingerprint": None},
        ]
        _augment_rf_family(rows)
        fan, gate = rows
        assert fan["rf_family"]["label"] == "UC7078T"
        assert fan["rf_row_name"]["text"] == "Light"
        assert gate["rf_family"]["label"] == "HT12E"
        assert gate["rf_row_name"] is None

    def test_a_map_that_asks_for_a_frequency_names_its_own(self):
        raw = _raw()
        del raw["radio"]
        with pytest.raises(MapError, match="within_hz"):
            parse_map(raw)

    def test_a_map_without_it_claims_at_any_frequency(self):
        raw = _raw()
        del raw["on_bits"]["within_hz"]
        found = parse_map(raw)
        assert found.on_bits.within_hz is None
        assert found.heard_near(None) and found.heard_near(GATE_HZ)


@pytest.mark.asyncio
class TestHeardOnAnotherFrequency:
    async def test_on_433_it_files_as_an_ht12e_frame(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear(fake_hass, monitor, _presses(), frequency_hz=GATE_HZ)
        (card,) = store.get_all_devices()
        assert card.fingerprint == "DEV:RF:25:h0"
        assert len(card.signals) == 6
        assert all(s.decoded_fingerprint is None for s in card.signals)
        assert {s.rf_frequency_hz for s in card.signals} == {GATE_HZ}

    async def test_on_its_own_frequency_it_is_the_fan_remote(self, fake_hass):
        monitor, store = _monitor(fake_hass)
        _triggers(monitor)
        await _hear_fan(fake_hass, monitor, _presses())
        (card,) = store.get_all_devices()
        assert card.fingerprint == "DEV:RF:uc7078t:0D"
        assert {s.rf_frequency_hz for s in card.signals} == {FAN_HZ}


class TestABadMapIsNamed:
    def test_the_error_carries_the_family(self):
        raw = _raw()
        raw["specific_to"] = ["nothing"]
        with pytest.raises(MapError) as err:
            rf_registry.check_maps({**rf_registry.families(), FAN: parse_map(raw)})
        assert err.value.key == FAN

    def test_the_folder_skips_only_that_map(self, tmp_path, caplog):
        for name in ("ht12e", "came", FAN):
            raw = _raw(name)
            if name == FAN:
                raw["specific_to"] = ["ht12e", "nothing"]
            (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
        found = rf_registry.load_maps(tmp_path)
        assert sorted(found) == ["came", "ht12e"]
        assert "uc7078t.yaml was skipped" in caplog.text
