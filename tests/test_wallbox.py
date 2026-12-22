"""Wallbox-Einrichtung aus Panoptes übernehmen (Vertrag wallbox-einrichtung/1, ab Panoptes 0.1.43.41).

Gegen das nachgebaute Panoptes: Nie still überschreiben, und den Tuya-Schlüssel nimmt HA nicht an (0.5.1) – er steht
weder in den gespeicherten Daten noch in Zuständen, Attributen, Logs oder der Diagnose.
"""

from __future__ import annotations

import copy
import json
import logging

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.panoptes.const import CONF_MODUS, CONF_WALLBOX, MODUS_WEBHOOK
from custom_components.panoptes.diagnostics import async_get_config_entry_diagnostics
from custom_components.panoptes.wallbox import (
    WallboxNichtUebernehmbar,
    gleich,
    vorschlag,
)

from .conftest import WALLBOX_GERAET, WALLBOX_MODELLE, WALLBOX_SCHLUESSEL, FakePanoptes, einrichten

SENSOR = "sensor.dolphin_surf_wallbox_garage"


# ---------------------------------------------------------------------------------------------- rein, ohne HA
def _antwort(**anders) -> dict:
    g = dict(WALLBOX_GERAET, localKeyGesetzt=True, localKey=WALLBOX_SCHLUESSEL)
    o = {
        "ok": True, "vertrag": "wallbox-einrichtung/1", "quelle": "tuya", "eingerichtet": True,
        "schluesselGeteilt": True, "tuya": {"zugang": "lan", "geraete": [g]},
        "modelle": {"tuyaSha256": "abc"},
    }
    o.update(anders)
    return o


@pytest.mark.parametrize("geteilt", [True, False])
def test_vorschlag_nie_mit_schluessel(geteilt: bool) -> None:
    antwort = _antwort(schluesselGeteilt=geteilt)
    if not geteilt:
        del antwort["tuya"]["geraete"][0]["localKey"]
    v = vorschlag(antwort, WALLBOX_MODELLE)
    assert len(v.geraete) == 1
    g = v.geraete[0]
    assert "localKey" not in g
    assert g["modellName"] == "Tuya-Ladegerät (Standardkategorie qccdz)"
    assert g["dp"]["schalter"] == {"dp": "18", "code": "switch"}
    assert v.tuya_sha256 == "abc"
    assert v.uebersprungen == 0


def test_eigene_zuordnung_vor_modellliste_und_ohne_liste() -> None:
    eigene = {"schalter": {"dp": "1"}}
    antwort = _antwort()
    antwort["tuya"]["geraete"][0]["zuordnung"] = eigene
    assert vorschlag(antwort, WALLBOX_MODELLE).geraete[0]["dp"] == eigene
    ohne = vorschlag(_antwort(), None)
    assert ohne.geraete[0]["dp"] is None
    assert ohne.ohne_zuordnung == ["Garage"]


@pytest.mark.parametrize(
    ("anders", "grund"),
    [
        ({"eingerichtet": False, "quelle": None}, "wallbox_nicht_eingerichtet"),
        ({"quelle": "evcc", "tuya": None}, "wallbox_nichts_zu_uebernehmen"),
        ({"quelle": "ha", "tuya": None}, "wallbox_nichts_zu_uebernehmen"),
        ({"vertrag": "wallbox-einrichtung/2"}, "wallbox_vertrag"),
    ],
)
def test_vorschlag_nicht_uebernehmbar(anders: dict, grund: str) -> None:
    with pytest.raises(WallboxNichtUebernehmbar) as err:
        vorschlag(_antwort(**anders), WALLBOX_MODELLE)
    assert err.value.grund == grund


def test_ohne_hinterlegten_schluessel() -> None:
    """Im Auto liegt (noch) kein Schlüssel: für HA kein Hindernis, es braucht ihn nicht."""
    antwort = _antwort()
    del antwort["tuya"]["geraete"][0]["localKey"]
    antwort["tuya"]["geraete"][0]["localKeyGesetzt"] = False
    assert len(vorschlag(antwort, WALLBOX_MODELLE).geraete) == 1


@pytest.mark.parametrize(
    ("feld", "wert"),
    [("ip", "8.8.8.8"), ("ip", None), ("ip", "127.0.0.1"), ("geraeteId", "x!"), ("version", "9.9"), ("version", "3.1")],
)
def test_unbrauchbare_geraete_werden_uebersprungen(feld: str, wert) -> None:
    antwort = _antwort()
    zweites = dict(antwort["tuya"]["geraete"][0], schluessel="carport", titel="Carport", **{feld: wert})
    antwort["tuya"]["geraete"].append(zweites)
    v = vorschlag(antwort, WALLBOX_MODELLE)
    assert [g["titel"] for g in v.geraete] == ["Garage"]
    assert v.uebersprungen == 1
    # Nur unbrauchbare Geräte → ehrlich „unvollständig“, nichts übernommen.
    antwort["tuya"]["geraete"] = [zweites]
    with pytest.raises(WallboxNichtUebernehmbar) as err:
        vorschlag(antwort, WALLBOX_MODELLE)
    assert err.value.grund == "wallbox_daten_unvollstaendig"


def test_hoechstens_vier_geraete_und_vergleich() -> None:
    antwort = _antwort()
    basis = antwort["tuya"]["geraete"][0]
    antwort["tuya"]["geraete"] = [dict(basis, schluessel=f"w{i}") for i in range(6)]
    v = vorschlag(antwort, WALLBOX_MODELLE)
    assert len(v.geraete) == 4 and v.uebersprungen == 2
    daten = v.als_daten("2026-12-10T00:00:00+00:00")
    assert gleich(daten, v)
    anders = copy.deepcopy(daten)
    anders["geraete"][0]["ip"] = "192.168.1.31"
    assert not gleich(anders, v)
    assert not gleich(None, v)


# ---------------------------------------------------------------------------------------------- mit HA
async def _wallbox_flow(hass: HomeAssistant, eintrag) -> dict:
    ergebnis = await hass.config_entries.options.async_init(eintrag.entry_id)
    assert ergebnis["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(ergebnis["flow_id"], {"next_step_id": "wallbox"})


def _kein_schluessel_sichtbar(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    for zustand in hass.states.async_all():
        assert WALLBOX_SCHLUESSEL not in json.dumps(zustand.as_dict(), default=str)
        assert WALLBOX_GERAET["geraeteId"] not in json.dumps(zustand.as_dict(), default=str)
    assert WALLBOX_SCHLUESSEL not in caplog.text


@pytest.mark.parametrize("geteilt", [True, False])
async def test_uebernehmen(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag, caplog: pytest.LogCaptureFixture, geteilt: bool
) -> None:
    caplog.set_level(logging.DEBUG)
    panoptes.wallbox_teilen = geteilt
    await einrichten(hass, eintrag)
    ergebnis = await _wallbox_flow(hass, eintrag)
    # Erst zeigen und bestätigen lassen – im Dialog nur Titel und Modell, nie Schlüssel, Geräte-ID oder Adresse.
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "wallbox"
    platzhalter = json.dumps(ergebnis["description_placeholders"])
    assert "Garage" in platzhalter and "qccdz" in platzhalter
    for geheim in (WALLBOX_SCHLUESSEL, WALLBOX_GERAET["geraeteId"], WALLBOX_GERAET["ip"]):
        assert geheim not in platzhalter
    assert CONF_WALLBOX not in eintrag.data  # vor der Bestätigung nichts gespeichert

    ergebnis = await hass.config_entries.options.async_configure(ergebnis["flow_id"], {})
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    gespeichert = eintrag.data[CONF_WALLBOX]
    g = gespeichert["geraete"][0]
    assert WALLBOX_SCHLUESSEL not in json.dumps(dict(eintrag.data))
    assert g["geraeteId"] == WALLBOX_GERAET["geraeteId"] and g["ip"] == "192.168.1.30" and g["version"] == "3.3"
    assert g["dp"]["strom"]["max"] == 16
    assert eintrag.options == {"position": False, "einstellungen": True}  # Optionen unverändert

    zustand = hass.states.get(SENSOR)
    assert zustand is not None
    assert zustand.state == "Tuya-Ladegerät (Standardkategorie qccdz)"
    assert zustand.attributes["modell"] == "qccdz-standard"
    assert zustand.attributes["zuordnung_bekannt"] is True
    _kein_schluessel_sichtbar(hass, caplog)

    diagnose = json.dumps(await async_get_config_entry_diagnostics(hass, eintrag))
    for geheim in (WALLBOX_SCHLUESSEL, WALLBOX_GERAET["geraeteId"], WALLBOX_GERAET["ip"]):
        assert geheim not in diagnose
    assert "qccdz-standard" in diagnose

    # Zweiter Durchlauf mit gleicher Einrichtung: nichts zu tun.
    ergebnis = await _wallbox_flow(hass, eintrag)
    assert ergebnis["type"] is FlowResultType.ABORT
    assert ergebnis["reason"] == "wallbox_unveraendert"
    # Den Schalter im Auto fasst HA nie an (VERBOTENE_PRAEFIXE prüft das zusätzlich).
    assert not any(a[0] == "POST" and a[1].startswith("/api/wallbox") for a in panoptes.aufrufe)
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_nie_still_ueberschreiben(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.wallbox_teilen = True
    eintrag.add_to_hass(hass)
    alt = vorschlag(_antwort(), WALLBOX_MODELLE).als_daten("2026-12-01T00:00:00+00:00")
    alt["geraete"][0]["ip"] = "192.168.1.99"
    hass.config_entries.async_update_entry(eintrag, data={**eintrag.data, CONF_WALLBOX: alt})
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()

    ergebnis = await _wallbox_flow(hass, eintrag)
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "wallbox_ersetzen"
    # Ohne Haken bleibt alles, wie es war.
    ergebnis = await hass.config_entries.options.async_configure(ergebnis["flow_id"], {"ersetzen": False})
    assert ergebnis["errors"] == {"ersetzen": "wallbox_ersetzen_bestaetigen"}
    assert eintrag.data[CONF_WALLBOX]["geraete"][0]["ip"] == "192.168.1.99"

    ergebnis = await hass.config_entries.options.async_configure(ergebnis["flow_id"], {"ersetzen": True})
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert eintrag.data[CONF_WALLBOX]["geraete"][0]["ip"] == "192.168.1.30"
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_entfernen(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    """Meldet das Auto keine Wallbox mehr, bleibt das Übernommene stehen; löschen geht nur über „entfernen“."""
    panoptes.wallbox_quelle, panoptes.wallbox_geraete = None, []
    eintrag.add_to_hass(hass)
    alt = vorschlag(_antwort(), WALLBOX_MODELLE).als_daten("2026-12-01T00:00:00+00:00")
    hass.config_entries.async_update_entry(eintrag, data={**eintrag.data, CONF_WALLBOX: alt})
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR) is not None

    ergebnis = await _wallbox_flow(hass, eintrag)
    assert ergebnis["reason"] == "wallbox_nicht_eingerichtet"
    assert eintrag.data[CONF_WALLBOX] == alt

    ergebnis = await hass.config_entries.options.async_init(eintrag.entry_id)
    assert "wallbox_entfernen" in ergebnis["menu_options"]
    ergebnis = await hass.config_entries.options.async_configure(ergebnis["flow_id"], {"next_step_id": "wallbox_entfernen"})
    assert ergebnis["step_id"] == "wallbox_entfernen"
    ergebnis = await hass.config_entries.options.async_configure(ergebnis["flow_id"], {})
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert CONF_WALLBOX not in eintrag.data
    assert hass.states.get(SENSOR) is None
    await hass.config_entries.async_unload(eintrag.entry_id)


@pytest.mark.parametrize(
    ("einstellen", "grund"),
    [
        ({"mit_wallbox": False}, "wallbox_panoptes_zu_alt"),
        ({"kopplung_art": "handy"}, "wallbox_nicht_erlaubt"),
        ({"wallbox_quelle": None, "wallbox_geraete": []}, "wallbox_nicht_eingerichtet"),
        ({"wallbox_quelle": "evcc", "wallbox_geraete": []}, "wallbox_nichts_zu_uebernehmen"),
    ],
)
async def test_ehrliche_meldungen(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag, einstellen: dict, grund: str
) -> None:
    panoptes.wallbox_teilen = True
    for name, wert in einstellen.items():
        setattr(panoptes, name, wert)
    await einrichten(hass, eintrag)
    ergebnis = await _wallbox_flow(hass, eintrag)
    assert ergebnis["type"] is FlowResultType.ABORT
    assert ergebnis["reason"] == grund
    assert CONF_WALLBOX not in eintrag.data
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_auto_nicht_erreichbar(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    await einrichten(hass, eintrag)
    hass.config_entries.async_update_entry(eintrag, data={**eintrag.data, "url": "http://127.0.0.1:9"})
    ergebnis = await _wallbox_flow(hass, eintrag)
    assert ergebnis["reason"] == "nicht_erreichbar"
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_webhook_weg_ohne_wallbox_menue(hass: HomeAssistant) -> None:
    """Über das Internet gibt es keine Auto-API: Die Optionen bleiben das bisherige Formular."""
    eintrag = MockConfigEntry(domain="panoptes", data={CONF_MODUS: MODUS_WEBHOOK}, options={})
    eintrag.add_to_hass(hass)
    ergebnis = await hass.config_entries.options.async_init(eintrag.entry_id)
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "einstellungen"


# ---------------------------------------------------------------------------------------------- Migration 0.5.0 → 0.5.1
async def test_migration_loescht_gespeicherten_schluessel(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag, caplog: pytest.LogCaptureFixture
) -> None:
    """Eintrag aus 0.5.0 mit localKey: Schlüssel weg, alles andere bleibt, Sensor läuft weiter, keine Neueinrichtung."""
    caplog.set_level(logging.DEBUG)
    alt = vorschlag(_antwort(), WALLBOX_MODELLE).als_daten("2026-12-10T00:00:00+00:00")
    mit_schluessel = copy.deepcopy(alt)
    mit_schluessel["geraete"][0]["localKey"] = WALLBOX_SCHLUESSEL
    eintrag.add_to_hass(hass)
    vorher = {**eintrag.data, CONF_WALLBOX: mit_schluessel}
    hass.config_entries.async_update_entry(eintrag, data=vorher)
    assert (eintrag.version, eintrag.minor_version) == (1, 1)

    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
    assert (eintrag.version, eintrag.minor_version) == (1, 2)
    assert dict(eintrag.data) == {**vorher, CONF_WALLBOX: alt}
    assert hass.states.get(SENSOR).state == "Tuya-Ladegerät (Standardkategorie qccdz)"
    assert not hass.config_entries.flow.async_progress()
    assert WALLBOX_SCHLUESSEL not in caplog.text

    # Ein neuer Abgleich mit dem Auto sieht dieselbe Einrichtung, nichts zu ersetzen.
    ergebnis = await _wallbox_flow(hass, eintrag)
    assert ergebnis["reason"] == "wallbox_unveraendert"
    await hass.config_entries.async_unload(eintrag.entry_id)


@pytest.mark.parametrize("wallbox", [None, {}, {"geraete": None}, {"geraete": ["kaputt", {"titel": "x"}]}])
async def test_migration_ohne_oder_mit_kaputter_wallbox(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag, wallbox
) -> None:
    eintrag.add_to_hass(hass)
    if wallbox is not None:
        hass.config_entries.async_update_entry(eintrag, data={**eintrag.data, CONF_WALLBOX: wallbox})
    vorher = copy.deepcopy(dict(eintrag.data))
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
    assert eintrag.minor_version == 2
    assert dict(eintrag.data) == vorher
    await hass.config_entries.async_unload(eintrag.entry_id)
