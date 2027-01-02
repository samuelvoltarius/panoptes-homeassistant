"""Nachgebautes Panoptes (aiohttp auf 127.0.0.1) nach HA_VERTRAG.md – kein echtes Auto."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import AsyncIterator
import sys
from typing import Any
from unittest.mock import MagicMock, patch

from aiohttp import web
import pytest

# Die Kamera-Plattform von HA lädt PyTurboJPEG beim Import; im Testgerüst fehlt es, und gebraucht wird es hier nicht.
try:
    import turbojpeg  # noqa: F401
except ImportError:
    sys.modules["turbojpeg"] = MagicMock()

from homeassistant.core import HomeAssistant

from custom_components.panoptes.const import (
    CONF_AUTO_ID,
    CONF_KOPPLUNG_ID,
    CONF_TOKEN,
    CONF_URL,
    DOMAIN,
    OPT_EINSTELLUNGEN,
    OPT_POSITION,
)
from pytest_homeassistant_custom_component.common import MockConfigEntry

TOKEN = "jwt-ha-1"
AUTO_ID = "a-7f3c"

# Vertrag Teil E/F (GET /api/ha/v1/steuerung) und Teil G (GET /api/ziele/v1), erfundene Werte
STEUERUNG: dict[str, Any] = {
    "ok": True, "version": 1, "im_stand": True, "auto_aus": False,
    "ausstattung": {"lenkradheizung": "nein", "klimaautomatik": "nein", "sitzlueftung": "unbekannt",
                    "sitzheizung_hinten": "nein", "schiebedach": "nein", "sonnenrollo": "unbekannt",
                    "heckklappe": "unbekannt", "hybrid": "nein"},
    "fahrzeug": {"klima": {"zustand": "aus", "befohlen": False}, "sitze": {"fahrer": 1, "beifahrer": None}, "akku_heizen": False},
    "komfort": ["temp_hoch", "umluft", "entfrosten_vorn_an", "etwas_neues"],
    "temperatur": {"art": "stufe", "min": 1, "max": 17},
    "camping": {"aktiv": False, "trockenlauf": True}, "tiermodus": {"aktiv": False},
    "ladegrenze": {"prozent": None, "min": 50, "max": 100},
    "ladeplan": {"modus": "guenstig", "abfahrt": {"werktag": {"an": True, "zeit": "07:00", "ziel": 80},
                                                  "wochenende": {"an": False, "zeit": "09:00", "ziel": 70}},
                 "mindestladung": 20, "ziel": 80, "vorklima": {"an": False, "vorlaufMin": 15}, "akkuwarm": {"an": False},
                 "phase": "wartet", "sofort": False, "freigegeben": False},
    "wallbox": {"eingerichtet": True, "ladepunkte": [{"id": "evcc:1", "titel": "Garage", "stromA": 10, "strom": {"min": 6, "max": 16}}]},
    "service": {"auto": {"restTage": 40, "restKm": 900, "stufe": "bald"},
                "termine": [{"name": "Pickerl", "datum": "2027-05-31", "restTage": 149, "restKm": None, "stufe": "ok"}]},
    "fahrten": {"woche": {"jahr": 2027, "kw": 1, "fahrten": 4, "km": 51.5, "kwh": 7.1}},
}
BLOECKE = {
    "standheizung": ("fahrzeug", "komfort", "temperatur", "camping", "tiermodus"), "laden": ("ladegrenze", "ladeplan", "hybrid"),
    "wallbox": ("wallbox",), "service": ("service", "fahrten"),
}
ZIELE: dict[str, Any] = {
    "ok": True, "version": 1, "gleichStarten": False, "fuehrung": {"zustand": "keine", "grund": None},
    "ziel": {"status": "keiner", "grund": None, "km": None, "zeit": None},
    "orte": [{"id": "o_1", "name": "Daheim", "art": "zuhause", "aenderbar": False},
             {"id": "o_2", "name": "Hafen", "art": "ort", "aenderbar": True}],
}
TREFFER = [{"name": "Hafen", "zusatz": "Hafen, Nord", "lat": 49.95, "lon": 0.2}, {"name": "Hafen", "zusatz": "Hafen, Süd", "lat": 49.85, "lon": 0.3}]

ZUSTAND: dict[str, Any] = {
    "version": 1,
    "geraet": {"autoId": AUTO_ID, "name": "Dolphin Surf", "modell": "Dolphin Surf", "appVersion": "0.1.7", "dilink": 3},
    "telemetrie": {"soc": 81.0, "ev_range_km": 260, "volt_12v": 13.1, "is_charging": False, "is_parked": True},
    "felder": [
        {"key": "soc", "titel": "Ladestand", "typ": "sensor", "deviceClass": "battery", "stateClass": "measurement", "einheit": "%", "icon": "mdi:battery"},
        {"key": "ev_range_km", "titel": "Reichweite", "typ": "sensor", "deviceClass": "distance", "einheit": "km"},
        {"key": "volt_12v", "titel": "12-V-Batterie", "typ": "sensor", "deviceClass": "voltage", "stateClass": "measurement", "einheit": "V"},
        {"key": "lat", "titel": "Breite", "typ": "sensor"},
        {"key": "is_charging", "titel": "Lädt", "typ": "binary", "deviceClass": "battery_charging"},
        {"key": "is_parked", "titel": "Geparkt", "typ": "binary"},
    ],
    "waechter": {"zustand": "scharf", "grund": None, "seit": 1761040000000},
    "gesundheit": {"zustand": "ok", "punkte": [{"id": "kamera", "ok": True, "titel": "Kameras"}]},
    "f1": {"stufe": "reicht", "grund": None},
    "ruhezeit": {"aktiv": False, "bis": None},
    "position": None,
}

SCHEMA: dict[str, Any] = {
    "version": 1,
    "etag": "s-1",
    "gruppen": [
        {
            "id": "system",
            "titel": "System",
            "felder": [
                {"key": "planner.band", "typ": "bool", "titel": "F1-Band", "standard": True, "nurLesendExtern": False, "neustartNoetig": False, "sichtbar": True},
                {"key": "planner.reserve", "typ": "int", "titel": "Reserve", "standard": 0, "min": 0, "max": 50, "schritt": 1, "einheit": "%", "nurLesendExtern": False, "neustartNoetig": False, "sichtbar": True},
                {"key": "remote.tailscale.enabled", "typ": "bool", "titel": "Tailscale", "standard": True, "nurLesendExtern": True, "neustartNoetig": False, "sichtbar": True},
                {"key": "planner.ohneAngabe", "typ": "bool", "titel": "Ohne Angabe", "standard": True, "neustartNoetig": False, "sichtbar": True},
            ],
        },
        {
            "id": "waechter",
            "titel": "Wächter",
            "felder": [
                {"key": "deterrent.light", "typ": "bool", "titel": "Licht", "standard": False, "nurLesendExtern": False, "gefahr": True, "neustartNoetig": False, "sichtbar": True, "alias": "surveillance.deterrentAction"},
                {"key": "deterrent.horn", "typ": "bool", "titel": "Hupe", "standard": False, "nurLesendExtern": False, "neustartNoetig": False, "sichtbar": True},
                {"key": "surveillance.triggerMode", "typ": "auswahl", "titel": "Auslöser", "standard": None, "nurLesendExtern": False, "neustartNoetig": False, "sichtbar": True, "bestaetigung": "guardLegal.trigger",
                 "optionen": [{"wert": "shock", "titel": "Erschütterung"}]},
                {"key": "surveillance.sensitivity", "typ": "auswahl", "titel": "Empfindlichkeit", "standard": "normal", "nurLesendExtern": False, "neustartNoetig": False, "sichtbar": True,
                 "optionen": [{"wert": "niedrig", "titel": "Niedrig"}, {"wert": "normal", "titel": "Normal"}, {"wert": "hoch", "titel": "Hoch", "gesperrt": True, "gesperrtGrund": "ch"}]},
                {"key": "surveillance.retentionHours", "typ": "int", "titel": "Behalten", "standard": 72, "min": 1, "max": 720, "einheit": "h", "nurLesendExtern": False, "neustartNoetig": False, "sichtbar": True},
            ],
        },
    ],
}

# GET /api/ha/v1/daten nach docs/API_FUER_HA.md (Panoptes 0.1.43.21). Erfundene Werte, kein echtes Auto.
MAI_2026 = 1777593600000  # 2026-05-01 00:00 UTC
JAN_2026 = 1767225600000  # 2026-01-01 00:00 UTC
DATEN: dict[str, Any] = {
    "version": 1,
    "stand": 1779000000000,
    "laden": {
        "waehrung": "EUR",
        "letzte": {"start": 1778990000000, "ende": 1778995000000, "dc": False, "kwh": 20.0,
                   "kwh_abgerechnet": 22.0, "kosten": 6.6, "preis_kwh": 0.3, "waehrung": "EUR"},
        "monat": {"von": MAI_2026, "bis": 1779000000000, "ladungen": 4, "kwh": 80.0, "kwh_abgerechnet": 88.0,
                  "kosten": 21.5, "preis_kwh": 0.31, "ladungen_ohne_preis": 1, "vollstaendig": False, "waehrung": "EUR"},
        "jahr": {"von": JAN_2026, "bis": 1779000000000, "ladungen": 40, "kwh": 800.0, "kwh_abgerechnet": 880.0,
                 "kosten": None, "preis_kwh": None, "ladungen_ohne_preis": 40, "vollstaendig": False, "waehrung": "EUR"},
    },
    "ersparnis": {
        "schaetzung": True,
        "hinweis": "Schätzung – hängt von deinen eingetragenen Preisen und dem Vergleichsverbrauch ab.",
        "hinweis_schluessel": "ersparnis.schaetzung",
        "verfuegbar": True,
        "vergleichsauto": {"kraftstoff": "benzin", "verbrauch_l_100km": 6.5, "preis_l": 1.65,
                           "preis_richtwert": True, "waehrung": "EUR"},
        "monat": {"ersparnis": 42.3, "km": 900, "strom_kosten": 54.2, "sprit_kosten": 96.5, "vollstaendig": False, "grund": None},
        "jahr": {"ersparnis": None, "km": 30, "strom_kosten": None, "sprit_kosten": None, "vollstaendig": False, "grund": "zu_wenig_km"},
        "gesamt": None,
    },
    "clips": {"anzahl": 12, "heute": 2, "behalten": 3,
              "letzter": {"zeit": 1778999000000, "grund": "stoss", "dauer_s": 30, "behalten": False}},
    "meldungen": {
        "verfuegbar": True,
        "anzahl": 1,
        "liste": [{"zeit": 1778990000000, "code": 13, "schluessel": "reifendruck", "text": "Reifendruck prüfen"}],
        "verlauf": [],
        "stand": 1779000000000,
    },
    "byd_verbrauch": {"verfuegbar": True,
                      "monat": {"fahrten": 31, "km": 900.4, "kwh": 135.1, "kwh_je_100km": 15.0},
                      "jahr": {"fahrten": 0, "km": 0.4, "kwh": 0.1, "kwh_je_100km": None}},
    # Panoptes 0.1.43.25: BYD-Cloud-Zusatz (Ladegrenze/-ende kommen als Telemetrie, nicht hier)
    "byd_cloud": {
        "ladeziel": None, "ladeEnde": None,
        "roh": {"wachmodus_roh": 2, "stand": 1779000000000},
        "energieWoche": {"stand": 1778990000000, "einheit": "kWh/100 km",
                         "selbst": [22.3, None, 18.5, None, None, 17.3, 20.9],
                         "modell": [16, 16.1, 16.2, 16.2, 16.1, 16.1, 16.1],
                         "selbstSchnitt": 19.8, "modellSchnitt": 16.1, "tageMitFahrt": 4},
        "fahrzeugBild": "/api/ha/v1/fahrzeugbild",
        "hinweise": {"energie": "Laut BYD-Cloud, höchstens einmal am Tag geholt."},
    },
}
# Kleinstes gültiges PNG (1×1), steht für das BYD-Bild.
BILD = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)

REGELN = [
    {"id": "r-garage", "name": "Garage", "ausloesbar": True, "grund": None},
    {"id": "r-klima", "name": "Vorklimatisieren", "ausloesbar": False, "grund": "fahrzeugaktion"},
]

VERBOTENE_PRAEFIXE = (
    "/api/vehicle", "/api/quick-controls", "/api/keymap", "/api/automations", "/api/start",
    "/api/stop", "/api/stream", "/api/kopplung/", "/api/kopplungen", "/api/system/tailscale",
    "/api/surveillance/enable", "/api/surveillance/disable", "/auth/token",
    # Wallbox: HA liest nur Einrichtung + Modellliste. Freigabe, Steuern, Einstellungen und der Schalter
    # „teilen“ (nur am Auto) bleiben tabu.
    "/api/wallbox/teilen", "/api/wallbox/steuern", "/api/wallbox/freigabe", "/api/wallbox/einstellungen",
    "/api/wallbox/automation", "/api/wallbox/tuya",
)

# Wallbox wie in Panoptes 0.1.43.41 (WallboxEinrichtung.ausfuhr). Der Schlüssel ist ein Testwert.
WALLBOX_SCHLUESSEL = "0123456789abcdef"
WALLBOX_GERAET: dict[str, Any] = {
    "schluessel": "garage", "titel": "Garage", "geraeteId": "bf9988776655443322", "ip": "192.168.1.30",
    "version": "3.3", "modell": "qccdz-standard", "zuordnung": None,
}
WALLBOX_MODELLE: dict[str, Any] = {
    "ok": True,
    "tuya": {
        "version": 1,
        "modelle": [
            {
                "id": "qccdz-standard",
                "name": "Tuya-Ladegerät (Standardkategorie qccdz)",
                "dp": {
                    "schalter": {"dp": "18", "code": "switch"},
                    "strom": {"dp": "4", "code": "charge_cur_set", "min": 6, "max": 16, "faktor": 1},
                    "status": {"dp": "3", "code": "work_state", "laedt": ["charger_charging"]},
                    "leistung": {"dp": "9", "code": "power_total", "faktorW": 1},
                },
            }
        ],
    },
    "tuyaSha256": "ad21b197" + "0" * 56,
    "modbus": {"version": 1, "modelle": []},
    "modbusSha256": "1" * 64,
}



class FakePanoptes:
    """Zustand + Protokoll aller Aufrufe."""

    def __init__(self) -> None:
        self.aufrufe: list[tuple[str, str, Any]] = []
        self.tokens_gesehen: list[str] = []  # Bearer-Token je Aufruf (H-1: alter Token nie an eine neue Adresse)
        self.zustand = copy.deepcopy(ZUSTAND)
        self.schema = copy.deepcopy(SCHEMA)
        self.regeln = copy.deepcopy(REGELN)
        self.werte: dict[str, Any] = {"planner.band": {"wert": True, "gesetzt": True}, "planner.reserve": {"wert": 10, "gesetzt": True}}
        self.etag = 1
        self.anfrage_status = "erlaubt"  # was beim Abholen kommt (nach 1× wartet)
        self.codes: dict[str, str] = {}  # „Alles verbinden“: Code → Art
        self.abgefragt = 0
        self.gueltige_tokens = {TOKEN}
        self.mit_sse = True
        self.mit_ha_api = True
        self.daten: dict[str, Any] | None = copy.deepcopy(DATEN)  # None = Panoptes vor 0.1.43.21 (404)
        self.daten_status = 200
        self.bild: bytes | None = BILD
        self.ereignisse: asyncio.Queue[str | None] = asyncio.Queue()
        self.sse_offen = 0
        self.widerrufen: list[str] = []
        self.url = ""
        # Was GET /api/ha/v1/zustand?position=1 als "position" liefert (None = Panoptes ohne Position).
        self.position_antwort: dict[str, Any] | None = {"lat": 48.2, "lon": 16.37, "genauigkeitM": 8, "zeit": 1}
        # Wallbox (ab 0.1.43.41): Schalter „teilen“ ab Werk aus, Kopplungsart wie bei HA.
        self.mit_wallbox = True
        self.kopplung_art = "homeassistant"
        self.wallbox_quelle: str | None = "tuya"
        self.wallbox_geraete: list[dict[str, Any]] = [dict(WALLBOX_GERAET, localKey=WALLBOX_SCHLUESSEL)]
        self.wallbox_teilen = False
        self.standbilder: dict[str, bytes] = {}
        self.standbild_noch_nicht = 0
        self.mit_live = True
        self.steuerung: dict[str, Any] | None = copy.deepcopy(STEUERUNG)  # None = ältere Panoptes (403 vom ExternGuard)
        self.steuer_antwort: tuple[int, dict[str, Any]] = (200, {"ok": True, "gesendet": True, "bestaetigt": False})
        self.ziele: dict[str, Any] | None = copy.deepcopy(ZIELE)
        self.treffer = TREFFER[:1]
        self.live_offen = 0
        self.live_stuecke: asyncio.Queue[bytes | None] = asyncio.Queue()

    def _auth(self, request: web.Request) -> str | None:
        kopf = request.headers.get("Authorization", "")
        token = kopf.removeprefix("Bearer ")
        return token if token in self.gueltige_tokens else None

    async def _body(self, request: web.Request) -> Any:
        if request.can_read_body:
            try:
                return await request.json()
            except json.JSONDecodeError:
                return None
        return None

    @web.middleware
    async def protokoll(self, request: web.Request, handler):
        self.aufrufe.append((request.method, request.path, await self._body(request)))
        self.tokens_gesehen.append(request.headers.get("Authorization", "").removeprefix("Bearer "))
        return await handler(request)

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.protokoll])
        r = app.router
        r.add_post("/auth/kopplung/anfrage", self.anfrage)
        r.add_post("/auth/kopplung", self.code_einloesen)
        r.add_get("/auth/kopplung/anfrage/{id}", self.abholen)
        r.add_post("/api/sitzung/abmelden", self.selbst_widerrufen)
        r.add_post("/api/sitzung/erneuern", self.erneuern)
        r.add_get("/api/ha/v1/zustand", self.get_zustand)
        r.add_get("/api/ha/v1/daten", self.get_daten)
        r.add_get("/api/ha/v1/fahrzeugbild", self.get_bild)
        r.add_get("/api/ha/v1/ereignisse", self.sse)
        r.add_get("/api/ha/v1/regeln", self.get_regeln)
        r.add_post("/api/ha/v1/aktion", self.aktion)
        r.add_get("/api/ha/v1/steuerung", self.get_steuerung)
        r.add_post("/api/ha/v1/steuerung", self.steuern)
        r.add_get("/api/ziele/v1", self.get_ziele)
        r.add_post("/api/ziele/v1", self.ziele_aktion)
        r.add_get("/api/einstellungen/schema", self.get_schema)
        r.add_get("/api/einstellungen", self.get_werte)
        r.add_put("/api/einstellungen", self.put_werte)
        r.add_get("/api/wallbox/einrichtung", self.wallbox_einrichtung)
        r.add_get("/api/wallbox/modelle", self.wallbox_modelle)
        r.add_get("/api/waechter/standbild/{id}", self.get_standbild)
        r.add_post("/api/live/v1/bild", self.live)
        return app

    # --- Kopplung
    async def anfrage(self, request: web.Request) -> web.Response:
        body = await request.json()
        if len(str(body.get("pruefzahl", ""))) != 4 or not str(body["pruefzahl"]).isdigit():
            return web.json_response({"ok": False, "grund": "pruefzahl"}, status=400)
        return web.json_response({"ok": True, "id": "0" * 32, "gueltigBis": 0, "abfrageAlleMs": 2000})

    async def code_einloesen(self, request: web.Request) -> web.Response:
        """Panoptes 0.1.43.28 „Alles verbinden“: Code je Art, jeder einmal."""
        body = await request.json()
        art = self.codes.pop(str(body.get("code", "")).replace("-", "").upper(), None)
        if art is None:
            return web.json_response({"success": False, "error": "Ungültiger Code"})
        token = TOKEN if art == "homeassistant" else "jwt-handy"
        self.gueltige_tokens.add(token)
        return web.json_response({"success": True, "jwt": token, "kopplungId": "k-2", "art": art, "expiresIn": 2592000})

    async def abholen(self, request: web.Request) -> web.Response:
        self.abgefragt += 1
        if self.abgefragt == 1:
            return web.json_response({"status": "wartet", "gueltigBis": 0})
        if self.anfrage_status == "erlaubt":
            self.anfrage_status = "abgeholt"
            return web.json_response({"status": "erlaubt", "jwt": TOKEN, "kopplungId": "k-1", "expiresIn": 2592000})
        return web.json_response({"status": self.anfrage_status})

    async def selbst_widerrufen(self, request: web.Request) -> web.Response:
        token = self._auth(request)
        if not token:
            return web.json_response({"ok": False}, status=401)
        self.gueltige_tokens.discard(token)
        self.widerrufen.append(token)
        return web.json_response({"ok": True})

    async def erneuern(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({}, status=401)
        self.gueltige_tokens.add("jwt-ha-2")
        return web.json_response({"success": True, "jwt": "jwt-ha-2", "expiresIn": 2592000})

    # --- Lesen
    async def get_zustand(self, request: web.Request) -> web.Response:
        if not self.mit_ha_api:
            return web.json_response({}, status=404)
        if not self._auth(request):
            return web.json_response({"grund": "token"}, status=401)
        daten = copy.deepcopy(self.zustand)
        if request.query.get("position") == "1":
            daten["position"] = copy.deepcopy(self.position_antwort)
        return web.json_response(daten)

    async def get_daten(self, request: web.Request) -> web.Response:
        if self.daten is None:
            return web.json_response({"error": "not found"}, status=404)
        if not self._auth(request):
            return web.json_response({"grund": "token"}, status=401)
        if self.daten_status != 200:
            return web.json_response({"grund": "kaputt"}, status=self.daten_status)
        return web.json_response(copy.deepcopy(self.daten))

    async def get_bild(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({"grund": "login"}, status=401)
        if self.bild is None:
            return web.json_response({"ok": False, "grund": "kein_bild"}, status=404)
        return web.Response(body=self.bild, content_type="image/png")

    # --- Wächter-Bild und Live-Bild
    async def get_standbild(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({"grund": "login"}, status=401)
        if not {"standbild", "kamera"} & set(self.zustand.get("rechte") or []):
            return web.json_response({"ok": False, "grund": "nicht_erlaubt", "recht": "standbild", "text": "x"}, status=403)
        if self.standbild_noch_nicht > 0:
            self.standbild_noch_nicht -= 1
            return web.json_response({"ok": False, "grund": "noch_nicht", "erneutInSekunden": 3}, status=202)
        bild = self.standbilder.get(request.match_info["id"])
        if bild is None:
            return web.json_response({"ok": False, "grund": "nicht_gefunden"}, status=404)
        return web.Response(body=bild, content_type="image/jpeg")

    async def live(self, request: web.Request) -> web.StreamResponse:
        if not self._auth(request):
            return web.json_response({"grund": "login"}, status=401)
        if not self.mit_live:  # Panoptes ohne diesen Weg: ExternGuard sperrt den unbekannten Pfad
            return web.json_response({"error": "Nicht für gekoppelte Geräte"}, status=403)
        if "live" not in (self.zustand.get("rechte") or []):
            return web.json_response({"ok": False, "grund": "nicht_erlaubt", "recht": "live", "text": "x"}, status=403)
        if self.live_offen:
            return web.json_response({"ok": False, "grund": "live_belegt"}, status=409)
        antwort = web.StreamResponse(headers={"Content-Type": "application/vnd.panoptes.live", "Connection": "close"})
        await antwort.prepare(request)
        self.live_offen += 1
        try:
            while (stueck := await self.live_stuecke.get()) is not None:
                await antwort.write(stueck)
        finally:
            self.live_offen -= 1
        return antwort

    def live_sende(self, typ: int, daten: bytes) -> None:
        stueck = bytes([typ]) + (1).to_bytes(4, "big") + daten
        self.live_stuecke.put_nowait(len(stueck).to_bytes(4, "big") + stueck)

    async def sse(self, request: web.Request) -> web.StreamResponse:
        if not self.mit_sse:
            return web.json_response({}, status=404)
        if not self._auth(request):
            return web.json_response({}, status=401)
        antwort = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await antwort.prepare(request)
        self.sse_offen += 1
        try:
            await antwort.write(b": hallo\n\n")
            while True:
                text = await self.ereignisse.get()
                if text is None:
                    break
                await antwort.write(text.encode())
        finally:
            self.sse_offen -= 1
        return antwort

    def sende(self, art: str, daten: dict) -> None:
        self.ereignisse.put_nowait(f"event: {art}\ndata: {json.dumps(daten)}\n\n")

    async def get_regeln(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({}, status=401)
        return web.json_response({"regeln": self.regeln})

    async def get_schema(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({}, status=401)
        return web.json_response(self.schema)

    async def get_werte(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({}, status=401)
        return web.json_response({"etag": f"w-{self.etag}", "werte": self.werte})

    async def put_werte(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({}, status=401)
        body = await request.json()
        if body.get("etag") != f"w-{self.etag}":
            return web.json_response({"ok": False, "grund": "veraltet", "etag": f"w-{self.etag}"}, status=409)
        gespeichert, fehler = {}, {}
        felder = {f["key"]: f for g in self.schema["gruppen"] for f in g["felder"]}
        for key, wert in body["werte"].items():
            feld = felder.get(key)
            if feld is None:
                fehler[key] = "unbekannt"
            elif feld.get("nurLesendExtern") is not False:
                fehler[key] = "nurLesendExtern"
            elif "max" in feld and wert > feld["max"]:
                fehler[key] = f"max {feld['max']}"
            else:
                self.werte[key] = {"wert": wert, "gesetzt": True}
                gespeichert[key] = wert
        if gespeichert:
            self.etag += 1
        return web.json_response({"ok": not fehler, "etag": f"w-{self.etag}", "gespeichert": gespeichert, "fehler": fehler})

    # --- Wallbox (Vertrag wallbox-einrichtung/1)
    def _wallbox_gesperrt(self, request: web.Request) -> web.Response | None:
        if not self._auth(request):
            return web.json_response({}, status=401)
        if not self.mit_wallbox:  # Panoptes vor 0.1.43.41: ExternGuard sperrt den unbekannten Pfad
            return web.json_response({"error": "Nicht für gekoppelte Geräte"}, status=403)
        return None

    async def wallbox_einrichtung(self, request: web.Request) -> web.Response:
        if (gesperrt := self._wallbox_gesperrt(request)) is not None:
            return gesperrt
        if self.kopplung_art not in ("cockpit", "homeassistant"):
            return web.json_response({"ok": False, "grund": "nur_cockpit_oder_ha"}, status=403)
        o: dict[str, Any] = {
            "ok": True, "vertrag": "wallbox-einrichtung/1", "quelle": self.wallbox_quelle,
            "eingerichtet": self.wallbox_quelle is not None, "schluesselGeteilt": self.wallbox_teilen,
        }
        if self.wallbox_quelle == "evcc":
            o["evcc"] = {"url": "http://192.168.1.20:7070", "apiKeyGesetzt": True}
        if self.wallbox_geraete and self.wallbox_quelle is not None:
            aus = []
            for g in self.wallbox_geraete:
                a = {k: v for k, v in g.items() if k != "localKey"}
                a["localKeyGesetzt"] = bool(g.get("localKey"))
                if self.wallbox_teilen and g.get("localKey"):
                    a["localKey"] = g["localKey"]
                aus.append(a)
            o["tuya"] = {"zugang": "lan", "geraete": aus}
        o["modelle"] = {"pfad": "/api/wallbox/modelle", "tuyaVersion": 1, "tuyaSha256": WALLBOX_MODELLE["tuyaSha256"]}
        return web.json_response(o)

    async def wallbox_modelle(self, request: web.Request) -> web.Response:
        if (gesperrt := self._wallbox_gesperrt(request)) is not None:
            return gesperrt
        return web.json_response(WALLBOX_MODELLE)

    # --- Steuerung (Teil E) und Ziele (Teil G)
    def _rechte(self) -> list[str]:
        return list(self.zustand.get("rechte") or [])

    async def get_steuerung(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({"grund": "token"}, status=401)
        if self.steuerung is None:
            return web.json_response({"error": "Nicht für gekoppelte Geräte"}, status=403)
        nur_mit = {b: r for r, bloecke in BLOECKE.items() for b in bloecke}
        daten = {k: v for k, v in self.steuerung.items() if k not in nur_mit or nur_mit[k] in self._rechte()}
        return web.json_response({**daten, "rechte": self._rechte()})

    async def steuern(self, request: web.Request) -> web.Response:
        if self.steuerung is None:
            return web.json_response({"error": "Nicht für gekoppelte Geräte"}, status=403)
        status, daten = self.steuer_antwort
        return web.json_response(daten, status=status)

    async def get_ziele(self, request: web.Request) -> web.Response:
        if self.ziele is None:
            return web.json_response({"error": "Nicht für gekoppelte Geräte"}, status=403)
        darf = {"senden": "ziel" in self._rechte(), "verwalten": "ziele_verwalten" in self._rechte()}
        return web.json_response({**self.ziele, "darf": darf})

    async def ziele_aktion(self, request: web.Request) -> web.Response:
        body = await request.json()
        recht = "ziele_verwalten" if body["aktion"] in ("speichern", "loeschen") else "ziel"
        if self.ziele is None:
            return web.json_response({"error": "Nicht für gekoppelte Geräte"}, status=403)
        if recht not in self._rechte():
            return web.json_response({"ok": False, "grund": "nicht_erlaubt", "recht": recht}, status=403)
        punkte = [body.get("ziel") or {}, *(body.get("zwischenziele") or []), body]
        if any("adresse" in p for p in punkte):
            if not self.treffer:
                return web.json_response({"ok": False, "grund": "nicht_gefunden", "stelle": 0}, status=404)
            if len(self.treffer) > 1:
                return web.json_response({"ok": False, "grund": "mehrdeutig", "stelle": 0, "treffer": self.treffer}, status=409)
        if body["aktion"] == "beenden" and self.ziele["fuehrung"]["zustand"] == "keine":
            return web.json_response({"ok": False, "grund": "keine_fuehrung"}, status=409)
        if body["aktion"] == "senden":
            self.ziele["ziel"]["status"] = "angekommen"
            return web.json_response({"ok": True, "gesendet": True, "bestaetigt": False, "status": "wird_berechnet"})
        return web.json_response({"ok": True, "gesendet": True, "bestaetigt": True, "id": "o_9", "name": body.get("name")})

    async def aktion(self, request: web.Request) -> web.Response:
        if not self._auth(request):
            return web.json_response({}, status=401)
        body = await request.json()
        name = body.get("aktion")
        if name == "waechter":
            self.zustand["waechter"]["zustand"] = "scharf" if body.get("an") else "aus"
        elif name == "regel":
            regel = next((r for r in self.regeln if r["id"] == body.get("id")), None)
            if not regel or not regel["ausloesbar"]:
                return web.json_response({"ok": False, "grund": "fahrzeugaktion"}, status=403)
        elif name in ("preheat_defrost", "preheat_defrost_off"):  # Panoptes 0.1.43.28: nur mit Recht klima
            if "klima" not in (self.zustand.get("rechte") or []):
                return web.json_response({"ok": False, "grund": "nicht_erlaubt"}, status=403)
        elif name == "ziel":  # wie Panoptes 0.1.32
            return web.json_response({"ok": False, "grund": "nicht_verfuegbar"})
        elif name != "ruhezeit":
            return web.json_response({"ok": False, "grund": "unbekannt"}, status=400)
        return web.json_response({"ok": True})


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def alles_eingeschaltet(request):
    """Ältere Tests lesen viele Entitäten, die seit 0.4.3 (U-15) ab Werk aus sind → dort alles an.
    Tests mit ``@pytest.mark.alltag`` prüfen die echte Auswahl."""
    if request.node.get_closest_marker("alltag"):
        yield
        return
    with patch("custom_components.panoptes.entity.standard_an", lambda _s: True):
        yield


@pytest.fixture(autouse=True)
def schnell_warten():
    async def kurz(_s: float) -> None:
        await asyncio.sleep(0)

    with patch("custom_components.panoptes.config_flow._schlafen", kurz):
        yield


@pytest.fixture
async def panoptes(socket_enabled) -> AsyncIterator[FakePanoptes]:
    fake = FakePanoptes()
    runner = web.AppRunner(fake.app(), shutdown_timeout=0.5)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001
    fake.url = f"http://127.0.0.1:{port}"
    yield fake
    # Regel A: Die Integration hat nie einen Fahrzeug- oder Zugangs-Endpunkt aufgerufen.
    verboten = [a for a in fake.aufrufe if a[1].startswith(VERBOTENE_PRAEFIXE)]
    assert verboten == [], verboten
    fake.live_stuecke.put_nowait(None)
    for _ in range(3):
        fake.ereignisse.put_nowait(None)  # offene SSE-Streams beenden
    await runner.cleanup()


@pytest.fixture
def eintrag(panoptes: FakePanoptes) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Dolphin Surf",
        unique_id=AUTO_ID,
        data={CONF_URL: panoptes.url, CONF_TOKEN: TOKEN, CONF_KOPPLUNG_ID: "k-1", CONF_AUTO_ID: AUTO_ID},
        options={OPT_POSITION: False, OPT_EINSTELLUNGEN: True},
    )


async def einrichten(hass: HomeAssistant, eintrag: MockConfigEntry) -> None:
    eintrag.add_to_hass(hass)
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
