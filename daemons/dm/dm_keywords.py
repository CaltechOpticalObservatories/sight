"""What each dm daemon keyword is: its kind, description, units, timeout and dict fields.

The daemon wires each keyword to its handlers with register(). The text libby describe shows
lives here as one list, so it can be read and edited beside the operator's keyword reference.
"""
import dataclasses
from collections.abc import Callable, Mapping
from string import Template
from types import MappingProxyType
from typing import Any, Final, Literal

from dm_shapes import PATTERNS, ROUTINES
from libby.keyword import Field
from libby.keyword_registry import KeywordRegistry

CONNECT_TIMEOUT_S: Final = 30.0
COMMAND_TIMEOUT_S: Final = 30.0
LIST_SEPARATOR: Final = ";"
ZERO_BIAS: Final = "zero"
# Filled in by register's substitutions, as the folder depends on the configured state_dir
SHAPE_FILES: Final = "shape_files"

PATTERN_PARAMETERS: Final = ("grid: row, column, spacing (all required); rows, columns: "
                             "indices (required); crosshair: width; edge: start, step; "
                             "letter_f: none")
ROUTINE_PARAMETERS: Final = ("flash_edge: amplitude, pause_s, iterations; turbulence: nolls "
                             "(required), amplitudes (standard deviations), rate_hz, "
                             "duration_s, seed")
CARD_CAVEAT: Final = ("Refused while connected or released (card.status_while_connected). "
                      "Reads the same with the driver box off, so it does not show the box "
                      "is on.")

Kind = Literal["bool", "int", "float", "string", "dict", "trigger"]


@dataclasses.dataclass(frozen=True)
class KeywordSpec:
    """How one keyword appears to libby, apart from the handlers the daemon gives it."""

    kind: Kind
    description: str
    timeout_s: float | None = None
    units: str | None = None
    fields: Mapping[str, Field] | None = None


def _write(description: str) -> KeywordSpec:
    """A trigger that runs a mirror command."""
    return KeywordSpec("trigger", f"{description} Write 1.", COMMAND_TIMEOUT_S)


KEYWORDS: Final[Mapping[str, KeywordSpec]] = MappingProxyType({
    # Daemon
    "isconnected": KeywordSpec(
        "bool", "Whether the daemon has the mirror open. Write true to open it (nothing is "
        "sent) or false to ramp to zero and close it; true is refused while released.",
        CONNECT_TIMEOUT_S),
    "status": KeywordSpec(
        "string", "One line: the mirror state, the lowest and highest actuator value as "
        "'min,max' (normalized: 0 is 0 V, 1 is vlim), the largest neighbor step and the last "
        "command. Example: 'holding: 0.2066,0.3757, largest neighbor step 0.138, last command "
        "flat mean250'."),
    "held": KeywordSpec(
        "string", "Only after an unclean stop (mirrorstate unconfirmed), when every command "
        "waits for it: write saved if the box stayed on and kept the last shape, zero if it "
        "was power-cycled. Reads unconfirmed or confirmed.", COMMAND_TIMEOUT_S),
    "safe": _write("Ramp every actuator to 0 V and stay connected; the same as zero."),
    "shutdown": KeywordSpec(
        "trigger", "Ramp to zero, close the mirror and stop this daemon; it stays stopped "
        "until the service is started again. Write 1."),
    # Identity
    "serialnumber": KeywordSpec("string", "Mirror serial number, from the driver config."),
    "configname": KeywordSpec(
        "string", "Name of the driver config in use, as the config gives it."),
    "actuators": KeywordSpec(
        "int", "Number of actuators, on the driver's actuator map; indices run from 0 to "
        "actuators - 1."),
    "vlim": KeywordSpec(
        "float", "Voltage a command of 1 gives, from BMC's profile. Every value is "
        "normalized: 0 is 0 V, 1 is vlim.", units="V"),
    # Limits
    "minimum": KeywordSpec(
        "float", "Lower soft limit, normalized; lower values in a command are clipped to it "
        "and counted in lastcommand."),
    "maximum": KeywordSpec(
        "float", "Upper soft limit, normalized; higher values in a command are clipped to it "
        "and counted in lastcommand."),
    "maxneighborstep": KeywordSpec(
        "float", "The guard: largest difference between grid neighbors a command may have "
        "after clipping, normalized. A command over it is refused and nothing is sent."),
    "rampstep": KeywordSpec(
        "float", "Largest change of any actuator in one ramp step, normalized; larger changes "
        "go out as several steps."),
    # Flats
    "flats": KeywordSpec(
        "string", f"Flat names to give flat or bias, from the driver config, separated by "
        f"'{LIST_SEPARATOR}'."),
    "defaultflat": KeywordSpec(
        "string", "The flat flatten ramps to, and the bias at start; empty without one."),
    "flatten": _write("Ramp to the default flat (defaultflat)."),
    "flat": KeywordSpec(
        "string", "Write a name from flats to ramp to that flat; reads the flat last applied, "
        "empty once any other command is sent.", COMMAND_TIMEOUT_S),
    # Whole-mirror commands
    "zero": _write("Ramp every actuator to 0 V."),
    "restore": _write("Ramp back to the shape held when the mirror last closed (disconnect, "
                      "service stop or release), for example after a restart."),
    # Shapes
    "shapes": KeywordSpec(
        "string", f"Shape names to give shape: saved with saveshape and versioned in the "
        f"driver repository, separated by '{LIST_SEPARATOR}'."),
    "shape": KeywordSpec(
        "string", f"Write a name from shapes, or an absolute path to a .npy (648 values or 28 "
        f"x 28) or .txt (648 values) file, to ramp to it; reads the shape last applied, empty "
        f"once any other command is sent. The service cannot read home folders or /tmp: use "
        f"${SHAPE_FILES}.", COMMAND_TIMEOUT_S),
    "command": KeywordSpec(
        "dict", "Write values to ramp to them; reads every actuator's value now, in actuator "
        "order.", COMMAND_TIMEOUT_S,
        fields={"values": Field("any", description="648 numbers in actuator order, or 28 rows "
                                                   "of 28, normalized"),
                "note": Field("string", required=False,
                              description="Why, kept in the history file")}),
    "actuator": KeywordSpec(
        "dict", "Ramp one actuator to an absolute value; the others keep theirs (unlike poke, "
        "which starts from the bias).", COMMAND_TIMEOUT_S,
        fields={"index": Field("int", description="Actuator number, from 0"),
                "value": Field("float", description="Absolute, normalized")}),
    "saveshape": KeywordSpec(
        "dict", "Save what the mirror holds now as a new shape, with a .json record of when "
        "and why; shape loads it back.",
        fields={"name": Field("string", description="Letters, digits, _ or -; a name already "
                                                    "used is refused"),
                "note": Field("string", required=False, description="What for")}),
    # Shapes on top of the bias
    "bias": KeywordSpec(
        "string", f"What poke, zernike, pattern and routines add to: a flat name or "
        f"'{ZERO_BIAS}'. Setting it moves nothing; a restart sets it back to the default "
        f"flat."),
    "poke": KeywordSpec(
        "string", f"Ramp to the bias plus amplitudes on single actuators, as "
        f"'actuator,amplitude' terms joined by '{LIST_SEPARATOR}', e.g. "
        f"'309,0.1{LIST_SEPARATOR}310,-0.05'; amplitudes normalized, the rest sit at the bias.",
        COMMAND_TIMEOUT_S),
    "zernike": KeywordSpec(
        "string", f"Ramp to the bias plus Zernike terms, as 'noll,amplitude' terms joined by "
        f"'{LIST_SEPARATOR}', e.g. '2,0.3' (tip) or '2,0.2{LIST_SEPARATOR}4,-0.1' (tip and "
        f"focus). Every term but piston is scaled to a peak-to-valley of 1, so the amplitude "
        f"is the peak-to-valley, normalized.", COMMAND_TIMEOUT_S),
    "pattern": KeywordSpec(
        "dict", 'Ramp to the bias plus amplitude on the actuators a driver pattern selects. '
        'Example: {"name": "grid", "amplitude": 0.1, "parameters": {"row": 0, "column": 0, '
        '"spacing": 2}}.', COMMAND_TIMEOUT_S,
        fields={"name": Field("string", description=", ".join(PATTERNS)),
                "amplitude": Field("float", description="Added to each actuator the pattern "
                                                        "selects, normalized"),
                "parameters": Field("any", required=False, description=PATTERN_PARAMETERS)}),
    # Routines
    "routine": KeywordSpec(
        "dict", 'Check every step of a routine on the bias against the guard, then run it in '
        'the background; any other command stops it where it is. Example: {"name": '
        '"turbulence", "parameters": {"nolls": [2, 3], "seed": 2}}.', COMMAND_TIMEOUT_S,
        fields={"name": Field("string", description=", ".join(ROUTINES)),
                "parameters": Field("any", required=False, description=ROUTINE_PARAMETERS)}),
    "routinestop": _write("Stop the running routine and ramp back to its bias."),
    "routinestatus": KeywordSpec(
        "string", "'idle', 'running <name>: step i of n' or how the last routine ended."),
    # Box status
    "cardstatus": KeywordSpec(
        "string", f"PCIe card registers, 'ok: ...' or 'problems: ...'. {CARD_CAVEAT}",
        COMMAND_TIMEOUT_S),
    "fiberlink": KeywordSpec(
        "bool", f"Card's fiber link register (channel and lane up). {CARD_CAVEAT}",
        COMMAND_TIMEOUT_S),
    "highvoltage": KeywordSpec(
        "bool", f"Card's high-voltage flag. {CARD_CAVEAT}", COMMAND_TIMEOUT_S),
    # Reports
    "mirrorstate": KeywordSpec(
        "string", "off (not open), zeroed (every actuator at 0 V), holding (a shape is on the "
        "mirror), unconfirmed (after an unclean stop, until held is written) or released (the "
        "fast control has it, until takeover)."),
    "lastcommand": KeywordSpec(
        "string", "What the daemon last sent, with how many values were clipped; poke, "
        "zernike and pattern end 'on <bias>'. Empty after connect until the first command."),
    "lastcommandtime": KeywordSpec(
        "string", "When the last command was sent, ISO 8601 UTC; empty until the first "
        "command."),
    "commandrange": KeywordSpec(
        "string", "Lowest and highest actuator value now, as 'min,max', normalized."),
    "atlimit": KeywordSpec(
        "int", "How many actuators sit at a soft limit (minimum or maximum)."),
    "neighborstep": KeywordSpec(
        "float", "Largest difference between grid neighbors now, normalized; the guard "
        "refuses commands over maxneighborstep."),
    "volts": KeywordSpec(
        "string", "Lowest and highest actuator voltage now, as 'min,max' in V: commandrange "
        "times vlim."),
    # Humidity interlock
    "humidity": KeywordSpec(
        "float", "Relative humidity at the mirror; reading it fails until a sensor is fitted.",
        units="%"),
    "humidityinterlock": KeywordSpec(
        "string", "Humidity interlock state; once a sensor is fitted, humidity at the limit "
        "zeroes the mirror."),
    # Handoff
    "release": _write("Hand the mirror to the fast control by handoffroute. Every command is "
                      "then refused, even after a restart, until takeover."),
    "takeover": KeywordSpec(
        "trigger", "Take the mirror back from the fast control: open it again without "
        "sending anything. Write 1.", CONNECT_TIMEOUT_S),
    "handoffroute": KeywordSpec(
        "string", "How release hands over, from handoff.route: close (ramp to zero and close "
        "the card) works; shared and close_no_zero are not built yet; undecided refuses "
        "release."),
})


def register(registry: KeywordRegistry, name: str, *,
             substitutions: Mapping[str, str] | None = None,
             **handlers: Callable[..., Any]) -> None:
    """Register keyword name from KEYWORDS with the daemon's handlers.

    handlers are the registry method's getter, setter, validator or action, passed through;
    substitutions fill $placeholders in the description.
    """
    spec = KEYWORDS[name]
    options: dict[str, Any] = {
        "description": Template(spec.description).safe_substitute(substitutions or {}),
        **handlers,
    }
    if spec.timeout_s is not None:
        options["timeout_s"] = spec.timeout_s
    if spec.units is not None:
        options["units"] = spec.units
    if spec.fields is not None:
        options["fields"] = dict(spec.fields)
    getattr(registry, spec.kind)(name, **options)
