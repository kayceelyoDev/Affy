import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import create_session_token
from backend.app.models.models import (
    Account,
    Order,
    Post,
    PostMetricDaily,
    Product,
    RenderJob,
    User,
)
from backend.app.services.account_config import set_setting
from backend.app.services.analytics.metrics_queries import resolve_date_range
from backend.app.services.jobs.handlers import (
    BUILTIN_JOB_HANDLERS,
    handle_metrics_sync,
    handle_zernio_live_metrics_sync,
)
from backend.app.services.publisher.zernio import ZernioClient
from backend.app.services.scheduler import DEFAULT_SCHEDULES
from backend.app.services.vault import vault_service


@pytest.mark.asyncio
async def test_zernio_fetch_post_analytics_platform_tiktok_fallback_and_ms_norm():
    seen_queries: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen_queries.append({"path": request.url.path, "params": params})
        # Bulk endpoints return empty so single-post fallback runs
        if "postId" not in params:
            return httpx.Response(200, json={"data": []})
        pid = params["postId"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "postId": pid,
                        "platformPostId": "7799001122334455667",
                        "platformPostUrl": "https://www.tiktok.com/@demo/video/7799001122334455667",
                        "metrics": {
                            "views": 1840,
                            "likes": 95,
                            "comments": 11,
                            "shares": 6,
                            "saves": 14,
                            "reach": 1620,
                            "engagementRate": 6.85,
                            "avgWatchTime": 5420,  # ms -> should convert to 5.42 sec
                            "watchTimeMinutes": 166.2,
                        },
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    orig_async_client = httpx.AsyncClient

    def patched_async_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_async_client(*args, **kwargs)

    client = ZernioClient(api_key="zer_live_key", mock_mode=False)
    with patch("backend.app.services.publisher.zernio.httpx.AsyncClient", side_effect=patched_async_client):
        result = await client.fetch_post_analytics(["zer_post_99"])

    # Every query passed platform=tiktok
    assert len(seen_queries) >= 2
    assert all(q["params"].get("platform") == "tiktok" for q in seen_queries)
    assert any(q["params"].get("postId") == "zer_post_99" for q in seen_queries)

    # Indexed by both postId and platformPostId
    assert "zer_post_99" in result
    assert "7799001122334455667" in result
    rec = result["zer_post_99"]
    assert rec["views"] == 1840
    assert rec["likes"] == 95
    assert rec["saves"] == 14
    assert rec["reach"] == 1620
    assert rec["engagement_rate"] == 6.85
    assert rec["avg_watch_time_sec"] == pytest.approx(5.42, rel=1e-3)
    assert rec["watch_time_min"] == pytest.approx(166.2, rel=1e-3)
    assert rec["source"] == "zernio"


@pytest.mark.asyncio
async def test_metrics_sync_and_live_cron_are_provider_exclusive(db_session: AsyncSession):
    # Ensure schedule registration
    assert "zernio_live_metrics_sync" in BUILTIN_JOB_HANDLERS
    live_sched = next((s for s in DEFAULT_SCHEDULES if s["id"] == "zernio_live_metrics_sync"), None)
    assert live_sched is not None
    assert live_sched["cron_expression"] == "*/15 * * * *"
    assert live_sched["enabled"] is True

    # Set Account 1 to Zernio provider with BOTH Zernio key AND a broken Buffer token
    await set_setting(db_session, "PUBLISHER_PROVIDER", "zernio", account_id=1, commit=False)
    await vault_service.set_secret(db_session, "ZERNIO_API_KEY", "zer_test_active", account_id=1)
    await vault_service.set_secret(db_session, "BUFFER_ACCESS_TOKEN", "stale_broken_buf", account_id=1)

    prod = Product(name="Zernio Mic Pro", category="Audio", folder_path="zmic", active=True)
    db_session.add(prod)
    await db_session.flush()

    post = Post(
        account_id=1,
        product_id=prod.id,
        zernio_post_id="zer_post_exclusivity_1",
        caption="Testing Zernio live telemetry",
        status="published",
        posted_at=datetime.utcnow() - timedelta(hours=4),
    )
    db_session.add(post)
    await db_session.commit()

    zernio_payload = {
        "zer_post_exclusivity_1": {
            "views": 950,
            "likes": 48,
            "comments": 5,
            "shares": 3,
            "reach": 890,
            "engagement_rate": 5.89,
            "watch_time_min": 42.5,
            "avg_watch_time_sec": 4.9,
            "platform_post_id": "7788990011223344",
            "external_link": "https://www.tiktok.com/@demo/video/7788990011223344",
            "source": "zernio",
        }
    }

    with patch(
        "backend.app.services.analytics.sources.BufferMetricSource.fetch_metrics",
        new=AsyncMock(side_effect=RuntimeError("Buffer token expired - must NOT be called for Zernio")),
    ) as mock_buf, patch(
        "backend.app.services.analytics.sources.ZernioMetricSource.fetch_metrics",
        new=AsyncMock(return_value=zernio_payload),
    ) as mock_zer, patch(
        "backend.app.services.notifications.service.send_telegram_message",
        new=AsyncMock(return_value={"ok": True}),
    ) as mock_tg:
        res = await handle_metrics_sync("run_z_only", {"lookback_days": 7, "account_id": 1})
        assert res["provider"] == "zernio"
        assert res["updated"] == 1
        mock_buf.assert_not_awaited()
        mock_zer.assert_awaited_once()

        live_res = await handle_zernio_live_metrics_sync("run_z_live", {"account_id": 1})
        assert live_res["provider"] == "zernio"
        assert live_res["updated"] == 1
        assert mock_tg.await_count == 0

    m_row = (
        await db_session.execute(select(PostMetricDaily).where(PostMetricDaily.post_id == post.id))
    ).scalar_one()
    assert m_row.views == 950
    assert m_row.source == "zernio"

    # Now switch Account 1 to Buffer -> zernio_live_metrics_sync must clean-skip
    await set_setting(db_session, "PUBLISHER_PROVIDER", "buffer", account_id=1)
    await db_session.commit()

    skip_res = await handle_zernio_live_metrics_sync("run_z_skip_buf", {"account_id": 1})
    assert skip_res["skipped"] is True
    assert skip_res["reason"] == "provider_is_buffer"
    assert skip_res["updated"] == 0


def test_resolve_date_range_timezone_and_new_windows():
    ny_tz = ZoneInfo("America/New_York")
    fixed_utc = datetime(2026, 11, 28, 3, 30, 0, tzinfo=timezone.utc)
    # 2026-11-28 03:30 UTC is 2026-11-27 22:30 EST in New York!
    with patch("backend.app.services.analytics.metrics_queries.now_in_tz", side_effect=lambda tz=None: fixed_utc.astimezone(tz) if tz else fixed_utc):
        today_cur = resolve_date_range("today", "current", tz=ny_tz)
        assert today_cur == ("2026-11-27", "2026-11-27", "2026-11-26", "2026-11-26")

        today_prev = resolve_date_range("today", "previous", tz=ny_tz)
        assert today_prev == ("2026-11-26", "2026-11-26", None, None)

        yday_cur = resolve_date_range("yesterday", "current", tz=ny_tz)
        assert yday_cur == ("2026-11-26", "2026-11-26", "2026-11-25", "2026-11-25")

        r90_cur = resolve_date_range("90d", "current", tz=ny_tz)
        assert r90_cur[:2] == ("2026-08-30", "2026-11-27")
        assert r90_cur[2:] == ("2026-06-01", "2026-08-29")


@pytest.mark.asyncio
async def test_today_pulse_endpoint_and_provider_sync_endpoint(client: AsyncClient, db_session: AsyncSession):
    db_session.add(User(username="admin", password_hash="x"))
    acc = await db_session.get(Account, 1)
    if acc:
        acc.timezone = "Asia/Manila"
    await set_setting(db_session, "PUBLISHER_PROVIDER", "zernio", account_id=1, commit=False)
    await vault_service.set_secret(db_session, "ZERNIO_API_KEY", "zer_ep_test", account_id=1)

    prod = Product(name="Today Pulse Keyboard", category="Peripherals", folder_path="tp_kb", active=True)
    db_session.add(prod)
    await db_session.flush()

    rj = RenderJob(
        account_id=1,
        product_id=prod.id,
        style_id="punchy_zoom",
        title=prod.name,
        subtitle="Hot swap keys",
        status="completed",
        duration=11.0,
        output_path="/app/data/renders/today/tp_kb.mp4",
    )
    db_session.add(rj)
    await db_session.flush()

    manila_tz = ZoneInfo("Asia/Manila")
    now_manila = datetime.now(manila_tz)
    today_str = now_manila.strftime("%Y-%m-%d")
    yesterday_str = (now_manila - timedelta(days=1)).strftime("%Y-%m-%d")
    now_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    today_start_manila = now_manila.replace(hour=0, minute=0, second=5, microsecond=0)
    today_post_manila = max(today_start_manila, now_manila - timedelta(hours=1))
    today_post_utc_naive = today_post_manila.astimezone(timezone.utc).replace(tzinfo=None)

    p_today = Post(
        account_id=1,
        product_id=prod.id,
        render_id=rj.id,
        zernio_post_id="zer_today_1",
        caption="Posted today! #keyboard",
        style_id="punchy_zoom",
        status="published",
        posted_at=today_post_utc_naive,
    )
    p_older = Post(
        account_id=1,
        product_id=prod.id,
        zernio_post_id="zer_older_1",
        caption="Yesterday video still gaining views",
        style_id="clean_minimal",
        status="published",
        posted_at=now_utc_naive - timedelta(days=2),
    )
    db_session.add_all([p_today, p_older])
    await db_session.flush()

    db_session.add_all(
        [
            PostMetricDaily(
                account_id=1,
                post_id=p_today.id,
                date=today_str,
                views=520,
                likes=30,
                comments=4,
                shares=2,
                engagement_rate=6.92,
                source="zernio",
            ),
            PostMetricDaily(
                account_id=1,
                post_id=p_older.id,
                date=yesterday_str,
                views=1000,
                likes=40,
                comments=2,
                shares=1,
                engagement_rate=4.3,
                source="zernio",
            ),
            PostMetricDaily(
                account_id=1,
                post_id=p_older.id,
                date=today_str,
                views=1250,  # +250 delta today
                likes=55,
                comments=3,
                shares=2,
                engagement_rate=4.8,
                source="zernio",
            ),
            Order(
                account_id=1,
                product_id=prod.id,
                product_name_raw=prod.name,
                order_id="ORD_TODAY_1",
                status_stage="settled",
                price=1500.0,
                quantity=1,
                gmv=1500.0,
                est_commission=150.0,
                actual_commission=150.0,
                order_date=today_str,
                content_type="Video",
                source="xlsx",
            ),
        ]
    )
    await db_session.commit()

    token = create_session_token("admin")
    headers = {"X-CSRF-Token": "csrf-tok"}
    cookies = {"csrf_token": "csrf-tok", "session_token": token}

    today_resp = await client.get("/api/analytics/today?account_id=1", cookies=cookies)
    assert today_resp.status_code == 200
    data = today_resp.json()
    assert data["provider"] == "zernio"
    assert data["live_sync_supported"] is True
    assert data["auto_sync_interval_minutes"] == 15
    assert data["date"] == today_str
    summary = data["summary"]
    assert summary["posts_published_today"] == 1
    assert summary["todays_posts_views"] == 520
    # 520 from today's post + 250 gained on older post = 770
    assert summary["all_posts_views_gained_today"] == 770
    assert summary["orders_today"] == 1
    assert summary["gmv_today"] == pytest.approx(1500.0)
    assert summary["est_commission_today"] == pytest.approx(150.0)
    assert len(data["todays_posts"]) == 1
    assert data["todays_posts"][0]["id"] == p_today.id
    assert len(data["active_movers_today"]) == 1
    assert data["active_movers_today"][0]["id"] == p_older.id
    assert data["active_movers_today"][0]["views_gained_today"] == 250

    # Sync endpoint on Zernio
    with patch(
        "backend.app.services.analytics.sources.ZernioMetricSource.fetch_metrics",
        new=AsyncMock(return_value={}),
    ) as mock_zer, patch(
        "backend.app.services.analytics.sources.BufferMetricSource.fetch_metrics",
        new=AsyncMock(side_effect=RuntimeError("must not invoke buffer")),
    ) as mock_buf:
        sync_resp = await client.post("/api/analytics/sync?account_id=1", headers=headers, cookies=cookies)
        assert sync_resp.status_code == 200
        body = sync_resp.json()
        assert body["ok"] is True
        assert body["provider"] == "zernio"
        assert "Zernio" in body["message"]
        mock_zer.assert_awaited_once()
        mock_buf.assert_not_awaited()

    # Switch to Buffer and verify POST /api/analytics/sync uses Buffer only
    await set_setting(db_session, "PUBLISHER_PROVIDER", "buffer", account_id=1, commit=False)
    await vault_service.set_secret(db_session, "BUFFER_ACCESS_TOKEN", "buf_ep_test", account_id=1)
    db_session.add(
        Post(
            account_id=1,
            product_id=prod.id,
            buffer_post_id="buf_ep_post_1",
            caption="Buffer EP test",
            status="published",
            posted_at=now_utc_naive - timedelta(days=1),
        )
    )
    await db_session.commit()

    with patch(
        "backend.app.services.analytics.sources.BufferMetricSource.fetch_metrics",
        new=AsyncMock(return_value={}),
    ) as mock_buf2, patch(
        "backend.app.services.analytics.sources.ZernioMetricSource.fetch_metrics",
        new=AsyncMock(side_effect=RuntimeError("must not invoke zernio")),
    ) as mock_zer2:
        sync_buf = await client.post("/api/analytics/sync?account_id=1", headers=headers, cookies=cookies)
        assert sync_buf.status_code == 200
        body2 = sync_buf.json()
        assert body2["ok"] is True
        assert body2["provider"] == "buffer"
        assert "Buffer" in body2["message"]
        mock_buf2.assert_awaited_once()
        mock_zer2.assert_not_awaited()


@pytest.mark.asyncio
async def test_zernio_live_analytics_schema_latepostid_pagination_and_watch_time():
    seen_pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        page = params.get("page", "1")
        seen_pages.append(page)
        if page == "1":
            return httpx.Response(
                200,
                json={
                    "overview": {"totalPosts": 2},
                    "pagination": {"page": 1, "limit": 100, "total": 2, "pages": 2},
                    "posts": [
                        {
                            "_id": "6b0a0c9aef8eb6eafe9bd76d",
                            "latePostId": "6b09fd6639e0346d81e6d1e1",
                            "platformPostUrl": "https://www.tiktok.com/@demo_creator/video/7712974433949879559",
                            "platforms": [{"platform": "tiktok", "platformPostId": "7712974433949879559"}],
                            "analytics": {
                                "views": 18,
                                "likes": 2,
                                "comments": 1,
                                "shares": 0,
                                "saves": 1,
                                "reach": 16,
                                "engagementRate": 16.67,
                                "igReelsAvgWatchTime": 4240,
                                "igReelsVideoViewTotalTime": 1264000,
                            },
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "pagination": {"page": 2, "limit": 100, "total": 2, "pages": 2},
                "posts": [
                    {
                        "_id": "6b09d327890bfc1499ed7162",
                        "latePostId": None,
                        "platformPostUrl": "https://www.tiktok.com/@demo_creator/video/7712680398781779207?utm_campaign=tt4d_open_api",
                        "analytics": {
                            "views": 428,
                            "likes": 3,
                            "comments": 0,
                            "shares": 0,
                            "engagementRate": 0.7,
                            "igReelsAvgWatchTime": 3110,
                            "igReelsVideoViewTotalTime": 990000,
                        },
                    }
                ],
            },
        )

    transport = httpx.MockTransport(handler)
    orig_async_client = httpx.AsyncClient

    def patched_async_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_async_client(*args, **kwargs)

    zclient = ZernioClient(api_key="zer_live_key", mock_mode=False)
    with patch("backend.app.services.publisher.zernio.httpx.AsyncClient", side_effect=patched_async_client):
        res = await zclient.fetch_post_analytics(["6b09fd6639e0346d81e6d1e1", "7712680398781779207"])

    assert seen_pages == ["1", "2"]
    assert "6b09fd6639e0346d81e6d1e1" in res
    assert "7712974433949879559" in res
    assert "7712680398781779207" in res
    r1 = res["6b09fd6639e0346d81e6d1e1"]
    assert r1["views"] == 18
    assert r1["avg_watch_time_sec"] == pytest.approx(4.24, rel=1e-3)
    assert r1["watch_time_min"] == pytest.approx(21.07, rel=1e-2)
    r2 = res["7712680398781779207"]
    assert r2["views"] == 428
    assert r2["avg_watch_time_sec"] == pytest.approx(3.11, rel=1e-3)


@pytest.mark.asyncio
async def test_today_pulse_excludes_drafts_and_posts_api_labels_zernio_pending(
    client: AsyncClient, db_session: AsyncSession
):
    db_session.add(User(username="admin", password_hash="x"))
    acc = await db_session.get(Account, 1)
    if acc:
        acc.timezone = "Asia/Manila"
    await set_setting(db_session, "PUBLISHER_PROVIDER", "zernio", account_id=1, commit=False)

    prod = Product(name="IEM Monitor", category="Audio", folder_path="iem", active=True)
    db_session.add(prod)
    await db_session.flush()

    manila_now = datetime.now(ZoneInfo("Asia/Manila"))
    today_str = manila_now.strftime("%Y-%m-%d")
    today_post_manila = max(
        manila_now.replace(hour=0, minute=0, second=5, microsecond=0),
        manila_now - timedelta(minutes=30),
    )
    today_post_utc_naive = today_post_manila.astimezone(timezone.utc).replace(tzinfo=None)

    # Published Zernio post with stale PostMetricDaily(source='buffer')
    pub_z = Post(
        account_id=1,
        product_id=prod.id,
        publish_provider="zernio",
        zernio_post_id="zer_live_pub_1",
        caption="Live Zernio post",
        status="published",
        posted_at=today_post_utc_naive,
    )
    # Unpublished draft that still had default publish_provider='buffer' in DB
    draft_unlinked = Post(
        account_id=1,
        product_id=prod.id,
        publish_provider="buffer",
        caption="Draft awaiting schedule",
        status="ready_to_post",
    )
    db_session.add_all([pub_z, draft_unlinked])
    await db_session.flush()

    db_session.add(
        PostMetricDaily(
            account_id=1,
            post_id=pub_z.id,
            date=today_str,
            views=0,
            likes=0,
            comments=0,
            shares=0,
            source="buffer",
        )
    )
    await db_session.commit()

    token = create_session_token("admin")
    cookies = {"session_token": token}

    today_resp = await client.get("/api/analytics/today?account_id=1", cookies=cookies)
    assert today_resp.status_code == 200
    today_json = today_resp.json()
    today_ids = [p["id"] for p in today_json["todays_posts"]]
    assert pub_z.id in today_ids
    assert draft_unlinked.id not in today_ids
    pub_entry = next(p for p in today_json["todays_posts"] if p["id"] == pub_z.id)
    assert pub_entry["publish_provider"] == "zernio"
    assert pub_entry["metric_source"] == "zernio"

    posts_resp = await client.get("/api/posts?account_id=1", cookies=cookies)
    assert posts_resp.status_code == 200
    draft_item = next(p for p in posts_resp.json()["posts"] if p["id"] == draft_unlinked.id)
    assert draft_item["publish_provider"] == "zernio"

