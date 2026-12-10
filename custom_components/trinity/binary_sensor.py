"""Binaire sensoren: laden, en de camera en stream van de tablet."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import TrinityConfigEntry
from .entity import TrinityEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: TrinityConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    tablet = entry.runtime_data
    async_add_entities(
        [
            Laden(tablet, "laden"),
            Camerabeweging(tablet, "camerabeweging"),
            CameraActief(tablet, "camera_actief"),
            CameraWakker(tablet, "camera_wakker"),
            StreamActief(tablet, "stream_actief"),
        ]
    )


class Laden(TrinityEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING

    @property
    def is_on(self) -> bool | None:
        return self.staat("laden")


class _CameraEntity(TrinityEntity):
    """Alleen beschikbaar als de module camera op de tablet aan staat."""

    def camera(self) -> dict:
        return self.staat("camera") or {}

    @property
    def available(self) -> bool:
        return super().available and bool(self.camera().get("aan"))


class Camerabeweging(_CameraEntity, BinarySensorEntity):
    """Beweging gezien door de camera van de tablet (boven de melddrempel)."""

    _attr_device_class = BinarySensorDeviceClass.MOTION

    @property
    def is_on(self) -> bool | None:
        return self.camera().get("beweging")


class CameraActief(_CameraEntity, BinarySensorEntity):
    """Staat de camera nu aan? Om te kijken (standaard met het scherm uit), voor de stream of een foto."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        return self.camera().get("actief")


class CameraWakker(_CameraEntity, BinarySensorEntity):
    """Camera op afroep: is hij wakker? Met tot wanneer, en waardoor (een sensor, live beeld, een actie).

    Alleen beschikbaar als de camera op de tablet op afroep staat.
    """

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def available(self) -> bool:
        return super().available and bool(self.camera().get("afroep"))

    @property
    def is_on(self) -> bool | None:
        return self.camera().get("wakker")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        camera = self.camera()
        extra: dict[str, Any] = {}
        tot = camera.get("wakker_tot")
        if isinstance(tot, (int, float)) and camera.get("wakker"):
            extra["tot"] = dt_util.utc_from_timestamp(tot).isoformat()
        if camera.get("wakker") and camera.get("wakker_door"):
            extra["door"] = camera["wakker_door"]
        return extra


class StreamActief(_CameraEntity, BinarySensorEntity):
    """Kijkt er nu iemand naar de stream (HA zelf, Frigate, VLC)? Alleen als de stream aan staat."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def stream(self) -> dict:
        return self.staat("stream") or {}

    @property
    def available(self) -> bool:
        return super().available and bool(self.stream().get("aan"))

    @property
    def is_on(self) -> bool | None:
        return bool(self.stream().get("kijkers"))

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        return {"kijkers": int(self.stream().get("kijkers") or 0)}
