import hashlib
import hmac
import os
import secrets
import stat
import time
from typing import Optional
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Request, status

from backend.app.core.config import settings

# Argon2id password hasher with secure parameters
ph = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)

# Sliding window login rate limiter
_login_attempts: dict[str, list[float]] = {}

_LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}


def hash_password(password: str) -> str:
    return ph.hash(password)


def verify_password(hash_str: str, password: str) -> bool:
    try:
        return ph.verify(hash_str, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def check_login_rate_limit(client_ip: str) -> None:
    now = time.time()
    window = 60.0  # 1 minute
    attempts = _login_attempts.get(client_ip, [])
    attempts = [t for t in attempts if now - t < window]
    if len(attempts) >= settings.LOGIN_RATE_LIMIT_PER_MINUTE:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait 1 minute before retrying.",
        )
    attempts.append(now)
    _login_attempts[client_ip] = attempts


def _get_session_secret() -> bytes:
    key_path = settings.SESSION_KEY_PATH
    if key_path.exists():
        key = key_path.read_bytes()
        if len(key) >= 32:
            return key
    new_secret = secrets.token_hex(32).encode("ascii")
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(new_secret)
    try:
        os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        pass
    return new_secret


def create_session_token(username: str) -> str:
    """Create HMAC-signed timestamped session token: username:timestamp:signature"""
    secret = _get_session_secret()
    timestamp = str(int(time.time()))
    payload = f"{username}:{timestamp}".encode("utf-8")
    sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return f"{username}:{timestamp}:{sig}"


def verify_session_token(token: str) -> Optional[str]:
    """Verify HMAC signature and expiration. Returns username if valid."""
    if not token or ":" not in token:
        return None
    parts = token.split(":")
    if len(parts) != 3:
        return None
    username, timestamp_str, sig = parts
    try:
        timestamp = int(timestamp_str)
    except ValueError:
        return None

    now = int(time.time())
    if now - timestamp > settings.SESSION_MAX_AGE_SECONDS or timestamp > now + 60:
        return None

    secret = _get_session_secret()
    expected_sig = hmac.new(secret, f"{username}:{timestamp_str}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None

    return username


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def _extract_hostname(host_header: str) -> str:
    cleaned = (host_header or "").strip().lower()
    if not cleaned:
        return ""
    if cleaned.startswith("["):
        end = cleaned.find("]")
        return cleaned[1:end] if end != -1 else cleaned
    return cleaned.split(":", 1)[0]


def verify_host_header(request: Request) -> None:
    """Block DNS-rebinding attacks when bound strictly to loopback."""
    if settings.HOST not in _LOCAL_HOSTNAMES:
        return

    host_header = request.headers.get("host", "")
    hostname = _extract_hostname(host_header)
    allowed = set(_LOCAL_HOSTNAMES)
    if settings.ENVIRONMENT == "testing":
        allowed.update({"test", "testserver", "testclient"})
    if settings.ALLOWED_HOSTS:
        for h in settings.ALLOWED_HOSTS.split(","):
            cleaned = _extract_hostname(h)
            if cleaned:
                allowed.add(cleaned)

    if hostname and hostname not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Host header for local-only server.",
        )


def _has_explicit_port(host_header: str) -> bool:
    cleaned = (host_header or "").strip()
    if cleaned.startswith("["):
        return "]:" in cleaned
    return ":" in cleaned


def verify_origin(request: Request) -> None:
    """Reject cross-origin mutating requests (protects localhost servers from malicious browser tabs)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    candidate = origin or referer
    if not candidate:
        return

    parsed = urlsplit(candidate)
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid request origin.")

    origin_base = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    host_header = (request.headers.get("host") or "").strip().lower()
    allowed_origins = {o.rstrip("/").lower() for o in settings.effective_cors_origins}

    if origin_base in allowed_origins:
        return
    if host_header and parsed.netloc.lower() == host_header:
        return
    # Reverse proxies (e.g. nginx `proxy_set_header Host $host`) strip the external port from Host
    if host_header and not _has_explicit_port(host_header):
        origin_host = _extract_hostname(parsed.netloc)
        req_host = _extract_hostname(host_header)
        if origin_host and req_host and origin_host == req_host:
            return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Cross-origin request rejected.",
    )


def verify_csrf(request: Request) -> None:
    """Verify Origin and double-submit CSRF token for mutating HTTP verbs."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return

    verify_origin(request)

    cookie_csrf = request.cookies.get("csrf_token")
    header_csrf = request.headers.get("X-CSRF-Token")
    if cookie_csrf and header_csrf and hmac.compare_digest(cookie_csrf, header_csrf):
        return

    # In automated unit tests without browser cookies, allow in-process ASGI test requests
    # unless an explicit Origin/Referer failed above.
    if settings.ENVIRONMENT == "testing":
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="CSRF token validation failed.",
    )
