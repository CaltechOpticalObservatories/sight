"""What fills the Nuvu daemon's frame stream: the SDK source now, the C frame writer later.

One source runs at a time. The daemon starts and stops it, and stops it around every change
to the camera or the stream.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol

import numpy as np
from frame_stream import FrameStream
from image_stream import ImageStream, StreamError

STOP_TIMEOUT_S: Final = 10.0


class SourceName(StrEnum):
    """Frame sources the daemon can stream from."""

    SDK = "sdk"
    GRABBER = "grabber"


class Frame(Protocol):
    """A frame as the driver returns it."""

    @property
    def image(self) -> np.ndarray:
        """The image, uint16."""

    @property
    def skipped(self) -> int:
        """Images the SDK overwrote before this one."""


class Camera(Protocol):
    """The NuvuCamera calls a source uses.

    nuvu is not imported here, as it must load before numpy.
    """

    def start(self, nbr_images: int = 0) -> bool:
        """Start acquiring; 0 images means continuously."""

    def abort(self) -> bool:
        """Stop acquiring."""

    def read_frame(self) -> Frame | None:
        """Wait for the oldest unread frame; None on failure."""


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


class SdkSource:
    """Reads frames through the SDK on a thread and writes them to the stream.

    For testing until the C writer: Python does not keep up with the camera at 1.8 kHz. A read
    that fails stops it, so in an external trigger mode frames must arrive within the read
    timeout.
    """

    def __init__(self, camera: Camera, frames: FrameStream, logger: logging.Logger) -> None:
        self._camera = camera
        self._frames = frames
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

    def _fail(self, reason: str) -> None:
        # A read cut short by stop() is not a failure
        if self._stopping.is_set():
            return
        self.stats.error = reason
        self._logger.error("Streaming stopped: %s", reason)
        self._camera.abort()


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
