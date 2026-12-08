"""Welche Entitäten ab Werk eingeschaltet sind (Rundgang 08.12., U-15).

Vorher waren 132 von 248 Entitäten an, darunter viele Einstellungen des Auto-Bildschirms. Jetzt: nur rund
25 Alltagswerte ab Werk an, alles andere ist angelegt, aber ausgeschaltet und in HA mit einem Klick zuschaltbar
(Einstellungen → Geräte → Panoptes → „+ … weitere Entitäten“).

Gilt nur für Telemetrie (``t_``), Einstellungen (``e_``), Daten (``d_``) und die Zustände. Diagnose, Ereignisse,
Fahrzeugbild, Position und Knöpfe behalten ihre eigene Regel.

Diese Datei hat keine Home-Assistant-Abhängigkeiten außer im Teil „Registry“ (Tests laden sie direkt).
"""

from __future__ import annotations

from typing import Any

# Schlüssel wie im unique_id-Teil nach der Auto-Kennung.
ALLTAG: frozenset[str] = frozenset(
    {
        # Akku, Laden, Reichweite
        "t_soc",
        "t_ev_range_km",
        "t_charge_power",
        "t_charging_eta_minutes",
        "t_is_charging",
        "t_plugged",
        "t_volt_12v",
        # Fahren und Verbrauch
        "t_odometer",
        "t_consumption_avg",
        "t_ext_temp",
        # Sicherheit am Parkplatz
        "t_unlocked",
        "t_trunk_open",
        "t_climate_on",
        "waechter",
        "waechter_schalter",
        "gesundheit",
        # Reifen
        "t_tyre_p_fl",
        "t_tyre_p_fr",
        "t_tyre_p_rl",
        "t_tyre_p_rr",
        # Planer und Kosten
        "f1",
        "d_ladekosten_letzte",
        "d_ladekosten_monat",
        "d_meldungen",
    }
)

# Für diese Präfixe/Schlüssel entscheidet ALLTAG; alles andere behält die Regel der Entität.
_GEREGELT_PRAEFIXE = ("t_", "e_", "d_")
_GEREGELT_SCHLUESSEL = frozenset({"waechter", "gesundheit", "f1", "waechter_schalter"})


def geregelt(schluessel: str) -> bool:
    return schluessel.startswith(_GEREGELT_PRAEFIXE) or schluessel in _GEREGELT_SCHLUESSEL


def standard_an(schluessel: str) -> bool:
    """Ab Werk eingeschaltet? (Nur sinnvoll, wenn ``geregelt(schluessel)``.)"""
    return schluessel in ALLTAG


def feld_aus_registry(eintrag: Any, basis: str, typ: str) -> dict[str, Any] | None:
    """Telemetrie-Feld aus einem gespeicherten Registry-Eintrag nachbauen.

    Panoptes meldet manche Felder nur zeitweise (z. B. nur beim Laden). Fehlt ein Feld nach dem Neustart von HA im
    Katalog, legte die Integration die Entität nicht an und HA zeigte den gespeicherten Rest als „nicht verfügbar“
    mit englischem Namen. Jetzt wird die Entität aus der Registry wieder angelegt und zeigt „unbekannt“ bzw. „–“.
    """
    uid = str(getattr(eintrag, "unique_id", "") or "")
    anfang = f"{basis}_t_"
    if not uid.startswith(anfang):
        return None
    key = uid[len(anfang):]
    if not key:
        return None
    faehigkeiten = getattr(eintrag, "capabilities", None) or {}
    return {
        "key": key,
        "typ": typ,
        "deviceClass": getattr(eintrag, "original_device_class", None),
        "einheit": getattr(eintrag, "unit_of_measurement", None),
        "icon": getattr(eintrag, "original_icon", None),
        "stateClass": faehigkeiten.get("state_class") if isinstance(faehigkeiten, dict) else None,
        "titel": getattr(eintrag, "original_name", None),
        "aus_registry": True,
    }


def verwaiste_felder(hass: Any, config_entry: Any, plattform: str, typ: str) -> list[dict[str, Any]]:
    """Alle Telemetrie-Felder dieser Plattform, die HA schon kennt (aus der Entitäten-Registry)."""
    from homeassistant.helpers import entity_registry as er

    basis = config_entry.unique_id or config_entry.entry_id
    ergebnis = []
    for eintrag in er.async_entries_for_config_entry(er.async_get(hass), config_entry.entry_id):
        if eintrag.domain != plattform:
            continue
        feld = feld_aus_registry(eintrag, basis, typ)
        if feld:
            ergebnis.append(feld)
    return ergebnis
