# SNMP Switch für Home Assistant

[English](README.md)

Überwacht einen verwalteten Ethernet-Switch über **SNMP v2c**: Link,
Geschwindigkeit, Empfangs- und Senderate, Fehler und verworfene Pakete je Port,
gelernte MAC-Adressen und LLDP-Nachbar je Port, dazu Erreichbarkeit,
Betriebszeit und – sofern der Switch sie liefert – CPU-Last,
Speicherauslastung, Firmware, Temperatur und Schleifenerkennung.

Ports heißen „Port *N*“ plus das, was daran hängt, z. B. „Port 4 Uplink“.

## Unterstützte Switches

Jeder Switch mit SNMP v2c und der Standard-IF-MIB. Mehr gibt es, wenn der
Switch es unterstützt:

| MIB | Liefert |
|---|---|
| IF-MIB `ifXTable` | Portnamen, 64-Bit-Zähler, `ifHighSpeed` (sonst 32-Bit-Zähler und `ifSpeed`) |
| BRIDGE-MIB | Portnummern wie auf der Front, MAC-Adressen je Port, Switch-MAC als eindeutige ID |
| LLDP-MIB | Nachbar je Port |
| ENTITY-MIB / ENTITY-SENSOR-MIB | Firmware, Temperatursensoren |
| Private TP-Link-MIBs | CPU- und Speicherauslastung, Firmware, Seriennummer, Schleifenerkennung je Port |

Getestet mit TP-Link Omada SG3210X-M2 (Firmware 1.0.27).

## Voraussetzungen

- Home Assistant 2026.10 oder neuer
- SNMP v2c am Switch aktiviert, mit Lese-Community (in der
  Switch-Konfiguration)

## Installation

### Marketplace (HACS)

1. **Einstellungen → Marketplace → ⋮ → Über Link hinzufügen**:
   `https://github.com/jensstark/ha-snmp-switch`, Typ **Integration**.
2. *SNMP Switch* installieren und Home Assistant neu starten.

### Manuell

`custom_components/snmp_switch` nach `/config/custom_components/` kopieren und
Home Assistant neu starten.

## Einrichtung

**Einstellungen → Geräte & Dienste → Integration hinzufügen → SNMP Switch**:

1. Host, SNMP-Port (161) und Community.
2. Gerätename und die Ports, die Entitäten bekommen.
3. Was an welchem Port hängt (optional): Der Text folgt im Entitätsnamen auf
   „Port *N*“. Vorbelegt mit der Portbeschreibung (`ifAlias`) des Switches.

Optionen (⋮ → Konfigurieren): Abfrageintervall (Standard 30 s, 10–600), Ports
und ihre Belegung. Die Optionen fragen den Switch neu ab und übernehmen so
neue Funktionen (z. B. nach einem Firmware-Update). **Neu konfigurieren**
ändert Host, Port oder Community.

## Entitäten

Switch:

| Entität | Bedeutung |
|---|---|
| Erreichbar | `an`, solange der Switch antwortet; bleibt verfügbar, wenn nicht (ersetzt einen Ping-Sensor) |
| Betriebszeit | seit dem letzten Neustart des Switches |
| CPU-Last, Speicherauslastung | TP-Link, in % |
| Firmware | TP-Link oder ENTITY-MIB |
| Temperatur *Sensor* | ENTITY-SENSOR-MIB, je Sensor |

Je gewähltem Port:

| Entität | Bedeutung |
|---|---|
| Port *N* Link | Verbindung; Attribute `admin_status`, `last_change` |
| Port *N* Geschwindigkeit | ausgehandelte Mbit/s (`0` ohne Link) |
| Port *N* Empfangsrate / Senderate | Mbit/s, gemittelt über das Abfrageintervall |
| Port *N* empfangen / gesendet | Bytezähler (`total_increasing`), **standardmäßig deaktiviert** |
| Port *N* Fehler / Verworfen | Pakete, `total_increasing`; Attribute `in`, `out` |
| Port *N* MAC-Adressen | gelernte Adressen am Port (BRIDGE-MIB); Attribut `macs` listet sie auf (bis 16, nicht aufgezeichnet) |
| Port *N* Nachbar | LLDP-Systemname; Attribute Port des Nachbarn, Chassis-ID, Beschreibung |
| Port *N* Schleife | TP-Link-Schleifenerkennung, `an` = Schleife erkannt |

## Aktualisierung

Je Abfrageintervall: ein GET für alle Port- und Switchwerte (in Paketen zu je
20 Objekten) und zwei kleine GETBULK-Walks für MAC-Tabelle und LLDP-Nachbarn
(je 10 Wiederholungen, manche Switches laufen bei mehr in Zeitüberschreitungen).
Ein Abruf eines 10-Port-Switches dauert etwa 0,6 s.

Die Raten ergeben sich aus der Änderung der Oktettzähler zwischen zwei
Abrufen, gemessen mit der Betriebszeit des Switches. Nach einem Neustart des
Switches, einer Zählerunterbrechung oder einem Zähler-Reset fehlt für ein
Intervall die Rate; Zählerüberläufe werden berücksichtigt.

Der erste Abruf läuft im Hintergrund, die Integration verzögert den Start von
Home Assistant nicht.

## Bekannte Einschränkungen

- SNMP v1 und v3 werden nicht unterstützt.
- Portnummern stammen aus der BRIDGE-MIB; ohne sie werden die physischen
  Schnittstellen in ifIndex-Reihenfolge nummeriert, was nicht zur Front passen
  muss.
- Die MAC-Zahl bezieht sich auf die Standard-Weiterleitungstabelle
  (`dot1dTpFdbTable`).
- Firmware und Modell in den Geräteinfos werden beim Speichern der Optionen
  aktualisiert; der Firmware-Sensor ist immer aktuell.

## Fehlersuche

- *Der Switch antwortet nicht*: Host, Port, Community sowie SNMP-Freigabe für
  den Home-Assistant-Rechner prüfen. Eine falsche Community sieht bei SNMP v2c
  wie eine Zeitüberschreitung aus.
- Die Diagnose (Integration → ⋮ → Diagnose herunterladen) enthält weder
  Community noch Host, MAC-Adressen, Seriennummer oder Nachbarnamen.

## Entfernen

Einstellungen → Geräte & Dienste → SNMP Switch → ⋮ → Löschen, danach die
Integration in HACS entfernen (oder `custom_components/snmp_switch` löschen).

## MIB-Dateien

`mibs/` enthält zum Nachschlagen die TP-Link-MIB-Dateien der privaten Objekte,
siehe [mibs/README.md](mibs/README.md).

## Lizenz

MIT (Code). Die MIB-Dateien in `mibs/tplink` gehören TP-Link.
