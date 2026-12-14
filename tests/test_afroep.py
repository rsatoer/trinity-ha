"""Camera op afroep, de knop Camera herstarten en de foto-entity alleen bij een wandpaneel."""

from __future__ import annotations

import asyncio
import base64
from unittest.mock import AsyncMock, patch

import pytest
from test_frigate import BRON, NAAM, STREAM, _aanroepen, _frigate_api, _frigate_integratie
from test_koppelen import STAAT, _entity, _koppel, _staat

from homeassistant.components import camera
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.trinity.const import DOMAIN
from custom_components.trinity.frigate import vingerafdruk

SLAAPT = {"aan": True, "actief": False, "beweging": False, "afroep": True, "wakker": False}
WAKKER = {
    "aan": True,
    "actief": True,
    "beweging": False,
    "afroep": True,
    "wakker": True,
    "wakker_tot": 1765400000,
    "wakker_door": "binary_sensor.gang",
}


async def test_camera_wakker_en_live_beeld(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done()
    wakker = _entity(hass, "binary_sensor", "camera_wakker")
    # Niet op afroep: de sensor zegt niets.
    assert hass.states.get(wakker).state == "unavailable"

    await _staat(client, 3, {**STAAT, "stream": STREAM, "camera": SLAAPT})
    await hass.async_block_till_done()
    toestand = hass.states.get(wakker)
    assert toestand.state == "off"
    assert "tot" not in toestand.attributes

    cam = _entity(hass, "camera", "camera")
    # Een foto wekt de camera niet: zonder eerdere foto is er meteen niets (en de tablet krijgt geen opdracht).
    async with asyncio.timeout(2):
        with pytest.raises(HomeAssistantError):
            await camera.async_get_image(hass, cam)

    # Live beeld openen wekt hem wel, vijf minuten.
    assert await camera.async_get_stream_source(hass, cam) == BRON
    msg = await client.receive_json()
    assert msg["event"] == {"opdracht": "camera_wek", "seconden": 300, "door": "live beeld in HA"}

    await _staat(client, 4, {**STAAT, "stream": STREAM, "camera": WAKKER})
    await hass.async_block_till_done()
    toestand = hass.states.get(wakker)
    assert toestand.state == "on"
    assert toestand.attributes["tot"].startswith("2025-12-10T")
    assert toestand.attributes["door"] == "binary_sensor.gang"


async def test_camera_wekken_actie(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, {**STAAT, "camera": SLAAPT})
    await hass.async_block_till_done()
    apparaat = er.async_get(hass).async_get(_entity(hass, "binary_sensor", "camera_wakker")).device_id

    await hass.services.async_call(DOMAIN, "camera_wekken", {"tablet": apparaat, "minuten": 10}, blocking=True)
    msg = await client.receive_json()
    assert msg["event"] == {"opdracht": "camera_wek", "seconden": 600, "door": "actie trinity.camera_wekken"}

    # Zonder minuten: vijf.
    await hass.services.async_call(DOMAIN, "camera_wekken", {"tablet": apparaat}, blocking=True)
    msg = await client.receive_json()
    assert msg["event"]["seconden"] == 300


async def test_knop_camera_herstarten(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    knop = _entity(hass, "button", "camera_herstarten")
    assert hass.states.get(knop).state == "unknown"

    await hass.services.async_call("button", "press", {"entity_id": knop}, blocking=True)
    msg = await client.receive_json()
    assert msg["event"] == {"opdracht": "camera_herstart"}

    # Module camera uit: niets te herstarten.
    await _staat(client, 3, {**STAAT, "camera": {"aan": False, "actief": False, "beweging": False}})
    await hass.async_block_till_done()
    assert hass.states.get(knop).state == "unavailable"


async def test_foute_code_alleen_bij_wandpaneel(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    register = er.async_get(hass)
    # Rol nog onbekend: (nog) geen foto-entity.
    assert register.async_get_entity_id("image", DOMAIN, "abc-123_foute_code") is None

    await _staat(client, 2, {**STAAT, "rol": "achtergrond"})
    await hass.async_block_till_done()
    assert register.async_get_entity_id("image", DOMAIN, "abc-123_foute_code") is None

    await _staat(client, 3, STAAT)
    await hass.async_block_till_done()
    foto = _entity(hass, "image", "foute_code")
    assert hass.states.get(foto).state == "unknown"

    # Wordt het een achtergrondtoestel, dan verdwijnt de entity.
    await _staat(client, 4, {**STAAT, "rol": "achtergrond"})
    await hass.async_block_till_done()
    assert register.async_get_entity_id("image", DOMAIN, "abc-123_foute_code") is None
    assert hass.states.get(foto) is None

    # En weer terug.
    await _staat(client, 5, STAAT)
    await hass.async_block_till_done()
    assert hass.states.get(_entity(hass, "image", "foute_code")).state == "unknown"


async def test_frigate_aan_uit_op_afroep(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    hass.config_entries.async_update_entry(
        entry, options={"frigate": NAAM, "frigate_bron": vingerafdruk(BRON), "frigate_hwaccel": True}
    )
    with patch("custom_components.trinity.frigate.FrigateApi.commando", new=AsyncMock()) as commando:
        # Niet op afroep: Trinity laat de camera in Frigate met rust.
        await _staat(client, 2, {**STAAT, "stream": STREAM})
        await hass.async_block_till_done(wait_background_tasks=True)
        commando.assert_not_called()

        await _staat(client, 3, {**STAAT, "stream": STREAM, "camera": SLAAPT})
        await hass.async_block_till_done(wait_background_tasks=True)
        commando.assert_awaited_once_with(f"{NAAM}/enabled/set", "OFF", bevestiging=f"{NAAM}/enabled/state")
        assert entry.options["frigate_uit"] is True

        # Dezelfde staat: niet nog eens.
        commando.reset_mock()
        await _staat(client, 4, {**STAAT, "stream": STREAM, "camera": SLAAPT, "batterij": 80})
        await hass.async_block_till_done(wait_background_tasks=True)
        commando.assert_not_called()

        await _staat(client, 5, {**STAAT, "stream": STREAM, "camera": WAKKER})
        await hass.async_block_till_done(wait_background_tasks=True)
        commando.assert_awaited_once_with(f"{NAAM}/enabled/set", "ON", bevestiging=f"{NAAM}/enabled/state")
        assert entry.options["frigate_uit"] is False

        # Afroep uit (en Trinity zette hem niet uit): met rust laten.
        commando.reset_mock()
        await _staat(client, 6, {**STAAT, "stream": STREAM})
        await hass.async_block_till_done(wait_background_tasks=True)
        commando.assert_not_called()


async def test_frigate_hwaccel_bij_oude_camera(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Een camera van vóór deze versie krijgt één keer hwaccel_args: [] (geldt na een herstart van Frigate)."""
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    hass.config_entries.async_update_entry(entry, options={"frigate": NAAM, "frigate_bron": vingerafdruk(BRON)})
    oud = {"ffmpeg": {"inputs": [{"path": f"rtsp://127.0.0.1:8554/{NAAM}"}]}}
    _frigate_api(aioclient_mock, {"cameras": {NAAM: oud}, "go2rtc": {"streams": {NAAM: [BRON]}}})

    await _staat(client, 2, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done(wait_background_tasks=True)
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert zet == [{"requires_restart": 0, "config_data": {"cameras": {NAAM: {"ffmpeg": {"hwaccel_args": []}}}}}]
    assert entry.options["frigate_hwaccel"] is True

    aioclient_mock.mock_calls.clear()
    await _staat(client, 3, {**STAAT, "stream": STREAM, "batterij": 80})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert aioclient_mock.mock_calls == []


async def test_frigate_hwaccel_al_goed(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Zette je het zelf al (zoals bij de test), dan alleen onthouden."""
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    hass.config_entries.async_update_entry(entry, options={"frigate": NAAM, "frigate_bron": vingerafdruk(BRON)})
    goed = {"ffmpeg": {"hwaccel_args": [], "inputs": [{"path": f"rtsp://127.0.0.1:8554/{NAAM}"}]}}
    _frigate_api(aioclient_mock, {"cameras": {NAAM: goed}, "go2rtc": {"streams": {NAAM: [BRON]}}})

    await _staat(client, 2, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _aanroepen(aioclient_mock, "PUT", "config/set") == []
    assert entry.options["frigate_hwaccel"] is True


async def test_foto_jpeg_blijft(hass: HomeAssistant, hass_ws_client) -> None:
    """Slaapt de camera, dan geeft HA de laatste foto in plaats van niets."""
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    cam = _entity(hass, "camera", "camera")
    taak = hass.async_create_task(camera.async_get_image(hass, cam))
    msg = await client.receive_json()
    jpeg = b"\xff\xd8\xff\xe0wakker\xff\xd9"
    await client.send_json(
        {"id": 3, "type": "trinity/foto", "tablet_id": "abc-123", "verzoek": msg["event"]["verzoek"], "jpeg": base64.b64encode(jpeg).decode()}
    )
    assert (await client.receive_json())["success"]
    assert (await taak).content == jpeg

    await _staat(client, 4, {**STAAT, "camera": SLAAPT})
    await hass.async_block_till_done()
    # Ook een oude foto: de tablet wordt niet gevraagd (dat zou tien seconden wachten zijn).
    tablet = hass.data[DOMAIN].get("abc-123")
    tablet.laatste_foto_tijd -= 60
    async with asyncio.timeout(2):
        assert (await camera.async_get_image(hass, cam)).content == jpeg


async def test_frigate_geluid_volgt_de_stream(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Geluid in de stream aan: Frigate neemt met geluid op; uit: weer zonder. Eén keer per wijziging."""
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    hass.config_entries.async_update_entry(
        entry, options={"frigate": NAAM, "frigate_bron": vingerafdruk(BRON), "frigate_hwaccel": True}
    )
    zonder = {"ffmpeg": {"hwaccel_args": [], "output_args": {"record": "preset-record-generic"}}}
    _frigate_api(aioclient_mock, {"cameras": {NAAM: zonder}, "go2rtc": {"streams": {NAAM: [BRON]}}})

    await _staat(client, 2, {**STAAT, "stream": {**STREAM, "geluid": True}})
    await hass.async_block_till_done(wait_background_tasks=True)
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert zet == [
        {
            "requires_restart": 0,
            "config_data": {
                "cameras": {NAAM: {"ffmpeg": {"output_args": {"record": "preset-record-generic-audio-copy"}}}}
            },
        }
    ]
    assert entry.options["frigate_geluid"] is True
    assert hass.states.get(_entity(hass, "switch", "frigate")).attributes["geluid"] is True

    # Dezelfde staat nog eens: niets nieuws naar Frigate.
    aioclient_mock.mock_calls.clear()
    await _staat(client, 3, {**STAAT, "stream": {**STREAM, "geluid": True}, "batterij": 80})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _aanroepen(aioclient_mock, "PUT", "config/set") == []

    # Geluid uit: weer opnemen zonder geluid.
    met = {"ffmpeg": {"hwaccel_args": [], "output_args": {"record": "preset-record-generic-audio-copy"}}}
    _frigate_api(aioclient_mock, {"cameras": {NAAM: met}, "go2rtc": {"streams": {NAAM: [BRON]}}})
    await _staat(client, 4, {**STAAT, "stream": {**STREAM, "geluid": False}})
    await hass.async_block_till_done(wait_background_tasks=True)
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert zet == [
        {
            "requires_restart": 0,
            "config_data": {"cameras": {NAAM: {"ffmpeg": {"output_args": {"record": "preset-record-generic"}}}}},
        }
    ]
    assert entry.options["frigate_geluid"] is False


async def test_frigate_geluid_oude_app(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Een app die geen geluid meldt: Trinity laat de opname in Frigate zoals hij is."""
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    hass.config_entries.async_update_entry(
        entry, options={"frigate": NAAM, "frigate_bron": vingerafdruk(BRON), "frigate_hwaccel": True}
    )
    _frigate_api(aioclient_mock, {"cameras": {NAAM: {}}, "go2rtc": {"streams": {NAAM: [BRON]}}})
    await _staat(client, 2, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _aanroepen(aioclient_mock, "PUT", "config/set") == []
    assert "frigate_geluid" not in entry.options
