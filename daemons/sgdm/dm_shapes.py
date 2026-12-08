"""What the BMC DM daemon sends: named shapes, pokes, Zernikes, patterns and routine steps.

Everything here builds surfaces on the actuator map's grid; nothing talks to the mirror.
The daemon adds them to a bias where asked and sends them through dm_motion's guard and
ramp.

Versioned shapes ship in the driver's config folder (configs/sight/shapes/) and change only
through git. The daemon saves shapes into a folder of its own on the host, each a .npy
surface with a .json sidecar saying where it came from; keepers are promoted to the
versioned folder at a versioning pass. A promoted shape may still have its saved copy, so a
name in both folders is used only while the two hold the same surface.

Routines are built in full, every step a command, so the daemon can check all of them
before the first is sent.
"""
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

import bmc_dm
import numpy as np
from bmc_dm import SHAPE_SUFFIXES, ActuatorMap, FloatArray, read_shape
from dm_motion import Routine

NAME_PATTERN: Final = re.compile(r"[A-Za-z0-9_-]+")
SAVED_SUFFIX: Final = ".npy"
SIDECAR_SUFFIX: Final = ".json"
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
# Edge actuators alternate between two interleaved sets of every third one
FLASH_EDGE_STEP: Final = 3
# The driver flashes at -0.2. With the interim neighbor guard (0.15), the listed flats
# already step up to 0.138 at the edge and allow at most -0.08 on top
FLASH_EDGE_AMPLITUDE: Final = -0.05
FLASH_EDGE_PAUSE_S: Final = 0.3
FLASH_EDGE_ITERATIONS: Final = 20
TURBULENCE_AMPLITUDE: Final = 0.002
TURBULENCE_RATE_HZ: Final = 5.0
TURBULENCE_DURATION_S: Final = 10.0
# Ten minutes of turbulence at 5 Hz; every step is held in memory and checked up front
MAX_STEPS: Final = 3000


def shape_files(folder: Path | None) -> dict[str, Path]:
    """Return the .npy and .txt files in folder by name; a missing folder has none.

    Raises:
        ValueError: if two files share a name
    """
    if folder is None or not folder.is_dir():
        return {}
    files: dict[str, Path] = {}
    for path in sorted(folder.iterdir()):
        if path.suffix not in SHAPE_SUFFIXES or not path.is_file():
            continue
        if path.stem in files:
            raise ValueError(f"shapes {files[path.stem]} and {path} share a name")
        files[path.stem] = path
    return files


@dataclass(frozen=True)
class ShapeStore:
    """The versioned and saved shape folders, read on every use so new files show at once."""

    actuator_map: ActuatorMap
    versioned: Path | None
    saved: Path

    def names(self) -> list[str]:
        """Return every shape name in either folder."""
        return sorted(shape_files(self.versioned).keys() | shape_files(self.saved).keys())

    def read(self, name: str) -> FloatArray:
        """Return a shape's surface.

        Raises:
            ValueError: if there is no such shape, its file is invalid, or the two folders
                hold different shapes under the name
        """
        paths = [path for path in (shape_files(self.versioned).get(name),
                                   shape_files(self.saved).get(name)) if path is not None]
        if not paths:
            raise ValueError(f"no shape {name!r}; shapes are {self.names()}")
        surfaces = [read_shape(path, self.actuator_map) for path in paths]
        if len(surfaces) == 2 and not np.array_equal(surfaces[0], surfaces[1]):
            raise ValueError(f"shape {name!r} differs between {paths[0]} and {paths[1]}; "
                             "remove or rename the saved copy")
        return surfaces[0]

    def check_new_name(self, name: str) -> str | None:
        """Return why a shape cannot be saved under name, or None."""
        if not NAME_PATTERN.fullmatch(name):
            return f"shape name {name!r} must be letters, digits, '_' or '-'"
        if name in self.names():
            return f"shape {name!r} exists already"
        return None

    def save(self, name: str, surface: FloatArray, sidecar: Mapping[str, Any]) -> Path:
        """Save a surface and its sidecar under a new name; return the surface's path.

        Raises:
            ValueError: if the name is invalid or taken
            OSError: if the files cannot be written
        """
        if problem := self.check_new_name(name):
            raise ValueError(problem)
        self.saved.mkdir(parents=True, exist_ok=True)
        path = self.saved / f"{name}{SAVED_SUFFIX}"
        # Exclusive creation, so a shape saved meanwhile is never overwritten
        with path.open("xb") as file:
            np.save(file, surface)
        path.with_suffix(SIDECAR_SUFFIX).write_text(json.dumps(dict(sidecar), indent=2) + "\n",
                                                   encoding="utf-8")
        return path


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


def poke_surface(actuator_map: ActuatorMap, text: str) -> FloatArray:
    """Return the sum of amplitude times each actuator's unit poke, from 'actuator,amplitude'
    terms.

    Raises:
        ValueError: if a term is malformed or an actuator index is out of range
    """
    vector = np.zeros(actuator_map.num_actuators)
    for index, amplitude in parse_terms(text, "actuator"):
        if not 0 <= index < actuator_map.num_actuators:
            raise ValueError(f"actuator {index} is not 0 to {actuator_map.num_actuators - 1}")
        vector[index] += amplitude
    return actuator_map.to_surface(vector)


def zernike_surface(actuator_map: ActuatorMap, text: str) -> FloatArray:
    """Return the sum of amplitude times each Zernike, from 'noll,amplitude' terms, every term
    but piston scaled to a peak-to-valley of 1.

    Raises:
        ValueError: if a term is malformed or a Noll index is below 1
        RuntimeError: if poppy, which builds the Zernikes, is not installed
    """
    terms = parse_terms(text, "noll")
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
        raise RuntimeError("Zernikes need poppy: uv sync --all-packages --extra zernike") from error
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


def flash_edge(actuator_map: ActuatorMap, bias: FloatArray, *,
               amplitude: float = FLASH_EDGE_AMPLITUDE, pause_s: float = FLASH_EDGE_PAUSE_S,
               iterations: int = FLASH_EDGE_ITERATIONS) -> tuple[list[FloatArray], float]:
    """Return steps alternating two interleaved sets of edge actuators on bias, and the pause.

    Raises:
        ValueError: if pause_s is negative or iterations is below 1
    """
    if pause_s < 0 or iterations < 1:
        raise ValueError("flash_edge needs pause_s >= 0 and iterations >= 1")
    flashes = [bias + amplitude * bmc_dm.edge(actuator_map, start, FLASH_EDGE_STEP)
               for start in (0, 1)]
    return flashes * iterations, pause_s


# Keyword-only arguments, one per parameter a client sends in the routine keyword
def turbulence(  # pylint: disable=too-many-arguments
        actuator_map: ActuatorMap, bias: FloatArray, *, nolls: list[int],
        amplitudes: float | list[float] = TURBULENCE_AMPLITUDE,
        rate_hz: float = TURBULENCE_RATE_HZ, duration_s: float = TURBULENCE_DURATION_S,
        seed: int | None = None) -> tuple[list[FloatArray], float]:
    """Return random Zernike sums on bias, rate_hz of them a second, and their hold time.

    Each step draws every Noll index's amplitude from a zero-mean Gaussian whose standard
    deviation is amplitudes (one value, or one per Noll index); a seed repeats a run.

    Raises:
        ValueError: for no or below-1 Noll indices, negative or mismatched amplitudes,
            rate_hz <= 0, or fewer than one step
        RuntimeError: if poppy is not installed
    """
    scales = np.asarray(amplitudes, dtype=np.float64)
    count = int(rate_hz * duration_s) if rate_hz > 0 else 0
    if count < 1 or scales.shape not in ((), (len(nolls),)) or np.any(scales < 0):
        raise ValueError("turbulence needs rate_hz > 0, rate_hz * duration_s >= 1 and one "
                         "amplitude >= 0, or one per Noll index")
    basis = zernikes(actuator_map, list(nolls))
    coefficients = np.random.default_rng(seed).normal(0.0, scales, (count, len(nolls)))
    wavefronts = np.tensordot(coefficients, basis, axes=1)
    return [bias + wavefront for wavefront in wavefronts], 1.0 / rate_hz


ROUTINES: Final[Mapping[str, Callable[..., tuple[list[FloatArray], float]]]] = {
    "flash_edge": flash_edge,
    "turbulence": turbulence,
}


def build_routine(actuator_map: ActuatorMap, bias_surface: FloatArray, bias_name: str,
                  name: str, parameters: Mapping[str, Any]) -> Routine:
    """Build a routine by name with its parameters, on a bias surface.

    Raises:
        ValueError: for an unknown routine, parameters it does not take or accept, or more
            than MAX_STEPS steps
        RuntimeError: if a Zernike routine needs poppy and it is not installed
    """
    if name not in ROUTINES:
        raise ValueError(f"no routine {name!r}; one of {', '.join(ROUTINES)}")
    try:
        surfaces, hold_s = ROUTINES[name](actuator_map, bias_surface, **parameters)
    except TypeError as error:
        raise ValueError(f"routine {name} parameters {dict(parameters)}: {error}") from error
    if len(surfaces) > MAX_STEPS:
        raise ValueError(f"routine {name} has {len(surfaces)} steps, more than {MAX_STEPS}")
    arguments = f" {dict(parameters)}" if parameters else ""
    return Routine(name, tuple(actuator_map.to_vector(surface) for surface in surfaces),
                   hold_s, actuator_map.to_vector(bias_surface),
                   f"routine {name}{arguments} on {bias_name}")
