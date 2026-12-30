"""Silver quality scale: availability, action errors, flows and the HTTP views."""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant import config_entries
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.surveillance_station.api import (
    AuthError,
    CannotConnect,
    SurveillanceStationError,
)
from custom_components.surveillance_station.const import DOMAIN
from custom_components.surveillance_station.events import ClipNotAvailable

from .test_flow import DATA, nas  # noqa: F401  (fixture)

SENSOR = "sensor.deurbel_laatste_gebeurtenis"


@pytest.fixture
async def loaded(hass: HomeAssistant, nas, tmp_path):  # noqa: F811
    hass.config.config_dir = str(tmp_path)
    hass.config.language = "nl"
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, title="Surveillance Station (nas.local)")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    yield entry
    if entry.state is config_entries.ConfigEntryState.LOADED:
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


# ------------------------------------------------------------ availability
async def test_unavailable_while_nas_unreachable(hass: HomeAssistant, loaded, caplog) -> None:
    api = loaded.runtime_data.api
    caplog.set_level(logging.INFO, logger="custom_components.surveillance_station")
    assert hass.states.get(SENSOR).state != STATE_UNAVAILABLE

    with patch.object(api, "async_check_clock", AsyncMock(side_effect=CannotConnect("timed out"))):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
        await hass.async_block_till_done()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=122))
        await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state == STATE_UNAVAILABLE
    assert hass.states.get("image.deurbel_laatste_gebeurtenis").state == STATE_UNAVAILABLE
    # logged once, not on every check
    assert caplog.text.count("can't be reached: timed out") == 1

    # the NAS answers but with an API error: it is reachable again
    with patch.object(api, "async_check_clock", AsyncMock(side_effect=SurveillanceStationError("odd"))):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=183))
        await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state != STATE_UNAVAILABLE
    assert caplog.text.count("can be reached again") == 1


async def test_timeout_becomes_cannot_connect(hass: HomeAssistant, loaded) -> None:
    api = loaded.runtime_data.api
    with patch.object(api._session, "get", side_effect=TimeoutError):
        with pytest.raises(CannotConnect, match="timed out"):
            await api.async_check_clock()
    with patch.object(api._session, "post", side_effect=TimeoutError):
        with pytest.raises(CannotConnect, match="timed out"):
            await api._post_json("entry.cgi", {"api": "x"})


# ------------------------------------------------------------ action errors
async def test_action_errors(hass: HomeAssistant, loaded) -> None:
    api = loaded.runtime_data.api
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "list_recordings", {"camera": "Garage"}, blocking=True, return_response=True)
    assert err.value.translation_key == "camera_not_found"

    with patch.object(api, "list_recordings_raw", AsyncMock(side_effect=CannotConnect("down"))):
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(DOMAIN, "list_recordings", {"camera": "3"}, blocking=True, return_response=True)
    assert not isinstance(err.value, ServiceValidationError)
    assert err.value.translation_key == "nas_error"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "ptz_move", {"camera": "Deurbel", "direction": "left"}, blocking=True)
    assert err.value.translation_key == "no_ptz"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "api_call", {"api": "SYNO.SurveillanceStation.Camera", "method": "Delete"},
            blocking=True, return_response=True,
        )
    assert err.value.translation_key == "read_only"

    with patch.object(api, "request", AsyncMock(side_effect=SurveillanceStationError("code 105"))):
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                DOMAIN, "api_call", {"api": "SYNO.SurveillanceStation.Camera", "method": "List"},
                blocking=True, return_response=True,
            )
    assert err.value.translation_key == "nas_error"

    resp = await hass.services.async_call(
        DOMAIN, "api_call", {"api": "SYNO.SurveillanceStation.Camera", "method": "List"},
        blocking=True, return_response=True,
    )
    assert resp["response"]["cameras"][0]["id"] == 3


async def test_api_call_without_loaded_entry(hass: HomeAssistant, loaded) -> None:
    assert await hass.config_entries.async_unload(loaded.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "api_call", {"api": "SYNO.SurveillanceStation.Camera", "method": "List"},
            blocking=True, return_response=True,
        )
    assert err.value.translation_key == "not_loaded"


# ------------------------------------------------------------ config flow
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (CannotConnect("down"), "cannot_connect"),
        (SurveillanceStationError("no SS"), "no_surveillance"),
        (TimeoutError(), "cannot_connect"),
    ],
)
async def test_config_flow_errors(hass: HomeAssistant, error, expected) -> None:
    with patch("custom_components.surveillance_station.config_flow._validate", AsyncMock(side_effect=error)):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], DATA)
    assert r["type"] == "form" and r["errors"] == {"base": expected}


async def test_config_flow_already_configured(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="nas.local:5001").add_to_hass(hass)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], DATA)
    assert r["type"] == "abort" and r["reason"] == "already_configured"


async def test_reauth(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="nas.local:5001")
    entry.add_to_hass(hass)
    r = await entry.start_reauth_flow(hass)
    assert r["step_id"] == "reauth_confirm"
    with patch("custom_components.surveillance_station.config_flow._validate", AsyncMock(side_effect=AuthError("no"))):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "ha", "password": "wrong"})
    assert r["errors"] == {"base": "invalid_auth"}
    with patch("custom_components.surveillance_station.config_flow._validate", AsyncMock()), \
         patch("custom_components.surveillance_station.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "ha", "password": "new"})
        await hass.async_block_till_done()
    assert r["type"] == "abort" and r["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"


async def test_options_need_loaded_entry(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=DATA)
    entry.add_to_hass(hass)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] == "abort" and r["reason"] == "not_loaded"


async def test_setup_errors(hass: HomeAssistant) -> None:
    for error, state in (
        (AuthError("bad"), config_entries.ConfigEntryState.SETUP_ERROR),
        (CannotConnect("down"), config_entries.ConfigEntryState.SETUP_RETRY),
        (TimeoutError(), config_entries.ConfigEntryState.SETUP_RETRY),
    ):
        entry = MockConfigEntry(domain=DOMAIN, data=DATA)
        entry.add_to_hass(hass)
        with patch(
            "custom_components.surveillance_station.SurveillanceStationApi.login", AsyncMock(side_effect=error)
        ):
            await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
        assert entry.state is state, (error, entry.state)


# ------------------------------------------------------------ views
async def test_views_errors(hass: HomeAssistant, loaded, hass_client) -> None:
    client = await hass_client()
    eid = loaded.entry_id
    manager = loaded.runtime_data.manager
    base = "/api/surveillance_station"
    assert (await client.get(f"{base}/clip/nope/3/x.mp4")).status == 404
    assert (await client.get(f"{base}/clip/{eid}/abc/x.mp4")).status == 404
    assert (await client.get(f"{base}/clip/{eid}/3/unknown.mp4")).status == 404
    assert (await client.get(f"{base}/thumb/{eid}/3/unknown.jpg")).status == 404

    now = time.time()
    from custom_components.surveillance_station.events import SSEvent

    ev = SSEvent(id="3_test", camera_id=3, start=now - 600, end=now - 590, types=["Test"])
    manager.events[3].insert(0, ev)
    with patch.object(manager.clips, "async_get", AsyncMock(side_effect=ClipNotAvailable("not yet"))):
        r = await client.get(f"{base}/clip/{eid}/3/3_test.mp4")
    assert r.status == 503 and await r.text() == "not yet"
    with patch.object(manager.clips, "async_get", AsyncMock(side_effect=RuntimeError("boom"))):
        r = await client.get(f"{base}/clip/{eid}/3/3_test.mp4")
    assert r.status == 502
    with patch.object(manager, "async_thumbnail", AsyncMock(return_value=None)):
        assert (await client.get(f"{base}/thumb/{eid}/3/3_test.jpg")).status == 404


async def test_play_view(hass: HomeAssistant, loaded, hass_client) -> None:
    client = await hass_client()
    eid = loaded.entry_id
    manager = loaded.runtime_data.manager
    base = f"/api/surveillance_station/play/{eid}"
    t = int(time.time()) - 3600
    assert (await client.get(f"{base}/x/{t}_60.mp4")).status == 400
    assert (await client.get(f"/api/surveillance_station/play/nope/3/{t}_60.mp4")).status == 404
    assert (await client.get(f"{base}/9/{t}_60.mp4")).status == 404
    # not recorded yet
    assert (await client.get(f"{base}/3/{int(time.time()) + 60}_60.mp4")).status == 409
    with patch.object(manager.clips, "async_get", AsyncMock(side_effect=ClipNotAvailable("none"))):
        assert (await client.get(f"{base}/3/{t}_60.mp4")).status == 503
    with patch.object(manager.clips, "async_get", AsyncMock(side_effect=RuntimeError("boom"))):
        assert (await client.get(f"{base}/3/{t}_60.mp4")).status == 502
    calls = []

    async def fake_get(cid, t0, t1, final, repair=False):
        calls.append(repair)
        raise ClipNotAvailable("x")

    with patch.object(manager.clips, "async_get", side_effect=fake_get):
        await client.get(f"{base}/3/{t}_60.mp4?repair=1")
    assert calls == [True]


async def test_timeline_ws(hass: HomeAssistant, loaded, hass_ws_client) -> None:
    ws = await hass_ws_client(hass)
    now = time.time()
    await ws.send_json({"id": 1, "type": "surveillance_station/timeline", "entry_id": "nope", "camera_id": 3, "start": now - 3600, "end": now})
    msg = await ws.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "not_found"
    manager = loaded.runtime_data.manager
    with patch.object(manager.api, "list_recordings", AsyncMock(side_effect=CannotConnect("down"))):
        await ws.send_json({"id": 2, "type": "surveillance_station/timeline", "entry_id": loaded.entry_id, "camera_id": 3, "start": now - 3600, "end": now})
        msg = await ws.receive_json()
    assert msg["success"] and msg["result"]["recordings"] == []
