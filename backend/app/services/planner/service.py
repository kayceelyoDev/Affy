import hashlib
import json
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Clip, Order, Plan, PlanSlot, Product, Scorecard
from backend.app.services.account_config import get_setting
from backend.app.services.analytics.points import (
    get_hook_points_leaderboard,
    get_product_points_leaderboard,
    get_top_winning_hooks_for_product,
    load_planner_points_config,
    select_hook_thompson,
)
from backend.app.services.render.style_repo import STYLE_ALIASES, style_repo

logger = structlog.get_logger()

MANILA_TZ = ZoneInfo("Asia/Manila")
DEFAULT_SLOT_TIMES = ["09:00", "11:00", "14:00", "16:00", "19:00", "21:00"]
AVAILABLE_HOOKS = [
    "Classic Hook",
    "Problem-Solution",
    "Direct Demo",
    "Curiosity Gap",
    "Social Proof / Review",
    "Price Drop / Value",
]


def parse_custom_slot_times(raw: Optional[str]) -> List[str]:
    """Parse JSON array or comma-separated HH:MM slot times (validated & sorted up to 15/day)."""
    if not raw or not str(raw).strip():
        return []
    candidates: List[str] = []
    text = str(raw).strip()
    if text.startswith("["):
        try:
            loaded = json.loads(text)
            if isinstance(loaded, list):
                candidates = [str(x).strip() for x in loaded]
        except Exception:
            candidates = []
    if not candidates:
        candidates = [part.strip() for part in text.split(",") if part.strip()]

    valid: List[str] = []
    for item in candidates:
        m = re.match(r"^(\d{1,2}):(\d{2})$", item)
        if not m:
            continue
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            fmt = f"{hh:02d}:{mm:02d}"
            if fmt not in valid:
                valid.append(fmt)
    valid.sort()
    return valid[:15]


def _build_slot_times(count: int, base_times: Optional[List[str]] = None) -> List[str]:
    n = max(1, min(15, int(count or 6)))
    times = list(base_times or DEFAULT_SLOT_TIMES)
    if n <= len(times):
        return times[:n]
    extra_hours = [7, 8, 10, 12, 13, 15, 17, 18, 20, 22, 23]
    for h in extra_hours:
        if len(times) >= n:
            break
        t = f"{h:02d}:00"
        if t not in times:
            times.append(t)
    times.sort()
    return times[:n]


def _deterministic_jitter(date_str: str, product_id: int) -> float:
    h = int(hashlib.sha256(f"{date_str}:{product_id}".encode()).hexdigest()[:8], 16)
    return (h % 1000) / 10000.0  # 0.0000 .. 0.0999


def _parse_selection_json(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


class DailyPlannerService:
    def __init__(self, slot_times: Optional[List[str]] = None):
        self.slot_times = slot_times or DEFAULT_SLOT_TIMES

    async def generate_daily_plan(
        self,
        db: AsyncSession,
        date_str: Optional[str] = None,
        dry_run: bool = False,
        auto_approve: bool = True,
        force_regenerate: bool = False,
        slots_per_day: Optional[int] = None,
        discovery_slots: Optional[int] = None,
        avoid_consecutive_days: bool = True,
        account_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Generate N distinct posting slots (default 6) using time-decayed points:
        - Strictly no same-day product repeats whenever >= N eligible products exist.
        - Winner/Explore slots keep proven performers on top and naturally cycle them
          out as 14d-decayed points fall behind rising products.
        - Dynamic Discovery (default 2 slots, auto-expanding to 3 when data calls
          for it) ensures untested and long-waiting products get equal opportunity.
        - Existing plans are preserved untouched unless force_regenerate=True.
        """
        acct_id = int(account_id or 1)
        pts_cfg = await load_planner_points_config(db, account_id=acct_id)

        custom_times_raw = await get_setting(db, "PLANNER_SLOT_TIMES", account_id=acct_id)
        custom_times = parse_custom_slot_times(custom_times_raw)
        base_times = custom_times if custom_times else self.slot_times

        if slots_per_day is not None:
            effective_slots_count = int(slots_per_day)
        elif custom_times:
            effective_slots_count = len(custom_times)
        else:
            effective_slots_count = int(pts_cfg["slots_per_day"])

        target_date = date_str or datetime.now(MANILA_TZ).strftime("%Y-%m-%d")
        target_slots = _build_slot_times(effective_slots_count, base_times)

        try:
            target_dt = datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError:
            target_dt = datetime.now(MANILA_TZ).replace(tzinfo=None)
        yesterday_str = (target_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        week_ago_str = (target_dt - timedelta(days=7)).strftime("%Y-%m-%d")

        # 1. Check existing plan & locked/existing slots
        existing_plan_stmt = select(Plan).where(
            Plan.account_id == acct_id,
            Plan.date == target_date,
        )
        existing_plan = (await db.execute(existing_plan_stmt)).scalars().first()

        existing_locked_slots: Dict[int, PlanSlot] = {}
        existing_slots_by_idx: Dict[int, PlanSlot] = {}
        if existing_plan:
            slots_stmt = select(PlanSlot).where(PlanSlot.plan_id == existing_plan.id)
            for s in (await db.execute(slots_stmt)).scalars().all():
                existing_slots_by_idx[s.slot_index] = s
                if s.locked:
                    existing_locked_slots[s.slot_index] = s

        # Preserve any already-persisted plan (including today's plan) unless force_regenerate=True
        if existing_plan and not force_regenerate and not dry_run and len(existing_slots_by_idx) >= len(target_slots):
            points_board = await get_product_points_leaderboard(db, account_id=acct_id, as_of_date=target_date)
            existing_rows = []
            disc_count = 0
            disc_reason = ""
            for s in sorted(existing_slots_by_idx.values(), key=lambda x: x.slot_index):
                prod_obj = await db.get(Product, s.product_id) if s.product_id else None
                sel = _parse_selection_json(getattr(s, "selection_json", None))
                s_type = getattr(s, "slot_type", None) or sel.get("slot_type")
                if s_type == "discovery":
                    disc_count += 1
                if not disc_reason and sel.get("discovery_reason"):
                    disc_reason = str(sel["discovery_reason"])
                existing_rows.append({
                    "slot_index": s.slot_index,
                    "scheduled_time": s.scheduled_time,
                    "product_id": s.product_id,
                    "product_name": prod_obj.name if prod_obj else "Product",
                    "style_id": s.style_id,
                    "hook_style": s.hook_style,
                    "hook_text": s.hook_text,
                    "reason": s.reason or "",
                    "locked": bool(s.locked),
                    "source": s.source,
                    "status": s.status,
                    "slot_type": s_type,
                    "points_snapshot": getattr(s, "points_snapshot", None),
                    "selection": sel,
                })
            return {
                "date": target_date,
                "status": existing_plan.status,
                "plan_id": existing_plan.id,
                "dry_run": False,
                "auto_approved": auto_approve,
                "learning_mode": bool(points_board.get("learning_mode", False)),
                "matured_posts_count": int(points_board.get("matured_posts_count", 0)),
                "discovery_quota": disc_count,
                "discovery_reason": disc_reason or "Existing persisted plan preserved",
                "slots_count": len(existing_rows),
                "slots": existing_rows,
            }

        # 2. Load read-only points leaderboard & hook stats evaluated up to target_date
        eval_ref_date = (target_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        points_board = await get_product_points_leaderboard(db, account_id=acct_id, as_of_date=eval_ref_date)
        pts_by_prod = {row["product_id"]: row for row in points_board.get("products", [])}
        hook_stats = await get_hook_points_leaderboard(db, account_id=acct_id, as_of_date=eval_ref_date)

        # Recent product-level orders (yesterday & 7d before target_date)
        yesterday_orders_map: Dict[int, int] = {}
        yesterday_gmv_map: Dict[int, float] = {}
        week_orders_map: Dict[int, int] = {}
        week_gmv_map: Dict[int, float] = {}

        order_rows = (
            await db.execute(
                select(
                    Order.product_id,
                    Order.order_date,
                    func.count(Order.id),
                    func.coalesce(func.sum(Order.gmv), 0.0),
                )
                .where(
                    Order.account_id == acct_id,
                    Order.product_id.is_not(None),
                    Order.order_date.is_not(None),
                    Order.order_date >= week_ago_str,
                    Order.order_date < target_date,
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
                .group_by(Order.product_id, Order.order_date)
            )
        ).all()
        for pid, odate, cnt, gmv in order_rows:
            if pid is None:
                continue
            week_orders_map[pid] = week_orders_map.get(pid, 0) + int(cnt or 0)
            week_gmv_map[pid] = week_gmv_map.get(pid, 0.0) + float(gmv or 0.0)
            if odate == yesterday_str:
                yesterday_orders_map[pid] = yesterday_orders_map.get(pid, 0) + int(cnt or 0)
                yesterday_gmv_map[pid] = yesterday_gmv_map.get(pid, 0.0) + float(gmv or 0.0)

        # Recent PlanSlot history (tracks both published posts and planned slots from yesterday)
        last_planned_date_map: Dict[int, str] = {}
        recent_plan_count_map: Dict[int, int] = {}
        history_rows = (
            await db.execute(
                select(PlanSlot.product_id, Plan.date)
                .join(Plan, PlanSlot.plan_id == Plan.id)
                .where(
                    Plan.account_id == acct_id,
                    PlanSlot.product_id.is_not(None),
                    Plan.date >= week_ago_str,
                    Plan.date < target_date,
                )
            )
        ).all()
        for pid, pdate in history_rows:
            if pid is None or not pdate:
                continue
            recent_plan_count_map[pid] = recent_plan_count_map.get(pid, 0) + 1
            prev = last_planned_date_map.get(pid)
            if not prev or pdate > prev:
                last_planned_date_map[pid] = pdate

        # 3. Filter active catalog by usable clip readiness (>= 4 clips) & Scorecard COOLDOWN
        all_products = list(
            (
                await db.execute(
                    select(Product)
                    .where(Product.account_id == acct_id, Product.active == True)
                    .order_by(Product.id.asc())
                )
            )
            .scalars()
            .all()
        )

        winner_threshold = float(pts_cfg["winner_threshold"])
        eligible_products: List[Dict[str, Any]] = []

        for prod in all_products:
            clip_count = (
                await db.execute(
                    select(func.count(Clip.id)).where(
                        and_(Clip.product_id == prod.id, Clip.account_id == acct_id, Clip.status == "usable")
                    )
                )
            ).scalar() or 0
            if clip_count < 4:
                logger.info("product_skipped_insufficient_clips", product=prod.name, clips=clip_count, account_id=acct_id)
                continue

            sc = (
                await db.execute(
                    select(Scorecard)
                    .where(Scorecard.product_id == prod.id, Scorecard.account_id == acct_id)
                    .order_by(Scorecard.created_at.desc())
                )
            ).scalars().first()
            sc_tier = sc.tier if sc else "TEST"
            sc_score = float(sc.score) if sc else 1.0
            if sc_tier == "COOLDOWN":
                logger.info("product_skipped_cooldown_tier", product=prod.name)
                continue

            p_info = pts_by_prod.get(prod.id, {})
            decayed_pts = float(p_info.get("points", 0.0) or 0.0)
            raw_pts = float(p_info.get("raw_points", 0.0) or 0.0)
            delta_7d = float(p_info.get("delta_7d", 0.0) or 0.0)
            pts_tier = str(p_info.get("tier") or "NEUTRAL")
            trend = str(p_info.get("trend") or "NEW")
            matured_posts = int(p_info.get("matured_posts", 0) or 0)
            total_posts = int(p_info.get("total_posts", 0) or 0)
            total_views = int(p_info.get("total_views", 0) or 0)
            total_orders = int(p_info.get("total_orders", 0) or 0)
            last_posted_date = p_info.get("last_posted_date")
            last_planned = last_planned_date_map.get(prod.id)
            effective_last_date = max(
                [d for d in (last_posted_date, last_planned) if d],
                default=None,
            )

            days_since_last: Optional[int] = p_info.get("days_since_last_post")
            if effective_last_date:
                try:
                    d_diff = (date.fromisoformat(target_date) - date.fromisoformat(effective_last_date)).days
                    days_since_last = max(0, d_diff)
                except ValueError:
                    pass

            posted_yesterday = bool(
                p_info.get("posted_yesterday")
                or last_posted_date == yesterday_str
                or last_planned == yesterday_str
            )
            posts_last_3d = int(p_info.get("posts_last_3d", 0) or 0)
            in_cooldown = bool(p_info.get("in_cooldown", False))
            cooldown_rem = int(p_info.get("cooldown_remaining_days", 0) or 0)

            y_orders = yesterday_orders_map.get(prod.id, 0)
            y_gmv = yesterday_gmv_map.get(prod.id, 0.0)
            w_orders = week_orders_map.get(prod.id, 0)
            w_gmv = week_gmv_map.get(prod.id, 0.0)
            recent_plans = recent_plan_count_map.get(prod.id, 0)

            # Gentle fatigue damping keeps proven winners on top while letting points decay naturally allow rotation
            if avoid_consecutive_days and posted_yesterday:
                fatigue_penalty = 0.25 if y_orders > 0 else 1.5
            else:
                fatigue_penalty = 0.0
            fatigue_penalty += min(2.0, 0.5 * posts_last_3d)

            # Compatible scorecard tie-in only when product has 0 matured point events (seeded legacy tests / cold start)
            sc_bonus = (min(8.0, sc_score / 4.0) if sc_tier == "SCALE" else 0.0) if matured_posts == 0 else 0.0
            rank_score = round(decayed_pts + (y_orders * 4.0) + (w_orders * 0.75) + sc_bonus - fatigue_penalty, 3)

            # Equal-opportunity Exploration Score for Discovery slots
            is_strong = (
                pts_tier in ("WINNER", "RISING")
                or decayed_pts > 0.5
                or y_orders > 0
                or sc_tier == "SCALE"
            )
            untested_bonus = 5.0 if (total_posts == 0 and recent_plans == 0 and sc_tier != "SCALE") else (2.5 if matured_posts == 0 else 0.0)
            zero_sales_bonus = 3.0 if (w_orders == 0 and total_orders == 0 and not posted_yesterday) else 0.0
            starvation_bonus = min(3.0, (days_since_last if days_since_last is not None else 14) / 4.5)
            low_post_bonus = 1.5 / (1.0 + total_posts + 0.5 * recent_plans)
            repeat_yest_disc_penalty = -4.0 if (avoid_consecutive_days and posted_yesterday) else 0.0
            cooldown_disc_penalty = -12.0 if in_cooldown else 0.0
            strong_deprioritize = -3.0 if is_strong else 0.0

            exploration_score = round(
                untested_bonus
                + zero_sales_bonus
                + starvation_bonus
                + low_post_bonus
                + repeat_yest_disc_penalty
                + cooldown_disc_penalty
                + strong_deprioritize
                + _deterministic_jitter(target_date, prod.id),
                4,
            )

            eligible_products.append({
                "product": prod,
                "clip_count": clip_count,
                "score": sc_score,
                "scorecard_tier": sc_tier,
                "points": decayed_pts,
                "raw_points": raw_pts,
                "delta_7d": delta_7d,
                "tier": pts_tier,
                "trend": trend,
                "matured_posts": matured_posts,
                "total_posts": total_posts,
                "total_views": total_views,
                "total_orders": total_orders,
                "last_posted_date": effective_last_date,
                "days_since_last_post": days_since_last,
                "posts_last_3d": posts_last_3d,
                "posted_yesterday": posted_yesterday,
                "in_cooldown": in_cooldown,
                "cooldown_remaining_days": cooldown_rem,
                "recent_events": p_info.get("recent_events", []),
                "yesterday_orders": y_orders,
                "yesterday_gmv": y_gmv,
                "week_orders": w_orders,
                "recent_plan_count": recent_plans,
                "is_strong": is_strong,
                "rank_score": rank_score,
                "exploration_score": exploration_score,
            })

        # Fallback only if ZERO active products reached >= 4 usable clips
        if not eligible_products and all_products:
            for prod in all_products:
                sc = (
                    await db.execute(
                        select(Scorecard)
                        .where(Scorecard.product_id == prod.id, Scorecard.account_id == acct_id)
                        .order_by(Scorecard.created_at.desc())
                    )
                ).scalars().first()
                if sc and sc.tier == "COOLDOWN":
                    continue
                clip_count = (
                    await db.execute(
                        select(func.count(Clip.id)).where(
                            and_(Clip.product_id == prod.id, Clip.status == "usable")
                        )
                    )
                ).scalar() or 0
                eligible_products.append({
                    "product": prod,
                    "clip_count": clip_count,
                    "score": float(sc.score) if sc else 1.0,
                    "scorecard_tier": sc.tier if sc else "TEST",
                    "points": 0.0,
                    "raw_points": 0.0,
                    "delta_7d": 0.0,
                    "tier": "NEUTRAL",
                    "trend": "NEW",
                    "matured_posts": 0,
                    "total_posts": 0,
                    "total_views": 0,
                    "total_orders": 0,
                    "last_posted_date": None,
                    "days_since_last_post": None,
                    "posts_last_3d": 0,
                    "posted_yesterday": False,
                    "in_cooldown": False,
                    "cooldown_remaining_days": 0,
                    "recent_events": [],
                    "yesterday_orders": 0,
                    "yesterday_gmv": 0.0,
                    "week_orders": 0,
                    "recent_plan_count": 0,
                    "is_strong": False,
                    "rank_score": 1.0,
                    "exploration_score": 5.0 + _deterministic_jitter(target_date, prod.id),
                })

        # 4. Dynamic Discovery Quota (default 2, auto-expands to 3 ONLY when data warrants it)
        n_slots = len(target_slots)
        disc_min = int(discovery_slots if discovery_slots is not None else pts_cfg["discovery_min"])
        disc_min = max(0, min(disc_min, n_slots // 2 if n_slots >= 2 else 0))
        disc_max = max(disc_min, min(int(pts_cfg["discovery_max"]), n_slots // 2 if n_slots >= 2 else 0))

        strong_non_cooldown = [e for e in eligible_products if not e["in_cooldown"] and e["is_strong"]]
        waiting_discovery = [
            e
            for e in eligible_products
            if not e["in_cooldown"]
            and not e["is_strong"]
            and (
                (e["total_posts"] == 0 and e["recent_plan_count"] == 0)
                or (e["days_since_last_post"] is not None and e["days_since_last_post"] >= 7)
            )
        ]

        disc_quota = disc_min
        discovery_reason = f"{disc_quota} Discovery slot(s) (standard {n_slots - disc_quota} Winner/Explore + {disc_quota} Discovery split)"
        if disc_max > disc_min and len(eligible_products) >= n_slots:
            if len(strong_non_cooldown) < (n_slots - disc_min):
                disc_quota = disc_max
                discovery_reason = (
                    f"Auto-expanded to {disc_quota} Discovery slots "
                    f"(only {len(strong_non_cooldown)} Winner/Rising product(s) active)"
                )
            elif len(waiting_discovery) >= 3:
                disc_quota = disc_max
                discovery_reason = (
                    f"Auto-expanded to {disc_quota} Discovery slots "
                    f"({len(waiting_discovery)} untested or 7d+ waiting products in catalog)"
                )

        # Assign Discovery slot indices evenly across the day
        discovery_indices: set[int] = set()
        if disc_quota > 0 and n_slots > 0:
            if disc_quota == 3 and n_slots >= 6:
                candidate_disc_idx = [1, 3, 5]
            elif disc_quota == 2 and n_slots >= 6:
                candidate_disc_idx = [2, 5]
            else:
                step = max(1, n_slots // disc_quota)
                candidate_disc_idx = [min(n_slots - 1, (k + 1) * step - 1) for k in range(disc_quota)]
            for idx in candidate_disc_idx:
                if idx not in existing_locked_slots and len(discovery_indices) < disc_quota:
                    discovery_indices.add(idx)
            # If a candidate slot was user-locked, shift discovery to next unlocked slot
            if len(discovery_indices) < disc_quota:
                for idx in range(n_slots - 1, -1, -1):
                    if idx not in existing_locked_slots and idx not in discovery_indices:
                        discovery_indices.add(idx)
                        if len(discovery_indices) >= disc_quota:
                            break

        # Build ranked candidate lists
        winner_explore_pool = sorted(
            [e for e in eligible_products if not e["in_cooldown"]],
            key=lambda x: (
                1 if x["is_strong"] else 0,
                x["rank_score"],
                x["points"],
                1 if x["total_posts"] > 0 else 0,
                -x["product"].id,
            ),
            reverse=True,
        )
        discovery_pool = sorted(
            eligible_products,
            key=lambda x: (x["exploration_score"], -x["total_posts"]),
            reverse=True,
        )

        # Pre-allocate distinct products: Winner/Explore first, then Discovery, zero same-day repeats
        used_product_ids: set[int] = {
            s.product_id for s in existing_locked_slots.values() if s.product_id is not None
        }
        chosen_by_slot: Dict[int, Tuple[Optional[Dict[str, Any]], str]] = {}

        winner_indices = [
            i for i in range(n_slots) if i not in existing_locked_slots and i not in discovery_indices
        ]
        disc_idx_list = [i for i in range(n_slots) if i in discovery_indices]

        # When untested products outnumber discovery slots, keep tested products in Explore/Winner
        # first so Discovery indices strictly serve waiting/untested/discovery items.
        for idx in winner_indices:
            picked = None
            for cand in winner_explore_pool:
                if cand["product"].id not in used_product_ids:
                    picked = cand
                    break
            if picked:
                used_product_ids.add(picked["product"].id)
                is_win = (
                    picked["points"] >= winner_threshold
                    or picked["yesterday_orders"] > 0
                    or picked["scorecard_tier"] == "SCALE"
                )
                s_type = "winner" if is_win else ("explore" if picked["total_posts"] > 0 or picked["points"] != 0 else "discovery")
                chosen_by_slot[idx] = (picked, s_type)
            else:
                chosen_by_slot[idx] = (None, "explore")

        for idx in disc_idx_list:
            picked = None
            for cand in discovery_pool:
                if cand["product"].id not in used_product_ids:
                    picked = cand
                    break
            if not picked and winner_explore_pool:
                for cand in winner_explore_pool:
                    if cand["product"].id not in used_product_ids:
                        picked = cand
                        break
            if picked:
                used_product_ids.add(picked["product"].id)
                chosen_by_slot[idx] = (picked, "discovery")
            else:
                chosen_by_slot[idx] = (None, "discovery")

        # Catalog wrap fallback ONLY if eligible catalog has < n_slots products
        wrap_source = winner_explore_pool or eligible_products
        for idx in range(n_slots):
            if idx in existing_locked_slots:
                continue
            cand, s_type = chosen_by_slot.get(idx, (None, "explore"))
            if cand is None and wrap_source:
                chosen_by_slot[idx] = (wrap_source[idx % len(wrap_source)], "wrap")

        # 5. Styles + Learned Hook Selection + SEO Hooks
        setting_val = await get_setting(db, "DEFAULT_RENDER_STYLE", account_id=acct_id)
        default_style_pref = (
            setting_val.strip().lower().replace("template:", "")
            if setting_val
            else "random"
        )
        default_style_pref = STYLE_ALIASES.get(default_style_pref, default_style_pref)

        all_styles = style_repo.list_all(include_invalid=False)
        rotatable_styles = [
            s for s in all_styles
            if (s.get("spec") or {}).get("meta", {}).get("auto_rotate", True)
        ] or all_styles
        rotatable_ids = [s["id"] for s in rotatable_styles] or ["classic_hook"]
        all_style_ids = {s["id"] for s in all_styles}

        planned_slots: List[Dict[str, Any]] = []
        used_hooks_today: List[str] = []

        for slot_idx, time_str in enumerate(target_slots):
            assigned_style = (
                default_style_pref
                if default_style_pref in all_style_ids
                else rotatable_ids[slot_idx % len(rotatable_ids)]
            )

            if slot_idx in existing_locked_slots:
                locked_slot = existing_locked_slots[slot_idx]
                locked_prod = await db.get(Product, locked_slot.product_id) if locked_slot.product_id else None
                if locked_slot.hook_style:
                    used_hooks_today.append(locked_slot.hook_style)
                sel_payload = _parse_selection_json(getattr(locked_slot, "selection_json", None))
                planned_slots.append({
                    "slot_index": slot_idx,
                    "scheduled_time": locked_slot.scheduled_time,
                    "product_id": locked_slot.product_id,
                    "product_name": locked_prod.name if locked_prod else "Custom Product",
                    "style_id": locked_slot.style_id,
                    "hook_style": locked_slot.hook_style,
                    "hook_text": locked_slot.hook_text,
                    "reason": (locked_slot.reason or "") + " (User Locked)",
                    "locked": True,
                    "source": "user",
                    "status": locked_slot.status,
                    "slot_type": getattr(locked_slot, "slot_type", None) or "winner",
                    "points_snapshot": getattr(locked_slot, "points_snapshot", None),
                    "selection": sel_payload,
                })
                continue

            chosen_entry, slot_type = chosen_by_slot.get(slot_idx, (None, "explore"))
            if not chosen_entry:
                planned_slots.append({
                    "slot_index": slot_idx,
                    "scheduled_time": time_str,
                    "product_id": None,
                    "product_name": "No Eligible Product",
                    "style_id": assigned_style,
                    "hook_style": AVAILABLE_HOOKS[slot_idx % len(AVAILABLE_HOOKS)],
                    "hook_text": None,
                    "reason": "No active products with >= 4 usable clips found.",
                    "locked": False,
                    "source": "rules",
                    "status": "pending",
                    "slot_type": "discovery",
                    "points_snapshot": 0.0,
                    "selection": {"discovery_quota": disc_quota, "discovery_reason": discovery_reason},
                })
                continue

            prod = chosen_entry["product"]
            effective_slot_type = "explore" if slot_type == "wrap" else slot_type
            hook, hook_reason = select_hook_thompson(
                hook_stats=hook_stats,
                available_hooks=AVAILABLE_HOOKS,
                used_hooks_today=used_hooks_today,
                date_str=target_date,
                slot_index=slot_idx,
                product_id=prod.id,
            )
            used_hooks_today.append(hook)

            slot_style = assigned_style
            if default_style_pref not in all_style_ids and prod.category:
                cat_low = prod.category.lower()
                niche_matches = []
                for s in rotatable_styles:
                    raw_niche = (s.get("spec") or {}).get("meta", {}).get("niche", [])
                    nlist = raw_niche if isinstance(raw_niche, list) else [str(raw_niche)]
                    if any(n.lower() in cat_low or cat_low in n.lower() for n in nlist if n and n.lower() != "universal"):
                        niche_matches.append(s["id"])
                if niche_matches:
                    slot_style = niche_matches[slot_idx % len(niche_matches)]

            from backend.app.services.ai.seo_hooks import ProductSEOService

            prior_hooks = [
                s.get("hook_text")
                for s in planned_slots
                if s.get("product_id") == prod.id and s.get("hook_text")
            ]
            win_examples = await get_top_winning_hooks_for_product(
                db,
                account_id=acct_id,
                product_id=prod.id,
                limit=3,
            )
            seo = await ProductSEOService.generate_product_seo_hook(
                db=db,
                product=prod,
                hook_style=hook,
                slot_index=slot_idx,
                avoid_subtitles=prior_hooks,
                account_id=acct_id,
                winning_examples=win_examples,
            )

            pts_val = float(chosen_entry["points"])
            pts_str = f"{'+' if pts_val > 0 else ''}{pts_val:.1f} pts"
            delta_val = float(chosen_entry["delta_7d"])
            trend_sym = "▲" if chosen_entry["trend"] == "UP" else ("▼" if chosen_entry["trend"] == "DOWN" else "•")

            if slot_type == "wrap":
                reason = f"Catalog wrap (<{n_slots} eligible products) · {pts_str} · {chosen_entry['clip_count']} clips"
            elif effective_slot_type == "winner":
                parts = [f"🏆 Winner ({pts_str}"]
                if abs(delta_val) >= 0.5:
                    parts.append(f"{trend_sym} {'+' if delta_val > 0 else ''}{delta_val:.1f} 7d")
                if chosen_entry["yesterday_orders"] > 0:
                    parts.append(f"{chosen_entry['yesterday_orders']} orders yesterday")
                elif chosen_entry["total_orders"] > 0:
                    parts.append(f"{chosen_entry['total_orders']} orders")
                reason = " · ".join(parts) + f") · {chosen_entry['clip_count']} ready clips"
            elif effective_slot_type == "discovery":
                if chosen_entry["total_posts"] == 0:
                    reason = f"🔭 Discovery (0 posts · new equal-opportunity slot) · {chosen_entry['clip_count']} ready clips"
                elif chosen_entry["days_since_last_post"] is not None and chosen_entry["days_since_last_post"] >= 7:
                    reason = (
                        f"🔭 Discovery (waiting {chosen_entry['days_since_last_post']}d · {pts_str}) "
                        f"· {chosen_entry['clip_count']} ready clips"
                    )
                else:
                    reason = (
                        f"🔭 Discovery ({pts_str} · {chosen_entry['total_posts']} posts · fair rotation) "
                        f"· {chosen_entry['clip_count']} ready clips"
                    )
            else:
                reason = (
                    f"⚙️ Explore ({pts_str} · {chosen_entry['tier'].lower()} · {chosen_entry['matured_posts']} matured posts) "
                    f"· {chosen_entry['clip_count']} ready clips"
                )

            # Runner-up alternatives not picked or in adjacent pool for transparency
            pool_for_alts = discovery_pool if effective_slot_type == "discovery" else winner_explore_pool
            alternatives = [
                {
                    "product_id": alt["product"].id,
                    "product_name": alt["product"].name,
                    "points": round(float(alt["points"]), 2),
                    "tier": alt["tier"],
                }
                for alt in pool_for_alts
                if alt["product"].id != prod.id
            ][:3]

            selection_payload = {
                "slot_type": effective_slot_type,
                "points": round(pts_val, 2),
                "raw_points": round(float(chosen_entry["raw_points"]), 2),
                "delta_7d": round(delta_val, 2),
                "tier": chosen_entry["tier"],
                "trend": chosen_entry["trend"],
                "matured_posts": chosen_entry["matured_posts"],
                "total_posts": chosen_entry["total_posts"],
                "total_views": chosen_entry["total_views"],
                "total_orders": chosen_entry["total_orders"],
                "days_since_last_post": chosen_entry["days_since_last_post"],
                "in_cooldown": chosen_entry["in_cooldown"],
                "rank_score": chosen_entry["rank_score"],
                "exploration_score": chosen_entry["exploration_score"],
                "discovery_quota": disc_quota,
                "discovery_reason": discovery_reason,
                "hook_reason": hook_reason,
                "recent_events": chosen_entry.get("recent_events", [])[:4],
                "alternatives": alternatives,
            }

            planned_slots.append({
                "slot_index": slot_idx,
                "scheduled_time": time_str,
                "product_id": prod.id,
                "product_name": prod.name,
                "style_id": slot_style,
                "hook_style": hook,
                "hook_text": seo["hook_subtitle"],
                "reason": reason,
                "locked": False,
                "source": "ai" if str(seo.get("source", "")).startswith("gemini") else "rules",
                "status": "approved" if auto_approve else "pending",
                "slot_type": effective_slot_type,
                "points_snapshot": round(pts_val, 2),
                "selection": selection_payload,
            })

        result_meta = {
            "learning_mode": bool(points_board.get("learning_mode", False)),
            "matured_posts_count": int(points_board.get("matured_posts_count", 0)),
            "discovery_quota": disc_quota,
            "discovery_reason": discovery_reason,
        }

        if dry_run:
            return {
                "date": target_date,
                "status": "dry_run",
                "dry_run": True,
                "auto_approved": auto_approve,
                **result_meta,
                "slots_count": len(planned_slots),
                "slots": planned_slots,
            }

        if not existing_plan:
            plan = Plan(
                account_id=acct_id,
                date=target_date,
                status="approved" if auto_approve else "draft",
                dry_run=False,
            )
            db.add(plan)
            await db.commit()
            await db.refresh(plan)
        else:
            plan = existing_plan
            plan.status = "approved" if auto_approve else "draft"
            if force_regenerate:
                del_stmt = select(PlanSlot).where(
                    and_(PlanSlot.plan_id == plan.id, PlanSlot.locked == False)
                )
                for unl in (await db.execute(del_stmt)).scalars().all():
                    await db.delete(unl)
                await db.commit()
                existing_slots_by_idx = dict(existing_locked_slots)

        for ps in planned_slots:
            if ps["slot_index"] in existing_locked_slots:
                continue
            if ps["slot_index"] in existing_slots_by_idx and not force_regenerate:
                continue
            if ps["product_id"]:
                slot_rec = PlanSlot(
                    account_id=acct_id,
                    plan_id=plan.id,
                    slot_index=ps["slot_index"],
                    scheduled_time=ps["scheduled_time"],
                    product_id=ps["product_id"],
                    style_id=ps["style_id"],
                    hook_style=ps["hook_style"],
                    hook_text=ps["hook_text"],
                    reason=ps["reason"],
                    locked=False,
                    source=ps["source"],
                    status=ps["status"],
                    slot_type=ps.get("slot_type"),
                    points_snapshot=ps.get("points_snapshot"),
                    selection_json=json.dumps(ps.get("selection") or {}),
                )
                db.add(slot_rec)

        await db.commit()

        return {
            "date": target_date,
            "status": plan.status,
            "plan_id": plan.id,
            "dry_run": False,
            "auto_approved": auto_approve,
            **result_meta,
            "slots_count": len(planned_slots),
            "slots": planned_slots,
        }
