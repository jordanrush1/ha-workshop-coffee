"""Sensor platform for Workshop Coffee."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WorkshopCoffeeConfigEntry
from .coordinator import WorkshopCoffeeCoordinator
from .entity import WorkshopCoffeeEntity
from .schedule import parse_iso_date, parse_iso_datetime


@dataclass(frozen=True, kw_only=True)
class WorkshopCoffeeSensorDescription(SensorEntityDescription):
    """Describes a Workshop Coffee sensor."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


def _primary(data: dict[str, Any]) -> dict[str, Any]:
    sub = data.get("primary_subscription")
    return sub if isinstance(sub, dict) else {}


def _latest_order(data: dict[str, Any]) -> dict[str, Any]:
    order = data.get("latest_order")
    return order if isinstance(order, dict) else {}


def _degas(data: dict[str, Any]) -> dict[str, Any]:
    degas = data.get("degas")
    return degas if isinstance(degas, dict) else {}


def _session(data: dict[str, Any]) -> dict[str, Any]:
    session = data.get("session")
    return session if isinstance(session, dict) else {}


def _loyalty(data: dict[str, Any]) -> dict[str, Any]:
    loyalty = data.get("loyalty")
    return loyalty if isinstance(loyalty, dict) else {}


SENSORS: tuple[WorkshopCoffeeSensorDescription, ...] = (
    WorkshopCoffeeSensorDescription(
        key="subscription_status",
        translation_key="subscription_status",
        icon="mdi:coffee",
        value_fn=lambda d: d.get("overall_status", "unknown"),
        attrs_fn=lambda d: {
            "subscription_id": _primary(d).get("id"),
            "pause_reason": _primary(d).get("pause_reason"),
            "unpause_date": _primary(d).get("unpause_date"),
            "subscriptions": [
                {
                    "id": s.get("id"),
                    "name": s.get("summary_name"),
                    "status": s.get("status"),
                    "frequency": s.get("frequency_label"),
                    "next_billing_date": s.get("next_billing_date"),
                    "price": s.get("price"),
                    "currency": s.get("currency"),
                }
                for s in (d.get("subscriptions") or [])
            ],
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="next_billing_date",
        translation_key="next_billing_date",
        device_class=SensorDeviceClass.DATE,
        icon="mdi:calendar-clock",
        value_fn=lambda d: parse_iso_date(d.get("next_billing_date")),
        attrs_fn=lambda d: {
            "upcoming_deliveries": (d.get("upcoming_deliveries") or [])[:10],
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="estimated_dispatch_date",
        translation_key="estimated_dispatch_date",
        device_class=SensorDeviceClass.DATE,
        icon="mdi:fire",
        value_fn=lambda d: parse_iso_date(d.get("next_dispatch_date")),
    ),
    WorkshopCoffeeSensorDescription(
        key="estimated_delivery_date",
        translation_key="estimated_delivery_date",
        device_class=SensorDeviceClass.DATE,
        icon="mdi:package-variant-closed",
        value_fn=lambda d: parse_iso_date(d.get("next_estimated_delivery_date")),
        attrs_fn=lambda d: {
            "carrier": "Royal Mail 48h (estimated)",
            "letterbox_friendly": True,
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="current_coffee",
        translation_key="current_coffee",
        icon="mdi:coffee-outline",
        value_fn=lambda d: _primary(d).get("summary_name") or "None",
        attrs_fn=lambda d: {
            "items": _primary(d).get("line_items") or [],
            "quantity": (_primary(d).get("primary_item") or {}).get("quantity"),
            "variant_title": (_primary(d).get("primary_item") or {}).get("variant_title"),
            "product_title": (_primary(d).get("primary_item") or {}).get("product_title"),
            "product_type": (_primary(d).get("primary_item") or {}).get("product_type"),
            "product_url": (_primary(d).get("primary_item") or {}).get("product_url"),
            "image_url": (_primary(d).get("primary_item") or {}).get("image_url"),
            "retail_price": _primary(d).get("retail_price"),
            "subscriber_savings": _primary(d).get("subscriber_savings"),
            "weight_grams": (_primary(d).get("primary_item") or {}).get("weight_grams"),
            "sibling_variants": (_primary(d).get("primary_item") or {}).get("sibling_variants") or [],
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="frequency",
        translation_key="frequency",
        icon="mdi:calendar-sync",
        value_fn=lambda d: _primary(d).get("frequency_label") or "Unknown",
        attrs_fn=lambda d: {
            "rrule": _primary(d).get("rrule"),
            "selling_plan_id": _primary(d).get("selling_plan_id"),
            "subscription_plans": d.get("subscription_plans") or [],
            "available_plans": d.get("available_plans") or [],
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="subscription_price",
        translation_key="subscription_price",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:currency-gbp",
        native_unit_of_measurement="GBP",
        value_fn=lambda d: _primary(d).get("price"),
        attrs_fn=lambda d: {
            "currency": _primary(d).get("currency") or "GBP",
            "retail_price": _primary(d).get("retail_price"),
            "subscriber_savings": _primary(d).get("subscriber_savings"),
            "shipping_price": _primary(d).get("shipping_price"),
            "shipping_method": _primary(d).get("shipping_method"),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="latest_order",
        translation_key="latest_order",
        icon="mdi:receipt-text",
        value_fn=lambda d: _latest_order(d).get("name") or "None",
        attrs_fn=lambda d: {
            "order_date": _latest_order(d).get("order_date"),
            "roast_dispatch_date": _latest_order(d).get("roast_dispatch_date"),
            "financial_status": _latest_order(d).get("financial_status"),
            "fulfillment_status": _latest_order(d).get("fulfillment_status"),
            "total_price": _latest_order(d).get("total_price"),
            "currency": _latest_order(d).get("currency"),
            "items": _latest_order(d).get("items") or [],
            "tracking_company": _latest_order(d).get("tracking_company"),
            "tracking_number": _latest_order(d).get("tracking_number"),
            "tracking_url": _latest_order(d).get("tracking_url"),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="degas_status",
        translation_key="degas_status",
        icon="mdi:timer-sand",
        value_fn=lambda d: _degas(d).get("state") or "unknown",
        attrs_fn=lambda d: {
            "roast_profile": _degas(d).get("roast_profile"),
            "roast_date": _degas(d).get("roast_date"),
            "ready_date": _degas(d).get("ready_date"),
            "peak_until_date": _degas(d).get("peak_until_date"),
            "days_since_roast": _degas(d).get("days_since_roast"),
            "days_until_ready": _degas(d).get("days_until_ready"),
            "target_degas_days": _degas(d).get("target_degas_days"),
            "ready_to_brew": _degas(d).get("ready_to_brew"),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="active_subscriptions",
        translation_key="active_subscriptions",
        icon="mdi:counter",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: int(d.get("active_subscription_count") or 0),
        attrs_fn=lambda d: {
            "paused_count": int(d.get("paused_subscription_count") or 0),
            "total_count": int(d.get("subscription_count") or 0),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="total_orders",
        translation_key="total_orders",
        icon="mdi:package-check",
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda d: int(d.get("lifetime_orders") or d.get("total_orders") or 0),
        attrs_fn=lambda d: {
            "orders_this_year": int(d.get("orders_this_year") or 0),
            "recent_orders_loaded": int(d.get("total_orders") or 0),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="loyalty_points",
        translation_key="loyalty_points",
        icon="mdi:star-circle-outline",
        native_unit_of_measurement="pts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: int(_loyalty(d).get("points") or 0),
        attrs_fn=lambda d: {
            "loyalty_enabled": bool(_loyalty(d).get("enabled", False)),
            "estimated_credit_value": _loyalty(d).get("estimated_credit_value"),
            "best_redeemable_reward": _loyalty(d).get("best_redeemable_reward"),
            "available_rewards": _loyalty(d).get("available_rewards") or [],
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="lifetime_spend",
        translation_key="lifetime_spend",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-multiple",
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement="GBP",
        value_fn=lambda d: d.get("lifetime_spend"),
        attrs_fn=lambda d: {
            "lifetime_orders": int(d.get("lifetime_orders") or d.get("total_orders") or 0),
            "orders_this_year": int(d.get("orders_this_year") or 0),
            "spend_this_year": d.get("spend_this_year"),
            "average_order_value": d.get("average_order_value"),
            "subscriber_savings_per_delivery": _primary(d).get("subscriber_savings"),
            "customer_since": (d.get("customer") or {}).get("customer_since"),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="days_until_delivery",
        translation_key="days_until_delivery",
        icon="mdi:calendar-today",
        native_unit_of_measurement="d",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.get("days_until_delivery"),
        attrs_fn=lambda d: {
            "days_until_billing": d.get("days_until_billing"),
            "next_billing_date": d.get("next_billing_date"),
            "next_dispatch_date": d.get("next_dispatch_date"),
            "next_estimated_delivery_date": d.get("next_estimated_delivery_date"),
            "skipped_upcoming_count": int(d.get("skipped_upcoming_count") or 0),
        },
    ),
    WorkshopCoffeeSensorDescription(
        key="session_expires_at",
        translation_key="session_expires_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:key-outline",
        value_fn=lambda d: parse_iso_datetime(_session(d).get("signature_expires_at")),
        attrs_fn=lambda d: {
            "auth_mode": _session(d).get("auth_mode"),
            "auto_renew": _session(d).get("auto_renew"),
            "expires_in_hours": _session(d).get("signature_expires_in_hours"),
            "last_renewed_at": _session(d).get("last_renewed_at"),
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WorkshopCoffeeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Workshop Coffee sensors."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        WorkshopCoffeeSensor(coordinator, description) for description in SENSORS
    )


class WorkshopCoffeeSensor(WorkshopCoffeeEntity, SensorEntity):
    """Representation of a Workshop Coffee sensor."""

    entity_description: WorkshopCoffeeSensorDescription

    def __init__(
        self,
        coordinator: WorkshopCoffeeCoordinator,
        description: WorkshopCoffeeSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data
        if not data:
            return None
        val = self.entity_description.value_fn(data)
        if isinstance(val, (date, datetime)):
            return val
        return val

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.key in {"subscription_price", "lifetime_spend"}:
            data = self.coordinator.data or {}
            return str(_primary(data).get("currency") or _loyalty(data).get("currency") or "GBP")
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data or self.entity_description.attrs_fn is None:
            return {}
        return self.entity_description.attrs_fn(data)
