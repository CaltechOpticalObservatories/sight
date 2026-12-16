# SIGHT

Software, electronics design and real-time controller (RTC) build for SIGHT, the
laser guide star adaptive optics relay for the Palomar 200-inch telescope.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/sight/` | The `sight` Python package: the daemon base classes |
| `src/sight/driver/` | Device drivers, as git submodules from [COO-Utilities](https://github.com/COO-Utilities) |
| `external/atlas/` | The [atlas](https://github.com/CaltechOpticalObservatories/atlas) image viewer, as a git submodule; `src/sight/atlas_profiles/` holds its SIGHT profiles |
| `daemons/<group>/` | Daemon scripts, one per device type, grouped by libby group (`sgpower`, ...) |
| `config/<group>/` | One YAML config per daemon instance; `config/example/` has annotated templates |
| `tests/` | Tests for the package and daemons, run against simulated hardware |
| `systemd/` | Instance files (which daemon runs where) and `install.sh`, the one-time host setup |
| `docs/` | Sphinx documentation: the SIGHT design pages and the RTC build guide |
| `nuvu_build/` | Nuvu HNü 128 EMCCD camera: SDK install, bring-up scripts, tests |
| `bmc_build/` | BMC kilo-DM deformable mirror: SDK install, bring-up scripts, tests |
| `fsm_build/` | Fast steering mirrors on the Galil controller: build outline and tests |
| `tox.ini` | Test, lint and docs environments |
| `.github/workflows/` | Tests, lint and package build on every push and PR; the docs build, published to GitHub Pages from `main`; a nightly PR that moves the submodules to their latest commits |

## Instrument control software

SIGHT's non-real-time control follows the same layout as
[HISPEC](https://github.com/CaltechOpticalObservatories/hispec). Each device is
owned by one long-running daemon. Daemons, the sequencer and the GUIs talk to
each other through [libby](https://github.com/CaltechOpticalObservatories/libby)
keywords over RabbitMQ. The broker runs on hesperus (`sight.caltech.edu`).

The real-time devices are the Nuvu WFS camera, the BMC DM and the FSM outputs on
the Galil. Each one can be opened two ways: by its libby daemon through the
Python driver, or by CACAO's real-time process through C. A device accepts one
process at a time, so the two take turns. The daemon releases the device before
the loop closes and takes it back after the loop opens. While CACAO holds a
device, its daemon leaves the hardware alone. The Nuvu and BMC daemons are written;
the FSM daemon is not yet.

| Daemon | Driver | Hardware | Instances |
| --- | --- | --- | --- |
| `sgpower/wti_pdu` | `pdu.wti_nps` | WTI NPS network power switch, over SSH | `sgpower_nps1` (rack) |
| `sgwfs/nuvu` | `nuvu` | Nuvu HNü 128 EMCCD on the EDT VisionLink F1; runs the `edttake` frame grabber, which writes the ImageStreamIO stream `nuvu_frame` | `sgwfs_nuvu` (LGS WFS) |
| `sgdm/bmc` | `bmc_dm` | BMC kilo-DM 30CW009#052 on PCIe card 1; [quickstart](daemons/sgdm/README.md) | `sgdm_bmc` |

On a host, each daemon runs as a systemd service, managed with the `sight`
command (`sight deploy`, `status`, `logs`, `doctor`, ...) from
[instrumentctl](https://github.com/CaltechOpticalObservatories/instrumentctl).
To start using the daemons on hesperus, read the
[operations quickstart](https://caltechopticalobservatories.github.io/sight/operations/quickstart.html)
(`docs/operations/quickstart.md`), then the page for each device. Host setup is on
[Running the SIGHT Daemons](https://caltechopticalobservatories.github.io/sight/operations/index.html)
(`docs/operations/index.md`).

### Setting up

Clone with the submodules, then build the environment with
[uv](https://docs.astral.sh/uv/). `--all-packages` also installs each driver
under its own name (`pdu`, `bmc_dm`, `galil`, `nuvu`) and the `atlas` viewer,
with their dependencies:

```bash
git clone --recurse-submodules https://github.com/CaltechOpticalObservatories/sight.git
cd sight
uv sync --all-packages --extra dev
```

In an existing clone, run `git submodule update --init` first. The `galil`
driver also needs Galil's `gclib`, which comes with the Galil software and is
not on PyPI.

### Running a daemon by hand

On a host, use `sight deploy` and `sight start`. To run one directly, for
example on a bench: the broker login comes from `SIGHT_RABBITMQ_USER` and
`SIGHT_RABBITMQ_PASSWORD`.
Set `SIGHT_BROKER_HOST` to use a broker other than hesperus. A config names the
environment variables that hold its device login (`*_env` keys), so credentials
never go in git.

```bash
export SIGHT_NPS_USERNAME=... SIGHT_NPS1_PASSWORD=...
uv run daemons/sgpower/wti_pdu -c config/sgpower/sgpower_nps1.yaml
```

### Adding a daemon instance

A second unit of a supported device needs no new code. Add its config under
`config/<group>/` and an instance file under `systemd/instances/`, then add a
row to the table above. See "Adding an instance" in `docs/operations/index.md`.

### Tests and lint

```bash
tox -e py      # tests, against simulated hardware
tox -e lint    # pylint
```

## Documentation

The docs have two parts:

- **Design.** The design overview, requirements, hardware, network, AO software
  stack, drivers and RTC design. These pages are written in MyST
  Markdown with Mermaid diagrams, following the STRATA design format.
- **RTC build.** A step-by-step build of the GPU real-time controller
  (`hesperus`): the physical build, the real-time OS, the software stack, then
  one build guide and one test procedure for each device (Nuvu, BMC, FSM).
  These pages are written in reStructuredText.

The source is in `docs/`, and `docs/index.md` is the root page.

### Building the docs

You need Python 3.12 (the version CI uses) and [tox](https://tox.wiki):

```bash
pip install tox
tox -e docs            # build HTML into docs/_build/html
open docs/_build/html/index.html
```

Other environments:

```bash
tox -e live            # live preview at http://127.0.0.1:8000, rebuilds on save
tox -e linkcheck       # check external links
```

The build runs with `-W`, so any Sphinx warning fails it, both locally and in
CI. To pass extra flags to Sphinx, put them after `--`, for example
`tox -e docs -- -E` for a full rebuild. After changing `docs/requirements.txt`,
recreate the environment with `tox -r -e docs`.

### Adding a page

1. Add a `.md` (MyST) or `.rst` file under `docs/`.
2. List it in a toctree: the root toctree in `docs/index.md` for design pages,
   or the toctree in `docs/rtc_build.rst` for build pages.
3. Run `tox -e docs` and fix any warnings.

See `docs/contributing.md` for writing conventions.

## Acknowledgements

The Nuvu wavefront sensor's frames are taken by `hwacq-edttake`, the camera acquisition
program written by the SCExAO team at the Subaru Telescope, who shared it with us. Its
source is private and stays out of this repository; `nuvu_build/README.rst` describes how
it is built and used.

## License

See [LICENSE](LICENSE).
