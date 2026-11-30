"""A SmartIR climate file written in Fahrenheit imports as Fahrenheit (GH #336).

SmartIR files carry no unit: SmartIR reads the numbers in the Home
Assistant install's unit. HAIR's converter left every one in Celsius,
so a 61 to 86 file became a 61 to 86 C matrix and a Fahrenheit install
showed 142 to 187. Seventeen files in the SmartIR corpus are written
this way. The converter now reads a declared ``temperatureUnit``, then
a minimum of 50 or above as Fahrenheit, then Celsius as before.

Every code here is made up. The file's shape (mode, fan, swing, then 61
to 86 in whole degrees) follows the report; no cell comes from it.
"""
from __future__ import annotations

import base64
import dataclasses
import json

import pytest

from custom_components.hair.tests.test_wig_climate import _smartir_file
from custom_components.hair.wig_adapters import convert
from custom_components.hair.wig_climate import (
    display_temp_str,
    matrix_summary,
    resolve_cell,
)
from custom_components.hair.wig_format import (
    cells_content_hash,
    parse_wig,
    serialize_wig,
    wig_content_hash,
)

FAHRENHEIT_FOLD = "temperatures read as Fahrenheit: 61 to 86 cannot be Celsius"


def _code(n: int) -> str:
    """A made-up Broadlink packet, different for every ``n``."""
    payload = bytes([0x12, n >> 8 & 0xFF, n & 0xFF, 0x24, 0x12, 0x12,
                     0x24, 0x12, 0x12, 0x24])
    packet = bytes([0x26, 0x00, len(payload), 0x00]) + payload
    return base64.b64encode(packet).decode()


def _fahrenheit_file(low: int = 61, high: int = 86, **header) -> str:
    """The report's shape: four modes, four fans, swing and stop, whole
    degrees from ``low`` to ``high``. ``_code(temp)`` sits under cool,
    auto, stop, so a test can tell which cell was picked."""
    n = 1000
    commands: dict = {"off": _code(1)}
    for mode in ("cool", "dry", "fan_only", "heat"):
        commands[mode] = {}
        for fan in ("auto", "low", "mid", "high"):
            commands[mode][fan] = {}
            for swing in ("swing", "stop"):
                cells = {}
                for temp in range(low, high + 1):
                    if (mode, fan, swing) == ("cool", "auto", "stop"):
                        cells[str(temp)] = _code(temp)
                    else:
                        n += 1
                        cells[str(temp)] = _code(n)
                commands[mode][fan][swing] = cells
    data = {
        "manufacturer": "Fixture",
        "supportedModels": ["FX-F1"],
        "supportedController": "Broadlink",
        "commandsEncoding": "Base64",
        "minTemperature": float(low),
        "maxTemperature": float(high),
        "precision": 1,
        "operationModes": ["cool", "dry", "fan_only", "heat"],
        "fanModes": ["auto", "low", "mid", "high"],
        "swingModes": ["swing", "stop"],
        **header,
        "commands": commands,
    }
    return json.dumps(data)


def _one(text: str):
    result = convert(text, "x.json")
    assert result.error is None, result.error
    assert len(result.wigs) == 1
    return result, result.wigs[0].climate


class TestTheRange:
    def test_a_61_to_86_file_is_fahrenheit_with_its_numbers_untouched(self):
        result, matrix = _one(_fahrenheit_file())
        assert matrix.unit == "F"
        assert (matrix.min_temp, matrix.max_temp) == (61.0, 86.0)
        temps = sorted({c.temp for c in matrix.cells if c.temp is not None})
        assert temps == [float(t) for t in range(61, 87)]
        assert FAHRENHEIT_FOLD in result.folds

    def test_the_wig_says_so_and_reads_back(self):
        _, matrix = _one(_fahrenheit_file())
        wig = convert(_fahrenheit_file(), "x.json").wigs[0]
        text = serialize_wig(wig)
        assert '"unit": "F"' in text
        again = parse_wig(text)
        assert again.ok, again.errors
        assert again.wig.climate.unit == "F"
        assert cells_content_hash(again.wig.climate) == cells_content_hash(matrix)

    def test_the_summary_and_a_set_to_72_send_the_72_cell(self):
        _, matrix = _one(_fahrenheit_file())
        summary = matrix_summary(matrix)
        assert summary["unit"] == "F"
        cell = resolve_cell(matrix, "cool", "auto", "stop", 72.0)
        assert cell is not None and cell.temp == 72.0
        assert cell.pronto == next(
            c.pronto for c in matrix.cells
            if (c.mode, c.fan, c.swing, c.temp) == ("cool", "auto", "stop", 72.0)
        )

    def test_a_celsius_install_shows_it_converted(self):
        assert display_temp_str(61.0, "F", "F") == "61"
        assert display_temp_str(72.0, "F", "C") == "22"
        assert display_temp_str(86.0, "F", "C") == "30"

    @pytest.mark.parametrize(("low", "high"), [(60, 86), (62, 82), (64, 88)])
    def test_every_corpus_range_reads_as_fahrenheit(self, low, high):
        _, matrix = _one(_fahrenheit_file(low, high))
        assert matrix.unit == "F"

    def test_the_line_is_fifty(self):
        _, at = _one(_fahrenheit_file(50, 60))
        assert at.unit == "F"
        _, below = _one(_fahrenheit_file(49, 60))
        assert below.unit == "C"


class TestTheDeclaredUnit:
    @pytest.mark.parametrize("declared", ["F", "f", "°F", " °f ", "ºF"])
    def test_a_declared_f_wins_over_a_celsius_range(self, declared):
        result, matrix = _one(
            _fahrenheit_file(16, 30, temperatureUnit=declared)
        )
        assert matrix.unit == "F"
        # The file said so; there is nothing HAIR read to report.
        assert not any("Fahrenheit" in fold for fold in result.folds)

    @pytest.mark.parametrize("declared", ["C", "c", "°C"])
    def test_a_declared_c_wins_over_a_fahrenheit_range(self, declared):
        result, matrix = _one(
            _fahrenheit_file(61, 86, temperatureUnit=declared)
        )
        assert matrix.unit == "C"
        assert not any("Fahrenheit" in fold for fold in result.folds)

    def test_anything_else_is_ignored_with_a_fold_and_the_range_decides(self):
        result, matrix = _one(
            _fahrenheit_file(16, 30, temperatureUnit="kelvin")
        )
        assert matrix.unit == "C"
        assert 'temperatureUnit "kelvin" is not C or F, so it was ignored' \
            in result.folds
        result, matrix = _one(
            _fahrenheit_file(61, 86, temperatureUnit="kelvin")
        )
        assert matrix.unit == "F"
        assert FAHRENHEIT_FOLD in result.folds


class TestCelsiusFilesAreUnchanged:
    def test_a_16_to_30_file_stays_celsius_and_writes_no_unit(self):
        result = convert(_smartir_file(), "x.json")
        assert result.error is None
        wig = result.wigs[0]
        assert wig.climate.unit == "C"
        assert '"unit"' not in serialize_wig(wig)
        assert not any(
            "Fahrenheit" in fold or "temperatureUnit" in fold
            for fold in result.folds
        )


class TestTheForkPath:
    def test_a_fork_file_in_fahrenheit_is_fahrenheit(self):
        text = json.dumps({
            "manufacturer": "Fixture",
            "supportedModels": ["FX-F2"],
            "supportedController": "Broadlink",
            "commandsEncoding": "Base64",
            "minTemperature": 61,
            "maxTemperature": 86,
            "precision": 1,
            "operationModes": ["cool", "heat"],
            "presetModes": ["none", "eco"],
            "fanModes": ["auto", "low"],
            "commands": {
                "off": _code(1),
                "cool": {
                    preset: {
                        fan: {str(t): _code(2000 + t + 100 * i)
                              for t in range(61, 87)}
                        for i, fan in enumerate(("auto", "low"))
                    }
                    for preset in ("none", "eco")
                },
                "heat": {"none": {"auto": {str(t): _code(3000 + t)
                                           for t in range(61, 87)}}},
            },
        })
        result = convert(text, "x.json")
        assert result.error is None, result.error
        assert result.format == "smartir_fork_climate"
        matrix = result.wigs[0].climate
        assert matrix.unit == "F"
        assert FAHRENHEIT_FOLD in result.folds


class TestReImport:
    def test_the_corrected_wig_is_not_a_duplicate_of_the_celsius_one(self):
        """The Closet's drop check files a wig as "already here" by
        ``wig_content_hash``, which hashes the matrix WITH its unit. So
        the corrected file is not hidden behind the Celsius wig an
        earlier import left: it lands as a new wig beside it."""
        corrected = convert(_fahrenheit_file(), "x.json").wigs[0]
        old = dataclasses.replace(
            corrected,
            climate=dataclasses.replace(corrected.climate, unit="C"),
        )
        assert wig_content_hash(corrected) != wig_content_hash(old)
