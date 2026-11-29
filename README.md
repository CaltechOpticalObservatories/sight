# SIGHT

Software, electronics design and real-time controller (RTC) build for SIGHT, the
laser guide star adaptive optics relay for the Palomar 200-inch telescope.

## Repository layout

| Path | Contents |
| --- | --- |
| `docs/` | Sphinx documentation: the SIGHT design pages and the RTC build guide |
| `nuvu_build/` | Nuvu HNü 128 EMCCD camera: SDK install, bring-up scripts, tests |
| `bmc_build/` | BMC kilo-DM deformable mirror: SDK install, bring-up scripts, tests |
| `fsm_build/` | Fast steering mirrors on the Galil controller: build outline and tests |
| `tox.ini` | Docs build environments |
| `.github/workflows/docs.yml` | Builds the docs on every push and PR, and publishes them to GitHub Pages from `main` |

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

## License

See [LICENSE](LICENSE).
