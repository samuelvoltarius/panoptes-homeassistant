"""Schlanker Client für die lokale Panoptes-API (Port 8180).

Vertrag: HA_VERTRAG.md (Koordination) + KOPPLUNG_ANFRAGE.md + EINSTELLUNGEN_SCHEMA.md.
Regel A: Dieser Client kennt keinen einzigen Fahrzeug-Endpunkt (/api/vehicle/* u. a.).
Er spricht nur Kopplung, Zustand, Ereignisse, Einstellungen und die Erlaubnislisten
``ERLAUBTE_AKTIONEN`` und ``STEUER_AKTIONEN`` (Vertrag Teil E, je Gruppe ein eigenes Recht am Auto).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
import logging
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from .const import ERLAUBTE_AKTIONEN, KOPPLUNG_ART, STANDARD_PORT, STEUER_AKTIONEN, ZIELE_AKTIONEN

_LOGGER = logging.getLogger(__name__)

ZEITLIMIT = aiohttp.ClientTimeout(total=15)
BILD_HOECHSTENS = 3 * 1024 * 1024  # wie Panoptes selbst
EREIGNIS_ID = re.compile(r"[0-9a-f]{32}")
LIVE_INHALT = "application/vnd.panoptes.live"
LIVE_START_S = 40  # eine kalte Kamera braucht bis zu 25 s


class PanoptesFehler(Exception):
    """Allgemeiner Fehler; ``grund`` stammt aus der Server-Antwort, falls vorhanden."""

    def __init__(
        self, grund: str = "unbekannt", status: int | None = None, daten: dict[str, Any] | None = None
    ) -> None:
        super().__init__(grund)
        self.grund = grund
        self.status = status
        self.daten = daten or {}  # Rumpf der Ablehnung, z. B. die Treffer einer mehrdeutigen Adresse


class KlimaZuSchnell(PanoptesFehler):
    """H-4: „Vorheizen + Entfrosten“ wurde vor weniger als einer Minute schon gestartet (nichts gesendet)."""

    def __init__(self, sekunden: int) -> None:
        super().__init__("zu_schnell")
        self.sekunden = sekunden


class PanoptesNichtErreichbar(PanoptesFehler):
    """Netzwerkfehler oder Zeitüberschreitung."""


class PanoptesAnmeldungFehlt(PanoptesFehler):
    """401: Token abgelaufen oder widerrufen → Neu-Kopplung (reauth)."""


class PanoptesGesperrt(PanoptesFehler):
    """403: Server verweigert (z. B. nurLesendExtern, fahrzeugaktion)."""


class PanoptesNichtVorhanden(PanoptesFehler):
    """404: Endpunkt gibt es in dieser Panoptes-Version (noch) nicht."""


class PanoptesZuOft(PanoptesFehler):
    """429: Ratenlimit oder zu viele offene Anfragen."""


def normalisiere_url(eingabe: str) -> str:
    """'100.64.0.10' → 'http://100.64.0.10:8180'. Pfad, Query und Fragment fallen weg."""
    text = eingabe.strip()
    if not text:
        raise ValueError("leer")
    if "://" not in text:
        text = f"http://{text}"
    teile = urlsplit(text)
    if teile.scheme not in ("http", "https") or not teile.hostname:
        raise ValueError("ungueltig")
    host = teile.hostname
    if ":" in host:  # IPv6
        host = f"[{host}]"
    port = teile.port or (STANDARD_PORT if teile.scheme == "http" else 443)
    return urlunsplit((teile.scheme, f"{host}:{port}", "", "", ""))


@dataclass(slots=True)
class KopplungsAnfrage:
    """Antwort auf POST /auth/kopplung/anfrage. ``id`` ist das Abhol-Geheimnis (nie loggen)."""

    id: str
    gueltig_bis: int | None
    abfrage_alle_s: float


@dataclass(slots=True)
class KopplungsErgebnis:
    """Endstatus des Abholens."""

    status: str  # erlaubt | abgelehnt | abgelaufen | abgeholt | unbekannt
    jwt: str | None = None
    kopplung_id: str | None = None


class PanoptesApi:
    """Ein Panoptes-Auto."""

    def __init__(self, session: aiohttp.ClientSession, url: str, token: str | None = None) -> None:
        self._session = session
        self.url = url.rstrip("/")
        self.token = token

    # ------------------------------------------------------------------ Grundlage
    def _kopf(self) -> dict[str, str]:
        kopf = {"Accept": "application/json"}
        if self.token:
            kopf["Authorization"] = f"Bearer {self.token}"
        return kopf

    async def _anfrage(
        self,
        methode: str,
        pfad: str,
        *,
        json_body: Any = None,
        params: dict[str, str] | None = None,
        erlaubte_status: tuple[int, ...] = (),
    ) -> tuple[int, dict[str, Any]]:
        try:
            async with self._session.request(
                methode,
                f"{self.url}{pfad}",
                json=json_body,
                params=params,
                headers=self._kopf(),
                timeout=ZEITLIMIT,
            ) as antwort:
                try:
                    daten = await antwort.json(content_type=None)
                except (aiohttp.ContentTypeError, json.JSONDecodeError, ValueError):
                    daten = None
                if not isinstance(daten, dict):
                    daten = {}
                status = antwort.status
        except (TimeoutError, aiohttp.ClientError) as err:
            raise PanoptesNichtErreichbar("nicht_erreichbar") from err

        if status < 400 or status in erlaubte_status:
            return status, daten
        grund = str(daten.get("grund") or daten.get("status") or daten.get("error") or status)
        if status == 401:
            raise PanoptesAnmeldungFehlt(grund, status)
        if status == 403:
            raise PanoptesGesperrt(grund, status)
        if status == 404:
            raise PanoptesNichtVorhanden(grund, status)
        if status == 429:
            raise PanoptesZuOft(grund, status)
        raise PanoptesFehler(grund, status)

    # ------------------------------------------------------------------ Kopplung
    async def kopplung_anfragen(self, geraet: str, pruefzahl: str) -> KopplungsAnfrage:
        """Kopplungs-Anfrage stellen (ohne Login). Panoptes meldet sie per Telegram/Web/Display."""
        _, daten = await self._anfrage(
            "POST",
            "/auth/kopplung/anfrage",
            json_body={"geraet": geraet[:40], "pruefzahl": pruefzahl, "art": KOPPLUNG_ART},
        )
        if not daten.get("ok") or not daten.get("id"):
            raise PanoptesFehler(str(daten.get("grund", "antwort")))
        return KopplungsAnfrage(
            id=str(daten["id"]),
            gueltig_bis=daten.get("gueltigBis"),
            abfrage_alle_s=max(1.0, float(daten.get("abfrageAlleMs") or 2000) / 1000),
        )

    async def kopplung_mit_code(self, code: str, geraet: str) -> KopplungsErgebnis:
        """Einmal-Code aus „Alles verbinden“ in Panoptes einlösen (POST /auth/kopplung, Panoptes ab 0.1.43.28).

        Art und Rechte stehen im Code, nicht in dieser Anfrage. Ungültig/abgelaufen → Status ``code_ungueltig``.
        """
        _, daten = await self._anfrage(
            "POST",
            "/auth/kopplung",
            json_body={"code": code.strip()[:32], "name": geraet[:40], "art": KOPPLUNG_ART},
        )
        if daten.get("success") and daten.get("jwt"):
            art = daten.get("art")
            if art is not None and art != KOPPLUNG_ART:
                # Code für ein anderes Gerät (z. B. Handy) – nicht als Home Assistant benutzen
                return KopplungsErgebnis("falsche_art", daten.get("jwt"), daten.get("kopplungId"))
            return KopplungsErgebnis("erlaubt", daten.get("jwt"), daten.get("kopplungId"))
        return KopplungsErgebnis("code_ungueltig")

    async def kopplung_abholen(self, anfrage_id: str) -> KopplungsErgebnis:
        """Einmal abfragen. 'wartet' → None-Status 'wartet'."""
        _, daten = await self._anfrage(
            "GET", f"/auth/kopplung/anfrage/{anfrage_id}", erlaubte_status=(404,)
        )
        status = str(daten.get("status") or "unbekannt")
        if status == "erlaubt":
            return KopplungsErgebnis("erlaubt", daten.get("jwt"), daten.get("kopplungId"))
        return KopplungsErgebnis(status)

    async def sitzung_erneuern(self) -> str:
        """Gleitende Laufzeit: neuer JWT für dieselbe Kopplung."""
        _, daten = await self._anfrage("POST", "/api/sitzung/erneuern")
        jwt = daten.get("jwt")
        if not jwt:
            raise PanoptesFehler("kein_jwt")
        self.token = str(jwt)
        return self.token

    async def selbst_widerrufen(self) -> bool:
        """Eigene Kopplung widerrufen (POST /api/sitzung/abmelden, nur eigene kid).

        True, wenn sie danach sicher ungültig ist. 404 (alte Version oder Kopplung unbekannt) und
        400 keine_kopplung gelten nicht als Erfolg → Aufrufer weist auf Handentfernen hin.
        """
        try:
            await self._anfrage("POST", "/api/sitzung/abmelden", json_body={})
        except PanoptesAnmeldungFehlt:
            return True  # Token war schon ungültig = Ziel erreicht
        return True

    # ------------------------------------------------------------------ Lesen
    async def zustand(self, *, position: bool = False, sprache: str | None = None) -> dict[str, Any]:
        params: dict[str, str] = {}
        if position:
            params["position"] = "1"
        if sprache:
            params["sprache"] = sprache
        _, daten = await self._anfrage("GET", "/api/ha/v1/zustand", params=params or None)
        return daten

    async def daten(self) -> dict[str, Any]:
        """Ab Panoptes 0.1.43.21: Ladekosten, Ersparnis (Schätzung), Clips (nur Zähler), Meldungen, BYD-Summen.

        Nur lesend. Ältere Versionen antworten mit 404 (``PanoptesNichtVorhanden``).
        """
        _, daten = await self._anfrage("GET", "/api/ha/v1/daten")
        return daten if isinstance(daten, dict) else {}

    async def fahrzeugbild(self) -> tuple[bytes, str] | None:
        """Ab Panoptes 0.1.43.28: offizielles BYD-Fahrzeugbild aus dem Speicher des Autos (nur lesen).

        ``None``, wenn (noch) keines da ist (404). Bilddaten höchstens 2 MB.
        """
        try:
            async with self._session.get(
                f"{self.url}/api/ha/v1/fahrzeugbild", headers=self._kopf(), timeout=ZEITLIMIT
            ) as antwort:
                if antwort.status == 404:
                    return None
                if antwort.status == 401:
                    raise PanoptesAnmeldungFehlt("401", 401)
                if antwort.status >= 400:
                    raise PanoptesFehler(str(antwort.status), antwort.status)
                art = (antwort.content_type or "").lower()
                if not art.startswith("image/"):
                    raise PanoptesFehler("kein_bild")
                inhalt = await lies_begrenzt(antwort.content, BILD_HOECHSTENS)
                if inhalt is None:
                    raise PanoptesFehler("bild_zu_gross")
                return inhalt, art
        except (TimeoutError, aiohttp.ClientError) as err:
            raise PanoptesNichtErreichbar("nicht_erreichbar") from err

    async def standbild(self, ereignis_id: str) -> bytes | None:
        """Standbild zu einem Wächter-Ereignis (Recht ``standbild`` oder ``kamera``).

        ``None`` = Panoptes schreibt das Bild noch (202), gleich noch einmal fragen.
        """
        if not EREIGNIS_ID.fullmatch(ereignis_id):
            raise PanoptesFehler("ereignis_id")
        try:
            async with self._session.get(
                f"{self.url}/api/waechter/standbild/{ereignis_id}", headers=self._kopf(), timeout=ZEITLIMIT
            ) as antwort:
                if antwort.status == 202:
                    return None
                if antwort.status != 200:
                    daten = await _json_oder_leer(antwort)
                    grund = str(daten.get("grund") or antwort.status)
                    if antwort.status == 401:
                        raise PanoptesAnmeldungFehlt(grund, 401)
                    if antwort.status == 403:
                        raise PanoptesGesperrt("recht_bild" if daten.get("recht") else "update", 403)
                    raise PanoptesFehler(grund, antwort.status)
                if (antwort.content_type or "").lower() != "image/jpeg":
                    raise PanoptesFehler("kein_bild")
                inhalt = await lies_begrenzt(antwort.content, BILD_HOECHSTENS)
                if not inhalt:
                    raise PanoptesFehler("bild_zu_gross" if inhalt is None else "kein_bild")
                return inhalt
        except (TimeoutError, aiohttp.ClientError) as err:
            raise PanoptesNichtErreichbar("nicht_erreichbar") from err

    async def live_bild(self, kamera: int) -> aiohttp.ClientResponse:
        """Live-Bild starten (Recht ``live``). Nur auf ausdrücklichen Wunsch aufrufen, siehe live.py.

        Der Aufrufer liest den Strom und schließt die Antwort; damit endet die Übertragung im Auto.
        """
        antwort: aiohttp.ClientResponse | None = None
        try:
            async with asyncio.timeout(LIVE_START_S):
                antwort = await self._session.post(
                    f"{self.url}/api/live/v1/bild",
                    json={"kamera": kamera},
                    headers=self._kopf(),
                    timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=LIVE_START_S),
                )
                if antwort.status == 200 and antwort.content_type == LIVE_INHALT:
                    return antwort
                fehler = live_fehler(antwort.status, await _json_oder_leer(antwort))
        except (TimeoutError, aiohttp.ClientError) as err:
            if antwort is not None:
                antwort.close()
            raise PanoptesNichtErreichbar("nicht_erreichbar") from err
        except BaseException:
            if antwort is not None:
                antwort.close()
            raise
        antwort.close()
        raise fehler

    async def regeln(self) -> list[dict[str, Any]]:
        _, daten = await self._anfrage("GET", "/api/ha/v1/regeln")
        regeln = daten.get("regeln")
        return [r for r in regeln if isinstance(r, dict)] if isinstance(regeln, list) else []

    async def einstellungen_schema(self, sprache: str | None = None) -> dict[str, Any]:
        params = {"sprache": sprache} if sprache else None
        _, daten = await self._anfrage("GET", "/api/einstellungen/schema", params=params)
        return daten

    async def einstellungen(self) -> dict[str, Any]:
        _, daten = await self._anfrage("GET", "/api/einstellungen")
        return daten

    # ------------------------------------------------------------------ Wallbox (nur lesen)
    async def wallbox_einrichtung(self) -> dict[str, Any]:
        """GET /api/wallbox/einrichtung (Vertrag wallbox-einrichtung/1, ab Panoptes 0.1.43.41).

        Enthält den Tuya-localKey nur, wenn der Besitzer die Weitergabe im Auto erlaubt hat. Die Antwort trägt damit
        ein Geheimnis: nie loggen. Den Schalter ``POST /api/wallbox/teilen`` kennt dieser Client absichtlich nicht.
        """
        _, daten = await self._anfrage("GET", "/api/wallbox/einrichtung")
        return daten

    async def wallbox_modelle(self) -> dict[str, Any]:
        """GET /api/wallbox/modelle: Tuya-/Modbus-Modelllisten (öffentliche Datentabellen, mit sha256)."""
        _, daten = await self._anfrage("GET", "/api/wallbox/modelle")
        return daten

    # ------------------------------------------------------------------ Schreiben
    async def einstellung_setzen(self, etag: str | None, key: str, wert: Any) -> dict[str, Any]:
        """Ein Feld speichern. Bei veraltetem etag einmal mit frischem etag wiederholen."""
        for _ in range(2):
            status, daten = await self._anfrage(
                "PUT",
                "/api/einstellungen",
                json_body={"etag": etag, "werte": {key: wert}},
                erlaubte_status=(409,),
            )
            if status == 409:
                etag = daten.get("etag")
                continue
            fehler = daten.get("fehler") or {}
            if key in fehler:
                grund = str(fehler[key])
                if grund == "nurLesendExtern":
                    raise PanoptesGesperrt(grund, 403)
                raise PanoptesFehler(grund, status)
            return daten
        raise PanoptesFehler("veraltet", 409)

    async def aktion(self, aktion: str, /, **werte: Any) -> dict[str, Any]:
        """Panoptes-eigene Aktion. Alles außerhalb der Erlaubnisliste bricht HIER ab (Regel A)."""
        if aktion not in ERLAUBTE_AKTIONEN:
            raise PanoptesGesperrt("nicht_erlaubt")
        _, daten = await self._anfrage(
            "POST", "/api/ha/v1/aktion", json_body={**werte, "aktion": aktion}
        )
        if daten.get("ok") is False:
            raise PanoptesFehler(str(daten.get("grund", "abgelehnt")))
        return daten

    async def steuerung(self) -> dict[str, Any]:
        """Stand für die Steuerung. Ältere Panoptes sperren den unbekannten Pfad mit 403 oder 404."""
        try:
            _, daten = await self._anfrage("GET", "/api/ha/v1/steuerung")
        except PanoptesGesperrt as err:
            raise PanoptesNichtVorhanden(err.grund, err.status) from err
        return daten

    async def steuern(self, aktion: str, /, **werte: Any) -> dict[str, Any]:
        """Ein Befehl nach Vertrag Teil E. Antwort mit ``gesendet`` und ``bestaetigt``; Ablehnung → Ausnahme."""
        if aktion not in STEUER_AKTIONEN:
            raise PanoptesGesperrt("nicht_erlaubt")
        status, daten = await self._anfrage(
            "POST", "/api/ha/v1/steuerung", json_body={**werte, "aktion": aktion}, erlaubte_status=(403,)
        )
        if status == 403 and "ok" not in daten:
            raise PanoptesNichtVorhanden("403", 403)  # Panoptes kennt den Weg noch nicht
        if daten.get("ok") is not True:
            klasse = PanoptesGesperrt if status == 403 else PanoptesFehler
            raise klasse(str(daten.get("grund") or "abgelehnt"), status)
        return daten

    async def ziele(self) -> dict[str, Any]:
        """Stand nach Vertrag Teil G: was erlaubt ist, gespeicherte Ziele ohne Lage, letztes Ziel, Navigation."""
        try:
            _, daten = await self._anfrage("GET", "/api/ziele/v1")
        except PanoptesGesperrt as err:
            raise PanoptesNichtVorhanden(err.grund, err.status) from err
        return daten

    async def ziele_aktion(self, aktion: str, /, **werte: Any) -> dict[str, Any]:
        """Eine Aktion nach Teil G. Jede Ablehnung mit ``ok`` kommt von dort, ohne ``ok`` kennt Panoptes den Weg nicht."""
        if aktion not in ZIELE_AKTIONEN:
            raise PanoptesGesperrt("nicht_erlaubt")
        status, daten = await self._anfrage(
            "POST", "/api/ziele/v1", json_body={**werte, "aktion": aktion},
            erlaubte_status=(400, 403, 404, 409, 429, 502),
        )
        if status in (403, 404) and "ok" not in daten:
            raise PanoptesNichtVorhanden(str(status), status)
        if daten.get("ok") is not True:
            raise PanoptesFehler(str(daten.get("grund") or "abgelehnt"), status, daten)
        return daten

    # ------------------------------------------------------------------ Push
    async def ereignisse(self) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Server-Sent Events lesen. Endet, wenn der Server den Stream schließt."""
        kopf = self._kopf() | {"Accept": "text/event-stream"}
        try:
            antwort = await self._session.get(
                f"{self.url}/api/ha/v1/ereignisse",
                headers=kopf,
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=90),
            )
        except (TimeoutError, aiohttp.ClientError) as err:
            raise PanoptesNichtErreichbar("nicht_erreichbar") from err
        async with antwort:
            if antwort.status == 401:
                raise PanoptesAnmeldungFehlt("401", 401)
            if antwort.status == 404:
                raise PanoptesNichtVorhanden("404", 404)
            if antwort.status >= 400:
                raise PanoptesFehler(str(antwort.status), antwort.status)
            async for art, daten in lies_sse(antwort.content):
                yield art, daten


def live_fehler(status: int, daten: dict[str, Any]) -> PanoptesFehler:
    """Antwort von ``POST /api/live/v1/bild`` in einen Fehler übersetzen.

    403 mit ``recht`` heißt: Recht fehlt. 403 ohne ``recht`` oder 404: diese Panoptes-Version kennt den Weg noch nicht.
    """
    grund = str(daten.get("grund") or status)
    if status == 401:
        return PanoptesAnmeldungFehlt(grund, status)
    if status == 403:
        return PanoptesGesperrt("recht_live" if daten.get("recht") == "live" else "update", status)
    if status == 404:
        return PanoptesNichtVorhanden("update", status)
    return PanoptesFehler(grund, status)


async def _json_oder_leer(antwort: aiohttp.ClientResponse) -> dict[str, Any]:
    """Kleine JSON-Antwort oder ``{}``; eine fremde, große Antwort wird nicht gelesen."""
    inhalt = await lies_begrenzt(antwort.content, 64 * 1024)
    try:
        daten = json.loads(inhalt or b"{}")
    except ValueError:
        return {}
    return daten if isinstance(daten, dict) else {}


async def lies_begrenzt(inhalt: aiohttp.StreamReader, hoechstens: int) -> bytes | None:
    """Ganzen Rumpf lesen, höchstens ``hoechstens`` Bytes; mehr → None.

    H-3 (Rundgang 08.12.2026): ``read(n)`` liefert nur, was gerade im Puffer liegt, nicht n Bytes. Ein einzelner Aufruf
    schnitt große Antworten (Bild, Webhook-Rumpf) mitten drin ab. Darum bis zum Ende (leeres Stück) weiterlesen.
    """
    teile = bytearray()
    while True:
        stueck = await inhalt.read(hoechstens + 1 - len(teile))
        if not stueck:
            return bytes(teile)
        teile += stueck
        if len(teile) > hoechstens:
            return None


async def lies_sse(inhalt: aiohttp.StreamReader) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Minimaler SSE-Parser (event/data, Kommentare = Ping)."""
    art = "message"
    zeilen: list[str] = []
    try:
        async for roh in inhalt:
            zeile = roh.decode("utf-8", errors="replace").rstrip("\r\n")
            if not zeile:
                if zeilen:
                    try:
                        daten = json.loads("\n".join(zeilen))
                    except json.JSONDecodeError:
                        daten = None
                    if isinstance(daten, dict):
                        yield art, daten
                art, zeilen = "message", []
                continue
            if zeile.startswith(":"):
                continue
            feld, _, wert = zeile.partition(":")
            wert = wert.removeprefix(" ")
            if feld == "event":
                art = wert or "message"
            elif feld == "data":
                zeilen.append(wert)
    except (TimeoutError, aiohttp.ClientError) as err:
        raise PanoptesNichtErreichbar("stream") from err


def lies_kopplungslink(text: str) -> tuple[str | None, str | None]:
    """Link aus Panoptes „Alles verbinden“ (``…#k=<base64url JSON>``) oder ein nackter Code.

    Rückgabe ``(code, adresse)``: ``code`` = ``g.homeassistant`` aus dem Link bzw. der eingegebene Code, ``adresse`` =
    erste Direktadresse ``u[0]`` (oder None). Der Handy-Code ``c`` wird nie genommen.
    """
    import base64

    text = (text or "").strip()
    if "#k=" not in text:
        roh = text.replace("-", "").replace(" ", "").upper()
        return (roh if 6 <= len(roh) <= 32 and roh.isalnum() else None), None
    teil = text.split("#k=", 1)[1].split("&", 1)[0]
    try:
        inhalt = json.loads(base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, None
    if not isinstance(inhalt, dict) or inhalt.get("v") != 2:
        return None, None
    g = inhalt.get("g") if isinstance(inhalt.get("g"), dict) else {}
    code = g.get(KOPPLUNG_ART)
    u = inhalt.get("u")
    adresse = u[0] if isinstance(u, list) and u and isinstance(u[0], str) else None
    return (str(code) if isinstance(code, str) and code else None), adresse
