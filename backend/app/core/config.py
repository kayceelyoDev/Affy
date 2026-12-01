import os
from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Affiliate Autopilot"
    PROJECT_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "production"
    DEBUG: bool = False
    DEMO_MODE: bool = False

    # Server & Network
    HOST: str = "0.0.0.0"
    PORT: int = 8090
    CORS_ORIGINS: list[str] = [
        "http://localhost:8090",
        "http://127.0.0.1:8090",
        "http://localhost:8091",
        "http://127.0.0.1:8091",
        "http://localhost:18091",
        "http://127.0.0.1:18091",
    ]
    CORS_ORIGINS_EXTRA: str = ""
    ALLOWED_HOSTS: str = ""
    STATIC_UI_DIR: Optional[Path] = None

    # Paths
    BASE_DIR: Path = Path(__file__).resolve().parent.parent.parent.parent
    _BUNDLE_DIR: Path = BASE_DIR / "affy" / "assets_bundle"
    DATA_DIR: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    DB_PATH: Path = DATA_DIR / "autopilot.db"
    VAULT_KEY_PATH: Path = DATA_DIR / ".vault.key"
    SESSION_KEY_PATH: Path = DATA_DIR / ".session.key"
    FONTS_DIR: Path = (BASE_DIR / "fonts") if (BASE_DIR / "fonts").exists() else (_BUNDLE_DIR / "fonts")
    STYLES_BUILTIN_DIR: Path = (BASE_DIR / "styles" / "builtin") if (BASE_DIR / "styles" / "builtin").exists() else (_BUNDLE_DIR / "styles" / "builtin")
    STYLES_DEFAULTS_DIR: Path = (BASE_DIR / "styles" / "defaults") if (BASE_DIR / "styles" / "defaults").exists() else (_BUNDLE_DIR / "styles" / "defaults")
    STYLES_USER_DIR: Path = DATA_DIR / "styles"
    STYLES_ASSETS_DIR: Path = STYLES_USER_DIR / "assets"
    MUSIC_DIR: Path = DATA_DIR / "music"
    PREVIEWS_DIR: Path = DATA_DIR / "previews"
    CACHE_DIR: Path = DATA_DIR / "cache"
    THUMBS_DIR: Path = CACHE_DIR / "thumbs"
    PROXIES_DIR: Path = CACHE_DIR / "proxies"

    # Media defaults
    MUSIC_IMPORT_SAFE_DEFAULT: bool = False

    # Regional defaults
    TIMEZONE: str = "Asia/Manila"
    CURRENCY: str = "PHP"
    LOCALE: str = "en_PH"
    APP_TIMEZONE: str = "Asia/Manila"
    APP_CURRENCY: str = "PHP"
    APP_LOCALE: str = "en_PH"

    # Security
    SESSION_MAX_AGE_SECONDS: int = 86400 * 7  # 7 days
    LOGIN_RATE_LIMIT_PER_MINUTE: int = 5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def effective_cors_origins(self) -> list[str]:
        origins = list(self.CORS_ORIGINS)
        for dynamic in (f"http://localhost:{self.PORT}", f"http://127.0.0.1:{self.PORT}"):
            if dynamic not in origins:
                origins.append(dynamic)
        if self.CORS_ORIGINS_EXTRA:
            for item in self.CORS_ORIGINS_EXTRA.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned and cleaned not in origins:
                    origins.append(cleaned)
        return origins

    @property
    def DATABASE_URL(self) -> str:
        return f"sqlite+aiosqlite:///{self.DB_PATH.as_posix()}"


settings = Settings()

# Ensure data directory exists
settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
