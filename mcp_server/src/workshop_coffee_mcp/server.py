"""Self-hosted Streamable HTTP MCP server for Workshop Coffee (Smartrr)."""

from __future__ import annotations

import hmac
import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from .client import (
    DEFAULT_SHOP_DOMAIN,
    WorkshopCoffeeMCPAuthError,
    WorkshopCoffeeMCPClient,
    load_session,
    parse_portal_validation,
    save_session,
)

client = WorkshopCoffeeMCPClient()

allowed_hosts_env = os.environ.get(
    "WORKSHOP_COFFEE_MCP_ALLOWED_HOSTS",
    "127.0.0.1:*,localhost:*,mcp-workshop-coffee:*",
)
allowed_hosts = [h.strip() for h in allowed_hosts_env.split(",") if h.strip()]

mcp = FastMCP(
    "workshop-coffee",
    host=os.environ.get("WORKSHOP_COFFEE_MCP_HOST", "0.0.0.0"),
    port=int(os.environ.get("WORKSHOP_COFFEE_MCP_PORT", "8105")),
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
    ),
)


@mcp.custom_route("/health", methods=["GET"])
@mcp.custom_route("/healthz", methods=["GET"])
async def health(_request: Request) -> JSONResponse:
    """Unauthenticated health probe for container orchestration."""
    status = client.session_status()
    return JSONResponse({"status": "ok", **status})


# --- Read tools ---


@mcp.tool()
async def workshop_coffee_status() -> dict[str, Any]:
    """Check auth/session status and return an overview of active coffee subscriptions."""
    status = client.session_status()
    if not status["configured"]:
        return {
            **status,
            "authenticated": False,
            "message": "Not configured. Set env vars or call workshop_coffee_update_credentials.",
        }
    try:
        subs = await client.get_subscriptions(horizon_days=30)
        degas = await client.get_degas_status()
        loyalty = await client.get_loyalty()
        stats = await client.get_lifetime_stats()
    except WorkshopCoffeeMCPAuthError as err:
        return {**status, "authenticated": False, "error": str(err)}
    return {
        **client.session_status(),
        "authenticated": True,
        "subscription_count": len(subs),
        "primary_subscription": subs[0] if subs else None,
        "degas": degas,
        "loyalty": loyalty,
        "lifetime_orders": stats.get("lifetime_orders"),
        "lifetime_spend": stats.get("lifetime_spend"),
    }


@mcp.tool()
async def workshop_coffee_list_subscriptions(horizon_days: int = 90) -> dict[str, Any]:
    """List all Workshop Coffee subscriptions with prices, frequencies, and next dates."""
    bounded = max(7, min(int(horizon_days), 365))
    subs = await client.get_subscriptions(horizon_days=bounded)
    return {"count": len(subs), "subscriptions": subs}


@mcp.tool()
async def workshop_coffee_upcoming_deliveries(horizon_days: int = 90) -> dict[str, Any]:
    """Return projected billing, dispatch, and Royal Mail 48h delivery dates."""
    bounded = max(7, min(int(horizon_days), 365))
    subs = await client.get_subscriptions(horizon_days=bounded)
    deliveries: list[dict[str, Any]] = []
    for sub in subs:
        for occ in sub.get("upcoming_deliveries") or []:
            deliveries.append(
                {
                    **occ,
                    "subscription_id": sub["id"],
                    "summary_name": sub["summary_name"],
                }
            )
    deliveries.sort(key=lambda x: x["billing_date"])
    return {"count": len(deliveries), "upcoming_deliveries": deliveries}


@mcp.tool()
async def workshop_coffee_order_history(year: int | None = None) -> dict[str, Any]:
    """Fetch past Workshop Coffee orders including fulfillment status and Royal Mail tracking."""
    orders = await client.get_orders(year=year)
    return {"count": len(orders), "orders": orders}


@mcp.tool()
async def workshop_coffee_available_plans() -> dict[str, Any]:
    """Fetch Smartrr portal configuration and available subscription selling plans."""
    configs = await client.get_available_plans()
    return {"configs": configs}


@mcp.tool()
async def workshop_coffee_degas_status(roast_profile: str = "auto") -> dict[str, Any]:
    """Return the degassing / peak brew window for the latest Workshop Coffee order."""
    return await client.get_degas_status(roast_profile=roast_profile)


@mcp.tool()
async def workshop_coffee_loyalty() -> dict[str, Any]:
    """Return Smartrr loyalty points balance, redeemable rewards, and estimated credit value."""
    return await client.get_loyalty()


@mcp.tool()
async def workshop_coffee_addresses() -> dict[str, Any]:
    """List saved customer shipping addresses from Smartrr."""
    addresses = await client.get_addresses()
    return {"addresses": addresses}


# --- Write tools (all dry-run unless confirm=True) ---


@mcp.tool()
async def workshop_coffee_skip_delivery(
    subscription_id: str,
    delivery_date: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Skip an upcoming delivery date. Dry-run preview unless confirm=True."""
    preview = {
        "action": "skip_delivery",
        "subscription_id": subscription_id,
        "delivery_date": delivery_date,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.skip_delivery(subscription_id, delivery_date)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_unskip_delivery(
    subscription_id: str,
    delivery_date: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Restore a previously skipped delivery date. Dry-run preview unless confirm=True."""
    preview = {
        "action": "unskip_delivery",
        "subscription_id": subscription_id,
        "delivery_date": delivery_date,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.unskip_delivery(subscription_id, delivery_date)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_pause_subscription(
    subscription_id: str,
    unpause_date: str | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Pause a subscription with optional resume date. Dry-run preview unless confirm=True."""
    preview = {
        "action": "pause_subscription",
        "subscription_id": subscription_id,
        "unpause_date": unpause_date,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.pause_subscription(subscription_id, unpause_date)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_resume_subscription(
    subscription_id: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Resume / activate a paused subscription. Dry-run preview unless confirm=True."""
    preview = {"action": "resume_subscription", "subscription_id": subscription_id}
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.resume_subscription(subscription_id)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_send_now(
    subscription_id: str,
    target_date: str | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Trigger an immediate order & roast (charges payment method). Dry-run unless confirm=True."""
    preview = {
        "action": "send_now",
        "subscription_id": subscription_id,
        "target_date": target_date,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.send_now(subscription_id, target_date)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_set_next_date(
    subscription_id: str,
    next_date: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Reschedule the next billing/shipment date. Dry-run preview unless confirm=True."""
    preview = {
        "action": "set_next_date",
        "subscription_id": subscription_id,
        "next_date": next_date,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.set_next_date(subscription_id, next_date)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_change_frequency(
    subscription_id: str,
    selling_plan_id: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Change delivery cadence via Shopify sellingPlanId. Dry-run preview unless confirm=True."""
    preview = {
        "action": "change_frequency",
        "subscription_id": subscription_id,
        "selling_plan_id": selling_plan_id,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.change_frequency(subscription_id, selling_plan_id)
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_swap_item(
    subscription_id: str,
    line_item_id: str,
    variant_id: str,
    quantity: int = 1,
    selling_plan_id: str | None = None,
    skd_idx: int | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Swap a subscription line item for another product variant. Dry-run unless confirm=True."""
    preview = {
        "action": "swap_item",
        "subscription_id": subscription_id,
        "line_item_id": line_item_id,
        "variant_id": variant_id,
        "quantity": quantity,
        "selling_plan_id": selling_plan_id,
        "skd_idx": skd_idx,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to execute."}
    result = await client.swap_item(
        subscription_id,
        line_item_id,
        variant_id,
        quantity=quantity,
        selling_plan_id=selling_plan_id,
        skd_idx=skd_idx,
    )
    return {"dry_run": False, "result": result}


@mcp.tool()
async def workshop_coffee_update_credentials(
    cookie: str | None = None,
    raw_validation: str | None = None,
    shopify_id: str | None = None,
    signature: str | None = None,
    exp: int | None = None,
    shop_domain: str | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Save Shopify Cookie or Smartrr portal signature to /data/session.json (0600). Dry-run unless confirm=True."""
    current = load_session()
    preview: dict[str, Any] = {
        "has_cookie": bool(cookie),
        "has_raw_validation": bool(raw_validation),
        "has_manual_signature": bool(shopify_id and signature and exp),
        "shop_domain": shop_domain or current["shop_domain"] or DEFAULT_SHOP_DOMAIN,
    }
    if not confirm:
        return {"dry_run": True, "preview": preview, "note": "Pass confirm=True to save."}

    if cookie:
        current["cookie"] = cookie.strip()
    if shop_domain:
        current["shop_domain"] = shop_domain.strip()
    if raw_validation:
        parsed = parse_portal_validation(raw_validation, default_shop_domain=current["shop_domain"])
        current.update(parsed)
    elif shopify_id and signature and exp:
        current["shopify_id"] = str(shopify_id).strip()
        current["signature"] = str(signature).strip()
        current["exp"] = int(exp) * 1000 if int(exp) < 10_000_000_000 else int(exp)

    saved_path = save_session(current)
    return {"dry_run": False, "saved_to": str(saved_path), "status": client.session_status()}


class _BearerAuthMiddleware:
    """Require Authorization: Bearer <token> on all routes except /health and /healthz."""

    _PUBLIC_PATHS = {"/health", "/healthz"}

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope.get("path") not in self._PUBLIC_PATHS:
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode("latin-1")
            scheme, _, provided = auth.partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(
                provided.strip(), self.token
            ):
                resp = JSONResponse({"error": "unauthorized"}, status_code=401)
                await resp(scope, receive, send)
                return
        await self.app(scope, receive, send)


def main() -> None:
    api_token = os.environ.get("WORKSHOP_COFFEE_MCP_API_TOKEN", "").strip()
    if not api_token:
        mcp.run(transport="streamable-http")
        return

    import uvicorn

    app = _BearerAuthMiddleware(mcp.streamable_http_app(), api_token)
    uvicorn.run(
        app,
        host=mcp.settings.host,
        port=mcp.settings.port,
        log_level=mcp.settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
