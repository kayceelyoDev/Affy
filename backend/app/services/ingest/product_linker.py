import re
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Alias, Order, Post, Product
from backend.app.services.analytics.metrics_queries import _post_manila_date
from backend.app.services.catalog.service import compute_similarity, normalize_title


def _extract_model_tokens(text: str) -> set[str]:
    """Extract alphanumeric model identifiers like X8, X9, RT180S, 10000MAH, V2."""
    tokens = re.findall(r"\b[a-z0-9]{2,}\b", normalize_title(text))
    return {t for t in tokens if any(c.isdigit() for c in t)}


def _has_conflicting_model_token(raw_title: str, candidate_title: str) -> bool:
    """
    Prevent false auto-linking between distinct models like
    'Popcorn BASS X8 PRO' and 'POPCORN BASS X9 PRO'.
    """
    raw_models = _extract_model_tokens(raw_title)
    cand_models = _extract_model_tokens(candidate_title)
    if not raw_models or not cand_models:
        return False
    # Look for short model codes (1-6 chars with digits + letters, e.g. x8 vs x9)
    short_raw = {t for t in raw_models if len(t) <= 6 and any(c.isalpha() for c in t)}
    short_cand = {t for t in cand_models if len(t) <= 6 and any(c.isalpha() for c in t)}
    if short_raw and short_cand and short_raw.isdisjoint(short_cand):
        return True
    return False


async def link_order_to_product(
    db: AsyncSession,
    raw_name: str,
    product_id_tiktok: Optional[str] = None,
    account_id: int = 1,
) -> Tuple[Optional[int], float, bool]:
    """
    Resolve an order's raw product title (and optional TikTok Product ID) to local Product.id.
    Returns (product_id, link_confidence, created_pending_alias).
    """
    acct_id = int(account_id or 1)
    # 1. Exact TikTok Product ID previously linked on an earlier order
    if product_id_tiktok:
        prev_res = await db.execute(
            select(Order.product_id)
            .where(
                Order.account_id == acct_id,
                Order.product_id_tiktok == product_id_tiktok,
                Order.product_id.is_not(None),
            )
            .limit(1)
        )
        prev_pid = prev_res.scalar_one_or_none()
        if prev_pid:
            return prev_pid, 1.0, False

    norm_raw = normalize_title(raw_name or "")
    if not norm_raw:
        return None, 0.0, False

    # 2. Check known aliases (linked or rejected)
    alias_res = await db.execute(
        select(Alias).where(Alias.account_id == acct_id, Alias.normalized_alias == norm_raw)
    )
    existing_alias = alias_res.scalar_one_or_none()
    if existing_alias:
        if existing_alias.status == "linked" and existing_alias.product_id:
            return existing_alias.product_id, existing_alias.confidence, False
        if existing_alias.status == "rejected":
            return None, 0.0, False

    # Also check prefix if screenshot title is truncated with '...'
    is_truncated = raw_name.strip().endswith(("...", "…"))
    stripped_prefix = re.sub(r"(\.\.\.|…)+$", "", norm_raw).strip()

    prod_res = await db.execute(
        select(Product).where(Product.account_id == acct_id, Product.active == True)
    )
    products = prod_res.scalars().all()
    if not products:
        return None, 0.0, False

    best_prod: Optional[Product] = None
    best_score = 0.0

    for p in products:
        if _has_conflicting_model_token(raw_name, p.name):
            continue
        p_norm = normalize_title(p.name)
        if p_norm == norm_raw:
            best_prod = p
            best_score = 1.0
            break

        if is_truncated and len(stripped_prefix) >= 10 and (
            p_norm.startswith(stripped_prefix) or stripped_prefix.startswith(p_norm)
        ):
            score = 0.92
        else:
            score = compute_similarity(raw_name, p.name)
            # Token containment bonus when TikTok appends specs/colors to product name
            raw_toks = set(norm_raw.split())
            p_toks = set(p_norm.split())
            if p_toks and p_toks.issubset(raw_toks) and len(p_toks) >= 2:
                score = max(score, 0.88)

        if score > best_score:
            best_score = score
            best_prod = p

    if best_prod and best_score >= 0.85:
        if not existing_alias:
            db.add(
                Alias(
                    account_id=acct_id,
                    product_id=best_prod.id,
                    raw_alias=raw_name[:255],
                    normalized_alias=norm_raw[:255],
                    confidence=round(best_score, 3),
                    status="linked",
                )
            )
        return best_prod.id, round(best_score, 3), False

    if best_prod and best_score >= 0.55 and not existing_alias:
        db.add(
            Alias(
                account_id=acct_id,
                product_id=best_prod.id,
                raw_alias=raw_name[:255],
                normalized_alias=norm_raw[:255],
                confidence=round(best_score, 3),
                status="pending_review",
            )
        )
        return None, round(best_score, 3), True

    return None, 0.0, False


async def link_order_to_post_detailed(
    db: AsyncSession,
    content_id: Optional[str] = None,
    caption_snippet: Optional[str] = None,
    product_id: Optional[int] = None,
    order_date: Optional[str] = None,
    account_id: int = 1,
) -> Tuple[Optional[int], Optional[str]]:
    """
    3-tier order-to-post attribution ladder:
      1. exact: Order.content_id matches Post.tiktok_item_id or Post.tiktok_video_id
      2. fingerprint: Order caption snippet matches Post.caption
      3. inferred: Same product_id posted within prior 7 days (<= order_date)
    Returns (post_id, attribution_method).
    """
    acct_id = int(account_id or 1)
    if content_id:
        clean_cid = str(content_id).strip()
        if clean_cid:
            res = await db.execute(
                select(Post.id).where(
                    Post.account_id == acct_id,
                    (Post.tiktok_item_id == clean_cid) | (Post.tiktok_video_id == clean_cid),
                ).limit(1)
            )
            pid = res.scalar_one_or_none()
            if pid:
                return pid, "exact"

    if caption_snippet and len(caption_snippet.strip()) >= 12:
        needle = re.sub(r"(\.\.\.|…)+$", "", caption_snippet.strip())[:40]
        if len(needle) >= 12:
            res = await db.execute(
                select(Post.id).where(
                    Post.account_id == acct_id,
                    Post.caption.ilike(f"%{needle}%"),
                ).limit(1)
            )
            pid = res.scalar_one_or_none()
            if pid:
                return pid, "fingerprint"

    if product_id and order_date:
        try:
            o_dt = datetime.strptime(str(order_date).strip()[:10], "%Y-%m-%d")
            win_start = (o_dt - timedelta(days=7)).strftime("%Y-%m-%d")
            o_date_str = o_dt.strftime("%Y-%m-%d")
        except Exception:
            win_start = None
            o_date_str = None

        if o_date_str and win_start:
            posts = list(
                (
                    await db.execute(
                        select(Post)
                        .where(
                            Post.account_id == acct_id,
                            Post.product_id == int(product_id),
                        )
                        .order_by(Post.posted_at.desc(), Post.created_at.desc(), Post.id.desc())
                    )
                )
                .scalars()
                .all()
            )
            best_post: Optional[Post] = None
            best_pdate = ""
            for p in posts:
                pdate = _post_manila_date(p)
                if win_start <= pdate <= o_date_str and pdate >= best_pdate:
                    best_pdate = pdate
                    best_post = p
            if best_post:
                return best_post.id, "inferred"

    return None, None


async def link_order_to_post(
    db: AsyncSession,
    content_id: Optional[str] = None,
    caption_snippet: Optional[str] = None,
    product_id: Optional[int] = None,
    order_date: Optional[str] = None,
    account_id: int = 1,
) -> Optional[int]:
    """Match an order to a published Post (returns post_id only for backwards compatibility)."""
    pid, _ = await link_order_to_post_detailed(
        db,
        content_id=content_id,
        caption_snippet=caption_snippet,
        product_id=product_id,
        order_date=order_date,
        account_id=account_id,
    )
    return pid


async def backfill_order_post_links(db: AsyncSession, account_id: int = 1) -> Dict[str, int]:
    """
    Safely reconcile unlinked orders to products/posts using exact -> fingerprint -> inferred tiers.
    Never overwrites existing 'exact' links or wipes existing data.
    """
    acct_id = int(account_id or 1)
    orders = list(
        (
            await db.execute(
                select(Order).where(
                    Order.account_id == acct_id,
                    Order.product_id.is_(None)
                    | Order.matched_post_id.is_(None)
                    | Order.attribution_method.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )

    reconciled_products = 0
    reconciled_posts = 0
    for o in orders:
        if not o.product_id:
            pid, _, _ = await link_order_to_product(
                db,
                raw_name=o.product_name_raw,
                product_id_tiktok=o.product_id_tiktok,
                account_id=acct_id,
            )
            if pid:
                o.product_id = pid
                reconciled_products += 1

        if o.matched_post_id and o.attribution_method == "exact":
            if not o.product_id:
                mp = await db.get(Post, o.matched_post_id)
                if mp and mp.product_id:
                    o.product_id = mp.product_id
                    reconciled_products += 1
            continue

        if o.matched_post_id and not o.attribution_method:
            mp = await db.get(Post, o.matched_post_id)
            if mp and o.content_id and o.content_id in (mp.tiktok_item_id, mp.tiktok_video_id):
                o.attribution_method = "exact"
            else:
                o.attribution_method = "fingerprint"
            if mp and mp.product_id and not o.product_id:
                o.product_id = mp.product_id
                reconciled_products += 1
            continue

        if not o.matched_post_id:
            post_id, method = await link_order_to_post_detailed(
                db,
                content_id=o.content_id,
                product_id=o.product_id,
                order_date=o.order_date,
                account_id=acct_id,
            )
            if post_id:
                o.matched_post_id = post_id
                o.attribution_method = method
                reconciled_posts += 1
                if not o.product_id:
                    mp = await db.get(Post, post_id)
                    if mp and mp.product_id:
                        o.product_id = mp.product_id
                        reconciled_products += 1

    await db.flush()
    return {
        "checked_orders": len(orders),
        "reconciled_products": reconciled_products,
        "reconciled_posts": reconciled_posts,
    }
