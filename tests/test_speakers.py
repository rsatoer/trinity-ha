"""Speakers in dezelfde ruimte als de tablet (antwoord van Trinity op een speaker)."""

from __future__ import annotations

from test_koppelen import _koppel

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from custom_components.trinity.const import DOMAIN
from custom_components.trinity.websocket import _zoek_apparaat


async def test_speakers_in_ruimte(hass: HomeAssistant, hass_ws_client) -> None:
    client, entry = await _koppel(hass, hass_ws_client)
    apparaten = dr.async_get(hass)
    entities = er.async_get(hass)
    ruimtes = ar.async_get(hass)

    # Nog geen ruimte voor de tablet: niets.
    await client.send_json({"id": 10, "type": "trinity/speakers", "tablet_id": "abc-123"})
    msg = await client.receive_json()
    assert msg["success"]
    assert msg["result"] == {"ruimte": None, "speakers": []}

    woonkamer = ruimtes.async_create("Woonkamer")
    keuken = ruimtes.async_create("Keuken")
    tablet = _zoek_apparaat(apparaten, "abc-123", entry.entry_id)
    apparaten.async_update_device(tablet.id, area_id=woonkamer.id)

    # Een Google-speaker via zijn apparaat in de woonkamer, een andere speaker zelf in de woonkamer,
    # en een in de keuken.
    andere = entities.async_get_or_create("media_player", "sonos", "s1", suggested_object_id="sonos_woonkamer")
    entities.async_update_entity(andere.entity_id, area_id=woonkamer.id)
    hass.states.async_set(andere.entity_id, "idle", {"friendly_name": "Sonos woonkamer"})
    cast_bron = hass.config_entries.async_entries(DOMAIN)[0]
    cast_apparaat = apparaten.async_get_or_create(config_entry_id=cast_bron.entry_id, identifiers={("cast", "c1")})
    apparaten.async_update_device(cast_apparaat.id, area_id=woonkamer.id)
    cast = entities.async_get_or_create("media_player", "cast", "c1", device_id=cast_apparaat.id, suggested_object_id="nest_woonkamer")
    hass.states.async_set(cast.entity_id, "off", {"friendly_name": "Nest woonkamer"})
    keukenspeaker = entities.async_get_or_create("media_player", "cast", "c2", suggested_object_id="nest_keuken")
    entities.async_update_entity(keukenspeaker.entity_id, area_id=keuken.id)

    await client.send_json({"id": 11, "type": "trinity/speakers", "tablet_id": "abc-123"})
    msg = await client.receive_json()
    assert msg["success"]
    assert msg["result"]["ruimte"] == "Woonkamer"
    assert [s["entity_id"] for s in msg["result"]["speakers"]] == [cast.entity_id, andere.entity_id]
    assert msg["result"]["speakers"][0]["naam"] == "Nest woonkamer"
    assert msg["result"]["speakers"][0]["platform"] == "cast"


async def test_speakers_alleen_eigen_verbinding(hass: HomeAssistant, hass_ws_client) -> None:
    await _koppel(hass, hass_ws_client)
    ander = await hass_ws_client(hass)
    await ander.send_json({"id": 1, "type": "trinity/speakers", "tablet_id": "abc-123"})
    msg = await ander.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"
