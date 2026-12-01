import re
import random
import uuid
from typing import Optional, List, Tuple, Dict, Any
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc

from backend.app.models.models import Post, PostMetricDaily, Order, Setting
from backend.app.core.logging import logger

DEFAULT_BANNED_CLAIMS = [
    "cure",
    "gamot",
    "pang-pagaling",
    "100% guarantee",
    "guaranteed",
    "miracle",
    "fda approved",
    "slimming",
    "weight loss",
    "instant whitening",
    "pampaputi agad",
    "money back guarantee",
    "zero risk",
    "no side effects",
]

DEFAULT_HOOK_STYLES = [
    "Classic Hook",
    "Problem-Solution",
    "Curiosity Gap",
    "Secret Hack",
    "Before-After",
    "Price-Drop Alert",
    "Direct Recommendation",
]

DEFAULT_CTA = "Check the yellow basket below! 👇"
DEFAULT_HASHTAGS = "#fyp #tiktokshop #tiktokmademebuyit #budolfinds"

TAGLISH_TEMPLATES = [
    "{hook_text}! 🔥 Legit na legit itong {product_name}. Sobrang sulit ng quality, promise! {cta} {hashtags}",
    "Ito na ang sign mo! {hook_text}! ✨ Grabe ang convenience ng {product_name}. Highly recommended! {cta} {hashtags}",
    "Bakit ngayon ko lang nalaman to?! {hook_text}! 😱 Sobrang ganda ng {product_name}, must-have talaga! {cta} {hashtags}",
    "Viral find alert! {hook_text}! 💯 Tested and proven ang {product_name}. Wag pahuli guys! {cta} {hashtags}",
    "Honest review: {hook_text}! 🙌 Napaka-useful ng {product_name} sa daily routine ko. {cta} {hashtags}",
]

class CaptionService:
    @staticmethod
    def generate_fingerprint(slot_id: Optional[int] = None, salt: Optional[str] = None) -> str:
        """
        Generates a unique, normalized fingerprint tracked internally in DB
        for order-to-post attribution matching without prefixing captions.
        """
        sid = slot_id if slot_id is not None else random.randint(100, 999)
        code = salt if salt else uuid.uuid4().hex[:4].upper()
        return f"[TTC-{sid:03d}-{code}]"

    @staticmethod
    def strip_fingerprint_prefix(text: Optional[str]) -> str:
        if not text:
            return ""
        return re.sub(r"^\s*\[TTC-[^\]]+\]\s*", "", text).strip()

    @staticmethod
    def filter_banned_claims(text: str, banned_list: Optional[List[str]] = None) -> Tuple[str, List[str]]:
        """
        Scans text for banned marketing claims and sanitizes them.
        Returns (sanitized_text, list_of_detected_violations).
        """
        active_banned = banned_list or DEFAULT_BANNED_CLAIMS
        detected = []
        sanitized = text

        for claim in active_banned:
            pattern = re.compile(r'\b' + re.escape(claim) + r'\b', re.IGNORECASE)
            if pattern.search(sanitized):
                detected.append(claim)
                # Sanitize by replacing with generic safe term
                sanitized = pattern.sub("proven quality", sanitized)

        return sanitized, detected

    @classmethod
    def generate_caption_with_meta(
        cls,
        product_name: str,
        hook_text: str,
        slot_id: Optional[int] = None,
        custom_cta: Optional[str] = None,
        banned_list: Optional[List[str]] = None,
        fingerprint: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        """Generates a Taglish caption and also returns the chosen template identifier."""
        fp = fingerprint or cls.generate_fingerprint(slot_id)
        cta = custom_cta or DEFAULT_CTA

        tpl_idx = random.randrange(len(TAGLISH_TEMPLATES))
        template = TAGLISH_TEMPLATES[tpl_idx]
        raw_caption = template.format(
            fingerprint=fp,
            hook_text=hook_text.strip(),
            product_name=product_name.strip(),
            cta=cta,
            hashtags=DEFAULT_HASHTAGS,
        )

        sanitized_caption, violations = cls.filter_banned_claims(raw_caption, banned_list)
        if violations:
            logger.warning("Sanitized banned claims in caption", violations=violations, fp=fp)

        sanitized_caption = cls.strip_fingerprint_prefix(sanitized_caption)
        return sanitized_caption, fp, f"tpl_{tpl_idx}"

    @classmethod
    def generate_caption(
        cls,
        product_name: str,
        hook_text: str,
        slot_id: Optional[int] = None,
        custom_cta: Optional[str] = None,
        banned_list: Optional[List[str]] = None,
        fingerprint: Optional[str] = None,
    ) -> Tuple[str, str]:
        """
        Generates a high-converting Taglish caption with hook, unique fingerprint,
        product benefits, CTA, and hashtag stack. Sanitizes against banned claims.
        """
        sanitized_caption, fp, _ = cls.generate_caption_with_meta(
            product_name=product_name,
            hook_text=hook_text,
            slot_id=slot_id,
            custom_cta=custom_cta,
            banned_list=banned_list,
            fingerprint=fingerprint,
        )
        return sanitized_caption, fp


class HookLearningEngine:
    @staticmethod
    async def get_hook_performance(
        db: AsyncSession,
        product_id: Optional[int] = None,
        account_id: int = 1,
    ) -> List[Dict[str, Any]]:
        """
        Aggregates historical performance per hook style using latest deduplicated
        PostMetricDaily snapshots per post and non-cancelled Orders.
        """
        from backend.app.services.analytics.metrics_queries import get_latest_metrics_per_post

        acct_id = int(account_id or 1)
        post_stmt = select(Post).where(Post.account_id == acct_id, Post.hook_style.isnot(None))
        if product_id:
            post_stmt = post_stmt.where(Post.product_id == product_id)
        posts = list((await db.execute(post_stmt)).scalars().all())
        if not posts:
            return []

        post_ids = [p.id for p in posts]
        latest_metrics = await get_latest_metrics_per_post(db, account_id=acct_id, post_ids=post_ids)

        ord_stmt = select(Order).where(
            Order.account_id == acct_id,
            Order.matched_post_id.in_(post_ids),
            Order.status_stage.notin_(["cancelled", "refunded"]),
        )
        orders = list((await db.execute(ord_stmt)).scalars().all())
        orders_by_post: Dict[int, List[Order]] = {}
        for o in orders:
            if o.matched_post_id:
                orders_by_post.setdefault(o.matched_post_id, []).append(o)

        buckets: Dict[str, Dict[str, Any]] = {}
        for p in posts:
            hs = p.hook_style or "Classic Hook"
            b = buckets.setdefault(hs, {"posts": 0, "views": 0, "orders": 0, "commission": 0.0})
            b["posts"] += 1
            m = latest_metrics.get(p.id)
            if m:
                b["views"] += int(m.views or 0)
            p_orders = orders_by_post.get(p.id, [])
            b["orders"] += len(p_orders)
            for o in p_orders:
                b["commission"] += float(o.actual_commission if o.actual_commission is not None else (o.est_commission or 0.0))

        stats = []
        for hook_style, b in buckets.items():
            posts_cnt = b["posts"]
            views = b["views"]
            orders_cnt = b["orders"]
            comm = float(b["commission"])

            views_in_k = max(1.0, views / 1000.0)
            orders_per_1k = orders_cnt / views_in_k if views > 0 else (orders_cnt * 1.5)
            avg_comm = comm / max(1, posts_cnt)
            score = round((avg_comm * 0.6) + (orders_per_1k * 4.0), 2)

            stats.append({
                "hook_style": hook_style,
                "total_posts": posts_cnt,
                "total_views": views,
                "total_orders": orders_cnt,
                "total_commission": round(comm, 2),
                "orders_per_1000_views": round(orders_per_1k, 2),
                "avg_commission_per_post": round(avg_comm, 2),
                "score": score,
            })

        stats.sort(key=lambda x: x["score"], reverse=True)
        return stats

    @classmethod
    async def recommend_hook(
        cls,
        db: AsyncSession,
        product_id: Optional[int] = None,
        available_hooks: Optional[List[str]] = None,
        exploration_rate: float = 0.15
    ) -> str:
        """
        Learned hook selector with multi-armed bandit exploration (15% exploration quota)
        to discover winning angles while exploiting historical high-converting hooks.
        """
        hooks = available_hooks or DEFAULT_HOOK_STYLES
        perf = await cls.get_hook_performance(db, product_id)

        # 15% exploration: pick uniformly from all available hooks
        if random.random() < exploration_rate or not perf:
            chosen = random.choice(hooks)
            logger.info("Hook selected via exploration quota", hook=chosen)
            return chosen

        # 85% exploitation: pick top-ranked hook from historical data
        top_hook = perf[0]["hook_style"]
        if top_hook in hooks:
            logger.info("Hook selected via exploitation ranking", hook=top_hook, score=perf[0]["score"])
            return top_hook

        return random.choice(hooks)
