"""Backend configuration read from the environment (design 3.3, Req 18.5-18.8, 24).

There is exactly one name for the worker pool size (MAX_CONCURRENT_JOBS); no alias is defined.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import (
    Field,
    PositiveInt,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

PositiveFloat = Annotated[float, Field(gt=0, allow_inf_nan=False)]
UnitFloat = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]

_SECRET_FIELDS = frozenset({"API_AUTH_TOKEN"})
_REQUIRED_FIELDS = (
    "DATABASE_URL",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "EMBEDDING_MODEL",
    "CORS_ALLOWED_ORIGINS",
)


class Settings(BaseSettings):
    # env_file is read from the working directory; tests pass ``_env_file=None`` to stay hermetic.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- required (no default; startup fails naming the variable) ---
    DATABASE_URL: str
    OLLAMA_BASE_URL: str
    OLLAMA_MODEL: str  # documented recommended value: qwen3:4b-instruct
    EMBEDDING_MODEL: str
    CORS_ALLOWED_ORIGINS: str

    # --- storage ---
    DATA_DIR: Path = Path("./data")
    QDRANT_URL: str | None = None
    QDRANT_LOCAL_PATH: Path | None = None
    QDRANT_COLLECTION: str = "documind_chunks"

    # --- decided settings of Req 24 ---
    MAX_UPLOAD_MB: PositiveInt = 25
    MAX_PDF_PAGES: PositiveInt = 100
    MIN_FREE_DISK_GB: PositiveFloat = 5.0
    MIN_TOTAL_RAM_GB: PositiveFloat = 8.0
    MAX_QUEUED_JOBS: PositiveInt = 20
    MAX_CONCURRENT_JOBS: PositiveInt = 1
    OCR_MAX_SIDE_PX: PositiveInt = 2600
    CHUNK_MAX_CHARS: PositiveInt = 500  # D-CHUNK-500
    CHAT_TIMEOUT_S: PositiveInt = 60
    CONFIDENCE_THRESHOLD: UnitFloat = 0.80
    REMOTE_MODE: bool = False

    # --- jobs, timeouts, retries ---
    OCR_PAGE_TIMEOUT_S: PositiveInt = 60
    CLASSIFY_TIMEOUT_S: PositiveInt = 60
    EXTRACT_TIMEOUT_S: PositiveInt = 300
    INDEX_TIMEOUT_S: PositiveInt = 120
    JOB_BUDGET_S: PositiveInt = 1800
    STAGE_MAX_RETRIES: PositiveInt = 3
    STUCK_JOB_S: PositiveInt = 720  # > 2 x EXTRACT_TIMEOUT_S: no heartbeat during an LLM call (extract + repair)
    VECTOR_TIMEOUT_S: PositiveInt = 5
    HEALTH_PROBE_TIMEOUT_S: PositiveFloat = 2.0
    VECTOR_WARMUP: bool = False  # embed one dummy sentence and touch the collection at startup (36.4)
    SQLITE_BUSY_TIMEOUT_MS: PositiveInt = 5000

    # --- AI runtime ---
    OLLAMA_NUM_CTX: int = 8192
    OLLAMA_KEEP_ALIVE: str = "30m"
    OLLAMA_THINK: bool | None = False
    OCR_ENGINE: str = "paddleocr"
    OCR_LANG: str = "en"
    OCR_ISOLATE_PROCESS: bool = True

    # --- access and exposure ---
    API_AUTH_TOKEN: SecretStr | None = None

    # --- offline and telemetry ---
    OFFLINE_MODE: bool = True
    LOG_LEVEL: str = "INFO"

    @field_validator(*_REQUIRED_FIELDS, mode="before")
    @classmethod
    def _required_not_empty(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            raise ValueError("must not be empty")
        return v

    @field_validator("QDRANT_URL", "QDRANT_LOCAL_PATH", mode="before")
    @classmethod
    def _empty_is_unset(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("API_AUTH_TOKEN", mode="before")
    @classmethod
    def _empty_token_is_none(cls, v):
        return None if v in (None, "") else v

    @field_validator("REMOTE_MODE", mode="before")
    @classmethod
    def _remote_mode_strict(cls, v):
        if isinstance(v, bool):
            return v
        if isinstance(v, str) and v.strip().lower() in ("true", "false"):
            return v.strip().lower() == "true"
        raise ValueError("REMOTE_MODE must be 'true' or 'false'")

    @field_validator("CORS_ALLOWED_ORIGINS")
    @classmethod
    def _origins_ok(cls, v: str) -> str:
        origins = [o.strip() for o in v.split(",") if o.strip()]
        if not origins or "*" in origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must list explicit origins and must not contain '*'")
        return ",".join(origins)

    @model_validator(mode="after")
    def _cross_checks(self):
        if self.REMOTE_MODE and self.API_AUTH_TOKEN is None:
            raise ValueError("API_AUTH_TOKEN must be set when REMOTE_MODE=true")
        if (self.QDRANT_URL is None) == (self.QDRANT_LOCAL_PATH is None):
            raise ValueError("set exactly one of QDRANT_URL or QDRANT_LOCAL_PATH")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]


def format_settings_error(exc: ValidationError) -> str:
    """One line per problem naming the variable and its invalid value.

    The value of API_AUTH_TOKEN is never printed, and a missing variable never echoes the raw input
    (which would contain every other value, including the token).
    """
    lines = ["Invalid configuration:"]
    for err in exc.errors(include_url=False):
        loc = err.get("loc", ())
        name = str(loc[0]) if loc else None
        msg = err.get("msg", "invalid value")
        if name is None:
            lines.append(f"  - {msg}")
        elif err.get("type") == "missing":
            lines.append(f"  - {name}: required but not set")
        elif name in _SECRET_FIELDS:
            lines.append(f"  - {name}: {msg} (value hidden)")
        else:
            lines.append(f"  - {name}: {msg} (value: {err.get('input')!r})")
    return "\n".join(lines)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def load_settings_or_exit() -> Settings:
    """Load settings for startup; print the problems and exit non-zero when invalid (Req 24.3)."""
    try:
        return get_settings()
    except ValidationError as exc:
        print(format_settings_error(exc), file=sys.stderr)
        raise SystemExit(1) from None
