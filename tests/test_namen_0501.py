"""0.5.1: neue Wörter in den Übersetzungen, aber dieselben Entity-IDs und unique_ids wie bisher."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.panoptes.namen import BISHERIGE_NAMEN, SCHLOESSER

from .conftest import AUTO_ID, FakePanoptes, einrichten

TEXTE = Path(__file__).parent.parent / "custom_components" / "panoptes" / "translations"

# Entity-IDs neuer Einrichtungen, wie 0.5.0 sie vergeben hat (Gerät „Dolphin Surf“).
IDS = {
    "t_soc": ("sensor", "ladestand", "state_of_charge"),
    "t_target_soc": ("sensor", "ziel_ladestand", "target_state_of_charge"),
    "t_soc_hev": ("sensor", "ladestand_hybrid", "hybrid_state_of_charge"),
    "t_soh": ("sensor", "akkugesundheit_geschatzt", "battery_health_estimated"),
    "t_soh_oem": ("sensor", "akkugesundheit_laut_byd", "battery_health_byd"),
    "t_ac_on": ("binary_sensor", "klimaanlage", "air_conditioning"),
    "t_ac_cycle": ("sensor", "klima_umluft", "air_conditioning_recirculation"),
    "t_ac_wind": ("sensor", "klima_luftverteilung", "air_conditioning_air_distribution"),
    "t_ac_fan": ("sensor", "klima_geblasestufe", "air_conditioning_fan_level"),
    "vorheizen_entfrosten": ("button", "vorheizen_entfrosten", "preheat_defrost"),
    "vorheizen_entfrosten_aus": ("button", "vorheizen_entfrosten_stoppen", "stop_preheat_defrost"),
}


@pytest.mark.parametrize(("sprache", "spalte"), [("de", 1), ("en", 2), ("fr", 2)])
async def test_entity_ids_bleiben(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag, sprache: str, spalte: int
) -> None:
    assert set(IDS) == set(BISHERIGE_NAMEN)
    hass.config.language = sprache
    panoptes.zustand["rechte"] = ["klima"]
    panoptes.zustand["felder"] = [
        {"key": k[2:], "titel": k, "typ": "binary" if art == "binary_sensor" else "sensor"}
        for k, (art, _, _) in IDS.items()
        if k.startswith("t_")
    ]
    await einrichten(hass, eintrag)
    registry = er.async_get(hass)
    for schluessel, werte in IDS.items():
        entity_id = registry.async_get_entity_id(werte[0], "panoptes", f"{AUTO_ID}_{schluessel}")
        assert entity_id == f"{werte[0]}.dolphin_surf_{werte[spalte]}", schluessel
    # Angezeigt wird das neue Wort.
    neu = registry.async_get(registry.async_get_entity_id("sensor", "panoptes", f"{AUTO_ID}_t_soc"))
    assert neu.original_name == ("Akku" if sprache == "de" else "Battery")
    await hass.config_entries.async_unload(eintrag.entry_id)


def test_woerter() -> None:
    de = json.loads((TEXTE / "de.json").read_text(encoding="utf-8"))
    alles = json.dumps(de, ensure_ascii=False)
    for wort in ("Ladestand", "Klimaanlage", "Vorheizen", "verriegelt", "abgeschlossen", "Ladeplaner"):
        assert wort not in alles, wort
    for schluessel in SCHLOESSER:
        assert de["entity"]["binary_sensor"][f"t_{schluessel}"]["state"] == {"on": "Aufgesperrt", "off": "Zugesperrt"}
    assert de["entity"]["switch"]["waechter_schalter"]["state"] == {"on": "Scharf", "off": "Aus"}


def test_sprachen_haben_dieselben_schluessel() -> None:
    def pfade(d, vor=""):
        for k, v in d.items():
            if isinstance(v, dict):
                yield from pfade(v, f"{vor}/{k}")
            else:
                yield f"{vor}/{k}"

    de, en = (json.loads((TEXTE / f"{s}.json").read_text(encoding="utf-8")) for s in ("de", "en"))
    assert set(pfade(de)) == set(pfade(en))
    assert en == json.loads((TEXTE.parent / "strings.json").read_text(encoding="utf-8"))
