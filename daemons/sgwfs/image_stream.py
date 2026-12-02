"""ctypes binding for ImageStreamIO, MILK's shared-memory image stream library.

Only what a frame writer needs is bound: create or open a stream, write frames and keywords,
flush its semaphores and destroy it. The library is C only; pyMilk's bindings are C++
(pybind11), and a second C++ runtime in the process breaks libnuvu.

Based on the new_cacao MILK tree on hesperus (~hespy/new_cacao/milk, commit fa4dcaf3,
ImageStreamIO struct version 2.00), which /usr/local/milk is built from; tests pin every size
and offset the writer relies on, and streams of another struct version are refused.

A stream can live in GPU memory (location >= 0): its metadata, keywords and semaphores stay in
the shared-memory file, and its frame buffer is a CUDA allocation that readers map through a
CUDA IPC handle. That needs a libImageStreamIO built with USE_CUDA=ON, and the buffer lives only
as long as the creating process. Frames of a GPU stream must be copied in with CUDA, which needs
libcudart and so the system C++ runtime: this module refuses that in its own process and leaves
GPU frames to a writer without libnuvu (the C frame writer, see frame_writer/gpu_stream.h).
A library built without CUDA, as the daemon's is, cannot open a GPU stream at all.
"""
# ctypes structs and unions are data layouts with no methods of their own
# pylint: disable=too-few-public-methods
from __future__ import annotations

import ctypes
import pathlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

import numpy as np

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
# ImageStreamIO_createIm's defaults: IMAGE_NB_SEMAPHORE semaphores, MATH_DATA image type
SEMAPHORE_COUNT: Final = 10
MATH_DATA: Final = 0x0002
CPU: Final = -1
KEYWORD_NAME_LENGTH: Final = 16
KEYWORD_COMMENT_LENGTH: Final = 80
IMAGE_NAME_LENGTH: Final = 80
ALL_SEMAPHORES: Final = -1
FILENAME_LENGTH: Final = 1024
# A 2-D stream: width and height
NAXIS: Final = 2
# Shared memory, not a local buffer; no circular buffer of recent frames
SHARED: Final = 1
NO_CIRCULAR_BUFFER: Final = 0


class KeywordType(StrEnum):
    """Value type codes of an ImageStreamIO keyword."""

    INTEGER = "L"
    FLOAT = "D"
    STRING = "S"


class _Timespec(ctypes.Structure):
    """struct timespec on 64-bit Linux."""

    _fields_ = [("tv_sec", ctypes.c_int64), ("tv_nsec", ctypes.c_int64)]


class _KeywordValue(ctypes.Union):
    """Value of a keyword, by its type code."""

    _fields_ = [("numl", ctypes.c_int64), ("numf", ctypes.c_double),
                ("valstr", ctypes.c_char * KEYWORD_NAME_LENGTH)]


class ImageKeyword(ctypes.Structure):
    """IMAGE_KEYWORD: one named value in a stream's keyword table."""

    _fields_ = [("name", ctypes.c_char * KEYWORD_NAME_LENGTH),
                ("type", ctypes.c_char),
                ("value", _KeywordValue),
                ("cnt", ctypes.c_uint64),
                ("comment", ctypes.c_char * KEYWORD_COMMENT_LENGTH)]


class ImageMetadata(ctypes.Structure):
    """The leading fields of IMAGE_METADATA, up to the keyword count.

    Used through a pointer into shared memory or as a copy of a stream file's start, so the
    fields after NBkw are left out.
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


class Image(ctypes.Structure):
    """IMAGE: a process's handle on a stream; the library fills it in."""

    _fields_ = [("name", ctypes.c_char * IMAGE_NAME_LENGTH),
                ("used", ctypes.c_uint8),
                ("createcnt", ctypes.c_int64),
                ("shmfd", ctypes.c_int32),
                ("memsize", ctypes.c_uint64),
                ("semlog", ctypes.c_void_p),
                ("md", ctypes.POINTER(ImageMetadata)),
                ("array", ctypes.c_void_p),
                ("semptr", ctypes.c_void_p),
                ("kw", ctypes.POINTER(ImageKeyword)),
                ("semfile", ctypes.c_void_p),
                ("semReadPID", ctypes.c_void_p),
                ("semWritePID", ctypes.c_void_p),
                ("semctrl", ctypes.c_void_p),
                ("semstatus", ctypes.c_void_p),
                ("streamproctrace", ctypes.c_void_p),
                ("flagarray", ctypes.c_void_p),
                ("cntarray", ctypes.c_void_p),
                ("atimearray", ctypes.c_void_p),
                ("writetimearray", ctypes.c_void_p),
                ("CircBuff_md", ctypes.c_void_p),
                ("CBimdata", ctypes.c_void_p)]


_IMAGE_P = ctypes.POINTER(Image)
_PROTOTYPES: Final = {
    "ImageStreamIO_createIm_gpu": ([_IMAGE_P, ctypes.c_char_p, ctypes.c_long,
                                    ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint8,
                                    ctypes.c_int8, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_uint64, ctypes.c_uint32], ctypes.c_int),
    "ImageStreamIO_openIm": ([_IMAGE_P, ctypes.c_char_p], ctypes.c_int),
    "ImageStreamIO_closeIm": ([_IMAGE_P], ctypes.c_int),
    "ImageStreamIO_destroyIm": ([_IMAGE_P], ctypes.c_int),
    "ImageStreamIO_UpdateIm": ([_IMAGE_P], ctypes.c_long),
    "ImageStreamIO_semflush": ([_IMAGE_P, ctypes.c_long], ctypes.c_long),
    "ImageStreamIO_filename": ([ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p],
                               ctypes.c_int),
}


class StreamError(RuntimeError):
    """An ImageStreamIO call failed, or a stream is not what the writer expects."""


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


def stream_filename(library: ctypes.CDLL, name: str) -> str:
    """Shared-memory file of stream name, honouring MILK_SHM_DIR."""
    buffer = ctypes.create_string_buffer(FILENAME_LENGTH)
    _check(library.ImageStreamIO_filename(buffer, FILENAME_LENGTH, name.encode()),
           f"build the file name of stream {name}")
    return buffer.value.decode()


def read_metadata(library: ctypes.CDLL, name: str) -> ImageMetadata | None:
    """Return a copy of stream name's metadata, or None if there is no such stream.

    Reads the start of the stream file rather than opening the stream, so it also works for
    a stream on a GPU, which a library built without CUDA cannot open.
    :raises StreamError: if the file is too short to be a stream
    """
    path = pathlib.Path(stream_filename(library, name))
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


def _check(code: int, action: str) -> None:
    if code != SUCCESS:
        raise StreamError(f"could not {action}: ImageStreamIO error {code} "
                          f"({ERROR_NAMES.get(code, 'unknown')})")


@dataclass(frozen=True)
class Keyword:
    """One stream keyword to write: name, value, and a comment for readers."""

    name: str
    value: int | float | str
    comment: str = ""


class ImageStream:
    """A uint16 2-D stream that this process writes frames and keywords into."""

    def __init__(self, library: ctypes.CDLL, image: Image) -> None:
        self._library = library
        self._image = image

    @classmethod
    def create(cls, library: ctypes.CDLL, name: str,  # pylint: disable=too-many-arguments
               shape: tuple[int, int], keyword_count: int, *,
               location: int = CPU) -> ImageStream:
        """Create stream name for frames of shape (height, width).

        A CPU stream replaces any stream of that name; a GPU stream needs the name to be free.
        :param location: CPU, or the index of the GPU that holds the frame buffer
        :raises StreamError: if the library refuses, or cannot place the buffer on a GPU
        """
        height, width = shape
        image = Image()
        size = (ctypes.c_uint32 * NAXIS)(width, height)
        _check(library.ImageStreamIO_createIm_gpu(ctypes.byref(image), name.encode(), NAXIS,
                                                  size, UINT16, location, SHARED,
                                                  SEMAPHORE_COUNT, keyword_count, MATH_DATA,
                                                  NO_CIRCULAR_BUFFER),
               f"create stream {name}")
        stream = cls._checked(library, image)
        # Without USE_CUDA the library reports success but allocates no GPU buffer
        if location != CPU and not image.array:
            stream.destroy()
            raise StreamError(f"could not create stream {name} on GPU {location}: "
                              "libImageStreamIO was built without CUDA (USE_CUDA=OFF)")
        return stream

    @classmethod
    def open(cls, library: ctypes.CDLL, name: str) -> ImageStream:
        """Attach to existing stream name.

        :raises StreamError: if it does not exist or cannot be read
        """
        image = Image()
        _check(library.ImageStreamIO_openIm(ctypes.byref(image), name.encode()),
               f"open stream {name}")
        return cls._checked(library, image)

    @classmethod
    def _checked(cls, library: ctypes.CDLL, image: Image) -> ImageStream:
        """Wrap image, refusing a stream laid out by another ImageStreamIO version."""
        stream = cls(library, image)
        name = stream.name
        version = struct_version(stream._metadata)
        if version != STRUCT_VERSION:
            stream.close()
            raise StreamError(f"stream {name} has struct version {version!r}; this binding "
                              f"mirrors {STRUCT_VERSION}")
        return stream

    @property
    def name(self) -> str:
        """Stream name."""
        return bytes(self._metadata.name).split(b"\0", 1)[0].decode()

    @property
    def shape(self) -> tuple[int, int]:
        """Frame shape as (height, width), as numpy orders it."""
        metadata = self._metadata
        return int(metadata.size[1]), int(metadata.size[0])

    @property
    def datatype(self) -> int:
        """ImageStreamIO datatype code; UINT16 for streams this module creates."""
        return int(self._metadata.datatype)

    @property
    def naxis(self) -> int:
        """Number of axes."""
        return int(self._metadata.naxis)

    @property
    def location(self) -> int:
        """CPU, or the index of the GPU holding the frame buffer."""
        return int(self._metadata.location)

    @property
    def keyword_count(self) -> int:
        """Number of keyword slots."""
        return int(self._metadata.NBkw)

    @property
    def frame_count(self) -> int:
        """Frames written since the stream was created (cnt0)."""
        return int(self._metadata.cnt0)

    @property
    def writer_pid(self) -> int:
        """PID of the process that created the stream."""
        return int(self._metadata.creatorPID)

    @property
    def _metadata(self) -> ImageMetadata:
        if not self._image.md:
            raise StreamError("stream is closed")
        metadata: ImageMetadata = self._image.md.contents
        return metadata

    def write(self, frame: np.ndarray) -> None:
        """Copy frame into the stream and wake its readers.

        :raises StreamError: if frame is not a uint16 array of the stream's shape, or the
            stream is on a GPU
        """
        self._require_cpu("write frames into")
        if frame.dtype != np.uint16 or frame.shape != self.shape:
            raise StreamError(f"frame is {frame.dtype} {frame.shape}; stream "
                              f"{self.name} takes uint16 {self.shape}")
        data = np.ascontiguousarray(frame)
        self._metadata.write = 1
        ctypes.memmove(self._image.array, data.ctypes.data, data.nbytes)
        self._library.ImageStreamIO_UpdateIm(ctypes.byref(self._image))

    def read(self) -> np.ndarray:
        """Return a copy of the frame currently in the stream.

        :raises StreamError: if the stream is on a GPU
        """
        self._require_cpu("read frames from")
        height, width = self.shape
        pointer = ctypes.cast(self._image.array, ctypes.POINTER(ctypes.c_uint16))
        return np.ctypeslib.as_array(pointer, shape=(height, width)).copy()

    def keywords(self) -> list[Keyword]:
        """Return the keywords written so far, in slot order; unused slots are left out."""
        found = []
        for slot in range(self.keyword_count):
            keyword = _read_keyword(self._image.kw[slot])
            if keyword is not None:
                found.append(keyword)
        return found

    def _require_cpu(self, action: str) -> None:
        if self.location != CPU:
            raise StreamError(f"cannot {action} stream {self.name} on GPU {self.location} "
                              "from this process: that takes CUDA and the system C++ runtime, "
                              "which break libnuvu")

    def write_keywords(self, keywords: list[Keyword]) -> None:
        """Write keywords into the first slots of the keyword table, in order.

        :raises StreamError: if there are more keywords than slots, or a name is too long
        """
        if len(keywords) > self.keyword_count:
            raise StreamError(f"{len(keywords)} keywords do not fit in the "
                              f"{self.keyword_count} slots of stream {self.name}")
        for slot, keyword in enumerate(keywords):
            _fill_keyword(self._image.kw[slot], keyword)

    def flush(self) -> None:
        """Reset every semaphore of the stream, so readers do not wake for frames not written."""
        self._library.ImageStreamIO_semflush(ctypes.byref(self._image), ALL_SEMAPHORES)

    def close(self) -> None:
        """Detach from the stream, leaving it in shared memory for other processes."""
        if self._image.md:
            _check(self._library.ImageStreamIO_closeIm(ctypes.byref(self._image)),
                   "close the stream")
            self._image.md = None

    def destroy(self) -> None:
        """Remove the stream and its semaphores from the system."""
        if self._image.md:
            _check(self._library.ImageStreamIO_destroyIm(ctypes.byref(self._image)),
                   "destroy the stream")
            self._image.md = None


def _read_keyword(slot: ImageKeyword) -> Keyword | None:
    """Return the keyword in a slot, or None when the slot is unused."""
    name = slot.name.decode()
    comment = slot.comment.decode()
    match slot.type.decode():
        case KeywordType.INTEGER:
            return Keyword(name, int(slot.value.numl), comment)
        case KeywordType.FLOAT:
            return Keyword(name, float(slot.value.numf), comment)
        case KeywordType.STRING:
            return Keyword(name, slot.value.valstr.decode(), comment)
    return None


def _fill_keyword(slot: ImageKeyword, keyword: Keyword) -> None:
    """Write keyword into a keyword table slot."""
    name = keyword.name.encode()
    if len(name) >= KEYWORD_NAME_LENGTH:
        raise StreamError(f"keyword name {keyword.name!r} is longer than "
                          f"{KEYWORD_NAME_LENGTH - 1} characters")
    slot.name = name
    slot.comment = keyword.comment.encode()[:KEYWORD_COMMENT_LENGTH - 1]
    match keyword.value:
        case bool() | int():
            slot.type = KeywordType.INTEGER.encode()
            slot.value.numl = int(keyword.value)
        case float():
            slot.type = KeywordType.FLOAT.encode()
            slot.value.numf = keyword.value
        case str():
            slot.type = KeywordType.STRING.encode()
            slot.value.valstr = keyword.value.encode()[:KEYWORD_NAME_LENGTH - 1]
    slot.cnt += 1
