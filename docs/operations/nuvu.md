# Nuvu WFS Camera (`sgwfs_nuvu`)

The daemon `sgwfs/nuvu` runs the LGS wavefront sensor camera, a Nuvu HNü 128 EMCCD
(SN06283454) on the EDT VisionLink F1 frame grabber. It sets up the camera over the Camera
Link serial line and starts the C frame grabber `hwacq-edttake`, which writes the frames
into the shared-memory stream `nuvu_frame` in `/milk/shm`. The daemon writes no frames
itself and **nothing checks the frames for too much light.**

Keywords are `sgwfs.nuvu.<keyword>`. The full test procedure, with measured results, is
{doc}`../nuvu_testing`; the host build is {doc}`../nuvu_build`.

```{warning}
**This camera can be destroyed in ways the warranty does not cover.** Read the safety
rules below before every session that powers it. Streaming through the daemon has been
run only warm with EM gain at its minimum; cooling is blocked until the camera's cooling
is confirmed (Phase 5 in {doc}`../nuvu_testing`).
```

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Off
    Off --> Connected: power on, wait 15 s,<br/>isconnected true
    Connected --> Streaming: isstreaming true
    Streaming --> Connected: isstreaming false
    Connected --> Safe: safe
    Streaming --> Safe: safe / health trip
    Safe --> Streaming: isstreaming true
    Safe --> WarmingUp: warmup
    Connected --> WarmingUp: warmup
    WarmingUp --> Ready: CCD at or above<br/>safeshutdowntemp
    Ready --> Off: isconnected false,<br/>power off
    Safe --> Off: warm CCD only:<br/>isconnected false, power off
```

## Safety rules

Short form; the full rules and what enforces each are in {doc}`../nuvu_testing`.

1. **Light plus EM gain is the one way to destroy the detector.** Keep the lens cap on and
   the room dark unless the work needs light. While the camera runs warm, the config locks
   EM gain at 1 (`emgainlimit`). Once it can be cooled: start at 1, raise it by at most
   2.5x per step, stay below 1000. Watch the peak in a stream reader whenever there is
   light.
2. **Never let a cold detector warm up by itself.** Below -60 °C, power off only after
   `warmup` and once `warmupstatus` reads `ready to power off`. `safe`,
   `isconnected false`, `sight stop` and a daemon restart do **not** warm it.
3. **The camera starts cooling as soon as it is powered,** toward its stored -45 °C
   target, until the daemon connects and sets 20 °C; its electronics heat up regardless.
   Until the cooler is confirmed: keep each power-on under 3
   minutes, wait at least 5 minutes between power-ons, and end the step if the FPGA passes
   58 °C, the power supply 42 °C or the heatsink 25 °C. The daemon's health monitor trips
   at these limits too.
4. **One process owns the camera.** Stop the daemon (`sight stop sgwfs_nuvu`) before
   NuPixel, CACAO or a bring-up script opens it.
5. **Nothing watches the frames for too much light.** Neither the daemon nor edttake
   checks them. Before any dark work, check that the light sources and lasers on the bench
   PDU are off (outlets 1, 2, 4, 9 and 14, see {doc}`power`).
6. **Keep the camera's environment in range:** 50 mm clear around the vents, ambient at
   most 30 °C, and watch for condensation on a cold camera. Overheating or condensation
   means power off now.
7. **Change cables only with both the camera and hesperus off.** Never pull the Camera
   Link cable to stop something.
8. **Do not switch off the EM gain cold guard** (`emgaincoldguard`) or change the limits
   in the config without the software team.
9. **Never run** Nuvu's `nc-install-edt.bash` (it reinstalls the unpatched EDT driver,
   which locks up hesperus) or the vendor examples "Gains Offsets Temp" (EM gain about
   2500) and "Simple Acquisition" (opens the shutter).

## Power

```{warning}
**Unresolved.** The camera is on **outlet 5** of the bench PDU at 192.168.1.11, which the
`sgpower_nps1` daemon does not drive yet (see {doc}`power`). Until it does, the camera is
switched by hand as described under "Camera power" in {doc}`../nuvu_testing`, and only with
the bench operator's go. After power-on, wait 15 s before connecting. After an emergency
power-off, keep it off for at least 5 minutes.
```

## A session

Two people: the **bench operator** owns the lens cap, the light and the cooling and says
*go* before every powered step; the **remote operator** runs the commands on hesperus.

```bash
# Check the daemon runs, nothing else holds the camera and the outlet is off
sight status sgwfs_nuvu
pgrep -a edttake                                 # none, or the daemon's own
pgrep -a nuPixel                                 # none
libby show sgwfs.nuvu.isconnected                # false

# Wait for the bench operator's go, switch outlet 5 on and wait 15 s
libby modify --timeout 60 sgwfs.nuvu.isconnected true   # about 6 s, 16 s after power-up
libby show sgwfs.nuvu.serialnumber               # SN06283454
libby show 'sgwfs.nuvu.%temp'                    # read every temperature
libby show sgwfs.nuvu.health                     # ok

# Take dark frames
libby modify sgwfs.nuvu.shutter close
libby modify sgwfs.nuvu.exposuretime 10          # ms
libby modify sgwfs.nuvu.isstreaming true
libby show sgwfs.nuvu.streamstatus               # ok: 128x134 uint16, frames rising
# Watch the frames: atlas --profile sight_nuvu, then Tools > Shared Memory > Connect
libby show sgwfs.nuvu.framerate                  # read the rate measured from the stream
libby modify sgwfs.nuvu.isstreaming false

# End warm
libby modify sgwfs.nuvu.safe 1
libby show sgwfs.nuvu.ccdtemp
libby modify sgwfs.nuvu.isconnected false
# Switch outlet 5 off and read it back
```

**Ending cold** (the CCD was cooled, or you are not sure): `libby modify sgwfs.nuvu.warmup
1`, then read `libby show sgwfs.nuvu.warmupstatus` every minute or so until it starts with
`ready to power off`. Only then `isconnected false` and power off. A warm-up gives up after
30 minutes with `failed: <reason>`; if that happens, keep the camera powered and call the
software team.

## Keywords

`libby describe sgwfs.nuvu.<keyword>` gives each one's full description and units.

**Connection and safety**

| Keyword | Does |
|---|---|
| `isconnected` | `true` connects (loads the EDT config, checks the serial number, loads readout mode 1, sets the 20 °C connect target and closes again if the camera refuses it); `false` makes the camera safe and closes it |
| `safe` | Stops acquisition and streaming, EM gain to its minimum, shutter closed. Does not warm the detector |
| `shutdown` | Makes the camera safe, closes it and stops the daemon |
| `status` | The driver's status as a `(code, message)` string |
| `serialnumber`, `model`, `detector`, `firmware` | Identity |

**Temperatures and warm-up**

| Keyword | Does |
|---|---|
| `ccdtemp`, `controllertemp`, `powersupplytemp`, `fpgatemp`, `heatsinktemp` | Readings, °C |
| `targettemp` | The detector target; the camera ramps to it. Refused below `mintargettemp`, during a warm-up and, while tripped, below `triptargettemp` |
| `mintargettemp` | Coldest target accepted (-60 °C on air cooling, -65 °C on liquid) |
| `safeshutdowntemp` | CCD temperature above which the camera may be powered off |
| `warmup` | Stops streaming, makes the camera safe and sets a warm target. Takes minutes |
| `warmupstatus` | `idle`, `warming: ...`, `ready to power off: ...` or `failed: <reason>` |

**Readout**

| Keyword | Does |
|---|---|
| `exposuretime`, `waitingtime` | ms; change while streaming |
| `shutter` | `open`, `close` or `auto`; changes while streaming |
| `readoutmode`, `readoutmodes` | Mode number and the list. A change takes about 5 s, restarts streaming and resets EM gain, analog gain and offset; the driver zeroes the EM gain register after each load and checks it reads back 0 |
| `readouttime`, `nominalframerate` | What the current settings give |
| `triggermode` | `internal`, or an external mode such as `ext_low_high`. Restarts streaming |

**Gain**

| Keyword | Does |
|---|---|
| `emgain` | Calibrated EM gain. Refused above `emgainlimit` (1 while warm; Nuvu's ceiling is 1000), above its minimum while the CCD is warmer than `emgainmaxccdtemp` (-30 °C), and during a warm-up or a trip |
| `emgaincoldguard` | `false` lifts the warm-CCD refusal. It is logged, and every connect turns it back on. Do not change it without the software team |
| `analoggain`, `analogoffset` | Restart streaming |

**Frames**

| Keyword | Does |
|---|---|
| `isstreaming` | `true` starts the acquisition and the grabber; `false` stops both |
| `isacquiring` | Whether the camera is acquiring |
| `streamstatus` | `ok: <size>, <frames>, <writer>`, `idle: ...`, `missing`, `incompatible: <reason>` or `unavailable: <reason>` |
| `streamingerror` | Why the grabber last stopped by itself; empty if it did not |
| `streamcleanup` | Stops streaming and removes the stream; the next start creates a fresh one |
| `imageregion` | Where the 128 x 128 image sits in each 128 x 134 frame |
| `framerate`, `frameage` | Measured from the stream: rate, and seconds since the last frame |

**Health**

| Keyword | Does |
|---|---|
| `health` | `ok`, `tripped: <reason>`, `stalled: <time>` (streaming without new frames), `unknown: ...` or `failed: ...` |
| `temperaturelimits` | The limits in force, from the config |
| `triptargettemp` | Target a trip sets, unless the target is already warmer |
| `healthreset` | Ends a trip once every temperature is inside its limits; refused otherwise |

## Health trips

The daemon reads the temperatures every 10 s. When one is outside `temperaturelimits` it
makes the camera safe, raises the target to `triptargettemp` and sets `health` to
`tripped: <reason>`. Streaming, EM gain above its minimum and a colder target are then
refused. A reconnect keeps the trip; a daemon restart clears it.

To recover: let the temperature come back inside its limit (or power off, if it is the
electronics overheating), then `libby modify sgwfs.nuvu.healthreset 1`. That is refused
with `still outside the limits: ...` until every reading is back inside.

## Frames and shared memory

The frames go into the ImageStreamIO stream `nuvu_frame`, which lives in shared memory on
hesperus:

| Item | Value |
|---|---|
| File | `/milk/shm/nuvu_frame.im.shm` (the stream's semaphores are inside it) |
| Backing | `/milk/shm`, a RAM tmpfs mounted at boot from `/etc/fstab`; nothing in it survives a reboot |
| Override | `MILK_SHM_DIR` names another directory; MILK tools and the daemon both honour it |
| Format | 128 x 134 uint16 frames; the 128 x 128 image sits where `imageregion` says |
| Writer | `/opt/edttake/bin/hwacq-edttake`, started and stopped by the daemon; nothing else writes it |

```bash
ls -l /milk/shm/                                 # nuvu_frame.im.shm while a stream exists
df -h /milk/shm                                  # check the tmpfs is mounted
libby show sgwfs.nuvu.streamstatus               # ok, idle, missing, incompatible or unavailable
```

- Watch the frames with atlas: `atlas --profile sight_nuvu` (see {doc}`atlas`). A MILK
  tool (`milk-streamCTRL`) or the ImageStreamIO Python bindings also read the stream.
  **Never write to it, and never delete the file by hand**: use
  `libby modify sgwfs.nuvu.streamcleanup 1`, which stops streaming first.
- If neither `MILK_SHM_DIR` nor `/milk/shm` exists, the stream would land in the daemon's
  private `/tmp`, where no reader sees it. The daemon refuses `isstreaming true` and
  `streamstatus` reads `unavailable`. Ask the software team to mount the tmpfs (see
  {doc}`../software_build`), then `sight restart sgwfs_nuvu`. `df -h /milk/shm` must show
  `tmpfs`; a plain directory works but puts the stream on disk.
- The camera does not count dropped frames: compare `framerate` with
  `nominalframerate` (3 to 6% loss is normal today).

## Handing the camera to another program

The camera daemon has no hand-off keyword. For NuPixel, CACAO or a bring-up script:

```bash
libby modify sgwfs.nuvu.safe 1
sight stop sgwfs_nuvu            # make it safe and close it; the unit also stops edttake
# Run the other program and let it exit
sight start sgwfs_nuvu
libby modify --timeout 60 sgwfs.nuvu.isconnected true
```

The daemon holds the lock `/run/lock/nuvu_pdv0_0.lock` while connected. The bring-up
scripts respect it; NuPixel and CACAO do not, so stopping the daemon first is essential.

## When something is refused

| Reply contains | Meaning and fix |
|---|---|
| `not connected` | `libby modify --timeout 60 sgwfs.nuvu.isconnected true`; is the camera powered? |
| `temperature limit tripped (...)` | See [Health trips](#health-trips) |
| `while the detector warms up for power-off` | A warm-up is running; wait for `warmupstatus` |
| `below limits.min_target_temp` | The target is colder than `mintargettemp` allows |
| `still outside the limits: ...` | `healthreset` before the temperatures recovered; wait |
| `streams would go to /tmp, ...` | `/milk/shm` is missing; see [Frames and shared memory](#frames-and-shared-memory) |
| `grabber stopped: ...` | edttake exited; read `streamingerror` and the log, then `isstreaming true` again |
| Connect refused, naming a lock file | Another program holds the camera; find it with `fuser -v /dev/pdv0_*` |

## If something goes wrong

1. **Light first:** block the beam or put the cap on.
2. `libby modify sgwfs.nuvu.safe 1`.
3. **Overheating or condensation:** power the camera off now (outlet 5) and keep it off
   for at least 5 minutes. Any other thermal doubt: `warmup`, and wait for ready.
4. **Daemon or broker not answering:** `sight stop sgwfs_nuvu` (it makes the camera safe;
   the unit kills it after 10 s), read `sight logs sgwfs_nuvu`, start it again, then
   `safe`, then `warmup` if the CCD is cold.
5. **hesperus hangs:** stop all camera work and tell the software team.

## Config

`config/sgwfs/sgwfs_nuvu.yaml`, deployed to `/etc/sight/sgwfs_nuvu.yaml`. It holds the
expected serial number, EM gain limits, the temperature limits, the connect, trip and
warm-up targets (20 °C while the camera has no coolant), the
monitor period and the grabber paths. The daemon reads it only at start: after changing a
key, `sight deploy --force sgwfs_nuvu` (this replaces the host's copy with the repo's) and
`sight restart sgwfs_nuvu`.
