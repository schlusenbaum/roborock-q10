# Räume und Karten

Pro Roboter werden bis zu vier Karten gespeichert. Das aktuelle Bild folgt der aktiven Karte. Feste Bilder können einen alten Stand zeigen. Prüfe mit `roborock_q10.get_rooms` die Felder `active_map_id`, `source` und `room_commands_allowed`. Unter `maps` stehen die angezeigten Räume in `rooms` und die gemeldeten in `reported_rooms`.

## Raumprofil einrichten

Vergleiche jede Raum-ID mit der App. Trage als Administrator die vollständige Liste ein. Das folgende Beispiel ist fiktiv.

```yaml
action: roborock_q10.set_room_profile
data:
  entity_id: vacuum.your_q10
  operation: set
  map_id: "101"
  map_name: Example
  rooms:
    - {id: 11, name: Studio}
    - {id: 12, name: Gallery}
```

Mit `operation: remove` und der Karten-ID entfernst du ein Profil. Die optionale lokale Datei `room_references.json` bleibt privat. Nutze `confirm_references` erst nach Prüfung aller Zuordnungen.

## Raumreinigung

Gib bei festen Karten für `select_rooms` und `clean_rooms` immer die passende `map_id` mit. Die ID wechselt keine Etage. Ein Profil allein gibt keine Reinigung frei. Bei identischen Raumlisten auf mehreren Karten muss die Live-Meldung eindeutig zu den bestätigten Profilen passen. Prüfe bei Konflikten `room_status` und `room_conflict_map_ids` mit `roborock_q10.diagnose` im Modus `map`. Kontrolliere den Standort des Roboters vor dem Start selbst. Ohne Raumangabe nutzt `clean_rooms` die Auswahl. Alle Räume erfordern die ausdrückliche Option `all_rooms: true`.
