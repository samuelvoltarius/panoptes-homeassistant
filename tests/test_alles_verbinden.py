"""Panoptes „Alles verbinden“ (0.1.43.28): Code oder Link statt Anfrage mit Prüfzahl."""

from __future__ import annotations

import base64
import json

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.panoptes.api import lies_kopplungslink
from custom_components.panoptes.const import CONF_CODE, CONF_KOPPLUNG_ID, CONF_TOKEN, CONF_URL, DOMAIN

from .conftest import TOKEN, FakePanoptes


def _link(inhalt: dict) -> str:
    b64 = base64.urlsafe_b64encode(json.dumps(inhalt).encode()).decode().rstrip("=")
    return "https://example.invalid/p/#k=" + b64


def test_link_liest_nur_den_ha_code() -> None:
    link = _link({"v": 2, "c": "HANDY234", "u": ["http://10.0.0.5:8180"], "g": {"cockpit": "COCK2345", "homeassistant": "HAHA2345"}})
    assert lies_kopplungslink(link) == ("HAHA2345", "http://10.0.0.5:8180")
    # nur Handy im Link: kein Code für HA, der Handy-Code wird nie genommen
    assert lies_kopplungslink(_link({"v": 2, "c": "HANDY234", "u": ["http://10.0.0.5:8180"]})) == (None, "http://10.0.0.5:8180")
    assert lies_kopplungslink("abcd-2345") == ("ABCD2345", None)
    assert lies_kopplungslink("https://x/#k=@@@") == (None, None)
    assert lies_kopplungslink(_link({"v": 1, "g": {"homeassistant": "X"}})) == (None, None)


async def _direkt(hass: HomeAssistant) -> dict:
    ergebnis = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert ergebnis["step_id"] == "direkt"
    return ergebnis


async def test_link_ohne_adresse_ohne_pruefzahl(hass: HomeAssistant, panoptes: FakePanoptes) -> None:
    panoptes.codes = {"HAHA2345": "homeassistant", "HANDY234": "handy"}
    ergebnis = await _direkt(hass)
    link = _link({"v": 2, "c": "HANDY234", "u": [panoptes.url], "g": {"homeassistant": "HAHA2345"}})
    ergebnis = await hass.config_entries.flow.async_configure(ergebnis["flow_id"], {CONF_URL: "", CONF_CODE: link})
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"][CONF_TOKEN] == TOKEN
    assert ergebnis["data"][CONF_KOPPLUNG_ID] == "k-2"
    assert not any(a[1] == "/auth/kopplung/anfrage" for a in panoptes.aufrufe)
    einloesen = next(a for a in panoptes.aufrufe if a[1] == "/auth/kopplung")
    assert einloesen[2]["code"] == "HAHA2345"
    assert "HANDY234" in panoptes.codes, "der Handy-Code bleibt unberührt"
    await hass.config_entries.async_unload(ergebnis["result"].entry_id)


async def test_code_mit_adresse(hass: HomeAssistant, panoptes: FakePanoptes) -> None:
    panoptes.codes = {"HAHA2345": "homeassistant"}
    ergebnis = await _direkt(hass)
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"], {CONF_URL: panoptes.url, CONF_CODE: "haha-2345"}
    )
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    await hass.config_entries.async_unload(ergebnis["result"].entry_id)


async def test_ungueltiger_code(hass: HomeAssistant, panoptes: FakePanoptes) -> None:
    ergebnis = await _direkt(hass)
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"], {CONF_URL: panoptes.url, CONF_CODE: "FALSCH23"}
    )
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {CONF_CODE: "code_ungueltig"}


async def test_handy_code_wird_sofort_wieder_getrennt(hass: HomeAssistant, panoptes: FakePanoptes) -> None:
    panoptes.codes = {"HANDY234": "handy"}
    ergebnis = await _direkt(hass)
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"], {CONF_URL: panoptes.url, CONF_CODE: "HANDY234"}
    )
    assert ergebnis["errors"] == {CONF_CODE: "falsche_art"}
    assert panoptes.widerrufen == ["jwt-handy"]
