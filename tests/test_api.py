"""API client: error handling, session expiry and edge cases."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.surveillance_station import api as api_mod
from custom_components.surveillance_station.api import (
    AuthError,
    CannotConnect,
    SurveillanceStationApi,
    SurveillanceStationError,
)

BASE = "https://nas.local:5001/webapi"
INFO = {
    "SYNO.API.Auth": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 7},
    "SYNO.SurveillanceStation.Camera": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 9},
    "SYNO.SurveillanceStation.Recording": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 6},
    "SYNO.SurveillanceStation.PTZ": {"path": "entry.cgi", "minVersion": 1, "maxVersion": 5},
}
REC = {"id": 7, "camera_id": 3, "start": 1000.0, "stop": 2000.0, "mount_id": None}


class FakeNas:
    """Answers per api/method from a script that the test sets."""

    def __init__(self) -> None:
        self.info: dict | None = {"success": True, "data": INFO}
        self.login: dict = {"success": True, "data": {"sid": "SID"}}
        self.answers: dict[tuple[str, str], list] = {}
        self.logins = 0

    def answer(self, api: str, method: str, *responses) -> None:
        self.answers[(api, method)] = list(responses)

    async def handler(self, method, url, data):
        q = dict(url.query)
        if isinstance(data, dict):
            q.update({k: str(v) for k, v in data.items()})
        api, m = q.get("api"), q.get("method")
        if api == "SYNO.API.Info":
            return AiohttpClientMockResponse(method, url, json=self.info)
        if api == "SYNO.API.Auth":
            if m == "login":
                self.logins += 1
            return AiohttpClientMockResponse(method, url, json=self.login if m == "login" else {"success": True})
        queue = self.answers.get((api, m), [])
        resp = queue.pop(0) if len(queue) > 1 else (queue[0] if queue else {"success": False, "error": {"code": 102}})
        if isinstance(resp, Exception):
            raise resp
        if isinstance(resp, bytes):
            return AiohttpClientMockResponse(method, url, response=resp, headers={"Content-Type": "video/mp4"})
        return AiohttpClientMockResponse(method, url, json=resp, headers={"Content-Type": "application/json"})


@pytest.fixture
def fake(aioclient_mock):
    nas = FakeNas()
    aioclient_mock.get(f"{BASE}/query.cgi", side_effect=nas.handler)
    aioclient_mock.get(f"{BASE}/entry.cgi", side_effect=nas.handler)
    aioclient_mock.post(f"{BASE}/entry.cgi", side_effect=nas.handler)
    return nas


def _api(hass: HomeAssistant) -> SurveillanceStationApi:
    return SurveillanceStationApi(async_get_clientsession(hass), "nas.local", 5001, "ha", "pw", True)


def test_helpers() -> None:
    assert api_mod._ts("x") == 0.0
    assert api_mod._ts(1_797_000_000_000) == 1_797_000_000.0
    assert api_mod._start_from_path("nothing.mp4") == 0.0
    err = api_mod._connection_error(
        aiohttp.ClientResponseError(request_info=None, history=(), status=503)
    )
    assert str(err) == "Surveillance Station returned HTTP 503"
    assert "ClientConnectorError" not in str(api_mod._connection_error(aiohttp.ClientError()))
    assert api_mod._clean({"a": None, "b": True, "c": False, "d": 3}) == {"b": "true", "c": "false", "d": "3"}


async def test_discover_and_login_errors(hass: HomeAssistant, fake) -> None:
    api = _api(hass)
    fake.info = {"success": False}
    with pytest.raises(SurveillanceStationError, match="no result"):
        await api.login()
    fake.info = {"success": True, "data": {"SYNO.API.Auth": INFO["SYNO.API.Auth"]}}
    with pytest.raises(SurveillanceStationError, match="not installed"):
        await api.login()
    fake.info = {"success": True, "data": INFO}
    fake.login = {"success": False, "error": {"code": 400}}
    with pytest.raises(AuthError):
        await api.login()
    fake.login = {"success": False, "error": {"code": 999}}
    with pytest.raises(SurveillanceStationError, match="code 999"):
        await api.login()
    with pytest.raises(SurveillanceStationError, match="not available"):
        api._api("SYNO.SurveillanceStation.Missing", 1)


async def test_session_expiry_relogin(hass: HomeAssistant, fake) -> None:
    api = _api(hass)
    fake.answer(
        "SYNO.SurveillanceStation.Camera", "List",
        {"success": False, "error": {"code": 119}},
        {"success": True, "data": {"cameras": [{"id": 3, "newName": "Deurbel"}, {"id": 4, "deleted": True}]}},
    )
    fake.answer("SYNO.SurveillanceStation.Camera", "GetInfo", {"success": True, "data": {"cameras": [{"id": "x"}, {"id": 3, "ptzCap": 0}]}})
    cams = await api.list_cameras()
    assert [c["id"] for c in cams] == [3]
    assert fake.logins == 2  # logged in again after the expired session
    # an error that isn't a session error is raised
    fake.answer("SYNO.SurveillanceStation.Camera", "List", {"success": False, "error": {"code": 400}})
    with pytest.raises(SurveillanceStationError, match="error code 400"):
        await api.request("SYNO.SurveillanceStation.Camera", "List", 9)
    # a session error twice in a row gives up
    fake.answer("SYNO.SurveillanceStation.Camera", "List", {"success": False, "error": {"code": 106}})
    with pytest.raises(SurveillanceStationError, match="error code 106"):
        await api.request("SYNO.SurveillanceStation.Camera", "List", 9)
    await api.logout()
    await api.logout()  # nothing to do the second time


async def test_ptz_info_unavailable(hass: HomeAssistant, fake) -> None:
    api = _api(hass)
    fake.answer("SYNO.SurveillanceStation.Camera", "List", {"success": True, "data": {"cameras": [{"id": 3}]}})
    fake.answer("SYNO.SurveillanceStation.Camera", "GetInfo", {"success": False, "error": {"code": 103}})
    cams = await api.list_cameras()
    assert cams[0]["ptz"] is False and cams[0]["name"] == "Camera 3"
    with pytest.raises(SurveillanceStationError, match="direction"):
        await api.ptz_move(3, "sideways")
    with pytest.raises(SurveillanceStationError, match="zoom"):
        await api.ptz_zoom(3, "far")


async def test_snapshot(hass: HomeAssistant, fake) -> None:
    api = _api(hass)
    fake.answer(
        "SYNO.SurveillanceStation.Camera", "GetSnapshot",
        {"success": False, "error": {"code": 105}},
        b"\xff\xd8" + b"J" * 2000,
    )
    assert (await api.snapshot(3)).startswith(b"\xff\xd8")
    fake.answer("SYNO.SurveillanceStation.Camera", "GetSnapshot", {"success": False, "error": {"code": 400}})
    with pytest.raises(SurveillanceStationError, match="GetSnapshot returned error code 400"):
        await api.snapshot(3)
    fake.answer("SYNO.SurveillanceStation.Camera", "GetSnapshot", {"success": False, "error": {"code": 105}})
    with pytest.raises(SurveillanceStationError, match="GetSnapshot"):
        await api.snapshot(3)
    fake.answer("SYNO.SurveillanceStation.Camera", "GetSnapshot", aiohttp.ClientConnectionError())
    with pytest.raises(CannotConnect):
        await api.snapshot(3)


async def test_download(hass: HomeAssistant, fake, tmp_path) -> None:
    api = _api(hass)
    dest = tmp_path / "clip.mp4"
    fake.answer(
        "SYNO.SurveillanceStation.Recording", "Download",
        {"success": False, "error": {"code": 119}},
        b"MP4" * 1000,
    )
    await api.download_recording(REC, 5000, 60000, dest)
    assert dest.read_bytes().startswith(b"MP4")
    fake.answer("SYNO.SurveillanceStation.Recording", "Download", b"tiny")
    with pytest.raises(SurveillanceStationError, match="Empty clip"):
        await api.download_recording(REC, 5000, 60000, tmp_path / "small.mp4")
    assert not (tmp_path / "small.part").exists()
    fake.answer("SYNO.SurveillanceStation.Recording", "Download", {"success": False, "error": {"code": 400}})
    with pytest.raises(SurveillanceStationError, match="Download returned error code 400"):
        await api.download_recording(REC, 5000, 60000, tmp_path / "err.mp4")
    fake.answer("SYNO.SurveillanceStation.Recording", "Download", {"success": False, "error": {"code": 106}})
    with pytest.raises(SurveillanceStationError, match="Download"):
        await api.download_recording(REC, 5000, 60000, tmp_path / "err2.mp4")
    fake.answer("SYNO.SurveillanceStation.Recording", "Download", aiohttp.ClientConnectionError())
    with pytest.raises(CannotConnect):
        await api.download_recording(REC, 5000, 60000, tmp_path / "err3.mp4")
    url = await api.recording_url(REC, 1000, 3000)
    assert "offsetTimeMs=1000" in url and "playTimeMs=3000" in url


async def test_find_recording_cache(hass: HomeAssistant) -> None:
    api = _api(hass)
    recs = [{"id": 1, "camera_id": 3, "start": 100.0, "stop": 200.0}]
    with patch.object(api, "list_recordings", AsyncMock(return_value=recs)) as lister:
        assert (await api.find_recording(3, 150))["id"] == 1
        assert (await api.find_recording(3, 160))["id"] == 1
        assert lister.call_count == 1  # second lookup from the cache
        api._find_cache.update({(i, i): (0.0, []) for i in range(201)})
        await api.find_recording(4, 150)
        assert len(api._find_cache) == 1


async def test_clock_note_skips_bad_headers(hass: HomeAssistant) -> None:
    api = _api(hass)

    class Resp:
        def __init__(self, date):
            self.headers = {"Date": date} if date else {}

    import time

    api._note_clock(Resp("Mon, 01 Jan 2024 00:00:00 GMT"), time.time() - 10)  # too slow
    api._note_clock(Resp(None), time.time())
    api._note_clock(Resp("not a date"), time.time())
    assert not api._clock_samples
