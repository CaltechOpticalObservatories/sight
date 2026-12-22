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


def _shape(kind: Literal["float", "int"], description: str, units: str | None = None) -> Field:
    """A status field about the shape held, null while the mirror cannot be read."""
    return Field(kind, units=units, description=description, nullable=True)


KEYWORDS: Final[Mapping[str, KeywordSpec]] = MappingProxyType({
    # Daemon and mirror
    "isconnected": KeywordSpec(
        "bool", "Whether the daemon has the mirror open. Write true to open it (nothing is "
        "sent) or false to ramp to zero and close it; true is refused while released.",
        CONNECT_TIMEOUT_S),
    "status": KeywordSpec(
        "dict", "Snapshot of the mirror, one JSON object with every field always "
        "present; the shape fields are null while it cannot be read (off, unconfirmed, "
        "released). Values are normalized: 0 is 0 V, 1 is settings.vlim.",
        fields={
            "state": Field("string", description="As mirrorstate"),
            "min": _shape("float", "Lowest actuator value, normalized"),
            "max": _shape("float", "Highest actuator value, normalized"),
            "minvolts": _shape("float", "min times vlim", units="V"),
            "maxvolts": _shape("float", "max times vlim", units="V"),
            "neighborstep": _shape("float", "Largest difference between grid neighbors, "
                                            "normalized"),
            "atlimit": _shape("int", "Actuators at a nonzero soft limit"),
            "lastcommand": Field("string", description="What the daemon last sent; poke, "
                                                       "zernike and pattern end 'on <bias>'; "
                                                       "empty since connect"),
            "lastcommandtime": Field("string", description="When it was sent, ISO 8601 UTC; "
                                                           "empty since connect"),
            "clipped": Field("int", description="Values of the last command clipped to the "
                                                "soft limits"),
        }),
    "mirrorstate": KeywordSpec(
        "string", "off (not open), zeroed (every actuator at 0 V), holding (a shape is on the "
        "mirror), unconfirmed (a stop or crash left a shape, until held is written) or "
        "released (the fast control has it, until takeover)."),
    "held": KeywordSpec(
        "string", "Only after a stop or crash left a shape (mirrorstate unconfirmed), when every "
        "command waits for it: write saved if the box stayed on and kept it, zero if it "
        "was power-cycled. Reads none after a clean start, unconfirmed until written, then "
        "what was written.", COMMAND_TIMEOUT_S),
    "zero": _write("Ramp every actuator to 0 V, which is safe, and stay connected."),
    "shutdown": KeywordSpec(
        "trigger", "Ramp to zero, close the mirror and stop this daemon; it stays stopped "
        "until the service is started again. Write 1."),
    "serialnumber": KeywordSpec("string", "Mirror serial number, from the driver config."),
    "settings": KeywordSpec(
        "dict", "What the daemon works to, from the driver config and the daemon "
        "config.",
        fields={
            "name": Field("string", description="Driver config name"),
            "serialnumber": Field("string", description="Mirror serial number"),
            "actuators": Field("int", description="Actuator count; indices run from 0"),
            "vlim": Field("float", units="V", description="Voltage a command of 1 gives"),
            "minimum": Field("float", description="Lower soft limit, normalized"),
            "maximum": Field("float", description="Upper soft limit, normalized"),
            "maxneighborstep": Field("float", description="The guard: commands with a larger "
                                                          "neighbor step are refused"),
            "rampstep": Field("float", description="Largest change of any actuator per ramp "
                                                   "step"),
            "defaultflat": Field("string", description="Bias at start; empty without one"),
        }),
    "cardstatus": KeywordSpec(
        "dict", f"PCIe card registers from bmc_ltest -i. {CARD_CAVEAT}",
        COMMAND_TIMEOUT_S,
        fields={
            "ok": Field("bool", description="True when problems is empty"),
            "problems": Field("any", description="List of what is wrong, empty when ok"),
            "hardware": Field("string", description="Hardware revision"),
            "fiber": Field("any", description='{"value": hex, "set": [bits]}; channel_up and '
                                              'lane_up mean the fiber link is up'),
            "hv": Field("any", description='{"value": hex, "set": [bits]}; hv_on means high '
                                           'voltage is on'),
            "kilo": Field("any", description='{"value": hex, "set": [bits]}'),
        }),
    "flats": KeywordSpec(
        "string", f"Flat names to give flat or bias, from the driver config, separated by "
        f"'{LIST_SEPARATOR}'."),
    "flat": KeywordSpec(
        "string", "Write a name from flats to ramp to that flat; reads the flat last applied, "
        "empty once any other command is sent.", COMMAND_TIMEOUT_S),
    "shapes": KeywordSpec(
        "string", f"Shape names to give shape: saved with saveshape and versioned in the "
        f"driver repository, separated by '{LIST_SEPARATOR}'."),
    "shape": KeywordSpec(
        "string", f"Write a name from shapes, or an absolute path to a .npy (648 values or 28 "
        f"x 28) or .txt (648 values) file, to ramp to it; reads the shape last applied, empty "
        f"once any other command is sent. The service cannot read home folders or /tmp: use "
        f"${SHAPE_FILES}.", COMMAND_TIMEOUT_S),
    "saveshape": KeywordSpec(
        "dict", "Save what the mirror holds now as a new shape, with a .json record of when "
        "and why; shape loads it back.",
        fields={"name": Field("string", description="Letters, digits, _ or -; a name already "
                                                    "used is refused"),
                "note": Field("string", required=False, description="What for")}),
    "restore": _write("Ramp back to the shape held when the mirror last closed (disconnect "
                      "or release), or after a stop or crash the shape still held."),
    "command": KeywordSpec(
        "dict", "Write values to ramp to them; reads every actuator's value now, in actuator "
        "order.", COMMAND_TIMEOUT_S,
        fields={"values": Field("any", description="648 numbers in actuator order, or 28 rows "
                                                   "of 28, normalized"),
                "note": Field("string", required=False,
                              description="Why, kept in the history file")}),
    # Shapes on top of the bias
    "bias": KeywordSpec(
        "string", f"What poke, zernike, pattern and routines add to: a flat name or "
        f"'{ZERO_BIAS}'. Setting it moves nothing; a restart sets it back to the default "
        f"flat (in settings)."),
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
    # Handoff
    "release": _write("Hand the mirror to the fast control (handoff.route in the daemon "
                      "config). Every command is then refused, even after a restart, until "
                      "takeover."),
    "takeover": KeywordSpec(
        "trigger", "Take the mirror back from the fast control: open it again without "
        "sending anything. Write 1.", CONNECT_TIMEOUT_S),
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
