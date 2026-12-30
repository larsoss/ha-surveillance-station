"""Sensors: last event and events today."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import SSConfigEntry
from .const import ATTR_EVENTS_COUNT
from .entity import SSCameraEntity

# The entities are pushed from the event manager: no polling, no limit needed.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: SSConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager = entry.runtime_data.manager
    entities: list[SensorEntity] = []
    for camera in entry.runtime_data.cameras.values():
        entities.append(LastEventSensor(manager, camera))
        entities.append(EventsTodaySensor(manager, camera))
    async_add_entities(entities)


class LastEventSensor(SSCameraEntity, SensorEntity):
    """Time of the last event, with clip/thumbnail and a recent list."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    # Keep the list out of the recorder database.
    _unrecorded_attributes = frozenset({"events", "clip", "thumbnail", "ptz", "ptz_presets"})

    def __init__(self, manager, camera) -> None:
        super().__init__(manager, camera, "laatste_gebeurtenis")
        self._update_from_manager()

    @callback
    def _update_from_manager(self) -> None:
        latest = self.manager.latest(self.camera_id)
        camera = self.manager.cameras.get(self.camera_id, {})
        base = {
            "entry_id": self.manager.entry.entry_id,
            "camera_id": self.camera_id,
            "camera_name": camera.get("name"),
            "ptz": bool(camera.get("ptz")),
            "ptz_presets": [p["name"] for p in camera.get("presets", [])],
        }
        if latest is None:
            self._attr_native_value = None
            self._attr_extra_state_attributes = {**base, "events": []}
            return
        self._attr_native_value = dt_util.utc_from_timestamp(latest.start)
        attrs: dict[str, Any] = self.manager.event_attributes(latest)
        attrs["event_id"] = attrs.pop("id")
        attrs["events"] = [
            self.manager.event_attributes(ev)
            for ev in self.manager.events.get(self.camera_id, [])[:ATTR_EVENTS_COUNT]
        ]
        self._attr_extra_state_attributes = {**base, **attrs}


class EventsTodaySensor(SSCameraEntity, SensorEntity):
    """Number of events today."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, manager, camera) -> None:
        super().__init__(manager, camera, "gebeurtenissen_vandaag")
        self._update_from_manager()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        @callback
        def _midnight(_now: datetime) -> None:
            self._update_from_manager()
            self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_change(self.hass, _midnight, hour=0, minute=0, second=5)
        )

    @callback
    def _update_from_manager(self) -> None:
        start_of_day = dt_util.start_of_local_day().timestamp()
        self._attr_native_value = sum(
            1 for ev in self.manager.events.get(self.camera_id, []) if ev.start >= start_of_day
        )
