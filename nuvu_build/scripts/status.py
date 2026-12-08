"""Read-only camera report: enumeration, identity, readout modes, every getter and range.

Checks the SDK, the EDT plugin and the camera without the daemon. It takes the channel lock
the daemon holds while connected, so it refuses to run until the daemon is disconnected or
stopped. Sends no setters besides the readout mode 1 that connect() selects, disconnects on
every exit, and writes the report as JSON to logs/.
Exit status: 0 on success, 1 if no camera was found or the connection failed.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from nuvu import NuvuCamera, Temperature, VersionType
from nuvu.errors import error_name
from nuvu_serial import ChannelLock
from nuvu_serial.serial_line import LOCK_DIRECTORY

LOGS = Path(__file__).resolve().parent.parent / "logs"
# The camera is on unit 0, Camera Link channel 0; channel 1 is a floating input
DEFAULT_UNIT = 0
DEFAULT_CHANNEL = 0

CameraFactory = Callable[[Path], NuvuCamera]


def default_factory(logfile: Path) -> NuvuCamera:
    """Create the real driver, logging to the console and to logfile."""
    return NuvuCamera(log=True, logfile=str(logfile))


def collect(camera: NuvuCamera) -> dict[str, object]:
    """Query every read-only value the driver offers."""
    em_available = camera.is_em_gain_available()
    temperatures: dict[str, float | None] = {
        component.name.lower(): camera.get_temperature(component) for component in Temperature}
    temperatures["target"] = camera.get_target_temperature(camera_request=True)
    return {
        "identity": {"serial": camera.serial_number, "model": camera.model,
                     "detector": camera.get_detector_type(), "unit": camera.unit,
                     "channel": camera.channel,
                     "versions": {version.name.lower(): camera.get_version(version)
                                  for version in VersionType}},
        "readout_modes": camera.get_readout_modes(),
        "readout_mode": camera.get_readout_mode(),
        "size": camera.get_size(),
        "grabber_buffer_bytes_lines": camera.get_frame_grabber_buffer_size(),
        "grabber_data_region": camera.get_frame_grabber_data_region(),
        "readout_pixel_depth_bits": camera.get_readout_pixel_depth(),
        "readout_taps": camera.get_readout_tap_count(),
        "camera_link_mode": camera.get_camera_link_mode(),
        "binning": camera.get_binning(),
        "readout_time_ms": camera.get_readout_time(),
        "framerate_hz": camera.get_framerate(),
        "exposure_ms": camera.get_exposure_time(camera_request=True),
        "waiting_ms": camera.get_waiting_time(camera_request=True),
        "timeout_ms": camera.get_timeout(),
        "trigger_mode": camera.get_trigger_mode(camera_request=True),
        "shutter_mode": camera.get_shutter_mode(camera_request=True),
        "acquiring": camera.is_acquiring(),
        "em_gain_available": em_available,
        "em_gain": camera.get_em_gain(camera_request=True) if em_available else None,
        "em_gain_range": camera.get_em_gain_range(),
        "em_gain_temp_range_c": camera.get_calibrated_em_gain_temp_range(),
        "analog_gain": camera.get_analog_gain(camera_request=True),
        "analog_gain_range": camera.get_analog_gain_range(),
        "analog_offset": camera.get_analog_offset(camera_request=True),
        "analog_offset_range": camera.get_analog_offset_range(),
        "temperatures_c": temperatures,
        "target_range_c": camera.get_target_temperature_range(),
        "safe_shutdown_c": camera.get_safe_shutdown_temperature(),
    }


def report(args: argparse.Namespace, factory: CameraFactory, stamp: str) -> dict[str, object]:
    """Return the report, or raise RuntimeError if no camera was found or it did not open."""
    try:
        with ChannelLock(args.unit, args.channel, LOCK_DIRECTORY):
            return _report(args, factory, stamp)
    except OSError as error:
        raise RuntimeError(f"{error}; disconnect or stop the daemon first") from error


def _report(args: argparse.Namespace, factory: CameraFactory, stamp: str) -> dict[str, object]:
    cameras = factory(LOGS / f"status_list_{stamp}.log").list_cameras()
    print("cameras:", cameras, flush=True)
    if not cameras:
        raise RuntimeError("no camera found")
    camera = factory(LOGS / f"status_{stamp}.log")
    camera.connect(args.unit, args.channel)
    try:
        if not camera.is_connected():
            raise RuntimeError(f"connect failed: {error_name(camera.status)} ({camera.status})")
        return {"utc": stamp, "cameras": cameras, **collect(camera)}
    finally:
        if camera.is_connected():
            camera.disconnect()


def main(argv: list[str] | None = None, factory: CameraFactory = default_factory) -> int:
    """Run the report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unit", type=int, default=DEFAULT_UNIT, help="SDK unit")
    parser.add_argument("--channel", type=int, default=DEFAULT_CHANNEL,
                        help="channel on the board")
    args = parser.parse_args(argv)
    LOGS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    try:
        result = report(args, factory, stamp)
    except RuntimeError as error:
        print(error, flush=True)
        return 1
    path = LOGS / f"status_{stamp}.json"
    text = json.dumps(result, indent=2, default=str)
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
