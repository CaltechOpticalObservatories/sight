# Running the SIGHT Daemons (Admins)

Every SIGHT device daemon runs as a systemd service on the host that owns the
device. One command, `sight`, deploys, starts, stops and inspects them, and
says what is wrong when they will not run. This page covers setting a host up
(once, by an admin) and the everyday commands (any operator).

New to SIGHT? Start with {doc}`quickstart` and {doc}`startup`, then the page for your
device.

```mermaid
flowchart LR
    REPO["Checkout /opt/sight/app<br/>systemd/instances/*.env<br/>config/&lt;group&gt;/*.yaml"]
    ETC["/etc/sight<br/>instances/*.env, *.yaml<br/>secrets.env"]
    UNIT["sight@&lt;instance&gt;<br/>one template unit"]
    DAEM["Daemon script<br/>daemons/&lt;group&gt;/..."]

    REPO -->|"sight deploy"| ETC
    ETC --> UNIT --> DAEM

    class REPO,ETC ifc
    class UNIT,DAEM obs
```

## How it fits together

There is one systemd **template** unit, `sight@.service`. Each running daemon
is an **instance** of it, named after the instance: `sight@sg_power`. An
instance is defined by two files in the repository:

| File | What it says |
|---|---|
| `systemd/instances/<name>.env` | the daemon script to run (`SIGHT_DAEMON`, relative to `daemons/`) and the host that runs it (`SIGHT_HOST`) |
| `config/sg/<name>.yaml` | the daemon's config: addresses, outlet names, which variables hold its login |

`sight deploy <name>` copies both into `/etc/sight`, which is what the unit
reads. Credentials are never in either file. A config names environment
variables (keys ending in `_env`), and their values live in
`/etc/sight/secrets.env` on the host.

The `sight` command comes from
[instrumentctl](https://github.com/CaltechOpticalObservatories/instrumentctl),
which HISPEC uses too. `src/sight/cli/instrument.toml` is what makes it speak
SIGHT: the command and unit name, the account the daemons run as (`hespy`),
the `sight-ops` group and the `SIGHT_` variable prefix. So a bug in `deploy` or `doctor` is fixed in
instrumentctl, and anything naming SIGHT is fixed here.

## Instances

| Instance | Daemon | Device | Host |
|---|---|---|---|
| `sg_power` | `power/power` | WTI NPS network power switch, rack | hesperus |
| `sg_wfs` | `wfs/wfs` | Nuvu HNü 128 EMCCD, LGS wavefront sensor | hesperus |
| `sg_dm` | `dm/dm` | BMC kilo-DM deformable mirror | hesperus |

## Naming

Every daemon follows the same rule, so a name says what the device does, not who made it:

| Item | Rule | Example |
|---|---|---|
| Group | Always `sg`, the only libby group | `sg` |
| Peer | The device's role, never its vendor; a second device of a role is numbered | `wfs`, `dm`, `power`, later `fsm`, `wfs2` |
| Keywords | `sg.<peer>.<keyword>` | `sg.wfs.ccdtemp` |
| Instance | `sg_<peer>` | `sg_wfs` |
| Daemon script | `daemons/<peer>/<peer>`, with its helper modules beside it | `daemons/wfs/wfs` |
| Config | `config/sg/sg_<peer>.yaml`, with `group_id: sg` and `peer_id: <peer>` | `config/sg/sg_wfs.yaml` |

The vendor and model go in the daemon's description, its config comments and the docs. The
drivers keep their own names (`nuvu`, `bmc_dm`, `pdu`, `galil`).

## Setting up a host

This is a one-time job for an admin, run as root. It is not needed to add a
daemon later.

1. Clone the repository with its driver submodules:

   ```bash
   sudo git clone --recurse-submodules \
       https://github.com/CaltechOpticalObservatories/sight.git /opt/sight/app
   ```

2. Run the installer, naming the host's role (the `SIGHT_HOST` its instances
   use) and the operators to enrol:

   ```bash
   sudo /opt/sight/app/systemd/install.sh --host-role hesperus alice bob
   ```

   It installs a pinned `uv` and builds `/opt/sight/venv` from `uv.lock`,
   using the system Python. The venv includes the drivers and the atlas viewer
   (see {doc}`atlas`), both from the submodules. It then runs `sight install`,
   which creates the `sight-ops` group, adds `hespy` (the account the daemons
   run as) to it, and installs the template unit, the polkit rule and the
   `sight` command. It also creates
   `/etc/sight/secrets.env`. Operators are added to `sight-ops` and
   `systemd-journal`, which is what lets them start daemons and read logs
   without a password; they need to log in again for that to take effect.

3. Put the credentials in `/etc/sight/secrets.env`:

   ```bash
   SIGHT_RABBITMQ_USER=...
   SIGHT_RABBITMQ_PASSWORD=...
   SIGHT_NPS_USERNAME=...
   SIGHT_NPS1_PASSWORD=...
   ```

   The broker login is needed by every daemon. The rest depend on which
   instances the host runs. `sight doctor` lists what is still missing, from
   the configs deployed on that host.

4. Deploy the host's instances: `sight deploy --new`.

5. Keep system updates from restarting the daemons. A daemon should only be
   restarted when someone chooses to, never in the middle of an observation or a
   test. A restart drops the device's session, interrupts any command or routine
   in progress, and can leave the device in a different state from the one the
   observer or tester set up. After an upgrade, including the daily unattended
   one, Ubuntu's `needrestart` restarts every service that uses an updated
   library, which on hesperus has restarted every SIGHT daemon at about 06:40
   UTC. This drop-in tells it to leave the `sight@` units alone:

   ```bash
   sudo tee /etc/needrestart/conf.d/50-sight.conf >/dev/null <<'EOF'
   # SIGHT daemons: no unplanned restarts during observing or testing
   $nrconf{override_rc}->{qr(^sight@)} = 0;
   EOF
   sudo perl -c /etc/needrestart/conf.d/50-sight.conf
   ```

   `sudo needrestart -r l` lists, without restarting anything, the daemons still
   running an old library. Restart those when nobody is observing or testing,
   with `sight restart <instance>`.

Re-run `install.sh` to enrol more operators, after a dependency change, or to
repair a host. `--checkout <branch or tag>` fetches and checks that out first.

## Everyday commands

None of these need `sudo` once you are in `sight-ops`. `sight --help` lists
every subcommand, and each takes `--help`.

```bash
sight status            # every deployed daemon: running? at boot? since when?
sight status -v sg_power  # in detail: files, PID, exit code, last log lines
sight start sg          # every deployed sg_* daemon
sight stop sg_power
sight restart sg_power  # e.g. after editing /etc/sight/sg_power.yaml
sight logs sg_power -f  # follow its log
sight doctor            # what is wrong with this host or account, and the fix
```

`start` and `enable` are different. `start` runs a daemon now. `enable` makes
it come up at every boot. `sight deploy` does both.

## Adding an instance

A second unit of a device SIGHT already supports needs no new code:

1. Add `config/sg/sg_<peer>.yaml`, copying an existing one or
   `config/example/`, with a numbered peer (see [Naming](#naming)). Name the login
   variables with `*_env` keys.
2. Add `systemd/instances/<name>.env` with `SIGHT_DAEMON` and `SIGHT_HOST`.
3. Add it to the table above and to the daemon table in the README.
4. Merge it, then on the host: `sight update` and `sight deploy <name>`. Add
   any new credentials to `/etc/sight/secrets.env` first.

`tests/cli/test_cli.py` checks every instance file: that its daemon script
exists and is executable, that it names a host, and that its config exists and
holds no inline credentials.

## Open items

```{warning}
**Unresolved.** No host runs the libby telemetry backend (Prometheus, Tempo,
Loki) yet. `instrument.toml` gets a `[telemetry]` table naming that host once
one is chosen. hesperus is the RTC, so probably not there.
```
