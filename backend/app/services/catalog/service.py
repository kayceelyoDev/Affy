import os
import re
import json
import shutil
import subprocess
import difflib
from pathlib import Path
from typing import Optional, List, Tuple
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from backend.app.models.models import Product, Clip, Alias, ClipTag
from backend.app.services.account_config import account_clips_root
from backend.app.services.storage.base import StorageProvider
from backend.app.services.render.ffmpeg_utils import probe_media, compute_file_hash
from backend.app.services.catalog.media import ensure_thumbnail, resolve_clip_path
from backend.app.core.logging import logger

def normalize_title(title: str) -> str:
    """Normalize product name/alias by lowercasing, stripping emojis, punctuation and hashtags."""
    if not title:
        return ""
    # Remove hashtags and leading/trailing emojis
    clean = re.sub(r"#\S+", "", title)
    clean = re.sub(r"[^\w\s-]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip().lower()
    return clean

def compute_similarity(str1: str, str2: str) -> float:
    """Computes similarity ratio using token sorting and sequence matching."""
    norm1 = normalize_title(str1)
    norm2 = normalize_title(str2)
    if not norm1 or not norm2:
        return 0.0
    if norm1 == norm2:
        return 1.0

    # Direct Levenshtein sequence ratio
    seq_ratio = difflib.SequenceMatcher(None, norm1, norm2).ratio()

    # Token sort ratio (order-independent word matching)
    tokens1 = sorted(norm1.split())
    tokens2 = sorted(norm2.split())
    token_str1 = " ".join(tokens1)
    token_str2 = " ".join(tokens2)
    token_ratio = difflib.SequenceMatcher(None, token_str1, token_str2).ratio()

    # Substring containment bonus
    if norm1 in norm2 or norm2 in norm1:
        return max(seq_ratio, token_ratio, 0.90)

    return max(seq_ratio, token_ratio)

def _canon_product_key(name: str) -> str:
    return re.sub(r"[\s_]+", " ", (name or "").strip()).lower()


def probe_video_file(file_path: str) -> dict:
    """Probe video file with ffprobe/ffmpeg for rotation-aware dimensions, duration, fps, codec, HDR, and audio."""
    meta = probe_media(Path(file_path))
    return {
        "width": meta["width"],
        "height": meta["height"],
        "rotation": meta.get("rotation", 0),
        "duration": meta["duration"],
        "fps": meta["fps"],
        "codec": meta["codec"],
        "is_hdr": meta["is_hdr"],
        "has_audio": meta["has_audio"],
        "is_silent": meta["is_silent"],
    }

class CatalogService:
    @staticmethod
    async def scan_clips_directory(
        db: AsyncSession,
        storage: StorageProvider,
        account_id: int = 1,
    ) -> int:
        """Scan storage clips directory for account_id and auto-register products & clips.
        Supports both 1-level (<clips_root>/<ProductFolder>/<clip_files>) and 2-level (<clips_root>/<Category>/<ProductFolder>/<clip_files>).
        Deduplicates by content SHA-1 hash per product when files are real (> 1 KiB).
        """
        acct_id = int(account_id or 1)
        clips_root = account_clips_root(acct_id)
        logger.info("Scanning catalog clips from storage...", account_id=acct_id, clips_root=clips_root)
        root_entries = await storage.list(clips_root)
        registered_clips = 0
        new_clips: List[Clip] = []

        existing_products = list(
            (await db.execute(select(Product).where(Product.account_id == acct_id))).scalars().all()
        )
        by_folder = {p.folder_path: p for p in existing_products if p.folder_path}
        by_canon = {_canon_product_key(p.name): p for p in existing_products}

        async def _process_product_dir(prod_path: str, prod_name: str, category_name: str = "Drive Folders"):
            nonlocal registered_clips
            display_name = re.sub(r"[\s_]+", " ", prod_name).strip()
            canon_key = _canon_product_key(prod_name)

            product = by_folder.get(prod_path) or by_canon.get(canon_key)
            if not product:
                product = Product(
                    account_id=acct_id,
                    name=display_name,
                    category=category_name,
                    folder_path=prod_path,
                    commission_rate=0.15,
                    margin_rate=0.35,
                    active=True,
                )
                db.add(product)
                await db.flush()
                by_folder[prod_path] = product
                by_canon[canon_key] = product
            else:
                # Only update folder_path if the product's current folder does not exist on disk
                cur_exists = False
                if hasattr(storage, "root") and product.folder_path:
                    cur_exists = (storage.root / product.folder_path).exists()
                if not cur_exists and product.folder_path != prod_path:
                    product.folder_path = prod_path
                    await db.flush()
                by_folder.setdefault(prod_path, product)

            # Build hash index for this product to skip duplicate twins
            prod_clips = list((await db.execute(select(Clip).where(Clip.product_id == product.id))).scalars().all())
            known_hashes = {c.content_hash for c in prod_clips if c.content_hash and (c.size_bytes or 0) > 1024}

            clip_files = await storage.list(prod_path)
            for clip_file in clip_files:
                if clip_file.is_dir or not clip_file.name.lower().endswith((".mp4", ".mov", ".mkv", ".webm")):
                    continue

                clip_stmt = select(Clip).where(Clip.file_path == clip_file.path)
                existing_clip = (await db.execute(clip_stmt)).scalar_one_or_none()
                if existing_clip:
                    continue

                local_path = str(storage.root / clip_file.path) if hasattr(storage, "root") else None
                fhash = None
                if local_path and os.path.exists(local_path):
                    fhash = compute_file_hash(Path(local_path))
                    if clip_file.size_bytes > 1024 and fhash in known_hashes:
                        logger.info("Skipping duplicate clip during scan", file=clip_file.path, product=product.name)
                        continue

                meta = probe_video_file(local_path) if local_path else {
                    "width": 1080, "height": 1920, "rotation": 0, "duration": 5.0, "fps": 30.0,
                    "codec": "h264", "is_hdr": False, "has_audio": True, "is_silent": False,
                }

                new_clip = Clip(
                    account_id=acct_id,
                    product_id=product.id,
                    file_path=clip_file.path,
                    filename=clip_file.name,
                    size_bytes=clip_file.size_bytes,
                    duration_seconds=meta["duration"],
                    width=meta["width"],
                    height=meta["height"],
                    rotation=meta.get("rotation", 0),
                    fps=meta["fps"],
                    codec=meta["codec"],
                    is_hdr=meta["is_hdr"],
                    has_audio=meta["has_audio"],
                    is_silent=meta["is_silent"],
                    content_hash=fhash,
                    status="usable",
                )
                db.add(new_clip)
                if fhash and clip_file.size_bytes > 1024:
                    known_hashes.add(fhash)
                new_clips.append(new_clip)
                registered_clips += 1

        for entry in root_entries:
            if not entry.is_dir:
                continue

            children = await storage.list(entry.path)
            has_videos = any(not c.is_dir and c.name.lower().endswith((".mp4", ".mov", ".mkv", ".webm")) for c in children)
            has_subdirs = any(c.is_dir for c in children)

            if has_videos or not has_subdirs:
                await _process_product_dir(entry.path, entry.name, category_name="Drive Folders")
            else:
                for child in children:
                    if child.is_dir:
                        await _process_product_dir(child.path, child.name, category_name=entry.name)

        await db.commit()
        # Generate thumbnails for newly registered real clips
        thumb_updated = False
        for nc in new_clips:
            await db.refresh(nc)
            if (nc.size_bytes or 0) > 1024:
                thumb = await ensure_thumbnail(nc)
                if thumb:
                    thumb_updated = True
        if thumb_updated:
            await db.commit()

        logger.info("Catalog scan completed", registered_clips=registered_clips)
        return registered_clips

    @staticmethod
    async def find_duplicate_clips(db: AsyncSession, account_id: int = 1) -> list[dict]:
        """Returns groups of duplicate clips sharing (size_bytes, content_hash) for account_id."""
        acct_id = int(account_id or 1)
        clips = list(
            (await db.execute(select(Clip).where(Clip.account_id == acct_id).order_by(Clip.id))).scalars().all()
        )
        groups: dict[tuple[int, str], list[Clip]] = {}
        changed = False
        for c in clips:
            p = resolve_clip_path(c.file_path)
            if not c.content_hash and p.exists():
                c.content_hash = compute_file_hash(p)
                changed = True
            if c.content_hash and (c.size_bytes or 0) > 0:
                key = (int(c.size_bytes or 0), c.content_hash)
                groups.setdefault(key, []).append(c)
        if changed:
            await db.commit()

        result = []
        for (size_b, h), items in groups.items():
            if len(items) < 2:
                continue
            # Prefer space-named folder (or oldest id) as canonical keep
            sorted_items = sorted(items, key=lambda x: ("_" in Path(x.file_path).parent.name and " " not in Path(x.file_path).parent.name, x.id))
            keep = sorted_items[0]
            dups = sorted_items[1:]
            result.append({
                "hash": h,
                "size_bytes": size_b,
                "keep": {"id": keep.id, "file_path": keep.file_path, "product_id": keep.product_id, "filename": keep.filename},
                "duplicates": [
                    {"id": d.id, "file_path": d.file_path, "product_id": d.product_id, "filename": d.filename}
                    for d in dups
                ],
            })
        return result

    @staticmethod
    async def resolve_duplicate_clips(
        db: AsyncSession,
        delete_files: bool = True,
        account_id: int = 1,
    ) -> dict:
        """Removes duplicate Clip DB rows (and duplicate physical files when delete_files=True)."""
        groups = await CatalogService.find_duplicate_clips(db, account_id=account_id)
        removed_rows = 0
        removed_files = 0
        removed_dirs = 0

        for g in groups:
            keep_path = resolve_clip_path(g["keep"]["file_path"])
            for d in g["duplicates"]:
                clip = (await db.execute(select(Clip).where(Clip.id == d["id"]))).scalar_one_or_none()
                if not clip:
                    continue
                dup_path = resolve_clip_path(clip.file_path)
                if delete_files and dup_path.exists() and dup_path != keep_path:
                    dup_dir = dup_path.parent
                    dup_path.unlink(missing_ok=True)
                    removed_files += 1
                    try:
                        if dup_dir.exists() and not any(dup_dir.iterdir()):
                            dup_dir.rmdir()
                            removed_dirs += 1
                    except OSError:
                        pass
                await db.delete(clip)
                removed_rows += 1

        await db.commit()
        return {"groups": len(groups), "removed_rows": removed_rows, "removed_files": removed_files, "removed_dirs": removed_dirs}

    @staticmethod
    async def rename_product(
        db: AsyncSession,
        product_id: int,
        new_name: str,
        storage: StorageProvider,
        account_id: Optional[int] = None,
    ) -> Product:
        """Renames a product in the database and renames its physical directory on disk."""
        stmt = select(Product).where(Product.id == product_id)
        if account_id is not None:
            stmt = stmt.where(Product.account_id == int(account_id))
        product = (await db.execute(stmt)).scalar_one_or_none()
        if not product:
            raise FileNotFoundError(f"Product id {product_id} not found")

        acct_id = int(account_id if account_id is not None else getattr(product, "account_id", 1) or 1)
        old_folder = product.folder_path
        cat = product.category
        sanitized_new_folder = f"{account_clips_root(acct_id)}/{cat}/{new_name.replace(' ', '_')}"

        # 1. Rename on storage
        try:
            await storage.rename(old_folder, sanitized_new_folder)
        except Exception as e:
            logger.error("Failed to rename physical storage folder", old=old_folder, new=sanitized_new_folder, error=str(e))
            raise RuntimeError(f"Storage rename failed: {str(e)}")

        # 2. Update product record
        product.name = new_name
        product.folder_path = sanitized_new_folder

        # 3. Update all children clips paths
        clips_stmt = select(Clip).where(Clip.product_id == product_id)
        clips = (await db.execute(clips_stmt)).scalars().all()
        for c in clips:
            c.file_path = f"{sanitized_new_folder}/{c.filename}"

        await db.commit()
        logger.info("Product renamed successfully", id=product_id, name=new_name, new_folder=sanitized_new_folder)
        return product

    @staticmethod
    async def delete_product(
        db: AsyncSession,
        product_id: int,
        account_id: Optional[int] = None,
    ) -> bool:
        """Deletes a product, strictly enforcing the delete guard if clips exist."""
        stmt = select(Product).where(Product.id == product_id)
        if account_id is not None:
            stmt = stmt.where(Product.account_id == int(account_id))
        product = (await db.execute(stmt)).scalar_one_or_none()
        if not product:
            return False

        # DELETE GUARD CHECK
        clips_count_stmt = select(func.count(Clip.id)).where(Clip.product_id == product_id)
        count = (await db.execute(clips_count_stmt)).scalar() or 0
        if count > 0:
            raise ValueError(
                f"Delete guard triggered: cannot delete product '{product.name}' because it contains {count} active clips. Delete or archive clips first."
            )

        await db.delete(product)
        await db.commit()
        return True

    @staticmethod
    async def resolve_alias(
        db: AsyncSession,
        raw_alias: str,
        auto_link_threshold: float = 0.85,
        account_id: int = 1,
    ) -> Alias:
        """Resolves alias: auto-links if confidence >= threshold, otherwise queues for review."""
        acct_id = int(account_id or 1)
        clean = normalize_title(raw_alias)

        # Check existing alias
        stmt = select(Alias).where(Alias.account_id == acct_id, Alias.raw_alias == raw_alias)
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing:
            return existing

        # Fetch all active products for account
        prod_stmt = select(Product).where(Product.account_id == acct_id)
        products = (await db.execute(prod_stmt)).scalars().all()

        best_score = 0.0
        best_product: Optional[Product] = None

        for p in products:
            score = compute_similarity(raw_alias, p.name)
            if score > best_score:
                best_score = score
                best_product = p

        status = "linked" if best_score >= auto_link_threshold and best_product else "pending_review"
        matched_id = best_product.id if (best_score >= auto_link_threshold and best_product) else None

        alias = Alias(
            account_id=acct_id,
            raw_alias=raw_alias,
            normalized_alias=clean,
            product_id=matched_id,
            confidence=round(best_score, 3),
            status=status,
        )
        db.add(alias)
        await db.commit()

        logger.info(
            "Resolved product alias",
            raw=raw_alias,
            matched=best_product.name if best_product else None,
            score=alias.confidence,
            status=alias.status
        )
        return alias

catalog_service = CatalogService()
