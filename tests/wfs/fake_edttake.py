"""Stand-in for edttake in the daemon tests: its options, without an EDT board.

Records its arguments, creates the stream as edttake does (kept with -R) when the library
loads, then runs until SIGINT. Set through the environment:

- FAKE_EDTTAKE_LOG: file it appends its arguments, session, 'ready' and 'stopped' lines to
- FAKE_EDTTAKE_LIBRARY: libImageStreamIO to create the stream with
- FAKE_EDTTAKE_SHAPE: 'height,width' of that stream, which edttake reads from the board
- FAKE_EDTTAKE_EXIT: exit at once with this code, as edttake does on a board error
- FAKE_EDTTAKE_IGNORE_SIGINT: keep running through SIGINT, so only SIGKILL ends it
"""
import argparse
import os
import signal
import sys
from pathlib import Path
from types import FrameType
from typing import Final

from image_stream import load_library
from stream_maker import create_stream

LOG_ENV: Final = "FAKE_EDTTAKE_LOG"
LIBRARY_ENV: Final = "FAKE_EDTTAKE_LIBRARY"
SHAPE_ENV: Final = "FAKE_EDTTAKE_SHAPE"
EXIT_ENV: Final = "FAKE_EDTTAKE_EXIT"
IGNORE_SIGINT_ENV: Final = "FAKE_EDTTAKE_IGNORE_SIGINT"
SESSION: Final = "session"
READY: Final = "ready"
STOPPED: Final = "stopped"


def shape_text(shape: tuple[int, int]) -> str:
    """A frame shape (height, width) as FAKE_EDTTAKE_SHAPE takes it."""
    return ",".join(str(size) for size in shape)


def _record(line: str) -> None:
    with Path(os.environ[LOG_ENV]).open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("-s", dest="stream", required=True)
    parser.add_argument("-u", dest="unit", type=int, default=0)
    parser.add_argument("-c", dest="channel", type=int, default=0)
    parser.add_argument("-U", dest="unsigned", action="store_true")
    parser.add_argument("-l", dest="loops", type=int, default=1)
    parser.add_argument("-R", dest="reuse", action="store_true")
    return parser.parse_args(argv)


def _create(stream: str) -> None:
    try:
        library = load_library(os.environ.get(LIBRARY_ENV, ""))
    except OSError:
        return
    height, width = (int(size) for size in os.environ[SHAPE_ENV].split(","))
    create_stream(library, stream, (height, width))


def main(argv: list[str]) -> int:
    """Run like edttake until SIGINT; return the exit code."""
    args = _parse(argv)
    _record(" ".join(argv))
    _record(f"{SESSION} {os.getsid(0)}")
    if not args.reuse:
        _create(args.stream)
    if code := os.environ.get(EXIT_ENV):
        return int(code)
    stopping: list[bool] = []

    def stop(_signal: int, _frame: FrameType | None) -> None:
        stopping.append(True)

    signal.signal(signal.SIGINT, signal.SIG_IGN if os.environ.get(IGNORE_SIGINT_ENV) else stop)
    _record(READY)
    while not stopping:
        signal.pause()
    _record(STOPPED)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
