"""Tests for the Nuvu daemon's frame stream, run against the fake SDK and libImageStreamIO."""
import ctypes
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from frame_stream import KEYWORD_SLOTS
from image_stream import CPU, ImageStream, read_metadata
from keyword_client import get, put
from libby.keyword import Keyword

Started = tuple[Any, dict[str, Keyword]]
FULL_FRAME = (128, 128)
uses_library = pytest.mark.usefixtures("milk_library")


def _stream_name(daemon: Any) -> str:
    return str(daemon.get_config("frames.stream"))


def _start(make_daemon: Callable[[dict[str, Any]], Any],
           config: dict[str, Any]) -> dict[str, Keyword]:
    daemon = make_daemon(config)
    daemon.on_start()
    return {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}


def _stream_keywords(library: ctypes.CDLL, name: str) -> dict[str, Any]:
    reader = ImageStream.open(library, name)
    try:
        return {keyword.name: keyword.value for keyword in reader.keywords()}
    finally:
        reader.close()


def _pose_as_gpu_writer(library: ctypes.CDLL, name: str, creator: int) -> ImageStream:
    """Create a stream that looks like the C writer's: on GPU 0, made by process creator."""
    stream = ImageStream.create(library, name, FULL_FRAME, KEYWORD_SLOTS)
    stream._metadata.location = 0  # pylint: disable=protected-access
    stream._metadata.creatorPID = creator  # pylint: disable=protected-access
    return stream


@uses_library
def test_start_creates_stream_with_settings(started: Started, milk_library: ctypes.CDLL) -> None:
    """Connecting creates the stream at the camera's size, with its settings as keywords."""
    daemon, kws = started
    assert get(kws["streamstatus"]).startswith("ok: 128x128 uint16 on CPU, 0 frames")
    keywords = _stream_keywords(milk_library, _stream_name(daemon))
    assert (keywords["SERIAL"], keywords["READMODE"], keywords["BINNING"]) == (
        "SN06283454", 1, "1,1")
    assert keywords["CCDTEMP"] == 22.0


@uses_library
def test_setting_updates_stream_keywords(started: Started, milk_library: ctypes.CDLL) -> None:
    """A setting that takes effect is written into the stream's keywords."""
    daemon, kws = started
    assert put(kws["exposuretime"], 10.0)["ok"]
    assert _stream_keywords(milk_library, _stream_name(daemon))["EXPTIME"] == 10.0


@uses_library
def test_binning_change_replaces_stream(started: Started, milk_library: ctypes.CDLL) -> None:
    """A new frame size replaces the stream, so readers re-attach to the new size."""
    daemon, kws = started
    before = read_metadata(milk_library, _stream_name(daemon))
    assert put(kws["binning"], "2,2")["ok"]
    after = read_metadata(milk_library, _stream_name(daemon))
    assert before is not None and after is not None
    assert after.inode != before.inode
    assert get(kws["streamstatus"]).startswith("ok: 64x64")


@uses_library
def test_matching_stream_is_reused(make_daemon: Callable[[dict[str, Any]], Any],
                                   nuvu_config: dict[str, Any],
                                   milk_library: ctypes.CDLL) -> None:
    """A stream that already fits the camera is kept, so its readers stay attached."""
    existing = ImageStream.create(milk_library, nuvu_config["frames"]["stream"], FULL_FRAME,
                                  KEYWORD_SLOTS)
    existing.write(np.zeros(FULL_FRAME, dtype=np.uint16))
    existing.close()
    kws = _start(make_daemon, nuvu_config)
    assert get(kws["streamstatus"]).startswith("ok: 128x128 uint16 on CPU, 1 frames")


@uses_library
def test_incompatible_stream_is_replaced(make_daemon: Callable[[dict[str, Any]], Any],
                                         nuvu_config: dict[str, Any],
                                         milk_library: ctypes.CDLL) -> None:
    """A stream of the wrong size is replaced by one that fits."""
    ImageStream.create(milk_library, nuvu_config["frames"]["stream"], (10, 10),
                       KEYWORD_SLOTS).close()
    kws = _start(make_daemon, nuvu_config)
    assert get(kws["streamstatus"]).startswith("ok: 128x128 uint16 on CPU, 0 frames")


@uses_library
def test_flush_and_recreate(started: Started, milk_library: ctypes.CDLL) -> None:
    """streamflush keeps the stream; streamrecreate starts it afresh with its keywords."""
    daemon, kws = started
    writer = ImageStream.open(milk_library, _stream_name(daemon))
    writer.write(np.zeros(FULL_FRAME, dtype=np.uint16))
    writer.close()
    assert put(kws["streamflush"], True)["ok"]
    assert ", 1 frames" in get(kws["streamstatus"])
    assert put(kws["streamrecreate"], True)["ok"]
    assert ", 0 frames" in get(kws["streamstatus"])
    assert _stream_keywords(milk_library, _stream_name(daemon))["READMODE"] == 1


@uses_library
def test_running_gpu_writer_is_left_alone(make_daemon: Callable[[dict[str, Any]], Any],
                                          nuvu_config: dict[str, Any],
                                          milk_library: ctypes.CDLL) -> None:
    """A GPU stream whose writer runs is reported, never replaced or opened."""
    name = nuvu_config["frames"]["stream"]
    writer = _pose_as_gpu_writer(milk_library, name, os.getpid())
    try:
        kws = _start(make_daemon, nuvu_config)
        assert get(kws["streamstatus"]) == (
            f"incompatible: on GPU 0, created by pid {os.getpid()}")
        reply = put(kws["streamrecreate"], True)
        assert not reply["ok"]
        assert "belongs to running process" in reply["error"]
    finally:
        writer._metadata.location = CPU  # pylint: disable=protected-access
        writer.destroy()


@uses_library
def test_stale_gpu_stream_is_replaced(make_daemon: Callable[[dict[str, Any]], Any],
                                      nuvu_config: dict[str, Any],
                                      milk_library: ctypes.CDLL) -> None:
    """A GPU stream left by a writer that has exited is replaced by the daemon's."""
    exited = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                            capture_output=True, text=True, check=True)
    _pose_as_gpu_writer(milk_library, nuvu_config["frames"]["stream"],
                        int(exited.stdout)).close()
    kws = _start(make_daemon, nuvu_config)
    assert get(kws["streamstatus"]).startswith("ok: 128x128 uint16 on CPU, 0 frames")


@uses_library
def test_disconnected(started: Started) -> None:
    """Disconnected, the stream is still described but cannot be recreated."""
    _, kws = started
    assert put(kws["isconnected"], False)["ok"]
    assert get(kws["streamstatus"]).startswith("ok: 128x128")
    reply = put(kws["streamrecreate"], True)
    assert not reply["ok"]
    assert "not connected" in reply["error"]


@uses_library
def test_stop_leaves_stream(started: Started, milk_library: ctypes.CDLL) -> None:
    """on_stop detaches from the stream and leaves it for its readers."""
    daemon, _ = started
    daemon.on_stop()
    assert read_metadata(milk_library, _stream_name(daemon)) is not None


def test_missing_library_keeps_camera(make_daemon: Callable[[dict[str, Any]], Any],
                                      nuvu_config: dict[str, Any]) -> None:
    """Without libImageStreamIO the camera still runs and the stream keywords say why."""
    nuvu_config["frames"]["library"] = "/nonexistent/libImageStreamIO.so"
    kws = _start(make_daemon, nuvu_config)
    assert get(kws["isconnected"]) is True
    assert get(kws["streamstatus"]).startswith("unavailable: cannot load")
    reply = put(kws["streamflush"], True)
    assert not reply["ok"]
    assert "unavailable" in reply["error"]


@pytest.mark.parametrize("frames, error, match", [
    ({"bogus": 1}, ValueError, "unknown key frames.bogus"),
    ({"stream": ""}, TypeError, "frames.stream must be a non-empty string"),
])
def test_bad_frames_config_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                       nuvu_config: dict[str, Any], frames: dict[str, Any],
                                       error: type[Exception], match: str) -> None:
    """A bad frames section stops the daemon at start."""
    nuvu_config["frames"].update(frames)
    with pytest.raises(error, match=match):
        make_daemon(nuvu_config).on_start()
