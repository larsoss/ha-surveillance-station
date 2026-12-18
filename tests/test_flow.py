import time
from unittest.mock import patch
from urllib.parse import parse_qs

import pytest
from yarl import URL

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.surveillance_station.const import DOMAIN

BASE = "https://nas.local:5001/webapi"
NOW = time.time()
CALLS = []

async def handler(method, url, data):
    q = {k: v for k, v in url.query.items()}
    if isinstance(data, dict):
        q.update({k: str(v) for k, v in data.items()})
    CALLS.append({**q, "_http_method": method, "_url": str(url)})
    api, m = q.get("api"), q.get("method")
    def js(d): return AiohttpClientMockResponse(method, url, json=d)
    if api == "SYNO.API.Info":
        return js({"success": True, "data": {
            "SYNO.API.Auth": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 7},
            "SYNO.SurveillanceStation.Camera": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 9},
            "SYNO.SurveillanceStation.Recording": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 6},
            "SYNO.SurveillanceStation.Event": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 5}}})
    if api == "SYNO.API.Auth":
        if q.get("passwd") == "fout":
            return js({"success": False, "error": {"code": 400}})
        return js({"success": True, "data": {"sid": "SID123"}})
    if api == "SYNO.SurveillanceStation.Camera" and m == "List":
        return js({"success": True, "data": {"cameras": [{"id": 3, "newName": "Deurbel", "vendor": "Reolink", "model": "D340P"}]}})
    if api == "SYNO.SurveillanceStation.Camera" and m == "GetSnapshot":
        return AiohttpClientMockResponse(method, url, response=b"\xff\xd8JPEGDATA" * 10, headers={"Content-Type": "image/jpeg"})
    if api == "SYNO.SurveillanceStation.Recording" and m == "List":
        return js({"success": True, "data": {"recordings": [{"id": 77, "cameraId": 3, "filePath": f"20261213PM/Deurbel-20261213-145459-{int((NOW - 1800) * 1000)}-7.mp4"}, {"id": 76, "cameraId": 3, "filePath": f"20261213PM/Deurbel-20261213-142459-{int((NOW - 3600) * 1000)}-7.mp4"}]}})
    if api == "SYNO.SurveillanceStation.Event" and m == "List":
        return js({"success": True, "data": {"events": [
            {"id": 77, "cameraId": 3, "startTime": int(NOW) - 1800, "stopTime": int(NOW), "recording": True},
            {"id": 76, "cameraId": 3, "startTime": int(NOW) - 3600, "stopTime": int(NOW) - 1800, "recording": False}]}})
    if api == "SYNO.SurveillanceStation.Recording" and m == "Download":
        return AiohttpClientMockResponse(method, url, response=b"MP4" * 5000, headers={"Content-Type": "video/mp4"})
    return js({"success": False, "error": {"code": 102}})

DATA = {"host": "nas.local", "port": 5001, "ssl": True, "verify_ssl": False, "username": "ha", "password": "pw"}

@pytest.fixture
def nas(aioclient_mock):
    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=handler)
    aioclient_mock.get(f"{BASE}/entry.cgi", side_effect=handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", side_effect=handler)
    return aioclient_mock

async def test_config_flow(hass: HomeAssistant, nas):
    await async_setup_component(hass, "persistent_notification", {})
    with patch("custom_components.surveillance_station.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert r["type"] == "form"
        r2 = await hass.config_entries.flow.async_configure(r["flow_id"], {**DATA, "password": "fout"})
        assert r2["errors"] == {"base": "invalid_auth"}
        r3 = await hass.config_entries.flow.async_configure(r["flow_id"], DATA)
        assert r3["type"] == "create_entry", r3

async def test_full(hass: HomeAssistant, nas, hass_client, tmp_path):
    hass.config.config_dir = str(tmp_path)
    hass.config.language = "nl"
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "media_source", {})
    hass.states.async_set("binary_sensor.deurbel_persoon", "off", {"friendly_name": "Deurbel Persoon"})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, options={"cameras": {"3": {"triggers": ["binary_sensor.deurbel_persoon"], "pre_roll": 5, "post_roll": 5}}})
    entry.add_to_hass(hass)
    with patch("custom_components.surveillance_station.add_extra_js_url"), \
         patch("homeassistant.components.frontend.async_setup", return_value=True):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is config_entries.ConfigEntryState.LOADED
    print(sorted(s.entity_id for s in hass.states.async_all()))

    fired = []
    hass.bus.async_listen("surveillance_station_event", lambda e: fired.append(e.data))
    hass.states.async_set("binary_sensor.deurbel_persoon", "on", {"friendly_name": "Deurbel Persoon"})
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.states.async_set("binary_sensor.deurbel_persoon", "off", {"friendly_name": "Deurbel Persoon"})
    await hass.async_block_till_done(wait_background_tasks=True)

    st = hass.states.get("sensor.deurbel_laatste_gebeurtenis")
    print(st.state, {k: v for k, v in st.attributes.items() if k != "events"})
    assert st.attributes["types"] == ["Persoon"]
    assert st.attributes["thumb"] is True
    assert fired and fired[0]["phase"] == "start"
    assert hass.states.get("sensor.deurbel_gebeurtenissen_vandaag").state == "1"
    img = hass.states.get("image.deurbel_laatste_gebeurtenis")
    assert img is not None and img.state not in ("unknown", "unavailable"), img

    client = await hass_client()
    r = await client.get(st.attributes["thumbnail"])
    assert r.status == 200 and (await r.read()).startswith(b"\xff\xd8")
    # clip: event is net geëindigd -> clip tot nu
    r = await client.get(st.attributes["clip"])
    body = await r.read()
    print("clip", r.status, len(body), r.headers.get("Content-Type"))
    assert r.status == 200 and body.startswith(b"MP4")
    dl = [c for c in CALLS if c.get("method") == "Download"][-1]
    print("download params", dl)
    assert int(dl["offsetTimeMs"]) > 1790000
    r = await client.get(st.attributes["clip"], headers={"Range": "bytes=0-99"})
    assert r.status == 206, r.status

    # service
    resp = await hass.services.async_call(DOMAIN, "list_recordings", {"camera": "deurbel"}, blocking=True, return_response=True)
    assert resp["camera_id"] == 3

    # media source
    await hass.async_block_till_done(wait_background_tasks=True)
    from homeassistant.components import media_source
    with patch("homeassistant.components.http.auth.async_sign_path", side_effect=lambda h, p, e, **k: p + "?authSig=x"), \
         patch("custom_components.surveillance_station.media_source.async_sign_path", side_effect=lambda h, p, e, **k: p + "?authSig=x"):
        root = await media_source.async_browse_media(hass, f"media-source://{DOMAIN}")
        cam = await media_source.async_browse_media(hass, root.children[0].media_content_id)
        print([c.title for c in cam.children])
        play = await media_source.async_resolve_media(hass, cam.children[0].media_content_id, None)
        print(play.url)
        assert play.url.endswith(".mp4?authSig=x")

    # diagnostics
    from custom_components.surveillance_station.diagnostics import async_get_config_entry_diagnostics
    d = await async_get_config_entry_diagnostics(hass, entry)
    assert d["entry"]["password"] == "**REDACTED**"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

async def test_options_and_merge(hass: HomeAssistant, nas, tmp_path):
    hass.config.config_dir = str(tmp_path)
    hass.config.language = "nl"
    assert await async_setup_component(hass, "http", {})
    for e in ("binary_sensor.deurbel_persoon", "binary_sensor.deurbel_bezoeker"):
        hass.states.async_set(e, "off", {"friendly_name": e.split(".")[1].replace("_", " ").title()})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["step_id"] == "init"
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"camera": "3"})
    assert r["step_id"] == "camera"
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"triggers": ["binary_sensor.deurbel_persoon", "binary_sensor.deurbel_bezoeker"], "pre_roll": 8, "post_roll": 4, "ss_events": False})
    assert r["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["cameras"]["3"]["pre_roll"] == 8
    # na reload: twee triggers kort na elkaar -> één gebeurtenis
    for ent, st in [("binary_sensor.deurbel_persoon", "on"), ("binary_sensor.deurbel_bezoeker", "on"),
                    ("binary_sensor.deurbel_persoon", "off"), ("binary_sensor.deurbel_bezoeker", "off"),
                    ("binary_sensor.deurbel_persoon", "on"), ("binary_sensor.deurbel_persoon", "off")]:
        hass.states.async_set(ent, st, {"friendly_name": ent.split(".")[1].replace("_", " ").title()})
        await hass.async_block_till_done(wait_background_tasks=True)
    st = hass.states.get("sensor.deurbel_laatste_gebeurtenis")
    print(st.attributes["types"], len(st.attributes["events"]))
    assert len(st.attributes["events"]) == 1
    assert st.attributes["types"] == ["Persoon", "Bezoeker"]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_timeline(hass: HomeAssistant, nas, hass_client, hass_ws_client, tmp_path):
    hass.config.config_dir = str(tmp_path)
    hass.config.language = "nl"
    assert await async_setup_component(hass, "http", {})
    hass.states.async_set("binary_sensor.deurbel_persoon", "off", {"friendly_name": "Deurbel Persoon"})
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, options={"cameras": {"3": {"triggers": ["binary_sensor.deurbel_persoon"]}}})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.states.async_set("binary_sensor.deurbel_persoon", "on", {"friendly_name": "Deurbel Persoon"})
    hass.states.async_set("binary_sensor.deurbel_persoon", "off", {"friendly_name": "Deurbel Persoon"})
    await hass.async_block_till_done(wait_background_tasks=True)
    st = hass.states.get("sensor.deurbel_laatste_gebeurtenis")
    assert st.attributes["entry_id"] == entry.entry_id and st.attributes["camera_id"] == 3
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 5, "type": "surveillance_station/timeline", "entry_id": entry.entry_id, "camera_id": 3, "start": NOW - 7200, "end": NOW + 10})
    msg = await ws.receive_json()
    assert msg["success"], msg
    r = msg["result"]
    print(r["recordings"], r["events"])
    assert len(r["recordings"]) == 2 and len(r["events"]) == 1
    client = await hass_client()
    resp = await client.get(f"/api/surveillance_station/play/{entry.entry_id}/3/{int(NOW) - 600}_60.mp4")
    assert resp.status == 200, await resp.text()
    dl = [c for c in CALLS if c.get("method") == "Download"][-1]
    assert dl["id"] == "77" and abs(int(dl["offsetTimeMs"]) - 1200000) < 3000, dl
    resp = await client.get(f"/api/surveillance_station/play/{entry.entry_id}/3/{int(NOW) + 100}_60.mp4")
    assert resp.status == 409
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_login_is_post_without_password_in_url(hass: HomeAssistant, nas):
    """The password travels in a form body, never in the request URL."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from custom_components.surveillance_station.api import SurveillanceStationApi

    CALLS.clear()
    api = SurveillanceStationApi(async_get_clientsession(hass), "nas.local", 5001, "ha", "geheim123", True)
    await api.login()
    logins = [c for c in CALLS if c.get("method") == "login"]
    assert logins and all(c["_http_method"] == "POST" for c in logins)
    assert all("geheim123" not in c["_url"] for c in CALLS)


async def test_http_error_hides_url(hass: HomeAssistant, aioclient_mock):
    """An HTTP error status gives an error without the URL, password or session id."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from custom_components.surveillance_station.api import CannotConnect, SurveillanceStationApi

    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", status=500)
    api = SurveillanceStationApi(async_get_clientsession(hass), "nas.local", 5001, "ha", "geheim123", True)
    with pytest.raises(CannotConnect) as info:
        await api.login()
    text = str(info.value)
    assert "500" in text
    assert "geheim123" not in text and "webapi" not in text and "passwd" not in text


async def test_request_drops_reserved_params(hass: HomeAssistant, nas):
    """Caller parameters cannot override _sid or version."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from custom_components.surveillance_station.api import SurveillanceStationApi

    api = SurveillanceStationApi(async_get_clientsession(hass), "nas.local", 5001, "ha", "pw", True)
    CALLS.clear()
    await api.request(
        "SYNO.SurveillanceStation.Camera", "List", 9,
        **{"_sid": "EVIL", "version": "99", "limit": 5},
    )
    call = [c for c in CALLS if c.get("api") == "SYNO.SurveillanceStation.Camera"][-1]
    assert call["_sid"] == "SID123"
    assert call["version"] == "9"
    assert call["method"] == "List"
    assert call["limit"] == "5"


def test_redact_sid():
    from custom_components.surveillance_station.api import redact_sid

    text = "Error opening https://nas/webapi/entry.cgi?api=X&_sid=abc123DEF&id=5: 404"
    out = redact_sid(text)
    assert "abc123DEF" not in out
    assert "_sid=REDACTED&id=5" in out


async def test_api_call_is_admin_only(hass: HomeAssistant, nas, hass_read_only_user, tmp_path):
    """Non-admin users cannot call surveillance_station.api_call."""
    from homeassistant.core import Context
    from homeassistant.exceptions import Unauthorized

    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "http", {})
    with patch("homeassistant.components.frontend.async_setup", return_value=True), \
         patch("custom_components.surveillance_station.add_extra_js_url"):
        entry = MockConfigEntry(domain=DOMAIN, data=DATA)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN, "api_call",
                {"api": "SYNO.SurveillanceStation.Camera", "method": "List"},
                blocking=True, return_response=True,
                context=Context(user_id=hass_read_only_user.id),
            )
        resp = await hass.services.async_call(
            DOMAIN, "api_call",
            {"api": "SYNO.SurveillanceStation.Camera", "method": "List", "params": {"_sid": "EVIL"}},
            blocking=True, return_response=True,
        )
        assert resp["response"]["cameras"][0]["id"] == 3
        assert all(c.get("_sid") != "EVIL" for c in CALLS)
        await hass.config_entries.async_unload(entry.entry_id)
