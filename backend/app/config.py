"""Application settings, loaded from environment variables (see .env.example)."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- core
    database_url: str = "postgresql+psycopg://practicedesk:practicedesk@localhost:5433/practicedesk"
    session_ttl_hours: int = 12
    cors_origins: str = "http://localhost:5173"
    frontend_dist: str = ""  # when set, FastAPI also serves the built React app
    log_level: str = "INFO"

    # --- upload limits (documented in README / LLD)
    max_upload_mb: int = 25
    max_files_per_batch: int = 20
    max_pdfs_per_workspace: int = 50
    max_images_per_workspace: int = 100
    max_pdf_pages: int = 60
    max_image_megapixels: int = 40

    # --- extraction
    ocr_enabled: bool = True
    ocr_dpi: int = 200
    ocr_review_confidence: float = 0.80  # below this an OCR line is flagged for review
    ocr_reject_confidence: float = 0.50  # below this the OCR guess is not shown as text
    ocr_concurrency: int = 1  # concurrent OCR calls per worker process
    onnx_threads: int = 0  # CPU threads per ONNX model (OCR, embeddings); 0 = library default (all cores).
    # Set it on the worker when API and worker share one machine so OCR cannot starve query latency.

    # --- worker / jobs
    worker_threads: int = 2
    max_running_jobs_per_firm: int = 1  # fairness: one busy firm cannot take every worker slot
    job_max_attempts: int = 3
    job_backoff_seconds: int = 5  # backoff = base * 2^(attempt-1)
    job_lease_seconds: int = 90  # a processing job whose heartbeat is older than this is recovered
    job_heartbeat_seconds: int = 15
    worker_poll_seconds: float = 1.0
    enable_fault_injection: bool = True  # demo: simulate transient extraction/indexing failures

    # --- retrieval
    embeddings_enabled: bool = True
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    retrieval_version: str = "hybrid-v1"
    cache_max_entries: int = 256
    cache_ttl_seconds: int = 900
    answer_min_score: float = 0.45  # below this best-evidence score -> "Not found"

    # --- optional LLM (OpenAI-compatible endpoint, e.g. local Ollama). Off by default.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: float = 20.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
