"""Read-only status of the BMC PCIe card and the driver box behind it, for the DM daemon.

Runs BMC's bmc_ltest with -i only: that option reads registers, while its others write them
(pokes, zeroing, sequences). Decodes the fiber, high-voltage and kilo status bits the way
bmc_build's card_status.py does; bmc_build is the frozen record of the bring-up, so the
decoding is kept here as well.
"""
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

LTEST: Final = Path("/opt/Boston Micromachines/sys/bin/bmc_ltest")
LTEST_TIMEOUT_S: Final = 10.0
# BMC's design ID, the top 16 bits of the hardware revision register
DESIGN_ID: Final = "v2000"
# Status register bits, least significant first (bmc_mdlib.h); the SFP module is present
# while its bit is clear
REGISTERS: Final = {
    "fiber": ("sfp_absent", "sfp_tx_fault", "loss_of_light", "channel_up", "lane_up",
              "soft_error", "hard_error"),
    "hv": ("hv_on", "data_dropped", "dacs_busy", "error_since_power_on"),
    "kilo": ("dac_overflow", "bad_address", "fifo_half_full"),
}
# One line each in bmc_ltest -i output (DoInfo in bmc_ltest.c)
_LINES: Final = {
    "boards": r"we detect (\d+) boards",
    "hw_rev": r"HW  rev: '([^']*)'",
    "fiber": r"fiber:\s+(0x[0-9A-Fa-f]+)",
    "hv": r"HVAcc:\s+(0x[0-9A-Fa-f]+)",
    "kilo": r"Kilo:\s+(0x[0-9A-Fa-f]+)",
}
# bmc_ltest prefixes failures with "ERR: "; the library prints these instead of a version
_ERROR_MARKERS: Final = ("ERR:", "--no driver--", "--invalid driver--")


@dataclass(frozen=True)
class CardStatus:
    """One bmc_ltest -i reading: its raw values, the set status bits and any problems."""

    values: dict[str, str]
    flags: dict[str, frozenset[str]]
    problems: tuple[str, ...]

    def flag(self, register: str, bit: str) -> bool:
        """Return whether a status bit is set.

        Raises:
            RuntimeError: if the reading had no such register
        """
        if register not in self.flags:
            raise RuntimeError(f"bmc_ltest reported no {register} register")
        return bit in self.flags[register]

    def summary(self) -> str:
        """Return the reading as one line, 'ok: ...' or 'problems: ...; ...'."""
        registers = [f"{register} {self.values[register]} ({self._bits(register)})"
                     for register in REGISTERS if register in self.flags]
        reading = ", ".join([f"hardware {self.values.get('hw_rev', '?')}", *registers])
        if self.problems:
            return f"problems: {'; '.join(self.problems)}; {reading}"
        return f"ok: {reading}"

    def _bits(self, register: str) -> str:
        bits = [bit for bit in REGISTERS[register] if bit in self.flags[register]]
        return ", ".join(bits) or "clear"


@dataclass(frozen=True)
class CardReader:
    """How the daemon reads the card: which bmc_ltest, which board, and when."""

    ltest: Path
    board: int
    timeout_s: float
    while_connected: bool

    def read(self) -> CardStatus:
        """Run bmc_ltest -b board -i once and decode it (see read)."""
        return read(self.ltest, self.board, self.timeout_s)


def parse(text: str) -> CardStatus:
    """Decode bmc_ltest -i output and list what is wrong with it."""
    values = {name: match.group(1).strip() for name, pattern in _LINES.items()
              if (match := re.search(pattern, text, re.MULTILINE))}
    flags = {register: frozenset(bit for index, bit in enumerate(bits)
                                 if int(values[register], 16) >> index & 1)
             for register, bits in REGISTERS.items() if register in values}
    problems = [line.strip() for line in text.splitlines()
                if any(marker in line for marker in _ERROR_MARKERS)]
    problems += [f"no {name} line" for name in _LINES if name not in values]
    if values.get("boards", "1") != "1":
        problems.append(f"{values['boards']} boards, expected 1")
    if not values.get("hw_rev", DESIGN_ID).startswith(DESIGN_ID):
        problems.append(f"hardware revision {values['hw_rev']!r} is not BMC's design {DESIGN_ID}")
    return CardStatus(values, flags, tuple(problems))


def read(ltest: Path, board: int, timeout_s: float = LTEST_TIMEOUT_S) -> CardStatus:
    """Run bmc_ltest -b board -i and decode it.

    Raises:
        RuntimeError: if bmc_ltest is missing, fails or times out
    """
    try:
        result = subprocess.run([str(ltest), "-b", str(board), "-i"], capture_output=True,
                                text=True, timeout=timeout_s, check=True)
    except FileNotFoundError as error:
        raise RuntimeError(f"bmc_ltest is not installed at {ltest}") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"bmc_ltest gave no answer in {timeout_s} s") from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"bmc_ltest failed with exit {error.returncode}: "
                           f"{error.stderr.strip() or error.stdout.strip()}") from error
    return parse(result.stdout)
