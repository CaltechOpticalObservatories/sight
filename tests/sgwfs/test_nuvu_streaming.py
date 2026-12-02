"""Tests for streaming from the Nuvu daemon: the SDK source, the grabber placeholder, and
settings that change while streaming. Run against the fake SDK and libImageStreamIO."""
import ctypes
import time
from collections.abc import Callable
from typing import Any

import pytest
from fake_sdk import FakeSdk
from image_stream import ImageStream
from keyword_client import get, put
from libby.keyword import Keyword

Started = tuple[Any, dict[str, Keyword]]
WAIT_S = 5.0
POLL_S = 0.01
FRAMES = 5
uses_library = pytest.mark.usefixtures("milk_library")


def _wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + WAIT_S
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(POLL_S)


def _stream(kws: dict[str, Keyword]) -> None:
    assert put(kws["isstreaming"], True)["ok"]
    _wait_for(lambda: get(kws["framecount"]) >= FRAMES)


def _refuse(_self: FakeSdk, _cam: Any, _value: Any) -> int:
    return 1


@uses_library
def test_streaming_fills_stream(started: Started, milk_library: ctypes.CDLL,
                                fake_sdk: FakeSdk) -> None:
    """Streaming writes camera frames to the stream until stopped."""
    daemon, kws = started
    _stream(kws)
    assert get(kws["isacquiring"]) is True
    reader = ImageStream.open(milk_library, daemon.get_config("frames.stream"))
    try:
        assert reader.frame_count >= FRAMES
    finally:
        reader.close()
    assert get(kws["framerate"]) > 0
    assert put(kws["isstreaming"], False)["ok"]
    assert get(kws["isstreaming"]) is False
    assert fake_sdk.state["acquiring"] == 0


@uses_library
def test_setting_while_streaming_restarts(started: Started) -> None:
    """A setting the camera refuses while acquiring is applied by pausing streaming."""
    _, kws = started
    _stream(kws)
    assert put(kws["readoutmode"], 2)["ok"]
    assert get(kws["readoutmode"]) == 2
    assert get(kws["isstreaming"]) is True
    _wait_for(lambda: get(kws["framecount"]) >= FRAMES)


@uses_library
def test_size_change_while_streaming(started: Started) -> None:
    """New binning replaces the stream with one of the new size and streaming goes on."""
    _, kws = started
    _stream(kws)
    assert put(kws["binning"], "2,2")["ok"]
    assert get(kws["streamstatus"]).startswith("ok: 64x64")
    _wait_for(lambda: get(kws["framecount"]) >= FRAMES)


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
def test_stream_fixes_while_streaming(started: Started) -> None:
    """streamflush and streamrecreate pause streaming and restart it."""
    _, kws = started
    _stream(kws)
    for name in ("streamflush", "streamrecreate"):
        assert put(kws[name], True)["ok"], name
        assert get(kws["isstreaming"]) is True, name


@uses_library
def test_camera_stops_delivering(started: Started, fake_sdk: FakeSdk) -> None:
    """A camera that stops sending frames stops streaming, with the reason kept."""
    _, kws = started
    _stream(kws)
    fake_sdk.state["acquiring"] = 0
    _wait_for(lambda: get(kws["isstreaming"]) is False)
    assert "stopped delivering frames" in get(kws["streamingerror"])


@uses_library
def test_safe_and_stop_end_streaming(started: Started, fake_sdk: FakeSdk) -> None:
    """safe stops streaming before the rest of the safe state; on_stop does too."""
    daemon, kws = started
    _stream(kws)
    assert put(kws["safe"], True)["ok"]
    assert get(kws["isstreaming"]) is False
    _stream(kws)
    daemon.on_stop()
    assert get(kws["isstreaming"]) is False
    assert fake_sdk.state["acquiring"] == 0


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


def test_streaming_needs_connection(started: Started) -> None:
    """Streaming is refused while disconnected."""
    _, kws = started
    assert put(kws["isconnected"], False)["ok"]
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert "not connected" in reply["error"]


def test_streaming_needs_library(make_daemon: Callable[[dict[str, Any]], Any],
                                 nuvu_config: dict[str, Any]) -> None:
    """Without libImageStreamIO the SDK source cannot stream and says why."""
    nuvu_config["frames"]["library"] = "/nonexistent/libImageStreamIO.so"
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert "unavailable: cannot load" in reply["error"]


@pytest.mark.parametrize("source, outcome", [("grabber", "grabber"),
                                             ("bogus", "frames.source must be one of")])
def test_source_from_config(make_daemon: Callable[[dict[str, Any]], Any],
                            nuvu_config: dict[str, Any], source: str, outcome: str) -> None:
    """frames.source picks the starting source; an unknown one stops the daemon at start."""
    nuvu_config["frames"]["source"] = source
    daemon = make_daemon(nuvu_config)
    if source == "bogus":
        with pytest.raises(ValueError, match=outcome):
            daemon.on_start()
        return
    daemon.on_start()
    kws = {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}
    assert get(kws["framesource"]) == outcome
