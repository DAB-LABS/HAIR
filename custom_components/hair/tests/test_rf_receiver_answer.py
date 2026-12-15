"""What HAIR answers a radio receiver for each capture (GH #368).

Home Assistant core#196465 (2027.1) writes a radio receiver's state only
when at least one subscriber returns True: "the signal is a frame meant
for your integration". Older versions ignore the answer. HAIR answers in
the subscription callback itself:

- True for a press whose identity HAIR knows (a trigger, a Device's
  command, the echo of HAIR's own send), every frame of it by default;
- True for a frame with at least ``RF_UNREAD_MIN_EDGES`` body edges while
  a window HAIR opened on that radio receiver is open (the user asked
  HAIR to listen); an infrared Listen never counts;
- False for a rolling code heard before (a replay), a code only the
  Sniffer knows, a new code or shorter noise with no HAIR window open,
  a frame whose burst cannot vote yet, and half of a Security+ word on
  its own;
- False if anything in the check raises; the capture goes on as before.

The answer only reads: it fires nothing, counts nothing and moves no
rolling-code memory, so what HAIR does with the capture is unchanged.
Every code here is made up or from HAIR's own test fixtures; the noise is
generated.
"""
from __future__ import annotations

import types
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hair import rf_frames
from custom_components.hair.rf_family import rolling_identity
from custom_components.hair.rf_replay import HELD, NEW, REPLAY, RollingReplay
from custom_components.hair.tests.test_rf_family_keeloq import _bits as _kl_bits
from custom_components.hair.tests.test_rf_family_keeloq import _capture as _kl_capture
from custom_components.hair.tests.test_rf_hear import (
    RECEIVER,
    _monitor,
    _signed,
    _state,
)

ALWAYS_ON = "radio_frequency.always_on_receiver"


def _kl_press(hopping: int) -> list[int]:
    return _kl_capture(_kl_bits(hopping=hopping))


def _signal(timings: list[int]) -> types.SimpleNamespace:
    return types.SimpleNamespace(timings=list(timings), frequency=None, modulation=None)


def _capturing(fake_hass, *, capturing: bool = True) -> None:
    fake_hass.states.get = MagicMock(return_value=_state(
        RECEIVER, capturing=capturing, capture_phase="listening" if capturing else "idle",
        frequency_hz=433_920_000,
    ))


def _answer(monitor, timings, receiver=RECEIVER, now=1_000.0):
    with patch("custom_components.hair.signal_monitor.time.monotonic", return_value=now), \
            patch("custom_components.hair.signal_monitor.time.time", return_value=now):
        return monitor._on_rf_signal(_signal(timings), receiver)


def _knows(*identities):
    """A trigger manager that recognizes captures by any of these
    identities (S/L fingerprint, frame hash or decoded fingerprint)."""
    manager = MagicMock()
    manager.on_signal_captured = MagicMock(return_value=[])

    def recognizes(fingerprint, **kw):
        return bool({fingerprint, kw.get("byte_hash"), kw.get("decoded_fingerprint")}
                    & set(identities))

    manager.recognizes = MagicMock(side_effect=recognizes)
    return manager


@pytest.fixture
def keyfob_capture():
    import json

    from custom_components.hair.tests.test_rf_hear import FIXTURE

    captures = json.loads(FIXTURE.read_text(encoding="utf-8"))["captures"]
    return _signed(captures[0]["pulses"])


# ---------------------------------------------------------------------------
# The read-only pieces
# ---------------------------------------------------------------------------


class TestReplayPeek:
    def test_a_peek_moves_nothing(self):
        replay = RollingReplay()
        press = rolling_identity(_kl_frame(11))
        assert replay.check(press, 1.0, record=False) == NEW
        assert replay.check(press, 1.1, record=False) == NEW
        assert replay.check(press, 1.2) == NEW
        assert replay.check(press, 1.3, record=False) == HELD
        # The HELD peek did not restamp the press: its time is still 1.2.
        assert [heard_at for _seen, heard_at in replay._keeloq.values()] == [1.2]
        assert replay.check(press, 30.0, record=False) == REPLAY
        # The real check after the peeks sees the same as before them.
        assert replay.check(press, 30.0) == REPLAY

    def test_counters_too(self):
        from custom_components.hair.tests.test_rf_family_somfy import _frame, _plain

        replay = RollingReplay()
        ahead = rolling_identity(_frame(_plain(rolling=0x0020)))
        behind = rolling_identity(_frame(_plain(rolling=0x0010)))
        assert replay.check(ahead, 1.0) == NEW
        assert replay.check(behind, 5.0, record=False) == REPLAY
        assert replay.check(ahead, 9.0, record=False) == REPLAY
        assert replay._somfy[ahead.remote][0] == 0x0020


def _kl_frame(hopping: int) -> list[int]:
    analysis = rf_frames.analyze(_kl_press(hopping))
    return list(analysis.frame)


# ---------------------------------------------------------------------------
# A whole press in one capture (a capture window, the RM4 Pro)
# ---------------------------------------------------------------------------


class TestWholePress:
    def test_a_code_a_trigger_knows(self, fake_hass, keyfob_capture):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, keyfob_capture) is True

    def test_a_code_only_the_sniffer_knows(self, fake_hass, keyfob_capture):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        monitor._trigger_manager = _knows()
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, keyfob_capture) is False

    def test_any_code_while_hairs_window_is_open(self, fake_hass, keyfob_capture):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=True)
        monitor.window_opened(RECEIVER)
        monitor._trigger_manager = _knows()
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, keyfob_capture) is True

    def test_a_window_another_tool_opened_does_not_count(self, fake_hass, keyfob_capture):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=True)
        monitor._trigger_manager = _knows()
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, keyfob_capture) is False

    def test_static_even_with_the_window_open(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=True)
        monitor.window_opened(RECEIVER)
        monitor._trigger_manager = _knows()
        assert _answer(monitor, [300, -9_000] * 10 + [300]) is False

    def test_with_no_trigger_manager(self, fake_hass, keyfob_capture):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        monitor._trigger_manager = None
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, keyfob_capture) is False

    def test_a_check_that_raises_answers_false_and_the_press_goes_on(
        self, fake_hass, keyfob_capture
    ):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        manager = _knows()
        manager.recognizes = MagicMock(side_effect=RuntimeError("boom"))
        monitor._trigger_manager = manager
        tasks = []
        fake_hass.async_create_task = MagicMock(side_effect=tasks.append)
        assert _answer(monitor, keyfob_capture) is False
        assert len(tasks) == 1  # the press still went down the pipeline
        tasks[0].close()


class TestRollingCodes:
    def test_a_new_press_of_a_known_rolling_remote(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        press = _kl_press(11)
        identity = rolling_identity(rf_frames.analyze(press).frame)
        monitor._trigger_manager = _knows(identity.fingerprint)
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, press, now=1_000.0) is True

    def test_its_held_repeat(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        press = _kl_press(11)
        identity = rolling_identity(rf_frames.analyze(press).frame)
        monitor._trigger_manager = _knows(identity.fingerprint)
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, press, now=1_000.0) is True
        assert _answer(monitor, press, now=1_000.5) is True

    def test_a_replay_is_not_recognized(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        press = _kl_press(11)
        identity = rolling_identity(rf_frames.analyze(press).frame)
        monitor._trigger_manager = _knows(identity.fingerprint)
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, press, now=1_000.0) is True
        assert _answer(monitor, _kl_press(22), now=1_010.0) is True
        assert _answer(monitor, press, now=1_020.0) is False

    def test_a_replay_even_with_the_window_open(self, fake_hass):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=True)
        monitor.window_opened(RECEIVER)
        monitor._trigger_manager = _knows()
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert _answer(monitor, _kl_press(11), now=1_000.0) is True
        assert _answer(monitor, _kl_press(11), now=1_020.0) is False


# ---------------------------------------------------------------------------
# One frame per capture (an always-on receiver)
# ---------------------------------------------------------------------------


class TestOneFramePerCapture:
    def _frames(self, capture):
        """The capture cut into one-frame captures, as an always-on
        receiver with a short idle hands them over."""
        pieces = rf_frames.split_frames(capture)
        return [_signed(list(piece.edges)) for piece in pieces]

    def _same_code(self, capture):
        """The one-frame captures that read as the press's own code."""
        analysis = rf_frames.analyze(capture)
        return [
            f for f in self._frames(capture)
            if any(rf_frames.frame_fingerprint(parts) == analysis.fingerprint
                   for _piece, parts in rf_frames.bodied_pieces(rf_frames.split_frames(f)))
        ]

    def _monitor(self, fake_hass):
        from custom_components.hair.tests.test_rf_always_on import FakeLoop
        from custom_components.hair.tests.test_rf_always_on import _monitor as _ao_monitor

        monitor, store = _ao_monitor(fake_hass, FakeLoop())
        fake_hass.states.get = MagicMock(return_value=_state(ALWAYS_ON))
        monitor.rf_always_on.attach(ALWAYS_ON)
        return monitor, store

    def test_every_frame_of_a_known_press(self, fake_hass, keyfob_capture):
        monitor, _store = self._monitor(fake_hass)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        frames = self._frames(keyfob_capture)
        assert len(frames) >= 3
        answers = [_answer(monitor, f, ALWAYS_ON, now=1_000.0 + i * 0.03)
                   for i, f in enumerate(frames)]
        # Every frame that reads as the press's code says so once its burst
        # can vote; a frame the air damaged reads as another code and
        # doesn't.
        same = [
            answer for frame, answer in zip(frames, answers, strict=True)
            if any(rf_frames.frame_fingerprint(parts) == analysis.fingerprint
                   for _piece, parts in rf_frames.bodied_pieces(rf_frames.split_frames(frame)))
        ]
        assert len(same) >= 3
        assert same[0] is False and all(same[1:])

    def test_a_lone_frame_of_a_known_code(self, fake_hass, keyfob_capture):
        """One frame alone is dropped as lone when its burst ends, so it
        answers False: the answer matches what HAIR does with it."""
        monitor, _store = self._monitor(fake_hass)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        frame = self._same_code(keyfob_capture)[0]
        assert _answer(monitor, frame, ALWAYS_ON) is False

    def test_an_unknown_code_with_the_window_closed(self, fake_hass, keyfob_capture):
        monitor, _store = self._monitor(fake_hass)
        monitor._trigger_manager = _knows()
        frames = self._frames(keyfob_capture)
        assert not any(_answer(monitor, f, ALWAYS_ON, now=1_000.0 + i * 0.03)
                       for i, f in enumerate(frames))

    def test_any_frame_with_a_body_while_the_window_is_open(self, fake_hass, keyfob_capture):
        monitor, _store = self._monitor(fake_hass)
        monitor._trigger_manager = _knows()
        monitor.rf_always_on.window(ALWAYS_ON).open("multiple", 60)
        frames = self._same_code(keyfob_capture)
        assert _answer(monitor, frames[0], ALWAYS_ON) is False  # lone so far
        assert _answer(monitor, frames[1], ALWAYS_ON) is True
        # A piece with no body is static, window or not.
        assert _answer(monitor, [456, -12_851], ALWAYS_ON) is False

    def test_a_short_frame_in_the_window_is_not_recognized(self, fake_hass):
        """Noise never answers True: in HAIR's window a frame must be long
        enough to be a remote's."""
        monitor, _store = self._monitor(fake_hass)
        monitor._trigger_manager = _knows()
        monitor.rf_always_on.window(ALWAYS_ON).open("multiple", 60)
        short = [300, -900, 900, -300] * 6 + [300, -9_000]
        assert rf_frames.bodied_pieces(rf_frames.split_frames(short))
        assert _answer(monitor, short, ALWAYS_ON) is False

    def test_the_repeat_switch(self, fake_hass, keyfob_capture):
        """One switch for a press's later frames: True as the first
        (the default), or False after the first."""
        analysis = rf_frames.analyze(keyfob_capture)
        frames = self._same_code(keyfob_capture)[:4]
        for switch, expected in (
            (True, [False, True, True, True]), (False, [False, True, False, False]),
        ):
            monitor, _store = self._monitor(fake_hass)
            monitor._trigger_manager = _knows(analysis.fingerprint)
            with patch("custom_components.hair.signal_monitor.RF_RECEIVER_REPEATS_RECOGNIZED",
                       switch):
                answers = [_answer(monitor, f, ALWAYS_ON, now=1_000.0 + i * 0.05)
                           for i, f in enumerate(frames)]
                # A new press of the same code, after the silence.
                again = _answer(monitor, frames[0], ALWAYS_ON, now=1_005.0)
            assert answers == expected
            assert again is True

    def test_a_replayed_rolling_frame(self, fake_hass):
        monitor, _store = self._monitor(fake_hass)
        press = _kl_press(11)
        identity = rolling_identity(rf_frames.analyze(press).frame)
        monitor._trigger_manager = _knows(identity.fingerprint)
        # The press was heard and voted before (the burst's own check).
        monitor._rf_replay.check(identity, 900.0)
        monitor._rf_replay.check(rolling_identity(_kl_frame(22)), 910.0)
        frames = self._same_code(press)
        assert len(frames) >= 2
        assert not any(_answer(monitor, f, ALWAYS_ON, now=1_000.0) for f in frames)

    def test_the_same_rolling_frames_unheard(self, fake_hass):
        """The control for the replay test: the same frames, not heard
        before, answer True once the burst can vote."""
        monitor, _store = self._monitor(fake_hass)
        press = _kl_press(11)
        identity = rolling_identity(rf_frames.analyze(press).frame)
        monitor._trigger_manager = _knows(identity.fingerprint)
        assert any(_answer(monitor, f, ALWAYS_ON, now=1_000.0)
                   for f in self._same_code(press))

    def test_a_frame_answers_without_moving_the_replay_memory(self, fake_hass):
        monitor, _store = self._monitor(fake_hass)
        press = _kl_press(11)
        identity = rolling_identity(rf_frames.analyze(press).frame)
        monitor._trigger_manager = _knows(identity.fingerprint)
        frame = self._same_code(press)[0]
        _answer(monitor, frame, ALWAYS_ON, now=1_000.0)
        # Nothing recorded by the answer: the burst's vote, at its second
        # agreeing copy, is what records the press.
        assert monitor._rf_replay.check(identity, 1_000.0, record=False) == NEW


class TestTheSubscription:
    def test_the_receivers_callback_returns_the_answer(self, fake_hass):
        from custom_components.hair import rf_receive

        answers = []
        subscriber = rf_receive.RfReceiverTracker(
            fake_hass, lambda signal, rid: answers.append(rid) or True
        )
        captured = {}

        def subscribe(hass, entity_id, callback):
            captured[entity_id] = callback
            return lambda: None

        with patch.dict("sys.modules", {
            "homeassistant.components.radio_frequency": types.SimpleNamespace(
                async_subscribe_receiver=subscribe
            ),
        }):
            fake_hass.states.get = MagicMock(return_value=None)
            subscriber._subscribe(RECEIVER)
        assert captured[RECEIVER](_signal([1, -1])) is True
        assert answers == [RECEIVER]


# ---------------------------------------------------------------------------
# Windows: radio counts only a window HAIR opened on that radio receiver
# ---------------------------------------------------------------------------


def _noise_hour(count: int = 2000, seed: int = 368) -> list[list[int]]:
    """Made-up receiver noise of the shape an always-on 433 MHz board
    reports with nobody pressing anything: short runs of random marks and
    spaces between long silences. Nearly every capture has a body, none
    long enough to be a remote's, and none votes."""
    import random

    rng = random.Random(seed)
    captures = []
    for _ in range(count):
        out: list[int] = []
        for _run in range(rng.randint(1, 8)):
            for _pair in range(rng.randint(12, 22)):
                out += [rng.randint(60, 900), -rng.randint(60, 1_500)]
            out[-1] = -rng.randint(20_000, 80_000)
        out.append(rng.randint(60, 900))
        captures.append(out)
    return captures


class TestWindows:
    def _always_on(self, fake_hass):
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        return TestOneFramePerCapture()._monitor(fake_hass)

    def test_the_noise_is_what_it_should_be(self):
        """The control: the made-up noise has bodies (the old window rule
        said yes to nearly all of it), none past the bar, and no vote."""
        from custom_components.hair.const import RF_UNREAD_MIN_EDGES

        noise = _noise_hour()
        bodied = [rf_frames.bodied_pieces(rf_frames.split_frames(c)) for c in noise]
        assert sum(1 for b in bodied if b) >= 0.95 * len(noise)
        assert not any(len(p.body) >= RF_UNREAD_MIN_EDGES for b in bodied for _x, p in b)
        assert not any(rf_frames.vote(b) for b in bodied)

    @pytest.mark.parametrize("listen_on", [None, ALWAYS_ON])
    def test_an_infrared_listen_never_makes_noise_answer(self, fake_hass, listen_on):
        """A code-editor or Fix Listen (on every receiver or on this one)
        forwards only Pronto codes: radio noise never answers True for it."""
        monitor, _store = self._always_on(fake_hass)
        monitor._trigger_manager = _knows()
        monitor.listen_opened(listen_on)
        noise = _noise_hour()
        answers = [_answer(monitor, c, ALWAYS_ON, now=1_000.0 + i * 0.3)
                   for i, c in enumerate(noise)]
        assert answers.count(True) == 0
        # And frame by frame, as a press of its own, whatever its burst holds.
        for capture in noise[:300]:
            for piece, parts in rf_frames.bodied_pieces(rf_frames.split_frames(capture)):
                assert monitor._rf_answer(
                    rf_frames.capture_of_piece(piece, parts), ALWAYS_ON
                ) is False

    def test_the_software_window_still_has_its_bar(self, fake_hass):
        monitor, _store = self._always_on(fake_hass)
        monitor._trigger_manager = _knows()
        monitor.rf_always_on.window(ALWAYS_ON).open("multiple", 60)
        assert not any(_answer(monitor, c, ALWAYS_ON, now=1_000.0 + i * 0.3)
                       for i, c in enumerate(_noise_hour()))

    def test_a_hair_capture_window_has_the_bar_too(self, fake_hass):
        from custom_components.hair.tests.test_rf_always_on import FakeLoop
        from custom_components.hair.tests.test_rf_always_on import _monitor as _ao_monitor

        monitor, _store = _ao_monitor(fake_hass, FakeLoop())
        _capturing(fake_hass, capturing=True)
        monitor.window_opened(RECEIVER)
        monitor._trigger_manager = _knows()
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        assert not any(_answer(monitor, c, now=1_000.0 + i * 0.3)
                       for i, c in enumerate(_noise_hour(300)))

    def test_an_infrared_listen_on_a_windowed_receiver(self, fake_hass, keyfob_capture):
        """A remote's whole press, unknown to HAIR, with only an infrared
        Listen open: False. The same press in a HAIR capture window: True."""
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=True)
        monitor._trigger_manager = _knows()
        fake_hass.async_create_task = MagicMock(side_effect=lambda c: c.close())
        monitor.listen_opened(None)
        assert _answer(monitor, keyfob_capture) is False
        monitor.window_opened(RECEIVER)
        assert _answer(monitor, keyfob_capture, now=1_010.0) is True


# ---------------------------------------------------------------------------
# Raises: the answer is False, and the capture still goes on
# ---------------------------------------------------------------------------


class TestRaises:
    def test_a_frame_that_cannot_be_read_still_joins_its_burst(
        self, fake_hass, keyfob_capture
    ):
        monitor, _store = TestOneFramePerCapture()._monitor(fake_hass)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        frames = TestOneFramePerCapture()._same_code(keyfob_capture)
        with patch("custom_components.hair.rf_frames.capture_of_piece",
                   side_effect=RuntimeError("unreadable")):
            assert _answer(monitor, frames[0], ALWAYS_ON) is False
            assert _answer(monitor, frames[1], ALWAYS_ON) is False
        assert monitor._rf_assembler(ALWAYS_ON).frames_of(analysis.fingerprint) == 2

    def test_a_raise_in_the_pipeline_keeps_the_answer(self, fake_hass, keyfob_capture):
        monitor, _store = _monitor(fake_hass)
        _capturing(fake_hass, capturing=False)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        monitor._emit_rf = MagicMock(side_effect=RuntimeError("downstream"))
        assert _answer(monitor, keyfob_capture) is True
        monitor._emit_rf.assert_called_once()

    def test_the_answers_own_guard(self, fake_hass, keyfob_capture):
        """A raise in the answer's own steps (not in ``recognizes``,
        which guards itself) answers False."""
        monitor, _store = _monitor(fake_hass)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        with patch("custom_components.hair.rf_family.rolling_identity",
                   side_effect=RuntimeError("no read")):
            assert monitor._rf_answer(analysis, RECEIVER) is False
        assert monitor._rf_answer(analysis, RECEIVER) is True


# ---------------------------------------------------------------------------
# The counter peeks move nothing
# ---------------------------------------------------------------------------


def _counter(family: str, remote: str, rolling: int) -> types.SimpleNamespace:
    return types.SimpleNamespace(family=family, remote=remote, rolling=rolling, seed=False)


class TestCounterPeeks:
    @pytest.mark.parametrize("family, memory", [
        ("somfy_rts", "_somfy"), ("secplus_v1", "_secplus"),
    ])
    def test_new_is_not_stored(self, family, memory):
        replay = RollingReplay()
        assert replay.check(_counter(family, "r1", 0x40), 1.0, record=False) == NEW
        assert getattr(replay, memory) == {}

    @pytest.mark.parametrize("family, memory", [
        ("somfy_rts", "_somfy"), ("secplus_v1", "_secplus"),
    ])
    def test_ahead_is_not_stored(self, family, memory):
        replay = RollingReplay()
        assert replay.check(_counter(family, "r1", 0x40), 1.0) == NEW
        assert replay.check(_counter(family, "r1", 0x41), 5.0, record=False) == NEW
        assert dict(getattr(replay, memory)) == {"r1": (0x40, 1.0)}

    @pytest.mark.parametrize("family, memory", [
        ("somfy_rts", "_somfy"), ("secplus_v1", "_secplus"),
    ])
    def test_held_is_not_restamped(self, family, memory):
        replay = RollingReplay()
        assert replay.check(_counter(family, "r1", 0x40), 1.0) == NEW
        assert replay.check(_counter(family, "r1", 0x40), 1.5, record=False) == HELD
        assert dict(getattr(replay, memory)) == {"r1": (0x40, 1.0)}
        # Restamped, it would still be HELD at 2.9; it is not.
        assert replay.check(_counter(family, "r1", 0x40), 3.2, record=False) == REPLAY


# ---------------------------------------------------------------------------
# Repeats are per receiver
# ---------------------------------------------------------------------------


class TestRepeatKey:
    def test_another_receivers_first_frame(self, fake_hass, keyfob_capture):
        """With the switch off, a press heard on one receiver does not mute
        the same press's first answer on another."""
        monitor, _store = _monitor(fake_hass)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        with patch("custom_components.hair.signal_monitor.RF_RECEIVER_REPEATS_RECOGNIZED",
                   False):
            assert monitor._rf_answer(analysis, RECEIVER) is True
            assert monitor._rf_answer(analysis, RECEIVER) is False
            assert monitor._rf_answer(analysis, "radio_frequency.second") is True


# ---------------------------------------------------------------------------
# A HAIR Device's radio command, through the real store
# ---------------------------------------------------------------------------


class TestDeviceCommand:
    def test_a_devices_radio_command(self, fake_hass, keyfob_capture):
        from custom_components.hair.const import MEDIUM_RF, RF_PROTOCOL
        from custom_components.hair.models import (
            CommandCategory,
            CommandSource,
            IRCommand,
            IRDevice,
        )
        from custom_components.hair.storage import HAIRStore
        from custom_components.hair.tests.test_device_manager import _FakeStore

        analysis = rf_frames.analyze(keyfob_capture)
        command = IRCommand(
            id="c1", name="Button 1 on", category=CommandCategory.CUSTOM,
            source=CommandSource.CAPTURED, protocol=RF_PROTOCOL, code=None,
            raw_timings=list(analysis.frame),
        )
        command.medium = MEDIUM_RF
        command.byte_hash = analysis.frame_hash
        with patch("custom_components.hair.storage._HAIRDeviceStore", _FakeStore):
            hair = HAIRStore(fake_hass)
            hair._loaded = True
            hair.add_device(IRDevice(
                id="dev1", name="Plug", device_type="custom",
                emitter_entity_ids=[], commands=[command],
            ))
        monitor, _store = _monitor(fake_hass)
        monitor._hair_store = hair
        monitor._trigger_manager = _knows()
        assert monitor._rf_answer(analysis, RECEIVER) is True
        other = rf_frames.analyze(_kl_press(11))
        assert monitor._rf_answer(other, RECEIVER) is False


class TestOneCaptureTwoCodes:
    def test_any_frame_of_the_capture_answers(self, fake_hass, keyfob_capture):
        """A capture on a one-frame receiver that holds a frame of another
        code beside a frame of a known press answers for the press."""
        monitor, _store = TestOneFramePerCapture()._monitor(fake_hass)
        analysis = rf_frames.analyze(keyfob_capture)
        monitor._trigger_manager = _knows(analysis.fingerprint)
        frames = TestOneFramePerCapture()._same_code(keyfob_capture)
        assert _answer(monitor, frames[0], ALWAYS_ON) is False
        other = _noise_hour(1, seed=7)[0]
        mixed = [*other, -30_000, *frames[1]]
        pieces = rf_frames.bodied_pieces(rf_frames.split_frames(mixed))
        assert len({rf_frames.frame_fingerprint(p) for _x, p in pieces}) >= 2
        assert rf_frames.vote(pieces) is None
        assert _answer(monitor, mixed, ALWAYS_ON) is True
