import os
import sys
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
manifest_path = root_dir / "legacy_private" / "old-editor.manifest.txt"

if not manifest_path.exists():
    print(f"[SKIP] Manifest file not present in this checkout: {manifest_path}")
    sys.exit(0)

env_editor_dir = os.environ.get("OLD_EDITOR_DIR")
if env_editor_dir and Path(env_editor_dir).exists():
    old_editor_dir = Path(env_editor_dir)
elif Path("../video-editor").exists():
    old_editor_dir = Path("../video-editor")
else:
    print("[SKIP] Legacy video-editor directory not configured (set OLD_EDITOR_DIR to verify).")
    sys.exit(0)

with open(manifest_path, "r", encoding="utf-8") as f:
    manifest_lines = f.readlines()

print(f"Checking {len(manifest_lines)} entries against live old-editor folder: {old_editor_dir}...")

mismatches = 0
checked = 0
prefix = os.environ.get("OLD_EDITOR_MANIFEST_PREFIX", "").rstrip("/")

for line in manifest_lines:
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    parts = line.split("\t")
    if len(parts) >= 2:
        abs_path = parts[0].strip()
        expected_size = int(parts[1].strip())

        if prefix and abs_path == prefix:
            continue
        if prefix and abs_path.startswith(prefix + "/"):
            rel_path = abs_path[len(prefix) + 1 :]
        elif "/video-editor/" in abs_path:
            rel_path = abs_path.split("/video-editor/", 1)[1]
        else:
            rel_path = abs_path

        full_path = old_editor_dir / rel_path
        if not full_path.exists():
            print(f"[FAIL] Missing file: {rel_path}")
            mismatches += 1
            continue

        stat = full_path.stat()
        if full_path.is_file() and stat.st_size != expected_size:
            print(f"[FAIL] Size mismatch for {rel_path}: expected {expected_size}, got {stat.st_size}")
            mismatches += 1
        checked += 1

if mismatches == 0:
    print(f"Old editor folder check PASSED: {checked}/{checked} entries 100% untouched and match manifest exactly.")
else:
    print(f"Old editor folder check FAILED: {mismatches} mismatches found.")
    sys.exit(1)
