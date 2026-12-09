# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## 0.2.0 - 2026-12-10

### Added
- The MAC address sensor of a port lists the learned addresses in the
  attribute `macs` (up to 16; uplinks with more list none). The attribute is
  not recorded in the database, so a dashboard can map devices to ports
  without filling the history.

## 0.1.0 - 2026-12-10

### Added
- First release: managed switches over SNMP v2c with pysnmp, unpinned so the
  version of Home Assistant's own snmp integration is used.
- Config flow (host, port, community), port selection and per-port assignment
  ("Port 4 Uplink"); reconfigure flow; options: polling interval (default
  30 s), ports, assignment.
- Per port: link, speed, receive/send rate from the octet counters (wraps,
  restarts and discontinuities handled), byte counters (disabled by default),
  errors, discards, learned MAC addresses (BRIDGE-MIB), LLDP neighbour.
- Switch: reachability, uptime, firmware, temperature (ENTITY-SENSOR-MIB);
  TP-Link: CPU and memory usage, loopback detection per port.
- TP-Link MIB files for reference in `mibs/`.
- Diagnostics without community, host, MAC addresses, serial number or
  neighbour names.
