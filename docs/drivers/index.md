# Device Driver Plan

Each SIGHT device that software controls needs a driver and a daemon that owns
it. This page sets out the common pattern, lists each driver with its starting
point.

## Common pattern

Following STRATA's emphasis on reusable components, every device gets the same
structure:

```mermaid
flowchart LR
    VEND["Vendor library or<br/>command set"] --> WRAP["Thin driver wrapper<br/>open source"]
    WRAP --> DAEM["Device daemon<br/>owns the device"]
    SIM["Simulator"] -.-> DAEM
    DAEM --> STAT["Status and telemetry"]
    DAEM <--> CMD["Commands from<br/>sequencer and GUI"]

    class VEND hw
    class WRAP,DAEM obs
    class SIM muted
    class STAT,CMD ifc
```

- **Thin wrapper.** Vendor SDKs such as Andor, Nuvu, BMC and EDT are closed.
  RID 57 requires open, maintainable software, so each SDK sits behind a small,
  open wrapper. The rest of SIGHT never calls a vendor SDK directly.
- **One daemon per device.** The daemon is the only process that opens the
  device. It reports status (RID 49) and accepts commands.
- **Common interface.** Every daemon offers the same basic operations: connect,
  report status, command, and go to a safe state. Each daemon defines its own
  safe state, for example shutter closed, DM high voltage off, or stage parked.
- **Simulator.** Each driver has a simulated device, so the sequencer and GUI can
  be developed and tested without hardware.
- **Configuration.** Ports, addresses and limits live in configuration files,
  not in code (RID 68).

## Drivers

| Device | Make / model | Host interface | Library / starting point | Loop class | Readiness | Blocking items |
|---|---|---|---|---|---|---|
| LGS wavefront sensor camera | Nuvu HNü 128 (EMCCD) | PCIe CameraLink frame grabber: EDT VisionLink F1 (in hand) | EDT PDV driver/library + Nuvu serial command set or Nuvu SDK; control budget draft suggests reusing MagAO-X / Robo-AO code | Real-time (1.8 kHz RTC loop) | Ready to start | Grabber in hand (EDT VisionLink F1). Still check PoCL support and total CameraLink length ~10 m through a bulkhead. Liquid cooled. |
| Deformable mirror | Boston Micromachines 648-actuator (kilo-DM class) | BMC controller PCIe card with SFP fiber link to DM driver (in hand) | BMC DM SDK (C/Python); CACAO integration | Real-time (1.8 kHz RTC loop) | Ready to start | PCIe controller card in hand. Add SFP fiber run to cable list (length rack-internal?). DM humidity limit <30% - humidity interlock?. |
| Fast steering mirror (instrument) | Optics in Motion OIM100-series | Galil controller (PCIe, in RTC computer) -> one cable, split -> OIM FSM controller command connector (DB25, +/-10 V X/Y in, position out) | Galil gclib | Real-time (downlink fast tip/tilt, RID 55) | Ready to start | Path confirmed: one cable from the Galil card, split to the OIM controller (DB25) and the laser uplink FSM driver. Check single-ended Galil outputs vs differential OIM inputs in the DB25 pinout; the pinout is mislabeled. |
| Pockels cell + driver | EKSMA DPS/DPD driver; HV-200/400 HV supply; Cosel PJA300F-48 48 V | None - controlled by trigger timing and power (NPS) | No driver needed beyond T564 + NPS control | Timing (hardware triggered) | Ready to start | Pcell must not change >2 C/hour - affects power/dome sequencing. HV safety interlock. |
| UV laser (355 nm) + control box | JDSU (model TBD) | RS-232 -> USB-A adapter to computer | TBD - need model + serial protocol doc | Slow control + safety | Ready to start | Exact model/protocol doc. Existing umbilical 15 ft. Cooling interlock to driver 'D9?'. |
| Network power switch(es) | WTI NPS (2 units implied: rack + laser area w/ fiber) | Ethernet | WTI CLI/API docs | Slow control | Ready to start | Outlet map incomplete. |
| Exposure monitor CCD | Andor iKon-L 936 | USB 2.0 | Andor SDK2 (Linux) | Slow control | Partly blocked | USB run 1 m + 4.6 m exceeds 5 m passive limit. Shutter-trigger cable listed in parts list but not in cable list. Liquid cooled. |
| Filter wheel | Unknown (152.5 mm dia, 5 V 120 mA) | USB | TBD - model needed | Slow control | Partly blocked | Model unknown. USB run 1.5 m + 4.6 m. |
| Wozzle tip/tilt mirror (2 axes) | Newport TRA6CC actuators x2 | ESP301 host port (USB / RS-232 - verify); not in cable list | ESP301 command reference; existing Python wrappers | Slow control | Partly blocked | Cable list status 'Check Actuator'. Which ESP301 unit drives this? Driver 1/2 notes look swapped. |
| Laser focus stage | Newport MFA (CC motor) | ESP301 host port (USB / RS-232 - verify) | ESP301 command reference | Slow control | Partly blocked | Bulkhead connector 'marked HWP or missing?'. ESP301 host link not in cable list. |
| Laser projector pointing (P2) axes 1 & 2 | Newport TRA6CC x2 | ESP301 host port (USB / RS-232 - verify) | ESP301 command reference | Slow control | Partly blocked | 22-25 m motor/encoder run needs Newport sign-off. ESP301 host link not in cable list. |
| Deployment mechanism (actuator, limit switch, encoder) | Model TBD + BYM linear actuator driver | Galil motion controller (in computer per parts list) | Galil gclib | Slow control (deploy/retract) | Partly blocked | Galil axes shared with both tip/tilt mirrors; actuator/driver model; breakout cable needed; both BYM cables are first priority ('CABLE 1'). |
| Laser uplink FSM (LPS TTM) | Newport FSM + Newport FSM driver (driver in hand) | Galil controller (PCIe, in RTC computer) -> one cable, split -> Newport FSM driver (analog X/Y) | Galil gclib | Real-time (uplink fast tip/tilt, RIDs 39, 55) | Ready to start | Path confirmed: one cable from the Galil card, split to the Newport FSM driver and the OIM controller. Check the Galil's analog update rate against the 1.8 kHz loop. |
| Network switch / router, terminal server | TBD ('router with more plugs'; terminal server in control budget draft) | Ethernet | - | Infrastructure | Partly blocked | Terminal server could replace USB-serial adapters for RS-232 devices. |
| Control / RTC computer | TBD: 2 CPUs, 20+ cores; GPUs (control budget draft lists RTX 2080 Ti); 500-700 W | Hosts PCIe: CameraLink grabber, BMC fiber card, Galil, GPUs; USB; Ethernet | Linux + CACAO (per control budget draft labor plan) | Real-time host | Partly blocked | PCIe slot/lane budget; heat vs RID 24; GPU availability. |
| TCS / OCS computer | Palomar (existing) | Ethernet | - | Supervisory | Partly blocked | ICD needed (RID 17). |
| Delay generator | Highland Technology T564 | RS-232 (2.5 mm stereo jack) or optional Ethernet (RJ45 adapter) | T564 manual command set | Slow control (sets timing) | Blocked | No host cable in cable list; Ethernet option purchased? 12 V supply power control. |
| Laser safety shutter | Shutter in laser box + NM Laser CX4000B controller | Control input - source not defined | TBD (computer DIO, watchdog, or interlock chain) | Safety | Blocked | Who drives the control input, fail-safe state. |
| Laser safety lid / periscope cover | Servo + 'arduino?' controller (TBD) | TBD | TBD | Safety | Blocked | Design not defined; the cover may need only power to open. |
| Laser chiller | ThermoCube + chiller electronics/hydro panels | None to computer in cable list | TBD | Monitoring + safety | Blocked | RID 50 needs a monitoring path. |
| Laser heater controller | Omega CN243 PID + 24 V supply | None defined | TBD | Monitoring | Blocked | Comms option unknown. |
| Calibration light source | TBD | TBD | TBD | Slow control | Blocked | Model/control unknown. |
| Watchdog backup computer | Not existing yet (10 W) | Ethernet | - | Safety / supervision | Future | Role undefined - candidate owner of laser/cooling safety logic. |
| NGS camera + NGS focus/linear stages, relay deployment | OCAM2k (control budget draft) | Second PCIe frame grabber (F1 is used by the Nuvu) | EDT PDV / existing OCAM2k code | Real-time | Future | Reserve a PCIe slot for a second grabber. |
