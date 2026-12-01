import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from backend.app.core.database import Base
from backend.app.core.migrations import ensure_schema
from backend.app.main import app
from backend.app.models.models import (
    AccountCredentialLink,
    Alias,
    Clip,
    Notification,
    Order,
    Plan,
    PlanSlot,
    Post,
    Product,
    RenderJob,
    Schedule,
)
from backend.app.services.account_config import get_setting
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
async def test_legacy_sqlite_migration_and_cross_account_uniqueness():
    """Verify legacy single-tenant SQLite tables migrate cleanly and allow per-account duplicates."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "legacy_autopilot.db"
        tmp_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")

        async with tmp_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE products (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name VARCHAR(128) NOT NULL UNIQUE,
                        category VARCHAR(64) NOT NULL DEFAULT 'General',
                        folder_path VARCHAR(255) NOT NULL UNIQUE,
                        commission_rate FLOAT NOT NULL DEFAULT 0.10,
                        margin_rate FLOAT NOT NULL DEFAULT 0.30,
                        target_demographic VARCHAR(255),
                        active BOOLEAN NOT NULL DEFAULT 1,
                        hook_ideas TEXT,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE aliases (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        product_id INTEGER,
                        raw_alias VARCHAR(255) NOT NULL UNIQUE,
                        normalized_alias VARCHAR(255) NOT NULL,
                        confidence FLOAT NOT NULL DEFAULT 1.0,
                        status VARCHAR(32) NOT NULL DEFAULT 'linked',
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE orders (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id VARCHAR(64) NOT NULL UNIQUE,
                        status_stage VARCHAR(64) NOT NULL DEFAULT 'unpaid',
                        product_id INTEGER,
                        product_name_raw VARCHAR(255) NOT NULL,
                        price FLOAT NOT NULL DEFAULT 0.0,
                        quantity INTEGER NOT NULL DEFAULT 1,
                        gmv FLOAT NOT NULL DEFAULT 0.0,
                        commission_rate FLOAT NOT NULL DEFAULT 0.10,
                        est_commission FLOAT,
                        actual_commission FLOAT,
                        settle_date_est VARCHAR(32),
                        settle_date_changes INTEGER NOT NULL DEFAULT 0,
                        is_shop_ads BOOLEAN NOT NULL DEFAULT 0,
                        matched_post_id INTEGER,
                        confidence FLOAT NOT NULL DEFAULT 1.0,
                        order_date VARCHAR(32),
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    CREATE TABLE plans (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        date VARCHAR(16) NOT NULL UNIQUE,
                        status VARCHAR(32) NOT NULL DEFAULT 'draft',
                        dry_run BOOLEAN NOT NULL DEFAULT 0,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO products (name, folder_path) VALUES ('Serum X', 'clips/serum_x')"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO aliases (product_id, raw_alias, normalized_alias) VALUES (1, 'Serum X Official', 'serum x official')"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO orders (order_id, product_id, product_name_raw, gmv) VALUES ('ORD-1001', 1, 'Serum X', 299.0)"
                )
            )
            await conn.execute(
                text("INSERT INTO plans (date, status) VALUES ('2026-11-20', 'approved')")
            )

        async with tmp_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await ensure_schema(tmp_engine)

        async with tmp_engine.begin() as conn:
            acct_row = (
                await conn.execute(text("SELECT id, name, is_default FROM accounts WHERE id = 1"))
            ).first()
            assert acct_row is not None
            assert acct_row[1] == "Main Account"
            assert bool(acct_row[2]) is True

            # Legacy rows retain data and default to account_id = 1
            prod_acct = (
                await conn.execute(text("SELECT account_id, name FROM products WHERE id = 1"))
            ).first()
            assert prod_acct == (1, "Serum X")

            # Same identifiers must be insertable for Account #2 after table rebuild
            await conn.execute(
                text(
                    "INSERT INTO products (account_id, name, folder_path) VALUES (2, 'Serum X', 'clips/serum_x')"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO aliases (account_id, product_id, raw_alias, normalized_alias) VALUES (2, 2, 'Serum X Official', 'serum x official')"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO orders (account_id, order_id, product_id, product_name_raw, gmv) VALUES (2, 'ORD-1001', 2, 'Serum X', 450.0)"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO plans (account_id, date, status) VALUES (2, '2026-11-20', 'approved')"
                )
            )

            p_count = (await conn.execute(text("SELECT COUNT(*) FROM products"))).scalar()
            o_count = (await conn.execute(text("SELECT COUNT(*) FROM orders"))).scalar()
            assert p_count == 2
            assert o_count == 2

        await tmp_engine.dispose()


@pytest.mark.asyncio
async def test_account_crud_schedules_and_delete_guard(db_session: AsyncSession):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)

        # List accounts -> Main Account #1 present
        list_res = await ac.get("/api/accounts")
        assert list_res.status_code == 200
        accts = list_res.json()["accounts"]
        assert len(accts) == 1
        assert accts[0]["id"] == 1
        assert accts[0]["is_default"] is True

        # Cannot delete default Account #1
        del_main = await ac.delete("/api/accounts/1", headers=headers)
        assert del_main.status_code == 400

        # Create Account #2 with schedules enabled
        create_res = await ac.post(
            "/api/accounts",
            json={
                "name": "Beauty Finds PH",
                "handle": "@beautyfinds",
                "color": "#ec4899",
                "notes": "Skincare vertical",
                "enable_schedules": True,
            },
            headers=headers,
        )
        assert create_res.status_code == 201
        acct2 = create_res.json()
        acct2_id = acct2["id"]
        assert acct2_id == 2
        assert acct2["name"] == "Beauty Finds PH"
        assert acct2["handle"] == "@beautyfinds"
        assert acct2["is_default"] is False

        # Schedules created specifically for Account #2
        sched_res = await ac.get(
            "/api/schedules",
            headers={"X-Account-Id": str(acct2_id)},
        )
        assert sched_res.status_code == 200
        scheds = sched_res.json()
        assert len(scheds) >= 10
        assert all(s["account_id"] == acct2_id for s in scheds)
        assert any(s["id"] == f"acct_{acct2_id}_daily_planner" for s in scheds)

        # Update Account #2
        patch_res = await ac.patch(
            f"/api/accounts/{acct2_id}",
            json={"name": "Beauty Studio PH", "handle": "@beautystudio.ph"},
            headers=headers,
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["name"] == "Beauty Studio PH"

        # Delete Account #2 cleanly
        del_res = await ac.delete(f"/api/accounts/{acct2_id}", headers=headers)
        assert del_res.status_code == 200

        remaining_scheds = (
            await db_session.execute(select(Schedule).where(Schedule.account_id == acct2_id))
        ).scalars().all()
        assert len(remaining_scheds) == 0


@pytest.mark.asyncio
async def test_copy_merge_and_single_service_override_isolation(db_session: AsyncSession):
    """Copy credentials from Account #1 -> Account #2, then override only Google Drive on #2."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        h1 = {**headers, "X-Account-Id": "1"}

        # Seed Account #1 credentials across multiple services
        res_buf = await ac.put(
            "/api/settings/BUFFER_ACCESS_TOKEN",
            json={"value": "buf_acct1_token_9999", "is_secret": True},
            headers=h1,
        )
        assert res_buf.status_code == 200

        res_drive_sa = await ac.put(
            "/api/settings/GOOGLE_DRIVE_SERVICE_ACCOUNT",
            json={"value": '{"client_email":"acct1@proj.iam.gserviceaccount.com"}', "is_secret": True},
            headers=h1,
        )
        assert res_drive_sa.status_code == 200

        res_drive_fid = await ac.put(
            "/api/settings/GOOGLE_DRIVE_FOLDER_ID",
            json={"value": "folder_acct1_orig", "is_secret": False},
            headers=h1,
        )
        assert res_drive_fid.status_code == 200

        res_gem = await ac.put(
            "/api/settings/GEMINI_API_KEY",
            json={"value": "gem_acct1_key_1111", "is_secret": True},
            headers=h1,
        )
        assert res_gem.status_code == 200

        # Create Account #2 merging copy of buffer, google_drive, gemini from Account #1
        c_res = await ac.post(
            "/api/accounts",
            json={
                "name": "Tech Deals PH",
                "merge_from_account_id": 1,
                "merge_services": ["buffer", "google_drive", "gemini"],
                "merge_mode": "copy",
            },
            headers=headers,
        )
        assert c_res.status_code == 201
        acct2_id = c_res.json()["id"]
        h2 = {**headers, "X-Account-Id": str(acct2_id)}

        # Verify Account #2 copied secrets, while GOOGLE_DRIVE_FOLDER_ID remains strictly account-exclusive
        assert await vault_service.get_secret(db_session, "BUFFER_ACCESS_TOKEN", account_id=acct2_id) == "buf_acct1_token_9999"
        assert "acct1@proj.iam.gserviceaccount.com" in (
            await vault_service.get_secret(db_session, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=acct2_id) or ""
        )
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=acct2_id) is None
        assert await vault_service.get_secret(db_session, "GEMINI_API_KEY", account_id=acct2_id) == "gem_acct1_key_1111"

        # Now change ONLY Google Drive credentials on Account #2
        upd_sa = await ac.put(
            "/api/settings/GOOGLE_DRIVE_SERVICE_ACCOUNT",
            json={"value": '{"client_email":"acct2@proj.iam.gserviceaccount.com"}', "is_secret": True},
            headers=h2,
        )
        assert upd_sa.status_code == 200
        upd_fid = await ac.put(
            "/api/settings/GOOGLE_DRIVE_FOLDER_ID",
            json={"value": "folder_acct2_custom", "is_secret": False},
            headers=h2,
        )
        assert upd_fid.status_code == 200

        db_session.expire_all()
        # Account #2 has custom Google Drive, while Buffer & Gemini stayed intact
        assert "acct2@proj.iam.gserviceaccount.com" in (
            await vault_service.get_secret(db_session, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=acct2_id) or ""
        )
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=acct2_id) == "folder_acct2_custom"
        assert await vault_service.get_secret(db_session, "BUFFER_ACCESS_TOKEN", account_id=acct2_id) == "buf_acct1_token_9999"
        assert await vault_service.get_secret(db_session, "GEMINI_API_KEY", account_id=acct2_id) == "gem_acct1_key_1111"

        # Account #1's Google Drive was NOT altered
        assert "acct1@proj.iam.gserviceaccount.com" in (
            await vault_service.get_secret(db_session, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=1) or ""
        )
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=1) == "folder_acct1_orig"


@pytest.mark.asyncio
async def test_link_merge_live_sync_and_copy_on_write_detachment(db_session: AsyncSession):
    """Link merge tracks source until single service overridden on target (copy-on-write detach)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        h1 = {**headers, "X-Account-Id": "1"}

        await ac.put(
            "/api/settings/BUFFER_ACCESS_TOKEN",
            json={"value": "buf_shared_v1", "is_secret": True},
            headers=h1,
        )
        await ac.put(
            "/api/settings/GOOGLE_DRIVE_SERVICE_ACCOUNT",
            json={"value": '{"client_email":"shared1@proj.iam"}', "is_secret": True},
            headers=h1,
        )
        await ac.put(
            "/api/settings/GOOGLE_DRIVE_FOLDER_ID",
            json={"value": "shared_drive_1", "is_secret": False},
            headers=h1,
        )
        await ac.put(
            "/api/settings/GEMINI_API_KEY",
            json={"value": "gem_shared_1", "is_secret": True},
            headers=h1,
        )

        # Create Account #2 blank, set its own Cloudinary first
        c2 = await ac.post("/api/accounts", json={"name": "Linked Store"}, headers=headers)
        assert c2.status_code == 201
        acct2_id = c2.json()["id"]
        h2 = {**headers, "X-Account-Id": str(acct2_id)}

        await ac.put(
            "/api/settings/CLOUDINARY_CLOUD_NAME",
            json={"value": "acct2_own_cloud", "is_secret": False},
            headers=h2,
        )
        await ac.put(
            "/api/settings/CLOUDINARY_CLOUD_NAME",
            json={"value": "acct1_cloud_should_not_overwrite", "is_secret": False},
            headers=h1,
        )

        # Link merge with only_missing=True -> cloudinary skipped, others linked live to #1
        m_res = await ac.post(
            f"/api/accounts/{acct2_id}/merge-credentials",
            json={
                "source_account_id": 1,
                "services": ["buffer", "cloudinary", "google_drive", "gemini"],
                "mode": "link",
                "only_missing": True,
            },
            headers=headers,
        )
        assert m_res.status_code == 200
        body = m_res.json()
        assert "buffer" in body["merged_services"]
        assert "google_drive" in body["merged_services"]
        assert "gemini" in body["merged_services"]
        assert "cloudinary" in body["skipped_services"]

        db_session.expire_all()
        assert await get_setting(db_session, "CLOUDINARY_CLOUD_NAME", account_id=acct2_id) == "acct2_own_cloud"
        assert await vault_service.get_secret(db_session, "BUFFER_ACCESS_TOKEN", account_id=acct2_id) == "buf_shared_v1"

        # Update Buffer token on Account #1 -> Account #2 sees live update
        await ac.put(
            "/api/settings/BUFFER_ACCESS_TOKEN",
            json={"value": "buf_shared_v2_live", "is_secret": True},
            headers=h1,
        )
        db_session.expire_all()
        assert await vault_service.get_secret(db_session, "BUFFER_ACCESS_TOKEN", account_id=acct2_id) == "buf_shared_v2_live"

        # Setting Account #2's own GOOGLE_DRIVE_FOLDER_ID keeps its shared credential link intact
        await ac.put(
            "/api/settings/GOOGLE_DRIVE_FOLDER_ID",
            json={"value": "acct2_override_folder", "is_secret": False},
            headers=h2,
        )
        db_session.expire_all()
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=acct2_id) == "acct2_override_folder"
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=1) == "shared_drive_1"

        status_mid = await ac.get(f"/api/accounts/{acct2_id}/credentials/status")
        assert status_mid.status_code == 200
        svc_mid = {s["service"]: s for s in status_mid.json()["services"]}
        assert svc_mid["google_drive"]["ownership"] == "linked"
        assert svc_mid["google_drive"]["summary"] == "Folder: acct2_override_folder"

        # Override GOOGLE_DRIVE_SERVICE_ACCOUNT on Account #2 -> auto-detaches ONLY google_drive link
        await ac.put(
            "/api/settings/GOOGLE_DRIVE_SERVICE_ACCOUNT",
            json={"value": '{"client_email":"acct2_own@proj.iam"}', "is_secret": True},
            headers=h2,
        )
        db_session.expire_all()
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=acct2_id) == "acct2_override_folder"
        assert await get_setting(db_session, "GOOGLE_DRIVE_FOLDER_ID", account_id=1) == "shared_drive_1"

        status_res = await ac.get(f"/api/accounts/{acct2_id}/credentials/status")
        assert status_res.status_code == 200
        svc_map = {s["service"]: s for s in status_res.json()["services"]}
        assert svc_map["google_drive"]["ownership"] == "own"
        assert svc_map["google_drive"]["linked_from_account_id"] is None
        assert svc_map["buffer"]["ownership"] == "linked"
        assert svc_map["gemini"]["ownership"] == "linked"

        # Explicit unlink of buffer preserves its current copied value as own credential
        un_res = await ac.post(
            f"/api/accounts/{acct2_id}/credentials/buffer/unlink",
            json={"keep_copy": True},
            headers=headers,
        )
        assert un_res.status_code == 200
        assert await vault_service.get_secret(db_session, "BUFFER_ACCESS_TOKEN", account_id=acct2_id) == "buf_shared_v2_live"
        links_left = (
            await db_session.execute(
                select(AccountCredentialLink).where(
                    AccountCredentialLink.account_id == acct2_id,
                    AccountCredentialLink.service == "buffer",
                )
            )
        ).scalars().all()
        assert len(links_left) == 0

        # Delete gemini credentials on Account #2 -> does NOT remove Account #1's gemini
        clr_res = await ac.delete(
            f"/api/accounts/{acct2_id}/credentials/gemini",
            headers=headers,
        )
        assert clr_res.status_code == 200
        db_session.expire_all()
        assert await vault_service.get_secret(db_session, "GEMINI_API_KEY", account_id=acct2_id) is None
        assert await vault_service.get_secret(db_session, "GEMINI_API_KEY", account_id=1) == "gem_shared_1"


@pytest.mark.asyncio
async def test_per_account_data_analytics_planner_and_reset_isolation(db_session: AsyncSession):
    """Products, clips, orders, analytics, planner, notifications & reset are isolated per account."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c2 = await ac.post("/api/accounts", json={"name": "Second Creator"}, headers=headers)
        assert c2.status_code == 201
        acct2_id = c2.json()["id"]

        today_str = datetime.utcnow().strftime("%Y-%m-%d")

        # Seed Account #1 data
        p1 = Product(account_id=1, name="Fan Pro", category="Tech", folder_path="clips/fan_pro", active=True)
        p2 = Product(account_id=acct2_id, name="Lip Tint", category="Beauty", folder_path="accounts/2/clips/lip_tint", active=True)
        db_session.add_all([p1, p2])
        await db_session.flush()

        for i in range(4):
            db_session.add(
                Clip(account_id=1, product_id=p1.id, filename=f"c{i}.mp4", file_path=f"clips/fan_pro/c{i}.mp4", status="usable", duration_seconds=5.0)
            )
            db_session.add(
                Clip(account_id=acct2_id, product_id=p2.id, filename=f"c{i}.mp4", file_path=f"accounts/{acct2_id}/clips/lip_tint/c{i}.mp4", status="usable", duration_seconds=5.0)
            )

        db_session.add_all([
            Order(account_id=1, order_id="ORD-A1", product_id=p1.id, product_name_raw="Fan Pro", gmv=1000.0, est_commission=100.0, actual_commission=100.0, status_stage="settled", order_date=today_str),
            Order(account_id=acct2_id, order_id="ORD-A2-1", product_id=p2.id, product_name_raw="Lip Tint", gmv=250.0, est_commission=25.0, actual_commission=25.0, status_stage="settled", order_date=today_str),
            Order(account_id=acct2_id, order_id="ORD-A2-2", product_id=p2.id, product_name_raw="Lip Tint", gmv=350.0, est_commission=35.0, actual_commission=35.0, status_stage="settled", order_date=today_str),
            Post(account_id=1, product_id=p1.id, caption="Fan #1", mode="queue", status="published"),
            Post(account_id=acct2_id, product_id=p2.id, caption="Lip #2", mode="queue", status="ready_to_post"),
            Notification(account_id=1, title="Alert Acct 1", message="Msg 1"),
            Notification(account_id=acct2_id, title="Alert Acct 2", message="Msg 2"),
        ])
        await db_session.commit()

        # Catalog isolation
        cat1 = await ac.get("/api/catalog/products", headers={"X-Account-Id": "1"})
        cat2 = await ac.get("/api/catalog/products", headers={"X-Account-Id": str(acct2_id)})
        assert [x["name"] for x in cat1.json()] == ["Fan Pro"]
        assert [x["name"] for x in cat2.json()] == ["Lip Tint"]

        # Orders isolation
        ord1 = await ac.get("/api/orders", headers={"X-Account-Id": "1"})
        ord2 = await ac.get("/api/orders", headers={"X-Account-Id": str(acct2_id)})
        assert ord1.json()["total"] == 1
        assert ord2.json()["total"] == 2

        # Analytics overview isolation
        an1 = await ac.get("/api/analytics/overview", headers={"X-Account-Id": "1"})
        an2 = await ac.get("/api/analytics/overview", headers={"X-Account-Id": str(acct2_id)})
        assert an1.json()["total_gmv"] == pytest.approx(1000.0)
        assert an2.json()["total_gmv"] == pytest.approx(600.0)
        assert an1.json()["total_orders"] == 1
        assert an2.json()["total_orders"] == 2

        # Cross-account comparison endpoint
        cmp_res = await ac.get("/api/accounts/overview-compare")
        assert cmp_res.status_code == 200
        by_id = {row["id"]: row for row in cmp_res.json()["accounts"]}
        assert by_id[1]["total_gmv"] == pytest.approx(1000.0)
        assert by_id[acct2_id]["total_gmv"] == pytest.approx(600.0)

        # Planner isolation on the same date
        pl1 = await ac.get(f"/api/planner/today?date={today_str}", headers={"X-Account-Id": "1"})
        pl2 = await ac.get(f"/api/planner/today?date={today_str}", headers={"X-Account-Id": str(acct2_id)})
        assert pl1.status_code == 200
        assert pl2.status_code == 200
        assert pl1.json()["plan_id"] != pl2.json()["plan_id"]
        assert all(s["product_name"] == "Fan Pro" for s in pl1.json()["slots"] if s["product_id"])
        assert all(s["product_name"] == "Lip Tint" for s in pl2.json()["slots"] if s["product_id"])

        # Notifications isolation
        n1 = await ac.get("/api/notifications", headers={"X-Account-Id": "1"})
        n2 = await ac.get("/api/notifications", headers={"X-Account-Id": str(acct2_id)})
        assert [i["title"] for i in n1.json()["items"]] == ["Alert Acct 1"]
        assert [i["title"] for i in n2.json()["items"]] == ["Alert Acct 2"]

        # Reset-data on Account #2 must NOT delete Account #1 posts/plans
        rst = await ac.post(
            "/api/settings/reset-data",
            headers={**headers, "X-Account-Id": str(acct2_id)},
        )
        assert rst.status_code == 200

        db_session.expire_all()
        p1_posts = (await db_session.execute(select(Post).where(Post.account_id == 1))).scalars().all()
        p2_posts = (await db_session.execute(select(Post).where(Post.account_id == acct2_id))).scalars().all()
        assert len(p1_posts) == 1
        assert len(p2_posts) == 0


@pytest.mark.asyncio
async def test_google_drive_folder_isolation_with_shared_credentials(db_session: AsyncSession, monkeypatch):
    """Sharing GOOGLE_DRIVE_SERVICE_ACCOUNT must never share or cross-sync GOOGLE_DRIVE_FOLDER_ID."""
    from pathlib import Path
    from unittest.mock import AsyncMock
    from backend.app.services.storage.sync import storage_sync_service

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        h1 = {**headers, "X-Account-Id": "1"}

        await ac.put(
            "/api/settings/GOOGLE_DRIVE_SERVICE_ACCOUNT",
            json={"value": '{"client_email":"shared-sa@proj.iam.gserviceaccount.com","private_key":"k"}', "is_secret": True},
            headers=h1,
        )
        await ac.put(
            "/api/settings/GOOGLE_DRIVE_FOLDER_ID",
            json={"value": "FOLDER_ACCT_1", "is_secret": False},
            headers=h1,
        )

        # Account #2 links google_drive from Account #1; Account #3 copies google_drive from Account #1
        c2 = await ac.post(
            "/api/accounts",
            json={"name": "Acct 2 Linked", "merge_from_account_id": 1, "merge_services": ["google_drive"], "merge_mode": "link"},
            headers=headers,
        )
        c3 = await ac.post(
            "/api/accounts",
            json={"name": "Acct 3 Copied", "merge_from_account_id": 1, "merge_services": ["google_drive"], "merge_mode": "copy"},
            headers=headers,
        )
        assert c2.status_code == 201 and c3.status_code == 201
        acct2_id = c2.json()["id"]
        acct3_id = c3.json()["id"]

        # Neither Account #2 nor Account #3 should inherit Account #1's folder ID in /api/settings
        s2 = {r["key"]: r["value"] for r in (await ac.get("/api/settings", headers={**headers, "X-Account-Id": str(acct2_id)})).json()}
        s3 = {r["key"]: r["value"] for r in (await ac.get("/api/settings", headers={**headers, "X-Account-Id": str(acct3_id)})).json()}
        assert "GOOGLE_DRIVE_FOLDER_ID" not in s2
        assert "GOOGLE_DRIVE_FOLDER_ID" not in s3
        assert "GOOGLE_DRIVE_SERVICE_ACCOUNT" in s2
        assert "GOOGLE_DRIVE_SERVICE_ACCOUNT" in s3

        # Set a distinct Drive folder on Account #2 via /api/settings/credentials/save (keeps link alive)
        save2 = await ac.post(
            "/api/settings/credentials/save",
            json={"service": "google_drive", "secrets": {}, "settings": {"GOOGLE_DRIVE_FOLDER_ID": "https://drive.google.com/drive/folders/FOLDER_ACCT_2?usp=sharing"}},
            headers={**headers, "X-Account-Id": str(acct2_id)},
        )
        assert save2.status_code == 200

        # Mock Drive API calls and verify sync_now scopes each account strictly to its own folder
        seen_folders: list[str] = []

        async def fake_list(sa_info, root_folder_id):
            seen_folders.append(root_folder_id)
            return [{"folder_id": f"sub_{root_folder_id}", "folder_name": f"Prod_{root_folder_id}", "clips": [{"id": f"clip_{root_folder_id}", "name": "demo.mp4"}]}]

        async def fake_download(sa_info, file_id, dest_path: Path):
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_path.write_bytes(b"fake-video-bytes")
            return dest_path

        monkeypatch.setattr("backend.app.services.storage.drive_api.list_drive_subfolders_and_clips", fake_list)
        monkeypatch.setattr("backend.app.services.storage.drive_api.download_file_from_drive", fake_download)
        monkeypatch.setattr("backend.app.services.catalog.service.catalog_service.scan_clips_directory", AsyncMock(return_value={}))

        res3 = await storage_sync_service.sync_now(account_id=acct3_id)
        assert res3["status"] == "local_only"
        assert seen_folders == []

        res1 = await storage_sync_service.sync_now(account_id=1)
        res2 = await storage_sync_service.sync_now(account_id=acct2_id)
        assert res1["ok"] is True and res2["ok"] is True
        assert seen_folders == ["FOLDER_ACCT_1", "FOLDER_ACCT_2"]
        assert (storage_sync_service.local.root / "clips" / "Prod_FOLDER_ACCT_1" / "demo.mp4").exists()
        assert (storage_sync_service.local.root / f"accounts/{acct2_id}/clips" / "Prod_FOLDER_ACCT_2" / "demo.mp4").exists()
        assert not (storage_sync_service.local.root / f"accounts/{acct2_id}/clips" / "Prod_FOLDER_ACCT_1").exists()


@pytest.mark.asyncio
async def test_drive_sync_downloads_all_clips_and_prune_missing_cleans_stale_folders(
    db_session: AsyncSession, monkeypatch
):
    """Drive sync must download ALL clips (not cap at 5), and prune_missing safely cleans stale folders."""
    from pathlib import Path
    from unittest.mock import AsyncMock
    from backend.app.services.storage.sync import storage_sync_service

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        await ac.put(
            "/api/settings/GOOGLE_DRIVE_SERVICE_ACCOUNT",
            json={"value": '{"client_email":"sa@proj.iam.gserviceaccount.com","private_key":"k"}', "is_secret": True},
            headers={**headers, "X-Account-Id": "1"},
        )
        c2 = await ac.post(
            "/api/accounts",
            json={"name": "Clean Mirror Acct", "merge_from_account_id": 1, "merge_services": ["google_drive"], "merge_mode": "link"},
            headers=headers,
        )
        assert c2.status_code == 201
        acct2_id = c2.json()["id"]

        await ac.put(
            "/api/settings/GOOGLE_DRIVE_FOLDER_ID",
            json={"value": "FOLDER_ONLY_SEA_MAKEUP", "is_secret": False},
            headers={**headers, "X-Account-Id": str(acct2_id)},
        )

        # Simulate stale folders from Account #1 previously left inside accounts/2/clips/
        acct1_dir = storage_sync_service.local.root / "clips" / "KEEP_ACCT1_PRODUCT"
        acct1_dir.mkdir(parents=True, exist_ok=True)
        (acct1_dir / "a1.mp4").write_bytes(b"a1")

        stale_dir = storage_sync_service.local.root / f"accounts/{acct2_id}/clips" / "OLD_SHARED_PRODUCT"
        stale_dir.mkdir(parents=True, exist_ok=True)
        (stale_dir / "old.mp4").write_bytes(b"old")

        stale_prod = Product(
            account_id=acct2_id,
            name="OLD SHARED PRODUCT",
            category="General",
            folder_path=f"accounts/{acct2_id}/clips/OLD_SHARED_PRODUCT",
            active=True,
        )
        db_session.add(stale_prod)
        await db_session.flush()
        db_session.add(
            Clip(
                account_id=acct2_id,
                product_id=stale_prod.id,
                filename="old.mp4",
                file_path=f"accounts/{acct2_id}/clips/OLD_SHARED_PRODUCT/old.mp4",
                status="usable",
            )
        )
        await db_session.commit()

        # Drive returns 8 clips in the real product folder (must download ALL 8, not 5)
        async def fake_list(sa_info, root_folder_id):
            return [
                {
                    "folder_id": "sub_sea",
                    "folder_name": "Sea Makeup Prime and Set Setting Spray",
                    "clips": [{"id": f"cid_{i}", "name": f"clip_{i}.mp4"} for i in range(8)],
                }
            ]

        async def fake_download(sa_info, file_id, dest_path: Path):
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_path.write_bytes(b"video")
            return dest_path

        monkeypatch.setattr("backend.app.services.storage.drive_api.list_drive_subfolders_and_clips", fake_list)
        monkeypatch.setattr("backend.app.services.storage.drive_api.download_file_from_drive", fake_download)
        monkeypatch.setattr("backend.app.services.catalog.service.catalog_service.scan_clips_directory", AsyncMock(return_value={}))

        res = await storage_sync_service.sync_now(account_id=acct2_id, prune_missing=True)
        assert res["ok"] is True
        assert res["synced"] == 8
        assert "OLD_SHARED_PRODUCT" in res["pruned_folders"]

        valid_dir = storage_sync_service.local.root / f"accounts/{acct2_id}/clips" / "Sea Makeup Prime and Set Setting Spray"
        assert len(list(valid_dir.glob("*.mp4"))) == 8
        assert not stale_dir.exists()
        assert acct1_dir.exists()

        db_session.expire_all()
        rem_prods = (await db_session.execute(select(Product).where(Product.account_id == acct2_id))).scalars().all()
        assert rem_prods == []
