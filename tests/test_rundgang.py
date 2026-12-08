"""Befunde H-2 … H-5 aus dem Rundgang 08.12.2026 (H-1 steht in test_config_flow.py)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from homeassistant.core import HomeAssistant

from custom_components.panoptes.const import POLL_HOECHSTENS, POLL_MIT_PUSH, POLL_OHNE_PUSH
from custom_components.panoptes.coordinator import takt_nach_fehlern

from .conftest import FakePanoptes, einrichten

TOT = "http://127.0.0.1:9"  # dort hört niemand zu (Auto schläft / weg)


async def _warte(bedingung, versuche: int = 200) -> None:
    for _ in range(versuche):
        if bedingung():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Bedingung nicht erreicht")


# ---------------------------------------------------------------- H-2: Takt strecken, wenn das Auto schläft
def test_takt_nach_fehlern() -> None:
    assert takt_nach_fehlern(0, POLL_OHNE_PUSH) == POLL_OHNE_PUSH
    assert takt_nach_fehlern(1, POLL_OHNE_PUSH) == POLL_OHNE_PUSH  # ein Aussetzer zählt noch nicht
    assert takt_nach_fehlern(2, POLL_OHNE_PUSH) == timedelta(seconds=60)
    assert takt_nach_fehlern(3, POLL_OHNE_PUSH) == timedelta(seconds=120)
    assert takt_nach_fehlern(5, POLL_OHNE_PUSH) == timedelta(seconds=480)
    assert takt_nach_fehlern(6, POLL_OHNE_PUSH) == POLL_HOECHSTENS
    assert takt_nach_fehlern(500, POLL_OHNE_PUSH) == POLL_HOECHSTENS
    # Nie schneller als der Grundtakt mit Push
    assert takt_nach_fehlern(2, POLL_MIT_PUSH) == POLL_MIT_PUSH


async def test_auto_schlaeft_takt_wird_gestreckt_und_zurueckgesetzt(
    hass: HomeAssistant, panoptes: FakePanoptes, eintrag
) -> None:
    panoptes.mit_sse = False
    await einrichten(hass, eintrag)
    c = eintrag.runtime_data
    await _warte(lambda: c.push_unterstuetzt is False)
    assert c.update_interval == POLL_OHNE_PUSH

    echte_url = c.api.url
    c.api.url = TOT
    for _ in range(4):
        await c.async_refresh()
    assert c.last_update_success is False
    assert c.fehler_in_folge == 4
    assert c.update_interval == timedelta(seconds=240)
    for _ in range(10):
        await c.async_refresh()
    assert c.update_interval == POLL_HOECHSTENS  # höchstens 10 min

    c.api.url = echte_url
    await c.async_refresh()
    assert c.last_update_success is True
    assert c.fehler_in_folge == 0
    assert c.update_interval == POLL_OHNE_PUSH
    await hass.config_entries.async_unload(eintrag.entry_id)


# ---------------------------------------------------------------- H-3: Rumpf ganz lesen, nicht nur den Puffer
class _Haeppchen:
    """Wie aiohttp.StreamReader: read(n) liefert höchstens, was gerade da ist – hier je 1000 Bytes."""

    def __init__(self, daten: bytes, stueck: int = 1000) -> None:
        self._daten = daten
        self._stueck = stueck

    async def read(self, n: int = -1) -> bytes:
        await asyncio.sleep(0)
        teil, self._daten = self._daten[: min(n, self._stueck)], self._daten[min(n, self._stueck):]
        return teil


async def test_lies_begrenzt_liest_bis_zum_ende() -> None:
    from custom_components.panoptes.api import lies_begrenzt

    daten = bytes(range(256)) * 40  # 10 240 Bytes in 11 Häppchen
    assert await lies_begrenzt(_Haeppchen(daten), 20_000) == daten
    assert await lies_begrenzt(_Haeppchen(daten), len(daten)) == daten  # genau an der Grenze
    assert await lies_begrenzt(_Haeppchen(daten), len(daten) - 1) is None  # ein Byte zu viel
    assert await lies_begrenzt(_Haeppchen(b""), 10) == b""


async def test_grosses_bild_kommt_ganz_an(hass: HomeAssistant, panoptes: FakePanoptes) -> None:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from custom_components.panoptes.api import PanoptesApi

    from .conftest import BILD, TOKEN

    panoptes.bild = BILD + b"\0" * (1536 * 1024)  # 1,5 MB: kommt über das Netz in vielen Stücken
    api = PanoptesApi(async_get_clientsession(hass), panoptes.url, TOKEN)
    inhalt, art = await api.fahrzeugbild()
    assert art == "image/png"
    assert inhalt == panoptes.bild


async def test_webhook_rumpf_in_haeppchen() -> None:
    import json as _json

    from custom_components.panoptes import webhook as wh

    class _Anfrage:
        content_length = None

        def __init__(self, roh: bytes) -> None:
            self.content = _Haeppchen(roh, 512)

    rumpf = {"v": 1, "art": "zustand", "zustand": {"felder": [{"key": f"k{i}", "titel": "x" * 40} for i in range(200)]}}
    roh = _json.dumps(rumpf).encode()
    assert len(roh) > 5000
    assert await wh._lies(_Anfrage(roh)) == rumpf  # noqa: SLF001
    assert await wh._lies(_Anfrage(b" " * (wh.MAX_GROESSE + 1))) is None  # noqa: SLF001
