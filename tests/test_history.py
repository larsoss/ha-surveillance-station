from datetime import timedelta
from unittest.mock import patch
from freezegun import freeze_time
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done
from homeassistant.setup import async_setup_component
from custom_components.surveillance_station.const import DOMAIN
from .test_flow import DATA, nas  # noqa: F401
import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    with patch("homeassistant.components.frontend.async_setup", return_value=True), \
         patch("custom_components.surveillance_station.add_extra_js_url"):
        yield

async def test_history(recorder_mock, hass: HomeAssistant, nas, hass_ws_client, tmp_path):
    hass.config.config_dir = str(tmp_path)
    t = dt_util.utcnow() - timedelta(hours=1)
    with freeze_time(t):
        hass.states.async_set("binary_sensor.deurbel_persoon", "off", {"friendly_name": "Deurbel Persoon"})
        await hass.async_block_till_done()
    with freeze_time(t + timedelta(minutes=10)):
        hass.states.async_set("binary_sensor.deurbel_persoon", "on", {"friendly_name": "Deurbel Persoon"})
        await hass.async_block_till_done()
    with freeze_time(t + timedelta(minutes=10, seconds=8)):
        hass.states.async_set("binary_sensor.deurbel_persoon", "off", {"friendly_name": "Deurbel Persoon"})
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, options={"cameras": {"3": {"triggers": ["binary_sensor.deurbel_persoon"]}}})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    ws = await hass_ws_client(hass)
    now = dt_util.utcnow().timestamp()
    await ws.send_json({"id": 1, "type": "surveillance_station/timeline", "entry_id": entry.entry_id, "camera_id": 3, "start": now - 7200, "end": now})
    msg = await ws.receive_json()
    assert msg["success"], msg
    ev = msg["result"]["events"]
    print(ev)
    assert len(ev) == 1 and ev[0]["types"] == ["Persoon"] and 7 <= ev[0]["end"] - ev[0]["start"] <= 9
    assert await hass.config_entries.async_unload(entry.entry_id)
