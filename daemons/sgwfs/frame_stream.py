"""The Nuvu daemon's frame stream: create it, check it against the camera, repair it.

The daemon's stream is on the CPU. A stream on a GPU belongs to the C frame writer: this
process can see its metadata but can neither open nor repair it while the writer runs.
"""
from __future__ import annotations

import ctypes
import os
from typing import Final

from image_stream import (
    CPU,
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

# Room for the daemon's metadata keywords and later additions without recreating the stream
KEYWORD_SLOTS: Final = 32
MISSING: Final = "missing"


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


class FrameStream:
    """The daemon's handle on its frame stream, kept matching the camera.

    The camera is worth running without frames, so a library that does not load leaves the
    stream unavailable, with the reason, rather than raising.
    """

    def __init__(self, library_path: str, name: str) -> None:
        self.name = name
        self.unavailable = ""
        self._library: ctypes.CDLL | None = None
        self._stream: ImageStream | None = None
        try:
            self._library = load_library(library_path)
        except OSError as error:
            self.unavailable = f"cannot load {library_path}: {error}"

    @property
    def available(self) -> bool:
        """True if libImageStreamIO loaded."""
        return self._library is not None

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

    def ensure(self, shape: tuple[int, int]) -> str | None:
        """Reuse a stream that suits shape, otherwise create it afresh.

        :returns: why the stream was created, or None if it was reused
        :raises StreamError: if a running process's GPU stream holds the name
        """
        problem = _mismatch(read_metadata(self._loaded(), self.name), shape)
        if problem is None:
            # Re-attach, as another process may have replaced the file since this handle opened
            self.close()
            self.attached()
            return None
        self.recreate(shape)
        return problem

    def recreate(self, shape: tuple[int, int]) -> None:
        """Replace the stream with a fresh one; readers must re-attach.

        :raises StreamError: if a running process's GPU stream holds the name
        """
        self._refuse_running_gpu_writer("replace")
        self.close()
        self._stream = ImageStream.create(self._loaded(), self.name, shape, KEYWORD_SLOTS)

    def write_metadata(self, keywords: list[Keyword]) -> None:
        """Write keywords into the stream for its readers."""
        self.attached().write_keywords(keywords)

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

        :raises StreamError: if it is missing, or is a running process's GPU stream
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
