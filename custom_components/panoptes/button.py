"""Knöpfe: Panoptes-Regeln ausführen – nur Regeln OHNE Fahrzeugaktion (Regel A).

Ausnahme ab Panoptes 0.1.43.28: „Vorheizen + Entfrosten“ starten/stoppen, nur wenn Panoptes im Zustand das Recht
``klima`` dieser Kopplung meldet (vergibt nur der Autobildschirm). Ohne Recht gibt es die Knöpfe nicht.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import KlimaZuSchnell, PanoptesFehler
from .const import AKTION_VORHEIZEN, AKTION_VORHEIZEN_AUS, DOMAIN, RECHT_KLIMA
from .coordinator import PanoptesConfigEntry, PanoptesCoordinator
from .entity import PanoptesEntity
from .steuerung import steuerung_anlegen


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PanoptesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    steuerung_anlegen(entry, async_add_entities, "button")
    bekannt: set[str] = set()

    @callback
    def neue_regeln() -> None:
        neu = []
        for regel in coordinator.data.regeln:
            rid = str(regel.get("id") or "")
            if rid and rid not in bekannt and regel.get("ausloesbar") is True:
                bekannt.add(rid)
                neu.append(RegelKnopf(coordinator, regel))
        if neu:
            async_add_entities(neu)

    neue_regeln()
    entry.async_on_unload(coordinator.async_add_listener(neue_regeln))

    if not isinstance(coordinator, PanoptesCoordinator):
        return  # Webhook-Weg: keine Fahrzeugaktion
    klima_angelegt = False

    @callback
    def klima_knoepfe() -> None:
        nonlocal klima_angelegt
        if klima_angelegt or not hat_klima_recht(coordinator):
            return
        klima_angelegt = True
        async_add_entities(
            [KlimaKnopf(coordinator, AKTION_VORHEIZEN, "vorheizen_entfrosten", "mdi:car-defrost-front"),
             KlimaKnopf(coordinator, AKTION_VORHEIZEN_AUS, "vorheizen_entfrosten_aus", "mdi:car-defrost-front")]
        )

    klima_knoepfe()
    entry.async_on_unload(coordinator.async_add_listener(klima_knoepfe))


def hat_klima_recht(coordinator: PanoptesCoordinator) -> bool:
    """Panoptes meldet die Rechte dieser Kopplung (nur Namen) in /api/ha/v1/zustand."""
    rechte = (coordinator.data.zustand or {}).get("rechte") if coordinator.data else None
    return isinstance(rechte, list) and RECHT_KLIMA in rechte


class KlimaKnopf(PanoptesEntity, ButtonEntity):
    """„Vorheizen + Entfrosten“ an oder aus. Nur verfügbar, solange das Recht besteht.

    H-4 (Rundgang 08.12.2026): neu angelegt standardmäßig ausgeschaltet (erst sichtbar, wenn man die Entität
    selbst einschaltet); Start höchstens einmal je Minute (prüft der Koordinator).
    """

    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: PanoptesCoordinator, aktion: str, schluessel: str, icon: str) -> None:
        super().__init__(coordinator, schluessel)
        self._aktion = aktion
        self._attr_translation_key = schluessel
        self._attr_icon = icon

    @property
    def available(self) -> bool:
        return super().available and hat_klima_recht(self.coordinator)

    async def async_press(self) -> None:
        if not self.available:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="aktion_fehlgeschlagen",
                translation_placeholders={"grund": "nicht_erlaubt"},
            )
        try:
            await self.coordinator.aktion(self._aktion)
        except KlimaZuSchnell as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="klima_zu_schnell",
                translation_placeholders={"sekunden": str(err.sekunden)},
            ) from err
        except PanoptesFehler as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="aktion_fehlgeschlagen",
                translation_placeholders={"grund": err.grund},
            ) from err


class RegelKnopf(PanoptesEntity, ButtonEntity):
    _attr_icon = "mdi:script-text-play-outline"

    def __init__(self, coordinator: PanoptesCoordinator, regel: dict) -> None:
        self._regel_id = str(regel["id"])
        super().__init__(coordinator, f"regel_{self._regel_id}")
        self._attr_translation_key = "regel"
        self._attr_translation_placeholders = {"name": str(regel.get("name") or self._regel_id)}

    def _regel(self) -> dict | None:
        for regel in self.coordinator.data.regeln:
            if str(regel.get("id")) == self._regel_id:
                return regel
        return None

    @property
    def available(self) -> bool:
        regel = self._regel()
        # Wird eine Regel später um eine Fahrzeugaktion erweitert, ist der Knopf sofort weg.
        return super().available and regel is not None and regel.get("ausloesbar") is True

    async def async_press(self) -> None:
        if not self.available:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="aktion_fehlgeschlagen",
                translation_placeholders={"grund": "fahrzeugaktion"},
            )
        try:
            await self.coordinator.aktion("regel", id=self._regel_id)
        except PanoptesFehler as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="aktion_fehlgeschlagen",
                translation_placeholders={"grund": err.grund},
            ) from err
