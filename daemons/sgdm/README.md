# BMC DM daemon quickstart

`sgdm/bmc` drives the Sight deformable mirror (BMC kilo-DM `30CW009#052`, 648 actuators)
for alignment and calibration. The full guide, from switching the driver box on to ending a
session, is the [BMC mirror page](https://caltechopticalobservatories.github.io/sight/operations/bmc.html)
(`docs/operations/bmc.md`).

Every command goes through two safety checks:

- **Guard:** a shape whose neighboring actuators differ by more than 0.15 is refused with
  the reason, and nothing is sent.
- **Ramp:** a change goes out in steps of at most 0.05 per actuator.

Stopping the daemon ramps the mirror to zero and closes the card.

Commands are 0 to 1, where 1 is `vlim` (248 V) and the soft limit is 0.98. Every command
replaces the whole shape. `poke`, `zernike` and `pattern` add to the bias, which is the
`inst` flat unless you set it.

## Start, check, stop

Log in as `hespy@sight.caltech.edu`, as the
[operations quickstart](https://caltechopticalobservatories.github.io/sight/operations/quickstart.html)
describes.

```bash
sight status sgdm_bmc                      # active: the daemon is running and holds the card
sight logs sgdm_bmc -f                     # one line per command, with its range and steps
libby show sgdm.bmc.status                 # e.g. "zeroed: 0.0000,0.0000, ..."
libby modify sgdm.bmc.flatten 1            # ramp to the inst flat
libby modify sgdm.bmc.zero 1               # ramp to 0 V
```

## Basic controls

| Keyword | Does |
|---|---|
| `flatten` | Ramp to the default flat (`inst`) |
| `flat NAME` | Ramp to a listed flat (`libby show sgdm.bmc.flats`) |
| `zero` / `safe` | Ramp to 0 V |
| `restore` | Ramp back to the shape held when the mirror last closed |
| `zernike`, `poke`, `pattern` | Add Zernikes, single actuators or a test pattern to the bias |
| `shape NAME` | Ramp to a saved shape, or an absolute `.npy` or `.txt` path |
| `saveshape` | Save what the mirror holds: `'{"name": "aligned_dec17", "note": "why"}'` |
| `bias` | What `poke`, `zernike` and `pattern` add to: a flat name, or `zero` |
| `status`, `mirrorstate`, `lastcommand` | What the daemon last sent; BMC has no readback |

All commands are `libby modify sgdm.bmc.<keyword> <value>`. Every keyword:
`libby list sgdm.bmc.%` and `libby describe sgdm.bmc.<keyword>`.

## When something is refused

The reason prints with the refusal, and nothing moves. Common ones:

- "largest neighbor step ... exceeds maxneighborstep": the shape is too sharp; use a
  smaller amplitude or the `zero` bias.
- "not connected": `libby modify sgdm.bmc.isconnected true`.
- "released to the fast control; takeover first": the RTC has the mirror;
  `libby modify sgdm.bmc.takeover 1` when it is done.
- "the last session did not close cleanly": the daemon crashed holding a shape. If the
  box stayed on, `libby modify sgdm.bmc.held saved`; if it was power-cycled since,
  `libby modify sgdm.bmc.held zero`. Commands work again after either.

More: `bmc_build/testing.rst` (how the daemon is tested, known issues) and the module
docstring of `daemons/sgdm/bmc`.
