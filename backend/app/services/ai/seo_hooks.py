import json
import os
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.models import Product
from backend.app.services.captions.service import CaptionService
from backend.app.services.vault import vault_service

logger = structlog.get_logger("seo_hooks")

GENERIC_SUBTITLES = {
    "",
    "classic hook",
    "problem-solution",
    "problem solution",
    "direct demo",
    "curiosity gap",
    "social proof / review",
    "social proof",
    "price drop / value",
    "price-drop alert",
    "secret hack",
    "before-after",
    "direct recommendation",
    "trending tiktok deal",
    "trending viral find",
    "check yellow basket",
    "super cold airflow",
}


def is_generic_subtitle(val: Optional[str]) -> bool:
    """Returns True when a subtitle is empty or a generic placeholder label."""
    if not val:
        return True
    cleaned = re.sub(r"\s+", " ", val.strip().lower())
    return cleaned in GENERIC_SUBTITLES or cleaned.startswith("hook: ")


def _extract_product_Subject(name: str) -> str:
    # Strip trailing noise words & dash codes like "20000MAH POWERBANK - TRANYO" -> concise subject
    parts = [p.strip() for p in re.split(r"\s+-\s+|\|", name) if p.strip()]
    base = parts[0] if parts else name.strip()
    words = [w for w in base.split() if len(w) > 1]
    return " ".join(words[:4]).strip() or name.strip()


def _detect_product_archetype(name: str, category: str) -> str:
    txt = f"{name} {category}".lower()
    if any(k in txt for k in ("powerbank", "power bank", "mah", "charger", "cable", "adapter")):
        return "power"
    if any(k in txt for k in ("mouse", "keyboard", "gamepad", "controller", "headset")):
        return "gaming_gear"
    if any(k in txt for k in ("ear monitor", "iem", "earphone", "earbud", "headphone", "bass")):
        return "audio_iem"
    if any(k in txt for k in ("speaker", "soundbar", "subwoofer")):
        return "speaker"
    if any(k in txt for k in ("fan", "cooler", "cooling", "aircon", "humidifier")):
        return "cooling"
    if any(k in txt for k in ("serum", "sunscreen", "cream", "tint", "lip", "cleanser", "toner", "beauty", "skin")):
        return "beauty"
    if any(k in txt for k in ("kitchen", "blender", "tumbler", "organizer", "mop", "vacuum", "home", "lamp")):
        return "home"
    if any(k in txt for k in ("tech", "gadget", "usb", "wireless", "bluetooth", "watch", "camera")):
        return "tech"
    return "general"


_ARCHETYPE_BANK: Dict[str, List[Tuple[str, str, List[str]]]] = {
    "power": [
        ("Zero Lowbat Kahit Whole Day Travel!", "Curiosity Gap", ["20000mah powerbank", "fast charging powerbank", "travel powerbank ph"]),
        ("Fast Charge Backup Sulit Sa Budget!", "Value Proof", ["fast charge powerbank", "sulit powerbank", "tiktok shop finds"]),
        ("Brownout Ready? Must-Have Daily Backup!", "Problem-Solution", ["emergency powerbank", "long battery life", "phone charger backup"]),
        ("Compact High-Capacity Power Wherever You Go!", "Direct Demo", ["portable charger", "powerbank review", "everyday carry tech"]),
    ],
    "gaming_gear": [
        ("Zero-Lag Wireless Aim Upgrade Under Budget!", "Direct Demo", ["wireless gaming mouse", "budget gaming setup", "low latency mouse"]),
        ("Crisp Clicks & Clean Desk Setup Glow-Up!", "Curiosity Gap", ["clean desk setup", "tri mode wireless mouse", "pc accessories ph"]),
        ("Lightweight Pro Feel Without The Crazy Price!", "Value Proof", ["budget wireless mouse", "gaming mouse review", "sulit tech find"]),
        ("Why Gamers Are Switching To This Now!", "Social Proof / Review", ["viral gaming mouse", "esports budget gear", "tiktok tech finds"]),
    ],
    "audio_iem": [
        ("Studio-Clear Audio & Punchy Deep Bass!", "Direct Demo", ["in ear monitor", "bass earphones", "audiophile budget iem"]),
        ("Hindi Ka Na Babalik Sa Ordinary Earphones!", "Curiosity Gap", ["hi fi earphones", "gaming iem ph", "music lovers find"]),
        ("Noise-Isolating Crisp Sound For Music & Games!", "Problem-Solution", ["noise isolating earphones", "clear mic earphones", "budget iem"]),
        ("Insane Sound Quality At A Sulit Price!", "Value Proof", ["sulit earphones", "in ear monitor review", "tiktok audio find"]),
    ],
    "speaker": [
        ("Room-Filling Deep Bass In Seconds!", "Direct Demo", ["pc speaker bass", "desktop speaker ph", "compact computer speaker"]),
        ("Upgrade Laptop Sound To Mini Cinema Vibes!", "Problem-Solution", ["laptop speaker upgrade", "gaming desk audio", "clear bass speaker"]),
        ("Small Size Pero Sobrang Lakas Ng Bass!", "Curiosity Gap", ["loud mini speaker", "budget pc speaker", "sulit desk setup"]),
        ("Crisp Vocals & Punchy Beat For Work Or Play!", "Value Proof", ["desk audio upgrade", "music speaker", "tiktok tech find"]),
    ],
    "cooling": [
        ("Instant Icy Airflow Kahit Sobrang Init!", "Problem-Solution", ["portable cooling fan", "high speed mini fan", "summer essentials ph"]),
        ("3-In-1 Cold Breeze You Can Carry Anywhere!", "Direct Demo", ["rechargeable mini fan", "handheld turbo fan", "travel cooling fan"]),
        ("Commute Savior When The Heat Hits Hard!", "Curiosity Gap", ["commuter essential", "strong wind mini fan", "tiktok budol finds"]),
        ("Quiet Motor + Long Battery Sulit Find!", "Value Proof", ["quiet desk fan", "battery mini fan", "sulit budol"]),
    ],
    "beauty": [
        ("Glass-Skin Glow Without Sticky Heavy Feel!", "Direct Demo", ["lightweight skincare", "daily glow routine", "tiktok beauty find"]),
        ("Fresh All-Day Routine Under Friendly Budget!", "Value Proof", ["affordable skincare ph", "daily beauty must have", "sulit skincare"]),
        ("Wait Till You See The Finish After 10 Mins!", "Curiosity Gap", ["real skincare test", "smooth finish", "fyp beauty"]),
    ],
    "home": [
        ("Tiny Upgrade That Makes Home Life Easier!", "Direct Demo", ["home hacks ph", "aesthetic home finds", "budol home essentials"]),
        ("Why Didn't I Buy This Home Hack Sooner?!", "Curiosity Gap", ["smart home budol", "daily organizer", "tiktok made me buy it"]),
        ("Space-Saving, Aesthetic & Legit Useful!", "Value Proof", ["sulit home find", "room upgrade", "useful budol"]),
    ],
    "tech": [
        ("Clever Daily Tech Upgrade Worth Every Peso!", "Value Proof", ["tech budol ph", "smart gadget find", "daily carry tech"]),
        ("Once You Try This, No Going Back!", "Curiosity Gap", ["useful tech gadget", "must have tech", "tiktok tech review"]),
        ("Clean Setup & Smooth Performance Test!", "Direct Demo", ["gadget review ph", "setup upgrade", "work from home tech"]),
    ],
    "general": [
        ("Viral Budol Find Worth Every Single Peso!", "Value Proof", ["tiktok budol finds", "sulit online find", "must have daily item"]),
        ("Wait Until You See How Well This Works!", "Curiosity Gap", ["honest product test", "viral tiktok find", "worth buying"]),
        ("Real Daily Use Test — Honest Sulit Review!", "Social Proof / Review", ["honest review ph", "tiktok shop find", "everyday essential"]),
    ],
}


def _heuristic_seo_hook(
    product: Product,
    hook_style: Optional[str] = None,
    slot_index: int = 0,
    avoid_subtitles: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    name = (product.name or "Product").strip()
    category = (product.category or "General").strip()
    archetype = _detect_product_archetype(name, category)
    bank = list(_ARCHETYPE_BANK.get(archetype, _ARCHETYPE_BANK["general"]))

    # Also incorporate saved product.hook_ideas if clean and short
    if product.hook_ideas:
        for line in re.split(r"[\n;|]+", product.hook_ideas):
            clean_line = line.strip(" -•*")
            if 3 <= len(clean_line.split()) <= 10 and not is_generic_subtitle(clean_line):
                bank.insert(0, (clean_line, hook_style or "Product Hook", [name.lower()]))

    avoid_low = {a.strip().lower() for a in (avoid_subtitles or []) if a}

    # Prefer entries matching hook_style and not already used
    picked = None
    if hook_style:
        hs_low = hook_style.strip().lower()
        for entry in bank:
            if entry[1].lower() == hs_low and entry[0].lower() not in avoid_low:
                picked = entry
                break
    if not picked:
        unused = [entry for entry in bank if entry[0].lower() not in avoid_low]
        pool = unused or bank
        picked = pool[slot_index % len(pool)] if slot_index else random.choice(pool)

    raw_hook, angle, keywords = picked
    clean_hook, _ = CaptionService.filter_banned_claims(raw_hook)

    subject = _extract_product_Subject(name)
    slug_tags = []
    for word in re.findall(r"[a-zA-Z0-9]+", subject.lower()):
        if len(word) >= 3 and word not in ("pro", "max", "with", "for", "and"):
            slug_tags.append(f"#{word}")
        if len(slug_tags) >= 3:
            break
    niche_tag = f"#{re.sub(r'[^a-z0-9]+', '', category.lower())}" if category else ""
    hashtags = " ".join(dict.fromkeys([*slug_tags, *( [niche_tag] if len(niche_tag) > 2 else [] ), "#tiktokshopph", "#budolfinds", "#fyp"]))

    seo_caption = (
        f"{clean_hook} — Tested this {subject} and honestly super sulit for daily use! "
        f"Check the yellow basket below 👇 {hashtags}"
    )
    seo_caption, _ = CaptionService.filter_banned_claims(seo_caption)
    return {
        "hook_subtitle": clean_hook,
        "seo_caption": seo_caption,
        "seo_keywords": keywords,
        "hook_angle": hook_style or angle,
        "source": "seo_heuristic",
    }


class ProductSEOService:
    """Researches & generates product-specific TikTok SEO hooks, on-screen subtitles, and captions."""

    @staticmethod
    async def _get_gemini_key(db: Optional[AsyncSession], account_id: int = 1) -> Optional[str]:
        if settings.ENVIRONMENT == "testing":
            return None
        acct_id = int(account_id or 1)
        if db is not None:
            try:
                key = await vault_service.get_secret(db, "GEMINI_API_KEY", account_id=acct_id)
                if key and key.strip():
                    return key.strip()
            except Exception:
                pass
        if acct_id == 1:
            env_key = os.environ.get("GEMINI_API_KEY", "").strip()
            return env_key or None
        return None

    @classmethod
    async def generate_product_seo_hook(
        cls,
        db: Optional[AsyncSession],
        product: Product,
        hook_style: Optional[str] = None,
        slot_index: int = 0,
        avoid_subtitles: Optional[Sequence[str]] = None,
        account_id: Optional[int] = None,
        winning_examples: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Returns product-specific AI SEO subtitle + TikTok caption + search keywords.
        Uses Gemini when GEMINI_API_KEY is configured, with smart product-spec fallback.
        """
        acct_id = int(account_id if account_id is not None else (getattr(product, "account_id", 1) or 1))
        api_key = await cls._get_gemini_key(db, account_id=acct_id)
        if not api_key:
            return _heuristic_seo_hook(product, hook_style=hook_style, slot_index=slot_index, avoid_subtitles=avoid_subtitles)

        avoid_txt = ", ".join(list(avoid_subtitles or [])[:5]) or "None"
        style_hint = hook_style or "High-Converting Curiosity / Value Hook"
        examples_block = ""
        if winning_examples:
            ex_lines = []
            for ex in winning_examples[:3]:
                snip = str(ex.get("caption_snippet") or "").strip()
                pts = ex.get("points", 0)
                views = ex.get("views", 0)
                hs = ex.get("hook_style") or ""
                if snip:
                    ex_lines.append(f"- [{hs}] ({views} views, +{pts:.1f} pts): {snip}")
            if ex_lines:
                examples_block = (
                    "\nTop-performing past hooks/captions to emulate in tone & specificity (without copying verbatim):\n"
                    + "\n".join(ex_lines)
                    + "\n"
                )
        prompt = (
            "You are a TikTok Shop Philippines & Affiliate SEO researcher.\n"
            f"Product Title: {product.name}\n"
            f"Category: {product.category}\n"
            f"Target Audience: {product.target_demographic or 'Filipino online shoppers / TikTok buyers'}\n"
            f"Requested Hook Angle: {style_hint}\n"
            f"Avoid repeating these earlier subtitles: {avoid_txt}\n"
            f"{examples_block}\n"
            "Do quick TikTok buyer-search SEO research for this exact product and return JSON ONLY:\n"
            "{\n"
            '  "hook_subtitle": "Punchy 4-8 word on-screen hook highlighting a real feature, problem solved, or value proof for THIS exact product (Taglish or crisp English). Never output generic phrases like Curiosity Gap or Trending Deal.",\n'
            '  "seo_caption": "Engaging 1-2 sentence Taglish/English TikTok caption naturally packing 3 high-intent search keywords for this product, ending with yellow basket CTA and 5 relevant hashtags.",\n'
            '  "seo_keywords": ["keyword 1", "keyword 2", "keyword 3"],\n'
            '  "hook_angle": "Curiosity Gap | Problem-Solution | Direct Demo | Value Proof"\n'
            "}\n"
            "Do NOT make medical/miracle claims or guarantees."
        )

        for model in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-2.5-flash"):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "response_mime_type": "application/json",
                    "temperature": 0.7,
                },
            }
            try:
                async with httpx.AsyncClient(timeout=18.0) as client:
                    resp = await client.post(url, json=payload)
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                    if raw_text.startswith("```"):
                        raw_text = raw_text.strip("`").removeprefix("json").strip()
                    parsed = json.loads(raw_text)
                    hook_sub = str(parsed.get("hook_subtitle") or "").strip()
                    seo_cap = str(parsed.get("seo_caption") or "").strip()
                    if hook_sub and not is_generic_subtitle(hook_sub):
                        clean_sub, _ = CaptionService.filter_banned_claims(hook_sub)
                        clean_cap, _ = CaptionService.filter_banned_claims(seo_cap or hook_sub)
                        return {
                            "hook_subtitle": clean_sub[:90],
                            "seo_caption": clean_cap[:500],
                            "seo_keywords": [str(k) for k in (parsed.get("seo_keywords") or [])[:6]],
                            "hook_angle": str(parsed.get("hook_angle") or hook_style or "AI SEO Hook"),
                            "source": f"gemini:{model}",
                        }
            except Exception as exc:
                logger.warning("gemini_seo_hook_fallback", model=model, product=product.name, error=str(exc))

        return _heuristic_seo_hook(product, hook_style=hook_style, slot_index=slot_index, avoid_subtitles=avoid_subtitles)
