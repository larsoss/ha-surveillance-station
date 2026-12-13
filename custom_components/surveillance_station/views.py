"""HTTP views for clips and thumbnails (HA auth or signed URL)."""

from __future__ import annotations

from http import HTTPStatus
import logging
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import DOMAIN, URL_BASE
from .events import ClipNotAvailable, EventManager, SSEvent

_LOGGER = logging.getLogger(__name__)


def _lookup(
    hass: HomeAssistant, entry_id: str, camera_id: str, event_id: str
) -> tuple[EventManager, SSEvent] | None:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    try:
        cid = int(camera_id)
    except ValueError:
        return None
    manager: EventManager = entry.runtime_data.manager
    event = manager.get(cid, event_id)
    if event is None:
        return None
    return manager, event


class ClipView(HomeAssistantView):
    """Clip of an event, cut from the Surveillance Station recording."""

    url = URL_BASE + "/clip/{entry_id}/{camera_id}/{event_id}.mp4"
    name = "api:surveillance_station:clip"
    requires_auth = True

    async def get(
        self, request: web.Request, entry_id: str, camera_id: str, event_id: str
    ) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        found = _lookup(hass, entry_id, camera_id, event_id)
        if found is None:
            return web.Response(status=HTTPStatus.NOT_FOUND, text="Event not found")
        manager, event = found
        start, end, final = manager.clip_window(event)
        try:
            path = await manager.clips.async_get(event.camera_id, start, end, final)
        except ClipNotAvailable as err:
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE, text=str(err))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Clip %s ophalen mislukt: %s", event.id, err)
            return web.Response(status=HTTPStatus.BAD_GATEWAY, text="Surveillance Station returned an error")
        return web.FileResponse(
            path,
            headers={
                "Content-Type": "video/mp4",
                "Cache-Control": "private, max-age=300" if final else "no-store",
            },
        )


class ThumbView(HomeAssistantView):
    """Thumbnail of an event."""

    url = URL_BASE + "/thumb/{entry_id}/{camera_id}/{event_id}.jpg"
    name = "api:surveillance_station:thumb"
    requires_auth = True

    async def get(
        self, request: web.Request, entry_id: str, camera_id: str, event_id: str
    ) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        found = _lookup(hass, entry_id, camera_id, event_id)
        if found is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        manager, event = found
        data = await manager.async_thumbnail(event)
        if not data:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.Response(
            body=data,
            content_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=86400"},
        )
