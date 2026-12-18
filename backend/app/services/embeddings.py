"""Sentence embeddings with fastembed (BAAI/bge-small-en-v1.5, ONNX, CPU, 384 dims).

If the model cannot be loaded (no network on first start, disabled by config), indexing still
succeeds without vectors and search falls back to keyword-only ranking. The retrieval
configuration string (part of every cache key) records which mode was used.
"""
from __future__ import annotations

import logging
import threading

from ..config import settings

log = logging.getLogger(__name__)
_model = None
_failed = False
_lock = threading.Lock()


def _load():
    global _model, _failed
    if _model is not None or _failed or not settings.embeddings_enabled:
        return _model
    with _lock:
        if _model is None and not _failed:
            try:
                from fastembed import TextEmbedding

                _model = TextEmbedding(settings.embedding_model, threads=settings.onnx_threads or None)
            except Exception as exc:  # pragma: no cover - environment dependent
                _failed = True
                log.warning("embedding model unavailable, using keyword-only search: %s", exc)
    return _model


def available() -> bool:
    return _load() is not None


def retrieval_config() -> str:
    mode = f"{settings.embedding_model}" if available() else "keyword-only"
    return f"{settings.retrieval_version}|{mode}"


def embed_passages(texts: list[str]) -> list[list[float]] | None:
    model = _load()
    if model is None:
        return None
    return [v.tolist() for v in model.passage_embed(texts, batch_size=32)]


def embed_query(text: str) -> list[float] | None:
    model = _load()
    if model is None:
        return None
    return next(iter(model.query_embed([text]))).tolist()
