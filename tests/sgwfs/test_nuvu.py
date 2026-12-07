"""Tests for the Nuvu camera daemon, run against the bring-up harness's fake SDK."""
# pylint: disable=redefined-outer-name
import logging
import os
import pathlib
import re
from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
import yaml
from fake_sdk import SHUTTER_CLOSE, FakeSdk
from keyword_client import Started, get, keywords, put, wait_for
from libby.keyword import Keyword
from nuvu import NuvuCamera
from nuvu.nuvu_camera import SDK_LOG_DIR_ENV

FAST_POLL_S = 0.01
STILL_COLD_C = -70.0
NOW_SAFE_C = -55.0
REPO_DIR = pathlib.Path(__file__).resolve().parents[2]
SHIPPED_CONFIG = REPO_DIR / "config" / "sgwfs" / "sgwfs_nuvu.yaml"


def test_start_connects_and_reports_identity(started: Started) -> None:
    """on_start connects to the configured camera, whose identity reads back."""
    _, kws = started
    assert get(kws["isconnected"]) is True
    assert get(kws["serialnumber"]) == "SN06283454"
    assert get(kws["model"]) == "HNu128"
    assert get(kws["detector"]) == "CCD60"


def test_driver_logs_only_into_the_daemon_log(make_daemon: Callable[[dict[str, Any]], Any],
                                              nuvu_config: dict[str, Any],
                                              tmp_path: pathlib.Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """The driver gets no console or file handler of its own, so it writes no log file."""
    working = tmp_path / "working"
    working.mkdir()
    monkeypatch.chdir(working)
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    handlers = daemon.camera.logger.handlers
    assert handlers and all(isinstance(handler, logging.NullHandler) for handler in handlers)
    assert daemon.camera.logger.parent is daemon.logger
    assert not list(working.iterdir())


def test_temperatures(started: Started) -> None:
    """Each component temperature has its own keyword in C."""
    _, kws = started
    assert get(kws["ccdtemp"]) == 22.0
    assert get(kws["powersupplytemp"]) == 33.0
    assert get(kws["heatsinktemp"]) == 24.0
    assert get(kws["safeshutdowntemp"]) == -60.0
    assert kws["fpgatemp"].describe()["units"] == "C"


def test_camera_off_starts_disconnected(make_daemon: Callable[[dict[str, Any]], Any],
                                        nuvu_config: dict[str, Any],
                                        fake_sdk: FakeSdk) -> None:
    """A camera that is off leaves the daemon running, disconnected, with clear errors."""
    fake_sdk.cameras = 0
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert get(kws["isconnected"]) is False
    assert not kws["ccdtemp"].handle({})["ok"]
    safe = put(kws["safe"], True)
    assert not safe["ok"]
    assert "not connected" in safe["error"]
    fake_sdk.cameras = 1
    assert put(kws["isconnected"], True)["ok"]
    assert get(kws["isconnected"]) is True


def test_bad_hardware_config_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                         nuvu_config: dict[str, Any]) -> None:
    """An unknown hardware key stops the daemon at start instead of being ignored."""
    nuvu_config["hardware"]["em_gain"]["maximum"] = 10
    with pytest.raises(ValueError, match="unknown key em_gain.maximum"):
        make_daemon(nuvu_config).on_start()


def test_sdk_logs_go_to_the_configured_folder(make_daemon: Callable[[dict[str, Any]], Any],
                                              nuvu_config: dict[str, Any],
                                              tmp_path: pathlib.Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """hardware.sdk.log_dir is made in the working directory and handed to the SDK."""
    monkeypatch.delenv(SDK_LOG_DIR_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    nuvu_config["hardware"]["sdk"] = {"log_dir": "nuvu_sdk"}
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert daemon.camera.is_connected()
    assert os.environ[SDK_LOG_DIR_ENV] == str((tmp_path / "nuvu_sdk").resolve())


def test_shipped_config_is_accepted_by_the_driver() -> None:
    """The hardware section sight deploys parses with the pinned driver."""
    config = yaml.safe_load(SHIPPED_CONFIG.read_text(encoding="utf-8"))
    camera = NuvuCamera.from_settings(config["hardware"], log=False, source=str(SHIPPED_CONFIG))
    assert camera.sdk_log_dir == "nuvu_sdk"
    assert camera.expected_serial == "SN06283454"


def test_wrong_camera_stays_disconnected(make_daemon: Callable[[dict[str, Any]], Any],
                                         nuvu_config: dict[str, Any]) -> None:
    """A camera whose serial differs from the config is closed again."""
    nuvu_config["hardware"]["camera"]["serial_number"] = "SN00000000"
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert not daemon.camera.is_connected()


def _make_unsafe(fake: FakeSdk) -> None:
    fake.state.update(cold=True, em_gain=50, acquiring=1, shutter=1)
    fake.state["temps"][0] = -60.0


def test_safe_trigger(started: Started, fake_sdk: FakeSdk) -> None:
    """safe brings EM gain to its minimum, closes the shutter and stops acquiring."""
    _, kws = started
    _make_unsafe(fake_sdk)
    assert put(kws["safe"], True)["ok"]
    assert fake_sdk.state["em_gain"] == 1
    assert fake_sdk.state["shutter"] == SHUTTER_CLOSE
    assert fake_sdk.state["acquiring"] == 0
    assert get(kws["isconnected"]) is True


def test_safe_reports_every_failed_step(started: Started, fake_sdk: FakeSdk) -> None:
    """A failed step is reported and does not keep the later steps from running."""
    _, kws = started
    _make_unsafe(fake_sdk)

    def refuse(_self: FakeSdk, _cam: Any, _mode: int) -> int:
        return 1

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FakeSdk, "_ncCamSetShutterMode", refuse)
        reply = put(kws["safe"], True)
    assert not reply["ok"]
    assert "could not close the shutter" in reply["error"]
    assert fake_sdk.state["em_gain"] == 1
    assert fake_sdk.state["acquiring"] == 0


def test_disconnect_makes_safe_before_closing(started: Started, fake_sdk: FakeSdk) -> None:
    """Writing isconnected false makes the camera safe, then closes it."""
    _, kws = started
    _make_unsafe(fake_sdk)
    fake_sdk.calls.clear()
    assert put(kws["isconnected"], False)["ok"]
    names = fake_sdk.names()
    assert names.index("ncCamAbort") < names.index("ncCamClose")
    assert fake_sdk.state["em_gain"] == 1
    assert get(kws["isconnected"]) is False


def test_stop_makes_safe_and_closes(started: Started, fake_sdk: FakeSdk) -> None:
    """on_stop leaves the camera safe and closed, without warming the detector."""
    daemon, _ = started
    _make_unsafe(fake_sdk)
    daemon.on_stop()
    assert not daemon.camera.is_connected()
    assert fake_sdk.state["acquiring"] == 0
    assert "ncCamPrepareShutdown" not in fake_sdk.names()


def test_shutdown_requests_stop(started: Started, monkeypatch: pytest.MonkeyPatch) -> None:
    """shutdown asks libby to stop, leaving the safe state and close to on_stop."""
    daemon, kws = started
    requested: list[bool] = []
    monkeypatch.setattr(daemon, "request_stop", lambda: requested.append(True))
    assert put(kws["shutdown"], True)["ok"]
    assert requested == [True]
    assert daemon.camera.is_connected()


def test_keyword_names_are_uniform(started: Started) -> None:
    """Every keyword name is lowercase letters only, with no separators."""
    _, kws = started
    assert [name for name in kws if not re.fullmatch("[a-z]+", name)] == []


def test_readout_settings_round_trip(started: Started) -> None:
    """Each readout setting reads back what was written."""
    _, kws = started
    assert get(kws["readoutmodes"]) == "1=EM;2=Conventional"
    assert put(kws["readoutmode"], 2)["ok"]
    assert get(kws["readoutmode"]) == 2
    for name, value in (("exposuretime", 10.0), ("waitingtime", 5.0),
                        ("triggermode", "ext_low_high"), ("shutter", "close"),
                        ("binning", "2,2")):
        assert put(kws[name], value)["ok"], name
        assert get(kws[name]) == value, name
    assert isinstance(get(kws["readouttime"]), float)


@pytest.mark.parametrize("name, value, reason", [
    ("exposuretime", -1.0, "must not be negative"),
    ("triggermode", "bogus", "expected one of cont_high_low"),
    ("shutter", "not_set", "expected one of open, close, auto"),
    ("binning", "2", "expected 'x,y'"),
    ("binning", "0,1", "at least 1"),
])
def test_readout_settings_refused(started: Started, name: str, value: Any, reason: str) -> None:
    """A bad setting is refused with the reason, before reaching the camera."""
    _, kws = started
    reply = put(kws[name], value)
    assert not reply["ok"]
    assert reason in reply["error"]


def test_readout_mode_refused_while_acquiring(started: Started, fake_sdk: FakeSdk) -> None:
    """The camera's refusal to change mode during an acquisition reaches the client."""
    _, kws = started
    fake_sdk.state["acquiring"] = 1
    assert not put(kws["readoutmode"], 2)["ok"]


def test_em_gain_limit_and_cold_guard(started: Started, fake_sdk: FakeSdk) -> None:
    """EM gain is refused on a warm CCD and above the limit, accepted cold within it."""
    _, kws = started
    assert (get(kws["emgainlimit"]), get(kws["emgainmaxccdtemp"])) == (1000, -30.0)
    assert not put(kws["emgain"], 10)["ok"]
    _make_unsafe(fake_sdk)
    assert put(kws["emgain"], 10)["ok"]
    assert get(kws["emgain"]) == 10
    assert not put(kws["emgain"], 1001)["ok"]


def test_cold_guard_switch_lasts_until_connect(started: Started) -> None:
    """Turning the cold guard off by keyword lasts only until the next connect."""
    _, kws = started
    assert put(kws["emgaincoldguard"], False)["ok"]
    assert get(kws["emgaincoldguard"]) is False
    assert put(kws["isconnected"], False)["ok"]
    assert put(kws["isconnected"], True)["ok"]
    assert get(kws["emgaincoldguard"]) is True


def test_target_temp_floor(started: Started, fake_sdk: FakeSdk) -> None:
    """targettemp accepts targets down to mintargettemp and refuses colder ones."""
    _, kws = started
    assert get(kws["mintargettemp"]) == -60.0
    assert put(kws["targettemp"], -20.0)["ok"]
    assert fake_sdk.state["target"] == -20.0
    reply = put(kws["targettemp"], -70.0)
    assert not reply["ok"]
    assert "below mintargettemp" in reply["error"]


def test_target_temp_floor_from_config(make_daemon: Callable[[dict[str, Any]], Any],
                                       nuvu_config: dict[str, Any]) -> None:
    """limits.min_target_temp sets the floor, e.g. for liquid cooling."""
    nuvu_config["limits"] = {"min_target_temp": -65}
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert put(kws["targettemp"], -65.0)["ok"]


@pytest.mark.parametrize("limits, match", [
    ({"min_target_temp": "cold"}, "limits.min_target_temp must be a number"),
])
def test_bad_limits_stop_start(make_daemon: Callable[[dict[str, Any]], Any],
                               nuvu_config: dict[str, Any], limits: dict[str, Any],
                               match: str) -> None:
    """A limit that is not a number stops the daemon at start."""
    nuvu_config["limits"] = limits
    with pytest.raises((TypeError, ValueError), match=match):
        make_daemon(nuvu_config).on_start()


def test_analog_settings(started: Started) -> None:
    """Analog gain and offset read back what was written."""
    _, kws = started
    for name, value in (("analoggain", 2), ("analogoffset", 10)):
        assert put(kws[name], value)["ok"], name
        assert get(kws[name]) == value, name


@pytest.fixture
def fast_warmup(nuvu_daemon: ModuleType, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Poll the CCD every few milliseconds instead of every few seconds."""
    monkeypatch.setattr(nuvu_daemon, "WARMUP_POLL_S", FAST_POLL_S)
    return nuvu_daemon


@pytest.fixture
def cold(fake_sdk: FakeSdk) -> FakeSdk:
    """A camera at -80 C whose warm-up stops short of the -60 C safe temperature."""
    fake_sdk.state.update(cold=True, warms_to=STILL_COLD_C)
    fake_sdk.state["temps"][0] = -80.0
    return fake_sdk


def _wait_for_warmup(kws: dict[str, Keyword], start: str) -> str:
    wait_for(lambda: str(get(kws["warmupstatus"])).startswith(start), f"warmupstatus {start}")
    return str(get(kws["warmupstatus"]))


@pytest.mark.usefixtures("fast_warmup")
def test_warmup_reaches_ready(started: Started, fake_sdk: FakeSdk) -> None:
    """warmup has the SDK warm the detector and reports ready once the CCD is safe."""
    _, kws = started
    assert get(kws["warmupstatus"]) == "idle"
    assert put(kws["warmup"], True)["ok"]
    status = _wait_for_warmup(kws, "ready to power off")
    assert status == "ready to power off: CCD 20.0 C, safe from -60.0 C"
    assert "ncCamPrepareShutdown" in fake_sdk.names()


@pytest.mark.usefixtures("fast_warmup")
def test_warming_refuses_what_would_undo_it(started: Started, cold: FakeSdk) -> None:
    """While warming, cooling, EM gain and streaming are refused; once ready, a target resets it."""
    _, kws = started
    assert put(kws["warmup"], True)["ok"]
    _wait_for_warmup(kws, "warming: CCD -70.0 C")
    for name, value in (("targettemp", -40.0), ("emgain", 1), ("isstreaming", True)):
        reply = put(kws[name], value)
        assert not reply["ok"], name
        assert "while the detector warms up" in reply["error"], name
    cold.state["temps"][0] = NOW_SAFE_C
    _wait_for_warmup(kws, "ready to power off: CCD -55.0 C")
    assert put(kws["targettemp"], -40.0)["ok"]
    assert get(kws["warmupstatus"]) == "idle"


@pytest.mark.usefixtures("fast_warmup", "cold")
def test_disconnect_stops_watching(started: Started) -> None:
    """Disconnecting mid warm-up reports it unfinished; reconnecting starts afresh."""
    _, kws = started
    assert put(kws["warmup"], True)["ok"]
    _wait_for_warmup(kws, "warming")
    assert put(kws["isconnected"], False)["ok"]
    assert get(kws["warmupstatus"]) == (
        "failed: stopped watching before the CCD was safe (disconnected)")
    assert put(kws["isconnected"], True)["ok"]
    assert get(kws["warmupstatus"]) == "idle"


@pytest.mark.usefixtures("cold")
def test_warmup_gives_up(started: Started, fast_warmup: ModuleType,
                         monkeypatch: pytest.MonkeyPatch) -> None:
    """A CCD that stays too cold is reported as failed after the time limit."""
    _, kws = started
    monkeypatch.setattr(fast_warmup, "WARMUP_TIMEOUT_S", 0.05)
    assert put(kws["warmup"], True)["ok"]
    _wait_for_warmup(kws, "failed: CCD still too cold")


@pytest.mark.usefixtures("fast_warmup")
def test_unknown_safe_temperature_is_never_safe(started: Started) -> None:
    """Without a safe shutdown temperature the warm-up never reports ready."""
    _, kws = started

    def no_safe_temperature(_self: FakeSdk, _cam: Any, _temp: Any, dont_care: Any) -> int:
        dont_care._obj.value = 1  # pylint: disable=protected-access
        return 0

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FakeSdk, "_ncCamGetSafeShutdownTemperature", no_safe_temperature)
        assert put(kws["warmup"], True)["ok"]
        _wait_for_warmup(kws, "warming: CCD or safe shutdown temperature unavailable")
        assert put(kws["isconnected"], False)["ok"]


def test_warmup_refused(started: Started, make_daemon: Callable[[dict[str, Any]], Any],
                        nuvu_config: dict[str, Any], fake_sdk: FakeSdk) -> None:
    """A camera that refuses to warm up, or is not connected, is reported and left idle."""
    _, kws = started

    def refuse(_self: FakeSdk, _cam: Any, _blocking: Any, _callback: Any) -> int:
        return 1

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FakeSdk, "_ncCamPrepareShutdown", refuse)
        reply = put(kws["warmup"], True)
    assert not reply["ok"]
    assert "did not start warming up" in reply["error"]
    assert get(kws["warmupstatus"]) == "idle"

    fake_sdk.cameras = 0
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    reply = put(keywords(daemon)["warmup"], True)
    assert not reply["ok"]
    assert "not connected" in reply["error"]


@pytest.mark.usefixtures("fast_warmup")
def test_warmup_stops_streaming(started: Started) -> None:
    """Starting a warm-up stops streaming first."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    assert put(kws["warmup"], True)["ok"]
    assert get(kws["isstreaming"]) is False
