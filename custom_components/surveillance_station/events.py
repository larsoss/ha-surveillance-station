"""Events, thumbnails and clips."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import logging
import os
import re
from pathlib import Path
import tempfile
import time
from typing import Any

from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import SurveillanceStationApi, SurveillanceStationError, redact_sid
from .const import (
    CLIP_CACHE_MAX_AGE,
    CLIP_CACHE_MAX_FILES,
    CONF_CAMERAS,
    CONF_POST_ROLL,
    CONF_PRE_ROLL,
    CONF_SS_EVENTS,
    CONF_TRIGGERS,
    DEFAULT_SS_EVENTS,
    DEFAULT_POST_ROLL,
    DEFAULT_PRE_ROLL,
    DOMAIN,
    EVENT_NAME,
    KEEP_DAYS,
    MAX_CLIP_SECONDS,
    MAX_EVENT_SECONDS,
    MAX_EVENTS_PER_CAMERA,
    MERGE_GAP,
    SIGNAL_UPDATED,
    SS_BACKFILL_SECONDS,
    SS_POLL_OVERLAP,
    SS_POLL_SECONDS,
    SS_SETTLE_SECONDS,
    URL_BASE,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1


class ClipNotAvailable(Exception):
    """No clip available (yet) for this event."""


@dataclass
class SSEvent:
    """A single camera event."""

    id: str
    camera_id: int
    start: float
    end: float | None = None
    types: list[str] = field(default_factory=list)
    source: str = "ha"  # "ha" = HA sensors, "ss" = Surveillance Station recording
    rec_id: Any = None
    thumb: bool = False

    @property
    def active(self) -> bool:
        return self.end is None

    @property
    def duration(self) -> int | None:
        if self.end is None:
            return None
        return max(0, round(self.end - self.start))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SSEvent:
        return cls(
            id=data["id"],
            camera_id=int(data["camera_id"]),
            start=float(data["start"]),
            end=None if data.get("end") is None else float(data["end"]),
            types=list(data.get("types", [])),
            source=data.get("source", "ha"),
            rec_id=data.get("rec_id"),
            thumb=bool(data.get("thumb", False)),
        )


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).isoformat()


class ThumbStore:
    """Small JPEG thumbnails per event in /config/surveillance_station/thumbs."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._dir = Path(hass.config.path(DOMAIN, "thumbs"))

    def path(self, event: SSEvent) -> Path:
        return self._dir / f"{self._entry_id}_{event.id}.jpg"

    async def async_save(self, event: SSEvent, data: bytes) -> None:
        path = self.path(event)

        def _write() -> None:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)

        await self._hass.async_add_executor_job(_write)

    async def async_read(self, event: SSEvent) -> bytes | None:
        path = self.path(event)

        def _read() -> bytes | None:
            try:
                return path.read_bytes()
            except OSError:
                return None

        return await self._hass.async_add_executor_job(_read)

    async def async_prune(self, keep_ids: set[str]) -> None:
        prefix = f"{self._entry_id}_"

        def _prune() -> None:
            if not self._dir.exists():
                return
            for file in self._dir.glob(f"{prefix}*.jpg"):
                if file.stem[len(prefix):] not in keep_ids:
                    try:
                        file.unlink()
                    except OSError:
                        pass

        await self._hass.async_add_executor_job(_prune)


class ClipCache:
    """Temporary clip cache in /tmp: needed for seeking/Range requests (iOS), not an archive."""

    def __init__(self, hass: HomeAssistant, api: SurveillanceStationApi, entry_id: str) -> None:
        self._hass = hass
        self._api = api
        self._dir = Path(tempfile.gettempdir()) / DOMAIN / entry_id
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def async_get(
        self, camera_id: int, start: float, end: float, final: bool, repair: bool = False
    ) -> Path:
        """A piece of recording as mp4.

        With repair, the piece is fetched again (not from the cache) and passed through
        ffmpeg: for a piece the browser could not play, for example because the camera's
        stream has broken timestamps or an audio track the browser doesn't support.
        """
        key = f"{camera_id}_{int(start)}_{int(end)}.mp4"
        path = self._dir / key
        if repair:
            return await self._async_get_repaired(camera_id, start, end, path, final)
        async with self._locks[key]:
            if final and await self._hass.async_add_executor_job(_touch_if_exists, path):
                return path
            await self._async_fetch(camera_id, start, end, path)
        return path

    async def _async_get_repaired(
        self, camera_id: int, start: float, end: float, path: Path, final: bool
    ) -> Path:
        fixed = path.with_name(path.stem + ".fixed.mp4")
        async with self._locks[fixed.name]:
            if final and await self._hass.async_add_executor_job(_touch_if_exists, fixed):
                return fixed
            async with self._locks[path.name]:
                # the cached copy is the one the browser could not play: fetch it again
                await self._async_fetch(camera_id, start, end, path)
            if await _ffmpeg_repair(self._hass, path, fixed, camera_id):
                return fixed
        return path

    async def _async_fetch(self, camera_id: int, start: float, end: float, path: Path) -> None:
        await self.async_prune()
        rec = await self._api.find_recording(camera_id, start)
        if rec is None:
            _LOGGER.debug(
                "Camera %s: no recording found that contains %s",
                camera_id,
                dt_util.utc_from_timestamp(start).isoformat(),
            )
            raise ClipNotAvailable("No recording found around this time")
        offset_ms = int(max(0.0, start - rec["start"]) * 1000)
        play_ms = int(max(1.0, end - start) * 1000)
        _LOGGER.debug(
            "Camera %s: recording %s starts %s (stops %s), playing from offset %d ms for %d ms",
            camera_id,
            rec["id"],
            dt_util.utc_from_timestamp(rec["start"]).isoformat(),
            dt_util.utc_from_timestamp(rec["stop"]).isoformat() if rec["stop"] else "still recording",
            offset_ms,
            play_ms,
        )
        try:
            await self._api.download_recording(rec, offset_ms, play_ms, path)
        except SurveillanceStationError as err:
            _LOGGER.warning(
                "Camera %s: fetching recording %s from offset %d ms failed: %s",
                camera_id,
                rec["id"],
                offset_ms,
                err,
            )
            raise ClipNotAvailable(str(err)) from err

    async def async_prune(self) -> None:
        def _prune() -> None:
            if not self._dir.exists():
                return
            files = sorted(self._dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            now = time.time()
            for idx, file in enumerate(files):
                if idx >= CLIP_CACHE_MAX_FILES or now - file.stat().st_mtime > CLIP_CACHE_MAX_AGE:
                    try:
                        file.unlink()
                    except OSError:
                        pass
            for part in self._dir.glob("*.part"):
                if now - part.stat().st_mtime > 600:
                    try:
                        part.unlink()
                    except OSError:
                        pass

        await self._hass.async_add_executor_job(_prune)

    async def async_clear(self) -> None:
        def _clear() -> None:
            if not self._dir.exists():
                return
            for file in self._dir.iterdir():
                try:
                    file.unlink()
                except OSError:
                    pass

        await self._hass.async_add_executor_job(_clear)


def _touch_if_exists(path: Path) -> bool:
    if path.exists():
        os.utime(path, None)
        return True
    return False


class EventManager:
    """Keeps track of the events per camera."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: SurveillanceStationApi,
        cameras: dict[int, dict[str, Any]],
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.api = api
        self.cameras = cameras
        self.events: dict[int, list[SSEvent]] = {cid: [] for cid in cameras}
        self.thumbs = ThumbStore(hass, entry.entry_id)
        self.clips = ClipCache(hass, api, entry.entry_id)
        self._active: dict[int, SSEvent | None] = {cid: None for cid in cameras}
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._unsubs: list[Any] = []
        self._pending_end: dict[int, Any] = {}
        self._ss_checked: dict[int, float] = {}
        # False while the NAS can't be reached: the entities are unavailable then
        self.available = True

    @callback
    def async_set_available(self, available: bool, reason: str | None = None) -> None:
        """Note whether the NAS can be reached; log only the change."""
        if available == self.available:
            return
        self.available = available
        if available:
            _LOGGER.info("Surveillance Station on %s can be reached again", self.entry.title)
        else:
            _LOGGER.info("Surveillance Station on %s can't be reached: %s", self.entry.title, reason)
        for cid in self.cameras:
            async_dispatcher_send(self.hass, SIGNAL_UPDATED.format(self.entry.entry_id), cid)

    # ------------------------------------------------------------ options
    def camera_options(self, camera_id: int) -> dict[str, Any]:
        cams = self.entry.options.get(CONF_CAMERAS, {})
        return cams.get(str(camera_id), {})

    def pre_roll(self, camera_id: int) -> int:
        return int(self.camera_options(camera_id).get(CONF_PRE_ROLL, DEFAULT_PRE_ROLL))

    def post_roll(self, camera_id: int) -> int:
        return int(self.camera_options(camera_id).get(CONF_POST_ROLL, DEFAULT_POST_ROLL))

    # ------------------------------------------------------------ lifecycle
    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        for cid_str, items in stored.get("events", {}).items():
            cid = int(cid_str)
            if cid not in self.events:
                continue
            evs = []
            for item in items:
                try:
                    ev = SSEvent.from_dict(item)
                except (KeyError, TypeError, ValueError):
                    continue
                if ev.end is None:  # left open by a restart
                    ev.end = ev.start + 10
                if ev.source == "ss" and ev.types == ["Recording"]:
                    # Before 0.4.1, whole 30-minute continuous recordings ended up here as
                    # events. They are replaced by the motion periods of Surveillance Station.
                    continue
                evs.append(ev)
            evs.sort(key=lambda e: e.start, reverse=True)
            self.events[cid] = evs
        await self._async_prune()

        for cid in self.cameras:
            triggers = self.camera_options(cid).get(CONF_TRIGGERS, [])
            if triggers:
                self._unsubs.append(
                    async_track_state_change_event(
                        self.hass, triggers, self._make_listener(cid, list(triggers))
                    )
                )

        self._unsubs.append(
            async_track_time_interval(self.hass, self._async_watchdog, timedelta(seconds=60))
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._async_daily, timedelta(hours=6))
        )
        if any(self.ss_events_enabled(cid) for cid in self.cameras):
            self._unsubs.append(
                async_track_time_interval(
                    self.hass, self._async_poll_ss, timedelta(seconds=SS_POLL_SECONDS)
                )
            )
            self.entry.async_create_background_task(
                self.hass, self._async_poll_ss(), f"{DOMAIN}_initial_poll"
            )

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        for cancel in self._pending_end.values():
            cancel()
        self._pending_end.clear()
        for cid, act in self._active.items():
            if act is not None:
                act.end = dt_util.utcnow().timestamp()
                self._active[cid] = None
        await self._store.async_save(self._data_to_save())
        await self.clips.async_clear()

    # ------------------------------------------------------------ queries
    def latest(self, camera_id: int) -> SSEvent | None:
        evs = self.events.get(camera_id) or []
        return evs[0] if evs else None

    def get(self, camera_id: int, event_id: str) -> SSEvent | None:
        for ev in self.events.get(camera_id, []):
            if ev.id == event_id:
                return ev
        return None

    def clip_window(self, event: SSEvent) -> tuple[float, float, bool]:
        """(start, end, final) of the clip."""
        now = dt_util.utcnow().timestamp()
        if event.source == "ss":
            start = event.start
            end = event.end or now
        else:
            start = event.start - self.pre_roll(event.camera_id)
            end = (event.end or now) + self.post_roll(event.camera_id)
        end = min(end, start + MAX_CLIP_SECONDS, now - 1)
        final = event.end is not None and end < now - 5
        return start, max(end, start + 1), final

    def event_attributes(self, event: SSEvent) -> dict[str, Any]:
        base = f"{URL_BASE}/{{}}/{self.entry.entry_id}/{event.camera_id}/{event.id}"
        return {
            "id": event.id,
            "start": _iso(event.start),
            "end": _iso(event.end),
            "duration": event.duration,
            "types": event.types,
            "source": event.source,
            "active": event.active,
            "thumb": event.thumb,
            "clip": base.format("clip") + ".mp4",
            "thumbnail": base.format("thumb") + ".jpg",
        }

    # ------------------------------------------------------------ HA triggers
    def _make_listener(self, camera_id: int, triggers: list[str]):
        @callback
        def _listener(event: Event[EventStateChangedData]) -> None:
            new: State | None = event.data["new_state"]
            old: State | None = event.data["old_state"]
            if new is None or old is None:
                return
            if new.state == STATE_ON and old.state == STATE_OFF:
                self._on_trigger(camera_id, new)
            elif old.state == STATE_ON and new.state != STATE_ON:
                if not any(self.hass.states.is_state(t, STATE_ON) for t in triggers):
                    self._finish(camera_id)

        return _listener

    def _label(self, camera_id: int, state: State) -> str:
        name = state.name or state.entity_id
        cam_name = self.cameras[camera_id]["name"]
        if name.lower().startswith(cam_name.lower()):
            name = name[len(cam_name):].strip(" -·:") or name
        return name[:1].upper() + name[1:]

    @callback
    def _on_trigger(self, camera_id: int, state: State) -> None:
        now = dt_util.utcnow().timestamp()
        act = self._active.get(camera_id)
        if act is None:
            last = self.latest(camera_id)
            if last and last.source == "ha" and last.end and now - last.end <= MERGE_GAP:
                last.end = None
                act = last
            else:
                act = SSEvent(id=f"{camera_id}_{int(now)}", camera_id=camera_id, start=now)
                self.events[camera_id].insert(0, act)
                del self.events[camera_id][MAX_EVENTS_PER_CAMERA:]
                self.entry.async_create_background_task(
                    self.hass, self._async_capture_thumb(act), f"{DOMAIN}_thumb_{act.id}"
                )
                self._fire(act, "start")
            self._active[camera_id] = act
        label = self._label(camera_id, state)
        if label not in act.types:
            act.types.append(label)
        self._changed(camera_id)

    @callback
    def _finish(self, camera_id: int) -> None:
        act = self._active.get(camera_id)
        if act is None:
            return
        act.end = dt_util.utcnow().timestamp()
        self._active[camera_id] = None
        self._changed(camera_id)

        @callback
        def _fire_end(_now: datetime) -> None:
            self._pending_end.pop(camera_id, None)
            # only if the event was not reopened
            if act.end is not None and self._active.get(camera_id) is not act:
                self._fire(act, "end")

        if (previous := self._pending_end.pop(camera_id, None)) is not None:
            previous()
        self._pending_end[camera_id] = async_call_later(self.hass, MERGE_GAP + 1, _fire_end)

    async def _async_capture_thumb(self, event: SSEvent) -> None:
        try:
            data = await self.api.snapshot(event.camera_id)
        except (SurveillanceStationError, OSError, asyncio.TimeoutError) as err:
            _LOGGER.debug("Snapshot for %s failed: %s", event.id, err)
            return
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Snapshot for %s failed: %s", event.id, err)
            return
        if not data:
            return
        await self.thumbs.async_save(event, data)
        event.thumb = True
        self._changed(event.camera_id)

    async def async_thumbnail(self, event: SSEvent) -> bytes | None:
        """Thumbnail; without a stored one, grab a frame from the recording with ffmpeg."""
        data = await self.thumbs.async_read(event)
        if data:
            return data
        if event.active:
            return None
        # Fetch a short piece first and let ffmpeg read the file: Surveillance Station
        # puts the moov box at the end of a download and ignores Range requests, so
        # ffmpeg can't seek in the download URL itself (#9).
        try:
            path = await self.clips.async_get(event.camera_id, event.start + 1, event.start + 4, True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Recording for thumbnail %s not available: %s", event.id, err)
            return None
        data = await _ffmpeg_frame(self.hass, str(path))
        if data:
            await self.thumbs.async_save(event, data)
            event.thumb = True
            self._changed(event.camera_id)
        return data

    # ------------------------------------------------------------ SS recordings
    async def _async_poll_ss(self, _now: datetime | None = None) -> None:
        """Import motion/detection periods that Surveillance Station marks on its timeline.

        Works for continuous recordings as well, where motion is only a mark inside the
        recording, like the markers in DS cam.
        """
        now = dt_util.utcnow().timestamp()
        for cid in self.cameras:
            if not self.ss_events_enabled(cid):
                continue
            since = self._ss_checked.get(cid, now - SS_BACKFILL_SECONDS)
            try:
                periods = await self.api.activity_intervals(cid, since - SS_POLL_OVERLAP, now)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Fetching motion periods for camera %s failed: %s", cid, err)
                continue
            # merge periods that are close together into one event
            merged: list[list[Any]] = []
            for start, end, types in periods:
                if merged and start - merged[-1][1] <= MERGE_GAP:
                    merged[-1][1] = max(merged[-1][1], end)
                    merged[-1][2] = sorted(set(merged[-1][2]) | set(types))
                else:
                    merged.append([start, end, list(types)])
            checked = now
            known = {ev.id for ev in self.events[cid]}
            others = [ev for ev in self.events[cid] if ev.source != "ss"]
            added = False
            for start, end, types in merged:
                if end >= now - SS_SETTLE_SECONDS:
                    # still going: pick it up complete in a later poll
                    checked = min(checked, start)
                    continue
                ev_id = f"{cid}_ss{int(start)}"
                if ev_id in known or any(ev.id.startswith(f"{cid}_ss") and abs(ev.start - start) < 6 for ev in self.events[cid]):
                    continue
                # a Home Assistant trigger already covers this moment
                if any(ev.start - MERGE_GAP <= end and (ev.end or now) + MERGE_GAP >= start for ev in others):
                    continue
                self.events[cid].append(
                    SSEvent(id=ev_id, camera_id=cid, start=start, end=end, types=types, source="ss")
                )
                added = True
            self._ss_checked[cid] = checked
            if added:
                self.events[cid].sort(key=lambda e: e.start, reverse=True)
                del self.events[cid][MAX_EVENTS_PER_CAMERA:]
                self._changed(cid)

    def ss_events_enabled(self, camera_id: int) -> bool:
        """Surveillance Station motion events: on unless switched off for the camera."""
        return bool(self.camera_options(camera_id).get(CONF_SS_EVENTS, DEFAULT_SS_EVENTS))

    # ------------------------------------------------------------ maintenance
    async def _async_watchdog(self, _now: datetime) -> None:
        now = dt_util.utcnow().timestamp()
        for cid, act in list(self._active.items()):
            if act is not None and now - act.start > MAX_EVENT_SECONDS:
                self._finish(cid)
        await self.clips.async_prune()

    async def _async_daily(self, _now: datetime) -> None:
        await self._async_prune()
        for cid in self.cameras:
            self._changed(cid)

    async def _async_prune(self) -> None:
        cutoff = dt_util.utcnow().timestamp() - KEEP_DAYS * 86400
        keep: set[str] = set()
        for cid, evs in self.events.items():
            self.events[cid] = [e for e in evs if e.start >= cutoff][:MAX_EVENTS_PER_CAMERA]
            keep.update(e.id for e in self.events[cid])
        await self.thumbs.async_prune(keep)

    # ------------------------------------------------------------ helpers
    def _fire(self, event: SSEvent, phase: str) -> None:
        self.hass.bus.async_fire(
            EVENT_NAME,
            {
                "phase": phase,
                "camera_id": event.camera_id,
                "camera": self.cameras[event.camera_id]["name"],
                "event_id": event.id,
                "start": _iso(event.start),
                "end": _iso(event.end),
                "types": event.types,
                **{k: v for k, v in self.event_attributes(event).items() if k in ("clip", "thumbnail")},
            },
        )

    @callback
    def _changed(self, camera_id: int) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATED.format(self.entry.entry_id), camera_id)
        self._store.async_delay_save(self._data_to_save, 5)

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "events": {
                str(cid): [e.to_dict() for e in evs] for cid, evs in self.events.items()
            }
        }


# what ffmpeg says about a piece that is worth logging (stream info and problems)
_FFMPEG_NOTE_WORDS = ("Stream #", "Duration:", "DTS", "PTS", "dts", "pts", "Invalid", "invalid", "corrupt", "error", "Error", "missing", "non-monoton", "discontinuity")


async def _ffmpeg_video_codec(binary: str, src: Path) -> str | None:
    """The codec of the first video stream, as ffmpeg names it (h264, hevc, ...)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            binary, "-hide_banner", "-nostdin", "-i", str(src),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=20)
    except (OSError, asyncio.TimeoutError):
        return None
    match = re.search(r"Stream #\S+.*?: Video: (\w+)", stderr.decode(errors="ignore"))
    return match.group(1) if match else None


async def _ffmpeg_repair(hass: HomeAssistant, src: Path, dest: Path, camera_id: int) -> bool:
    """Remux a piece: new timestamps, video copied, audio to AAC (or left out). True when it worked."""
    binary = get_ffmpeg_manager(hass).binary
    tmp = dest.with_suffix(".part")
    base = [binary, "-hide_banner", "-nostdin", "-y", "-fflags", "+genpts+discardcorrupt", "-i", str(src)]
    tail = ["-movflags", "+faststart", "-avoid_negative_ts", "make_zero", "-f", "mp4", str(tmp)]
    video = ["-map", "0:v:0", "-c:v", "copy"]
    codec = await _ffmpeg_video_codec(binary, src)
    if codec == "hevc":
        # Safari, iOS and the Companion app on iOS only play HEVC in mp4 with the
        # hvc1 sample entry; cameras and Surveillance Station often deliver hev1.
        video += ["-tag:v", "hvc1"]
    attempts = (
        ("with audio as AAC", [*video, "-map", "0:a:0?", "-c:a", "aac", "-b:a", "64k"]),
        ("without audio", [*video, "-an"]),
    )
    notes = ""
    for label, args in attempts:
        try:
            proc = await asyncio.create_subprocess_exec(
                *base, *args, *tail, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
            )
        except OSError as err:
            _LOGGER.warning("Camera %s: starting ffmpeg to repair a piece failed: %s", camera_id, err)
            return False
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            _LOGGER.warning("Camera %s: repairing a piece with ffmpeg took too long", camera_id)
            return False
        lines = [ln.strip() for ln in stderr.decode(errors="ignore").splitlines()]
        found = [ln for ln in lines if any(w in ln for w in _FFMPEG_NOTE_WORDS)]
        notes = " | ".join(dict.fromkeys(found))[:1500]
        size = await hass.async_add_executor_job(lambda: tmp.stat().st_size if tmp.exists() else 0)
        if proc.returncode == 0 and size > 1024:
            await hass.async_add_executor_job(os.replace, tmp, dest)
            _LOGGER.info(
                "Camera %s: a piece the browser could not play was repaired with ffmpeg (%s%s)",
                camera_id,
                label,
                ", HEVC tagged hvc1" if codec == "hevc" else "",
            )
            _LOGGER.debug("Camera %s: ffmpeg about %s: %s", camera_id, src.name, notes or "no remarks")
            return True
        await hass.async_add_executor_job(_silent_remove, tmp)
    _LOGGER.warning("Camera %s: ffmpeg could not repair the piece %s: %s", camera_id, src.name, notes or "no output")
    return False


def _silent_remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


async def _ffmpeg_frame(hass: HomeAssistant, url: str) -> bytes | None:
    """Grab a single frame from a video file or URL."""
    binary = get_ffmpeg_manager(hass).binary
    try:
        proc = await asyncio.create_subprocess_exec(
            binary,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            url,
            "-frames:v",
            "1",
            "-vf",
            "scale=960:-2",
            "-f",
            "image2",
            "-c:v",
            "mjpeg",
            "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as err:
        _LOGGER.debug("Starting ffmpeg failed: %s", err)
        return None
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=25)
    except asyncio.TimeoutError as err:
        proc.kill()
        await proc.wait()
        _LOGGER.debug("ffmpeg frame failed: %s", err)
        return None
    if proc.returncode != 0 or not stdout:
        _LOGGER.debug("ffmpeg frame failed: %s", redact_sid(stderr.decode(errors="ignore"))[-300:])
        return None
    return stdout
