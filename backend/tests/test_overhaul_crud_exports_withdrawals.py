import io
import json
import zipfile
from datetime import datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.timezone import get_account_timezone_name
from backend.app.main import app
from backend.app.models.models import (
    Alias,
    DataBackup,
    Notification,
    Order,
    Plan,
    PlanSlot,
    Post,
    Product,
    RenderJob,
    Withdrawal,
)
from backend.app.services.jobs.handlers import (
    handle_app_slot_dispatcher,
    handle_nightly_orders_sync,
    handle_nightly_reminder,
)
from backend.app.services.notifications import templates
from backend.app.services.vault import vault_service
from bot.handlers import BotHandler


async def _login(ac: AsyncClient) -> dict[str, str]:
    await ac.post(
        "/api/auth/login",
        json={"username": "admin", "password": "MyStrongSecurePassword!2026"},
    )
    res = await ac.post(
        "/api/auth/login",
        json={"username": "admin", "password": "MyStrongSecurePassword!2026"},
    )
    csrf = res.cookies.get("autopilot_csrf") or ""
    return {"X-CSRF-Token": csrf}


@pytest.mark.asyncio
async def test_timezones_and_optional_feature_flags_isolation(db_session: AsyncSession):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post(
            "/api/accounts",
            json={"name": "Tokyo Account", "publisher_provider": "zernio"},
            headers=headers,
        )
        assert c_res.status_code == 201
        acct2_id = c_res.json()["id"]
        h2 = {**headers, "X-Account-Id": str(acct2_id)}

        # Supported timezones endpoint
        tz_res = await ac.get("/api/settings/timezones", headers=h2)
        assert tz_res.status_code == 200
        tz_ids = [t["id"] for t in tz_res.json()["timezones"]]
        assert "Asia/Manila" in tz_ids
        assert "Asia/Tokyo" in tz_ids

        # Update TIMEZONE scoped to acct2 only
        u_tz = await ac.put(
            "/api/settings/TIMEZONE",
            json={"value": "Asia/Tokyo", "is_secret": False},
            headers=h2,
        )
        assert u_tz.status_code == 200
        assert await get_account_timezone_name(db_session, acct2_id) == "Asia/Tokyo"
        assert await get_account_timezone_name(db_session, 1) == "Asia/Manila"

        # Optional feature flags toggle & cross-account isolation
        f1_before = await ac.get("/api/settings/features", headers=headers)
        assert f1_before.status_code == 200
        assert f1_before.json()["features"]["feature_withdrawal_tracker"] is False
        assert f1_before.json()["features"]["feature_telegram_exports"] is True

        upd1 = await ac.put(
            "/api/settings/features",
            json={"features": {"feature_withdrawal_tracker": True}},
            headers=headers,
        )
        assert upd1.status_code == 200 and upd1.json()["features"]["feature_withdrawal_tracker"] is True

        upd2 = await ac.put(
            "/api/settings/features",
            json={"features": {"feature_telegram_exports": False}},
            headers=h2,
        )
        assert upd2.status_code == 200
        assert upd2.json()["features"]["feature_withdrawal_tracker"] is False
        assert upd2.json()["features"]["feature_telegram_exports"] is False

        f1_after = await ac.get("/api/settings/features", headers=headers)
        assert f1_after.json()["features"]["feature_withdrawal_tracker"] is True
        assert f1_after.json()["features"]["feature_telegram_exports"] is True


@pytest.mark.asyncio
async def test_full_crud_orders_aliases_posts_renders_plans_notifications_withdrawals(db_session: AsyncSession):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)

        c_res = await ac.post(
            "/api/accounts",
            json={"name": "CRUD Shop", "publisher_provider": "zernio"},
            headers=headers,
        )
        acct_id = c_res.json()["id"]
        h = {**headers, "X-Account-Id": str(acct_id)}

        # 1. Product + Alias CRUD
        prod = Product(
            account_id=acct_id,
            name="Studio Desk Light",
            category="Lighting",
            folder_path=f"accounts/{acct_id}/clips/light",
            active=True,
        )
        db_session.add(prod)
        await db_session.commit()
        await db_session.refresh(prod)

        a_create = await ac.post(
            "/api/catalog/aliases",
            json={"raw_alias": "Desk Lamp RGB", "product_id": prod.id},
            headers=h,
        )
        assert a_create.status_code == 200
        alias_id = a_create.json()["id"]

        a_patch = await ac.patch(
            f"/api/catalog/aliases/{alias_id}",
            json={"raw_alias": "Studio Desk Light v2", "status": "linked"},
            headers=h,
        )
        assert a_patch.status_code == 200
        assert a_patch.json()["raw_alias"] == "Studio Desk Light v2"

        a_del = await ac.delete(f"/api/catalog/aliases/{alias_id}", headers=h)
        assert a_del.status_code == 200
        assert (await db_session.get(Alias, alias_id)) is None

        # 2. Orders CRUD + cancelled exclusion in summary
        o1 = await ac.post(
            "/api/orders",
            json={
                "order_id": "ORD-SETTLED-1",
                "product_id": prod.id,
                "product_name_raw": prod.name,
                "gmv": 1000.0,
                "est_commission": 100.0,
                "actual_commission": 100.0,
                "status_stage": "settled",
                "order_date": "2026-11-27",
            },
            headers=h,
        )
        o2 = await ac.post(
            "/api/orders",
            json={
                "order_id": "ORD-CANCELLED-1",
                "product_id": prod.id,
                "product_name_raw": prod.name,
                "gmv": 5000.0,
                "est_commission": 500.0,
                "actual_commission": 500.0,
                "status_stage": "cancelled",
                "order_date": "2026-11-27",
            },
            headers=h,
        )
        assert o1.status_code in (200, 201)
        assert o2.status_code in (200, 201)
        o1_id = o1.json()["id"]
        o2_id = o2.json()["id"]

        sum_res = await ac.get("/api/orders/summary", headers=h)
        assert sum_res.status_code == 200
        sum_data = sum_res.json()
        assert sum_data["total_gmv"] == 1000.0
        assert sum_data["total_settled_commission"] == 100.0
        assert sum_data["total_est_commission"] == 100.0
        assert sum_data["total_orders"] == 2

        o_upd = await ac.patch(
            f"/api/orders/{o1_id}",
            json={"gmv": 1250.0, "actual_commission": 125.0},
            headers=h,
        )
        assert o_upd.status_code == 200
        assert o_upd.json()["gmv"] == 1250.0

        o_del = await ac.delete(f"/api/orders/{o2_id}", headers=h)
        assert o_del.status_code == 200
        assert (await db_session.get(Order, o2_id)) is None

        # 3. Plans list/delete & Renders delete & Posts PATCH/DELETE (FK-safe)
        plan = Plan(account_id=acct_id, date="2026-11-20", status="draft", dry_run=False)
        db_session.add(plan)
        await db_session.flush()
        slot = PlanSlot(
            account_id=acct_id,
            plan_id=plan.id,
            slot_index=0,
            scheduled_time="09:00",
            product_id=prod.id,
            status="approved",
        )
        render = RenderJob(
            account_id=acct_id,
            product_id=prod.id,
            style_id="punchy_zoom",
            title="Desk Light Render",
            status="completed",
        )
        db_session.add_all([slot, render])
        await db_session.flush()
        post = Post(
            account_id=acct_id,
            product_id=prod.id,
            render_id=render.id,
            caption="Original caption",
            hook_style="Problem-Agitation",
            status="ready_to_post",
            mode="queue",
        )
        notif = Notification(account_id=acct_id, title="Test Alert", message="Check me", level="info")
        db_session.add_all([post, notif])
        await db_session.commit()
        await db_session.refresh(post)
        await db_session.refresh(render)
        await db_session.refresh(notif)
        post_id = post.id
        render_id = render.id
        plan_id = plan.id
        notif_id = notif.id

        p_patch = await ac.patch(
            f"/api/posts/{post_id}",
            json={"caption": "Updated Taglish caption", "external_link": "https://tiktok.com/@test/video/1"},
            headers=h,
        )
        assert p_patch.status_code == 200
        assert p_patch.json()["caption"] == "Updated Taglish caption"

        # Delete post and verify FK safety (render remains, order doesn't crash)
        p_del = await ac.delete(f"/api/posts/{post_id}", headers=h)
        assert p_del.status_code == 200

        # Delete render
        r_del = await ac.delete(f"/api/renders/{render_id}", headers=h)
        assert r_del.status_code == 200
        db_session.expire_all()
        assert (await db_session.get(RenderJob, render_id)) is None

        # List & delete historical plan
        plans_list = await ac.get("/api/planner/plans", headers=h)
        assert plans_list.status_code == 200
        assert any(p["id"] == plan_id for p in plans_list.json()["items"])

        plan_del = await ac.delete(f"/api/planner/plans/{plan_id}", headers=h)
        assert plan_del.status_code == 200

        # Delete notification
        n_del = await ac.delete(f"/api/notifications/{notif_id}", headers=h)
        assert n_del.status_code == 200

        # 4. Withdrawals CRUD + Summary
        w_res = await ac.post(
            "/api/withdrawals",
            json={
                "amount": 50.0,
                "currency": "PHP",
                "channel": "gcash",
                "reference_no": "GC-998877",
                "withdrawal_date": "2026-11-27",
                "notes": "First payout",
            },
            headers=h,
        )
        assert w_res.status_code == 200
        wd_id = w_res.json()["id"]

        w_list = await ac.get("/api/withdrawals", headers=h)
        assert w_list.status_code == 200
        summary = w_list.json()["summary"]
        assert summary["total_withdrawn"] == 50.0
        assert summary["settled_commission"] == 125.0
        assert summary["estimated_balance"] == 75.0

        w_upd = await ac.patch(f"/api/withdrawals/{wd_id}", json={"amount": 60.0}, headers=h)
        assert w_upd.status_code == 200
        assert w_upd.json()["amount"] == 60.0

        w_del = await ac.delete(f"/api/withdrawals/{wd_id}", headers=h)
        assert w_del.status_code == 200
        db_session.expire_all()
        assert (await db_session.get(Withdrawal, wd_id)) is None


@pytest.mark.asyncio
async def test_scoped_reset_dry_run_pre_reset_backup_and_restore(db_session: AsyncSession):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c2 = await ac.post("/api/accounts", json={"name": "Acct Alpha"}, headers=headers)
        c3 = await ac.post("/api/accounts", json={"name": "Acct Beta"}, headers=headers)
        a2, a3 = c2.json()["id"], c3.json()["id"]
        h2 = {**headers, "X-Account-Id": str(a2)}

        p2 = Product(account_id=a2, name="Alpha Mic", category="Audio", folder_path=f"accounts/{a2}/clips/m", active=True)
        p3 = Product(account_id=a3, name="Beta Light", category="Light", folder_path=f"accounts/{a3}/clips/l", active=True)
        db_session.add_all([p2, p3])
        await db_session.flush()
        p2_id = p2.id

        db_session.add(
            Order(
                account_id=a2,
                order_id="ALPHA-ORD-1",
                product_id=p2.id,
                product_name_raw="Alpha Mic",
                gmv=400.0,
                actual_commission=40.0,
                status_stage="settled",
                order_date="2026-11-26",
            )
        )
        db_session.add(
            Order(
                account_id=a3,
                order_id="BETA-ORD-1",
                product_id=p3.id,
                product_name_raw="Beta Light",
                gmv=900.0,
                actual_commission=90.0,
                status_stage="settled",
                order_date="2026-11-26",
            )
        )
        db_session.add(Withdrawal(account_id=a2, amount=30.0, currency="PHP", channel="gcash", withdrawal_date="2026-11-26"))
        await db_session.commit()

        # Dry-run preview must NOT delete anything
        dry_res = await ac.post(
            "/api/settings/reset-data",
            json={"scopes": ["orders", "withdrawals"], "dry_run": True, "create_backup": True},
            headers=h2,
        )
        assert dry_res.status_code == 200
        assert dry_res.json()["dry_run"] is True
        assert dry_res.json()["counts"]["orders"] == 1
        assert dry_res.json()["counts"]["withdrawals"] == 1

        # Execute scoped reset for Alpha -> creates pre-reset backup & preserves Beta & Products
        exec_res = await ac.post(
            "/api/settings/reset-data",
            json={"scopes": ["orders", "withdrawals"], "dry_run": False, "create_backup": True},
            headers=h2,
        )
        assert exec_res.status_code == 200
        backup_id = exec_res.json()["backup"]["id"]

        db_session.expire_all()
        alpha_orders = (await db_session.execute(select(Order).where(Order.account_id == a2))).scalars().all()
        beta_orders = (await db_session.execute(select(Order).where(Order.account_id == a3))).scalars().all()
        assert len(alpha_orders) == 0
        assert len(beta_orders) == 1
        assert (await db_session.get(Product, p2_id)) is not None

        # Restore backup non-destructively (idempotent)
        dl_res = await ac.get(f"/api/settings/backups/{backup_id}/download", headers=h2)
        assert dl_res.status_code == 200
        assert "ALPHA-ORD-1" in dl_res.text

        rest_res = await ac.post(f"/api/settings/backups/{backup_id}/restore", json={}, headers=h2)
        assert rest_res.status_code == 200
        db_session.expire_all()
        restored_orders = (await db_session.execute(select(Order).where(Order.account_id == a2))).scalars().all()
        restored_wds = (await db_session.execute(select(Withdrawal).where(Withdrawal.account_id == a2))).scalars().all()
        assert len(restored_orders) == 1
        assert restored_orders[0].order_id == "ALPHA-ORD-1"
        assert len(restored_wds) == 1

        # Second restore must not duplicate rows
        rest_res2 = await ac.post(f"/api/settings/backups/{backup_id}/restore", json={}, headers=h2)
        assert rest_res2.status_code == 200
        assert len((await db_session.execute(select(Order).where(Order.account_id == a2))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_exports_csv_xlsx_telegram_and_google_sheets(db_session: AsyncSession):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post("/api/accounts", json={"name": "Export Co"}, headers=headers)
        acct_id = c_res.json()["id"]
        h = {**headers, "X-Account-Id": str(acct_id)}

        db_session.add(
            Order(
                account_id=acct_id,
                order_id="EXP-1",
                product_name_raw="Ring Light Pro",
                gmv=750.0,
                actual_commission=75.0,
                status_stage="settled",
                order_date="2026-11-27",
            )
        )
        db_session.add(
            Withdrawal(
                account_id=acct_id,
                amount=40.0,
                currency="PHP",
                channel="maya",
                reference_no="MY-001",
                withdrawal_date="2026-11-27",
            )
        )
        await vault_service.set_secret(db_session, "TELEGRAM_BOT_TOKEN", "bot123:exp", account_id=acct_id)
        await vault_service.set_secret(db_session, "TELEGRAM_CHAT_ID", "999888", account_id=acct_id)
        await db_session.commit()

        # CSV download
        csv_res = await ac.get("/api/exports/withdrawals?format=csv", headers=h)
        assert csv_res.status_code == 200
        assert "MY-001" in csv_res.text

        # Full XLSX workbook download
        xlsx_res = await ac.get("/api/exports/full_workbook?format=xlsx", headers=h)
        assert xlsx_res.status_code == 200
        zf = zipfile.ZipFile(io.BytesIO(xlsx_res.content))
        assert "xl/workbook.xml" in zf.namelist()

        # Telegram document export
        with patch(
            "backend.app.services.notifications.service.send_telegram_document",
            new=AsyncMock(return_value={"ok": True}),
        ) as mock_doc:
            tg_res = await ac.post(
                "/api/exports/telegram",
                json={"dataset": "orders", "format": "xlsx"},
                headers=h,
            )
        assert tg_res.status_code == 200
        assert tg_res.json()["ok"] is True
        mock_doc.assert_awaited_once()

        # Disabled telegram export flag blocks endpoint cleanly
        await ac.put(
            "/api/settings/features",
            json={"features": {"feature_telegram_exports": False}},
            headers=h,
        )
        tg_blocked = await ac.post(
            "/api/exports/telegram",
            json={"dataset": "orders", "format": "xlsx"},
            headers=h,
        )
        assert tg_blocked.status_code == 403

        # Google Sheets push mocked
        with patch(
            "backend.app.api.exports.push_to_google_sheets",
            new=AsyncMock(
                return_value={
                    "ok": True,
                    "spreadsheet_id": "sheet_abc123",
                    "sheet_name": "Orders",
                    "rows_written": 2,
                    "spreadsheet_url": "https://docs.google.com/spreadsheets/d/sheet_abc123",
                }
            ),
        ) as mock_gs:
            gs_res = await ac.post(
                "/api/exports/google-sheets",
                json={"dataset": "orders", "spreadsheet_id": "sheet_abc123"},
                headers=h,
            )
        assert gs_res.status_code == 200
        assert gs_res.json()["spreadsheet_id"] == "sheet_abc123"
        mock_gs.assert_awaited_once()


@pytest.mark.asyncio
async def test_telegram_templates_bot_withdraw_export_music_and_cron_dedup(db_session: AsyncSession):
    # 1. HTML escaping safety in templates
    msg = templates.format_nightly_recap(
        account_label="Main <script>alert(1)</script> (@shop)",
        tz_label="Asia/Manila",
        today_str="2026-11-28",
        orders_today=3,
        gmv_today=1500.0,
        est_comm_today=150.0,
        orders_7d=10,
        gmv_7d=5000.0,
        est_comm_7d=500.0,
        top_product="A & B <Pro>",
    )
    assert "<script>" not in msg
    assert "&lt;script&gt;" in msg
    assert "A &amp; B &lt;Pro&gt;" in msg

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        headers = await _login(ac)
        c_res = await ac.post("/api/accounts", json={"name": "Bot Shop", "publisher_provider": "zernio"}, headers=headers)
        acct_id = c_res.json()["id"]

        await vault_service.set_secret(db_session, "TELEGRAM_BOT_TOKEN", "bot123:test", account_id=1)
        await vault_service.set_secret(db_session, "TELEGRAM_CHAT_ID", "777001", account_id=1)

        # Orders including cancelled (must be excluded by /sales and nightly_reminder)
        db_session.add(
            Order(
                account_id=acct_id,
                order_id="BOT-SETTLED-1",
                product_name_raw="Good Item",
                gmv=600.0,
                actual_commission=60.0,
                est_commission=60.0,
                status_stage="settled",
                order_date="2026-11-28",
            )
        )
        db_session.add(
            Order(
                account_id=acct_id,
                order_id="BOT-CANCEL-1",
                product_name_raw="Cancelled Item",
                gmv=9999.0,
                actual_commission=999.0,
                est_commission=999.0,
                status_stage="cancelled",
                order_date="2026-11-28",
            )
        )
        await db_session.commit()

        sent_texts = []
        sent_docs = []

        class FakeClient:
            async def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
                sent_texts.append(text)
                return {"ok": True}

            async def send_document(self, chat_id, content, filename, caption=None, parse_mode="HTML"):
                sent_docs.append((filename, len(content), caption))
                return {"ok": True}

            async def answer_callback_query(self, *args, **kwargs):
                return {"ok": True}

            async def get_file_bytes(self, file_id):
                return b"FAKE_RECEIPT_BYTES"

        handler = BotHandler(FakeClient())

        # Persist BotChatState switch across /account
        await handler._handle_command(f"/account {acct_id}", 777001, db_session, message={"message_id": 1})
        assert await handler._get_chat_account_id(db_session, 777001) == acct_id

        # /sales must exclude cancelled order (600, NOT 10599)
        sent_texts.clear()
        await handler._handle_command("/sales 7d", 777001, db_session, message={"message_id": 2})
        assert any("600.00" in t and "9,999" not in t for t in sent_texts)

        # /withdraw is gated by feature_withdrawal_tracker when OFF, works when ON
        sent_texts.clear()
        await handler._handle_command("/withdraw 250 gcash REF-BOT Payout note", 777001, db_session, message={"message_id": 3})
        assert any("Withdrawal Tracker is off" in t for t in sent_texts)

        h_acct = {**headers, "X-Account-Id": str(acct_id)}
        await ac.put("/api/settings/features", json={"features": {"feature_withdrawal_tracker": True}}, headers=h_acct)
        sent_texts.clear()
        await handler._handle_command("/withdraw 250 gcash REF-BOT Payout note", 777001, db_session, message={"message_id": 3})
        wds = (await db_session.execute(select(Withdrawal).where(Withdrawal.account_id == acct_id))).scalars().all()
        assert len(wds) == 1
        assert wds[0].amount == 250.0
        assert wds[0].reference_no == "REF-BOT"

        # /export sends document via send_document
        await handler._handle_command("/export orders", 777001, db_session, message={"message_id": 4})
        assert len(sent_docs) == 1
        assert sent_docs[0][0].endswith(".xlsx")

        # /music <url> passes db properly without TypeError
        class _FakeTrack:
            title = "Test Beat"
            bpm = 128

        with patch.object(handler.music, "download_track_from_url", new=AsyncMock(return_value=_FakeTrack())) as mock_dl:
            await handler._handle_command("/music https://tiktok.com/@x/video/123", 777001, db_session, message={"message_id": 5})
        mock_dl.assert_awaited_once()

        # app_slot_dispatcher skips slots whose RenderJob is currently 'rendering'
        prod = Product(account_id=acct_id, name="Render Guard Prod", category="Tech", folder_path=f"accounts/{acct_id}/clips/rg", active=True)
        db_session.add(prod)
        await db_session.flush()
        plan = Plan(account_id=acct_id, date="2026-11-28", status="approved", dry_run=False)
        db_session.add(plan)
        await db_session.flush()
        slot = PlanSlot(
            account_id=acct_id,
            plan_id=plan.id,
            slot_index=0,
            scheduled_time="10:10",
            product_id=prod.id,
            status="approved",
        )
        db_session.add(slot)
        await db_session.flush()
        db_session.add(
            RenderJob(
                account_id=acct_id,
                plan_slot_id=slot.id,
                product_id=prod.id,
                style_id="punchy_zoom",
                title="In progress",
                status="rendering",
            )
        )
        await db_session.commit()

        fake_now = datetime(2026, 11, 28, 10, 0, 0, tzinfo=ZoneInfo("Asia/Manila"))

        class _FakeDT(datetime):
            @classmethod
            def now(cls, tz=None):
                return fake_now if tz is not None else fake_now.replace(tzinfo=None)

            @classmethod
            def utcnow(cls):
                return datetime(2026, 11, 28, 2, 0, 0)

        with patch("backend.app.core.timezone.datetime", _FakeDT):
            disp_res = await handle_app_slot_dispatcher(
                "run_rendering_guard",
                {"_account_id": acct_id, "auto_edit_upcoming_slots": True, "auto_edit_lead_minutes": 30},
            )
        assert disp_res["auto_edited_slots"] == []
