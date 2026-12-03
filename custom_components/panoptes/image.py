"""Fahrzeugbild (Panoptes 0.1.43.25+): das offizielle BYD-Bild des eigenen Autos, nur zur Anzeige.

Nur im Modus „Direkt“ und nur, wenn Panoptes im Block ``byd_cloud`` ein Bild meldet. Das Bild liegt im Speicher des
Autos (einmal am Tag aus der BYD-Cloud geholt); HA holt es über ``/api/ha/v1/fahrzeugbild`` und hält es im Speicher.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import PanoptesFehler
from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity

# Panoptes holt das Bild höchstens einmal am Tag; öfter fragen bringt nichts.
BILD_NEU_HOLEN = timedelta(hours=24)


# Panoptes 0.1.43.28 zeigt im Block auf diesen Pfad. Ältere Versionen melden ein Bild unter einem Fahrzeug-Pfad, den HA
# nach Regel A nie aufruft – dann gibt es kein Bild (sonst bliebe die Bild-Karte grau).
BILD_PFAD = "/api/ha/v1/fahrzeugbild"


def bild_gemeldet(coordinator: PanoptesCoordinator) -> bool:
    block = coordinator.data.block("byd_cloud") if coordinator.data else None
    return bool(block and block.get("fahrzeugBild") == BILD_PFAD)


async def async_setup_entry(
    hass: HomeAssistant, entry: PanoptesConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if not isinstance(coordinator, PanoptesCoordinator):
        return  # Webhook-Weg: HA kann das Auto nicht abfragen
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
