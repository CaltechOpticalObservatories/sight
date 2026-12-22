# Deformable mirror daemon (`sg.dm`) quickstart

`sg.dm` drives the Sight deformable mirror (BMC kilo-DM `30CW009#052`, 648 actuators)
for alignment and calibration. The full guide, from switching the driver box on to ending a
session, is the [mirror page](https://caltechopticalobservatories.github.io/sight/operations/dm.html)
(`docs/operations/dm.md`).

Every command goes through two safety checks:

- **Guard:** a shape whose neighboring actuators differ by more than 0.15 is refused with
  the reason, and nothing is sent.
- **Ramp:** a change goes out in steps of at most 0.05 per actuator.

Stopping or restarting the daemon leaves the mirror as it is. Every case that zeroes it is
listed in "When the mirror goes to zero" in `docs/operations/dm.md`.

Commands are 0 to 1, where 1 is 248 V (`vlim` in `settings`) and the soft limit is 0.98.
Zeroed actuators (0 V) are safe. Every command
replaces the whole shape. `poke`, `zernike` and `pattern` add to the bias, which is the
`inst` flat unless you set it.

## Start, check, stop

Log in as `hespy@sight.caltech.edu`, as the
[operations quickstart](https://caltechopticalobservatories.github.io/sight/operations/quickstart.html)
describes.

```bash
sight status sg_dm         # active: the daemon is running and holds the card
sight logs sg_dm -f        # one line per command, with its range and steps
libby show sg.dm.mirrorstate  # zeroed, holding, off, unconfirmed or released
libby show sg.dm.status    # range, neighbor step and last command, as JSON
libby modify sg.dm.flat inst  # ramp to the inst flat
libby modify sg.dm.zero 1  # ramp to 0 V
```

## Basic controls

| Keyword | Does |
|---|---|
| `flat NAME` | Ramp to a listed flat (`libby show sg.dm.flats`); `inst` is the default |
| `zero` | Ramp to 0 V, the safe state |
| `restore` | Ramp back to the shape held when the mirror last closed |
| `zernike`, `poke`, `pattern` | Add Zernikes, single actuators or a test pattern to the bias |
| `shape NAME` | Ramp to a saved shape, or an absolute `.npy` or `.txt` path |
| `saveshape` | Save what the mirror holds: `'{"name": "aligned_dec17", "note": "why"}'` |
| `bias` | What `poke`, `zernike` and `pattern` add to: a flat name, or `zero` |
| `status`, `mirrorstate` | What the mirror holds and the daemon last sent; BMC has no readback |
| `settings` | Soft limits, guard, ramp, `vlim` and default flat |

All commands are `libby modify sg.dm.<keyword> <value>`. Every keyword:
`libby list sg.dm.%` and `libby describe sg.dm.<keyword>`.

For scripts: wait on the single-value keywords (`libby waitfor '$sg.dm.mirrorstate ==
zeroed'`), and read fields of `status`, `settings` and `cardstatus` from
`libby show --json`; their fields are always present, null where they do not apply.

## When something is refused

The reason prints with the refusal, and nothing moves. Common ones:

- "largest neighbor step ... exceeds the guard's 0.15": the shape is too sharp; use a
  smaller amplitude or the `zero` bias.
- "not connected": `libby modify sg.dm.isconnected true`.
- "released to the fast control; takeover first": the RTC has the mirror;
  `libby modify sg.dm.takeover 1` when it is done.
- "the last session left the mirror holding a shape": a stop or crash left it. If the
  box stayed on, `libby modify sg.dm.held saved`; if it was power-cycled since,
  `libby modify sg.dm.held zero`. Commands work again after either.

More: `bmc_build/testing.rst` (how the daemon is tested, known issues) and the module
docstring of `daemons/dm/dm`.
