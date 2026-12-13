"""Testopzet: Home Assistant met de eigen integratie geladen."""

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
async def camera_vooraf(hass: HomeAssistant) -> None:
    """Camera en image vóór de testverbinding laden: daarna kunnen ze geen webadressen meer toevoegen."""
    assert await async_setup_component(hass, "camera", {})
    assert await async_setup_component(hass, "image", {})


@pytest.fixture(autouse=True)
def mediamap(hass: HomeAssistant, tmp_path):
    """Opnames gaan in een eigen tijdelijke mediamap, niet in de testconfiguratie."""
    hass.config.media_dirs = {"local": str(tmp_path / "media")}
    return tmp_path / "media"
