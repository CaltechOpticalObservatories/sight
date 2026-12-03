"""Tests for the Nuvu daemon's frame grabber control, with a fake edttake and the fake SDK.

The tests that look at the stream skip where libImageStreamIO is not installed (CI).
"""
# pylint: disable=redefined-outer-name
import ctypes
import os
import pathlib
from collections.abc import Callable
from typing import Any

import image_stream
import nuvu_grabber
import pytest
from fake_edttake import (
    EXIT_ENV,
    IGNORE_SIGINT_ENV,
    READY,
    SESSION,
    SHAPE_ENV,
    STOPPED,
    shape_text,
)
from fake_sdk import FRAME_SHAPE, FakeSdk
from image_stream import SHM_DIR_ENV, stream_filename
from keyword_client import Started, get, keywords, put, wait_for
from nuvu import NC_AUTO_CHANNEL, NC_AUTO_UNIT  # pylint: disable=no-name-in-module
from nuvu.sdk import GrabberUse
from nuvu_grabber import GrabberSettings, check_pixel_depth, edt_port, grabber_shape
from stream_maker import INT16, create_stream

HALF_FRAME = (FRAME_SHAPE[0] // 2, FRAME_SHAPE[1] // 2)
FAST_STOP_S = 0.2
FAILURE_CODE = 2


def _lines(log: pathlib.Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines()


def _runs(log: pathlib.Path) -> list[str]:
    """The argument lines of every grabber run so far."""
    return [line for line in _lines(log) if line.startswith("-s ")]


def _wait_ready(log: pathlib.Path, runs: int = 1) -> None:
    wait_for(lambda: _lines(log).count(READY) >= runs, f"grabber run {runs} ready")


def _stream_name(daemon: Any) -> str:
    return str(daemon.grabber.stream.name)


def test_settings() -> None:
    """Missing keys keep their defaults; the executable stays empty until edttake is built."""
    assert GrabberSettings.from_section({}) == GrabberSettings()
    assert GrabberSettings().executable == ""
    assert GrabberSettings.from_section({"stream": "s"}).stream == "s"


@pytest.mark.parametrize("section, error, match", [
    ([], TypeError, "grabber must be a mapping"),
    ({"source": "sdk"}, ValueError, "unknown key grabber.source"),
    ({"stream": ""}, TypeError, "grabber.stream must be a non-empty string"),
    ({"executable": 1}, TypeError, "grabber.executable must be"),
])
def test_settings_refused(section: Any, error: type[Exception], match: str) -> None:
    """A section that is not a mapping, an unknown key or a wrong value is refused."""
    with pytest.raises(error, match=match):
        GrabberSettings.from_section(section)


def test_bad_grabber_config_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                        nuvu_config: dict[str, Any]) -> None:
    """A bad grabber section stops the daemon at start."""
    nuvu_config["grabber"]["source"] = "sdk"
    with pytest.raises(ValueError, match="unknown key grabber.source"):
        make_daemon(nuvu_config).on_start()


def test_grabber_shape_and_port() -> None:
    """The SDK's buffer width is in bytes; only an EDT board and channel go to edttake."""
    assert grabber_shape((256, 130)) == (130, 128)
    assert edt_port(0, 1) == (0, 1)
    for unit, channel in ((NC_AUTO_UNIT, 0), (0, NC_AUTO_CHANNEL)):
        with pytest.raises(RuntimeError, match="not an EDT board"):
            edt_port(unit, channel)


def test_pixel_depth_fits_two_bytes() -> None:
    """Any depth that fills edttake's 2-byte pixels passes; 8 bits or more than 16 does not."""
    for bits in (9, 14, 16):
        check_pixel_depth(bits)
    for bits in (8, 18):
        with pytest.raises(RuntimeError, match=f"{bits}-bit pixels"):
            check_pixel_depth(bits)


@pytest.mark.usefixtures("started")
def test_connect_sets_serial_only(fake_sdk: FakeSdk) -> None:
    """Connecting leaves the images to the grabber."""
    assert fake_sdk.state["grabber_use"] == GrabberUse.SERIAL_ONLY


def test_streaming_runs_grabber_and_camera(started: Started, fake_sdk: FakeSdk,
                                           grabber_log: pathlib.Path) -> None:
    """Streaming starts edttake until SIGINT, then the camera; stopping ends both."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert _runs(grabber_log) == [f"-s {_stream_name(daemon)} -u 0 -c 0 -U -l 0"]
    assert fake_sdk.state["acquiring"] == 1
    assert get(kws["isstreaming"]) is True

    assert put(kws["isstreaming"], False)["ok"]
    assert _lines(grabber_log)[-1] == STOPPED
    assert fake_sdk.state["acquiring"] == 0
    assert get(kws["isstreaming"]) is False
    assert get(kws["streamingerror"]) == ""


def test_grabber_has_its_own_session(started: Started, grabber_log: pathlib.Path) -> None:
    """A terminal's Ctrl-C reaches only the daemon, which then stops edttake itself."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    sessions = [line for line in _lines(grabber_log) if line.startswith(SESSION)]
    assert sessions and sessions[0] != f"{SESSION} {os.getsid(0)}"


def test_streaming_refused_without_executable(make_daemon: Callable[[dict[str, Any]], Any],
                                              nuvu_config: dict[str, Any],
                                              fake_sdk: FakeSdk) -> None:
    """Until edttake is configured, streaming is refused and the camera does not start."""
    nuvu_config["grabber"]["executable"] = ""
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    reply = put(keywords(daemon)["isstreaming"], True)
    assert not reply["ok"]
    assert "grabber.executable is not set" in reply["error"]
    assert fake_sdk.state["acquiring"] == 0


def test_streaming_refused_into_tmp(make_daemon: Callable[[dict[str, Any]], Any],
                                    nuvu_config: dict[str, Any], fake_sdk: FakeSdk,
                                    grabber_log: pathlib.Path,
                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """Without MILK_SHM_DIR or /milk/shm the stream would land in the unit's private /tmp."""
    monkeypatch.setenv(SHM_DIR_ENV, str(grabber_log.parent / "missing"))
    monkeypatch.setattr(image_stream, "SHARED_MEMORY_DIRECTORY", grabber_log.parent / "unmounted")
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert get(kws["streamstatus"]).startswith("unavailable: streams would go to /tmp")
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert "restart the daemon" in reply["error"]
    assert fake_sdk.state["acquiring"] == 0
    assert not _runs(grabber_log)


def test_streaming_refused_for_8_bit_pixels(make_daemon: Callable[[dict[str, Any]], Any],
                                            nuvu_config: dict[str, Any],
                                            fake_sdk: FakeSdk) -> None:
    """Pixels edttake would misread refuse streaming before the camera or grabber starts."""
    fake_sdk.state["pixel_depth"] = 8
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert "8-bit pixels" in reply["error"]
    assert get(kws["isstreaming"]) is False
    assert fake_sdk.state["acquiring"] == 0


def test_streaming_refused_without_serial_only(make_daemon: Callable[[dict[str, Any]], Any],
                                               nuvu_config: dict[str, Any],
                                               fake_sdk: FakeSdk) -> None:
    """If the SDK stays in normal mode it would take the frames, so streaming is refused."""
    fake_sdk.serial_only_refused = True
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert get(kws["isconnected"]) is True
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert "serial-only" in reply["error"]
    assert get(kws["isstreaming"]) is False


def test_live_settings_keep_streaming(started: Started, grabber_log: pathlib.Path) -> None:
    """Exposure, waiting time and shutter change without restarting the grabber."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    for name, value in (("exposuretime", 5.0), ("waitingtime", 1.0), ("shutter", "close")):
        assert put(kws[name], value)["ok"], name
    assert len(_runs(grabber_log)) == 1
    assert get(kws["isstreaming"]) is True


@pytest.mark.usefixtures("milk_library")
def test_restart_reuses_a_stream_that_fits(started: Started, grabber_log: pathlib.Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """A setting that keeps the frame size reuses the stream; one that changes it does not."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert put(kws["analoggain"], 2)["ok"]
    _wait_ready(grabber_log, runs=2)
    assert _runs(grabber_log)[-1].endswith(" -R")

    monkeypatch.setenv(SHAPE_ENV, shape_text(HALF_FRAME))
    assert put(kws["binning"], "2,2")["ok"]
    _wait_ready(grabber_log, runs=3)
    assert not _runs(grabber_log)[-1].endswith(" -R")
    assert get(kws["streamstatus"]).startswith(f"ok: {HALF_FRAME[1]}x{HALF_FRAME[0]} uint16")
    assert get(kws["isstreaming"]) is True
    assert _stream_name(daemon) in _runs(grabber_log)[-1]


@pytest.mark.usefixtures("milk_library")
def test_grabber_failure_stops_camera_and_removes_stream(
        started: Started, fake_sdk: FakeSdk, milk_library: ctypes.CDLL,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A grabber that exits by itself is reported; the camera stops and the stream goes."""
    daemon, kws = started
    monkeypatch.setenv(EXIT_ENV, str(FAILURE_CODE))
    put(kws["isstreaming"], True)
    wait_for(lambda: f"code {FAILURE_CODE}" in get(kws["streamingerror"]), "grabber failure")
    wait_for(lambda: not stream_filename(milk_library, _stream_name(daemon)).exists(),
             "stream removed")
    wait_for(lambda: fake_sdk.state["acquiring"] == 0, "acquisition stopped")
    assert get(kws["isstreaming"]) is False


def test_grabber_that_ignores_sigint_is_killed(started: Started, grabber_log: pathlib.Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """A grabber still running after the SIGINT timeout is killed."""
    _, kws = started
    monkeypatch.setattr(nuvu_grabber, "STOP_TIMEOUT_S", FAST_STOP_S)
    monkeypatch.setenv(IGNORE_SIGINT_ENV, "1")
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert put(kws["isstreaming"], False)["ok"]
    assert get(kws["isstreaming"]) is False
    assert STOPPED not in _lines(grabber_log)


@pytest.mark.usefixtures("milk_library")
def test_streamcleanup(started: Started, grabber_log: pathlib.Path,
                       milk_library: ctypes.CDLL) -> None:
    """streamcleanup stops streaming and removes the stream; the next start makes a fresh one."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert put(kws["streamcleanup"], True)["ok"]
    assert get(kws["isstreaming"]) is False
    assert get(kws["streamstatus"]) == "missing"
    assert not stream_filename(milk_library, _stream_name(daemon)).exists()
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log, runs=2)
    assert not _runs(grabber_log)[-1].endswith(" -R")


@pytest.mark.usefixtures("milk_library")
def test_streamstatus(started: Started, milk_library: ctypes.CDLL) -> None:
    """streamstatus says whether the stream fits the camera's grabber buffer."""
    daemon, kws = started
    name = _stream_name(daemon)
    assert get(kws["streamstatus"]) == "missing"
    create_stream(milk_library, name, FRAME_SHAPE)
    assert get(kws["streamstatus"]) == (f"ok: {FRAME_SHAPE[1]}x{FRAME_SHAPE[0]} uint16, 0 frames, "
                                        f"written by pid {os.getpid()}")
    create_stream(milk_library, name, HALF_FRAME)
    assert get(kws["streamstatus"]).startswith("incompatible: 64x64, the camera gives 128x128")
    create_stream(milk_library, name, FRAME_SHAPE, datatype=INT16)
    assert get(kws["streamstatus"]) == "incompatible: not a 2-D uint16 stream"


def test_imageregion(started: Started, fake_sdk: FakeSdk) -> None:
    """imageregion says where the image sits in the grabber buffer and follows binning."""
    _, kws = started
    assert get(kws["imageregion"]) == "0,0,128,128"
    fake_sdk.state["image_offset"] = (0, 2)
    assert put(kws["binning"], "2,2")["ok"]
    assert get(kws["imageregion"]) == "0,2,64,64"


def test_stream_library_missing(make_daemon: Callable[[dict[str, Any]], Any],
                                nuvu_config: dict[str, Any], grabber_log: pathlib.Path) -> None:
    """Without the library the stream is unavailable, and every start makes a fresh one."""
    nuvu_config["grabber"]["library"] = "/nonexistent/libImageStreamIO.so"
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    try:
        assert get(kws["streamstatus"]).startswith("unavailable: cannot load")
        assert put(kws["isstreaming"], True)["ok"]
        _wait_ready(grabber_log)
        assert not _runs(grabber_log)[-1].endswith(" -R")
        reply = put(kws["streamcleanup"], True)
        assert not reply["ok"]
        assert "unavailable" in reply["error"]
    finally:
        daemon.grabber.stop()


def test_safe_stops_grabber(started: Started, fake_sdk: FakeSdk,
                            grabber_log: pathlib.Path) -> None:
    """safe stops the acquisition and the grabber."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert put(kws["safe"], True)["ok"]
    assert get(kws["isstreaming"]) is False
    assert fake_sdk.state["acquiring"] == 0
    assert _lines(grabber_log)[-1] == STOPPED


@pytest.mark.usefixtures("milk_library")
def test_stop_leaves_stream(started: Started, grabber_log: pathlib.Path,
                            milk_library: ctypes.CDLL) -> None:
    """on_stop stops the grabber and leaves the stream for its readers."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    daemon.on_stop()
    assert get(kws["isstreaming"]) is False
    assert stream_filename(milk_library, _stream_name(daemon)).exists()
