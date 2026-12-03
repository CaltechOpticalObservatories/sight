"""The Nuvu daemon's frame path: its ImageStreamIO stream and the source that fills it.

The stream is kept matching the camera: created when missing, replaced when it no longer
fits, with the camera settings in its keywords. One source fills it at a time: the SDK source
(a thread, for testing until the C frame writer) or the grabber, a placeholder for that
writer. A stream on a GPU belongs to the writer: this process reads its metadata but never
opens or replaces it while the writer runs. Every frame the SDK source reads passes the frame
guard, which makes the camera dark on too much light.
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final, Protocol

# libnuvu must load before numpy, which image_stream imports, so nuvu comes first
from nuvu import NuvuCamera  # pylint: disable=no-name-in-module

# isort: split
import numpy as np
from image_stream import (
    CPU,
    DEFAULT_LIBRARY,
    NAXIS,
    STRUCT_VERSION,
    UINT16,
    ImageMetadata,
    ImageStream,
    Keyword,
    StreamError,
    load_library,
    read_metadata,
    struct_version,
)


class SourceName(StrEnum):
    """Frame sources the daemon can stream from."""

    SDK = "sdk"
    GRABBER = "grabber"


DEFAULTS: Final = {"library": DEFAULT_LIBRARY, "stream": "nuvu_frame",
                   "source": SourceName.SDK}
# Room for the daemon's metadata keywords and later additions without recreating the stream
KEYWORD_SLOTS: Final = 32
MISSING: Final = "missing"
STOP_TIMEOUT_S: Final = 10.0
SATURATED: Final = 65535
# ADU above the frame median; the dark test phases use it to catch light leaks
DEFAULT_PEAK_CAP_ADU: Final = 500.0


def check_source(name: str) -> str | None:
    """Return why name is not a frame source, or None."""
    return None if name.lower() in set(SourceName) else f"expected one of {', '.join(SourceName)}"


def _settings(section: Any) -> dict[str, str]:
    """Return the frames config section with defaults filled in, refusing unknown keys."""
    if not isinstance(section, Mapping):
        raise TypeError("frames must be a mapping of library, stream and source")
    if unknown := sorted(set(section) - set(DEFAULTS)):
        raise ValueError(f"unknown key frames.{unknown[0]}")
    settings = {**DEFAULTS, **section}
    for key, value in settings.items():
        if not isinstance(value, str) or not value:
            raise TypeError(f"frames.{key} must be a non-empty string, got {value!r}")
    if reason := check_source(settings["source"]):
        raise ValueError(f"frames.source: {reason}, got {settings['source']!r}")
    return settings


def _process_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _size(shape: tuple[int, int]) -> str:
    height, width = shape
    return f"{width}x{height}"


def _mismatch(metadata: ImageMetadata | None, shape: tuple[int, int] | None) -> str | None:
    """Return why the stream does not suit the camera, or None if it does.

    :param shape: the camera's frame shape (height, width), or None when it is unknown
    """
    if metadata is None:
        return MISSING
    found = (int(metadata.size[1]), int(metadata.size[0]))
    # In order: a GPU stream's size says nothing about whether the daemon can use it
    checks = (
        (struct_version(metadata) == STRUCT_VERSION,
         f"struct version {struct_version(metadata)!r}, not {STRUCT_VERSION}"),
        (metadata.location == CPU,
         f"on GPU {metadata.location}, created by pid {metadata.creatorPID}"),
        (metadata.naxis == NAXIS and metadata.datatype == UINT16, "not a 2-D uint16 stream"),
        (shape is None or found == shape,
         f"{_size(found)}, the camera gives {_size(shape or found)}"),
        (metadata.NBkw == KEYWORD_SLOTS, f"{metadata.NBkw} keyword slots, not {KEYWORD_SLOTS}"),
    )
    return next((reason for fits, reason in checks if not fits), None)


class FrameGuard:
    """Trips on a frame with too much light and makes the camera dark.

    Over-illumination with EM gain ages or damages the EM register (HNü manual 2.4), the one
    way to destroy the detector. A frame trips the guard when its brightest pixel is more than
    cap above the frame median, or when any pixel saturates. The median stands in for bias,
    which shifts by tens of ADU between sessions; a wavefront sensor's sparse spots barely
    move it.
    """

    def __init__(self, configured_cap: float, make_dark: Callable[[], bool]) -> None:
        """Start at configured_cap; make_dark brings EM gain to minimum and closes the shutter.

        :param make_dark: returns False if a step failed
        """
        self.configured_cap = configured_cap
        self.cap = configured_cap
        # Peak above the median of the last frame checked; None before the first
        self.peak: float | None = None
        self._make_dark = make_dark

    def make_dark(self) -> bool:
        """Bring EM gain to minimum and close the shutter; False if a step failed."""
        return self._make_dark()

    def reset(self) -> None:
        """Restore the configured cap."""
        self.cap = self.configured_cap

    def check(self, image: np.ndarray) -> str | None:
        """Return why image trips the guard, or None."""
        brightest = int(image.max())
        self.peak = brightest - float(np.median(image))
        if brightest >= SATURATED:
            return "frame has saturated pixels"
        if self.peak > self.cap:
            return f"frame peak {self.peak:.0f} ADU above its median passes peakcap {self.cap:.0f}"
        return None

    def check_gain_step(self, current: int, gain: int) -> str | None:
        """Return why raising EM gain from current to gain would trip the guard, or None."""
        if self.peak is None or current <= 0 or gain <= current:
            return None
        predicted = self.peak * gain / current
        if predicted <= self.cap:
            return None
        return (f"EM gain {gain} would bring the frame peak to about {predicted:.0f} ADU above "
                f"its median, past peakcap {self.cap:.0f}")


@dataclass
class SourceStats:
    """What a source has done since it last started."""

    written: int = 0
    skipped: int = 0
    # Why it stopped by itself; empty if it did not
    error: str = ""


class FrameSource(Protocol):
    """Fills the frame stream from start until stop, or until it fails."""

    stats: SourceStats

    @property
    def running(self) -> bool:
        """True while frames are being written."""

    def start(self) -> None:
        """Start writing frames; raise RuntimeError with the reason if it cannot."""

    def stop(self) -> None:
        """Stop writing frames; raise RuntimeError if it did not stop cleanly."""


class Frames:
    """The daemon's frame stream and the sources that fill it.

    The camera is worth running without frames, so a library that does not load leaves the
    stream unavailable, with the reason, rather than raising.
    """

    def __init__(self, settings: Any, camera: NuvuCamera, guard: FrameGuard,
                 logger: logging.Logger) -> None:
        """Set up from the frames config section; raise if it is invalid.

        :param guard: checks every frame the SDK source reads
        """
        checked = _settings(settings)
        self.name = checked["stream"]
        self.source_name = SourceName(checked["source"])
        self.unavailable = ""
        self._logger = logger
        self._library: ctypes.CDLL | None = None
        self._stream: ImageStream | None = None
        self._sources: dict[SourceName, FrameSource] = {
            SourceName.SDK: SdkSource(camera, self, guard, logger),
            SourceName.GRABBER: GrabberSource()}
        try:
            self._library = load_library(checked["library"])
        except OSError as error:
            self.unavailable = f"cannot load {checked['library']}: {error}"
            logger.error("Frame stream unavailable: %s", self.unavailable)

    @property
    def available(self) -> bool:
        """True if libImageStreamIO loaded."""
        return self._library is not None

    @property
    def source(self) -> FrameSource:
        """The selected source."""
        return self._sources[self.source_name]

    @property
    def streaming(self) -> bool:
        """True while any source writes frames."""
        return any(source.running for source in self._sources.values())

    def status(self, shape: tuple[int, int] | None) -> str:
        """Describe the stream: ok, missing, incompatible or unavailable, with details."""
        if self._library is None:
            return f"unavailable: {self.unavailable}"
        metadata = read_metadata(self._library, self.name)
        if metadata is None:
            return MISSING
        if (problem := _mismatch(metadata, shape)) is not None:
            return f"incompatible: {problem}"
        found = (int(metadata.size[1]), int(metadata.size[0]))
        return (f"ok: {_size(found)} uint16 on CPU, {metadata.cnt0} frames, "
                f"created by pid {metadata.creatorPID}")

    def start(self, shape: tuple[int, int], keywords: list[Keyword]) -> None:
        """Start the selected source; for the SDK source, bring the stream up to date first.

        The C writer will create its own stream on the GPU.
        """
        if self.source_name is SourceName.SDK:
            self.update(shape, keywords)
        self.source.start()
        self._logger.info("Streaming from %s", self.source_name)

    def stop(self) -> None:
        """Stop whichever source is writing frames."""
        if not self.streaming:
            return
        for source in self._sources.values():
            source.stop()
        self._logger.info("Streaming stopped")

    def update(self, shape: tuple[int, int], keywords: list[Keyword]) -> None:
        """Reuse a stream that suits shape or create it afresh, then write keywords into it.

        :raises StreamError: if unavailable, or a running process's GPU stream holds the name
        """
        problem = _mismatch(read_metadata(self._loaded(), self.name), shape)
        if problem is not None:
            self.recreate(shape, keywords)
            self._logger.info("Created frame stream %s (was %s)", self.name, problem)
            return
        # Re-attach, as another process may have replaced the file since this handle opened
        self.close()
        self.attached().write_keywords(keywords)

    def recreate(self, shape: tuple[int, int], keywords: list[Keyword]) -> None:
        """Replace the stream with a fresh one carrying keywords; readers must re-attach.

        :raises StreamError: if unavailable, or a running process's GPU stream holds the name
        """
        self._refuse_running_gpu_writer("replace")
        self.close()
        self._stream = ImageStream.create(self._loaded(), self.name, shape, KEYWORD_SLOTS)
        self._stream.write_keywords(keywords)

    def flush(self) -> None:
        """Reset the stream's semaphores; readers stay attached."""
        self.attached().flush()

    def close(self) -> None:
        """Detach, leaving the stream for its readers."""
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def attached(self) -> ImageStream:
        """The open stream, opened on first use.

        :raises StreamError: if it is unavailable, missing, or a running process's GPU stream
        """
        if self._stream is None:
            self._refuse_running_gpu_writer("open")
            self._stream = ImageStream.open(self._loaded(), self.name)
        return self._stream

    def _loaded(self) -> ctypes.CDLL:
        if self._library is None:
            raise StreamError(f"frame stream {self.name} unavailable: {self.unavailable}")
        return self._library

    def _refuse_running_gpu_writer(self, action: str) -> None:
        metadata = read_metadata(self._loaded(), self.name)
        if (metadata is not None and metadata.location != CPU
                and _process_running(metadata.creatorPID)):
            raise StreamError(f"cannot {action} {self.name}: it is on GPU {metadata.location} "
                              f"and belongs to running process {metadata.creatorPID}")


class SdkSource:
    """Reads frames through the SDK on a thread and writes them to the stream.

    For testing until the C writer: Python does not keep up with the camera at 1.8 kHz. A read
    that fails stops it, so in an external trigger mode frames must arrive within the read
    timeout. A frame that trips the guard stops it and makes the camera dark.
    """

    def __init__(self, camera: NuvuCamera, frames: Frames, guard: FrameGuard,
                 logger: logging.Logger) -> None:
        self._camera = camera
        self._frames = frames
        self._guard = guard
        self._logger = logger
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()
        self.stats = SourceStats()

    @property
    def running(self) -> bool:
        """True while the reader thread runs."""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the camera acquiring and the reader thread."""
        if self.running:
            return
        stream = self._frames.attached()
        if not self._camera.start():
            raise RuntimeError("camera did not start acquiring; see the daemon log")
        self.stats = SourceStats()
        self._stopping.clear()
        self._thread = threading.Thread(target=self._read_frames, args=(stream,),
                                        name="nuvu-sdk-source", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Abort the acquisition, which ends the reader's wait, and join the thread."""
        if self._thread is None:
            return
        self._stopping.set()
        aborted = self._camera.abort()
        self._thread.join(STOP_TIMEOUT_S)
        if self._thread.is_alive():
            raise RuntimeError(f"frame reader did not stop within {STOP_TIMEOUT_S} s")
        self._thread = None
        if not aborted:
            raise RuntimeError("camera did not stop acquiring; see the daemon log")

    def _read_frames(self, stream: ImageStream) -> None:
        while not self._stopping.is_set():
            frame = self._camera.read_frame()
            if frame is None:
                self._fail("camera stopped delivering frames; see the daemon log")
                return
            try:
                stream.write(frame.image)
            except StreamError as error:
                self._fail(str(error))
                return
            self.stats.written += 1
            self.stats.skipped += frame.skipped
            if (reason := self._guard.check(frame.image)) is not None:
                self._fail(reason, dark=True)
                return

    def _fail(self, reason: str, *, dark: bool = False) -> None:
        # A read cut short by stop() is not a failure
        if self._stopping.is_set():
            return
        self.stats.error = reason
        self._logger.error("Streaming stopped: %s", reason)
        # Stopping the acquisition first ends EM multiplication at once
        self._camera.abort()
        if dark and not self._guard.make_dark():
            self.stats.error += "; could not make the camera dark, see the daemon log"
            self._logger.error("Frame guard could not make the camera dark")


class GrabberSource:
    """Placeholder for the C frame writer, which will put EDT grabber frames on a GPU."""

    def __init__(self) -> None:
        self.stats = SourceStats()

    @property
    def running(self) -> bool:
        """Never running until the C writer exists."""
        return False

    def start(self) -> None:
        """Refuse: there is no C writer yet."""
        raise RuntimeError("C frame writer not available yet")

    def stop(self) -> None:
        """Nothing to stop."""
