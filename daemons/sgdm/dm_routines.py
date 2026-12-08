"""Background routines for the BMC DM daemon: edge flashing and simulated turbulence.

A routine is built in full before it starts, so the daemon can check every step against the
soft limits and the neighbor-step guard and refuse it before anything moves. The runner
then sends one step at a time on its own thread, holding each for the routine's pause, and
stops between steps when asked.
"""
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

import bmc_dm
import numpy as np
from bmc_dm import ActuatorMap, DMError, FloatArray
from dm_commands import zernikes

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


@dataclass(frozen=True)
class Routine:
    """Every command of a routine, each held for hold_s, and the bias it returns to."""

    name: str
    steps: tuple[FloatArray, ...]
    hold_s: float
    bias: FloatArray
    description: str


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


def build(actuator_map: ActuatorMap, bias_surface: FloatArray, bias_name: str, name: str,
          parameters: Mapping[str, Any]) -> Routine:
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


class Ending(StrEnum):
    """How a routine ended."""

    DONE = "done"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass(frozen=True)
class Outcome:
    """How a routine ended, why, and whether the mirror should go back to its bias."""

    ending: Ending
    detail: str = ""
    return_to_bias: bool = True

    def describe(self, name: str) -> str:
        """Return e.g. 'done turbulence', 'stopped turbulence by zero' or 'failed ...: why'."""
        match self.ending:
            case Ending.STOPPED:
                return f"stopped {name} {self.detail}"
            case Ending.FAILED:
                return f"failed {name}: {self.detail}"
        return f"done {name}"


type Step = Callable[[FloatArray], None]
type Finish = Callable[[Routine, Outcome], None]


class RoutineRunner:
    """Run one routine at a time on a background thread.

    stop() waits for the thread, so call it without holding anything a step needs.
    """

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger
        self._thread: threading.Thread | None = None
        # Held while starting or stopping, so a second stop waits for the first to finish
        self._control = threading.Lock()
        self._stopping = threading.Event()
        self._stop_request = Outcome(Ending.STOPPED)
        self._status = "idle"

    @property
    def status(self) -> str:
        """'idle', 'running <name>: step i of n', or how the last routine ended."""
        return self._status

    @property
    def running(self) -> bool:
        """True while a routine's thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    def start(self, routine: Routine, step: Step, finish: Finish) -> None:
        """Start sending the routine's steps; finish runs on the thread once it ends.

        Raises:
            RuntimeError: if a routine is running
        """
        with self._control:
            if self.running:
                raise RuntimeError(f"a routine is running ({self._status}); stop it first")
            self._stopping.clear()
            self._status = f"running {routine.name}: step 0 of {len(routine.steps)}"
            self._thread = threading.Thread(target=self._run, args=(routine, step, finish),
                                            name=f"bmc-{routine.name}", daemon=True)
            self._thread.start()

    def stop(self, why: str, *, return_to_bias: bool) -> None:
        """Stop the routine between steps and wait until it has finished, if one runs."""
        with self._control:
            thread = self._thread
            if thread is None or not thread.is_alive():
                return
            self._stop_request = Outcome(Ending.STOPPED, f"by {why}", return_to_bias)
            self._stopping.set()
            thread.join()

    def _run(self, routine: Routine, step: Step, finish: Finish) -> None:
        outcome = Outcome(Ending.DONE)
        total = len(routine.steps)
        try:
            for index, vector in enumerate(routine.steps, 1):
                if self._stopping.is_set():
                    break
                step(vector)
                self._status = f"running {routine.name}: step {index} of {total}"
                if self._stopping.wait(routine.hold_s):
                    break
        except (DMError, ValueError, RuntimeError) as error:
            outcome = Outcome(Ending.FAILED, str(error), return_to_bias=False)
        if outcome.ending is Ending.DONE and self._stopping.is_set():
            outcome = self._stop_request
        try:
            finish(routine, outcome)
        except (DMError, ValueError, RuntimeError) as error:
            self._logger.error("Could not finish %s: %s", routine.description, error)
            outcome = Outcome(Ending.FAILED, f"while finishing: {error}", return_to_bias=False)
        self._status = outcome.describe(routine.name)
        self._logger.info("Routine %s", self._status)
