import os
import time
import uuid
from abc import ABC, abstractmethod
from typing import Optional, Dict
from datetime import datetime, timedelta

from backend.app.core.logging import logger

# In-memory token store for TunnelMediaHostProvider: token -> (file_path, expiry_epoch)
_TUNNEL_TOKEN_STORE: Dict[str, tuple[str, float]] = {}

def get_tunnel_token_file(token: str) -> Optional[str]:
    """Retrieves valid file path if token is active and unexpired."""
    entry = _TUNNEL_TOKEN_STORE.get(token)
    if not entry:
        return None
    file_path, expiry = entry
    if time.time() > expiry:
        del _TUNNEL_TOKEN_STORE[token]
        return None
    return file_path


class MediaHostProvider(ABC):
    @abstractmethod
    async def upload_video(self, file_path: str, public_id: Optional[str] = None) -> str:
        """Uploads video file and returns a publicly reachable URL."""
        pass

    @abstractmethod
    async def delete_video(self, media_ref: str) -> bool:
        """Deletes video from storage."""
        pass

    @abstractmethod
    async def cleanup_expired(self, max_age_days: int = 14) -> int:
        """Cleans up expired hosted media assets."""
        pass


class MockMediaHostProvider(MediaHostProvider):
    def __init__(self):
        self.uploaded_files: Dict[str, str] = {} # media_ref -> file_path

    async def upload_video(self, file_path: str, public_id: Optional[str] = None) -> str:
        ref = public_id or f"mock_vid_{uuid.uuid4().hex[:8]}"
        mock_url = f"https://res.cloudinary.com/autopilot-demo/video/upload/{ref}.mp4"
        self.uploaded_files[ref] = file_path
        logger.info("MockMediaHost uploaded video", path=file_path, url=mock_url)
        return mock_url

    async def delete_video(self, media_ref: str) -> bool:
        if media_ref in self.uploaded_files:
            del self.uploaded_files[media_ref]
            logger.info("MockMediaHost deleted video", ref=media_ref)
            return True
        return False

    async def cleanup_expired(self, max_age_days: int = 14) -> int:
        count = len(self.uploaded_files)
        self.uploaded_files.clear()
        return count


class TunnelMediaHostProvider(MediaHostProvider):
    def __init__(self, base_url: str = "http://localhost:8000", token_ttl_seconds: int = 7200):
        self.base_url = base_url.rstrip("/")
        self.token_ttl = token_ttl_seconds

    async def upload_video(self, file_path: str, public_id: Optional[str] = None) -> str:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Video file not found for hosting: {file_path}")

        token = f"t_{uuid.uuid4().hex}"
        expiry = time.time() + self.token_ttl
        _TUNNEL_TOKEN_STORE[token] = (file_path, expiry)

        url = f"{self.base_url}/api/media/temp/{token}"
        logger.info("TunnelMediaHost issued tokenized video URL", url=url, token=token, expiry=expiry)
        return url

    async def delete_video(self, media_ref: str) -> bool:
        # media_ref can be token or full URL
        token = media_ref.split("/")[-1]
        if token in _TUNNEL_TOKEN_STORE:
            del _TUNNEL_TOKEN_STORE[token]
            logger.info("TunnelMediaHost revoked token", token=token)
            return True
        return False

    async def cleanup_expired(self, max_age_days: int = 14) -> int:
        now = time.time()
        expired = [t for t, (_, exp) in _TUNNEL_TOKEN_STORE.items() if now > exp]
        for t in expired:
            del _TUNNEL_TOKEN_STORE[t]
        return len(expired)


def _extract_cloudinary_error(resp) -> str:
    """Extracts a human-readable error message from a failed Cloudinary HTTP response."""
    header_err = resp.headers.get("x-cld-error")
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            err_obj = payload.get("error")
            if isinstance(err_obj, dict) and err_obj.get("message"):
                return str(err_obj["message"])
            if err_obj:
                return str(err_obj)
    except Exception:
        pass
    if header_err:
        return str(header_err)
    return (resp.text or f"HTTP {resp.status_code}")[:300]


class CloudinaryMediaHostProvider(MediaHostProvider):
    def __init__(
        self,
        cloud_name: Optional[str] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        upload_preset: Optional[str] = None,
        delete_after_post: bool = False,
    ):
        self.cloud_name = (cloud_name or os.getenv("CLOUDINARY_CLOUD_NAME", "")).strip()
        self.api_key = (api_key or os.getenv("CLOUDINARY_API_KEY", "")).strip()
        self.api_secret = (api_secret or os.getenv("CLOUDINARY_API_SECRET", "")).strip()
        preset_raw = (
            upload_preset
            if upload_preset is not None
            else os.getenv("CLOUDINARY_UPLOAD_PRESET", "tiktok")
        )
        self.upload_preset = preset_raw.strip() if preset_raw else ""
        self.delete_after_post = delete_after_post

    async def _post_video_file(self, client, url: str, file_path: str, data: dict):
        with open(file_path, "rb") as f:
            return await client.post(url, data=data, files={"file": f})

    async def upload_video(self, file_path: str, public_id: Optional[str] = None) -> str:
        has_signed = bool(self.api_key and self.api_secret)
        has_unsigned = bool(self.upload_preset)
        if not self.cloud_name or (not has_signed and not has_unsigned):
            logger.warning("Cloudinary credentials unset; falling back to Mock provider")
            mock = MockMediaHostProvider()
            return await mock.upload_video(file_path, public_id)

        import hashlib
        import httpx

        url = f"https://api.cloudinary.com/v1_1/{self.cloud_name}/video/upload"
        pid = public_id or f"vid_{uuid.uuid4().hex[:12]}"

        async with httpx.AsyncClient(timeout=120.0) as client:
            if has_signed:
                timestamp = str(int(time.time()))
                to_sign = f"public_id={pid}&timestamp={timestamp}{self.api_secret}"
                signature = hashlib.sha1(to_sign.encode("utf-8")).hexdigest()
                signed_data = {
                    "api_key": self.api_key,
                    "timestamp": timestamp,
                    "public_id": pid,
                    "signature": signature,
                }
                resp = await self._post_video_file(client, url, file_path, signed_data)
                if 200 <= resp.status_code < 300:
                    res_json = resp.json()
                    secure_url = res_json.get("secure_url") or res_json.get("url")
                    logger.info("Uploaded video to Cloudinary", url=secure_url, pid=pid, mode="signed")
                    return secure_url

                err_detail = _extract_cloudinary_error(resp)
                if resp.status_code in (400, 401, 403) and has_unsigned:
                    logger.warning(
                        "Signed Cloudinary upload rejected; retrying with unsigned upload preset",
                        status=resp.status_code,
                        error=err_detail,
                        upload_preset=self.upload_preset,
                    )
                else:
                    raise RuntimeError(
                        f"Cloudinary upload failed (HTTP {resp.status_code}): {err_detail}"
                    )

            if not has_unsigned:
                raise RuntimeError("Cloudinary upload failed and no upload_preset configured.")

            resp = await self._post_video_file(
                client, url, file_path, {"upload_preset": self.upload_preset}
            )
            if 200 <= resp.status_code < 300:
                res_json = resp.json()
                secure_url = res_json.get("secure_url") or res_json.get("url")
                logger.info(
                    "Uploaded video to Cloudinary",
                    url=secure_url,
                    upload_preset=self.upload_preset,
                    mode="unsigned",
                )
                return secure_url

            err_detail = _extract_cloudinary_error(resp)
            raise RuntimeError(
                f"Cloudinary upload failed (HTTP {resp.status_code}): {err_detail}"
            )

    async def delete_video(self, media_ref: str) -> bool:
        if not self.cloud_name or not self.api_key or not self.api_secret:
            return True
        import httpx
        import hashlib
        pid = media_ref.split("/")[-1].split(".")[0]
        url = f"https://api.cloudinary.com/v1_1/{self.cloud_name}/video/destroy"
        timestamp = str(int(time.time()))
        to_sign = f"public_id={pid}&timestamp={timestamp}{self.api_secret}"
        signature = hashlib.sha1(to_sign.encode("utf-8")).hexdigest()

        data = {
            "api_key": self.api_key,
            "timestamp": timestamp,
            "public_id": pid,
            "signature": signature,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, data=data)
            return resp.status_code == 200

    async def cleanup_expired(self, max_age_days: int = 14) -> int:
        logger.info("Cloudinary auto-cleanup cycle executed", max_age_days=max_age_days)
        return 0


def get_media_host(provider_name: Optional[str] = None, base_url: str = "http://localhost:8000") -> MediaHostProvider:
    name = (provider_name or os.getenv("MEDIA_HOST_PROVIDER", "mock")).lower()
    if name == "cloudinary":
        return CloudinaryMediaHostProvider()
    elif name == "tunnel":
        return TunnelMediaHostProvider(base_url=base_url)
    return MockMediaHostProvider()
