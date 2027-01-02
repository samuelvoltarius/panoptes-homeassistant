"""Konstanten der Panoptes-Integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "panoptes"
HERSTELLER: Final = "Panoptes"

CONF_URL: Final = "url"
CONF_CODE: Final = "code"  # Code oder Link aus Panoptes „Alles verbinden“ (nur im Formular)
CONF_TOKEN: Final = "token"
CONF_KOPPLUNG_ID: Final = "kopplung_id"
CONF_AUTO_ID: Final = "auto_id"

CONF_MODUS: Final = "modus"
MODUS_DIREKT: Final = "direkt"
MODUS_WEBHOOK: Final = "webhook"
CONF_WEBHOOK_ID: Final = "webhook_id"
CONF_GEHEIMNIS: Final = "geheimnis"
CONF_ADRESSEN: Final = "adressen"

# Weg (e) Webhook – Vertrag Teil B. Panoptes 0.1.32 sendet noch nicht von selbst an HA: Ohne Gegenstelle bleibt der
# Weg bei neuen Einrichtungen ausgeblendet. Einschalten, sobald eine Panoptes-Version ihn kann.
WEBHOOK_VERFUEGBAR: Final = False
EINRICHTUNG_PRAEFIX: Final = "PANOPTES-HA1"
EINRICHTUNG_GUELTIG: Final = timedelta(minutes=10)
SENDETAKT_S: Final = 60
WARTEN_MAX_S: Final = 25
MAX_AUFTRAEGE: Final = 20
GRABSTEIN_DAUER: Final = timedelta(days=90)
GRABSTEIN_SPEICHER: Final = "panoptes.grabsteine"
# Ohne Lebenszeichen so lange gilt die Verbindung als getrennt (geparkt sendet das Auto alle SENDETAKT_S).
STILLE_BIS_GETRENNT: Final = timedelta(minutes=5)

MQTT_DISCOVERY_AUS: Final = "ha.mqttDiscoveryAus"

# Wallbox-Einrichtung aus Panoptes (ab Panoptes 0.1.43.41, Vertrag wallbox-einrichtung/1). Liegt nur in den
# Config-Entry-Daten, seit 0.5.1 ohne den Tuya-localKey.
CONF_WALLBOX: Final = "wallbox"
WALLBOX_VERTRAG: Final = "wallbox-einrichtung/1"
WALLBOX_MAX_GERAETE: Final = 4

OPT_POSITION: Final = "position"
OPT_EINSTELLUNGEN: Final = "einstellungen"

STANDARD_PORT: Final = 8180

# Polling nur als Rückfall, wenn kein Push (SSE) läuft. Auftrag: höchstens 60 s.
POLL_OHNE_PUSH: Final = timedelta(seconds=30)
# Bei laufendem Push nur noch ein seltener Abgleich.
POLL_MIT_PUSH: Final = timedelta(minutes=5)
# H-2 (Rundgang 08.12.2026): Schläft das Auto oder ist es weg, nach jedem weiteren Fehler den Takt verdoppeln,
# höchstens bis hierher. Der erste Erfolg setzt ihn zurück.
POLL_HOECHSTENS: Final = timedelta(minutes=10)
SITZUNG_ERNEUERN: Final = timedelta(hours=24)
REGELN_NEU_LADEN: Final = timedelta(minutes=15)
# Panoptes 0.1.43.21: GET /api/ha/v1/daten (Ladekosten, Ersparnis, Clips, Meldungen). Der Server rechnet höchstens
# alle 30 s neu, 60 s reichen. Ältere Panoptes kennen den Endpunkt nicht (404) → stündlich erneut fragen.
DATEN_ABRUF: Final = timedelta(seconds=60)
DATEN_FEHLT_NEU_FRAGEN: Final = timedelta(hours=1)

KOPPLUNG_ART: Final = "homeassistant"
KOPPLUNG_ABFRAGE_STANDARD_S: Final = 2.0
KOPPLUNG_HOECHSTENS_S: Final = 150.0  # Server: 2 min gültig + Puffer

# Regel A: HA darf nur diese Panoptes-eigenen Aktionen auslösen. Einzige Ausnahme (Alfred 03.12.2026, ab Panoptes
# 0.1.43.28): „Vorheizen + Entfrosten“ an/aus. Panoptes nimmt es nur an, wenn der Besitzer der Kopplung am Autobildschirm
# das Recht „klima“ gegeben hat; ohne das Recht legt HA die Knöpfe gar nicht an. Alles Weitere nur über STEUER_AKTIONEN.
AKTION_VORHEIZEN: Final = "preheat_defrost"
AKTION_VORHEIZEN_AUS: Final = "preheat_defrost_off"
RECHT_KLIMA: Final = "klima"
# H-4 (Rundgang 08.12.2026): höchstens ein Start je Minute aus HA (Automation in einer Schleife, Doppeltipp). Aus geht immer.
KLIMA_START_ABSTAND_S: Final = 60.0
ERLAUBTE_AKTIONEN: Final = frozenset({"waechter", "ruhezeit", "regel", AKTION_VORHEIZEN, AKTION_VORHEIZEN_AUS})

# Vertrag Teil E: /api/ha/v1/steuerung, nur Weg „Direkt“. Aktion → Recht dieser Kopplung (vergibt nur der Autobildschirm, neu immer
# aus). Das Auto prüft selbst; diese Liste ist die zweite Sperre. Absichtlich nicht dabei: Aufsperren, Kofferraum, Hupe,
# Licht, Warnblinker, Tiermodus.
RECHT_STANDHEIZUNG: Final = "standheizung"
RECHT_LADEN: Final = "laden"
RECHT_WALLBOX: Final = "wallbox"
RECHT_ZIEL: Final = "ziel"
RECHT_ZUSPERREN: Final = "zusperren"
RECHT_FENSTER: Final = "fenster"
RECHT_SERVICE: Final = "service"
STEUER_AKTIONEN: Final[dict[str, str]] = {
    "klima_an": RECHT_STANDHEIZUNG,
    "klima_aus": RECHT_STANDHEIZUNG,
    "vorheizen_entfrosten": RECHT_STANDHEIZUNG,
    "sitzheizung": RECHT_STANDHEIZUNG,
    "komfort": RECHT_STANDHEIZUNG,
    "akku_heizen": RECHT_STANDHEIZUNG,
    "heizen_stoppen": RECHT_STANDHEIZUNG,
    "camping": RECHT_STANDHEIZUNG,
    "ladegrenze": RECHT_LADEN,
    "ladeplan": RECHT_LADEN,
    "wallbox": RECHT_WALLBOX,
    "hybrid": RECHT_LADEN,
    "zusperren": RECHT_ZUSPERREN,
    "fenster": RECHT_FENSTER,
}
STEUER_RECHTE: Final = frozenset(STEUER_AKTIONEN.values()) | {RECHT_SERVICE}

# Vertrag Teil G: /api/ziele/v1 (Ziele, gespeicherte Orte, Navigation beenden), ebenfalls nur „Direkt“ und je ein eigenes Recht.
RECHT_ZIELE_VERWALTEN: Final = "ziele_verwalten"
ZIELE_AKTIONEN: Final = frozenset({"senden", "beenden", "speichern", "loeschen"})
ZIELE_RECHTE: Final = frozenset({RECHT_ZIEL, RECHT_ZIELE_VERWALTEN})

# Regel A/B, zweite Sperre auf HA-Seite (der Server prüft selbst): Einstellungen mit diesen
# Präfixen legt HA nie als schreibbare Entität an, egal was das Schema sagt.
GESPERRTE_EINSTELLUNGS_PRAEFIXE: Final = (
    "deterrent.",
    "remote.",
    "auth.",
    "adb.",
    "kopplungen.",
    "ha.",
    "telegram.botToken",
    "planner.memberToken",
    "planner.autoId",
    "update.",
)

WAECHTER_ZUSTAENDE: Final = ["scharf", "aus", "startet", "pausiert", "fehler"]
GESUNDHEIT_ZUSTAENDE: Final = ["ok", "warnung", "fehler"]
F1_STUFEN: Final = ["reicht", "knapp", "reicht_nicht", "keine_route", "unbekannt"]
FAHRT_EREIGNISSE: Final = ["ankunft", "abfahrt"]
MELDUNG_EREIGNISSE: Final = ["kommt", "geht"]
# Ab Panoptes 0.1.43.21 nur noch diese Werte (nie UNKNOWN); alles andere → unbekannt.
GANG_WERTE: Final = ["P", "R", "N", "D"]
# kWh/100 km laut BYD: außerhalb dieses Bereichs ist der Rohwert unbrauchbar (z. B. 309,6) → unbekannt.
VERBRAUCH_50KM_BEREICH: Final = (5.0, 60.0)
FELD_VERBRAUCH_50KM: Final = "consumption_50km"
# Reichweite: über 1000 km ist ein Platzhalter des Autos (am 03.12. einmal 1023 statt 150) → letzter gültiger Wert.
FELD_REICHWEITE: Final = "ev_range_km"
REICHWEITE_MAX_KM: Final = 1000
WAECHTER_EREIGNISSE: Final = ["bewegung", "person", "erschuetterung"]

EVENT_ANKUNFT: Final = f"{DOMAIN}_ankunft"
EVENT_ABFAHRT: Final = f"{DOMAIN}_abfahrt"
EVENT_WAECHTER: Final = f"{DOMAIN}_waechter_ereignis"
EVENT_MELDUNG: Final = f"{DOMAIN}_meldung"

SIGNAL_EREIGNIS: Final = f"{DOMAIN}_ereignis_{{}}"
