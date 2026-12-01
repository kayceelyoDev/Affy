import json
import os
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
wf_path = Path(
    sys.argv[1]
    if len(sys.argv) > 1
    else os.environ.get(
        "LEGACY_WORKFLOW_PATH",
        str(repo_root / "legacy_private" / "workflows" / "workflow_4_google_drive_to_gemini_to_buffer_tiktok_poster.json"),
    )
)

if not wf_path.exists():
    print(f"Workflow file not found: {wf_path}")
    sys.exit(1)

with open(wf_path, "r", encoding="utf-8") as f:
    w = json.load(f)

for node in w.get("nodes", []):
    if "buffer" in node.get("name", "").lower() or "buffer" in node.get("type", "").lower():
        print("=== NODE:", node.get("name"), "===")
        print(json.dumps(node.get("parameters", {}), indent=2))
