# Vertrag: Home-Assistant-Integration „Panoptes“ ↔ Panoptes im Auto (v1.0)

Zwei Wege: **Webhook (Teil B)**, das Auto sendet ausgehend an das HA des Nutzers, und **„Direkt“ (Teil C)**, HA spricht die
Auto-API über Tailscale oder das Heim-WLAN.

**Stand Panoptes 0.1.32:** Nur Teil C ist im Auto gebaut.
- Teil B fehlt im Auto. Die Integration blendet den Weg bei neuen Einrichtungen aus (`WEBHOOK_VERFUEGBAR` in `const.py`).
- `ziel` antwortet `{"ok":false,"grund":"nicht_verfuegbar"}`. Die Integration bietet dafür keinen Dienst an.
- `geraet` liefert `autoId` statt `haId`, `dilink` ist `null`.
- Wächter-Ereignisse kommen per SSE als `{"art":"bewegung"|"person","zeit":ms,"ereignisId":"<32 hex>"}`. `erschuetterung` kommt nicht vor.
- `GET /api/waechter/standbild/<ereignisId>` braucht das Recht `standbild` oder `kamera`, sonst 403
  `{"ok":false,"grund":"nicht_erlaubt","recht":…,"text":…}`. Ab 0.5.2 holt die Integration
  es nach einem Ereignis, wenn die Entität „Letztes Wächter-Bild“ eingeschaltet ist und `rechte` im Zustand eines der beiden nennt.
  202 `noch_nicht` → bis zu fünf Versuche im Abstand von 3 s.
- `POST /api/live/v1/bild` `{"kamera":0–4}` (0 Rundumsicht, 1 vorne, 2 rechts, 3 hinten, 4 links) braucht das Recht `live`; `kamera`
  genügt nicht. Die Integration ruft es **nur** beim Einschalten des Schalters „Live-Bild starten“ auf, nie aus einer Kamera-Abfrage.
  - 403 mit `recht:"live"` = Recht fehlt · 403 ohne `recht` oder 404 = Panoptes zu alt · 409 `live_belegt` · 429 `zu_oft` oder
    `medien_tageslimit`.
  - 200 `application/vnd.panoptes.live`, bis die Verbindung endet. Stücke: 4 Byte Länge (big endian) des Rests, 1 Byte Typ, 4 Byte
    Kennung, Daten. Typ `0x10` Kopf (JSON), `0x11` Teil und `0x14` letzter Teil einer H.264-Nachricht (Annex B), `0x13` Ende (JSON mit `grund`).
  - Panoptes beendet nach 3 Minuten; die Integration zählt zusätzlich selbst. Beenden = Verbindung schließen.

Für Teil A bis C gilt: Es gibt **keine** Fahrzeugbefehle (Regel A) mit **einer** Ausnahme ab Panoptes 0.1.43.28: „Entfrosten“
(vorheizen und Scheiben frei) starten/stoppen (`preheat_defrost`, `preheat_defrost_off`), nur wenn der Autobildschirm dieser Kopplung das Recht
`klima` gegeben hat, Knöpfe neu standardmäßig ausgeschaltet, Start höchstens einmal je Minute (Rundgang 08.12.2026, H-4/H-5).
Alles Weitere regelt **Teil E** (eigene Rechte, nur Weg „Direkt“). Aufsperren, Kofferraum, Licht und Hupe bleiben gesperrt. Zugangseinstellungen bleiben nur lesbar (Regel B), und wir
setzen keine bestimmte HA-Installation voraus.

Beispiele aller Anfragen und Antworten des Wegs „Direkt“: `tests/vertraege/auto-ha/` (Test: `tests/test_vertraege.py`).

---
## Teil A – gemeinsam für beide Wege

### A1 Zustandsobjekt (Panoptes → HA)
```json
{
  "geraet": { "haId": "h-…", "name": "Dolphin Surf", "modell": "Dolphin Surf", "appVersion": "0.1.8", "dilink": 3 },
  "telemetrie": { "soc": 81.0, "ev_range_km": 260, "volt_12v": 13.1, "is_charging": false, "is_parked": true },
  "felder": [ { "key": "soc", "titel": "Akku", "typ": "sensor", "deviceClass": "battery", "stateClass": "measurement",
                "einheit": "%", "icon": "mdi:battery", "erweitert": false } ],
  "waechter": { "zustand": "scharf", "grund": null, "seit": 1761040000000 },
  "gesundheit": { "zustand": "ok", "punkte": [ { "id": "nicht_scharf", "ok": true, "titel": "…" } ] },
  "f1": { "stufe": "reicht", "grund": null },
  "ruhezeit": { "aktiv": false, "bis": null },
  "position": null
}
```
- `haId`: eigene Zufallskennung für HA. **Nicht** die Planer-`autoId` und nie die VIN. Sie bleibt je Auto gleich, auch bei neuer Kopplung.
- `telemetrie`-Schlüssel = TelemetryFieldCatalog (wie MQTT). `felder` = Katalog als Daten (Titel in der Panoptes-Sprache).
  **Nie** `lat/lon/elevation/heading/vin` in `telemetrie`.
- `waechter.zustand`: `scharf | startet | pausiert` (Wächter-Stopp, sicherer Ort, Zeitplan) `| aus | fehler`
  (Gesundheitsbefund nicht_scharf/keine_bilder).
- `gesundheit.zustand`: `ok | warnung` (nur mqtt_getrennt/telemetrie_alt) `| fehler`. `punkte[]` aus den Befund-Kennungen.
- `f1.stufe`: `reicht | knapp | reicht_nicht | keine_route | unbekannt`.
- `position` nur, wenn `ha.positionTeilen` = true (Standard aus, nurLesendExtern): `{lat, lon, genauigkeitM, zeit}`, sonst `null`.
  Ohne Position nennt Panoptes ab 0.1.43.44 daneben `positionGrund` (`teilen_aus|keine_position|nicht_angefragt`). HA zeigt dann „unbekannt“ und den Grund als Attribut;
  „nicht verfügbar“ nur, wenn Panoptes nicht antwortet. Unvollständige oder ungültige Koordinaten gelten als keine Position.
  HA legt zusätzlich nur bei eigener Option einen device_tracker an.
- Teil-Updates erlaubt: fehlende Schlüssel = unverändert. `null` = „nicht verfügbar“.

### A2 Ereignisse (Panoptes → HA)
`{"art":"ankunft"|"abfahrt","ort":"Zuhause"|null,"zeit":ms}` (nur Zonenname, keine Koordinaten) ·
`{"art":"ereignis","was":"bewegung"|"person"|"erschuetterung","zeit":ms}` (keine Bilder) ·
`{"art":"waechter","zustand":"…"}`.

### A3 Aufträge HA → Panoptes – **abschließende Erlaubnisliste**, im Auto hart geprüft
| typ | Felder | Wirkung |
|---|---|---|
| `einstellung` | `key`, `wert` | wie `PUT /api/einstellungen` mit den Rechten einer Kopplung `art=homeassistant` (nurLesendExtern, gefahr, bestaetigung, min/max/option) |
| `waechter` | `an` (bool) | Wächter scharf/aus |
| `ruhezeit` | `minuten` 0–1440 | Telegram-Ruhezeit (0 = beenden) |
| `ziel` | `text` **oder** `name`,`lat`,`lon` | über diesen Weg `nicht_verfuegbar`; Ziele gehen über Teil G |
| `regel` | `id` | nur bei `ausloesbar:true` (siehe A4) |
Alles andere → Quittung `{ok:false, grund:"unbekannt"}`, und es passiert **nichts**.
Jeder Auftrag hat eine `id` (`a-<hex>`). Das Auto führt jede id höchstens **einmal** aus und merkt sich die letzten 200 ids.

### A4 Regeln
`{"regeln":[{"id","name","ausloesbar":bool,"grund":"fahrzeugaktion"|null}]}`. `ausloesbar:false` bei jeder Aktion aus
VehicleControlCatalog oder riskyActions des Community-Servers, dazu MQTT senden, Regeln schalten, Shell. **Im Zweifel false.**

### A5 Einstellungen
Schema und Werte genau wie `GET /api/einstellungen/schema` bzw. `GET /api/einstellungen` (EINSTELLUNGEN_SCHEMA.md).
HA legt nur Felder mit `nurLesendExtern:false` an, ohne `gefahr`, `bestaetigung`, `neustartNoetig`, `geheim`, `alias`.
**`ha.mqttDiscoveryAus`** (bool): HA setzt das Feld beim Einrichten auf true und beim Entfernen auf false (nur per Direkt-Modus oder als Auftrag).

---
## Teil B – Webhook (Standard)

### B1 Einrichtung („3 Tipps“)
1. Nutzer in HA: „Panoptes hinzufügen“ → „Über das Internet“. HA ermittelt seine Adressen und meldet sie in dieser Reihenfolge:
   - Nabu-Casa-Remote-UI `https://<id>.ui.nabu.casa`. Diese Adresse ist E2E; **Cloudhooks (hooks.nabu.casa) werden nicht verwendet.**
   - eigene externe HTTPS-Adresse
   - interne Adresse, nur für das Heim-WLAN
   Ohne externe Adresse warnt HA: „nur im Heim-WLAN“.
2. HA erzeugt einen **Einrichtungs-Webhook** `w0`, einen **Einmal-Schlüssel** `k` (≥ 24 Byte, base64url) und eine **Prüfzahl** `p`.
   Daraus wird der Einrichtungstext (eine Zeile, höchstens ~400 Zeichen):
   `PANOPTES-HA1 <base64url(JSON)>` mit JSON
   `{"v":1,"n":"Home Assistant Zuhause","u":["https://…ui.nabu.casa","http://192.168.1.5:8123"],"w":"<w0>","k":"<k>","p":"4711","bis":<ms>}`
   HA zeigt den Knopf **„An meinen Panoptes-Bot senden“** (`https://t.me/share/url?url=<Text>`) und den Text zum Kopieren.
3. **Auto (Telegram-Bot oder Panoptes-Web „Home Assistant verbinden“, Feld zum Einfügen):** erkennt `PANOPTES-HA1` und fragt:
   „Home Assistant ‚Zuhause‘ verbinden? Prüfzahl 4711 [Erlauben] [Ablehnen]“. Im Bot zählt das nur, wenn Absender und Chat dem Besitzer gehören.
   Abgelaufen (`bis`) → ablehnen. Der Text wird nicht geloggt.
4. Nach **Erlauben** schickt das Auto `POST <u[i]>/api/webhook/<w0>`:
   `{"v":1,"art":"hallo","k":"<k>","geraet":{…A1.geraet…}}`
   HA antwortet `200 {"ok":true,"webhook":"<w1>","geheimnis":"<32 Byte base64url>","sendeTaktS":60}`.
   Danach ist `w0` sofort ungültig (Telegram kannte `w0` und `k`, aber nicht `w1` und `geheimnis`).
   Falscher oder alter `k` → `{"ok":false,"grund":"schluessel"}`. Abgelaufen → `{"ok":false,"grund":"abgelaufen"}`.
5. Ab jetzt nutzt das Auto nur noch `w1` + `geheimnis`. HA schließt die Einrichtung ab, auch ohne offenes Browserfenster.

### B2 Laufender Betrieb: `POST <u[i]>/api/webhook/<w1>`
Kopf `Authorization: Bearer <geheimnis>`, `Content-Type: application/json`. Das Auto probiert `u[]` der Reihe nach und merkt sich die zuletzt
erfolgreiche Adresse. **Nur HTTPS**, außer die Adresse ist privat (RFC1918/ULA/`.local`).
```json
{ "v":1, "art":"zustand", "seq":42, "zeit":1761040000000,
  "zustand": { …A1, Teil-Update… },
  "ereignisse": [ …A2… ],
  "quittungen": [ { "id":"a-1f", "ok":true }, { "id":"a-20", "ok":false, "grund":"nurLesendExtern" } ],
  "etags": { "schema":"s-3f", "werte":"w-8c", "regeln":"r-11" },
  "schema": { … nur wenn gewünscht … }, "werte": { …GET /api/einstellungen… }, "regeln": [ … ] }
```
Antwort `200`:
```json
{ "ok":true,
  "auftraege":[ { "id":"a-21","typ":"einstellung","key":"planner.reserve","wert":20 }, { "id":"a-22","typ":"waechter","an":false } ],
  "wuensche": { "schema":true, "werte":false, "regeln":false },
  "sendeTaktS": 60 }
```
- `wuensche`: HA fordert an, was ihm fehlt oder dessen etag sich geändert hat. Das Auto schickt es **gleich** im nächsten POST mit.
- **Aufträge** bleiben in HA stehen, bis eine Quittung kommt. Das Auto bekommt sie also ggf. mehrfach und führt jede id nur einmal aus.
- **`"art":"warte"`** (Lange Abfrage, optional): `{"v":1,"art":"warte","maxS":25}`. HA hält die Antwort bis 25 s offen und antwortet
  sofort, sobald ein Auftrag da ist. Das Auto nutzt es nur bei ACC an oder wenn ein Panoptes-Fenster offen ist; sonst reicht der Sendetakt.
- Sendetakt: Bei Änderung sofort (gedrosselt wie MQTT minInterval), sonst alle `sendeTaktS` (geparkt), höchstens 1 POST je 5 s.
  Funkloch: in die Warteschlange (höchstens 50 Ereignisse, Zustand nur der neueste), dann Backoff 5 s … 15 min.
- Antwortcodes: `401 {"ok":false,"grund":"geheimnis"}` → Kopplung kaputt, dem Nutzer melden. **`{"ok":false,"grund":"widerrufen"}`**
  (Grabstein, HA hat die Integration entfernt) → Geheimnis löschen, Panoptes/Telegram melden „Home Assistant getrennt“.
  Ein **leerer 200** (HA kennt den Webhook gerade nicht, z. B. beim Neustart) zählt **nicht** als Widerruf, sondern führt zu Backoff.
- Größe: höchstens 256 KB je POST (Schema einzeln, wenn nötig).

### B3 Trennen
- **In HA entfernt:** HA hinterlegt für `w1` 90 Tage einen Grabstein, der mit `{"ok":false,"grund":"widerrufen"}` antwortet.
  `ha.mqttDiscoveryAus` setzt HA vorher per Auftrag auf false zurück (best effort).
- **In Panoptes getrennt** (Liste „Gekoppelte Geräte“ mit `art:"homeassistant"`, `modus:"webhook"`): Das Auto sendet einmal
  `{"v":1,"art":"tschuess"}` und löscht dann das Geheimnis. HA meldet „Erneut verbinden“.

---
## Teil C – Direkt (Tailscale / Heim-WLAN), wie bisher gebaut
- Kopplung `POST /auth/kopplung/anfrage {geraet, pruefzahl, art:"homeassistant"}` → Abholen des JWT. Täglich `POST /api/sitzung/erneuern`.
  Abmelden mit `POST /api/sitzung/abmelden`.
- `GET /api/ha/v1/zustand` (A1, `?position=1`), `GET /api/ha/v1/ereignisse` (SSE: `event: zustand|ankunft|abfahrt|waechter|ereignis`,
  `: ping` alle 25 s, höchstens 2 Streams je kid, bei Widerruf schließen), `GET /api/ha/v1/regeln` (A4), `POST /api/ha/v1/aktion` (A3 ohne
  `einstellung`; Einstellungen über `PUT /api/einstellungen`). Alle Pfade gehören ausdrücklich in die Kopplungs-Erlaubnisliste.
- mDNS `_panoptes._tcp` **Standard aus** (`ha.mdns`, nurLesendExtern). TXT nur eine eigene Zufalls-`id`, `api=1`.
- Fehlt die Schnittstelle (404), bricht HA die Einrichtung ab und meldet sich selbst ab.

### C1 Wallbox-Einrichtung übernehmen (ab Panoptes 0.1.43.41, HA 0.5.0, nur Weg „Direkt“)
- Nur lesen: `GET /api/wallbox/einrichtung` (Vertrag `wallbox-einrichtung/1`, nur für Kopplungsart `homeassistant`/`cockpit`, sonst
  403 `nur_cockpit_oder_ha`) und `GET /api/wallbox/modelle` (Tuya-/Modbus-Liste mit sha256, für die DP-Zuordnung).
- `POST /api/wallbox/teilen` ruft HA nie auf. Den Schalter „Wallbox-Schlüssel weitergeben“ (ab Werk aus) setzt nur der Besitzer am Auto
  oder im Heimnetz mit Login.
- Auslöser nur von Hand: Optionen → „Wallbox aus Panoptes übernehmen“. HA zeigt Titel und Modell und speichert erst nach Bestätigung.
  Weicht eine schon übernommene Einrichtung ab, muss „ersetzen“ ausdrücklich angehakt werden. Gleiche Einrichtung → nichts zu tun.
- Übernommen wird nur Tuya im Heimnetz (`zugang` = `lan`): `geraeteId` `[A-Za-z0-9]{6,64}`, `version` 3.3–3.5, `modell`,
  DP-Zuordnung (eigene `zuordnung` vor Modellliste), `ip` = IPv4 aus 10/8, 172.16/12, 192.168/16, 100.64/10 (Tailscale) oder ein
  Name im Heimnetz. Höchstens 4 Geräte. Unvollständige Geräte werden übersprungen. Prüfdaten dazu:
  `tests/vertraege/wallbox-einrichtung.regeln.json`. evcc/HA als Quelle → nichts zu übernehmen.
- **`localKey` übernimmt HA nicht** (ab 0.5.1), auch wenn das Auto ihn mitschickt; `schluesselGeteilt` spielt für HA keine Rolle.
  Bis 0.5.0 gespeicherte Schlüssel löscht die Migration auf Eintragsversion 1.2.
- `geraeteId` und `ip` liegen nur in den Config-Entry-Daten (`wallbox`), nie in Logs, Entitäten, Attributen; die Diagnose
  schwärzt sie. Entität je Gerät: Diagnose-Sensor „Wallbox …“ mit dem Modell. Steuern/Freigaben übernimmt HA nicht.

---
## Teil E – Steuerung (ab der Panoptes-Version nach 0.1.43.67, nur Weg „Direkt“)
Home Assistant kann, was auch die Handy-App kann, mit den Ausnahmen unten. Ein Pfad: `/api/ha/v1/steuerung`, nur für Kopplungen der
Art `homeassistant`. Jede andere Art, der Login ohne Kopplung und der Webhook-Weg (Teil B) bekommen 403 bzw. kennen die Aktionen nicht.

**Rechte.** Je Gruppe ein eigenes Recht, neu immer **aus**, vergeben nur am Autobildschirm. Das alte Recht `klima` („Vorheizen +
Entfrosten“ über `/api/ha/v1/aktion`) öffnet hier nichts. Ohne Recht: 403 `nicht_erlaubt` mit `recht`, und HA legt die Entität nicht an.

| Recht | `aktion` | Felder |
|---|---|---|
| `standheizung` | `klima_an` | `stufe` 1–17 **oder** `tempC` 17–33, `minuten` 5–30 |
| | `klima_aus`, `heizen_stoppen` | – |
| | `vorheizen_entfrosten` | `stufe` oder `tempC`, `minuten` 10–30; oder `was:"aus"` |
| | `sitzheizung` | `sitz` `fahrer`/`beifahrer`, `stufe` 0–2 |
| | `komfort` | `was` aus der Liste `komfort` im Stand |
| | `akku_heizen`, `camping` | `an` |
| `laden` | `ladegrenze` | `prozent` |
| | `ladeplan` | `einstellungen` (`modus`, `abfahrt`, `mindestladung`, `ziel`, `vorklima`, `akkuwarm`) oder `was` `sofort`/`sofort_aus`/`weiter` |
| `wallbox` | `wallbox` | `was` `start`/`stop`/`strom`, `strom`, `ladepunkt` |
| `ziel` | – | Ziele, Favoriten und Navigation laufen über Teil G |
| `zusperren` | `zusperren` | – |
| `fenster` | `fenster` | `fenster` `vl`/`vr`/`hl`/`hr`/`alle`, `dach` und `rollo` nur bei Ausstattung `ja` (Teil F); `ziel` `zu`/`auf`/(`spalt` nur `alle`), `bestaetigt` beim Öffnen |
| `laden` | `hybrid` | nur bei Ausstattung `hybrid` = `ja`, nur wach und im Stand: `was` `ev`/`hev`/`zielladung`, bei `zielladung` `prozent` 15–70 |
| `service` | nur lesen | – |

**Antwort auf POST:** `{"ok":true,"gesendet":true,"bestaetigt":false,…}`. `bestaetigt` ist nur `true`, wenn das Auto, die Wallbox oder der
Plan die Änderung zurückgemeldet hat. Ablehnung: `{"ok":false,"gesendet":false,"bestaetigt":false,"grund":"…"}` mit 400, 403, 409 oder 429.
Wichtige Gründe: `auto_aus` (geht nur bei wachem Auto), `auto_laeuft` (geht nur bei ausgeschaltetem Auto), `nicht_im_stand`, `aktion_bestaetigen`, `nicht_unterstuetzt`, `tiermodus_aktiv`,
`nur_am_auto`, `ratenlimit`.

**Sperren.** Alles läuft über denselben Einstieg wie die Handy-App: Cloud-Befehle nur bei ausgeschaltetem Auto, Fenster nur im Stand,
gemeinsames Limit je Kopplung. Dazu 60 s Abstand zwischen zwei Starts derselben Heiz-Aktion. Solange der Tiermodus läuft, nimmt das Auto
von HA keine Klima-Befehle an. `POST /api/ladeplan` und `/api/camping*` sind für HA zu; `camping` mit `an:true` über `/api/ha/v1/aktion`
braucht `standheizung`.

**GET** liefert nur Blöcke, deren Recht da ist (nicht lesbar = `null`): `version`, `rechte`, `im_stand`, `auto_aus`, `fahrzeug`
(`klima`, `sitze`, `akku_heizen`), `komfort` (was dieses Auto kann), `temperatur` `{art: stufe|grad|unbekannt, min, max}`, `camping`
(mit `trockenlauf`: Panoptes heizt dann nicht wirklich), `tiermodus`, `ladegrenze`, `ladeplan` (mit `freigegeben`; `false` = nur Probelauf),
`wallbox` (nur am Auto freigegebene Ladepunkte), `service`, `fahrten` (Summen der Woche). **Nie Koordinaten oder VIN.**

**Ältere Panoptes-Version:** 403 ohne `recht` oder 404 → HA zeigt „Panoptes im Auto aktualisieren“, keinen Fehler.

**Absichtlich nicht dabei:** Aufsperren und Kofferraum (das Auto verlangt je Vorgang eine frische Unterschrift mit Fingerabdruck oder
Gesicht; ein HA-Code beweist das nicht), Hupe, Licht, Warnblinker und Tiermodus einschalten (brauchen immer einen Menschen; HA kann das
nicht beweisen, auch ein fremdes Programm mit Zugriffsschlüssel trägt eine Benutzerkennung), Lenkradheizung, Klima-Automatik und
Schiebedach (Panoptes erkennt nicht, ob das Auto sie hat), „Warm zur Abfahrt“ einschalten und die Erlaubnis zum Schalten (nur am Auto).
Die **Ladegrenze** gibt es nie per Sprache; HA gibt sie für Assist nicht frei.

## Teil F – Sonderausstattung (für alle Apps)

`GET /api/system/capabilities` und `GET /api/ha/v1/steuerung` tragen:

```json
"ausstattung":       {"lenkradheizung":"nein","klimaautomatik":"nein","sitzlueftung":"unbekannt","sitzheizung_hinten":"nein",
                      "schiebedach":"nein","sonnenrollo":"unbekannt","heckklappe":"unbekannt","hybrid":"nein"},
"ausstattungQuelle": {"lenkradheizung":"modell","sonnenrollo":"keine", "…":"auto | modell | nutzer | keine"}
```

- Werte immer `ja`, `nein` oder `unbekannt`. Ein Knopf erscheint nur bei `ja`.
- Reihenfolge: „Mein Auto hat …“ (Einstellung `ausstattung.<name>`, ab Werk aus, nur am Auto), dann Meldung des Autos bzw.
  der BYD-Cloud, dann belegtes Modellprofil, sonst `unbekannt`. Der Schalter übersteuert auch ein `nein`.
- `sitzheizung_hinten` ist nur Auskunft: Panoptes hat dafür keinen Befehl und keinen Schalter.
- Diese Befehle bestätigt das Auto meist nicht: „gesendet“ anzeigen, nicht „erledigt“.

`GET /api/pflege` ist für Cockpit und Home Assistant (dort nur mit Recht `service`) gekürzt lesbar:
`{ok, service:{restTage,restKm,stufe}|null, eintraege:[{art:"pickerl|service|reifen|eigener", name|null, datum, restTage, restKm, stufe}]}`.
Eigene Bezeichnungen kommen als `art:"eigener"` ohne Namen, Radsätze gar nicht. Ändern geht nur am Auto.

## Teil G – Ziele und Navigation (für alle Apps)

`GET|POST /api/ziele/v1`, nur gekoppelte Geräte (Handy, Cockpit, Home Assistant). `capabilities.ziele` = 1 heißt: vorhanden.

| Recht | Handy | Cockpit, Home Assistant | erlaubt |
|---|---|---|---|
| Ziel senden | `route` (wie bisher) | `ziel`, ab Werk aus, nur am Auto vergeben | Stand, `suche`, `adresse`, `senden`, `beenden` |
| Ziele verwalten | `ziele_verwalten` | `ziele_verwalten` | `speichern`, `umbenennen`, `loeschen`, dazu `suche`; überall ab Werk aus, nur am Auto vergeben |

Clients fragen nicht nach Rechtenamen, sondern lesen `darf`.

**GET** (eines der beiden Rechte nötig):

```json
{"ok":true,"version":1,"darf":{"senden":true,"verwalten":false},"gleichStarten":false,
 "fuehrung":{"zustand":"keine | startet | laeuft | fehler","grund":null},
 "ziel":{"status":"…","grund":null,"km":42.5,"zeit":1800000000000},
 "orte":[{"id":"o_1a2b3c4d","name":"Hafen","art":"zuhause | arbeit | ort","aenderbar":true}]}
```

`orte` sind Favoriten und Zuhause, nie mit Koordinaten. `ziel` gilt nur für das fragende Gerät:

| `ziel.status` | Bedeutung |
|---|---|
| `keiner` | nichts gesendet (auch nach einem Neustart von Panoptes) |
| `wird_berechnet` | das Auto plant gerade |
| `wartet` | liegt bereit, das Auto ist ausgeschaltet |
| `angekommen` | die Karte ist im Auto, noch ohne Antwort |
| `angenommen` / `abgelehnt` | Tipp am Auto |
| `gestartet` | die Navigation wurde ohne Tipp gestartet (Schalter unten); ob sie läuft, sagt `fuehrung` |
| `ersetzt` | inzwischen kam ein anderes Ziel |
| `fehler` | siehe `grund` |

**POST** `{aktion, …}`; einen Punkt beschreibt `ort_id` **oder** `lat`, `lon`, (`name`) **oder** `adresse` (3–80 Zeichen):

| `aktion` | Felder | Antwort |
|---|---|---|
| `suche` | `q` | `treffer:[{name, zusatz?, lat, lon}]`, höchstens 6, ohne Entfernung |
| `adresse` | `lat`, `lon` | `name` |
| `senden` | `ziel` Punkt, `zwischenziele` höchstens 5 Punkte in Reihenfolge | `gesendet:true, bestaetigt:false, status:"wird_berechnet"` |
| `beenden` | – | nur im Stand: `gesendet:true, bestaetigt:false` |
| `speichern` | `name`, dazu `lat`/`lon` oder `adresse` | `id, name`, `bestaetigt:true` |
| `umbenennen` | `id, name` | `id, name`, `bestaetigt:true` |
| `loeschen` | `id, bestaetigt:true` | `bestaetigt:true` |

- **Nie raten:** Passt eine `adresse` auf mehrere Orte, kommt 409 `mehrdeutig` mit `treffer` und `stelle` (0 = Ziel, 1–5 =
  Zwischenziel). Die App zeigt die Treffer, der Nutzer wählt, sie sendet Koordinaten. Kein Treffer: 404 `nicht_gefunden`.
- **Starten:** Ab Werk erscheint am Auto nur die Karte; erst der Tipp dort startet. Mit dem Schalter „Ziele von meinen
  Geräten gleich starten“ (`navi.gleichStarten`, ab Werk aus, nur am Auto) startet die Navigation von selbst, aber nur bei
  eingeschaltetem, stehendem Auto und ohne laufende Navigation. Sonst bleibt es bei der Karte, auch nach dem Aufwachen.
- **Geschützt:** Zuhause, Arbeit und Orte mit weiterer Aufgabe (Ruhezone, privater Bereich, Stromtarif) ändert kein Gerät
  aus der Ferne: 409 `geschuetzt` (`aenderbar:false`).
- Gründe: `nicht_erlaubt` (mit `recht`), `werte`, `mehrdeutig`, `nicht_gefunden`, `ort_unbekannt`, `geschuetzt`,
  `name_vergeben`, `bestaetigung_fehlt`, `zu_viele`, `nicht_im_stand`, `keine_fuehrung`, `kein_planer`, `keine_position`,
  `laeuft_schon`, `zu_oft`, `kein_netz`, `planer`.
- Suchtext, Namen und Koordinaten stehen nur im Rumpf, nie in Adresse, Protokoll oder Diagnose. Die Position des Autos wird
  nie herausgegeben.

Der Launcher am Auto benutzt dieselbe Ausführung unter `POST /api/launcher/v1/navi/`: `angebot` (wartende Karte), `angebot_start`
`{id}`, `angebot_nein` `{id}` und `ziele` `{aktion: liste | speichern | umbenennen | loeschen, …}`. `plan` und `start` nehmen als `ziel`
auch `{"ort_id":"o_…"}`.

## Prüfpunkte für das Auto
1. Ein Auftragstyp außerhalb von A3 → Quittung `unbekannt`, keine Wirkung. Auch `typ:"einstellung"` mit `key` remote./auth./adb./deterrent.* → `nurLesendExtern`.
2. Gleiche Auftrags-id zweimal → nur einmal ausgeführt.
3. `ziel` über A3 hat keine Wirkung; Ziele aus Teil G zeigen am Auto eine Karte; gleich starten sie nur mit dem Schalter am Auto, im Stand und ohne laufende Navigation.
4. `regel` mit Fahrzeugaktion → `fahrzeugaktion`, keine Wirkung.
5. Einrichtungstext abgelaufen, falscher Schlüssel oder fremder Chat → nichts passiert.
6. Kein HTTP an öffentliche Adressen. Geheimnis, Webhook-id und Einrichtungstext nie im Log.
7. Grabstein-Antwort → Geheimnis gelöscht. Leerer 200 → kein Löschen.
8. Teil E: ohne Recht 403 und keine Wirkung; alte Kopplung mit `klima` bekommt nichts Neues; Webhook nie (`HaSteuerungTest`).
