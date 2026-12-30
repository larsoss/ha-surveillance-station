"""Small async client for the Synology Surveillance Station Web API."""

from __future__ import annotations

import asyncio
from collections import deque
from email.utils import parsedate_to_datetime
import logging
import os
import re
import statistics
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

_LOGGER = logging.getLogger(__name__)

API_INFO = "SYNO.API.Info"
API_AUTH = "SYNO.API.Auth"
API_CAMERA = "SYNO.SurveillanceStation.Camera"
API_RECORDING = "SYNO.SurveillanceStation.Recording"
API_EVENT_LEGACY = "SYNO.SurveillanceStation.Event"
API_PTZ = "SYNO.SurveillanceStation.PTZ"
API_RECORDING_PICKER = "SYNO.SurveillanceStation.RecordingPicker"

# RecordingPicker.EnumInterval event_map: [count, recording flags, metadata flags] per run of
# intervals. Flag 1 = recording, 256 = motion; other flags and any metadata flags
# (camera-side smart detection) also mark activity.
REC_FLAG_RECORDING = 1
REC_FLAG_MOTION = 256

PTZ_DIRECTIONS = ("up", "down", "left", "right", "home")
PTZ_ZOOM = ("in", "out")

# Session expired / invalid -> log in again
SESSION_ERRORS = {105, 106, 107, 119}
# Login errors that require new credentials
AUTH_ERRORS = {400, 401, 402, 403, 404, 406, 407, 408, 409, 410}
# Request keys the client sets itself; callers may not override them
RESERVED_PARAMS = frozenset({"api", "method", "version", "_sid", "account", "passwd", "session", "format"})

# Clock of the NAS versus Home Assistant (from the HTTP Date header of DSM responses)
CLOCK_SAMPLES = 9  # median over the last responses
CLOCK_APPLY_THRESHOLD = 10  # s: correct timestamps from this difference on
CLOCK_MAX_ROUNDTRIP = 4  # s: slower responses give no reliable measurement

_SID_RE = re.compile(r"(_sid=)[^&\s\"']+")


class SurveillanceStationError(Exception):
    """Generic Surveillance Station error."""


class AuthError(SurveillanceStationError):
    """Login failed."""


class NotFoundError(SurveillanceStationError):
    """Requested recording does not exist."""


class CannotConnect(SurveillanceStationError):
    """The NAS could not be reached or answered with an HTTP error."""


def redact_sid(text: str) -> str:
    """Replace session ids in text (for example ffmpeg output) before it is logged."""
    return _SID_RE.sub(r"\1REDACTED", text)


def _check_status(resp: aiohttp.ClientResponse) -> None:
    """Raise on an HTTP error status without putting the request URL in the message."""
    if resp.status >= 400:
        raise CannotConnect(f"Surveillance Station returned HTTP {resp.status}")


def _connection_error(err: aiohttp.ClientError) -> CannotConnect:
    """Error for a failed request that names only the error type, never the URL."""
    if isinstance(err, aiohttp.ClientResponseError):
        return CannotConnect(f"Surveillance Station returned HTTP {err.status}")
    return CannotConnect(f"Connection to Surveillance Station failed ({type(err).__name__})")


def _ts(value: Any) -> float:
    """Convert an SS timestamp (s or ms) to seconds."""
    try:
        val = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if val > 1e12:  # milliseconds
        val /= 1000
    return val


_FILE_TS = re.compile(r"-(\d{13})-")


def _start_from_path(path: Any) -> float:
    """Start time from the file name, e.g. Deurbel-20261213-145459-1797170099359-7.mp4."""
    match = _FILE_TS.search(str(path or ""))
    return int(match.group(1)) / 1000 if match else 0.0


def normalize_recording(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalise a recording from Recording/Event.List."""
    start = _ts(raw.get("startTime", raw.get("start_time"))) or _start_from_path(raw.get("filePath"))
    return {
        "id": raw.get("id", raw.get("eventId")),
        "camera_id": raw.get("cameraId", raw.get("camera_id")),
        "start": start,
        "stop": 0.0 if raw.get("recording") else _ts(raw.get("stopTime", raw.get("stop_time"))),
        "mode": raw.get("mode"),
        "reason": raw.get("reason"),
        "status": raw.get("status"),
        "mount_id": raw.get("mountId"),
    }


def parse_event_map(
    event_map: list[Any], start: float, interval: int, convert: Any = None
) -> list[tuple[float, float, list[str]]]:
    """Turn a run-length event_map into (start, end, types) periods of activity."""
    out: list[tuple[float, float, list[str]]] = []
    t = float(start)
    for run in event_map:
        try:
            count, flags, meta = int(run[0]), int(run[1]), int(run[2]) if len(run) > 2 else 0
        except (TypeError, ValueError, IndexError):
            continue
        length = count * interval
        types: list[str] = []
        if flags & REC_FLAG_MOTION:
            types.append("Motion")
        if flags & ~(REC_FLAG_RECORDING | REC_FLAG_MOTION):
            types.append("Alarm")
        if meta:
            types.append("Detection")
        if types:
            if out and abs(out[-1][1] - t) < 0.5 and out[-1][2] == types:
                out[-1] = (out[-1][0], t + length, types)
            else:
                out.append((t, t + length, types))
        t += length
    if convert:
        out = [(convert(a), convert(b), ty) for a, b, ty in out]
    return out


def _apply_ptz_info(cam: dict[str, Any], info: dict[str, Any]) -> None:
    """Take the PTZ fields from a Camera.List/GetInfo item, when it has them."""
    if "ptzCap" not in info:
        return
    # ptzCap is a bit mask of what the camera can do (0 = no PTZ)
    cap = int(info.get("ptzCap") or 0)
    cam["ptz_cap"] = cap
    cam["ptz"] = bool(cap) and info.get("enablePtzControl", True) is not False
    cam["preset_count"] = int(info.get("presetNum") or 0)


class SurveillanceStationApi:
    """Client for Surveillance Station via DSM."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        username: str,
        password: str,
        use_ssl: bool,
    ) -> None:
        scheme = "https" if use_ssl else "http"
        self._base = f"{scheme}://{host}:{port}/webapi"
        self._session = session
        self._username = username
        self._password = password
        self._sid: str | None = None
        self._apis: dict[str, dict[str, Any]] = {}
        self._login_lock = asyncio.Lock()
        self._find_cache: dict[tuple[int, int], tuple[float, list[dict[str, Any]]]] = {}
        self._clock_samples: deque[float] = deque(maxlen=CLOCK_SAMPLES)

    # ------------------------------------------------------------------ clock
    def _note_clock(self, resp: aiohttp.ClientResponse, sent_at: float) -> None:
        """Measure the NAS clock against ours from the Date header of a response.

        Surveillance Station stamps recordings with the NAS clock, while the timeline
        works with the Home Assistant clock. When the NAS clock drifts (for example
        because it cannot reach its NTP server), playback would show the wrong moment.
        """
        received_at = time.time()
        if received_at - sent_at > CLOCK_MAX_ROUNDTRIP:
            return
        header = resp.headers.get("Date")
        if not header:
            return
        try:
            nas_time = parsedate_to_datetime(header).timestamp()
        except (TypeError, ValueError, IndexError, OverflowError):
            return
        # The header is truncated to whole seconds: take the middle of that second,
        # and compare with the middle of the request.
        self._clock_samples.append(nas_time + 0.5 - (sent_at + received_at) / 2)

    @property
    def clock_offset_measured(self) -> float | None:
        """Measured NAS clock minus Home Assistant clock in seconds (None = unknown)."""
        if not self._clock_samples:
            return None
        return statistics.median(self._clock_samples)

    @property
    def clock_offset(self) -> float:
        """Offset that is applied to timestamps (0 when the clocks agree well enough)."""
        measured = self.clock_offset_measured
        if measured is None or abs(measured) < CLOCK_APPLY_THRESHOLD:
            return 0.0
        return float(round(measured))

    @property
    def clock_info(self) -> dict[str, Any]:
        """Clock comparison (for diagnostics)."""
        measured = self.clock_offset_measured
        return {
            "nas_minus_ha_seconds": None if measured is None else round(measured, 1),
            "applied_correction_seconds": self.clock_offset,
            "samples": len(self._clock_samples),
        }

    def to_nas_time(self, ts: float) -> float:
        """Home Assistant timestamp -> NAS clock."""
        return ts + self.clock_offset

    def from_nas_time(self, ts: float) -> float:
        """NAS timestamp -> Home Assistant clock (0 stays 0: unknown/still recording)."""
        return ts - self.clock_offset if ts else ts

    async def async_check_clock(self) -> float | None:
        """Light request (no login needed) to refresh the clock measurement."""
        await self._get_json(
            "query.cgi", {"api": API_INFO, "version": 1, "method": "query", "query": API_AUTH}, timeout=10
        )
        return self.clock_offset_measured

    # ------------------------------------------------------------------ base
    @property
    def api_info(self) -> dict[str, dict[str, Any]]:
        """Discovered APIs with versions (for diagnostics)."""
        return {k: v for k, v in self._apis.items() if "SurveillanceStation" in k or k == API_AUTH}

    async def _get_json(self, path: str, params: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
        url = f"{self._base}/{path}"
        sent_at = time.time()
        try:
            async with self._session.get(
                url, params=_clean(params), timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                _check_status(resp)
                self._note_clock(resp, sent_at)
                return await resp.json(content_type=None)
        except aiohttp.ClientError as err:
            raise _connection_error(err) from None
        except TimeoutError:
            raise CannotConnect("Connection to Surveillance Station timed out") from None

    async def _post_json(self, path: str, data: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
        """POST with a form body, so values such as the password stay out of the URL."""
        url = f"{self._base}/{path}"
        sent_at = time.time()
        try:
            async with self._session.post(
                url, data=_clean(data), timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                _check_status(resp)
                self._note_clock(resp, sent_at)
                return await resp.json(content_type=None)
        except aiohttp.ClientError as err:
            raise _connection_error(err) from None
        except TimeoutError:
            raise CannotConnect("Connection to Surveillance Station timed out") from None

    async def _discover(self) -> None:
        data = await self._get_json(
            "query.cgi", {"api": API_INFO, "version": 1, "method": "query", "query": "ALL"}
        )
        if not data.get("success"):
            raise SurveillanceStationError("SYNO.API.Info returned no result")
        self._apis = data.get("data", {})
        if API_CAMERA not in self._apis:
            raise SurveillanceStationError("Surveillance Station is not installed or not reachable")

    def has_api(self, name: str) -> bool:
        return name in self._apis

    def _api(self, name: str, preferred: int) -> tuple[str, int]:
        info = self._apis.get(name)
        if not info:
            raise SurveillanceStationError(f"API {name} is not available on this NAS")
        version = max(int(info.get("minVersion", 1)), min(preferred, int(info.get("maxVersion", preferred))))
        return info.get("path", "entry.cgi"), version

    async def login(self) -> None:
        """Log in and keep the sid."""
        if not self._apis:
            await self._discover()
        path, version = self._api(API_AUTH, 6)
        data = await self._post_json(
            path,
            {
                "api": API_AUTH,
                "version": version,
                "method": "login",
                "account": self._username,
                "passwd": self._password,
                "session": "SurveillanceStation",
                "format": "sid",
            },
        )
        if not data.get("success"):
            code = data.get("error", {}).get("code")
            if code in AUTH_ERRORS:
                raise AuthError(f"Login refused (code {code})")
            raise SurveillanceStationError(f"Login failed (code {code})")
        self._sid = data["data"]["sid"]
        _LOGGER.debug("Logged in to Surveillance Station")

    async def logout(self) -> None:
        if not self._sid or not self._apis:
            return
        try:
            path, version = self._api(API_AUTH, 6)
            await self._get_json(
                path,
                {"api": API_AUTH, "version": version, "method": "logout", "session": "SurveillanceStation", "_sid": self._sid},
                timeout=10,
            )
        except Exception:  # noqa: BLE001
            pass
        self._sid = None

    async def _ensure_login(self) -> str:
        if self._sid is None:
            async with self._login_lock:
                if self._sid is None:
                    await self.login()
        assert self._sid is not None
        return self._sid

    async def request(self, api: str, method: str, preferred: int, **params: Any) -> dict[str, Any]:
        """JSON request with automatic re-login."""
        for attempt in range(2):
            sid = await self._ensure_login()
            path, version = self._api(api, preferred)
            extra = {key: val for key, val in params.items() if key not in RESERVED_PARAMS}
            data = await self._get_json(
                path, {**extra, "api": api, "method": method, "version": version, "_sid": sid}
            )
            if data.get("success"):
                return data.get("data", {}) or {}
            code = data.get("error", {}).get("code")
            if code in SESSION_ERRORS and attempt == 0:
                self._sid = None
                continue
            raise SurveillanceStationError(f"{api}.{method} returned error code {code}")
        raise SurveillanceStationError(f"{api}.{method} failed")

    # --------------------------------------------------------------- cameras
    async def list_cameras(self) -> list[dict[str, Any]]:
        data = await self.request(API_CAMERA, "List", 9)
        cameras = []
        for cam in data.get("cameras", []):
            if cam.get("deleted"):
                continue
            cameras.append(
                {
                    "id": int(cam["id"]),
                    "name": cam.get("newName") or cam.get("name") or f"Camera {cam['id']}",
                    "vendor": cam.get("vendor"),
                    "model": cam.get("model"),
                    "enabled": cam.get("enabled", True),
                    "ptz": False,
                    "ptz_cap": 0,
                    "preset_count": 0,
                }
            )
            _apply_ptz_info(cameras[-1], cam)
        await self._load_ptz_info(cameras)
        return cameras

    async def _load_ptz_info(self, cameras: list[dict[str, Any]]) -> None:
        """Fill in the PTZ fields.

        Camera.List (v9) leaves the PTZ fields out; only Camera.GetInfo with ptz=true has them.
        """
        if not cameras:
            return
        try:
            data = await self.request(
                API_CAMERA,
                "GetInfo",
                8,
                cameraIds=",".join(str(cam["id"]) for cam in cameras),
                ptz="true",
            )
        except SurveillanceStationError as err:
            _LOGGER.debug("PTZ info not available: %s", err)
            return
        by_id = {cam["id"]: cam for cam in cameras}
        for info in data.get("cameras", []):
            try:
                cam = by_id.get(int(info.get("id")))
            except (TypeError, ValueError):
                continue
            if cam is not None:
                _apply_ptz_info(cam, info)

    async def snapshot(self, camera_id: int) -> bytes:
        """Current snapshot of a camera."""
        for attempt in range(2):
            sid = await self._ensure_login()
            path, version = self._api(API_CAMERA, 9)
            params = {"api": API_CAMERA, "method": "GetSnapshot", "version": version, "id": camera_id, "cameraId": camera_id, "_sid": sid}
            try:
                async with self._session.get(
                    f"{self._base}/{path}", params=_clean(params), timeout=aiohttp.ClientTimeout(total=20)
                ) as resp:
                    _check_status(resp)
                    if _is_json(resp):
                        data = await resp.json(content_type=None)
                        code = data.get("error", {}).get("code")
                        if code in SESSION_ERRORS and attempt == 0:
                            self._sid = None
                            continue
                        raise SurveillanceStationError(f"GetSnapshot returned error code {code}")
                    return await resp.read()
            except aiohttp.ClientError as err:
                raise _connection_error(err) from None
        raise SurveillanceStationError("GetSnapshot failed")

    # --------------------------------------------------------------- activity
    async def activity_intervals(
        self, camera_id: int, from_ts: float, to_ts: float, interval: int = 5
    ) -> list[tuple[float, float, list[str]]]:
        """Motion/detection periods of a camera, as Surveillance Station marks them on its timeline.

        This also covers continuous recordings, where motion is only a mark inside the
        recording. Times in and out are Home Assistant timestamps.
        """
        start = int(self.to_nas_time(from_ts))
        end = int(self.to_nas_time(to_ts))
        data = await self.request(
            API_RECORDING_PICKER,
            "EnumInterval",
            1,
            **{
                "from": start,
                "to": end,
                "content": f'[{{"dsId":0,"archId":0,"mountId":0,"camList":[{int(camera_id)}]}}]',
                "recording": "false",
                "blStartTimeAsc": "true",
                "blGetMetaMap": "true",
                "interval": interval,
                "blExcludeC2": "true",
            },
        )
        event_map: list[Any] = []
        for group in data.get("cameras", []):
            for cam in group if isinstance(group, list) else [group]:
                if int(cam.get("camera_id", -1)) == int(camera_id):
                    event_map = cam.get("event_map") or []
        return parse_event_map(event_map, start, interval, self.from_nas_time)

    # --------------------------------------------------------------- PTZ
    async def ptz_move(self, camera_id: int, direction: str, move_type: str = "Start", speed: int = 3) -> None:
        """Pan/tilt ("up", "down", "left", "right") or return to the home position ("home")."""
        if direction not in PTZ_DIRECTIONS:
            raise SurveillanceStationError(f"Unknown PTZ direction {direction}")
        params: dict[str, Any] = {"cameraId": camera_id, "direction": direction, "speed": speed}
        if direction != "home":
            params["moveType"] = move_type
        await self.request(API_PTZ, "Move", 3, **params)

    async def ptz_zoom(self, camera_id: int, control: str, move_type: str = "Start") -> None:
        """Optical zoom in or out."""
        if control not in PTZ_ZOOM:
            raise SurveillanceStationError(f"Unknown PTZ zoom control {control}")
        await self.request(API_PTZ, "Zoom", 3, cameraId=camera_id, control=control, moveType=move_type)

    async def ptz_presets(self, camera_id: int) -> list[dict[str, Any]]:
        """Presets of a camera as [{"id": .., "name": ..}]."""
        data = await self.request(API_PTZ, "ListPreset", 1, cameraId=camera_id)
        return [
            {"id": int(p["id"]), "name": str(p.get("name") or p["id"])}
            for p in data.get("presets", [])
            if "id" in p
        ]

    async def ptz_go_preset(self, camera_id: int, preset_id: int) -> None:
        await self.request(API_PTZ, "GoPreset", 1, cameraId=camera_id, presetId=preset_id)

    # --------------------------------------------------------------- recordings
    def _recording_api(self) -> str:
        return API_RECORDING if self.has_api(API_RECORDING) else API_EVENT_LEGACY

    async def list_recordings_raw(
        self, camera_id: int, from_ts: float, to_ts: float, limit: int = 100
    ) -> dict[str, Any]:
        """Raw recording list. Event.List returns start and stop time, Recording.List not always.

        from_ts/to_ts are Home Assistant timestamps; the times in the response are NAS times.
        """
        api = API_EVENT_LEGACY if self.has_api(API_EVENT_LEGACY) else API_RECORDING
        return await self.request(
            api,
            "List",
            5 if api == API_EVENT_LEGACY else 6,
            offset=0,
            limit=limit,
            cameraIds=str(camera_id),
            fromTime=int(self.to_nas_time(from_ts)),
            toTime=int(self.to_nas_time(to_ts)),
        )

    async def list_recordings(
        self, camera_id: int, from_ts: float, to_ts: float, limit: int = 100
    ) -> list[dict[str, Any]]:
        data = await self.list_recordings_raw(camera_id, from_ts, to_ts, limit)
        raw = data.get("recordings") or data.get("events") or []
        recs = [normalize_recording(r) for r in raw]
        # Recordings are stamped with the NAS clock; work with Home Assistant time from here.
        for rec in recs:
            rec["start"] = self.from_nas_time(rec["start"])
            rec["stop"] = self.from_nas_time(rec["stop"])
        # Some versions ignore the camera filter; filter here as well.
        return [r for r in recs if r["camera_id"] in (None, camera_id, str(camera_id))]

    async def find_recording(self, camera_id: int, ts: float) -> dict[str, Any] | None:
        """Find the recording that contains ts (the latest one starting before ts)."""
        key = (camera_id, int(ts // 600))
        cached = self._find_cache.get(key)
        if cached and time.monotonic() - cached[0] < 30:
            recs = cached[1]
        else:
            recs = await self.list_recordings(camera_id, ts - 7200, ts + 600, limit=50)
            if len(self._find_cache) > 200:
                self._find_cache.clear()
            self._find_cache[key] = (time.monotonic(), recs)
        best: dict[str, Any] | None = None
        for rec in recs:
            if rec["start"] <= ts + 2 and (rec["stop"] == 0 or rec["stop"] >= ts - 2):
                if best is None or rec["start"] > best["start"]:
                    best = rec
        return best

    def _download_params(self, rec: dict[str, Any], offset_ms: int, play_ms: int, sid: str) -> tuple[str, dict[str, Any]]:
        api = self._recording_api()
        path, version = self._api(api, 6)
        params = {
            "api": api,
            "method": "Download",
            "version": version,
            "id": rec["id"],
            "mountId": rec.get("mount_id"),
            "offsetTimeMs": max(0, int(offset_ms)),
            "playTimeMs": max(1000, int(play_ms)),
            "_sid": sid,
        }
        return path, params

    async def recording_url(self, rec: dict[str, Any], offset_ms: int, play_ms: int) -> str:
        """Direct URL (with sid) for ffmpeg."""
        sid = await self._ensure_login()
        path, params = self._download_params(rec, offset_ms, play_ms, sid)
        return f"{self._base}/{path}?{urlencode(_clean(params))}"

    async def download_recording(
        self, rec: dict[str, Any], offset_ms: int, play_ms: int, dest: Path
    ) -> None:
        """Download (part of) a recording as mp4 to dest."""
        loop = asyncio.get_running_loop()
        for attempt in range(2):
            sid = await self._ensure_login()
            path, params = self._download_params(rec, offset_ms, play_ms, sid)
            tmp = dest.with_suffix(".part")
            try:
                async with self._session.get(
                    f"{self._base}/{path}", params=_clean(params), timeout=aiohttp.ClientTimeout(total=300)
                ) as resp:
                    _check_status(resp)
                    if _is_json(resp):
                        data = await resp.json(content_type=None)
                        code = data.get("error", {}).get("code")
                        if code in SESSION_ERRORS and attempt == 0:
                            self._sid = None
                            continue
                        raise SurveillanceStationError(f"Download returned error code {code}")
                    await loop.run_in_executor(None, lambda: dest.parent.mkdir(parents=True, exist_ok=True))
                    handle = await loop.run_in_executor(None, open, tmp, "wb")
                    size = 0
                    try:
                        async for chunk in resp.content.iter_chunked(256 * 1024):
                            size += len(chunk)
                            await loop.run_in_executor(None, handle.write, chunk)
                    finally:
                        await loop.run_in_executor(None, handle.close)
            except aiohttp.ClientError as err:
                await loop.run_in_executor(None, _silent_unlink, tmp)
                raise _connection_error(err) from None
            if size < 1024:
                await loop.run_in_executor(None, _silent_unlink, tmp)
                raise SurveillanceStationError("Empty clip received (recording not available yet?)")
            await loop.run_in_executor(None, os.replace, tmp, dest)
            return
        raise SurveillanceStationError("Download failed")


def _clean(params: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, val in params.items():
        if val is None:
            continue
        if isinstance(val, bool):
            out[key] = "true" if val else "false"
        else:
            out[key] = str(val)
    return out


def _is_json(resp: aiohttp.ClientResponse) -> bool:
    ctype = resp.headers.get("Content-Type", "").lower()
    return "json" in ctype or ctype.startswith("text/")


def _silent_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass
