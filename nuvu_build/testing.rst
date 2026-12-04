======================================
Nuvu HNü 128: Testing on the SIGHT RTC
======================================

How the Nuvu HNü 128 EMCCD, its daemon and its safety rules are tested on ``sight-rtc``
(``hesperus``). Read the safety rules before powering the camera: it can be damaged
permanently in ways the warranty does not cover.

The camera is run and tested through its libby daemon, ``sgwfs/nuvu`` (instance
``sgwfs_nuvu``), and controlled with the ``libby`` command line. The daemon holds the SDK in
serial-only mode: it controls the camera, and the C frame grabber ``hwacq-edttake``, which
the daemon starts and stops, takes the frames from the EDT board into the shared-memory
stream ``nuvu_frame``. No Python writes to the stream, and nothing checks frames for too
much light. The bring-up script ``status.py`` and the tools in this folder only check the
installation. Building the host side is in
:doc:`nuvu_build` (``README.rst`` in this folder).

.. warning::

   **Do not start streaming** (``isstreaming true``) until the daemon's streaming design
   changes. Round 1 (2026-12-04) showed that the SDK, opened through its EDT plugin, holds
   the channel's DMA buffers, so edttake cannot take frames, and starting the acquisition
   crashes the daemon in libnuvu. See `Phase 2b`_.

At a glance
===========

.. list-table::
   :header-rows: 1

   * - Item
     - Value
   * - Camera
     - Nuvu HNü 128, SN06283454, CCD60 128x128 EMCCD, air cooled
   * - Camera power
     - WTI NPS-16 PDU at 192.168.1.11, **outlet 5**
   * - Frame grabber
     - EDT VisionLink F1 (PCIe 81:00.0), ``/dev/pdv0_0`` to ``pdv0_2``; camera on **channel 0**, channel 1 a floating input
   * - Host
     - Ubuntu 26.04, kernel ``7.0.0-38-realtime`` (PREEMPT_RT), held; EDT PDV 6.2.1, module patched (srcversion ``38A1C0CA3BF007F52131B1A``); Nuvu SDK 4.12.0 in ``/opt/NuvuCameras``
   * - Daemon
     - ``daemons/sgwfs/nuvu``, config ``config/sgwfs/sgwfs_nuvu.yaml`` (deployed to ``/etc/sight/sgwfs_nuvu.yaml``), runs as ``hespy`` in ``/opt/sight/venv``
   * - Driver
     - ``nuvu``, the submodule ``src/sight/driver/nuvu`` of the deployed checkout ``/opt/sight/app``
   * - Frames
     - ``nuvu_frame`` in ``/milk/shm``, written only by ``/opt/edttake/bin/hwacq-edttake`` (the SCExAO team's grabber, see ``README.rst``): 2-D uint16 at the grabber buffer size, edttake's keywords (``MFRATE`` measured rate)
   * - Control
     - ``libby show|modify|waitfor sgwfs.nuvu.<keyword>``; ``sight start|stop|status|logs sgwfs_nuvu``
   * - Readout mode
     - 1 (EM, 10 MHz), selected on every connect
   * - Safe shutdown temperature
     - -60 °C (calibrated EM gain works from -80 to -30 °C)

Controlling the camera
======================

One-time setup per operator account: point the ``libby`` command line at the broker, with
the login from ``/etc/sight/secrets.env``, in a file only you can read:

.. code-block:: bash

   mkdir -p ~/.libby && touch ~/.libby/cli_config.yaml && chmod 600 ~/.libby/cli_config.yaml
   cat > ~/.libby/cli_config.yaml <<'EOF'
   transport: rabbitmq
   rabbitmq_url: amqp://USER:PASSWORD@sight.caltech.edu
   EOF

Everyday use:

.. code-block:: bash

   sight status sgwfs_nuvu                          # running? since when?
   sight logs sgwfs_nuvu -f                         # the daemon's log
   libby list sgwfs.nuvu.%                          # every keyword
   libby describe sgwfs.nuvu.streamstatus           # what a keyword does, its units
   libby show sgwfs.nuvu.ccdtemp
   libby modify sgwfs.nuvu.exposuretime 10
   libby waitfor --timeout 600 '$sgwfs.nuvu.ccdtemp <= -20'

A write that the daemon refuses prints the reason. Triggers (``safe``, ``warmup``,
``streamcleanup``, ``shutdown``) run on any written value, e.g.
``libby modify sgwfs.nuvu.safe 1``. Connecting takes about 17 s, so give it time:
``libby modify --timeout 60 sgwfs.nuvu.isconnected true``.

.. list-table:: Keywords by group (``libby describe`` has each one's full description)
   :header-rows: 1
   :widths: 25 75

   * - Group
     - Keywords
   * - Connection and safety
     - ``isconnected`` (write false to make safe and close), ``status``, ``safe``, ``shutdown``
   * - Temperatures and warm-up
     - ``ccdtemp``, ``controllertemp``, ``powersupplytemp``, ``fpgatemp``, ``heatsinktemp``, ``targettemp``, ``mintargettemp``, ``safeshutdowntemp``, ``warmup``, ``warmupstatus``
   * - Readout
     - ``readoutmode``, ``readoutmodes``, ``readouttime``, ``exposuretime``, ``waitingtime``, ``triggermode``, ``shutter``, ``binning``
   * - Gain
     - ``emgain``, ``emgainlimit``, ``emgaincoldguard``, ``emgainmaxccdtemp``, ``analoggain``, ``analogoffset``
   * - Frames
     - ``isstreaming``, ``streamingerror``, ``isacquiring``, ``framerate``, ``nominalframerate``, ``streamstatus``, ``streamcleanup``

Exposure, waiting time, EM gain and shutter change while streaming. Readout mode, binning,
trigger mode, analog gain and offset stop the acquisition and the grabber, apply the change
and restart both; the grabber keeps the stream (``-R``) only when its size still fits, so
readers re-attach after a size change. A setting the camera refuses leaves streaming
stopped, with the reason in the reply.

Safety rules
============

1.  **Light plus EM gain is the one way to destroy the detector.** Over-illumination
    saturates the EM register and ages or damages it permanently, not covered by warranty
    (HNü manual 2.4). Start at EM gain 1, raise it in steps of at most 2.5x, stay below
    1000. Nothing in the software watches the frames for too much light: keep the lens cap
    on and the room dark unless a phase says otherwise, and watch the peak in a stream
    reader in every light phase.
2.  **Deliberate cooling only from Phase 5 on,** once the camera's cooling (fan and vents, or
    liquid) is confirmed, because the electronics keep heating (rule 4). A cold detector
    can only be warmed in a controlled way through the SDK: the ``warmup`` keyword. If that
    fails, the only exit is an emergency power-off.
3.  **Never let the detector warm up on its own from below -60 °C.** Power off only once
    ``warmupstatus`` says ``ready to power off``. ``safe``, ``isconnected false``,
    ``sight stop`` and a daemon restart do not warm it. An emergency power-off is allowed,
    followed by at least 5 minutes off.
4.  **The camera starts cooling as soon as it is powered**, toward its stored target
    (-44.99 °C), and **every connect sets the target to -60 °C**: the daemon connects on
    start, and the unit restarts it after a crash. Until Phase 5, keep each power-on under
    about 4 minutes with at least 5 minutes off, and read the CCD before every power-off.
    Measured: CCD about 12 °C/min in the first minute, about 4 °C/min after 4 minutes;
    FPGA +18 °C in 4 minutes and still rising. ``warmup`` while warm sets the target to
    -55 °C, so the camera keeps cooling if left powered.
5.  **One process owns the camera.** Stop the daemon (``sight stop sgwfs_nuvu``) before
    ``status.py``, NuPixel or CACAO open it; the SDK refuses a second process.
6.  **Never run the vendor example "Gains Offsets Temp"** (it sets EM gain to about 2500)
    or "Simple Acquisition" (it opens the shutter). "Cameras Enumeration" is the only
    vendor example used.
7.  **Never run Nuvu's ``nc-install-edt.bash``.** It reinstalls EDT with the unpatched
    driver, which locks up this RT kernel.
8.  **Change cables only with both the camera and the PC off** (manual 2.2): shut down
    ``hesperus``. Never pull the Camera Link cable to stop something.
9.  **Environment:** 50 mm clear around the vents; ambient at most 30 °C (0 to 20 °C for
    full spec). Watch for condensation.
10. Calibrated EM gain works only from -80 to -30 °C; never use raw EM gain. A readout
    mode change resets EM gain, analog gain and offset, ROI, binning and crop mode.

What enforces them
------------------

.. list-table::
   :header-rows: 1
   :widths: 30 25 45

   * - Safeguard
     - Where
     - Behaviour
   * - EM gain limit
     - driver (config ``hardware.em_gain.limit``, 1000)
     - Calibrated gain above it refused; raw gain refused unless the config allows it
   * - Cold guard
     - driver; ``emgaincoldguard``
     - EM gain above minimum refused while the CCD is warmer than ``emgainmaxccdtemp`` (-30 °C) or unreadable. Switching it off is logged; every connect restores the config
   * - One stream writer
     - daemon; ``isstreaming``, ``streamingerror``
     - Every connect puts the SDK in serial-only mode, and streaming is refused if it is not. A grabber that exits by itself stops the acquisition and has its stream removed, with the exit code in ``streamingerror``
   * - Target floor
     - daemon; ``mintargettemp``
     - ``targettemp`` below ``limits.min_target_temp`` (-60 °C air, -65 °C liquid) refused
   * - Warm-up
     - daemon; ``warmup``, ``warmupstatus``
     - Stops streaming, has the SDK warm the detector, and says ready only when the CCD is at or above the safe shutdown temperature; cooling, EM gain and streaming are refused meanwhile. Gives up after 30 minutes
   * - Safe state
     - daemon; ``safe``, ``isconnected false``, stop
     - Acquisition and grabber stopped, EM gain at minimum, shutter closed; every step runs and failures are reported
   * - Serial check
     - driver (config ``hardware.camera.serial_number``)
     - Any other camera is closed again before any other command
   * - Power-off decision
     - operator or a higher sequencer
     - Not enforced by the daemon or the PDU daemon: check ``warmupstatus`` first

How a session runs
==================

Two roles:

- **Remote operator** (over ``ssh sight-rtc`` as ``hespy``): runs the commands, switches
  outlet 5 after the go, reads the results. Never uses sudo.
- **Bench operator** (the user): owns the lens cap, light and cooling, runs every sudo
  step, and says **go** before every powered step.

For each powered step:

1. The remote operator posts the step: phase, commands, EM gain, target temperature, light
   state, expected result.
2. The bench operator checks the bench (cap, light, vents) and says go.
3. Light outlets read off; outlet 5 on; wait 15 s;
   ``libby modify --timeout 60 sgwfs.nuvu.isconnected true``.
4. The step's commands run.
5. End warm: ``libby modify sgwfs.nuvu.safe 1``, read ``ccdtemp``. End cold: ``warmup``
   and wait for ``ready to power off``. Then ``isconnected false``, outlet 5 off and read
   back off.
6. Both report; go or stop is decided before the next step.

Any stop condition, unexpected error or doubt ends the session in a safe state (see
`If something goes wrong`_). No driver or daemon changes in the middle of a test round: log
the finding, finish or stop the round, change the code, restart from Phase 0.

Test phases
===========

.. list-table::
   :header-rows: 1
   :widths: 14 46 18 22

   * - Phase
     - What
     - Limits
     - Status
   * - 0. Software gate
     - Kernel, patched EDT module, SDK, `Before a session`_ checks; the sight test suite passes (CI); the daemon tests pass on ``hesperus`` against its own libImageStreamIO
     - Camera off
     - Passed 2026-12-04 (sight ``5cf8408``, driver ``f93c98c``): 104 daemon tests on ``hesperus``
   * - 0b. Plugin path
     - ``tools/serial_noise`` per channel; ``tools/cameras_enumeration`` and ``run.sh status.py`` finish without a hang (no camera, exit 1)
     - Camera off
     - Passed 2026-12-04
   * - 1. Audit
     - Host, PDU, bench, broker login, ``~/.libby/cli_config.yaml``
     - Camera off
     - Passed 2026-12-04 with the broker
   * - 1b. Daemon, camera off
     - See `Phase 1b`_
     - Camera off
     - Passed 2026-12-04, by hand and as the service
   * - 2. Power and connect
     - See `Phase 2`_
     - Gain 1; cap on; under 4 min
     - Passed 2026-12-04 through the daemon
   * - 2b. Grabber
     - See `Phase 2b`_
     - Gain 1; cap on; under 4 min
     - **Blocked** 2026-12-04: the SDK's EDT plugin and edttake cannot share the channel
   * - 3. Dark frames, warm
     - See `Phase 3`_
     - Gain 1; cap on
     - Passed 2026-11-03 with the bring-up scripts; through the daemon waits for Phase 2b
   * - 4. Edge cases
     - See `Phase 4`_
     - Gain 1; cap on
     - Passed 2026-11-03 with the bring-up scripts; through the daemon waits for Phase 2b
   * - 5. Mild cooling
     - See `Phase 5`_
     - Target ≥ -20 °C; gain 1
     - **Blocked:** camera cooling not confirmed
   * - 6. Operating temperature
     - ``targettemp -60``, darks as Phase 3, then a full warm-up as Phase 5
     - Target ≥ -60 °C; gain 1
     - Not started
   * - 7. EM gain, dark
     - See `Phase 7`_
     - Gain ≤ 100; cap on
     - Not started
   * - 8. First light
     - Faint source through ND to about 25% full well; orientation, linearity, 2x2 binning
     - Gain 1; peak under 8800 ADU above bias
     - Not started
   * - 9. Light with EM gain
     - Needs Nuvu's answer on safe EM output; scene ≤ 50 ADU at gain 1, then up to 100
     - Gain ≤ 100; peak under 2000 ADU above bias
     - Not started
   * - 10. Recovery drill
     - Cold and streaming: ``kill -9`` the daemon; after the unit restarts it, ``safe``, then ``warmup`` to ready
     - Gain 1; cap on
     - Not started
   * - 11. Soak
     - 1 h streaming at -60 °C with the temperatures logged
     - As Phase 7 or 9
     - Not started

Stop a phase on: a crash or symbol error, any ``NC_ERROR_EDT_*`` or checksum error, a hang,
implausible temperatures, a heatsink or electronics temperature that keeps climbing, a dark
frame with a peak well above bias, or any kernel BUG.

Expected values (certificate, EM output, 10 MHz): k-gain 14.68 e⁻/ADU; read noise at gain 1
about 154 e⁻ (about 10.5 ADU rms); full well at gain 1 about 259.6 ke⁻ (about 17,700 ADU
above bias); dark current 0.012 e⁻/px/s at operating temperature. Measured warm on
2026-11-03: read noise 10.0 to 10.5 ADU; bias 3548 to 3616 ADU; 524.5 Hz in mode 1 at 1 ms
(524.2 nominal). The daemon controls the camera and edttake posts the frames; measuring bias
and read noise from ``nuvu_frame`` is for a stream reader, later.

Phase 1b
--------

The daemon with the camera off: by hand in ``tmux`` first, then as the service.

.. code-block:: bash

   tmux -L nuvu new -s nuvu
   set -a; . /etc/sight/secrets.env; set +a
   /opt/sight/venv/bin/python3 /opt/sight/app/daemons/sgwfs/nuvu \
       -c /opt/sight/app/config/sgwfs/sgwfs_nuvu.yaml

In another shell, expect each refusal to name the reason:

.. code-block:: bash

   libby show sgwfs.nuvu.isconnected              # false
   libby show sgwfs.nuvu.streamstatus             # missing (edttake has not run); unavailable
                                                  # if streams would land in /tmp: mount /milk/shm
   libby modify --timeout 60 sgwfs.nuvu.isconnected true   # refused: did not connect
   libby modify sgwfs.nuvu.safe 1                 # refused: not connected
   libby modify sgwfs.nuvu.isstreaming true       # refused: not connected
   libby show sgwfs.nuvu.streamingerror           # empty

Ctrl-C stops it cleanly. Then ``sight deploy sgwfs_nuvu`` and the same checks, plus
``sight restart sgwfs_nuvu`` and ``sight logs sgwfs_nuvu``.

Phase 2
-------

.. code-block:: bash

   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby show sgwfs.nuvu.serialnumber             # SN06283454
   libby show sgwfs.nuvu.ccdtemp                  # and the other temperatures
   libby show sgwfs.nuvu.readoutmodes
   libby modify sgwfs.nuvu.safe 1
   libby modify sgwfs.nuvu.isconnected false      # then true again; three cycles
   time sight stop sgwfs_nuvu                     # under 10 s, the unit's stop limit
   sight start sgwfs_nuvu                         # reconnects
   ./run.sh status.py                             # refused while the daemon has the camera

With the daemon stopped, ``./run.sh status.py`` also reports the grabber buffer the SDK
expects (``grabber_buffer_bytes_lines``), where the image sits in it
(``grabber_data_region``), and the link the readout mode needs (``readout_pixel_depth_bits``,
``readout_taps``, ``camera_link_mode``); Phase 2b compares them with what edttake writes.

Phase 2b
--------

The first frames, and the questions the code cannot settle. Build and install
``hwacq-edttake`` first with ``nuvu_build/install_edttake.sh`` (``README.rst``, section 5).

.. code-block:: bash

   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby show sgwfs.nuvu.streamstatus             # missing, or incompatible from an old run
   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.streamstatus             # ok: <width>x<height> uint16, frames rising
   libby show sgwfs.nuvu.isacquiring              # true
   libby show sgwfs.nuvu.framerate                # compare with nominalframerate and MFRATE
   libby modify sgwfs.nuvu.isstreaming false
   sight logs sgwfs_nuvu                          # edttake's own output: timeouts, misses

Settle, and record in the session log:

- In serial-only mode, does starting the acquisition through the SDK make the camera read
  out to edttake, with no SDK error? If not, streaming cannot work this way.
- Does edttake open the channel while the SDK holds it, without either losing the serial
  line? Do ``ccdtemp`` and the other keywords still answer while streaming?
- Is the stream's size the SDK's grabber buffer size (``status.py``)? If not, the daemon
  never reuses the stream, which is safe but makes readers re-attach on every restart.
- Where is the 128x128 image inside the stream (``grabber_data_region``), and does it need
  edttake's EDT config (its KalAO Nuvu config is 520x70) or only what the SDK sets? Does
  ``readout_pixel_depth_bits`` read 9 to 16 (streaming is refused otherwise: edttake writes
  two bytes per pixel), and do ``readout_taps`` and ``camera_link_mode`` match that config?
- In serial-only mode, does a driver image read fail at once, or wait out the read timeout?
  With the daemon stopped, in ``/opt/sight/venv/bin/python3``: ``connect(0, 0)``,
  ``set_shutter_mode("close")``, ``set_serial_only()``, ``start()``, then time
  ``read_image()``, then ``abort()`` and ``disconnect()``. If it waits, the driver should refuse reads in serial-only mode.
- Does ``systemctl show -p KillMode sight@sgwfs_nuvu`` say ``mixed`` (instrumentctl's unit
  sets it)? Under control-group ``sight stop`` also sends SIGTERM to edttake, so every stop
  removes the stream and logs a false grabber failure. Then, while streaming: does ``sight stop sgwfs_nuvu`` leave
  ``nuvu_frame`` in ``/milk/shm``, with no "exited by itself" in the log? After ``sudo kill
  -9`` of the daemon's main pid, is edttake gone before systemd restarts the daemon? If not,
  the next connect opens the camera and selects readout mode 1, before serial-only mode is
  set, on a channel edttake still uses.
- Does ``framerate`` report in serial-only mode, or only edttake's ``MFRATE``?
- Are ``exposuretime``, ``emgain`` and ``shutter`` accepted while acquiring?

Round 1 results (2026-12-04)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Stopped at the first stream, with the camera warm, cap on, shutter closed and EM gain never
written; the camera never acquired.

- **SDK start in serial-only mode: no.** ``ncCamStart`` still starts the SDK's own grab
  pipeline and segfaults in libnuvu (``Tap::start`` in ``pipeline_begin::startTap``) before
  any start command reaches the camera. The unit then killed edttake and restarted the
  daemon, as designed.
- **edttake beside the SDK: no.** The SDK's connect maps DMA buffers on the channel; edttake
  then fails with "Unable to configure ring buffer" and the kernel logs ``map_buffer: DMA ID
  already set to something different``.
- **Stream geometry** (``status.py``): grabber buffer 256 bytes x 134 lines, data region
  (0, 4, 128, 130), 16-bit pixels, 1 tap, default Camera Link mode. edttake read 128x134
  16-bit from the board, so the stream would be the grabber buffer size, with no EDT config
  of its own.
- **KillMode** is ``mixed``. The other questions are still open.

Two ways forward, to choose before the next round:

- The SDK's intended route: CommType ``NC_SERIAL_IO`` through Nuvu's ``nc_grab_serial``
  plugin, which configures the camera while another program takes the frames (SDK guide
  7.1.2.4). The plugin is not in the 4.12.0 bundle; it has to come from Nuvu.
- No SDK while streaming: send the camera's ASCII commands over Camera Link serial with
  libpdv while edttake owns the DMA, as SCExAO's public camstack does for KalAO's HNü 128
  (``camstack/cams/nuvu.py``). The camera speaks the same CCCPv3 command shell; the SDK's
  checks (EM gain, temperatures) would then have to live in the driver.

Phase 3
-------

.. code-block:: bash

   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.exposuretime 1          # then 10, 100, 1000 ms, while streaming
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.streamstatus              # frame count rising
   libby show sgwfs.nuvu.framerate                 # compare with nominalframerate
   libby modify sgwfs.nuvu.emgain 2                # refused: CCD too warm
   libby modify sgwfs.nuvu.binning 2,2             # grabber restarts; fresh stream, readers re-attach
   libby modify sgwfs.nuvu.isstreaming false

The SDK's dropped-image count is always 0, so compare ``MFRATE`` in the stream with
``nominalframerate``. A MILK reader (``milk-streamCTRL`` or ``ImageStreamIO``) on
``nuvu_frame`` should see the frame counter advance and dark frames near bias.

Phase 4
-------

While streaming at gain 1:

- ``readoutmode 2``, then ``1``: the grabber restarts each time.
- An exposure the camera refuses: the reply says why; streaming continues.
- ``streamcleanup``: streaming stops and ``streamstatus`` says missing; ``isstreaming true``
  makes a fresh stream.
- ``kill -INT`` edttake (``pgrep -a edttake``): ``streamingerror`` names the exit,
  ``isacquiring`` is false and the stream is gone.
- ``kill -9`` the daemon: the unit stops edttake with it (same cgroup), restarts the daemon
  within 5 s and it reconnects; the camera is idle until streaming is started again.
- Outlet 5 off while streaming (bench operator's go): note what edttake, ``streamingerror``
  and the log say; then ``isconnected false``.

Phase 5
-------

.. code-block:: bash

   libby modify sgwfs.nuvu.targettemp -20          # right after connect (open set -60)
   libby waitfor --timeout 900 '$sgwfs.nuvu.ccdtemp <= -19'
   # hold 15 min, reading the five temperatures every 30 s
   libby modify sgwfs.nuvu.warmup 1
   libby show sgwfs.nuvu.warmupstatus             # until: ready to power off: CCD ...

Check on the hardware: ``warmup`` returns at once, and the camera keeps warming after
``isconnected false``.

Phase 7
-------

At -60 °C, cap on, streaming: ``emgain`` 1, 2, 5, 10, 20, 50, 100, reading the peak above
bias in a stream reader at each step; stop if it is more than a few hundred ADU.
``emgain`` back to 1 before ``warmup``.

Before a session
================

.. code-block:: bash

   uname -r                                   # 7.0.0-38-realtime
   ls /var/run/reboot-required 2>/dev/null    # nothing pending
   who                                        # nobody else logged in
   fuser -v /dev/pdv0_*                       # nothing, or only the daemon and its edttake
   pgrep -a edttake                           # none, or the daemon's
   cat /sys/module/edt_pci_pdv/srcversion     # 38A1C0CA3BF007F52131B1A (patched)
   journalctl -k -b --no-pager | grep -E "BUG|WARNING|edt_pci_pdv" | tail   # no BUGs
   git -C /opt/sight/app log -1 --oneline     # the code under test
   git -C /opt/sight/app/src/sight/driver/nuvu log -1 --oneline
   cat /opt/edttake/bin/hwacq-edttake.source   # the edttake under test
   sight status sgwfs_nuvu
   libby list sgwfs.%                         # the broker answers
   ip -4 addr show enp100s0                   # 192.168.1.10/24 (for the PDU)
   pgrep -a nuPixel                           # NuPixel closed

Then read outlet 5 (must be off) and the light outlets (see `Camera power`_).

At the bench: ambient temperature, humidity and dew point noted; vents clear; cap on;
light off; abort procedure at hand.

Camera power
============

The PDU is reached over ``enp100s0``. Its address is set by hand and is **lost on every
reboot** (netplan does not cover this interface). Restore it with:

.. code-block:: bash

   sudo ip addr add 192.168.1.10/24 dev enp100s0

Switch the outlet with the ``wti_nps`` library in ``~/test/pdu/src``, using the shared RTC
Python. The library's defaults hold the login. Always read the state back after
switching:

.. code-block:: bash

   cd ~/test/pdu/src
   /opt/rtc_python/rtc_venv3.14.4/bin/python - <<'PY'
   from wti_nps import WtiNps
   pdu = WtiNps(log=False)
   pdu.connect("192.168.1.11")
   pdu.initialize()                                      # required before per-outlet calls
   print(pdu.get_outlet_name(5), pdu.outlet_status(5))   # read only: "Nuvu" False
   # pdu.outlet_on(5)    # only after the bench operator's go
   # pdu.outlet_off(5)   # only once warmupstatus says ready (or as an emergency)
   print(pdu.get_outlets())
   pdu.disconnect()
   PY

After power-on, wait 15 s before connecting. After an emergency power-off, keep it off for
at least 5 minutes.

The same PDU powers light sources and lasers (outlets 1, 2, 4, 9 and 14: laser controller,
laser safety, FSM laser, Pockels cell, visible light source). Check they are off before
any dark phase.

If something goes wrong
=======================

1. **Light first:** block the beam or put the cap on.
2. ``libby modify sgwfs.nuvu.safe 1``.
3. **Overheating or condensation:** power the camera off now (PDU outlet 5) and keep it
   off at least 5 minutes. Any other thermal doubt: ``libby modify sgwfs.nuvu.warmup 1``
   and wait for ready.
4. **Daemon or broker unresponsive:** ``sight stop sgwfs_nuvu`` (it makes the camera safe
   and closes it; the unit kills it after 10 s). Read ``sight logs sgwfs_nuvu``. Start it
   again, then ``safe``, then ``warmup`` if the CCD is cold.
5. **Host hang or kernel BUG:** stop all camera work; check ``journalctl -k -b -1`` after the
   reboot and that the patched EDT module is loaded.

Records
=======

Kept on the workstation, under ``~/sight-dev/``:

.. list-table::
   :header-rows: 1

   * - Path
     - What
   * - ``daily_log/<date>.md``
     - Running log of each day: what was done, results, decisions, open items
   * - ``daily_log/rtc/nuvu/``
     - Session output per phase: commands and replies, ``sight logs sgwfs_nuvu`` excerpts, ``status.py`` reports, SDK logs (the daemon's in ``/var/log/sight/nuvu_sdk/nc_driver/``)
   * - ``nuvu/nuvu_summary.md``
     - Camera, host and driver summary, results so far, open items
   * - ``nuvu/edt/``
     - The EDT PDV 6.2.1 bugs on PREEMPT_RT, the patch and its tests

Known issues and watch items
============================

- **Channel 1 serial noise.** With the camera off, ``pdv0_1`` delivered about 11 kB/s of
  garbage on 2026-11-03 and nothing on 2026-12-04; channels 0 and 2 are silent. SDK 4.12.0 handles it (connect fails in 6.6 s,
  enumeration returns in about 10 s). libpdv may print "Got ACK; command succeeded." when a
  noise byte happens to be an ACK; that is not a camera.
- **libnuvu must load before numpy.** libnuvu carries a static libstdc++; loaded after the
  system one, it formats and parses no numbers and every camera reply fails its checksum
  (``NC_ERROR_COM_CSUM_SENT``). The driver loads it first and refuses to load it late. A
  garbled SDK log header (``NUVU CAMERAS SDK  LOG``) means this bug is back. The camera's
  ``ERROR`` reply to ``vb 1`` on every open is normal.
- **SDK segfault before a readout mode is selected:** every connect selects readout mode 1
  right after opening, as Nuvu's examples do.
- **Channel 2 is not a camera channel for the SDK:** ``ncCamOpen`` on it returns
  ``NC_ERROR_CAMERA_FOUND`` in milliseconds.
- **``edt_pci_pdv: DevInt at channel 2`` kernel messages** (hundreds per second) whenever a
  channel is open: log noise, no errors; filter it out of ``journalctl -k``.
- **Bias differs between sessions:** 3548 and 3616 ADU on 2026-11-03 at different
  temperatures. Track it against temperature in Phases 5 and 6.
- **The first frame after streaming starts** carries charge from the idle period (top rows
  about 12 ADU high).
- **A second process is refused** with ``NC_ERROR_CAMERA_FOUND``, not a "busy" error.
- **EDT stress test:** one hang in 150 runs on a channel 1+2 pair, no kernel errors. Rerun
  ``tools/stress_events.sh`` before relying on the board under load.
- **PDU address on ``enp100s0``** is not persistent (see `Camera power`_).
- **Warm-up success is not proof of warmth.** On Nuvu's virtual camera, the SDK's warm-up
  returned success with the CCD still cold. ``warmupstatus`` therefore compares the CCD with
  the safe shutdown temperature, and an unknown temperature never counts as safe.
- **Dropped images are not counted** by SDK 4.12.0; compare edttake's ``MFRATE`` with
  ``nominalframerate``.
- **No frame guard.** Neither edttake nor the daemon checks frames for too much light;
  light phases depend on the operator and a stream reader.
- **edttake outlives a daemon run by hand.** Under the unit, stopping or killing the daemon
  takes edttake down with it; run by hand in ``tmux``, kill a leftover edttake before
  starting the daemon again.
- **SDK logs** go to ``hardware.sdk.log_dir`` in the daemon's config, relative to its working
  directory: ``/var/log/sight/nuvu_sdk/nc_driver/`` under the unit, ``nuvu_sdk/`` in the
  current folder when run by hand; ``status.py`` and NuPixel still use ``~/.nuvu/Logs``.
  Without it the unit's ``ProtectHome`` makes every camera open fail with
  ``NC_ERROR_FAILED_TO_MAKE_DIR`` (5001), found in Phase 1b on 2026-12-04.
- **Streaming crashes the daemon** (2026-12-04): see the warning at the top and
  `Phase 2b`_. A crash leaves ``nuvu_frame`` behind with 0 frames; clear it with
  ``streamcleanup``.
- **The safe state reports "incomplete" on every warm camera.** It writes the calibrated EM
  gain minimum, which the camera refuses above -30 °C (``NC_ERROR_COM_CMD_RET``). Nothing is
  amplified, but the reply would hide a real failure. To fix in the daemon.
- **``emgain`` reads the SDK's cached value** (0), not the camera (1, as ``status.py``
  reads it). To fix in the daemon.
- **``streamstatus`` says ok for a stream whose writer is dead**; check
  ``pgrep -a edttake`` too. To fix in the daemon.
- **Reboot pending since 2026-11-24** (``/var/run/reboot-required``: generic 7.0.0-43/44
  kernels, libc6), and ``GRUB_DEFAULT=0`` may boot a generic kernel instead of
  ``7.0.0-38-realtime``. The patched EDT module was reloaded from a rebuilt initramfs on
  2026-12-04; that it loads at boot is unproven. Check GRUB before rebooting, then the
  module's ``srcversion``.
