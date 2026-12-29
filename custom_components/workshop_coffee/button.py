"""Button platform for Workshop Coffee."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WorkshopCoffeeConfigEntry
from .coordinator import WorkshopCoffeeCoordinator
from .entity import WorkshopCoffeeEntity


@dataclass(frozen=True, kw_only=True)
class WorkshopCoffeeButtonDescription(ButtonEntityDescription):
    """Describes a Workshop Coffee action button."""

    press_fn: Callable[[WorkshopCoffeeCoordinator], Awaitable[object]]


BUTTONS: tuple[WorkshopCoffeeButtonDescription, ...] = (
    WorkshopCoffeeButtonDescription(
        key="refresh",
        translation_key="refresh",
        icon="mdi:refresh",
        press_fn=lambda coord: coord.async_request_refresh(),
    ),
    WorkshopCoffeeButtonDescription(
        key="skip_next",
        translation_key="skip_next",
        icon="mdi:calendar-remove",
        press_fn=lambda coord: coord.async_skip_delivery(),
    ),
    WorkshopCoffeeButtonDescription(
        key="send_now",
        translation_key="send_now",
        icon="mdi:coffee-to-go",
        press_fn=lambda coord: coord.async_send_now(),
    ),
    WorkshopCoffeeButtonDescription(
        key="pause",
        translation_key="pause",
        icon="mdi:pause-circle",
        press_fn=lambda coord: coord.async_pause_subscription(),
    ),
    WorkshopCoffeeButtonDescription(
        key="resume",
        translation_key="resume",
        icon="mdi:play-circle",
        press_fn=lambda coord: coord.async_resume_subscription(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WorkshopCoffeeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Workshop Coffee action buttons."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        WorkshopCoffeeButton(coordinator, description) for description in BUTTONS
    )


class WorkshopCoffeeButton(WorkshopCoffeeEntity, ButtonEntity):
    """Representation of a Workshop Coffee button."""

    entity_description: WorkshopCoffeeButtonDescription

    def __init__(
        self,
        coordinator: WorkshopCoffeeCoordinator,
        description: WorkshopCoffeeButtonDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"

    async def async_press(self) -> None:
        """Execute the configured Workshop Coffee action."""
        await self.entity_description.press_fn(self.coordinator)
