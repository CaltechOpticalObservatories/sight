# Real-Time Controller

The real-time controller (RTC) turns LGS wavefront sensor frames into DM and
tip/tilt commands. Following STRATA, it is built on CACAO, with stages exchanging
data through ImageStreamIO shared-memory streams.

## Loop path

```mermaid
flowchart LR
    CAM["Nuvu HNü 128<br/>1.8 kHz"] -->|"Camera Link"| FG["EDT VisionLink F1<br/>PCIe"]
    FG --> PIX["Pixel processing<br/>calibration, slopes"]
    PIX --> REC["Reconstruction<br/>matrix-vector multiply"]
    REC --> CTL["Control law<br/>integrator, offsets"]
    CTL --> DMC["BMC controller card<br/>PCIe, SFP fiber"]
    DMC --> DM["BMC DM driver<br/>and 648-actuator DM"]
    CTL --> GAL["Galil controller<br/>PCIe, analog X/Y"]
    GAL -->|"one cable, split"| SPLIT((" "))
    SPLIT -->|"uplink"| LFSM["Newport FSM driver<br/>and laser uplink FSM"]
    SPLIT -->|"downlink"| OIM["OIM FSM controller<br/>and OIM FSM"]

    class CAM,FG,DMC,DM,GAL,LFSM,OIM hw
    class PIX,REC,CTL rt
```

The loop path is fully defined, and the hardware for it is in hand:

| Stage        | Hardware                         | Software interface                   |
|--------------|----------------------------------|--------------------------------------|
| Camera       | Nuvu HNü 128                     | Camera Link serial for configuration |
| Frame grabber| EDT VisionLink F1 (in hand)      | EDT PDV driver and library           |
| DM link      | BMC controller PCIe card with SFP fiber (in hand) | BMC DM SDK               |
| DM           | BMC 648-actuator DM and driver   | Via the BMC SDK                      |
| Tip/tilt     | Galil controller PCIe card; one cable, split to the uplink and downlink tip/tilt mirrors | Galil gclib |

The control budget draft suggests reusing the MagAO-X and Robo-AO camera code,
which already works with EDT frame grabbers.

## Timing budget

RID 62 requires the loop to run at the camera's maximum rate of 1.8 kHz with less
than one frame of latency from camera readout to DM movement.

| Quantity                          | Value                     |
|-----------------------------------|---------------------------|
| Frame period at 1.8 kHz           | about 556 µs              |
| Latency budget (less than 1 frame)| under about 556 µs, readout to DM motion |
| Slope vector (20 × 20 subapertures)| at most 800 values       |
| DM actuators                      | 648                       |
| Reconstructor matrix              | about 648 × 800, about 2.1 MB in single precision |
| Multiply-adds per frame           | about 0.52 million        |
| Multiply-adds per second          | about 0.93 billion        |

```{warning}
**Draft.** These figures are an estimate from the requirements, not a
measurement. The slope count is an upper bound, since illuminated subapertures
in a circular pupil with a central obstruction number fewer than 400.
```

The main matrix is small. At about 2 MB it fits in CPU cache, and about one
billion multiply-adds per second is well within reach of a few dedicated CPU
cores. A CPU pipeline is therefore a realistic baseline for a standard
integrator. GPUs, which the control budget draft includes, become important for
predictive control and other research algorithms (RID 56). In STRATA's terms,
the CPU, GPU, or hybrid choice remains a trade study, but SIGHT's size leans
toward the CPU pipeline for first light.

Most of the latency budget is likely to go to fixed costs rather than
computation: camera readout, transfer over Camera Link, DMA into memory,
transmission over the fiber link, and DM settling. These should be measured
early with the hardware in hand.

## Computer layout

The control budget draft asks for at least two CPUs with 20 or more cores, so
that real-time processes can run on shielded cores. A starting allocation:

- one shielded core each for frame acquisition, pixel processing,
  reconstruction and control, and DM output,
- remaining cores for device daemons, the sequencer, telemetry, and the GUI
  backend.

The PCIe slots must hold the EDT frame grabber, the BMC controller card, the
Galil controller, any GPUs, and a second frame grabber for a future NGS camera
(RID 37 in Other).

## Streams

A first draft of the ImageStreamIO streams:

| Stream           | Producer             | Consumer               | Content                    |
|------------------|----------------------|------------------------|----------------------------|
| `sight_wfs_raw`  | Frame acquisition    | Pixel processing       | Raw WFS frames             |
| `sight_wfs_slopes` | Pixel processing   | Reconstruction         | Slope vector               |
| `sight_refslopes`| Calibration          | Pixel processing       | Reference slopes (RID 59)  |
| `sight_ncpa`     | Calibration          | Control                | Non-common-path offsets (RID 60) |
| `sight_dm_cmd`   | Control              | DM output              | 648 actuator commands      |
| `sight_tt_cmd`   | Control              | Galil output           | Tip/tilt commands (RID 55) |
| `sight_focus`    | Pixel processing     | Sequencer              | Focus measurement (RID 61) |

```{warning}
**Draft.** Stream names and contents are placeholders to be settled when CACAO is
configured.
```

## Tip/tilt

RID 39 and RID 55 require fast tip/tilt correction from the LGS signal. The
Galil controller card in the RTC computer drives both tip/tilt mirrors in the
loop, over one cable that splits to the two mirror drivers:

- **Uplink:** the laser uplink FSM in the laser projector, through its Newport
  FSM driver (in hand). It steers the outgoing laser beam.
- **Downlink:** the OIM steering mirror inside the instrument, through the OIM
  FSM controller (DB25 at the controller end). It corrects tip/tilt on the
  light passing through SIGHT.

The control law writes one tip/tilt command stream (`sight_tt_cmd`), and the
Galil output stage turns it into analog X/Y voltages for both mirrors.

```{warning}
**Unresolved.** Both mirrors are in the fast loop through the Galil, so the
Galil's analog update rate and latency must be checked against the 1.8 kHz loop.
```

## Telemetry and calibration

The RTC must provide:

- diagnostic telemetry for tuning (RID 58),
- logging of all DM and WFS states (RID 40),
- 1 Hz telemetry by default, with every-frame capture on request (RID 52),
- reference-slope measurement (RID 59),
- non-common-path offsets (RID 60),
- focus measurement for the WFS stage or laser focus (RID 61).

Telemetry must leave the loop without affecting its timing. That is the same
requirement STRATA places on its interface node.

## Build note

The RTC computer (`hesperus`) is built and commissioned following
{doc}`../rtc_build`: hardware assembly, the real-time OS, the GPU software
stack and the device drivers, each verified before the next layer is started.

