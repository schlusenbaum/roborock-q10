# Entwicklung

Lokale Tests mit Python 3.12 und Pillow verwenden synthetische Daten und simulieren Home Assistant. Sie starten keine Reinigung.

```sh
python -B -m unittest discover -s tests -v
python package_local.py
```

Das Skript verpackt nur die aufgeführten Dateien. `dist/roborock-q10-manual.zip` enthält den Pfad ab `custom_components`. `dist/roborock_q10.zip` ist für HACS. Halte Raumprofile, Karten und Diagnoseausgaben privat.
