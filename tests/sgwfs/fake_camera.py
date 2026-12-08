"""The driver's simulated Nuvu serial shell, plus a power switch and refused commands."""
from nuvu_grabber import grabber_shape
from nuvu_serial import FRAME_BUFFER_BYTES_LINES
from nuvu_serial.serial_line import encode_reply
from nuvu_serial.simulator import SimulatedCamera

# What edttake takes from the camera, as the daemon expects it
FRAME_SHAPE = grabber_shape(FRAME_BUFFER_BYTES_LINES)
CCD = 0
SHUTTER_OPEN = 2
SHUTTER_CLOSE = -2


class FakeCamera(SimulatedCamera):
    """A SimulatedCamera that can be off, and can answer ERROR to chosen commands.

    Off, it takes commands and never answers, as the real camera behind a powered EDT board.
    """

    def __init__(self) -> None:
        super().__init__()
        self.powered = True
        # Command names (first word) the camera answers with ERROR
        self.refused: set[str] = set()

    def write(self, command: str) -> None:
        """Take a command; answer as the camera would, ERROR if refused, nothing if off."""
        if self.powered and command.split()[0] not in self.refused:
            super().write(command)
            return
        self._ignore(command)

    def write_bytes(self, data: bytes) -> None:
        """Take a sequencer upload; refused as its command name (ssva), nothing if off."""
        if self.powered and data.split(maxsplit=1)[0].decode() not in self.refused:
            super().write_bytes(data)
            return
        self._ignore(repr(data))

    def _ignore(self, record: str) -> None:
        self.sent.append(record)
        if self.powered:
            self.pending += encode_reply([], ok=False)

    def make_unsafe(self) -> None:
        """Cold CCD, EM gain 50, shutter open and reading out."""
        self.temperatures[CCD] = -60.0
        self.em_raw = self.em_gain = 50
        self.shutter = SHUTTER_OPEN
        self.acquiring = True
