"""Central configuration.

Every setting can be overridden with an environment variable prefixed ``HCLOUDPOLICYDESK_``
(or via a ``.env`` file), e.g. ``HCLOUDPOLICYDESK_OLLAMA_BASE_URL=http://10.0.1.23:11434``.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HCLOUDPOLICYDESK_", env_file=".env", extra="ignore")

    # --- Model backend -----------------------------------------------------
    # "ollama"  -> real models served by Ollama (EC2 or local)
    # "offline" -> deterministic, dependency-free backend for tests/CI/demos without a GPU/CPU model
    backend: Literal["ollama", "offline"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    generation_model: str = "llama3.2:1b"
    embedding_model: str = "nomic-embed-text"
    temperature: float = 0.0
    llm_timeout_s: float = 90.0
    llm_max_retries: int = 1
    num_ctx: int = 4096

    # --- Knowledge base ----------------------------------------------------
    policies_dir: Path = PROJECT_ROOT / "data" / "policies"
    # Optional: s3://bucket/prefix/  -> PDFs are downloaded from S3 instead of policies_dir
    policies_s3_uri: str | None = None
    chroma_dir: Path = PROJECT_ROOT / ".chroma"
    collection_name: str = "hcloud_policies"
    chunk_size: int = 900
    chunk_overlap: int = 150
    top_k: int = 4

    # --- Workflow ----------------------------------------------------------
    max_clarification_rounds: int = Field(default=1, ge=0, le=2)
    escalation_rules_path: Path = PROJECT_ROOT / "config" / "escalation.yaml"
    coverage_threshold: float = 0.34  # share of salient request terms the policy must cover

    # --- Logging -----------------------------------------------------------
    audit_log_path: Path = PROJECT_ROOT / "logs" / "audit.jsonl"


@lru_cache
def get_settings() -> Settings:
    return Settings()
