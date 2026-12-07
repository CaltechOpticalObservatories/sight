"""The Nuvu daemon's frame grabber: the C program (edttake) that writes the frame stream.

edttake takes the camera's images from the EDT board and is the only writer of the
ImageStreamIO stream; the SDK, in serial-only mode, keeps control of the camera. The daemon
starts the grabber, stops it with SIGINT, reports the stream from its file, and removes the
stream when asked or when the grabber dies.
"""
from __future__ import annotations

import ctypes
import dataclasses
import logging
import pathlib
import signal
import subprocess
import threading
from collections.abc import Callable, Mapping
from typing import Any, Final

from image_stream import (
    CPU,
    DEFAULT_LIBRARY,
    FALLBACK_DIRECTORY,
    NAXIS,
    SHARED_MEMORY_DIRECTORY,
    SHM_DIR_ENV,
    STRUCT_VERSION,
    UINT16,
    ImageMetadata,
    StreamError,
    load_library,
    read_metadata,
    remove_stream,
    stream_directory,
    struct_version,
)

MISSING: Final = "missing"
# edttake takes one frame unless told otherwise; zero loops runs until SIGINT
RUN_UNTIL_STOPPED: Final = "0"
# On SIGINT edttake finishes the frame it waits for, which takes at most one grab timeout
STOP_TIMEOUT_S: Final = 10.0
KILL_TIMEOUT_S: Final = 5.0
# edttake -U writes unsigned 16-bit pixels
BYTES_PER_PIXEL: Final = 2
# SDK units below this are EDT boards: CommType.EDT_CL (0) plus the board index
EDT_UNITS: Final = 0x10000
# edttake accepts Camera Link channels 0 to 2
MAX_CHANNEL: Final = 2

Shape = tuple[int, int]


@dataclasses.dataclass(frozen=True)
class GrabberSettings:
    """The grabber section of the daemon config."""

    # Empty until edttake is built on the host; streaming is refused until then
    executable: str = ""
    library: str = DEFAULT_LIBRARY
    stream: str = "nuvu_frame"

    @classmethod
    def from_section(cls, section: Any) -> GrabberSettings:
        """Read the grabber config section; missing keys keep their defaults.

        :raises TypeError: if a value is not a string, or library or stream is empty
        :raises ValueError: on an unknown key
        """
        if not isinstance(section, Mapping):
            raise TypeError("grabber must be a mapping of executable, library and stream")
        known = {field.name for field in dataclasses.fields(cls)}
        if unknown := sorted(set(section) - known):
            raise ValueError(f"unknown key grabber.{unknown[0]}")
        for key, value in section.items():
            if not isinstance(value, str) or (key != "executable" and not value):
                raise TypeError(f"grabber.{key} must be a non-empty string, got {value!r}")
        return cls(**section)


def grabber_shape(buffer_size: tuple[int, int]) -> Shape:
    """Frame shape (height, width) of the SDK's grabber buffer size (bytes per line, lines)."""
    width_bytes, height = buffer_size
    return height, width_bytes // BYTES_PER_PIXEL


def check_pixel_depth(bits: int) -> None:
    """Refuse pixels that do not take the two bytes each that edttake -U writes.

    :raises RuntimeError: for 8 bits or fewer, or more than 16
    """
    if not 8 < bits <= 8 * BYTES_PER_PIXEL:
        raise RuntimeError(f"camera sends {bits}-bit pixels; the grabber writes "
                           f"{8 * BYTES_PER_PIXEL}-bit pixels")


def edt_port(unit: int, channel: int) -> tuple[int, int]:
    """EDT board and channel for edttake from the SDK's unit and channel.

    :raises RuntimeError: if they are auto-detect values or not on an EDT board
    """
    if not 0 <= unit < EDT_UNITS or not 0 <= channel <= MAX_CHANNEL:
        raise RuntimeError(f"camera unit {unit:#x}, channel {channel:#x} is not an EDT board "
                           "and channel; set hardware.camera.unit and channel in the config")
    return unit, channel


def _size(shape: Shape) -> str:
    height, width = shape
    return f"{width}x{height}"


def _found(metadata: ImageMetadata) -> Shape:
    return int(metadata.size[1]), int(metadata.size[0])


def _misplaced(directory: pathlib.Path) -> str:
    """Return why streams in directory would reach no reader, or an empty string."""
    if directory != FALLBACK_DIRECTORY:
        return ""
    # The sight unit runs with PrivateTmp, so readers outside it would never see the stream
    return (f"streams would go to {directory}, private to the daemon's service; mount "
            f"{SHARED_MEMORY_DIRECTORY} or set {SHM_DIR_ENV}, then restart the daemon")


def _mismatch(metadata: ImageMetadata | None, shape: Shape | None) -> str | None:
    """Return why the stream does not suit the grabber, or None if it does.

    :param shape: the frame shape the camera gives, or None when it is unknown
    """
    if metadata is None:
        return MISSING
    checks = (
        (struct_version(metadata) == STRUCT_VERSION,
         f"struct version {struct_version(metadata)!r}, not {STRUCT_VERSION}"),
        (metadata.location == CPU, f"on GPU {metadata.location}"),
        (metadata.naxis == NAXIS and metadata.datatype == UINT16, "not a 2-D uint16 stream"),
        (shape is None or _found(metadata) == shape,
         f"{_size(_found(metadata))}, the camera gives {_size(shape or _found(metadata))}"),
    )
    return next((reason for fits, reason in checks if not fits), None)


class StreamFile:
    """The grabber's stream, seen through its file; never opened for writing.

    The camera is worth running without the stream, so a library that does not load leaves
    it unavailable, with the reason, rather than raising. Streams that would land in /tmp
    are refused, also with the reason.
    """

    def __init__(self, library_path: str, name: str, logger: logging.Logger) -> None:
        self.name = name
        # The library picks its directory once per process; so does the daemon, here
        self.misplaced = _misplaced(stream_directory())
        if self.misplaced:
            logger.error("Streaming refused: %s", self.misplaced)
        self.unavailable = ""
        self._library: ctypes.CDLL | None = None
        try:
            self._library = load_library(library_path)
        except OSError as error:
            self.unavailable = f"cannot load {library_path}: {error}"
            logger.error("Frame stream unavailable: %s", self.unavailable)

    def status(self, shape: Shape | None, writer: int | None) -> str:
        """Describe the stream: ok, idle, missing, incompatible or unavailable, with details.

        :param writer: pid of the grabber writing the stream, or None when none runs
        """
        if self.misplaced:
            return f"unavailable: {self.misplaced}"
        if self._library is None:
            return f"unavailable: {self.unavailable}"
        metadata = read_metadata(self._library, self.name)
        if metadata is None:
            return MISSING
        if (problem := _mismatch(metadata, shape)) is not None:
            return f"incompatible: {problem}"
        contents = f"{_size(_found(metadata))} uint16, {metadata.cnt0} frames"
        # The stream's creator pid goes stale when a restarted grabber reuses it, and a
        # stream outlives its grabber on purpose, so only the running grabber counts
        if writer is None:
            return f"idle: {contents}, no writer"
        return f"ok: {contents}, written by pid {writer}"

    def fits(self, shape: Shape) -> bool:
        """True if the grabber can reuse the stream for frames of shape.

        edttake reuses a stream without checking its size, so anything unknown is False.
        """
        if self._library is None:
            return False
        try:
            return _mismatch(read_metadata(self._library, self.name), shape) is None
        except StreamError:
            return False

    def remove(self) -> bool:
        """Remove the stream and its semaphores; return False if there was none.

        :raises StreamError: if the library is unavailable or could not remove it
        """
        if self._library is None:
            raise StreamError(f"frame stream {self.name} unavailable: {self.unavailable}")
        return remove_stream(self._library, self.name)


@dataclasses.dataclass(frozen=True)
class _Run:
    """One run of the grabber and the thread that waits for it to end."""

    process: subprocess.Popen[bytes]
    stopping: threading.Event
    watcher: threading.Thread


class Grabber:
    """Runs edttake as a child process; the daemon only starts and stops it."""

    def __init__(self, settings: GrabberSettings, logger: logging.Logger,
                 on_failure: Callable[[], None]) -> None:
        """Set up from the grabber config section.

        :param on_failure: called when the grabber exits by itself, before its stream is
            removed; the daemon stops the camera's acquisition there
        """
        self.executable = settings.executable
        self.stream = StreamFile(settings.library, settings.stream, logger)
        # Why the grabber last stopped by itself; empty if it did not
        self.error = ""
        self._logger = logger
        self._on_failure = on_failure
        self._run: _Run | None = None

    @property
    def running(self) -> bool:
        """True while the grabber process runs."""
        return self._run is not None and self._run.process.poll() is None

    @property
    def pid(self) -> int | None:
        """The grabber's pid while it runs, else None."""
        run = self._run
        if run is None or run.process.poll() is not None:
            return None
        return run.process.pid

    def status(self, shape: Shape | None) -> str:
        """Describe the stream and whether this grabber is writing it (see StreamFile.status)."""
        return self.stream.status(shape, self.pid)

    def failure_reason(self) -> str:
        """Return why the grabber stopped by itself, once its watcher has handled that."""
        run = self._run
        if run is not None and run.process.poll() is not None:
            run.watcher.join()
        return self.error

    def start(self, shape: Shape, port: tuple[int, int]) -> None:
        """Start edttake on the EDT board and channel in port, for frames of shape.

        A stream that fits shape is reused, so its readers stay attached; any other is
        replaced by a fresh one.
        :raises RuntimeError: if no executable is configured, the stream would land in /tmp,
            or the grabber does not start
        """
        if self.running:
            return
        # Collect a run that ended by itself
        self.stop()
        if not self.executable:
            raise RuntimeError("grabber.executable is not set in the config")
        if self.stream.misplaced:
            raise RuntimeError(self.stream.misplaced)
        board, channel = port
        command = [self.executable, "-s", self.stream.name, "-u", str(board), "-c", str(channel),
                   "-U", "-l", RUN_UNTIL_STOPPED]
        if self.stream.fits(shape):
            command.append("-R")
        try:
            # The process outlives this call; stop() and the watcher end and reap it. Its own
            # session keeps a terminal's Ctrl-C from stopping it behind the daemon's back
            process = subprocess.Popen(  # pylint: disable=consider-using-with
                command, stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError as error:
            raise RuntimeError(f"cannot start grabber {self.executable}: {error}") from error
        self.error = ""
        stopping = threading.Event()
        watcher = threading.Thread(target=self._watch, args=(process, stopping),
                                   name="nuvu-grabber", daemon=True)
        self._run = _Run(process, stopping, watcher)
        watcher.start()
        self._logger.info("Grabber started, pid %d: %s", process.pid, " ".join(command))

    def stop(self) -> None:
        """Stop the grabber with SIGINT, killing it if it does not end in time.

        :raises RuntimeError: if it outlives the kill
        """
        run = self._run
        if run is None:
            return
        run.stopping.set()
        process = run.process
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                self._logger.error("Grabber pid %d did not stop on SIGINT within %s s; killing it",
                                   process.pid, STOP_TIMEOUT_S)
                process.kill()
                try:
                    process.wait(KILL_TIMEOUT_S)
                except subprocess.TimeoutExpired as error:
                    raise RuntimeError(f"grabber pid {process.pid} survived SIGKILL") from error
            self._logger.info("Grabber stopped, exit code %s", process.returncode)
        run.watcher.join()
        self._run = None

    def _watch(self, process: subprocess.Popen[bytes], stopping: threading.Event) -> None:
        code = process.wait()
        if stopping.is_set():
            return
        self.error = f"grabber exited by itself with code {code}"
        self._logger.error("Streaming stopped: %s", self.error)
        self._on_failure()
        try:
            if self.stream.remove():
                self._logger.info("Removed frame stream %s", self.stream.name)
        except StreamError as error:
            self._logger.error("Frame stream %s not removed: %s", self.stream.name, error)
