"""Surfaces for the BMC DM daemon's poke, zernike and pattern keywords.

Each builds amplitude times a unit surface from the driver's pattern functions, to be
added to a bias and sent through the daemon's guard and ramp. Nothing here talks to the
mirror.
"""
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any, Final

import bmc_dm
import numpy as np
from bmc_dm import ActuatorMap, FloatArray

TERM_SEPARATOR: Final = ";"
VALUE_SEPARATOR: Final = ","
PATTERNS: Final[Mapping[str, Callable[..., FloatArray]]] = MappingProxyType({
    "grid": bmc_dm.grid,
    "rows": bmc_dm.rows,
    "columns": bmc_dm.columns,
    "crosshair": bmc_dm.crosshair,
    "letter_f": bmc_dm.letter_f,
    "edge": bmc_dm.edge,
})


def parse_terms(text: str, what: str) -> list[tuple[int, float]]:
    """Parse 'index,amplitude;index,amplitude' into pairs.

    Raises:
        ValueError: if a term is not an integer and a number separated by a comma
    """
    terms = []
    for term in filter(None, (part.strip() for part in text.split(TERM_SEPARATOR))):
        problem = (f"expected '{what},amplitude' terms separated by '{TERM_SEPARATOR}', "
                   f"got {term!r}")
        parts = term.split(VALUE_SEPARATOR)
        if len(parts) != 2:
            raise ValueError(problem)
        try:
            terms.append((int(parts[0]), float(parts[1])))
        except ValueError as error:
            raise ValueError(problem) from error
    if not terms:
        raise ValueError(f"expected at least one '{what},amplitude' term")
    return terms


def poke_surface(actuator_map: ActuatorMap, terms: list[tuple[int, float]]) -> FloatArray:
    """Return the sum of amplitude times each actuator's unit poke.

    Raises:
        ValueError: if an actuator index is out of range
    """
    vector = np.zeros(actuator_map.num_actuators)
    for index, amplitude in terms:
        if not 0 <= index < actuator_map.num_actuators:
            raise ValueError(f"actuator {index} is not 0 to {actuator_map.num_actuators - 1}")
        vector[index] += amplitude
    return actuator_map.to_surface(vector)


def zernike_surface(actuator_map: ActuatorMap, terms: list[tuple[int, float]]) -> FloatArray:
    """Return the sum of amplitude times each Zernike, every term but piston scaled to a
    peak-to-valley of 1.

    Raises:
        ValueError: if a Noll index is below 1
        RuntimeError: if poppy, which builds the Zernikes, is not installed
    """
    basis = zernikes(actuator_map, [noll for noll, _ in terms])
    surface = np.zeros(actuator_map.shape)
    for term, (_, amplitude) in zip(basis, terms, strict=True):
        surface += amplitude * term
    return surface


def zernikes(actuator_map: ActuatorMap, nolls: list[int]) -> FloatArray:
    """Return one Zernike surface per Noll index, every term but piston scaled to a
    peak-to-valley of 1.

    Raises:
        ValueError: if there is no Noll index or one is below 1
        RuntimeError: if poppy, which builds the Zernikes, is not installed
    """
    if not nolls or min(nolls) < 1:
        raise ValueError(f"Noll indices start at 1, got {nolls}")
    try:
        basis = bmc_dm.zernike_basis(actuator_map, max(nolls))
    except ImportError as error:
        raise RuntimeError("Zernikes need poppy; install sight with --extra zernike") from error
    return np.asarray(basis[np.asarray(nolls) - 1], dtype=np.float64)


def pattern_surface(actuator_map: ActuatorMap, name: str, amplitude: float,
                    parameters: Mapping[str, Any]) -> FloatArray:
    """Return amplitude times one of the driver's patterns, called with parameters.

    Raises:
        ValueError: for an unknown pattern or parameters it does not take or accept
    """
    if name not in PATTERNS:
        raise ValueError(f"no pattern {name!r}; one of {', '.join(PATTERNS)}")
    try:
        unit = PATTERNS[name](actuator_map, **parameters)
    except (TypeError, IndexError) as error:
        raise ValueError(f"pattern {name} parameters {dict(parameters)}: {error}") from error
    return amplitude * np.asarray(unit, dtype=np.float64)
