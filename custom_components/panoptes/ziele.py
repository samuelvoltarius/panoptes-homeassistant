"""Ziele und Navigation (Vertrag Teil G), nur Weg „Direkt“.

- Am Auto erscheint eine Karte, dort startet der Tipp die Navigation. Nur mit dem Schalter am Auto „Ziele von meinen Geräten
  gleich starten“ geht es ohne Tipp, und auch dann nur im Stand und ohne laufende Navigation. Das entscheidet das Auto.
- Eine mehrdeutige Adresse rät niemand: Der Dienst gibt die Treffer zurück.
- Home Assistant bekommt Namen gespeicherter Ziele, nie ihre Lage und nie die Position des Autos.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import Entity

from .api import PanoptesAnmeldungFehlt, PanoptesFehler, PanoptesNichtVorhanden
from .const import DOMAIN
from .coordinator import PanoptesBasis, PanoptesCoordinator
from .entity import PanoptesEntity

GRUND_TEXTE = {
    "mehrdeutig": "ziel_mehrdeutig",
    "nicht_gefunden": "ziel_nicht_gefunden",
    "ort_unbekannt": "ziel_ort_unbekannt",
    "geschuetzt": "ziel_geschuetzt",
    "name_vergeben": "ziel_name_vergeben",
    "keine_fuehrung": "ziel_keine_fuehrung",
    "nicht_im_stand": "steuern_nicht_im_stand",
    "nicht_erlaubt": "steuern_recht",
    "zu_oft": "steuern_zu_oft",
    "kein_planer": "ziel_kein_planer",
    "planer_verbinden": "ziel_kein_planer",
    "keine_position": "ziel_keine_position",
    "laeuft_schon": "ziel_laeuft_schon",
    "kein_netz": "ziel_kein_netz",
}
STATUS = [
    "keiner", "wird_berechnet", "wartet", "angekommen", "angenommen", "abgelehnt", "gestartet", "ersetzt", "fehler",
]


def _fehler(schluessel: str, **platzhalter: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key=schluessel, translation_placeholders=platzhalter or None
    )


def _treffer(err: PanoptesFehler) -> list[dict[str, Any]]:
    liste = err.daten.get("treffer")
    return [t for t in liste if isinstance(t, dict)] if isinstance(liste, list) else []


async def _sende(
    coordinator: PanoptesBasis, aktion: str, /, mit_antwort: bool = False, **werte: Any
) -> dict[str, Any]:
    """Eine Aktion nach Teil G. ``mit_antwort``: „mehrdeutig“ kommt als Antwort mit Treffern statt als Fehler."""
    if not isinstance(coordinator, PanoptesCoordinator):
        raise _fehler("steuern_nur_direkt")
    try:
        return await coordinator.ziele_aktion(aktion, **werte)
    except PanoptesNichtVorhanden as err:
        raise _fehler("steuern_update") from err
    except PanoptesAnmeldungFehlt as err:
        coordinator.config_entry.async_start_reauth(coordinator.hass)
        raise _fehler("aktion_fehlgeschlagen", grund=err.grund) from err
    except PanoptesFehler as err:
        if err.status is None:
            raise _fehler("steuern_offen") from err
        if err.grund == "mehrdeutig":
            treffer = _treffer(err)
            if mit_antwort:
                return {"gesendet": False, "bestaetigt": False, "grund": "mehrdeutig",
                        "stelle": err.daten.get("stelle"), "treffer": treffer}
            namen = "; ".join(str(t.get("zusatz") or t.get("name")) for t in treffer)
            raise _fehler("ziel_mehrdeutig", treffer=namen) from err
        if schluessel := GRUND_TEXTE.get(err.grund):
            raise _fehler(schluessel) from err
        raise _fehler("aktion_fehlgeschlagen", grund=err.grund) from err


# ---------------------------------------------------------------------------------------------- Dienste
def _orte(coordinator: PanoptesBasis) -> list[dict[str, Any]]:
    ziele = coordinator.data.ziele if isinstance(coordinator, PanoptesCoordinator) else None
    liste = (ziele or {}).get("orte")
    return [o for o in liste if isinstance(o, dict) and o.get("id") and o.get("name")] if isinstance(liste, list) else []


def ort_id(coordinator: PanoptesBasis, favorit: str) -> str:
    """Kennung oder Name eines gespeicherten Ziels → Kennung. Doppelte Namen gelten als unbekannt (nie raten)."""
    orte = _orte(coordinator)
    if any(o["id"] == favorit for o in orte):
        return favorit
    passend = [o["id"] for o in orte if str(o["name"]).strip().casefold() == favorit.strip().casefold()]
    if len(passend) != 1:
        raise _fehler("ziel_ort_unbekannt")
    return str(passend[0])


def punkt(hass: HomeAssistant, coordinator: PanoptesBasis, d: dict[str, Any]) -> dict[str, Any]:
    """Felder eines Ziels (Dienst) → Punkt nach Teil G. Das Schema hat geprüft, dass genau eine Art angegeben ist."""
    if "favorit" in d:
        return {"ort_id": ort_id(coordinator, d["favorit"])}
    if "adresse" in d:
        return {"adresse": d["adresse"]}
    name = d.get("name")
    if "zone" in d:
        zone = hass.states.get(d["zone"])
        lat, lon = (zone.attributes.get(k) for k in ("latitude", "longitude")) if zone else (None, None)
        if lat is None or lon is None:
            raise _fehler("ziel_zone")
        p = {"lat": lat, "lon": lon}
        name = name or zone.name
    else:
        p = {"lat": d["latitude"], "lon": d["longitude"]}
    return {**p, "name": str(name)[:80]} if name else p


async def ziel_senden(
    hass: HomeAssistant, coordinator: PanoptesBasis, d: dict[str, Any], mit_antwort: bool
) -> dict[str, Any]:
    ziel = punkt(hass, coordinator, d)
    zwischen = [punkt(hass, coordinator, z) for z in d.get("zwischenstopps", [])]
    antwort = await _sende(coordinator, "senden", mit_antwort, ziel=ziel, zwischenziele=zwischen)
    return antwort if "grund" in antwort else {k: antwort.get(k) for k in ("gesendet", "bestaetigt", "status")}


async def ziel_speichern(
    hass: HomeAssistant, coordinator: PanoptesBasis, d: dict[str, Any], mit_antwort: bool
) -> dict[str, Any]:
    p = punkt(hass, coordinator, d)
    antwort = await _sende(coordinator, "speichern", mit_antwort, **{**p, "name": d["name"]})
    return antwort if "grund" in antwort else {k: antwort.get(k) for k in ("bestaetigt", "id", "name")}


async def ziel_loeschen(coordinator: PanoptesBasis, favorit: str) -> None:
    await _sende(coordinator, "loeschen", id=ort_id(coordinator, favorit), bestaetigt=True)


async def navigation_beenden(coordinator: PanoptesBasis) -> None:
    await _sende(coordinator, "beenden")


# ---------------------------------------------------------------------------------------------- Entitäten
class ZielEntity(PanoptesEntity):
    """Basis: nur mit dem Recht „Ziel senden“, ab Werk ausgeschaltet."""

    coordinator: PanoptesCoordinator
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: PanoptesCoordinator, schluessel: str) -> None:
        super().__init__(coordinator, f"st_{schluessel}")
        self._attr_translation_key = f"st_{schluessel}"

    @property
    def stand(self) -> dict[str, Any]:
        return self.coordinator.data.ziele or {}

    @property
    def available(self) -> bool:
        return super().available and (self.stand.get("darf") or {}).get("senden") is True


class Favorit(ZielEntity, SelectEntity):
    """Auswahl für den Knopf „Ins Auto schicken“. Auswählen allein sendet nichts."""

    _attr_icon = "mdi:map-marker-star"

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "ziel_favorit")

    def _namen(self) -> dict[str, str]:
        namen: dict[str, str] = {}
        for o in _orte(self.coordinator):
            name, n = str(o["name"]), 2
            while name in namen:
                name, n = f"{o['name']} ({n})", n + 1
            namen[name] = str(o["id"])
        return namen

    @property
    def options(self) -> list[str]:
        return list(self._namen())

    @property
    def current_option(self) -> str | None:
        gewaehlt = (self.coordinator.ziel_wahl or {}).get("ort_id")
        return next((n for n, i in self._namen().items() if i == gewaehlt), None)

    async def async_select_option(self, option: str) -> None:
        self.coordinator.ziel_wahl = {"ort_id": self._namen()[option]}
        self.coordinator.async_update_listeners()


class Adresse(ZielEntity, TextEntity):
    """Adresse für den Knopf „Ins Auto schicken“. Nach dem Senden ist das Feld wieder leer."""

    _attr_icon = "mdi:map-search"
    _attr_native_min = 0
    _attr_native_max = 80

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "ziel_adresse")

    @property
    def native_value(self) -> str:
        return (self.coordinator.ziel_wahl or {}).get("adresse", "")

    async def async_set_value(self, value: str) -> None:
        self.coordinator.ziel_wahl = {"adresse": value.strip()} if value.strip() else None
        self.coordinator.async_update_listeners()


class Senden(ZielEntity, ButtonEntity):
    """Schickt, was zuletzt gewählt wurde: Favorit oder Adresse."""

    _attr_icon = "mdi:car-arrow-right"

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "ziel_senden")

    async def async_press(self) -> None:
        if not (wahl := self.coordinator.ziel_wahl):
            raise _fehler("ziel_keine_wahl")
        await _sende(self.coordinator, "senden", ziel=wahl, zwischenziele=[])
        self.coordinator.ziel_wahl = None
        self.coordinator.async_update_listeners()


class Beenden(ZielEntity, ButtonEntity):
    _attr_icon = "mdi:navigation-variant-outline"

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "navigation_beenden")

    async def async_press(self) -> None:
        await navigation_beenden(self.coordinator)


class ZielStatus(ZielEntity, SensorEntity):
    """Was aus dem zuletzt von hier gesendeten Ziel wurde. Ohne Namen und Ort."""

    _attr_icon = "mdi:map-marker-check"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUS

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "ziel_status")

    @property
    def native_value(self) -> str | None:
        status = (self.stand.get("ziel") or {}).get("status")
        return status if status in STATUS else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ziel = self.stand.get("ziel") or {}
        return {
            "grund": ziel.get("grund"),
            "km": ziel.get("km"),
            "navigation": (self.stand.get("fuehrung") or {}).get("zustand"),
            "startet_ohne_tipp": self.stand.get("gleichStarten"),
        }


ENTITAETEN: dict[str, tuple[type[ZielEntity], ...]] = {
    "select": (Favorit,),
    "text": (Adresse,),
    "button": (Senden, Beenden),
    "sensor": (ZielStatus,),
}


def ziel_entitaeten(c: PanoptesCoordinator, plattform: str) -> Iterator[tuple[str, Callable[[], Entity]]]:
    if ((c.data.ziele or {}).get("darf") or {}).get("senden") is True:
        for klasse in ENTITAETEN.get(plattform, ()):
            yield f"ziel_{klasse.__name__}", lambda klasse=klasse: klasse(c)
