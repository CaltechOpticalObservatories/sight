# BMC DM daemon quickstart

`sgdm/bmc` drives the Sight deformable mirror (BMC kilo-DM `30CW009#052`, 648 actuators)
for alignment and calibration. Every command goes through two safety checks:

- **Guard:** a shape whose neighboring actuators differ by more than 0.15 is refused with
  the reason, and nothing is sent.
- **Ramp:** a change goes out in steps of at most 0.05 per actuator.

Stopping the daemon ramps the mirror to zero and closes the card.

Commands are 0 to 1, where 1 is `vlim` (248 V) and the soft limit is 0.98. Every command
replaces the whole shape. `poke`, `zernike` and `pattern` add to the bias, which is the
`inst` flat unless you set it.

## Setup

The `libby` command line needs the broker login once per account; see "Controlling the
camera" in `nuvu_build/testing.rst` (the same `~/.libby/cli_config.yaml` works here).

## Start, check, stop

```bash
sight start sgdm_bmc                       # connects and sends nothing; the mirror stays as it is
sight status sgdm_bmc
sight logs sgdm_bmc -f                     # one line per command, with its range and steps
libby show sgdm.bmc.status                 # e.g. "holding: 0.3617,0.5562, ... last command flat inst"
libby modify sgdm.bmc.safe 1               # ramp to zero now
sight stop sgdm_bmc                        # ramp to zero, close the card
```

## Basic controls

| Keyword | Does |
|---|---|
| `flatten` | Ramp to the default flat (`inst`) |
| `flat NAME` | Ramp to a listed flat (`libby show sgdm.bmc.flats`) |
| `zero` / `safe` | Ramp to 0 V |
| `restore` | Ramp back to the shape held when the mirror last closed |
| `shape NAME` | Ramp to a saved shape, or an absolute `.npy` or `.txt` path |
| `saveshape` | Save what the mirror holds: `'{"name": "aligned_dec08", "note": "why"}'` |
| `bias` | What `poke`, `zernike` and `pattern` add to: a flat name, or `zero` |
| `isconnected` | `false` ramps to zero and closes the card; `true` reopens it, sending nothing |
| `status`, `mirrorstate`, `lastcommand` | What the daemon last sent; BMC has no readback |

Every keyword: `libby list sgdm.bmc.%` and `libby describe sgdm.bmc.<keyword>`.

## See it move

Watch the pupil camera while you send these. Each one replaces the last.

```bash
libby modify sgdm.bmc.flatten 1                              # inst flat, about 12 ramp steps
libby modify sgdm.bmc.zernike 4,0.02                         # focus on inst (0.02 peak-to-valley)
libby modify sgdm.bmc.zernike "2,0.02;3,-0.02"               # tip and tilt together
libby modify sgdm.bmc.routine '{"name": "flash_edge"}'       # edge actuators flash for 12 s
libby modify sgdm.bmc.bias zero                              # then an F, to check orientation
libby modify sgdm.bmc.pattern '{"name": "letter_f", "amplitude": 0.1}'
libby modify sgdm.bmc.bias inst                              # put the bias back
libby modify sgdm.bmc.zero 1                                 # back to 0 V
```

`inst` already uses most of the guard's room at the edge, so patterns that touch edge
actuators on `inst` only pass at about 0.01; use the `zero` bias for larger ones.
`routinestop` ends a routine and ramps back to its bias.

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
