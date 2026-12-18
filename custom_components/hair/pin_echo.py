"""Which receivers may not claim a pinned relay's echo (GH #378).

A pin's Ignore echoes box, checked by default, keeps today's echo
defense: every receiver may claim the relay's echo, so the remote never
hears its own send and repeats it. Unchecked, the user has told us the
remote's receivers cannot hear the device's emitter. Their captures of
the relayed button are then the handset again, not the relay coming
back, and must reach the remote at once instead of being swallowed for
the ticket's two seconds or so.

So an unchecked pin's relay carries the remote's receivers with it, and
the echo ticket that send mints will not claim on them: not by its
identity budget, not by the post-send guard, not by the garbled-echo
swallow. Every other receiver claims as before, and so does every other
send, the same device's included.

THE WIRE. A relay runs as its own task (``RetransmitDispatcher._run``)
and reaches ``SignalMonitor.record_send`` through the device's whole
send stack: a stored command, a grouped command's steps, a radio row,
a matrix cell. Rather than thread one more argument through every one
of those signatures, the trigger manager sets this context variable for
the length of the relay, and the two places that mint tickets read it.
A context variable is task-local: a send from the panel, a script or
another pin's task never sees it.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final

# Every receiver: an unchecked pin on a remote with no receiver scope,
# which hears on any receiver, so any receiver may be hearing the handset.
ALL_RECEIVERS: Final = "*"

NoClaimOn = frozenset[str] | str | None

_NO_CLAIM_ON: ContextVar[NoClaimOn] = ContextVar("hair_echo_no_claim_on", default=None)


def no_claim_on_for(receiver_scope: list[str]) -> frozenset[str] | str:
    """The receivers an unchecked pin's relay may not be claimed on."""
    return frozenset(receiver_scope) if receiver_scope else ALL_RECEIVERS


@contextmanager
def relaying_with_echoes_heard(no_claim_on: NoClaimOn) -> Iterator[None]:
    """Mark the sends made inside as an unchecked pin's relay."""
    token = _NO_CLAIM_ON.set(no_claim_on)
    try:
        yield
    finally:
        _NO_CLAIM_ON.reset(token)


def current_no_claim_on() -> NoClaimOn:
    """What the ticket being minted now may not claim on, if anything."""
    return _NO_CLAIM_ON.get()


def may_claim(no_claim_on: NoClaimOn, receiver_entity_id: str | None) -> bool:
    """May a ticket carrying ``no_claim_on`` claim on this receiver?"""
    if no_claim_on is None:
        return True
    if no_claim_on == ALL_RECEIVERS:
        return False
    return receiver_entity_id not in no_claim_on
