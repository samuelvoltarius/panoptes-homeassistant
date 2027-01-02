"""Datenhaltung für beide Wege.

- ``PanoptesBasis``: gemeinsamer Teil (Daten, Ereignisse, Optionen) – Vertrag Teil A.
- ``PanoptesCoordinator``: Modus „Direkt“ (Tailscale/Heim-WLAN), Push per SSE, Polling 30 s als Rückfall – Teil C.
- ``webhook.WebhookCoordinator``: Standardweg, das Auto sendet selbst an HA – Teil B.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import logging
import random
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    PanoptesAnmeldungFehlt,
    PanoptesApi,
    PanoptesFehler,
    PanoptesGesperrt,
    PanoptesNichtVorhanden,
    KlimaZuSchnell,
)
from .const import (
    CONF_TOKEN,
    DATEN_ABRUF,
    DATEN_FEHLT_NEU_FRAGEN,
    DOMAIN,
    ERLAUBTE_AKTIONEN,
    EVENT_ABFAHRT,
    EVENT_ANKUNFT,
    EVENT_MELDUNG,
    EVENT_WAECHTER,
    MQTT_DISCOVERY_AUS,
    OPT_EINSTELLUNGEN,
    OPT_POSITION,
    POLL_HOECHSTENS,
    POLL_MIT_PUSH,
    POLL_OHNE_PUSH,
    REGELN_NEU_LADEN,
    SIGNAL_EREIGNIS,
    AKTION_VORHEIZEN,
    KLIMA_START_ABSTAND_S,
    STEUER_RECHTE,
    ZIELE_RECHTE,
)
from .live import LiveSitzung

_LOGGER = logging.getLogger(__name__)

type PanoptesConfigEntry = ConfigEntry[PanoptesBasis]


@dataclass
class PanoptesDaten:
    """Alles, was die Entitäten brauchen."""

    zustand: dict[str, Any] = field(default_factory=dict)
    schema: dict[str, Any] | None = None
    werte: dict[str, Any] = field(default_factory=dict)
    werte_etag: str | None = None
    regeln: list[dict[str, Any]] = field(default_factory=list)
    # GET /api/ha/v1/daten (ab Panoptes 0.1.43.21); None = noch nie gelesen oder Panoptes zu alt.
    daten: dict[str, Any] | None = None
    # GET /api/ha/v1/steuerung (Vertrag Teil E); None = noch nie gelesen, kein Recht oder Panoptes zu alt.
    steuerung: dict[str, Any] | None = None
    # GET /api/ziele/v1 (Vertrag Teil G); None wie oben.
    ziele: dict[str, Any] | None = None

    def block(self, name: str) -> dict[str, Any] | None:
        """Ein Block aus ``daten`` (laden, ersparnis, clips, meldungen, byd_verbrauch); None = gerade nicht lesbar."""
        if not isinstance(self.daten, dict):
            return None
        b = self.daten.get(name)
        return b if isinstance(b, dict) else None

    @property
    def telemetrie(self) -> dict[str, Any]:
        t = self.zustand.get("telemetrie")
        return t if isinstance(t, dict) else {}

    @property
    def geraet(self) -> dict[str, Any]:
        g = self.zustand.get("geraet")
        return g if isinstance(g, dict) else {}


def mische(alt: dict[str, Any], neu: dict[str, Any]) -> dict[str, Any]:
    """Teil-Update einarbeiten (verschachtelte Objekte zusammenführen)."""
    ergebnis = dict(alt)
    for key, wert in neu.items():
        if isinstance(wert, dict) and isinstance(ergebnis.get(key), dict):
            ergebnis[key] = mische(ergebnis[key], wert)
        else:
            ergebnis[key] = wert
    return ergebnis


class PanoptesBasis(DataUpdateCoordinator[PanoptesDaten]):
    """Gemeinsamer Teil beider Wege."""

    config_entry: PanoptesConfigEntry
    modus = "basis"

    def __init__(self, hass: HomeAssistant, entry: PanoptesConfigEntry, update_interval: timedelta | None) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=update_interval,
        )
        self.data = PanoptesDaten()

    @property
    def position_an(self) -> bool:
        return bool(self.config_entry.options.get(OPT_POSITION, False))

    @property
    def einstellungen_an(self) -> bool:
        return bool(self.config_entry.options.get(OPT_EINSTELLUNGEN, True))

    @property
    def verbunden(self) -> bool:
        """Für die Diagnose-Entität „Live-Verbindung“."""
        return False

    # ------------------------------------------------------------------ Schreiben (je Weg)
    async def aktion(self, typ: str, /, **werte: Any) -> None:
        raise NotImplementedError

    async def einstellung_setzen(self, key: str, wert: Any) -> None:
        raise NotImplementedError

    async def mqtt_discovery_abschalten(self, aus: bool) -> None:
        """Doppelte Entitäten vermeiden (Koordination 21.10.): Discovery aus, solange HA verbunden ist."""

    # ------------------------------------------------------------------ Lesen
    def _ohne_position(self, daten: dict[str, Any]) -> dict[str, Any]:
        if self.position_an:
            return daten
        return {k: v for k, v in daten.items() if k != "position"}

    @callback
    def zustand_einarbeiten(self, teil: dict[str, Any]) -> None:
        """Push-Teil einarbeiten, ohne den Abgleich-Takt neu zu starten.

        ``async_set_updated_data`` würde den nächsten Abruf jedes Mal um POLL_MIT_PUSH verschieben. Panoptes schickt
        Zustands-Diffs alle paar Sekunden, dann käme der Abgleich (/daten, Regeln, Einstellungen) nie mehr: Ladekosten
        und Ersparnis blieben auf dem Stand nach dem Start stehen (gesehen mit 0.1.43.27 am 03.12.).
        """
        neu = replace(self.data, zustand=mische(self.data.zustand, self._ohne_position(teil)))
        if not self.last_update_success:
            # Nach einem Fehler macht erst ein echtes Lebenszeichen die Entitäten wieder verfügbar.
            self.async_set_updated_data(neu)
            return
        self.data = neu
        self.async_update_listeners()

    @callback
    def ereignis(self, art: str, daten: dict[str, Any]) -> None:
        """Vertrag A2: ankunft/abfahrt (nur Zonenname), ereignis (nur Art + Zeit), waechter."""
        eintrag_id = self.config_entry.entry_id
        if art == "waechter":
            self.zustand_einarbeiten({"waechter": {k: v for k, v in daten.items() if k != "art"}})
            return
        if art in ("ankunft", "abfahrt"):
            nutzlast = {"ort": daten.get("ort"), "zeit": daten.get("zeit")}
            self.hass.bus.async_fire(
                EVENT_ANKUNFT if art == "ankunft" else EVENT_ABFAHRT,
                {"config_entry_id": eintrag_id, **nutzlast},
            )
            async_dispatcher_send(self.hass, SIGNAL_EREIGNIS.format(eintrag_id), "fahrt", art, nutzlast)
            return
        if art == "ereignis":
            # Vertrag: "was"; Panoptes 0.1.32 schickt die Art per SSE noch in "art".
            was = str(daten.get("was") or (daten.get("art") if daten.get("art") != "ereignis" else "") or "")
            # ereignisId (ab 0.1.30): Schlüssel fürs Standbild, nur mit Recht standbild oder kamera abrufbar.
            nutzlast = {"art": was, "zeit": daten.get("zeit"), "ereignis_id": daten.get("ereignisId")}
            self.hass.bus.async_fire(EVENT_WAECHTER, {"config_entry_id": eintrag_id, **nutzlast})
            async_dispatcher_send(self.hass, SIGNAL_EREIGNIS.format(eintrag_id), "waechter", was, nutzlast)


class PanoptesCoordinator(PanoptesBasis):
    """Modus „Direkt“: HA spricht die Auto-API (Teil C)."""

    modus = "direkt"

    def __init__(self, hass: HomeAssistant, entry: PanoptesConfigEntry, api: PanoptesApi) -> None:
        super().__init__(hass, entry, POLL_OHNE_PUSH)
        self.api = api
        self.push_aktiv = False
        self.push_unterstuetzt = True
        self._regeln_geladen: datetime | None = None
        self._daten_geladen: datetime | None = None
        self._daten_fehlt_seit: datetime | None = None
        # Schon gemeldete Wechsel aus meldungen.verlauf; None = erster Abruf (dann nichts auslösen).
        self._meldungen_gesehen: set[tuple[Any, ...]] | None = None
        self._sprache = hass.config.language
        # H-2: Abrufe ohne Erfolg hintereinander; streckt den Takt bis POLL_HOECHSTENS.
        self.fehler_in_folge = 0
        self.live = LiveSitzung(self)
        # Vertrag Teil E. Vorwahl gilt für den nächsten Start und liegt nur in HA.
        self.steuerung_fehlt_seit: datetime | None = None
        self._steuerung_geladen: datetime | None = None
        self.vorwahl: dict[str, float] = {"stufe": 9, "tempC": 22, "minuten": 15}
        self.letzter_befehl: dict[str, Any] | None = None
        # Vertrag Teil G. Gewähltes Ziel für „Ins Auto schicken“: {"ort_id"} oder {"adresse"}, nur in HA.
        self.ziel_wahl: dict[str, str] | None = None
        self.ziele_fehlt_seit: datetime | None = None
        self._ziele_geladen: datetime | None = None

    @property
    def rechte(self) -> list[str] | None:
        """Rechte dieser Kopplung laut Panoptes; ``None``, wenn es sie nicht meldet."""
        rechte = (self.data.zustand or {}).get("rechte") if self.data else None
        return rechte if isinstance(rechte, list) else None

    @property
    def verbunden(self) -> bool:
        return self.push_aktiv

    def _grundtakt(self) -> timedelta:
        return POLL_MIT_PUSH if self.push_aktiv else POLL_OHNE_PUSH

    async def _async_update_data(self) -> PanoptesDaten:
        alt = self.data
        try:
            zustand = await self.api.zustand(position=self.position_an, sprache=self._sprache)
            schema, werte, etag = alt.schema, alt.werte, alt.werte_etag
            if self.einstellungen_an:
                if schema is None:
                    schema = await self.api.einstellungen_schema(self._sprache)
                antwort = await self.api.einstellungen()
                werte = antwort.get("werte") or {}
                if antwort.get("etag") != etag and alt.schema is not None:
                    # Sichtbarkeit (sichtbar/nurWenn) kann sich nach Änderungen verschieben.
                    schema = await self.api.einstellungen_schema(self._sprache)
                etag = antwort.get("etag")
            regeln = alt.regeln
            jetzt = datetime.now()
            if self._regeln_geladen is None or jetzt - self._regeln_geladen > REGELN_NEU_LADEN:
                try:
                    regeln = await self.api.regeln()
                except PanoptesNichtVorhanden:
                    regeln = []
                self._regeln_geladen = jetzt
            daten = await self._daten_holen(alt.daten, jetzt)
            rechte = zustand.get("rechte")
            rechte = rechte if isinstance(rechte, list) else []
            steuerung = await self._steuerung_holen(alt.steuerung, rechte, jetzt)
            ziele = await self._ziele_holen(alt.ziele, rechte, jetzt)
        except PanoptesAnmeldungFehlt as err:
            raise ConfigEntryAuthFailed("Kopplung widerrufen oder abgelaufen") from err
        except PanoptesFehler as err:
            self.fehler_in_folge += 1
            self.update_interval = takt_nach_fehlern(self.fehler_in_folge, self._grundtakt())
            raise UpdateFailed(f"Panoptes nicht erreichbar: {err.grund}") from err
        if self.fehler_in_folge:
            self.fehler_in_folge = 0
            self.update_interval = self._grundtakt()
        return PanoptesDaten(
            zustand=zustand, schema=schema, werte=werte, werte_etag=etag, regeln=regeln, daten=daten,
            steuerung=steuerung, ziele=ziele,
        )

    async def _steuerung_holen(
        self, alt: dict[str, Any] | None, rechte: list[str], jetzt: datetime
    ) -> dict[str, Any] | None:
        """Nur mit einem Recht aus Teil E, höchstens alle 60 s, nach einem Befehl sofort. Zu alt → stündlich neu fragen."""
        if not STEUER_RECHTE.intersection(rechte):
            self._steuerung_geladen = None
            return None
        if self.steuerung_fehlt_seit is not None and jetzt - self.steuerung_fehlt_seit < DATEN_FEHLT_NEU_FRAGEN:
            return None
        if (
            alt is not None
            and set(alt.get("rechte") or []) == set(rechte)
            and self._steuerung_geladen is not None
            and jetzt - self._steuerung_geladen < DATEN_ABRUF
        ):
            return alt
        try:
            neu = await self.api.steuerung()
        except PanoptesNichtVorhanden:
            self.steuerung_fehlt_seit = jetzt
            return None
        except PanoptesAnmeldungFehlt:
            raise
        except PanoptesFehler as err:
            _LOGGER.debug("/steuerung nicht gelesen (%s), behalte den letzten Stand", err.grund)
            return alt
        self.steuerung_fehlt_seit = None
        self._steuerung_geladen = jetzt
        return neu

    async def _ziele_holen(
        self, alt: dict[str, Any] | None, rechte: list[str], jetzt: datetime
    ) -> dict[str, Any] | None:
        """Wie ``_steuerung_holen``; solange das Auto noch rechnet, bei jedem Abruf."""
        if not ZIELE_RECHTE.intersection(rechte):
            self._ziele_geladen = None
            return None
        if self.ziele_fehlt_seit is not None and jetzt - self.ziele_fehlt_seit < DATEN_FEHLT_NEU_FRAGEN:
            return None
        darf = (alt or {}).get("darf") or {}
        if (
            alt is not None
            and (darf.get("senden"), darf.get("verwalten")) == ("ziel" in rechte, "ziele_verwalten" in rechte)
            and (alt.get("ziel") or {}).get("status") != "wird_berechnet"
            and self._ziele_geladen is not None
            and jetzt - self._ziele_geladen < DATEN_ABRUF
        ):
            return alt
        try:
            neu = await self.api.ziele()
        except PanoptesNichtVorhanden:
            self.ziele_fehlt_seit = jetzt
            return None
        except PanoptesAnmeldungFehlt:
            raise
        except PanoptesFehler as err:
            _LOGGER.debug("/ziele nicht gelesen (%s), behalte den letzten Stand", err.grund)
            return alt
        self.ziele_fehlt_seit = None
        self._ziele_geladen = jetzt
        return neu

    async def ziele_aktion(self, aktion: str, /, **werte: Any) -> dict[str, Any]:
        antwort = await self.api.ziele_aktion(aktion, **werte)
        self._ziele_geladen = None
        await self.async_request_refresh()
        return antwort

    async def steuern(self, aktion: str, /, **werte: Any) -> dict[str, Any]:
        """Befehl senden und merken, was wirklich bekannt ist: abgelehnt, gesendet oder bestätigt."""
        ergebnis, grund = "abgelehnt", None
        try:
            antwort = await self.api.steuern(aktion, **werte)
            ergebnis = "bestaetigt" if antwort.get("bestaetigt") is True else "gesendet"
        except PanoptesFehler as err:
            # Ohne Antwort ist offen, ob der Befehl ankam – weder „gesendet“ noch „abgelehnt“ behaupten.
            ergebnis = "offen" if err.status is None else "abgelehnt"
            grund = err.grund
            raise
        finally:
            self.letzter_befehl = {"ergebnis": ergebnis, "aktion": aktion, "grund": grund, "zeit": dt_util.utcnow()}
            self.async_update_listeners()
        self._steuerung_geladen = None
        await self.async_request_refresh()
        return antwort

    async def _daten_holen(self, alt: dict[str, Any] | None, jetzt: datetime) -> dict[str, Any] | None:
        """/daten höchstens alle 60 s; nur nach erfolgreichem Zustand (Auto erreichbar).

        Ein Fehler hier reißt den Zustand nicht mit: Der letzte Stand bleibt, Blöcke mit null → Entität unbekannt.
        """
        if self._daten_fehlt_seit is not None and jetzt - self._daten_fehlt_seit < DATEN_FEHLT_NEU_FRAGEN:
            return None
        if self._daten_geladen is not None and jetzt - self._daten_geladen < DATEN_ABRUF:
            return alt
        try:
            neu = await self.api.daten()
        except PanoptesNichtVorhanden:
            _LOGGER.debug("Panoptes kennt /api/ha/v1/daten noch nicht (vor 0.1.43.21)")
            self._daten_fehlt_seit = jetzt
            return None
        except PanoptesAnmeldungFehlt:
            raise
        except PanoptesFehler as err:
            _LOGGER.debug("/daten nicht gelesen (%s), behalte den letzten Stand", err.grund)
            return alt
        self._daten_fehlt_seit = None
        self._daten_geladen = jetzt
        self._meldungen_auswerten(neu.get("meldungen"))
        return neu

    @callback
    def _meldungen_auswerten(self, meldungen: Any) -> None:
        """Neue Einträge in meldungen.verlauf als Ereignis „Meldung des Autos“ (kommt/geht)."""
        if not isinstance(meldungen, dict) or not isinstance(meldungen.get("verlauf"), list):
            return
        eintraege = [e for e in meldungen["verlauf"] if isinstance(e, dict) and e.get("ereignis") in ("kommt", "geht")]
        schluessel = [(e.get("zeit"), e.get("code"), e.get("schluessel"), e.get("ereignis")) for e in eintraege]
        erster = self._meldungen_gesehen is None
        gesehen = self._meldungen_gesehen or set()
        if not erster:
            eintrag_id = self.config_entry.entry_id
            # Verlauf: neueste zuerst → in zeitlicher Reihenfolge melden.
            for e, k in reversed(list(zip(eintraege, schluessel, strict=True))):
                if k in gesehen:
                    continue
                nutzlast = {
                    "zeit": e.get("zeit"),
                    "code": e.get("code"),
                    "schluessel": e.get("schluessel"),
                    "text": e.get("text"),
                }
                self.hass.bus.async_fire(
                    EVENT_MELDUNG, {"config_entry_id": eintrag_id, "ereignis": e["ereignis"], **nutzlast}
                )
                async_dispatcher_send(self.hass, SIGNAL_EREIGNIS.format(eintrag_id), "meldung", e["ereignis"], nutzlast)
        # Verlauf hat höchstens 20 Einträge: nur die aktuell sichtbaren merken.
        self._meldungen_gesehen = set(schluessel)

    # ------------------------------------------------------------------ Push
    async def push_schleife(self) -> None:
        """Läuft als Hintergrund-Task, solange der Eintrag geladen ist."""
        wartezeit = 5.0
        while True:
            try:
                async for art, daten in self.api.ereignisse():
                    if not self.push_aktiv:
                        self._setze_push(True)
                        wartezeit = 5.0
                    if art == "zustand":
                        # SSE trägt nie eine Position: Das null darf den abgefragten Wert nicht löschen.
                        self.zustand_einarbeiten({k: v for k, v in daten.items() if k != "position"})
                    else:
                        self.ereignis(art, daten)
            except PanoptesNichtVorhanden:
                _LOGGER.info("Panoptes ohne Push (SSE) – bleibe bei Polling alle %s", POLL_OHNE_PUSH)
                self.push_unterstuetzt = False
                self._setze_push(False)
                return
            except PanoptesAnmeldungFehlt:
                self._setze_push(False)
                self.config_entry.async_start_reauth(self.hass)
                return
            except PanoptesFehler as err:
                _LOGGER.debug("Push unterbrochen: %s", err.grund)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - Push darf HA nie mitreißen
                _LOGGER.exception("Push: unerwarteter Fehler")
            self._setze_push(False)
            await asyncio.sleep(wartezeit + random.uniform(0, 2))
            wartezeit = min(wartezeit * 2, 300.0)

    @callback
    def _setze_push(self, aktiv: bool) -> None:
        if aktiv == self.push_aktiv:
            return
        self.push_aktiv = aktiv
        if aktiv:
            self.fehler_in_folge = 0  # Lebenszeichen: Auto wach
        self.update_interval = takt_nach_fehlern(self.fehler_in_folge, self._grundtakt())
        if not aktiv:
            self.hass.async_create_task(self.async_request_refresh())

    # ------------------------------------------------------------------ Token
    async def sitzung_erneuern(self, _jetzt: Any = None) -> None:
        """Täglich: gleitende 30-Tage-Laufzeit der Kopplung erhalten."""
        try:
            token = await self.api.sitzung_erneuern()
        except PanoptesAnmeldungFehlt:
            self.config_entry.async_start_reauth(self.hass)
            return
        except PanoptesFehler as err:
            _LOGGER.debug("Sitzung nicht erneuert (%s), nächster Versuch morgen", err.grund)
            return
        self.hass.config_entries.async_update_entry(
            self.config_entry, data={**self.config_entry.data, CONF_TOKEN: token}
        )

    # ------------------------------------------------------------------ Schreiben
    async def aktion(self, typ: str, /, **werte: Any) -> None:
        if typ == AKTION_VORHEIZEN:
            # H-4: Mindestabstand vor dem Senden prüfen und merken – auch ein abgelehnter Start zählt, sonst
            # würde eine Automation in einer Schleife das Auto weiter wecken.
            jetzt = time.monotonic()
            zuletzt = getattr(self, "_klima_start_zuletzt", None)
            if zuletzt is not None and jetzt - zuletzt < KLIMA_START_ABSTAND_S:
                raise KlimaZuSchnell(max(1, int(KLIMA_START_ABSTAND_S - (jetzt - zuletzt) + 0.999)))
            self._klima_start_zuletzt = jetzt
        await self.api.aktion(typ, **werte)
        await self.async_request_refresh()

    async def einstellung_setzen(self, key: str, wert: Any) -> None:
        try:
            antwort = await self.api.einstellung_setzen(self.data.werte_etag, key, wert)
        except PanoptesAnmeldungFehlt as err:
            raise ConfigEntryAuthFailed from err
        neu_werte = dict(self.data.werte)
        gespeichert = antwort.get("gespeichert") or {}
        if key in gespeichert:
            neu_werte[key] = {**(neu_werte.get(key) or {}), "wert": gespeichert[key], "gesetzt": True}
        self.async_set_updated_data(
            replace(self.data, werte=neu_werte, werte_etag=antwort.get("etag") or self.data.werte_etag)
        )
        # Vertrag: danach per GET zurücklesen.
        await self.async_request_refresh()

    async def mqtt_discovery_abschalten(self, aus: bool) -> None:
        try:
            antwort = await self.api.einstellungen()
            werte = antwort.get("werte") or {}
            if MQTT_DISCOVERY_AUS not in werte:
                return  # ältere Panoptes-Version ohne den Schalter
            jetzt = werte.get(MQTT_DISCOVERY_AUS)
            if (jetzt.get("wert") if isinstance(jetzt, dict) else jetzt) is aus:
                return  # H-5: schon so, nicht bei jedem Start neu schreiben
            await self.api.einstellung_setzen(antwort.get("etag"), MQTT_DISCOVERY_AUS, aus)
        except (PanoptesFehler, PanoptesGesperrt) as err:
            _LOGGER.debug("MQTT-Discovery-Schalter nicht gesetzt: %s", err.grund)


def takt_nach_fehlern(fehler: int, grundtakt: timedelta) -> timedelta:
    """H-2: 0–1 Fehler → Grundtakt; danach je Fehler doppelt so lang (ab 30 s), höchstens POLL_HOECHSTENS.

    Nie kürzer als der Grundtakt (bei laufendem Push 5 min).
    """
    if fehler <= 1:
        return grundtakt
    gestreckt = POLL_OHNE_PUSH * (2 ** min(fehler - 1, 10))
    return max(grundtakt, min(gestreckt, POLL_HOECHSTENS))


def pruefe_aktion(typ: str) -> None:
    """Regel A, gemeinsam für beide Wege."""
    if typ not in ERLAUBTE_AKTIONEN:
        raise PanoptesGesperrt("nicht_erlaubt")
