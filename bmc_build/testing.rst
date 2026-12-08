=========================================
BMC Kilo-DM: Testing on the SIGHT RTC
=========================================

How the deformable mirror is tested on ``sight-rtc`` (``hesperus``): the bring-up harness,
the safety rules, how a session runs, testing through the ``sgdm/bmc`` daemon, and the
results so far. Building the host side is in :doc:`bmc_build` (``README.rst`` in this
folder); everyday use of the daemon is in ``daemons/sgdm/README.md``.

At a glance
===========

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Item
     - Value
   * - Mirror
     - BMC kilo-DM ``30CW009#052``, 28 x 28 grid, 648 actuators
   * - Interface
     - BMC PCIe card 1 at ``c1:00.0`` (``1a8f:2000``), fiber to the driver box, device
       ``/dev/bmc_mdrv0``
   * - High voltage
     - The driver box's power switch (no software HV switch on PCIe)
   * - Harness
     - ``/opt/sight/app/bmc_build``, run with ``/opt/sight/venv``
   * - Daemon
     - ``daemons/sgdm/bmc``, config ``config/sgdm/sgdm_bmc.yaml``, instance ``sgdm_bmc``;
       checked on hardware with ``scripts/daemon_check.py``
   * - Configs
     - The driver's ``configs/sight``: ``bringup.toml`` (soft limits 0.0 to 0.4, no
       default flat; steps may raise the maximum, never above ``sight.toml``'s 0.98)
   * - Operator
     - ``hespy``, in group ``bmc-dm``; hardware steps in ``tmux -L bmc``

The harness
===========

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - File
     - Use
   * - ``run.sh SCRIPT.py [ARGS]``
     - Runs ``scripts/SCRIPT.py`` with the venv and the SDK; saves the output to
       ``logs/SCRIPT_<utc>.out``, naming the kernel, driver commit, SDK and tmux state
   * - ``tools/check.sh``
     - Every software check, no SDK or hardware needed
   * - ``scripts/rehearse.py``
     - Checks the SDK (4.1.3), the real config and the map, then runs every hardware
       phase's actions on the SDK's dummy driver with the planned amplitudes and caps
   * - ``scripts/card_status.py``
     - **Read-only** card and driver box status through ``bmc_ltest -b 0 -i``
   * - ``scripts/query_profile.py``
     - Has the SDK read BMC's profile from the config folder and count the cards without
       opening one (``BMC_DEV_ID_QUERY_PROFILE``); writes nothing
   * - ``scripts/connect_check.py [--hardware] [--cycles N]``
     - Connect, check the mirror reports zeroed, zero and disconnect, N times
   * - ``scripts/bringup.py``
     - The shared safety layer, below

``bringup.py`` is how every script that drives the mirror opens it:

* **Dummy by default.** Without ``--hardware`` it opens ``DUMMY000648`` from ``dummy/``,
  so a rehearsal never reaches the real profile. ``--hardware`` is refused outside tmux.
* **Always ends at zero.** On every exit (error, Ctrl-C, SIGTERM, SIGHUP) it sends
  ``zero()`` then ``disconnect()``, with signals held off meanwhile.
* **Refuses instead of clipping** a command outside the step's cap or the soft limits.
* ``flash_edge`` and ``simulate_turbulence`` send through the driver directly, so the
  driver's clip is their only guard.

Every script ends by writing ``logs/<name>_<utc>.json`` and printing ``passed`` or
``FAILED``.

Safety rules
============

1. **No actuator writes before the actuator phases.** ``connect()`` writes configuration
   only; ``disconnect()`` (``close_dm``) writes 0 to every actuator.
2. **Use** ``bmc_ltest`` **only through** ``card_status.py``: its other options poke, zero
   or sequence actuators and write registers.
3. **The driver box is the bench operator's.** Power it in BMC's order; cables only with
   everything off; never pull the fiber or mirror cable to stop something.
4. **Hardware steps run in** ``tmux -L bmc``: a tmux server started after joining
   ``bmc-dm`` (an older server cannot open the card), and a dropped SSH session cannot
   kill the step. ``kill -9`` and a crash leave the box holding the last shape.
5. **One process uses the card at a time**: stop the ``sgdm_bmc`` daemon before a harness
   script opens the mirror. A second open does work beside the daemon, but its close
   writes zeros to every actuator, whatever the daemon holds.
6. **No driver changes in the middle of a round.** Log the finding, finish or stop the
   round, change the driver, restart from Phase 0.

How a session runs
==================

The remote operator (``ssh sight-rtc`` as ``hespy``, never sudo) writes and runs the
scripts. The bench operator owns the driver box, the light path and its camera, runs every
sudo step, and says **go** before every hardware step. Each step: post the script, what it
writes, the box state and the expected result; go; one script; both report; decide go or
stop. Any stop condition or doubt ends the session with the driver box off.

Stop on: a kernel BUG or WARNING, any ``bmc_ltest`` error, a hardware revision other than
``v2000``, a fiber link that does not follow the box's power, or any change on the camera
when the box powers on.

Testing through the daemon
==========================

From first motion on, the mirror is driven through ``sgdm/bmc``, so every command passes
its clip, neighbor-step guard and ramp. A round runs the daemon by hand from its own
checkout, so the deployed ``/opt/sight/app`` (which other daemons use) stays untouched
until the service phase.

Round setup, once, as ``hespy`` with no sudo:

.. code-block:: bash

   mkdir ~/bmc_round && cd ~/bmc_round
   git clone https://github.com/CaltechOpticalObservatories/sight.git
   cd sight && git checkout <tested commit> && git submodule update --init
   UV_PROJECT_ENVIRONMENT=~/bmc_round/venv uv sync --all-packages --extra zernike
   # the SDK's Python module, as /opt/sight/venv has it
   cp /opt/sight/venv/lib/python3.14/site-packages/bmc_sdk.pth ~/bmc_round/venv/lib/python3.14/site-packages/

The round config is the shipped ``config/sgdm/sgdm_bmc.yaml`` with ``state_dir`` and
``history_dir`` under ``~/bmc_round``, plus ``transport: zmq``,
``bind: tcp://127.0.0.1:5650`` and ``discovery_enabled: false`` to keep the round off the
shared broker. Start the daemon in ``tmux -L bmc`` with its output to a file, and stop it
with SIGTERM on its PID:

.. code-block:: bash

   tmux -L bmc new-session -d -s daemon \
       "exec ~/bmc_round/venv/bin/python daemons/sgdm/bmc -c ~/bmc_round/sgdm_bmc_round.yaml >> ~/bmc_round/logs/daemon.log 2>&1"
   kill -TERM "$(tmux -L bmc display -p -t daemon '#{pane_pid}')"

Never stop it by killing tmux or closing its terminal: a hangup kills the daemon before it
ramps to zero and closes the card (Known issues). Do not pipe its output through ``tee``
either; Ctrl-C ends ``tee`` first and the shutdown lines are lost.

``scripts/daemon_check.py -c CONFIG`` runs each step. It reads the guard, ramp, soft limits
and bias from the daemon's keywords and predicts with the daemon's own shape and guard
code; a ``PASS`` means the command went through the daemon, the guard and the history as
predicted. Whether the mirror moved needs the camera.

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Check
     - Does
   * - ``send KEYWORD [VALUE]``
     - Predicts the clipped values, neighbor step and ramp steps, sends, then compares the
       readback and the new history line; for a predicted refusal, checks that nothing
       changed
   * - ``routine NAME [PARAMS] [--stop-after S --stop-with routinestop|zero|disconnect]``
     - Checks every step against the guard, runs the routine, matches sampled readbacks to
       its steps, and checks where it ends
   * - ``state``
     - Mirror state, and the restore point and saved command named by shape
   * - ``zfit``
     - Fits the last ``zernike`` 2, 3 and 4 sends, minus their bias, to tilt, tilt and focus

Round A, in order (``dc`` is ``daemon_check.py -c CONFIG``, ``kw`` the ``libby`` command
line). Each powered step needs the bench operator's go and, from Phase 2 on, a camera frame:

.. list-table::
   :header-rows: 1
   :widths: 18 57 25

   * - Phase
     - Steps
     - Camera shows
   * - 0. Gate
     - ``tools/check.sh``; ``tox -e py,lint`` on the tested commit; ``daemons/sgdm/bmc --help``
     - (no box)
   * - 1. Keywords
     - ``kw list sgdm.bmc.%``, ``describe`` and ``show`` each; with the box off,
       ``cardstatus`` reads the fiber down
     - (box off)
   * - 2. Connect
     - Start; ``dc send zero``; ``isconnected false``; ``cardstatus``; ``isconnected true``;
       three times
     - Nothing changes
   * - 3. First motion
     - ``dc send actuator '{"index": 309, "value": 0.05}'``, then 0.10, 0.15, 0.20
       (refused); ``dc send zero``
     - One spot growing
   * - 4. Map
     - ``kw modify sgdm.bmc.bias zero``; ``dc send poke 0,0.1`` and ``647,0.1``;
       ``dc send pattern`` with ``letter_f``, ``rows``, ``columns``, ``crosshair``, and
       ``grid`` at spacing 2 and its four offsets, all at 0.1
     - The map; the F the right way round
   * - 5. Flats
     - ``dc send flatten``; ``dc send shape`` with ``inst`` transposed by path;
       ``dc send flat`` with each flat; ``bmc_basic`` refused
     - ``inst`` or its transpose
   * - 6. Alignment
     - On ``inst``: ``dc send poke 309,0.05``; ``dc send zernike`` 2, 3, 4 at 0.02 and
       ``dc zfit``; patterns at 0.01 and ``grid`` at 0.05 (refused); ``dc send command``
       with a note; ``saveshape``, ``zero``, ``dc send shape NAME``
     - Each term; the saved shape back
   * - 7. Routines
     - ``dc routine flash_edge``; again with ``--stop-with routinestop``, ``zero`` and
       ``disconnect``; ``dc routine turbulence`` with a ``seed``
     - Flashing edge, moving wavefront
   * - 8. Persistence
     - ``dc send flatten``; ``isconnected false``; ``isconnected true``;
       ``dc send restore``; the same across a SIGTERM restart; ``dc state``
     - The same image back
   * - 9. Service, crash
     - ``sight deploy sgdm_bmc``; ``sight stop`` at ``inst``; ``kill -9`` at ``inst``, then
       ``dc state``, ``dc send restore``, ``dc send zero``; ``kill -9``, box power cycle,
       start, with a small shape held (actuator 309 at 0.05)
     - What the box holds after each restart, before any command
   * - 10. Handoff
     - With the daemon at zero, ``run.sh connect_check.py --hardware --cycles 1``; then
       ``release`` at ``inst``, every command refused, restart, ``takeover``,
       ``dc send restore``
     - Zero at release, ``inst`` back
   * - 11. Dry run
     - An engineer new to the daemon aligns from ``daemons/sgdm/README.md`` alone
     - Their alignment

End every session with ``zero``, ``isconnected false`` and a SIGTERM stop. Keep
``logs/daemon.log``, the history file and ``state/`` with the day's records.

Results
=======

.. list-table::
   :header-rows: 1
   :widths: 30 18 52

   * - Step
     - Date
     - Result
   * - Phase 0, software gate
     - 2026-11-03, 11-25, 11-30
     - Passed: ``check.sh`` and ``rehearse.py`` on the dummy driver, on the SDK build and
       then on the ``/opt`` install
   * - Host setup
     - 2026-11-25
     - SDK and module installed, module bound, ``/dev/bmc_mdrv0`` in ``bmc-dm``, kernel
       log clean
   * - Profile and config audit
     - 2026-11-30
     - Passed; the files match the old PC's byte for byte
   * - Card reads, box on
     - 2026-11-30
     - Passed, 101 identical reads: one board, fiber link up (``0x18``), HV on
   * - Profile query, no writes
     - 2026-11-30
     - Passed: the SDK read the profile from the config folder, card untouched
   * - Phase 2, first connect, box on
     - 2026-11-30
     - Passed, 3 cycles of ``connect_check.py --hardware``: card 1, map loaded (1024
       channels), 648 actuators, zeroed, clean disconnect; camera unchanged

One attempt failed before the passing connect: the default tmux server predated the
``bmc-dm`` group, so the SDK could not open the card. Nothing was written. After
configuring, the box status kept ``HVAcc 0x0F`` (HV on, ``data_dropped``, ``dacs_busy``,
``error_since_power_on``); their meaning while idle is a question for BMC. The box-off
baseline and the camera check at box power-on still need a box-off moment.

Round A through the daemon, 2026-12-08
--------------------------------------

Sight ``95556a3`` (bmc_dm ``087dd73``), run by hand from ``~/bmc_round`` with the box on
and **no camera**: each result shows the daemon sent exactly what was predicted, not that
the mirror moved. History and logs: ``daily_log/rtc/bmc/round_a_20261208/``.

.. list-table::
   :header-rows: 1
   :widths: 18 82

   * - Phase
     - Result
   * - 0
     - Passed on the RTC: 216 tests (none skipped, poppy present), lint as main, ``--help``
   * - 1
     - Passed with the box on: 47 keywords list, describe and read correctly; card reads
       refused while connected. The fiber-down ``cardstatus`` waits for a box-off moment
   * - 2
     - Passed, 3 cycles: nothing sent on connect; link up, HV on (``HVAcc 0x0F`` as at
       bring-up); history zeros only
   * - 3
     - Passed: one ramp step each, only actuator 309 moved; 0.20 refused, nothing sent
   * - 4
     - Passed: corners at grid row 0, column 9 (actuator 0) and row 27, column 18 (647);
       every pattern exact; all 648 actuators driven once
   * - 5
     - Passed: each flat exact with the predicted ramp steps, highest ``mean700`` at 0.90;
       ``bmc_basic`` refused (step 0.241)
   * - 6
     - Passed: every term exact; Zernikes fit pure tilt, tilt and focus (R² 1.000000,
       peak-to-valley as commanded); ``grid`` 0.05 on ``inst`` refused (0.168); saved shape
       restored exactly; reports and readback match the history
   * - 7
     - Passed: every sampled readback a predicted step; each stop ends as documented
   * - 8
     - Passed: ``restore`` brings back the shape held at the last close, across a
       disconnect and across a SIGTERM restart; a disconnect at zero keeps it
   * - 9
     - In part: after ``kill -9`` at ``inst`` the new daemon warns, takes ``inst`` as held
       and ramps from it. Service and power cycle not run yet
   * - 10
     - Passed: a second process opened card 1 beside the daemon, and the daemon's next sends
       went through; ``release`` and ``takeover`` on route ``close``, 23 refusals while
       released, a restart stays released without opening the card

Still to do: the camera checks for Phases 2 to 10 (map, orientation, ``inst`` or its
transpose, whether the box keeps its shape after ``kill -9``), the power cycle and the
box-off moment, Phase 9 as a service, and Phase 11.

Reading ``card_status``
=======================

``card_status.py`` decodes three status registers (``bmc_mdlib.h``) and saves them with the
raw output in ``logs/card_<label>_<utc>.json``. ``--compare LABEL`` lists every field that
differs from the newest report of exactly that label; ``--cycles N`` requires N more reads
to match the first.

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Field
     - Meaning
   * - ``fiber.sfp_absent``, ``fiber.loss_of_light``
     - No transceiver fitted; no light on the fiber (as with the box off)
   * - ``fiber.channel_up``, ``fiber.lane_up``
     - The fiber link's handshake with the driver box succeeded
   * - ``fiber.soft_error``, ``fiber.hard_error``, ``fiber.sfp_tx_fault``
     - Bit errors, clock loss or a transmitter fault
   * - ``hv.hv_on``, ``hv.error_since_power_on``
     - The box reports high voltage on; any box error since power-on
   * - ``hv.data_dropped``, ``hv.dacs_busy``
     - Transfer states
   * - ``kilo.dac_overflow``, ``kilo.bad_address``, ``kilo.fifo_half_full``
     - Kilo driver data errors

If something goes wrong
=======================

1. **Driver box off.** It holds the high voltage and the last shape.
2. **Script unresponsive or SSH lost:** ``tmux -L bmc attach``, Ctrl-C, kill it if needed.
3. **Kernel BUG or host hang:** stop all mirror work; read ``journalctl -k -b -1`` after
   the reboot.
4. **To take the SDK out:** ``sudo ./uninstall_bmc_sdk.sh``.

Records are kept on the workstation: ``rsync -a sight-rtc:/opt/sight/app/bmc_build/logs/
~/sight-dev/daily_log/rtc/bmc/logs/``, with each day in ``daily_log/<date>.md``. A daemon
round's log, history and state go to ``daily_log/rtc/bmc/round_<round>_<date>/``.

Known issues
============

* **Map loading cannot be rehearsed:** the dummy driver loads no map.
* **The SDK zeroes on close** and on Python exit. The daemon records the shape held at each
  close as ``restore_point.npy``, and ``restore`` ramps back to it in the next session.
* **A hangup kills a hand-run daemon** without its closing ramp: libby handles SIGINT and
  SIGTERM only, so closing its terminal or killing its tmux server leaves the card open
  and the mirror holding its shape. The service is not affected (systemd stops with
  SIGTERM).
* **A disconnect in the middle of a routine** records the routine's current frame as the
  restore point, not its bias.
* **After a crash the daemon assumes the box still holds the saved command.** If the box
  was power-cycled between the crash and the restart, it is at zero instead and the first
  ramp starts from the wrong shape. Until that is handled, clear the driver's saved last
  command before starting the daemon over a box that was power-cycled after a crash.
* **Small gaps:** ``lastcommand`` is empty while released, ``takeover`` writes no history
  entry, a saved shape's record lacks the command's note, refusals are not logged, and
  after a crash the driver's connect line still says the mirror was zeroed.
* **A failed PCIe open can leave the card's device node open** until the process exits;
  the driver never closes after a failed open, since that crashes (``README.rst``,
  section 3).
* **The neighbor-step guard of 0.15 is interim** until BMC gives its figure; ``bmc_basic``
  (largest neighbor step 0.241) is refused until then.
