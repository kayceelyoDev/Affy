import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from backend.app.core.database import Base
from backend.app.core.migrations import ensure_schema
from backend.app.main import app
from backend.app.models.models import (
    Alias,
    Clip,
    Order,
    Plan,
    PlanSlot,
    Post,
    PostMetricDaily,
    Product,
    RenderJob,
)
from backend.app.services.account_config import get_publisher_provider, get_setting
from backend.app.services.analytics.sources import ZernioMetricSource
from backend.app.services.jobs.handlers import handle_app_slot_dispatcher, handle_metrics_sync
from backend.app.services.publisher.zernio import ZernioClient
from backend.app.services.vault import vault_service


async def _login(ac: AsyncClient) -> dict[str, str]:
    res = await ac.post(
        "/api/auth/login",
        json={"username": "admin", "password": "test_admin_password"},
    )
    assert res.status_code == 200
    csrf = res.json()["csrf_token"]
    return {"X-CSRF-Token": csrf}


@pytest.mark.asyncio
async def test_zernio_client_presign_omits_auth_and_creates_post(tmp_path: Path):
    vid_file = tmp_path / "demo_render.mp4"
    vid_file.write_bytes(b"FAKE_MP4_BYTES_123456")

    recorded_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append({
            "method": request.method,
            "url": str(request.url),
            "headers": dict(request.headers),
            "content": request.content,
        })
        if request.url.path.endswith("/media/presign"):
            return httpx.Response(
                200,
                json={
                    "uploadUrl": "https://r2.storage.test/presigned/demo_render.mp4?sig=abc",
                    "publicUrl": "https://cdn.zernio.test/media/demo_render.mp4",
                    "expiresIn": 3600,
                },
            )
        if "r2.storage.test" in str(request.url):
            # Must NOT carry Authorization header on presigned PUT
            assert "authorization" not in {k.lower() for k in request.headers.keys()}
            assert request.headers.get("content-type") == "video/mp4"
            return httpx.Response(200, headers={"ETag": '"etag123"'})
        if request.url.path.endswith("/accounts"):
            return httpx.Response(
                200,
                json={"data": [{"_id": "acc_tt_1", "platform": "tiktok", "username": "ysshu_ken", "status": "active"}]},
            )
        if request.url.path.endswith("/posts"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["tiktokSettings"]["content_preview_confirmed"] is True
            assert body["tiktokSettings"]["express_consent_given"] is True
            assert body["tiktokSettings"]["privacy_level"] == "PUBLIC_TO_EVERYONE"
            return httpx.Response(
                201,
                json={
                    "post": {
                        "_id": "zer_post_live_1",
                        "status": "published" if body.get("publishNow") else "scheduled",
                        "platforms": [
                            {
                                "platform": "tiktok",
                                "accountId": "acc_tt_1",
                                "platformPostId": "7412345678901234567",
                                "platformPostUrl": "https://www.tiktok.com/@ysshu_ken/video/7412345678901234567",
                            }
                        ],
                    }
                },
            )
        if request.url.path.endswith("/analytics"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "postId": "zer_post_live_1",
                            "platformPostId": "7412345678901234567",
                            "metrics": {"views": 4200, "likes": 310, "comments": 24, "shares": 19},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    orig_async_client = httpx.AsyncClient

    def patched_async_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_async_client(*args, **kwargs)

    client = ZernioClient(api_key="zer_test_key_123", mock_mode=False)
    with patch("backend.app.services.publisher.zernio.httpx.AsyncClient", side_effect=patched_async_client):
        accounts = await client.list_accounts()
        assert len(accounts) == 1
        assert accounts[0]["id"] == "acc_tt_1"
        assert accounts[0]["platform"] == "tiktok"

        public_url = await client.upload_video_file(str(vid_file))
        assert public_url == "https://cdn.zernio.test/media/demo_render.mp4"

        res_now = await client.create_tiktok_post(
            account_id="acc_tt_1",
            caption="Super viral budol find! #fyp",
            media_url=public_url,
            publish_now=True,
        )
        assert res_now["id"] == "zer_post_live_1"
        assert res_now["platformPostId"] == "7412345678901234567"

        res_cloud = await client.create_tiktok_post(
            account_id="acc_tt_1",
            caption="Cloud scheduled post",
            media_url=public_url,
            publish_now=False,
            scheduled_for=datetime(2026, 12, 1, 1, 0, 0),
        )
        assert res_cloud["status"] == "scheduled"
        post_reqs = [json.loads(r["content"].decode("utf-8")) for r in recorded_requests if r["url"].endswith("/posts")]
        assert post_reqs[1]["publishNow"] is False
        assert post_reqs[1]["scheduledFor"] == "2026-12-01T01:00:00Z"

        analytics = await client.fetch_post_analytics(["zer_post_live_1"])
        assert analytics["zer_post_live_1"]["views"] == 4200
        assert analytics["zer_post_live_1"]["likes"] == 310


@pytest.mark.asyncio
async def test_create_zernio_account_and_flexible_planner_slots(db_session: AsyncSession):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)

        # Account #1 defaults to buffer
        assert await get_publisher_provider(db_session, 1) == "buffer"

        # Create Account #2 with Zernio + app_schedule
        c_res = await ac.post(
            "/api/accounts",
            json={
                "name": "Zernio Direct Acct",
                "handle": "@ysshu_ken",
                "publisher_provider": "zernio",
                "zernio_dispatch_mode": "app_schedule",
            },
            headers=headers,
        )
        assert c_res.status_code == 201
        acct2 = c_res.json()
        acct2_id = acct2["id"]
        assert acct2["publisher_provider"] == "zernio"
        assert acct2["zernio_dispatch_mode"] == "app_schedule"

        db_session.expire_all()
        assert await get_publisher_provider(db_session, 1) == "buffer"
        assert await get_publisher_provider(db_session, acct2_id) == "zernio"

        # Seed products & clips for Account #2
        for idx in range(8):
            p = Product(
                account_id=acct2_id,
                name=f"Flex Product {idx + 1}",
                category="Tech",
                folder_path=f"accounts/{acct2_id}/clips/flex_{idx + 1}",
                active=True,
            )
            db_session.add(p)
            await db_session.flush()
            for c_i in range(4):
                db_session.add(
                    Clip(
                        account_id=acct2_id,
                        product_id=p.id,
                        filename=f"c{c_i}.mp4",
                        file_path=f"accounts/{acct2_id}/clips/flex_{idx + 1}/c{c_i}.mp4",
                        status="usable",
                        duration_seconds=5.0,
                    )
                )
        await db_session.commit()

        # Configure 8 custom daily times for Account #2
        h2 = {**headers, "X-Account-Id": str(acct2_id)}
        custom_times = ["07:30", "09:00", "11:15", "13:30", "15:45", "18:00", "20:15", "22:00"]
        s_res = await ac.put(
            "/api/settings/PLANNER_SLOT_TIMES",
            json={"value": json.dumps(custom_times), "is_secret": False},
            headers=h2,
        )
        assert s_res.status_code == 200

        g_res = await ac.post(
            "/api/planner/generate",
            json={"date": "2026-11-29", "force_regenerate": True},
            headers=h2,
        )
        assert g_res.status_code == 200
        g_data = g_res.json()
        assert g_data["slots_count"] == 8
        assert [s["scheduled_time"] for s in g_data["slots"]] == custom_times

        # Edit slot time & add a 9th extra slot
        first_slot_id = g_data["slots"][0]["id"]
        patch_res = await ac.patch(
            f"/api/planner/slots/{first_slot_id}",
            json={"scheduled_time": "08:05"},
            headers=h2,
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["scheduled_time"] == "08:05"

        first_prod_id = g_data["slots"][0]["product_id"]
        add_res = await ac.post(
            "/api/planner/slots",
            json={"date": "2026-11-29", "product_id": first_prod_id, "scheduled_time": "23:10"},
            headers=h2,
        )
        assert add_res.status_code == 200
        assert add_res.json()["slot"]["scheduled_time"] == "23:10"


@pytest.mark.asyncio
async def test_in_app_schedule_dispatcher_and_zernio_metrics_sync(db_session: AsyncSession, tmp_path: Path):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post(
            "/api/accounts",
            json={"name": "Dispatch Acct", "publisher_provider": "zernio"},
            headers=headers,
        )
        acct2_id = c_res.json()["id"]
        h2 = {**headers, "X-Account-Id": str(acct2_id)}

        prod = Product(
            account_id=acct2_id,
            name="Mini Turbo Fan",
            category="Tech",
            folder_path=f"accounts/{acct2_id}/clips/turbo_fan",
            tiktok_product_id="172999888777",
            active=True,
        )
        db_session.add(prod)
        await db_session.flush()

        render_file = tmp_path / "turbo_fan_render.mp4"
        render_file.write_bytes(b"MP4_TEST_VIDEO")
        job_due = RenderJob(
            account_id=acct2_id,
            product_id=prod.id,
            style_id="punchy_zoom",
            title="Turbo Fan",
            status="completed",
            output_path=str(render_file),
        )
        job_future = RenderJob(
            account_id=acct2_id,
            product_id=prod.id,
            style_id="clean_showcase",
            title="Turbo Fan Future",
            status="completed",
            output_path=str(render_file),
        )
        db_session.add_all([job_due, job_future])
        await db_session.commit()

        # Schedule 1 due post (in the past) and 1 future post via REST
        past_iso = (datetime.utcnow() - timedelta(minutes=10)).isoformat() + "Z"
        future_iso = (datetime.utcnow() + timedelta(hours=4)).isoformat() + "Z"

        r_due = await ac.post(
            "/api/posts/schedule-app",
            json={"render_id": job_due.id, "scheduled_for": past_iso, "caption": "Due post now!"},
            headers=h2,
        )
        r_fut = await ac.post(
            "/api/posts/schedule-app",
            json={"render_id": job_future.id, "scheduled_for": future_iso, "caption": "Future post!"},
            headers=h2,
        )
        assert r_due.status_code == 200
        assert r_fut.status_code == 200
        due_id = r_due.json()["id"]
        fut_id = r_fut.json()["id"]
        assert r_due.json()["status"] == "scheduled_app"
        assert r_due.json()["tiktok_product_id"] == "172999888777"

        # Buffer account #1 must be skipped cleanly by dispatcher
        res_buf = await handle_app_slot_dispatcher("run_buf_1", {"_account_id": 1})
        assert res_buf["skipped"] is True

        # Respect posting_paused=true
        await ac.put("/api/settings/posting_paused", json={"value": "true", "is_secret": False}, headers=h2)
        res_paused = await handle_app_slot_dispatcher("run_paused", {"_account_id": acct2_id})
        assert res_paused["paused"] is True

        # Unpause -> dispatches ONLY the due post, leaves future post untouched
        await ac.put("/api/settings/posting_paused", json={"value": "false", "is_secret": False}, headers=h2)
        res_go = await handle_app_slot_dispatcher("run_go", {"_account_id": acct2_id})
        assert res_go["published_count"] == 1
        assert res_go["post_ids"] == [due_id]

        db_session.expire_all()
        p_due = await db_session.get(Post, due_id)
        p_fut = await db_session.get(Post, fut_id)
        assert p_due is not None and p_due.status == "published"
        assert p_due.publish_provider == "zernio"
        assert p_due.zernio_post_id is not None
        assert p_fut is not None and p_fut.status == "scheduled_app"

        # Wire Zernio API key + mocked ZernioMetricSource to test handle_metrics_sync & video ID backfill
        p_due.tiktok_video_id = None
        await vault_service.set_secret(db_session, "ZERNIO_API_KEY", "zer_metrics_test_key", account_id=acct2_id)
        await db_session.commit()

        async def fake_fetch_metrics(self, post_identifiers):
            return {
                p_due.zernio_post_id: {
                    "views": 9100,
                    "likes": 540,
                    "comments": 33,
                    "shares": 21,
                    "platform_post_id": "7499999999999999999",
                    "external_link": "https://www.tiktok.com/@ysshu_ken/video/7499999999999999999",
                    "source": "zernio",
                }
            }

        with patch.object(ZernioMetricSource, "fetch_metrics", fake_fetch_metrics):
            m_res = await handle_metrics_sync("run_metrics_z", {"_account_id": acct2_id, "notify_telegram": False})
        assert m_res["updated"] == 1

        db_session.expire_all()
        p_due_refreshed = await db_session.get(Post, due_id)
        assert p_due_refreshed.tiktok_video_id == "7499999999999999999"
        metric_row = (
            await db_session.execute(select(PostMetricDaily).where(PostMetricDaily.post_id == due_id))
        ).scalar_one_or_none()
        assert metric_row is not None
        assert metric_row.source == "zernio"
        assert metric_row.views == 9100


@pytest.mark.asyncio
async def test_tiktok_product_id_auto_backfill_on_schema_check():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "backfill_test.db"
        tmp_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
        async with tmp_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await ensure_schema(tmp_engine)

        async with AsyncSession(tmp_engine) as s:
            prod = Product(
                account_id=1,
                name="Powerbank Mini",
                category="Tech",
                folder_path="clips/pb",
                active=True,
            )
            s.add(prod)
            await s.flush()
            prod_id = prod.id
            s.add(
                Order(
                    account_id=1,
                    order_id="123456789012",
                    product_id=prod_id,
                    product_name_raw="Powerbank Mini",
                    product_id_tiktok="17291122334455",
                    gmv=499.0,
                )
            )
            await s.commit()
        await ensure_schema(tmp_engine)

        async with tmp_engine.begin() as conn:
            tt_pid = (await conn.execute(text("SELECT tiktok_product_id FROM products WHERE id = :pid"), {"pid": prod_id})).scalar()
            assert tt_pid == "17291122334455"
        await tmp_engine.dispose()


@pytest.mark.asyncio
async def test_account_migration_and_export_import_roundtrip(db_session: AsyncSession, tmp_path: Path):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)

        # Create Target Account #2 (Zernio) and Import Target Account #3
        c2 = await ac.post("/api/accounts", json={"name": "Acct Two", "publisher_provider": "zernio"}, headers=headers)
        c3 = await ac.post("/api/accounts", json={"name": "Acct Three", "publisher_provider": "zernio"}, headers=headers)
        acct2_id = c2.json()["id"]
        acct3_id = c3.json()["id"]

        # Populate Account #1 with Product, Alias, Clip (real file), Order, Post+Metric, Setting, Secret
        prod1 = Product(
            account_id=1,
            name="Serum Glow",
            category="Beauty",
            folder_path="clips/Beauty/Serum_Glow",
            tiktok_product_id="172000111222",
            active=True,
        )
        db_session.add(prod1)
        await db_session.flush()

        clip_src = Path(os.environ["DATA_DIR"]) / "clips" / "Beauty" / "Serum_Glow" / "clip_a.mp4"
        clip_src.parent.mkdir(parents=True, exist_ok=True)
        clip_src.write_bytes(b"CLIP_CONTENT_ABC")

        db_session.add(Alias(account_id=1, product_id=prod1.id, raw_alias="Serum Glow 30ml", normalized_alias="serum glow 30ml"))
        db_session.add(
            Clip(
                account_id=1,
                product_id=prod1.id,
                filename="clip_a.mp4",
                file_path="clips/Beauty/Serum_Glow/clip_a.mp4",
                status="usable",
                duration_seconds=6.5,
            )
        )
        db_session.add(
            Order(
                account_id=1,
                order_id="998877665544",
                product_id=prod1.id,
                product_name_raw="Serum Glow",
                gmv=399.0,
                status_stage="settled",
                order_date="2026-11-27",
            )
        )
        post1 = Post(
            account_id=1,
            product_id=prod1.id,
            publish_provider="buffer",
            buffer_post_id="buf_unique_999",
            tiktok_video_id="tt_unique_999",
            caption="Glow up today!",
            status="published",
        )
        db_session.add(post1)
        await db_session.flush()
        db_session.add(PostMetricDaily(account_id=1, post_id=post1.id, date="2026-11-27", views=5000, likes=300, source="buffer"))
        await vault_service.set_secret(db_session, "GEMINI_API_KEY", "gem_secret_do_not_export", account_id=1)
        await db_session.commit()

        await ac.put(
            "/api/settings/PLANNER_SLOT_TIMES",
            json={"value": json.dumps(["09:30", "14:30"]), "is_secret": False},
            headers={**headers, "X-Account-Id": "1"},
        )

        # 1. One-click migrate all sections from Account #1 -> Account #2
        mig_res = await ac.post(
            f"/api/accounts/{acct2_id}/migrate-data",
            json={
                "source_account_id": 1,
                "sections": ["products", "clips", "orders", "posts", "settings", "credentials"],
                "clip_copy_mode": "copy",
                "on_conflict": "skip",
                "credential_mode": "copy",
            },
            headers=headers,
        )
        assert mig_res.status_code == 200
        counts = mig_res.json()["counts"]
        assert counts["products"]["created"] == 1
        assert counts["clips"]["copied"] == 1
        assert counts["orders"]["copied"] == 1
        assert counts["posts"]["copied"] == 1
        assert counts["posts"]["metrics_copied"] == 1

        db_session.expire_all()
        acct2_clips = (await db_session.execute(select(Clip).where(Clip.account_id == acct2_id))).scalars().all()
        assert len(acct2_clips) == 1
        assert acct2_clips[0].file_path.startswith(f"accounts/{acct2_id}/clips/")
        assert (Path(os.environ["DATA_DIR"]) / acct2_clips[0].file_path).exists()

        acct2_posts = (await db_session.execute(select(Post).where(Post.account_id == acct2_id))).scalars().all()
        assert len(acct2_posts) == 1
        assert acct2_posts[0].buffer_post_id is None
        assert acct2_posts[0].tiktok_video_id is None
        assert "buf_unique_999" in (acct2_posts[0].extra_json or "")

        # 2. Export Account #2 bundle -> verify secrets are NOT included
        exp_res = await ac.get(f"/api/accounts/{acct2_id}/export")
        assert exp_res.status_code == 200
        bundle = exp_res.json()
        assert bundle["format"] == "affiliate-autopilot-account-export"
        assert bundle["secrets_included"] is False
        assert "gem_secret_do_not_export" not in json.dumps(bundle)
        assert len(bundle["products"]) == 1
        assert bundle["products"][0]["tiktok_product_id"] == "172000111222"

        # 3. Import bundle into Account #3
        imp_res = await ac.post(
            f"/api/accounts/{acct3_id}/import",
            json={"bundle": bundle, "sections": ["products", "clips", "orders", "posts", "settings"]},
            headers=headers,
        )
        assert imp_res.status_code == 200
        imp_counts = imp_res.json()["counts"]
        assert imp_counts["products"]["created"] == 1
        assert imp_counts["clips"]["imported"] == 1
        assert imp_counts["orders"]["imported"] == 1
        assert imp_counts["posts"]["imported"] == 1
        assert await get_setting(db_session, "PLANNER_SLOT_TIMES", account_id=acct3_id) == json.dumps(["09:30", "14:30"])


@pytest.mark.asyncio
async def test_auto_edit_uses_manila_date_and_heals_deleted_posts(db_session: AsyncSession):
    from backend.app.services.jobs.handlers import handle_video_render_pipeline

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)

        # Configure Account #1 for Zernio
        p1_res = await ac.patch("/api/accounts/1", json={"publisher_provider": "zernio"}, headers=headers)
        assert p1_res.status_code == 200

        prod = Product(
            account_id=1,
            name="Ring Light Pro",
            category="Studio",
            folder_path="clips/Studio/Ring_Light_Pro",
            active=True,
        )
        db_session.add(prod)
        await db_session.flush()
        db_session.add(
            Clip(
                account_id=1,
                product_id=prod.id,
                filename="c1.mp4",
                file_path="clips/Studio/Ring_Light_Pro/c1.mp4",
                status="usable",
                duration_seconds=5.0,
            )
        )
        await db_session.flush()

        # Yesterday's UTC plan is all published (e.g. from Buffer); Today Manila = 2026-11-28 (19:23 UTC prev day)
        fake_manila_now = datetime(2026, 11, 28, 3, 23, 0, tzinfo=ZoneInfo("Asia/Manila"))
        fake_utc_now = datetime(2026, 11, 27, 19, 23, 0)

        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_manila_now if tz is not None else fake_manila_now.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return fake_utc_now

        plan_yest = Plan(account_id=1, date="2026-11-27", status="approved", dry_run=False)
        plan_today = Plan(account_id=1, date="2026-11-28", status="approved", dry_run=False)
        db_session.add_all([plan_yest, plan_today])
        await db_session.flush()

        p_buf1 = Post(account_id=1, product_id=prod.id, caption="old", status="published", publish_provider="buffer")
        p_buf2 = Post(account_id=1, product_id=prod.id, caption="old2", status="published", publish_provider="buffer")
        db_session.add_all([p_buf1, p_buf2])
        await db_session.flush()

        # Yesterday slot already published
        slot_yest = PlanSlot(
            account_id=1,
            plan_id=plan_yest.id,
            slot_index=0,
            scheduled_time="09:00",
            product_id=prod.id,
            status="published",
            post_id=p_buf1.id,
        )
        # Today slots: 1 orphaned published (post deleted earlier), 1 linked to p_buf2 (no render), 1 linked to render + p_buf1
        slot_orphan = PlanSlot(
            account_id=1,
            plan_id=plan_today.id,
            slot_index=0,
            scheduled_time="09:00",
            product_id=prod.id,
            status="published",
            post_id=999999,
        )
        slot_del = PlanSlot(
            account_id=1,
            plan_id=plan_today.id,
            slot_index=1,
            scheduled_time="11:00",
            product_id=prod.id,
            status="published",
            post_id=p_buf2.id,
        )
        rj_done = RenderJob(
            account_id=1,
            product_id=prod.id,
            style_id="punchy_zoom",
            title="Ring Light Pro",
            status="completed",
        )
        db_session.add(rj_done)
        await db_session.flush()
        slot_with_render = PlanSlot(
            account_id=1,
            plan_id=plan_today.id,
            slot_index=2,
            scheduled_time="14:00",
            product_id=prod.id,
            status="published",
            post_id=p_buf1.id,
            render_id=rj_done.id,
        )
        db_session.add_all([slot_yest, slot_orphan, slot_del, slot_with_render])
        await db_session.flush()
        p_buf2_id = p_buf2.id
        slot_del_id = slot_del.id
        slot_with_render_id = slot_with_render.id
        await db_session.commit()

        # Deleting single post resets its linked slot back to approved/rendered
        d_res = await ac.delete(f"/api/posts/{p_buf2_id}", headers=headers)
        assert d_res.status_code == 200
        db_session.expire_all()
        s_del_ref = await db_session.get(PlanSlot, slot_del_id)
        assert s_del_ref is not None
        assert s_del_ref.post_id is None
        assert s_del_ref.status == "approved"

        # Clear remaining posts -> resets slot_with_render back to rendered
        c_res = await ac.post("/api/posts/clear", headers=headers)
        assert c_res.status_code == 200
        db_session.expire_all()
        s_ren_ref = await db_session.get(PlanSlot, slot_with_render_id)
        assert s_ren_ref is not None
        assert s_ren_ref.post_id is None
        assert s_ren_ref.status == "rendered"

        # Calling /api/renders/auto-edit at 03:23 Manila (still 2026-11-27 UTC!) targets 2026-11-28,
        # heals slot_orphan, and queues RenderJobs for both slot_orphan and slot_del
        with (
            patch("backend.app.core.timezone.datetime", _FakeDT),
            patch("backend.app.api.renders.datetime", _FakeDT),
        ):
            ae_res = await ac.post("/api/renders/auto-edit", json={}, headers=headers)
        assert ae_res.status_code == 200
        ae_data = ae_res.json()
        assert len(ae_data["queued_job_ids"]) == 2
        assert "All slots are already rendered or queued" not in ae_data.get("message", "")


@pytest.mark.asyncio
async def test_dispatcher_auto_edits_upcoming_slots_by_time_and_pipeline_renders_12(db_session: AsyncSession):
    from backend.app.services.jobs.handlers import handle_video_render_pipeline

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post(
            "/api/accounts",
            json={"name": "Timed Zernio", "publisher_provider": "zernio", "zernio_dispatch_mode": "app_schedule"},
            headers=headers,
        )
        assert c_res.status_code == 201
        acct_id = c_res.json()["id"]

        prod = Product(
            account_id=acct_id,
            name="Studio Mic X",
            category="Audio",
            folder_path=f"accounts/{acct_id}/clips/mic",
            active=True,
        )
        db_session.add(prod)
        await db_session.flush()
        db_session.add(
            Clip(
                account_id=acct_id,
                product_id=prod.id,
                filename="mic1.mp4",
                file_path=f"accounts/{acct_id}/clips/mic/mic1.mp4",
                status="usable",
                duration_seconds=5.0,
            )
        )
        await db_session.flush()

        fake_manila_now = datetime(2026, 11, 28, 10, 0, 0, tzinfo=ZoneInfo("Asia/Manila"))

        class _FakeDT10(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_manila_now if tz is not None else fake_manila_now.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return datetime(2026, 11, 28, 2, 0, 0)

        plan = Plan(account_id=acct_id, date="2026-11-28", status="approved", dry_run=False)
        db_session.add(plan)
        await db_session.flush()

        # 12 slots: index 0 (10:15, within 30m lead) and index 1..11 (11:00..21:00, later)
        slot_times = [
            "10:15", "11:00", "12:00", "13:00", "14:00", "15:00",
            "16:00", "17:00", "18:00", "19:00", "20:00", "21:00",
        ]
        created_slots: list[PlanSlot] = []
        for idx, tm in enumerate(slot_times):
            sl = PlanSlot(
                account_id=acct_id,
                plan_id=plan.id,
                slot_index=idx,
                scheduled_time=tm,
                product_id=prod.id,
                hook_text=f"Hook {idx} subtitle check",
                status="approved",
            )
            db_session.add(sl)
            created_slots.append(sl)
        await db_session.commit()

        # 1. Dispatcher auto-edits ONLY slot 0 (10:15 <= 10:30 lead cutoff), skips 11:00+
        with (
            patch("backend.app.core.timezone.datetime", _FakeDT10),
            patch("backend.app.services.jobs.handlers.datetime", _FakeDT10),
            patch("backend.app.api.renders.datetime", _FakeDT10),
        ):
            d1 = await handle_app_slot_dispatcher(
                "run_ae_1",
                {"_account_id": acct_id, "auto_edit_upcoming_slots": True, "auto_edit_lead_minutes": 30},
            )
            d2 = await handle_app_slot_dispatcher(
                "run_ae_2",
                {"_account_id": acct_id, "auto_edit_upcoming_slots": True, "auto_edit_lead_minutes": 30},
            )
        assert d1["auto_edited_slots"] == [created_slots[0].id]
        assert d2["auto_edited_slots"] == []  # No duplicate render job on second tick

        # 2. Nightly video_render_pipeline expands legacy max_renders_per_run=6 to render remaining 11 of 12 slots
        with (
            patch("backend.app.core.timezone.datetime", _FakeDT10),
            patch("backend.app.services.jobs.handlers.datetime", _FakeDT10),
            patch("backend.app.api.renders.datetime", _FakeDT10),
        ):
            pipe_res = await handle_video_render_pipeline(
                "run_pipe_12",
                {"_account_id": acct_id, "max_renders_per_run": 6, "notify_telegram": False},
            )
        assert len(pipe_res["job_ids"]) == 11


@pytest.mark.asyncio
async def test_safe_mode_skips_expired_morning_slots_at_11pm_and_allows_grace_buffer(
    db_session: AsyncSession, tmp_path: Path
):
    from backend.app.models.models import Run, Schedule
    from backend.app.services.scheduler import app_scheduler, compute_previous_fire_time

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post(
            "/api/accounts",
            json={"name": "Safe Mode Acct", "publisher_provider": "zernio", "zernio_dispatch_mode": "app_schedule"},
            headers=headers,
        )
        assert c_res.status_code == 201
        acct_id = c_res.json()["id"]
        h2 = {**headers, "X-Account-Id": str(acct_id)}

        # Verify Safe Mode API defaults & update
        sm_get = await ac.get("/api/schedules/safe-mode", headers=h2)
        assert sm_get.status_code == 200
        assert sm_get.json() == {
            "enabled": True,
            "missed_grace_minutes": 10,
            "min_post_spacing_minutes": 15,
        }

        prod = Product(
            account_id=acct_id,
            name="Safe Spray",
            category="Beauty",
            folder_path=f"accounts/{acct_id}/clips/safe_spray",
            active=True,
        )
        db_session.add(prod)
        await db_session.flush()
        db_session.add(
            Clip(
                account_id=acct_id,
                product_id=prod.id,
                filename="c1.mp4",
                file_path=f"accounts/{acct_id}/clips/safe_spray/c1.mp4",
                status="usable",
                duration_seconds=5.0,
            )
        )
        vid_file = tmp_path / "safe_vid.mp4"
        vid_file.write_bytes(b"MP4_SAFE_TEST")
        rj = RenderJob(
            account_id=acct_id,
            product_id=prod.id,
            style_id="budol_find",
            title="Safe Spray",
            status="completed",
            output_path=str(vid_file),
        )
        db_session.add(rj)
        await db_session.flush()

        # 1) 11:00 PM late-activation scenario: morning slots 06:00..11:00 must ALL skip without editing or posting
        plan = Plan(account_id=acct_id, date="2026-11-28", status="approved", dry_run=False)
        db_session.add(plan)
        await db_session.flush()

        morning_slots: list[PlanSlot] = []
        for idx, tm in enumerate(["06:00", "07:00", "08:00", "09:00", "10:00", "11:00"]):
            sl = PlanSlot(
                account_id=acct_id,
                plan_id=plan.id,
                slot_index=idx,
                scheduled_time=tm,
                product_id=prod.id,
                hook_text=f"Morning hook {idx}",
                status="rendered" if idx >= 3 else "approved",
                render_id=rj.id if idx >= 3 else None,
            )
            db_session.add(sl)
            morning_slots.append(sl)
        await db_session.commit()
        morning_slot_ids = [sl.id for sl in morning_slots]
        prod_id = prod.id
        rj_id = rj.id
        plan_id = plan.id

        fake_2300 = datetime(2026, 11, 28, 23, 0, 0, tzinfo=ZoneInfo("Asia/Manila"))

        class _FakeDT23(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_2300 if tz is not None else fake_2300.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return datetime(2026, 11, 28, 15, 0, 0)

        with (
            patch("backend.app.core.timezone.datetime", _FakeDT23),
            patch("backend.app.services.jobs.handlers.datetime", _FakeDT23),
        ):
            res_11pm = await handle_app_slot_dispatcher("run_11pm", {"_account_id": acct_id})

        assert res_11pm["published_count"] == 0
        assert res_11pm["auto_edited_slots"] == []
        assert len(res_11pm["skipped_missed_slots"]) == 6
        db_session.expire_all()
        for sid in morning_slot_ids:
            refreshed = await db_session.get(PlanSlot, sid)
            assert refreshed is not None and refreshed.status == "skipped"

        # 2) Grace buffer test at 10:07 Manila (02:07 UTC):
        #    10:00 Manila (7m ago -> inside 10m buffer) MUST post;
        #    09:30 Manila (37m ago -> expired) MUST skip.
        post_ok = Post(
            account_id=acct_id,
            product_id=prod_id,
            render_id=rj_id,
            publish_provider="zernio",
            caption="In buffer post",
            media_url=str(vid_file),
            status="scheduled_app",
            scheduled_for=datetime(2026, 11, 28, 2, 0, 0),
        )
        post_old = Post(
            account_id=acct_id,
            product_id=prod_id,
            render_id=rj_id,
            publish_provider="zernio",
            caption="Expired post",
            media_url=str(vid_file),
            status="scheduled_app",
            scheduled_for=datetime(2026, 11, 28, 1, 30, 0),
        )
        db_session.add_all([post_ok, post_old])
        await db_session.commit()
        await db_session.refresh(post_ok)
        await db_session.refresh(post_old)
        post_ok_id = post_ok.id
        post_old_id = post_old.id

        fake_1007 = datetime(2026, 11, 28, 10, 7, 0, tzinfo=ZoneInfo("Asia/Manila"))

        class _FakeDT1007(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_1007 if tz is not None else fake_1007.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return datetime(2026, 11, 28, 2, 7, 0)

        with (
            patch("backend.app.core.timezone.datetime", _FakeDT1007),
            patch("backend.app.services.jobs.handlers.datetime", _FakeDT1007),
        ):
            res_buf = await handle_app_slot_dispatcher("run_buf_check", {"_account_id": acct_id})

        assert res_buf["published_count"] == 1
        assert res_buf["post_ids"] == [post_ok_id]
        assert res_buf["skipped_missed_posts"] == [post_old_id]

        db_session.expire_all()
        post_ok_ref = await db_session.get(Post, post_ok_id)
        old_ref = await db_session.get(Post, post_old_id)
        assert post_ok_ref is not None and post_ok_ref.status == "published"
        assert old_ref is not None and old_ref.status == "skipped"
        assert old_ref.publish_status_detail == "missed_window_skipped"

        # 3) Anti-burst spacing guard: 2 slots inside 10m window with min_post_spacing=15m -> max 1 posts now
        # Move post_ok_ref's posted_at out of spacing window first so only these 2 compete at 10:07
        post_ok_ref.posted_at = datetime(2026, 11, 28, 1, 0, 0)
        sl_a = PlanSlot(
            account_id=acct_id,
            plan_id=plan_id,
            slot_index=6,
            scheduled_time="10:02",
            product_id=prod_id,
            hook_text="Burst A",
            status="rendered",
            render_id=rj_id,
        )
        sl_b = PlanSlot(
            account_id=acct_id,
            plan_id=plan_id,
            slot_index=7,
            scheduled_time="10:04",
            product_id=prod_id,
            hook_text="Burst B",
            status="rendered",
            render_id=rj_id,
        )
        db_session.add_all([sl_a, sl_b])
        await db_session.commit()

        with (
            patch("backend.app.core.timezone.datetime", _FakeDT1007),
            patch("backend.app.services.jobs.handlers.datetime", _FakeDT1007),
        ):
            res_spacing = await handle_app_slot_dispatcher(
                "run_spacing",
                {"_account_id": acct_id, "max_posts_per_tick": 3, "min_post_spacing_minutes": 15},
            )
        assert res_spacing["published_count"] == 1
        assert res_spacing["spacing_deferred"] is True

        # 4) APScheduler cron late-fire guard: daily 01:00 cron triggered at 01:25 scheduled -> skipped; manual -> runs
        prev_fire = compute_previous_fire_time(
            "0 1 * * *",
            "Asia/Manila",
            now_dt=datetime(2026, 11, 28, 1, 25, 0, tzinfo=ZoneInfo("Asia/Manila")),
        )
        assert prev_fire is not None
        assert prev_fire.hour == 1 and prev_fire.minute == 0

        sched = await db_session.get(Schedule, f"acct_{acct_id}_daily_planner")
        assert sched is not None
        sched.cron_expression = "0 1 * * *"
        sched.enabled = True
        sched.timezone = "Asia/Manila"
        sched.settings_json = json.dumps({"safe_mode_skip_missed": True, "missed_grace_minutes": 10})
        await db_session.commit()

        fake_0125 = datetime(2026, 11, 28, 1, 25, 0, tzinfo=ZoneInfo("Asia/Manila"))

        class _FakeDT0125(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_0125 if tz is not None else fake_0125.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return datetime(2026, 11, 27, 17, 25, 0)

        handler_calls: list[str] = []

        async def _fake_daily_planner(run_id: str, cfg: dict):
            handler_calls.append(run_id)
            return {"ok": True}

        with (
            patch("backend.app.services.scheduler.datetime", _FakeDT0125),
            patch.dict(app_scheduler.job_registry, {"daily_planner": _fake_daily_planner}),
        ):
            skip_run_id = await app_scheduler.execute_job(sched.id, trigger_type="scheduled", account_id=acct_id)
            manual_run_id = await app_scheduler.execute_job(sched.id, trigger_type="manual", account_id=acct_id)

        assert handler_calls == [manual_run_id]
        db_session.expire_all()
        skip_run = await db_session.get(Run, skip_run_id)
        manual_run = await db_session.get(Run, manual_run_id)
        assert skip_run is not None and skip_run.status == "skipped"
        assert manual_run is not None and manual_run.status == "completed"

        # Verify PUT /api/schedules/safe-mode persists changes
        sm_put = await ac.put(
            "/api/schedules/safe-mode",
            json={"enabled": True, "missed_grace_minutes": 8, "min_post_spacing_minutes": 20},
            headers=h2,
        )
        assert sm_put.status_code == 200
        assert sm_put.json() == {"enabled": True, "missed_grace_minutes": 8, "min_post_spacing_minutes": 20}


@pytest.mark.asyncio
async def test_buffer_poster_sync_zernio_app_schedule_safe_mode_no_naive_aware_error(
    db_session: AsyncSession, tmp_path: Path
):
    """
    Regression test for Image 2 cron bug:
    handle_buffer_poster_sync in Zernio app_schedule mode must compare due_utc_naive vs missed_cutoff_utc
    cleanly without raising 'can't compare offset-naive and offset-aware datetimes'.
    """
    from backend.app.services.jobs.handlers import handle_buffer_poster_sync

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post(
            "/api/accounts",
            json={
                "name": "Poster Sync TZ",
                "publisher_provider": "zernio",
                "zernio_dispatch_mode": "app_schedule",
                "timezone": "Asia/Manila",
            },
            headers=headers,
        )
        assert c_res.status_code == 201
        acct_id = c_res.json()["id"]

        prod = Product(
            account_id=acct_id,
            name="Cooler Stand",
            category="Tech",
            folder_path=f"accounts/{acct_id}/clips/cooler",
            active=True,
        )
        db_session.add(prod)
        await db_session.flush()

        vid = tmp_path / "rendered_slot.mp4"
        vid.write_bytes(b"MP4_BYTES")
        rj = RenderJob(
            account_id=acct_id,
            product_id=prod.id,
            style_id="punchy_zoom",
            title="Cooler Stand",
            status="completed",
            output_path=str(vid),
        )
        db_session.add(rj)
        await db_session.flush()

        plan = Plan(account_id=acct_id, date="2026-12-01", status="approved", dry_run=False)
        db_session.add(plan)
        await db_session.flush()

        sl_expired = PlanSlot(
            account_id=acct_id,
            plan_id=plan.id,
            slot_index=0,
            scheduled_time="08:00",
            product_id=prod.id,
            status="rendered",
            render_id=rj.id,
        )
        sl_future = PlanSlot(
            account_id=acct_id,
            plan_id=plan.id,
            slot_index=1,
            scheduled_time="20:00",
            product_id=prod.id,
            status="rendered",
            render_id=rj.id,
        )
        db_session.add_all([sl_expired, sl_future])
        await db_session.commit()

        # Run at 12:00 Asia/Manila (04:00 UTC) -> 08:00 skipped, 20:00 queued as scheduled_app with 0 errors
        fake_noon = datetime(2026, 12, 1, 12, 0, 0, tzinfo=ZoneInfo("Asia/Manila"))

        class _FakeDTNoon(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_noon if tz is not None else fake_noon.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return datetime(2026, 12, 1, 4, 0, 0)

        with (
            patch("backend.app.core.timezone.datetime", _FakeDTNoon),
            patch("backend.app.services.jobs.handlers.datetime", _FakeDTNoon),
            patch("backend.app.services.publisher.service.datetime", _FakeDTNoon),
        ):
            res = await handle_buffer_poster_sync(
                "run_poster_sync_safe",
                {"_account_id": acct_id, "notify_telegram": False},
            )

        assert res["errors"] == []
        assert res["queued_count"] == 1
        assert len(res["post_ids"]) == 1
        db_session.expire_all()
        queued_post = await db_session.get(Post, res["post_ids"][0])
        assert queued_post is not None
        assert queued_post.status == "scheduled_app"
        assert queued_post.scheduled_for == datetime(2026, 12, 1, 12, 0, 0)  # 20:00 Manila == 12:00 UTC
