"""First connect: open the mirror through the driver, check it, then zero and disconnect

Each cycle opens a bring-up session: connect() writes the profile's driver mode, the
channel map and the orientation, sends no command, and must report the mirror zeroed;
leaving the session sends zero() and disconnects (close_dm writes zeros too). Runs on the
SDK's dummy driver unless --hardware, which is refused outside tmux.

usage: connect_check.py [--hardware] [--cycles N]
"""

import argparse
import sys
from typing import Final

import bringup
from bmc_dm import DMError, MirrorState

DEFAULT_CYCLES: Final = 3


def cycle(*, hardware: bool) -> str:
    """Connect, check the mirror reports zeroed with the map's actuator count, return the
    status summary; the session zeroes and disconnects on the way out

    :raises bringup.RefusedStep: if the mirror is not zeroed on connect
    """
    with bringup.session(hardware=hardware) as dm:
        report = dm.status_report()
        if report.mirror_state is not MirrorState.ZEROED or report.maximum != 0.0:
            raise bringup.RefusedStep(f"expected zeroed on connect: {report.summary()}")
        return f"{dm.actuator_map.num_actuators} actuators, {report.summary()}"


def main(argv: list[str] | None = None) -> int:
    """Run the cycles, stop at the first problem and report"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", help="the real mirror, in tmux")
    parser.add_argument("--cycles", type=int, default=DEFAULT_CYCLES)
    args = parser.parse_args(argv)
    summaries: list[str] = []
    problems: list[str] = []
    for number in range(1, args.cycles + 1):
        try:
            summaries.append(cycle(hardware=args.hardware))
        except (bringup.RefusedStep, DMError, ValueError) as error:
            problems.append(f"cycle {number}: {type(error).__name__}: {error}")
            break
        print(f"connect_check: cycle {number}: {summaries[-1]}", flush=True)
    report = {"hardware": args.hardware, "cycles": args.cycles, "summaries": summaries}
    return bringup.finish("connect_check", report, problems)


if __name__ == "__main__":
    sys.exit(main())
