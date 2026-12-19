"""Recognize a button of a radio remote whose every press is a different code.

A remote no reader reads may send a new code on every press: part of its
frame changes each time (a counter, or something made from one), and the
rest, the remote's serial number and the button, is sent in the clear
around it. HAIR cannot know which part is which. The user can show it:
press one button four times, press other buttons of the same remote
eight times, then press the first button four times more. The bit
positions that never changed across that button's presses, with their
values, are the button's rule (a mask and a value). A later press whose
bits agree with the rule on the mask is that button.

The rule is for receiving only. A press it names is still a code heard
on the air, and HAIR never sends one: a row named by a learned rule
carries an ``RFL:`` identity, and every send door refuses it. Nothing
here knows a maker, holds a key, decrypts anything or steps a counter;
the rule comes only from the user's own presses.

The guards, in the order they are checked:

1. ``mixed_formats``: every press must be the same kind of code with the
   same number of bits.
2. ``too_few_presses``: four presses of the button, eight of others and
   four more of the button. A held button repeats one frame, so equal bit
   strings within the button's presses are one press, not several: the
   presses are counted after duplicates are removed. Before that count, if
   every press of the button is the same code the result is
   ``counter_not_moving`` instead: that is a fixed code, which already
   files as one row and needs no learning.
3. The rule is built from the button's presses less two held back, the
   last press of each sitting. ``holdout_failed``: a held-back press does
   not match it. The guard band (below) is taken both from the positions
   that changed over every press and from those that changed over the six
   the rule is built from: with four presses a sitting, a counter whose
   first press in the session is at 1 mod 4 carries into its third bit
   only on the held-back presses, and that bit, still beside the moving
   low bits in the six, is the counter's and stays out of the rule.
4. ``nothing_constant``: fewer than ``LEARN_MIN_OWN_BITS`` positions
   stood still. A changing bit survives six presses by chance about once
   in 32 and then two held-back presses about once in four, so a rule of
   at least 16 bits that a random frame of the kind matches by chance is
   well under one in a million. A neighbour's remote of the same make
   differs in its serial number, which the rule holds.
5. ``remote_only``: what stood still does not tell this button from the
   others. Either a press of another button matches the rule, or fewer
   than ``LEARN_MIN_BUTTON_BITS`` of the rule's positions differ in any
   press of another button. Bits the whole remote shares (its serial
   number, a counter's high bits) say "this remote", not "this button";
   and a changing bit that held still by chance on this button's presses
   would tell the buttons apart only by chance, on about one or two
   positions, so a later press of another button could match.

   When the session knows which press was which button (``groups``), a
   position tells the buttons apart only if this button held one value
   there and another button held the other value on every one of its
   presses; a bit that held still by chance on one button and moved on
   the others is no such position. Then ``LEARN_MIN_GROUP_BUTTON_BITS``
   such positions are enough, so buttons coded one-hot or as two binary
   bits, which differ in one or two positions, are told apart.
6. ``too_little_remote``: fewer than ``LEARN_MIN_REMOTE_BITS`` of the
   rule's positions are left once the positions that tell the buttons
   apart are taken out. What is left must say "this remote", or a
   neighbour's remote of the same make that differs only where the
   guard band took the serial number out would match.

With one button and no other (a remote of one button), ``learn_alone``
builds the rule from that button's eight presses under the same checks
less those that need other buttons (``remote_only``). What stood still
then says "this remote" and cannot be told from "this button": such a
rule is labelled ``SCOPE_REMOTE``, and its identity ends ``:remote``.
Nothing in its presses moved the counter by eight or more between the
sittings, so more of the counter's bits may be in its rule; when they
move, the rule stops naming the press, as above.

Why 4 + 8 + 4 guards against a counter that only looks fixed. Presses
taken in quick succession, or a button held down, move a counter only in
its lowest bits, so the bits above them look constant although they are
part of the counter. The eight presses of other buttons in between move
the counter by at least eight steps, so its low bits (at least three)
are seen to change between the two sittings, and a bit that held within
each sitting but differs between them is left out of the rule, since the
rule is built over both sittings together. The two held-back presses,
one at the end of each sitting, must then still match a rule built
without them. Every position that differs between any two of the
button's presses is therefore never in an accepted rule.

A counter sent in the clear also has high bits that did not move during
the whole session. In the rule they would stop it naming the button at
the counter's next carry, a handful of presses later. So the
``LEARN_GUARD_BAND`` still positions on each side of a run of changing
positions are left out of the rule too (``_guard_band``), except a
position that tells the buttons apart. Twelve covers the still part of a
16-bit counter whose lowest four bits moved, on either side, since a
counter may be sent either end first; a wider band reaches into the
serial number beside the counter. A bit the band leaves in can still
move later: then the rule stops naming the button and the press files
as a new code again, never as another button.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

LEARN_FIRST = 4
LEARN_OTHERS = 8
LEARN_SECOND = 4
LEARN_HOLDOUT = 2
LEARN_MIN_OWN_BITS = 16
# The fewest positions of a rule on which the other buttons' presses
# differ: what tells this button from the others.
LEARN_MIN_BUTTON_BITS = 4
# The same, where each other button's presses are known apart: positions
# where this button and another button each held still, at different
# values.
LEARN_MIN_GROUP_BUTTON_BITS = 2
# The fewest positions of a rule that are not button positions: what
# tells this remote from a neighbour's.
LEARN_MIN_REMOTE_BITS = 16
# How many still positions on each side of a run of changing positions
# are left out of a rule (``_guard_band``): the still high part of a
# counter whose low part moved.
LEARN_GUARD_BAND = 12

PREFIX = "RFL"
# A rule made with no other button to tell it from: it names the remote.
SCOPE_REMOTE = "remote"

TOO_FEW_PRESSES = "too_few_presses"
MIXED_FORMATS = "mixed_formats"
NOTHING_CONSTANT = "nothing_constant"
HOLDOUT_FAILED = "holdout_failed"
COUNTER_NOT_MOVING = "counter_not_moving"
REMOTE_ONLY = "remote_only"
TOO_LITTLE_REMOTE = "too_little_remote"


@dataclass(frozen=True)
class Rule:
    """A learned button: the positions that stood still and their values.

    ``mask`` and ``value`` are integers over ``bits`` bits, the first bit
    sent the most significant.
    """

    bits: int
    mask: int
    value: int

    @property
    def text(self) -> str:
        """``<bits>:<mask hex>-<value hex>``, the hex as wide as the bits."""
        width = (self.bits + 3) // 4
        return f"{self.bits}:{self.mask:0{width}x}-{self.value:0{width}x}"

    @property
    def size(self) -> int:
        """How many positions the rule holds."""
        return bin(self.mask).count("1")


@dataclass(frozen=True)
class Learned:
    """A rule that passed every guard."""

    rule: Rule
    # Distinct presses of the button the rule was built from and checked
    # against, the held-back two included.
    presses: int
    # Positions of the rule on which some press of another button differs:
    # the ones that tell this button from the others.
    button_bits: int
    # ``SCOPE_REMOTE`` for a rule made with no other button, else None.
    scope: str | None = None


@dataclass(frozen=True)
class Refused:
    """Why nothing was learned: one of the reason codes above."""

    reason: str


def rule_from_text(text: str) -> Rule | None:
    """A rule's text form back as a rule, or None for anything else."""
    try:
        bits_text, rest = str(text).split(":", 1)
        mask_text, value_text = rest.split("-", 1)
        bits = int(bits_text)
        mask, value = int(mask_text, 16), int(value_text, 16)
    except (TypeError, ValueError):
        return None
    if bits <= 0 or mask >> bits or value & ~mask:
        return None
    return Rule(bits, mask, value)


def matches(rule: Rule, bits: str) -> bool:
    """Do these bits agree with the rule on its mask?"""
    if len(bits) != rule.bits:
        return False
    try:
        return int(bits, 2) & rule.mask == rule.value
    except ValueError:
        return False


def fingerprint(fmt: Any, rule: Rule, scope: str | None = None) -> str:
    """The identity of a press the rule names:
    ``RFL:<coding>-<bits>:<mask hex>-<value hex>``, with ``:remote`` after
    it for a rule of ``SCOPE_REMOTE``.

    ``fmt`` is a format (anything with a ``coding``) or the coding itself.
    The head is not ``RF``, so nothing that reads a family from an
    ``RF:<family>:...`` identity takes it for one.
    """
    coding = getattr(fmt, "coding", fmt)
    width = (rule.bits + 3) // 4
    text = f"{PREFIX}:{coding}-{rule.bits}:{rule.mask:0{width}x}-{rule.value:0{width}x}"
    return f"{text}:{SCOPE_REMOTE}" if scope == SCOPE_REMOTE else text


def is_learned(decoded_fingerprint: Any) -> bool:
    """Is this the identity of a press a learned rule named?"""
    return isinstance(decoded_fingerprint, str) and decoded_fingerprint.startswith(
        f"{PREFIX}:"
    )


def find(
    coding: str,
    unit_us: float,
    bits: str,
    rules: Iterable[dict[str, Any]],
    unit_tolerance: float,
) -> str | None:
    """The identity of the one learned rule these bits match, or None.

    ``rules`` are stored rules (``record``): the same coding and number
    of bits, a unit within ``unit_tolerance`` of the frame's, and the
    bits agreeing on the mask. Two rules naming different buttons both
    matching is no answer: one press must not be two buttons.
    """
    found: set[str] = set()
    for stored in rules or ():
        try:
            if stored.get("coding") != coding or int(stored.get("bits")) != len(bits):
                continue
            unit = float(stored.get("unit_us"))
            if abs(unit - unit_us) > unit_tolerance * max(unit, unit_us, 1.0):
                continue
            rule = Rule(len(bits), int(stored["mask"], 16), int(stored["value"], 16))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if matches(rule, bits):
            found.add(fingerprint(coding, rule, stored.get("scope")))
    return found.pop() if len(found) == 1 else None


def record(
    coding: str, unit_us: int, learned: Learned, *, name: str = "", learned_at: str = "",
) -> dict[str, Any]:
    """A learned rule as a card stores it."""
    rule = learned.rule
    width = (rule.bits + 3) // 4
    return {
        "coding": coding,
        "bits": rule.bits,
        "unit_us": int(unit_us),
        "mask": f"{rule.mask:0{width}x}",
        "value": f"{rule.value:0{width}x}",
        "name": name or "",
        "presses": learned.presses,
        "learned_at": learned_at,
        # Written only for a rule that names the remote, so a button's
        # rule is stored as it was.
        **({"scope": SCOPE_REMOTE} if learned.scope == SCOPE_REMOTE else {}),
    }


def record_fingerprint(stored: dict[str, Any]) -> str | None:
    """The identity a stored rule gives the presses it names, or None."""
    try:
        bits = int(stored["bits"])
        rule = Rule(bits, int(stored["mask"], 16), int(stored["value"], 16))
        return fingerprint(stored["coding"], rule, stored.get("scope"))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _press(press: Any) -> tuple[Any, str]:
    """A press as its kind and its bits: a bit string has no kind of its
    own, a pair is ``(kind, bits)``."""
    if isinstance(press, str):
        return None, press
    kind, bits = press
    return kind, str(bits)


def _unique(presses: Sequence[str]) -> list[str]:
    seen: list[str] = []
    for bits in presses:
        if bits not in seen:
            seen.append(bits)
    return seen


def _still(presses: Sequence[str]) -> int:
    """The mask of positions equal across ``presses`` (all of one length)."""
    width = len(presses[0])
    full = (1 << width) - 1
    first = int(presses[0], 2)
    changed = 0
    for bits in presses[1:]:
        changed |= int(bits, 2) ^ first
    return full & ~changed


def _read(
    groups: Sequence[Sequence[Any]],
) -> list[list[str]] | Refused:
    """Each group's presses as bit strings, or why they cannot be: the
    ``mixed_formats`` and ``too_few_presses`` (nothing at all) checks."""
    try:
        presses = [[_press(p) for p in group] for group in groups]
    except (TypeError, ValueError):
        return Refused(MIXED_FORMATS)
    every = [p for group in presses for p in group]
    if not every:
        return Refused(TOO_FEW_PRESSES)
    kinds = {kind for kind, _bits in every}
    lengths = {len(bits) for _kind, bits in every}
    if len(kinds) != 1 or len(lengths) != 1 or 0 in lengths:
        return Refused(MIXED_FORMATS)
    if any(set(bits) - {"0", "1"} for _kind, bits in every):
        return Refused(MIXED_FORMATS)
    return [[bits for _kind, bits in group] for group in presses]


def _button_positions(
    own: list[str], rest: list[str], groups: Sequence[Sequence[str]] | None = None,
) -> int:
    """The positions that tell this button from the others, as a mask.

    With ``groups`` (the other buttons' presses, one list per button): a
    position where this button held still and some other button held
    still at the other value. Without them: a position where this button
    held still and any other press differs.
    """
    own_still = _still(own)
    mine = int(own[0], 2)
    button = 0
    if groups:
        for group in groups:
            if group:
                button |= own_still & _still(group) & (mine ^ int(group[0], 2))
    else:
        for bits in rest:
            button |= own_still & (mine ^ int(bits, 2))
    return button


def _guard_band(
    own: list[str], rest: list[str], band: int,
    groups: Sequence[Sequence[str]] | None = None,
) -> int:
    """The still positions next to a run of changing ones, as a mask.

    A run of positions that changed across the button's own presses is a
    changing field, a counter or something made from one. The positions
    beside it that stood still may be the same field's high part, which
    only had not moved yet: up to ``band`` of them on each side, stopping
    at the next changing position, are in the band. A counter may be sent
    either end first, so the band is on both sides.

    A position where the button stood still and another button stood
    still at the other value tells those buttons apart: it is the button
    field, and stays out of the band. ``groups`` are the other buttons'
    presses, one list per button. Without them (the presses of other
    buttons all between the button's two sittings), a still position on
    which any other press differs is read as the button field. A run of
    still positions no longer than ``band`` with changing positions on
    both sides is inside one changing field
    (a counter bit whose period met the four-press sittings looks like a
    button field there): all of it is in the band.
    """
    if band <= 0:
        return 0
    width = len(own[0])
    moving = ~_still(own) & ((1 << width) - 1)
    # Positions counted from the first bit sent.
    changing = [bool(moving >> (width - 1 - i) & 1) for i in range(width)]
    button = _button_positions(own, rest, groups)
    dropped = 0
    i = 0
    while i < width:
        if changing[i]:
            i += 1
            continue
        # A run of still positions, i to end - 1.
        end = i
        while end < width and not changing[end]:
            end += 1
        left = i > 0
        right = end < width
        for j in range(i, end):
            bit = 1 << (width - 1 - j)
            inside = left and right and end - i <= band
            near = (left and j - i < band) or (right and end - 1 - j < band)
            if inside or (near and not button & bit):
                dropped |= bit
        i = end
    return dropped


def _own_rule(
    one: list[str], two: list[str], rest: list[str] | None = None,
    groups: Sequence[Sequence[str]] | None = None,
) -> tuple[Rule, list[str]] | Refused:
    """The rule of one button's two sittings, from distinct presses less
    the two held back: ``holdout_failed`` and ``nothing_constant`` are
    checked here. The still positions beside a changing run are left
    out (``_guard_band``). Returns the rule and the distinct presses it
    was built from and checked against."""
    width = len(one[0])
    own = one + two
    # The last press of each sitting is held back.
    held = [one[-1], two[-1]]
    built = one[:-1] + two[:-1]
    # The band beside the runs that changed over every press, and beside
    # the runs that changed over the presses the rule is built from. A
    # counter can carry into a higher bit only on a held-back press (four
    # presses a sitting, the first at 1 mod 4, carry into the third bit on
    # every last one): that bit is still beside the moving low bits in
    # what the rule is built from, so the second band leaves it out, and
    # the held-back press is judged on the positions away from the counter.
    rest = rest or []
    band = _guard_band(own, rest, LEARN_GUARD_BAND, groups)
    band |= _guard_band(built, rest, LEARN_GUARD_BAND, groups)
    mask = _still(built) & ~band
    rule = Rule(width, mask, int(built[0], 2) & mask)
    if not all(matches(rule, bits) for bits in held):
        return Refused(HOLDOUT_FAILED)
    # Every position that changed in any of the button's presses is out
    # of the rule; with the held-back presses matching, this holds.
    if mask & ~_still(own):
        return Refused(HOLDOUT_FAILED)
    if rule.size < LEARN_MIN_OWN_BITS:
        return Refused(NOTHING_CONSTANT)
    return rule, own


def _distinct(one: list[str], two: list[str]) -> tuple[list[str], list[str]]:
    """A held button repeats one frame: equal codes are one press. A code
    of the second sitting already heard in the first is no new press."""
    one = _unique(one)
    return one, [bits for bits in _unique(two) if bits not in one]


def learn(
    first: Sequence[Any], others: Sequence[Any], second: Sequence[Any],
    *, groups: Sequence[Sequence[Any]] | None = None,
) -> Learned | Refused:
    """Learn one button from the user's own presses.

    ``first`` and ``second`` are the button's presses from two sittings,
    ``others`` presses of other buttons of the same remote between them.
    Each press is a bit string, or a ``(kind, bits)`` pair whose kinds
    must all be equal. ``groups``, where known, are the same other
    presses as one list per button (``_guard_band``). See the module
    docstring for the guards.
    """
    read = _read((first, others, second, *(groups or ())))
    if isinstance(read, Refused):
        return read
    one, rest, two = read[:3]
    split = [_unique(group) for group in read[3:]]
    if len(one) < LEARN_FIRST or len(rest) < LEARN_OTHERS or len(two) < LEARN_SECOND:
        return Refused(TOO_FEW_PRESSES)
    if len(set(one + two)) == 1:
        return Refused(COUNTER_NOT_MOVING)
    one, two = _distinct(one, two)
    rest = _unique(rest)
    if len(one) < LEARN_FIRST or len(two) < LEARN_SECOND or len(rest) < LEARN_OTHERS:
        return Refused(TOO_FEW_PRESSES)
    made = _own_rule(one, two, rest, split)
    if isinstance(made, Refused):
        return made
    rule, own = made
    if any(matches(rule, bits) for bits in rest):
        return Refused(REMOTE_ONLY)
    # The rule's positions that tell this button from the others.
    button = rule.mask & _button_positions(own, rest, split)
    button_bits = bin(button).count("1")
    least = LEARN_MIN_GROUP_BUTTON_BITS if split else LEARN_MIN_BUTTON_BITS
    if button_bits < least:
        return Refused(REMOTE_ONLY)
    if bin(rule.mask & ~button).count("1") < LEARN_MIN_REMOTE_BITS:
        return Refused(TOO_LITTLE_REMOTE)
    return Learned(rule=rule, presses=len(own), button_bits=button_bits)


def learn_alone(first: Sequence[Any], second: Sequence[Any]) -> Learned | Refused:
    """A rule from one button's two sittings with no other button: the
    remote's only button. The same checks as ``learn`` less
    ``remote_only``, which needs other buttons; the rule is labelled
    ``SCOPE_REMOTE``. See the module docstring."""
    read = _read((first, second))
    if isinstance(read, Refused):
        return read
    one, two = read
    if len(one) < LEARN_FIRST or len(two) < LEARN_SECOND:
        return Refused(TOO_FEW_PRESSES)
    if len(set(one + two)) == 1:
        return Refused(COUNTER_NOT_MOVING)
    one, two = _distinct(one, two)
    if len(one) < LEARN_FIRST or len(two) < LEARN_SECOND:
        return Refused(TOO_FEW_PRESSES)
    made = _own_rule(one, two)
    if isinstance(made, Refused):
        return made
    rule, own = made
    return Learned(rule=rule, presses=len(own), button_bits=0, scope=SCOPE_REMOTE)


def _rule_set(
    records: Iterable[dict[str, Any]],
) -> tuple[str, int, int, int, int] | None:
    """A remote's rules as one set: its coding, its number of bits, the
    positions every rule holds that are not button positions (positions
    where the rules disagree tell its buttons apart), their values, and
    the button positions. None when the records are not one coding and
    length."""
    rules: list[Rule] = []
    codings: set[Any] = set()
    for stored in records:
        try:
            bits = int(stored["bits"])
            rules.append(Rule(bits, int(stored["mask"], 16), int(stored["value"], 16)))
            codings.add(stored.get("coding"))
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
    if not rules or len(codings) != 1 or len({r.bits for r in rules}) != 1:
        return None
    common = (1 << rules[0].bits) - 1
    for rule in rules:
        common &= rule.mask
    button = 0
    for rule in rules[1:]:
        button |= (rule.value ^ rules[0].value) & common
    remote = common & ~button
    return codings.pop(), rules[0].bits, remote, rules[0].value & remote, button


def _span(mask: int) -> int:
    """Every position from the lowest to the highest set in ``mask``."""
    if not mask:
        return 0
    low = (mask & -mask).bit_length() - 1
    return ((1 << mask.bit_length()) - 1) & ~((1 << low) - 1)


def same_remote(new: Iterable[dict[str, Any]], old: Iterable[dict[str, Any]]) -> bool:
    """Are two sets of learned rules one remote's?

    Each set's button positions are where its own rules disagree, and
    the button field runs across them (``_span``): two sets of one
    remote's buttons can each hold still a bit of that field the other
    set holds at the other value. On the positions both sets hold that
    are outside the button field of either, at least
    ``LEARN_MIN_REMOTE_BITS`` of them, every value must agree; else they
    are another remote's, whose buttons must never take this one's
    triggers. A set of one rule has no button positions, so its own
    button bits count as the remote's."""
    a, b = _rule_set(new), _rule_set(old)
    if a is None or b is None or a[:2] != b[:2]:
        return False
    field = _span(a[4] | b[4])
    both = a[2] & b[2] & ~field
    return bin(both).count("1") >= LEARN_MIN_REMOTE_BITS and (a[3] ^ b[3]) & both == 0


def replaces(new: dict[str, Any], old: dict[str, Any]) -> bool:
    """Does a new rule replace an old one: the same coding and length, and
    the same value on every position both hold?"""
    try:
        if new.get("coding") != old.get("coding") or int(new["bits"]) != int(old["bits"]):
            return False
        mask = int(new["mask"], 16) & int(old["mask"], 16)
        return (int(new["value"], 16) ^ int(old["value"], 16)) & mask == 0
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
