import os
import re
import sys
from pathlib import Path

# High sensitivity regex patterns for credentials and private infrastructure leaks
PATTERNS = [
    (re.compile(r"(?i)(?:api_key|apikey|secret|token|password|auth_token)\s*[:=]\s*['\"][a-zA-Z0-9_\-]{16,}['\"]"), "Generic API Key/Secret"),
    (re.compile(r"[0-9]{8,10}:[a-zA-Z0-9_-]{35}"), "Telegram Bot Token"),
    (re.compile(r"(?i)bearer\s+[a-zA-Z0-9_\-\.]{20,}"), "Bearer Token"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----(?:\\n|\r?\n)[A-Za-z0-9+/=]{32,}"), "Private Key"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{35}"), "Google API Key"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS/R2 Access Key"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,}"), "GitHub Personal Access Token"),
    (re.compile(r"(?i)cloudinary://[0-9]+:[a-zA-Z0-9_\-]+@[a-zA-Z0-9_\-]+"), "Cloudinary URL"),
    (re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b"), "Private LAN IP Leak"),
    (re.compile(r"(?i)(?:[A-Z]:\\Users\\[a-zA-Z0-9._-]+|/home/[a-zA-Z0-9._-]+)"), "Private Local Path Leak"),
]

# Allowlisted files and synthetic test/doc placeholders
ALLOWLIST_FILES = {
    ".gitignore",
    ".gitleaks.toml",
    "scan_secrets.py",
}

SKIP_DIRS = {
    "legacy_private",
    ".git",
    ".agents",
    "tmp",
    "data",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".pytest_cache",
}

ALLOWLIST_PATTERNS = [
    re.compile(r"YOUR_[A-Z0-9_]+_HERE"),
    re.compile(r"mock-[a-zA-Z0-9_-]+"),
    re.compile(r"test-[a-zA-Z0-9_-]+"),
    re.compile(r"67a1234567890abcdef12345"),
    re.compile(r"65b9876543210fedcba54321"),
    re.compile(r"67b00112233445566778899a"),
    re.compile(r"sk-live-super-secret-buffer-token-12345"),
    re.compile(r"sk-1234567890abcdef"),
    re.compile(r"zer_test_key_[a-zA-Z0-9_-]+"),
    re.compile(r"MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQC"),
]


def main() -> int:
    root_dir = Path(__file__).resolve().parent.parent
    findings = 0

    for root, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel_root = Path(root).relative_to(root_dir)
        rel_parts = set(rel_root.parts)
        if rel_parts & SKIP_DIRS:
            continue
        if rel_root.parts[:2] in {("frontend", "dist"), ("affy", "static")}:
            continue

        for file in files:
            if file in ALLOWLIST_FILES:
                continue
            filepath = Path(root) / file
            try:
                content = filepath.read_text(encoding="utf-8", errors="ignore")
                for pattern, desc in PATTERNS:
                    for match in pattern.findall(content):
                        if any(allow.search(match) for allow in ALLOWLIST_PATTERNS):
                            continue
                        print(f"[POTENTIAL SECRET] {desc} in {filepath.relative_to(root_dir)}: {match[:24]}...")
                        findings += 1
            except Exception as e:
                print(f"Error reading {filepath}: {e}")

    if findings == 0:
        print("Secret scan PASSED: 0 secrets found across all tracked files.")
        return 0
    print(f"Secret scan FAILED: {findings} findings.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
