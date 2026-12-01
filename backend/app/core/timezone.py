"""Account-aware timezone helpers with safe IANA ZoneInfo fallback."""

from datetime import datetime, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.services.account_config import get_setting

DEFAULT_TIMEZONE_NAME = "Asia/Manila"

SUPPORTED_TIMEZONES: List[Dict[str, str]] = [
    {"id": "Asia/Manila", "label": "Manila (PHT, UTC+8)"},
    {"id": "Asia/Singapore", "label": "Singapore (SGT, UTC+8)"},
    {"id": "Asia/Hong_Kong", "label": "Hong Kong (HKT, UTC+8)"},
    {"id": "Asia/Tokyo", "label": "Tokyo (JST, UTC+9)"},
    {"id": "Asia/Seoul", "label": "Seoul (KST, UTC+9)"},
    {"id": "Asia/Jakarta", "label": "Jakarta (WIB, UTC+7)"},
    {"id": "Asia/Bangkok", "label": "Bangkok (ICT, UTC+7)"},
    {"id": "Asia/Kolkata", "label": "India (IST, UTC+5:30)"},
    {"id": "Australia/Sydney", "label": "Sydney (AEST/AEDT)"},
    {"id": "UTC", "label": "Coordinated Universal Time (UTC)"},
    {"id": "Europe/London", "label": "London (GMT/BST)"},
    {"id": "Europe/Berlin", "label": "Berlin (CET/CEST)"},
    {"id": "America/New_York", "label": "New York (ET)"},
    {"id": "America/Chicago", "label": "Chicago (CT)"},
    {"id": "America/Los_Angeles", "label": "Los Angeles (PT)"},
]


def safe_zoneinfo(tz_name: Optional[str]) -> ZoneInfo:
    """Resolve an IANA timezone string safely, falling back to Asia/Manila."""
    candidate = (tz_name or "").strip() or getattr(settings, "APP_TIMEZONE", None) or DEFAULT_TIMEZONE_NAME
    try:
        return ZoneInfo(candidate)
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE_NAME)


async def get_account_timezone_name(db: AsyncSession, account_id: int = 1) -> str:
    """Return the configured IANA timezone string for an account."""
    acct_id = int(account_id or 1)
    raw = await get_setting(db, "TIMEZONE", account_id=acct_id)
    if raw and raw.strip():
        try:
            ZoneInfo(raw.strip())
            return raw.strip()
        except Exception:
            pass
    fallback = getattr(settings, "APP_TIMEZONE", None) or DEFAULT_TIMEZONE_NAME
    try:
        ZoneInfo(fallback)
        return fallback
    except Exception:
        return DEFAULT_TIMEZONE_NAME


async def get_account_timezone(db: AsyncSession, account_id: int = 1) -> ZoneInfo:
    """Return the resolved ZoneInfo object for the given account."""
    tz_name = await get_account_timezone_name(db, account_id=account_id)
    return safe_zoneinfo(tz_name)


def now_in_tz(tz: ZoneInfo) -> datetime:
    """Return timezone-aware current datetime in the supplied ZoneInfo."""
    return datetime.now(tz)


def today_str_in_tz(tz: ZoneInfo) -> str:
    """Return YYYY-MM-DD for the current date in the supplied ZoneInfo."""
    return datetime.now(tz).strftime("%Y-%m-%d")


def format_local_timestamp(dt: Optional[datetime], tz: ZoneInfo, fmt: str = "%b %d, %I:%M %p") -> str:
    """Convert naive UTC or aware datetime into the target timezone and format it."""
    if dt is None:
        return "-"
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    local_dt = aware.astimezone(tz)
    return local_dt.strftime(fmt)
