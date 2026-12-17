# Starting and Stopping SIGHT

The checks to run before the first device session of the day, and how to leave hesperus at
the end of it. Nothing on this page powers or moves a device. For logging in and the
`sight` and `libby` commands, see {doc}`quickstart`; for a camera session, see
[Using the camera](nuvu.md#using-the-camera); for a mirror session, see
[Start of day](bmc.md#start-of-day).

```mermaid
flowchart LR
    LOGIN["Log in as hespy"]
    HOST["hesperus ready?<br/>kernel, EDT, /milk/shm, PDU"]
    DAEM["Daemons running?<br/>sight status"]
    WORK["Device sessions"]
    END["End of day<br/>devices safe, outlets off"]

    LOGIN --> HOST --> DAEM --> WORK --> END

    class LOGIN,WORK ifc
    class HOST,DAEM,END obs
```

## Before the first session

1. **Check who else is working.** Every device has one owner at a time.

   ```bash
   who
   ```

2. **Check the host and your account.** `sight doctor` names anything missing and its fix.

   ```bash
   sight doctor
   ```

   Two `FAIL` lines for `SIGHT_NPS1_PASSWORD` and `SIGHT_NPS_USERNAME` are expected until
   the power daemon is set up for the bench PDU (see {doc}`power`); they do not affect the
   camera. Any other `FAIL`: tell the software team before powering anything.

3. **Check hesperus is ready for the camera.** Each line shows what you should see.

   ```bash
   uname -r                         # ends in -realtime
   cat /sys/module/edt_pci_pdv/srcversion   # 38A1C0CA3BF007F52131B1A, the patched EDT driver
   df -h /milk/shm                  # Filesystem tmpfs
   ping -c 1 192.168.1.11           # the bench PDU answers
   ```

   If the kernel is not `-realtime` or the EDT driver is missing or reads differently,
   **do not power the camera**: hesperus booted the wrong kernel or driver. Tell the
   software team.

4. **Check the daemons run and the broker answers.**

   ```bash
   sight status                     # sgwfs_nuvu and sgdm_bmc: active
   libby list sgwfs.%               # sgwfs.nuvu: the broker and the camera daemon answer
   libby show sgdm.bmc.status       # zeroed: the mirror daemon holds the mirror at 0 V
   ```

   If `sgwfs_nuvu` is `inactive`, start it and check it answers (with the camera off it
   reports not connected):

   ```bash
   sight start sgwfs_nuvu
   libby show sgwfs.nuvu.isconnected    # False
   ```

   If `sgdm_bmc` is `inactive`, start it. It connects to the mirror's card and sends
   nothing:

   ```bash
   sight start sgdm_bmc
   libby show sgdm.bmc.status       # zeroed
   ```

   If the mirror's `status` reads anything but `zeroed`, follow
   [Check the daemon](bmc.md#check-the-daemon) before anyone works on the mirror.

5. **Note the deployed version** for your log, so results can be matched to the code:

   ```bash
   git -C /opt/sight/app log --oneline -1
   ```

## At the end of the day

Leave every device safe, and read each state back rather than assuming it:

| Device | Leave it |
|---|---|
| Camera | `libby show sgwfs.nuvu.isconnected` reads `False`, and outlet 5 reads off (see [Power](nuvu.md#power)) |
| Light sources and lasers | Bench PDU outlets 1, 2, 4, 9 and 14 read off |
| Mirror | `zero 1`, as {doc}`bmc` describes |

Leave the daemons running unless the software team asks otherwise: a running daemon with
its device off is the normal idle state. Tell the next person what you left and how.

## After a reboot

Daemons enabled at boot (`sight status`, BOOT column) start by themselves; the camera stays
off. Run [Before the first session](#before-the-first-session) again before any powered
work: a reboot is when the wrong kernel or a missing EDT driver shows up.
