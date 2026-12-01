import io
import json
import os
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.app.core.config import settings
from backend.app.core.logging import logger
from backend.app.services.render.spec import StyleSpec, validate_style_payload


class StyleNotFound(KeyError):
    pass


STYLE_ALIASES: Dict[str, str] = {
    "tech_pro": "tech_review",
    "tech_cinematic": "cinematic_dark",
    "style_1_classic_hook": "classic_hook",
}


class StyleRepository:
    def __init__(
        self,
        builtin_dir: Optional[Path] = None,
        defaults_dir: Optional[Path] = None,
        user_dir: Optional[Path] = None,
    ):
        self.builtin_dir = builtin_dir or settings.STYLES_BUILTIN_DIR
        self.defaults_dir = defaults_dir or settings.STYLES_DEFAULTS_DIR
        self.user_dir = user_dir or settings.STYLES_USER_DIR
        self._cache: Dict[str, Tuple[float, Path, StyleSpec]] = {}
        self._migrated = False

    def _ensure_dirs_and_migrate(self) -> None:
        self.user_dir.mkdir(parents=True, exist_ok=True)
        (self.user_dir / "assets").mkdir(parents=True, exist_ok=True)
        if self._migrated:
            return
        self._migrated = True
        builtin_ids = self.builtin_ids()
        if self.builtin_dir.exists():
            for p in list(self.builtin_dir.glob("*.style.json")):
                stem_id = p.stem.replace(".style", "").lower()
                if stem_id.startswith("custom_") or "_copy_" in stem_id or (stem_id not in builtin_ids and stem_id not in STYLE_ALIASES):
                    dest = self.user_dir / p.name
                    try:
                        if not dest.exists():
                            dest.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
                        p.unlink()
                        logger.info("migrated_user_style_to_data", style_id=stem_id)
                    except Exception as exc:
                        logger.warning("failed_migrating_user_style", file=str(p), error=str(exc))

    def builtin_ids(self) -> set[str]:
        ids: set[str] = set()
        for d in (self.defaults_dir, self.builtin_dir):
            if d.exists():
                for p in d.glob("*.style.json"):
                    sid = p.stem.replace(".style", "").lower()
                    if sid not in STYLE_ALIASES and not sid.startswith("custom_") and "_copy_" not in sid:
                        ids.add(sid)
        return ids

    def _clean_id(self, style_id: str) -> str:
        s = (style_id or "").lower().replace("template:", "").strip()
        return STYLE_ALIASES.get(s, s)

    def _locate_file(self, clean_id: str) -> Optional[Tuple[Path, bool]]:
        """Returns (path, is_custom) with user override priority over builtin/defaults."""
        self._ensure_dirs_and_migrate()
        user_file = self.user_dir / f"{clean_id}.style.json"
        if user_file.exists():
            return user_file, clean_id not in self.builtin_ids()
        builtin_file = self.builtin_dir / f"{clean_id}.style.json"
        if builtin_file.exists():
            return builtin_file, False
        default_file = self.defaults_dir / f"{clean_id}.style.json"
        if default_file.exists():
            return default_file, False
        return None

    def get(self, style_id: str) -> StyleSpec:
        clean_id = self._clean_id(style_id)
        if not clean_id:
            raise StyleNotFound("Empty style_id")

        found = self._locate_file(clean_id)
        if not found:
            raise StyleNotFound(f"Style '{style_id}' not found")

        path, _ = found
        mtime = path.stat().st_mtime
        cached = self._cache.get(clean_id)
        if cached and cached[0] == mtime and cached[1] == path:
            return cached[2]

        spec = StyleSpec.model_validate_json(path.read_text(encoding="utf-8"))
        self._cache[clean_id] = (mtime, path, spec)
        return spec

    def list_all(self, include_invalid: bool = True) -> List[Dict[str, Any]]:
        self._ensure_dirs_and_migrate()
        b_ids = self.builtin_ids()
        ordered_files: Dict[str, Tuple[Path, bool]] = {}

        # User dir takes priority (allows user overrides of built-in styles while keeping reset capability)
        for d, is_user_dir in ((self.user_dir, True), (self.builtin_dir, False), (self.defaults_dir, False)):
            if not d.exists():
                continue
            for p in sorted(d.glob("*.style.json")):
                sid = p.stem.replace(".style", "").lower()
                if sid in STYLE_ALIASES and not is_user_dir:
                    continue
                if sid not in ordered_files:
                    ordered_files[sid] = (p, sid not in b_ids)

        results: List[Dict[str, Any]] = []
        for sid, (p, is_custom) in sorted(ordered_files.items(), key=lambda kv: (kv[1][1], kv[0])):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                spec = StyleSpec.model_validate(raw)
                actual_id = spec.id.lower()
                results.append({
                    "id": actual_id,
                    "name": spec.name,
                    "description": spec.description,
                    "version": spec.version,
                    "crop_mode": spec.clip_rules.crop_mode,
                    "cut_mode": spec.cut_logic.mode,
                    "transitions_enabled": spec.transitions.enabled,
                    "is_custom": is_custom or (actual_id not in b_ids),
                    "has_override": is_user_dir_override(self.user_dir, actual_id) if actual_id in b_ids else False,
                    "invalid": False,
                    "spec": spec.model_dump(),
                })
            except Exception as exc:
                if include_invalid:
                    results.append({
                        "id": sid,
                        "name": sid,
                        "description": f"Invalid style JSON: {exc}",
                        "crop_mode": "auto",
                        "cut_mode": "beat_synced",
                        "transitions_enabled": False,
                        "is_custom": True,
                        "invalid": True,
                        "error": str(exc),
                        "spec": None,
                    })
        return results

    def save(self, spec: StyleSpec, to_builtin: bool = False) -> Path:
        self._ensure_dirs_and_migrate()
        clean_id = re.sub(r"[^a-zA-Z0-9_-]", "_", spec.id.lower().strip()).strip("_")
        if not clean_id:
            clean_id = f"custom_{os.urandom(3).hex()}"
        spec = spec.model_copy(update={"id": clean_id})

        target_dir = self.builtin_dir if to_builtin else self.user_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        out_file = target_dir / f"{clean_id}.style.json"
        tmp_file = target_dir / f".{clean_id}.{os.urandom(3).hex()}.tmp"
        tmp_file.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        tmp_file.replace(out_file)

        self._cache.pop(clean_id, None)
        return out_file

    def reset_to_default(self, style_id: str) -> StyleSpec:
        clean_id = self._clean_id(style_id)
        default_file = self.defaults_dir / f"{clean_id}.style.json"
        if not default_file.exists():
            raise StyleNotFound(f"No factory default found for style '{style_id}'")

        # Remove user override if present
        user_file = self.user_dir / f"{clean_id}.style.json"
        if user_file.exists():
            user_file.unlink()

        spec = StyleSpec.model_validate_json(default_file.read_text(encoding="utf-8"))
        builtin_file = self.builtin_dir / f"{clean_id}.style.json"
        self.builtin_dir.mkdir(parents=True, exist_ok=True)
        builtin_file.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        self._cache.pop(clean_id, None)
        return spec

    def delete(self, style_id: str) -> bool:
        clean_id = self._clean_id(style_id)
        if clean_id in self.builtin_ids():
            raise ValueError("Built-in styles cannot be deleted. Use reset instead.")
        removed = False
        for d in (self.user_dir, self.builtin_dir):
            cand = d / f"{clean_id}.style.json"
            if cand.exists():
                cand.unlink()
                removed = True
        self._cache.pop(clean_id, None)
        return removed

    def import_payload(
        self,
        raw_items: List[Dict[str, Any]],
        conflict_policy: str = "rename",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Validates and imports one or more raw style dicts.
        conflict_policy: 'rename' | 'overwrite' | 'skip'
        """
        self._ensure_dirs_and_migrate()
        existing_ids = {s["id"] for s in self.list_all(include_invalid=False)}
        builtin = self.builtin_ids()

        imported: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        reports: List[Dict[str, Any]] = []
        all_ok = True

        for idx, raw in enumerate(raw_items):
            item = dict(raw.get("spec", raw)) if isinstance(raw, dict) else {}
            if not item.get("name"):
                item["name"] = f"Imported Style {idx + 1}"
            raw_id = item.get("id") or re.sub(r"[^a-zA-Z0-9_]", "_", item["name"].lower().strip())
            clean_id = re.sub(r"[^a-zA-Z0-9_-]", "_", str(raw_id).lower().strip()).strip("_") or f"imported_{os.urandom(2).hex()}"

            if clean_id in builtin:
                if conflict_policy == "skip":
                    skipped.append({"id": clean_id, "reason": "Conflicts with built-in style"})
                    continue
                elif conflict_policy == "rename":
                    clean_id = f"custom_{clean_id}_{os.urandom(2).hex()}"
                # overwrite for builtin writes a user override to data/styles/
            elif clean_id in existing_ids:
                if conflict_policy == "skip":
                    skipped.append({"id": clean_id, "reason": "Style ID already exists"})
                    continue
                elif conflict_policy == "rename":
                    clean_id = f"{clean_id}_{os.urandom(2).hex()}"

            item["id"] = clean_id
            report = validate_style_payload(item)
            reports.append({"index": idx, "id": clean_id, "name": item.get("name"), **report})

            if not report["ok"]:
                all_ok = False
                continue

            spec = StyleSpec.model_validate(report["normalized_spec"])
            if not dry_run:
                self.save(spec, to_builtin=False)
                existing_ids.add(clean_id)
            imported.append({
                "id": spec.id,
                "name": spec.name,
                "description": spec.description,
                "crop_mode": spec.clip_rules.crop_mode,
                "cut_mode": spec.cut_logic.mode,
                "transitions_enabled": spec.transitions.enabled,
                "is_custom": spec.id not in builtin,
                "spec": spec.model_dump(),
            })

        return {
            "ok": all_ok and (len(imported) > 0 or dry_run or len(skipped) > 0),
            "dry_run": dry_run,
            "imported_count": len(imported),
            "skipped_count": len(skipped),
            "imported": imported,
            "skipped": skipped,
            "reports": reports,
        }

    def import_zip_bytes(
        self,
        zip_bytes: bytes,
        conflict_policy: str = "rename",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        self._ensure_dirs_and_migrate()
        raw_styles: List[Dict[str, Any]] = []
        assets_saved: List[str] = []

        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for info in zf.infolist():
                if info.is_dir() or info.file_size > 25 * 1024 * 1024:
                    continue
                name = info.filename.replace("\\", "/")
                if ".." in Path(name).parts or name.startswith("/"):
                    continue
                lower = name.lower()
                if lower.endswith(".json"):
                    try:
                        parsed = json.loads(zf.read(info).decode("utf-8-sig"))
                        if isinstance(parsed, list):
                            raw_styles.extend([x for x in parsed if isinstance(x, dict)])
                        elif isinstance(parsed, dict):
                            if "styles" in parsed and isinstance(parsed["styles"], list):
                                raw_styles.extend([x for x in parsed["styles"] if isinstance(x, dict)])
                            else:
                                raw_styles.append(parsed)
                    except Exception:
                        pass
                elif lower.endswith((".ttf", ".otf")):
                    if not dry_run:
                        fonts_dir = self.user_dir / "assets" / "fonts"
                        fonts_dir.mkdir(parents=True, exist_ok=True)
                        dest = fonts_dir / Path(name).name
                        dest.write_bytes(zf.read(info))
                        assets_saved.append(f"fonts/{dest.name}")
                elif lower.endswith((".png", ".jpg", ".jpeg", ".webp")):
                    if not dry_run:
                        img_dir = self.user_dir / "assets"
                        img_dir.mkdir(parents=True, exist_ok=True)
                        dest = img_dir / Path(name).name
                        dest.write_bytes(zf.read(info))
                        assets_saved.append(dest.name)

        res = self.import_payload(raw_styles, conflict_policy=conflict_policy, dry_run=dry_run)
        res["assets_saved"] = assets_saved
        return res


def is_user_dir_override(user_dir: Path, style_id: str) -> bool:
    return (user_dir / f"{style_id}.style.json").exists()


style_repo = StyleRepository()
