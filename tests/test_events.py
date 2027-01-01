"""Event manager, caches and ffmpeg helpers: the less common paths."""

from __future__ import annotations

import asyncio
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.surveillance_station import events as ev_mod
from custom_components.surveillance_station.api import CannotConnect, SurveillanceStationError
from custom_components.surveillance_station.events import ClipCache, SSEvent, ThumbStore

from .test_flow import DATA, nas  # noqa: F401  (fixture)
from .test_silver import loaded  # noqa: F401  (fixture)

REC = {"id": 5, "start": 1_000_000.0, "stop": 1_001_800.0, "mount_id": None}


class StubApi:
    def __init__(self) -> None:
        self.downloads = 0

    async def find_recording(self, camera_id, ts):
        return dict(REC)

    async def download_recording(self, rec, offset_ms, play_ms, dest):
        self.downloads += 1
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x" * 2048)


async def test_clip_cache_reuse_and_prune(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    api = StubApi()
    cache = ClipCache(hass, api, "entry_cache")
    first = await cache.async_get(1, REC["start"] + 10, REC["start"] + 70, True)
    again = await cache.async_get(1, REC["start"] + 10, REC["start"] + 70, True)
    assert first == again and api.downloads == 1
    # a repaired copy that exists is reused
    fixed = first.with_name(first.stem + ".fixed.mp4")
    fixed.write_bytes(b"y" * 2048)
    assert await cache.async_get(1, REC["start"] + 10, REC["start"] + 70, True, repair=True) == fixed
    # old files and old .part files go
    old = cache._dir / "old.mp4"
    old.write_bytes(b"z")
    part = cache._dir / "old.part"
    part.write_bytes(b"z")
    past = time.time() - 10 * 86400
    os.utime(old, (past, past))
    os.utime(part, (past, past))
    await cache.async_prune()
    assert not old.exists() and not part.exists() and first.exists()
    with patch.object(ev_mod, "CLIP_CACHE_MAX_FILES", 1):
        await cache.async_prune()
    assert len(list(cache._dir.glob("*.mp4"))) == 1
    await cache.async_clear()
    await cache.async_clear()  # empty folder
    await ClipCache(hass, api, "entry_none").async_prune()  # folder doesn't exist


async def test_thumb_store(hass: HomeAssistant, tmp_path) -> None:
    hass.config.config_dir = str(tmp_path)
    store = ThumbStore(hass, "entry_thumbs")
    keep = SSEvent(id="1_a", camera_id=1, start=1.0)
    drop = SSEvent(id="1_b", camera_id=1, start=2.0)
    assert await store.async_read(keep) is None
    await store.async_save(keep, b"A")
    await store.async_save(drop, b"B")
    await store.async_prune({"1_a"})
    assert await store.async_read(keep) == b"A"
    assert await store.async_read(drop) is None
    await ThumbStore(hass, "entry_missing").async_prune(set())


async def test_stored_events_and_stop(hass: HomeAssistant, loaded) -> None:  # noqa: F811
    manager = loaded.runtime_data.manager
    now = time.time()
    stored = {
        "events": {
            "3": [
                {"id": "3_open", "camera_id": 3, "start": now - 100, "end": None, "types": ["Persoon"]},
                {"id": "3_old", "camera_id": 3, "start": now - 3600, "end": now - 3500, "types": ["Recording"], "source": "ss"},
                {"broken": True},
            ],
            "99": [{"id": "99_x", "camera_id": 99, "start": now}],
        }
    }
    with patch.object(manager._store, "async_load", AsyncMock(return_value=stored)):
        manager.events[3] = []
        await manager.async_start()
    ids = [e.id for e in manager.events[3]]
    assert "3_open" in ids and "3_old" not in ids
    opened = manager.get(3, "3_open")
    assert opened.end == pytest.approx(opened.start + 10)
    assert manager.get(3, "nope") is None
    # an active event is closed on stop
    manager._active[3] = SSEvent(id="3_live", camera_id=3, start=now - 5)
    act = manager._active[3]
    await manager.async_stop()
    assert act.end is not None and manager._active[3] is None


async def test_finish_and_watchdog(hass: HomeAssistant, loaded) -> None:  # noqa: F811
    manager = loaded.runtime_data.manager
    manager._finish(3)  # nothing active: nothing happens
    now = dt_util.utcnow().timestamp()
    manager._active[3] = SSEvent(id="3_w", camera_id=3, start=now - 10 * 3600)
    manager.events[3].insert(0, manager._active[3])
    await manager._async_watchdog(None)
    assert manager._active[3] is None
    # a second finish replaces the pending end
    manager._active[3] = SSEvent(id="3_v", camera_id=3, start=now - 5)
    manager._finish(3)
    manager._active[3] = SSEvent(id="3_u", camera_id=3, start=now - 2)
    manager._finish(3)
    assert 3 in manager._pending_end
    await manager._async_daily(None)


async def test_capture_thumb_errors(hass: HomeAssistant, loaded) -> None:  # noqa: F811
    manager = loaded.runtime_data.manager
    event = SSEvent(id="3_t", camera_id=3, start=time.time() - 60, end=time.time() - 50)
    for side_effect in (CannotConnect("down"), RuntimeError("odd")):
        with patch.object(manager.api, "snapshot", AsyncMock(side_effect=side_effect)):
            await manager._async_capture_thumb(event)
    with patch.object(manager.api, "snapshot", AsyncMock(return_value=b"")):
        await manager._async_capture_thumb(event)
    assert event.thumb is False


async def test_thumbnail_from_recording(hass: HomeAssistant, loaded, tmp_path) -> None:  # noqa: F811
    manager = loaded.runtime_data.manager
    now = time.time()
    active = SSEvent(id="3_a", camera_id=3, start=now - 5)
    assert await manager.async_thumbnail(active) is None
    done = SSEvent(id="3_d", camera_id=3, start=now - 600, end=now - 590)
    with patch.object(manager.api, "find_recording", AsyncMock(return_value=None)):
        assert await manager.async_thumbnail(done) is None
    with patch.object(manager.api, "find_recording", AsyncMock(side_effect=CannotConnect("down"))):
        assert await manager.async_thumbnail(done) is None
    # the frame comes from a downloaded piece, not from the download URL (#9)
    piece = tmp_path / "piece.mp4"
    piece.write_bytes(b"x" * 2048)
    frame = AsyncMock(return_value=b"\xff\xd8JPEG")
    with patch.object(manager.clips, "async_get", AsyncMock(return_value=piece)) as get, \
         patch.object(ev_mod, "_ffmpeg_frame", frame):
        assert await manager.async_thumbnail(done) == b"\xff\xd8JPEG"
    assert get.call_args.args == (3, done.start + 1, done.start + 4, True)
    assert frame.call_args.args[1] == str(piece)
    assert done.thumb is True


async def test_poll_ss_error_is_skipped(hass: HomeAssistant, loaded) -> None:  # noqa: F811
    manager = loaded.runtime_data.manager
    with patch.object(manager, "ss_events_enabled", return_value=True), \
         patch.object(manager.api, "activity_intervals", AsyncMock(side_effect=SurveillanceStationError("x"))):
        await manager._async_poll_ss()
    assert 3 not in manager._ss_checked


# ------------------------------------------------------------ ffmpeg helpers
class FakeProc:
    def __init__(self, returncode=0, stderr=b"", hang=False):
        self.returncode = returncode
        self._stderr = stderr
        self._hang = hang
        self.killed = False

    async def communicate(self):
        if self._hang:
            await asyncio.sleep(3600)
        return b"\xff\xd8FRAME", self._stderr

    def kill(self):
        self.killed = True

    async def wait(self):
        return self.returncode


async def _timeout(coro, timeout):
    coro.close()
    raise TimeoutError


def _mgr():
    return SimpleNamespace(binary="ffmpeg")


async def test_ffmpeg_helper_failures(hass: HomeAssistant, tmp_path) -> None:
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x" * 2000)
    dest = tmp_path / "out.mp4"
    with patch.object(ev_mod, "get_ffmpeg_manager", return_value=_mgr()):
        # ffmpeg can't be started
        with patch("asyncio.create_subprocess_exec", AsyncMock(side_effect=OSError("missing"))):
            assert await ev_mod._ffmpeg_video_codec("ffmpeg", src) is None
            assert await ev_mod._ffmpeg_repair(hass, src, dest, 1) is False
            assert await ev_mod._ffmpeg_frame(hass, "http://x") is None
        # ffmpeg hangs
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=FakeProc(hang=True))), \
             patch.object(ev_mod.asyncio, "wait_for", side_effect=_timeout):
            assert await ev_mod._ffmpeg_repair(hass, src, dest, 1) is False
            assert await ev_mod._ffmpeg_frame(hass, "http://x") is None
        # ffmpeg runs but fails, and a frame grab that works
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=FakeProc(returncode=1, stderr=b"Invalid data"))):
            assert await ev_mod._ffmpeg_repair(hass, src, dest, 1) is False
            assert await ev_mod._ffmpeg_frame(hass, "http://x") is None
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=FakeProc())):
            assert await ev_mod._ffmpeg_frame(hass, "http://x") == b"\xff\xd8FRAME"
    assert not dest.exists()


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="ffmpeg not installed")
async def test_frame_from_a_downloaded_piece(hass: HomeAssistant, tmp_path) -> None:
    """ffmpeg reads the frame from a file, as the thumbnail now does (#9)."""
    import subprocess

    piece = tmp_path / "moov_last.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
         "-t", "3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mp4", str(piece)],
        check=True,
    )
    with patch.object(ev_mod, "get_ffmpeg_manager", return_value=_mgr()):
        frame = await ev_mod._ffmpeg_frame(hass, str(piece))
    assert frame and frame.startswith(b"\xff\xd8")
