import asyncio
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import logger
from backend.app.services.vault import vault_service

ZERNIO_API_BASE = "https://zernio.com/api/v1"


class ZernioAPIError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def _extract_error_message(resp: httpx.Response) -> str:
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            for key in ("error", "message", "detail"):
                val = payload.get(key)
                if isinstance(val, dict) and val.get("message"):
                    return str(val["message"])
                if val:
                    return str(val)
    except Exception:
        pass
    return (resp.text or f"HTTP {resp.status_code}")[:300]


def _normalize_account_item(raw: Dict[str, Any]) -> Dict[str, Any]:
    acc_id = str(raw.get("_id") or raw.get("id") or "").strip()
    platform = str(raw.get("platform") or "").strip().lower()
    name = (
        raw.get("displayName")
        or raw.get("username")
        or raw.get("name")
        or raw.get("platformAccountId")
        or acc_id
    )
    return {
        "id": acc_id,
        "platform": platform,
        "name": str(name),
        "username": raw.get("username") or raw.get("platformAccountId"),
        "status": str(raw.get("status") or "active"),
        "profileId": raw.get("profileId"),
    }


def _extract_post_object(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    if isinstance(data.get("post"), dict):
        return data["post"]
    if isinstance(data.get("data"), dict):
        inner = data["data"]
        if isinstance(inner.get("post"), dict):
            return inner["post"]
        return inner
    return data


def _extract_platform_post_meta(post_obj: Dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    platform_post_id = post_obj.get("platformPostId") or post_obj.get("tiktokVideoId")
    external_link = post_obj.get("platformPostUrl") or post_obj.get("externalLink") or post_obj.get("shareUrl")
    platforms = post_obj.get("platforms")
    if isinstance(platforms, list):
        for entry in platforms:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("platform") or "").lower() == "tiktok":
                platform_post_id = platform_post_id or entry.get("platformPostId") or entry.get("externalId")
                external_link = external_link or entry.get("platformPostUrl") or entry.get("url")
                break
    return (
        str(platform_post_id).strip() if platform_post_id else None,
        str(external_link).strip() if external_link else None,
    )


class ZernioClient:
    """Async REST client for Zernio (formerly Late API) supporting presigned direct upload, publishing, and analytics."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = ZERNIO_API_BASE,
        mock_mode: Optional[bool] = None,
    ):
        self.api_key = (api_key or os.getenv("ZERNIO_API_KEY", "")).strip()
        self.base_url = base_url.rstrip("/")
        if mock_mode is not None:
            self.mock_mode = mock_mode
        else:
            env_mock = os.getenv("MOCK_ZERNIO", "false").lower() in ("true", "1")
            demo_mode = os.getenv("DEMO_MODE", "false").lower() in ("true", "1")
            self.mock_mode = not bool(self.api_key) or env_mock or demo_mode

    @classmethod
    async def from_db(cls, db: AsyncSession, account_id: int = 1) -> "ZernioClient":
        acct_id = int(account_id or 1)
        api_key = await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=acct_id)
        if not api_key and acct_id > 1:
            return cls(api_key="", mock_mode=True)
        return cls(api_key=api_key or "")

    def _auth_headers(self) -> Dict[str, str]:
        if not self.api_key:
            raise ZernioAPIError("ZERNIO_API_KEY is not configured in Secrets Vault.")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def list_accounts(self) -> List[Dict[str, Any]]:
        """Fetch connected social accounts from GET /v1/accounts."""
        if self.mock_mode:
            return [
                {
                    "id": "acc_zernio_mock_tt1",
                    "platform": "tiktok",
                    "name": "@mock_tiktok_creator",
                    "username": "mock_tiktok_creator",
                    "status": "active",
                    "profileId": "prof_mock_1",
                }
            ]

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(f"{self.base_url}/accounts", headers=self._auth_headers())
            if resp.status_code >= 400:
                raise ZernioAPIError(_extract_error_message(resp), status_code=resp.status_code)
            body = resp.json()

        raw_list: List[Any] = []
        if isinstance(body, list):
            raw_list = body
        elif isinstance(body, dict):
            for key in ("data", "accounts", "items"):
                if isinstance(body.get(key), list):
                    raw_list = body[key]
                    break
        return [_normalize_account_item(item) for item in raw_list if isinstance(item, dict)]

    async def upload_video_file(self, file_path: str, max_retries: int = 2) -> str:
        """
        Upload local MP4 straight to Zernio storage via POST /v1/media/presign + PUT.
        Never sends an Authorization header on the presigned PUT request.
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Video file not found for Zernio upload: {file_path}")

        if self.mock_mode:
            fname = Path(file_path).name
            mock_url = f"https://media.zernio.mock/{uuid.uuid4().hex[:8]}_{fname}"
            logger.info("[MOCK] Zernio presigned upload", path=file_path, url=mock_url)
            return mock_url

        file_size = os.path.getsize(file_path)
        filename = Path(file_path).name
        presign_payload = {
            "filename": filename,
            "contentType": "video/mp4",
            "size": file_size,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            presign_resp = await client.post(
                f"{self.base_url}/media/presign",
                json=presign_payload,
                headers=self._auth_headers(),
            )
            if presign_resp.status_code >= 400:
                raise ZernioAPIError(
                    f"Zernio presign failed: {_extract_error_message(presign_resp)}",
                    status_code=presign_resp.status_code,
                )
            pdata = presign_resp.json()
            if isinstance(pdata, dict) and isinstance(pdata.get("data"), dict):
                pdata = pdata["data"]
            upload_url = pdata.get("uploadUrl") or pdata.get("upload_url")
            public_url = pdata.get("publicUrl") or pdata.get("public_url")
            if not upload_url or not public_url:
                raise ZernioAPIError("Zernio presign response missing uploadUrl or publicUrl.")

        with open(file_path, "rb") as fh:
            video_bytes = fh.read()

        last_err: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=180.0) as put_client:
                    put_resp = await put_client.put(
                        upload_url,
                        content=video_bytes,
                        headers={"Content-Type": "video/mp4"},
                    )
                    if put_resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    if put_resp.status_code >= 400:
                        raise ZernioAPIError(
                            f"Zernio storage upload failed (HTTP {put_resp.status_code}): {put_resp.text[:200]}",
                            status_code=put_resp.status_code,
                        )
                    logger.info("Uploaded video to Zernio storage", filename=filename, size_bytes=file_size)
                    return str(public_url)
            except httpx.HTTPError as exc:
                last_err = exc
                if attempt < max_retries:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise ZernioAPIError(f"Zernio storage PUT error: {exc}") from exc

        raise ZernioAPIError(f"Zernio storage PUT failed: {last_err}")

    async def create_tiktok_post(
        self,
        account_id: str,
        caption: str,
        media_url: str,
        publish_now: bool = True,
        scheduled_for: Optional[datetime] = None,
        timezone_str: str = "Asia/Manila",
        privacy_level: str = "PUBLIC_TO_EVERYONE",
        allow_comment: bool = True,
        allow_duet: bool = True,
        allow_stitch: bool = True,
        video_cover_timestamp_ms: int = 1000,
        max_retries: int = 3,
    ) -> Dict[str, Any]:
        """Create/publish or cloud-schedule a TikTok video post via POST /v1/posts."""
        clean_caption = (caption or "")[:2200]
        if self.mock_mode:
            mock_id = f"zer_post_{uuid.uuid4().hex[:12]}"
            return {
                "id": mock_id,
                "status": "published" if publish_now else "scheduled",
                "platformPostId": f"7400{uuid.uuid4().int % 10**14:014d}" if publish_now else None,
                "externalLink": f"https://www.tiktok.com/@mock/video/{mock_id}" if publish_now else None,
                "scheduledFor": scheduled_for.isoformat() if scheduled_for else None,
                "mediaUrl": media_url,
            }

        if not account_id:
            raise ZernioAPIError("ZERNIO_ACCOUNT_ID is not configured. Run Test Connection in Settings to detect your TikTok account.")

        payload: Dict[str, Any] = {
            "content": clean_caption,
            "mediaItems": [{"type": "video", "url": media_url}],
            "platforms": [{"platform": "tiktok", "accountId": account_id}],
            "tiktokSettings": {
                "privacy_level": (privacy_level or "PUBLIC_TO_EVERYONE").strip(),
                "allow_comment": bool(allow_comment),
                "allow_duet": bool(allow_duet),
                "allow_stitch": bool(allow_stitch),
                "content_preview_confirmed": True,
                "express_consent_given": True,
                "video_cover_timestamp_ms": int(video_cover_timestamp_ms),
            },
            "publishNow": bool(publish_now),
        }
        if not publish_now and scheduled_for:
            dt_utc = (
                scheduled_for.astimezone(timezone.utc)
                if scheduled_for.tzinfo
                else scheduled_for.replace(tzinfo=timezone.utc)
            )
            payload["scheduledFor"] = dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            payload["timezone"] = timezone_str

        last_err: Optional[Exception] = None
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(
                        f"{self.base_url}/posts",
                        json=payload,
                        headers=self._auth_headers(),
                    )
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
                        await asyncio.sleep(2 ** attempt)
                        continue
                    if resp.status_code >= 400:
                        raise ZernioAPIError(
                            f"Zernio create post failed: {_extract_error_message(resp)}",
                            status_code=resp.status_code,
                        )
                    body = resp.json()
                    post_obj = _extract_post_object(body)
                    post_id = str(post_obj.get("_id") or post_obj.get("id") or "").strip()
                    platform_post_id, external_link = _extract_platform_post_meta(post_obj)
                    return {
                        "id": post_id or f"zer_{uuid.uuid4().hex[:10]}",
                        "status": str(post_obj.get("status") or ("published" if publish_now else "scheduled")).lower(),
                        "platformPostId": platform_post_id,
                        "externalLink": external_link,
                        "raw": post_obj,
                    }
            except httpx.HTTPError as exc:
                last_err = exc
                if attempt < max_retries - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise ZernioAPIError(f"Zernio create post network error: {exc}") from exc

        raise ZernioAPIError(f"Zernio create post failed after retries: {last_err}")

    async def fetch_post_analytics(self, post_ids: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
        """Fetch TikTok post analytics from Zernio (/v1/analytics) with pagination and single-post fallback."""
        if self.mock_mode or not self.api_key:
            return {}

        target_list = [str(p).strip() for p in (post_ids or []) if p and str(p).strip()]
        target_set = set(target_list)
        headers = self._auth_headers()
        raw_items: List[Dict[str, Any]] = []

        def _extract_raw_list(body: Any) -> List[Dict[str, Any]]:
            if isinstance(body, list):
                return [x for x in body if isinstance(x, dict)]
            if isinstance(body, dict):
                for key in ("posts", "data", "items", "analytics"):
                    if isinstance(body.get(key), list):
                        return [x for x in body[key] if isinstance(x, dict)]
                if isinstance(body.get("data"), dict):
                    inner = body["data"]
                    for key in ("posts", "items"):
                        if isinstance(inner.get(key), list):
                            return [x for x in inner[key] if isinstance(x, dict)]
                    if inner.get("latePostId") or inner.get("postId") or inner.get("_id") or inner.get("id"):
                        return [inner]
                if body.get("latePostId") or body.get("postId") or body.get("_id") or body.get("id"):
                    return [body]
            return []

        def _parse_analytics_item(item: Dict[str, Any], fallback_pid: Optional[str] = None) -> Optional[tuple[List[str], Dict[str, Any]]]:
            late_pid = str(item.get("latePostId") or "").strip()
            post_pid = str(item.get("postId") or fallback_pid or "").strip()
            doc_id = str(item.get("_id") or item.get("id") or "").strip()
            ext_link = item.get("platformPostUrl") or item.get("externalLink") or item.get("url")
            ext_pid = str(
                item.get("platformPostId") or item.get("tiktokVideoId") or item.get("externalId") or ""
            ).strip()
            if not ext_pid and isinstance(item.get("platforms"), list):
                for pl in item["platforms"]:
                    if isinstance(pl, dict):
                        cand = str(pl.get("platformPostId") or pl.get("postId") or "").strip()
                        if cand:
                            ext_pid = cand
                            break
            if not ext_pid and ext_link:
                vid_m = re.search(r"/video/(\d+)", str(ext_link))
                if vid_m:
                    ext_pid = vid_m.group(1)

            candidate_keys: List[str] = []
            for k in (late_pid, post_pid, ext_pid, doc_id):
                if k and k not in candidate_keys:
                    candidate_keys.append(k)
            if not candidate_keys:
                return None
            if target_set and not any(k in target_set for k in candidate_keys):
                return None

            metrics = (
                item.get("analytics")
                if isinstance(item.get("analytics"), dict)
                else (item.get("metrics") if isinstance(item.get("metrics"), dict) else item)
            )
            views = int(metrics.get("views") or metrics.get("playCount") or 0)
            likes = int(metrics.get("likes") or metrics.get("likeCount") or 0)
            comments = int(metrics.get("comments") or metrics.get("commentCount") or 0)
            shares = int(metrics.get("shares") or metrics.get("shareCount") or 0)
            reach = metrics.get("reach")
            eng_rate = (
                metrics.get("engagement_rate")
                if metrics.get("engagement_rate") is not None
                else metrics.get("engagementRate")
            )
            if eng_rate is None and views > 0:
                eng_rate = round(((likes + comments + shares) / float(views)) * 100.0, 2)

            avg_watch_sec: Optional[float] = None
            if metrics.get("avg_watch_time_sec") is not None:
                avg_watch_sec = round(float(metrics["avg_watch_time_sec"]), 2)
            elif metrics.get("igReelsAvgWatchTime") is not None:
                avg_watch_sec = round(float(metrics["igReelsAvgWatchTime"]) / 1000.0, 2)
            else:
                raw_avg_watch = (
                    metrics.get("avgWatchTime")
                    if metrics.get("avgWatchTime") is not None
                    else metrics.get("averageWatchTime")
                )
                if raw_avg_watch is not None:
                    val = float(raw_avg_watch)
                    avg_watch_sec = round(val / 1000.0, 2) if val > 3600 else round(val, 2)

            watch_min: Optional[float] = None
            raw_watch_min = (
                metrics.get("watch_time_min")
                if metrics.get("watch_time_min") is not None
                else metrics.get("watchTimeMinutes")
            )
            if raw_watch_min is not None:
                watch_min = round(float(raw_watch_min), 2)
            elif metrics.get("igReelsVideoViewTotalTime") is not None:
                watch_min = round(float(metrics["igReelsVideoViewTotalTime"]) / 60000.0, 2)
            elif metrics.get("watchTime") is not None:
                watch_min = round(float(metrics["watchTime"]), 2)

            saves_val = metrics.get("saves")
            rec = {
                "views": views,
                "likes": likes,
                "comments": comments,
                "shares": shares,
                "saves": int(saves_val) if saves_val is not None else None,
                "reach": int(reach) if reach is not None else None,
                "engagement_rate": float(eng_rate) if eng_rate is not None else None,
                "avg_watch_time_sec": avg_watch_sec,
                "watch_time_min": watch_min,
                "platform_post_id": ext_pid or None,
                "external_link": ext_link,
                "source": "zernio",
            }
            return candidate_keys, rec

        mapped: Dict[str, Dict[str, Any]] = {}
        async with httpx.AsyncClient(timeout=25.0) as client:
            used_endpoint: Optional[str] = None
            total_pages = 1
            for endpoint, req_params in (
                (f"{self.base_url}/analytics", {"platform": "tiktok", "limit": 100, "page": 1}),
                (f"{self.base_url}/analytics/posts", {"platform": "tiktok"}),
                (f"{self.base_url}/metrics/posts", {"platform": "tiktok"}),
            ):
                resp = await client.get(endpoint, params=req_params, headers=headers)
                if resp.status_code == 404:
                    continue
                if resp.status_code >= 400:
                    raise ZernioAPIError(_extract_error_message(resp), status_code=resp.status_code)
                body = resp.json()
                raw_items.extend(_extract_raw_list(body))
                used_endpoint = endpoint
                if isinstance(body, dict) and isinstance(body.get("pagination"), dict):
                    try:
                        total_pages = min(int(body["pagination"].get("pages") or 1), 5)
                    except Exception:
                        total_pages = 1
                break

            if used_endpoint and used_endpoint.endswith("/analytics") and total_pages > 1:
                for page in range(2, total_pages + 1):
                    p_resp = await client.get(
                        used_endpoint,
                        params={"platform": "tiktok", "limit": 100, "page": page},
                        headers=headers,
                    )
                    if p_resp.status_code != 200:
                        break
                    page_items = _extract_raw_list(p_resp.json())
                    if not page_items:
                        break
                    raw_items.extend(page_items)

            for item in raw_items:
                parsed = _parse_analytics_item(item)
                if parsed:
                    keys, rec = parsed
                    for k in keys:
                        mapped[k] = rec

            # Fallback to single-post lookup for any requested IDs still missing after bulk fetch
            missing_ids = [pid for pid in target_list if pid not in mapped] if target_list else []
            if missing_ids and len(missing_ids) <= 10:
                for pid in missing_ids:
                    try:
                        s_resp = await client.get(
                            f"{self.base_url}/analytics",
                            params={"platform": "tiktok", "postId": pid},
                            headers=headers,
                        )
                        if s_resp.status_code == 200:
                            found = _extract_raw_list(s_resp.json())
                            for row in found:
                                parsed = _parse_analytics_item(row, fallback_pid=pid)
                                if parsed:
                                    keys, rec = parsed
                                    for k in keys:
                                        mapped[k] = rec
                    except Exception:
                        continue

        return mapped

    async def diagnose(self, configured_account_id: Optional[str] = None) -> Dict[str, Any]:
        """Validate Zernio API key, list connected TikTok accounts, and probe analytics."""
        if not self.api_key:
            return {
                "ok": False,
                "error": "ZERNIO_API_KEY not configured in Secrets Vault.",
                "accounts": [],
                "warnings": [],
            }
        diag: Dict[str, Any] = {
            "ok": False,
            "accounts": [],
            "tiktok_accounts": [],
            "configured_account_id": configured_account_id,
            "configured_account_found": False,
            "analytics_readable": False,
            "warnings": [],
            "error": None,
        }
        try:
            accounts = await self.list_accounts()
            tt_accounts = [a for a in accounts if a.get("platform") == "tiktok"]
            diag["accounts"] = accounts
            diag["tiktok_accounts"] = tt_accounts
            if configured_account_id:
                diag["configured_account_found"] = any(a.get("id") == configured_account_id for a in accounts)
                if not diag["configured_account_found"] and tt_accounts:
                    diag["warnings"].append(
                        f"Configured ZERNIO_ACCOUNT_ID '{configured_account_id}' not found among connected TikTok accounts."
                    )
            if not tt_accounts:
                diag["warnings"].append("No TikTok account connected inside Zernio yet. Connect your TikTok profile on zernio.com first.")
            try:
                await self.fetch_post_analytics()
                diag["analytics_readable"] = True
            except Exception as exc:
                diag["warnings"].append(f"Analytics probe: {exc}")
            diag["ok"] = True
            return diag
        except Exception as exc:
            diag["error"] = str(exc)
            return diag
