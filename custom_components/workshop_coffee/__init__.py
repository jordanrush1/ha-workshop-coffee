"""The Workshop Coffee integration."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import WorkshopCoffeeClient
from .const import (
    AUTH_MODE_COOKIE,
    CARD_FILENAME,
    CARD_URL_BASE,
    CONF_API_BASE_URL,
    CONF_AUTH_MODE,
    CONF_COOKIE,
    CONF_COUNTRY_CODE,
    CONF_EXP,
    CONF_PORTAL_PATH,
    CONF_SCAN_INTERVAL,
    CONF_SHOP_DOMAIN,
    CONF_SHOPIFY_ID,
    CONF_SIGNATURE,
    CONF_STORE_URL,
    DEFAULT_API_BASE_URL,
    DEFAULT_COUNTRY_CODE,
    DEFAULT_PORTAL_PATH,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SHOP_DOMAIN,
    DEFAULT_STORE_URL,
    DOMAIN,
    PLATFORMS,
    SERVICE_CHANGE_FREQUENCY,
    SERVICE_PAUSE_SUBSCRIPTION,
    SERVICE_REFRESH_DATA,
    SERVICE_RESUME_SUBSCRIPTION,
    SERVICE_SEND_NOW,
    SERVICE_SET_NEXT_DATE,
    SERVICE_SKIP_DELIVERY,
    SERVICE_SWAP_ITEM,
    SERVICE_UNSKIP_DELIVERY,
    VERSION,
)
from .coordinator import WorkshopCoffeeCoordinator
from .websocket_api import async_register_websocket_commands


@dataclass
class WorkshopCoffeeRuntimeData:
    """Runtime objects stored on each loaded config entry."""

    client: WorkshopCoffeeClient
    coordinator: WorkshopCoffeeCoordinator


WorkshopCoffeeConfigEntry = ConfigEntry[WorkshopCoffeeRuntimeData]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _card_cache_tag(card_path: Path) -> str:
    """Return a version+content-hash query tag to bust browser caches on updates."""
    try:
        digest = hashlib.sha256(card_path.read_bytes()).hexdigest()[:8]
        return f"{VERSION}-{digest}"
    except OSError:
        return VERSION


def _resolve_coordinators(
    hass: HomeAssistant, entry_id: str | None = None
) -> list[WorkshopCoffeeCoordinator]:
    entries = hass.config_entries.async_entries(DOMAIN)
    coordinators: list[WorkshopCoffeeCoordinator] = []
    for entry in entries:
        if entry_id and entry.entry_id != entry_id:
            continue
        runtime: WorkshopCoffeeRuntimeData | None = getattr(entry, "runtime_data", None)
        if runtime is not None:
            coordinators.append(runtime.coordinator)
    if not coordinators:
        raise HomeAssistantError("No loaded Workshop Coffee integration found")
    return coordinators


def _register_services(hass: HomeAssistant) -> None:
    """Register Workshop Coffee domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_REFRESH_DATA):
        return

    async def _handle_refresh(call: ServiceCall) -> None:
        for coord in _resolve_coordinators(hass, call.data.get("entry_id")):
            await coord.async_request_refresh()

    async def _handle_skip(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_skip_delivery(
            subscription_id=call.data.get("subscription_id"),
            delivery_date=call.data.get("delivery_date"),
        )

    async def _handle_unskip(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_unskip_delivery(
            subscription_id=call.data.get("subscription_id"),
            delivery_date=call.data.get("delivery_date"),
        )

    async def _handle_pause(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_pause_subscription(
            subscription_id=call.data.get("subscription_id"),
            unpause_date=call.data.get("unpause_date"),
        )

    async def _handle_resume(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_resume_subscription(
            subscription_id=call.data.get("subscription_id"),
        )

    async def _handle_send_now(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_send_now(
            subscription_id=call.data.get("subscription_id"),
            target_date=call.data.get("target_date"),
        )

    async def _handle_set_next_date(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_set_next_date(
            next_date=str(call.data["next_date"]),
            subscription_id=call.data.get("subscription_id"),
        )

    async def _handle_change_frequency(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        await coord.async_change_frequency(
            selling_plan_id=str(call.data["selling_plan_id"]),
            subscription_id=call.data.get("subscription_id"),
        )

    async def _handle_swap_item(call: ServiceCall) -> None:
        coord = _resolve_coordinators(hass, call.data.get("entry_id"))[0]
        raw_idx: Any = call.data.get("skd_idx")
        skd_idx = int(raw_idx) if raw_idx is not None else None
        await coord.async_swap_item(
            line_item_id=str(call.data["line_item_id"]),
            variant_id=str(call.data["variant_id"]),
            subscription_id=call.data.get("subscription_id"),
            quantity=int(call.data.get("quantity", 1)),
            selling_plan_id=call.data.get("selling_plan_id"),
            skd_idx=skd_idx,
        )

    base_schema = {
        vol.Optional("entry_id"): str,
        vol.Optional("subscription_id"): str,
    }

    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH_DATA,
        _handle_refresh,
        schema=vol.Schema({vol.Optional("entry_id"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SKIP_DELIVERY,
        _handle_skip,
        schema=vol.Schema({**base_schema, vol.Optional("delivery_date"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UNSKIP_DELIVERY,
        _handle_unskip,
        schema=vol.Schema({**base_schema, vol.Optional("delivery_date"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PAUSE_SUBSCRIPTION,
        _handle_pause,
        schema=vol.Schema({**base_schema, vol.Optional("unpause_date"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RESUME_SUBSCRIPTION,
        _handle_resume,
        schema=vol.Schema(base_schema),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_NOW,
        _handle_send_now,
        schema=vol.Schema({**base_schema, vol.Optional("target_date"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_NEXT_DATE,
        _handle_set_next_date,
        schema=vol.Schema({**base_schema, vol.Required("next_date"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CHANGE_FREQUENCY,
        _handle_change_frequency,
        schema=vol.Schema({**base_schema, vol.Required("selling_plan_id"): str}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SWAP_ITEM,
        _handle_swap_item,
        schema=vol.Schema(
            {
                **base_schema,
                vol.Required("line_item_id"): str,
                vol.Required("variant_id"): str,
                vol.Optional("quantity", default=1): vol.All(vol.Coerce(int), vol.Range(min=1)),
                vol.Optional("selling_plan_id"): str,
                vol.Optional("skd_idx"): vol.Coerce(int),
            }
        ),
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up WebSocket API, services, and static Lovelace card assets."""
    async_register_websocket_commands(hass)
    _register_services(hass)

    frontend_dir = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                url_path=CARD_URL_BASE,
                path=str(frontend_dir),
                cache_headers=True,
            )
        ]
    )
    cache_tag = await hass.async_add_executor_job(
        _card_cache_tag, frontend_dir / CARD_FILENAME
    )
    frontend.add_extra_js_url(hass, f"{CARD_URL_BASE}/{CARD_FILENAME}?v={cache_tag}")
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: WorkshopCoffeeConfigEntry
) -> bool:
    """Set up Workshop Coffee from a config entry."""
    client = WorkshopCoffeeClient(
        auth_mode=str(entry.data.get(CONF_AUTH_MODE, AUTH_MODE_COOKIE)),
        cookie=entry.data.get(CONF_COOKIE),
        shopify_id=entry.data.get(CONF_SHOPIFY_ID),
        signature=entry.data.get(CONF_SIGNATURE),
        exp=entry.data.get(CONF_EXP),
        store_url=str(entry.data.get(CONF_STORE_URL, DEFAULT_STORE_URL)),
        shop_domain=str(entry.data.get(CONF_SHOP_DOMAIN, DEFAULT_SHOP_DOMAIN)),
        portal_path=str(entry.data.get(CONF_PORTAL_PATH, DEFAULT_PORTAL_PATH)),
        api_base_url=str(entry.data.get(CONF_API_BASE_URL, DEFAULT_API_BASE_URL)),
        country_code=str(entry.data.get(CONF_COUNTRY_CODE, DEFAULT_COUNTRY_CODE)),
    )
    scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    coordinator = WorkshopCoffeeCoordinator(
        hass=hass,
        entry=entry,
        client=client,
        scan_interval=scan_interval,
    )
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await client.async_close()
        raise

    entry.runtime_data = WorkshopCoffeeRuntimeData(
        client=client,
        coordinator=coordinator,
    )
    entry.async_on_unload(client.async_close)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: WorkshopCoffeeConfigEntry
) -> bool:
    """Unload a Workshop Coffee config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload_entry(
    hass: HomeAssistant, entry: WorkshopCoffeeConfigEntry
) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
