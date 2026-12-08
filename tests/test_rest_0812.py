"""Rundgang 08.12.2026, Restpunkte für 0.4.3: U-15 Alltagswerte, „–“/„unbekannt“ statt „nicht verfügbar“."""

from __future__ import annotations

import pytest

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.panoptes.auswahl import ALLTAG, feld_aus_registry, geregelt, standard_an
from custom_components.panoptes.const import DOMAIN

from .conftest import AUTO_ID, FakePanoptes, einrichten


def _id(hass: HomeAssistant, plattform: str, schluessel: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(plattform, DOMAIN, f"{AUTO_ID}_{schluessel}")


def test_alltag_rund_25() -> None:
    assert 20 <= len(ALLTAG) <= 30
    assert all(geregelt(s) for s in ALLTAG)
    # Position, Ereignisse, Bild, Diagnose bleiben bei ihrer eigenen Regel
    for s in ("position", "ereignis_fahrt", "fahrzeugbild", "push", "app_version", "klima_vorheizen"):
        assert not geregelt(s)
    # Einstellungen des Auto-Bildschirms nie ab Werk an
    assert not standard_an("e_anzeige.darstellung")
    assert not standard_an("e_camping.nachtNachSekunden")


def test_feld_aus_registry() -> None:
    class E:
        unique_id = "a_t_x_t_charging_eta_minutes"
        original_device_class = "duration"
        unit_of_measurement = "min"
        original_icon = None
        original_name = "Charging ETA (min)"
        capabilities = {"state_class": "measurement"}

    feld = feld_aus_registry(E(), "a_t_x", "sensor")
    assert feld["key"] == "charging_eta_minutes"
    assert (feld["deviceClass"], feld["einheit"], feld["stateClass"]) == ("duration", "min", "measurement")
    assert feld_aus_registry(E(), "anderes", "sensor") is None


@pytest.mark.alltag
async def test_ab_werk_nur_alltagswerte(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    await einrichten(hass, eintrag)
    reg = er.async_get(hass)
    an = {"sensor": ["t_soc", "t_ev_range_km", "t_volt_12v", "waechter", "gesundheit", "f1", "d_ladekosten_monat"],
          "binary_sensor": ["t_is_charging"], "switch": ["waechter_schalter"]}
    aus = {"sensor": ["d_geladen_monat", "d_clips_gesamt"], "binary_sensor": ["t_is_parked"],
           "switch": ["e_planner.band"], "number": ["e_planner.reserve"]}
    for plattform, liste in an.items():
        for s in liste:
            eid = _id(hass, plattform, s)
            assert eid, s
            assert reg.async_get(eid).disabled_by is None, s
    for plattform, liste in aus.items():
        for s in liste:
            eid = _id(hass, plattform, s)
            assert eid, s
            assert reg.async_get(eid).disabled_by is er.RegistryEntryDisabler.INTEGRATION, s
    # Diagnose/Position unverändert: Live-Verbindung an
    assert reg.async_get(_id(hass, "binary_sensor", "push")).disabled_by is None
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_fehlender_wert_unbekannt_statt_nicht_verfuegbar(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag
) -> None:
    panoptes.zustand["felder"].append({"key": "camping_phase", "titel": "Camping phase", "typ": "sensor"})
    panoptes.zustand["telemetrie"]["camping_phase"] = "aus"
    await einrichten(hass, eintrag)
    assert hass.states.get(_id(hass, "sensor", "t_camping_phase")).state == "aus"
    # Panoptes meldet die Werte gerade nicht (z. B. nur beim Laden)
    for k in ("soc", "camping_phase", "is_parked"):
        panoptes.zustand["telemetrie"].pop(k)
    await eintrag.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_id(hass, "sensor", "t_soc")).state == STATE_UNKNOWN          # Zahl: unbekannt
    assert hass.states.get(_id(hass, "sensor", "t_camping_phase")).state == "–"          # Text: Strich
    assert hass.states.get(_id(hass, "binary_sensor", "t_is_parked")).state == STATE_UNKNOWN
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_verwaiste_entitaet_wird_wieder_angelegt(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag
) -> None:
    """Felder, die Panoptes nur beim Laden meldet: nach HA-Neustart nicht mehr „nicht verfügbar“ mit Rest-Namen."""
    eintrag.add_to_hass(hass)
    reg = er.async_get(hass)
    reg.async_get_or_create(
        "sensor", DOMAIN, f"{AUTO_ID}_t_charging_eta_minutes", config_entry=eintrag,
        original_device_class="duration", unit_of_measurement="min", original_name="Charging ETA (min)",
        capabilities={"state_class": "measurement"},
    )
    reg.async_get_or_create(
        "binary_sensor", DOMAIN, f"{AUTO_ID}_t_is_dcfc", config_entry=eintrag, original_name="DC Fast Charging",
    )
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
    sensor = hass.states.get(_id(hass, "sensor", "t_charging_eta_minutes"))
    assert sensor.state == STATE_UNKNOWN
    assert sensor.state != STATE_UNAVAILABLE
    assert not sensor.attributes.get("restored")
    assert sensor.attributes.get("unit_of_measurement") == "min"
    dc = hass.states.get(_id(hass, "binary_sensor", "t_is_dcfc"))
    assert dc.state == STATE_UNKNOWN and not dc.attributes.get("restored")
    # Name kommt aus der Übersetzung, nicht aus dem gespeicherten englischen Rest
    assert reg.async_get(_id(hass, "sensor", "t_charging_eta_minutes")).translation_key == "t_charging_eta_minutes"

    # Kommt das Feld wieder (Laden), zeigt dieselbe Entität den Wert
    panoptes.zustand["felder"].append(
        {"key": "charging_eta_minutes", "titel": "Charging ETA (min)", "typ": "sensor", "deviceClass": "duration",
         "stateClass": "measurement", "einheit": "min"})
    panoptes.zustand["telemetrie"]["charging_eta_minutes"] = 42
    await eintrag.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_id(hass, "sensor", "t_charging_eta_minutes")).state == "42"
    assert len([e for e in er.async_entries_for_config_entry(reg, eintrag.entry_id)
                if e.unique_id == f"{AUTO_ID}_t_charging_eta_minutes"]) == 1
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_dienst_auf_alltag_beschraenken(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    """Bestehende Installation (alles an, wie bis 0.4.2): per Dienst auf die Alltagswerte, und zurück."""
    await einrichten(hass, eintrag)
    reg = er.async_get(hass)
    soc, geparkt, band = _id(hass, "sensor", "t_soc"), _id(hass, "binary_sensor", "t_is_parked"), \
        _id(hass, "switch", "e_planner.band")
    reserve = _id(hass, "number", "e_planner.reserve")
    reg.async_update_entity(reserve, disabled_by=er.RegistryEntryDisabler.USER)  # von Hand aus
    antwort = await hass.services.async_call(
        DOMAIN, "auf_alltag_beschraenken", {"config_entry_id": eintrag.entry_id}, blocking=True, return_response=True
    )
    await hass.async_block_till_done()
    assert antwort["ausgeschaltet"] >= 2
    assert reg.async_get(soc).disabled_by is None
    assert reg.async_get(geparkt).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert reg.async_get(band).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert reg.async_get(reserve).disabled_by is er.RegistryEntryDisabler.USER
    # Diagnose bleibt
    assert reg.async_get(_id(hass, "binary_sensor", "push")).disabled_by is None

    antwort = await hass.services.async_call(
        DOMAIN, "auf_alltag_beschraenken", {"config_entry_id": eintrag.entry_id, "rueckgaengig": True},
        blocking=True, return_response=True,
    )
    await hass.async_block_till_done()
    assert antwort["eingeschaltet"] >= 2
    assert reg.async_get(geparkt).disabled_by is None
    assert reg.async_get(band).disabled_by is None
    assert reg.async_get(reserve).disabled_by is er.RegistryEntryDisabler.USER   # von Hand aus bleibt aus
    await hass.config_entries.async_unload(eintrag.entry_id)
