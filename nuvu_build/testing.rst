======================================
Nuvu HNü 128: Testing on the SIGHT RTC
======================================

How the Nuvu HNü 128 EMCCD, its daemon and its safety rules are tested on ``sight-rtc``
(``hesperus``). Read the safety rules before powering the camera: it can be damaged
permanently in ways the warranty does not cover.

The camera is run and tested through its libby daemon, ``sgwfs/nuvu`` (instance
``sgwfs_nuvu``), and controlled with the ``libby`` command line. The daemon controls the
camera over its Camera Link serial line with the driver's ``nuvu_serial`` package, without
the Nuvu SDK, after loading the EDT config into the board (``initcam``) on every connect. The
C frame grabber ``hwacq-edttake``, which the daemon starts and stops, takes the frames from
the EDT board into the shared-memory stream ``nuvu_frame``. No Python writes to the stream, and nothing checks frames for too
much light. The bring-up script ``status.py`` and the tools in this folder only check the
installation. Building the host side is in
:doc:`nuvu_build` (``README.rst`` in this folder).

.. warning::

   **Streaming has run through the daemon only warm, with EM gain at its minimum** (Phase
   2b, 2026-12-09). Take every later phase step by step. Round 1 (2026-12-04) showed that the
   SDK, opened through its EDT plugin, holds the channel's DMA buffers, so edttake could not
   take frames; the daemon has used no SDK since.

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
     - EDT VisionLink F1 (PCIe 81:00.0), ``/dev/pdv0_0`` to ``pdv0_2``; camera on **channel 0**, channel 1 a floating input; EDT config ``nuvu_build/edt/nuvu_hnu128.cfg`` (128x134 16-bit, serial terminator LF CR)
   * - Host
     - Ubuntu 26.04, kernel ``7.0.0-38-realtime`` (PREEMPT_RT), held; EDT PDV 6.2.1, module patched (srcversion ``38A1C0CA3BF007F52131B1A``); Nuvu SDK 4.12.0 in ``/opt/NuvuCameras``
   * - Daemon
     - ``daemons/sgwfs/nuvu``, config ``config/sgwfs/sgwfs_nuvu.yaml`` (deployed to ``/etc/sight/sgwfs_nuvu.yaml``), runs as ``hespy`` in ``/opt/sight/venv``
   * - Driver
     - ``nuvu_serial`` (Camera Link serial, no SDK) for the daemon, ``nuvu`` (SDK) for ``status.py``: the submodule ``src/sight/driver/nuvu`` of the deployed checkout ``/opt/sight/app``
   * - Frames
     - ``nuvu_frame`` in ``/milk/shm``, written only by ``/opt/edttake/bin/hwacq-edttake`` (the SCExAO team's grabber, see ``README.rst``): 2-D uint16 at the grabber buffer size, edttake's keywords (``MFRATE`` measured rate)
   * - Control
     - ``libby show|modify|waitfor sgwfs.nuvu.<keyword>``; ``sight start|stop|status|logs sgwfs_nuvu``
   * - Readout mode
     - 1 (EM, 10 MHz), loaded on every connect, then the SDK's two binary sequencer uploads, read back with ``dsv`` (128x134 at 1.907712 ms, 524.2 Hz)
   * - Safe shutdown temperature
     - -60 °C (calibrated EM gain works from -80 to -30 °C)

Controlling the camera
======================

Everyday operation, with every keyword, is in :doc:`operations/nuvu`, and logging in and
the ``libby`` setup in :doc:`operations/quickstart`. In short, point the ``libby`` command line
at the broker, with the login from ``/etc/sight/secrets.env``, in a file only you can read:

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
``libby modify sgwfs.nuvu.safe 1``. Connecting takes about 6 s, 16 s the first time after
power-up, so give it time:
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
     - ``readoutmode``, ``readoutmodes``, ``readouttime``, ``exposuretime``, ``waitingtime``, ``triggermode``, ``shutter``
   * - Gain
     - ``emgain``, ``emgainlimit``, ``emgaincoldguard``, ``emgainmaxccdtemp``, ``analoggain``, ``analogoffset``
   * - Frames
     - ``isstreaming``, ``streamingerror``, ``isacquiring``, ``nominalframerate``, ``streamstatus``, ``streamcleanup``
   * - Health
     - ``health``, ``healthreset``, ``temperaturelimits``, ``triptargettemp``, ``framerate`` (measured), ``frameage``

Exposure, waiting time, EM gain and shutter change while streaming. Readout mode, trigger
mode, analog gain and offset stop the acquisition and the grabber, apply the change and
restart both; the grabber keeps the stream (``-R``) when its size still fits. Binning is not
available: over serial it needs sequencer registers only Nuvu documents. A setting the camera refuses leaves streaming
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
    can only be warmed in a controlled way through the ``warmup`` keyword. If that
    fails, the only exit is an emergency power-off.
3.  **Never let the detector warm up on its own from below -60 °C.** Power off only once
    ``warmupstatus`` says ``ready to power off``. ``safe``, ``isconnected false``,
    ``sight stop`` and a daemon restart do not warm it. An emergency power-off is allowed,
    followed by at least 5 minutes off.
4.  **The camera starts cooling as soon as it is powered**, toward its stored target
    (-44.99 °C), and does not keep a target through a power-off (2026-12-08: -55 °C set,
    -44.99 °C read at the next power-on). Every connect therefore sets
    ``limits.connect_target_temp`` (20 °C on the bench), so the cooler does not pump heat
    into a heatsink with no coolant; a camera that refuses it is made safe and closed. Check
    ``targettemp`` reads 20 after connecting. Until Phase 5, keep each power-on under
    3 minutes with at least 5 minutes off, and read the CCD before every power-off. With no
    cooler attached, end the step (``safe``, ``isconnected false``, outlet 5 off) if the
    FPGA passes 58 °C, the power supply 42 °C or the heatsink 25 °C: working limits just
    above the hottest readings of 2026-12-08, not Nuvu's. Measured: CCD about 12 °C/min in
    the first minute, about 4 °C/min after 4 minutes; FPGA +18 °C in 4 minutes idle and
    +23 °C in 3 minutes streaming, still rising. ``warmup`` sets ``hardware.warmup_target_temp``
    (20 °C on the bench; the driver's default is -55 °C, which cools a warm camera).
5.  **One process owns the camera.** The daemon holds the channel lock
    ``/run/lock/nuvu_pdv0_0.lock`` while connected; ``status.py`` and the bench tools take it
    too and refuse while it is held. NuPixel and CACAO do not: stop the daemon
    (``sight stop sgwfs_nuvu``) before they open the camera.
6.  **Never run the vendor example "Gains Offsets Temp"** (it sets EM gain to about 2500)
    or "Simple Acquisition" (it opens the shutter). "Cameras Enumeration" is the only
    vendor example used.
7.  **Never run Nuvu's ``nc-install-edt.bash``.** It reinstalls EDT with the unpatched
    driver, which locks up this RT kernel.
8.  **Change cables only with both the camera and the PC off** (manual 2.2): shut down
    ``hesperus``. Never pull the Camera Link cable to stop something.
9.  **Environment:** 50 mm clear around the vents; ambient at most 30 °C (0 to 20 °C for
    full spec). Watch for condensation.
10. Calibrated EM gain works only from -80 to -30 °C. The raw EM gain register is only
    ever set to 0, the minimum, which the camera takes warm or cold. A readout mode load
    applies the mode's own EM gain and resets analog gain and offset; the driver zeroes the
    EM gain register after every load and fails the load unless it reads back 0.

What enforces them
------------------

.. list-table::
   :header-rows: 1
   :widths: 30 25 45

   * - Safeguard
     - Where
     - Behaviour
   * - EM gain limit
     - driver (config ``hardware.em_gain_limit``: 1 for the warm MVP, Nuvu's ceiling 1000)
     - Calibrated gain above it refused; the raw register is only set to 0
   * - EM gain after a mode load
     - driver; ``readoutmode``, connect
     - The raw EM gain register is zeroed after every readout mode load and read back; a load that does not read 0 fails, and streaming stays stopped
   * - Cold guard
     - driver; ``emgaincoldguard``
     - EM gain above minimum refused while the CCD is warmer than ``emgainmaxccdtemp`` (-30 °C) or unreadable. Switching it off is logged; every connect restores the config
   * - One stream writer
     - daemon; ``isstreaming``, ``streamingerror``
     - No SDK in the daemon, so edttake alone uses the channel's DMA. A grabber that exits by itself stops the acquisition and has its stream removed, with the exit code in ``streamingerror``
   * - Target floor
     - daemon; ``mintargettemp``
     - ``targettemp`` below ``limits.min_target_temp`` (-60 °C air, -65 °C liquid) refused
   * - Connect target
     - daemon (config ``limits.connect_target_temp``, 20 °C on the bench)
     - Set on every connect, the warmer of it and the trip target while tripped; a camera that refuses it is made safe and closed
   * - Warm-up
     - daemon; ``warmup``, ``warmupstatus``
     - Stops streaming, makes the camera safe, sets ``hardware.warmup_target_temp`` (20 °C on the bench), and says ready only when the CCD is at or above the safe shutdown temperature; cooling, EM gain and streaming are refused meanwhile. Gives up after 30 minutes
   * - Temperature limits
     - daemon; ``health``, ``healthreset``, ``temperaturelimits``, ``triptargettemp``
     - Temperatures read every ``monitor.temperature_period_s`` (10 s). One outside ``limits.temperatures`` makes the camera safe, raises the target to ``triptargettemp`` (``limits.trip_target_temp``) unless it is already warmer, and trips ``health``; streaming, EM gain above minimum and a colder target are refused until ``healthreset`` finds every reading inside. A reconnect keeps the trip; a daemon restart clears it
   * - Safe state
     - daemon; ``safe``, ``isconnected false``, stop
     - Acquisition and grabber stopped, EM gain at minimum, shutter closed; every step runs and failures are reported
   * - Serial check
     - driver (config ``hardware.expected_serial``)
     - Any other camera is closed again before any other command
   * - Channel lock
     - driver and daemon; ``/run/lock/nuvu_pdv0_0.lock``
     - Held while connected, and around ``initcam`` before each connect; a second program on the serial line is refused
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
     - Passed 2026-12-09 with the serial driver and the patched edttake (``README.rst``, section 5); see `Serial driver results (2026-12-08 and 09)`_. Round 1 blocked 2026-12-04
   * - 3. Dark frames, warm
     - See `Phase 3`_
     - Gain 1; cap on; target 20 °C; under 3 min per power-on
     - Passed 2026-11-03 with the bring-up scripts; through the daemon next
   * - 4. Edge cases
     - See `Phase 4`_
     - Gain 1; cap on; target 20 °C; three power-ons, each under 3 min
     - Passed 2026-11-03 with the bring-up scripts; through the daemon next
   * - 4b. Health trip
     - See `Phase 4b`_
     - Gain 1; cap on; under 3 min per power-on
     - Not started; needs the health monitor deployed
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
     - See `Phase 8`_
     - Gain 1; peak under 8800 ADU above bias (half full well)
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
   ./run.sh status.py                             # refused: the daemon holds the channel lock

Phase 2b
--------

The first frames, in three steps, each powered step with the bench operator's go. Build and
install ``hwacq-edttake`` first with ``nuvu_build/install_edttake.sh`` (``README.rst``,
section 5).

a. **Serial, daemon stopped:** the driver's bench round (S1): ``initcam`` with the EDT config,
   read-only queries with checksums, ``connect()`` timing and readout time (1.907712 ms),
   target unchanged, a second process refused by the lock, ``prepare_shutdown()``.
b. **edttake plus serial, daemon stopped** (S2, S3): shutter closed, ``re -1``, frames of
   128x134 rising at about 490 Hz (the camera reads at 524 Hz; with ``fv_once`` off the
   board misses about 6%), ``ss`` while streaming, ``abort``; darks as Phase 3.
c. **Through the daemon:**

.. code-block:: bash

   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby show sgwfs.nuvu.streamstatus             # missing, or idle or incompatible from an old run
   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.streamstatus             # ok: 128x134 uint16, frames rising
   libby show sgwfs.nuvu.isacquiring              # true
   libby show sgwfs.nuvu.nominalframerate         # compare with the frame count's rate
   libby modify sgwfs.nuvu.safe 1                 # completes warm (round 1 reported incomplete)
   libby show sgwfs.nuvu.emgain                   # 1
   sight logs sgwfs_nuvu                          # edttake's own output: timeouts, misses

Settle, and record in the session log:

- Do ``ccdtemp`` and the other keywords answer while streaming?
- Are ``exposuretime`` and ``shutter`` accepted while acquiring? (``emgain`` waits for a
  cold camera, Phase 7.)
- While streaming: does ``sight stop sgwfs_nuvu`` leave ``nuvu_frame`` in ``/milk/shm``,
  with no "exited by itself" in the log (``KillMode`` is ``mixed``)? After ``kill -9``
  of the daemon's main pid, is edttake gone before systemd restarts the daemon? The next
  connect runs ``initcam``, which would reset the channel under a leftover edttake.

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

Chosen on 2026-12-07: no SDK in the daemon. The driver sends the camera's CCCPv3 commands
over Camera Link serial with libpdv while edttake owns the DMA, as SCExAO's public camstack
does for KalAO's HNü 128, with the SDK's checks (EM gain limit, cold guard) in the driver.
Every command it sends was seen in the round 1 SDK logs, except the continuous start
(``re -1``, camstack's) and the calibrated EM gain query. The alternative, Nuvu's
``nc_grab_serial`` plugin (SDK guide 7.1.2.4), is not in the 4.12.0 bundle.

Serial driver results (2026-12-08 and 09)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

All warm, cap on, shutter closed, light outlets off, no cooler attached, and EM gain never
written. Each step was scripted with a 3 minute powered limit and temperature stops (FPGA
58 °C, power supply 42 °C, heatsink 25 °C, CCD -25 °C); none was reached.

- **a and b (bench, S1 to S3):** passed with the patched edttake. 491 fps at 0 and 1 ms,
  100 fps at 10 ms; warm darks with bias 3508 to 3537 ADU and read noise about 11 ADU. The
  stream's ``MFRATE`` read 510 to 520 meanwhile, so the rate comes from the frame counter.
- **c1, stream through the daemon** (powered 52 s): connect in 6 to 14 s. From the frame
  counter in ``streamstatus``: 505.6 fps at 0 ms, 102.2 at 10 ms, 508.0 at 1 ms (nominal
  524.19). ``exposuretime`` and ``shutter`` were accepted while acquiring; the temperatures
  answered while streaming. ``isstreaming false`` left the stream idle with an empty
  ``streamingerror``; edttake logs one timeout then, since the camera stops first. ``safe``
  completed warm and ``emgain`` read 1, so both round 1 findings are fixed. Last frame: mean
  3523 ADU, standard deviation 11.2, peak 3574.
- **c2, stop and kill** (powered 61 s): ``sight stop sgwfs_nuvu`` while streaming took
  0.2 s, stopped edttake and kept ``nuvu_frame``, with no "exited by itself". ``sight
  start`` reconnected in about 6.5 s. ``kill -9`` of the main pid (as ``hespy``; no sudo
  needed): systemd killed edttake at once and restarted the daemon after 5.2 s, which
  reconnected in about 8 s. Every connect stops the readout, zeroes the EM gain register and
  closes the shutter, so the camera was idle (``isacquiring`` reads the camera's status).
- **Temperatures without a cooler:** the CCD cools itself by 10 to 15 °C a minute toward its
  stored -44.99 °C target. The electronics warm steadily: the FPGA rose about 8 °C a minute
  (32.7 to 56.1 °C over 173 s in the longest bench step); the heatsink rose under 2 °C.

Phase 3
-------

Cap on and the health monitor deployed. After connecting:

.. code-block:: bash

   libby show sgwfs.nuvu.targettemp                # 20, set by connect
   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.exposuretime 1          # then 10, 100, 1000 ms, while streaming
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.streamstatus              # frame count rising
   libby modify sgwfs.nuvu.isstreaming false

Compare the rate of the frame count in ``streamstatus`` with ``nominalframerate``
(``MFRATE`` reads high, see `Known issues and watch items`_). EM gain is not written while
warm, not even to see it refused; the daemon's tests cover the cold guard. A MILK reader
(``milk-streamCTRL`` or ``ImageStreamIO``) on ``nuvu_frame`` should see the frame counter
advance and dark frames near bias.

Check each exposure before the next, and stop (``isstreaming false``, ``safe``) if any pixel
passes 30000 ADU, about half the range, so nothing comes near saturation. Skip 1000 ms if the
100 ms median is already more than 100 ADU above the 1 ms bias, which would put 1000 ms
above 1000 ADU: check the cap and the room lights first.

Phase 4
-------

Three power-ons, each under 3 minutes with at least 5 minutes off, cap on, ``targettemp``
reading 20 after connecting, streaming at gain 1. Every readout mode here is an EM mode
(``readoutmodes``); a load zeroes the EM gain register and is refused unless it reads back 0.

Power-on 1, readout modes:

- ``readoutmode 2``, then ``1``: the grabber restarts each time.
- **20 MHz readout:** ``readoutmode 4``, ``5`` and ``6`` in turn, then back to ``1``. For each,
  record ``readouttime``, ``nominalframerate`` and the rate of the frame count in
  ``streamstatus``, and check that ``emgain`` reads 1. Stop on a refused load, stripes or a
  frame that is not 128x134. The driver applies mode 1's sequencer uploads (the 128x134 line readout,
  recorded from the SDK) after every load; that the SDK sends the same for these modes is
  unchecked, so also check that a frame is 128x134 with its mean near bias and no stripes.
  Full frame at 20 MHz is estimated at about 1 kHz against the 1.8 kHz of RID 53;
  subwindow, cropped-sensor mode and binning, which would close the gap, need sequencer
  values from Nuvu.

Power-on 2, refusals and the grabber:

- An exposure the camera refuses: the reply says why; streaming continues.
- ``streamcleanup``: streaming stops and ``streamstatus`` says missing; ``isstreaming true``
  makes a fresh stream.
- ``kill -INT`` edttake (``pgrep -a edttake``): ``streamingerror`` names the exit,
  ``isacquiring`` is false and the stream is gone.

Power-on 3, losing the daemon and the power:

- ``kill -9`` the daemon: the unit stops edttake with it (same cgroup), restarts the daemon
  within 5 s and it reconnects; the camera is idle until streaming is started again.
- Outlet 5 off while streaming (bench operator's go), only with ``ccdtemp`` at 10 °C or
  warmer, so the CCD is not left cold without power: note what edttake, ``streamingerror``
  and the log say; then ``isconnected false``.

Phase 4b
--------

A trip forced by a limit set under a reading, so nothing is heated. The daemon reads its
config at start, so the lowered limit goes into the live config for this one power-on and
comes back from the deployed copy afterwards (``sudo``). Camera off to begin. The heatsink
read 21.8 to 22.4 °C in the Phase 2b runs, so a 15 °C maximum trips on the first check after
connecting; if Phase 4 reads it lower, set the maximum a few degrees under that.

.. code-block:: bash

   sudo sed -i -e 's/heatsink: {max: 25.0}/heatsink: {max: 15.0}/' \
       -e 's/temperature_period_s: 10.0/temperature_period_s: 30.0/' /etc/sight/sgwfs_nuvu.yaml
   sight restart sgwfs_nuvu
   libby show sgwfs.nuvu.temperaturelimits        # ... heatsink max 15.0
   libby show sgwfs.nuvu.health                   # unknown: not connected

Power on (bench operator's go). The check runs every 30 s, so start streaming at once
after connecting; a trip that comes first still counts, without the streaming checks.

.. code-block:: bash

   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.isstreaming true
   libby show sgwfs.nuvu.framerate                # about 505, as the frame count's rate
   libby show sgwfs.nuvu.frameage                 # under 1 s
   libby show sgwfs.nuvu.health                   # within 30 s: tripped: heatsink ... above 15.0 C

Then, with the trip in place:

.. code-block:: bash

   libby show sgwfs.nuvu.isstreaming              # false
   libby show sgwfs.nuvu.isacquiring              # false
   libby show sgwfs.nuvu.shutter                  # close
   libby show sgwfs.nuvu.emgain                   # 1
   libby show sgwfs.nuvu.targettemp               # 20, the bench trip target
   libby modify sgwfs.nuvu.isstreaming true       # refused: temperature limit tripped
   libby modify sgwfs.nuvu.healthreset 1          # refused: still outside the limits
   libby modify sgwfs.nuvu.isconnected false      # then true: health still tripped
   libby modify sgwfs.nuvu.isconnected false      # power off (go)
   sudo cp /opt/sight/app/config/sgwfs/sgwfs_nuvu.yaml /etc/sight/sgwfs_nuvu.yaml
   sight restart sgwfs_nuvu
   libby show sgwfs.nuvu.temperaturelimits        # heatsink max 25.0 again

Record in the session log: the time from power-on to the trip, the log's "Temperature
limit" and "Target temperature raised" lines, and whether the camera took the 20 °C target
(``ccdtemp`` stays near room temperature). A ``healthreset`` that succeeds needs a reading
that comes back inside its limit; the daemon tests cover it, and a restart with the real
limits clears the trip here.

Phase 5
-------

.. code-block:: bash

   libby modify sgwfs.nuvu.targettemp -20
   libby waitfor --timeout 900 '$sgwfs.nuvu.ccdtemp <= -19'
   # hold 15 min, reading the five temperatures every 30 s
   libby modify sgwfs.nuvu.warmup 1
   libby show sgwfs.nuvu.warmupstatus             # until: ready to power off: CCD ...

Check on the hardware: ``warmup`` returns at once, and the camera keeps warming after
``isconnected false``.

Phase 7
-------

Before the round, raise ``hardware.em_gain_limit`` from 1 to 100 in ``/etc/sight/sgwfs_nuvu.yaml``
(sudo), so the driver refuses anything above the round's highest step. At -60 °C, cap on,
first 10 s of frames at gain 1 to confirm no light reaches the CCD. Then, streaming:
``emgain`` 1, 2, 5, 10, 20, 50, 100, reading the peak above bias in a stream reader at each
step; at once set ``emgain 1`` if it is more than 500 ADU.
``emgain`` back to 1 before ``warmup``.

Phase 8
-------

Warm, EM gain 1 (locked by ``hardware.em_gain_limit: 1``), one power-on under 3 minutes. Full
well at gain 1 is about 17,700 ADU above bias, so the target peak is about 4400 ADU above bias
(a quarter) and the stop is 8800 ADU (a half). Peaks are read in atlas (Max) or a stream
reader, against the 1 ms dark median taken first.

1. ND filters in, source at its faintest and blocked. Connect, stream at 1 ms, read the dark
   median (about 3520 ADU).
2. Unblock the source. Raise the exposure (1, 2, 5, 10 ms), then the source, one step at a
   time, reading Max at each.
3. Stop at once (block the light, ``isstreaming false``) if Max passes 8800 ADU above the dark
   median.
4. At the target peak: check the image orientation against the bench (a known edge or mask),
   then the median of a lit region at two exposures for linearity.
5. Block the light, ``safe``, ``isconnected false``, outlet off.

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
   diff /opt/sight/app/config/sgwfs/sgwfs_nuvu.yaml /etc/sight/sgwfs_nuvu.yaml   # none
   sight status sgwfs_nuvu
   libby list sgwfs.%                         # the broker answers
   ip -4 addr show enp100s0                   # 192.168.1.10/24 (for the PDU)
   pgrep -a nuPixel                           # NuPixel closed

Then read outlet 5 (must be off) and the light outlets (see `Camera power`_).

At the bench: ambient temperature, humidity and dew point noted; vents clear; cap on;
light off; abort procedure at hand.

Camera power
============

The PDU is reached over ``enp100s0`` at 192.168.1.10/24, set by
``/etc/netplan/60-bench-enp100s0.yaml`` (matched by MAC since 2026-12-09). If
``ip -4 addr show enp100s0`` shows no address, restore it with:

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
     - Session output per phase: commands and replies, ``sight logs sgwfs_nuvu`` excerpts, ``status.py`` reports, round 1 SDK logs (from ``/var/log/sight/nuvu_sdk/nc_driver/``)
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
- **libnuvu must load before numpy** (``status.py`` and the SDK driver). libnuvu carries a static libstdc++; loaded after the
  system one, it formats and parses no numbers and every camera reply fails its checksum
  (``NC_ERROR_COM_CSUM_SENT``). The driver loads it first and refuses to load it late. A
  garbled SDK log header (``NUVU CAMERAS SDK  LOG``) means this bug is back. The camera's
  ``ERROR`` reply to ``vb 1`` on every open is normal.
- **SDK segfault before a readout mode is selected:** the SDK driver's connect selects
  readout mode 1 right after opening, as Nuvu's examples do.
- **Channel 2 is not a camera channel for the SDK:** ``ncCamOpen`` on it returns
  ``NC_ERROR_CAMERA_FOUND`` in milliseconds.
- **``edt_pci_pdv: DevInt at channel 2`` kernel messages** (hundreds per second) whenever a
  channel is open: log noise, no errors; filter it out of ``journalctl -k``.
- **Bias differs between sessions:** 3548 and 3616 ADU on 2026-11-03 at different
  temperatures. Track it against temperature in Phases 5 and 6.
- **The first frame after streaming starts** carries charge from the idle period (top rows
  about 12 ADU high).
- **A second process is refused** by the SDK with ``NC_ERROR_CAMERA_FOUND``, not a "busy"
  error; by the serial driver with the lock file's name.
- **The readout mode is the one the daemon last loaded:** the camera cannot be asked.
- **EDT stress test:** one hang in 150 runs on a channel 1+2 pair, no kernel errors. Rerun
  ``tools/stress_events.sh`` before relying on the board under load.
- **PDU address on ``enp100s0``** is not persistent (see `Camera power`_).
- **A deployed config is not refreshed.** ``install.sh`` updates the code and the venv,
  not ``/etc/sight``, and ``sight deploy`` keeps a deployed config that differs from the
  repo. After a change to the config's keys, run ``sight deploy --force sgwfs_nuvu``; it
  replaces this host's values too, so keep them in the repo config. On 2026-12-08 the
  daemon stopped on ``unknown key hardware.camera`` until this was done.
- **Warm-up success is not proof of warmth.** ``warmupstatus`` compares the CCD with the
  safe shutdown temperature, and an unknown temperature never counts as safe.
- **Dropped images are not counted** by the camera; compare the rate of the frame count in
  ``streamstatus`` with ``nominalframerate``. edttake's ``MFRATE`` reads high (510 to 520
  while 491 frames a second arrived). About 3 to 6% are lost with ``fv_once`` off.
- **No frame guard.** Neither edttake nor the daemon checks frames for too much light;
  light phases depend on the operator and a stream reader.
- **edttake outlives a daemon run by hand.** Under the unit, stopping or killing the daemon
  takes edttake down with it; run by hand in ``tmux``, kill a leftover edttake before
  starting the daemon again.
- **SDK logs** of ``status.py`` and NuPixel go to ``~/.nuvu/Logs``; the daemon has none.
- **Round 1 findings fixed by the serial driver, confirmed in Phase 2b:** the safe state
  reported "incomplete" on a warm camera (the calibrated EM gain minimum is refused above
  -30 °C; the driver now zeroes the raw register), and ``emgain`` read the SDK's cached 0
  (the driver reads the camera).
- **Reboot pending since 2026-11-24** (``/var/run/reboot-required``: generic 7.0.0-43/44
  kernels, libc6), and ``GRUB_DEFAULT=0`` may boot a generic kernel instead of
  ``7.0.0-38-realtime``. The patched EDT module was reloaded from a rebuilt initramfs on
  2026-12-04; that it loads at boot is unproven. Check GRUB before rebooting, then the
  module's ``srcversion``.
