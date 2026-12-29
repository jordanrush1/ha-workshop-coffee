"""WebSocket API for the Workshop Coffee Lovelace card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DOMAIN


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register Workshop Coffee WebSocket commands once."""
    if hass.data.get(f"{DOMAIN}_ws_registered"):
        return
    websocket_api.async_register_command(hass, ws_get_state)
    hass.data[f"{DOMAIN}_ws_registered"] = True


def _sanitize_for_frontend(data: dict[str, Any]) -> dict[str, Any]:
    """Return snapshot data suitable for the Lovelace card (without raw addresses/PII)."""
    out = dict(data)
    out.pop("addresses", None)
    if isinstance(out.get("customer"), dict):
        out["customer"] = {
            "first_name": out["customer"].get("first_name"),
            "shop_name": out["customer"].get("shop_name", "Workshop Coffee"),
        }
    return out


@websocket_api.websocket_command(
    {
        vol.Required("type"): "workshop_coffee/state",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_get_state(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return the latest Workshop Coffee snapshot for a config entry."""
    entry_id = msg.get("entry_id")
    entries = hass.config_entries.async_entries(DOMAIN)
    target = None
    for entry in entries:
        if entry_id and entry.entry_id != entry_id:
            continue
        if getattr(entry, "runtime_data", None) is not None:
            target = entry
            break

    if target is None:
        connection.send_error(
            msg["id"],
            "not_found",
            "No loaded Workshop Coffee integration found",
        )
        return

    runtime = target.runtime_data
    payload = _sanitize_for_frontend(runtime.coordinator.data or {})
    payload["entry_id"] = target.entry_id
    payload["portal_url"] = f"{runtime.client.store_url}{runtime.client.portal_path}"
    connection.send_result(msg["id"], payload)
