"""Trägt die Telemetrie-Namen aus custom_components/panoptes/namen.py in strings.json und
translations/{en,de}.json ein (entity.sensor / entity.binary_sensor, Schlüssel ``t_<key>``).

Ergänzt nur, löscht nichts sonst. Aufruf (im Repo-Wurzelordner): python scripts/telemetrie_namen.py
(Hinweis: scripts/gen_strings.py kennt die Daten-Sensoren ab 0.4.0 nicht mehr und würde sie entfernen.)
"""

import importlib.util
import json
from pathlib import Path

ZIEL = Path(__file__).resolve().parent.parent / "custom_components" / "panoptes"

spec = importlib.util.spec_from_file_location("namen", ZIEL / "namen.py")
namen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(namen)


def eintragen(pfad: Path, de: bool) -> None:
    daten = json.loads(pfad.read_text(encoding="utf-8"))
    entity = daten.setdefault("entity", {})
    for plattform in ("sensor", "binary_sensor"):
        teil = entity.setdefault(plattform, {})
        for k in [k for k in teil if k.startswith("t_")]:
            del teil[k]
    for key, (name_de, name_en, _stellen) in namen.TELEMETRIE.items():
        for plattform in ("sensor", "binary_sensor"):
            entity[plattform][f"t_{key}"] = {"name": name_de if de else name_en}
    for key in namen.SCHLOESSER:
        entity["binary_sensor"][f"t_{key}"]["state"] = (
            {"on": "Aufgesperrt", "off": "Zugesperrt"} if de else {"on": "Unlocked", "off": "Locked"}
        )
    pfad.write_text(json.dumps(daten, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    eintragen(ZIEL / "strings.json", False)
    eintragen(ZIEL / "translations" / "en.json", False)
    eintragen(ZIEL / "translations" / "de.json", True)
    print("ok")
