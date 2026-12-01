import base64
import hashlib
import json
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.models import AIUsage
from backend.app.services.account_config import get_setting
from backend.app.services.ai.prompts.orders_vision import (
    PROMPT_VERSION,
    SYSTEM_INSTRUCTION,
    USER_PROMPT,
)
from backend.app.services.ai.schemas import BatchedOrdersExtraction
from backend.app.services.vault import vault_service

logger = structlog.get_logger()

DEFAULT_VISION_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]


def _detect_image_mime(image_bytes: bytes) -> str:
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image_bytes.startswith(b"RIFF") and b"WEBP" in image_bytes[:16]:
        return "image/webp"
    return "image/jpeg"


class AIQuotaExceededException(Exception):
    def __init__(self, message: str, retry_after_seconds: Optional[int] = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class RateLimiter:
    """Per (key, model) RPM and RPD limiter resetting at midnight Pacific Time."""

    def __init__(self, rpm_limit: int = 15, rpd_limit: int = 500):
        self.rpm_limit = rpm_limit
        self.rpd_limit = rpd_limit
        self.minute_requests: List[float] = []
        self.daily_count: int = 0
        self.last_day_pacific: Optional[str] = None

    def _get_pacific_day(self) -> str:
        utc_now = time.time()
        pacific_now = datetime.utcfromtimestamp(utc_now - 8 * 3600)
        return pacific_now.strftime("%Y-%m-%d")

    def check_and_increment(self) -> bool:
        current_time = time.time()
        pacific_day = self._get_pacific_day()

        if self.last_day_pacific != pacific_day:
            self.daily_count = 0
            self.last_day_pacific = pacific_day

        self.minute_requests = [t for t in self.minute_requests if current_time - t < 60.0]

        if len(self.minute_requests) >= self.rpm_limit:
            return False

        if self.daily_count >= self.rpd_limit:
            return False

        self.minute_requests.append(current_time)
        self.daily_count += 1
        return True

    def get_stats(self) -> Dict[str, Any]:
        current_time = time.time()
        pacific_day = self._get_pacific_day()
        if self.last_day_pacific != pacific_day:
            self.daily_count = 0
            self.last_day_pacific = pacific_day

        recent_rpm = len([t for t in self.minute_requests if current_time - t < 60.0])
        return {
            "current_rpm": recent_rpm,
            "rpm_limit": self.rpm_limit,
            "rpd_count": self.daily_count,
            "rpd_limit": self.rpd_limit,
            "remaining_today": max(0, self.rpd_limit - self.daily_count),
            "reset_timezone": "Pacific/US (UTC-8)",
        }


class AIGateway:
    """
    Unified AI Gateway with Task-to-Model Routing, Multi-Key Fallback,
    RPM/RPD Rate Limiting, Response Caching, DB Usage Tracking, and Structured Output.
    """

    def __init__(
        self,
        api_keys: Optional[List[str]] = None,
        default_rpm: int = 15,
        default_rpd: int = 500,
        fake_provider: bool = False,
        primary_vision_model: Optional[str] = None,
        account_id: int = 1,
    ):
        self.account_id = int(account_id or 1)
        self.api_keys = [k for k in (api_keys or []) if k and k.strip()]
        self.default_rpm = default_rpm
        self.default_rpd = default_rpd
        self.fake_provider = fake_provider
        self.rate_limiters: Dict[str, RateLimiter] = {}
        self.cache: Dict[str, str] = {}
        vision_chain = list(DEFAULT_VISION_MODELS)
        if primary_vision_model and primary_vision_model.strip():
            m = primary_vision_model.strip()
            vision_chain = [m] + [x for x in vision_chain if x != m]
        self.task_routing: Dict[str, List[str]] = {
            "vision_extraction": vision_chain,
            "captions": vision_chain,
            "strategy": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash"],
            "chat": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash"],
        }
        self.call_count: int = 0
        self.last_model_used: str = vision_chain[0]
        self.last_prompt_version: str = PROMPT_VERSION

    @classmethod
    async def from_db(
        cls,
        db: AsyncSession,
        force_fake: bool = False,
        account_id: int = 1,
    ) -> "AIGateway":
        """Construct an AIGateway dynamically using encrypted GEMINI_API_KEY and configured model for account_id."""
        acct_id = int(account_id or 1)
        api_keys: List[str] = []
        vault_key = await vault_service.get_secret(db, "GEMINI_API_KEY", account_id=acct_id)
        if vault_key and vault_key.strip():
            # Support comma-separated backup keys too
            api_keys.extend([k.strip() for k in vault_key.split(",") if k.strip()])
        extra_keys = await vault_service.get_secret(db, "GEMINI_BACKUP_KEYS", account_id=acct_id)
        if extra_keys and extra_keys.strip():
            api_keys.extend([k.strip() for k in extra_keys.split(",") if k.strip()])

        if acct_id == 1:
            env_key = os.environ.get("GEMINI_API_KEY", "").strip()
            if env_key and env_key not in api_keys:
                api_keys.append(env_key)

        primary_model_raw = (
            await get_setting(db, "ai_vision_model", account_id=acct_id)
            or await get_setting(db, "GEMINI_MODEL", account_id=acct_id)
        )
        primary_model = primary_model_raw.strip() if primary_model_raw else None

        is_testing = force_fake or (settings.ENVIRONMENT == "testing" and not api_keys)
        return cls(
            api_keys=api_keys,
            default_rpm=15,
            default_rpd=500,
            fake_provider=is_testing,
            primary_vision_model=primary_model,
            account_id=acct_id,
        )

    def _get_limiter(self, key_label: str, model: str) -> RateLimiter:
        limiter_key = f"{key_label}:{model}"
        if limiter_key not in self.rate_limiters:
            self.rate_limiters[limiter_key] = RateLimiter(self.default_rpm, self.default_rpd)
        return self.rate_limiters[limiter_key]

    def _hash_request(self, model: str, prompt_version: str, payload_bytes: bytes) -> str:
        h = hashlib.sha256()
        h.update(model.encode("utf-8"))
        h.update(prompt_version.encode("utf-8"))
        h.update(payload_bytes)
        return h.hexdigest()

    async def _record_usage(
        self,
        db: Optional[AsyncSession],
        model: str,
        key_label: str,
        task: str,
        tokens_in: int = 0,
        tokens_out: int = 0,
    ) -> None:
        if db is None:
            return
        pacific_day = datetime.utcfromtimestamp(time.time() - 8 * 3600).strftime("%Y-%m-%d")
        stmt = select(AIUsage).where(
            AIUsage.account_id == self.account_id,
            AIUsage.model == model,
            AIUsage.key_label == key_label,
            AIUsage.task == task,
            AIUsage.day == pacific_day,
        )
        res = await db.execute(stmt)
        row = res.scalar_one_or_none()
        if row:
            row.requests_count += 1
            row.tokens_input += tokens_in
            row.tokens_output += tokens_out
        else:
            db.add(
                AIUsage(
                    account_id=self.account_id,
                    model=model,
                    key_label=key_label,
                    task=task,
                    day=pacific_day,
                    requests_count=1,
                    tokens_input=tokens_in,
                    tokens_output=tokens_out,
                )
            )

    async def extract_orders_from_images(
        self,
        db: Optional[AsyncSession],
        images_bytes: List[bytes],
        task: str = "vision_extraction",
    ) -> BatchedOrdersExtraction:
        return await self.extract_orders_from_batch(images_bytes, task=task, db=db)

    async def extract_orders_from_batch(
        self,
        image_bytes_list: List[bytes],
        task: str = "vision_extraction",
        db: Optional[AsyncSession] = None,
    ) -> BatchedOrdersExtraction:
        """
        Extract orders from up to N images in a single batched Gemini vision request.
        """
        if not image_bytes_list:
            return BatchedOrdersExtraction(results=[])

        models = self.task_routing.get(task, DEFAULT_VISION_MODELS)
        combined_bytes = b"".join(image_bytes_list)

        primary_model = models[0]
        cache_key = self._hash_request(primary_model, PROMPT_VERSION, combined_bytes)
        if cache_key in self.cache:
            logger.info("ai_gateway_cache_hit", cache_key=cache_key)
            cached_data = json.loads(self.cache[cache_key])
            return BatchedOrdersExtraction.model_validate(cached_data)

        if self.fake_provider:
            self.call_count += 1
            limiter = self._get_limiter("mock", primary_model)
            if not limiter.check_and_increment():
                raise AIQuotaExceededException("Daily AI request quota exceeded (RPD limit).")

            mock_result = self._generate_mock_batch_extraction(image_bytes_list)
            self.last_model_used = primary_model
            self.cache[cache_key] = mock_result.model_dump_json()
            return mock_result

        if not self.api_keys:
            raise ValueError(
                "Google Gemini API key is not configured in Settings -> Secrets Vault. "
                "Add your Gemini API key to extract order screenshots."
            )

        last_error: Optional[Exception] = None
        for key_idx, key in enumerate(self.api_keys):
            for model in models:
                key_label = f"key_{key_idx}"
                limiter = self._get_limiter(key_label, model)
                if not limiter.check_and_increment():
                    logger.warning("rate_limit_exceeded_local", model=model, key_label=key_label)
                    continue

                try:
                    result, usage_meta = await self._call_gemini_vision(
                        api_key=key,
                        model=model,
                        images=image_bytes_list,
                        system_prompt=SYSTEM_INSTRUCTION,
                        user_prompt=USER_PROMPT.format(image_count=len(image_bytes_list)),
                    )
                    self.call_count += 1
                    self.last_model_used = model
                    self.cache[cache_key] = result.model_dump_json()
                    await self._record_usage(
                        db,
                        model=model,
                        key_label=key_label,
                        task=task,
                        tokens_in=usage_meta.get("promptTokenCount", 0),
                        tokens_out=usage_meta.get("candidatesTokenCount", 0),
                    )
                    return result
                except Exception as e:
                    logger.error("gemini_call_failed", model=model, key_label=key_label, error=str(e))
                    last_error = e

        raise AIQuotaExceededException(
            f"All Gemini API keys/models failed ({', '.join(models)}). Last error: {last_error}"
        )

    def _generate_mock_batch_extraction(self, images: List[bytes]) -> BatchedOrdersExtraction:
        """Deterministic mock extraction ONLY when fake_provider=True (tests)."""
        from backend.app.services.ai.schemas import ExtractedOrderItem, SingleImageExtraction

        results = []
        for idx, img in enumerate(images):
            img_hash = hashlib.md5(img).hexdigest()[:6]
            order_num = f"57891234567890{idx:04d}"
            price = 450.0 + (idx * 25.0)
            qty = 1 + (idx % 2)
            rate = 0.10
            est_comm = round(price * qty * rate, 2)
            is_settled = idx % 2 == 1

            results.append(
                SingleImageExtraction(
                    image_index=idx,
                    screen_type="affiliate_orders",
                    orders=[
                        ExtractedOrderItem(
                            order_id=order_num,
                            status_stage="settled" if is_settled else "in_transit",
                            product_name_raw=f"Mock Wireless Earbuds Pro #{idx} [{img_hash}]",
                            price=price,
                            quantity=qty,
                            gmv=price * qty,
                            commission_rate=rate,
                            est_commission=est_comm,
                            actual_commission=est_comm if is_settled else None,
                            settle_date_est="2026-11-15" if not is_settled else "2026-11-09",
                            is_shop_ads=False,
                            order_date="2026-11-08",
                            confidence=0.95,
                            uncertain_fields=[],
                        )
                    ],
                )
            )
        return BatchedOrdersExtraction(results=results)

    async def _call_gemini_vision(
        self,
        api_key: str,
        model: str,
        images: List[bytes],
        system_prompt: str,
        user_prompt: str,
    ) -> Tuple[BatchedOrdersExtraction, Dict[str, int]]:
        """Call Gemini REST endpoint with mime-typed base64 images and JSON parsing."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        parts: List[Dict[str, Any]] = [{"text": f"{system_prompt}\n\n{user_prompt}"}]

        for img in images:
            b64_data = base64.b64encode(img).decode("utf-8")
            parts.append(
                {
                    "inline_data": {
                        "mime_type": _detect_image_mime(img),
                        "data": b64_data,
                    }
                }
            )

        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "response_mime_type": "application/json",
                "temperature": 0.1,
            },
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 429:
                raise AIQuotaExceededException(f"Google Gemini {model} HTTP 429: Rate limit exceeded.")
            if resp.status_code >= 400:
                detail = resp.text[:300]
                raise RuntimeError(f"Gemini {model} HTTP {resp.status_code}: {detail}")

            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini {model} returned empty candidates: {str(data)[:250]}")

            text_content = candidates[0]["content"]["parts"][0]["text"]
            usage_meta = data.get("usageMetadata") or {}

            try:
                parsed_json = json.loads(text_content)
                return BatchedOrdersExtraction.model_validate(parsed_json), usage_meta
            except Exception as parse_err:
                logger.warning("gemini_json_parse_retry", error=str(parse_err))
                repaired = self._attempt_json_repair(text_content)
                return BatchedOrdersExtraction.model_validate(repaired), usage_meta

    def _attempt_json_repair(self, text: str) -> Dict[str, Any]:
        clean = text.strip()
        if clean.startswith("```json"):
            clean = clean[7:]
        elif clean.startswith("```"):
            clean = clean[3:]
        if clean.endswith("```"):
            clean = clean[:-3]
        return json.loads(clean.strip())

    def get_aggregated_quota_stats(self) -> Dict[str, Any]:
        total_used = sum(lim.daily_count for lim in self.rate_limiters.values())
        return {
            "daily_requests_used": total_used,
            "daily_limit": self.default_rpd,
            "remaining_today": max(0, self.default_rpd - total_used),
            "reset_time": "Midnight Pacific Time",
            "models_configured": self.task_routing,
            "has_api_key": bool(self.api_keys),
        }


async def get_db_quota_stats(db: AsyncSession, account_id: int = 1) -> Dict[str, Any]:
    """Return persistent AIUsage stats for today (Pacific Time) combined with gateway config."""
    acct_id = int(account_id or 1)
    pacific_day = datetime.utcfromtimestamp(time.time() - 8 * 3600).strftime("%Y-%m-%d")
    res = await db.execute(
        select(
            func.coalesce(func.sum(AIUsage.requests_count), 0),
            func.coalesce(func.sum(AIUsage.tokens_input), 0),
            func.coalesce(func.sum(AIUsage.tokens_output), 0),
        ).where(AIUsage.account_id == acct_id, AIUsage.day == pacific_day)
    )
    req_count, tok_in, tok_out = res.one()
    gw = await AIGateway.from_db(db, account_id=acct_id)
    stats = gw.get_aggregated_quota_stats()
    used = max(stats["daily_requests_used"], int(req_count or 0))
    stats.update(
        {
            "account_id": acct_id,
            "daily_requests_used": used,
            "remaining_today": max(0, stats["daily_limit"] - used),
            "tokens_input_today": int(tok_in or 0),
            "tokens_output_today": int(tok_out or 0),
            "pacific_day": pacific_day,
        }
    )
    return stats
