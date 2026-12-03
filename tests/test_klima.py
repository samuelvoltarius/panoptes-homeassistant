"""Panoptes 0.1.43.28 (Alfred 03.12.2026): „Vorheizen + Entfrosten“ aus HA, nur mit Recht klima."""

from __future__ import annotations

import pytest

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.panoptes.api import PanoptesGesperrt
from custom_components.panoptes.coordinator import pruefe_aktion

from .conftest import AUTO_ID, FakePanoptes, einrichten


def _id(hass: HomeAssistant, schluessel: str) -> str | None:
    return er.async_get(hass).async_get_entity_id("button", "panoptes", f"{AUTO_ID}_{schluessel}")


async def _druecken(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)


async def test_ohne_recht_keine_knoepfe(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    await einrichten(hass, eintrag)
    assert _id(hass, "vorheizen_entfrosten") is None
    assert _id(hass, "vorheizen_entfrosten_aus") is None
    assert not any(a[2] and a[2].get("aktion", "").startswith("preheat") for a in panoptes.aufrufe if a[1] == "/api/ha/v1/aktion")
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_mit_recht_starten_und_stoppen(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.zustand["rechte"] = ["klima"]
    await einrichten(hass, eintrag)
    an, aus = _id(hass, "vorheizen_entfrosten"), _id(hass, "vorheizen_entfrosten_aus")
    assert an and aus
    await _druecken(hass, an)
    await _druecken(hass, aus)
    gesendet = [a[2]["aktion"] for a in panoptes.aufrufe if a[1] == "/api/ha/v1/aktion"]
    assert gesendet == ["preheat_defrost", "preheat_defrost_off"]
    # nur die Aktion, keine Werte aus HA (Temperatur und Dauer bestimmt Panoptes wie beim Knopf im Auto)
    assert [a[2] for a in panoptes.aufrufe if a[1] == "/api/ha/v1/aktion"][0] == {"aktion": "preheat_defrost"}
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_recht_entzogen_knopf_nicht_verfuegbar(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.zustand["rechte"] = ["klima"]
    await einrichten(hass, eintrag)
    an = _id(hass, "vorheizen_entfrosten")
    panoptes.zustand["rechte"] = []
    await eintrag.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(an).state == STATE_UNAVAILABLE
    await _druecken(hass, an)  # HA ruft nicht verfügbare Knöpfe gar nicht auf
    assert not any(a[1] == "/api/ha/v1/aktion" for a in panoptes.aufrufe)
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_server_lehnt_ab(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    """Meldet der Zustand das Recht noch, Panoptes lehnt aber ab: Fehler in HA, kein stiller Erfolg."""
    panoptes.zustand["rechte"] = ["klima"]
    await einrichten(hass, eintrag)
    an = _id(hass, "vorheizen_entfrosten")
    panoptes.zustand["rechte"] = []  # Server prüft selbst, HA hat noch den alten Stand
    with pytest.raises(HomeAssistantError):
        await _druecken(hass, an)
    await hass.config_entries.async_unload(eintrag.entry_id)


def test_nur_diese_zwei_klimaaktionen() -> None:
    pruefe_aktion("preheat_defrost")
    pruefe_aktion("preheat_defrost_off")
    for x in ("klima_an", "klima_aus", "climate", "power_off", "aufsperren", "fenster"):
        with pytest.raises(PanoptesGesperrt):
            pruefe_aktion(x)
