"""Tests for the Nuvu camera daemon, run against the driver's simulated serial shell."""
# pylint: disable=redefined-outer-name
import logging
import pathlib
import re
import stat
from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
import yaml
from fake_camera import CCD, SHUTTER_CLOSE, FakeCamera
from keyword_client import Started, get, keywords, put, wait_for
from libby.keyword import Keyword
from nuvu_serial import RESTART_SETTINGS
from nuvu_serial.simulator import PRODUCT_NUMBER, SERIAL_NUMBER

FAST_POLL_S = 0.01
STILL_COLD_C = -70.0
NOW_SAFE_C = -55.0
CONNECT_TARGET_C = 20.0
REPO_DIR = pathlib.Path(__file__).resolve().parents[2]
SHIPPED_CONFIG = REPO_DIR / "config" / "sgwfs" / "sgwfs_nuvu.yaml"
SHIPPED_EDT_CONFIG = REPO_DIR / "nuvu_build" / "edt" / "nuvu_hnu128.cfg"
INSTALLED_REPO = pathlib.Path("/opt/sight/app")
# The driver setting each restarting keyword changes
RESTARTING_KEYWORDS = {"readoutmode": "readout_mode", "triggermode": "trigger_mode",
                       "analoggain": "analog_gain", "analogoffset": "analog_offset"}


def test_start_connects_and_reports_identity(started: Started) -> None:
    """on_start connects to the configured camera, whose identity reads back."""
    _, kws = started
    assert get(kws["isconnected"]) is True
    assert get(kws["serialnumber"]) == SERIAL_NUMBER
    assert get(kws["model"]) == PRODUCT_NUMBER
    assert get(kws["detector"]) == "CCD60"
    assert get(kws["firmware"]) == "3.1.72 (hnu)"


@pytest.mark.usefixtures("started")
def test_connect_writes_nothing_thermal(fake_camera: FakeCamera) -> None:
    """Connecting leaves the target temperature alone: only targettemp cools the camera."""
    assert not [command for command in fake_camera.sent if command.startswith("tsp")]


def test_connect_sets_the_configured_target(make_daemon: Callable[[dict[str, Any]], Any],
                                            nuvu_config: dict[str, Any],
                                            fake_camera: FakeCamera) -> None:
    """limits.connect_target_temp is set on every connect, so a power cycle cannot cool."""
    nuvu_config["limits"] = {"connect_target_temp": CONNECT_TARGET_C}
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert fake_camera.target == CONNECT_TARGET_C
    fake_camera.target = -44.99
    assert put(kws["isconnected"], False)["ok"]
    assert put(kws["isconnected"], True)["ok"]
    assert fake_camera.target == CONNECT_TARGET_C


def test_refused_connect_target_closes(make_daemon: Callable[[dict[str, Any]], Any],
                                       nuvu_config: dict[str, Any],
                                       fake_camera: FakeCamera) -> None:
    """A camera that refuses the connect target is left safe and closed."""
    nuvu_config["limits"] = {"connect_target_temp": CONNECT_TARGET_C}
    fake_camera.refused = {"tsp"}
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert get(keywords(daemon)["isconnected"]) is False
    assert fake_camera.em_raw == 0
    assert fake_camera.shutter == SHUTTER_CLOSE


def test_connect_target_below_the_floor_stops_start(
        make_daemon: Callable[[dict[str, Any]], Any], nuvu_config: dict[str, Any]) -> None:
    """A connect target colder than limits.min_target_temp is a config error."""
    nuvu_config["limits"] = {"connect_target_temp": -70.0}
    with pytest.raises(ValueError, match="connect_target_temp -70.0 C is below"):
        make_daemon(nuvu_config).on_start()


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
    assert get(kws["ccdtemp"]) == 10.4
    assert get(kws["powersupplytemp"]) == 26.12
    assert get(kws["heatsinktemp"]) == 20.92
    assert get(kws["safeshutdowntemp"]) == -60.0
    assert kws["fpgatemp"].describe()["units"] == "C"


def test_camera_off_starts_disconnected(make_daemon: Callable[[dict[str, Any]], Any],
                                        nuvu_config: dict[str, Any],
                                        fake_camera: FakeCamera) -> None:
    """A camera that is off leaves the daemon running, disconnected, with clear errors."""
    fake_camera.powered = False
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert get(kws["isconnected"]) is False
    assert not kws["ccdtemp"].handle({})["ok"]
    safe = put(kws["safe"], True)
    assert not safe["ok"]
    assert "not connected" in safe["error"]
    fake_camera.powered = True
    assert put(kws["isconnected"], True)["ok"]
    assert get(kws["isconnected"]) is True


@pytest.mark.parametrize("key, value, match", [
    ("maximum", 10, "unknown key hardware.maximum"),
    ("board", "0", "hardware.board has the wrong type"),
    ("em_gain_limit", True, "hardware.em_gain_limit has the wrong type"),
    ("em_gain_requires_cold", 1, "hardware.em_gain_requires_cold has the wrong type"),
])
def test_bad_hardware_config_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                         nuvu_config: dict[str, Any], key: str, value: Any,
                                         match: str) -> None:
    """An unknown hardware key, or a value of the wrong type, stops the daemon at start."""
    nuvu_config["hardware"][key] = value
    with pytest.raises((TypeError, ValueError), match=match):
        make_daemon(nuvu_config).on_start()


def test_shipped_config_starts(make_daemon: Callable[[dict[str, Any]], Any],
                               nuvu_config: dict[str, Any]) -> None:
    """The hardware section sight deploys is accepted and connects to the expected camera."""
    shipped = yaml.safe_load(SHIPPED_CONFIG.read_text(encoding="utf-8"))
    nuvu_config["hardware"] = shipped["hardware"]
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert daemon.camera.is_connected()
    assert daemon.camera.expected_serial == SERIAL_NUMBER


def test_shipped_edt_config() -> None:
    """The deployed EDT config is the shipped one, and ends commands as the camera expects."""
    shipped = yaml.safe_load(SHIPPED_CONFIG.read_text(encoding="utf-8"))
    edt_config = pathlib.Path(shipped["grabber"]["edt_config"])
    assert edt_config == INSTALLED_REPO / SHIPPED_EDT_CONFIG.relative_to(REPO_DIR)
    directives = dict(line.split(":", 1) for line in
                      SHIPPED_EDT_CONFIG.read_text(encoding="utf-8").splitlines()
                      if line and not line.startswith("#"))
    settings = {key: value.strip() for key, value in directives.items()}
    assert (settings["width"], settings["height"], settings["depth"]) == ("128", "134", "16")
    assert settings["serial_term"] == "<0a 0d>"
    assert settings["fv_once"] == "0", "edttake has no framesync"
    assert int(settings["user_timeout"]) > 1000, "a 1 s exposure must not time out"


@pytest.fixture
def initcam(tmp_path: pathlib.Path, nuvu_config: dict[str, Any]) -> pathlib.Path:
    """A fake initcam that logs its arguments, configured with an EDT config; returns the log."""
    log = tmp_path / "initcam.log"
    script = tmp_path / "initcam"
    script.write_text(f'#!/bin/sh\necho "$@" >> {log}\nexit "${{INITCAM_EXIT:-0}}"\n',
                      encoding="utf-8")
    script.chmod(stat.S_IRWXU)
    nuvu_config["grabber"].update(initcam=str(script), edt_config="hnu.cfg")
    return log


def test_connect_sets_up_the_board_first(make_daemon: Callable[[dict[str, Any]], Any],
                                         nuvu_config: dict[str, Any],
                                         initcam: pathlib.Path) -> None:
    """Every connect runs initcam with the EDT config."""
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert initcam.read_text(encoding="utf-8") == "-u 0 -c 0 -f hnu.cfg\n"
    assert daemon.camera.is_connected()
    kws = keywords(daemon)
    assert put(kws["isconnected"], False)["ok"]
    assert put(kws["isconnected"], True)["ok"]
    assert initcam.read_text(encoding="utf-8").count("hnu.cfg") == 2


@pytest.mark.usefixtures("initcam")
def test_failed_board_setup_leaves_the_camera_closed(
        make_daemon: Callable[[dict[str, Any]], Any], nuvu_config: dict[str, Any],
        fake_camera: FakeCamera, monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture) -> None:
    """If initcam fails the daemon starts disconnected and sends the camera nothing."""
    monkeypatch.setenv("INITCAM_EXIT", "3")
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert not daemon.camera.is_connected()
    assert not fake_camera.sent
    assert "initcam exited 3" in caplog.text


def test_board_setup_waits_for_the_channel(make_daemon: Callable[[dict[str, Any]], Any],
                                           nuvu_config: dict[str, Any], initcam: pathlib.Path,
                                           nuvu_daemon: ModuleType) -> None:
    """initcam does not run while another program holds the channel."""
    daemon = make_daemon(nuvu_config)
    with nuvu_daemon.ChannelLock(0, 0, nuvu_daemon.LOCK_DIRECTORY):
        daemon.on_start()
    assert not daemon.camera.is_connected()
    assert not initcam.exists()


def test_wrong_camera_stays_disconnected(make_daemon: Callable[[dict[str, Any]], Any],
                                         nuvu_config: dict[str, Any]) -> None:
    """A camera whose serial differs from the config is closed again."""
    nuvu_config["hardware"]["expected_serial"] = "SN00000000"
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert not daemon.camera.is_connected()


def test_refused_readout_setup_leaves_the_camera_safe(
        make_daemon: Callable[[dict[str, Any]], Any], nuvu_config: dict[str, Any],
        fake_camera: FakeCamera) -> None:
    """A camera that refuses the sequencer upload stays disconnected, stopped and shut."""
    fake_camera.make_unsafe()
    fake_camera.refused.add("ssva")
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    assert not daemon.camera.is_connected()
    assert fake_camera.em_raw == 0
    assert fake_camera.shutter == SHUTTER_CLOSE
    assert not fake_camera.acquiring
    assert fake_camera.closed


def test_safe_trigger(started: Started, fake_camera: FakeCamera) -> None:
    """safe zeroes the raw EM gain, closes the shutter and stops the readout."""
    _, kws = started
    fake_camera.make_unsafe()
    assert put(kws["safe"], True)["ok"]
    assert fake_camera.em_raw == 0
    assert fake_camera.shutter == SHUTTER_CLOSE
    assert not fake_camera.acquiring
    assert get(kws["isconnected"]) is True


def test_safe_works_warm(started: Started, fake_camera: FakeCamera) -> None:
    """The raw EM gain register takes 0 on a warm CCD, where the calibrated command fails."""
    _, kws = started
    fake_camera.make_unsafe()
    fake_camera.temperatures[CCD] = 20.0
    assert put(kws["safe"], True)["ok"]
    assert fake_camera.em_raw == 0


def test_safe_reports_every_failed_step(started: Started, fake_camera: FakeCamera) -> None:
    """A failed step is reported and does not keep the later steps from running."""
    _, kws = started
    fake_camera.make_unsafe()
    fake_camera.refused.add("ssm")
    reply = put(kws["safe"], True)
    assert not reply["ok"]
    assert "could not close the shutter" in reply["error"]
    assert fake_camera.em_raw == 0
    assert not fake_camera.acquiring


def test_disconnect_makes_safe_before_closing(started: Started, fake_camera: FakeCamera) -> None:
    """Writing isconnected false makes the camera safe, then closes the serial line."""
    _, kws = started
    fake_camera.make_unsafe()
    fake_camera.sent.clear()
    assert put(kws["isconnected"], False)["ok"]
    assert fake_camera.sent[:3] == ["ss", "re 0", "abort"]
    assert fake_camera.em_raw == 0
    assert fake_camera.closed
    assert get(kws["isconnected"]) is False


def test_stop_makes_safe_and_closes(started: Started, fake_camera: FakeCamera) -> None:
    """on_stop leaves the camera safe and closed, without warming the detector."""
    daemon, _ = started
    fake_camera.make_unsafe()
    daemon.on_stop()
    assert not daemon.camera.is_connected()
    assert not fake_camera.acquiring
    assert not [command for command in fake_camera.sent if command.startswith("tsp")]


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


def test_restarting_keywords_match_the_driver(started: Started) -> None:
    """The keywords that restart streaming are those whose settings the driver lists."""
    _, kws = started
    restarting = {name for name, keyword in kws.items()
                  if "Restarts streaming" in keyword.describe()["description"]}
    assert restarting == set(RESTARTING_KEYWORDS)
    assert set(RESTARTING_KEYWORDS.values()) == RESTART_SETTINGS


def test_readout_settings_round_trip(started: Started) -> None:
    """Each readout setting reads back what was written."""
    _, kws = started
    assert get(kws["readoutmodes"]).startswith("1=EM_10MHz_10MHz;2=EM_10MHz_5MHz;")
    assert put(kws["readoutmode"], 2)["ok"]
    assert get(kws["readoutmode"]) == 2
    for name, value in (("exposuretime", 10.0), ("waitingtime", 5.0),
                        ("triggermode", "ext_low_high"), ("shutter", "open")):
        assert put(kws[name], value)["ok"], name
        assert get(kws[name]) == value, name
    assert isinstance(get(kws["readouttime"]), float)


@pytest.mark.parametrize("name, value, reason", [
    ("exposuretime", -1.0, "must not be negative"),
    ("triggermode", "bogus", "expected one of ext_high_low_exp"),
    ("shutter", "not_set", "expected one of open, close, auto"),
])
def test_readout_settings_refused(started: Started, name: str, value: Any, reason: str) -> None:
    """A bad setting is refused with the reason, before reaching the camera."""
    _, kws = started
    reply = put(kws[name], value)
    assert not reply["ok"]
    assert reason in reply["error"]


def test_readout_mode_refused_while_acquiring(started: Started, fake_camera: FakeCamera) -> None:
    """The camera's refusal to change mode during a readout reaches the client."""
    _, kws = started
    fake_camera.acquiring = True
    assert not put(kws["readoutmode"], 2)["ok"]
    assert get(kws["readoutmode"]) == 1


def test_nominal_framerate(started: Started) -> None:
    """With no exposure the readout sets the rate: 524.2 Hz, as in November."""
    _, kws = started
    assert get(kws["nominalframerate"]) == pytest.approx(524.2, abs=0.05)


def test_em_gain_limit_and_cold_guard(started: Started, fake_camera: FakeCamera) -> None:
    """EM gain is refused on a warm CCD and above the limit, accepted cold within it."""
    _, kws = started
    assert (get(kws["emgainlimit"]), get(kws["emgainmaxccdtemp"])) == (1000, -30.0)
    assert not put(kws["emgain"], 10)["ok"]
    assert fake_camera.em_raw == 0
    fake_camera.temperatures[CCD] = -60.0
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


def test_target_temp_floor(started: Started, fake_camera: FakeCamera) -> None:
    """targettemp accepts targets down to mintargettemp and refuses colder ones."""
    _, kws = started
    assert get(kws["mintargettemp"]) == -60.0
    assert put(kws["targettemp"], -20.0)["ok"]
    assert fake_camera.target == -20.0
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


def test_bad_limits_stop_start(make_daemon: Callable[[dict[str, Any]], Any],
                               nuvu_config: dict[str, Any]) -> None:
    """A limit that is not a number stops the daemon at start."""
    nuvu_config["limits"] = {"min_target_temp": "cold"}
    with pytest.raises(TypeError, match="limits.min_target_temp must be a number"):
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
def cold(fake_camera: FakeCamera) -> FakeCamera:
    """A camera whose CCD stays at -70 C, below the -60 C safe temperature, until moved."""
    fake_camera.temperatures[CCD] = STILL_COLD_C
    return fake_camera


def _wait_for_warmup(kws: dict[str, Keyword], start: str) -> str:
    wait_for(lambda: str(get(kws["warmupstatus"])).startswith(start), f"warmupstatus {start}")
    return str(get(kws["warmupstatus"]))


@pytest.mark.usefixtures("fast_warmup")
def test_warmup_reaches_ready(started: Started, fake_camera: FakeCamera) -> None:
    """warmup makes the camera safe, sets the warm target and reports ready once safe."""
    _, kws = started
    assert get(kws["warmupstatus"]) == "idle"
    assert put(kws["warmup"], True)["ok"]
    status = _wait_for_warmup(kws, "ready to power off")
    assert status == "ready to power off: CCD 10.4 C, safe from -60.0 C"
    assert fake_camera.target == -55.0
    assert fake_camera.em_raw == 0
    assert fake_camera.shutter == SHUTTER_CLOSE


@pytest.mark.usefixtures("fast_warmup")
def test_warming_refuses_what_would_undo_it(started: Started, cold: FakeCamera) -> None:
    """While warming, cooling, EM gain and streaming are refused; once ready, a target resets it."""
    _, kws = started
    assert put(kws["warmup"], True)["ok"]
    _wait_for_warmup(kws, "warming: CCD -70.0 C")
    for name, value in (("targettemp", -40.0), ("emgain", 1), ("isstreaming", True)):
        reply = put(kws[name], value)
        assert not reply["ok"], name
        assert "while the detector warms up" in reply["error"], name
    cold.temperatures[CCD] = NOW_SAFE_C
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
def test_unknown_temperature_is_never_safe(started: Started, fake_camera: FakeCamera) -> None:
    """Without a CCD temperature the warm-up never reports ready."""
    _, kws = started
    fake_camera.refused.add("ss")
    assert put(kws["warmup"], True)["ok"]
    _wait_for_warmup(kws, "warming: CCD temperature unavailable")
    fake_camera.refused.clear()
    assert put(kws["isconnected"], False)["ok"]


def test_warmup_refused(started: Started, make_daemon: Callable[[dict[str, Any]], Any],
                        nuvu_config: dict[str, Any], fake_camera: FakeCamera) -> None:
    """A camera that refuses the warm target, or is not connected, is reported and left idle."""
    _, kws = started
    fake_camera.refused.add("tsp")
    reply = put(kws["warmup"], True)
    assert not reply["ok"]
    assert "did not start warming up" in reply["error"]
    assert get(kws["warmupstatus"]) == "idle"

    fake_camera.powered = False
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
