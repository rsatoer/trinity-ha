"""Acties: een pagina tonen of herladen op een tablet, de camera op afroep wekken, en Trinity laten praten.

- ``trinity.zeg``: de tablet spreekt een vaste tekst uit (met de stem van de assistent, zonder AI).
- ``trinity.vraag``: de tablet stelt een tekst als vraag aan Trinity en spreekt het antwoord uit; daarna
  luistert hij even, zodat je zonder wekwoord kunt reageren. Reageert de assistent niet (storing, of geen
  antwoord binnen tien seconden), dan spreekt de tablet ``reserve_tekst`` uit.
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .const import DOMAIN
from .tablets import Tablet, Tablets

DIENST_TOON = "toon_pagina"
DIENST_HERLAAD = "herlaad_pagina"
DIENST_WEKKEN = "camera_wekken"
DIENST_ZEG = "zeg"
DIENST_VRAAG = "vraag"
ATTR_TABLET = "tablet"
ATTR_PAGINA = "pagina"
ATTR_MINUTEN = "minuten"
ATTR_TEKST = "tekst"
ATTR_RESERVE_TEKST = "reserve_tekst"
ATTR_LUISTEREN = "luisteren"
# Zo lang mag een tekst zijn (de assistent en de stem krijgen hem in één keer).
MAX_TEKST = 2000

SCHEMA_TOON = vol.Schema({vol.Required(ATTR_TABLET): cv.string, vol.Required(ATTR_PAGINA): cv.string})
SCHEMA_HERLAAD = vol.Schema({vol.Required(ATTR_TABLET): cv.string, vol.Optional(ATTR_PAGINA): cv.string})
SCHEMA_WEKKEN = vol.Schema(
    {
        vol.Required(ATTR_TABLET): cv.string,
        vol.Optional(ATTR_MINUTEN, default=5): vol.All(vol.Coerce(int), vol.Range(min=1, max=120)),
    }
)


_TEKST = vol.All(cv.string, vol.Strip, vol.Length(min=1, max=MAX_TEKST))
SCHEMA_ZEG = vol.Schema({vol.Required(ATTR_TABLET): cv.string, vol.Required(ATTR_TEKST): _TEKST})
SCHEMA_VRAAG = vol.Schema(
    {
        vol.Required(ATTR_TABLET): cv.string,
        vol.Required(ATTR_TEKST): _TEKST,
        vol.Optional(ATTR_RESERVE_TEKST): vol.Any(None, vol.All(cv.string, vol.Strip, vol.Length(max=MAX_TEKST))),
        vol.Optional(ATTR_LUISTEREN, default=True): cv.boolean,
    }
)


@callback
def async_registreer(hass: HomeAssistant) -> None:
    hass.services.async_register(DOMAIN, DIENST_TOON, _toon, schema=SCHEMA_TOON)
    hass.services.async_register(DOMAIN, DIENST_HERLAAD, _herlaad, schema=SCHEMA_HERLAAD)
    hass.services.async_register(DOMAIN, DIENST_WEKKEN, _wekken, schema=SCHEMA_WEKKEN)
    hass.services.async_register(DOMAIN, DIENST_ZEG, _zeg, schema=SCHEMA_ZEG)
    hass.services.async_register(DOMAIN, DIENST_VRAAG, _vraag, schema=SCHEMA_VRAAG)


def _fout(sleutel: str, **plaatshouders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN, translation_key=sleutel, translation_placeholders=plaatshouders
    )


def _tablet(hass: HomeAssistant, apparaat_id: str) -> Tablet:
    """Het apparaat uit de actie → de tablet, die verbonden moet zijn."""
    apparaat = dr.async_get(hass).async_get(apparaat_id)
    tablet_id = next((i for d, i in apparaat.identifiers if d == DOMAIN), None) if apparaat else None
    tablets: Tablets = hass.data[DOMAIN]
    tablet = tablets.get(tablet_id) if tablet_id else None
    if tablet is None:
        raise _fout("onbekende_tablet")
    if not tablet.verbonden:
        raise _fout("niet_verbonden", naam=tablet.naam)
    return tablet


def _pagina_id(tablet: Tablet, pagina: str) -> str:
    """Een pagina op id of op naam (hoofdletters maken niet uit)."""
    paginas = tablet.staat.get("paginas") or []
    for p in paginas:
        if str(p.get("id")) == pagina:
            return pagina
    for p in paginas:
        if str(p.get("naam", "")).casefold() == pagina.casefold():
            return str(p.get("id"))
    raise _fout("onbekende_pagina", pagina=pagina, naam=tablet.naam)


async def _toon(call: ServiceCall) -> None:
    tablet = _tablet(call.hass, call.data[ATTR_TABLET])
    tablet.stuur("pagina", id=_pagina_id(tablet, call.data[ATTR_PAGINA]))


async def _herlaad(call: ServiceCall) -> None:
    tablet = _tablet(call.hass, call.data[ATTR_TABLET])
    pagina = call.data.get(ATTR_PAGINA)
    tablet.stuur("herlaad", id=_pagina_id(tablet, pagina) if pagina else None)


async def _wekken(call: ServiceCall) -> None:
    """De camera op afroep wekken; staat de camera niet op afroep, dan doet de tablet er niets mee."""
    tablet = _tablet(call.hass, call.data[ATTR_TABLET])
    tablet.stuur("camera_wek", seconden=call.data[ATTR_MINUTEN] * 60, door="actie trinity.camera_wekken")


def _met_assistent(hass: HomeAssistant, apparaat_id: str) -> Tablet:
    """De tablet, die de assistent aan moet hebben (oudere apps melden dat niet: dan proberen)."""
    tablet = _tablet(hass, apparaat_id)
    if tablet.assistent_aan is False:
        raise _fout("assistent_uit", naam=tablet.naam)
    return tablet


async def _zeg(call: ServiceCall) -> None:
    """Een vaste tekst uitspreken, met de visual erbij."""
    tablet = _met_assistent(call.hass, call.data[ATTR_TABLET])
    tablet.stuur("zeg", tekst=call.data[ATTR_TEKST])


async def _vraag(call: ServiceCall) -> None:
    """Een tekst als vraag aan Trinity; het antwoord klinkt op de tablet (of de speaker die daar gekozen is)."""
    tablet = _met_assistent(call.hass, call.data[ATTR_TABLET])
    reserve = call.data.get(ATTR_RESERVE_TEKST) or None
    tablet.stuur(
        "vraag",
        tekst=call.data[ATTR_TEKST],
        reserve_tekst=reserve,
        luisteren=call.data[ATTR_LUISTEREN],
    )
