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

Log in as `hespy@sight.caltech.edu` and check `sight` and `libby` work, as the
[operations quickstart](https://caltechopticalobservatories.github.io/sight/operations/quickstart.html)
describes (`docs/operations/quickstart.md`).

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

## Acceptance checks

The daemon has been tested without a camera: every command reached the mirror exactly as
predicted. These checks confirm what only the optics can show. Start with the mirror at
zero, keep the pupil camera or wavefront sensor running, and note for each check what you
saw (a frame helps) and whether it passed. Send the results to the software team.

| # | Check | Commands | Passes if |
|---|---|---|---|
| 1 | It moves | `flatten 1`, then `zero 1` | The pupil changes smoothly to the flat and back; nothing jumps |
| 2 | One actuator | `bias zero`, then `poke 309,0.1` | One small bump near the middle of the pupil |
| 3 | Map corners | `poke 0,0.1`, then `poke 647,0.1` | Actuator 0 lights at one edge of the pupil (grid row 0, column 9) and 647 at the opposite edge (row 27, column 18) |
| 4 | Orientation | `pattern '{"name": "letter_f", "amplitude": 0.1}'` | An F you can read; note whether the camera shows it flipped or rotated |
| 5 | Flat | `bias inst`, `flatten 1`, compared with `zero 1` | `inst` is flatter than zero. If it looks worse, it may need transposing: tell software |
| 6 | Every flat | `flat mean250`, then `mean400`, `mean500`, `mean600`, `mean700`, `quick` | Each looks flat; the higher-numbered ones are flat at a higher bias |
| 7 | Zernikes | `zernike 4,0.02`, then `zernike 2,0.02`, `zernike 3,0.02`, each with `-0.02` too | Focus, tip and tilt appear and flip with the sign; note which way each moves on the camera |
| 8 | Guard | `flat bmc_basic` | Refused ("largest neighbor step 0.241 exceeds maxneighborstep"); the pupil does not change |
| 9 | Routine | `routine '{"name": "flash_edge"}'`, then `routinestop 1` | The edge flashes; after the stop the pupil is back on `inst` |
| 10 | Save and restore | `flatten 1`, `saveshape '{"name": "accept_test"}'`, `zero 1`, `shape accept_test` | The flat comes back |
| 11 | Restart | `flatten 1`, `sight restart sgdm_bmc`, then `restore 1` | The restart ramps to zero; `restore` brings the flat back |
| 12 | Crash, box on | With software: `flatten 1`, kill the daemon with `kill -9` (systemd restarts it within 5 s) | Before anything else, the pupil still shows the flat and `mirrorstate` reads `unconfirmed`. Then `held saved` and `zero 1` ramp down smoothly |
| 13 | Crash, box power-cycled | With software: `bias zero`, `poke 309,0.05`, `kill -9` and within 5 s `sight stop sgdm_bmc` (so systemd does not restart it), driver box off and on, `sight start sgdm_bmc`, then `held zero` | After the power cycle the pupil is at zero and `mirrorstate` reads `unconfirmed`; `held zero` changes nothing you can see |

All commands are `libby modify sgdm.bmc.<keyword> <value>`. End the session with `zero 1`.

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
