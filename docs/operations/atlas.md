# Viewing Camera Frames with atlas

[atlas](https://github.com/CaltechOpticalObservatories/atlas) is the image viewer for
SIGHT. It shows the Nuvu camera's frames live from the shared-memory stream `nuvu_frame`,
with pixel statistics, histograms and frame saving. It only reads the stream, so it never
disturbs the daemon or the frame grabber, and you can open and close it at any time.

atlas comes with sight. It is a submodule of the repository (`external/atlas`), and
`install.sh` puts it in `/opt/sight/venv` next to `sight` and `libby`, so it is on the
`hespy` PATH. The profile `sight_nuvu`, which ships with sight, sets it up for the camera,
so there is nothing to configure.

```mermaid
flowchart LR
    LIBBY["libby<br/>sgwfs.nuvu.isstreaming"]
    DAEM["sgwfs_nuvu daemon"]
    GRAB["hwacq-edttake"]
    SHM["/milk/shm/nuvu_frame.im.shm"]
    ATLAS["atlas --profile sight_nuvu"]

    LIBBY --> DAEM -->|starts and stops| GRAB -->|writes| SHM -->|read only| ATLAS

    class LIBBY,ATLAS ifc
    class DAEM,GRAB obs
    class SHM hw
```

## Quickstart

Two people, as for every camera session in {doc}`nuvu`: the **bench operator** owns the
light and says *go* before every powered step; you run the commands on hesperus.

1. **Log in with X forwarding**, so atlas can open its window on your screen. On a Mac,
   start XQuartz first; on Windows, use an SSH client with an X server, such as MobaXterm.

   ```bash
   ssh -X hespy@sight.caltech.edu
   echo $DISPLAY                   # set, e.g. localhost:10.0
   atlas --list-profiles           # sight_nuvu is listed
   ```

2. **Check the camera daemon runs**, and start it if it does not.

   ```bash
   sight status sgwfs_nuvu
   sight start sgwfs_nuvu          # only if it was not running
   libby show sgwfs.nuvu.streamstatus
   ```

3. **Open atlas and connect it to the stream.** The `&` keeps the terminal free for
   `libby`.

   ```bash
   atlas --profile sight_nuvu &
   ```

   Choose **Tools → Shared Memory → Connect to nuvu_frame**. The status bar shows
   `SHM: reading nuvu_frame`. If the camera is not streaming yet, atlas waits for the
   stream and starts showing frames once it exists.

4. **Start frames through the daemon**, following the session in {doc}`nuvu` and only
   after the bench operator's go: connect, close the shutter, set the exposure, then
   stream.

   ```bash
   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.exposuretime 10          # ms
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.streamstatus               # ok: 128x134 uint16, frames rising
   ```

   The image in atlas now updates, and the statistics panel shows the frame's mean,
   median, min and max.

5. **Watch Max in the statistics panel.** Nothing in the daemon checks the frames for too
   much light, so this is your check. The stop limits for each test are in
   {doc}`../nuvu_testing`. If Max climbs past them, block the light, then
   `libby modify sgwfs.nuvu.safe 1`.

6. **Save frames** if you need them: set **Frames** on the toolbar and press
   **Save Frame** (Ctrl+S). Files go to `~/atlas_frames/<YYYYMMDD>/` (UTC).

7. **Finish:** stop streaming, make the camera safe and end the session as {doc}`nuvu`
   says. Close atlas whenever you like; it changes nothing on the camera.

   ```bash
   libby modify sgwfs.nuvu.isstreaming false
   libby modify sgwfs.nuvu.safe 1
   ```

To look at saved frames later, without the camera: `atlas --mode tile
~/atlas_frames/<YYYYMMDD>/*.fits`.

## What the profile sets

| Setting | Value | Why |
|---|---|---|
| Stream | `nuvu_frame` | The stream `hwacq-edttake` writes for the daemon |
| Stream directory | `MILK_SHM_DIR`, then `/milk/shm` | The same lookup as the daemon |
| Display rate | 15 Hz | The camera runs near 500 Hz; atlas draws only the newest frame |
| Panels | Header, statistics (1 Hz), histogram | Mean, median, min and max of the frame or of a region |
| Saving | **Save Frame** button and a **Frames** count | Files go to `~/atlas_frames/<YYYYMMDD>/` |

The profile file is `src/sight/atlas_profiles/sight_nuvu.yaml`. To change a setting for one
session, write your own YAML (see the atlas
[configuration reference](https://caltechopticalobservatories.github.io/atlas/configuration.html))
and add `--config mine.yaml`; it overrides the profile.

## More on using it

- **Look at a region:** Shift+drag a box on the image. The statistics panel then shows the
  region beside the whole frame.
- **Change the display rate:** **Tools → Shared Memory → Set display rate...** (1 to
  120 Hz). It changes only how often atlas redraws; the camera and the stream are not
  affected.
- **Several frames in one file:** with **Frames** above 1, **Save Frame** writes a FITS
  cube with each frame's own keywords. Frames atlas could not copy in time are counted in
  the file's `NSKIPPED` header, never hidden.
- **Streaming restarts:** atlas picks the stream up again after the daemon restarts
  streaming, or after `streamcleanup` removes it and a new stream starts.
- **Stop:** **Tools → Shared Memory → Disconnect from SHM**, or close the window.

```{note}
While a multi-frame save runs, atlas's capture process keeps one CPU core busy. Keep saves
short while the real-time loop is running on hesperus.
```

## Installing and updating (admins)

atlas needs no step of its own: `install.sh` (see {doc}`index`) installs it with the rest
of sight. To bring a host that was set up before atlas came in up to date:

```bash
sudo /opt/sight/app/systemd/install.sh --checkout main   # also checks out the atlas submodule
atlas --list-profiles                                     # as hespy: sight_nuvu is listed
```

Without `--checkout`, run `sudo git -C /opt/sight/app submodule update --init` first;
`install.sh` stops and says so if a submodule is missing.

The nightly submodule PR moves `external/atlas` to atlas's latest commit. If that commit
changes atlas's dependencies, run `uv lock` in the same PR, or `install.sh`, which installs
from the lock with `--locked`, refuses to run.

## Troubleshooting

| Problem | Fix |
|---|---|
| `atlas: command not found` | Log in again so `/etc/profile.d/sight.sh` sets PATH, or run `/opt/sight/venv/bin/atlas` |
| `could not connect to display` | Log in with `ssh -X`; check `echo $DISPLAY` is set |
| `Could not load the Qt platform plugin "xcb"` | The host lacks some of Qt's X libraries. `ldd $(find /opt/sight/venv -name libqxcb.so) \| grep 'not found'` names them; ask the software team to install those packages (`libxcb-*`, `libxkbcommon-x11-0`, `libgl1`) |
| `unknown profile 'sight_nuvu'` | The host was installed before atlas came in; see [Installing and updating](#installing-and-updating-admins) |
| Connected, but no frames | The camera is not streaming: `libby show sgwfs.nuvu.streamstatus` |
| Frames are slow over SSH | Lower the display rate; X forwarding over a slow link redraws slowly |
