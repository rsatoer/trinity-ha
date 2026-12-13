"""Koppelen: de integratie één keer toevoegen, en daarna per tablet bevestigen met een code."""

from __future__ import annotations

import hmac
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.typing import DiscoveryInfoType

from .const import (
    APP_REPO,
    CONF_CODE,
    CONF_FRIGATE_URL,
    CONF_GITHUB_TOKEN,
    CONF_NAAM,
    CONF_OPNAMES_DAGEN,
    CONF_TABLET_ID,
    DOMAIN,
    HUB_ID,
    OPNAMES_DAGEN,
    SOORT,
    SOORT_HUB,
    SOORT_TABLET,
)
from .frigate import FrigateAdres, FrigateApi, FrigateFout, maak_url
from .releases import controleer_token
from .tablets import Tablets

_LOGGER = logging.getLogger(__name__)


class TrinityConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow voor Trinity."""

    VERSION = 1

    def __init__(self) -> None:
        self._tablet_id: str | None = None
        self._naam: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return TrinityOpties()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        """Alleen de integratie zelf (de hub) heeft opties; een tablet niet."""
        return config_entry.data.get(SOORT) == SOORT_HUB

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """De integratie toevoegen: daarna kunnen tablets zich melden."""
        await self.async_set_unique_id(HUB_ID)
        self._abort_if_unique_id_configured(error="hub_bestaat")
        if user_input is not None:
            return self.async_create_entry(title="Trinity", data={SOORT: SOORT_HUB})
        return self.async_show_form(step_id="user")

    async def async_step_integration_discovery(
        self, discovery_info: DiscoveryInfoType
    ) -> ConfigFlowResult:
        """Een tablet heeft zich gemeld en is nog niet gekoppeld."""
        self._tablet_id = discovery_info[CONF_TABLET_ID]
        self._naam = discovery_info[CONF_NAAM]
        await self.async_set_unique_id(self._tablet_id)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"naam": self._naam}
        return await self.async_step_bevestig()

    async def async_step_bevestig(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Bevestigen met de code die op de tablet staat."""
        errors: dict[str, str] = {}
        if user_input is not None:
            tablets: Tablets | None = self.hass.data.get(DOMAIN)
            tablet = tablets.get(self._tablet_id) if tablets and self._tablet_id else None
            code = re.sub(r"\D", "", user_input[CONF_CODE])
            if tablet is None or tablet.code is None:
                errors["base"] = "tablet_weg"
            elif not hmac.compare_digest(code, tablet.code):
                errors[CONF_CODE] = "code_onjuist"
            else:
                return self.async_create_entry(
                    title=tablet.naam,
                    data={SOORT: SOORT_TABLET, CONF_TABLET_ID: tablet.tablet_id, CONF_NAAM: tablet.naam},
                )
        return self.async_show_form(
            step_id="bevestig",
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            errors=errors,
            description_placeholders={"naam": self._naam or ""},
        )


class TrinityOpties(OptionsFlow):
    """Opties van de integratie: het GitHub-token voor updates van de app, eventueel het adres van Frigate,
    en hoe lang opnames van het alarmscherm (in Media) bewaard blijven."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            token = str(user_input.get(CONF_GITHUB_TOKEN) or "").strip()
            frigate = maak_url(str(user_input.get(CONF_FRIGATE_URL) or ""))
            if token:
                try:
                    fout = await controleer_token(self.hass, token)
                except Exception:  # noqa: BLE001 - een melding in het formulier, nooit "Unknown error"
                    _LOGGER.exception("GitHub-token controleren mislukt")
                    fout = "cannot_connect"
                if fout:
                    errors["base"] = fout
            if frigate:
                try:
                    await FrigateApi(self.hass, FrigateAdres(url=frigate)).vraag("GET", "version")
                except FrigateFout as err:
                    _LOGGER.info("Frigate op %s: %s", frigate, err)
                    errors[CONF_FRIGATE_URL] = "frigate_onbereikbaar"
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Frigate op %s controleren mislukt", frigate)
                    errors[CONF_FRIGATE_URL] = "frigate_onbereikbaar"
            if not errors:
                # Leeg laten haalt een waarde weg: geen updates via HA, of het adres van de Frigate-integratie.
                data = {}
                if token:
                    data[CONF_GITHUB_TOKEN] = token
                if frigate:
                    data[CONF_FRIGATE_URL] = frigate
                data[CONF_OPNAMES_DAGEN] = int(user_input.get(CONF_OPNAMES_DAGEN, OPNAMES_DAGEN))
                return self.async_create_entry(data=data)
        opties = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_GITHUB_TOKEN, description={"suggested_value": opties.get(CONF_GITHUB_TOKEN, "")}
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional(
                    CONF_FRIGATE_URL, description={"suggested_value": opties.get(CONF_FRIGATE_URL, "")}
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
                vol.Required(
                    CONF_OPNAMES_DAGEN, default=int(opties.get(CONF_OPNAMES_DAGEN, OPNAMES_DAGEN))
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=3650, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="d")
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
            description_placeholders={"repo": APP_REPO},
        )
