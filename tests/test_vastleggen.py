"""Vastleggen op het alarmscherm (foto's en clips in Media) en Trinity laten praten (trinity.zeg, trinity.vraag)."""

from __future__ import annotations

import base64
from http import HTTPStatus
import os
import time

import pytest
from pytest_homeassistant_custom_component.common import async_capture_events
from test_koppelen import STAAT, _apparaat, _entity, _koppel, _staat

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.trinity import opslag
from custom_components.trinity.const import DOMAIN, EVENT_FOUTE_CODE, EVENT_OPNAME, EVENT_UITGESCHAKELD

JPEG = b"\xff\xd8\xff\xe0vastleggen\xff\xd9"
MP4 = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


async def test_foute_code_foto_en_clip_in_media(hass: HomeAssistant, hass_ws_client, mediamap) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    codes = async_capture_events(hass, EVENT_FOUTE_CODE)
    opnames = async_capture_events(hass, EVENT_OPNAME)

    await client.send_json(
        {
            "id": 3,
            "type": "trinity/gebeurtenis",
            "tablet_id": "abc-123",
            "soort": "foute_code",
            "gegevens": {
                "alarm": "alarm_control_panel.alarmo",
                "poging": 1,
                "max": 3,
                "te_vaak": False,
                "verzoek": "alarm-1",
                "opname": "video",
                "opname_verzoek": "clip-1",
            },
        }
    )
    assert (await client.receive_json())["success"]
    await client.send_json({"id": 4, "type": "trinity/foto", "tablet_id": "abc-123", "verzoek": "alarm-1", "jpeg": _b64(JPEG)})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)

    assert len(codes) == 1
    data = codes[0].data
    assert data["opname"] == "video"
    assert data["foto_media"].startswith("media-source://media_source/local/trinity/wandpaneel/")
    assert data["foto_media"].endswith("_foute-code.jpg")
    fotos = list((mediamap / "trinity" / "wandpaneel").glob("*_foute-code.jpg"))
    assert len(fotos) == 1
    assert fotos[0].read_bytes() == JPEG

    # Een onbekend verzoek, of een stuk dat niet aansluit, wordt geweigerd.
    await client.send_json({"id": 5, "type": "trinity/opname", "tablet_id": "abc-123", "verzoek": "iets", "deel": 0, "data": _b64(b"x")})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"

    # De clip in twee stukken.
    helft = len(MP4) // 2
    await client.send_json({"id": 6, "type": "trinity/opname", "tablet_id": "abc-123", "verzoek": "clip-1", "deel": 0, "data": _b64(MP4[:helft])})
    assert (await client.receive_json())["success"]
    await client.send_json(
        {"id": 7, "type": "trinity/opname", "tablet_id": "abc-123", "verzoek": "clip-1", "deel": 1, "data": _b64(MP4[helft:]), "laatste": True}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)

    assert len(opnames) == 1
    clip = opnames[0].data
    assert clip["tablet"] == "Wandpaneel"
    assert clip["aanleiding"] == "foute_code"
    assert clip["soort"] == "video"
    assert clip["grootte"] == len(MP4)
    assert clip["bestand"].endswith("_foute-code.mp4")
    assert clip["media"].startswith("media-source://media_source/local/trinity/wandpaneel/")
    assert clip["device_id"] == _apparaat(hass).id
    with open(clip["bestand"], "rb") as bestand:
        assert bestand.read() == MP4

    # Na het laatste stuk is het verzoek klaar.
    await client.send_json({"id": 8, "type": "trinity/opname", "tablet_id": "abc-123", "verzoek": "clip-1", "deel": 2, "data": _b64(b"x")})
    assert not (await client.receive_json())["success"]


async def test_clip_stukken_op_volgorde(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await client.send_json(
        {
            "id": 3,
            "type": "trinity/gebeurtenis",
            "tablet_id": "abc-123",
            "soort": "foute_code",
            "gegevens": {"opname": "geluid", "opname_verzoek": "clip-2"},
        }
    )
    assert (await client.receive_json())["success"]
    await client.send_json({"id": 4, "type": "trinity/opname", "tablet_id": "abc-123", "verzoek": "clip-2", "deel": 1, "data": _b64(b"x")})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_format"
    # Daarna vervalt de clip.
    await client.send_json({"id": 5, "type": "trinity/opname", "tablet_id": "abc-123", "verzoek": "clip-2", "deel": 0, "data": _b64(b"x")})
    assert not (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_uitgeschakeld_met_naam(hass: HomeAssistant, hass_ws_client, hass_client, mediamap) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    hass.states.async_set("alarm_control_panel.alarmo", "disarmed", {"changed_by": "Salina"})
    events = async_capture_events(hass, EVENT_UITGESCHAKELD)
    foto = _entity(hass, "image", "uitgeschakeld")
    assert hass.states.get(foto).state == "unknown"

    await client.send_json(
        {
            "id": 3,
            "type": "trinity/gebeurtenis",
            "tablet_id": "abc-123",
            "soort": "uitgeschakeld",
            "gegevens": {"alarm": "alarm_control_panel.alarmo", "verzoek": "uit-1"},
        }
    )
    assert (await client.receive_json())["success"]
    await client.send_json({"id": 4, "type": "trinity/foto", "tablet_id": "abc-123", "verzoek": "uit-1", "jpeg": _b64(JPEG)})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)

    assert len(events) == 1
    data = events[0].data
    assert data["naam"] == "Salina"
    assert data["alarm"] == "alarm_control_panel.alarmo"
    assert data["foto"] == foto
    assert data["foto_media"].endswith("_uitgeschakeld_Salina.jpg")
    assert events[0].context.user_id is not None

    toestand = hass.states.get(foto)
    assert toestand.state not in ("unknown", "unavailable")
    assert toestand.attributes["naam"] == "Salina"
    http = await hass_client()
    antwoord = await http.get(f"/api/image_proxy/{foto}")
    assert antwoord.status == HTTPStatus.OK
    assert await antwoord.read() == JPEG
    assert len(list((mediamap / "trinity" / "wandpaneel").glob("*_uitgeschakeld_Salina.jpg"))) == 1


async def test_uitgeschakeld_zonder_foto(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    events = async_capture_events(hass, EVENT_UITGESCHAKELD)
    await client.send_json(
        {"id": 3, "type": "trinity/gebeurtenis", "tablet_id": "abc-123", "soort": "uitgeschakeld", "gegevens": {"alarm": 5}}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(events) == 1
    assert events[0].data["naam"] is None
    assert events[0].data["alarm"] is None
    assert events[0].data["foto"] is None
    assert hass.states.get(_entity(hass, "image", "uitgeschakeld")).state == "unknown"


async def test_laatste_foto_na_herstart(hass: HomeAssistant, hass_ws_client, hass_client, mediamap) -> None:
    """Na een herstart van HA tonen de foto-entities de laatste foto uit Media."""
    map_ = mediamap / "trinity" / "wandpaneel"
    map_.mkdir(parents=True)
    (map_ / "2026-12-12_07-00-00_uitgeschakeld_Robert.jpg").write_bytes(b"oud")
    (map_ / "2026-12-13_07-02-00_uitgeschakeld_Salina.jpg").write_bytes(JPEG)

    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()

    foto = _entity(hass, "image", "uitgeschakeld")
    toestand = hass.states.get(foto)
    assert toestand.state not in ("unknown", "unavailable")
    assert toestand.attributes["naam"] == "Salina"
    http = await hass_client()
    antwoord = await http.get(f"/api/image_proxy/{foto}")
    assert await antwoord.read() == JPEG
    # Voor de foute code is er niets: die blijft leeg.
    assert hass.states.get(_entity(hass, "image", "foute_code")).state == "unknown"


async def test_opruimen(hass: HomeAssistant, mediamap) -> None:
    map_ = mediamap / "trinity" / "wandpaneel"
    map_.mkdir(parents=True)
    oud = map_ / "2026-10-01_12-00-00_foute-code.mp4"
    nieuw = map_ / "2026-12-13_12-00-00_foute-code.jpg"
    vreemd = map_ / "vakantie.jpg"
    for bestand in (oud, nieuw, vreemd):
        bestand.write_bytes(b"x")
    lang_geleden = time.time() - 60 * 86400
    os.utime(oud, (lang_geleden, lang_geleden))
    os.utime(vreemd, (lang_geleden, lang_geleden))

    assert await opslag.ruim_op(hass, 30) == 1
    assert not oud.exists()
    assert nieuw.exists()
    # Wat niet van Trinity is, blijft staan.
    assert vreemd.exists()
    # 0 dagen: alles bewaren.
    assert await opslag.ruim_op(hass, 0) == 0


def test_bestandsnaam() -> None:
    from homeassistant.util import dt as dt_util

    tijd = dt_util.parse_datetime("2026-12-13T14:31:05+00:00")
    naam = opslag.bestandsnaam(tijd, "uitgeschakeld", ".jpg", "Gast / buren")
    assert naam.endswith("_uitgeschakeld_Gast-buren.jpg")


async def test_zeg_en_vraag(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, {**STAAT, "assistent": True})
    await hass.async_block_till_done()
    apparaat = _apparaat(hass).id

    await hass.services.async_call(DOMAIN, "zeg", {"tablet": apparaat, "tekst": " Het alarm gaat aan. "}, blocking=True)
    assert (await client.receive_json())["event"] == {"opdracht": "zeg", "tekst": "Het alarm gaat aan."}

    await hass.services.async_call(
        DOMAIN,
        "vraag",
        {"tablet": apparaat, "tekst": "Salina is thuis. Begroet haar.", "reserve_tekst": "Hallo Salina."},
        blocking=True,
    )
    assert (await client.receive_json())["event"] == {
        "opdracht": "vraag",
        "tekst": "Salina is thuis. Begroet haar.",
        "reserve_tekst": "Hallo Salina.",
        "luisteren": True,
    }

    await hass.services.async_call(
        DOMAIN, "vraag", {"tablet": apparaat, "tekst": "Hoe laat is het?", "reserve_tekst": "", "luisteren": False}, blocking=True
    )
    assert (await client.receive_json())["event"] == {
        "opdracht": "vraag",
        "tekst": "Hoe laat is het?",
        "reserve_tekst": None,
        "luisteren": False,
    }

    with pytest.raises(Exception):
        await hass.services.async_call(DOMAIN, "zeg", {"tablet": apparaat, "tekst": "   "}, blocking=True)

    # Zonder assistent op de tablet: een duidelijke fout.
    await _staat(client, 3, {**STAAT, "assistent": False})
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "vraag", {"tablet": apparaat, "tekst": "Hallo"}, blocking=True)
