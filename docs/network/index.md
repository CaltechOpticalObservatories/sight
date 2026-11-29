# Network and Connectivity

This page shows how SIGHT's devices connect to the control computer and the
network. There are three views:

- the Ethernet network,
- the real-time loop, shown on {doc}`../rtc/index`,
- slow-control devices grouped by the host port they use.

A draw.io version of all three views, with cable labels, is available for
detailed markup: {download}`SIGHT network diagram (draw.io) <../_static/SIGHT_network_diagram_draft.drawio>`.

In the diagrams, dotted links and grey boxes are undecided or not yet built.

## Ethernet network

```mermaid
flowchart TB
    T564["T564 delay generator<br/>Ethernet option TBD"]
    TCS["Palomar TCS / OCS<br/>ICD not written"]
    TS["Terminal server<br/>proposed"]
    SW["Network switch / router<br/>Cass cage rack"]
    RTC["RTC / control computer<br/>CACAO, device daemons"]
    WD["Watchdog PC<br/>not built"]
    NPS1["WTI NPS, rack<br/>outlets NPS1-4 assigned"]
    NPS2["WTI NPS, laser area<br/>proposed"]

    T564 -.- SW
    TCS --- SW
    TS -.- SW
    SW --- RTC
    SW -.- WD
    SW --- NPS1
    SW -. fiber .- NPS2

    class TCS key
    class SW,RTC,NPS1 ifc
    class T564,TS,WD,NPS2 muted
```

## Slow-control devices by host port

```mermaid
flowchart LR
    RTC["RTC / control computer"]
    subgraph USB["USB"]
        IKON["iKon-L 936 CCD"]
        FW["Filter wheel"]
        JDSU["JDSU laser box<br/>RS-232 to USB"]
    end
    subgraph SER["Serial, interface TBD"]
        ESP1["ESP301 no. 1<br/>Wozzle tip/tilt"]
        ESP2["ESP301 no. 2<br/>P2 axes, laser focus"]
    end
    subgraph GAL["Galil controller, PCIe"]
        GCAB["One cable, split"]
        OIM["OIM FSM controller<br/>downlink tip/tilt"]
        LFSM["Newport FSM driver<br/>uplink tip/tilt"]
        BYM["BYM drive and encoder"]
        GCAB --> OIM
        GCAB --> LFSM
    end
    subgraph NONE["No host link yet"]
        SHUT["Safety shutter, CX4000B"]
        LID["Lid / cover servo"]
        CHIL["ThermoCube chiller"]
        HEAT["CN243 heater controller"]
        KILL["Kill switch"]
    end

    RTC --- USB
    RTC -.- SER
    RTC --- GAL

    class RTC ifc
    class IKON,FW,JDSU,GCAB,OIM,LFSM,BYM hw
    class ESP1,ESP2,SHUT,LID,CHIL,HEAT,KILL muted
```

```{warning}
**Unresolved.** Five devices have no defined path to a computer. Several of them
are safety-related: the safety shutter, lid, kill switch and laser cooling.
```

## Host connections

Every connection that lands on the control computer or the network:

| Host port | Host endpoint | Device | Via | Cable | Layer | In cable list | Notes |
|---|---|---|---|---|---|---|---|
| PCIe | EDT VisionLink F1 frame grabber - in hand | Nuvu HNü 128 | Sleeve bulkhead | NUVU-SLV-DRV-POCL | Camera Link | Yes | Future NGS camera will need its own grabber + PCIe slot. |
| PCIe | BMC controller PCIe card (SFP) - in hand | BMC DM driver | Fiber | (not in list) | Optical fiber | Partial | Card in hand; add the SFP fiber cable to the cable list. |
| PCIe | Galil controller | OIM FSM controller (downlink tip/tilt) | One Galil cable, split; DB25 at the OIM end | OIM-DRV-DATA | Analog | Yes | Confirmed. The same cable also feeds the laser uplink FSM driver. |
| PCIe | Galil motion card | BYM actuator / encoder / limits | Sleeve bulkhead | BYM-SLV-DRV | Motion / analog | Yes | Shares the Galil with both tip/tilt mirrors. |
| PCIe | Galil controller | Laser uplink FSM driver, in hand (uplink tip/tilt) | Same Galil cable, split | OIM-DRV-DATA (split) | Analog | Check | Confirmed. Check that the split branch to the Newport driver is shown in the cable list. |
| PCIe | GPUs | RTC compute | - | - | - | - | Count/model TBD. |
| USB | USB port | Andor iKon-L | Sleeve bulkhead | IKON-SLV-DRV-USB | USB | Yes | Run exceeds the 5 m passive USB limit. |
| USB | USB port | Filter wheel | Sleeve bulkhead | FW-SLV-COMP-USB | USB | Yes | Run exceeds the 5 m passive USB limit. |
| USB (RS-232 adapter) | USB port | JDSU laser control box | - | LAS-PC-RS232-USB | Serial | Yes |  |
| USB / RS-232 (TBD) | USB port or terminal server | D06/ESP301 #1 | - | (not in list) | Serial | No | Host link not in cable list. |
| USB / RS-232 (TBD) | USB port or terminal server | ESP301 #2 | - | (not in list) | Serial | No | Host link not in cable list. |
| RS-232 or Ethernet | Terminal server / switch | T564 delay generator | - | (not in list) | Serial or Ethernet | No | RS-232 or Ethernet not chosen; 12 V power control. |
| Digital I/O (TBD) | TBD | CX4000B shutter control input | - | (not in list) | Digital | No | Control source and fail-safe state not defined. |
| Digital I/O (TBD) | TBD | Safety lid / cover servo | - | LID-LBOX-DRV | Digital | No | Control source and fail-safe state not defined. |
| Digital I/O (TBD) | TBD | Kill switch | - | (not in list) | Digital | No | Implementation not defined. |
| TBD | TBD | ThermoCube / chiller panels | - | (not in list) | Serial? | No | Monitoring path not defined. |
| TBD | TBD | CN243 heater controller | - | (not in list) | Serial? | No | Monitoring path not defined. |
| Ethernet | Network switch | WTI NPS (rack) | - | (network) | Ethernet | Partial |  |
| Ethernet (fiber) | Network switch | WTI NPS (laser / prime focus) | Fiber | (network) | Ethernet / fiber | Partial | Mentioned in parts list notes only. |
| Ethernet | Network switch | Control / RTC computer | - | (network) | Ethernet | Partial |  |
| Ethernet | Network switch | Watchdog computer | - | (network) | Ethernet | Future |  |
| Ethernet | Network switch | TCS / OCS | - | (network) | Ethernet | Partial | ICD needed. |

## Power switching

Software controls power through the WTI network power switches (RID 47). Current
outlet assignments:

| Outlet | Device | Cable | Assigned | Notes |
|---|---|---|---|---|
| NPS1 | Nuvu PSU | NUVU-DRV-NPS | Yes |  |
| NPS2 | iKon PS29 | IKON-DRV-PSU-NPS | Yes |  |
| NPS3 | Pcell 48 V PSU | PC-PSU-NPS | Yes |  |
| NPS4 | OIM FSM 24 V PSU | OIM-PSU-NPS | Yes |  |
| Unassigned | DM driver, ESP301 x2, JDSU box, T564 12 V, BYM driver, laser FSM driver, CX4000B, chiller, computer | - | No | Outlet map incomplete. |
