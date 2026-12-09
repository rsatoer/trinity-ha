"""De foto bij de laatste foute alarmcode op het alarmscherm van de tablet."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import TrinityConfigEntry
from .const import SIGNAAL_FOUTE_CODE
from .entity import TrinityEntity
from .tablets import Tablet


async def async_setup_entry(
    hass: HomeAssistant, entry: TrinityConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([TrinityFouteCode(hass, entry.runtime_data)])


class TrinityFouteCode(TrinityEntity, ImageEntity):
    """De foto die de tablet maakte bij de laatste foute code; leeg tot de eerste (en na een herstart van HA)."""

    _attr_content_type = "image/jpeg"

    def __init__(self, hass: HomeAssistant, tablet: Tablet) -> None:
        TrinityEntity.__init__(self, tablet, "foute_code")
        ImageEntity.__init__(self, hass)

    @property
    def available(self) -> bool:
        # De laatste foto blijft te bekijken, ook als de tablet even weg is.
        return True

    @property
    def image_last_updated(self) -> datetime | None:
        return self._tablet.foute_code_tijd

    async def async_image(self) -> bytes | None:
        return self._tablet.foute_code_foto

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAAL_FOUTE_CODE.format(self._tablet.tablet_id), self._nieuwe_foto
            )
        )

    @callback
    def _nieuwe_foto(self) -> None:
        # Een nieuw token, zodat een dashboard de nieuwe foto ophaalt in plaats van de oude uit de cache.
        self.async_update_token()
        self.async_write_ha_state()
