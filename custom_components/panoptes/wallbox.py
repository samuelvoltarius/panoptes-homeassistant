"""Wallbox-Einrichtung aus Panoptes übernehmen (Vertrag ``wallbox-einrichtung/1``, ab Panoptes 0.1.43.41).

Die Wallbox wird einmal im Auto eingerichtet. Home Assistant liest sie über die Kopplung
(``GET /api/wallbox/einrichtung``), statt sie ein zweites Mal abzufragen.

- Übernommen wird nur eine **Tuya-Wallbox im Heimnetz** (Gerät, Adresse, Protokollversion, Modell, DP-Zuordnung,
  ``localKey``). Nur damit kann ein anderes Gerät die Box selbst ansprechen. Bei evcc oder Home Assistant als Quelle
  gibt es nichts zu übernehmen, Panoptes gibt deren Zugangsdaten nie heraus.
- Den ``localKey`` gibt Panoptes nur heraus, wenn der Besitzer im Auto unter Wallbox → „Cockpit und Home Assistant“
  die Weitergabe einschaltet (Standard aus). Ohne Freigabe übernimmt HA nichts und sagt, wo man es erlaubt.
- Der Schlüssel liegt danach nur in den Config-Entry-Daten. Er steht nie in Logs, Entitäten, Attributen oder der
  Diagnose (die schwärzt ihn).
- Freigaben zum Steuern übernimmt HA nicht. Diese Version liest und steuert die Wallbox auch noch nicht selbst.

Alles hier ist rein (ohne HA), damit es sich ohne Auto prüfen lässt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from ipaddress import ip_address
import re
from typing import Any

from .const import WALLBOX_MAX_GERAETE, WALLBOX_VERTRAG

_GERAETE_ID = re.compile(r"^[A-Za-z0-9]{6,40}$")
_LOCAL_KEY_LAENGE = 16
_VERSIONEN = frozenset({"3.1", "3.2", "3.3", "3.4", "3.5"})
_TEXT_MAX = 60

# Felder, die zusammen „dieselbe Wallbox-Einrichtung“ ausmachen (ohne Zeitstempel).
_VERGLEICH = ("schluessel", "titel", "geraeteId", "ip", "version", "modell", "dp", "localKey")


class WallboxNichtUebernehmbar(Exception):
    """Es gibt nichts (Sicheres) zu übernehmen. ``grund`` = Abbruch-Schlüssel im Options-Flow."""

    def __init__(self, grund: str, **platzhalter: str) -> None:
        super().__init__(grund)
        self.grund = grund
        self.platzhalter = platzhalter


@dataclass(slots=True)
class WallboxVorschlag:
    """Was HA aus der Panoptes-Antwort übernehmen würde. Enthält den Schlüssel: nie loggen oder anzeigen."""

    geraete: list[dict[str, Any]]
    tuya_sha256: str | None = None
    uebersprungen: int = 0
    ohne_zuordnung: list[str] = field(default_factory=list)

    def als_daten(self, jetzt_iso: str) -> dict[str, Any]:
        return {
            "vertrag": WALLBOX_VERTRAG,
            "quelle": "tuya",
            "uebernommen": jetzt_iso,
            "tuyaSha256": self.tuya_sha256,
            "geraete": [dict(g) for g in self.geraete],
        }


def _text(wert: Any) -> str | None:
    if wert is None:
        return None
    text = str(wert).strip()
    return text[:_TEXT_MAX] if text else None


def _private_ip(wert: Any) -> str | None:
    try:
        adresse = ip_address(str(wert).strip())
    except ValueError:
        return None
    if not adresse.is_private or adresse.is_loopback or adresse.is_link_local or adresse.is_unspecified:
        return None
    return str(adresse)


def _modell_zuordnung(modelle: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Modell-ID → Modell aus ``GET /api/wallbox/modelle`` (Tuya-Liste)."""
    tuya = (modelle or {}).get("tuya")
    liste = tuya.get("modelle") if isinstance(tuya, dict) else None
    if not isinstance(liste, list):
        return {}
    return {str(m["id"]): m for m in liste if isinstance(m, dict) and m.get("id")}


def _dp(zuordnung: Any, modell: dict[str, Any] | None) -> dict[str, Any] | None:
    """Eigene Zuordnung aus dem Auto vor der Modellliste (Reihenfolge wie in Panoptes)."""
    if isinstance(zuordnung, dict) and zuordnung:
        return dict(zuordnung)
    if modell and isinstance(modell.get("dp"), dict):
        return dict(modell["dp"])
    return None


def vorschlag(einrichtung: dict[str, Any], modelle: dict[str, Any] | None) -> WallboxVorschlag:
    """Panoptes-Antwort prüfen. Wirft ``WallboxNichtUebernehmbar``, wenn es nichts zu übernehmen gibt."""
    if einrichtung.get("vertrag") != WALLBOX_VERTRAG:
        raise WallboxNichtUebernehmbar("wallbox_vertrag")
    if not einrichtung.get("eingerichtet"):
        raise WallboxNichtUebernehmbar("wallbox_nicht_eingerichtet")
    quelle = str(einrichtung.get("quelle") or "")
    tuya = einrichtung.get("tuya") if isinstance(einrichtung.get("tuya"), dict) else {}
    roh = tuya.get("geraete") if isinstance(tuya.get("geraete"), list) else []
    if quelle != "tuya" and not roh:
        raise WallboxNichtUebernehmbar("wallbox_nichts_zu_uebernehmen", quelle=quelle or "?")
    if not roh:
        raise WallboxNichtUebernehmbar("wallbox_nicht_eingerichtet")
    if einrichtung.get("schluesselGeteilt") is not True:
        raise WallboxNichtUebernehmbar("wallbox_nicht_freigegeben")

    katalog = _modell_zuordnung(modelle)
    geraete: list[dict[str, Any]] = []
    uebersprungen = 0
    mit_schluessel = 0
    ohne_zuordnung: list[str] = []
    for g in roh:
        if not isinstance(g, dict):
            uebersprungen += 1
            continue
        schluessel = str(g.get("localKey") or "")
        if schluessel:
            mit_schluessel += 1
        geraete_id = str(g.get("geraeteId") or "")
        ip = _private_ip(g.get("ip"))
        version = str(g.get("version") or "").strip()
        if (
            len(schluessel) != _LOCAL_KEY_LAENGE
            or not _GERAETE_ID.match(geraete_id)
            or ip is None
            or version not in _VERSIONEN
            or len(geraete) >= WALLBOX_MAX_GERAETE
        ):
            uebersprungen += 1
            continue
        modell_id = _text(g.get("modell"))
        modell = katalog.get(modell_id) if modell_id else None
        titel = _text(g.get("titel")) or _text(g.get("schluessel")) or geraete_id[-6:]
        dp = _dp(g.get("zuordnung"), modell)
        if dp is None:
            ohne_zuordnung.append(titel)
        geraete.append(
            {
                "schluessel": _text(g.get("schluessel")) or geraete_id,
                "titel": titel,
                "geraeteId": geraete_id,
                "ip": ip,
                "version": version,
                "modell": modell_id,
                "modellName": _text(modell.get("name")) if modell else None,
                "dp": dp,
                "localKey": schluessel,
            }
        )
    if not geraete:
        # Kein Schlüssel im Auto hinterlegt – oder Daten, mit denen HA die Box im Heimnetz nicht erreicht
        # (z. B. nur über die Tuya-Cloud eingerichtet, ohne Adresse).
        raise WallboxNichtUebernehmbar("wallbox_daten_unvollstaendig" if mit_schluessel else "wallbox_ohne_schluessel")
    sha = (einrichtung.get("modelle") or {}).get("tuyaSha256") if isinstance(einrichtung.get("modelle"), dict) else None
    return WallboxVorschlag(
        geraete=geraete,
        tuya_sha256=str(sha) if sha else None,
        uebersprungen=uebersprungen,
        ohne_zuordnung=ohne_zuordnung,
    )


def gleich(alt: dict[str, Any] | None, neu: WallboxVorschlag) -> bool:
    """True, wenn HA genau diese Einrichtung schon hat (dann gibt es nichts zu tun)."""
    if not alt or not isinstance(alt.get("geraete"), list):
        return False
    def kern(geraete: list[Any]) -> list[tuple[Any, ...]]:
        return [tuple(g.get(f) for f in _VERGLEICH) for g in geraete if isinstance(g, dict)]
    return kern(alt["geraete"]) == kern(neu.geraete)


def liste_fuer_anzeige(geraete: list[dict[str, Any]]) -> str:
    """Kurzliste für den Dialog: Titel und Modell. Ohne Schlüssel, Geräte-ID und Adresse."""
    zeilen = []
    for g in geraete:
        modell = g.get("modellName") or g.get("modell") or "?"
        zeilen.append(f"- {g.get('titel')} ({modell})")
    return "\n".join(zeilen)
