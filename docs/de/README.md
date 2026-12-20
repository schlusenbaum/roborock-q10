# Roborock Q10 für Home Assistant

Entwicklungsversion auf Basis von [schlusenbaum/roborock-q10](https://github.com/schlusenbaum/roborock-q10). Vor dem Test die vorhandene Komponente sichern.

Die Integration erweitert die offizielle Home-Assistant-Roborock-Integration um Q10-spezifische Funktionen für Karten, Räume, Reinigung und Kartenausrichtung.

> **Wichtig:** Die Integration ersetzt die offizielle Roborock-Integration nicht. Sie verwendet die bereits vorhandene Roborock-Vacuum-Entity und ergänzt sie um zusätzliche Entities und Dienste.

## Funktionen

- Räume direkt aus der Q10-Karte auslesen
- Raum-IDs und Raumnamen bereitstellen
- Bilder für bis zu vier Karten je Roboter speichern
- Raumprofile je Karte bestätigen und getrennt von den Live-Daten anzeigen
- die Q10-Karte als Home-Assistant-Bild-Entity bereitstellen
- Kartendrehung auf 0°, 90°, 180° oder 270° einstellen
- Karte horizontal spiegeln
- Karte vertikal spiegeln
- Karte manuell aktualisieren
- Karteninformationen automatisch alle 15 Minuten aktualisieren
- Reinigungsraum auswählen
- ausgewählte Räume reinigen
- Räume per ID oder Name über Services reinigen
- Saugleistung einstellen
- Wasserfluss einstellen
- Reinigungsroute einstellen
- Diagnose- und WebSocket-Funktionen bereitstellen

## Voraussetzungen

- Home Assistant
- die offizielle Home-Assistant-Roborock-Integration
- ein über die offizielle Home-Assistant-Roborock-Integration eingerichteter Roborock Q10

## Dokumentation

### Deutsch

- **[Installation](installation.md)**
- **[Konfiguration](configuration.md)**
- **[Entities](entities.md)**
- **[Räume und Karten](rooms-and-maps.md)**
- **[Services](services.md)**
- **[Automationen](automations.md)**
- **[Fehlerbehebung](troubleshooting.md)**
- **[Entwicklung](development.md)**

### English

**[English documentation](../../README.md)**

## Vor der Reinigung

Eine sichtbare Karte kann aus dem Cache stammen. Prüfe `room_commands_allowed` und die tatsächliche Etage des Roboters. Bei festen Etagenkarten die erwartete `map_id` mitgeben. Eine leere Auswahl wird abgelehnt. Alle Räume lassen sich ausdrücklich mit `all_rooms: true` auswählen.

## Lizenz

[MIT](../../LICENSE).
