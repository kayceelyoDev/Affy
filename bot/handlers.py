import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.logging import logger
from backend.app.core.timezone import (
    get_account_timezone,
    get_account_timezone_name,
    now_in_tz,
    today_str_in_tz,
)
from backend.app.models.models import (
    APIUsage,
    Account,
    Alias,
    BotChatState,
    Order,
    Plan,
    PlanSlot,
    Product,
    Run,
    Schedule,
    Setting,
    Withdrawal,
)
from backend.app.services.account_config import get_publisher_provider, get_setting, set_setting
from backend.app.services.ai.gateway import AIGateway, get_db_quota_stats
from backend.app.services.analytics.telegram_report import (
    build_telegram_analytics_report,
    get_telegram_analytics_default_range,
    is_telegram_analytics_commands_enabled,
)
from backend.app.services.catalog.service import CatalogService
from backend.app.services.feature_flags import is_feature_enabled
from backend.app.services.ingest.pipeline import IngestPipeline
from backend.app.services.notifications.service import resolve_telegram_config
from backend.app.services.notifications.templates import (
    esc,
    format_account_badge,
    format_export_caption,
    format_withdrawal_logged,
)
from backend.app.services.planner.service import DailyPlannerService
from backend.app.services.render.music import MusicService
from backend.app.services.vault import vault_service
from bot.client import TelegramClient


ANALYTICS_INTENT_RE = re.compile(
    r"\b(analytics|views?|viewership|stats|statistics|performance|eng(?:agement)?|watch\s*time|reactions?|top\s+videos?|buffer\s+(?:data|metrics|views)|zernio\s+(?:data|metrics|views)|report|summary)\b"
    r"|(?:how\s+(?:are|is|did)\s+(?:my|our)\s+(?:videos?|posts?|views?|channel|account))|(?:ilang\s+views|kamusta.*views)",
    re.IGNORECASE,
)

EXPORT_DATASET_ALIASES: Dict[str, str] = {
    "order": "orders",
    "orders": "orders",
    "analytic": "analytics",
    "analytics": "analytics",
    "views": "analytics",
    "product": "products",
    "products": "products",
    "post": "posts",
    "posts": "posts",
    "withdrawal": "withdrawals",
    "withdrawals": "withdrawals",
    "payout": "withdrawals",
    "payouts": "withdrawals",
    "all": "full_workbook",
    "full": "full_workbook",
    "full_workbook": "full_workbook",
    "workbook": "full_workbook",
}


class BotHandler:
    def __init__(
        self,
        telegram_client: TelegramClient,
        allowed_chat_ids: Optional[Set[Union[int, str]]] = None,
        planner_service: Optional[DailyPlannerService] = None,
        ingest_pipeline: Optional[IngestPipeline] = None,
        music_service: Optional[MusicService] = None,
        ai_gateway: Optional[AIGateway] = None,
    ):
        self.client = telegram_client
        self.planner = planner_service or DailyPlannerService()
        self.ai = ai_gateway or AIGateway()
        self.ingest = ingest_pipeline or IngestPipeline(ai_gateway=self.ai, catalog_service=CatalogService())
        self.music = music_service or MusicService()

        if allowed_chat_ids is not None:
            self.allowed_chats: Set[str] = {str(cid).strip() for cid in allowed_chat_ids if str(cid).strip()}
        else:
            raw_ids = os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "")
            self.allowed_chats = {cid.strip() for cid in raw_ids.split(",") if cid.strip()}

        # Buffer for Telegram albums (media_group_id -> {"chat_id": ..., "messages": [...], "last_ts": float})
        self._pending_media_groups: Dict[str, Dict[str, Any]] = {}

    async def _send(
        self,
        chat_id: int | str,
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return await self.client.send_message(
            chat_id,
            text,
            parse_mode="HTML",
            reply_markup=reply_markup,
        )

    async def _get_account_label(self, db: AsyncSession, acct_id: int) -> str:
        acct = await db.get(Account, acct_id)
        if acct and acct.handle:
            return f"{acct.name} ({acct.handle})"
        if acct:
            return acct.name
        return f"Account #{acct_id}"

    async def _workspace_badge(self, db: AsyncSession, acct_id: int) -> str:
        return format_account_badge(await self._get_account_label(db, acct_id))

    async def _get_chat_account_id(self, db: AsyncSession, chat_id: Union[int, str, None]) -> int:
        if chat_id is None:
            return 1
        cid_str = str(chat_id).strip()
        state = await db.get(BotChatState, cid_str)
        if state:
            acct = await db.get(Account, state.active_account_id)
            if acct and acct.is_active:
                return int(state.active_account_id)
            state.active_account_id = 1
            await db.commit()
            return 1

        # First encounter: auto-bind to the matching configured account if found
        resolved_id = 1
        accts = (
            await db.execute(
                select(Account).where(Account.is_active == True).order_by(Account.id.asc())
            )
        ).scalars().all()
        matched_ids: List[int] = []
        for acct in accts:
            _, acct_chats = await resolve_telegram_config(db, account_id=acct.id)
            legacy_val = await get_setting(db, "TELEGRAM_ALLOWED_CHAT_IDS", account_id=acct.id, follow_link=False)
            extra = {c.strip() for c in (legacy_val or "").split(",") if c.strip()}
            if cid_str in set(acct_chats) | extra:
                matched_ids.append(acct.id)
        if matched_ids:
            non_default = [aid for aid in matched_ids if aid != 1]
            resolved_id = non_default[0] if len(matched_ids) == 1 and non_default else matched_ids[0]

        db.add(BotChatState(chat_id=cid_str, active_account_id=resolved_id))
        await db.commit()
        return resolved_id

    async def _set_chat_account_id(self, db: AsyncSession, chat_id: Union[int, str], account_id: int) -> None:
        cid_str = str(chat_id).strip()
        state = await db.get(BotChatState, cid_str)
        if state:
            state.active_account_id = int(account_id)
        else:
            db.add(BotChatState(chat_id=cid_str, active_account_id=int(account_id)))
        await db.commit()

    async def _get_pending_action(self, db: AsyncSession, chat_id: Union[int, str]) -> Optional[Dict[str, Any]]:
        state = await db.get(BotChatState, str(chat_id).strip())
        if not state or not state.pending_action_json:
            return None
        try:
            data = json.loads(state.pending_action_json)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    async def _set_pending_action(
        self,
        db: AsyncSession,
        chat_id: Union[int, str],
        action: Optional[Dict[str, Any]],
    ) -> None:
        cid_str = str(chat_id).strip()
        state = await db.get(BotChatState, cid_str)
        if not state:
            acct_id = await self._get_chat_account_id(db, cid_str)
            state = await db.get(BotChatState, cid_str)
            if not state:
                state = BotChatState(chat_id=cid_str, active_account_id=acct_id)
                db.add(state)
        state.pending_action_json = json.dumps(action) if action is not None else None
        await db.commit()

    async def _pop_pending_action(self, db: AsyncSession, chat_id: Union[int, str]) -> Optional[Dict[str, Any]]:
        cid_str = str(chat_id).strip()
        state = await db.get(BotChatState, cid_str)
        if not state or not state.pending_action_json:
            return None
        try:
            data = json.loads(state.pending_action_json)
        except Exception:
            data = None
        state.pending_action_json = None
        await db.commit()
        return data if isinstance(data, dict) else None

    def is_allowed(self, chat_id: Union[int, str, None]) -> bool:
        if chat_id is None:
            return False
        if not self.allowed_chats:
            return False
        normalized = {str(c).strip() for c in self.allowed_chats if str(c).strip()}
        return str(chat_id).strip() in normalized

    async def _record_seen_chat(self, db: AsyncSession, chat: Dict[str, Any]) -> None:
        """Persist recently interacted chat IDs so Settings UI can detect them cleanly."""
        cid = chat.get("id")
        if cid is None:
            return
        cid_str = str(cid)
        try:
            rec = (await db.execute(select(Setting).where(Setting.key == "TELEGRAM_LAST_SEEN_CHATS"))).scalar_one_or_none()
            existing: List[Dict[str, Any]] = []
            if rec and rec.value:
                try:
                    existing = json.loads(rec.value)
                except Exception:
                    existing = []

            by_id = {str(c.get("chat_id")): c for c in existing if c.get("chat_id")}
            by_id[cid_str] = {
                "chat_id": cid_str,
                "username": chat.get("username"),
                "first_name": chat.get("first_name"),
                "type": chat.get("type", "private"),
                "last_seen": datetime.utcnow().isoformat(),
            }
            serialized = json.dumps(list(by_id.values())[-10:])
            if rec:
                rec.value = serialized
            else:
                db.add(Setting(key="TELEGRAM_LAST_SEEN_CHATS", value=serialized))

            # Auto-populate TELEGRAM_CHAT_ID in vault only if allowlist/vault is empty
            existing_chat = await vault_service.get_secret(db, "TELEGRAM_CHAT_ID")
            if not existing_chat and self.allowed_chats:
                await vault_service.set_secret(db, "TELEGRAM_CHAT_ID", cid_str, actor="telegram_bot")

            await db.commit()
        except Exception:
            pass

    async def handle_update(self, update: Dict[str, Any], db: AsyncSession) -> None:
        """Processes an incoming Telegram update (message or callback query)."""
        if "callback_query" in update:
            await self._handle_callback_query(update["callback_query"], db)
            return

        message = update.get("message")
        if not message:
            return

        chat = message.get("chat", {})
        chat_id = chat.get("id")
        if not chat_id:
            return

        text = (message.get("text") or "").strip()
        cmd_head = text.split(maxsplit=1)[0].lower().split("@")[0] if text.startswith("/") else ""

        if not self.allowed_chats:
            # Open-chat discovery is permitted ONLY for /start & /help when allowlist is unset.
            if cmd_head in ("/start", "/help"):
                await self._record_seen_chat(db, chat)
                await self._send_unconfigured_welcome(chat_id)
                return
            logger.warning("Blocked command/media because TELEGRAM_ALLOWED_CHAT_IDS is empty", chat_id=chat_id)
            await self._send(
                chat_id,
                "🔒 <b>Bot Allowlist Not Configured</b>\n"
                f"Your Chat ID is <code>{esc(chat_id)}</code>.\n"
                "Send <code>/start</code> and add this Chat ID in Web <b>Settings → Telegram &amp; Alerts</b> to unlock commands.",
            )
            return

        if not self.is_allowed(chat_id):
            logger.warning("Ignored message from unauthorized chat ID", chat_id=chat_id)
            return

        await self._record_seen_chat(db, chat)

        if "photo" in message or "document" in message:
            caption = (message.get("caption") or "").strip()
            if caption.lower().startswith("/withdraw"):
                await self._handle_withdraw_command(
                    caption=caption,
                    chat_id=chat_id,
                    db=db,
                    message=message,
                )
                return

            pending = await self._get_pending_action(db, chat_id)
            if pending and pending.get("type") == "withdraw_input" and not caption:
                await self._handle_withdraw_media_followup(message, chat_id, db, pending)
                return

            mgid = message.get("media_group_id")
            if mgid:
                group = self._pending_media_groups.setdefault(
                    str(mgid),
                    {"chat_id": chat_id, "messages": [], "last_ts": time.monotonic()},
                )
                group["messages"].append(message)
                group["last_ts"] = time.monotonic()
                return

            await self._handle_media_batch([message], chat_id, db)
            return

        if not text:
            return

        if text.startswith("/"):
            await self._handle_command(text, chat_id, db, message=message)
        else:
            await self._handle_free_text_assistant(text, chat_id, db, message=message)

    async def _send_unconfigured_welcome(self, chat_id: int | str) -> None:
        await self._send(
            chat_id,
            "🤖 <b>Affiliate Autopilot Assistant</b>\n\n"
            f"👋 Your Chat ID is: <code>{esc(chat_id)}</code>\n"
            "• Open Web <b>Settings → Telegram &amp; Alerts</b> and click <b>Detect Chat ID</b> (or paste this ID) to authorize this chat.\n"
            "• Mutating commands stay locked until at least one Chat ID is configured.",
        )

    async def flush_pending_media_groups(self, db: AsyncSession, force: bool = False) -> None:
        """Process buffered album uploads once 1.5s have elapsed since last photo in album."""
        now = time.monotonic()
        ready_keys = [
            k
            for k, grp in self._pending_media_groups.items()
            if force or (now - grp["last_ts"]) >= 1.5
        ]
        for key in ready_keys:
            grp = self._pending_media_groups.pop(key, None)
            if grp and grp["messages"]:
                await self._handle_media_batch(grp["messages"], grp["chat_id"], db)

    async def _handle_command(
        self,
        text: str,
        chat_id: int | str,
        db: AsyncSession,
        message: Optional[Dict[str, Any]] = None,
    ) -> None:
        parts = text.split(maxsplit=1)
        cmd = parts[0].lower().split("@")[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        acct_id = await self._get_chat_account_id(db, chat_id)
        badge = await self._workspace_badge(db, acct_id)
        provider = await get_publisher_provider(db, acct_id)
        provider_label = "Zernio Direct" if provider == "zernio" else "Buffer"

        if cmd == "/cancel":
            cleared = await self._pop_pending_action(db, chat_id)
            if cleared:
                await self._send(chat_id, f"✅ Cancelled pending action ({badge}).")
            else:
                await self._send(chat_id, f"ℹ️ No pending action to cancel ({badge}).")
            return

        if cmd in ("/start", "/help"):
            help_msg = (
                f"🤖 <b>Affiliate Autopilot Assistant</b> · {badge}\n"
                f"📡 Active Publisher: <code>{esc(provider_label)}</code>\n\n"
                "<b>Available commands:</b>\n"
                "• <code>/analytics [7d|14d|30d|all]</code> — Video views, engagement &amp; sales digest\n"
                "• <code>/views [7d|14d|30d|all]</code> — Ranked per-video performance leaderboard\n"
                "• <code>/points</code> — 14d-decayed product points &amp; discovery leaderboard\n"
                "• <code>/today</code> — View today's strategy posting slots\n"
                "• <code>/status</code> — System health, Gemini RPD &amp; publisher activity\n"
                "• <code>/sales [7d|30d|all]</code> — Cashflow pulse &amp; commission metrics\n"
                "• <code>/plan</code> — Interactive daily plan approval\n"
                "• <code>/withdraw [amount] [channel] [ref] [notes]</code> — Log a payout (supports receipt photo)\n"
                "• <code>/export [orders|analytics|products|withdrawals|full]</code> — Export XLSX workbook\n"
                "• <code>/jobs</code> — List automation schedules &amp; last run status\n"
                "• <code>/run &lt;job_name&gt;</code> — Run any schedule job immediately\n"
                "• <code>/accounts</code> &amp; <code>/account &lt;id_or_name&gt;</code> — Switch active workspace\n"
                "• <code>/unmatched</code> — Link raw products awaiting review\n"
                "• <code>/pause</code> &amp; <code>/resume</code> — Toggle automated publishing\n"
                "• <code>/music &lt;link&gt;</code> — Download &amp; normalize audio\n\n"
                "💡 <i>Drop any screenshot(s) or TikTok .xlsx export</i> to ingest orders immediately!"
            )
            await self._send(chat_id, help_msg)

        elif cmd in ("/analytics", "/views", "/topvideos"):
            req_range = self._parse_analytics_range(arg) if arg else None
            mode = "videos" if cmd in ("/views", "/topvideos") else "overview"
            await self._send_analytics_reply(chat_id, db, acct_id, range_key=req_range, mode=mode)

        elif cmd == "/accounts":
            accts = (await db.execute(select(Account).order_by(Account.id.asc()))).scalars().all()
            if not accts:
                await self._send(chat_id, "👤 Active account: <code>#1 Main Account</code>")
                return
            lines = ["👤 <b>Workspace Accounts</b>\n"]
            for a in accts:
                marker = " ✅ <b>[ACTIVE]</b>" if a.id == acct_id else ""
                handle_txt = f" ({esc(a.handle)})" if a.handle else ""
                lines.append(f"• <code>#{a.id}</code> <b>{esc(a.name)}</b>{handle_txt}{marker}")
            lines.append("\nSwitch with <code>/account &lt;id_or_name&gt;</code>")
            await self._send(chat_id, "\n".join(lines))

        elif cmd == "/account":
            if not arg:
                cur_label = await self._get_account_label(db, acct_id)
                await self._send(
                    chat_id,
                    f"👤 Current active account: <b>#{acct_id} {esc(cur_label)}</b>\n"
                    "Use <code>/account &lt;id_or_name&gt;</code> or <code>/accounts</code>.",
                )
                return
            accts = (await db.execute(select(Account).order_by(Account.id.asc()))).scalars().all()
            matched = None
            if arg.isdigit():
                target_id = int(arg)
                matched = next((a for a in accts if a.id == target_id), None)
            if not matched:
                needle = arg.strip().lower().lstrip("@")
                for a in accts:
                    if (
                        (a.slug and a.slug.lower() == needle)
                        or (a.handle and a.handle.lower().lstrip("@") == needle)
                        or a.name.lower() == needle
                        or needle in a.name.lower()
                    ):
                        matched = a
                        break
            if not matched:
                await self._send(chat_id, f"❌ No account matching <code>{esc(arg)}</code>. Use <code>/accounts</code> to list.")
                return
            await self._set_chat_account_id(db, chat_id, matched.id)
            new_badge = await self._workspace_badge(db, matched.id)
            await self._send(chat_id, f"✅ Switched chat workspace to <code>#{matched.id}</code> {new_badge}.")

        elif cmd == "/points":
            await self._send_points_reply(chat_id, db, acct_id)

        elif cmd == "/today":
            tz = await get_account_timezone(db, acct_id)
            tz_name = await get_account_timezone_name(db, acct_id)
            today_str = today_str_in_tz(tz)
            plan_res = await self.planner.generate_daily_plan(db, date_str=today_str, account_id=acct_id)
            slots = plan_res.get("slots", [])

            lines = [
                f"📅 <b>Today's Strategy Plan</b> · {badge}",
                f"🗓 <code>{esc(today_str)}</code> · 🕒 <i>{esc(tz_name)}</i>\n",
            ]
            if plan_res.get("discovery_reason"):
                lines.append(f"<i>{esc(plan_res['discovery_reason'])}</i>\n")
            for s in slots:
                status_icon = "✅" if s["status"] == "published" else "🎬" if s["status"] == "rendered" else "⏳"
                stype = s.get("slot_type")
                tier_icon = "🏆 " if stype == "winner" else ("🔭 " if stype == "discovery" else ("⚙️ " if stype == "explore" else ""))
                pts_snap = s.get("points_snapshot")
                pts_txt = f" <code>{pts_snap:+.1f} pts</code>" if pts_snap is not None else ""
                p_name = s.get("product_name") or f"Product #{s.get('product_id')}"
                lock_txt = " 🔒 [Locked]" if s.get("locked") else ""
                lines.append(
                    f"<b>{esc(s['scheduled_time'])}</b> {status_icon} {tier_icon}<code>{esc(p_name)}</code>{pts_txt}\n"
                    f"  └ Hook: <i>{esc(s.get('hook_style'))}</i>\n"
                    f"  └ Status: <code>{esc(s['status'])}</code>{lock_txt}"
                )
            await self._send(chat_id, "\n".join(lines))

        elif cmd == "/status":
            tz = await get_account_timezone(db, acct_id)
            tz_name = await get_account_timezone_name(db, acct_id)
            today_str = today_str_in_tz(tz)
            ai_stats = await get_db_quota_stats(db, account_id=acct_id)
            schedules = (
                await db.execute(select(Schedule).where(Schedule.account_id == acct_id))
            ).scalars().all()
            enabled_count = sum(1 for s in schedules if s.enabled)
            total_schedules = len(schedules)

            last_run = (
                await db.execute(
                    select(Run).where(Run.account_id == acct_id).order_by(Run.started_at.desc()).limit(1)
                )
            ).scalar_one_or_none()
            last_run_str = (
                f"{last_run.job_name} ({last_run.status})"
                if last_run
                else "No runs recorded yet"
            )

            api_service = "zernio" if provider == "zernio" else "buffer"
            pub_usage = (
                await db.execute(
                    select(APIUsage).where(
                        APIUsage.account_id == acct_id,
                        APIUsage.service == api_service,
                        APIUsage.day == today_str,
                    )
                )
            ).scalar_one_or_none()
            pub_usage_str = f"{pub_usage.requests_count} calls today" if pub_usage else "0 calls today"

            gemini_used = ai_stats.get("daily_requests_used", 0)
            gemini_limit = ai_stats.get("daily_limit", 500)
            key_state = "Configured" if ai_stats.get("has_api_key") else "Not Configured"

            status_msg = (
                f"⚡ <b>System Health & Telemetry</b> · {badge}\n\n"
                "• <b>Status:</b> <code>ONLINE (Docker Container)</code>\n"
                f"• <b>Account:</b> <code>#{acct_id}</code>\n"
                f"• <b>Publisher Provider:</b> <code>{esc(provider_label)}</code>\n"
                f"• <b>Active Schedules:</b> <code>{enabled_count}/{total_schedules} active</code>\n"
                f"• <b>Last Run:</b> <code>{esc(last_run_str)}</code>\n"
                f"• <b>Gemini AI Gateway:</b> <code>{gemini_used}/{gemini_limit} RPD ({esc(key_state)})</code>\n"
                f"• <b>{esc(provider_label)} API Activity:</b> <code>{esc(pub_usage_str)}</code>\n"
                f"• <b>Workspace Timezone:</b> <code>{esc(tz_name)}</code>"
            )
            await self._send(chat_id, status_msg)

        elif cmd == "/sales":
            tz = await get_account_timezone(db, acct_id)
            window_key = (arg or "all").strip().lower()
            if window_key in ("7", "7d", "week"):
                window_key = "7d"
                window_label = "Last 7 Days"
                cutoff_str = (now_in_tz(tz) - timedelta(days=7)).strftime("%Y-%m-%d")
            elif window_key in ("30", "30d", "month"):
                window_key = "30d"
                window_label = "Last 30 Days"
                cutoff_str = (now_in_tz(tz) - timedelta(days=30)).strftime("%Y-%m-%d")
            else:
                window_key = "all"
                window_label = "All Time"
                cutoff_str = None

            ord_stmt = select(
                func.count(Order.id).label("total_orders"),
                func.coalesce(func.sum(Order.gmv), 0.0).label("total_gmv"),
                func.coalesce(func.sum(Order.actual_commission), 0.0).label("settled_comm"),
                func.coalesce(func.sum(Order.est_commission), 0.0).label("est_comm"),
            ).where(
                Order.account_id == acct_id,
                Order.status_stage.notin_(["cancelled", "refunded"]),
            )
            if cutoff_str:
                ord_stmt = ord_stmt.where(Order.order_date >= cutoff_str)
            res = (await db.execute(ord_stmt)).one()

            lines = [
                f"💰 <b>Creator Cashflow Pulse</b> · {badge}",
                f"🗓 <i>{esc(window_label)} (excl. cancelled/refunded)</i>\n",
                f"• <b>Total Orders Logged:</b> <code>{int(res.total_orders):,}</code>",
                f"• <b>Gross Merchandise Value (GMV):</b> <code>₱{float(res.total_gmv):,.2f}</code>",
                f"• <b>Settled Commission:</b> <code>₱{float(res.settled_comm):,.2f}</code>",
                f"• <b>Estimated Pending Commission:</b> <code>₱{float(res.est_comm):,.2f}</code>",
            ]
            if await is_feature_enabled(db, "feature_withdrawal_tracker", acct_id):
                wd_stmt = select(func.coalesce(func.sum(Withdrawal.amount), 0.0)).where(
                    Withdrawal.account_id == acct_id,
                    Withdrawal.status != "void",
                )
                if cutoff_str:
                    wd_stmt = wd_stmt.where(Withdrawal.withdrawal_date >= cutoff_str)
                withdrawn_total = float((await db.execute(wd_stmt)).scalar() or 0.0)
                lines.append(f"• <b>Withdrawn ({esc(window_label)}):</b> <code>₱{withdrawn_total:,.2f}</code>")

            lines.append("\n📈 <i>Orders reconciled from XLSX reports &amp; screenshots.</i>")
            await self._send(chat_id, "\n".join(lines))

        elif cmd == "/plan":
            tz = await get_account_timezone(db, acct_id)
            today_str = today_str_in_tz(tz)
            plan_res = await self.planner.generate_daily_plan(db, date_str=today_str, account_id=acct_id)
            plan_id = plan_res.get("plan_id")
            cur_status = plan_res.get("status", "draft")

            keyboard = {
                "inline_keyboard": [
                    [
                        {"text": "✅ Approve Full Plan", "callback_data": f"plan:approve:{plan_id}"},
                        {"text": "🔄 Regenerate Slots", "callback_data": f"plan:regen:{plan_id}"},
                    ]
                ]
            }
            msg = (
                f"📋 <b>Plan Review for</b> <code>{esc(today_str)}</code> · {badge}\n"
                f"Current Status: <code>{esc(str(cur_status).upper())}</code>\n"
                f"Slots: <code>{plan_res.get('slots_count', 0)} slots ready for render.</code>"
            )
            await self._send(chat_id, msg, reply_markup=keyboard)

        elif cmd == "/withdraw":
            await self._handle_withdraw_command(
                caption=text,
                chat_id=chat_id,
                db=db,
                message=message,
            )

        elif cmd == "/export":
            await self._handle_export_command(arg=arg, chat_id=chat_id, db=db, acct_id=acct_id)

        elif cmd == "/jobs":
            schedules = (
                await db.execute(select(Schedule).where(Schedule.account_id == acct_id).order_by(Schedule.id.asc()))
            ).scalars().all()
            if not schedules:
                await self._send(chat_id, f"No automation schedules configured for {badge}.")
                return
            lines = [f"🕒 <b>Automation Schedules</b> · {badge}\n"]
            for s in schedules:
                icon = "🟢" if s.enabled else "⚪"
                jname = getattr(s, "job_type", None) or s.id
                cron_expr = getattr(s, "cron_expression", "")
                lines.append(f"{icon} <code>{esc(jname)}</code> (<code>{esc(cron_expr)}</code>) — last: <code>{esc(s.last_status or 'never')}</code>")
            lines.append("\nRun manually with <code>/run &lt;job_name&gt;</code>")
            await self._send(chat_id, "\n".join(lines))

        elif cmd == "/run":
            if not arg:
                await self._send(chat_id, "⚠️ Usage: <code>/run &lt;job_name&gt;</code> (use <code>/jobs</code> to list job names)")
                return
            await self._send(chat_id, f"▶️ Triggering job <code>{esc(arg)}</code> for {badge}...")
            try:
                from backend.app.services.scheduler import app_scheduler

                run_id = await app_scheduler.execute_job(arg, trigger_type="telegram", account_id=acct_id)
                run_row = await db.get(Run, run_id)
                status_label = run_row.status if run_row else "completed"
                err_note = f"\nError: <code>{esc(run_row.error_message)}</code>" if (run_row and run_row.error_message) else ""
                await self._send(
                    chat_id,
                    f"✅ Job <code>{esc(arg)}</code> finished — status: <code>{esc(status_label)}</code> (<code>{esc(run_id)}</code>){err_note}",
                )
            except Exception as exc:
                await self._send(chat_id, f"❌ Failed running <code>{esc(arg)}</code>: <code>{esc(exc)}</code>")

        elif cmd == "/pause":
            await set_setting(db, "posting_paused", "true", account_id=acct_id, actor="telegram_bot")
            await self._send(chat_id, f"⏸ <b>Automated posting PAUSED</b> ({badge}). Renders will queue without publishing.")

        elif cmd == "/resume":
            await set_setting(db, "posting_paused", "false", account_id=acct_id, actor="telegram_bot")
            await self._send(chat_id, f"▶️ <b>Automated posting RESUMED</b> ({badge}). Schedule publishing active.")

        elif cmd == "/unmatched":
            stmt = select(Alias).where(Alias.account_id == acct_id, Alias.status == "pending_review").limit(10)
            aliases = (await db.execute(stmt)).scalars().all()
            if not aliases:
                await self._send(chat_id, f"✨ All product aliases are mapped for {badge}! No unmatched products.")
                return

            msg_lines = [f"⚠️ <b>Unmatched Products Found</b> · {badge}\n"]
            for a in aliases:
                msg_lines.append(f"• <code>{esc(a.raw_alias)}</code> (Confidence: {a.confidence * 100:.0f}%)")
            msg_lines.append("\nOpen the web Review Queue to link with 1 tap.")
            await self._send(chat_id, "\n".join(msg_lines))

        elif cmd == "/music":
            if not arg:
                await self._send(chat_id, "⚠️ Usage: <code>/music &lt;tiktok-or-audio-link&gt;</code>")
                return
            await self._send(chat_id, f"🎵 Queued audio download: <code>{esc(arg)}</code>\nNormalizing to -14 LUFS in background...")
            try:
                track = await self.music.download_track_from_url(db, arg, account_id=acct_id)
                if track:
                    await self._send(chat_id, f"✅ Audio ready ({badge}): <b>{esc(track.title)}</b> ({track.bpm or 120} BPM)")
                else:
                    await self._send(chat_id, "❌ Could not process audio link.")
            except Exception as exc:
                logger.warning("Telegram /music download failed", url=arg, error=str(exc))
                await self._send(chat_id, f"❌ Could not process audio link: <code>{esc(exc)}</code>")

        else:
            await self._send(chat_id, f"❓ Unknown command <code>{esc(cmd)}</code>. Type <code>/help</code> for available commands.")

    @staticmethod
    def _parse_withdraw_args(raw_args: str) -> Tuple[Optional[float], str, Optional[str], Optional[str], Optional[str]]:
        """Parse `<amount> [channel] [reference_no] [notes...]` from Telegram input."""
        tokens = (raw_args or "").strip().split()
        if not tokens:
            return None, "gcash", None, None, "Amount is required."

        amt_clean = re.sub(r"[₱$,]|^php", "", tokens[0], flags=re.IGNORECASE).strip()
        try:
            amount = float(amt_clean)
        except ValueError:
            return None, "gcash", None, None, f"Invalid withdrawal amount '{tokens[0]}'."
        if amount <= 0:
            return None, "gcash", None, None, "Withdrawal amount must be greater than zero."

        channel = tokens[1].strip().lower()[:64] if len(tokens) >= 2 else "gcash"
        reference_no = tokens[2].strip()[:128] if len(tokens) >= 3 else None
        notes = " ".join(tokens[3:]).strip() if len(tokens) >= 4 else None
        return amount, channel, reference_no, notes, None

    async def _save_withdrawal_receipt(
        self,
        message: Optional[Dict[str, Any]],
        acct_id: int,
    ) -> Optional[str]:
        if not message:
            return None
        file_id: Optional[str] = None
        ext = ".jpg"
        if "photo" in message and message["photo"]:
            file_id = message["photo"][-1].get("file_id")
            ext = ".jpg"
        elif "document" in message and message["document"]:
            doc = message["document"]
            file_id = doc.get("file_id")
            fname = doc.get("file_name") or ""
            suffix = Path(fname).suffix.lower()
            ext = suffix if suffix in (".jpg", ".jpeg", ".png", ".webp", ".pdf") else ".bin"
        if not file_id:
            return None

        content = await self.client.get_file_bytes(file_id)
        if not content:
            return None

        target_dir = Path(settings.DATA_DIR) / "uploads" / "withdrawals"
        target_dir.mkdir(parents=True, exist_ok=True)
        fname = f"wd_{acct_id}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
        (target_dir / fname).write_bytes(content)
        return f"uploads/withdrawals/{fname}"

    async def _record_withdrawal_and_reply(
        self,
        db: AsyncSession,
        chat_id: int | str,
        acct_id: int,
        amount: float,
        channel: str,
        reference_no: Optional[str],
        notes: Optional[str],
        receipt_path: Optional[str] = None,
        message_id: Optional[Union[int, str]] = None,
    ) -> None:
        tz = await get_account_timezone(db, acct_id)
        withdrawal_date = today_str_in_tz(tz)
        currency = (await get_setting(db, "CURRENCY", account_id=acct_id) or "PHP").strip().upper()

        wd = Withdrawal(
            account_id=acct_id,
            amount=amount,
            currency=currency,
            channel=channel or "gcash",
            reference_no=reference_no,
            withdrawal_date=withdrawal_date,
            status="recorded",
            notes=notes,
            receipt_path=receipt_path,
            source="telegram",
            telegram_chat_id=str(chat_id),
            telegram_message_id=str(message_id) if message_id is not None else None,
        )
        db.add(wd)
        await db.commit()

        settled_comm = float(
            (
                await db.execute(
                    select(
                        func.coalesce(
                            func.sum(func.coalesce(Order.actual_commission, Order.est_commission, 0.0)),
                            0.0,
                        )
                    ).where(Order.account_id == acct_id, Order.status_stage == "settled")
                )
            ).scalar()
            or 0.0
        )
        total_withdrawn = float(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Withdrawal.amount), 0.0)).where(
                        Withdrawal.account_id == acct_id,
                        Withdrawal.status != "void",
                    )
                )
            ).scalar()
            or 0.0
        )
        acct_label = await self._get_account_label(db, acct_id)
        reply_html = format_withdrawal_logged(
            account_label=acct_label,
            amount=amount,
            currency=currency,
            channel=channel,
            withdrawal_date=withdrawal_date,
            reference_no=reference_no,
            notes=notes,
            settled_commission=settled_comm,
            total_withdrawn=total_withdrawn,
        )
        await self._send(chat_id, reply_html)

    async def _handle_withdraw_command(
        self,
        caption: str,
        chat_id: int | str,
        db: AsyncSession,
        message: Optional[Dict[str, Any]] = None,
    ) -> None:
        acct_id = await self._get_chat_account_id(db, chat_id)
        badge = await self._workspace_badge(db, acct_id)

        if not await is_feature_enabled(db, "feature_withdrawal_tracker", acct_id):
            await self._send(
                chat_id,
                f"🔒 <b>Payout &amp; Withdrawal Tracker is off</b> ({badge}).\n"
                "Enable <b>Payout &amp; Withdrawal Tracker</b> in Web <b>Settings → Optional Features</b> to log withdrawals here.",
            )
            return

        parts = (caption or "").strip().split(maxsplit=1)
        raw_args = parts[1].strip() if len(parts) > 1 else ""
        receipt_path = await self._save_withdrawal_receipt(message, acct_id)

        if not raw_args:
            await self._set_pending_action(
                db,
                chat_id,
                {"type": "withdraw_input", "receipt_path": receipt_path},
            )
            receipt_note = "\n📎 <i>Receipt attached — it will be linked once you reply with the amount.</i>" if receipt_path else ""
            await self._send(
                chat_id,
                f"💸 <b>Log a Payout / Withdrawal</b> · {badge}{receipt_note}\n\n"
                "Reply with:\n<code>&lt;amount&gt; [channel] [reference_no] [notes]</code>\n\n"
                "Example: <code>2500 gcash REF12345 Weekly payout</code>\n"
                "Or send <code>/cancel</code> to abort.",
            )
            return

        amount, channel, reference_no, notes, err = self._parse_withdraw_args(raw_args)
        if err or amount is None:
            await self._send(
                chat_id,
                f"⚠️ {esc(err or 'Invalid input.')}\n"
                "Usage: <code>/withdraw &lt;amount&gt; [channel] [reference_no] [notes]</code>",
            )
            return

        await self._pop_pending_action(db, chat_id)
        await self._record_withdrawal_and_reply(
            db=db,
            chat_id=chat_id,
            acct_id=acct_id,
            amount=amount,
            channel=channel,
            reference_no=reference_no,
            notes=notes,
            receipt_path=receipt_path,
            message_id=message.get("message_id") if message else None,
        )

    async def _handle_withdraw_media_followup(
        self,
        message: Dict[str, Any],
        chat_id: int | str,
        db: AsyncSession,
        pending: Dict[str, Any],
    ) -> None:
        acct_id = await self._get_chat_account_id(db, chat_id)
        receipt_path = await self._save_withdrawal_receipt(message, acct_id)
        if receipt_path:
            pending["receipt_path"] = receipt_path
            await self._set_pending_action(db, chat_id, pending)
            await self._send(
                chat_id,
                "📎 Receipt image attached! Now send <code>&lt;amount&gt; [channel] [reference_no] [notes]</code> (or <code>/cancel</code>).",
            )
        else:
            await self._send(chat_id, "⚠️ Could not read receipt file. Please send the withdrawal amount or <code>/cancel</code>.")

    async def _handle_export_command(
        self,
        arg: str,
        chat_id: int | str,
        db: AsyncSession,
        acct_id: int,
    ) -> None:
        badge = await self._workspace_badge(db, acct_id)
        if not await is_feature_enabled(db, "feature_telegram_exports", acct_id):
            await self._send(
                chat_id,
                f"🔒 <b>Telegram File &amp; Report Exports are off</b> ({badge}).\n"
                "Enable <b>Telegram File &amp; Report Exports</b> in Web <b>Settings → Optional Features</b>.",
            )
            return

        tokens = [t.strip().lower() for t in (arg or "").split() if t.strip()]
        raw_dataset = tokens[0] if tokens else "full"
        dataset = EXPORT_DATASET_ALIASES.get(raw_dataset)
        if not dataset:
            await self._send(
                chat_id,
                "⚠️ Usage: <code>/export [orders|analytics|products|withdrawals|full] [7d|30d|all]</code>",
            )
            return

        range_key = tokens[1] if len(tokens) > 1 else "all"
        if range_key not in ("7d", "14d", "30d", "mtd", "all"):
            range_key = "all"

        try:
            from backend.app.services.exports import build_dataset_rows, render_xlsx_bytes
        except ImportError as exc:
            await self._send(chat_id, f"❌ Export service unavailable: <code>{esc(exc)}</code>")
            return

        tz = await get_account_timezone(db, acct_id)
        today_str = today_str_in_tz(tz)
        start_date: Optional[str] = None
        end_date: Optional[str] = None
        if range_key in ("7d", "14d", "30d"):
            days = int(range_key[:-1])
            start_date = (now_in_tz(tz) - timedelta(days=days)).strftime("%Y-%m-%d")
            end_date = today_str
        elif range_key == "mtd":
            start_date = now_in_tz(tz).strftime("%Y-%m-01")
            end_date = today_str

        built = await build_dataset_rows(
            db,
            account_id=acct_id,
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
        )

        if "sheets" in built and isinstance(built["sheets"], dict):
            sheets = built["sheets"]
            row_count = sum(len(rows) for _, rows in sheets.values())
        else:
            sheet_title = str(built.get("title") or dataset.title())
            cols = list(built.get("columns") or [])
            rows = list(built.get("rows") or [])
            sheets = {sheet_title: (cols, rows)}
            row_count = len(rows)

        xlsx_bytes = render_xlsx_bytes(sheets)

        acct_label = await self._get_account_label(db, acct_id)
        range_label = f"{start_date} → {end_date}" if (start_date and end_date) else "All Time"
        display_dataset = "full" if dataset == "full_workbook" else dataset
        caption = format_export_caption(
            account_label=acct_label,
            dataset=display_dataset,
            fmt="xlsx",
            row_count=row_count,
            date_range=range_label,
        )
        filename = f"autopilot_{display_dataset}_{today_str}.xlsx"
        res = await self.client.send_document(
            chat_id,
            xlsx_bytes,
            filename=filename,
            caption=caption,
            parse_mode="HTML",
        )
        if not res.get("ok"):
            await self._send(chat_id, f"❌ Failed sending export: <code>{esc(res.get('error', 'unknown error'))}</code>")

    async def _handle_media_batch(self, messages: List[Dict[str, Any]], chat_id: int | str, db: AsyncSession) -> None:
        """Download single photo/document OR entire Telegram album and process as one batch."""
        acct_id = await self._get_chat_account_id(db, chat_id)
        badge = await self._workspace_badge(db, acct_id)
        count = len(messages)
        label = f"{count} files" if count > 1 else "file"
        await self._send(chat_id, f"📥 <b>Receiving {esc(label)}...</b> ({badge})\nProcessing through ingest pipeline.")

        # Refresh AI gateway with current DB vault keys unless running in mock test mode
        if not self.client.mock_mode:
            live_gw = await AIGateway.from_db(db, account_id=acct_id)
            self.ai = live_gw
            self.ingest.ai_gateway = live_gw

        # Download files concurrently so multi-screenshot albums don't sit idle waiting serially
        download_sem = asyncio.Semaphore(4)

        async def _download_msg(idx: int, msg: Dict[str, Any]) -> Tuple[int, Optional[str], Optional[bytes]]:
            file_id = None
            filename = "upload"
            if "document" in msg:
                doc = msg["document"]
                file_id = doc.get("file_id")
                filename = doc.get("file_name") or "orders.xlsx"
            elif "photo" in msg:
                photos = msg["photo"]
                file_id = photos[-1].get("file_id")
                filename = f"screenshot_{datetime.utcnow().strftime('%H%M%S_%f')}_{idx}.jpg"
            if not file_id:
                return idx, None, None
            async with download_sem:
                data = await self.client.get_file_bytes(file_id)
            return idx, filename, data

        downloaded = await asyncio.gather(*[_download_msg(i, m) for i, m in enumerate(messages)])

        upload_ids: List[int] = []
        uploaded_records = []
        mock_only = False

        for _, filename, file_bytes in sorted(downloaded, key=lambda x: x[0]):
            if not filename:
                continue
            if not file_bytes:
                await self._send(chat_id, f"❌ Failed to download <code>{esc(filename)}</code> from Telegram.")
                continue

            if self.client.mock_mode and file_bytes == b"MOCK_MEDIA_BYTES":
                mock_only = True

            upload, is_new = await self.ingest.ingest_file(
                db=db,
                filename=filename,
                file_bytes=file_bytes,
                source_channel="telegram",
                account_id=acct_id,
                initial_status="claimed",
            )
            uploaded_records.append((upload, is_new))
            if upload.status in ("pending", "claimed", "failed"):
                upload_ids.append(upload.id)

        if not uploaded_records:
            return

        if mock_only:
            first = uploaded_records[0][0]
            first.status = "completed"
            await db.commit()
            reply = (
                f"✅ <b>File Processed Successfully!</b> · {badge}\n"
                f"• Status: <code>{esc(first.status)}</code>\n"
                f"• Type: <code>{esc(first.file_type)}</code>\n"
                f"• File Hash: <code>{esc(first.file_hash[:12])}...</code>"
            )
            await self._send(chat_id, reply)
            return

        try:
            summary = await self.ingest.process_batch_uploads(db, upload_ids=upload_ids, allow_claimed=True)
            errors = summary.get("errors") or []
            if errors and summary.get("orders_upserted", 0) == 0:
                await self._send(chat_id, "⚠️ Ingest error:\n• " + "\n• ".join(esc(e) for e in errors[:5]))
                return

            ins = int(summary.get("orders_inserted", 0) or 0)
            upd = int(summary.get("orders_updated", 0) or 0)
            unch = int(summary.get("orders_unchanged", 0) or 0)
            dup_note = " (some duplicate files skipped)" if any(not is_new for _, is_new in uploaded_records) else ""
            reply_lines = [
                f"✅ <b>File Processed Successfully!</b> · {badge} ({len(uploaded_records)} file(s){esc(dup_note)})",
                f"• <b>New Orders Inserted:</b> <code>{ins}</code>",
                f"• <b>Existing Orders Updated:</b> <code>{upd}</code>",
                f"• <b>Unchanged:</b> <code>{unch}</code>",
            ]
            if ins == 0 and upd == 0 and unch > 0:
                reply_lines.append(
                    "ℹ️ <i>All extracted Order IDs already exist in your ledger with the same status &amp; amounts.</i>"
                )
            if summary.get("review_required", 0) > 0:
                reply_lines.append(
                    f"• ⚠️ <b>Needs Review:</b> <code>{summary['review_required']}</code> item(s) sent to Web Review Queue"
                )
            if errors:
                reply_lines.append("⚠️ Partial warnings: " + esc("; ".join(errors[:2])))
            await self._send(chat_id, "\n".join(reply_lines))
        except Exception as e:
            logger.error("Telegram media ingest failed", error=str(e))
            await self._send(chat_id, f"⚠️ Extraction error: <code>{esc(str(e))}</code>")

    async def _handle_callback_query(self, cb: Dict[str, Any], db: AsyncSession) -> None:
        cb_id = cb.get("id")
        data = cb.get("data", "")
        msg = cb.get("message", {})
        chat_id = msg.get("chat", {}).get("id")

        if not self.is_allowed(chat_id):
            return

        acct_id = await self._get_chat_account_id(db, chat_id)
        badge = await self._workspace_badge(db, acct_id)

        if data.startswith("plan:approve:"):
            raw_id = data.split(":")[-1]
            plan_id = int(raw_id) if raw_id.isdigit() else 0
            plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalars().first()
            if not plan:
                await self.client.answer_callback_query(cb_id, text="Plan not found")
                await self._send(chat_id, f"⚠️ Plan <code>#{plan_id}</code> was not found.")
                return
            plan_acct_id = int(getattr(plan, "account_id", 1) or 1)
            if plan_acct_id != acct_id:
                await self.client.answer_callback_query(cb_id, text="Plan belongs to another workspace")
                await self._send(
                    chat_id,
                    f"⚠️ Plan <code>#{plan_id}</code> belongs to workspace <code>#{plan_acct_id}</code>, "
                    f"while this chat is active on <code>#{acct_id}</code>.\n"
                    f"Switch with <code>/account {plan_acct_id}</code> first.",
                )
                return

            plan.status = "approved"
            slots = (await db.execute(select(PlanSlot).where(PlanSlot.plan_id == plan.id))).scalars().all()
            for s in slots:
                if s.status == "pending":
                    s.status = "approved"
            await db.commit()
            await self.client.answer_callback_query(cb_id, text="Plan approved!")
            await self._send(
                chat_id,
                f"✅ <b>Plan #{plan_id} Approved!</b> ({badge})\nRender pipeline will run at scheduled time.",
            )
        elif data.startswith("plan:regen:"):
            raw_id = data.split(":")[-1]
            plan_id = int(raw_id) if raw_id.isdigit() else None
            plan_rec = await db.get(Plan, plan_id) if plan_id else None
            target_acct = int(getattr(plan_rec, "account_id", None) or acct_id or 1)
            if target_acct != acct_id:
                await self.client.answer_callback_query(cb_id, text="Plan belongs to another workspace")
                await self._send(
                    chat_id,
                    f"⚠️ Plan <code>#{plan_id}</code> belongs to workspace <code>#{target_acct}</code>. "
                    f"Switch with <code>/account {target_acct}</code> first.",
                )
                return
            tz = await get_account_timezone(db, target_acct)
            today_str = today_str_in_tz(tz)
            await self.planner.generate_daily_plan(
                db,
                date_str=today_str,
                force_regenerate=True,
                account_id=target_acct,
            )
            await self.client.answer_callback_query(cb_id, text="Slots regenerated!")
            await self._send(chat_id, f"🔄 <b>Slots regenerated</b> for <code>{esc(today_str)}</code> ({badge}). Type <code>/today</code> to inspect updated slots.")
        elif data.startswith("analytics:"):
            parts = data.split(":")
            action = parts[1] if len(parts) > 1 else "report"
            r_key = self._parse_analytics_range(parts[2] if len(parts) > 2 else "7d")
            provider = await get_publisher_provider(db, acct_id)
            provider_label = "Zernio" if provider == "zernio" else "Buffer"

            if not await is_telegram_analytics_commands_enabled(db, account_id=acct_id):
                await self.client.answer_callback_query(cb_id, text="Disabled in Settings")
                await self._send(
                    chat_id,
                    "🔒 <b>Telegram analytics requests are disabled.</b>\n"
                    "Enable <b>Allow On-Demand Analytics Requests</b> in Web Settings → Telegram &amp; Analytics.",
                )
                return

            if action == "sync":
                await self.client.answer_callback_query(cb_id, text=f"Syncing {provider_label} metrics...")
                try:
                    from backend.app.services.scheduler import app_scheduler

                    await app_scheduler.execute_job("metrics_sync", trigger_type="telegram", account_id=acct_id)
                except Exception as exc:
                    await self._send(chat_id, f"⚠️ {esc(provider_label)} sync warning: <code>{esc(exc)}</code>")
                await self._send_analytics_reply(chat_id, db, acct_id, range_key=r_key, mode="overview")
            elif action == "videos":
                await self.client.answer_callback_query(cb_id, text=f"Loading top videos ({r_key})...")
                await self._send_analytics_reply(chat_id, db, acct_id, range_key=r_key, mode="videos")
            else:
                await self.client.answer_callback_query(cb_id, text=f"Loading analytics ({r_key})...")
                await self._send_analytics_reply(chat_id, db, acct_id, range_key=r_key, mode="overview")

    def _parse_analytics_range(self, raw: Optional[str], fallback: str = "7d") -> str:
        val = (raw or "").strip().lower()
        if not val:
            return fallback
        if val in ("7", "7d", "week", "7days"):
            return "7d"
        if val in ("14", "14d", "2w", "14days"):
            return "14d"
        if val in ("30", "30d", "month", "30days"):
            return "30d"
        if val in ("mtd", "month-to-date"):
            return "mtd"
        if val in ("all", "all-time", "alltime"):
            return "all"
        return fallback

    def _analytics_reply_markup(self, range_key: str, provider: str = "zernio") -> Dict[str, Any]:
        provider_label = "Zernio" if (provider or "").strip().lower() == "zernio" else "Buffer"
        return {
            "inline_keyboard": [
                [
                    {"text": "📊 7 Days", "callback_data": "analytics:report:7d"},
                    {"text": "📆 30 Days", "callback_data": "analytics:report:30d"},
                    {"text": "🏆 Top Videos", "callback_data": f"analytics:videos:{range_key}"},
                ],
                [
                    {"text": f"🔄 Sync {provider_label} & Refresh", "callback_data": f"analytics:sync:{range_key}"},
                ],
            ]
        }

    async def _send_analytics_reply(
        self,
        chat_id: int | str,
        db: AsyncSession,
        account_id: int,
        range_key: Optional[str] = None,
        mode: str = "overview",
    ) -> None:
        if not await is_telegram_analytics_commands_enabled(db, account_id=account_id):
            await self._send(
                chat_id,
                "🔒 <b>Telegram analytics requests are disabled.</b>\n"
                "Enable <b>Allow On-Demand Analytics Requests in Telegram</b> in Web Settings → Telegram &amp; Analytics.",
            )
            return

        eff_range = range_key or await get_telegram_analytics_default_range(db, account_id=account_id)
        provider = await get_publisher_provider(db, account_id)
        report = await build_telegram_analytics_report(
            db,
            account_id=account_id,
            range_key=eff_range,
            mode=mode,
            fmt="html",
        )
        await self._send(
            chat_id,
            report,
            reply_markup=self._analytics_reply_markup(eff_range, provider=provider),
        )

    async def _send_points_reply(
        self,
        chat_id: int | str,
        db: AsyncSession,
        account_id: int,
    ) -> None:
        from backend.app.services.analytics.points import get_product_points_leaderboard

        badge = await self._workspace_badge(db, account_id)
        board = await get_product_points_leaderboard(db, account_id=account_id)
        prods = board.get("products", [])
        baselines = board.get("baselines", {})
        lines = [
            f"🏆 <b>Product Points Leaderboard</b> · {badge} (<code>{esc(board.get('as_of_date', ''))}</code>)",
            f"Median Views: <code>{baselines.get('median_views', 250)}</code> | Matured Posts: <code>{board.get('matured_posts_count', 0)}</code>"
            + (" <i>(Learning Mode)</i>" if board.get("learning_mode") else ""),
            "",
        ]
        if not prods:
            lines.append("No active products in catalog.")
        else:
            for idx, r in enumerate(prods[:10], start=1):
                tier = r.get("tier", "NEUTRAL")
                icon = "🏆" if tier == "WINNER" else ("📈" if tier == "RISING" else ("🧊" if tier == "COLD" else "▫️"))
                pts = float(r.get("points", 0.0) or 0.0)
                trend = r.get("trend", "NEW")
                delta = float(r.get("delta_7d", 0.0) or 0.0)
                trend_txt = "NEW" if trend == "NEW" else f"{'▲' if delta > 0 else ('▼' if delta < 0 else '•')}{delta:+.1f}"
                cd_txt = f" ⏸Cooldown {r['cooldown_remaining_days']}d" if r.get("in_cooldown") else ""
                lines.append(
                    f"{idx}. {icon} <b>{esc(r['product_name'])}</b> — <code>{pts:+.1f} pts</code> "
                    f"({esc(tier)}, {esc(trend_txt)}, {r['total_posts']}p){esc(cd_txt)}"
                )
            untested = [r["product_name"] for r in prods if r.get("total_posts", 0) == 0]
            if untested:
                lines.append("\n🔭 <b>Discovery Queue (0 posts):</b> " + ", ".join(esc(u) for u in untested[:5]))
        await self._send(chat_id, "\n".join(lines))

    async def _handle_free_text_assistant(
        self,
        text: str,
        chat_id: int | str,
        db: AsyncSession,
        message: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Contextual Assistant for pending actions, analytics queries & creator questions."""
        acct_id = await self._get_chat_account_id(db, chat_id)
        badge = await self._workspace_badge(db, acct_id)

        pending = await self._get_pending_action(db, chat_id)
        if pending and pending.get("type") == "withdraw_input":
            if not await is_feature_enabled(db, "feature_withdrawal_tracker", acct_id):
                await self._pop_pending_action(db, chat_id)
                await self._send(chat_id, f"🔒 Payout &amp; Withdrawal Tracker is disabled ({badge}).")
                return

            amount, channel, reference_no, notes, err = self._parse_withdraw_args(text)
            if err or amount is None:
                await self._send(
                    chat_id,
                    f"⚠️ {esc(err or 'Invalid input.')}\n"
                    "Reply with <code>&lt;amount&gt; [channel] [reference_no] [notes]</code> or send <code>/cancel</code>.",
                )
                return

            await self._pop_pending_action(db, chat_id)
            await self._record_withdrawal_and_reply(
                db=db,
                chat_id=chat_id,
                acct_id=acct_id,
                amount=amount,
                channel=channel,
                reference_no=reference_no,
                notes=notes,
                receipt_path=pending.get("receipt_path"),
                message_id=message.get("message_id") if message else None,
            )
            return

        if ANALYTICS_INTENT_RE.search(text or ""):
            lower = (text or "").lower()
            inferred_range: Optional[str] = None
            if "month to date" in lower or "mtd" in lower:
                inferred_range = "mtd"
            elif "30" in lower or "month" in lower:
                inferred_range = "30d"
            elif "14" in lower or "2 week" in lower or "two week" in lower:
                inferred_range = "14d"
            elif "all time" in lower or "all-time" in lower or "overall" in lower:
                inferred_range = "all"
            elif "7" in lower or "week" in lower:
                inferred_range = "7d"
            mode = "videos" if re.search(r"\b(videos?|posts?|top|rank|leaderboard)\b", lower) else "overview"
            await self._send_analytics_reply(chat_id, db, acct_id, range_key=inferred_range, mode=mode)
            return

        prod_count = (
            await db.execute(select(func.count(Product.id)).where(Product.account_id == acct_id))
        ).scalar() or 0
        response_text = (
            f"🤖 <b>Creator AI Pulse</b> · {badge}\n\n"
            f"I analyzed your request: <b>\"{esc(text)}\"</b>\n\n"
            f"You currently have <code>{prod_count}</code> products active in your catalog. "
            "For today's recommended hooks and optimal posting windows, check "
            "<code>/today</code>, <code>/sales</code>, <code>/analytics</code>, or <code>/status</code>."
        )
        await self._send(chat_id, response_text)
