"""Tablets als camera in Frigate: toevoegen, bijhouden en weghalen via de API van Frigate.

Zo doet de wizard van Frigate (0.18) het zelf ook, zonder herstart:

- go2rtc in Frigate haalt de stream van de tablet op (één verbinding met de tablet);
- de camera in Frigate leest die restream op ``rtsp://127.0.0.1:8554/<naam>``;
- een nieuw adres of wachtwoord van de tablet gaat alleen naar go2rtc: de camera blijft gelijk.

Een andere beeldmaat (staand/liggend, andere kwaliteit) vraagt in Frigate nog een herstart. Dat
doet Trinity niet: de schakelaar laat de detectiemaat en de streammaat zien, en het logboek meldt
het verschil.

Frigate decodeert een Trinity-camera zonder hardwareversnelling (``hwaccel_args: []``): de stream is
klein, en de VAAPI-decoder liet ffmpeg met deze streams om de paar minuten vastlopen.

Heeft de tablet geluid in de stream (AAC), dan neemt Frigate met geluid op
(``output_args.record: preset-record-generic-audio-copy``); anders zonder. Dat geldt na de volgende
herstart van Frigate.

Staat de camera op afroep, dan zet Trinity hem in Frigate uit terwijl hij slaapt en weer aan als hij
wakker wordt. Dat gaat tijdens het draaien (het commando ``<camera>/enabled/set`` over de websocket
van Frigate), zonder de config te wijzigen.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
import logging
import re
import time
from typing import Any

import aiohttp
from yarl import URL

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_FRIGATE,
    CONF_FRIGATE_BRON,
    CONF_FRIGATE_GELUID,
    CONF_FRIGATE_HWACCEL,
    CONF_FRIGATE_MAAT,
    CONF_FRIGATE_UIT,
    CONF_FRIGATE_URL,
    DOMAIN,
    SIGNAAL_FRIGATE,
    SOORT,
    SOORT_HUB,
)
from .tablets import Tablet, stream_url

_LOGGER = logging.getLogger(__name__)

FRIGATE_DOMEIN = "frigate"
RESTREAM = "rtsp://127.0.0.1:8554/{}"
# Zoals de wizard van Frigate: de korte kant van de detectiemaat hoogstens 720 pixels.
DETECT_KORT = 720
WACHT = 30
# Een camera die Trinity in Frigate uitzette, nog eens uitzetten na zo veel seconden (Frigate kan herstart zijn).
OPNIEUW_UIT = 600
# Zo lang wacht Trinity op de bevestiging van een commando over de websocket.
BEVESTIGING = 3
# Frigate decodeert Trinity-camera's zonder hardwareversnelling.
GEEN_HWACCEL: list[str] = []
# Opnemen met het geluid uit de stream (AAC, gekopieerd), of zonder geluid (de standaard van Frigate).
OPNAME_MET_GELUID = "preset-record-generic-audio-copy"
OPNAME_ZONDER_GELUID = "preset-record-generic"


class FrigateFout(HomeAssistantError):
    """Frigate is niet te vinden of weigert een wijziging."""


@dataclass
class FrigateAdres:
    """Waar Frigate staat en hoe Trinity zich aanmeldt."""

    url: str
    gebruiker: str | None = None
    wachtwoord: str | None = None
    aanmelden: str = "login"
    ssl: bool = True


def maak_url(tekst: str) -> str:
    """Ook alleen een hostnaam mag: ``ccab4aaf-frigate-fa`` wordt ``http://ccab4aaf-frigate-fa:5000``."""
    tekst = tekst.strip().rstrip("/")
    if not tekst:
        return ""
    if "://" not in tekst:
        tekst = f"http://{tekst}"
    try:
        url = URL(tekst)
    except ValueError:
        return tekst
    if url.scheme == "http" and url.explicit_port is None and url.host:
        url = url.with_port(5000)
    return str(url).rstrip("/")


def zoek_adres(hass: HomeAssistant) -> FrigateAdres | None:
    """Het adres uit de opties van Trinity, anders dat van de Frigate-integratie."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get(SOORT) == SOORT_HUB and entry.options.get(CONF_FRIGATE_URL):
            return FrigateAdres(url=maak_url(str(entry.options[CONF_FRIGATE_URL])))
    for entry in hass.config_entries.async_entries(FRIGATE_DOMEIN):
        url = entry.data.get("url")
        if url:
            return FrigateAdres(
                url=str(url),
                gebruiker=entry.data.get("username") or None,
                wachtwoord=entry.data.get("password") or None,
                aanmelden=entry.data.get("auth_mode") or "login",
                ssl=bool(entry.data.get("validate_ssl", True)),
            )
    return None


def camera_naam(tablet: Tablet) -> str:
    """Een naam die Frigate accepteert: letters, cijfers en _ (Woonkamer → trinity_woonkamer).

    Begint de naam van de tablet al met Trinity, dan niet nog eens (Trinity_wand → trinity_wand).
    """
    slak = re.sub(r"[^a-z0-9]+", "_", tablet.naam.lower()).strip("_") or tablet.tablet_id[:8].lower()
    if slak == "trinity" or slak.startswith("trinity_"):
        return slak
    return f"trinity_{slak}"


def is_van_trinity(naam: str, camera: dict[str, Any]) -> bool:
    """Leest deze camera in Frigate de restream die Trinity voor hem maakte?"""
    invoer = ((camera.get("ffmpeg") or {}).get("inputs")) or []
    return any(isinstance(i, dict) and i.get("path") == RESTREAM.format(naam) for i in invoer)


def vrije_naam(naam: str, bestaand: dict[str, Any]) -> str:
    """Een naam die nog vrij is, of al van Trinity is; nooit een camera die iemand zelf toevoegde."""
    kandidaat, n = naam, 2
    while kandidaat in bestaand and not is_van_trinity(kandidaat, bestaand[kandidaat] or {}):
        kandidaat = f"{naam}_{n}"
        n += 1
    return kandidaat


def detectiemaat(breedte: int, hoogte: int) -> tuple[int, int]:
    """Dezelfde verhouding als de stream, korte kant hoogstens 720, even getallen."""
    kort = min(breedte, hoogte)
    schaal = min(DETECT_KORT, kort) / kort
    b = round(breedte * schaal)
    h = round(hoogte * schaal)
    return b - b % 2, h - h % 2


def vingerafdruk(url: str) -> str:
    """Om te zien of adres of wachtwoord veranderd is, zonder het wachtwoord zelf te bewaren."""
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def streammaat(tablet: Tablet) -> tuple[int, int] | None:
    """De maat van de stream zoals de app hem nu codeert (nieuwere versies van de app)."""
    stream = tablet.staat.get("stream") or {}
    b, h = stream.get("breedte"), stream.get("hoogte")
    if isinstance(b, int) and isinstance(h, int) and b > 0 and h > 0:
        return b, h
    return None


class FrigateApi:
    """De paar aanroepen die Trinity nodig heeft. Poort 5000 vraagt geen aanmelding, 8971 wel."""

    def __init__(self, hass: HomeAssistant, adres: FrigateAdres) -> None:
        self._adres = adres
        self._basis = adres.url.rstrip("/")
        self._sessie = async_get_clientsession(hass, verify_ssl=adres.ssl)
        self._kop: dict[str, str] | None = None

    async def _koppen(self) -> dict[str, str]:
        if self._kop is not None:
            return self._kop
        a = self._adres
        self._kop = {}
        if a.aanmelden == "basic" and a.gebruiker and a.wachtwoord:
            sleutel = base64.b64encode(f"{a.gebruiker}:{a.wachtwoord}".encode()).decode()
            self._kop = {"Authorization": f"Basic {sleutel}"}
        elif a.aanmelden == "bearer" and a.wachtwoord:
            self._kop = {"Authorization": f"Bearer {a.wachtwoord}"}
        elif a.gebruiker and a.wachtwoord:
            async with asyncio.timeout(WACHT):
                antwoord = await self._sessie.post(
                    f"{self._basis}/api/login", json={"user": a.gebruiker, "password": a.wachtwoord}
                )
            if antwoord.status >= 400:
                raise FrigateFout(f"aanmelden bij Frigate mislukt ({antwoord.status})")
            morsel = antwoord.cookies.get("frigate_token")
            if morsel is not None:
                self._kop = {"Authorization": f"Bearer {morsel.value}"}
        return self._kop

    async def vraag(
        self,
        methode: str,
        pad: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        """Een aanroep; FrigateFout met de melding van Frigate als het niet lukt."""
        try:
            koppen = await self._koppen()
            async with asyncio.timeout(WACHT):
                antwoord = await self._sessie.request(
                    methode, f"{self._basis}/api/{pad}", json=json, params=params, headers=koppen
                )
                try:
                    inhoud: Any = await antwoord.json(content_type=None)
                except ValueError:
                    inhoud = None
        except (TimeoutError, aiohttp.ClientError) as err:
            raise FrigateFout(f"Frigate is niet bereikbaar op {self._basis}: {err or type(err).__name__}") from err
        if antwoord.status >= 400 or (isinstance(inhoud, dict) and inhoud.get("success") is False):
            melding = inhoud.get("message") if isinstance(inhoud, dict) else None
            raise FrigateFout(f"Frigate: {melding or antwoord.status}")
        return inhoud

    async def config(self) -> dict[str, Any]:
        return await self.vraag("GET", "config") or {}

    async def zet(self, data: dict[str, Any], onderwerp: str | None = None) -> None:
        """Wijziging in de config van Frigate; zonder herstart (Frigate zet terug als de config niet klopt)."""
        body: dict[str, Any] = {"requires_restart": 0, "config_data": data}
        if onderwerp:
            body["update_topic"] = onderwerp
        await self.vraag("PUT", "config/set", json=body)

    async def commando(self, onderwerp: str, inhoud: str, bevestiging: str | None = None) -> bool:
        """Een commando tijdens het draaien, zoals ``<camera>/enabled/set``, over de websocket van Frigate.

        Met ``bevestiging`` wacht Trinity even op dat bericht van Frigate (zoals ``<camera>/enabled/state``);
        True als het kwam.
        """
        try:
            koppen = await self._koppen()
            async with asyncio.timeout(WACHT):
                async with self._sessie.ws_connect(f"{self._basis}/ws", headers=koppen) as ws:
                    await ws.send_json({"topic": onderwerp, "payload": inhoud})
                    if bevestiging is None:
                        return True
                    try:
                        async with asyncio.timeout(BEVESTIGING):
                            async for bericht in ws:
                                if bericht.type is not aiohttp.WSMsgType.TEXT:
                                    continue
                                try:
                                    gegevens = bericht.json()
                                except ValueError:
                                    continue
                                if isinstance(gegevens, dict) and gegevens.get("topic") == bevestiging:
                                    return True
                    except TimeoutError:
                        return False
                    return False
        except (TimeoutError, aiohttp.ClientError) as err:
            raise FrigateFout(f"Frigate is niet bereikbaar op {self._basis}: {err or type(err).__name__}") from err

    async def go2rtc(self, naam: str, bron: str) -> None:
        """De lopende go2rtc meteen bijwerken (de config geldt pas na een herstart)."""
        await self.vraag("PUT", f"go2rtc/streams/{naam}", params={"src": bron})

    async def go2rtc_weg(self, naam: str) -> None:
        await self.vraag("DELETE", f"go2rtc/streams/{naam}")

    async def maat(self, pad: str) -> tuple[int, int] | None:
        """Breedte en hoogte zoals Frigate de stream ziet (ffprobe), of None."""
        try:
            uitkomst = await self.vraag("GET", "ffprobe", params={"paths": pad})
        except FrigateFout as err:
            _LOGGER.debug("ffprobe via Frigate mislukt: %s", err)
            return None
        for probe in uitkomst if isinstance(uitkomst, list) else []:
            for s in ((probe.get("stdout") or {}).get("streams") or []) if isinstance(probe, dict) else []:
                b, h = s.get("width"), s.get("height")
                if isinstance(b, int) and isinstance(h, int) and b > 0 and h > 0:
                    return b, h
        return None


def _api(hass: HomeAssistant) -> FrigateApi:
    adres = zoek_adres(hass)
    if adres is None:
        raise FrigateFout(translation_domain=DOMAIN, translation_key="frigate_niet_gevonden")
    return FrigateApi(hass, adres)


async def _herlaad_integratie(hass: HomeAssistant) -> None:
    """De Frigate-integratie kent alleen de camera's van bij het laden: herladen voor de nieuwe lijst."""
    for entry in hass.config_entries.async_entries(FRIGATE_DOMEIN):
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_reload(entry.entry_id)


async def async_toevoegen(hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet) -> None:
    """De tablet als camera in Frigate zetten."""
    url = stream_url(tablet.staat.get("stream") or {})
    if url is None:
        raise FrigateFout(
            translation_domain=DOMAIN, translation_key="stream_uit", translation_placeholders={"naam": tablet.naam}
        )
    api = _api(hass)
    async with tablet.frigate_slot:
        tablet.frigate_fout = None
        try:
            bestaand = (await api.config()).get("cameras") or {}
            naam = entry.options.get(CONF_FRIGATE) or vrije_naam(camera_naam(tablet), bestaand)
            # Eerst go2rtc: dan kan Frigate de stream meteen lezen en meten.
            await api.go2rtc(naam, url)
            await api.zet({"go2rtc": {"streams": {naam: [url]}}})
            maat: tuple[int, int] | None = None
            nieuw = naam not in bestaand
            if nieuw:
                gemeten = await api.maat(RESTREAM.format(naam)) or streammaat(tablet)
                camera: dict[str, Any] = {
                    "enabled": True,
                    "friendly_name": tablet.naam,
                    "ffmpeg": {
                        "hwaccel_args": GEEN_HWACCEL,
                        "inputs": [
                            {
                                "path": RESTREAM.format(naam),
                                "input_args": "preset-rtsp-restream",
                                "roles": ["detect", "record"],
                            }
                        ]
                    },
                    "live": {"streams": {"Trinity": naam}},
                }
                if tablet.stream_geluid:
                    camera["ffmpeg"]["output_args"] = {"record": OPNAME_MET_GELUID}
                if gemeten:
                    maat = detectiemaat(*gemeten)
                    camera["detect"] = {"width": maat[0], "height": maat[1]}
                await api.zet({"cameras": {naam: camera}}, f"config/cameras/{naam}/add")
            else:
                detect = bestaand[naam].get("detect") or {}
                if detect.get("width") and detect.get("height"):
                    maat = (int(detect["width"]), int(detect["height"]))
        except FrigateFout as err:
            tablet.frigate_fout = str(err)
            raise
        opties = {**entry.options, CONF_FRIGATE: naam, CONF_FRIGATE_BRON: vingerafdruk(url)}
        # Zelf toegevoegd: zonder hardwareversnelling. Een camera die er al stond, krijgt dat bij de volgende staat.
        if nieuw:
            opties[CONF_FRIGATE_HWACCEL] = True
            if tablet.stream_geluid:
                opties[CONF_FRIGATE_GELUID] = True
        else:
            opties.pop(CONF_FRIGATE_HWACCEL, None)
            opties.pop(CONF_FRIGATE_GELUID, None)
        if maat:
            opties[CONF_FRIGATE_MAAT] = f"{maat[0]}x{maat[1]}"
        hass.config_entries.async_update_entry(entry, options=opties)
    _LOGGER.info("Tablet %s staat in Frigate als %s", tablet.naam, naam)
    entry.async_create_background_task(hass, _herlaad_integratie(hass), "trinity_frigate_herladen")


async def async_verwijderen(
    hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet | None, *, ontkoppeld: bool = False
) -> None:
    """De camera uit Frigate halen. Opnames en gebeurtenissen blijven staan (Frigate ruimt ze niet op).

    ``ontkoppeld``: de tablet is net uit HA gehaald; zijn entry bestaat dan niet meer.
    """
    naam = entry.options.get(CONF_FRIGATE)
    if not naam:
        return
    api = _api(hass)
    slot = tablet.frigate_slot if tablet is not None else asyncio.Lock()
    async with slot:
        if tablet is not None:
            tablet.frigate_fout = None
        try:
            config = await api.config()
            if naam in (config.get("cameras") or {}):
                await api.zet({"cameras": {naam: None}}, f"config/cameras/{naam}/remove")
            if naam in ((config.get("go2rtc") or {}).get("streams") or {}):
                await api.zet({"go2rtc": {"streams": {naam: None}}})
            try:
                await api.go2rtc_weg(naam)
            except FrigateFout as err:
                _LOGGER.debug("go2rtc-stream %s weghalen: %s", naam, err)
        except FrigateFout as err:
            if tablet is not None:
                tablet.frigate_fout = str(err)
            raise
        if not ontkoppeld:
            opties = {
                k: v
                for k, v in entry.options.items()
                if k
                not in (
                    CONF_FRIGATE,
                    CONF_FRIGATE_BRON,
                    CONF_FRIGATE_MAAT,
                    CONF_FRIGATE_HWACCEL,
                    CONF_FRIGATE_UIT,
                    CONF_FRIGATE_GELUID,
                )
            }
            hass.config_entries.async_update_entry(entry, options=opties)
    _LOGGER.info("Camera %s uit Frigate gehaald", naam)
    hass.async_create_background_task(_herlaad_integratie(hass), "trinity_frigate_herladen")


async def _bijwerken(hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet, url: str) -> None:
    """Nieuw adres of wachtwoord: alleen go2rtc in Frigate krijgt de nieuwe bron."""
    naam = entry.options.get(CONF_FRIGATE)
    if not naam:
        return
    try:
        api = _api(hass)
        async with tablet.frigate_slot:
            await api.go2rtc(naam, url)
            await api.zet({"go2rtc": {"streams": {naam: [url]}}})
            hass.config_entries.async_update_entry(
                entry, options={**entry.options, CONF_FRIGATE_BRON: vingerafdruk(url)}
            )
            tablet.frigate_fout = None
    except FrigateFout as err:
        tablet.frigate_fout = str(err)
        _LOGGER.warning("Stream van %s in Frigate bijwerken mislukt: %s", tablet.naam, err)
        return
    _LOGGER.info("Frigate: nieuw adres of wachtwoord van %s doorgegeven", tablet.naam)


async def _hwaccel_uit(hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet) -> None:
    """Een camera die Trinity eerder toevoegde: alsnog zonder hardwareversnelling (geldt na een herstart van Frigate)."""
    naam = entry.options.get(CONF_FRIGATE)
    if not naam:
        return
    try:
        api = _api(hass)
        async with tablet.frigate_slot:
            camera = ((await api.config()).get("cameras") or {}).get(naam)
            if camera is None:
                return
            if (camera.get("ffmpeg") or {}).get("hwaccel_args") != GEEN_HWACCEL:
                await api.zet({"cameras": {naam: {"ffmpeg": {"hwaccel_args": GEEN_HWACCEL}}}})
                _LOGGER.info(
                    "Frigate: %s decodeert voortaan zonder hardwareversnelling (na de volgende herstart van Frigate)",
                    naam,
                )
            hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_FRIGATE_HWACCEL: True})
    except FrigateFout as err:
        _LOGGER.warning("Hardwareversnelling uitzetten voor %s in Frigate mislukt: %s", naam, err)
    finally:
        tablet.frigate_hwaccel_bezig = False


async def _geluid(hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet, aan: bool) -> None:
    """Opnemen met of zonder geluid, zoals de stream van de tablet nu is (geldt na een herstart van Frigate)."""
    naam = entry.options.get(CONF_FRIGATE)
    if not naam:
        return
    try:
        api = _api(hass)
        async with tablet.frigate_slot:
            camera = ((await api.config()).get("cameras") or {}).get(naam)
            if camera is None:
                return
            gewenst = OPNAME_MET_GELUID if aan else OPNAME_ZONDER_GELUID
            huidig = ((camera.get("ffmpeg") or {}).get("output_args") or {}).get("record")
            if huidig != gewenst:
                await api.zet({"cameras": {naam: {"ffmpeg": {"output_args": {"record": gewenst}}}}})
                _LOGGER.info(
                    "Frigate: %s neemt voortaan %s geluid op (na de volgende herstart van Frigate)",
                    naam,
                    "met" if aan else "zonder",
                )
            hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_FRIGATE_GELUID: aan})
        # De schakelaar Frigate laat zien hoe het nu staat.
        async_dispatcher_send(hass, SIGNAAL_FRIGATE)
    except FrigateFout as err:
        _LOGGER.warning("Opnemen %s geluid instellen voor %s in Frigate mislukt: %s", "met" if aan else "zonder", naam, err)
    finally:
        tablet.frigate_geluid_bezig = False


async def _zet_aan(hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet, aan: bool) -> None:
    """De camera in Frigate aan of uit, tijdens het draaien (camera op afroep)."""
    naam = entry.options.get(CONF_FRIGATE)
    if not naam:
        return
    try:
        bevestigd = await _api(hass).commando(
            f"{naam}/enabled/set", "ON" if aan else "OFF", bevestiging=f"{naam}/enabled/state"
        )
    except FrigateFout as err:
        # Een volgende staat probeert het opnieuw.
        tablet.frigate_aan = None
        _LOGGER.warning("Camera %s in Frigate %s mislukt: %s", naam, "aanzetten" if aan else "uitzetten", err)
        return
    if bool(entry.options.get(CONF_FRIGATE_UIT)) == aan:
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_FRIGATE_UIT: not aan})
    _LOGGER.info(
        "Frigate: camera %s %s (camera op afroep %s)%s",
        naam,
        "aan" if aan else "uit",
        "wakker" if aan else "slaapt",
        "" if bevestigd else "; Frigate bevestigde het niet",
    )


@callback
def volg(hass: HomeAssistant, entry: ConfigEntry, tablet: Tablet) -> None:
    """Bij elke nieuwe staat: klopt wat Frigate heeft nog met de tablet?"""
    if not entry.options.get(CONF_FRIGATE):
        return
    url = stream_url(tablet.staat.get("stream") or {})
    if url and vingerafdruk(url) != entry.options.get(CONF_FRIGATE_BRON) and not tablet.frigate_slot.locked():
        entry.async_create_background_task(hass, _bijwerken(hass, entry, tablet, url), "trinity_frigate_bijwerken")
    # Eerder toegevoegd, nog met hardwareversnelling: één keer bijwerken.
    if not entry.options.get(CONF_FRIGATE_HWACCEL) and not tablet.frigate_hwaccel_bezig and tablet.verbonden:
        tablet.frigate_hwaccel_bezig = True
        entry.async_create_background_task(hass, _hwaccel_uit(hass, entry, tablet), "trinity_frigate_hwaccel")
    # Geluid in de stream aan of uit gezet: Frigate neemt dan met of zonder geluid op.
    geluid = tablet.stream_geluid
    if (
        geluid is not None
        and geluid != bool(entry.options.get(CONF_FRIGATE_GELUID))
        and not tablet.frigate_geluid_bezig
        and tablet.verbonden
    ):
        tablet.frigate_geluid_bezig = True
        entry.async_create_background_task(hass, _geluid(hass, entry, tablet, geluid), "trinity_frigate_geluid")
    # Camera op afroep: in Frigate uit terwijl hij slaapt, anders aan. Uit nog eens na een tijdje (Frigate kan herstart
    # zijn). Zonder afroep alleen terug aan als Trinity hem uitzette; een camera die je zelf uitzette blijft uit.
    beheerd = tablet.camera_afroep or bool(entry.options.get(CONF_FRIGATE_UIT))
    if tablet.verbonden and "camera" in tablet.staat and beheerd:
        gewenst = not tablet.camera_slaapt
        nu = time.monotonic()
        opnieuw = not gewenst and nu - tablet.frigate_aan_tijd > OPNIEUW_UIT
        if tablet.frigate_aan != gewenst or opnieuw:
            tablet.frigate_aan = gewenst
            tablet.frigate_aan_tijd = nu
            entry.async_create_background_task(hass, _zet_aan(hass, entry, tablet, gewenst), "trinity_frigate_aan")
    # Een andere beeldvorm laat Trinity (nog) zo; wel melden, één keer per nieuwe maat.
    nu = streammaat(tablet)
    detect = entry.options.get(CONF_FRIGATE_MAAT)
    if nu and detect and andere_vorm(nu, detect):
        sleutel = f"{nu[0]}x{nu[1]}"
        if tablet.frigate_gemeld != sleutel:
            tablet.frigate_gemeld = sleutel
            _LOGGER.warning(
                "Frigate detecteert %s op %s, maar de stream is nu %s: het beeld in Frigate is vervormd "
                "tot Frigate een nieuwe detectiemaat krijgt en herstart",
                tablet.naam,
                detect,
                sleutel,
            )
    elif nu:
        # Weer dezelfde vorm. Zonder maat (encoder even uit) blijft de melding staan: niet opnieuw loggen.
        tablet.frigate_gemeld = None


def andere_vorm(stream: tuple[int, int], detect: str) -> bool:
    """Wijkt de verhouding van de stream meer dan 2% af van de detectiemaat?"""
    try:
        b, h = (int(x) for x in detect.split("x"))
    except ValueError:
        return False
    return abs(stream[0] / stream[1] - b / h) > 0.02 * (b / h)
