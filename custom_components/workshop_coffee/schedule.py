"""Pure-Python RFC 5545 RRule schedule, UK dispatch, and coffee degas calculator."""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta, timezone
import re
from typing import Any

_WEEKDAY_MAP = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}

_DTSTART_RE = re.compile(
    r"DTSTART(?:;[^:]*)?:(\d{8}(?:T\d{6}Z?)?)",
    re.IGNORECASE,
)
_RRULE_RE = re.compile(r"RRULE:([^\r\n]+)", re.IGNORECASE)


def parse_iso_datetime(value: Any) -> datetime | None:
    """Parse ISO-8601 datetime or date strings into timezone-aware UTC datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            d = date.fromisoformat(text[:10])
        except ValueError:
            return None
        return datetime.combine(d, time.min, tzinfo=timezone.utc)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_iso_date(value: Any) -> date | None:
    """Parse ISO date/datetime string into a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    dt = parse_iso_datetime(value)
    return dt.date() if dt else None


def to_utc_iso(dt: datetime | date) -> str:
    """Format date/datetime as Smartrr-compatible UTC ISO-8601 string."""
    if isinstance(dt, datetime):
        utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    else:
        utc_dt = datetime.combine(dt, time.min, tzinfo=timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _parse_rrule_stamp(raw: str) -> datetime | None:
    """Parse compact RFC 5545 timestamp (YYYYMMDD or YYYYMMDDTHHMMSS[Z])."""
    cleaned = raw.strip().upper()
    try:
        if "T" in cleaned:
            base = cleaned.rstrip("Z")
            return datetime.strptime(base, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        return datetime.strptime(cleaned, "%Y%m%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_rrule_string(rrule_string: str | None) -> dict[str, Any] | None:
    """Parse a Smartrr deliveryRRuleString into structured components."""
    if not rrule_string or not isinstance(rrule_string, str):
        return None
    text = rrule_string.replace("\\n", "\n").strip()
    if not text:
        return None

    dtstart: datetime | None = None
    dt_match = _DTSTART_RE.search(text)
    if dt_match:
        dtstart = _parse_rrule_stamp(dt_match.group(1))

    rrule_body: str | None = None
    rr_match = _RRULE_RE.search(text)
    if rr_match:
        rrule_body = rr_match.group(1).strip()
    elif "FREQ=" in text.upper():
        rrule_body = text

    if not rrule_body:
        return None

    parts: dict[str, str] = {}
    for item in rrule_body.split(";"):
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        parts[k.strip().upper()] = v.strip()

    freq = parts.get("FREQ", "").upper()
    if freq not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}:
        return None

    try:
        interval = max(1, int(parts.get("INTERVAL", "1")))
    except ValueError:
        interval = 1

    count: int | None = None
    if "COUNT" in parts:
        try:
            count = max(0, int(parts["COUNT"]))
        except ValueError:
            count = None

    until: datetime | None = None
    if "UNTIL" in parts:
        until = _parse_rrule_stamp(parts["UNTIL"])

    byday: list[int] = []
    if "BYDAY" in parts:
        for token in parts["BYDAY"].split(","):
            tok = token.strip().upper()
            # Strip optional ordinal prefix (e.g. "2MO" -> "MO")
            day_code = tok[-2:]
            if day_code in _WEEKDAY_MAP:
                byday.append(_WEEKDAY_MAP[day_code])

    bymonthday: list[int] = []
    if "BYMONTHDAY" in parts:
        for token in parts["BYMONTHDAY"].split(","):
            try:
                val = int(token.strip())
            except ValueError:
                continue
            if 1 <= val <= 31:
                bymonthday.append(val)

    return {
        "dtstart": dtstart,
        "freq": freq,
        "interval": interval,
        "count": count,
        "until": until,
        "byday": sorted(set(byday)),
        "bymonthday": sorted(set(bymonthday)),
    }


def _add_months(dt: datetime, months: int, target_day: int | None = None) -> datetime:
    total_month = (dt.month - 1) + months
    year = dt.year + total_month // 12
    month = (total_month % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    day = min(target_day if target_day is not None else dt.day, last_day)
    return dt.replace(year=year, month=month, day=day)


def _add_years(dt: datetime, years: int) -> datetime:
    year = dt.year + years
    last_day = calendar.monthrange(year, dt.month)[1]
    return dt.replace(year=year, day=min(dt.day, last_day))


def generate_rrule_occurrences(
    parsed: dict[str, Any],
    *,
    max_occurrences: int = 120,
    horizon_end: date | None = None,
) -> list[datetime]:
    """Generate ordered UTC occurrences from a parsed RRule dictionary."""
    dtstart: datetime | None = parsed.get("dtstart")
    if dtstart is None:
        dtstart = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    freq: str = parsed["freq"]
    interval: int = parsed["interval"]
    count: int | None = parsed.get("count")
    until: datetime | None = parsed.get("until")
    byday: list[int] = parsed.get("byday") or []
    bymonthday: list[int] = parsed.get("bymonthday") or []

    limit = max_occurrences if count is None else min(max_occurrences, count)
    if limit <= 0:
        return []

    occurrences: list[datetime] = []
    if freq == "DAILY":
        cursor = dtstart
        while len(occurrences) < limit:
            if until and cursor > until:
                break
            if horizon_end and cursor.date() > horizon_end:
                break
            occurrences.append(cursor)
            cursor = cursor + timedelta(days=interval)

    elif freq == "WEEKLY":
        if not byday:
            cursor = dtstart
            while len(occurrences) < limit:
                if until and cursor > until:
                    break
                if horizon_end and cursor.date() > horizon_end:
                    break
                occurrences.append(cursor)
                cursor = cursor + timedelta(weeks=interval)
        else:
            week_start = dtstart - timedelta(days=dtstart.weekday())
            week_idx = 0
            while len(occurrences) < limit and week_idx < 500:
                base = week_start + timedelta(weeks=week_idx * interval)
                stop = False
                for wd in byday:
                    candidate = base + timedelta(days=wd)
                    if candidate < dtstart:
                        continue
                    if until and candidate > until:
                        stop = True
                        break
                    if horizon_end and candidate.date() > horizon_end:
                        stop = True
                        break
                    occurrences.append(candidate)
                    if len(occurrences) >= limit:
                        stop = True
                        break
                if stop:
                    break
                week_idx += 1

    elif freq == "MONTHLY":
        month_idx = 0
        preferred_day = dtstart.day
        while len(occurrences) < limit and month_idx < 240:
            if bymonthday:
                base = _add_months(dtstart.replace(day=1), month_idx * interval, 1)
                last_day = calendar.monthrange(base.year, base.month)[1]
                stop = False
                for dom in bymonthday:
                    if dom > last_day:
                        continue
                    candidate = base.replace(day=dom)
                    if candidate < dtstart:
                        continue
                    if until and candidate > until:
                        stop = True
                        break
                    if horizon_end and candidate.date() > horizon_end:
                        stop = True
                        break
                    occurrences.append(candidate)
                    if len(occurrences) >= limit:
                        stop = True
                        break
                if stop:
                    break
            else:
                candidate = _add_months(dtstart, month_idx * interval, preferred_day)
                if until and candidate > until:
                    break
                if horizon_end and candidate.date() > horizon_end:
                    break
                occurrences.append(candidate)
            month_idx += 1

    elif freq == "YEARLY":
        year_idx = 0
        while len(occurrences) < limit and year_idx < 100:
            candidate = _add_years(dtstart, year_idx * interval)
            if until and candidate > until:
                break
            if horizon_end and candidate.date() > horizon_end:
                break
            occurrences.append(candidate)
            year_idx += 1

    return occurrences


def format_frequency_label(parsed: dict[str, Any] | None) -> str:
    """Return a friendly human-readable cadence label."""
    if not parsed:
        return "Custom"
    freq = parsed["freq"]
    interval = parsed["interval"]
    if freq == "DAILY":
        return "Daily" if interval == 1 else f"Every {interval} days"
    if freq == "WEEKLY":
        if interval == 1:
            return "Weekly"
        if interval == 2:
            return "Fortnightly"
        return f"Every {interval} weeks"
    if freq == "MONTHLY":
        return "Monthly" if interval == 1 else f"Every {interval} months"
    if freq == "YEARLY":
        return "Yearly" if interval == 1 else f"Every {interval} years"
    return "Custom"


def next_working_day(day: date) -> date:
    """Return the next Mon-Fri working day strictly after `day`."""
    cursor = day + timedelta(days=1)
    while cursor.weekday() >= 5:  # Sat=5, Sun=6
        cursor += timedelta(days=1)
    return cursor


def add_working_days(start: date, working_days: int) -> date:
    """Advance `start` by `working_days` Mon-Fri working days."""
    if working_days <= 0:
        return start
    cursor = start
    remaining = working_days
    while remaining > 0:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            remaining -= 1
    return cursor


def detect_roast_profile(text: str | None, override: str = "auto") -> str:
    """Detect espresso vs filter roast profile from product/variant title."""
    norm_override = (override or "auto").strip().lower()
    if norm_override in {"espresso", "filter"}:
        return norm_override
    haystack = (text or "").lower()
    if "espresso" in haystack or "capsule" in haystack or "pod" in haystack:
        return "espresso"
    if "filter" in haystack or "pour" in haystack or "aero" in haystack or "chemex" in haystack or "v60" in haystack:
        return "filter"
    # Default to espresso (longer safe rest window) when ambiguous
    return "espresso"


def compute_degas_status(
    *,
    roast_date: date | None,
    roast_profile: str,
    espresso_degas_days: int = 7,
    filter_degas_days: int = 5,
    peak_window_days: int = 28,
    today: date | None = None,
) -> dict[str, Any]:
    """Compute degassing and peak-brew status based on Workshop Coffee recommendations."""
    ref_today = today or date.today()
    target_days = filter_degas_days if roast_profile == "filter" else espresso_degas_days
    if roast_date is None:
        return {
            "state": "unknown",
            "roast_profile": roast_profile,
            "roast_date": None,
            "ready_date": None,
            "peak_until_date": None,
            "days_since_roast": None,
            "days_until_ready": None,
            "target_degas_days": target_days,
            "ready_to_brew": False,
        }

    days_since = (ref_today - roast_date).days
    ready_date = roast_date + timedelta(days=target_days)
    peak_until_date = roast_date + timedelta(days=peak_window_days)
    days_until_ready = max(0, (ready_date - ref_today).days)

    if days_since < target_days:
        state = "resting"
        ready_to_brew = False
    elif days_since <= peak_window_days:
        state = "peak"
        ready_to_brew = True
    else:
        state = "aging"
        ready_to_brew = True

    return {
        "state": state,
        "roast_profile": roast_profile,
        "roast_date": roast_date.isoformat(),
        "ready_date": ready_date.isoformat(),
        "peak_until_date": peak_until_date.isoformat(),
        "days_since_roast": days_since,
        "days_until_ready": days_until_ready,
        "target_degas_days": target_days,
        "ready_to_brew": ready_to_brew,
    }


def project_subscription_schedule(
    schedule_json: dict[str, Any] | None,
    *,
    status: str = "ACTIVE",
    unpause_date: Any = None,
    delivery_working_days: int = 2,
    horizon_days: int = 90,
    max_items: int = 24,
    today: date | None = None,
) -> dict[str, Any]:
    """Project upcoming billing, dispatch, and estimated arrival dates from Smartrr schedule JSON."""
    ref_today = today or date.today()
    horizon_end = ref_today + timedelta(days=max(7, horizon_days))
    norm_status = (status or "ACTIVE").upper()

    if not schedule_json or not isinstance(schedule_json, dict):
        return {
            "frequency_label": "Unknown",
            "rrule": None,
            "upcoming_deliveries": [],
            "next_billing_date": None,
            "next_dispatch_date": None,
            "next_estimated_delivery_date": None,
        }

    rrule_str = schedule_json.get("deliveryRRuleString")
    parsed = parse_rrule_string(rrule_str)
    freq_label = format_frequency_label(parsed)
    skips = schedule_json.get("skips")
    skip_list = skips if isinstance(skips, list) else []

    if parsed is None or norm_status in {"CANCELLED", "EXPIRED"}:
        return {
            "frequency_label": freq_label,
            "rrule": rrule_str,
            "upcoming_deliveries": [],
            "next_billing_date": None,
            "next_dispatch_date": None,
            "next_estimated_delivery_date": None,
        }

    pause_resume = parse_iso_date(unpause_date) if norm_status == "PAUSED" else None
    all_occurrences = generate_rrule_occurrences(
        parsed,
        max_occurrences=200,
        horizon_end=horizon_end,
    )

    upcoming: list[dict[str, Any]] = []
    next_billing: date | None = None
    for idx, occ_dt in enumerate(all_occurrences):
        occ_date = occ_dt.date()
        if occ_date < ref_today:
            continue

        skip_entry = skip_list[idx] if idx < len(skip_list) else None
        user_skipped = False
        hidden_skipped = False
        if isinstance(skip_entry, dict):
            user_skipped = bool(skip_entry.get("userSkipped"))
            hidden_skipped = bool(skip_entry.get("hiddenSkipped"))

        is_paused_cycle = False
        if norm_status == "PAUSED":
            if pause_resume is None or occ_date < pause_resume:
                is_paused_cycle = True

        dispatch_date = next_working_day(occ_date)
        arrival_date = add_working_days(dispatch_date, delivery_working_days)

        entry_status = "scheduled"
        if user_skipped or hidden_skipped:
            entry_status = "skipped"
        elif is_paused_cycle:
            entry_status = "paused"

        if next_billing is None and entry_status == "scheduled":
            next_billing = occ_date

        upcoming.append(
            {
                "index": idx,
                "billing_date": occ_date.isoformat(),
                "billing_datetime": to_utc_iso(occ_dt),
                "dispatch_date": dispatch_date.isoformat(),
                "estimated_delivery_date": arrival_date.isoformat(),
                "status": entry_status,
                "user_skipped": user_skipped,
                "hidden_skipped": hidden_skipped,
                "days_until_billing": (occ_date - ref_today).days,
            }
        )
        if len(upcoming) >= max_items:
            break

    next_dispatch = next_working_day(next_billing) if next_billing else None
    next_arrival = (
        add_working_days(next_dispatch, delivery_working_days)
        if next_dispatch
        else None
    )

    return {
        "frequency_label": freq_label,
        "rrule": rrule_str,
        "upcoming_deliveries": upcoming,
        "next_billing_date": next_billing.isoformat() if next_billing else None,
        "next_dispatch_date": next_dispatch.isoformat() if next_dispatch else None,
        "next_estimated_delivery_date": next_arrival.isoformat() if next_arrival else None,
    }
