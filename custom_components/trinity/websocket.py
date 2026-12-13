"""De WebSocket-opdrachten waarmee tablets zich melden en hun staat doorgeven.

De tablet heeft al een ingelogde verbinding met HA (voor de bewegingssensoren). Daarover:

- ``trinity/verbind``: een abonnement. Het antwoord zegt of de tablet gekoppeld is, en zo
  niet, welke code hij moet tonen. Zolang het abonnement loopt, stuurt de integratie
  hierover opdrachten (scherm, helderheid, pagina).
- ``trinity/staat``: de actuele staat van de tablet, voor de entities.
- ``trinity/foto``: een momentopname (JPEG, base64) als antwoord op de opdracht ``foto``.
- ``trinity/gebeurtenis``: iets op de tablet waar HA van moet weten: een foute alarmcode, of het alarm
  is uitgeschakeld op het alarmscherm.
- ``trinity/opname``: een clip (beeld of geluid) bij een foute code, in stukken, na de gebeurtenis.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from datetime import datetime
import logging
import time
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, discovery_flow, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from . import opslag
from .const import (
    CONF_NAAM,
    CONF_TABLET_ID,
    DOMAIN,
    EVENT_FOUTE_CODE,
    EVENT_OPNAME,
    EVENT_UITGESCHAKELD,
    FOTO_WACHT,
    OPNAME_MAX,
    OPNAME_SOORTEN,
    OPNAME_WACHT,
    SIGNAAL_FOUTE_CODE,
    SIGNAAL_UITGESCHAKELD,
)
from .tablets import Ontvangst, Tablet, Tablets

_LOGGER = logging.getLogger(__name__)


@callback
def async_registreer(hass: HomeAssistant) -> None:
    """Registreer de opdrachten (één keer, als de integratie laadt)."""
    websocket_api.async_register_command(hass, ws_verbind)
    websocket_api.async_register_command(hass, ws_staat)
    websocket_api.async_register_command(hass, ws_foto)
    websocket_api.async_register_command(hass, ws_gebeurtenis)
    websocket_api.async_register_command(hass, ws_opname)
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
        vol.Required("soort"): vol.In(["foute_code", "uitgeschakeld"]),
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
    tijd = dt_util.utcnow()
    verzoek = gegevens.get("verzoek")
    # De foto volgt op dit bericht; nu al klaarzetten, zodat hij niet langs komt voordat we wachten.
    toekomst = tablet.verwacht_foto(hass, verzoek) if isinstance(verzoek, str) and verzoek else None
    if msg["soort"] == "uitgeschakeld":
        connection.send_result(msg["id"])
        entry.async_create_background_task(
            hass,
            _uitgeschakeld(hass, tablet, entry.entry_id, gegevens, verzoek, toekomst, tijd, connection.context(msg)),
            f"{DOMAIN} uitgeschakeld {tablet.naam}",
        )
        return
    # Een clip (beeld of geluid) komt daarna in stukken binnen onder een eigen verzoek.
    opname = gegevens.get("opname")
    opname_verzoek = gegevens.get("opname_verzoek")
    if opname in OPNAME_SOORTEN and isinstance(opname_verzoek, str) and opname_verzoek:
        _verlopen_weg(tablet)
        tablet.ontvangsten[opname_verzoek] = Ontvangst(opname, "foute_code", tijd)
    else:
        opname = None
    connection.send_result(msg["id"])
    entry.async_create_background_task(
        hass,
        _foute_code(hass, tablet, entry.entry_id, gegevens, verzoek, toekomst, tijd, opname, connection.context(msg)),
        f"{DOMAIN} foute code {tablet.naam}",
    )


async def _wacht_op_foto(
    tablet: Tablet, verzoek: str | None, toekomst: asyncio.Future[bytes | None] | None
) -> bytes | None:
    """Wacht kort op de foto die de tablet na een gebeurtenis stuurt."""
    if toekomst is None or verzoek is None:
        return None
    try:
        async with asyncio.timeout(FOTO_WACHT):
            return await toekomst
    except TimeoutError:
        _LOGGER.debug("Geen foto van %s bij de gebeurtenis", tablet.naam)
        return None
    finally:
        tablet.fotos.pop(verzoek, None)
        if not toekomst.done():
            toekomst.set_result(None)


async def _foute_code(
    hass: HomeAssistant,
    tablet: Tablet,
    entry_id: str,
    gegevens: dict[str, Any],
    verzoek: str | None,
    toekomst: asyncio.Future[bytes | None] | None,
    tijd: datetime,
    opname: str | None,
    context: Context,
) -> None:
    """Wacht kort op de foto, bewaar hem (image-entity en Media) en stuur het event."""
    foto = await _wacht_op_foto(tablet, verzoek, toekomst)
    image: str | None = None
    bewaard: opslag.Bewaard | None = None
    if foto:
        tablet.foute_code_foto = foto
        tablet.foute_code_tijd = dt_util.utcnow()
        async_dispatcher_send(hass, SIGNAAL_FOUTE_CODE.format(tablet.tablet_id))
        image = er.async_get(hass).async_get_entity_id("image", DOMAIN, f"{tablet.tablet_id}_foute_code")
        bewaard = await opslag.bewaar(hass, tablet.naam, tijd, "foute-code", ".jpg", foto)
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
            "foto_media": bewaard.media if bewaard else None,
            # Er komt nog een clip (beeld of geluid): dan volgt het event trinity_opname.
            "opname": opname,
        },
        context=context,
    )


async def _uitgeschakeld(
    hass: HomeAssistant,
    tablet: Tablet,
    entry_id: str,
    gegevens: dict[str, Any],
    verzoek: str | None,
    toekomst: asyncio.Future[bytes | None] | None,
    tijd: datetime,
    context: Context,
) -> None:
    """Het alarm is uitgeschakeld op het alarmscherm: wie (volgens het alarmpaneel), de foto en het event."""
    foto = await _wacht_op_foto(tablet, verzoek, toekomst)
    alarm = gegevens["alarm"] if isinstance(gegevens.get("alarm"), str) else None
    toestand = hass.states.get(alarm) if alarm else None
    # Alarmo (en andere panelen) zetten in changed_by de naam van de gebruiker bij de code.
    naam = toestand.attributes.get("changed_by") if toestand else None
    naam = naam.strip() if isinstance(naam, str) and naam.strip() else None
    image: str | None = None
    bewaard: opslag.Bewaard | None = None
    if foto:
        tablet.uitgeschakeld_foto = foto
        tablet.uitgeschakeld_tijd = dt_util.utcnow()
        tablet.uitgeschakeld_naam = naam
        async_dispatcher_send(hass, SIGNAAL_UITGESCHAKELD.format(tablet.tablet_id))
        image = er.async_get(hass).async_get_entity_id("image", DOMAIN, f"{tablet.tablet_id}_uitgeschakeld")
        bewaard = await opslag.bewaar(hass, tablet.naam, tijd, "uitgeschakeld", ".jpg", foto, naam=naam)
    apparaat = _zoek_apparaat(dr.async_get(hass), tablet.tablet_id, entry_id)
    _LOGGER.info("Alarm uitgeschakeld op %s%s", tablet.naam, f" door {naam}" if naam else "")
    hass.bus.async_fire(
        EVENT_UITGESCHAKELD,
        {
            "device_id": apparaat.id if apparaat else None,
            "tablet": tablet.naam,
            "alarm": alarm,
            "naam": naam,
            "foto": image,
            "foto_media": bewaard.media if bewaard else None,
        },
        context=context,
    )


@callback
def _verlopen_weg(tablet: Tablet) -> None:
    """Clips die te lang op zich laten wachten, vervallen."""
    nu = time.monotonic()
    for verzoek, ontvangst in list(tablet.ontvangsten.items()):
        if nu - ontvangst.begin > OPNAME_WACHT:
            _LOGGER.debug("Clip %s van %s kwam niet (op tijd) binnen", verzoek, tablet.naam)
            tablet.ontvangsten.pop(verzoek, None)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "trinity/opname",
        vol.Required("tablet_id"): str,
        vol.Required("verzoek"): str,
        vol.Required("deel"): vol.All(int, vol.Range(min=0)),
        vol.Required("data"): str,
        vol.Optional("laatste", default=False): bool,
    }
)
@callback
def ws_opname(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Een stuk van een clip bij een foute code. Alleen over de eigen verbinding, en alleen als er een verwacht wordt."""
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.get(msg["tablet_id"])
    if tablet is None or tablet.verbinding is not connection:
        connection.send_error(msg["id"], "not_found", "Tablet is niet via deze verbinding gemeld")
        return
    entry = tablets.entry(tablet.tablet_id)
    _verlopen_weg(tablet)
    verzoek: str = msg["verzoek"]
    ontvangst = tablet.ontvangsten.get(verzoek)
    if entry is None or ontvangst is None:
        connection.send_error(msg["id"], "not_found", "Geen clip verwacht onder dit verzoek")
        return
    if msg["deel"] != ontvangst.volgende:
        tablet.ontvangsten.pop(verzoek, None)
        connection.send_error(msg["id"], "invalid_format", f"Stuk {ontvangst.volgende} verwacht, {msg['deel']} gekregen")
        return
    try:
        stuk = base64.b64decode(msg["data"], validate=True)
    except (binascii.Error, ValueError):
        tablet.ontvangsten.pop(verzoek, None)
        connection.send_error(msg["id"], "invalid_format", "Geen geldige base64")
        return
    if len(ontvangst.data) + len(stuk) > OPNAME_MAX:
        tablet.ontvangsten.pop(verzoek, None)
        connection.send_error(msg["id"], "invalid_format", "Clip te groot")
        return
    ontvangst.data.extend(stuk)
    ontvangst.volgende += 1
    connection.send_result(msg["id"])
    if msg["laatste"]:
        tablet.ontvangsten.pop(verzoek, None)
        entry.async_create_background_task(
            hass,
            _bewaar_opname(hass, tablet, entry.entry_id, ontvangst, connection.context(msg)),
            f"{DOMAIN} opname {tablet.naam}",
        )


async def _bewaar_opname(
    hass: HomeAssistant, tablet: Tablet, entry_id: str, ontvangst: Ontvangst, context: Context
) -> None:
    """De clip is compleet: in Media zetten en het event trinity_opname sturen."""
    if not ontvangst.data:
        return
    aanleiding = ontvangst.aanleiding.replace("_", "-")
    bewaard = await opslag.bewaar(
        hass, tablet.naam, ontvangst.tijd, aanleiding, OPNAME_SOORTEN[ontvangst.soort], bytes(ontvangst.data)
    )
    if bewaard is None:
        return
    apparaat = _zoek_apparaat(dr.async_get(hass), tablet.tablet_id, entry_id)
    _LOGGER.info("Clip (%s) van %s bewaard: %s", ontvangst.soort, tablet.naam, bewaard.pad)
    hass.bus.async_fire(
        EVENT_OPNAME,
        {
            "device_id": apparaat.id if apparaat else None,
            "tablet": tablet.naam,
            "aanleiding": ontvangst.aanleiding,
            "soort": ontvangst.soort,
            "bestand": bewaard.pad,
            "media": bewaard.media,
            "grootte": len(ontvangst.data),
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
