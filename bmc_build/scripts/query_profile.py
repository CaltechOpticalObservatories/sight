"""Profile query: the SDK reads BMC's profile from the config folder without opening the card

Points the SDK at the bring-up config's folder as connect() does, then asks open_dm for the
profile only (BMC_DEV_ID_QUERY_PROFILE): the SDK reads the profile, counts the cards by
opening and closing their device nodes, and returns ERR_NO_HW before it opens one. A
control query against an empty folder must fail to find the profile. close_dm is never
called, and a mirror that never opened is not closed by the SDK's destructor, so nothing
is written to the card.
"""

import sys
import tempfile
from pathlib import Path

import bmc  # pylint: disable=import-error  # BMC's SDK, on PYTHONPATH through run.sh
import bringup
from bmc_dm import DMConfig


def query(folder: Path, serial: str) -> tuple[int, str]:
    """Return open_dm's status and message for a profile-only open with folder as the
    profiles, maps and calibrations folder"""
    device = bmc.BmcDm()
    for setter in (device.set_profiles_path, device.set_maps_path, device.set_calibrations_path):
        if (status := setter(str(folder))) != bmc.NO_ERR:
            return status, f"setting {folder}: {device.error_string(status)}"
    if (status := device.set_device_id(bmc.BMC_DEV_ID_QUERY_PROFILE)) != bmc.NO_ERR:
        return status, f"set_device_id: {device.error_string(status)}"
    status = device.open_dm(serial)
    return status, device.error_string(status)


def main() -> int:
    """Query the real profile and the empty-folder control, check both and report"""
    config = DMConfig.load(bringup.BUNDLE)
    serial = config.serial_number or ""
    folder = bringup.BUNDLE.parent
    status, message = query(folder, serial)
    print(f"query_profile: {serial} from {folder}: {status} {message!r}", flush=True)
    problems = []
    if status != bmc.ERR_NO_HW:
        problems.append(f"expected ERR_NO_HW ({bmc.ERR_NO_HW}), got {status}: {message}")
    with tempfile.TemporaryDirectory() as empty:
        control, control_message = query(Path(empty), serial)
    print(f"query_profile: control, empty folder: {control} {control_message!r}", flush=True)
    if control != bmc.ERR_OPENFILE:
        problems.append(f"control: expected ERR_OPENFILE ({bmc.ERR_OPENFILE}), got {control}")
    report = {
        "serial": serial,
        "folder": str(folder),
        "status": status,
        "message": message,
        "control": control,
        "control_message": control_message,
    }
    return bringup.finish("query_profile", report, problems)


if __name__ == "__main__":
    sys.exit(main())
