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
