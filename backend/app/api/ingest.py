import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.logging import logger
from backend.app.models.models import Extraction, Order, OrderEvent, Upload, User
from backend.app.services.ai.gateway import AIGateway
from backend.app.services.catalog.service import CatalogService
from backend.app.services.ingest.pipeline import IngestPipeline
from backend.app.services.ingest.validators import validate_order_id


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
    prefix="/api/ingest",
    tags=["Ingest"],
    dependencies=[Depends(_require_user_when_seeded)],
)

_default_ai_gateway = AIGateway(
    default_rpm=15,
    default_rpd=500,
    fake_provider=(settings.ENVIRONMENT == "testing"),
)
_catalog_service = CatalogService()
_default_pipeline = IngestPipeline(_default_ai_gateway, _catalog_service)


def get_ingest_pipeline() -> IngestPipeline:
    return _default_pipeline


async def build_live_pipeline(db: AsyncSession, account_id: int = 1) -> IngestPipeline:
    """Build an IngestPipeline wired with decrypted Gemini vault keys & configured model for account_id."""
    gw = await AIGateway.from_db(db, account_id=account_id)
    return IngestPipeline(gw, _catalog_service, batch_size=5, account_id=account_id)


class ProcessRequest(BaseModel):
    upload_ids: List[int]


class ExtractionApproveRequest(BaseModel):
    order_id: str
    status_stage: str
    product_name_raw: str
    price: float
    quantity: int = 1
    commission_rate: float = 0.10
    est_commission: Optional[float] = None
    actual_commission: Optional[float] = None
    settle_date_est: Optional[str] = None
    product_id: Optional[int] = None


@router.post("/upload")
async def upload_files(
    files: List[UploadFile] = File(...),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    pipeline: IngestPipeline = Depends(get_ingest_pipeline),
):
    """Upload multiple screenshots or spreadsheets with SHA256 deduplication."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    results = []
    for f in files:
        content = await f.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"Uploaded file '{f.filename}' is empty.")
        upload_rec, is_new = await pipeline.ingest_file(
            db, f.filename or "upload.bin", content, source_channel="web", account_id=account_id
        )
        results.append(
            {
                "id": upload_rec.id,
                "filename": upload_rec.filename,
                "file_hash": upload_rec.file_hash,
                "file_type": upload_rec.file_type,
                "status": upload_rec.status,
                "is_duplicate": not is_new,
            }
        )
    return {"uploads": results}


@router.post("/process")
async def process_batch(
    req: ProcessRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Batch-process uploaded files using deterministic XLSX/CSV parsers and real Gemini Vision batching."""
    owned_ids = list(
        (
            await db.execute(
                select(Upload.id).where(Upload.id.in_(req.upload_ids), Upload.account_id == account_id)
            )
        ).scalars().all()
    )
    pipeline = await build_live_pipeline(db, account_id=account_id)
    summary = await pipeline.process_batch_uploads(db, owned_ids)
    return summary


@router.post("/upload-and-process")
async def upload_and_process(
    files: List[UploadFile] = File(...),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Convenience single-call upload + process returning uploaded records and parse/vision summary."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    pipeline = await build_live_pipeline(db, account_id=account_id)
    uploads_meta = []
    to_process_ids: List[int] = []
    for f in files:
        content = await f.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"Uploaded file '{f.filename}' is empty.")
        rec, is_new = await pipeline.ingest_file(
            db,
            f.filename or "upload.bin",
            content,
            source_channel="web",
            account_id=account_id,
            initial_status="claimed",
        )
        uploads_meta.append(
            {
                "id": rec.id,
                "filename": rec.filename,
                "file_hash": rec.file_hash,
                "file_type": rec.file_type,
                "status": rec.status,
                "is_duplicate": not is_new,
            }
        )
        if rec.status in ("pending", "claimed", "failed"):
            to_process_ids.append(rec.id)

    summary = await pipeline.process_batch_uploads(db, to_process_ids, allow_claimed=True)
    return {"uploads": uploads_meta, "summary": summary}


@router.get("/uploads")
async def list_uploads(
    limit: int = 50,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Upload)
        .where(Upload.account_id == account_id)
        .order_by(Upload.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    items = []
    for u in rows:
        summary_data = None
        if u.ingest_summary_json:
            try:
                summary_data = json.loads(u.ingest_summary_json)
            except Exception:
                summary_data = None
        items.append(
            {
                "id": u.id,
                "filename": u.filename,
                "file_type": u.file_type,
                "status": u.status,
                "source_channel": getattr(u, "source_channel", "web"),
                "file_hash": u.file_hash,
                "summary": summary_data,
                "created_at": u.created_at.isoformat() if u.created_at else None,
                "completed_at": u.completed_at.isoformat() if u.completed_at else None,
                "error_message": u.error_message,
            }
        )
    return {"uploads": items}


@router.get("/uploads/{upload_id}")
async def get_upload_detail(
    upload_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    u = (
        await db.execute(select(Upload).where(Upload.id == upload_id, Upload.account_id == account_id))
    ).scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="Upload not found")
    summary_data = None
    if u.ingest_summary_json:
        try:
            summary_data = json.loads(u.ingest_summary_json)
        except Exception:
            summary_data = None
    exts = (
        await db.execute(
            select(Extraction).where(Extraction.upload_id == upload_id, Extraction.account_id == account_id)
        )
    ).scalars().all()
    orders = (
        await db.execute(select(Order).where(Order.last_upload_id == upload_id, Order.account_id == account_id))
    ).scalars().all()
    return {
        "id": u.id,
        "filename": u.filename,
        "file_type": u.file_type,
        "status": u.status,
        "source_channel": getattr(u, "source_channel", "web"),
        "summary": summary_data,
        "error_message": u.error_message,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "completed_at": u.completed_at.isoformat() if u.completed_at else None,
        "extractions_count": len(exts),
        "orders_touched": [
            {
                "order_id": o.order_id,
                "product_name_raw": o.product_name_raw,
                "status_stage": o.status_stage,
                "gmv": o.gmv,
                "est_commission": o.est_commission,
                "actual_commission": o.actual_commission,
            }
            for o in orders
        ],
    }


@router.post("/uploads/{upload_id}/retry")
async def retry_upload(
    upload_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    u = (
        await db.execute(select(Upload).where(Upload.id == upload_id, Upload.account_id == account_id))
    ).scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="Upload not found")
    u.status = "pending"
    u.error_message = None
    await db.commit()
    pipeline = await build_live_pipeline(db, account_id=account_id)
    summary = await pipeline.process_batch_uploads(db, [u.id])
    return summary


@router.post("/uploads/{upload_id}/undo")
async def undo_upload(
    upload_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Undo orders that were created exclusively by this upload and delete the upload record."""
    u = (
        await db.execute(select(Upload).where(Upload.id == upload_id, Upload.account_id == account_id))
    ).scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="Upload not found")

    created_events = (
        await db.execute(
            select(OrderEvent.order_id).where(
                OrderEvent.account_id == account_id,
                OrderEvent.upload_id == upload_id,
                OrderEvent.old_stage.is_(None),
            )
        )
    ).scalars().all()

    deleted_orders = 0
    if created_events:
        # Only delete orders whose last update was still from this upload
        res = await db.execute(
            delete(Order).where(
                Order.account_id == account_id,
                Order.order_id.in_(created_events),
                Order.last_upload_id == upload_id,
            )
        )
        deleted_orders = res.rowcount or 0

    await db.execute(
        delete(OrderEvent).where(OrderEvent.account_id == account_id, OrderEvent.upload_id == upload_id)
    )
    await db.delete(u)
    await db.commit()
    return {"status": "undone", "upload_id": upload_id, "deleted_orders": deleted_orders}


@router.delete("/uploads/{upload_id}")
async def delete_upload(
    upload_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Delete an upload record, its extractions, unlink references, and safely remove stored file if unreferenced."""
    u = (
        await db.execute(select(Upload).where(Upload.id == upload_id, Upload.account_id == account_id))
    ).scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="Upload not found")

    storage_path = u.storage_path
    await db.execute(
        update(OrderEvent)
        .where(OrderEvent.account_id == account_id, OrderEvent.upload_id == upload_id)
        .values(upload_id=None)
    )
    await db.execute(
        update(Order)
        .where(Order.account_id == account_id, Order.last_upload_id == upload_id)
        .values(last_upload_id=None)
    )
    await db.execute(
        delete(Extraction).where(Extraction.upload_id == upload_id, Extraction.account_id == account_id)
    )
    await db.delete(u)
    await db.commit()

    file_deleted = False
    if storage_path:
        other_ref = (
            await db.execute(select(Upload.id).where(Upload.storage_path == storage_path).limit(1))
        ).scalar_one_or_none()
        if other_ref is None:
            try:
                data_root = Path(settings.DATA_DIR).resolve()
                p = Path(storage_path)
                candidate = p.resolve() if p.is_absolute() else (data_root / p).resolve()
                candidate.relative_to(data_root)
                if candidate.exists() and candidate.is_file():
                    candidate.unlink()
                    file_deleted = True
            except Exception as exc:
                logger.warning("Skipped deleting upload file", path=storage_path, error=str(exc))

    return {"ok": True, "deleted_upload_id": upload_id, "file_deleted": file_deleted}


@router.get("/review-queue")
async def get_review_queue(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve extractions flagged for manual review."""
    stmt = (
        select(Extraction, Upload)
        .join(Upload, Extraction.upload_id == Upload.id)
        .where(
            Extraction.account_id == account_id,
            Extraction.review_status == "pending_review",
        )
        .order_by(Extraction.created_at.desc())
    )
    rows = (await db.execute(stmt)).all()

    items = []
    for ext, up in rows:
        parsed_data: Dict[str, Any] = {}
        if ext.raw_json:
            try:
                parsed_data = json.loads(ext.raw_json)
            except Exception:
                parsed_data = {}

        items.append(
            {
                "extraction_id": ext.id,
                "upload_id": up.id,
                "filename": up.filename,
                "image_index": ext.image_index,
                "model_used": ext.model_used,
                "prompt_version": ext.prompt_version,
                "confidence": ext.confidence,
                "extracted_data": parsed_data,
                "created_at": ext.created_at.isoformat() if ext.created_at else None,
            }
        )

    return {"items": items}


@router.post("/review-queue/{id}/approve")
async def approve_review_item(
    id: int,
    req: ExtractionApproveRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    pipeline: IngestPipeline = Depends(get_ingest_pipeline),
):
    """Manually approve and upsert an extracted order into orders table."""
    ext_stmt = select(Extraction).where(Extraction.id == id, Extraction.account_id == account_id)
    ext = (await db.execute(ext_stmt)).scalars().first()
    if not ext:
        raise HTTPException(status_code=404, detail="Extraction item not found")

    is_valid, clean_id, reason = validate_order_id(req.order_id)
    if not is_valid or not clean_id:
        raise HTTPException(status_code=400, detail=f"Invalid Order ID: {reason}")

    order_data = SimpleNamespace(
        order_id=clean_id,
        status_stage=req.status_stage,
        product_name_raw=req.product_name_raw,
        price=req.price,
        quantity=req.quantity,
        gmv=round(req.price * req.quantity, 2),
        commission_rate=req.commission_rate,
        est_commission=req.est_commission,
        actual_commission=req.actual_commission,
        settle_date_est=req.settle_date_est,
        is_shop_ads=False,
        confidence=1.0,
        order_date=None,
    )

    await pipeline._upsert_order(
        db,
        order_data,
        source="manual",
        upload_id=ext.upload_id,
        product_id=req.product_id,
        force_approve=True,
        account_id=account_id,
    )

    ext.review_status = "manually_approved"
    await db.commit()

    return {"status": "approved", "order_id": clean_id}


@router.post("/review-queue/{id}/reject")
async def reject_review_item(
    id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    ext_stmt = select(Extraction).where(Extraction.id == id, Extraction.account_id == account_id)
    ext = (await db.execute(ext_stmt)).scalars().first()
    if not ext:
        raise HTTPException(status_code=404, detail="Extraction item not found")

    ext.review_status = "rejected"
    await db.commit()
    return {"status": "rejected", "id": id}
