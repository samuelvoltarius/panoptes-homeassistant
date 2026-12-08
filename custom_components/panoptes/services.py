"""Dienste: Ruhezeit, Regel ausführen, Entitäten auf die Alltagswerte beschränken.

Regel A: Es gibt bewusst KEINEN Dienst für Klima, Schloss, Fenster, Hupe oder Licht.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import entity_registry as er

from .api import PanoptesFehler
from .auswahl import geregelt, standard_an
from .const import DOMAIN
from .coordinator import PanoptesCoordinator

ATTR_EINTRAG = "config_entry_id"

SCHEMA_RUHEZEIT = vol.Schema(
    {
        vol.Required(ATTR_EINTRAG): cv.string,
        vol.Required("minuten"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
    }
)
SCHEMA_REGEL = vol.Schema(
    {vol.Required(ATTR_EINTRAG): cv.string, vol.Required("regel_id"): cv.string}
)
SCHEMA_ALLTAG = vol.Schema(
    {vol.Required(ATTR_EINTRAG): cv.string, vol.Optional("rueckgaengig", default=False): cv.boolean}
)


def auf_alltag(hass: HomeAssistant, eintrag_id: str, rueckgaengig: bool = False) -> dict[str, Any]:
    """U-15 für bestehende Installationen: neue Standards gelten in HA nur für neu angelegte Entitäten.

    Schaltet eingeschaltete Panoptes-Entitäten außerhalb der Alltagswerte aus (``disabled_by=integration``).
    Von Hand ausgeschaltete Entitäten bleiben unberührt. ``rueckgaengig`` schaltet alle wieder ein, die die
    Integration ausgeschaltet hat (durch diesen Dienst oder ab Werk), nie die von Hand ausgeschalteten.
    Jede einzelne lässt sich auch in HA wieder einschalten.
    """
    eintrag = hass.config_entries.async_get_entry(eintrag_id)
    if eintrag is None or eintrag.domain != DOMAIN:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="eintrag_unbekannt")
    basis = eintrag.unique_id or eintrag.entry_id
    reg = er.async_get(hass)
    n = 0
    for e in er.async_entries_for_config_entry(reg, eintrag.entry_id):
        schluessel = str(e.unique_id)[len(basis) + 1:] if str(e.unique_id).startswith(basis + "_") else ""
        if not schluessel or not geregelt(schluessel) or standard_an(schluessel):
            continue
        if rueckgaengig and e.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
            reg.async_update_entity(e.entity_id, disabled_by=None)
            n += 1
        elif not rueckgaengig and e.disabled_by is None:
            reg.async_update_entity(e.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
            n += 1
    return {"eingeschaltet" if rueckgaengig else "ausgeschaltet": n}


def _coordinator(hass: HomeAssistant, eintrag_id: str) -> PanoptesCoordinator:
    eintrag = hass.config_entries.async_get_entry(eintrag_id)
    if eintrag is None or eintrag.domain != DOMAIN:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="eintrag_unbekannt")
    if eintrag.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="eintrag_nicht_geladen")
    return eintrag.runtime_data


async def _ausfuehren(coordinator: PanoptesCoordinator, aktion: str, /, **werte: Any) -> None:
    try:
        await coordinator.aktion(aktion, **werte)
    except PanoptesFehler as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="aktion_fehlgeschlagen",
            translation_placeholders={"grund": err.grund},
        ) from err


def async_registriere_dienste(hass: HomeAssistant) -> None:
    async def ruhezeit(call: ServiceCall) -> None:
        c = _coordinator(hass, call.data[ATTR_EINTRAG])
        await _ausfuehren(c, "ruhezeit", minuten=call.data["minuten"])
        await c.async_request_refresh()

    async def regel_ausfuehren(call: ServiceCall) -> None:
        c = _coordinator(hass, call.data[ATTR_EINTRAG])
        regel_id = call.data["regel_id"]
        regel = next((r for r in c.data.regeln if str(r.get("id")) == regel_id), None)
        if regel is None or regel.get("ausloesbar") is not True:
            # Regel A: Regeln mit Fahrzeugaktion lösen wir nie aus, auch nicht per Dienst.
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="regel_nicht_ausloesbar"
            )
        await _ausfuehren(c, "regel", id=regel_id)

    async def alltag(call: ServiceCall) -> ServiceResponse:
        ergebnis = auf_alltag(hass, call.data[ATTR_EINTRAG], call.data["rueckgaengig"])
        eintrag = hass.config_entries.async_get_entry(call.data[ATTR_EINTRAG])
        if eintrag is not None and eintrag.state is ConfigEntryState.LOADED:
            # ausgeschaltete Entitäten verschwinden erst nach Neuladen, eingeschaltete erscheinen erst dann
            hass.config_entries.async_schedule_reload(eintrag.entry_id)
        return ergebnis

    hass.services.async_register(DOMAIN, "ruhezeit", ruhezeit, schema=SCHEMA_RUHEZEIT)
    hass.services.async_register(
        DOMAIN, "auf_alltag_beschraenken", alltag, schema=SCHEMA_ALLTAG,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, "regel_ausfuehren", regel_ausfuehren, schema=SCHEMA_REGEL)
