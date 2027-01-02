"""Dienste: Ruhezeit, Regel ausführen, Entitäten auf die Alltagswerte beschränken.

Es gibt bewusst keinen Dienst für Aufsperren, Kofferraum, Hupe oder Licht. Klima, Laden und Fenster: Entitäten in steuerung.py,
Ziele: ziele.py.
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
from .ziele import navigation_beenden, ziel_loeschen, ziel_senden, ziel_speichern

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
NAME = vol.All(cv.string, vol.Length(min=1, max=80))
ADRESSE = vol.All(cv.string, vol.Length(min=3, max=80))


def _genau_eines(d: dict[str, Any]) -> dict[str, Any]:
    """Ein Ziel ist entweder Favorit, Adresse, Zone oder ein Punkt mit Koordinaten."""
    if ("latitude" in d) != ("longitude" in d):
        raise vol.Invalid("latitude und longitude gehören zusammen")
    if sum(k in d for k in ("favorit", "adresse", "zone", "latitude")) != 1:
        raise vol.Invalid("Genau eines angeben: favorit, adresse, zone oder latitude und longitude")
    return d


_ORT = {
    vol.Optional("adresse"): ADRESSE,
    vol.Optional("zone"): cv.entity_domain("zone"),
    vol.Optional("latitude"): cv.latitude,
    vol.Optional("longitude"): cv.longitude,
}
_ZIEL = {**_ORT, vol.Optional("favorit"): NAME, vol.Optional("name"): NAME}
SCHEMA_ZIEL = vol.All(
    vol.Schema(
        {
            vol.Required(ATTR_EINTRAG): cv.string,
            **_ZIEL,
            vol.Optional("zwischenstopps", default=list): vol.All(
                cv.ensure_list, [vol.All(vol.Schema(_ZIEL), _genau_eines)], vol.Length(max=5)
            ),
        }
    ),
    _genau_eines,
)
SCHEMA_SPEICHERN = vol.All(
    vol.Schema(
        {vol.Required(ATTR_EINTRAG): cv.string, vol.Required("name"): vol.All(cv.string, vol.Length(min=1, max=64)), **_ORT}
    ),
    _genau_eines,
)
SCHEMA_LOESCHEN = vol.Schema(
    {vol.Required(ATTR_EINTRAG): cv.string, vol.Required("favorit"): NAME, vol.Required("bestaetigt"): cv.boolean}
)
SCHEMA_BEENDEN = vol.Schema({vol.Required(ATTR_EINTRAG): cv.string})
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

    async def ziel(call: ServiceCall) -> ServiceResponse:
        return await ziel_senden(hass, _coordinator(hass, call.data[ATTR_EINTRAG]), call.data, call.return_response)

    async def speichern(call: ServiceCall) -> ServiceResponse:
        return await ziel_speichern(hass, _coordinator(hass, call.data[ATTR_EINTRAG]), call.data, call.return_response)

    async def loeschen(call: ServiceCall) -> None:
        c = _coordinator(hass, call.data[ATTR_EINTRAG])
        if call.data["bestaetigt"] is not True or call.context.user_id is None:
            # Löschen braucht ein ausdrückliches Ja einer Person, Automationen dürfen es nicht.
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="ziel_loeschen_ja")
        await ziel_loeschen(c, call.data["favorit"])

    async def beenden(call: ServiceCall) -> None:
        await navigation_beenden(_coordinator(hass, call.data[ATTR_EINTRAG]))

    hass.services.async_register(
        DOMAIN, "ziel_senden", ziel, schema=SCHEMA_ZIEL, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, "ziel_speichern", speichern, schema=SCHEMA_SPEICHERN, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, "ziel_loeschen", loeschen, schema=SCHEMA_LOESCHEN)
    hass.services.async_register(DOMAIN, "navigation_beenden", beenden, schema=SCHEMA_BEENDEN)
    hass.services.async_register(DOMAIN, "ruhezeit", ruhezeit, schema=SCHEMA_RUHEZEIT)
    hass.services.async_register(
        DOMAIN, "auf_alltag_beschraenken", alltag, schema=SCHEMA_ALLTAG,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, "regel_ausfuehren", regel_ausfuehren, schema=SCHEMA_REGEL)
