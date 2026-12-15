# BMC Deformable Mirror (`sgdm_bmc`)

```{include} ../../daemons/sgdm/README.md
:start-line: 1
```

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
libby modify sgdm.bmc.release 1        # ramps to zero and closes the card
libby show sgdm.bmc.mirrorstate        # released
# ... the RTC runs, and closes the mirror when it is done ...
libby modify sgdm.bmc.takeover 1       # reopens the card, sending nothing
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
