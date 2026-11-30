# systemd

Everything needed to run the SIGHT daemons as systemd services.

**Setup, everyday use and adding an instance are documented on
[Running the SIGHT Daemons][ops]** (`docs/operations/index.md`). That is the
page to read; this file only describes what is in this directory.

[ops]: https://caltechopticalobservatories.github.io/sight/operations/index.html

| Path | What it is |
| --- | --- |
| `instances/<name>.env` | Per-instance settings: `SIGHT_DAEMON` (the script, relative to `daemons/`) and `SIGHT_HOST` (the host that runs it). `sight deploy` copies it to `/etc/sight/instances/`; the config goes to `/etc/sight/<name>.yaml`. |
| `install.sh` | Host setup for admins, run as root. Installs a pinned uv, builds `/opt/sight/venv` from `uv.lock`, then hands over to `sight install`. Safe to re-run. Not needed to add a daemon. |

`sight install` writes the rest, from templates in
[instrumentctl](https://github.com/CaltechOpticalObservatories/instrumentctl):
the `sight@.service` template unit, the polkit rule and sudoers drop-in that
let `sight-ops` members manage `sight@*` without a password, and the `sight`
command in `/usr/local/bin`. A change to any of those is made in
instrumentctl. `sight doctor` compares what is installed with what `install`
would write now.

## Quick reference

```bash
sudo ./systemd/install.sh --host-role hesperus alice bob   # admin, once per host

# operators, no sudo, once in sight-ops:
sight deploy sgpower_nps1       # copy files from the repo, enable, start
sight deploy --new              # everything the repo has that this host doesn't
sight status
sight logs sgpower_nps1 -f
sight doctor                    # why isn't it working?
```
