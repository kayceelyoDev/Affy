import os
import shutil
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Tuple
from backend.app.services.storage.base import StorageProvider, FileInfo, ChangeInfo
from backend.app.core.config import settings

_SENSITIVE_FILENAMES = {
    ".vault.key",
    ".session.key",
    ".editor.key",
    ".env",
    ".env.seed",
}
_SENSITIVE_SUFFIXES = (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".key", ".pem")
_SENSITIVE_TOP_DIRS = {"backups"}


def is_sensitive_internal_path(rel_path: Path) -> bool:
    """Return True if rel_path targets internal secrets, keys, databases, or backups."""
    parts = [p for p in rel_path.parts if p not in ("", ".")]
    if not parts:
        return False
    if any(p.startswith(".") for p in parts):
        return True
    if parts[0].lower() in _SENSITIVE_TOP_DIRS:
        return True
    name_lower = parts[-1].lower()
    if name_lower in _SENSITIVE_FILENAMES or name_lower.endswith(_SENSITIVE_SUFFIXES):
        return True
    return False


class LocalStorageProvider(StorageProvider):
    def __init__(self, root_dir: Optional[Path] = None):
        self.root = (root_dir or settings.DATA_DIR).resolve()
        self.trash_dir = self.root / "trash"
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        self.change_journal: list[ChangeInfo] = []
        # Standard folder tree
        (self.root / "clips").mkdir(parents=True, exist_ok=True)
        (self.root / "renders").mkdir(parents=True, exist_ok=True)
        (self.root / "archive").mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, rel_path: str, allow_internal: bool = False) -> Path:
        """Resolve path and ensure no directory traversal or access to sensitive internal files."""
        clean = (rel_path or "").replace("\\", "/").lstrip("/")
        if "\x00" in clean:
            raise ValueError("Invalid null byte in path")
        full_path = (self.root / clean).resolve()
        if not full_path.is_relative_to(self.root):
            raise ValueError(f"Path traversal detected: {rel_path}")
        if not allow_internal and full_path != self.root:
            rel = full_path.relative_to(self.root)
            if is_sensitive_internal_path(rel):
                raise ValueError(f"Access to internal system path forbidden: {rel_path}")
        return full_path

    async def list(self, path: str = "") -> list[FileInfo]:
        target = self._resolve_safe(path)
        if not target.exists() or not target.is_dir():
            return []

        results: list[FileInfo] = []
        for entry in os.scandir(target):
            rel_path = Path(entry.path).resolve().relative_to(self.root)
            if is_sensitive_internal_path(rel_path):
                continue
            st = entry.stat()
            results.append(FileInfo(
                path=rel_path.as_posix(),
                name=entry.name,
                size_bytes=st.st_size if entry.is_file() else 0,
                modified_at=datetime.fromtimestamp(st.st_mtime, timezone.utc),
                is_dir=entry.is_dir(),
            ))
        return results

    async def stat(self, path: str) -> FileInfo:
        target = self._resolve_safe(path)
        if not target.exists():
            raise FileNotFoundError(f"File not found: {path}")
        st = target.stat()
        return FileInfo(
            path=Path(target).relative_to(self.root).as_posix(),
            name=target.name,
            size_bytes=st.st_size if target.is_file() else 0,
            modified_at=datetime.fromtimestamp(st.st_mtime, timezone.utc),
            is_dir=target.is_dir(),
        )

    async def download(self, remote_path: str, local_dest: str) -> str:
        src = self._resolve_safe(remote_path)
        if not src.exists():
            raise FileNotFoundError(f"Source file not found: {remote_path}")
        dest = Path(local_dest).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src != dest:
            shutil.copy2(src, dest)
        return str(dest)

    async def upload(self, local_src: str, remote_path: str) -> FileInfo:
        src = Path(local_src).resolve()
        if not src.exists():
            raise FileNotFoundError(f"Local source not found: {local_src}")
        dest = self._resolve_safe(remote_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        info = await self.stat(remote_path)
        self.change_journal.append(ChangeInfo(
            path=remote_path,
            change_type="upsert",
            file_info=info,
            timestamp=info.modified_at,
        ))
        return info

    async def rename(self, old_path: str, new_path: str) -> FileInfo:
        src = self._resolve_safe(old_path)
        dest = self._resolve_safe(new_path)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {old_path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dest)
        return await self.stat(new_path)

    async def move(self, src_path: str, dest_dir: str) -> FileInfo:
        src = self._resolve_safe(src_path)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {src_path}")
        target_dir = self._resolve_safe(dest_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / src.name
        shutil.move(str(src), str(dest))
        return await self.stat(dest.relative_to(self.root).as_posix())

    async def delete(self, path: str, to_trash: bool = True) -> bool:
        target = self._resolve_safe(path)
        if not target.exists():
            return False
        if not to_trash:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        else:
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            trash_dest = self.trash_dir / f"{ts}_{target.name}"
            shutil.move(str(target), str(trash_dest))
        return True

    async def changes(self, since_token: Optional[str] = None) -> Tuple[List[ChangeInfo], str]:
        idx = int(since_token) if since_token and since_token.isdigit() else 0
        return self.change_journal[idx:], str(len(self.change_journal))

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
