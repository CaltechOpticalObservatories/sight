"""Check the sgdm/bmc daemon on hardware: predict each command, send it, compare

Predictions use the daemon's own shape and guard code and read the guard, ramp, soft limits
and bias from its keywords, so a pass shows a command went through the daemon, the guard and
the history intact. Whether the mirror moved needs the camera.

usage: daemon_check.py -c DAEMON_YAML <check> ...
  send KEYWORD [VALUE]   predict, send, then compare the readback and history (or a refusal)
  routine NAME [PARAMS]  check every step, run it, match sampled readbacks to the steps;
                         --stop-after S --stop-with routinestop|zero|disconnect stops it
  state                  mirror state, restore point and saved command, by shape name
  zfit                   fit the last zernike 2, 3 and 4 sends to tilt, tilt and focus

Run a round's daemon in tmux -L bmc (a server started after joining bmc-dm) and stop it
with kill -TERM on its PID, never by killing tmux: a hangup skips the closing zero.
"""

import argparse
import json
import math
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np
import yaml
from bmc_dm import DMConfig, read_shape
from libby.client import Client
from libby.errors import KeywordError
from numpy.typing import NDArray

SIGHT_ROOT: Final = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIGHT_ROOT / "daemons" / "sgdm"))
# pylint: disable=wrong-import-position
from dm_motion import MotionLimits, Routine, check, max_neighbor_step
from dm_shapes import (
    ShapeStore,
    build_routine,
    pattern_surface,
    poke_surface,
    zernike_surface,
)

PEER: Final = "sgdm.bmc"
CLIENT_ID: Final = "daemon-check"
# For a zmq daemon; the CLI's own default port (5651) stays free for libby show and modify
CLIENT_BIND: Final = "tcp://127.0.0.1:5652"
TOLERANCE: Final = 1e-9
SAMPLE_PERIOD_S: Final = 0.05
# A finished routine ramps back to its bias after its status changes
SETTLE_S: Final = 0.5
STOPS: Final = {
    "routinestop": ("routinestop", True),
    "zero": ("zero", True),
    "disconnect": ("isconnected", False),
}
FloatArray = NDArray[np.float64]


@dataclass(frozen=True)
class Daemon:
    """The daemon's keywords and its driver config, state and history folders."""

    client: Client
    config: DMConfig
    state: Path
    history_dir: Path

    def get(self, keyword: str) -> Any:
        """Read one of the daemon's keywords."""
        return self.client.get(f"{PEER}.{keyword}")

    def set(self, keyword: str, value: Any) -> Any:
        """Write one of the daemon's keywords; a refusal raises KeywordError."""
        return self.client.set(f"{PEER}.{keyword}", value)

    def readback(self) -> FloatArray | None:
        """Return what the daemon holds, or None while it has nothing to report."""
        try:
            return np.asarray(self.get("command")["values"], dtype=np.float64)
        except KeywordError:
            return None

    def limits(self) -> tuple[MotionLimits, tuple[float, float]]:
        """Return the guard and ramp limits and the soft limits the daemon enforces."""
        guard = MotionLimits(
            max_neighbor_step=self.get("maxneighborstep"),
            ramp_step=self.get("rampstep"),
            dwell_s=0.0,
        )
        return guard, (self.get("minimum"), self.get("maximum"))

    def history(self) -> list[dict[str, Any]]:
        """Return today's history file, one record per line."""
        files = sorted(self.history_dir.glob("commands_*.jsonl"))
        return [json.loads(line) for line in files[-1].read_text().splitlines()] if files else []

    def vector(self, surface: Any) -> FloatArray:
        """Read a surface off the grid in command vector order."""
        return self.config.actuator_map.to_vector(surface)

    def bias_surface(self, name: str) -> FloatArray:
        """Return a bias by name: a flat, or zero."""
        if name == "zero":
            return np.zeros(self.config.actuator_map.shape)
        return np.asarray(self.config.flats[name], dtype=np.float64)

    def shapes(self) -> ShapeStore:
        """Return the versioned and saved shapes, as the daemon reads them."""
        return ShapeStore(self.config.actuator_map, self.config.shapes_path, self.state / "shapes")


@dataclass(frozen=True)
class Prediction:
    """What a command should do: its clipped values, neighbor step, verdict and ramp."""

    values: FloatArray
    step: float
    refused: bool
    ramp_steps: int


def connect(daemon_yaml: Path) -> Daemon:
    """Read the daemon's config and reach it the way it listens."""
    settings = yaml.safe_load(daemon_yaml.read_text())
    if settings.get("transport") == "zmq":
        client = Client.zmq(
            self_id=CLIENT_ID, bind=CLIENT_BIND, address_book={PEER: settings["bind"]}
        )
    else:
        client = Client.from_config(self_id=CLIENT_ID)
    config = DMConfig.load(SIGHT_ROOT / settings["hardware"]["config"])
    return Daemon(client, config, Path(settings["state_dir"]), Path(settings["history_dir"]))


def parse_value(text: str | None) -> Any:
    """Turn a command-line value into what the keyword takes: JSON, a string or a trigger."""
    if text is None:
        return True
    return json.loads(text) if text[:1] in "{[" else text


def target(daemon: Daemon, keyword: str, value: Any, before: FloatArray | None) -> FloatArray:
    """Return the 648 values the daemon should send for keyword and value."""
    amap, flats = daemon.config.actuator_map, daemon.config.flats

    def on_bias(surface: Callable[[], FloatArray]) -> Callable[[], FloatArray]:
        return lambda: daemon.vector(daemon.bias_surface(daemon.get("bias")) + surface())

    def actuator() -> FloatArray:
        values = np.zeros(amap.num_actuators) if before is None else before.copy()
        values[value["index"]] = value["value"]
        return values

    def shape() -> FloatArray:
        if value.startswith("/"):
            return daemon.vector(read_shape(value, amap))
        return daemon.vector(daemon.shapes().read(value))

    def flat() -> FloatArray:
        return daemon.vector(flats[str(daemon.config.default_flat if value is True else value)])

    targets: dict[str, Callable[[], FloatArray]] = {
        "zero": lambda: np.zeros(amap.num_actuators),
        "safe": lambda: np.zeros(amap.num_actuators),
        "flatten": flat,
        "flat": flat,
        "restore": lambda: np.load(daemon.state / "restore_point.npy"),
        "shape": shape,
        "command": lambda: np.asarray(value["values"], dtype=np.float64).reshape(-1),
        "actuator": actuator,
        "poke": on_bias(lambda: poke_surface(amap, value)),
        "zernike": on_bias(lambda: zernike_surface(amap, value)),
        "pattern": on_bias(
            lambda: pattern_surface(
                amap, value["name"], value["amplitude"], value.get("parameters", {})
            )
        ),
    }
    if keyword not in targets:
        raise SystemExit(f"daemon_check: no prediction for {keyword}; use libby directly")
    return targets[keyword]()


def predict(daemon: Daemon, keyword: str, value: Any, before: FloatArray | None) -> Prediction:
    """Clip the target to the soft limits and judge it as the guard and ramp will."""
    guard, soft = daemon.limits()
    values = np.clip(target(daemon, keyword, value, before), *soft)
    step = max_neighbor_step(daemon.config.actuator_map, values)
    start = np.zeros_like(values) if before is None else before
    change = float(np.abs(values - start).max())
    ramp_steps = max(1, math.ceil(change / guard.ramp_step - TOLERANCE))
    return Prediction(values, step, step > guard.max_neighbor_step, ramp_steps)


def send(daemon: Daemon, keyword: str, text: str | None) -> bool:
    """Predict, send and compare one command; return whether it behaved as predicted."""
    value, before, count = parse_value(text), daemon.readback(), len(daemon.history())
    expected = predict(daemon, keyword, value, before)
    verdict = "REFUSE" if expected.refused else f"send in {expected.ramp_steps} steps"
    print(
        f"predict {keyword}: {expected.values.min():.4f}..{expected.values.max():.4f}, "
        f"step {expected.step:.3f}, {verdict}"
    )
    try:
        daemon.set(keyword, value)
    except KeywordError as error:
        after = daemon.readback()
        held_still = after is None or (before is not None and np.array_equal(after, before))
        same = len(daemon.history()) == count and held_still
        print(
            f"{'PASS' if expected.refused and same else 'FAIL'} refused: {error}; "
            f"history and readback {'unchanged' if same else 'CHANGED'}"
        )
        return expected.refused and same
    after, history = daemon.readback(), daemon.history()
    sent = after is not None and np.abs(after - expected.values).max() < TOLERANCE
    logged = (
        len(history) > count
        and np.abs(np.asarray(history[-1]["values"]) - expected.values).max() < TOLERANCE
    )
    print(
        f"{'PASS' if sent and logged and not expected.refused else 'FAIL'} sent: readback "
        f"{'matches' if sent else 'DIFFERS'}, history {history[-1]['description']!r} "
        f"{'matches' if logged else 'DIFFERS'}"
    )
    return sent and logged and not expected.refused


def sample(daemon: Daemon, planned: Routine, stop_after: float | None) -> tuple[int, int]:
    """Sample the readback while the routine runs; count distinct steps and strays."""
    steps, seen, strays, begun = np.array(planned.steps), set(), 0, time.monotonic()
    while str(daemon.get("routinestatus")).startswith("running"):
        if stop_after is not None and time.monotonic() - begun > stop_after:
            break
        values = daemon.readback()
        if values is None:
            strays += 1
        elif (diffs := np.abs(steps - values).max(axis=1)).min() < TOLERANCE:
            seen.add(int(np.argmin(diffs)))
        # Until the first step lands, the mirror ramps to it from whatever it held before
        elif seen and np.abs(values - planned.bias).max() > TOLERANCE:
            strays += 1
        time.sleep(SAMPLE_PERIOD_S)
    return len(seen), strays


def routine_end(daemon: Daemon, planned: Routine, stop_with: str | None) -> bool:
    """Stop the routine if asked, then check it ended where documented: back on its bias
    when done or stopped by routinestop, at zero after zero, closed after a disconnect."""
    if stop_with:
        daemon.set(*STOPS[stop_with])
    time.sleep(SETTLE_S)
    final = daemon.readback()
    if stop_with == "disconnect":
        return final is None
    end = np.zeros_like(planned.bias) if stop_with == "zero" else planned.bias
    return final is not None and np.abs(final - end).max() < TOLERANCE


def routine(
    daemon: Daemon, name: str, text: str | None, stop_after: float | None, stop_with: str | None
) -> bool:
    """Run a routine, match the sampled readbacks to its steps, then check where it ends."""
    parameters = parse_value(text) if text else {}
    bias = daemon.get("bias")
    amap = daemon.config.actuator_map
    planned = build_routine(amap, daemon.bias_surface(bias), bias, name, parameters)
    guard, soft = daemon.limits()
    worst = max(check(amap, step, soft, guard).neighbor_step for step in planned.steps)
    print(
        f"predict {planned.description}: {len(planned.steps)} steps x "
        f"{planned.hold_s:.3f} s, largest step {worst:.3f}"
    )
    daemon.set("routine", {"name": name, "parameters": parameters})
    seen, strays = sample(daemon, planned, stop_after)
    ended = routine_end(daemon, planned, stop_with)
    print(
        f"{'PASS' if ended and not strays else 'FAIL'} {daemon.get('routinestatus')!r}: "
        f"{seen} distinct steps seen, {strays} stray samples, "
        f"end {'as documented' if ended else 'WRONG'}"
    )
    return ended and not strays


def state(daemon: Daemon) -> bool:
    """Print the mirror state and name the restore point and saved command."""
    store = daemon.shapes()
    known = {"zero": np.zeros(daemon.config.actuator_map.num_actuators)}
    known |= {name: daemon.vector(flat) for name, flat in daemon.config.flats.items()}
    known |= {name: daemon.vector(store.read(name)) for name in store.names()}

    def name(path: Path) -> str:
        if not path.exists():
            return "missing"
        values = np.load(path)
        hits = [key for key, shape in known.items() if np.abs(values - shape).max() < TOLERANCE]
        return hits[0] if hits else f"unnamed {values.min():.4f}..{values.max():.4f}"

    history = daemon.history()
    last = history[-1]["description"] if history else None
    print(f"mirrorstate {daemon.get('mirrorstate')}; status {daemon.get('status')}")
    print(
        f"restore point {name(daemon.state / 'restore_point.npy')}; saved command "
        f"{name(daemon.state / 'last_command.npy')}; history {len(history)} lines, last {last!r}"
    )
    return True


def zfit(daemon: Daemon) -> bool:
    """Fit the last single-term zernike 2, 3 and 4 sends, minus their bias, to x, y and r^2."""
    amap = daemon.config.actuator_map
    row, column = np.mgrid[: amap.side, : amap.side] - (amap.side - 1) / 2
    basis = np.column_stack(
        [
            daemon.vector(column),
            daemon.vector(row),
            daemon.vector(row**2 + column**2),
            np.ones(amap.num_actuators),
        ]
    )
    sends: dict[int, tuple[FloatArray, str]] = {}
    for record in daemon.history():
        if found := re.fullmatch(r"zernike ([234]),[-\d.e]+ on (\S+)", record["description"]):
            sends[int(found[1])] = (np.asarray(record["values"]), found[2])
    for noll, (values, bias) in sorted(sends.items()):
        delta = values - daemon.vector(daemon.bias_surface(bias))
        coefficients, *_ = np.linalg.lstsq(basis, delta, rcond=None)
        fit = 1 - (delta - basis @ coefficients).var() / delta.var()
        print(
            f"noll {noll}: x {coefficients[0]:+.5f} y {coefficients[1]:+.5f} "
            f"r^2 {coefficients[2]:+.6f}, peak-to-valley {np.ptp(delta):.4f}, R2 {fit:.6f}"
        )
    return bool(sends)


def main(argv: list[str] | None = None) -> int:
    """Run one check and exit 0 when it behaved as predicted."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("-c", "--config", type=Path, required=True, help="the daemon's YAML")
    checks = parser.add_subparsers(dest="check", required=True)
    send_parser = checks.add_parser("send")
    send_parser.add_argument("keyword")
    send_parser.add_argument("value", nargs="?")
    routine_parser = checks.add_parser("routine")
    routine_parser.add_argument("name")
    routine_parser.add_argument("parameters", nargs="?")
    routine_parser.add_argument("--stop-after", type=float)
    routine_parser.add_argument("--stop-with", choices=sorted(STOPS))
    checks.add_parser("state")
    checks.add_parser("zfit")
    args = parser.parse_args(argv)
    daemon = connect(args.config)
    try:
        match args.check:
            case "send":
                ok = send(daemon, args.keyword, args.value)
            case "routine":
                ok = routine(daemon, args.name, args.parameters, args.stop_after, args.stop_with)
            case "state":
                ok = state(daemon)
            case _:
                ok = zfit(daemon)
    finally:
        daemon.client.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
