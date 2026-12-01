"""Account-scoped optional feature toggles with safe defaults."""

from typing import Any, Dict, List

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services.account_config import get_setting, set_setting

FEATURE_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "key": "feature_withdrawal_tracker",
        "label": "Payout & Withdrawal Tracker",
        "description": "Enable the Payout & Withdrawal Ledger page and Telegram /withdraw payout logging for records.",
        "category": "Finance",
        "default": False,
    },
    {
        "key": "feature_telegram_exports",
        "label": "Telegram File & Report Exports",
        "description": "Allow sending CSV/XLSX workbooks and formatted summary digests directly to Telegram via web UI or /export.",
        "category": "Reporting",
        "default": True,
    },
    {
        "key": "feature_yellow_basket_assist",
        "label": "Yellow Basket Assist Alerts",
        "description": "Send a copy-ready TikTok Shop Product ID & deep-link helper alert right after each live video publish.",
        "category": "Publishing",
        "default": True,
    },
    {
        "key": "feature_auto_edit_lead",
        "label": "Time-Based Pre-Publish Auto-Edit",
        "description": "Automatically trigger FFmpeg video rendering 30 minutes before each planned slot time if not rendered yet.",
        "category": "Automation",
        "default": True,
    },
    {
        "key": "feature_low_clip_alerts",
        "label": "Low Clip Inventory Warnings",
        "description": "Include alerts in daily planner notifications when active products fall below 4 usable B-roll clips.",
        "category": "Catalog",
        "default": False,
    },
    {
        "key": "feature_auto_backups",
        "label": "Automatic Safety Snapshots",
        "description": "Automatically save a restorable JSON archive before any data reset and during weekly Sunday reports.",
        "category": "Data Safety",
        "default": True,
    },
    {
        "key": "feature_goal_tracker",
        "label": "Daily GMV & Monthly Commission Goals",
        "description": "Display a target progress arc gauge on the Creator Overview dashboard against your configured targets.",
        "category": "Finance",
        "default": False,
    },
    {
        "key": "feature_google_sheets_sync",
        "label": "Google Sheets Direct Sync",
        "description": "Enable one-click pushing of Orders, Analytics, Products, Posts, or Withdrawals into a Google Spreadsheet.",
        "category": "Reporting",
        "default": False,
    },
]

FEATURE_KEY_MAP: Dict[str, Dict[str, Any]] = {f["key"]: f for f in FEATURE_DEFINITIONS}


def _parse_bool(raw: Any, default: bool) -> bool:
    if raw is None:
        return default
    val = str(raw).strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


async def get_feature_flags(db: AsyncSession, account_id: int = 1) -> Dict[str, bool]:
    """Return resolved boolean map of all optional features for an account."""
    acct_id = int(account_id or 1)
    result: Dict[str, bool] = {}
    for item in FEATURE_DEFINITIONS:
        raw = await get_setting(db, item["key"], account_id=acct_id)
        result[item["key"]] = _parse_bool(raw, bool(item["default"]))
    return result


async def is_feature_enabled(db: AsyncSession, key: str, account_id: int = 1) -> bool:
    """Return whether a specific optional feature flag is enabled for an account."""
    defn = FEATURE_KEY_MAP.get(key)
    default_val = bool(defn["default"]) if defn else False
    raw = await get_setting(db, key, account_id=int(account_id or 1))
    return _parse_bool(raw, default_val)


async def list_features_with_meta(db: AsyncSession, account_id: int = 1) -> List[Dict[str, Any]]:
    """Return full feature definitions paired with current per-account enabled state."""
    flags = await get_feature_flags(db, account_id=account_id)
    return [
        {
            **item,
            "enabled": flags.get(item["key"], bool(item["default"])),
        }
        for item in FEATURE_DEFINITIONS
    ]


async def update_feature_flags(
    db: AsyncSession,
    updates: Dict[str, bool],
    account_id: int = 1,
    actor: str = "admin",
) -> Dict[str, bool]:
    """Persist one or more known feature toggle states for an account."""
    acct_id = int(account_id or 1)
    for k, v in (updates or {}).items():
        if k not in FEATURE_KEY_MAP:
            continue
        await set_setting(
            db,
            k,
            "true" if bool(v) else "false",
            account_id=acct_id,
            description=f"Optional feature flag: {FEATURE_KEY_MAP[k]['label']}",
            actor=actor,
            detach_link=False,
            commit=False,
        )
    await db.commit()
    return await get_feature_flags(db, account_id=acct_id)
