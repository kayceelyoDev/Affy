# Affiliate Autopilot (Affy)

**Affiliate Autopilot (Affy)** is a local-first, open-source, all-in-one automation platform for TikTok creators and affiliates. It runs privately on your own device on a dedicated localhost port (`http://127.0.0.1:18091`) with a React web dashboard, native FFmpeg video rendering engine, daily planner, and optional Telegram companion bot.

---

## Quickstart (Paste One Command)

### Option A: Without Docker *(Windows, macOS, Linux — Recommended)*

Paste one command in your terminal. It automatically installs [`uv`](https://docs.astral.sh/uv/), Python 3.12, the prebuilt web UI, and bundled FFmpeg into an isolated environment, then opens `http://127.0.0.1:18091` (automatically picking the next free port if busy).

**Windows (PowerShell):**
```powershell
irm https://raw.githubusercontent.com/kayceelyoDev/Affy/main/install.ps1 | iex
```

**macOS / Linux:**
```bash
curl -fsSL https://raw.githubusercontent.com/kayceelyoDev/Affy/main/install.sh | sh
```

Want to try it immediately with synthetic sample products, clips, and orders?
- **Windows:** `irm https://raw.githubusercontent.com/kayceelyoDev/Affy/main/install.ps1 | iex` then run `affy --demo`
- **macOS / Linux:** `curl -fsSL https://raw.githubusercontent.com/kayceelyoDev/Affy/main/install.sh | sh -s -- --demo`

After installation, start Affy anytime with:
```bash
affy
```

Useful flags:
- `affy --port 18091` — choose a preferred localhost port (auto-increments if busy)
- `affy --demo` — seed synthetic demo data for exploration
- `affy --data-dir /path/to/data` — override where your local database, clips, and vault live
- `affy --no-browser` — start without auto-opening your browser

---

### Option B: With Docker *(Single Command, Any OS)*

```bash
docker run -d --name affy -p 127.0.0.1:18091:8091 -v affy_data:/app/data ghcr.io/kayceelyodev/affy:latest
```

Then open **`http://127.0.0.1:18091`**.

Or with Docker Compose:
```bash
curl -fsSLO https://raw.githubusercontent.com/kayceelyoDev/Affy/main/compose.release.yaml
docker compose -f compose.release.yaml up -d
```

*(Note: You can also pass `--docker` / `-Docker` to the installer scripts to set up the Docker container with automatic port conflict detection.)*

---

### Option C: Run From Source (Developers)

```bash
git clone https://github.com/kayceelyoDev/Affy.git
cd Affy
cp .env.example .env
docker compose up -d
```

Verify services are healthy with `docker compose ps`.

---

## Architecture Overview

```mermaid
flowchart TD
    subgraph UI ["User & External Control"]
        WebPWA["React 18 PWA Web Dashboard<br/>(Monochrome Notion/Apple B&W UI)"]
        TeleBot["Telegram Bot Daemon<br/>(Long Polling, Allowlist Protected)"]
    end

    subgraph Core ["FastAPI Application Core"]
        API["FastAPI REST, Static UI & SSE Stream"]
        Vault["AES-256-GCM Encrypted Vault"]
        Planner["Daily Planner Service<br/>(7x6 Strategy Quota Matrix)"]
        Scheduler["APScheduler Background Jobs"]
        AIGateway["AI Gateway (Gemini & Fallback)"]
    end

    subgraph Processing ["Worker & Video Engine"]
        Worker["Worker Daemon (Polling Render Jobs)"]
        FFmpegEngine["FFmpeg Engine (Text & Motion Styles)"]
        BeatDetector["Librosa Beat Detection & Bar Cuts"]
        Normalizer["EBU R128 Loudness Normalizer (-14 LUFS)"]
    end

    subgraph Storage ["Local Storage & Database"]
        DB[(SQLite WAL Database)]
        DiskStore["Local Disk / Optional Google Drive<br/>(<data_dir>/clips/<Product_Name>/)"]
    end

    subgraph ThirdParty ["Optional Third-Party Integrations"]
        BufferAPI["Buffer / Zernio Publishers"]
        GeminiAPI["Google Gemini AI"]
        CloudinaryAPI["Cloudinary / R2 MediaHost"]
    end

    WebPWA -->|HTTP / SSE| API
    TeleBot -->|Async Updates| Core
    API --> Vault
    API --> DB
    Scheduler --> Planner
    Planner --> DB
    Worker --> DB
    Worker --> FFmpegEngine
    FFmpegEngine --> BeatDetector
    FFmpegEngine --> Normalizer
    FFmpegEngine --> DiskStore
    AIGateway --> GeminiAPI
    API --> BufferAPI
    API --> CloudinaryAPI
```

---

## Key Features

- **AI Creative Pipeline:** FFmpeg video render engine with glitch defenses, 10 commercial-safe SIL OFL fonts, animated hook/CTA/pill overlays, beat-synchronized cuts (`librosa`), and caption generation with banned claims filtering.
- **16 Built-in TikTok Affiliate Video Styles (StyleSpec v2):**
  - Core & General: `classic_hook`, `clean_showcase`, `promo_pop`, `punchy_zoom`, `smooth_flow`, `flash_sale`
  - Niche & Storytelling: `minimalist_aesthetic`, `tech_review`, `cinematic_dark`, `dynamic_split`, `budol_find`, `unboxing_pov`, `before_after`, `street_hype`, `kitchen_home_cozy`, `beauty_glow`
- **Style Studio v2 & Music Library:** Custom `.style.json` / `.zip` bundle import with strict schema & security validation, true 1080x1920 WYSIWYG canvas synced with the FFmpeg compiler, live draft/full video preview, and automatic on-disk music scanning with Librosa BPM/beat detection and -14 LUFS loudness normalization.
- **Clip Library & Media Proxies:** Real FFmpeg frame thumbnails, HEVC/HDR browser-playable 540p H.264 proxies, SHA-1 exact duplicate detection & 1-click cleanup, and persistent per-clip AI caption notes.
- **The Daily Brain (Planner):** Autonomous strategy quota planner with 6 daily slots, strict 1 post/product/day limit, clip readiness checks, and user slot lock protection.
- **Buffer & Zernio Publishers:** Direct publishing supporting Queue and Exact-time scheduling with media hosting and quota guards.
- **Data Upload & Review Queue:** Deterministic spreadsheet parser (0 AI calls) and batched image vision OCR for order screenshots with SHA-256 deduplication.
- **Telegram Companion Bot:** Long-polling daemon (no public ports needed) with strict allowlist authorization, media intake, daily slot summaries, and inline button approvals.
- **Synthetic Demo Mode:** Instant exploration (`affy --demo` or `DEMO_MODE=true`) pre-populated with synthetic products, clips, orders, and daily plans without requiring third-party credentials.

---

## First-Run Setup & Credentials

1. Open `http://127.0.0.1:18091/settings` in your browser.
2. Configure your optional API keys (Buffer/Zernio, Gemini, Telegram Bot Token, Cloudinary/R2, or Google Drive) directly in the encrypted vault and click **Test connection**.
3. If running in Demo Mode (`affy --demo`), you can log in with `demo_admin` / `demo1234`.

---

## Telegram Bot Commands

| Command | Description |
|---|---|
| `/today` | Displays daily slots with product names, hook styles, and posting times. |
| `/status` | Shows system health, quota meters, and last run timestamps. |
| `/sales` | Displays cashflow pulse: total GMV, estimated commissions, and settled payout. |
| `/plan` | Shows today's plan with interactive inline buttons (`[Approve Plan]`, `[Regenerate]`). |
| `/pause` | Pauses automated publishing (enables dry-run safety lock). |
| `/resume` | Resumes automated publishing pipeline. |
| `/unmatched` | Lists raw product titles in the review queue for one-tap linking. |
| `/music <link>` | Triggers background audio download, beat detection, and normalization. |
| `<Photos / CSVs>` | Drop photos or spreadsheets directly into chat to trigger ingestion. |
| `<Free text>` | Ask natural-language questions about your store performance. |

---

## Localhost Security & Privacy

- **Loopback-Only by Default:** Native `affy` binds strictly to `127.0.0.1` (and Docker release examples map `127.0.0.1:18091:8091`), keeping the app isolated to your own device.
- **Browser Tab & DNS-Rebinding Protection:** Every mutating API call enforces `Origin`/`Referer` verification, double-submit CSRF tokens, `Host` header validation in local-only mode, and strict security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`).
- **Encrypted at Rest:** Secrets are encrypted using AES-256-GCM via `.vault.key` (`0600` permissions).
- **Safe Storage Boundaries:** Storage APIs strictly isolate user media and reject access to internal `.vault.key`, `.session.key`, SQLite databases, and backups.
- **Log Redaction:** Tokens, bearer headers, and API keys are automatically redacted from structured logs.
- **Argon2id Authentication:** Session credentials are hashed with Argon2id and signed with HMAC cookies.
- **Audit Checklist:** Detailed in [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) and [SECURITY.md](SECURITY.md).

---

## License & Contributing

This project is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0-or-later)**. See [LICENSE](LICENSE) for details. Third-party dependency notices are documented in [docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md).

Contributions are welcome via Fork & Pull Request — see [CONTRIBUTING.md](CONTRIBUTING.md). Maintainers publishing releases can follow [docs/GITHUB_RELEASE_GUIDE.md](docs/GITHUB_RELEASE_GUIDE.md).
