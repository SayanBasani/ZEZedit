"""Application configuration managed via Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    """Typed application runtime configuration loaded from env and `.env`."""

    model_config = SettingsConfigDict(
        env_prefix="ZEZEDIT_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ZezEdit"
    app_version: str = "2.0.0-alpha.1"
    environment: str = "development"
    debug: bool = False

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000"

    storage_root: Path = Field(default_factory=lambda: PROJECT_ROOT / "storage")
    frontend_dist_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "frontend" / "dist")

    @field_validator("storage_root", mode="before")
    @classmethod
    def _resolve_storage_root(cls, value: object) -> Path:
        """Resolve empty or relative storage roots against PROJECT_ROOT for folder isolation."""
        if value is None:
            return PROJECT_ROOT / "storage"
        text = str(value).strip()
        if not text:
            return PROJECT_ROOT / "storage"
        candidate = Path(text)
        if not candidate.is_absolute():
            return (PROJECT_ROOT / candidate).resolve()
        return candidate

    ffmpeg_path: str = ""
    ffprobe_path: str = ""

    ollama_base_url: str = "http://127.0.0.1:11434"
    default_model: str = "qwen3-vl:4b-instruct"
    ollama_timeout_seconds: float = 8.0

    max_concurrent_jobs: int = 1
    ffmpeg_threads: int = 4
    default_acceleration_mode: str = "cpu"  # "cpu", "auto", "qsv", "nvenc", "amf"
    max_memory_mb: int = 8192

    # ZE-28.6: Configurable Whisper ASR accuracy/speed balance (tiny|base|small|medium|large-v3-turbo|large-v3)
    whisper_model_size: str = "tiny"
    whisper_vad_filter: bool = True
    whisper_beam_size: int = 2
    whisper_trust_container_language: bool = False

    # Large-file ingestion and streaming configuration (P1.3)
    max_upload_size_bytes: int = 2500 * 1024 * 1024  # 2.5 GB maximum upload limit
    upload_chunk_size_bytes: int = 1024 * 1024  # 1 MB bounded chunk buffer
    min_disk_free_bytes: int = 500 * 1024 * 1024  # 500 MB minimum free space headroom
    max_concurrent_uploads: int = 2  # Bounded concurrent heavy uploads
    upload_timeout_seconds: float = 600.0  # 10 minute timeout

    log_level: str = "INFO"

    # Isolated Social Publishing subsystem configuration (disabled by default)
    social_publishing_enabled: bool = False
    social_encryption_key: str = ""
    social_public_base_url: str = "http://127.0.0.1:8000"
    social_frontend_base_url: str = "http://127.0.0.1:5173"
    social_google_client_id: str = ""
    social_google_client_secret: str = ""
    social_meta_app_id: str = ""
    social_meta_app_secret: str = ""
    social_instagram_app_id: str = ""
    social_instagram_app_secret: str = ""

    # Optional BYO external avatar & voice-clone API configuration (Phase 13, disabled by default)
    avatar_api_url: str = ""
    avatar_api_key: str = ""
    voice_clone_api_url: str = ""
    voice_clone_api_key: str = ""

    @property
    def cors_origin_list(self) -> List[str]:
        """Return trimmed list of permitted CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def migrations_dir(self) -> Path:
        """Return path to numbered SQL migration files."""
        return BACKEND_ROOT / "migrations"


@lru_cache
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
