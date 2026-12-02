"""Warm-up before power-off: the SDK warms the detector while a thread watches the CCD.

Below -60 C the detector must not warm up on its own, so the camera is powered off only once
the CCD is at or above its safe shutdown temperature. Warming takes minutes, longer than a
keyword reply may take, hence the thread.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from enum import StrEnum
from typing import Final

POLL_S: Final = 2.0
# Warming from -85 C (liquid cooling) to -60 C takes minutes; half an hour means the SDK is not
# warming the detector
TIMEOUT_S: Final = 1800.0
SECONDS_PER_MINUTE: Final = 60


class WarmupState(StrEnum):
    """Where the warm-up is."""

    IDLE = "idle"
    WARMING = "warming"
    READY = "ready to power off"
    FAILED = "failed"


class Warmup:
    """Starts the SDK's warm-up and watches the CCD until it is safe to power off."""

    def __init__(self, prepare_shutdown: Callable[[], bool],
                 ccd_temperature: Callable[[], float | None],
                 safe_temperature: Callable[[], float | None],
                 logger: logging.Logger) -> None:
        self._prepare_shutdown = prepare_shutdown
        self._ccd_temperature = ccd_temperature
        self._safe_temperature = safe_temperature
        self._logger = logger
        # One attribute, so the handler thread never sees a state with another's detail
        self._report = (WarmupState.IDLE, "")
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    @property
    def status(self) -> str:
        """The state, with the CCD and safe temperatures or a reason when there are any."""
        state, detail = self._report
        return f"{state}: {detail}" if detail else str(state)

    @property
    def warming(self) -> bool:
        """True while the warm-up is being watched."""
        return self._report[0] is WarmupState.WARMING

    def start(self) -> None:
        """Ask the SDK to warm the detector and start watching the CCD."""
        if self.warming:
            return
        self.reset()
        if not self._prepare_shutdown():
            raise RuntimeError("camera did not start warming up; see the daemon log")
        self._logger.info("Warming the detector for power-off")
        self._report = (WarmupState.WARMING, "started")
        self._thread = threading.Thread(target=self._watch, name="nuvu-warmup", daemon=True)
        self._thread.start()

    def stop(self, why: str) -> None:
        """Stop watching; a warm-up not yet done is reported as failed, with why."""
        self._join()
        if self.warming:
            self._report = (WarmupState.FAILED, f"stopped watching before the CCD was safe ({why})")
            self._logger.warning("Warm-up %s", self.status)

    def reset(self) -> None:
        """Stop watching and forget the outcome, e.g. once the camera may cool again."""
        self._join()
        self._report = (WarmupState.IDLE, "")

    def _join(self) -> None:
        if self._thread is None:
            return
        self._stopping.set()
        self._thread.join()
        self._thread = None
        self._stopping.clear()

    def _watch(self) -> None:
        deadline = time.monotonic() + TIMEOUT_S
        while not self._safe_now():
            if time.monotonic() > deadline:
                minutes = TIMEOUT_S / SECONDS_PER_MINUTE
                reason = f"CCD still too cold after {minutes:.0f} min ({self._report[1]})"
                self._report = (WarmupState.FAILED, reason)
                self._logger.error("Warm-up %s", self.status)
                return
            if self._stopping.wait(POLL_S):
                return
        self._logger.info("Warm-up %s", self.status)

    def _safe_now(self) -> bool:
        ccd, safe = self._ccd_temperature(), self._safe_temperature()
        # An unknown temperature is never taken as safe
        if ccd is None or safe is None:
            self._report = (WarmupState.WARMING, "CCD or safe shutdown temperature unavailable")
            return False
        temperatures = f"CCD {ccd:.1f} C, safe from {safe:.1f} C"
        if ccd >= safe:
            self._report = (WarmupState.READY, temperatures)
            return True
        self._report = (WarmupState.WARMING, temperatures)
        return False
