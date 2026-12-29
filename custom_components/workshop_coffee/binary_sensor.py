"""Binary sensor platform for Workshop Coffee."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WorkshopCoffeeConfigEntry
from .coordinator import WorkshopCoffeeCoordinator
from .entity import WorkshopCoffeeEntity


@dataclass(frozen=True, kw_only=True)
class WorkshopCoffeeBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a Workshop Coffee binary sensor."""

    value_fn: Callable[[dict[str, Any]], bool]


BINARY_SENSORS: tuple[WorkshopCoffeeBinarySensorDescription, ...] = (
    WorkshopCoffeeBinarySensorDescription(
        key="subscription_active",
        translation_key="subscription_active",
        icon="mdi:check-circle-outline",
        value_fn=lambda d: int(d.get("active_subscription_count") or 0) > 0,
    ),
    WorkshopCoffeeBinarySensorDescription(
        key="subscription_paused",
        translation_key="subscription_paused",
        icon="mdi:pause-circle-outline",
        value_fn=lambda d: d.get("overall_status") == "paused",
    ),
    WorkshopCoffeeBinarySensorDescription(
        key="beans_ready_to_brew",
        translation_key="beans_ready_to_brew",
        icon="mdi:coffee-maker-check",
        value_fn=lambda d: bool((d.get("degas") or {}).get("ready_to_brew", False)),
    ),
    WorkshopCoffeeBinarySensorDescription(
        key="delivery_upcoming_soon",
        translation_key="delivery_upcoming_soon",
        icon="mdi:truck-delivery-outline",
        value_fn=lambda d: bool(d.get("delivery_upcoming_soon", False)),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WorkshopCoffeeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Workshop Coffee binary sensors."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        WorkshopCoffeeBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
    )


class WorkshopCoffeeBinarySensor(WorkshopCoffeeEntity, BinarySensorEntity):
    """Representation of a Workshop Coffee binary sensor."""

    entity_description: WorkshopCoffeeBinarySensorDescription

    def __init__(
        self,
        coordinator: WorkshopCoffeeCoordinator,
        description: WorkshopCoffeeBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if not data:
            return None
        return bool(self.entity_description.value_fn(data))
