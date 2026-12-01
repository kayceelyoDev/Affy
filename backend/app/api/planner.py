import json
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import Plan, PlanSlot, Product, RenderJob, Schedule, User
from backend.app.services.account_config import get_setting
from backend.app.services.analytics.points import get_product_points_leaderboard
from backend.app.services.planner.service import DailyPlannerService, parse_custom_slot_times
from backend.app.services.scheduler import get_schedule_settings, schedule_id_for_account


async def _require_user_when_seeded(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Optional[User]:
    try:
        return await get_current_user(request, db)
    except HTTPException:
        has_users = (await db.execute(select(User.id).limit(1))).scalar_one_or_none()
        if has_users is None:
            return None
        raise


router = APIRouter(
    prefix="/api/planner",
    tags=["Planner (Daily Brain)"],
    dependencies=[Depends(_require_user_when_seeded)],
)
planner_service = DailyPlannerService()


class GeneratePlanRequest(BaseModel):
    date: Optional[str] = None
    dry_run: bool = False
    auto_approve: bool = True
    force_regenerate: bool = False
    slots_per_day: Optional[int] = None
    discovery_slots: Optional[int] = None
    avoid_consecutive_days: Optional[bool] = None


class UpdateSlotRequest(BaseModel):
    product_id: Optional[int] = None
    style_id: Optional[str] = None
    hook_style: Optional[str] = None
    hook_text: Optional[str] = None
    scheduled_time: Optional[str] = None
    status: Optional[str] = None
    locked: Optional[bool] = None


class AddSlotRequest(BaseModel):
    date: Optional[str] = None
    product_id: int
    scheduled_time: str = "12:00"
    style_id: str = "punchy_zoom"
    hook_style: str = "Classic Hook"
    hook_text: Optional[str] = None
    locked: bool = True


def _validate_hhmm(raw: str) -> str:
    m = re.match(r"^(\d{1,2}):(\d{2})$", (raw or "").strip())
    if not m:
        raise HTTPException(status_code=400, detail="scheduled_time must be in HH:MM format (e.g. 09:30)")
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise HTTPException(status_code=400, detail="scheduled_time hour/minute out of range")
    return f"{hh:02d}:{mm:02d}"


async def _today_for_account(db: AsyncSession, account_id: int) -> str:
    tz = await get_account_timezone(db, account_id)
    return today_str_in_tz(tz)


async def _load_planner_schedule_defaults(db: AsyncSession, account_id: int = 1) -> Dict[str, Any]:
    sched = await db.get(Schedule, schedule_id_for_account("daily_planner", account_id))
    return get_schedule_settings("daily_planner", sched.settings_json if sched else None)


async def _dedupe_plan_slots(db: AsyncSession, plan_id: int) -> None:
    """Keep one authoritative PlanSlot per slot_index (prefer rendered/published/locked/newest)."""
    slots = (
        await db.execute(
            select(PlanSlot)
            .where(PlanSlot.plan_id == plan_id)
            .order_by(PlanSlot.slot_index.asc(), PlanSlot.id.asc())
        )
    ).scalars().all()
    by_idx: Dict[int, List[PlanSlot]] = {}
    for s in slots:
        by_idx.setdefault(s.slot_index, []).append(s)

    removed = False
    for group in by_idx.values():
        if len(group) <= 1:
            continue
        def _rank(sl: PlanSlot):
            st_rank = 3 if sl.status in ("published", "posted") else (2 if sl.status == "rendered" else (1 if sl.locked else 0))
            return (st_rank, 1 if sl.source == "ai" else 0, sl.id)

        keeper = max(group, key=_rank)
        for s in group:
            if s.id != keeper.id:
                await db.delete(s)
                removed = True
    if removed:
        await db.commit()


@router.get("/plans")
async def list_plans(
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    """List historical daily plans with slot status breakdown ordered newest first."""
    plans = (
        await db.execute(
            select(Plan)
            .where(Plan.account_id == account_id)
            .order_by(Plan.date.desc(), Plan.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars().all()

    plan_ids = [p.id for p in plans]
    slots_by_plan: Dict[int, List[PlanSlot]] = {pid: [] for pid in plan_ids}
    if plan_ids:
        all_slots = (
            await db.execute(select(PlanSlot).where(PlanSlot.plan_id.in_(plan_ids)))
        ).scalars().all()
        for sl in all_slots:
            slots_by_plan.setdefault(sl.plan_id, []).append(sl)

    items = []
    for p in plans:
        p_slots = slots_by_plan.get(p.id, [])
        items.append(
            {
                "id": p.id,
                "account_id": p.account_id,
                "date": p.date,
                "status": p.status,
                "dry_run": bool(p.dry_run),
                "slots_count": len(p_slots),
                "published_count": sum(1 for s in p_slots if s.status in ("published", "posted")),
                "rendered_count": sum(1 for s in p_slots if s.status == "rendered"),
                "approved_count": sum(1 for s in p_slots if s.status == "approved"),
                "pending_count": sum(1 for s in p_slots if s.status == "pending"),
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
        )

    return {"account_id": account_id, "items": items}


@router.delete("/plans/{plan_id}")
async def delete_plan(
    plan_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    """Delete a plan and its non-published slots after unlinking any associated RenderJobs."""
    plan = (
        await db.execute(select(Plan).where(Plan.id == plan_id, Plan.account_id == account_id))
    ).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    slots = (
        await db.execute(select(PlanSlot).where(PlanSlot.plan_id == plan.id, PlanSlot.account_id == account_id))
    ).scalars().all()

    if any(s.status in ("published", "posted") for s in slots):
        raise HTTPException(status_code=400, detail="Cannot delete a plan that contains published slots")

    slot_ids = [s.id for s in slots]
    if slot_ids:
        await db.execute(
            update(RenderJob)
            .where(RenderJob.account_id == account_id, RenderJob.plan_slot_id.in_(slot_ids))
            .values(plan_slot_id=None)
        )
        await db.execute(
            delete(PlanSlot).where(PlanSlot.plan_id == plan.id, PlanSlot.account_id == account_id)
        )

    await db.delete(plan)
    await db.commit()
    return {"ok": True, "deleted_plan_id": plan_id, "deleted_slots": len(slot_ids)}


@router.get("/today")
async def get_today_plan(
    date: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    target_date = date or await _today_for_account(db, account_id)

    plan_stmt = select(Plan).where(Plan.account_id == account_id, Plan.date == target_date)
    plan = (await db.execute(plan_stmt)).scalars().first()

    if not plan:
        cfg = await _load_planner_schedule_defaults(db, account_id)
        slots_setting = await get_setting(db, "PLANNER_SLOTS_PER_DAY", account_id=account_id)
        custom_times_raw = await get_setting(db, "PLANNER_SLOT_TIMES", account_id=account_id)
        disc_setting = await get_setting(db, "PLANNER_DISCOVERY_MIN", account_id=account_id)
        eff_slots = (
            int(float(slots_setting))
            if slots_setting
            else (None if parse_custom_slot_times(custom_times_raw) else int(cfg.get("slots_per_day", 6) or 6))
        )
        eff_disc = (
            int(float(disc_setting))
            if disc_setting is not None
            else int(cfg.get("discovery_slots", 2) if cfg.get("discovery_slots") is not None else 2)
        )
        await planner_service.generate_daily_plan(
            db,
            date_str=target_date,
            dry_run=False,
            auto_approve=bool(cfg.get("auto_approve", True)),
            slots_per_day=eff_slots,
            discovery_slots=eff_disc,
            avoid_consecutive_days=bool(cfg.get("avoid_consecutive_days", True)),
            account_id=account_id,
        )
        plan = (await db.execute(plan_stmt)).scalars().first()
    else:
        await _dedupe_plan_slots(db, plan.id)

    slots_stmt = (
        select(PlanSlot, Product.name.label("product_name"))
        .outerjoin(Product, PlanSlot.product_id == Product.id)
        .where(PlanSlot.plan_id == plan.id)
        .order_by(PlanSlot.slot_index.asc())
    )
    rows = (await db.execute(slots_stmt)).all()

    slots_data = []
    winner_count = 0
    explore_count = 0
    discovery_count = 0
    discovery_reason = ""
    for s, p_name in rows:
        sel: Dict[str, Any] = {}
        if getattr(s, "selection_json", None):
            try:
                parsed = json.loads(s.selection_json)
                if isinstance(parsed, dict):
                    sel = parsed
            except Exception:
                sel = {}
        s_type = getattr(s, "slot_type", None) or sel.get("slot_type")
        if s_type == "winner":
            winner_count += 1
        elif s_type == "discovery":
            discovery_count += 1
        elif s_type == "explore":
            explore_count += 1
        if not discovery_reason and sel.get("discovery_reason"):
            discovery_reason = str(sel["discovery_reason"])

        slots_data.append({
            "id": s.id,
            "slot_index": s.slot_index,
            "scheduled_time": s.scheduled_time,
            "product_id": s.product_id,
            "product_name": p_name or "Unknown Product",
            "style_id": s.style_id,
            "hook_style": s.hook_style,
            "hook_text": s.hook_text,
            "reason": s.reason,
            "locked": s.locked,
            "source": s.source,
            "status": s.status,
            "render_id": s.render_id,
            "post_id": s.post_id,
            "slot_type": s_type,
            "points_snapshot": getattr(s, "points_snapshot", None),
            "selection": sel,
        })

    pts_board = await get_product_points_leaderboard(db, account_id=account_id, as_of_date=target_date)
    return {
        "plan_id": plan.id,
        "account_id": account_id,
        "date": plan.date,
        "status": plan.status,
        "dry_run": plan.dry_run,
        "learning_mode": bool(pts_board.get("learning_mode", False)),
        "matured_posts_count": int(pts_board.get("matured_posts_count", 0)),
        "discovery_quota": discovery_count,
        "discovery_reason": discovery_reason or None,
        "summary": {
            "winner_count": winner_count,
            "explore_count": explore_count,
            "discovery_count": discovery_count,
        },
        "slots_count": len(slots_data),
        "slots": slots_data,
    }


@router.post("/generate")
async def generate_plan(
    req: GeneratePlanRequest,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    """Trigger daily plan generation using points leaderboard + dynamic discovery config."""
    cfg = await _load_planner_schedule_defaults(db, account_id)
    target_date = req.date or await _today_for_account(db, account_id)

    slots_setting = await get_setting(db, "PLANNER_SLOTS_PER_DAY", account_id=account_id)
    custom_times_raw = await get_setting(db, "PLANNER_SLOT_TIMES", account_id=account_id)
    disc_setting = await get_setting(db, "PLANNER_DISCOVERY_MIN", account_id=account_id)

    eff_slots = (
        req.slots_per_day
        if req.slots_per_day is not None
        else (
            int(float(slots_setting))
            if slots_setting
            else (None if parse_custom_slot_times(custom_times_raw) else int(cfg.get("slots_per_day", 6) or 6))
        )
    )
    eff_disc = (
        req.discovery_slots
        if req.discovery_slots is not None
        else (
            int(float(disc_setting))
            if disc_setting is not None
            else int(cfg.get("discovery_slots", 2) if cfg.get("discovery_slots") is not None else 2)
        )
    )

    res = await planner_service.generate_daily_plan(
        db,
        date_str=target_date,
        dry_run=req.dry_run,
        auto_approve=req.auto_approve,
        force_regenerate=req.force_regenerate,
        slots_per_day=eff_slots,
        discovery_slots=eff_disc,
        avoid_consecutive_days=(
            req.avoid_consecutive_days
            if req.avoid_consecutive_days is not None
            else bool(cfg.get("avoid_consecutive_days", True))
        ),
        account_id=account_id,
    )
    if not req.dry_run:
        return await get_today_plan(date=target_date, db=db, account_id=account_id)
    return res


@router.patch("/slots/{slot_id}")
@router.put("/slots/{slot_id}")
async def update_slot(
    slot_id: int,
    req: UpdateSlotRequest,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    stmt = select(PlanSlot).where(PlanSlot.id == slot_id, PlanSlot.account_id == account_id)
    slot = (await db.execute(stmt)).scalars().first()
    if not slot:
        raise HTTPException(status_code=404, detail="Plan slot not found")

    if req.product_id is not None:
        prod = await db.get(Product, req.product_id)
        if not prod or int(prod.account_id or 1) != int(account_id):
            raise HTTPException(status_code=404, detail="Selected product not found")
        slot.product_id = req.product_id
        slot.source = "user"
    if req.style_id is not None:
        slot.style_id = req.style_id
    if req.hook_style is not None:
        slot.hook_style = req.hook_style
    if req.hook_text is not None:
        slot.hook_text = req.hook_text
    if req.scheduled_time is not None:
        slot.scheduled_time = _validate_hhmm(req.scheduled_time)
    if req.status is not None:
        slot.status = req.status
    if req.locked is not None:
        slot.locked = req.locked

    await db.commit()
    return {"status": "updated", "slot_id": slot_id, "scheduled_time": slot.scheduled_time, "locked": slot.locked}


@router.post("/slots")
async def add_plan_slot(
    req: AddSlotRequest,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    """Add an extra flexible slot to a day's plan."""
    target_date = req.date or await _today_for_account(db, account_id)
    clean_time = _validate_hhmm(req.scheduled_time)

    prod = await db.get(Product, req.product_id)
    if not prod or int(prod.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Selected product not found")

    plan = (
        await db.execute(select(Plan).where(Plan.account_id == account_id, Plan.date == target_date))
    ).scalars().first()
    if not plan:
        plan = Plan(account_id=account_id, date=target_date, status="approved", dry_run=False)
        db.add(plan)
        await db.flush()

    existing_slots = (
        await db.execute(select(PlanSlot).where(PlanSlot.plan_id == plan.id))
    ).scalars().all()
    if len(existing_slots) >= 15:
        raise HTTPException(status_code=400, detail="Maximum 15 slots per day reached (TikTok daily posting limit).")

    next_idx = max([s.slot_index for s in existing_slots], default=-1) + 1
    new_slot = PlanSlot(
        account_id=account_id,
        plan_id=plan.id,
        slot_index=next_idx,
        scheduled_time=clean_time,
        product_id=req.product_id,
        style_id=req.style_id or "punchy_zoom",
        hook_style=req.hook_style or "Classic Hook",
        hook_text=req.hook_text or f"Check out {prod.name}!",
        reason="Custom flexible slot",
        locked=bool(req.locked),
        source="user",
        status="approved",
        slot_type="explore",
    )
    db.add(new_slot)
    await db.commit()
    await db.refresh(new_slot)
    return {
        "status": "created",
        "slot": {
            "id": new_slot.id,
            "slot_index": new_slot.slot_index,
            "scheduled_time": new_slot.scheduled_time,
            "product_id": new_slot.product_id,
            "product_name": prod.name,
            "style_id": new_slot.style_id,
            "hook_style": new_slot.hook_style,
            "hook_text": new_slot.hook_text,
            "locked": new_slot.locked,
            "status": new_slot.status,
        },
    }


@router.delete("/slots/{slot_id}")
async def delete_plan_slot(
    slot_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    slot = (
        await db.execute(select(PlanSlot).where(PlanSlot.id == slot_id, PlanSlot.account_id == account_id))
    ).scalars().first()
    if not slot:
        raise HTTPException(status_code=404, detail="Plan slot not found")
    if slot.status == "published":
        raise HTTPException(status_code=400, detail="Cannot remove an already-published slot")
    await db.execute(
        update(RenderJob)
        .where(RenderJob.account_id == account_id, RenderJob.plan_slot_id == slot.id)
        .values(plan_slot_id=None)
    )
    await db.delete(slot)
    await db.commit()
    return {"ok": True, "deleted_slot_id": slot_id}


@router.post("/slots/{slot_id}/lock")
async def toggle_slot_lock(
    slot_id: int,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    stmt = select(PlanSlot).where(PlanSlot.id == slot_id, PlanSlot.account_id == account_id)
    slot = (await db.execute(stmt)).scalars().first()
    if not slot:
        raise HTTPException(status_code=404, detail="Plan slot not found")

    slot.locked = not slot.locked
    await db.commit()
    return {"status": "lock_toggled", "slot_id": slot_id, "locked": slot.locked}


@router.post("/approve")
async def approve_all_today(
    date: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    account_id: int = Depends(get_active_account_id),
):
    target_date = date or await _today_for_account(db, account_id)
    plan_stmt = select(Plan).where(Plan.account_id == account_id, Plan.date == target_date)
    plan = (await db.execute(plan_stmt)).scalars().first()
    if not plan:
        raise HTTPException(status_code=404, detail="No plan found for today")

    slots_stmt = select(PlanSlot).where(PlanSlot.plan_id == plan.id)
    slots = (await db.execute(slots_stmt)).scalars().all()
    for s in slots:
        if s.status == "pending":
            s.status = "approved"

    plan.status = "approved"
    await db.commit()
    return {"status": "approved", "approved_slots": len(slots)}
