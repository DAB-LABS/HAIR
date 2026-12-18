"""The replay check for rolling-code presses.

A rolling-code remote (KeeLoq, Somfy RTS) changes part of its code on
every press. HAIR files such a press by its fixed part, so a recording of
one earlier press would otherwise look like a fresh press of that button
and fire its triggers. This check drops the simplest replay:

- **KeeLoq:** a press whose encrypted word equals one of the last few seen
  for that button.
- **Somfy RTS:** a press whose counter is not ahead of the last one seen
  for that remote: the same counter, or one behind it. One Somfy remote
  shares one counter across its buttons, so it is kept per remote. The
  counter is 16 bits and wraps, so "ahead" is up to half its range. A press
  far ahead (a remote pressed many times out of range) is accepted and
  moves the memory on: a recording of an earlier press is always behind
  the newest one seen, so this never lets a replay through, and a remote
  can't get stuck.
- **Security+ 1.0:** the same rule as Somfy, per remote, on its 32-bit
  rolling code.
- **MC64:** the same rule as Somfy, on its 16-bit counter, per channel:
  each channel of one remote keeps its own counter.

Which rule a family gets is in its map (``rf_registry``): a counter
with its size and what keeps one, or a number of recent words. A family
whose map turns the check off (Wistar: half its 8-bit counter's range
is 127 presses, which a remote used out of earshot soon passes) is not
judged here; syncing the remote is what judges it.

It runs once per press (a voted burst), never per frame: a press repeats
its own word, and the repeats must not refuse the press.

The memory is in this process only: never stored, shown or logged. A
restart empties it, so the first replay after a restart is let through.
A KeeLoq seed word (all four buttons, sent to pair a receiver) repeats by
design and is never checked. A button held down repeats its own rolling
part; that is one press, dropped quietly, not a replay (``HELD``).
"""
from __future__ import annotations

import collections
import hashlib
from typing import Any

from . import rf_registry

# How many recent KeeLoq words are kept per button (its map's
# ``rolling.recent_words``).
KEELOQ_RECENT = rf_registry.family("keeloq").recent_words
# How many remotes the memory keeps before it forgets the oldest.
MAX_REMOTES = 512
# The same rolling part again within this many seconds of when it was
# last heard is one press held down, not a replay.
HELD_S = 2.0


def _digest(value: int) -> bytes:
    return hashlib.sha256(value.to_bytes(8, "little", signed=False)).digest()[:8]


# What the check says about a press.
NEW = "new"  # a press not heard before: it goes on
HELD = "held"  # more of a press just heard (a button held down): dropped quietly
REPLAY = "replay"  # an earlier press played back: dropped, and said so


class RollingReplay:
    """Per-remote memory of the rolling parts seen, for one HAIR instance."""

    def __init__(self) -> None:
        # Per KeeLoq button: the recent words, and when the newest one was
        # last heard.
        self._keeloq: collections.OrderedDict[
            tuple[str, str], tuple[collections.deque[bytes], float]
        ] = collections.OrderedDict()
        # Per Somfy remote: the last counter, and when it was last heard.
        self._somfy: collections.OrderedDict[str, tuple[int, float]] = (
            collections.OrderedDict()
        )
        # Per Security+ 1.0 remote or fixed code: the last rolling code, and when.
        self._secplus: collections.OrderedDict[str, tuple[int, float]] = (
            collections.OrderedDict()
        )
        # Per MC64 remote and channel: the last counter, and when.
        self._mc64: collections.OrderedDict[str, tuple[int, float]] = (
            collections.OrderedDict()
        )
        # The same memories by family, which is how the check finds them;
        # a family a new map adds gets its own here.
        self._words: dict[str, collections.OrderedDict] = {"keeloq": self._keeloq}
        self._counters: dict[str, collections.OrderedDict] = {
            "somfy_rts": self._somfy, "secplus_v1": self._secplus, "mc64": self._mc64,
        }

    def check(self, identity: Any, now: float, *, record: bool = True) -> str:
        """``NEW``, ``HELD`` or ``REPLAY`` for one press, recording it.

        With ``record`` False it only answers, and remembers nothing: the
        receiver's callback asks it for each frame before the burst's
        vote, which is the one that records the press (GH #368).

        ``identity`` is an ``rf_family.RollingIdentity`` and ``now`` a
        monotonic time in seconds. A press with no rolling part to read, a
        seed word, or a family this check does not know is ``NEW``.

        The same rolling part again within ``HELD_S`` of when it was last
        heard is one press held down: a held KeeLoq button repeats its word
        (with RPT set after the first), and a held Somfy button its
        counter, and the receiver can deliver them as separate bursts.
        """
        rolling = getattr(identity, "rolling", None)
        if rolling is None or getattr(identity, "seed", False):
            return NEW
        found = rf_registry.family(getattr(identity, "family", None))
        if found is None:
            return NEW
        if found.recent_words is not None:
            return self._check_words(
                self._words.setdefault(found.key, collections.OrderedDict()),
                (identity.remote, identity.button), rolling, now,
                found.recent_words, record,
            )
        rule = found.counter
        if rule is None or not rule.unsynced_check:
            return NEW
        # A channel's remote is the address and the channel: one counter
        # each, unless the map says the whole remote shares one.
        remote = rf_registry.counter_key(found.key, identity.remote)
        memory = self._counters.setdefault(found.key, collections.OrderedDict())
        return self._check_counter(memory, remote, rolling, now, rule.modulo, record)

    def _check_words(
        self, memory: collections.OrderedDict, key: tuple[str, str],
        rolling: int, now: float, recent: int, record: bool = True,
    ) -> str:
        word = _digest(rolling)
        entry = memory.get(key)
        if entry is None:
            seen: collections.deque[bytes] = collections.deque(maxlen=recent)
        else:
            seen, heard_at = entry
            if seen and seen[-1] == word and now - heard_at < HELD_S:
                if record:
                    memory[key] = (seen, now)
                return HELD
            if word in seen:
                return REPLAY
        if not record:
            return NEW
        seen.append(word)
        memory[key] = (seen, now)
        memory.move_to_end(key)
        self._trim(memory)
        return NEW

    def _check_counter(
        self,
        memory: collections.OrderedDict[str, tuple[int, float]],
        remote: str,
        counter: int,
        now: float,
        modulo: int,
        record: bool = True,
    ) -> str:
        """A counter that only goes up (Somfy, Security+): equal within
        ``HELD_S`` is held, behind or equal is a replay, and anything
        ahead up to half the range is a new press."""
        entry = memory.get(remote)
        if entry is not None:
            last, heard_at = entry
            if counter == last and now - heard_at < HELD_S:
                if record:
                    memory[remote] = (last, now)
                return HELD
            ahead = (counter - last) % modulo
            if not 1 <= ahead <= modulo // 2 - 1:
                return REPLAY
        if not record:
            return NEW
        memory[remote] = (counter, now)
        memory.move_to_end(remote)
        self._trim(memory)
        return NEW

    @staticmethod
    def _trim(memory: collections.OrderedDict) -> None:
        while len(memory) > MAX_REMOTES:
            memory.popitem(last=False)
