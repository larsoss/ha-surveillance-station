"""Diagnostics."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import SSConfigEntry

REDACT = {CONF_PASSWORD, CONF_USERNAME, CONF_HOST}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SSConfigEntry
) -> dict[str, Any]:
    runtime = entry.runtime_data
    manager = runtime.manager
    return {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "options": dict(entry.options),
        "apis": runtime.api.api_info,
        "cameras": runtime.cameras,
        "clock": runtime.api.clock_info,
        "events": {
            cid: {
                "count": len(evs),
                "latest": [manager.event_attributes(e) for e in evs[:5]],
            }
            for cid, evs in manager.events.items()
        },
    }
