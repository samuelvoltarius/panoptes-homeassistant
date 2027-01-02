"""Gegen den echten Kern: ``tests/kern/`` enthält Antworten, die die Klassen der Panoptes-App in einem JVM-Test erzeugt haben.

- ``stand.json``, ``antworten.json``: vom Kern (``HaKernBeispieleTest``), hier nur Kopien, nie von Hand ändern.
- ``anfragen.json``: was die Entitäten und Dienste hier wirklich senden; der Kern schickt jede davon durch den echten Handler.
  Neu schreiben mit ``PANOPTES_KERN_SCHREIBEN=1``, danach in die App legen (``app/src/test/resources/ha-kern/``).
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from custom_components.panoptes.const import STEUER_AKTIONEN, ZIELE_AKTIONEN
from custom_components.panoptes.steuerung import GRUND_TEXTE
from custom_components.panoptes.ziele import STATUS

from .conftest import STEUERUNG, TREFFER, ZIELE, FakePanoptes, einrichten
from .test_steuerung import _dienst, _neue, _posts, _ruf, an, person  # noqa: F401

ORDNER = Path(__file__).parent / "kern"
PFAD_ZIELE = "/api/ziele/v1"


def _lies(name: str) -> dict[str, Any]:
    return json.loads((ORDNER / name).read_text(encoding="utf-8"))


STAND = _lies("stand.json")


def _felder(d: Any, vorn: str = "") -> set[str]:
    if isinstance(d, dict):
        return {p for k, v in d.items() for p in {f"{vorn}/{k}", *_felder(v, f"{vorn}/{k}")}}
    if isinstance(d, list):
        return {p for v in d for p in _felder(v, f"{vorn}[]")}
    return set()


def test_erfundene_muster_haben_nur_echte_felder() -> None:
    """Was ``conftest`` erfindet, darf nur Felder haben, die der Kern wirklich liefert."""
    echt = _felder(STAND["steuerung"]) | _felder(STAND["steuerungAlleExtras"])
    assert _felder(STEUERUNG) - echt == set()
    assert _felder(ZIELE) - _felder(STAND["ziele"]) == set()
    assert _felder(TREFFER) == _felder(_lies("antworten.json")["mehrdeutig"]["treffer"])


def _nimm(panoptes: FakePanoptes, name: str, **werte: Any) -> dict[str, Any]:
    stand = copy.deepcopy(STAND[name])
    panoptes.steuerung = {**stand, **werte}
    panoptes.ziele = copy.deepcopy(STAND["ziele"])
    panoptes.zustand["rechte"] = stand["rechte"]
    return panoptes.steuerung


async def test_surf_ohne_extras(hass: HomeAssistant, panoptes: FakePanoptes, eintrag, an) -> None:
    _nimm(panoptes, "steuerung")
    await einrichten(hass, eintrag)
    n = _neue(hass, eintrag)
    wert = {k: hass.states.get(e.entity_id).state for k, e in n.items()}
    assert {k: wert[k] for k in ("status", "service_tage", "service_km", "abfahrtszeit_werktag", "plan_modus", "plan_ziel",
                                 "ziel_status", "termin_tage", "fahrten_woche_km")} == {
        "status": "bereit", "service_tage": "40", "service_km": "900", "abfahrtszeit_werktag": "07:00:00", "plan_modus": "guenstig",
        "plan_ziel": "80", "ziel_status": "keiner", "termin_tage": "141", "fahrten_woche_km": "51.5"}
    assert not {"fenster_dach", "fenster_rollo", "hybrid_modus", "komfort_lenkrad"} & set(n)


async def test_anfragen_fuer_den_kern(hass: HomeAssistant, panoptes: FakePanoptes, eintrag, an, person) -> None:
    """Jede steuernde Entität und jeder Dienst einmal; die Anfragen stehen danach in ``anfragen.json``."""
    _nimm(panoptes, "steuerungAlleExtras")
    await einrichten(hass, eintrag)
    c = eintrag.runtime_data
    offen = {k for k, e in _neue(hass, eintrag).items() if e.domain not in ("sensor", "binary_sensor")}
    for auto_aus in (True, False):  # Komfort nur bei wachem Auto, Vorheizen und Zusperren nur bei ausgeschaltetem
        panoptes.steuerung["auto_aus"] = auto_aus
        c._steuerung_geladen = None  # noqa: SLF001
        await c.async_refresh()
        await hass.async_block_till_done()
        for k, e in sorted(_neue(hass, eintrag).items()):
            if k not in offen or k.startswith(("ziel_", "navigation_")):
                continue
            stand = hass.states.get(e.entity_id)
            if stand.state == STATE_UNAVAILABLE:
                continue
            offen.discard(k)
            for dienst, werte in {
                "button": [("press", {})],
                "switch": [("turn_on", {}), ("turn_off", {})],
                "cover": [("open_cover", {}), ("close_cover", {})],
                "time": [("set_value", {"time": "06:30:00"})],
                "climate": [("set_hvac_mode", {"hvac_mode": "heat_cool"}), ("set_hvac_mode", {"hvac_mode": "off"})],
                "number": [("set_value", {"value": stand.attributes.get(g)}) for g in ("min", "max")],
                "select": [("select_option", {"option": o}) for o in stand.attributes.get("options", [])],
            }[e.domain]:
                await _ruf(hass, e, dienst, werte, context=person)
    assert {k for k in offen if not k.startswith(("ziel_", "navigation_"))} == set(), "nie bedienbar"

    hass.states.async_set("zone.camping", "0", {"latitude": 49.1, "longitude": 0.5, "friendly_name": "Camping"})
    await _dienst(hass, eintrag, "ziel_senden", favorit="Oma", zwischenstopps=[
        {"adresse": "Hafen"}, {"zone": "zone.camping"}, {"latitude": 49, "longitude": 1, "name": "Halt"}])
    await _dienst(hass, eintrag, "ziel_senden", adresse="Hafen")
    await _dienst(hass, eintrag, "ziel_senden", latitude=49.95, longitude=0.2)
    await _dienst(hass, eintrag, "ziel_speichern", name="Kai", adresse="Hafen")
    await _dienst(hass, eintrag, "ziel_speichern", name="Zelt", zone="zone.camping")
    await _dienst(hass, eintrag, "ziel_loeschen", favorit="Oma", bestaetigt=True, context=person)
    panoptes.ziele["fuehrung"]["zustand"] = "laeuft"
    await _dienst(hass, eintrag, "navigation_beenden")

    def einmal(liste: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted({json.dumps(b, sort_keys=True): b for b in liste}.values(), key=lambda b: json.dumps(b, sort_keys=True))

    zi = _posts(panoptes, PFAD_ZIELE)
    ist = {"steuerung": einmal(_posts(panoptes)), "ziele": [b for i, b in enumerate(zi) if b not in zi[:i]]}
    assert {b["aktion"] for b in ist["steuerung"]} == set(STEUER_AKTIONEN)
    assert {b["aktion"] for b in ist["ziele"]} == ZIELE_AKTIONEN
    text = json.dumps(ist, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if os.environ.get("PANOPTES_KERN_SCHREIBEN") == "1":
        (ORDNER / "anfragen.json").write_text(text, encoding="utf-8", newline="\n")
    assert _lies("anfragen.json") == ist


async def test_antworten_des_kerns(hass: HomeAssistant, panoptes: FakePanoptes, eintrag, an) -> None:
    """Die Integration versteht jede echte Antwort."""
    _nimm(panoptes, "steuerungAlleExtras")
    await einrichten(hass, eintrag)
    api, kern = eintrag.runtime_data.api, _lies("antworten.json")
    for f in kern["steuerung"]:
        panoptes.steuer_antwort = (f["antwort"].get("_status", 200), f["antwort"])
        if not f["antwort"]["ok"]:
            assert GRUND_TEXTE[f["antwort"]["grund"]] == "steuern_nur_am_auto", f
            continue
        r = await api.steuern(f["anfrage"]["aktion"], **{k: v for k, v in f["anfrage"].items() if k != "aktion"})
        assert isinstance(r["gesendet"], bool) and isinstance(r["bestaetigt"], bool), f
    for f in kern["ziele"]:
        a, aktion = f["antwort"], f["anfrage"]["aktion"]
        assert f["status"] == 200 and a["ok"] is True
        assert a["bestaetigt"] is (aktion in ("speichern", "loeschen")), f
        if aktion == "senden":
            assert a["gesendet"] is True and a["status"] in STATUS, f
        elif aktion == "speichern":
            assert a["id"] and a["name"] == f["anfrage"]["name"], f
    assert kern["mehrdeutig"]["grund"] == "mehrdeutig" and kern["mehrdeutig"]["stelle"] == 0


@pytest.mark.parametrize("name", ["steuerungOhneRecht"])
async def test_ohne_recht_nur_status(hass: HomeAssistant, panoptes: FakePanoptes, eintrag, an, name) -> None:
    _nimm(panoptes, name)
    await einrichten(hass, eintrag)
    assert set(_neue(hass, eintrag)) == {"status"}
