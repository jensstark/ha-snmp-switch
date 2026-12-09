# MIB files

The integration reads numeric OIDs and needs no MIB files at run time. They
are kept here as reference for the objects it uses.

## tplink/

TP-Link "L2 Switch MIB" (`L2-tplinkMibs.zip`, dated 2024-02-29), as offered
by TP-Link for the Omada SG3210X-M2 in its support download area. Unchanged.

Objects used by the integration:

| Object | OID | MIB file |
|---|---|---|
| tpSysInfoHwVersion / SwVersion / SerialNum | 1.3.6.1.4.1.11863.6.1.1.5 / .6 / .8 | tplink-sysInfo.mib |
| tpSysMonitorCpu1Minute | 1.3.6.1.4.1.11863.6.4.1.1.1.1.3 | tplink-sysMonitor.mib |
| tpSysMonitorMemoryUtilization | 1.3.6.1.4.1.11863.6.4.1.2.1.1.2 | tplink-sysMonitor.mib |
| loopbackDetectionLoopState / BlockState | 1.3.6.1.4.1.11863.6.80.1.4.1.5 / .6 | tplink-loopbackDetection.mib |

Standard MIBs used (not included): SNMPv2-MIB, IF-MIB, BRIDGE-MIB,
LLDP-MIB (IEEE 802.1AB), ENTITY-MIB, ENTITY-SENSOR-MIB.
