"""Base entity per camera."""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATED
from .events import EventManager


class SSCameraEntity(Entity):
    """Entity tied to one Surveillance Station camera."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: EventManager, camera: dict[str, Any], key: str) -> None:
        self.manager = manager
        self.camera_id: int = camera["id"]
        entry_id = manager.entry.entry_id
        self._attr_unique_id = f"{entry_id}_{self.camera_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{self.camera_id}")},
            name=camera["name"],
            manufacturer=camera.get("vendor") or "Synology",
            model=camera.get("model") or "Surveillance Station-camera",
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_UPDATED.format(self.manager.entry.entry_id),
                self._handle_update,
            )
        )

    @property
    def available(self) -> bool:
        """Unavailable while the NAS can't be reached."""
        return self.manager.available

    @callback
    def _handle_update(self, camera_id: int) -> None:
        if camera_id == self.camera_id:
            self._update_from_manager()
            self.async_write_ha_state()

    @callback
    def _update_from_manager(self) -> None:
        """Override in subclasses."""
