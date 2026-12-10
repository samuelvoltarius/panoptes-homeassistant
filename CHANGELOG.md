# Änderungen

Frühere Versionen (bis 0.4.3) sind in den GitHub-Releases beschrieben.

## 0.5.0
- **Wallbox aus Panoptes übernehmen** (ab Panoptes 0.1.43.41, nur Weg „Direkt“). Die Optionen sind jetzt ein Menü:
  „Optionen“, „Wallbox aus Panoptes übernehmen“ und, wenn schon übernommen, „Übernommene Wallbox entfernen“.
  - Liest `GET /api/wallbox/einrichtung` (Vertrag `wallbox-einrichtung/1`) und `GET /api/wallbox/modelle`. Den Schalter
    `POST /api/wallbox/teilen` ruft die Integration nie auf.
  - Übernommen wird nur eine Tuya-Wallbox im Heimnetz (Gerät, private Adresse, Protokollversion, Modell, DP-Zuordnung,
    Schlüssel), höchstens 4 Geräte. Bei evcc oder Home Assistant als Quelle gibt es einen Hinweis, dass es nichts zu übernehmen gibt.
  - Ohne Freigabe im Auto (Wallbox → Cockpit und Home Assistant, ab Werk aus) wird nichts übernommen. Die Meldung sagt, wo
    man es erlaubt. Eine abweichende, schon übernommene Einrichtung wird nur nach ausdrücklichem „ersetzen“ überschrieben.
  - Der Schlüssel liegt nur in den Config-Entry-Daten, nie in Logs, Entitäten oder Attributen. Die Diagnose schwärzt
    Schlüssel, Geräte-ID und Adresse.
  - Je Wallbox ein Diagnose-Sensor „Wallbox …“ mit dem Modell. Laden und Steuern gehen noch nicht über Home Assistant.
- **Position:** Antwortet Panoptes ohne gültige Position, steht der Gerätetracker auf „unbekannt“ statt „nicht verfügbar“
  (wie U-15). „Nicht verfügbar“ heißt nur noch „Panoptes antwortet nicht“. Ein Grund von Panoptes (`position.grund`)
  erscheint als Attribut. Halbe oder ungültige Koordinaten gelten als keine Position.
- Die bisherigen Optionen (Position, Einstellungen als Entitäten) liegen unter „Optionen“. Beim Weg „Über das Internet“
  erscheinen sie wie bisher direkt.
