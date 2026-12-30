"""Async Smartrr API client with Shopify portal auto-renewal for Workshop Coffee."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import html
import json
import logging
import re
import time
from typing import Any

import aiohttp

from .const import (
    AUTH_MODE_COOKIE,
    AUTH_MODE_SIGNATURE,
    DEFAULT_API_BASE_URL,
    DEFAULT_CATALOG_CACHE_SECONDS,
    DEFAULT_COUNTRY_CODE,
    DEFAULT_PORTAL_PATH,
    DEFAULT_RENEW_LEEWAY_SECONDS,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_SHOP_DOMAIN,
    DEFAULT_STOREFRONT_API_VERSION,
    DEFAULT_STORE_URL,
    DEFAULT_USER_AGENT,
    HEADER_CUSTOMER_ID,
    HEADER_EXPIRATION,
    HEADER_SHOP_DOMAIN,
    HEADER_SIGNATURE,
)
from .models import (
    build_snapshot,
    normalize_selling_plan_gid,
    normalize_variant_gid,
)
from .schedule import to_utc_iso

_LOGGER = logging.getLogger(__name__)


class WorkshopCoffeeError(Exception):
    """Base exception for Workshop Coffee API errors."""


class WorkshopCoffeeAuthError(WorkshopCoffeeError):
    """Raised when Shopify session or Smartrr portal signature is invalid or expired."""


class WorkshopCoffeeConnectionError(WorkshopCoffeeError):
    """Raised when network or server errors prevent talking to Shopify or Smartrr."""


def parse_portal_validation(
    raw_text: str,
    *,
    default_shop_domain: str = DEFAULT_SHOP_DOMAIN,
) -> dict[str, Any]:
    """Extract Smartrr portal validation dict from HTML, JS snippet, or JSON.

    Supports:
    - Full HTML / view-source of /pages/manage-subscriptions
    - Pasted `validation: { ... }` JS snippet
    - Plain JSON object containing shopifyId, signature, exp, myShopifyDomain
    """
    if not raw_text or not isinstance(raw_text, str):
        raise WorkshopCoffeeAuthError("Empty portal validation input")

    text = html.unescape(raw_text.strip())

    # 1. Try direct JSON object first
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                target = obj.get("validation") if isinstance(obj.get("validation"), dict) else obj
                if target.get("shopifyId") and target.get("signature") and target.get("exp"):
                    return {
                        "shopify_id": str(target["shopifyId"]).strip(),
                        "signature": str(target["signature"]).strip(),
                        "exp": int(target["exp"]),
                        "shop_domain": str(target.get("myShopifyDomain") or default_shop_domain).strip(),
                    }
        except (ValueError, TypeError):
            pass

    # 2. Scope search to validation block when full HTML is provided
    block = text
    idx = text.find("smartrr.account.initialize")
    if idx != -1:
        block = text[idx : idx + 2500]
    val_idx = block.find("validation")
    if val_idx != -1:
        block = block[val_idx : val_idx + 1200]

    # Check explicit logged-out sentinel
    if "hasSignature: false" in block and "signature:" not in block:
        raise WorkshopCoffeeAuthError(
            "Portal page is logged out (hasSignature: false). Please refresh your Shopify login."
        )

    shopify_id_match = re.search(
        r"""["']?shopifyId["']?\s*:\s*["']?(\d+)["']?""",
        block,
    )
    signature_match = re.search(
        r"""["']?signature["']?\s*:\s*["']([^"'\s,}]+)["']""",
        block,
    )
    exp_match = re.search(
        r"""["']?exp["']?\s*:\s*(?:Number\s*\(\s*)?["']?(\d{10,16})["']?\s*\)?""",
        block,
    )
    domain_match = re.search(
        r"""["']?myShopifyDomain["']?\s*:\s*["']([^"'\s,}]+)["']""",
        block,
    )

    if not (shopify_id_match and signature_match and exp_match):
        raise WorkshopCoffeeAuthError(
            "Could not find Smartrr shopifyId, signature, and exp in the portal response."
        )

    return {
        "shopify_id": shopify_id_match.group(1),
        "signature": signature_match.group(1),
        "exp": int(exp_match.group(1)),
        "shop_domain": domain_match.group(1) if domain_match else default_shop_domain,
    }


def _extract_storefront_token(html_text: str) -> str | None:
    """Extract the public Shopify Storefront API access token from portal HTML."""
    if not html_text:
        return None
    match = re.search(r'"accessToken"\s*:\s*"([a-f0-9]{32})"', html_text)
    return match.group(1) if match else None


def _normalize_exp_ms(exp: int | str) -> int:
    val = int(exp)
    # Convert seconds to milliseconds if a 10-digit unix timestamp was supplied
    return val * 1000 if val < 10_000_000_000 else val


class WorkshopCoffeeClient:
    """Async aiohttp client for Workshop Coffee's Smartrr customer portal API."""

    def __init__(
        self,
        *,
        auth_mode: str = AUTH_MODE_COOKIE,
        cookie: str | None = None,
        shopify_id: str | None = None,
        signature: str | None = None,
        exp: int | str | None = None,
        store_url: str = DEFAULT_STORE_URL,
        shop_domain: str = DEFAULT_SHOP_DOMAIN,
        portal_path: str = DEFAULT_PORTAL_PATH,
        api_base_url: str = DEFAULT_API_BASE_URL,
        country_code: str = DEFAULT_COUNTRY_CODE,
        renew_leeway_seconds: int = DEFAULT_RENEW_LEEWAY_SECONDS,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self.auth_mode = auth_mode if auth_mode in {AUTH_MODE_COOKIE, AUTH_MODE_SIGNATURE} else AUTH_MODE_COOKIE
        self._cookie = (cookie or "").strip()
        self._shopify_id = str(shopify_id).strip() if shopify_id else ""
        self._signature = (signature or "").strip()
        self._exp = _normalize_exp_ms(exp) if exp else 0
        self.store_url = store_url.rstrip("/")
        self.shop_domain = shop_domain.strip()
        self.portal_path = portal_path if portal_path.startswith("/") else f"/{portal_path}"
        self.api_base_url = api_base_url.rstrip("/")
        self.country_code = country_code.strip().upper() or DEFAULT_COUNTRY_CODE
        self.renew_leeway_seconds = renew_leeway_seconds

        self._external_session = session is not None
        self._session = session
        self._auth_lock = asyncio.Lock()
        self._last_renewed_at: str | None = None
        self._storefront_token: str | None = None
        self._catalog_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=DEFAULT_REQUEST_TIMEOUT)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def async_close(self) -> None:
        """Close the underlying aiohttp session if owned by this client."""
        if not self._external_session and self._session is not None and not self._session.closed:
            await self._session.close()

    def credentials_info(self) -> dict[str, Any]:
        """Return non-secret session metadata (safe for HA sensors/diagnostics)."""
        now_ms = int(time.time() * 1000)
        expires_iso: str | None = None
        expires_in_hours: float | None = None
        is_expired = False
        if self._exp > 0:
            exp_dt = datetime.fromtimestamp(self._exp / 1000, tz=timezone.utc)
            expires_iso = exp_dt.isoformat()
            diff_sec = (self._exp - now_ms) / 1000
            expires_in_hours = round(diff_sec / 3600, 1)
            is_expired = diff_sec <= 0
        return {
            "auth_mode": self.auth_mode,
            "auto_renew": self.auth_mode == AUTH_MODE_COOKIE and bool(self._cookie),
            "shop_domain": self.shop_domain,
            "signature_expires_at": expires_iso,
            "signature_expires_in_hours": expires_in_hours,
            "signature_expired": is_expired,
            "last_renewed_at": self._last_renewed_at,
        }

    def _signature_needs_refresh(self) -> bool:
        if not (self._shopify_id and self._signature and self._exp > 0):
            return True
        now_ms = int(time.time() * 1000)
        return (self._exp - now_ms) <= (self.renew_leeway_seconds * 1000)

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": DEFAULT_USER_AGENT,
            HEADER_SHOP_DOMAIN: self.shop_domain,
            HEADER_CUSTOMER_ID: self._shopify_id,
            HEADER_SIGNATURE: self._signature,
            HEADER_EXPIRATION: str(self._exp),
        }

    async def async_refresh_signature(self, *, force: bool = False) -> dict[str, Any]:
        """Fetch /pages/manage-subscriptions with the Shopify cookie to mint a fresh 10-day signature."""
        async with self._auth_lock:
            if not force and not self._signature_needs_refresh():
                return self.credentials_info()

            if self.auth_mode != AUTH_MODE_COOKIE or not self._cookie:
                if self._signature_needs_refresh():
                    now_ms = int(time.time() * 1000)
                    if self._exp <= now_ms:
                        raise WorkshopCoffeeAuthError(
                            "Smartrr portal signature has expired. Please re-authenticate."
                        )
                return self.credentials_info()

            url = f"{self.store_url}{self.portal_path}?country={self.country_code}"
            session = await self._get_session()
            try:
                async with session.get(
                    url,
                    headers={
                        "Accept": "text/html,application/xhtml+xml",
                        "Cookie": self._cookie,
                        "User-Agent": DEFAULT_USER_AGENT,
                    },
                    allow_redirects=False,
                ) as resp:
                    if resp.status in (301, 302, 303, 307, 308):
                        raise WorkshopCoffeeAuthError(
                            "Shopify session cookie expired (redirected to login)."
                        )
                    if resp.status == 401 or resp.status == 403:
                        raise WorkshopCoffeeAuthError(
                            f"Shopify portal rejected session cookie (HTTP {resp.status})."
                        )
                    if resp.status >= 400:
                        raise WorkshopCoffeeConnectionError(
                            f"Failed to fetch portal page (HTTP {resp.status})."
                        )
                    body = await resp.text()
            except aiohttp.ClientError as err:
                raise WorkshopCoffeeConnectionError(
                    f"Network error contacting Workshop Coffee portal: {err}"
                ) from err

            if "/customer_authentication/login" in body and "hasSignature: true" not in body:
                raise WorkshopCoffeeAuthError(
                    "Shopify session cookie is invalid or expired (login redirect in page)."
                )

            parsed = parse_portal_validation(body, default_shop_domain=self.shop_domain)
            token = _extract_storefront_token(body)
            if token:
                self._storefront_token = token
            self._shopify_id = parsed["shopify_id"]
            self._signature = parsed["signature"]
            self._exp = _normalize_exp_ms(parsed["exp"])
            self.shop_domain = parsed["shop_domain"]
            self._last_renewed_at = datetime.now(timezone.utc).isoformat()
            _LOGGER.debug(
                "Refreshed Smartrr portal signature for %s (exp=%s)",
                self.shop_domain,
                self._exp,
            )
            return self.credentials_info()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        retry_on_auth: bool = True,
    ) -> Any:
        if self._signature_needs_refresh():
            await self.async_refresh_signature(force=False)

        url = f"{self.api_base_url}{path}"
        session = await self._get_session()
        try:
            async with session.request(
                method,
                url,
                headers=self._auth_headers(),
                params=params,
                json=json_body,
            ) as resp:
                text = await resp.text()
                if resp.status == 401 or "Expired Auth" in text:
                    if retry_on_auth and self.auth_mode == AUTH_MODE_COOKIE and self._cookie:
                        await self.async_refresh_signature(force=True)
                        return await self._request(
                            method,
                            path,
                            params=params,
                            json_body=json_body,
                            retry_on_auth=False,
                        )
                    raise WorkshopCoffeeAuthError(
                        "Smartrr API rejected authentication (signature expired or invalid)."
                    )
                if resp.status >= 500:
                    raise WorkshopCoffeeConnectionError(
                        f"Smartrr API server error (HTTP {resp.status}): {text[:200]}"
                    )
                if resp.status >= 400:
                    raise WorkshopCoffeeError(
                        f"Smartrr API error (HTTP {resp.status}): {text[:200]}"
                    )
                if not text:
                    return {}
                try:
                    return json.loads(text)
                except ValueError as err:
                    raise WorkshopCoffeeError(
                        f"Invalid JSON from Smartrr API: {text[:200]}"
                    ) from err
        except aiohttp.ClientError as err:
            raise WorkshopCoffeeConnectionError(
                f"Network error contacting Smartrr API: {err}"
            ) from err

    # --- Read endpoints ---

    async def async_get_session(self) -> dict[str, Any]:
        """Verify credentials and return customer relationship & org info."""
        data = await self._request("GET", "/auth/session")
        return data if isinstance(data, dict) else {}

    async def async_get_purchase_states(self) -> list[dict[str, Any]]:
        """Fetch all subscription purchase states."""
        data = await self._request("GET", "/purchase-state")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("purchaseStates", "data", "items"):
                if isinstance(data.get(key), list):
                    return data[key]
        return []

    async def async_get_orders_history(self, year: int | None = None) -> list[dict[str, Any]]:
        """Fetch orders history for a given year (defaults to current + previous year)."""
        today = date.today()
        years = [year] if year else ([today.year, today.year - 1] if today.month <= 3 else [today.year])
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        for yr in years:
            data = await self._request(
                "GET",
                "/orders-history",
                params={
                    "filterLike[year]": str(yr),
                    "pageNumber": "0",
                    "pageSize": "250",
                },
            )
            items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict):
                        oid = str(item.get("id") or item.get("name") or "")
                        if oid and oid not in seen_ids:
                            seen_ids.add(oid)
                            collected.append(item)
            if not year and len(collected) > 0 and yr == today.year and today.month > 3:
                break

        if not collected and not year:
            fallback = await self._request(
                "GET",
                "/orders",
                params={"pageNumber": "0", "pageSize": "25"},
            )
            items = (
                fallback.get("data")
                if isinstance(fallback, dict)
                else (fallback if isinstance(fallback, list) else [])
            )
            if isinstance(items, list):
                collected = [i for i in items if isinstance(i, dict)]
        return collected

    async def async_get_all_configs(self) -> Any:
        """Fetch selling plans and portal configuration."""
        return await self._request(
            "GET",
            "/get-all-configs",
            params={"cache": "true", "enablement": "false"},
        )

    async def async_get_addresses(self) -> list[dict[str, Any]]:
        """Fetch saved customer shipping addresses."""
        data = await self._request("GET", "/addresses")
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("addresses"), list):
            return data["addresses"]
        return []

    async def async_get_loyalty(self) -> dict[str, Any]:
        """Fetch Smartrr loyalty program config and redeemable incentives."""
        try:
            data = await self._request("GET", "/loyalty")
            return data if isinstance(data, dict) else {}
        except WorkshopCoffeeError as err:
            _LOGGER.debug("Could not fetch loyalty config: %s", err)
            return {}

    async def async_ensure_storefront_token(self) -> str | None:
        """Fetch the public Shopify Storefront access token from the portal HTML."""
        if self._storefront_token:
            return self._storefront_token
        url = f"{self.store_url}{self.portal_path}?country={self.country_code}"
        headers = {
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": DEFAULT_USER_AGENT,
        }
        if self._cookie:
            headers["Cookie"] = self._cookie
        session = await self._get_session()
        try:
            async with session.get(
                url,
                headers=headers,
                allow_redirects=True,
            ) as resp:
                if resp.status >= 400:
                    _LOGGER.debug(
                        "Storefront portal HTML returned HTTP %s (has_cookie=%s)",
                        resp.status,
                        bool(self._cookie),
                    )
                    return None
                body = await resp.text()
        except aiohttp.ClientError as err:
            _LOGGER.debug("Could not fetch storefront HTML for token: %s", err)
            return None
        token = _extract_storefront_token(body)
        if token:
            self._storefront_token = token
        else:
            _LOGGER.debug("Storefront accessToken not found in portal HTML")
        return token

    async def async_fetch_variant_catalog(
        self, variant_gids: list[str]
    ) -> dict[str, dict[str, Any]]:
        """Enrich Shopify ProductVariant GIDs using the public Storefront GraphQL API."""
        now = time.monotonic()
        unique_gids = list(
            dict.fromkeys(normalize_variant_gid(g) for g in variant_gids if g)
        )
        if not unique_gids:
            return {}

        result: dict[str, dict[str, Any]] = {}
        missing: list[str] = []
        for gid in unique_gids:
            cached = self._catalog_cache.get(gid)
            if cached and (now - cached[0]) < DEFAULT_CATALOG_CACHE_SECONDS:
                result[gid] = cached[1]
            else:
                missing.append(gid)

        if not missing:
            return result

        token = await self.async_ensure_storefront_token()
        if not token:
            return result

        query = """
        query($ids: [ID!]!) {
          nodes(ids: $ids) {
            ... on ProductVariant {
              id
              title
              image { url }
              price { amount currencyCode }
              product {
                id
                title
                handle
                productType
                onlineStoreUrl
                featuredImage { url }
                variants(first: 25) {
                  nodes {
                    id
                    title
                    availableForSale
                    price { amount currencyCode }
                  }
                }
              }
            }
          }
        }
        """
        gql_url = f"{self.store_url}/api/{DEFAULT_STOREFRONT_API_VERSION}/graphql.json"
        session = await self._get_session()
        try:
            async with session.request(
                "POST",
                gql_url,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "X-Shopify-Storefront-Access-Token": token,
                    "User-Agent": DEFAULT_USER_AGENT,
                },
                json={"query": query, "variables": {"ids": missing}},
            ) as resp:
                if resp.status >= 400:
                    _LOGGER.debug(
                        "Storefront GraphQL returned HTTP %s", resp.status
                    )
                    return result
                text = await resp.text()
            payload = json.loads(text)
        except (aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Storefront GraphQL lookup failed: %s", err)
            return result

        nodes = (payload.get("data") or {}).get("nodes") if isinstance(payload, dict) else None
        if not isinstance(nodes, list):
            return result

        fetched_at = time.monotonic()
        for node in nodes:
            if not isinstance(node, dict) or not node.get("id"):
                continue
            gid = str(node["id"])
            product = node.get("product") if isinstance(node.get("product"), dict) else {}
            variant_img = (node.get("image") or {}).get("url") if isinstance(node.get("image"), dict) else None
            prod_img = (
                (product.get("featuredImage") or {}).get("url")
                if isinstance(product.get("featuredImage"), dict)
                else None
            )
            price_obj = node.get("price") if isinstance(node.get("price"), dict) else {}
            raw_siblings = (
                ((product.get("variants") or {}).get("nodes"))
                if isinstance(product.get("variants"), dict)
                else []
            )
            siblings: list[dict[str, Any]] = []
            for sv in raw_siblings or []:
                if not isinstance(sv, dict) or not sv.get("id"):
                    continue
                sv_price = sv.get("price") if isinstance(sv.get("price"), dict) else {}
                try:
                    sv_amount = round(float(sv_price["amount"]), 2) if sv_price.get("amount") is not None else None
                except (TypeError, ValueError):
                    sv_amount = None
                siblings.append(
                    {
                        "id": str(sv["id"]),
                        "numeric_id": str(sv["id"]).rsplit("/", 1)[-1],
                        "title": str(sv.get("title") or ""),
                        "available": bool(sv.get("availableForSale", True)),
                        "price": sv_amount,
                        "currency": str(sv_price.get("currencyCode") or "GBP").upper(),
                    }
                )
            try:
                retail_price = (
                    round(float(price_obj["amount"]), 2)
                    if price_obj.get("amount") is not None
                    else None
                )
            except (TypeError, ValueError):
                retail_price = None

            entry = {
                "variant_gid": gid,
                "variant_title": str(node.get("title") or ""),
                "product_id": str(product.get("id") or ""),
                "product_title": str(product.get("title") or ""),
                "product_handle": str(product.get("handle") or ""),
                "product_type": str(product.get("productType") or ""),
                "product_url": str(product.get("onlineStoreUrl") or ""),
                "image_url": variant_img or prod_img or "",
                "retail_price": retail_price,
                "retail_currency": str(price_obj.get("currencyCode") or "GBP").upper(),
                "sibling_variants": siblings,
            }
            self._catalog_cache[gid] = (fetched_at, entry)
            result[gid] = entry
        return result

    async def async_fetch_snapshot(
        self,
        *,
        roast_profile: str = "auto",
        espresso_degas_days: int = 7,
        filter_degas_days: int = 5,
        delivery_working_days: int = 2,
        horizon_days: int = 90,
    ) -> dict[str, Any]:
        """Fetch all relevant data and assemble a normalized snapshot."""
        # Ensure signature is fresh before fanning out parallel calls
        if self._signature_needs_refresh():
            await self.async_refresh_signature(force=False)

        session_data, purchase_states = await asyncio.gather(
            self.async_get_session(),
            self.async_get_purchase_states(),
        )

        # Optional secondary reads degrade gracefully if an endpoint fails
        orders: list[dict[str, Any]] = []
        configs: Any = {}
        addresses: list[dict[str, Any]] = []
        loyalty: dict[str, Any] = {}

        results = await asyncio.gather(
            self.async_get_orders_history(),
            self.async_get_all_configs(),
            self.async_get_addresses(),
            self.async_get_loyalty(),
            return_exceptions=True,
        )
        if not isinstance(results[0], Exception):
            orders = results[0]
        else:
            _LOGGER.warning("Could not fetch orders history: %s", results[0])
        if not isinstance(results[1], Exception):
            configs = results[1]
        else:
            _LOGGER.debug("Could not fetch portal configs: %s", results[1])
        if not isinstance(results[2], Exception):
            addresses = results[2]
        else:
            _LOGGER.debug("Could not fetch addresses: %s", results[2])
        if not isinstance(results[3], Exception) and isinstance(results[3], dict):
            loyalty = results[3]

        # Collect Shopify ProductVariant GIDs for Storefront enrichment
        variant_gids: list[str] = []
        for ps in purchase_states:
            if not isinstance(ps, dict):
                continue
            for li in ps.get("stLineItems") or []:
                if isinstance(li, dict):
                    vnt = li.get("vnt") if isinstance(li.get("vnt"), dict) else {}
                    gid = vnt.get("shopifyId") or li.get("variantId")
                    if gid:
                        variant_gids.append(str(gid))
        for order in orders[:15]:
            if not isinstance(order, dict):
                continue
            for li in order.get("items") or order.get("lineItems") or []:
                if isinstance(li, dict):
                    vnt = li.get("vnt") if isinstance(li.get("vnt"), dict) else {}
                    gid = vnt.get("shopifyId") or li.get("variantId")
                    if gid:
                        variant_gids.append(str(gid))

        variant_catalog: dict[str, dict[str, Any]] = {}
        if variant_gids:
            try:
                variant_catalog = await self.async_fetch_variant_catalog(variant_gids)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Variant catalog enrichment skipped: %s", err)

        return build_snapshot(
            session_data=session_data,
            raw_purchase_states=purchase_states,
            raw_orders=orders,
            raw_configs=configs,
            raw_addresses=addresses,
            credentials_info=self.credentials_info(),
            raw_loyalty=loyalty,
            variant_catalog=variant_catalog,
            country_code=self.country_code,
            roast_profile_override=roast_profile,
            espresso_degas_days=espresso_degas_days,
            filter_degas_days=filter_degas_days,
            delivery_working_days=delivery_working_days,
            horizon_days=horizon_days,
        )

    # --- Write endpoints ---

    async def async_skip_delivery(self, subscription_id: str, target_date: str | date | datetime) -> Any:
        """Skip a scheduled delivery date."""
        iso_date = to_utc_iso(target_date) if isinstance(target_date, (date, datetime)) else str(target_date)
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/skip",
            json_body={"date": iso_date},
        )

    async def async_unskip_delivery(self, subscription_id: str, target_date: str | date | datetime) -> Any:
        """Unskip a previously skipped delivery date."""
        iso_date = to_utc_iso(target_date) if isinstance(target_date, (date, datetime)) else str(target_date)
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/unskip",
            json_body={"date": iso_date},
        )

    async def async_pause_subscription(
        self,
        subscription_id: str,
        unpause_date: str | date | datetime | None = None,
    ) -> Any:
        """Pause a subscription, optionally specifying an automatic resume date."""
        iso_unpause: str | None = None
        if unpause_date is not None and unpause_date != "":
            iso_unpause = (
                to_utc_iso(unpause_date)
                if isinstance(unpause_date, (date, datetime))
                else str(unpause_date)
            )
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/pause",
            json_body={"unpauseDate": iso_unpause},
        )

    async def async_resume_subscription(self, subscription_id: str) -> Any:
        """Activate / resume a paused subscription."""
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/activate",
            json_body={},
        )

    async def async_send_now(
        self,
        subscription_id: str,
        target_date: str | date | datetime | None = None,
    ) -> Any:
        """Trigger an immediate order/roast for the subscription."""
        if target_date is None:
            iso_date = to_utc_iso(datetime.now(timezone.utc))
        elif isinstance(target_date, (date, datetime)):
            iso_date = to_utc_iso(target_date)
        else:
            iso_date = str(target_date)
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/send-now",
            json_body={"date": iso_date},
        )

    async def async_set_next_date(
        self,
        subscription_id: str,
        next_date: str | date | datetime,
    ) -> Any:
        """Reschedule the next billing / shipment date."""
        iso_date = to_utc_iso(next_date) if isinstance(next_date, (date, datetime)) else str(next_date)
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/next-billing-date",
            json_body={"nextShipmentDate": iso_date},
        )

    async def async_change_frequency(self, subscription_id: str, selling_plan_id: str | int) -> Any:
        """Change the subscription delivery frequency via sellingPlanId."""
        return await self._request(
            "PUT",
            f"/purchase-state/{subscription_id}/selling-plan",
            json_body={"sellingPlanId": normalize_selling_plan_gid(selling_plan_id)},
        )

    async def async_swap_item(
        self,
        subscription_id: str,
        line_item_id: str,
        variant_id: str | int,
        *,
        quantity: int = 1,
        selling_plan_id: str | int | None = None,
        skd_idx: int | None = None,
    ) -> Any:
        """Swap a coffee line item for another product variant."""
        payload: dict[str, Any] = {
            "quantity": int(quantity),
            "variantId": normalize_variant_gid(variant_id),
            "sellingPlanId": normalize_selling_plan_gid(selling_plan_id) if selling_plan_id else None,
            "skdIdx": skd_idx,
            "countryCode": self.country_code,
        }
        return await self._request(
            "POST",
            f"/purchase-state/{subscription_id}/line-item/{line_item_id}/swap",
            json_body=payload,
        )
