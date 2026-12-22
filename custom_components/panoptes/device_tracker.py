"""Position nur, wenn sie in Panoptes UND in den HA-Optionen eingeschaltet ist."""

from __future__ import annotations

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PanoptesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    if coordinator.position_an:
        async_add_entities([PanoptesPosition(coordinator)])


class PanoptesPosition(PanoptesEntity, TrackerEntity):
    _attr_translation_key = "position"
    _attr_source_type = SourceType.GPS

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "position")

    def _position(self) -> dict:
        pos = self.coordinator.data.zustand.get("position")
        return pos if isinstance(pos, dict) else {}

    def _koordinaten(self) -> tuple[float, float] | None:
        """Nur ein vollständiges, gültiges Paar. Fehlt ein Teil, gibt es keine Position – nie eine erfundene."""
        pos = self._position()
        lat, lon = pos.get("lat"), pos.get("lon")
        for wert in (lat, lon):
            if not isinstance(wert, (int, float)) or isinstance(wert, bool):
                return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        return float(lat), float(lon)

    # Wie U-15 (0.4.3): Nicht verfügbar nur, wenn Panoptes nicht antwortet. Antwortet Panoptes ohne Position
    # (in Panoptes nicht geteilt, kein GPS-Fix, Telemetrie fehlt), ist der Zustand „unbekannt“.
    # „available“ kommt deshalb unverändert vom Coordinator.

    @property
    def latitude(self) -> float | None:
        paar = self._koordinaten()
        return paar[0] if paar else None

    @property
    def longitude(self) -> float | None:
        paar = self._koordinaten()
        return paar[1] if paar else None

    @property
    def location_accuracy(self) -> float:
        if self._koordinaten() is None:
            return 0
        return float(self._position().get("genauigkeitM") or 0)

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Liefert Panoptes einen Grund, steht er hier (``positionGrund`` neben der Position, ab 0.1.43.44; oder
        ``position: {"grund": …}``). Nie Koordinaten."""
        if self._koordinaten() is not None:
            return {}
        grund = self._position().get("grund") or self.coordinator.data.zustand.get("positionGrund")
        if isinstance(grund, str) and grund.strip():
            return {"grund": grund.strip()[:40]}
        return {}
