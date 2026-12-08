"""Tests for the surfaces behind the DM daemon's poke, zernike and pattern keywords."""
from typing import Any

import bmc_dm
import dm_commands
import numpy as np
import pytest
from bmc_dm import ActuatorMap
from dm_commands import parse_terms, pattern_surface, poke_surface, zernike_surface

KILO = ActuatorMap.circular(28)


def test_parse_terms() -> None:
    """Terms are 'index,amplitude' separated by ';', with spaces and a trailing ';' allowed."""
    assert parse_terms("12,0.1; 30,-0.05;", "actuator") == [(12, 0.1), (30, -0.05)]


@pytest.mark.parametrize("text", ["", ";", "12", "12,0.1,3", "a,0.1", "1.5,0.1", "12,x"])
def test_parse_terms_refuses(text: str) -> None:
    """Missing, short, long or non-numeric terms are refused, naming what was expected."""
    with pytest.raises(ValueError, match="actuator,amplitude"):
        parse_terms(text, "actuator")


def test_poke_surface_adds_each_term() -> None:
    """Each actuator gets its amplitude, repeated ones summed."""
    vector = KILO.to_vector(poke_surface(KILO, [(5, 0.1), (5, 0.05), (600, -0.2)]))
    assert vector[5] == pytest.approx(0.15) and vector[600] == pytest.approx(-0.2)
    assert np.count_nonzero(vector) == 2
    with pytest.raises(ValueError, match="actuator 648 is not 0 to 647"):
        poke_surface(KILO, [(648, 0.1)])


def test_zernike_surface_sums_the_basis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each Noll index picks its basis term, scaled by its amplitude."""
    basis = np.arange(5 * 28 * 28, dtype=np.float64).reshape(5, 28, 28)
    monkeypatch.setattr(bmc_dm, "zernike_basis", lambda _map, max_noll: basis[:max_noll])
    surface = zernike_surface(KILO, [(2, 0.5), (5, -1.0)])
    np.testing.assert_allclose(surface, 0.5 * basis[1] - basis[4])
    with pytest.raises(ValueError, match="Noll indices start at 1"):
        zernike_surface(KILO, [(0, 0.1)])


def test_zernike_without_poppy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without poppy the error names the extra to install."""
    def missing(_map: ActuatorMap, _max_noll: int) -> None:
        raise ModuleNotFoundError("No module named 'poppy'")
    monkeypatch.setattr(bmc_dm, "zernike_basis", missing)
    with pytest.raises(RuntimeError, match="--extra zernike"):
        zernike_surface(KILO, [(4, 0.1)])


def test_pattern_surface_scales_the_driver_pattern() -> None:
    """A named pattern is the driver's function times amplitude, called with parameters."""
    surface = pattern_surface(KILO, "grid", 0.2, {"row": 1, "column": 2, "spacing": 4})
    np.testing.assert_allclose(surface, 0.2 * bmc_dm.grid(KILO, 1, 2, 4))
    assert set(dm_commands.PATTERNS) == {"grid", "rows", "columns", "crosshair", "letter_f",
                                         "edge"}


@pytest.mark.parametrize(("name", "parameters", "message"), [
    ("sine", {}, "no pattern 'sine'"),
    ("grid", {}, "pattern grid parameters"),
    ("crosshair", {"thickness": 2}, "pattern crosshair parameters"),
    ("rows", {"indices": [40]}, "pattern rows parameters"),
    ("grid", {"row": 0, "column": 0, "spacing": 0}, "spacing >= 1"),
])
def test_pattern_surface_refuses(name: str, parameters: dict[str, Any], message: str) -> None:
    """Unknown patterns and missing, unknown or out-of-range parameters are refused."""
    with pytest.raises(ValueError, match=message):
        pattern_surface(KILO, name, 0.1, parameters)
