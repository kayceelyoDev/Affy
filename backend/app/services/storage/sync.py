import asyncio
from datetime import datetime
from typing import Dict, Optional, Set
from backend.app.services.storage.base import StorageProvider
from backend.app.services.storage.local import LocalStorageProvider
from backend.app.services.storage.cache import lru_cache
from backend.app.services.account_config import account_clips_root, get_setting
from backend.app.core.logging import logger


class StorageSyncService:
    def __init__(self, local_provider: LocalStorageProvider, remote_provider: Optional[StorageProvider] = None):
        self.local = local_provider
        self.remote = remote_provider
        self.last_sync_by_account: Dict[int, datetime] = {}
        self.sync_token: Optional[str] = None
        self._syncing_accounts: Set[int] = set()

    @property
    def last_sync_time(self) -> Optional[datetime]:
        return self.last_sync_by_account.get(1) or (
            max(self.last_sync_by_account.values()) if self.last_sync_by_account else None
        )

    @property
    def is_syncing(self) -> bool:
        return bool(self._syncing_accounts)

    def get_last_sync(self, account_id: int = 1) -> Optional[datetime]:
        return self.last_sync_by_account.get(int(account_id or 1))

    async def _prune_unexpected_folders(
        self,
        session,
        acct_id: int,
        clips_root: str,
        expected_folders: Set[str],
    ) -> list[str]:
        import shutil
        from sqlalchemy import delete, func, select
        from backend.app.models.models import Clip, ClipCaption, ClipTag, Order, PlanSlot, Post, Product, RenderJob

        acct_clips_dir = self.local.root / clips_root
        if not acct_clips_dir.exists() or not acct_clips_dir.is_dir():
            return []

        pruned: list[str] = []
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        for sub in sorted(acct_clips_dir.iterdir()):
            if not sub.is_dir() or sub.name in expected_folders:
                continue
            trash_dest = self.local.trash_dir / f"pruned_acct{acct_id}_{ts}_{sub.name}"
            shutil.move(str(sub), str(trash_dest))
            pruned.append(sub.name)

            expected_folder_path = f"{clips_root}/{sub.name}"
            prods = (
                await session.execute(
                    select(Product).where(
                        Product.account_id == acct_id,
                        Product.folder_path == expected_folder_path,
                    )
                )
            ).scalars().all()
            for prod in prods:
                clip_ids = list(
                    (
                        await session.execute(
                            select(Clip.id).where(Clip.product_id == prod.id, Clip.account_id == acct_id)
                        )
                    ).scalars().all()
                )
                if clip_ids:
                    await session.execute(delete(ClipCaption).where(ClipCaption.clip_id.in_(clip_ids)))
                    await session.execute(delete(ClipTag).where(ClipTag.clip_id.in_(clip_ids)))
                    await session.execute(delete(Clip).where(Clip.id.in_(clip_ids)))

                has_refs = False
                for ref_model in (Order, Post, PlanSlot, RenderJob):
                    cnt = (
                        await session.execute(
                            select(func.count(ref_model.id)).where(
                                ref_model.account_id == acct_id,
                                ref_model.product_id == prod.id,
                            )
                        )
                    ).scalar() or 0
                    if cnt > 0:
                        has_refs = True
                        break
                if has_refs:
                    prod.active = False
                else:
                    await session.delete(prod)

        if pruned:
            await session.commit()
        return pruned

    async def sync_now(self, account_id: int = 1, prune_missing: bool = False) -> dict:
        """Execute a manual or scheduled sync cycle scoped to account_id."""
        acct_id = int(account_id or 1)
        if acct_id in self._syncing_accounts:
            return {
                "ok": False,
                "status": "already_syncing",
                "account_id": acct_id,
                "message": "A Google Drive sync is already running in the background for this account. Please wait a few seconds and refresh.",
            }

        self._syncing_accounts.add(acct_id)
        logger.info("Storage sync cycle initiated", account_id=acct_id)
        synced_count = 0
        error_count = 0
        clips_root = account_clips_root(acct_id)

        try:
            from backend.app.core.database import AsyncSessionLocal
            from backend.app.services.vault import vault_service

            async with AsyncSessionLocal() as session:
                sa_token = await vault_service.get_secret(session, "GOOGLE_DRIVE_SERVICE_ACCOUNT", account_id=acct_id)
                raw_folder_id = await get_setting(session, "GOOGLE_DRIVE_FOLDER_ID", account_id=acct_id, follow_link=False)
                folder_id = None
                if raw_folder_id:
                    import re
                    match = re.search(r'folders/([a-zA-Z0-9_-]+)', raw_folder_id)
                    folder_id = match.group(1) if match else raw_folder_id.strip()

                if sa_token and not folder_id:
                    from backend.app.services.catalog.service import catalog_service

                    await catalog_service.scan_clips_directory(session, self.local, account_id=acct_id)
                    lru_cache.evict_if_needed()
                    now_dt = datetime.utcnow()
                    self.last_sync_by_account[acct_id] = now_dt
                    return {
                        "ok": True,
                        "account_id": acct_id,
                        "status": "local_only",
                        "synced": 0,
                        "message": "Google Drive credential is connected, but no Google Drive Folder ID is configured for this account.",
                    }

                if sa_token and folder_id:
                    import json
                    from backend.app.services.storage.drive_api import list_drive_subfolders_and_clips, download_file_from_drive
                    from backend.app.services.catalog.service import catalog_service

                    try:
                        sa_info = json.loads(sa_token)
                        drive_items = await list_drive_subfolders_and_clips(sa_info, folder_id)
                        sem = asyncio.Semaphore(4)

                        async def _download_one(clip, folder):
                            nonlocal synced_count
                            cname = clip["name"]
                            cid = clip["id"]
                            dest_file = self.local.root / clips_root / folder / cname
                            if not dest_file.exists():
                                dest_file.parent.mkdir(parents=True, exist_ok=True)
                                async with sem:
                                    try:
                                        await download_file_from_drive(sa_info, cid, dest_file)
                                        synced_count += 1
                                    except Exception as dl_err:
                                        logger.warning("Error downloading clip", clip=cname, account_id=acct_id, error=str(dl_err))

                        tasks = []
                        expected_folders: Set[str] = set()
                        for item in drive_items:
                            folder_name = item["folder_name"].strip()
                            if item["folder_id"] == folder_id or folder_name.upper() == "TIKTOK CLIPS":
                                continue
                            expected_folders.add(folder_name)
                            for clip in item.get("clips", []):
                                tasks.append(_download_one(clip, folder_name))

                        if tasks:
                            await asyncio.gather(*tasks, return_exceptions=True)

                        pruned_folders: list[str] = []
                        if prune_missing:
                            pruned_folders = await self._prune_unexpected_folders(
                                session, acct_id, clips_root, expected_folders
                            )

                        await catalog_service.scan_clips_directory(session, self.local, account_id=acct_id)
                        lru_cache.evict_if_needed()
                        now_dt = datetime.utcnow()
                        self.last_sync_by_account[acct_id] = now_dt
                        return {
                            "ok": True,
                            "account_id": acct_id,
                            "status": "drive_synced",
                            "synced": synced_count,
                            "new_clips_synced": synced_count,
                            "pruned_folders": pruned_folders,
                        }
                    except Exception as de:
                        err_msg = str(de).strip() or f"{type(de).__name__} while syncing Google Drive"
                        logger.error("Drive sync error", account_id=acct_id, error=err_msg)
                        return {
                            "ok": False,
                            "account_id": acct_id,
                            "status": "drive_error",
                            "drive_error": err_msg,
                            "message": err_msg,
                            "synced": 0,
                        }

            if not self.remote:
                # No remote provider configured; local scan and cache maintenance only
                from backend.app.core.database import AsyncSessionLocal
                from backend.app.services.catalog.service import catalog_service
                async with AsyncSessionLocal() as session:
                    await catalog_service.scan_clips_directory(session, self.local, account_id=acct_id)
                lru_cache.evict_if_needed()
                now_dt = datetime.utcnow()
                self.last_sync_by_account[acct_id] = now_dt
                return {"ok": True, "account_id": acct_id, "status": "local_only", "synced": 0}

            # Fetch changes from remote
            backoff = 1.0
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    changes, new_token = await self.remote.changes(self.sync_token)
                    self.sync_token = new_token
                    break
                except Exception as e:
                    if "429" in str(e) or "503" in str(e):
                        logger.warning("Storage rate limit encountered, backing off", seconds=backoff, attempt=attempt)
                        await asyncio.sleep(backoff)
                        backoff *= 2
                    else:
                        raise e

            # Reconcile changes
            for ch in changes:
                try:
                    if ch.change_type == "delete":
                        await self.local.delete(ch.path, to_trash=True)
                        synced_count += 1
                    elif ch.change_type == "upsert" and ch.file_info:
                        try:
                            local_stat = await self.local.stat(ch.path)
                            if ch.file_info.modified_at > local_stat.modified_at:
                                temp_dest = str(self.local.root / "cache" / "sync_tmp")
                                downloaded = await self.remote.download(ch.path, temp_dest)
                                await self.local.upload(downloaded, ch.path)
                                synced_count += 1
                        except FileNotFoundError:
                            temp_dest = str(self.local.root / "cache" / "sync_tmp")
                            downloaded = await self.remote.download(ch.path, temp_dest)
                            await self.local.upload(downloaded, ch.path)
                            synced_count += 1
                except Exception as e:
                    logger.error("Error syncing change item", path=ch.path, error=str(e))
                    error_count += 1

            now_dt = datetime.utcnow()
            self.last_sync_by_account[acct_id] = now_dt
            return {
                "ok": True,
                "account_id": acct_id,
                "status": "completed",
                "synced": synced_count,
                "errors": error_count,
                "timestamp": now_dt.isoformat(),
            }
        finally:
            self._syncing_accounts.discard(acct_id)


storage_sync_service = StorageSyncService(local_provider=LocalStorageProvider())
