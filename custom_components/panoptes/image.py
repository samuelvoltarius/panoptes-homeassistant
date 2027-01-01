"""Bild-Entitäten: letztes Wächter-Bild und Fahrzeugbild.

Fahrzeugbild (Panoptes 0.1.43.25+): das offizielle BYD-Bild des eigenen Autos, nur zur Anzeige.

Nur im Modus „Direkt“ und nur, wenn Panoptes im Block ``byd_cloud`` ein Bild meldet. Das Bild liegt im Speicher des
Autos (einmal am Tag aus der BYD-Cloud geholt); HA holt es über ``/api/ha/v1/fahrzeugbild`` und hält es im Speicher.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import PanoptesFehler
from .const import SIGNAL_EREIGNIS
from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity
from .live import platzhalter

# Panoptes holt das Bild höchstens einmal am Tag; öfter fragen bringt nichts.
BILD_NEU_HOLEN = timedelta(hours=24)


# Panoptes 0.1.43.28 zeigt im Block auf diesen Pfad. Ältere Versionen melden ein Bild unter einem Fahrzeug-Pfad, den HA
# nach Regel A nie aufruft – dann gibt es kein Bild (sonst bliebe die Bild-Karte grau).
BILD_PFAD = "/api/ha/v1/fahrzeugbild"


def bild_gemeldet(coordinator: PanoptesCoordinator) -> bool:
    block = coordinator.data.block("byd_cloud") if coordinator.data else None
    return bool(block and block.get("fahrzeugBild") == BILD_PFAD)


# Ein Wächter-Bild entsteht erst kurz nach der Meldung: höchstens so oft nachfragen (Panoptes: 10 Abrufe je Minute).
VERSUCHE = 5
VERSUCH_ABSTAND_S = 3.0
BILD_RECHTE = ("standbild", "kamera")


async def async_setup_entry(
    hass: HomeAssistant, entry: PanoptesConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if not isinstance(coordinator, PanoptesCoordinator):
        return  # Webhook-Weg: HA kann das Auto nicht abfragen
    async_add_entities([WaechterBild(coordinator)])
    angelegt = False

    @callback
    def anlegen() -> None:
        nonlocal angelegt
        if angelegt or not bild_gemeldet(coordinator):
            return
        angelegt = True
        async_add_entities([FahrzeugBild(coordinator)])

    anlegen()
    entry.async_on_unload(coordinator.async_add_listener(anlegen))


class FahrzeugBild(PanoptesEntity, ImageEntity):
    """Offizielles Fahrzeugbild von BYD, nur zur Anzeige auf den eigenen Geräten."""

    _attr_translation_key = "fahrzeugbild"
    _attr_icon = "mdi:car-side"

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        PanoptesEntity.__init__(self, coordinator, "fahrzeugbild")
        ImageEntity.__init__(self, coordinator.hass)
        self._bild: bytes | None = None
        self._geholt = None

    @property
    def available(self) -> bool:
        return super().available and bild_gemeldet(self.coordinator)

    async def async_image(self) -> bytes | None:
        jetzt = dt_util.utcnow()
        if self._bild is not None and self._geholt is not None and jetzt - self._geholt < BILD_NEU_HOLEN:
            return self._bild
        try:
            antwort = await self.coordinator.api.fahrzeugbild()
        except PanoptesFehler:
            return self._bild  # Auto gerade nicht erreichbar: das letzte Bild bleibt
        if antwort is None:
            return self._bild
        inhalt, art = antwort
        if inhalt != self._bild:
            self._attr_image_last_updated = jetzt
        self._bild, self._attr_content_type, self._geholt = inhalt, art, jetzt
        return self._bild

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Ohne Zeitstempel zeigt HA kein Bild an: der erste Abruf legt ihn fest.
        if self._attr_image_last_updated is None:
            self._attr_image_last_updated = dt_util.utcnow()


class WaechterBild(PanoptesEntity, ImageEntity):
    """Standbild zum letzten Wächter-Ereignis. Ab Werk ausgeschaltet.

    Geholt wird nur nach einem Ereignis und nur, wenn die Kopplung das Recht ``standbild`` oder ``kamera`` hat. Sonst
    steht ein Hinweis im Bild. Das Bild liegt nur im Arbeitsspeicher; nach einem Neustart ist es weg.
    """

    _attr_translation_key = "waechter_bild"
    _attr_icon = "mdi:cctv"
    _attr_content_type = "image/jpeg"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        PanoptesEntity.__init__(self, coordinator, "waechter_bild")
        ImageEntity.__init__(self, coordinator.hass)
        self._bild: bytes | None = None
        self._ereignis: dict[str, Any] | None = None  # Ereignis, zu dem das Bild gehört
        self._hinweis: str | None = None
        self._holen: asyncio.Task[None] | None = None

    def _recht_fehlt(self) -> bool:
        rechte = self.coordinator.rechte
        return rechte is not None and not any(r in rechte for r in BILD_RECHTE)

    def _hinweis_jetzt(self) -> str:
        return "bild_recht" if self._recht_fehlt() else self._hinweis or "bild_keins"

    @property
    def available(self) -> bool:
        return True  # das letzte Bild bleibt sichtbar, auch wenn das Auto schläft

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._bild is None:
            return {"hinweis": self._hinweis_jetzt()}
        return {k: v for k, v in (self._ereignis or {}).items() if k in ("art", "ereignis_id")}

    async def async_image(self) -> bytes | None:
        if self._bild is not None:
            return self._bild
        return await self.hass.async_add_executor_job(platzhalter, self._hinweis_jetzt(), self.hass.config.language)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_EREIGNIS.format(self.coordinator.config_entry.entry_id), self._empfange
            )
        )
        self.async_on_remove(self._abbrechen)

    @callback
    def _abbrechen(self) -> None:
        if self._holen is not None:
            self._holen.cancel()
            self._holen = None

    @callback
    def _empfange(self, kanal: str, art: str, daten: dict[str, Any]) -> None:
        if kanal != "waechter" or not daten.get("ereignis_id") or self._recht_fehlt():
            return
        self._abbrechen()
        self._holen = self.coordinator.config_entry.async_create_background_task(
            self.hass, self._hole({**daten, "art": art}), "panoptes_waechter_bild"
        )

    async def _hole(self, ereignis: dict[str, Any]) -> None:
        bild = None
        hinweis = "bild_weg"
        for versuch in range(VERSUCHE):
            if versuch:
                await asyncio.sleep(VERSUCH_ABSTAND_S)
            try:
                bild = await self.coordinator.api.standbild(str(ereignis["ereignis_id"]))
            except PanoptesFehler as err:
                if err.grund == "recht_bild":
                    hinweis = "bild_recht"
                elif err.grund == "update":
                    hinweis = "live_update"
                break
            if bild is not None:
                break
        # Ohne neues Bild nie das alte stehen lassen: es gehörte zu einem anderen Ereignis.
        self._bild, self._ereignis, self._hinweis = bild, ereignis, hinweis
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()
