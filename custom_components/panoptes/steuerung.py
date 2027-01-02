"""Steuerung des Autos (Vertrag Teil E), nur Weg „Direkt“.

- Eine Entität gibt es erst, wenn der Autobildschirm Home Assistant das passende Recht gegeben hat, und sie ist neu immer
  ausgeschaltet. Das Auto prüft jeden Befehl selbst, mit denselben Sperren wie bei der Handy-App.
- Zustände kommen nur vom Auto. Nach einem Befehl behauptet keine Entität einen Erfolg; „Letzter Befehl“ trennt „gesendet“
  und „bestätigt“.
- Nie: Aufsperren, Kofferraum, Hupe, Licht, Warnblinker, Tiermodus einschalten (siehe Vertrag).
- Sonderausstattung (Lenkradheizung, Dach, Hybrid …) nur, wenn das Auto „ja“ meldet (Teil F). Ziele: ziele.py (Teil G).
- Laden, Fenster und Zusperren gibt die Integration für Sprachassistenten nicht frei.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import time
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.button import ButtonEntity
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.components.homeassistant.const import DATA_EXPOSED_ENTITIES
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.number import NumberDeviceClass, NumberMode, RestoreNumber
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.time import TimeEntity
from homeassistant.const import ATTR_TEMPERATURE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import PanoptesAnmeldungFehlt, PanoptesFehler, PanoptesNichtVorhanden
from .const import (
    DOMAIN,
    RECHT_FENSTER,
    RECHT_LADEN,
    RECHT_SERVICE,
    RECHT_STANDHEIZUNG,
    RECHT_WALLBOX,
    RECHT_ZUSPERREN,
    STEUER_RECHTE,
    ZIELE_RECHTE,
)
from .coordinator import PanoptesBasis, PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity
from .ziele import ziel_entitaeten

SPRACHASSISTENTEN = ("conversation", "cloud.alexa", "cloud.google_assistant")

# Grund aus Panoptes → verständlicher Text (exceptions in strings.json); alles andere „abgelehnt: …“
GRUND_TEXTE = {
    "auto_aus": "steuern_auto_aus",
    "auto_laeuft": "steuern_auto_laeuft",
    "nicht_im_stand": "steuern_nicht_im_stand",
    "nicht_unterstuetzt": "steuern_nicht_unterstuetzt",
    "tiermodus_aktiv": "steuern_tiermodus",
    "nur_am_auto": "steuern_nur_am_auto",
    "nicht_erlaubt": "steuern_recht",
    "ratenlimit": "steuern_zu_oft",
    "ratenlimit_cloud": "steuern_zu_oft",
    "aktion_bestaetigen": "steuern_nur_person",
}


def _fehler(schluessel: str, **platzhalter: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key=schluessel, translation_placeholders=platzhalter or None
    )


async def async_steuern(coordinator: PanoptesBasis, aktion: str, /, **werte: Any) -> dict[str, Any]:
    """Befehl senden; Ablehnung als lesbarer Fehler in HA."""
    if not isinstance(coordinator, PanoptesCoordinator):
        raise _fehler("steuern_nur_direkt")
    try:
        return await coordinator.steuern(aktion, **werte)
    except PanoptesNichtVorhanden as err:
        raise _fehler("steuern_update") from err
    except PanoptesAnmeldungFehlt as err:
        coordinator.config_entry.async_start_reauth(coordinator.hass)
        raise _fehler("aktion_fehlgeschlagen", grund=err.grund) from err
    except PanoptesFehler as err:
        if err.status is None:
            raise _fehler("steuern_offen") from err
        if schluessel := GRUND_TEXTE.get(err.grund):
            raise _fehler(schluessel) from err
        raise _fehler("aktion_fehlgeschlagen", grund=err.grund) from err


class SteuerEntity(PanoptesEntity):
    """Basis: eigenes Recht, ab Werk ausgeschaltet, Werte nur aus dem Stand des Autos."""

    coordinator: PanoptesCoordinator
    _attr_entity_registry_enabled_default = False
    _sprache = True  # False: nie für Sprachassistenten freigeben
    _ausstattung: str | None = None  # Name aus Teil F; nur bei „ja“ bedienbar

    def __init__(self, coordinator: PanoptesCoordinator, recht: str, schluessel: str) -> None:
        super().__init__(coordinator, f"st_{schluessel}")
        self._recht = recht
        self._attr_translation_key = f"st_{schluessel}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if not self._sprache and DATA_EXPOSED_ENTITIES in self.hass.data:
            for assistent in SPRACHASSISTENTEN:
                async_expose_entity(self.hass, assistent, self.entity_id, False)

    @property
    def stand(self) -> dict[str, Any]:
        return self.coordinator.data.steuerung or {}

    def _block(self, *pfad: str) -> dict[str, Any]:
        b: Any = self.stand
        for name in pfad:
            b = b.get(name) if isinstance(b, dict) else None
        return b if isinstance(b, dict) else {}

    @property
    def available(self) -> bool:
        return (
            super().available
            and self._recht in (self.stand.get("rechte") or [])
            and (self._ausstattung is None or hat(self.stand, self._ausstattung))
        )

    @property
    def auto_aus(self) -> bool | None:
        """Live aus der Telemetrie (Push), sonst aus dem letzten Stand."""
        stufe = self.coordinator.data.telemetrie.get("power_level")
        if isinstance(stufe, int) and not isinstance(stufe, bool) and stufe >= 0:
            return stufe == 0
        wert = self.stand.get("auto_aus")
        return wert if isinstance(wert, bool) else None

    async def _sende(self, aktion: str, /, **werte: Any) -> None:
        await async_steuern(self.coordinator, aktion, **werte)

    def _nur_person(self) -> None:
        """Öffnen nur, wenn HA einen Benutzer als Auslöser nennt. Automationen haben keinen."""
        if self._context is None or self._context.user_id is None:
            raise _fehler("steuern_nur_person")


def hat(stand: dict[str, Any], name: str) -> bool:
    """Teil F: nur ein sicheres „ja“ zählt."""
    return (stand.get("ausstattung") or {}).get(name) == "ja"


def _temperatur(coordinator: PanoptesCoordinator) -> dict[str, Any]:
    """``stufe`` 1–17 oder ``tempC``, je nachdem, was das Modell kennt."""
    t = (coordinator.data.steuerung or {}).get("temperatur") or {}
    if t.get("art") == "stufe":
        return {"stufe": int(coordinator.vorwahl["stufe"])}
    # Modell ohne bekannte Skala: 25 ist in der Fahrzeug-Skala neutral
    return {"tempC": int(coordinator.vorwahl["tempC"]) if t.get("art") == "grad" else 25}


# ---------------------------------------------------------------------------------------------- Klima
class Klima(SteuerEntity, ClimateEntity):
    """Klima und Standheizung. Temperatur und Dauer gelten für den nächsten Start."""

    _attr_icon = "mdi:car-seat-heater"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT_COOL]
    _attr_target_temperature_step = 1

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, RECHT_STANDHEIZUNG, "klima")

    @property
    def _grad(self) -> bool:
        return self._block("temperatur").get("art") == "grad"

    @property
    def supported_features(self) -> ClimateEntityFeature:
        f = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        # Der Surf kennt nur Stufen. Eine Gradzahl wäre dort erfunden → eigene Entität „Klimastufe“.
        return f | ClimateEntityFeature.TARGET_TEMPERATURE if self._grad else f

    @property
    def min_temp(self) -> float:
        return float(self._block("temperatur").get("min") or 17)

    @property
    def max_temp(self) -> float:
        return float(self._block("temperatur").get("max") or 33)

    @property
    def target_temperature(self) -> float | None:
        return self.coordinator.vorwahl["tempC"] if self._grad else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        zustand = self._block("fahrzeug", "klima").get("zustand")
        return {"laeuft": HVACMode.HEAT_COOL, "aus": HVACMode.OFF}.get(zustand)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "gestartet_unbestaetigt": self._block("fahrzeug", "klima").get("befohlen") is True and self.hvac_mode is None,
            "minuten": int(self.coordinator.vorwahl["minuten"]),
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._sende("klima_aus")
        else:
            await self._sende(
                "klima_an", **_temperatur(self.coordinator), minuten=int(self.coordinator.vorwahl["minuten"])
            )

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT_COOL)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (t := kwargs.get(ATTR_TEMPERATURE)) is not None:
            self.coordinator.vorwahl["tempC"] = round(t)
            self.async_write_ha_state()
        if (modus := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(modus)


class Vorwahl(SteuerEntity, RestoreNumber):
    """Klimastufe und Dauer für den nächsten Start. Ändern sendet nichts ans Auto."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_step = 1

    def __init__(
        self, coordinator: PanoptesCoordinator, schluessel: str, von: int, bis: int, icon: str, einheit: str | None
    ) -> None:
        super().__init__(coordinator, RECHT_STANDHEIZUNG, f"vorwahl_{schluessel}")
        self._wert = schluessel
        self._attr_native_min_value, self._attr_native_max_value = von, bis
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = einheit

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        alt = await self.async_get_last_number_data()
        if alt and alt.native_value is not None and self.native_min_value <= alt.native_value <= self.native_max_value:
            self.coordinator.vorwahl[self._wert] = alt.native_value

    @property
    def native_value(self) -> float:
        return self.coordinator.vorwahl[self._wert]

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.vorwahl[self._wert] = int(value)
        self.coordinator.async_update_listeners()


class Sitzheizung(SteuerEntity, SelectEntity):
    _attr_icon = "mdi:car-seat-heater"
    _attr_options = ["aus", "stufe_1", "stufe_2"]

    def __init__(self, coordinator: PanoptesCoordinator, sitz: str) -> None:
        super().__init__(coordinator, RECHT_STANDHEIZUNG, f"sitzheizung_{sitz}")
        self._sitz = sitz

    @property
    def current_option(self) -> str | None:
        stufe = self._block("fahrzeug", "sitze").get(self._sitz)
        return self._attr_options[stufe] if stufe in (0, 1, 2) else None

    async def async_select_option(self, option: str) -> None:
        await self._sende("sitzheizung", sitz=self._sitz, stufe=self._attr_options.index(option))


# ---------------------------------------------------------------------------------------------- Schalter
@dataclass(frozen=True, slots=True)
class SchalterArt:
    schluessel: str
    recht: str
    icon: str
    ist: Callable[[SteuerEntity], Any]
    setze: Callable[[SteuerEntity, bool], Awaitable[None]]
    attribute: Callable[[SteuerEntity], dict[str, Any]] = lambda _e: {}
    nur_auto_aus: bool = False


def _plan(e: SteuerEntity, **neu: Any) -> Awaitable[None]:
    return e._sende("ladeplan", einstellungen=neu)  # noqa: SLF001


def _probelauf(e: SteuerEntity) -> dict[str, Any]:
    """Ohne Erlaubnis am Auto zeigt der Ladeplan nur an, was er täte."""
    return {"nur_probelauf": e._block("ladeplan").get("freigegeben") is not True}  # noqa: SLF001


def _tag(tag: str) -> SchalterArt:
    return SchalterArt(
        f"abfahrt_{tag}", RECHT_LADEN, "mdi:calendar-clock",
        lambda e: e._block("ladeplan", "abfahrt", tag).get("an"),  # noqa: SLF001
        lambda e, an: _plan(e, abfahrt={tag: {"an": an}}), _probelauf,
    )


def _warm(feld: str, schluessel: str, icon: str) -> SchalterArt:
    # Einschalten nimmt Panoptes nur am Autobildschirm an und sagt das auch; Ausschalten geht von hier.
    return SchalterArt(
        schluessel, RECHT_LADEN, icon,
        lambda e: e._block("ladeplan", feld).get("an"),  # noqa: SLF001
        lambda e, an: _plan(e, **{feld: {**e._block("ladeplan", feld), "an": an}}),  # noqa: SLF001
    )


SCHALTER: tuple[SchalterArt, ...] = (
    SchalterArt(
        "akku_heizen", RECHT_STANDHEIZUNG, "mdi:battery-heart-variant",
        lambda e: e._block("fahrzeug").get("akku_heizen"),  # noqa: SLF001
        lambda e, an: e._sende("akku_heizen", an=an), nur_auto_aus=True,  # noqa: SLF001
    ),
    SchalterArt(
        "camping", RECHT_STANDHEIZUNG, "mdi:tent",
        lambda e: e._block("camping").get("aktiv"),  # noqa: SLF001
        lambda e, an: e._sende("camping", an=an),  # noqa: SLF001
        # Ab Werk heizt Camping nicht wirklich (Probelauf); das stellt man am Auto um.
        lambda e: {"nur_probelauf": e._block("camping").get("trockenlauf")},  # noqa: SLF001
    ),
    _tag("werktag"),
    _tag("wochenende"),
    _warm("vorklima", "warm_zur_abfahrt", "mdi:car-clock"),
    _warm("akkuwarm", "akku_warm_zur_abfahrt", "mdi:battery-clock"),
    SchalterArt(
        "sofort_laden", RECHT_LADEN, "mdi:flash",
        lambda e: e._block("ladeplan").get("sofort"),  # noqa: SLF001
        lambda e, an: e._sende("ladeplan", was="sofort" if an else "sofort_aus"), _probelauf,  # noqa: SLF001
    ),
)


class Schalter(SteuerEntity, SwitchEntity):
    def __init__(self, coordinator: PanoptesCoordinator, art: SchalterArt) -> None:
        super().__init__(coordinator, art.recht, art.schluessel)
        self._art = art
        self._attr_icon = art.icon
        self._sprache = art.recht != RECHT_LADEN

    @property
    def available(self) -> bool:
        return super().available and not (self._art.nur_auto_aus and self.auto_aus is False)

    @property
    def is_on(self) -> bool | None:
        wert = self._art.ist(self)
        return wert if isinstance(wert, bool) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._art.attribute(self)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._art.setze(self, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._art.setze(self, False)


# ---------------------------------------------------------------------------------------------- Knöpfe
KOMFORT_ICONS = {
    "temp_hoch": "mdi:thermometer-plus",
    "temp_runter": "mdi:thermometer-minus",
    "luft_hoch": "mdi:fan-plus",
    "luft_runter": "mdi:fan-minus",
    "umluft": "mdi:car-defrost-rear",
    "entfrosten_vorn_an": "mdi:car-defrost-front",
    "entfrosten_vorn_aus": "mdi:car-defrost-front",
    "entfrosten_hinten_an": "mdi:car-defrost-rear",
    "entfrosten_hinten_aus": "mdi:car-defrost-rear",
    "nur_geblaese_an": "mdi:fan",
    "nur_geblaese_aus": "mdi:fan-off",
    "lueftung_fahrer": "mdi:car-seat-cooler",
    "lueftung_beifahrer": "mdi:car-seat-cooler",
    # nur in ``komfort``, wenn die Ausstattung „ja“ ist
    "lenkrad": "mdi:steering",
    "auto_an": "mdi:fan-auto",
    "auto_aus": "mdi:fan-off",
}


class Knopf(SteuerEntity, ButtonEntity):
    """Ein Befehl mit festen Werten. ``auto``: None = egal, True = nur bei ausgeschaltetem Auto, False = nur bei wachem."""

    def __init__(
        self, coordinator: PanoptesCoordinator, recht: str, schluessel: str, icon: str, aktion: str,
        werte: Callable[[], dict[str, Any]] = dict, *, auto: bool | None = None, nur_person: bool = False,
        name: str | None = None, text: str | None = None,
    ) -> None:
        super().__init__(coordinator, recht, schluessel)
        if text:
            self._attr_translation_key = text
        if name is not None:
            self._attr_translation_placeholders = {"name": name}
        self._attr_icon = icon
        self._aktion, self._werte, self._auto, self._person = aktion, werte, auto, nur_person
        self._sprache = recht not in (RECHT_LADEN, RECHT_FENSTER, RECHT_ZUSPERREN)

    @property
    def available(self) -> bool:
        return super().available and not (self._auto is not None and self.auto_aus is (not self._auto))

    async def async_press(self) -> None:
        if self._person:
            self._nur_person()
        await self._sende(self._aktion, **self._werte())


# ---------------------------------------------------------------------------------------------- Laden
class Ladegrenze(SteuerEntity, RestoreNumber):
    """Nie für Sprachassistenten (Name und Beschreibung sagen es)."""

    _attr_icon = "mdi:battery-lock"
    _attr_native_unit_of_measurement = "%"
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, RECHT_LADEN, "ladegrenze")

    @property
    def native_min_value(self) -> float:
        return float(self._block("ladegrenze").get("min") or 50)

    @property
    def native_max_value(self) -> float:
        return float(self._block("ladegrenze").get("max") or 100)

    @property
    def native_value(self) -> float | None:
        return self._block("ladegrenze").get("prozent")  # null, solange das Auto sie nicht zurückmeldet

    async def async_set_native_value(self, value: float) -> None:
        await self._sende("ladegrenze", prozent=int(value))


class PlanZahl(SteuerEntity, RestoreNumber):
    """„Laden bis“ und Mindestladung des Ladeplans."""

    _attr_icon = "mdi:battery-charging-high"
    _attr_native_unit_of_measurement = "%"
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator, feld: str, von: int, bis: int) -> None:
        super().__init__(coordinator, RECHT_LADEN, f"plan_{feld}")
        self._feld = feld
        self._attr_native_min_value, self._attr_native_max_value = von, bis

    @property
    def native_value(self) -> float | None:
        return self._block("ladeplan").get(self._feld)

    async def async_set_native_value(self, value: float) -> None:
        await _plan(self, **{self._feld: int(value)})


class PlanModus(SteuerEntity, SelectEntity):
    _attr_icon = "mdi:calendar-sync"
    _attr_options = ["aus", "guenstig", "zeitfenster"]
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, RECHT_LADEN, "plan_modus")

    @property
    def current_option(self) -> str | None:
        modus = self._block("ladeplan").get("modus")
        return modus if modus in self._attr_options else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return _probelauf(self)

    async def async_select_option(self, option: str) -> None:
        await _plan(self, modus=option)


class Abfahrtszeit(SteuerEntity, TimeEntity):
    _attr_icon = "mdi:clock-start"
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator, tag: str) -> None:
        super().__init__(coordinator, RECHT_LADEN, f"abfahrtszeit_{tag}")
        self._tag = tag

    @property
    def native_value(self) -> time | None:
        try:
            return time.fromisoformat(str(self._block("ladeplan", "abfahrt", self._tag).get("zeit")))
        except ValueError:
            return None

    async def async_set_value(self, value: time) -> None:
        await _plan(self, abfahrt={self._tag: {"zeit": value.strftime("%H:%M")}})


def _ladepunkte(coordinator: PanoptesCoordinator) -> list[dict[str, Any]]:
    w = (coordinator.data.steuerung or {}).get("wallbox")
    l = w.get("ladepunkte") if isinstance(w, dict) else None
    return [p for p in l or [] if isinstance(p, dict) and p.get("id")]


class Ladestrom(SteuerEntity, RestoreNumber):
    _attr_device_class = NumberDeviceClass.CURRENT
    _attr_native_unit_of_measurement = "A"
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: PanoptesCoordinator, punkt: dict[str, Any]) -> None:
        self._punkt = str(punkt["id"])
        super().__init__(coordinator, RECHT_WALLBOX, f"ladestrom_{self._punkt}")
        self._attr_translation_key = "st_ladestrom"
        self._attr_translation_placeholders = {"name": str(punkt.get("titel") or "Wallbox")}
        self._attr_native_min_value = float(punkt["strom"]["min"])
        self._attr_native_max_value = float(punkt["strom"]["max"])

    @property
    def native_value(self) -> float | None:
        return next((p.get("stromA") for p in _ladepunkte(self.coordinator) if str(p["id"]) == self._punkt), None)

    async def async_set_native_value(self, value: float) -> None:
        await self._sende("wallbox", was="strom", strom=int(value), ladepunkt=self._punkt)


class HybridModus(SteuerEntity, SelectEntity):
    """Elektro oder Hybrid. Nur im Stand; das Auto bestätigt den Wechsel nicht."""

    _attr_icon = "mdi:engine"
    _attr_options = ["ev", "hev"]
    _ausstattung = "hybrid"
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, RECHT_LADEN, "hybrid_modus")

    @property
    def current_option(self) -> str | None:
        modus = self._block("hybrid").get("modus")
        return modus if modus in self._attr_options else None

    async def async_select_option(self, option: str) -> None:
        await self._sende("hybrid", was=option)


class Zielladung(SteuerEntity, RestoreNumber):
    """Akkustand, den ein Hybrid während der Fahrt hält. Nicht die Ladegrenze."""

    _attr_icon = "mdi:battery-sync"
    _attr_native_unit_of_measurement = "%"
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _ausstattung = "hybrid"
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, RECHT_LADEN, "zielladung")

    @property
    def native_min_value(self) -> float:
        return float(self._block("hybrid").get("min") or 15)

    @property
    def native_max_value(self) -> float:
        return float(self._block("hybrid").get("max") or 70)

    @property
    def native_value(self) -> float | None:
        return self._block("hybrid").get("zielladung")

    async def async_set_native_value(self, value: float) -> None:
        await self._sende("hybrid", was="zielladung", prozent=int(value))


# ---------------------------------------------------------------------------------------------- Fenster
FENSTER = {"vl": "lf", "vr": "rf", "hl": "lr", "hr": "rr"}
DACH = {"dach": "schiebedach", "rollo": "sonnenrollo"}  # Name im Vertrag → Ausstattung


class Fenster(SteuerEntity, CoverEntity):
    """Öffnen nur durch eine Person in Home Assistant, Schließen auch durch Automationen; beides nur im Stand."""

    _attr_device_class = CoverDeviceClass.WINDOW
    _attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
    _sprache = False

    def __init__(self, coordinator: PanoptesCoordinator, fenster: str) -> None:
        super().__init__(coordinator, RECHT_FENSTER, f"fenster_{fenster}")
        self._fenster = fenster
        self._ausstattung = DACH.get(fenster)
        if fenster == "rollo":
            self._attr_device_class = CoverDeviceClass.SHADE

    @property
    def is_closed(self) -> bool | None:
        if self._fenster in DACH:
            return None  # die Stellung meldet das Auto nicht
        felder = FENSTER.values() if self._fenster == "alle" else (FENSTER[self._fenster],)
        offen = [self.coordinator.data.telemetrie.get(f"window_open_{f}") for f in felder]
        if any(o is True for o in offen):
            return False
        return True if all(o is False for o in offen) else None

    async def async_open_cover(self, **kwargs: Any) -> None:
        self._nur_person()
        await self._sende("fenster", fenster=self._fenster, ziel="auf", bestaetigt=True)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._sende("fenster", fenster=self._fenster, ziel="zu")


# ---------------------------------------------------------------------------------------------- Lesen
@dataclass(frozen=True, slots=True)
class LeseArt:
    schluessel: str
    recht: str
    icon: str
    wert: Callable[[SteuerEntity], Any]
    einheit: str | None = None
    klasse: SensorDeviceClass | None = None
    attribute: Callable[[SteuerEntity], dict[str, Any]] = lambda _e: {}


def _naechster(e: SteuerEntity) -> dict[str, Any]:
    termine = [t for t in e._block("service").get("termine") or [] if isinstance(t, dict)]  # noqa: SLF001
    mit = [t for t in termine if isinstance(t.get("restTage"), int)]
    return min(mit, key=lambda t: t["restTage"], default={})


LESEN: tuple[LeseArt, ...] = (
    LeseArt("service_tage", RECHT_SERVICE, "mdi:car-wrench",
            lambda e: e._block("service", "auto").get("restTage"), UnitOfTime.DAYS),  # noqa: SLF001
    LeseArt("service_km", RECHT_SERVICE, "mdi:car-wrench",
            lambda e: e._block("service", "auto").get("restKm"), "km", SensorDeviceClass.DISTANCE),  # noqa: SLF001
    LeseArt("termin_tage", RECHT_SERVICE, "mdi:calendar-alert",
            lambda e: _naechster(e).get("restTage"), UnitOfTime.DAYS, None,
            lambda e: {"name": _naechster(e).get("name"),
                       "termine": e._block("service").get("termine") or []}),  # noqa: SLF001
    LeseArt("fahrten_woche_km", RECHT_SERVICE, "mdi:map-marker-path",
            lambda e: e._block("fahrten", "woche").get("km"), "km", SensorDeviceClass.DISTANCE,  # noqa: SLF001
            lambda e: {k: e._block("fahrten", "woche").get(k) for k in ("fahrten", "kwh", "kw", "jahr")}),  # noqa: SLF001
)


class LeseSensor(SteuerEntity, SensorEntity):
    def __init__(self, coordinator: PanoptesCoordinator, art: LeseArt) -> None:
        super().__init__(coordinator, art.recht, art.schluessel)
        self._art = art
        self._attr_icon = art.icon
        self._attr_native_unit_of_measurement = art.einheit
        self._attr_device_class = art.klasse
        if art.einheit:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> Any:
        return self._art.wert(self)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._art.attribute(self)


class Tiermodus(SteuerEntity, BinarySensorEntity):
    """Nur ansehen. Ein- und ausschalten muss ihn ein Mensch am Auto oder am Handy."""

    _attr_icon = "mdi:paw"

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, RECHT_STANDHEIZUNG, "tiermodus")

    @property
    def is_on(self) -> bool | None:
        wert = self._block("tiermodus").get("aktiv")
        return wert if isinstance(wert, bool) else None


class SteuerungStatus(PanoptesEntity, SensorEntity):
    """Diagnose: Kann Home Assistant steuern, fehlt das Recht, oder braucht Panoptes ein Update?"""

    coordinator: PanoptesCoordinator
    _attr_translation_key = "st_status"
    _attr_icon = "mdi:car-cog"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["bereit", "kein_recht", "update_noetig", "nicht_lesbar"]

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "st_status")

    @property
    def native_value(self) -> str:
        c = self.coordinator
        if c.data.steuerung is not None or c.data.ziele is not None:
            return "bereit"
        if not (STEUER_RECHTE | ZIELE_RECHTE).intersection(c.rechte or []):
            return "kein_recht"
        return "update_noetig" if c.steuerung_fehlt_seit or c.ziele_fehlt_seit else "nicht_lesbar"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"rechte": sorted((STEUER_RECHTE | ZIELE_RECHTE).intersection(self.coordinator.rechte or []))}


class LetzterBefehl(SteuerEntity, SensorEntity):
    """„Gesendet“ heißt: Panoptes hat ihn angenommen. „Bestätigt“ nur, wenn das Auto die Wirkung zurückgemeldet hat."""

    _attr_icon = "mdi:car-info"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["gesendet", "bestaetigt", "abgelehnt", "offen"]

    def __init__(self, coordinator: PanoptesCoordinator, recht: str) -> None:
        super().__init__(coordinator, recht, "letzter_befehl")

    @property
    def available(self) -> bool:
        return True  # gerade dann wichtig, wenn das Auto nicht antwortet

    @property
    def native_value(self) -> str | None:
        b = self.coordinator.letzter_befehl
        return b["ergebnis"] if b else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self.coordinator.letzter_befehl or {}
        return {k: b.get(k) for k in ("aktion", "grund", "zeit")}


# ---------------------------------------------------------------------------------------------- Anlegen
def _entitaeten(c: PanoptesCoordinator, plattform: str) -> Iterator[tuple[str, Callable[[], Entity]]]:
    """(Schlüssel, Bau) für alles, was die Rechte und das Auto jetzt hergeben."""
    stand = c.data.steuerung or {}
    rechte = set(stand.get("rechte") or [])
    klima, laden, wallbox = (r in rechte for r in (RECHT_STANDHEIZUNG, RECHT_LADEN, RECHT_WALLBOX))
    if plattform == "climate" and klima:
        yield "klima", lambda: Klima(c)
    elif plattform == "cover" and RECHT_FENSTER in rechte:
        for f in ("alle", *FENSTER, *(d for d, name in DACH.items() if hat(stand, name))):
            yield f, lambda f=f: Fenster(c, f)
    elif plattform == "time" and laden:
        for tag in ("werktag", "wochenende"):
            yield tag, lambda tag=tag: Abfahrtszeit(c, tag)
    elif plattform == "switch":
        for s in SCHALTER:
            if s.recht in rechte:
                yield s.schluessel, lambda s=s: Schalter(c, s)
    elif plattform == "select":
        if klima:
            for sitz in ("fahrer", "beifahrer"):
                yield sitz, lambda sitz=sitz: Sitzheizung(c, sitz)
        if laden:
            yield "modus", lambda: PlanModus(c)
            if hat(stand, "hybrid"):
                yield "hybrid", lambda: HybridModus(c)
    elif plattform == "number":
        if klima:
            yield "minuten", lambda: Vorwahl(c, "minuten", 5, 30, "mdi:timer-outline", UnitOfTime.MINUTES)
            if (stand.get("temperatur") or {}).get("art") == "stufe":
                yield "stufe", lambda: Vorwahl(c, "stufe", 1, 17, "mdi:thermometer", None)
        if laden:
            yield "grenze", lambda: Ladegrenze(c)
            yield "ziel", lambda: PlanZahl(c, "ziel", 20, 100)
            yield "mindest", lambda: PlanZahl(c, "mindestladung", 0, 80)
            if hat(stand, "hybrid"):
                yield "zielladung", lambda: Zielladung(c)
        if wallbox:
            for p in _ladepunkte(c):
                s = p.get("strom")
                if isinstance(s, dict) and s.get("min") is not None and s.get("max") is not None:
                    yield f"strom_{p['id']}", lambda p=p: Ladestrom(c, p)
    elif plattform == "binary_sensor" and klima:
        yield "tiermodus", lambda: Tiermodus(c)
    elif plattform == "sensor":
        yield "status", lambda: SteuerungStatus(c)
        for a in LESEN:
            if a.recht in rechte:
                yield a.schluessel, lambda a=a: LeseSensor(c, a)
        if rechte & (STEUER_RECHTE - {RECHT_SERVICE}):
            yield "letzter", lambda: LetzterBefehl(c, sorted(rechte & STEUER_RECHTE)[0])
    elif plattform == "button":
        if klima:
            def entfrosten() -> dict[str, Any]:
                return {**_temperatur(c), "minuten": max(10, int(c.vorwahl["minuten"]))}

            yield "entfrosten", lambda: Knopf(c, RECHT_STANDHEIZUNG, "entfrosten", "mdi:car-defrost-front",
                                              "vorheizen_entfrosten", entfrosten, auto=True)
            yield "entfrosten_aus", lambda: Knopf(c, RECHT_STANDHEIZUNG, "entfrosten_aus", "mdi:car-defrost-front",
                                                  "vorheizen_entfrosten", lambda: {"was": "aus"})
            yield "stopp", lambda: Knopf(c, RECHT_STANDHEIZUNG, "heizen_stoppen", "mdi:radiator-off", "heizen_stoppen")
            for was in stand.get("komfort") or []:
                if was in KOMFORT_ICONS:  # unbekannte Namen einer neueren Panoptes-Version legt HA nicht an
                    yield was, lambda was=was: Knopf(
                        c, RECHT_STANDHEIZUNG, f"komfort_{was}", KOMFORT_ICONS[was], "komfort", lambda: {"was": was},
                        auto=None if was.startswith("lueftung_") else False)
        if laden:
            yield "weiter", lambda: Knopf(c, RECHT_LADEN, "plan_weiter", "mdi:play-circle-outline", "ladeplan",
                                          lambda: {"was": "weiter"})
        if RECHT_ZUSPERREN in rechte:
            yield "zusperren", lambda: Knopf(c, RECHT_ZUSPERREN, "zusperren", "mdi:car-door-lock", "zusperren", auto=True)
        if RECHT_FENSTER in rechte:
            yield "spalt", lambda: Knopf(c, RECHT_FENSTER, "fenster_spalt", "mdi:car-door", "fenster",
                                         lambda: {"fenster": "alle", "ziel": "spalt", "bestaetigt": True}, nur_person=True)
        if wallbox:
            for p in _ladepunkte(c):
                for was, icon in (("start", "mdi:ev-station"), ("stop", "mdi:power-plug-off")):
                    yield f"wallbox_{was}_{p['id']}", lambda p=p, was=was, icon=icon: Knopf(
                        c, RECHT_WALLBOX, f"wallbox_{was}_{p['id']}", icon, "wallbox",
                        lambda: {"was": was, "ladepunkt": str(p["id"])},
                        name=str(p.get("titel") or "Wallbox"), text=f"st_wallbox_{was}")


def steuerung_anlegen(
    entry: PanoptesConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback, plattform: str
) -> None:
    """Entitäten anlegen, sobald das Recht da ist (auch nachträglich). Webhook-Weg: nie."""
    coordinator = entry.runtime_data
    if not isinstance(coordinator, PanoptesCoordinator):
        return
    da: set[str] = set()

    @callback
    def nachsehen() -> None:
        alle = (*_entitaeten(coordinator, plattform), *ziel_entitaeten(coordinator, plattform))
        neu = [(k, bau) for k, bau in alle if k not in da]
        if neu:
            da.update(k for k, _ in neu)
            async_add_entities([bau() for _, bau in neu])

    nachsehen()
    entry.async_on_unload(coordinator.async_add_listener(nachsehen))
