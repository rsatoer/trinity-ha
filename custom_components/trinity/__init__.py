"""Trinity: wandtablets met de Trinity-app als apparaat in Home Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from . import diensten, frigate, opslag, websocket
from .const import (
    CONF_FRIGATE,
    CONF_GITHUB_TOKEN,
    CONF_NAAM,
    CONF_OPNAMES_DAGEN,
    CONF_TABLET_ID,
    DOMAIN,
    OPNAMES_DAGEN,
    SIGNAAL_FRIGATE,
    SIGNAAL_RELEASES,
    SIGNAAL_TABLET,
    SOORT,
    SOORT_TABLET,
)
from .releases import ApkView, Releases
from .tablets import Tablet, Tablets

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type TrinityConfigEntry = ConfigEntry[Tablet]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Eén keer bij het laden: de opdrachten voor tablets en de acties."""
    hass.data[DOMAIN] = Tablets(hass)
    websocket.async_registreer(hass)
    diensten.async_registreer(hass)
    hass.http.register_view(ApkView())
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TrinityConfigEntry) -> bool:
    """Een koppeling laden. De ontvangst (hub) heeft zelf geen apparaten, wel de updates van de app."""
    if entry.data.get(SOORT) != SOORT_TABLET:
        await _start_releases(hass, entry)
        _start_opruimen(hass, entry)
        # Na het opslaan van de opties (adres van Frigate) meteen zichtbaar bij de schakelaars.
        async_dispatcher_send(hass, SIGNAAL_FRIGATE)
        return True
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.zoek_of_maak(entry.data[CONF_TABLET_ID], entry.data[CONF_NAAM])
    entry.runtime_data = tablet
    if tablet.code is not None:
        # Net gekoppeld: de tablet hoeft de code niet meer te tonen.
        tablet.code = None
        tablet.stuur("gekoppeld")
        _LOGGER.info("Tablet %s gekoppeld", tablet.naam)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Staat de tablet in Frigate, dan houdt Trinity adres en wachtwoord daar bij.
    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAAL_TABLET.format(tablet.tablet_id), partial(frigate.volg, hass, entry, tablet)
        )
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TrinityConfigEntry) -> bool:
    if entry.data.get(SOORT) != SOORT_TABLET:
        tablets: Tablets = hass.data[DOMAIN]
        tablets.releases = None
        async_dispatcher_send(hass, SIGNAAL_RELEASES)
        return True
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _start_releases(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Met een GitHub-token in de opties: kijken of er een nieuwe versie van de app is."""
    entry.async_on_unload(entry.add_update_listener(_opties_gewijzigd))
    token = entry.options.get(CONF_GITHUB_TOKEN)
    if not token:
        return
    releases = Releases(hass, entry, token)
    tablets: Tablets = hass.data[DOMAIN]
    tablets.releases = releases
    entry.async_on_unload(releases.async_add_listener(lambda: async_dispatcher_send(hass, SIGNAAL_RELEASES)))
    # Niet blijven hangen als GitHub even weg is: de update-entities tonen dan nog niets.
    await releases.async_refresh()
    async_dispatcher_send(hass, SIGNAAL_RELEASES)


def _start_opruimen(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Oude opnames (foto's en clips in Media) elke dag opruimen, als dat in de opties staat."""
    dagen = int(entry.options.get(CONF_OPNAMES_DAGEN, OPNAMES_DAGEN))
    if dagen <= 0:
        return

    async def ruim(_nu: datetime | None = None) -> None:
        await opslag.ruim_op(hass, dagen)

    entry.async_on_unload(async_track_time_interval(hass, ruim, timedelta(hours=24)))
    entry.async_create_background_task(hass, ruim(), f"{DOMAIN} opnames opruimen")


async def _opties_gewijzigd(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Een tablet ontkoppeld: weg uit Frigate, een nieuwe code, en weer zichtbaar bij Ontdekt."""
    if entry.data.get(SOORT) != SOORT_TABLET:
        return
    tablets: Tablets | None = hass.data.get(DOMAIN)
    tablet = tablets.get(entry.data[CONF_TABLET_ID]) if tablets else None
    if entry.options.get(CONF_FRIGATE):
        try:
            await frigate.async_verwijderen(hass, entry, tablet, ontkoppeld=True)
        except frigate.FrigateFout as err:
            _LOGGER.warning("Camera %s uit Frigate halen mislukt: %s", entry.options[CONF_FRIGATE], err)
    if tablet is None:
        return
    tablet.maak_code()
    if tablet.stuur("ontkoppeld", code=tablet.code):
        websocket.start_koppelen(hass, tablet)
