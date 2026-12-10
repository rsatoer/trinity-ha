"""De WebSocket-opdrachten waarmee tablets zich melden en hun staat doorgeven.

De tablet heeft al een ingelogde verbinding met HA (voor de bewegingssensoren). Daarover:

- ``trinity/verbind``: een abonnement. Het antwoord zegt of de tablet gekoppeld is, en zo
  niet, welke code hij moet tonen. Zolang het abonnement loopt, stuurt de integratie
  hierover opdrachten (scherm, helderheid, pagina).
- ``trinity/staat``: de actuele staat van de tablet, voor de entities.
- ``trinity/foto``: een momentopname (JPEG, base64) als antwoord op de opdracht ``foto``.
- ``trinity/gebeurtenis``: iets op de tablet waar HA van moet weten, zoals een foute alarmcode.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, discovery_flow, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .const import (
    CONF_NAAM,
    CONF_TABLET_ID,
    DOMAIN,
    EVENT_FOUTE_CODE,
    FOTO_WACHT,
    SIGNAAL_FOUTE_CODE,
)
from .tablets import Tablet, Tablets

_LOGGER = logging.getLogger(__name__)


@callback
def async_registreer(hass: HomeAssistant) -> None:
    """Registreer de opdrachten (één keer, als de integratie laadt)."""
    websocket_api.async_register_command(hass, ws_verbind)
    websocket_api.async_register_command(hass, ws_staat)
    websocket_api.async_register_command(hass, ws_foto)
    websocket_api.async_register_command(hass, ws_gebeurtenis)
    websocket_api.async_register_command(hass, ws_speakers)


@callback
def start_koppelen(hass: HomeAssistant, tablet: Tablet) -> None:
    """Zorg voor een koppelcode en laat HA de tablet als 'ontdekt' tonen."""
    if tablet.code is None:
        tablet.maak_code()
    discovery_flow.async_create_flow(
        hass,
        DOMAIN,
        context={"source": SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_TABLET_ID: tablet.tablet_id, CONF_NAAM: tablet.naam},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "trinity/verbind",
        vol.Required("tablet_id"): str,
        vol.Required("naam"): str,
        vol.Optional("merk"): str,
        vol.Optional("model"): str,
        vol.Optional("app_versie"): str,
    }
)
@callback
def ws_verbind(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Een tablet meldt zich aan en blijft luisteren naar opdrachten."""
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.zoek_of_maak(msg["tablet_id"], msg["naam"])
    tablet.naam = msg["naam"]
    tablet.merk = msg.get("merk", tablet.merk)
    tablet.model = msg.get("model", tablet.model)
    tablet.app_versie = msg.get("app_versie", tablet.app_versie)

    # Een nieuwe verbinding van dezelfde tablet vervangt de oude.
    tablet.verbinding = connection
    tablet.abonnement = msg["id"]

    @callback
    def afmelden() -> None:
        if tablet.verbinding is connection and tablet.abonnement == msg["id"]:
            tablet.verbinding = None
            tablet.abonnement = None
            tablets.meld(tablet)

    connection.subscriptions[msg["id"]] = afmelden

    gekoppeld = tablets.is_gekoppeld(tablet.tablet_id)
    if gekoppeld:
        tablet.code = None
        _werk_apparaat_bij(hass, tablet)
    else:
        start_koppelen(hass, tablet)

    connection.send_result(msg["id"], {"gekoppeld": gekoppeld, "code": tablet.code})
    tablets.meld(tablet)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "trinity/staat",
        vol.Required("tablet_id"): str,
        vol.Required("staat"): dict,
    }
)
@callback
def ws_staat(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """De tablet geeft zijn staat door."""
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.get(msg["tablet_id"])
    if tablet is None:
        connection.send_error(msg["id"], "not_found", "Tablet heeft zich nog niet gemeld")
        return
    staat: dict[str, Any] = msg["staat"]
    tablet.staat = staat
    naam = staat.get("naam")
    if isinstance(naam, str) and naam and naam != tablet.naam:
        tablet.naam = naam
        _werk_apparaat_bij(hass, tablet)
    connection.send_result(msg["id"])
    tablets.meld(tablet)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "trinity/foto",
        vol.Required("tablet_id"): str,
        vol.Required("verzoek"): str,
        vol.Required("jpeg"): str,
    }
)
@callback
def ws_foto(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """De tablet stuurt een momentopname. Alleen over de eigen verbinding van die tablet."""
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.get(msg["tablet_id"])
    if tablet is None or tablet.verbinding is not connection:
        connection.send_error(msg["id"], "not_found", "Tablet is niet via deze verbinding gemeld")
        return
    try:
        jpeg = base64.b64decode(msg["jpeg"], validate=True)
    except (binascii.Error, ValueError):
        connection.send_error(msg["id"], "invalid_format", "Geen geldige base64")
        return
    tablet.foto_ontvangen(msg["verzoek"], jpeg)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "trinity/gebeurtenis",
        vol.Required("tablet_id"): str,
        vol.Required("soort"): vol.In(["foute_code"]),
        vol.Optional("gegevens", default=dict): dict,
    }
)
@callback
def ws_gebeurtenis(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Een gebeurtenis van een gekoppelde tablet. Alleen over de eigen verbinding van die tablet."""
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.get(msg["tablet_id"])
    if tablet is None or tablet.verbinding is not connection:
        connection.send_error(msg["id"], "not_found", "Tablet is niet via deze verbinding gemeld")
        return
    entry = tablets.entry(tablet.tablet_id)
    if entry is None:
        connection.send_error(msg["id"], "not_found", "Tablet is niet gekoppeld")
        return
    gegevens: dict[str, Any] = msg["gegevens"]
    verzoek = gegevens.get("verzoek")
    # De foto volgt op dit bericht; nu al klaarzetten, zodat hij niet langs komt voordat we wachten.
    toekomst = tablet.verwacht_foto(hass, verzoek) if isinstance(verzoek, str) and verzoek else None
    connection.send_result(msg["id"])
    entry.async_create_background_task(
        hass,
        _foute_code(hass, tablet, entry.entry_id, gegevens, verzoek, toekomst, connection.context(msg)),
        f"{DOMAIN} foute code {tablet.naam}",
    )


async def _foute_code(
    hass: HomeAssistant,
    tablet: Tablet,
    entry_id: str,
    gegevens: dict[str, Any],
    verzoek: str | None,
    toekomst: asyncio.Future[bytes | None] | None,
    context: Context,
) -> None:
    """Wacht kort op de foto, bewaar hem voor de image-entity en stuur het event."""
    foto: bytes | None = None
    if toekomst is not None and verzoek is not None:
        try:
            async with asyncio.timeout(FOTO_WACHT):
                foto = await toekomst
        except TimeoutError:
            _LOGGER.debug("Geen foto van %s bij de foute code", tablet.naam)
        finally:
            tablet.fotos.pop(verzoek, None)
            if not toekomst.done():
                toekomst.set_result(None)
    image: str | None = None
    if foto:
        tablet.foute_code_foto = foto
        tablet.foute_code_tijd = dt_util.utcnow()
        async_dispatcher_send(hass, SIGNAAL_FOUTE_CODE.format(tablet.tablet_id))
        image = er.async_get(hass).async_get_entity_id("image", DOMAIN, f"{tablet.tablet_id}_foute_code")
    apparaat = _zoek_apparaat(dr.async_get(hass), tablet.tablet_id, entry_id)
    te_vaak = gegevens.get("te_vaak") is True
    _LOGGER.info(
        "Foute alarmcode op %s%s%s",
        tablet.naam,
        f" (poging {_getal(gegevens.get('poging'))})" if _getal(gegevens.get("poging")) else "",
        ": te vaak, het alarm gaat af" if te_vaak else "",
    )
    hass.bus.async_fire(
        EVENT_FOUTE_CODE,
        {
            "device_id": apparaat.id if apparaat else None,
            "tablet": tablet.naam,
            "alarm": gegevens["alarm"] if isinstance(gegevens.get("alarm"), str) else None,
            "poging": _getal(gegevens.get("poging")),
            "max": _getal(gegevens.get("max")),
            "te_vaak": te_vaak,
            "foto": image,
        },
        context=context,
    )


def _getal(waarde: Any) -> int | None:
    """Een geheel getal uit de gegevens van de tablet, of None."""
    return waarde if isinstance(waarde, int) and not isinstance(waarde, bool) else None


@callback
def _werk_apparaat_bij(hass: HomeAssistant, tablet: Tablet) -> None:
    """Naam en versie van het apparaat (en de titel van de koppeling) gelijk houden aan de tablet."""
    tablets: Tablets = hass.data[DOMAIN]
    entry = tablets.entry(tablet.tablet_id)
    if entry is None:
        return
    if entry.title != tablet.naam:
        hass.config_entries.async_update_entry(
            entry, title=tablet.naam, data={**entry.data, CONF_NAAM: tablet.naam}
        )
    register = dr.async_get(hass)
    apparaat = _zoek_apparaat(register, tablet.tablet_id, entry.entry_id)
    if apparaat is not None:
        register.async_update_device(
            apparaat.id,
            name=tablet.naam,
            manufacturer=tablet.merk,
            model=tablet.model,
            sw_version=tablet.app_versie,
        )


def _zoek_apparaat(register: dr.DeviceRegistry, tablet_id: str, entry_id: str) -> dr.DeviceEntry | None:
    """Het apparaat van een tablet. Sinds HA 2026.8 zoek je binnen de config entry."""
    zoek = getattr(register, "async_get_device_by_identifier", None)
    if zoek is not None:
        return zoek((DOMAIN, tablet_id), entry_id)
    return register.async_get_device(identifiers={(DOMAIN, tablet_id)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "trinity/speakers",
        vol.Required("tablet_id"): str,
    }
)
@callback
def ws_speakers(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """De speakers (media_player) in dezelfde ruimte als de tablet, voor "antwoord in deze ruimte".

    Alleen over de eigen verbinding van die tablet. De ruimte is die van het apparaat in HA; een speaker
    telt mee als zijn eigen ruimte, of anders die van zijn apparaat, gelijk is. Google Cast eerst.
    """
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.get(msg["tablet_id"])
    if tablet is None or tablet.verbinding is not connection:
        connection.send_error(msg["id"], "not_found", "Tablet is niet via deze verbinding gemeld")
        return
    apparaten = dr.async_get(hass)
    entities = er.async_get(hass)
    entry = tablets.entry(tablet.tablet_id)
    apparaat = _zoek_apparaat(apparaten, tablet.tablet_id, entry.entry_id) if entry else None
    ruimte_id = apparaat.area_id if apparaat else None
    if ruimte_id is None:
        connection.send_result(msg["id"], {"ruimte": None, "speakers": []})
        return
    ruimte = ar.async_get(hass).async_get_area(ruimte_id)
    speakers: list[dict[str, Any]] = []
    for item in entities.entities.values():
        if item.domain != "media_player" or item.platform == DOMAIN or item.disabled:
            continue
        eigen = item.area_id
        if eigen is None and item.device_id:
            speaker_apparaat = apparaten.async_get(item.device_id)
            eigen = speaker_apparaat.area_id if speaker_apparaat else None
        if eigen != ruimte_id:
            continue
        toestand = hass.states.get(item.entity_id)
        speakers.append(
            {
                "entity_id": item.entity_id,
                "naam": (toestand.name if toestand else None) or item.name or item.original_name or item.entity_id,
                "platform": item.platform,
                "staat": toestand.state if toestand else None,
            }
        )
    speakers.sort(key=lambda s: (s["platform"] != "cast", s["staat"] in (None, "unavailable"), s["naam"]))
    connection.send_result(msg["id"], {"ruimte": ruimte.name if ruimte else None, "speakers": speakers})
