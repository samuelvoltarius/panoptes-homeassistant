# Panoptes für Home Assistant

Verbindet **Panoptes** (App für BYD-Autos mit DiLink 3, 4 und 5) mit Home Assistant, in beide Richtungen.
Du gibst die Adresse ein, vergleichst eine Prüfzahl und tippst in Panoptes auf **Erlauben**. Passwörter brauchst du keine.

> Privates Projekt. Nicht von BYD und nicht mit BYD verbunden. Alle Marken gehören ihren Inhabern.

## Was du bekommst

**Vom Auto nach Home Assistant** (live per Push, sonst alle 30 s abgefragt)
- Sensoren: Akku, Reichweite, 12-V-Batterie, Lädt/Geparkt, Temperaturen und mehr
- **Wächter**: scharf, aus, startet, pausiert, Fehler
- **Gesundheit** von Panoptes und **„Reicht es noch?“**
- Ereignisse **Ankunft/Abfahrt** (nur der Name der gespeicherten Zone) und **Wächter-Ereignis** (Bewegung oder Person).
  Sie kommen auch als HA-Events: `panoptes_ankunft`, `panoptes_abfahrt`, `panoptes_waechter_ereignis`
- **Position** als `device_tracker` nur, wenn du sie zweimal erlaubst: in Panoptes („Position mit Home Assistant teilen“)
  **und** in den Optionen der Integration. Standard ist aus.
  Antwortet Panoptes ohne Position (nicht geteilt, kein GPS), steht sie auf „unbekannt“, „nicht verfügbar“ nur, wenn
  Panoptes nicht antwortet. Eine Position wird nie erfunden.
- **Gang** als Auswahl P, R, N, D. Ist er nicht bekannt, steht „unbekannt“ da. **Kilometerstand** als Gesamtzähler
  (`total_increasing`), passend für die Langzeitstatistik.

**Ab Panoptes 0.1.43.21** (nur im Modus „Direkt“; alle 5 Minuten abgefragt, ohne Push höchstens einmal je Minute, nur lesend)
- **Ladekosten** der letzten Ladung, im laufenden Monat und im laufenden Jahr, dazu **geladene kWh** je Monat und Jahr.
  Fehlt bei einer Ladung der Preis, zählt sie nie als 0 €: Das Attribut `vollstaendig` steht dann auf `false`, und ohne
  irgendeinen Preis bleibt der Wert „unbekannt“.
- **Ersparnis** gegenüber Benzin oder Diesel je Monat, Jahr und gesamt. Das ist **immer eine Schätzung**: Der Name sagt es,
  dazu kommen das Attribut `schaetzung: true` und der Hinweis aus Panoptes. Sie hängt von deinen eingetragenen Preisen und
  dem Vergleichsverbrauch ab. Beim Plug-in-Hybrid gibt es keinen Wert.
- **Dashcam-Clips**: Anzahl gesamt, heute und behalten sowie der Zeitpunkt des letzten Clips mit Auslöser. Es sind nur
  Zahlen und Zeiten, kein Bild, kein Video, kein Dateiname und kein Ort.
- **Meldungen des Autos**: Anzahl mit Liste als Attribut und die Ereignis-Entität „Meldung des Autos“ (kommt/geht), auch als
  HA-Event `panoptes_meldung`. Gibt dein Auto keine Meldungen heraus, steht „unbekannt“ da, nicht „0“.
- **Verbrauch laut BYD** (kWh/100 km) je Monat und Jahr, nur Summen aus dem Fahrtenbuch, keine einzelne Fahrt.

**Ab Panoptes 0.1.43.28** (nur im Modus „Direkt“, nur lesend, Werte aus der BYD-Cloud, höchstens einmal am Tag geholt)
- **Verbrauch Woche (BYD-Cloud)** und **Modell-Schnitt Woche**: dein Schnitt der letzten sieben Tage und der Schnitt des
  gleichen Modells, die einzelnen Tage als Attribut. Tage ohne Fahrt bleiben leer.
- **Fahrzeugbild**: das offizielle Bild deines Autos von BYD als Bild-Entität, nur zur Anzeige auf deinen eigenen Geräten.
- **Ladegrenze und Ladeende laut BYD-Cloud** erscheinen als Sensoren, sobald die Cloud sie meldet.

**Wallbox aus Panoptes übernehmen (ab 0.5.0, Panoptes 0.1.43.41, nur Weg „Direkt“)**
- Die Wallbox richtest du einmal im Auto ein. In den Optionen der Integration holt **„Wallbox aus Panoptes übernehmen“** die
  Einrichtung einer Tuya-Wallbox im Heimnetz (Gerät, Adresse, Modell) ab. Je Wallbox gibt es einen Diagnose-Sensor mit dem Modell.
- Den Tuya-Schlüssel übernimmt Home Assistant nicht (ab 0.5.1). Der Schalter **Wallbox-Schlüssel weitergeben** im Auto darf aus
  bleiben. Ein bis 0.5.0 gespeicherter Schlüssel wird beim ersten Start gelöscht; ältere Sicherungen von Home Assistant können
  ihn noch enthalten.
- Home Assistant überschreibt nie still: Eine abweichende Einrichtung ersetzt es nur, wenn du „ersetzen“ anhakst.
- Laden und Steuern gehen in dieser Version noch nicht über Home Assistant.

**Wächter-Bild, Live-Bild und Handy-Nachricht (ab 0.5.2, nur Weg „Direkt“)**

Alles hier ist ab Werk aus. Du schaltest die Entitäten beim Gerät ein und gibst Home Assistant in Panoptes am Auto
(*Einstellungen → Alle Einstellungen → Gekoppelte Geräte*) das passende Recht.
- **Letztes Wächter-Bild** (Bild-Entität, Recht „Standbild bei Ereignis“): das Standbild zum letzten Ereignis. Es wird nur nach
  einem Ereignis geholt und liegt nur im Arbeitsspeicher von Home Assistant. Fehlt das Recht, steht das im Bild.
- **Live-Bild** (Kamera, Recht „Live-Bild“, braucht eine Panoptes-Version, die dieses Recht kennt): zeigt erst etwas, wenn du den
  Schalter **„Live-Bild starten“** einschaltest. Vorher steht dort nur ein Hinweisbild, und kein Dashboard ruft das Auto auf.
  - Es endet nach 3 Minuten, beim Ausschalten oder wenn 45 Sekunden lang niemand zusieht.
  - Nur Außenkameras, kein Ton. Die Kamera wählst du vorher mit „Live-Bild: Kamera“.
  - Höchstens zehn Starts je Stunde und ein Zuschauer je Auto. Nach dem Start dauert es einige Sekunden bis zum ersten Bild.
  - Wer in deinem Home Assistant die Entitäten bedienen darf, kann das Live-Bild starten und sehen.
- **Nachricht aufs Handy** bei Person oder Bewegung, wahlweise mit Bild und mit Sperrzeit gegen viele Nachrichten. Vorlage in
  Home Assistant übernehmen: [Deutsch](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsamuelvoltarius%2Fpanoptes-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpanoptes%2Fwaechter_meldung.yaml) · [English](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsamuelvoltarius%2Fpanoptes-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpanoptes%2Fguardian_alert.yaml).
  Die App holt das Bild mit deiner eigenen Anmeldung bei Home Assistant, es steht kein Zugang zu Panoptes in der Nachricht.

Benutze den Wächter nur auf eigenem Grund.

**Von Home Assistant ins Auto** (nur Panoptes-eigene Funktionen)
- Schalter **Wächter** an/aus
- Gespeicherte **Panoptes-Einstellungen** als Schalter, Zahlen oder Auswahl
- Knöpfe für **Panoptes-Regeln**, aber nur für Regeln ohne Fahrzeugaktion
- Dienste `panoptes.ruhezeit` (Telegram stummschalten) und `panoptes.regel_ausfuehren`

**Übersicht statt Hunderte Werte (ab 0.4.3)**
- Ab Werk sind nur rund 25 Alltagswerte eingeschaltet (Akku, Reichweite, Laden, Schloss, Reifendruck, Wächter,
  Ladekosten …). Alle anderen Werte und Einstellungen sind angelegt, aber ausgeschaltet; du schaltest sie unter
  *Einstellungen → Geräte & Dienste → Panoptes → Gerät* mit einem Klick zu.
- Wer schon vor 0.4.3 eingerichtet hat, behält seine Auswahl. Der Dienst `panoptes.auf_alltag_beschraenken` schaltet
  auf Wunsch alles außer den Alltagswerten aus (`rueckgaengig: true` schaltet es wieder ein; von Hand Ausgeschaltetes
  bleibt immer aus).
- Werte, die Panoptes nur zeitweise meldet (z. B. nur beim Laden), zeigen dazwischen „–“ (Text) bzw. „Unbekannt“ (Zahl)
  statt „Nicht verfügbar“.

### Auto steuern (nur Weg „Direkt“)
Braucht Panoptes **0.1.43.68** im Auto. Erst dort erlauben: Einstellungen → Alle Einstellungen, „Home Assistant“ suchen, dann „Was Home Assistant darf“. Jede Gruppe hat ein eigenes Recht, alle sind ab Werk
aus. Danach gibt es die Entitäten in Home Assistant, dort sind sie ebenfalls ausgeschaltet, bis du sie einschaltest.

| Recht am Auto | Was Home Assistant dann kann | Bedingung |
|---|---|---|
| Standheizung und Klima | Klima an/aus mit Stufe oder Temperatur und Dauer, Entfrosten, Sitzheizung, Sitzlüftung, Umluft, Akku heizen, Camping | je nach Befehl nur bei eingeschaltetem oder nur bei ausgeschaltetem Auto |
| Laden | Ladegrenze, Ladeplan, Abfahrtszeit, „Jetzt laden“; bei Hybriden Antrieb und Zielladung | „Warm zur Abfahrt“ schaltest du am Auto ein |
| Wallbox | Start, Stopp, Ladestrom | Wallbox in Panoptes eingerichtet |
| Zusperren | Zusperren | Auto ausgeschaltet |
| Fenster | Öffnen, schließen, Spalt | nur im Stand; Automationen dürfen nur schließen |
| Service | Service, Pickerl und andere Termine, Fahrten dieser Woche als Summe | nur lesen |
| Ziel senden | Ziel ans Auto schicken, Navigation beenden | siehe unten |
| Ziele verwalten | Favoriten speichern und löschen | Zuhause und Arbeit sind geschützt |

- **Lenkradheizung, Klima-Automatik, Sitzlüftung, Schiebedach, Sonnenrollo und Hybrid** erscheinen nur, wenn dein Auto sie hat. Weiß
  Panoptes es nicht, schaltest du am Auto „Mein Auto hat: …“ ein.
- **„Letzter Befehl“** sagt, was bekannt ist: gesendet, vom Auto bestätigt, abgelehnt oder unklar. Gesendet heißt noch nicht erledigt.
- Ist Panoptes im Auto zu alt, steht beim Sensor „Steuerung“, dass ein Update nötig ist.

**Ziele:** Wähle einen Favoriten oder gib eine Adresse ein und drücke „Ins Auto schicken“. Oder nimm den Dienst `panoptes.ziel_senden`
mit `favorit`, `adresse`, `zone` oder Koordinaten, dazu bis zu 5 `zwischenstopps`. Passen mehrere Orte zur Adresse, gibt der Dienst
die Treffer zurück und sendet nichts. Am Auto erscheint eine Karte, dort startest du. Schaltest du am Auto „Ziele von meinen Geräten
gleich starten“ ein, startet die Navigation ohne Tipp, aber nur im Stand und wenn noch keine läuft.
Weitere Dienste: `ziel_speichern`, `ziel_loeschen` (nur durch eine Person, mit Ja), `navigation_beenden` (nur im Stand).

Gut zu wissen: Home Assistant schreibt Adresse und gewählten Favoriten in seinen eigenen Verlauf, wie jeden Zustand. Willst du das
nicht, nimm den Dienst oder schließe die beiden Entitäten in `recorder:` aus.

### Was es bewusst nicht gibt
- **Kein Aufsperren, kein Kofferraum, keine Hupe, kein Licht.** Das braucht jedes Mal einen Menschen mit Fingerabdruck oder
  Rückfrage am Handy. Home Assistant kann das nicht sicher nachweisen, deshalb gibt es diese Knöpfe hier nicht.
- **Tiermodus** zeigt Home Assistant nur an. Solange er läuft, nimmt das Auto keine Klima-Befehle an.
- **Die Ladegrenze geht nie per Sprache.** Laden, Fenster und Zusperren gibt die Integration für Sprachassistenten nicht frei.
- Regeln mit Fahrzeugaktion werden weder als Knopf angezeigt noch per Dienst ausgelöst.
- **Zugangseinstellungen** (Fernzugang, Login, Ports, adb) bleiben nur lesbar.
- **Keine Kamerabilder ohne dein Zutun.** Ab Werk ruft die Integration kein Kamerabild ab. Das Wächter-Bild und das Live-Bild
  brauchen je ein eigenes Recht in Panoptes und müssen hier eingeschaltet werden; das Live-Bild läuft außerdem nur nach einem
  Druck auf den Schalter. Aufnahmen und Clips holt sie nie. Wächter-Ereignisse tragen nur eine `ereignis_id`.
- Keine FIN, keine Koordinaten in Sensoren oder Logs. Der Diagnose-Download ist geschwärzt.

## Voraussetzungen
- Home Assistant **2025.2** oder neuer
- Panoptes **0.1.32** oder neuer (Ladekosten, Ersparnis, Clips, Meldungen und BYD-Verbrauch ab **0.1.43.21**, Wallbox übernehmen ab **0.1.43.41**)
- Home Assistant erreicht das Auto auf Port **8180**: gleiches WLAN oder gleiches Tailnet (Panoptes-Fernzugang)

**Unterwegs im Mobilfunk** geht es nur über Tailscale. Dass das Auto selbst über das Internet an Home Assistant sendet, kann
Panoptes noch nicht, dieser Weg ist deshalb ausgeblendet.

## Einrichten
Kurz: über HACS installieren, neu starten, Adresse eingeben, Prüfzahl vergleichen, Erlauben. Schritt für Schritt: [INSTALL.md](INSTALL.md).

**Entfernen:** Löschst du die Integration, widerruft Home Assistant die Kopplung sofort. Trennst du sie in Panoptes, meldet
Home Assistant „Erneut verbinden“.

## Lizenz
MIT, siehe [LICENSE](LICENSE).

## Entwicklung
Die Tests brauchen Linux oder macOS.
```bash
uv venv -p 3.14 .venv && . .venv/bin/activate
uv pip install -r requirements_test.txt
pytest
```
Die Tests laufen gegen ein nachgebautes Panoptes auf 127.0.0.1, das echtes SSE spricht. Jeder Test prüft am Ende, dass kein
Fahrzeug- oder Zugangs-Endpunkt aufgerufen wurde. Übersetzungen: `python scripts/gen_strings.py` erzeugt `strings.json`,
`translations/en.json` und `translations/de.json` aus einer Quelle. Schnittstelle: [docs/HA_VERTRAG.md](docs/HA_VERTRAG.md).
