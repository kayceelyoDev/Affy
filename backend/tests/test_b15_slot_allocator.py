import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Clip, Order, Plan, PlanSlot, PointEvent, Post, Product
from backend.app.services.planner.service import DailyPlannerService

MANILA_TZ = ZoneInfo("Asia/Manila")


async def _seed_product(db: AsyncSession, name: str, folder: str, clips: int = 5) -> Product:
    prod = Product(name=name, category="Tech", folder_path=folder, active=True)
    db.add(prod)
    await db.flush()
    for i in range(clips):
        db.add(Clip(product_id=prod.id, file_path=f"{folder}/c_{i}.mp4", filename=f"c_{i}.mp4", status="usable"))
    return prod


async def _seed_matured_post_with_points(
    db: AsyncSession,
    prod: Product,
    days_ago: int,
    points: float,
    hook_style: str = "Curiosity Gap",
) -> Post:
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    ev_date = (datetime.now(MANILA_TZ) - timedelta(days=days_ago)).strftime("%Y-%m-%d")
    post = Post(
        account_id=1,
        product_id=prod.id,
        hook_style=hook_style,
        status="published",
        posted_at=now_utc - timedelta(days=days_ago),
    )
    db.add(post)
    await db.flush()
    db.add(
        PointEvent(
            account_id=1,
            post_id=post.id,
            product_id=prod.id,
            hook_style=hook_style,
            stage="48h",
            kind="views",
            points=points,
            event_date=ev_date,
        )
    )
    return post


@pytest.mark.asyncio
async def test_no_same_day_product_repeats_and_metadata_persisted(db_session: AsyncSession):
    # 8 eligible products -> all 6 daily slots MUST be distinct products
    prods = []
    for i in range(8):
        p = await _seed_product(db_session, f"Catalog Item {i+1}", f"cat_{i+1}", clips=5)
        prods.append(p)
        if i < 4:
            await _seed_matured_post_with_points(db_session, p, days_ago=2, points=8.0 - i)
    await db_session.commit()

    target_date = datetime.now(MANILA_TZ).strftime("%Y-%m-%d")
    planner = DailyPlannerService()
    res = await planner.generate_daily_plan(
        db_session,
        date_str=target_date,
        slots_per_day=6,
        discovery_slots=2,
        auto_approve=True,
    )
    assert res["slots_count"] == 6
    slot_product_ids = [s["product_id"] for s in res["slots"]]
    assert len(set(slot_product_ids)) == 6

    # Distinct hook variety & valid slot_type / points_snapshot / selection metadata in DB
    hook_styles = {s["hook_style"] for s in res["slots"]}
    assert len(hook_styles) == 6
    slot_types = {s["slot_type"] for s in res["slots"]}
    assert "winner" in slot_types
    assert "discovery" in slot_types

    db_slots = (
        await db_session.execute(
            select(PlanSlot).where(PlanSlot.plan_id == res["plan_id"]).order_by(PlanSlot.slot_index.asc())
        )
    ).scalars().all()
    assert len(db_slots) == 6
    for ds in db_slots:
        assert ds.slot_type in ("winner", "explore", "discovery")
        assert ds.points_snapshot is not None
        sel = json.loads(ds.selection_json or "{}")
        assert sel.get("hook_reason")
        assert sel.get("discovery_reason")


@pytest.mark.asyncio
async def test_dynamic_discovery_stays_at_2_or_expands_to_3_based_on_data(db_session: AsyncSession):
    # Case A: 5 strong winners + only 2 untested products -> Discovery stays at 2!
    for i in range(5):
        p = await _seed_product(db_session, f"Winner {i+1}", f"w_a_{i+1}")
        await _seed_matured_post_with_points(db_session, p, days_ago=2, points=7.0)
    for j in range(2):
        await _seed_product(db_session, f"Untested {j+1}", f"u_a_{j+1}")
    await db_session.commit()

    today_str = datetime.now(MANILA_TZ).strftime("%Y-%m-%d")
    planner = DailyPlannerService()
    res_two = await planner.generate_daily_plan(db_session, date_str=today_str, dry_run=True)
    assert res_two["discovery_quota"] == 2
    assert sum(1 for s in res_two["slots"] if s["slot_type"] == "discovery") == 2

    # Case B: Add a 3rd untested product -> >= 3 waiting -> Discovery auto-expands from 2 to 3!
    await _seed_product(db_session, "Untested 3", "u_a_3")
    await db_session.commit()

    res_three = await planner.generate_daily_plan(db_session, date_str=today_str, dry_run=True)
    assert res_three["discovery_quota"] == 3
    assert sum(1 for s in res_three["slots"] if s["slot_type"] == "discovery") == 3
    assert "Auto-expanded to 3 Discovery" in res_three["discovery_reason"]


@pytest.mark.asyncio
async def test_decay_cycling_and_equal_opportunity_and_existing_plan_preserved(db_session: AsyncSession):
    # Product A peaked 30 days ago (+7 raw -> decayed ~1.58 pts), while Product B gained fresh +6 pts 2 days ago.
    pA = await _seed_product(db_session, "Aging Old Winner", "aging_a")
    pB = await _seed_product(db_session, "Fresh Rising Star", "fresh_b")
    pC = await _seed_product(db_session, "Winner 2", "win_c")
    pD = await _seed_product(db_session, "Winner 3", "win_d")
    pE = await _seed_product(db_session, "Recent Zero Sales", "recent_e")
    pF = await _seed_product(db_session, "Long Starved Waiting", "starved_f")
    pG = await _seed_product(db_session, "Never Posted New", "never_g")

    await _seed_matured_post_with_points(db_session, pA, days_ago=30, points=7.0)
    await _seed_matured_post_with_points(db_session, pB, days_ago=2, points=6.5)
    await _seed_matured_post_with_points(db_session, pC, days_ago=2, points=5.5)
    await _seed_matured_post_with_points(db_session, pD, days_ago=2, points=4.5)
    # Recently posted with 0 pts (1 day ago) vs starved (12 days ago) vs never posted (0 posts)
    await _seed_matured_post_with_points(db_session, pE, days_ago=1, points=0.0)
    await _seed_matured_post_with_points(db_session, pF, days_ago=12, points=0.0)
    await db_session.commit()

    today_str = datetime.now(MANILA_TZ).strftime("%Y-%m-%d")
    planner = DailyPlannerService()
    res = await planner.generate_daily_plan(db_session, date_str=today_str, dry_run=True)
    chosen_ids = [s["product_id"] for s in res["slots"]]
    by_prod = {s["product_id"]: s for s in res["slots"]}

    # Fresh Rising Star ranks ahead of decayed Aging Old Winner in Winner slots
    assert pB.id in chosen_ids
    assert by_prod[pB.id]["slot_index"] < by_prod[pA.id]["slot_index"] if pA.id in by_prod else True
    # Equal opportunity: Never Posted New & Long Starved Waiting both get scheduled
    assert pG.id in chosen_ids
    assert pF.id in chosen_ids

    # Existing plan immutability check (protects today's saved plan from accidental overwrite)
    seed_plan = Plan(account_id=1, date="2026-11-23", status="draft", dry_run=False)
    db_session.add(seed_plan)
    await db_session.flush()
    for idx in range(6):
        db_session.add(
            PlanSlot(
                account_id=1,
                plan_id=seed_plan.id,
                slot_index=idx,
                scheduled_time="09:00",
                product_id=pA.id,
                style_id="classic_hook",
                hook_style="Original Saved Hook",
                reason="Original Today Slot",
                status="pending",
            )
        )
    await db_session.commit()

    res_existing = await planner.generate_daily_plan(db_session, date_str="2026-11-23", force_regenerate=False)
    assert res_existing["plan_id"] == seed_plan.id
    assert all(s["hook_style"] == "Original Saved Hook" for s in res_existing["slots"])
    assert all(s["product_id"] == pA.id for s in res_existing["slots"])
