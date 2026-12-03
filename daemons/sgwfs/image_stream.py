"""ctypes binding for ImageStreamIO, MILK's shared-memory image stream library.

The frame grabber is the only writer of the Nuvu frame stream, so only what the daemon needs
around it is bound: find a stream's file, read its metadata and remove it. The library is C
only; pyMilk's bindings are C++ (pybind11), and a second C++ runtime in the
process breaks libnuvu.

Based on the new_cacao MILK tree on hesperus (~hespy/new_cacao/milk, commit fa4dcaf3,
ImageStreamIO struct version 2.00), which /usr/local/milk is built from; a test pins the
metadata offsets relied on.
"""
# ctypes structs are data layouts with no methods of their own
# pylint: disable=too-few-public-methods
from __future__ import annotations

import ctypes
import os
import pathlib
from typing import Final

DEFAULT_LIBRARY: Final = "/usr/local/milk/lib/libImageStreamIO.so"
# IMAGESTRUCT_VERSION the layouts below mirror; every stream records the one it was made with
STRUCT_VERSION: Final = "2.00"
SUCCESS: Final = 0
# ImageStreamIOError.h
ERROR_NAMES: Final = {
    1: "failure", 10: "invalid argument", 20: "not implemented",
    30: "memory allocation failed", 40: "cannot open file", 42: "cannot seek file",
    44: "cannot write file", 46: "file exists", 48: "cannot get inode",
    50: "mmap failed", 60: "semaphore initialization failed", 100: "version mismatch",
}
UINT16: Final = 3  # _DATATYPE_UINT16
# IMAGE_METADATA.location of a stream whose frame buffer is in shared memory
CPU: Final = -1
IMAGE_NAME_LENGTH: Final = 80
FILENAME_LENGTH: Final = 1024
# A 2-D stream: width and height
NAXIS: Final = 2
# Where the library puts streams, in the order it tries them (ImageStreamIO_shmdirname)
SHM_DIR_ENV: Final = "MILK_SHM_DIR"
SHARED_MEMORY_DIRECTORY: Final = pathlib.Path("/milk/shm")
FALLBACK_DIRECTORY: Final = pathlib.Path("/tmp")


class _Timespec(ctypes.Structure):
    """struct timespec on 64-bit Linux."""

    _fields_ = [("tv_sec", ctypes.c_int64), ("tv_nsec", ctypes.c_int64)]


class ImageMetadata(ctypes.Structure):
    """The leading fields of IMAGE_METADATA, up to the keyword count.

    Used as a copy of a stream file's start, so the fields after NBkw are left out.
    """

    _fields_ = [("version", ctypes.c_char * 32),
                ("name", ctypes.c_char * IMAGE_NAME_LENGTH),
                ("naxis", ctypes.c_uint8),
                ("size", ctypes.c_uint32 * 3),
                ("nelement", ctypes.c_uint64),
                ("datatype", ctypes.c_uint8),
                ("imagetype", ctypes.c_uint64),
                ("creationtime", _Timespec),
                ("lastaccesstime", _Timespec),
                ("atime", _Timespec),
                ("writetime", _Timespec),
                ("creatorPID", ctypes.c_int32),
                ("ownerPID", ctypes.c_int32),
                ("shared", ctypes.c_uint8),
                ("inode", ctypes.c_uint64),
                ("location", ctypes.c_int8),
                ("status", ctypes.c_uint8),
                ("flag", ctypes.c_uint64),
                ("logflag", ctypes.c_uint8),
                ("sem", ctypes.c_uint16),
                ("NBproctrace", ctypes.c_uint16),
                ("cnt0", ctypes.c_uint64),
                ("cnt1", ctypes.c_uint64),
                ("cnt2", ctypes.c_uint64),
                ("write", ctypes.c_uint8),
                ("NBkw", ctypes.c_uint16)]


_PROTOTYPES: Final = {
    "ImageStreamIO_filename": ([ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p],
                               ctypes.c_int),
}


class StreamError(RuntimeError):
    """An ImageStreamIO call failed, or a file is not a stream."""


def load_library(path: str = DEFAULT_LIBRARY) -> ctypes.CDLL:
    """Load libImageStreamIO and attach prototypes.

    :raises OSError: if the library cannot be loaded
    """
    library = ctypes.CDLL(path)
    for name, (argtypes, restype) in _PROTOTYPES.items():
        function = getattr(library, name)
        function.argtypes = argtypes
        function.restype = restype
    return library


def stream_directory() -> pathlib.Path:
    """Directory the library puts streams in, chosen as it does: the first that exists."""
    candidates = (os.environ.get(SHM_DIR_ENV), SHARED_MEMORY_DIRECTORY)
    return next((pathlib.Path(candidate) for candidate in candidates
                 if candidate and pathlib.Path(candidate).is_dir()), FALLBACK_DIRECTORY)


def stream_filename(library: ctypes.CDLL, name: str) -> pathlib.Path:
    """Shared-memory file of stream name, honouring MILK_SHM_DIR."""
    buffer = ctypes.create_string_buffer(FILENAME_LENGTH)
    _check(library.ImageStreamIO_filename(buffer, FILENAME_LENGTH, name.encode()),
           f"build the file name of stream {name}")
    return pathlib.Path(buffer.value.decode())


def read_metadata(library: ctypes.CDLL, name: str) -> ImageMetadata | None:
    """Return a copy of stream name's metadata, or None if there is no such stream.

    Reads the start of the stream file rather than opening the stream, so it never touches
    the writer's semaphores and also works for a stream the library cannot open.
    :raises StreamError: if the file is too short to be a stream
    """
    path = stream_filename(library, name)
    try:
        with path.open("rb") as file:
            data = file.read(ctypes.sizeof(ImageMetadata))
    except FileNotFoundError:
        return None
    if len(data) < ctypes.sizeof(ImageMetadata):
        raise StreamError(f"{path} is too short to be a stream")
    return ImageMetadata.from_buffer_copy(data)


def struct_version(metadata: ImageMetadata) -> str:
    """IMAGESTRUCT_VERSION the stream was made with."""
    return bytes(metadata.version).split(b"\0", 1)[0].decode()


def remove_stream(library: ctypes.CDLL, name: str) -> bool:
    """Remove stream name; return False if there was no such stream.

    The stream's semaphores live in its file, so removing the file removes them too, as
    ImageStreamIO_destroyIm does. Readers still attached keep their mapping until they
    re-attach.
    """
    path = stream_filename(library, name)
    if not path.exists():
        return False
    path.unlink(missing_ok=True)
    return True


def _check(code: int, action: str) -> None:
    if code != SUCCESS:
        raise StreamError(f"could not {action}: ImageStreamIO error {code} "
                          f"({ERROR_NAMES.get(code, 'unknown')})")
