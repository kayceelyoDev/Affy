"""Stage frontend/dist, styles, and fonts into affy/ and build a release wheel."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AFFY_DIR = ROOT / "affy"
STATIC_DIR = AFFY_DIR / "static"
ASSETS_BUNDLE_DIR = AFFY_DIR / "assets_bundle"


def stage_assets() -> None:
    dist_dir = ROOT / "frontend" / "dist"
    if not (dist_dir / "index.html").is_file():
        raise FileNotFoundError(
            f"Built frontend not found at {dist_dir}. Run `npm ci && npm run build` inside frontend/ first."
        )

    if STATIC_DIR.exists():
        shutil.rmtree(STATIC_DIR)
    shutil.copytree(dist_dir, STATIC_DIR)

    if ASSETS_BUNDLE_DIR.exists():
        shutil.rmtree(ASSETS_BUNDLE_DIR)
    ASSETS_BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "styles", ASSETS_BUNDLE_DIR / "styles")
    shutil.copytree(ROOT / "fonts", ASSETS_BUNDLE_DIR / "fonts")
    print(f"Staged frontend dist -> {STATIC_DIR}")
    print(f"Staged styles & fonts -> {ASSETS_BUNDLE_DIR}")


def clean_staged() -> None:
    for path in (STATIC_DIR, ASSETS_BUNDLE_DIR):
        if path.exists():
            shutil.rmtree(path)
            print(f"Cleaned {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Affy cross-platform wheel package.")
    parser.add_argument("--stage-only", action="store_true", help="Only stage UI/assets without running build")
    parser.add_argument("--keep-staged", action="store_true", help="Keep staged files under affy/ after building")
    args = parser.parse_args()

    stage_assets()
    if args.stage_only:
        return 0

    try:
        subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(ROOT / "dist")], check=True, cwd=str(ROOT))
    finally:
        if not args.keep_staged:
            clean_staged()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
