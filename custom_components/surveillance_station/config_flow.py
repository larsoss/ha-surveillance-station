"""Config and options flow for Surveillance Station."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_SSL, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import AuthError, CannotConnect, SurveillanceStationApi, SurveillanceStationError
from .const import (
    CONF_CAMERA,
    CONF_CAMERAS,
    CONF_POST_ROLL,
    CONF_PRE_ROLL,
    CONF_SS_EVENTS,
    DEFAULT_SS_EVENTS,
    CONF_TRIGGERS,
    CONF_VERIFY_SSL,
    DEFAULT_PORT,
    DEFAULT_POST_ROLL,
    DEFAULT_PRE_ROLL,
    DEFAULT_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)


async def _validate(hass: HomeAssistant, data: Mapping[str, Any]) -> list[dict[str, Any]]:
    session = async_get_clientsession(hass, verify_ssl=data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    api = SurveillanceStationApi(
        session,
        data[CONF_HOST],
        data[CONF_PORT],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
        data[CONF_SSL],
    )
    await api.login()
    try:
        return await api.list_cameras()
    finally:
        await api.logout()


def _errors_for(err: Exception) -> str:
    if isinstance(err, AuthError):
        return "invalid_auth"
    if isinstance(err, CannotConnect):
        return "cannot_connect"
    if isinstance(err, SurveillanceStationError):
        return "no_surveillance"
    return "cannot_connect"


class SurveillanceStationConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the connection."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}")
            self._abort_if_unique_id_configured()
            try:
                await _validate(self.hass, user_input)
            except (AuthError, SurveillanceStationError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                errors["base"] = _errors_for(err)
            else:
                return self.async_create_entry(
                    title=f"Surveillance Station ({user_input[CONF_HOST]})", data=user_input
                )

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
                vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.Coerce(int),
                vol.Required(CONF_SSL, default=defaults.get(CONF_SSL, DEFAULT_SSL)): bool,
                vol.Required(
                    CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)
                ): bool,
                vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            data = {**entry.data, **user_input}
            try:
                await _validate(self.hass, data)
            except (AuthError, SurveillanceStationError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                errors["base"] = _errors_for(err)
            else:
                return self.async_update_reload_and_abort(entry, data=data)
        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SurveillanceStationOptionsFlow()


class SurveillanceStationOptionsFlow(OptionsFlow):
    """Per camera: which HA sensors start an event, pre-roll and post-roll."""

    def __init__(self) -> None:
        self._camera_id: str | None = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        cameras = self.config_entry.runtime_data.cameras
        if user_input is not None:
            self._camera_id = user_input[CONF_CAMERA]
            return await self.async_step_camera()
        options = [
            SelectOptionDict(value=str(cid), label=cam["name"]) for cid, cam in cameras.items()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_CAMERA, default=options[0]["value"] if options else None): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_camera(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._camera_id is not None
        all_cams: dict[str, Any] = dict(self.config_entry.options.get(CONF_CAMERAS, {}))
        current: dict[str, Any] = all_cams.get(self._camera_id, {})
        if user_input is not None:
            all_cams[self._camera_id] = {
                CONF_TRIGGERS: user_input.get(CONF_TRIGGERS, []),
                CONF_PRE_ROLL: int(user_input[CONF_PRE_ROLL]),
                CONF_POST_ROLL: int(user_input[CONF_POST_ROLL]),
                CONF_SS_EVENTS: bool(user_input.get(CONF_SS_EVENTS, DEFAULT_SS_EVENTS)),
            }
            return self.async_create_entry(data={**self.config_entry.options, CONF_CAMERAS: all_cams})

        cam_name = self.config_entry.runtime_data.cameras[int(self._camera_id)]["name"]
        schema = vol.Schema(
            {
                vol.Optional(CONF_TRIGGERS, default=current.get(CONF_TRIGGERS, [])): EntitySelector(
                    EntitySelectorConfig(domain="binary_sensor", multiple=True)
                ),
                vol.Required(
                    CONF_PRE_ROLL, default=current.get(CONF_PRE_ROLL, DEFAULT_PRE_ROLL)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=60, step=1, unit_of_measurement="s", mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    CONF_POST_ROLL, default=current.get(CONF_POST_ROLL, DEFAULT_POST_ROLL)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=60, step=1, unit_of_measurement="s", mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(CONF_SS_EVENTS, default=current.get(CONF_SS_EVENTS, DEFAULT_SS_EVENTS)): BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="camera", data_schema=schema, description_placeholders={"camera": cam_name}
        )
