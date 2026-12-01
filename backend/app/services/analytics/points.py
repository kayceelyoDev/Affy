import hashlib
import json
import random
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Order, PlanSlot, PointEvent, Post, Product
from backend.app.services.account_config import get_setting
from backend.app.services.analytics.metrics_queries import (
    _post_manila_date,
    get_latest_metrics_per_post,
)

MANILA_TZ = ZoneInfo("Asia/Manila")

DEFAULT_HOOK_POOL = [
    "Classic Hook",
    "Problem-Solution",
    "Direct Demo",
    "Curiosity Gap",
    "Social Proof / Review",
    "Price Drop / Value",
]


def _safe_float(val: Optional[str], default: float, lo: float, hi: float) -> float:
    try:
        num = float(str(val).strip()) if val is not None else default
    except (TypeError, ValueError):
        num = default
    return max(lo, min(hi, num))


def _safe_int(val: Optional[str], default: int, lo: int, hi: int) -> int:
    try:
        num = int(float(str(val).strip())) if val is not None else default
    except (TypeError, ValueError):
        num = default
    return max(lo, min(hi, num))


async def load_planner_points_config(db: AsyncSession, account_id: int = 1) -> Dict[str, Any]:
    """Load configurable points-based planner settings for an account."""
    acct_id = int(account_id or 1)
    decay_half_life = _safe_float(
        await get_setting(db, "PLANNER_DECAY_HALF_LIFE_DAYS", account_id=acct_id),
        14.0,
        3.0,
        60.0,
    )
    maturity_hours = _safe_float(
        await get_setting(db, "PLANNER_MATURITY_HOURS", account_id=acct_id),
        48.0,
        6.0,
        168.0,
    )
    cooldown_days = _safe_int(
        await get_setting(db, "PLANNER_COOLDOWN_DAYS", account_id=acct_id),
        10,
        1,
        30,
    )
    slots_per_day = _safe_int(
        await get_setting(db, "PLANNER_SLOTS_PER_DAY", account_id=acct_id),
        6,
        1,
        12,
    )
    discovery_min = _safe_int(
        await get_setting(db, "PLANNER_DISCOVERY_MIN", account_id=acct_id),
        2,
        0,
        6,
    )
    discovery_max = _safe_int(
        await get_setting(db, "PLANNER_DISCOVERY_MAX", account_id=acct_id),
        3,
        0,
        6,
    )
    if discovery_max < discovery_min:
        discovery_max = discovery_min
    winner_threshold = _safe_float(
        await get_setting(db, "PLANNER_WINNER_THRESHOLD", account_id=acct_id),
        6.0,
        1.0,
        50.0,
    )
    return {
        "decay_half_life_days": decay_half_life,
        "maturity_hours": maturity_hours,
        "cooldown_days": cooldown_days,
        "slots_per_day": slots_per_day,
        "discovery_min": discovery_min,
        "discovery_max": discovery_max,
        "winner_threshold": winner_threshold,
    }


def decay_weight(event_date_str: Optional[str], as_of_date_str: str, half_life_days: float = 14.0) -> float:
    """Exponential time-decay multiplier with configurable half-life (default 14 days)."""
    if not event_date_str:
        return 1.0
    try:
        ev_d = date.fromisoformat(str(event_date_str).strip()[:10])
        ref_d = date.fromisoformat(str(as_of_date_str).strip()[:10])
    except ValueError:
        return 1.0
    age_days = max(0.0, float((ref_d - ev_d).days))
    return 0.5 ** (age_days / max(1.0, float(half_life_days)))


def _post_utc_dt(post: Post) -> Optional[datetime]:
    dt = post.posted_at or post.created_at
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _as_of_bounds(as_of_date: Optional[str]) -> Tuple[str, datetime]:
    if as_of_date:
        clean = str(as_of_date).strip()[:10]
        try:
            d = date.fromisoformat(clean)
            end_manila = datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=MANILA_TZ)
            return d.isoformat(), end_manila.astimezone(timezone.utc)
        except ValueError:
            pass
    now_manila = datetime.now(MANILA_TZ)
    return now_manila.strftime("%Y-%m-%d"), now_manila.astimezone(timezone.utc)


def _extract_caption_template(post: Post) -> Optional[str]:
    if not post.extra_json:
        return None
    try:
        payload = json.loads(post.extra_json)
        if isinstance(payload, dict):
            tpl = payload.get("caption_template")
            return str(tpl) if tpl else None
    except Exception:
        return None
    return None


def _resolve_hook_style(post: Post, slot_hook: Optional[str]) -> Optional[str]:
    extra_hook: Optional[str] = None
    if post.extra_json:
        try:
            payload = json.loads(post.extra_json)
            if isinstance(payload, dict) and payload.get("hook_style"):
                extra_hook = str(payload["hook_style"])
        except Exception:
            pass
    if extra_hook:
        return extra_hook
    if slot_hook and slot_hook in DEFAULT_HOOK_POOL:
        return slot_hook
    if post.hook_style and post.hook_style in DEFAULT_HOOK_POOL:
        return post.hook_style
    return slot_hook or post.hook_style


def _metric_eng_rate(views: int, likes: int, comments: int, shares: int, raw_eng_rate: Optional[float]) -> float:
    if raw_eng_rate is not None and float(raw_eng_rate) > 0:
        return float(raw_eng_rate)
    if views > 0 and (likes + comments + shares) > 0:
        return ((likes + comments + shares) / float(views)) * 100.0
    return 0.0


async def evaluate_post_points(
    db: AsyncSession,
    account_id: int = 1,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Idempotently grade all published/tracked posts into the `point_events` ledger
    using 30-day rolling account medians, 48h maturity windows, and attributed sales.
    Safe to re-run repeatedly without creating duplicate point rows.
    """
    acct_id = int(account_id or 1)
    cfg = await load_planner_points_config(db, account_id=acct_id)
    as_of_str, as_of_utc = _as_of_bounds(as_of_date)
    window_30d_start = (date.fromisoformat(as_of_str) - timedelta(days=30)).isoformat()
    maturity_hours = float(cfg["maturity_hours"])

    posts = list(
        (
            await db.execute(
                select(Post).where(Post.account_id == acct_id, Post.status != "failed").order_by(Post.id.asc())
            )
        )
        .scalars()
        .all()
    )

    slot_hook_by_post: Dict[int, str] = {}
    slot_rows = (
        await db.execute(
            select(PlanSlot.post_id, PlanSlot.hook_style).where(
                PlanSlot.account_id == acct_id,
                PlanSlot.post_id.is_not(None),
            )
        )
    ).all()
    for pid_link, hstyle in slot_rows:
        if pid_link and hstyle:
            slot_hook_by_post[int(pid_link)] = hstyle

    latest_metrics = await get_latest_metrics_per_post(
        db,
        account_id=acct_id,
        end_date=as_of_str,
        post_ids=[p.id for p in posts],
    )

    orders = list(
        (
            await db.execute(
                select(Order).where(
                    Order.account_id == acct_id,
                    Order.matched_post_id.is_not(None),
                    Order.status_stage.notin_(["cancelled", "refunded", "unpaid"]),
                )
            )
        )
        .scalars()
        .all()
    )
    orders_by_post: Dict[int, List[Order]] = {}
    for o in orders:
        if o.matched_post_id:
            if o.order_date and o.order_date > as_of_str:
                continue
            orders_by_post.setdefault(int(o.matched_post_id), []).append(o)

    # Compute 30-day account baseline medians across matured posts with metrics
    views_sample: List[float] = []
    eng_sample: List[float] = []
    watch_sample: List[float] = []

    post_meta: Dict[int, Dict[str, Any]] = {}
    for p in posts:
        p_utc = _post_utc_dt(p)
        p_date = _post_manila_date(p)
        if p_utc is None or p_date > as_of_str:
            continue
        age_hours = max(0.0, (as_of_utc - p_utc).total_seconds() / 3600.0)
        m = latest_metrics.get(p.id)
        p_orders = orders_by_post.get(p.id, [])
        if p.status == "ready_to_post" and m is None and not p_orders:
            continue
        post_meta[p.id] = {
            "post": p,
            "post_date": p_date,
            "age_hours": age_hours,
            "metric": m,
            "orders": p_orders,
            "hook_style": _resolve_hook_style(p, slot_hook_by_post.get(p.id)),
            "caption_template": _extract_caption_template(p),
        }
        if age_hours >= maturity_hours and m is not None and window_30d_start <= p_date <= as_of_str:
            v = int(m.views or 0)
            views_sample.append(float(v))
            eng_sample.append(
                _metric_eng_rate(
                    v,
                    int(m.likes or 0),
                    int(m.comments or 0),
                    int(m.shares or 0),
                    m.engagement_rate,
                )
            )
            if m.avg_watch_time_sec is not None and float(m.avg_watch_time_sec) > 0:
                watch_sample.append(float(m.avg_watch_time_sec))

    if len(views_sample) >= 3:
        median_views = max(30.0, float(statistics.median(views_sample)))
        median_eng = max(0.3, float(statistics.median(eng_sample))) if eng_sample else 0.5
        median_watch = float(statistics.median(watch_sample)) if len(watch_sample) >= 3 else 3.0
    else:
        median_views = 250.0
        median_eng = 0.5
        median_watch = 3.0

    # Existing ledger entries for idempotent upsert
    existing_events = list(
        (await db.execute(select(PointEvent).where(PointEvent.account_id == acct_id))).scalars().all()
    )
    existing_map: Dict[Tuple[int, str, str], PointEvent] = {
        (int(ev.post_id), ev.stage, ev.kind): ev for ev in existing_events
    }

    desired: Dict[Tuple[int, str, str], Tuple[float, Dict[str, Any], Dict[str, Any]]] = {}
    matured_posts = 0

    for pid, meta in post_meta.items():
        p: Post = meta["post"]
        m = meta["metric"]
        p_orders: List[Order] = meta["orders"]
        age_hours: float = meta["age_hours"]
        is_matured = age_hours >= maturity_hours and m is not None
        if is_matured:
            matured_posts += 1

        if is_matured and m is not None:
            views = int(m.views or 0)
            likes = int(m.likes or 0)
            comments = int(m.comments or 0)
            shares = int(m.shares or 0)
            reactions = likes + comments + shares
            eng_rate = _metric_eng_rate(views, likes, comments, shares, m.engagement_rate)
            avg_watch = float(m.avg_watch_time_sec) if m.avg_watch_time_sec is not None else 0.0

            view_pts = 0.0
            view_tier_label = "baseline"
            if views >= 2.0 * median_views and views >= 50:
                view_pts = 3.0
                view_tier_label = ">=2.0x median"
            elif views >= 1.25 * median_views and views >= 50:
                view_pts = 2.0
                view_tier_label = ">=1.25x median"
            elif views >= 0.75 * median_views and views >= 30:
                view_pts = 1.0
                view_tier_label = ">=0.75x median"
            elif views < 0.5 * median_views and reactions == 0 and len(p_orders) == 0:
                view_pts = -1.0
                view_tier_label = "<0.5x median & 0 eng"

            desired[(pid, "48h", "views")] = (
                view_pts,
                {
                    "views": views,
                    "median_views": round(median_views, 1),
                    "rule": view_tier_label,
                },
                meta,
            )

            if eng_rate >= max(median_eng, 0.5) and views >= 100:
                desired[(pid, "48h", "engagement")] = (
                    1.0,
                    {
                        "eng_rate": round(eng_rate, 2),
                        "median_eng": round(median_eng, 2),
                        "views": views,
                    },
                    meta,
                )

            if avg_watch >= median_watch and avg_watch > 0 and views >= 50:
                desired[(pid, "48h", "watch")] = (
                    1.0,
                    {
                        "avg_watch_sec": round(avg_watch, 2),
                        "median_watch_sec": round(median_watch, 2),
                    },
                    meta,
                )

        if p_orders:
            exact_cnt = sum(1 for o in p_orders if getattr(o, "attribution_method", None) != "inferred")
            inferred_cnt = len(p_orders) - exact_cnt
            sales_pts = min(9.0, round(exact_cnt * 3.0 + inferred_cnt * 1.5, 2))
            if sales_pts > 0:
                desired[(pid, "7d", "sales")] = (
                    sales_pts,
                    {
                        "orders": len(p_orders),
                        "exact_orders": exact_cnt,
                        "inferred_orders": inferred_cnt,
                    },
                    meta,
                )
            total_comm = sum(
                float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))
                for o in p_orders
            )
            if total_comm >= 20.0:
                desired[(pid, "14d", "commission")] = (
                    2.0,
                    {"commission": round(total_comm, 2), "orders": len(p_orders)},
                    meta,
                )

    events_upserted = 0
    for key, (pts, detail, meta) in desired.items():
        pid, stage, kind = key
        p = meta["post"]
        detail_str = json.dumps(detail)
        ev = existing_map.get(key)
        if ev:
            changed = (
                ev.points != pts
                or ev.detail_json != detail_str
                or ev.product_id != p.product_id
                or ev.hook_style != meta["hook_style"]
                or ev.style_id != p.style_id
                or ev.event_date != meta["post_date"]
            )
            if changed:
                ev.points = pts
                ev.detail_json = detail_str
                ev.product_id = p.product_id
                ev.hook_style = meta["hook_style"]
                ev.style_id = p.style_id
                ev.caption_template = meta["caption_template"]
                ev.event_date = meta["post_date"]
                events_upserted += 1
        else:
            db.add(
                PointEvent(
                    account_id=acct_id,
                    post_id=pid,
                    product_id=p.product_id,
                    hook_style=meta["hook_style"],
                    style_id=p.style_id,
                    caption_template=meta["caption_template"],
                    stage=stage,
                    kind=kind,
                    points=pts,
                    detail_json=detail_str,
                    event_date=meta["post_date"],
                )
            )
            events_upserted += 1

    # Remove stale events for posts in post_meta that no longer qualify (e.g., views improved above penalty)
    for key, ev in existing_map.items():
        if key[0] in post_meta and key not in desired:
            await db.delete(ev)

    await db.commit()
    baselines = {
        "median_views": round(median_views, 1),
        "median_eng_rate": round(median_eng, 2),
        "median_watch_sec": round(median_watch, 2),
        "sample_size": len(views_sample),
    }
    return {
        "as_of_date": as_of_str,
        "evaluated_posts": len(post_meta),
        "matured_posts": matured_posts,
        "events_upserted": events_upserted,
        "baselines": baselines,
        "learning_mode": matured_posts < 12,
    }


async def get_hook_points_leaderboard(
    db: AsyncSession,
    account_id: int = 1,
    as_of_date: Optional[str] = None,
    product_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Aggregate time-decayed points per hook style from the PointEvent ledger."""
    acct_id = int(account_id or 1)
    cfg = await load_planner_points_config(db, account_id=acct_id)
    as_of_str, _ = _as_of_bounds(as_of_date)
    half_life = float(cfg["decay_half_life_days"])

    ev_stmt = select(PointEvent).where(
        PointEvent.account_id == acct_id,
        PointEvent.hook_style.is_not(None),
        PointEvent.event_date <= as_of_str,
    )
    if product_id is not None:
        ev_stmt = ev_stmt.where(PointEvent.product_id == int(product_id))
    events = list((await db.execute(ev_stmt)).scalars().all())

    post_stmt = select(Post.id, Post.hook_style).where(
        Post.account_id == acct_id,
        Post.hook_style.is_not(None),
    )
    if product_id is not None:
        post_stmt = post_stmt.where(Post.product_id == int(product_id))
    post_rows = (await db.execute(post_stmt)).all()

    hook_posts: Dict[str, set[int]] = {}
    for pid, hs in post_rows:
        if hs:
            hook_posts.setdefault(hs, set()).add(int(pid))

    by_hook_post: Dict[str, Dict[int, float]] = {}
    for ev in events:
        hs = ev.hook_style or "Classic Hook"
        w = decay_weight(ev.event_date, as_of_str, half_life)
        hook_posts.setdefault(hs, set()).add(int(ev.post_id))
        by_hook_post.setdefault(hs, {})[int(ev.post_id)] = (
            by_hook_post.get(hs, {}).get(int(ev.post_id), 0.0) + (float(ev.points) * w)
        )

    all_hook_names = list(dict.fromkeys([*DEFAULT_HOOK_POOL, *list(hook_posts.keys())]))
    out: List[Dict[str, Any]] = []
    for hs in all_hook_names:
        post_scores = by_hook_post.get(hs, {})
        posts_cnt = len(hook_posts.get(hs, set()))
        decayed_sum = round(sum(post_scores.values()), 2)
        wins = sum(1 for sc in post_scores.values() if sc > 0)
        losses = sum(1 for sc in post_scores.values() if sc < 0)
        avg_pts = round(decayed_sum / len(post_scores), 2) if post_scores else 0.0
        out.append({
            "hook_style": hs,
            "posts_count": posts_cnt,
            "matured_posts": len(post_scores),
            "decayed_points": decayed_sum,
            "avg_points_per_post": avg_pts,
            "wins": wins,
            "losses": losses,
        })

    out.sort(key=lambda r: (r["decayed_points"], r["avg_points_per_post"], r["posts_count"]), reverse=True)
    return out


def select_hook_thompson(
    hook_stats: List[Dict[str, Any]],
    available_hooks: Sequence[str],
    used_hooks_today: Sequence[str],
    date_str: str,
    slot_index: int,
    product_id: int,
    explore_rate: float = 0.20,
) -> Tuple[str, str]:
    """
    Choose a hook angle using Beta Thompson Sampling with exploration for under-tested angles.
    Uses a deterministic seed per (date, slot_index, product_id) for reproducibility.
    """
    pool = list(available_hooks) or list(DEFAULT_HOOK_POOL)
    unused = [h for h in pool if h not in used_hooks_today]
    cand_hooks = unused if unused else pool

    seed_int = int(hashlib.sha256(f"{date_str}:{slot_index}:{product_id}".encode()).hexdigest()[:12], 16)
    rng = random.Random(seed_int)

    stats_by_name = {row["hook_style"]: row for row in (hook_stats or [])}
    under_tested = [h for h in cand_hooks if stats_by_name.get(h, {}).get("matured_posts", 0) < 2]

    if under_tested and (rng.random() < explore_rate or all(stats_by_name.get(h, {}).get("matured_posts", 0) == 0 for h in cand_hooks)):
        chosen = under_tested[rng.randrange(len(under_tested))]
        m_cnt = stats_by_name.get(chosen, {}).get("matured_posts", 0)
        return chosen, f"Exploration: testing '{chosen}' ({m_cnt} matured post(s))"

    best_hook = cand_hooks[0]
    best_sample = -1.0
    for h in cand_hooks:
        row = stats_by_name.get(h, {})
        decayed = float(row.get("decayed_points", 0.0) or 0.0)
        wins = int(row.get("wins", 0) or 0)
        losses = int(row.get("losses", 0) or 0)
        alpha = 1.0 + max(0.0, decayed * 0.5) + wins
        beta = 1.0 + max(0.0, -decayed * 0.5) + losses
        draw = rng.betavariate(alpha, beta)
        if draw > best_sample:
            best_sample = draw
            best_hook = h

    chosen_row = stats_by_name.get(best_hook, {})
    pts = float(chosen_row.get("decayed_points", 0.0) or 0.0)
    n_posts = int(chosen_row.get("matured_posts", 0) or 0)
    if n_posts == 0:
        return best_hook, f"Cold-start variety: '{best_hook}'"
    sign = "+" if pts >= 0 else ""
    return best_hook, f"Thompson sampling: '{best_hook}' ({sign}{pts:.1f} decayed pts across {n_posts} posts)"


async def get_top_winning_hooks_for_product(
    db: AsyncSession,
    account_id: int = 1,
    product_id: Optional[int] = None,
    limit: int = 3,
) -> List[Dict[str, Any]]:
    """Fetch top-scoring historical post hooks/captions to guide SEO hook generation."""
    acct_id = int(account_id or 1)
    ev_stmt = select(PointEvent).where(PointEvent.account_id == acct_id)
    if product_id is not None:
        ev_stmt = ev_stmt.where(PointEvent.product_id == int(product_id))
    events = list((await db.execute(ev_stmt)).scalars().all())
    if not events and product_id is not None:
        # Fallback to account-wide top winning hooks
        events = list(
            (await db.execute(select(PointEvent).where(PointEvent.account_id == acct_id))).scalars().all()
        )
    if not events:
        return []

    pts_by_post: Dict[int, float] = {}
    for ev in events:
        pts_by_post[int(ev.post_id)] = pts_by_post.get(int(ev.post_id), 0.0) + float(ev.points)

    top_post_ids = [
        pid for pid, sc in sorted(pts_by_post.items(), key=lambda x: x[1], reverse=True) if sc > 0
    ][: limit * 2]
    if not top_post_ids:
        return []

    posts = list((await db.execute(select(Post).where(Post.id.in_(top_post_ids)))).scalars().all())
    latest_m = await get_latest_metrics_per_post(db, account_id=acct_id, post_ids=top_post_ids)
    post_map = {p.id: p for p in posts}

    examples: List[Dict[str, Any]] = []
    for pid in top_post_ids:
        p = post_map.get(pid)
        if not p or not (p.caption or p.hook_style):
            continue
        snippet = (p.caption or p.hook_style or "").strip().replace("\n", " ")[:120]
        m = latest_m.get(pid)
        examples.append({
            "post_id": pid,
            "hook_style": p.hook_style,
            "caption_snippet": snippet,
            "views": int(m.views or 0) if m else 0,
            "points": round(pts_by_post.get(pid, 0.0), 2),
        })
        if len(examples) >= limit:
            break
    return examples


async def get_product_points_leaderboard(
    db: AsyncSession,
    account_id: int = 1,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Read-only product & hook points leaderboard with 14d half-life decay, 7d delta trends,
    tiers (WINNER/RISING/NEUTRAL/COLD), cooldown detection, and recent point event breakdown.
    Safe to call inside dry-run planning without mutating DB state.
    """
    acct_id = int(account_id or 1)
    cfg = await load_planner_points_config(db, account_id=acct_id)
    as_of_str, _ = _as_of_bounds(as_of_date)
    as_of_d = date.fromisoformat(as_of_str)
    prev_7d_str = (as_of_d - timedelta(days=7)).isoformat()
    yesterday_str = (as_of_d - timedelta(days=1)).isoformat()
    three_days_ago_str = (as_of_d - timedelta(days=3)).isoformat()
    half_life = float(cfg["decay_half_life_days"])
    cooldown_days = int(cfg["cooldown_days"])
    winner_threshold = float(cfg["winner_threshold"])

    products = list(
        (
            await db.execute(
                select(Product).where(Product.account_id == acct_id, Product.active == True).order_by(Product.id.asc())
            )
        )
        .scalars()
        .all()
    )
    events = list(
        (
            await db.execute(
                select(PointEvent)
                .where(PointEvent.account_id == acct_id, PointEvent.event_date <= as_of_str)
                .order_by(PointEvent.event_date.desc(), PointEvent.id.desc())
            )
        )
        .scalars()
        .all()
    )
    posts = list((await db.execute(select(Post).where(Post.account_id == acct_id))).scalars().all())
    orders = list(
        (
            await db.execute(
                select(Order).where(
                    Order.account_id == acct_id,
                    Order.product_id.is_not(None),
                    Order.status_stage.notin_(["cancelled", "refunded"]),
                )
            )
        )
        .scalars()
        .all()
    )

    latest_metrics = await get_latest_metrics_per_post(
        db,
        account_id=acct_id,
        end_date=as_of_str,
        post_ids=[p.id for p in posts],
    )

    events_by_prod: Dict[int, List[PointEvent]] = {}
    matured_post_ids: set[int] = set()
    for ev in events:
        if ev.stage == "48h":
            matured_post_ids.add(int(ev.post_id))
        if ev.product_id:
            events_by_prod.setdefault(int(ev.product_id), []).append(ev)

    posts_by_prod: Dict[int, List[Post]] = {}
    for p in posts:
        pdate = _post_manila_date(p)
        if pdate <= as_of_str and p.product_id:
            posts_by_prod.setdefault(int(p.product_id), []).append(p)

    orders_by_prod: Dict[int, int] = {}
    for o in orders:
        if o.product_id and (not o.order_date or o.order_date <= as_of_str):
            orders_by_prod[int(o.product_id)] = orders_by_prod.get(int(o.product_id), 0) + 1

    leaderboard: List[Dict[str, Any]] = []
    for prod in products:
        prod_events = events_by_prod.get(prod.id, [])
        prod_posts = posts_by_prod.get(prod.id, [])

        decayed_now = 0.0
        raw_sum = 0.0
        decayed_prev_7d = 0.0
        prod_matured_posts: set[int] = set()
        recent_items: List[Dict[str, Any]] = []

        for ev in prod_events:
            if ev.stage == "48h":
                prod_matured_posts.add(int(ev.post_id))
            w_now = decay_weight(ev.event_date, as_of_str, half_life)
            pts = float(ev.points)
            decayed_pts = pts * w_now
            decayed_now += decayed_pts
            raw_sum += pts
            if ev.event_date <= prev_7d_str:
                decayed_prev_7d += pts * decay_weight(ev.event_date, prev_7d_str, half_life)

            if len(recent_items) < 6:
                try:
                    det = json.loads(ev.detail_json) if ev.detail_json else {}
                except Exception:
                    det = {}
                recent_items.append({
                    "post_id": ev.post_id,
                    "stage": ev.stage,
                    "kind": ev.kind,
                    "raw_points": round(pts, 2),
                    "decayed_points": round(decayed_pts, 2),
                    "decay_weight": round(w_now, 3),
                    "event_date": ev.event_date,
                    "hook_style": ev.hook_style,
                    "detail": det,
                })

        post_dates = [_post_manila_date(p) for p in prod_posts]
        last_posted_date = max(post_dates) if post_dates else None
        days_since_last_post: Optional[int] = None
        if last_posted_date:
            try:
                days_since_last_post = max(0, (as_of_d - date.fromisoformat(last_posted_date)).days)
            except ValueError:
                days_since_last_post = None

        posts_last_3d = sum(1 for d_str in post_dates if three_days_ago_str <= d_str <= yesterday_str)
        posted_yesterday = last_posted_date == yesterday_str
        total_views = sum(int(latest_metrics[p.id].views or 0) for p in prod_posts if p.id in latest_metrics)

        pts_rounded = round(decayed_now, 2)
        prev_rounded = round(decayed_prev_7d, 2)
        delta_7d = round(pts_rounded - prev_rounded, 2)
        m_cnt = len(prod_matured_posts)

        if m_cnt == 0:
            trend = "NEW"
        elif delta_7d >= 0.5:
            trend = "UP"
        elif delta_7d <= -0.5:
            trend = "DOWN"
        else:
            trend = "STABLE"

        if pts_rounded >= winner_threshold:
            tier = "WINNER"
        elif pts_rounded >= 2.0:
            tier = "RISING"
        elif pts_rounded <= -2.0:
            tier = "COLD"
        else:
            tier = "NEUTRAL"

        in_cooldown = (
            m_cnt >= 3
            and pts_rounded <= -2.0
            and days_since_last_post is not None
            and days_since_last_post < cooldown_days
        )
        cooldown_rem = (cooldown_days - days_since_last_post) if (in_cooldown and days_since_last_post is not None) else 0

        leaderboard.append({
            "product_id": prod.id,
            "product_name": prod.name,
            "category": prod.category,
            "points": pts_rounded,
            "raw_points": round(raw_sum, 2),
            "points_7d_ago": prev_rounded,
            "delta_7d": delta_7d,
            "trend": trend,
            "tier": tier,
            "matured_posts": m_cnt,
            "total_posts": len(prod_posts),
            "total_views": total_views,
            "total_orders": orders_by_prod.get(prod.id, 0),
            "last_posted_date": last_posted_date,
            "days_since_last_post": days_since_last_post,
            "posts_last_3d": posts_last_3d,
            "posted_yesterday": posted_yesterday,
            "in_cooldown": in_cooldown,
            "cooldown_remaining_days": max(0, int(cooldown_rem)),
            "recent_events": recent_items,
        })

    leaderboard.sort(key=lambda x: (x["points"], x["total_views"], -x["product_id"]), reverse=True)
    hooks = await get_hook_points_leaderboard(db, account_id=acct_id, as_of_date=as_of_str)
    matured_total = len(matured_post_ids)

    # Include latest baselines snapshot if available (30d sample median)
    view_vals = [float(latest_metrics[pid].views or 0) for pid in matured_post_ids if pid in latest_metrics]
    if len(view_vals) >= 3:
        median_views = round(max(30.0, float(statistics.median(view_vals))), 1)
    else:
        median_views = 250.0

    return {
        "account_id": acct_id,
        "as_of_date": as_of_str,
        "config": cfg,
        "matured_posts_count": matured_total,
        "learning_mode": matured_total < 12,
        "baselines": {
            "median_views": median_views,
            "sample_size": len(view_vals),
        },
        "products": leaderboard,
        "hooks": hooks,
    }
