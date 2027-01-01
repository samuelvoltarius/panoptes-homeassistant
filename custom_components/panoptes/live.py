"""Live-Bild des Autos: läuft nur, wenn jemand es ausdrücklich startet, und endet von selbst.

Der Schalter „Live-Bild“ ruft ``LiveSitzung.starten`` auf. Nur das löst einen Aufruf ans Auto aus
(``POST /api/live/v1/bild``). Die Kamera-Entität liest allein ``LiveSitzung.bild`` und fragt das Auto nie selbst.

Ende: nach drei Minuten (Panoptes zählt selbst, HA zusätzlich), beim Ausschalten, wenn eine Weile niemand ein Bild
abgeholt hat, und beim Entladen der Integration. Bilder liegen nur im Arbeitsspeicher und sind danach weg.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import contextlib
from datetime import datetime, timedelta
from functools import lru_cache
import io
import json
import logging
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Protocol

import aiohttp

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .api import PanoptesAnmeldungFehlt, PanoptesFehler

if TYPE_CHECKING:
    from .coordinator import PanoptesCoordinator

_LOGGER = logging.getLogger(__name__)

HOECHSTENS_S = 180  # wie Panoptes selbst
OHNE_ZUSCHAUER_S = 45  # so lange darf niemand ein Bild abholen, dann endet die Übertragung
STUECK_HOECHSTENS = 4 * 1024 * 1024

KOPF, TEIL, ENDE, LETZTER_TEIL = 0x10, 0x11, 0x13, 0x14

KAMERAS = ("rundum", "vorne", "rechts", "hinten", "links")  # Nummer = Platz in der Liste

# Grund aus Panoptes → Platzhalterbild und Meldung (Texte: exceptions.live_* und bilder/)
GRUENDE = {
    "recht_live": "live_recht",
    "update": "live_update",
    "live_belegt": "live_belegt",
    "zu_oft": "live_grenze",
    "medien_tageslimit": "live_grenze",
    "decoder": "live_decoder",
}


def grund_schluessel(grund: str | None) -> str:
    return GRUENDE.get(grund or "", "live_weg")


@lru_cache(maxsize=32)
def platzhalter(name: str, sprache: str) -> bytes:
    """Hinweisbild statt eines Kamerabilds (Dateizugriff: im Executor aufrufen)."""
    kurz = "de" if sprache.startswith("de") else "en"
    return (Path(__file__).parent / "bilder" / f"{name}_{kurz}.jpg").read_bytes()


class Dekoder(Protocol):
    def bild(self, daten: bytes) -> bytes | None: ...


class H264Dekoder:
    """H.264 → JPEG mit PyAV. Das bringt Home Assistant für seine eigene Stream-Funktion mit."""

    def __init__(self) -> None:
        import av  # noqa: PLC0415 – nur beim Start des Live-Bilds nötig

        self._av = av
        self._codec = av.CodecContext.create("h264", "r")

    def bild(self, daten: bytes) -> bytes | None:
        try:
            bilder = self._codec.decode(self._av.Packet(daten))
        except self._av.error.FFmpegError:
            return None  # bis zum ersten Schlüsselbild normal
        if not bilder:
            return None
        puffer = io.BytesIO()
        bilder[-1].to_image().save(puffer, "JPEG", quality=80)
        return puffer.getvalue()


async def lies_stuecke(inhalt: aiohttp.StreamReader) -> AsyncIterator[tuple[int, bytes]]:
    """4 Byte Länge, dann Typ (1), Kennung (4) und Daten. Endet mit der Verbindung."""
    while True:
        try:
            laenge = int.from_bytes(await inhalt.readexactly(4), "big")
            if not 5 <= laenge <= STUECK_HOECHSTENS:
                raise PanoptesFehler("format")
            stueck = await inhalt.readexactly(laenge)
        except asyncio.IncompleteReadError:
            return
        yield stueck[0], stueck[5:]


class LiveSitzung:
    """Höchstens eine laufende Übertragung je Auto."""

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        self._coordinator = coordinator
        self.kamera = 0
        self.bild: bytes | None = None
        self.bis: datetime | None = None
        self.grund: str | None = None  # warum es zuletzt nicht ging
        self._task: asyncio.Task[None] | None = None
        self._startet = False
        self._start_sperre = asyncio.Lock()
        self._abgeholt = 0.0
        self._niemand = False
        self._hoerer: list[Callable[[], None]] = []

    @property
    def laeuft(self) -> bool:
        return self._startet or self._task is not None

    @callback
    def hoeren(self, hoerer: Callable[[], None]) -> Callable[[], None]:
        self._hoerer.append(hoerer)
        return lambda: self._hoerer.remove(hoerer)

    @callback
    def _melden(self) -> None:
        for hoerer in list(self._hoerer):
            hoerer()

    @callback
    def abholen(self) -> bytes | None:
        """Aktuelles Bild für die Kamera-Entität. Ruft das Auto nie."""
        if not self.laeuft:
            return None
        self._abgeholt = time.monotonic()
        return self.bild

    async def starten(self) -> None:
        """Nur auf ausdrücklichen Wunsch. Fehler beim Start gehen an den Aufrufer."""
        async with self._start_sperre:
            await self._starten()

    async def _starten(self) -> None:
        if self.laeuft:
            return
        self._startet = True
        self.grund = None
        antwort: aiohttp.ClientResponse | None = None
        try:
            dekoder = await self._dekoder()
            antwort = await self._coordinator.api.live_bild(self.kamera)
            if not self._startet:  # inzwischen ausgeschaltet
                antwort.close()
                return
            self._abgeholt = time.monotonic()
            self._niemand = False
            self.bis = dt_util.utcnow() + timedelta(seconds=HOECHSTENS_S)
            self._task = self._coordinator.config_entry.async_create_background_task(
                self._coordinator.hass, self._lesen(antwort, dekoder), "panoptes_live"
            )
        except PanoptesFehler as err:
            self.grund = err.grund
            if isinstance(err, PanoptesAnmeldungFehlt):
                self._coordinator.config_entry.async_start_reauth(self._coordinator.hass)
            raise
        except BaseException:
            if antwort is not None:
                antwort.close()
            raise
        finally:
            self._startet = False
            self._melden()

    async def beenden(self) -> None:
        self._startet = False
        if (task := self._task) is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _dekoder(self) -> Dekoder:
        try:
            return await self._coordinator.hass.async_add_executor_job(H264Dekoder)
        except ImportError as err:
            raise PanoptesFehler("decoder") from err

    async def _lesen(self, antwort: aiohttp.ClientResponse, dekoder: Dekoder) -> None:
        wache = self._coordinator.hass.loop.create_task(self._zuschauer_wache(antwort))
        try:
            async with asyncio.timeout(HOECHSTENS_S + 5):
                await self._bilder(antwort, dekoder)
        except TimeoutError:
            pass
        except PanoptesFehler as err:
            self.grund = err.grund
        except aiohttp.ClientError:
            self.grund = None if self._niemand else "nicht_erreichbar"
        finally:
            wache.cancel()
            antwort.close()  # Verbindung weg = Panoptes hört sofort auf
            self._task = None
            self.bild = None
            self.bis = None
            self._melden()

    async def _zuschauer_wache(self, antwort: aiohttp.ClientResponse) -> None:
        while time.monotonic() - self._abgeholt < OHNE_ZUSCHAUER_S:
            await asyncio.sleep(1)
        _LOGGER.debug("Live-Bild beendet, niemand sieht zu")
        self._niemand = True
        antwort.close()

    async def _bilder(self, antwort: aiohttp.ClientResponse, dekoder: Dekoder) -> None:
        teile: list[bytes] = []
        groesse = 0
        async for typ, daten in lies_stuecke(antwort.content):
            if typ == ENDE:
                grund = _grund(daten)
                if grund not in ("zeit_um", "keine_interaktion", "abgebrochen"):
                    self.grund = grund
                return
            if typ not in (TEIL, LETZTER_TEIL):
                continue
            teile.append(daten)
            groesse += len(daten)
            if groesse > STUECK_HOECHSTENS:
                raise PanoptesFehler("format")
            if typ == TEIL:
                continue
            nachricht, teile, groesse = b"".join(teile), [], 0
            bild = await self._coordinator.hass.async_add_executor_job(dekoder.bild, nachricht)
            if bild is not None:
                erstes = self.bild is None
                self.bild = bild
                if erstes:
                    self._abgeholt = time.monotonic()
                    self._melden()


def _grund(daten: bytes) -> str:
    try:
        ende: Any = json.loads(daten)
        return str(ende.get("grund") or "unbekannt")
    except (ValueError, AttributeError):
        return "unbekannt"
