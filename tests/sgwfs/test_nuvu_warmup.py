"""Tests for the Nuvu daemon's warm-up before power-off, run against the fake SDK."""
# pylint: disable=redefined-outer-name
import time
from collections.abc import Callable
from typing import Any

import pytest
import warmup
from fake_sdk import FakeSdk
from keyword_client import get, put
from libby.keyword import Keyword

Started = tuple[Any, dict[str, Keyword]]
WAIT_S = 5.0
FAST_POLL_S = 0.01
STILL_COLD_C = -70.0
NOW_SAFE_C = -55.0


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    """Poll the CCD every few milliseconds instead of every few seconds."""
    monkeypatch.setattr(warmup, "POLL_S", FAST_POLL_S)


@pytest.fixture
def cold(fake_sdk: FakeSdk) -> FakeSdk:
    """A camera at -80 C whose warm-up stops short of the -60 C safe temperature."""
    fake_sdk.state.update(cold=True, warms_to=STILL_COLD_C)
    fake_sdk.state["temps"][0] = -80.0
    return fake_sdk


def _wait_for_status(kws: dict[str, Keyword], start: str) -> str:
    deadline = time.monotonic() + WAIT_S
    while not (status := get(kws["warmupstatus"])).startswith(start):
        assert time.monotonic() < deadline, f"warmupstatus stayed {status!r}"
        time.sleep(FAST_POLL_S)
    return str(status)


def test_warmup_reaches_ready(started: Started, fake_sdk: FakeSdk) -> None:
    """warmup has the SDK warm the detector and reports ready once the CCD is safe."""
    _, kws = started
    assert get(kws["warmupstatus"]) == "idle"
    assert put(kws["warmup"], True)["ok"]
    status = _wait_for_status(kws, "ready to power off")
    assert status == "ready to power off: CCD 20.0 C, safe from -60.0 C"
    assert "ncCamPrepareShutdown" in fake_sdk.names()


def test_warming_refuses_what_would_undo_it(started: Started, cold: FakeSdk) -> None:
    """While warming, cooling, EM gain and streaming are refused; once ready, a target resets it."""
    _, kws = started
    assert put(kws["warmup"], True)["ok"]
    _wait_for_status(kws, "warming: CCD -70.0 C")
    for name, value in (("targettemp", -40.0), ("emgain", 1), ("isstreaming", True)):
        reply = put(kws[name], value)
        assert not reply["ok"], name
        assert "while the detector warms up" in reply["error"], name
    cold.state["temps"][0] = NOW_SAFE_C
    _wait_for_status(kws, "ready to power off: CCD -55.0 C")
    assert put(kws["targettemp"], -40.0)["ok"]
    assert get(kws["warmupstatus"]) == "idle"


def test_disconnect_stops_watching(started: Started,
                                   cold: FakeSdk) -> None:  # pylint: disable=unused-argument
    """Disconnecting mid warm-up reports it unfinished; reconnecting starts afresh."""
    _, kws = started
    assert put(kws["warmup"], True)["ok"]
    _wait_for_status(kws, "warming")
    assert put(kws["isconnected"], False)["ok"]
    assert get(kws["warmupstatus"]) == (
        "failed: stopped watching before the CCD was safe (disconnected)")
    assert put(kws["isconnected"], True)["ok"]
    assert get(kws["warmupstatus"]) == "idle"


def test_warmup_gives_up(started: Started, monkeypatch: pytest.MonkeyPatch,
                         cold: FakeSdk) -> None:  # pylint: disable=unused-argument
    """A CCD that stays too cold is reported as failed after the time limit."""
    _, kws = started
    monkeypatch.setattr(warmup, "TIMEOUT_S", 0.05)
    assert put(kws["warmup"], True)["ok"]
    _wait_for_status(kws, "failed: CCD still too cold")


def test_unknown_safe_temperature_is_never_safe(started: Started) -> None:
    """Without a safe shutdown temperature the warm-up never reports ready."""
    _, kws = started

    def no_safe_temperature(_self: FakeSdk, _cam: Any, _temp: Any, dont_care: Any) -> int:
        dont_care._obj.value = 1  # pylint: disable=protected-access
        return 0

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FakeSdk, "_ncCamGetSafeShutdownTemperature", no_safe_temperature)
        assert put(kws["warmup"], True)["ok"]
        _wait_for_status(kws, "warming: CCD or safe shutdown temperature unavailable")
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
    reply = put({kw.name: kw for kw in daemon.libby.keyword_registry.drain()}["warmup"], True)
    assert not reply["ok"]
    assert "not connected" in reply["error"]


@pytest.mark.usefixtures("milk_library")
def test_warmup_stops_streaming(started: Started) -> None:
    """Starting a warm-up stops streaming first."""
    _, kws = started
    assert put(kws["isstreaming"], True)["ok"]
    assert put(kws["warmup"], True)["ok"]
    assert get(kws["isstreaming"]) is False
