=========================================
Nuvu HNü 128: SDK Build on the SIGHT RTC
=========================================

:Status: Built; Phases 0 to 2 passed through the SDK daemon (2026-12-04); the daemon now
   controls the camera over Camera Link serial without the SDK, and streaming (Phase 2b) is
   next; Phase 5 waits for confirmed camera cooling
:Prerequisite: :doc:`software_build` through :ref:`section-edt` complete and verified
:Hardware: Nuvu HNü 128 EMCCD camera, SN06283454, CCD60 128x128
:Interface: EDT VisionLink F1 framegrabber, unit 0, Camera Link channel 0
:SDK: Nuvu SDK 4.12.0, Ubuntu 22.04 build (``NuPixel``), installed by hand
:Driver: ``nuvu_serial`` (daemon) and ``nuvu`` (SDK, ``status.py``), from ``github.com/COO-Utilities/nuvu``, the sight submodule ``src/sight/driver/nuvu``
:Daemon: ``sgwfs/nuvu`` (instance ``sgwfs_nuvu``), the way the camera is run and tested
:Reference build: 2026-11-03, ``hesperus``, kernel ``7.0.0-38-realtime``
:Testing: :doc:`nuvu_testing` (``nuvu_build/testing.rst``)

The Nuvu HNü 128 is read out through the EDT VisionLink F1 that
:ref:`section-edt` installs. The daemon controls the camera with the driver's
``nuvu_serial`` package, which sends the camera's commands over the Camera Link
serial line through libpdv, while ``hwacq-edttake`` takes the frames. Nuvu's SDK
(``libnuvu``, wrapped by the ``nuvu`` package) stays installed for ``status.py``
and NuPixel; the daemon does not load it, because the SDK's EDT plugin holds the
channel's DMA buffers that edttake needs (round 1, 2026-12-04). Nuvu's installer
supports only Ubuntu 20.04 and 22.04, and its EDT step would replace the patched
EDT driver, so every step here is done by hand. Follow the sections in order.

.. contents::
   :depth: 1
   :local:

----

1. Build Layers and Files
=========================

Each layer depends on the one below it::

     Daemon          |  sgwfs/nuvu: libby keywords; initcam with edt/nuvu_hnu128.cfg on
                     |  every connect; starts and stops the frame grabber
     Frame grabber   |  hwacq-edttake: EDT frames to the nuvu_frame stream (sole writer)
     Python driver   |  nuvu_serial in /opt/sight/venv: camera commands over the Camera
                     |  Link serial line (libpdv), no SDK
     Nuvu SDK        |  /opt/NuvuCameras: libnuvu 4.12.0, EDT plugin nc_grab_edt 3.2.0;
                     |  only status.py (nuvu package) and NuPixel use it
     EDT driver      |  EDT PDV 6.2.1, kernel module patched for PREEMPT_RT
     Kernel          |  7.0.0-38-realtime, held

This folder (``nuvu_build/`` in the sight repository) is deployed to
``~hespy/nuvu_build`` on the RTC:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - File
     - Use
   * - ``edt_pci_pdv-6.2.1-preempt-rt.patch``
     - EDT kernel module patch for the real-time kernel (section 2)
   * - ``install_nuvu_sdk.sh``, ``uninstall_nuvu_sdk.sh``
     - Install the SDK into ``/opt/NuvuCameras``, and remove it again (section 3)
   * - ``edt/nuvu_hnu128.cfg``
     - EDT config the daemon loads with ``initcam`` on every connect: Nuvu's ``nc_16cl.cfg``
       directives (serial terminator LF CR, 115200 baud, 1 tap 16-bit) at the camera's
       128x134 readout
   * - ``run.sh``, ``scripts/status.py``
     - Read-only camera check through the SDK, with the sight environment, for installation
       checks; refuses while the daemon holds the channel lock (section 7)
   * - ``tools/``
     - EDT-level test programs: C sources and the stress script (section 5)
   * - ``testing.rst``
     - Test procedures: safety rules, sessions, phases, known issues
   * - ``NuPixel.rst``
     - Running Nuvu's NuPixel GUI over ``ssh -X``

Not in the repository: the SDK tarball (vendor file), the compiled tools, the frame grabber
(section 5) and the ``logs/`` that ``run.sh`` creates. ``status.py`` is tested on a fake SDK, and the
daemon on the driver's simulated camera, in ``tests/sgwfs``.

.. warning::
   Light combined with EM gain can permanently damage the detector, and the
   warranty does not cover it. Nothing in this build powers the camera; read
   the safety rules in ``testing.rst`` before the first power-on.

----

.. _section-nuvu-edt-patch:

2. EDT Driver Patch for PREEMPT_RT
==================================

EDT PDV 6.2.1's kernel module calls ``preempt_disable()`` and then takes a
``spinlock_t``, which is a sleeping lock on a ``PREEMPT_RT`` kernel. The result
is ``BUG: scheduling while atomic`` whenever the lock is contended, then host
lockups; Nuvu's SDK triggers it on its first camera scan. The patch skips the
redundant ``preempt_disable``/``preempt_enable`` pair on ``PREEMPT_RT`` only. It
is applied to the DKMS source, so later kernels build with it.

.. warning::
   Without this patch the host can lock up hard under Camera Link use. Apply it
   before installing the SDK.

Run with the camera off and nothing using the board:

.. code-block:: bash

   fuser -v /dev/pdv0_*                                  # must print nothing

   # Keep a pristine copy of the DKMS source (once)
   sudo tar -C /usr/src -czf /root/edt_pci_pdv-6.2.1-orig.tar.gz edt_pci_pdv-6.2.1

   cd ~/nuvu_build
   sudo patch -d /usr/src/edt_pci_pdv-6.2.1 -p1 --dry-run < edt_pci_pdv-6.2.1-preempt-rt.patch
   sudo patch -d /usr/src/edt_pci_pdv-6.2.1 -p1 < edt_pci_pdv-6.2.1-preempt-rt.patch

   # Rebuild for every kernel that has the module (DKMS signs it with the MOK key)
   for k in $(dkms status edt_pci_pdv/6.2.1 | awk -F', ' '{print $2}'); do
       sudo dkms build edt_pci_pdv/6.2.1 -k "$k" --force &&
           sudo dkms install edt_pci_pdv/6.2.1 -k "$k" --force
   done

   sudo modprobe -r edt_pci_pdv && sudo modprobe edt_pci_pdv

Verify
------

.. code-block:: bash

   cat /sys/module/edt_pci_pdv/srcversion                # 38A1C0CA3BF007F52131B1A
   modinfo -F signer edt_pci_pdv                         # the MOK signing key
   ls -l /dev/pdv0_*                                     # three devices
   journalctl -k -n 20 --no-pager | grep -i edt          # no BUG or WARNING

The original module reports srcversion ``EFC020F5DC5329B8E5F7606``.

.. caution::
   Reinstalling or upgrading EDT PDV replaces ``/usr/src/edt_pci_pdv-6.2.1``
   and drops the patch. Reapply it, or check that the new release fixes the
   issue.

.. note::
   With any channel open the driver logs ``DevInt at channel 2`` hundreds of
   times per second. It is log noise, not an error. EDT's ``libpdv`` 6.2.1 also
   has an ``edt_set_event_func`` bug (callbacks never fire, close hangs); the
   Nuvu 4.12.0 plugin does not use that call.

Rollback
--------

.. code-block:: bash

   sudo rm -rf /usr/src/edt_pci_pdv-6.2.1
   sudo tar -C /usr/src -xzf /root/edt_pci_pdv-6.2.1-orig.tar.gz
   # then the dkms loop and the modprobe above; srcversion returns to EFC020F5DC5329B8E5F7606

----

.. _section-nuvu-sdk:

3. Nuvu SDK 4.12.0
==================

Use the Ubuntu 22.04 build, ``NuvuSW_NuPixel_4.12.0_ubuntu-22.04_x86_64.tar.gz``
(from Nuvu; sha256 ``aa00dbc1b40e6f99552064fcd1bce946d80a340a8baa4be40cc8ead5c9a8ccaf``).
Its EDT plugin, ``nc_grab_edt.so`` 3.2.0, is built for EDT PDV 6.2.1. SDK
4.2.1 ships a plugin built for EDT 5.5 that cannot load against 6.2.1.

.. caution::
   Do not run Nuvu's ``installNuvuCameras.sh`` or ``nc-install-edt.bash``. The
   first stops at an unsupported-OS prompt on Ubuntu 26.04; the second
   reinstalls EDT with the unpatched driver, which locks up this kernel.

``install_nuvu_sdk.sh`` does the installer's steps by hand:

#. checks the sha256 of ``libnuvu``, the EDT plugin, its ``nc_16cl.cfg`` and
   ``/opt/EDTpdv/libpdv.so.6.2.1`` against the reviewed files, that
   ``edt_pci_pdv`` is loaded and that ``libpdv.so.6`` is in the ``ld.so`` cache;
#. creates the ``nuvu-cameras`` group and adds the operator;
#. copies ``NuvuCameras`` to ``/opt/NuvuCameras`` and the EDT plugin into its
   ``Plugins/``, owned ``root:nuvu-cameras``;
#. writes ``/etc/ld.so.conf.d/nuvu.conf`` and runs ``ldconfig``.

It refuses to overwrite an existing install.

Install
-------

.. code-block:: bash

   mkdir -p /data/soft/nuvu && cd /data/soft/nuvu
   # copy the tarball here, then check it
   sha256sum NuvuSW_NuPixel_4.12.0_ubuntu-22.04_x86_64.tar.gz
   tar -xzf NuvuSW_NuPixel_4.12.0_ubuntu-22.04_x86_64.tar.gz --no-same-owner

   sudo ~/nuvu_build/install_nuvu_sdk.sh \
       --installer /data/soft/nuvu/NuvuSW_NuPixel_4.12.0_ubuntu-22.04_x86_64/NuvuInstaller

Log in again so the ``nuvu-cameras`` group applies.

.. note::
   The reference build extracted the tarball in ``~/nuvu_build``, which is the
   script's default when ``--installer`` is not given. Either location works.

.. note::
   The SDK manual, changelog and C examples are in ``/opt/NuvuCameras``
   (``CameraExamples/``) and in the tarball (``Documentation/``).

Facts that matter
-----------------

* The EDT plugin takes ``libnuvu``'s own symbols from the global scope, so
  ``libnuvu`` must be loaded ``RTLD_GLOBAL``. Without it the plugin is skipped
  and no camera is found.
* ``libnuvu`` links its own ``libstdc++`` statically. If a system ``libstdc++``
  (numpy loads one) is in the process first, ``libnuvu`` can no longer format or
  parse numbers: SDK log headers lose their numbers and every camera reply
  fails its checksum (``NC_ERROR_COM_CSUM_SENT``). Load ``libnuvu`` first. The
  Python driver does both.
* The SDK opens the camera with no readout mode selected, and some camera
  queries then crash the process. Select a readout mode right after opening;
  the Python driver's ``connect()`` selects mode 1, as Nuvu's examples do.
* Every ``ncCamOpen`` sets the target temperature to the camera's default,
  -60 °C. The camera also cools from power-on.
* ``nc_16cl.cfg`` sets ``fv_once``, which only works with the plugin's freerun
  acquisition and framesync. edttake has neither and gets no frames with it, so
  ``edt/nuvu_hnu128.cfg`` leaves it off.
* With the camera off, a full scan returns "no camera" after about 10 s;
  channel 1 is an unused input whose serial line floats.

----

.. _section-nuvu-python:

4. Python Driver
================

The driver is the sight submodule ``src/sight/driver/nuvu``. ``systemd/install.sh``
installs it, with the rest of sight, into ``/opt/sight/venv`` from the checkout in
``/opt/sight/app`` (see :doc:`operations/index`); the daemon and ``run.sh`` use that
environment. A driver update is a submodule bump in the sight repository, then
``sight update`` on the RTC.

.. caution::
   In any program that uses the driver, import ``nuvu`` before numpy or anything
   else that loads ``libstdc++``. The driver refuses to load ``libnuvu`` late
   rather than fail silently.

Verify
------

.. code-block:: bash

   git -C /opt/sight/app/src/sight/driver/nuvu log -1 --oneline
   /opt/sight/venv/bin/python3 -c "
   import nuvu, numpy
   print(any('libnuvu.so' in line for line in open('/proc/self/maps')))"   # True

----

.. _section-nuvu-tools:

5. Deploy and Build the Tools
=============================

From the sight repository root on the workstation, copy the folder to the RTC.
The exclusions keep the RTC-only items:

.. code-block:: bash

   rsync -a --exclude logs/ --exclude 'NuvuSW_*.tar.gz' nuvu_build/ sight-rtc:nuvu_build/

Build the tools on the RTC:

.. code-block:: bash

   cd ~/nuvu_build/tools
   gcc -O2 -Wall -I/opt/EDTpdv -o serial_noise serial_noise.c -L/opt/EDTpdv -lpdv -lpthread -ldl -lm
   gcc -O2 -Wall -I/opt/EDTpdv -o edt_event_fix edt_event_fix.c -L/opt/EDTpdv -lpdv -lpthread -ldl -lm
   E=/opt/NuvuCameras/CameraExamples
   gcc -O2 -Wall -I/opt/NuvuCameras/include -I"$E/Utility" -o cameras_enumeration \
       "$E/Cameras Enumeration/Cameras Enumeration.c" "$E/Utility/utility.c" \
       -L/opt/NuvuCameras/lib -lnuvu -lm

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Tool
     - Use
   * - ``serial_noise CHANNEL SECONDS``
     - Counts the bytes a Camera Link serial line delivers; a floating line
       shows noise
   * - ``cameras_enumeration``
     - Nuvu's "Cameras Enumeration" example: lists cameras, opens and closes
       the first one. Sends no setters
   * - ``stress_events.sh [ITERATIONS]``
     - Stresses the EDT driver on all three channels and checks the kernel log
       for BUG or WARNING; uses ``edt_event_fix``

Frame grabber
-------------

The daemon runs ``hwacq-edttake`` as the only writer of the ``nuvu_frame`` stream.

.. note::

   ``hwacq-edttake`` is the work of the SCExAO team (Subaru Coronagraphic Extreme Adaptive
   Optics, Subaru Telescope). It is the camera acquisition program they run on their own EDT
   frame grabbers, and they shared it with us. Every frame SIGHT's Nuvu wavefront sensor
   delivers passes through it: taking each frame off the board, writing it into the
   stream, and measuring the frame rate (``MFRATE``) are its work. We are grateful to them
   for it.

Its source is private, so it never enters this repository: it lives beside the sight
checkout, in ``/opt/edttake``, owned by the daemons' user as ``/opt/sight/app`` is.

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Path
     - What
   * - ``/opt/edttake/src/interfaces/edt``
     - The grabber's source: only this folder of the private source the SCExAO team shared
   * - ``/opt/edttake/bin/hwacq-edttake``
     - What the daemon runs (``grabber.executable`` in ``sgwfs_nuvu.yaml``)
   * - ``/opt/edttake/bin/hwacq-edttake.source``
     - Checksums of the source it was built from

Once per host, with sudo:

.. code-block:: bash

   sudo install -d -o hespy -g sight-ops -m 2775 /opt/edttake

Then, from the workstation that holds the private source, copy its ``interfaces/edt``
folder and nothing else of it, into a folder only the daemons' user and ``sight-ops`` can
read:

.. code-block:: bash

   ssh sight-rtc install -d -m 2750 /opt/edttake/src /opt/edttake/src/interfaces
   rsync -rlt <private source>/interfaces/edt/ sight-rtc:/opt/edttake/src/interfaces/edt/

Build and install on the RTC, and again after every new copy of the source:

.. code-block:: bash

   /opt/sight/app/nuvu_build/install_edttake.sh

The script runs the source's own ``interfaces/edt/install.sh`` against the MILK the daemon
reads with (``/usr/local/milk``, no CUDA, so the stream is on the CPU), using the
ImageStreamIO headers installed with that library. It then checks that the executable finds
its libraries without ``LD_LIBRARY_PATH``, as it must under the unit, and installs it by
rename, so a running grabber is not disturbed. The unit's ``ProtectHome`` is why nothing
here lives in ``/home``.

.. important::

   The source as shared gets no frames from this camera: after its first prestarted images,
   its acquisition loop waits for images it never started, so every wait times out (serial
   bench, 2026-12-08). The copy on the RTC carries a small local change that keeps one ring
   buffer free and restarts as many images as each wait consumed; the original is kept beside
   it as ``edttake.c.orig_<sha256 prefix>``. A new copy of the source replaces the change, so
   re-apply it before running ``install_edttake.sh``, and check that
   ``hwacq-edttake.source`` names the patched source. The change stays on the RTC, like the
   rest of the source.

----

6. NuPixel (optional)
=====================

Nuvu's GUI, ``/opt/NuvuCameras/bin/nuPixel_legacy``, needs X client libraries
that a headless install lacks:

.. code-block:: bash

   sudo apt install libfontconfig1 libxkbcommon-x11-0 libx11-xcb1 libxcb-cursor0 \
     libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render0 \
     libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-xfixes0 libxcb-xkb1

Running it over ``ssh -X``, and its safety rules, are in ``NuPixel.rst``.

----

.. _section-nuvu-verify:

7. Verification
===============

Run with the camera off.

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Check
     - Expected
   * - ``uname -r``
     - ``7.0.0-38-realtime``
   * - ``cat /sys/module/edt_pci_pdv/srcversion``
     - ``38A1C0CA3BF007F52131B1A`` (patched)
   * - ``ldconfig -p | grep -E 'libnuvu|libpdv.so.6'``
     - both listed
   * - ``getent group nuvu-cameras``
     - includes ``hespy``
   * - ``sha256sum /opt/NuvuCameras/lib/libnuvu.so.4.12.0``
     - ``a8d24dc5...6242b8`` (as pinned in ``install_nuvu_sdk.sh``)
   * - ``~/nuvu_build/tools/serial_noise 0 5``, then channels 1 and 2
     - channels 0 and 2 silent; channel 1 noise
   * - ``~/nuvu_build/tools/cameras_enumeration``
     - "Found 0 camera(s)" in about 10 s, no hang
   * - ``./run.sh status.py``
     - "no camera found", exit 1, no traceback
   * - ``ldd /opt/edttake/bin/hwacq-edttake | grep ImageStreamIO``
     - ``/usr/local/milk/lib/libImageStreamIO.so``
   * - ``head -2`` of the newest ``~/.nuvu/Logs/nc_driver/ncLogFile_*``
     - ``NUVU CAMERAS SDK 4.12.0 LOG`` and ``--- EPISODE 1 ---`` (missing
       numbers mean ``libnuvu`` was loaded after ``libstdc++``)
   * - ``journalctl -k -b | grep -E 'BUG|WARNING'``
     - nothing

Phase 1b in ``testing.rst`` then runs the daemon with the camera off, before the first
powered steps.

----

8. Uninstall
============

.. code-block:: bash

   sudo ~/nuvu_build/uninstall_nuvu_sdk.sh    # refuses while a process has the SDK loaded

This removes ``/opt/NuvuCameras``, ``/etc/ld.so.conf.d/nuvu.conf`` and the
``nuvu-cameras`` group. The EDT patch stays; roll it back as in
:ref:`section-nuvu-edt-patch`.

----

9. Maintenance
==============

* **Kernel updates.** Keep the real-time kernel held during camera testing.
  Before any reboot after a kernel or driver update, check that ``dkms status``
  shows both nvidia and ``edt_pci_pdv`` installed for the new kernel and that
  ``/boot/initrd.img-<version>`` exists, then rerun section 7.
* **EDT updates** drop the patch (section 2).
* **SDK updates.** A new SDK needs new pinned hashes in ``install_nuvu_sdk.sh``
  and a full rerun of the camera-off checks and the test phases.
* **Driver and daemon updates** happen between test rounds only (section 4); the
  round then restarts from Phase 0.
