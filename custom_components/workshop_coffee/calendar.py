"""Calendar platform for Workshop Coffee."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import WorkshopCoffeeConfigEntry
from .coordinator import WorkshopCoffeeCoordinator
from .entity import WorkshopCoffeeEntity
from .schedule import parse_iso_date


def _to_calendar_event(raw: dict[str, Any]) -> CalendarEvent | None:
    start_d = parse_iso_date(raw.get("start_date"))
    if start_d is None:
        return None
    return CalendarEvent(
        start=start_d,
        end=start_d + timedelta(days=1),
        summary=str(raw.get("summary") or "Workshop Coffee"),
        description=str(raw.get("description") or ""),
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WorkshopCoffeeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Workshop Coffee calendar entity."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities([WorkshopCoffeeCalendarEntity(coordinator)])


class WorkshopCoffeeCalendarEntity(WorkshopCoffeeEntity, CalendarEntity):
    """Live calendar showing billing, dispatch, delivery, degas, skips, and past orders."""

    _attr_translation_key = "schedule"

    def __init__(self, coordinator: WorkshopCoffeeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_schedule"

    def _events(self) -> list[dict[str, Any]]:
        data = self.coordinator.data
        if not data:
            return []
        events = data.get("calendar_events") or []
        return [ev for ev in events if isinstance(ev, dict)]

    @property
    def event(self) -> CalendarEvent | None:
        """Return the next active upcoming event."""
        today = date.today()
        for raw in self._events():
            ev_date = parse_iso_date(raw.get("start_date"))
            if ev_date is None or ev_date < today:
                continue
            if raw.get("kind") in ("skipped", "paused", "order"):
                continue
            return _to_calendar_event(raw)
        return None

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return all events overlapping [start_date, end_date]."""
        window_start = start_date.date() if isinstance(start_date, datetime) else start_date
        window_end = end_date.date() if isinstance(end_date, datetime) else end_date
        results: list[CalendarEvent] = []
        for raw in self._events():
            cal_event = _to_calendar_event(raw)
            if cal_event is None:
                continue
            if cal_event.end > window_start and cal_event.start <= window_end:
                results.append(cal_event)
        return results
