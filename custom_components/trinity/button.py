"""Knop: de camera van de tablet opnieuw starten."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import TrinityConfigEntry
from .entity import TrinityEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: TrinityConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([CameraHerstarten(entry.runtime_data, "camera_herstarten")])


class CameraHerstarten(TrinityEntity, ButtonEntity):
    """Camera opnieuw starten, bijvoorbeeld als het beeld in Frigate wegvalt.

    Android geeft de camera alleen aan een app die net in beeld was. De tablet zet daarom zo nodig het
    scherm even aan (laagste helderheid), start de camera en gaat terug; met een pincode blijft hij op slot.
    """

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        return super().available and bool((self.staat("camera") or {}).get("aan"))

    async def async_press(self) -> None:
        self.stuur("camera_herstart")
