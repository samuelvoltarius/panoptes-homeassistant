"""Wächter-Bild, Live-Bild (nur auf Knopfdruck) und Vorlage für die Handy-Nachricht."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from fractions import Fraction
import json
from pathlib import Path
import shutil
from unittest.mock import Mock, patch

import pytest

from homeassistant.components import automation, camera, image
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er, template
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util, yaml as yaml_util

from custom_components.panoptes import live
from custom_components.panoptes.api import PanoptesApi, PanoptesFehler
from custom_components.panoptes.live import ENDE, KOPF, LETZTER_TEIL, TEIL, platzhalter
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
    mock_platform,
)

from .conftest import AUTO_ID, FakePanoptes, einrichten

WURZEL = Path(__file__).parent.parent
EID = "0123456789abcdef" * 2
JPEG = b"\xff\xd8wachbild\xff\xd9"
LIVE = ("POST", "/api/live/v1/bild")
ECHTER_DEKODER = live.H264Dekoder
NEU = {"image": "waechter_bild", "camera": "live_bild", "switch": "live_schalter", "select": "live_kamera"}


class FakeDekoder:
    def bild(self, daten: bytes) -> bytes | None:
        return b"\xff\xd8" + daten


@pytest.fixture(autouse=True)
def dekoder():
    with patch.object(live, "H264Dekoder", FakeDekoder), patch(
        "custom_components.panoptes.image.VERSUCH_ABSTAND_S", 0
    ):
        yield


@pytest.fixture
async def alle_an(hass: HomeAssistant, panoptes: FakePanoptes, eintrag):
    """Wie ein Nutzer, der die neuen Entitäten eingeschaltet hat. Liefert ihre Entity-IDs."""
    panoptes.zustand["rechte"] = ["standbild", "live"]
    eintrag.add_to_hass(hass)
    reg = er.async_get(hass)
    ids = {
        plattform: reg.async_get_or_create(
            plattform, "panoptes", f"{AUTO_ID}_{schluessel}", config_entry=eintrag
        ).entity_id
        for plattform, schluessel in NEU.items()
    }
    assert await hass.config_entries.async_setup(eintrag.entry_id)
    await hass.async_block_till_done()
    return ids


def _aufrufe(panoptes: FakePanoptes, pfad: str) -> list:
    return [a for a in panoptes.aufrufe if a[1].startswith(pfad)]


async def _bis(bedingung) -> None:
    async with asyncio.timeout(5):
        while not bedingung():
            await asyncio.sleep(0.01)


async def _schalte(hass: HomeAssistant, ids: dict, an: bool) -> None:
    await hass.services.async_call(
        "switch", "turn_on" if an else "turn_off", {"entity_id": ids["switch"]}, blocking=True
    )


async def test_ab_werk_ausgeschaltet(hass: HomeAssistant, panoptes: FakePanoptes, eintrag) -> None:
    panoptes.zustand["rechte"] = ["standbild", "kamera", "live"]
    await einrichten(hass, eintrag)
    reg = er.async_get(hass)
    for plattform, schluessel in NEU.items():
        entity_id = reg.async_get_entity_id(plattform, "panoptes", f"{AUTO_ID}_{schluessel}")
        assert reg.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    panoptes.sende("ereignis", {"art": "person", "zeit": 1, "ereignisId": EID})
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert _aufrufe(panoptes, "/api/waechter") == []
    assert _aufrufe(panoptes, "/api/live") == []


# --------------------------------------------------------------------------- Live-Bild
async def test_dashboard_abfragen_rufen_das_auto_nie(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    """Kern der Zusage: Ohne Start löst keine Abfrage einen Aufruf ans Auto aus."""
    vorher = list(panoptes.aufrufe)
    for _ in range(50):
        antwort = await camera.async_get_image(hass, alle_an["camera"])
        assert antwort.content == platzhalter("live_aus", "en")
    await hass.services.async_call(
        "select", "select_option", {"entity_id": alle_an["select"], "option": "hinten"}, blocking=True
    )
    await camera.async_get_image(hass, alle_an["camera"])
    await asyncio.sleep(0.05)
    assert _aufrufe(panoptes, "/api/live") == []
    # auch sonst ist durch die 51 Abfragen nichts dazugekommen
    assert [a for a in panoptes.aufrufe if a not in vorher] == []
    assert hass.states.get(alle_an["camera"]).state == "idle"


async def test_start_bild_ende(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    await hass.services.async_call(
        "select", "select_option", {"entity_id": alle_an["select"], "option": "vorne"}, blocking=True
    )
    await _schalte(hass, alle_an, True)
    assert _aufrufe(panoptes, "/api/live") == [(*LIVE, {"kamera": 1})]
    zustand = hass.states.get(alle_an["switch"])
    assert zustand.state == "on" and zustand.attributes["endet_um"] and zustand.attributes["kamera"] == "vorne"
    assert (await camera.async_get_image(hass, alle_an["camera"])).content == platzhalter("live_startet", "en")

    panoptes.live_sende(KOPF, b'{"id":1,"s":200}')
    panoptes.live_sende(TEIL, b"halb")
    panoptes.live_sende(LETZTER_TEIL, b"ganz")
    sitzung = hass.config_entries.async_entries("panoptes")[0].runtime_data.live
    await _bis(lambda: sitzung.bild)
    assert (await camera.async_get_image(hass, alle_an["camera"])).content == b"\xff\xd8halbganz"
    assert hass.states.get(alle_an["camera"]).state == "streaming"
    await _schalte(hass, alle_an, True)  # läuft schon: kein zweiter Aufruf
    assert len(_aufrufe(panoptes, "/api/live")) == 1

    panoptes.live_sende(ENDE, b'{"id":1,"s":200,"grund":"zeit_um"}')
    await _bis(lambda: not sitzung.laeuft)
    assert hass.states.get(alle_an["switch"]).state == "off"
    assert sitzung.bild is None  # das letzte Bild bleibt nicht stehen
    assert (await camera.async_get_image(hass, alle_an["camera"])).content == platzhalter("live_aus", "en")
    assert len(_aufrufe(panoptes, "/api/live")) == 1  # startet nie von selbst neu


async def test_ausschalten_trennt_sofort(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    await _schalte(hass, alle_an, True)
    await _bis(lambda: panoptes.live_offen == 1)
    await _schalte(hass, alle_an, False)
    assert hass.states.get(alle_an["switch"]).state == "off"
    for _ in range(3):  # der nächste Schreibversuch im Auto merkt die Trennung
        panoptes.live_sende(LETZTER_TEIL, b"x" * 1000)
        await asyncio.sleep(0.02)
    await _bis(lambda: panoptes.live_offen == 0)


async def test_endet_ohne_zuschauer(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    with patch.object(live, "OHNE_ZUSCHAUER_S", 0.05):
        await _schalte(hass, alle_an, True)
        sitzung = hass.config_entries.async_entries("panoptes")[0].runtime_data.live
        await _bis(lambda: not sitzung.laeuft)
    assert sitzung.grund is None


async def test_endet_nach_der_zeit_auch_wenn_panoptes_weitersendet(
    hass: HomeAssistant, panoptes: FakePanoptes, alle_an
) -> None:
    with patch.object(live, "HOECHSTENS_S", -4.9):
        await _schalte(hass, alle_an, True)
        sitzung = hass.config_entries.async_entries("panoptes")[0].runtime_data.live
        await _bis(lambda: not sitzung.laeuft)


async def test_entladen_beendet(hass: HomeAssistant, panoptes: FakePanoptes, alle_an, eintrag) -> None:
    await _schalte(hass, alle_an, True)
    sitzung = eintrag.runtime_data.live
    assert await hass.config_entries.async_unload(eintrag.entry_id)
    await hass.async_block_till_done()
    assert not sitzung.laeuft


@pytest.mark.parametrize(
    ("vorbereiten", "text", "bild"),
    [
        (lambda p: p.zustand.update(rechte=["kamera"]), "live_recht", "live_recht"),
        (lambda p: setattr(p, "mit_live", False), "live_update", "live_update"),
        (lambda p: setattr(p, "live_offen", 1), "live_belegt", "live_belegt"),
    ],
)
async def test_kein_start(hass: HomeAssistant, panoptes: FakePanoptes, alle_an, vorbereiten, text, bild) -> None:
    vorbereiten(panoptes)
    with pytest.raises(HomeAssistantError) as fehler:
        await _schalte(hass, alle_an, True)
    assert fehler.value.translation_key == text
    assert hass.states.get(alle_an["switch"]).state == "off"
    assert (await camera.async_get_image(hass, alle_an["camera"])).content == platzhalter(bild, "en")


async def test_kaputter_strom_endet_sauber(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    await _schalte(hass, alle_an, True)
    panoptes.live_stuecke.put_nowait(b"\xff\xff\xff\xff" + b"x" * 20)
    sitzung = hass.config_entries.async_entries("panoptes")[0].runtime_data.live
    await _bis(lambda: not sitzung.laeuft)
    assert sitzung.grund == "format"


def test_dekoder_echt() -> None:
    """Nur mit PyAV: ein erzeugtes H.264-Testbild wird zu JPEG, kaputte Daten zu nichts."""
    av = pytest.importorskip("av")
    codec = av.CodecContext.create("libx264", "w")
    codec.width, codec.height, codec.pix_fmt, codec.time_base = 480, 360, "yuv420p", Fraction(1, 5)
    codec.options = {"tune": "zerolatency"}
    pakete = [bytes(p) for _ in range(3) for p in codec.encode(av.VideoFrame(480, 360, "yuv420p"))]
    dekoder = ECHTER_DEKODER()
    assert dekoder.bild(b"kein h264") is None
    bilder = [b for p in pakete if (b := dekoder.bild(p))]
    assert bilder and bilder[0][:2] == b"\xff\xd8"


def test_alle_hinweise_haben_bild_und_text() -> None:
    namen = {*live.GRUENDE.values(), "live_weg", "live_aus", "live_startet", "bild_keins", "bild_recht", "bild_weg"}
    for name in namen:
        for sprache in ("de", "en"):
            assert platzhalter(name, sprache)[:2] == b"\xff\xd8"
    for datei in ("strings.json", "translations/de.json", "translations/en.json"):
        texte = json.loads((WURZEL / "custom_components/panoptes" / datei).read_text(encoding="utf-8"))
        assert {*live.GRUENDE.values(), "live_weg"} <= set(texte["exceptions"])
        for plattform, schluessel in (("image", "waechter_bild"), ("camera", "live_bild"), ("switch", "live_bild")):
            assert texte["entity"][plattform][schluessel]["name"]
        assert set(texte["entity"]["select"]["live_kamera"]["state"]) == set(live.KAMERAS)


# --------------------------------------------------------------------------- Wächter-Bild
async def _ereignis(hass: HomeAssistant, panoptes: FakePanoptes, eid: str = EID, art: str = "person") -> None:
    panoptes.sende("ereignis", {"art": art, "zeit": 1761040000000, "ereignisId": eid})


async def test_bild_zum_ereignis(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    assert (await image.async_get_image(hass, alle_an["image"])).content == platzhalter("bild_keins", "en")
    panoptes.standbilder[EID] = JPEG
    panoptes.standbild_noch_nicht = 2
    await _ereignis(hass, panoptes)
    await _bis(lambda: hass.states.get(alle_an["image"]).attributes.get("ereignis_id") == EID)
    assert (await image.async_get_image(hass, alle_an["image"])).content == JPEG
    assert len(_aufrufe(panoptes, "/api/waechter/standbild/")) == 3
    for _ in range(20):
        await image.async_get_image(hass, alle_an["image"])
    assert len(_aufrufe(panoptes, "/api/waechter/standbild/")) == 3  # Anzeigen holt nichts nach

    await _ereignis(hass, panoptes, "f" * 32)  # Ereignis ohne Bild: nie das alte Bild stehen lassen
    await _bis(lambda: hass.states.get(alle_an["image"]).attributes.get("hinweis") == "bild_weg")
    assert (await image.async_get_image(hass, alle_an["image"])).content == platzhalter("bild_weg", "en")


async def test_bild_ohne_recht_kein_aufruf(hass: HomeAssistant, panoptes: FakePanoptes, alle_an) -> None:
    hass.config_entries.async_entries("panoptes")[0].runtime_data.data.zustand["rechte"] = ["live"]
    await _ereignis(hass, panoptes)
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert _aufrufe(panoptes, "/api/waechter/standbild/") == []
    assert (await image.async_get_image(hass, alle_an["image"])).content == platzhalter("bild_recht", "en")


async def test_standbild_nur_mit_gueltiger_kennung(panoptes: FakePanoptes, hass: HomeAssistant) -> None:
    api = PanoptesApi(async_get_clientsession(hass), panoptes.url, "jwt-ha-1")
    for falsch in ("../../vehicle/x", "", "A" * 32, EID + "0"):
        with pytest.raises(PanoptesFehler):
            await api.standbild(falsch)
    assert panoptes.aufrufe == []


# --------------------------------------------------------------------------- Vorlage
@pytest.fixture
async def vorlage(hass: HomeAssistant, request):
    """Die Vorlage wie ein Nutzer anlegen; statt der App fängt der Test die Nachricht ab."""
    datei, bild = request.param
    ziel = Path(hass.config.path("blueprints/automation/panoptes"))
    await hass.async_add_executor_job(lambda: ziel.mkdir(parents=True, exist_ok=True))
    await hass.async_add_executor_job(
        shutil.copy, WURZEL / "blueprints/automation/panoptes" / datei, ziel / datei
    )
    nachrichten: list[dict] = []
    hass.states.async_set("event.auto_waechter", "unknown")
    hass.states.async_set("image.auto_waechter", "unknown")

    async def senden(hass, config, variables, context) -> None:
        nachrichten.append(
            {k: template.render_complex(config[k], variables) for k in ("title", "message", "data")}
        )

    app = MockConfigEntry(domain="mobile_app", data={"webhook_id": "w"})
    app.add_to_hass(hass)
    handy = dr.async_get(hass).async_get_or_create(config_entry_id=app.entry_id, identifiers={("mobile_app", "h")})
    # Die echte App-Integration braucht Pakete, die im Testgerüst fehlen: nur ihre Aktion „notify“ nachstellen.
    mock_integration(hass, MockModule("mobile_app"))
    mock_platform(
        hass,
        "mobile_app.device_action",
        Mock(
            spec=["ACTION_SCHEMA", "async_call_action_from_config"],
            ACTION_SCHEMA=cv.DEVICE_ACTION_BASE_SCHEMA.extend(
                {
                    "type": "notify",
                    "message": cv.template,
                    "title": cv.template,
                    "data": cv.template_complex,
                }
            ),
            async_call_action_from_config=senden,
        ),
    )
    hass.config.components.add("mobile_app")
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            "automation": {
                "id": "w1",
                "alias": "Meldung",
                "use_blueprint": {
                    "path": f"panoptes/{datei}",
                    "input": {
                        "ereignis": "event.auto_waechter",
                        "handy": handy.id,
                        **({"bild": "image.auto_waechter"} if bild else {}),
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get("automation.meldung").state == "on"
    yield nachrichten


def _feuere(hass: HomeAssistant, art: str, eid: str = EID, vor: timedelta = timedelta()) -> None:
    hass.states.async_set(
        "event.auto_waechter", (dt_util.utcnow() - vor).isoformat(), {"event_type": art, "ereignis_id": eid}
    )


@pytest.mark.parametrize("vorlage", [("waechter_meldung.yaml", True), ("guardian_alert.yaml", True)], indirect=True)
async def test_vorlage_mit_bild(hass: HomeAssistant, vorlage) -> None:
    _feuere(hass, "person")
    await asyncio.sleep(0.05)
    assert vorlage == []  # wartet auf das Bild
    hass.states.async_set("image.auto_waechter", "2026-01-01", {"ereignis_id": EID})
    await hass.async_block_till_done()
    assert len(vorlage) == 1
    assert vorlage[0]["data"]["image"] == "/api/image_proxy/image.auto_waechter"
    assert "person" in vorlage[0]["title"].lower()
    _feuere(hass, "bewegung", "f" * 32)  # Sperrzeit
    await hass.async_block_till_done()
    assert len(vorlage) == 1


@pytest.mark.parametrize("vorlage", [("waechter_meldung.yaml", False)], indirect=True)
async def test_vorlage_ohne_bild_und_neustart(hass: HomeAssistant, vorlage) -> None:
    _feuere(hass, "person", vor=timedelta(hours=1))  # nach Neustart wiederhergestellt
    hass.states.async_set("event.auto_waechter", "unavailable")
    _feuere(hass, "erschuetterung")
    await hass.async_block_till_done()
    assert vorlage == []
    _feuere(hass, "bewegung")
    await hass.async_block_till_done()
    assert len(vorlage) == 1
    assert "image" not in vorlage[0]["data"]
    assert "Bewegung" in vorlage[0]["title"]


def test_vorlagen_ohne_zugangsdaten() -> None:
    """Nie eine Panoptes-Adresse oder ein Token in der Vorlage."""
    for datei in (WURZEL / "blueprints").rglob("*.yaml"):
        text = datei.read_text(encoding="utf-8")
        assert yaml_util.parse_yaml(text)["blueprint"]["domain"] == "automation"
        for wort in ("token", "8180", "http://", "Bearer"):
            assert wort not in text
