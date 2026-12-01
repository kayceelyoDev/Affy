from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Order, PointEvent, Post, PostMetricDaily, Product
from backend.app.services.analytics.points import (
    decay_weight,
    evaluate_post_points,
    get_product_points_leaderboard,
    select_hook_thompson,
)
from backend.app.services.captions.service import HookLearningEngine
from backend.app.services.ingest.product_linker import backfill_order_post_links
from bot.client import TelegramClient
from bot.handlers import BotHandler

MANILA_TZ = ZoneInfo("Asia/Manila")


def _manila_date(days_ago: int = 0) -> str:
    return (datetime.now(MANILA_TZ) - timedelta(days=days_ago)).strftime("%Y-%m-%d")


@pytest.mark.asyncio
async def test_points_grading_idempotency_and_decay_math(db_session: AsyncSession):
    # Exact decay math check: 14-day half-life
    assert decay_weight("2026-11-10", "2026-11-10", 14.0) == pytest.approx(1.0)
    assert decay_weight("2026-11-01", "2026-11-15", 14.0) == pytest.approx(0.5)
    assert decay_weight("2026-10-18", "2026-11-15", 14.0) == pytest.approx(0.25)

    p_win = Product(name="Star Mic", category="Audio", folder_path="star_mic", active=True)
    p_mid = Product(name="Mid Stand", category="Tech", folder_path="mid_stand", active=True)
    p_low = Product(name="Cold Cable", category="Tech", folder_path="cold_cable", active=True)
    db_session.add_all([p_win, p_mid, p_low])
    await db_session.flush()

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)

    # Create 3 matured posts (>= 48h old) to establish median baseline = 200 views, 2.0% eng, 3.0s watch
    # Plus 1 immature post (< 48h old) which MUST NOT get 48h points yet.
    post_win = Post(
        account_id=1,
        product_id=p_win.id,
        hook_style="Curiosity Gap",
        style_id="punchy_zoom",
        status="published",
        posted_at=now_utc - timedelta(days=5),
    )
    post_mid = Post(
        account_id=1,
        product_id=p_mid.id,
        hook_style="Classic Hook",
        style_id="classic_hook",
        status="published",
        posted_at=now_utc - timedelta(days=4),
    )
    post_low = Post(
        account_id=1,
        product_id=p_low.id,
        hook_style="Direct Demo",
        style_id="clean_showcase",
        status="published",
        posted_at=now_utc - timedelta(days=3),
    )
    post_fresh = Post(
        account_id=1,
        product_id=p_low.id,
        hook_style="Problem-Solution",
        style_id="promo_pop",
        status="published",
        posted_at=now_utc - timedelta(hours=12),
    )
    db_session.add_all([post_win, post_mid, post_low, post_fresh])
    await db_session.flush()

    d_today = _manila_date(0)
    db_session.add_all([
        # Winner: 600 views (>= 2x 200 -> +3), 3.0% eng (>= 2.0% -> +1), 4.5s watch (>= 3.0 -> +1)
        PostMetricDaily(
            account_id=1, post_id=post_win.id, date=d_today,
            views=600, likes=15, comments=2, shares=1,
            engagement_rate=3.0, avg_watch_time_sec=4.5,
        ),
        # Mid: 200 views (1.0x median -> +1), 2.0% eng (>= 2.0% -> +1), 3.0s watch (>= 3.0 -> +1)
        PostMetricDaily(
            account_id=1, post_id=post_mid.id, date=d_today,
            views=200, likes=4, comments=0, shares=0,
            engagement_rate=2.0, avg_watch_time_sec=3.0,
        ),
        # Low: 40 views (< 0.5x 200) and 0 reactions -> -1
        PostMetricDaily(
            account_id=1, post_id=post_low.id, date=d_today,
            views=40, likes=0, comments=0, shares=0,
            engagement_rate=0.0, avg_watch_time_sec=1.1,
        ),
        # Immature (< 48h): must not get 48h points even with 1000 views
        PostMetricDaily(
            account_id=1, post_id=post_fresh.id, date=d_today,
            views=1000, likes=50, comments=5, shares=5,
            engagement_rate=6.0, avg_watch_time_sec=6.0,
        ),
    ])

    # Add 1 exact-attributed order (+3) with ₱25 commission (+2) and 1 inferred order (+1.5) to post_win
    db_session.add_all([
        Order(
            account_id=1, order_id="5870001", status_stage="settled",
            product_id=p_win.id, product_name_raw=p_win.name,
            gmv=300.0, est_commission=25.0, actual_commission=25.0,
            matched_post_id=post_win.id, attribution_method="exact",
            order_date=_manila_date(4), source="xlsx", source_priority=3,
        ),
        Order(
            account_id=1, order_id="5870002", status_stage="delivered",
            product_id=p_win.id, product_name_raw=p_win.name,
            gmv=200.0, est_commission=10.0, actual_commission=None,
            matched_post_id=post_win.id, attribution_method="inferred",
            order_date=_manila_date(3), source="screenshot", source_priority=1,
        ),
    ])
    await db_session.commit()

    eval1 = await evaluate_post_points(db_session, account_id=1, as_of_date=d_today)
    assert eval1["matured_posts"] == 3
    assert eval1["baselines"]["median_views"] == pytest.approx(200.0)

    ev_count_1 = (await db_session.execute(select(func.count(PointEvent.id)))).scalar()
    # Immature post should have zero point events
    fresh_events = (
        await db_session.execute(select(func.count(PointEvent.id)).where(PointEvent.post_id == post_fresh.id))
    ).scalar()
    assert fresh_events == 0

    # Run a second time: strict idempotency -> exact same event count and totals
    eval2 = await evaluate_post_points(db_session, account_id=1, as_of_date=d_today)
    ev_count_2 = (await db_session.execute(select(func.count(PointEvent.id)))).scalar()
    assert ev_count_2 == ev_count_1
    assert eval2["events_upserted"] == 0

    board = await get_product_points_leaderboard(db_session, account_id=1, as_of_date=d_today)
    by_id = {r["product_id"]: r for r in board["products"]}

    # p_win raw points: +3 views +1 eng +1 watch +3 exact +1.5 inferred +2 commission = +11.5 (5d decayed -> WINNER)
    assert by_id[p_win.id]["raw_points"] == pytest.approx(11.5)
    assert by_id[p_win.id]["tier"] == "WINNER"
    assert by_id[p_mid.id]["raw_points"] == pytest.approx(3.0)
    assert by_id[p_low.id]["raw_points"] == pytest.approx(-1.0)


@pytest.mark.asyncio
async def test_cooldown_trigger_and_hook_dedupe_and_api_endpoints(
    client: AsyncClient, db_session: AsyncSession
):
    prod_cold = Product(name="Cold Gadget", category="Tech", folder_path="cold_g", active=True)
    prod_hot = Product(name="Hot Audio", category="Audio", folder_path="hot_a", active=True)
    db_session.add_all([prod_cold, prod_hot])
    await db_session.flush()

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    # 3 baseline posts for prod_hot so median views is 500
    for i in range(3):
        p = Post(
            account_id=1, product_id=prod_hot.id, hook_style="Curiosity Gap",
            status="published", posted_at=now_utc - timedelta(days=4 + i),
        )
        db_session.add(p)
        await db_session.flush()
        # Add TWO snapshots for the first post to prove HookLearningEngine deduplicates views
        if i == 0:
            db_session.add(PostMetricDaily(
                account_id=1, post_id=p.id, date=_manila_date(4),
                views=200, likes=5, comments=0, shares=0, engagement_rate=2.5,
            ))
        db_session.add(PostMetricDaily(
            account_id=1, post_id=p.id, date=_manila_date(1),
            views=500, likes=12, comments=1, shares=1, engagement_rate=2.8, avg_watch_time_sec=4.0,
        ))
        if i == 0:
            # Attach 2 orders to the same post to confirm views aren't multiplied by orders!
            for ok in range(2):
                db_session.add(Order(
                    account_id=1, order_id=f"587880{ok}", status_stage="settled",
                    product_id=prod_hot.id, product_name_raw=prod_hot.name,
                    gmv=250.0, est_commission=25.0, actual_commission=25.0,
                    matched_post_id=p.id, attribution_method="exact",
                    order_date=_manila_date(2), source="xlsx", source_priority=3,
                ))

    # 3 failing matured posts for prod_cold (< 0.5x 500 = 250, 0 engagement -> -1 pt each = -3 pts <= -2)
    for j in range(3):
        pc = Post(
            account_id=1, product_id=prod_cold.id, hook_style="Classic Hook",
            status="published", posted_at=now_utc - timedelta(days=3 + j),
        )
        db_session.add(pc)
        await db_session.flush()
        db_session.add(PostMetricDaily(
            account_id=1, post_id=pc.id, date=_manila_date(1),
            views=50, likes=0, comments=0, shares=0, engagement_rate=0.0,
        ))

    # Add one unlinked order matching prod_hot within 7d to test backfill_order_post_links inferred tier
    unlinked_ord = Order(
        account_id=1, order_id="5878899", status_stage="delivered",
        product_id=prod_hot.id, product_name_raw=prod_hot.name,
        gmv=199.0, est_commission=19.9, order_date=_manila_date(2),
        source="screenshot", source_priority=1,
    )
    db_session.add(unlinked_ord)
    await db_session.commit()

    # Check HookLearningEngine view dedupe (3 posts * 500 = 1500 views, NOT 200+500*2 + 1000)
    hook_perf = await HookLearningEngine.get_hook_performance(db_session, product_id=prod_hot.id, account_id=1)
    cg_row = next(r for r in hook_perf if r["hook_style"] == "Curiosity Gap")
    assert cg_row["total_posts"] == 3
    assert cg_row["total_views"] == 1500
    assert cg_row["total_orders"] == 2

    # POST /api/analytics/points/evaluate triggers backfill + points grading
    eval_resp = await client.post(
        "/api/analytics/points/evaluate",
        headers={"X-CSRF-Token": "csrf-test-token"},
        cookies={"csrf_token": "csrf-test-token"},
    )
    assert eval_resp.status_code == 200
    eval_json = eval_resp.json()
    assert eval_json["attribution"]["reconciled_posts"] >= 1
    by_id = {r["product_id"]: r for r in eval_json["leaderboard"]["products"]}
    assert by_id[prod_hot.id]["tier"] == "WINNER"
    assert by_id[prod_cold.id]["in_cooldown"] is True
    assert by_id[prod_cold.id]["cooldown_remaining_days"] >= 1

    # GET /api/analytics/points returns matching leaderboard
    get_resp = await client.get("/api/analytics/points")
    assert get_resp.status_code == 200
    assert len(get_resp.json()["products"]) == 2

    # Hook Thompson selector avoids repeating used_hooks_today
    hooks_board = get_resp.json()["hooks"]
    picked_hook, hook_reason = select_hook_thompson(
        hook_stats=hooks_board,
        available_hooks=["Classic Hook", "Curiosity Gap"],
        used_hooks_today=["Classic Hook"],
        date_str="2026-11-24",
        slot_index=1,
        product_id=prod_hot.id,
    )
    assert picked_hook == "Curiosity Gap"
    assert hook_reason

    # Telegram /points command renders leaderboard cleanly
    tg_client = TelegramClient(mock_mode=True)
    bot = BotHandler(telegram_client=tg_client, allowed_chat_ids={999})
    await bot.handle_update({"update_id": 10, "message": {"chat": {"id": 999}, "text": "/points"}}, db_session)
    msg = tg_client.sent_messages[-1]["text"]
    assert "Product Points Leaderboard" in msg
    assert "Hot Audio" in msg
    assert "Cold Gadget" in msg
