"""Gegentest: Die Beispiele der Schnittstelle Auto ↔ Home Assistant gegen den echten Code der Integration.

``tests/vertraege/`` sind Kopien der gemeinsamen Vertragsdateien (siehe QUELLE.txt dort). Ändert das Auto eine
Form, ändert sich zuerst die Vertragsdatei – dann schlägt dieser Test an, nicht erst die Installation der Nutzer.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.panoptes.api import BILD_HOECHSTENS, PanoptesApi, lies_kopplungslink
from custom_components.panoptes.wallbox import (
    WallboxNichtUebernehmbar,
    adresse,
    geraete_id_ok,
    protokoll,
    vorschlag,
)

from .conftest import AUTO_ID, FakePanoptes, einrichten

ORDNER = Path(__file__).parent / "vertraege"


def lade(name: str) -> Any:
    return json.loads((ORDNER / name).read_text(encoding="utf-8"))


def _zustand(hass: HomeAssistant, schluessel: str, plattform: str = "sensor"):
    entity_id = er.async_get(hass).async_get_entity_id(plattform, "panoptes", f"{AUTO_ID}_{schluessel}")
    assert entity_id, schluessel
    return hass.states.get(entity_id)


def test_kopien_unveraendert() -> None:
    erwartet = {}
    for zeile in (ORDNER / "QUELLE.txt").read_text(encoding="utf-8").splitlines():
        teile = zeile.split("  ", 1)
        if len(teile) == 2 and len(teile[0]) == 64:
            erwartet[teile[1]] = teile[0]
    da = {
        p.relative_to(ORDNER).as_posix(): hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for p in ORDNER.rglob("*.json")
    }
    assert da == erwartet


# ---------------------------------------------------------------------------------------------- rein, ohne HA
def test_kopplungslink() -> None:
    inhalt = lade("auto-handy/kopplungslink-v2-alles-verbinden.nachricht.json")
    teil = base64.urlsafe_b64encode(json.dumps(inhalt).encode()).decode().rstrip("=")
    code, basis = lies_kopplungslink(f"https://example.invalid/p/#k={teil}")
    assert code == inhalt["g"]["homeassistant"]
    assert code not in (inhalt["c"], inhalt["g"]["cockpit"])
    assert basis == inhalt["u"][0]


def test_wallbox_regeln() -> None:
    d = lade("wallbox-einrichtung.regeln.json")["pruefdaten"]
    for wert, gut in d["adresse"]:
        assert (adresse(wert) is not None) is gut, wert
    for wert, soll in d["version"]:
        assert protokoll(wert) == soll, wert
    for wert, gut in d["geraete_id"]:
        assert geraete_id_ok(wert) is gut, wert
    modelle = lade("auto-ha/wallbox-modelle.antwort.json")
    for wert, gut in d["zugang"]:
        antwort = lade("auto-ha/wallbox-einrichtung.antwort.json")
        antwort["tuya"]["zugang"] = wert
        if gut:
            assert vorschlag(antwort, modelle).geraete
        else:
            with pytest.raises(WallboxNichtUebernehmbar):
                vorschlag(antwort, modelle)


@pytest.mark.parametrize("datei", ["wallbox-einrichtung", "wallbox-einrichtung-geteilt"])
def test_wallbox_uebernehmen(datei: str) -> None:
    antwort = lade(f"auto-ha/{datei}.antwort.json")
    v = vorschlag(antwort, lade("auto-ha/wallbox-modelle.antwort.json"))
    assert v.uebersprungen == 0
    assert [g["titel"] for g in v.geraete] == [g["titel"] for g in antwort["tuya"]["geraete"]]
    assert v.geraete[0]["modellName"] == "Tuya-Ladegerät (Beispiel)"
    assert v.geraete[0]["dp"]["strom"]["max"] == 16
    # Den Schlüssel nimmt HA auch dann nicht, wenn Panoptes ihn mitschickt.
    assert "NICHT-ECHT" not in json.dumps(v.als_daten("2026-12-22T00:00:00+00:00"))


def test_wallbox_quelle_ha() -> None:
    with pytest.raises(WallboxNichtUebernehmbar) as err:
        vorschlag(lade("auto-ha/wallbox-einrichtung-ha.antwort.json"), None)
    assert err.value.grund == "wallbox_nichts_zu_uebernehmen"


# ---------------------------------------------------------------------------------------------- mit HA
async def test_zustand(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.zustand = lade("auto-ha/ha-zustand.antwort.json")
    await einrichten(hass, eintrag)
    assert float(_zustand(hass, "t_soc").state) == 64
    assert _zustand(hass, "waechter").state == "aus"
    assert _zustand(hass, "gesundheit").state == "ok"
    assert _zustand(hass, "f1").state == "reicht"
    assert _zustand(hass, "app_version").state == panoptes.zustand["geraet"]["appVersion"]

    nachricht = lade("auto-ha/sse-zustand.nachricht.json")
    eintrag.runtime_data.zustand_einarbeiten(nachricht["data"])
    await hass.async_block_till_done()
    assert float(_zustand(hass, "t_soc").state) == 63
    assert _zustand(hass, "f1").state == "reicht"  # Teil-Update: der Rest bleibt
    await hass.config_entries.async_unload(eintrag.entry_id)


@pytest.mark.parametrize("ohne", [True, False])
async def test_position(hass: HomeAssistant, panoptes: FakePanoptes, eintrag, ohne: bool) -> None:
    panoptes.zustand = lade(f"auto-ha/ha-zustand{'-ohne-position' if ohne else ''}.antwort.json")
    panoptes.position_antwort = panoptes.zustand["position"]
    eintrag.add_to_hass(hass)
    hass.config_entries.async_update_entry(eintrag, options={"position": True, "einstellungen": False})
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
    zustand = _zustand(hass, "position", "device_tracker")
    if ohne:
        assert zustand.state == STATE_UNKNOWN
        assert zustand.attributes["grund"] == "teilen_aus"
    else:
        assert zustand.attributes["latitude"] == 47.0
        assert "grund" not in zustand.attributes
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_daten(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    d = panoptes.daten = lade("auto-ha/ha-daten.antwort.json")
    await einrichten(hass, eintrag)
    for schluessel, soll in {
        "d_ladekosten_letzte": d["laden"]["letzte"]["kosten"],
        "d_ladekosten_monat": d["laden"]["monat"]["kosten"],
        "d_ladekosten_jahr": d["laden"]["jahr"]["kosten"],
        "d_ersparnis_monat": d["ersparnis"]["monat"]["ersparnis"],
        "d_ersparnis_jahr": d["ersparnis"]["jahr"]["ersparnis"],
        "d_byd_cloud_woche": d["byd_cloud"]["energieWoche"]["selbstSchnitt"],
        "d_byd_cloud_woche_modell": d["byd_cloud"]["energieWoche"]["modellSchnitt"],
        "d_clips_gesamt": d["clips"]["anzahl"],
        "d_clips_heute": d["clips"]["heute"],
        "d_clips_behalten": d["clips"]["behalten"],
        "d_meldungen": d["meldungen"]["anzahl"],
    }.items():
        assert float(_zustand(hass, schluessel).state) == soll, schluessel
    # Unvollständige Stromkosten: keine Zahl erfinden.
    assert _zustand(hass, "d_ersparnis_gesamt").state == STATE_UNKNOWN
    assert _zustand(hass, "d_clip_letzter").attributes["grund"] == "stoss"
    await hass.config_entries.async_unload(eintrag.entry_id)


async def test_regeln(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.regeln = lade("auto-ha/ha-regeln.antwort.json")["regeln"]
    await einrichten(hass, eintrag)
    namen = [s.name for s in hass.states.async_all("button")]
    assert any("Beispielregel Meldung" in n for n in namen)
    assert not any("Klima" in n or "Unklar" in n for n in namen)
    await hass.config_entries.async_unload(eintrag.entry_id)


class _Mitschnitt(PanoptesApi):
    """Echter Client, nur der Netzaufruf ist ersetzt."""

    def __init__(self, antwort: dict[str, Any]) -> None:
        super().__init__(None, "http://auto.invalid:8180", "x")  # type: ignore[arg-type]
        self.antwort = antwort
        self.gesendet: list[tuple[str, str, Any]] = []

    async def _anfrage(self, methode, pfad, **rest):  # type: ignore[override]
        self.gesendet.append((methode, pfad, rest.get("json_body")))
        return 200, self.antwort


async def test_schreiben_sendet_genau_die_vertragsform() -> None:
    soll = lade("auto-ha/ha-aktion.anfrage.json")
    api = _Mitschnitt(lade("auto-ha/ha-aktion.antwort.json"))
    await api.aktion(soll["aktion"])
    assert api.gesendet == [("POST", "/api/ha/v1/aktion", soll)]

    soll = lade("auto-ha/einstellungen-put.anfrage.json")
    api = _Mitschnitt(lade("auto-ha/einstellungen-put.antwort.json"))
    ((key, wert),) = soll["werte"].items()
    await api.einstellung_setzen(soll["etag"], key, wert)
    assert api.gesendet == [("PUT", "/api/einstellungen", soll)]


async def test_fahrzeugbild_grenze_wie_panoptes(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    """Panoptes gibt Bilder bis 3 MiB heraus; HA nahm bis 0.5.0 nur 2 MiB."""
    assert BILD_HOECHSTENS == 3 * 1024 * 1024
    await einrichten(hass, eintrag)
    api = eintrag.runtime_data.api
    panoptes.bild = b"\x89PNG" + b"0" * (BILD_HOECHSTENS - 4)
    bild = await api.fahrzeugbild()
    assert bild is not None and len(bild[0]) == BILD_HOECHSTENS
    panoptes.bild = None  # 404 {"ok": false, "grund": "kein_bild"}
    assert await api.fahrzeugbild() is None
    await hass.config_entries.async_unload(eintrag.entry_id)
