"""Health monitor for the Nuvu camera daemon: temperature limits, frame rate and frame age.

A thread reads the camera's temperatures on a fixed period and the stream's frame counter
about once a second. A temperature outside its limit trips the monitor: it calls the
daemon's trip action once, which makes the camera safe, and stays tripped until clear()
finds every temperature back inside its limits. A trip does not end with the daemon's
connection, only with clear() or a daemon restart.
"""
from __future__ import annotations

import dataclasses
import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, Final

from nuvu_serial import Temperature

DEFAULT_TEMPERATURE_PERIOD_S: Final = 10.0
DEFAULT_STALL_S: Final = 5.0
FRAME_SAMPLE_PERIOD_S: Final = 1.0
LOWER: Final = "min"
UPPER: Final = "max"
OK: Final = "ok"
NOT_CHECKED: Final = "unknown: not checked yet"
NOT_CONNECTED: Final = "unknown: not connected"
NO_TEMPERATURES: Final = "unknown: temperatures unavailable"
MONITOR_STOPPED: Final = "failed: health monitor stopped; see the daemon log"


def component_label(component: Temperature) -> str:
    """Name of a component as the config and messages spell it, e.g. power_supply."""
    return component.name.lower()


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{where} must be a number, got {value!r}")
    return float(value)


@dataclasses.dataclass(frozen=True)
class Bounds:
    """Coldest and warmest temperature a component may reach; None leaves that side open."""

    low: float | None = None
    high: float | None = None

    def breach(self, value: float) -> str | None:
        """Describe how value is outside the bounds, or return None."""
        if self.low is not None and value < self.low:
            return f"{value:.1f} C below {self.low:.1f} C"
        if self.high is not None and value > self.high:
            return f"{value:.1f} C above {self.high:.1f} C"
        return None

    def __str__(self) -> str:
        sides = ((LOWER, self.low), (UPPER, self.high))
        return " ".join(f"{name} {value:.1f}" for name, value in sides if value is not None)


def _bounds(where: str, entry: Any) -> Bounds:
    if not isinstance(entry, Mapping) or not entry:
        raise TypeError(f"{where} must map {LOWER} and/or {UPPER} to a temperature in C")
    if unknown := set(entry) - {LOWER, UPPER}:
        raise ValueError(f"unknown key {where}.{sorted(unknown)[0]}")
    low, high = (None if entry.get(side) is None else _number(entry[side], f"{where}.{side}")
                 for side in (LOWER, UPPER))
    if low is not None and high is not None and low >= high:
        raise ValueError(f"{where}: {LOWER} {low} must be below {UPPER} {high}")
    return Bounds(low, high)


@dataclasses.dataclass(frozen=True)
class TemperatureLimits:
    """Bounds per camera component; a reading outside them makes the camera safe."""

    bounds: Mapping[Temperature, Bounds] = dataclasses.field(default_factory=dict)

    @classmethod
    def from_section(cls, section: Any, where: str = "limits.temperatures"
                     ) -> TemperatureLimits:
        """Build from a mapping like {fpga: {max: 58}, ccd: {min: -25}}; None means no limits.

        :raises TypeError: on a value of the wrong type
        :raises ValueError: on an unknown component or key, or a min not below its max
        """
        if section is None:
            return cls()
        if not isinstance(section, Mapping):
            raise TypeError(f"{where} must map camera components to their bounds")
        components = {component_label(component): component for component in Temperature}
        bounds: dict[Temperature, Bounds] = {}
        for name, entry in section.items():
            if name not in components:
                raise ValueError(f"unknown component {where}.{name}; expected one of "
                                 f"{', '.join(components)}")
            bounds[components[name]] = _bounds(f"{where}.{name}", entry)
        return cls(bounds)

    def breaches(self, readings: Mapping[Temperature, float]) -> list[str]:
        """Describe every reading outside its bounds, e.g. 'fpga 59.0 C above 58.0 C'."""
        return [f"{component_label(component)} {problem}"
                for component, bounds in self.bounds.items()
                if (problem := bounds.breach(readings[component])) is not None]

    def __str__(self) -> str:
        if not self.bounds:
            return "none"
        return "; ".join(f"{component_label(component)} {bounds}"
                         for component, bounds in self.bounds.items())


@dataclasses.dataclass(frozen=True)
class MonitorSettings:
    """How often the monitor reads temperatures, and how long without a frame is a stall."""

    temperature_period_s: float = DEFAULT_TEMPERATURE_PERIOD_S
    stall_s: float = DEFAULT_STALL_S

    @classmethod
    def from_section(cls, section: Any, where: str = "monitor") -> MonitorSettings:
        """Build from the monitor config section; None keeps the defaults.

        :raises TypeError: on a value of the wrong type
        :raises ValueError: on an unknown key or a period that is not positive
        """
        if section is None:
            return cls()
        if not isinstance(section, Mapping):
            raise TypeError(f"{where} must be a mapping")
        fields = {field.name for field in dataclasses.fields(cls)}
        if unknown := set(section) - fields:
            raise ValueError(f"unknown key {where}.{sorted(unknown)[0]}")
        values = {name: _number(value, f"{where}.{name}") for name, value in section.items()}
        for name, value in values.items():
            if value <= 0:
                raise ValueError(f"{where}.{name} must be positive, got {value}")
        return cls(**values)


class FrameCounter:
    """Frame rate and time since the last new frame, from samples of a frame counter."""

    def __init__(self) -> None:
        self._last: tuple[int, float] | None = None
        self._changed_at: float | None = None
        self.rate_hz = 0.0

    def sample(self, count: int | None, now: float) -> None:
        """Take the counter's value at time now (s); None means there is no stream."""
        if count is None:
            self.reset()
            return
        last = self._last
        if last is None or count < last[0]:
            # A first sample, or a new stream: nothing to compare with yet, and the time
            # without frames counts from here
            self._changed_at = now
            self.rate_hz = 0.0
        elif now <= last[1]:
            # No time has passed, so there is no rate; keep the earlier sample to measure from
            return
        else:
            self.rate_hz = (count - last[0]) / (now - last[1])
            if count != last[0]:
                self._changed_at = now
        self._last = (count, now)

    def age_s(self, now: float) -> float | None:
        """Seconds since the counter last advanced, or None before any sample."""
        return None if self._changed_at is None else now - self._changed_at

    def reset(self) -> None:
        """Forget every sample."""
        self._last = None
        self._changed_at = None
        self.rate_hz = 0.0


@dataclasses.dataclass(frozen=True)
class CameraProbe:
    """What the monitor reads, supplied by the daemon."""

    connected: Callable[[], bool]
    temperatures: Callable[[], Mapping[Temperature, float] | None]
    streaming: Callable[[], bool]
    frame_count: Callable[[], int | None]


class HealthMonitor:  # pylint: disable=too-many-instance-attributes
    """Watches temperatures and frames on a thread, and trips on a temperature limit."""

    def __init__(self, probe: CameraProbe, limits: TemperatureLimits,  # pylint: disable=too-many-arguments
                 settings: MonitorSettings, trip: Callable[[str], None],
                 logger: logging.Logger, *, clock: Callable[[], float] = time.monotonic
                 ) -> None:
        """Set up; start() begins watching.

        :param trip: called on the monitor's thread, once per trip, with the reason
        """
        self.limits = limits
        self.settings = settings
        self._probe = probe
        self._trip = trip
        self._logger = logger
        self._clock = clock
        self._lock = threading.Lock()
        self._tripped = ""
        self._temperature_state = NOT_CHECKED
        self._frames = FrameCounter()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def tripped(self) -> str:
        """Why the monitor tripped; empty if it has not."""
        return self._tripped

    @property
    def status(self) -> str:
        """'ok', 'tripped: <reason>', 'stalled: <age>', 'unknown: <why>' or 'failed: <why>'."""
        if self._tripped:
            return f"tripped: {self._tripped}"
        if self._thread is not None and not self._thread.is_alive():
            return MONITOR_STOPPED
        if self._temperature_state != OK:
            return self._temperature_state
        age = self.frame_age_s()
        if age is not None and age > self.settings.stall_s:
            return f"stalled: no new frame for {age:.1f} s"
        return OK

    def frame_rate_hz(self) -> float:
        """Frames per second over the last sample period; 0 while not streaming."""
        with self._lock:
            return self._frames.rate_hz

    def frame_age_s(self) -> float | None:
        """Seconds since the last new frame while streaming, else None."""
        if not self._probe.streaming():
            return None
        with self._lock:
            return self._frames.age_s(self._clock())

    def start(self) -> None:
        """Start watching on a thread; the first temperature check comes after one period."""
        if self._thread is not None:
            return
        self._stopping.clear()
        self._thread = threading.Thread(target=self._run, name="nuvu-health", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop watching. Never call it while holding a lock the trip action takes."""
        thread, self._thread = self._thread, None
        if thread is not None:
            self._stopping.set()
            thread.join()

    def clear(self) -> None:
        """End a trip once every temperature reads inside its limits.

        :raises RuntimeError: if not connected, the temperatures are unavailable, or one is
            still outside its limits
        """
        if not self._tripped:
            return
        if not self._probe.connected():
            raise RuntimeError("cannot check the temperatures: not connected to the camera")
        readings = self._probe.temperatures()
        if readings is None:
            raise RuntimeError("cannot check the temperatures: camera did not report them")
        if breaches := self.limits.breaches(readings):
            raise RuntimeError(f"still outside the limits: {'; '.join(breaches)}")
        self._logger.info("Health trip cleared (%s)", self._tripped)
        self._tripped = ""
        self._temperature_state = OK

    def _run(self) -> None:
        period = self.settings.temperature_period_s
        next_check = self._clock() + period
        while not self._stopping.wait(min(FRAME_SAMPLE_PERIOD_S, period)):
            now = self._clock()
            self._sample_frames(now)
            if now >= next_check:
                next_check = now + period
                self._check_temperatures()

    def _sample_frames(self, now: float) -> None:
        count = self._probe.frame_count() if self._probe.streaming() else None
        with self._lock:
            self._frames.sample(count, now)

    def _check_temperatures(self) -> None:
        if not self._probe.connected():
            self._temperature_state = NOT_CONNECTED
            return
        readings = self._probe.temperatures()
        if readings is None:
            self._temperature_state = NO_TEMPERATURES
            return
        self._temperature_state = OK
        breaches = self.limits.breaches(readings)
        if not breaches or self._tripped:
            return
        self._tripped = "; ".join(breaches)
        self._logger.error("Temperature limit: %s; making the camera safe", self._tripped)
        self._trip(self._tripped)
