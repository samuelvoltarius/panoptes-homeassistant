"""Sensoren: Telemetrie generisch aus dem Feld-Katalog + Wächter, Gesundheit, F1-Stufe."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from homeassistant.util import dt as dt_util

from .const import (
    CONF_WALLBOX,
    F1_STUFEN,
    FELD_REICHWEITE,
    FELD_VERBRAUCH_50KM,
    GANG_WERTE,
    GESUNDHEIT_ZUSTAENDE,
    REICHWEITE_MAX_KM,
    VERBRAUCH_50KM_BEREICH,
    WAECHTER_ZUSTAENDE,
)
from .auswahl import verwaiste_felder
from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .daten import DATEN_SENSOREN, DatenSensor
from .entity import PanoptesEntity
from .namen import anzeige_stellen, plausibel, runde, uebersetzungs_schluessel
from .steuerung import steuerung_anlegen

# Ortsdaten nie als Sensor – Position gibt es nur als device_tracker mit doppelter Zustimmung.
NIE_ALS_SENSOR = frozenset({"lat", "lon", "elevation", "heading", "vin"})

# U-15: Text-Werte ohne Einheit zeigen „–“, wenn Panoptes sie gerade nicht meldet (z. B. außerhalb des Ladens).
# Zahlen, Zeitpunkte und Auswahl-Werte kann HA nicht als „–“ zeigen; dort steht „Unbekannt“.
STRICH = "–"


def _klasse(text: Any) -> SensorDeviceClass | None:
    try:
        klasse = SensorDeviceClass(str(text))
    except ValueError:
        return None
    return None if klasse == SensorDeviceClass.ENUM else klasse


def _zustandsklasse(text: Any) -> SensorStateClass | None:
    try:
        return SensorStateClass(str(text))
    except ValueError:
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PanoptesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    steuerung_anlegen(entry, async_add_entities, "sensor")
    bekannt: set[str] = set()

    @callback
    def neue_felder(quelle: list[Any] | None = None) -> None:
        neu: list[SensorEntity] = []
        for feld in (coordinator.data.zustand.get("felder") or []) if quelle is None else quelle:
            if not isinstance(feld, dict) or feld.get("typ") != "sensor":
                continue
            key = str(feld.get("key") or "")
            if not key or key in NIE_ALS_SENSOR or key in bekannt:
                continue
            bekannt.add(key)
            neu.append(TelemetrieSensor(coordinator, feld))
        if neu:
            async_add_entities(neu)

    async_add_entities(
        [
            ZustandsSensor(coordinator, "waechter", WAECHTER_ZUSTAENDE, "mdi:shield-car"),
            ZustandsSensor(coordinator, "gesundheit", GESUNDHEIT_ZUSTAENDE, "mdi:heart-pulse"),
            ZustandsSensor(coordinator, "f1", F1_STUFEN, "mdi:map-marker-distance", feld="stufe"),
            AppVersionSensor(coordinator),
        ]
    )
    neue_felder()
    # U-15: Felder, die Panoptes nur zeitweise meldet (Laden …), nach einem HA-Neustart wieder anlegen statt
    # „nicht verfügbar“ mit englischem Rest-Namen.
    neue_felder(verwaiste_felder(hass, entry, "sensor", "sensor"))
    entry.async_on_unload(coordinator.async_add_listener(neue_felder))

    # Ab Panoptes 0.1.43.21 (/api/ha/v1/daten, nur Modus „Direkt“): erst anlegen, wenn die Antwort einmal da war.
    daten_angelegt = False

    @callback
    def daten_sensoren() -> None:
        nonlocal daten_angelegt
        if daten_angelegt or coordinator.data.daten is None:
            return
        daten_angelegt = True
        async_add_entities(DatenSensor(coordinator, b) for b in DATEN_SENSOREN)

    daten_sensoren()
    entry.async_on_unload(coordinator.async_add_listener(daten_sensoren))

    # Wallbox aus Panoptes übernommen (Optionen → „Wallbox aus Panoptes übernehmen“): je Gerät ein Diagnose-Sensor.
    wallbox = entry.data.get(CONF_WALLBOX)
    geraete = [g for g in (wallbox or {}).get("geraete") or [] if isinstance(g, dict)]
    _alte_wallboxen_entfernen(hass, entry, {f"wallbox_{g.get('schluessel')}" for g in geraete})
    if geraete:
        async_add_entities(WallboxSensor(coordinator, wallbox, g) for g in geraete)


def _alte_wallboxen_entfernen(hass: HomeAssistant, entry: PanoptesConfigEntry, behalten: set[str]) -> None:
    """Wallbox entfernt oder ersetzt: deren Sensoren nicht als „nicht verfügbar“ liegen lassen."""
    basis = entry.unique_id or entry.entry_id
    reg = er.async_get(hass)
    for eintrag in er.async_entries_for_config_entry(reg, entry.entry_id):
        rest = eintrag.unique_id.removeprefix(f"{basis}_")
        if eintrag.domain == "sensor" and rest.startswith("wallbox_") and rest not in behalten:
            reg.async_remove(eintrag.entity_id)


class TelemetrieSensor(PanoptesEntity, SensorEntity):
    """Ein Wert aus der Telemetrie (gleiche Schlüssel wie MQTT)."""

    def __init__(self, coordinator: PanoptesCoordinator, feld: dict[str, Any]) -> None:
        self._key = str(feld["key"])
        super().__init__(coordinator, f"t_{self._key}")
        # U-15: bekannte Werte deutsch/englisch über die Übersetzung, sonst der Titel aus Panoptes
        schluessel = uebersetzungs_schluessel(self._key)
        if schluessel:
            self._attr_translation_key = schluessel
        else:
            self._attr_name = str(feld.get("titel") or self._key)
        self._attr_device_class = _klasse(feld.get("deviceClass"))
        self._attr_state_class = _zustandsklasse(feld.get("stateClass"))
        self._attr_native_unit_of_measurement = feld.get("einheit") or None
        self._attr_icon = feld.get("icon") or None
        if self._key == "gear":
            # Ab 0.1.43.21 nur P/R/N/D oder null (nie UNKNOWN) → Auswahl-Sensor, alles andere unbekannt.
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(GANG_WERTE)
            self._attr_state_class = None
            self._attr_native_unit_of_measurement = None
        elif self._key == "odometer":
            # Panoptes liefert den Kilometerstand nie kleiner (Höchstwert bleibt) → Gesamtzähler.
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        stellen = anzeige_stellen(self._key)
        if stellen is not None and self._attr_native_unit_of_measurement:
            self._attr_suggested_display_precision = stellen
        # Reiner Text: kein Zahlen-, Zeit- oder Auswahl-Sensor → darf „–“ zeigen
        self._ist_text = (
            self._attr_device_class is None
            and self._attr_state_class is None
            and not self._attr_native_unit_of_measurement
        )

    # U-15: fehlt der Wert gerade (nur beim Laden gemeldet …), bleibt die Entität verfügbar und zeigt
    # „–“ (Text) bzw. „Unbekannt“ (Zahl) statt „Nicht verfügbar“. Nicht verfügbar nur, wenn Panoptes nicht antwortet.

    @property
    def native_value(self) -> Any:
        if self._key not in self.coordinator.data.telemetrie:
            return STRICH if self._ist_text else None
        wert = self._wert()
        if wert is not None and not plausibel(self._key, wert):
            # H-5: Platzhalter/Lesefehler nie anzeigen, letzten gültigen Wert behalten
            return getattr(self, "_letzter_plausibel", None)
        wert = runde(self._key, wert)
        if wert is not None:
            self._letzter_plausibel = wert
        return wert

    def _wert(self) -> Any:
        wert = self.coordinator.data.telemetrie.get(self._key)
        if isinstance(wert, (dict, list)):
            return None
        if isinstance(wert, bool) and self._attr_state_class is not None:
            return int(wert)
        if self._key == "gear":
            return wert if wert in GANG_WERTE else None
        if self._key == FELD_REICHWEITE:
            # Schutz zusätzlich zu Panoptes 0.1.43.28: Platzhalter (1023 …) nie anzeigen, den letzten gültigen Wert behalten.
            ok = isinstance(wert, (int, float)) and not isinstance(wert, bool) and 0 <= wert <= REICHWEITE_MAX_KM
            if ok:
                self._letzte_reichweite = wert
                return wert
            return getattr(self, "_letzte_reichweite", None)
        if self._key == FELD_VERBRAUCH_50KM:
            # Ältere Panoptes schicken unplausible Rohwerte (z. B. 309,6) → unbekannt statt falsch.
            unten, oben = VERBRAUCH_50KM_BEREICH
            ok = isinstance(wert, (int, float)) and not isinstance(wert, bool) and unten <= wert <= oben
            return wert if ok else None
        if self._attr_device_class is SensorDeviceClass.TIMESTAMP:
            # Das Auto liefert Text; HA verlangt eine Zeit mit Zone, sonst bricht das Anlegen ab.
            zeit = dt_util.parse_datetime(wert) if isinstance(wert, str) else None
            return zeit if zeit is not None and zeit.tzinfo is not None else None
        return wert


class ZustandsSensor(PanoptesEntity, SensorEntity):
    """Wächter / Gesundheit / F1 als Auswahl-Sensor (übersetzbar)."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(
        self,
        coordinator: PanoptesCoordinator,
        bereich: str,
        optionen: list[str],
        icon: str,
        feld: str = "zustand",
    ) -> None:
        super().__init__(coordinator, bereich)
        self._bereich = bereich
        self._feld = feld
        self._attr_translation_key = bereich
        self._attr_options = optionen
        self._attr_icon = icon

    def _teil(self) -> dict[str, Any]:
        teil = self.coordinator.data.zustand.get(self._bereich)
        return teil if isinstance(teil, dict) else {}

    @property
    def native_value(self) -> str | None:
        wert = self._teil().get(self._feld)
        return wert if wert in (self._attr_options or []) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        teil = self._teil()
        attribute: dict[str, Any] = {}
        if teil.get("grund") is not None:
            attribute["grund"] = teil["grund"]
        if self._bereich == "gesundheit" and isinstance(teil.get("punkte"), list):
            attribute["punkte"] = {
                str(p.get("titel") or p.get("id")): bool(p.get("ok"))
                for p in teil["punkte"]
                if isinstance(p, dict)
            }
        return attribute


class AppVersionSensor(PanoptesEntity, SensorEntity):
    _attr_translation_key = "app_version"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:information-outline"

    def __init__(self, coordinator: PanoptesCoordinator) -> None:
        super().__init__(coordinator, "app_version")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.geraet.get("appVersion")


class WallboxSensor(PanoptesEntity, SensorEntity):
    """Eine aus Panoptes übernommene Wallbox: zeigt nur das Modell.

    Nie sichtbar: Geräte-ID und Adresse (stehen nur in den Config-Entry-Daten). Die Integration spricht die
    Wallbox in dieser Version nicht selbst an, deshalb gibt es keinen Lade- oder Stromwert.
    """

    _attr_translation_key = "wallbox"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:ev-station"

    def __init__(self, coordinator: PanoptesCoordinator, wallbox: dict[str, Any], geraet: dict[str, Any]) -> None:
        super().__init__(coordinator, f"wallbox_{geraet.get('schluessel')}")
        self._attr_translation_placeholders = {"name": str(geraet.get("titel") or "")}
        self._attr_native_value = geraet.get("modellName") or geraet.get("modell") or None
        self._attr_extra_state_attributes = {
            "quelle": "panoptes",
            "modell": geraet.get("modell"),
            "zuordnung_bekannt": isinstance(geraet.get("dp"), dict),
            "uebernommen": wallbox.get("uebernommen"),
        }

    @property
    def available(self) -> bool:
        # Gespeicherte Einrichtung, hängt nicht davon ab, ob das Auto gerade erreichbar ist.
        return True
