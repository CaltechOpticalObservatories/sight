# Viewing Camera Frames with atlas

[atlas](https://github.com/CaltechOpticalObservatories/atlas) is the image viewer for
SIGHT. It shows the Nuvu camera's frames live from the shared-memory stream `nuvu_frame`,
with pixel statistics, histograms and frame saving. It only reads the stream, so it never
disturbs the daemon or the frame grabber, and you can open and close it at any time.

atlas is installed with sight: it is a submodule of the repository (`external/atlas`), and
`install.sh` puts it in `/opt/sight/venv` next to `sight` and `libby`. The profile
`sight_nuvu`, which ships with sight, sets it up for the camera, so there is nothing to
configure.

## Starting it

atlas is a desktop program, so log in with X forwarding, or use a terminal on the hesperus
console:

```bash
ssh -X hespy@sight.caltech.edu
atlas --profile sight_nuvu
```

Then choose **Tools → Shared Memory → Connect to nuvu_frame**. The status bar shows
`SHM: reading nuvu_frame` and the file it reads.

You can connect before the camera streams. atlas waits for the stream and starts showing
frames once `isstreaming true` creates it. It also picks the stream up again after the
daemon restarts streaming or `streamcleanup` removes it.

## What the profile sets

| Setting | Value | Why |
|---|---|---|
| Stream | `nuvu_frame` | The stream `hwacq-edttake` writes for the daemon |
| Stream directory | `MILK_SHM_DIR`, then `/milk/shm` | The same lookup as the daemon |
| Display rate | 15 Hz | The camera runs near 500 Hz; atlas draws only the newest frame |
| Panels | Header, statistics (1 Hz), histogram | Mean, median, min and max of the frame or of a region |
| Saving | **Save Frame** button and a **Frames** count | Files go to `~/atlas_frames/<UTC date>/` |

The profile file is `src/sight/atlas_profiles/sight_nuvu.yaml`. To change a setting for one
session, write your own YAML (see the atlas
[configuration reference](https://caltechopticalobservatories.github.io/atlas/configuration.html))
and add `--config mine.yaml`; it overrides the profile.

## Using it

- **Read the light level from the statistics panel.** Nothing in the daemon checks the
  frames for too much light (see {doc}`nuvu`), so watch **Max**. The stop limits for
  each test are in {doc}`../nuvu_testing`.
- **Look at a region:** Shift+drag a box on the image. The statistics panel then shows the
  region beside the whole frame.
- **Change the display rate:** **Tools → Shared Memory → Set display rate...** (1 to
  120 Hz). It changes only how often atlas redraws; the camera and the stream are not
  affected.
- **Save frames:** set **Frames** to the number you want and press **Save Frame**
  (Ctrl+S). Several frames go into one FITS cube, each with its own keywords. Frames atlas
  could not copy in time are counted in the file's `NSKIPPED` header, never hidden.
- **Stop:** **Tools → Shared Memory → Disconnect from SHM**, or close the window.

```{note}
While a multi-frame save runs, atlas's capture process keeps one CPU core busy. Keep saves
short while the real-time loop is running on hesperus.
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `atlas: command not found` | Log in again so `/etc/profile.d/sight.sh` sets PATH, or run `/opt/sight/venv/bin/atlas` |
| `could not connect to display` | Log in with `ssh -X`; check `echo $DISPLAY` is set |
| `Could not load the Qt platform plugin "xcb"` | The host lacks Qt's X libraries; ask the software team to install them (`sudo apt install libxcb-xinerama0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0`) |
| `unknown profile 'sight_nuvu'` | sight was installed before atlas came in: rerun `install.sh` (see {doc}`index`) |
| Connected, but no frames | The camera is not streaming: `libby show sgwfs.nuvu.streamstatus` |
| Frames are slow over SSH | Lower the display rate; X forwarding over a slow link redraws slowly |
