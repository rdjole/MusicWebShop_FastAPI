"""Application settings, read from environment variables and an optional ``.env`` file."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration. Every field can be overridden through ``.env``."""

    app_name: str = "MusicWebShop_FastAPI"
    environment: str = "development"

    database_url: str = "sqlite:///./data/musicwebshop.db"

    jwt_secret: str = ""
    jwt_expire_minutes: int = 30

    cors_origins: str = "http://localhost:4200,https://localhost:4200"

    host: str = "127.0.0.1"
    port: int = 7025
    ssl_certfile: str = ""
    ssl_keyfile: str = ""

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("environment")
    @classmethod
    def _normalise_environment(cls, value: str) -> str:
        """``Development``, ``DEVELOPMENT`` and ``development`` are treated the same."""
        return value.strip().lower()

    # ------------------------------------------------------------------ derived values

    @property
    def is_development(self) -> bool:
        return self.environment == "development"

    @property
    def https_enabled(self) -> bool:
        """HTTPS is used only when both a certificate and a private key are configured."""
        return bool(self.ssl_certfile and self.ssl_keyfile)

    @property
    def base_url(self) -> str:
        scheme = "https" if self.https_enabled else "http"
        return f"{scheme}://{self.host}:{self.port}"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    # ------------------------------------------------------------------ validation

    def validate_jwt_secret(self) -> None:
        """Refuse to run with a missing, short or placeholder signing secret."""
        secret = self.jwt_secret or ""
        if len(secret) < 32 or secret.startswith("REPLACE_WITH"):
            raise RuntimeError(
                "JWT_SECRET must be set in .env to a random value of at least 32 characters "
                "(the placeholder from .env.example is not accepted)"
            )

    def validate_tls(self) -> None:
        """Check that the TLS settings are complete and point to existing files."""
        if bool(self.ssl_certfile) != bool(self.ssl_keyfile):
            raise RuntimeError("Set both SSL_CERTFILE and SSL_KEYFILE, or leave both empty.")
        for label, path in (("SSL_CERTFILE", self.ssl_certfile), ("SSL_KEYFILE", self.ssl_keyfile)):
            if path and not Path(path).is_file():
                raise RuntimeError(f"{label} does not point to an existing file: {path}")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
