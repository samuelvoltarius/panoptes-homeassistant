"""Steuerung nach Vertrag Teil E (siehe steuerung.py)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import PanoptesConfigEntry
from .steuerung import steuerung_anlegen


async def async_setup_entry(
    hass: HomeAssistant, entry: PanoptesConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    steuerung_anlegen(entry, async_add_entities, "climate")
