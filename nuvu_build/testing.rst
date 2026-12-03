======================================
Nuvu HNü 128: Testing on the SIGHT RTC
======================================

How the Nuvu HNü 128 EMCCD, its daemon and its safety rules are tested on ``sight-rtc``
(``hesperus``). Read the safety rules before powering the camera: it can be damaged
permanently in ways the warranty does not cover.

The camera is run and tested through its libby daemon, ``sgwfs/nuvu`` (instance
``sgwfs_nuvu``), and controlled with the ``libby`` command line. The daemon needs no C frame
grabber: its SDK source reads frames and posts them to the shared-memory stream
``nuvu_frame``, and its frame guard checks every frame. The bring-up script ``status.py`` and
the tools in this folder only check the installation. Building the host side is in
:doc:`nuvu_build` (``README.rst`` in this folder).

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
     - ``nuvu_frame`` in ``/milk/shm``: 2-D uint16 at the camera's size, camera settings in its keywords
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
   libby describe sgwfs.nuvu.peakcap                # what a keyword does, its units
   libby show sgwfs.nuvu.ccdtemp
   libby modify sgwfs.nuvu.exposuretime 10
   libby waitfor --timeout 600 '$sgwfs.nuvu.ccdtemp <= -20'

A write that the daemon refuses prints the reason. Triggers (``safe``, ``warmup``,
``streamflush``, ``streamrecreate``, ``shutdown``) run on any written value, e.g.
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
     - ``isstreaming``, ``framesource``, ``framecount``, ``skippedframes``, ``streamingerror``, ``isacquiring``, ``framerate``, ``nominalframerate``, ``streamstatus``, ``streamflush``, ``streamrecreate``
   * - Frame guard
     - ``peakcap``, ``framepeak``

Every setting pauses streaming, applies the change and restarts it. A setting the camera
refuses leaves streaming stopped, with the reason in the reply.

Safety rules
============

1.  **Light plus EM gain is the one way to destroy the detector.** Over-illumination
    saturates the EM register and ages or damages it permanently, not covered by warranty
    (HNü manual 2.4). Start at EM gain 1, raise it in steps of at most 2.5x, stay below
    1000. The frame guard backs this up but does not replace it: keep the lens cap on and
    the room dark unless a phase says otherwise.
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
   * - Frame guard
     - daemon; ``peakcap``, ``framepeak``
     - A frame whose peak is more than ``peakcap`` above its median, or that saturates, stops the acquisition, sets EM gain to minimum, closes the shutter and stops streaming (reason in ``streamingerror``). While streaming, a gain step whose predicted peak passes ``peakcap`` is refused. Every connect restores ``limits.peak_cap`` (500 ADU)
   * - Target floor
     - daemon; ``mintargettemp``
     - ``targettemp`` below ``limits.min_target_temp`` (-60 °C air, -65 °C liquid) refused
   * - Warm-up
     - daemon; ``warmup``, ``warmupstatus``
     - Stops streaming, has the SDK warm the detector, and says ready only when the CCD is at or above the safe shutdown temperature; cooling, EM gain and streaming are refused meanwhile. Gives up after 30 minutes
   * - Safe state
     - daemon; ``safe``, ``isconnected false``, stop
     - Streaming stopped, EM gain at minimum, shutter closed, acquisition stopped; every step runs and failures are reported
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

1. The remote operator posts the step: phase, commands, ``peakcap``, EM gain, target
   temperature, light state, expected result.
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
     - Passed 2026-11-03 (driver ``9f9ae01``); rerun with the current driver
   * - 0b. Plugin path
     - ``tools/serial_noise`` per channel; ``tools/cameras_enumeration`` and ``run.sh status.py`` finish without a hang (no camera, exit 1)
     - Camera off
     - Passed 2026-11-03; rerun
   * - 1. Audit
     - Host, PDU, bench, broker login, ``~/.libby/cli_config.yaml``
     - Camera off
     - Passed 2026-11-03; rerun with the broker
   * - 1b. Daemon, camera off
     - See `Phase 1b`_
     - Camera off
     - Not started
   * - 2. Power and connect
     - See `Phase 2`_
     - Gain 1; cap on; under 4 min
     - Passed 2026-11-03 with the bring-up scripts; rerun through the daemon
   * - 3. Dark frames, warm
     - See `Phase 3`_
     - Gain 1; ``peakcap`` 500; cap on
     - Passed 2026-11-03 with the bring-up scripts; rerun through the daemon
   * - 4. Edge cases
     - See `Phase 4`_
     - Gain 1; ``peakcap`` 500; cap on
     - Passed 2026-11-03 with the bring-up scripts; rerun through the daemon
   * - 5. Mild cooling
     - See `Phase 5`_
     - Target ≥ -20 °C; gain 1
     - **Blocked:** camera cooling not confirmed
   * - 6. Operating temperature
     - ``targettemp -60``, darks as Phase 3, then a full warm-up as Phase 5
     - Target ≥ -60 °C; gain 1; ``peakcap`` 500
     - Not started
   * - 7. EM gain, dark
     - See `Phase 7`_
     - Gain ≤ 100; ``peakcap`` 500; cap on
     - Not started
   * - 8. First light
     - Faint source through ND to about 25% full well; orientation, linearity, 2x2 binning
     - Gain 1; ``peakcap`` 8800
     - Not started
   * - 9. Light with EM gain
     - Needs Nuvu's answer on safe EM output; scene ≤ 50 ADU at gain 1, then up to 100
     - Gain ≤ 100; ``peakcap`` 2000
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
implausible temperatures, a heatsink or electronics temperature that keeps climbing, a
frame guard trip in a dark phase, or any kernel BUG.

Expected values (certificate, EM output, 10 MHz): k-gain 14.68 e⁻/ADU; read noise at gain 1
about 154 e⁻ (about 10.5 ADU rms); full well at gain 1 about 259.6 ke⁻ (about 17,700 ADU
above bias); dark current 0.012 e⁻/px/s at operating temperature. Measured warm on
2026-11-03: read noise 10.0 to 10.5 ADU; bias 3548 to 3616 ADU; 524.5 Hz in mode 1 at 1 ms
(524.2 nominal). The daemon controls the camera and posts frames; measuring bias and read
noise from ``nuvu_frame`` is for a stream reader, later.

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
   libby show sgwfs.nuvu.streamstatus             # missing (no stream until a connect)
   libby modify --timeout 60 sgwfs.nuvu.isconnected true   # refused: did not connect
   libby modify sgwfs.nuvu.safe 1                 # refused: not connected
   libby modify sgwfs.nuvu.isstreaming true       # refused: not connected
   libby show sgwfs.nuvu.peakcap                  # 500

Ctrl-C stops it cleanly. Then ``sight deploy sgwfs_nuvu`` and the same checks, plus
``sight restart sgwfs_nuvu`` and ``sight logs sgwfs_nuvu``.

Phase 2
-------

.. code-block:: bash

   libby modify --timeout 60 sgwfs.nuvu.isconnected true
   libby show sgwfs.nuvu.serialnumber             # SN06283454
   libby show sgwfs.nuvu.ccdtemp                  # and the other temperatures
   libby show sgwfs.nuvu.readoutmodes
   libby show sgwfs.nuvu.streamstatus             # ok: 128x128 uint16 on CPU, 0 frames
   libby modify sgwfs.nuvu.safe 1
   libby modify sgwfs.nuvu.isconnected false      # then true again; three cycles
   time sight stop sgwfs_nuvu                     # under 10 s, the unit's stop limit
   sight start sgwfs_nuvu                         # reconnects
   ./run.sh status.py                             # refused while the daemon has the camera

Phase 3
-------

.. code-block:: bash

   libby modify sgwfs.nuvu.shutter close
   libby modify sgwfs.nuvu.exposuretime 1          # then 10, 100, 1000 ms
   libby modify sgwfs.nuvu.isstreaming true
   libby waitfor --timeout 30 '$sgwfs.nuvu.framecount >= 1000'
   libby show sgwfs.nuvu.framerate                 # compare with nominalframerate
   libby show sgwfs.nuvu.skippedframes             # 0
   libby show sgwfs.nuvu.framepeak                 # well under peakcap
   libby modify sgwfs.nuvu.emgain 2                # refused: CCD too warm
   libby modify sgwfs.nuvu.binning 2,2             # streamstatus: ok: 64x64; readers re-attach
   libby modify sgwfs.nuvu.isstreaming false

The frame rate needs ``skippedframes`` too: the SDK's own dropped-image count is always 0.
A MILK reader (``milk-streamCTRL`` or ``ImageStreamIO``) on ``nuvu_frame`` should see the
frame counter advance.

Phase 4
-------

While streaming at gain 1:

- ``readoutmode 2``, then ``1``: streaming pauses and resumes.
- An exposure the camera refuses: the reply says why; streaming stays stopped.
- ``streamflush`` and ``streamrecreate``: streaming resumes.
- ``framesource grabber``: refused (no C writer yet), streaming stopped; then ``sdk``.
- ``kill -9`` the daemon: the unit restarts it within 5 s and it reconnects; the camera is
  idle until streaming is started again.
- Outlet 5 off while streaming (bench operator's go): ``streamingerror`` names the stop;
  ``isconnected false``.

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

At -60 °C, cap on, streaming: ``emgain`` 1, 2, 5, 10, 20, 50, 100, reading ``framepeak`` at
each step. ``peakcap`` stays 500. ``emgain`` back to 1 before ``warmup``.

Before a session
================

.. code-block:: bash

   uname -r                                   # 7.0.0-38-realtime
   ls /var/run/reboot-required 2>/dev/null    # nothing pending
   who                                        # nobody else logged in
   fuser -v /dev/pdv0_*                       # nothing, or only the daemon
   cat /sys/module/edt_pci_pdv/srcversion     # 38A1C0CA3BF007F52131B1A (patched)
   journalctl -k -b --no-pager | grep -E "BUG|WARNING|edt_pci_pdv" | tail   # no BUGs
   git -C /opt/sight/app log -1 --oneline     # the code under test
   git -C /opt/sight/app/src/sight/driver/nuvu log -1 --oneline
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
     - Session output per phase: commands and replies, ``sight logs sgwfs_nuvu`` excerpts, ``status.py`` reports, SDK logs
   * - ``nuvu/nuvu_summary.md``
     - Camera, host and driver summary, results so far, open items
   * - ``nuvu/edt/``
     - The EDT PDV 6.2.1 bugs on PREEMPT_RT, the patch and its tests

Known issues and watch items
============================

- **Channel 1 serial noise.** With the camera off, ``pdv0_1`` delivers about 11 kB/s of
  garbage; channels 0 and 2 are silent. SDK 4.12.0 handles it (connect fails in 6.6 s,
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
- **Dropped images are not counted** by SDK 4.12.0; compare ``framerate`` with
  ``nominalframerate`` and watch ``skippedframes``.
- **The SDK frame source is Python:** enough for testing (524 Hz in mode 1), not for
  1.8 kHz. The C frame grabber will take over at speed and needs its own frame guard.
