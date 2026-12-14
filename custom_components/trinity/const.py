"""Vaste waarden voor de Trinity-integratie."""

from __future__ import annotations

DOMAIN = "trinity"

# Twee soorten config entries: één "ontvangst" (hub) die de integratie laadt,
# en één per gekoppelde tablet.
SOORT = "soort"
SOORT_HUB = "hub"
SOORT_TABLET = "tablet"
HUB_ID = "trinity_hub"

CONF_TABLET_ID = "tablet_id"
CONF_NAAM = "naam"
CONF_CODE = "code"

# Wordt verstuurd als de staat of de verbinding van een tablet verandert.
SIGNAAL_TABLET = "trinity_tablet_{}"
# Wordt verstuurd als er nieuwe informatie over app-versies is (of het token verandert).
SIGNAAL_RELEASES = "trinity_releases"

# Updates van de app: de (privé) repo op GitHub, gelezen met een token uit de opties van de hub.
CONF_GITHUB_TOKEN = "github_token"
APP_REPO = "rsatoer/trinity-app"
APK_PAD = "/api/trinity/apk"

ROLLEN = ["kiosk", "achtergrond", "smartspeaker"]

# Frigate: het adres (optie van de hub; leeg = dat van de Frigate-integratie) en per tablet in de opties
# de cameranaam in Frigate, een vingerafdruk van de streambron en de detectiemaat die Trinity instelde.
CONF_FRIGATE_URL = "frigate_url"
CONF_FRIGATE = "frigate"
CONF_FRIGATE_BRON = "frigate_bron"
CONF_FRIGATE_MAAT = "frigate_maat"
# Frigate decodeert de camera zonder hardwareversnelling (ook bij camera's van voor die keuze).
CONF_FRIGATE_HWACCEL = "frigate_hwaccel"
# Trinity zette de camera in Frigate uit (camera op afroep die slaapt); weer aan als hij wakker wordt.
CONF_FRIGATE_UIT = "frigate_uit"
# Optie per tablet: de camera in Frigate neemt met geluid op (de tablet heeft geluid in de stream).
CONF_FRIGATE_GELUID = "frigate_geluid"
# Het adres van Frigate kan veranderd zijn: de Frigate-schakelaars kijken opnieuw of ze beschikbaar zijn.
SIGNAAL_FRIGATE = f"{DOMAIN}_frigate"

# Alarm: een foute code op het alarmscherm van een tablet. Het event komt pas als de foto er is (of niet komt),
# zodat een automatisering de foto meteen kan meesturen.
EVENT_FOUTE_CODE = f"{DOMAIN}_foute_code"
SIGNAAL_FOUTE_CODE = "trinity_foute_code_{}"
# Zo lang wacht de integratie op de foto bij een foute code.
FOTO_WACHT = 8.0

# Opnames (foto's en clips) in de mediamap van HA, per tablet in een eigen map onder deze.
MEDIA_MAP = "trinity"
# Optie van de hub: opnames na zoveel dagen weghalen (0 = altijd bewaren).
CONF_OPNAMES_DAGEN = "opnames_dagen"
OPNAMES_DAGEN = 30
# Een clip (beeld of geluid) bij een foute code: komt in stukken binnen na het event; zo lang wacht de integratie.
EVENT_OPNAME = f"{DOMAIN}_opname"
OPNAME_WACHT = 180.0
OPNAME_MAX = 64 * 1024 * 1024
OPNAME_SOORTEN = {"video": ".mp4", "geluid": ".m4a"}
# Het alarm is op het alarmscherm van een tablet uitgeschakeld: wie (de gebruiker van Alarmo) en de foto.
EVENT_UITGESCHAKELD = f"{DOMAIN}_uitgeschakeld"
SIGNAAL_UITGESCHAKELD = "trinity_uitgeschakeld_{}"
