"""Tests for the ImageStreamIO binding.

The layout tests always run; the stream tests skip where libImageStreamIO is not installed.
"""
# pylint: disable=redefined-outer-name
import ctypes
import os
import pathlib
from collections.abc import Iterator

import image_stream
import numpy as np
import pytest
from image_stream import (
    CPU,
    STRUCT_VERSION,
    Image,
    ImageKeyword,
    ImageMetadata,
    ImageStream,
    Keyword,
    StreamError,
    read_metadata,
    stream_filename,
)

SHAPE = (4, 6)


@pytest.mark.parametrize("struct, size, offsets", [
    (ImageKeyword, 128, {"name": 0, "type": 16, "value": 24, "cnt": 40, "comment": 48}),
    (Image, 248, {"md": 120, "array": 128, "semptr": 136, "kw": 144, "CBimdata": 240}),
    (ImageMetadata, None, {"size": 116, "cnt0": 264, "write": 288, "NBkw": 290}),
])
def test_layout_matches_headers(struct: type[ctypes.Structure], size: int | None,
                                offsets: dict[str, int]) -> None:
    """Sizes and offsets match a probe compiled against the milk-1.03.00 headers."""
    if size is not None:
        assert ctypes.sizeof(struct) == size
    assert {name: getattr(struct, name).offset for name in offsets} == offsets


@pytest.fixture
def library(milk_library: ctypes.CDLL) -> ctypes.CDLL:
    """libImageStreamIO, with streams in the session's temporary directory."""
    return milk_library


@pytest.fixture
def stream(library: ctypes.CDLL, request: pytest.FixtureRequest) -> Iterator[ImageStream]:
    """A fresh stream named after the test, destroyed afterwards."""
    created = ImageStream.create(library, f"t{abs(hash(request.node.name)) % 10**9}", SHAPE,
                                 keyword_count=4)
    yield created
    created.destroy()


def test_create(library: ctypes.CDLL, stream: ImageStream) -> None:
    """A created stream is a 2-D uint16 file in MILK_SHM_DIR with its keyword slots."""
    assert pathlib.Path(stream_filename(library, stream.name)).is_file()
    assert (stream.shape, stream.naxis, stream.keyword_count) == (SHAPE, 2, 4)
    assert stream.frame_count == 0
    assert stream.writer_pid == os.getpid()
    assert stream.location == CPU


def test_write_reaches_a_reader(library: ctypes.CDLL, stream: ImageStream) -> None:
    """A frame written by one handle is read by another, with the counter advanced."""
    frame = np.arange(SHAPE[0] * SHAPE[1], dtype=np.uint16).reshape(SHAPE)
    stream.write(frame)
    reader = ImageStream.open(library, stream.name)
    try:
        assert reader.frame_count == 1
        np.testing.assert_array_equal(reader.read(), frame)
    finally:
        reader.close()


@pytest.mark.parametrize("frame", [np.zeros((6, 4), dtype=np.uint16),
                                   np.zeros(SHAPE, dtype=np.float32)])
def test_write_refuses_wrong_frame(stream: ImageStream, frame: np.ndarray) -> None:
    """A frame of the wrong shape or type is refused before anything is copied."""
    with pytest.raises(StreamError, match="takes uint16"):
        stream.write(frame)
    assert stream.frame_count == 0


def test_keywords_round_trip(library: ctypes.CDLL, stream: ImageStream) -> None:
    """Integer, float and string keywords read back from another handle."""
    written = [Keyword("EMGAIN", 10, "calibrated EM gain"),
               Keyword("EXPTIME", 0.5, "exposure time, ms"),
               Keyword("CAMERA", "SN06283454")]
    stream.write_keywords(written)
    reader = ImageStream.open(library, stream.name)
    try:
        assert reader.keywords() == written
    finally:
        reader.close()


def test_keywords_refused(stream: ImageStream) -> None:
    """Too many keywords, or a name over 15 characters, is refused."""
    with pytest.raises(StreamError, match="do not fit"):
        stream.write_keywords([Keyword(f"K{n}", n) for n in range(5)])
    with pytest.raises(StreamError, match="longer than 15"):
        stream.write_keywords([Keyword("A" * 16, 1)])


def test_flush_and_destroy(library: ctypes.CDLL) -> None:
    """Flush works on a live stream; destroy removes it, so opening it fails."""
    created = ImageStream.create(library, "tflushdestroy", SHAPE, keyword_count=1)
    created.flush()
    path = pathlib.Path(stream_filename(library, "tflushdestroy"))
    created.destroy()
    assert not path.exists()
    with pytest.raises(StreamError, match="open stream"):
        ImageStream.open(library, "tflushdestroy")


def test_library_refuses_other_version(library: ctypes.CDLL, stream: ImageStream) -> None:
    """The library itself refuses to open a stream made by another ImageStreamIO version."""
    stream._metadata.version = b"1.99"  # pylint: disable=protected-access
    with pytest.raises(StreamError, match="version mismatch"):
        ImageStream.open(library, stream.name)
    stream._metadata.version = STRUCT_VERSION.encode()  # pylint: disable=protected-access


def test_binding_refuses_other_library_version(library: ctypes.CDLL, stream: ImageStream,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """A library of another version opens its own streams, but this binding refuses them."""
    monkeypatch.setattr(image_stream, "STRUCT_VERSION", "9.99")
    with pytest.raises(StreamError, match="this binding mirrors 9.99"):
        ImageStream.open(library, stream.name)


def test_gpu_stream_without_cuda_refused(library: ctypes.CDLL, milk_library_path: str) -> None:
    """A GPU stream from a library built without CUDA is refused and leaves nothing behind."""
    if b"cudaMalloc" in pathlib.Path(milk_library_path).read_bytes():
        pytest.skip("this libImageStreamIO has CUDA")
    path = pathlib.Path(stream_filename(library, "tgpunocuda"))
    with pytest.raises(StreamError, match="built without CUDA"):
        ImageStream.create(library, "tgpunocuda", SHAPE, keyword_count=1, location=0)
    assert not path.exists()


def test_gpu_frames_refused_in_this_process(stream: ImageStream) -> None:
    """Frames of a GPU stream are never copied here, as CUDA would break libnuvu."""
    stream._metadata.location = 0  # pylint: disable=protected-access
    try:
        with pytest.raises(StreamError, match="on GPU 0"):
            stream.write(np.zeros(SHAPE, dtype=np.uint16))
        with pytest.raises(StreamError, match="on GPU 0"):
            stream.read()
        stream.write_keywords([Keyword("EMGAIN", 1)])
    finally:
        stream._metadata.location = CPU  # pylint: disable=protected-access


def test_read_metadata_without_opening(library: ctypes.CDLL, stream: ImageStream) -> None:
    """Metadata reads from the file, also for a GPU stream, and is None for a missing one."""
    stream._metadata.location = 0  # pylint: disable=protected-access
    try:
        metadata = read_metadata(library, stream.name)
    finally:
        stream._metadata.location = CPU  # pylint: disable=protected-access
    assert metadata is not None
    assert (metadata.location, metadata.size[0], metadata.size[1]) == (0, SHAPE[1], SHAPE[0])
    assert metadata.creatorPID == os.getpid()
    assert read_metadata(library, "tmissing") is None
