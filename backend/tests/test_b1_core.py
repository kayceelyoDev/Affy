import os
import pytest
import pytest_asyncio
import tempfile
from pathlib import Path
from httpx import AsyncClient, ASGITransport
from backend.app.core.database import Base, engine, AsyncSessionLocal
from backend.app.core.config import settings
from backend.app.services.vault import SecretsVaultService
from backend.app.core.security import hash_password, verify_password, create_session_token, verify_session_token
from backend.app.models.models import User, Setting, SecretVault, Schedule
from backend.app.services.scheduler import app_scheduler
from backend.app.main import app

@pytest.fixture
def tmp_key_file():
    with tempfile.NamedTemporaryFile(delete=False) as f:
        path = Path(f.name)
    yield path
    if path.exists():
        path.unlink()

@pytest.mark.asyncio
async def test_vault_encryption_roundtrip(tmp_key_file):
    vault = SecretsVaultService(key_path=tmp_key_file)
    plaintext = "sk-live-super-secret-buffer-token-12345"
    
    # Encrypt
    ct, nonce, tag = vault.encrypt(plaintext)
    assert ct != plaintext
    assert len(nonce) > 0
    assert len(tag) > 0

    # Decrypt
    decrypted = vault.decrypt(ct, nonce, tag)
    assert decrypted == plaintext

    # Masking
    masked = vault.mask_secret(plaintext)
    assert "super-secret" not in masked
    assert masked.endswith("2345")
    assert "••••" in masked

@pytest.mark.asyncio
async def test_password_hashing_and_session():
    pwd = "MyStrongSecurePassword!2026"
    pwd_hash = hash_password(pwd)
    
    assert pwd_hash != pwd
    assert verify_password(pwd_hash, pwd) is True
    assert verify_password(pwd_hash, "WrongPassword") is False

    # Session token
    token = create_session_token("admin")
    assert verify_session_token(token) == "admin"
    assert verify_session_token("invalid:token") is None

@pytest.mark.asyncio
async def test_api_health_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is True
        assert "Affiliate Autopilot" in data["name"]

@pytest.mark.asyncio
async def test_login_and_masked_secrets_api():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # First-time login creates admin
        login_res = await ac.post("/api/auth/login", json={"username": "admin", "password": "initial_admin_password"})
        assert login_res.status_code == 200
        csrf_token = login_res.json()["csrf_token"]
        assert csrf_token is not None

        # Authenticated call to /api/auth/me
        me_res = await ac.get("/api/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["username"] == "admin"
        assert me_res.json()["authenticated"] is True

        # Store a secret via API
        secret_key = "BUFFER_ACCESS_TOKEN"
        raw_secret_val = "buffer_secret_token_abcdef123456"
        update_res = await ac.put(
            f"/api/settings/{secret_key}",
            json={"value": raw_secret_val, "is_secret": True},
            headers={"X-CSRF-Token": csrf_token}
        )
        assert update_res.status_code == 200
        assert update_res.json()["masked"].endswith("3456")

        # List settings and verify raw secret is NEVER returned
        settings_res = await ac.get("/api/settings")
        assert settings_res.status_code == 200
        all_settings = settings_res.json()
        buffer_setting = next((s for s in all_settings if s["key"] == secret_key), None)
        assert buffer_setting is not None
        assert buffer_setting["is_secret"] is True
        assert buffer_setting["value"] != raw_secret_val
        assert "••••" in buffer_setting["value"]
        assert raw_secret_val not in buffer_setting["value"]

        # Save multi-field Cloudinary credentials (n8n-style) & verify derived keys
        cred_res = await ac.post(
            "/api/settings/credentials/save",
            json={
                "service": "cloudinary",
                "secrets": {
                    "CLOUDINARY_API_KEY": "9988776655",
                    "CLOUDINARY_API_SECRET": "super_secret_xyz",
                },
                "settings": {
                    "CLOUDINARY_CLOUD_NAME": "mytestcloud",
                    "MEDIA_HOST_PROVIDER": "cloudinary",
                },
            },
            headers={"X-CSRF-Token": csrf_token},
        )
        assert cred_res.status_code == 200
        saved_body = cred_res.json()
        assert "CLOUDINARY_URL" in saved_body["saved_secrets"]
        assert "CLOUDINARY_CLOUD_NAME" in saved_body["saved_settings"]

        # Invalid CLOUDINARY_URL returns 400
        bad_cred = await ac.post(
            "/api/settings/credentials/save",
            json={
                "service": "cloudinary",
                "secrets": {"CLOUDINARY_URL": "not_a_cloudinary_url"},
            },
            headers={"X-CSRF-Token": csrf_token},
        )
        assert bad_cred.status_code == 400

@pytest.mark.asyncio
async def test_schedules_and_runs_api():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Login
        login_res = await ac.post("/api/auth/login", json={"username": "admin", "password": "initial_admin_password"})
        csrf_token = login_res.json()["csrf_token"]

        # List schedules
        sched_res = await ac.get("/api/schedules")
        assert sched_res.status_code == 200
        schedules = sched_res.json()
        assert len(schedules) >= 5

        # Trigger immediate run for nightly_orders_sync with CSRF token
        run_res = await ac.post(
            "/api/schedules/nightly_orders_sync/run",
            headers={"X-CSRF-Token": csrf_token}
        )
        assert run_res.status_code == 200
        run_payload = run_res.json()
        run_id = run_payload["run_id"]
        assert run_id is not None
        assert "summary" in run_payload
        assert isinstance(run_payload.get("logs"), list)

        # List runs endpoint must serialize cleanly without async MissingGreenlet errors
        runs_list_res = await ac.get("/api/runs?limit=50")
        assert runs_list_res.status_code == 200
        runs_list = runs_list_res.json()
        assert any(r["id"] == run_id for r in runs_list)

        # Check run details
        run_detail_res = await ac.get(f"/api/runs/{run_id}")
        assert run_detail_res.status_code == 200
        run_data = run_detail_res.json()
        assert run_data["id"] == run_id
        assert run_data["job_name"] == "nightly_orders_sync"

        # Toggle deactivate & activate + verify next_run_at updates
        deact_res = await ac.put(
            "/api/schedules/nightly_orders_sync",
            json={"enabled": False},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert deact_res.status_code == 200
        assert deact_res.json()["enabled"] is False
        assert deact_res.json()["next_run_at"] is None

        # Reject invalid cron expression cleanly
        bad_cron_res = await ac.put(
            "/api/schedules/nightly_orders_sync",
            json={"cron_expression": "invalid cron"},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert bad_cron_res.status_code == 400

        # Edit cron, timezone, name, description & job settings
        upd_res = await ac.put(
            "/api/schedules/nightly_orders_sync",
            json={
                "enabled": True,
                "name": "Nightly Orders Custom",
                "cron_expression": "15 22 * * *",
                "timezone": "UTC",
                "settings": {"lookback_days": 14, "notify_telegram": False},
            },
            headers={"X-CSRF-Token": csrf_token},
        )
        assert upd_res.status_code == 200
        upd_data = upd_res.json()
        assert upd_data["enabled"] is True
        assert upd_data["name"] == "Nightly Orders Custom"
        assert upd_data["cron_expression"] == "15 22 * * *"
        assert upd_data["timezone"] == "UTC"
        assert upd_data["settings"]["lookback_days"] == 14
        assert upd_data["next_run_at"] is not None

        # Reset back to built-in defaults
        reset_res = await ac.post(
            "/api/schedules/nightly_orders_sync/reset",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert reset_res.status_code == 200
        assert reset_res.json()["cron_expression"] == "57 23 * * *"

        # Create & delete custom cron job
        create_res = await ac.post(
            "/api/schedules",
            json={
                "name": "Custom Cleanup Task",
                "cron_expression": "*/15 * * * *",
                "timezone": "Asia/Manila",
                "settings": {"retention_days": 5},
            },
            headers={"X-CSRF-Token": csrf_token},
        )
        assert create_res.status_code == 201
        custom_id = create_res.json()["id"]
        del_res = await ac.delete(
            f"/api/schedules/{custom_id}",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert del_res.status_code == 200


def test_session_secret_preserves_whitespace_edge_bytes(tmp_path):
    from backend.app.core.config import settings
    from backend.app.core.security import _get_session_secret, create_session_token, verify_session_token

    orig_path = settings.SESSION_KEY_PATH
    test_key_path = tmp_path / "session.key"
    try:
        settings.SESSION_KEY_PATH = test_key_path
        # 32-byte binary key starting with \n and ending with space must NOT be truncated or regenerated
        tricky_key = b"\n" + (b"x" * 30) + b" "
        test_key_path.write_bytes(tricky_key)
        assert _get_session_secret() == tricky_key

        tok = create_session_token("tester")
        assert verify_session_token(tok) == "tester"
        assert test_key_path.read_bytes() == tricky_key

        # Fresh key generation produces 64 non-whitespace ASCII hex bytes
        test_key_path.unlink()
        fresh = _get_session_secret()
        assert len(fresh) == 64
        assert fresh.strip() == fresh
    finally:
        settings.SESSION_KEY_PATH = orig_path
