"""Binäre Telemetrie (lädt, geparkt …) + Push-Verbindung (Diagnose)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .auswahl import verwaiste_felder
from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity
from .namen import uebersetzungs_schluessel
from .steuerung import steuerung_anlegen


def _klasse(text: Any) -> BinarySensorDeviceClass | None:
    try:
        return BinarySensorDeviceClass(str(text))
    except ValueError:
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PanoptesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    steuerung_anlegen(entry, async_add_entities, "binary_sensor")
    bekannt: set[str] = set()

    @callback
    def neue_felder(quelle: list[Any] | None = None) -> None:
        neu: list[BinarySensorEntity] = []
        for feld in (coordinator.data.zustand.get("felder") or []) if quelle is None else quelle:
            if not isinstance(feld, dict) or feld.get("typ") != "binary":
                continue
            key = str(feld.get("key") or "")
            if key and key not in bekannt:
                bekannt.add(key)
                neu.append(TelemetrieBinaer(coordinator, feld))
        if neu:
            async_add_entities(neu)

    async_add_entities([PushVerbindung(coordinator)])
    neue_felder()
    neue_felder(verwaiste_felder(hass, entry, "binary_sensor", "binary"))  # U-15, siehe sensor.py
    entry.async_on_unload(coordinator.async_add_listener(neue_felder))


class TelemetrieBinaer(PanoptesEntity, BinarySensorEntity):
    def __init__(self, coordinator: PanoptesCoordinator, feld: dict[str, Any]) -> None:
        self._key = str(feld["key"])
        super().__init__(coordinator, f"t_{self._key}")
        # U-15: bekannte Werte deutsch/englisch über die Übersetzung, sonst der Titel aus Panoptes
        schluessel = uebersetzungs_schluessel(self._key)
        if schluessel:
            self._attr_translation_key = schluessel
        else:
            self._attr_name = str(feld.get("titel") or self._key)
        self._attr_device_class = _klasse(feld.get("deviceClass"))
        self._attr_icon = feld.get("icon") or None

    # U-15: fehlt der Wert gerade, „Unbekannt“ statt „Nicht verfügbar“ (Ja/Nein kann HA nicht als „–“ zeigen)

    @property
    def is_on(self) -> bool | None:
        wert = self.coordinator.data.telemetrie.get(self._key)
        if wert is None:
            return None
        if isinstance(wert, str):
            return wert.lower() in ("1", "true", "on", "an", "ja")
        return bool(wert)


class PushVerbindung(PanoptesEntity, BinarySensorEntity):
    """Direkt: läuft Push (SSE)? Webhook: hat sich das Auto in den letzten Minuten gemeldet?"""

    _attr_translation_key = "push"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "push")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.verbunden
