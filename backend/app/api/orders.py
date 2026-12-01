import json
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user
from backend.app.core.database import get_db
from backend.app.core.timezone import get_account_timezone, today_str_in_tz
from backend.app.models.models import Order, OrderEvent, Product, SalesDaily, User
from backend.app.services.ingest.product_linker import link_order_to_post, link_order_to_product

VALID_ORDER_STAGES = ("unpaid", "to_ship", "shipped", "delivered", "settled", "cancelled", "refunded")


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
    prefix="/api/orders",
    tags=["Orders"],
    dependencies=[Depends(_require_user_when_seeded)],
)


class CreateOrderRequest(BaseModel):
    order_id: Optional[str] = None
    status_stage: str = "unpaid"
    product_id: Optional[int] = None
    product_name_raw: Optional[str] = None
    price: float = 0.0
    quantity: int = 1
    gmv: Optional[float] = None
    commission_rate: float = 0.10
    est_commission: Optional[float] = None
    actual_commission: Optional[float] = None
    order_date: Optional[str] = None
    settle_date_est: Optional[str] = None
    shop_name: Optional[str] = None
    is_shop_ads: bool = False
    order_type: Optional[str] = None
    notes: Optional[str] = None


class UpdateOrderRequest(BaseModel):
    status_stage: Optional[str] = None
    product_id: Optional[int] = None
    product_name_raw: Optional[str] = None
    price: Optional[float] = None
    quantity: Optional[int] = None
    gmv: Optional[float] = None
    est_commission: Optional[float] = None
    actual_commission: Optional[float] = None
    commission_rate: Optional[float] = None
    order_date: Optional[str] = None
    settle_date_est: Optional[str] = None
    shop_name: Optional[str] = None
    is_shop_ads: Optional[bool] = None
    order_type: Optional[str] = None
    notes: Optional[str] = None


def _parse_notes(extra_json: Optional[str]) -> Optional[str]:
    if not extra_json:
        return None
    try:
        parsed = json.loads(extra_json)
        if isinstance(parsed, dict):
            return parsed.get("notes")
    except Exception:
        return None
    return None


def _with_notes(extra_json: Optional[str], notes: Optional[str]) -> Optional[str]:
    data: Dict[str, Any] = {}
    if extra_json:
        try:
            parsed = json.loads(extra_json)
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}
    clean_notes = (notes or "").strip()
    if clean_notes:
        data["notes"] = clean_notes
    else:
        data.pop("notes", None)
    return json.dumps(data) if data else None


def _serialize_order(order: Order, prod_name: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": order.id,
        "account_id": order.account_id,
        "order_id": order.order_id,
        "status_stage": order.status_stage,
        "product_id": order.product_id,
        "product_name": prod_name or order.product_name_raw,
        "product_name_raw": order.product_name_raw,
        "price": order.price,
        "quantity": order.quantity,
        "gmv": order.gmv,
        "commission_rate": order.commission_rate,
        "est_commission": order.est_commission,
        "actual_commission": order.actual_commission,
        "settle_date_est": order.settle_date_est,
        "settlement_date_actual": order.settlement_date_actual,
        "settle_date_changes": order.settle_date_changes,
        "is_shop_ads": order.is_shop_ads,
        "order_type": order.order_type or ("Shop ads order" if order.is_shop_ads else "Affiliate order"),
        "shop_name": order.shop_name,
        "content_id": order.content_id,
        "content_type": order.content_type,
        "sku_id": order.sku_id,
        "product_id_tiktok": order.product_id_tiktok,
        "est_commission_base": order.est_commission_base,
        "actual_commission_base": order.actual_commission_base,
        "source": order.source,
        "matched_post_id": order.matched_post_id,
        "order_date": order.order_date,
        "confidence": order.confidence,
        "notes": _parse_notes(order.extra_json),
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
    }


async def _find_order_for_account(db: AsyncSession, account_id: int, order_ref: str) -> Optional[Order]:
    order = (
        await db.execute(select(Order).where(Order.account_id == account_id, Order.order_id == order_ref))
    ).scalar_one_or_none()
    if not order and order_ref.isdigit():
        order = (
            await db.execute(select(Order).where(Order.account_id == account_id, Order.id == int(order_ref)))
        ).scalar_one_or_none()
    return order


async def _recalculate_sales_daily(db: AsyncSession, account_id: int, date_str: Optional[str]) -> None:
    if not date_str:
        return
    orders = (
        await db.execute(select(Order).where(Order.account_id == account_id, Order.order_date == date_str))
    ).scalars().all()
    orders_count = len(orders)
    refunds_count = sum(1 for o in orders if o.status_stage in ("cancelled", "refunded"))
    total_gmv = sum((o.gmv or 0.0) for o in orders)
    est_comm = sum((o.est_commission or 0.0) for o in orders)
    settled_comm = sum((o.actual_commission or 0.0) for o in orders)

    sd = (
        await db.execute(
            select(SalesDaily).where(
                SalesDaily.account_id == account_id,
                SalesDaily.date == date_str,
                SalesDaily.product_id.is_(None),
            )
        )
    ).scalars().first()
    if sd:
        sd.orders_count = orders_count
        sd.refunds_count = refunds_count
        sd.gmv = total_gmv
        sd.est_commission = est_comm
        sd.settled_commission = settled_comm
    elif orders_count > 0:
        db.add(
            SalesDaily(
                account_id=account_id,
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


@router.get("")
async def list_orders(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    status: Optional[str] = None,
    product_id: Optional[int] = None,
    source: Optional[str] = None,
    order_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    search: Optional[str] = None,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Order, Product.name.label("product_name"))
        .outerjoin(Product, Order.product_id == Product.id)
    )

    filters = [Order.account_id == account_id]
    if status:
        filters.append(Order.status_stage == status)
    if product_id:
        filters.append(Order.product_id == product_id)
    if source:
        filters.append(Order.source == source)
    if order_type == "shop_ads":
        filters.append(Order.is_shop_ads == True)
    elif order_type == "affiliate":
        filters.append(Order.is_shop_ads == False)
    if start_date:
        filters.append(Order.order_date >= start_date)
    if end_date:
        filters.append(Order.order_date <= end_date)
    if search:
        search_filter = (
            Order.order_id.contains(search)
            | Order.product_name_raw.contains(search)
            | Order.shop_name.contains(search)
        )
        filters.append(search_filter)

    stmt = stmt.where(and_(*filters))

    count_stmt = select(func.count(Order.id)).where(and_(*filters))
    total_count = (await db.execute(count_stmt)).scalar() or 0

    stmt = (
        stmt.order_by(Order.order_date.desc().nulls_last(), Order.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).all()

    items = [_serialize_order(order, prod_name=prod_name) for order, prod_name in rows]

    return {
        "account_id": account_id,
        "items": items,
        "total": total_count,
        "page": page,
        "page_size": page_size,
    }


@router.post("")
async def create_order(
    req: CreateOrderRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Manually create an affiliate order with audit OrderEvent and SalesDaily recalculation."""
    stage = (req.status_stage or "unpaid").strip().lower()
    if stage not in VALID_ORDER_STAGES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status_stage '{stage}'. Must be one of: {', '.join(VALID_ORDER_STAGES)}",
        )

    clean_order_id = (req.order_id or "").strip() or f"MAN{int(time.time() * 1000)}"
    existing = (
        await db.execute(
            select(Order).where(Order.account_id == account_id, Order.order_id == clean_order_id)
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail=f"Order '{clean_order_id}' already exists for this account.")

    prod_obj = None
    if req.product_id is not None:
        prod_obj = (
            await db.execute(
                select(Product).where(Product.id == req.product_id, Product.account_id == account_id)
            )
        ).scalar_one_or_none()
        if not prod_obj:
            raise HTTPException(status_code=404, detail="Selected product not found")

    raw_name = (req.product_name_raw or "").strip() or (prod_obj.name if prod_obj else "")
    if not raw_name:
        raise HTTPException(status_code=400, detail="Provide product_id or product_name_raw.")

    resolved_pid = prod_obj.id if prod_obj else None
    if resolved_pid is None:
        linked_pid, _, _ = await link_order_to_product(db, raw_name=raw_name, account_id=account_id)
        resolved_pid = linked_pid
        if resolved_pid:
            prod_obj = await db.get(Product, resolved_pid)

    qty = max(1, int(req.quantity or 1))
    price = float(req.price or 0.0)
    gmv = float(req.gmv) if req.gmv is not None else round(price * qty, 2)
    comm_rate = float(req.commission_rate if req.commission_rate is not None else (prod_obj.commission_rate if prod_obj else 0.10))
    est_comm = float(req.est_commission) if req.est_commission is not None else round(gmv * comm_rate, 2)

    tz = await get_account_timezone(db, account_id)
    order_date = (req.order_date or "").strip() or today_str_in_tz(tz)

    order = Order(
        account_id=account_id,
        order_id=clean_order_id[:64],
        status_stage=stage,
        product_id=resolved_pid,
        product_name_raw=raw_name[:255],
        price=round(price, 2),
        quantity=qty,
        gmv=round(gmv, 2),
        commission_rate=comm_rate,
        est_commission=round(est_comm, 2),
        actual_commission=round(float(req.actual_commission), 2) if req.actual_commission is not None else None,
        order_date=order_date[:32],
        settle_date_est=(req.settle_date_est or "").strip()[:32] or None,
        shop_name=(req.shop_name or "").strip()[:128] or None,
        is_shop_ads=bool(req.is_shop_ads),
        order_type=(req.order_type or "").strip()[:64] or ("Shop ads order" if req.is_shop_ads else "Affiliate order"),
        source="manual",
        source_priority=3,
        confidence=1.0,
        extra_json=_with_notes(None, req.notes),
    )
    db.add(order)
    await db.flush()

    db.add(
        OrderEvent(
            account_id=account_id,
            order_id=order.order_id,
            source="manual",
            old_stage=None,
            new_stage=order.status_stage,
            old_actual_commission=None,
            new_actual_commission=order.actual_commission,
            changes_json=json.dumps({"action": "manual_create", "gmv": order.gmv, "order_date": order.order_date}),
        )
    )
    await _recalculate_sales_daily(db, account_id, order.order_date)
    await db.commit()
    await db.refresh(order)
    return _serialize_order(order, prod_name=prod_obj.name if prod_obj else None)


@router.get("/summary")
async def get_orders_summary(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    base_filters = [Order.account_id == account_id]
    if start_date:
        base_filters.append(Order.order_date >= start_date)
    if end_date:
        base_filters.append(Order.order_date <= end_date)

    total_orders = (
        await db.execute(select(func.count(Order.id)).where(and_(*base_filters)))
    ).scalar() or 0
    total_gmv = (
        await db.execute(
            select(func.sum(Order.gmv)).where(
                and_(*base_filters),
                Order.status_stage.not_in(["cancelled", "refunded"]),
            )
        )
    ).scalar() or 0.0
    est_comm = (
        await db.execute(
            select(func.sum(Order.est_commission)).where(
                and_(*base_filters),
                Order.status_stage.not_in(["cancelled", "refunded"]),
            )
        )
    ).scalar() or 0.0
    settled_comm = (
        await db.execute(
            select(func.sum(Order.actual_commission)).where(
                and_(*base_filters),
                Order.status_stage == "settled",
            )
        )
    ).scalar() or 0.0

    return {
        "account_id": account_id,
        "start_date": start_date,
        "end_date": end_date,
        "total_orders": total_orders,
        "total_gmv": round(total_gmv, 2),
        "total_est_commission": round(est_comm, 2),
        "total_settled_commission": round(settled_comm, 2),
    }


@router.post("/relink-products")
async def relink_orders_to_products(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Re-attempt linking unlinked orders to canonical Products and Posts for active account."""
    orders = (
        await db.execute(
            select(Order).where(
                Order.account_id == account_id,
                Order.product_id.is_(None) | Order.matched_post_id.is_(None),
            )
        )
    ).scalars().all()
    linked_products = 0
    linked_posts = 0
    for o in orders:
        if not o.product_id:
            pid, _, _ = await link_order_to_product(
                db,
                raw_name=o.product_name_raw,
                product_id_tiktok=o.product_id_tiktok,
                account_id=account_id,
            )
            if pid:
                o.product_id = pid
                linked_products += 1
        if not o.matched_post_id:
            post_id = await link_order_to_post(db, content_id=o.content_id, account_id=account_id)
            if post_id:
                o.matched_post_id = post_id
                linked_posts += 1
    await db.commit()
    return {"checked": len(orders), "linked_products": linked_products, "linked_posts": linked_posts}


@router.get("/{order_id}/events")
async def get_order_events(
    order_id: str,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Return audit timeline for a specific order ID."""
    order = await _find_order_for_account(db, account_id, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    events = (
        await db.execute(
            select(OrderEvent)
            .where(OrderEvent.account_id == account_id, OrderEvent.order_id == order.order_id)
            .order_by(OrderEvent.created_at.desc())
        )
    ).scalars().all()
    return {
        "order_id": order.order_id,
        "events": [
            {
                "id": e.id,
                "source": e.source,
                "upload_id": e.upload_id,
                "old_stage": e.old_stage,
                "new_stage": e.new_stage,
                "old_actual_commission": e.old_actual_commission,
                "new_actual_commission": e.new_actual_commission,
                "changes_json": e.changes_json,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ],
    }


@router.get("/{order_id}")
async def get_order_detail(
    order_id: str,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Fetch a single order by order_id (or numeric PK) scoped to the active account."""
    order = await _find_order_for_account(db, account_id, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    prod = await db.get(Product, order.product_id) if order.product_id else None
    return _serialize_order(order, prod_name=prod.name if prod else None)


@router.patch("/{order_id}")
async def update_order(
    order_id: str,
    req: UpdateOrderRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Edit an order with audit OrderEvent logging and SalesDaily recalculation."""
    order = await _find_order_for_account(db, account_id, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    old_stage = order.status_stage
    old_actual_comm = order.actual_commission
    old_order_date = order.order_date
    changes: Dict[str, Any] = {}

    if req.status_stage is not None:
        stage = req.status_stage.strip().lower()
        if stage not in VALID_ORDER_STAGES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status_stage '{stage}'. Must be one of: {', '.join(VALID_ORDER_STAGES)}",
            )
        if stage != order.status_stage:
            changes["status_stage"] = [order.status_stage, stage]
            order.status_stage = stage

    if "product_id" in req.model_fields_set:
        if req.product_id is not None:
            prod = (
                await db.execute(
                    select(Product).where(Product.id == req.product_id, Product.account_id == account_id)
                )
            ).scalar_one_or_none()
            if not prod:
                raise HTTPException(status_code=404, detail="Selected product not found")
        if req.product_id != order.product_id:
            changes["product_id"] = [order.product_id, req.product_id]
            order.product_id = req.product_id

    if req.product_name_raw is not None and req.product_name_raw.strip():
        clean_name = req.product_name_raw.strip()[:255]
        if clean_name != order.product_name_raw:
            changes["product_name_raw"] = [order.product_name_raw, clean_name]
            order.product_name_raw = clean_name

    if req.price is not None and float(req.price) != float(order.price or 0.0):
        changes["price"] = [order.price, round(float(req.price), 2)]
        order.price = round(float(req.price), 2)

    if req.quantity is not None and int(req.quantity) != int(order.quantity or 1):
        new_qty = max(1, int(req.quantity))
        changes["quantity"] = [order.quantity, new_qty]
        order.quantity = new_qty

    if req.gmv is not None and float(req.gmv) != float(order.gmv or 0.0):
        changes["gmv"] = [order.gmv, round(float(req.gmv), 2)]
        order.gmv = round(float(req.gmv), 2)

    if req.commission_rate is not None and float(req.commission_rate) != float(order.commission_rate or 0.0):
        changes["commission_rate"] = [order.commission_rate, float(req.commission_rate)]
        order.commission_rate = float(req.commission_rate)

    if "est_commission" in req.model_fields_set:
        new_est = round(float(req.est_commission), 2) if req.est_commission is not None else None
        if new_est != order.est_commission:
            changes["est_commission"] = [order.est_commission, new_est]
            order.est_commission = new_est

    if "actual_commission" in req.model_fields_set:
        new_act = round(float(req.actual_commission), 2) if req.actual_commission is not None else None
        if new_act != order.actual_commission:
            changes["actual_commission"] = [order.actual_commission, new_act]
            order.actual_commission = new_act

    if "order_date" in req.model_fields_set:
        new_od = (req.order_date or "").strip()[:32] or None
        if new_od != order.order_date:
            changes["order_date"] = [order.order_date, new_od]
            order.order_date = new_od

    if "settle_date_est" in req.model_fields_set:
        new_sd = (req.settle_date_est or "").strip()[:32] or None
        if new_sd != order.settle_date_est:
            if order.settle_date_est and new_sd:
                order.settle_date_changes = (order.settle_date_changes or 0) + 1
            changes["settle_date_est"] = [order.settle_date_est, new_sd]
            order.settle_date_est = new_sd

    if "shop_name" in req.model_fields_set:
        new_shop = (req.shop_name or "").strip()[:128] or None
        if new_shop != order.shop_name:
            changes["shop_name"] = [order.shop_name, new_shop]
            order.shop_name = new_shop

    if req.is_shop_ads is not None and bool(req.is_shop_ads) != bool(order.is_shop_ads):
        changes["is_shop_ads"] = [order.is_shop_ads, bool(req.is_shop_ads)]
        order.is_shop_ads = bool(req.is_shop_ads)

    if "order_type" in req.model_fields_set:
        new_ot = (req.order_type or "").strip()[:64] or None
        if new_ot != order.order_type:
            changes["order_type"] = [order.order_type, new_ot]
            order.order_type = new_ot

    if "notes" in req.model_fields_set:
        old_notes = _parse_notes(order.extra_json)
        order.extra_json = _with_notes(order.extra_json, req.notes)
        new_notes = _parse_notes(order.extra_json)
        if new_notes != old_notes:
            changes["notes"] = [old_notes, new_notes]

    if changes:
        db.add(
            OrderEvent(
                account_id=account_id,
                order_id=order.order_id,
                source="manual",
                old_stage=old_stage,
                new_stage=order.status_stage,
                old_actual_commission=old_actual_comm,
                new_actual_commission=order.actual_commission,
                changes_json=json.dumps(changes),
            )
        )

    await db.flush()
    if old_order_date:
        await _recalculate_sales_daily(db, account_id, old_order_date)
    if order.order_date and order.order_date != old_order_date:
        await _recalculate_sales_daily(db, account_id, order.order_date)

    await db.commit()
    await db.refresh(order)
    prod = await db.get(Product, order.product_id) if order.product_id else None
    return _serialize_order(order, prod_name=prod.name if prod else None)


@router.delete("/{order_id}")
async def delete_order(
    order_id: str,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Delete an order, its OrderEvents, and recalculate SalesDaily for its date."""
    order = await _find_order_for_account(db, account_id, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    oid_str = order.order_id
    o_date = order.order_date

    await db.execute(
        delete(OrderEvent).where(OrderEvent.account_id == account_id, OrderEvent.order_id == oid_str)
    )
    await db.delete(order)
    await db.flush()
    if o_date:
        await _recalculate_sales_daily(db, account_id, o_date)
    await db.commit()
    return {"ok": True, "deleted_order_id": oid_str}
