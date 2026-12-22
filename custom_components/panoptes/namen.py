"""Namen und Nachkommastellen der Telemetrie-Werte (Rundgang 08.12., U-15).

Panoptes schickt im Feld-Katalog nur englische Titel (gleiche wie bei MQTT). Für die bekannten
Schlüssel benennt die Integration die Entitäten selbst, übersetzt in Deutsch und Englisch
(translation_key ``t_<schlüssel>``, die Texte erzeugt ``scripts/gen_strings.py`` aus dieser Tabelle).
Unbekannte Schlüssel behalten den Titel aus Panoptes.

Nachkommastellen: wie fein Panoptes den Wert meldet. Gerundet wird der Zustand selbst, damit
Kommazahl-Reste wie „0.00499999999999 V“ oder „11.900001 km“ nie ankommen.

Diese Datei hat keine Home-Assistant-Abhängigkeiten (das Erzeugungsskript lädt sie direkt).
"""

from __future__ import annotations

# Schlüssel → (Deutsch, Englisch, Nachkommastellen wie fein Panoptes meldet; None für Ja/Nein, Text, Zeitpunkt)
TELEMETRIE: dict[str, tuple[str, str, int | None]] = {
    # Fahren und Energie
    "soc": ("Akku", "Battery", 1),
    "power": ("Motorleistung", "Motor power", 1),
    "target_soc": ("Akku-Ziel", "Battery target", 0),
    "charge_limit_cloud": ("Ladegrenze (BYD-Cloud)", "Charge limit (BYD cloud)", 0),
    "charge_end_cloud": ("Ladeende (BYD-Cloud)", "Charge end (BYD cloud)", None),
    "charge_power": ("Ladeleistung", "Charge power", 1),
    "charge_power_estimated": ("Ladeleistung (geschätzt)", "Charge power (estimated)", 1),
    "charge_power_quality": ("Ladeleistung: Güte", "Charge power quality", None),
    "charge_power_source": ("Ladeleistung: Quelle", "Charge power source", None),
    "speed": ("Geschwindigkeit", "Speed", 1),
    "gear": ("Gang", "Gear", None),
    "odometer": ("Kilometerstand", "Odometer", 1),
    # Laden
    "is_charging": ("Lädt", "Charging", None),
    "is_dcfc": ("Schnellladen (DC)", "DC fast charging", None),
    "is_parked": ("Geparkt", "Parked", None),
    "charging_pct": ("Ladefortschritt", "Charging progress", 0),
    "charging_eta_hours": ("Ladezeit bis voll (Stunden)", "Charging time left (hours)", 1),
    "charging_eta_minutes": ("Ladezeit bis voll (Minuten)", "Charging time left (minutes)", 0),
    "charging_capacity_kwh": ("Geladene Energie", "Energy charged", 1),
    "charging_capacity_incomplete": ("Geladene Energie unvollständig", "Energy charged incomplete", None),
    "charging_capacity_estimated": ("Geladene Energie geschätzt", "Energy charged estimated", None),
    "charging_capacity_source": ("Geladene Energie: Quelle", "Energy charged source", None),
    "charging_v2l": ("Stromabgabe (V2L)", "Power output (V2L)", None),
    "charging_state": ("Ladezustand", "Charging state", None),
    "charger_state": ("Ladegerät", "Charger state", None),
    "charging_mode": ("Lademodus", "Charging mode", None),
    "charging_gun": ("Ladestecker", "Charging connector", None),
    "charging_type": ("Ladeart", "Charging type", None),
    "wireless_charging_left": ("Handy-Ladefläche links", "Wireless phone charger left", None),
    "wireless_charging_right": ("Handy-Ladefläche rechts", "Wireless phone charger right", None),
    "wireless_charging_status": ("Handy-Ladefläche", "Wireless phone charger", None),
    # Reichweite, Verbrauch, Fahrt
    "ev_range_km": ("Reichweite", "Range", 0),
    "fuel_range_km": ("Reichweite Kraftstoff", "Fuel range", 0),
    "bodywork_range_km": ("Reichweite (Karosserie)", "Range (body controller)", 0),
    "ev_mileage_km": ("Elektrisch gefahren", "Electric distance", 0),
    "fuel_pct": ("Tankinhalt", "Fuel level", 0),
    "trip_km": ("Fahrt: Strecke", "Trip distance", 1),
    "trip_hours": ("Fahrt: Dauer", "Trip time", 1),
    "trip_kwh": ("Fahrt: Energie", "Trip energy", 1),
    "consumption_50km": ("Verbrauch letzte 50 km", "Consumption last 50 km", 1),
    "driving_time_hours": ("Fahrzeit", "Driving time", 1),
    "total_elec_con": ("Stromverbrauch gesamt", "Total electricity", 1),
    "total_fuel_con": ("Kraftstoffverbrauch gesamt", "Total fuel", 1),
    "energy_mode": ("Energiemodus", "Energy mode", None),
    "op_mode": ("Betriebsart", "Operation mode", None),
    "consumption_avg": ("Verbrauch Durchschnitt", "Consumption average", 1),
    "consumption_last_trip": ("Verbrauch letzte Fahrt", "Consumption last trip", 1),
    # Temperaturen
    "ext_temp": ("Außentemperatur", "Outside temperature", 1),
    "batt_temp": ("Akkutemperatur", "Battery temperature", 1),
    "cabin_temp": ("Innenraumtemperatur", "Cabin temperature", 1),
    "inside_temp": ("Innentemperatur", "Inside temperature", 1),
    "coolant_temp": ("Kühlmitteltemperatur", "Coolant temperature", 1),
    "bodywork_batt_temp": ("Akkutemperatur (Karosserie)", "Battery temperature (body controller)", 1),
    "cell_t_max": ("Zelltemperatur höchste", "Cell temperature max", 1),
    "cell_t_min": ("Zelltemperatur niedrigste", "Cell temperature min", 1),
    "cell_t_avg": ("Zelltemperatur Mittel", "Cell temperature average", 1),
    "cell_t_delta": ("Zelltemperatur Spreizung", "Cell temperature spread", 1),
    # Fahrakku
    "soh": ("Akku-Gesundheit (geschätzt)", "Battery health (estimated)", 1),
    "soh_oem": ("Akku-Gesundheit (laut BYD)", "Battery health (BYD)", 1),
    "capacity": ("Nutzbare Kapazität", "Usable capacity", 1),
    "capacity_ah": ("Kapazität (Ah)", "Capacity (Ah)", 1),
    "hv_pack_v": ("Akkuspannung", "Battery voltage", 1),
    "cell_v_max": ("Zellspannung höchste", "Cell voltage max", 3),
    "cell_v_min": ("Zellspannung niedrigste", "Cell voltage min", 3),
    "cell_v_delta": ("Zellspannung Spreizung", "Cell voltage spread", 3),
    "soc_hev": ("Akku Hybrid", "Battery hybrid", 1),
    # 12 V
    "volt_12v": ("Starterbatterie (12 V)", "Starter battery (12 V)", 1),
    "volt_12v_level": ("Starterbatterie: Stufe", "Starter battery level", None),
    "batt_12v_level": ("Starterbatterie: Stufe (Karosserie)", "Starter battery level (body controller)", None),
    # Antrieb
    "motor_front_rpm": ("Drehzahl Motor vorne", "Front motor speed", 0),
    "motor_rear_rpm": ("Drehzahl Motor hinten", "Rear motor speed", 0),
    "motor_front_torque": ("Drehmoment Motor vorne", "Front motor torque", 0),
    "engine_rpm": ("Drehzahl Verbrenner", "Engine speed", 0),
    "accel_pct": ("Fahrpedal", "Accelerator", 0),
    "brake_pct": ("Bremspedal", "Brake", 0),
    "steering_deg": ("Lenkwinkel", "Steering angle", 0),
    "slope_deg": ("Steigung", "Road slope", 1),
    # Reifen
    "tyre_p_fl": ("Reifendruck vorne links", "Tyre pressure front left", 0),
    "tyre_p_fr": ("Reifendruck vorne rechts", "Tyre pressure front right", 0),
    "tyre_p_rl": ("Reifendruck hinten links", "Tyre pressure rear left", 0),
    "tyre_p_rr": ("Reifendruck hinten rechts", "Tyre pressure rear right", 0),
    "tyre_t_fl": ("Reifentemperatur vorne links", "Tyre temperature front left", 0),
    "tyre_t_fr": ("Reifentemperatur vorne rechts", "Tyre temperature front right", 0),
    "tyre_t_rl": ("Reifentemperatur hinten links", "Tyre temperature rear left", 0),
    "tyre_t_rr": ("Reifentemperatur hinten rechts", "Tyre temperature rear right", 0),
    "tyre_system_state": ("Reifendruck-Kontrolle", "Tyre pressure monitoring", None),
    "tyre_temp_state": ("Reifentemperatur-Kontrolle", "Tyre temperature monitoring", None),
    # Licht
    "light_low_beam": ("Abblendlicht", "Low beam", None),
    "light_high_beam": ("Fernlicht", "High beam", None),
    "light_rear_fog": ("Nebelschlussleuchte", "Rear fog light", None),
    "light_front_fog": ("Nebelscheinwerfer", "Front fog lights", None),
    "light_hazard": ("Warnblinker", "Hazard lights", None),
    "light_drl": ("Tagfahrlicht", "Daytime running lights", None),
    "ambient_colour": ("Ambientelicht: Farbe", "Ambient light colour", 0),
    "ambient_enabled": ("Ambientelicht", "Ambient light", None),
    "light_left_turn": ("Blinker links", "Left turn signal", None),
    "light_right_turn": ("Blinker rechts", "Right turn signal", None),
    # Klima
    "ac_on": ("Klima", "Climate", None),
    "ac_cycle": ("Klima: Umluft", "Climate recirculation", None),
    "ac_wind": ("Klima: Luftverteilung", "Climate air distribution", None),
    "ac_fan": ("Klima: Gebläsestufe", "Climate fan level", 0),
    "temp_unit": ("Temperatureinheit", "Temperature unit", None),
    "climate_on": ("Klima läuft", "Climate running", None),
    "climate_setpoint": ("Klima-Stufe Fahrer (17–33)", "Climate level driver (17–33)", 0),
    "climate_setpoint_passenger": ("Klima-Stufe Beifahrer (17–33)", "Climate level passenger (17–33)", 0),
    "climate_setpoint_stufe": ("Klima-Stufe Fahrer", "Climate level driver", None),
    "climate_setpoint_stufe_passenger": ("Klima-Stufe Beifahrer", "Climate level passenger", None),
    # Karosserie
    "wiper_state": ("Scheibenwischer", "Wipers", None),
    "sunroof_state": ("Schiebedach", "Sunroof", None),
    "sunroof_pos": ("Schiebedach: Stellung", "Sunroof position", 0),
    "sunshade_pct": ("Sonnenrollo", "Sunshade", 0),
    "drift_mode": ("Driftmodus", "Drift mode", None),
    "unlocked": ("Schloss", "Lock", None),
    "unlocked_lf": ("Schloss vorne links", "Lock front left", None),
    "unlocked_rf": ("Schloss vorne rechts", "Lock front right", None),
    "unlocked_lr": ("Schloss hinten links", "Lock rear left", None),
    "unlocked_rr": ("Schloss hinten rechts", "Lock rear right", None),
    "door_open_lf": ("Tür vorne links", "Door front left", None),
    "door_open_rf": ("Tür vorne rechts", "Door front right", None),
    "door_open_lr": ("Tür hinten links", "Door rear left", None),
    "door_open_rr": ("Tür hinten rechts", "Door rear right", None),
    "trunk_open": ("Kofferraum", "Trunk", None),
    "hood_open": ("Motorhaube", "Hood", None),
    "window_open_lf": ("Fenster vorne links", "Window front left", None),
    "window_open_rf": ("Fenster vorne rechts", "Window front right", None),
    "window_open_lr": ("Fenster hinten links", "Window rear left", None),
    "window_open_rr": ("Fenster hinten rechts", "Window rear right", None),
    "plugged": ("Ladekabel angesteckt", "Plugged in", None),
    "lock_changed_at": ("Schloss zuletzt geändert", "Lock last changed", None),
    "plugged_changed_at": ("Ladekabel zuletzt geändert", "Plug last changed", None),
    # Verbrenner (Hybrid)
    "engine_coolant_level": ("Kühlmittelstand", "Engine coolant level", None),
    "oil_level": ("Ölstand", "Oil level", 0),
    "engine_code": ("Motor-Fehlercode", "Engine code", None),
    # Sicherheit
    "speed_limit_warning": ("Tempolimit-Warnung", "Speed limit warning", None),
    "child_presence_detection": ("Kinder-Erkennung", "Child presence detection", None),
    "emergency_alarm": ("Notalarm", "Emergency alarm", None),
    "power_level": ("Zündung", "Ignition state", None),
    "mcu_status": ("Steuergerät", "Control unit status", None),
    # Luft
    "pm25_inside": ("Feinstaub innen (PM2,5)", "Fine dust inside (PM2.5)", 0),
    "pm25_outside": ("Feinstaub außen (PM2,5)", "Fine dust outside (PM2.5)", 0),
    # Schlüssel
    "key_battery": ("Schlüssel: Batterie", "Key battery", None),
    "key_start_state": ("Schlüssel: Startfreigabe", "Key start state", None),
    "key_missing": ("Schlüssel fehlt", "Key missing", None),
    "key_bt_low_power": ("Schlüssel: Bluetooth schwach", "Key Bluetooth low power", None),
    "key_power_low": ("Schlüssel: Batterie schwach", "Key battery low", None),
    "key_detection_reminder": ("Schlüssel: Erkennung", "Key detection", None),
    "smart_key_warn": ("Schlüssel: Warnung", "Smart key warning", None),
    # Camping (Panoptes)
    "camping_aktiv": ("Camping", "Camping", None),
    "camping_phase": ("Camping: Phase", "Camping phase", None),
    "camping_naechster_zyklus": ("Camping: nächstes Heizen", "Camping next heating", None),
    "camping_reicht_bis": ("Camping: Heizen reicht bis", "Camping heating lasts until", None),
    "camping_verbrauch": ("Camping: Verbrauch", "Camping consumption", 1),
    "camping_intervall": ("Camping: Heiz-Abstand", "Camping heating interval", 0),
    "camping_dauer": ("Camping: Heizdauer", "Camping heating duration", 0),
    # Ladeplan zu Hause (Panoptes)
    "ladeplan_phase": ("Ladeplan: Stand", "Charge plan status", None),
    "ladeplan_laedt": ("Ladeplan: lädt", "Charge plan charging", None),
    "ladeplan_naechster_start": ("Ladeplan: nächster Start", "Charge plan next start", None),
    "ladeplan_fertig": ("Ladeplan: fertig um", "Charge plan finished at", None),
    "ladeplan_kwh": ("Ladeplan: Energie", "Charge plan energy", 1),
    "ladeplan_kosten": ("Ladeplan: Kosten (Schätzung)", "Charge plan cost (estimate)", 2),
    "ladeplan_ersparnis": ("Ladeplan: Ersparnis (Schätzung)", "Charge plan savings (estimate)", 2),
}

# Angezeigte Stellen, wo weniger als die gemeldete Feinheit reicht (Zustand bleibt genauer).
ANZEIGE: dict[str, int] = {"soc": 0, "soc_hev": 0, "speed": 0}

# H-5 (Rundgang 08.12.): plausible Bereiche. Werte außerhalb (Platzhalter nach Neustart, Lesefehler) zeigt HA nicht,
# der Sensor behält den letzten gültigen Wert (wie bei der Reichweite).
PLAUSIBEL: dict[str, tuple[float, float]] = {
    "soc": (0, 100),
    "target_soc": (0, 100),
    "charging_pct": (0, 100),
    "soh": (0, 110),
    "soh_oem": (0, 110),
    "volt_12v": (5, 20),
    "ext_temp": (-60, 70),
    "batt_temp": (-50, 90),
    "cabin_temp": (-60, 90),
    "inside_temp": (-60, 90),
    "cell_t_max": (-50, 90),
    "cell_t_min": (-50, 90),
    "cell_t_avg": (-50, 90),
}

# Seit 0.5.1 umbenannte Entitäten: translation_key → bisheriger Name (Deutsch, Englisch). Daraus entsteht bei neuen
# Einrichtungen weiter dieselbe Entity-ID wie vorher; bestehende behalten ihre ohnehin.
BISHERIGE_NAMEN: dict[str, tuple[str, str]] = {
    "t_soc": ("Ladestand", "State of charge"),
    "t_target_soc": ("Ziel-Ladestand", "Target state of charge"),
    "t_soc_hev": ("Ladestand Hybrid", "Hybrid state of charge"),
    "t_soh": ("Akkugesundheit (geschätzt)", "Battery health (estimated)"),
    "t_soh_oem": ("Akkugesundheit (laut BYD)", "Battery health (BYD)"),
    "t_ac_on": ("Klimaanlage", "Air conditioning"),
    "t_ac_cycle": ("Klima: Umluft", "Air conditioning recirculation"),
    "t_ac_wind": ("Klima: Luftverteilung", "Air conditioning air distribution"),
    "t_ac_fan": ("Klima: Gebläsestufe", "Air conditioning fan level"),
    "vorheizen_entfrosten": ("Vorheizen + Entfrosten", "Preheat + defrost"),
    "vorheizen_entfrosten_aus": ("Vorheizen + Entfrosten stoppen", "Stop preheat + defrost"),
}

# Schlösser: Panoptes meldet „nicht zugesperrt“ als an. Ohne eigene Wörter zeigt HA „Verriegelt/Entriegelt“.
SCHLOESSER = ("unlocked", "unlocked_lf", "unlocked_rf", "unlocked_lr", "unlocked_rr")

# Für Kommazahlen ohne Eintrag: so viele Stellen genügen gegen Rundungsreste.
STELLEN_UNBEKANNT = 3


def uebersetzungs_schluessel(key: str) -> str | None:
    """translation_key einer Telemetrie-Entität, None = Titel aus Panoptes verwenden."""
    return f"t_{key}" if key in TELEMETRIE else None


def anzeige_stellen(key: str) -> int | None:
    return ANZEIGE.get(key, nachkommastellen(key))


def nachkommastellen(key: str) -> int | None:
    eintrag = TELEMETRIE.get(key)
    return eintrag[2] if eintrag else None


def plausibel(key: str, wert) -> bool:
    bereich = PLAUSIBEL.get(key)
    if bereich is None or isinstance(wert, bool) or not isinstance(wert, (int, float)):
        return True
    return bereich[0] <= wert <= bereich[1]


def runde(key: str, wert):
    """Kommazahl auf die Feinheit des Werts runden; alles andere unverändert."""
    if isinstance(wert, bool) or not isinstance(wert, float):
        return wert
    stellen = nachkommastellen(key)
    if stellen is None:
        stellen = STELLEN_UNBEKANNT
    gerundet = round(wert, stellen)
    return int(gerundet) if stellen == 0 else gerundet
