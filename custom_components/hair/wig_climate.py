"""Climate matrix helpers: the dimension checklist and cell resolution.

Cold Cuts (v0.8.8). Two consumers share this module:

- The fitting flow derives the DIMENSION CHECK here: a deterministic
  checklist standing in for the full lattice (owner rulings 2026-07-28,
  mockup CC1). Nobody fits 2,689 cells; everybody can fit every mode,
  every fan speed, every swing position, both ends of the temperature
  range, and off/on -- 12 to 20 sends regardless of matrix size. The
  derivation is a pure function of the climate block (file order plus
  sorted temps, no randomness), so every install of the same file
  produces the identical list and fittings accumulate in one ledger.

- The climate entity resolves target states to cells here: nearest-temp
  snap inside the chosen branch, first-of-branch fallbacks for a fan or
  swing the file does not carry, and honest None when a mode subtree
  simply has no such state (matrices are SPARSE -- census found 158
  explicit nulls; absent combinations never became cells at import).

Vocabulary is verbatim throughout (addendum section 3): mode / fan /
swing strings are lookup keys AND entity attributes, so nothing here
case-normalizes or unifies spellings. The one mapping that exists is
MODE_ALIAS, which translates a file's mode key to the HA HVAC mode
vocabulary without touching the stored cell.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .wig_format import (
    ClimateCell,
    ClimateMatrix,
    LayoutCells,
    _temp_str,
    is_code_layout,
    lattice_cell_key,
    row_digest,
)

# File-mode -> HA HVACMode value. Direct names map to themselves; the
# two aliases are corpus fact (census: "fan" in 24 files, "cold" in 1).
# Anything else was skipped with a receipt at import, so a parsed
# matrix should only carry mappable modes -- but consumers still treat
# an unmappable mode defensively (skip, never raise).
MODE_ALIAS: dict[str, str] = {
    "cool": "cool",
    "heat": "heat",
    "dry": "dry",
    "fan_only": "fan_only",
    "heat_cool": "heat_cool",
    "auto": "auto",
    "fan": "fan_only",
    "cold": "cool",
}


def ha_mode_for(mode: str) -> str | None:
    """The HA HVAC mode string for a file mode key, or None."""
    return MODE_ALIAS.get(mode)


# Power-code display labels. Title case where cells stay verbatim
# because the power keys are OURS (file-level "off"/"on", not user
# vocabulary), so they may carry the one capitalization in the system.
_STATE_DISPLAY = {"off": "Off", "on": "On"}


def state_display_name(kind: str) -> str:
    """The human label for a power code: "off" -> "Off", "on" -> "On"."""
    return _STATE_DISPLAY.get(kind, kind)


def unit_letter(ha_unit: object) -> str:
    """HA's temperature unit (the degree-glyph "C" / "F" strings) as
    the matrix letter ("C" / "F").

    The one bridge between ``hass.config.units.temperature_unit`` and
    the wig format's unit vocabulary. Anything that is not clearly
    Fahrenheit reads as "C" -- the corpus convention and the format
    default -- so a mocked or missing config can never flip a name.
    """
    return "F" if str(ha_unit).endswith("F") else "C"


def display_temp_str(
    temp: float,
    unit: str = "C",
    display_unit: str | None = None,
    precision: float = 1.0,
) -> str:
    """One temperature, converted for DISPLAY when the viewer's unit
    differs from the matrix's native unit.

    Owner ruling 2026-07-29: matrix temps are data-native file numbers,
    so displays and minted names convert; machine keys never do. Whole-
    degree matrices convert to the nearest int (16C -> 61F, 17C -> 63F:
    the non-uniform spacing is honest, those ARE the nearest degrees).
    A sub-degree matrix (precision < 1, the six 0.5C corpus files)
    renders ONE decimal instead, because 0.5C steps are 0.9F apart and
    int rounding would collide distinct cells (22.5C and 23C both round
    to 73F). F -> C mirrors both rules. Native renders keep the file's
    own text (``_temp_str``), untouched by precision.

    The frontend's displayTemp (temperature.ts) mirrors this function
    byte-for-byte: the current-tile glow compares client-built names
    against backend-minted ones.
    """
    if display_unit is None or display_unit == unit:
        return _temp_str(temp)
    converted = temp * 9 / 5 + 32 if unit == "C" else (temp - 32) * 5 / 9
    if precision < 1:
        return f"{converted:.1f}"
    return str(round(converted))


def cell_display_name(
    cell: ClimateCell,
    unit: str = "C",
    display_unit: str | None = None,
    precision: float = 1.0,
    lattice: str | None = None,
) -> str:
    """THE human name of a cell, on every user surface.

    Owner-ruled grammar (2026-07-29, mockup CC4): spaced slashes, mode
    bare first, fan and swing labeled, temperature a bare number last:
    "cool / fan: auto / 22". The labels are load-bearing, not
    decoration: "auto" is a legal value in the mode, fan, AND swing
    vocabularies of real corpus files, so an unlabeled
    "auto / auto / auto" cannot be read back into coordinates. Values
    ride verbatim (never case-normalized, addendum section 3);
    dimensions the cell does not carry are omitted, so a depth-1 cell
    reads "dry / fan: auto" and a bare-mode cell is just its mode.
    The compact ``cell_key`` ("cool/auto/23") stays the fittings
    ledger key and must never appear on a human surface.

    Units (owner ruling 2026-07-29): when ``display_unit`` differs
    from the matrix's native ``unit``, the temperature part converts
    through ``display_temp_str``; every other part is unit-agnostic
    and rides unchanged. Callers minting a PERSISTED name (saved
    commands, the matrix clip) pass the install's unit at that moment
    and the name freezes there -- existing names never rewrite. Live
    surfaces (the Mirror label, the matrix_cell attribute) pass it
    fresh on every send. The zero-arg form stays valid and native.

    ``lattice`` (owner ruling 2026-09-19) is the extras lattice this
    cell belongs to, and it rides in parentheses BEFORE the grammar
    above, which is otherwise untouched: "(eco) cool / fan: auto / 22".
    The word is the file's own, verbatim, as every other value on this
    surface is. None means the main lattice, and the name is then byte
    for byte what it has always been.

    Load-bearing rather than decorative: ``add_command`` replaces by
    name, so without the prefix two lattices saving the same
    coordinates would mint one command, the second silently eating the
    first.
    """
    parts = [cell.mode]
    if cell.fan is not None:
        parts.append(f"fan: {cell.fan}")
    if cell.swing is not None:
        parts.append(f"swing: {cell.swing}")
    if cell.temp is not None:
        parts.append(
            display_temp_str(cell.temp, unit, display_unit, precision)
        )
    name = " / ".join(parts)
    return f"({lattice}) {name}" if lattice else name


#: Above this many values a spanned mode, fan or swing reads "any"
#: rather than listing them. Two or three values are worth naming
#: ("cool|heat_cool"); a dozen are not, and "any" would overclaim for
#: two.
SPANNED_LIST_MAX = 3


def _spanned_word(value: object) -> str:
    """One value of a spanned set, verbatim. A dimension one member
    does not carry reads "-": no corpus vocabulary holds that word, so
    it cannot be mistaken for a real value."""
    return "-" if value is None else str(value)


def _spanned_temps(
    values: tuple,
    unit: str,
    display_unit: str | None,
    precision: float,
) -> str:
    """A spanned temperature, as its contiguous runs: "18-30" for one
    run, "16-18|20-32" where the file skips a value, and a run of one as
    its number ("16-18|20|22-32"). Contiguous means one step of the
    matrix's precision apart. Listing every value instead reads as a
    wall of numbers on a real file whose dry group skips one degree.
    """
    temps = [v for v in values if v is not None]
    step = precision or 1.0

    def _shown(temp: float) -> str:
        return display_temp_str(temp, unit, display_unit, precision)

    runs: list[list[float]] = []
    for temp in temps:
        if runs and abs((temp - runs[-1][-1]) - step) < 1e-6:
            runs[-1].append(temp)
        else:
            runs.append([temp])
    parts = [
        _shown(run[0]) if len(run) == 1
        else f"{_shown(run[0])}-{_shown(run[-1])}"
        for run in runs
    ]
    if len(temps) < len(values):
        parts.append("-")
    return "|".join(parts)


def spanned_display_name(
    cell: ClimateCell,
    spanned: dict[str, tuple],
    unit: str = "C",
    display_unit: str | None = None,
    precision: float = 1.0,
    lattice: str | None = None,
) -> str:
    """The name of a press whose code the file stores under several
    settings: what the press pins down, and what it does not.

    A file that stores one code at every temperature of dry, because
    the unit ignores temperature there, cannot say which of those
    temperatures a press of that code meant. Naming one of them, as the
    index used to (the last one it met), shows a setting nobody chose.
    So the dimensions the stored cells disagree on are named as the set
    they could be, in ``cell_display_name``'s grammar and units:

    - a temperature as its contiguous runs at the matrix's precision:
      one range when there is one run ("dry / fan: auto / 18-30"), the
      runs joined by "|" where the file skips a value ("16-18|20-32");
    - any other dimension as its values when there are three or fewer
      ("cool|heat_cool / fan: medium / 25"), and as "any" above that.

    ``cell`` supplies every dimension that is NOT spanned, which all the
    stored cells agree on. ``spanned`` maps a dimension to its values,
    already sorted. No corpus vocabulary value contains "|" or equals
    "any", and a range is never a number, so such a name can never be
    mistaken for a real cell's. ``lattice`` keeps the "(eco) " prefix.
    """
    def _dim(name: str, value: object) -> str | None:
        values = spanned.get(name)
        if not values:
            return None if value is None else str(value)
        if len(values) > SPANNED_LIST_MAX:
            return "any"
        return "|".join(_spanned_word(v) for v in values)

    parts = [_dim("mode", cell.mode) or "-"]
    fan = _dim("fan", cell.fan)
    if fan is not None:
        parts.append(f"fan: {fan}")
    swing = _dim("swing", cell.swing)
    if swing is not None:
        parts.append(f"swing: {swing}")
    temps = spanned.get("temp")
    if temps:
        parts.append(_spanned_temps(
            tuple(temps), unit, display_unit, precision,
        ))
    elif cell.temp is not None:
        parts.append(
            display_temp_str(cell.temp, unit, display_unit, precision)
        )
    name = " / ".join(parts)
    return f"({lattice}) {name}" if lattice else name


def pronto_text_key(pronto: str | None) -> str | None:
    """Compare Pronto by content, not by whitespace and case.

    Equal keys mean equal timings: ``ProntoCommand`` reads the words
    with ``split()`` and ``int(word, 16)`` and keeps no text. Two cells
    with equal keys therefore transmit exactly the same thing, which is
    what lets the merged-group send name one of them for the other.
    """
    if not pronto:
        return None
    return " ".join(pronto.split()).upper()


def pronto_digest(pronto: str | None) -> str | None:
    """A short digest of a cell's normalized Pronto text.

    How the stored index finds a cell's merged group from the cell
    itself. Coordinates cannot do it, because a file may hold two cells
    at one coordinate with different codes, and text is what tells
    them apart. Eight bytes, so a stored index carries sixteen hex
    characters per member rather than a whole code.
    """
    import hashlib

    key = pronto_text_key(pronto)
    if key is None:
        return None
    return hashlib.blake2b(key.encode(), digest_size=8).hexdigest()


def exact_cell(
    matrix: ClimateMatrix,
    mode: str,
    fan: str | None = None,
    swing: str | None = None,
    temp: float | None = None,
    cells: list[ClimateCell] | None = None,
) -> ClimateCell | None:
    """The cell at EXACTLY these coordinates, or None.

    No snapping and no first-of-branch fallbacks, unlike
    ``resolve_cell``: the cell browser and save-state-as-command send
    coordinates read off the matrix itself (Cold Cuts second half,
    2026-07-29), so a miss means a stale or hand-rolled caller and the
    honest answer is "no such state", never a nearby one.

    ``cells`` searches that list instead of ``matrix.cells``, which is
    how an extras lattice is reached (extras-in-the-matrix-card.md 3b).
    The contract above is unchanged and applies to an extra exactly as
    it does to the main lattice: no snapping there either, and above
    all no falling back to the main lattice, because every coordinate
    the two share carries a DIFFERENT code and a fallback would
    transmit the wrong frame while reporting success. Omitted, the
    search is byte for byte what it has always been.
    """
    temp = float(temp) if temp is not None else None
    for cell in (matrix.cells if cells is None else cells):
        if (
            cell.mode == mode
            and cell.fan == fan
            and cell.swing == swing
            and cell.temp == temp
        ):
            return cell
    return None


# Checklist sections, in walk order (mockup CC1). OFF is last so the
# session leaves the unit off.
SECTION_START = "start"
SECTION_MODES = "modes"
SECTION_FAN = "fan"
SECTION_SWING = "swing"
SECTION_TEMP = "temp"
SECTION_WRAP = "wrap"


@dataclass
class ChecklistRow:
    """One dimension-check row: a sendable state plus display facts.

    ``key`` is the fitting record key (``cell_key`` for matrix cells,
    literal "on" / "off" for the power codes). ``context`` carries the
    section's held-constant coordinates for the frontend's "in Cool
    23, fan auto" label; row-specific coordinates live in mode / fan /
    swing / temp.
    """

    key: str
    section: str
    pronto: str
    send_count: int = 1
    mode: str | None = None
    fan: str | None = None
    swing: str | None = None
    temp: float | None = None
    # True when this row's mode subtree has no temperature dimension
    # (depth-1 branches; the dialog says so inline).
    temp_less: bool = False
    # "min" / "max" on the temperature-range rows.
    temp_role: str | None = None
    # Which extras lattice this row samples (extras-fitting-plan.md 3).
    # Both None on a main-lattice row AND on the two power rows: on and
    # off belong to the matrix, never to a lattice, and a preset has no
    # power code of its own.
    axis: str | None = None
    lattice: str | None = None


class _Branches:
    """Cells indexed mode -> fan -> swing -> sorted temps.

    ``cells`` is the lattice to index and ``matrix`` supplies only the
    vocabulary to ORDER by (extras-fitting-plan.md 3). Omit ``cells``
    and this is the main lattice, exactly as it always was, which is
    how ``resolve_cell`` still uses it. Pass an extra's cells and the
    same ordering rule applies to them: declared order first, observed
    strays after, and -- the part that matters for an extra -- a value
    the matrix declares but these cells never carry is DROPPED, never
    walked. Membership comes from the cells; the vocabulary only says
    in what order. An extra is usually narrower than the main lattice
    (one real file's ``eco`` carries fan ``auto`` alone across four
    modes), and a sampler that walked the matrix's declared fans would
    invent rows that lattice does not have.
    """

    def __init__(
        self, matrix: ClimateMatrix, cells: list[ClimateCell] | None = None,
    ) -> None:
        self.matrix = matrix
        self.by_mode: dict[str, list[ClimateCell]] = {}
        self.index: dict[
            tuple[str, str | None, str | None], dict[float | None, ClimateCell]
        ] = {}
        for cell in (matrix.cells if cells is None else cells):
            self.by_mode.setdefault(cell.mode, []).append(cell)
            self.index.setdefault(
                (cell.mode, cell.fan, cell.swing), {}
            )[cell.temp] = cell

    def modes(self) -> list[str]:
        """Declared order first (advisory), then undeclared observed."""
        ordered = [m for m in self.matrix.modes if m in self.by_mode]
        ordered += [m for m in self.by_mode if m not in ordered]
        return ordered

    def fans(self, mode: str) -> list[str]:
        observed: list[str] = []
        for cell in self.by_mode.get(mode, []):
            if cell.fan is not None and cell.fan not in observed:
                observed.append(cell.fan)
        ordered = [f for f in self.matrix.fan_modes if f in observed]
        ordered += [f for f in observed if f not in ordered]
        return ordered

    def swings(self, mode: str, fan: str | None) -> list[str]:
        observed: list[str] = []
        for cell in self.by_mode.get(mode, []):
            if cell.fan == fan and cell.swing is not None \
                    and cell.swing not in observed:
                observed.append(cell.swing)
        ordered = [s for s in self.matrix.swing_modes if s in observed]
        ordered += [s for s in observed if s not in ordered]
        return ordered

    def temps(
        self, mode: str, fan: str | None, swing: str | None
    ) -> list[float]:
        branch = self.index.get((mode, fan, swing), {})
        return sorted(t for t in branch if t is not None)

    def cell(
        self, mode: str, fan: str | None, swing: str | None,
        temp: float | None,
    ) -> ClimateCell | None:
        return self.index.get((mode, fan, swing), {}).get(temp)

    def richest_mode(self) -> str | None:
        modes = self.modes()
        if not modes:
            return None
        return max(modes, key=lambda m: (len(self.by_mode[m]),
                                         -modes.index(m)))

    def representative(self, mode: str) -> ClimateCell | None:
        """The mode's one checklist cell: first fan, first swing, median
        temp -- or the branch's bare cell when a dimension is absent."""
        fans = self.fans(mode)
        fan = fans[0] if fans else None
        swings = self.swings(mode, fan)
        swing = swings[0] if swings else None
        temps = self.temps(mode, fan, swing)
        if temps:
            return self.cell(mode, fan, swing, temps[len(temps) // 2])
        return self.cell(mode, fan, swing, None)


class _LayoutBranches(_Branches):
    """``_Branches`` for a code layout's lattice, read from the layout.

    Same answers a written-out lattice would give, without walking it:
    a mode's fans, swings and temperatures are the layout's axes where a
    field encodes them in that mode, and a cell is built when asked for.
    """

    def __init__(self, matrix: ClimateMatrix, cells: LayoutCells) -> None:
        self.matrix = matrix
        self.cells = cells
        self.layout = cells.layout
        self.by_mode = {  # type: ignore[assignment]
            mode: range(self._count(mode)) for mode in self.layout.axes["mode"]
        }
        self.index = {}

    def _axis(self, mode: str, axis: str) -> list:
        if axis in self.layout.mode_axes(mode):
            return list(self.layout.axes[axis])
        return []

    def _count(self, mode: str) -> int:
        n = 1
        for axis in self.layout.mode_axes(mode):
            if axis != "preset":
                n *= len(self.layout.axes[axis])
        return n

    def fans(self, mode: str) -> list[str]:
        return self._axis(mode, "fan")

    def swings(self, mode: str, fan: str | None) -> list[str]:
        return self._axis(mode, "swing")

    def temps(
        self, mode: str, fan: str | None, swing: str | None
    ) -> list[float]:
        return [float(t) for t in self._axis(mode, "temp")]

    def cell(
        self, mode: str, fan: str | None, swing: str | None,
        temp: float | None,
    ) -> ClimateCell | None:
        if mode not in self.by_mode:
            return None
        wanted = {"fan": fan, "swing": swing, "temp": temp}
        state: dict = {"mode": mode, "power": "on"}
        for axis in self.layout.mode_axes(mode):
            if axis == "preset":
                continue
            value = wanted.get(axis)
            if value is None:
                return None
            state[axis] = value
        if any(wanted[a] is not None for a in wanted
               if a not in self.layout.mode_axes(mode)):
            return None
        try:
            return self.cells.cell_for(state)
        except ValueError:
            return None


def _branches(
    matrix: ClimateMatrix, cells: list[ClimateCell] | None = None,
) -> _Branches:
    lattice = matrix.cells if cells is None else cells
    if isinstance(lattice, LayoutCells):
        return _LayoutBranches(matrix, lattice)
    return _Branches(matrix, cells)


def layout_presets(matrix: ClimateMatrix | None) -> list[str]:
    """A code layout's presets, main lattice first, or ``[]``.

    A layout's preset is a field like any other: every state can be
    built with every preset, so the thermostat offers them as HA preset
    modes that apply to the current state, rather than as an extras
    lattice reached from the matrix card. Empty when the matrix is not a
    layout or the layout has one preset at most.
    """
    if matrix is None or not is_code_layout(matrix):
        return []
    presets = matrix.code_layout.axes.get("preset") or []
    return list(presets) if len(presets) > 1 else []


def layout_lattice(
    matrix: ClimateMatrix, preset: str | None,
) -> list[ClimateCell] | None:
    """The cells of ``preset`` in a code layout: the main lattice for its
    first preset, that preset's extras lattice otherwise, None when the
    layout has no such preset."""
    presets = layout_presets(matrix)
    if not presets or preset is None or preset == presets[0]:
        return matrix.cells
    for extra in matrix.extras:
        if extra.axis == "preset" and extra.key == preset:
            return extra.cells
    return None


def layout_functions(matrix: ClimateMatrix | None) -> list[str]:
    """A code layout's on/off functions (nanoe-X, ...), or ``[]``."""
    if matrix is None or not is_code_layout(matrix):
        return []
    return list(matrix.code_layout.functions)


def with_functions(
    matrix: ClimateMatrix, cell: ClimateCell, lattice: str | None,
    functions: dict[str, bool],
) -> ClimateCell:
    """``cell`` with its code rebuilt to carry the layout's functions.

    A layout's lattice cells are built with every function off; a
    function that is on changes the code, so the cell sent is built
    again from its own state, its preset (``lattice``, None for the
    main one) and the functions. ``cell`` itself when every function
    is off, which is the code it already holds.
    """
    names = layout_functions(matrix)
    if not names or not any(functions.get(n) for n in names):
        return cell
    from .code_layout import build

    layout = matrix.code_layout
    state: dict[str, Any] = {"mode": cell.mode, "power": "on"}
    for axis, value in (("fan", cell.fan), ("swing", cell.swing),
                        ("temp", cell.temp)):
        if value is not None:
            state[axis] = value
    presets = layout.axes.get("preset")
    if presets:
        state["preset"] = lattice or presets[0]
    for n in names:
        state[n] = "on" if functions.get(n) else "off"
    return replace(cell, pronto=build(layout, layout.complete(state)))


def _sample_lattice(
    matrix: ClimateMatrix,
    cells: list[ClimateCell],
    seen: set[str],
    axis: str | None = None,
    lattice: str | None = None,
) -> list[ChecklistRow]:
    """One lattice's sampled rows: every mode, every fan of the richest
    mode, every swing of that mode's primary fan, and the two ends of
    its temperature range.

    THE SAME SAMPLER FOR EVERY LATTICE (extras-fitting-plan.md ruling
    1). This is the body that sat between the ``on`` and ``off`` rows,
    lifted unchanged so it can be called once for the matrix and once
    per extra. It is not forked: a Perfect Fit means the same depth of
    proof everywhere in the file, and two samplers would drift.

    ``cells`` is the lattice and ``matrix`` only the vocabulary to order
    by (see ``_Branches``). ``seen`` is SHARED across every call for one
    checklist, and the key each row enters it under is qualified by its
    lattice (``lattice_cell_key``): unqualified, the main lattice's rows
    would eat the extras rows at the same coordinates. Power rows are
    the caller's; a lattice contributes neither.
    """
    branches = _branches(matrix, cells)
    rows: list[ChecklistRow] = []

    def _add(section: str, cell: ClimateCell | None, **extra) -> None:
        if cell is None:
            return
        key = lattice_cell_key(cell, axis, lattice)
        if key in seen:
            return
        seen.add(key)
        temps_here = branches.temps(cell.mode, cell.fan, cell.swing)
        rows.append(ChecklistRow(
            key=key, section=section, pronto=cell.pronto,
            send_count=cell.send_count, mode=cell.mode, fan=cell.fan,
            swing=cell.swing, temp=cell.temp,
            temp_less=not temps_here, axis=axis, lattice=lattice,
            **extra,
        ))

    for mode in branches.modes():
        _add(SECTION_MODES, branches.representative(mode))

    rich = branches.richest_mode()
    if rich is not None:
        rich_fans = branches.fans(rich)
        for fan in rich_fans:
            swings = branches.swings(rich, fan)
            swing = swings[0] if swings else None
            temps = branches.temps(rich, fan, swing)
            cell = (
                branches.cell(rich, fan, swing, temps[len(temps) // 2])
                if temps else branches.cell(rich, fan, swing, None)
            )
            _add(SECTION_FAN, cell)

        primary_fan = rich_fans[0] if rich_fans else None
        for swing in branches.swings(rich, primary_fan):
            temps = branches.temps(rich, primary_fan, swing)
            cell = (
                branches.cell(
                    rich, primary_fan, swing, temps[len(temps) // 2]
                )
                if temps else branches.cell(rich, primary_fan, swing, None)
            )
            _add(SECTION_SWING, cell)

        prim_swings = branches.swings(rich, primary_fan)
        primary_swing = prim_swings[0] if prim_swings else None
        temps = branches.temps(rich, primary_fan, primary_swing)
        if temps:
            _add(
                SECTION_TEMP,
                branches.cell(rich, primary_fan, primary_swing, temps[0]),
                temp_role="min",
            )
            _add(
                SECTION_TEMP,
                branches.cell(rich, primary_fan, primary_swing, temps[-1]),
                temp_role="max",
            )
    return rows


def dimension_checklist(matrix: ClimateMatrix) -> list[ChecklistRow]:
    """The dimension check: deterministic, dedup'd, off last.

    ``on`` first and ``off`` last, both the MATRIX's: an extras lattice
    contributes neither. Between them the main lattice's rows, in
    exactly their old position and order, then each extras lattice in
    wig order through the same sampler (extras-fitting-plan.md 3). A
    matrix with no extras produces the byte-identical list it always
    did; that is what keeps every existing checklist, digest and
    completeness verdict where it is.
    """
    rows: list[ChecklistRow] = []
    seen: set[str] = set()

    if matrix.on is not None:
        rows.append(ChecklistRow(
            key="on", section=SECTION_START, pronto=matrix.on,
        ))
        seen.add("on")

    rows += _sample_lattice(matrix, matrix.cells, seen)
    for extra in getattr(matrix, "extras", None) or ():
        rows += _sample_lattice(
            matrix, extra.cells, seen, axis=extra.axis, lattice=extra.key,
        )

    rows.append(ChecklistRow(
        key="off", section=SECTION_WRAP, pronto=matrix.off,
    ))
    return rows


def dimension_checklist_digests(matrix: ClimateMatrix) -> set[str]:
    """The row digest of every entry ``dimension_checklist`` samples.

    Review 2026-08-08, item 4b (the Toyotomi hole): ``bundle_is_complete``
    used to ask only "did every row THIS BUNDLE carries work", never "does
    this bundle carry every row the checklist expects". A bundle missing a
    sampled row -- an old partial attestation, a hand-edited file, anything
    not written by the current Save dialog -- read PERFECT anyway, because
    nothing it was shown was wrong; something was just never asked. This is
    the expected set `bundle_is_complete` now requires a matrix bundle's
    WORKED digests to cover.

    Digested the same way ``wig_save._checklist_rows`` binds these rows for
    attestation (``row_digest(pronto, 0, False)``), so the two stay unable
    to disagree about what one dimension-checklist row IS.
    """
    return {row_digest(row.pronto, 0, False) for row in dimension_checklist(matrix)}


def matrix_summary(matrix: ClimateMatrix) -> dict:
    """The one-line matrix summary the closet and device page render.

    Owner ruling 2026-07-28: wigs/list and the full device payload both
    carry this block so the frontend can say "300 states, 5 modes,
    16-30" without ever loading cells. Declared vocabulary order leads
    (it is advisory display order, same rule as _Branches), observed
    values the file forgot to declare follow, and values declared but
    never observed are dropped -- the summary describes what the
    matrix can actually do, not what its header claims.
    """
    if is_code_layout(matrix):
        return _layout_summary(matrix)
    modes_seen: list[str] = []
    fans_seen: list[str] = []
    swings_seen: list[str] = []
    for cell in matrix.cells:
        if cell.mode not in modes_seen:
            modes_seen.append(cell.mode)
        if cell.fan is not None and cell.fan not in fans_seen:
            fans_seen.append(cell.fan)
        if cell.swing is not None and cell.swing not in swings_seen:
            swings_seen.append(cell.swing)

    def _ordered(declared: list[str], observed: list[str]) -> list[str]:
        out = [v for v in declared if v in observed]
        out += [v for v in observed if v not in out]
        return out

    return {
        "cells": len(matrix.cells),
        # Whether the matrix carries a discrete On power code; many
        # files only have Off. The frontend needs this to bound the
        # clip-confirm count honestly (bench bug 2026-07-29).
        "has_on": matrix.on is not None,
        "modes": _ordered(matrix.modes, modes_seen),
        "fan_modes": _ordered(matrix.fan_modes, fans_seen),
        "swing_modes": _ordered(matrix.swing_modes, swings_seen),
        # Bounds stay NATIVE with the unit riding along (owner ruling
        # 2026-07-29): the frontend converts for display per render,
        # the payload never pre-converts.
        "min_temp": matrix.min_temp,
        "max_temp": matrix.max_temp,
        "unit": matrix.unit,
        # WHAT A TRIM COST, for the summary line's last clause (owner
        # ruling 2026-09-22, replacing the Thinned badge). Present ONLY
        # on a trimmed matrix, so every other summary, and every payload
        # built from one, is byte for byte what it was.
        #
        # ``from`` is the size before the FIRST trim, so a matrix
        # trimmed twice still reads from its original size; ``to`` is
        # what it holds now, counted the way the record counts, across
        # every lattice.
        **_trimmed_summary(matrix),
    }


def _layout_summary(matrix: ClimateMatrix) -> dict:
    """``matrix_summary`` for a code layout, from its axes: every value it
    declares is one it encodes (the parser refuses an axis no field
    encodes), and its states are counted, never walked."""
    layout = matrix.code_layout
    return {
        "cells": len(matrix.cells) + sum(len(e.cells) for e in matrix.extras),
        "has_on": matrix.on is not None,
        "modes": list(matrix.modes),
        "fan_modes": list(matrix.fan_modes),
        "swing_modes": list(matrix.swing_modes),
        "min_temp": matrix.min_temp,
        "max_temp": matrix.max_temp,
        "unit": matrix.unit,
        "code_layout": {
            "states": layout.state_count(),
            "frames": len(layout.frames),
            "fields": len(layout.fields),
            "witnesses": len(layout.witnesses),
        },
    }


def _trimmed_summary(matrix: ClimateMatrix) -> dict:
    """``{"trimmed": {"from": N, "to": M}}``, or nothing at all.

    Defensive about the record's shape: it rides the file as an unknown
    key, so a hand-edited or foreign ``hair_thinning`` must not be able
    to put a broken clause on the card. Anything that is not a list of
    objects with two whole numbers is ignored.
    """
    history = (matrix.extra or {}).get("hair_thinning")
    if not isinstance(history, list) or not history:
        return {}
    first = history[0]
    if not isinstance(first, dict):
        return {}
    kept, removed = first.get("kept_cells"), first.get("removed_cells")
    if not isinstance(kept, int) or not isinstance(removed, int):
        return {}
    if isinstance(kept, bool) or isinstance(removed, bool):
        return {}
    before = kept + removed
    now = len(matrix.cells) + sum(
        len(extra.cells) for extra in (matrix.extras or ())
    )
    if before <= 0:
        return {}
    return {"trimmed": {"from": before, "to": now}}


def resolve_cell(
    matrix: ClimateMatrix,
    mode: str,
    fan: str | None = None,
    swing: str | None = None,
    temp: float | None = None,
    cells: list[ClimateCell] | None = None,
) -> ClimateCell | None:
    """The entity's lookup: the cell nearest the requested state.

    Mode must match a real subtree (the caller already alias-mapped
    from HVACMode back to the file's verbatim key). Fan and swing fall
    back to the branch's first value when the requested one does not
    exist there; temp snaps to the nearest available in the final
    branch. Returns None only when the mode subtree has no cells at
    all -- callers log and refuse, never KeyError (sparse matrices are
    corpus fact).

    ``cells`` resolves against another lattice of the same matrix (a
    code layout's preset, ``layout_lattice``) instead of the main one.
    """
    branches = _branches(matrix, cells)
    if mode not in branches.by_mode:
        return None
    fans = branches.fans(mode)
    use_fan = fan if fan in fans else (fans[0] if fans else None)
    swings = branches.swings(mode, use_fan)
    use_swing = swing if swing in swings else (swings[0] if swings else None)
    temps = branches.temps(mode, use_fan, use_swing)
    if not temps:
        return branches.cell(mode, use_fan, use_swing, None)
    target = (
        temps[len(temps) // 2] if temp is None
        else min(temps, key=lambda t: abs(t - temp))
    )
    return branches.cell(mode, use_fan, use_swing, target)


# ---------------------------------------------------------------------------
# Per-mode capabilities (GH #168)
# ---------------------------------------------------------------------------
#
# What the climate entity offers in each mode, read from the mode's own
# cells: the fans and swings it carries, and whether temperature means
# anything there. An axis is OFFERED only when choosing a different value
# of it can change the code: a mode with one fan, or whose fans all send
# the same code, has no fan to choose, and the same goes for swing and
# temperature. Static-temperature dry modes are real and common (10 of
# the 20 matrices on the test box store one dry code at every
# temperature), and a dial that changes nothing is a dial that lies.
#
# NO COVERAGE EXCEPTION. A mode that is missing cells it should have
# cannot be told apart from one that has a single value by design. The
# comb's one completeness check (``missing-cell``) finds a hole inside a
# temperature run of three or more, and that never turns a varying axis
# into one that looks static: an axis is hidden only when every value
# the mode does carry gives the same code. A SmartIR null is "a state the
# device does not have" and leaves no trace in the matrix. So the rule
# applies as stated, with no exception.
#
# Main lattice only. Extras lattices never drive the entity's lists.


@dataclass(frozen=True)
class ModeCapabilities:
    """What one mode offers: values in display order, () when hidden."""

    fans: tuple[str, ...]
    swings: tuple[str, ...]
    temps: tuple[float, ...]
    has_temperature: bool


def _axis_changes_code(cells: list[ClimateCell], axis: str) -> bool:
    """Can choosing a different value of ``axis`` change the code?

    Cells are grouped by every OTHER coordinate. Within a group holding
    two or more values of the axis, more than one code means the axis
    matters. An axis with fewer than two values never does. When no
    group holds two values at all, the axis cannot be compared and is
    kept (the conservative answer: a setting is shown rather than
    hidden on no evidence).
    """
    others = [d for d in ("fan", "swing", "temp") if d != axis]
    values = {getattr(c, axis) for c in cells if getattr(c, axis) is not None}
    if len(values) < 2:
        return False
    groups: dict[tuple, dict[Any, set[str | None]]] = {}
    for cell in cells:
        value = getattr(cell, axis)
        if value is None:
            continue
        key = tuple(getattr(cell, d) for d in others)
        groups.setdefault(key, {}).setdefault(value, set()).add(
            pronto_text_key(cell.pronto)
        )
    compared = False
    for by_value in groups.values():
        if len(by_value) < 2:
            continue
        compared = True
        codes: set[str | None] = set()
        for found in by_value.values():
            codes |= found
        if len(codes) > 1:
            return True
    return not compared


def _ordered(declared: list[str], observed: list[str]) -> tuple[str, ...]:
    ordered = [v for v in declared if v in observed]
    ordered += [v for v in observed if v not in ordered]
    return tuple(ordered)


def mode_capabilities(matrix: ClimateMatrix, mode: str) -> ModeCapabilities | None:
    """The mode's offered fans, swings and temperatures, or None when the
    matrix has no cell in that mode."""
    if isinstance(matrix.cells, LayoutCells):
        return _layout_capabilities(matrix.cells.layout, mode)
    cells = [c for c in matrix.cells if c.mode == mode]
    if not cells:
        return None
    fans: list[str] = []
    swings: list[str] = []
    for cell in cells:
        if cell.fan is not None and cell.fan not in fans:
            fans.append(cell.fan)
        if cell.swing is not None and cell.swing not in swings:
            swings.append(cell.swing)
    temps = tuple(sorted({c.temp for c in cells if c.temp is not None}))
    return ModeCapabilities(
        fans=_ordered(matrix.fan_modes, fans)
        if _axis_changes_code(cells, "fan") else (),
        swings=_ordered(matrix.swing_modes, swings)
        if _axis_changes_code(cells, "swing") else (),
        temps=temps,
        has_temperature=_axis_changes_code(cells, "temp"),
    )


def _layout_capabilities(layout: Any, mode: str) -> ModeCapabilities | None:
    """A code layout's mode capabilities: an axis is offered where a
    field encodes it in that mode, which is exactly when choosing a
    different value can change the code."""
    if mode not in layout.axes["mode"]:
        return None
    axes = layout.mode_axes(mode)

    def offered(axis: str) -> tuple:
        values = layout.axes.get(axis) or []
        return tuple(values) if axis in axes and len(values) > 1 else ()

    temps = tuple(float(t) for t in layout.axes["temp"]) if "temp" in axes \
        else ()
    return ModeCapabilities(
        fans=offered("fan"), swings=offered("swing"), temps=temps,
        has_temperature=len(temps) > 1,
    )


def matrix_capabilities(matrix: ClimateMatrix) -> dict[str, ModeCapabilities]:
    """``mode_capabilities`` for every mode the main lattice carries."""
    out: dict[str, ModeCapabilities] = {}
    modes = (
        matrix.cells.layout.axes["mode"]
        if isinstance(matrix.cells, LayoutCells)
        else dict.fromkeys(c.mode for c in matrix.cells)
    )
    for mode in modes:
        caps = mode_capabilities(matrix, mode)
        if caps is not None:
            out[mode] = caps
    return out


def combined_temperature_range(
    matrix: ClimateMatrix,
    capabilities: dict[str, ModeCapabilities] | None = None,
) -> tuple[float, float]:
    """One range for every mode, from the cells that remain.

    Taken from the modes where temperature changes the code, so a static
    dry mode stored at every temperature cannot widen the dial. Falls
    back to every temperature-bearing cell, then to the file's bounds,
    so a matrix always answers. The frame's bounds survive a thinning
    unchanged; the cells are what the unit really has.
    """
    caps = capabilities if capabilities is not None else matrix_capabilities(matrix)
    temps = [t for c in caps.values() if c.has_temperature for t in c.temps]
    if not temps:
        temps = [t for c in caps.values() for t in c.temps]
    if not temps:
        return float(matrix.min_temp), float(matrix.max_temp)
    return float(min(temps)), float(max(temps))
