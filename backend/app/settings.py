from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BACKEND_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_ROOT / ".env", override=False)


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _positive_float(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be a positive number")
    return value


@dataclass(frozen=True)
class Settings:
    database_path: str
    model_api_base_url: str
    model_api_key: str
    chat_model: str
    embedding_model: str
    max_upload_bytes: int
    chunk_size: int
    chunk_overlap: int
    retrieval_top_k: int
    model_timeout_seconds: float
    cors_origins: tuple[str, ...]

    @property
    def model_configured(self) -> bool:
        return bool(self.model_api_base_url and self.chat_model and self.embedding_model)


def get_settings() -> Settings:
    max_upload_mb = _positive_int("MAX_UPLOAD_MB", 25)
    chunk_size = _positive_int("CHUNK_SIZE", 900)
    chunk_overlap = _positive_int("CHUNK_OVERLAP", 120)
    if chunk_overlap >= chunk_size:
        raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")

    origins = tuple(
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
        if origin.strip()
    )
    return Settings(
        database_path=os.getenv("DATABASE_PATH", str(BACKEND_ROOT / "data" / "rag.sqlite3")),
        model_api_base_url=os.getenv("MODEL_API_BASE_URL", "").rstrip("/"),
        model_api_key=os.getenv("MODEL_API_KEY", ""),
        chat_model=os.getenv("CHAT_MODEL", ""),
        embedding_model=os.getenv("EMBEDDING_MODEL", ""),
        max_upload_bytes=max_upload_mb * 1024 * 1024,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        retrieval_top_k=_positive_int("RETRIEVAL_TOP_K", 4),
        model_timeout_seconds=_positive_float("MODEL_TIMEOUT_SECONDS", 45),
        cors_origins=origins,
    )
