"""PTZ services: move, zoom, presets, and refusal for cameras without PTZ."""

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.surveillance_station.const import DOMAIN

from . import test_flow
from .test_flow import BASE, CALLS, DATA


BASE_PRESETS = [{"id": 1, "name": "Poort"}, {"id": 2, "name": "Tuin"}]
PRESETS = list(BASE_PRESETS)


async def ptz_handler(method, url, data):
    q = dict(url.query)
    api, m = q.get("api"), q.get("method")
    if api == "SYNO.API.Info":
        resp = await test_flow.handler(method, url, data)
        info = await resp.json()
        info["data"]["SYNO.SurveillanceStation.PTZ"] = {"path": "entry.cgi", "minVersion": 1, "maxVersion": 6}
        return AiohttpClientMockResponse(method, url, json=info)
    if api == "SYNO.SurveillanceStation.Camera" and m == "List":
        CALLS.append(q)
        return AiohttpClientMockResponse(method, url, json={"success": True, "data": {"cameras": [
            {"id": 3, "newName": "Deurbel"},
            {"id": 9, "newName": "Oprit"},
        ]}})
    if api == "SYNO.SurveillanceStation.Camera" and m == "GetInfo":
        # like a real NAS: the PTZ fields only come with GetInfo and ptz=true
        CALLS.append(q)
        assert q.get("ptz") == "true" and q.get("cameraIds") == "3,9"
        return AiohttpClientMockResponse(method, url, json={"success": True, "data": {"cameras": [
            {"id": 3, "ptzCap": 0, "presetNum": 0},
            {"id": 9, "ptzCap": 7, "presetNum": 0},
        ]}})
    if api == "SYNO.SurveillanceStation.PTZ":
        CALLS.append({**q, "_http_method": method})
        if m == "ListPreset":
            return AiohttpClientMockResponse(method, url, json={"success": True, "data": {"presets": list(PRESETS)}})
        return AiohttpClientMockResponse(method, url, json={"success": True, "data": {}})
    return await test_flow.handler(method, url, data)


@pytest.fixture
def ptz_nas(aioclient_mock):
    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=ptz_handler)
    aioclient_mock.get(f"{BASE}/entry.cgi", side_effect=ptz_handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", side_effect=ptz_handler)
    return aioclient_mock


async def test_ptz_services(hass: HomeAssistant, ptz_nas, tmp_path, hass_read_only_user):
    from homeassistant.core import Context

    PRESETS[:] = BASE_PRESETS

    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    # capabilities and presets on the last-event sensor
    state = hass.states.get("sensor.oprit_laatste_gebeurtenis") or next(
        s for s in hass.states.async_all("sensor") if s.attributes.get("camera_id") == 9 and "ptz" in s.attributes
    )
    assert state.attributes["ptz"] is True
    assert state.attributes["ptz_presets"] == ["Poort", "Tuin"]

    CALLS.clear()
    # a normal (non-admin) user may move the camera
    await hass.services.async_call(
        DOMAIN, "ptz_move", {"camera": "oprit", "direction": "left", "duration": 0.1},
        blocking=True, context=Context(user_id=hass_read_only_user.id),
    )
    moves = [c for c in CALLS if c.get("method") == "Move"]
    assert [(c["direction"], c["moveType"]) for c in moves] == [("left", "Start"), ("left", "Stop")]
    assert all(c["cameraId"] == "9" for c in moves)

    CALLS.clear()
    await hass.services.async_call(DOMAIN, "ptz_move", {"camera": "9", "direction": "zoom_in", "duration": 0.1}, blocking=True)
    zooms = [(c["control"], c["moveType"]) for c in CALLS if c.get("method") == "Zoom"]
    assert zooms == [("in", "Start"), ("in", "Stop")]

    CALLS.clear()
    await hass.services.async_call(DOMAIN, "ptz_move", {"camera": "Oprit", "direction": "home"}, blocking=True)
    home = [c for c in CALLS if c.get("method") == "Move"]
    assert len(home) == 1 and home[0]["direction"] == "home" and "moveType" not in home[0]

    # a preset named "Home" in Surveillance Station goes first (#8)
    PRESETS.append({"id": 9, "name": "home "})
    CALLS.clear()
    await hass.services.async_call(DOMAIN, "ptz_move", {"camera": "Oprit", "direction": "home"}, blocking=True)
    assert [c["presetId"] for c in CALLS if c.get("method") == "GoPreset"] == ["9"]
    assert not [c for c in CALLS if c.get("method") == "Move"]
    PRESETS[:] = BASE_PRESETS
    from custom_components.surveillance_station import _async_load_presets
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await _async_load_presets(entry.runtime_data.api, entry.runtime_data.cameras[9])

    CALLS.clear()
    await hass.services.async_call(DOMAIN, "ptz_goto_preset", {"camera": "Oprit", "preset": "tuin"}, blocking=True)
    assert [c["presetId"] for c in CALLS if c.get("method") == "GoPreset"] == ["2"]

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "ptz_goto_preset", {"camera": "Oprit", "preset": "Dak"}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "ptz_move", {"camera": "Deurbel", "direction": "up"}, blocking=True)

    # a preset added in Surveillance Station: the action finds it right away ...
    PRESETS.append({"id": 3, "name": "Dak"})
    CALLS.clear()
    await hass.services.async_call(DOMAIN, "ptz_goto_preset", {"camera": "Oprit", "preset": "Dak"}, blocking=True)
    assert [c["presetId"] for c in CALLS if c.get("method") == "GoPreset"] == ["3"]
    # ... and the regular refresh puts new presets on the sensor
    PRESETS.append({"id": 4, "name": "Oprit"})
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(state.entity_id)
    assert state.attributes["ptz_presets"] == ["Poort", "Tuin", "Dak", "Oprit"]
    PRESETS[:] = BASE_PRESETS

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
