"""Media browser: Surveillance Station > camera > events."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.http.auth import async_sign_path
from homeassistant.components.media_player import MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .events import EventManager, SSEvent

LABELS = {
    "en": {
        "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        "event": "Event",
        "active": "ongoing",
    },
    "nl": {
        "days": ["ma", "di", "wo", "do", "vr", "za", "zo"],
        "months": ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"],
        "event": "Gebeurtenis",
        "active": "bezig",
    },
}


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    return SurveillanceStationMediaSource(hass)


def _sign(hass: HomeAssistant, path: str, hours: int = 2) -> str:
    try:
        return async_sign_path(hass, path, timedelta(hours=hours))
    except ValueError:
        return async_sign_path(hass, path, timedelta(hours=hours), use_content_user=True)


def _title(hass: HomeAssistant, ev: SSEvent) -> str:
    lang = LABELS.get((hass.config.language or "en").split("-")[0], LABELS["en"])
    local = dt_util.as_local(dt_util.utc_from_timestamp(ev.start))
    kind = ", ".join(ev.types) or lang["event"]
    length = f" ({ev.duration} s)" if ev.duration is not None else f" ({lang['active']})"
    return f"{lang['days'][local.weekday()]} {local.day} {lang['months'][local.month - 1]} {local:%H:%M:%S} · {kind}{length}"


class SurveillanceStationMediaSource(MediaSource):
    name = "Surveillance Station"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _managers(self) -> dict[str, EventManager]:
        return {
            entry.entry_id: entry.runtime_data.manager
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.state is ConfigEntryState.LOADED
        }

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        try:
            entry_id, cam, event_id = item.identifier.split("/")
            manager = self._managers()[entry_id]
            event = manager.get(int(cam), event_id)
        except (ValueError, KeyError) as err:
            raise Unresolvable(f"Unknown item {item.identifier}") from err
        if event is None:
            raise Unresolvable("Event no longer available")
        path = manager.event_attributes(event)["clip"]
        return PlayMedia(_sign(self.hass, path), "video/mp4")

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        managers = self._managers()
        parts = [p for p in (item.identifier or "").split("/") if p]

        if not parts:
            children = [
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{entry_id}/{cid}",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="",
                    title=cam["name"],
                    can_play=False,
                    can_expand=True,
                    children_media_class=MediaClass.VIDEO,
                )
                for entry_id, manager in managers.items()
                for cid, cam in manager.cameras.items()
            ]
            return BrowseMediaSource(
                domain=DOMAIN,
                identifier="",
                media_class=MediaClass.DIRECTORY,
                media_content_type="",
                title="Surveillance Station",
                can_play=False,
                can_expand=True,
                children=children,
                children_media_class=MediaClass.DIRECTORY,
            )

        if len(parts) != 2 or parts[0] not in managers:
            raise Unresolvable(f"Unknown item {item.identifier}")
        manager = managers[parts[0]]
        cid = int(parts[1])
        if cid not in manager.cameras:
            raise Unresolvable(f"Unknown camera {parts[1]}")

        children = []
        for ev in manager.events.get(cid, [])[:200]:
            attrs = manager.event_attributes(ev)
            children.append(
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=f"{parts[0]}/{cid}/{ev.id}",
                    media_class=MediaClass.VIDEO,
                    media_content_type="video/mp4",
                    title=_title(self.hass, ev),
                    can_play=True,
                    can_expand=False,
                    thumbnail=_sign(self.hass, attrs["thumbnail"], 24) if ev.thumb else None,
                )
            )
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{parts[0]}/{cid}",
            media_class=MediaClass.DIRECTORY,
            media_content_type="",
            title=manager.cameras[cid]["name"],
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.VIDEO,
        )
