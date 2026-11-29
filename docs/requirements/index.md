# Software Requirements

This page lists the SIGHT L2 requirements that apply to software or to the
electronics software has to control: 54 of the L2 requirements in
total. Each one names the hardware or interface it touches, so it can be traced
to the device pages in {doc}`../hardware/index`.

A requirement is included if the L2 list tags it as software or electrical, if it
sits in the AO Software System sections, or if meeting it requires software to
command or read hardware. The last group is a judgment call and is open for
review.

```{warning}
**Draft.** The L2 list reuses RIDs 29–37 in the Automation, Control interfaces
and Other sections. Until it is renumbered, those RIDs are shown here with the
section name, for example "29 (Automation)".
```

| Type | Count |
|---|---|
| Software | 19 |
| SW + electronics | 31 |
| SW (RTC sizing) | 1 |
| Electrical constraint | 3 |

## Software

Pure software requirements: sequencing, automation, user interfaces, telemetry, and the reconstructor.

| RID | Section | Requirement | Hardware / interfaces | Review note |
|---|---|---|---|---|
| 33 | Instrument-level | LGS mode shall include automated laser acquisition and closing of the corrective loop during science observations | Full LGS chain |  |
| 34 | Instrument-level | LGS automated acqusition and locking sequence shall on average complete acquisition in less than 10 seconds. This is measured as the average time from end-of-slew to the application of the first corrective AO signal to the SIGHT DM for 50 random pointings | Full LGS chain + TCS interface | Conflicts with RID 64 (mean <10 s vs median 20 s). |
| 35 | Instrument-level | LGS mode to offer a manual acquisitionoverride in case of issues | Operator GUI |  |
| 36 | Instrument-level | LGS mode to be operable in a manual mode for non-standard observations | Operator GUI |  |
| 40 | Instrument-level | LGS control capable of logging all DM and WFS states | DM, WFS, telemetry storage |  |
| 45 | Instrument-level | The software shall output a telemetry stream that other software systems can connect to over TCP/IP that includes information about the state of SIGHT and its operational status | Network / TCP-IP telemetry server |  |
| 52 | AOSS - General | The AOSS shall provide telemetry in both LGS and NGS mode. This will operate at 1Hz in standard operation, and can be switched to gather every frame of telemetry data by the user. | Telemetry storage (disks), network |  |
| 56 | AOSS - General | The AOSS shall enable future wavefront control developments by offering a modular architecture that provides the platform for numerous wavefront control loops to communicate efficiently. | - |  |
| 57 | AOSS - General | The AOSS software shall be open source and maintainable by non-professionals (postdocs and students). | - | Vendor SDKs (Andor, Nuvu, BMC) are closed; needs thin open wrappers. |
| 58 | LGS Reconstructor | The Reconstructor shall offer diagnostic telemetry to support optimal tuning of loops at commissioning and thereafter | - |  |
| 59 | LGS Reconstructor | The Reconstructor shall be able to measure reference slopes from the LGS WFS images as needed to drive the loop to the correct convergence point. | - |  |
| 60 | LGS Reconstructor | The Reconstructor will enable offsetting to compensate for static non-common path errors between the WFSs and the science ports. | - |  |
| 64 | LGS mode | LGS automated acquisition and locking sequence shall complete the acquisition with a median 20 seconds, and with a goal of 10 seconds. | Full LGS chain | Conflicts with RID 34. |
| 68 | Automation of operation | Configuration of the automation parameters will be available through a configuration file | - |  |
| 31 (Automation) | Automation of operation | If SIGHT detects that laser lock has been lost, it shall attempt to reacquire the laser until it is successful or the observation sequence ends. | - | Duplicate RID 31. |
| 32 (Control interfaces) | Control interfaces | SIGHT shall allow manual operation of the laser acquisition sequence. This will NOT override the automated laser satellite avoidance system. | - | Duplicate RID 32. |
| 34 (Control interfaces) | Control interfaces | A web interface shall be available that will report the status of the SIGHT instrument, including operation of the AOSS | Web server | Duplicate RID 34. |
| 35 (Control interfaces) | Control interfaces | A GUI interface shall be provided that will allow operation of the SIGHT instrument. This may be in two layers, one for “standard” observing and one for engineering, or the engineering layer may be a lower level setup. | GUI | Duplicate RID 35. |
| 36 (Control interfaces) | Control interfaces | The AOSS will provide the current loop status and loop settings to the operator; in NGS mode it will allow the operator to adjust settings if necessary. | GUI | Duplicate RID 36. |

## SW + electronics

Requirements that software meets by controlling or reading specific hardware. These set the driver work.

| RID | Section | Requirement | Hardware / interfaces | Review note |
|---|---|---|---|---|
| 12 | Instrument-level | SIGHT shall provide for lab testing an internal calibration source that can be used to test/align WFS's off-sky and feed light to the science instruments. | Calibration light source + its electronics (power/on-off control) | Light source make/model and control method unknown. |
| 14 | Instrument-level | Optical relay shall be deployable so it can be bypassed. Optical relay must return to its position to within +- 25 microns laterally (e.g. orthogonal to the telescope axis). | BYM linear actuator, encoder, limit switch; Galil controller |  |
| 15 | Instrument-level | Optical relay shall be deployable so it can be bypassed. For LGS operations, the SIGHT optical relay must return to its position to within +- 100 microns (+- 50 micron goal) axially (e.g. along the telescope axis.) | BYM encoder (position knowledge); Galil | Notes suggest this may become a knowledge requirement, i.e. encoder readout + logging. |
| 17 | Instrument-level | SIGHT shall adhere to agreed upon ICDs. | All external interfaces (TCS/OCS, network, power) | ICDs not yet written (source note: 'Need these!'). |
| 21 | Instrument-level | Laser projector shall be able to point the LGS anywhere within a 40" diameter field of regard (60" goal) centered on the SIGHT LGS WFS axis. | P2 axis 1 & 2 (Newport TRA6CC) via ESP301 | Pointing range drives P2 travel/command limits. |
| 37 | Instrument-level | LGS focus to be adjustable (either move the laser on-sky or refocus optics) | Laser focus stage (Newport MFA) and/or WFS focus stage |  |
| 38 | Instrument-level | LGS mode to comply with laser safety standards and regulations of propogating lasers into the atmosphere. | Laser control box, safety shutter (CX4000B), safety lid | Overlaps RID 63. |
| 39 | Instrument-level | The LGS mode shall exploit the WFS camera and LPS TTM to correct for fast TT in the WFS signal | Nuvu WFS camera + laser uplink FSM (LPS TTM) | Uplink FSM is driven from the Galil card, which also drives the downlink (OIM) tip/tilt; check the Galil rate against 1.8 kHz. |
| 41 | Instrument-level | The software shall control the deployment of the SIGHT instrument into the P200 beam and constantly report the position of the instrument. | BYM actuator, encoder, limit switches; Galil |  |
| 42 | Instrument-level | The software shall control the LGS focus motor to keep the LGS in focus on sky | Laser focus stage motor (Newport MFA) via ESP301 |  |
| 43 | Instrument-level | The software shall support full control of the BMC 648 DM and tip-tilt mirror(s) | BMC 648 DM + DM driver + PCIe fiber card; OIM FSM; laser FSM; Wozzle TTM | OIM FSM and laser FSM are driven from the Galil card over one split cable; Wozzle TTM via ESP301. |
| 44 | Instrument-level | The software shall control the Exposure Monitor CCD camera | Andor iKon-L 936 (USB) + filter wheel (USB) |  |
| 46 | Instrument-level | The software shall be able to control the delay generator | Highland Technology T564 delay generator |  |
| 47 | Instrument-level | The software shall be able to control the power of the system through the WTI NPS units | WTI network power switch(es) | NPS outlet map is incomplete. |
| 48 | Instrument-level | The software shall control the operation of the UV laser | JDSU laser control box (RS-232), shutter, lid |  |
| 49 | Instrument-level | The software shall monitor the state of all hardware elements that are able to report their status | Every device with a status interface |  |
| 50 | Instrument-level | The software shall monitor the laser cooling system and be able to intervene if a cooling failure or state endangers the laser | ThermoCube chiller, chiller panels, CN243 heater controller | No data path from cooling system to computer in cable list. |
| 51 | AOSS - General | The AOSS shall be able to receive a pixel stream from either the NGS or LGS detectors and support both modes of operation (implementing LGS and not precluding NGS) | Nuvu (LGS); future OCAM2k (NGS); CameraLink frame grabber |  |
| 53 | AOSS - General | The AOSS will take images from the Nuvu LGS WFS camera and supply them to the Reconstructor on a continuing basis at the maximum frame rate of the camera (1.8kHz). | Nuvu HNü 128 -> CameraLink frame grabber | 1.8 kHz frame rate; grabber is EDT VisionLink F1 (in hand); confirm PoCL and cable length. |
| 54 | AOSS - General | The AOSS will send commands to the full DM after the Reconstructor calculates the new positions based on LGS WFS images | BMC DM driver via PCIe SFP fiber card |  |
| 55 | AOSS - General | The AOSS will send commands to the LGS fast tip/tilt mirror to adjust LGS on sky position based on positions calculated by the Reconstructor. | Laser uplink FSM and OIM FSM, both via the Galil card |  |
| 61 | LGS Reconstructor | The LGS Reconstructor shall support measurements of focus to adjust the LGS wavefront sensor stage/laser focus in LGS AO mode | WFS focus stage / laser focus stage |  |
| 62 | LGS Reconstructor | The LGS Reconstructor should be able to operate at the maximum frame rate of the Nuvu camera (1.8kHz) with < 1 frame latency in the entire control loop (from camera read to DM movement). | Camera -> frame grabber -> CPU/GPU -> DM link | Drives frame grabber, DM link, CPU shielding, GPU choice. |
| 63 | LGS mode | LGS mode shall comply with Joint Space Operations Command laser safety standards and regulations for propagating lasers into the atmosphere. | Laser, shutter, satellite-avoidance input | Confirm current authority/process (JSpOC functions were reorganized; laser deconfliction now runs through the Laser Clearinghouse). |
| 65 | Automation of operation | SIGHT shall have a “kill switch” signal that will stop all automatic operations. This switch will NOT stop the laser system from automatically shutting down if it sees a satellite conflict. | Kill-switch signal path (hardware?) | Physical switch or software flag? |
| 66 | Automation of operation | SIGHT shall automatically start itself at a set time before nightly operations (nominally half an hour before sunset), to give enough time for the laser cooling system to stabilize | NPS, chiller, scheduler |  |
| 67 | Automation of operation | SIGHT shall shut itself down at the end of nightly operations (nominally at sunrise) | NPS, chiller, scheduler |  |
| 29 (Automation) | Automation of operation | SIGHT shall automatically start its acquisition and observing sequence at the end of the telescope slew, and shall remain active until the telescope is moved to another target | TCS/OCS interface (end-of-slew signal) | Duplicate RID 29. |
| 30 (Automation) | Automation of operation | When using the LGS, SIGHT shall automatically halt laser propagation when a satellite conflict window is encountered, and then restart operations when the window has passed. | Laser safety shutter, satellite window feed | Duplicate RID 30. |
| 33 (Control interfaces) | Control interfaces | The AOSS shall accept manual control from an operator or the telescope system to open or close the loop as needed. | TCS/OCS interface | Duplicate RID 33. |
| 37 (Other) | Other | SIGHT LGS operations shall not preclude future NGS mode operations as an upgrade path | Second frame grabber + PCIe slot for NGS camera (OCAM2k in draft); F1 in hand serves the Nuvu | Duplicate RID 37. |

## SW (RTC sizing)

Requirements that set the size of the real-time computation.

| RID | Section | Requirement | Hardware / interfaces | Review note |
|---|---|---|---|---|
| 28 | Instrument-level | LGS WFS shall have a minimum spatial sampling 20 x 20 samples across the LGS pupil. | LGS WFS camera / reconstructor | 20x20 subapertures sets slope-vector and matrix size. |

## Electrical constraint

Requirements on the electronics that software helps meet, for example through power sequencing.

| RID | Section | Requirement | Hardware / interfaces | Review note |
|---|---|---|---|---|
| 23 | Instrument-level | The optical relay and WFS's shall dissipate ≤ (20?) W of total power into the Cass baffle tube. Any heat source above this requirement shall be properly insulated and the heat coupled either directly to the instrument glycol system or via an air duct to an air to glycol heat exchanger. | Everything powered inside the baffle tube (Nuvu, iKon, Pcell driver, FSM, DM) | Value is '(20?) W' - TBD. Power-on policy (via NPS) is one lever for meeting it. |
| 24 | Instrument-level | The electronics rack for SIGHT shall disspate < 50W of heat into the dome. Heat is to be effectively extracted from the insulated rack with the instrument glycol system or via an air duct to an air to a glycol/glycol heat exchanger. | Electronics rack: control computer, drivers, PSUs | Control computer alone is listed at 500-700 W. |
| 31 | Instrument-level | LGS to provide this performance over a temperature range of 15C (-5C to 10C in the dome). | All electronics in the dome | -5 C lower bound is below several parts' minimum operating temp. |
