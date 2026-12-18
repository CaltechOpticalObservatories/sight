# SIGHT Software Design Overview

This page describes the SIGHT software design: the system it controls, the
operating sequence, the split between operations and real-time software, the
real-time loop, the device interfaces and the software layers. The linked pages
cover each part in detail.

## 1. System context

SIGHT is a laser guide star (LGS) adaptive optics relay for the Palomar
200-inch telescope. A pulsed 355 nm laser is projected onto the sky, and light
scattered back from a chosen altitude is measured by a wavefront sensor. The
real-time controller converts each wavefront sensor frame into deformable
mirror and tip/tilt commands. The operations software configures, sequences
and monitors the hardware around that loop.

```mermaid
flowchart LR
    L["UV laser<br/>355 nm pulses"] --> SKY["Sky<br/>backscatter"]
    SKY --> PC["Pockels cell<br/>range gate"]
    PC --> WFS["Wavefront sensor<br/>Nuvu HNü 128 camera"]
    WFS --> RTC["Real-time controller"]
    RTC --> DM["Deformable mirror<br/>BMC, 648 actuators"]
    RTC --> TT["Tip/tilt mirrors<br/>uplink and downlink"]
    DM --> SCI["Science instruments"]
    TT --> SCI

    class L,PC,WFS,DM,TT hw
    class RTC rt
    class SCI key
```

The software controls the following hardware:

- **The laser projector.** The UV laser, its pointing mirrors (P2), a fast
  uplink steering mirror, a focus stage, a safety shutter, and the laser cooling
  system.
- **The range gate.** A Pockels cell, timed by a delay generator from the laser
  trigger, so the wavefront sensor sees only light from the chosen altitude.
- **The wavefront sensor.** A Nuvu HNü 128 camera with at least 20 × 20
  samples across the pupil, read at up to 1.8 kHz.
- **The correctors.** A Boston Micromachines 648-actuator deformable mirror
  (DM), and two fast tip/tilt mirrors: one on the laser uplink and one inside
  the instrument.
- **Support devices.** An exposure-monitor CCD and filter wheel, the
  deployment mechanism (BYM) that moves the relay into and out of the beam, a
  calibration source, and network power switches.

## 2. Operating sequence

The requirements call for unattended operation through the night, with manual
operator control available at any point. The sequencer implements the
following states.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Startup: before sunset
    Startup --> Ready: power on, devices checked
    Ready --> Acquire: telescope finishes slew
    Acquire --> Correcting: laser found, loop closed
    Correcting --> Paused: satellite window
    Paused --> Acquire: window passed
    Correcting --> Acquire: lock lost
    Correcting --> Ready: telescope moves to next target
    Ready --> Shutdown: sunrise
    Shutdown --> [*]
```

| State | Software actions |
|---|---|
| Startup | Sequencer switches power on through the power daemon (`sg.power`), checks each device daemon's status, deploys the relay through the BYM daemon. |
| Ready | Sequencer waits for the end-of-slew signal from the TCS. |
| Acquire | Sequencer points the laser and confirms the LGS on the wavefront sensor, then commands the RTC to close the loop. |
| Correcting | RTC runs the loop at up to 1.8 kHz; the sequencer monitors loop status and lock. |
| Paused | Safety logic closes the shutter for a satellite-avoidance window; the sequencer reacquires when it ends. |
| Shutdown | Sequencer opens the loop, makes the laser safe, retracts the relay and switches power off. |

## 3. Software domains

As in STRATA, the software is split into two domains that meet at a defined
interface.

```mermaid
flowchart LR
    subgraph OPS["Operations: seconds to hours"]
        direction TB
        SEQ["Sequencer<br/>runs the night"]
        GUI["Operator GUI"]
        SAFE["Laser safety"]
        DEVS["Device control<br/>laser, stages, power"]
    end
    subgraph RT["Real-time control: every 0.56 ms"]
        direction TB
        LOOP["Correction loop<br/>camera to mirrors"]
    end
    OPS <-->|"commands, settings,<br/>status, telemetry"| RT

    class OPS,SEQ,GUI,SAFE,DEVS obs
    class RT,LOOP rt
```

|                   | Operations                                                     | Real-time control                              |
|-------------------|----------------------------------------------------------------|------------------------------------------------|
| Main role         | Configure, sequence, monitor, keep the laser safe              | Run the correction loop                        |
| SIGHT examples    | Laser control, motion stages, power switching, automation, GUI | WFS pixels to DM and tip/tilt commands         |
| Main requirement  | Reliability, safety, maintainability by postdocs and students  | 1.8 kHz with less than one frame of latency    |
| Typical timescale | Milliseconds to hours                                          | About 0.56 ms per cycle                        |

Operations software is covered in {doc}`../ao-stack/index` and
{doc}`../drivers/index`. The real-time loop is covered in {doc}`../rtc/index`.

## 4. Real-time loop cycle

In the Correcting state the loop runs at 1.8 kHz. Each cycle must complete in
less than one frame, about 556 µs, from camera readout to mirror movement.

```mermaid
sequenceDiagram
    participant CAM as WFS camera
    participant FG as Frame grabber
    participant RTC as RTC software
    participant DM as Deformable mirror
    participant GAL as Galil card
    participant TT as Tip/tilt mirrors
    CAM->>FG: frame over Camera Link
    FG->>RTC: frame copied into memory
    Note over RTC: measure spot positions (slopes)
    Note over RTC: convert slopes to mirror shape
    Note over RTC: apply control law
    RTC->>DM: 648 actuator commands, over fiber
    RTC->>GAL: tip/tilt command
    GAL->>TT: analog X/Y, one cable split to uplink and downlink
```

The RTC stages pass data through ImageStreamIO shared-memory streams managed
by CACAO, so each stage can be replaced or monitored independently.

## 5. Device interfaces

Most of the operations software is device control. Real-time devices connect
through PCIe cards in the control computer; slow devices use USB, serial,
Ethernet, or power switching only.

```mermaid
flowchart LR
    PC["Control / RTC computer"]
    subgraph PCIE["PCIe cards: fast"]
        EDT["EDT frame grabber<br/>Nuvu camera"]
        BMC["BMC card<br/>deformable mirror"]
        GAL["Galil card<br/>uplink + downlink tip/tilt,<br/>deployment mechanism"]
    end
    subgraph SLOW["USB and serial: slow"]
        USB["iKon CCD, filter wheel,<br/>JDSU laser box"]
        SER["ESP301 controllers<br/>P2, laser focus, Wozzle"]
    end
    subgraph NET["Ethernet"]
        NPS["Network power switches"]
        TCS["Palomar TCS / OCS"]
    end
    subgraph TBD["Path not yet defined"]
        GAP["Safety shutter, lid,<br/>kill switch, laser cooling"]
    end
    PC --- PCIE
    PC --- SLOW
    PC --- NET
    PC -.- TBD

    class PC key
    class EDT,BMC,GAL,USB,SER,NPS hw
    class TCS obs
    class GAP alert
```

{doc}`../hardware/index` lists every device and how it connects, and
{doc}`../network/index` shows the cabling in detail. Drivers for the devices
with no defined path, mostly safety-related, cannot be written until those
paths are defined.

## 6. Software layers

Each device has a thin open driver around the vendor library and a single
daemon that owns it. The sequencer and GUI talk only to daemons, never to
hardware, so any device can be replaced by a simulator for testing.

```mermaid
flowchart TB
    subgraph TOP["Operator and automation"]
        direction LR
        GUI["Operator GUI"]
        SEQ["Sequencer"]
        TEL["Telemetry and logs"]
    end
    subgraph MID["One daemon per device"]
        direction LR
        D1["Laser daemon"]
        D2["Stage daemons"]
        D3["Power daemon"]
        D4["RTC control"]
    end
    subgraph LOW["Drivers"]
        direction LR
        W["Open wrappers around<br/>vendor libraries"]
    end
    HW["Hardware"]
    TOP --> MID --> LOW --> HW

    class GUI,SEQ obs
    class TEL sup
    class D1,D2,D3 obs
    class D4 rt
    class W ifc
    class HW hw
```

## 7. Relation to STRATA

SIGHT adopts three STRATA principles:

- **Separate domains.** Operations and real-time control are separate, and
  they meet at a defined interface.
- **Shared memory inside the loop.** The loop stages exchange data through
  ImageStreamIO shared-memory streams, managed by CACAO.
- **Small core, reusable components.** Device drivers, telemetry, and
  calibration are separate components assembled through configuration.

SIGHT differs from STRATA in architecture. The control budget draft proposes a
single computer that interfaces to the hardware, runs the real-time controller,
and runs the automation. STRATA instead places a separate,
observatory-maintained interface node between the two domains.

```mermaid
flowchart LR
    TCS["Palomar TCS / OCS"] <-->|"ICD (to be written)"| OPS["SIGHT operations<br/>sequencer, device daemons, safety"]
    OPS <-->|"shared memory<br/>and commands"| LOOP["SIGHT real-time loop<br/>CACAO"]
    OPS --> DEV["Slow devices"]
    LOOP --> FAST["WFS camera, DM,<br/>fast tip/tilt"]

    class TCS obs
    class OPS ifc
    class LOOP rt
    class DEV,FAST hw
```

```{warning}
**Unresolved.** Whether SIGHT keeps everything on one computer or splits off an
interface node, and which observatory messaging system SIGHT uses to talk to the
Palomar TCS/OCS, are open.
```

## Detailed pages

- {doc}`../requirements/index` lists the L2 requirements that apply to software
  and software-facing electronics.
- {doc}`../hardware/index` describes each device and its connection.
- {doc}`../network/index` shows the network, real-time, and slow-control
  connections.
- {doc}`../ao-stack/index` covers sequencing, automation, safety, and telemetry.
- {doc}`../drivers/index` is the device driver plan.
- {doc}`../rtc/index` covers the real-time loop on CACAO.
