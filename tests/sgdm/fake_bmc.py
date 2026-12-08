"""A stand-in for the BMC DM-SDK's Python module, bmc, for the DM daemon tests."""
from pathlib import Path
from typing import ClassVar, Final

NO_ERR: Final = 0
EXECUTABLE: Final = 0o755
SIGHT_CONFIG: Final = (Path(__file__).resolve().parents[2] / "src" / "sight" / "driver" / "bmc_dm"
                       / "configs" / "sight" / "sight.toml")


class FakeBmcDm:
    """Stand-in for bmc.BmcDm that records what it is sent and counts closes."""

    actuator_count: ClassVar[int] = 648
    instances: ClassVar[list["FakeBmcDm"]] = []

    def __init__(self) -> None:
        self.sent: list[list[float]] = []
        self.close_count = 0
        self.calls_after_close = 0
        self.instances.append(self)

    def set_profiles_path(self, _path: str) -> int:
        """Accept the profiles folder."""
        return self._call()

    def set_maps_path(self, _path: str) -> int:
        """Accept the maps folder."""
        return self._call()

    def set_calibrations_path(self, _path: str) -> int:
        """Accept the calibrations folder."""
        return self._call()

    def set_device_id(self, _device_id: int) -> int:
        """Accept the PCIe card."""
        return self._call()

    def open_dm(self, _serial_number: str) -> int:
        """Open the mirror."""
        return self._call()

    def num_actuators(self) -> int:
        """Return the actuator count."""
        self._call()
        return self.actuator_count

    def send_data(self, data: list[float]) -> int:
        """Record a command."""
        self.sent.append(data)
        return self._call()

    def get_actuator_data(self) -> list[float]:
        """Return the last command, or zeros before any, like the SDK."""
        self._call()
        return self.sent[-1] if self.sent else [0.0] * self.actuator_count

    def close_dm(self) -> int:
        """Count the close."""
        self.close_count += 1
        return NO_ERR

    def error_string(self, status: int) -> str:
        """Return a message naming the status code."""
        return f"fake error {status}"

    def _call(self) -> int:
        # The real SDK crashes on any call after close_dm
        if self.close_count:
            self.calls_after_close += 1
        return NO_ERR


def ltest_output(*, fiber: int = 0b11000, hv: int = 0b1, hw_rev: str = "v2000_6.0") -> str:
    """Return bmc_ltest -i output in its real format; by default the link is up and HV on."""
    return (
        "DoInfo: we detect 1 boards\n"
        "  lib rev: 'v2.03'\n"
        "  drv rev: 'v2.03'\n"
        f"  HW  rev: '{hw_rev}'\n"
        "  HVA:      2 'KILO1024'\n"
        "  orien:    0 'normal'\n"
        f"  fiber:    0x{fiber:08X}\n"
        f"  HVAcc:    0x{hv:08X}\n"
        "  Kilo:     0x00000000\n"
        "  seqRate:  0.000000\n"
    )


def write_ltest(folder: Path, output: str, *, delay_s: float = 0.0) -> Path:
    """Write a stub bmc_ltest that prints output for -b 0 -i and fails on anything else."""
    (folder / "output.txt").write_text(output, encoding="utf-8")
    stub = folder / "bmc_ltest"
    stub.write_text(f'#!/bin/sh\n[ "$*" = "-b 0 -i" ] || exit 99\nsleep {delay_s}\n'
                    f'cat "{folder / "output.txt"}"\n', encoding="utf-8")
    stub.chmod(EXECUTABLE)
    return stub
