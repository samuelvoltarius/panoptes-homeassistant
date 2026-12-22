"""Wallbox-Einrichtung aus Panoptes übernehmen (Vertrag ``wallbox-einrichtung/1``, ab Panoptes 0.1.43.41).

Die Wallbox wird einmal im Auto eingerichtet. Home Assistant liest sie über die Kopplung
(``GET /api/wallbox/einrichtung``), statt sie ein zweites Mal abzufragen.

- Übernommen wird nur eine **Tuya-Wallbox im Heimnetz** (Gerät, Adresse, Protokollversion, Modell, DP-Zuordnung).
  Bei evcc oder Home Assistant als Quelle gibt es nichts zu übernehmen.
- Den Tuya-Schlüssel (``localKey``) übernimmt HA **nicht**, auch wenn Panoptes ihn mitschickt: Diese Version spricht
  die Wallbox nicht selbst an und braucht ihn nicht. Der Schalter „Wallbox-Schlüssel weitergeben“ im Auto darf also
  aus bleiben. Bis 0.5.0 gespeicherte Schlüssel löscht ``ohne_schluessel`` beim Start (Migration in ``__init__``).
- Geräte-ID und Adresse stehen nie in Logs, Entitäten, Attributen oder der Diagnose (die schwärzt sie).
- Freigaben zum Steuern übernimmt HA nicht.

Welche Adressen, Protokolle und Kennungen gelten, steht mit Prüfdaten in
``tests/vertraege/wallbox-einrichtung.regeln.json`` (gleich für alle Panoptes-Teile).

Alles hier ist rein (ohne HA), damit es sich ohne Auto prüfen lässt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from ipaddress import IPv4Network, ip_address
import re
from typing import Any

from .const import WALLBOX_MAX_GERAETE, WALLBOX_VERTRAG

_GERAETE_ID = re.compile(r"[A-Za-z0-9]{6,64}")
_VERSIONEN = frozenset({"3.3", "3.4", "3.5"})
_VERSION_STANDARD = "3.3"
# Heimnetz (RFC 1918) und das eigene Tailscale-Netz. Feste Liste statt ``is_private``: das nimmt auch Test- und
# Reservenetze an und lehnt Tailscale ab.
_NETZE = tuple(IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"))
_NAME = re.compile(r"(?=.{1,100}$)[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
_WIE_ZAHL = re.compile(r"\d+|0x.*")
_TEXT_MAX = 60

# Felder, die zusammen „dieselbe Wallbox-Einrichtung“ ausmachen (ohne Zeitstempel).
_VERGLEICH = ("schluessel", "titel", "geraeteId", "ip", "version", "modell", "dp")


class WallboxNichtUebernehmbar(Exception):
    """Es gibt nichts (Sicheres) zu übernehmen. ``grund`` = Abbruch-Schlüssel im Options-Flow."""

    def __init__(self, grund: str, **platzhalter: str) -> None:
        super().__init__(grund)
        self.grund = grund
        self.platzhalter = platzhalter


@dataclass(slots=True)
class WallboxVorschlag:
    """Was HA aus der Panoptes-Antwort übernehmen würde. Geräte-ID und Adresse nie loggen oder anzeigen."""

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


def adresse(wert: Any) -> str | None:
    """IPv4 im Heimnetz oder Tailscale-Netz, oder ein Name im Heimnetz (z. B. ``wallbox.local``); sonst None.

    HA verbindet sich nicht mit der Adresse. Wer das später einbaut, muss Namen auflösen und jede Antwort gegen
    ``_NETZE`` prüfen.
    """
    text = wert.strip() if isinstance(wert, str) else ""
    try:
        ip = ip_address(text)
    except ValueError:
        letzter = text.lower().rsplit(".", 1)[-1]
        gut = _NAME.fullmatch(text) and letzter != "localhost" and not _WIE_ZAHL.fullmatch(letzter)
        return text if gut else None
    return str(ip) if ip.version == 4 and any(ip in netz for netz in _NETZE) else None


def protokoll(wert: Any) -> str | None:
    """Tuya-Protokoll 3.3 bis 3.5; fehlt die Angabe, gilt 3.3 wie in Panoptes."""
    text = str(wert).strip() if wert is not None else ""
    text = text or _VERSION_STANDARD
    return text if text in _VERSIONEN else None


def geraete_id_ok(wert: Any) -> bool:
    return isinstance(wert, str) and _GERAETE_ID.fullmatch(wert) is not None


def ohne_schluessel(wallbox: Any) -> Any:
    """Gespeicherte Einrichtung ohne ``localKey`` (bis 0.5.0 lag er in den Config-Entry-Daten)."""
    if not isinstance(wallbox, dict) or not isinstance(wallbox.get("geraete"), list):
        return wallbox
    geraete = [
        {k: v for k, v in g.items() if k != "localKey"} if isinstance(g, dict) else g for g in wallbox["geraete"]
    ]
    return {**wallbox, "geraete": geraete}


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
    if str(tuya.get("zugang") or "lan") != "lan":  # nur über die Tuya-Cloud: kein Weg im Heimnetz
        raise WallboxNichtUebernehmbar("wallbox_daten_unvollstaendig")

    katalog = _modell_zuordnung(modelle)
    geraete: list[dict[str, Any]] = []
    uebersprungen = 0
    ohne_zuordnung: list[str] = []
    for g in roh:
        if not isinstance(g, dict):
            uebersprungen += 1
            continue
        geraete_id = g.get("geraeteId")
        ip = adresse(g.get("ip"))
        version = protokoll(g.get("version"))
        if not geraete_id_ok(geraete_id) or ip is None or version is None or len(geraete) >= WALLBOX_MAX_GERAETE:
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
            }
        )
    if not geraete:
        # z. B. nur über die Tuya-Cloud eingerichtet, ohne Adresse
        raise WallboxNichtUebernehmbar("wallbox_daten_unvollstaendig")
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
    """Kurzliste für den Dialog: Titel und Modell. Ohne Geräte-ID und Adresse."""
    zeilen = []
    for g in geraete:
        modell = g.get("modellName") or g.get("modell") or "?"
        zeilen.append(f"- {g.get('titel')} ({modell})")
    return "\n".join(zeilen)
