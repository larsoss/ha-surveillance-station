"""Clip cache: failures are logged so "No recording at this time" can be traced."""

import logging

import pytest

from homeassistant.core import HomeAssistant

from custom_components.surveillance_station.api import CannotConnect
from custom_components.surveillance_station.events import ClipCache, ClipNotAvailable

REC = {"id": 405, "start": 1_000_000.0, "stop": 1_001_800.0, "mount_id": None}


class StubApi:
    def __init__(self, rec, error=None):
        self.rec = rec
        self.error = error
        self.downloads = []

    async def find_recording(self, camera_id, ts):
        return self.rec

    async def download_recording(self, rec, offset_ms, play_ms, dest):
        self.downloads.append((rec["id"], offset_ms, play_ms))
        if self.error:
            raise self.error
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x" * 2048)


async def test_offset_into_recording(hass: HomeAssistant) -> None:
    api = StubApi(REC)
    cache = ClipCache(hass, api, "entry_offset")
    path = await cache.async_get(1, REC["start"] + 790, REC["start"] + 850, True)
    assert path.exists()
    assert api.downloads == [(405, 790_000, 60_000)]
    await cache.async_clear()


async def test_no_recording_is_logged(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    cache = ClipCache(hass, StubApi(None), "entry_none")
    caplog.set_level(logging.DEBUG, logger="custom_components.surveillance_station")
    with pytest.raises(ClipNotAvailable):
        await cache.async_get(1, REC["start"] + 10, REC["start"] + 70, True)
    assert "no recording found" in caplog.text


async def test_download_failure_is_logged(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    api = StubApi(REC, error=CannotConnect("Connection reset"))
    cache = ClipCache(hass, api, "entry_fail")
    with pytest.raises(ClipNotAvailable):
        await cache.async_get(1, REC["start"] + 10, REC["start"] + 70, True)
    assert "fetching recording 405 from offset 10000 ms failed" in caplog.text
    assert "Connection reset" in caplog.text


# ------------------------------------------------------------ repair (#6)
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

FFMPEG = shutil.which("ffmpeg")


class FileApi(StubApi):
    """Delivers the given bytes as the piece."""

    def __init__(self, rec, data: bytes):
        super().__init__(rec)
        self.data = data

    async def download_recording(self, rec, offset_ms, play_ms, dest):
        self.downloads.append((rec["id"], offset_ms, play_ms))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.data)


def _manager():
    return SimpleNamespace(binary=FFMPEG or "ffmpeg")


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
async def test_repair_remuxes_a_fresh_copy(hass: HomeAssistant, tmp_path, caplog) -> None:
    src = tmp_path / "alaw.mov"
    subprocess.run(
        [FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000", "-t", "3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_alaw", "-f", "mov", str(src)],
        check=True,
    )
    api = FileApi(REC, src.read_bytes())
    cache = ClipCache(hass, api, "entry_repair")
    caplog.set_level(logging.DEBUG, logger="custom_components.surveillance_station")
    with patch("custom_components.surveillance_station.events.get_ffmpeg_manager", return_value=_manager()):
        plain = await cache.async_get(1, REC["start"] + 10, REC["start"] + 13, True)
        fixed = await cache.async_get(1, REC["start"] + 10, REC["start"] + 13, True, repair=True)
        again = await cache.async_get(1, REC["start"] + 10, REC["start"] + 13, True, repair=True)
    assert fixed.name.endswith(".fixed.mp4") and fixed.exists() and again == fixed
    assert plain != fixed
    # the repair fetched the piece again instead of using the cached copy, once
    assert len(api.downloads) == 2
    assert "repaired with ffmpeg (with audio as AAC)" in caplog.text
    assert "Stream #" in caplog.text
    if shutil.which("ffprobe"):
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(fixed)],
            capture_output=True, text=True, check=True,
        ).stdout.split()
        assert out == ["h264", "aac"]
    await cache.async_clear()


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
async def test_repair_failure_serves_the_piece(hass: HomeAssistant, caplog) -> None:
    api = FileApi(REC, b"not a video " * 200)
    cache = ClipCache(hass, api, "entry_repair_fail")
    with patch("custom_components.surveillance_station.events.get_ffmpeg_manager", return_value=_manager()):
        path = await cache.async_get(1, REC["start"] + 10, REC["start"] + 70, True, repair=True)
    assert path.exists() and not path.name.endswith(".fixed.mp4")
    assert "ffmpeg could not repair the piece" in caplog.text
    await cache.async_clear()


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
async def test_repair_tags_hevc_as_hvc1(hass: HomeAssistant, tmp_path, caplog) -> None:
    """Safari and iOS play HEVC in mp4 only with the hvc1 tag (#6)."""
    src = tmp_path / "hev1.mp4"
    done = subprocess.run(
        [FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-t", "2",
         "-c:v", "libx265", "-x265-params", "log-level=error", "-tag:v", "hev1", str(src)],
        check=False,
    )
    if done.returncode != 0:
        pytest.skip("ffmpeg without libx265")
    api = FileApi(REC, src.read_bytes())
    cache = ClipCache(hass, api, "entry_hevc")
    caplog.set_level(logging.INFO, logger="custom_components.surveillance_station")
    with patch("custom_components.surveillance_station.events.get_ffmpeg_manager", return_value=_manager()):
        fixed = await cache.async_get(1, REC["start"] + 10, REC["start"] + 12, True, repair=True)
    assert fixed.name.endswith(".fixed.mp4")
    assert "HEVC tagged hvc1" in caplog.text
    if shutil.which("ffprobe"):
        tag = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_tag_string",
             "-of", "csv=p=0", str(fixed)],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        assert tag == "hvc1"
    await cache.async_clear()


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
async def test_repair_of_a_running_piece_is_not_cached(hass: HomeAssistant, tmp_path) -> None:
    src = tmp_path / "plain.mp4"
    subprocess.run(
        [FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10", "-t", "2",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)],
        check=True,
    )
    api = FileApi(REC, src.read_bytes())
    cache = ClipCache(hass, api, "entry_running")
    with patch("custom_components.surveillance_station.events.get_ffmpeg_manager", return_value=_manager()):
        await cache.async_get(1, REC["start"] + 10, REC["start"] + 12, False, repair=True)
        await cache.async_get(1, REC["start"] + 10, REC["start"] + 12, False, repair=True)
    assert len(api.downloads) == 2
    await cache.async_clear()
