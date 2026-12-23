# Deformable Mirror (`sg.dm`)

The daemon `sg.dm` (instance `sg_dm`) drives the Sight deformable mirror (BMC kilo-DM
`30CW009#052`, 648 actuators on a 28 x 28 grid) from hesperus, for alignment and calibration. It runs all the
time and holds the mirror's PCIe card; you talk to it with `libby`. This page takes you from
switching the driver box on, through aligning, to ending the session. New to the daemons?
Read {doc}`quickstart` first.

**What protects the mirror.** Every command goes through the same checks, so a typo cannot
throw the mirror to a large shape:

- **Guard:** a shape whose neighboring actuators differ by more than 0.15 is refused with the
  reason, and nothing is sent.
- **Soft limits:** values are clipped to 0 to 0.98, and the daemon says how many.
- **Ramp:** every change goes out in steps of at most 0.05 per actuator, 10 ms apart.
- **Stop:** stopping or restarting the daemon leaves the mirror as it is, so nothing moves
  without a command. The few cases that zero the mirror are listed in
  [When the mirror goes to zero](#when-the-mirror-goes-to-zero).

**Units.** Commands are 0 to 1, where 0 is 0 V and 1 is 248 V. Zero (every actuator at
0 V) is the safe state. Every command
replaces the whole shape. `zernike`, `poke` and `pattern` add to the **bias**, which is the
`inst` flat unless you change it.

All commands below are `libby modify sg.dm.<keyword> <value>`; a trigger such as `zero`
takes `1`. Every keyword, what it takes and how to use it, is on {doc}`dm_keywords`.

```{tip}
Every command on one page, ready to copy: {doc}`dm_commands`.
```

## Start of day

### 1. Check the daemon

```bash
who                           # agree with anyone else logged in
sight status sg_dm            # active, enabled
libby show sg.dm.mirrorstate  # zeroed
libby show sg.dm.status       # range, neighbor step and last command
```

`status` gives the details: the lowest and highest actuator value (`min`, `max`, and in
volts), the largest neighbor step (refused above 0.15) and the last command.
{doc}`dm_keywords` explains every field.

| `mirrorstate` | Do this |
|---|---|
| `zeroed` | Ready. Go on |
| `holding` | Someone left a shape on the mirror. Ask them, then `zero 1` or carry on from it |
| `unconfirmed` | A stop or crash left a shape on the mirror. Answer `held` first, see [After a stop or crash](#after-a-stop-or-crash) |
| `released` | The RTC has the mirror. `takeover 1` once it is done with it |
| `off` | Not connected: `libby modify sg.dm.isconnected true` |

If `sight status` says inactive, start it: `sight start sg_dm`. Starting connects to the
card and sends nothing.

In a second terminal, follow the log. Every command accepted or refused shows up there:

```bash
sight logs sg_dm -f
```

### 2. Switch the driver box on

Use the front-panel switch on BMC's driver box. It is not on a PDU outlet, and there is no
software switch for the high voltage. The daemon holds the mirror at zero, so the mirror
starts flat at 0 V.

`cardstatus` cannot tell you whether the box is on: with the box off it has still read
"link up, HV on". The pupil camera is the check.

### 3. Apply the flat and check it moves

```bash
libby modify sg.dm.flat inst  # ramp to the inst flat, about 12 steps
libby show sg.dm.status  # "state": "holding", ... "lastcommand": "flat inst"
```

The pupil should change smoothly. If nothing changes on the camera, the box is probably off.

### 4. Pick up where you left off

| You want | Command |
|---|---|
| A shape you saved | `shape aligned_dec16` (`libby show sg.dm.shapes` lists them) |
| The shape held before a disconnect, a reboot or a power cycle | `restore 1` |
| A different flat | `flat mean400` (`libby show sg.dm.flats` lists them) |

`restore` is for a shape lost to a reboot or a power cycle. To keep an alignment, save it by name (step 3 of
[Aligning](#aligning)).

## Aligning

### 1. Choose the bias

`zernike`, `poke` and `pattern` add to the bias. It starts as `inst`, the instrument flat.

```bash
libby show sg.dm.bias            # inst
libby modify sg.dm.bias mean400  # any listed flat, or zero
```

`inst` already uses most of the guard's room at the edge of the pupil (its largest neighbor
step is 0.136 of the 0.15 allowed). Smooth Zernikes pass, but patterns that touch the edge
only pass at about 0.01 on `inst`. Use `bias zero` for larger test patterns.

### 2. Add Zernikes

Write each term as `noll,amplitude`, and separate terms with `;`. The amplitude is the
peak-to-valley in command units: 0.02 is about 5 V.

```bash
libby modify sg.dm.zernike 4,0.02            # focus
libby modify sg.dm.zernike "4,0.02;2,-0.01"  # focus and tip together
libby modify sg.dm.zernike "4,0.025;2,-0.01;5,0.005"
# lastcommand: zernike 4,0.025;2,-0.01;5,0.005 on inst
libby show sg.dm.status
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
libby modify sg.dm.saveshape '{"name": "aligned_dec16", "note": "focus and tip for the WFS"}'
libby show sg.dm.shapes                 # aligned_dec16 is listed
libby modify sg.dm.shape aligned_dec16  # load it again any time
```

A saved shape is the whole mirror, bias included. Names cannot be reused; add the date.

### Other tools

```bash
libby modify sg.dm.poke "309,0.05"  # one actuator on the bias
libby modify sg.dm.poke "309,0.05;310,-0.03"  # several
libby modify sg.dm.pattern '{"name": "letter_f", "amplitude": 0.1}'
# edge actuators flash for 12 s
libby modify sg.dm.routine '{"name": "flash_edge"}'
libby modify sg.dm.routinestop 1    # end a routine, back on the bias
```

Patterns: `grid`, `rows`, `columns`, `crosshair`, `letter_f`, `edge`; `grid`, `rows` and
`columns` need `"parameters"`. Routines: `flash_edge` and `turbulence`; `turbulence` needs
`"nolls"`. The formats and parameters are on {doc}`dm_keywords`.

### A shape from a file

`shape` takes a name or an absolute path. The file holds **absolute** commands from 0 to 1:
it is not added to the bias. Two layouts work:

| File | Layout |
|---|---|
| `.npy`, 28 x 28 | A surface, each cell placed as `actuator_map.txt` in the driver folder lays it out |
| `.npy` or `.txt`, 648 values | A vector in actuator order, index 0 to 647 |

Copy the file into `/var/lib/sight/dm/files/` on hesperus, then load it by its absolute
path:

```bash
# from your own machine
scp my_shape.npy hespy@sight.caltech.edu:/var/lib/sight/dm/files/
libby modify sg.dm.shape /var/lib/sight/dm/files/my_shape.npy
# lastcommand is the file; clipped counts values over the limits
libby show sg.dm.status
# keep it by name
libby modify sg.dm.saveshape '{"name": "my_shape", "note": "why"}'
```

The daemon cannot read home folders or `/tmp`: a file in `~` is refused with "Permission
denied" or "not found". Use `/var/lib/sight/dm/files/`, or any folder outside `/home` and
`/tmp` that hespy can read.

- **Check the orientation of every new file** on the pupil camera before trusting it, as
  first-session check 4 does with the F. The `.txt` files in the driver's `flats/` folder
  (`flat_inst.txt`, `flat_500.txt`) are stored transposed: loaded by path they put the
  flat on the mirror flipped across its diagonal. Load those flats by name instead.
- To send values from a script rather than a file, use `command` (see
  {doc}`dm_keywords`).

## End of day

```bash
# if worth keeping
libby modify sg.dm.saveshape '{"name": "aligned_dec16b", "note": "end of day"}'
libby modify sg.dm.zero 1     # ramp to 0 V
libby show sg.dm.mirrorstate  # zeroed
```

Then switch the driver box off at its front panel. Leave the daemon running: it holds the
card and the mirror at zero.

If you leave a shape on overnight instead, the daily restart below leaves it on, and the
daemon asks you to confirm it in the morning.

## When nobody is watching

| Event | What happens to the mirror | Next morning |
|---|---|---|
| Daily system update, between about 06:00 and 07:00 UTC (22:00 to 23:00 Pacific) | It can restart every daemon. The mirror keeps its shape, and the daemon comes back `unconfirmed` (or `zeroed` if it was at zero) | Check the pupil, then `held saved`, see [After a stop or crash](#after-a-stop-or-crash) |
| hesperus shuts down or reboots cleanly | The mirror ramps to zero first, and the daemon starts at boot `zeroed` | `restore 1` |
| The daemon crashes | It cannot ramp; the box keeps the shape. systemd restarts it after 5 s, and it answers as `unconfirmed` about 10 s after the crash | Answer `held`, see [After a stop or crash](#after-a-stop-or-crash) |
| Power cut to the driver box | The mirror drops to 0 V; the daemon cannot see it | `zero 1`, then carry on |

## When the mirror goes to zero

The mirror moves only when you command it. It keeps its last shape through daemon stops,
restarts, deploys, crashes, the daily update and broker or network outages. These are the
only cases that take it to zero; the daemon log names each one.

**You ask for it.** Ramped in steps of 0.05:

| Command | Then |
|---|---|
| `zero 1` | The daemon stays connected |
| `isconnected false` | The daemon closes the card |
| `shutdown 1` | The daemon closes the card and stops until `sight start sg_dm` |
| `release 1` | The daemon closes the card for the RTC's fast control |

`held zero` sends one zero, but only to record that the box is already there, so nothing
moves.

**To keep the mirror safe, without a command.** Ramped:

| Condition | Why |
|---|---|
| hesperus shuts down or reboots | Nothing watches the mirror until hesperus is back |
| Humidity above the limit | Not built yet: no sensor is fitted. Once one is, the daemon will ramp to zero and say why |

**Something has gone wrong.** These are immediate, with no ramp, because BMC's SDK
zeroes the mirror whenever a program closes the card:

| Situation | Why there is no ramp |
|---|---|
| The card opens but the mirror cannot be read, or has a different actuator count from the config | The driver closes the card again at once |
| The SDK's own open fails partway | The SDK closes the card itself |
| A ramp to zero fails during any of the cases above | The card is closed anyway |
| `isconnected false` or `shutdown 1` while `unconfirmed`, or hesperus shutting down then | The daemon does not know the starting shape, so it cannot ramp from it |

**Outside the daemon:**

| Situation | Result |
|---|---|
| The driver box loses power or is power-cycled | The mirror drops to 0 V; the daemon cannot see it |
| Another program opens and then closes the card (a bring-up script, or the RTC after `release`) | Its close zeroes the mirror |

If the mirror is at zero and none of these happened, tell the software team.

## When something goes wrong

| What you see | Meaning | Do this |
|---|---|---|
| "largest neighbor step ... exceeds the guard's 0.15" | The shape is too sharp for the guard | Smaller amplitude, or `bias zero` |
| "not connected" | The daemon let go of the card | `isconnected true` |
| "released to the fast control; takeover first" | The RTC has the mirror | `takeover 1` when the RTC is done |
| "the last session left the mirror holding a shape" | A stop or crash left a shape on the mirror | `held saved` or `held zero`, see [After a stop or crash](#after-a-stop-or-crash) |
| "shape '...' exists already" on `saveshape` | Saved shapes are never overwritten | Pick a new name |
| A command is accepted but the pupil does not change | The driver box is off, or the camera is not looking at the mirror | Check the box's front panel |
| "request timed out", once | The daemon was restarting, or another `libby` command started at the same moment. The command may still have reached the mirror | `libby show sg.dm.status` before repeating it |
| "request timed out" for one keyword while `status` answers | No such keyword: a typo, or a name removed in the December 2026 cleanup. libby does not answer unknown names | `libby describe sg.dm.<name>` says "unknown keyword"; `libby list sg.dm.%` lists the real ones |
| "request timed out", every time | The daemon is not answering | `sight status sg_dm`, then `sight restart sg_dm` (the mirror keeps its shape) |
| The mirror is at zero and you did not zero it | A reboot, or a power cut to the driver box | `restore 1` |

When reporting a problem to the software team, include the command, what it printed and the
time; `sight logs sg_dm` has the rest.

## First-session checks

The daemon has been tested on the mirror without a camera: every command reached the card
exactly as predicted. These checks confirm what only the optics can show, and should be run
once, in the first session with the pupil camera or wavefront sensor. Start with the mirror
at zero, note for each check what you saw (a frame helps) and whether it passed, and send
the results to the software team. Checks 12 and 13 need someone from software present.

| # | Check | Commands | Passes if |
|---|---|---|---|
| 1 | It moves | `flat inst`, then `zero 1` | The pupil changes smoothly to the flat and back; nothing jumps |
| 2 | One actuator | `bias zero`, then `poke 309,0.1` | One small bump near the middle of the pupil |
| 3 | Map corners | `poke 0,0.1`, then `poke 647,0.1` | Actuator 0 lights at one edge of the pupil (grid row 0, column 9) and 647 at the opposite edge (row 27, column 18) |
| 4 | Orientation | `pattern '{"name": "letter_f", "amplitude": 0.1}'` | An F you can read; note whether the camera shows it flipped or rotated |
| 5 | Flat | `bias inst`, `flat inst`, compared with `zero 1` | `inst` is flatter than zero. If it looks worse, it may need transposing: tell software |
| 6 | Every flat | `flat mean250`, then `mean400`, `mean500`, `mean600`, `mean700`, `quick` | Each looks flat; the higher-numbered ones are flat at a higher bias |
| 7 | Zernikes | `zernike 4,0.02`, then `zernike 2,0.02`, `zernike 3,0.02`, each with `-0.02` too | Focus, tip and tilt appear and flip with the sign; note which way each moves on the camera |
| 8 | Guard | `flat bmc_basic` | Refused ("largest neighbor step 0.241 exceeds the guard's 0.15"); the pupil does not change |
| 9 | Routine | `routine '{"name": "flash_edge"}'`, then `routinestop 1` | The edge flashes; after the stop the pupil is back on `inst` |
| 10 | Save and restore | `flat inst`, `saveshape '{"name": "accept_test"}'`, `zero 1`, `shape accept_test` | The flat comes back |
| 11 | Restart | `flat inst`, `sight restart sg_dm`, then `held saved` | The pupil keeps the flat through the restart; `mirrorstate` reads `unconfirmed` until `held saved`, which changes nothing you can see |
| 12 | Crash, box on | With software: `flat inst`, kill the daemon with `kill -9` (it answers again after about 10 s) | Before anything else, the pupil still shows the flat and `mirrorstate` reads `unconfirmed`. Then `held saved` and `zero 1` ramp down smoothly |
| 13 | Crash, box power-cycled | With software: `bias zero`, `poke 309,0.05`, `kill -9` and within 5 s `sight stop sg_dm` (so systemd does not restart it), driver box off and on, `sight start sg_dm`, then `held zero` | After the power cycle the pupil is at zero and `mirrorstate` reads `unconfirmed`; `held zero` changes nothing you can see |

## In more detail

The rest of this page explains how the daemon behaves. The module docstring of
`daemons/dm/dm` is the authority, and {doc}`../bmc_testing` covers how it is tested and
its known issues.

### Mirror states

`mirrorstate` says what the daemon believes the mirror holds. BMC has no readback, so this
is always what the daemon last sent, never a measurement.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> off
    off --> zeroed: isconnected true<br/>(left at zero)
    off --> unconfirmed: isconnected true<br/>(a stop or crash left a shape)
    unconfirmed --> holding: held saved
    unconfirmed --> zeroed: held zero
    zeroed --> holding: any shape command
    holding --> zeroed: zero
    zeroed --> off: isconnected false
    holding --> off: isconnected false<br/>(ramps to zero, then closes)
    zeroed --> released: release
    holding --> released: release (ramps to zero)
    released --> zeroed: takeover
```

| State | Meaning |
|---|---|
| `off` | The daemon does not hold the card |
| `zeroed` | Every actuator at 0 V |
| `holding` | A shape is on the mirror; `status` says which |
| `unconfirmed` | A stop or crash left a shape on the mirror. Everything except `held` is refused until you say what the box holds |
| `released` | The RTC's fast control has the mirror; the daemon leaves it alone |

### How every command is built

The numbers below are in `settings`; {doc}`dm_keywords` names each field.

1. **Absolute and normalized.** 0 is 0 V and 1 is `vlim` (248 V). Each command replaces the
   whole shape.
2. **Bias.** `poke`, `zernike` and `pattern` add to `bias`: a flat name, or `zero`. It
   starts as `defaultflat` (`inst`).
3. **Clipped** to the soft limits `minimum` and `maximum` (0 and 0.98). In `status`,
   `clipped` says how many values were clipped and `atlimit` how many sit at the upper
   limit now.
4. **Guarded.** If any two grid neighbors differ by more than `maxneighborstep` (0.15),
   the command is refused and nothing is sent.
5. **Ramped** from what the mirror holds, in steps no larger than `rampstep` (0.05), with
   a 10 ms pause between steps.
6. **Logged** in the daemon log, and as one line with all 648 values in
   `/var/log/sight/sg_dm/commands_<date>.jsonl`.

### Command formats

{doc}`dm_keywords` lists every keyword with its value format, parameters and examples;
`libby describe sg.dm.<keyword>` prints the same on the command line. Two that need more
than a name:

```bash
libby modify sg.dm.pattern '{"name": "grid", "amplitude": 0.1, "parameters": {"row": 0, "column": 0, "spacing": 2}}'
libby modify sg.dm.routine '{"name": "turbulence", "parameters": {"nolls": [2, 3, 4], "amplitudes": [0.1, 0.1, 0.03], "seed": 2}}'
```

Every routine and pattern is checked against the guard before anything moves.

**From scripts.** Every `libby` command uses the same client name by default, so two
commands started at the same instant (scripts running in parallel, or a script beside a
terminal) can time out. Give each script its own name, after the subcommand:

```bash
libby modify --self-id align_script sg.dm.zernike "4,0.02"
libby waitfor --self-id align_script --timeout 30 '$sg.dm.mirrorstate == holding'
libby show --self-id align_script --json sg.dm.status  # fields under "value"
```

Wait on single values (`mirrorstate`, `held`, `flat`, `routinestatus`) and read the
reports (`status`, `settings`, `cardstatus`) as JSON; [Scripts](dm_keywords.md#scripts)
has the details.

### Readbacks

`status` sums up the mirror: its state, value range in normalized units and volts,
largest neighbor step, actuators at the limit and the last command, with when it was sent
and how many values were clipped. BMC has no readback, so every report is what the daemon
last sent, never a measurement. `cardstatus` reads the PCIe card only while the daemon is
disconnected, and does not show whether the driver box is on. The full list is on
{doc}`dm_keywords`.

### Handing the mirror to the RTC

The real-time loop opens the mirror itself, so the daemon has to let go of it first:

```bash
libby modify sg.dm.release 1   # ramp to zero and close the card
libby show sg.dm.mirrorstate   # released
# Run the RTC; it closes the mirror when done
libby modify sg.dm.takeover 1  # reopen the card, sending nothing
libby show sg.dm.mirrorstate   # zeroed
```

While released, every command, readback and `isconnected true` is refused with
"released to the fast control; takeover first". Stopping the daemon leaves the mirror
alone, and a restarted daemon stays released. Release closes the card (`handoff.route:
close` in the daemon config), the only route in use; the others wait for hardware tests.

For a bring-up script in `bmc_build/scripts`, stop the daemon instead
(`sight stop sg_dm`), and start it again afterwards.

### After a stop or crash

Nothing moves without a command, so stopping or restarting the daemon (`sight stop`,
`sight restart`, a deploy, the daily update) leaves the shape on the mirror, and a crash
(`kill -9`, a power cut to hesperus) cannot move it. Only a command (`zero 1`,
`isconnected false`, `shutdown 1`) or a hesperus shutdown or reboot ramps to zero. The box keeps
the last shape unless it was power-cycled, and the daemon cannot tell which, so after a
stop or crash that left a shape it starts `unconfirmed` and refuses everything until you
write `held`:

- `libby modify sg.dm.held saved` if the driver box stayed on. Ramps then start from
  the last shape.
- `libby modify sg.dm.held zero` if the box was power-cycled since. One zero is sent,
  moving nothing.

Pick the wrong one and the first ramp starts with a jump. If you are not sure, ask
whoever was at the bench.

`restore` brings back the shape held when the mirror last closed (disconnect, reboot or
release), or after a stop or crash the shape still held.

### Files

| Path | What |
|---|---|
| `config/sg/sg_dm.yaml` → `/etc/sight/sg_dm.yaml` | Guard, ramp, card, hand-off route and paths. Read at start: `sight restart sg_dm` after a change |
| `src/sight/driver/bmc_dm/configs/sight/` | The driver config: BMC profile, actuator map, flats, soft limits, versioned shapes |
| `/var/lib/sight/dm/` | `last_command.npy`, the restore point `restore_point.npy`, `shapes/` written by `saveshape`, and `files/` for shape files you copy in |
| `/var/log/sight/sg_dm/commands_<date>.jsonl` | Every command, one line each |
