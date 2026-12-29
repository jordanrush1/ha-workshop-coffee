"""Async httpx Smartrr API client with Shopify portal auto-renewal and /data/session.json persistence."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import html
import json
import os
from pathlib import Path
import re
import time
from typing import Any

import httpx

from .schedule import (
    compute_degas_status,
    detect_roast_profile,
    next_working_day,
    parse_iso_date,
    parse_iso_datetime,
    project_subscription_schedule,
    to_utc_iso,
)

DEFAULT_STORE_URL = "https://workshopcoffee.com"
DEFAULT_SHOP_DOMAIN = "workshop-coffee-co.myshopify.com"
DEFAULT_PORTAL_PATH = "/pages/manage-subscriptions"
DEFAULT_API_BASE_URL = "https://api.smartrr.com/customer"
DEFAULT_COUNTRY_CODE = "GB"
DEFAULT_RENEW_LEEWAY_SECONDS = 86400
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; workshop-coffee-mcp/1.0; "
    "+https://github.com/jordanrush1/ha-workshop-coffee)"
)

HEADER_SHOP_DOMAIN = "x-shopify-shop-domain"
HEADER_CUSTOMER_ID = "x-shopify-customer-id"
HEADER_SIGNATURE = "x-customer-portal-signature"
HEADER_EXPIRATION = "x-customer-portal-exp"


class WorkshopCoffeeMCPError(Exception):
    """Base error for Workshop Coffee MCP client."""


class WorkshopCoffeeMCPAuthError(WorkshopCoffeeMCPError):
    """Raised when credentials are missing, invalid, or expired."""


def _data_dir() -> Path:
    return Path(os.environ.get("WORKSHOP_COFFEE_DATA_DIR", "/data"))


def session_file_path() -> Path:
    """Return path to the persisted session JSON file."""
    return _data_dir() / "session.json"


def _normalize_exp_ms(exp: int | str | None) -> int:
    if not exp:
        return 0
    val = int(exp)
    return val * 1000 if val < 10_000_000_000 else val


def parse_portal_validation(
    raw_text: str,
    *,
    default_shop_domain: str = DEFAULT_SHOP_DOMAIN,
) -> dict[str, Any]:
    """Extract Smartrr portal validation fields from HTML, JS snippet, or JSON."""
    if not raw_text or not isinstance(raw_text, str):
        raise WorkshopCoffeeMCPAuthError("Empty portal validation input")

    text = html.unescape(raw_text.strip())
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                target = obj.get("validation") if isinstance(obj.get("validation"), dict) else obj
                if target.get("shopifyId") and target.get("signature") and target.get("exp"):
                    return {
                        "shopify_id": str(target["shopifyId"]).strip(),
                        "signature": str(target["signature"]).strip(),
                        "exp": _normalize_exp_ms(target["exp"]),
                        "shop_domain": str(target.get("myShopifyDomain") or default_shop_domain).strip(),
                    }
        except (ValueError, TypeError):
            pass

    block = text
    idx = text.find("smartrr.account.initialize")
    if idx != -1:
        block = text[idx : idx + 2500]
    val_idx = block.find("validation")
    if val_idx != -1:
        block = block[val_idx : val_idx + 1200]

    if "hasSignature: false" in block and "signature:" not in block:
        raise WorkshopCoffeeMCPAuthError("Portal page is logged out (hasSignature: false).")

    shopify_id_match = re.search(r"""["']?shopifyId["']?\s*:\s*["']?(\d+)["']?""", block)
    signature_match = re.search(r"""["']?signature["']?\s*:\s*["']([^"'\s,}]+)["']""", block)
    exp_match = re.search(r"""["']?exp["']?\s*:\s*(?:Number\s*\(\s*)?["']?(\d{10,16})["']?\s*\)?""", block)
    domain_match = re.search(r"""["']?myShopifyDomain["']?\s*:\s*["']([^"'\s,}]+)["']""", block)

    if not (shopify_id_match and signature_match and exp_match):
        raise WorkshopCoffeeMCPAuthError(
            "Could not find Smartrr shopifyId, signature, and exp in portal response."
        )

    return {
        "shopify_id": shopify_id_match.group(1),
        "signature": signature_match.group(1),
        "exp": _normalize_exp_ms(exp_match.group(1)),
        "shop_domain": domain_match.group(1) if domain_match else default_shop_domain,
    }


def load_session() -> dict[str, Any]:
    """Load credentials from session.json overlaid with environment variable defaults."""
    stored: dict[str, Any] = {}
    path = session_file_path()
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                stored = loaded
        except (OSError, ValueError):
            stored = {}

    return {
        "cookie": str(stored.get("cookie") or os.environ.get("WORKSHOP_COFFEE_COOKIE", "")).strip(),
        "shopify_id": str(stored.get("shopify_id") or os.environ.get("WORKSHOP_COFFEE_SHOPIFY_ID", "")).strip(),
        "signature": str(stored.get("signature") or os.environ.get("WORKSHOP_COFFEE_SIGNATURE", "")).strip(),
        "exp": _normalize_exp_ms(stored.get("exp") or os.environ.get("WORKSHOP_COFFEE_EXP")),
        "store_url": str(stored.get("store_url") or os.environ.get("WORKSHOP_COFFEE_STORE_URL", DEFAULT_STORE_URL)).strip().rstrip("/"),
        "shop_domain": str(stored.get("shop_domain") or os.environ.get("WORKSHOP_COFFEE_SHOP_DOMAIN", DEFAULT_SHOP_DOMAIN)).strip(),
        "portal_path": str(stored.get("portal_path") or os.environ.get("WORKSHOP_COFFEE_PORTAL_PATH", DEFAULT_PORTAL_PATH)).strip(),
        "api_base_url": str(stored.get("api_base_url") or os.environ.get("WORKSHOP_COFFEE_API_BASE_URL", DEFAULT_API_BASE_URL)).strip().rstrip("/"),
        "country_code": str(stored.get("country_code") or os.environ.get("WORKSHOP_COFFEE_COUNTRY_CODE", DEFAULT_COUNTRY_CODE)).strip().upper(),
        "last_renewed_at": stored.get("last_renewed_at"),
    }


def save_session(data: dict[str, Any]) -> Path:
    """Persist session data to /data/session.json with 0600 permissions."""
    path = session_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(path)
    return path


def normalize_selling_plan_gid(value: str | int) -> str:
    text = str(value).strip()
    return text if text.startswith("gid://") else f"gid://shopify/SellingPlan/{text}"


def normalize_variant_gid(value: str | int) -> str:
    text = str(value).strip()
    return text if text.startswith("gid://") else f"gid://shopify/ProductVariant/{text}"


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _summarize_subscription(raw: dict[str, Any], country_code: str, horizon_days: int = 90) -> dict[str, Any]:
    sub_id = str(raw.get("id") or "")
    status = str(raw.get("purchaseStateStatus") or raw.get("status") or "UNKNOWN").upper()
    currency = str(raw.get("currency") or "GBP").upper()
    unpause_raw = raw.get("unpauseDate")
    unpause_d = parse_iso_date(unpause_raw)

    items: list[dict[str, Any]] = []
    total_price = 0.0
    has_price = False
    for li in raw.get("stLineItems") or []:
        if not isinstance(li, dict) or li.get("deletedAt"):
            continue
        vnt = li.get("vnt") if isinstance(li.get("vnt"), dict) else {}
        title = li.get("title") or li.get("purchasableName") or vnt.get("purchasableName") or "Workshop Coffee"
        variant = li.get("variantTitle") or li.get("purchasableVariantName") or vnt.get("purchasableVariantName") or ""
        if variant == "Default Title":
            variant = ""
        qty = int(li.get("quantity") or 1)
        unit = _safe_float(li.get("price"))
        if unit is None:
            for pp in vnt.get("presentmentPrices") or []:
                if isinstance(pp, dict) and pp.get("priceCurrency") == currency:
                    if country_code and pp.get("priceCountry") == country_code:
                        unit = _safe_float(pp.get("price"))
                        break
                    if unit is None:
                        unit = _safe_float(pp.get("price"))
        line_total = round(unit * qty, 2) if unit is not None else None
        if line_total is not None:
            total_price += line_total
            has_price = True
        items.append(
            {
                "id": str(li.get("id") or ""),
                "title": str(title),
                "variant_title": str(variant),
                "display_name": f"{title} ({variant})" if variant else str(title),
                "quantity": qty,
                "unit_price": unit,
                "total_price": line_total,
                "is_add_on": bool(li.get("isAddOn", False)),
                "variant_gid": str(vnt.get("shopifyId") or li.get("variantId") or ""),
                "selling_plan_id": str(li.get("sellingPlanId") or ""),
            }
        )

    sched = project_subscription_schedule(
        raw.get("schedule") if isinstance(raw.get("schedule"), dict) else None,
        status=status,
        unpause_date=unpause_raw,
        horizon_days=horizon_days,
    )
    primary = next((i for i in items if not i["is_add_on"]), items[0] if items else None)
    return {
        "id": sub_id,
        "status": status,
        "summary_name": primary["display_name"] if primary else f"Subscription {sub_id[:8]}",
        "frequency_label": sched["frequency_label"],
        "price": round(total_price, 2) if has_price else None,
        "currency": currency,
        "unpause_date": unpause_d.isoformat() if unpause_d else None,
        "selling_plan_id": str(raw.get("sellingPlanId") or ""),
        "next_billing_date": sched["next_billing_date"],
        "next_dispatch_date": sched["next_dispatch_date"],
        "next_estimated_delivery_date": sched["next_estimated_delivery_date"],
        "upcoming_deliveries": sched["upcoming_deliveries"],
        "items": items,
    }


def _summarize_order(raw: dict[str, Any]) -> dict[str, Any]:
    order_id = str(raw.get("id") or raw.get("shopifyId") or "")
    name = str(raw.get("name") or raw.get("orderName") or order_id)
    order_date = parse_iso_date(raw.get("createdAt") or raw.get("processedAt") or raw.get("created_at"))
    tracking_numbers: list[str] = []
    tracking_urls: list[str] = []
    tracking_company: str | None = None
    for info in raw.get("trackingInfo") or []:
        if not isinstance(info, dict):
            continue
        tracking_company = tracking_company or info.get("trackingCompany")
        tracking_numbers.extend(str(x) for x in (info.get("trackingNumbers") or []) if x)
        tracking_urls.extend(str(x) for x in (info.get("trackingUrls") or []) if x)
    items: list[str] = []
    for li in raw.get("lineItems") or raw.get("orderLineItems") or raw.get("line_items") or []:
        if isinstance(li, dict) and (li.get("title") or li.get("name")):
            t = str(li.get("title") or li.get("name"))
            v = str(li.get("variantTitle") or li.get("variant_title") or "")
            items.append(f"{t} ({v})" if v and v != "Default Title" else t)
    return {
        "id": order_id,
        "name": name,
        "order_date": order_date.isoformat() if order_date else None,
        "roast_dispatch_date": next_working_day(order_date).isoformat() if order_date else None,
        "fulfillment_status": str(raw.get("fulfillmentStatus") or raw.get("fulfillment_status") or "UNFULFILLED").upper(),
        "financial_status": str(raw.get("financialStatus") or raw.get("financial_status") or "UNKNOWN").upper(),
        "items": items,
        "tracking_company": tracking_company,
        "tracking_numbers": tracking_numbers,
        "tracking_urls": tracking_urls,
    }


class WorkshopCoffeeMCPClient:
    """Async httpx client for Workshop Coffee's Smartrr portal API."""

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._http_client = http_client
        self._auth_lock = asyncio.Lock()

    def session_status(self) -> dict[str, Any]:
        """Return non-secret auth status."""
        s = load_session()
        now_ms = int(time.time() * 1000)
        exp = int(s["exp"] or 0)
        expires_at = datetime.fromtimestamp(exp / 1000, tz=timezone.utc).isoformat() if exp else None
        hours_left = round((exp - now_ms) / 3_600_000, 1) if exp else None
        has_sig = bool(s["shopify_id"] and s["signature"] and exp > 0)
        has_cookie = bool(s["cookie"])
        return {
            "configured": has_cookie or has_sig,
            "auto_renew": has_cookie,
            "shop_domain": s["shop_domain"],
            "signature_expires_at": expires_at,
            "signature_expires_in_hours": hours_left,
            "signature_expired": bool(exp and exp <= now_ms),
            "last_renewed_at": s.get("last_renewed_at"),
        }

    def _needs_refresh(self, s: dict[str, Any]) -> bool:
        if not (s["shopify_id"] and s["signature"] and s["exp"]):
            return True
        now_ms = int(time.time() * 1000)
        return (int(s["exp"]) - now_ms) <= (DEFAULT_RENEW_LEEWAY_SECONDS * 1000)

    def _headers(self, s: dict[str, Any]) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": DEFAULT_USER_AGENT,
            HEADER_SHOP_DOMAIN: s["shop_domain"],
            HEADER_CUSTOMER_ID: s["shopify_id"],
            HEADER_SIGNATURE: s["signature"],
            HEADER_EXPIRATION: str(s["exp"]),
        }

    async def refresh_signature(self, *, force: bool = False) -> dict[str, Any]:
        """Refresh the 10-day Smartrr signature using the stored Shopify cookie."""
        async with self._auth_lock:
            s = load_session()
            if not force and not self._needs_refresh(s):
                return self.session_status()
            if not s["cookie"]:
                now_ms = int(time.time() * 1000)
                if not (s["shopify_id"] and s["signature"] and s["exp"] > now_ms):
                    raise WorkshopCoffeeMCPAuthError(
                        "No valid cookie or unexpired Smartrr signature configured. "
                        "Call workshop_coffee_update_credentials or set env vars."
                    )
                return self.session_status()

            portal_path = s["portal_path"] if s["portal_path"].startswith("/") else f"/{s['portal_path']}"
            url = f"{s['store_url']}{portal_path}?country={s['country_code']}"
            headers = {
                "Accept": "text/html,application/xhtml+xml",
                "Cookie": s["cookie"],
                "User-Agent": DEFAULT_USER_AGENT,
            }
            if self._http_client is not None:
                resp = await self._http_client.get(url, headers=headers, follow_redirects=False)
            else:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.get(url, headers=headers, follow_redirects=False)

            if resp.status_code in (301, 302, 303, 307, 308, 401, 403):
                raise WorkshopCoffeeMCPAuthError(
                    f"Shopify session cookie expired or rejected (HTTP {resp.status_code})."
                )
            if resp.status_code >= 400:
                raise WorkshopCoffeeMCPError(f"Portal fetch failed (HTTP {resp.status_code}).")

            parsed = parse_portal_validation(resp.text, default_shop_domain=s["shop_domain"])
            s.update(
                {
                    "shopify_id": parsed["shopify_id"],
                    "signature": parsed["signature"],
                    "exp": parsed["exp"],
                    "shop_domain": parsed["shop_domain"],
                    "last_renewed_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            save_session(s)
            return self.session_status()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        retry_on_auth: bool = True,
    ) -> Any:
        s = load_session()
        if self._needs_refresh(s):
            await self.refresh_signature(force=False)
            s = load_session()

        url = f"{s['api_base_url']}{path}"
        headers = self._headers(s)
        if self._http_client is not None:
            resp = await self._http_client.request(method, url, headers=headers, params=params, json=json_body)
        else:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.request(method, url, headers=headers, params=params, json=json_body)

        if resp.status_code == 401 or "Expired Auth" in resp.text:
            if retry_on_auth and s["cookie"]:
                await self.refresh_signature(force=True)
                return await self.request(
                    method, path, params=params, json_body=json_body, retry_on_auth=False
                )
            raise WorkshopCoffeeMCPAuthError("Smartrr API rejected authentication.")
        if resp.status_code >= 400:
            raise WorkshopCoffeeMCPError(
                f"Smartrr API error (HTTP {resp.status_code}): {resp.text[:250]}"
            )
        return resp.json() if resp.text else {}

    async def get_subscriptions(self, horizon_days: int = 90) -> list[dict[str, Any]]:
        s = load_session()
        raw = await self.request("GET", "/purchase-state")
        items = raw if isinstance(raw, list) else (raw.get("purchaseStates") or raw.get("data") or [])
        return [
            _summarize_subscription(ps, s["country_code"], horizon_days=horizon_days)
            for ps in items
            if isinstance(ps, dict)
        ]

    async def get_orders(self, year: int | None = None) -> list[dict[str, Any]]:
        today = date.today()
        yr = year or today.year
        raw = await self.request(
            "GET",
            "/orders-history",
            params={"filterLike[year]": str(yr), "pageNumber": "0", "pageSize": "250"},
        )
        items = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        orders = [_summarize_order(o) for o in items if isinstance(o, dict)]
        orders.sort(key=lambda o: o.get("order_date") or "", reverse=True)
        return orders

    async def get_degas_status(self, roast_profile: str = "auto") -> dict[str, Any]:
        orders = await self.get_orders()
        latest = orders[0] if orders else None
        roast_date = parse_iso_date(latest.get("roast_dispatch_date") or latest.get("order_date")) if latest else None
        hint = " ".join(latest.get("items") or []) if latest else ""
        profile = detect_roast_profile(hint, roast_profile)
        return compute_degas_status(roast_date=roast_date, roast_profile=profile)

    async def get_available_plans(self) -> Any:
        return await self.request("GET", "/get-all-configs", params={"cache": "true", "enablement": "false"})

    async def get_addresses(self) -> Any:
        return await self.request("GET", "/addresses")

    async def skip_delivery(self, subscription_id: str, delivery_date: str) -> Any:
        dt = parse_iso_datetime(delivery_date)
        iso = to_utc_iso(dt) if dt else delivery_date
        return await self.request("PUT", f"/purchase-state/{subscription_id}/skip", json_body={"date": iso})

    async def unskip_delivery(self, subscription_id: str, delivery_date: str) -> Any:
        dt = parse_iso_datetime(delivery_date)
        iso = to_utc_iso(dt) if dt else delivery_date
        return await self.request("PUT", f"/purchase-state/{subscription_id}/unskip", json_body={"date": iso})

    async def pause_subscription(self, subscription_id: str, unpause_date: str | None = None) -> Any:
        iso: str | None = None
        if unpause_date:
            dt = parse_iso_datetime(unpause_date)
            iso = to_utc_iso(dt) if dt else unpause_date
        return await self.request("PUT", f"/purchase-state/{subscription_id}/pause", json_body={"unpauseDate": iso})

    async def resume_subscription(self, subscription_id: str) -> Any:
        return await self.request("PUT", f"/purchase-state/{subscription_id}/activate", json_body={})

    async def send_now(self, subscription_id: str, target_date: str | None = None) -> Any:
        if target_date:
            dt = parse_iso_datetime(target_date)
            iso = to_utc_iso(dt) if dt else target_date
        else:
            iso = to_utc_iso(datetime.now(timezone.utc))
        return await self.request("PUT", f"/purchase-state/{subscription_id}/send-now", json_body={"date": iso})

    async def set_next_date(self, subscription_id: str, next_date: str) -> Any:
        dt = parse_iso_datetime(next_date)
        if dt is None:
            raise ValueError(f"Invalid next_date: {next_date}")
        return await self.request(
            "PUT",
            f"/purchase-state/{subscription_id}/next-billing-date",
            json_body={"nextShipmentDate": to_utc_iso(dt)},
        )

    async def change_frequency(self, subscription_id: str, selling_plan_id: str) -> Any:
        return await self.request(
            "PUT",
            f"/purchase-state/{subscription_id}/selling-plan",
            json_body={"sellingPlanId": normalize_selling_plan_gid(selling_plan_id)},
        )

    async def swap_item(
        self,
        subscription_id: str,
        line_item_id: str,
        variant_id: str,
        *,
        quantity: int = 1,
        selling_plan_id: str | None = None,
        skd_idx: int | None = None,
    ) -> Any:
        s = load_session()
        return await self.request(
            "POST",
            f"/purchase-state/{subscription_id}/line-item/{line_item_id}/swap",
            json_body={
                "quantity": int(quantity),
                "variantId": normalize_variant_gid(variant_id),
                "sellingPlanId": normalize_selling_plan_gid(selling_plan_id) if selling_plan_id else None,
                "skdIdx": skd_idx,
                "countryCode": s["country_code"],
            },
        )
