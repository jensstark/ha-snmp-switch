# SNMP Switch for Home Assistant

[Deutsch](README.de.md)

Monitors a managed Ethernet switch over **SNMP v2c**: link, speed, receive and
send rate, errors and discards per port, learned MAC addresses and LLDP
neighbour per port, plus reachability, uptime and – where the switch offers
them – CPU load, memory usage, firmware, temperature and loopback detection.

Ports are named "Port *N*" plus what you connect to them, e.g. "Port 4 Uplink".

## Supported switches

Any switch with SNMP v2c and the standard IF-MIB. More appears when the switch
supports it:

| MIB | Gives |
|---|---|
| IF-MIB `ifXTable` | port names, 64-bit counters, `ifHighSpeed` (otherwise 32-bit counters and `ifSpeed`) |
| BRIDGE-MIB | front-panel port numbers, MAC addresses per port, switch MAC as unique ID |
| LLDP-MIB | neighbour per port |
| ENTITY-MIB / ENTITY-SENSOR-MIB | firmware, temperature sensors |
| TP-Link private MIBs | CPU and memory usage, firmware, serial number, loopback detection per port |

Tested with a TP-Link Omada SG3210X-M2 (firmware 1.0.27).

## Requirements

- Home Assistant 2026.10 or newer
- SNMP v2c enabled on the switch with a read community (in the switch
  configuration)

## Installation

### Marketplace (HACS)

1. **Settings → Marketplace → ⋮ → Add from link**:
   `https://github.com/jensstark/ha-snmp-switch`, type **Integration**.
2. Install *SNMP Switch* and restart Home Assistant.

### Manual

Copy `custom_components/snmp_switch` to `/config/custom_components/` and
restart Home Assistant.

## Configuration

**Settings → Devices & services → Add integration → SNMP Switch**:

1. Host, SNMP port (161) and community.
2. Name of the device and the ports that get entities.
3. What is connected to each port (optional): the text follows "Port *N*" in
   the entity names. Defaults to the port description (`ifAlias`) set on the
   switch.

Options (⋮ → Configure): polling interval (default 30 s, 10–600), ports and
their assignment. The options examine the switch again, so new features (for
example after a firmware update) are picked up there. **Reconfigure** changes
host, port or community.

## Entities

Switch:

| Entity | Meaning |
|---|---|
| Reachable | `on` while the switch answers; stays available when it does not (replaces a ping sensor) |
| Uptime | since the last restart of the switch |
| CPU load, Memory usage | TP-Link, in % |
| Firmware | TP-Link or ENTITY-MIB |
| Temperature *sensor* | ENTITY-SENSOR-MIB, one per sensor |

Per selected port:

| Entity | Meaning |
|---|---|
| Port *N* Link | connectivity; attributes `admin_status`, `last_change` |
| Port *N* speed | Mbit/s as negotiated (`0` without link) |
| Port *N* receive rate / send rate | Mbit/s, averaged over the polling interval |
| Port *N* received / sent | byte counters (`total_increasing`), **disabled by default** |
| Port *N* errors / discards | packets, `total_increasing`; attributes `in`, `out` |
| Port *N* MAC addresses | learned addresses on the port (BRIDGE-MIB); attribute `macs` lists them (up to 16, not recorded) |
| Port *N* neighbour | LLDP system name; attributes neighbour port, chassis ID, description |
| Port *N* loop | TP-Link loopback detection, `on` = loop found |

## How data is updated

Every polling interval: one GET for all port and switch values (in chunks of
20 objects) and two small GETBULK walks for the MAC table and LLDP neighbours
(10 repetitions each, as some switches time out with more). A poll of a
10-port switch takes about 0.6 s.

Rates come from the change of the octet counters between two polls, timed by
the switch's own uptime. After a restart of the switch, a counter
discontinuity or a counter reset, one interval has no rate; counter wraps are
handled.

The first poll runs in the background, so the integration does not delay the
start of Home Assistant.

## Known limitations

- SNMP v1 and v3 are not supported.
- Port numbers come from BRIDGE-MIB; without it, physical interfaces are
  numbered in ifIndex order, which may not match the front panel.
- The MAC count covers the default forwarding table (`dot1dTpFdbTable`).
- Firmware and model in the device info are updated when the options are
  saved; the Firmware sensor is always current.

## Troubleshooting

- *The switch does not answer*: check host, port, community and that SNMP is
  enabled and allowed from the Home Assistant host. A wrong community looks
  like a timeout in SNMP v2c.
- Diagnostics (integration → ⋮ → Download diagnostics) leave out community,
  host, MAC addresses, serial number and neighbour names.

## Removal

Settings → Devices & services → SNMP Switch → ⋮ → Delete, then remove the
integration in HACS (or delete `custom_components/snmp_switch`).

## MIB files

`mibs/` holds the TP-Link MIB files the private objects come from, for
reference; see [mibs/README.md](mibs/README.md).

## License

MIT (code). The MIB files in `mibs/tplink` are TP-Link's.
