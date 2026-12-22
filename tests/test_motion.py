"""Motion periods from the Surveillance Station timeline (RecordingPicker.EnumInterval)."""

import time

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.surveillance_station.api import parse_event_map
from custom_components.surveillance_station.const import DOMAIN

from . import test_flow
from .test_flow import BASE, DATA

NOW = int(time.time())
MAP_START = {"from": None}


def test_parse_event_map():
    # 100 s without recording, 50 s recording, 15 s motion, 10 s recording, 10 s smart detection
    periods = parse_event_map([[20, 0, 0], [10, 1, 0], [3, 257, 0], [2, 1, 0], [2, 1, 262144]], 1000, 5)
    assert periods == [(1150.0, 1165.0, ["Motion"]), (1175.0, 1185.0, ["Detection"])]
    # adjacent runs of the same kind become one period
    assert parse_event_map([[2, 257, 0], [3, 257, 0]], 0, 5) == [(0.0, 25.0, ["Motion"])]
    assert parse_event_map([["x"], [1, 1]], 0, 5) == []


async def motion_handler(method, url, data):
    q = dict(url.query)
    if q.get("api") == "SYNO.API.Info":
        resp = await test_flow.handler(method, url, data)
        info = await resp.json()
        info["data"]["SYNO.SurveillanceStation.RecordingPicker"] = {"path": "entry.cgi", "minVersion": 1, "maxVersion": 1}
        return AiohttpClientMockResponse(method, url, json=info)
    if q.get("api") == "SYNO.SurveillanceStation.RecordingPicker" and q.get("method") == "EnumInterval":
        start = int(q["from"])
        MAP_START["from"] = start
        # Motion 600 s and 300 s ago (15 s each), a still-running one 10 s ago
        def idx(t):
            return (t - start) // 5
        a, b, c = idx(NOW - 600), idx(NOW - 300), idx(NOW - 10)
        total = idx(int(q["to"]))
        event_map = [
            [a, 1, 0], [3, 257, 0],
            [b - a - 3, 1, 0], [3, 257, 0],
            [c - b - 3, 1, 0], [total - c, 257, 0],
        ]
        return AiohttpClientMockResponse(method, url, json={"success": True, "data": {
            "cameras": [[{"camera_id": 3, "event": [], "event_map": event_map}]]}})
    return await test_flow.handler(method, url, data)


@pytest.fixture
def motion_nas(aioclient_mock):
    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=motion_handler)
    aioclient_mock.get(f"{BASE}/entry.cgi", side_effect=motion_handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", side_effect=motion_handler)
    return aioclient_mock


async def test_motion_events_imported(hass: HomeAssistant, motion_nas, tmp_path, hass_storage):
    hass.config.config_dir = str(tmp_path)
    # an old-style 30-minute "Recording" event from before 0.4.1 is dropped at start-up
    hass_storage[f"{DOMAIN}.test_entry"] = {
        "version": 1,
        "key": f"{DOMAIN}.test_entry",
        "data": {"events": {"3": [
            {"id": "3_ss15331", "camera_id": 3, "start": NOW - 3600, "end": NOW - 1800, "types": ["Recording"], "source": "ss"},
            {"id": "3_123", "camera_id": 3, "start": NOW - 300, "end": NOW - 295, "types": ["Persoon"], "source": "ha"},
        ]}},
    }
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, entry_id="test_entry")  # no options: motion is on by default
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    manager = entry.runtime_data.manager
    events = manager.events[3]
    ids = [e.id for e in events]
    assert "3_ss15331" not in ids  # old recording event removed
    ss = [e for e in events if e.source == "ss"]
    # the period 600 s ago is imported; 300 s ago overlaps the HA trigger event; the running one waits
    assert len(ss) == 1, [(e.id, e.start, e.end, e.types) for e in events]
    assert abs(ss[0].start - (NOW - 600)) <= 5
    assert ss[0].end - ss[0].start == pytest.approx(15, abs=5)
    assert ss[0].types == ["Motion"]
    assert MAP_START["from"] <= NOW - 24 * 3600 + 5

    # the next poll does not duplicate it
    await manager._async_poll_ss()
    assert len([e for e in manager.events[3] if e.source == "ss"]) == 1

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
