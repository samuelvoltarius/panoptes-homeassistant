"""Position (device_tracker): „unbekannt“ statt „nicht verfügbar“, wenn Panoptes antwortet, aber ohne Position.

Wie U-15 (0.4.3): Nicht verfügbar nur, wenn Panoptes nicht antwortet. Nie eine Position erfinden.
"""

from __future__ import annotations

import pytest

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .conftest import FakePanoptes

TRACKER = "device_tracker.dolphin_surf_position"


async def _mit_position(hass: HomeAssistant, eintrag) -> None:
    eintrag.add_to_hass(hass)
    hass.config_entries.async_update_entry(eintrag, options={"position": True, "einstellungen": False})
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()


async def test_mit_position(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    await _mit_position(hass, eintrag)
    zustand = hass.states.get(TRACKER)
    assert zustand.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    assert zustand.attributes["latitude"] == 48.2
    assert zustand.attributes["gps_accuracy"] == 8
    assert "grund" not in zustand.attributes
    await hass.config_entries.async_unload(eintrag.entry_id)


@pytest.mark.parametrize(
    "antwort",
    [
        None,  # Panoptes teilt nicht / kein Fix (heutiges Verhalten bis 0.1.43.41)
        {"lat": 48.2, "lon": None},  # halbe Position
        {"lat": "48.2", "lon": "16.37"},  # Text statt Zahl
        {"lat": True, "lon": False},
        {"lat": 123.0, "lon": 16.37},  # außerhalb des Wertebereichs
    ],
)
async def test_ohne_gueltige_position_unbekannt(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag, antwort
) -> None:
    panoptes.position_antwort = antwort
    await _mit_position(hass, eintrag)
    zustand = hass.states.get(TRACKER)
    assert zustand.state == STATE_UNKNOWN
    assert "latitude" not in zustand.attributes
    assert "longitude" not in zustand.attributes
    assert "grund" not in zustand.attributes
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_grund_von_panoptes_als_attribut(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.position_antwort = {"grund": "kein_fix"}
    await _mit_position(hass, eintrag)
    zustand = hass.states.get(TRACKER)
    assert zustand.state == STATE_UNKNOWN
    assert zustand.attributes["grund"] == "kein_fix"
    assert "latitude" not in zustand.attributes
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_grund_nie_neben_koordinaten(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.position_antwort = {"lat": 48.2, "lon": 16.37, "grund": "alt"}
    await _mit_position(hass, eintrag)
    zustand = hass.states.get(TRACKER)
    assert zustand.attributes["latitude"] == 48.2
    assert "grund" not in zustand.attributes
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_panoptes_weg_nicht_verfuegbar_und_zurueck(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag
) -> None:
    await _mit_position(hass, eintrag)
    c = eintrag.runtime_data
    hass.config_entries.async_update_entry(eintrag, data={**eintrag.data, "url": "http://127.0.0.1:9"})
    c.api.url = "http://127.0.0.1:9"
    await c.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(TRACKER).state == STATE_UNAVAILABLE

    # Wieder erreichbar, aber ohne Position → unbekannt, nicht die alte Position und nicht „nicht verfügbar“.
    panoptes.position_antwort = None
    c.api.url = panoptes.url
    await c.async_refresh()
    await hass.async_block_till_done()
    zustand = hass.states.get(TRACKER)
    assert zustand.state == STATE_UNKNOWN
    assert "latitude" not in zustand.attributes
    await hass.config_entries.async_unload(eintrag.entry_id)
