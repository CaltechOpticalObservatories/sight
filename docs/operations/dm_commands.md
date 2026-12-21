# Mirror Command Sheet (`sg.dm`)

Every command for the deformable mirror, ready to copy. Each keyword's format is on {doc}`dm_keywords`, and the session from start to end of day on {doc}`dm`.

Run everything on hesperus as `hespy`. Keep `sight logs sg_dm -f` open in a second terminal to watch each command and its ramp.

## Part 1: the demo, act by act

**Setup** (box on, light lined up)
```bash
who                               # nobody else on the mirror
sight status sg_dm                # active, enabled
libby show sg.dm.status           # should read zeroed
libby modify sg.dm.zernike 2,0.3  # check the spot moves
libby modify sg.dm.zero 1
```

**Act 1: the daemon owns the mirror**
```bash
sight status
libby list sg.dm.%
libby show sg.dm.status
libby describe sg.dm.zernike
libby modify sg.dm.flatten 1
libby show sg.dm.status  # holding ... flat inst
```

**Act 2: steering**
```bash
libby modify sg.dm.zernike 2,0.3
libby modify sg.dm.zernike 2,-0.3
libby modify sg.dm.zernike 3,0.3
libby modify sg.dm.zernike 3,-0.3
```
Circle, twice round:
```bash
for i in 1 2; do for z in "2,0.30;3,0.00" "2,0.21;3,0.21" "2,0.00;3,0.30" "2,-0.21;3,0.21" \
    "2,-0.30;3,0.00" "2,-0.21;3,-0.21" "2,0.00;3,-0.30" "2,0.21;3,-0.21"; do
  libby modify sg.dm.zernike "$z"; sleep 0.5; done; done
```

**Act 3: shaping**
```bash
libby modify sg.dm.zernike 4,-0.3
libby modify sg.dm.zernike 4,0.1
libby modify sg.dm.zernike 5,0.3
libby modify sg.dm.zernike "2,0.2;3,-0.2;4,-0.15"
libby show sg.dm.lastcommand
```

**Act 4: single actuators and patterns**
```bash
libby modify sg.dm.bias zero
libby modify sg.dm.poke 309,0.14
libby modify sg.dm.pattern '{"name": "letter_f", "amplitude": 0.14}'
libby modify sg.dm.pattern '{"name": "crosshair", "amplitude": 0.14}'
libby show sg.dm.status
libby modify sg.dm.bias inst
libby modify sg.dm.flatten 1
```

**Act 5: motion over time**
```bash
libby modify sg.dm.routine '{"name": "turbulence", "parameters": {"nolls": [2, 3, 4], "amplitudes": [0.1, 0.1, 0.03], "rate_hz": 5, "duration_s": 20, "seed": 2}}'
libby show sg.dm.routinestatus    # repeat until it reads done
libby modify sg.dm.routine '{"name": "flash_edge", "parameters": {"amplitude": -0.08}}'
libby modify sg.dm.routinestop 1  # after a few seconds
```

**Act 6: the safety layer** (both are refused on purpose)
```bash
libby modify sg.dm.flat bmc_basic
libby modify sg.dm.poke 309,0.3
```

**Act 7: save, recall, survive a restart**
```bash
libby modify sg.dm.zernike "2,0.2;3,-0.2;4,-0.15"
libby modify sg.dm.saveshape '{"name": "demo_dec17", "note": "demo shape"}'
libby modify sg.dm.zero 1
libby modify sg.dm.shape demo_dec17
sight restart sg_dm
libby show sg.dm.status  # zeroed (wait ~5 s if it times out)
libby modify sg.dm.restore 1
```

**Act 8 (optional): hand over to the real-time loop**
```bash
libby modify sg.dm.release 1
libby modify sg.dm.flatten 1  # refused: released
libby modify sg.dm.takeover 1
libby show sg.dm.mirrorstate
```

**Close**
```bash
libby modify sg.dm.zero 1
libby show sg.dm.status
```

## Part 2: commanding the DM on your own

You can experiment freely. Every shape is checked before it moves: if any two neighboring actuators would differ by more than 0.15, the command is refused and nothing is sent. Values are clipped to 0 to 0.98, and every change ramps in steps of 0.05 or less. Each command replaces the whole shape.

### Looking (nothing moves)
| Command | What it tells you |
|---|---|
| `libby show sg.dm.status` | State, value range, largest neighbor step and last command, in one line |
| `libby show sg.dm.lastcommand` | What was last sent, and how many values were clipped |
| `libby show sg.dm.mirrorstate` | `zeroed`, `holding`, `released`, `unconfirmed` or `off` |
| `libby show sg.dm.commandrange` | Lowest and highest value on the mirror (0 to 1) |
| `libby show sg.dm.volts` | The same range in volts (1 = 248 V) |
| `libby show sg.dm.neighborstep` | Largest neighbor difference now (the limit is 0.15) |
| `libby show sg.dm.flats` | Flat names you can load |
| `libby show sg.dm.shapes` | Saved shape names |
| `libby show sg.dm.routinestatus` | Whether a routine is running and its progress |
| `libby list sg.dm.%` | Every keyword |
| `libby describe sg.dm.<keyword>` | What a keyword does and what it accepts |

### Whole-mirror shapes
| Command | What it does |
|---|---|
| `libby modify sg.dm.zero 1` | Ramps every actuator to 0 V. This is the safe "stop" |
| `libby modify sg.dm.flatten 1` | Ramps to the instrument flat (`inst`) |
| `libby modify sg.dm.flat <name>` | Loads a flat from `flats`. `bmc_basic` is refused on purpose |
| `libby modify sg.dm.shape <name>` | Loads a saved shape, or a file at an absolute path under `/var/lib/sight/dm/files/` |
| `libby modify sg.dm.restore 1` | Brings back the shape held when the daemon last stopped |

### Shapes on top of the base
`zernike`, `poke` and `pattern` add to the base shape. The base starts as `inst`, the instrument flat.

| Command | What it does |
|---|---|
| `libby modify sg.dm.bias zero` | Uses 0 V as the base, which leaves room for larger patterns |
| `libby modify sg.dm.bias inst` | Goes back to the flat as the base |
| `libby modify sg.dm.zernike 2,0.3` | Tip. 3 is tilt, 4 is focus, 5 and 6 are astigmatism, 7 and 8 are coma |
| `libby modify sg.dm.zernike "2,0.2;3,-0.2;4,-0.15"` | Several terms at once, separated by `;` |
| `libby modify sg.dm.poke 309,0.1` | Raises one actuator (0 to 647) above the base; the others sit at the base |
| `libby modify sg.dm.poke "309,0.1;310,-0.05"` | Several actuators at once |
| `libby modify sg.dm.pattern '{"name": "letter_f", "amplitude": 0.1}'` | A pattern: `grid`, `rows`, `columns`, `crosshair`, `letter_f` or `edge`. `grid`, `rows` and `columns` also need `"parameters"`: see the `grid` line under Things to try |
| `libby modify sg.dm.actuator '{"index": 309, "value": 0.4}'` | Sets one actuator to an absolute value and leaves the rest unchanged |

Amplitudes for Zernike terms 2 to 8 are peak-to-valley, where 1 is the full range. On `inst`, tip and tilt are clean up to about 0.5 (recheck before using that). On the zero base, patterns pass at 0.14. On `inst`, patterns that reach the edge only pass at about 0.01.

### Motion
| Command | What it does |
|---|---|
| `libby modify sg.dm.routine '{"name": "flash_edge"}'` | The edge actuators flash for about 12 s |
| `libby modify sg.dm.routine '{"name": "turbulence", "parameters": {...}}'` | Random Zernikes over time: `nolls`, `amplitudes`, `rate_hz`, `duration_s`, `seed` |
| `libby modify sg.dm.routinestop 1` | Stops a routine and ramps back to the base |

Any other command also stops a running routine, leaving the mirror wherever the routine was when it stopped. For turbulence, keep seed 2, which was checked; seeds 1 and 3 also pass, but another seed may be refused.

### Saving and handing over
| Command | What it does |
|---|---|
| `libby modify sg.dm.saveshape '{"name": "my_shape", "note": "why"}'` | Saves what the mirror holds now. Names are never overwritten, so use a new one each time |
| `libby modify sg.dm.release 1` | Ramps to zero and releases the mirror to the real-time loop |
| `libby modify sg.dm.takeover 1` | Takes the mirror back without sending anything |
| `libby modify sg.dm.held saved` / `held zero` | Only after a crash: tells the daemon whether the box kept its shape or was power-cycled |

### Things to try on your own
```bash
libby modify sg.dm.flatten 1
# tip in growing steps
for a in 0.1 0.2 0.3 0.4; do libby modify sg.dm.zernike 2,$a; sleep 1; done
libby modify sg.dm.zernike 6,0.3  # the other astigmatism
libby modify sg.dm.zernike 7,0.2  # coma
libby modify sg.dm.bias zero
libby modify sg.dm.pattern '{"name": "grid", "amplitude": 0.1, "parameters": {"row": 0, "column": 0, "spacing": 2}}'
libby modify sg.dm.pattern '{"name": "edge", "amplitude": 0.1}'
libby modify sg.dm.bias inst
libby modify sg.dm.zero 1
```
The values in Part 1 were checked against the limits. Those in "Things to try" were not, so one may be refused, which is harmless: read the message and lower the amplitude.

### Habits
- Start and end with `libby show sg.dm.status`, and finish with `zero 1`.
- If two terminals send commands at once, add `--self-id <name>` after the subcommand (`libby modify --self-id me sg.dm.zero 1`). Otherwise about one in three simultaneous commands times out.
- If you change the base with `bias zero`, set it back with `bias inst` when you're done. A restart also resets it to `inst`.
- If anything looks wrong, run `libby modify sg.dm.zero 1`.
