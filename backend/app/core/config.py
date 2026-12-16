from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOICEOPS_", env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    data_dir: Path = ROOT / "data"
    models_dir: Path = ROOT / "models"
    ollama_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3:4b-instruct"
    embedding_model: str = "bge-m3"
    ollama_timeout: float = Field(90, ge=5, le=600)
    ollama_keep_alive: str = "10m"
    context_tokens: int = Field(4096, ge=1024, le=32768)
    whisper_model: Literal["tiny", "base", "small", "medium", "large-v3", "turbo"] = "small"
    whisper_device: Literal["cpu", "cuda"] = "cpu"
    whisper_compute_type: Literal["int8", "float16", "int8_float16", "float32"] = "int8"
    stt_concurrency: int = Field(1, ge=1, le=4)
    tts_concurrency: int = Field(1, ge=1, le=4)
    ollama_concurrency: int = Field(2, ge=1, le=8)
    ollama_gpu_layers: int | None = Field(None, ge=0, le=1024)
    ollama_embedding_gpu_layers: int | None = Field(None, ge=0, le=1024)
    whisper_threads: int = Field(4, ge=1, le=16)
    whisper_beam_size: int = Field(2, ge=1, le=5)
    partial_stt: bool = False
    vad_threshold: float = Field(0.013, ge=0.003, le=0.12)
    vad_end_ms: int = Field(650, ge=250, le=2000)
    max_sockets: int = Field(8, ge=1, le=32)
    voice_en: str = "en_US-joe-medium"
    voice_ar: str = "ar_JO-clartts-medium"
    chunk_size: int = Field(900, ge=128, le=4000)
    chunk_overlap: int = Field(150, ge=0, le=1000)
    max_upload_bytes: int = Field(10_000_000, ge=65_536, le=25_000_000)
    max_documents: int = Field(100, ge=3, le=1000)
    retention_days: int = Field(30, ge=1, le=365)
    store_transcripts: bool = True
    auto_seed: bool = True
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8001", "http://localhost:8001"
    )

    @field_validator("ollama_url")
    @classmethod
    def local_only(cls, value: str) -> str:
        url = urlsplit(value)
        if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1", "localhost"}
                or url.username or url.password or url.path not in {"", "/"} or url.query or url.fragment):
            raise ValueError("Ollama must use an HTTP loopback address")
        return value.rstrip("/")

    @field_validator("ollama_gpu_layers", mode="before")
    @classmethod
    def auto_gpu_layers(cls, value):
        return None if value == "auto" else value

    @model_validator(mode="after")
    def validate_chunking(self):
        if self.chunk_overlap >= self.chunk_size // 2:
            raise ValueError("Chunk overlap must be below half the chunk size")
        return self

    @property
    def db_path(self) -> Path:
        return self.data_dir / "voiceops-v2.sqlite3"
