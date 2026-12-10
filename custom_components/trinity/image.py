"""De foto bij de laatste foute alarmcode op het alarmscherm van de tablet.

Alleen het wandpaneel heeft een alarmscherm. Meldt een tablet een andere rol (achtergrond,
smartspeaker), dan verdwijnt deze entity; wordt hij wandpaneel, dan komt hij (terug).
"""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import TrinityConfigEntry
from .const import DOMAIN, SIGNAAL_FOUTE_CODE, SIGNAAL_TABLET
from .entity import TrinityEntity
from .tablets import Tablet


async def async_setup_entry(
    hass: HomeAssistant, entry: TrinityConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    tablet = entry.runtime_data
    toegevoegd = False

    @callback
    def _rol() -> None:
        nonlocal toegevoegd
        paneel = tablet.is_paneel
        if paneel is None:
            # Rol nog onbekend (net na een herstart van HA): niets veranderen.
            return
        register = er.async_get(hass)
        entity_id = register.async_get_entity_id("image", DOMAIN, f"{tablet.tablet_id}_foute_code")
        if paneel and not toegevoegd:
            toegevoegd = True
            async_add_entities([TrinityFouteCode(hass, tablet)])
        elif not paneel and entity_id is not None:
            # Geen alarmscherm op deze tablet: de foto-entity hoort er niet bij.
            toegevoegd = False
            register.async_remove(entity_id)

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAAL_TABLET.format(tablet.tablet_id), _rol))
    _rol()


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
