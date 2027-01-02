"""Vertrag Teil E bis G: Steuerung, Sonderausstattung, Ziele. Nur mit eigenem Recht, ab Werk aus, nie mehr behaupten als bekannt."""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.panoptes.api import PanoptesGesperrt
from custom_components.panoptes.const import STEUER_AKTIONEN, ZIELE_AKTIONEN
from custom_components.panoptes.diagnostics import async_get_config_entry_diagnostics
from custom_components.panoptes.steuerung import FENSTER, SteuerEntity
from custom_components.panoptes.ziele import ZielEntity

from .conftest import AUTO_ID, TREFFER, FakePanoptes, einrichten

ALLE_RECHTE = ["standheizung", "laden", "wallbox", "zusperren", "fenster", "service", "ziel", "ziele_verwalten"]


@pytest.fixture
async def person(hass: HomeAssistant) -> Context:
    """Ein echter HA-Benutzer als Auslöser; erfundene Kennungen lehnt HA selbst ab."""
    return Context(user_id=(await hass.auth.async_create_user("Test", group_ids=["system-admin"])).id)


@pytest.fixture
def an() -> Iterator[None]:
    """Wie ein Nutzer, der die neuen Entitäten in HA eingeschaltet hat."""
    with (
        patch.object(SteuerEntity, "_attr_entity_registry_enabled_default", True),
        patch.object(ZielEntity, "_attr_entity_registry_enabled_default", True),
    ):
        yield


def _neue(hass: HomeAssistant, eintrag) -> dict[str, er.RegistryEntry]:
    reg = er.async_get(hass)
    vorn = f"{AUTO_ID}_st_"
    return {
        e.unique_id.removeprefix(vorn): e
        for e in er.async_entries_for_config_entry(reg, eintrag.entry_id) if e.unique_id.startswith(vorn)
    }


def _posts(panoptes: FakePanoptes, pfad: str = "/api/ha/v1/steuerung") -> list[dict[str, Any]]:
    return [a[2] for a in panoptes.aufrufe if a[0] == "POST" and a[1] == pfad]


async def _ruf(hass, e: er.RegistryEntry, dienst: str, werte: dict | None = None, context: Context | None = None) -> None:
    await hass.services.async_call(
        e.domain, dienst, {"entity_id": e.entity_id, **(werte or {})}, blocking=True, context=context
    )


async def test_altkopplung_bekommt_nichts_neues(hass: HomeAssistant, panoptes: FakePanoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["klima", "geraete", "geraete_steuern", "kamera", "standbild", "live"]
    await einrichten(hass, eintrag)
    assert set(_neue(hass, eintrag)) == {"status"}
    assert hass.states.get(_neue(hass, eintrag)["status"].entity_id).state == "kein_recht"
    assert not [a for a in panoptes.aufrufe if a[1] in ("/api/ha/v1/steuerung", "/api/ziele/v1")]


async def test_ab_werk_ausgeschaltet(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.zustand["rechte"] = ALLE_RECHTE
    await einrichten(hass, eintrag)
    neue = _neue(hass, eintrag)
    assert len(neue) > 40
    an_ab_werk = {k for k, e in neue.items() if e.disabled_by is None}
    assert an_ab_werk == {"status"}


@pytest.mark.parametrize(
    ("recht", "da", "nicht"),
    [
        ("standheizung", "klima", "ladegrenze"),
        ("laden", "ladegrenze", "klima"),
        ("wallbox", "wallbox_start_evcc:1", "ladegrenze"),
        ("zusperren", "zusperren", "fenster_alle"),
        ("fenster", "fenster_alle", "zusperren"),
        ("service", "service_tage", "letzter_befehl"),
        ("ziel", "ziel_senden", "klima"),
    ],
)
async def test_jedes_recht_nur_seine_gruppe(hass, panoptes, eintrag, an, recht, da, nicht) -> None:
    panoptes.zustand["rechte"] = [recht]
    await einrichten(hass, eintrag)
    neue = _neue(hass, eintrag)
    assert da in neue
    assert nicht not in neue


async def test_kein_aufsperren_hupe_licht_kofferraum(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ALLE_RECHTE
    await einrichten(hass, eintrag)
    assert not [e for e in _neue(hass, eintrag).values() if e.domain in ("lock", "light", "siren")]
    verboten = ("aufsperren", "kofferraum", "hupe", "licht", "warnblink", "auto_finden", "heckklappe")
    assert not [k for k in _neue(hass, eintrag) if any(v in k for v in verboten)]
    api = eintrag.runtime_data.api
    for aktion in ("aufsperren", "kofferraum", "auto_finden", "licht", "warnblinker", "tiermodus", "route"):
        assert aktion not in STEUER_AKTIONEN
        with pytest.raises(PanoptesGesperrt):
            await api.steuern(aktion)
        with pytest.raises(PanoptesGesperrt):
            await api.ziele_aktion(aktion)
    assert "suche" not in ZIELE_AKTIONEN
    assert _posts(panoptes) == []


async def test_klima_stufe_gesendet_und_bestaetigt_getrennt(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["standheizung"]
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    await _ruf(hass, n["vorwahl_stufe"], "set_value", {"value": 12})
    await _ruf(hass, n["vorwahl_minuten"], "set_value", {"value": 20})
    assert _posts(panoptes) == [], "Vorwahl sendet nichts"
    await _ruf(hass, n["klima"], "set_hvac_mode", {"hvac_mode": "heat_cool"})
    assert _posts(panoptes) == [{"aktion": "klima_an", "stufe": 12, "minuten": 20}]
    assert hass.states.get(n["letzter_befehl"].entity_id).state == "gesendet"
    assert hass.states.get(n["klima"].entity_id).state == "off", "Zustand nur vom Auto"
    panoptes.steuer_antwort = (200, {"ok": True, "gesendet": True, "bestaetigt": True})
    await _ruf(hass, n["heizen_stoppen"], "press")
    assert hass.states.get(n["letzter_befehl"].entity_id).state == "bestaetigt"
    panoptes.steuer_antwort = (409, {"ok": False, "grund": "tiermodus_aktiv"})
    with pytest.raises(HomeAssistantError) as err:
        await _ruf(hass, n["sitzheizung_fahrer"], "select_option", {"option": "stufe_2"})
    assert err.value.translation_key == "steuern_tiermodus"
    assert hass.states.get(n["letzter_befehl"].entity_id).state == "abgelehnt"
    assert "komfort_etwas_neues" not in n
    assert hass.states.get(n["sitzheizung_beifahrer"].entity_id).state == STATE_UNKNOWN


async def test_ladeplan_und_grenze(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["laden"]
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    assert hass.states.get(n["abfahrtszeit_werktag"].entity_id).state == "07:00:00"
    assert hass.states.get(n["plan_modus"].entity_id).attributes["nur_probelauf"] is True
    await _ruf(hass, n["abfahrtszeit_werktag"], "set_value", {"time": "06:30:00"})
    await _ruf(hass, n["ladegrenze"], "set_value", {"value": 80})
    assert _posts(panoptes) == [
        {"aktion": "ladeplan", "einstellungen": {"abfahrt": {"werktag": {"zeit": "06:30"}}}},
        {"aktion": "ladegrenze", "prozent": 80},
    ]
    assert hass.states.get(n["ladegrenze"].entity_id).state == STATE_UNKNOWN, "nie ein Wert ohne Rückmeldung"


async def test_nicht_fuer_sprachassistenten(hass, panoptes, eintrag, an) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    panoptes.zustand["rechte"] = ALLE_RECHTE
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    for k in ("ladegrenze", "plan_ziel", "plan_modus", "sofort_laden", "abfahrtszeit_werktag", "fenster_alle", "fenster_vl", "zusperren"):
        for assistent in ("conversation", "cloud.alexa", "cloud.google_assistant"):
            assert async_should_expose(hass, assistent, n[k].entity_id) is False, k


async def test_fenster_oeffnen_nur_person(hass, panoptes, eintrag, an, person) -> None:
    panoptes.zustand["rechte"] = ["fenster"]
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    for e, dienst in ((n["fenster_alle"], "open_cover"), (n["fenster_spalt"], "press")):
        with pytest.raises(HomeAssistantError) as err:
            await _ruf(hass, e, dienst)
        assert err.value.translation_key == "steuern_nur_person"
    assert _posts(panoptes) == []
    await _ruf(hass, n["fenster_alle"], "close_cover")
    await _ruf(hass, n["fenster_vl"], "open_cover", context=person)
    assert _posts(panoptes) == [
        {"aktion": "fenster", "fenster": "alle", "ziel": "zu"},
        {"aktion": "fenster", "fenster": "vl", "ziel": "auf", "bestaetigt": True},
    ]
    assert {k for k in n if k.startswith("fenster_")} == {"fenster_alle", "fenster_spalt", *(f"fenster_{f}" for f in FENSTER)}


async def test_sonderausstattung_nur_bei_ja(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ALLE_RECHTE
    await einrichten(hass, eintrag)
    sonder = {"fenster_dach", "fenster_rollo", "hybrid_modus", "zielladung", "komfort_lenkrad", "komfort_auto_an"}
    assert not sonder & set(_neue(hass, eintrag))
    s = panoptes.steuerung
    s["ausstattung"].update(schiebedach="ja", sonnenrollo="ja", hybrid="ja", lenkradheizung="ja", klimaautomatik="ja")
    s["komfort"] += ["lenkrad", "auto_an", "auto_aus"]
    s["hybrid"] = {"modus": "ev", "zielladung": 30, "min": 15, "max": 70}
    c = eintrag.runtime_data
    c._steuerung_geladen = None  # noqa: SLF001
    await c.async_refresh()
    await hass.async_block_till_done()
    n = _neue(hass, eintrag)
    assert sonder <= set(n)
    assert hass.states.get(n["hybrid_modus"].entity_id).state == "ev"
    await _ruf(hass, n["zielladung"], "set_value", {"value": 40})
    await _ruf(hass, n["hybrid_modus"], "select_option", {"option": "hev"})
    await _ruf(hass, n["fenster_dach"], "close_cover")
    assert _posts(panoptes) == [
        {"aktion": "hybrid", "was": "zielladung", "prozent": 40}, {"aktion": "hybrid", "was": "hev"},
        {"aktion": "fenster", "fenster": "dach", "ziel": "zu"},
    ]
    s["ausstattung"]["schiebedach"] = "nein"
    c._steuerung_geladen = None  # noqa: SLF001
    await c.async_refresh()
    assert hass.states.get(n["fenster_dach"].entity_id).state == STATE_UNAVAILABLE


async def test_recht_entzogen_nicht_verfuegbar(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["standheizung", "ziel"]
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    panoptes.zustand["rechte"] = []
    await eintrag.runtime_data.async_refresh()
    for k in ("klima", "ziel_senden"):
        assert hass.states.get(n[k].entity_id).state == STATE_UNAVAILABLE


async def test_aeltere_panoptes_mit_hinweis(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ALLE_RECHTE
    panoptes.steuerung = panoptes.ziele = None
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    assert set(n) == {"status"}
    assert hass.states.get(n["status"].entity_id).state == "update_noetig"
    await eintrag.runtime_data.async_refresh()
    assert len([a for a in panoptes.aufrufe if a[1] == "/api/ha/v1/steuerung"]) == 1, "nicht bei jedem Abruf neu fragen"
    with pytest.raises(HomeAssistantError) as err:
        await _dienst(hass, eintrag, "ziel_senden", latitude=49.95, longitude=0.2, name="x")
    assert err.value.translation_key == "steuern_update"


# ---------------------------------------------------------------------------------------------- Ziele
async def _dienst(hass, eintrag, name: str, /, *, antwort: bool = False, context: Context | None = None, **werte: Any) -> Any:
    return await hass.services.async_call(
        "panoptes", name, {"config_entry_id": eintrag.entry_id, **werte}, blocking=True, return_response=antwort, context=context
    )


async def test_ziel_senden_alle_arten(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["ziel"]
    await einrichten(hass, eintrag)
    hass.states.async_set("zone.camping", "0", {"latitude": 49.1, "longitude": 0.5, "friendly_name": "Camping"})
    # alter Aufruf bleibt gültig
    r = await _dienst(hass, eintrag, "ziel_senden", antwort=True, name="x", latitude=49.95, longitude=0.2)
    assert r == {"gesendet": True, "bestaetigt": False, "status": "wird_berechnet"}
    await _dienst(
        hass, eintrag, "ziel_senden", favorit="hafen",
        zwischenstopps=[{"adresse": "Kai 1"}, {"zone": "zone.camping"}, {"latitude": 49, "longitude": 1}],
    )
    assert _posts(panoptes, "/api/ziele/v1") == [
        {"aktion": "senden", "ziel": {"lat": 49.95, "lon": 0.2, "name": "x"}, "zwischenziele": []},
        {"aktion": "senden", "ziel": {"ort_id": "o_2"},
         "zwischenziele": [{"adresse": "Kai 1"}, {"lat": 49.1, "lon": 0.5, "name": "Camping"}, {"lat": 49.0, "lon": 1.0}]},
    ]
    assert hass.states.get(_neue(hass, eintrag)["ziel_status"].entity_id).state == "angekommen"
    for falsch in ({}, {"adresse": "Kai 1", "favorit": "Hafen"}, {"latitude": 49}, {"adresse": "ab"},
                   {"favorit": "Hafen", "zwischenstopps": [{"adresse": "Kai"}] * 6}):
        with pytest.raises(vol.Invalid):
            await _dienst(hass, eintrag, "ziel_senden", **falsch)
    with pytest.raises(HomeAssistantError) as err:
        await _dienst(hass, eintrag, "ziel_senden", favorit="Unbekannt")
    assert err.value.translation_key == "ziel_ort_unbekannt"


async def test_mehrdeutige_adresse_gibt_treffer_zurueck(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["ziel"]
    panoptes.treffer = TREFFER
    await einrichten(hass, eintrag)
    r = await _dienst(hass, eintrag, "ziel_senden", antwort=True, adresse="Hafen")
    assert r["gesendet"] is False and r["grund"] == "mehrdeutig" and r["treffer"] == TREFFER
    n = _neue(hass, eintrag)
    await _ruf(hass, n["ziel_adresse"], "set_value", {"value": "Hafen"})
    with pytest.raises(HomeAssistantError) as err:
        await _ruf(hass, n["ziel_senden"], "press")
    assert err.value.translation_placeholders == {"treffer": "Hafen, Nord; Hafen, Süd"}
    panoptes.treffer = []
    with pytest.raises(HomeAssistantError) as err:
        await _dienst(hass, eintrag, "ziel_senden", adresse="Hafen")
    assert err.value.translation_key == "ziel_nicht_gefunden"


async def test_auswahl_adresse_knopf(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ["ziel"]
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    with pytest.raises(HomeAssistantError) as err:
        await _ruf(hass, n["ziel_senden"], "press")
    assert err.value.translation_key == "ziel_keine_wahl"
    await _ruf(hass, n["ziel_adresse"], "set_value", {"value": "Kai 1"})
    await _ruf(hass, n["ziel_favorit"], "select_option", {"option": "Hafen"})
    assert hass.states.get(n["ziel_adresse"].entity_id).state == "", "die letzte Wahl zählt"
    assert _posts(panoptes, "/api/ziele/v1") == [], "Auswählen sendet nichts"
    await _ruf(hass, n["ziel_senden"], "press")
    assert _posts(panoptes, "/api/ziele/v1") == [{"aktion": "senden", "ziel": {"ort_id": "o_2"}, "zwischenziele": []}]
    assert hass.states.get(n["ziel_favorit"].entity_id).state == STATE_UNKNOWN
    with pytest.raises(HomeAssistantError) as err:
        await _ruf(hass, n["navigation_beenden"], "press")
    assert err.value.translation_key == "ziel_keine_fuehrung"


async def test_speichern_loeschen_eigenes_recht(hass, panoptes, eintrag, an, person) -> None:
    panoptes.zustand["rechte"] = ["ziel"]
    await einrichten(hass, eintrag)
    with pytest.raises(HomeAssistantError) as err:
        await _dienst(hass, eintrag, "ziel_speichern", name="Kai", adresse="Kai 1")
    assert err.value.translation_key == "steuern_recht"
    panoptes.zustand["rechte"] = ["ziele_verwalten"]
    await eintrag.runtime_data.async_refresh()
    r = await _dienst(hass, eintrag, "ziel_speichern", antwort=True, name="Kai", adresse="Kai 1")
    assert r == {"bestaetigt": True, "id": "o_9", "name": "Kai"}
    vorher = len(_posts(panoptes, "/api/ziele/v1"))
    for bestaetigt, context in ((False, person), (True, None)):
        with pytest.raises(ServiceValidationError):
            await _dienst(hass, eintrag, "ziel_loeschen", favorit="Hafen", bestaetigt=bestaetigt, context=context)
    assert len(_posts(panoptes, "/api/ziele/v1")) == vorher
    await _dienst(hass, eintrag, "ziel_loeschen", favorit="Hafen", bestaetigt=True, context=person)
    assert _posts(panoptes, "/api/ziele/v1")[-1] == {"aktion": "loeschen", "id": "o_2", "bestaetigt": True}


async def test_diagnose_ohne_orte_und_werte(hass, panoptes, eintrag, an) -> None:
    panoptes.zustand["rechte"] = ALLE_RECHTE
    await einrichten(hass, eintrag)
    text = json.dumps(await async_get_config_entry_diagnostics(hass, eintrag), ensure_ascii=False, default=str)
    for verraeterisch in ("Hafen", "Daheim", "Pickerl", "Garage", "07:00"):
        assert verraeterisch not in text


# ---------------------------------------------------------------------------------------------- Texte
def test_texte_vollstaendig() -> None:
    ordner = Path(__file__).parent.parent / "custom_components" / "panoptes"
    en, de = (json.loads((ordner / p).read_text(encoding="utf-8")) for p in ("strings.json", "translations/de.json"))

    def pfade(d: Any, vorn: str = "") -> set[str]:
        return {p for k, v in d.items() for p in pfade(v, f"{vorn}/{k}")} if isinstance(d, dict) else {vorn}

    for teil in ("entity", "exceptions", "services"):
        assert pfade(en[teil]) == pfade(de[teil])
    code = "".join((ordner / f).read_text(encoding="utf-8") for f in ("steuerung.py", "ziele.py", "services.py"))
    import re

    for schluessel in set(re.findall(r'"((?:steuern|ziel)_[a-z_]+)"', code)) - set(en["services"]) - {
        "ziel_favorit", "ziel_adresse", "ziel_status"
    }:
        assert schluessel in en["exceptions"], schluessel


async def test_jede_neue_entitaet_hat_einen_namen(hass, panoptes, eintrag, an) -> None:
    s = panoptes.steuerung
    s["ausstattung"] = dict.fromkeys(s["ausstattung"], "ja")
    from custom_components.panoptes.steuerung import KOMFORT_ICONS

    s["komfort"] = list(KOMFORT_ICONS)
    panoptes.zustand["rechte"] = ALLE_RECHTE
    await einrichten(hass, eintrag)
    texte = json.loads(
        (Path(__file__).parent.parent / "custom_components" / "panoptes" / "strings.json").read_text(encoding="utf-8")
    )["entity"]
    for k, e in _neue(hass, eintrag).items():
        assert e.translation_key in texte[e.domain], (k, e.domain)
