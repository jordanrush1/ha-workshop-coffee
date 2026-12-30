"""Stubbed Home Assistant integration tests for sensors, binary sensors, calendar, buttons, and diagnostics."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import importlib
from pathlib import Path
import sys
import types
import unittest
from typing import Any


def _install_ha_stubs() -> None:
    def mod(name: str) -> types.ModuleType:
        if name not in sys.modules:
            m = types.ModuleType(name)
            sys.modules[name] = m
        return sys.modules[name]

    # aiohttp stub
    aiohttp = mod("aiohttp")
    aiohttp.ClientError = type("ClientError", (Exception,), {})
    aiohttp.ClientTimeout = type("ClientTimeout", (), {"__init__": lambda self, total=None: None})
    aiohttp.ClientSession = type("ClientSession", (), {"closed": False})

    # voluptuous stub
    vol = mod("voluptuous")
    vol.Schema = lambda x: x
    vol.Required = lambda x, **kw: x
    vol.Optional = lambda x, **kw: x
    vol.All = lambda *a: a[0]
    vol.Coerce = lambda t: t
    vol.Range = lambda **kw: None

    # homeassistant stubs
    ha = mod("homeassistant")
    ha.__path__ = []
    const = mod("homeassistant.const")
    const.EntityCategory = types.SimpleNamespace(DIAGNOSTIC="diagnostic")

    core = mod("homeassistant.core")
    core.HomeAssistant = object
    core.ServiceCall = object
    core.callback = lambda f: f

    exc = mod("homeassistant.exceptions")
    exc.ConfigEntryAuthFailed = type("ConfigEntryAuthFailed", (Exception,), {})
    exc.HomeAssistantError = type("HomeAssistantError", (Exception,), {})

    ce = mod("homeassistant.config_entries")
    ce.ConfigEntry = type("ConfigEntry", (), {"__class_getitem__": classmethod(lambda cls, item: cls)})
    ce.ConfigFlow = type("ConfigFlow", (), {"__init_subclass__": classmethod(lambda cls, **kw: None)})
    ce.OptionsFlow = type("OptionsFlow", (), {})
    ce.ConfigFlowResult = dict

    cv = mod("homeassistant.helpers.config_validation")
    cv.config_entry_only_config_schema = lambda d: d
    mod("homeassistant.helpers.typing").ConfigType = dict

    dr = mod("homeassistant.helpers.device_registry")
    dr.DeviceEntryType = types.SimpleNamespace(SERVICE="service")
    dr.DeviceInfo = lambda **kw: kw

    ep = mod("homeassistant.helpers.entity_platform")
    ep.AddEntitiesCallback = Any

    uc = mod("homeassistant.helpers.update_coordinator")

    class _FakeCoord:
        def __init__(self, hass, logger, name="", update_interval=None):
            self.hass = hass
            self.name = name
            self.data = None

        async def async_request_refresh(self):
            pass

        def __class_getitem__(cls, item):
            return cls

    uc.DataUpdateCoordinator = _FakeCoord
    uc.UpdateFailed = type("UpdateFailed", (Exception,), {})

    class _FakeCoordEntity:
        def __init__(self, coordinator):
            self.coordinator = coordinator

        def __class_getitem__(cls, item):
            return cls

    uc.CoordinatorEntity = _FakeCoordEntity

    frontend = mod("homeassistant.components.frontend")
    frontend.add_extra_js_url = lambda hass, url: None
    http = mod("homeassistant.components.http")
    http.StaticPathConfig = lambda **kw: kw

    ws = mod("homeassistant.components.websocket_api")
    ws.ActiveConnection = object
    ws.websocket_command = lambda s: (lambda f: f)
    ws.async_response = lambda f: f
    ws.async_register_command = lambda hass, fn: None

    from dataclasses import dataclass

    @dataclass(frozen=True, kw_only=True)
    class _BaseEntityDescription:
        key: str
        translation_key: str | None = None
        icon: str | None = None
        device_class: Any = None
        state_class: Any = None
        entity_category: Any = None
        native_unit_of_measurement: str | None = None

    # Platform entity stubs
    sensor = mod("homeassistant.components.sensor")
    sensor.SensorDeviceClass = types.SimpleNamespace(DATE="date", MONETARY="monetary", TIMESTAMP="timestamp")
    sensor.SensorStateClass = types.SimpleNamespace(MEASUREMENT="measurement", TOTAL="total")
    sensor.SensorEntity = type("SensorEntity", (), {})
    sensor.SensorEntityDescription = _BaseEntityDescription

    bs = mod("homeassistant.components.binary_sensor")
    bs.BinarySensorEntity = type("BinarySensorEntity", (), {})
    bs.BinarySensorEntityDescription = _BaseEntityDescription

    btn = mod("homeassistant.components.button")
    btn.ButtonEntity = type("ButtonEntity", (), {})
    btn.ButtonEntityDescription = _BaseEntityDescription

    cal = mod("homeassistant.components.calendar")
    cal.CalendarEntity = type("CalendarEntity", (), {})

    class _CalEvent:
        def __init__(self, start, end, summary, description=""):
            self.start = start
            self.end = end
            self.summary = summary
            self.description = description

    cal.CalendarEvent = _CalEvent

    diag = mod("homeassistant.components.diagnostics")

    def _redact(obj: Any, keys: set[str]) -> Any:
        if isinstance(obj, dict):
            return {
                k: ("**REDACTED**" if k in keys else _redact(v, keys))
                for k, v in obj.items()
            }
        if isinstance(obj, list):
            return [_redact(i, keys) for i in obj]
        return obj

    diag.async_redact_data = _redact


def _load_ha_modules():
    _install_ha_stubs()
    root = str(Path(__file__).resolve().parent.parent / "custom_components")
    if root not in sys.path:
        sys.path.insert(0, root)
    pkg = types.ModuleType("workshop_coffee")
    pkg.__path__ = [str(Path(root) / "workshop_coffee")]
    pkg.WorkshopCoffeeConfigEntry = Any
    sys.modules["workshop_coffee"] = pkg
    # Reload key submodules cleanly against stubs
    sensor_mod = importlib.import_module("workshop_coffee.sensor")
    bs_mod = importlib.import_module("workshop_coffee.binary_sensor")
    cal_mod = importlib.import_module("workshop_coffee.calendar")
    btn_mod = importlib.import_module("workshop_coffee.button")
    diag_mod = importlib.import_module("workshop_coffee.diagnostics")
    return sensor_mod, bs_mod, cal_mod, btn_mod, diag_mod


SENSOR_MOD, BS_MOD, CAL_MOD, BTN_MOD, DIAG_MOD = _load_ha_modules()


class _DummyCoordinator:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.entry = types.SimpleNamespace(
            entry_id="entry_1",
            data={
                "cookie": "secret-cookie",
                "signature": "secret-sig",
                "shopify_id": "123456",
                "auth_mode": "cookie",
            },
            options={"scan_interval": 1800},
        )
        self.client = types.SimpleNamespace(
            store_url="https://workshopcoffee.com",
            portal_path="/pages/manage-subscriptions",
        )
        self.called: list[str] = []

    async def async_request_refresh(self):
        self.called.append("refresh")

    async def async_skip_delivery(self):
        self.called.append("skip")

    async def async_send_now(self):
        self.called.append("send_now")

    async def async_pause_subscription(self):
        self.called.append("pause")

    async def async_resume_subscription(self):
        self.called.append("resume")


SAMPLE_SNAPSHOT = {
    "overall_status": "active",
    "active_subscription_count": 1,
    "paused_subscription_count": 0,
    "subscription_count": 1,
    "next_billing_date": "2027-01-12",
    "next_dispatch_date": "2027-01-13",
    "next_estimated_delivery_date": "2027-01-15",
    "delivery_upcoming_soon": False,
    "total_orders": 3,
    "lifetime_orders": 36,
    "lifetime_spend": 890.5,
    "orders_this_year": 21,
    "spend_this_year": 546.0,
    "average_order_value": 24.74,
    "days_until_billing": 5,
    "days_until_delivery": 8,
    "skipped_upcoming_count": 0,
    "loyalty": {
        "enabled": True,
        "points": 9696,
        "currency": "GBP",
        "estimated_credit_value": 96.0,
        "best_redeemable_reward": "£10 off (1000 pts)",
        "available_rewards": [],
    },
    "primary_subscription": {
        "id": "ps_1",
        "summary_name": "Single Origin Espresso (250g)",
        "frequency_label": "Fortnightly",
        "price": 12.5,
        "currency": "GBP",
        "line_items": [],
        "primary_item": {"quantity": 1, "variant_title": "250g"},
    },
    "latest_order": {
        "name": "#WC42",
        "order_date": "2026-12-20",
        "fulfillment_status": "FULFILLED",
        "tracking_number": "RM999GB",
        "tracking_url": "https://track.example/RM999GB",
    },
    "degas": {
        "state": "peak",
        "roast_profile": "espresso",
        "ready_to_brew": True,
        "days_since_roast": 9,
    },
    "session": {
        "auth_mode": "cookie",
        "auto_renew": True,
        "signature_expires_at": "2027-01-08T12:00:00+00:00",
        "signature_expires_in_hours": 240.0,
    },
    "customer": {"email": "private@example.com"},
    "addresses": [{"address1": "123 Secret Street"}],
    "calendar_events": [
        {"start_date": "2026-12-20", "summary": "Order #WC42", "kind": "order"},
        {"start_date": "2027-01-12", "summary": "Skipped", "kind": "skipped"},
        {"start_date": "2027-01-26", "summary": "Coffee Charge: Espresso", "kind": "billing"},
    ],
}


class TestHAIntegration(unittest.TestCase):
    def test_sensors_and_binary_sensors(self) -> None:
        coord = _DummyCoordinator(SAMPLE_SNAPSHOT)
        values = {}
        for desc in SENSOR_MOD.SENSORS:
            ent = SENSOR_MOD.WorkshopCoffeeSensor(coord, desc)
            values[desc.key] = ent.native_value

        self.assertEqual(values["subscription_status"], "active")
        self.assertEqual(values["next_billing_date"], date(2027, 1, 12))
        self.assertEqual(values["subscription_price"], 12.5)
        self.assertEqual(values["degas_status"], "peak")
        self.assertEqual(values["active_subscriptions"], 1)
        self.assertEqual(values["total_orders"], 36)
        self.assertEqual(values["loyalty_points"], 9696)
        self.assertEqual(values["lifetime_spend"], 890.5)
        self.assertEqual(values["days_until_delivery"], 8)
        self.assertEqual(
            values["session_expires_at"],
            datetime(2027, 1, 8, 12, 0, tzinfo=timezone.utc),
        )

        bs_values = {
            desc.key: BS_MOD.WorkshopCoffeeBinarySensor(coord, desc).is_on
            for desc in BS_MOD.BINARY_SENSORS
        }
        self.assertTrue(bs_values["subscription_active"])
        self.assertFalse(bs_values["subscription_paused"])
        self.assertTrue(bs_values["beans_ready_to_brew"])
        self.assertFalse(bs_values["delivery_upcoming_soon"])

    def test_calendar_entity(self) -> None:
        coord = _DummyCoordinator(SAMPLE_SNAPSHOT)
        cal_ent = CAL_MOD.WorkshopCoffeeCalendarEntity(coord)
        self.assertIsNotNone(cal_ent.event)
        # Skips past order & skipped event; picks next scheduled billing event
        self.assertEqual(cal_ent.event.summary, "Coffee Charge: Espresso")
        window = asyncio.run(
            cal_ent.async_get_events(
                None,
                datetime(2026, 12, 1, tzinfo=timezone.utc),
                datetime(2027, 1, 31, tzinfo=timezone.utc),
            )
        )
        self.assertEqual(len(window), 3)

    def test_buttons(self) -> None:
        coord = _DummyCoordinator(SAMPLE_SNAPSHOT)
        for desc in BTN_MOD.BUTTONS:
            ent = BTN_MOD.WorkshopCoffeeButton(coord, desc)
            asyncio.run(ent.async_press())
        self.assertEqual(coord.called, ["refresh", "skip", "send_now", "pause", "resume"])

    def test_diagnostics_redaction(self) -> None:
        coord = _DummyCoordinator(SAMPLE_SNAPSHOT)
        coord.entry.runtime_data = types.SimpleNamespace(coordinator=coord)
        dumped = asyncio.run(DIAG_MOD.async_get_config_entry_diagnostics(None, coord.entry))
        self.assertEqual(dumped["entry"]["data"]["cookie"], "**REDACTED**")
        self.assertEqual(dumped["entry"]["data"]["signature"], "**REDACTED**")
        self.assertEqual(dumped["entry"]["data"]["shopify_id"], "**REDACTED**")
        self.assertEqual(dumped["data"]["customer"], "**REDACTED**")
        self.assertEqual(dumped["data"]["addresses"], "**REDACTED**")


if __name__ == "__main__":
    unittest.main()
