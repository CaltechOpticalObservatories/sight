# SIGHT Software and Electronics Design

Design documentation for the software and software-facing electronics of SIGHT,
the laser guide star adaptive optics relay for the Palomar 200-inch telescope.

SIGHT follows the STRATA software design: operations software and real-time
control are treated as separate domains with a defined interface between them,
and the real-time loop is built on CACAO and ImageStreamIO. These pages apply
that design to SIGHT's actual hardware and requirements.

```{tip}
Running the camera or the mirror? Start at {doc}`operations/home`.
```


## Source documents

These pages were assembled from three project documents:

- the SIGHT L2 requirements,
- the SIGHT electronics and cooling parts list, including its cable list and
  cable pinouts,
- the AO control system budget draft, including its communications diagram.

```{toctree}
:maxdepth: 2
:caption: Operations

operations/home
operations/quickstart
operations/startup
operations/wfs
operations/wfs_commands
operations/atlas
operations/dm
operations/dm_commands
operations/dm_keywords
operations/power
operations/index
```

```{toctree}
:maxdepth: 2
:caption: Design

overview/index
requirements/index
hardware/index
network/index
ao-stack/index
drivers/index
rtc/index
contributing
```

```{toctree}
:maxdepth: 2
:caption: RTC Build

rtc_build
```
