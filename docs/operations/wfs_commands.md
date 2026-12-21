# Camera Command Sheet (`sg.wfs`)

Every command for the wavefront sensor camera, ready to copy. The safety rules and the reasons behind each step are on {doc}`wfs`; read them before the first powered session.

Run everything on hesperus as `hespy`. The camera runs warm with the cap on and EM gain locked at 1: every power-on stays under 3 minutes from outlet on to outlet off, with at least 5 minutes off before the next.

## Part 1: the demo, step by step

**Before the audience** (camera off)
```bash
# Terminal A: the only terminal that talks to the daemon while powered
ssh hespy@sight.caltech.edu
sight status                   # sg_wfs active
libby show sg.wfs.isconnected  # False
nuvu_outlet                    # 5 and every light outlet off

# Terminal B: the viewer; shows the last frame until streaming starts
ssh -X hespy@sight.caltech.edu
atlas --profile sight_wfs

# Terminal C (optional, on screen)
sight logs sg_wfs -f
```
Bench operator: cap on, lights off. The daemon serves one request at a time, so a `libby show` from another terminal during connect times out.

**Talking points, unpowered** (no time limit)
```bash
sight status
libby list sg.wfs.%
libby describe sg.wfs.emgain
libby show sg.wfs.temperaturelimits
```

**Powered part** (target 2:15, hard stop 3:00; pace by the clock comments)
```bash
nuvu_outlet on; sleep 15               # 0:00  5 Nuvu ON
libby modify --timeout 60 sg.wfs.isconnected true  # 0:15  True after about 14 s
libby show sg.wfs.serialnumber         # 0:30  SN06283454
libby show sg.wfs.targettemp           #       20 C
libby show sg.wfs.emgain               #       1
libby show 'sg.wfs.%temp'              #       all inside limits
libby modify sg.wfs.shutter close      # 0:45
libby modify sg.wfs.exposuretime 1     #       ms
libby modify sg.wfs.isstreaming true   #       atlas live, median about 3520 ADU
libby show sg.wfs.streamstatus         # 1:00  ok, frames rising
libby show sg.wfs.framerate            #       about 515 Hz
libby show sg.wfs.health               #       ok
libby modify sg.wfs.exposuretime 10    # 1:15  about 100 Hz
libby modify sg.wfs.exposuretime 100   #       10 Hz, median up about 60 ADU
libby modify sg.wfs.isstreaming false  # 1:50  atlas freezes
libby modify sg.wfs.safe 1             #       safe True
libby modify sg.wfs.isconnected false
nuvu_outlet off                        # 2:10  5 Nuvu off
```

**Stop at once** (jump to the 1:50 line) on any temperature past its limit, `health` tripped, Max in atlas above 30000 ADU, or the clock passing 2:30.

**Connect fails with "Unable to resync ads5263 clock"**
```bash
nuvu_outlet off  # wait the full 5 minutes, then try once more
```

**Passive run** (instead of the powered part by hand)
```bash
# about 90 s powered; prints what to look for in atlas
~/tests/daemon_c/demo.sh
```
Ctrl-C stops it early and still ends safe, disconnected and off. It refuses to start until the camera has been off 5 minutes.

**Hands-on** (its own power-on, at least 5 minutes after the last one)
```bash
nuvu_outlet on; sleep 15
libby modify --timeout 60 sg.wfs.isconnected true
libby modify sg.wfs.shutter close
libby modify sg.wfs.exposuretime 1
libby modify sg.wfs.isstreaming true
libby modify sg.wfs.exposuretime 10   # about 100 Hz
libby modify sg.wfs.exposuretime 100  # 10 Hz, median up about 60 ADU
libby modify sg.wfs.exposuretime 1    # back to about 515 Hz
```

**End** (always, inside the 3 minutes)
```bash
libby modify sg.wfs.isstreaming false
libby modify sg.wfs.safe 1
libby modify sg.wfs.isconnected false
nuvu_outlet off
```

## Part 2: commanding the camera on your own

With the cap on every frame is dark, so exposure shows as frame rate, median and hot pixels in atlas, not a picture. The camera cools at about 15 °C a minute once connected even though `targettemp` reads 20 °C; the 3 minute limit is what keeps the CCD clear of the -25 °C stop.

### Looking (nothing changes)
| Command | What it tells you |
|---|---|
| `libby show sg.wfs.isconnected` | Whether the daemon has the camera open |
| `libby show sg.wfs.status` | The driver's status as a `(code, message)` string |
| `libby show sg.wfs.serialnumber` | SN06283454; also `model`, `detector`, `firmware` |
| `libby show 'sg.wfs.%temp'` | Every temperature and target at once, °C |
| `libby show sg.wfs.temperaturelimits` | The limits in force, from the config |
| `libby show sg.wfs.health` | `ok`, `tripped: <reason>`, `stalled: <time>` or `unknown` (first 10 s) |
| `libby show sg.wfs.emgain` | 1, and locked there while warm |
| `libby show sg.wfs.exposuretime` | Exposure in ms |
| `libby show sg.wfs.readouttime` | What the current settings give; also `nominalframerate` |
| `libby show sg.wfs.streamstatus` | `ok: <size>, <frames>, <writer>`, `idle`, `missing` or a reason |
| `libby show sg.wfs.framerate` | Measured from the stream, Hz |
| `libby show sg.wfs.frameage` | Seconds since the last frame |
| `libby show sg.wfs.streamingerror` | Why the grabber last stopped by itself; empty if it did not |
| `libby list sg.wfs.%` | Every keyword |
| `libby describe sg.wfs.<keyword>` | What a keyword does and what it accepts |

### Power and connection
| Command | What it does |
|---|---|
| `nuvu_outlet` | Shows outlet 5 (camera) and the light outlets; `UNKNOWN` counts as on |
| `nuvu_outlet on` | Powers the camera. Bench operator's go first, then wait 15 s |
| `libby modify --timeout 60 sg.wfs.isconnected true` | Connects (about 14 s) and sets the 20 °C target |
| `libby modify sg.wfs.safe 1` | Stops streaming, EM gain to its minimum, shutter closed |
| `libby modify sg.wfs.isconnected false` | Makes the camera safe and closes it |
| `nuvu_outlet off` | Powers the camera off. Then 5 minutes before the next power-on |

### Streaming and exposure
| Command | What it does |
|---|---|
| `libby modify sg.wfs.shutter close` | Keeps the shutter shut; changes while streaming |
| `libby modify sg.wfs.exposuretime 1` | Exposure in ms, changes while streaming: 1 ms gives about 515 Hz |
| `libby modify sg.wfs.isstreaming true` | Starts acquisition and the frame grabber; atlas goes live |
| `libby modify sg.wfs.isstreaming false` | Stops both; atlas freezes on the last frame |
| `libby modify sg.wfs.healthreset 1` | Ends a trip once every temperature is back inside its limits |

Exposure is tested from 1 to 100 ms; stay at or below 100 ms. If the 100 ms median is more than 100 ADU above the 1 ms median, light is reaching the detector: stop and check the cap.

### Never touch
`emgain`, `emgaincoldguard`, `analoggain`, `analogoffset`, `readoutmode`, `targettemp` and `warmup`. EM gain plus light is the one way to destroy the detector, a readout mode load is where the ADC resync error came from, and the cooler has no coolant yet.

### Things to try on your own (one power-on, under 3 minutes)
```bash
nuvu_outlet on; sleep 15
libby modify --timeout 60 sg.wfs.isconnected true
libby modify sg.wfs.shutter close
libby modify sg.wfs.isstreaming true
for ms in 1 2 5 10 20 50 100; do libby modify sg.wfs.exposuretime $ms; sleep 4; libby show sg.wfs.framerate; done
libby show 'sg.wfs.%temp'
libby modify sg.wfs.exposuretime 1
libby modify sg.wfs.isstreaming false
libby modify sg.wfs.safe 1
libby modify sg.wfs.isconnected false
nuvu_outlet off
```
Watch the frame rate fall as the exposure grows, and the median and hot pixels rise in atlas. The exposures between 1 and 100 ms were not each run on the camera, but all sit inside the tested range.

### Habits
- Note the time at `nuvu_outlet on`, and end before 3:00 even mid-step.
- Send commands from one terminal while powered, and paste one at a time: pasted all at once they stream for about 1 s.
- If `health` reads `tripped`, the camera is already safe: stream off, disconnect, outlet off.
- If anything looks wrong, `libby modify sg.wfs.safe 1`, then disconnect and `nuvu_outlet off`.
