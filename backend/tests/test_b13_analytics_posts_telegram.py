from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import create_session_token
from backend.app.models.models import (
    Notification,
    Order,
    Post,
    PostMetricDaily,
    Product,
    RenderJob,
    Setting,
    User,
)
from backend.app.services.analytics.attribution import generate_caption_fingerprint
from backend.app.services.jobs.handlers import handle_metrics_sync
from backend.app.services.publisher.buffer import parse_buffer_metrics_list
from backend.app.services.vault import vault_service
from bot.client import TelegramClient
from bot.handlers import BotHandler


def test_parse_buffer_metrics_list_live_field_names():
    sample = [
        {"name": "Reactions", "value": 7},
        {"name": "Comments", "value": 2},
        {"name": "Eng. Rate", "value": 2.11},
        {"name": "Video Views", "value": 332},
        {"name": "Shares", "value": 3},
        {"name": "Reach", "value": 12},
        {"name": "Watch Time (min)", "value": 4.95},
        {"name": "Avg. Watch Time (sec)", "value": 3.72},
    ]
    parsed = parse_buffer_metrics_list(sample)
    assert parsed["views"] == 332
    assert parsed["likes"] == 7
    assert parsed["comments"] == 2
    assert parsed["shares"] == 3
    assert parsed["reach"] == 12
    assert parsed["engagement_rate"] == 2.11
    assert parsed["watch_time_min"] == 4.95
    assert parsed["avg_watch_time_sec"] == 3.72


@pytest.mark.asyncio
async def test_analytics_dedup_and_per_post_leaderboard(client: AsyncClient, db_session: AsyncSession):
    prod = Product(
        name="ROBOT 10000MAH POWERBANK",
        category="Tech",
        folder_path="robot_10k",
        commission_rate=0.10,
        margin_rate=0.30,
        active=True,
    )
    db_session.add(prod)
    await db_session.flush()

    now_utc = datetime.utcnow()
    rj = RenderJob(
        account_id=1,
        product_id=prod.id,
        style_id="punchy_zoom",
        title=prod.name,
        subtitle="Sulit backup power",
        status="completed",
        duration=12.5,
        output_path="/app/data/renders/2026-11-21/video_1.mp4",
    )
    db_session.add(rj)
    await db_session.flush()

    # Recent post (within 7 days) with 3 cumulative snapshots -> latest is 332 (must NOT sum to 100+250+332)
    p1 = Post(
        account_id=1,
        product_id=prod.id,
        render_id=rj.id,
        buffer_post_id="buf_recent_1",
        tiktok_item_id="7710825333523615028",
        external_link="https://www.tiktok.com/@demo_creator/video/7710825333523615028",
        caption="Sawa ka na bang maubusan ng battery sa labas? #powerbank",
        caption_fingerprint=generate_caption_fingerprint("Sawa ka na bang maubusan ng battery sa labas?"),
        hook_style="Problem-Solution",
        style_id="punchy_zoom",
        media_url="https://res.cloudinary.com/demo-cloud/video/upload/v1700000000/demo_video_1.mp4",
        status="published",
        posted_at=now_utc - timedelta(days=2),
        metrics_updated_at=now_utc,
    )
    # Older post in previous 7-day period (10 days ago)
    p2 = Post(
        account_id=1,
        product_id=prod.id,
        buffer_post_id="buf_prev_2",
        caption="Old post in previous 7-day window",
        hook_style="Classic Hook",
        style_id="classic_hook",
        media_url="/api/renders/99/video",
        status="published",
        posted_at=now_utc - timedelta(days=10),
    )
    db_session.add_all([p1, p2])
    await db_session.flush()

    today_manila = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
    d_minus_2 = (today_manila - timedelta(days=2)).isoformat()
    d_minus_1 = (today_manila - timedelta(days=1)).isoformat()
    d_today = today_manila.isoformat()
    d_prev = (today_manila - timedelta(days=9)).isoformat()

    db_session.add_all([
        PostMetricDaily(
            account_id=1,
            post_id=p1.id,
            date=d_minus_2,
            views=100,
            likes=2,
            comments=0,
            shares=0,
            engagement_rate=2.0,
            watch_time_min=1.2,
            avg_watch_time_sec=2.5,
        ),
        PostMetricDaily(
            account_id=1,
            post_id=p1.id,
            date=d_minus_1,
            views=250,
            likes=5,
            comments=0,
            shares=0,
            engagement_rate=2.0,
            watch_time_min=3.0,
            avg_watch_time_sec=3.1,
        ),
        PostMetricDaily(
            account_id=1,
            post_id=p1.id,
            date=d_today,
            views=332,
            likes=7,
            comments=1,
            shares=2,
            engagement_rate=3.01,
            watch_time_min=4.95,
            avg_watch_time_sec=3.72,
        ),
        PostMetricDaily(
            account_id=1,
            post_id=p2.id,
            date=d_prev,
            views=500,
            likes=10,
            comments=2,
            shares=1,
            engagement_rate=2.6,
            watch_time_min=7.5,
            avg_watch_time_sec=4.0,
        ),
    ])

    ord_attr = Order(
        account_id=1,
        order_id="587100000000099901",
        status_stage="settled",
        product_id=prod.id,
        product_name_raw=prod.name,
        price=399.0,
        quantity=1,
        gmv=399.0,
        est_commission=39.9,
        actual_commission=39.9,
        order_date=d_today,
        content_id="7710825333523615028",
        matched_post_id=p1.id,
        source="xlsx",
        source_priority=3,
    )
    db_session.add(ord_attr)
    await db_session.commit()

    # 1. Overview (all time) must deduplicate: 332 + 500 = 832 (NOT 100+250+332+500 = 1182)
    ov_all = (await client.get("/api/analytics/overview")).json()
    assert ov_all["total_views"] == 832
    assert ov_all["total_reactions"] == 17
    assert ov_all["total_comments"] == 3
    assert ov_all["total_shares"] == 3

    # 2. Overview (7d) only includes p1
    ov_7d = (await client.get("/api/analytics/overview?range=7d")).json()
    assert ov_7d["total_views"] == 332
    assert ov_7d["total_videos"] == 1
    assert ov_7d["total_reactions"] == 7

    # 3. Styles endpoint deduplicates views per post
    styles_res = (await client.get("/api/analytics/styles")).json()["styles"]
    ps_style = next(s for s in styles_res if s["hook_style"] == "Problem-Solution")
    assert ps_style["total_views"] == 332
    assert ps_style["total_reactions"] == 7

    # 4. Accounts compare endpoint deduplicates views
    db_session.add(User(username="admin", password_hash="x"))
    await db_session.commit()
    token = create_session_token("admin")
    cmp_res = (
        await client.get("/api/accounts/overview-compare", cookies={"session_token": token})
    ).json()["accounts"]
    acc1 = next(a for a in cmp_res if a["id"] == 1)
    assert acc1["total_views"] == 832

    # 5. Per-post performance endpoint (7d current)
    posts_res = (await client.get("/api/analytics/posts?range=7d&period=current")).json()
    assert posts_res["total_posts"] == 1
    item = posts_res["posts"][0]
    assert item["id"] == p1.id
    assert item["rank"] == 1
    assert item["views"] == 332
    assert item["reactions"] == 7
    assert item["comments"] == 1
    assert item["shares"] == 2
    assert item["eng_rate"] == 3.01
    assert item["avg_watch_time_sec"] == 3.72
    assert item["watch_time_min"] == 4.95
    assert item["orders_count"] == 1
    assert item["gmv"] == 399.0
    assert item["playable_url"] == p1.media_url
    assert item["fallback_video_url"] == f"/api/renders/{rj.id}/video"
    assert "so_1,w_320,h_480,c_fill,q_auto,f_jpg" in (item["poster_url"] or "")
    assert item["poster_url"].endswith(".jpg")
    assert len(item["daily_history"]) == 3
    assert posts_res["summary"]["views_delta_pct"] == round(((332 - 500) / 500) * 100.0, 1)

    # 6. Previous period returns p2
    prev_res = (await client.get("/api/analytics/posts?range=7d&period=previous")).json()
    assert prev_res["total_posts"] == 1
    assert prev_res["posts"][0]["id"] == p2.id
    assert prev_res["posts"][0]["views"] == 500

    # 7. Search filter
    empty_search = (await client.get("/api/analytics/posts?range=7d&search=nonexistentxyz")).json()
    assert empty_search["total_posts"] == 0


@pytest.mark.asyncio
async def test_telegram_send_endpoint_and_bot_analytics_toggles(client: AsyncClient, db_session: AsyncSession):
    prod = Product(name="Maono Mic DGM20S", category="Audio", folder_path="maono", active=True)
    db_session.add(prod)
    await db_session.flush()

    post = Post(
        account_id=1,
        product_id=prod.id,
        buffer_post_id="buf_tg_1",
        caption="Crystal clear mic test!",
        hook_style="Classic Hook",
        status="published",
        posted_at=datetime.utcnow() - timedelta(days=1),
    )
    db_session.add(post)
    await db_session.flush()

    today_str = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d")
    db_session.add(
        PostMetricDaily(
            account_id=1,
            post_id=post.id,
            date=today_str,
            views=610,
            likes=14,
            comments=2,
            shares=1,
            engagement_rate=2.79,
            watch_time_min=9.5,
            avg_watch_time_sec=4.1,
        )
    )
    await db_session.commit()

    # 1. Manual POST /api/analytics/telegram/send
    with patch(
        "backend.app.api.analytics.send_telegram_message",
        new=AsyncMock(return_value={"ok": True, "sent": 1, "targets": ["12345"]}),
    ) as mock_send:
        resp = await client.post(
            "/api/analytics/telegram/send",
            json={"range": "7d", "mode": "overview"},
            headers={"X-CSRF-Token": "csrf-test-token"},
            cookies={"csrf_token": "csrf-test-token"},
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        mock_send.assert_awaited_once()
        sent_html = mock_send.await_args.args[1]
        assert "610" in sent_html
        assert "Maono Mic DGM20S" in sent_html

    # 2. Bot commands: /analytics, /views, natural language, inline callback
    tg_client = TelegramClient(mock_mode=True)
    bot = BotHandler(telegram_client=tg_client, allowed_chat_ids={777})

    await bot.handle_update({"update_id": 1, "message": {"chat": {"id": 777}, "text": "/analytics 7d"}}, db_session)
    msg1 = tg_client.sent_messages[-1]
    assert "Creator Analytics Pulse" in msg1["text"]
    assert "610" in msg1["text"]
    assert "reply_markup" in msg1

    await bot.handle_update({"update_id": 2, "message": {"chat": {"id": 777}, "text": "/views 7d"}}, db_session)
    msg2 = tg_client.sent_messages[-1]
    assert "Top Video Performance" in msg2["text"]
    assert "Maono Mic DGM20S" in msg2["text"]

    await bot.handle_update(
        {"update_id": 3, "message": {"chat": {"id": 777}, "text": "how are my video views for the past 7 days?"}},
        db_session,
    )
    msg3 = tg_client.sent_messages[-1]
    assert "610" in msg3["text"]

    await bot.handle_update(
        {
            "update_id": 4,
            "callback_query": {
                "id": "cb_analytics_1",
                "message": {"chat": {"id": 777}},
                "data": "analytics:report:30d",
            },
        },
        db_session,
    )
    assert "Last 30 Days" in tg_client.sent_messages[-1]["text"]

    # 3. Disable TELEGRAM_ANALYTICS_COMMANDS_ENABLED via API and verify bot refuses cleanly
    db_session.add(User(username="admin", password_hash="x"))
    await db_session.commit()
    token = create_session_token("admin")
    put_resp = await client.put(
        "/api/settings/TELEGRAM_ANALYTICS_COMMANDS_ENABLED",
        json={"value": "false", "is_secret": False},
        headers={"X-CSRF-Token": "csrf-test-token"},
        cookies={"csrf_token": "csrf-test-token", "session_token": token},
    )
    assert put_resp.status_code == 200

    await bot.handle_update({"update_id": 5, "message": {"chat": {"id": 777}, "text": "/analytics"}}, db_session)
    assert "disabled" in tg_client.sent_messages[-1]["text"].lower()

    await bot.handle_update(
        {"update_id": 6, "message": {"chat": {"id": 777}, "text": "show me my video views"}},
        db_session,
    )
    assert "disabled" in tg_client.sent_messages[-1]["text"].lower()


@pytest.mark.asyncio
async def test_metrics_sync_persists_enriched_fields_and_auto_telegram_toggle(db_session: AsyncSession):
    await vault_service.set_secret(db_session, "BUFFER_ACCESS_TOKEN", "fake_buf_token", account_id=1)
    prod = Product(name="Sync Test Speaker", category="Audio", folder_path="sync_spk", active=True)
    db_session.add(prod)
    await db_session.flush()

    post = Post(
        account_id=1,
        product_id=prod.id,
        buffer_post_id="buf_sync_enrich_1",
        caption="Speaker demo",
        status="scheduled",
    )
    db_session.add(post)
    await db_session.commit()

    recent_sent_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat().replace("+00:00", "Z")
    mocked_metrics = {
        "buf_sync_enrich_1": {
            "views": 412,
            "likes": 9,
            "comments": 1,
            "shares": 2,
            "reach": 15,
            "engagement_rate": 2.91,
            "watch_time_min": 6.4,
            "avg_watch_time_sec": 3.85,
            "external_link": "https://www.tiktok.com/@demo_creator/video/7710999888777666555",
            "sent_at": recent_sent_at,
            "buffer_status": "sent",
            "source": "buffer",
        }
    }

    # Case A: TELEGRAM_ANALYTICS_AUTO_UPDATE unset/false -> NO Telegram digest sent
    with patch(
        "backend.app.services.analytics.sources.BufferMetricSource.fetch_metrics",
        new=AsyncMock(return_value=mocked_metrics),
    ), patch(
        "backend.app.services.notifications.service.send_telegram_message",
        new=AsyncMock(return_value={"ok": True, "sent": 1, "targets": ["111"]}),
    ) as mock_tg:
        res = await handle_metrics_sync("run_sync_no_tg", {"lookback_days": 14})
        assert res["updated"] == 1
        assert mock_tg.await_count == 0

    await db_session.refresh(post)
    assert post.status == "published"
    assert post.tiktok_item_id == "7710999888777666555"
    assert post.tiktok_video_id == "7710999888777666555"
    assert post.external_link == "https://www.tiktok.com/@demo_creator/video/7710999888777666555"
    assert post.posted_at is not None

    m_row = (
        await db_session.execute(select(PostMetricDaily).where(PostMetricDaily.post_id == post.id))
    ).scalar_one()
    assert m_row.views == 412
    assert m_row.likes == 9
    assert m_row.engagement_rate == 2.91
    assert m_row.watch_time_min == 6.4
    assert m_row.avg_watch_time_sec == 3.85

    # Case B: Enable TELEGRAM_ANALYTICS_AUTO_UPDATE=true -> Digest dispatched automatically
    db_session.add(Setting(key="TELEGRAM_ANALYTICS_AUTO_UPDATE", value="true"))
    await db_session.commit()

    with patch(
        "backend.app.services.analytics.sources.BufferMetricSource.fetch_metrics",
        new=AsyncMock(return_value=mocked_metrics),
    ), patch(
        "backend.app.services.notifications.service.send_telegram_message",
        new=AsyncMock(return_value={"ok": True, "sent": 1, "targets": ["111"]}),
    ) as mock_tg_on:
        res2 = await handle_metrics_sync("run_sync_with_tg", {"lookback_days": 14})
        assert res2["updated"] == 1
        mock_tg_on.assert_awaited_once()
        digest_html = mock_tg_on.await_args.args[1]
        assert "Sync Test Speaker" in digest_html
        assert "412" in digest_html
