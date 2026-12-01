import asyncio
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from backend.app.core.config import settings
from backend.app.core.database import AsyncSessionLocal
from backend.app.core.logging import logger
from backend.app.models.models import Account, Schedule
from backend.app.services.job_queue import job_queue


def schedule_id_for_account(job_type: str, account_id: int = 1) -> str:
    acct = int(account_id or 1)
    return job_type if acct == 1 else f"acct_{acct}_{job_type}"

DEFAULT_SCHEDULES = [
    {
        "id": "upload_reminder_daily",
        "name": "Daily Screenshot Upload Reminder (11:55 PM)",
        "description": "Reminds you via Telegram & In-App Bell at 23:55 if no daily TikTok order screenshots were uploaded yet.",
        "cron_expression": "55 23 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "always_remind": False,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": False,
            "max_retries": 0,
            "timeout_minutes": 3,
        },
    },
    {
        "id": "nightly_orders_sync",
        "name": "Nightly Orders & Multi-File Sync",
        "description": "Imports settled & pending TikTok affiliate orders and reconciles multi-file XLSX/CSV exports.",
        "cron_expression": "57 23 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "lookback_days": 14,
            "auto_reconcile": True,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 15,
        },
    },
    {
        "id": "nightly_reminder",
        "name": "Nightly Sales Reminder & Pipeline Pulse",
        "description": "Sends end-of-day GMV summary, commission pulse, and pending slot reminders.",
        "cron_expression": "59 23 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "include_pending_slots": True,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": False,
            "max_retries": 1,
            "timeout_minutes": 5,
        },
    },
    {
        "id": "upload_reminder_weekly_xlsx",
        "name": "Weekly Monday XLSX Sales Reminder (00:05)",
        "description": "Reminds you every Monday at 00:05 to export & upload last week's official TikTok Affiliate Orders XLSX report.",
        "cron_expression": "5 0 * * 1",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "always_remind": False,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": False,
            "max_retries": 0,
            "timeout_minutes": 3,
        },
    },
    {
        "id": "daily_planner",
        "name": "Daily Strategy & Brain Planner",
        "description": "Evaluates 14d-decayed product/hook points and builds today's distinct slots (Winners + Dynamic Discovery), then notifies Telegram.",
        "cron_expression": "30 0 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "slots_per_day": 6,
            "discovery_slots": 2,
            "avoid_consecutive_days": True,
            "auto_approve": True,
            "prioritize_top_gmv": True,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 10,
        },
    },
    {
        "id": "video_render_pipeline",
        "name": "Video Auto-Editor Render Pipeline",
        "description": "Renders today's planned videos with FFmpeg beat-sync & AI SEO hooks, then sends a Telegram review alert once done.",
        "cron_expression": "0 1 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "max_renders_per_run": 15,
            "default_style_id": "default",
            "auto_sync_beat": True,
            "random_music_fallback": True,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": True,
            "max_retries": 1,
            "timeout_minutes": 45,
        },
    },
    {
        "id": "buffer_poster_sync",
        "name": "Buffer / Zernio Batch Publisher",
        "description": "Pushes rendered videos to Buffer Queue or queues/schedules them for Zernio direct TikTok posting.",
        "cron_expression": "30 2 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "publish_mode": "queue",
            "batch_limit": 15,
            "require_fingerprint": True,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 15,
        },
    },
    {
        "id": "app_slot_dispatcher",
        "name": "In-App Zernio Auto-Post Dispatcher",
        "description": "Auto-edits upcoming unrendered plan slots before their slot time and dispatches due videos straight to Zernio (publishNow) on their configured local slot times.",
        "cron_expression": "*/2 * * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "max_posts_per_tick": 1,
            "daily_post_cap": 15,
            "auto_edit_upcoming_slots": True,
            "auto_edit_lead_minutes": 30,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "min_post_spacing_minutes": 15,
            "notify_telegram": True,
            "retry_on_failure": False,
            "max_retries": 0,
            "timeout_minutes": 10,
        },
    },
    {
        "id": "zernio_live_metrics_sync",
        "name": "Zernio Live Video Views Sync (15m)",
        "description": "Polls Zernio TikTok video analytics every 15 minutes for recently published Zernio posts so Today's Video Pulse stays fresh.",
        "cron_expression": "*/15 * * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "lookback_days": 3,
            "notify_telegram": False,
            "retry_on_failure": False,
            "max_retries": 0,
            "timeout_minutes": 5,
        },
    },
    {
        "id": "media_cleanup",
        "name": "Hosted Media & Temp Cache Cleanup",
        "description": "Prunes expired preview renders and old temporary render workspaces past retention.",
        "cron_expression": "0 4 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "retention_days": 14,
            "clean_preview_cache": True,
            "dry_run": False,
            "notify_telegram": False,
            "retry_on_failure": False,
            "max_retries": 1,
            "timeout_minutes": 15,
        },
    },
    {
        "id": "metrics_sync",
        "name": "Buffer & Zernio TikTok Metrics Sync",
        "description": "Pulls real post performance metrics from Buffer / Zernio and updates leaderboards.",
        "cron_expression": "30 8 * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "lookback_days": 14,
            "update_hook_bandit": True,
            "notify_telegram": False,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 10,
        },
    },
    {
        "id": "weekly_report",
        "name": "Sunday Strategy & Weekly Report Engine",
        "description": "Generates weekly GMV breakdown, winning hooks report, and next-week product scorecards.",
        "cron_expression": "0 9 * * 0",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "lookback_days": 7,
            "include_ai_recommendations": True,
            "notify_telegram": True,
            "safe_mode_skip_missed": True,
            "missed_grace_minutes": 10,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 10,
        },
    },
    {
        "id": "ingest_check",
        "name": "Continuous Ingest & Inbox Poll",
        "description": "Polls inbox/ingest folders for newly dropped files or pending uploads and reconciles orders.",
        "cron_expression": "*/5 * * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "batch_limit": 50,
            "auto_parse_captions": True,
            "notify_telegram": False,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 10,
        },
    },
    {
        "id": "drive_sync",
        "name": "Google Drive Video & Footage Sync",
        "description": "Synchronizes raw product B-roll clips from Google Drive and deduplicates by SHA-256.",
        "cron_expression": "*/5 * * * *",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "max_files_per_sync": 25,
            "dedupe_sha256": True,
            "auto_generate_thumbs": True,
            "notify_telegram": False,
            "retry_on_failure": True,
            "max_retries": 2,
            "timeout_minutes": 20,
        },
    },
    {
        "id": "ytdlp_update",
        "name": "yt-dlp Engine Weekly Auto-Update",
        "description": "Keeps media downloader binary up to date so audio/video extraction stays reliable.",
        "cron_expression": "0 3 * * 0",
        "enabled": True,
        "timezone": "Asia/Manila",
        "settings": {
            "channel": "stable",
            "verify_binary": True,
            "notify_telegram": False,
            "retry_on_failure": True,
            "max_retries": 1,
            "timeout_minutes": 10,
        },
    },
]

DEFAULT_SCHEDULE_MAP: Dict[str, Dict[str, Any]] = {s["id"]: s for s in DEFAULT_SCHEDULES}

POLLING_JOB_TYPES = {"app_slot_dispatcher", "ingest_check", "drive_sync", "zernio_live_metrics_sync"}


def compute_previous_fire_time(
    cron_expression: str,
    timezone_str: str,
    now_dt: Optional[datetime] = None,
) -> Optional[datetime]:
    """Return the most recent scheduled fire time at/before now_dt for non-polling crons."""
    expr = " ".join((cron_expression or "").strip().split())
    parts = expr.split(" ")
    if len(parts) != 5:
        return None
    minute_field, hour_field = parts[0], parts[1]
    if minute_field.startswith("*/") or minute_field == "*" or hour_field.startswith("*/") or hour_field == "*":
        return None
    try:
        trigger = validate_cron_and_timezone(expr, timezone_str)
        tz = ZoneInfo((timezone_str or "Asia/Manila").strip())
        if now_dt is None:
            ref_now = datetime.now(tz)
        elif now_dt.tzinfo is None:
            ref_now = now_dt.replace(tzinfo=tz)
        else:
            ref_now = now_dt.astimezone(tz)
        probe = ref_now - timedelta(days=8)
        prev: Optional[datetime] = None
        last_fire: Optional[datetime] = None
        for _ in range(20):
            nxt = trigger.get_next_fire_time(prev, probe)
            if nxt is None or nxt > ref_now:
                break
            last_fire = nxt
            prev = nxt
            probe = nxt
        return last_fire
    except Exception:
        return None


async def resolve_safe_mode_settings(
    db: Any,
    account_id: int,
    job_settings: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, int, int]:
    """Resolve per-account Safe Mode toggle, missed-window grace buffer (min), and min post spacing (min)."""
    from backend.app.services.account_config import get_setting

    cfg = job_settings or {}
    acct_id = int(account_id or 1)

    safe_raw = await get_setting(db, "SCHEDULE_SAFE_MODE", account_id=acct_id, follow_link=False)
    if safe_raw is not None and safe_raw.strip() != "":
        safe_mode = safe_raw.strip().lower() in ("true", "1", "yes", "on")
    elif "safe_mode_skip_missed" in cfg:
        safe_mode = bool(cfg.get("safe_mode_skip_missed"))
    else:
        safe_mode = True

    grace_raw = await get_setting(db, "SCHEDULE_MISSED_GRACE_MINUTES", account_id=acct_id, follow_link=False)
    if grace_raw is not None and grace_raw.strip() != "":
        try:
            grace = int(float(grace_raw.strip()))
        except Exception:
            grace = 10
    elif cfg.get("missed_grace_minutes") is not None:
        try:
            grace = int(float(cfg.get("missed_grace_minutes")))
        except Exception:
            grace = 10
    else:
        grace = 10
    grace = max(1, min(120, grace))

    spacing_raw = await get_setting(db, "SCHEDULE_MIN_POST_SPACING_MINUTES", account_id=acct_id, follow_link=False)
    if spacing_raw is not None and spacing_raw.strip() != "":
        try:
            spacing = int(float(spacing_raw.strip()))
        except Exception:
            spacing = 15
    elif cfg.get("min_post_spacing_minutes") is not None:
        try:
            spacing = int(float(cfg.get("min_post_spacing_minutes")))
        except Exception:
            spacing = 15
    else:
        spacing = 15
    spacing = max(0, min(240, spacing))

    return safe_mode, grace, spacing


def validate_cron_and_timezone(cron_expression: str, timezone_str: str) -> CronTrigger:
    expr = " ".join((cron_expression or "").strip().split())
    parts = expr.split(" ")
    if len(parts) != 5:
        raise ValueError("Cron expression must have exactly 5 space-separated fields (min hour day month weekday).")
    try:
        tz = ZoneInfo((timezone_str or "Asia/Manila").strip())
    except Exception as exc:
        raise ValueError(f"Invalid timezone '{timezone_str}': {exc}") from exc
    try:
        return CronTrigger.from_crontab(expr, timezone=tz)
    except Exception as exc:
        raise ValueError(f"Invalid cron expression '{expr}': {exc}") from exc


def compute_next_run(cron_expression: str, timezone_str: str, enabled: bool) -> Optional[datetime]:
    if not enabled:
        return None
    try:
        trigger = validate_cron_and_timezone(cron_expression, timezone_str)
        tz = ZoneInfo((timezone_str or "Asia/Manila").strip())
        nxt = trigger.get_next_fire_time(None, datetime.now(tz))
        if not nxt:
            return None
        return nxt.astimezone(dt_timezone.utc).replace(tzinfo=None)
    except Exception:
        return None


def get_schedule_settings(schedule_id: str, settings_json: Optional[str]) -> Dict[str, Any]:
    defaults = dict(DEFAULT_SCHEDULE_MAP.get(schedule_id, {}).get("settings", {}))
    if settings_json:
        try:
            stored = json.loads(settings_json)
            if isinstance(stored, dict):
                defaults.update(stored)
        except Exception:
            pass
    return defaults


class AppScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler()
        self.job_registry: dict[str, Any] = {}
        self._handlers_loaded = False

    def register_handler(self, job_id: str, handler: Any):
        self.job_registry[job_id] = handler

    def _ensure_builtin_handlers(self):
        if self._handlers_loaded:
            return
        from backend.app.services.jobs.handlers import BUILTIN_JOB_HANDLERS

        for job_id, fn in BUILTIN_JOB_HANDLERS.items():
            if job_id not in self.job_registry:
                self.job_registry[job_id] = fn
        self._handlers_loaded = True

    async def execute_job(
        self,
        job_id: str,
        trigger_type: str = "scheduled",
        account_id: Optional[int] = None,
    ) -> str:
        self._ensure_builtin_handlers()

        job_settings: Dict[str, Any] = {}
        resolved_sched_id = job_id
        acct_id = int(account_id or 1)
        handler_key = job_id
        sched_cron: Optional[str] = None
        sched_tz: str = "Asia/Manila"
        safe_mode_enabled = True
        grace_minutes = 10

        async with AsyncSessionLocal() as session:
            sched = (await session.execute(select(Schedule).where(Schedule.id == job_id))).scalar_one_or_none()
            if not sched and account_id and int(account_id) > 1:
                alt_id = schedule_id_for_account(job_id, int(account_id))
                sched = (await session.execute(select(Schedule).where(Schedule.id == alt_id))).scalar_one_or_none()
                if sched:
                    resolved_sched_id = sched.id
            if sched:
                acct_id = int(getattr(sched, "account_id", 1) or 1)
                handler_key = getattr(sched, "job_type", None) or sched.id
                job_settings = get_schedule_settings(handler_key, sched.settings_json)
                sched_cron = sched.cron_expression
                sched_tz = sched.timezone or "Asia/Manila"
            safe_mode_enabled, grace_minutes, _ = await resolve_safe_mode_settings(session, acct_id, job_settings)

        logger.info("Executing job", job_id=resolved_sched_id, handler=handler_key, account_id=acct_id, trigger=trigger_type)
        run_id = await job_queue.create_run(resolved_sched_id, trigger_type=trigger_type, account_id=acct_id)

        await job_queue.log(
            run_id,
            f"Job '{resolved_sched_id}' (account #{acct_id}) started via {trigger_type} trigger. Settings: {json.dumps(job_settings)}",
        )

        if trigger_type == "scheduled" and safe_mode_enabled and sched_cron and handler_key not in POLLING_JOB_TYPES:
            prev_fire = compute_previous_fire_time(sched_cron, sched_tz)
            if prev_fire is not None:
                now_local = datetime.now(ZoneInfo(sched_tz))
                lag = now_local - prev_fire
                if lag > timedelta(minutes=grace_minutes, seconds=30):
                    skip_msg = (
                        f"Skipped by Safe Mode: scheduled fire time ({prev_fire.strftime('%H:%M %Z')}) "
                        f"passed {lag.total_seconds() / 60:.1f}m ago (buffer: {grace_minutes}m)."
                    )
                    logger.warning("schedule_skipped_by_safe_mode", job_id=resolved_sched_id, account_id=acct_id, lag_minutes=round(lag.total_seconds() / 60, 1))
                    await job_queue.log(run_id, skip_msg, level="WARN")
                    await job_queue.complete_run(run_id, status="skipped")
                    async with AsyncSessionLocal() as session:
                        sched_row = (await session.execute(select(Schedule).where(Schedule.id == resolved_sched_id))).scalar_one_or_none()
                        if sched_row:
                            sched_row.last_run_at = datetime.utcnow()
                            sched_row.last_status = "skipped"
                            sched_row.next_run_at = compute_next_run(sched_row.cron_expression, sched_row.timezone, sched_row.enabled)
                            await session.commit()
                    return run_id

        final_status = "completed"
        last_error_str: Optional[str] = None
        timeout_mins = max(1, int(job_settings.get("timeout_minutes", 15) or 15))
        retry_enabled = bool(job_settings.get("retry_on_failure", False))
        max_retries = int(job_settings.get("max_retries", 0) or 0) if retry_enabled else 0
        # Keep manual tests responsive without multi-minute sleeps when testing
        if settings.ENVIRONMENT == "testing":
            max_retries = 0

        handler = self.job_registry.get(handler_key) or self.job_registry.get(resolved_sched_id)
        if not handler:
            await job_queue.log(
                run_id,
                f"Custom schedule '{resolved_sched_id}' has no registered handler; completed no-op heartbeat.",
                level="INFO",
            )
            await job_queue.complete_run(run_id, status="completed")
        else:
            handler_settings = {
                **job_settings,
                "_account_id": acct_id,
                "_manual_trigger": str(trigger_type).startswith("manual"),
            }
            for attempt in range(max_retries + 1):
                try:
                    await asyncio.wait_for(
                        self._invoke_handler(handler, run_id, handler_settings),
                        timeout=timeout_mins * 60,
                    )
                    final_status = "completed"
                    last_error_str = None
                    await job_queue.complete_run(run_id, status="completed")
                    break
                except asyncio.TimeoutError:
                    last_error_str = f"Job '{resolved_sched_id}' timed out after {timeout_mins} minute(s)."
                    final_status = "failed"
                    logger.error("Job execution timeout", job_id=resolved_sched_id, attempt=attempt + 1)
                    await job_queue.log(run_id, last_error_str, level="ERROR")
                except Exception as e:
                    last_error_str = str(e)
                    final_status = "failed"
                    logger.error("Job execution failed", job_id=resolved_sched_id, attempt=attempt + 1, error=last_error_str)
                    await job_queue.log(run_id, f"Attempt {attempt + 1} failed: {last_error_str}", level="ERROR")

                if attempt < max_retries:
                    wait_s = min(10, 2 ** attempt)
                    await job_queue.log(run_id, f"Retrying job '{resolved_sched_id}' in {wait_s}s...", level="WARN")
                    await asyncio.sleep(wait_s)

            if final_status == "failed":
                await job_queue.complete_run(run_id, status="failed", error_message=last_error_str)
                # Send failure alert to In-App Bell & Telegram
                try:
                    from backend.app.services.notifications.service import create_notification
                    from backend.app.services.notifications.templates import format_schedule_failure

                    async with AsyncSessionLocal() as session:
                        sched_row = (
                            await session.execute(select(Schedule).where(Schedule.id == resolved_sched_id))
                        ).scalar_one_or_none()
                        acct_row = await session.get(Account, acct_id)
                        if acct_row:
                            handle = (acct_row.handle or "").strip()
                            if handle and not handle.startswith("@"):
                                handle = f"@{handle}"
                            account_label = f"{acct_row.name} ({handle})" if handle else acct_row.name
                        else:
                            account_label = f"Account #{acct_id}"
                        job_label = (sched_row.name if sched_row and sched_row.name else None) or handler_key
                        tg_html = format_schedule_failure(
                            account_label,
                            job_label,
                            last_error_str or "Unknown job failure",
                        )
                        await create_notification(
                            session,
                            title=f"Schedule Failed: {job_label}",
                            message=last_error_str or "Unknown job failure",
                            level="error",
                            category="schedule",
                            link="/runs",
                            send_telegram=(settings.ENVIRONMENT != "testing"),
                            telegram_text=tg_html,
                            account_id=acct_id,
                        )
                        await session.commit()
                except Exception as notif_exc:
                    logger.warning("failure_notification_dispatch_failed", error=str(notif_exc))

        async with AsyncSessionLocal() as session:
            sched = (await session.execute(select(Schedule).where(Schedule.id == resolved_sched_id))).scalar_one_or_none()
            if sched:
                sched.last_run_at = datetime.utcnow()
                sched.last_status = final_status
                sched.next_run_at = compute_next_run(sched.cron_expression, sched.timezone, sched.enabled)
                await session.commit()

        return run_id

    async def _invoke_handler(self, handler: Any, run_id: str, job_settings: Dict[str, Any]) -> Any:
        import inspect

        sig = inspect.signature(handler)
        if len(sig.parameters) >= 2:
            return await handler(run_id, job_settings)
        return await handler(run_id)

    async def execute_chain(self, trigger_type: str = "manual", account_id: int = 1) -> str:
        """Executes the full automated autopilot chain: Drive Sync -> Planner -> Render -> Publisher."""
        self._ensure_builtin_handlers()
        acct_id = int(account_id or 1)
        chain_id = "pipeline_chain"
        run_id = await job_queue.create_run(chain_id, trigger_type=trigger_type, account_id=acct_id)
        logger.info("Starting pipeline chain run", run_id=run_id, account_id=acct_id)

        try:
            async with AsyncSessionLocal() as session:
                sched_rows = (
                    await session.execute(select(Schedule).where(Schedule.account_id == acct_id))
                ).scalars().all()
            sched_by_job = {(s.job_type or s.id): s for s in sched_rows}

            await job_queue.log(run_id, f"=== Starting End-to-End Pipeline Chain (Account #{acct_id}) ===")

            for idx, (step_name, label) in enumerate(
                [
                    ("drive_sync", "Checking Drive & Footage Storage Sync"),
                    ("daily_planner", "Generating Today's Strategy Plan"),
                    ("video_render_pipeline", "Queueing FFmpeg Auto-Edit Renders"),
                    ("buffer_poster_sync", "Publishing / Queueing Rendered Slots"),
                ],
                start=1,
            ):
                await job_queue.log(run_id, f"Step {idx}/4: {label}...")
                h = self.job_registry.get(step_name)
                if h:
                    sched_row = sched_by_job.get(step_name)
                    merged_settings = get_schedule_settings(
                        step_name,
                        sched_row.settings_json if sched_row else None,
                    )
                    cfg = {**merged_settings, "_account_id": acct_id}
                    await self._invoke_handler(h, run_id, cfg)

            await job_queue.log(run_id, "=== Pipeline Chain Completed Successfully ===")
            await job_queue.complete_run(run_id, status="completed")
        except Exception as e:
            logger.error("Pipeline chain execution failed", error=str(e), account_id=acct_id)
            await job_queue.log(run_id, f"Pipeline chain failed: {str(e)}", level="ERROR")
            await job_queue.complete_run(run_id, status="failed", error_message=str(e))

        return run_id

    async def init_schedules_for_account(
        self,
        account_id: int,
        enabled: Optional[bool] = None,
    ) -> None:
        self._ensure_builtin_handlers()
        acct_id = int(account_id or 1)
        async with AsyncSessionLocal() as session:
            for s in DEFAULT_SCHEDULES:
                sid = schedule_id_for_account(s["id"], acct_id)
                stmt = select(Schedule).where(Schedule.id == sid)
                existing = (await session.execute(stmt)).scalar_one_or_none()
                is_enabled = bool(s["enabled"]) if enabled is None else bool(enabled)
                if not existing:
                    sched = Schedule(
                        id=sid,
                        account_id=acct_id,
                        job_type=s["id"],
                        name=s["name"],
                        description=s.get("description"),
                        cron_expression=s["cron_expression"],
                        enabled=is_enabled,
                        timezone=s["timezone"],
                        settings_json=json.dumps(s.get("settings", {})),
                        next_run_at=compute_next_run(s["cron_expression"], s["timezone"], is_enabled),
                    )
                    session.add(sched)
                    self.sync_schedule_in_apscheduler(sched)
                else:
                    if not existing.job_type:
                        existing.job_type = s["id"]
                    if not existing.description and s.get("description"):
                        existing.description = s["description"]
                    if not existing.settings_json and s.get("settings"):
                        existing.settings_json = json.dumps(s["settings"])
                    existing.next_run_at = compute_next_run(
                        existing.cron_expression, existing.timezone, existing.enabled
                    )
                    self.sync_schedule_in_apscheduler(existing)
            await session.commit()

    def remove_account_jobs(self, schedule_ids: list[str]) -> None:
        for sid in schedule_ids:
            try:
                self.scheduler.remove_job(sid)
            except Exception:
                pass

    async def init_schedules(self):
        self._ensure_builtin_handlers()
        async with AsyncSessionLocal() as session:
            acct_ids: list[int] = [1]
            try:
                rows = (await session.execute(select(Account.id).where(Account.is_active == True))).scalars().all()
                if rows:
                    acct_ids = list(dict.fromkeys([1, *rows]))
            except Exception:
                acct_ids = [1]

        for aid in acct_ids:
            await self.init_schedules_for_account(aid, enabled=None if aid == 1 else False)

        async with AsyncSessionLocal() as session:
            stmt = select(Schedule)
            schedules = (await session.execute(stmt)).scalars().all()
            for sched in schedules:
                self.sync_schedule_in_apscheduler(sched)

    def sync_schedule_in_apscheduler(self, sched: Schedule, grace_minutes: Optional[int] = None):
        if sched.enabled:
            self._add_to_apscheduler(sched, grace_minutes=grace_minutes)
            sched.next_run_at = compute_next_run(sched.cron_expression, sched.timezone, True)
        else:
            try:
                self.scheduler.remove_job(sched.id)
            except Exception:
                pass
            sched.next_run_at = None

    def _add_to_apscheduler(self, sched: Schedule, grace_minutes: Optional[int] = None):
        try:
            trigger = validate_cron_and_timezone(sched.cron_expression, sched.timezone)
            if grace_minutes is not None:
                eff_grace = int(grace_minutes)
            else:
                eff_type = getattr(sched, "job_type", None) or sched.id
                eff_grace = int(get_schedule_settings(eff_type, sched.settings_json).get("missed_grace_minutes", 10) or 10)
            misfire_seconds = max(60, min(7200, eff_grace * 60))
            self.scheduler.add_job(
                self.execute_job,
                trigger=trigger,
                id=sched.id,
                name=sched.name,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=misfire_seconds,
                args=[sched.id, "scheduled"],
            )
            logger.info("Registered schedule", id=sched.id, cron=sched.cron_expression)
        except Exception as e:
            logger.error("Failed to register schedule", id=sched.id, error=str(e))

    def start(self):
        self._ensure_builtin_handlers()
        if not self.scheduler.running:
            self.scheduler.start()
            logger.info("APScheduler background service started.")

    def shutdown(self):
        if self.scheduler.running:
            self.scheduler.shutdown()
            logger.info("APScheduler stopped.")


app_scheduler = AppScheduler()
