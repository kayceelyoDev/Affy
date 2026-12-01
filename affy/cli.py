import argparse
import asyncio
import os
import shutil
import socket
import sys
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

from affy import __version__

DEFAULT_PORT = 18091
DEFAULT_HOST = "127.0.0.1"


def default_data_dir() -> Path:
    """Return an OS-appropriate persistent user data directory for standalone CLI runs."""
    env_dir = os.environ.get("DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "Affy" / "data").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "Affy" / "data").resolve()
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return (base / "affy" / "data").resolve()


def find_available_port(host: str, preferred_port: int, strict: bool = False) -> int:
    """Return preferred_port if available, or scan forward up to +100 unless strict=True."""
    bind_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    limit = 1 if strict else 100
    for offset in range(limit):
        port = preferred_port + offset
        if port > 65535:
            break
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((bind_host, port))
                return port
            except OSError:
                continue
    if strict:
        raise RuntimeError(f"Port {preferred_port} is already in use on {bind_host}.")
    raise RuntimeError(f"No free localhost port found in range {preferred_port}-{preferred_port + limit - 1}.")


def _prepare_ffmpeg_env() -> None:
    """Ensure ffmpeg/ffprobe binaries are discoverable without requiring manual system setup."""
    if not os.environ.get("FFMPEG_BIN") and not shutil.which("ffmpeg"):
        try:
            import static_ffmpeg

            ffmpeg_exe, ffprobe_exe = static_ffmpeg.run.get_or_fetch_platform_executables_else_raise()
            if ffmpeg_exe and Path(ffmpeg_exe).exists():
                os.environ["FFMPEG_BIN"] = ffmpeg_exe
            if ffprobe_exe and Path(ffprobe_exe).exists() and not os.environ.get("FFPROBE_BIN"):
                os.environ["FFPROBE_BIN"] = ffprobe_exe
            return
        except Exception:
            pass
        try:
            import imageio_ffmpeg

            os.environ["FFMPEG_BIN"] = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass


async def _open_browser_when_ready(url: str, stop_event: asyncio.Event) -> None:
    health_url = f"{url}/health"
    for _ in range(60):
        if stop_event.is_set():
            return
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            await asyncio.sleep(0.5)


async def _run_stack(
    host: str,
    port: int,
    open_browser: bool,
    enable_worker: bool,
    enable_bot: bool,
) -> None:
    import uvicorn

    from backend.app.main import app as fastapi_app
    from bot.main import TelegramBotDaemon
    from worker.main import RenderWorker

    browser_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    local_url = f"http://{browser_host}:{port}"

    print(f"\n  Affiliate Autopilot (Affy v{__version__})")
    print(f"  Local URL : {local_url}")
    print(f"  Data Dir  : {os.environ['DATA_DIR']}")
    if host == "0.0.0.0":
        print("  WARNING   : Listening on 0.0.0.0 (LAN-accessible). Use 127.0.0.1 for local-only mode.")
    print("  Press Ctrl+C to stop.\n")

    config = uvicorn.Config(
        fastapi_app,
        host=host,
        port=port,
        log_level=os.environ.get("LOG_LEVEL", "info").lower(),
        access_log=False,
    )
    server = uvicorn.Server(config)
    stop_event = asyncio.Event()

    worker = RenderWorker() if enable_worker else None
    bot = TelegramBotDaemon() if enable_bot else None

    tasks: list[asyncio.Task] = []
    if worker is not None:
        tasks.append(asyncio.create_task(worker.run_loop(install_signal_handlers=False), name="affy-worker"))
    if bot is not None:
        tasks.append(asyncio.create_task(bot.start(), name="affy-bot"))
    if open_browser:
        tasks.append(asyncio.create_task(_open_browser_when_ready(local_url, stop_event), name="affy-browser"))

    try:
        await server.serve()
    finally:
        stop_event.set()
        if worker is not None:
            worker.request_stop()
        if bot is not None:
            bot.stop()
        for t in tasks:
            if not t.done():
                t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="affy",
        description="Run Affiliate Autopilot locally on its own unique localhost port.",
    )
    parser.add_argument("--version", action="version", version=f"affy {__version__}")
    parser.add_argument("--host", default=os.environ.get("HOST", DEFAULT_HOST), help="Bind host (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", str(DEFAULT_PORT))),
        help=f"Localhost port (default: {DEFAULT_PORT}, auto-increments if busy)",
    )
    parser.add_argument("--strict-port", action="store_true", help="Fail instead of picking next free port if busy")
    parser.add_argument("--data-dir", default=None, help="Override persistent data directory path")
    parser.add_argument("--demo", action="store_true", help="Start with synthetic demo dataset enabled")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the web dashboard automatically")
    parser.add_argument("--no-worker", action="store_true", help="Disable background video render worker")
    parser.add_argument("--no-bot", action="store_true", help="Disable Telegram companion bot daemon")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else default_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)

    port = find_available_port(args.host, args.port, strict=args.strict_port)

    # Set environment variables BEFORE importing backend.* so Settings() picks them up
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["HOST"] = args.host
    os.environ["PORT"] = str(port)
    os.environ.setdefault("ENVIRONMENT", "production")
    if args.demo:
        os.environ["DEMO_MODE"] = "true"

    pkg_static = Path(__file__).resolve().parent / "static"
    if (pkg_static / "index.html").is_file() and not os.environ.get("AFFY_FRONTEND_DIR"):
        os.environ["AFFY_FRONTEND_DIR"] = str(pkg_static)

    _prepare_ffmpeg_env()

    try:
        asyncio.run(
            _run_stack(
                host=args.host,
                port=port,
                open_browser=not args.no_browser,
                enable_worker=not args.no_worker,
                enable_bot=not args.no_bot,
            )
        )
    except KeyboardInterrupt:
        pass
    return 0
