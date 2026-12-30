"""Diagnostics support for Workshop Coffee with strict secret and PII redaction."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import WorkshopCoffeeConfigEntry

TO_REDACT = {
    "cookie",
    "signature",
    "shopify_id",
    "shopifyId",
    "raw_validation",
    "email",
    "first_name",
    "last_name",
    "firstName",
    "lastName",
    "phone",
    "address1",
    "address2",
    "zip",
    "shipping_postcode",
    "shipping_city",
    "tracking_number",
    "tracking_numbers",
    "tracking_url",
    "tracking_urls",
    "addresses",
    "customer",
    "inferredPhone",
    "searchableTextParameters",
    "maskedNumber",
    "lastDigits",
    "paymentMethodName",
    "deliveryAddress",
    "formatted",
    "deliveryLatitude",
    "deliveryLongitude",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: WorkshopCoffeeConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    coordinator = entry.runtime_data.coordinator
    return {
        "entry": {
            "entry_id": entry.entry_id,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "data": async_redact_data(coordinator.data or {}, TO_REDACT),
    }
