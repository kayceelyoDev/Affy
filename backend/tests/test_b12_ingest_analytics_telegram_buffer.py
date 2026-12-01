import io
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import openpyxl
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Order, OrderEvent, Notification, Post, PostMetricDaily, Product, Upload
from backend.app.services.ai.gateway import AIGateway
from backend.app.services.ai.schemas import ExtractedOrderItem
from backend.app.services.analytics.sources import BufferMetricSource
from backend.app.services.catalog.service import CatalogService
from backend.app.services.ingest.classifier import classify_file
from backend.app.services.ingest.pipeline import IngestPipeline
from backend.app.services.ingest.product_linker import link_order_to_product
from backend.app.services.ingest.spreadsheet import parse_orders_spreadsheet_detailed
from backend.app.services.jobs.handlers import (
    handle_upload_reminder_daily,
    handle_upload_reminder_weekly_xlsx,
)
from backend.app.services.notifications.service import create_notification
from backend.app.services.publisher.buffer import BufferClient


def _build_tiktok_48col_xlsx() -> bytes:
    """Build an authentic 48-column TikTok Shop Affiliate XLSX export."""
    headers = [
        "Order ID",
        "Product ID",
        "Product name",
        "SKU",
        "SKU ID",
        "SKU price",
        "Currency",
        "Price",
        "Items sold",
        "Items refunded",
        "Shop name",
        "Order type",
        "Order settlement status",
        "Attribution type",
        "Content Type",
        "Content ID",
        "Standard",
        "Shop Ads",
        "TikTok bonus",
        "Partner bonus",
        "Est. commission base",
        "Est. standard commission",
        "Est. Shop Ads commission",
        "Est. bonus",
        "Est. affiliate partner bonus",
        "Actual commission base",
        "Standard commission",
        "Shop Ads commission",
        "Bonus",
        "Affiliate partner bonus",
        "Tax withholding",
        "ISR",
        "IVA",
        "Total final earned amount",
        "Order date",
        "Settlement date",
        "Product category",
        "Campaign ID",
        "Commission model",
        "Creator username",
        "Buyer username",
        "Payment status",
        "Shipping status",
        "Return status",
        "Platform",
        "Country",
        "Remarks",
        "Export timestamp",
    ]
    rows = [
        [
            "587177685046232224",
            "1729400001001",
            "Popcorn BASS X8 PRO Dynamic In Ear Monitor &amp; Cable",
            "Black",
            "9988001",
            "₱321.20",
            "PHP",
            "₱321.20",
            1,
            0,
            "Popcorn Audio &amp; Tech",
            "Affiliate order",
            "Settled",
            "Video",
            "Video",
            "7439000012345678901",
            "5%",
            "0%",
            "0%",
            "0%",
            "₱321.20",
            "₱16.06",
            "0",
            "0",
            "0",
            "₱321.20",
            "₱16.06",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "₱16.06",
            "07/11/2026 14:22:10",
            "12/11/2026 09:00:00",
            "Electronics",
            "",
            "Standard",
            "@creator",
            "buyer1",
            "Paid",
            "Delivered",
            "None",
            "TikTok",
            "PH",
            "",
            "14/11/2026",
        ],
        [
            "587170199524443989",
            "1729400002002",
            "ROBOT RT180S Powerbank 10000mAh Fast Charge",
            "White",
            "9988002",
            "₱396.75",
            "PHP",
            "₱396.75",
            10,
            0,
            "ROBOT Official PH",
            "Shop ads order",
            "Pending",
            "Video",
            "Video",
            "7439000098765432100",
            "0%",
            "5%",
            "0%",
            "0%",
            "₱3,967.50",
            "0",
            "₱198.40",
            "0",
            "0",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "08/11/2026 23:41:00",
            "-",
            "Electronics",
            "",
            "Shop Ads",
            "@creator",
            "buyer2",
            "Unpaid",
            "Pending",
            "None",
            "TikTok",
            "PH",
            "",
            "14/11/2026",
        ],
        [
            "587170199524443990",
            "1729400003003",
            "Attack Shark X11 Lightweight Wireless Mouse",
            "White",
            "9988003",
            "₱899.00",
            "PHP",
            "₱899.00",
            1,
            1,
            "Attack Shark PH",
            "Affiliate order",
            "Pending",
            "Video",
            "Video",
            "7439000011111111111",
            "8%",
            "0%",
            "0%",
            "0%",
            "₱899.00",
            "₱71.92",
            "0",
            "0",
            "0",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "-",
            "09/11/2026 10:15:00",
            "-",
            "Electronics",
            "",
            "Standard",
            "@creator",
            "buyer3",
            "Paid",
            "Returned",
            "Refunded",
            "TikTok",
            "PH",
            "",
            "14/11/2026",
        ],
    ]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_tiktok_48col_xlsx_parser_classifier_and_monotonic_reconciliation(db_session: AsyncSession, tmp_path):
    xlsx_bytes = _build_tiktok_48col_xlsx()
    ftype = classify_file("affiliate_orders_20261114.xlsx", xlsx_bytes)
    assert ftype == "spreadsheet_orders"

    items, report = parse_orders_spreadsheet_detailed(xlsx_bytes, "affiliate_orders_20261114.xlsx")
    assert report["schema_mode"] == "tiktok_48col_affiliate"
    assert len(items) == 3

    # Row 1: HTML entity unescape + PHP + settled actual commission + DD/MM/YYYY date
    assert items[0].order_id == "587177685046232224"
    assert items[0].product_name_raw == "Popcorn BASS X8 PRO Dynamic In Ear Monitor & Cable"
    assert items[0].shop_name == "Popcorn Audio & Tech"
    assert items[0].status_stage == "settled"
    assert items[0].actual_commission == 16.06
    assert items[0].order_date == "2026-11-07"
    assert items[0].settlement_date_actual == "2026-11-12"

    # Row 2: Shop ads with qty=10 & commission base PHP 3,967.50
    assert items[1].is_shop_ads is True
    assert items[1].order_type == "Shop ads order"
    assert items[1].quantity == 10
    assert items[1].gmv == 3967.5
    assert items[1].est_commission == 198.4
    assert items[1].actual_commission is None

    # Row 3: Items sold=1, Items refunded=1 -> net qty 0 -> refunded stage
    assert items[2].status_stage == "refunded"

    # Ingest via pipeline and check DB persistence + monotonic guard against screenshot downgrade
    pipeline = IngestPipeline(AIGateway(fake_provider=True), CatalogService(), upload_dir=str(tmp_path / "uploads"))
    up, is_new = await pipeline.ingest_file(db_session, "affiliate_orders_20261114.xlsx", xlsx_bytes, source_channel="web")
    assert is_new is True
    summary = await pipeline.process_batch_uploads(db_session, [up.id])
    assert summary["spreadsheet_orders_ingested"] == 3
    assert summary["ai_api_calls_made"] == 0

    o1 = (await db_session.execute(select(Order).where(Order.order_id == "587177685046232224"))).scalar_one()
    assert o1.source == "xlsx"
    assert o1.source_priority == 3
    assert o1.order_date == "2026-11-07"

    # Attempt lower-priority screenshot downgrade from settled -> unpaid: must preserve settled & actual_commission
    downgrade = ExtractedOrderItem(
        order_id="587177685046232224",
        status_stage="unpaid",
        product_name_raw="Popcorn BASS X8 PRO...",
        price=321.20,
        quantity=1,
        gmv=321.20,
        est_commission=16.06,
        actual_commission=None,
        confidence=0.95,
    )
    outcome = await pipeline._upsert_order(db_session, downgrade, source="vision")
    assert outcome in ("unchanged", "updated")
    await db_session.refresh(o1)
    assert o1.status_stage == "settled"
    assert o1.actual_commission == 16.06
    assert not o1.product_name_raw.endswith("...")


@pytest.mark.asyncio
async def test_product_linker_model_token_conflict_guard(db_session: AsyncSession):
    p_x9 = Product(name="POPCORN BASS X9 PRO - IN EAR MONITOR", folder_path="clips/x9", category="Audio", commission_rate=0.05)
    p_x8 = Product(name="POPCORN BASS X8 PRO DYNAMIC IN EAR MONITOR", folder_path="clips/x8", category="Audio", commission_rate=0.05)
    db_session.add_all([p_x9, p_x8])
    await db_session.commit()

    # Exact model token X8 must match X8, never confuse with X9
    pid, _, _ = await link_order_to_product(db_session, "Popcorn BASS X8 PRO Dynamic...")
    assert pid == p_x8.id

    # If catalog ONLY had X9 and an unseen X8 order arrives, model-token guard must NOT wrongly link X8 -> X9
    await db_session.delete(p_x8)
    await db_session.commit()
    pid_mismatch, _, _ = await link_order_to_product(db_session, "Popcorn BASS X8 PRO Gaming Earphones...")
    assert pid_mismatch is None


@pytest.mark.asyncio
async def test_analytics_overview_null_safety_timeseries_breakdowns_reconciliation(
    client: AsyncClient, db_session: AsyncSession
):
    o1 = Order(
        order_id="587100000000000001",
        status_stage="settled",
        product_name_raw="Sample Gadget A",
        price=500.0,
        quantity=1,
        gmv=500.0,
        commission_rate=0.10,
        est_commission=50.0,
        actual_commission=50.0,
        is_shop_ads=False,
        order_type="Affiliate order",
        shop_name="Alpha Store",
        content_id="7700112233",
        source="xlsx",
        source_priority=3,
        order_date="2026-11-05",
    )
    o2 = Order(
        order_id="587100000000000002",
        status_stage="to_ship",
        product_name_raw="Sample Gadget B",
        price=1000.0,
        quantity=1,
        gmv=1000.0,
        commission_rate=0.05,
        est_commission=50.0,
        actual_commission=None,
        is_shop_ads=True,
        order_type="Shop ads order",
        shop_name="Beta Store",
        content_id="7700112244",
        source="vision",
        source_priority=2,
        order_date="2026-11-06",
    )
    db_session.add_all([o1, o2])
    await db_session.commit()

    ov = (await client.get("/api/analytics/overview")).json()
    assert ov["total_orders"] >= 2
    assert ov["total_views"] == 0
    assert ov["orders_per_1000_views"] is None
    assert ov["commission_per_video"] is None
    assert "freshness" in ov

    ts = (await client.get("/api/analytics/timeseries?days=30")).json()
    dates = [pt["date"] for pt in ts["series"]]
    assert "2026-11-05" in dates
    assert "2026-11-06" in dates
    day_06 = next(pt for pt in ts["series"] if pt["date"] == "2026-11-06")
    assert day_06["shop_ads_gmv"] >= 1000.0

    bd = (await client.get("/api/analytics/breakdowns")).json()
    otypes = {r["order_type"] for r in bd["by_order_type"]}
    assert "Shop ads order" in otypes
    assert "Affiliate order" in otypes
    assert len(bd["by_shop"]) >= 2
    assert len(bd["by_video"]) >= 2

    rc = (await client.get("/api/analytics/reconciliation")).json()
    assert rc["total_orders"] >= 2
    assert rc["unlinked_products_count"] >= 2

    us = (await client.get("/api/analytics/upload-status")).json()
    assert "daily_screenshots_today" in us
    assert "daily_screenshot_due" in us
    assert "weekly_xlsx_due" in us


@pytest.mark.asyncio
async def test_notifications_and_reminder_handlers(client: AsyncClient, db_session: AsyncSession):
    n = await create_notification(
        db_session,
        title="Test Alert",
        message="Daily check",
        level="info",
        category="reminder",
        link="/upload",
        send_telegram=False,
    )
    await db_session.commit()

    res = (await client.get("/api/notifications")).json()
    assert res["unread_count"] >= 1
    assert any(it["title"] == "Test Alert" for it in res["items"])

    mark_res = await client.post(
        f"/api/notifications/{n.id}/read",
        headers={"X-CSRF-Token": "csrf_test_token"},
        cookies={"csrf_token": "csrf_test_token"},
    )
    assert mark_res.status_code == 200

    mark_all = await client.post(
        "/api/notifications/read-all",
        headers={"X-CSRF-Token": "csrf_test_token"},
        cookies={"csrf_token": "csrf_test_token"},
    )
    assert mark_all.status_code == 200

    # Daily 23:55 & Monday 00:00 reminder handlers execute cleanly even without Telegram configured
    res_daily = await handle_upload_reminder_daily("run_daily_test", {"notify_telegram": False})
    assert "reminded" in res_daily
    res_weekly = await handle_upload_reminder_weekly_xlsx("run_weekly_test", {"notify_telegram": False})
    assert "reminded" in res_weekly


@pytest.mark.asyncio
async def test_buffer_no_fake_metrics_when_unconfigured_and_diagnostics():
    src = BufferMetricSource()
    metrics = await src.fetch_metrics(["some_random_post_id"])
    assert metrics == {}

    client = BufferClient(access_token="")
    diag = await client.diagnose()
    assert diag["ok"] is False
    assert "BUFFER_ACCESS_TOKEN" in (diag.get("error") or "")


@pytest.mark.asyncio
async def test_daily_planner_rotates_zero_sales_and_avoids_repeating_yesterday(db_session: AsyncSession):
    from backend.app.models.models import Clip, Plan, PlanSlot, Scorecard
    from backend.app.services.planner.service import DailyPlannerService

    # Seed 6 "already winning" products posted YESTERDAY + 2 products with 0 sales never posted
    winning_prods = []
    for i in range(6):
        p = Product(name=f"Winner Product {i+1}", folder_path=f"win_{i}", category="Tech", active=True)
        db_session.add(p)
        await db_session.flush()
        for c in range(4):
            db_session.add(Clip(product_id=p.id, file_path=f"win_{i}/c_{c}.mp4", filename=f"c_{c}.mp4", status="usable"))
        db_session.add(Scorecard(period="weekly", product_id=p.id, score=30.0 - i, tier="SCALE"))
        winning_prods.append(p)

    zero_sales_prods = []
    for j in range(2):
        pz = Product(name=f"Zero Sales Discovery {j+1}", folder_path=f"zero_{j}", category="Audio", active=True)
        db_session.add(pz)
        await db_session.flush()
        for c in range(4):
            db_session.add(Clip(product_id=pz.id, file_path=f"zero_{j}/c_{c}.mp4", filename=f"c_{c}.mp4", status="usable"))
        zero_sales_prods.append(pz)

    # Record yesterday's plan featuring all 6 winners
    y_plan = Plan(date="2026-11-13", status="approved")
    db_session.add(y_plan)
    await db_session.flush()
    for idx, wp in enumerate(winning_prods):
        db_session.add(
            PlanSlot(
                plan_id=y_plan.id,
                slot_index=idx,
                scheduled_time="09:00",
                product_id=wp.id,
                hook_style="Classic Hook",
                status="published",
            )
        )
    # Give Winner Product 1 strong sales orders yesterday
    db_session.add(
        Order(
            order_id="587999000000000001",
            status_stage="settled",
            product_id=winning_prods[0].id,
            product_name_raw=winning_prods[0].name,
            price=400.0,
            quantity=3,
            gmv=1200.0,
            est_commission=60.0,
            order_date="2026-11-13",
            source="xlsx",
            source_priority=3,
        )
    )
    await db_session.commit()

    planner = DailyPlannerService()
    res = await planner.generate_daily_plan(
        db_session,
        date_str="2026-11-14",
        slots_per_day=6,
        discovery_slots=2,
        avoid_consecutive_days=True,
        auto_approve=True,
    )
    assert res["slots_count"] == 6
    assert res["status"] == "approved"
    chosen_ids = [s["product_id"] for s in res["slots"]]
    # Both zero-sales products must be rotated in even though 6 winning products exist!
    for pz in zero_sales_prods:
        assert pz.id in chosen_ids
    # Yesterday's top-selling Winner 1 is also still represented via yesterday's trend boost
    assert winning_prods[0].id in chosen_ids


@pytest.mark.asyncio
async def test_worker_render_batch_review_notification_and_buffer_detailed_upload(
    db_session: AsyncSession, tmp_path
):
    from backend.app.models.models import Plan, PlanSlot, RenderJob
    from backend.app.services.notifications.service import notify_plan_render_batch_complete
    from backend.app.services.publisher.media_host import MockMediaHostProvider
    from backend.app.services.publisher.service import PublisherService

    prod = Product(name="Review Alert Earbuds", folder_path="earbuds_rev", category="Audio", active=True)
    db_session.add(prod)
    await db_session.flush()

    plan = Plan(date="2026-11-14", status="approved")
    db_session.add(plan)
    await db_session.flush()

    slot = PlanSlot(
        plan_id=plan.id,
        slot_index=0,
        scheduled_time="09:00",
        product_id=prod.id,
        style_id="classic_hook",
        hook_style="Curiosity Gap",
        hook_text="Sulit gaming audio!",
        status="rendered",
    )
    db_session.add(slot)
    await db_session.flush()

    dummy_mp4 = tmp_path / "rendered_out.mp4"
    dummy_mp4.write_bytes(b"\x00\x00\x00\x20ftypmp42")

    job = RenderJob(
        plan_slot_id=slot.id,
        product_id=prod.id,
        style_id="classic_hook",
        title=prod.name,
        subtitle="Sulit gaming audio!",
        status="completed",
        duration=12.4,
        output_path=str(dummy_mp4),
    )
    db_session.add(job)
    await db_session.commit()
    slot.render_id = job.id
    await db_session.commit()

    with patch("backend.app.services.notifications.service.send_telegram_message", new=AsyncMock(return_value={"ok": True})):
        sent_first = await notify_plan_render_batch_complete(db_session, slot)
        sent_second = await notify_plan_render_batch_complete(db_session, slot)
    assert sent_first is True
    assert sent_second is False

    notifs = (
        await db_session.execute(select(Notification).where(Notification.title == "Videos Ready for Review (2026-11-14)"))
    ).scalars().all()
    assert len(notifs) == 1
    assert notifs[0].link == "/videos"

    pub = PublisherService(
        buffer_client=BufferClient(mock_mode=True),
        media_host=MockMediaHostProvider(),
    )
    pub_res = await pub.publish_ready_slots_detailed(db_session, mode="queue", limit=6)
    assert pub_res["published_count"] == 1
    assert pub_res["errors"] == []
    assert pub_res["published"][0]["mode"] == "queue"
    assert pub_res["published"][0]["product_name"] == "Review Alert Earbuds"


@pytest.mark.asyncio
async def test_runs_list_and_manual_reminder_checkin(client: AsyncClient, db_session: AsyncSession):
    from backend.app.models.models import Run, Upload

    # Seed a completed upload today + a Run row and verify GET /api/runs returns 200 (no MissingGreenlet)
    up = Upload(
        filename="today_orders.png",
        file_type="image_orders",
        storage_path="/tmp/today_orders.png",
        source_channel="web",
        file_hash="hash_manual_reminder_checkin_1",
        status="completed",
    )
    db_session.add(up)
    await db_session.commit()

    # Manual trigger sends check-in even if today's upload exists
    res_manual = await handle_upload_reminder_daily(
        "run_daily_manual_test",
        {"notify_telegram": False, "_manual_trigger": True},
    )
    assert res_manual["reminded"] is True
    assert res_manual["uploads_today"] >= 1

    # Automated trigger skips reminder when upload already exists today
    res_auto = await handle_upload_reminder_daily(
        "run_daily_auto_test",
        {"notify_telegram": False, "_manual_trigger": False},
    )
    assert res_auto["reminded"] is False

    # Verify /api/runs list works when runs exist in DB
    from backend.app.core.security import create_session_token
    from backend.app.models.models import User

    user = User(username="runs_tester", password_hash="x")
    db_session.add(user)
    run_row = Run(id="run-list-check-1", job_name="upload_reminder_daily", trigger_type="manual", status="completed")
    db_session.add(run_row)
    await db_session.commit()

    token = create_session_token("runs_tester")
    runs_res = await client.get("/api/runs?limit=50", cookies={"session_token": token})
    assert runs_res.status_code == 200
    assert any(r["id"] == "run-list-check-1" for r in runs_res.json())
