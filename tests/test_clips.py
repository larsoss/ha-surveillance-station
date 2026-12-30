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
