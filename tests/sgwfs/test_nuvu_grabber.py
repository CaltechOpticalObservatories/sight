"""Tests for the Nuvu daemon's frame grabber control, with a fake edttake and camera.

The tests that look at the stream skip where libImageStreamIO is not installed (CI).
"""
# pylint: disable=redefined-outer-name
import ctypes
import logging
import os
import pathlib
import signal
from collections.abc import Callable
from typing import Any

import image_stream
import nuvu_grabber
import pytest
from fake_camera import FRAME_SHAPE, SHUTTER_CLOSE, FakeCamera
from fake_edttake import EXIT_ENV, IGNORE_SIGINT_ENV, READY, SESSION, STOPPED
from image_stream import SHM_DIR_ENV, StreamError, stream_filename
from keyword_client import Started, get, keywords, put, wait_for
from nuvu_grabber import Grabber, GrabberSettings, grabber_shape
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


def _grabber_pid(log: pathlib.Path) -> int:
    # edttake leads its own session, so its session id is its pid
    return int(next(line for line in _lines(log) if line.startswith(SESSION)).split()[1])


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


def test_grabber_shape() -> None:
    """The grabber buffer width is in bytes; edttake's pixels take two."""
    assert grabber_shape((256, 134)) == (134, 128)


def test_board_setup_skipped_without_edt_config() -> None:
    """Without an EDT config initcam does not run, so the board keeps its setup."""
    grabber = Grabber(GrabberSettings(initcam="/nonexistent/initcam"),
                      logging.getLogger(__name__), on_failure=lambda: None)
    grabber.set_up_board((0, 0))


def test_board_setup_reports_a_missing_initcam() -> None:
    """An initcam that cannot run is an error naming why."""
    grabber = Grabber(GrabberSettings(initcam="/nonexistent/initcam", edt_config="hnu.cfg"),
                      logging.getLogger(__name__), on_failure=lambda: None)
    with pytest.raises(RuntimeError, match="initcam did not run"):
        grabber.set_up_board((0, 0))


def test_board_setup_refused_while_grabbing(fake_edttake: pathlib.Path,
                                            grabber_log: pathlib.Path,
                                            milk_library_path: str) -> None:
    """initcam would reset the channel under edttake, so it waits for the grabber to stop."""
    settings = GrabberSettings(executable=str(fake_edttake), library=milk_library_path,
                               stream="tinitcam", initcam="/nonexistent/initcam",
                               edt_config="hnu.cfg")
    grabber = Grabber(settings, logging.getLogger(__name__), on_failure=lambda: None)
    try:
        grabber.start(FRAME_SHAPE, (0, 0))
        _wait_ready(grabber_log)
        with pytest.raises(RuntimeError, match="under the running grabber"):
            grabber.set_up_board((0, 0))
    finally:
        grabber.stop()


def test_streaming_runs_grabber_and_camera(started: Started, fake_camera: FakeCamera,
                                           grabber_log: pathlib.Path) -> None:
    """Streaming starts edttake until SIGINT, then the camera; stopping ends both."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert _runs(grabber_log) == [f"-s {_stream_name(daemon)} -u 0 -c 0 -U -l 0"]
    assert fake_camera.acquiring
    assert fake_camera.sent[-1] == "re -1"
    assert get(kws["isstreaming"]) is True

    assert put(kws["isstreaming"], False)["ok"]
    assert _lines(grabber_log)[-1] == STOPPED
    assert not fake_camera.acquiring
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
                                              fake_camera: FakeCamera) -> None:
    """Until edttake is configured, streaming is refused and the camera does not start."""
    nuvu_config["grabber"]["executable"] = ""
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    reply = put(keywords(daemon)["isstreaming"], True)
    assert not reply["ok"]
    assert "grabber.executable is not set" in reply["error"]
    assert not fake_camera.acquiring


def test_streaming_refused_into_tmp(make_daemon: Callable[[dict[str, Any]], Any],
                                    nuvu_config: dict[str, Any], fake_camera: FakeCamera,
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
    assert not fake_camera.acquiring
    assert not _runs(grabber_log)


def test_live_settings_keep_streaming(started: Started, grabber_log: pathlib.Path) -> None:
    """Exposure, waiting time, EM gain and shutter change without restarting the grabber."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    for name, value in (("exposuretime", 5.0), ("waitingtime", 1.0), ("emgain", 1),
                        ("shutter", "open")):
        assert put(kws[name], value)["ok"], name
    assert len(_runs(grabber_log)) == 1
    assert get(kws["isstreaming"]) is True


@pytest.mark.usefixtures("milk_library")
def test_restart_reuses_a_stream_that_fits(started: Started, grabber_log: pathlib.Path,
                                           fake_camera: FakeCamera) -> None:
    """A restarting setting stops the camera and grabber, then reuses the stream."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    fake_camera.sent.clear()
    assert put(kws["readoutmode"], 2)["ok"]
    _wait_ready(grabber_log, runs=2)
    assert fake_camera.sent.index("abort") < fake_camera.sent.index("ld 2")
    assert fake_camera.sent[-1] == "re -1"
    assert _runs(grabber_log)[-1].endswith(" -R")
    assert get(kws["streamstatus"]).startswith(f"ok: {FRAME_SHAPE[1]}x{FRAME_SHAPE[0]} uint16")
    assert _stream_name(daemon) in _runs(grabber_log)[-1]


@pytest.mark.usefixtures("milk_library")
def test_restart_replaces_a_stream_that_does_not_fit(started: Started,
                                                     grabber_log: pathlib.Path,
                                                     milk_library: ctypes.CDLL) -> None:
    """A stream of another size, e.g. left by another camera setup, is replaced."""
    daemon, kws = started
    create_stream(milk_library, _stream_name(daemon), HALF_FRAME)
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert not _runs(grabber_log)[-1].endswith(" -R")


@pytest.mark.usefixtures("milk_library")
def test_grabber_failure_stops_camera_and_removes_stream(
        started: Started, fake_camera: FakeCamera, milk_library: ctypes.CDLL,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A grabber that exits by itself is reported; the camera stops and the stream goes."""
    daemon, kws = started
    monkeypatch.setenv(EXIT_ENV, str(FAILURE_CODE))
    put(kws["isstreaming"], True)
    wait_for(lambda: f"code {FAILURE_CODE}" in get(kws["streamingerror"]), "grabber failure")
    wait_for(lambda: not stream_filename(milk_library, _stream_name(daemon)).exists(),
             "stream removed")
    wait_for(lambda: not fake_camera.acquiring, "acquisition stopped")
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
    assert get(kws["streamstatus"]) == (f"idle: {FRAME_SHAPE[1]}x{FRAME_SHAPE[0]} uint16, "
                                        "0 frames, no writer")
    create_stream(milk_library, name, HALF_FRAME)
    assert get(kws["streamstatus"]).startswith(
        f"incompatible: 64x67, the camera gives {FRAME_SHAPE[1]}x{FRAME_SHAPE[0]}")
    create_stream(milk_library, name, FRAME_SHAPE, datatype=INT16)
    assert get(kws["streamstatus"]) == "incompatible: not a 2-D uint16 stream"


@pytest.mark.usefixtures("milk_library")
def test_streamstatus_names_the_running_grabber(started: Started,
                                                grabber_log: pathlib.Path) -> None:
    """streamstatus is ok only while the grabber writes; the stream it leaves is idle."""
    _, kws = started
    size = f"{FRAME_SHAPE[1]}x{FRAME_SHAPE[0]} uint16, 0 frames"
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert get(kws["streamstatus"]) == f"ok: {size}, written by pid {_grabber_pid(grabber_log)}"
    assert put(kws["isstreaming"], False)["ok"]
    assert get(kws["streamstatus"]) == f"idle: {size}, no writer"


def test_imageregion(started: Started) -> None:
    """imageregion says where the 128 x 130 image sits in the 128 x 134 frame."""
    _, kws = started
    assert get(kws["imageregion"]) == "0,4,128,130"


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


def test_safe_stops_grabber(started: Started, fake_camera: FakeCamera,
                            grabber_log: pathlib.Path) -> None:
    """safe stops the acquisition and the grabber."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert put(kws["safe"], True)["ok"]
    assert get(kws["isstreaming"]) is False
    assert not fake_camera.acquiring
    assert _lines(grabber_log)[-1] == STOPPED


def test_camera_is_safe_before_the_grabber_stops(started: Started, fake_camera: FakeCamera,
                                                grabber_log: pathlib.Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """A grabber slow to stop cannot hold up EM gain and the shutter, even on a service stop."""
    daemon, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    fake_camera.make_unsafe()
    when_stopped: list[tuple[bool, int, int]] = []
    stop = daemon.grabber.stop

    def record_then_stop() -> None:
        when_stopped.append((fake_camera.acquiring, fake_camera.em_raw, fake_camera.shutter))
        stop()

    monkeypatch.setattr(daemon.grabber, "stop", record_then_stop)
    daemon.on_stop()
    assert when_stopped[0] == (False, 0, SHUTTER_CLOSE)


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


def test_repeated_start_keeps_one_grabber(started: Started, fake_camera: FakeCamera,
                                          grabber_log: pathlib.Path) -> None:
    """Writing isstreaming true while streaming restarts neither the grabber nor the camera."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert put(kws["isstreaming"], True)["ok"]
    assert len(_runs(grabber_log)) == 1
    assert fake_camera.sent.count("re -1") == 1


def test_grabber_start_while_running_is_ignored(fake_edttake: pathlib.Path,
                                                grabber_log: pathlib.Path,
                                                milk_library_path: str) -> None:
    """A second start leaves the running grabber alone."""
    settings = GrabberSettings(executable=str(fake_edttake), library=milk_library_path,
                               stream="trepeat")
    grabber = Grabber(settings, logging.getLogger(__name__), on_failure=lambda: None)
    try:
        grabber.start(FRAME_SHAPE, (0, 0))
        _wait_ready(grabber_log)
        grabber.start(FRAME_SHAPE, (0, 0))
        assert grabber.running
        assert len(_runs(grabber_log)) == 1
    finally:
        grabber.stop()


def test_grabber_that_cannot_run(make_daemon: Callable[[dict[str, Any]], Any],
                                 nuvu_config: dict[str, Any], fake_camera: FakeCamera,
                                 tmp_path: pathlib.Path) -> None:
    """An executable the system cannot run refuses streaming before the camera starts."""
    not_executable = tmp_path / "not_executable"
    not_executable.touch()
    nuvu_config["grabber"]["executable"] = str(not_executable)
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    reply = put(keywords(daemon)["isstreaming"], True)
    assert not reply["ok"]
    assert "cannot start grabber" in reply["error"]
    assert not fake_camera.acquiring


@pytest.mark.usefixtures("grabber_log")
def test_camera_that_does_not_start_stops_the_grabber(started: Started,
                                                      fake_camera: FakeCamera,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    """If the camera refuses to start, the grabber started for it is stopped again."""
    _, kws = started
    caplog.set_level(logging.INFO)
    fake_camera.refused.add("re")
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert "did not start acquiring" in reply["error"]
    assert get(kws["isstreaming"]) is False
    assert "Grabber started" in caplog.text
    assert "Grabber stopped" in caplog.text


@pytest.mark.usefixtures("grabber_log")
def test_grabber_that_dies_before_the_camera_starts(started: Started, fake_camera: FakeCamera,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemon stops the acquisition its grabber can no longer take, and says why."""
    daemon, kws = started
    monkeypatch.setenv(EXIT_ENV, str(FAILURE_CODE))
    start = daemon.camera.start

    def start_after_grabber_died() -> bool:
        wait_for(lambda: not daemon.grabber.running, "grabber exit")
        return bool(start())

    monkeypatch.setattr(daemon.camera, "start", start_after_grabber_died)
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"]
    assert f"grabber stopped: grabber exited by itself with code {FAILURE_CODE}" in reply["error"]
    assert not fake_camera.acquiring


def test_camera_that_will_not_stop_after_grabber_exit(started: Started, fake_camera: FakeCamera,
                                                      grabber_log: pathlib.Path,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    """A grabber killed from outside is reported, and so is a camera that will not stop."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    fake_camera.refused.add("abort")
    os.kill(_grabber_pid(grabber_log), signal.SIGTERM)
    wait_for(lambda: "Could not stop the acquisition" in caplog.text, "failure logged")
    assert get(kws["streamingerror"]) == f"grabber exited by itself with code {-signal.SIGTERM}"


@pytest.mark.usefixtures("grabber_log")
def test_stream_that_cannot_be_removed_after_grabber_exit(
        started: Started, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    """A stream the watcher cannot remove is logged rather than lost silently."""
    _, kws = started

    def refuse(_library: ctypes.CDLL, name: str) -> bool:
        raise StreamError(f"cannot remove {name}")

    monkeypatch.setattr(nuvu_grabber, "remove_stream", refuse)
    monkeypatch.setenv(EXIT_ENV, str(FAILURE_CODE))
    put(kws["isstreaming"], True)
    wait_for(lambda: "not removed:" in caplog.text, "removal failure logged")


@pytest.mark.usefixtures("milk_library")
def test_stream_file_too_short(started: Started, grabber_log: pathlib.Path,
                               milk_library: ctypes.CDLL) -> None:
    """A file too short to be a stream is reported and replaced, never reused."""
    daemon, kws = started
    stream_filename(milk_library, _stream_name(daemon)).write_bytes(b"\0")
    reply = kws["streamstatus"].handle({})
    assert not reply["ok"]
    assert "too short to be a stream" in reply["error"]
    assert put(kws["isstreaming"], True)["ok"]
    _wait_ready(grabber_log)
    assert not _runs(grabber_log)[-1].endswith(" -R")
    assert get(kws["streamstatus"]).startswith("ok:")
