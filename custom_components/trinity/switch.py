"""Scherm aan of uit, wekken bij beweging, en de camera van de tablet in Frigate."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import TrinityConfigEntry, frigate
from .const import CONF_FRIGATE, CONF_FRIGATE_GELUID, CONF_FRIGATE_MAAT, SIGNAAL_FRIGATE
from .entity import TrinityEntity
from .tablets import Tablet


async def async_setup_entry(
    hass: HomeAssistant, entry: TrinityConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    tablet = entry.runtime_data
    async_add_entities(
        [SchermSchakelaar(tablet, "scherm"), WekkenSchakelaar(tablet, "wekken"), FrigateSchakelaar(tablet, entry)]
    )


class SchermSchakelaar(TrinityEntity, SwitchEntity):
    """Aan: scherm aan en Trinity in beeld. Uit: scherm uit (vraagt apparaatbeheer op de tablet)."""

    @property
    def available(self) -> bool:
        # Alleen een wandpaneel: bij Achtergrond en Smartspeaker is het scherm niet van Trinity.
        return super().available and self.is_paneel()

    @property
    def is_on(self) -> bool | None:
        return self.staat("scherm")

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.stuur("scherm", aan=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.stuur("scherm", aan=False)


class WekkenSchakelaar(TrinityEntity, SwitchEntity):
    """Wekken bij beweging. Uit: sensoren en camera zetten het scherm niet aan; Camerabeweging blijft gemeld."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        # Oudere versies van de app kennen deze schakelaar nog niet; buiten een wandpaneel wekt Trinity niet.
        return super().available and "wekken" in self._tablet.staat and self.is_paneel()

    @property
    def is_on(self) -> bool | None:
        return self.staat("wekken")

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.stuur("wekken", aan=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.stuur("wekken", aan=False)


class FrigateSchakelaar(TrinityEntity, SwitchEntity):
    """Aan: de camera van de tablet staat in Frigate (via go2rtc). Uit: Trinity haalt hem eruit."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, tablet: Tablet, entry: TrinityConfigEntry) -> None:
        super().__init__(tablet, "frigate")
        self._entry = entry

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAAL_FRIGATE, self.async_write_ha_state))

    @property
    def available(self) -> bool:
        # Weghalen kan altijd; toevoegen alleen met een verbonden tablet en een Frigate om naartoe te gaan.
        if self.is_on:
            return True
        return super().available and frigate.zoek_adres(self.hass) is not None

    @property
    def is_on(self) -> bool:
        return bool(self._entry.options.get(CONF_FRIGATE))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attr: dict[str, Any] = {}
        if naam := self._entry.options.get(CONF_FRIGATE):
            attr["camera"] = naam
        if maat := self._entry.options.get(CONF_FRIGATE_MAAT):
            attr["detectiemaat"] = maat
        if nu := frigate.streammaat(self._tablet):
            attr["streammaat"] = f"{nu[0]}x{nu[1]}"
        if self._entry.options.get(CONF_FRIGATE):
            attr["geluid"] = bool(self._entry.options.get(CONF_FRIGATE_GELUID))
        if self._tablet.frigate_fout:
            attr["fout"] = self._tablet.frigate_fout
        return attr

    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await frigate.async_toevoegen(self.hass, self._entry, self._tablet)
        finally:
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await frigate.async_verwijderen(self.hass, self._entry, self._tablet)
        finally:
            self.async_write_ha_state()
