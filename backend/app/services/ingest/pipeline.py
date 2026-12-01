import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.logging import logger
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import (
    Extraction,
    Order,
    OrderEvent,
    Post,
    PostMetricDaily,
    SalesDaily,
    Upload,
)
from backend.app.services.ai.gateway import AIGateway
from backend.app.services.ai.schemas import BatchedOrdersExtraction
from backend.app.services.catalog.service import CatalogService
from backend.app.services.ingest.classifier import classify_file
from backend.app.services.ingest.product_linker import (
    link_order_to_post_detailed,
    link_order_to_product,
)
from backend.app.services.ingest.spreadsheet import (
    parse_content_spreadsheet,
    parse_orders_spreadsheet_detailed,
)
from backend.app.services.ingest.validators import (
    SOURCE_PRIORITY,
    is_stage_progression_valid,
    normalize_stage,
    validate_commission_tolerance,
    validate_order_id,
)

DEFAULT_UPLOADS_DIR = os.path.join(settings.DATA_DIR, "uploads")
os.makedirs(DEFAULT_UPLOADS_DIR, exist_ok=True)


def _compute_file_hash(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()


class IngestPipeline:
    """Unified file ingestion, classification, validation, and idempotent order reconciliation."""

    def __init__(
        self,
        ai_gateway: AIGateway,
        catalog_service: Optional[CatalogService] = None,
        upload_dir: Optional[str] = None,
        batch_size: int = 5,
        account_id: int = 1,
    ):
        self.ai_gateway = ai_gateway
        self.catalog_service = catalog_service or CatalogService()
        self.upload_dir = upload_dir or DEFAULT_UPLOADS_DIR
        os.makedirs(self.upload_dir, exist_ok=True)
        self.batch_size = batch_size
        self.account_id = int(account_id or 1)

    async def ingest_file(
        self,
        db: AsyncSession,
        filename: str,
        file_bytes: bytes,
        source_channel: str = "web",
        account_id: Optional[int] = None,
        initial_status: str = "pending",
    ) -> Tuple[Upload, bool]:
        """
        Save file to storage, check SHA256 hash idempotency per account, classify, and create Upload record.
        Returns (upload_record, is_new).
        """
        acct_id = int(account_id if account_id is not None else self.account_id or 1)
        file_hash = _compute_file_hash(file_bytes)

        stmt = select(Upload).where(Upload.account_id == acct_id, Upload.file_hash == file_hash)
        res = await db.execute(stmt)
        existing = res.scalar_one_or_none()
        if existing and existing.status in ("completed", "review_required", "pending", "claimed", "processing"):
            logger.info("ingest_dedup_hit", filename=filename, existing_id=existing.id, account_id=acct_id)
            return existing, False

        file_type = classify_file(filename, file_bytes)
        ext = os.path.splitext(filename)[1].lower()
        safe_name = f"{uuid.uuid4().hex[:12]}{ext}"
        storage_path = os.path.join(self.upload_dir, safe_name)

        with open(storage_path, "wb") as f:
            f.write(file_bytes)

        if existing:
            existing.storage_path = storage_path
            existing.status = initial_status
            existing.error_message = None
            existing.source_channel = source_channel
            await db.commit()
            await db.refresh(existing)
            return existing, True

        upload = Upload(
            account_id=acct_id,
            file_hash=file_hash,
            filename=filename,
            file_type=file_type,
            storage_path=storage_path,
            status=initial_status,
            source_channel=source_channel,
        )
        db.add(upload)
        await db.commit()
        await db.refresh(upload)
        logger.info("ingest_file_queued", upload_id=upload.id, file_type=file_type, filename=filename, account_id=acct_id)
        return upload, True

    async def process_batch_uploads(
        self, db: AsyncSession, upload_ids: List[int], allow_claimed: bool = False
    ) -> Dict[str, Any]:
        """Process queued uploads, batching screenshots and parsing spreadsheets deterministically."""
        summary: Dict[str, Any] = {
            "processed_uploads": 0,
            "ai_api_calls_made": 0,
            "image_orders_auto_approved": 0,
            "image_orders_review_required": 0,
            "spreadsheet_orders_ingested": 0,
            "orders_upserted": 0,
            "orders_inserted": 0,
            "orders_updated": 0,
            "orders_unchanged": 0,
            "review_required": 0,
            "errors": [],
            "details": [],
        }
        if not upload_ids:
            return summary

        stmt = select(Upload).where(Upload.id.in_(upload_ids))
        res = await db.execute(stmt)
        uploads = list(res.scalars().all())

        image_uploads: List[Upload] = []
        spreadsheet_uploads: List[Upload] = []
        content_uploads: List[Upload] = []
        sales_uploads: List[Upload] = []
        unknown_uploads: List[Upload] = []

        skip_statuses = {"completed", "review_required", "processing"}
        if not allow_claimed:
            skip_statuses.add("claimed")

        claimed_for_processing: List[Upload] = []
        for u in uploads:
            if u.status in skip_statuses:
                continue
            claimed_for_processing.append(u)
            if u.file_type == "image_orders":
                image_uploads.append(u)
            elif u.file_type == "spreadsheet_orders":
                spreadsheet_uploads.append(u)
            elif u.file_type == "spreadsheet_content":
                content_uploads.append(u)
            elif u.file_type == "spreadsheet_sales":
                sales_uploads.append(u)
            else:
                unknown_uploads.append(u)

        if not claimed_for_processing:
            return summary

        # Persist 'processing' status immediately before slow parsers or Vision API calls
        # so concurrent ingest_check cron ticks cannot steal the same uploads.
        for u in claimed_for_processing:
            u.status = "processing"
        await db.commit()

        for u in spreadsheet_uploads + sales_uploads:
            res_dict = await self._process_spreadsheet_orders(db, u)
            summary["processed_uploads"] += 1
            summary["spreadsheet_orders_ingested"] += res_dict.get("orders_upserted", 0)
            for k in ("orders_upserted", "orders_inserted", "orders_updated", "orders_unchanged"):
                summary[k] += res_dict.get(k, 0)
            if res_dict.get("error"):
                summary["errors"].append(res_dict["error"])
            summary["details"].append({"upload_id": u.id, "filename": u.filename, "file_type": u.file_type, **res_dict})

        for u in content_uploads:
            res_dict = await self._process_spreadsheet_content(db, u)
            summary["processed_uploads"] += 1
            if res_dict.get("error"):
                summary["errors"].append(res_dict["error"])
            summary["details"].append({"upload_id": u.id, "filename": u.filename, "file_type": u.file_type, **res_dict})

        for u in unknown_uploads:
            u.status = "failed"
            u.error_message = f"Unsupported file format: {os.path.splitext(u.filename)[1] or 'unknown'}"
            u.completed_at = datetime.utcnow()
            summary["errors"].append(f"{u.filename}: {u.error_message}")
            summary["processed_uploads"] += 1
            summary["details"].append({"upload_id": u.id, "filename": u.filename, "error": u.error_message})

        for i in range(0, len(image_uploads), self.batch_size):
            chunk = image_uploads[i : i + self.batch_size]
            res_dict = await self._process_image_batch(db, chunk)
            summary["processed_uploads"] += len(chunk)
            summary["ai_api_calls_made"] += res_dict.get("ai_calls", 0)
            summary["image_orders_auto_approved"] += res_dict.get("orders_upserted", 0)
            summary["image_orders_review_required"] += res_dict.get("review_required", 0)
            summary["review_required"] += res_dict.get("review_required", 0)
            for k in ("orders_upserted", "orders_inserted", "orders_updated", "orders_unchanged"):
                summary[k] += res_dict.get(k, 0)
            if res_dict.get("error"):
                summary["errors"].append(res_dict["error"])
            summary["details"].append(
                {
                    "upload_ids": [c.id for c in chunk],
                    "filenames": [c.filename for c in chunk],
                    "file_type": "image_orders",
                    **res_dict,
                }
            )

        await db.commit()
        return summary

    async def _process_spreadsheet_orders(self, db: AsyncSession, upload: Upload) -> Dict[str, Any]:
        counts: Dict[str, Any] = {
            "orders_upserted": 0,
            "orders_inserted": 0,
            "orders_updated": 0,
            "orders_unchanged": 0,
            "review_required": 0,
            "error": None,
        }
        try:
            upload.status = "processing"
            with open(upload.storage_path, "rb") as f:
                data = f.read()

            ext = os.path.splitext(upload.filename)[1].lower()
            source_name = "xlsx" if ext in (".xlsx", ".xlsm", ".xls") else "csv"
            items, parse_report = parse_orders_spreadsheet_detailed(data, upload.filename)

            acct_id = int(getattr(upload, "account_id", self.account_id) or 1)
            seen_in_file: set[str] = set()
            for item in items:
                if item.order_id in seen_in_file:
                    continue
                seen_in_file.add(item.order_id)
                outcome = await self._upsert_order(
                    db,
                    item,
                    source=source_name,
                    upload_id=upload.id,
                    force_approve=True,
                    account_id=acct_id,
                )
                counts["orders_upserted"] += 1
                if outcome == "inserted":
                    counts["orders_inserted"] += 1
                elif outcome == "updated":
                    counts["orders_updated"] += 1
                else:
                    counts["orders_unchanged"] += 1

            summary_payload = {**parse_report, **{k: v for k, v in counts.items() if k != "error"}}
            upload.ingest_summary_json = json.dumps(summary_payload)
            upload.status = "completed"
            upload.completed_at = datetime.utcnow()
            counts["report"] = parse_report
        except Exception as e:
            logger.error("spreadsheet_ingest_failed", upload_id=upload.id, error=str(e))
            upload.status = "failed"
            upload.error_message = str(e)
            upload.completed_at = datetime.utcnow()
            counts["error"] = f"{upload.filename}: {e}"
        return counts

    async def _process_spreadsheet_content(self, db: AsyncSession, upload: Upload) -> Dict[str, Any]:
        counts: Dict[str, Any] = {"metrics_rows": 0, "error": None}
        try:
            acct_id = int(getattr(upload, "account_id", self.account_id) or 1)
            upload.status = "processing"
            with open(upload.storage_path, "rb") as f:
                data = f.read()
            rows = parse_content_spreadsheet(data, upload.filename)
            today_str = today_str_in_tz(await get_account_timezone(db, acct_id))
            matched = 0
            for r in rows:
                post: Optional[Post] = None
                if r.get("buffer_post_id"):
                    res = await db.execute(
                        select(Post).where(Post.account_id == acct_id, Post.buffer_post_id == r["buffer_post_id"])
                    )
                    post = res.scalar_one_or_none()
                if not post and r.get("tiktok_video_id"):
                    res = await db.execute(
                        select(Post).where(
                            Post.account_id == acct_id,
                            (Post.tiktok_video_id == r["tiktok_video_id"])
                            | (Post.tiktok_item_id == r["tiktok_video_id"]),
                        )
                    )
                    post = res.scalar_one_or_none()
                if post:
                    matched += 1
                    metric_date = r.get("date") or today_str
                    existing_m = await db.execute(
                        select(PostMetricDaily).where(
                            PostMetricDaily.account_id == acct_id,
                            PostMetricDaily.post_id == post.id,
                            PostMetricDaily.date == metric_date,
                        )
                    )
                    m_row = existing_m.scalar_one_or_none()
                    if m_row:
                        m_row.views = max(m_row.views, r.get("views", 0))
                        m_row.likes = max(m_row.likes, r.get("likes", 0))
                        m_row.comments = max(m_row.comments, r.get("comments", 0))
                        m_row.shares = max(m_row.shares, r.get("shares", 0))
                        m_row.source = "csv"
                    else:
                        db.add(
                            PostMetricDaily(
                                account_id=acct_id,
                                post_id=post.id,
                                date=metric_date,
                                views=r.get("views", 0),
                                likes=r.get("likes", 0),
                                comments=r.get("comments", 0),
                                shares=r.get("shares", 0),
                                source="csv",
                            )
                        )
                    post.metrics_updated_at = datetime.utcnow()
            upload.ingest_summary_json = json.dumps({"rows_read": len(rows), "posts_matched": matched})
            upload.status = "completed"
            upload.completed_at = datetime.utcnow()
            counts["metrics_rows"] = matched
        except Exception as e:
            upload.status = "failed"
            upload.error_message = str(e)
            upload.completed_at = datetime.utcnow()
            counts["error"] = f"{upload.filename}: {e}"
        return counts

    async def _process_image_batch(self, db: AsyncSession, chunk: List[Upload]) -> Dict[str, Any]:
        counts: Dict[str, Any] = {
            "ai_calls": 0,
            "orders_upserted": 0,
            "orders_inserted": 0,
            "orders_updated": 0,
            "orders_unchanged": 0,
            "review_required": 0,
            "error": None,
        }
        image_bytes_list: List[bytes] = []
        for u in chunk:
            u.status = "processing"
            try:
                with open(u.storage_path, "rb") as f:
                    image_bytes_list.append(f.read())
            except Exception as e:
                u.status = "failed"
                u.error_message = f"Failed reading stored image: {e}"
                u.completed_at = datetime.utcnow()
                counts["error"] = u.error_message
                return counts

        try:
            calls_before = self.ai_gateway.call_count
            extraction_res: BatchedOrdersExtraction = await self.ai_gateway.extract_orders_from_batch(
                image_bytes_list,
                task="vision_extraction",
                db=db,
            )
            counts["ai_calls"] = max(1 if image_bytes_list else 0, self.ai_gateway.call_count - calls_before)
            model_used = self.ai_gateway.last_model_used or "gemini-vision"
            prompt_ver = self.ai_gateway.last_prompt_version or "v2.0"

            seen_order_ids_in_batch: set[str] = set()
            results_by_idx = {r.image_index: r for r in extraction_res.results}

            for idx, u in enumerate(chunk):
                res_obj = results_by_idx.get(idx)
                if not res_obj or not res_obj.orders:
                    u.status = "completed"
                    u.completed_at = datetime.utcnow()
                    u.ingest_summary_json = json.dumps(
                        {
                            "orders_found": 0,
                            "screen_type": res_obj.screen_type if res_obj else "unknown",
                            "notes": res_obj.notes if res_obj else "No order cards detected.",
                            "model_used": model_used,
                        }
                    )
                    continue

                needs_upload_review = False
                img_inserted = 0
                img_updated = 0
                img_unchanged = 0
                img_review = 0

                for item in res_obj.orders:
                    raw_oid = re.sub(r"\s+", "", item.order_id or "")
                    oid_valid, clean_oid, oid_reason = validate_order_id(raw_oid)
                    if clean_oid:
                        item.order_id = clean_oid

                    dup_key = clean_oid or raw_oid
                    if dup_key and dup_key in seen_order_ids_in_batch:
                        continue
                    if dup_key:
                        seen_order_ids_in_batch.add(dup_key)

                    tol_reasons: list[str] = []
                    comm_valid = validate_commission_tolerance(
                        price=item.price,
                        quantity=item.quantity,
                        commission_rate=item.commission_rate,
                        est_commission=item.actual_commission if item.actual_commission is not None else item.est_commission,
                        tolerance_reason=tol_reasons,
                        base_amount=item.est_commission_base,
                    )

                    if not oid_valid or item.confidence < 0.85 or not comm_valid or bool(item.uncertain_fields):
                        needs_upload_review = True
                        counts["review_required"] += 1
                        img_review += 1
                        notes = []
                        if not oid_valid and oid_reason:
                            notes.append(oid_reason)
                        notes.extend(tol_reasons)
                        if item.confidence < 0.85:
                            notes.append(f"Low OCR confidence {item.confidence:.2f}")
                        if item.uncertain_fields:
                            notes.append(f"Uncertain fields: {','.join(item.uncertain_fields)}")

                        u_acct_id = int(getattr(u, "account_id", self.account_id) or 1)
                        db.add(
                            Extraction(
                                account_id=u_acct_id,
                                upload_id=u.id,
                                image_index=idx,
                                model_used=model_used,
                                prompt_version=prompt_ver,
                                raw_json=json.dumps({**item.model_dump(), "_review_reason": "; ".join(notes)}),
                                confidence=item.confidence,
                                review_status="pending_review",
                                order_id_extracted=raw_oid or f"unknown_{u.id}_{idx}",
                            )
                        )
                    else:
                        u_acct_id = int(getattr(u, "account_id", self.account_id) or 1)
                        db.add(
                            Extraction(
                                account_id=u_acct_id,
                                upload_id=u.id,
                                image_index=idx,
                                model_used=model_used,
                                prompt_version=prompt_ver,
                                raw_json=item.model_dump_json(),
                                confidence=item.confidence,
                                review_status="auto_approved",
                                order_id_extracted=item.order_id,
                            )
                        )
                        src = "screenshot_settled" if item.actual_commission is not None else "screenshot"
                        outcome = await self._upsert_order(
                            db,
                            item,
                            source=src,
                            upload_id=u.id,
                            force_approve=False,
                            account_id=u_acct_id,
                        )
                        counts["orders_upserted"] += 1
                        if outcome == "inserted":
                            counts["orders_inserted"] += 1
                            img_inserted += 1
                        elif outcome == "updated":
                            counts["orders_updated"] += 1
                            img_updated += 1
                        else:
                            counts["orders_unchanged"] += 1
                            img_unchanged += 1

                u.ingest_summary_json = json.dumps(
                    {
                        "orders_found": len(res_obj.orders),
                        "inserted": img_inserted,
                        "updated": img_updated,
                        "unchanged": img_unchanged,
                        "review_required": img_review,
                        "model_used": model_used,
                    }
                )
                u.status = "review_required" if needs_upload_review else "completed"
                u.completed_at = datetime.utcnow()

        except Exception as e:
            logger.error("vision_batch_failed", error=str(e))
            counts["error"] = str(e)
            for u in chunk:
                u.status = "failed"
                u.error_message = str(e)
                u.completed_at = datetime.utcnow()

        return counts

    async def _upsert_order(
        self,
        db: AsyncSession,
        item: Any,
        source: str = "xlsx",
        upload_id: Optional[int] = None,
        product_id: Optional[int] = None,
        force_approve: bool = False,
        account_id: Optional[int] = None,
    ) -> str:
        """
        Idempotent, monotonic order reconciliation scoped per account.
        Returns 'inserted', 'updated', or 'unchanged'.
        """
        acct_id = int(account_id if account_id is not None else self.account_id or 1)
        new_stage = normalize_stage(getattr(item, "status_stage", "unpaid"))
        incoming_priority = SOURCE_PRIORITY.get(source, 1)
        today_str = today_str_in_tz(await get_account_timezone(db, acct_id))
        clean_order_date = getattr(item, "order_date", None) or today_str
        product_name_raw = getattr(item, "product_name_raw", "") or "Unknown Product"
        price = float(getattr(item, "price", 0.0) or 0.0)
        quantity = int(getattr(item, "quantity", 1) or 1)
        raw_gmv = getattr(item, "gmv", 0.0)
        gmv_val = float(raw_gmv) if raw_gmv and float(raw_gmv) > 0 else round(price * max(1, quantity), 2)
        commission_rate = float(getattr(item, "commission_rate", 0.10) or 0.10)
        est_commission = getattr(item, "est_commission", None)
        actual_commission = getattr(item, "actual_commission", None)
        settle_date_est = getattr(item, "settle_date_est", None)
        is_shop_ads = bool(getattr(item, "is_shop_ads", False))
        confidence = float(getattr(item, "confidence", 1.0) or 1.0)

        sku_id = getattr(item, "sku_id", None)
        product_id_tiktok = getattr(item, "product_id_tiktok", None)
        shop_name = getattr(item, "shop_name", None)
        order_type = getattr(item, "order_type", None)
        content_id = getattr(item, "content_id", None)
        content_type = getattr(item, "content_type", None)
        est_commission_base = getattr(item, "est_commission_base", None)
        actual_commission_base = getattr(item, "actual_commission_base", None)
        settlement_date_actual = getattr(item, "settlement_date_actual", None)
        commission_breakdown_json = getattr(item, "commission_breakdown_json", None)
        caption_snippet = getattr(item, "caption_snippet", None)

        resolved_product_id = product_id
        if not resolved_product_id:
            resolved_product_id, _, _ = await link_order_to_product(
                db,
                raw_name=product_name_raw,
                product_id_tiktok=product_id_tiktok,
                account_id=acct_id,
            )

        matched_post_id, attribution_method = await link_order_to_post_detailed(
            db,
            content_id=content_id,
            caption_snippet=caption_snippet,
            product_id=resolved_product_id,
            order_date=clean_order_date,
            account_id=acct_id,
        )
        if matched_post_id and not resolved_product_id:
            mp = await db.get(Post, matched_post_id)
            if mp and mp.product_id:
                resolved_product_id = mp.product_id

        stmt = select(Order).where(Order.account_id == acct_id, Order.order_id == item.order_id)
        res = await db.execute(stmt)
        existing = res.scalar_one_or_none()

        if existing:
            old_stage = existing.status_stage
            old_actual = existing.actual_commission
            changed_fields: Dict[str, Any] = {}

            if is_stage_progression_valid(old_stage, new_stage, existing.source_priority or 1, incoming_priority):
                if new_stage != existing.status_stage:
                    changed_fields["status_stage"] = [existing.status_stage, new_stage]
                    existing.status_stage = new_stage

            if incoming_priority >= (existing.source_priority or 1):
                if product_name_raw and not product_name_raw.endswith(("...", "…")):
                    if existing.product_name_raw != product_name_raw:
                        changed_fields["product_name_raw"] = [existing.product_name_raw, product_name_raw]
                        existing.product_name_raw = product_name_raw
                if price > 0 and existing.price != price:
                    existing.price = price
                if quantity > 0:
                    existing.quantity = quantity
                if gmv_val > 0 and existing.gmv != gmv_val:
                    changed_fields["gmv"] = [existing.gmv, gmv_val]
                    existing.gmv = gmv_val
                if commission_rate > 0:
                    existing.commission_rate = commission_rate
                if est_commission is not None and existing.est_commission != est_commission:
                    changed_fields["est_commission"] = [existing.est_commission, est_commission]
                    existing.est_commission = est_commission
                if getattr(item, "order_date", None):
                    if not existing.order_date or source in ("xlsx", "csv"):
                        existing.order_date = item.order_date
                existing.source = source
                existing.source_priority = incoming_priority
            else:
                if not existing.order_date and getattr(item, "order_date", None):
                    existing.order_date = item.order_date

            for attr, val in (
                ("sku_id", sku_id),
                ("product_id_tiktok", product_id_tiktok),
                ("shop_name", shop_name),
                ("order_type", order_type),
                ("content_id", content_id),
                ("content_type", content_type),
                ("est_commission_base", est_commission_base),
                ("actual_commission_base", actual_commission_base),
                ("commission_breakdown_json", commission_breakdown_json),
                ("settlement_date_actual", settlement_date_actual),
            ):
                if val is not None and (getattr(existing, attr) is None or incoming_priority >= (existing.source_priority or 1)):
                    setattr(existing, attr, val)

            if is_shop_ads and not existing.is_shop_ads:
                existing.is_shop_ads = True

            if actual_commission is not None and (
                existing.actual_commission is None or incoming_priority >= (existing.source_priority or 1)
            ):
                if existing.actual_commission != actual_commission:
                    changed_fields["actual_commission"] = [existing.actual_commission, actual_commission]
                    existing.actual_commission = actual_commission

            if settle_date_est and existing.settle_date_est != settle_date_est:
                if existing.settle_date_est:
                    existing.settle_date_changes += 1
                    changed_fields["settle_date_est"] = [existing.settle_date_est, settle_date_est]
                existing.settle_date_est = settle_date_est

            if resolved_product_id and not existing.product_id:
                existing.product_id = resolved_product_id
            if matched_post_id and (not existing.matched_post_id or (attribution_method == "exact" and existing.attribution_method != "exact")):
                existing.matched_post_id = matched_post_id
                existing.attribution_method = attribution_method

            if not changed_fields:
                return "unchanged"

            if upload_id is not None:
                existing.last_upload_id = upload_id

            db.add(
                OrderEvent(
                    account_id=acct_id,
                    order_id=existing.order_id,
                    upload_id=upload_id,
                    source=source,
                    old_stage=old_stage,
                    new_stage=existing.status_stage,
                    old_actual_commission=old_actual,
                    new_actual_commission=existing.actual_commission,
                    changes_json=json.dumps(changed_fields),
                )
            )
            await self._update_sales_daily(db, existing.order_date or clean_order_date, account_id=acct_id)
            return "updated"

        new_order = Order(
            account_id=acct_id,
            order_id=item.order_id,
            status_stage=new_stage,
            product_id=resolved_product_id,
            product_name_raw=product_name_raw,
            price=price,
            quantity=quantity,
            gmv=gmv_val,
            commission_rate=commission_rate,
            est_commission=est_commission,
            actual_commission=actual_commission,
            settle_date_est=settle_date_est,
            is_shop_ads=is_shop_ads,
            matched_post_id=matched_post_id,
            attribution_method=attribution_method,
            confidence=1.0 if force_approve else confidence,
            order_date=clean_order_date,
            sku_id=sku_id,
            product_id_tiktok=product_id_tiktok,
            shop_name=shop_name,
            order_type=order_type,
            content_id=content_id,
            content_type=content_type,
            est_commission_base=est_commission_base,
            actual_commission_base=actual_commission_base,
            commission_breakdown_json=commission_breakdown_json,
            source=source,
            source_priority=incoming_priority,
            last_upload_id=upload_id,
            settlement_date_actual=settlement_date_actual,
        )
        db.add(new_order)
        db.add(
            OrderEvent(
                account_id=acct_id,
                order_id=item.order_id,
                upload_id=upload_id,
                source=source,
                old_stage=None,
                new_stage=new_stage,
                old_actual_commission=None,
                new_actual_commission=actual_commission,
                changes_json=json.dumps({"action": "created", "gmv": gmv_val}),
            )
        )
        await db.flush()
        await self._update_sales_daily(db, clean_order_date, account_id=acct_id)
        return "inserted"

    async def _update_sales_daily(
        self,
        db: AsyncSession,
        date_str: str,
        account_id: Optional[int] = None,
    ) -> None:
        """Recalculate materialized daily sales aggregates for the given YYYY-MM-DD and account."""
        if not date_str:
            return
        acct_id = int(account_id if account_id is not None else self.account_id or 1)
        stmt = select(Order).where(Order.account_id == acct_id, Order.order_date == date_str)
        res = await db.execute(stmt)
        orders = res.scalars().all()

        orders_count = len(orders)
        refunds_count = sum(1 for o in orders if o.status_stage in ("cancelled", "refunded"))
        total_gmv = sum((o.gmv or 0.0) for o in orders)
        est_comm = sum((o.est_commission or 0.0) for o in orders)
        settled_comm = sum((o.actual_commission or 0.0) for o in orders)

        sd_stmt = select(SalesDaily).where(
            SalesDaily.account_id == acct_id,
            SalesDaily.date == date_str,
            SalesDaily.product_id.is_(None),
        )
        sd_res = await db.execute(sd_stmt)
        sd = sd_res.scalars().first()
        if sd:
            sd.orders_count = orders_count
            sd.refunds_count = refunds_count
            sd.gmv = total_gmv
            sd.est_commission = est_comm
            sd.settled_commission = settled_comm
        else:
            db.add(
                SalesDaily(
                    account_id=acct_id,
                    date=date_str,
                    product_id=None,
                    orders_count=orders_count,
                    gmv=total_gmv,
                    est_commission=est_comm,
                    settled_commission=settled_comm,
                    refunds_count=refunds_count,
                )
            )
            await db.flush()
