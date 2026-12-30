"""DS cam style timeline: recordings (grey), events (blue) and playback from any moment."""

from __future__ import annotations

from functools import partial
from http import HTTPStatus
import logging
from typing import Any

from aiohttp import web
import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.util import dt as dt_util

from .const import CONF_TRIGGERS, DOMAIN, MERGE_GAP, URL_BASE
from .events import ClipNotAvailable, EventManager

_LOGGER = logging.getLogger(__name__)

MAX_RANGE = 3 * 86400  # s per timeline request
MIN_CHUNK = 5
MAX_CHUNK = 300


def _manager(hass: HomeAssistant, entry_id: str) -> EventManager | None:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry.runtime_data.manager


def _label(hass: HomeAssistant, manager: EventManager, camera_id: int, entity_id: str) -> str:
    current = hass.states.get(entity_id)
    name = (current.name if current else None) or entity_id
    cam_name = manager.cameras[camera_id]["name"]
    if name.lower().startswith(cam_name.lower()):
        name = name[len(cam_name):].strip(" -·:") or name
    return name[:1].upper() + name[1:]


async def async_history_events(
    hass: HomeAssistant, manager: EventManager, camera_id: int, start: float, end: float
) -> list[dict[str, Any]]:
    """Events from the recorder history of the trigger sensors."""
    triggers: list[str] = manager.camera_options(camera_id).get(CONF_TRIGGERS, [])
    intervals: list[tuple[float, float, str]] = []
    now = dt_util.utcnow().timestamp()
    if triggers and "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

        states: dict[str, list[State]] = await get_instance(hass).async_add_executor_job(
            partial(
                history.get_significant_states,
                hass,
                dt_util.utc_from_timestamp(start),
                dt_util.utc_from_timestamp(end),
                triggers,
                None,
                True,  # include_start_time_state
                True,  # significant_changes_only
                False,  # minimal_response
                False,  # no_attributes
            )
        )
        for entity_id, entity_states in states.items():
            opened: float | None = None
            label = _label(hass, manager, camera_id, entity_id)
            for state in entity_states:
                ts = state.last_changed.timestamp()
                if state.state == STATE_ON and opened is None:
                    opened = max(ts, start)
                elif state.state != STATE_ON and opened is not None:
                    intervals.append((opened, ts, label))
                    opened = None
            if opened is not None:
                intervals.append((opened, min(end, now), label))

    # Events stored by the integration itself (also when the recorder has purged them)
    for ev in manager.events.get(camera_id, []):
        ev_end = ev.end or now
        if ev_end >= start and ev.start <= end:
            for label in ev.types or ["Gebeurtenis"]:
                intervals.append((ev.start, ev_end, label))

    intervals.sort()
    merged: list[dict[str, Any]] = []
    for s, e, label in intervals:
        if merged and s <= merged[-1]["end"] + MERGE_GAP:
            last = merged[-1]
            last["end"] = max(last["end"], e)
            if label not in last["types"]:
                last["types"].append(label)
        else:
            merged.append({"start": s, "end": max(e, s + 1), "types": [label]})
    return merged


@websocket_api.websocket_command(
    {
        vol.Required("type"): "surveillance_station/timeline",
        vol.Required("entry_id"): str,
        vol.Required("camera_id"): vol.Coerce(int),
        vol.Required("start"): vol.Coerce(float),
        vol.Required("end"): vol.Coerce(float),
    }
)
@websocket_api.async_response
async def ws_timeline(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    manager = _manager(hass, msg["entry_id"])
    if manager is None or msg["camera_id"] not in manager.cameras:
        connection.send_error(msg["id"], "not_found", "Camera or config entry not found")
        return
    now = dt_util.utcnow().timestamp()
    end = min(msg["end"], now)
    start = max(msg["start"], end - MAX_RANGE)
    cid = msg["camera_id"]

    recordings: list[list[float]] = []
    try:
        recs = await manager.api.list_recordings(cid, start - 3600, end, limit=500)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Recording list for the timeline failed: %s", err)
        recs = []
    recs.sort(key=lambda r: r["start"])
    for idx, rec in enumerate(recs):
        rec_end = rec["stop"] or (recs[idx + 1]["start"] if idx + 1 < len(recs) else now)
        if rec_end >= start and rec["start"] <= end:
            recordings.append([rec["start"], rec_end])

    events = await async_history_events(hass, manager, cid, start, end)
    connection.send_result(
        msg["id"],
        {
            "start": start,
            "end": end,
            "now": now,
            "recordings": recordings,
            "events": events,
            "pre_roll": manager.pre_roll(cid),
        },
    )


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_timeline)


class PlayView(HomeAssistantView):
    """A piece of recording from any moment (for the timeline)."""

    url = URL_BASE + "/play/{entry_id}/{camera_id}/{start}_{duration}.mp4"
    name = "api:surveillance_station:play"
    requires_auth = True

    async def get(
        self, request: web.Request, entry_id: str, camera_id: str, start: str, duration: str
    ) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        manager = _manager(hass, entry_id)
        try:
            cid = int(camera_id)
            t0 = float(start)
            dur = max(MIN_CHUNK, min(MAX_CHUNK, int(duration)))
        except ValueError:
            return web.Response(status=HTTPStatus.BAD_REQUEST)
        if manager is None or cid not in manager.cameras:
            return web.Response(status=HTTPStatus.NOT_FOUND, text="Camera not found")
        now = dt_util.utcnow().timestamp()
        t1 = min(t0 + dur, now - 2)
        if t1 <= t0 + 1:
            return web.Response(status=HTTPStatus.CONFLICT, text="This part has not been recorded yet")
        final = t0 + dur < now - 10
        # the card asks for a repaired copy when the browser could not play a piece
        repair = request.query.get("repair") == "1"
        _LOGGER.debug(
            "Playback camera %s: %s to %s (Home Assistant time), NAS clock correction %+.0f s%s",
            cid,
            dt_util.utc_from_timestamp(t0).isoformat(),
            dt_util.utc_from_timestamp(t1).isoformat(),
            manager.api.clock_offset,
            ", repair requested" if request.query.get("repair") == "1" else "",
        )
        try:
            path = await manager.clips.async_get(cid, t0, t1, final, repair=repair)
        except ClipNotAvailable as err:
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE, text=str(err))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Playback from %s failed: %s", dt_util.utc_from_timestamp(t0).isoformat(), err)
            return web.Response(status=HTTPStatus.BAD_GATEWAY, text="Surveillance Station returned an error")
        return web.FileResponse(
            path,
            headers={
                "Content-Type": "video/mp4",
                "Cache-Control": "private, max-age=300" if final else "no-store",
            },
        )
