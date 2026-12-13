"""De foto's van het alarmscherm: bij de laatste foute code en bij het laatste uitschakelen.

Alleen het wandpaneel heeft een alarmscherm. Meldt een tablet een andere rol (achtergrond,
smartspeaker), dan verdwijnen deze entities; wordt hij wandpaneel, dan komen ze (terug).
Na een herstart van HA tonen ze de laatste foto uit Media (HA › Media › My media › trinity).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import TrinityConfigEntry, opslag
from .const import DOMAIN, SIGNAAL_FOUTE_CODE, SIGNAAL_TABLET, SIGNAAL_UITGESCHAKELD
from .entity import TrinityEntity
from .tablets import Tablet

SLEUTELS = ("foute_code", "uitgeschakeld")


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
        if paneel and not toegevoegd:
            toegevoegd = True
            async_add_entities([TrinityFouteCode(hass, tablet), TrinityUitgeschakeld(hass, tablet)])
        elif not paneel:
            # Geen alarmscherm op deze tablet: de foto-entities horen er niet bij.
            toegevoegd = False
            for sleutel in SLEUTELS:
                entity_id = register.async_get_entity_id("image", DOMAIN, f"{tablet.tablet_id}_{sleutel}")
                if entity_id is not None:
                    register.async_remove(entity_id)

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAAL_TABLET.format(tablet.tablet_id), _rol))
    _rol()


class _AlarmFoto(TrinityEntity, ImageEntity):
    """Een foto van het alarmscherm; na een herstart van HA de laatste uit Media."""

    _attr_content_type = "image/jpeg"
    _signaal: str
    _aanleiding: str

    def __init__(self, hass: HomeAssistant, tablet: Tablet, sleutel: str) -> None:
        TrinityEntity.__init__(self, tablet, sleutel)
        ImageEntity.__init__(self, hass)

    @property
    def available(self) -> bool:
        # De laatste foto blijft te bekijken, ook als de tablet even weg is.
        return True

    def _foto(self) -> bytes | None:
        raise NotImplementedError

    def _herstel(self, laatste: opslag.Laatste) -> None:
        raise NotImplementedError

    async def async_image(self) -> bytes | None:
        return self._foto()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._signaal.format(self._tablet.tablet_id), self._nieuwe_foto)
        )
        if self._foto() is None:
            laatste = await opslag.laatste(self.hass, self._tablet.naam, self._aanleiding)
            if laatste is not None and self._foto() is None:
                self._herstel(laatste)
                self.async_update_token()
                self.async_write_ha_state()

    @callback
    def _nieuwe_foto(self) -> None:
        # Een nieuw token, zodat een dashboard de nieuwe foto ophaalt in plaats van de oude uit de cache.
        self.async_update_token()
        self.async_write_ha_state()


class TrinityFouteCode(_AlarmFoto):
    """De foto die de tablet maakte bij de laatste foute code."""

    _signaal = SIGNAAL_FOUTE_CODE
    _aanleiding = "foute-code"

    def __init__(self, hass: HomeAssistant, tablet: Tablet) -> None:
        super().__init__(hass, tablet, "foute_code")

    @property
    def image_last_updated(self) -> datetime | None:
        return self._tablet.foute_code_tijd

    def _foto(self) -> bytes | None:
        return self._tablet.foute_code_foto

    def _herstel(self, laatste: opslag.Laatste) -> None:
        self._tablet.foute_code_foto = laatste.inhoud
        self._tablet.foute_code_tijd = laatste.tijd


class TrinityUitgeschakeld(_AlarmFoto):
    """De foto bij het laatste uitschakelen op het alarmscherm, met wie het deed."""

    _signaal = SIGNAAL_UITGESCHAKELD
    _aanleiding = "uitgeschakeld"

    def __init__(self, hass: HomeAssistant, tablet: Tablet) -> None:
        super().__init__(hass, tablet, "uitgeschakeld")

    @property
    def image_last_updated(self) -> datetime | None:
        return self._tablet.uitgeschakeld_tijd

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"naam": self._tablet.uitgeschakeld_naam}

    def _foto(self) -> bytes | None:
        return self._tablet.uitgeschakeld_foto

    def _herstel(self, laatste: opslag.Laatste) -> None:
        self._tablet.uitgeschakeld_foto = laatste.inhoud
        self._tablet.uitgeschakeld_tijd = laatste.tijd
        self._tablet.uitgeschakeld_naam = laatste.naam
