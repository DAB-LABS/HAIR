"""Radio frequency captures: frames, bodies, identity and the vote.

A radio remote says everything several times. One press is a burst of
identical frames, and a receiver reports them either whole (an RM4 pro
capture window hands back the burst in one packet) or one frame per
capture (a receiver whose idle ends a capture at every gap). Either way
the unit of identity is the FRAME, and a press counts only when its
frames agree.

THE PIECES OF A CAPTURE. ``canonical_edges`` drops the capture's last
value when it is a space, so whatever a receiver appends after the last
pulse (its own idle, a device's fixed tail) never reaches anything here.
The remaining edges are cut at every space long enough to be an
inter-frame gap, by the rule ``identity.first_frame`` uses: three times
the 90th-percentile space. Each piece keeps the gap that ended it as its
last edge. When no long space exists, a stable pulse-width burst may
instead be split at recurring, equally spaced long sync marks.

WHOLE FRAMES. A piece is a frame only if it has a BODY: its marks form
at least two width levels and so do its spaces, or it is a long
pulse-distance body (one mark width, two space widths 4 to 7 apart, at
least 40 pairs; Nexa self-learning and KlikAanKlikUit send these), or a
long pulse-width body (two mark widths over one stable space width).
Receiver noise repeats
itself only in pieces of a handful of edges with no body, so a body is
what separates a press from noise (measured: about 12,000 noise
captures an hour, none with a remote-length body ever repeating). Of the pieces
with a body, the frames are those of the most common edge count. That one
rule drops the partial frames a capture starts and ends with, and a frame
a receiver damaged mid-capture (the RM4 pro stretches one duration every
250, so one frame per packet splits in two), with no constant to tune.

HEADER, BODY, TRAILER. The fixed-code bodies HAIR targets have up to
two data widths per polarity. The body is the edges whose width level is
one of the two most populated levels of their polarity; the header and
the trailer are the runs at either end outside them (a leading sync
pair, a trailing sync mark, the gap).

IDENTITY. The fingerprint is the body's two-level labels
(``identity._level_labels``, marks and spaces apart) with the body's
edge count and the header shape. The frame hash, the discriminator, uses
the body's multi-level labels (``identity._value_levels``) instead. No
absolute width enters either: a receiver reads marks a little wider than
spaces, and receivers differ, so a width bucket would be a cliff where
one button mints two rows. Neither runs an infrared decoder, and nothing
here calls ``identity_frame`` or ``norm_fingerprint``, which do.

Band is in no key. The carrier lives on the row and is compared only
where both sides know it, so a band learned later never moves a row or
orphans a trigger.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from statistics import median
from typing import Any

from .const import (
    RF_ADDRESS_FIRST_BODY_EDGES,
    RF_ADDRESS_HEAD_EDGES,
    RF_ASSUMED_FRAME_GAP_US,
    RF_GAP_ASSUMED,
    RF_GAP_FAMILY,
    RF_GAP_MEASURED,
    RF_MIN_FRAMES,
)
from .identity import (
    NORM_FRAME_GAP_FACTOR,
    NORM_LEVEL_MIN_RATIO,
    _level_labels,
    _value_levels,
    canonical_edges,
)


@dataclass(frozen=True)
class FramePiece:
    """One piece of a capture: its edges (absolute) and how it ended.

    ``edges`` end with the gap that closed the piece when ``gap`` is set;
    the capture's last piece ends on a mark and has no gap.
    """

    edges: tuple[int, ...]
    gap: int | None


@dataclass(frozen=True)
class FrameParts:
    """A piece split into header, body and trailer (absolute widths)."""

    header: tuple[int, ...]
    body: tuple[int, ...]
    trailer: tuple[int, ...]
    # Whether ``body`` starts on a mark. A header of odd length leaves
    # the body starting on a space.
    body_starts_on_mark: bool


@dataclass(frozen=True)
class RfCapture:
    """What one capture says, once its frames have voted.

    ``frame`` is the canonical frame in HAIR's signed convention (mark
    positive), header, body and trailer, with the measured gap last when
    there is one. ``votes`` is how many whole frames agreed.
    """

    frame: list[int]
    fingerprint: str
    frame_hash: str
    device_key: str
    header_shape: str
    body_edges: int
    votes: int
    gap_us: int
    gap_source: str
    short_mark_us: int | None
    sl_pattern: str


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------


def split_frames(timings: list[int] | None) -> list[FramePiece]:
    """Cut a capture into pieces at every inter-frame gap.

    ``identity.first_frame``'s rule over every space rather than the
    first: a space at least ``NORM_FRAME_GAP_FACTOR`` times the capture's
    90th-percentile space is a gap. A capture with too few spaces to say
    is one piece.
    """
    edges = canonical_edges(timings)
    if not edges:
        return []
    spaces = [s for s in edges[1::2] if s > 0]
    if len(spaces) < 4:
        return [FramePiece(tuple(edges), None)]
    ordered = sorted(spaces)
    floor = ordered[int(0.9 * (len(ordered) - 1))] * NORM_FRAME_GAP_FACTOR
    pieces: list[FramePiece] = []
    start = 0
    for index in range(1, len(edges), 2):
        if edges[index] >= floor:
            pieces.append(FramePiece(tuple(edges[start:index + 1]), edges[index]))
            start = index + 1
    if start < len(edges):
        pieces.append(FramePiece(tuple(edges[start:]), None))
    # A pulse-width remote may delimit copies with a sync mark instead
    # of a long space. Keep the existing space-delimited path unchanged.
    if len(pieces) == 1 and pieces[0].gap is None:
        return _split_width_sync_frames(tuple(edges)) or pieces
    return pieces


def _body_mask(edges: tuple[int, ...]) -> list[bool]:
    """Which edges sit on one of their polarity's two most populated levels."""
    mask = [False] * len(edges)
    for parity in (0, 1):
        values = list(edges[parity::2])
        if not values:
            continue
        levels = _value_levels(values, NORM_LEVEL_MIN_RATIO)
        counts = Counter(levels)
        # Most populated first; the level number (its width order) breaks
        # a tie, so the choice never depends on dict order.
        kept = {
            level for level, _ in sorted(
                counts.items(), key=lambda item: (-item[1], item[0])
            )[:2]
        }
        for position, level in enumerate(levels):
            mask[parity + 2 * position] = level in kept
    return mask


def split_body(piece: FramePiece | tuple[int, ...]) -> FrameParts:
    """Split a piece into header, body and trailer.

    The body is the edges on the two most populated width levels of
    their polarity; header and trailer are the runs outside them at
    either end. A piece's gap is always outside (nothing in a frame is as
    wide), so it always lands in the trailer.
    """
    edges = piece.edges if isinstance(piece, FramePiece) else tuple(piece)
    mask = _body_mask(edges)
    # A sync-mark-delimited piece can close with an ordinary data-width
    # space. The final space is not part of its identity, just as when
    # the same frame arrives alone and canonical_edges strips that space.
    if isinstance(piece, FramePiece) and piece.gap is not None and len(edges) > 4:
        spaces = edges[1::2]
        if piece.gap < NORM_FRAME_GAP_FACTOR * median(spaces):
            mask[-1] = False
    start = 0
    while start < len(edges) and not mask[start]:
        start += 1
    end = len(edges)
    while end > start and not mask[end - 1]:
        end -= 1
    return FrameParts(
        header=edges[:start],
        body=edges[start:end],
        trailer=edges[end:],
        body_starts_on_mark=start % 2 == 0,
    )


def _polarities(parts: FrameParts) -> tuple[list[int], list[int]]:
    first = list(parts.body[0::2])
    second = list(parts.body[1::2])
    return (first, second) if parts.body_starts_on_mark else (second, first)


# A pulse-distance body (one mark width): at least this many mark-space
# pairs. Both recorded Athom noise hours (33,366 pieces, window open and
# closed) hold none at any length; 40 keeps a real frame with edges
# missing.
RF_DISTANCE_MIN_PAIRS = 40
# Its two most populated space levels: this far apart (Nexa's 1 T and
# 5 T), and holding this share of the spaces (the start space sits inside
# the body). Not below 4: the 10 T start space sits in the body, and with
# a long space under about 3.2 T the fingerprint's short/long cut falls
# between the long spaces and the start space, so a remote's buttons
# share one fingerprint and the burst assembler can merge two of them
# into a frame neither sent. A 3 to 3.4 T remote stays dropped, as
# before.
RF_DISTANCE_SPACE_RATIO = (4.0, 7.0)
RF_DISTANCE_SPACE_SHARE = 0.9


def _has_two_level_body(parts: FrameParts) -> bool:
    """Marks on at least two width levels, and spaces too."""
    marks, spaces = _polarities(parts)
    for values in (marks, spaces):
        if len(set(_value_levels(values, NORM_LEVEL_MIN_RATIO))) < 2:
            return False
    return True


def _has_distance_body(parts: FrameParts) -> bool:
    """Two space widths 4 to 7 apart that hold at least 90 percent of the
    spaces, over at least 40 pairs.

    It is the one-mark-width case: a piece with two mark widths and two
    space widths is a two-level body already, so the marks need no test
    here. One space width fails the ratio (its two medians are equal).
    """
    marks, spaces = _polarities(parts)
    if len(marks) < RF_DISTANCE_MIN_PAIRS or len(spaces) < RF_DISTANCE_MIN_PAIRS:
        return False
    levels = _value_levels(spaces, NORM_LEVEL_MIN_RATIO)
    # The same choice as ``_body_mask``: most populated first, the level
    # number breaking a tie.
    top = [
        level for level, _ in sorted(
            Counter(levels).items(), key=lambda item: (-item[1], item[0])
        )[:2]
    ]
    if sum(level in top for level in levels) < RF_DISTANCE_SPACE_SHARE * len(spaces):
        return False
    narrow = median(s for s, lv in zip(spaces, levels, strict=True) if lv == min(top))
    wide = median(s for s, lv in zip(spaces, levels, strict=True) if lv == max(top))
    if narrow <= 0:
        return False
    return RF_DISTANCE_SPACE_RATIO[0] <= wide / narrow <= RF_DISTANCE_SPACE_RATIO[1]


# Pulse-width encoding has two data mark levels and only one space level.
# Require a substantial body and several observations of each width;
# short repeated scraps and isolated width outliers are not data levels.
RF_WIDTH_MIN_PAIRS = 32
RF_WIDTH_MIN_LEVEL_COUNT = 3
RF_WIDTH_MAX_SPREAD = 0.25
# A short space is more sensitive to the receiver's timer quantization.
# Permit a few jittered samples, but require one level and a tight majority.
RF_WIDTH_SPACE_MAX_SPREAD = 0.40
RF_WIDTH_SPACE_TIGHT_SHARE = 0.90


def _clean_levels(values: list[int], count: int, *, space: bool = False) -> list[int] | None:
    if not values or min(values) <= 0:
        return None
    levels = _value_levels(values, NORM_LEVEL_MIN_RATIO)
    groups = [[v for v, level in zip(values, levels, strict=True) if level == i]
              for i in range(count)]
    if len(set(levels)) != count or any(len(g) < RF_WIDTH_MIN_LEVEL_COUNT for g in groups):
        return None
    for group in groups:
        center = median(group)
        spread = [abs(v - center) / center for v in group]
        limit = RF_WIDTH_SPACE_MAX_SPREAD if space else RF_WIDTH_MAX_SPREAD
        if max(spread) > limit:
            return None
        if space and sum(v <= RF_WIDTH_MAX_SPREAD for v in spread) < (
            RF_WIDTH_SPACE_TIGHT_SHARE * len(group)
        ):
            return None
    return levels


def _has_width_body(parts: FrameParts) -> bool:
    marks, spaces = _polarities(parts)
    return (
        min(len(marks), len(spaces)) >= RF_WIDTH_MIN_PAIRS
        and _clean_levels(marks, 2) is not None
        and _clean_levels(spaces, 1, space=True) is not None
    )


def _split_width_sync_frames(edges: tuple[int, ...]) -> list[FramePiece]:
    """Recover repeated pulse-width frames with a longer sync mark.

    Only try this when no space-delimited frame was found. Require one
    stable space width, three distinct mark widths (two data widths and
    the sync), equally spaced sync marks, and at least two complete copies
    of the same pulse-width fingerprint. Otherwise leave the capture alone.
    """
    if len(edges) < 4 * RF_WIDTH_MIN_PAIRS:
        return []
    if _clean_levels(list(edges[1::2]), 1, space=True) is None:
        return []
    marks = list(edges[::2])
    # The sync level may occur just twice, so classify it separately from
    # the data levels (each of which needs at least three observations).
    levels = _value_levels(marks, NORM_LEVEL_MIN_RATIO)
    if len(set(levels)) != 3:
        return []
    syncs = [2 * i for i, level in enumerate(levels) if level == 2]
    if len(syncs) < 2:
        return []
    width = syncs[1] - syncs[0]
    if width < 2 * RF_WIDTH_MIN_PAIRS or any(
        b - a != width for a, b in pairwise(syncs)
    ):
        return []
    pieces = [FramePiece(edges[a:b], edges[b - 1]) for a, b in pairwise(syncs)]
    if len(edges) - syncs[-1] == width - 1:
        pieces.append(FramePiece(edges[syncs[-1]:], None))
    parts = [split_body(piece) for piece in pieces]
    if len(parts) < RF_MIN_FRAMES or not all(_has_width_body(part) for part in parts):
        return []
    # Avoid inventing a frame by voting across different commands.
    if len({frame_fingerprint(part) for part in parts}) != 1:
        return []
    return pieces


def has_body(parts: FrameParts) -> bool:
    """A body: marks on at least two width levels, and spaces too; or a
    long pulse-distance body, one mark width over two space widths; or
    a long pulse-width body, two mark widths over one stable space width.

    Noise repeats itself only in pieces without one (a lone mark, one
    mark-space-mark), which is what makes this the gate's structural
    half. It is a shape test: a long run of one width has no body however
    many edges it has, and a one-mark-width piece needs two space widths
    4 to 7 apart over at least 40 pairs.
    """
    return (
        _has_two_level_body(parts) or _has_distance_body(parts) or _has_width_body(parts)
    )


def bodied_pieces(pieces: list[FramePiece]) -> list[tuple[FramePiece, FrameParts]]:
    """Every piece that has a body, in capture order."""
    out = []
    for piece in pieces:
        parts = split_body(piece)
        if parts.body and has_body(parts):
            out.append((piece, parts))
    return out


def _modal(
    candidates: list[tuple[FramePiece, FrameParts]],
) -> list[tuple[FramePiece, FrameParts]]:
    if not candidates:
        return []
    counts = Counter(_frame_edges(piece) for piece, _ in candidates)
    modal = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
    return [
        (piece, parts) for piece, parts in candidates
        if _frame_edges(piece) == modal
    ]


def _frame_edges(piece: FramePiece) -> int:
    """A piece's length without the gap that closed it.

    The last copy in a capture is closed by the capture's end, not by a
    gap, so it holds one edge fewer than the copies before it and is
    just as whole. Counted with the gap, it never matched them: a press
    of two copies had one of each length, and did not vote.
    """
    return len(piece.edges) - (1 if piece.gap is not None else 0)


def whole_frames(pieces: list[FramePiece]) -> list[tuple[FramePiece, FrameParts]]:
    """The pieces that are whole frames: a body, and the common length.

    Of the pieces with a body, those of the most common edge count, the
    closing gap not counted; a tie goes to the longer count, since a cut
    frame is shorter than a whole one, never longer.
    """
    return _modal(bodied_pieces(pieces))


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------


def header_shape(parts: FrameParts) -> str:
    """How many edges precede the body: ``h0`` for none."""
    return f"h{len(parts.header)}"


def body_labels(parts: FrameParts) -> list[int]:
    """The body's two-level labels, marks and spaces labelled apart."""
    marks, spaces = _polarities(parts)
    mark_labels = _level_labels(marks)
    space_labels = _level_labels(spaces)
    out: list[int] = []
    on_mark = parts.body_starts_on_mark
    m = s = 0
    for _ in parts.body:
        if on_mark:
            out.append(mark_labels[m])
            m += 1
        else:
            out.append(space_labels[s])
            s += 1
        on_mark = not on_mark
    return out


def _value_level_sequence(parts: FrameParts) -> list[int]:
    marks, spaces = _polarities(parts)
    mark_levels = _value_levels(marks, NORM_LEVEL_MIN_RATIO)
    space_levels = _value_levels(spaces, NORM_LEVEL_MIN_RATIO)
    out: list[int] = []
    on_mark = parts.body_starts_on_mark
    m = s = 0
    for _ in parts.body:
        if on_mark:
            out.append(mark_levels[m])
            m += 1
        else:
            out.append(space_levels[s])
            s += 1
        on_mark = not on_mark
    return out


def _digest(payload: str) -> str:
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def frame_fingerprint(parts: FrameParts) -> str:
    """Tier 3 for radio: edge count, header shape and two-level body labels."""
    labels = "".join(str(label) for label in body_labels(parts))
    return _digest(f"RF:{len(parts.body)}:{header_shape(parts)}:{labels}")


def frame_hash(parts: FrameParts) -> str:
    """Tier 2 for radio, the twin of ``byte_hash``: multi-level body labels.

    Edge count, header shape and the body's ``_value_levels`` labels.
    No scale token: a receiver's mark widening differs between receivers
    and no width bucket is safe until it is measured on both.
    """
    levels = ",".join(str(level) for level in _value_level_sequence(parts))
    return _digest(f"RFH:{len(parts.body)}:{header_shape(parts)}:{levels}")


def is_address_first_24_symbol(parts: FrameParts) -> bool:
    """An EV1527 or PT2262 class frame: 24 two-width symbols and a sync mark.

    No header, a body of ``RF_ADDRESS_FIRST_BODY_EDGES`` edges starting
    on a mark. These families send the address first and the button
    last, which is what makes a head of the body an address.
    """
    return (
        not parts.header
        and parts.body_starts_on_mark
        and len(parts.body) == RF_ADDRESS_FIRST_BODY_EDGES
    )


def device_key(parts: FrameParts) -> str:
    """The Sniffer card a frame files under when nothing has heard it before.

    An address-first 24-symbol frame groups on its first
    ``RF_ADDRESS_HEAD_EDGES`` body labels: one remote's buttons on one
    card, two remotes on two. Every other shape groups on its edge count
    and header shape alone, one card per shape, until a family reader
    can read its address. Grouping is presentation: a row is never moved
    by it.
    """
    shape = f"DEV:RF:{len(parts.body)}:{header_shape(parts)}"
    if is_address_first_24_symbol(parts):
        head = "".join(
            str(label) for label in body_labels(parts)[:RF_ADDRESS_HEAD_EDGES]
        )
        return f"{shape}:{_digest(head)[:12]}"
    return shape


def sl_pattern(parts: FrameParts) -> str:
    """The diamonds: S and L over the body's two-level labels."""
    return "".join("L" if label else "S" for label in body_labels(parts))


# ---------------------------------------------------------------------------
# The vote
# ---------------------------------------------------------------------------


def _signed(edges: list[int]) -> list[int]:
    return [value if index % 2 == 0 else -abs(value) for index, value in enumerate(edges)]


def piece_frame(piece: FramePiece) -> list[int]:
    """One piece as signed timings, mark positive, its gap last when the
    capture measured one: what a row holds for a single frame."""
    if piece.gap is not None:
        return [*_signed(list(piece.edges[:-1])), -int(piece.gap)]
    return _signed(list(piece.edges))


def unmeasured_gap(frame: list[int] | None) -> tuple[int, str]:
    """The gap and its source for a frame whose gap no capture held.

    The gap the frame's encoder family puts before its next word, when a
    family reads it (``rf_family.family_gap_us``: a PT2262's 31 T sync),
    else the assumed one. The one rule every door uses, so a row minted
    from a capture, a paste and a burst agree.
    """
    # Imported here: rf_family reads frames with this module's helpers.
    from .rf_family import family_gap_us

    gap = family_gap_us(frame)
    if gap:
        return gap, RF_GAP_FAMILY
    return RF_ASSUMED_FRAME_GAP_US, RF_GAP_ASSUMED


def _gap_fields(measured: int | None, frame: list[int] | None) -> dict[str, Any]:
    """``gap_us`` and ``gap_source``: the measured gap, else ``unmeasured_gap``."""
    if measured:
        return {"gap_us": int(measured), "gap_source": RF_GAP_MEASURED}
    gap_us, gap_source = unmeasured_gap(frame)
    return {"gap_us": gap_us, "gap_source": gap_source}


def analyze(timings: list[int] | None) -> RfCapture | None:
    """One capture to one canonical frame, or None when it says nothing.

    None when no whole frame has a body, or when fewer than
    ``RF_MIN_FRAMES`` whole frames agree on one fingerprint. The winner
    is the fingerprint most whole frames share; the canonical frame is
    the per-position median of the winning frames (a receiver's jitter
    averages out, its widths stay real). The gap is the median of the
    gaps that closed winning frames, so a damaged duration in one frame
    cannot become the gap. When no winning frame was closed by a gap
    inside the capture (one frame per capture), the gap is assumed.
    """
    return vote(whole_frames(split_frames(timings)))


def vote(
    frames: list[tuple[FramePiece, FrameParts]], min_frames: int = RF_MIN_FRAMES,
) -> RfCapture | None:
    """The vote over whole frames, wherever they came from.

    ``analyze`` hands it the whole frames of one capture. The burst
    assembler (``rf_burst``) hands it the frames of one fingerprint that
    a receiver delivered one per capture; those carry no gap, because
    the capture's last value (the receiver's idle) is stripped, so their
    gap is assumed, never read from the joins between captures.

    ``min_frames`` is how many frames must agree. Only the Security+
    reader asks for fewer, for a half whose word it can check itself.
    """
    frames = _modal(frames)
    if not frames:
        return None
    by_print: dict[str, list[tuple[FramePiece, FrameParts]]] = {}
    for piece, parts in frames:
        by_print.setdefault(frame_fingerprint(parts), []).append((piece, parts))
    # Most votes wins; the earliest fingerprint breaks a tie.
    winner_print, winners = max(by_print.items(), key=lambda item: len(item[1]))
    if len(winners) < min_frames:
        return None

    gaps = [piece.gap for piece, _ in winners if piece.gap is not None]
    width = len(winners[0][0].edges) - (1 if winners[0][0].gap is not None else 0)
    body_edges = [
        round(median(piece.edges[index] for piece, _ in winners))
        for index in range(width)
    ]
    if gaps:
        gap_us = round(median(gaps))
        gap_source = RF_GAP_MEASURED
        frame = [*_signed(body_edges), -gap_us]
    else:
        frame = _signed(body_edges)
        gap_us, gap_source = unmeasured_gap(frame)

    # EVERYTHING BELOW READS THE VOTED FRAME, NOT ONE OF THE FRAMES THAT
    # VOTED. The fingerprint is two-level and the same on every winner by
    # construction, but the frame hash is multi-level, and one receiver's
    # spread moves a single frame's widths across a level often enough to
    # matter: on a fixed-module 433 MHz receiver about 4 percent of single
    # frames gave a different hash from the same button on another
    # receiver, and a hash that disagrees is a different code to every
    # identity tier (a second row, a missed trigger). The per-position
    # median of the winners gave the other receiver's hash in every
    # burst of five or more frames. When the median frame does not read
    # as the winning fingerprint (no case is known), the first winner
    # is used, as before.
    voted = split_body(FramePiece(
        tuple([*body_edges, gap_us] if gaps else body_edges),
        gap_us if gaps else None,
    ))
    first_parts = (
        voted
        if voted.body and has_body(voted) and frame_fingerprint(voted) == winner_print
        else winners[0][1]
    )
    labels = body_labels(first_parts)
    marks, _ = _polarities(first_parts)
    short_marks = [
        value for value, label in zip(marks, _level_labels(marks), strict=True)
        if label == 0
    ]
    return RfCapture(
        frame=frame,
        fingerprint=winner_print,
        frame_hash=frame_hash(first_parts),
        device_key=device_key(first_parts),
        header_shape=header_shape(first_parts),
        body_edges=len(first_parts.body),
        votes=len(winners),
        gap_us=gap_us,
        gap_source=gap_source,
        short_mark_us=round(median(short_marks)) if short_marks else None,
        sl_pattern="".join("L" if label else "S" for label in labels),
    )


def capture_of_piece(piece: FramePiece, parts: FrameParts) -> RfCapture:
    """One bodied frame read as a press of its own, with no vote.

    The receiver's callback reads each frame of a one-frame-per-capture
    receiver this way to answer for it at once (GH #368); the burst's
    vote, later, is what files and fires. The frame is the piece's
    edges, marks positive and spaces negative.
    """
    frame = [
        width if index % 2 == 0 else -width
        for index, width in enumerate(piece.edges)
    ]
    labels = body_labels(parts)
    return RfCapture(
        frame=frame,
        fingerprint=frame_fingerprint(parts),
        frame_hash=frame_hash(parts),
        device_key=device_key(parts),
        header_shape=header_shape(parts),
        body_edges=len(parts.body),
        votes=1,
        **_gap_fields(piece.gap, frame),
        short_mark_us=None,
        sl_pattern="".join("L" if label else "S" for label in labels),
    )


def identity_of_frame(frame: list[int] | None) -> RfCapture | None:
    """The identity of one stored canonical frame (an RF row's timings).

    A stored frame is a single frame, so it is read as one whole frame
    with no vote: the fingerprint and hash it gives are the ones the
    capture that minted it gave.
    """
    pieces = split_frames(frame)
    candidates = [
        (piece, split_body(piece)) for piece in pieces
    ]
    candidates = [(p, parts) for p, parts in candidates if parts.body and has_body(parts)]
    if not candidates:
        return None
    piece, parts = max(candidates, key=lambda item: len(item[0].edges))
    labels = body_labels(parts)
    return RfCapture(
        frame=list(frame or []),
        fingerprint=frame_fingerprint(parts),
        frame_hash=frame_hash(parts),
        device_key=device_key(parts),
        header_shape=header_shape(parts),
        body_edges=len(parts.body),
        votes=1,
        **_gap_fields(piece.gap, frame),
        short_mark_us=None,
        sl_pattern="".join("L" if label else "S" for label in labels),
    )


def looks_deliberate(parts: FrameParts) -> bool:
    """Does a frame no reader knows look like a remote's code?

    Enough body edges, and its widths fall into a few clean clusters, as
    a code of two or three widths does and noise rarely does. Measured on
    HAIR's two noise hours (30,515 bodied frames): none passes. It only
    decides how long a lone frame waits for its twin (rf_burst); the
    twin still has to agree.
    """
    from statistics import median

    from .const import (
        RF_DELIBERATE_MIN_EDGES,
        RF_DELIBERATE_SPLIT,
        RF_DELIBERATE_SPREAD,
        RF_DELIBERATE_WIDTHS,
    )

    body = [abs(int(v)) for v in parts.body]
    if len(body) < RF_DELIBERATE_MIN_EDGES or min(body) <= 0:
        return False
    widths = sorted(body)
    clusters = [[widths[0]]]
    for width in widths[1:]:
        if width > clusters[-1][-1] * RF_DELIBERATE_SPLIT:
            if len(clusters) == RF_DELIBERATE_WIDTHS:
                return False
            clusters.append([width])
        else:
            clusters[-1].append(width)
    for cluster in clusters:
        middle = median(cluster)
        if any(abs(width - middle) > RF_DELIBERATE_SPREAD * middle for width in cluster):
            return False
    return True


def twins(a: FrameParts, b: FrameParts) -> bool:
    """Do two frames match edge for edge? The proof a twin found after
    the burst's silence needs (rf_burst): the fingerprint's two-level
    labels alone are too coarse that far apart."""
    from .const import RF_TWIN_FLOOR_US, RF_TWIN_TOLERANCE

    if len(a.body) != len(b.body) or len(a.header) != len(b.header):
        return False
    for x, y in zip((*a.header, *a.body), (*b.header, *b.body), strict=True):
        x, y = abs(int(x)), abs(int(y))
        if abs(x - y) > max(RF_TWIN_FLOOR_US, RF_TWIN_TOLERANCE * max(x, y)):
            return False
    return True
