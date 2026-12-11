"""Tests for the Nuvu health monitor, alone and in the daemon against the simulated camera."""
# pylint: disable=redefined-outer-name
import dataclasses
import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fake_camera import CCD, SHUTTER_CLOSE, FakeCamera
from keyword_client import Started, get, keywords, put, wait_for
from nuvu_health import (
    NOT_CHECKED,
    OK,
    Bounds,
    CameraProbe,
    FrameCounter,
    HealthMonitor,
    MonitorSettings,
    TemperatureLimits,
)
from nuvu_serial import Temperature

FAST_PERIOD_S = 0.01
FPGA_LIMIT_C = 50.0
HOT_FPGA_C = 60.0
COOL_FPGA_C = 40.0
TRIP_TARGET_C = 20.0
READINGS = {Temperature.CCD: 10.0, Temperature.CONTROLLER: 24.0,
            Temperature.POWER_SUPPLY: 26.0, Temperature.FPGA: 38.0, Temperature.HEATSINK: 21.0}
LOGGER = logging.getLogger(__name__)


def test_limits_from_config() -> None:
    """Components take min, max or both; no section means no limits."""
    limits = TemperatureLimits.from_section({"ccd": {"min": -25}, "fpga": {"max": 58},
                                             "heatsink": {"min": 0, "max": 25.5}})
    assert limits.bounds == {Temperature.CCD: Bounds(low=-25.0),
                             Temperature.FPGA: Bounds(high=58.0),
                             Temperature.HEATSINK: Bounds(0.0, 25.5)}
    assert str(limits) == "ccd min -25.0; fpga max 58.0; heatsink min 0.0 max 25.5"
    assert str(TemperatureLimits.from_section(None)) == "none"


@pytest.mark.parametrize(("section", "error", "match"), [
    ([58], TypeError, "must map camera components"),
    ({"gpu": {"max": 58}}, ValueError, "unknown component limits.temperatures.gpu"),
    ({"fpga": 58}, TypeError, "fpga must map min and/or max"),
    ({"fpga": {}}, TypeError, "fpga must map min and/or max"),
    ({"fpga": {"top": 58}}, ValueError, "unknown key limits.temperatures.fpga.top"),
    ({"fpga": {"max": "hot"}}, TypeError, "fpga.max must be a number"),
    ({"fpga": {"max": True}}, TypeError, "fpga.max must be a number"),
    ({"fpga": {"min": 58, "max": 58}}, ValueError, "min 58.0 must be below max 58.0"),
])
def test_limits_refused(section: Any, error: type[Exception], match: str) -> None:
    """A bad limits section names what is wrong."""
    with pytest.raises(error, match=match):
        TemperatureLimits.from_section(section)


def test_breaches() -> None:
    """Every reading outside its bounds is described; readings inside are not."""
    limits = TemperatureLimits.from_section({"ccd": {"min": 20}, "fpga": {"max": 30},
                                             "heatsink": {"max": 25}})
    assert limits.breaches(READINGS) == ["ccd 10.0 C below 20.0 C", "fpga 38.0 C above 30.0 C"]


@pytest.mark.parametrize(("section", "error", "match"), [
    ("fast", TypeError, "monitor must be a mapping"),
    ({"period_s": 1}, ValueError, "unknown key monitor.period_s"),
    ({"stall_s": "long"}, TypeError, "monitor.stall_s must be a number"),
    ({"temperature_period_s": 0}, ValueError, "temperature_period_s must be positive"),
])
def test_monitor_settings_refused(section: Any, error: type[Exception], match: str) -> None:
    """A bad monitor section names what is wrong."""
    with pytest.raises(error, match=match):
        MonitorSettings.from_section(section)


def test_monitor_settings() -> None:
    """Given values replace the defaults."""
    settings = MonitorSettings.from_section({"temperature_period_s": 2, "stall_s": 1.5})
    assert settings == MonitorSettings(temperature_period_s=2.0, stall_s=1.5)
    assert MonitorSettings.from_section(None) == MonitorSettings()


def test_frame_counter() -> None:
    """Rate comes from consecutive samples; age from the last change; a new stream restarts."""
    counter = FrameCounter()
    assert counter.age_s(0.0) is None
    counter.sample(100, 10.0)
    assert (counter.rate_hz, counter.age_s(10.5)) == (0.0, 0.5)
    counter.sample(600, 11.0)
    assert (counter.rate_hz, counter.age_s(11.0)) == (500.0, 0.0)
    counter.sample(600, 12.0)
    assert (counter.rate_hz, counter.age_s(13.0)) == (0.0, 2.0)
    counter.sample(700, 12.0)
    assert counter.rate_hz == 0.0
    counter.sample(800, 13.0)
    assert counter.rate_hz == 200.0
    counter.sample(3, 14.0)
    assert (counter.rate_hz, counter.age_s(14.0)) == (0.0, 0.0)
    counter.sample(None, 15.0)
    assert (counter.rate_hz, counter.age_s(15.0)) == (0.0, None)


@dataclasses.dataclass
class FakeProbe:
    """Camera readings the tests set, and the reasons the monitor tripped with."""

    connected: bool = True
    readings: dict[Temperature, float] | None = dataclasses.field(
        default_factory=lambda: dict(READINGS))
    streaming: bool = False
    count: int | None = None
    trips: list[str] = dataclasses.field(default_factory=list)

    def probe(self) -> CameraProbe:
        """The probe the monitor reads through."""
        return CameraProbe(connected=lambda: self.connected,
                           temperatures=lambda: self.readings,
                           streaming=lambda: self.streaming,
                           frame_count=lambda: self.count)


@pytest.fixture
def fake_probe() -> FakeProbe:
    """A connected camera inside every limit, not streaming."""
    return FakeProbe()


@pytest.fixture
def clock() -> list[float]:
    """A clock the test moves by hand."""
    return [100.0]


@pytest.fixture
def monitor(fake_probe: FakeProbe, clock: list[float]) -> Iterator[HealthMonitor]:
    """A running monitor with an FPGA limit, checking every few milliseconds."""
    health = HealthMonitor(fake_probe.probe(),
                           TemperatureLimits.from_section({"fpga": {"max": FPGA_LIMIT_C}}),
                           MonitorSettings(temperature_period_s=FAST_PERIOD_S, stall_s=1.0),
                           fake_probe.trips.append, LOGGER, clock=lambda: clock[0])
    assert health.status == NOT_CHECKED
    health.start()
    yield health
    health.stop()


def _advance(clock: list[float], seconds: float) -> None:
    clock[0] += seconds


def test_monitor_trips_once_and_latches(monitor: HealthMonitor, fake_probe: FakeProbe,
                                        clock: list[float]) -> None:
    """A reading over its limit trips once; the trip outlasts the reading."""
    _advance(clock, 1.0)
    wait_for(lambda: monitor.status == OK, "a first check")
    fake_probe.readings = {**READINGS, Temperature.FPGA: HOT_FPGA_C}
    _advance(clock, 1.0)
    wait_for(lambda: monitor.status.startswith("tripped"), "a trip")
    assert monitor.status == "tripped: fpga 60.0 C above 50.0 C"
    for _ in range(3):
        _advance(clock, 1.0)
    assert fake_probe.trips == ["fpga 60.0 C above 50.0 C"]
    fake_probe.readings = dict(READINGS)
    _advance(clock, 1.0)
    assert monitor.tripped


def test_clear_needs_readings_inside_limits(monitor: HealthMonitor, fake_probe: FakeProbe,
                                            clock: list[float]) -> None:
    """clear() is refused until every reading is inside its limits."""
    fake_probe.readings = {**READINGS, Temperature.FPGA: HOT_FPGA_C}
    _advance(clock, 1.0)
    wait_for(lambda: bool(monitor.tripped), "a trip")
    with pytest.raises(RuntimeError, match="still outside the limits: fpga 60.0 C"):
        monitor.clear()
    fake_probe.readings = None
    with pytest.raises(RuntimeError, match="did not report them"):
        monitor.clear()
    fake_probe.connected = False
    with pytest.raises(RuntimeError, match="not connected"):
        monitor.clear()
    fake_probe.connected = True
    fake_probe.readings = dict(READINGS)
    monitor.clear()
    assert monitor.status == OK


def test_unknown_states(monitor: HealthMonitor, fake_probe: FakeProbe,
                        clock: list[float]) -> None:
    """Without a connection or temperatures the health is unknown, never ok."""
    fake_probe.connected = False
    _advance(clock, 1.0)
    wait_for(lambda: monitor.status == "unknown: not connected", "a disconnected check")
    fake_probe.connected = True
    fake_probe.readings = None
    _advance(clock, 1.0)
    wait_for(lambda: monitor.status == "unknown: temperatures unavailable", "a failed read")


def test_stall_and_rate(monitor: HealthMonitor, fake_probe: FakeProbe,
                        clock: list[float]) -> None:
    """Frames that stop arriving while streaming read as a stall; not streaming has no age."""
    assert monitor.frame_age_s() is None
    fake_probe.streaming = True
    fake_probe.count = 10
    wait_for(lambda: monitor.frame_age_s() is not None, "a first frame sample")
    # Count first: a sample between the two lines would otherwise see the old count at the
    # new time, and no later sample would move the hand-held clock again
    fake_probe.count = 510
    _advance(clock, 1.0)
    wait_for(lambda: monitor.frame_rate_hz() > 0, "a frame rate")
    assert monitor.frame_rate_hz() == pytest.approx(500.0)
    _advance(clock, 2.0)
    wait_for(lambda: monitor.status.startswith("stalled"), "a stall")
    fake_probe.streaming = False
    wait_for(lambda: monitor.frame_rate_hz() == 0.0, "the rate to reset")
    assert monitor.status == OK


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_stopped_thread_is_reported(fake_probe: FakeProbe) -> None:
    """A monitor whose thread died says so rather than ok."""
    def broken() -> int | None:
        raise ZeroDivisionError("probe bug")

    probe = CameraProbe(connected=lambda: True, temperatures=lambda: READINGS,
                        streaming=lambda: True, frame_count=broken)
    health = HealthMonitor(probe, TemperatureLimits(), MonitorSettings(FAST_PERIOD_S),
                           fake_probe.trips.append, LOGGER)
    health.start()
    wait_for(lambda: health.status.startswith("failed"), "the thread to die")
    health.stop()


# The daemon, with limits and a fast monitor


@pytest.fixture
def hot_config(nuvu_config: dict[str, Any]) -> dict[str, Any]:
    """The test config with an FPGA limit and a monitor checking every few milliseconds."""
    return {**nuvu_config,
            "limits": {"temperatures": {"fpga": {"max": FPGA_LIMIT_C}},
                       "trip_target_temp": TRIP_TARGET_C},
            "monitor": {"temperature_period_s": FAST_PERIOD_S}}


@pytest.fixture
def watched(make_daemon: Callable[[dict[str, Any]], Any],
            hot_config: dict[str, Any]) -> Iterator[Started]:
    """A started daemon with the fast monitor; its monitor and grabber stop afterwards."""
    daemon = make_daemon(hot_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.monitor.stop()
    daemon.grabber.stop()


def _heat(camera: FakeCamera, kws: dict[str, Any]) -> None:
    camera.temperatures[Temperature.FPGA] = HOT_FPGA_C
    wait_for(lambda: str(get(kws["health"])).startswith("tripped"), "the limit to trip")
    # The trip makes the camera safe after it reports, on the monitor's thread
    wait_for(lambda: get(kws["isstreaming"]) is False, "streaming to stop")


def test_health_keywords_at_start(started: Started) -> None:
    """Without limits in the config nothing trips; frame figures need streaming."""
    _, kws = started
    assert get(kws["health"]) == NOT_CHECKED
    assert get(kws["temperaturelimits"]) == "none"
    assert get(kws["framerate"]) == 0.0
    reply = kws["frameage"].handle({})
    assert not reply["ok"] and "not streaming" in reply["error"]


def test_limit_makes_the_camera_safe(watched: Started, fake_camera: FakeCamera) -> None:
    """A temperature over its limit stops streaming and leaves the camera safe."""
    _, kws = watched
    wait_for(lambda: get(kws["health"]) == OK, "a first check")
    assert put(kws["isstreaming"], True)["ok"]
    fake_camera.make_unsafe()
    fake_camera.temperatures[CCD] = 10.0
    _heat(fake_camera, kws)
    assert get(kws["health"]) == f"tripped: fpga {HOT_FPGA_C:.1f} C above {FPGA_LIMIT_C:.1f} C"
    assert get(kws["isstreaming"]) is False
    assert not fake_camera.acquiring
    assert fake_camera.em_raw == 0
    assert fake_camera.shutter == SHUTTER_CLOSE
    assert get(kws["isconnected"]) is True


def test_trip_refuses_until_reset(watched: Started, fake_camera: FakeCamera) -> None:
    """While tripped, streaming and raising EM gain are refused; healthreset needs cool readings."""
    _, kws = watched
    _heat(fake_camera, kws)
    reply = put(kws["isstreaming"], True)
    assert not reply["ok"] and "temperature limit tripped" in reply["error"]
    fake_camera.temperatures[CCD] = -60.0
    reply = put(kws["emgain"], 10)
    assert not reply["ok"] and "cannot raise EM gain" in reply["error"]
    assert put(kws["emgain"], 1)["ok"]
    reply = put(kws["healthreset"], True)
    assert not reply["ok"] and "still outside the limits" in reply["error"]
    fake_camera.temperatures[Temperature.FPGA] = COOL_FPGA_C
    assert put(kws["healthreset"], True)["ok"]
    assert get(kws["health"]) == OK
    assert put(kws["isstreaming"], True)["ok"]


def test_trip_outlasts_a_reconnect(watched: Started, fake_camera: FakeCamera) -> None:
    """Disconnecting and connecting again does not clear a trip."""
    _, kws = watched
    _heat(fake_camera, kws)
    assert put(kws["isconnected"], False)["ok"]
    fake_camera.temperatures[Temperature.FPGA] = COOL_FPGA_C
    assert put(kws["isconnected"], True)["ok"]
    assert str(get(kws["health"])).startswith("tripped")


def test_trip_aims_the_camera_warm(watched: Started, fake_camera: FakeCamera) -> None:
    """A trip raises the target to the trip target; colder targets wait for healthreset."""
    _, kws = watched
    assert get(kws["triptargettemp"]) == TRIP_TARGET_C
    fake_camera.target = -60.0
    _heat(fake_camera, kws)
    wait_for(lambda: fake_camera.target == TRIP_TARGET_C, "the warm target")
    reply = put(kws["targettemp"], -40.0)
    assert not reply["ok"] and f"set a target below {TRIP_TARGET_C} C" in reply["error"]
    assert put(kws["targettemp"], TRIP_TARGET_C + 5)["ok"]
    fake_camera.temperatures[Temperature.FPGA] = COOL_FPGA_C
    assert put(kws["healthreset"], True)["ok"]
    assert put(kws["targettemp"], -40.0)["ok"]


def test_reconnect_after_a_trip_keeps_the_trip_target(
        make_daemon: Callable[[dict[str, Any]], Any], hot_config: dict[str, Any],
        fake_camera: FakeCamera) -> None:
    """A colder connect target gives way to the trip target while the trip lasts."""
    hot_config["limits"] = {**hot_config["limits"], "connect_target_temp": TRIP_TARGET_C - 10}
    daemon = make_daemon(hot_config)
    daemon.on_start()
    kws = keywords(daemon)
    try:
        assert fake_camera.target == TRIP_TARGET_C - 10
        _heat(fake_camera, kws)
        assert put(kws["isconnected"], False)["ok"]
        fake_camera.target = -44.99
        assert put(kws["isconnected"], True)["ok"]
        assert fake_camera.target == TRIP_TARGET_C
    finally:
        daemon.monitor.stop()
        daemon.grabber.stop()


def test_trip_keeps_a_warmer_target(watched: Started, fake_camera: FakeCamera) -> None:
    """A target already warmer than the trip target stays."""
    _, kws = watched
    fake_camera.target = TRIP_TARGET_C + 10
    _heat(fake_camera, kws)
    assert fake_camera.target == TRIP_TARGET_C + 10
    assert not [command for command in fake_camera.sent if command.startswith("tsp")]


def test_trip_target_defaults_to_the_warmup_target(started: Started) -> None:
    """Without limits.trip_target_temp a trip aims at the camera's warm-up target."""
    daemon, kws = started
    assert get(kws["triptargettemp"]) == daemon.camera.warmup_target_temp


@pytest.mark.parametrize(("section", "error", "match"), [
    ({"limits": {"temperatures": {"gpu": {"max": 1}}}}, ValueError, "unknown component"),
    ({"monitor": {"stall_s": -1}}, ValueError, "monitor.stall_s must be positive"),
    ({"limits": {"trip_target_temp": "warm"}}, TypeError, "trip_target_temp must be a number"),
    ({"limits": {"trip_target_temp": -70}}, ValueError, "below limits.min_target_temp"),
    ({"limits": {"temperatures": {"ccd": {"min": -25}}, "trip_target_temp": -30}},
     ValueError, "must be above the ccd minimum -25.0 C"),
])
def test_bad_health_config_stops_start(make_daemon: Callable[[dict[str, Any]], Any],
                                       nuvu_config: dict[str, Any], section: dict[str, Any],
                                       error: type[Exception], match: str) -> None:
    """A bad limits or monitor section stops the daemon at start."""
    with pytest.raises(error, match=match):
        make_daemon({**nuvu_config, **section}).on_start()
