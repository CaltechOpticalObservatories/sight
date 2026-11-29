# Operations Software

The operations software configures SIGHT, sequences it with the telescope,
controls the slower devices, keeps the laser safe, and reports status. This page
describes its structure. The device-level plan is in {doc}`../drivers/index`.

## Structure

The operations software has four layers, plus a safety function that runs
alongside them.

```mermaid
flowchart TB
    UI["Operator GUI and web status page<br/>RID 34-36 (Control interfaces)"]
    SEQ["Sequencer and automation<br/>RID 29-31 (Automation), 33-36, 64-68"]
    DAEM["Device daemons<br/>one per device"]
    DRV["Drivers and vendor libraries"]
    HW["Hardware"]
    SAFE["Safety supervisor<br/>laser, satellite avoidance, kill switch"]
    TEL["Telemetry and logging<br/>RID 40, 45, 52"]
    TCS["Palomar TCS / OCS"]

    UI --> SEQ
    TCS <--> SEQ
    SEQ --> DAEM
    DAEM --> DRV --> HW
    SAFE --> DAEM
    DAEM --> TEL
    SEQ --> TEL

    class UI,SEQ,DAEM obs
    class DRV,HW hw
    class SAFE sup
    class TEL ifc
    class TCS key
```

- **Device daemons.** Each device is owned by one long-running process. Only
  that process talks to the device, and every other part of the software goes
  through it. Each daemon reports the device status that RID 49 requires.
- **Sequencer.** This layer runs the observing sequence: startup, acquisition,
  closed loop, satellite pauses, reacquisition, and shutdown. Operators can
  override it manually (RID 35, 36, and 32 in Control interfaces).
- **Safety supervisor.** This layer enforces laser safety. It acts even when
  automation is stopped. Per RID 65, the kill switch stops automatic operations
  but must not stop the laser from shutting down on a satellite conflict.
- **Telemetry.** Status goes out at 1 Hz by default, and every frame on request
  (RID 52), over TCP/IP to other systems (RID 45).

## Observing sequence

The automation requirements describe a nightly cycle.

```mermaid
stateDiagram-v2
    [*] --> Off
    Off --> Startup: set time before sunset (RID 66)
    Startup --> Ready: laser cooling stable
    Ready --> Acquiring: end of telescope slew
    Acquiring --> ClosedLoop: first correction applied
    ClosedLoop --> Acquiring: lock lost, retry
    ClosedLoop --> SatellitePause: conflict window starts
    SatellitePause --> Acquiring: window passed
    ClosedLoop --> Ready: telescope moves to new target
    Ready --> Shutdown: sunrise (RID 67)
    Shutdown --> Off
```

Automation parameters, such as the startup lead time, are read from a
configuration file (RID 68).

```{warning}
**Unresolved.** The acquisition time target is inconsistent. One requirement
gives a mean under 10 s, another a median of 20 s with a 10 s goal. The sequence
design needs one number.
```

## Safety

Laser safety spans software and hardware. These elements are known:

- the JDSU laser control box, controlled over RS-232,
- the safety shutter and its NM Laser CX4000B controller,
- the laser safety lid and periscope cover,
- the satellite-avoidance input that pauses propagation (RID 30 in Automation,
  RID 63),
- the kill switch (RID 65),
- laser cooling monitoring with the ability to intervene (RID 50).

```{warning}
**Unresolved.** The safety shutter, lid, kill switch, and cooling system have no
defined connection to any computer. The proposed watchdog computer may be the
right owner for the safety functions, but its role is not defined. Each of these
also needs an agreed fail-safe state.
```

The DM also needs protection. The BMC DM must not be driven at high humidity
(below 30% is required), so the DM daemon should refuse to enable high voltage
without a valid humidity reading. The parts list now has a humidity sensor
inside the instrument as a placeholder; its model and wiring are open.

## Power control

The software powers devices on and off through WTI network power switches
(RID 47). This supports automatic startup and shutdown, and it helps meet the
limits on heat dissipated in the baffle tube and the dome (RID 23, 24) by keeping
idle devices off. Only four outlets are assigned so far. See
{doc}`../network/index`.

## Connecting to the observatory

STRATA's approach is for the AO operations software to use the observatory's own
messaging system directly, not a private protocol with a translation layer.
SIGHT should follow the same principle with the Palomar TCS/OCS. The relevant
requirements are the end-of-slew trigger (RID 29 in Automation), loop control
from the telescope system (RID 33 in Control interfaces), and adherence to agreed
ICDs (RID 17).

```{warning}
**Unresolved.** The SIGHT–TCS/OCS ICD has not been written. It must define the
messaging system, the end-of-slew and target-change signals, the loop
open/close commands, and the status SIGHT publishes.
```

## User interfaces

Two interfaces are required:

- a web page reporting instrument and AO status (RID 34 in Control interfaces),
- an operator GUI, possibly with standard and engineering layers (RID 35 in
  Control interfaces).

Both should be clients of the daemons and the sequencer, never talking to
hardware directly.
