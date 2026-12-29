"""Shared base entity for Workshop Coffee."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME, VERSION
from .coordinator import WorkshopCoffeeCoordinator


class WorkshopCoffeeEntity(CoordinatorEntity[WorkshopCoffeeCoordinator]):
    """Base entity linked to the Workshop Coffee subscription device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WorkshopCoffeeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=NAME,
            manufacturer="Workshop Coffee",
            model="Smartrr Coffee Subscription",
            sw_version=VERSION,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=(
                f"{coordinator.client.store_url}{coordinator.client.portal_path}"
            ),
        )
