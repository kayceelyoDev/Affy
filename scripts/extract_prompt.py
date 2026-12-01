import json
import os
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
transcript_path = Path(os.environ.get("TRANSCRIPT_PATH", "")) if os.environ.get("TRANSCRIPT_PATH") else None
if len(sys.argv) > 1:
    transcript_path = Path(sys.argv[1])

if not transcript_path or not transcript_path.exists():
    print("Usage: python scripts/extract_prompt.py <path-to-transcript_full.jsonl>")
    sys.exit(1)

prompt_out_path = repo_root / "docs" / "PROMPT.md"

with open(transcript_path, "r", encoding="utf-8") as f:
    first_line = f.readline()
    data = json.loads(first_line)
    content = data.get("content", "")

# Strip any leading <USER_REQUEST> tags if present
if content.startswith("<USER_REQUEST>"):
    content = content[len("<USER_REQUEST>"):].lstrip()
if "</USER_REQUEST>" in content:
    content = content.split("</USER_REQUEST>")[0].rstrip()

with open(prompt_out_path, "w", encoding="utf-8") as f:
    f.write(content)

print(f"Successfully extracted full prompt to {prompt_out_path} ({len(content)} characters)")
