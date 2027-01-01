"""Erzeugt die Hinweisbilder in custom_components/panoptes/bilder (braucht Pillow und eine Schriftdatei).

Aufruf (im Repo-Wurzelordner): python scripts/gen_platzhalter.py <Schrift.ttf>
"""

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

ZIEL = Path(__file__).resolve().parent.parent / "custom_components" / "panoptes" / "bilder"
GERAETE = (
    "In Panoptes am Auto einschalten:\nEinstellungen → Alle Einstellungen\n→ Gekoppelte Geräte",
    "Turn it on in Panoptes in the car:\nSettings → All settings\n→ Paired devices",
)

TEXTE: dict[str, tuple[str, str]] = {
    "live_aus": ("Live-Bild ist aus\n\nMit dem Schalter „Live-Bild starten“\neinschalten, endet nach 3 Minuten",
                 "Live view is off\n\nTurn on the “Start live view” switch,\nit ends after 3 minutes"),
    "live_startet": ("Live-Bild startet …\n\nDie Kamera im Auto braucht\neinige Sekunden", "Live view is starting …\n\nThe camera in the car\nneeds a few seconds"),
    "live_recht": ("Recht „Live-Bild“ fehlt\n\n" + GERAETE[0], "“Live view” permission missing\n\n" + GERAETE[1]),
    "live_update": ("Panoptes im Auto ist zu alt\n\nBitte dort aktualisieren", "Panoptes in the car is too old\n\nPlease update it there"),
    "live_belegt": ("Live-Bild ist belegt\n\nEs läuft gerade auf einem\nanderen Gerät", "Live view is in use\n\nIt is running on\nanother device"),
    "live_grenze": ("Grenze erreicht\n\nBitte später noch einmal versuchen", "Limit reached\n\nPlease try again later"),
    "live_decoder": ("Video lässt sich nicht umwandeln\n\nIn Home Assistant fehlt das Paket „av“", "Video cannot be converted\n\nHome Assistant lacks the package “av”"),
    "live_weg": ("Kein Live-Bild vom Auto\n\nBitte noch einmal starten", "No live view from the car\n\nPlease start it again"),
    "bild_keins": ("Noch kein Wächter-Bild", "No Guardian image yet"),
    "bild_recht": ("Recht „Standbild bei Ereignis“ fehlt\n\n" + GERAETE[0], "“Still image on event” permission missing\n\n" + GERAETE[1]),
    "bild_weg": ("Zu diesem Ereignis\ngibt es kein Bild", "There is no image\nfor this event"),
}


def zeichne(text: str, schrift: str) -> Image.Image:
    bild = Image.new("RGB", (640, 360), (24, 28, 34))
    stift = ImageDraw.Draw(bild)
    titel, _, rest = text.partition("\n\n")
    mitte = 180 if not rest else 135
    stift.multiline_text((320, mitte), titel, font=ImageFont.truetype(schrift, 34), fill=(240, 242, 245), anchor="mm", align="center")
    if rest:
        stift.multiline_text((320, 220), rest, font=ImageFont.truetype(schrift, 23), fill=(170, 178, 188), anchor="mm", align="center", spacing=8)
    return bild


if __name__ == "__main__":
    ZIEL.mkdir(exist_ok=True)
    for name, texte in TEXTE.items():
        for sprache, text in zip(("de", "en"), texte, strict=True):
            zeichne(text, sys.argv[1]).save(ZIEL / f"{name}_{sprache}.jpg", quality=80, optimize=True)
