"""Tests for how the DM daemon moves the mirror: guard, ramp, history and routine runner."""
import json
import logging
import threading
from pathlib import Path

import bmc_dm
import numpy as np
import pytest
from bmc_dm import ActuatorMap, FloatArray
from dm_motion import (
    Checked,
    MotionLimits,
    Routine,
    RoutineRunner,
    check,
    max_neighbor_step,
    ramp,
    record,
)
from keyword_client import wait_for

KILO = ActuatorMap.circular(28)
LIMITS = MotionLimits(max_neighbor_step=0.15, ramp_step=0.05, dwell_s=0.0)
SOFT_LIMITS = (0.0, 0.98)
LOGGER = logging.getLogger("test_dm_motion")


def _poke(value: float) -> FloatArray:
    """One actuator in the middle of the grid at value, the rest at zero."""
    surface = np.zeros(KILO.shape)
    surface[14, 14] = value
    return KILO.to_vector(surface)


def test_neighbor_step_of_a_poke_and_a_piston() -> None:
    """A lone actuator steps from its neighbors; a piston has no step at all."""
    assert max_neighbor_step(KILO, _poke(0.2)) == pytest.approx(0.2)
    assert max_neighbor_step(KILO, np.full(648, 0.5)) == 0.0


def test_check_clips_then_guards() -> None:
    """Out-of-range values are clipped and counted; the guard looks at the clipped command."""
    checked = check(KILO, np.full(648, 1.2), SOFT_LIMITS, LIMITS)
    assert checked.clipped == 648 and np.all(checked.vector == 0.98)
    # 0.5 above its neighbors, but clipping to 0.98 leaves 0.1 above a 0.88 piston
    shaped = np.full(648, 0.88) + _poke(0.5)
    assert check(KILO, shaped, SOFT_LIMITS, LIMITS).neighbor_step == pytest.approx(0.1)


@pytest.mark.parametrize(("vector", "message"), [
    (_poke(0.2), "exceeds maxneighborstep 0.15"),
    (np.where(np.arange(648) == 3, np.nan, 0.0), "NaN"),
])
def test_check_refuses(vector: FloatArray, message: str) -> None:
    """Too sharp a step or a value that is not finite is refused."""
    with pytest.raises(ValueError, match=message):
        check(KILO, vector, SOFT_LIMITS, LIMITS)


def test_ramp_steps_are_small_and_end_on_the_target() -> None:
    """No actuator moves by more than the step, and the last command is the target."""
    start, target = np.zeros(648), np.linspace(0.0, 0.56, 648)
    steps = ramp(start, target, 0.05)
    assert len(steps) == 12
    changes = np.abs(np.diff([start, *steps], axis=0))
    assert changes.max() <= 0.05 + 1e-12
    assert steps[-1] is target
    assert ramp(target, target, 0.05) == [target]


def test_ramp_steps_pass_the_guard_when_both_ends_do() -> None:
    """Every step lies between two shapes that pass, so it passes too."""
    start, target = np.full(648, 0.3) + _poke(0.14), np.full(648, 0.6) - _poke(0.14)
    for step in ramp(start, target, 0.05):
        assert max_neighbor_step(KILO, step) <= 0.14 + 1e-12


@pytest.mark.parametrize(("values", "message"), [
    ((0.0, 0.05, 0.01), "max_neighbor_step"),
    ((0.15, 1.5, 0.01), "max_step"),
    ((0.15, 0.05, -1.0), "dwell_s"),
])
def test_bad_limits(values: tuple[float, float, float], message: str) -> None:
    """Guard and ramp settings outside their ranges are refused."""
    with pytest.raises(ValueError, match=message):
        MotionLimits(*values)


def test_history_appends_a_line_per_command(tmp_path: Path) -> None:
    """Each command is one JSON line with every value, in a daily file."""
    checked = Checked(np.full(648, 0.25), clipped=3, neighbor_step=0.0)
    record(tmp_path / "history", "flat inst", "", checked)
    entry = record(tmp_path / "history", "zero", "before alignment", checked)
    (path,) = (tmp_path / "history").glob("commands_*.jsonl")
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [line["description"] for line in lines] == ["flat inst", "zero"]
    assert lines[1] == {"time": entry.time, "description": "zero", "note": "before alignment",
                        "clipped": 3, "values": [0.25] * 648}


def test_a_change_of_exactly_one_step_is_one_step() -> None:
    """Rounding never splits a change of max_step into two steps."""
    start = np.full(648, 0.5609646532141161 - 0.05)
    assert len(ramp(start, start + 0.05, 0.05)) == 1


def _routine(steps: int, hold_s: float = 0.0) -> Routine:
    return Routine("test", tuple(np.full(648, 0.01 * k) for k in range(steps)), hold_s,
                   np.zeros(648), "routine test")


class Recorder:
    """Collect the steps a runner sends and how it finished."""

    def __init__(self, fail_at: int | None = None) -> None:
        self.sent: list[FloatArray] = []
        self.endings: list[tuple[str, bool]] = []
        self.fail_at = fail_at
        self.first_step = threading.Event()

    def step(self, vector: FloatArray) -> None:
        """Record a step, failing on the chosen one."""
        if len(self.sent) == self.fail_at:
            raise bmc_dm.DMError("send failed")
        self.sent.append(vector)
        self.first_step.set()

    def finish(self, _routine: Routine, ending: str, return_to_bias: bool) -> None:
        """Record how the routine ended."""
        self.endings.append((ending, return_to_bias))


def test_runner_sends_every_step_then_finishes() -> None:
    """A routine left alone sends every step, ends done and goes back to the bias."""
    runner, recorder = RoutineRunner(LOGGER), Recorder()
    runner.start(_routine(4), recorder.step, recorder.finish)
    wait_for(lambda: not runner.running, "the routine to end")
    assert len(recorder.sent) == 4
    assert recorder.endings == [("done test", True)] and runner.status == "done test"


def test_runner_stops_between_steps() -> None:
    """stop waits for the routine, passes why and where the mirror should go, and returns
    the routine it stopped."""
    runner, recorder = RoutineRunner(LOGGER), Recorder()
    routine = _routine(100, hold_s=10.0)
    runner.start(routine, recorder.step, recorder.finish)
    assert recorder.first_step.wait(5.0)
    with pytest.raises(RuntimeError, match="a routine is running"):
        runner.start(_routine(1), recorder.step, recorder.finish)
    assert runner.stop("routinestop", return_to_bias=True) is routine
    assert not runner.running and len(recorder.sent) == 1
    assert recorder.endings == [("stopped test by routinestop", True)]
    assert runner.status == "stopped test by routinestop"
    assert runner.stop("again", return_to_bias=False) is None
    assert len(recorder.endings) == 1


def test_runner_reports_a_failed_step() -> None:
    """A step the SDK refuses ends the routine as failed, without going back to the bias."""
    runner, recorder = RoutineRunner(LOGGER), Recorder(fail_at=2)
    runner.start(_routine(5), recorder.step, recorder.finish)
    wait_for(lambda: not runner.running, "the routine to end")
    assert len(recorder.sent) == 2
    assert recorder.endings == [("failed test: send failed", False)]
    assert runner.status == "failed test: send failed"
