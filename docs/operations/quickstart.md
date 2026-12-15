# Quickstart: Controlling SIGHT Through the Daemons

Every SIGHT device is driven by one daemon running on hesperus. To control one, log in to
hesperus and use two commands: `sight` starts, stops and inspects the daemons, and `libby`
reads and writes their keywords. This page sets those up, explains how the daemons
behave, and walks through a first session. The device pages that follow cover each daemon
in detail. Read the one for your device before you change anything on it.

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

## Before you start (once)

1. **An account on hesperus in the `sight-ops` group.** Ask an admin to enrol you. They
   run `install.sh` with your username (see {doc}`index`). Log out and back in once you
   have been added; group membership only takes effect at login.

   ```bash
   ssh <your-account>@sight.caltech.edu
   id -nG                    # must list sight-ops and systemd-journal
   ```

2. **`sight` and `libby` on your PATH.** The host setup puts both there for every login
   shell, through `/etc/profile.d/sight.sh`, with tab completion for `libby`. Check:

   ```bash
   which sight libby         # /usr/local/bin/sight, /opt/sight/venv/bin/libby
   ```

3. **Point `libby` at the broker.** `libby` reads `~/.libby/cli_config.yaml`. This builds
   that file from the broker login in `/etc/sight/secrets.env` (readable by `sight-ops`),
   so the password is never typed or echoed. The file is readable only by you:

   ```bash
   ( set -a; . /etc/sight/secrets.env; umask 077; mkdir -p ~/.libby
     printf 'transport: rabbitmq\nrabbitmq_url: amqp://%s:%s@sight.caltech.edu\n' \
         "$SIGHT_RABBITMQ_USER" "$SIGHT_RABBITMQ_PASSWORD" > ~/.libby/cli_config.yaml )
   ```

   If the broker password contains `@`, `/` or `:`, those characters must be
   percent-encoded in the URL (`%40`, `%2F`, `%3A`). Edit the file by hand in that case.

4. **Check it all works:**

   ```bash
   sight doctor              # what is wrong with this host or your account, and the fix
   sight status              # every deployed daemon
   libby list sgwfs.%        # the broker answers and lists the camera daemon
   ```

## How the daemons work

**One daemon per device.** The daemon is the only process that opens its device. A
bring-up script, a vendor GUI (NuPixel) or the real-time loop (CACAO) can open the
device only after the daemon has let go of it: stop the daemon, or use its hand-off
keyword where it has one.

**Instances.** Each running daemon is an instance of the systemd unit `sight@`, named
`<group>_<peer>`:

| Instance | Device | Keywords | Page |
|---|---|---|---|
| `sgwfs_nuvu` | Nuvu HNü 128 EMCCD, LGS wavefront sensor | `sgwfs.nuvu.*` | {doc}`nuvu` |
| `sgdm_bmc` | BMC kilo-DM deformable mirror | `sgdm.bmc.*` | {doc}`bmc` |
| `sgpower_nps1` | WTI NPS network power switch, rack | `sgpower.nps1.*` | {doc}`power` |
| (none yet) | Fast steering mirrors on the Galil | | daemon not written yet; see {doc}`../fsm_build` |

**Keywords.** Everything you can read or set on a device is a keyword, addressed as
`<group>.<peer>.<keyword>`, for example `sgwfs.nuvu.ccdtemp`. Names are lowercase letters
only, states start with `is` (`isconnected`, `isstreaming`), and units are in the
keyword's description rather than its name. There are four kinds:

| Kind | Example | How to use it |
|---|---|---|
| Value you read | `libby show sgwfs.nuvu.ccdtemp` | Read only |
| Setting | `libby modify sgwfs.nuvu.exposuretime 10` | Write a new value; read it back with `show` |
| Trigger | `libby modify sgdm.bmc.safe 1` | Writing any value runs the action. `1` is the convention |
| Structured | `libby modify sgdm.bmc.saveshape '{"name": "aligned"}'` | A JSON object in single quotes |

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
libby list sgwfs.nuvu.%                       # every keyword of a daemon (% is the wildcard)
libby list 'sg%.%'                            # every running SIGHT daemon
libby describe sgwfs.nuvu.targettemp          # what a keyword does, its type and units
libby show sgwfs.nuvu.ccdtemp                 # read one
libby show 'sgwfs.nuvu.%temp'                 # read several
libby modify sgwfs.nuvu.exposuretime 10       # write one
libby modify sgwfs.nuvu.exposuretime=10       # the same
libby waitfor --timeout 600 '$sgwfs.nuvu.ccdtemp <= -20'   # block until true
```

- `--timeout <s>` on `show` or `modify` is how long to wait for the daemon's reply. A
  slow action (connecting the camera, a long mirror ramp) needs more than the default:
  `libby modify --timeout 60 sgwfs.nuvu.isconnected true`.
- On `waitfor`, `--timeout` is the total time to wait. Without it, `waitfor` waits
  forever. It exits with status 4 if the time runs out, so scripts can test it.
- `--json` prints machine-readable output; `libby <verb> --help` lists every option.

## The `sight` command

None of these need `sudo`. `sight --help` lists every subcommand.

```bash
sight status                    # every deployed daemon: running? since when?
sight status -v sgwfs_nuvu      # in detail: files, PID, exit code, last log lines
sight logs sgwfs_nuvu -f        # follow one daemon's log (Ctrl-C to stop following)
sight start sgdm_bmc            # start one daemon
sight start sgwfs               # start every deployed sgwfs_* daemon
sight stop sgdm_bmc             # make its device safe and stop it
sight restart sgdm_bmc          # stop, then start
sight doctor                    # what is wrong, and the fix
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
   libby list sgwfs.nuvu.%
   libby show sgwfs.nuvu.isconnected
   libby show sgwfs.nuvu.status
   libby describe sgwfs.nuvu.safe
   ```

3. **Watch its log in a second terminal** while you work. Every command a daemon accepts or
   refuses appears there.

   ```bash
   sight logs sgwfs_nuvu -f
   ```

4. **Read the device page** ({doc}`nuvu`, {doc}`bmc`, {doc}`power`) before writing
   anything. The camera and the mirror can both be damaged permanently.

## Ending a session

Leave every device you used in its safe state and say so to the next person:

| Device | End of session |
|---|---|
| Camera | `safe`; if the CCD is cold, `warmup` and wait for `ready to power off` before anyone powers it off |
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
4. **Nothing answers** (`libby list 'sg%.%'` finds nothing): the broker or your
   `~/.libby/cli_config.yaml`. Run `sight doctor`.
5. **Tell the software team** what you ran, what it printed, and the time.

## See also

- {doc}`index`: host setup, deploying and adding instances (admins)
- {doc}`../rtc_build`: how hesperus and each device were built and tested
