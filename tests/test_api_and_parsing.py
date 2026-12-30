"""Unit tests for Smartrr HTML/validation parsing, models, and async API client."""

from __future__ import annotations

import asyncio
from datetime import date
import importlib
import json
from pathlib import Path
import sys
import time
import types
import unittest
from typing import Any


def _install_fake_aiohttp() -> types.ModuleType:
    mod = types.ModuleType("aiohttp")

    class ClientError(Exception):
        pass

    class ClientTimeout:
        def __init__(self, total=None, sock_connect=None, sock_read=None):
            self.total = total

    class ClientSession:
        def __init__(self, timeout=None):
            self.closed = False

        async def close(self):
            self.closed = True

    mod.ClientError = ClientError
    mod.ClientTimeout = ClientTimeout
    mod.ClientSession = ClientSession
    sys.modules["aiohttp"] = mod
    return mod


def _load_package() -> Any:
    _install_fake_aiohttp()
    root = str(Path(__file__).resolve().parent.parent / "custom_components")
    if root not in sys.path:
        sys.path.insert(0, root)
    pkg_name = "workshop_coffee"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(Path(root) / pkg_name)]
    sys.modules[pkg_name] = pkg
    api = importlib.import_module("workshop_coffee.api")
    models = importlib.import_module("workshop_coffee.models")
    return api, models


API, MODELS = _load_package()


class _FakeResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    async def text(self) -> str:
        return self._body

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False


class _FakeSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.closed = False
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append(("GET", url, kwargs))
        return self._handler("GET", url, kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append((method, url, kwargs))
        return self._handler(method, url, kwargs)

    async def close(self) -> None:
        self.closed = True


class TestApiAndParsing(unittest.TestCase):
    def test_parse_full_html_validation(self) -> None:
        sample_html = """
        <script>
        function initializeSmartrr() {
          window.smartrr.account.initialize({
            validation: {
              myShopifyDomain: "workshop-coffee-co.myshopify.com" || null,
              hasSignature: true,
              shopifyId: 9988776655,
              signature: "abc123def456==",
              exp: Number("1800000000000"),
            }
          });
        }
        </script>
        """
        parsed = API.parse_portal_validation(sample_html)
        self.assertEqual(parsed["shopify_id"], "9988776655")
        self.assertEqual(parsed["signature"], "abc123def456==")
        self.assertEqual(parsed["exp"], 1800000000000)
        self.assertEqual(parsed["shop_domain"], "workshop-coffee-co.myshopify.com")

    def test_parse_json_validation(self) -> None:
        raw = json.dumps(
            {
                "validation": {
                    "shopifyId": "11223344",
                    "signature": "sig_json",
                    "exp": 1800000000000,
                    "myShopifyDomain": "example.myshopify.com",
                }
            }
        )
        parsed = API.parse_portal_validation(raw)
        self.assertEqual(parsed["shopify_id"], "11223344")
        self.assertEqual(parsed["shop_domain"], "example.myshopify.com")

    def test_parse_logged_out_raises(self) -> None:
        raw = "window.smartrr.account.initialize({ validation: { hasSignature: false } });"
        with self.assertRaises(API.WorkshopCoffeeAuthError):
            API.parse_portal_validation(raw)

    def test_build_snapshot_normalizes_smartrr_payload(self) -> None:
        ps = [
            {
                "id": "ps_1",
                "shopifyId": "gid://shopify/SubscriptionContract/1001",
                "purchaseStateStatus": "ACTIVE",
                "currency": "GBP",
                "sellingPlanId": "gid://shopify/SellingPlan/500",
                "schedule": {
                    "deliveryRRuleString": "DTSTART:20261201T090000Z\nRRULE:FREQ=WEEKLY;INTERVAL=2",
                    "skips": [],
                    "totalOrdersCount": 5,
                },
                "stLineItems": [
                    {
                        "id": "li_1",
                        "title": "Single Origin Filter",
                        "variantTitle": "250g Whole Bean",
                        "quantity": 1,
                        "isAddOn": False,
                        "vnt": {
                            "shopifyId": "gid://shopify/ProductVariant/777",
                            "presentmentPrices": [
                                {"priceCountry": "GB", "priceCurrency": "GBP", "price": "12.50"}
                            ],
                        },
                    }
                ],
                "shippingAddress": {"city": "London", "zip": "SE7 7AA"},
            }
        ]
        orders = [
            {
                "id": "ord_1",
                "name": "#WC1001",
                "createdAt": "2026-12-20T09:00:00Z",
                "financialStatus": "PAID",
                "fulfillmentStatus": "FULFILLED",
                "totalPrice": {"amount": "12.50", "currencyCode": "GBP"},
                "lineItems": [{"title": "Single Origin Filter", "variantTitle": "250g", "quantity": 1}],
                "trackingInfo": [
                    {
                        "trackingCompany": "Royal Mail",
                        "trackingNumbers": ["RM123456GB"],
                        "trackingUrls": ["https://track.example/RM123456GB"],
                    }
                ],
            }
        ]
        snap = MODELS.build_snapshot(
            session_data={"customerRelationship": {"email": "test@example.com"}, "organization": {"name": "Workshop Coffee"}},
            raw_purchase_states=ps,
            raw_orders=orders,
            raw_configs={"sellingPlanGroups": [{"name": "Filter", "sellingPlans": [{"shopifyId": "500", "name": "Fortnightly"}]}]},
            raw_addresses=[],
            credentials_info={"auth_mode": "cookie", "auto_renew": True},
            today=date(2026, 12, 29),
        )
        self.assertEqual(snap["overall_status"], "active")
        self.assertEqual(snap["active_subscription_count"], 1)
        self.assertEqual(snap["primary_subscription"]["price"], 12.5)
        self.assertEqual(snap["primary_subscription"]["frequency_label"], "Fortnightly")
        self.assertEqual(snap["latest_order"]["tracking_number"], "RM123456GB")
        self.assertEqual(snap["degas"]["roast_profile"], "filter")
        self.assertEqual(snap["degas"]["state"], "peak")
        self.assertEqual(len(snap["available_plans"]), 1)
        self.assertEqual(snap["available_plans"][0]["group_matches_subscription"], True)
        self.assertTrue(len(snap["calendar_events"]) > 0)

    def test_live_smartrr_minor_units_orders_loyalty_and_catalog(self) -> None:
        variant_gid = "gid://shopify/ProductVariant/46434593571110"
        catalog = {
            variant_gid: {
                "variant_gid": variant_gid,
                "variant_title": "500g / Whole Bean",
                "product_title": "Single Origin Espresso Subscription",
                "product_handle": "single-origin-espresso-subscription",
                "product_type": "Espresso",
                "product_url": "https://workshopcoffee.com/products/single-origin-espresso-subscription",
                "image_url": "https://cdn.example/espresso.png",
                "retail_price": 30.0,
                "sibling_variants": [
                    {"id": "gid://shopify/ProductVariant/1", "numeric_id": "1", "title": "250g / Whole Bean", "available": True, "price": 15.0, "currency": "GBP"},
                    {"id": variant_gid, "numeric_id": "46434593571110", "title": "500g / Whole Bean", "available": True, "price": 30.0, "currency": "GBP"},
                ],
            }
        }
        ps = [
            {
                "id": "ps_live",
                "shopifyId": "gid://shopify/SubscriptionContract/2002",
                "purchaseStateStatus": "ACTIVE",
                "currency": "GBP",
                "sellingPlanId": "gid://shopify/SellingPlan/8527675686",
                "totalEstimatedNet": "2600",
                "totalShipping": "0",
                "deliveryMethod": {"__typename": "SubscriptionDeliveryMethodShipping", "shippingOption": {"title": "Free Subscription Shipping"}},
                "custRel": {
                    "orgPoints": 9696,
                    "totalOrderCount": 36,
                    "totalSpent": "89050",
                    "customerCurrency": "GBP",
                },
                "schedule": {
                    "deliveryRRuleString": "DTSTART:20250120T060000Z\nRRULE:FREQ=WEEKLY;INTERVAL=2",
                    "skips": [],
                    "totalOrdersCount": 57,
                },
                "stLineItems": [
                    {
                        "id": "li_live",
                        "priceAfterDiscounts": "2600",
                        "basePrice": "2600",
                        "quantity": 1,
                        "isAddOn": False,
                        "vnt": {
                            "shopifyId": variant_gid,
                            "purchasableVariantName": "500g / Whole Bean",
                            "weight": 575,
                            "presentmentPrices": [{"priceCountry": "GB", "priceCurrency": "GBP", "price": "3000"}],
                        },
                    }
                ],
            }
        ]
        orders = [
            {
                "id": "ord_live",
                "shopifyOrderLabel": "#115104",
                "orderProcessedDate": "2026-12-21T06:24:00.000Z",
                "orderCurrency": "GBP",
                "totalNet": "2600",
                "financialStatus": "paid",
                "fulfillmentStatus": "fulfilled",
                "items": [{"quantity": 1, "vnt": {"shopifyId": variant_gid, "purchasableVariantName": "500g / Whole Bean"}}],
                "trackingInfo": [{"trackingCompany": "Royal Mail", "trackingNumbers": ["TEST123GB"], "trackingUrls": ["https://track.example/TEST123GB"]}],
            }
        ]
        configs = {
            "sellingPlanGroups": [
                {
                    "name": "Subscribe & Save",
                    "sellingPlans": [
                        {"shopifyId": "8527642918", "name": "Delivered Every 1 Week"},
                        {"shopifyId": "8527675686", "name": "Delivered Every 2 Weeks"},
                        {"shopifyId": "8781103398", "name": "{{H}} weekly"},
                    ],
                },
                {
                    "name": "Gift Subscription",
                    "sellingPlans": [{"shopifyId": "999", "name": "3 month gift"}],
                },
            ]
        }
        loyalty = {
            "status": "ENABLED",
            "incentives": [
                {"id": "r1", "costInPoints": 500, "hidden": False, "subscriberOnly": False, "priceRule": {"type": "fixed_amount", "value": "-5"}},
                {"id": "r2", "costInPoints": 1000, "hidden": False, "subscriberOnly": True, "priceRule": {"type": "fixed_amount", "value": "-10"}},
                {"id": "r3", "costInPoints": 300, "hidden": False, "subscriberOnly": False, "priceRule": {"type": "percentage", "value": "-10"}},
                {"id": "r4", "costInPoints": 100, "hidden": True, "subscriberOnly": False, "priceRule": {"type": "fixed_amount", "value": "-50"}},
            ],
        }
        snap = MODELS.build_snapshot(
            session_data={"customerRelationship": {"email": "test@example.com"}, "organization": {"name": "Workshop Coffee"}},
            raw_purchase_states=ps,
            raw_orders=orders,
            raw_configs=configs,
            raw_addresses=[],
            raw_loyalty=loyalty,
            variant_catalog=catalog,
            credentials_info={"auth_mode": "cookie", "auto_renew": True},
            today=date(2026, 12, 30),
        )
        sub = snap["primary_subscription"]
        self.assertEqual(sub["summary_name"], "Single Origin Espresso Subscription (500g / Whole Bean)")
        self.assertEqual(sub["price"], 26.0)
        self.assertEqual(sub["retail_price"], 30.0)
        self.assertEqual(sub["subscriber_savings"], 4.0)
        self.assertEqual(sub["shipping_method"], "Free Subscription Shipping")
        self.assertEqual(sub["primary_item"]["image_url"], "https://cdn.example/espresso.png")
        self.assertEqual(len(sub["primary_item"]["sibling_variants"]), 2)
        self.assertEqual(snap["latest_order"]["name"], "#115104")
        self.assertEqual(snap["latest_order"]["order_date"], "2026-12-21")
        self.assertEqual(snap["latest_order"]["total_price"], 26.0)
        self.assertEqual(snap["latest_order"]["items"], ["Single Origin Espresso Subscription (500g / Whole Bean)"])
        self.assertEqual(snap["degas"]["roast_profile"], "espresso")
        self.assertEqual(snap["degas"]["state"], "peak")
        self.assertTrue(snap["degas"]["ready_to_brew"])
        self.assertEqual(snap["lifetime_orders"], 36)
        self.assertEqual(snap["lifetime_spend"], 890.5)
        self.assertEqual(snap["loyalty"]["points"], 9696)
        self.assertEqual(snap["loyalty"]["estimated_credit_value"], 96.0)
        self.assertEqual(len(snap["loyalty"]["available_rewards"]), 3)
        self.assertEqual(snap["days_until_billing"], 5)
        self.assertEqual(snap["days_until_delivery"], 8)
        self.assertFalse(any("{{H}}" in p["name"] for p in snap["available_plans"]))
        self.assertEqual(len(snap["subscription_plans"]), 2)

    def test_cookie_auto_renew_on_expired_auth(self) -> None:
        future_exp = int((time.time() + 86400 * 9) * 1000)
        fresh_html = (
            'window.smartrr.account.initialize({ validation: {'
            f'myShopifyDomain: "workshop-coffee-co.myshopify.com", hasSignature: true, '
            f'shopifyId: 42, signature: "fresh_sig", exp: Number("{future_exp}")'
            '} });'
        )
        state = {"api_calls": 0}

        def handler(method: str, url: str, kwargs: dict[str, Any]) -> _FakeResponse:
            if "pages/manage-subscriptions" in url:
                return _FakeResponse(200, fresh_html)
            state["api_calls"] += 1
            if state["api_calls"] == 1:
                return _FakeResponse(401, '{"message": "Expired Auth"}')
            return _FakeResponse(200, '{"customerRelationship": {"email": "ok@example.com"}}')

        fake_sess = _FakeSession(handler)
        client = API.WorkshopCoffeeClient(
            auth_mode="cookie",
            cookie="_shopify_essential=abc",
            shopify_id="42",
            signature="stale_sig",
            exp=int((time.time() + 86400 * 5) * 1000),
            session=fake_sess,
        )
        res = asyncio.run(client.async_get_session())
        self.assertEqual(res["customerRelationship"]["email"], "ok@example.com")
        self.assertEqual(client._signature, "fresh_sig")
        self.assertEqual(state["api_calls"], 2)


if __name__ == "__main__":
    unittest.main()
