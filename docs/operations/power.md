# Power Switch (`sgpower_nps1`)

The daemon `sgpower/wti_pdu` drives a WTI NPS network power switch over SSH. Instance
`sgpower_nps1` is the rack NPS; its keywords are `sgpower.nps1.<keyword>`. Each outlet
has its own keywords, numbered from 1.

```{warning}
**Unresolved.** `config/sgpower/sgpower_nps1.yaml` still has the WTI factory address
(192.168.168.168) and 8 outlets, and names outlets 1 to 4 from the rack plan on
{doc}`../network/index`. The bench PDU in use today is a 16-outlet NPS at 192.168.1.11 with
the Nuvu camera on outlet 5 and light sources and lasers on outlets 1, 2, 4, 9 and 14 (see
{doc}`../nuvu_testing`). Until the config matches the unit, do not switch outlets through
this daemon; switch the camera as {doc}`nuvu` describes.
```

## Where things are plugged in today

| Device | Power | Switched by |
|---|---|---|
| Nuvu WFS camera | Bench PDU (WTI NPS-16, 192.168.1.11), **outlet 5** | The remote operator after the bench operator's go, as {doc}`nuvu` describes |
| BMC DM driver box | Not on a PDU outlet | The bench operator, by hand |
| Tip/tilt mirror | Not on a PDU outlet | The bench operator, by hand |
| Light sources and lasers | Bench PDU outlets 1, 2, 4, 9 and 14 (laser controller, laser safety, FSM laser, Pockels cell, visible light source) | Check they are off before any dark camera work |

## Before switching anything

- **Know what is on the outlet.** Read `name<n>` and compare it with the outlet plan.
  The same switch powers the camera, lasers and light sources.
- **Ask the device's own daemon first.** Powering off a device that is still open, or a
  cold camera, can damage it. For the camera, `warmupstatus` must read
  `ready to power off`.
- **Read the state back** after every switch.

## Commands

```bash
libby list sgpower.nps1.%
libby show 'sgpower.nps1.state%'        # read every outlet's state
libby show sgpower.nps1.name5           # read the name set on the NPS
libby show sgpower.nps1.state5          # read the state; true is on
libby modify sgpower.nps1.state5 true   # switch on
libby modify sgpower.nps1.state5 false  # switch off
libby show sgpower.nps1.state5          # read it back
```

## Keywords

| Keyword | Does |
|---|---|
| `state<n>` | Outlet power: write `true` or `false` to switch |
| `name<n>` | The outlet's name as set on the NPS (read only; the daemon warns at start if it differs from the config) |
| `busy<n>` | `true` while the outlet is still finishing a previous command |
| `bootdelay<n>` | Seconds the outlet stays off during a power cycle |
| `cycle<n>` | Trigger: off, wait `bootdelay<n>`, on |
| `outletcount` | Outlets the config declares |
| `model`, `firmware`, `temperature` | The unit, and its ambient temperature in °C |
| `isconnected` | The SSH session; write `true` to reconnect |
| `error` | The last connection or configuration error |
| `status` | The driver's status as a `(code, message)` string |

The NPS cannot rename or lock outlets, so those keywords from other PDUs are not here.

## When something fails

- `error` and `sight logs sgpower_nps1` say why. A missing login means
  `SIGHT_NPS_USERNAME` or `SIGHT_NPS1_PASSWORD` is not in `/etc/sight/secrets.env`;
  `sight doctor` lists what is missing.
- The daemon starts even when the switch is unreachable; its keywords then report the
  failure. `libby modify sgpower.nps1.isconnected true` retries.
