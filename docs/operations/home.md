# Operating SIGHT

Everything runs on hesperus, as the shared account `hespy`. Every block of commands on
these pages has a copy button (top right of the block): paste it into your hesperus
terminal. Lines starting with `#`, and text after `#` at the end of a line, say what you
should see; the shell ignores them.

```bash
ssh hespy@sight.caltech.edu  # ssh -X instead to view camera frames
```

New to the daemons? Read {doc}`quickstart` once first.

```{warning}
The camera and the mirror can both be damaged permanently. Read the
[camera safety rules](wfs.md#safety-rules) before any session that powers the camera, and
let the bench operator say *go* before every power-on.
```

## A day on the bench

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} 1. Before the first session
:link: startup
:link-type: doc

Who else is on, `sight doctor`, the host checks, the daemons answer. Nothing powers on.
:::

:::{grid-item-card} 2. Camera session
:link: wfs
:link-type: doc

Power on with the bench operator's go, connect, stream dark frames, end warm. Every
power-on under 3 minutes.
:::

:::{grid-item-card} 3. Mirror session
:link: dm
:link-type: doc

Check the daemon, switch the driver box on, load the flat, align with Zernikes, save the shape.
:::

:::{grid-item-card} 4. End of day
:link: startup
:link-type: doc

Camera off and disconnected, light outlets off, mirror at zero, driver box off. Daemons
stay running.
:::
::::

## Command sheets

Every command on one page, ready to copy: the demo step by step, then everything you can
do on your own.

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} Camera command sheet
:link: wfs_commands
:link-type: doc

Power, connect, stream, change the exposure, and the keywords never to touch.
:::

:::{grid-item-card} Mirror command sheet
:link: dm_commands
:link-type: doc

Flats, Zernikes, pokes, patterns, routines, saving shapes and handing over.
:::
::::

## Find it by task

| I want to | Go to |
|---|---|
| Log in and check my account works | [Logging in](quickstart.md#logging-in) |
| Check hesperus before powering anything | [Before the first session](startup.md#before-the-first-session) |
| Power the camera and stream dark frames | [Using the camera](wfs.md#using-the-camera) |
| See the camera's frames live | [atlas quickstart](atlas.md#quickstart) |
| Put light on the camera | [First light](wfs.md#first-light) |
| Flatten the mirror and check it moves | [Mirror start of day](dm.md#start-of-day) |
| Align with Zernikes and save the result | [Aligning](dm.md#aligning) |
| Load a mirror shape from a file | [A shape from a file](dm.md#a-shape-from-a-file) |
| Know what a mirror keyword takes | {doc}`dm_keywords` |
| Know what a camera keyword does | [Camera keywords](wfs.md#keywords) |
| Read the mirror's `status` | [Reading `status`](dm_keywords.md#reading-status) |
| Script the mirror (wait on a state, read fields) | [Scripts](dm_keywords.md#scripts) |
| Hand the camera or mirror to another program | [Camera](wfs.md#handing-the-camera-to-another-program), [mirror](dm.md#handing-the-mirror-to-the-rtc) |
| Switch an outlet | {doc}`power` |
| End the day | [At the end of the day](startup.md#at-the-end-of-the-day) |
| Run the mirror's first-session checks | [First-session checks](dm.md#first-session-checks) |

## When something goes wrong

1. **Make the device safe.** Camera: block the light, then `libby modify sg.wfs.safe 1`.
   Mirror: `libby modify sg.dm.zero 1`.
2. **Read what it said.** A refusal leaves the device as it was; the reason is in the reply
   and in `sight logs <instance>`.
3. **Look it up:** [camera refusals](wfs.md#when-something-is-refused),
   [camera problems](wfs.md#if-something-goes-wrong),
   [mirror problems](dm.md#when-something-goes-wrong),
   [any daemon](quickstart.md#when-something-goes-wrong).
4. **Tell the software team** what you ran, what it printed, and the time.
