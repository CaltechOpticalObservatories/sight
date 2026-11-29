# Hardware and Interfaces

This page describes every SIGHT device that software controls or reads, and how
each one reaches the control computer. Driver plans are in
{doc}`../drivers/index`, and the connections are drawn on {doc}`../network/index`.

The **host link** status says how much of the path from the device to a computer
is known:

- **Defined:** every segment of the path is known.
- **Partial:** some segments are known, but the computer end or the controller
  choice is still open.
- **Missing:** no path to a computer has been defined.
- **Future:** the device is outside the current scope or not built yet.

```{warning}
**Draft.** Protocol and SDK entries are starting points based on each vendor's
product family. Check them against the exact units in hand before writing drivers.
```

## Summary

| Subsystem | Device | Make / model | Host interface | Host link |
|---|---|---|---|---|
| ODWFS | LGS wavefront sensor camera | Nuvu HNü 128 (EMCCD) | PCIe CameraLink frame grabber: EDT VisionLink F1 (in hand) | Defined |
| EMON | Exposure monitor CCD | Andor iKon-L 936 | USB 2.0 | Partial |
| EMON | Filter wheel | Unknown (152.5 mm dia, 5 V 120 mA) | USB | Partial |
| INST | Deformable mirror | Boston Micromachines 648-actuator (kilo-DM class) | BMC controller PCIe card with SFP fiber link to DM driver (in hand) | Defined |
| INST | Fast steering mirror (instrument) | Optics in Motion OIM100-series | Galil controller (PCIe, in RTC computer) -> one cable, split -> OIM FSM controller command connector (DB25, +/-10 V X/Y in, position out) | Defined |
| ODWFS | Wozzle tip/tilt mirror (2 axes) | Newport TRA6CC actuators x2 | ESP301 host port (USB / RS-232 - verify); not in cable list | Partial |
| ODWFS-PC | Pockels cell + driver | EKSMA DPS/DPD driver; HV-200/400 HV supply; Cosel PJA300F-48 48 V | None - controlled by trigger timing and power (NPS) | Defined |
| ODWFS-PC | Delay generator | Highland Technology T564 | RS-232 (2.5 mm stereo jack) or optional Ethernet (RJ45 adapter) | Missing |
| Laser | UV laser (355 nm) + control box | JDSU (model TBD) | RS-232 -> USB-A adapter to computer | Defined |
| Laser | Laser uplink FSM (LPS TTM) | Newport FSM + Newport FSM driver (driver in hand) | Galil controller (PCIe, in RTC computer) -> one cable, split -> Newport FSM driver (analog X/Y) | Defined |
| Laser | Laser focus stage | Newport MFA (CC motor) | ESP301 host port (USB / RS-232 - verify) | Partial |
| Laser | Laser projector pointing (P2) axes 1 & 2 | Newport TRA6CC x2 | ESP301 host port (USB / RS-232 - verify) | Partial |
| Laser | Laser safety shutter | Shutter in laser box + NM Laser CX4000B controller | Control input - source not defined | Missing |
| Laser | Laser safety lid / periscope cover | Servo + 'arduino?' controller (TBD) | TBD | Missing |
| Laser cooling | Laser chiller | ThermoCube + chiller electronics/hydro panels | None to computer in cable list | Missing |
| Laser cooling | Laser heater controller | Omega CN243 PID + 24 V supply | None defined | Missing |
| BYM | Deployment mechanism (actuator, limit switch, encoder) | Model TBD + BYM linear actuator driver | Galil motion controller (in computer per parts list) | Partial |
| INST | Calibration light source | TBD | TBD | Missing |
| Infrastructure | Network power switch(es) | WTI NPS (2 units implied: rack + laser area w/ fiber) | Ethernet | Defined |
| Infrastructure | Network switch / router, terminal server | TBD ('router with more plugs'; terminal server in control budget draft) | Ethernet | Partial |
| Infrastructure | Control / RTC computer | TBD: 2 CPUs, 20+ cores; GPUs (control budget draft lists RTX 2080 Ti); 500-700 W | Hosts PCIe: CameraLink grabber, BMC fiber card, Galil, GPUs; USB; Ethernet | Partial |
| Infrastructure | Watchdog backup computer | Not existing yet (10 W) | Ethernet | Future |
| Infrastructure | TCS / OCS computer | Palomar (existing) | Ethernet | Partial |
| Future NGS | NGS camera + NGS focus/linear stages, relay deployment | OCAM2k (control budget draft) | Second PCIe frame grabber (F1 is used by the Nuvu) | Future |

## ODWFS

### LGS wavefront sensor camera

**Nuvu HNü 128 (EMCCD)**

- **Location:** Sleeve, north wall
- **Path to controller:** Direct CameraLink (PoCL) via sleeve bulkhead
- **Controller / driver box:** None - camera talks to the frame grabber directly
- **Host interface:** PCIe CameraLink frame grabber: EDT VisionLink F1 (in hand)
- **Protocol / control:** CameraLink pixel data; camera configuration over CameraLink serial channel
- **Driver / SDK starting point:** EDT PDV driver/library + Nuvu serial command set or Nuvu SDK; control budget draft suggests reusing MagAO-X / Robo-AO code
- **Loop class:** Real-time (1.8 kHz RTC loop)
- **Power control:** Nuvu PSU on NPS1
- **Cables:** NUVU-BODY-SLV-POCL, NUVU-SLV-DRV-POCL, NUVU-BODY-SLV-PWR, NUVU-SLV-DRV-PWR, NUVU-DRV-NPS
- **L2 RIDs:** 51, 53, 62, 39, 28
- **Host link:** Defined
- **Open items:** Grabber in hand (EDT VisionLink F1). Still check PoCL support and total CameraLink length ~10 m through a bulkhead. Liquid cooled.

### Wozzle tip/tilt mirror (2 axes)

**Newport TRA6CC actuators x2**

- **Location:** Sleeve, north wall
- **Path to controller:** DB25 at sleeve bulkhead -> Newport ESP301
- **Controller / driver box:** Newport ESP301 3-axis controller (rack) - '3 Axis Driver'
- **Host interface:** ESP301 host port (USB / RS-232 - verify); not in cable list
- **Protocol / control:** ASCII command set
- **Driver / SDK starting point:** ESP301 command reference; existing Python wrappers
- **Loop class:** Slow control
- **Power control:** ESP301 AC - NPS outlet not assigned
- **Cables:** WOZA-BODY-SLV, WOZB-BODY-SLV, WOZA-SLV-DRV, WOZB-SLV-DRV
- **L2 RIDs:** 43, 49
- **Host link:** Partial
- **Open items:** Cable list status 'Check Actuator'. Which ESP301 unit drives this? Driver 1/2 notes look swapped.

## EMON

### Exposure monitor CCD

**Andor iKon-L 936**

- **Location:** Sleeve, north wall
- **Path to controller:** USB through sleeve bulkhead; power via PS40/PS29
- **Controller / driver box:** Andor PS40 + PS29 power supplies (rack)
- **Host interface:** USB 2.0
- **Protocol / control:** Vendor SDK calls (acquisition, cooling, shutter)
- **Driver / SDK starting point:** Andor SDK2 (Linux)
- **Loop class:** Slow control
- **Power control:** PS29 on NPS2
- **Cables:** IKON-BODY-SLV-USB, IKON-SLV-DRV-USB, IKON-BODY-SLV-PWR, IKON-SLV-DRV-PWR, IKON-DRV-PSU-*
- **L2 RIDs:** 44, 49
- **Host link:** Partial
- **Open items:** USB run 1 m + 4.6 m exceeds 5 m passive limit. Shutter-trigger cable listed in parts list but not in cable list. Liquid cooled.

### Filter wheel

**Unknown (152.5 mm dia, 5 V 120 mA)**

- **Location:** Sleeve, north wall
- **Path to controller:** USB through sleeve bulkhead
- **Controller / driver box:** None (USB powered)
- **Host interface:** USB
- **Protocol / control:** Depends on model
- **Driver / SDK starting point:** TBD - model needed
- **Loop class:** Slow control
- **Power control:** Bus powered (USB)
- **Cables:** FW-BODY-SLV-USB, FW-SLV-COMP-USB
- **L2 RIDs:** 44, 49
- **Host link:** Partial
- **Open items:** Model unknown. USB run 1.5 m + 4.6 m.

## INST

### Deformable mirror

**Boston Micromachines 648-actuator (kilo-DM class)**

- **Location:** Inside SIGHT INST
- **Path to controller:** 2 ribbon cables (MEG-Array) potted through INST wall -> DM interconnect boards on sleeve (Samtec) -> DM driver
- **Controller / driver box:** BMC DM driver, 3U chassis, Cass cage south
- **Host interface:** BMC controller PCIe card with SFP fiber link to DM driver (in hand)
- **Protocol / control:** Vendor SDK, low-latency fiber link
- **Driver / SDK starting point:** BMC DM SDK (C/Python); CACAO integration
- **Loop class:** Real-time (1.8 kHz RTC loop)
- **Power control:** Driver AC input - NPS outlet not assigned
- **Cables:** DM-BODY-INST-1/2, DM-INST-SLV-1/2, DM-SLV-DRV-1/2
- **L2 RIDs:** 43, 54, 62, 7
- **Host link:** Defined
- **Open items:** PCIe controller card in hand. Add SFP fiber run to cable list (length rack-internal?). DM humidity limit <30% - humidity interlock?.

### Fast steering mirror (instrument)

**Optics in Motion OIM100-series**

- **Location:** Inside SIGHT INST
- **Path to controller:** DA15 -> INST bulkhead -> sleeve bulkhead -> OIM FSM driver
- **Controller / driver box:** OIM FSM driver + 24 V PSU (rack)
- **Host interface:** Galil controller (PCIe, in RTC computer) -> one cable, split -> OIM FSM controller command connector (DB25, +/-10 V X/Y in, position out)
- **Protocol / control:** Analog voltage command / analog position readback
- **Driver / SDK starting point:** Galil gclib
- **Loop class:** Real-time (downlink fast tip/tilt, RID 55)
- **Power control:** PSU on NPS4
- **Cables:** OIM-BODY-INST, OIM-INST-SLV, OIM-SLV-DRV, OIM-DRV-DATA, OIM-DRV-PSU, OIM-PSU-NPS
- **L2 RIDs:** 43, 55
- **Host link:** Defined
- **Open items:** Path confirmed: one cable from the Galil card, split to the OIM controller (DB25) and the laser uplink FSM driver. Check single-ended Galil outputs vs differential OIM inputs in the DB25 pinout; the pinout is mislabeled, and the mirror connector is DB15 HD in the parts list but DA15 in the cable list.

### Calibration light source

**TBD**

- **Location:** Inside SIGHT INST (fiber); electronics in rack
- **Path to controller:** Fiber + custom power cable via bulkheads
- **Controller / driver box:** Light source electronics (rack)
- **Host interface:** TBD
- **Protocol / control:** TBD
- **Driver / SDK starting point:** TBD
- **Loop class:** Slow control
- **Power control:** Not assigned
- **Cables:** LED-SRC-INST, LED-BODY-SRC, LED-INST-SLV, LED-SLV-PWR
- **L2 RIDs:** 12
- **Host link:** Missing
- **Open items:** Model/control unknown.

## ODWFS-PC

### Pockels cell + driver

**EKSMA DPS/DPD driver; HV-200/400 HV supply; Cosel PJA300F-48 48 V**

- **Location:** Driver on sleeve (5-10 cm from Pcell); HV supply + 48 V in rack
- **Path to controller:** HV + 24 V cables via sleeve bulkhead; triggers SMB<-BNC from delay generator
- **Controller / driver box:** HV supply (rack)
- **Host interface:** None - controlled by trigger timing and power (NPS)
- **Protocol / control:** TTL triggers + power on/off
- **Driver / SDK starting point:** No driver needed beyond T564 + NPS control
- **Loop class:** Timing (hardware triggered)
- **Power control:** 48 V PSU on NPS3
- **Cables:** PC-BODY-DRV-1/2, PC-DRV-SLV-HV/24V/TRIG, PC-PSU-SLV-HV/24V, PC-TRIG-SLV, PC-PSU-48V, PC-PSU-NPS
- **L2 RIDs:** 46, 47, 38
- **Host link:** Defined
- **Open items:** Pcell must not change >2 C/hour - affects power/dome sequencing. HV safety interlock.

### Delay generator

**Highland Technology T564**

- **Location:** Cass cage rack
- **Path to controller:** SMB outputs -> Pcell driver; trigger input from laser driver
- **Host interface:** RS-232 (2.5 mm stereo jack) or optional Ethernet (RJ45 adapter)
- **Protocol / control:** ASCII serial commands
- **Driver / SDK starting point:** T564 manual command set
- **Loop class:** Slow control (sets timing)
- **Power control:** Generic 12 V supply - not on an NPS outlet
- **Cables:** PC-TRIG-SLV, PC-TRIG-PSU, PC-TRIG-LASER
- **L2 RIDs:** 46
- **Host link:** Missing
- **Open items:** No host cable in cable list; Ethernet option purchased? 12 V supply power control.

## Laser

### UV laser (355 nm) + control box

**JDSU (model TBD)**

- **Location:** Laser head in laser box; control box in Cass cage
- **Path to controller:** 10 m umbilical laser -> control box
- **Controller / driver box:** JDSU laser control box (19in rack, 400 W)
- **Host interface:** RS-232 -> USB-A adapter to computer
- **Protocol / control:** Vendor serial command set
- **Driver / SDK starting point:** TBD - need model + serial protocol doc
- **Loop class:** Slow control + safety
- **Power control:** Control box AC - NPS outlet not assigned
- **Cables:** LAS-BODY-LBOX, LAS-LBOX-DRV, LAS-PC-RS232-USB
- **L2 RIDs:** 48, 38, 63, 30(Auto), 50
- **Host link:** Defined
- **Open items:** Exact model/protocol doc. Existing umbilical 15 ft. Cooling interlock to driver 'D9?'.

### Laser uplink FSM (LPS TTM)

**Newport FSM + Newport FSM driver (driver in hand)**

- **Location:** Laser box
- **Path to controller:** DE15 -> laser box bulkhead -> FSM driver (DA15)
- **Controller / driver box:** Newport FSM driver (+/-15 V, 1.5 A)
- **Host interface:** Galil controller (PCIe, in RTC computer) -> one cable, split -> Newport FSM driver (analog X/Y)
- **Protocol / control:** Analog command + trigger I/O
- **Driver / SDK starting point:** Galil gclib
- **Loop class:** Real-time (uplink fast tip/tilt, RIDs 39, 55)
- **Power control:** Not assigned
- **Cables:** FSM-BODY-LBOX, FSM-LAS-DRV
- **L2 RIDs:** 39, 55, 21
- **Host link:** Defined
- **Open items:** Path confirmed: one cable from the Galil card, split to the Newport FSM driver and the OIM controller. Check the Galil's analog update rate against the 1.8 kHz loop.

### Laser focus stage

**Newport MFA (CC motor)**

- **Location:** Laser box
- **Path to controller:** Sub-D25 -> laser box bulkhead -> ESP301
- **Controller / driver box:** Newport ESP301
- **Host interface:** ESP301 host port (USB / RS-232 - verify)
- **Protocol / control:** ASCII command set
- **Driver / SDK starting point:** ESP301 command reference
- **Loop class:** Slow control
- **Power control:** Not assigned
- **Cables:** LF-BODY-LBOX, LF-LBOX-DRV
- **L2 RIDs:** 37, 42, 61
- **Host link:** Partial
- **Open items:** Bulkhead connector 'marked HWP or missing?'. ESP301 host link not in cable list.

### Laser projector pointing (P2) axes 1 & 2

**Newport TRA6CC x2**

- **Location:** Observer's / prime-focus cage
- **Path to controller:** DB25 -> prime-focus bulkhead -> ~22 m (Ethernet + DA15 conversion) -> ESP301
- **Controller / driver box:** Newport ESP301
- **Host interface:** ESP301 host port (USB / RS-232 - verify)
- **Protocol / control:** ASCII command set
- **Driver / SDK starting point:** ESP301 command reference
- **Loop class:** Slow control
- **Power control:** Not assigned
- **Cables:** P2A-BODY-PF, P2B-BODY-PF, P2A-PF-DRV, P2B-PF-DRV
- **L2 RIDs:** 21, 11
- **Host link:** Partial
- **Open items:** 22-25 m motor/encoder run needs Newport sign-off. ESP301 host link not in cable list.

### Laser safety shutter

**Shutter in laser box + NM Laser CX4000B controller**

- **Location:** Laser box / Cass cage
- **Path to controller:** 4-pin -> laser box bulkhead -> CX4000B
- **Controller / driver box:** NM Laser CX4000B
- **Host interface:** Control input - source not defined
- **Protocol / control:** Logic-level open/close
- **Driver / SDK starting point:** TBD (computer DIO, watchdog, or interlock chain)
- **Loop class:** Safety
- **Power control:** Not assigned
- **Cables:** LSAF-BODY-LBOX, LSAF-LBOX-DRV
- **L2 RIDs:** 38, 63, 30(Auto), 65
- **Host link:** Missing
- **Open items:** Who drives the control input, fail-safe state.

### Laser safety lid / periscope cover

**Servo + 'arduino?' controller (TBD)**

- **Location:** Laser box / prime-focus cage
- **Path to controller:** PowerCon? -> power supply
- **Controller / driver box:** TBD
- **Host interface:** TBD
- **Protocol / control:** TBD
- **Driver / SDK starting point:** TBD
- **Loop class:** Safety
- **Power control:** Not assigned
- **Cables:** LID-LBOX-DRV
- **L2 RIDs:** 38, 13
- **Host link:** Missing
- **Open items:** Design not defined; the parts list notes the cover may need only power to open.

## Laser cooling

### Laser chiller

**ThermoCube + chiller electronics/hydro panels**

- **Location:** Cass cage (laser support rack)
- **Path to controller:** Data line to laser driver ('D9?')
- **Host interface:** None to computer in cable list
- **Protocol / control:** TBD (check chiller comms option)
- **Driver / SDK starting point:** TBD
- **Loop class:** Monitoring + safety
- **Power control:** Not assigned
- **Cables:** Laser cooling (no label)
- **L2 RIDs:** 50, 66
- **Host link:** Missing
- **Open items:** RID 50 needs a monitoring path.

### Laser heater controller

**Omega CN243 PID + 24 V supply**

- **Location:** Laser box
- **Host interface:** None defined
- **Protocol / control:** TBD (check model comms option)
- **Driver / SDK starting point:** TBD
- **Loop class:** Monitoring
- **Power control:** Not assigned
- **L2 RIDs:** 50, 49
- **Host link:** Missing
- **Open items:** Comms option unknown.

## BYM

### Deployment mechanism (actuator, limit switch, encoder)

**Model TBD + BYM linear actuator driver**

- **Location:** Sleeve, south wall; driver in rack
- **Path to controller:** Breakout -> DB25 at sleeve bulkhead -> Galil
- **Controller / driver box:** BYM linear actuator driver (rack) and Galil
- **Host interface:** Galil motion controller (in computer per parts list)
- **Protocol / control:** Galil commands; encoder + limit switch inputs
- **Driver / SDK starting point:** Galil gclib
- **Loop class:** Slow control (deploy/retract)
- **Power control:** Powered only while moving - NPS outlet not assigned
- **Cables:** BYM-BODY-SLV, BYM-SLV-DRV
- **L2 RIDs:** 41, 14, 15
- **Host link:** Partial
- **Open items:** Galil axes shared with both tip/tilt mirrors; actuator/driver model; breakout cable needed. Both BYM cables are marked first priority ('CABLE 1') in the cable list.

## Infrastructure

### Network power switch(es)

**WTI NPS (2 units implied: rack + laser area w/ fiber)**

- **Location:** Cass cage rack; prime focus/laser area
- **Host interface:** Ethernet
- **Protocol / control:** Telnet/SSH CLI, web UI (check firmware for REST API)
- **Driver / SDK starting point:** WTI CLI/API docs
- **Loop class:** Slow control
- **Cables:** NPS1-4 outlets used in cable list
- **L2 RIDs:** 47, 66, 67
- **Host link:** Defined
- **Open items:** Outlet map incomplete.

### Network switch / router, terminal server

**TBD ('router with more plugs'; terminal server in control budget draft)**

- **Location:** Cass cage rack
- **Host interface:** Ethernet
- **Loop class:** Infrastructure
- **Power control:** Not assigned
- **L2 RIDs:** 45, 17
- **Host link:** Partial
- **Open items:** Terminal server could replace USB-serial adapters for RS-232 devices.

### Control / RTC computer

**TBD: 2 CPUs, 20+ cores; GPUs (control budget draft lists RTX 2080 Ti); 500-700 W**

- **Location:** Cass cage rack
- **Host interface:** Hosts PCIe: CameraLink grabber, BMC fiber card, Galil, GPUs; USB; Ethernet
- **Driver / SDK starting point:** Linux + CACAO (per control budget draft labor plan)
- **Loop class:** Real-time host
- **Power control:** Not assigned
- **L2 RIDs:** 62, 24, 56
- **Host link:** Partial
- **Open items:** PCIe slot/lane budget; heat vs RID 24; GPU availability.

### Watchdog backup computer

**Not existing yet (10 W)**

- **Location:** Cass cage rack
- **Host interface:** Ethernet
- **Loop class:** Safety / supervision
- **Power control:** Not assigned
- **L2 RIDs:** 65, 50, 49
- **Host link:** Future
- **Open items:** Role undefined - candidate owner of laser/cooling safety logic.

### TCS / OCS computer

**Palomar (existing)**

- **Location:** Observatory
- **Host interface:** Ethernet
- **Protocol / control:** Per ICD (not yet written)
- **Loop class:** Supervisory
- **L2 RIDs:** 29(Auto), 33(Ctrl), 45, 17
- **Host link:** Partial
- **Open items:** ICD needed (RID 17).

## Future NGS

### NGS camera + NGS focus/linear stages, relay deployment

**OCAM2k (control budget draft)**

- **Path to controller:** CameraLink
- **Host interface:** Second PCIe frame grabber (F1 is used by the Nuvu)
- **Driver / SDK starting point:** EDT PDV / existing OCAM2k code
- **Loop class:** Real-time
- **L2 RIDs:** 37(Other), 51
- **Host link:** Future
- **Open items:** Reserve a PCIe slot for a second grabber.
