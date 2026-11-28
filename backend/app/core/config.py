"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for CivicFix API and background worker."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CivicFix API"
    environment: str = "development"
    debug: bool = False

    # Database
    database_url: str = "sqlite:///./civicfix_dev.db"

    # Private object storage
    storage_backend: str = "local"
    local_storage_dir: str = "./storage_data"
    object_bucket: str = "civicfix-private-media"
    s3_endpoint_url: str | None = None
    s3_region: str = "ap-south-1"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None

    # Authentication (dev_local or oidc)
    auth_mode: str = "dev_local"
    oidc_issuer: str = "https://auth.example.local/realms/civicfix"
    oidc_audience: str = "civicfix-api"
    oidc_jwks_url: str | None = None
    jwt_secret: str = "dev-only-change-in-production-secret-key"
    media_signing_secret: str = "dev-only-media-signing-secret-key"
    media_url_ttl_seconds: int = 300

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # AI assistance (optional)
    ai_model_path: str | None = None
    ai_confidence_threshold: float = 0.65
    ai_timeout_seconds: float = 2.0

    # Limits & privacy
    max_upload_bytes: int = 8 * 1024 * 1024
    max_image_pixels: int = 20_000_000
    rate_limit_per_minute: int = 120
    rate_limit_enabled: bool = True
    public_map_max_results: int = 200
    heatmap_suppression_threshold: int = 3
    auto_seed_dev: bool = True

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_local_storage_dir(self) -> Path:
        return Path(self.local_storage_dir).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
