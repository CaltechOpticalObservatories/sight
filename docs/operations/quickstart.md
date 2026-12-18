# Quickstart: Controlling SIGHT Through the Daemons

Every SIGHT device is driven by one daemon running on hesperus. To control one, log in to
hesperus and use two commands: `sight` starts, stops and inspects the daemons, and `libby`
reads and writes their keywords. This page shows how to log in, explains how the daemons
behave, and walks through a first session. Before the first powered session of a day, run
the checks in {doc}`startup`. The device pages that follow cover each daemon in detail.
Read the one for your device before you change anything on it.

```mermaid
flowchart LR
    YOU["You, on hesperus"]
    SIGHT["sight<br/>start, stop, status, logs"]
    LIBBY["libby<br/>show, modify, waitfor"]
    BROKER["RabbitMQ broker<br/>sight.caltech.edu"]
    UNIT["sight@&lt;instance&gt;<br/>systemd service"]
    DAEM["Daemon<br/>owns one device"]
    HW["Device"]

    YOU --> SIGHT --> UNIT --> DAEM
    YOU --> LIBBY <--> BROKER <--> DAEM
    DAEM --> HW

    class YOU,SIGHT,LIBBY ifc
    class BROKER,UNIT,DAEM obs
    class HW hw
```

## Renamed daemons

On 2026-12-18 the daemons moved to one group, `sg`, named by role. The old names no longer
answer; scripts and notes that use them need the new ones:

| Old instance | New instance | Old keywords | New keywords |
|---|---|---|---|
| `sgwfs_nuvu` | `sg_wfs` | `sgwfs.nuvu.*` | `sg.wfs.*` |
| `sgdm_bmc` | `sg_dm` | `sgdm.bmc.*` | `sg.dm.*` |
| `sgpower_nps1` | `sg_power` | `sgpower.nps1.*` | `sg.power.*` |

The mirror's saved shapes and shape files moved from `/var/lib/sight/bmc/` to
`/var/lib/sight/dm/`, and its command history from `/var/log/sight/sgdm_bmc/` to
`/var/log/sight/sg_dm/`. The atlas profile is now `sight_wfs`. The naming rule is on
{doc}`index`, under Naming.

## Logging in

Everyone works as the shared account `hespy`, which the daemons also run as:

```bash
ssh hespy@sight.caltech.edu
```

To view camera frames in {doc}`atlas`, log in with `ssh -X` instead.

`hespy` is already set up: it is in the `sight-ops` group, `sight`, `libby` and `atlas` are
on its PATH (through `/etc/profile.d/sight.sh`, with tab completion for `libby`), and
`~/.libby/cli_config.yaml` points `libby` at the broker. Check it all works:

```bash
sight doctor              # report what is wrong with the host or account, and the fix
sight status              # list every deployed daemon
libby list sg.wfs.%       # confirm the broker answers and lists the camera daemon
```

Because the account is shared, every session sees the same files, shell history and
`libby` config. Do not edit `~/.libby/cli_config.yaml` or the files in `/etc/sight`
without telling the software team.

If `libby` reports no broker, the config is missing. Rebuild it from the broker login in
`/etc/sight/secrets.env`, without the password being typed or echoed:

```bash
( set -a; . /etc/sight/secrets.env; umask 077; mkdir -p ~/.libby
  printf 'transport: rabbitmq\nrabbitmq_url: amqp://%s:%s@sight.caltech.edu\n' \
      "$SIGHT_RABBITMQ_USER" "$SIGHT_RABBITMQ_PASSWORD" > ~/.libby/cli_config.yaml )
```

If the broker password contains `@`, `/` or `:`, percent-encode them in the URL (`%40`,
`%2F`, `%3A`) by editing the file by hand.

## How the daemons work

**One daemon per device.** The daemon is the only process that opens its device. A
bring-up script, a vendor GUI (NuPixel) or the real-time loop (CACAO) can open the
device only after the daemon has let go of it: stop the daemon, or use its hand-off
keyword where it has one.

**Instances.** Each running daemon is an instance of the systemd unit `sight@`, named
`sg_<peer>`:

| Instance | Device | Keywords | Page |
|---|---|---|---|
| `sg_wfs` | Nuvu HNü 128 EMCCD, LGS wavefront sensor | `sg.wfs.*` | {doc}`wfs` |
| `sg_dm` | BMC kilo-DM deformable mirror | `sg.dm.*` | {doc}`dm` |
| `sg_power` | WTI NPS network power switch, rack | `sg.power.*` | {doc}`power` |
| (none yet) | Fast steering mirrors on the Galil | `sg.fsm.*` when written | daemon not written yet; see {doc}`../fsm_build` |

**Keywords.** Everything you can read or set on a device is a keyword, addressed as
`sg.<peer>.<keyword>`, for example `sg.wfs.ccdtemp`. Names are lowercase letters
only, states start with `is` (`isconnected`, `isstreaming`), and units are in the
keyword's description rather than its name. There are four kinds:

| Kind | Example | How to use it |
|---|---|---|
| Value you read | `libby show sg.wfs.ccdtemp` | Read only |
| Setting | `libby modify sg.wfs.exposuretime 10` | Write a new value; read it back with `show` |
| Trigger | `libby modify sg.dm.safe 1` | Writing any value runs the action. `1` is the convention |
| Structured | `libby modify sg.dm.saveshape '{"name": "aligned"}'` | A JSON object in single quotes |

**Every daemon has the same basics:**

| Keyword | Does |
|---|---|
| `isconnected` | Reads whether the daemon holds the device. Write `true` to connect, `false` to make the device safe and let go of it |
| `status` | One line saying what state the device is in |
| `safe` | Puts the device in its safe state and stays connected (not on the power switch) |
| `shutdown` | Makes the device safe, lets go of it and stops the daemon |

**Refusals are normal.** The daemons enforce the safety rules. When a write is refused,
`libby` prints the reason and the device is left as it was. Read the reason before you
try anything else; the device pages list the common ones.

**Stopping a daemon makes its device safe.** `sight stop` runs the daemon's own shutdown,
the same as writing `isconnected false`: the camera goes to its safe state, the mirror
ramps to zero. If a daemon crashes, systemd restarts it within 5 s.

## The `libby` command

```bash
libby list sg.wfs.%                       # list a daemon's keywords (% is the wildcard)
libby list 'sg.%'                            # list every running SIGHT daemon
libby describe sg.wfs.targettemp          # show what a keyword does, its type and units
libby show sg.wfs.ccdtemp                 # read one
libby show 'sg.wfs.%temp'                 # read several
libby modify sg.wfs.exposuretime 10       # write one
libby modify sg.wfs.exposuretime=10       # write one, the same way
libby waitfor --timeout 600 '$sg.wfs.ccdtemp <= -20'   # block until true
```

- `--timeout <s>` on `show` or `modify` is how long to wait for the daemon's reply. A
  slow action (connecting the camera, a long mirror ramp) needs more than the default:
  `libby modify --timeout 60 sg.wfs.isconnected true`.
- On `waitfor`, `--timeout` is the total time to wait. Without it, `waitfor` waits
  forever. It exits with status 4 if the time runs out, so scripts can test it.
- `--json` prints machine-readable output; `libby <verb> --help` lists every option.

## The `sight` command

None of these need `sudo`. `sight --help` lists every subcommand.

```bash
sight status                    # show every deployed daemon: running? since when?
sight status -v sg_wfs      # show one in detail: files, PID, exit code, last log lines
sight logs sg_wfs -f        # follow one daemon's log (Ctrl-C to stop following)
sight start sg_dm            # start one daemon
sight start sg                  # start every deployed sg_* daemon
sight stop sg_dm             # make its device safe and stop it
sight restart sg_dm          # stop, then start again
sight doctor                    # report what is wrong, and the fix
```

`start` runs a daemon now; `enable` makes it start at every boot. A deployed daemon is
normally both. Deploying, updating the code and editing configs are on {doc}`index`.

## Your first session

Nothing here moves or powers anything.

1. **Check who else is working.** hesperus is shared and every device has one owner.
   Agree with whoever else is logged in before you change anything.

   ```bash
   who
   sight status
   ```

2. **Pick a running daemon and look at it.** The camera is the example here; any daemon
   works the same way.

   ```bash
   libby list sg.wfs.%
   libby show sg.wfs.isconnected
   libby show sg.wfs.status
   libby describe sg.wfs.safe
   ```

3. **Watch its log in a second terminal** while you work. Every command a daemon accepts or
   refuses appears there.

   ```bash
   sight logs sg_wfs -f
   ```

4. **Read the device page** ({doc}`wfs`, {doc}`dm`, {doc}`power`) before writing
   anything. The camera and the mirror can both be damaged permanently.

## Viewing frames

`atlas --profile sight_wfs` shows the camera's frames live, with statistics and saving; it
only reads the stream, so it is safe to open at any time. The
[atlas quickstart](atlas.md#quickstart) goes from login to live frames step by step.

## Ending a session

Leave every device you used in its safe state and say so to the next person:

| Device | End of session |
|---|---|
| Camera | `safe`, `isconnected false`, outlet 5 off (see [Using the camera](wfs.md#using-the-camera)); if the CCD is cold, `warmup` and wait for `ready to power off` before anyone powers it off |
| Mirror | `zero 1` |
| Power switch | Every outlet you switched on is back off, read back with `show` |

Leave the daemons running. Stopping one is for when another program needs the device.

## When something goes wrong

1. **Make the device safe:** `libby modify <group>.<peer>.safe 1`. For the camera with
   light on the detector, block the light first.
2. **Read the refusal and the log:** `sight logs <instance>` or
   `sight status -v <instance>`.
3. **The daemon does not answer** (`libby` times out): `sight status <instance>`, then
   `sight restart <instance>`. `sight stop` still makes the device safe.
4. **Nothing answers** (`libby list 'sg.%'` finds nothing): the broker or
   `~/.libby/cli_config.yaml`. Run `sight doctor`.
5. **Tell the software team** what you ran, what it printed, and the time.

## See also

- {doc}`startup`: checks before the first session of the day, and the end of the day
- {doc}`index`: host setup, deploying and adding instances (admins)
- {doc}`../rtc_build`: how hesperus and each device were built and tested
