"""Tests for building the DM daemon's routines and running them in the background."""
import logging
import threading
from typing import Any

import bmc_dm
import numpy as np
import pytest
from bmc_dm import ActuatorMap, FloatArray
from dm_routines import Ending, Outcome, Routine, RoutineRunner, build
from keyword_client import wait_for

KILO = ActuatorMap.circular(28)
BIAS = np.where(KILO.mask, 0.4, 0.0)
LOGGER = logging.getLogger("test_dm_routines")


def _routine(steps: int, hold_s: float = 0.0) -> Routine:
    return Routine("test", tuple(np.full(648, 0.01 * k) for k in range(steps)), hold_s,
                   np.zeros(648), "routine test")


def test_flash_edge_alternates_two_edge_sets_on_the_bias() -> None:
    """Steps alternate the two interleaved edge sets at the default -0.05, held for pause_s."""
    routine = build(KILO, BIAS, "inst", "flash_edge", {"iterations": 3, "pause_s": 0.5})
    assert len(routine.steps) == 6 and routine.hold_s == 0.5
    first, second = (KILO.to_vector(BIAS + -0.05 * bmc_dm.edge(KILO, start, 3))
                     for start in (0, 1))
    for index, step in enumerate(routine.steps):
        np.testing.assert_allclose(step, first if index % 2 == 0 else second)
    np.testing.assert_allclose(routine.bias, KILO.to_vector(BIAS))
    assert routine.description == "routine flash_edge {'iterations': 3, 'pause_s': 0.5} on inst"


def test_turbulence_repeats_with_a_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Random Zernike sums on the bias, rate_hz per second; one seed gives one run."""
    pistons = np.stack([np.where(KILO.mask, 1.0 + k, 0.0) for k in range(4)])
    monkeypatch.setattr(bmc_dm, "zernike_basis", lambda _map, max_noll: pistons[:max_noll])
    parameters: dict[str, Any] = {"nolls": [2, 4], "amplitudes": 0.01, "rate_hz": 10.0,
                                  "duration_s": 2.0, "seed": 7}
    first = build(KILO, BIAS, "inst", "turbulence", parameters)
    again = build(KILO, BIAS, "inst", "turbulence", parameters)
    assert len(first.steps) == 20 and first.hold_s == pytest.approx(0.1)
    for one, other in zip(first.steps, again.steps, strict=True):
        np.testing.assert_array_equal(one, other)
    assert np.std([step[0] for step in first.steps]) > 0


@pytest.mark.parametrize(("name", "parameters", "message"), [
    ("wiggle", {}, "no routine 'wiggle'"),
    ("flash_edge", {"speed": 2}, "routine flash_edge parameters"),
    ("flash_edge", {"iterations": 0}, "iterations >= 1"),
    ("turbulence", {}, "routine turbulence parameters"),
    ("turbulence", {"nolls": [4], "rate_hz": 0.0}, "rate_hz > 0"),
    ("turbulence", {"nolls": [4], "amplitudes": [0.1, 0.2]}, "one per Noll index"),
    ("flash_edge", {"iterations": 2000}, "more than 3000"),
])
def test_bad_routines(name: str, parameters: dict[str, Any], message: str) -> None:
    """Unknown routines, parameters and out-of-range values are refused before running."""
    with pytest.raises(ValueError, match=message):
        build(KILO, BIAS, "inst", name, parameters)


class Recorder:
    """Collect the steps a runner sends and how it finished."""

    def __init__(self, fail_at: int | None = None) -> None:
        self.sent: list[FloatArray] = []
        self.outcomes: list[Outcome] = []
        self.fail_at = fail_at
        self.first_step = threading.Event()

    def step(self, vector: FloatArray) -> None:
        """Record a step, failing on the chosen one."""
        if len(self.sent) == self.fail_at:
            raise bmc_dm.DMError("send failed")
        self.sent.append(vector)
        self.first_step.set()

    def finish(self, _routine: Routine, outcome: Outcome) -> None:
        """Record how the routine ended."""
        self.outcomes.append(outcome)


def test_runner_sends_every_step_then_finishes() -> None:
    """A routine left alone sends every step, ends done and goes back to the bias."""
    runner, recorder = RoutineRunner(LOGGER), Recorder()
    runner.start(_routine(4), recorder.step, recorder.finish)
    wait_for(lambda: not runner.running, "the routine to end")
    assert len(recorder.sent) == 4
    assert recorder.outcomes == [Outcome(Ending.DONE)]
    assert runner.status == "done test"


def test_runner_stops_between_steps() -> None:
    """stop waits for the routine and passes why and where the mirror should go."""
    runner, recorder = RoutineRunner(LOGGER), Recorder()
    runner.start(_routine(100, hold_s=10.0), recorder.step, recorder.finish)
    assert recorder.first_step.wait(5.0)
    with pytest.raises(RuntimeError, match="a routine is running"):
        runner.start(_routine(1), recorder.step, recorder.finish)
    runner.stop("routinestop", return_to_bias=True)
    assert not runner.running and len(recorder.sent) == 1
    assert recorder.outcomes == [Outcome(Ending.STOPPED, "by routinestop", True)]
    assert runner.status == "stopped test by routinestop"
    runner.stop("again", return_to_bias=False)
    assert len(recorder.outcomes) == 1


def test_runner_reports_a_failed_step() -> None:
    """A step the SDK refuses ends the routine as failed, without going back to the bias."""
    runner, recorder = RoutineRunner(LOGGER), Recorder(fail_at=2)
    runner.start(_routine(5), recorder.step, recorder.finish)
    wait_for(lambda: not runner.running, "the routine to end")
    assert len(recorder.sent) == 2
    assert recorder.outcomes == [Outcome(Ending.FAILED, "send failed", return_to_bias=False)]
    assert runner.status == "failed test: send failed"
