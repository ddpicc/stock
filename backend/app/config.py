"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# Load variables from a local .env file if present (dev convenience).
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional in production
    pass


def _env(name: str, default: str = "") -> str:
    """Read an environment variable with a fallback default."""
    return os.getenv(name, default)


@dataclass
class Settings:
    """Runtime settings, populated from the environment."""

    # PostgreSQL connection string.
    # Example: postgresql+psycopg://stock:stock@localhost:5432/stock
    database_url: str = field(
        default_factory=lambda: _env(
            "DATABASE_URL",
            "postgresql+psycopg://stock:stock@localhost:5432/stock",
        )
    )

    # Token required to trigger the daily scan via HTTP.
    # Leave empty to disable the check (NOT recommended in production).
    scan_token: str = field(default_factory=lambda: _env("SCAN_TOKEN", ""))

    # TickFlow API key (starts with `tk_`). Required to fetch realtime quotes.
    # Falls back to the SDK's own env var TICKFLOW_API_API_KEY when unset.
    tickflow_api_key: str = field(
        default_factory=lambda: _env("TICKFLOW_API_KEY", "")
    )

    # Comma-separated list of allowed CORS origins.
    cors_origins: list[str] = field(
        default_factory=lambda: [
            origin.strip()
            for origin in _env(
                "CORS_ORIGINS",
                "http://localhost:8080,http://localhost:5173",
            ).split(",")
            if origin.strip()
        ]
    )

    # Minimum score (0-100) for a stock to be graded as quality.
    quality_threshold: float = field(
        default_factory=lambda: float(_env("QUALITY_THRESHOLD", "80"))
    )

    # Environment name (dev / prod), affects logging verbosity.
    env: str = field(default_factory=lambda: _env("APP_ENV", "dev"))

    @property
    def is_dev(self) -> bool:
        return self.env == "dev"


settings = Settings()
