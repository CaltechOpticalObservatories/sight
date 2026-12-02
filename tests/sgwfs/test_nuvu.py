"""Tests for the Nuvu camera daemon, run against the bring-up harness's fake SDK."""
import re
from collections.abc import Callable
from typing import Any

import pytest
from fake_sdk import FakeSdk
from libby.keyword import Keyword

SHUTTER_CLOSE = 2
Started = tuple[Any, dict[str, Keyword]]


def get(keyword: Keyword) -> Any:
    """Read a keyword the way a libby client would; return its value."""
    reply = keyword.handle({})
    assert reply["ok"], reply
    return reply["value"]


def put(keyword: Keyword, value: Any) -> dict[str, Any]:
    """Write a keyword the way a libby client would; return the reply."""
    reply: dict[str, Any] = keyword.handle({"value": value})
    return reply


def test_start_connects_and_reports_identity(started: Started) -> None:
    """on_start connects to the configured camera, whose identity reads back."""
    _, kws = started
    assert get(kws["isconnected"]) is True
    assert get(kws["serialnumber"]) == "SN06283454"
    assert get(kws["model"]) == "HNu128"
    assert get(kws["detector"]) == "CCD60"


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
    kws = {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}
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
    kws = {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}
    assert put(kws["targettemp"], -65.0)["ok"]


def test_bad_target_temp_floor_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                           nuvu_config: dict[str, Any]) -> None:
    """A floor that is not a number stops the daemon at start."""
    nuvu_config["limits"] = {"min_target_temp": "cold"}
    with pytest.raises(TypeError, match="limits.min_target_temp must be a number"):
        make_daemon(nuvu_config).on_start()


def test_analog_settings(started: Started) -> None:
    """Analog gain and offset read back what was written."""
    _, kws = started
    for name, value in (("analoggain", 2), ("analogoffset", 10)):
        assert put(kws[name], value)["ok"], name
        assert get(kws[name]) == value, name
