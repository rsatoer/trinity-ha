"""Foute alarmcode op het alarmscherm: event naar HA, met de foto in de image-entity."""

from __future__ import annotations

import base64
from http import HTTPStatus

from pytest_homeassistant_custom_component.common import async_capture_events
from test_koppelen import STAAT, TABLET, _entity, _hub, _koppel, _staat

from homeassistant.core import HomeAssistant

from custom_components.trinity.const import EVENT_FOUTE_CODE

JPEG = b"\xff\xd8\xff\xe0foute-code\xff\xd9"


async def test_foute_code_met_foto(hass: HomeAssistant, hass_ws_client, hass_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    events = async_capture_events(hass, EVENT_FOUTE_CODE)
    foto = _entity(hass, "image", "foute_code")
    assert hass.states.get(foto).state == "unknown"

    await client.send_json(
        {
            "id": 3,
            "type": "trinity/gebeurtenis",
            "tablet_id": "abc-123",
            "soort": "foute_code",
            "gegevens": {"alarm": "alarm_control_panel.alarmo", "poging": 2, "max": 3, "te_vaak": False, "verzoek": "alarm-1"},
        }
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    # Het event wacht op de foto.
    assert events == []

    await client.send_json(
        {"id": 4, "type": "trinity/foto", "tablet_id": "abc-123", "verzoek": "alarm-1", "jpeg": base64.b64encode(JPEG).decode()}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)

    assert len(events) == 1
    data = events[0].data
    assert data["tablet"] == "Wandpaneel"
    assert data["alarm"] == "alarm_control_panel.alarmo"
    assert data["poging"] == 2
    assert data["max"] == 3
    assert data["te_vaak"] is False
    assert data["foto"] == foto
    assert data["device_id"]
    assert events[0].context.user_id is not None

    assert hass.states.get(foto).state not in ("unknown", "unavailable")
    http = await hass_client()
    antwoord = await http.get(f"/api/image_proxy/{foto}")
    assert antwoord.status == HTTPStatus.OK
    assert await antwoord.read() == JPEG

    # Ook als de tablet even weg is, blijft de laatste foto te zien.
    await client.close()
    await hass.async_block_till_done()
    assert hass.states.get(foto).state not in ("unknown", "unavailable")


async def test_foute_code_zonder_foto(hass: HomeAssistant, hass_ws_client) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    # Alleen een wandpaneel heeft een alarmscherm (en de foto-entity).
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    events = async_capture_events(hass, EVENT_FOUTE_CODE)

    await client.send_json(
        {
            "id": 3,
            "type": "trinity/gebeurtenis",
            "tablet_id": "abc-123",
            "soort": "foute_code",
            # Rommel van de tablet wordt niet zomaar doorgegeven.
            "gegevens": {"alarm": 5, "poging": "drie", "max": True, "te_vaak": True},
        }
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done(wait_background_tasks=True)

    assert len(events) == 1
    data = events[0].data
    assert data["alarm"] is None
    assert data["poging"] is None
    assert data["max"] is None
    assert data["te_vaak"] is True
    assert data["foto"] is None
    assert hass.states.get(_entity(hass, "image", "foute_code")).state == "unknown"


async def test_gebeurtenis_alleen_van_de_tablet_zelf(hass: HomeAssistant, hass_ws_client) -> None:
    await _koppel(hass, hass_ws_client)
    events = async_capture_events(hass, EVENT_FOUTE_CODE)

    ander = await hass_ws_client(hass)
    await ander.send_json(
        {"id": 1, "type": "trinity/gebeurtenis", "tablet_id": "abc-123", "soort": "foute_code", "gegevens": {}}
    )
    msg = await ander.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"

    # Een onbekende soort weigert HA al bij het lezen van het bericht.
    await ander.send_json({"id": 2, "type": "trinity/gebeurtenis", "tablet_id": "abc-123", "soort": "iets"})
    msg = await ander.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_format"

    await hass.async_block_till_done(wait_background_tasks=True)
    assert events == []


async def test_gebeurtenis_van_ongekoppelde_tablet(hass: HomeAssistant, hass_ws_client) -> None:
    await _hub(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "trinity/verbind", **TABLET})
    assert (await client.receive_json())["result"]["gekoppeld"] is False

    await client.send_json(
        {"id": 2, "type": "trinity/gebeurtenis", "tablet_id": "abc-123", "soort": "foute_code", "gegevens": {}}
    )
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"
