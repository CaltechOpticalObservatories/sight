=========================================
BMC Kilo-DM: Testing on the SIGHT RTC
=========================================

How the deformable mirror is tested on ``sight-rtc`` (``hesperus``): the harness, the
safety rules, how a session runs, and the results so far. Building the host side is in
:doc:`bmc_build` (``README.rst`` in this folder).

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
5. **One process uses the card at a time**; stop the ``sgdm_bmc`` daemon first once it
   exists.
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

Remaining phases
----------------

.. list-table::
   :header-rows: 1
   :widths: 25 60 15

   * - Phase
     - Steps
     - Cap
   * - 3. First motion
     - Actuator 309 at 0.05, 0.1, 0.2, 0.3, zero, with a camera frame between
     - 0.3
   * - 4. Map and orientation
     - Corner, edge, row, column, ``letter_f`` at 0.2; ``grid`` so every actuator moves once
     - 0.2
   * - 5a. Flat ramp
     - ``inst`` at 0.25 to 1.0 of itself; at 0.5 compare with its transpose for orientation
     - 0.56
   * - 5b. Every flat
     - Each listed flat under ``sight.toml``; ``bmc_basic`` only after BMC's neighbor limit
     - 0.98
   * - 6. Dynamic
     - ``flash_edge``, ``simulate_turbulence``, Ctrl-C in each
     - flat ± pattern
   * - 7. Persistence
     - Disconnect, reconnect, ``restore()``
     - 0.56
   * - 8. Recovery
     - ``kill -9`` while holding, then a new session zeroes it
     - 0.56
   * - 9. Drift soak
     - 30 min hold (optional)
     - 0.56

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
~/sight-dev/daily_log/rtc/bmc/logs/``, with each day in ``daily_log/<date>.md``.

Known issues
============

* **Map loading cannot be rehearsed:** the dummy driver loads no map.
* **The SDK zeroes on close** and on Python exit; ``last_command.npy`` and ``restore()``
  bring the shape back in the next session.
* **A failed PCIe open can leave the card's device node open** until the process exits;
  the driver never closes after a failed open, since that crashes (``README.rst``,
  section 3).
* **No neighbor-step limit yet:** BMC's figure is pending; ``bmc_basic`` (largest neighbor
  step 0.241) waits for it.
