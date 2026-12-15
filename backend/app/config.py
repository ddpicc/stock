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


def _normalize_database_url(url: str) -> str:
    """Force PostgreSQL URLs onto the psycopg v3 SQLAlchemy dialect."""
    if not url:
        return url
    if url.startswith("postgresql+"):
        return url
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


@dataclass
class Settings:
    """Runtime settings, populated from the environment."""

    # SQLite is the default local database.  PostgreSQL URLs remain supported
    # for deployments that explicitly configure one.
    # Example: sqlite+pysqlite:///./stock.db
    database_url: str = field(
        default_factory=lambda: _normalize_database_url(
            _env(
                "DATABASE_URL",
                "sqlite+pysqlite:///./stock.db",
            )
        )
    )

    # TickFlow API key (starts with `tk_`) for metadata and daily K-lines.
    tickflow_api_key: str = field(
        default_factory=lambda: _env("TICKFLOW_API_KEY", "")
    )

    # Tushare token for main-fund flow history.
    tushare_token: str = field(
        default_factory=lambda: _env(
            "TUSHARE_TOKEN", _env("TUshare_TOKEN", _env("TUSHARE_API_KEY", ""))
        )
    )

    algorithm_version: str = field(
        default_factory=lambda: _env("ALGORITHM_VERSION", "100002-v1")
    )

    algorithm_confirmed: bool = field(
        default_factory=lambda: _env("ALGORITHM_CONFIRMED", "true").lower()
        in {"1", "true", "yes", "on"}
    )

    history_bars: int = field(
        default_factory=lambda: int(_env("HISTORY_BARS", "320"))
    )

    # 实时分钟级 MACD：分钟 K 线回看根数。15min 周期下 240 根 ≈ 10 个交易日。
    realtime_macd_bars: int = field(
        default_factory=lambda: int(_env("REALTIME_MACD_BARS", "240"))
    )

    # 实时 MACD 分钟 K 缓存秒数。普通 tushare 账号 stk_mins 限频 1 次/小时，
    # 缓存需 >= 3600；历史 MACD 序列按此频率刷新，末根柱状图随新浪实时价秒级跳动。
    realtime_macd_cache_seconds: int = field(
        default_factory=lambda: int(_env("REALTIME_MACD_CACHE_SECONDS", "3600"))
    )

    # Token required by the external cron trigger for market scans.
    scan_token: str = field(default_factory=lambda: _env("SCAN_TOKEN", ""))

    # Natural-day lookback for full-market scan input assembly.
    scan_history_days: int = field(
        default_factory=lambda: int(_env("SCAN_HISTORY_DAYS", "180"))
    )

    scan_top_limit: int = field(
        default_factory=lambda: int(_env("SCAN_TOP_LIMIT", "20"))
    )

    # Recommendation performance summaries are expensive to recompute for the
    # full historical scan set; keep a short-lived in-process cache keyed by
    # query parameters and the underlying data version.
    recommendation_cache_seconds: int = field(
        default_factory=lambda: int(_env("RECOMMENDATION_CACHE_SECONDS", "3600"))
    )

    # Tushare occasionally closes a connection during full-market batch scans.
    # Retry only transient request failures before marking an entire run failed.
    tushare_retry_attempts: int = field(
        default_factory=lambda: int(_env("TUSHARE_RETRY_ATTEMPTS", "3"))
    )
    tushare_retry_base_seconds: float = field(
        default_factory=lambda: float(_env("TUSHARE_RETRY_BASE_SECONDS", "1"))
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

    # Environment name (dev / prod), affects logging verbosity.
    env: str = field(default_factory=lambda: _env("APP_ENV", "dev"))

    @property
    def is_dev(self) -> bool:
        return self.env == "dev"


settings = Settings()
