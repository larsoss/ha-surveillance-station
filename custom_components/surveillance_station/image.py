"""Image entity with the thumbnail of the last event."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import SSConfigEntry
from .entity import SSCameraEntity

# Thumbnails come from the local store or one request to the NAS each.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: SSConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager = entry.runtime_data.manager
    async_add_entities(
        LastEventImage(hass, manager, camera) for camera in entry.runtime_data.cameras.values()
    )


class LastEventImage(SSCameraEntity, ImageEntity):
    """Thumbnail of the last event."""

    _attr_content_type = "image/jpeg"

    def __init__(self, hass: HomeAssistant, manager, camera) -> None:
        SSCameraEntity.__init__(self, manager, camera, "laatste_gebeurtenis_beeld")
        ImageEntity.__init__(self, hass)
        self._event_key: tuple[str, bool] | None = None
        self._update_from_manager()

    @callback
    def _update_from_manager(self) -> None:
        latest = self.manager.latest(self.camera_id)
        key = (latest.id, latest.thumb) if latest else None
        if key != self._event_key:
            self._event_key = key
            self._cached_image = None
            self._attr_image_last_updated = (
                dt_util.utcnow() if latest is not None else None
            )

    async def async_image(self) -> bytes | None:
        latest = self.manager.latest(self.camera_id)
        if latest is None:
            return None
        return await self.manager.async_thumbnail(latest)
