"""Synology Surveillance Station: timeline, events and clips in Home Assistant."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from pathlib import Path
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .api import RESERVED_PARAMS, AuthError, CannotConnect, SurveillanceStationApi, SurveillanceStationError
from .const import (
    CARD_FILE,
    AVAILABILITY_CHECK_SECONDS,
    CLOCK_CHECK_MINUTES,
    CLOCK_ISSUE_CLEAR_SECONDS,
    CLOCK_ISSUE_ID,
    CLOCK_ISSUE_SECONDS,
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    PRESET_REFRESH_MINUTES,
    SERVICE_LIST_RECORDINGS,
    SERVICE_PTZ_GOTO_PRESET,
    SERVICE_PTZ_MOVE,
    SIGNAL_UPDATED,
    STATIC_URL,
    VERSION,
)
from .events import EventManager
from .timeline import PlayView, async_register_websocket
from .views import ClipView, ThumbView

_LOGGER = logging.getLogger(__name__)
READ_ONLY_PREFIXES = ("List", "Get", "Query", "Count", "Enum", "Load", "Search")

PLATFORMS = [Platform.SENSOR, Platform.IMAGE]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class SSRuntime:
    """Runtime data per config entry."""

    api: SurveillanceStationApi
    cameras: dict[int, dict[str, Any]]
    manager: EventManager


type SSConfigEntry = ConfigEntry[SSRuntime]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register views, the card and services once."""
    hass.http.register_view(ClipView())
    hass.http.register_view(ThumbView())
    hass.http.register_view(PlayView())
    async_register_websocket(hass)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), False)]
    )
    add_extra_js_url(hass, f"{STATIC_URL}/{CARD_FILE}?v={VERSION}")

    def _nas_error(err: SurveillanceStationError) -> HomeAssistantError:
        """A failure on the NAS side: not the user's input."""
        return HomeAssistantError(
            translation_domain=DOMAIN, translation_key="nas_error", translation_placeholders={"error": str(err)}
        )

    def _find_camera(wanted_raw: Any) -> tuple[SSRuntime, int, dict[str, Any]]:
        wanted = str(wanted_raw).strip().lower()
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is not ConfigEntryState.LOADED:
                continue
            runtime: SSRuntime = entry.runtime_data
            for cid, cam in runtime.cameras.items():
                if wanted in (str(cid), cam["name"].lower()):
                    return runtime, cid, cam
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="camera_not_found",
            translation_placeholders={"camera": str(wanted_raw)},
        )

    async def _list_recordings(call: ServiceCall) -> ServiceResponse:
        hours = float(call.data.get("hours", 2))
        runtime, cid, cam = _find_camera(call.data["camera"])
        now = dt_util.utcnow().timestamp()
        try:
            raw = await runtime.api.list_recordings_raw(cid, now - hours * 3600, now, 50)
        except SurveillanceStationError as err:
            raise _nas_error(err) from err
        return {"camera_id": cid, "camera": cam["name"], "response": raw}

    def _ptz_camera(call: ServiceCall) -> tuple[SSRuntime, int, dict[str, Any]]:
        runtime, cid, cam = _find_camera(call.data["camera"])
        if not cam.get("ptz"):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_ptz",
                translation_placeholders={"camera": cam["name"]},
            )
        return runtime, cid, cam

    def _home_preset(cam: dict[str, Any]) -> int | None:
        for preset in cam.get("presets", []):
            if str(preset["name"]).strip().lower() == "home":
                return int(preset["id"])
        return None

    async def _ptz_move(call: ServiceCall) -> None:
        runtime, cid, cam = _ptz_camera(call)
        direction = call.data["direction"]
        duration = float(call.data.get("duration", 0.5))
        api = runtime.api
        try:
            if direction == "home":
                # Surveillance Station has no home position of its own: a preset named
                # "Home" goes first, otherwise the camera's own home position (if any).
                preset_id = _home_preset(cam)
                if preset_id is None and await _async_load_presets(api, cam):
                    preset_id = _home_preset(cam)
                if preset_id is not None:
                    await api.ptz_go_preset(cid, preset_id)
                else:
                    await api.ptz_move(cid, "home")
                return
            if direction.startswith("zoom_"):
                control = direction.removeprefix("zoom_")
                await api.ptz_zoom(cid, control, "Start")
                await asyncio.sleep(duration)
                await api.ptz_zoom(cid, control, "Stop")
                return
            await api.ptz_move(cid, direction, "Start")
            await asyncio.sleep(duration)
            await api.ptz_move(cid, direction, "Stop")
        except SurveillanceStationError as err:
            raise _nas_error(err) from err

    async def _ptz_goto_preset(call: ServiceCall) -> None:
        runtime, cid, cam = _ptz_camera(call)
        wanted = str(call.data["preset"]).strip()

        def _match() -> int | None:
            for preset in cam.get("presets", []):
                if wanted in (str(preset["id"]), preset["name"]) or wanted.lower() == preset["name"].lower():
                    return int(preset["id"])
            return None

        preset_id = _match()
        if preset_id is None and await _async_load_presets(runtime.api, cam):
            # a preset added in Surveillance Station since the last refresh
            preset_id = _match()
        if preset_id is None and wanted.isdigit():
            preset_id = int(wanted)
        if preset_id is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="preset_not_found",
                translation_placeholders={"preset": wanted, "camera": cam["name"]},
            )
        try:
            await runtime.api.ptz_go_preset(cid, preset_id)
        except SurveillanceStationError as err:
            raise _nas_error(err) from err

    async def _api_call(call: ServiceCall) -> ServiceResponse:
        method = str(call.data["method"])
        if not method.startswith(READ_ONLY_PREFIXES):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="read_only")
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is not ConfigEntryState.LOADED:
                continue
            runtime: SSRuntime = entry.runtime_data
            params = {
                key: val for key, val in call.data.get("params", {}).items() if key not in RESERVED_PARAMS
            }
            try:
                data = await runtime.api.request(
                    call.data["api"], method, int(call.data.get("version", 1)), **params
                )
            except SurveillanceStationError as err:
                raise _nas_error(err) from err
            return {"response": data}
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")

    # Raw API access through the stored NAS account: administrators only.
    async_register_admin_service(
        hass,
        DOMAIN,
        "api_call",
        _api_call,
        schema=vol.Schema(
            {
                vol.Required("api"): vol.All(cv.string, vol.Match(r"^SYNO\.SurveillanceStation\.")),
                vol.Required("method"): cv.string,
                vol.Optional("version", default=1): vol.Coerce(int),
                vol.Optional("params", default={}): dict,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )

    # PTZ control is meant for every user who can see the camera, like the PTZ buttons in DS cam.
    hass.services.async_register(
        DOMAIN,
        SERVICE_PTZ_MOVE,
        _ptz_move,
        schema=vol.Schema(
            {
                vol.Required("camera"): cv.string,
                vol.Required("direction"): vol.In(
                    ["up", "down", "left", "right", "home", "zoom_in", "zoom_out"]
                ),
                vol.Optional("duration", default=0.5): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=5)),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PTZ_GOTO_PRESET,
        _ptz_goto_preset,
        schema=vol.Schema({vol.Required("camera"): cv.string, vol.Required("preset"): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_LIST_RECORDINGS,
        _list_recordings,
        schema=vol.Schema(
            {
                vol.Required("camera"): cv.string,
                vol.Optional("hours", default=2): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=168)),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SSConfigEntry) -> bool:
    """Set up a Surveillance Station config entry."""
    session = async_get_clientsession(
        hass, verify_ssl=entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
    )
    api = SurveillanceStationApi(
        session,
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        entry.data[CONF_SSL],
    )
    try:
        await api.login()
        cameras = {cam["id"]: cam for cam in await api.list_cameras()}
        for cam in cameras.values():
            cam["presets"] = []
            await _async_load_presets(api, cam)
    except AuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except SurveillanceStationError as err:
        # The API client's errors carry no URL, so no credentials or session ids.
        raise ConfigEntryNotReady(f"Surveillance Station not reachable: {err}") from err
    except (aiohttp.ClientError, asyncio.TimeoutError) as err:
        raise ConfigEntryNotReady(
            f"Surveillance Station not reachable ({type(err).__name__})"
        ) from None

    manager = EventManager(hass, entry, api, cameras)
    await manager.async_start()
    entry.runtime_data = SSRuntime(api=api, cameras=cameras, manager=manager)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # The login requests already measured the NAS clock; check it again regularly.
    _async_update_clock_issue(hass, entry, api)

    async def _check_clock(_now: datetime) -> None:
        try:
            await api.async_check_clock()
        except SurveillanceStationError as err:
            _LOGGER.debug("Clock check failed: %s", err)
            return
        _async_update_clock_issue(hass, entry, api)

    entry.async_on_unload(
        async_track_time_interval(hass, _check_clock, timedelta(minutes=CLOCK_CHECK_MINUTES))
    )

    # Entities go unavailable while the NAS can't be reached, and come back after.
    async def _check_available(_now: datetime) -> None:
        try:
            await api.async_check_clock()
        except CannotConnect as err:
            manager.async_set_available(False, str(err))
            return
        except SurveillanceStationError as err:
            # the NAS answered, just not as expected: it is reachable
            _LOGGER.debug("Availability check: %s", err)
        manager.async_set_available(True)

    entry.async_on_unload(
        async_track_time_interval(hass, _check_available, timedelta(seconds=AVAILABILITY_CHECK_SECONDS))
    )

    # Presets added or renamed in Surveillance Station show up without a reload.
    async def _refresh_presets(_now: datetime) -> None:
        for cam in cameras.values():
            if await _async_load_presets(api, cam):
                async_dispatcher_send(hass, SIGNAL_UPDATED.format(entry.entry_id), cam["id"])

    entry.async_on_unload(
        async_track_time_interval(hass, _refresh_presets, timedelta(minutes=PRESET_REFRESH_MINUTES))
    )
    return True


async def _async_load_presets(api: SurveillanceStationApi, cam: dict[str, Any]) -> bool:
    """Read the presets of a PTZ camera into cam["presets"]. True when they changed."""
    if not cam.get("ptz"):
        return False
    try:
        presets = await api.ptz_presets(cam["id"])
    except SurveillanceStationError as err:
        _LOGGER.debug("PTZ presets for camera %s not available: %s", cam["id"], err)
        return False
    if presets == cam.get("presets"):
        return False
    cam["presets"] = presets
    return True


def _format_offset(seconds: float) -> str:
    sign = "+" if seconds >= 0 else "-"
    minutes, secs = divmod(int(round(abs(seconds))), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{sign}{hours} h {minutes} min"
    if minutes:
        return f"{sign}{minutes} min {secs} s"
    return f"{sign}{secs} s"


def _async_update_clock_issue(
    hass: HomeAssistant, entry: SSConfigEntry, api: SurveillanceStationApi
) -> None:
    """Repair issue while the NAS clock and the Home Assistant clock differ too much."""
    measured = api.clock_offset_measured
    if measured is None:
        return
    issue_id = CLOCK_ISSUE_ID.format(entry.entry_id)
    if abs(measured) >= CLOCK_ISSUE_SECONDS:
        _LOGGER.debug(
            "NAS clock differs %+.0f s from Home Assistant; correcting timestamps by %+.0f s",
            measured,
            api.clock_offset,
        )
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="clock_offset",
            translation_placeholders={"title": entry.title, "offset": _format_offset(measured)},
        )
    elif abs(measured) < CLOCK_ISSUE_CLEAR_SECONDS:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


async def async_unload_entry(hass: HomeAssistant, entry: SSConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.manager.async_stop()
        await entry.runtime_data.api.logout()
        ir.async_delete_issue(hass, DOMAIN, CLOCK_ISSUE_ID.format(entry.entry_id))
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: SSConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
