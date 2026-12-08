"""Motion safety and the command record for the BMC DM daemon.

Every command the daemon sends passes through here: clipped to the soft limits, refused
when neighboring actuators would differ by more than the guard allows, and sent as a ramp
of small steps from the shape the mirror holds. The steps lie on the line between two
shapes that pass the guard, so every step passes it too. Each command is then recorded as
one JSON line in a daily history file. Routines run here too: the runner sends their
steps one at a time on its own thread, holding each for the routine's pause, and stops
between steps when asked.
"""
import json
import logging
import math
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final

import numpy as np
from bmc_dm import ActuatorMap, DMError, FloatArray

HISTORY_PREFIX: Final = "commands_"
HISTORY_SUFFIX: Final = ".jsonl"
# Rounding slack, so a change of exactly max_step is one step, not two
STEP_TOLERANCE: Final = 1e-9


@dataclass(frozen=True)
class MotionLimits:
    """How far commands may bend the mirror and how fast they may change it."""

    max_neighbor_step: float
    ramp_step: float
    dwell_s: float

    def __post_init__(self) -> None:
        if not 0 < self.max_neighbor_step <= 1:
            raise ValueError(f"guard max_neighbor_step must be in (0, 1], "
                             f"got {self.max_neighbor_step}")
        if not 0 < self.ramp_step <= 1:
            raise ValueError(f"ramp max_step must be in (0, 1], got {self.ramp_step}")
        if self.dwell_s < 0:
            raise ValueError(f"ramp dwell_s must not be negative, got {self.dwell_s}")


@dataclass(frozen=True)
class Checked:
    """A command clipped to the soft limits and checked against the guard."""

    vector: FloatArray
    clipped: int
    neighbor_step: float


def max_neighbor_step(actuator_map: ActuatorMap, vector: FloatArray) -> float:
    """Return the largest difference between actuators that are grid neighbors."""
    surface, mask = actuator_map.to_surface(vector), actuator_map.mask
    rows_step = np.abs(np.diff(surface, axis=0))[mask[1:] & mask[:-1]]
    columns_step = np.abs(np.diff(surface, axis=1))[mask[:, 1:] & mask[:, :-1]]
    return float(np.max(np.concatenate((rows_step, columns_step)), initial=0.0))


def check(actuator_map: ActuatorMap, vector: FloatArray, soft_limits: tuple[float, float],
          limits: MotionLimits) -> Checked:
    """Clip vector to the soft limits, then refuse it if it bends the mirror too sharply.

    Raises:
        ValueError: if a value is not finite or the largest neighbor step exceeds the guard
    """
    if not np.isfinite(vector).all():
        raise ValueError("command contains NaN or infinite values; nothing sent")
    clipped = np.clip(vector, *soft_limits)
    step = max_neighbor_step(actuator_map, clipped)
    if step > limits.max_neighbor_step:
        raise ValueError(f"largest neighbor step {step:.3f} exceeds maxneighborstep "
                         f"{limits.max_neighbor_step}; nothing sent")
    return Checked(clipped, int(np.count_nonzero(clipped != vector)), step)


def ramp(start: FloatArray, target: FloatArray, max_step: float) -> list[FloatArray]:
    """Return evenly spaced commands from start to target, each moving no actuator by more
    than max_step; the last is target itself, also when nothing changes."""
    change = target - start
    count = max(1, math.ceil(float(np.max(np.abs(change))) / max_step - STEP_TOLERANCE))
    return [start + change * (step / count) for step in range(1, count)] + [target]


@dataclass(frozen=True)
class CommandRecord:
    """One history line: what was sent, when and why."""

    time: str
    description: str
    note: str
    clipped: int
    values: list[float]


def record(folder: Path, description: str, note: str, checked: Checked) -> CommandRecord:
    """Append a command to the day's history file in folder and return its record.

    Raises:
        OSError: if the file cannot be written
    """
    now = datetime.now(UTC)
    entry = CommandRecord(now.isoformat(timespec="milliseconds"), description, note,
                          checked.clipped, [float(value) for value in checked.vector])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{HISTORY_PREFIX}{now:%Y%m%d}{HISTORY_SUFFIX}"
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(asdict(entry)) + "\n")
    return entry


@dataclass(frozen=True)
class Routine:
    """Every command of a routine, each held for hold_s, and the bias it returns to."""

    name: str
    steps: tuple[FloatArray, ...]
    hold_s: float
    bias: FloatArray
    description: str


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
