import json
import re
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.models.models import Schedule, User
from backend.app.services.account_config import set_setting
from backend.app.services.scheduler import (
    DEFAULT_SCHEDULE_MAP,
    app_scheduler,
    compute_next_run,
    get_schedule_settings,
    resolve_safe_mode_settings,
    schedule_id_for_account,
    validate_cron_and_timezone,
)

router = APIRouter(prefix="/schedules", tags=["schedules"])


class ScheduleResponse(BaseModel):
    id: str
    job_type: Optional[str] = None
    account_id: int = 1
    name: str
    description: Optional[str] = None
    cron_expression: str
    enabled: bool
    timezone: str
    settings: Dict[str, Any] = Field(default_factory=dict)
    is_builtin: bool = True
    next_run_at: Optional[datetime] = None
    last_run_at: Optional[datetime] = None
    last_status: Optional[str] = None


class CreateScheduleRequest(BaseModel):
    id: Optional[str] = None
    name: str
    description: Optional[str] = None
    cron_expression: str = "0 * * * *"
    enabled: bool = True
    timezone: str = "Asia/Manila"
    settings: Dict[str, Any] = Field(default_factory=dict)


class UpdateScheduleRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    cron_expression: Optional[str] = None
    enabled: Optional[bool] = None
    timezone: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None


class BulkToggleRequest(BaseModel):
    enabled: bool


class SafeModeConfig(BaseModel):
    enabled: bool = True
    missed_grace_minutes: int = 10
    min_post_spacing_minutes: int = 15


def _serialize_schedule(sched: Schedule) -> ScheduleResponse:
    effective_type = getattr(sched, "job_type", None) or sched.id
    return ScheduleResponse(
        id=sched.id,
        job_type=effective_type,
        account_id=int(getattr(sched, "account_id", 1) or 1),
        name=sched.name,
        description=sched.description or DEFAULT_SCHEDULE_MAP.get(effective_type, {}).get("description"),
        cron_expression=sched.cron_expression,
        enabled=bool(sched.enabled),
        timezone=sched.timezone,
        settings=get_schedule_settings(effective_type, sched.settings_json),
        is_builtin=effective_type in DEFAULT_SCHEDULE_MAP,
        next_run_at=compute_next_run(sched.cron_expression, sched.timezone, bool(sched.enabled)),
        last_run_at=sched.last_run_at,
        last_status=sched.last_status,
    )


async def _find_account_schedule(
    db: AsyncSession,
    schedule_id: str,
    account_id: int,
) -> Optional[Schedule]:
    stmt = select(Schedule).where(Schedule.id == schedule_id, Schedule.account_id == account_id)
    sched = (await db.execute(stmt)).scalar_one_or_none()
    if sched:
        return sched
    alt_id = schedule_id_for_account(schedule_id, account_id)
    if alt_id != schedule_id:
        stmt2 = select(Schedule).where(Schedule.id == alt_id, Schedule.account_id == account_id)
        sched = (await db.execute(stmt2)).scalar_one_or_none()
    return sched


@router.get("/safe-mode", response_model=SafeModeConfig)
async def get_safe_mode_config(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    enabled, grace, spacing = await resolve_safe_mode_settings(db, account_id)
    return SafeModeConfig(
        enabled=enabled,
        missed_grace_minutes=grace,
        min_post_spacing_minutes=spacing,
    )


@router.put("/safe-mode", response_model=SafeModeConfig)
async def update_safe_mode_config(
    req: SafeModeConfig,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    if req.missed_grace_minutes < 1 or req.missed_grace_minutes > 120:
        raise HTTPException(status_code=400, detail="missed_grace_minutes must be between 1 and 120")
    if req.min_post_spacing_minutes < 0 or req.min_post_spacing_minutes > 240:
        raise HTTPException(status_code=400, detail="min_post_spacing_minutes must be between 0 and 240")

    actor = getattr(user, "username", "admin") or "admin"
    await set_setting(
        db, "SCHEDULE_SAFE_MODE", "true" if req.enabled else "false",
        account_id=account_id, actor=actor, detach_link=False, commit=False,
    )
    await set_setting(
        db, "SCHEDULE_MISSED_GRACE_MINUTES", str(int(req.missed_grace_minutes)),
        account_id=account_id, actor=actor, detach_link=False, commit=False,
    )
    await set_setting(
        db, "SCHEDULE_MIN_POST_SPACING_MINUTES", str(int(req.min_post_spacing_minutes)),
        account_id=account_id, actor=actor, detach_link=False, commit=False,
    )

    records = (await db.execute(select(Schedule).where(Schedule.account_id == account_id))).scalars().all()
    for sched in records:
        if sched.enabled:
            app_scheduler.sync_schedule_in_apscheduler(sched, grace_minutes=int(req.missed_grace_minutes))
    await db.commit()

    return SafeModeConfig(
        enabled=bool(req.enabled),
        missed_grace_minutes=int(req.missed_grace_minutes),
        min_post_spacing_minutes=int(req.min_post_spacing_minutes),
    )


@router.get("", response_model=list[ScheduleResponse])
async def list_schedules(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    stmt = select(Schedule).where(Schedule.account_id == account_id)
    records = (await db.execute(stmt)).scalars().all()
    order_index = {sid: idx for idx, sid in enumerate(DEFAULT_SCHEDULE_MAP.keys())}
    sorted_records = sorted(
        records,
        key=lambda r: (order_index.get(getattr(r, "job_type", None) or r.id, 999), r.name.lower()),
    )
    return [_serialize_schedule(r) for r in sorted_records]


@router.post("", response_model=ScheduleResponse, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    req: CreateScheduleRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    clean_name = (req.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Job name is required")

    slug_base = (req.id or clean_name).strip().lower()
    slug = re.sub(r"[^a-z0-9_]+", "_", slug_base).strip("_")[:64]
    if not slug:
        raise HTTPException(status_code=400, detail="Valid job ID is required")

    sched_id = schedule_id_for_account(slug, account_id)
    existing = (await db.execute(select(Schedule).where(Schedule.id == sched_id))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Schedule '{sched_id}' already exists")

    cron_expr = " ".join((req.cron_expression or "").strip().split())
    tz_str = (req.timezone or "Asia/Manila").strip()
    try:
        validate_cron_and_timezone(cron_expr, tz_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    sched = Schedule(
        id=sched_id,
        account_id=account_id,
        job_type=slug,
        name=clean_name,
        description=(req.description or "").strip() or None,
        cron_expression=cron_expr,
        enabled=bool(req.enabled),
        timezone=tz_str,
        settings_json=json.dumps(req.settings or {}),
        next_run_at=compute_next_run(cron_expr, tz_str, bool(req.enabled)),
    )
    db.add(sched)
    await db.commit()
    await db.refresh(sched)

    _, grace_minutes, _ = await resolve_safe_mode_settings(db, account_id)
    app_scheduler.sync_schedule_in_apscheduler(sched, grace_minutes=grace_minutes)
    return _serialize_schedule(sched)


@router.post("/bulk-toggle", response_model=list[ScheduleResponse])
async def bulk_toggle_schedules(
    req: BulkToggleRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    _, grace_minutes, _ = await resolve_safe_mode_settings(db, account_id)
    records = (await db.execute(select(Schedule).where(Schedule.account_id == account_id))).scalars().all()
    for sched in records:
        sched.enabled = bool(req.enabled)
        app_scheduler.sync_schedule_in_apscheduler(sched, grace_minutes=grace_minutes)
    await db.commit()
    order_index = {sid: idx for idx, sid in enumerate(DEFAULT_SCHEDULE_MAP.keys())}
    sorted_records = sorted(
        records,
        key=lambda r: (order_index.get(getattr(r, "job_type", None) or r.id, 999), r.name.lower()),
    )
    return [_serialize_schedule(r) for r in sorted_records]


@router.put("/{schedule_id}", response_model=ScheduleResponse)
async def update_schedule(
    schedule_id: str,
    req: UpdateScheduleRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    sched = await _find_account_schedule(db, schedule_id, account_id)
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")

    next_cron = " ".join(req.cron_expression.strip().split()) if req.cron_expression is not None else sched.cron_expression
    next_tz = req.timezone.strip() if req.timezone is not None else sched.timezone

    if req.cron_expression is not None or req.timezone is not None:
        try:
            validate_cron_and_timezone(next_cron, next_tz)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    if req.name is not None:
        cleaned_name = req.name.strip()
        if not cleaned_name:
            raise HTTPException(status_code=400, detail="Job name cannot be empty")
        sched.name = cleaned_name
    if req.description is not None:
        sched.description = req.description.strip() or None
    if req.cron_expression is not None:
        sched.cron_expression = next_cron
    if req.enabled is not None:
        sched.enabled = bool(req.enabled)
    if req.timezone is not None:
        sched.timezone = next_tz
    if req.settings is not None:
        sched.settings_json = json.dumps(req.settings)

    _, grace_minutes, _ = await resolve_safe_mode_settings(db, account_id)
    app_scheduler.sync_schedule_in_apscheduler(sched, grace_minutes=grace_minutes)
    await db.commit()
    await db.refresh(sched)

    return _serialize_schedule(sched)


@router.post("/{schedule_id}/reset", response_model=ScheduleResponse)
async def reset_schedule_defaults(
    schedule_id: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    sched = await _find_account_schedule(db, schedule_id, account_id)
    if not sched:
        raise HTTPException(status_code=404, detail="Schedule not found")

    effective_type = getattr(sched, "job_type", None) or schedule_id
    default_cfg = DEFAULT_SCHEDULE_MAP.get(effective_type)
    if not default_cfg:
        raise HTTPException(status_code=404, detail="Only built-in schedules can be reset to defaults")

    sched.name = default_cfg["name"]
    sched.description = default_cfg.get("description")
    sched.cron_expression = default_cfg["cron_expression"]
    sched.enabled = bool(default_cfg["enabled"])
    sched.timezone = default_cfg["timezone"]
    sched.settings_json = json.dumps(default_cfg.get("settings", {}))
    _, grace_minutes, _ = await resolve_safe_mode_settings(db, account_id)
    app_scheduler.sync_schedule_in_apscheduler(sched, grace_minutes=grace_minutes)
    await db.commit()
    await db.refresh(sched)
    return _serialize_schedule(sched)


@router.delete("/{schedule_id}")
async def delete_schedule(
    schedule_id: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    sched = await _find_account_schedule(db, schedule_id, account_id)
    if not sched:
        raise HTTPException(status_code=404, detail="Schedule not found")
    effective_type = getattr(sched, "job_type", None) or sched.id
    if effective_type in DEFAULT_SCHEDULE_MAP:
        raise HTTPException(status_code=400, detail="Built-in schedules cannot be deleted; deactivate instead.")
    try:
        app_scheduler.scheduler.remove_job(sched.id)
    except Exception:
        pass
    await db.delete(sched)
    await db.commit()
    return {"ok": True, "deleted_id": sched.id}


async def _build_run_execution_payload(
    db: AsyncSession,
    run_id: str,
    **extra: Any,
) -> Dict[str, Any]:
    """Build a structured run execution response with status, summary, and logs."""
    from backend.app.models.models import Run, RunLog

    run_rec = await db.get(Run, run_id)
    logs_stmt = select(RunLog).where(RunLog.run_id == run_id).order_by(RunLog.id.asc())
    logs = (await db.execute(logs_stmt)).scalars().all()
    meaningful = [l.message for l in logs if not l.message.startswith("Job '")]
    summary = (
        (run_rec.error_message if run_rec and run_rec.error_message else None)
        or (meaningful[-1] if meaningful else None)
        or (logs[-1].message if logs else None)
    )
    run_status = run_rec.status if run_rec else "completed"
    return {
        "ok": run_status != "failed",
        **extra,
        "run_id": run_id,
        "status": run_status,
        "error": run_rec.error_message if run_rec else None,
        "summary": summary,
        "logs": [
            {
                "id": l.id,
                "timestamp": l.timestamp.isoformat(),
                "level": l.level,
                "message": l.message,
            }
            for l in logs
        ],
    }


@router.post("/{schedule_id}/run")
async def run_schedule_now(
    schedule_id: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    sched = await _find_account_schedule(db, schedule_id, account_id)
    if not sched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")

    run_id = await app_scheduler.execute_job(sched.id, trigger_type="manual", account_id=account_id)
    return await _build_run_execution_payload(db, run_id, schedule_id=sched.id)


@router.post("/chain")
async def run_pipeline_chain(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    account_id: int = Depends(get_active_account_id),
):
    """Triggers the full automated pipeline chain (Ingest -> Plan -> Render -> Post)."""
    run_id = await app_scheduler.execute_chain(trigger_type="manual_chain", account_id=account_id)
    return await _build_run_execution_payload(db, run_id, chain="pipeline_chain")
