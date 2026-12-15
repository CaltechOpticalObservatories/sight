# BMC Deformable Mirror (`sgdm_bmc`)

```{include} ../../daemons/sgdm/README.md
:start-line: 1
```

## Step by step: start the mirror and apply a shape

### 1. Power the driver box

The driver box is not on a PDU outlet yet (see {doc}`power`). The bench operator switches
it on by hand, in BMC's order, and owns it for the session. The box holds the high voltage:
there is no software switch for it.

### 2. Check the card and connect

`cardstatus`, `fiberlink` and `highvoltage` can only be read while the daemon is not
connected, so check them before connecting:

```bash
sight status sgdm_bmc                          # check the daemon is running
libby show sgdm.bmc.mirrorstate                # off: not connected
libby show sgdm.bmc.cardstatus                 # ok: <card summary>
libby show sgdm.bmc.fiberlink                  # true
libby show sgdm.bmc.highvoltage                # true once the box is on
libby modify sgdm.bmc.isconnected true         # connect, sending nothing
libby show sgdm.bmc.mirrorstate                # zeroed
```

If the daemon was not running, `sight start sgdm_bmc` starts and connects it. If it was
already connected, `libby modify sgdm.bmc.isconnected false` ramps to zero and disconnects
before the card reads. If `mirrorstate` reads `unconfirmed`, the last session crashed:
answer `held` first (see [After a crash](#after-a-crash)).

### 3. Apply a flat

```bash
libby show sgdm.bmc.flats                      # inst, quick, mean250, ..., bmc_basic
libby modify sgdm.bmc.flatten 1                # ramp to the default flat, inst
libby modify sgdm.bmc.flat mean400             # or ramp to any listed flat
libby show sgdm.bmc.status                     # holding: ... last command flat mean400
```

The flats live in the driver's folder `src/sight/driver/bmc_dm/configs/sight/flats/` and
are listed by name in its `sight.toml`. `bmc_basic`, BMC's factory flat, is refused by the
guard until BMC confirms a larger neighbor step.

### 4. Apply a shape from a file

`shape` takes a name or an absolute path. The file holds **absolute** commands from 0 to 1
(1 is 248 V): a shape is not added to the bias. Two layouts work:

| File | Layout |
|---|---|
| `.npy`, 28 x 28 | A surface, each cell placed as `actuator_map.txt` in the driver folder lays it out |
| `.npy` or `.txt`, 648 values | A vector in actuator order, index 0 to 647 |

Copy the file to hesperus, then load it by its absolute path (`~` expands to one):

```bash
ssh hespy@sight.caltech.edu mkdir -p shapes             # create the folder once, from your own machine
scp my_shape.npy hespy@sight.caltech.edu:shapes/        # copy the file over
libby modify sgdm.bmc.shape ~/shapes/my_shape.npy       # ramp to it
libby show sgdm.bmc.lastcommand                         # the file, and how many values were clipped
libby modify sgdm.bmc.saveshape '{"name": "my_shape", "note": "why"}'   # keep it by name
libby show sgdm.bmc.shapes                              # my_shape is now listed
libby modify sgdm.bmc.shape my_shape                    # load it by name next time
```

- **Check the orientation of every new file** on the pupil camera before trusting it, as
  acceptance check 4 does with the F. The `.txt` files in the driver's `flats/` folder
  (`flat_inst.txt`, `flat_500.txt`) are stored transposed: loaded by path they put the
  flat on the mirror flipped across its diagonal. Load those flats by name instead.
- The guard refuses a file whose neighboring values differ by more than 0.15, and values
  above 0.98 are clipped; `lastcommand` and `atlimit` say how many.
- To send values from a script rather than a file, use `command` (see
  [Command formats](#command-formats)).

### 5. Finish

```bash
libby modify sgdm.bmc.zero 1                   # ramp to 0 V
libby show sgdm.bmc.mirrorstate                # zeroed
```

Leave the daemon running. Once the mirror reads `zeroed`, the bench operator may switch the
driver box off.

## In more detail

The sections above are the everyday guide; the rest of this page explains how the daemon
behaves. The module docstring of `daemons/sgdm/bmc` is the authority, and
{doc}`../bmc_testing` covers how it is tested and its known issues.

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
| `saveshape` | `'{"name": "aligned_dec08", "note": "why"}'`; saves what the mirror holds |

Every routine and pattern is checked against the guard before anything moves.

### Readbacks

| Keyword | Says |
|---|---|
| `status` | Mirror state, command range, largest neighbor step and last command, in one line |
| `lastcommand`, `lastcommandtime` | What was last sent and when (UTC) |
| `commandrange`, `volts` | Lowest and highest value on the mirror, normalized and in volts |
| `neighborstep`, `atlimit` | Largest neighbor difference now; actuators at a soft limit |
| `flats`, `defaultflat`, `shapes` | What can be loaded |
| `serialnumber`, `configname`, `actuators`, `vlim`, `minimum`, `maximum`, `maxneighborstep`, `rampstep` | Fixed for the session, from the configs |
| `cardstatus`, `fiberlink`, `highvoltage` | The PCIe card and driver box, read with `bmc_ltest`. Refused while the daemon is connected or released: read them with `isconnected false` first |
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
| `/var/lib/sight/bmc/` | `last_command.npy`, the restore point `restore_point.npy`, and `shapes/` written by `saveshape` |
| `/var/log/sight/sgdm_bmc/commands_<date>.jsonl` | Every command, one line each |
