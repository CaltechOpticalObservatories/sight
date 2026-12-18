"""Tests for the ImageStreamIO binding.

The layout test always runs; the stream tests skip where libImageStreamIO is not installed.
"""
# pylint: disable=redefined-outer-name
import ctypes
import os
import pathlib

import image_stream
import pytest
from image_stream import (
    CPU,
    FALLBACK_DIRECTORY,
    NAXIS,
    SHM_DIR_ENV,
    STRUCT_VERSION,
    UINT16,
    ImageMetadata,
    StreamError,
    read_metadata,
    remove_stream,
    stream_directory,
    stream_filename,
    struct_version,
)
from stream_maker import create_stream

SHAPE = (4, 6)


def test_metadata_layout_matches_headers() -> None:
    """Offsets match a probe compiled against the milk-1.03.00 headers."""
    offsets = {"size": 116, "cnt0": 264, "write": 288, "NBkw": 290}
    assert {name: getattr(ImageMetadata, name).offset for name in offsets} == offsets


def test_stream_directory_falls_back_as_the_library_does(tmp_path: pathlib.Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """MILK_SHM_DIR if it exists, then /milk/shm, then /tmp."""
    override = tmp_path / "override"
    shared = tmp_path / "shared"
    monkeypatch.setenv(SHM_DIR_ENV, str(override))
    monkeypatch.setattr(image_stream, "SHARED_MEMORY_DIRECTORY", shared)
    assert stream_directory() == FALLBACK_DIRECTORY
    shared.mkdir()
    assert stream_directory() == shared
    override.mkdir()
    assert stream_directory() == override


@pytest.fixture
def library(milk_library: ctypes.CDLL) -> ctypes.CDLL:
    """libImageStreamIO, with streams in the session's temporary directory."""
    return milk_library


@pytest.fixture
def name(request: pytest.FixtureRequest) -> str:
    """A stream name of the test's own."""
    return f"t{abs(hash(request.node.name)) % 10**9}"


def test_read_metadata(library: ctypes.CDLL, name: str) -> None:
    """Metadata reads from the stream file, and is None for a missing stream."""
    assert read_metadata(library, name) is None
    create_stream(library, name, SHAPE)
    metadata = read_metadata(library, name)
    assert metadata is not None
    assert struct_version(metadata) == STRUCT_VERSION
    assert (metadata.location, metadata.naxis, metadata.datatype) == (CPU, NAXIS, UINT16)
    assert (metadata.size[0], metadata.size[1]) == (SHAPE[1], SHAPE[0])
    assert metadata.creatorPID == os.getpid()


def test_short_file_is_not_a_stream(library: ctypes.CDLL, name: str) -> None:
    """A file too short for the metadata is refused rather than read as zeros."""
    stream_filename(library, name).write_bytes(b"\0" * 8)
    with pytest.raises(StreamError, match="too short"):
        read_metadata(library, name)


def test_remove_stream(library: ctypes.CDLL, name: str) -> None:
    """Removing deletes the file, which holds the semaphores; a missing stream is reported."""
    create_stream(library, name, SHAPE)
    assert remove_stream(library, name)
    assert not stream_filename(library, name).exists()
    assert not remove_stream(library, name)


def test_remove_broken_stream(library: ctypes.CDLL, name: str) -> None:
    """A file the library could not open as a stream is removed too."""
    stream_filename(library, name).write_bytes(b"\0" * 8)
    assert remove_stream(library, name)
    assert not stream_filename(library, name).exists()
