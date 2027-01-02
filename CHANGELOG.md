# Änderungen

Frühere Versionen (bis 0.4.3) sind in den GitHub-Releases beschrieben.

## Nächste Version
- **Auto steuern wie mit der Handy-App:** Klima und Standheizung, Entfrosten, Sitzheizung, Akku heizen, Camping, Ladeplan, Abfahrtszeit,
  Ladegrenze, Wallbox, Zusperren und Fenster. Jede Gruppe braucht ein neues Ja am Autobildschirm; wer bisher nur „Klima“
  erlaubt hat, bekommt dadurch nichts dazu. Alle neuen Entitäten sind ab Werk aus. Braucht ein neues Panoptes im Auto.
- **Ziele und Navigation:** Favorit, Adresse, Zone oder Koordinaten ans Auto schicken, mit Zwischenstopps; Favoriten speichern und löschen;
  Navigation beenden. Der Dienst `ziel_senden` gibt bei mehreren Treffern die Liste zurück.
- **Sonderausstattung** (Lenkradheizung, Klima-Automatik, Sitzlüftung, Schiebedach, Sonnenrollo, Hybrid) erscheint nur, wenn das Auto sie hat.
- Service, Pickerl und Fahrten dieser Woche als Sensoren.
- „Letzter Befehl“ unterscheidet gesendet, bestätigt, abgelehnt und unklar.
- Aufsperren, Kofferraum, Hupe und Licht gibt es weiter nicht.

## 0.5.2
- **Letztes Wächter-Bild** als Bild-Entität: das Standbild zum letzten Wächter-Ereignis. Ab Werk aus; braucht in Panoptes das Recht
  „Standbild bei Ereignis“ oder „Aufnahmen“. Ohne Recht steht ein Hinweis im Bild.
- **Live-Bild** als Kamera mit Schalter „Live-Bild starten“ und Auswahl der Außenkamera. Ab Werk aus; braucht in Panoptes das neue
  Recht „Live-Bild“. Ohne Druck auf den Schalter wird das Auto nie gefragt, auch nicht von Dashboards. Endet nach 3 Minuten, beim
  Ausschalten oder ohne Zuschauer. Kein Ton, kein Innenraum.
- **Vorlage für die Nachricht aufs Handy** bei Person oder Bewegung, wahlweise mit Bild, mit Sperrzeit, auf Deutsch und Englisch.
- Kennt Panoptes im Auto das Live-Bild noch nicht, sagt die Integration, dass ein Update nötig ist.
- Die Form des Wächter-Ereignisses ist unverändert; bestehende Automationen laufen weiter.

## 0.5.1
- **Tuya-Schlüssel wird nicht mehr gespeichert.** Home Assistant spricht die Wallbox nicht selbst an und braucht ihn nicht.
  Beim ersten Start löscht die Integration einen schon gespeicherten Schlüssel; die übernommene Wallbox und ihr
  Diagnose-Sensor bleiben, niemand muss neu einrichten. Ältere Home-Assistant-Sicherungen können den Schlüssel noch enthalten.
- „Wallbox aus Panoptes übernehmen“ geht deshalb auch, wenn „Wallbox-Schlüssel weitergeben“ im Auto aus ist. Der Schalter
  darf für Home Assistant aus bleiben.
- Übernommen werden Adressen im Heimnetz und im Tailscale-Netz (100.64.0.0/10) sowie Namen wie `wallbox.local`, das
  Tuya-Protokoll 3.3 bis 3.5 und Geräte-IDs bis 64 Zeichen, gleich wie in Panoptes. 3.1 und 3.2 entfallen, Panoptes gibt
  sie nie heraus. Bereits übernommene Einträge bleiben, wie sie sind.
- **Wörter** wie in den anderen Panoptes-Teilen: „Akku“ statt „Ladestand“, „Klima“ statt „Klimaanlage“, „Entfrosten“ statt
  „Vorheizen + Entfrosten“, Schloss „Zugesperrt/Aufgesperrt“, Schalter Wächter „Scharf/Aus“. Entity-IDs bleiben gleich, auch
  bei neuen Einrichtungen. Selbst vergebene Namen ändern sich nicht.
- Der Gerätetracker zeigt den Grund, warum keine Position da ist (ab Panoptes 0.1.43.44).
- Fahrzeugbild bis 3 MB statt 2 MB, so viel gibt Panoptes heraus.
- Intern: Beispiele der Schnittstelle liegen unter `tests/vertraege/` und werden gegen den Code geprüft.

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
