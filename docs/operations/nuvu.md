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
   target, and its electronics heat up. Connecting sets a 20 °C target, but on the bench
   the CCD kept cooling at about 15 °C a minute after it (11 to -1 °C in the minute after
   connecting, 2026-12-16), so do not rely on the target to stop it; the time limit and
   the CCD's -25 °C limit do. Until the cooler is confirmed: keep each power-on under 3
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

The camera is on **outlet 5** of the bench PDU at 192.168.1.11. The `sgpower_nps1` daemon
does not drive that PDU yet (see {doc}`power`), so switch it with the `wti_nps` library
that `hespy` already has. On hesperus, `hespy` has this as the command `nuvu_outlet`
(`~/.local/bin/nuvu_outlet`; a shell opened before that existed needs the full path). To
recreate it, or to use it in another account, paste this function into the shell:

```bash
nuvu_outlet() {   # status, on or off; prints the camera and light outlets afterwards
    ( cd ~/test/pdu/src && /opt/rtc_python/rtc_venv3.14.4/bin/python - "${1:-status}" <<'PY'
import sys
from wti_nps import WtiNps
pdu = WtiNps(log=False)
pdu.connect("192.168.1.11")
pdu.initialize()
if sys.argv[1] == "on":
    pdu.outlet_on(5)
elif sys.argv[1] == "off":
    pdu.outlet_off(5)
for outlet in (5, 1, 2, 4, 9, 14):
    state = pdu.outlet_status(outlet)
    print(outlet, pdu.get_outlet_name(outlet), {True: "ON", False: "off"}.get(state, "UNKNOWN"))
pdu.disconnect()
PY
    ) 2>&1 | grep -v INFO
}
```

Switch it on only with the bench operator's go, and wait 15 s before connecting. Keep it
off for at least 5 minutes between power-ons. Treat `UNKNOWN` as on until it reads off.

## Using the camera

Two people: the **bench operator** owns the lens cap, the light and the bench and says *go*
before every power-on; the **remote operator** runs the commands on hesperus. Run
[Before the first session](startup.md#before-the-first-session) first, and keep
`sight logs sgwfs_nuvu -f` open in a second terminal.

Send `libby` commands from one terminal, one at a time, and wait for each to return. The
daemon handles one request at a time, so a request from elsewhere while it connects (about
14 s) or starts streaming waits, and can time out.

The camera has no cooling yet, so **every power-on is under 3 minutes** from outlet on to
outlet off. Plan the steps before switching on, and note the time you do.

Change only the shutter, the exposure and streaming in these sessions. Leave `emgain`,
`emgaincoldguard`, `analoggain`, `analogoffset` and `readoutmode` alone; a readout mode load
is where the camera's ADC resync fault (step 3) came from.

1. **Check nothing holds the camera and everything is off.**

   ```bash
   sight status sgwfs_nuvu                       # active
   pgrep -a nuPixel                              # nothing
   libby show sgwfs.nuvu.isconnected             # False
   nuvu_outlet                                   # 5 Nuvu off, and every light outlet off
   ```

2. **Bench check, then power on.** The bench operator checks the lens cap is on (or the ND
   filters are in place, for light), the room lights and light sources are off, and the
   vents are clear, then says go.

   ```bash
   nuvu_outlet on                                # 5 Nuvu ON; note the time
   sleep 15
   ```

3. **Connect and check.** Connecting takes about 14 s.

   ```bash
   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby show sgwfs.nuvu.serialnumber            # SN06283454
   libby show sgwfs.nuvu.targettemp              # 20 C, set by connect
   libby show sgwfs.nuvu.emgain                  # 1
   libby show sgwfs.nuvu.health                  # ok (unknown for the first 10 s)
   libby show 'sgwfs.nuvu.%temp'                 # every temperature
   ```

   Stop (step 6) if the FPGA reads above 58 °C, the power supply above 42 °C, the heatsink
   above 25 °C or the CCD below -25 °C.

   If the connect fails and the log shows `'ld 1': camera answered ERROR: ... Unable to
   resync ads5263 clock`, the camera's firmware could not sync its ADC (seen once in five
   connects). Power off, wait the full 5 minutes and try once more. If it fails again, stop
   and tell the software team.

4. **Stream dark frames.**

   ```bash
   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.exposuretime 1        # ms
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.streamstatus            # ok: 128x134 uint16 ..., frames rising
   libby show sgwfs.nuvu.framerate               # about 515 Hz at 1 ms, after a second or two
   ```

   In atlas (`atlas --profile sight_nuvu`, connected to `nuvu_frame` as {doc}`atlas`
   describes) the frame count climbs, and a dark frame has a median near 3520 ADU (the
   bias) and a spread of about 11 ADU. Its statistics update once a second, so hold each
   setting for a few seconds before reading them.

5. **Change the exposure while streaming** and check each before the next.

   ```bash
   libby modify sgwfs.nuvu.exposuretime 10       # about 100 Hz
   libby modify sgwfs.nuvu.exposuretime 100      # about 10 Hz, median up about 60 ADU
   libby modify sgwfs.nuvu.exposuretime 1        # back to about 515 Hz
   ```

   100 ms is the longest exposure run on the camera so far; stay at or below it.

   Stop at once if any pixel (Max in atlas) passes 30000 ADU. If the 100 ms median is
   more than 100 ADU above the 1 ms median, light is reaching the detector: stop and
   check the cap and the room before going longer.

6. **End warm and power off,** inside the 3 minutes.

   ```bash
   libby modify sgwfs.nuvu.isstreaming false
   libby modify sgwfs.nuvu.safe 1
   libby modify sgwfs.nuvu.isconnected false
   nuvu_outlet off                               # 5 Nuvu off
   ```

If `health` turns to `tripped: ...`, the daemon has already made the camera safe: go to
step 6 and power off. A trip does not switch the outlet.

### First light

Light is safe on this camera only at EM gain 1, which the warm config locks. Follow the
steps above with these changes, and only after Phase 8 in {doc}`../nuvu_testing` has been
run once:

- The bench operator puts the ND filters in and starts with the source at its faintest.
- Start at 1 ms and raise the exposure or the source in small steps, watching Max in atlas.
- Aim for a peak about 4400 ADU above the bias (a quarter of the 17,700 ADU full well).
- Stop (block the light, then `isstreaming false`) if Max passes 8800 ADU above the bias,
  about 12,300 ADU.

### Ending cold

Only once the camera can be cooled: if the CCD was cooled, or you are not sure,
`libby modify sgwfs.nuvu.warmup 1`, then read `libby show sgwfs.nuvu.warmupstatus` every
minute or so until it starts with `ready to power off`. Only then `isconnected false` and
power off. A warm-up gives up after 30 minutes with `failed: <reason>`; if that happens,
keep the camera powered and call the software team.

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
  tool (`milk-streamCTRL`) or the ImageStreamIO Python bindings also read the stream;
  pyMilk needs `MILK_SHM_DIR=/milk/shm` in its environment, which the `hespy` shell sets.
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
