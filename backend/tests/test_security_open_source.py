import tempfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from affy.cli import find_available_port
from backend.app.core.config import settings
from backend.app.core.logging import redact_sensitive_data
from backend.app.main import _mount_static_ui, app
from backend.app.models.models import User
from backend.app.services.storage.local import LocalStorageProvider


@pytest.mark.asyncio
async def test_csrf_enforced_on_localhost_in_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:18091") as ac:
        # Missing CSRF token -> rejected even from 127.0.0.1
        res = await ac.post("/api/demo/seed")
        assert res.status_code == 403

        # Mismatched CSRF token -> rejected
        res_bad = await ac.post(
            "/api/demo/seed",
            headers={"X-CSRF-Token": "wrong"},
            cookies={"csrf_token": "expected"},
        )
        assert res_bad.status_code == 403

        # Matching double-submit CSRF token -> allowed
        res_ok = await ac.post(
            "/api/demo/seed",
            headers={"X-CSRF-Token": "valid-token-123"},
            cookies={"csrf_token": "valid-token-123"},
        )
        assert res_ok.status_code == 200


@pytest.mark.asyncio
async def test_cross_origin_and_dns_rebinding_rejected(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "HOST", "127.0.0.1")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:18091") as ac:
        # Cross-origin browser tab attempt on mutating endpoint
        res_origin = await ac.post(
            "/api/demo/seed",
            headers={
                "Origin": "https://evil.example",
                "X-CSRF-Token": "tok",
            },
            cookies={"csrf_token": "tok"},
        )
        assert res_origin.status_code == 403

        # Cross-origin attempt on auth login
        res_auth = await ac.post(
            "/api/auth/login",
            json={"username": "admin", "password": "wrong"},
            headers={"Origin": "https://evil.example"},
        )
        assert res_auth.status_code == 403

        # DNS rebinding Host header
        res_host = await ac.get("/health", headers={"Host": "evil.example:18091"})
        assert res_host.status_code == 403

        # Cross-port origin when explicit Host port is present -> rejected
        res_cross_port = await ac.post(
            "/api/demo/seed",
            headers={
                "Host": "127.0.0.1:18091",
                "Origin": "http://127.0.0.1:9999",
                "X-CSRF-Token": "tok",
            },
            cookies={"csrf_token": "tok"},
        )
        assert res_cross_port.status_code == 403

    # Reverse-proxy bare Host header (e.g. nginx $host without port) on LAN/self-hosted -> allowed for same hostname
    monkeypatch.setattr(settings, "HOST", "0.0.0.0")
    async with AsyncClient(transport=transport, base_url="http://192.0.2.10") as ac:
        res_proxy_ok = await ac.post(
            "/api/demo/seed",
            headers={
                "Host": "192.0.2.10",
                "Origin": "http://192.0.2.10:8091",
                "X-CSRF-Token": "tok",
            },
            cookies={"csrf_token": "tok"},
        )
        assert res_proxy_ok.status_code == 200

        res_proxy_evil = await ac.post(
            "/api/demo/seed",
            headers={
                "Host": "192.0.2.10",
                "Origin": "https://evil.example",
                "X-CSRF-Token": "tok",
            },
            cookies={"csrf_token": "tok"},
        )
        assert res_proxy_evil.status_code == 403


@pytest.mark.asyncio
async def test_security_headers_present():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.get("/health")
        assert res.status_code == 200
        assert res.headers.get("X-Content-Type-Options") == "nosniff"
        assert res.headers.get("X-Frame-Options") == "DENY"
        assert res.headers.get("Referrer-Policy") == "no-referrer"


@pytest.mark.asyncio
async def test_storage_blocks_internal_secrets_and_traversal():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "data"
        sibling = Path(tmp) / "data_other"
        root.mkdir()
        sibling.mkdir()
        (root / ".vault.key").write_bytes(b"secret-key-material")
        (root / ".session.key").write_bytes(b"session-key-material")
        (root / "autopilot.db").write_bytes(b"sqlite-bytes")
        (root / "backups").mkdir()
        (root / "backups" / "snap.json").write_text("{}", encoding="utf-8")
        (root / "clips" / "demo.mp4").parent.mkdir(parents=True, exist_ok=True)
        (root / "clips" / "demo.mp4").write_bytes(b"mp4")
        (sibling / "leak.mp4").write_bytes(b"sibling-mp4")

        provider = LocalStorageProvider(root_dir=root)
        listed = await provider.list("")
        names = {item.name for item in listed}
        assert ".vault.key" not in names
        assert ".session.key" not in names
        assert "autopilot.db" not in names
        assert "backups" not in names
        assert "clips" in names

        for forbidden in (".vault.key", ".session.key", "autopilot.db", "backups/snap.json", "../data_other/leak.mp4"):
            with pytest.raises(ValueError):
                provider._resolve_safe(forbidden)

        assert provider._resolve_safe("clips/demo.mp4").is_file()


@pytest.mark.asyncio
async def test_storage_preview_api_blocks_vault_and_db_files(client: AsyncClient, db_session: AsyncSession):
    db_session.add(User(username="admin", password_hash="x"))
    await db_session.commit()
    for path in (".vault.key", ".session.key", "autopilot.db", "../outside.mp4"):
        res = await client.get(f"/api/storage/preview/{path}")
        assert res.status_code in (400, 403, 404)


def test_logging_redacts_secrets_and_tokens():
    bot_tok = "123456789:" + ("A" * 35)
    gkey = "AIza" + ("DummyKeyValue1234567890" * 2)[:35]
    bearer = "Bearer " + ("abcDEF1234567890." * 2)
    event = {
        "event": "auth_debug",
        "token": "super-secret-value-1234567890",
        "msg": f"{bearer} and bot {bot_tok} and {gkey}",
    }
    cleaned = redact_sensitive_data(None, None, event)
    assert cleaned["token"] == "[REDACTED]"
    assert "abcDEF1234567890" not in cleaned["msg"]
    assert "A" * 20 not in cleaned["msg"]
    assert "DummyKeyValue" not in cleaned["msg"]


@pytest.mark.asyncio
async def test_spa_static_ui_mounting_keeps_api_404():
    with tempfile.TemporaryDirectory() as tmp:
        dist = Path(tmp)
        (dist / "index.html").write_text("<html><body>Affy UI</body></html>", encoding="utf-8")
        (dist / "manifest.json").write_text('{"name":"Affy"}', encoding="utf-8")

        spa_app = FastAPI()

        @spa_app.get("/api/ping")
        async def ping():
            return {"ok": True}

        assert _mount_static_ui(spa_app, dist_dir=dist) is True

        transport = ASGITransport(app=spa_app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r_root = await ac.get("/")
            assert r_root.status_code == 200
            assert "Affy UI" in r_root.text

            r_route = await ac.get("/settings")
            assert r_route.status_code == 200
            assert "Affy UI" in r_route.text

            r_manifest = await ac.get("/manifest.json")
            assert r_manifest.status_code == 200
            assert '"Affy"' in r_manifest.text

            r_api_404 = await ac.get("/api/does-not-exist")
            assert r_api_404.status_code == 404


def test_find_available_port_returns_free_loopback_port():
    port = find_available_port("127.0.0.1", 18091, strict=False)
    assert 18091 <= port < 18191


def test_stdlib_logging_silences_httpx_and_redacts_telegram_token():
    import logging
    from backend.app.core.logging import _StdlibSecretRedactingFilter, configure_logging

    configure_logging(debug=False)
    assert logging.getLogger("httpx").level >= logging.WARNING

    bot_tok = "123456789:" + ("B" * 35)
    rec = logging.LogRecord(
        name="httpx",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="HTTP Request: GET https://api.telegram.org/bot%s/getUpdates",
        args=(bot_tok,),
        exc_info=None,
    )
    flt = _StdlibSecretRedactingFilter()
    assert flt.filter(rec) is True
    assert bot_tok not in rec.getMessage()
    assert "[REDACTED_BOT_TOKEN]" in rec.getMessage()
