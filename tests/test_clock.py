"""NAS clock drift: measurement, correction of timestamps and repair issue."""

from email.utils import formatdate
import time

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.surveillance_station import _format_offset
from custom_components.surveillance_station.const import CLOCK_ISSUE_ID, DOMAIN

from . import test_flow
from .test_flow import BASE, CALLS, DATA

SKEW = {"seconds": 44 * 60}  # NAS clock 44 minutes ahead


async def skewed_handler(method, url, data):
    resp = await test_flow.handler(method, url, data)
    resp.headers["Date"] = formatdate(time.time() + SKEW["seconds"], usegmt=True)
    return resp


@pytest.fixture
def skewed_nas(aioclient_mock):
    SKEW["seconds"] = 44 * 60
    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=skewed_handler)
    aioclient_mock.get(f"{BASE}/entry.cgi", side_effect=skewed_handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", side_effect=skewed_handler)
    return aioclient_mock


def test_format_offset():
    assert _format_offset(2640) == "+44 min 0 s"
    assert _format_offset(-75) == "-1 min 15 s"
    assert _format_offset(-12) == "-12 s"
    assert _format_offset(3 * 3600 + 120) == "+3 h 2 min"


async def test_clock_drift(hass: HomeAssistant, skewed_nas, tmp_path):
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, title="NAS")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    api = entry.runtime_data.api

    # Measured from the Date header of the login requests
    assert abs(api.clock_offset_measured - SKEW["seconds"]) < 2
    assert api.clock_offset == SKEW["seconds"]

    issue_id = CLOCK_ISSUE_ID.format(entry.entry_id)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["offset"] == "+44 min 0 s"

    # Query times go out in NAS time, recording times come back in Home Assistant time
    now = test_flow.NOW
    recs = await api.list_recordings(3, now - 3600, now)
    call = [c for c in CALLS if c.get("method") == "List" and "fromTime" in c][-1]
    assert int(call["fromTime"]) == int(now - 3600 + SKEW["seconds"])
    by_id = {r["id"]: r for r in recs}
    assert by_id[76]["start"] == int(now) - 3600 - SKEW["seconds"]
    assert by_id[76]["stop"] == int(now) - 1800 - SKEW["seconds"]
    assert by_id[77]["stop"] == 0  # still recording stays 0

    from custom_components.surveillance_station.diagnostics import async_get_config_entry_diagnostics

    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["clock"]["applied_correction_seconds"] == SKEW["seconds"]

    # NTP fixed: after enough new measurements the correction and the issue disappear
    SKEW["seconds"] = 0
    for _ in range(10):
        await api.async_check_clock()
    assert api.clock_offset == 0
    from custom_components.surveillance_station import _async_update_clock_issue

    _async_update_clock_issue(hass, entry, api)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_no_date_header_no_correction(hass: HomeAssistant, aioclient_mock, tmp_path):
    """Without a Date header nothing is measured or corrected."""
    hass.config.config_dir = str(tmp_path)
    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=test_flow.handler)
    aioclient_mock.get(f"{BASE}/entry.cgi", side_effect=test_flow.handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", side_effect=test_flow.handler)
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    api = entry.runtime_data.api
    assert api.clock_offset_measured is None
    assert api.clock_offset == 0
    assert not ir.async_get(hass).issues
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
