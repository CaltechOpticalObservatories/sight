"""Tests for the Nuvu daemon's frame stream and the sources that fill it.

Run against the fake SDK and libImageStreamIO; tests that need the library skip without it.
"""
import ctypes
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from fake_sdk import FakeSdk
from image_stream import CPU, ImageStream, read_metadata
from keyword_client import Started, get, keywords, put, wait_for
from libby.keyword import Keyword
from nuvu_frames import KEYWORD_SLOTS

FULL_FRAME = (128, 128)
FRAMES = 5
uses_library = pytest.mark.usefixtures("milk_library")


def _stream_name(daemon: Any) -> str:
    return str(daemon.get_config("frames.stream"))


def _start(make_daemon: Callable[[dict[str, Any]], Any],
           config: dict[str, Any]) -> dict[str, Keyword]:
    daemon = make_daemon(config)
    daemon.on_start()
    return keywords(daemon)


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


def _stream(kws: dict[str, Keyword]) -> None:
    assert put(kws["isstreaming"], True)["ok"]
    wait_for(lambda: get(kws["framecount"]) >= FRAMES, f"{FRAMES} frames")


def _refuse(_self: FakeSdk, _cam: Any, _value: Any) -> int:
    return 1


@uses_library
def test_start_creates_stream_with_settings(started: Started, milk_library: ctypes.CDLL) -> None:
    """Connecting creates the stream at the camera's size, with its settings as keywords."""
    daemon, kws = started
    assert get(kws["streamstatus"]).startswith("ok: 128x128 uint16 on CPU, 0 frames")
    stream_keywords = _stream_keywords(milk_library, _stream_name(daemon))
    assert (stream_keywords["SERIAL"], stream_keywords["READMODE"],
            stream_keywords["BINNING"]) == ("SN06283454", 1, "1,1")
    assert stream_keywords["CCDTEMP"] == 22.0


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
    """Disconnected, the stream is still described but cannot be recreated or streamed to."""
    _, kws = started
    assert put(kws["isconnected"], False)["ok"]
    assert get(kws["streamstatus"]).startswith("ok: 128x128")
    for name in ("streamrecreate", "isstreaming"):
        reply = put(kws[name], True)
        assert not reply["ok"], name
        assert "not connected" in reply["error"], name


@uses_library
def test_streaming_fills_stream(started: Started, milk_library: ctypes.CDLL,
                                fake_sdk: FakeSdk) -> None:
    """Streaming writes camera frames to the stream until stopped."""
    daemon, kws = started
    _stream(kws)
    assert get(kws["isacquiring"]) is True
    reader = ImageStream.open(milk_library, _stream_name(daemon))
    try:
        assert reader.frame_count >= FRAMES
    finally:
        reader.close()
    assert get(kws["framerate"]) > 0
    assert put(kws["isstreaming"], False)["ok"]
    assert get(kws["isstreaming"]) is False
    assert fake_sdk.state["acquiring"] == 0


@uses_library
def test_settings_while_streaming(started: Started) -> None:
    """Settings, a new size and stream fixes pause streaming and restart it."""
    _, kws = started
    _stream(kws)
    for name, value in (("readoutmode", 2), ("binning", "2,2"), ("streamflush", True),
                        ("streamrecreate", True)):
        assert put(kws[name], value)["ok"], name
        assert get(kws["isstreaming"]) is True, name
    assert get(kws["readoutmode"]) == 2
    assert get(kws["streamstatus"]).startswith("ok: 64x64")
    wait_for(lambda: get(kws["framecount"]) >= FRAMES, f"{FRAMES} frames")


@uses_library
def test_refused_setting_stops_streaming(started: Started) -> None:
    """A setting the camera refuses leaves streaming stopped and says why."""
    _, kws = started
    _stream(kws)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FakeSdk, "_ncCamSetExposureTime", _refuse)
        reply = put(kws["exposuretime"], 5.0)
    assert not reply["ok"]
    assert "accept exposure time" in reply["error"]
    assert get(kws["isstreaming"]) is False


@uses_library
def test_camera_stops_delivering(started: Started, fake_sdk: FakeSdk) -> None:
    """A camera that stops sending frames stops streaming, with the reason kept."""
    _, kws = started
    _stream(kws)
    fake_sdk.state["acquiring"] = 0
    wait_for(lambda: get(kws["isstreaming"]) is False, "streaming to stop")
    assert "stopped delivering frames" in get(kws["streamingerror"])


@uses_library
def test_safe_and_stop_end_streaming(started: Started, milk_library: ctypes.CDLL,
                                     fake_sdk: FakeSdk) -> None:
    """safe stops streaming; on_stop does too and leaves the stream for its readers."""
    daemon, kws = started
    _stream(kws)
    assert put(kws["safe"], True)["ok"]
    assert get(kws["isstreaming"]) is False
    _stream(kws)
    daemon.on_stop()
    assert get(kws["isstreaming"]) is False
    assert fake_sdk.state["acquiring"] == 0
    assert read_metadata(milk_library, _stream_name(daemon)) is not None


@uses_library
def test_grabber_placeholder(started: Started) -> None:
    """The grabber can be chosen but not started; switching to it stops streaming."""
    _, kws = started
    _stream(kws)
    reply = put(kws["framesource"], "grabber")
    assert not reply["ok"]
    assert "C frame writer not available yet" in reply["error"]
    assert (get(kws["framesource"]), get(kws["isstreaming"])) == ("grabber", False)
    assert put(kws["framesource"], "sdk")["ok"]
    assert not put(kws["framesource"], "camera")["ok"]


def test_missing_library_keeps_camera(make_daemon: Callable[[dict[str, Any]], Any],
                                      nuvu_config: dict[str, Any]) -> None:
    """Without libImageStreamIO the camera still runs and the stream keywords say why."""
    nuvu_config["frames"]["library"] = "/nonexistent/libImageStreamIO.so"
    kws = _start(make_daemon, nuvu_config)
    assert get(kws["isconnected"]) is True
    assert get(kws["streamstatus"]).startswith("unavailable: cannot load")
    for name in ("streamflush", "isstreaming"):
        reply = put(kws[name], True)
        assert not reply["ok"], name
        assert "unavailable" in reply["error"], name


def test_source_from_config(make_daemon: Callable[[dict[str, Any]], Any],
                            nuvu_config: dict[str, Any]) -> None:
    """frames.source picks the starting source."""
    nuvu_config["frames"]["source"] = "grabber"
    assert get(_start(make_daemon, nuvu_config)["framesource"]) == "grabber"


@pytest.mark.parametrize("frames, error, match", [
    ({"bogus": 1}, ValueError, "unknown key frames.bogus"),
    ({"stream": ""}, TypeError, "frames.stream must be a non-empty string"),
    ({"source": "bogus"}, ValueError, "frames.source: expected one of sdk, grabber"),
])
def test_bad_frames_config_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                       nuvu_config: dict[str, Any], frames: dict[str, Any],
                                       error: type[Exception], match: str) -> None:
    """A bad frames section stops the daemon at start."""
    nuvu_config["frames"].update(frames)
    with pytest.raises(error, match=match):
        make_daemon(nuvu_config).on_start()
