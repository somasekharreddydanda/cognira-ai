"""Typed runtime settings for Cognira AI."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COGNIRA_",
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["local", "test", "production"] = "local"
    app_name: str = "Cognira AI"
    version: str = "0.1.0"
    host: str = "127.0.0.1"
    port: int = 8080

    data_dir: Path = Field(default=REPO_ROOT / "data")
    database_url: str = ""
    checkpoint_db: Path | None = None
    upload_dir: Path | None = None
    wiki_dir: Path | None = None

    secret_key: str = ""
    token_ttl_minutes: int = 480
    rate_limit_per_minute: int = 120
    cors_origins: str = "http://127.0.0.1:8080,http://localhost:8080"

    seed_demo_users: bool = True
    demo_admin_password: str = "CogniraAdmin!2026"
    demo_analyst_password: str = "CogniraAnalyst!2026"
    demo_risk_password: str = "CogniraRisk!2026"
    demo_viewer_password: str = "CogniraViewer!2026"

    llm_mode: Literal["deterministic_local", "openai_compatible", "bedrock"] = "deterministic_local"
    llm_model: str = "deterministic-local-synthesizer"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: float = 25.0
    max_agent_steps: int = 8
    max_retrieval_retries: int = 2
    token_budget: int = 4096

    neo4j_uri: str = ""
    neo4j_user: str = ""
    neo4j_password: str = ""
    redis_url: str = ""
    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    chunk_size: int = 700
    chunk_overlap: int = 120
    top_k: int = 6
    cache_ttl_seconds: int = 300
    embedding_dim: int = 64
    max_upload_bytes: int = 25 * 1024 * 1024

    def model_post_init(self, __context: object) -> None:
        self.data_dir = Path(self.data_dir)
        if not self.database_url:
            db_path = (self.data_dir / "cognira.db").resolve()
            self.database_url = f"sqlite:///{db_path.as_posix()}"
        if self.checkpoint_db is None:
            self.checkpoint_db = self.data_dir / "langgraph_checkpoints.db"
        else:
            self.checkpoint_db = Path(self.checkpoint_db)
        if self.upload_dir is None:
            self.upload_dir = self.data_dir / "uploads"
        else:
            self.upload_dir = Path(self.upload_dir)
        if self.wiki_dir is None:
            self.wiki_dir = self.data_dir / "wiki"
        else:
            self.wiki_dir = Path(self.wiki_dir)
        if not self.secret_key or self.secret_key == "replace-with-strong-random-32plus-byte-secret":
            if self.env == "production":
                raise ValueError("COGNIRA_SECRET_KEY must be explicitly configured in production.")
            self.secret_key = secrets.token_hex(32)

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["http://127.0.0.1:8080", "http://localhost:8080"]

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        assert self.upload_dir is not None and self.wiki_dir is not None
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.wiki_dir.mkdir(parents=True, exist_ok=True)
        for sub in ("sources", "summaries", "concepts", "entities", "explorations", "reports"):
            (self.wiki_dir / sub).mkdir(parents=True, exist_ok=True)
        if self.checkpoint_db is not None:
            self.checkpoint_db.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings


def reset_settings_cache() -> None:
    get_settings.cache_clear()
