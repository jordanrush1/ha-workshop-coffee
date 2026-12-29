"""Typed models and defensive parsers for Smartrr / Workshop Coffee API payloads."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .const import DEFAULT_PEAK_WINDOW_DAYS
from .schedule import (
    compute_degas_status,
    detect_roast_profile,
    next_working_day,
    parse_iso_date,
    project_subscription_schedule,
)


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _extract_numeric_id(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if "/" in text:
        return text.rsplit("/", 1)[-1]
    return text


def normalize_selling_plan_gid(value: str | int) -> str:
    """Normalize a raw numeric ID or full GID to a Shopify SellingPlan GID."""
    text = str(value).strip()
    if text.startswith("gid://"):
        return text
    return f"gid://shopify/SellingPlan/{text}"


def normalize_variant_gid(value: str | int) -> str:
    """Normalize a raw numeric ID or full GID to a Shopify ProductVariant GID."""
    text = str(value).strip()
    if text.startswith("gid://"):
        return text
    return f"gid://shopify/ProductVariant/{text}"


def _pick_price(vnt: dict[str, Any], currency: str | None, country: str | None) -> float | None:
    presentment = vnt.get("presentmentPrices")
    if isinstance(presentment, list) and presentment:
        if currency and country:
            for item in presentment:
                if (
                    isinstance(item, dict)
                    and item.get("priceCountry") == country
                    and item.get("priceCurrency") == currency
                ):
                    p = _safe_float(item.get("price"))
                    if p is not None:
                        return p
        if currency:
            for item in presentment:
                if isinstance(item, dict) and item.get("priceCurrency") == currency:
                    p = _safe_float(item.get("price"))
                    if p is not None:
                        return p
        first = presentment[0]
        if isinstance(first, dict):
            p = _safe_float(first.get("price"))
            if p is not None:
                return p
    return _safe_float(vnt.get("price"))


def parse_line_item(raw: dict[str, Any], currency: str | None, country: str | None) -> dict[str, Any]:
    """Normalize a Smartrr stLineItem."""
    vnt = raw.get("vnt") if isinstance(raw.get("vnt"), dict) else {}
    product_title = (
        raw.get("title")
        or raw.get("purchasableName")
        or vnt.get("purchasableName")
        or vnt.get("title")
        or "Workshop Coffee"
    )
    variant_title = (
        raw.get("variantTitle")
        or vnt.get("purchasableVariantName")
        or vnt.get("title")
        or ""
    )
    if variant_title == "Default Title":
        variant_title = ""
    quantity = int(raw.get("quantity") or 1)
    unit_price = _safe_float(raw.get("price"))
    if unit_price is None:
        unit_price = _pick_price(vnt, currency, country)
    total_price = round(unit_price * quantity, 2) if unit_price is not None else None

    return {
        "id": str(raw.get("id") or ""),
        "shopify_variant_id": _extract_numeric_id(vnt.get("shopifyId") or raw.get("variantId")),
        "variant_gid": str(vnt.get("shopifyId") or raw.get("variantId") or ""),
        "product_title": str(product_title),
        "variant_title": str(variant_title),
        "display_name": f"{product_title} ({variant_title})" if variant_title else str(product_title),
        "quantity": quantity,
        "unit_price": unit_price,
        "total_price": total_price,
        "is_add_on": bool(raw.get("isAddOn", False)),
        "selling_plan_id": str(raw.get("sellingPlanId") or ""),
        "selling_plan_name": str(raw.get("sellingPlanName") or ""),
        "custom_attributes": raw.get("customAttributes") or [],
    }


def parse_purchase_state(
    raw: dict[str, Any],
    *,
    country_code: str = "GB",
    delivery_working_days: int = 2,
    horizon_days: int = 90,
    today: date | None = None,
) -> dict[str, Any]:
    """Normalize a Smartrr PurchaseState object."""
    sub_id = str(raw.get("id") or "")
    shopify_id = _extract_numeric_id(raw.get("shopifyId"))
    status = str(raw.get("purchaseStateStatus") or raw.get("status") or "UNKNOWN").upper()
    currency = str(raw.get("currency") or "GBP").upper()
    unpause_raw = raw.get("unpauseDate")
    unpause_d = parse_iso_date(unpause_raw)

    line_items_raw = raw.get("stLineItems") if isinstance(raw.get("stLineItems"), list) else []
    line_items = [
        parse_line_item(item, currency, country_code)
        for item in line_items_raw
        if isinstance(item, dict) and not item.get("deletedAt")
    ]
    primary_item = next((i for i in line_items if not i["is_add_on"]), line_items[0] if line_items else None)

    price_total = 0.0
    has_price = False
    for item in line_items:
        if item["total_price"] is not None:
            price_total += item["total_price"]
            has_price = True

    sched = project_subscription_schedule(
        raw.get("schedule") if isinstance(raw.get("schedule"), dict) else None,
        status=status,
        unpause_date=unpause_raw,
        delivery_working_days=delivery_working_days,
        horizon_days=horizon_days,
        today=today,
    )

    delivery_method = raw.get("deliveryMethod") if isinstance(raw.get("deliveryMethod"), dict) else {}
    shipping_address = raw.get("shippingAddress") if isinstance(raw.get("shippingAddress"), dict) else {}
    summary_name = primary_item["display_name"] if primary_item else f"Subscription {sub_id[:8]}"

    return {
        "id": sub_id,
        "shopify_contract_id": shopify_id,
        "status": status,
        "currency": currency,
        "price": round(price_total, 2) if has_price else None,
        "pause_reason": raw.get("pauseReason"),
        "unpause_date": unpause_d.isoformat() if unpause_d else None,
        "selling_plan_id": str(raw.get("sellingPlanId") or ""),
        "frequency_label": sched["frequency_label"],
        "rrule": sched["rrule"],
        "next_billing_date": sched["next_billing_date"],
        "next_dispatch_date": sched["next_dispatch_date"],
        "next_estimated_delivery_date": sched["next_estimated_delivery_date"],
        "upcoming_deliveries": sched["upcoming_deliveries"],
        "summary_name": summary_name,
        "primary_item": primary_item,
        "line_items": line_items,
        "delivery_method_type": delivery_method.get("__typename"),
        "shipping_city": shipping_address.get("city") or "",
        "shipping_postcode": shipping_address.get("zip") or "",
        "discounts": raw.get("discounts") if isinstance(raw.get("discounts"), list) else [],
        "total_orders_count": (raw.get("schedule") or {}).get("totalOrdersCount")
        if isinstance(raw.get("schedule"), dict)
        else None,
    }


def parse_order(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Smartrr order / orders-history entry."""
    order_id = str(raw.get("id") or raw.get("shopifyId") or "")
    name = str(raw.get("name") or raw.get("orderName") or order_id)
    created_raw = raw.get("createdAt") or raw.get("processedAt") or raw.get("created_at")
    order_date = parse_iso_date(created_raw)

    tracking_info = raw.get("trackingInfo") if isinstance(raw.get("trackingInfo"), list) else []
    tracking_numbers: list[str] = []
    tracking_urls: list[str] = []
    tracking_company: str | None = None
    for info in tracking_info:
        if not isinstance(info, dict):
            continue
        if not tracking_company and info.get("trackingCompany"):
            tracking_company = str(info["trackingCompany"])
        nums = info.get("trackingNumbers")
        if isinstance(nums, list):
            tracking_numbers.extend(str(n) for n in nums if n)
        urls = info.get("trackingUrls")
        if isinstance(urls, list):
            tracking_urls.extend(str(u) for u in urls if u)

    line_items_raw = raw.get("lineItems") or raw.get("orderLineItems") or raw.get("line_items") or []
    items: list[str] = []
    if isinstance(line_items_raw, list):
        for li in line_items_raw:
            if isinstance(li, dict):
                title = li.get("title") or li.get("name")
                variant = li.get("variantTitle") or li.get("variant_title")
                qty = li.get("quantity")
                if title:
                    label = f"{title} ({variant})" if variant and variant != "Default Title" else str(title)
                    items.append(f"{qty}x {label}" if qty and int(qty) > 1 else label)

    total_raw = raw.get("totalPrice") or raw.get("total_price") or raw.get("currentTotalPrice")
    total_price: float | None = None
    currency = str(raw.get("currencyCode") or raw.get("currency") or "GBP").upper()
    if isinstance(total_raw, dict):
        total_price = _safe_float(total_raw.get("amount"))
        currency = str(total_raw.get("currencyCode") or currency).upper()
    else:
        total_price = _safe_float(total_raw)

    return {
        "id": order_id,
        "name": name,
        "order_date": order_date.isoformat() if order_date else None,
        "roast_dispatch_date": next_working_day(order_date).isoformat() if order_date else None,
        "financial_status": str(raw.get("financialStatus") or raw.get("financial_status") or "UNKNOWN").upper(),
        "fulfillment_status": str(raw.get("fulfillmentStatus") or raw.get("fulfillment_status") or "UNFULFILLED").upper(),
        "total_price": total_price,
        "currency": currency,
        "items": items,
        "tracking_company": tracking_company,
        "tracking_numbers": tracking_numbers,
        "tracking_urls": tracking_urls,
        "tracking_url": tracking_urls[0] if tracking_urls else None,
        "tracking_number": tracking_numbers[0] if tracking_numbers else None,
    }


def parse_available_plans(configs_payload: Any) -> list[dict[str, Any]]:
    """Extract selling plans / frequencies from Smartrr /get-all-configs payload."""
    plans: list[dict[str, Any]] = []
    if not isinstance(configs_payload, dict):
        return plans

    raw_groups = (
        configs_payload.get("sellingPlanGroups")
        or configs_payload.get("sellingPlans")
        or configs_payload.get("subscriptionGroups")
        or []
    )
    if not isinstance(raw_groups, list):
        return plans

    for group in raw_groups:
        if not isinstance(group, dict):
            continue
        group_name = str(group.get("name") or group.get("title") or "")
        sp_list = group.get("sellingPlans") or group.get("selling_plans") or []
        if not isinstance(sp_list, list) and ("id" in group or "shopifyId" in group):
            sp_list = [group]
        for sp in sp_list:
            if not isinstance(sp, dict):
                continue
            sp_id = str(sp.get("shopifyId") or sp.get("id") or "")
            if not sp_id:
                continue
            plans.append(
                {
                    "id": sp_id,
                    "gid": normalize_selling_plan_gid(sp_id),
                    "name": str(sp.get("name") or sp.get("displayLabel") or sp.get("label") or sp_id),
                    "group": group_name,
                }
            )
    return plans


def build_calendar_events(
    subscriptions: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    degas_info: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build unified calendar events (billing, dispatch, delivery, degas, skips, past orders)."""
    events: list[dict[str, Any]] = []

    for sub in subscriptions:
        label = sub["summary_name"]
        freq = sub["frequency_label"]
        for occ in sub.get("upcoming_deliveries") or []:
            status = occ["status"]
            if status == "skipped":
                events.append(
                    {
                        "start_date": occ["billing_date"],
                        "summary": f"Skipped: {label}",
                        "description": f"Skipped Workshop Coffee delivery ({freq}).",
                        "kind": "skipped",
                        "subscription_id": sub["id"],
                    }
                )
                continue
            if status == "paused":
                events.append(
                    {
                        "start_date": occ["billing_date"],
                        "summary": f"Paused: {label}",
                        "description": "Subscription is paused for this billing date.",
                        "kind": "paused",
                        "subscription_id": sub["id"],
                    }
                )
                continue

            events.append(
                {
                    "start_date": occ["billing_date"],
                    "summary": f"Coffee Charge: {label}",
                    "description": f"Scheduled billing ({freq}) for {label}.",
                    "kind": "billing",
                    "subscription_id": sub["id"],
                }
            )
            events.append(
                {
                    "start_date": occ["dispatch_date"],
                    "summary": f"Coffee Dispatch (est.): {label}",
                    "description": "Estimated roast & dispatch (next Mon-Fri working day).",
                    "kind": "dispatch",
                    "subscription_id": sub["id"],
                }
            )
            events.append(
                {
                    "start_date": occ["estimated_delivery_date"],
                    "summary": f"Coffee Delivery (est.): {label}",
                    "description": "Estimated Royal Mail 48h letterbox arrival.",
                    "kind": "delivery",
                    "subscription_id": sub["id"],
                }
            )

    # Peak brew milestone for latest order
    ready_date = degas_info.get("ready_date")
    if ready_date:
        roast_prof = degas_info.get("roast_profile", "espresso").capitalize()
        events.append(
            {
                "start_date": ready_date,
                "summary": f"Coffee Ready to Brew ({roast_prof})",
                "description": (
                    f"Workshop Coffee {roast_prof} degas window complete "
                    f"({degas_info.get('target_degas_days')} days after dispatch)."
                ),
                "kind": "degas_ready",
            }
        )

    # Past orders
    for order in orders[:20]:
        o_date = order.get("order_date")
        if not o_date:
            continue
        items_str = ", ".join(order.get("items") or []) or "Workshop Coffee order"
        desc_parts = [f"Status: {order['fulfillment_status']}", f"Items: {items_str}"]
        if order.get("tracking_number"):
            desc_parts.append(f"Tracking: {order['tracking_number']}")
        events.append(
            {
                "start_date": o_date,
                "summary": f"Coffee Order {order['name']}",
                "description": "\n".join(desc_parts),
                "kind": "order",
                "order_id": order.get("id"),
            }
        )

    # Sort chronologically and ensure stable ordering
    kind_order = {
        "order": 0,
        "billing": 1,
        "dispatch": 2,
        "delivery": 3,
        "degas_ready": 4,
        "skipped": 5,
        "paused": 6,
    }
    events.sort(key=lambda e: (e["start_date"], kind_order.get(e.get("kind", ""), 9)))
    return events


def build_snapshot(
    *,
    session_data: dict[str, Any] | None,
    raw_purchase_states: list[dict[str, Any]],
    raw_orders: list[dict[str, Any]],
    raw_configs: Any,
    raw_addresses: list[dict[str, Any]],
    credentials_info: dict[str, Any],
    country_code: str = "GB",
    roast_profile_override: str = "auto",
    espresso_degas_days: int = 7,
    filter_degas_days: int = 5,
    delivery_working_days: int = 2,
    horizon_days: int = 90,
    today: date | None = None,
) -> dict[str, Any]:
    """Assemble the complete normalized snapshot shared by HA entities, WS API, and MCP."""
    ref_today = today or date.today()
    subscriptions = [
        parse_purchase_state(
            ps,
            country_code=country_code,
            delivery_working_days=delivery_working_days,
            horizon_days=horizon_days,
            today=ref_today,
        )
        for ps in raw_purchase_states
        if isinstance(ps, dict)
    ]

    # Sort active first, then paused, then by next billing date
    status_rank = {"ACTIVE": 0, "PAUSED": 1, "FAILED": 2, "EXPIRED": 3, "CANCELLED": 4}
    subscriptions.sort(
        key=lambda s: (
            status_rank.get(s["status"], 9),
            s.get("next_billing_date") or "9999-12-31",
        )
    )

    orders = [parse_order(o) for o in raw_orders if isinstance(o, dict)]
    orders.sort(key=lambda o: o.get("order_date") or "", reverse=True)
    latest_order = orders[0] if orders else None

    active_subs = [s for s in subscriptions if s["status"] == "ACTIVE"]
    paused_subs = [s for s in subscriptions if s["status"] == "PAUSED"]
    primary_sub = active_subs[0] if active_subs else (subscriptions[0] if subscriptions else None)

    # Overall status
    if active_subs:
        overall_status = "active"
    elif paused_subs:
        overall_status = "paused"
    elif subscriptions:
        overall_status = subscriptions[0]["status"].lower()
    else:
        overall_status = "none"

    # Degas calculation using latest order dispatch date (fallback: order date + 1 working day)
    roast_date: date | None = None
    profile_hint = ""
    if latest_order:
        roast_date = parse_iso_date(latest_order.get("roast_dispatch_date") or latest_order.get("order_date"))
        profile_hint = " ".join(latest_order.get("items") or [])
    if not profile_hint and primary_sub:
        profile_hint = primary_sub.get("summary_name") or ""

    roast_profile = detect_roast_profile(profile_hint, roast_profile_override)
    degas_info = compute_degas_status(
        roast_date=roast_date,
        roast_profile=roast_profile,
        espresso_degas_days=espresso_degas_days,
        filter_degas_days=filter_degas_days,
        peak_window_days=DEFAULT_PEAK_WINDOW_DAYS,
        today=ref_today,
    )

    # Next upcoming delivery across active subscriptions
    next_billing_date = primary_sub.get("next_billing_date") if primary_sub else None
    next_dispatch_date = primary_sub.get("next_dispatch_date") if primary_sub else None
    next_delivery_date = primary_sub.get("next_estimated_delivery_date") if primary_sub else None
    delivery_upcoming_soon = False
    if next_delivery_date:
        nd = parse_iso_date(next_delivery_date)
        if nd is not None and 0 <= (nd - ref_today).days <= 2:
            delivery_upcoming_soon = True

    # Aggregate upcoming deliveries (cross-subscription)
    all_upcoming: list[dict[str, Any]] = []
    for sub in subscriptions:
        for occ in sub.get("upcoming_deliveries") or []:
            all_upcoming.append(
                {
                    **occ,
                    "subscription_id": sub["id"],
                    "summary_name": sub["summary_name"],
                    "price": sub["price"],
                    "currency": sub["currency"],
                }
            )
    all_upcoming.sort(key=lambda x: x["billing_date"])

    calendar_events = build_calendar_events(subscriptions, orders, degas_info)
    available_plans = parse_available_plans(raw_configs)

    cust_rel = (session_data or {}).get("customerRelationship") if isinstance(session_data, dict) else {}
    org = (session_data or {}).get("organization") if isinstance(session_data, dict) else {}
    customer_info = {
        "email": cust_rel.get("email") if isinstance(cust_rel, dict) else None,
        "first_name": cust_rel.get("firstName") if isinstance(cust_rel, dict) else None,
        "last_name": cust_rel.get("lastName") if isinstance(cust_rel, dict) else None,
        "customer_since": cust_rel.get("createdAt") if isinstance(cust_rel, dict) else None,
        "shop_name": org.get("name") if isinstance(org, dict) else "Workshop Coffee",
    }

    # Note: latest order expected arrival fallback
    expected_latest_arrival = None
    if latest_order and latest_order.get("roast_dispatch_date"):
        rd = parse_iso_date(latest_order["roast_dispatch_date"])
        if rd:
            expected_latest_arrival = (rd + timedelta(days=3)).isoformat()

    return {
        "overall_status": overall_status,
        "active_subscription_count": len(active_subs),
        "paused_subscription_count": len(paused_subs),
        "subscription_count": len(subscriptions),
        "primary_subscription": primary_sub,
        "subscriptions": subscriptions,
        "next_billing_date": next_billing_date,
        "next_dispatch_date": next_dispatch_date,
        "next_estimated_delivery_date": next_delivery_date,
        "delivery_upcoming_soon": delivery_upcoming_soon,
        "upcoming_deliveries": all_upcoming,
        "orders": orders,
        "latest_order": latest_order,
        "latest_order_expected_arrival": expected_latest_arrival,
        "total_orders": len(orders),
        "degas": degas_info,
        "available_plans": available_plans,
        "addresses": raw_addresses if isinstance(raw_addresses, list) else [],
        "calendar_events": calendar_events,
        "customer": customer_info,
        "session": credentials_info,
    }
