"""DataUpdateCoordinator and write action helpers for Workshop Coffee."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    WorkshopCoffeeAuthError,
    WorkshopCoffeeClient,
    WorkshopCoffeeConnectionError,
    WorkshopCoffeeError,
)
from .const import (
    CONF_CALENDAR_HORIZON_DAYS,
    CONF_DELIVERY_WORKING_DAYS,
    CONF_ESPRESSO_DEGAS_DAYS,
    CONF_FILTER_DEGAS_DAYS,
    CONF_ROAST_PROFILE,
    DEFAULT_CALENDAR_HORIZON_DAYS,
    DEFAULT_DELIVERY_WORKING_DAYS,
    DEFAULT_ESPRESSO_DEGAS_DAYS,
    DEFAULT_FILTER_DEGAS_DAYS,
    DEFAULT_ROAST_PROFILE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .schedule import parse_iso_datetime, to_utc_iso

_LOGGER = logging.getLogger(__name__)


class WorkshopCoffeeCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator polling Workshop Coffee's Smartrr customer portal API."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: WorkshopCoffeeClient,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        self.entry = entry
        self.client = client
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=max(300, scan_interval)),
        )

    def _option(self, key: str, default: Any) -> Any:
        return self.entry.options.get(key, default)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.client.async_fetch_snapshot(
                roast_profile=str(self._option(CONF_ROAST_PROFILE, DEFAULT_ROAST_PROFILE)),
                espresso_degas_days=int(
                    self._option(CONF_ESPRESSO_DEGAS_DAYS, DEFAULT_ESPRESSO_DEGAS_DAYS)
                ),
                filter_degas_days=int(
                    self._option(CONF_FILTER_DEGAS_DAYS, DEFAULT_FILTER_DEGAS_DAYS)
                ),
                delivery_working_days=int(
                    self._option(CONF_DELIVERY_WORKING_DAYS, DEFAULT_DELIVERY_WORKING_DAYS)
                ),
                horizon_days=int(
                    self._option(CONF_CALENDAR_HORIZON_DAYS, DEFAULT_CALENDAR_HORIZON_DAYS)
                ),
            )
        except WorkshopCoffeeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (WorkshopCoffeeConnectionError, WorkshopCoffeeError) as err:
            raise UpdateFailed(str(err)) from err

    def resolve_subscription(self, subscription_id: str | None = None) -> dict[str, Any]:
        """Resolve an explicit subscription ID or fall back to the primary subscription."""
        data = self.data or {}
        subs = data.get("subscriptions") or []
        if subscription_id:
            for sub in subs:
                if sub.get("id") == subscription_id:
                    return sub
            raise HomeAssistantError(f"Subscription not found: {subscription_id}")
        primary = data.get("primary_subscription")
        if primary:
            return primary
        raise HomeAssistantError("No Workshop Coffee subscription available")

    def _normalize_target_date(self, sub: dict[str, Any], target_date: str | None, *, want_skipped: bool = False) -> str:
        if target_date:
            dt = parse_iso_datetime(target_date)
            if dt is not None:
                return to_utc_iso(dt)
            return target_date
        for occ in sub.get("upcoming_deliveries") or []:
            if want_skipped and occ.get("status") == "skipped":
                return str(occ["billing_datetime"])
            if not want_skipped and occ.get("status") == "scheduled":
                return str(occ["billing_datetime"])
        raise HomeAssistantError(
            "No matching upcoming delivery found for this subscription"
        )

    async def _run_action(self, coro) -> Any:
        try:
            result = await coro
        except WorkshopCoffeeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except WorkshopCoffeeError as err:
            raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()
        return result

    async def async_skip_delivery(
        self,
        subscription_id: str | None = None,
        delivery_date: str | None = None,
    ) -> Any:
        """Skip a scheduled delivery date and refresh state."""
        sub = self.resolve_subscription(subscription_id)
        iso_date = self._normalize_target_date(sub, delivery_date, want_skipped=False)
        return await self._run_action(self.client.async_skip_delivery(sub["id"], iso_date))

    async def async_unskip_delivery(
        self,
        subscription_id: str | None = None,
        delivery_date: str | None = None,
    ) -> Any:
        """Unskip a skipped delivery date and refresh state."""
        sub = self.resolve_subscription(subscription_id)
        iso_date = self._normalize_target_date(sub, delivery_date, want_skipped=True)
        return await self._run_action(self.client.async_unskip_delivery(sub["id"], iso_date))

    async def async_pause_subscription(
        self,
        subscription_id: str | None = None,
        unpause_date: str | None = None,
    ) -> Any:
        """Pause a subscription with optional resume date."""
        sub = self.resolve_subscription(subscription_id)
        iso_unpause: str | None = None
        if unpause_date:
            dt = parse_iso_datetime(unpause_date)
            iso_unpause = to_utc_iso(dt) if dt else unpause_date
        return await self._run_action(
            self.client.async_pause_subscription(sub["id"], iso_unpause)
        )

    async def async_resume_subscription(self, subscription_id: str | None = None) -> Any:
        """Resume/activate a paused subscription."""
        sub = self.resolve_subscription(subscription_id)
        return await self._run_action(self.client.async_resume_subscription(sub["id"]))

    async def async_send_now(
        self,
        subscription_id: str | None = None,
        target_date: str | None = None,
    ) -> Any:
        """Order/roast the subscription immediately."""
        sub = self.resolve_subscription(subscription_id)
        iso_date: str | None = None
        if target_date:
            dt = parse_iso_datetime(target_date)
            iso_date = to_utc_iso(dt) if dt else target_date
        return await self._run_action(self.client.async_send_now(sub["id"], iso_date))

    async def async_set_next_date(
        self,
        next_date: str,
        subscription_id: str | None = None,
    ) -> Any:
        """Set the next billing / shipment date."""
        sub = self.resolve_subscription(subscription_id)
        dt = parse_iso_datetime(next_date)
        if dt is None:
            raise HomeAssistantError(f"Invalid next_date: {next_date}")
        return await self._run_action(
            self.client.async_set_next_date(sub["id"], to_utc_iso(dt))
        )

    async def async_change_frequency(
        self,
        selling_plan_id: str,
        subscription_id: str | None = None,
    ) -> Any:
        """Change the subscription frequency using a Shopify selling plan ID."""
        sub = self.resolve_subscription(subscription_id)
        return await self._run_action(
            self.client.async_change_frequency(sub["id"], selling_plan_id)
        )

    async def async_swap_item(
        self,
        line_item_id: str,
        variant_id: str,
        *,
        subscription_id: str | None = None,
        quantity: int = 1,
        selling_plan_id: str | None = None,
        skd_idx: int | None = None,
    ) -> Any:
        """Swap a subscription line item for another product variant."""
        sub = self.resolve_subscription(subscription_id)
        return await self._run_action(
            self.client.async_swap_item(
                sub["id"],
                line_item_id,
                variant_id,
                quantity=quantity,
                selling_plan_id=selling_plan_id,
                skd_idx=skd_idx,
            )
        )
