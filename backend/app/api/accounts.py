import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import get_current_user
from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.models.models import (
    AIUsage,
    APIUsage,
    Account,
    AccountCredentialLink,
    Alias,
    AuditLog,
    Clip,
    ClipCaption,
    ClipTag,
    DataBackup,
    Extraction,
    Notification,
    Order,
    OrderEvent,
    Plan,
    PlanSlot,
    PointEvent,
    Post,
    PostMetricDaily,
    Product,
    RenderJob,
    Run,
    RunLog,
    SalesDaily,
    Schedule,
    SecretVault,
    Scorecard,
    Setting,
    Track,
    Upload,
    User,
    Withdrawal,
)
from backend.app.services.account_config import (
    SERVICE_ORDER,
    account_clips_root,
    clear_service_credentials,
    detach_service_link,
    get_account_credentials_status,
    get_publisher_provider,
    get_setting,
    merge_credentials,
    normalize_service_name,
    set_setting,
)
from backend.app.services.account_migration import (
    export_account_bundle,
    import_account_bundle,
    migrate_account_data,
)
from backend.app.services.scheduler import app_scheduler

router = APIRouter(prefix="/api/accounts", tags=["Accounts"])


async def get_active_account_id(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> int:
    """Resolve active workspace account ID from X-Account-Id header, query param, or cookie (default 1)."""
    raw = (
        request.headers.get("X-Account-Id")
        or request.query_params.get("account_id")
        or request.cookies.get("active_account_id")
    )
    if raw is None or not str(raw).strip():
        return 1
    try:
        acct_id = int(str(raw).strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid X-Account-Id header") from exc
    if acct_id < 1:
        raise HTTPException(status_code=400, detail="Invalid account_id")
    if acct_id == 1:
        return 1
    acct = await db.get(Account, acct_id)
    if not acct:
        raise HTTPException(status_code=404, detail=f"Account #{acct_id} not found")
    return acct_id


class CreateAccountRequest(BaseModel):
    name: str
    handle: Optional[str] = None
    color: str = "#0ea5e9"
    notes: Optional[str] = None
    publisher_provider: str = "buffer"  # buffer | zernio
    zernio_dispatch_mode: str = "app_schedule"  # app_schedule | zernio_cloud
    merge_from_account_id: Optional[int] = None
    merge_services: List[str] = []
    merge_mode: str = "copy"
    migrate_from_account_id: Optional[int] = None
    migrate_sections: List[str] = []
    enable_schedules: bool = False


class UpdateAccountRequest(BaseModel):
    name: Optional[str] = None
    handle: Optional[str] = None
    color: Optional[str] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None
    publisher_provider: Optional[str] = None
    zernio_dispatch_mode: Optional[str] = None


class MergeCredentialsRequest(BaseModel):
    source_account_id: int
    services: List[str]
    mode: str = "copy"  # copy | link
    only_missing: bool = False


class UnlinkCredentialRequest(BaseModel):
    keep_copy: bool = True


class MigrateAccountDataRequest(BaseModel):
    source_account_id: int
    sections: List[str] = ["products", "clips", "settings"]
    clip_copy_mode: str = "copy"
    on_conflict: str = "skip"
    credential_mode: str = "copy"


class ImportAccountBundleRequest(BaseModel):
    bundle: Dict[str, Any]
    sections: Optional[List[str]] = None
    on_conflict: str = "skip"


async def _generate_unique_slug(db: AsyncSession, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")[:48] or "account"
    candidate = base
    suffix = 2
    while (await db.execute(select(Account.id).where(Account.slug == candidate))).scalar_one_or_none():
        candidate = f"{base[:42]}-{suffix}"
        suffix += 1
    return candidate


async def _serialize_account(db: AsyncSession, acct: Account) -> Dict[str, Any]:
    creds_status = await get_account_credentials_status(db, acct.id)
    configured_cnt = sum(1 for c in creds_status if c["configured"])
    linked_cnt = sum(1 for c in creds_status if c["ownership"] == "linked")

    products_cnt = (
        await db.execute(select(func.count(Product.id)).where(Product.account_id == acct.id))
    ).scalar() or 0
    clips_cnt = (
        await db.execute(select(func.count(Clip.id)).where(Clip.account_id == acct.id))
    ).scalar() or 0
    orders_cnt = (
        await db.execute(
            select(func.count(Order.id)).where(
                Order.account_id == acct.id,
                Order.status_stage.notin_(["cancelled", "refunded", "unpaid"]),
            )
        )
    ).scalar() or 0
    total_gmv = (
        await db.execute(
            select(func.coalesce(func.sum(Order.gmv), 0.0)).where(
                Order.account_id == acct.id,
                Order.status_stage.notin_(["cancelled", "refunded"]),
            )
        )
    ).scalar() or 0.0
    posts_cnt = (
        await db.execute(select(func.count(Post.id)).where(Post.account_id == acct.id))
    ).scalar() or 0
    schedules_enabled = (
        await db.execute(
            select(func.count(Schedule.id)).where(
                Schedule.account_id == acct.id,
                Schedule.enabled == True,
            )
        )
    ).scalar() or 0

    provider = await get_publisher_provider(db, acct.id)
    dispatch_mode = (await get_setting(db, "ZERNIO_DISPATCH_MODE", account_id=acct.id, follow_link=False) or "app_schedule").strip().lower()

    return {
        "id": acct.id,
        "slug": acct.slug,
        "name": acct.name,
        "handle": acct.handle,
        "color": acct.color,
        "notes": acct.notes,
        "publisher_provider": provider,
        "zernio_dispatch_mode": dispatch_mode,
        "is_default": bool(acct.is_default),
        "is_active": bool(acct.is_active),
        "created_at": acct.created_at.isoformat() if acct.created_at else None,
        "updated_at": acct.updated_at.isoformat() if acct.updated_at else None,
        "configured_services_count": configured_cnt,
        "linked_services_count": linked_cnt,
        "credentials_status": creds_status,
        "stats": {
            "products_count": int(products_cnt),
            "clips_count": int(clips_cnt),
            "orders_count": int(orders_cnt),
            "total_gmv": round(float(total_gmv), 2),
            "posts_count": int(posts_cnt),
            "schedules_enabled": int(schedules_enabled),
        },
    }


@router.get("")
async def list_accounts(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = (
        await db.execute(select(Account).order_by(Account.is_default.desc(), Account.id.asc()))
    ).scalars().all()
    items = [await _serialize_account(db, a) for a in rows]
    return {"accounts": items}


@router.get("/overview-compare")
async def compare_accounts_overview(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    accounts = (
        await db.execute(select(Account).order_by(Account.is_default.desc(), Account.id.asc()))
    ).scalars().all()

    comparison: List[Dict[str, Any]] = []
    for a in accounts:
        products_cnt = (
            await db.execute(select(func.count(Product.id)).where(Product.account_id == a.id))
        ).scalar() or 0
        posts_cnt = (
            await db.execute(select(func.count(Post.id)).where(Post.account_id == a.id))
        ).scalar() or 0
        from backend.app.services.analytics.metrics_queries import get_latest_metrics_per_post

        latest_metrics = await get_latest_metrics_per_post(db, account_id=a.id)
        total_views = sum(int(m.views or 0) for m in latest_metrics.values())

        orders = list((await db.execute(select(Order).where(Order.account_id == a.id))).scalars().all())
        active_orders = [o for o in orders if o.status_stage not in ("cancelled", "refunded", "unpaid")]
        settled_orders = [o for o in orders if o.status_stage == "settled"]
        total_gmv = sum(o.gmv for o in orders if o.status_stage not in ("cancelled", "refunded"))
        settled_payout = sum(
            (o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))
            for o in settled_orders
        )
        est_comm = sum(
            (o.est_commission or 0.0)
            for o in orders
            if o.status_stage not in ("cancelled", "refunded")
        )

        comparison.append({
            "id": a.id,
            "slug": a.slug,
            "name": a.name,
            "handle": a.handle,
            "color": a.color,
            "is_default": bool(a.is_default),
            "products_count": int(products_cnt),
            "posts_count": int(posts_cnt),
            "total_views": int(total_views),
            "total_orders": len(active_orders),
            "settled_orders": len(settled_orders),
            "total_gmv": round(float(total_gmv), 2),
            "settled_payout": round(float(settled_payout), 2),
            "est_commission": round(float(est_comm), 2),
        })

    return {"accounts": comparison}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_account(
    req: CreateAccountRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clean_name = (req.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Account name is required")

    slug = await _generate_unique_slug(db, clean_name)
    acct = Account(
        slug=slug,
        name=clean_name[:128],
        handle=(req.handle or "").strip()[:128] or None,
        color=(req.color or "#0ea5e9").strip()[:32],
        notes=(req.notes or "").strip() or None,
        is_default=False,
        is_active=True,
    )
    db.add(acct)
    await db.flush()

    clips_dir = Path(settings.DATA_DIR) / account_clips_root(acct.id)
    clips_dir.mkdir(parents=True, exist_ok=True)

    db.add(
        AuditLog(
            account_id=acct.id,
            action="ACCOUNT_CREATED",
            actor=current_user.username,
            details_json=json.dumps({"id": acct.id, "slug": acct.slug, "name": acct.name}),
        )
    )
    await db.commit()
    await db.refresh(acct)

    clean_provider = (req.publisher_provider or "buffer").strip().lower()
    if clean_provider not in ("buffer", "zernio"):
        clean_provider = "buffer"
    await set_setting(
        db,
        "PUBLISHER_PROVIDER",
        clean_provider,
        account_id=acct.id,
        actor=current_user.username,
        detach_link=False,
    )
    if clean_provider == "zernio":
        clean_dispatch = (req.zernio_dispatch_mode or "app_schedule").strip().lower()
        if clean_dispatch not in ("app_schedule", "zernio_cloud"):
            clean_dispatch = "app_schedule"
        await set_setting(
            db,
            "ZERNIO_DISPATCH_MODE",
            clean_dispatch,
            account_id=acct.id,
            actor=current_user.username,
            detach_link=False,
        )

    await app_scheduler.init_schedules_for_account(acct.id, enabled=bool(req.enable_schedules))

    merge_result = None
    if req.merge_from_account_id and req.merge_services:
        try:
            merge_result = await merge_credentials(
                db,
                target_account_id=acct.id,
                source_account_id=req.merge_from_account_id,
                services=req.merge_services,
                mode=req.merge_mode,
                only_missing=False,
                actor=current_user.username,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    migration_result = None
    if req.migrate_from_account_id and req.migrate_sections:
        try:
            migration_result = await migrate_account_data(
                db,
                source_account_id=req.migrate_from_account_id,
                target_account_id=acct.id,
                sections=req.migrate_sections,
                actor=current_user.username,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload = await _serialize_account(db, acct)
    payload["merge_result"] = merge_result
    payload["migration_result"] = migration_result
    return payload


@router.get("/{account_id}")
async def get_account_detail(
    account_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    acct = await db.get(Account, account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    return await _serialize_account(db, acct)


@router.patch("/{account_id}")
async def update_account(
    account_id: int,
    req: UpdateAccountRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    acct = await db.get(Account, account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")

    if req.name is not None:
        clean = req.name.strip()
        if not clean:
            raise HTTPException(status_code=400, detail="Account name cannot be empty")
        acct.name = clean[:128]
    if req.handle is not None:
        acct.handle = req.handle.strip()[:128] or None
    if req.color is not None:
        acct.color = req.color.strip()[:32] or acct.color
    if req.notes is not None:
        acct.notes = req.notes.strip() or None
    if req.is_active is not None:
        if acct.is_default and not req.is_active:
            raise HTTPException(status_code=400, detail="Default main account cannot be deactivated")
        acct.is_active = bool(req.is_active)
    if req.publisher_provider is not None:
        cp = req.publisher_provider.strip().lower()
        if cp not in ("buffer", "zernio"):
            raise HTTPException(status_code=400, detail="publisher_provider must be 'buffer' or 'zernio'")
        await set_setting(db, "PUBLISHER_PROVIDER", cp, account_id=acct.id, actor=current_user.username, commit=False)
    if req.zernio_dispatch_mode is not None:
        dm = req.zernio_dispatch_mode.strip().lower()
        if dm not in ("app_schedule", "zernio_cloud"):
            raise HTTPException(status_code=400, detail="zernio_dispatch_mode must be 'app_schedule' or 'zernio_cloud'")
        await set_setting(db, "ZERNIO_DISPATCH_MODE", dm, account_id=acct.id, actor=current_user.username, commit=False)

    db.add(
        AuditLog(
            account_id=acct.id,
            action="ACCOUNT_UPDATED",
            actor=current_user.username,
            details_json=json.dumps({"id": acct.id, "name": acct.name}),
        )
    )
    await db.commit()
    await db.refresh(acct)
    return await _serialize_account(db, acct)


@router.delete("/{account_id}")
async def delete_account(
    account_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    acct = await db.get(Account, account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    if acct.is_default or account_id == 1:
        raise HTTPException(status_code=400, detail="Default main account cannot be deleted")

    # Preserve credentials on any other accounts that linked to this account by copying locally first
    downstream_links = (
        await db.execute(
            select(AccountCredentialLink).where(AccountCredentialLink.source_account_id == account_id)
        )
    ).scalars().all()
    for dl in downstream_links:
        await detach_service_link(db, dl.account_id, dl.service, keep_copy=True, actor=current_user.username, commit=False)

    # Remove APScheduler jobs for this account
    sched_ids = list(
        (await db.execute(select(Schedule.id).where(Schedule.account_id == account_id))).scalars().all()
    )
    app_scheduler.remove_account_jobs(sched_ids)

    # Delete scoped secrets/settings and link rows
    prefix_like = f"acct:{account_id}:%"
    await db.execute(delete(SecretVault).where(SecretVault.key.like(prefix_like)))
    await db.execute(delete(Setting).where(Setting.key.like(prefix_like)))
    await db.execute(
        delete(AccountCredentialLink).where(
            (AccountCredentialLink.account_id == account_id)
            | (AccountCredentialLink.source_account_id == account_id)
        )
    )

    # Delete tenant rows in safe FK order
    run_ids = list((await db.execute(select(Run.id).where(Run.account_id == account_id))).scalars().all())
    if run_ids:
        await db.execute(delete(RunLog).where(RunLog.run_id.in_(run_ids)))
    clip_ids = list((await db.execute(select(Clip.id).where(Clip.account_id == account_id))).scalars().all())
    if clip_ids:
        await db.execute(delete(ClipTag).where(ClipTag.clip_id.in_(clip_ids)))
        await db.execute(delete(ClipCaption).where(ClipCaption.clip_id.in_(clip_ids)))

    for model in (
        OrderEvent,
        Extraction,
        PointEvent,
        PostMetricDaily,
        PlanSlot,
        RenderJob,
        Post,
        Order,
        SalesDaily,
        Upload,
        Scorecard,
        Plan,
        Clip,
        Alias,
        Product,
        Schedule,
        Run,
        Notification,
        AIUsage,
        APIUsage,
        Withdrawal,
        DataBackup,
        AuditLog,
        Track,
    ):
        await db.execute(delete(model).where(model.account_id == account_id))

    if account_id > 1:
        acct_music_dir = settings.DATA_DIR / "accounts" / str(account_id) / "music"
        if acct_music_dir.exists():
            shutil.rmtree(acct_music_dir, ignore_errors=True)

    await db.delete(acct)
    await db.commit()
    return {"ok": True, "deleted_account_id": account_id}


@router.get("/{account_id}/credentials/status")
async def get_credentials_status_endpoint(
    account_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    acct = await db.get(Account, account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    return {
        "account_id": account_id,
        "account_name": acct.name,
        "services": await get_account_credentials_status(db, account_id),
    }


@router.post("/{account_id}/merge-credentials")
async def merge_credentials_endpoint(
    account_id: int,
    req: MergeCredentialsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        res = await merge_credentials(
            db,
            target_account_id=account_id,
            source_account_id=req.source_account_id,
            services=req.services,
            mode=req.mode,
            only_missing=req.only_missing,
            actor=current_user.username,
        )
        res["credentials_status"] = await get_account_credentials_status(db, account_id)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{account_id}/credentials/{service}/unlink")
async def unlink_credential_endpoint(
    account_id: int,
    service: str,
    req: Optional[UnlinkCredentialRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    acct = await db.get(Account, account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    canonical = normalize_service_name(service)
    if not canonical or canonical not in SERVICE_ORDER:
        raise HTTPException(status_code=400, detail=f"Unknown service '{service}'")
    keep_copy = True if req is None else bool(req.keep_copy)
    res = await detach_service_link(
        db,
        account_id=account_id,
        service=canonical,
        keep_copy=keep_copy,
        actor=current_user.username,
    )
    return {
        "ok": True,
        **res,
        "credentials_status": await get_account_credentials_status(db, account_id),
    }


@router.delete("/{account_id}/credentials/{service}")
async def clear_credential_endpoint(
    account_id: int,
    service: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    acct = await db.get(Account, account_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    try:
        res = await clear_service_credentials(
            db,
            account_id=account_id,
            service=service,
            actor=current_user.username,
        )
        res["credentials_status"] = await get_account_credentials_status(db, account_id)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{account_id}/migrate-data")
async def migrate_account_data_endpoint(
    account_id: int,
    req: MigrateAccountDataRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Copy products, clips, orders, posts, settings, or credentials from source_account_id into account_id."""
    try:
        return await migrate_account_data(
            db,
            source_account_id=req.source_account_id,
            target_account_id=account_id,
            sections=req.sections,
            clip_copy_mode=req.clip_copy_mode,
            on_conflict=req.on_conflict,
            credential_mode=req.credential_mode,
            actor=current_user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{account_id}/export")
async def export_account_endpoint(
    account_id: int,
    download: bool = False,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Export an account's portable JSON bundle (secrets omitted)."""
    try:
        bundle = await export_account_bundle(db, account_id=account_id, include_secrets=False)
        if download:
            slug = (bundle.get("account") or {}).get("slug") or f"account-{account_id}"
            return JSONResponse(
                content=bundle,
                headers={"Content-Disposition": f'attachment; filename="{slug}-export.json"'},
            )
        return bundle
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{account_id}/import")
async def import_account_endpoint(
    account_id: int,
    req: ImportAccountBundleRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import a portable account JSON bundle into account_id."""
    try:
        return await import_account_bundle(
            db,
            target_account_id=account_id,
            bundle=req.bundle,
            sections=req.sections,
            on_conflict=req.on_conflict,
            actor=current_user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
