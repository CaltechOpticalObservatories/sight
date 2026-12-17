# BMC Deformable Mirror (`sgdm_bmc`)

The daemon `sgdm_bmc` drives the Sight deformable mirror (BMC kilo-DM `30CW009#052`, 648
actuators on a 28 x 28 grid) from hesperus, for alignment and calibration. It runs all the
time and holds the mirror's PCIe card; you talk to it with `libby`. This page takes you from
switching the driver box on, through aligning, to ending the session. New to the daemons?
Read {doc}`quickstart` first.

**What protects the mirror.** Every command goes through the same checks, so a typo cannot
throw the mirror to a large shape:

- **Guard:** a shape whose neighboring actuators differ by more than 0.15 is refused with the
  reason, and nothing is sent.
- **Soft limits:** values are clipped to 0 to 0.98, and the daemon says how many.
- **Ramp:** every change goes out in steps of at most 0.05 per actuator, 10 ms apart.
- **Stop:** stopping or restarting the daemon ramps the mirror to zero first.

**Units.** Commands are 0 to 1, where 0 is 0 V and 1 is `vlim` (248 V). Every command
replaces the whole shape. `zernike`, `poke` and `pattern` add to the **bias**, which is the
`inst` flat unless you change it.

All commands below are `libby modify sgdm.bmc.<keyword> <value>`; a trigger such as `zero`
takes `1`.

## Start of day

### 1. Check the daemon

```bash
who                                   # agree with anyone else logged in
sight status sgdm_bmc                 # active, enabled
libby show sgdm.bmc.status            # zeroed: 0.0000,0.0000, ...
```

| `status` starts with | Do this |
|---|---|
| `zeroed` | Ready. Go on |
| `holding` | Someone left a shape on the mirror. Ask them, then `zero 1` or carry on from it |
| `unconfirmed` | The daemon crashed last time. Answer `held` first, see [After a crash](#after-a-crash) |
| `released` | The RTC has the mirror. `takeover 1` once it is done with it |
| `off` | Not connected: `libby modify sgdm.bmc.isconnected true` |

If `sight status` says inactive, start it: `sight start sgdm_bmc`. Starting connects to the
card and sends nothing.

In a second terminal, follow the log. Every command accepted or refused shows up there:

```bash
sight logs sgdm_bmc -f
```

### 2. Switch the driver box on

Use the front-panel switch on BMC's driver box. It is not on a PDU outlet, and there is no
software switch for the high voltage. The daemon holds the mirror at zero, so the mirror
starts flat at 0 V.

`fiberlink`, `highvoltage` and `cardstatus` cannot tell you whether the box is on: with the
box off they have still read "link up, HV on". The pupil camera is the check.

### 3. Apply the flat and check it moves

```bash
libby modify sgdm.bmc.flatten 1       # ramp to the inst flat, about 12 steps
libby show sgdm.bmc.status            # holding: ... last command flat inst
```

The pupil should change smoothly. If nothing changes on the camera, the box is probably off.

### 4. Pick up where you left off

| You want | Command |
|---|---|
| A shape you saved | `shape aligned_dec16` (`libby show sgdm.bmc.shapes` lists them) |
| The shape held when the daemon last stopped or restarted | `restore 1` |
| A different flat | `flat mean400` (`libby show sgdm.bmc.flats` lists them) |

`restore` is for an unplanned restart. To keep an alignment, save it by name (step 3 of
[Aligning](#aligning)).

## Aligning

### 1. Choose the bias

`zernike`, `poke` and `pattern` add to the bias. It starts as `inst`, the instrument flat.

```bash
libby show sgdm.bmc.bias              # inst
libby modify sgdm.bmc.bias mean400    # any listed flat, or zero
```

`inst` already uses most of the guard's room at the edge of the pupil (its largest neighbor
step is 0.136 of the 0.15 allowed). Smooth Zernikes pass, but patterns that touch the edge
only pass at about 0.01 on `inst`. Use `bias zero` for larger test patterns.

### 2. Add Zernikes

Write each term as `noll,amplitude`, and separate terms with `;`. The amplitude is the
peak-to-valley in command units: 0.02 is about 5 V.

```bash
libby modify sgdm.bmc.zernike 4,0.02                   # focus
libby modify sgdm.bmc.zernike "4,0.02;2,-0.01"         # focus and tip together
libby modify sgdm.bmc.zernike "4,0.025;2,-0.01;5,0.005"
libby show sgdm.bmc.lastcommand
```

**Each `zernike` replaces the last one; terms do not add up.** To change one term, send all
of them again with the new value. Noll numbers: 2 tip, 3 tilt, 4 focus, 5 and 6 astigmatism,
7 and 8 coma, 11 spherical.

If a command is refused for the neighbor step, the amplitude is too large on this bias:
lower it. On `inst`, each term alone passes the guard up to about:

| Noll | 2 tip | 3 tilt | 4 focus | 5 astig | 6 astig | 7 coma | 8 coma | 11 spherical |
|---|---|---|---|---|---|---|---|---|
| Positive | 0.65 | 0.56 | 0.13 | 0.39 | 0.23 | 0.12 | 0.18 | 0.04 |
| Negative | 0.37 | 0.54 | 0.32 | 0.33 | 0.33 | 0.11 | 0.07 | 0.22 |

Terms combined have less room.

### 3. Save the result

```bash
libby modify sgdm.bmc.saveshape '{"name": "aligned_dec16", "note": "focus and tip for the WFS"}'
libby show sgdm.bmc.shapes            # aligned_dec16 is listed
libby modify sgdm.bmc.shape aligned_dec16    # load it again any time
```

A saved shape is the whole mirror, bias included. Names cannot be reused; add the date.

### Other tools

```bash
libby modify sgdm.bmc.poke "309,0.05"                  # one actuator on the bias
libby modify sgdm.bmc.poke "309,0.05;310,-0.03"        # several
libby modify sgdm.bmc.actuator '{"index": 309, "value": 0.4}'   # set one, keep the rest
libby modify sgdm.bmc.pattern '{"name": "letter_f", "amplitude": 0.1}'
libby modify sgdm.bmc.routine '{"name": "flash_edge"}'   # edge actuators flash for 12 s
libby modify sgdm.bmc.routinestop 1                       # end a routine, back on the bias
```

Patterns: `grid`, `rows`, `columns`, `crosshair`, `letter_f`, `edge`. Routines:
`flash_edge` and `turbulence`. The formats are under [Command formats](#command-formats).

### A shape from a file

`shape` takes a name or an absolute path. The file holds **absolute** commands from 0 to 1:
it is not added to the bias. Two layouts work:

| File | Layout |
|---|---|
| `.npy`, 28 x 28 | A surface, each cell placed as `actuator_map.txt` in the driver folder lays it out |
| `.npy` or `.txt`, 648 values | A vector in actuator order, index 0 to 647 |

Copy the file into `/var/lib/sight/bmc/files/` on hesperus, then load it by its absolute
path:

```bash
scp my_shape.npy hespy@sight.caltech.edu:/var/lib/sight/bmc/files/   # from your own machine
libby modify sgdm.bmc.shape /var/lib/sight/bmc/files/my_shape.npy
libby show sgdm.bmc.lastcommand                         # the file, and how many values were clipped
libby modify sgdm.bmc.saveshape '{"name": "my_shape", "note": "why"}'   # keep it by name
```

The daemon cannot read home folders or `/tmp`: a file in `~` is refused with "Permission
denied" or "not found". Use `/var/lib/sight/bmc/files/`, or any folder outside `/home` and
`/tmp` that hespy can read.

- **Check the orientation of every new file** on the pupil camera before trusting it, as
  first-session check 4 does with the F. The `.txt` files in the driver's `flats/` folder
  (`flat_inst.txt`, `flat_500.txt`) are stored transposed: loaded by path they put the
  flat on the mirror flipped across its diagonal. Load those flats by name instead.
- To send values from a script rather than a file, use `command` (see
  [Command formats](#command-formats)).

## End of day

```bash
libby modify sgdm.bmc.saveshape '{"name": "aligned_dec16b", "note": "end of day"}'   # if worth keeping
libby modify sgdm.bmc.zero 1          # ramp to 0 V
libby show sgdm.bmc.status            # zeroed
```

Then switch the driver box off at its front panel. Leave the daemon running: it holds the
card and the mirror at zero.

If you leave a shape on overnight instead, expect the daily restart below to zero it.

## When nobody is watching

| Event | What happens to the mirror | Next morning |
|---|---|---|
| Daily system update, between about 06:00 and 07:00 UTC (22:00 to 23:00 Pacific) | It restarts the message broker, which restarts every daemon. The mirror ramps to zero and the daemon comes back `zeroed` | `restore 1` brings the shape back |
| hesperus reboots cleanly | Same: ramp to zero, the daemon starts at boot `zeroed` | `restore 1` |
| The daemon crashes | It cannot ramp; the box keeps the shape. systemd restarts it after 5 s, and it answers as `unconfirmed` about 10 s after the crash | Answer `held`, see [After a crash](#after-a-crash) |
| Power cut to the driver box | The mirror drops to 0 V; the daemon cannot see it | `zero 1`, then carry on |

## When something goes wrong

| What you see | Meaning | Do this |
|---|---|---|
| "largest neighbor step ... exceeds maxneighborstep" | The shape is too sharp for the guard | Smaller amplitude, or `bias zero` |
| "not connected" | The daemon let go of the card | `isconnected true` |
| "released to the fast control; takeover first" | The RTC has the mirror | `takeover 1` when the RTC is done |
| "the last session did not close cleanly" | The daemon crashed holding a shape | `held saved` or `held zero`, see [After a crash](#after-a-crash) |
| "shape '...' exists already" on `saveshape` | Saved shapes are never overwritten | Pick a new name |
| A command is accepted but the pupil does not change | The driver box is off, or the camera is not looking at the mirror | Check the box's front panel |
| "request timed out", once | The daemon was restarting, or another `libby` command started at the same moment. The command may still have reached the mirror | `libby show sgdm.bmc.status` before repeating it |
| "request timed out", every time | The daemon is not answering | `sight status sgdm_bmc`, then `sight restart sgdm_bmc` (ramps to zero first) |
| The mirror is at zero and you did not zero it | The daily restart, or a reboot | `restore 1` |

When reporting a problem to the software team, include the command, what it printed and the
time; `sight logs sgdm_bmc` has the rest.

## First-session checks

The daemon has been tested on the mirror without a camera: every command reached the card
exactly as predicted. These checks confirm what only the optics can show, and should be run
once, in the first session with the pupil camera or wavefront sensor. Start with the mirror
at zero, note for each check what you saw (a frame helps) and whether it passed, and send
the results to the software team. Checks 12 and 13 need someone from software present.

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
| 12 | Crash, box on | With software: `flatten 1`, kill the daemon with `kill -9` (it answers again after about 10 s) | Before anything else, the pupil still shows the flat and `mirrorstate` reads `unconfirmed`. Then `held saved` and `zero 1` ramp down smoothly |
| 13 | Crash, box power-cycled | With software: `bias zero`, `poke 309,0.05`, `kill -9` and within 5 s `sight stop sgdm_bmc` (so systemd does not restart it), driver box off and on, `sight start sgdm_bmc`, then `held zero` | After the power cycle the pupil is at zero and `mirrorstate` reads `unconfirmed`; `held zero` changes nothing you can see |

## In more detail

The rest of this page explains how the daemon behaves. The module docstring of
`daemons/sgdm/bmc` is the authority, and {doc}`../bmc_testing` covers how it is tested and
its known issues.

### Mirror states

`mirrorstate` says what the daemon believes the mirror holds. BMC has no readback, so this
is always what the daemon last sent, never a measurement.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> off
    off --> zeroed: isconnected true<br/>(clean last stop)
    off --> unconfirmed: isconnected true<br/>(after a crash)
    unconfirmed --> holding: held saved
    unconfirmed --> zeroed: held zero
    zeroed --> holding: any shape command
    holding --> zeroed: zero / safe
    zeroed --> off: isconnected false / sight stop
    holding --> off: ramps to zero, then closes
    zeroed --> released: release
    holding --> released: release (ramps to zero)
    released --> zeroed: takeover
```

| State | Meaning |
|---|---|
| `off` | The daemon does not hold the card |
| `zeroed` | Every actuator at 0 V |
| `holding` | A shape is on the mirror; `lastcommand` says which |
| `unconfirmed` | The last session crashed. Everything except `held` is refused until you say what the box holds |
| `released` | The RTC's fast control has the mirror; the daemon leaves it alone |

### How every command is built

1. **Absolute and normalized.** 0 is 0 V and 1 is `vlim` (248 V). Each command replaces the
   whole shape.
2. **Bias.** `poke`, `zernike` and `pattern` add to `bias`: a flat name, or `zero`. It
   starts as `defaultflat` (`inst`).
3. **Clipped** to the soft limits `minimum` and `maximum` (0.98). `lastcommand` says how
   many values were clipped and `atlimit` how many sit at a limit now.
4. **Guarded.** If any two grid neighbors differ by more than `maxneighborstep` (0.15),
   the command is refused and nothing is sent.
5. **Ramped** from what the mirror holds, in steps no larger than `rampstep` (0.05), with
   a 10 ms pause between steps.
6. **Logged** in the daemon log, and as one line with all 648 values in
   `/var/log/sight/sgdm_bmc/commands_<date>.jsonl`.

### Command formats

| Keyword | Value |
|---|---|
| `flat` | A name from `flats`: `libby modify sgdm.bmc.flat mean400` |
| `shape` | A name from `shapes`, or an absolute path to a `.npy` (648 values or 28 x 28) or `.txt` (648 values) |
| `poke` | `actuator,amplitude` terms separated by `;`: `"309,0.1;310,-0.05"` |
| `zernike` | `noll,amplitude` terms separated by `;`, each Zernike but piston scaled to a peak-to-valley of 1: `"4,0.02;2,0.01"` |
| `pattern` | `'{"name": "letter_f", "amplitude": 0.1}'`. Names: `grid`, `rows`, `columns`, `crosshair`, `letter_f`, `edge`; extra arguments go in `"parameters"` |
| `routine` | `'{"name": "flash_edge"}'` or `'{"name": "turbulence"}'`, with optional `"parameters"`: `amplitude`, `pause_s`, `iterations` for `flash_edge`; `nolls`, `amplitudes`, `rate_hz`, `duration_s`, `seed` for `turbulence` (`libby describe sgdm.bmc.routine`). Runs in the background; `routinestatus` reports progress, `routinestop` ends it on the bias, and any other command stops it where it is |
| `actuator` | One actuator, the rest unchanged: `'{"index": 309, "value": 0.4}'` |
| `command` | Every actuator: `'{"values": [...648 values...], "note": "why"}'` or a 28 x 28 list |
| `saveshape` | `'{"name": "aligned_dec16", "note": "why"}'`; saves what the mirror holds |

Every routine and pattern is checked against the guard before anything moves.

**From scripts.** Every `libby` command uses the same client name by default, so two
commands started at the same instant (scripts running in parallel, or a script beside a
terminal) can time out. Give each script its own name, after the subcommand:

```bash
libby modify --self-id align_script sgdm.bmc.zernike "4,0.02"
```

### Readbacks

| Keyword | Says |
|---|---|
| `status` | Mirror state, command range, largest neighbor step and last command, in one line |
| `lastcommand`, `lastcommandtime` | What was last sent and when (UTC) |
| `commandrange`, `volts` | Lowest and highest value on the mirror, normalized and in volts |
| `neighborstep`, `atlimit` | Largest neighbor difference now; actuators at a soft limit |
| `flats`, `defaultflat`, `shapes` | What can be loaded |
| `serialnumber`, `configname`, `actuators`, `vlim`, `minimum`, `maximum`, `maxneighborstep`, `rampstep` | Fixed for the session, from the configs |
| `cardstatus`, `fiberlink`, `highvoltage` | The PCIe card's registers, read with `bmc_ltest`, only while the daemon is disconnected. They do not reliably show whether the driver box is on |
| `humidity`, `humidityinterlock` | No sensor fitted yet; they say so |

### Handing the mirror to the RTC

The real-time loop opens the mirror itself, so the daemon has to let go of it first:

```bash
libby modify sgdm.bmc.release 1        # ramp to zero and close the card
libby show sgdm.bmc.mirrorstate        # released
# Run the RTC; it closes the mirror when done
libby modify sgdm.bmc.takeover 1       # reopen the card, sending nothing
libby show sgdm.bmc.mirrorstate        # zeroed
```

While released, every command, readback, `safe` and `isconnected true` is refused with
"released to the fast control; takeover first". Stopping the daemon leaves the mirror
alone, and a restarted daemon stays released. `handoffroute` reads `close`, the only route
in use; the others wait for hardware tests.

For a bring-up script in `bmc_build/scripts`, stop the daemon instead
(`sight stop sgdm_bmc`), and start it again afterwards.

### After a crash

A clean stop ramps to zero, so the next session starts from zero. A crash (`kill -9`, a
power cut to hesperus) cannot: the box keeps the last shape unless it was power-cycled.
The daemon cannot tell which, so after a crash it starts `unconfirmed` and refuses
everything until you write `held`:

- `libby modify sgdm.bmc.held saved` if the driver box stayed on. Ramps then start from
  the last shape.
- `libby modify sgdm.bmc.held zero` if the box was power-cycled since. One zero is sent,
  moving nothing.

Pick the wrong one and the first ramp starts with a jump. If you are not sure, ask
whoever was at the bench.

`restore` brings back the shape held when the mirror last closed (disconnect, stop or
release), or after a crash the shape still held.

### Files

| Path | What |
|---|---|
| `config/sgdm/sgdm_bmc.yaml` → `/etc/sight/sgdm_bmc.yaml` | Guard, ramp, card, hand-off route and paths. Read at start: `sight restart sgdm_bmc` after a change |
| `src/sight/driver/bmc_dm/configs/sight/` | The driver config: BMC profile, actuator map, flats, soft limits, versioned shapes |
| `/var/lib/sight/bmc/` | `last_command.npy`, the restore point `restore_point.npy`, `shapes/` written by `saveshape`, and `files/` for shape files you copy in |
| `/var/log/sight/sgdm_bmc/commands_<date>.jsonl` | Every command, one line each |
