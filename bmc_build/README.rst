===========================================
BMC Kilo-DM: SDK Build on the SIGHT RTC
===========================================

:Status: Built and installed (SDK and module 2026-11-25); first connect passed 2026-11-30;
         no actuator motion yet
:Prerequisite: :doc:`software_build` through :ref:`section-mok` complete (Secure Boot
               key enrolled); kernel ``7.0.0-38-realtime`` held
:Hardware: Boston Micromachines kilo-DM ``30CW009#052``, 648 actuators on a 28 x 28 grid
:Interface: BMC PCIe card at ``c1:00.0`` (``1a8f:2000``), fiber to the driver box
:SDK: DM-SDK 4.1.3 with the team's Ubuntu 26.04 patch, built from source
:Driver: ``bmc_dm``, the ``src/sight/driver/bmc_dm`` submodule
:Reference build: SDK built 2026-11-03 and installed 2026-11-25 on ``hesperus``
:Testing: :doc:`bmc_testing` (``bmc_build/testing.rst``)

This folder records how the deformable mirror was put together on the RTC and holds the
bring-up harness used to test it. The mirror is driven through BMC's DM-SDK, which talks
to a PCIe card; the card sends actuator values over fiber to BMC's driver box, which holds
the high voltage. BMC's installer targets Ubuntu 18.04, so the SDK is built from source
and installed by a reviewed script.

.. contents::
   :depth: 1
   :local:

----

1. Layers and Files
===================

Each layer depends on the one below it::

     Python driver   |  bmc_dm, installed in /opt/sight/venv from its submodule
     DM-SDK          |  /opt/Boston Micromachines: libBMC 4.1.3, Python module bmc, bmc_ltest
     PCIe module     |  bmc_mdrv, signed with the host MOK, autoloaded
     Kernel          |  7.0.0-38-realtime, held

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - File
     - Use
   * - ``install_bmc_sdk.sh``, ``uninstall_bmc_sdk.sh``
     - Sign the PCIe module, install the SDK and module, restrict the card to a group;
       and remove it all again (sections 4 and 7)
   * - ``tools/build_sdk.sh``, ``tools/check.sh``
     - Build the SDK without sudo (section 3); run every software check
   * - ``run.sh``, ``scripts/``
     - Launcher and bring-up scripts (``testing.rst``)
   * - ``scripts/daemon_check.py``
     - Hardware checks through the running ``sgdm/bmc`` daemon: predict each command,
       send it, compare the readback and history; routines, state and Zernike fits
   * - ``tests/``, ``pyproject.toml``
     - Tests for the scripts against a fake SDK and a stub ``bmc_ltest``; tool settings

BMC's profile, map and the flats live in the driver's config folder,
``src/sight/driver/bmc_dm/configs/sight`` (section 5). Not in the repository: the SDK
tarball and its build (``sdk/``), and the ``logs/`` and ``dummy/`` the scripts create.

----

2. Python Environment
=====================

The scripts run with the deployed sight venv, ``/opt/sight/venv`` (``SIGHT_VENV``
overrides it), which installs the driver from its submodule. The harness also needs the
driver's extras: poppy for Zernikes and its test tools. On the RTC:

.. code-block:: bash

   sudo /opt/sight/app/systemd/install.sh --extra zernike --extra dev
   cd /opt/sight/app/bmc_build && tools/check.sh          # check.sh: all passed

``check.sh`` runs the driver's tests, mypy, pylint and ruff, the same for ``scripts/`` and
``tests/``, and ``bash -n`` (plus ``shellcheck`` when installed) on the shell scripts. It
needs no SDK and no hardware.

Until 2026-11-30 the harness lived in ``~hespy/software/bmc_build`` with its own venv
and a driver clone; moving the driver changes it for every script at once, so it only
changes between test rounds.

----

3. DM-SDK 4.1.3 Build
=====================

Use the team's patched source, ``dm-sdk-4.1.3-ubuntu26.tar.gz`` (sha256
``a8bdb9980844286ae093fe6cf77139d3c30d779dfa83aec8b67ec48bac9c5a49``). It builds with
GCC 15, Qt 5.15, OpenCV 4.10, log4cxx 1.5 and SWIG 4.4 on Ubuntu 26.04.

.. caution::
   Build from a path without spaces. The SDK's ``swig.prf`` does not quote paths, so the
   SWIG step fails and the Python module is never built.

.. code-block:: bash

   sudo apt install qtbase5-dev qt5-qmake liblog4cxx-dev libopencv-dev libusb-1.0-0-dev \
     swig libboost-dev libtbb12
   cd ~/software/bmc_build/sdk && sha256sum dm-sdk-4.1.3-ubuntu26.tar.gz
   tar -xzf dm-sdk-4.1.3-ubuntu26.tar.gz && cd .. && tools/build_sdk.sh --pcie

``build_sdk.sh`` runs the SDK's ``build.sh`` (libraries, programs, the Python module and,
with ``--pcie``, the ``bmc_mdrv`` module and ``bmc_ltest``), logs to
``logs/build_sdk_<utc>.out`` and stages the Python module in ``sdk/python/bmc``, which
``run.sh`` uses until the SDK is installed. The reference build finished with exit 0.

Facts that matter
-----------------

* **The kernel module is simple:** no interrupt handler, DMA or spinlocks, only mutexes,
  so it is safe on ``PREEMPT_RT``. Loading it maps the card's registers and writes nothing.
* **Opening writes configuration, closing writes zeros.** ``open_dm`` writes the HVA mode,
  the actuator map and the orientation; ``close_dm`` and the SDK object's destructor write
  0 to every actuator. Neither sends a shape.
* **High voltage is the driver box's.** The PCIe interface has no software HV switch.
* **No readback.** The SDK returns its own copy of the last command.
* **Any SDK call on a closed DM crashes Python.** That includes ``close_dm`` after some
  failed opens: three early failures in ``BMC_PCIeOpenDM`` return with the card's device
  node open and the SDK's private state unset, which ``BMC_PCIeClose`` dereferences.
* **Missing SDK folders fall back silently** to ``/opt/Boston Micromachines``; the driver
  refuses them.
* **The dummy driver** (profile ``type=2``) accepts every command and loads no map.

----

4. SDK and PCIe Module Install
==============================

``install_bmc_sdk.sh``, run with the driver box off:

#. checks sudo, the kernel and the module's ``vermagic``, that ``/opt/Boston Micromachines``
   does not exist yet, the card is present, the SDK's ``install.sh`` and the module match
   the reviewed files (sha256), and the host MOK is enrolled;
#. signs ``bmc_mdrv.ko`` with the host MOK and checks the signer;
#. runs the SDK's ``install.sh --pcie`` (libraries, programs, Python module, ``ld.so``
   entry, udev rules, module with autoload, ``modprobe``);
#. replaces BMC's udev rule, which lets every local user write the card, with group
   ``bmc-dm`` and mode 0660, and adds the operator to the group;
#. checks the module is bound, ``/dev/bmc_mdrv0`` exists and the kernel log is clean.

.. code-block:: bash

   cd /opt/sight/app/bmc_build && sudo ./install_bmc_sdk.sh

Log in again so the ``bmc-dm`` group applies; processes started earlier, such as a running
tmux server, keep their old groups. The reference install (2026-11-25) ran these steps by
hand, and the script's checks were run against the result.

.. caution::
   Running the SDK's ``install.sh`` again brings back BMC's open udev rule. A new kernel
   needs the module rebuilt and signed again (section 3, then this section).

----

5. BMC's Mirror Files
=====================

BMC supplies a profile for each mirror (``<serial>.dm``, text with every byte XOR-ed with
``0x83``) and the channel map it names. They came from the mirror's old Windows control
PC and live in the driver's ``configs/sight`` folder with the actuator map and flats; the
driver points the SDK at that folder and checks the profile when it loads (type, size,
``vlim`` at most ``maxv``, HVA and fiber settings, map and calibration present, no
unknown keys).

Until 2026-11-30 they were audited by ``scripts/audit_profile.py`` and copied into
``/opt/Boston Micromachines`` by ``install_bmc_files.sh``, with a separate bring-up bundle
in ``bundle/``. Both were removed once the driver read the config folder; git history
keeps them.

----

6. Verification
===============

Run with the driver box off.

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Check
     - Expected
   * - ``uname -r``
     - ``7.0.0-38-realtime``
   * - ``lspci -k -d 1a8f:2000``
     - The card, ``Kernel driver in use: bmc_mdrv``
   * - ``ls -l /dev/bmc_mdrv0``
     - ``crw-rw---- root bmc-dm``
   * - ``modinfo -F signer bmc_mdrv``
     - ``hesperus Secure Boot Module Signature key``
   * - ``tools/check.sh``
     - ``check.sh: all passed``, naming the driver commit
   * - ``./run.sh rehearse.py``
     - SDK ``4.1.3`` from ``/opt/Boston Micromachines/lib/python3``, then
       ``rehearse: passed`` (dummy driver; the card is not used)
   * - ``./run.sh card_status.py --label boxoff``
     - One board, hardware revision ``v2000_...``, no problems

----

7. Uninstall
============

.. code-block:: bash

   cd /opt/sight/app/bmc_build && sudo ./uninstall_bmc_sdk.sh

It refuses while any process has the card open or the SDK loaded, then removes the module,
``/opt/Boston Micromachines``, the ``ld.so`` entry, the udev rules, the autoload entry and
the ``bmc-dm`` group.

----

8. Maintenance
==============

* **Kernel updates:** keep the real-time kernel held during mirror testing; a new kernel
  needs the module rebuilt, signed and installed again.
* **SDK updates:** new pinned hashes in ``install_bmc_sdk.sh``, then Phase 0 again.
* **Driver updates** happen between test rounds only; the round then restarts from Phase 0.
  sight's nightly submodule update must not be merged during a round.
