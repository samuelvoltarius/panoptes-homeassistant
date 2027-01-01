"""Kamera „Live-Bild“. Ab Werk ausgeschaltet und ohne Start nur ein Platzhalter.

Dashboards, Karten und der Medienbrowser fragen Kamera-Entitäten laufend ab. Diese hier antwortet immer aus dem Speicher
von HA; ans Auto geht nur etwas, wenn jemand den Schalter „Live-Bild“ einschaltet (switch.py, live.py).
"""

from __future__ import annotations

from homeassistant.components.camera import Camera
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity
from .live import grund_schluessel, platzhalter


async def async_setup_entry(
    hass: HomeAssistant, entry: PanoptesConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if isinstance(entry.runtime_data, PanoptesCoordinator):
        async_add_entities([LiveBild(entry.runtime_data)])


class LiveBild(PanoptesEntity, Camera):
    _attr_translation_key = "live_bild"
    _attr_icon = "mdi:cctv"
    _attr_entity_registry_enabled_default = False
    _attr_frame_interval = 0.25  # Panoptes schickt fünf Bilder je Sekunde

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        PanoptesEntity.__init__(self, coordinator, "live_bild")
        Camera.__init__(self)
        self._live = coordinator.live

    @property
    def available(self) -> bool:
        return True  # der Platzhalter erklärt, was los ist

    @property
    def is_streaming(self) -> bool:
        return self._live.laeuft

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._live.hoeren(self.async_write_ha_state))

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        if (bild := self._live.abholen()) is not None:
            return bild
        if self._live.laeuft:
            name = "live_startet"
        elif self._live.grund:
            name = grund_schluessel(self._live.grund)
        else:
            name = "live_aus"
        return await self.hass.async_add_executor_job(platzhalter, name, self.hass.config.language)
