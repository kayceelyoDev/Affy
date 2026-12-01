import json
from typing import Any, Dict, List, Optional
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.models import Account, AccountCredentialLink, AuditLog, SecretVault, Setting
from backend.app.services.vault import scoped_key, unscope_key, vault_service


SERVICE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "buffer": {
        "label": "Buffer Publisher",
        "secrets": ["BUFFER_ACCESS_TOKEN"],
        "settings": ["BUFFER_CHANNEL_ID"],
    },
    "zernio": {
        "label": "Zernio Direct Publisher",
        "secrets": ["ZERNIO_API_KEY"],
        "settings": [
            "ZERNIO_ACCOUNT_ID",
            "ZERNIO_ACCOUNT_NAME",
            "ZERNIO_DISPATCH_MODE",
            "ZERNIO_PRIVACY_LEVEL",
            "ZERNIO_ALLOW_COMMENT",
            "ZERNIO_ALLOW_DUET",
            "ZERNIO_ALLOW_STITCH",
        ],
    },
    "cloudinary": {
        "label": "Cloudinary / MediaHost",
        "secrets": [
            "CLOUDINARY_URL",
            "CLOUDINARY_API_KEY",
            "CLOUDINARY_API_SECRET",
            "CLOUDINARY_CLOUD_NAME",
        ],
        "settings": [
            "CLOUDINARY_CLOUD_NAME",
            "CLOUDINARY_UPLOAD_PRESET",
            "MEDIA_HOST_PROVIDER",
        ],
    },
    "google_drive": {
        "label": "Google Drive Sync",
        "secrets": ["GOOGLE_DRIVE_SERVICE_ACCOUNT"],
        "settings": [],
    },
    "gemini": {
        "label": "Google Gemini AI",
        "secrets": ["GEMINI_API_KEY", "GEMINI_BACKUP_KEYS"],
        "settings": ["ai_vision_model", "GEMINI_MODEL"],
    },
    "telegram": {
        "label": "Telegram Bot & Alerts",
        "secrets": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"],
        "settings": ["TELEGRAM_ALLOWED_CHAT_IDS", "TELEGRAM_ALLOWED_CHATS", "TELEGRAM_CHAT_ID"],
    },
}

SERVICE_ORDER: List[str] = ["buffer", "zernio", "cloudinary", "google_drive", "gemini", "telegram"]

# Settings that are strictly workspace-exclusive and must NEVER be linked or copied across accounts
ACCOUNT_EXCLUSIVE_SETTINGS = {"GOOGLE_DRIVE_FOLDER_ID", "GOOGLE_DRIVE_MUSIC_FOLDER_ID"}

_SERVICE_ALIASES: Dict[str, str] = {
    "buffer": "buffer",
    "zernio": "zernio",
    "late": "zernio",
    "getlate": "zernio",
    "cloudinary": "cloudinary",
    "mediahost": "cloudinary",
    "google_drive": "google_drive",
    "gdrive": "google_drive",
    "drive": "google_drive",
    "gemini": "gemini",
    "ai": "gemini",
    "google_gemini": "gemini",
    "telegram": "telegram",
    "tg": "telegram",
}

_KEY_TO_SERVICE: Dict[str, str] = {}
for _svc, _defn in SERVICE_DEFINITIONS.items():
    for _k in _defn["secrets"] + _defn["settings"]:
        _KEY_TO_SERVICE[_k] = _svc


def normalize_service_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    return _SERVICE_ALIASES.get(name.strip().lower())


def service_for_key(key: Optional[str]) -> Optional[str]:
    if not key:
        return None
    clean = key
    if clean.startswith("acct:"):
        parts = clean.split(":", 2)
        if len(parts) == 3:
            clean = parts[2]
    return _KEY_TO_SERVICE.get(clean)


def account_clips_root(account_id: int = 1) -> str:
    """Return storage-relative root folder for clips belonging to account_id."""
    acct = int(account_id or 1)
    return "clips" if acct == 1 else f"accounts/{acct}/clips"


def account_music_root(account_id: int = 1) -> str:
    """Return storage-relative root folder for music belonging to account_id."""
    acct = int(account_id or 1)
    return "music" if acct == 1 else f"accounts/{acct}/music"


async def resolve_effective_account_id(
    db: AsyncSession,
    account_id: int,
    service: Optional[str],
) -> int:
    """Follow AccountCredentialLink hops safely (with cycle guard) to resolve effective account_id."""
    current = int(account_id or 1)
    canonical = normalize_service_name(service)
    if not canonical:
        return current

    visited = {current}
    for _ in range(3):
        link = (
            await db.execute(
                select(AccountCredentialLink).where(
                    AccountCredentialLink.account_id == current,
                    AccountCredentialLink.service == canonical,
                )
            )
        ).scalar_one_or_none()
        if not link or link.source_account_id in visited:
            break
        visited.add(link.source_account_id)
        current = link.source_account_id
    return current


async def resolve_effective_account_id_for_key(
    db: AsyncSession,
    account_id: int,
    key: str,
) -> int:
    clean = key
    if clean and clean.startswith("acct:"):
        parts = clean.split(":", 2)
        if len(parts) == 3:
            clean = parts[2]
    if clean in ACCOUNT_EXCLUSIVE_SETTINGS:
        return int(account_id or 1)
    svc = service_for_key(key)
    if not svc:
        return int(account_id or 1)
    return await resolve_effective_account_id(db, int(account_id or 1), svc)


async def get_setting(
    db: AsyncSession,
    key: str,
    account_id: int = 1,
    follow_link: bool = True,
) -> Optional[str]:
    eff_id = int(account_id or 1)
    if follow_link and key not in ACCOUNT_EXCLUSIVE_SETTINGS:
        eff_id = await resolve_effective_account_id_for_key(db, eff_id, key)
    s_key = scoped_key(key, eff_id)
    rec = (await db.execute(select(Setting).where(Setting.key == s_key))).scalar_one_or_none()
    if rec:
        return rec.value
    return None


async def set_setting(
    db: AsyncSession,
    key: str,
    value: str,
    account_id: int = 1,
    description: Optional[str] = None,
    actor: str = "admin",
    detach_link: bool = True,
    commit: bool = True,
) -> Setting:
    acct_id = int(account_id or 1)
    if detach_link:
        svc = service_for_key(key)
        if svc:
            await detach_service_link(db, acct_id, svc, keep_copy=True, actor=actor, commit=False)

    s_key = scoped_key(key, acct_id)
    rec = (await db.execute(select(Setting).where(Setting.key == s_key))).scalar_one_or_none()
    if rec:
        rec.value = value
        if description is not None:
            rec.description = description
    else:
        rec = Setting(key=s_key, value=value, is_secret=False, description=description)
        db.add(rec)

    if commit:
        await db.commit()
        await db.refresh(rec)
    else:
        await db.flush()
    return rec


async def detach_service_link(
    db: AsyncSession,
    account_id: int,
    service: str,
    keep_copy: bool = True,
    actor: str = "admin",
    commit: bool = True,
) -> Dict[str, Any]:
    """Detach an AccountCredentialLink for (account_id, service).
    When keep_copy=True, copies effective source secrets/settings to account_id's own scoped keys first
    so sibling fields stay intact and edits never mutate the source account.
    """
    canonical = normalize_service_name(service)
    if not canonical or canonical not in SERVICE_DEFINITIONS:
        return {"detached": False, "service": service}

    acct_id = int(account_id or 1)
    link = (
        await db.execute(
            select(AccountCredentialLink).where(
                AccountCredentialLink.account_id == acct_id,
                AccountCredentialLink.service == canonical,
            )
        )
    ).scalar_one_or_none()
    if not link:
        return {"detached": False, "service": canonical}

    eff_source_id = await resolve_effective_account_id(db, acct_id, canonical)
    copied_secrets = 0
    copied_settings = 0

    if keep_copy and eff_source_id != acct_id:
        defn = SERVICE_DEFINITIONS[canonical]
        for s_key in defn["secrets"]:
            existing_own = await vault_service.get_secret(db, s_key, account_id=acct_id, follow_link=False)
            if existing_own is not None:
                continue
            src_val = await vault_service.get_secret(db, s_key, account_id=eff_source_id, follow_link=False)
            if src_val is not None:
                await vault_service.set_secret(
                    db,
                    s_key,
                    src_val,
                    actor=actor,
                    account_id=acct_id,
                    detach_link=False,
                    commit=False,
                )
                copied_secrets += 1

        for cfg_key in defn["settings"]:
            existing_own_cfg = await get_setting(db, cfg_key, account_id=acct_id, follow_link=False)
            if existing_own_cfg is not None:
                continue
            src_cfg = await get_setting(db, cfg_key, account_id=eff_source_id, follow_link=False)
            if src_cfg is not None:
                await set_setting(
                    db,
                    cfg_key,
                    src_cfg,
                    account_id=acct_id,
                    actor=actor,
                    detach_link=False,
                    commit=False,
                )
                copied_settings += 1

    await db.delete(link)
    db.add(
        AuditLog(
            account_id=acct_id,
            action="CREDENTIAL_LINK_DETACHED",
            actor=actor,
            details_json=json.dumps({
                "service": canonical,
                "previous_source_account_id": eff_source_id,
                "keep_copy": keep_copy,
                "copied_secrets": copied_secrets,
                "copied_settings": copied_settings,
            }),
        )
    )
    if commit:
        await db.commit()
    else:
        await db.flush()

    return {
        "detached": True,
        "service": canonical,
        "previous_source_account_id": eff_source_id,
        "copied_secrets": copied_secrets,
        "copied_settings": copied_settings,
    }


async def clear_service_credentials(
    db: AsyncSession,
    account_id: int,
    service: str,
    actor: str = "admin",
) -> Dict[str, Any]:
    """Remove link and delete account_id's own secrets/settings for one service only."""
    canonical = normalize_service_name(service)
    if not canonical or canonical not in SERVICE_DEFINITIONS:
        raise ValueError(f"Unsupported credential service '{service}'")

    acct_id = int(account_id or 1)
    await db.execute(
        delete(AccountCredentialLink).where(
            AccountCredentialLink.account_id == acct_id,
            AccountCredentialLink.service == canonical,
        )
    )
    defn = SERVICE_DEFINITIONS[canonical]
    for sk in defn["secrets"]:
        await db.execute(delete(SecretVault).where(SecretVault.key == scoped_key(sk, acct_id)))
    for ck in defn["settings"]:
        await db.execute(delete(Setting).where(Setting.key == scoped_key(ck, acct_id)))

    db.add(
        AuditLog(
            account_id=acct_id,
            action="SERVICE_CREDENTIALS_CLEARED",
            actor=actor,
            details_json=json.dumps({"service": canonical, "account_id": acct_id}),
        )
    )
    await db.commit()
    return {"ok": True, "account_id": acct_id, "service": canonical}


async def get_publisher_provider(db: AsyncSession, account_id: int = 1) -> str:
    """Return normalized active publisher provider ('buffer' or 'zernio') for account_id."""
    raw = await get_setting(db, "PUBLISHER_PROVIDER", account_id=int(account_id or 1), follow_link=False)
    clean = (raw or "buffer").strip().lower()
    if clean in ("zernio", "late", "getlate"):
        return "zernio"
    return "buffer"


async def _is_service_configured_effective(db: AsyncSession, account_id: int, service: str) -> bool:
    eff_id = await resolve_effective_account_id(db, account_id, service)
    if service == "buffer":
        return bool(await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=eff_id, follow_link=False))
    if service == "zernio":
        return bool(await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=eff_id, follow_link=False))
    if service == "gemini":
        return bool(
            await vault_service.get_secret(db, "GEMINI_API_KEY", account_id=eff_id, follow_link=False)
            or await vault_service.get_secret(db, "GEMINI_BACKUP_KEYS", account_id=eff_id, follow_link=False)
        )
    if service == "google_drive":
        return bool(
            await vault_service.get_secret(db, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=eff_id, follow_link=False)
        )
    if service == "telegram":
        return bool(await vault_service.get_secret(db, "TELEGRAM_BOT_TOKEN", account_id=eff_id, follow_link=False))
    if service == "cloudinary":
        url = await vault_service.get_secret(db, "CLOUDINARY_URL", account_id=eff_id, follow_link=False)
        key = await vault_service.get_secret(db, "CLOUDINARY_API_KEY", account_id=eff_id, follow_link=False)
        sec = await vault_service.get_secret(db, "CLOUDINARY_API_SECRET", account_id=eff_id, follow_link=False)
        cn = await get_setting(db, "CLOUDINARY_CLOUD_NAME", account_id=eff_id, follow_link=False)
        if not cn:
            cn = await vault_service.get_secret(db, "CLOUDINARY_CLOUD_NAME", account_id=eff_id, follow_link=False)
        preset = await get_setting(db, "CLOUDINARY_UPLOAD_PRESET", account_id=eff_id, follow_link=False)
        return bool(url or (key and sec) or (cn and preset))
    return False


async def merge_credentials(
    db: AsyncSession,
    target_account_id: int,
    source_account_id: int,
    services: List[str],
    mode: str = "copy",
    only_missing: bool = False,
    actor: str = "admin",
) -> Dict[str, Any]:
    """Merge selected service credentials from source_account_id into target_account_id.
    - mode='copy': creates an independent encrypted copy on target_account_id.
    - mode='link': links target_account_id to source_account_id (copy-on-write detaches automatically if edited later).
    """
    target_id = int(target_account_id)
    source_id = int(source_account_id)
    if target_id == source_id:
        raise ValueError("Source and target accounts must be different.")

    target_acc = await db.get(Account, target_id)
    source_acc = await db.get(Account, source_id)
    if not target_acc:
        raise ValueError(f"Target account #{target_id} not found.")
    if not source_acc:
        raise ValueError(f"Source account #{source_id} not found.")

    clean_mode = (mode or "copy").strip().lower()
    if clean_mode not in ("copy", "link"):
        raise ValueError("Merge mode must be 'copy' or 'link'.")

    normalized_services: List[str] = []
    for raw in services or []:
        canon = normalize_service_name(raw)
        if not canon:
            raise ValueError(f"Unknown credential service '{raw}'.")
        if canon not in normalized_services:
            normalized_services.append(canon)

    if not normalized_services:
        raise ValueError("Select at least one service to merge.")

    merged_services: List[str] = []
    skipped_services: List[str] = []

    for svc in normalized_services:
        if only_missing and await _is_service_configured_effective(db, target_id, svc):
            skipped_services.append(svc)
            continue

        defn = SERVICE_DEFINITIONS[svc]
        eff_source_id = await resolve_effective_account_id(db, source_id, svc)
        if eff_source_id == target_id:
            skipped_services.append(svc)
            continue

        if clean_mode == "link":
            if not await _is_service_configured_effective(db, eff_source_id, svc):
                skipped_services.append(svc)
                continue
            existing_link = (
                await db.execute(
                    select(AccountCredentialLink).where(
                        AccountCredentialLink.account_id == target_id,
                        AccountCredentialLink.service == svc,
                    )
                )
            ).scalar_one_or_none()
            if existing_link:
                existing_link.source_account_id = eff_source_id
            else:
                db.add(
                    AccountCredentialLink(
                        account_id=target_id,
                        service=svc,
                        source_account_id=eff_source_id,
                    )
                )
            merged_services.append(svc)
        else:
            # Copy mode: remove any prior link and write independent encrypted copies into target_id
            await db.execute(
                delete(AccountCredentialLink).where(
                    AccountCredentialLink.account_id == target_id,
                    AccountCredentialLink.service == svc,
                )
            )
            copied_any = False
            for s_key in defn["secrets"]:
                val = await vault_service.get_secret(db, s_key, account_id=eff_source_id, follow_link=False)
                if val is not None:
                    await vault_service.set_secret(
                        db,
                        s_key,
                        val,
                        actor=actor,
                        account_id=target_id,
                        detach_link=False,
                        commit=False,
                    )
                    copied_any = True

            for cfg_key in defn["settings"]:
                val = await get_setting(db, cfg_key, account_id=eff_source_id, follow_link=False)
                if val is not None:
                    await set_setting(
                        db,
                        cfg_key,
                        val,
                        account_id=target_id,
                        actor=actor,
                        detach_link=False,
                        commit=False,
                    )
                    copied_any = True

            if copied_any:
                merged_services.append(svc)
            else:
                skipped_services.append(svc)

    db.add(
        AuditLog(
            account_id=target_id,
            action="CREDENTIALS_MERGED",
            actor=actor,
            details_json=json.dumps({
                "target_account_id": target_id,
                "source_account_id": source_id,
                "mode": clean_mode,
                "only_missing": only_missing,
                "merged_services": merged_services,
                "skipped_services": skipped_services,
            }),
        )
    )
    await db.commit()
    return {
        "ok": True,
        "target_account_id": target_id,
        "source_account_id": source_id,
        "mode": clean_mode,
        "merged_services": merged_services,
        "skipped_services": skipped_services,
    }


async def get_account_credentials_status(db: AsyncSession, account_id: int) -> List[Dict[str, Any]]:
    acct_id = int(account_id or 1)
    links = (
        await db.execute(select(AccountCredentialLink).where(AccountCredentialLink.account_id == acct_id))
    ).scalars().all()
    link_by_svc = {l.service: l for l in links}

    accounts_map = {
        a.id: a.name
        for a in (await db.execute(select(Account))).scalars().all()
    }

    items: List[Dict[str, Any]] = []
    for svc in SERVICE_ORDER:
        defn = SERVICE_DEFINITIONS[svc]
        link = link_by_svc.get(svc)
        eff_id = await resolve_effective_account_id(db, acct_id, svc)
        configured = await _is_service_configured_effective(db, acct_id, svc)
        if link:
            ownership = "linked"
        elif configured:
            ownership = "own"
        else:
            ownership = "unconfigured"

        summary = None
        if svc == "buffer":
            ch = await get_setting(db, "BUFFER_CHANNEL_ID", account_id=eff_id, follow_link=False)
            tok = await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=eff_id, follow_link=False)
            summary = f"Channel {ch}" if ch else (vault_service.mask_secret(tok) if tok else None)
        elif svc == "zernio":
            zname = await get_setting(db, "ZERNIO_ACCOUNT_NAME", account_id=eff_id, follow_link=False)
            zid = await get_setting(db, "ZERNIO_ACCOUNT_ID", account_id=eff_id, follow_link=False)
            zkey = await vault_service.get_secret(db, "ZERNIO_API_KEY", account_id=eff_id, follow_link=False)
            summary = f"TikTok: {zname}" if zname else (f"Account {zid}" if zid else (vault_service.mask_secret(zkey) if zkey else None))
        elif svc == "cloudinary":
            cn = await get_setting(db, "CLOUDINARY_CLOUD_NAME", account_id=eff_id, follow_link=False)
            if not cn:
                cn = await vault_service.get_secret(db, "CLOUDINARY_CLOUD_NAME", account_id=eff_id, follow_link=False)
            summary = f"Cloud: {cn}" if cn else None
        elif svc == "google_drive":
            fid = await get_setting(db, "GOOGLE_DRIVE_FOLDER_ID", account_id=acct_id, follow_link=False)
            summary = f"Folder: {fid}" if fid else ("Service Account set (no folder)" if configured else None)
        elif svc == "gemini":
            mdl = await get_setting(db, "ai_vision_model", account_id=eff_id, follow_link=False) or "gemini-3.5-flash-lite"
            summary = f"Model: {mdl}" if configured else None
        elif svc == "telegram":
            cids = await get_setting(db, "TELEGRAM_ALLOWED_CHAT_IDS", account_id=eff_id, follow_link=False)
            summary = f"Chats: {cids}" if cids else ("Bot token set" if configured else None)

        items.append({
            "service": svc,
            "label": defn["label"],
            "configured": configured,
            "ownership": ownership,
            "linked_from_account_id": link.source_account_id if link else None,
            "linked_from_account_name": accounts_map.get(link.source_account_id) if link else None,
            "summary": summary,
        })
    return items


async def list_effective_settings(db: AsyncSession, account_id: int) -> List[Dict[str, Any]]:
    """Return unprefixed effective settings & masked secrets for account_id without leaking other accounts."""
    acct_id = int(account_id or 1)
    all_settings = (await db.execute(select(Setting))).scalars().all()
    all_vault = (await db.execute(select(SecretVault))).scalars().all()
    links = (
        await db.execute(select(AccountCredentialLink).where(AccountCredentialLink.account_id == acct_id))
    ).scalars().all()
    link_by_svc = {l.service: l for l in links}
    accounts_map = {a.id: a.name for a in (await db.execute(select(Account))).scalars().all()}

    settings_by_acct: Dict[int, Dict[str, Setting]] = {}
    for s in all_settings:
        if s.key.startswith("acct:"):
            parts = s.key.split(":", 2)
            if len(parts) == 3 and parts[1].isdigit():
                aid = int(parts[1])
                settings_by_acct.setdefault(aid, {})[parts[2]] = s
        else:
            settings_by_acct.setdefault(1, {})[s.key] = s

    vault_by_acct: Dict[int, Dict[str, SecretVault]] = {}
    for v in all_vault:
        if v.key.startswith("acct:"):
            parts = v.key.split(":", 2)
            if len(parts) == 3 and parts[1].isdigit():
                aid = int(parts[1])
                vault_by_acct.setdefault(aid, {})[parts[2]] = v
        else:
            vault_by_acct.setdefault(1, {})[v.key] = v

    effective_settings: Dict[str, Dict[str, Any]] = {}
    for k, rec in settings_by_acct.get(acct_id, {}).items():
        svc = service_for_key(k)
        effective_settings[k] = {
            "key": k,
            "value": rec.value,
            "is_secret": bool(rec.is_secret),
            "description": rec.description,
            "service": svc,
            "is_linked": False,
            "source_account_id": acct_id,
            "source_account_name": accounts_map.get(acct_id),
        }

    effective_secrets: Dict[str, Dict[str, Any]] = {}
    for k, vrec in vault_by_acct.get(acct_id, {}).items():
        svc = service_for_key(k)
        raw_val = vault_service.decrypt(vrec.ciphertext, vrec.nonce, vrec.tag)
        effective_secrets[k] = {
            "key": k,
            "value": vault_service.mask_secret(raw_val),
            "is_secret": True,
            "description": f"Encrypted Secret ({k})",
            "service": svc,
            "is_linked": False,
            "source_account_id": acct_id,
            "source_account_name": accounts_map.get(acct_id),
        }

    # Overlay linked service keys from effective source account
    for svc, link in link_by_svc.items():
        eff_id = await resolve_effective_account_id(db, acct_id, svc)
        defn = SERVICE_DEFINITIONS.get(svc, {})
        for ck in defn.get("settings", []):
            rec = settings_by_acct.get(eff_id, {}).get(ck)
            if rec:
                effective_settings[ck] = {
                    "key": ck,
                    "value": rec.value,
                    "is_secret": bool(rec.is_secret),
                    "description": rec.description,
                    "service": svc,
                    "is_linked": True,
                    "source_account_id": link.source_account_id,
                    "source_account_name": accounts_map.get(link.source_account_id),
                }
        for sk in defn.get("secrets", []):
            vrec = vault_by_acct.get(eff_id, {}).get(sk)
            if vrec:
                raw_val = vault_service.decrypt(vrec.ciphertext, vrec.nonce, vrec.tag)
                effective_secrets[sk] = {
                    "key": sk,
                    "value": vault_service.mask_secret(raw_val),
                    "is_secret": True,
                    "description": f"Encrypted Secret ({sk})",
                    "service": svc,
                    "is_linked": True,
                    "source_account_id": link.source_account_id,
                    "source_account_name": accounts_map.get(link.source_account_id),
                }

    # Also avoid duplicate keys if a key exists in both settings and secrets (keep separate entries as before)
    return list(effective_settings.values()) + list(effective_secrets.values())
