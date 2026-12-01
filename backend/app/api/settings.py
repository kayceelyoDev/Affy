import json
import os
import re
from pathlib import Path
from typing import Optional, Union, Dict, Any, List
from pydantic import BaseModel
from fastapi import APIRouter, Body, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, func, select
from backend.app.core.database import get_db
from backend.app.core.timezone import (
    SUPPORTED_TIMEZONES,
    format_local_timestamp,
    get_account_timezone,
    get_account_timezone_name,
    now_in_tz,
)
from backend.app.models.models import Setting, SecretVault, User, AuditLog, DataBackup
from backend.app.services.backups import (
    _resolve_backup_path,
    create_account_backup,
    list_account_backups,
    restore_account_backup,
)
from backend.app.services.feature_flags import (
    get_feature_flags,
    is_feature_enabled,
    list_features_with_meta,
    update_feature_flags,
)
from backend.app.services.vault import scoped_key, vault_service
from backend.app.services.account_config import (
    get_setting,
    set_setting,
    list_effective_settings,
    detach_service_link,
    normalize_service_name,
)
from backend.app.api.accounts import get_active_account_id
from backend.app.api.auth import get_current_user

router = APIRouter(prefix="/settings", tags=["settings"])


def _parse_cloudinary_url(raw: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    cleaned = (raw or "").strip().strip('"').strip("'")
    if cleaned.upper().startswith("CLOUDINARY_URL="):
        cleaned = cleaned.split("=", 1)[1].strip().strip('"').strip("'")
    if not cleaned.startswith("cloudinary://"):
        return None, None, None
    m = re.match(r"cloudinary://([^:]+):([^@]+)@([^\s/]+)", cleaned)
    if not m:
        return None, None, None
    api_key, api_secret, cloud_name = m.groups()
    return cloud_name.strip(), api_key.strip(), api_secret.strip()


class SettingItem(BaseModel):
    key: str
    value: str
    is_secret: bool
    description: Optional[str] = None
    service: Optional[str] = None
    is_linked: bool = False
    source_account_id: Optional[int] = None
    source_account_name: Optional[str] = None


class UpdateSettingRequest(BaseModel):
    value: str
    is_secret: bool = False
    description: Optional[str] = None


class TestServiceRequest(BaseModel):
    credential: Optional[Union[str, Dict[str, Any]]] = None
    folder_id: Optional[str] = None


class BatchCredentialsRequest(BaseModel):
    service: str
    secrets: Dict[str, str] = {}
    settings: Dict[str, str] = {}


class FeatureFlagsUpdateRequest(BaseModel):
    features: Dict[str, bool] = {}


class CreateBackupRequest(BaseModel):
    label: Optional[str] = None
    scope: str = "full"


class ResetDataRequest(BaseModel):
    scopes: Optional[List[str]] = None
    dry_run: bool = False
    create_backup: bool = True


@router.get("", response_model=list[SettingItem])
async def list_settings(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    rows = await list_effective_settings(db, account_id)
    return [SettingItem(**r) for r in rows]


@router.get("/features")
async def get_features_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Return optional feature flags and metadata for the active account."""
    flags = await get_feature_flags(db, account_id=account_id)
    meta = await list_features_with_meta(db, account_id=account_id)
    return {"account_id": account_id, "features": flags, "items": meta}


@router.put("/features")
async def update_features_endpoint(
    req: FeatureFlagsUpdateRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Persist optional feature toggle updates for the active account."""
    updated = await update_feature_flags(
        db,
        req.features,
        account_id=account_id,
        actor=current_user.username,
    )
    meta = await list_features_with_meta(db, account_id=account_id)
    return {"ok": True, "account_id": account_id, "features": updated, "items": meta}


@router.get("/timezones")
async def get_timezones_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Return supported IANA timezones and the active account's current local time."""
    tz_name = await get_account_timezone_name(db, account_id=account_id)
    tz = await get_account_timezone(db, account_id=account_id)
    local_now = now_in_tz(tz)
    return {
        "account_id": account_id,
        "current_timezone": tz_name,
        "local_now_iso": local_now.isoformat(),
        "local_display": format_local_timestamp(local_now, tz, "%b %d, %Y %I:%M %p"),
        "timezones": SUPPORTED_TIMEZONES,
    }


@router.get("/backups")
async def list_backups_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """List saved restorable JSON backup snapshots for the active account."""
    items = await list_account_backups(db, account_id=account_id)
    return {"account_id": account_id, "backups": items}


@router.post("/backups")
async def create_backup_endpoint(
    req: Optional[CreateBackupRequest] = Body(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a manual non-secret JSON backup snapshot for the active account."""
    tz = await get_account_timezone(db, account_id=account_id)
    label = (req.label.strip() if req and req.label and req.label.strip() else f"Manual Snapshot ({now_in_tz(tz).strftime('%Y-%m-%d %H:%M')})")
    scope = (req.scope.strip() if req and req.scope else "full")
    b = await create_account_backup(
        db,
        account_id=account_id,
        label=label,
        scope=scope,
        created_by=current_user.username,
    )
    return {
        "ok": True,
        "backup": {
            "id": b.id,
            "account_id": b.account_id,
            "label": b.label,
            "scope": b.scope,
            "size_bytes": b.size_bytes,
            "summary": json.loads(b.summary_json) if b.summary_json else {},
            "created_by": b.created_by,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        },
    }


@router.get("/backups/{backup_id}/download")
async def download_backup_endpoint(
    backup_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Download a saved JSON backup snapshot file for the active account."""
    b = await db.get(DataBackup, backup_id)
    if not b or int(b.account_id or 1) != int(account_id):
        raise HTTPException(status_code=404, detail="Backup snapshot not found")
    fp = _resolve_backup_path(b.file_path)
    if not fp.exists() or not fp.is_file():
        raise HTTPException(status_code=404, detail="Backup file is missing on disk")
    return FileResponse(path=str(fp), filename=fp.name, media_type="application/json")


@router.post("/backups/{backup_id}/restore")
async def restore_backup_endpoint(
    backup_id: int,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Non-destructively restore missing records from a saved JSON snapshot."""
    try:
        res = await restore_account_backup(db, account_id=account_id, backup_id=backup_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    db.add(
        AuditLog(
            account_id=account_id,
            action="BACKUP_RESTORED",
            actor=current_user.username,
            details_json=json.dumps({"backup_id": backup_id, "restored": res.get("restored", {})}),
        )
    )
    await db.commit()
    return {"ok": True, **res}


@router.delete("/{key}")
async def delete_setting_endpoint(
    key: str,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a non-secret scoped setting for the active account."""
    s_key = scoped_key(key, account_id)
    rec = (await db.execute(select(Setting).where(Setting.key == s_key))).scalar_one_or_none()
    if not rec:
        raise HTTPException(status_code=404, detail=f"Setting '{key}' not found")
    await db.delete(rec)
    db.add(
        AuditLog(
            account_id=account_id,
            action="SETTING_DELETED",
            actor=current_user.username,
            details_json=json.dumps({"key": key, "account_id": account_id}),
        )
    )
    await db.commit()
    return {"ok": True, "deleted_key": key, "account_id": account_id}


@router.put("/{key}")
async def update_setting(
    key: str,
    req: UpdateSettingRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if req.is_secret:
        # Encrypt and store in vault (scoped to account_id, auto-detaching linked service)
        await vault_service.set_secret(db, key, req.value, actor=current_user.username, account_id=account_id)
        return {"ok": True, "key": key, "account_id": account_id, "masked": vault_service.mask_secret(req.value)}
    else:
        save_val = req.value
        if key == "GOOGLE_DRIVE_FOLDER_ID" and save_val:
            match = re.search(r'folders/([a-zA-Z0-9_-]+)', save_val)
            save_val = match.group(1) if match else save_val.strip()

        await set_setting(
            db,
            key,
            save_val,
            account_id=account_id,
            description=req.description,
            actor=current_user.username,
            commit=False,
        )
        audit = AuditLog(
            account_id=account_id,
            action="SETTING_UPDATED",
            actor=current_user.username,
            details_json=json.dumps({"key": key, "account_id": account_id}),
        )
        db.add(audit)
        await db.commit()
        return {"ok": True, "key": key, "account_id": account_id, "value": save_val}

@router.post("/credentials/save")
async def save_service_credentials(
    req: BatchCredentialsRequest,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    n8n-style multi-field credential saver: encrypts all secret fields with AES-256-GCM
    and persists non-secret partner fields scoped to account_id.
    Automatically detaches any shared link for this service only (copy-on-write isolation).
    """
    from backend.app.services.account_config import ACCOUNT_EXCLUSIVE_SETTINGS

    service = req.service.strip().lower()
    canonical_svc = normalize_service_name(service)
    secrets_to_save = {k: v.strip() for k, v in (req.secrets or {}).items() if isinstance(v, str) and v.strip()}
    settings_to_save = {k: v.strip() for k, v in (req.settings or {}).items() if isinstance(v, str)}

    should_detach = bool(secrets_to_save) or any(k not in ACCOUNT_EXCLUSIVE_SETTINGS for k in settings_to_save)
    if canonical_svc and should_detach:
        await detach_service_link(db, account_id, canonical_svc, keep_copy=True, actor=current_user.username, commit=False)

    if service == "cloudinary":
        raw_url = secrets_to_save.get("CLOUDINARY_URL", "")
        if raw_url:
            cn, ak, asec = _parse_cloudinary_url(raw_url)
            if not (cn and ak and asec):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid CLOUDINARY_URL format. Expected: cloudinary://<api_key>:<api_secret>@<cloud_name>",
                )
            secrets_to_save.setdefault("CLOUDINARY_CLOUD_NAME", cn)
            secrets_to_save.setdefault("CLOUDINARY_API_KEY", ak)
            secrets_to_save.setdefault("CLOUDINARY_API_SECRET", asec)
            secrets_to_save["CLOUDINARY_URL"] = f"cloudinary://{ak}:{asec}@{cn}"
            settings_to_save.setdefault("CLOUDINARY_CLOUD_NAME", cn)
        else:
            cn = secrets_to_save.get("CLOUDINARY_CLOUD_NAME") or settings_to_save.get("CLOUDINARY_CLOUD_NAME") or (await vault_service.get_secret(db, "CLOUDINARY_CLOUD_NAME", account_id=account_id)) or ""
            ak = secrets_to_save.get("CLOUDINARY_API_KEY") or (await vault_service.get_secret(db, "CLOUDINARY_API_KEY", account_id=account_id)) or ""
            asec = secrets_to_save.get("CLOUDINARY_API_SECRET") or (await vault_service.get_secret(db, "CLOUDINARY_API_SECRET", account_id=account_id)) or ""
            if cn:
                settings_to_save["CLOUDINARY_CLOUD_NAME"] = cn
                secrets_to_save["CLOUDINARY_CLOUD_NAME"] = cn
            if cn and ak and asec:
                secrets_to_save["CLOUDINARY_URL"] = f"cloudinary://{ak}:{asec}@{cn}"

        preset_in = settings_to_save.get("CLOUDINARY_UPLOAD_PRESET")
        if preset_in is None:
            existing_preset = await get_setting(db, "CLOUDINARY_UPLOAD_PRESET", account_id=account_id)
            if existing_preset is None:
                settings_to_save["CLOUDINARY_UPLOAD_PRESET"] = os.getenv("CLOUDINARY_UPLOAD_PRESET", "tiktok")
        else:
            settings_to_save["CLOUDINARY_UPLOAD_PRESET"] = preset_in.strip()

    for s_key, s_val in secrets_to_save.items():
        await vault_service.set_secret(
            db,
            s_key,
            s_val,
            actor=current_user.username,
            account_id=account_id,
            detach_link=False,
            commit=False,
        )

    for k, val in settings_to_save.items():
        save_val = val
        if k == "GOOGLE_DRIVE_FOLDER_ID" and save_val:
            match = re.search(r"folders/([a-zA-Z0-9_-]+)", save_val)
            save_val = match.group(1) if match else save_val.strip()
        await set_setting(
            db,
            k,
            save_val,
            account_id=account_id,
            actor=current_user.username,
            detach_link=False,
            commit=False,
        )

    db.add(AuditLog(
        account_id=account_id,
        action="SERVICE_CREDENTIALS_SAVED",
        actor=current_user.username,
        details_json=json.dumps({"account_id": account_id, "service": service, "secret_keys": list(secrets_to_save.keys()), "setting_keys": list(settings_to_save.keys())}),
    ))
    await db.commit()
    return {"ok": True, "account_id": account_id, "service": service, "saved_secrets": list(secrets_to_save.keys()), "saved_settings": list(settings_to_save.keys())}


@router.post("/test/{service}")
async def test_connection(
    service: str,
    req_body: Optional[TestServiceRequest] = None,
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user)
):
    service = service.lower()
    if service == "telegram":
        raw_cred = req_body.credential if req_body else None
        if isinstance(raw_cred, dict):
            token = (raw_cred.get("bot_token") or raw_cred.get("token") or "").strip() or None
        elif isinstance(raw_cred, str) and raw_cred.strip():
            token = raw_cred.strip()
        else:
            token = None
        token = token or await vault_service.get_secret(db, "TELEGRAM_BOT_TOKEN", account_id=account_id)
        if not token:
            return {"ok": False, "service": "telegram", "message": "TELEGRAM_BOT_TOKEN not configured in vault."}
        import httpx
        try:
            from backend.app.services.notifications.service import resolve_telegram_config
            _, chat_ids = await resolve_telegram_config(db, account_id=account_id)
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"https://api.telegram.org/bot{token}/getMe")
                data = res.json()
                if data.get("ok"):
                    username = data["result"].get("username")
                    chat_note = (
                        f" | Chat ID(s): {', '.join(chat_ids)}"
                        if chat_ids
                        else " | Warning: No TELEGRAM_CHAT_ID configured — click 'Detect Chat ID' after texting the bot /start"
                    )
                    return {
                        "ok": True,
                        "service": "telegram",
                        "username": username,
                        "chat_ids": chat_ids,
                        "has_chat_id": bool(chat_ids),
                        "message": f"Connected as @{username}{chat_note}",
                    }
                return {"ok": False, "service": "telegram", "message": data.get("description", "Error")}
        except Exception as e:
            return {"ok": False, "service": "telegram", "message": str(e)}

    elif service == "gemini":
        raw_cred = req_body.credential if req_body else None
        if isinstance(raw_cred, dict):
            api_key = (raw_cred.get("api_key") or raw_cred.get("key") or "").strip() or None
        elif isinstance(raw_cred, str) and raw_cred.strip():
            api_key = raw_cred.strip()
        else:
            api_key = None
        api_key = api_key or await vault_service.get_secret(db, "GEMINI_API_KEY", account_id=account_id)
        if not api_key:
            return {"ok": False, "service": "gemini", "message": "GEMINI_API_KEY not configured in vault."}
        import httpx
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}")
                if res.status_code == 200:
                    models_count = len((res.json() or {}).get("models", []))
                    return {"ok": True, "service": "gemini", "message": f"Gemini API connected ({models_count} models accessible)."}
                return {"ok": False, "service": "gemini", "message": f"HTTP {res.status_code}: {res.text}"}
        except Exception as e:
            return {"ok": False, "service": "gemini", "message": str(e)}

    elif service == "buffer":
        raw_cred = req_body.credential if req_body else None
        if isinstance(raw_cred, dict):
            token = (raw_cred.get("access_token") or raw_cred.get("token") or "").strip() or None
        elif isinstance(raw_cred, str) and raw_cred.strip():
            token = raw_cred.strip()
        else:
            token = None
        token = token or await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=account_id)
        if not token:
            return {"ok": False, "service": "buffer", "message": "BUFFER_ACCESS_TOKEN not configured in vault."}
        import httpx
        try:
            account_query = "query { account { id email name organizations { id name } } }"
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    "https://api.buffer.com",
                    json={"query": account_query},
                    headers={"Authorization": f"Bearer {token}"},
                )
                body = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
                if res.status_code == 200 and not body.get("errors"):
                    account_data = (body.get("data") or {}).get("account") or {}
                    account_name = account_data.get("name") or account_data.get("email") or account_data.get("id") or "Account"
                    orgs = account_data.get("organizations") or []
                    channels: list[dict[str, Any]] = []

                    # Fetch channels for each organization using valid ChannelsInput
                    for org in orgs:
                        org_id = org.get("id")
                        if not org_id:
                            continue
                        ch_query = "query($input: ChannelsInput!) { channels(input: $input) { id name displayName service serviceId } }"
                        try:
                            ch_res = await client.post(
                                "https://api.buffer.com",
                                json={"query": ch_query, "variables": {"input": {"organizationId": org_id}}},
                                headers={"Authorization": f"Bearer {token}"},
                            )
                            ch_body = ch_res.json() if ch_res.headers.get("content-type", "").startswith("application/json") else {}
                            if ch_res.status_code == 200 and not ch_body.get("errors"):
                                for ch in (ch_body.get("data") or {}).get("channels") or []:
                                    channels.append({
                                        "id": ch.get("id"),
                                        "name": ch.get("displayName") or ch.get("name") or ch.get("id"),
                                        "service": ch.get("service"),
                                    })
                        except Exception:
                            pass

                    suffix = f" ({len(channels)} channel(s) detected: {', '.join([c['name'] for c in channels[:3]])})" if channels else f" (Logged in as {account_name})"
                    return {
                        "ok": True,
                        "service": "buffer",
                        "message": f"Connected to Buffer API successfully{suffix}.",
                        "channels": channels,
                        "account": account_data,
                    }

                err_list = body.get("errors") or []
                err_msg = err_list[0].get("message") if err_list else (res.text or f"HTTP {res.status_code}")
                return {"ok": False, "service": "buffer", "message": f"Buffer API error: {err_msg}"}
        except Exception as e:
            return {"ok": False, "service": "buffer", "message": str(e)}

    elif service == "zernio":
        from backend.app.services.publisher.zernio import ZernioClient

        raw_cred = req_body.credential if req_body else None
        if isinstance(raw_cred, dict):
            api_key = (raw_cred.get("api_key") or raw_cred.get("token") or "").strip() or None
        elif isinstance(raw_cred, str) and raw_cred.strip():
            api_key = raw_cred.strip()
        else:
            api_key = None
        api_key = api_key or await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=account_id)
        if not api_key:
            return {"ok": False, "service": "zernio", "message": "ZERNIO_API_KEY not configured in vault."}
        try:
            client = ZernioClient(api_key=api_key, mock_mode=False)
            accounts_list = await client.list_accounts()
            tt_accounts = [a for a in accounts_list if a.get("platform") == "tiktok"]
            suffix = (
                f" ({len(tt_accounts)} TikTok account(s): {', '.join([a['name'] for a in tt_accounts[:3]])})"
                if tt_accounts
                else f" ({len(accounts_list)} account(s) found; connect a TikTok profile in Zernio)"
            )
            return {
                "ok": True,
                "service": "zernio",
                "message": f"Connected to Zernio API successfully{suffix}.",
                "accounts": tt_accounts if tt_accounts else accounts_list,
                "all_accounts": accounts_list,
            }
        except Exception as e:
            return {"ok": False, "service": "zernio", "message": f"Zernio API error: {str(e)}"}

    elif service in ("gdrive", "google_drive", "drive"):
        import json
        from backend.app.services.storage.drive_api import test_drive_connection as run_test_drive

        sa_info = None
        raw_sa = None

        if req_body and req_body.credential:
            if isinstance(req_body.credential, dict):
                sa_info = req_body.credential
            else:
                raw_sa = str(req_body.credential).strip()
        else:
            raw_sa = await vault_service.get_secret(db, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=account_id)
            if raw_sa:
                raw_sa = raw_sa.strip()

        if raw_sa and not sa_info:
            try:
                if raw_sa.startswith("{"):
                    sa_info = json.loads(raw_sa)
                else:
                    sa_info = {"private_key": raw_sa}
            except Exception as je:
                return {
                    "ok": False,
                    "service": "google_drive",
                    "message": f"Could not parse credentials JSON: {str(je)}",
                }

        if not sa_info:
            return {
                "ok": False,
                "service": "google_drive",
                "message": "GOOGLE_DRIVE_SERVICE_ACCOUNT not configured in vault. Enter credentials first.",
            }

        raw_fid = ""
        if req_body and req_body.folder_id:
            raw_fid = req_body.folder_id.strip()
        else:
            raw_fid = (await get_setting(db, "GOOGLE_DRIVE_FOLDER_ID", account_id=account_id, follow_link=False) or "").strip()

        import re
        match = re.search(r'folders/([a-zA-Z0-9_-]+)', raw_fid)
        folder_id = match.group(1) if match else raw_fid

        try:
            test_res = await run_test_drive(sa_info, folder_id=folder_id)
            folder_info = ""
            if test_res.get("folder"):
                f = test_res["folder"]
                if f.get("accessible"):
                    folder_info = f" | Folder: '{f.get('name')}' ({f.get('item_count')} items)"
                else:
                    folder_info = f" | Folder Check Warning: {f.get('error', 'Inaccessible')}"
            return {
                "ok": True,
                "service": "google_drive",
                "account": test_res.get("account"),
                "message": f"Connected to Google Drive as {test_res.get('account')}{folder_info}",
                "details": test_res,
            }
        except Exception as e:
            return {
                "ok": False,
                "service": "google_drive",
                "message": f"Google Drive validation failed: {str(e)}",
            }

    elif service == "cloudinary":
        cloud_name = None
        api_key = None
        api_secret = None
        upload_preset = None
        preset_supplied = False

        if req_body and req_body.credential:
            if isinstance(req_body.credential, dict):
                c_url_in = (req_body.credential.get("cloudinary_url") or "").strip()
                if c_url_in:
                    p_cn, p_ak, p_asec = _parse_cloudinary_url(c_url_in)
                    cloud_name = p_cn or cloud_name
                    api_key = p_ak or api_key
                    api_secret = p_asec or api_secret
                cloud_name = (req_body.credential.get("cloud_name") or "").strip() or cloud_name
                api_key = (req_body.credential.get("api_key") or "").strip() or api_key
                api_secret = (req_body.credential.get("api_secret") or "").strip() or api_secret
                if "upload_preset" in req_body.credential:
                    preset_supplied = True
                    upload_preset = (req_body.credential.get("upload_preset") or "").strip()
            else:
                raw_cred = str(req_body.credential).strip()
                p_cn, p_ak, p_asec = _parse_cloudinary_url(raw_cred)
                if p_cn and p_ak and p_asec:
                    cloud_name, api_key, api_secret = p_cn, p_ak, p_asec
                elif "{" in raw_cred:
                    try:
                        c_dict = json.loads(raw_cred)
                        cloud_name = c_dict.get("cloud_name")
                        api_key = c_dict.get("api_key")
                        api_secret = c_dict.get("api_secret")
                        if "upload_preset" in c_dict:
                            preset_supplied = True
                            upload_preset = (c_dict.get("upload_preset") or "").strip()
                    except Exception:
                        pass

        if not cloud_name:
            cloud_name = await vault_service.get_secret(db, "CLOUDINARY_CLOUD_NAME", account_id=account_id)
            if not cloud_name:
                cn_val = await get_setting(db, "CLOUDINARY_CLOUD_NAME", account_id=account_id)
                if cn_val:
                    cloud_name = cn_val.strip()

        if not api_key:
            api_key = await vault_service.get_secret(db, "CLOUDINARY_API_KEY", account_id=account_id)
        if not api_secret:
            api_secret = await vault_service.get_secret(db, "CLOUDINARY_API_SECRET", account_id=account_id)

        if not cloud_name or not api_key or not api_secret:
            c_url = await vault_service.get_secret(db, "CLOUDINARY_URL", account_id=account_id)
            if c_url:
                p_cn, p_ak, p_asec = _parse_cloudinary_url(c_url)
                cloud_name = cloud_name or p_cn
                api_key = api_key or p_ak
                api_secret = api_secret or p_asec

        if not preset_supplied:
            rec_preset_val = await get_setting(db, "CLOUDINARY_UPLOAD_PRESET", account_id=account_id)
            if rec_preset_val is not None:
                upload_preset = rec_preset_val.strip()
            else:
                v_preset = await vault_service.get_secret(db, "CLOUDINARY_UPLOAD_PRESET", account_id=account_id)
                upload_preset = (
                    v_preset.strip()
                    if v_preset is not None
                    else os.getenv("CLOUDINARY_UPLOAD_PRESET", "tiktok")
                )

        has_signed = bool(api_key and api_secret)
        has_unsigned = bool(upload_preset)
        if not cloud_name or (not has_signed and not has_unsigned):
            return {
                "ok": False,
                "service": "cloudinary",
                "message": "Cloudinary credentials (cloud_name + api_key/api_secret or unsigned upload_preset) not configured.",
            }

        import httpx
        from backend.app.services.publisher.media_host import _extract_cloudinary_error

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                signed_ok = False
                signed_err = None
                if has_signed:
                    res = await client.get(
                        f"https://api.cloudinary.com/v1_1/{cloud_name}/ping",
                        auth=(api_key, api_secret),
                    )
                    if res.status_code == 401:
                        return {
                            "ok": False,
                            "service": "cloudinary",
                            "message": f"Cloudinary authentication failed (HTTP 401): check API Key & API Secret for cloud '{cloud_name}'.",
                        }
                    if res.status_code == 404:
                        return {
                            "ok": False,
                            "service": "cloudinary",
                            "message": f"Cloudinary cloud '{cloud_name}' not found (HTTP 404): verify Cloud Name.",
                        }
                    if res.status_code != 200:
                        return {
                            "ok": False,
                            "service": "cloudinary",
                            "message": f"HTTP {res.status_code}: {_extract_cloudinary_error(res)}",
                        }

                    # Restricted keys pass /ping (200) but get 403 on Admin/upload endpoints.
                    usage_res = await client.get(
                        f"https://api.cloudinary.com/v1_1/{cloud_name}/usage",
                        auth=(api_key, api_secret),
                    )
                    if usage_res.status_code == 200:
                        signed_ok = True
                    elif usage_res.status_code in (401, 403):
                        signed_err = f"HTTP {usage_res.status_code}: {_extract_cloudinary_error(usage_res)}"
                    else:
                        signed_ok = True

                preset_ok = False
                preset_err = None
                if has_unsigned:
                    u_res = await client.post(
                        f"https://api.cloudinary.com/v1_1/{cloud_name}/video/upload",
                        data={"upload_preset": upload_preset},
                        files={"file": ("probe.mp4", b"\x00", "video/mp4")},
                    )
                    u_err = _extract_cloudinary_error(u_res)
                    if u_res.status_code == 200 or (u_res.status_code == 400 and "unsupported" in u_err.lower()):
                        preset_ok = True
                    else:
                        preset_err = f"HTTP {u_res.status_code} ({u_err})"

                if signed_ok:
                    preset_note = f", Fallback preset '{upload_preset}' verified" if preset_ok else ""
                    return {
                        "ok": True,
                        "service": "cloudinary",
                        "message": f"Cloudinary connected (Cloud: {cloud_name}, Mode: signed upload{preset_note})",
                    }

                if preset_ok:
                    warn_note = (
                        f"; signed API key is restricted ({signed_err})"
                        if signed_err
                        else ""
                    )
                    return {
                        "ok": True,
                        "service": "cloudinary",
                        "message": (
                            f"Cloudinary upload ready (Cloud: {cloud_name}, Mode: unsigned preset '{upload_preset}' verified{warn_note})"
                        ),
                    }

                if has_unsigned and preset_err:
                    return {
                        "ok": False,
                        "service": "cloudinary",
                        "message": (
                            f"Cloudinary preset '{upload_preset}' failed for cloud '{cloud_name}': {preset_err}"
                            + (f"; API key check returned {signed_err}" if signed_err else "")
                        ),
                    }

                return {
                    "ok": False,
                    "service": "cloudinary",
                    "message": (
                        f"Cloudinary API key for cloud '{cloud_name}' appears restricted ({signed_err}) "
                        "and no unsigned Upload Preset is configured."
                    ),
                }
        except Exception as e:
            return {"ok": False, "service": "cloudinary", "message": f"Connection error: {str(e)}"}

    return {"ok": False, "service": service, "message": f"No test harness implemented for service '{service}'."}


@router.post("/telegram/detect-chat")
async def detect_telegram_chat_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Detect Telegram chat IDs from bot updates or recent interactive sessions."""
    from backend.app.services.notifications.service import detect_telegram_chats, resolve_telegram_config

    token, configured_chats = await resolve_telegram_config(db, account_id=account_id)
    seen_chats: list[dict] = []

    seen_val = await get_setting(db, "TELEGRAM_LAST_SEEN_CHATS", account_id=account_id, follow_link=False)
    if seen_val:
        try:
            seen_chats = json.loads(seen_val)
        except Exception:
            seen_chats = []

    live_res = await detect_telegram_chats(db, token_override=token, account_id=account_id)
    merged: dict[str, dict] = {str(c.get("chat_id")): c for c in seen_chats if c.get("chat_id")}
    for c in live_res.get("chats", []):
        cid = str(c.get("chat_id"))
        if cid:
            merged[cid] = c

    chats = list(merged.values())
    # If exactly 1 chat discovered and none saved yet, auto-save into vault
    auto_saved = False
    if chats and not configured_chats:
        chosen = chats[0]["chat_id"]
        await vault_service.set_secret(db, "TELEGRAM_CHAT_ID", chosen, actor="auto_detect", account_id=account_id)
        configured_chats = [chosen]
        auto_saved = True

    if not chats and not live_res.get("ok") and not configured_chats:
        return {
            "ok": False,
            "chats": [],
            "configured_chats": configured_chats,
            "error": live_res.get("error")
            or "No Telegram chats seen yet. Open your bot in Telegram and send /start, then try again.",
        }

    return {
        "ok": True,
        "chats": chats,
        "configured_chats": configured_chats,
        "auto_saved": auto_saved,
        "bot": live_res.get("bot"),
    }


@router.post("/telegram/test-message")
async def send_telegram_test_message_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Send an immediate verification ping to the configured Telegram chat ID(s)."""
    from backend.app.services.notifications.service import send_telegram_message

    res = await send_telegram_message(
        db,
        "<b>TikTok Affiliate Autopilot</b>\n✅ Outbound Telegram alerts and schedule reports are working!",
        parse_mode="HTML",
        account_id=account_id,
    )
    if not res.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.get("error") or "Failed to send test Telegram message",
        )
    return {"ok": True, "message": f"Test message delivered to chat(s): {', '.join(res.get('targets', []))}", **res}


@router.post("/buffer/diagnose")
async def diagnose_buffer_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Run deep diagnostic check on Buffer Personal API Key: account, channels, sent posts, insightsRead scope."""
    from backend.app.services.publisher.buffer import BufferClient

    client = await BufferClient.from_db(db, account_id=account_id)
    ch_val = await get_setting(db, "BUFFER_CHANNEL_ID", account_id=account_id)
    ch_id = ch_val.strip() if ch_val else None
    diag = await client.diagnose(channel_id_configured=ch_id)
    return diag


@router.post("/zernio/diagnose")
async def diagnose_zernio_endpoint(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Run diagnostic check on Zernio API Key: connected TikTok accounts and analytics reachability."""
    from backend.app.services.publisher.zernio import ZernioClient

    client = await ZernioClient.from_db(db, account_id=account_id)
    z_acct = await get_setting(db, "ZERNIO_ACCOUNT_ID", account_id=account_id)
    return await client.diagnose(configured_account_id=z_acct.strip() if z_acct else None)

@router.post("/reset-data")
async def reset_catalog_data(
    req: Optional[ResetDataRequest] = Body(default=None),
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Granular, safe account-scoped data reset with dry-run preview & automatic pre-reset snapshot backup.
    Supports scopes: 'posts_renders', 'plans', 'orders', 'analytics', 'notifications', 'withdrawals'.
    When called with an empty body (legacy callers), resets ['posts_renders', 'plans'] only.
    STRICTLY PRESERVES other accounts, SecretVault credentials, Settings, Products, Clips, Tracks, and Users.
    """
    from sqlalchemy import update
    from backend.app.models.models import (
        Notification,
        Order,
        OrderEvent,
        Plan,
        PlanSlot,
        PointEvent,
        Post,
        PostMetricDaily,
        RenderJob,
        SalesDaily,
        Scorecard,
        Withdrawal,
    )

    valid_scopes = {"posts_renders", "plans", "orders", "analytics", "notifications", "withdrawals"}
    requested_scopes = [s.strip().lower() for s in (req.scopes if req and req.scopes else ["posts_renders", "plans"]) if s and s.strip()]
    scopes = [s for s in requested_scopes if s in valid_scopes]
    if not scopes:
        raise HTTPException(status_code=400, detail=f"No valid reset scopes provided. Allowed: {sorted(valid_scopes)}")

    dry_run = bool(req.dry_run) if req else False
    auto_backup_enabled = await is_feature_enabled(db, "feature_auto_backups", account_id=account_id)
    create_backup = bool(req.create_backup) if req is not None else auto_backup_enabled

    async def _count(model):
        return int((await db.execute(select(func.count(model.id)).where(model.account_id == account_id))).scalar() or 0)

    counts: Dict[str, int] = {}
    if "posts_renders" in scopes:
        counts["posts"] = await _count(Post)
        counts["render_jobs"] = await _count(RenderJob)
        counts["post_metrics_daily"] = await _count(PostMetricDaily)
    if "plans" in scopes:
        counts["plans"] = await _count(Plan)
        counts["plan_slots"] = await _count(PlanSlot)
    if "orders" in scopes:
        counts["orders"] = await _count(Order)
        counts["order_events"] = await _count(OrderEvent)
        counts["sales_daily"] = await _count(SalesDaily)
    if "analytics" in scopes:
        counts["scorecards"] = await _count(Scorecard)
        counts["point_events"] = await _count(PointEvent)
        counts.setdefault("post_metrics_daily", await _count(PostMetricDaily))
    if "notifications" in scopes:
        counts["notifications"] = await _count(Notification)
    if "withdrawals" in scopes:
        counts["withdrawals"] = await _count(Withdrawal)

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "account_id": account_id,
            "scopes": scopes,
            "counts": counts,
            "total_records": sum(counts.values()),
        }

    backup_info = None
    if create_backup:
        tz = await get_account_timezone(db, account_id=account_id)
        snap = await create_account_backup(
            db,
            account_id=account_id,
            label=f"Pre-Reset Safety Snapshot ({now_in_tz(tz).strftime('%Y-%m-%d %H:%M')})",
            scope=",".join(scopes),
            created_by=current_user.username,
        )
        backup_info = {"id": snap.id, "label": snap.label, "size_bytes": snap.size_bytes}

    render_paths: List[str] = []
    if "posts_renders" in scopes:
        render_paths = [
            rp for rp in (
                await db.execute(select(RenderJob.output_path).where(RenderJob.account_id == account_id))
            ).scalars().all()
            if rp
        ]

    # Execute deletions in strict FK-safe order
    if "plans" in scopes:
        await db.execute(delete(PlanSlot).where(PlanSlot.account_id == account_id))
        await db.execute(delete(Plan).where(Plan.account_id == account_id))
    elif "posts_renders" in scopes:
        await db.execute(
            update(PlanSlot)
            .where(PlanSlot.account_id == account_id)
            .values(post_id=None, render_id=None, status="approved")
        )

    if "posts_renders" in scopes:
        await db.execute(update(Order).where(Order.account_id == account_id).values(matched_post_id=None))
        await db.execute(delete(PointEvent).where(PointEvent.account_id == account_id))
        await db.execute(delete(PostMetricDaily).where(PostMetricDaily.account_id == account_id))
        await db.execute(delete(RenderJob).where(RenderJob.account_id == account_id))
        await db.execute(delete(Post).where(Post.account_id == account_id))

    if "orders" in scopes:
        await db.execute(delete(OrderEvent).where(OrderEvent.account_id == account_id))
        await db.execute(delete(Order).where(Order.account_id == account_id))
        await db.execute(delete(SalesDaily).where(SalesDaily.account_id == account_id))

    if "analytics" in scopes:
        await db.execute(delete(Scorecard).where(Scorecard.account_id == account_id))
        await db.execute(delete(PointEvent).where(PointEvent.account_id == account_id))
        await db.execute(delete(PostMetricDaily).where(PostMetricDaily.account_id == account_id))

    if "notifications" in scopes:
        await db.execute(delete(Notification).where(Notification.account_id == account_id))

    if "withdrawals" in scopes:
        await db.execute(delete(Withdrawal).where(Withdrawal.account_id == account_id))

    db.add(
        AuditLog(
            account_id=account_id,
            action="CONTENT_DATA_RESET",
            actor=current_user.username,
            details_json=json.dumps({
                "account_id": account_id,
                "scopes": scopes,
                "counts": counts,
                "backup_id": backup_info["id"] if backup_info else None,
            }),
        )
    )
    await db.commit()

    # Remove ONLY physical render files owned by this account's deleted RenderJobs (never touch other accounts)
    cleared_files = 0
    for rp in render_paths:
        try:
            p = Path(rp)
            if p.exists() and p.is_file():
                p.unlink()
                cleared_files += 1
        except Exception:
            pass

    return {
        "ok": True,
        "account_id": account_id,
        "scopes": scopes,
        "deleted_counts": counts,
        "backup": backup_info,
        "cleared_temp_videos": cleared_files,
        "message": f"Selected data ({', '.join(scopes)}) reset safely for active account." + (
            f" Backup snapshot #{backup_info['id']} saved." if backup_info else ""
        ),
    }
