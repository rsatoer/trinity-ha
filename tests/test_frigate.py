"""De camera van een tablet in Frigate: toevoegen, bijhouden en weghalen via de API van Frigate."""

from __future__ import annotations

import logging

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_koppelen import STAAT, _entity, _hub, _hub_entry, _koppel, _staat

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from custom_components.trinity.frigate import camera_naam, detectiemaat, maak_url, vingerafdruk, vrije_naam
from custom_components.trinity.tablets import Tablet

FRIGATE = "http://frigate.test:5000/api"
NAAM = "trinity_wandpaneel"
STREAM = {
    "aan": True,
    "adres": "192.168.1.50",
    "poort": 8554,
    "pad": "trinity",
    "gebruiker": "trinity",
    "wachtwoord": "geheim",
    "kijkers": 0,
}
BRON = "rtsp://trinity:geheim@192.168.1.50:8554/trinity"
BRON_NIEUW = "rtsp://trinity:geheim@192.168.1.51:8554/trinity"


def _frigate_integratie(hass: HomeAssistant) -> None:
    """Een Frigate-integratie zoals die van HACS (niet geladen: alleen het adres telt)."""
    MockConfigEntry(domain="frigate", data={"url": "http://frigate.test:5000"}).add_to_hass(hass)


def _frigate_api(aioclient_mock, config: dict) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.put(f"{FRIGATE}/go2rtc/streams/{NAAM}", json={"success": True})
    aioclient_mock.delete(f"{FRIGATE}/go2rtc/streams/{NAAM}", json={"success": True})
    aioclient_mock.put(f"{FRIGATE}/config/set", json={"success": True, "message": "Config successfully updated"})
    aioclient_mock.get(f"{FRIGATE}/config", json=config)
    aioclient_mock.get(
        f"{FRIGATE}/ffprobe",
        json=[{"return_code": 0, "stderr": [], "stdout": {"streams": [{"width": 1920, "height": 1080}]}}],
    )


def _aanroepen(aioclient_mock, methode: str, pad: str) -> list[tuple]:
    return [
        c for c in aioclient_mock.mock_calls if c[0].upper() == methode and str(c[1]).split("?")[0] == f"{FRIGATE}/{pad}"
    ]


def test_adres_en_naam() -> None:
    assert maak_url("ccab4aaf-frigate-fa") == "http://ccab4aaf-frigate-fa:5000"
    assert maak_url(" http://192.168.1.10:5000/ ") == "http://192.168.1.10:5000"
    assert maak_url("https://frigate.thuis") == "https://frigate.thuis"
    assert maak_url("") == ""
    assert camera_naam(Tablet(tablet_id="abc", naam="Woonkamer")) == "trinity_woonkamer"
    assert camera_naam(Tablet(tablet_id="abc", naam="Trinity_wand")) == "trinity_wand"
    assert camera_naam(Tablet(tablet_id="abc", naam="Cat S62 Pro")) == "trinity_cat_s62_pro"
    # Een camera die iemand zelf in Frigate zette, neemt Trinity nooit over.
    eigen = {"trinity_wand": {"ffmpeg": {"inputs": [{"path": "rtsp://trinity:*:*@192.168.1.243:8554/trinity"}]}}}
    assert vrije_naam("trinity_wand", eigen) == "trinity_wand_2"
    van_trinity = {"trinity_wand": {"ffmpeg": {"inputs": [{"path": "rtsp://127.0.0.1:8554/trinity_wand"}]}}}
    assert vrije_naam("trinity_wand", van_trinity) == "trinity_wand"


def test_detectiemaat() -> None:
    assert detectiemaat(1920, 1080) == (1280, 720)
    assert detectiemaat(1080, 1920) == (720, 1280)
    assert detectiemaat(640, 480) == (640, 480)
    assert detectiemaat(1440, 1080) == (960, 720)


async def test_toevoegen_bijhouden_weghalen(hass: HomeAssistant, hass_ws_client, aioclient_mock, caplog) -> None:
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done()
    schakelaar = _entity(hass, "switch", "frigate")
    assert hass.states.get(schakelaar).state == "off"

    # Aan: eerst go2rtc, dan de camera op de restream, met de detectiemaat zoals de wizard van Frigate.
    _frigate_api(aioclient_mock, {"cameras": {"tuin": {}}, "go2rtc": {"streams": {}}})
    await hass.services.async_call("switch", "turn_on", {"entity_id": schakelaar}, blocking=True)
    await hass.async_block_till_done()

    go2rtc = _aanroepen(aioclient_mock, "PUT", f"go2rtc/streams/{NAAM}")
    assert len(go2rtc) == 1 and go2rtc[0][1].query["src"] == BRON
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert zet[0] == {"requires_restart": 0, "config_data": {"go2rtc": {"streams": {NAAM: [BRON]}}}}
    assert zet[1] == {
        "requires_restart": 0,
        "update_topic": f"config/cameras/{NAAM}/add",
        "config_data": {
            "cameras": {
                NAAM: {
                    "enabled": True,
                    "friendly_name": "Wandpaneel",
                    "ffmpeg": {
                        "hwaccel_args": [],
                        "inputs": [
                            {
                                "path": f"rtsp://127.0.0.1:8554/{NAAM}",
                                "input_args": "preset-rtsp-restream",
                                "roles": ["detect", "record"],
                            }
                        ]
                    },
                    "live": {"streams": {"Trinity": NAAM}},
                    "detect": {"width": 1280, "height": 720},
                }
            }
        },
    }
    assert _aanroepen(aioclient_mock, "GET", "ffprobe")[0][1].query["paths"] == f"rtsp://127.0.0.1:8554/{NAAM}"
    assert entry.options == {
        "frigate": NAAM,
        "frigate_bron": vingerafdruk(BRON),
        "frigate_maat": "1280x720",
        "frigate_hwaccel": True,
    }
    toestand = hass.states.get(schakelaar)
    assert toestand.state == "on"
    assert toestand.attributes["camera"] == NAAM
    assert toestand.attributes["detectiemaat"] == "1280x720"
    # Het wachtwoord staat niet in de opties.
    assert "geheim" not in str(entry.options)

    # Nieuw adres: alleen go2rtc krijgt de nieuwe bron, de camera blijft gelijk.
    _frigate_api(aioclient_mock, {"cameras": {NAAM: {}}, "go2rtc": {"streams": {NAAM: [BRON]}}})
    await _staat(client, 3, {**STAAT, "stream": {**STREAM, "adres": "192.168.1.51"}})
    await hass.async_block_till_done()
    go2rtc = _aanroepen(aioclient_mock, "PUT", f"go2rtc/streams/{NAAM}")
    assert len(go2rtc) == 1 and go2rtc[0][1].query["src"] == BRON_NIEUW
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert zet == [{"requires_restart": 0, "config_data": {"go2rtc": {"streams": {NAAM: [BRON_NIEUW]}}}}]
    assert entry.options["frigate_bron"] == vingerafdruk(BRON_NIEUW)

    # Dezelfde staat nog eens: niets naar Frigate.
    aioclient_mock.mock_calls.clear()
    await _staat(client, 4, {**STAAT, "stream": {**STREAM, "adres": "192.168.1.51", "kijkers": 1}})
    await hass.async_block_till_done()
    assert aioclient_mock.mock_calls == []

    # De tablet staat nu rechtop: Trinity past (nog) niets aan, maar meldt het één keer.
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="custom_components.trinity.frigate"):
        rechtop = {**STREAM, "adres": "192.168.1.51", "kijkers": 1, "breedte": 720, "hoogte": 1280}
        await _staat(client, 5, {**STAAT, "stream": rechtop})
        await _staat(client, 6, {**STAAT, "stream": rechtop})
        # Encoder even uit (niemand kijkt) en weer aan met dezelfde maat: geen tweede melding.
        await _staat(client, 7, {**STAAT, "stream": {**STREAM, "adres": "192.168.1.51"}})
        await _staat(client, 8, {**STAAT, "stream": rechtop})
        await hass.async_block_till_done()
    assert len([r for r in caplog.records if "vervormd" in r.getMessage()]) == 1
    assert aioclient_mock.mock_calls == []
    assert hass.states.get(schakelaar).attributes["streammaat"] == "720x1280"

    # Uit: camera en go2rtc-stream weg; opnames blijven in Frigate.
    _frigate_api(aioclient_mock, {"cameras": {NAAM: {}, "tuin": {}}, "go2rtc": {"streams": {NAAM: [BRON_NIEUW]}}})
    await hass.services.async_call("switch", "turn_off", {"entity_id": schakelaar}, blocking=True)
    await hass.async_block_till_done()
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert zet == [
        {"requires_restart": 0, "update_topic": f"config/cameras/{NAAM}/remove", "config_data": {"cameras": {NAAM: None}}},
        {"requires_restart": 0, "config_data": {"go2rtc": {"streams": {NAAM: None}}}},
    ]
    assert len(_aanroepen(aioclient_mock, "DELETE", f"go2rtc/streams/{NAAM}")) == 1
    assert entry.options == {}
    assert hass.states.get(schakelaar).state == "off"

    # Weer aan, en dan de tablet ontkoppelen: ook dan gaat hij uit Frigate.
    eigen = {"ffmpeg": {"inputs": [{"path": f"rtsp://127.0.0.1:8554/{NAAM}"}]}, "detect": {"width": 720, "height": 1280}}
    _frigate_api(aioclient_mock, {"cameras": {NAAM: eigen}, "go2rtc": {}})
    await hass.services.async_call("switch", "turn_on", {"entity_id": schakelaar}, blocking=True)
    # De camera stond er nog: Trinity voegt hem niet opnieuw toe en neemt de maat van Frigate over.
    assert [c[2].get("update_topic") for c in _aanroepen(aioclient_mock, "PUT", "config/set")] == [None]
    assert entry.options["frigate_maat"] == "720x1280"
    _frigate_api(aioclient_mock, {"cameras": {NAAM: {}}, "go2rtc": {"streams": {NAAM: [BRON_NIEUW]}}})
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    onderwerpen = [c[2].get("update_topic") for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert onderwerpen == [f"config/cameras/{NAAM}/remove", None]
    msg = await client.receive_json()
    assert msg["event"]["opdracht"] == "ontkoppeld"


async def test_zonder_frigate_of_stream(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    schakelaar = _entity(hass, "switch", "frigate")
    # Geen Frigate in HA: niets om naartoe te gaan.
    assert hass.states.get(schakelaar).state == "unavailable"

    # Met Frigate, maar de stream staat uit: een duidelijke melding, en niets naar Frigate.
    _frigate_integratie(hass)
    await _staat(client, 3, STAAT)
    await hass.async_block_till_done()
    assert hass.states.get(schakelaar).state == "off"
    with pytest.raises(HomeAssistantError) as fout:
        await hass.services.async_call("switch", "turn_on", {"entity_id": schakelaar}, blocking=True)
    assert fout.value.translation_key == "stream_uit"
    assert aioclient_mock.mock_calls == []

    # Frigate weigert: de melding van Frigate komt terug en staat bij de schakelaar.
    await _staat(client, 4, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done()
    aioclient_mock.get(f"{FRIGATE}/config", json={"cameras": {}})
    aioclient_mock.put(f"{FRIGATE}/go2rtc/streams/{NAAM}", status=400, json={"success": False, "message": "kapot"})
    with pytest.raises(HomeAssistantError, match="kapot"):
        await hass.services.async_call("switch", "turn_on", {"entity_id": schakelaar}, blocking=True)
    toestand = hass.states.get(schakelaar)
    assert toestand.state == "off"
    assert "kapot" in toestand.attributes["fout"]


async def test_opties_frigate_adres(hass: HomeAssistant, aioclient_mock) -> None:
    await _hub(hass)
    hub = _hub_entry(hass)

    aioclient_mock.get(f"{FRIGATE}/version", status=502)
    result = await hass.config_entries.options.async_init(hub.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"frigate_url": "frigate.test"})
    assert result["errors"] == {"frigate_url": "frigate_onbereikbaar"}

    # Een onverwachte fout wordt ook een gewone melding, geen "Unknown error".
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{FRIGATE}/version", exc=ValueError("vreemd"))
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"frigate_url": "frigate.test"})
    assert result["errors"] == {"frigate_url": "frigate_onbereikbaar"}

    # Alleen de hostnaam is genoeg: Trinity zet er http:// en poort 5000 bij.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{FRIGATE}/version", text="0.18.3-a19e23a")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"frigate_url": "frigate.test"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hub.options == {"frigate_url": "http://frigate.test:5000", "opnames_dagen": 30}


async def test_schakelaar_meteen_beschikbaar(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Na het invullen van het adres van Frigate hoeft de schakelaar niet op de tablet te wachten."""
    client, _ = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, STAAT)
    await hass.async_block_till_done()
    schakelaar = _entity(hass, "switch", "frigate")
    assert hass.states.get(schakelaar).state == "unavailable"

    aioclient_mock.get(f"{FRIGATE}/version", text="0.18.3")
    result = await hass.config_entries.options.async_init(_hub_entry(hass).entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"frigate_url": "frigate.test"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get(schakelaar).state == "off"


async def test_naam_van_iemand_anders(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Heet een eigen camera in Frigate al zo, dan krijgt de tablet een andere naam."""
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, {**STAAT, "stream": STREAM})
    await hass.async_block_till_done()
    eigen = {"ffmpeg": {"inputs": [{"path": "rtsp://trinity:*:*@192.168.1.243:8554/trinity"}]}}
    aioclient_mock.get(f"{FRIGATE}/config", json={"cameras": {NAAM: eigen}})
    aioclient_mock.put(f"{FRIGATE}/go2rtc/streams/{NAAM}_2", json={"success": True})
    aioclient_mock.put(f"{FRIGATE}/config/set", json={"success": True})
    aioclient_mock.get(f"{FRIGATE}/ffprobe", json=[])
    await hass.services.async_call("switch", "turn_on", {"entity_id": _entity(hass, "switch", "frigate")}, blocking=True)
    assert entry.options["frigate"] == f"{NAAM}_2"
    onderwerpen = [c[2].get("update_topic") for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    assert onderwerpen == [None, f"config/cameras/{NAAM}_2/add"]
    # Zonder meting geen detectiemaat: dan meet Frigate zelf.
    camera = _aanroepen(aioclient_mock, "PUT", "config/set")[1][2]["config_data"]["cameras"][f"{NAAM}_2"]
    assert "detect" not in camera


async def test_toevoegen_met_geluid(hass: HomeAssistant, hass_ws_client, aioclient_mock) -> None:
    """Heeft de stream geluid, dan neemt de nieuwe camera in Frigate meteen met geluid op."""
    _frigate_integratie(hass)
    client, entry = await _koppel(hass, hass_ws_client)
    await _staat(client, 2, {**STAAT, "stream": {**STREAM, "geluid": True}})
    await hass.async_block_till_done()
    _frigate_api(aioclient_mock, {"cameras": {}, "go2rtc": {"streams": {}}})
    await hass.services.async_call("switch", "turn_on", {"entity_id": _entity(hass, "switch", "frigate")}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    zet = [c[2] for c in _aanroepen(aioclient_mock, "PUT", "config/set")]
    camera = zet[1]["config_data"]["cameras"][NAAM]
    assert camera["ffmpeg"]["output_args"] == {"record": "preset-record-generic-audio-copy"}
    assert entry.options["frigate_geluid"] is True
