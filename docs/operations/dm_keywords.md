# Mirror Keywords (`sg.dm`)

Every keyword of the deformable mirror daemon, what it takes and how to use it. For the
session itself (start of day, aligning, end of day) see {doc}`dm`.

Every keyword is `sg.dm.<keyword>`: read it with `libby show`, write it with
`libby modify`, on hesperus as `hespy`. `libby describe sg.dm.<keyword>` prints the same
description on the command line, with each field of a dict keyword. That text lives in
`daemons/dm/dm_keywords.py`; change it there and here together.

## Words used here

| Word | Meaning |
|---|---|
| **Normalized** | Every actuator value runs from 0 (0 V) to 1 (248 V, `vlim` in `settings`). All amplitudes, limits and ranges are in these units: 0.02 is about 5 V |
| **Zero** | Every actuator at 0 V. This is the safe state: `zero 1` puts the mirror there |
| **Flat** | A shape in the driver config that makes the mirror optically flat. `inst` is the instrument's flat and the default |
| **Shape** | A full mirror command stored as a file: saved by you with `saveshape`, or kept in the driver repository |
| **Bias** | The starting shape that `poke`, `zernike`, `pattern` and routines are added to: a flat name, or `zero`. Starts as `inst` and goes back to it on every restart |
| **Absolute** | Every command replaces the whole shape. Nothing accumulates: `zernike 2,0.1` twice is the same as once |
| **Clip** | Values outside the soft limits (0 to 0.98) are set to the limit, with a count in `status` (`clipped`) |
| **Guard** | A command where any two neighboring actuators differ by more than 0.15 is refused, and nothing is sent |
| **Ramp** | Every change goes out in steps of at most 0.05 per actuator, 10 ms apart, so nothing jumps |
| **Trigger** | A keyword that acts when written. Write `1` |
| **Release, fast control** | Handing the mirror to the real-time loop (the RTC's C++ program), which then drives it directly |

## Connection and state

| Keyword | Read or write | Value | What it does |
|---|---|---|---|
| `isconnected` | read, write | `true` or `false` | Whether the daemon has the mirror open. `true` connects and sends nothing; `false` ramps to zero and closes |
| `mirrorstate` | read | `off`, `zeroed`, `holding`, `unconfirmed`, `released` | One word for where the mirror stands (below) |
| `status` | read | JSON object | The state, value range, largest neighbor step and last command (below) |
| `held` | read, write | `saved` or `zero` | Only after a stop or crash left a shape: say what the box holds. Reads `none`, `unconfirmed`, or what you wrote |
| `zero` | trigger | `1` | Ramps every actuator to 0 V, the safe state, and stays connected |
| `shutdown` | trigger | `1` | Ramps to zero, closes and stops the daemon. It stays stopped until `sight start sg_dm` |
| `serialnumber` | read | `30CW009#052` | The mirror |
| `settings` | read | JSON object | The limits the daemon works to (below) |
| `uptime` | read | seconds | How long the daemon has run |
| `lasterror` | read, write | text | The last error the daemon logged. Write `null` to clear it |

| `mirrorstate` | Meaning | Next step |
|---|---|---|
| `off` | The daemon does not have the mirror open | `libby modify sg.dm.isconnected true` |
| `zeroed` | Every actuator at 0 V | Ready |
| `holding` | A shape is on the mirror; `status` says which | Carry on, or `zero 1` |
| `unconfirmed` | A stop or crash left a shape on the mirror; every command waits | `held saved` if the box stayed on, `held zero` if it was power-cycled |
| `released` | The real-time loop has the mirror; every command is refused | `takeover 1` once it is done |

### Reading `status`

```bash
libby show sg.dm.status
# sg.dm.status = {"state": "holding", "min": 0.3617, "max": 0.5562, "minvolts": 89.7,
#   "maxvolts": 137.9, "neighborstep": 0.1359, "atlimit": 0, "lastcommand": "flat inst",
#   "lastcommandtime": "2026-12-21T21:01:15.384+00:00", "clipped": 0}
```

| Field | Example | Meaning |
|---|---|---|
| `state` | `holding` | The same word as `mirrorstate` |
| `min`, `max` | `0.3617`, `0.5562` | The lowest and highest actuator value, normalized |
| `minvolts`, `maxvolts` | `89.7`, `137.9` | The same in volts |
| `neighborstep` | `0.1359` | The sharpest difference between neighbors now. A command is refused if it would go over 0.15 |
| `atlimit` | `0` | Actuators at the upper soft limit (0.98) |
| `lastcommand` | `flat inst` | What was last sent. `poke`, `zernike` and `pattern` end with `on <bias>`. Empty since connecting |
| `lastcommandtime` | ISO 8601, UTC | When it was sent |
| `clipped` | `0` | Values of the last command set to a soft limit |

Every field is always there. While the mirror cannot be read (`off`, `unconfirmed`,
`released`), the shape fields (`min` to `atlimit`) are `null`. BMC has no readback: every
value is what the daemon last sent, never a measurement.

### `settings`

```bash
libby show sg.dm.settings
# sg.dm.settings = {"name": "Sight DM", "serialnumber": "30CW009#052", "actuators": 648,
#   "vlim": 248.0, "minimum": 0.0, "maximum": 0.98, "maxneighborstep": 0.15,
#   "rampstep": 0.05, "defaultflat": "inst"}
```

| Field | Value | Meaning |
|---|---|---|
| `name` | `Sight DM` | The driver config in use |
| `serialnumber` | `30CW009#052` | The mirror |
| `actuators` | 648 | On a 28 x 28 grid, numbered from 0 |
| `vlim` | 248 V | The voltage a value of 1 gives |
| `minimum`, `maximum` | 0, 0.98 | Soft limits; values outside are clipped |
| `maxneighborstep` | 0.15 | The guard's limit |
| `rampstep` | 0.05 | Largest change per ramp step |
| `defaultflat` | `inst` | The bias at start |

## Flats

| Keyword | Read or write | Value | What it does |
|---|---|---|---|
| `flats` | read | names separated by `;` | The flats you can load: `bmc_basic`, `inst`, `mean250` to `mean700`, `quick` |
| `flat` | read, write | a name from `flats` | Write a name to ramp to that flat. Reads the flat last loaded, and is empty after any other command |

```bash
libby modify sg.dm.flat inst     # the instrument flat
libby modify sg.dm.flat mean400  # another flat by name
```

`bmc_basic` (BMC's factory flat) is always refused by the guard: its neighbor step is 0.241.

## Shapes on top of the bias

`poke`, `zernike` and `pattern` send the bias plus what you give, and every other actuator
sits at the bias.

| Keyword | Read or write | Value | What it does |
|---|---|---|---|
| `bias` | read, write | a flat name or `zero` | Sets what the next `poke`, `zernike`, `pattern` or routine is added to. Nothing moves when you set it |
| `zernike` | write | `noll,amplitude` terms joined by `;` | Bias plus Zernike terms. Each term except piston is scaled to a peak-to-valley of 1, so the amplitude is the peak-to-valley, normalized |
| `poke` | write | `actuator,amplitude` terms joined by `;` | Bias plus the amplitude on each named actuator (0 to 647) |
| `pattern` | write | `{"name", "amplitude", "parameters"}` | Bias plus the amplitude on each actuator the pattern selects |

Noll indices: 1 piston, 2 tip, 3 tilt, 4 focus, 5 and 6 astigmatism, 7 and 8 coma, 9 and 10
trefoil, 11 spherical.

| Pattern | Parameters | Selects |
|---|---|---|
| `letter_f` | none | A capital F, to check orientation |
| `crosshair` | `width` (default 2) | A centered cross |
| `edge` | `start` (default 0), `step` (default 1; use an odd step) | Every step-th edge actuator |
| `grid` | `row`, `column`, `spacing`, all required | One actuator per `spacing` x `spacing` block, at (`row`, `column`) in each |
| `rows` | `indices`, required: one row number or a list | Whole rows of the 28 x 28 grid |
| `columns` | `indices`, required: one column number or a list | Whole columns |

```bash
libby modify sg.dm.zernike 2,0.3  # tip
# tip, tilt and focus at once
libby modify sg.dm.zernike "2,0.2;3,-0.2;4,-0.15"
libby modify sg.dm.bias zero      # room for larger patterns
libby modify sg.dm.poke "309,0.1;310,-0.05"
libby modify sg.dm.pattern '{"name": "letter_f", "amplitude": 0.1}'
libby modify sg.dm.pattern '{"name": "grid", "amplitude": 0.1, "parameters": {"row": 0, "column": 0, "spacing": 2}}'
libby modify sg.dm.pattern '{"name": "rows", "amplitude": 0.1, "parameters": {"indices": [10, 17]}}'
libby modify sg.dm.bias inst      # back to the flat
```

On `inst` the flat already uses 0.136 of the 0.15 neighbor step: tip and tilt pass up to
about 0.5, focus from -0.32 to +0.13 (the table in {doc}`dm` gives every term), and
patterns that reach the edge only at about 0.01. Use `bias zero` for larger patterns.

## Whole-mirror commands

| Keyword | Read or write | Value | What it does |
|---|---|---|---|
| `zero` | trigger | `1` | Ramps every actuator to 0 V |
| `command` | read, write | `{"values": [...], "note": "why"}` | Write 648 values in actuator order or a 28 x 28 list; reads every actuator's value now. The note goes to the history file |
| `shapes` | read | names separated by `;` | Shapes you can load: your saved ones and those kept in the driver repository |
| `shape` | read, write | a name from `shapes`, or an absolute file path | Ramps to that shape. Reads the shape last loaded, and is empty after any other command |
| `saveshape` | write | `{"name": "aligned_dec18", "note": "why"}` | Saves what the mirror holds now. Names use letters, digits, `_` or `-`, and are never overwritten |
| `restore` | trigger | `1` | Ramps back to the shape held when the daemon last stopped or disconnected |

```bash
libby modify sg.dm.saveshape '{"name": "aligned_dec18", "note": "focus tweak for the WFS"}'
libby modify sg.dm.shape aligned_dec18
libby modify sg.dm.shape /var/lib/sight/dm/files/my_shape.npy
libby modify sg.dm.restore 1  # after a reboot or a power cycle
```

Shape files: `.npy` with 648 values or a 28 x 28 surface, or `.txt` with 648 values. Put
them in `/var/lib/sight/dm/files/`, which the daemon creates at start: it cannot read home
folders or `/tmp`. Saved shapes are in `/var/lib/sight/dm/shapes/`, each with a `.json`
record of when and why.

## Routines (motion over time)

| Keyword | Read or write | Value | What it does |
|---|---|---|---|
| `routine` | write | `{"name", "parameters"}` | Checks every step against the guard, then runs in the background on the bias |
| `routinestatus` | read | text | `idle`, `running <name>: step i of n`, or how it ended |
| `routinestop` | trigger | `1` | Stops the routine and ramps back to the bias |

| Routine | Parameters (defaults) | Does |
|---|---|---|
| `flash_edge` | `amplitude` (-0.05), `pause_s` (0.3), `iterations` (20) | Alternates two interleaved sets of edge actuators; 12 s at the defaults |
| `turbulence` | `nolls` (required), `amplitudes` (0.002), `rate_hz` (5), `duration_s` (10), `seed` (none) | Random Zernike sums; each amplitude is a standard deviation, one value or one per Noll index. The same seed repeats a run |

```bash
libby modify sg.dm.routine '{"name": "flash_edge"}'
libby modify sg.dm.routine '{"name": "turbulence", "parameters": {"nolls": [2, 3, 4], "amplitudes": [0.1, 0.1, 0.03], "rate_hz": 5, "duration_s": 20, "seed": 2}}'
libby show sg.dm.routinestatus
libby modify sg.dm.routinestop 1
```

Any other command stops a running routine where it is. A routine has at most 3000 steps. If
any step would break the guard, the whole routine is refused before anything moves; try
another seed or smaller amplitudes.

## Handing over to the real-time loop

| Keyword | Read or write | Value | What it does |
|---|---|---|---|
| `release` | trigger | `1` | Ramps to zero and closes the mirror so the real-time loop can open it. Every command is refused until `takeover`, even after a restart |
| `takeover` | trigger | `1` | Opens the mirror again without sending anything. Fails while the real-time loop still has it |

## Box status

| Keyword | Read | Says |
|---|---|---|
| `cardstatus` | JSON object | The PCIe card's status registers. Refused while connected |

```bash
libby show sg.dm.cardstatus
# sg.dm.cardstatus = {"ok": true, "problems": [], "hardware": "v2000_6.0",
#   "fiber": {"value": "0x00000018", "set": ["channel_up", "lane_up"]},
#   "hv": {"value": "0x00000001", "set": ["hv_on"]}, "kilo": {"value": "0x00000000", "set": []}}
```

`ok` is `true` when `problems` is empty. The fiber link is up when `fiber` has `channel_up`
and `lane_up`; `hv` has `hv_on` while high voltage is on. The card registers read the same
with the driver box on or off, so they do not show whether the box is on. Look at the
mirror or the pupil camera instead.

## Scripts

Every keyword works the same from a script as by hand. Two rules make them easy to use:

- **Wait on single values.** `libby waitfor` compares one keyword with one value, so the
  states a script waits on are single words: `isconnected`, `mirrorstate`, `held`, `flat`,
  `shape`, `bias` and `routinestatus`.
- **Read reports as JSON.** `status`, `settings` and `cardstatus` are JSON objects whose
  fields are always present. `libby show --json` puts the object under `value`.

```bash
libby waitfor --timeout 30 '$sg.dm.mirrorstate == zeroed'
libby show --json sg.dm.status | jq .value.neighborstep
libby waitfor --timeout 60 '$sg.dm.routinestatus == "done flash_edge"'
```

From Python, `Client.from_config(self_id="my_script")` (from `libby.client`) gives a
client whose `get("sg.dm.status")` returns the object as a dict. A refused write exits with
code 2 on the command line and raises `libby.errors.KeywordError` in Python, so a script
stops at the first refusal.

## Habits

- Start and end with `libby show sg.dm.status`, and finish with `zero 1`.
- Scripts give their own client name after the subcommand:
  `libby modify --self-id align_script sg.dm.zernike "4,0.02"`. Commands started at the same
  instant under the default name can time out.
- After a refusal nothing has moved: read the reason, lower the amplitude, or go back to
  `bias inst`.
- After "request timed out", check `status` before repeating: the command may still have
  reached the mirror. If `status` answers but one keyword always times out, the name is
  wrong: libby does not answer unknown keywords, but `libby describe sg.dm.<name>` says
  "unknown keyword".
